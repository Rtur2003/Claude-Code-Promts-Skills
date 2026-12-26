"""Compares two GraphQL schemas written in the schema definition language."""

import re

TOKEN = re.compile(r'"""(?:\\"""|(?!""").)*"""|"(?:[^"\\\n]|\\.)*"|#[^\n]*|\.\.\.|[A-Za-z_]\w*|-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|[\s,\ufeff]+|[!$&()\[\]{}:=@|]', re.S)
CLIENT_PLACES = {"QUERY", "MUTATION", "SUBSCRIPTION", "FIELD", "FRAGMENT_DEFINITION", "FRAGMENT_SPREAD", "INLINE_FRAGMENT", "VARIABLE_DEFINITION"}


class GraphqlError(ValueError):
    pass


class Type:
    def __init__(self, kind, line):
        self.kind, self.line = kind, line
        self.fields, self.values, self.members, self.interfaces = {}, {}, set(), set()
        self.one_of = False  # @oneOf: exactly one field of this input


class Field:
    def __init__(self, type_, line, args=None, default=None, deprecated=False):
        self.type, self.line, self.args, self.default, self.deprecated = type_, line, args or {}, default, deprecated


class Schema:
    """Definitions of one or more SDL files; `extend` adds to what is there."""

    def __init__(self):
        self.types, self.directives, self.roots = {}, {}, {"query": "Query", "mutation": "Mutation", "subscription": "Subscription"}

    def read(self, text):
        self.tokens, line, at = [], 1, 0
        while at < len(text):
            match = TOKEN.match(text, at)
            if not match:
                raise GraphqlError(f"line {line}: unexpected character")
            value = match.group()
            if not value[0].isspace() and value[0] not in ",#\ufeff":
                self.tokens.append((value, line))
            line += value.count("\n")
            at = match.end()
        self.at = 0
        while self.at < len(self.tokens):
            self.definition()
        return self

    # ---- parser

    def peek(self, offset=0):
        return self.tokens[self.at + offset][0] if self.at + offset < len(self.tokens) else ""

    def line(self):
        return self.tokens[min(self.at, len(self.tokens) - 1)][1]

    def take(self, expected=None):
        value = self.peek()
        if not value or (expected and value != expected):
            raise GraphqlError(f"line {self.line()}: expected {expected or 'more input'}, found {value or 'the end of the file'}")
        self.at += 1
        return value

    def description(self):
        if self.peek().startswith('"'):
            self.at += 1

    def definition(self):
        self.description()
        line, word = self.line(), self.take()
        if word == "extend":
            word = self.take()
        if word == "schema":
            self.annotations()
            if self.peek() == "{":
                self.take()
                while self.peek() != "}":
                    self.description()
                    operation = self.take()
                    self.take(":")
                    self.roots[operation] = self.take()
                self.take()
            return
        if word == "directive":
            self.take("@")
            name = self.take()
            args = self.arguments()
            if self.peek() == "repeatable":
                self.take()
            self.take("on")
            places = set()
            if self.peek() == "|":
                self.take()
            places.add(self.take())
            while self.peek() == "|":
                self.take()
                places.add(self.take())
            self.directives[name] = (args, places, line)
            return
        if word not in ("type", "interface", "input", "enum", "union", "scalar"):
            raise GraphqlError(f"line {line}: `{word}` is not a schema definition")
        name = self.take()
        item = self.types.setdefault(name, Type(word, line))
        if self.peek() == "implements":
            self.take()
            if self.peek() == "&":
                self.take()
            item.interfaces.add(self.take())
            while self.peek() == "&" or re.match(r"[A-Za-z_]", self.peek()) and self.peek(-1) != "&" and self.peek() not in ("type", "interface", "input", "enum", "union", "scalar", "extend", "directive", "schema"):
                if self.peek() == "&":
                    self.take()
                item.interfaces.add(self.take())
        item.one_of = "oneOf" in self.annotations() or item.one_of
        if word == "union" and self.peek() == "=":
            self.take()
            if self.peek() == "|":
                self.take()
            item.members.add(self.take())
            while self.peek() == "|":
                self.take()
                item.members.add(self.take())
        elif word == "enum" and self.peek() == "{":
            self.take()
            while self.peek() != "}":
                self.description()
                line, value = self.line(), self.take()
                item.values[value] = (line, "deprecated" in self.annotations())
            self.take()
        elif self.peek() == "{":
            self.take()
            while self.peek() != "}":
                self.description()
                line, field = self.line(), self.take()
                args = self.arguments()
                self.take(":")
                kind = self.type_reference()
                default = self.default()
                item.fields[field] = Field(kind, line, args, default, "deprecated" in self.annotations())
            self.take()

    def arguments(self):
        args = {}
        if self.peek() == "(":
            self.take()
            while self.peek() != ")":
                self.description()
                line, name = self.line(), self.take()
                self.take(":")
                kind = self.type_reference()
                default = self.default()
                args[name] = Field(kind, line, None, default, "deprecated" in self.annotations())
            self.take()
        return args

    def type_reference(self):
        """Name, ("list", inner), or ("nonnull", inner)."""
        if self.peek() == "[":
            self.take()
            kind = ("list", self.type_reference())
            self.take("]")
        else:
            kind = self.take()
        if self.peek() == "!":
            self.take()
            kind = ("nonnull", kind)
        return kind

    def default(self):
        if self.peek() != "=":
            return None
        self.take()
        return self.value()

    def value(self):
        start, depth = self.at, 0
        while True:
            token = self.take()
            depth += (token in "[{") - (token in "]}")
            if depth <= 0:
                return " ".join(t for t, _ in self.tokens[start:self.at])

    def annotations(self):
        found = set()
        while self.peek() == "@":
            self.take()
            found.add(self.take())
            if self.peek() == "(":
                depth = 0
                while True:
                    token = self.take()
                    depth += (token == "(") - (token == ")")
                    if not depth:
                        break
        return found


