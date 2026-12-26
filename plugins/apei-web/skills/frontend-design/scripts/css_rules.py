"""A tolerant CSS reader: nested rules, at-rules, comments, and SCSS or Less files that look like CSS.

Edit shared/css_rules.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only.

    for rule in parse(text): rule.selectors, rule.context, rule.declarations, rule.line
"""

import re
from bisect import bisect_right

_TOKEN = re.compile(r"""/\*.*?(?:\*/|\Z)|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|url\(\s*[^"')\s][^)]*\)|[#@]\{[^{}]*\}|//[^\n]*|[{};()]""", re.S)


class Rule:
    """selectors: resolved list, empty for an at-rule. context: the at-rules around it, outermost first,
    including the rule itself when it is one. declarations: [(property, value, line)]."""

    __slots__ = ("selectors", "context", "declarations", "line")

    def __init__(self, selectors, context, line):
        self.selectors, self.context, self.line, self.declarations = selectors, context, line, []


def split_top(text, mark=","):
    """Splits at `mark` outside brackets and quotes."""
    parts, depth, quote, start = [], 0, "", 0
    for index, char in enumerate(text):
        if quote:
            quote = "" if char == quote and text[index - 1] != "\\" else quote
        elif char in "\"'":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == mark and depth <= 0:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return parts


def _resolve(prelude, parents):
    own = [" ".join(s.split()) for s in split_top(prelude) if s.strip()]
    if not parents:
        return own
    out = []
    for parent in parents[:50]:
        for selector in own:
            out.append(selector.replace("&", parent) if "&" in selector else f"{parent} {selector}")
    return out[:200]


def parse(text, slash_comments=True):
    """Every rule that has declarations, in source order. `//` starts a comment only when slash_comments
    is on; in plain CSS it does not, but nobody writes it there for another purpose outside url()."""
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    rules, stack, buffer, begin, parens = [], [], [], None, 0

    def flush():
        nonlocal buffer, begin
        body, line = "".join(buffer).strip(), bisect_right(starts, begin) if begin is not None else 0
        buffer, begin = [], None
        return body, line

    def declare(body, line):
        if not body or not stack:
            return
        if body.startswith("@"):  # @apply and friends count as a declaration of their own
            name, _, value = body.partition(" ")
            stack[-1].declarations.append((name, value.strip(), line))
            return
        name, colon, value = body.partition(":")
        name = name.strip()
        if colon and re.match(r"[-$@\w*]+\Z", name):
            stack[-1].declarations.append((name if name.startswith("--") else name.lower(), value.strip(), line))

    position = 0
    for match in _TOKEN.finditer(text):
        token, piece = match.group(), text[position:match.start()]
        if piece.strip() and begin is None:
            begin = position + len(piece) - len(piece.lstrip())
        buffer.append(piece)
        position = match.end()
        if token.startswith("/*") or (token.startswith("//") and slash_comments):
            buffer.append(" ")
            continue
        if token in "()" and len(token) == 1:
            parens = max(0, parens + (1 if token == "(" else -1))
        if token == ";" and not parens:
            declare(*flush())
        elif token == "{":
            parens = 0
            prelude, line = flush()
            outer = stack[-1] if stack else None
            context = outer.context if outer else ()
            if prelude.startswith("@") and not prelude.startswith("@{"):
                rule = Rule(outer.selectors if outer else [], context + (" ".join(prelude.split()),), line)
            else:
                rule = Rule(_resolve(prelude, outer.selectors if outer else []), context, line)
            stack.append(rule)
            rules.append(rule)
        elif token == "}":
            parens = 0
            declare(*flush())
            if stack:
                stack.pop()
        else:
            if begin is None:
                begin = match.start()
            buffer.append(token)
    return [rule for rule in rules if rule.declarations]
