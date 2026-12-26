"""Tests for plugins/apei-ai/skills/claude-api-scan: the SDKs other than Python and TypeScript, and the rules with pairs, betas, and prices."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claude_api_scan import OLD, OPUS, PY, QUESTION, Base, js, py, tool  # noqa: E402

HIGH_SAMPLING, HIGH_BUDGET, HIGH_FORCED, HIGH_EFFORT = (("HIGH", rule) for rule in ("sampling-parameter", "budget-tokens", "forced-tool-choice", "effort-level"))

# One request per SDK: %(model)s is the model, and %(more)s is one more parameter.
SDKS = {
    "main.rs": ("""use anthropic_sdk::{Client, types::{MessageCreateParams, Model, MessageParam}};
async fn f(client: Client) {
    let params = MessageCreateParams::builder()
        .model("%(model)s")
        .max_tokens(1024)
        .messages(vec![MessageParam::user("hi")])
        %(more)s
        .build();
    let r = client.messages().create(params).await?;
    println!("{:?}", r.stop_reason);
}
""", ".temperature(0.2)", ".stream(false)"),
    "main.go": ("""package main
import "github.com/anthropics/anthropic-sdk-go"
func f() {
	r, err := client.Messages.New(ctx, anthropic.MessageNewParams{
		Model: "%(model)s",
		MaxTokens: 1024,
		Messages: []anthropic.MessageParam{anthropic.NewUserMessage(anthropic.NewTextBlock("hi"))},
		%(more)s
	})
	fmt.Println(r.StopReason)
}
""", "Temperature: anthropic.Float(0.2),", "Temperature: anthropic.Float(1),"),
    "Main.java": ("""import com.anthropic.models.messages.MessageCreateParams;
class Main { void f() {
    MessageCreateParams params = MessageCreateParams.builder()
        .model("%(model)s")
        .maxTokens(1024L)
        .addUserMessage("hi")
        %(more)s
        .build();
    System.out.println(client.messages().create(params).stopReason());
} }
""", ".temperature(0.2)", ".temperature(1.0)"),
    "Program.cs": ("""using Anthropic;
var r = await client.Messages.Create(new MessageCreateParams
{
    Model = "%(model)s",
    MaxTokens = 1024,
    Messages = [new() { Role = Role.User, Content = "hi" }],
    %(more)s
});
Console.WriteLine(r.StopReason);
""", "Temperature = 0.2,", "Temperature = 1.0,"),
    "main.rb": ("""require "anthropic"
r = anthropic.messages.create(
  model: "%(model)s",
  max_tokens: 1024,
  messages: [{role: "user", content: "hi"}],
  %(more)s
)
puts r.stop_reason
""", "temperature: 0.2", "temperature: 1.0"),
    "main.php": ("""<?php
