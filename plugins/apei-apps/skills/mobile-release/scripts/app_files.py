"""Readers for the files of a mobile project: Android XML, Gradle, version catalogs, Xcode projects, ELF.

Nothing here is executed or evaluated. A file that cannot be read raises ReadError, so that the caller
reports "not checked". Standard library only.
"""

import re
import struct
from xml.parsers import expat

import apei_code


class ReadError(ValueError):
    pass


class Element:
    """An XML element with its line. Attribute names keep their prefix: android:exported."""
    __slots__ = ("tag", "attrs", "line", "children", "text")

    def __init__(self, tag, attrs, line):
        self.tag, self.attrs, self.line, self.children, self.text = tag, attrs, line, [], ""

    def get(self, name, default=None):
        return self.attrs.get("android:" + name, default)

    def every(self, *tags):
        for child in self.children:
            if not tags or child.tag in tags:
                yield child
            yield from child.every(*tags)

    def direct(self, *tags):
        return [c for c in self.children if c.tag in tags]


def read_xml(text):
    """The root element. A document type or an entity is refused: Android files have none."""
    parser, stack, root = expat.ParserCreate(), [], []

    def refuse(*_):
        raise ReadError("has a document type or entity, which is not read")

    def start(tag, attrs):
        element = Element(tag, attrs, parser.CurrentLineNumber)
        (stack[-1].children if stack else root).append(element)
        stack.append(element)

    def data(chars):
        if stack:
            stack[-1].text += chars

    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = refuse
    parser.StartElementHandler, parser.CharacterDataHandler = start, data
    parser.EndElementHandler = lambda _: stack.pop()
    body = re.sub(r"^\s*<\?xml[^>]*\?>", lambda m: "\n" * m.group().count("\n"), text.lstrip("\ufeff"), count=1)
    try:
        parser.Parse(body.encode("utf-8"), True)
    except expat.ExpatError as error:
        raise ReadError(f"not well-formed XML ({error})") from None
    return root[0]


def normal(name):
    return re.sub(r"[-_.]", "", name).lower()


class Statement:
    """One line of a Gradle file: `path` holds the labels of the blocks around it."""
    __slots__ = ("path", "name", "value", "line", "is_block")

    def __init__(self, path, tokens, is_block):
        self.path, self.line, self.is_block = path, tokens[0].line, is_block
        depth, equals = 0, None
        for index, token in enumerate(tokens):
            depth += (token.text in "([") - (token.text in ")]") if token.kind == "op" else 0
            if token.text == "=" and depth == 0:
                equals = index
                break
        if equals:
            names = [t.text for t in tokens[:equals] if t.kind == "name"]
            self.name, self.value = names[-1] if names else "", tokens[equals + 1:]
            if len(names) > 1 and names[-2] in ("lint", "testOptions"):
                self.path = (*path, names[-2])
        else:
            end = 1
            while end + 1 < len(tokens) and tokens[end].text == "." and tokens[end + 1].kind == "name":
                end += 2
            self.name, self.value = tokens[end - 1].text, tokens[end:]

    def strings(self):
        return [unquote(t.text) for t in self.value if t.kind == "string"]

    def numbers(self):
        return [int(t.text.replace("_", "")) for t in self.value if t.kind == "number" and re.fullmatch(r"[\d_]+", t.text)]

    def names(self):
        return [t.text for t in self.value if t.kind == "name"]


def unquote(text):
    return re.sub(r"^(\"\"\"|'''|[\"'])|(\"\"\"|'''|[\"'])$", "", text)


def read_gradle(text, kotlin):
    """The statements of a build file, in order. Groovy strings read like Dart strings."""
    tokens, stack, result, at = apei_code.tokenize(text, "kotlin" if kotlin else "dart"), [], [], 0
    while at < len(tokens):
        if tokens[at].kind == "op" and tokens[at].text in "{};":
            if tokens[at].text == "}" and stack:
                stack.pop()
            elif tokens[at].text == "{":
                stack.append("")
            at += 1
            continue
        start, depth = at, 0
        while at < len(tokens):
            token, before = tokens[at], tokens[at - 1]
            if token.kind == "op" and depth == 0 and token.text in "{};":
                break
            if at > start and depth == 0 and token.line > before.line + before.text.count("\n") and token.text not in (".", "=", "?.", "?", ":", "||", "&&", "+") \
                    and before.text not in ("=", ".", ",", "+", "?", ":", "||", "&&"):
                break
            if token.kind == "op":
                depth += (token.text in "([") - (token.text in ")]")
            at += 1
        is_block = at < len(tokens) and tokens[at].text == "{"
        statement = Statement(tuple(stack), tokens[start:at], is_block)
        result.append(statement)
        if is_block:
            stack.append(" ".join(unquote(t.text) for t in tokens[start:at] if t.kind in ("name", "string")))
            at += 1
    return result


