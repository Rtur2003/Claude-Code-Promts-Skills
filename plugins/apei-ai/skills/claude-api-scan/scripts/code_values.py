"""Reads Python and JavaScript/TypeScript far enough to know which literal values reach a call.

Edit shared/code_values.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Nothing is executed. A value that cannot be followed is `unknown`, never a guess.

    module = read_python(text) or read_js(text)
    for call in module.calls: call.path, call.kwargs, call.args, call.line, call.target
"""

import ast
import re

from lexcode import Tok, closing, script_only, split, tokenize

DEPTH = 14


class Val:
    """A value in the source.

    kind: str, num, bool, null, dict, list, template (text with holes), choice, call, unknown.
    sure is False when the value only applies on some path (an `if`, a ternary, a default that can be replaced).
    opened is True when a dict or list has parts that could not be read. `code` is the source of what stayed unknown.
    once says that the code runs once, when the file is loaded, and not for every call.
    """
    __slots__ = ("kind", "value", "line", "sure", "opened", "code", "inner", "args", "source", "once")

    def __init__(self, kind, value=None, line=0, sure=True, opened=False, code="", inner=(), args=None, source=None, once=False):
        self.kind, self.value, self.line, self.sure, self.opened = kind, value, line, sure, opened
        self.code, self.inner, self.args, self.source, self.once = code, inner, args, source, once

    def copy(self, **changes):
        new = Val(self.kind, self.value, self.line, self.sure, self.opened, self.code, self.inner, self.args, self.source, self.once)
        for name, value in changes.items():
            setattr(new, name, value)
        return new

    def get(self, *keys):
        """The value below these dict keys, or None. Uncertainty on the way down is kept."""
        value = self
        for key in keys:
            if value is None or value.kind != "dict" or key not in value.value:
                return None
            child = value.value[key]
            value = child if value.sure or not child.sure else child.copy(sure=False)
        return value

    def options(self):
        """The possible values: the branches of a choice, or the value itself."""
        if self.kind != "choice":
            return [self]
        return [o if not o.sure else o.copy(sure=False) for v in self.value for o in v.options()]

    def text(self):
        return self.value if self.kind in ("str", "template") else None

    def items(self):
        return self.value if self.kind == "list" else []

    def below(self, depth=0):
        """This value and everything inside it."""
        yield self
        if depth < 40:
            for child in self.value.values() if self.kind == "dict" else self.value if self.kind in ("list", "choice") else ():
                yield from child.below(depth + 1)


class Plain(dict):
    """A plain dict that remembers its line and whether parts are missing."""
    line, opened = 0, False


HOLE = "\x00"  # stands for a value that could not be read
ONCE = "\x01"  # first character of a hole that is filled once, when the file is loaded


def plain(val, depth=0):
    """Plain Python data for schema checks. Unknown values become HOLE."""
    if val is None or depth > 40:
        return HOLE
    if val.kind == "dict":
        result = Plain((k, plain(v, depth + 1)) for k, v in val.value.items())
        result.line, result.opened = val.line, val.opened
        return result
    if val.kind == "list":
        return [plain(v, depth + 1) for v in val.value]
    if val.kind in ("str", "num", "bool"):
        return val.value
    return None if val.kind == "null" else HOLE


class Call:
    def __init__(self, path, args, kwargs, line, target="", scope=None, node=None, end=0):
        self.path, self.args, self.kwargs, self.line, self.target = path, args, kwargs, line, target
        self.scope, self.node, self.end = scope, node, end


class Module:
    """calls: every call, with its arguments read on demand. dicts: where the dict literals are. strings: string literals with their setting name."""

    def __init__(self, language):
        self.language, self.calls, self.dicts, self.strings, self.functions = language, [], [], [], []


def merge(base, extra, sure=True):
    """The dict `base` with the keys of `extra` on top."""
    if extra.kind != "dict":
        return base.copy(opened=True)
    items = dict(base.value)
    for key, value in extra.value.items():
        items[key] = value if sure and extra.sure else value.copy(sure=False)
    return base.copy(value=items, opened=base.opened or extra.opened)


# ---------------------------------------------------------------- Python

class Scope:
    def __init__(self, node, parent, kind):
        self.node, self.parent, self.kind = node, parent, kind
        self.names, self.changes, self.params, self.attrs = {}, {}, {}, {}
        self.owner = self if kind == "class" else parent.owner if parent and kind == "function" else None


PASS_THROUGH = {"dedent", "strip", "cleandoc", "lstrip", "rstrip", "str", "trim", "deepcopy", "copy", "list", "tuple", "Field", "field", "SecretStr"}


