"""Finds tool definitions in JSON, Python, JavaScript, and TypeScript, and gives them one shape.

Reads Anthropic tool lists, MCP `tools/list` answers, OpenAI function lists, FastMCP and SDK decorators,
`mcp.tool()(function)`, `mcp.add_tool(function)`, `Tool.from_function(...)`, `types.Tool(...)`, `server.registerTool(...)`,
`server.tool(...)`, `betaZodTool(...)`, and Zod schemas. Go and Rust are in read_sdk_tools.py.
Nothing is imported or executed. What cannot be read stays unknown and is counted.
"""

import ast
import json
import re

from code_values import HOLE, Plain, dotted, plain, read_js, read_python

SCHEMA_KEYS = ("input_schema", "inputSchema", "parameters", "args_schema")


class Tool:
    """kind: mcp, anthropic, or other. schema is a dict, or None when the code does not say it. complete is False when parts were unreadable."""

    def __init__(self, name, description, schema, kind, file, line, extra=None, annotations=None, complete=True):
        self.name, self.description, self.schema, self.kind, self.file, self.line = name, description, schema, kind, file, line
        self.extra, self.annotations, self.complete = extra or {}, annotations, complete
        self.start, self.end = line, 0  # the lines of the definition, where they are known
        self.registered = False  # True when the code hands it to a server, and does not only describe it

    def properties(self):
        found = self.schema.get("properties") if isinstance(self.schema, dict) else None
        return found if isinstance(found, dict) else {}

    def required(self):
        found = self.schema.get("required") if isinstance(self.schema, dict) else None
        return found if isinstance(found, list) else []

    def size(self):
        """Characters of the definition as compact JSON."""
        data = {"name": self.name, "description": self.description or "", "input_schema": self.schema or {}}
        return len(json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str).replace("\\u0000", ""))


# ---------------------------------------------------------------- JSON

def line_finder(text):
    """The line of `"name": "<tool>"`, searched from the last place on, so that the whole file is read once."""
    state = {"at": 0}

    def find(name):
        match = re.compile(r'"name"\s*:\s*' + re.escape(json.dumps(name, ensure_ascii=False))).search(text, state["at"]) or re.compile(r'"name"\s*:\s*' + re.escape(json.dumps(name))).search(text)
        if not match:
            return 0
        state["at"] = match.end() if match.end() > state["at"] else state["at"]
        return text.count("\n", 0, match.start()) + 1
    return find


def from_json(data, text, file):
    """Every tool list in a JSON document: [(tools, where)]."""
    lists, queue, line_of = [], [(data, 0)], line_finder(text)
    foreign = isinstance(data, dict) and not set(data) <= {"tools", "result", "jsonrpc", "id", "nextCursor", "_meta", "model", "max_tokens", "messages", "system", "tool_choice"} and "input_schema" not in data and "inputSchema" not in data
    while queue:
        value, depth = queue.pop(0)
        if isinstance(value, list):
            tools = [t for t in (one_json(item, file, line_of) for item in value) if t]
            if tools and len(tools) * 2 >= len(value):
                for tool in tools:
                    tool.kind = "other" if foreign and tool.kind == "mcp" else tool.kind  # the manifest of some other program
                lists.append(tools)
                continue
        if depth < 8 and isinstance(value, (dict, list)):
            single = one_json(value, file, line_of) if isinstance(value, dict) and depth == 0 else None
            if single:
                return [[single]]
            queue += [(v, depth + 1) for v in (value.values() if isinstance(value, dict) else value) if isinstance(v, (dict, list))]
    return lists


