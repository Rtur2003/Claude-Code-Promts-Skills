#!/usr/bin/env python3
"""Breaks the changed lines one small step at a time and lists the breaks that the tests do not notice.

    mutate_changes.py --cmd "pytest -q tests/test_pay.py"          lines changed since HEAD
    mutate_changes.py --cmd "npm test -- pay" --base main          lines changed on this branch
    mutate_changes.py --cmd "go test ./pay" --files pay/fee.go     every line of these files
    mutate_changes.py --list --base main                           only show what would be tried

All of it happens in a temporary copy of the project, so your files are never edited, even when the
run is killed. Installed dependencies (node_modules, .venv, vendor) are linked into the copy.
Exit code: 0 = the tests noticed every break that was tried, 1 = at least one break survived,
2 = could not tell. Standard library only.
"""

import argparse
import ast
import glob
import os
import re
import shutil
import sys
import tempfile
import time
import warnings
from collections import namedtuple
from pathlib import Path

sys.dont_write_bytecode = True
from apei_code import KEYWORDS, TEST_PATH, is_generated, language_of, tokenize
import apei_report
from apei_report import Report, add_arguments, added_lines, git, one_line, read_text, say, walk
from testrun import OUTPUT_LIMIT, excerpt, hidden_exit, mask_command, run, stop_on_signals

# start and end are character positions in the file; rank 0 is tried first
Mutant = namedtuple("Mutant", "path line start end new rule rank text")

DEPENDENCIES = {"node_modules", ".venv", "venv", "vendor", ".bundle"}
LANGUAGES = {"python", "js", "ts", "go", "rust", "java", "kotlin", "csharp", "ruby", "php", "swift", "solidity", "scala", "dart", "c", "cpp"}
INSTALLS = re.compile(
    r"\b(npm|pnpm|yarn|bun)\s+(ci|i|install|add|update|upgrade|remove|prune)\b|(^|[;&|]\s*)yarn\s*($|[;&|])|\bpip3?\s+(un)?install\b"
    r"|\buv\s+(sync|add|remove|lock)\b|\b(poetry|pdm|pipenv|composer|bundle)\s+(install|sync|add|update|require|remove)\b")
NOT_BUILT = re.compile(
    r"SyntaxError|IndentationError|\[build failed\]|\[setup failed\]|could not compile|error\[E\d+\]|COMPILATION ERROR|Compilation failed"
    r"|Compiler run failed|error CS\d+|error TS\d+|\bTS\d{4,5}:|\.java:\d+: error:|^e: |PHP Parse error|syntax error|: error: (?!-\[|\S+ : )", re.M)  # not the lines XCTest prints for a failed assertion
SETTINGS = re.compile(r"(^|/)[\w.-]+\.(config|conf)\.[cm]?[jt]s$|(^|/)\.\w+rc\.[cm]?js$|(^|/)(gulpfile|Gruntfile)\.[cm]?[jt]s$")
COMPARE = {"<": "<=", "<=": "<", ">": ">=", ">=": ">", "==": "!=", "!=": "==", "===": "!==", "!==": "==="}
BOOLEAN = {"&&": "||", "||": "&&", "and": "or", "or": "and"}
ARITHMETIC = {"+": "-", "-": "+", "*": "/", "/": "*", "%": "*"}
ASSIGN = {"+=": "-=", "-=": "+=", "*=": "/=", "/=": "*="}
FLIP = {"true": "false", "false": "true", "True": "False", "False": "True"}
LOGGING = re.compile(
    r"^(self\.|this\.)?_?(console|log|logs|logger|logging|_logger|LOG|LOGGER|Log|slog|klog|glog|zap|tracing|Debug|Trace|NSLog|print|println|puts|pp?|warn|debug|error_log"
    r"|trigger_error|warnings|System\.(out|err)|fmt\.Print\w*|syslog|debugPrint|os_log|Timber)\b", re.I)
SKIPPED_CALLS = {"super", "this", "require_once", "include_once", "require_relative", "describe", "it", "test"}
MESSAGES = {
    "boundary": "No test uses the value exactly at this limit. Add one test for the value on the limit.",
    "condition": "No test tells the two outcomes of this condition apart. Test the case that decides it.",
    "arithmetic": "No test checks the result of this calculation with values where the operator matters.",
    "constant": "No test depends on this value. Test with input where it decides the result, or ask whether it matters.",
    "returned-value": "The tests run without checking what this returns. Assert on the result.",
    "removed-call": "No test notices when this call does not happen. Assert on its effect.",
    "removed-error": "No test expects this error. Add one that triggers it and checks that it is raised.",
}


class Inconclusive(Exception):
    pass


# --- mutants ------------------------------------------------------------------------------------------

def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ".".join(reversed(parts))


