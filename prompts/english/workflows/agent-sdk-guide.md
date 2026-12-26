# Agent SDK Guide

> **Claude Code as a Library** | **TypeScript & Python** | **Limits and Results**

**Use this when:** building a program that runs Claude Code's agent loop in your own process, or fixing one that ignores its tool list, loads foreign settings, or returns no result.
**Skip to:** [Which tool](#which-tool) · [Minimal agent](#minimal-agent) · [Options](#options-people-get-wrong) · [Results](#read-the-result) · [Before production](#before-production)

Checked on 24 December 2026 against the [SDK docs](https://code.claude.com/docs/en/agent-sdk/overview) and the published packages: `@anthropic-ai/claude-agent-sdk` 0.3.358 (Node 18.14+) and `claude-agent-sdk` 0.2.205 (Python 3.10+). Both are 0.x and release almost daily, so pin the version.

## Role

You build agents on the SDK with the smallest tool set that works, a hard limit on turns and cost, and a result you check before you use it.

## Protocol: BUILD

```
B → BOUNDARY — Is it an agent at all? One API call is cheaper
U → UNDERLAY — Which settings, skills, and memory may it load?
I → INSTRUCT — Preset or own system prompt
L → LIMIT    — tools, permission mode, turns, budget
D → DEPLOY   — Isolation per tenant, tracing, cost per run
```

## Which tool

| Building | Use |
|---|---|
| Classification, extraction, one answer | Messages API with the `anthropic` client |
| An agent that works on files and shells, in Python or TypeScript | **Agent SDK** |
| The same from another language | `claude -p --output-format json` |
| Your own tools only, your own loop | The client SDK's tool runner |
| Long asynchronous agents without your own servers | Managed Agents |

## Minimal agent

```bash
npm install @anthropic-ai/claude-agent-sdk    # needs "type": "module"
uv add claude-agent-sdk
```

```python
import asyncio
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

async def main():
    options = ClaudeAgentOptions(
        tools=["Read", "Glob", "Grep"],
        permission_mode="dontAsk",
        setting_sources=[],
        max_turns=20,
        max_budget_usd=0.50,
    )
    async for message in query(prompt="List functions in src/ that no test calls.", options=options):
        if isinstance(message, ResultMessage):
            if message.subtype != "success" or message.is_error:
                raise SystemExit(f"no result: {message.subtype}")
            print(message.result, message.total_cost_usd)

asyncio.run(main())
```

```typescript
import { query } from "@anthropic-ai/claude-agent-sdk";

for await (const message of query({
  prompt: "List functions in src/ that no test calls.",
  options: {
    tools: ["Read", "Glob", "Grep"],
    permissionMode: "dontAsk",
    settingSources: [],
    maxTurns: 20,
    maxBudgetUsd: 0.5,
  },
})) {
  if (message.type !== "result") continue;
  if (message.subtype !== "success" || message.is_error) throw new Error(`no result: ${message.subtype}`);
  console.log(message.result, message.total_cost_usd);
}
```

Log in with `ANTHROPIC_API_KEY`; the SDK reads no `.env` file. Products for other people may not use claude.ai login without Anthropic's approval. Cloud providers: `CLAUDE_CODE_USE_BEDROCK=1`, `CLAUDE_CODE_USE_VERTEX=1`, `CLAUDE_CODE_USE_FOUNDRY=1`, `CLAUDE_CODE_USE_ANTHROPIC_AWS=1`.

## Options people get wrong

| Option | Trap |
|---|---|
| `allowedTools` / `allowed_tools` | Only approves in advance. The other tools still exist. `tools` limits the set, `disallowedTools` denies |
| `settingSources` / `setting_sources` | Left out, the SDK loads user, project, **and** local settings with their hooks and memory. `[]` loads none; managed policy still applies |
| `systemPrompt` / `system_prompt` | Left out, you get a minimal prompt without Claude Code's safety instructions. `{ type: "preset", preset: "claude_code", append: "..." }` brings them |
| `permissionMode` / `permission_mode` | `dontAsk` for a fixed list, `default` with a callback for case by case. `bypassPermissions` only in a container |
| `canUseTool` / `can_use_tool` | Never sees a call that a rule or mode already approved. To check every call, use a `PreToolUse` hook |
| `env` (TypeScript) | **Replaces** the environment. Write `{ ...process.env, X: "1" }` or `PATH` is gone |
| `maxBudgetUsd` / `max_budget_usd` | An estimate that a run can pass; leave headroom |
| `model`, `effort` | Not set, both follow the defaults of the installed version, which change. Set them |
| Subagents | Add caps through `env`: `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`, `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` |

Permission order: hooks, deny rules, ask rules, permission mode, allow rules, callback. A hook that returns `allow` does not skip deny and ask rules.

## Read the result

| `subtype` | Meaning |
|---|---|
| `success` | Also look at `is_error` before you use `result` |
| `error_max_turns`, `error_max_budget_usd` | Stopped at a limit; the work is unfinished |
| `error_max_structured_output_retries` | The output never matched the schema. There is no valid result |
| `error_during_execution` | See `errors` |

For JSON, pass `outputFormat: { type: "json_schema", schema }` (`output_format` in Python) and read `structured_output`, not `result`. It can be missing on success, so check it.

## Before production

- [ ] One container or VM per tenant. Settings, memory, and transcripts live on disk and are shared otherwise. Set `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`.
- [ ] Transcripts vanish with the container. Attach a session store if you need to resume.
- [ ] Text that the agent reads can contain instructions. Give it no secret it does not need and no way to send data out. The [secure deployment page](https://code.claude.com/docs/en/agent-sdk/secure-deployment) shows a proxy that adds the credentials outside.
- [ ] OpenTelemetry on, `total_cost_usd` logged per run.
- [ ] A test set of real tasks with checks on the result. The `agent-eval` skill builds one; `tool-audit` checks your own tool definitions; `claude-api-scan` finds request shapes that current models reject.

## Remember

> **Limit with `tools`, not with `allowedTools`; choose the setting sources on purpose; and never use a result before you read its `subtype`.**