def one_json(item, file, line_of):
    if not isinstance(item, dict):
        return None
    if item.get("type") == "function" and isinstance(item.get("function"), dict):
        inner = item["function"]
        return Tool(inner["name"], inner.get("description"), inner.get("parameters"), "other", file, line_of(inner["name"]), {"strict": inner.get("strict")}) if isinstance(inner.get("name"), str) else None
    if isinstance(item.get("type"), str) and re.search(r"_20\d{6}$|^tool_search_tool", item["type"]):
        return Tool(item.get("name") or item["type"], "(defined by Anthropic)", {}, "builtin", file, line_of(item.get("name") or ""), item)
    key = next((k for k in SCHEMA_KEYS[:2] if isinstance(item.get(k), dict)), None)
    if key is None or not isinstance(item.get("name"), str):
        return None
    if isinstance(item[key].get("json"), dict):  # Bedrock Converse wraps the schema
        return Tool(item["name"], item.get("description"), item[key]["json"], "other", file, line_of(item["name"]), item)
    return Tool(item["name"], item.get("description"), item[key], "mcp" if key == "inputSchema" else "anthropic", file, line_of(item["name"]), item, item.get("annotations"))


# ---------------------------------------------------------------- Python

TYPES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean", "bytes": "string", "None": "null", "date": "string", "datetime": "string", "UUID": "string", "Path": "string", "Decimal": "number", "EmailStr": "string", "HttpUrl": "string"}
SEQUENCES = {"list", "List", "set", "Set", "tuple", "Tuple", "Sequence", "Iterable", "frozenset"}
INJECTED = re.compile(r"(?:^|\.)(?:Context|RunContext|RunContextWrapper|Request|InjectedState|ToolRuntime|ToolContext|Session|AsyncSession)\b|Injected|Depends\(|CurrentContext")


class PythonTypes:
    """Turns annotations into JSON Schema, with the classes that the same file defines."""

    def __init__(self, module):
        self.classes = {name: entries[0][0] for name, entries in module.reader.root.names.items() if isinstance(entries[0][0], ast.ClassDef)}
        self.aliases = {name: entries[0][0] for name, entries in module.reader.root.names.items() if isinstance(entries[0][0], (ast.Subscript, ast.BinOp))}
        self.reader = module.reader

    def schema(self, node, depth=0):
        if node is None:
            return Plain()
        if depth > 8:
            return self.unknown()
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                return self.schema(ast.parse(node.value, mode="eval").body, depth + 1)
            except SyntaxError:
                return self.unknown()
        if isinstance(node, ast.Constant) and node.value is None:
            return Plain(type="null")
        name = dotted(node).rsplit(".", 1)[-1]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self.union([node.left, node.right], depth)
        if isinstance(node, ast.Subscript):
            parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            if name in ("Optional",):
                return self.union([*parts, ast.Constant(None)], depth)
            if name == "Union":
                return self.union(parts, depth)
            if name == "Literal":
                return Plain(type="string", enum=[p.value for p in parts if isinstance(p, ast.Constant)])
            if name == "Annotated":
                result = self.schema(parts[0], depth + 1)
                for extra in parts[1:]:
                    self.describe(result, extra)
                return result
            if name in SEQUENCES:
                return Plain(type="array", items=self.schema(parts[0], depth + 1))
            if name in ("dict", "Dict", "Mapping"):
                return Plain(type="object", additionalProperties=self.schema(parts[-1], depth + 1))
            return self.unknown()
        if name in TYPES:
            return Plain(type=TYPES[name])
        if name in SEQUENCES:
            return Plain(type="array")
        if name in ("dict", "Dict", "Mapping"):
            return Plain(type="object", additionalProperties=True)
        if name in ("Any", "object"):
            return Plain()
        if name in self.aliases:
            return self.schema(self.aliases[name], depth + 1)
        if name in self.classes:
            return self.fields(self.classes[name], depth + 1)
        return self.unknown()

    @staticmethod
    def unknown():
        result = Plain(type=HOLE)
        result.opened = True
        return result

    def union(self, parts, depth):
        options = [self.schema(p, depth + 1) for p in parts]
        real = [o for o in options if o.get("type") != "null"]
        if len(real) == 1:
            result = real[0]
            if isinstance(result.get("type"), str) and result["type"] != HOLE and len(options) > 1:
                result["type"] = [result["type"], "null"]
            return result
        return Plain(anyOf=options)

    def describe(self, schema, extra):
        if isinstance(extra, ast.Constant) and isinstance(extra.value, str):
            schema["description"] = extra.value
        elif isinstance(extra, ast.Call):
            for keyword in extra.keywords:
                if keyword.arg in ("description", "doc"):
                    held = self.reader.value(keyword.value, self.reader.root)
                    schema["description"] = held.text() or HOLE
            if dotted(extra.func).rsplit(".", 1)[-1] == "Doc" and extra.args and isinstance(extra.args[0], ast.Constant):
                schema["description"] = str(extra.args[0].value)

    def fields(self, node, depth):
        """A Pydantic model, dataclass, TypedDict, or Enum."""
        bases = {dotted(b).rsplit(".", 1)[-1] for b in node.bases}
        if any("Enum" in b for b in bases):
            return Plain(type="string", enum=[s.value.value for s in node.body if isinstance(s, ast.Assign) and isinstance(s.value, ast.Constant)] or [HOLE])
        result = Plain(type="object", properties=Plain(), required=[])
        result.line, result.opened = node.lineno, bool(bases - {"BaseModel", "TypedDict", "object"})
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and not item.target.id.startswith("_") and "ClassVar" not in ast.dump(item.annotation):
                self.parameter(result, item.target.id, item.annotation, item.value, depth, item.lineno)
        return result

    def parameter(self, result, name, annotation, default, depth, line):
        schema = self.schema(annotation, depth)
        schema.line = line
        optional = default is not None
        if isinstance(default, ast.Call) and dotted(default.func).rsplit(".", 1)[-1] in ("Field", "Query", "Body"):
            self.describe(schema, default)
            first = default.args[0] if default.args else next((k.value for k in default.keywords if k.arg in ("default", "default_factory")), None)
            optional = first is not None and not (isinstance(first, ast.Constant) and first.value is ...)
        result["properties"][name] = schema
        if not optional:
            result["required"].append(name)


