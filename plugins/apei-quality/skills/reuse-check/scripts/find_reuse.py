#!/usr/bin/env python3
"""Shows which helpers exist before you write one, and finds copies and unused functions afterwards.

    find_reuse.py --index src lib               one line per function and class: read this before you write code
    find_reuse.py --index src --match date      only the ones with this word in the name, signature, or path
    find_reuse.py                               check uncommitted work for copies and functions nobody uses
    find_reuse.py --base main                   check everything this branch added
    find_reuse.py --compare a/order.py b/bill.py    two files or folders, function by function: before you merge them

Exit code: 0 = checked (or the index was printed), 1 = a MEDIUM finding with --strict, 2 = nothing could be
checked. Runs nothing. Standard library only.
"""

import argparse
import ast
import functools
import re
import subprocess
import sys
import zlib
from collections import Counter, deque, namedtuple
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
import compare_code
from apei_code import KEYWORDS, TEST_PATH, is_generated, language_of, tokenize
from apei_report import Report, add_arguments, added_lines, git, merge_base, one_line, read_text, walk, write

Definition = namedtuple("Definition", "name line signature kind owner exported marked parameters")

DEFINES = {"go": "func", "rust": "fn", "kotlin": "fun", "swift": "func", "ruby": "def", "php": "function", "solidity": "function",
           "scala": "def", "js": "function", "ts": "function"}
OWNERS = {"class", "struct", "interface", "trait", "impl", "object", "contract", "library", "enum", "extension", "actor", "protocol", "record", "mixin"}
TYPED = {"java", "csharp", "dart", "cpp", "c"}
FAMILY = {"ts": "js", "c": "cpp"}
CALLED_BY_NAME = re.compile(
    r"^(main|init|setup|teardown|handler|default|run|register|activate|deactivate|up|down|upgrade|downgrade|loader|action|middleware|proxy|config|configure|plugin|install"
    r"|GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|get(Static|ServerSide)\w+|generate\w+|pytest_\w+|on_?[A-Z]\w*|test_?\w*|Test\w*|Benchmark\w*|Example\w*|Fuzz\w*|__\w+__)$")
CALLED_BY_PATH = re.compile(r"(^|/)(migrations?|alembic|benches|benchmarks?|playground|stories|examples?|docs?)/|(^|/)(setup|noxfile|tasks|fabfile|conftest|gulpfile|\w+\.config)\.\w+$|\.(stories|d)\.\w+$", re.I)
SIDE_PATH = re.compile(r"(^|/)(benches|benchmarks?|examples?|docs?|samples?|mocks?|stories|playgrounds?|migrations)/", re.I)
WINDOW, STEP = 40, 16  # tokens that have to match before a place is looked at more closely, and how many places share one hash
COMMON = 8  # a shape that stands in more places than this is the habit of the project, so only equal text counts
BASE, MODULUS = 1_000_003, (1 << 61) - 1


# --- definitions --------------------------------------------------------------------------------------

def python_definitions(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    public = {e.value for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets)
              and isinstance(node.value, (ast.List, ast.Tuple)) for e in node.value.elts if isinstance(e, ast.Constant)}
    found = []

    def visit(body, owner):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                arguments = ast.unparse(node.args)
                count = len(node.args.args) + len(node.args.posonlyargs) + len(node.args.kwonlyargs)
                back = f" -> {ast.unparse(node.returns)}" if node.returns else ""
                word = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                found.append(Definition(node.name, node.lineno, f"{word} {node.name}({arguments}){back}", "function", owner,
                                        node.name in public or not node.name.startswith("_"), bool(node.decorator_list), count))
            elif isinstance(node, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in node.bases)
                found.append(Definition(node.name, node.lineno, f"class {node.name}" + (f"({bases})" if bases else ""), "class", owner,
                                        not node.name.startswith("_"), bool(node.decorator_list), 0))
                visit(node.body, node.name)
            elif isinstance(node, (ast.If, ast.Try)):
                visit(node.body + node.orelse, owner)
    visit(tree.body, "")
    return found


