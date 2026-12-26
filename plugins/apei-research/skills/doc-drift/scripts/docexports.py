"""Which names a Python module or a JavaScript package of this repository exports.

Answers a set of names, or None when that cannot be told from the source (dynamic exports, star imports from outside).
Standard library only.
"""

import ast
import json
import posixpath
import re

import lexcode


class PythonExports:
    def __init__(self, files, read):
        self.files, self.read, self.cache = files, read, {}
        packages = {f.rpartition("/")[0] for f in files if f.endswith("/__init__.py") or f.endswith("/__init__.pyi")}
        self.roots = {}
        for folder in packages:
            parent, _, name = folder.rpartition("/")
            if parent not in packages and not re.search(r"(^|/)(tests?|examples?|docs?|fixtures|testdata|vendor|site-packages|third_party|_vendor|templates?|scripts?)(/|$)", folder):
                self.roots.setdefault(name, []).append(folder)

    def module(self, dotted):
        """The file of a module, '' when it does not exist, or None when the top package is not ours or not unique."""
        top, _, rest = dotted.partition(".")
        folders = self.roots.get(top)
        if not folders or len(folders) > 1:
            return None
        base = "/".join([folders[0], *filter(None, rest.split("."))])
        for candidate in (base + ".py", base + "/__init__.py", base + ".pyi", base + "/__init__.pyi"):
            if candidate in self.files:
                return candidate
        folder = base.rpartition("/")[0]
        if any(f.startswith(base + "/") or re.match(re.escape(base) + r"\.[\w.-]*(?:so|pyd|pyx|c|cpp|rs)$", f) for f in self.files) or folder and any(f.startswith(folder + "/") and f.endswith((".pyx", ".so", ".pyd")) for f in self.files):
            return None  # a namespace folder or a compiled module
        return ""

    def names(self, path, seen=()):
        """The names that `from module import name` finds in a file, or None."""
        if path in self.cache:
            return self.cache[path]
        if path in seen:
            return set()
        self.cache[path] = None
        try:
            text = self.read(path)
            tree = ast.parse(text)
        except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
            return None
        if re.search(r"^def __getattr__|sys\.modules\[|globals\(\)|lazy_loader|LazyModule|_import_structure|^[ \t]*exec\(|setattr\(", text, re.M):
            return None
        found, stack = set(), list(tree.body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.add(node.name)
            elif isinstance(node, ast.Import):
                found |= {(a.asname or a.name).split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                if any(a.name == "*" for a in node.names):
                    target = self.relative(path, node)
                    names = self.names(target, (*seen, path)) if target else None
                    if names is None:
                        return None
                    found |= names
                found |= {a.asname or a.name for a in node.names if a.name != "*"}
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    found |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
            elif isinstance(node, ast.TypeAlias if hasattr(ast, "TypeAlias") else ()):
                found.add(node.name.id)
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)) or type(node).__name__ in ("TryStar", "Match"):
                for name in ("body", "orelse", "finalbody"):
                    stack += getattr(node, name, [])
                for handler in getattr(node, "handlers", []):
                    stack += handler.body
                if isinstance(node, ast.For):
                    found |= {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)}
        self.cache[path] = found
        return found

    def relative(self, path, node):
        if not node.level:
            return self.module(node.module or "")
        folder = path.rpartition("/")[0]
        for _ in range(node.level - 1):
            folder = folder.rpartition("/")[0]
        base = "/".join([folder, *filter(None, (node.module or "").split("."))])
        return next((c for c in (base + ".py", base + "/__init__.py", base + ".pyi") if c in self.files), None)

    def has(self, dotted, name):
        """True, False, or None when it cannot be told."""
        path = self.module(dotted)
        if not path:
            return None if path is None else False
        if path.endswith(("/__init__.py", "/__init__.pyi")):
            inner = self.module(f"{dotted}.{name}")
            if inner or inner is None:
                return True if inner else None
        names = self.names(path)
        if names is None:
            return None
        stub = path + "i" if path.endswith(".py") else ""
        if stub in self.files:
            names = names | (self.names(stub) or set())
        return name in names


