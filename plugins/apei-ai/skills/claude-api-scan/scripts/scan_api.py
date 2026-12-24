#!/usr/bin/env python3
"""Finds Claude API calls that fail or change their behaviour on current models.

    scan_api.py                     the project
    scan_api.py src/ app.py         these folders and files
    scan_api.py --base main         only what this branch added or changed (a changed model line counts for the whole call)

    scan_api.py --models        the table of models: prices, limits, dates

Reads Python, notebooks, JavaScript, TypeScript, Rust, Go, Java, Kotlin, C#, Ruby, PHP, JSON, YAML, TOML, and .env files,
and the JSON that shell scripts send. A file in another language that names a Claude model counts as not checked.
A parameter is only wrong for the models that reject it, so the model is looked up in models.json next to this script.
No network, no API call.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = something could not be checked.
"""

import argparse
import ast
import datetime
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import strict_schema  # noqa: E402
import price_rules  # noqa: E402
from code_values import MODEL_KEY, ONCE, Val, plain, read_js, read_python  # noqa: E402
from feature_rules import TABLE, Features, betas_in  # noqa: E402
from sdk_values import LANGUAGES, SHELL, read_source, shell_bodies  # noqa: E402

MODELS, RETIRED = TABLE["models"], TABLE["retirements"]
CODE = {".py": "python", ".ipynb": "python", **dict.fromkeys((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".astro"), "js")}
OTHERS = {".swift": "Swift", ".scala": "Scala", ".dart": "Dart", ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++", ".hpp": "C++", ".m": "Objective-C", ".mm": "Objective-C", ".ex": "Elixir", ".exs": "Elixir", ".erl": "Erlang", ".clj": "Clojure", ".cljs": "Clojure",
          ".hs": "Haskell", ".lua": "Lua", ".r": "R", ".jl": "Julia", ".zig": "Zig", ".nim": "Nim", ".ml": "OCaml", ".fs": "F#", ".vb": "Visual Basic", ".pl": "Perl", ".groovy": "Groovy", ".gd": "GDScript", ".cr": "Crystal", ".ps1": "PowerShell", ".fish": "Fish", ".gleam": "Gleam", ".v": "V", ".d": "D"}
