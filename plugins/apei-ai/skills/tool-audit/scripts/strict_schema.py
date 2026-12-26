"""What Claude's strict tools and structured outputs reject in a JSON Schema.

Edit shared/strict_schema.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Rules: https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules (read 24 December 2026).
"""

import re

HOLE = "\x00"
NUMERIC = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf")
ARRAY = ("maxItems", "uniqueItems", "contains", "minContains", "maxContains", "prefixItems")
OTHER = {"not": "Describe the exclusion in `description`.", "oneOf": "Use `anyOf`.", "patternProperties": "List the keys, or use an array of key and value pairs.",
         "if": "Use `anyOf` with one branch for each case.", "dependentSchemas": "Use `anyOf` with one branch for each case.", "propertyNames": "List the keys."}
FORMATS = {"date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid"}
PATTERN = re.compile(r"\(\?[=!<]|\\[bB]|\\[1-9]")
UNENFORCED = ("example", "ge", "gt", "le", "lt", "multiple_of", "max_digits", "decimal_places")  # rejected only on an object, or next to `anyOf` or `$ref`
MAPS = ("properties", "$defs", "definitions")
LISTS = ("anyOf", "allOf", "oneOf")


def is_open(schema):
    return getattr(schema, "opened", False)


def walk(schema, path="", depth=0):
    """(path, schema object) for the schema and everything below it."""
    if not isinstance(schema, dict) or depth > 60:
        return
    yield path, schema
    for key in MAPS:
        inner = schema.get(key)
        for name, value in inner.items() if isinstance(inner, dict) else ():
            yield from walk(value, f"{path}.{name}".lstrip(".") if key == "properties" else f"{path}#{name}", depth + 1)
    if isinstance(schema.get("items"), dict):
        yield from walk(schema["items"], path + "[]", depth + 1)
    for key in LISTS:
        for value in schema.get(key) if isinstance(schema.get(key), list) else ():
            yield from walk(value, path, depth + 1)


def problems(schema, strict_keywords=False):
    """(path, line, text, fix) for each construct that returns a 400. Unknown values are left alone."""
    found = []
    for path, part in walk(schema):
        line, where = getattr(part, "line", 0), f"`{path}`" if path else "the top level"
        add = lambda text, fix: found.append((path, line, f"{where}: {text}", fix))
        for key in NUMERIC:
            if key in part and not isinstance(part[key], dict):
                add(f"`{key}` is not supported", "Say the range in `description` and check it in code.")
        for key in ARRAY:
            if key in part and part[key] is not False:
                add(f"`{key}` is not supported", "Say it in `description` and check it in code.")
        if isinstance(part.get("minItems"), int) and part["minItems"] > 1:
            add(f"`minItems` {part['minItems']} is not supported, only 0 and 1 are", "Say it in `description` and check it in code.")
        for key, fix in OTHER.items():
            if key in part:
                add(f"`{key}` is not supported", fix)
        reference = part.get("$ref")
        if isinstance(reference, str) and reference != HOLE and not reference.startswith("#"):
            add("an external `$ref` is not supported", "Copy the definition into `$defs`.")
        if isinstance(part.get("format"), str) and part["format"] not in FORMATS and part["format"] != HOLE and part.get("type") == "string":
            add(f"the string format `{part['format']}` is not in the supported list", "Name the format in `description`.")
        if isinstance(part.get("pattern"), str) and PATTERN.search(part["pattern"]):
            add("the pattern uses a lookaround, word boundary, or backreference", "Write it without them, or check the value in code.")
        kinds = part.get("type")
        is_object = kinds == "object" or isinstance(kinds, list) and "object" in kinds or "properties" in part and kinds is None
        if is_object and not is_open(part) and part.get("additionalProperties") not in (False, HOLE):
            text = "`additionalProperties` is missing" if "additionalProperties" not in part else "`additionalProperties` is not `false`"
            add(text + ", and every object needs it set to `false`", "Add `\"additionalProperties\": false`. For keys that you do not know, use an array of key and value pairs.")
        if "anyOf" in part and any(key in part for key in ("type", "properties", "items")):
            add("`anyOf` stands next to `type`, `properties`, or `items`", "Move those into the branches.")
        if isinstance(part.get("enum"), list) and any(isinstance(value, (dict, list)) for value in part["enum"]):
            add("`enum` holds an object or a list", "Use strings, numbers, booleans, or null. For objects, use `anyOf` with one branch for each.")
        merged = part["allOf"] if isinstance(part.get("allOf"), list) and not is_open(part["allOf"]) and all(isinstance(p, dict) for p in part["allOf"]) else []
        if len(merged) > 1 and any(key in inner for inner in merged for key in ("$ref", "anyOf", "allOf")):
            add("`allOf` joins several schemas, and one of them contains `$ref`, `anyOf`, or `allOf`", "Write the merged object out.")
        elif len({"number" if inner["type"] == "integer" else inner["type"] for inner in [part, *merged] if isinstance(inner.get("type"), str) and inner["type"] != HOLE}) > 1 and merged:
            add("`allOf` joins schemas with different `type` values", "Use `anyOf`, or one type.")
        if strict_keywords:
            for key in UNENFORCED:
                if key in part and (is_object or "anyOf" in part or "$ref" in part):
                    add(f"`{key}` is not a JSON Schema keyword and is rejected here", "Remove it, and say the limit in `description`.")
            for key in part:
                if isinstance(key, str) and (key == "nullable" or key.startswith("x-")):
                    add(f"`{key}` is not a JSON Schema keyword", "Use `\"type\": [\"string\", \"null\"]`." if key == "nullable" else "Move the note into `description`.")
    found += recursion(schema)
    return found


def recursion(schema):
    if not isinstance(schema, dict):
        return []
    definitions = {}
    for key in ("$defs", "definitions"):
        for name, part in (schema.get(key) or {}).items() if isinstance(schema.get(key), dict) else ():
            definitions[f"#/{key}/{name}"] = part
    links = {name: {p["$ref"] for _, p in walk(part) if isinstance(p.get("$ref"), str)} for name, part in definitions.items()}
    for name in links:
        seen, queue = set(), list(links[name])
        while queue:
            current = queue.pop()
            if current == name:
                return [(name, getattr(definitions[name], "line", 0), f"`{name}` refers to itself, and recursive schemas are not supported", "Return a flat list in which each item names its parent.")]
            if current not in seen:
                seen.add(current)
                queue += links.get(current, ())
    return []


def counts(schema):
    """(optional properties, properties with a union type) as the limits for Claude 5.5 and earlier count them."""
    optional = unions = 0
    for _, part in walk(schema):
        properties = part.get("properties")
        if isinstance(properties, dict):
            required = part.get("required") if isinstance(part.get("required"), list) else []
            optional += sum(name not in required for name in properties)
            unions += sum(isinstance(p, dict) and ("anyOf" in p or isinstance(p.get("type"), list)) for p in properties.values())
    return optional, unions
