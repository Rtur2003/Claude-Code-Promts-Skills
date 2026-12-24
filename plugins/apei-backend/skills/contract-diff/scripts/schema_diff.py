"""Compares two OpenAPI 3.x or Swagger 2 documents, or two JSON Schemas.

The direction decides what breaks. "in" is data that clients send: a stricter schema breaks them. "out" is
data that clients receive: a looser schema breaks them. "both" is a schema whose use is not known.
"""

import json
import re
from collections import defaultdict

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace", "query")
UPPER = ("maxLength", "maximum", "exclusiveMaximum", "maxItems", "maxProperties")
LOWER = ("minLength", "minimum", "exclusiveMinimum", "minItems", "minProperties")
MERGED = ("allOf",)
MAX_DEPTH = 60
UNCOMPARED = ("patternProperties", "dependentSchemas", "if", "then", "else", "not", "contains", "propertyNames", "unevaluatedItems")
NOT_COMPARED = "not compared: "


class Doc:
    """A parsed document that resolves local references."""

    def __init__(self, data, name, collect):
        self.data, self.name, self.collect = data, name, collect

    def resolve(self, node):
        """(node without $ref, name of the last reference or an empty string)."""
        name, hops = "", 0
        if isinstance(node, dict) and "$ref" not in node and isinstance(node.get("$dynamicRef"), str):
            node = {"$ref" if k == "$dynamicRef" else k: v for k, v in node.items()}
        if isinstance(node, dict) and "$recursiveRef" in node:  # draft 2019-09; what it points to depends on who asks
            self.collect.unresolved("$recursiveRef", self.name)
            return {"x-unresolved": "$recursiveRef"}, ""
        while isinstance(node, dict) and isinstance(node.get("$ref"), str):
            target, extra = node["$ref"], {k: v for k, v in node.items() if k != "$ref"}
            found = self.at(target)
            if found is None or hops > 40:
                self.collect.unresolved(target, self.name)
                return {"x-unresolved": target}, target
            name, hops = target, hops + 1
            node = {**found, **extra} if extra and isinstance(found, dict) and "$ref" not in found and set(extra) - {"description", "summary"} else found
        return (node if isinstance(node, (dict, bool)) else {}), name

    def at(self, target):
        own = self.data.get("$self") or self.data.get("$id")  # a document may name itself with its full address
        if isinstance(own, str) and target.split("#")[0] == own.split("#")[0] and own:
            target = "#" + target.partition("#")[2]
        if not target.startswith("#"):
            return None
        node = self.data
        for part in target[1:].strip("/").split("/") if target not in ("#", "#/") else []:
            part = re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), part).replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and part in node:
                node = node[part]
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
            else:
                return self.anchor(target[1:])
        return node

    def anchor(self, name):
        if "/" in name:
            return None
        components = self.data.get("components")
        for group in (self.data.get("$defs"), self.data.get("definitions"), components.get("schemas") if isinstance(components, dict) else None):
            for value in group.values() if isinstance(group, dict) else []:
                if isinstance(value, dict) and name in (value.get("$anchor"), value.get("$dynamicAnchor")):
                    return value
        return None


class Collector:
    """Deduplicates findings: one schema can be used by hundreds of operations."""

    def __init__(self):
        self.found, self.safe, self.missing = {}, 0, defaultdict(set)
        self.compared = 0
        self.operation = ""

    def add(self, severity, rule, where, message, line=0):
        key = (rule, where, message)
        if key not in self.found:
            self.found[key] = [severity, line, []]
        if self.operation and self.operation not in self.found[key][2]:
            self.found[key][2].append(self.operation)

    def ok(self, count=1):
        self.safe += count

    def unresolved(self, target, name):
        self.missing[target].add(name)


