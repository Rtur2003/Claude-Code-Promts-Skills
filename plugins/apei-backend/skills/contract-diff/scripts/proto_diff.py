"""Compares two sets of protobuf files (proto2, proto3, editions) by full name."""

import re

TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|[A-Za-z_][\w]*|\.?\d[\w.+]*|\s+|.', re.S)
VARINT = {"int32", "uint32", "int64", "uint64", "bool"}
GROUPS = ({"int32", "uint32", "int64", "uint64", "bool"}, {"sint32", "sint64"}, {"string", "bytes"}, {"fixed32", "sfixed32"}, {"fixed64", "sfixed64"})
SCALARS = set().union(*GROUPS, {"double", "float"})


# What a file means when it says nothing, from the FeatureSet message in descriptor.proto of protobuf.
DEFAULTS = {"proto2": {"field_presence": "EXPLICIT", "enum_type": "CLOSED", "repeated_field_encoding": "EXPANDED", "utf8_validation": "NONE", "message_encoding": "LENGTH_PREFIXED"},
            "proto3": {"field_presence": "IMPLICIT", "enum_type": "OPEN", "repeated_field_encoding": "PACKED", "utf8_validation": "VERIFY", "message_encoding": "LENGTH_PREFIXED"}}
DEFAULTS["edition"] = {**DEFAULTS["proto3"], "field_presence": "EXPLICIT"}


def features(text):
    """{name: VALUE} of `features.name = VALUE` and `features = { name: VALUE }`."""
    found = dict(re.findall(r"\bfeatures \. (\w+) = (\w+)", text))
    for group in re.findall(r"\bfeatures (?:= )?\{([^{}]*)\}", text):
        found.update(re.findall(r"(\w+) : (\w+)", group))
    return found


class ProtoError(ValueError):
    pass


class Field:
    def __init__(self, name, number, type_, label, oneof, line):
        self.name, self.number, self.type, self.label, self.oneof, self.line = name, number, type_, label, oneof, line
        self.json_name = ""
        self.features = {}


class Message:
    def __init__(self, name, path, line):
        self.name, self.path, self.line = name, path, line
        self.fields, self.reserved, self.reserved_names, self.oneofs = {}, [], set(), {}
        self.local, self.features = False, {}

    def is_reserved(self, number):
        return any(low <= number <= high for low, high in self.reserved)


class Enum(Message):
    def __init__(self, name, path, line):
        super().__init__(name, path, line)
        self.values = {}  # name -> (number, line)


