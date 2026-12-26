"""Readers for translation files. Each returns a Catalog; nothing is executed. Standard library only,
plus apei_yaml for YAML.

    read_json, read_arb, read_xcstrings, read_android, read_strings, read_properties, read_po, read_yaml,
    read_xliff, read_resx
"""

import html
import json
import re
import xml.etree.ElementTree as ElementTree
from json.decoder import scanstring
from xml.parsers import expat

import apei_yaml

PLURAL_FORMS = {"zero", "one", "two", "few", "many", "other"}


class Broken(ValueError):
    """The program that loads this file will refuse it."""

    def __init__(self, message, line=0):
        super().__init__(message)
        self.line = line


class Entry:
    """text is the message; forms is {plural category: text} when the format itself separates them."""

    __slots__ = ("text", "forms", "line", "flags")

    def __init__(self, text, line, forms=None, flags=()):
        self.text, self.line, self.forms, self.flags = text, line, forms, flags

    def texts(self):
        return list(self.forms.items()) if self.forms is not None else [("", self.text)]


class Catalog:
    def __init__(self, kind):
        self.kind, self.entries, self.duplicates, self.locale = kind, {}, [], ""
        self.open = False  # more keys come from somewhere else, so nothing can be called missing
        self.done_by_format = set()  # keys that say themselves that they need no translation

    def add(self, key, entry):
        if key in self.entries:
            self.duplicates.append((key, entry.line, self.entries[key].line, texts_of(entry) == texts_of(self.entries[key])))
        self.entries[key] = entry


def texts_of(entry):
    return sorted(entry.texts())


# ---- JSON

_SPACE = re.compile(r"[ \t\r\n]*")
_SCALAR = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|true|false|null")


def json_leaves(text):
    """Yields (path, value, line) for every scalar and empty container, in file order, duplicates included.
    json.loads would drop duplicates and line numbers."""
    size, line_at, line = len(text), 0, 1
    stack, index, path, expect = [], 0, [], "value"

    def where(position):
        nonlocal line_at, line
        line += text.count("\n", line_at, position)
        line_at = position
        return line

    def fail(message, position):
        raise Broken(message, text.count("\n", 0, position) + 1)

    while True:
        index = _SPACE.match(text, index).end()
        if index >= size:
            if stack or expect == "value":
                fail("the file ends too early", size)
            return
        char = text[index]
        if expect == "end":
            fail("text after the end of the JSON value", index)
        if expect in ("key", "key or close"):
            if char == "}" and expect == "key or close":
                stack.pop()
                yield tuple(path), {}, where(index)
                index, expect = index + 1, "comma"
                if path and stack:
                    path.pop()
                expect = "comma" if stack else "end"
                continue
            if char != '"':
                fail("a comma stands before the closing bracket" if char == "}" else "a key in double quotes was expected", index)
            start = index
            try:
                name, index = scanstring(text, index + 1, False)
            except ValueError:
                fail("a string is never closed or has a wrong escape", start)
            index = _SPACE.match(text, index).end()
            if text[index:index + 1] != ":":
                fail("a colon is missing after a key", index)
            path.append(name)
            index, expect = index + 1, "value"
            continue
        if expect == "comma":
            kind = stack[-1]
            if char == ",":
                if kind[0] == "[":
                    kind[1] += 1
                    path.append(kind[1])
                    expect = "value"
                else:
                    expect = "key"
                index += 1
                continue
            if char != ("]" if kind[0] == "[" else "}"):
                fail("a comma or a closing bracket is missing", index)
            stack.pop()
            index += 1
            if path and stack:
                path.pop()
            expect = "comma" if stack else "end"
            continue
        # a value
        if char == "{":
            stack.append(["{", 0])
            index, expect = index + 1, "key or close"
            continue
        if char == "[":
            stack.append(["[", 0])
            index = _SPACE.match(text, index + 1).end()
            if text[index:index + 1] == "]":
                yield tuple(path), [], where(index)
                stack.pop()
                index += 1
                if path and stack:
                    path.pop()
                expect = "comma" if stack else "end"
            else:
                path.append(0)
                expect = "value"
            continue
        if char == '"':
            start = where(index)
            try:
                value, index = scanstring(text, index + 1, False)
            except ValueError:
                fail("a string is never closed or has a wrong escape", index)
        else:
            match = _SCALAR.match(text, index)
            if not match:
                fail("a comma stands before the closing bracket" if char in "]}" else "not a JSON value", index)
            start, value, index = where(index), json.loads(match.group()), match.end()
        yield tuple(path), value, start
        if path and stack:
            path.pop()
        expect = "comma" if stack else "end"


def dotted(path):
    return ".".join(map(str, path))


