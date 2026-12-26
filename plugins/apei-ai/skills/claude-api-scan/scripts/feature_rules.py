"""Rules for the parts of a request that only some models accept, or that need a beta header.

Used by scan_api.py. The tables are in models.json; every rule names its page there. `Features` is a base class
of `Judge`: self.add, self.rejected, self.file, and self.betas come from it.
"""

import json
import re
from pathlib import Path

from code_values import Val
from sdk_values import beta_id

TABLE = json.loads((Path(__file__).resolve().parent / "models.json").read_text(encoding="utf-8"))
BETA = re.compile(r"\b[a-z][a-z0-9-]*-20\d\d-\d\d-\d\d\b")
BETA_CONSTANT = re.compile(r"\b(?:AnthropicBeta)?[A-Z]\w*?_?20\d\d_\d\d_\d\d\b")
NOTHING = Val("null")


def betas_in(text):
    """Every beta header that a file names, as text or as a constant of an SDK."""
    return set(BETA.findall(text)) | {beta_id(name) for name in BETA_CONSTANT.findall(text)}


def kind_of(value):
    return (value.get("type") or NOTHING).text() or ""


def tools_of(r):
    tools = r.get("tools")
    return tools, [t for t in tools.items() if t.kind == "dict"] if tools is not None else []


def dicts(value):
    return [v for v in value.below() if v.kind == "dict"] if value is not None else []


