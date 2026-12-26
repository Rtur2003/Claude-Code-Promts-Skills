"""Translation files written as code: `export default { ... }` in TypeScript and JavaScript, `return [ ... ]` in PHP.
Only plain texts are read; nothing is executed. Standard library only.

    read_script(text, "ts") -> Catalog, or None when there is no plain object with texts
"""

import re

from apei_code import tokenize
from locale_files import Catalog, Entry

ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "\n": ""}


def plain(token, lang):
    """The text of a string token, or None when it holds code (`${x}`, "$name")."""
    quote, body = token.text[0], token.text[1:-1]
    if quote not in "\"'`" or lang == "php" and quote == '"' and re.search(r"(?<!\\)(?:\\\\)*(?:\$\w|\{\$)", body) or quote == "`" and "${" in body:
        return None
    if lang == "php" and quote == "'":
        return re.sub(r"\\([\\'])", r"\1", body)
    return re.sub(r"\\(?:u\{([0-9a-fA-F]+)\}|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|(.))",
                  lambda m: chr(int(m.group(1) or m.group(2) or m.group(3), 16)) if not m.group(4) else ESCAPES.get(m.group(4), m.group(4)), body, flags=re.S)


class Reader:
    def __init__(self, tokens, lang):
        self.tokens, self.lang, self.leaves, self.open = tokens, lang, [], False  # open: a spread or an import adds keys

    def text(self, index):
        return self.tokens[index].text if 0 <= index < len(self.tokens) else ""

    def skip(self, index):
        """The index of the comma or closing bracket that ends the expression at index."""
        depth = 0
        while index < len(self.tokens):
            text = self.text(index)
            if not depth and text in (",", "}", "]", ")", ";"):
                return index
            depth += (text in ("(", "[", "{")) - (text in (")", "]", "}"))
            index += 1
        return index

    def value(self, index, path):
        """Reads one value and returns the index after it. A text that is put together at run time counts as present."""
        token = self.tokens[index] if index < len(self.tokens) else None
        if token is None:
            return index
        if token.text == "{" and self.lang != "php" or token.text == "[" and self.lang == "php" or token.text == "array" and self.text(index + 1) == "(":
            return self.skip(self.group(index + 1 + (token.text == "array"), path))
        end, parts, join = self.skip(index), [], "." if self.lang == "php" else "+"
        for at in range(index, end):
            here = self.tokens[at]
            if here.kind == "string" and parts is not None and (at - index) % 2 == 0:
                part = plain(here, self.lang)
                parts = None if part is None else parts + [part]
            elif here.text != join or (at - index) % 2 == 0:
                if here.text in ("as", "satisfies") and (at - index) % 2:
                    break
                parts = None
        self.leaves.append((path, "".join(parts) if parts else None, token.line))
        return end

    def group(self, index, path):
        """The inside of an object or array, from the first token after the bracket. Returns the index after its end."""
        number = 0
        while index < len(self.tokens) and self.text(index) not in ("}", "]", ")"):
            token = self.tokens[index]
            if token.text == ",":
                index += 1
                continue
            if token.text == "...":
                self.open, index = True, self.skip(index)
                continue
            if self.lang == "php":
                if self.text(index + 1) == "=>":
                    key = plain(token, "php") if token.kind == "string" else token.text
                    index = self.value(index + 2, path + (str(key),))
                else:
                    index = self.value(index, path + (str(number),))
                    number += 1
                continue
            key = plain(token, self.lang) if token.kind == "string" else token.text if token.kind in ("name", "number") else None
            if key is not None and self.text(index + 1) == ":":
                index = self.value(index + 2, path + (key,))
            else:  # shorthand, a method, or a computed name
                self.open = self.open or key is None
                if key is not None:
                    self.leaves.append((path + (key,), None, token.line))
                index = self.skip(index)
                if self.text(index) not in (",", "}"):
                    index += 1
        return index + 1


def read_script(text, lang):
    tokens = tokenize(text, lang)
    found, depth = [], 0
    for index, token in enumerate(tokens):
        before = tokens[index - 1].text if index else ""
        if not depth and (lang == "php" and before == "return" and token.text in ("[", "array") or lang != "php" and token.text == "{" and before in ("=", "default", "(")):
            reader = Reader(tokens, lang)
            reader.value(index, ())
            if any(value for _, value, _ in reader.leaves):
                found.append(reader)
        depth += (token.text in ("(", "[", "{")) - (token.text in (")", "]", "}"))
        if token.text == "(" and before.startswith("define") and depth == 1:
            depth = 0  # defineMessages({ ... })
    if len(found) != 1:
        return None
    catalog = Catalog("php" if lang == "php" else "json")
    catalog.open = found[0].open
    for path, value, line in found[0].leaves:
        catalog.add(".".join(path), Entry(value, line))
    return catalog