CONFIG = {".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".properties"}
LEFT_OUT = re.compile(r"(?:^|/)(?:tests?|__tests__|specs?|testdata|test_data|test_?(?:utils?|helpers?|support)|[\w.-]*fixtures?|__fixtures__|[\w.-]*smoke[\w.-]*|__mocks__|mocks?|__snapshots__|cassettes|recordings|e2e|[\w.-]*\.tests?|node_modules|vendor|third_party|dist|build|site-packages)/|"
                      r"[._-](?:test|tests|vitest|spec|stories|mock|e2e|smoke|d)\.\w+$|(?:^|/)(?:test_[^/]*|conftest)\.py$|_test\.\w+$|(?:^|/)tests?\.rs$|\.min\.js$|-lock\.\w+$|\.lock$", re.I)
GATE = re.compile(r"anthropic|claude", re.I)
ID = re.compile(r"claude-(?:instant|\d|opus|sonnet|haiku|fable|mythos)[\w.@:\[\]-]*", re.I)
ANTHROPIC = re.compile(r"\b(?:use anthropic\b|anthropic-sdk-go|com\.anthropic\.|using Anthropic\b|Anthropic\\\\|Anthropic::|require [\"']anthropic|import anthropic|from anthropic|@anthropic-ai/(?:sdk|bedrock-sdk|vertex-sdk|foundry-sdk|aws-sdk)|langchain_anthropic|@langchain/anthropic|api\.anthropic\.com|anthropic[_-]version|AsyncAnthropic|AnthropicBedrock|AnthropicVertex)\b")
NEEDED = re.compile(r"claude-(?:instant|\d|opus|sonnet|haiku|fable|mythos)|anthropic\.com|anthropic[_-](?:version|beta)|messages\.(?:create|stream|parse|batches)|max_tokens", re.I)
NEW_VERSION = re.compile(r"anthropic[_-]version[\"']?\s*[:=,]\s*[\"']?2026-10-21", re.I)
CALL = re.compile(r"(?:^|[.)])messages\.(?:with_raw_response\.|with_streaming_response\.)?(create|stream|parse|count_tokens|countTokens|tool_runner|toolRunner)$")
BATCH = re.compile(r"(?:^|\.)messages\.batches\.create$")
TYPED = re.compile(r"(?:^|\.)MessageCreateParams(?:NonStreaming|Streaming)?$")
WRAPPER = re.compile(r"^(?:\w+\.)*ChatAnthropic(?:Messages|Vertex)?$")
REQUEST_KEYS = {"model", "max_tokens", "messages"}
MODEL_NAME = re.compile(MODEL_KEY, re.I)
TIME = re.compile(r"\bnow\s*\(|\butcnow\b|\btime\s*\.\s*time\b|\buuid|random|new Date|Date\s*\.\s*now|\btoday\s*\(|\bnanoid\b|\btime_ns\b", re.I)
WHOLE_DAY = re.compile(r"\.\s*date\s*\(\s*\)|\btoday\s*\(\s*\)|%Y[-/. ]?%m[-/. ]?%d\s*[\"']?\s*\)|toDateString|toLocaleDateString|slice\s*\(\s*0\s*,\s*10|split\s*\(\s*[\"']?T|%B|%A|\.\s*year\b|getFullYear|random\.(?:choice|sample)")
REASONING = re.compile(r"(?:in|inside|within|between|use|using|wrap\w*|put|write|start\w*|begin\w*|output|add|provide|enclose\w*)\b[^.\n]{0,60}<(thinking|reasoning|scratchpad|chain_of_thought|inner_monologue)>", re.I)
KEEPS_BLOCKS = re.compile(r"role[\"']?\s*[:=]\s*[\"']assistant[\"']\s*,\s*[\"']?content[\"']?\s*[:=]\s*[\w.\[\]]+\.content\b(?!\s*[\[.?])")
CUT = re.compile(r"\b(messages|history|conversation|conversation_history)\s*(?:=\s*\1\s*(?:\[\s*-\s*\w+\s*:\s*\]|\.slice\(\s*-)|\.pop\(\s*0\s*\)|\.shift\(\)|\.splice\(\s*[01]\s*,)")
DROPS_THINKING = re.compile(r"role[\"']?\s*:\s*[\"']assistant[\"']\s*,\s*[\"']?content[\"']?\s*:\s*(?:\[[^\[\]]{0,160}\.content\s+if\s+\w+\.type\s*(?:!=\s*[\"']thinking|==\s*[\"']tool_use)|[\w.]+\.content\.filter\([^)]{0,40}\)?\s*=>\s*\w+\.type\s*(?:!==?\s*[\"']thinking|===?\s*[\"']tool_use))")
COMMENT = re.compile(r"\s*(?://|#|\*|/\*|<!--)")
SECRET = re.compile(r"((?:key|secret|token|password|authorization)\w*[\"']?\s*[:=]\s*)[\"'][^\"']+[\"']|\bsk-[\w-]{6,}", re.I)
LANGUAGE = {"python": "Python", "js": "TypeScript", "go": "Go", "ruby": "Ruby", "rust": "Rust", "java": "Java", "kotlin": "Java", "csharp": "C#", "php": "PHP"}
QUOTED_ID = re.compile(r"""["'`](?:[\w.:/-]*[/.:])?claude-(?:instant|\d|opus|sonnet|haiku|fable|mythos)[\w.@:\[\]-]*["'`]""", re.I)
FIRST_BLOCK = re.compile(r"\b(?!params|request|req\b)\w+(?:\(\))?(?:\.|->)[Cc]ontent(?:\(\))?(?:\[0\]|\.get\(0\)|\.first\b(?:\(\))?|\.First\(\))(?:\.unwrap\(\))?(?:\.|->|\[[\"':])\s*(?:text|Text|[aA]sText)\b")


def today():
    return datetime.date.today()


# ---------------------------------------------------------------- models

class Model:
    """One model ID as written: its base ID, the platform that the spelling belongs to, and what the table says."""

    def __init__(self, text):
        self.text, name, self.platform = text, text.strip(), ""
        if match := re.search(r"(?:^|[/:.])(?:[a-z-]+\.)?anthropic\.(?=claude-)", name):
            self.platform, name = "bedrock", name[match.end():]
        elif match := re.match(r"(?:[\w.-]+/)+(?=claude-)", name):
            self.platform, name = "gateway", name[match.end():]
        if "@" in name:
            self.platform, name = self.platform or "vertex", name.split("@")[0]
        name = re.sub(r"\[1m\]$|:(?:thinking|beta|extended|online)$", "", name.lower())
        if re.search(r"-v\d+(?::\d+(?::\d+k)?)?$", name) and not re.fullmatch(r"claude-(?:v\d|instant-v\d)(?::\d+)?", name):
            self.platform, name = self.platform or "bedrock", re.sub(r"-v\d+(?::\d+(?::\d+k)?)?$", "", name)
        self.name = name
        dated = re.search(r"-(20\d{6}|latest)$", name)
        self.date, base = dated.group(1) if dated else "", name[:dated.start()] if dated else name
        base = re.sub(r"^claude-(instant)\b.*|^claude-v?([12])(?:[.:].*)?$", lambda m: f"claude-{m.group(1) or m.group(2)}", base)
        self.dotted = bool(re.search(r"\d\.\d", base))
        self.base = re.sub(r"(?<=\d)\.(?=\d)", "-", base)
        self.undated = not self.date and bool(re.fullmatch(r"claude-(?:(?:opus|sonnet)-4|3-.*)", self.base))  # Copilot and others write IDs this way
        self.facts = MODELS.get(self.base)
        self.fast_deployment = self.base.endswith("-fast")

    @property
    def known(self):
        return self.facts is not None

    @property
    def retires(self):
        return RETIRED.get(self.base)

    def is_retired(self):
        return bool(self.retires) and datetime.date.fromisoformat(self.retires[0]) <= today()


def is_model(text):
    """The whole string is a Claude model ID, with the prefixes that clouds and gateways add."""
    match = isinstance(text, str) and len(text) < 160 and ID.search(text)
    return bool(match) and match.end() == len(text.strip()) and re.fullmatch(r"(?:[\w.:/-]*[/.:])?", text.strip()[:match.start()]) is not None


# ---------------------------------------------------------------- requests

class Request:
    """The parameters of one Messages request, wherever they were written."""

    def __init__(self, params, line, kind, end=0, streaming=False, target="", owner=None, sdk="", bedrock=False, note=""):
        self.params, self.line, self.end, self.kind, self.streaming = params, line, end or line, kind, streaming
        self.target, self.owner, self.sdk, self.bedrock, self.note = target, owner, sdk, bedrock, note
        self.models, self.foreign, self.unknown = [], False, True
        self.model_lines = set()
        value = params.get("model") or params.get("model_name") or params.get("modelName") or params.get("modelId")
        if value is not None:
            for option in value.options():
                if option.kind == "str" and is_model(option.value):
                    self.models.append(Model(option.value))
                    self.model_lines.add(option.line)
                elif option.kind == "str" and option.value:
                    self.foreign = True
            self.unknown = not self.models or any(not m.known and not m.retires for m in self.models)
            self.single = len(self.models) == 1 and value.kind == "str"
            self.origin = value.source
            if any(m.platform == "bedrock" for m in self.models):
                self.bedrock = True
        else:
            self.single, self.origin = False, None

    def get(self, *keys):
        value = self.params.get(*keys)
        return None if value is None or value.kind == "null" else value

    def rejected_by(self, test):
        """The models of this request for which test(facts) is true."""
        return [m for m in self.models if m.known and test(m.facts)]


class File:
    """One source file: its requests, its model strings, and what the rules need to know about the rest."""

    def __init__(self, name, text, language):
        self.name, self.text, self.language = name, text, language
        self.lines = text.split("\n")
        self.requests, self.settings, self.others = [], [], 0
        self.module = None
        self.anthropic = bool(ANTHROPIC.search(text))
        self.bedrock = bool(re.search(r"AnthropicBedrock|BedrockModels|bedrock-runtime|bedrock-2023-05-31|BedrockRuntime", text))
        self.vertex = bool(re.search(r"AnthropicVertex|VertexAI|vertex-2023-10-16|aiplatform\.googleapis", text))
        self.keeps_blocks = bool(KEEPS_BLOCKS.search(text))
        self.stream_timeout = bool(re.search(r"Anthropic\w*\([^)]*\btimeout\s*[=:]", text))

    def load(self, imported):
        reader = read_python if self.language == "python" else read_js
        self.module = module = reader(self.text, imported) if self.language == "python" else reader(self.text, Path(self.name).suffix.lower(), imported)
        used = set()
        for call in module.calls:
            match, batch, wrapper = CALL.search(call.path), BATCH.search(call.path), WRAPPER.search(call.path)
            typed = TYPED.search(call.path)
            if not (match or batch or wrapper or typed) or "threads" in call.path:
                continue
            module.reader.fill(call)
            if typed:
                self.requests.append(Request(call.kwargs, call.line, "batch" if "NonStreaming" in call.path else "raw", call.end, sdk=self.language, bedrock=self.bedrock))
                continue
            if match and not self.is_claude(call.kwargs):
                continue
            how = match.group(1) if match else ""
            if batch:
                listed = call.kwargs.get("requests")
                for item in listed.items() if listed is not None else ():
                    params = item.get("params")
                    if params is not None and params.kind == "dict":
                        used.add(params.line)
                        self.requests.append(Request(params, params.line, "batch", sdk=self.language, bedrock=self.bedrock))
                continue
            stream = call.kwargs.get("stream")
            streaming = how == "stream" or "with_streaming_response" in call.path or stream is not None and not (stream.kind == "bool" and stream.value is False)
            kind = "wrapper" if wrapper else "count" if how in ("count_tokens", "countTokens") else "messages"
            request = Request(call.kwargs, call.line, kind, call.end, streaming, call.target, call, self.language, self.bedrock)
            request.parse, request.runner = how == "parse", how in ("tool_runner", "toolRunner")
            used |= {v.line for v in call.kwargs.below() if v.kind == "dict"}
            if not (request.foreign and not request.models):
                self.requests.append(request)
        tokens = [] if self.language == "python" else module.reader.tokens
        self.holders = {module.reader.block[i] for i, t in enumerate(tokens) if t.text == "max_tokens"}
        spread = any(r.owner is not None and r.params.opened or r.owner is not None and self.language == "python" and any(k.arg is None for k in r.owner.node.keywords) for r in self.requests)
        for raw in module.dicts:
            value = self.raw(raw)
            if value is None or value.line in used or spread and "anthropic_version" not in value.value:
                continue  # a call in this file sends the dict with changes, and that call was read
            self.requests.append(Request(value, value.line, "raw", streaming=bool(value.get("stream")), bedrock=self.bedrock or (value.get("anthropic_version") or Val("null")).text() == "bedrock-2023-05-31"))
        self.take_ids(module.strings)

    def take_ids(self, strings, used=()):
        for text, line, label in strings:
            if ID.search(text) and is_model(text):
                if self.is_setting(label):
                    self.settings.append((text, line, label))
                elif line not in used:
                    self.others += 1

    def load_sdk(self):
        """Rust, Go, Java, Kotlin, C#, Ruby, PHP. Returns False when a request is there that could not be read."""
        source = read_source(self.text, self.language)
        self.stream_timeout = self.stream_timeout or bool(re.search(r"timeout", self.text, re.I))
        for found in source.requests:
            model = found.params.get("model")
            named = model is not None and any(o.kind == "str" and is_model(o.value) for o in model.options())
            if found.kind == "raw" and (not named or "/chat/completions" in self.text) or not found.typed and not GATE.search(self.text):
                continue
            request = Request(found.params, found.line, found.kind, found.end, found.streaming, sdk=self.language, bedrock=self.bedrock)
            if not (request.foreign and not request.models):
                self.requests.append(request)
        self.take_ids(source.strings, {n for r in self.requests for n in range(r.line, r.end + 1)})
        return bool(self.requests) or not (source.strings and self.anthropic and re.search(r"max_?tokens", self.text, re.I))

    def is_claude(self, kwargs):
        """Twilio and others have a messages.create too."""
        if any(o.kind == "str" and is_model(o.value) for o in (kwargs.get("model") or Val("null")).options()):
            return True
        if not self.anthropic and not GATE.search(self.text):
            return False
        return "messages" in kwargs.value or "max_tokens" in kwargs.value or kwargs.opened and self.anthropic

    def raw(self, entry):
        """A dict literal that is the body of a Messages request, or None."""
        reader = self.module.reader
        if self.language == "python":
            node, scope = entry
            keys = {k.value for k in node.keys if getattr(k, "value", None) is not None and isinstance(getattr(k, "value", None), str)}
            if not {"max_tokens", "messages"} <= keys:
                return None
            value = reader.value(node, scope)
        else:
            if entry[0] not in self.holders or not {"max_tokens", "messages"} <= reader.own_keys(entry[0]):
                return None
            value = reader.value(*entry)
        if value.kind != "dict" or not {"max_tokens", "messages"} <= set(value.value):
            return None
        model = value.get("model")
        claude = model is not None and any(o.kind == "str" and is_model(o.value) and Model(o.value).platform != "gateway" for o in model.options())
        ours = "anthropic_version" in value.value or claude and "/chat/completions" not in self.text or "/v1/messages" in self.text and self.anthropic and "/chat/completions" not in self.text
        return value if ours else None

    @staticmethod
    def is_setting(label):
        if not label or label == "<key>":
            return False
        if label.endswith("[]"):
            return bool(re.search(r"model", label, re.I)) and not re.search(r"price|pricing|cost|limit|window|context|token|label|names?\b|display|support|valid|known|retired|deprecated|legacy|allowed|rate|map|alias", label, re.I)
        last = label.rsplit(".", 1)[-1]
        return bool(MODEL_NAME.fullmatch(last)) and not re.search(r"retired|deprecated|legacy|old_|supported|known|^base_?model$", last, re.I)


# ---------------------------------------------------------------- rules

class Judge(Features):
    model_class = Model

    def __init__(self, report, file, keep, sdk, betas=frozenset()):
        self.report, self.file, self.keep, self.sdk, self.said, self.found = report, file, keep, sdk, set(), []
        self.betas, self.cuts = betas | betas_in(file.text), None

    def add(self, severity, rule, line, message, request=None, once=False):
        """`once` keeps one finding per file: the condition is the same everywhere."""
        causes = {line} | ({request.line} | request.model_lines if request else set())
        if not any(self.keep(self.file.name, n) for n in causes) or once and rule in self.said or (rule, line, message) in self.said:
            return
        self.said |= {rule, (rule, line, message)} if once else {(rule, line, message)}
        shown = self.file.lines[line - 1].strip() if 0 < line <= len(self.file.lines) else ""
        shown = SECRET.sub(lambda m: (m.group(1) or "") + "***", shown[:2000])
        self.found.append((severity, rule, line, message, shown))

    def hand_over(self):
        """The same sentence for several lines of a file becomes one finding, unless a line has its own allow comment."""
        groups, rows = {}, self.file.report_lines()
        for severity, rule, line, message, shown in self.found:
            alone = line if rows and apei_report.allow_reason(rows, line) else 0
            groups.setdefault((severity, rule, message, alone), []).append((line, shown))
        for (severity, rule, message, _), places in groups.items():
            numbers = list(dict.fromkeys(self.file.place(line) for line, _ in places))
            more = f" Also on line{'s' if len(numbers) > 2 else ''} {', '.join(map(str, numbers[1:9]))}{' and others' if len(numbers) > 9 else ''}." if len(numbers) > 1 else ""
            self.report.add(severity, rule, self.file.name, numbers[0], message + more, places[0][1], allow_in=rows)

    def rejected(self, request, value, rule, test, message, unknown=None, line=None, soft=False):
        """HIGH when the model is known to reject it, MEDIUM with the condition when the model is not in the source."""
        line = line or value.line or request.line
        hit = request.rejected_by(test)
        if hit:
            certain = value.sure and request.kind != "wrapper" and not soft and (len(hit) == len(request.models) or request.single)
            name = " and ".join(dict.fromkeys(f"`{m.base}`" for m in hit))
            tail = " LangChain may drop it, depending on its version." if request.kind == "wrapper" else "" if value.sure else " This value is used on one path only; check that it is not the path of this model."
            self.add("HIGH" if certain else "MEDIUM", rule, line, message.format(model=name) + tail, request)
        elif unknown and request.unknown and value.sure and not request.foreign:
            self.add("MEDIUM", rule, line, unknown, request, once=True)

    # -- one request

    def request(self, r):
        self.thinking(r)
        self.sampling(r)
        self.tool_choice(r)
        self.messages(r)
        self.output(r)
        self.limits(r)
        self.tools(r)
        self.cache(r)
        self.prompt(r)
        self.features(r)
        if r.kind == "batch":
            for name in ("stream", "speed", "fallbacks", "server_timeout_minutes"):
                value = r.get(name)
                if value is not None and not (value.kind == "bool" and not value.value):
                    self.add("HIGH", "batch-parameter", value.line, f"A batch request with `{name}` is rejected. Remove it" + (" and retry refused requests yourself." if name == "fallbacks" else "."), r)
        speed = r.get("speed")
        if speed is not None and speed.text() == "fast" and r.kind != "batch":
            self.rejected(r, speed, "fast-mode", lambda f: f["fast"] == "no", "`speed: \"fast\"` returns an error on {model}. Leave it out, or use a model that has fast mode.")
            self.rejected(r, speed, "fast-mode", lambda f: f["fast"] == "google-cloud" and not self.file.vertex, "`speed: \"fast\"` works on {model} only on Google Cloud. Leave it out, or use `claude-opus-5-5`.")

    def thinking(self, r):
        thinking = r.get("thinking")
        kind = thinking.get("type") if thinking is not None else None
        budget = thinking.get("budget_tokens") or thinking.get("budgetTokens") if thinking is not None else None
        effort = r.get("output_config", "effort")
        for option in thinking.options() if thinking is not None else ():
            kind, budget = option.get("type"), option.get("budget_tokens") or option.get("budgetTokens")
            text = kind.text() if kind is not None else "enabled" if budget is not None else None
            if text == "enabled":
                self.rejected(r, option.copy(line=(budget or kind).line), "budget-tokens", lambda f: f["enabled"] == "400",
                              "`thinking` with `budget_tokens` returns 400 on {model}. Send `{{\"type\": \"adaptive\"}}` or leave `thinking` out, and set the depth with `output_config.effort`.",
                              "`thinking` with `budget_tokens` returns 400 on Claude 4.7 and every later model. Keep it only for Claude 4.5; the model is not in this file.")
                old = r.rejected_by(lambda f: f["enabled"] == "deprecated")
                if old:
                    self.add("LOW", "budget-tokens", (budget or kind).line, f"`budget_tokens` is deprecated on `{old[0].base}` and returns 400 on later models. Use adaptive thinking with `output_config.effort`.", r)
                self.budget(r, budget)
            elif text == "adaptive":
                self.rejected(r, option.copy(line=kind.line), "adaptive-unsupported", lambda f: f["adaptive"] == "400",
                              "{model} does not know adaptive thinking and returns 400. Send `{{\"type\": \"enabled\", \"budget_tokens\": N}}`, or use a newer model.")
            elif text == "disabled":
                high = effort is not None and effort.text() in ("xhigh", "max")
                self.rejected(r, option.copy(line=kind.line), "thinking-disabled", lambda f: f["disabled"] == "400",
                              "Thinking cannot be switched off with `disabled` on {model}: 400." + (" Send `{{\"type\": \"between_tools\"}}` there." if any(m.facts and m.facts.get("between_tools") for m in r.models) else " Leave `thinking` out and set `output_config.effort` to `low`."),
                              "`thinking: disabled` returns 400 on Fable, Mythos, and the 5.5 and 5.6 models of Opus and Sonnet. Lower the effort instead; the model is not in this file.")
                if high:
                    self.rejected(r, option.copy(line=effort.line), "thinking-disabled", lambda f: f["disabled"] == "high", f"{{model}} accepts `disabled` only at effort `high` or lower, and this request asks for `{effort.text()}`: 400.")
            elif text == "between_tools":
                self.rejected(r, option.copy(line=kind.line), "between-tools", lambda f: not f.get("between_tools"), "Only Claude Sonnet 5.5 accepts `between_tools`; {model} returns 400. Leave `thinking` out and lower the effort.")
            if text in ("disabled", "between_tools") and option.get("display") is not None:
                self.add("HIGH", "thinking-disabled", option.get("display").line, f"`display` next to `{text}` returns 400. Remove it.", r)
        if effort is not None and effort.text():
            level = effort.text()
            for model in r.models:
                if model.known and level not in model.facts["effort"]:
                    allowed = ", ".join(model.facts["effort"])
                    self.add("HIGH" if effort.sure and r.single else "MEDIUM", "effort-level", effort.line, f"`{model.base}` rejects effort `{level}`. " + (f"It accepts {allowed}." if allowed else "It has no effort setting; leave `output_config.effort` out."), r)

    def budget(self, r, budget):
        limit = r.get("max_tokens")
        if budget is None or budget.kind != "num":
            return
        takes = [m for m in r.models if m.known and m.facts["enabled"] != "400"]
        if budget.value < 1024 and (takes or r.unknown):
            self.add("HIGH", "budget-size", budget.line, f"`budget_tokens` is {budget.value}, and the minimum is 1,024: 400.", r)
        elif limit is not None and limit.kind == "num" and limit.sure and budget.value >= limit.value and (takes or r.unknown) and "interleaved-thinking" not in self.file.text:
            self.add("HIGH", "budget-size", budget.line, f"`budget_tokens` ({budget.value}) has to be smaller than `max_tokens` ({limit.value}): 400.", r)

    def sampling(self, r):
        found = {name: r.get(name) or r.get(alias) for name, alias in (("temperature", "temperature"), ("top_p", "topP"), ("top_k", "topK"))}
        found = {name: value for name, value in found.items() if value is not None}
        if not found or r.kind == "count":
            return
        major = 0 if r.sdk == "rust" and r.kind != "raw" else self.sdk.get(r.sdk)
        if r.kind in ("messages", "batch") and major is not None and major >= TABLE["sdk_majors_without_sampling"].get(r.sdk, 99):
            for name, value in found.items():
                self.add("HIGH" if value.sure else "MEDIUM", "sampling-parameter", value.line, f"The {LANGUAGE[r.sdk]} SDK {str(major) + '.x ' if major else ''}sends API version 2026-10-21, which has no `{name}` on any model: the call fails. Remove it, and steer with the prompt.", r)
            return
        if r.kind == "raw" and NEW_VERSION.search(self.file.text) and "2023-06-01" not in self.file.text:
            for name, value in found.items():
                self.add("HIGH" if value.sure else "MEDIUM", "sampling-parameter", value.line, f"This file sends API version 2026-10-21, which has no `{name}` on any model: 400. Remove it, and steer with the prompt.", r)
            return
        if "temperature" in found and "top_p" in found and found["temperature"].kind == found["top_p"].kind == "num" and not r.foreign and r.kind != "wrapper":
            known = bool(r.models) and all(m.known for m in r.models) and found["temperature"].sure and found["top_p"].sure
            self.add("HIGH" if known else "MEDIUM", "sampling-parameter", found["top_p"].line, "A request with both `temperature` and `top_p` returns 400 on every model that Anthropic still lists. Remove both, or keep one on Claude 4.6 and older.", r)
            return
        thinks = (r.get("thinking", "type") or Val("null")).text() in ("enabled", "adaptive")
        for name, value in found.items():
            if value.kind == "num" and (name == "temperature" and value.value == 1 or name == "top_p" and value.value == 0.99):
                continue
            fixed = lambda f: f["sampling"] == "fixed" or thinks and name != "top_p"
            shown = f"`{name}: {value.value}`" if value.kind == "num" else f"`{name}`"
            if name == "top_p" and thinks and value.kind == "num" and value.value < 0.95:
                self.rejected(r, value, "sampling-parameter", lambda f: f["sampling"] == "free", f"{shown} together with thinking returns 400 on {{model}}: from 0.95 to 1 is accepted. Remove it, and steer with the prompt.")
            only = {"temperature": "only 1 is accepted", "top_p": "only 0.99 is accepted", "top_k": "no value is accepted"}[name]
            self.rejected(r, value, "sampling-parameter", fixed, f"{shown} returns 400 on {{model}}: {only}. Remove it, and steer with the prompt.",
                          f"{shown} returns 400 on Claude 4.7 and every later model ({only}). The model is not in this file; do not send it to those models." if value.kind == "num" else None, soft=value.kind != "num")

    def tool_choice(self, r):
        choice = r.get("tool_choice")
        kind = choice.get("type") if choice is not None else None
        if kind is None or kind.text() not in ("any", "tool"):
            return
        value = kind if choice.sure else kind.copy(sure=False)
        self.rejected(r, value, "forced-tool-choice", lambda f: f["forced_tool"] == "400",
                      f"`tool_choice` with type `{kind.text()}` returns 400 on {{model}}. Use `auto`, ask for the tool in the prompt, and handle an answer without a call; for fixed JSON use `output_config.format`.",
                      f"`tool_choice` with type `{kind.text()}` returns 400 on Fable 5.1 and 5.2 and on the 5.5 and 5.6 models of Opus and Sonnet. The model is not in this file.")
        if (r.get("thinking", "type") or Val("null")).text() == "enabled" and r.get("thinking").sure and value.sure:
            self.add("HIGH", "forced-tool-choice", kind.line, "Forcing a tool together with `thinking` of type `enabled` returns 400 on every model. Use `auto`.", r)

    def messages(self, r):
        messages = r.get("messages")
        if messages is None:
            return
        if messages.kind == "list" and messages.value and not messages.opened or messages.kind == "list" and messages.value and messages.value[-1].kind == "dict":
            last = messages.value[-1]
            content = last.get("content") if last.kind == "dict" else None
            if last.kind == "dict" and (last.get("role") or Val("null")).text() == "assistant" and content is not None and not messages.opened | last.opened:
                literal = content.text() is not None or content.kind == "list" and content.value and all(b.get("text") is not None and b.get("text").text() is not None for b in content.value)
                if literal:
                    self.rejected(r, last, "prefill", lambda f: f["prefill"] == "400",
                                  "The last message is an `assistant` message (a prefill), which returns 400 on {model}. Use `output_config.format` for JSON, or put the instruction into the user message.",
                                  "The last message is an `assistant` message (a prefill), which returns 400 on Claude 4.6 and every later model. The model is not in this file.")
        for option in messages.options():
            if option.kind == "call" and (option.value == "slice" and re.search(r"\[\s*-\s*[\w.]+\s*:\s*\]\s*$", option.code) or re.search(r"\.slice$", str(option.value)) and re.search(r"\(\s*-", option.code)):
                self.trimmed(r, option)
        if self.file.keeps_blocks:
            name = re.match(r"\s*(\w+)\s*$", messages.code or "")
            if self.cuts is None:
                self.cuts = [(line, match) for line, text in enumerate(self.file.lines, 1) if len(text) < 400 and (match := CUT.search(text))]
            for line, match in self.cuts:
                if (name is None or name.group(1) in (match.group(1), "messages")):
                    self.trimmed(r, Val("unknown", line=line))

    def trimmed(self, r, value):
        if not self.file.keeps_blocks:
            return  # without thinking blocks in the history there is nothing to check
        self.rejected(r, value, "history-trimming", lambda f: f["history"] in ("400", "maybe"),
                      "Older messages are cut off here, and the history keeps Claude's own content blocks. {model} can reject thinking blocks whose earlier messages changed (400, `bound to a different conversation`). Use server-side compaction or context editing.",
                      soft=True)

    def output(self, r):
        old = r.get("output_format")
        if old is not None and old.kind == "dict" and r.kind != "wrapper" and "type" in old.value:
            header = "structured-outputs-2025-11-13" in self.file.text
            self.add("MEDIUM" if header else "HIGH", "output-format", old.line, "`output_format` is the old field" + (" and works only with its beta header" if header else " and returns 400 without its old beta header") + ". Send `output_config={\"format\": {...}}`.", r)
        shape = r.get("output_config", "format") or (old if old is not None and old.kind == "dict" else None)
        if shape is not None:
            documents = [v for v in (r.get("messages") or Val("null")).below() if v.kind == "dict" and (v.get("type") or Val("null")).text() == "document"]
            cited = next((d for d in documents if (d.get("citations", "enabled") or Val("null")).value is True), None)
            if cited is not None:
                self.add("HIGH", "citations-with-format", cited.line, "Citations on a document together with `output_config.format` return 400. Choose one of them.", r)
            if shape.get("schema") is not None:
                self.schema(r, shape.get("schema"), "The output schema")

    def schema(self, r, value, what):
        if value.kind != "dict":
            return
        strict = bool(r.rejected_by(lambda f: f.get("strict_keywords")))
        found = strict_schema.problems(plain(value), strict)
        for _, line, text, fix in found[:3]:
            more = f" ({len(found) - 3} more in this schema)" if len(found) > 3 and text == found[2][2] else ""
            self.add("HIGH" if value.sure else "MEDIUM", "strict-schema", line or value.line, f"{what} returns 400. {text[0].upper()}{text[1:]}. {fix}{more}", r)

    def limits(self, r):
        limit = r.get("max_tokens")
        if limit is None or limit.kind != "num":
            return
        for model in r.models:
            most = model.facts["max_tokens"] if model.known else limit.value
            if model.known and r.kind == "batch" and any(b.startswith("output-300k") for b in self.betas):
                most = model.facts.get("batch_max_tokens", limit.value)
            if limit.value > most:
                self.add("HIGH" if limit.sure and r.single else "MEDIUM", "max-tokens-limit", limit.line, f"`max_tokens` {limit.value} is over the limit of `{model.base}` ({most}{' in a batch, also with the beta for long output' if r.kind == 'batch' and most == model.facts.get('batch_max_tokens') else ''}): 400.", r)
                return
        top = TABLE["sdk_stream_limit"]
        if r.kind == "messages" and r.sdk in TABLE["sdk_refuses_long_requests"] and limit.value > top and not r.streaming and not getattr(r, "runner", False) and not self.file.stream_timeout and r.get("timeout") is None and "timeout" not in r.params.value:
            if r.owner is not None and self.has_timeout(r):
                return
            self.add("HIGH" if limit.sure and not r.params.opened else "MEDIUM", "long-request", limit.line, f"The {LANGUAGE[r.sdk]} SDK refuses `max_tokens` over {top} without streaming, before anything is sent. Use `messages.stream(...)` and take the final message.", r)

    def has_timeout(self, r):
        return any(a.kind == "dict" and "timeout" in a.value for a in (r.owner.args or [])[1:]) or "with_options" in r.owner.path or "withOptions" in r.owner.path

    def tools(self, r):
        tools = r.get("tools")
        items = [t for t in tools.items() if t.kind == "dict"] if tools is not None else []
        kind_of = lambda t: (t.get("type") or Val("null")).text() or ""
        true = lambda t, key: (t.get(key) or Val("null")).value is True
        for tool in items:
            kind, name = kind_of(tool), (tool.get("name") or Val("null")).text() or ""
            line = (tool.get("type") or tool).line
            if re.fullmatch(r"computer_20\d{6}", kind):
                accepted = lambda f: kind not in (f.get("computer_bedrock") or f["computer"] if r.bedrock else f["computer"])
                self.rejected(r, tool.copy(line=line), "computer-tool-version", accepted, f"{{model}} does not accept `{kind}`: 400, even with its beta header. " + ("Declare the version listed for your model." if kind == "computer_20250124" and not any("computer_toolset_20260801" in (m.facts or {}).get("computer", []) for m in r.models) else "Declare `{{\"type\": \"computer_toolset_20260801\"}}` without `name` and size fields."))
            elif re.fullmatch(r"(?:computer|browser)_toolset_20\d{6}", kind):
                wrong = [k for k in ("name", "strict", "input_examples", "defer_loading") if k in tool.value]
                if wrong:
                    self.add("HIGH", "toolset-field", line, f"`{kind}` with `{wrong[0]}` returns 400. The entry takes only `configs`, `cache_control`, and `allowed_callers`.", r)
            elif kind in ("text_editor_20241022", "text_editor_20250124", "text_editor_20250429") and r.models and all(m.known for m in r.models):
                self.add("MEDIUM", "text-editor-version", line, f"`{kind}` was made for models before Claude 4. Declare `text_editor_20250728` with the name `str_replace_based_edit_tool`.", r)
            if true(tool, "defer_loading"):
                if tool.get("cache_control") is not None:
                    self.add("HIGH", "deferred-tools", tool.get("cache_control").line, "A tool with `defer_loading` cannot have `cache_control`: 400. Put the marker on a tool that is always loaded.", r)
                if kind.startswith("tool_search_tool"):
                    self.add("HIGH", "deferred-tools", line, "The tool search tool itself must not have `defer_loading`.", r)
            if true(tool, "strict"):
                callers = tool.get("allowed_callers")
                if callers is not None and any((c.text() or "").startswith("code_execution") for c in callers.items()):
                    self.add("HIGH", "strict-schema", callers.line, f"Tool `{name}` has `strict` and a code execution caller, which returns 400. Drop one of them.", r)
                schema = tool.get("input_schema")
                if schema is not None:
                    self.schema(r, schema, f"The strict tool `{name}`")
        if items and tools.kind == "list" and not tools.opened and len(items) == len(tools.value) and all(true(t, "defer_loading") for t in items):
            self.add("HIGH", "deferred-tools", tools.line, "Every tool has `defer_loading`: 400. Keep the search tool and the tools used most often loaded.", r)
        for server in (r.get("mcp_servers") or Val("null")).items():
            name = (server.get("name") or Val("null")).text()
            if name and not re.fullmatch(r"[\w-]+", name) and "{}" not in name:
                self.rejected(r, server.get("name"), "mcp-server-name", lambda f: f.get("strict_keywords"), "{model} rejects this MCP server name: 400. Use letters, digits, `_`, and `-`.")

    def cache(self, r):
        marks = [v.get("cache_control") for v in r.params.below() if v.kind == "dict" and v.get("cache_control") is not None and v.get("cache_control").kind == "dict" and v.get("cache_control").sure]
        if len(marks) > 4:
            self.add("HIGH", "cache-breakpoints", marks[4].line, f"{len(marks)} `cache_control` markers in one request, and the limit is 4: 400. Keep the last stable block of `tools`, of `system`, and of the history.", r)
        system = r.get("system")
        places = [(system, "The system prompt")] if system is not None else []
        places += [(v, "A tool description") for t in (r.get("tools") or Val("null")).items() if t.kind == "dict" for v in [t.get("description")] if v is not None]
        for value, what in places:
            blocks = value.items() if value.kind == "list" else [value]
            for index, block in enumerate(blocks):
                text = block.get("text") if block.kind == "dict" else block
                hole = next((h for h in (text.inner if text is not None else ()) if not h.startswith(ONCE) and TIME.search(h) and not WHOLE_DAY.search(h)), None)
                if hole is None:
                    continue
                later = any(b.kind == "dict" and b.get("cache_control") is not None for b in blocks[index:]) or r.params.get("cache_control") is not None or what.startswith("A tool") and marks
                later = later or any(v.get("cache_control") is not None for v in (r.get("messages") or Val("null")).below() if v.kind == "dict")
                history = r.get("messages") is not None and r.get("messages").kind == "unknown" and self.file.keeps_blocks
                if later or history:
                    self.add("MEDIUM", "volatile-prefix", text.line, f"{what} contains a value that changes on every request (`{' '.join(hole.split())[:60]}`). " + ("Nothing after it can be read from the cache, so every request pays for a cache write." if later else "That changes the start of the conversation, and models from 5.5 on can reject the thinking blocks in it.") + " Keep it fixed, and put the value into the newest message.", r)

    def prompt(self, r):
        affected = r.rejected_by(lambda f: f.get("reasoning_refusal"))
        if not affected:
            return
        for name in ("system", "messages"):
            value = r.get(name)
            for part in value.below() if value is not None else ():
                text = part.text() if part.kind in ("str", "template") else None
                match = REASONING.search(text) if text else None
                if match:
                    mark = f"<{match.group(1)}>"
                    line = next((n for n in range(max(part.line, 1), len(self.file.lines) + 1) if mark in self.file.lines[n - 1]), part.line)
                    self.add("MEDIUM", "asks-for-reasoning", line, f"The prompt asks `{affected[0].base}` to write its reasoning in `<{match.group(1)}>`. These models can refuse that (`stop_reason: refusal`, category `reasoning_extraction`). Ask for a short explanation, or read summarized thinking.", r)
                    return

    # -- the whole file

    def responses(self):
        """`.content[0].text` and answers that are used without a look at stop_reason."""
        file = self.file
        plain_requests = [r for r in file.requests if r.kind == "messages" and not getattr(r, "runner", False)]
        if not plain_requests:
            return
        if file.language not in ("python", "js"):
            self.sdk_responses(plain_requests)
            return
        first = re.compile(r"\.content(?:\s*\?\.)?\s*(?:\[\s*0\s*\]|\.at\(\s*0\s*\))\s*(?:as\s+\w+\)?)?\)?\s*!?\s*(\?\.|\.)\s*(text|type)\b")
        for r in plain_requests:
            thinking = (r.get("thinking", "type") or Val("null")).text()
            if thinking in ("disabled", "between_tools"):
                continue
            thinks = r.rejected_by(lambda f: f["default_thinking"] or thinking in ("enabled", "adaptive"))
            uses = []
            if r.target and r.target not in ("self",):
                name = re.compile(r"(?<![\w.])" + re.escape(r.target) + r"(?=\.content\b)|(?<![\w.])\(?" + re.escape(r.target) + r"(?=\.content\b)")
                stop = self.next_assignment(r)
                uses = [n for n in range(r.end, stop) if name.search(file.lines[n - 1]) and first.search(file.lines[n - 1])]
            tail = "\n".join(file.lines[r.end - 1:r.end + 1])
            if not uses and first.search(tail) and re.match(r"\s*\)*\s*\)?\.content", tail[tail.find(")"):] or ""):
                uses = [r.end]
            if not uses:
                continue
            line = uses[0]
            typed = first.search(file.lines[line - 1])
            crash = "`.text` of it is an error" if file.language == "python" else "`.text` of it is `undefined`"
            result = "the text is then skipped" if typed and typed.group(2) == "type" else crash
            if thinks:
                self.add("HIGH", "first-block", line, f"`{thinks[0].base}` can start its answer with a `thinking` block, and {result}. Pick the block by its type: the first one with `type == \"text\"`.", r)
            elif r.unknown and not r.foreign:
                self.add("MEDIUM", "first-block", line, f"Models that think by default (the Claude 5 family) can start with a `thinking` block, and {result}. Pick the block by its type. The model is not in this file.", r, once=True)
        if re.search(r"stop_?reason", file.text, re.I):
            return
        for r in plain_requests:
            if r.get("output_config", "format") is not None or getattr(r, "parse", False) or self.is_parsed(r):
                self.add("MEDIUM", "unchecked-stop-reason", r.line, "The answer is parsed as JSON, and nothing in this file looks at `stop_reason`. At `max_tokens`, `refusal`, or `schema_enforcement_failed` the text is cut off or not JSON. Check it before you parse.", r, once=True)
                return
        for r in plain_requests:
            if not r.streaming and re.search(r"\.content\b", file.text):
                self.add("LOW", "unchecked-stop-reason", r.line, "Nothing in this file looks at `stop_reason`, so a cut-off or refused answer passes as a complete one.", r, once=True)
                return

    def sdk_responses(self, requests):
        """The same for the other SDKs. Which answer a line reads is not followed there, so the finding is MEDIUM."""
        thinks = next((r for r in requests if (r.get("thinking", "type") or Val("null")).text() not in ("disabled", "between_tools") and r.rejected_by(lambda f: f["default_thinking"])), None)
        for number, line in enumerate(self.file.lines, 1):
            if thinks and len(line) < 400 and FIRST_BLOCK.search(line):
                self.add("MEDIUM", "first-block", number, f"`{thinks.models[0].base}` can start its answer with a `thinking` block, and then the first block has no text. Pick the block by its type.", thinks)
        if not re.search(r"stop_?reason", self.file.text, re.I):
            for r in requests:
                if r.get("output_config", "format") is not None:
                    self.add("MEDIUM", "unchecked-stop-reason", r.line, "The answer has a fixed format, and nothing in this file looks at the stop reason. At `max_tokens`, `refusal`, or `schema_enforcement_failed` the text is cut off or does not fit. Check it before you parse.", r, once=True)
                    return

    def next_assignment(self, r):
        pattern = re.compile(r"(?<![\w.])" + re.escape(r.target) + r"\s*(?::[^=]+)?=(?!=)|^\s*(?:async\s+)?def\s")
        for n in range(r.end + 1, min(len(self.file.lines), r.end + 80) + 1):
            if pattern.search(self.file.lines[n - 1]):
                return n
        return min(len(self.file.lines), r.end + 80) + 1

    def is_parsed(self, r):
        after = "\n".join(self.file.lines[r.end:self.next_assignment(r) - 1 if r.target else r.end + 12][:25])
        return bool(re.search(r"json\.loads\(|JSON\.parse\(|model_validate_json\(", after))

    def model_ids(self):
        for r in self.file.requests:
            for option in (r.get("model") or r.get("model_name") or r.get("modelName") or Val("null")).options():
                if option.kind == "str" and is_model(option.value):
                    self.model_id(option.value, option.line, r)
        listed = {Model(text).base for text, _, _ in self.file.settings}
        gone = [(text, line) for text, line, _ in self.file.settings if Model(text).is_retired()]
        if len(listed) >= 4 and gone:  # a catalogue, such as the entries of a model picker
            ids = list(dict.fromkeys(f"`{Model(text).name}`" for text, _ in gone))
            for line in [line for _, line in gone if self.keep(self.file.name, line)][:1]:
                self.add("MEDIUM", "retired-model", line, f"This list of models still has {len(ids)} that Anthropic has retired: {', '.join(ids[:6])}{' and others' if len(ids) > 6 else ''}. Whoever picks one gets a 404 on Anthropic's own platforms. Remove them.")
        for text, line, _ in self.file.settings:
            if len(listed) < 4 or not gone:
                self.model_id(text, line, None)

    def model_id(self, text, line, request):
        if not line or (line, text) in self.said:
            return
        self.said.add((line, text))
        model = Model(text)
        other = model.platform or ("gateway" if (model.dotted or model.undated) and request is None else "") or ("bedrock" if self.file.bedrock else "vertex" if self.file.vertex else "")
        direct = request is not None and request.kind in ("messages", "count", "batch", "raw") and not other
        if model.retires:
            date, successor = model.retires
            if not model.is_retired():
                self.add("LOW" if other else "MEDIUM", "deprecated-model", line, f"`{model.base}` stops working on {date} on Anthropic's own platforms. Move to {ticked(successor)} and test before then.", request)
            elif other:
                place = {"bedrock": "Amazon Bedrock", "vertex": "Google Cloud", "gateway": "a gateway"}[other]
                self.add("MEDIUM", "retired-model", line, f"Anthropic retired `{model.base}` on {date}. {place[0].upper() + place[1:]} keeps its own dates; look up whether it still serves the model there. Successor: {ticked(successor)}.", request)
            else:
                self.add("HIGH", "retired-model", line, f"`{model.name}` was retired on {date}: requests fail with 404. Move to {ticked(successor)} and check the other parameters again.", request)
        elif model.known and model.date and model.date != "latest" and model.name not in TABLE["dated_ids"] and re.search(r"-(?:4-[6-9]|5(?:-\d)?)$", model.base):
            self.add("HIGH" if direct else "MEDIUM", "no-such-model", line, f"`{model.name}` does not exist. IDs from Claude 4.6 on have no date: `{model.base}`.", request)
        elif model.known and model.dotted and direct:
            self.add("HIGH", "no-such-model", line, f"The API writes this ID with hyphens: `{model.base}`, not `{model.name}`.", request)
        elif not model.known and direct and not model.fast_deployment:
            self.add("MEDIUM", "unknown-model", line, f"`{model.name}` is not in this script's table of {TABLE['checked_on']}. It is newer than the table, or it is misspelled: look it up.", request)

    def prices(self):
        """A price table in the source that no longer agrees with the price page."""
        module = self.file.module
        for entry in module.dicts if module and re.search(r"claude-", self.file.text) and re.search(r"output|completion|out\b", self.file.text, re.I) else ():
            keys = [getattr(k, "value", None) for k in entry[0].keys] if self.file.language == "python" else module.reader.own_keys(entry[0])
            if not any(isinstance(k, str) and "claude-" in k for k in keys):
                continue
            for text, line, stated in price_rules.rows_of(module.reader.value(*entry)):
                model = Model(text)
                official = [p for p in (TABLE["prices_of_retired_models"].get(model.base), (model.facts or {}).get("price"), (model.facts or {}).get("price_over_100k")) if p]
                wrong = price_rules.difference(stated, official) if official and is_model(text) and model.platform in ("", "gateway") else None
                if wrong:
                    names, page = ("input", "output", "cache read"), (official[0][0], official[0][4], official[0][3])
                    parts = [f"{n} {price_rules.money(a)}, the page {price_rules.money(b)}" for n, a, b in zip(names, wrong, page) if a is not None and not price_rules.close(a, b)]
                    self.add("MEDIUM", "old-price", line, f"The price of `{model.base}` differs from Anthropic's page of {TABLE['checked_on']} (USD per million tokens): {'; '.join(parts)}. Costs computed from it are wrong.")

    def tokenizer(self):
        if self.file.language not in ("python", "js") or not self.file.requests or not all(r.models and not r.foreign for r in self.file.requests):
            return
        match = re.search(r"^[ \t]*(?:import tiktoken|from tiktoken|import .*from [\"'](?:tiktoken|js-tiktoken|gpt-tokenizer|gpt-3-encoder)[\"'/])", self.file.text, re.M)
        if match:
            self.add("LOW", "wrong-tokenizer", self.file.text.count("\n", 0, match.end()) + 1, "This tokenizer belongs to OpenAI's models, and Claude counts differently: models from 4.7 on give about 30% more tokens than earlier ones for the same text. Use `messages.count_tokens` with your model.")

    def headers(self):
        text = self.file.text
        for table, severity in ((TABLE["betas"], "LOW"), (TABLE["betas_with_effect"], "MEDIUM")):
            for beta, why in table.items():
                if beta not in text or beta == "interleaved-thinking-2025-05-14" and re.search(r"budget_?tokens", text, re.I) or beta.startswith("structured-outputs") and "output_format" in text:
                    continue
                number = next((n for n, line in enumerate(self.file.lines, 1) if beta in line and len(line) < 1000 and not COMMENT.match(line)), 0)
                if not number:
                    continue  # a bundle or a data file on one line
                self.add(severity, "old-beta-header", number, f"The beta header `{beta}` can go: {why}." if severity == "LOW" else why)

    def removed_calls(self):
        """Text completions and helpers that the SDK no longer has."""
        clients = {c.target.rsplit(".", 1)[-1] for c in self.file.module.calls if re.search(r"(?:^|\.)(?:Async)?Anthropic$", c.path) and c.target} if self.file.module else set()
        for call in self.file.module.calls if self.file.module else ():
            parts = call.path.split(".")
            if parts[-2:] == ["completions", "create"] and "chat" not in parts and len(parts) >= 3 and (parts[-3] in clients or re.match(r"(?:Async)?Anthropic\(\)", parts[-3])):
                self.add("HIGH", "text-completions", call.line, "Text Completions served only models that are retired, and the SDK has removed it. Use `messages.create`.")
        match = re.search(r"^[ \t]*(?:from anthropic import|import \{)[^\n]*\b(?:HUMAN_PROMPT|AI_PROMPT)\b", self.file.text, re.M)
        if match and self.file.anthropic:
            self.add("MEDIUM", "text-completions", self.file.text.count("\n", 0, match.end()) + 1, "`HUMAN_PROMPT` and `AI_PROMPT` belong to Text Completions, which is gone. Write `messages=[{\"role\": \"user\", ...}]`.")
        match = DROPS_THINKING.search(self.file.text)
        if match and re.search(r"tool_result", self.file.text):
            affected = next((r for r in self.file.requests if r.rejected_by(lambda f: f["default_thinking"])), None)
            if affected:
                self.add("MEDIUM", "dropped-thinking", self.file.text.count("\n", 0, match.start()) + 1, "The answer goes back into the history without its `thinking` blocks. In a tool loop the API wants them back unchanged, or it returns 400. Append `response.content` as it is.", affected)

    def run(self):
        for request in self.file.requests:
            self.request(request)
        self.responses()
        self.model_ids()
        self.prices()
        self.tokenizer()
        self.headers()
        self.removed_calls()
        self.hand_over()


def ticked(text):
    return " or ".join(f"`{part}`" for part in text.split(" or "))


# ---------------------------------------------------------------- files

class Notebook(File):
    """All code cells as one Python file; findings point at the line of the .ipynb file."""

    def __init__(self, name, raw):
        data = json.loads(raw)
        cells = [c for c in data.get("cells", []) if isinstance(c, dict) and c.get("cell_type") == "code"]
        self.numbers, lines, at, self.broken = [0], [], 0, 0
        number, counted, missed = 1, 0, 0
        for cell in cells:
            source = cell.get("source", [])
            source = source.splitlines(keepends=True) if isinstance(source, str) else source
            code = [re.sub(r"^(\s*)(\w+\s*=\s*)[!%].*", r"\1\2None", "" if re.match(r"\s*[%!?]", t) else t.rstrip("\n")) for t in source]
            try:
                shell = bool(source) and str(source[0]).startswith("%%")
                shell = shell or not ast.parse("\n".join(code))
            except (SyntaxError, ValueError):  # a cell of shell commands, or an answer template with gaps
                shell = True
                self.broken += bool(ANTHROPIC.search("".join(source)) or "messages.create" in "".join(source))
            for text, line in zip(source, code):
                spellings = (json.dumps(text, ensure_ascii=False), json.dumps(text)) if missed < 20 else ()
                found, encoded = next(((f, e) for e in spellings if (f := raw.find(e, at)) >= 0), (-1, ""))
                missed += found < 0
                at = max(at, found + len(encoded))
                lines.append("" if shell else line)
                number, counted = number + raw.count("\n", counted, at), at
                self.numbers.append(number)
            lines.append("")
            self.numbers.append(self.numbers[-1])
        super().__init__(name, "\n".join(lines), "python")

    def place(self, line):
        return self.numbers[line] if line < len(self.numbers) else 0

    def report_lines(self):
        return None


File.place = lambda self, line: line
File.report_lines = lambda self: self.lines

SETTING = re.compile(r"""^\s*(?:export\s+|-\s+|set\s+)?["']?([\w.-]*model[\w.-]*)["']?\s*[:=]\s*["']?([\w.:/@\[\]-]*claude-[\w.:@\[\]-]+)["']?\s*(?:[,}#].*)?$""", re.I)
RECORDS = re.compile(r"(?:^|/)(?:_data|results?|benchmarks?|leaderboards?|logs?|reports?|submissions?)/|leaderboard|benchmark|submission|results?[._-]|price|pricing|catalog|(?:^|/)20\d\d-\d\d-\d\d[^/]*$", re.I)


def read_config(name, text):
    """Model settings in JSON, YAML, TOML, and .env files, and whole request bodies in JSON."""
    file = File(name, text, "config")
    for number, line in enumerate(file.lines, 1):
        if len(line) < 2000 and "laude-" in line:
            match = not RECORDS.search(name) and SETTING.match(line) or re.match(r"""^.{0,200}[{,]\s*["'](model(?:_?id|_?name)?)["']\s*:\s*["']([^"']+)["']""", line, re.I)
            if match and is_model(match.group(2)) and File.is_setting(match.group(1)):
                file.settings.append((match.group(2), number, match.group(1)))
            else:
                file.others += len(ID.findall(line))
    if name.lower().endswith(".json") and not RECORDS.search(name) and '"messages"' in text and '"max_tokens"' in text and len(text) < 2_000_000 and not re.search(r'"(?:openapi|swagger)"\s*:', text[:2000]):
        module = read_js(text, ".js")
        file.module = module
        for entry in module.dicts or ([(0, len(module.reader.tokens))] if module.reader.tokens else []):
            bodies(module.reader.value(*entry), file)
        file.module = None
    return file


def bodies(value, file, depth=0):
    if depth > 8 or value.kind not in ("dict", "list"):
        return
    if value.kind == "dict" and {"max_tokens", "messages"} <= set(value.value):
        model = value.get("model")
        if "anthropic_version" in value.value or model is not None and is_model(model.text() or "") and Model(model.text()).platform != "gateway":
            file.requests.append(Request(value, value.line, "raw", bedrock="bedrock" in str((value.get("anthropic_version") or Val("null")).value)))
            file.settings = [s for s in file.settings if model is None or s[1] != model.line]
            return
    for child in value.value.values() if value.kind == "dict" else value.value:
        bodies(child, file, depth + 1)


def sdk_versions(root, names):
    """The major version that a manifest asks for: {"python": 2, "js": 1}. Only the lower bound counts."""
    found = {}
    for name in names:
        base = name.rsplit("/", 1)[-1].lower()
        if base in ("gemfile", "gemfile.lock", "composer.json"):
            text = apei_report.read_text(root / name, 2_000_000) or ""
            match = re.search(r"""^\s*gem\s+["']anthropic["']\s*,\s*["'][~>= ]*(\d+)|^    anthropic \((\d+)|"anthropic-ai/sdk"\s*:\s*"[\^~>=v ]*(\d+)""", text, re.M)
            if match:
                found.setdefault("php" if base == "composer.json" else "ruby", []).append((name.rsplit("/", 1)[0] + "/" if "/" in name else "", int(next(filter(None, match.groups())))))
            continue
        if base == "package.json" or base == "pyproject.toml" or re.fullmatch(r"requirements[\w.-]*\.(?:txt|in)|setup\.(?:py|cfg)|pipfile", base):
            text = apei_report.read_text(root / name, 2_000_000) or ""
            pattern = r'"@anthropic-ai/sdk"\s*:\s*"[\^~>=v ]*(\d+)\.' if base == "package.json" else r"""(?m)(?:^|["'\s])anthropic(?:\[[\w,\s-]*\])?["']?\s*(?:==|>=|~=|=)\s*["']?[\^~>=]*\s*(\d+)\."""
            match = re.search(pattern, text)
            if match:
                key = "js" if base == "package.json" else "python"
                found.setdefault(key, []).append((name.rsplit("/", 1)[0] + "/" if "/" in name else "", int(match.group(1))))
    return found


def sdk_for(found, name):
    """The versions from the manifests closest to this file."""
    result = {}
    for key, entries in found.items():
        near = [(len(folder), major) for folder, major in entries if name.startswith(folder)]
        if near:
            result[key] = max(near)[1]
    return result


def constants(root, texts):
    """Names that hold one Claude model ID everywhere in the project, for `from config import MODEL`."""
    found = {}
    pattern = re.compile(r"""^\s*(?:export\s+)?(?:const\s+|let\s+|self\.|this\.)?(\w*model\w*)\s*(?::\s*[\w\[\]. |]+)?=\s*(?:[\w.()\[\]"' ,?|]*[(,?|]\s*)?["'`]([\w.:/@-]*claude-[\w.:@\[\]-]+)["'`]""", re.I)
    for name, text in texts.items():
        for number, line in enumerate(text.split("\n"), 1):
            match = pattern.match(line) if "laude-" in line and len(line) < 400 else None
            if match and is_model(match.group(2)):
                found.setdefault(match.group(1), {}).setdefault(match.group(2), (name, number))
    return {name: Val("str", next(iter(ids)), 0, source="imported") for name, ids in found.items() if len(ids) == 1}


def collect(args, report):
    given = [Path(p) for p in args.paths]
    for path in given:
        if not path.exists():
            report.skip(path, "does not exist")
    given = [p for p in given if p.exists()]
    root = given[0] if len(given) == 1 and given[0].is_dir() else Path(".")
    names, explicit = [], set()
    for path in given:
        if path.is_dir():
            prefix = "" if path == root else path.as_posix().rstrip("/") + "/"
            names += [prefix + n for n in apei_report.walk(path, args.exclude)]
            names += [prefix + p.name for p in sorted(path.glob(".env*")) if p.is_file() and prefix + p.name not in names and not (args.exclude and re.search(args.exclude, prefix + p.name))]
        else:
            names.append(path.as_posix())
            explicit.add(path.as_posix())
    return root, list(dict.fromkeys(names)), explicit


def main():
    parser = argparse.ArgumentParser(description="Finds Claude API calls that fail or change their behaviour on current models.")
    parser.add_argument("paths", nargs="*", default=["."], help="folders or files (default: the current folder)")
    parser.add_argument("--base", metavar="REF", help="only what was added since the branch left REF")
    parser.add_argument("--tests", action="store_true", help="read tests and fixtures too")
    parser.add_argument("--models", action="store_true", help="print the table of models with prices, limits, and dates, and stop")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if args.models:
        apei_report.say(model_table())
        return 0
    report = apei_report.Report("claude-api-scan")
    age = (today() - datetime.date.fromisoformat(TABLE["checked_on"])).days
    root, names, explicit = collect(args, report)
    keep, added = (lambda name, line: True), None
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
        keep = lambda name, line: line in added.get(name, {})
    texts, left_out, scanned, betas, unread = {}, 0, 0, set(), set()
    for name in names:
        suffix = Path(name).suffix.lower()
        is_env = Path(name).name.lower().startswith(".env")
        if suffix not in CODE and suffix not in LANGUAGES and suffix not in SHELL and suffix not in OTHERS and suffix not in CONFIG and not is_env:
            continue
        if LEFT_OUT.search(name) and name not in explicit and not args.tests:
            left_out += 1
            continue
        text = apei_report.read_text(root / name, 40_000_000 if suffix == ".ipynb" else 1_500_000)
        if text is None:
            if name in explicit or suffix in CODE and (root / name).stat().st_size > 1_500_000:
                report.skip(name, "binary, larger than the limit, or unreadable", incomplete=name in explicit)
            continue
        if suffix in OTHERS and not is_env:
            if QUOTED_ID.search(text) and (added is None or name in added):
                unread.add(name)
                report.skip(name, f"{OTHERS[suffix]} is not read, and this file names a Claude model. Check its request by hand with references/rules.md.")
            continue
        scanned += 1
        if GATE.search(text) and (NEEDED.search(text) or ANTHROPIC.search(text) or suffix not in CODE):
            texts[name] = text
            betas |= betas_in(text)
    versions, known, others = sdk_versions(root, names), constants(root, {n: t for n, t in texts.items() if Path(n).suffix.lower() in CODE}), 0
    for name, text in texts.items():
        if added is not None and name not in added:
            continue
        suffix = Path(name).suffix.lower()
        try:
            if suffix == ".ipynb":
                file = Notebook(name, text)
                rows = added.get(name, {}) if added is not None else {}
                numbers = file.numbers
                notebook_keep = keep if added is None else (lambda _, line, rows=rows, numbers=numbers: line < len(numbers) and numbers[line] in rows)
                if file.broken:
                    report.skip(name, f"{file.broken} cell(s) that call Claude cannot be parsed")
                file.load(known)
                Judge(report, file, notebook_keep, sdk_for(versions, name), betas).run()
            elif suffix in CODE:
                file = File(name, text, CODE[suffix])
                file.load(known)
                Judge(report, file, keep, sdk_for(versions, name), betas).run()
            elif suffix in LANGUAGES:
                file = File(name, text if args.tests or suffix != ".rs" else without_tests(text), LANGUAGES[suffix])
                if not file.load_sdk():
                    unread.add(name)
                    report.skip(name, f"names a Claude model, and the request around it could not be read in this {LANGUAGE[file.language]} file. Only the model ID was checked.")
                Judge(report, file, keep, sdk_for(versions, name), betas).run()
            elif suffix in SHELL:
                file = File(name, text, "shell")
                file.requests = [Request(body, line, "batch" if batch else "raw", bedrock=file.bedrock) for body, line, batch in shell_bodies(text) if body.get("model") is None or is_model(body.get("model").text() or "")]
                if re.search(r"^(?!\s*#).*/v1/messages\b", text, re.M) and re.search(r"\bcurl\b|\bwget\b|\bhttps?\b", text) and not file.requests and not re.search(r"count_tokens|/batches", text):
                    unread.add(name)
                    report.skip(name, "sends a request to the Messages API whose JSON could not be read")
                Judge(report, file, keep, {}, betas).run()
            else:
                file = read_config(name, text)
                Judge(report, file, keep, {}, betas).run()
        except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
            line = getattr(error, "lineno", None)
            report.skip(name, f"cannot be parsed{f' (line {line})' if line else ''}")
            continue
        others += file.others
    report.checked = (scanned if added is None else sum(1 for n in texts if n in added)) - len(unread & set(texts))
    if others and added is None:
        report.note(f"{others} model ID(s) in lists, tables, or conditions were not judged.")
    if left_out and added is None:
        report.note(f"{left_out} test, fixture, and build file(s) were left out; --tests reads them.")
    if age > TABLE["stale_after_days"]:
        report.note(f"The model table is {age} days old (checked {TABLE['checked_on']}). Models, prices, and dates may have changed since; compare it with {TABLE['sources'][0]}.")
    report.settle(args)
    shown = sorted({f["rule"] for f in report.findings})
    if shown:
        report.note(f"Pages, read on {TABLE['checked_on']} ({TABLE['pages_base']}...): " + "; ".join(f"{rule}: {TABLE['pages'][rule]}" for rule in shown if rule in TABLE["pages"]))
    return report.finish(args)


def without_tests(text):
    """Rust keeps its unit tests in the same file. Their lines become empty, so the numbers stay right."""
    lines, inside = text.split("\n"), False
    for number, line in enumerate(lines):
        if not inside and line.startswith("#[cfg(test)]"):
            inside = next((bool(re.match(r"(?:pub )?mod \w+ \{", later)) for later in lines[number + 1:number + 6] if not later.startswith("#[")), False)
        if inside:
            lines[number] = ""
            following = next((later for later in lines[number + 1:number + 6] if later), "}") if line == "}" else " "
            inside = not re.match(r"(?:[#}/a-z])", following)
    return "\n".join(lines)


def model_table():
    """The table as text. Prices are dollars per million tokens."""
    out = [f"Checked on {TABLE['checked_on']}. USD per million tokens: input / output / cache read. Limits in tokens.",
           f"{'model':<23}{'input':>7}{'output':>8}{'cached':>8}{'context':>9}{'max out':>9}{'cache from':>11}{'effort':>8}{'tokenizer':>11}  retires"]
    thousands = lambda n: "-" if n is None else f"{n // 1_000_000}M" if n >= 1_000_000 else f"{n // 1000}K"
    for name, f in MODELS.items():
        price = f.get("price") or [None] * 5
        cost = [f"{price[i]:g}" if price[i] is not None else "-" for i in (0, 4, 3)]
        date = RETIRED[name][0] if name in RETIRED else f"not before {f['not_before']}" if "not_before" in f else "deprecated, no date"
        out.append(f"{name:<23}{cost[0]:>7}{cost[1]:>8}{cost[2]:>8}{thousands(f.get('context')):>9}{thousands(f['max_tokens']):>9}{f['cache_min']:>11}{f.get('default_effort', '-'):>8}{f['tokenizer']:>11}  {date}")
    out += ["Retired: " + ", ".join(f"{name} ({entry[0]})" for name, entry in RETIRED.items() if name not in MODELS), "Pages: " + ", ".join(TABLE["sources"][:3])]
    return "\n".join(out)


if __name__ == "__main__":
    apei_report.run(main)