class Protos:
    def __init__(self):
        self.messages, self.enums, self.services, self.packages = {}, {}, {}, {}

    def read(self, text, path):
        self.path, self.tokens, line = path, [], 1
        for match in TOKEN.finditer(text):
            value = match.group()
            if value[:2] == "/*" and not value.endswith("*/"):
                raise ProtoError(f"line {line}: a comment does not end")
            if not value.isspace() and value[:2] not in ("//", "/*"):
                self.tokens.append((value, line))
            line += value.count("\n")
        self.at, self.package, self.local, self.syntax = 0, "", False, "proto2"
        self.features = dict(DEFAULTS["proto2"])
        mine = set(self.messages), set(self.enums)
        while self.at < len(self.tokens):
            self.top()
        self.packages[path] = self.package
        for item in [i for n, i in self.messages.items() if n not in mine[0] or i.path == path]:
            for field in item.fields.values():
                field.features = {**self.features, **field.features}
        for item in [i for n, i in self.enums.items() if n not in mine[1] or i.path == path]:
            item.features = {**self.features, **item.features}
        return self

    def peek(self, offset=0):
        return self.tokens[self.at + offset][0] if self.at + offset < len(self.tokens) else ""

    def line(self):
        return self.tokens[min(self.at, len(self.tokens) - 1)][1]

    def take(self, expected=None):
        value = self.peek()
        if not value or (expected and value != expected):
            raise ProtoError(f"line {self.line()}: expected {expected or 'more input'}, found {value or 'the end of the file'}")
        self.at += 1
        return value

    def statement(self):
        """Skips to the end of a statement, over nested braces, and returns its text."""
        depth, start = 0, self.at
        while True:
            token = self.take()
            depth += (token in "{[(") - (token in "}])")
            if depth <= 0 and (token == ";" or token == "}"):
                return " ".join(t for t, _ in self.tokens[start:self.at])

    def dotted(self):
        name = ""
        while self.peek() == "." or re.match(r"[A-Za-z_]", self.peek()):
            name += self.take()
            if not name.endswith(".") and self.peek() != ".":
                break
        return name

    def full(self, scope, name):
        return ".".join(p for p in (scope, name) if p)

    def top(self):
        word = self.peek()
        if word == "package":
            self.take()
            self.package = self.dotted()
            self.take(";")
        elif word in ("message", "enum", "service", "extend"):
            self.block(self.package)
        elif word == ";":
            self.take()
        elif word in ("syntax", "edition"):
            text = self.statement()
            self.syntax = "edition" if word == "edition" else "proto3" if "proto3" in text else "proto2"
            self.features = dict(DEFAULTS[self.syntax])
        elif word in ("import", "option"):
            text = self.statement()
            self.features.update(features(text) if word == "option" else {})
        elif word in ("local", "export") and self.peek(1) in ("message", "enum"):  # edition 2024 visibility
            self.local = self.take() == "local"
        else:
            raise ProtoError(f"line {self.line()}: `{word}` is not a definition")

    def block(self, scope):
        line, word = self.line(), self.take()
        if word == "message":
            self.message(self.full(scope, self.take()), line)
        elif word == "enum":
            self.enum(self.full(scope, self.take()), line)
        elif word == "service":
            self.service(self.full(scope, self.take()))
        else:  # extend: extension numbers belong to another message
            self.statement()

    def message(self, name, line):
        item = self.messages[name] = Message(name, self.path, line)
        item.local, self.local = self.local, False
        self.take("{")
        self.members(item, "")
        self.take("}")

    def members(self, item, oneof):
        while self.peek() != "}":
            word, following = self.peek(), self.peek(1)
            if word == ";":
                self.take()
            elif word in ("message", "enum") and re.match(r"[A-Za-z_]", following) and self.peek(2) == "{":
                self.block(item.name)
            elif word in ("local", "export") and following in ("message", "enum"):
                self.take()
            elif word == "extend" and re.match(r"[A-Za-z_.]", following):
                self.statement()
            elif word == "oneof" and self.peek(2) == "{":
                self.take()
                label = self.take()
                self.take("{")
                self.members(item, label)
                self.take("}")
            elif word in ("option", "extensions") and self.peek(1) != "=" and self.peek(2) != "=":
                self.statement()
            elif word == "option":
                self.statement()
            elif word == "reserved" and (following[:1] in "\"'" or following[:1].isdigit() or (following and self.peek(2) in (",", ";"))):
                self.reserved(item)
            else:
                self.field(item, oneof)

    def reserved(self, item):
        self.take()
        while self.peek() != ";":
            token = self.take()
            if token == ",":
                continue
            if token[0] in "\"'":
                item.reserved_names.add(token[1:-1])
            elif token[0].isdigit() or token == "-":
                low = -int(self.take(), 0) if token == "-" else int(token, 0)
                high = low
                if self.peek() == "to":
                    self.take()
                    bound = self.take()
                    high = 2 ** 31 if bound == "max" else -int(self.take(), 0) if bound == "-" else int(bound, 0)
                item.reserved.append((low, high))
            else:
                item.reserved_names.add(token)
        self.take(";")

    def field(self, item, oneof):
        line, label = self.line(), ""
        if self.peek() in ("optional", "required", "repeated") and re.match(r"[A-Za-z_.]", self.peek(1)) and self.peek(2) != "=":
            label = self.take()
        if self.peek() == "map" and self.peek(1) == "<":
            self.at += 2
            key = self.dotted()
            self.take(",")
            kind = f"map<{key}, {self.dotted()}>"
            self.take(">")
            label = "repeated"
        elif self.peek() == "group":
            self.take()
            name = self.take()
            self.take("=")
            number = int(self.take(), 0)
            if self.peek() == "[":
                self.brackets()
            self.message(self.full(item.name, name), line)
            field = item.fields[number] = Field(name.lower(), number, name, label, oneof, line)
            field.features = {"message_encoding": "DELIMITED", **self.presence(field)}
            return
        else:
            kind = self.dotted()
        name = self.take()
        self.take("=")
        try:
            number = int(self.take(), 0)
        except ValueError as error:
            raise ProtoError(f"line {line}: a field number is not a number") from error
        field = item.fields[number] = Field(name, number, kind, label, oneof, line)
        if oneof:
            item.oneofs.setdefault(oneof, set()).add(number)
        if self.peek() == "[":
            options = self.brackets()
            field.features = features(options)
            if packed := re.search(r"(?<!\. )\bpacked = (true|false)", options):
                field.features["repeated_field_encoding"] = "PACKED" if packed.group(1) == "true" else "EXPANDED"
            match = re.search(r"\bjson_name = [\"']([^\"']*)", options)
            field.json_name = match.group(1) if match else ""
        field.features.update(self.presence(field))
        self.take(";")

    @staticmethod
    def presence(field):
        """The labels of proto2 and proto3, in the words of editions."""
        return {"field_presence": {"required": "LEGACY_REQUIRED", "optional": "EXPLICIT"}[field.label]} if field.label in ("required", "optional") else {}

    def brackets(self):
        start, depth = self.at, 0
        while True:
            token = self.take()
            depth += (token in "[{") - (token in "]}")
            if not depth:
                return " ".join(t for t, _ in self.tokens[start:self.at])

    def enum(self, name, line):
        item = self.enums[name] = Enum(name, self.path, line)
        item.local, self.local = self.local, False
        self.take("{")
        while self.peek() != "}":
            word = self.peek()
            if word == ";":
                self.take()
            elif word == "option" and self.peek(1) != "=":
                item.features.update(features(self.statement()))
            elif word == "reserved" and self.peek(1) != "=":
                self.reserved(item)
            else:
                line, label = self.line(), self.take()
                self.take("=")
                sign = -1 if self.peek() == "-" else 1
                if sign < 0:
                    self.take()
                item.values[label] = (sign * int(self.take(), 0), line)
                if self.peek() == "[":
                    self.brackets()
                self.take(";")
        self.take("}")

    def service(self, name):
        methods = self.services[name] = {}
        self.take("{")
        while self.peek() != "}":
            if self.peek() != "rpc":
                self.statement() if self.peek() != ";" else self.take()
                continue
            self.take()
            line, label = self.line(), self.take()
            sides = []
            for position in (0, 1):
                if position:
                    self.take("returns")
                self.take("(")
                stream = self.peek() == "stream" and self.peek(1) != ")"
                if stream:
                    self.take()
                sides.append((self.dotted(), stream))
                self.take(")")
            if self.peek() == "{":
                self.statement()
            else:
                self.take(";")
            methods[label] = (*sides, line, self.path)
        self.take("}")