def ruby_definitions(text):
    """Ruby has no braces: the indentation of `class` and `def` shows what belongs to what."""
    tokens, found, owners = tokenize(text, "ruby"), [], []  # owners: [column, name, private]
    for index, token in enumerate(tokens[:-1]):
        if index and tokens[index - 1].line == token.line or token.text not in ("class", "module", "def", "private", "protected", "public"):
            continue
        column, after = token.start - text.rfind("\n", 0, token.start) - 1, tokens[index + 1]
        while owners and owners[-1][0] >= column:
            owners.pop()
        same_line = after.line == token.line
        if token.text in ("class", "module") and same_line and after.kind == "name":
            name, at = after.text, index + 1
            while at + 2 < len(tokens) and tokens[at + 1].text == "::":
                at += 2
                name = tokens[at].text
            found.append(Definition(name, token.line, one_line(text.split("\n")[token.line - 1]), "class", owners[-1][1] if owners else "", True, False, 0))
            owners.append([column, name, False])
        elif token.text in ("private", "protected", "public") and not same_line and owners:
            owners[-1][2] = token.text != "public"
        elif token.text == "def" and same_line and after.kind == "name":
            at = index + 1
            while at + 2 < len(tokens) and tokens[at + 1].text == "." and tokens[at + 2].kind == "name":
                at += 2
            end = matching(tokens, at + 1) if at + 1 < len(tokens) and tokens[at + 1].text == "(" and tokens[at + 1].line == token.line else at
            found.append(Definition(tokens[at].text, token.line, one_line(text[token.start:tokens[end].start + len(tokens[end].text)], 150), "function",
                                    owners[-1][1] if owners else "", not (owners and owners[-1][2]), False, parameter_count(tokens, at) if end > at else 0))
    return found


def token_definitions(text, lang):
    tokens = without_tests(tokenize(text, lang), lang)
    lines, found, owners, depth = text.split("\n"), [], [], 0
    pending = None
    for index, token in enumerate(tokens):
        value = token.text
        if token.kind == "op":
            if value == "{":
                if pending is None and not depth and lang in ("js", "ts"):
                    pending = object_name(tokens, index)
                if pending is not None:
                    owners.append((pending, depth))
                    pending = None
                depth += 1
            elif value == "}":
                depth -= 1
                if owners and owners[-1][1] >= depth:
                    owners.pop()
            elif value == ";" and pending is not None:
                pending = None
            continue
        if token.kind != "name":
            continue
        before = tokens[index - 1] if index else None
        after = tokens[index + 1] if index + 1 < len(tokens) else None
        if value in OWNERS and after and (after.kind == "name" or value == "impl") and not (before and before.text in (".", "::", ":")):
            name = after.text
            if value == "impl":
                names = [t.text for t in tokens[index + 1:index + 30]]
                stop = names.index("{") if "{" in names else len(names)
                names = names[names.index("for") + 1:stop] if "for" in names[:stop] else names[:stop]
                name = next((n for n in names if re.match(r"[A-Z]", n)), name)
            pending = name
            if value != "impl":
                start = modifiers(tokens, index)
                found.append(Definition(name, token.line, signature(text, tokens, start, index + 1), "class", owners[-1][0] if owners else "", True, False, 0))
            continue
        name_at = None
        if value == DEFINES.get(lang) and after:
            name_at = index + 1
            if lang == "go" and after.text == "(":
                name_at = matching(tokens, index + 1) + 1
            if lang in ("js", "ts") and after.text == "*":
                name_at += 1
            if lang == "rust" and before and before.text in (":", "(", "<", ",", "=", "&", "->"):
                continue
            if lang == "php" and before and before.text == "use":
                continue
            if lang == "kotlin":
                while name_at + 2 < len(tokens) and tokens[name_at + 1].text in (".", "?."):
                    name_at += 2
            if name_at >= len(tokens) or tokens[name_at].kind != "name":
                continue
        elif lang in ("js", "ts") and value in ("const", "let", "var") and after and after.kind == "name" and arrow(tokens, index + 2):
            name_at = index + 1
        elif lang in TYPED | {"js", "ts"} and after and after.text == "(" and before is not None and method(tokens, index, lang, owners, depth):
            name_at = index
        if name_at is None:
            continue
        name, start = tokens[name_at], modifiers(tokens, min(index, name_at))
        words = [t.text for t in tokens[start:name_at]]
        owner = owners[-1][0] if owners else ""
        if lang == "go" and tokens[index + 1].text == "(":
            owner = next((t.text for t in reversed(tokens[index + 2:name_at - 1]) if t.kind == "name"), "")
        exported = {"go": name.text[:1].isupper(), "rust": "pub" in words, "js": "export" in words, "ts": "export" in words, "swift": "public" in words or "open" in words,
                    "kotlin": "private" not in words and "internal" not in words}.get(lang, "private" not in words)
        if lang in ("js", "ts") and not owner and depth:
            owner = "?"  # a function inside another function
        above = next((lines[n].strip() for n in range(tokens[start].line - 2, max(-1, tokens[start].line - 4), -1) if lines[n].strip()), "")
        marked = bool(re.match(r"@|#\[|\[\w|//export|//go:", above)) or start > 0 and tokens[start - 1].text == "@"
        found.append(Definition(name.text, name.line, signature(text, tokens, start, name_at), "function", owner, exported, marked, parameter_count(tokens, name_at)))
    return found