use Anthropic\\Client;
$r = $client->messages->create(
    maxTokens: 1024,
    messages: [['role' => 'user', 'content' => 'hi']],
    model: '%(model)s',
    %(more)s
);
echo $r->stopReason;
""", "temperature: 0.2,", "temperature: 1.0,"),
    "ask.sh": ("""curl https://api.anthropic.com/v1/messages -H "anthropic-version: 2023-06-01" -d '{
  "model": "%(model)s",
  "max_tokens": 1024,
  %(more)s
  "messages": [{"role": "user", "content": "hi"}]
}'
""", '"temperature": 0.2,', '"temperature": 1,'),
}


class Languages(Base):
    def test_every_sdk_catches_and_stays_quiet(self):
        for name, (code, wrong, right) in SDKS.items():
            self.expect(name, code % {"model": OPUS, "more": wrong}, HIGH_SAMPLING)
            self.expect(name, code % {"model": OPUS, "more": right})
            self.expect(name, code % {"model": OLD, "more": wrong}, *([HIGH_SAMPLING] if name == "main.rs" else []))  # the Rust SDK sends an API version without sampling
            self.expect(name, code % {"model": "claude-3-opus-20240229", "more": right}, ("HIGH", "retired-model"))

    def test_nested_values_of_the_sdks(self):
        for name, more, *expected in (
                ("main.rs", '.thinking(ThinkingConfig::enabled(2000))', HIGH_BUDGET), ("main.rs", '.thinking(ThinkingConfig::adaptive())'),
                ("main.go", 'Thinking: anthropic.ThinkingConfigParamOfEnabled(2000),', ("HIGH", "budget-size"), HIGH_BUDGET), ("main.go", 'OutputConfig: anthropic.OutputConfigParam{Effort: anthropic.OutputConfigEffortHigh},'),
                ("Main.java", '.enabledThinking(500L)', ("HIGH", "budget-size"), HIGH_BUDGET), ("Program.cs", 'ToolChoice = new ToolChoiceAny(),', HIGH_FORCED),
                ("main.rb", 'tool_choice: {type: "tool", name: "x"}', HIGH_FORCED), ("main.php", "thinking: ['type' => 'enabled', 'budget_tokens' => 512],", ("HIGH", "budget-size"), HIGH_BUDGET)):
            found = self.scan({name: SDKS[name][0] % {"model": OPUS, "more": more}}, name)[1]
            with self.subTest(name=name, more=more):
                self.assertTrue(set(self.found(found)) <= set(expected) and bool(expected) == bool(self.found(found)), found)

    def test_rust_without_an_sdk(self):
        body = 'use reqwest;\nasync fn f() {\n    let body = serde_json::json!({\n        "model": "%s",\n        "max_tokens": 1024,\n        "temperature": 0.3,\n        "messages": [{"role": "user", "content": q}]\n    });\n    post("https://api.anthropic.com/v1/messages", body);\n}\n'
        self.expect("a.rs", body % OPUS, HIGH_SAMPLING)
        self.expect("a.rs", body % OLD)
        self.expect("a.rs", body.replace("api.anthropic.com/v1/messages", "openrouter.ai/api/v1/chat/completions") % OPUS)
        unit = "#[cfg(test)]\nmod tests {\n    use super::*;\n    #[test]\n    fn a() {\n        let m = Agent { model: \"claude-sonnet-4-5\".into() };\n    }\n}\n"
        self.expect("a.rs", body % OLD + unit)
        self.expect("a.rs", body % OLD + unit.replace("#[cfg(test)]\n", ""), ("HIGH", "retired-model"))

    def test_a_language_that_is_not_read(self):
        code, output = self.scan({"a.py": "print(1)\n", "Ask.swift": f'let model = "{OPUS}"\n', "b.swift": "let a = 1 // claude\n"})
        self.assertEqual(code, 2, output)
        self.assertIn("Ask.swift: Swift is not read, and this file names a Claude model", output)
        self.assertNotIn("b.swift", output)
        code, output = self.scan({"Ask.swift": "let a = 1\n", "a.go": f'package a\nimport "github.com/anthropics/anthropic-sdk-go"\nvar model = "{OPUS}"\nfunc f(p Options) {{ send(model, p.max_tokens) }}\n'})
        self.assertEqual(code, 2, output)
        self.assertIn("could not be read in this Go file", output)

    def test_long_request_and_first_block_of_an_sdk(self):
        name, (code, _, right) = "main.go", SDKS["main.go"]
        self.expect(name, (code % {"model": OPUS, "more": right}).replace("1024", "64000"), ("HIGH", "long-request"))
        self.expect(name, (code % {"model": OPUS, "more": right}).replace("r.StopReason", "r.StopReason, r.Content[0].Text"), ("MEDIUM", "first-block"))
        self.expect(name, (code % {"model": OLD, "more": right}).replace("r.StopReason", "r.StopReason, r.Content[0].Text"))
        self.expect("Main.java", (SDKS["Main.java"][0] % {"model": OPUS, "more": ""}).replace("1024L", "64000L"))  # this SDK raises its own timeout

    def test_a_beta_header_in_a_comment(self):
        self.expect("a.go", 'package a\n// Requests with skills-2025-10-02 get the old answer of Claude.\nvar model = "claude-opus-5-6"\n')
        self.expect("a.go", 'package a\nvar beta = "skills-2025-10-02" // claude\n', ("MEDIUM", "old-beta-header"))


class Pairs(Base):
    def test_advisor(self):
        text = 'tools=[{{"type": "advisor_20260301", "name": "advisor", "model": "{}"}}], betas=["advisor-tool-2026-03-01"], messages=q'
        self.expect("a.py", py("claude-opus-4-8", text.format("claude-sonnet-4-6")), ("HIGH", "advisor-model"))
        self.expect("a.py", py("claude-haiku-4-5", text.format("claude-opus-4-8")))
        for name, facts in tool.MODELS.items():
            self.assertTrue(set(facts.get("advisors", ())) | set(facts.get("fallbacks", ())) <= set(tool.MODELS) | set(tool.RETIRED), name)

    def test_fallbacks(self):
        beta = 'betas=["server-side-fallback-2026-07-01"], '
        source, allowed = next((m, f["fallbacks"]) for m, f in tool.MODELS.items() if f.get("fallbacks"))
        self.expect("a.py", py(source, f'{beta}fallbacks=[{{"model": "{allowed[0]}"}}], {QUESTION}'))
        self.expect("a.py", py(source, f'{beta}fallbacks=[{{"model": "{OLD}"}}], {QUESTION}'), ("HIGH", "fallback-model"))
        self.expect("a.py", py(source, f'{beta}fallbacks=[{{"model": "{allowed[0]}", "temperature": 1}}], {QUESTION}'), ("HIGH", "fallback-model"))
        self.expect("a.py", py(source, f'{beta}fallbacks="default", {QUESTION}'))
        self.expect("a.py", py(source, f'{beta.replace("07-01", "06-01")}fallbacks="default", {QUESTION}'), ("HIGH", "fallback-model"))


class NewParts(Base):
    def test_async_tools(self):
        running = 'messages=[{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "status": "running"}]}]'
        wait = '{"type": "wait_20261101", "name": "wait"}'
        beta = "".join(f'betas=["{h}"], ' for _, h in [tool.TABLE["beta_values"].get("wait_20261101", (None, None))] if h)
        self.expect("a.py", py(OPUS, f"{beta}tools=[{wait}], {running}"))
        self.expect("a.py", py(OPUS, f"{beta}tools=[], {running}"), ("HIGH", "async-tools"))
        self.expect("a.py", py("claude-opus-4-6", f"{beta}tools=[{wait}], {running}"), ("HIGH", "async-tools"))
        self.expect("a.py", py(OPUS, f"{beta}tools=[{wait}], " + running.replace('"running"', '"done"')), ("HIGH", "async-tools"))
        self.expect("a.py", py(OPUS, f"{beta}tools=[{wait}], " + running.replace('"running"', '"failed", "is_error": True')), ("HIGH", "async-tools"))

    def test_resumable_messages(self):
        on = 'resumption={"type": "enabled"}, ' + QUESTION
        entry = tool.TABLE["beta_fields"].get("resumption")
        on = (f'betas=["{entry[1]}"], ' if entry else "") + on
        self.expect("a.py", py(OPUS, on), ("MEDIUM", "resumable-messages"))
        self.expect("a.py", py(OPUS, on, after="\nprint(r.stop_reason, r.stop_details.resumption)\n"))
        self.expect("a.py", py("claude-opus-4-6", on, after="\nprint(r.stop_reason, r.stop_details.resumption)\n"), ("MEDIUM", "resumable-messages"))

    def test_system_role(self):
        first = 'messages=[{"role": "system", "content": "a"}, {"role": "user", "content": q}]'
        later = 'messages=[{"role": "user", "content": q}, {"role": "system", "content": "a"}]'
        self.expect("a.py", py(OPUS, first), ("HIGH", "system-message"))
        self.expect("a.py", py(OPUS, later))
        self.expect("a.py", py("claude-opus-4-6", later), ("HIGH", "system-message"))

    def test_region_and_budget(self):
        self.expect("a.py", py(OLD, f'inference_geo="us", {QUESTION}'), ("HIGH", "inference-geo"))
        self.expect("a.py", py(OPUS, f'inference_geo="us", {QUESTION}'))
        budget = 'betas=["task-budgets-2026-03-13"], output_config={{"task_budget": {{"type": "tokens", "total": {}}}}}, messages=q'
        self.expect("a.py", py(OPUS, budget.format(5000)), ("HIGH", "task-budget"))
        self.expect("a.py", py(OPUS, budget.format(64000)))

    def test_mcp_connector(self):
        servers = 'betas=["mcp-client-2025-11-20"], mcp_servers=[{"type": "url", "url": "https://example.com/mcp", "name": "a"}], '
        self.expect("a.py", py(OPUS, servers + QUESTION), ("HIGH", "mcp-connector"))
        self.expect("a.py", py(OPUS, servers + 'tools=[{"type": "mcp_toolset", "mcp_server_name": "a"}], ' + QUESTION))
        self.expect("a.py", py(OPUS, servers + "tools=tools, " + QUESTION))

    def test_beta_that_is_missing(self):
        edit = 'context_management={"edits": [{"type": "compact_20260112"}]}, '
        self.expect("a.py", py(OPUS, edit + QUESTION), ("HIGH", "beta-missing"))
        self.expect("a.py", py(OPUS, f'betas=["{tool.TABLE["beta_values"]["compact_20260112"][1]}"], {edit}{QUESTION}'))
        self.expect("a.py", py(OPUS, "extra_headers=HEADERS, " + edit + QUESTION))
        files = {"a.py": py(OPUS, edit + QUESTION), "client.py": f'import anthropic\nHEADERS = {{"anthropic-beta": "{tool.TABLE["beta_values"]["compact_20260112"][1]}"}}\n'}
        self.assertEqual(self.found(self.scan(files)[1]), [])

    def test_cache_minimum(self):
        mark = 'system=[{{"type": "text", "text": "{}", "cache_control": {{"type": "ephemeral"}}}}], messages=q'
        self.expect("a.py", py(OPUS, mark.format("Be brief.")), ("LOW", "cache-minimum"))
        self.expect("a.py", py(OPUS, mark.format("Be brief. " * 400)))

    def test_long_output_in_a_batch(self):
        text = PY + 'def f(q):\n    return client.beta.messages.batches.create({}requests=[{{"custom_id": "1", "params": {{"model": "{}", "max_tokens": 300000, "messages": q}}}}])\n'
        able = next(m for m, f in tool.MODELS.items() if f.get("batch_max_tokens", 0) >= 300_000)
        self.expect("a.py", text.format('betas=["output-300k-2026-03-24"], ', able))
        self.expect("a.py", text.format("", able), ("HIGH", "max-tokens-limit"))
        self.expect("a.py", text.format('betas=["output-300k-2026-03-24"], ', OPUS), ("HIGH", "max-tokens-limit"))


class Schemas(unittest.TestCase):
    def rejected(self, part, strict=True):
        module = sys.modules["strict_schema"]
        return [text for _, _, text, _ in module.problems({"type": "object", "properties": {"a": part}, "required": ["a"], "additionalProperties": False, "$defs": {"d": {"type": "string"}}}, strict)]

    def test_enum_all_of_and_foreign_keywords(self):
        for part in ({"enum": [{"b": 1}, "c"]}, {"allOf": [{"$ref": "#/$defs/d"}, {"description": "x"}]}, {"allOf": [{"type": "string"}, {"type": "integer"}]}, {"anyOf": [{"type": "string"}], "ge": 1}):
            self.assertEqual(len(self.rejected(part)), 1, part)
        for part in ({"enum": ["b", 1, None]}, {"allOf": [{"$ref": "#/$defs/d"}]}, {"allOf": [{"type": "string"}, {"description": "x"}]}, {"allOf": [{"type": "number"}, {"type": "integer"}]}, {"type": "integer", "ge": 1}):
            self.assertEqual(self.rejected(part), [], part)
        self.assertEqual(self.rejected({"anyOf": [{"type": "string"}], "ge": 1}, strict=False), [])


class Money(Base):
    def test_old_price(self):
        price = tool.MODELS[OPUS]["price"]
        row = 'PRICES = {{"{}": {{"input": {}, "output": {}}}}}\n'
        self.expect("a.py", row.format(OPUS, price[0], price[4]))
        self.expect("a.py", row.format(OPUS, price[0] / 1e6, price[4] / 1e6))
        self.expect("a.py", row.format(OPUS, price[0] / 2, price[4] / 2))  # the batch price
        self.expect("a.py", row.format(OPUS, 15.5, 75.5), ("MEDIUM", "old-price"))
        self.expect("a.ts", f'const PRICES = {{ "{OPUS}": {{ inputPerM: 15.5, outputPerM: 75.5 }} }};\n', ("MEDIUM", "old-price"))
        self.expect("a.py", f'LIMITS = {{"{OPUS}": {{"input": 1000000, "output": 128000}}}}\n')

    def test_tokenizer_of_another_provider(self):
        self.expect("a.py", "import tiktoken\n" + py(OPUS, QUESTION), ("LOW", "wrong-tokenizer"))
        self.expect("a.py", "import tiktoken\nx = tiktoken.get_encoding('o200k_base')  # claude\n")

    def test_table_and_pages(self):
        code, output = self.scan({}, "--models")
        self.assertEqual(code, 0)
        self.assertIn(OPUS, output)
        self.assertIn("https://platform.claude.com/docs/", output)
        output = self.scan({"a.py": py(OPUS, f"temperature=0, {QUESTION}")})[1]
        self.assertRegex(output, r"Pages, read on 20\d\d-\d\d-\d\d \(https://platform\.claude\.com/docs/en/\.\.\.\): sampling-parameter: \S+")
        rules = set(tool.TABLE["pages"])
        self.assertTrue({"advisor-model", "fallback-model", "async-tools", "old-price", "beta-missing"} <= rules)

    def test_session_cost_has_the_same_prices(self):
        table = json.loads((Path(tool.__file__).parents[2] / "session-cost/scripts/prices.json").read_text(encoding="utf-8"))
        for name, entry in table["models"].items():
            price = tool.MODELS.get(name, {}).get("price") or tool.TABLE["prices_of_retired_models"].get(name)
            if price:
                self.assertEqual(entry["price"][:5] if isinstance(entry, dict) else entry[:5], price, name)


if __name__ == "__main__":
    unittest.main()