def group(kind):
    return next((g for g in GROUPS if kind in g), None)


def compare(old, new, out):
    moved = {}
    for path, package in old.packages.items():
        now = new.packages.get(path)
        if now is not None and now != package and package:
            moved[package] = now
            out.add("HIGH", "package-changed", package, f"The package went from {package} to {now or 'none'}. RPC paths, Any type URLs, and generated names all contain it.", path=path)
    def renamed(name):
        for package, now in moved.items():
            if name.startswith(package + "."):
                return (now + "." if now else "") + name[len(package) + 1:]
        return name
    gone = {n: a for n, a in [*old.messages.items(), *old.enums.items()] if renamed(n) not in new.messages and renamed(n) not in new.enums}
    by_file = {}
    for name, a in gone.items():
        if name.rpartition(".")[0] not in gone:  # a nested type goes with its parent
            by_file.setdefault(a.path, []).append(name)
    for path, names in by_file.items():
        what = f"{names[0]} and {len(names) - 1} more" if len(names) > 3 else ", ".join(names)
        needed = any(used(old, n) or n in old.enums for n in names)
        out.add("HIGH" if needed else "MEDIUM", "type-removed", what, f"{'This type is' if len(names) == 1 else 'These types are'} gone. Code that uses {'it' if len(names) == 1 else 'them'} does not compile, "
                "and stored or queued data in that shape cannot be read.", path=path)
    for name, a in [*old.messages.items(), *old.enums.items()]:
        b = new.messages.get(renamed(name)) or new.enums.get(renamed(name))
        if b is not None and b.local and not a.local:
            out.add("MEDIUM", "type-now-local", name, "This type is now `local`, so .proto files outside this one cannot use it any more.", b.line, b.path)
    strings = {}
    for name, a in old.messages.items():
        b = new.messages.get(renamed(name))
        for number, field in a.fields.items() if b is not None else ():
            other = b.fields.get(number)
            if other and field.type == other.type == "string" and (field.features["utf8_validation"], other.features["utf8_validation"]) == ("NONE", "VERIFY"):
                strings.setdefault(b.path, []).append((f"{name}.{field.name}", other.line))
    for path, places in strings.items():
        more = f" The same goes for {len(places) - 1} other string field(s) in this file." if len(places) > 1 else ""
        out.add("MEDIUM", "utf8-now-checked", places[0][0], "Strings are now checked: a message with bytes that are no valid UTF-8 was accepted and is now refused." + more, places[0][1], path)
    for name, a in old.messages.items():
        b = new.messages.get(renamed(name))
        out.compared += 1
        if b is not None:
            fields(name, a, b, old, new, out, renamed)
    for name, a in old.enums.items():
        b = new.enums.get(renamed(name))
        out.compared += 1
        if b is not None:
            enums(name, a, b, out)
    for name, methods in old.services.items():
        other = new.services.get(renamed(name))
        path = next((m[3] for m in methods.values()), "")
        if other is None:
            out.add("HIGH", "service-removed", name, "This service is gone. Every call to it returns UNIMPLEMENTED.", path=path)
            continue
        for label, (request, response, _, where) in methods.items():
            out.compared += 1
            now = other.get(label)
            if now is None:
                out.add("HIGH", "rpc-removed", f"{name}.{label}", "This method is gone. Calls to it return UNIMPLEMENTED.", path=where)
                continue
            for side, a, b in (("request", request, now[0]), ("response", response, now[1])):
                if a[0].split(".")[-1] != b[0].split(".")[-1]:
                    out.add("HIGH", "rpc-type-changed", f"{name}.{label}", f"The {side} type went from {a[0]} to {b[0]}. Unless both have the same field numbers and types, the bytes are misread.", now[2], where)
                if a[1] != b[1]:
                    out.add("HIGH", "rpc-type-changed", f"{name}.{label}", f"The {side} is {'now' if b[1] else 'no longer'} a stream. Existing clients speak the other protocol.", now[2], where)
        out.ok(len(set(other) - set(methods)))
    out.ok(len(set(new.messages) - {renamed(n) for n in old.messages}) + len(set(new.enums) - {renamed(n) for n in old.enums}) + len(set(new.services) - {renamed(n) for n in old.services}))