def without_tests(tokens, lang):
    """Rust keeps unit tests in `mod tests { ... }` inside the source file."""
    if lang != "rust":
        return tokens
    kept, index = [], 0
    while index < len(tokens):
        if tokens[index].text == "mod" and index + 2 < len(tokens) and tokens[index + 1].text in ("tests", "test") and tokens[index + 2].text == "{":
            index = matching(tokens, index + 2, len(tokens)) + 1
            continue
        kept.append(tokens[index])
        index += 1
    return kept


def matching(tokens, index, limit=3000):
    depth = 0
    for at in range(index, min(len(tokens), index + limit)):
        depth += (tokens[at].text in ("(", "[", "{")) - (tokens[at].text in (")", "]", "}"))
        if not depth:
            return at
    return min(len(tokens), index + limit) - 1


def arrow(tokens, index):
    """True when `= (a, b) =>`, `= async x =>`, or `= function` follows at index. A type annotation may come first."""
    limit = min(len(tokens), index + 60)
    while index < limit and tokens[index].text != "=":
        if tokens[index].text in (";", ")", "}", ",", "of", "in"):
            return False
        index = matching(tokens, index) + 1 if tokens[index].text in ("(", "[", "{") else index + 1
    index += 1
    if index < limit and tokens[index].text == "async":
        index += 1
    if index >= limit:
        return False
    if tokens[index].text == "function":
        return True
    if tokens[index].text == "(":
        end = matching(tokens, index) + 1
        while end < min(len(tokens), index + 200) and tokens[end].text not in ("=>", ";", ",", ")", "{") and tokens[end].line <= tokens[index].line + 40:
            end += 1
            if tokens[end - 1].text == ":" and end < len(tokens) and tokens[end].text == "{":
                end = matching(tokens, end) + 1
        return end < len(tokens) and tokens[end].text == "=>"
    return tokens[index].kind == "name" and index + 1 < len(tokens) and tokens[index + 1].text == "=>"


def object_name(tokens, index):
    """The name of the object that opens at index: `const api = {`, `export default {`. None for any other bracket."""
    if tokens[index - 1].text == "default" and index:
        return "default"
    if not index or tokens[index - 1].text != "=":
        return None
    for at in range(index - 2, max(-1, index - 25), -1):
        if tokens[at].text in ("const", "let", "var"):
            return tokens[at + 1].text
        if tokens[at].text in (";", "}"):
            return None
    return None


def method(tokens, index, lang, owners, depth):
    """True when `name(...)` at index is a definition with a body and not a call."""
    if tokens[index].text in KEYWORDS and not (lang in ("js", "ts") and owners and owners[-1][1] == depth - 1):
        return False  # in a class body even `delete(...) {` is a method
    before = tokens[index - 1]
    inside = bool(owners) and owners[-1][1] == depth - 1
    if lang in ("js", "ts"):
        if not inside or before.text in (".", "=", "(", "return", "new", ":", "?"):
            return False
    elif lang in ("java", "csharp", "dart"):
        if not inside or before.kind != "name" and before.text not in (">", "]", "?") or before.text in KEYWORDS - {"void", "object", "var", "async", "static"}:
            return False
    elif depth and not inside or before.kind != "name" and before.text not in ("*", "&", ">") or before.text in ("return", "else", "new"):
        return False
    end = matching(tokens, index + 1) + 1
    for at in range(end, min(len(tokens), end + 25)):
        if tokens[at].text == "{" or tokens[at].text == "=>" and lang in ("csharp", "dart"):
            return True
        if tokens[at].text in (";", "}", "=", ")") or tokens[at].text == "," and "throws" not in [t.text for t in tokens[end:at]] and lang == "java":
            return False
    return False


def modifiers(tokens, index):
    """The index where the words before a definition start, on the same line."""
    while index > 0 and tokens[index - 1].line == tokens[index].line and tokens[index - 1].text not in (";", "{", "}", ")", ","):
        index -= 1
    return index