class PythonMutants(ast.NodeVisitor):
    OPERATORS = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=", ast.Is: "is", ast.IsNot: "is not",
                 ast.In: "in", ast.NotIn: "not in", ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//",
                 ast.Mod: "%", ast.Pow: "**", ast.LShift: "<<", ast.RShift: ">>", ast.BitAnd: "&", ast.BitOr: "|"}
    SWAPS = {**COMPARE, "is": "is not", "is not": "is", "in": "not in", "not in": "in", "+": "-", "-": "+", "*": "/", "/": "*",
             "//": "*", "%": "*", "**": "*", "<<": ">>", ">>": "<<", "&": "|", "|": "&"}

    def __init__(self, path, text, wanted):
        self.path, self.text, self.wanted, self.found = path, text, wanted, []
        self.rows = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+", text)  # splitlines() also cuts at a form feed
        self.starts, total = [], 0
        for row in self.rows:
            self.starts.append(total)
            total += len(row)
        self.ascii = text.isascii()

    def at(self, line, column):
        if self.ascii:
            return self.starts[line - 1] + column
        return self.starts[line - 1] + len(self.rows[line - 1].encode("utf-8")[:column].decode("utf-8", "ignore"))

    def span(self, node):
        return self.at(node.lineno, node.col_offset), self.at(node.end_lineno, node.end_col_offset)

    def add(self, start, end, new, rule, rank):
        line = self.text.count("\n", 0, start) + 1
        if line in self.wanted:
            self.found.append(Mutant(self.path, line, start, end, new, rule, rank, self.text[start:end]))

    def swap(self, left, right, operator, rule, rank, table):
        """Finds the operator in the text between two operands."""
        new, start = table.get(operator), self.span(left)[1]
        if new is None:
            return
        between = re.sub(r"#[^\n]*", lambda m: " " * len(m.group()), self.text[start:self.span(right)[0]])
        word = operator[0].isalpha()
        pattern = r"\s+".join(map(re.escape, operator.split()))
        match = re.search(rf"\b{pattern}\b" if word else pattern, between)
        if match:
            self.add(start + match.start(), start + match.end(), new, rule, rank)

    def visit_Compare(self, node):
        left = node.left
        for operator, right in zip(node.ops, node.comparators):
            sign = self.OPERATORS[type(operator)]
            self.swap(left, right, sign, "boundary" if sign[0] in "<>" else "condition", 0, self.SWAPS)
            left = right
        limits = any(self.OPERATORS[type(operator)][0] in "<>" for operator in node.ops)
        for part in (node.left, *node.comparators):  # `n < 10` to `n < 11` says the same as `n <= 10`
            if not (limits and isinstance(part, ast.Constant)):
                self.visit(part)

    def visit_BoolOp(self, node):
        for left, right in zip(node.values, node.values[1:]):
            self.swap(left, right, "and" if isinstance(node.op, ast.And) else "or", "condition", 0, BOOLEAN)
        self.generic_visit(node)

    def visit_UnaryOp(self, node):
        if isinstance(node.op, ast.Not):
            start, operand = self.span(node)[0], self.span(node.operand)[0]
            self.add(start, start + 3 + (self.text[start + 3:operand].isspace()), "", "condition", 0)
        self.generic_visit(node)

    def condition(self, node):
        test = node.test
        if not isinstance(test, (ast.Compare, ast.BoolOp, ast.Constant, ast.UnaryOp)):
            start, end = self.span(test)
            self.add(start, end, f"not ({self.text[start:end]})", "condition", 0)

    def visit_If(self, node):
        named = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(node.test) if isinstance(n, ast.Attribute)}
        if "TYPE_CHECKING" in named or "__name__" in named:
            return
        self.condition(node)
        self.generic_visit(node)

    def visit_IfExp(self, node):
        self.condition(node)
        self.generic_visit(node)

    def visit_BinOp(self, node):
        texts = (ast.List, ast.Tuple, ast.JoinedStr)
        if not any(isinstance(side, texts) or isinstance(side, ast.Constant) and isinstance(side.value, (str, bytes)) for side in (node.left, node.right)):
            if not (isinstance(node.op, ast.BitOr) and any(isinstance(s, ast.Constant) and s.value is None for s in (node.left, node.right))):
                self.swap(node.left, node.right, self.OPERATORS.get(type(node.op), ""), "arithmetic", 1, self.SWAPS)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        if not isinstance(node.value, (ast.List, ast.JoinedStr)) and not (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            self.swap(node.target, node.value, self.OPERATORS.get(type(node.op), "") + "=", "arithmetic", 1, ASSIGN)
        self.generic_visit(node)

    def visit_Constant(self, node):
        start, end = self.span(node)
        if node.value is True or node.value is False:
            self.add(start, end, str(not node.value), "constant", 1)
        elif type(node.value) in (int, float):
            self.add(start, end, str(node.value + 1) if type(node.value) is int else f"({self.text[start:end]} + 1)", "constant", 2)

    def visit_Return(self, node):
        value = node.value
        if value is not None and not (isinstance(value, ast.Constant) and (value.value is None or isinstance(value.value, (bool, int, float)))):
            self.add(*self.span(value), "None", "returned-value", 0)
        self.generic_visit(node)

    def visit_Raise(self, node):
        self.add(*self.span(node), "pass", "removed-error", 0)

    def visit_Expr(self, node):
        value = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(value, ast.Constant):
            return
        if isinstance(value, ast.Call):
            if LOGGING.match(dotted(value.func)):
                return
            if not (isinstance(value.func, ast.Attribute) and isinstance(value.func.value, ast.Call) and dotted(value.func.value.func) == "super"):
                self.add(*self.span(node), "pass", "removed-call", 0)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        for default in [*node.args.defaults, *filter(None, node.args.kw_defaults)]:
            self.visit(default)
        for statement in node.body:
            self.visit(statement)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_AnnAssign(self, node):
        if node.value:
            self.visit(node.value)

    def visit_Assign(self, node):
        if not all(isinstance(t, ast.Name) and t.id.startswith("__") for t in node.targets):
            self.visit(node.value)

    def visit_Assert(self, node):
        pass


def operand_before(token):
    return token is not None and (token.kind in ("name", "number", "string") and token.text not in KEYWORDS - {"this", "self", "nil", "null", "None", "super", "true", "false"}
                                  or token.text in (")", "]", "}"))


def in_markup(tokens, index):
    """True when the token is probably text between two JSX tags."""
    for step, closing in ((-1, ">"), (1, "<")):
        at = index + step
        while 0 <= at < len(tokens) and abs(at - index) < 60:
            text = tokens[at].text
            if text == closing or text == "/>" or step == 1 and text == "{":
                break
            if text == ";" and at > 1 and tokens[at - 2].text == "&":  # an entity such as &amp;
                at += step
                continue
            if text in ("(", ")", "{", ";", "=", "=>", ",", "?", "&&", "||", "return") or step == -1 and text == "<":
                return False
            if text == "}":
                break
            at += step
        else:
            return False
    return True


def token_mutants(path, text, lang, wanted):
    tokens, found = tokenize(text, lang), []
    markup = path.endswith((".jsx", ".tsx")) or lang == "js" and re.search(r"</\w+>|/>", text) is not None
    skipped = annotation_tokens(tokens) if lang in ("java", "kotlin", "scala", "dart", "swift") else set()

    def add(start, end, new, rule, rank, line):
        if line in wanted:
            found.append(Mutant(path, line, start, end, new, rule, rank, text[start:end]))

    if markup:
        skipped |= hyphenated(tokens)
    imports = False
    for index, token in enumerate(tokens):
        before = tokens[index - 1] if index else None
        after = tokens[index + 1] if index + 1 < len(tokens) else None
        first = before is None or before.line < token.line
        if first:
            imports = token.text in ("import", "package", "use", "using", "pragma", "namespace", "library", "module") and not (after and after.text == "(")
        if index in skipped or imports or token.line not in wanted:
            continue
        kind, value, start, line = token
        end = start + len(value)
        spaced = text[start - 1:start].isspace() and text[end:end + 1].isspace()
        tight = not text[start - 1:start].isspace() and not text[end:end + 1].isspace()
        if markup and kind in ("op", "number") and in_markup(tokens, index):
            continue
        if lang == "ruby" and (value == "===" or value == "<" and any(t.text == "class" and t.line == line for t in tokens[max(0, index - 20):index])):
            continue  # `class A < B`, and there is no `!==`
        if kind == "op" and value in COMPARE and operand_before(before) and (value[0] not in "<>" or spaced):
            add(start, end, COMPARE[value], "boundary" if value[0] in "<>" else "condition", 0, line)
        elif value in BOOLEAN and (kind == "op" or lang in ("ruby", "php")) and operand_before(before) and after and after.text not in ("{", ")", ","):
            add(start, end, BOOLEAN[value], "condition", 0, line)
        elif value == "!" and kind == "op" and not (before and before.start + len(before.text) == start and (operand_before(before) or before.kind == "name")):
            if after and after.start == end and (after.kind == "name" or after.text == "("):
                add(start, end, "", "condition", 0, line)
        elif kind == "op" and value in ARITHMETIC and operand_before(before) and after and "string" not in (before.kind, after.kind):
            if (spaced or tight and before.text != "]" and (after.kind in ("name", "number") or after.text == "(")) and after.text not in (")", ",", ">", "]", "="):
                add(start, end, ARITHMETIC[value], "arithmetic", 1, line)
        elif kind == "op" and value in ASSIGN and after and after.kind != "string":
            add(start, end, ASSIGN[value], "arithmetic", 1, line)
        elif kind == "name" and value in ("true", "false") and not (after and after.text in (":", "=")) and not (before and before.text in (".", "::")):
            add(start, end, FLIP[value], "constant", 1, line)
        elif kind == "number" and value.isdigit() and (value == "0" or value[0] != "0") and not (
                {before and before.text, after and after.text} & {"<", ">", "<=", ">="}) and not (before and before.text in (".", "[") and lang in ("rust", "solidity")):
            add(start, end, str(int(value) + 1), "constant", 2, line)
        elif kind == "name" and value == "return" and after and after.line == line:
            if returned(tokens, index, text, lang, add) and lang == "go":  # the other values do not matter next to an error
                skipped.update(range(index, statement_end(tokens, index + 1, lang) + 1))
        if kind == "name" and (first or before.text in ("{", "}", ";", ")", "else", "=>")):
            statement(tokens, index, text, lang, first, add, markup)
    return found


def hyphenated(tokens):
    """Indexes of the hyphens in JSX names, as in `<my-item aria-label="x" data-open>`."""
    inside, index = set(), 0
    joined = lambda at: at + 1 < len(tokens) and tokens[at].start + len(tokens[at].text) == tokens[at + 1].start
    while index < len(tokens):
        end = index
        while tokens[end].kind == "name" and joined(end) and tokens[end + 1].text == "-" and joined(end + 1) and tokens[end + 2].kind in ("name", "number"):
            end += 2
        if end > index:
            before, after = tokens[index - 1] if index else None, tokens[end + 1] if end + 1 < len(tokens) else None
            attribute = after is not None and after.text == "="  # `a-b = 1` is no JavaScript
            tag = before is not None and before.text in ("<", "/", "</")
            # Two values next to each other without an operator exist only between attributes.
            bare = before is not None and (before.kind == "string" or before.text == "}" or before.kind == "name" and before.text not in KEYWORDS) and before.line == tokens[index].line
            if attribute or tag or bare:
                inside.update(range(index + 1, end, 2))
        index = end + 1
    return inside


def annotation_tokens(tokens):
    """Indexes of the tokens inside @Annotation(...)."""
    inside = set()
    for index, token in enumerate(tokens):
        if token.text == "@" and index + 2 < len(tokens) and index not in inside:
            at = index + 1
            while at + 2 < len(tokens) and tokens[at + 1].text == ".":
                at += 2
            end = closing(tokens, at + 1) if at + 1 < len(tokens) and tokens[at + 1].text == "(" else at
            inside.update(range(index, (end or at) + 1))
    return inside


def closing(tokens, index):
    """The index of the bracket that closes the one at index, or None."""
    depth = 0
    for at in range(index, min(len(tokens), index + 5000)):
        depth += (tokens[at].text in ("(", "[", "{")) - (tokens[at].text in (")", "]", "}"))
        if not depth:
            return at
    return None


def statement_end(tokens, index, lang):
    """The index of the last token of the statement that starts at index, or None."""
    at = index
    while at < len(tokens):
        text = tokens[at].text
        if text in ("(", "[", "{"):
            at = closing(tokens, at)
            if at is None:
                return None
        elif text in (")", "]", "}", ";"):
            return at - 1
        following = tokens[at + 1] if at + 1 < len(tokens) else None
        if following is None:
            return at
        if lang not in ("java", "csharp", "php", "rust", "solidity", "c", "cpp", "dart") and following.line > tokens[at].line + tokens[at].text.count("\n"):
            joined = following.text in (".", "?.", "??", "&&", "||", "+", "-", "*", "?", ":", "=", "&.") or tokens[at].text in (".", ",", "&&", "||", "+", "-", "*", "=", "?", ":", "??")
            if not joined:
                return at
        at += 1
    return None


def returned(tokens, index, text, lang, add):
    """Replaces what is returned. True when the statement returns an error in Go."""
    end = statement_end(tokens, index + 1, lang)
    if end is None or end <= index:
        return False
    value, last = tokens[index + 1], tokens[end]
    stop = last.start + len(last.text)
    if lang == "go":  # `return x, err` becomes `return x, nil`: the swallowed error
        if last.text == "err" or last.text == ")" and end > index + 3 and re.match(r"(fmt|errors)\.(Errorf|New|Wrap\w*|Join)\(", text[last_part(tokens, index + 1, end):]):
            start = last_part(tokens, index + 1, end)
            add(start, stop, "nil", "removed-error", 0, tokens[index].line)
            return True
        return False
    new = {"js": "undefined", "ts": "undefined", "java": "null", "csharp": "null", "php": "null", "ruby": "nil", "dart": "null"}.get(lang)
    typed = lang in ("java", "csharp", "dart")
    plain = end == index + 1 and (value.kind == "number" or value.text in ("true", "false", "null", "nil", "undefined", "this", "self", "None"))
    if new is None or plain or typed and any(t.text in COMPARE or t.text in BOOLEAN or t.text in ARITHMETIC or t.text == "!" for t in tokens[index + 1:end + 1]):
        return False
    if value.text == "<" or value.text == "(" and tokens[index + 2].text == "<" or lang == "ruby" and text[stop:stop + 4].strip().startswith(("if", "un")):
        return False
    if any(t.text in ("if", "unless") for t in tokens[index + 1:end + 1]) and lang == "ruby":
        return False
    add(value.start, stop, new, "returned-value", 0, tokens[index].line)
    return False


def last_part(tokens, index, end):
    """Where the last of the comma-separated values between index and end starts."""
    start, at = tokens[index].start, index
    while at <= end:
        if tokens[at].text in ("(", "[", "{"):
            at = closing(tokens, at) or end
        elif tokens[at].text == ",":
            start = tokens[at + 1].start
        at += 1
    return start


def statement(tokens, index, text, lang, first, add, markup=False):
    """A statement that only calls something, or only raises an error, can be taken out."""
    token = tokens[index]
    if markup and index > 1 and tokens[index - 1].text == "{" and tokens[index - 2].text not in (")", "=>", "else", "try", "finally", "do", "void"):
        return  # {t("title")} in JSX is an expression, not a statement
    before = tokens[index - 1] if index else None
    if before is not None and before.text == ")" and first and lang not in ("java", "csharp", "php", "rust", "solidity", "c", "cpp", "dart"):
        pass
    elif before is not None and before.text not in ("{", "}", ";", ")", "else", "=>", "do", "then") and lang in ("java", "csharp", "php", "rust", "solidity", "c", "cpp", "dart"):
        return
    elif before is not None and first and before.text in (".", ",", "(", "[", "=", "&&", "||", "+", "?", ":", "=>", "??", "return", "->"):
        return
    raises = token.text in ("throw", "raise", "revert", "panic")
    if not raises and (token.text in KEYWORDS - {"await", "emit", "self", "this"} or token.text in SKIPPED_CALLS or not first and before.text not in ("{", "}", ";", ")", "else")):
        return
    end = statement_end(tokens, index, lang)
    if end is None or end == index:
        return
    last = tokens[end]
    stop, semicolon = last.start + len(last.text), end + 1 < len(tokens) and tokens[end + 1].text == ";"
    if raises:
        if token.text == "raise" and lang != "ruby" or lang == "ruby" and any(t.text in ("if", "unless") for t in tokens[index:end + 1]):
            return
        add(token.start, stop, "nil" if lang == "ruby" else "", "removed-error", 0, token.line)
        return
    if last.text != ")" or LOGGING.match(text[token.start:stop]) or any(t.text.startswith("<<") and t.kind == "string" for t in tokens[index:end]):
        return  # the body of a here-document would stay behind
    if lang in ("java", "csharp", "php", "rust", "solidity", "c", "cpp", "dart") and not semicolon:
        return
    at, called = index, False
    while at <= end:  # only names, dots, and calls: no assignment, no declaration
        piece = tokens[at]
        if piece.text == "(" and at > index:
            called = True
        if piece.text in ("(", "[", "{"):
            at = closing(tokens, at) or end
        elif piece.kind != "name" and piece.text not in (".", "?.", "::", "->", "!", "&.") or piece.text in KEYWORDS and piece.text not in ("await", "emit", "self", "this", "new", "then", "catch", "delete", "object", "from", "begin", "end", "start"):
            return
        elif piece.kind == "name" and at > index and tokens[at - 1].kind == "name" and tokens[at - 1].text not in ("await", "emit"):
            return
        at += 1
    if called and not (lang == "rust" and "!" in [t.text for t in tokens[index:index + 3]]):
        rule = "removed-error" if token.text in ("require", "assert") and lang == "solidity" else "removed-call"
        add(token.start, stop, "nil" if lang == "ruby" else "", rule, 0, token.line)


def mutants_of(path, text, wanted):
    lang = language_of(path)
    if lang == "python":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # an old escape such as "\\." in the file is not our news
            tree = ast.parse(text)
            visitor = PythonMutants(path, text, wanted)
            visitor.visit(tree)
            return [m for m in visitor.found if compiles(apply(text, m))]
    return token_mutants(path, text, lang, wanted)


def compiles(text):
    try:
        compile(text, "mutant", "exec", dont_inherit=True)
        return True
    except (SyntaxError, ValueError):
        return False


def apply(text, mutant):
    return text[:mutant.start] + mutant.new + text[mutant.end:]


def ordered(mutants):
    """One break per line first, the telling kinds first, so that a limit cuts the least useful ones."""
    by_line = {}
    for mutant in sorted(set(mutants), key=lambda m: (m.path, m.line, m.rank, m.start)):
        by_line.setdefault((mutant.path, mutant.line), []).append(mutant)
    rounds = {}
    for group in by_line.values():
        for number, mutant in enumerate(group):
            rounds.setdefault((number, mutant.rank), []).append(mutant)
    return [mutant for key in sorted(rounds) for mutant in rounds[key]]


def limited(mutants, limit):
    """The first `limit` mutants, evenly spread over the lines when the first round alone is longer."""
    if len(mutants) <= limit:
        return mutants
    first = len({(m.path, m.line) for m in mutants})
    if first <= limit:
        return mutants[:limit]
    return [mutants[index * first // limit] for index in range(limit)]


# --- the copy -----------------------------------------------------------------------------------------

def make_link(source, target):
    try:
        os.symlink(source, target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi  # a junction needs no administrator rights
        _winapi.CreateJunction(str(source), str(target))


def is_link(path):
    here = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return os.path.islink(path) or os.path.lexists(path) and os.path.normcase(os.path.realpath(path)) != os.path.normcase(here)


def copy_link(root, copy, source, target, links):
    """A link inside the project leads to the same place in the copy. What lies outside is copied when it is a file."""
    real = source.resolve()
    if not real.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if real.is_relative_to(root):
            return os.symlink(os.path.relpath(copy / real.relative_to(root), target.parent), target, target_is_directory=real.is_dir())
        if real.is_dir():
            links.append(target)
            return make_link(real, target)
    except OSError:
        pass  # Windows without the right to make links
    if real.is_file():
        shutil.copy2(real, target)
    return None


def copy_project(root, copy):
    """Copies the files git knows or would add, and links the installed dependencies. Returns the links."""
    links = []
    listed = git(root, "ls-files", "-z", "-co", "--exclude-standard")
    for name in walk(root) if listed is None else filter(None, listed.split("\0")):
        source, target = root / name, copy / name
        if source.is_symlink():
            copy_link(root, copy, source, target, links)
        elif source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    for folder, dirs, _ in os.walk(root):
        relative = os.path.relpath(folder, root)
        for name in [d for d in dirs if d in DEPENDENCIES]:
            target = copy / relative / name
            if target.parent.is_dir() and not os.path.lexists(target):
                make_link(os.path.join(folder, name), target)
                links.append(target)
        dirs[:] = [d for d in dirs if d not in DEPENDENCIES and not d.startswith(".") and (copy / relative / d).is_dir()]
    return links


def remove_copy(holder, links):
    for path in links:
        try:
            if is_link(path):
                try:
                    os.unlink(path)
                except OSError:
                    os.rmdir(path)
        except OSError:
            pass
    alive = [str(path) for path in links if is_link(path)]
    if alive:
        print(f"warning: the copy at {holder} was kept, because it still links to your dependencies. Remove these links before you delete it: "
              f"{', '.join(alive)}", file=sys.stderr)
        return
    shutil.rmtree(holder, ignore_errors=True)
    if os.path.exists(holder):
        print(f"warning: a running process may still use the copy at {holder}; delete it later", file=sys.stderr)


def editable_install(root, links):
    """True when a linked virtual environment points back at the working tree."""
    for link in links:
        for pattern in ("Lib/site-packages/*.pth", "lib/python*/site-packages/*.pth"):
            for name in glob.glob(os.path.join(glob.escape(str(link)), pattern)):
                for line in (read_text(name) or "").splitlines():
                    if line and not line.startswith("import ") and os.path.isdir(line) and Path(os.path.realpath(line)).is_relative_to(root):
                        return True
    return False


# --- running ------------------------------------------------------------------------------------------

def run_tests(command, folder, top, timeout):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    paths = [folder, folder / "src", top, top / "src", env.get("PYTHONPATH", "")]
    env.update(CI="true", PYTHONDONTWRITEBYTECODE="1", UV_NO_SYNC="1", PYTHONPATH=os.pathsep.join(str(p) for p in paths if str(p)))
    return run(command, folder, timeout, env)


def baseline(args, folder, copy):
    done = run_tests(args.cmd, folder, copy, args.timeout or 900)
    if done.code == 0 and not done.empty:
        return done.seconds
    if args.format == "text":
        say("\n".join("    " + line for line in excerpt(done.text, 15).split("\n")))
    if done.flooded:
        raise Inconclusive(f"the unchanged tests printed more than {OUTPUT_LIMIT // 1_000_000} MB and were stopped")
    if done.code is None:
        raise Inconclusive(f"the unchanged tests did not finish within {args.timeout or 900} seconds")
    if done.empty:
        raise Inconclusive(f"the command ended with exit {done.code}, but its output says: {done.empty}. Check the path or the filter in it")
    raise Inconclusive(f"the unchanged tests fail in the copy (exit {done.code}), so a failure would prove nothing. If they pass in your folder, "
                       "they need something git ignores, such as a .env file or a build result")


def masked(line):
    """The source line without the content of its longer strings, which could be a secret."""
    return one_line(re.sub(r"([\"'`])((?:\\.|(?!\1).)*)(\1|$)", lambda m: m.group() if len(m.group(2)) <= 12 else m.group(1) + "..." + m.group(3), line), 110)


def test_mutants(args, report, mutants, texts, folder, copy):
    started, counts, slow = time.monotonic(), dict.fromkeys(("noticed", "survived", "timed out", "did not compile"), 0), []
    seconds = baseline(args, folder, copy)
    limit = args.timeout or max(10, seconds * 4 + 5)
    remaining = lambda: args.time - (time.monotonic() - started)
    left, unloaded = [], set()

    for path in dict.fromkeys(m.path for m in mutants):  # a file full of nonsense must break the tests
        nonsense = "<?php )]} apei {[(\n" if path.endswith(".php") else ")]} apei {[(\n"
        if remaining() < seconds:
            break
        put(copy, path, nonsense)
        status = run_tests(args.cmd, folder, copy, limit).code
        put(copy, path, texts[path])
        if status == 0:
            unloaded.add(path)
            count = sum(m.path == path for m in mutants)
            report.checked += 1
            report.add("HIGH", "never-loaded", path, 0, f"The tests pass even when this file holds only nonsense, so they never load it. None of its {count} "
                       "possible breaks can be noticed. Run a command that tests this file, or check that it does not test an installed or built copy.")
    for index, mutant in enumerate(mutants):
        if mutant.path in unloaded:
            continue
        if remaining() < seconds:
            left = [m for m in mutants[index:] if m.path not in unloaded]
            break
        put(copy, mutant.path, apply(texts[mutant.path], mutant))
        status, _, output, *_ = run_tests(args.cmd, folder, copy, limit)
        put(copy, mutant.path, texts[mutant.path])
        if args.progress:
            print(f"  {index + 1}/{len(mutants)} {mutant.path}:{mutant.line} {'timeout' if status is None else status}", file=sys.stderr, flush=True)
        if status is None:
            counts["timed out"] += 1
            slow.append(f"{mutant.path}:{mutant.line} {describe(mutant)}")
        elif status == 0:
            counts["survived"] += 1
            lines = texts[mutant.path].split("\n")
            report.add("MEDIUM", mutant.rule, mutant.path, mutant.line, f"The tests still pass when {describe(mutant)}. {MESSAGES[mutant.rule]}",
                       masked(lines[mutant.line - 1]), allow_in=lines)
        elif NOT_BUILT.search(output) and language_of(mutant.path) != "python":
            counts["did not compile"] += 1
        else:
            counts["noticed"] += 1
    report.checked += counts["noticed"] + counts["survived"] + counts["timed out"]
    final = run_tests(args.cmd, folder, copy, limit).code
    if final != 0:
        report.skip("the result", "after the last break was undone, the unchanged tests failed. They are flaky or keep state between runs, so a "
                    "break counted as noticed may not have been. Run flaky-check on the command first")
    tried = sum(counts.values())
    report.note(f"Tried {tried} of {len(mutants) - sum(m.path in unloaded for m in mutants)} breaks: "
                + ", ".join(f"{number} {name}" for name, number in counts.items()) + f". One test run takes {seconds:.1f}s.")
    if slow:
        report.note("Timed out or printed without end, usually because a loop no longer ended. The tests did not pass, so this counts as noticed: " + "; ".join(slow[:5]))
    if left:
        places = sorted({f"{m.path}:{m.line}" for m in left})
        report.skip(f"{len(left)} break(s)", f"the time budget of {args.time}s was used up: {', '.join(places[:8])}{' ...' if len(places) > 8 else ''}. "
                    "Raise --time or use a narrower --cmd")


def put(copy, name, text):
    """Writes into the copy, and nowhere else: a link in it could lead to the real files."""
    path = copy / name
    if path.is_symlink() or not path.resolve().is_relative_to(copy):
        raise Inconclusive(f"{name} in the copy leads outside of it, so it was not changed")
    path.write_bytes(text.encode("utf-8", "surrogateescape"))


def describe(mutant):
    old, new = one_line(masked(mask_command(mutant.text)), 60), one_line(masked(mask_command(mutant.new)), 60)
    if mutant.rule in ("removed-call", "removed-error") and mutant.new in ("", "pass", "nil") and mutant.text != "err" and not mutant.text.startswith(("fmt.", "errors.")):
        return f"`{old}` is removed"
    return f"`{old}` {'becomes' if new else 'is removed'}{' `' + new + '`' if new else ''}"


# --- main ---------------------------------------------------------------------------------------------

def collect(args, root, report):
    """The breaks to try, and the text of each file."""
    if args.files:
        names = []
        for name in args.files:
            path = next((p for p in (Path(args.root) / name, Path(name)) if p.is_file()), None)
            if path is None or not path.resolve().is_relative_to(root):
                raise Inconclusive(f"--files {name} is not a file in this project")
            names.append(path.resolve().relative_to(root).as_posix())
        changed = {name: None for name in names}
        links = []
    else:
        changed = added_lines(root, args.base)
        if changed is None:
            raise Inconclusive(f"git could not compare with {args.base or 'HEAD'}. Outside a git repository, name the files with --files")
        prefix = os.path.relpath(Path(args.root).resolve(), root).replace(os.sep, "/")
        if prefix != ".":
            changed = {name: lines for name, lines in changed.items() if name.startswith(prefix + "/")}
        links = [name for name in changed if (root / name).is_symlink() or not (root / name).resolve().is_relative_to(root)]
    mutants, texts = [], {}
    for name, lines in sorted(changed.items()):
        lang = language_of(name)
        if lang not in LANGUAGES or not args.files and TEST_PATH.search(name) or args.exclude and re.search(args.exclude, name):
            continue
        if name in links:
            report.skip(name, "is a link to another file. Name that file with --files", incomplete=False)
            continue
        if not args.files and SETTINGS.search(name):
            report.skip(name, "configures a tool, and tests cannot notice that. Use --files to try it anyway", incomplete=False)
            continue
        try:
            text = (root / name).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            report.skip(name, "could not be read as UTF-8")
            continue
        if not args.files and is_generated(name, text):
            continue
        try:
            wanted = range(1, text.count("\n") + 2) if lines is None else set(lines)
            mutants += mutants_of(name, text, wanted)
            texts[name] = text
        except (SyntaxError, ValueError, RecursionError) as error:
            report.skip(name, f"could not be parsed: {type(error).__name__}")
    return ordered(mutants), texts


def check(args, report):
    here = Path(args.root).resolve()
    if not here.is_dir():
        raise Inconclusive(f"{args.root} is not a folder")
    top = git(here, "rev-parse", "--show-toplevel")
    root = Path(top.strip()).resolve() if top else here
    mutants, texts = collect(args, root, report)
    if not mutants and args.base and not report.incomplete:
        return report.finish(args)  # it says that the change has nothing for this check
    if not mutants:
        raise Inconclusive("no changed line of code that this script can break. Tests, generated files, and declarations do not count")
    chosen = limited(mutants, args.max)
    if args.list:
        for mutant in sorted(chosen):
            say(f"{mutant.path}:{mutant.line}  [{mutant.rule}] {describe(mutant)}")
        for item in report.skipped:
            say(f"{item['path']}: left out, {item['reason']}")
        say(f"{len(chosen)} of {len(mutants)} possible breaks on {len({(m.path, m.line) for m in mutants})} line(s) in {len(texts)} file(s). Nothing was run.")
        return 0
    if not args.cmd:
        raise Inconclusive("--cmd is missing: the narrowest command that runs the tests for the changed code")
    if INSTALLS.search(args.cmd):
        raise Inconclusive("the command installs packages, which would change your own dependencies. Pass only the test command")
    hidden = hidden_exit(args.cmd)
    if hidden:
        raise Inconclusive(f"a failure of this command would not show: {hidden}. Pass only the test command")
    spellings = {str(root).lower(), str(root).lower().replace("\\", "/")}
    if any(s in args.cmd.lower() for s in spellings):
        raise Inconclusive("the command names this folder, so it would test your files instead of the copy. Use relative paths")
    holder, links = Path(tempfile.mkdtemp(prefix="mutation-check-")).resolve(), []
    try:
        copy = holder / "copy"
        copy.mkdir()
        links = copy_project(root, copy)
        if editable_install(root, links):
            report.note("The virtual environment has an editable install of this project. The copy comes first on PYTHONPATH; if a file is reported as "
                        "never loaded, that install is the likely reason.")
        test_mutants(args, report, chosen, texts, copy / os.path.relpath(here, root), copy)
    finally:
        remove_copy(holder, links)
    if len(chosen) < len(mutants):
        report.note(f"This was a sample: --max {args.max} left out {len(mutants) - len(chosen)} of {len(mutants)} possible breaks.")
    args.strict = True  # a survivor is the result this script exists for
    return report.finish(args)


def main():
    parser = argparse.ArgumentParser(description="Break the changed lines one at a time, in a copy, and list what the tests do not notice.")
    parser.add_argument("--cmd", help="the narrowest command that runs the tests for the changed code")
    parser.add_argument("--base", help="commit or branch to compare with (default: uncommitted changes)")
    parser.add_argument("--files", nargs="+", metavar="FILE", help="break every line of these files instead of the changed lines")
    parser.add_argument("--root", default=".", help="folder to run the command in")
    parser.add_argument("--max", type=int, default=40, help="how many breaks to try (default 40)")
    parser.add_argument("--time", type=int, default=600, help="seconds for the whole run (default 600)")
    parser.add_argument("--timeout", type=float, help="seconds for one test run (default: four times the first run plus 5, at least 10)")
    parser.add_argument("--list", action="store_true", help="print the breaks and run nothing")
    parser.add_argument("--progress", action="store_true", help="print each result to stderr as it comes")
    add_arguments(parser)
    args = parser.parse_args()
    stop_on_signals()  # to remove the copy when an outer timeout or a closed terminal stops us
    report = Report("mutation-check", "mutation")
    try:
        return check(args, report)
    except Inconclusive as reason:
        report.skip("the tests" if args.cmd else "the change", str(reason))
    except (OSError, ValueError, shutil.Error) as error:
        report.skip("the run", f"{type(error).__name__}: {error}")
    except KeyboardInterrupt:
        report.skip("the run", "interrupted")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
