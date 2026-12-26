"""A SQL tokenizer and statement splitter for PostgreSQL and MySQL files.

Edit shared/sqlread.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
It never guesses about quoting: a string, a dollar quote, or a
comment that does not end raises SqlError, so that the caller reports "not checked".
"""

import re
from collections import namedtuple

Token = namedtuple("Token", "kind text line")  # kind: word, name (quoted identifier), str, num, op
_DOLLAR = re.compile(r"\$(?:[A-Za-z_\u0080-\uffff][\w\u0080-\uffff]*)?\$")
_WORD = re.compile(r"[^\W\d][\w$]*")
_NUM = re.compile(r"\d+(?:\.\d*)?(?:[eE][-+]?\d+)?")
_SPACE = re.compile(r"\s+")
_STRING_PREFIX = re.compile(r"(?:[eEbBxXnN]|[uU]&)'")


class SqlError(ValueError):
    def __init__(self, message, line):
        super().__init__(message)
        self.line = line


class Statement(list):
    """Tokens of one statement. `line` is where it starts."""

    @property
    def line(self):
        return self[0].line if self else 0

    def up(self, index):
        """The upper-case keyword at an index; empty for quoted names, strings, and past the end."""
        token = self[index] if 0 <= index < len(self) else None
        return token.text.upper() if token and token.kind == "word" else ""

    def has(self, *words, start=0):
        """The index of a run of keywords, or -1."""
        for index in range(start, len(self) - len(words) + 1):
            if all(self.up(index + n) == word for n, word in enumerate(words)):
                return index
        return -1

    def starts(self, *words):
        return all(self.up(n) == word for n, word in enumerate(words))

    def text(self, start=0, end=None):
        return " ".join(f"'{t.text}'" if t.kind == "str" else t.text for t in self[start:end])


def tokenize(text, mysql=False, line=1):
    """Yields tokens. Comments are dropped; MySQL's /*! ... */ code comments are read as code."""
    at, size = 0, len(text)
    while at < size:
        match = _SPACE.match(text, at)
        if match:
            line += text.count("\n", at, match.end())
            at = match.end()
            continue
        char, pair = text[at], text[at:at + 2]
        if pair == "--" or (char == "#" and mysql):
            end = text.find("\n", at)
            at = size if end < 0 else end
        elif pair == "/*":
            if mysql and text[at + 2:at + 3] == "!":
                at = re.compile(r"/\*!\d*").match(text, at).end()
                continue
            depth, scan, begin = 1, at + 2, line
            while depth:
                close, opened = text.find("*/", scan), -1 if mysql else text.find("/*", scan)
                if close < 0:
                    raise SqlError("a comment does not end", begin)
                depth, scan = (depth + 1, opened + 2) if 0 <= opened < close else (depth - 1, close + 2)
            line += text.count("\n", at, scan)
            at = scan
        elif pair == "*/" and mysql:
            at += 2
        elif char == "'" or _STRING_PREFIX.match(text, at) or (char == '"' and mysql):
            begin, escapes = at, mysql or char in "eE"
            at = text.index("'", at) if char != '"' else at
            value, at = _quoted(text, at, text[at], escapes, line)
            yield Token("str", value, line)
            line += text.count("\n", begin, at)
        elif char == '"' or (char == "`" and mysql):
            value, end = _quoted(text, at, char, False, line)
            yield Token("name", value, line)
            line += text.count("\n", at, end)
            at = end
        elif char == "$" and not mysql and (match := _DOLLAR.match(text, at)):
            end = text.find(match.group(), match.end())
            if end < 0:
                raise SqlError("a dollar-quoted string does not end", line)
            yield Token("str", text[match.end():end], line)
            line += text.count("\n", at, end)
            at = end + len(match.group())
        elif match := _WORD.match(text, at):
            yield Token("word", match.group(), line)
            at = match.end()
        elif match := _NUM.match(text, at):
            yield Token("num", match.group(), line)
            at = match.end()
        else:
            size_of = 2 if pair in ("::", ":=", "<>", "!=", "<=", ">=", "||", "->", "=>") else 1
            yield Token("op", text[at:at + size_of], line)
            at += size_of