class SchemaDiff:
    def __init__(self, old, new, out):
        self.old, self.new, self.out = old, new, out
        self.seen, self.in_url = {}, False  # a null has no spelling in a URL or header

    # ---- normal form

    def flat(self, doc, node, depth=0):
        """A schema with references and allOf merged, null moved out of the type, and types as a set."""
        node, name = doc.resolve(node)
        if node is True or node == {}:
            return {"types": None, "nullable": True, "properties": {}, "required": set()}, name
        if node is False:
            return {"types": set(), "nullable": False, "properties": {}, "required": set()}, name
        result = {k: v for k, v in node.items() if k not in MERGED}
        if node.get("unevaluatedProperties") is False:  # closed, whatever allOf adds
            result["additionalProperties"] = False
        types = node.get("type")
        types = set(types) if isinstance(types, list) else {types} if isinstance(types, str) else None
        nullable = node.get("nullable") is True or node.get("x-nullable") is True
        if types and "null" in types:
            types, nullable = types - {"null"}, True
        if types is None and isinstance(node.get("properties"), dict):
            types = {"object"}
        if "const" in node and "enum" not in node:
            result["enum"] = [node["const"]]
        if isinstance(node.get("enum"), list) and None in node["enum"]:
            nullable = True
            result["enum"] = [v for v in node["enum"] if v is not None]
        result["properties"] = dict(node["properties"]) if isinstance(node.get("properties"), dict) else {}
        result["line"], result["lines"] = getattr(node, "line", 0), dict(getattr(node.get("properties"), "lines", {}))
        result["required"] = {r for r in node["required"] if isinstance(r, str)} if isinstance(node.get("required"), list) else set()
        if isinstance(node.get("exclusiveMinimum"), bool) or isinstance(node.get("exclusiveMaximum"), bool):  # OpenAPI 3.0 style
            for flag, limit in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):
                if result.pop(flag, None) is True and limit in result:
                    result[flag] = result.pop(limit)
        for key in ("oneOf", "anyOf"):
            options = node.get(key)
            if isinstance(options, list):
                rest = [o for o in options if not (isinstance(o, dict) and (o.get("type") == "null" or o.get("enum") == [None]))]
                if len(rest) != len(options):
                    nullable = True
                result[key] = rest
                if len(rest) == 1 and depth < 20:
                    inner, inner_name = self.flat(doc, rest[0], depth + 1)
                    result.pop(key)
                    result = self.merge(result, inner)
                    types = types or inner["types"]
                    name = name or inner_name
        if isinstance(node.get("allOf"), list) and depth < 20:
            nulls = []
            for part in node["allOf"]:
                inner, inner_name = self.flat(doc, part, depth + 1)
                nulls.append(inner["nullable"] or inner["types"] is None)
                types = inner["types"] if types is None else types
                result = self.merge(result, inner)
                if len(node["allOf"]) == 1:
                    name = name or inner_name
            nullable = nullable or (bool(nulls) and all(nulls) and types is not None)
        result["types"], result["nullable"] = types, nullable
        return result, name

    @staticmethod
    def merge(a, b):
        result = {**{k: v for k, v in b.items() if k not in ("types", "nullable")}, **{k: v for k, v in a.items() if k not in ("properties", "required")}}
        result["properties"] = {**b.get("properties", {}), **a.get("properties", {})}
        result["required"] = set(a.get("required", set())) | set(b.get("required", set()))
        result["lines"] = {**b.get("lines", {}), **a.get("lines", {})}
        return result

    # ---- comparison

    def compare(self, old, new, way, where, line=0, depth=0):
        if depth > MAX_DEPTH:
            return
        a, a_name = self.flat(self.old, old)
        b, b_name = self.flat(self.new, new)
        if a_name and b_name:
            key = (a_name, b_name, way)
            if key in self.seen:
                # A schema that many operations share is compared once; its findings name every operation.
                for found in self.seen[key]:
                    if self.out.operation and self.out.operation not in self.out.found[found][2]:
                        self.out.found[found][2].append(self.out.operation)
                return
            self.seen[key] = []
            before = set(self.out.found)
            if a_name == b_name:
                where = b_name.rsplit("/", 1)[-1]
            self.differences(a, b, way, where, line, depth)
            self.seen[key] = [k for k in self.out.found if k not in before]
        else:
            self.differences(a, b, way, where, line, depth)

    def differences(self, a, b, way, where, line, depth):
        self.out.compared += 1
        if "x-unresolved" in a or "x-unresolved" in b:
            return
        line = b.get("line") or line
        if self.widened(a, b, way, where, line, depth):
            return
        self.types(a, b, way, where, line)
        self.enums(a, b, way, where, line)
        self.limits(a, b, way, where, line)
        self.properties(a, b, way, where, line, depth)
        self.options(a, b, way, where, line, depth)
        if isinstance(a.get("items"), (dict, bool)) and isinstance(b.get("items"), (dict, bool)):
            self.compare(a["items"], b["items"], way, where + "[]", line, depth + 1)
        for key, mark in (("additionalProperties", ".*"), ("contentSchema", " content")):
            if isinstance(a.get(key), dict) and isinstance(b.get(key), dict):
                self.compare(a[key], b[key], way, where + mark, line, depth + 1)
        if isinstance(a.get("prefixItems"), list) and isinstance(b.get("prefixItems"), list):
            for index, (one, two) in enumerate(zip(a["prefixItems"], b["prefixItems"])):
                self.compare(one, two, way, f"{where}[{index}]", line, depth + 1)
        self.conditions(a, b, way, where, line)
        self.discriminator(a, b, where, line)

    def conditions(self, a, b, way, where, line):
        """Rules between fields. What this script does not understand is listed as not compared when it changed."""
        old, new = (s.get("dependentRequired") if isinstance(s.get("dependentRequired"), dict) else {} for s in (a, b))
        for name, needed in new.items() if way != "out" else ():
            extra = [n for n in needed if n not in (old.get(name) or [])] if isinstance(needed, list) else []
            if extra:
                self.out.add("MEDIUM", "limit-tightened", where, f"A request that has {name} must now also have {', '.join(map(str, extra[:4]))}.", line)
        changed = [k for k in UNCOMPARED if bare(a.get(k)) != bare(b.get(k))]
        for key in ("prefixItems", "contentSchema"):  # compared above when both sides have it
            changed += [key] if (key in a) != (key in b) or key == "prefixItems" and len(a.get(key) or []) != len(b.get(key) or []) else []
        if changed:
            self.out.unresolved(f"{NOT_COMPARED}{', '.join(changed)} of {where}", "both versions")

    def discriminator(self, a, b, where, line):
        old, new = a.get("discriminator"), b.get("discriminator")
        if not isinstance(old, dict) or not isinstance(new, dict):
            return
        if old.get("propertyName") != new.get("propertyName"):
            self.out.add("HIGH", "discriminator-changed", where, f"The field that names the type went from {old.get('propertyName')} to {new.get('propertyName')}. Generated clients can no longer tell the types apart.", line)
        before, after = (d.get("mapping") if isinstance(d.get("mapping"), dict) else {} for d in (old, new))
        other = [k for k, v in before.items() if k not in after or str(after[k]).rsplit("/", 1)[-1] != str(v).rsplit("/", 1)[-1]]
        if other and after:
            self.out.add("MEDIUM", "discriminator-changed", where, f"The value(s) {listed(other)} no longer name the same type. Clients read such data as another type, or not at all.", line)

    def widened(self, a, b, way, where, line, depth):
        """One plain schema became a choice that still contains it, such as X to anyOf [X, ""]."""
        before = a.get("oneOf") or a.get("anyOf")
        if isinstance(before, list) and not (b.get("oneOf") or b.get("anyOf")) and b["types"] is not None and a["types"] is None:
            for option in before:  # the other way round: one of the old choices is all that is left
                flat, _ = self.flat(self.old, option)
                if flat["types"] == b["types"] and (flat["properties"].keys() & b["properties"].keys() or "object" not in b["types"]):
                    if way == "out":
                        self.out.ok()
                    else:
                        self.out.add("HIGH", "alternative-removed", where, f"No longer accepted here: {', '.join(option_name(o) for o in before if o is not option)}.", line)
                    self.differences(flat, b, way, where, line, depth + 1)
                    return True
        choices = b.get("oneOf") or b.get("anyOf")
        if not isinstance(choices, list) or a.get("oneOf") or a.get("anyOf") or a["types"] is None or b["types"] is not None:
            return False
        for option in choices:
            flat, _ = self.flat(self.new, option)
            if flat["types"] == a["types"] and (flat["properties"].keys() >= a["properties"].keys() or "object" not in a["types"]):
                if way == "in":
                    self.out.ok()
                else:
                    self.out.add("MEDIUM", "alternative-added", where, "This can now have other shapes than before. Clients that know only the old one can fail.", line)
                self.differences(a, flat, way, where, line, depth + 1)
                return True
        return False

    def types(self, a, b, way, where, line):
        old, new = a["types"], b["types"]
        shown = f"from {spell(old)} to {spell(new)}"
        if old != new:
            wider = old is not None and (new is None or all(t in new or (t == "integer" and "number" in new) for t in old))
            tighter = new is not None and (old is None or all(t in old or (t == "integer" and "number" in old) for t in new))
            if new is None or old is None:
                harmful = (tighter and way != "out") or (wider and way != "in")
                if harmful:
                    self.out.add("MEDIUM", "type-changed", where, f"The declared type went {shown}. Check what is really sent.", line)
            elif wider and way == "in" or tighter and way == "out":
                self.out.ok()
            elif wider and way == "out":
                self.out.add("MEDIUM", "type-changed", where, f"The type in responses went {shown}. Clients that expect only the old type can fail.", line)
            else:
                self.out.add("HIGH", "type-changed", where, f"The type went {shown}. " + ("Requests that were valid are now refused." if way == "in" else
                             "Clients that parse the old type fail." if way == "out" else "Data of the old type is no longer valid."), line)
        elif a.get("format") != b.get("format") and (a.get("format") or b.get("format")) and new and new & {"string", "integer", "number"}:
            before, after = a.get("format") or "none", b.get("format") or "none"
            if {before, after} == {"int32", "int64"}:
                if (after == "int64") == (way == "in"):
                    self.out.ok()
                else:
                    self.out.add("MEDIUM", "format-changed", where, f"The format went from {before} to {after}. " + ("Clients with a 32-bit integer overflow on large values." if after == "int64"
                                 else "Large values are now refused."), line)
            elif "none" in (before, after) or {before, after} <= {"uri", "url", "uri-reference"}:
                self.out.ok()
            else:
                self.out.add("MEDIUM", "format-changed", where, f"The format went from {before} to {after}, so the text looks different on the wire.", line)
        if a["nullable"] != b["nullable"] and not self.in_url and old is not None and new is not None:
            if b["nullable"] and way == "out":
                self.out.add("HIGH", "became-nullable", where, "This value can now be null in responses. Clients that read it without a check fail.", line)
            elif a["nullable"] and way != "out":
                self.out.add("HIGH", "null-refused", where, "null was accepted here and no longer is.", line)
            else:
                self.out.ok()

    def enums(self, a, b, way, where, line):
        old, new = a.get("enum"), b.get("enum")
        if not isinstance(old, list) and not isinstance(new, list):
            return
        if isinstance(old, list) and isinstance(new, list):
            gone, extra = [v for v in old if v not in new], [v for v in new if v not in old]
            if gone and way != "out":
                self.out.add("HIGH", "enum-value-removed", where, f"No longer accepted: {listed(gone)}. Clients that send it get an error.", line)
            elif gone:
                self.out.ok(len(gone))
            if extra and way != "in":
                self.out.add("MEDIUM", "enum-value-added", where, f"New value(s) in responses: {listed(extra)}. Clients with an exhaustive switch or a generated enum can fail.", line)
            elif extra:
                self.out.ok(len(extra))
        elif isinstance(new, list) and way != "out":
            self.out.add("MEDIUM" if a["types"] is None else "HIGH", "enum-value-removed", where, f"Any value was accepted, and now only {listed(new)}.", line)
        elif isinstance(old, list) and way == "out":
            self.out.add("MEDIUM", "enum-value-added", where, "The list of possible values was removed, so clients can receive values they do not know.", line)

    def limits(self, a, b, way, where, line):
        if way == "out":
            return
        for key in UPPER + LOWER:
            old, new = a.get(key), b.get(key)
            if not isinstance(new, (int, float)) or isinstance(new, bool) or isinstance(old, bool):
                continue
            if isinstance(old, (int, float)):
                if abs(new) > 2 ** 53 and same_float(old, new):  # 9223372036854775807, written by a tool that rounds
                    continue
                tighter = new < old if key in UPPER else new > old
            else:
                tighter = not (key in ("minLength", "minItems", "minProperties") and new == 0)
            if tighter:
                known = isinstance(old, (int, float))
                self.out.add("HIGH" if known else "MEDIUM", "limit-tightened", where, f"{key} went from {old if known else 'no limit'} to {new}. Requests that were valid are now refused."
                             + ("" if known else " If the server already enforced this, only the document changed."), line)
        if isinstance(b.get("pattern"), str) and a.get("pattern") != b["pattern"]:
            self.out.add("MEDIUM", "limit-tightened", where, "The pattern was " + ("changed" if a.get("pattern") else "added") + ". Check that every value clients send today still matches.", line)
        if b.get("uniqueItems") is True and a.get("uniqueItems") is not True:
            self.out.add("MEDIUM", "limit-tightened", where, "Duplicate items are now refused.", line)

    def properties(self, a, b, way, where, line, depth):
        old, new = a["properties"], b["properties"]
        lines = b.get("lines", {})
        hidden = "writeOnly" if way == "out" else "readOnly"
        for name in old:
            place = f"{where}.{name}"
            before, _ = self.old.resolve(old[name])
            if isinstance(before, dict) and before.get(hidden) is True and way != "both":
                continue
            if name not in new:
                was_required = name in a["required"]
                closed = b.get("additionalProperties") is False
                if way == "out":
                    self.out.add("HIGH" if was_required else "MEDIUM", "response-field-removed", place, "This field is gone from responses. Clients that read it get nothing."
                                 + ("" if was_required else " It was optional, so careful clients already handle that."), line)
                elif closed:
                    self.out.add("HIGH", "request-field-removed", place, "This field is no longer accepted, and unknown fields are refused, so requests that send it fail.", line)
                else:
                    self.out.add("MEDIUM", "request-field-removed" if way == "in" else "field-removed", place, "This field is gone. What clients send in it is silently ignored or refused."
                                 if way == "in" else "This field is gone. Readers that need it fail, writers that send it are ignored or refused.", line)
                continue
            after, _ = self.new.resolve(new[name])
            if isinstance(after, dict) and after.get(hidden) is True and way != "both":
                self.out.add("MEDIUM", "field-hidden", place, f"This field is now {hidden}, so clients " + ("no longer receive it." if way == "out" else "can no longer set it."), line)
                continue
            if name in a["required"] and name not in b["required"] and way == "out":
                self.out.add("HIGH", "became-optional", place, "Responses always had this field, and now it can be missing.", lines.get(name, line))
            elif name not in a["required"] and name in b["required"] and way != "out":
                self.required_input(place, after, lines.get(name, line), "This optional field is now required.")
            self.compare(old[name], new[name], way, place, lines.get(name, line), depth + 1)
        for name in new:
            if name in old:
                continue
            after, _ = self.new.resolve(new[name])
            if name in b["required"] and way != "out" and not (isinstance(after, dict) and after.get("readOnly") is True and way == "in"):
                if way == "both" and a.get("additionalProperties") is None and not old:
                    continue
                self.required_input(f"{where}.{name}", after, lines.get(name, line), "New required field.")
            else:
                self.out.ok()
        for name in sorted(b["required"] - a["required"] - set(old) - set(new)):
            if way != "out":
                self.out.add("HIGH", "new-required-input", f"{where}.{name}", "New required field. Requests without it are refused.", line)
        if way != "out" and b.get("additionalProperties") is False and a.get("additionalProperties") is not False and a["types"] and "object" in a["types"]:
            self.out.add("MEDIUM", "unknown-fields-refused", where, "Unknown fields were ignored and are now refused (additionalProperties: false). Clients that send extra fields fail.", line)

    def required_input(self, place, schema, line, start):
        if isinstance(schema, dict) and "default" in schema:
            self.out.add("MEDIUM", "new-required-input", place, start + " It has a default, so check that the server really applies it when the field is missing.", line)
        else:
            self.out.add("HIGH", "new-required-input", place, start + " Existing requests that leave it out are refused.", line)

    @staticmethod
    def spread(doc, options, depth=0):
        """The options, with the inner ones of an option that is nothing but a choice itself."""
        found = []
        for option in options:
            node = doc.resolve(option)[0]
            inner = node.get("anyOf") or node.get("oneOf") if isinstance(node, dict) and not node.get("properties") and not node.get("allOf") else None
            found += SchemaDiff.spread(doc, inner, depth + 1) if isinstance(inner, list) and depth < 5 else [option]
        return found

    def options(self, a, b, way, where, line, depth):
        """oneOf and anyOf: options are paired by reference name, then by equality, then one to one."""
        old = a.get("oneOf") if isinstance(a.get("oneOf"), list) else a.get("anyOf") if isinstance(a.get("anyOf"), list) else []
        new = b.get("oneOf") if isinstance(b.get("oneOf"), list) else b.get("anyOf") if isinstance(b.get("anyOf"), list) else []
        if not old and not new:
            return
        if not old or not new:
            plain = [a, b][bool(old)]
            if plain["types"] is None and not plain["properties"] and "enum" not in plain:
                return
            self.out.add("MEDIUM", "alternatives-changed", where, "A single schema became a choice of schemas, or the other way round. Compare the two by hand.", line)
            return
        old, new = self.spread(self.old, old), self.spread(self.new, new)
        left_old, left_new, pairs = list(old), list(new), []
        looks = {id(o): self.flat(doc, o)[0] for doc, options in ((self.old, old), (self.new, new)) for o in options}  # a renamed schema can still be the same option
        plain = lambda o: looks[id(o)]["types"] if "object" not in (looks[id(o)]["types"] or ()) else None
        for same in (lambda x, y: isinstance(x, dict) and isinstance(y, dict) and x.get("$ref") and x.get("$ref") == y.get("$ref"),
                     lambda x, y: x == y, lambda x, y: isinstance(x, dict) and isinstance(y, dict) and x.get("title") and x.get("title") == y.get("title"),
                     lambda x, y: plain(x) and plain(x) == plain(y), lambda x, y: tags(looks[id(x)]) and tags(looks[id(x)]) == tags(looks[id(y)]),
                     lambda x, y: field_names(looks[id(x)]) and field_names(looks[id(x)]) == field_names(looks[id(y)])):
            for x in list(left_old):
                match = next((y for y in left_new if same(x, y)), None)
                if match is not None:
                    pairs.append((x, match))
                    left_old.remove(x)
                    left_new.remove(match)
        if len(left_old) == len(left_new) == 1:
            pairs.append((left_old.pop(), left_new.pop()))
        for x, y in pairs:
            self.compare(x, y, way, where + "(" + option_name(y) + ")", line, depth + 1)
        if left_old and way != "out":
            self.out.add("HIGH", "alternative-removed", where, f"No longer accepted here: {', '.join(option_name(o) for o in left_old[:4])}.", line)
        if left_new and way != "in":
            self.out.add("MEDIUM", "alternative-added", where, f"Responses can now also be: {', '.join(option_name(o) for o in left_new[:4])}. Clients that know only the old shapes can fail.", line)