def signature(text, tokens, start, name_at):
    end = name_at + 1
    if end < len(tokens) and tokens[end].text in ("<", "["):  # generic parameters
        while end < min(len(tokens), name_at + 40) and tokens[end].text != "(":
            end += 1
    last = matching(tokens, end) if end < len(tokens) and tokens[end].text == "(" else name_at
    while last + 1 < len(tokens) and tokens[last + 1].text not in ("{", "=>", ";", "}", "=") and tokens[last + 1].line == tokens[last].line and last < name_at + 400:
        last += 1
        if tokens[last].text == "(":
            last = matching(tokens, last)
    return one_line(text[tokens[start].start:tokens[last].start + len(tokens[last].text)], 150)


def parameter_count(tokens, name_at):
    at = name_at + 1
    while at < min(len(tokens), name_at + 40) and tokens[at].text not in ("(", "{", ";"):
        at += 1
    if at >= len(tokens) or tokens[at].text != "(":
        return 0
    end = matching(tokens, at)
    if end == at + 1:
        return 0
    commas, step = 1, at + 1
    while step < end:
        if tokens[step].text in ("(", "[", "{"):
            step = matching(tokens, step)
        elif tokens[step].text == "," and step + 1 < end:
            commas += 1
        step += 1
    return commas


def definitions(text, lang):
    return python_definitions(text) if lang == "python" else ruby_definitions(text) if lang == "ruby" else token_definitions(text, lang)


def shown(item):
    """The signature with the class in front of the name."""
    if item.kind == "class" or not item.owner:
        return item.signature
    return re.sub(rf"(?<![\w$]){re.escape(item.name)}(?![\w$])", lambda m: f"{item.owner}.{item.name}", item.signature, count=1)


def is_test(text, item):
    """Rust and Java can keep tests inside the source file."""
    above = text.split("\n")[max(0, item.line - 4):item.line - 1]
    return any(re.match(r"\s*(#\[(\w+::)*test\b|@(Test|ParameterizedTest)\b)", line) for line in above)


# --- the index ----------------------------------------------------------------------------------------

def print_index(args, root, report):
    words = [w.lower() for w in args.match]
    rows, files, total = [], 0, 0
    names = [n for n in walk(root) if language_of(n) and not TEST_PATH.search(n)]
    wanted = [relative(root, Path(args.root), p) for p in args.index]
    if None in wanted:
        report.skip(args.index[wanted.index(None)], "does not exist in this project")
        return report.finish(args)
    for name in names:
        if not any(w in ("", ".") or name == w or name.startswith(w + "/") for w in wanted):
            continue
        text = read_text(root / name, 2_000_000)
        if text is None or is_generated(name, text):
            continue
        found = definitions(text, language_of(name))
        if found is None:
            report.skip(name, "could not be parsed", incomplete=False)
            continue
        files += 1
        found = [d for d in found if not is_test(text, d)]
        kept = [d for d in found if not (d.name.startswith("__") or d.name == "constructor" or d.owner == "?") and (args.private or d.exported or not d.owner)]  # the owner "?" is a function body
        if words:
            kept = [d for d in kept if any(w in f"{name} {d.owner} {d.signature}".lower() for w in words)]
        total += len(kept)
        if kept:
            rows.append(name)
            rows += [f"  {d.line}: {shown(d)}" for d in kept]
    if not files:
        report.skip(", ".join(args.index), "no source files in a language this script knows")
        return report.finish(args)
    if rows:
        apei_report.say("\n".join(rows[:args.lines]))
    if len(rows) > args.lines:
        write(f"... {len(rows) - args.lines} more lines. Narrow the paths, use --match WORD, or raise --lines.")
    write(f"reuse-check: {total} definitions in {files} files{' match ' + ' or '.join(args.match) if words else ''}. Tests and generated files are left out.")
    return 0


def relative(root, here, path):
    full = (here / path).resolve()
    if not full.exists() or not full.is_relative_to(root):
        return None
    return full.relative_to(root).as_posix()


# --- copies -------------------------------------------------------------------------------------------

