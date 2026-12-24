"""Tests for plugins/apei-ai/skills/tool-audit. No network."""

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claude_api_scan import SKILLS, inside, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("tool-audit", "audit_tools")
LONG = "Returns the open orders of one customer, newest first, with their status and total. Use it before you change an order. It does not return archived orders."


def entry(name="get_orders", description=LONG, properties=None, required=(), **more):
    key = more.pop("key", "inputSchema")
    return {"name": name, "description": description, key: {"type": "object", "properties": properties or {}, "required": list(required)}, **more}


CITY = {"city": {"type": "string", "description": "City name"}}


class Base(TempCase):
    def audit(self, files, *args):
        write(self.root, files)
        with inside(self.root):
            return call_main(tool, *args)

    def found(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH ", "MEDIUM ", "LOW ")))

    def tools(self, tools, *expected):
        output = self.audit({"tools.json": json.dumps({"tools": tools}, indent=1)}, "tools.json")[1]
        self.assertEqual(self.found(output), sorted(expected), output)
        return output

    def code(self, name, text, *expected):
        with self.subTest(name=name, text=text):
            output = self.audit({name: text}, name)[1]
            self.assertEqual(self.found(output), sorted(expected), output)
            return output


WORDS = "Reads the open orders of one customer, newest first, and returns their status. At most 50 for one page."


class Verbs(Base):
    def test_a_changing_tool_that_says_it_only_reads(self):
        """AL-B8: other verbs than delete."""
        for name in ("cancel_order", "refund_payment", "remove_user", "send_email", "publishPost"):
            self.tools([entry(name, annotations={"readOnlyHint": True})], ("HIGH", "wrong-hint"))
        for name in ("create_invoice", "update_customer", "set_status", "clear_cache"):
            self.tools([entry(name, annotations={"readOnlyHint": True})], ("MEDIUM", "wrong-hint"))

    def test_names_that_only_look_like_it(self):
        for name in ("order_list", "get_sent_email", "email_history", "book_search", "list_cancelled_orders", "preview_refund", "check_update"):
            self.tools([entry(name, annotations={"readOnlyHint": True})])
        self.tools([entry("create_preview", "Returns a preview of the page as an image, one for each breakpoint. It does not save anything on the server.", annotations={"readOnlyHint": True})])
        self.tools([entry("cancel_order", annotations={"readOnlyHint": False})])


class Forms(Base):
    """AL-B8: a tool without a description, in every form that the SDKs have."""

    def pair(self, name, code, **swap):
        """`§` stands for the place of the description."""
        self.code(name, code.replace("§", ""), ("HIGH", "no-description"))
        self.code(name, code.replace("§", swap["text"]))

    def test_typescript(self):
        head = 'import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";\nconst server = new McpServer({ name: "a", version: "1" });\n'
        for code in ('server.tool("read_orders", §async () => ({ content: [] }));', 'server.tool("read_orders", §{ page: z.number().describe("Page") }, async (a) => ({ content: [] }));', 'server.tool("read_orders", §handler);'):
            self.pair("a.ts", head + code + "\n", text=f'"{WORDS}", ')
        self.pair("a.ts", head + 'server.registerTool("read_orders", { §inputSchema: { page: z.number().describe("Page") } }, handler);\n', text=f'description: "{WORDS}", ')
        self.pair("a.ts", head + 'server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: [{ name: "read_orders", §inputSchema: { type: "object", properties: {} } }] }));\n', text=f'description: "{WORDS}", ')
        self.pair("a.ts", 'import { FastMCP } from "fastmcp";\nserver.addTool({ name: "read_orders", §parameters: z.object({ page: z.number().describe("Page") }), execute: run });\n', text=f'description: "{WORDS}", ')

    def test_python(self):
        head = "from mcp.server.fastmcp import FastMCP\nmcp = FastMCP('a')\n"
        body = "def read_orders(page: int):\n    §return []\n"
        doc = f'"""{WORDS}"""\n    '
        self.pair("a.py", head + "@mcp.tool()\n" + body, text=doc)
        for call in ("mcp.tool()(read_orders)", "mcp.tool(read_orders)", "mcp.add_tool(read_orders)", "mcp.add_tool(Tool.from_function(read_orders))"):
            self.pair("a.py", head + body + call + "\n", text=doc)
        self.pair("a.py", head + "def read_orders(page: int):\n    return []\nmcp.add_tool(read_orders, name='read_orders'§)\n", text=f", description='{WORDS}'")
        self.pair("a.py", "import mcp.types as types\nx = types.Tool(name='read_orders', §inputSchema={'type': 'object', 'properties': {}})\n", text=f"description='{WORDS}', ")
        self.assertEqual(self.audit({"b.py": head + "mcp.add_tool(orders.find)\nregistry.add_tool(1)\n"}, "b.py")[0], 2)

    def test_go(self):
        official = 'package a\nimport "github.com/modelcontextprotocol/go-sdk/mcp"\ntype In struct {\n\tPage int `json:"page,omitempty" jsonschema:"page number"`\n%s}\nfunc Find(ctx context.Context, req *mcp.CallToolRequest, in In) (*mcp.CallToolResult, any, error) { return nil, nil, nil }\nfunc main() {\n\tmcp.AddTool(server, &mcp.Tool{Name: "read_orders"§}, Find)\n}\n'
        self.pair("a.go", official % "", text=f', Description: "{WORDS}"')
        whole = official.replace("§", f', Description: "{WORDS}"')
        self.code("a.go", whole % '\tAPIKey string `json:"api_key" jsonschema:"key"`\n', ("HIGH", "secret-parameter"))
        self.code("a.go", whole.replace('Name: "read_orders"', 'Name: "cancel_order", Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true}') % "", ("HIGH", "wrong-hint"))
        other = 'package a\nimport "github.com/mark3labs/mcp-go/mcp"\nvar tool = mcp.NewTool("read_orders", §mcp.WithNumber("page", mcp.Required(), mcp.Description("page, from 1")))\n'
        self.pair("a.go", other, text=f'mcp.WithDescription("{WORDS}"), ')
        self.code("a.go", other.replace("§", f'mcp.WithDescription("{WORDS}"), mcp.WithReadOnlyHintAnnotation(true), ').replace("read_orders", "send_email"), ("HIGH", "wrong-hint"))

    def test_rust(self):
        code = '#[derive(Deserialize, JsonSchema)]\nstruct Find {\n    /// Page, from 1\n    page: Option<u32>,\n}\n#[tool_router]\nimpl Server {\n§    async fn read_orders(&self, Parameters(p): Parameters<Find>) -> String { "".into() }\n}\n'
        self.code("a.rs", code.replace("§", "    #[tool]\n"), ("HIGH", "no-description"))
        self.code("a.rs", code.replace("§", "    #[tool(annotations(read_only_hint = true))]\n"), ("HIGH", "no-description"))
        for good in (f'    #[tool(description = "{WORDS}")]\n', f"    /// {WORDS}\n    #[tool]\n", "    #[tool(description = FIND)]\n"):
            self.code("a.rs", code.replace("§", good))
        self.code("a.rs", code.replace("§", f'    #[tool(name = "cancel_order", description = "{WORDS}", annotations(read_only_hint = true))]\n'), ("HIGH", "wrong-hint"))

    def test_a_language_that_is_not_read(self):
        code, output = self.audit({"a.py": "@mcp.tool()\ndef read_orders(page: int):\n    \"\"\"" + WORDS + "\"\"\"\n# fastmcp\n", "Tools.cs": "[McpServerTool]\npublic static string Echo(string a) => a;\n", "Other.cs": "class A {}\n"})
        self.assertEqual(code, 2, output)
        self.assertIn("Tools.cs: defines tools in C#, which is not read", output)


class Lists(Base):
    def test_good_list_is_quiet(self):
        self.tools([entry(properties=CITY), entry("cancel_order", LONG.replace("Returns", "Cancels") + " This cannot be undone.", {"order_id": {"type": "string"}}, ["order_id"], annotations={"destructiveHint": True})])

    def test_names(self):
        self.tools([entry("get.orders", key="input_schema")], ("HIGH", "bad-name"))
        self.tools([entry("orders/get")], ("MEDIUM", "bad-name"))
        self.tools([entry(), entry("get_orders", "Something else entirely about invoices, their lines, and the taxes on each of them.")], ("HIGH", "duplicate-name"))

    def test_descriptions(self):
        self.tools([entry(description=None)], ("HIGH", "no-description"))
        self.tools([entry(description=" ")], ("HIGH", "no-description"))
        self.tools([entry(description="Get the orders.")], ("MEDIUM", "thin-description"))
        self.tools([entry(description="Open orders of one customer")], ("LOW", "thin-description"))
        self.tools([entry(description=LONG * 40)], ("MEDIUM", "long-description"))
        self.tools([entry(description=LONG * 40, key="input_schema")])

    def test_overlap(self):
        self.tools([entry("get_customer_orders"), entry("fetch_customer_order", "Reads what a person bought, one row for each article, with prices and dates of delivery.")], ("MEDIUM", "similar-names"))
        self.tools([entry("get_orders"), entry("find_purchases", LONG)], ("MEDIUM", "same-description"))
        self.tools([entry("get_session"), entry("get_sessions", "Every session of the last month in one table, sorted by start time, with a cursor for the next page.")])
        self.tools([entry("start_job"), entry("stop_job", LONG.replace("Returns", "Halts"), annotations={"destructiveHint": True})])

    def test_parameters(self):
        self.tools([entry(properties={"id": {"type": "string"}})], ("MEDIUM", "undocumented-parameter"))
        self.tools([entry(properties={"id": {"type": "string", "description": "Order number, as in the list"}, "order_id": {"type": "string"}})])
        self.tools([entry(properties={"when": {"description": "a date"}})], ("MEDIUM", "untyped-parameter"))
        self.tools([entry(properties={"when": {"anyOf": [{"type": "string"}]}, "sort": {"enum": ["a"]}})])
        self.tools([entry(properties={"state": {"type": "string", "description": "One of: 'open', 'closed' or 'all'"}})], ("MEDIUM", "enum-in-prose"))
        self.tools([entry(properties={"state": {"type": "string", "enum": ["open", "closed"], "description": "One of: 'open', 'closed'"}, "color": {"type": "string", "description": "A color, for example 'red' or 'blue'"}})])
        self.tools([entry(properties={"api_key": {"type": "string", "description": "Key"}})], ("HIGH", "secret-parameter"))
        self.tools([entry(properties={"password": {"type": "string", "description": "New password"}})], ("MEDIUM", "secret-parameter"))
        self.tools([entry(properties={"page_token": {"type": "string"}, "hide_secret": {"type": "boolean"}})])

    def test_schemas(self):
        self.tools([entry(properties=CITY, required=["town"])], ("HIGH", "required-mismatch"))
        self.tools([{"name": "get_orders", "description": LONG, "inputSchema": {"type": "array"}}], ("HIGH", "schema-not-object"))
        deep = {"type": "string"}
        for _ in range(5):
            deep = {"type": "object", "properties": {"inner_part": deep}}
        self.tools([entry(properties={"outer_part": deep})], ("LOW", "deep-schema"))
        self.tools([entry(properties={"amount": {"type": "integer", "maximum": 5}}, strict=True, key="input_schema")], ("HIGH", "strict-schema"), ("HIGH", "strict-schema"))
        self.tools([entry(properties={"amount": {"type": "integer", "maximum": 5}}, key="input_schema")])

    def test_hints(self):
        gone = LONG.replace("Returns", "Deletes")
        self.tools([entry("delete_order", gone, annotations={"readOnlyHint": True})], ("HIGH", "wrong-hint"))
        self.tools([entry("delete_order", gone, annotations={"destructiveHint": False})], ("MEDIUM", "wrong-hint"))
        self.tools([entry("delete_order", gone, annotations={"destructiveHint": True})])
        self.tools([entry("delete_order", gone, key="input_schema")], ("MEDIUM", "silent-danger"))
        self.tools([entry("delete_order", gone + " This cannot be undone.", key="input_schema")])
        many = [entry("get_a", "Alpha rows with their owner, one page at a time, for the person who asks about money."), entry("read_b", "Beta settings of the machine in the cellar, with units, as the last sensor saw them."),
                entry("delete_c", "Takes the gamma file away for good, with every copy that the backup holds; no way back.")]
        output = self.tools(many, ("MEDIUM", "no-hints"))
        self.assertIn("`readOnlyHint: true` on the 2 that only read, and `destructiveHint: true` on `delete_c`", output)
        many[0]["annotations"] = {"readOnlyHint": True}
        self.tools(many)

    def test_size_and_deferral(self):
        topics = ["apple", "bridge", "candle", "dragon", "engine", "forest", "garden", "hammer", "island", "jungle", "kettle", "ladder"]
        many = [entry(f"do_{t}_{i}", " ".join(f"{t}{c}{i}" for c in "abcdefghijklmnop"), key="input_schema") for i in range(3) for t in topics]
        self.tools(many[:9])
        self.tools(many[:12], ("LOW", "too-many-tools"))
        self.tools(many, ("MEDIUM", "too-many-tools"))
        for item in many:
            item["defer_loading"] = True
        self.tools(many, ("HIGH", "all-deferred"))
        self.assertIn("36 deferred", self.tools([{"type": "tool_search_tool_regex_20251119", "name": "tool_search_tool_regex"}, *many]))

    def test_shapes_of_json(self):
        good, bad = entry(properties=CITY), entry(description=None)
        for text in ([bad], bad, {"jsonrpc": "2.0", "id": 1, "result": {"tools": [bad]}}, {"model": "m", "messages": [], "tools": [bad]}, [{"type": "function", "function": {"name": "x", "parameters": {"type": "object"}}}]):
            code, output = self.audit({"a.json": json.dumps(text)}, "a.json")
            self.assertEqual((code, self.found(output)), (1, [("HIGH", "no-description")]), output)
        with mock.patch("sys.stdin", io.StringIO(json.dumps([good]))):
            self.assertEqual(self.audit({}, "-")[0], 0)


class Python(Base):
    HEAD = "from mcp.server.fastmcp import FastMCP, Context\nfrom typing import Annotated, Literal\nfrom pydantic import BaseModel, Field\nmcp = FastMCP('x')\n"

    def test_fastmcp(self):
        doc = f'    """{LONG}"""\n'
        self.code("s.py", self.HEAD + f"@mcp.tool()\ndef get_orders(customer: str, page: int = 1, ctx: Context = None) -> str:\n{doc}")
        self.code("s.py", self.HEAD + "@mcp.tool()\ndef get_orders(customer: str): return 1\n", ("HIGH", "no-description"))
        self.code("s.py", self.HEAD + f"@mcp.tool()\ndef get_orders(id: str, when):\n{doc}", ("MEDIUM", "undocumented-parameter"), ("MEDIUM", "untyped-parameter"))
        self.code("s.py", self.HEAD + f"@mcp.tool()\ndef get_orders(id: Annotated[str, Field(description='Order number')], state: Literal['a', 'b'] = 'a'):\n{doc}")
        self.code("s.py", self.HEAD + f"@mcp.tool()\ndef get_orders(id: str):\n    \"\"\"{LONG}\n\n    Args:\n        id: the order number\n    \"\"\"\n")
        self.code("s.py", self.HEAD + f"class Login(BaseModel):\n    user_name: str\n    api_key: str\n@mcp.tool(name='sign_in', description='{LONG}')\ndef f(login: Login, client_secret: str): pass\n", ("HIGH", "secret-parameter"))
        self.code("s.py", self.HEAD + f"@mcp.tool(annotations={{'readOnlyHint': True}})\ndef delete_orders(customer: str):\n{doc}", ("HIGH", "wrong-hint"))
        self.code("s.py", self.HEAD + f"@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))\ndef delete_orders(customer: str):\n{doc}", ("HIGH", "wrong-hint"))

    def test_other_ways(self):
        self.code("s.py", "import mcp.types as types\nx = [types.Tool(name='a_b', inputSchema={'type': 'object'})]\n", ("HIGH", "no-description"))
        self.code("s.py", f"TOOLS = [{{'name': 'get.x', 'description': '{LONG}', 'input_schema': {{'type': 'object', 'properties': {{}}}}}}]\n", ("HIGH", "bad-name"))
        self.code("s.py", "from anthropic import beta_tool\n@beta_tool\ndef weather(city: str): return 1\n", ("HIGH", "no-description"))
        self.code("s.py", f"from claude_agent_sdk import tool\n@tool('get_x', '{LONG}', {{'id': str}})\nasync def f(args): pass\n", ("MEDIUM", "undocumented-parameter"))

    def test_not_a_tool(self):
        code, output = self.audit({"s.py": "import click\n@click.tool()\ndef f(id): pass\nd = {'name': 'x', 'description': ''}\n@pytest.tool\ndef g(): pass\n"})
        self.assertEqual((code, self.found(output)), (2, []), output)


class TypeScript(Base):
    HEAD = 'import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";\nimport { z } from "zod";\nconst server = new McpServer({ name: "s" });\n'

    def test_mcp_server(self):
        text = json.dumps(LONG)
        self.code("s.ts", self.HEAD + f'server.registerTool("get_orders", {{ description: {text}, inputSchema: {{ customer: z.string().describe("Number"), page: z.number().optional() }} }}, async (a) => 1);')
        self.code("s.ts", self.HEAD + 'server.registerTool("get_orders", { inputSchema: { customer: z.string() } }, async (a) => 1);', ("HIGH", "no-description"))
        self.code("s.ts", self.HEAD + f'server.tool("get_orders", {text}, {{ id: z.string(), v: z.any() }}, async (a) => 1);', ("MEDIUM", "undocumented-parameter"), ("MEDIUM", "untyped-parameter"))
        self.code("s.ts", self.HEAD + f'const Shape = {{ api_key: z.string().describe("Key") }};\nserver.tool("get_orders", {text}, Shape, async (a) => 1);', ("HIGH", "secret-parameter"))
        self.code("s.ts", self.HEAD + f'server.tool("delete_orders", {text}, {{ customer: z.string() }}, {{ readOnlyHint: true }}, async (a) => 1);', ("HIGH", "wrong-hint"))
        self.code("s.ts", self.HEAD + f'server.tool("get_orders", {text}, {{ state: z.string().describe("one of \\"open\\", \\"closed\\"") }}, handler);', ("MEDIUM", "enum-in-prose"))

    def test_sdk_and_objects(self):
        text = json.dumps(LONG)
        self.code("s.ts", 'import { betaZodTool } from "@anthropic-ai/sdk/helpers/beta/zod";\nconst t = betaZodTool({ name: "get_x", inputSchema: z.object({ city: z.string() }), run: (i) => 1 });', ("HIGH", "no-description"))
        self.code("s.ts", f'export const tools = [{{ name: "get_x", description: {text}, input_schema: {{ type: "object", properties: {{ a_b: {{ type: "string" }} }}, required: ["c_d"] }} }}];', ("HIGH", "required-mismatch"))

    def test_not_a_tool(self):
        code, output = self.audit({"s.ts": 'const r = await mcp.tool("get_orders", { id: "1" });\nserver.registerTool;\nfunction tool(a) {}\ntool("a", "b");\n'})
        self.assertEqual((code, self.found(output)), (2, []), output)


class Whole(Base):
    def test_base(self):
        self.git("init", "-qb", "main")
        head = "from fastmcp import FastMCP\nmcp = FastMCP('x')\n"
        old = head + "@mcp.tool\ndef old_one(a_b: str): return 1\n"
        write(self.root, {"my söurce/s 1.py": old})
        self.git("add", ".")
        self.git("commit", "-qm", "a")
        self.git("switch", "-qc", "feature")
        new = old + "\n\n@mcp.tool\ndef new_one(a_b: str): return 1\n"
        code, output = self.audit({"my söurce/s 1.py": new}, "--base", "main")
        self.assertEqual((code, self.found(output)), (1, [("HIGH", "no-description")]), output)
        self.assertIn("`new_one`", output)
        self.assertEqual(self.audit({}, "--base", "nowhere")[0], 2)

    def test_input(self):
        self.assertEqual(self.audit({"a.txt": "x"})[0], 2)
        self.assertEqual(self.audit({}, "missing.json")[0], 2)
        self.assertEqual(self.audit({"b.json": "{"}, "b.json")[0], 2)
        self.assertEqual(self.audit({"mcp.py": "@mcp.tool(\n"}, "mcp.py")[0], 2)
        (self.root / "mcp.py").unlink()
        code, output = self.audit({"tests/x.json": json.dumps([entry(description=None)]), "ok.json": json.dumps([entry(properties=CITY)])})
        self.assertEqual(code, 0, output)
        self.assertIn("about", output)


if __name__ == "__main__":
    unittest.main()
