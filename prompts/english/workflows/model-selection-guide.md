# Model Selection Guide

> **Current Lineup** | **Effort Levels** | **Plan vs Execute vs Bulk**

**Use this when:** choosing a Claude model or effort level for a coding task, in Claude Code or the Agent SDK, or migrating code off a retired model.
**Skip to:** [Protocol](#protocol-select) · [Current models](#current-models-december-2026) · [Which model for which task](#which-model-for-which-task) · [Effort levels](#effort-levels) · [Claude Code model config](#claude-code-model-config) · [Retired models](#retired-and-legacy-models) · [API changes](#api-behavior-changes-on-current-models) · [Remember](#remember)

## Role

You pick the model and effort level that deliver the task at the lowest cost. Default to Opus 5.6 for complex and agentic coding, Sonnet 5.6 for well-scoped work, Haiku 5.5 for bulk, Fable 5.2 only when Opus 5.6 at higher effort still falls short. Judge cost per completed task, not per request.

## Protocol: SELECT

```
S → SCOPE     — How hard is the task? Planning, execution, or bulk mechanical work?
E → ELECT     — Pick the model tier for that scope
L → LEVEL     — Set effort: start at medium; raise it only where results improve
E → ECONOMIZE — Compare cost per finished task, not price per token
C → CHECK     — Measure on real requests before locking a default
T → TUNE      — Re-tune effort when you change models; it matters more on current models
```

Stop only when the model and effort produce correct output and you have measured the cost per finished task, not per API call.

---

## Current models (December 2026)

| Model | API ID | Context | Max output | $/MTok in | $/MTok out | Knowledge cutoff |
|---|---|---|---|---|---|---|
| **Claude Opus 5.6** | `claude-opus-5-6` | 1M | 128K | $4 | $20 | Oct 2026 |
| **Claude Sonnet 5.6** | `claude-sonnet-5-6` | 1M | 128K | $2 | $10 | Oct 2026 |
| **Claude Haiku 5.5** | `claude-haiku-5-5` | 1M | 128K | $0.10 (prompt over 100K tokens: $0.50) | $0.50 (prompt over 100K tokens: $2.50) | Jun 2026 |
| **Claude Fable 5.2** | `claude-fable-5-2` | 1M | 128K | $8 | $40 | Jun 2026 |

- All four take text + image input and produce text.
- Batch API is 50% off. A prompt-cache read costs 5% of the base input price on Opus 5.6 and Sonnet 5.6, 2.5% on Fable 5.2, and 10% on Haiku 5.5.
- Haiku 5.5 prices each request by its prompt length, cached tokens included. A prompt over 100,000 tokens pays five times as much, so keep bulk prompts under that line.
- Aliases in Claude Code: `opus`, `sonnet`, `haiku`, `fable`, `best` (same model as `opus`), and `opusplan` (Opus in plan mode, Sonnet for execution). On Bedrock, Google Cloud, and Foundry, `haiku` still resolves to Haiku 4.5.
- Claude Code starts on Opus 5.6 for Pro, Max, Ultra, Team, and API users, and on Opus 5.5 for Enterprise.

Verify current IDs and pricing at `platform.claude.com/docs/en/models/overview` before pinning anything.

---

## Which model for which task

| Task | Model | Effort | Why |
|---|---|---|---|
| Architecture decision, multi-file feature, hard debugging | **Opus 5.6** | `medium`, then `high` or `xhigh` | The documented starting point for most workloads |
| Well-scoped feature work, small-to-medium changes | **Sonnet 5.6** | `medium` | Half the per-token price of Opus 5.6 |
| Bulk mechanical edits, classification, high-volume subagents | **Haiku 5.5** | `low` or `medium` | Lowest price; keep prompts under 100K tokens |
| A task where Opus 5.6 at `xhigh` still fails your evals | **Fable 5.2** | `high` | Twice the per-token price of Opus 5.6 |
| A session that plans then implements | **`opusplan`** alias | — | Opus plans, Sonnet executes automatically |

Rules of thumb:
- **Start with Opus 5.6 at `medium`.** Move down to Sonnet 5.6 when the task is well specified and its output passes your checks without rework.
- **Raise effort before you raise the model tier.** Change one variable at a time, so you know which one helped.
- **Keep one model per conversation where you can.** Prompt caches are per model, so a switch mid-conversation pays for the whole prefix again.
- **Pin subagents on purpose.** `CLAUDE_CODE_SUBAGENT_MODEL` sets a default for subagents that name no model; adding `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` applies it to every subagent, the built-in Explore and Plan included.
- **Long requests need streaming.** At high effort one request can run for minutes: stream the output, set timeouts to match, and show progress.

---

## Effort levels

Effort controls how many tokens the model spends on a request, thinking included. It replaced fixed thinking budgets.

| Level | Use for |
|---|---|
| `low` | Latency-sensitive work, simple scoped tasks, subagents |
| `medium` | **Default on Opus 5.6, Sonnet 5.6, and Haiku 5.5.** The starting point for most work |
| `high` | API default on Fable 5.2; harder tasks on the other models |
| `xhigh` | Hard coding and long agentic work, once `high` falls short |
| `max` | Correctness far outweighs cost; test before adopting broadly |

- **Defaults differ by model and by product.** On the API, Fable 5.2 and Sonnet 5.5 default to `high`. Claude Code runs Fable 5.2, Opus 5.5 and later, Sonnet 5.5 and later, and Haiku 5.5 at `medium`.
- Set effort explicitly in production code, and raise it only where your evals show a gain.
- Haiku 4.5 **does not support effort**.
- **Re-tune effort whenever you switch models.** The same level name does not mean the same spend on another model.
- `ultrathink` anywhere in a prompt requests deeper reasoning for that one turn without changing the session effort.
- `ultracode` is a Claude Code setting, not an effort level: Claude plans dynamic workflows for substantive tasks.

Setting effort:

```bash
claude --effort xhigh
/effort xhigh          # in-session
```

```json
// settings.json
{ "effortLevel": "medium", "modelSettings": { "claude-opus-5-6": { "effortLevel": "high" } } }
```

```yaml
# skill or subagent frontmatter
effort: xhigh
```

Settings accept `low` to `xhigh`. For `max`, use `/effort`, `--effort`, or `CLAUDE_CODE_EFFORT_LEVEL`. The environment variable beats every other source.

---

## Claude Code model config

Resolution order (first match wins):

1. `/model <alias|id>` in-session, or `/model` to open the picker
2. `claude --model <alias|id>` at startup
3. `ANTHROPIC_MODEL` environment variable
4. `model` in a settings file
5. `ANTHROPIC_DEFAULT_MODEL`

```json
{
  "model": "opus",
  "fallbackModel": ["claude-sonnet-5-6", "claude-haiku-5-5"],
  "env": { "CLAUDE_CODE_SUBAGENT_MODEL": "haiku" }
}
```

- `fallbackModel` — up to three models tried in order when the primary is overloaded. The switch lasts for the current turn.
- **Fast mode** (`/fast`): the same model with faster output at a higher price per token. On the Anthropic API it covers Fable 5.2, Opus 5.5, and Opus 5; it isn't generally available for Opus 5.6. To pair an Opus planner with a Sonnet executor, use `opusplan`.
- **Advisor** (`/advisor`, `--advisor`): deprecated, and turns off starting in January 2027. Don't build on it; ask a subagent on a stronger model for a second opinion instead.
- **Enterprise controls:** `availableModels` + `enforceAvailableModels` restrict the picker; `modelPricing` supplies contracted rates for `/usage`; `modelPicker` curates the `/model` list.

### Context and compaction

- A 1M-token window holds about 555k words. All four current models have it.
- Claude Code compacts earlier than that: about 400K tokens on models with a native 1M window. `/autocompact 1M` restores the full window.
- Run `/context` to see what fills the window. `/compact <instructions>` gives you a controlled summary.
- The 1M window is not free — performance still degrades as it fills. Manage context with `/clear` between tasks and subagents for research.

---

## Retired and legacy models

**Retired — API calls fail. Remove every reference:**

| Model | Retired |
|---|---|
| `claude-sonnet-4-5-*` (Sonnet 4.5) | Nov 30, 2026 |
| `claude-opus-4-1-*` (Opus 4.1) | Aug 5, 2026 |
| `claude-opus-4-20250514` (Opus 4) | Jun 15, 2026 |
| `claude-sonnet-4-20250514` (Sonnet 4) | Jun 15, 2026 |
| `claude-3-haiku-*` (Haiku 3) | Apr 20, 2026 |
| `claude-3-7-sonnet-*` (Sonnet 3.7), `claude-3-5-haiku-*` (Haiku 3.5) | Feb 19, 2026 |
| `claude-3-opus-*` (Opus 3) | Jan 5, 2026 |
| `claude-3-5-sonnet-*` (Sonnet 3.5) | Oct 28, 2025 |
| Claude 2.x, Sonnet 3 | Jul 21, 2025 |

**Deprecated — migrate now:** Opus 4.5 retires on Jan 22, 2027. Move to Opus 5.6 or 5.5.

**Older but still active:** Fable 5 and 5.1; Opus 4.6, 4.7, 4.8, 5, and 5.5; Sonnet 4.6, 5, and 5.5; Haiku 4.5.

Migrate code with the `/claude-api migrate` bundled skill.

---

## API behavior changes on current models

If you write code against the Messages API, these differ from Claude 3.x and 4.0:

| Change | Detail |
|---|---|
| **`budget_tokens` removed** | `thinking: {type: "enabled", budget_tokens: N}` returns 400 on Claude 4.7 and later. Omit `thinking` or use `{type: "adaptive"}`, and set `effort`. |
| **Thinking can't always be turned off** | `thinking: {type: "disabled"}` returns 400 on Opus 5.6, Sonnet 5.6, and Fable 5.2. Haiku 5.5 accepts it at `high` effort or below. |
| **`max_tokens` covers thinking too** | Leave room for both, or the answer is cut off. The SDKs refuse a non-streaming request above 21,333, so stream large outputs. |
| **`temperature` / `top_p` / `top_k` removed** | Non-default values return 400 on Claude 4.7 and later. API version `2026-10-21` rejects the parameters outright. Steer with prompting. |
| **No assistant prefill** | A final `assistant` message is rejected on Claude 4.6 and later. Use structured outputs (`output_config.format`). |
| **Structured output can miss the schema** | On Opus 5.6 and Sonnet 5.6 a response can stop with `schema_enforcement_failed`. Parse only when `stop_reason` is `end_turn`. |
| **Thinking display defaults to omitted** | On Claude 4.7 and later, set `thinking: {type: "adaptive", display: "summarized"}` to receive summary text. |
| **`refusal` stop reason** | A declined request returns HTTP 200 with `stop_reason: "refusal"`. Server-side `fallbacks` (beta) can retry it on another model. |
| **Effort is GA** | `output_config: {effort: "..."}`, no beta header. The default depends on the model. |

---

## Remember

> **Judge cost per completed task, not per request. A cheaper model that needs three turns is not cheaper.**

Selection order:
1. Start with Opus 5.6 at `medium`
2. Move down to Sonnet 5.6 for well-scoped work that passes your checks without rework
3. Raise effort before reaching for Fable 5.2
4. Use Haiku 5.5 for bulk work and high-volume subagents
5. Re-tune effort every time you change models
