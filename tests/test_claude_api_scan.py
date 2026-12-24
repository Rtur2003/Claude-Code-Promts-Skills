"""Tests for plugins/apei-ai/skills/claude-api-scan. No network."""

import contextlib
import datetime
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugins" / "apei-ai" / "skills"
SHARED = {p.stem for p in (ROOT / "shared").glob("*.py")}


def load(skill, script):
    """Imports a script of apei-ai by path, with the helper modules of its own folder. The other test files of the pack use it too."""
    folder = SKILLS / skill / "scripts"
    for path in folder.glob("*.py"):
        if path.stem not in SHARED:
            sys.modules.pop(path.stem, None)
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location(f"{skill.replace('-', '_')}_{script}", folder / f"{script}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        while str(folder) in sys.path:
            sys.path.remove(str(folder))


@contextlib.contextmanager
def inside(folder):
    before = Path.cwd()
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(before)


tool = load("claude-api-scan", "scan_api")
OPUS, SONNET, HAIKU, OLD = "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5", "claude-haiku-4-5"
PY = "import anthropic\nclient = anthropic.Anthropic()\n"
JS = 'import Anthropic from "@anthropic-ai/sdk";\nconst client = new Anthropic();\n'
QUESTION = 'messages=[{"role": "user", "content": q}]'
CHECK = "\nprint(r.stop_reason)\n"


def py(model, rest, before="", after=CHECK):
    return f'{PY}{before}def f(q, history):\n    r = client.messages.create(model="{model}", max_tokens=1000, {rest})\n    return r{after}'


def js(model, rest):
    return f'{JS}async function f(q: string) {{\n  const r = await client.messages.create({{ model: "{model}", max_tokens: 1000, {rest} }});\n  return r.stop_reason;\n}}\n'


class Base(TempCase):
    def scan(self, files, *args):
        write(self.root, files)
        with inside(self.root):
            return call_main(tool, *args)

    def found(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH ", "MEDIUM ", "LOW ")))

    def expect(self, name, code, *expected):
        with self.subTest(name=name, code=code):
            output = self.scan({name: code}, name)[1]
            self.assertEqual(self.found(output), sorted(expected), output)


class Parameters(Base):
    def both(self, pairs):
        for model, python, script, *expected in pairs:
            self.expect("app.py", py(model, f"{QUESTION}, {python}"), *expected)
            if script:
                self.expect("app.ts", js(model, 'messages: [{ role: "user", content: q }], ' + script), *expected)

    def test_rejected_by_this_model(self):
        budget, disabled, sampling, forced = (("HIGH", rule) for rule in ("budget-tokens", "thinking-disabled", "sampling-parameter", "forced-tool-choice"))
        self.both((
            (OPUS, 'thinking={"type": "enabled", "budget_tokens": 2000}', 'thinking: { type: "enabled", budget_tokens: 2000 }', budget),
            (OLD, 'thinking={"type": "enabled", "budget_tokens": 800}', None, ("HIGH", "budget-size")), (OLD, 'thinking={"type": "enabled", "budget_tokens": 1000}', None, ("HIGH", "budget-size")),
            (OLD, 'thinking={"type": "adaptive"}', 'thinking: { type: "adaptive" }', ("HIGH", "adaptive-unsupported")),
            (SONNET, 'thinking={"type": "disabled"}', 'thinking: { type: "disabled" }', disabled),
            (HAIKU, 'thinking={"type": "disabled"}, output_config={"effort": "xhigh"}', 'thinking: { type: "disabled" }, output_config: { effort: "xhigh" }', disabled),
            (OPUS, 'thinking={"type": "between_tools"}', 'thinking: { type: "between_tools" }', ("HIGH", "between-tools")),
            (OPUS, "temperature=0.2", "temperature: 0.2", sampling), (SONNET, "top_k=5", "top_k: 5", sampling), (OLD, "temperature=1, top_p=0.9", "temperature: 1, top_p: 0.9", sampling),
            (OPUS, 'tool_choice={"type": "tool", "name": "x"}', 'tool_choice: { type: "any" }', forced),
            (OLD, 'tool_choice={"type": "any"}, thinking={"type": "enabled", "budget_tokens": 1024}', None, ("HIGH", "budget-size"), forced),
            (OLD, 'output_config={"effort": "low"}', 'output_config: { effort: "low" }', ("HIGH", "effort-level")),
            ("claude-opus-4-6", 'output_config={"effort": "xhigh"}', 'output_config: { effort: "xhigh" }', ("HIGH", "effort-level")),
            (OLD, 'speed="fast"', 'speed: "fast"', ("HIGH", "fast-mode")),
            ("claude-sonnet-4-6", 'thinking={"type": "adaptive"}, top_p=0.9', 'thinking: { type: "adaptive" }, top_p: 0.9', sampling),
            (OPUS, 'thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "error"}}', None, ("HIGH", "beta-missing")),
        ))

    def test_right_for_this_model(self):
        self.both((
            (OPUS, 'thinking={"type": "adaptive"}, output_config={"effort": "high"}', 'thinking: { type: "adaptive" }, output_config: { effort: "high" }'),
            (OLD, 'thinking={"type": "enabled", "budget_tokens": 1024}, temperature=1, extra_headers={"anthropic-beta": "interleaved-thinking-2025-05-14"}', None),
            (OLD, "temperature=0.2", "temperature: 0.2"), (OPUS, "temperature=1", "temperature: 1.0"), (OPUS, "top_p=0.99", "top_p: 0.99"), (OPUS, "temperature=None", "temperature: undefined"),
            ("claude-sonnet-5-5", 'thinking={"type": "between_tools"}', 'thinking: { type: "between_tools" }'), (HAIKU, 'thinking={"type": "disabled"}', 'thinking: { type: "disabled" }'),
            ("claude-sonnet-5", 'thinking={"type": "disabled"}, tool_choice={"type": "any"}', None), (HAIKU, 'tool_choice={"type": "any"}', 'tool_choice: { type: "any" }'),
            ("claude-sonnet-4-6", 'thinking={"type": "adaptive"}, top_p=0.95', 'thinking: { type: "adaptive" }, top_p: 1'), ("claude-sonnet-4-6", "top_p=0.5", "top_p: 0.5"),
            (OPUS, 'tool_choice={"type": "auto"}', 'tool_choice: { type: "none" }'), ("claude-opus-5-5", 'speed="fast"', 'speed: "fast"'), (OPUS, "metadata={'temperature': 3}", "metadata: { temperature: 3 }"),
        ))

    def test_model_that_is_not_in_the_file(self):
        self.expect("app.py", f'{PY}def f(q, model):\n    return client.messages.create(model=model, max_tokens=9000, {QUESTION}, thinking={{"type": "enabled", "budget_tokens": 2000}}).stop_reason\n', ("MEDIUM", "budget-tokens"))
        self.expect("app.py", f"{PY}def f(q, model, t):\n    return client.messages.create(model=model, max_tokens=900, {QUESTION}, temperature=t).stop_reason\n")
        self.expect("app.py", f"{PY}def f(q, model, old):\n    extra = {{'temperature': 0}} if old else {{}}\n    return client.messages.create(model=model, max_tokens=900, {QUESTION}, **extra).stop_reason\n")
        self.expect("app.py", f'{PY}def f(q):\n    return client.messages.create(model="deepseek-chat", max_tokens=900, {QUESTION}, temperature=0.3).stop_reason\n')

    def test_the_value_is_followed(self):
        sampling = ("HIGH", "sampling-parameter")
        call = f"client.messages.create(model=MODEL, max_tokens=900, {QUESTION}, temperature=T).stop_reason"
        self.expect("app.py", f'import os\n{PY}MODEL = os.getenv("M", "{OPUS}")\nT = 0.2\ndef f(q):\n    return {call}\n', sampling)
        self.expect("app.py", f'{PY}class A:\n    def __init__(self, model="{OPUS}"):\n        self.model = model\n    def f(self, q):\n        return client.messages.create(model=self.model, max_tokens=900, {QUESTION}, top_k=3).stop_reason\n', sampling)
        self.expect("app.py", f'{PY}def f(q):\n    kwargs = {{"model": "{OPUS}", "max_tokens": 900, "messages": q}}\n    kwargs["temperature"] = 0\n    return client.messages.create(**kwargs).stop_reason\n', sampling)
        self.expect("app.py", f'{PY}def f(q, old):\n    kwargs = {{"model": "{OPUS}", "max_tokens": 900, "messages": q}}\n    if old:\n        kwargs["temperature"] = 0\n    return client.messages.create(**kwargs).stop_reason\n', ("MEDIUM", "sampling-parameter"))
        self.expect("app.ts", f'{JS}const MODELS = {{ big: "{OPUS}" }} as const;\nconst base = {{ temperature: 0.1 }};\nexport class A {{\n  private model = MODELS.big;\n  f(q: any) {{ return client.messages.create({{ ...base, model: this.model, max_tokens: 5, messages: q }}); }}\n}}\n// stop_reason\n', sampling)
        self.assertIn("claude-opus-5-6", self.scan({"config.py": f'MODEL = "{OPUS}"\n', "app.py": f"from config import MODEL\nT = 0\n{PY}def f(q):\n    return {call}\n"})[1])

    def test_sdk_versions_without_sampling(self):
        code = py(OLD, f"{QUESTION}, temperature=0.2")
        self.assertEqual(self.found(self.scan({"requirements.txt": "anthropic==2.1.0\n", "a.py": code})[1]), [("HIGH", "sampling-parameter")])
        self.assertEqual(self.found(self.scan({"requirements.txt": "anthropic>=1.4\n", "a.py": code})[1]), [])


class History(Base):
    def test_prefill(self):
        rest = 'messages=[{"role": "user", "content": q}, {"role": "assistant", "content": "{"}]'
        self.expect("app.py", py(OPUS, rest), ("HIGH", "prefill"))
        self.expect("app.py", py(OLD, rest))
        self.expect("app.ts", js(SONNET, 'messages: [{ role: "user", content: q }, { role: "assistant", content: "{" }]'), ("HIGH", "prefill"))
        self.expect("app.py", py(OPUS, 'messages=[{"role": "assistant", "content": "a"}, {"role": "user", "content": q}]'))
        self.expect("app.py", py(OPUS, 'messages=[*history, {"role": "assistant", "content": paused.content}]'))

    def test_trimming_and_dropped_thinking(self):
        loop = '    while True:\n        history = history[-20:]\n        r = client.messages.create(model="{}", max_tokens=900, messages=history)\n        history.append({{"role": "assistant", "content": {}}})\n        if r.stop_reason != "tool_use": return\n'
        head = PY + "def f(history):\n"
        self.expect("app.py", head + loop.format(OPUS, "r.content"), ("MEDIUM", "history-trimming"))
        self.expect("app.py", head + loop.format("claude-opus-5", "r.content"))
        self.expect("app.py", head + loop.format(OPUS, "text_of(r)"))
        keep = '[b for b in r.content if b.type != "thinking"]'
        self.expect("app.py", head + loop.format(OPUS, keep).replace("        history = history[-20:]\n", "") + "# tool_result\n", ("MEDIUM", "dropped-thinking"))

    def test_volatile_prefix(self):
        block = 'system=[{{"type": "text", "text": f"Time: {{{}}}", "cache_control": {{"type": "ephemeral"}}}}], messages=q'
        self.expect("app.py", py(OPUS, block.format("datetime.now().isoformat()")), ("MEDIUM", "volatile-prefix"))
        self.expect("app.py", py(OPUS, block.format("datetime.now().date()")))
        self.expect("app.py", py(OPUS, block.format("name")))
        self.expect("app.py", py(OPUS, 'system=f"Time: {time.time()}", ' + QUESTION))
        self.expect("app.py", py(OPUS, block.format("STARTED"), before="STARTED = time.time()\n"))
        self.expect("app.ts", js(OPUS, 'system: [{ type: "text", text: `Now ${new Date().toISOString()}`, cache_control: { type: "ephemeral" } }], messages: q'), ("MEDIUM", "volatile-prefix"))

    def test_five_cache_markers(self):
        mark = '{"type": "text", "text": q, "cache_control": {"type": "ephemeral"}}'
        self.expect("app.py", py(OPUS, f"system=[{', '.join([mark] * 5)}], {QUESTION}"), ("HIGH", "cache-breakpoints"))
        self.expect("app.py", py(OPUS, f"system=[{', '.join([mark] * 4)}], {QUESTION}"))


class Answers(Base):
    def test_first_block(self):
        use = "\ndef g(q):\n    r = client.messages.create(model={}, max_tokens=900, messages=q{})\n    return r.stop_reason, r.content[0].text\n"
        self.expect("app.py", PY + use.format(f'"{OPUS}"', ""), ("HIGH", "first-block"))
        self.expect("app.py", PY + use.format(f'"{OLD}"', ""))
        self.expect("app.py", PY + use.format(f'"{HAIKU}"', ', thinking={"type": "disabled"}'))
        self.expect("app.py", PY + use.format("pick()", ""), ("MEDIUM", "first-block"))
        self.expect("app.ts", js(OPUS, "messages: q").replace("return r.stop_reason", 'return r.stop_reason && r.content[0].type === "text" ? r.content[0].text : ""'), ("HIGH", "first-block"))
        self.expect("app.py", PY + "result = session.call_tool('x')\nprint(result.content[0].text)\n")

    def test_stop_reason(self):
        self.expect("app.py", f'{PY}def f(q):\n    r = client.messages.create(model="{OPUS}", max_tokens=900, {QUESTION})\n    return json.loads(text(r.content))\n', ("MEDIUM", "unchecked-stop-reason"))
        self.expect("app.py", f'{PY}def f(q):\n    r = client.messages.create(model="{OPUS}", max_tokens=900, {QUESTION})\n    return text(r.content)\n', ("LOW", "unchecked-stop-reason"))

    def test_long_request(self):
        self.expect("app.py", py(OPUS, QUESTION).replace("max_tokens=1000", "max_tokens=64000"), ("HIGH", "long-request"))
        self.expect("app.py", py(OPUS, QUESTION + ", stream=True").replace("max_tokens=1000", "max_tokens=64000"))
        self.expect("app.py", py(OPUS, QUESTION + ", timeout=900").replace("max_tokens=1000", "max_tokens=64000"))
        self.expect("app.py", py(OPUS, QUESTION).replace("max_tokens=1000", "max_tokens=20000"))
        self.expect("app.py", py(OLD, QUESTION + ", stream=True").replace("max_tokens=1000", "max_tokens=128000"), ("HIGH", "max-tokens-limit"))

    def test_reasoning_in_the_answer(self):
        self.expect("app.py", py(OPUS, 'system="Write your steps inside <thinking> tags first.", ' + QUESTION), ("MEDIUM", "asks-for-reasoning"))
        self.expect("app.py", py(OLD, 'system="Write your steps inside <thinking> tags first.", ' + QUESTION))
        self.expect("app.py", py(OPUS, 'system="Write the result in <answer> tags.", ' + QUESTION))


class Tools(Base):
    def test_strict_schema(self):
        tool_text = 'tools=[{{"name": "a", {}"input_schema": {{"type": "object", "properties": {{"n": {}}}, "required": ["n"]{}}}}}], messages=q'
        closed, strict = ', "additionalProperties": False', '"strict": True, '
        self.expect("app.py", py(OPUS, tool_text.format(strict, '{"type": "integer", "minimum": 1}', closed)), ("HIGH", "strict-schema"))
        self.expect("app.py", py(OPUS, tool_text.format(strict, '{"type": "integer"}', "")), ("HIGH", "strict-schema"))
        self.expect("app.py", py(OPUS, tool_text.format(strict, '{"type": "string", "nullable": True}', closed)), ("HIGH", "strict-schema"))
        self.expect("app.py", py("claude-opus-5-5", tool_text.format(strict, '{"type": "string", "nullable": True}', closed)))
        self.expect("app.py", py(OPUS, tool_text.format(strict, '{"type": "string", "enum": ["a"]}', closed)))
        self.expect("app.py", py(OPUS, tool_text.format("", '{"type": "integer", "minimum": 1}', "")))
        self.expect("app.py", py(OPUS, 'output_config={"format": {"type": "json_schema", "schema": {"type": "array", "items": {"oneOf": []}}}}, ' + QUESTION), ("HIGH", "strict-schema"))
        self.expect("app.py", py(OPUS, 'output_format={"type": "json_schema", "schema": {"type": "string"}}, ' + QUESTION), ("HIGH", "output-format"))
        self.expect("app.py", py(OPUS, "output_format=Answer, " + QUESTION).replace(".create(", ".parse("))

    def test_tool_entries(self):
        def entry(model, text, *expected):
            beta = 'betas=["computer-use-2025-11-24"], ' if "computer_2025" in text else ""
            self.expect("app.py", py(model, f"tools=[{text}], {beta}{QUESTION}"), *expected)
        entry(OPUS, '{"type": "computer_20251124", "name": "computer"}', ("HIGH", "computer-tool-version"))
        entry("claude-opus-5", '{"type": "computer_20251124", "name": "computer"}')
        entry("global.anthropic.claude-opus-5-5", '{"type": "computer_20251124", "name": "computer"}')
        entry(OPUS, '{"type": "computer_toolset_20260801", "name": "computer"}', ("HIGH", "toolset-field"))
        entry(OPUS, '{"type": "computer_toolset_20260801"}, {"type": "text_editor_20250728", "name": "str_replace_based_edit_tool"}')
        entry(OPUS, '{"name": "a", "input_schema": s, "defer_loading": True}', ("HIGH", "deferred-tools"))
        entry(OPUS, '{"type": "tool_search_tool_bm25_20251119", "name": "t"}, {"name": "a", "input_schema": s, "defer_loading": True}')
        entry(OPUS, '{"name": "b"}, {"name": "a", "defer_loading": True, "cache_control": {"type": "ephemeral"}}', ("HIGH", "deferred-tools"))

    def test_batches(self):
        text = PY + 'def f(q):\n    return client.messages.batches.create(requests=[{{"custom_id": "1", "params": {{"model": "' + OPUS + '", "max_tokens": 50000, "messages": q{}}}}}])\n'
        self.expect("app.py", text.format(', "stream": True'), ("HIGH", "batch-parameter"))
        self.expect("app.py", text.format(""))


class ModelIds(Base):
    def test_ids_in_use(self):
        retired, medium = ("HIGH", "retired-model"), ("MEDIUM", "retired-model")
        for name, code, *expected in (
                ("a.py", 'MODEL = "claude-3-opus-20240229"', retired), ("a.ts", 'export const DEFAULT_MODEL = process.env.X ?? "claude-3-5-sonnet-latest";', retired), ("a.json", '{"model": "claude-sonnet-4-5"}', retired),
                ("a.yaml", "llm:\n  model: claude-sonnet-4-20250514  # old\n", retired), (".env.example", "ANTHROPIC_MODEL=claude-3-haiku-20240307\n", retired), ("a.toml", 'model_name = "claude-2.1"\n', retired),
                ("a.py", 'def ask(q, model="claude-instant-1.2"): pass', retired), ("a.py", 'MODEL = "us.anthropic.claude-3-5-sonnet-20241022-v2:0"', medium), ("a.py", 'MODEL = "claude-sonnet-4-5@20250929"', medium),
                ("a.py", 'MODEL = "claude-opus-4-5-20251101"', ("MEDIUM", "deprecated-model")), ("a.py", 'MODEL = "claude-opus-5-6-20261221"', ("MEDIUM", "no-such-model")), ("a.py", py("claude-opus-5-6-20261221", QUESTION), ("HIGH", "no-such-model")),
                ("a.py", py("claude-opus-5.6", QUESTION), ("HIGH", "no-such-model")), ("a.py", py("claude-opus-7", QUESTION), ("MEDIUM", "unknown-model"))):
            self.expect(name, code, *expected)

    def test_ids_that_are_only_mentioned(self):
        for name, code in (("a.py", 'PRICES = {"claude-3-opus-20240229": 15}'), ("a.py", 'if model == "claude-3-opus-20240229": raise ValueError'), ("a.py", 'RETIRED_MODELS = ["claude-2.1"]'), ("a.py", '# model = "claude-2.1"\nx = 1'),
                           ("a.ts", 'type M = "claude-3-opus-20240229" | "claude-opus-5-6";'), ("a.json", '{"claude-2.1": {"input": 8}}'), ("a.py", f'MODEL = "{OPUS}"'), ("a.py", 'MODEL = "claude-haiku-4-5-20251001"'),
                           ("a.py", 'MODEL = "us.anthropic.claude-opus-5-6"'), ("a.yaml", "model: gpt-5\n"), ("a.py", 'PATH = "claude-3-notes/model.md"')):
            self.expect(name, code)

    def test_a_list_of_models_is_one_finding(self):
        entries = ", ".join(f'{{ model: "{m}" }}' for m in ("claude-3-opus-20240229", "claude-2.1", "claude-sonnet-4-0", OPUS))
        self.expect("a.ts", f"export const all = [{entries}];", ("MEDIUM", "retired-model"))

    def test_betas(self):
        self.expect("a.py", py(OPUS, QUESTION + ', extra_headers={"anthropic-beta": "prompt-caching-2024-07-31"}'), ("LOW", "old-beta-header"))
        self.expect("a.py", py(OPUS, QUESTION + ', extra_headers={"anthropic-beta": "files-api-2025-04-14"}'), ("MEDIUM", "old-beta-header"))
        self.expect("a.py", py(OPUS, QUESTION + ', extra_headers={"anthropic-beta": "context-management-2025-06-27"}'))

    def test_the_date_decides(self):
        real, tool.today = tool.today, lambda: datetime.date(2027, 6, 1)
        self.addCleanup(setattr, tool, "today", real)
        output = self.scan({"a.py": 'MODEL = "claude-opus-4-5"\n'})[1]
        self.assertIn("HIGH   a.py:1  [retired-model]", output)
        self.assertIn("The model table is", output)
        for days, check in ((90, self.assertNotIn), (91, self.assertIn)):
            tool.today = lambda: datetime.date.fromisoformat(tool.TABLE["checked_on"]) + datetime.timedelta(days=days)
            check("The model table is", self.scan({"a.py": f'MODEL = "{OPUS}"\n'})[1])

    def test_the_table(self):
        for name, facts in tool.MODELS.items():
            self.assertEqual(set(facts) - set(tool.TABLE["fields"]) - {"between_tools"}, set(), name)
        for name, (date, _) in tool.RETIRED.items():
            datetime.date.fromisoformat(date)
            self.assertTrue(tool.is_model(name))
        self.assertTrue(all(source.startswith("https://platform.claude.com/docs/") for source in tool.TABLE["sources"]))


class Whole(Base):
    def test_other_providers_stay_quiet(self):
        self.expect("a.py", "from openai import OpenAI\nc = OpenAI()\nr = c.chat.completions.create(model='gpt-5', temperature=0.2, top_p=0.5, tool_choice='required', messages=[{'role': 'assistant', 'content': 'x'}])\n# better than claude\n")
        self.expect("a.py", "# claude helped\nfrom twilio.rest import Client\nClient().messages.create(body='x', from_='1', to='2')\n")
        self.expect("a.py", "from openai import OpenAI\nOpenAI().beta.threads.messages.create(thread_id='x', role='user', content='claude')\n")
        self.expect("a.py", "import anthropic\nhits = index.query(top_k=5)\nsensor = {'temperature': 20}\n")

    def test_raw_requests(self):
        body = '{ model: "%s", max_tokens: 10, temperature: 0.3, messages: [] }' % OPUS
        self.expect("a.js", f'fetch("https://api.anthropic.com/v1/messages", {{ method: "POST", body: JSON.stringify({body}) }}); // stop_reason', ("HIGH", "sampling-parameter"))
        self.expect("a.py", 'body = {"anthropic_version": "bedrock-2023-05-31", "max_tokens": 10, "messages": [], "thinking": {"type": "enabled", "budget_tokens": 1024}}\nruntime.invoke_model(modelId=m, body=body)\n', ("HIGH", "budget-size"), ("MEDIUM", "budget-tokens"))
        self.expect("request.json", json.dumps({"model": OPUS, "max_tokens": 10, "top_k": 4, "messages": []}, indent=2), ("HIGH", "sampling-parameter"))
        self.expect("a.py", f'body = {{"model": "anthropic/{OPUS}", "max_tokens": 10, "temperature": 0.3, "messages": []}}\npost("https://openrouter.ai/api/v1/chat/completions", body)\n')

        for version, expected in (("2026-10-21", [("HIGH", "sampling-parameter")]), ("2023-06-01", [])):  # the old model still takes it in the old version
            request = f'curl https://api.anthropic.com/v1/messages -H "anthropic-version: {version}" -d \'{{"model": "{OLD}", "max_tokens": 10, "temperature": 0.3, "messages": []}}\'\n'
            self.expect("a.sh", request, *expected)

    def test_langchain(self):
        self.expect("a.py", f'from langchain_anthropic import ChatAnthropic\nllm = ChatAnthropic(model="{OPUS}", temperature=0)\n', ("MEDIUM", "sampling-parameter"))
        self.expect("a.py", f'from langchain_anthropic import ChatAnthropic\nllm = ChatAnthropic(model="{OLD}", temperature=0)\n')

    def test_notebook(self):
        cells = [{"cell_type": "markdown", "source": ["temperature"]}, {"cell_type": "code", "source": ["%pip install anthropic\n", "import anthropic"]}, {"cell_type": "code", "source": ["%%bash\n", "ls ("]},
                 {"cell_type": "code", "source": ["c = anthropic.Anthropic()\n", f'r = c.messages.create(model="{OPUS}",\n', "  temperature=0.4, max_tokens=5, messages=[])\n", "r.stop_reason"]}]
        text = json.dumps({"cells": cells}, indent=1)
        line = next(n for n, row in enumerate(text.splitlines(), 1) if "0.4" in row)
        self.assertIn(f"HIGH   a.ipynb:{line}  [sampling-parameter]", self.scan({"a.ipynb": text})[1])

    def test_repeats_allow_and_tests(self):
        call = f'client.messages.create(model="{OPUS}", max_tokens=5, {QUESTION}, temperature=0)\n'
        code, output = self.scan({"a.py": f"{PY}q = 1\n{call}{call}{call}# stop_reason\n", "tests/test_a.py": f"{PY}{call}"})
        self.assertEqual((code, self.found(output)), (1, [("HIGH", "sampling-parameter")]))
        self.assertIn("Also on lines 5, 6.", output)
        self.assertIn("1 test, fixture, and build file(s) were left out", output)
        code, output = self.scan({"a.py": f"{PY}q = 1\n# apei-allow: shows the error on purpose\n{call}# stop_reason\n"})
        self.assertEqual(code, 0, output)
        self.assertIn("1 allowed", output)

    def test_never_shows_a_key(self):
        key = "sk-" + "ant-" + "a" * 30
        output = self.scan({"a.py": f'import anthropic\nr = anthropic.Anthropic(api_key="{key}").messages.create(model="{OPUS}", max_tokens=5, messages=[], temperature=0, api_key="{key}")\nr.stop_reason\n'})[1]
        self.assertIn("sampling-parameter", output)
        self.assertNotIn(key, output)

    def test_base(self):
        self.git("init", "-qb", "main")
        old = f'{PY}MODEL = "claude-haiku-4-5"\ndef f(q):\n    return client.messages.create(model=MODEL, max_tokens=5, {QUESTION}, temperature=0).stop_reason\n'
        write(self.root, {"my app/ü.py": old, "b.py": 'MODEL = "claude-2.1"\n'})
        self.git("add", ".")
        self.git("commit", "-qm", "a")
        self.git("switch", "-qc", "feature")
        code, output = self.scan({"my app/ü.py": old.replace("claude-haiku-4-5", OPUS)}, "--base", "main")
        self.assertEqual((code, self.found(output)), (1, [("HIGH", "sampling-parameter")]), output)
        self.assertIn("my app/ü.py:5", output)
        self.assertEqual(self.scan({"my app/ü.py": old + "x = 1\n"}, "--base", "main")[0], 0)
        self.assertEqual(self.scan({}, "--base", "nowhere")[0], 2)
        report = json.loads(self.scan({"my app/ü.py": old.replace("claude-haiku-4-5", OPUS)}, "--base", "main", "--format", "json", "--exclude", "^b")[1])
        self.assertEqual((report["tool"], report["exit_code"]), ("claude-api-scan", 1))

    def test_input(self):
        self.assertEqual(self.scan({"readme.txt": "claude"})[0], 2)
        self.assertEqual(self.scan({}, "missing.py")[0], 2)
        code, output = self.scan({"a.py": "import anthropic\ndef broken(:\n"})
        self.assertEqual(code, 2)
        self.assertIn("a.py: cannot be parsed (line 2)", output)
        self.assertEqual(self.scan({"a.py": "print(1)\n"})[0], 0)


if __name__ == "__main__":
    unittest.main()