def annotations_of(val):
    """readOnlyHint and destructiveHint from a dict or a ToolAnnotations(...) call, with camelCase keys."""
    data = plain(val) if val is not None else None
    if not isinstance(data, dict):
        return None
    return {re.sub(r"_(\w)", lambda m: m.group(1).upper(), str(k)): v for k, v in data.items()}


def python_annotations(node, reader, scope):
    if isinstance(node, ast.Call):
        return annotations_of(reader.keywords(node, scope))
    held = reader.value(node, scope)
    return annotations_of(held) if held.kind == "dict" else {"unknown": True} if held.kind == "call" else None


def from_python(text, file):
    module = read_python(text)
    reader, types, tools = module.reader, None, []
    is_mcp = bool(re.search(r"\b(?:fastmcp|FastMCP|mcp\.server|from mcp\b|import mcp\b|MCPServer)", text))
    for node, scope in module.functions:
        for decorator in node.decorator_list:
            call = decorator if isinstance(decorator, ast.Call) else None
            path = dotted(call.func if call else decorator)
            last = path.rsplit(".", 1)[-1]
            if last not in ("tool", "beta_tool", "beta_async_tool", "function_tool", "tool_plain", "custom_tool") or path.startswith(("pytest", "click", "self.")):
                continue
            types = types or PythonTypes(module)
            keys = {k.arg: k.value for k in call.keywords} if call else {}
            literal = lambda n: (reader.value(n, scope).text() if n is not None else None)
            sdk = bool(call and len(call.args) >= 3)  # claude_agent_sdk: @tool("name", "description", {"a": str}, annotations=...)
            name = literal(keys.get("name") or (call.args[0] if call and call.args else None)) or node.name
            doc = ast.get_docstring(node)
            description = literal(keys.get("description")) or (literal(call.args[1]) if sdk else None) or doc
            unread = ("description" in keys or sdk) and description == doc and doc is None
            if sdk:
                schema = sdk_schema(call.args[2], types, reader, scope)
            else:
                schema = signature(node, types)
            kind = "anthropic" if last.startswith("beta") else "mcp" if is_mcp or sdk else "other"
            hints = python_annotations(keys["annotations"], reader, scope) if "annotations" in keys else None
            tools.append(Tool(name, HOLE if unread else description, schema, kind, file, node.lineno, {"strict": bool(re.search(r"strict\s*=\s*True", ast.unparse(call)))} if call else {}, hints))
            tools[-1].registered = scope.kind == "module"
            tools[-1].start, tools[-1].end = node.decorator_list[0].lineno, node.end_lineno
            break
    types = types or PythonTypes(module)
    tools += registered_functions(module, types, is_mcp, file, {t.name for t in tools})
    for call in module.calls:
        if re.search(r"(?:^|\.)Tool$", call.path) and any(k.arg in ("inputSchema", "input_schema") for k in call.node.keywords):
            reader.fill(call)
            tools.append(from_value(call.kwargs, file, call.line))
    for node, scope in module.dicts:
        keys = {getattr(k, "value", None) for k in node.keys}
        if "name" in keys and keys & {"input_schema", "inputSchema"}:
            tools.append(from_value(reader.value(node, scope), file, node.lineno))
    return [t for t in tools if t]