class Source:
    """The tokens of a file as comparable numbers. Names, numbers, and strings each count as one kind."""

    def __init__(self, text, lang):
        self.tokens = without_imports(without_tests(tokenize(text, lang), lang), lang)
        self.ids = [zlib.crc32({"string": '"', "number": "0", "regex": "/"}.get(t.kind, t.text if t.kind == "op" or t.text in KEYWORDS else "x").encode()) + 1
                    for t in self.tokens]

    def text_at(self, position):
        return hash(tuple(t.text for t in self.tokens[position:position + WINDOW]))

    def seeds(self):
        """(position, hash) for some runs of WINDOW tokens: the smallest hash of every STEP neighbours (winnowing).
        Two files that share WINDOW + STEP - 1 tokens always share a seed, and most positions need no storage."""
        ids, value, top = self.ids, 0, pow(BASE, WINDOW - 1, MODULUS)
        if len(ids) < WINDOW:
            return
        recent, last, seen = deque(), -1, {}  # hashes that can still be the smallest, in rising order
        for index, number in enumerate(ids):
            if index >= WINDOW:
                value -= ids[index - WINDOW] * top
            value = (value * BASE + number) % MODULUS
            start = index - WINDOW + 1
            if start < 0:
                continue
            while recent and recent[-1][1] >= value:
                recent.pop()
            recent.append((start, value))
            if recent[0][0] <= start - STEP:
                recent.popleft()
            if (start >= STEP - 1 or index == len(ids) - 1) and recent[0][0] != last:
                last, found = recent[0]
                if last - seen.get(found, -WINDOW - 1) > WINDOW:  # a shape that repeats itself at once is a table or a list
                    yield last, found
                seen[found] = last


def without_imports(tokens, lang):
    kept, index = [], 0
    while index < len(tokens):
        token = tokens[index]
        first = index == 0 or tokens[index - 1].line < token.line
        words = [t.text for t in tokens[index:index + 3]] if first else []
        starts = first and (words[0] in ("import", "package", "using", "pragma", "namespace") or words[0] == "from" and lang == "python" or words[0] == "use" and lang in ("rust", "php")
                            or words[:2] in (["pub", "use"], ["export", "*"]) or words[0] == "export" and lang in ("js", "ts") and words[1:2] == ["{"])
        starts = starts and not (words[1:2] == ["("] and lang not in ("go", "python"))
        requires = first and lang in ("js", "ts") and words[0] in ("const", "let", "var") and any(
            t.text == "require" for t in tokens[index:index + 25] if t.line == token.line)
        if not starts and not requires:
            kept.append(token)
            index += 1
            continue
        depth, line = 0, token.line
        while index < len(tokens) and (depth > 0 or tokens[index].line == line or tokens[index].text == "from" and lang in ("js", "ts")):
            depth += (tokens[index].text in ("(", "{")) - (tokens[index].text in (")", "}"))
            line = tokens[index].line
            index += 1
    return kept


CONTROL = frozenset("if for while return elif case switch match try catch except throw raise foreach when guard".split())


def looks_like_data(tokens):
    """Tables, option lists, markup, and long runs of the same shape: repeating them is normal."""
    texts = [t.text for t in tokens]
    code = sum(t.kind == "op" and t.text in ("=", "=>", "==", "===", "!=", "!==", "<=", ">=", "&&", "||", "+", "-", "*", "/", "%", ":=", "+=", "-=", "?", "!", "->")
               or t.text in ("if", "for", "while", "return", "else", "elif", "case", "switch", "match", "try", "catch", "except", "throw", "raise", "await", "yield", "not", "and", "or", "in", "when", "unless", "guard", "foreach", "defer")
               for t in tokens)
    calls = sum(a.kind == "name" and a.text not in KEYWORDS and b.text == "(" for a, b in zip(tokens, tokens[1:]))
    literals = sum(t.kind in ("string", "number") for t in tokens)
    controls = sum(t in CONTROL for t in texts)
    shape = Counter(tuple("x" if t.kind == "name" and t.text not in KEYWORDS else t.text if t.kind in ("op", "name") else "0" for t in tokens[i:i + 6]) for i in range(len(tokens) - 5))
    distinct = len(shape) / max(1, len(tokens) - 5)
    markup = sum(a == "<" and (b == "/" or b[:1].isalpha()) for a, b in zip(texts, texts[1:])) / len(texts)
    return (code + calls) / len(tokens) < 0.12 or literals / len(tokens) > 0.3 or controls < 2 and calls < 6 or distinct < 0.45 or markup > 0.04