def _quoted(text, at, quote, escapes, line):
    pattern = re.compile(r"(?:[^\\%s]+|%s%s|\\.)*" % (quote, quote, quote) if escapes else r"(?:[^%s]+|%s%s)*" % (quote, quote, quote), re.S)
    end = pattern.match(text, at + 1).end()
    if text[end:end + 1] != quote:
        raise SqlError("a quoted string does not end", line)
    return text[at + 1:end].replace(quote * 2, quote), end + 1


_DELIMITER = re.compile(r"^[ \t]*DELIMITER[ \t]+(\S+)[ \t]*$", re.I | re.M)


def statements(text, mysql=False, line=1):
    """Splits a script into Statement lists. Routine bodies stay in one statement."""
    if not mysql:
        text = re.sub(r"^\\(?!\.)[^\n]*", "", text, flags=re.M)  # psql commands such as \set
        return _split(tokenize(text, False, line))
    result, at, delimiter = [], 0, ";"
    for match in [*_DELIMITER.finditer(text), None]:
        part = text[at:match.start() if match else len(text)]
        begin = line + text.count("\n", 0, at)
        if delimiter == ";":
            result += _split(tokenize(part, True, begin))
        else:
            for piece in part.split(delimiter):
                if tokens := Statement(tokenize(piece, True, begin)):
                    result.append(tokens)
                begin += piece.count("\n")
        if match:
            at, delimiter = match.end(), match.group(1)
    return result


def _split(tokens):
    result, current, depth, blocks = [], Statement(), 0, 0
    for token in tokens:
        if token.kind == "op":
            depth += (token.text == "(") - (token.text == ")")
            if token.text == ";" and depth <= 0 and not blocks:
                if current:
                    result.append(current)
                current, depth = Statement(), 0
                continue
        current.append(token)
        if token.kind == "word" and _is_routine(current):
            word = token.text.upper()
            before = current.up(len(current) - 2)
            opens = current[-2].text in (";", ":") or before in ("BEGIN", "THEN", "ELSE", "DO", "LOOP", "REPEAT")
            if word == "BEGIN" or (blocks and before != "END" and (word == "CASE" or (opens and word in ("IF", "LOOP", "WHILE", "REPEAT")))):
                blocks += 1
            elif blocks and word == "END":
                blocks -= 1
    if current:
        result.append(current)
    return result


def _is_routine(statement):
    if statement.up(0) != "CREATE":
        return False
    return any(statement.up(n) in ("FUNCTION", "PROCEDURE", "TRIGGER", "EVENT") for n in range(1, min(8, len(statement))))


def name_at(statement, index):
    """(name, next index) for a possibly schema-qualified name. Unquoted names are lower case, and
    the default schema `public` is left out. An unreadable name is an empty string."""
    parts = []
    while index < len(statement) and statement[index].kind in ("word", "name"):
        token = statement[index]
        parts.append(token.text.lower() if token.kind == "word" else token.text)
        index += 1
        if index < len(statement) and (statement[index].kind, statement[index].text) == ("op", "."):
            index += 1
            continue
        break
    if len(parts) > 1 and parts[0] == "public":
        parts = parts[1:]
    return ".".join(parts), index


def commas(statement, start, end=None):
    """Splits statement[start:end] at top-level commas into Statement lists."""
    parts, current, depth = [], Statement(), 0
    for token in statement[start:end]:
        if token.kind == "op":
            depth += (token.text in "([") - (token.text in ")]")
            if token.text == "," and depth == 0:
                parts.append(current)
                current = Statement()
                continue
        current.append(token)
    if current:
        parts.append(current)
    return parts


def closing(statement, start):
    """The index of the parenthesis that closes the one at `start`, or the end."""
    depth = 0
    for index in range(start, len(statement)):
        if statement[index].kind == "op":
            depth += (statement[index].text == "(") - (statement[index].text == ")")
            if depth == 0 and statement[index].text == ")":
                return index
    return len(statement)