def used(protos, name):
    short = name.rsplit(".", 1)[-1]
    kinds = {f.type.rsplit(".", 1)[-1].rstrip(">") for m in protos.messages.values() for f in m.fields.values() if m.name != name}
    calls = {side[0].rsplit(".", 1)[-1] for methods in protos.services.values() for method in methods.values() for side in method[:2]}
    return short in kinds or short in calls


def fields(name, a, b, old, new, out, renamed):
    by_name = {f.name: f for f in b.fields.values()}
    for number, field in a.fields.items():
        place, other = f"{name}.{field.name}", b.fields.get(number)
        out.compared += 1
        if other is None:
            again = by_name.get(field.name)
            if again:
                out.add("HIGH", "field-renumbered", place, f"The field number went from {number} to {again.number}. Old and new programs no longer see each other's value.", again.line, b.path)
            elif not b.is_reserved(number):
                out.add("HIGH", "removed-without-reserved", place, f"Field {number} was removed and its number is free for reuse. The next person who takes it makes old data decode as something else. "
                        f"Add `reserved {number};` and `reserved \"{field.name}\";`.", b.line, b.path)
            else:
                name_too = field.name in b.reserved_names
                out.add("LOW", "field-removed", place, f"Field {number} was removed and reserved, so the wire format is safe. Code that reads it stops compiling."
                        + ("" if name_too else " Reserve the name too, so that JSON and text data keep parsing."), b.line, b.path)
            continue
        same_type = kind_name(field.type) == kind_name(other.type) or renamed(field.type) == other.type
        if other.name != field.name and not same_type:
            out.add("HIGH", "field-number-reused", place, f"Number {number} was {field.type} {field.name} and is now {other.type} {other.name}. Old data decodes as the wrong field.", other.line, b.path)
            continue
        if other.name != field.name:
            out.add("MEDIUM", "field-renamed", place, f"Renamed to {other.name}. The binary format is the same, but JSON, text format, field masks, and source code use the name.", other.line, b.path)
        if not same_type:
            change(place, field, other, old, new, out, b.path)
        labels(place, field, other, out, b.path, {n.rsplit(".", 1)[-1] for n in (*old.enums, *new.enums)})
        if field.json_name != other.json_name and (field.json_name or other.json_name):
            out.add("MEDIUM", "json-name-changed", place, "json_name changed, so JSON clients see another key.", other.line, b.path)
        if other.oneof and not field.oneof:
            group_before = [n for n in b.oneofs[other.oneof] if n in a.fields]
            if other.oneof in a.oneofs:
                out.add("HIGH", "moved-into-oneof", place, f"Moved into the existing oneof {other.oneof}. Setting one member clears the others, so data is lost in a round trip.", other.line, b.path)
            elif len(group_before) > 1:
                out.add("MEDIUM", "moved-into-oneof", place, f"Several existing fields became the oneof {other.oneof}. Safe only if no program ever set more than one of them.", other.line, b.path)
            else:
                out.ok()
    for number, other in b.fields.items():
        if number not in a.fields:
            if a.is_reserved(number):
                out.add("HIGH", "reserved-number-used", f"{name}.{other.name}", f"Number {number} was reserved, which means that old data may still contain another field under it.", other.line, b.path)
            elif other.features["field_presence"] == "LEGACY_REQUIRED" and other.label != "repeated":
                out.add("HIGH", "new-required-input", f"{name}.{other.name}", "New required field. Messages from old programs do not have it and fail to parse.", other.line, b.path)
            elif not any(f.name == other.name for f in a.fields.values()):
                out.ok()
    lost = [r for r in a.reserved if not all(b.is_reserved(n) or n in b.fields for n in (r[0], r[1]))]
    if lost:
        out.add("MEDIUM", "reserved-removed", name, f"Reserved number(s) {', '.join(str(low) if low == high else f'{low} to {high}' for low, high in lost[:4])} were freed. Keep them reserved for good.", b.line, b.path)