def read_json(text):
    catalog = Catalog("json")
    leaves = list(json_leaves(text))
    described = {path[:-1] for path, value, _ in leaves if path and path[-1] in ("defaultMessage", "message", "string") and isinstance(value, str)}
    plain = {path[:-1] for path, value, _ in leaves if path and path[-1] not in ("defaultMessage", "message", "string", "description", "developer_comment", "context", "comment", "character_limit")}
    described -= plain  # {"message": "...", "retry": "..."} is an ordinary group of texts
    lists = set()
    for path, value, line in leaves:
        if any(isinstance(part, int) for part in path):
            lists.add(path[:next(i for i, part in enumerate(path) if isinstance(part, int))])
            continue
        if not isinstance(value, str) or not path:
            continue
        if path[:-1] in described:
            if path[-1] in ("defaultMessage", "message", "string"):
                catalog.add(path[:-1], Entry(value, line))
            continue
        if any(path[:n] in described for n in range(1, len(path))) or str(path[0]).startswith(("@", "$")):
            continue
        catalog.add(path, Entry(value, line))
    catalog.entries = {dotted(key): entry for key, entry in catalog.entries.items()}
    catalog.duplicates = [(dotted(key), *rest) for key, *rest in catalog.duplicates]
    return catalog


def read_arb(text):
    catalog = Catalog("arb")
    for path, value, line in json_leaves(text):
        if path == ("@@locale",):
            catalog.locale = str(value)
        elif len(path) == 1 and isinstance(value, str) and not path[0].startswith("@"):
            catalog.add(path[0], Entry(value, line))
    return catalog


def read_xcstrings(text):
    """{language: Catalog}, and the source language."""
    lines = {}
    for path, _, line in json_leaves(text):
        if len(path) > 1 and path[0] == "strings":
            lines.setdefault(path[1:4], line)
            lines.setdefault(path[1:2], line)
    data = json.loads(text)
    source, found = data.get("sourceLanguage", "en"), {}
    strings = data.get("strings")
    if not isinstance(strings, dict):
        raise Broken("there is no `strings` object")
    languages = {source} | {lang for item in strings.values() for lang in (item.get("localizations") or {})}
    for lang in languages:
        found[lang] = Catalog("xcstrings")
    for key, item in strings.items():
        if item.get("shouldTranslate") is False or item.get("extractionState") == "stale" or not key.strip():
            continue
        places = item.get("localizations") or {}
        for lang in languages:
            place, line = places.get(lang), lines.get((key, "localizations", lang), lines.get((key,), 0))
            if place is None:
                if lang == source:
                    found[lang].add(key, Entry(key, line))
                continue
            plural = ((place.get("variations") or {}).get("plural")) or {}
            forms = {name: (part.get("stringUnit") or {}).get("value", "") for name, part in plural.items()}
            unit = place.get("stringUnit") or {}
            if forms:
                found[lang].add(key, Entry("", line, forms))
            elif "value" in unit and "substitutions" not in place:
                if unit.get("state") == "new" and lang != source:
                    continue
                found[lang].add(key, Entry(unit["value"], line, flags=("same",) if unit.get("state") == "translated" else ()))
            else:
                found[lang].add(key, Entry(None, line))  # device or substitution variants: present, not compared
    return source, found


# ---- Android

def _xml_tree(text):
    """The root element, with the source line of every element in the attribute "\\0line"."""
    builder = ElementTree.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")

    def refuse(*_):
        raise apei_yaml.YamlError("the file declares XML entities, which are not read", parser.CurrentLineNumber)

    parser.StartDoctypeDeclHandler = refuse
    parser.StartElementHandler = lambda tag, attrs: builder.start(tag, {**attrs, "\0line": str(parser.CurrentLineNumber)})
    parser.EndElementHandler = builder.end
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(re.sub(r"\A\s*<\?xml[^>]*\?>", lambda m: "\n" * m.group().count("\n"), text), True)
    except expat.ExpatError as error:
        raise Broken(f"not well-formed XML ({expat.errors.messages[error.code]})", error.lineno) from None
    return builder.close()


def read_android(text):
    root = _xml_tree(text)
    catalog = Catalog("android")
    if root.tag != "resources":
        return catalog
    for item in root:
        name, line = item.get("name"), int(item.get("\0line", 0))
        if item.tag not in ("string", "plurals", "string-array") or not name:
            continue
        if item.get("translatable") == "false" or item.get("http://schemas.android.com/tools}ignore", "").find("MissingTranslation") >= 0:
            catalog.done_by_format.add(name)
            continue
        if item.tag == "string-array":  # code reads the entries by number, so a shorter list crashes
            for number, part in enumerate(p for p in item if p.tag == "item"):
                catalog.add(f"{name}[{number}]", Entry(_inner(part), int(part.get("\0line", line))))
        elif item.tag == "string":
            catalog.add(name, Entry(_inner(item), line))
        else:
            catalog.add(name, Entry("", line, {part.get("quantity", ""): _inner(part) for part in item if part.tag == "item"}))
    return catalog


