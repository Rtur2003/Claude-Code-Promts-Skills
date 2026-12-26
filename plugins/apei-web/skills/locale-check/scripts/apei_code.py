"""A small tokenizer for source code, so that a check never mistakes a string or a comment for code.

Edit shared/apei_code.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
It splits a file into names, numbers, strings, and operators, and drops comments,
preprocessor lines, and attributes. It is not a parser: it knows nothing about types or scopes.

    for token in tokenize(text, language_of("src/pay.ts")): token.kind, token.text, token.start, token.line
"""

import re
from collections import namedtuple

Token = namedtuple("Token", "kind text start line")  # kind: name, number, string, regex, op

EXTENSIONS = {
    ".py": "python", ".pyi": "python", ".js": "js", ".jsx": "js", ".mjs": "js", ".cjs": "js", ".ts": "ts", ".tsx": "ts",
    ".mts": "ts", ".cts": "ts", ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".cs": "csharp",
    ".rb": "ruby", ".rake": "ruby", ".php": "php", ".swift": "swift", ".sol": "solidity", ".c": "c", ".h": "c", ".cc": "cpp",
    ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".hxx": "cpp", ".scala": "scala", ".dart": "dart",
}
TEST_PATH = re.compile(
    r"(?i:(^|/)(tests?|specs?|__tests__|__snapshots__|__mocks__|testdata|test[-_]?fixtures|fixtures|testing|e2e|cypress)/)"
    r"|(^|/)(test_[^/]+|conftest|tests?)\.py$|(?i:[._-](test|tests|spec|e2e|cy)\.\w+$)|_test\.\w+$"
    r"|[a-z0-9_](Test|Tests|TestCase|Spec|IT)\.(java|kt|kts|cs|scala|swift|php)$|(?i:(^|/)[\w.-]+[.-]tests?/)|\.t\.sol$"
    r"|(^|/)src/(androidTest|commonTest|jvmTest|integrationTest)/"
)
GENERATED_PATH = re.compile(
    r"\.min\.(js|css)$|\.(pb|pb\.gw|g|freezed|designer|generated|gen)\.\w+$|_pb2(_grpc)?\.pyi?$|_generated\.\w+$|(^|/)(generated|__generated__|gen)/"
    r"|(^|/)(third_party|thirdparty|vendored?|node_modules|dist|build)/", re.I)
GENERATED_TEXT = re.compile(r"@generated\b|\bDO NOT EDIT\b|\b(?:auto-?generated|generated (?:by|from|using|with|code))\b", re.I)
KEYWORDS = frozenset("""
abstract and as assert async await base begin break case catch chan class const constructor continue crate def default defer del delete
do dyn elif else elsif end ensure enum except export extends extern false False final finally fn for foreach from func function fun
global go goto guard if impl implements import in init instanceof interface internal is lambda let lock loop match mod module move mut
namespace new nil None nonlocal not null object of operator or out override package pass private protected pub public raise range
readonly ref rescue return sealed select self static struct super switch synchronized then this throw throws trait true True try
type typeof undefined union unless unsafe until use using val var virtual void volatile when where while with yield emit revert
""".split())
BEFORE_REGEX = frozenset("return typeof case in of do else void delete throw new await yield and or not when if unless while until".split())

_NUMBER = r"0[xX][\da-fA-F_]+\w*|0[bBoO][\d_]+\w*|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?\w*"
_OPERATORS = r"===|!==|>>>=|>>>|<<=|>>=|\*\*=|&&=|\|\|=|\?\?=|\.\.\.|\.\.=|\.\.<|<=>|=>|->|<-|::|:=|==|!=|<=|>=|&&|\|\||\?\?|\?\.|!!|\+\+|--|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<|>>|\*\*|\.\.|//=|//"
_JS_REGEX = re.compile(r"/(?![*/])(?:[^/\\\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/\w*")
_CHAR = re.compile(r"'(?:\\[^\n']+|\\'|[^\\'\n])'")
_HASH = {"python", "ruby", "php"}
_NESTED = {"rust", "kotlin", "swift", "scala", "dart"}
_PREPROCESSOR = {"c", "cpp", "csharp"}
_ATTRIBUTE = {"rust", "php"}
_CACHE = {}