def same_float(a, b):
    try:
        return float(a) == float(b)
    except OverflowError:
        return False


def field_names(option):
    return set(option["properties"]) if isinstance(option, dict) and isinstance(option.get("properties"), dict) else set()


def tags(option):
    """The fields of an inline object that hold one fixed value, such as type: image_url. They name the option."""
    found = {}
    for name in field_names(option):
        field = option["properties"][name]
        if isinstance(field, dict) and ("const" in field or isinstance(field.get("enum"), list) and len(field["enum"]) == 1):
            found[name] = json.dumps(field["const"] if "const" in field else field["enum"][0], default=str)
    return found


def bare(value):
    """A schema without its texts, so that a new description is no change."""
    if isinstance(value, dict):
        return {k: bare(v) for k, v in value.items() if k not in ("description", "title", "examples", "example", "$comment")}
    return [bare(v) for v in value] if isinstance(value, list) else value


def option_name(option):
    if isinstance(option, dict):
        return str(option.get("$ref", "")).rsplit("/", 1)[-1] or str(option.get("title") or option.get("type") or "inline schema")
    return "inline schema"


def spell(types):
    return "any" if types is None else " or ".join(sorted(map(str, types))) or "nothing"


def listed(values):
    text = ", ".join(json.dumps(v, ensure_ascii=False, default=str) for v in values[:5])
    return text + (f" and {len(values) - 5} more" if len(values) > 5 else "")