def signature(node, types):
    """The input schema that a framework makes from the parameters of a function."""
    schema = Plain(type="object", properties=Plain(), required=[])
    schema.line = node.lineno
    arguments = [*node.args.posonlyargs, *node.args.args]
    defaults = [None] * (len(arguments) - len(node.args.defaults)) + list(node.args.defaults)
    for arg, default in [*zip(arguments, defaults), *zip(node.args.kwonlyargs, node.args.kw_defaults)]:
        hint = ast.unparse(arg.annotation) if arg.annotation is not None else ""
        if arg.arg in ("self", "cls", "ctx", "context") or arg.arg.startswith("_") or INJECTED.search(hint) or default is not None and INJECTED.search(ast.unparse(default)):
            continue
        types.parameter(schema, arg.arg, arg.annotation, default, 0, arg.lineno)
    return schema


def registered_functions(module, types, is_mcp, file, known):
    """`mcp.tool()(search)`, `mcp.tool(search)`, `mcp.add_tool(search, name=...)`, and `Tool.from_function(search)`."""
    if not is_mcp:
        return []
    reader, found = module.reader, []
    functions = {}
    for node, scope in module.functions:
        functions.setdefault(node.name, []).append(node)
    for call in module.calls:
        node = call.node
        outer = node.func
        path = dotted(outer.func) if isinstance(outer, ast.Call) else dotted(outer)
        last = path.rsplit(".", 1)[-1]
        if last not in ("tool", "add_tool", "from_function") or "." not in path or path.startswith(("pytest", "click")):
            continue
        keys = {k.arg: k.value for k in [*(outer.keywords if isinstance(outer, ast.Call) else ()), *node.keywords] if k.arg}
        given = node.args[0] if node.args else keys.get("fn") or keys.get("func")
        defined = functions.get(given.id, []) if isinstance(given, ast.Name) else []
        if len(defined) != 1:
            continue
        literal = lambda n: reader.value(n, reader.root).text() if n is not None else None
        name = literal(keys.get("name")) or defined[0].name
        doc = ast.get_docstring(defined[0])
        description = (literal(keys["description"]) or HOLE) if "description" in keys else doc
        hints = python_annotations(keys["annotations"], reader, reader.root) if "annotations" in keys else None
        if name not in known:
            known.add(name)
            found.append(Tool(name, description, signature(defined[0], types), "mcp", file, node.lineno, None, hints))
            found[-1].registered = True
    return found


def sdk_schema(node, types, reader, scope):
    if isinstance(node, ast.Dict) and node.keys and all(isinstance(k, ast.Constant) and isinstance(v, (ast.Name, ast.Subscript, ast.BinOp)) for k, v in zip(node.keys, node.values)):
        schema = Plain(type="object", properties=Plain(), required=[])
        for key, value in zip(node.keys, node.values):
            types.parameter(schema, str(key.value), value, None, 0, key.lineno)
        return schema
    return as_schema(reader.value(node, scope))


def as_schema(val):
    data = plain(val) if val is not None else None
    data = data["json"] if isinstance(data, dict) and isinstance(data.get("json"), dict) and "type" not in data else data
    return data if isinstance(data, dict) else None