class Features:
    betas = frozenset()

    def features(self, r):
        self.advisor(r)
        self.fallbacks(r)
        self.async_tools(r)
        self.resumable(r)
        self.system_messages(r)
        self.budgets(r)
        self.connector(r)
        self.needed_betas(r)
        self.short_prefix(r)

    def lacking(self, r, feature, value, rule, message, severity="HIGH"):
        """A finding for the models of the request that do not have a feature."""
        hit = r.rejected_by(lambda f: feature not in f["features"])
        if hit:
            certain = value.sure and len(hit) == len(r.models)
            names = " and ".join(dict.fromkeys(f"`{m.base}`" for m in hit))
            self.add(severity if certain else "MEDIUM", rule, value.line or r.line, message.format(model=names), r)

    # ---------------------------------------------------------------- pairs of models

    def model_of(self, value):
        """The table's name for a model that stands inside a request, or an empty string."""
        base = self.model_class(value.text()).base if value is not None and value.kind == "str" and value.text() else ""
        return base if base in TABLE["models"] or base in TABLE["retirements"] else ""

    def pair(self, r, value, key, rule, message):
        """HIGH when no row of the pairing table allows `value` for the model of the request."""
        name = self.model_of(value)
        judged = [m for m in r.models if m.known and key in m.facts]
        wrong = [m for m in judged if name and name not in m.facts[key]]
        if wrong:
            certain = value.sure and len(wrong) == len(r.models)
            allowed = wrong[0].facts[key]
            self.add("HIGH" if certain else "MEDIUM", rule, value.line, message.format(name=name, model=wrong[0].base) + (f" It accepts {listing(allowed)}." if allowed else ""), r)

    def advisor(self, r):
        for tool in tools_of(r)[1]:
            if not kind_of(tool).startswith("advisor_"):
                continue
            if tool.get("model") is not None:
                self.pair(r, tool.get("model"), "advisors", "advisor-model", "`{name}` cannot advise `{model}`: 400, `invalid_request_error`.")
            limit = tool.get("max_tokens")
            if limit is not None and limit.kind == "num" and limit.value < 1024:
                self.add("HIGH", "advisor-model", limit.line, f"`max_tokens` of the advisor tool is {limit.value}, and the minimum is 1,024.", r)

    def fallbacks(self, r):
        value = r.get("fallbacks")
        if value is None or r.kind in ("batch", "wrapper"):
            return
        if value.kind == "str":
            if value.value == "default" and "server-side-fallback-2026-06-01" in self.betas and "server-side-fallback-2026-07-01" not in self.betas:
                self.add("HIGH", "fallback-model", value.line, "`fallbacks: \"default\"` needs the beta header `server-side-fallback-2026-07-01`. With the one of 2026-06-01 it returns 400.", r)
            return
        entries = [e if e.kind == "dict" else Val("dict", {"model": e}, e.line, e.sure) for e in value.items() if e.kind == "dict" or self.model_of(e)]
        none = [m for m in r.models if m.known and m.facts.get("fallbacks") == []]
        if entries and none and len(none) == len(r.models):
            self.add("HIGH", "fallback-model", value.line, f"`{none[0].base}` has no fallback models, and a list returns 400. Remove `fallbacks`, and retry a refused request on another model in your own code.", r)
            return
        if len(entries) > 3:
            self.add("HIGH", "fallback-model", value.line, f"`fallbacks` has {len(entries)} entries, and the limit is 3: 400.", r)
        seen = set()
        for entry in entries:
            model = entry.get("model")
            if model is not None:
                self.pair(r, model, "fallbacks", "fallback-model", "`{name}` is not a permitted fallback for `{model}`: 400.")
                name = self.model_of(model)
                if name and name in seen:
                    self.add("HIGH", "fallback-model", model.line, f"`{name}` stands twice in `fallbacks`: 400.", r)
                seen.add(name)
            other = [k for k in entry.value if k not in ("model", "max_tokens", "thinking", "output_config", "speed")]
            if other:
                self.add("HIGH", "fallback-model", entry.value[other[0]].line or entry.line, f"An entry of `fallbacks` takes `model`, `max_tokens`, `thinking`, `output_config`, and `speed`. `{other[0]}` returns 400.", r)

    # ---------------------------------------------------------------- async tools and resumable messages

    def async_tools(self, r):
        tools, items = tools_of(r)
        wait = next((t for t in items if kind_of(t).startswith("wait_")), None)
        results = [d for d in dicts(r.get("messages")) if kind_of(d) == "tool_result" and d.get("status") is not None]
        for result in results:
            status = result.get("status")
            if result.get("is_error") is not None:
                self.add("HIGH", "async-tools", status.line, "`status` and `is_error` in one `tool_result` return 400. Keep `status`, and use `failed` for an error.", r)
            if status.kind == "str" and status.value not in ("running", "completed", "failed"):
                self.add("HIGH", "async-tools", status.line, f"`status` of a `tool_result` is `running`, `completed`, or `failed`. `{status.value}` returns 400.", r)
        running = next((d.get("status") for d in results if d.get("status").text() == "running"), None)
        mark = wait or running
        if mark is None:
            return
        line = mark if mark is running else wait.get("type") or wait
        self.lacking(r, "async_tools", line, "async-tools", "{model} does not support async tools: 400. Answer the call with one final result, or use Claude Opus 4.8 or a Claude 5 model.")
        if r.kind == "batch":
            self.add("HIGH", "async-tools", line.line, "Async tools are not available in a batch: the request ends with an `errored` result. Send it outside a batch.", r)
        if getattr(r, "runner", False):
            self.add("MEDIUM", "async-tools", line.line, "The tool runner of the SDK does not support async tools. Write the tool loop yourself.", r)
        if running is not None:
            if wait is None and tools is not None and tools.kind == "list" and not tools.opened and len(items) == len(tools.value):
                self.add("HIGH", "async-tools", running.line, "A running result needs the wait tool in `tools`: 400. Add `{\"type\": \"wait_20261101\", \"name\": \"wait\"}` to every request of the conversation.", r)
            if r.get("compaction") is not None:
                self.add("HIGH", "async-tools", r.get("compaction").line, "`compaction` with a running result in `messages` returns 400. Use the `compact_20260112` edit in `context_management`.", r)
        if wait is None:
            return
        extra = next((k for k in wait.value if k in ("strict", "defer_loading", "allowed_callers", "input_examples", "eager_input_streaming")), None)
        if extra:
            self.add("HIGH", "async-tools", wait.get(extra).line, f"The wait tool with `{extra}` returns 400. Of the optional fields it takes only `cache_control`.", r)
        twin = next((t for t in items if t is not wait and (t.get("name") or NOTHING).text() == "wait"), None)
        if twin:
            self.add("HIGH", "async-tools", twin.get("name").line, "The wait tool is always called `wait`, so this tool needs another name: 400.", r)
        advisor = next((t.get("model") for t in items if kind_of(t).startswith("advisor_") and t.get("model") is not None), None)
        name = self.model_of(advisor)
        if name and "async_tools" not in TABLE["models"].get(name, {"features": ()})["features"]:
            self.add("HIGH", "async-tools", advisor.line, f"`{name}` cannot be the advisor in a request with async tools: 400.", r)

    def resumable(self, r):
        minutes = r.get("server_timeout_minutes")
        if minutes is not None and minutes.kind == "num" and not 15 <= minutes.value <= 60:
            self.add("HIGH", "resumable-messages", minutes.line, f"`server_timeout_minutes` is an integer from 15 to 60, not {minutes.value}.", r)
        value = r.get("resumption")
        if value is None or value.kind != "dict" or (value.get("type") or NOTHING).text() not in (None, "enabled"):
            return
        if r.kind == "batch":
            token = value.get("token") is not None
            self.add("HIGH" if token else "MEDIUM", "resumable-messages", value.line, "A batch request with a resumption token fails." if token else "Resumable Messages are not available in a batch: the request runs without them and gets no token.", r)
            return
        self.lacking(r, "resumable", value, "resumable-messages", "{model} cannot continue an unfinished block, so a stop at `max_tokens` gets no resumption token.", "MEDIUM")
        blocked = "an output format" if r.get("output_config", "format") is not None else "a strict tool" if any((t.get("strict") or NOTHING).value is True for t in tools_of(r)[1]) else ""
        if blocked:
            self.add("MEDIUM", "resumable-messages", value.line, f"A request with {blocked} gets no resumption token at `max_tokens`. Keep the handling of a cut-off answer.", r)
        if r.kind == "messages" and value.get("token") is None and not re.search(r"stop_?details|resumption[_.]?(?:token|middleware)|Resum\w*Middleware|auto_?resum", self.file.text, re.I):
            self.add("MEDIUM", "resumable-messages", value.line, "Resumable Messages are switched on, and nothing in this file reads the token in `stop_details.resumption`. A cut-off answer stays cut off.", r, once=True)

    # ---------------------------------------------------------------- the rest

    def system_messages(self, r):
        messages = r.get("messages")
        items = messages.items() if messages is not None else []
        for index, item in enumerate(items):
            if item.kind != "dict" or (item.get("role") or NOTHING).text() != "system":
                continue
            content, effort = item.get("content"), item.get("output_config", "effort")
            empty = content is not None and content.value in ([], "")
            if r.kind == "wrapper":
                return
            if effort is not None:
                self.lacking(r, "message_effort", effort, "system-message", "{model} has no effort setting for single messages. Set `output_config.effort` of the request.")
            if empty:
                continue
            if index == 0 and not messages.opened:
                known = any(m.known for m in r.models)
                self.add("HIGH" if known and item.sure else "MEDIUM", "system-message", item.line, "`messages` starts with the role `system`, which returns 400. The instruction belongs into the field `system` of the request.", r)
            else:
                self.lacking(r, "system_messages", item, "system-message", "{model} does not take the role `system` inside `messages`: 400. Use the field `system` of the request.")
            return

    def budgets(self, r):
        geo = r.get("inference_geo")
        if geo is not None:
            self.lacking(r, "inference_geo", geo, "inference-geo", "{model} does not know `inference_geo` and returns 400. It starts with Claude 4.6.")
        budget = r.get("output_config", "task_budget")
        if budget is None:
            return
        self.lacking(r, "task_budget", budget, "task-budget", "{model} is not in the list of models with task budgets. Leave `task_budget` out, or use another model.", "MEDIUM")
        total = budget.get("total")
        if total is not None and total.kind == "num" and total.value < 20_000:
            self.add("HIGH" if total.sure else "MEDIUM", "task-budget", total.line, f"`task_budget.total` is {total.value}, and the minimum is 20,000: 400.", r)

    def connector(self, r):
        servers = r.get("mcp_servers")
        tools, items = tools_of(r)
        if servers is None or servers.kind != "list" or servers.opened or "mcp-client-2025-04-04" in self.betas or re.search(r"tool_?addition", self.file.text, re.I):
            return
        named = [((s.get("name") or NOTHING).text(), s) for s in servers.items() if s.kind == "dict"]
        complete = tools is None and not r.params.opened or tools is not None and tools.kind == "list" and not tools.opened and len(items) == len(tools.value)
        if not named or not complete or r.get("resumption", "token") is not None:
            return
        used = [(t.get("mcp_server_name") or NOTHING).text() for t in items if kind_of(t) == "mcp_toolset"]
        for name, server in named:
            if name and None not in used and used.count(name) != 1:
                self.add("HIGH", "mcp-connector", server.line, f"The MCP server `{name}` " + ("has no `mcp_toolset` in `tools`" if not used.count(name) else "stands in more than one `mcp_toolset`") + ". The API wants exactly one for each server and rejects the request.", r)

    def needed_betas(self, r):
        """A field that the API knows only with a beta header, in a project that names no such header."""
        if r.kind == "wrapper" or any(v is not None and v.kind not in ("list", "dict", "str") or v is not None and v.opened for v in (r.get("betas"), r.get("extra_headers"))):
            return
        wanted = [(field, r.get(*field.split(".")), *entry) for field, entry in TABLE["beta_fields"].items()]
        display = r.get("thinking", "display")
        if display is not None and display.kind == "str":
            wanted += [(f"display: {display.value}", display, *entry) for entry in [TABLE["beta_values"].get(f"display: {display.value}")] if entry]
        for part in [*tools_of(r)[1], *dicts(r.get("context_management", "edits"))]:
            entry = TABLE["beta_values"].get(kind_of(part))
            if entry:
                wanted.append((kind_of(part), part.get("type"), *entry))
        for field, value, prefix, header in wanted:
            if value is None or r.kind == "batch" and field == "fallbacks" or any(b.startswith(prefix) for b in self.betas):
                continue
            certain = value.sure and r.kind in ("messages", "batch") and not r.params.opened
            self.add("HIGH" if certain else "MEDIUM", "beta-missing", value.line or r.line, f"`{field}` is in beta, and nothing here sends its header, so the API returns 400. Add `{header}` to `betas`" + ("." if certain else ", unless the header is added elsewhere."), r)

    def short_prefix(self, r):
        """A cache marker behind so little text that the prefix cannot reach the minimum of the model."""
        system, (tools, _) = r.get("system"), tools_of(r)
        if system is None or r.kind != "messages" or r.params.get("cache_control") is not None or len(r.models) != 1 or not r.models[0].known or r.bedrock:
            return
        blocks = system.items() if system.kind == "list" and not system.opened else []
        marked = [n for n, b in enumerate(blocks) if b.kind == "dict" and b.get("cache_control") is not None]
        if not marked or tools is not None:
            return
        texts = [b.get("text") for b in blocks[:marked[-1] + 1]]
        if any(t is None or t.kind != "str" or not t.value.isascii() for t in texts):
            return
        size, least = sum(len(t.value) for t in texts), r.models[0].facts["cache_min"]
        if size < least * 2 and not any(d.get("cache_control") is not None for d in dicts(r.get("messages"))):
            self.add("LOW", "cache-minimum", blocks[marked[-1]].get("cache_control").line, f"The text up to this marker has {size} characters, and `{r.models[0].base}` caches a prefix only from {least:,} tokens on. Nothing is cached, and the API does not say so.", r)


def listing(names):
    shown = [f"`{n}`" for n in names]
    return ", ".join(shown[:-1]) + " or " + shown[-1] if len(shown) > 1 else "".join(shown)