class _Python:
    def __init__(self, text, imported=None):
        self.text, self.lines, self.imported = text, text.split("\n"), imported or {}
        self.module, self.memo, self.active = Module("python"), {}, set()
        self.tree = ast.parse(text)
        self.root = Scope(self.tree, None, "module")
        self.pending, self.parents = [], {}
        self.collect(self.tree.body, self.root, False)
        for call, scope, target in self.pending:
            path = dotted(call.func)
            made = Call(path, None, None, call.lineno, target, scope, call, getattr(call, "end_lineno", call.lineno))
            self.module.calls.append(made)

    # -- names

    def collect(self, body, scope, conditional):
        """One pass over the tree: who assigns what, in which scope, and is it certain to run."""
        stack = [(node, scope, conditional, "", False) for node in reversed(body)]
        while stack:
            node, scope, conditional, target, in_dict = stack.pop()
            push = lambda child, where=scope, cond=conditional, name="", held=False: stack.append((child, where, cond, name, held))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                inner = Scope(node, scope, "function")
                arguments = node.args
                plain_args = [*arguments.posonlyargs, *arguments.args]
                for arg, default in [*zip(reversed(plain_args), reversed(arguments.defaults)), *zip(arguments.kwonlyargs, arguments.kw_defaults)]:
                    if default is not None:
                        inner.params[arg.arg] = (default, scope)
                        push(default, name=arg.arg)
                for arg in [*plain_args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]:
                    if arg is not None:
                        inner.params.setdefault(arg.arg, None)
                if not isinstance(node, ast.Lambda):
                    self.module.functions.append((node, scope))
                    for child in node.decorator_list:
                        push(child)
                for child in reversed(node.body if isinstance(node.body, list) else [node.body]):
                    push(child, inner, False)
                continue
            if isinstance(node, ast.ClassDef):
                inner = Scope(node, scope, "class")
                scope.names.setdefault(node.name, []).append((node, inner, conditional))
                for child in reversed(node.body):
                    push(child, inner, conditional)
                continue
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                names = node.targets if isinstance(node, ast.Assign) else [node.target]
                label = ""
                for name in names:
                    self.assigned(name, node.value, scope, conditional)
                    label = label or dotted(name)
                push(node.value, name=label)
                continue
            if isinstance(node, ast.AugAssign):
                if isinstance(node.target, ast.Name):
                    scope.changes.setdefault(node.target.id, []).append(("add", None, node.value, conditional, node.lineno))
                push(node.value)
                continue
            if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match)) or type(node).__name__ == "TryStar":
                if isinstance(node, (ast.For, ast.AsyncFor)):
                    self.assigned(node.target, None, scope, True)
                first = node.body if isinstance(node, ast.Try) else []
                for child in reversed(list(ast.iter_child_nodes(node))):
                    push(child, cond=conditional if child in first else True)
                continue
            if isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    label = dotted(item.optional_vars) if item.optional_vars else ""
                    if item.optional_vars is not None:
                        self.assigned(item.optional_vars, None, scope, conditional)
                    push(item.context_expr, name=label)
                for child in reversed(node.body):
                    push(child)
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    name = (alias.asname or alias.name).split(".")[0]
                    scope.names.setdefault(name, []).append((("import", alias.name.split(".")[-1]), scope, conditional))
                continue
            if isinstance(node, ast.Call):
                self.pending.append((node, scope, target))
                func = node.func
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.attr in ("append", "extend", "insert", "update", "pop", "clear", "remove", "setdefault"):
                    scope.changes.setdefault(func.value.id, []).append((func.attr, None, node, conditional, node.lineno))
                push(func, name="")
                for arg in reversed(node.args):
                    push(arg.value if isinstance(arg, ast.Starred) else arg, name=target if dotted(func).rsplit(".", 1)[-1] in ("getenv", "get", "Field", "field") else "")
                for keyword in reversed(node.keywords):
                    push(keyword.value, name=keyword.arg or "")
                continue
            if isinstance(node, ast.Dict):
                self.module.dicts.append((node, scope))
                for key, value in reversed(list(zip(node.keys, node.values))):
                    label = key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else ""
                    push(value, name=label if not target or re.fullmatch(MODEL_KEY, label, re.I) else f"{target}[]", held=True)
                    if key is not None:
                        push(key, name="<key>")
                continue
            if isinstance(node, ast.Constant):
                if isinstance(node.value, str):
                    self.module.strings.append((node.value, node.lineno, target))
                continue
            if isinstance(node, (ast.Await, ast.IfExp, ast.BoolOp, ast.Starred)):
                for child in reversed(list(ast.iter_child_nodes(node))):
                    push(child, name=target)
                continue
            if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
                for child in reversed(node.elts):
                    push(child, name="", held=in_dict)
                continue
            if isinstance(node, ast.Attribute):
                push(node.value, name="")
                continue
            for child in reversed(list(ast.iter_child_nodes(node))):
                push(child)

    def assigned(self, target, value, scope, conditional):
        if isinstance(target, ast.Name):
            scope.names.setdefault(target.id, []).append((value, scope, conditional))
            if scope.kind == "class":
                scope.attrs.setdefault(target.id, []).append((value, scope, conditional))
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id in ("self", "cls"):
            if scope.owner:
                scope.owner.attrs.setdefault(target.attr, []).append((value, scope, conditional))
        elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and isinstance(target.slice, ast.Constant):
            scope.changes.setdefault(target.value.id, []).append(("set", target.slice.value, value, conditional, target.lineno))
        elif isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                self.assigned(item, None, scope, conditional)

    # -- values

    def value(self, node, scope, depth=0, at=0):
        if node is None or depth > DEPTH:
            return Val("unknown", line=getattr(node, "lineno", 0), code=self.code(node))
        key = (id(node), id(scope), at if isinstance(node, ast.Name) else 0)
        if key in self.memo:
            return self.memo[key]
        if key in self.active:
            return Val("unknown", line=node.lineno, code=self.code(node))
        self.active.add(key)
        try:
            result = self.read(node, scope, depth + 1, at or node.lineno)
        finally:
            self.active.discard(key)
        self.memo[key] = result
        return result

    def code(self, node):
        if node is None or not hasattr(node, "lineno"):
            return ""
        if node.lineno == node.end_lineno:
            line = self.lines[node.lineno - 1] if node.lineno <= len(self.lines) else ""
            return (line if line.isascii() else line.encode().decode("latin-1"))[node.col_offset:node.end_col_offset][:300]
        return "\n".join(self.lines[node.lineno - 1:min(node.end_lineno, node.lineno + 8)])[:300]

    def read(self, node, scope, depth, at):
        line = node.lineno
        unknown = Val("unknown", line=line, code=self.code(node))
        if isinstance(node, ast.Constant):
            v = node.value
            kind = "null" if v is None or v is Ellipsis else "bool" if isinstance(v, bool) else "str" if isinstance(v, str) else "num" if isinstance(v, (int, float)) else "unknown"
            return Val(kind, v, line)
        if isinstance(node, ast.JoinedStr):
            text, holes = [], []
            for part in node.values:
                if isinstance(part, ast.Constant):
                    text.append(str(part.value))
                else:
                    held = self.value(part.value, scope, depth)
                    if held.kind in ("str", "num"):
                        text.append(str(held.value))
                    else:
                        text.append(held.value if held.kind == "template" else "{}")
                        holes += held.inner if held.kind == "template" else [self.hole(part.value, held, scope)]
            return Val("template" if holes else "str", "".join(text), line, inner=tuple(holes))
        if isinstance(node, ast.Dict):
            result = Val("dict", {}, line)
            for key, value in zip(node.keys, node.values):
                if key is None:
                    result = merge(result, self.value(value, scope, depth))
                elif isinstance(key, ast.Constant):
                    held = self.value(value, scope, depth)
                    result.value[key.value] = held
                else:
                    name = self.value(key, scope, depth)
                    if name.kind == "str":
                        result.value[name.value] = self.value(value, scope, depth)
                    else:
                        result.opened = True
            return result
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            items, opened = [], False
            for item in node.elts:
                if isinstance(item, ast.Starred):
                    held = self.value(item.value, scope, depth)
                    items += held.value if held.kind == "list" else []
                    opened = opened or held.kind != "list" or held.opened
                else:
                    items.append(self.value(item, scope, depth))
            return Val("list", items, line, opened=opened)
        if isinstance(node, ast.Name):
            return self.name(node, scope, depth, at)
        if isinstance(node, ast.Await):
            return self.value(node.value, scope, depth)
        if isinstance(node, ast.IfExp):
            return Val("choice", [self.value(node.body, scope, depth), self.value(node.orelse, scope, depth)], line, sure=False, code=self.code(node))
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            parts = [self.value(v, scope, depth) for v in node.values]
            known = [p for p in parts if p.kind not in ("unknown", "null", "call")]
            return known[0].copy(source="default" if len(known) < len(parts) else known[0].source) if len(known) == 1 else Val("choice", known, line, sure=False) if known else unknown
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            left, right = self.value(node.left, scope, depth), self.value(node.right, scope, depth)
            if left.kind == "list" or right.kind == "list":
                items = [*left.items(), *right.items()]
                if right.kind != "list":
                    items.append(Val("unknown", line=line))
                return Val("list", items, line, opened=left.kind != "list" or left.opened or right.kind != "list")
            if left.text() is not None or right.text() is not None:
                holes = [*left.inner, *right.inner]
                holes += [self.hole(n, v, scope) for n, v in ((node.left, left), (node.right, right)) if v.text() is None]
                text = (left.text() or "") + ((right.text() or "") if isinstance(node.op, ast.Add) else "")
                return Val("template" if holes else "str", text, line, inner=tuple(holes))
            if left.kind == right.kind == "num" and isinstance(node.op, ast.Add):
                return Val("num", left.value + right.value, line)
            return unknown
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.LShift)):
            left, right = self.value(node.left, scope, depth), self.value(node.right, scope, depth)
            if left.kind == right.kind == "num" and isinstance(left.value, int) and isinstance(right.value, int) and 0 <= right.value < 10 ** 7 and abs(left.value) < 10 ** 9:
                return Val("num", left.value * right.value if isinstance(node.op, ast.Mult) else left.value << min(right.value, 40), line)
            return unknown
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            held = self.value(node.operand, scope, depth)
            return Val("num", -held.value, line) if held.kind == "num" else unknown
        if isinstance(node, ast.Subscript):
            holder = self.value(node.value, scope, depth)
            if isinstance(node.slice, ast.Slice):
                return Val("call", "slice", line, code=self.code(node), args=[holder])
            key = self.value(node.slice, scope, depth)
            if holder.kind == "dict" and key.kind in ("str", "num"):
                return holder.value.get(key.value, unknown)
            if holder.kind == "dict" and holder.value and not holder.opened and all(v.kind == "str" for v in holder.value.values()):
                return Val("choice", list(holder.value.values()), line, sure=False)
            return unknown
        if isinstance(node, ast.Attribute):
            return self.attribute(node, scope, depth)
        if isinstance(node, ast.Call):
            return self.call(node, scope, depth)
        return unknown

    def pick(self, entries, depth, unknown):
        """One value for a name that is assigned in one place, a choice for several."""
        real = [e for e in entries if e[0] is not None]
        if not real or len(real) < len(entries) or len(real) > 6:
            return unknown
        found = []
        for value, scope, conditional in real:
            if isinstance(value, tuple):
                held = self.imported.get(value[1])
                found.append(held.copy() if held else unknown)
            elif isinstance(value, ast.ClassDef):
                return Val("dict", {k: self.pick(v, depth, unknown) for k, v in scope.attrs.items()}, value.lineno, opened=True)
            else:
                held = self.value(value, scope, depth)
                found.append(held.copy(sure=False) if conditional and len(real) > 1 else held)
        return found[0] if len(found) == 1 else Val("choice", found, found[0].line, sure=False)

    def name(self, node, scope, depth, at):
        unknown = Val("unknown", line=node.lineno, code=node.id)
        where = scope
        while where is not None:
            if where.kind != "class" or where is scope:
                if node.id in where.names:
                    held = self.pick(where.names[node.id], depth, unknown)
                    changes = where.changes.get(node.id, [])
                    return self.changed(held, changes, where, scope, depth, at) if changes else held
                if node.id in where.params:
                    given = where.params[node.id]
                    if given is None:
                        held = unknown.copy(source="parameter")
                    else:
                        held = self.value(given[0], given[1], depth)
                        held = held.copy(source="default") if held.kind != "null" else unknown.copy(source="parameter")
                    changes = where.changes.get(node.id, [])
                    return self.changed(held, changes, where, scope, depth, at) if changes else held
            where = where.parent
        return self.imported[node.id].copy() if node.id in self.imported else unknown

    def changed(self, held, changes, owner, user, depth, at):
        """Applies `d["k"] = v`, `d.update(...)`, and `l.append(...)` that run before the use."""
        for how, key, value, conditional, line in changes:
            if owner is user and line >= at:
                if how in ("append", "extend", "insert", "add", "pop") and held.kind == "list" and conditional:
                    held = held.copy(opened=True)  # a loop can come back here
                continue
            sure = not conditional and owner is user
            if held.kind == "dict":
                if how == "set" and isinstance(key, str):
                    new = self.value(value, owner, depth)
                    held = merge(held, Val("dict", {key: new}, line), sure)
                elif how == "update" and isinstance(value, ast.Call):
                    for arg in value.args[:1]:
                        held = merge(held, self.value(arg, owner, depth), sure)
                    held = merge(held, self.keywords(value, owner, depth), sure)
                elif how == "pop" and isinstance(value, ast.Call) and value.args and isinstance(value.args[0], ast.Constant):
                    items = dict(held.value)
                    items.pop(value.args[0].value, None)
                    held = held.copy(value=items)
                elif how != "setdefault":
                    held = held.copy(opened=True)
            elif held.kind == "list":
                if how == "append" and isinstance(value, ast.Call) and value.args and sure:
                    held = held.copy(value=[*held.value, self.value(value.args[0], owner, depth)])
                else:
                    held = held.copy(value=[*held.value, Val("unknown", line=line)], opened=True)
        return held

    def attribute(self, node, scope, depth):
        unknown = Val("unknown", line=node.lineno, code=self.code(node))
        if isinstance(node.value, ast.Name):
            if node.value.id in ("self", "cls"):
                if scope.owner and node.attr in scope.owner.attrs:
                    entries = scope.owner.attrs[node.attr]
                    return self.pick(entries if len(entries) == 1 or any(e[0] is None for e in entries) else [e for e in entries if e[1].kind != "class"] or entries, depth, unknown)
                return unknown
            holder = self.name(node.value, scope, depth, node.lineno)
            if holder.kind == "dict" and node.attr in holder.value:
                return holder.value[node.attr]
        if node.attr in self.imported and re.search(r"model", node.attr, re.I):
            return self.imported[node.attr].copy()
        return unknown

    def keywords(self, node, scope, depth=0):
        result = Val("dict", {}, node.lineno)
        for keyword in node.keywords:
            held = self.value(keyword.value, scope, depth, node.lineno)
            if keyword.arg is None:
                result = merge(result, held)
            else:
                line = keyword.value.lineno
                result.value[keyword.arg] = held if held.line == line else held.copy(args=held.args, code=held.code)
        return result

    def call(self, node, scope, depth):
        path = dotted(node.func)
        last = path.rsplit(".", 1)[-1]
        if path in ("os.getenv", "os.environ.get", "getenv", "environ.get") or last in ("getenv", "env") and len(node.args) == 2:
            default = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "default"), None)
            held = self.value(default, scope, depth) if default is not None else None
            return held.copy(source="default") if held and held.kind not in ("null", "unknown") else Val("unknown", line=node.lineno, code=path)
        if path == "dict" and not node.args:
            return self.keywords(node, scope, depth)
        if last in PASS_THROUGH:
            inner = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("default", "text")), None)
            inner = inner if inner is not None else node.func.value if isinstance(node.func, ast.Attribute) else None
            if inner is not None:
                held = self.value(inner, scope, depth)
                if held.kind != "unknown":
                    return held
        if isinstance(node.func, ast.Attribute) and last == "format":
            held = self.value(node.func.value, scope, depth)
            if held.text() is not None:
                holes = [*held.inner, *(self.hole(a, self.value(a, scope, depth), scope) for a in [*node.args, *(k.value for k in node.keywords)])]
                return Val("template", held.text(), node.lineno, inner=tuple(holes))
        if isinstance(node.func, ast.Attribute) and last == "get" and node.args:
            holder, key = self.value(node.func.value, scope, depth), self.value(node.args[0], scope, depth)
            if holder.kind == "dict" and key.kind == "str" and key.value in holder.value:
                return holder.value[key.value]
        return Val("call", path, node.lineno, code=self.code(node), once=scope.kind == "module")

    def hole(self, node, held, scope):
        """The source of what fills a gap in a text. ONCE marks values that are set when the file is loaded."""
        code = self.code(node)
        once = held.once if held.kind == "call" else scope.kind == "module"
        return (ONCE if once else "") + code + (" = " + held.code if held.code and held.code != code else "")

    def fill(self, call):
        """Reads the arguments of one call."""
        if call.kwargs is None:
            call.args = [self.value(a, call.scope) for a in call.node.args if not isinstance(a, ast.Starred)]
            call.kwargs = self.keywords(call.node, call.scope)
        return call