def read_catalog(text):
    """{normal name: version text} of the [versions] table in a version catalog."""
    result, inside = {}, False
    for line in text.splitlines():
        if line.lstrip().startswith("["):
            inside = line.strip() == "[versions]"
        elif inside and (match := re.match(r"\s*[\"']?([\w.-]+)[\"']?\s*=\s*[\"']([^\"']+)[\"']", line)):
            result[normal(match.group(1))] = match.group(2)
    return result


# --- Xcode ----------------------------------------------------------------------------------------------------

_PBX = re.compile(r'\s+|//[^\n]*|/\*.*?\*/|"((?:[^"\\]|\\.)*)"|([\w./$:+@~<>-]+)|([{}()=;,])', re.S)


def read_pbxproj(text):
    """The `objects` table of project.pbxproj, which is an old-style property list."""
    tokens, at = [], 0
    while at < len(text):
        match = _PBX.match(text, at)
        if not match:
            raise ReadError(f"unexpected character at line {text.count(chr(10), 0, at) + 1}")
        if match.group(1) is not None:
            tokens.append(("text", re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), match.group(1))))
        elif match.group(2):
            tokens.append(("text", match.group(2)))
        elif match.group(3):
            tokens.append(("op", match.group(3)))
        at = match.end()
    stack, current, key = [], None, None
    for number, (kind, value) in enumerate(tokens):
        if kind == "op" and value in "{(":
            new = {} if value == "{" else []
            if current is None:
                root = new
            elif isinstance(current, dict):
                current[key] = new
            else:
                current.append(new)
            stack.append((current, key))
            current, key = new, None
        elif kind == "op" and value in "})":
            if not stack:
                raise ReadError("unbalanced brackets")
            current, key = stack.pop()
            if current is None:
                break
        elif kind == "text":
            if isinstance(current, list):
                current.append(value)
            elif isinstance(current, dict):
                if tokens[number - 1] == ("op", "="):
                    current[key] = value
                else:
                    key = value
    else:
        raise ReadError("ends early (a merge conflict?)")
    objects = root.get("objects") if isinstance(root, dict) else None
    if not isinstance(objects, dict):
        raise ReadError("has no objects table")
    return {k: v for k, v in objects.items() if isinstance(v, dict)}


class Target:
    """An application target and its build configurations: [(name, settings of project and target merged, uses an xcconfig)]."""

    def __init__(self, name, kind, configurations):
        self.name, self.kind, self.configurations = name, kind, configurations

    def values(self, key):
        return [(name, settings[key]) for name, settings, _ in self.configurations if key in settings]


def targets_of(objects):
    def configurations(owner):
        found = objects.get(owner.get("buildConfigurationList", ""), {}).get("buildConfigurations", [])
        return {objects[i].get("name", ""): objects[i] for i in found if i in objects}
    project = next((o for o in objects.values() if o.get("isa") == "PBXProject"), {})
    base, result = configurations(project), []
    for item in objects.values():
        if item.get("isa") == "PBXNativeTarget":
            kind = item.get("productType", "").rsplit(".", 1)[-1]
            merged = []
            for name, own in configurations(item).items():
                shared = base.get(name, {})
                settings = {**as_dict(shared.get("buildSettings")), **as_dict(own.get("buildSettings"))}
                merged.append((name, settings, "baseConfigurationReference" in own or "baseConfigurationReference" in shared))
            result.append(Target(item.get("name", "?"), "app" if item.get("productType") == "com.apple.product-type.application" else kind, merged))
    return result


def as_dict(value):
    return value if isinstance(value, dict) else {}


# --- native libraries -----------------------------------------------------------------------------------------

def load_alignment(head):
    """The smallest alignment of the loadable segments of a 64-bit ELF file, or None when it is something else."""
    if len(head) < 64 or head[:4] != b"\x7fELF" or head[4] != 2 or head[5] != 1:
        return None
    offset, = struct.unpack_from("<Q", head, 32)
    size, count = struct.unpack_from("<HH", head, 54)
    found = []
    for index in range(count):
        at = offset + index * size
        if size < 56 or at + 56 > len(head):
            return None
        if struct.unpack_from("<I", head, at)[0] == 1:
            found.append(struct.unpack_from("<Q", head, at + 48)[0])
    return min(found) if found else None