def from_value(val, file, line):
    """A tool that is written as a dict, an object, or keyword arguments."""
    if val.kind != "dict" or val.get("name") is None:
        return None
    name = val.get("name").text()
    if not name or "{}" in name or val.get("name").inner:
        return None
    key = next((k for k in ("input_schema", "inputSchema") if val.get(k) is not None), None)
    description = val.get("description")
    extra = {k: plain(val.get(k)) for k in ("strict", "defer_loading", "cache_control", "allowed_callers") if val.get(k) is not None}
    text = None if description is None else description.text() if description.text() is not None else HOLE
    return Tool(name, text, as_schema(val.get(key)) if key else None, "mcp" if key == "inputSchema" else "anthropic", file, val.get("name").line or line, extra, annotations_of(val.get("annotations")))


# ---------------------------------------------------------------- JavaScript and TypeScript

ZOD = {"string": "string", "number": "number", "int": "integer", "boolean": "boolean", "bigint": "integer", "date": "string", "null": "null", "email": "string", "url": "string", "uuid": "string", "iso": "string", "coerce": None}


TYPEBOX = {"String": "string", "Number": "number", "Integer": "integer", "Boolean": "boolean", "Array": "array", "Object": "object", "Record": "object"}


class Js:
    def __init__(self, text, suffix, file):
        self.module = read_js(text, suffix)
        self.reader, self.file, self.tools = self.module.reader, file, []
        self.t, self.match = self.reader.tokens, self.reader.match

    def text(self, start, end):
        held = self.reader.value(start, end)
        return held.text() if held.text() is not None else HOLE

    def fields(self, start):
        """{key: (start, end)} of the object literal that opens at `start`."""
        result, t = {}, self.t
        for a, b in self.reader.parts(start + 1, self.match.get(start, start + 1)):
            if t[a].text == "...":
                result["..."] = (a, b)
            elif b - a == 1:
                result[t[a].text] = (a, b)
            elif t[a + 1].text == ":":
                result[t[a].text] = (a + 2, b)
        return result

    def resolve(self, start, end):
        """Follows a name to the only place that defines it."""
        for _ in range(6):
            while end - start > 1 and self.t[end - 1].text == "!":
                end -= 1
            cut = self.reader.top_level(start, end, ("as", "satisfies"))
            end = cut or end
            if end - start != 1 or self.t[start].kind != "id":
                return start, end
            entries = [e for e in self.reader.names.get(self.t[start].text, []) if e[1] is not None]
            if len(entries) != 1 or entries[0][1] == start:
                return start, end
            start, end = entries[0][1], entries[0][2]
        return start, end

    def zod(self, start, end, depth=0):
        """(schema, optional) for a Zod expression."""
        start, end = self.resolve(start, end)
        t, result, optional = self.t, Plain(), False
        result.line = t[start].line if start < len(t) else 0
        if depth > 10 or start >= end:
            result.opened = True
            return result, False
        if t[start].text == "{":
            return self.shape(start, depth), False
        i, seen = start, []
        while i < end:
            if t[i].kind == "id":
                call = i + 1 if i + 1 < end and t[i + 1].text == "(" else None
                if call is None and i + 1 < end and t[i + 1].text == "<":
                    i += 1
                    continue
                seen.append(t[i].text)
                if call is not None and call in self.match:
                    args = self.reader.parts(call + 1, self.match[call])
                    optional = self.method(result, t[i].text, args, depth) or optional
                    i = self.match[call]
            i += 1
        if seen[:1] == ["Type"] and "type" not in result and "anyOf" not in result and "untyped" not in result:
            result.opened = True
        if not seen or not (seen[0] in ("z", "zod", "Type", "v", "s") or len(seen) > 1 and seen[1] in ZOD):
            result.opened = True
            result.setdefault("type", HOLE)
        return result, optional

    def method(self, result, name, args, depth):
        """Applies one `.method(args)` to the schema. True when it makes the value optional."""
        if name in ("optional", "default", "nullish", "Optional"):
            if name == "Optional" and args:
                inner = self.zod(*args[0], depth + 1)[0]
                result.update(inner)
                result.opened = inner.opened
            return True
        if name in TYPEBOX:  # Type.String({ description: "..." })
            result["type"] = TYPEBOX[name]
            if args and self.t[args[-1][0]].text == "{" and (name != "Object" or len(args) > 1):
                found = self.fields(args[-1][0]).get("description")
                if found:
                    result["description"] = self.text(*found)
        if name == "describe" and args:
            result["description"] = self.text(*args[0])
        elif name == "meta" and args and self.t[args[0][0]].text == "{":
            found = self.fields(args[0][0]).get("description")
            if found:
                result["description"] = self.text(*found)
        elif ZOD.get(name):
            result.setdefault("type", ZOD[name])
        elif name in ("any", "unknown"):
            result["untyped"] = True
        elif name in ("enum", "nativeEnum", "literal"):
            result["type"] = "string"
            held = self.reader.value(*args[0]) if args else None
            result["enum"] = [v.value for v in held.items()] if held is not None and held.kind == "list" else [held.value if held is not None and held.kind == "str" else HOLE]
        elif name in ("array", "Array") and args:
            result["type"], result["items"] = "array", self.zod(*args[0], depth + 1)[0]
        elif name == "array":
            inner = Plain(result)
            result.clear()
            result.update(type="array", items=inner)
        elif name in ("record", "map"):
            result["type"], result["additionalProperties"] = "object", True
        elif name in ("object", "strictObject", "looseObject", "Object") and args:
            result.update(self.shape(self.resolve(*args[0])[0], depth) if self.t[self.resolve(*args[0])[0]].text == "{" else Plain(type="object"))
        elif name in ("Union", "Literal", "Unsafe", "Ref", "StringEnum"):
            result["anyOf"] = [HOLE]
        elif name in ("union", "discriminatedUnion", "or", "intersection"):
            result["anyOf"] = [HOLE]
        elif name in ("lazy", "custom", "instanceof", "preprocess", "transform", "extend", "merge", "pick", "omit", "partial"):
            result.opened = True
            result.setdefault("type", HOLE)
        elif name in ("min", "max", "gt", "lt", "gte", "lte", "positive", "nonnegative", "multipleOf"):
            result.setdefault("limits", True)
        return False

    def shape(self, start, depth):
        result = Plain(type="object", properties=Plain(), required=[])
        result.line = self.t[start].line
        for key, (a, b) in self.fields(start).items():
            if key == "...":
                result.opened = True
                continue
            schema, optional = self.zod(a, b, depth + 1)
            schema.line = self.t[a].line
            result["properties"][key] = schema
            if not optional:
                result["required"].append(key)
        return result

    def schema(self, start, end):
        """A JSON Schema object, a Zod object, or a Zod shape."""
        start, end = self.resolve(start, end)
        if start < end and self.t[start].text == "{":
            keys = self.fields(start)
            kind = self.reader.value(*keys["type"]).text() if "type" in keys else None
            if kind == "object" or "$ref" in keys or "anyOf" in keys:
                return as_schema(self.reader.value(start, end))
            return self.shape(start, 0)
        schema, _ = self.zod(start, end)
        return schema if "properties" in schema else None

    def add(self, name, description, schema, kind, line, hints=None, extra=None):
        if name and name != HOLE and "{}" not in name:
            self.tools.append(Tool(name, description, schema, kind, self.file, line, extra, hints))

    def hints(self, place):
        held = self.reader.value(*place)
        return annotations_of(held) if held.kind == "dict" else {"unknown": True}

    def described(self, fields, name, kind, line):
        key = next((k for k in SCHEMA_KEYS if k in fields), None)
        description = self.text(*fields["description"]) if "description" in fields else HOLE if "..." in fields else None
        extra = {k: plain(self.reader.value(*fields[k])) for k in ("strict", "defer_loading", "cache_control") if k in fields}
        self.add(name, description, self.schema(*fields[key]) if key else Plain(type="object", properties=Plain()) if kind == "mcp" and "..." not in fields else None, kind, line, self.hints(fields["annotations"]) if "annotations" in fields else None, extra)

    def read(self, text):
        t, is_mcp = self.t, bool(re.search(r"modelcontextprotocol|McpServer|fastmcp|createSdkMcpServer|claude-agent-sdk|mcp", text, re.I))
        used = set()
        for call in self.module.calls:
            last = call.path.rsplit(".", 1)[-1]
            start, stop = call.scope
            if last not in ("tool", "registerTool", "addTool", "betaZodTool", "betaTool", "defineTool", "createTool") or stop - start < 4:
                continue
            if last == "tool" and "." not in call.path and not re.search(r"import\s*\{[^}]*\btool\b[^}]*\}\s*from\s*[\"']@anthropic-ai/claude-(?:agent-sdk|code)", text):
                continue  # a helper of this project that happens to have the same name
            args = self.reader.parts(start + 1, stop)
            first = self.resolve(*args[0]) if args else (0, 0)
            if last in ("registerTool", "tool") and len(args) >= 2 and t[first[0]].text != "{":
                final = args[-1]
                if not any(x.text in ("=>", "function") for x in t[final[0]:min(final[1], final[0] + 200)]) and (t[final[0]].text == "{" or t[final[0]].kind != "id"):
                    continue  # a client that calls a tool: the server's method ends with the handler
                name = self.text(*args[0])
                second = self.resolve(*args[1])
                if last == "registerTool" or len(args) == 3 and t[second[0]].text == "{" and {"description", "inputSchema", "annotations"} & set(self.fields(second[0])) and "description" in self.fields(second[0]):
                    if t[second[0]].text == "{":
                        used.add(second[0])
                        self.described(self.fields(second[0]), name, "mcp", t[first[0]].line)
                    else:
                        self.add(name, HOLE, None, "mcp", t[first[0]].line)
                elif is_mcp:
                    text_first = self.reader.value(*args[1]).text() is not None
                    rest = args[2:-1] if text_first else args[1:-1]
                    shape = self.schema(*rest[0]) if rest else Plain(type="object", properties=Plain())
                    if shape is not None and rest and set(shape.get("properties", {})) & {"readOnlyHint", "destructiveHint", "title"} and len(rest) == 1:
                        shape = Plain(type="object", properties=Plain())
                    hints = next((self.hints(r) for r in args[2:] if t[self.resolve(*r)[0]].text == "{" and {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint", "annotations"} & set(self.fields(self.resolve(*r)[0]))), None)
                    if hints and isinstance(hints.get("annotations"), dict):
                        hints = hints["annotations"]
                    handler = len(args) == 2 or any(x.text in ("=>", "function") for x in t[args[1][0]:args[1][1]]) and t[args[1][0]].text != "{"
                    self.add(name, self.text(*args[1]) if text_first else None if handler else HOLE if t[args[1][0]].kind == "id" and self.t[second[0]].text != "{" else None, shape, "mcp", t[first[0]].line, hints)
            elif t[first[0]].text == "{" and first[0] in self.match:
                fields = self.fields(first[0])
                if "name" in fields and set(SCHEMA_KEYS) & set(fields):
                    used.add(first[0])
                    self.described(fields, self.text(*fields["name"]), "anthropic" if last.startswith("beta") else "mcp" if is_mcp else "other", t[fields["name"][0]].line)
        for tool in self.tools:
            tool.registered = True
        for start, _ in self.module.dicts:
            if start in used:
                continue
            keys = self.reader.own_keys(start)
            if "name" in keys and keys & {"input_schema", "inputSchema"} and ("description" in keys or keys <= {"name", "input_schema", "inputSchema", "outputSchema", "annotations", "title", "strict", "_meta", "cache_control", "defer_loading"}):
                fields = self.fields(start)
                if "name" in fields:
                    self.described(fields, self.text(*fields["name"]), "mcp" if "inputSchema" in fields else "anthropic", t[fields["name"][0]].line)
        return self.tools


def from_js(text, suffix, file):
    return Js(text, suffix, file).read(text)