def kind_name(kind):
    return re.sub(r"[\w.]*\.", "", kind)


def change(place, field, other, old, new, out, path):
    shared = group(field.type)
    shown = f"The type went from {field.type} to {other.type}. "
    enums = lambda protos: {n.rsplit(".", 1)[-1] for n in protos.enums}
    a, b = kind_name(field.type), kind_name(other.type)
    maps = [re.fullmatch(r"map<([\w.]+), ([\w.]+)>", t) for t in (field.type, other.type)]
    if all(maps) and all(x == y or y in (group(x) or ()) for x, y in zip(maps[0].groups(), maps[1].groups())):
        out.add("MEDIUM", "field-type-changed", place, shown + "The entries are still read, but values that do not fit the new type are cut off without an error.", other.line, path)
    elif shared and other.type in shared:
        text = {"string": "The bytes are compatible only while they are valid UTF-8."}.get("string" if "string" in shared else "", "Values that do not fit the new type are cut off without an error.")
        out.add("MEDIUM", "field-type-changed", place, shown + text, other.line, path)
    elif (a in enums(old) and other.type in VARINT) or (b in enums(new) and field.type in VARINT):
        out.add("MEDIUM", "field-type-changed", place, shown + "Compatible on the wire, but JSON and generated code differ.", other.line, path)
    elif {field.type, other.type} & {"bytes"} and (a not in SCALARS or b not in SCALARS):
        out.add("MEDIUM", "field-type-changed", place, shown + "Compatible only if the bytes always hold that message.", other.line, path)
    elif a not in SCALARS and b not in SCALARS and "map<" not in field.type + other.type and a not in enums(old) and b not in enums(new):
        out.add("MEDIUM", "field-type-changed", place, shown + "Safe only if both messages have the same numbers and types. This script does not compare them with each other.", other.line, path)
    else:
        out.add("HIGH", "field-type-changed", place, shown + "The two are encoded differently, so old data is misread or dropped.", other.line, path)