def python_imports(code):
    """[(line offset, module, [names])] of a code block; [] names for `import module`."""
    text = code
    if re.search(r"^[ \t]*>>> ", text, re.M):
        text = "\n".join(m.group(1) if (m := re.match(r"\s*(?:>>>|\.\.\.) ?(.*)$", row)) else "" for row in code.split("\n"))
    text = "\n".join("" if re.match(r"\s*[%!]\w", row) else row for row in text.split("\n"))
    found = []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        for offset, row in enumerate(text.split("\n")):
            match = re.fullmatch(r"\s*from\s+([\w.]+)\s+import\s+(\w+(?:\s+as\s+\w+)?(?:\s*,\s*\w+(?:\s+as\s+\w+)?)*)\s*(?:#.*)?", row)
            if match and not match.group(1).startswith("."):
                found.append((offset, match.group(1), [n.split()[0] for n in match.group(2).split(",")]))
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.append((node.lineno - 1, node.module, [a.name for a in node.names if a.name != "*"]))
        elif isinstance(node, ast.Import):
            found += [(node.lineno - 1, a.name, []) for a in node.names]
    return found


SOURCES = (".ts", ".tsx", ".mts", ".js", ".mjs", ".jsx", ".cts", ".cjs", ".d.ts")


class ScriptExports:
    def __init__(self, files, read, packages):
        """`packages` maps a package name to (folder, parsed package.json)."""
        self.files, self.read, self.packages, self.cache = files, read, packages, {}

    def entry(self, specifier):
        """The source file behind `import ... from specifier`; None when it is not ours or cannot be told."""
        parts = specifier.split("/")
        name = "/".join(parts[:2]) if specifier.startswith("@") else parts[0]
        rest = specifier[len(name):].strip("/")
        if name not in self.packages:
            return None
        folder, data = self.packages[name]
        targets, exports = [], data.get("exports")
        if isinstance(exports, dict) and any(k.startswith(".") for k in exports):
            entry = exports.get("./" + rest if rest else ".")
            targets += strings(entry)
        elif not rest:
            targets += strings(exports)
        if not rest:
            targets += [v for k in ("source", "types", "typings", "module", "main") if isinstance(v := data.get(k), str)]
        for target in targets:
            found = self.source(posixpath.normpath(posixpath.join(folder, target)))
            if found:
                return found
        guesses = [f"{folder}/src/{rest}/index", f"{folder}/src/{rest}", f"{folder}/{rest}/index", f"{folder}/{rest}"] if rest else [f"{folder}/src/index", f"{folder}/index", f"{folder}/src/main", f"{folder}/lib/index"]
        for guess in guesses:
            found = self.with_suffix(posixpath.normpath(guess))
            if found:
                return found
        return None

    def with_suffix(self, stem):
        return next((stem + s for s in SOURCES if stem + s in self.files), None)

    def source(self, path):
        """The source of a built file: dist/index.mjs comes from src/index.ts."""
        stem = re.sub(r"(?:\.d)?\.[cm]?[jt]sx?$", "", path)
        if path in self.files and not re.search(r"(^|/)(dist|build|lib|out|esm|cjs)/", path):
            return path
        for pattern in (r"(^|/)(?:dist|build|lib|out|esm|cjs|es)(?:/(?:esm|cjs|es|types|modern|legacy|src))*/", ):
            for replacement in (r"\1src/", r"\1"):
                found = self.with_suffix(re.sub(pattern, replacement, stem, count=1)) or self.with_suffix(re.sub(pattern, replacement, stem, count=1) + "/index")
                if found:
                    return found
        return path if path in self.files else self.with_suffix(stem)

    def names(self, path, seen=()):
        if path in self.cache:
            return self.cache[path]
        if path in seen or len(seen) > 40:
            return set()
        self.cache[path] = None
        text = self.read(path)
        if text is None or path.endswith(".cjs"):
            return None
        tokens = lexcode.tokenize(text, "js")
        found, at = set(), 0
        while at < len(tokens):
            token = tokens[at]
            if token.kind != "id" or token.text not in ("export", "module", "exports", "declare") or at and tokens[at - 1].text == ".":
                at += 1
                continue
            following = [t.text for t in tokens[at + 1:at + 7]] + [""] * 6
            if token.text in ("module", "exports"):
                if following[0] == "." and (token.text == "exports" or following[1] == "exports") or token.text == "exports" and following[0] == "=":
                    return None
                if token.text == "module" and tokens[at + 1:] and tokens[at + 1].kind == "str":
                    return None  # an ambient module declaration
                at += 1
                continue
            if token.text == "declare":
                at += 1
                continue
            at += 1
            if following[0] == "=" or following[0] == "as" and following[1] == "namespace":
                return None
            if following[0] == "*":
                if following[1] == "as":
                    found.add(following[2])
                    continue
                module = next((t.text for t in tokens[at:at + 4] if t.kind == "str"), "")
                names = self.follow(path, module, (*seen, path))
                if names is None:
                    return None
                found |= names - {"default"}
                continue
            start = at + (following[0] == "type" and following[1] == "{")
            if tokens[start:] and tokens[start].text == "{":
                end = lexcode.closing(tokens, start)
                for part in lexcode.split(tokens[start + 1:end]):
                    words = [t.text for t in part if t.kind in ("id", "str")]
                    if words:
                        found.add(words[-1])
                at = end + 1
                continue
            words = [w for w in following if w not in ("async", "declare", "abstract", "function", "const", "let", "var", "class", "interface", "type", "enum", "*", "namespace")]
            if following[0] == "default":
                found.add("default")
            elif following[0] in ("const", "let", "var") and following[1] in ("{", "["):
                end = lexcode.closing(tokens, at + 1)
                for part in lexcode.split(tokens[at + 2:end]):
                    ids = [t.text for t in part if t.kind == "id"]
                    found |= set(ids[:2])
            elif following[0] == "const" and following[1] == "enum":
                found.add(following[2])
            elif words:
                found.add(words[0])
                if following[0] in ("const", "let", "var"):
                    found |= self.more_declarations(tokens, at + 1)
        self.cache[path] = found
        return found

    @staticmethod
    def more_declarations(tokens, at):
        """export const a = 1, b = 2"""
        found, depth = set(), 0
        for index in range(at, min(len(tokens), at + 4000)):
            text = tokens[index].text if tokens[index].kind == "op" else ""
            depth += (text in ("(", "[", "{")) - (text in (")", "]", "}"))
            if depth < 0 or text == ";" and depth == 0 or tokens[index].kind == "id" and tokens[index].text == "export":
                break
            if text == "," and depth == 0 and index + 1 < len(tokens) and tokens[index + 1].kind == "id":
                found.add(tokens[index + 1].text)
        return found

    def follow(self, path, module, seen):
        if module.startswith("."):
            stem = posixpath.normpath(posixpath.join(posixpath.dirname(path), module))
            target = stem if stem in self.files else self.with_suffix(re.sub(r"\.[cm]?jsx?$", "", stem)) or self.with_suffix(stem) or self.with_suffix(stem + "/index")
        else:
            target = self.entry(module)
        return self.names(target, seen) if target else None