def find_copies(root, names, added, args, report):
    sources, fresh, wanted = {}, {}, set()
    for name in sorted(added):
        source = sources[name] = names[name]()
        flags = [t.line in added[name] for t in source.tokens]
        until, end = [0] * len(flags), len(flags)  # up to which token everything from here on was added
        for index in range(len(flags) - 1, -1, -1):
            end = end if flags[index] else index
            until[index] = end
        found = list(source.seeds())
        fresh[name] = found, [seed for seed in found if until[seed[0]] >= seed[0] + WINDOW], until
        wanted.update(value for _, value in fresh[name][1])
    if not wanted:
        return
    places, often = {}, Counter()  # places: (hash, hash of the real text) -> [(file, position)], old code first
    shapes = {}  # hash -> the first few places, whatever the names in them are

    def remember(name, source, seeds):
        for position, value in seeds:
            if value in wanted:
                often[value] += 1
                for key, table in (((value, source.text_at(position)), places), (value, shapes)):
                    group = table.setdefault(key, [])
                    if len(group) < COMMON:
                        group.append((name, position))
                sources[name] = source

    for name, make in names.items():
        if name not in added:
            source = make()
            remember(name, source, source.seeds())
    for name in fresh:
        remember(name, sources[name], fresh[name][0])
    matches = []
    for name, (_, found, until) in fresh.items():
        mine, family, reached = sources[name].ids, FAMILY.get(language_of(name), language_of(name)), {}
        steps = 100_000 + 20 * len(mine)  # a file that repeats itself hundreds of times must not take minutes
        for position, value in found:
            options = shapes[value] if often[value] <= COMMON else places[value, sources[name].text_at(position)]
            for other, start in options if steps > 0 else ():
                shift = start - position
                if reached.get((other, shift), -1) > position or FAMILY.get(language_of(other), language_of(other)) != family:
                    continue
                if other == name and start > position - WINDOW:  # itself, or the copy that is reported from the other side
                    continue
                if other in added and sources[other].tokens[start].line in added[other] and (other, start) >= (name, position):
                    continue
                theirs, begin, end = sources[other].ids, position, position + WINDOW
                while end < until[position] and end + shift < len(theirs) and mine[end] == theirs[end + shift]:
                    end += 1
                while begin > 0 and begin + shift > 0 and mine[begin - 1] == theirs[begin + shift - 1] and until[begin - 1] >= end:
                    begin -= 1
                reached[other, shift], steps = end, steps - (end - begin)
                matches.append((end - begin, name, begin, other, begin + shift))
    taken = {}
    for length, name, begin, other, start in sorted(matches, key=lambda m: (-m[0], m[1:])):
        mine, theirs = sources[name].tokens[begin:begin + length], sources[other].tokens[start:start + length]
        mine, theirs = whole_lines(mine, theirs)
        if len(mine) < args.min_tokens or mine[-1].line - mine[0].line + 1 < args.min_lines:
            continue
        covered = taken.setdefault(name, set())
        lines = set(range(mine[0].line, mine[-1].line + 1))
        if len(lines & covered) > 0.3 * len(lines):
            continue
        same = sum(a.text == b.text for a, b in zip(mine, theirs)) / len(mine)
        if same < 0.9 and not (len(mine) >= 1.5 * args.min_tokens and same >= 0.6 and renamed(mine, theirs)):
            continue
        if looks_like_data(mine[:4000]):
            continue
        covered |= lines
        logic = sum(t.text in CONTROL for t in mine)
        severity = "MEDIUM" if same >= 0.9 and len(mine) >= 2 * args.min_tokens and logic >= 2 else "LOW"
        how = "the same code as" if same == 1 else "almost the same code as" if same >= 0.9 else "the same code with other names as"
        place = f"{other}:{theirs[0].line}-{theirs[-1].line}"
        report.add(severity, "copied-block", name, mine[0].line,
                   f"Lines {mine[0].line}-{mine[-1].line} are {how} {place} ({len(mine)} tokens, {100 * same:.0f}% equal). Call that code, or move it to one place that both "
                   "use. A copy has to be fixed twice.", first_line(root / name, mine[0].line), allow_in=lines_of(root / name))


def whole_lines(mine, theirs):
    """Cuts the closing brackets of the block before from the start of a match."""
    start = 0
    while start < len(mine) and mine[start].text in ("}", ")", "]", ";", ",", "end"):
        start += 1
    return mine[start:], theirs[start:]


def renamed(mine, theirs):
    """True when every name was replaced by the same other name nearly everywhere."""
    pairs = {}
    for a, b in zip(mine, theirs):
        if a.kind == "name" and a.text not in KEYWORDS:
            pairs.setdefault(a.text, Counter())[b.text] += 1
    total = sum(sum(c.values()) for c in pairs.values())
    return total and sum(c.most_common(1)[0][1] for c in pairs.values()) / total >= 0.95


@functools.lru_cache(maxsize=8)
def lines_of(path):
    return (source_text(path) or "").split("\n")


@functools.lru_cache(maxsize=None)
def source_text(path):
    """The text of a source file, or None. Each step needs it again, and on Windows a virus scanner makes opening
    a file the slowest part of all."""
    return read_text(path, 2_000_000)


def first_line(path, number):
    lines = lines_of(path)
    hidden = lambda m: m.group() if len(m.group(2)) <= 12 else m.group(1) + "..." + m.group(1)  # a long string could be a secret
    return re.sub(r"([\"'`])((?:\\.|(?!\1).)*)\1", hidden, lines[number - 1]) if number <= len(lines) else ""