def _inner(element):
    """The content with its markup, without the example text of <xliff:g>."""
    out = element.text or ""
    for child in element:
        tag = child.tag.split("}")[-1]
        body = _inner(child)
        out += body if tag == "g" else f"<{tag}>{body}</{tag}>"
        out += child.tail or ""
    return out


# ---- XLIFF 1.2 and 2 (Angular, Xcode, many translation tools), .NET .resx

def _coded(element):
    """The text of a <source> or <target>; an inline code becomes a placeholder such as {INTERPOLATION}."""
    out = element.text or ""
    for child in element:
        tag = child.tag.split("}")[-1]
        if tag in ("x", "ph", "g", "pc", "bpt", "ept", "it", "bx", "ex", "sc", "ec"):
            name = child.get("equiv") or child.get("equivStart") or child.get("id") or ""
            out += "{%s}" % re.sub(r"[^\w.$-]", "_", name if re.match(r"[A-Za-z_$\d]", name) else "_" + name)
        out += (_coded(child) if tag in ("g", "pc", "mrk") else "") + (child.tail or "")
    return out


def read_xliff(text):
    """entries: the translations. source: the texts they come from, by the same key."""
    root = _xml_tree(text)
    catalog = Catalog("xliff")
    catalog.source = {}
    if root.tag.split("}")[-1] != "xliff":
        raise Broken("this is not an XLIFF file", 1)
    catalog.locale = root.get("trgLang") or ""
    for file in root.iter():
        kind = file.tag.split("}")[-1]
        if kind == "file":
            catalog.locale = catalog.locale or file.get("target-language") or ""
        if kind not in ("trans-unit", "unit"):
            continue
        key, line = file.get("id") or file.get("resname") or "", int(file.get("\0line", 0))
        before = [part for part in file.iter() if part.tag.split("}")[-1] == "source"]
        after = [part for part in file.iter() if part.tag.split("}")[-1] == "target"]
        if not key or not before or file.get("translate") == "no":
            continue
        name = key if len(key) < 40 else one_line(_coded(before[0]))  # Angular ids are long hashes
        while name in catalog.source:
            name += "'"
        catalog.source[name] = Entry("".join(map(_coded, before)), line)
        if after:
            state = after[0].get("state") or ""
            catalog.add(name, Entry("".join(map(_coded, after)), int(after[0].get("\0line", line)), flags=("same",) if state in ("final", "signed-off") else ()))
    return catalog


def one_line(text):
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:57] + "..."


def read_resx(text):
    catalog = Catalog("resx")
    for item in _xml_tree(text):
        value = item.find("value")
        if item.tag == "data" and item.get("name") and not item.get("type") and not item.get("mimetype") and value is not None:
            catalog.add(item.get("name"), Entry(value.text or "", int(item.get("\0line", 0))))
    return catalog


# ---- iOS .strings, Java .properties, gettext, YAML

_STRINGS = re.compile(r"""\s+|/\*.*?\*/|//[^\n]*|(?P<key>"(?:[^"\\]|\\.)*"|[\w.$-]+)\s*(?:=\s*(?P<value>"(?:[^"\\]|\\.)*"|[\w.$-]+)\s*)?(?P<end>;)""", re.S)


def _unquote(text):
    if not text.startswith('"'):
        return text
    return re.sub(r"\\(?:[Uu]([0-9a-fA-F]{4})|(.))", lambda m: chr(int(m.group(1), 16)) if m.group(1) else {"n": "\n", "t": "\t", "r": "\r"}.get(m.group(2), m.group(2)), text[1:-1], flags=re.S)


def read_strings(text):
    catalog, index = Catalog("strings"), 0
    while index < len(text):
        match = _STRINGS.match(text, index)
        if not match:
            raise Broken('expected "key" = "value"; (a quote or semicolon is missing here or on the line above)', text.count("\n", 0, index) + 1)
        if match.group("key"):
            line = text.count("\n", 0, match.start("key")) + 1 if len(catalog.entries) < 1 else line + text.count("\n", last, match.start("key"))
            last = match.start("key")
            key = _unquote(match.group("key"))
            catalog.add(key, Entry(_unquote(match.group("value")) if match.group("value") else key, line))
        index = match.end()
    return catalog