def dotted(node):
    """client.beta.messages.create for the callee of a call; `()` marks a call in the middle."""
    parts = []
    while True:
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Name):
            return ".".join([node.id, *reversed(parts)])
        elif isinstance(node, ast.Call):
            return ".".join([dotted(node.func) + "()", *reversed(parts)])
        elif isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Await):
            node = node.value
        else:
            return ".".join(["", *reversed(parts)])


def read_python(text, imported=None):
    """A Module, or SyntaxError. RecursionError and ValueError (null bytes) are possible too."""
    reader = _Python(text, imported)
    reader.module.reader = reader
    return reader.module


# ---------------------------------------------------------------- JavaScript and TypeScript

MODEL_KEY = r"(?:[\w-]*[_.-])?model(?:_?(?:id|name|key|slug))?|[\w]*Model(?:Id|Name)?|[A-Z0-9_]*MODEL(?:_ID|_NAME)?(?:_DEFAULT)?|modelId|modelName"
_JOIN = {"as", "in", "of", "instanceof", "satisfies", "is", "extends", "implements"}
_MODIFIER = {"private", "public", "protected", "readonly", "static", "override", "declare"}


def unescape(text):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), text) if "\\" in text else text


class _Js:
    def __init__(self, text, suffix=".ts", imported=None):
        self.tokens = t = tokenize(script_only(text, suffix), "js")
        self.module, self.imported = Module("js"), imported or {}
        self.match, self.block, self.parent = {}, [], {-1: None}
        self.names, self.changes, self.attrs, self.active, self.ends = {}, {}, {}, set(), {}
        opened, current = [], -1
        for i, token in enumerate(t):
            self.block.append(current)
            if token.kind == "op":
                if token.text in ("(", "[", "{"):
                    opened.append(i)
                    if token.text == "{":
                        self.parent[i] = current
                        current = i
                elif token.text in (")", "]", "}") and opened:
                    start = opened.pop()
                    self.match[start], self.match[i] = i, start
                    if t[start].text == "{":
                        current = self.parent[start]
                        self.block[i] = current
        self.find_names()
        self.find_calls()

    def end_of(self, start, limit=None):
        """Index after the expression that starts here."""
        if limit:
            return self.find_end(start, limit, [])
        passed = []
        end = self.find_end(start, len(self.tokens), passed)
        self.ends.update(dict.fromkeys(passed, end))  # `a = b = c`: each inner expression ends at the same place
        return end

    def find_end(self, start, size, passed):
        t, i = self.tokens, start
        while i < size:
            if i in self.ends and size == len(t):
                return self.ends[i]
            passed.append(i)
            token = t[i]
            if token.kind == "op":
                if token.text in ("(", "[", "{"):
                    i = self.match.get(i, size - 1) + 1
                    if i < size and t[i].line > t[i - 1].line and t[i].kind != "op" and t[i].text not in _JOIN:
                        return i
                    continue
                if token.text in (")", "]", "}", ";", ","):
                    return i
            following = t[i + 1] if i + 1 < size else None
            if following and following.line > token.line and following.kind != "op" and following.text not in _JOIN and token.kind != "op" and token.text not in _JOIN and token.text not in ("await", "new", "typeof", "return"):
                return i + 1
            i += 1
        return size

    def find_names(self):
        t = self.tokens
        for i, token in enumerate(t):
            following = t[i + 1] if i + 1 < len(t) else None
            previous = t[i - 1] if i else None
            if token.kind != "id" or following is None:
                if token.kind == "op" and token.text == "{" and previous and previous.kind == "op" and previous.text in (")", "=>"):
                    self.parameters(i)
                continue
            if token.text in ("const", "let", "var") and following.kind == "id":
                equals = self.equals(i + 2)
                if equals:
                    self.names.setdefault(following.text, []).append((self.block[i], equals + 1, self.end_of(equals + 1), i))
                else:
                    self.names.setdefault(following.text, []).append((self.block[i], None, None, i))
            elif token.text == "const" and following.kind == "op" and following.text == "{" or token.text == "for":
                for j in range(i + 2, min(self.match.get(i + 1, i), i + 60)):
                    if t[j].kind == "id" and (t[j + 1].text in (",", "}", "=", "of", "in") or t[j].text not in _JOIN and t[j - 1].text in ("const", "let", "var")):
                        self.names.setdefault(t[j].text, []).append((self.block[i], None, None, i))
            elif token.text == "enum" and following.kind == "id" and i + 2 < len(t) and t[i + 2].text == "{":
                self.names.setdefault(following.text, []).append((self.block[i], i + 2, self.match.get(i + 2, i + 2) + 1, i))
            elif following.kind == "op" and following.text == "=":
                if previous and previous.text == "." and i >= 2:
                    holder = t[i - 2]
                    if holder.text == "this":
                        self.attrs.setdefault(token.text, []).append((i + 2, self.end_of(i + 2)))
                    elif holder.kind == "id" and (i < 3 or t[i - 3].text != "."):
                        self.changes.setdefault(holder.text, []).append(("set", token.text, i + 2, self.end_of(i + 2), i))
                elif not previous or previous.text not in ("const", "let", "var", ".", ",", "(", ":"):
                    if previous and (previous.text in _MODIFIER or previous.text in ("{", ";", "}") and self.in_class(i)):
                        self.attrs.setdefault(token.text, []).append((i + 2, self.end_of(i + 2)))
                    else:
                        self.names.setdefault(token.text, []).append((None, i + 2, self.end_of(i + 2), i))
            elif previous and previous.text in _MODIFIER and following.text in (":", "?"):
                equals = self.equals(i + 1)
                if equals:
                    self.attrs.setdefault(token.text, []).append((equals + 1, self.end_of(equals + 1)))
            elif following.text == "." and i + 3 < len(t) and t[i + 2].text in ("push", "unshift", "splice", "shift", "pop") and t[i + 3].text == "(" and (not previous or previous.text != "."):
                self.changes.setdefault(token.text, []).append((t[i + 2].text, None, i + 4, self.match.get(i + 3, i + 4), i))

    def in_class(self, i):
        block = self.block[i]
        if block < 0:
            return False
        for j in range(block - 1, max(block - 14, -1), -1):
            if self.tokens[j].text == "class":
                return True
            if self.tokens[j].text in (";", "}", ")", "=", "=>"):
                return False
        return False

    def equals(self, i):
        """The `=` after an optional type annotation."""
        t, stop = self.tokens, min(i + 80, len(self.tokens))
        if i < stop and t[i].text == "!":
            i += 1
        if i < stop and t[i].text == "=":
            return i
        if i >= stop or t[i].text not in (":", "?"):
            return None
        angle = 0
        while i < stop:
            text = t[i].text
            if t[i].kind == "op":
                if text in ("(", "[", "{"):
                    i = self.match.get(i, stop)
                elif text == "=" and not angle:
                    return i
                elif text in (";", ",", ")", "}") and not angle:
                    return None
                angle += (text == "<") - (text == ">")
            i += 1
        return None

    def parameters(self, brace):
        """Names and defaults in the parentheses before a function body."""
        t, i = self.tokens, brace - 1
        if t[i].text == "=>":
            i -= 1
            if t[i].kind == "id":
                self.names.setdefault(t[i].text, []).append((brace, None, None, i))
                return
        while i > 0 and t[i].text != ")" and brace - i < 40 and t[i].text not in (";", "{", "}", "("):
            i -= 1  # a return type
        if t[i].text != ")" or i not in self.match:
            return
        start = self.match[i]
        if start and t[start - 1].text in ("if", "for", "while", "switch", "catch"):
            return
        for part_start, part_end in self.parts(start + 1, i):
            j = part_start
            while j < part_end and t[j].text in _MODIFIER:
                j += 1
            if j < part_end and t[j].kind == "id":
                equals = self.equals(j + 1)
                has = equals and equals < part_end
                self.names.setdefault(t[j].text, []).append((brace, equals + 1 if has else None, part_end if has else None, j))
            elif j < part_end and t[j].text == "{":
                for a, b in self.parts(j + 1, self.match.get(j, j + 1)):
                    if t[a].kind == "id":
                        equals = next((k for k in range(a + 1, b) if t[k].text == "="), None)
                        name = t[equals - 1] if equals else t[b - 1]
                        self.names.setdefault(name.text, []).append((brace, equals + 1 if equals else None, b if equals else None, a))

    def parts(self, start, end):
        """(start, end) of the pieces between top-level commas."""
        result, i, begin = [], start, start
        while i < end:
            if self.tokens[i].kind == "op" and self.tokens[i].text in ("(", "[", "{"):
                i = self.match.get(i, end)
            elif self.tokens[i].kind == "op" and self.tokens[i].text == ",":
                if i > begin:
                    result.append((begin, i))
                begin = i + 1
            i += 1
        if end > begin:
            result.append((begin, end))
        return result

    def find_calls(self):
        t = self.tokens
        for i, token in enumerate(t):
            if token.kind == "str":
                self.module.strings.append((token.text, token.line, self.label(i)))
            if token.kind == "op" and token.text == "(" and i and i in self.match and (t[i - 1].kind == "id" or t[i - 1].text == ">"):
                head = i - 1
                if t[head].text == ">":  # type arguments
                    depth = 0
                    while head > max(0, i - 40):
                        depth += (t[head].text == ">") - (t[head].text == "<")
                        head -= 1
                        if depth == 0:
                            break
                    if t[head].kind != "id":
                        continue
                path, first = self.path_back(head)
                if path in ("if", "for", "while", "switch", "catch", "function", "return"):
                    continue
                self.module.calls.append(Call(path, None, None, t[i].line, self.target(first), (i, self.match[i]), i, t[self.match[i]].line))
            elif token.kind == "op" and token.text == "{" and i in self.match and self.is_object(i):
                self.module.dicts.append((i, self.match[i] + 1))

    def is_object(self, i):
        t = self.tokens
        if not i or t[i - 1].text not in ("=", "(", "[", ",", ":", "return", "?", "??", "||", "&&", "=>", "...", "default"):
            return False
        return i + 2 < len(t) and (t[i + 1].text in ("...", "[", "}") or t[i + 2].text in (":", ",", "}", "("))

    def own_keys(self, i):
        """The keys that this object literal itself has, without reading the values."""
        t, stop = self.tokens, self.match.get(i, i)
        return {t[a].text for a, b in self.parts(i + 1, stop) if t[a].kind in ("id", "str") and (b - a == 1 or t[a + 1].text == ":")}

    def label(self, i):
        """The setting name in `model: "x"`, `const MODEL = env ?? "x"`, or an empty string."""
        t, j = self.tokens, i - 1
        if i + 1 < len(t) and t[i + 1].text == ":" and i and t[i - 1].text in ("{", ","):
            return "<key>"
        steps = 0
        while j > 0 and steps < 14 and (t[j].kind == "id" or t[j].text in (".", "?.", "??", "||", "?", "(", "!")):
            if t[j].text in ("return", "case", "typeof") or t[j].text == "(" and (not j or t[j - 1].kind == "id" and t[j - 1].text not in ("env", "getenv")):
                return ""
            j, steps = j - 1, steps + 1
        if j < 1 or t[j].text not in ("=", ":"):
            return ""
        mark, j = t[j].text, j - 1
        if mark == "=" and t[j].kind == "id":
            for k in range(j, max(j - 12, 0), -1):  # const NAME: string =
                if t[k].text in ("const", "let", "var", "this", *_MODIFIER):
                    name = t[k + 2] if t[k].text == "this" and k + 2 < len(t) else t[k + 1]
                    return name.text if name.text not in _MODIFIER else t[k + 2].text
                if t[k].text in (";", "{", "}", "(", ","):
                    break
            return t[j].text
        name = t[j].text if t[j].kind in ("id", "str") else ""
        if name and not re.fullmatch(MODEL_KEY, name, re.I):
            block = self.block[i]
            if block > 1 and t[block].text == "{":
                for k in range(block - 1, max(block - 14, 0), -1):  # const MODELS: Record<...> = { fast: "x" }
                    if t[k].text in ("const", "let", "var"):
                        return t[k + 1].text + "[]"
                    if t[k].text in (";", "{", "}", "("):
                        break
        return name

    def path_back(self, i):
        """The dotted path that ends at token i, and its first index."""
        t, parts = self.tokens, []
        while i >= 0:
            if t[i].kind != "id":
                break
            parts.append(t[i].text)
            if i >= 1 and t[i - 1].text in (".", "?.", "!"):
                i -= 2 if t[i - 1].text != "!" else 1
                while i >= 0 and t[i].text in ("!", "?"):
                    i -= 1
                if i >= 0 and t[i].text in (")", "]"):
                    start = self.match.get(i)
                    if start is None:
                        break
                    if t[i].text == ")" and start and t[start - 1].kind == "id":
                        inner, first = self.path_back(start - 1)
                        return ".".join([inner + "()", *reversed(parts)]), first
                    i = start - 1
                    if i < 0 or t[i].kind != "id":
                        parts.append("")
                        i = start
                        break
                continue
            i -= 1
            break
        first = i + 1
        while first >= 1 and t[first - 1].text in ("new", "await", "void"):
            first -= 1
        return ".".join(reversed(parts)), first

    def target(self, first):
        t = self.tokens
        while first >= 1 and t[first - 1].text in ("(", "await", "new"):
            first -= 1
        if first >= 2 and t[first - 1].text == "=":
            for k in range(first - 2, max(first - 14, -1), -1):
                if t[k].text in ("const", "let", "var") and t[k + 1].kind == "id":
                    return t[k + 1].text
                if t[k].text in (";", "{", "}"):
                    break
            return t[first - 2].text if t[first - 2].kind == "id" else ""
        return ""

    # -- values

    def lookup(self, name, at, depth):
        unknown = Val("unknown", line=self.tokens[at].line, code=name)
        entries = self.names.get(name)
        if not entries:
            return self.imported[name].copy() if name in self.imported else unknown
        block, blocks = self.block[at], []
        while block is not None:
            blocks.append(block)
            block = self.parent.get(block)
        nearest = next((b for b in blocks if any(e[0] == b for e in entries)), None)
        # The declaration in the nearest block, and every plain `name = value` that can see that block.
        chosen = [e for e in entries if e[0] == nearest or e[0] is None and nearest in self.chain(e[3])] if nearest is not None else []
        if not chosen or len(chosen) == 1 and chosen[0][1] is None or (name, at) in self.active:
            return unknown.copy(source="parameter")
        self.active.add((name, at))
        try:
            values = [self.value(e[1], e[2], depth) for e in chosen if e[1] is not None]
        finally:
            self.active.discard((name, at))
        if not values:
            return unknown
        held = values[0] if len(values) == 1 else Val("choice", values, values[0].line, sure=False)
        if any(e[0] in self.parent and e[0] is not None and e[0] >= 0 and e[3] < e[0] for e in chosen):
            held = held.copy(source="default")
        for how, key, start, end, where in self.changes.get(name, []):
            if nearest not in self.chain(where):
                continue
            conditional = self.block[where] != self.block[at] or where > at
            if held.kind == "dict" and how == "set":
                if where < at or self.block[where] != self.block[at]:
                    held = merge(held, Val("dict", {key: self.value(start, end, depth)}, self.tokens[where].line), not conditional)
            elif held.kind == "list":
                if how == "push" and not conditional and end > start:
                    held = held.copy(value=[*held.value, *(self.value(a, b, depth) for a, b in self.parts(start, end))])
                elif where < at or self.block[where] != self.block[at]:
                    held = held.copy(value=[*held.value, Val("unknown")], opened=True)
        return held

    def chain(self, i):
        block, found = self.block[i], set()
        while block is not None:
            found.add(block)
            block = self.parent.get(block)
        return found

    def in_function(self, i):
        block = self.block[i]
        while block is not None and block > 0:
            if self.tokens[block - 1].text in (")", "=>") or self.in_class(i):
                return True
            block = self.parent.get(block)
        return False

    def source(self, start, end):
        return " ".join(x.text for x in self.tokens[start:min(end, start + 40)])

    def value(self, start, end, depth=0):
        t = self.tokens
        while end - start > 1 and t[end - 1].text in ("!", ";"):
            end -= 1
        if start >= end or depth > DEPTH:
            return Val("unknown", line=t[min(start, len(t) - 1)].line if t else 0)
        first = t[start]
        line, unknown = first.line, Val("unknown", line=first.line, code=self.source(start, end))
        cut = self.top_level(start, end, ("as", "satisfies"))
        if cut and cut > start:
            return self.value(start, cut, depth + 1)
        if first.text == "await":
            return self.value(start + 1, end, depth + 1)
        question = self.top_level(start, end, ("?",))
        if question:
            colon = self.top_level(question + 1, end, (":",))
            if colon:
                return Val("choice", [self.value(question + 1, colon, depth + 1), self.value(colon + 1, end, depth + 1)], line, sure=False, code=self.source(start, end))
        either = self.top_level(start, end, ("??", "||"))
        if either:
            parts = [self.value(start, either, depth + 1), self.value(either + 1, end, depth + 1)]
            known = [o for p in parts for o in ([p] if p.kind not in ("unknown", "null", "call") else [])]
            if len(known) == 1:
                return known[0].copy(source="default")
            return Val("choice", known, line, sure=False) if known else unknown
        both = self.top_level(start, end, ("&&",))
        if both:
            return self.value(both + 1, end, depth + 1).copy(sure=False)
        plus = self.top_level(start, end, ("+",))
        if plus:
            left, right = self.value(start, plus, depth + 1), self.value(plus + 1, end, depth + 1)
            if left.text() is not None or right.text() is not None:
                holes = [*left.inner, *right.inner, *(v.code for v in (left, right) if v.text() is None)]
                return Val("template" if holes else "str", (left.text() or "") + (right.text() or ""), line, inner=tuple(holes))
            return unknown
        times = self.top_level(start, end, ("*",))
        if times:
            left, right = self.value(start, times, depth + 1), self.value(times + 1, end, depth + 1)
            return Val("num", left.value * right.value, line) if left.kind == right.kind == "num" else unknown
        if first.kind == "op" and first.text == "(" and self.match.get(start) == end - 1:
            return self.value(start + 1, end - 1, depth + 1)
        if first.kind == "op" and first.text == "{" and self.match.get(start) == end - 1:
            return self.object(start, end, depth + 1)
        if first.kind == "op" and first.text == "[" and self.match.get(start) == end - 1:
            items, opened = [], False
            for a, b in self.parts(start + 1, end - 1):
                if t[a].text == "...":
                    held = self.value(a + 1, b, depth + 1)
                    items += held.items()
                    opened = opened or held.kind != "list" or held.opened
                    if held.kind != "list":
                        items.append(Val("unknown", line=t[a].line, code=self.source(a, b)))
                else:
                    items.append(self.value(a, b, depth + 1))
            return Val("list", items, line, opened=opened)
        if end - start == 1:
            if first.kind == "str":
                if first.inner:
                    holes = []
                    for part in split(list(first.inner)):
                        name = part[0].text if part and part[0].kind == "id" else ""
                        held = self.lookup(name, start, depth + 1) if len(part) == 1 and name in self.names else None
                        once = held.once if held is not None and held.kind == "call" else not self.in_function(start)
                        holes.append((ONCE if once else "") + " ".join(x.text for x in part) + (" = " + held.code if held is not None and held.code else ""))
                    return Val("template", unescape(first.text), line, inner=tuple(holes))
                return Val("str", unescape(first.text), line)
            if first.kind == "num":
                try:
                    number = first.text.replace("_", "")
                    return Val("num", int(number) if number.isdigit() else float(number), line)
                except ValueError:
                    return unknown
            if first.text in ("true", "false"):
                return Val("bool", first.text == "true", line)
            if first.text in ("null", "undefined"):
                return Val("null", None, line)
            if first.kind == "id":
                return self.lookup(first.text, start, depth + 1)
        if first.text == "-" and end - start == 2 and t[start + 1].kind == "num":
            held = self.value(start + 1, end, depth + 1)
            return held.copy(value=-held.value) if held.kind == "num" else unknown
        return self.access(start, end, depth + 1, unknown)

    def access(self, start, end, depth, unknown):
        """a.b.c, a["b"], new X(...), f(...)."""
        t, i = self.tokens, start
        if t[i].text == "new":
            i += 1
        if i >= end or t[i].kind != "id":
            return unknown
        path, held = [t[i].text], None
        if t[i].text == "this" and i + 2 < end and t[i + 1].text == ".":
            entries = self.attrs.get(t[i + 2].text, [])
            if i + 3 == end and len(entries) == 1 and ("this", t[i + 2].text) not in self.active:
                self.active.add(("this", t[i + 2].text))
                try:
                    return self.value(*entries[0], depth)
                finally:
                    self.active.discard(("this", t[i + 2].text))
            return unknown
        if t[start].text != "new":
            held = self.lookup(t[i].text, i, depth)
        i += 1
        while i < end:
            if t[i].text in (".", "?.") and i + 1 < end and t[i + 1].kind == "id":
                path.append(t[i + 1].text)
                if held is not None:
                    held = held.value.get(t[i + 1].text) if held.kind == "dict" else None
                i += 2
            elif t[i].text == "[" and i in self.match:
                key = self.value(i + 1, self.match[i], depth)
                if held is not None and held.kind == "dict" and key.kind != "str" and held.value and not held.opened and all(v.kind == "str" for v in held.value.values()):
                    held = Val("choice", list(held.value.values()), t[i].line, sure=False)
                else:
                    held = held.value.get(key.value) if held is not None and held.kind == "dict" and key.kind == "str" else None
                i = self.match[i] + 1
            elif t[i].text == "!":
                i += 1
            elif t[i].text == "(" and i in self.match:
                name = ".".join(path)
                if self.match[i] == end - 1:
                    return Val("call", name, unknown.line, code=unknown.code, args=(i, end - 1), once=not self.in_function(start))
                path[-1] += "()"
                held = None
                i = self.match[i] + 1
            else:
                return unknown
        if held is None and len(path) > 1 and path[-1] in self.imported and re.search(r"model", path[-1], re.I):
            return self.imported[path[-1]].copy()
        return held if held is not None and held.kind != "unknown" else unknown

    def object(self, start, end, depth):
        t, result = self.tokens, Val("dict", {}, self.tokens[start].line)
        for a, b in self.parts(start + 1, end - 1):
            if t[a].text == "...":
                result = merge(result, self.value(a + 1, b, depth))
            elif b - a == 1 and t[a].kind == "id":
                result.value[t[a].text] = self.lookup(t[a].text, a, depth).copy()
            elif t[a].kind in ("id", "str", "num") and a + 1 < b and t[a + 1].text == ":":
                held = self.value(a + 2, b, depth)
                result.value[t[a].text] = held if held.line else held.copy(line=t[a].line)
            elif t[a].kind in ("id", "str") and a + 1 < b and t[a + 1].text == "=":  # an enum member
                result.value[t[a].text] = self.value(a + 2, b, depth)
            elif t[a].kind == "id" and a + 1 < b and t[a + 1].text in ("(", "<") or t[a].text in ("async", "get", "set"):
                name = t[a + 1].text if t[a].text in ("async", "get", "set") and a + 1 < b else t[a].text
                result.value[name] = Val("call", "function", t[a].line)
            else:
                result.opened = True
        return result

    def top_level(self, start, end, texts):
        t, i = self.tokens, start
        while i < end:
            if t[i].kind == "op" and t[i].text in ("(", "[", "{"):
                i = self.match.get(i, end)
            elif t[i].text in texts and t[i].kind in ("op", "id") and i > start:
                return i
            elif t[i].kind == "op" and t[i].text == "=>":
                return None
            i += 1
        return None

    def fill(self, call):
        if call.kwargs is None:
            start, end = call.scope
            call.args = [self.value(a, b) for a, b in self.parts(start + 1, end)]
            call.kwargs = call.args[0] if call.args and call.args[0].kind == "dict" else Val("dict", {}, call.line, opened=bool(call.args))
        return call


def read_js(text, suffix=".ts", imported=None):
    reader = _Js(text, suffix, imported)
    reader.module.reader = reader
    return reader.module


__all__ = ["Call", "HOLE", "MODEL_KEY", "Module", "ONCE", "Plain", "Tok", "Val", "closing", "dotted", "merge", "plain", "read_js", "read_python"]