# --- functions nobody uses, and names that exist already ------------------------------------------------

def old_texts(root, start, names):
    """{path: text at the commit `start`} for those of the names that existed there. One git process for all."""
    listed = set((git(root, "ls-tree", "-r", "-z", "--name-only", start) or "").split("\0"))
    names = [name for name in names if name in listed and "\n" not in name]
    if not names:
        return {}
    try:
        done = subprocess.run(["git", "cat-file", "--batch"], cwd=root, capture_output=True,
                              input="".join(f"{start}:{name}\n" for name in names).encode("utf-8", "surrogateescape"))
    except OSError:
        return {}
    data, at, found = done.stdout, 0, {}
    for name in names:
        end = data.find(b"\n", at)
        head = data[at:end].split()
        if end < 0 or len(head) != 3 or not head[2].isdigit():  # "... missing"
            at = end + 1
            continue
        found[name] = data[end + 1:end + 1 + int(head[2])].decode("utf-8", "replace")
        at = end + int(head[2]) + 2
    return found


def framework_calls(name, item, lang):
    """Why a function may be called although no text mentions it, or "". The folder alone is no reason: `app/` and
    `api/` hold ordinary helpers too, and what a route file does not export nobody outside can call."""
    if lang in ("c", "cpp", "ruby"):
        return "macros and `send` hide calls in C, C++, and Ruby"
    if item.marked or "override" in item.signature.split("(")[0]:
        return "it has a decorator, an annotation, or `override`"
    if lang in ("js", "ts") and not item.exported:
        return ""
    if lang in ("js", "ts") and re.search(r"\bexport\s+default\b", item.signature):
        return "a default export can be imported under any name"
    if CALLED_BY_NAME.match(item.name) or CALLED_BY_PATH.search(name):
        return "its name or file is one that tools call"
    return ""


