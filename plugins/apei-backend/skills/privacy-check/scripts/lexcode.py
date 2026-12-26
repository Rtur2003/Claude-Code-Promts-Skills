"""A small tokenizer for JavaScript/TypeScript, Go, Java, Kotlin, Ruby, PHP, and C#.

Edit shared/lexcode.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
It separates code from comments and strings, and it reads the code
inside string interpolation. It is not a parser: a string that never ends stops at the end of its line.
"""

import re

LANGUAGES = {".js": "js", ".jsx": "js", ".mjs": "js", ".cjs": "js", ".ts": "js", ".tsx": "js", ".mts": "js", ".cts": "js", ".vue": "js", ".svelte": "js", ".astro": "js",
             ".go": "go", ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".rb": "ruby", ".rake": "ruby", ".php": "php", ".cs": "cs"}
_ID = re.compile(r"[^\W\d][\w$]*|[$@]{1,2}[^\W\d]\w*|\$")
_RUBY_ID = re.compile(r"[^\W\d]\w*(?:[?!](?![=\w]))?|[$@]{1,2}[^\W\d]\w*")
_NUM = re.compile(r"\d[\w.]*")
_SPACE = re.compile(r"\s+")
_OPS = ("&.", "===", "!==", "...", "<<=", ">>=", "?->", "=>", "->", "::", "?.", "??", "&&", "||", "==", "!=", "<=", ">=", "++", "--", "+=", "-=", ":=", "**", "!!")
_REGEX = re.compile(r"/(?![*/])(?:[^\\/\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[a-z]*")
_BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do", "await", "yield"}


class Tok:
    """kind: id, num, str, op, regex. `inner` holds the tokens of a string's interpolated code."""
    __slots__ = ("kind", "text", "line", "inner")

    def __init__(self, kind, text, line, inner=()):
        self.kind, self.text, self.line, self.inner = kind, text, line, inner

    def __repr__(self):
        return f"{self.kind}:{self.text}"