def presence(field, enum_names):
    """How the field tells "not set" from "zero". Messages and members of a oneof always can."""
    message = field.type not in SCALARS and kind_name(field.type) not in enum_names
    found = field.features["field_presence"]
    return "EXPLICIT" if found == "IMPLICIT" and (message or field.oneof) else found


def labels(place, field, other, out, path, enum_names):
    many = (field.label == "repeated", other.label == "repeated")
    before, after = presence(field, enum_names), presence(other, enum_names)
    message = not {field.type, other.type} & SCALARS and not {kind_name(field.type), kind_name(other.type)} & enum_names and "map<" not in field.type + other.type
    if message and field.features["message_encoding"] != other.features["message_encoding"]:
        out.add("HIGH", "field-encoding-changed", place, f"message_encoding went from {field.features['message_encoding']} to {other.features['message_encoding']}. The two have different wire types, so old data in this field is lost.", other.line, path)
    if many[0] != many[1]:
        packed = field.type in SCALARS - {"string", "bytes"} and (field if many[0] else other).features["repeated_field_encoding"] == "PACKED"
        out.add("HIGH" if packed else "MEDIUM", "field-label-changed", place, f"The field is {'now' if many[1] else 'no longer'} repeated. "
                + ("These repeated numbers are packed, which a singular reader cannot parse." if packed else "A singular reader keeps only the last value, or merges messages."), other.line, path)
    elif many[0]:
        pass
    elif "LEGACY_REQUIRED" in (before, after) and before != after:
        out.add("HIGH", "field-label-changed", place, f"The field {'is now required' if after == 'LEGACY_REQUIRED' else 'is no longer required'}. Programs on the other side of a `required` change refuse the message.", other.line, path)
    elif before != after and field.oneof == other.oneof:
        out.add("LOW", "field-label-changed", place, f"The field {'now tells' if after == 'EXPLICIT' else 'no longer tells'} \"not set\" from zero. The wire format is the same; generated code {'gains' if after == 'EXPLICIT' else 'loses'} presence (a pointer or has-method).", other.line, path)


def enums(name, a, b, out):
    if a.features["enum_type"] != b.features["enum_type"]:
        closed = b.features["enum_type"] == "CLOSED"
        out.add("MEDIUM" if closed else "LOW", "enum-type-changed", name, f"The enum is now {'closed' if closed else 'open'}. A number that the program does not know "
                + ("no longer shows up in the field; it lands among the unknown fields, and the field looks unset." if closed else "now shows up in the field instead of among the unknown fields."), b.line, b.path)
    numbers = {}
    for label, (number, line) in b.values.items():
        numbers.setdefault(number, (label, line))
    for label, (number, _) in a.values.items():
        now = b.values.get(label)
        if now is None:
            if number in numbers:
                if not any(v == number and n in b.values for n, (v, _) in a.values.items() if n != label):
                    out.add("MEDIUM", "enum-value-renamed", f"{name}.{label}", f"Number {number} is now called {numbers[number][0]}. The binary format is the same, but JSON and source code use the name.", numbers[number][1], b.path)
            elif b.is_reserved(number):
                out.add("LOW", "enum-value-removed", f"{name}.{label}", "Removed and reserved, so the number cannot be reused. Code that uses the name stops compiling.", b.line, b.path)
            else:
                out.add("HIGH", "removed-without-reserved", f"{name}.{label}", f"Value {number} was removed and can be reused with another meaning. Add `reserved {number};` and `reserved \"{label}\";`.", b.line, b.path)
        elif now[0] != number:
            out.add("HIGH", "field-renumbered", f"{name}.{label}", f"The number went from {number} to {now[0]}. Old data now means something else.", now[1], b.path)
    out.ok(len([label for label, (number, _) in b.values.items() if label not in a.values and number not in {v for v, _ in a.values.values()}]))