def language_of(path):
    dot = path.rfind(".")
    return EXTENSIONS.get(path[dot:].lower()) if dot > path.rfind("/") else None


def is_generated(path, text=""):
    minified = len(text) > 3000 and len(text) > 400 * (text.count("\n") + 1)
    return bool(minified or GENERATED_PATH.search(path) or GENERATED_TEXT.search(text[:1500]) or "/* istanbul ignore file" in text[:300])


def _pattern(lang):
    if lang in _CACHE:
        return _CACHE[lang]
    name = {"ruby": r"(?:@@?|\$)?[^\W\d]\w*(?:[?!](?![=~]))?", "php": r"\$?[^\W\d]\w*", "js": r"[#$]?(?:[^\W\d]|\$)[\w$]*",
            "ts": r"[#$]?(?:[^\W\d]|\$)[\w$]*"}.get(lang, r"[^\W\d]\w*")
    parts = [("nl", r"\r?\n"), ("ws", r"[ \t\f\v\r\ufeff]+")]
    if lang in _PREPROCESSOR:
        parts.append(("drop", r"(?m:^[ \t]*#(?:[^\\\n]|\\\r?\n|\\)*)"))
    if lang in _ATTRIBUTE:
        parts.append(("drop2", r"#!?\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]"))
    if lang in _HASH:
        parts.append(("line", r"\#(?!\[)[^\n]*" if lang == "php" else r"\#[^\n]*"))
    if lang not in ("python", "ruby"):
        parts += [("line2", r"//[^\n]*"), ("block", r"/\*")]
    if lang == "ruby":
        parts += [("begin", r"(?m:^=begin\b)"), ("dataend", r"(?m:^__END__\r?$)"), ("heredoc", r"<<[~-]?(?:[A-Z_]\w*|'\w+'|\"\w+\")"),
                  ("percent", r"%[qQwWiIrx]?[\[({<|!]")]
    if lang == "php":
        parts += [("close", r"\?>"), ("phpdoc", r"<<<[ \t]*(?:\w+|'\w+'|\"\w+\")")]
    if lang in ("rust", "cpp"):
        parts.append(("raw", r'(?:br|cr|r)#*"' if lang == "rust" else r'(?:u8|[uUL])?R"[^\s()\\"]{0,16}\('))
    if lang == "swift":
        parts.append(("raw", r'#+"'))
    if lang == "csharp":
        parts.append(("verbatim", r'\$*"""+|\$@"|@\$"|@"|\$"'))
    if lang == "python":
        parts.append(("pystring", r"(?i:[rbuft]{0,3})(?:\"\"\"|'''|\"|')"))
    parts += [("triple", '"""'), ("quote", "[\"'`]"), ("number", _NUMBER), ("name", name), ("op", _OPERATORS), ("other", r"(?s:.)")]
    _CACHE[lang] = re.compile("|".join(f"(?P<{label}>{pattern})" for label, pattern in parts))
    return _CACHE[lang]