def find_functions(root, everything, names, added, start, report):
    fresh, existing, told, passed = {}, {}, set(), []
    before_that = old_texts(root, start, added)
    for name in names:
        lang = language_of(name)
        text = source_text(root / name) or ""
        if name not in added and lang not in {language_of(n) for n in added}:
            continue
        before = {d.name for d in definitions(before_that[name], lang) or []} if name in before_that else set()
        for item in definitions(text, lang) or []:
            if item.kind != "function" or item.owner:
                continue
            if name in added and item.line in added[name] and item.name not in before:
                fresh.setdefault(item.name, []).append((name, item, lang))
            else:
                existing.setdefault((item.name, FAMILY.get(lang, lang)), []).append((name, item))
    if not fresh:
        return 0
    counts, pattern = Counter(), re.compile(r"[^\W\d][\w$]*")
    for name in everything:
        text = source_text(root / name) if name in names else read_text(root / name, 5_000_000)
        if text is not None:
            counts.update(word for word in pattern.findall(text) if word in fresh)
    for word, places in sorted(fresh.items()):
        for name, item, lang in places:
            lines = lines_of(root / name)
            framework = framework_calls(name, item, lang)
            if counts[word] <= len(places) and framework:
                passed.append((name, item, framework))
            elif counts[word] <= len(places):
                open_name = item.exported
                report.add("LOW" if open_name else "MEDIUM", "unused-function", name, item.line,
                           f"Nothing in the repository mentions `{word}` except its definition. " + (
                               "If it is not meant for users of this package, delete it." if open_name else "It is not public, so delete it or call it where it was meant to be used."),
                           item.signature, allow_in=lines)
            twins = [(n, d) for n, d in existing.get((word, FAMILY.get(lang, lang)), []) if not mirrored(n, name) and d.parameters == item.parameters]
            telling = len(word) >= 8 and len(re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", word)) >= 2
            if twins and telling and not framework and len(twins) <= 3 and (word, name) not in told:
                told.add((word, name))  # overloads share a name
                report.add("LOW", "same-name-exists", name, item.line, f"A function `{word}` with the same number of parameters already exists at {twins[0][0]}:{twins[0][1].line}. "
                           "Read it first: use it if it does the job, or pick a name that shows the difference.", item.signature, allow_in=lines)
    if passed:
        reasons = Counter(why for *_, why in passed)
        shown = "; ".join(f"`{item.name}` ({name}:{item.line})" for name, item, _ in passed[:5])
        report.note(f"{len(passed)} new function(s) that nothing mentions are not listed as unused, because something else may call them: {shown}"
                    + (f"; and {len(passed) - 5} more" if len(passed) > 5 else "") + ". Reason: " + "; ".join(f"{why} ({number})" for why, number in reasons.most_common()) + ".")
    return sum(map(len, fresh.values()))


def mirrored(one, other):
    """The same file name, or two packages side by side: often the same thing on purpose, once per framework."""
    plain = lambda path: re.sub(r"[-_]", "", path.rsplit("/", 1)[-1]).lower()
    package = lambda path: re.match(r"(.*?(?:^|/)(?:packages|crates|apps|modules|libs|plugins|extensions)/)([^/]+)/", path)
    a, b = package(one), package(other)
    return plain(one) == plain(other) or bool(a and b and a.group(1) == b.group(1) and a.group(2) != b.group(2))


# --- main ---------------------------------------------------------------------------------------------

def check(args, root, report):
    changed = added_lines(root, args.base)
    if changed is None:
        report.skip(args.root, f"git could not compare with {args.base or 'HEAD'}")
        return
    everything = walk(root)
    pattern = re.compile(args.exclude) if args.exclude else None
    names = {}
    for name in everything:
        lang = language_of(name)
        if not lang or TEST_PATH.search(name) or SIDE_PATH.search(name) or pattern and pattern.search(name) or name.endswith((".d.ts", ".pyi")):
            continue
        text = source_text(root / name)
        if text is not None and not is_generated(name, text):
            names[name] = lambda text=text, lang=lang: Source(text, lang)
    added = {name: lines for name, lines in changed.items() if name in names}
    if not added:
        report.note("The change adds no code in a language this script knows, outside tests and generated files.")
        return
    report.checked = len(added)
    find_copies(root, names, added, args, report)
    functions = find_functions(root, everything, names, added, merge_base(root, args.base) if args.base else "HEAD", report)
    report.note(f"Compared {sum(len(added[n]) for n in added)} added lines in {len(added)} files with {len(names)} source files; {functions} new top-level functions.")


def compare_two(args, report):
    if any("=" not in given.strip("=") for given in args.rename):
        report.skip(" ".join(args.rename), "--rename needs a word for each side, such as --rename order=invoice")
        return report.finish(args)
    one, two = (Path(args.root) / given for given in args.compare)
    for given in (one, two):
        if not given.exists():
            report.skip(given.as_posix(), "does not exist")
    if not report.skipped and one.resolve() == two.resolve():
        report.skip(one.as_posix(), "compared with itself")
    if not report.skipped and one.is_dir() != two.is_dir():
        report.skip(f"{one.as_posix()} and {two.as_posix()}", "one is a file and the other a folder; name two of the same kind")
    if report.skipped:
        return report.finish(args)
    report.limit = args.limit
    return compare_code.compare(one, two, args, report, definitions, without_imports)


def main():
    parser = argparse.ArgumentParser(description="List existing functions before you write one, or find copied blocks and unused functions in a change.")
    parser.add_argument("--index", nargs="+", metavar="PATH", help="print the functions and classes under these paths and check nothing")
    parser.add_argument("--match", nargs="+", default=[], metavar="WORD", help="with --index: only definitions that contain one of these words")
    parser.add_argument("--private", action="store_true", help="with --index: private methods too")
    parser.add_argument("--lines", type=int, default=400, help="with --index: longest output (default 400 lines)")
    parser.add_argument("--compare", nargs=2, metavar=("A", "B"), help="compare two files or folders function by function: equal, different and where, only on one side")
    parser.add_argument("--rename", action="append", default=[], metavar="A=B", help="with --compare: this word on the left means that word on the right, such as order=invoice (default: found from the names)")
    parser.add_argument("--base", help="commit or branch to compare with (default: uncommitted changes)")
    parser.add_argument("--min-tokens", type=int, default=60, help="shortest copy to report, in tokens (default 60)")
    parser.add_argument("--min-lines", type=int, default=6, help="shortest copy to report, in lines (default 6)")
    parser.add_argument("--root", default=".", help="folder of the project (default: here)")
    add_arguments(parser)
    args = parser.parse_args()
    args.min_tokens = max(args.min_tokens, WINDOW)
    report = Report("reuse-check", "changed file")
    here = Path(args.root).resolve()
    if args.compare:
        return compare_two(args, report)
    top = git(here, "rev-parse", "--show-toplevel") if here.is_dir() else None
    root = Path(top.strip()).resolve() if top else here
    if args.index:
        return print_index(args, root, report)
    if top is None:
        report.skip(args.root, "not a git repository, so the added lines are unknown. --index works without git")
    else:
        check(args, root, report)
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
