"""A YAML reader for configuration files, because the Python standard library has none.

The original is shared/apei_yaml.py. Copies live next to the scripts that import it. Edit the original,
then run `python3 tools/sync_shared.py`.

It reads the YAML that people write by hand in workflows, manifests, and API specs: block and flow
collections, all scalar styles, comments, several documents, anchors, aliases, and `<<` merges. Tags
such as `!Ref` are dropped and the value is kept. Anything it does not understand raises YamlError with
a line number, so that a caller reports "not checked" instead of guessing.

    documents = load_all(text)        a list; mappings are Map, sequences are Seq
    node.line                         the line where the collection starts
    node.lines[key_or_index]          the line of that key or item
"""

import re

_INT = re.compile(r"[-+]?(?:0|[1-9][0-9]*)\Z|0o[0-7]+\Z|0x[0-9a-fA-F]+\Z")
_FLOAT = re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?\Z")
_BLOCK = re.compile(r"[|>]([+-]?[1-9]?|[1-9][+-]?)(?:[ \t]+#.*)?[ \t]*\Z")
_ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", "e": "\x1b",
            " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029"}
MAX_DEPTH = 100
MAX_NODES = 2_000_000


class YamlError(ValueError):
    def __init__(self, message, line):
        super().__init__(f"line {line}: {message}")
        self.line = line


class Map(dict):
    line = 0

    def __init__(self, *args):
        super().__init__(*args)
        self.lines = {}


class Seq(list):
    line = 0

    def __init__(self, *args):
        super().__init__(*args)
        self.lines = {}