def read_properties(text):
    catalog, rows, number = Catalog("properties"), text.splitlines(), 0
    while number < len(rows):
        line, start = rows[number].lstrip(" \t\f"), number + 1
        number += 1
        if not line or line[0] in "#!":
            continue
        while re.search(r"(?<!\\)(?:\\\\)*\\\Z", line) and number < len(rows):
            line = line[:-1] + rows[number].lstrip(" \t\f")
            number += 1
        match = re.match(r"((?:[^\s=:\\]|\\.)+)[ \t\f]*[=:]?[ \t\f]*(.*)", line, re.S)
        if match:
            key, value = (re.sub(r"\\(?:u([0-9a-fA-F]{4})|(.))", lambda m: chr(int(m.group(1), 16)) if m.group(1) else {"n": "\n", "t": "\t", "r": "\r", "f": "\f"}.get(m.group(2), m.group(2)), part) for part in match.groups())
            catalog.add(key, Entry(value, start))
    return catalog


def read_po(text):
    """The key is the context plus the source text. A fuzzy entry counts as not translated, as in msgfmt."""
    catalog, item, field = Catalog("po"), {}, None
    catalog.source, catalog.plurals, catalog.header_line = {}, 0, 0

    def finish():
        nonlocal item, field
        done, item, field = item, {}, None
        if "msgid" not in done:
            return
        if not done["msgid"] and "msgctxt" not in done:
            count = re.search(r"nplurals\s*=\s*(\d+)", done.get("msgstr", ""))
            catalog.plurals, catalog.header_line = int(count.group(1)) if count else 0, done["line"]
            language = re.search(r"^Language:\s*([\w@-]+)", done.get("msgstr", ""), re.M)
            catalog.locale = language.group(1) if language else ""
            return
        key = (done.get("msgctxt", "") + "\x04" if "msgctxt" in done else "") + done["msgid"]
        flags = tuple(done.get("flags", ()))
        forms = {name[7:-1]: value for name, value in done.items() if name.startswith("msgstr[")}
        source = Entry(done["msgid"], done["line"], {"one": done["msgid"], "other": done["msgid_plural"]} if "msgid_plural" in done else None, flags)
        catalog.add(key, Entry("" if forms else done.get("msgstr", ""), done["line"], forms or None, flags))
        catalog.source[key] = source

    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#~"):
            if not line:
                finish()
            continue
        if line.startswith("#"):
            if "msgid" in item:
                finish()
            if line.startswith("#,"):
                item.setdefault("flags", []).extend(part.strip() for part in line[2:].split(","))
            continue
        match = re.match(r'(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?)\s*(".*")\Z', line)
        if match:
            field = match.group(1)
            if field in ("msgctxt", "msgid") and any(name.startswith("msgstr") for name in item):
                finish()
                field = match.group(1)
            if field == "msgid" or "line" not in item:
                item["line"] = number
            item[field] = _po_text(match.group(2), number)
        elif line.startswith('"') and field:
            item[field] += _po_text(line, number)
        else:
            raise Broken("not a line that gettext understands", number)
    finish()
    return catalog


def _po_text(quoted, number):
    if not re.fullmatch(r'"(?:[^"\\]|\\.)*"', quoted):
        raise Broken("a quote inside the text is not escaped, or the closing quote is missing", number)
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "r": "\r"}.get(m.group(1), m.group(1)), quoted[1:-1])


def read_yaml(text):
    """{locale: Catalog} for Rails files, whose first level is the locale; {"": Catalog} for any other file."""
    data = apei_yaml.load(text)
    found = {}
    if not isinstance(data, apei_yaml.Map):
        return found

    def fill(catalog, node, prefix):
        for key, value in node.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            line = node.lines.get(key, 0)
            if isinstance(value, apei_yaml.Map):
                if value and set(value) <= PLURAL_FORMS and "other" in value and all(isinstance(v, (str, int, float)) for v in value.values()):
                    catalog.add(name, Entry("", line, {k: str(v) for k, v in value.items()}))
                else:
                    fill(catalog, value, name)
            elif isinstance(value, str) or value is None:
                catalog.add(name, Entry(value if isinstance(value, str) else "", line))
    looks = [k for k in data if isinstance(k, str) and re.fullmatch(r"[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*", k) and isinstance(data[k], apei_yaml.Map)]
    if looks and len(looks) == len(data):
        for locale in looks:
            found[locale] = Catalog("yaml")
            fill(found[locale], data[locale], "")
    else:
        found[""] = Catalog("yaml")
        fill(found[""], data, "")
    return found


def visible(text):
    """The text without tags and entities, for comparing what people read."""
    return html.unescape(re.sub(r"<[^<>]*>", " ", text))