class _Lexer:
    def __init__(self, text, lang):
        self.text, self.lang, self.pattern = text, lang, _pattern(lang)
        self.unclosed = set()  # openers without an end: searched for once, not again from every place
        self.heredocs = []

    def until(self, mark, start, opener):
        """The position after `mark`, or None."""
        end = -1 if opener in self.unclosed else self.text.find(mark, start)
        if end < 0:
            self.unclosed.add(opener)
            return None
        return end + len(mark)

    def quoted(self, start, quote, interpolation=None, multiline=False, doubled=False):
        """The position after the closing quote. `start` is the position after the opening one."""
        text, pos, size = self.text, start, len(self.text)
        key = ("quoted", quote)
        if multiline and key in self.unclosed:
            return None
        while pos < size:
            char = text[pos]
            if text.startswith(quote, pos):
                if doubled and text.startswith(quote, pos + len(quote)):
                    pos += 2 * len(quote)
                    continue
                return pos + len(quote)
            if interpolation and text.startswith(interpolation, pos):
                inner = self.code(pos + len(interpolation), {"{": "}", "(": ")"}[interpolation[-1]])
                if inner is not None:
                    pos = inner
                    continue
            if char == "\\" and not doubled:
                pos += 2
            elif char == "\n" and not multiline:
                return None
            else:
                pos += 1
        if multiline:
            self.unclosed.add(key)
        return None

    def code(self, pos, closer, level=[0]):
        """Skips code inside an interpolation; returns the position after the closing bracket."""
        if level[0] > 20:
            return None
        depth, previous, opener, level[0] = 1, None, {"}": "{", ")": "("}[closer], level[0] + 1
        try:
            while pos < len(self.text):
                kind, end = self.one(pos, previous)
                piece = self.text[pos:end]
                if kind == "op":
                    depth += (piece == opener) - (piece == closer)
                    if not depth:
                        return end
                if kind not in ("ws", "nl", "comment"):
                    previous = (kind, piece)
                pos = end
        finally:
            level[0] -= 1
        return None

    def comment(self, pos):
        if self.lang not in _NESTED:
            return self.until("*/", pos + 2, "/*") or pos + 2
        depth, at = 1, pos + 2
        if "/*" in self.unclosed:
            return pos + 2
        for match in re.compile(r"/\*|\*/").finditer(self.text, at):
            depth += 1 if match.group() == "/*" else -1
            if not depth:
                return match.end()
        self.unclosed.add("/*")
        return pos + 2

    def one(self, pos, previous):
        """(kind, end) of the piece of text that starts at pos."""
        match = self.pattern.match(self.text, pos)
        label, end, piece, lang = match.lastgroup, match.end(), match.group(), self.lang
        if label in ("ws", "nl", "number", "name", "op"):
            return label, end
        if label in ("line", "line2", "drop", "drop2"):
            if lang == "php" and label != "drop2" and "?>" in piece:
                end = pos + piece.index("?>")
            return "comment", end
        if label == "block":
            return "comment", self.comment(pos)
        if label == "begin":
            return "comment", self.until("\n=end", end, "=begin") or end
        if label == "dataend":
            return "comment", len(self.text)
        close = None
        if label == "heredoc":
            if previous and previous[0] in ("name", "number") and self.text[pos - 1:pos] not in ("", " ", "(", "="):
                return "op", pos + 2
            self.heredocs.append(re.sub(r"^<<[~-]?|['\"]", "", piece))
            return "string", end
        if label == "phpdoc":
            name = re.sub(r"^<<<\s*|['\"]", "", piece)
            found = re.compile(r"\n[ \t]*" + name + r"\b").search(self.text, end)
            return ("string", found.end()) if found else ("op", pos + 3)
        if label == "percent":
            operand = previous and (previous[0] in ("name", "number") and previous[1] not in KEYWORDS or previous[1] in (")", "]", "}"))
            if operand:
                return "op", pos + 1
            left = piece[-1]
            right = {"[": "]", "(": ")", "{": "}", "<": ">"}.get(left, left)
            depth, at = 1, end
            while at < len(self.text) and at - end < 20_000:
                char = self.text[at]
                if char == "\\":
                    at += 1
                elif char == right:
                    depth -= 1
                elif char == left:
                    depth += 1
                at += 1
                if not depth:
                    return "string", at
            return "op", pos + 1
        if label == "close":
            opening = self.text.find("<?", end)
            return "comment", len(self.text) if opening < 0 else self.php_open(opening)
        if label == "raw":
            if lang == "cpp":
                mark = ")" + piece[piece.index('"') + 1:-1] + '"'
            else:
                mark = '"' + "#" * piece.count("#")
            close = self.until(mark, end, piece)
        elif label == "verbatim":
            quotes = len(piece) - len(piece.rstrip('"'))
            if quotes >= 3:
                return "string", self.until('"' * quotes, end, piece) or end
            elif piece == '$"':
                close = self.quoted(end, '"', "{")
            else:
                close = self.quoted(end, '"', None, True, True)
        elif label == "pystring":
            quote = piece.lstrip("rRbBuUfFtT")
            close = self.quoted(end, quote, None, len(quote) == 3)
        elif label == "triple":
            if lang in ("java", "kotlin", "swift", "scala", "dart"):
                close = self.quoted(end, '"""', None, True) if lang in ("java", "swift", "dart") else self.until('"""', end, '"""')
            else:
                piece, end = '"', pos + 1
                close = self.quoted(end, '"', None, lang in ("rust", "ruby", "php"))
        elif label == "quote":
            if piece == "`":
                if lang in ("js", "ts"):
                    close = self.quoted(end, "`", "${", True)
                elif lang == "go":
                    close = self.until("`", end, "`")
                elif lang == "ruby":
                    close = self.quoted(end, "`")
                else:  # an escaped identifier in Kotlin, Scala, and Swift
                    close = self.quoted(end, "`")
                    return ("name", close) if close else ("op", end)
            elif piece == "'" and lang in ("rust", "go", "java", "kotlin", "csharp", "c", "cpp", "scala", "swift"):
                char = _CHAR.match(self.text, pos)
                close = char.end() if char else None
            else:
                wanted = {"kotlin": "${", "dart": "${", "scala": "${", "ruby": "#{", "swift": "\\("}.get(lang) if piece == '"' or lang == "dart" else None
                close = self.quoted(end, piece, wanted, lang in ("rust", "php", "ruby"))
        elif piece == "/" and lang in ("js", "ts", "ruby", "dart"):
            starts = previous is None or previous[0] == "op" and previous[1] not in (")", "]", "}", "<", "++", "--") or previous[1] in BEFORE_REGEX
            if lang == "ruby" and previous and previous[0] == "name" and self.text[pos - 1:pos] == " " and self.text[pos + 1:pos + 2] not in (" ", "="):
                starts = True
            found = _JS_REGEX.match(self.text, pos) if starts and lang != "dart" else None
            return ("regex", found.end()) if found else ("op", end)
        else:
            return "op", end
        return ("string", close) if close else ("op", pos + 1)

    def php_open(self, at):
        return at + (5 if self.text.startswith("<?php", at) else 3 if self.text.startswith("<?=", at) else 2)