def script_only(text, suffix):
    """Blanks everything that is not code: markup outside <script> or frontmatter, HTML around PHP tags."""
    if suffix in (".vue", ".svelte", ".astro"):
        blocks = [m.span(1) for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", text, re.S | re.I)]
        if suffix == ".astro" and (match := re.match(r"---\n(.*?)\n---", text, re.S)):
            blocks.insert(0, match.span(1))
    elif suffix == ".php":
        blocks = [m.span(1) for m in re.finditer(r"<\?(?:php|=)?(.*?)(?:\?>|\Z)", text, re.S)]
    else:
        return text
    result, at = [], 0
    for start, end in blocks:
        result += ["\n" * text.count("\n", at, start), text[start:end], ";"]
        at = end
    return "".join(result)


def tokenize(text, language, line=1):
    tokens, at, size = [], 0, len(text)
    while at < size:
        space = _SPACE.match(text, at)
        if space:
            line += text.count("\n", at, space.end())
            at = space.end()
            continue
        char, pair = text[at], text[at:at + 2]
        if pair == "//" and language != "ruby" or char == "#" and language in ("ruby", "php") and text[at:at + 2] != "#[":
            end = text.find("\n", at)
            at = size if end < 0 else end
            continue
        if pair == "/*" and language != "ruby":
            end = text.find("*/", at + 2)
            end = size if end < 0 else end + 2
            line += text.count("\n", at, end)
            at = end
            continue
        if language == "ruby" and text.startswith("=begin", at) and (at == 0 or text[at - 1] == "\n"):
            end = text.find("\n=end", at)
            end = size if end < 0 else end + 5
            line += text.count("\n", at, end)
            at = end
            continue
        opened = _string_at(text, at, language)
        if opened:
            token, end = _string(text, at, line, language, *opened)
            tokens.append(token)
            line += text.count("\n", at, end)
            at = end
            continue
        if char == "/" and language in ("js", "ruby") and _regex_allowed(tokens) and (match := _REGEX.match(text, at)):
            tokens.append(Tok("regex", match.group(), line))
            at = match.end()
            continue
        match = (_RUBY_ID if language == "ruby" else _ID).match(text, at)
        if match:
            tokens.append(Tok("id", match.group(), line))
            at = match.end()
            continue
        match = _NUM.match(text, at)
        if match:
            tokens.append(Tok("num", match.group(), line))
            at = match.end()
            continue
        op = next((o for o in _OPS if text.startswith(o, at)), char)
        tokens.append(Tok("op", op, line))
        at += len(op)
    return tokens


def _regex_allowed(tokens):
    if not tokens:
        return True
    last = tokens[-1]
    return last.kind == "op" and last.text not in (")", "]", "}") or last.kind == "id" and last.text in _BEFORE_REGEX


def _string_at(text, at, language):
    """(prefix length, closing quote, interpolation opener, multiline, escapes) or None."""
    char = text[at]
    if language == "cs" and char in "$@\"":
        match = re.compile(r'([$@]*)("""+|")').match(text, at)
        if match:
            code = "{" if "$" in match.group(1) else ""
            raw = "@" in match.group(1) or len(match.group(2)) > 1
            return len(match.group()), match.group(2), code, raw, not raw
        return None
    if char not in "\"'`":
        return None
    if char == '"' and text.startswith('"""', at) and language in ("java", "kotlin"):
        return 3, '"""', "$" if language == "kotlin" else "", True, language == "java"
    if char == "`":
        return (1, "`", "${" if language == "js" else "#{" if language == "ruby" else "", True, language != "go") if language in ("js", "go", "ruby", "php") else None
    if char == "'":
        if language in ("java", "kotlin", "cs", "go"):
            match = re.compile(r"'(?:[^'\\\n]|\\.[^'\n]*)'").match(text, at)
            return (1, "'", "", False, True) if match else None
        return 1, "'", "", language in ("ruby", "php"), True
    return 1, '"', {"kotlin": "$", "ruby": "#{", "php": "$"}.get(language, ""), language in ("ruby", "php"), True


def _string(text, at, line, language, opened, quote, code, multiline, escapes, collect=True):
    begin, size, inner, plain, unclosed = at + opened, len(text), [], [], 0
    at = begin
    while at < size:
        if text.startswith(quote, at):
            at += len(quote)
            break
        char = text[at]
        if char == "\\" and escapes:
            plain.append(text[at:at + 2])
            at += 2
            continue
        if char == "\n" and not multiline:
            break
        if language == "cs" and code and text.startswith("{{", at):
            plain.append("{{")
            at += 2
            continue
        if code and char == code[0] and unclosed < 20:  # each unclosed one costs a walk to the end of the file
            end = _interpolation(text, at, code, language)
            unclosed += end is None and text.startswith(("{", "${", "#{"), at)
            if end:
                start, stop, at = end
                if not collect:  # only the end of the string is wanted; reading the code twice per level would take 2^depth
                    continue
                here = line + text.count("\n", begin, start)
                inner += ([Tok("op", ",", here)] if inner else []) + tokenize(text[start:stop], language, here)
                plain.append("{}")
                continue
        plain.append(char)
        at += 1
    return Tok("str", "".join(plain), line, inner), at


_SIMPLE = re.compile(r"\$([A-Za-z_]\w*(?:->\w+)?)")


def _interpolation(text, at, code, language):
    """(start, stop, next position) of the code after an interpolation opener, or None."""
    if language in ("kotlin", "php"):
        match = _SIMPLE.match(text, at)
        if language == "php" and match and text[at - 1:at] == "{":  # "{$user['email']}": code up to the brace that closes
            end = re.compile(r"(?:[^{}'\"\n]|'[^'\n]*'|\"[^\"\n]*\")*").match(text, at).end()
            return (at, end, end) if text[end:end + 1] == "}" else None
        if match:
            return (match.start() if language == "php" else match.start(1)), match.end(), match.end()
        if not text.startswith("${", at):
            return None
        start = at + 2
    elif language == "cs":
        start = at + 1
    elif text.startswith(code, at):
        start = at + len(code)
    else:
        return None
    depth, scan = 1, start
    while scan < len(text) and depth:
        char = text[scan]
        if char in "\"'`" and language != "cs":
            opened = _string_at(text, scan, language)
            if opened:
                scan = _string(text, scan, 0, language, *opened, collect=False)[1]
                continue
        depth += (char == "{") - (char == "}")
        scan += 1
    return None if depth else (start, scan - 1, scan)


def closing(tokens, start):
    """The index of the bracket that closes the one at `start`, or the end."""
    depth = 0
    for index in range(start, len(tokens)):
        if tokens[index].kind == "op":
            depth += (tokens[index].text in "([{") - (tokens[index].text in ")]}")
            if depth == 0:
                return index
    return len(tokens)


def split(tokens):
    """Splits a token list at its top-level commas."""
    parts, current, depth = [], [], 0
    for token in tokens:
        if token.kind == "op":
            depth += (token.text in "([{") - (token.text in ")]}")
            if token.text == "," and depth == 0:
                parts.append(current)
                current = []
                continue
        current.append(token)
    return [*parts, current] if current else parts