def strings(value):
    """Every path in a conditional export, types first because they name each export."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        order = sorted(value, key=lambda k: {"source": 0, "types": 1, "import": 2}.get(k, 3))
        return [s for k in order for s in strings(value[k])]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


_IMPORT = re.compile(r"^[ \t]*(?:import|export)\s+(type\s+)?((?:[\w$]+\s*,?\s*)?(?:\{[^{}]*\}|\*\s+as\s+[\w$]+)?)\s*from\s*(['\"])([^'\"\n]+)\3", re.M)


def script_imports(code):
    """[(line offset, module, [names])]"""
    found = []
    for match in _IMPORT.finditer(code):
        names, clause = [], match.group(2)
        inner = re.search(r"\{([^{}]*)\}", clause)
        if inner:
            for part in re.sub(r"//[^\n]*|/\*.*?\*/", "", inner.group(1)).split(","):
                words = part.split()
                words = words[1:] if words[:1] == ["type"] and len(words) > 1 and words[1] != "as" else words
                if words and re.fullmatch(r"[\w$]+", words[0]):
                    names.append(words[0])
        first = re.match(r"([\w$]+)", clause)
        if first and not clause.startswith("{"):
            names.append("default")
        found.append((code.count("\n", 0, match.start(4)), match.group(4), names))
    return found


def packages(files, read):
    found = {}
    for path in files:
        if path.rpartition("/")[2] == "package.json" and not re.search(r"(^|/)(node_modules|fixtures?|templates?|examples?|testdata|__tests__|tests?|playgrounds?|benchmarks?)/", path):
            try:
                data = json.loads(read(path) or "")
            except (ValueError, RecursionError):
                continue
            if isinstance(data, dict) and isinstance(data.get("name"), str):
                found.setdefault(data["name"], (path.rpartition("/")[0] or ".", data))
    return found