def tokenize(text, lang):
    """The code tokens of a file, without comments and white space."""
    lexer, tokens, previous, pos, line = _Lexer(text, lang), [], None, 0, 1
    if lang == "php":
        opening = text.find("<?")
        if opening < 0:
            return []
        pos = lexer.php_open(opening)
        line += text.count("\n", 0, pos)
    if text.startswith("#!"):
        pos = max(pos, text.find("\n") if "\n" in text else len(text))
    size = len(text)
    while pos < size:
        kind, end = lexer.one(pos, previous)
        if kind == "nl":
            line += 1
            if lexer.heredocs:
                for name in lexer.heredocs:
                    found = re.compile(r"^[ \t]*" + re.escape(name) + r"\b[^\n]*", re.M).search(text, end)
                    if found:
                        line += text.count("\n", end, found.end())
                        end = found.end()
                lexer.heredocs = []
        elif kind == "comment":
            line += text.count("\n", pos, end)
        elif kind != "ws":
            piece = text[pos:end]
            tokens.append(Token(kind, piece, pos, line))
            previous = (kind, piece)
            line += piece.count("\n") if kind in ("string", "regex") else 0
        pos = end
    return tokens


def code_lines(text, lang):
    """Numbers of the lines that hold code: not blank, not only a comment or a closing bracket."""
    lines = set()
    for token in tokenize(text, lang):
        if token.text not in ("{", "}", "(", ")", "[", "]", ";", ","):
            lines.update(range(token.line, token.line + token.text.count("\n") + 1) if token.kind == "string" else (token.line,))
    return lines
