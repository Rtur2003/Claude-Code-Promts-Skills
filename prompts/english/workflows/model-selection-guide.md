# Model Selection Guide

> **Current Lineup** | **Effort Levels** | **API Changes** | **Prompt Notes per Model**

**Use this when:** choosing a Claude model or effort level for a coding task or an application, moving code off a retired model, or finding out why a request that used to work returns 400.
**Skip to:** [Models](#current-models-december-2026) · [Which model](#which-model-for-which-task) · [Effort](#effort-levels) · [API changes](#api-behavior-changes) · [Notes per model](#prompt-notes-per-model)

Checked on 24 December 2026 against the [models overview](https://platform.claude.com/docs/en/models/overview), [deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations), [pricing](https://platform.claude.com/docs/en/about-claude/pricing), and the [Claude Code model page](https://code.claude.com/docs/en/model-config). No request was sent to the API for this page: every "400" is what the documentation says.

## Role

You pick the model and effort level that finish the task at the lowest total cost. Judge cost per finished task, not per request.

## Protocol: SELECT

```
S → SCOPE     — Planning, execution, or bulk mechanical work?
E → ELECT     — Pick the model for that scope from the table below
L → LEVEL     — Set effort: start at medium, raise it only where results improve
E → ECONOMIZE — Compare cost per finished task, retries included
C → CHECK     — Measure on real requests before you lock a default
T → TUNE      — Set effort again when the model changes
```

## Current models (December 2026)

| | Opus 5.6 | Sonnet 5.6 | Haiku 5.5 | Fable 5.2 |
|---|---|---|---|---|
| API ID | `claude-opus-5-6` | `claude-sonnet-5-6` | `claude-haiku-5-5` | `claude-fable-5-2` |
| $/MTok in / out | 4 / 20 | 2 / 10 | 0.10 / 0.50; 0.50 / 2.50 when the prompt passes 100K tokens | 8 / 40 |
| Cache read, share of input price | 5% | 5% | 10% | 2.5% |
| Thinking | always on | always on | on; can be off at `high` or lower | always on |
| Default effort, API | `medium` | `medium` | `medium` | `high` |
| Default effort, Claude Code | `medium` | `medium` | `medium` | `medium` |
| 30-day data retention required | yes | no | no | yes |
| Knowledge cutoff | Oct 2026 | Oct 2026 | Jun 2026 | Jun 2026 |
| Retires not before | 21 Dec 2027 | 21 Dec 2027 | 7 Oct 2027 | 9 Nov 2027 |

- All four: 1M context, 128K output, text and image input. Batch requests cost half.
- Mythos 5.2 (`claude-mythos-5-2`) matches Fable 5.2 in capability and price and is open to verified organizations only.
- Claude 4.7 and later count roughly 30 to 35% more tokens for the same text than 4.6 and Haiku 4.5. Raise token limits you copied from older code.
- An image takes up to 2,576 px on the long edge and 4,784 tokens on 4.7 and later; older models stop at 1,568 for both. Scale screenshots down when detail does not matter.

### Aliases and starting models in Claude Code

| Alias | Resolves to |
|---|---|
| `opus`, `best` | Opus 5.6 |
| `sonnet` | Sonnet 5.6 |
| `haiku` | Haiku 5.5 on the Anthropic API, **Haiku 4.5** on Bedrock, Vertex, Foundry, Claude Platform on AWS, and Claude Models on Google Cloud |
| `fable` | Fable 5.2 |
| `opusplan` | Opus in plan mode, Sonnet for the work |

New sessions start on Opus 5.6, with three exceptions: Enterprise plans start on Opus 5.5 until an admin allows 5.6, Microsoft Foundry starts on Sonnet 5.6, and so does a `claude setup-token` login in CI. Opus 5.6 and Sonnet 5.6 need Claude Code 2.1.354 or later.

## Which model for which task

| Task | Model | Effort | Move when |
|---|---|---|---|
| Architecture, multi-file feature, hard bug | **Opus 5.6** | `medium`, then `high`, `xhigh` | Fable 5.2 only after `xhigh` still fails your check |
| Well-specified feature or fix | **Sonnet 5.6** | `medium` | up to Opus when the result needs rework |
| Bulk edits, classification, extraction | **Haiku 5.5** | `low` or `medium` | up when the error rate matters; keep prompts under 100K tokens |
| Longest and hardest work, after Opus fell short | **Fable 5.2** | `high` | back to Opus when both pass |
| Plan first, then implement | **`opusplan`** | default | |

- **Raise effort before you change the model.** Change one thing at a time, so you know which one helped.
- **Half the token price is not half the cost.** Sonnet 5.6 reads more: Anthropic reports it about 10% dearer than Sonnet 5.5 at default levels in Claude Code. On FrontierCode 2.0 it scores 42% at `low` and 47% at `medium`; Opus 5.6 scores 56% at `medium` ([launch post](https://www.anthropic.com/claude-opus-5-6-and-sonnet-5-6)).
- **Work with a real check can run cheap first.** `low` first, then only the failures again at `high`: about 40% cheaper at the same pass rate in [Anthropic's cost guide](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence#re-run-failures-at-higher-effort).
- **One model per conversation.** Prompt caches belong to one model, so a switch pays for the whole prefix again.
- **Pin subagents on purpose.** `CLAUDE_CODE_SUBAGENT_MODEL` sets the default for subagents that name no model. `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` applies it to all of them, Explore and Plan included.

## Effort levels

| Level | Use for |
|---|---|
| `low` | Latency, simple scoped tasks, cheap subagents |
| `medium` | The starting point for most work |
| `high` | The first try was not good enough |
| `xhigh` | Hard coding and long agentic runs |
| `max` | Correctness far outweighs cost. Measure it first |

- `high` is the API default on every other model that supports effort, Sonnet 5.5 included. In Claude Code, Opus 4.7 starts at `xhigh`, and the models older than Opus 5.5 at `high`.
- No `xhigh` on Opus 4.6 and Sonnet 4.6. No effort at all on Haiku 4.5 and Sonnet 4.5.
- The same level name is not the same spend on another model. A level saved for Opus 5.5 does not carry over to 5.6.

### Set it in Claude Code

The first source that has a value wins: `CLAUDE_CODE_EFFORT_LEVEL`, then `/effort` or the `/model` picker, then `--effort`, then settings, then the model's default.

```json
{
  "modelSettings": {
    "claude-opus-5-6": { "effortLevel": "high" },
    "claude-sonnet-5-6": { "effortLevel": "medium", "maxEffortLevel": "high" }
  }
}
```

- **Trap:** in `~/.claude/settings.json` a top-level `effortLevel` is ignored for Opus 5.5, Sonnet 5.5, Haiku 5.5, Fable 5.2, and newer. Use `modelSettings` there. The top-level key does work in project, local, and managed settings and with `--settings`.
- Settings accept `low` to `xhigh`. `max` needs `/effort`, `--effort`, or the environment variable.
- `maxEffortLevel` caps every route to a higher level, in any settings file. The lowest cap wins; managed settings make it binding.
- A skill or subagent sets its own level with `effort:` in its frontmatter.
- `ultrathink` in a prompt you type raises that one turn to `xhigh` and leaves the session level alone. "Think hard" does nothing.
- `ultracode` is a switch, not a level: Claude plans dynamic workflows for substantive tasks. `/effort ultracode` and the setting leave the level alone; `--effort ultracode` also sets `xhigh`.

## Claude Code model config

Order, first match wins: `/model`, `--model`, `ANTHROPIC_MODEL`, `model` in settings, `ANTHROPIC_DEFAULT_MODEL`. `/model` + Enter also saves the choice for later sessions; press `s` in the picker for this session only.

```json
{
  "model": "opus",
  "fallbackModel": ["claude-sonnet-5-6", "claude-haiku-5-5"],
  "env": { "CLAUDE_CODE_SUBAGENT_MODEL": "haiku" }
}
```

- `fallbackModel`: up to three models, tried when the main one is overloaded or unavailable. Rate limits and authentication errors don't trigger it. The next message tries the main model again.
- A request that a safety classifier flags moves to another model by category, and **the session stays on that model** until you run `/model`. `"switchModelsOnFlag": false` makes Claude Code ask first.
- Fast mode (`/fast`): the same model, faster, at a higher price. On the Anthropic API it covers Fable 5.2, Opus 5.5, and Opus 5; Opus 5.6 has it only on Google Cloud.
- Claude Code's `/advisor` turns off from 5 January 2027. The API's `advisor_20260301` tool is a separate beta and stays.
- Teams: `availableModels` with `enforceAvailableModels`, `modelPicker`, and `modelPricing`.
- Automatic compaction starts near 400K tokens on models with a native 1M window. `/autocompact 1M` moves it; requests then get larger and dearer.

## Retired and older models

| Retired model | Date |
|---|---|
| Sonnet 4.5 (`claude-sonnet-4-5-20250929`) | 30 Nov 2026 |
| Opus 4.1 (`claude-opus-4-1-20250805`) | 5 Aug 2026 |
| Opus 4, Sonnet 4 (`claude-opus-4-20250514`, `claude-sonnet-4-20250514`) | 15 Jun 2026 |
| Haiku 3 (`claude-3-haiku-20240307`) | 20 Apr 2026 |
| Sonnet 3.7, Haiku 3.5 | 19 Feb 2026 |
| Everything older: Claude 3 Opus, 3.5 Sonnet, 2.x, Instant | before that |

**Deprecated:** Opus 4.5 retires on 22 January 2027; Mythos Preview has no date yet. Move Opus 4.5 to 5.6 or 5.5.

**Active, with a newer version out:** Fable 5, 5.1; Mythos 5, 5.1; Opus 4.6, 4.7, 4.8, 5, 5.5; Sonnet 4.6, 5, 5.5; Haiku 4.5 (its "not sooner than" date, 15 October 2026, has passed).

Retirement dates here are for Anthropic-operated platforms, where a retired ID returns an error. Bedrock and Google-managed Vertex keep their own dates; Opus 4.1 stays on Bedrock until 8 January 2027. IDs of 4.6 and later take no date suffix: `claude-opus-5-6-20261221` does not exist.

`/claude-api migrate` changes model, parameters, and prompts together. `claude-api-scan` finds the request shapes below in a repository without a model call.

## API behavior changes

"5.5 and 5.6" means Opus and Sonnet.

### The request fails

| What breaks | Where | Do this instead |
|---|---|---|
| `thinking: {type: "enabled", budget_tokens}` | 4.7 and later, Sonnet 5 and later, Haiku 5.5, all Fable and Mythos 5. Deprecated on Opus 4.6 and Sonnet 4.6, and still **required** for thinking on Opus 4.5 and Haiku 4.5, where `adaptive` is the 400 | `{type: "adaptive"}` or omit it, plus `output_config.effort` ([types by model](https://platform.claude.com/docs/en/build-with-claude/thinking/reference/configuration#thinking-types-by-model)) |
| `thinking: {type: "disabled"}` | Opus 5.5 and 5.6, Sonnet 5.5 and 5.6, all Fable and Mythos. Opus 5 and Haiku 5.5 accept it at `high` or lower | Omit it and lower effort. Sonnet 5.5 has `{type: "between_tools"}`; every other model rejects that value |
| `temperature`, `top_p`, `top_k` | API version `2026-10-21`: every model. Version `2023-06-01`, 4.7 and later: only `temperature` 1 or `top_p` 0.99 pass, `top_k` never. Both together: every model | Delete them and steer in the prompt |
| `tool_choice` of type `any` or `tool` | Fable and Mythos 5.1 and 5.2, 5.5 and 5.6; also in token counting and batches | `auto`, a sentence that names the tool, and `strict: true`; or `output_config.format`. Handle a reply without a tool call |
| Last message has role `assistant` (prefill) | 4.6 and later | Structured outputs, or say it in the user turn |
| Edited history with thinking blocks: a trimmed or reworded message, a changed `system` or `tools` | 400 on Fable 5.2, Mythos 5.1 and 5.2, Opus 5.6, Sonnet 5.6. Possible on Fable 5.1, Opus 5.5, Sonnet 5.5, Haiku 5.5 | Append only. New rules go into a `role: "system"` message inside `messages`; shorten with [server compaction](https://platform.claude.com/docs/en/build-with-claude/compaction) ([prefix checks](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks)) |
| `nullable`, `x-*` keys in a strict or `output_config.format` schema | Opus 5.6, Sonnet 5.6; accepted before | `"type": ["string", "null"]`; notes go into `description` ([schema rules](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules)) |
| `oneOf`, `not`, `minimum`, `maximum`, `multipleOf`, `maxItems`, recursive `$ref`, missing `additionalProperties: false` in those schemas | all | `anyOf`, enums, range checks in code |
| `citations` together with `output_config.format` | all | One of the two |
| `computer_20251124` | 5.5 and 5.6, Haiku 5.5, Fable and Mythos 5.2. Bedrock still takes it on the 5.5 models and Fable 5.2 | `{"type": "computer_toolset_20260801"}` without `name`, size fields, or beta header |
| `speed: "fast"` | Opus 5.6 on the Claude API, Opus 4.7 and 4.8, every Sonnet and Haiku, every batch request | Drop it, or use Opus 5.5 or Fable 5.2 |
| Effort `xhigh` on 4.6, `max` on Opus 4.5, any effort on Haiku 4.5 | as listed | A supported level |
| Zero data retention with Opus 5.6 or Fable 5.2 | the organization | Opus 5.5 or a Sonnet, unless Anthropic approved it |
| Non-streaming call with `max_tokens` above 21,333 | Python, TypeScript, Go, Ruby, and Rust SDKs refuse to send it | Stream and collect the final message |
| `Extra inputs are not permitted` on `block_binding` | all | Add beta `thinking-binding-controls-2026-08-01` |

### The request works and the result is wrong

| What changes | Where | Do this |
|---|---|---|
| No `thinking` field means **no thinking** | Opus 4.6 to 4.8, Sonnet 4.6 | Send `{type: "adaptive"}` |
| `max_tokens` covers thinking and text | every thinking model | Leave room for both |
| `content[0]` is a thinking block | every thinking model | Pick blocks by `type`; send the whole `content` array back unchanged |
| Thinking text is empty | 4.7 and later | `display: "summarized"`. On 5.6 a summary arrives only when its block ends, so show [thinking titles](https://platform.claude.com/docs/en/build-with-claude/thinking/titles) (beta, streaming only) or another progress sign |
| Effort fell from `high` to `medium` | after a move to Opus 5.5 or 5.6, Sonnet 5.6, or Haiku 5.5 | Set it explicitly |
| Date, UUID, or random value inside `system` or a tool description | all: no cache hits. Models with prefix checks: 400 | Put it into a message |
| Refusal `reasoning_extraction` | Opus 5 and later, Sonnet 5.5 and later, Haiku 5.5, Fable and Mythos 5 | Don't ask for `<thinking>` or a `reasoning` field. Ask for a short explanation |
| Batch output over 128K | needs beta `output-300k-2026-03-24`. Opus and Sonnet from 4.6 to 5.5 and Haiku 5.5 have it; Opus 5.6, Sonnet 5.6, and every Fable and Mythos do not | Split the work, or use a model that has it |

### Stop reasons

Read `stop_reason` before you parse. All of these arrive with HTTP 200 ([table](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons#quick-reference)).

| Value | Do |
|---|---|
| `end_turn`, `stop_sequence` | Use the response |
| `tool_use` | Run the tools, return every result in one user message |
| `max_tokens` | Raise the limit, or resume with [Resumable Messages](https://platform.claude.com/docs/en/build-with-claude/resumption) (beta, 22 December 2026) if `stop_details.resumption` holds a token. The same request with the same limit fails again |
| `pause_turn` | Send the assistant content back to continue |
| `refusal` | Read `stop_details`; retry on a permitted model |
| `model_context_window_exceeded` | Treat as truncated; compact |
| `schema_enforcement_failed` (Opus 5.6, Sonnet 5.6) | Discard it and run none of its tool calls; sending it again can work |
| `compaction` | Keep the block and continue |
| `server_timeout` (beta, resumable messages) | Treat as truncated; resume with the token |

Refusal fallback: `fallbacks: "default"` with beta `server-side-fallback-2026-07-01` retries on the model Anthropic recommends for the category. Haiku 5.5 has no fallback model and is on no model's list of permitted ones ([list](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback/reference/fallback-models)).

### API version `2026-10-21` and the new SDK majors

| Area | Change |
|---|---|
| SDK versions that send it | Python `anthropic` 2, `@anthropic-ai/sdk` 1, Go v2, Java 3, C# 13, PHP 1, Ruby 2 |
| Authentication | Keys go out as `Authorization: Bearer`. Check a proxy that reads `X-Api-Key`; passing `api_key` and `auth_token` together raises |
| Messages | `document` blocks in assistant messages and `citations` in user messages return 400 |
| Removed | Text Completions, client-side `compaction_control`, `betas` on the non-beta Models methods |
| Bedrock | Models before 4.7 reject this version there, so pin the older SDK for them |

Source: [migration guide](https://platform.claude.com/docs/en/api/migration-2026-10-21).

## Prompt notes per model

Add a text only for the model that needs it, and only after you saw the behavior. Each one has a cost, and a line written for one model can hurt the next. Copy the wording from the linked section.

| Model | Seen behavior | Add | Anthropic's measured effect | Remove when |
|---|---|---|---|---|
| Opus 5.6 | Reads too much in document and web research | [Keep research focused](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6#keep-research-focused) | 10 to 33% cheaper, slightly lower on web research evaluations; not for coding | answers miss facts |
| Opus 5.6 | Stops to ask; obeys another agent's warning as a rule | [Unnecessary check-ins](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6#unnecessary-check-ins) | fewer stops, but it follows some system rules less | a rule was skipped; enforce that rule in code |
| Opus 5.6 | Runs slow suites one after another | [Slow-command reminder](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6#slow-commands), sent after a command over 15 s | about 15% less time; in the system prompt only 8% | the suite is fast |
| Sonnet 5.6 | Leaves changes and failures out of its report | [Complete final reports](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-6#final-reports) | fewer omissions, reports 20 to 25% longer | the report comes from a script |
| Sonnet 5.6 | Asks too often, or changes things nobody asked for | [Questions and changes](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-6#questions-and-changes) | helps on office tasks, less on coding | it skips small fixes you wanted |
| Sonnet 5.5 at `low`, Haiku 5.5 at `low` or `medium` | Says done without running a check | [Verify changes](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5#tell-coding-agents-to-verify-their-changes) | checks more often, more tokens | you move to Opus 5 or later, where such lines cause over-checking |
| Fable 5.2 | Ends a long task with a list of what is left | [Finish the whole task](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2#finish-the-whole-task) | about half as many unfinished endings, 30% more output tokens | `/goal` or a Stop hook does the job |
| Fable 5.2 | Treats "never" as absolute, asks for needless approval | [Prune old caution](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2#keep-caution-from-piling-up): write the exception into the rule | no figure given | |
| Opus 5 and later | Double-checks and delegates too much | **Delete** "double-check" and "use a subagent to verify"; state when to [delegate](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5#controlling-subagent-spawning) | fewer tokens, no loss in quality | |

`/doctor prompt-audit` and `/claude-api prompt-audit` look for text written for older models. Both need a model call.

## Remember

> **Judge cost per finished task. A cheaper model that needs three turns is not cheaper.**

Start with Opus 5.6 at `medium`, move well-specified work down to Sonnet 5.6, raise effort before the model, and set effort again whenever the model changes.