def show(kind):
    return kind if isinstance(kind, str) else f"[{show(kind[1])}]" if kind[0] == "list" else show(kind[1]) + "!"


def output_safe(old, new):
    """Can clients that were written for `old` read `new`?"""
    if isinstance(new, tuple) and new[0] == "nonnull":
        return output_safe(old[1] if isinstance(old, tuple) and old[0] == "nonnull" else old, new[1])
    if isinstance(old, tuple) and old[0] == "nonnull":
        return False
    if isinstance(old, tuple):
        return isinstance(new, tuple) and output_safe(old[1], new[1])
    return old == new


def input_safe(old, new):
    """Does `new` accept everything that `old` accepted?"""
    if isinstance(old, tuple) and old[0] == "nonnull":
        return input_safe(old[1], new[1] if isinstance(new, tuple) and new[0] == "nonnull" else new)
    if isinstance(new, tuple) and new[0] == "nonnull":
        return False
    if isinstance(old, tuple):
        return isinstance(new, tuple) and input_safe(old[1], new[1])
    return old == new


def required(field):
    return isinstance(field.type, tuple) and field.type[0] == "nonnull" and field.default is None


def compare(old, new, out):
    for name, a in old.types.items():
        b = new.types.get(name)
        out.compared += 1
        if b is None:
            out.add("HIGH", "type-removed", name, f"The {a.kind} is gone. Every query that names it fails.")
        elif a.kind != b.kind:
            out.add("HIGH", "type-changed", name, f"It was a {a.kind} and is now a {b.kind}.", b.line)
        else:
            members(name, a, b, out)
            if b.one_of and not a.one_of:
                out.add("HIGH", "input-type-changed", name, "This input is now @oneOf. Requests that set two fields, or none, or one to null, are refused.", b.line)
            (input_fields if a.kind == "input" else output_fields)(name, a, b, out)
    out.ok(len(set(new.types) - set(old.types)))
    for name, (args, places, _) in old.directives.items():
        if name not in new.directives and places & CLIENT_PLACES:
            out.add("HIGH", "directive-removed", "@" + name, "Queries that use this directive fail.")
        elif name in new.directives and places & CLIENT_PLACES:
            arguments("@" + name, args, new.directives[name][0], out)
            if lost := sorted((places - new.directives[name][1]) & CLIENT_PLACES):
                out.add("HIGH", "directive-removed", "@" + name, f"This directive is no longer allowed on {', '.join(lost)}. Queries that use it there fail.", new.directives[name][2])
    for operation, name in old.roots.items():
        if name in old.types and new.roots.get(operation) != name:
            out.add("HIGH", "type-changed", operation, f"The root type for {operation} went from {name} to {new.roots.get(operation)}.")