# ---------------------------------------------------------------- OpenAPI

def to_v3(data):
    """Swagger 2 in the shape of OpenAPI 3, as far as the comparison needs it."""
    if not str(data.get("swagger", "")).startswith("2"):
        return data
    result = dict(data)
    base = data.get("basePath") or "/"
    result["servers"] = [{"url": f"{s}://{data['host']}{base}" if data.get("host") else base} for s in (data.get("schemes") or ["https"])]
    result["components"] = {"securitySchemes": data.get("securityDefinitions") or {}}
    paths = {}
    for path, item in (data.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        copy = {"$ref": item["$ref"]} if "$ref" in item else {}
        copy["parameters"] = item.get("parameters") or []
        for method in METHODS:
            if isinstance(item.get(method), dict):
                copy[method] = operation_v3(item[method], data, copy["parameters"])
        copy["parameters"] = [p for p in copy["parameters"] if resolved(p, data).get("in") not in ("body", "formData")]
        paths[path] = copy
    result["paths"] = paths
    return result


def resolved(node, data):
    if isinstance(node, dict) and str(node.get("$ref", "")).startswith("#/parameters/"):
        node = (data.get("parameters") or {}).get(node["$ref"].rsplit("/", 1)[-1])
    return node if isinstance(node, dict) else {}


SCHEMA_KEYS = ("type", "format", "enum", "items", "default", "pattern", "maxLength", "minLength", "maximum", "minimum", "maxItems", "minItems", "exclusiveMaximum", "exclusiveMinimum", "uniqueItems", "multipleOf")


def operation_v3(operation, data, shared):
    result = {k: v for k, v in operation.items() if k not in ("parameters", "responses")}
    parameters, form, body = [], {}, None
    for raw in [*shared, *(operation.get("parameters") or [])]:
        item = resolved(raw, data)
        if item.get("in") == "body":
            body = {"required": item.get("required") is True, "content": {m: {"schema": item.get("schema") or {}} for m in operation.get("consumes") or data.get("consumes") or ["application/json"]}}
        elif item.get("in") == "formData":
            form[item.get("name")] = item
        elif item:
            parameters.append({**item, "schema": {k: item[k] for k in SCHEMA_KEYS if k in item}})
    if form:
        schema = {"type": "object", "properties": {n: {k: i[k] for k in SCHEMA_KEYS if k in i} for n, i in form.items()}, "required": [n for n, i in form.items() if i.get("required") is True]}
        body = {"required": bool(schema["required"]), "content": {m: {"schema": schema} for m in operation.get("consumes") or data.get("consumes") or ["application/x-www-form-urlencoded"]}}
    result["parameters"] = parameters
    if body:
        result["requestBody"] = body
    responses = {}
    for status, response in (operation.get("responses") or {}).items():
        if isinstance(response, dict) and str(response.get("$ref", "")).startswith("#/responses/"):
            response = (data.get("responses") or {}).get(response["$ref"].rsplit("/", 1)[-1])
        response = response if isinstance(response, dict) else {}
        copy = {k: v for k, v in response.items() if k != "schema"}
        if "schema" in response:
            copy["content"] = {m: {"schema": response["schema"]} for m in operation.get("produces") or data.get("produces") or ["application/json"]}
        responses[status] = copy
    result["responses"] = responses
    return result


class OpenApiDiff:
    def __init__(self, old, new, out):
        self.out = out
        self.a, self.b = Doc(to_v3(old), "the old version", out), Doc(to_v3(new), "the new version", out)
        self.schemas = SchemaDiff(self.a, self.b, out)
        self.operations = 0

    def run(self):
        old, new = self.a.data, self.b.data
        self.servers(old, new)
        self.group(old.get("paths"), new.get("paths"), False)
        self.group(old.get("webhooks") or old.get("x-webhooks"), new.get("webhooks") or new.get("x-webhooks"), True)
        return self.operations

    def servers(self, old, new):
        before = [s.get("url") for s in old.get("servers") or [] if isinstance(s, dict)]
        after = [s.get("url") for s in new.get("servers") or [] if isinstance(s, dict)]
        gone = [u for u in before if u and u not in after]
        if gone and after and not set(before) & set(after):
            self.out.add("MEDIUM", "server-changed", "servers", f"No base URL is the same any more ({listed(gone[:2])} became {listed(after[:2])}). Clients call the old one until they are updated.")

    def group(self, old, new, webhook):
        old, new = old if isinstance(old, dict) else {}, new if isinstance(new, dict) else {}
        by_shape = {shape(p): p for p in new}
        lines = getattr(new, "lines", {})
        for path, item in old.items():
            if str(path).startswith("x-"):
                continue
            item, _ = self.a.resolve(item)
            target = path if path in new else by_shape.get(shape(path))
            other = self.b.resolve(new[target])[0] if target is not None else {}
            here, there = methods(item), methods(other)
            if not any(m in there for m in here) and len(here) > 1:
                self.operations += len(here)
                self.removed(f"{', '.join(here)} {path}", all(o.get("deprecated") is True for o in here.values()), "These operations are")
                continue
            for method, before in here.items():
                self.operations += 1
                self.out.operation = name = f"{method} {path}"
                after = there.get(method)
                if not isinstance(after, dict):
                    self.removed(name, before.get("deprecated") is True, "This webhook is" if webhook else "This operation is")
                    continue
                self.operation(name, item, other, before, after, webhook, getattr(after, "line", 0) or lines.get(target, 0))
        self.out.operation = ""
        for path, item in new.items():
            if path not in old and shape(path) not in {shape(p) for p in old} and isinstance(item, dict):
                self.out.ok(len(methods(item)))

    def removed(self, name, deprecated, subject):
        self.out.operation = ""
        self.out.add("MEDIUM" if deprecated else "HIGH", "operation-removed", name, subject + " gone. "
                     + ("The old version marked it deprecated: check that the announced end date has passed and that traffic is at zero." if deprecated else
                        "Clients that still call " + ("them" if "These" in subject else "it") + " fail. Mark operations deprecated first, name an end date, and remove them when traffic is at zero."))

    def operation(self, name, a_item, b_item, a, b, webhook, line):
        send, receive = ("out", "in") if webhook else ("in", "out")
        if a.get("operationId") and b.get("operationId") and a["operationId"] != b["operationId"]:
            self.out.add("MEDIUM", "operation-id-changed", name, f"operationId went from {a['operationId']} to {b['operationId']}. Generated SDKs rename the method.", line)
        self.parameters(name, a_item, b_item, a, b, send, line)
        self.body(name, a, b, send, line)
        self.responses(name, a, b, receive, line)
        if not webhook:
            self.security(name, a, b, line)
        if a.get("callbacks") and b.get("callbacks") and a["callbacks"] != b["callbacks"]:
            self.out.unresolved(f"{NOT_COMPARED}callbacks of {name}", "both versions")

    def parameters(self, name, a_item, b_item, a, b, way, line):
        def collect(doc, item, operation):
            found = {}
            for raw in [*(item.get("parameters") or []), *(operation.get("parameters") or [])]:
                parameter, _ = doc.resolve(raw)
                if isinstance(parameter, dict) and parameter.get("name"):
                    label = str(parameter["name"])
                    found[(parameter.get("in"), label.lower() if parameter.get("in") == "header" else label)] = parameter
            return found
        old, new = collect(self.a, a_item, a), collect(self.b, b_item, b)
        for key, before in old.items():
            kind, label = key
            place = f"{name} {kind} parameter {label}"
            after = new.get(key)
            if after is None:
                if kind != "path":
                    self.out.add("MEDIUM", "parameter-removed", place, "This parameter is gone. The server ignores or refuses it, so a filter or option stops working without an error.", line)
                continue
            if after.get("required") is True and before.get("required") is not True and kind != "path":
                self.required(place, after, line, "This optional parameter is now required.")
            a_schema, b_schema = parameter_schema(before), parameter_schema(after)
            self.schemas.in_url = True
            self.schemas.compare(a_schema, b_schema, way, place, getattr(after, "line", 0) or line)
            self.schemas.in_url = False
            if "schema" in before and "schema" in after and array(self.a, a_schema) and array(self.b, b_schema):
                style = lambda p: (p.get("style") or ("form" if kind in ("query", "cookie") else "simple"), p.get("explode", (p.get("style") or "form") == "form" and kind in ("query", "cookie")))
                if style(before) != style(after):
                    self.out.add("HIGH", "parameter-encoding-changed", place, "style or explode changed, so lists are written differently in the URL and old requests are read wrongly.", line)
        for key, after in new.items():
            if key not in old and key[0] != "path":
                if after.get("required") is True:
                    self.required(f"{name} {key[0]} parameter {key[1]}", after, line, "New required parameter.")
                else:
                    self.out.ok()

    def required(self, place, parameter, line, start):
        schema, _ = self.b.resolve(parameter_schema(parameter))
        self.schemas.required_input(place, schema, line, start)

    def body(self, name, a, b, way, line):
        old, new = self.a.resolve(a.get("requestBody") or {})[0], self.b.resolve(b.get("requestBody") or {})[0]
        if not old and new:
            if new.get("required") is True:
                self.out.add("HIGH" if way == "in" else "MEDIUM", "new-required-input", f"{name} body", "A request body is now required.", line)
            return
        if old and not new:
            self.out.add("MEDIUM", "request-field-removed", f"{name} body", "The request body is gone. What clients send in it is ignored.", line)
            return
        if new.get("required") is True and old.get("required") is not True and way == "in":
            self.out.add("HIGH", "new-required-input", f"{name} body", "The optional request body is now required.", line)
        self.content(name + " body", old, new, way, line)

    def responses(self, name, a, b, way, line):
        old, new = a.get("responses") or {}, b.get("responses") or {}
        old, new = {str(k).upper(): v for k, v in old.items()}, {str(k).upper(): v for k, v in new.items()}
        good = lambda responses: [s for s in responses if s[:1] == "2"]
        for status, before in old.items():
            before, _ = self.a.resolve(before)
            if status not in new:
                if status[:1] == "2":
                    others = [s for s in good(new) if s not in old]
                    self.out.add("HIGH", "success-status-removed", f"{name} {status}", f"The {status} response is gone" + (f", replaced by {', '.join(others)}. Clients that compare the status code fail."
                                 if others else ". Clients that wait for it fail."), line)
                else:
                    self.out.ok()
                continue
            after, _ = self.b.resolve(new[status])
            self.content(f"{name} {status}", before, after, way, line)
            self.headers(f"{name} {status}", before, after, line)
        self.out.ok(len([s for s in new if s not in old]))

    def headers(self, place, old, new, line):
        before = {str(k).lower(): k for k in old.get("headers") or {}} if isinstance(old.get("headers"), dict) else {}
        after = {str(k).lower() for k in new.get("headers") or {}} if isinstance(new.get("headers"), dict) else set()
        for key, label in before.items():
            if key not in after:
                self.out.add("MEDIUM", "response-header-removed", f"{place} header {label}", "This response header is gone. Clients that read it, for paging or rate limits, get nothing.", line)

    def content(self, place, old, new, way, line):
        before, after = old.get("content") or {}, new.get("content") or {}
        before = {media(k): v for k, v in before.items()} if isinstance(before, dict) else {}
        after = {media(k): v for k, v in after.items()} if isinstance(after, dict) else {}
        for kind, value in before.items():
            if kind not in after:
                if after or way == "out":
                    self.out.add("HIGH", "media-type-removed", place, f"{kind} is no longer " + ("accepted." if way == "in" else "returned.") + (f" Now: {', '.join(list(after)[:3])}." if after else " The body is empty now."), line)
                continue
            value, other = self.a.resolve(value)[0], self.b.resolve(after[kind])[0]  # 3.2 allows a reference here
            for key, mark in (("schema", ""), ("itemSchema", " item")):  # itemSchema: one event of a stream (3.2)
                if isinstance(value, dict) and isinstance(other, dict) and key in value and key in other:
                    self.schemas.compare(value[key], other[key], way, place + mark, getattr(other, "line", 0) or line)
        self.out.ok(len([k for k in after if k not in before]))

    def security(self, name, a, b, line):
        def needs(doc, operation):
            value = operation.get("security", doc.data.get("security"))
            return [{k: set(v or []) for k, v in item.items()} for item in value if isinstance(item, dict)] if isinstance(value, list) else []
        old, new = needs(self.a, a), needs(self.b, b)
        open_before, open_after = not old or {} in old, not new or {} in new
        if open_after:
            if not open_before:
                self.out.add("MEDIUM", "auth-removed", name, "This operation needed credentials and no longer does. That breaks nobody, but check that it is meant.", line)
            return
        if open_before:
            self.out.add("HIGH", "auth-added", name, "This operation was open and now needs credentials. Clients without them get 401.", line)
            return
        for option in old:
            if not any(set(other) <= set(option) and all(other[k] <= option[k] for k in other) for other in new):
                same = [other for other in new if set(other) <= set(option)]
                if same:
                    extra = sorted(set().union(*(other[k] - option[k] for other in same for k in other)))
                    self.out.add("HIGH", "auth-added", name, f"New scope(s) are needed: {', '.join(extra[:5])}. Tokens issued before do not have them.", line)
                else:
                    self.out.add("HIGH", "auth-added", name, f"Credentials of type {' + '.join(option)} are no longer enough.", line)
                return


def methods(item):
    """{METHOD: operation} of a path, with the methods that OpenAPI 3.2 lists under additionalOperations."""
    if not isinstance(item, dict):
        return {}
    extra = item.get("additionalOperations")
    found = {m.upper(): item[m] for m in METHODS if isinstance(item.get(m), dict)}
    return {**{str(m): o for m, o in extra.items() if isinstance(o, dict)}, **found} if isinstance(extra, dict) else found


def array(doc, schema):
    return doc.resolve(schema)[0].get("type") == "array" if isinstance(schema, dict) else False


def parameter_schema(parameter):
    if "schema" in parameter:
        return parameter["schema"]
    content = parameter.get("content")
    if isinstance(content, dict) and content:
        first = next(iter(content.values()))
        return first.get("schema", {}) if isinstance(first, dict) else {}
    return {}


def shape(path):
    return re.sub(r"\{[^}]*\}", "{}", str(path)).rstrip("/") or "/"


def media(kind):
    return str(kind).split(";")[0].strip().lower()
