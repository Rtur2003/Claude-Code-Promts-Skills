"""Finds MCP tool definitions in Go and Rust.

Go: `mcp.AddTool(server, &mcp.Tool{...}, handler)` of the official SDK, and `mcp.NewTool("name", mcp.With...)` of mcp-go.
Rust: `#[tool(...)]` of the official SDK (rmcp), where a doc comment is the description when the attribute has none.
Facts: github.com/modelcontextprotocol/go-sdk, .../rust-sdk, and github.com/mark3labs/mcp-go (read on 24 December 2026).
Nothing is compiled or run. A value that is built elsewhere stays unknown.
"""

import bisect
import re

from code_values import HOLE, Plain
from read_tools import Tool

STRING = r'"(?:[^"\\\n]|\\.)*"|`[^`]*`'
TYPES = {"string": "string", "bool": "boolean", "int": "integer", "int32": "integer", "int64": "integer", "uint": "integer", "float64": "number", "float32": "number", "time.Time": "string",
         "String": "string", "&str": "string", "char": "string", "PathBuf": "string", "f64": "number", "f32": "number", **dict.fromkeys(("i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "usize", "isize"), "integer")}
UNREAD = ((".cs", "C#", r"\[McpServerTool\b|McpServerTool\.Create\("), (".java", "Java", r"@McpTool\b|McpSchema\.Tool\s*(?:\(|\.builder)"), (".kt", "Kotlin", r"\bmodelcontextprotocol\b[\s\S]*\baddTool\s*\("),
          (".rb", "Ruby", r"<\s*(?:MCP::Tool|FastMcp::Tool)\b"), (".php", "PHP", r"#\[McpTool\b"), (".swift", "Swift", r"import MCP\b[\s\S]*\bTool\s*\(\s*name:"))


def skip_text(text, i):
    """The place after a string or comment that starts at i, or i itself."""
    if text.startswith("//", i):
        end = text.find("\n", i)
        return len(text) if end < 0 else end
    if text.startswith("/*", i):
        end = text.find("*/", i + 2)
        return len(text) if end < 0 else end + 2
    if text[i] in "\"`":
        i, quote = i + 1, text[i]
        while i < len(text) and text[i] != quote:
            i += 2 if text[i] == "\\" and quote == '"' else 1
        return min(i + 1, len(text))
    return i


def parts(text, start):
    """([(start, end) of each part between commas], place of the closing bracket) for the bracket that opens at `start`."""
    found, depth, begin, i = [], 0, start + 1, start
    limit = min(len(text), start + 60_000)
    while i < limit:
        after = skip_text(text, i)
        if after != i:
            i = after
            continue
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            depth -= 1
            if not depth:
                if text[begin:i].strip():
                    found.append((begin, i))
                return found, i
        elif text[i] == "," and depth == 1:
            found.append((begin, i))
            begin = i + 1
        i += 1
    raise ValueError("a bracket is not closed")


def unquote(literal):
    return literal[1:-1] if literal[0] == "`" else re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), literal[1:-1])


def words_of(expression, text):
    """The text of a string expression: literals, joined literals, and constants of the same file. HOLE for the rest."""
    expression = expression.strip()
    if re.fullmatch(rf"(?:{STRING})(?:\s*\+\s*(?:{STRING}))*", expression):
        return "".join(unquote(s) for s in re.findall(STRING, expression))
    helper = re.fullmatch(rf"\w+\(\s*(?:{STRING})\s*,\s*((?:{STRING})(?:\s*\+\s*(?:{STRING}))*)\s*\)", expression)
    if helper:  # t("KEY", "text"), as translation helpers have it
        return words_of(helper.group(1), text)
    if re.fullmatch(r"\w+", expression):
        held = re.search(rf"\b{expression}\b[ \t]*(?:string[ \t]*|:[ \t]*&(?:'static )?str[ \t]*)?:?=[ \t]*({STRING})", text)
        if held:
            return unquote(held.group(1))
    return HOLE


_ends = {"text": None, "at": []}


def line_at(text, i):
    """The line of a position. The places of the line ends are kept for the file that is being read."""
    if _ends["text"] is not text:
        _ends.update(text=text, at=[m.start() for m in re.finditer("\n", text)])
    return bisect.bisect_left(_ends["at"], i) + 1


def truth(text):
    return {"true": True, "false": False}.get(text.strip().split("(")[-1].rstrip(") "), HOLE)


# ---------------------------------------------------------------- Go

def go_fields(text, start):
    """{field: (start, end)} of a composite literal."""
    found = {}
    for a, b in parts(text, start)[0]:
        match = re.match(r"\s*(?://[^\n]*\n\s*)*(\w+)\s*:\s*", text[a:b])
        if match:
            found[match.group(1)] = (a + match.end(), b)
    return found


def go_type(name, text, depth=0):
    """A Go type as JSON Schema."""
    name = name.strip()
    if name.startswith("*"):
        return go_type(name[1:], text, depth)
    if name.startswith("[]"):
        return Plain(type="array", items=go_type(name[2:], text, depth + 1))
    if name.startswith("map["):
        return Plain(type="object", additionalProperties=True)
    if name in TYPES:
        return Plain(type=TYPES[name])
    if name in ("any", "interface{}"):
        return Plain()
    found = go_struct(name, text, depth + 1) if re.fullmatch(r"\w+", name) and depth < 6 else None
    if found is None:
        found = Plain(type=HOLE)
        found.opened = True
    return found


def go_struct(name, text, depth=0):
    head = re.search(rf"\btype\s+{re.escape(name)}\s+struct\s*\{{", text)
    if not head:
        return None
    result = Plain(type="object", properties=Plain(), required=[])
    at = head.end()
    result.line = line_at(text, at)
    for row in text[at:text.find("\n}", at) if "\n}" in text[at:] else at].split("\n"):
        field = re.match(r"\s*(\w+)\s+([\w.*\[\]{}]+)\s*(?:`([^`]*)`)?", row)
        number, at = line_at(text, at), at + len(row) + 1
        if not field:
            if re.match(r"\s*\*?[\w.]+\s*$", row):
                result.opened = True  # an embedded struct
            continue
        tags = dict(re.findall(r'(\w+):"((?:[^"\\]|\\.)*)"', field.group(3) or ""))
        label, *options = tags.get("json", field.group(1)).split(",")
        if label == "-" or not field.group(1)[0].isupper():
            continue
        schema = go_type(field.group(2), text, depth)
        note = re.sub(r"^(?:required,?|description=)+", "", tags.get("jsonschema_description") or tags.get("jsonschema", ""))
        if note:
            schema["description"] = note
        schema.line = number
        result["properties"][label or field.group(1)] = schema
        if "omitempty" not in options and "omitzero" not in options:
            result["required"].append(label or field.group(1))
    return result


def go_literal(text, start, depth=0):
    """A `jsonschema.Schema{...}` literal as JSON Schema."""
    fields, result = go_fields(text, start), Plain()
    result.line = line_at(text, start)
    for name in ("Type", "Description"):
        if name in fields:
            result[name.lower()] = words_of(text[slice(*fields[name])], text)
    if "Enum" in fields:
        result["enum"] = [unquote(s) for s in re.findall(STRING, text[slice(*fields["Enum"])])] or [HOLE]
    if "Required" in fields:
        held = text[slice(*fields["Required"])]
        result["required"] = [unquote(s) for s in re.findall(STRING, held)] if "{" in held else [HOLE]
    brace = lambda name: text.find("{", *fields[name]) if name in fields and re.match(r"&?(?:\*|\[\]|map\[string\])*(?:\w+\.)?\w*\s*\{|\{", text[slice(*fields[name])].strip()) else -1
    if "Items" in fields:
        result["items"] = go_literal(text, brace("Items"), depth + 1) if brace("Items") >= 0 and depth < 12 else Plain(type=HOLE)
    if "Properties" in fields:
        result["properties"] = Plain()
        if brace("Properties") < 0:
            result.opened = True
        else:
            for a, b in parts(text, brace("Properties"))[0]:
                entry = re.match(rf"\s*(?://[^\n]*\n\s*)*({STRING})\s*:\s*", text[a:b])
                inside = text.find("{", a + entry.end(), b) if entry else -1
                if inside < 0 or depth >= 12:
                    result.opened = True
                    continue
                result["properties"][unquote(entry.group(1))] = go_literal(text, inside, depth + 1)
    if not fields.keys() & {"Type", "AnyOf", "OneOf", "Ref", "Enum"}:
        result.opened = True
    return result


def go_input(handler, text):
    """The schema of the last parameter of the handler, or None when the handler is defined elsewhere."""
    handler = handler.strip()
    head = re.match(r"func\s*\(", handler)
    if head:
        signature = handler[head.end():head.end() + 600]
    else:
        name = re.fullmatch(r"(?:[\w.]+\.)?(\w+)", handler)
        found = re.search(rf"\bfunc\s*(?:\([^()]*\)\s*)?{re.escape(name.group(1))}\s*(?:\[[^\]]*\]\s*)?\(", text) if name else None
        if not found:
            return None
        signature = text[found.end():found.end() + 600]
    signature = re.split(r"\)\s*(?:\(|\{|error|\*)", signature)[0]
    kinds = [p.strip().split() for p in signature.split(",") if p.strip()]
    return go_type(kinds[-1][-1], text) if len(kinds) >= 3 else None


def from_go(text, file):
    tools = []
    for match in re.finditer(r"\bmcp\.Tool\s*\{", text):
        if re.search(r"(?://[^\n]*|\[\]\*?)$", text[max(0, match.start() - 200):match.start()].split("\n")[-1]):
            continue
        fields = go_fields(text, match.end() - 1)
        if "Name" not in fields:
            continue
        name = words_of(text[slice(*fields["Name"])], text)
        end = parts(text, match.end() - 1)[1]
        call = re.search(r"\bAddTool(?:\[[^\]]*\])?\s*\([^{}]*$", text[max(0, match.start() - 300):match.start()])
        schema = None
        if call and "InputSchema" not in fields:
            opening = max(0, match.start() - 300) + call.start() + call.group().index("(")
            arguments = parts(text, opening)[0]
            schema = go_input(text[slice(*arguments[2])], text) if len(arguments) > 2 else None
        if "InputSchema" in fields and re.match(r"\s*&?(?:\w+\.)?Schema\s*\{", text[slice(*fields["InputSchema"])]):
            schema = go_literal(text, text.find("{", *fields["InputSchema"]))
        hints = None
        if "Annotations" in fields:
            a, b = fields["Annotations"]
            brace = text.find("{", a, b)
            held = go_fields(text, brace) if brace >= 0 else None
            hints = {"unknown": True} if held is None else {k[0].lower() + k[1:]: truth(text[slice(*v)]) for k, v in held.items() if k.endswith("Hint")}
        made = Tool(name, words_of(text[slice(*fields["Description"])], text) if "Description" in fields else None, schema, "mcp", file, line_at(text, match.start()), None, hints)
        made.end, made.registered = line_at(text, end), bool(call)
        tools.append(made)
    for match in re.finditer(r"\bmcp\.NewTool\s*\(", text):
        arguments, end = parts(text, match.end() - 1)
        if not arguments:
            continue
        schema, description, hints = Plain(type="object", properties=Plain(), required=[]), None, {}
        schema.line = line_at(text, match.start())
        for a, b in arguments[1:]:
            option = re.match(r"\s*(?://[^\n]*\n\s*)*mcp\.(With\w+)(?:\[[^\]]*\])?\s*\(", text[a:b])
            if not option:
                schema.opened, description = True, description or HOLE  # options from a variable
                continue
            inner = parts(text, a + option.end() - 1)[0]
            kind, first = option.group(1), words_of(text[slice(*inner[0])], text) if inner else ""
            hint = re.fullmatch(r"With(ReadOnly|Destructive|Idempotent|OpenWorld)HintAnnotation", kind)
            if kind == "WithDescription":
                description = first
            elif hint and inner:
                hints[hint.group(1)[0].lower() + hint.group(1)[1:] + "Hint"] = truth(text[slice(*inner[0])])
            elif kind == "WithToolAnnotation":
                hints["unknown"] = True
            elif kind in ("WithString", "WithNumber", "WithInteger", "WithBoolean", "WithObject", "WithArray", "WithAny") and inner:
                part = Plain(**({"type": kind[4:].lower()} if kind != "WithAny" else {}))
                part.line = line_at(text, a + option.start(1))
                rest = text[inner[0][1]:b]
                note = re.search(rf"mcp\.Description\s*\(\s*((?:{STRING})(?:\s*\+\s*(?:{STRING}))*|[^()]*)\s*,?\s*\)", rest)
                if note:
                    part["description"] = words_of(note.group(1), text)
                if "mcp.Enum(" in rest:
                    part["enum"] = [unquote(s) for s in re.findall(STRING, rest[rest.index("mcp.Enum("):].split(")")[0])] or [HOLE]
                if first != HOLE:
                    schema["properties"][first] = part
                    if "mcp.Required()" in rest:
                        schema["required"].append(first)
            elif re.search(r"InputSchema", kind):
                schema.opened = True
        made = Tool(words_of(text[slice(*arguments[0])], text), description, schema, "mcp", file, line_at(text, match.start()), None, hints or None)
        made.end, made.registered = line_at(text, end), True
        tools.append(made)
    return [t for t in tools if t.name and t.name != HOLE]


# ---------------------------------------------------------------- Rust

def rust_type(name, text, depth=0):
    name = name.strip()
    wrapped = re.fullmatch(r"(?:std::\w+::)?(Option|Vec|HashSet|BTreeSet|Box)\s*<(.*)>", name, re.S)
    if wrapped:
        inner = rust_type(wrapped.group(2), text, depth + 1)
        return inner if wrapped.group(1) in ("Option", "Box") else Plain(type="array", items=inner)
    if re.match(r"(?:std::collections::)?(?:HashMap|BTreeMap)\b|(?:serde_json::)?Map\b", name):
        return Plain(type="object", additionalProperties=True)
    if re.fullmatch(r"(?:serde_json::)?Value", name):
        return Plain()
    if name in TYPES:
        return Plain(type=TYPES[name])
    found = rust_struct(name.split("::")[-1], text, depth + 1) if re.fullmatch(r"[\w:]+", name) and depth < 6 else None
    if found is None:
        found = Plain(type=HOLE)
        found.opened = True
    return found


def rust_struct(name, text, depth=0):
    if re.search(rf"\benum\s+{re.escape(name)}\b", text):
        return Plain(type="string", enum=[HOLE])
    head = re.search(rf"\bstruct\s+{re.escape(name)}\s*(?:<[^>]*>)?\s*\{{", text)
    if not head:
        return None
    result = Plain(type="object", properties=Plain(), required=[])
    result.line, at, notes = line_at(text, head.end()), head.end(), []
    for a, b in parts(text, head.end() - 1)[0]:
        body = text[a:b]
        field = re.search(r"(?:^|\n|\])\s*(?:pub(?:\([^)]*\))?\s+)?(?:r#)?(\w+)\s*:\s*([^\n]+(?:\n[^\n]+)*?)\s*$", re.sub(r"(?m)^\s*//[^\n]*$", "", body))
        if not field:
            continue
        notes = re.findall(r"(?m)^\s*///\s?(.*)$", body)
        told = re.search(rf"description\s*=\s*({STRING})", body)
        renamed = re.search(r"\brename\s*=\s*\"(\w+)\"", body)
        schema = rust_type(field.group(2), text, depth)
        if "flatten" in body or "with =" in body:
            result.opened = True
        if told or notes:
            schema["description"] = unquote(told.group(1)) if told else " ".join(notes)
        schema.line = line_at(text, a + body.rfind(field.group(1)))
        label = renamed.group(1) if renamed else field.group(1)
        result["properties"][label] = schema
        if not field.group(2).strip().startswith("Option") and "default" not in body.split(field.group(1))[0]:
            result["required"].append(label)
    return result


def from_rust(text, file):
    tools = []
    for match in re.finditer(r"(?m)^[ \t]*#\[(?:rmcp::)?tool\s*(\(|\])", text):
        fields, after, start = {}, match.end(), match.start()
        if match.group(1) == "(":
            listed, close = parts(text, match.end() - 1)
            after = text.find("]", close) + 1
            for a, b in listed:
                pair = re.match(r"\s*(\w+)\s*(=|\()", text[a:b])
                if pair:
                    fields[pair.group(1)] = (a + pair.end() - (pair.group(2) == "("), b)
        head = re.match(r"(?:\s|//[^\n]*\n|#\[[^\n]*\]\s*\n)*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+(\w+)", text[after:after + 6000])
        if not head:
            continue
        above, notes = text[max(0, start - 6000):start].rstrip("\n").split("\n"), []
        while above and re.match(r"\s*(?:///|#\[|#!\[)", above[-1]):
            row = above.pop()
            notes += re.findall(r"^\s*///\s?(.*)$", row)
        notes = notes[::-1] + re.findall(r"(?m)^\s*///\s?(.*)$", head.group())
        documented = re.search(r"#\[doc\s*=", text[max(0, start - 400):start] + head.group())
        description = words_of(text[slice(*fields["description"])], text) if "description" in fields else " ".join(notes).strip() or (HOLE if documented else None)
        signature = text[after + head.end():after + head.end() + 800].split("{\n")[0]
        given = re.search(r"\bParameters\s*<\s*([\w:]+)\s*>", signature)
        schema = rust_type(given.group(1), text) if given else Plain(type="object", properties=Plain(), required=[])
        if "input_schema" in fields or given and "properties" not in schema:
            schema = None
        hints = None
        if "annotations" in fields:
            a, b = fields["annotations"]
            hints = {re.sub(r"_(\w)", lambda m: m.group(1).upper(), k): v == "true" for k, v in re.findall(r"(\w+_hint)\s*=\s*(true|false)", text[a:b])}
        made = Tool(words_of(text[slice(*fields["name"])], text) if "name" in fields else head.group(1), description, schema, "mcp", file, line_at(text, start + len(match.group()) - len(match.group().lstrip())), None, hints)
        made.end, made.registered = line_at(text, after + head.end()), True
        tools.append(made)
    return [t for t in tools if t.name != HOLE]