def members(name, a, b, out):
    for value, (_, deprecated) in a.values.items():
        if value not in b.values:
            out.add("MEDIUM" if deprecated else "HIGH", "enum-value-removed", f"{name}.{value}", "This enum value is gone. Queries and variables that use it fail."
                    + (" It was deprecated: check that nobody sends it any more." if deprecated else ""), b.line)
    for value in b.values:
        if value not in a.values:
            out.add("MEDIUM", "enum-value-added", f"{name}.{value}", "Clients with an exhaustive switch or a generated enum can fail when they receive this new value.", b.values[value][0])
    for member in sorted(a.members - b.members):
        out.add("HIGH", "union-member-removed", f"{name}.{member}", f"{member} is no longer in this union. Fragments on it fail.", b.line)
    for member in sorted(b.members - a.members):
        out.add("MEDIUM", "union-member-added", f"{name}.{member}", "Clients get nothing for this type unless they handle unknown members.", b.line)
    for interface in sorted(a.interfaces - b.interfaces):
        out.add("HIGH", "interface-removed", f"{name} implements {interface}", "Fragments that rely on this interface fail.", b.line)


def output_fields(name, a, b, out):
    for label, field in a.fields.items():
        place, other = f"{name}.{label}", b.fields.get(label)
        out.compared += 1
        if other is None:
            out.add("MEDIUM" if field.deprecated else "HIGH", "field-removed", place, "This field is gone. A query that asks for it fails as a whole, not only for this field."
                    + (" It was deprecated: check that nobody asks for it any more." if field.deprecated else " Mark it @deprecated first."), b.line)
            continue
        if field.type != other.type:
            if output_safe(field.type, other.type):
                out.ok()
            else:
                looser = show(field.type).replace("!", "") == show(other.type).replace("!", "")
                out.add("HIGH", "field-type-changed", place, f"{show(field.type)} became {show(other.type)}. " + ("The value can now be null, and clients that trust the ! fail."
                        if looser else "Clients that parse the old type fail."), other.line)
        arguments(place, field.args, other.args, out)
    out.ok(len(set(b.fields) - set(a.fields)))


def arguments(place, old, new, out):
    for label, a in old.items():
        b = new.get(label)
        if b is None:
            out.add("MEDIUM" if a.deprecated else "HIGH", "argument-removed", f"{place}({label})", "This argument is gone. Queries that pass it fail.")
        elif not input_safe(a.type, b.type) and not (show(a.type) + "!" == show(b.type) and b.default is not None):
            out.add("HIGH", "argument-type-changed", f"{place}({label})", f"{show(a.type)} became {show(b.type)}. " + ("The argument is now required." if show(a.type) + "!" == show(b.type)
                    else "Values that were valid are refused."), b.line)
        elif show(a.type) + "!" == show(b.type):
            out.add("MEDIUM", "argument-type-changed", f"{place}({label})", f"{show(a.type)} became {show(b.type)}. Queries that leave it out get the default {b.default[:40]}, but an explicit null is refused.", b.line)
        elif a.default != b.default and a.default is not None:
            out.add("MEDIUM", "default-changed", f"{place}({label})", f"The default went from {a.default[:40]} to {(b.default or 'none')[:40]}. Queries that omit it behave differently.", b.line)
    for label, b in new.items():
        if label not in old:
            if required(b):
                out.add("HIGH", "new-required-input", f"{place}({label})", "New required argument. Existing queries do not pass it and fail.", b.line)
            else:
                out.ok()


def input_fields(name, a, b, out):
    for label, field in a.fields.items():
        place, other = f"{name}.{label}", b.fields.get(label)
        out.compared += 1
        if other is None:
            out.add("MEDIUM" if field.deprecated else "HIGH", "input-field-removed", place, "This input field is gone. Requests that send it are refused.", b.line)
        elif not input_safe(field.type, other.type) and not (show(field.type) + "!" == show(other.type) and other.default is not None):
            out.add("HIGH", "input-type-changed", place, f"{show(field.type)} became {show(other.type)}. " + ("The field is now required." if show(field.type) + "!" == show(other.type)
                    else "Values that were valid are refused."), other.line)
        elif show(field.type) + "!" == show(other.type):
            out.add("MEDIUM", "input-type-changed", place, f"{show(field.type)} became {show(other.type)}. Requests that leave it out get the default {other.default[:40]}, but an explicit null is refused.", other.line)
        elif field.default != other.default and field.default is not None:
            out.add("MEDIUM", "default-changed", place, f"The default went from {field.default[:40]} to {(other.default or 'none')[:40]}. Requests that omit it behave differently.", other.line)
    for label, other in b.fields.items():
        if label not in a.fields:
            if required(other):
                out.add("HIGH", "new-required-input", f"{name}.{label}", "New required input field. Existing requests do not have it and fail.", other.line)
            else:
                out.ok()