def load_all(text):
    """Every document in the text."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    documents, current, start, seen, explicit = [], [], 1, False, False
    rows = text.split("\n")
    if ended := text.endswith("\n"):
        rows.pop()
    for number, line in enumerate(rows, 1):
        if re.match(r"---(?:[ \t]|\Z)", line):
            if seen or explicit:
                documents.append((current, start))
            rest = line[3:]
            current, start, explicit = ([" " * 3 + rest] if rest.strip() and not rest.strip().startswith("#") else [""]), number, True
            seen = bool(current[0].strip())
        elif re.match(r"\.\.\.(?:[ \t]|\Z)", line):
            if seen or explicit:
                documents.append((current, start))
            current, start, seen, explicit = [], number + 1, False, False
        elif line.startswith("%") and not seen and not explicit:
            current.append("")
        else:
            current.append(line)
            seen = seen or bool(line.strip() and not line.lstrip().startswith("#"))
    if seen or explicit:
        documents.append((current, start))
    return [_Parser(lines, offset, ended or n < len(documents)).document() for n, (lines, offset) in enumerate(documents, 1)]


def load(text):
    """The first document, or None when there is none."""
    documents = load_all(text)
    return documents[0] if documents else None


class _Parser:
    def __init__(self, lines, offset, ended):
        self.lines, self.offset, self.ended, self.at = lines, offset, ended, 0
        self.anchors, self.depth, self.nodes = {}, 0, 0

    # ---- lines

    def number(self, index=None):
        return (self.at if index is None else index) + self.offset

    def fail(self, message, index=None):
        raise YamlError(message, self.number(index))

    def skip_blank(self):
        while self.at < len(self.lines):
            stripped = self.lines[self.at].strip(" \t")
            if stripped and not stripped.startswith("#"):
                return True
            self.at += 1
        return False

    def indent(self):
        line = self.lines[self.at]
        width = len(line) - len(line.lstrip(" "))
        if line[width:width + 1] == "\t":
            self.fail("a tab is used for indentation")
        return width

    # ---- structure

    def document(self):
        if not self.skip_blank():
            return None
        value = self.block(-1)
        if self.skip_blank():
            self.fail("unexpected content")
        return value

    def block(self, parent):
        """The node that starts at the current line and is indented more than `parent`."""
        self.depth += 1
        self.nodes += 1
        if self.depth > MAX_DEPTH or self.nodes > MAX_NODES:
            self.fail("the document is nested too deeply or too large")
        try:
            width = self.indent()
            text = self.lines[self.at][width:]
            if text.startswith("? "):
                self.fail("complex keys (`? `) are not supported")
            if text.startswith("- ") or text.rstrip() == "-" or text.startswith("-\t"):
                return self.sequence(width)
            if self.key_end(text) is not None:
                return self.mapping(width)
            return self.value(text, width, parent)
        finally:
            self.depth -= 1

    def sequence(self, width):
        result = Seq()
        result.line = self.number()
        while self.skip_blank():
            here = self.indent()
            text = self.lines[self.at][here:]
            if here < width or not (text.startswith(("- ", "-\t")) or text.rstrip() == "-"):
                if here > width:
                    self.fail("the indentation does not match the list above")
                break
            if here > width:
                self.fail("the indentation does not match the list above")
            result.lines[len(result)] = self.number()
            rest = text[1:]
            inner = rest.lstrip(" \t")
            if not inner or inner.startswith("#"):
                self.at += 1
                result.append(self.nested(width))
            else:
                # "- key: value" opens a mapping whose column is where the key stands.
                self.lines[self.at] = " " * (here + 1 + len(rest) - len(inner)) + inner
                result.append(self.block(width))
        return result

    def mapping(self, width):
        result = Map()
        result.line = self.number()
        merges = []
        while self.skip_blank():
            here = self.indent()
            if here < width:
                break
            text = self.lines[self.at][here:]
            if here > width:
                self.fail("the indentation does not match the mapping above")
            if text.startswith("? "):
                self.fail("complex keys (`? `) are not supported")
            end = self.key_end(text)
            if end is None:
                if text.startswith(("- ", "-\t")) or text.rstrip() == "-":
                    self.fail("a list item stands where a key was expected")
                self.fail("expected `key: value`")
            key, line = self.key(text[:end]), self.number()
            rest = text[end + 1:].lstrip(" \t")
            if key == "<<":
                merges.append(self.entry(rest, width, here + end + 1))
                continue
            if key in result:
                self.fail(f"the key {key!r} appears twice")
            result.lines[key] = line
            result[key] = self.entry(rest, width, here + end + 1)
        for source in merges:
            for item in source if isinstance(source, Seq) else [source]:
                if not isinstance(item, Map):
                    self.fail("`<<` needs a mapping")
                for key, value in item.items():
                    if key not in result:
                        result[key] = value
                        result.lines[key] = item.lines.get(key, item.line)
        return result

    def entry(self, rest, width, column):
        """The value after `key:`; column is where that text starts."""
        if not rest or rest.startswith("#"):
            self.at += 1
            return self.nested(width, in_mapping=True)
        return self.value(rest, column, width)

    def nested(self, width, in_mapping=False):
        if not self.skip_blank():
            return None
        here = self.indent()
        text = self.lines[self.at][here:]
        dash = text.startswith(("- ", "-\t")) or text.rstrip() == "-"
        if here > width or (in_mapping and dash and here == width):
            return self.block(width if here > width else width - 1)
        return None

    def value(self, text, column, parent):
        """A node that starts with `text` on the current line. Leaves `at` on the line after it."""
        anchor, line = None, self.number()
        while text[:1] in ("&", "!"):
            match = re.match(r"(&|!)([^\s,\[\]{}]*|<[^>]*>)(?:[ \t]+|\Z)", text)
            if not match:
                self.fail("unreadable anchor or tag")
            if match.group(1) == "&":
                anchor = match.group(2)
            text = text[match.end():]
            if not text or text.startswith("#"):
                self.at += 1
                result = self.nested(parent, in_mapping=True)
                return self.remember(anchor, result)
        if text.startswith("*"):
            name = re.match(r"\*([^\s,\[\]{}]+)[ \t]*(?:#.*)?\Z", text)
            if not name:
                self.fail("unreadable alias")
            if name.group(1) not in self.anchors:
                self.fail(f"the alias *{name.group(1)} has no anchor")
            self.at += 1
            return self.anchors[name.group(1)]
        if text[0] in "|>":
            return self.remember(anchor, self.block_scalar(text, parent))
        if text[0] in "[{\"'":
            result = self.flow(text, parent)
            if isinstance(result, (Map, Seq)):
                result.line = line
            return self.remember(anchor, result)
        if text[0] in "%@`":
            self.fail(f"a plain value cannot start with {text[0]}")
        return self.remember(anchor, self.plain(text, parent))

    def remember(self, anchor, value):
        if anchor:
            self.anchors[anchor] = value
        return value

    # ---- scalars

    def key_end(self, text):
        """The index of the colon that ends a key at the start of `text`, or None."""
        lead = re.match(r"(?:[&!][^\s]*[ \t]+)+", text)
        if lead:
            end = self.key_end(text[lead.end():])
            return None if end is None else lead.end() + end
        if text[:1] in ('"', "'"):
            end = self.quote_end(text, 0)
            if end is None:
                return None
            after = re.match(r"[ \t]*:(?=[ \t]|\Z)", text[end + 1:])
            return end + after.end() if after else None
        if text[:1] in ("[", "{", "#", "|", ">", "%", "@", "`"):
            return None
        for match in re.finditer(r":(?=[ \t]|\Z)|[ \t]#", text):
            return match.start() if match.group().startswith(":") else None
        return None

    def key(self, text):
        text = re.sub(r"^(?:[&!][^\s]*[ \t]+)+", "", text.strip(" \t"))
        if text[:1] in ('"', "'"):
            return self.unquote(text)
        value = _plain_value(text)
        return text if value is None or isinstance(value, (float, bool)) else value

    @staticmethod
    def quote_end(text, start):
        """The index of the quote that closes the one at `start`, or None."""
        quote, index = text[start], start + 1
        while index < len(text):
            if quote == '"' and text[index] == "\\":
                index += 2
                continue
            if text[index] == quote:
                if quote == "'" and text[index + 1:index + 2] == "'":
                    index += 2
                    continue
                return index
            index += 1
        return None

    def unquote(self, text):
        body = text[1:-1]
        if text[0] == "'":
            return body.replace("''", "'")

        def escape(match):
            code = match.group(1)
            if code[0] in "xuU":
                return chr(int(code[1:], 16))
            if code not in _ESCAPES:
                self.fail(f"unknown escape \\{code}")
            return _ESCAPES[code]
        return re.sub(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)", escape, body, flags=re.S)

    def plain(self, text, parent):
        parts, first = [_strip_comment(text)], self.at
        ended = parts[0] != text.rstrip(" \t")
        self.at += 1
        blanks = 0
        while self.at < len(self.lines) and not ended:
            line = self.lines[self.at]
            stripped = line.strip(" \t")
            if not stripped:
                blanks += 1
                self.at += 1
                continue
            if len(line) - len(line.lstrip(" ")) <= parent or stripped.startswith("#"):
                break
            if self.key_end(stripped) is not None:
                self.fail("`key: value` inside a value that started on an earlier line")
            piece = _strip_comment(stripped)
            ended = piece != stripped
            parts.append(("\n" * blanks if blanks else " ") + piece)
            blanks = 0
            self.at += 1
        if re.search(r":(?:[ \t]|\Z)", parts[0]):  # the lines after it were looked at above
            self.fail("`: ` inside an unquoted value", first)
        if len(parts) > 1:
            return "".join(parts)
        return _plain_value(parts[0])

    def block_scalar(self, header, parent):
        match = _BLOCK.match(header)
        if not match:
            self.fail("unreadable block scalar header")
        mark = match.group(1)
        keep = "+" if "+" in mark else "-" if "-" in mark else ""
        digits = mark.strip("+-")
        self.at += 1
        width = max(parent, 0) + int(digits) if digits else None
        rows = []
        while self.at < len(self.lines):
            line = self.lines[self.at]
            here = len(line) - len(line.lstrip(" "))
            if not line.strip(" "):
                rows.append(line[width:] if width is not None else "")
            else:
                if width is None:
                    if here <= parent:
                        break
                    width = here
                if here < width:
                    break
                rows.append(line[width:])
            self.at += 1
        trailing = 0
        while rows and not rows[-1].strip(" "):
            rows.pop()
            trailing += 1
        if header[0] == "|":
            text = "\n".join(rows)
        else:
            text = ""
            for index, row in enumerate(rows):
                if index:
                    before = rows[index - 1]
                    if not row or row[0] in " \t" or (before and before[0] in " \t"):
                        text += "\n"
                    elif before:
                        text += " "
                text += row
        unfinished = not trailing and self.at >= len(self.lines) and not self.ended  # the file ends without a line break
        if keep == "-" or not rows or unfinished:
            return text + ("\n" * trailing if keep == "+" else "")
        return text + "\n" + ("\n" * trailing if keep == "+" else "")

    # ---- flow style: [a, b], {a: b}, "text"

    def flow(self, text, parent):
        """Reads a flow collection or a quoted scalar, which may go on over several lines."""
        self.buffer, self.buffer_line, self.pos = text, [self.at] * (len(text) + 1), 0
        self.flow_parent, self.last = parent, self.at
        result = self.flow_node()
        rest = self.buffer[self.pos:].split("\n")[0].strip(" \t")
        if rest and not (rest.startswith("#") and self.buffer[self.pos] in " \t"):
            self.fail("unexpected text after the value", self.last)
        self.at = self.last + 1
        return result

    def more(self):
        self.last += 1
        if self.last >= len(self.lines):
            self.fail("a bracket or quote is never closed", len(self.lines) - 1)
        line = self.lines[self.last]
        self.buffer += "\n" + line
        self.buffer_line += [self.last] * (len(line) + 1)

    def peek(self):
        """The next character that is not a space or in a comment."""
        while True:
            while self.pos < len(self.buffer) and self.buffer[self.pos] in " \t\n":
                self.pos += 1
            if self.pos >= len(self.buffer):
                self.more()
            elif self.buffer[self.pos] == "#" and (self.pos == 0 or self.buffer[self.pos - 1] in " \t\n"):
                end = self.buffer.find("\n", self.pos)
                self.pos = len(self.buffer) if end < 0 else end
            else:
                return self.buffer[self.pos]

    def flow_node(self):
        self.depth += 1
        self.nodes += 1
        if self.depth > MAX_DEPTH or self.nodes > MAX_NODES:
            self.fail("the document is nested too deeply or too large")
        try:
            char = self.peek()
            anchor = None
            while char in "&!":
                match = re.compile(r"[&!][^\s,\[\]{}]*").match(self.buffer, self.pos)
                if char == "&":
                    anchor = match.group()[1:]
                self.pos = match.end()
                char = self.peek()
            line = self.buffer_line[self.pos] + self.offset
            if char == "[":
                result = self.flow_sequence(line)
            elif char == "{":
                result = self.flow_mapping(line)
            elif char in "\"'":
                result = self.flow_quoted()
            else:
                result = self.flow_plain()
            return self.remember(anchor, result)
        finally:
            self.depth -= 1

    def flow_quoted(self):
        end = self.quote_end(self.buffer, self.pos)
        while end is None:
            self.more()
            end = self.quote_end(self.buffer, self.pos)
        raw = self.buffer[self.pos:end + 1]
        self.pos = end + 1
        raw = re.sub(r"\\\n[ \t]*", "", raw) if raw[0] == '"' else raw
        return self.unquote(re.sub(r"[ \t]*\n(?:[ \t]*\n)*[ \t]*", lambda m: "\n" * (m.group().count("\n") - 1) or " ", raw))

    def flow_plain(self):
        match = re.compile(r"(?:(?![,\[\]{}\n]|:(?:[\s,\[\]{}]|\Z)|[ \t]#).)+").match(self.buffer, self.pos)
        if not match:
            self.fail("unexpected character in a flow collection", self.buffer_line[self.pos])
        self.pos = match.end()
        text = match.group().strip(" \t")
        if text.startswith("*"):
            if text[1:] not in self.anchors:
                self.fail(f"the alias {text} has no anchor", self.buffer_line[self.pos - 1])
            return self.anchors[text[1:]]
        return _plain_value(text)

    def flow_sequence(self, line):
        result = Seq()
        result.line = line
        self.pos += 1
        while self.peek() != "]":
            result.lines[len(result)] = self.buffer_line[self.pos] + self.offset
            item = self.flow_node()
            if self.peek() == ":":  # [a: b] is a list with one small mapping
                self.pos += 1
                pair = Map({item: self.flow_node()})
                pair.line = pair.lines[item] = result.lines[len(result)]
                item = pair
            result.append(item)
            if self.peek() == ",":
                self.pos += 1
            elif self.peek() != "]":
                self.fail("expected , or ]", self.buffer_line[self.pos])
        self.pos += 1
        return result

    def flow_mapping(self, line):
        result = Map()
        result.line = line
        self.pos += 1
        while self.peek() != "}":
            at = self.buffer_line[self.pos] + self.offset
            key = self.flow_node()
            if isinstance(key, (Map, Seq)):
                self.fail("a collection cannot be a key", at - self.offset)
            value = None
            if self.peek() == ":":
                self.pos += 1
                value = None if self.peek() in ",}" else self.flow_node()
            result[key] = value
            result.lines[key] = at
            if self.peek() == ",":
                self.pos += 1
            elif self.peek() != "}":
                self.fail("expected , or }", self.buffer_line[self.pos])
        self.pos += 1
        return result


def _strip_comment(text):
    match = re.search(r"[ \t]#", text)
    return (text[:match.start()] if match else text).rstrip(" \t")


def _plain_value(text):
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if _INT.match(text):
        try:
            return int(text, 0) if text[:2] in ("0o", "0x") else int(text)
        except ValueError:  # Python refuses to read more than 4,300 digits
            return text
    if _FLOAT.match(text) and not re.match(r"[-+]?[0-9]+\Z", text):  # 007 stays text
        return float(text)
    return text
