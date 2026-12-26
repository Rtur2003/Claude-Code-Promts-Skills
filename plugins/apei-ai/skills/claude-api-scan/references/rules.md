# Rules, replacements, and sources

Read this when you fix a finding of `claude-api-scan`. The state is 24 December 2026; `scripts/models.json` has the values per model.

The last line of a scan names the page behind each rule. `scan_api.py --models` prints prices, limits, and dates.

## What each model accepts

| Model | `budget_tokens` | Thinking off | Other `temperature`, `top_p`, `top_k` | Prefill | Forced `tool_choice` | Edited history with thinking |
|---|---|---|---|---|---|---|
| Fable 5.2, Mythos 5.2 | 400 | 400 | 400 | 400 | 400 | 400 |
| Opus 5.6, Sonnet 5.6 | 400 | 400 | 400 | 400 | 400 | 400 |
| Fable 5.1, Mythos 5.1 | 400 | 400 | 400 | 400 | 400 | can be 400 (Mythos: 400) |
| Fable 5, Mythos 5 | 400 | 400 | 400 | 400 | works | works |
| Opus 5.5 | 400 | 400 | 400 | 400 | 400 | can be 400 |
| Sonnet 5.5 | 400 | only `between_tools` | 400 | 400 | 400 | can be 400 |
| Haiku 5.5, Opus 5 | 400 | effort `high` or lower | 400 | 400 | works | Haiku: can be 400 |
| Sonnet 5, Opus 4.8, Opus 4.7 | 400 | works | 400 | 400 | works | works |
| Opus 4.6, Sonnet 4.6 | deprecated | works | works | 400 | works | works |
| Opus 4.5, Haiku 4.5 | needed for thinking | works | works | works | works | works |

"Works" for sampling holds for API version 2023-06-01. [Version 2026-10-21](https://platform.claude.com/docs/en/api/migration-2026-10-21) drops the three parameters for every model.

The newer parts of the API, by model ([async tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/async-tools), [resumable messages](https://platform.claude.com/docs/en/build-with-claude/resumption-requests), [system messages](https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages), [task budgets](https://platform.claude.com/docs/en/build-with-claude/task-budgets), [cache minimum](https://platform.claude.com/docs/en/build-with-claude/prompt-caching#cache-limitations), [batches](https://platform.claude.com/docs/en/build-with-claude/batch-processing)):

| Model | Default effort | Cache from | Async tools, resumable | Role `system` in `messages` | Task budget | Most output in a batch, with the beta |
|---|---|---|---|---|---|---|
| Fable and Mythos 5 to 5.2 | high | 512 | yes | yes | yes | 128,000 |
| Opus 5.6, Sonnet 5.6 | medium | 512 | yes | yes | yes | 128,000 |
| Opus 5.5, Haiku 5.5 | medium | 512 | yes | yes | yes | 300,000 |
| Opus 5, Sonnet 5.5 | high | 512 | yes | yes | yes | 300,000 |
| Opus 4.8 | high | 1,024 | yes | yes | yes | 300,000 |
| Sonnet 5 | high | 1,024 | yes | no | no | 300,000 |
| Opus 4.7 | high | 2,048 | no | no | yes | 300,000 |
| Opus 4.6 | high | 4,096 | no | no | no | 300,000 |
| Sonnet 4.6 | high | 1,024 | no | no | no | 300,000 |
| Opus 4.5 | high | 4,096 | no | no | no | 64,000 |
| Haiku 4.5 | none | 4,096 | no | no | no | 64,000 |

Claude 4.7 and every later model count with a [newer tokenizer](https://platform.claude.com/docs/en/build-with-claude/token-counting): the same text gives about 30% more tokens. Limits and budgets measured on an older model need new numbers.

## Thinking and effort

Source: [thinking configuration](https://platform.claude.com/docs/en/build-with-claude/thinking/reference/configuration), [effort](https://platform.claude.com/docs/en/build-with-claude/effort).

| Rule | Replace with |
|---|---|
| `budget-tokens` | `thinking: {"type": "adaptive"}` or no `thinking` at all, plus `output_config: {"effort": ...}` |
| `budget-size` | At least 1,024, and less than `max_tokens` |
| `adaptive-unsupported` | Opus 4.5 and Haiku 4.5 take `{"type": "enabled", "budget_tokens": N}` |
| `thinking-disabled` | Leave `thinking` out and lower the effort. For Sonnet 5.5, `{"type": "between_tools"}` |
| `effort-level` | A level that the model has: `xhigh` starts with Opus 4.7, and Haiku 4.5 has none |
| `beta-missing` | Send the beta header that the message names |

## Output

| Rule | Replace with | Source |
|---|---|---|
| `prefill` | `output_config.format` with a JSON schema, or the instruction in the user message | [structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) |
| `output-format` | `output_format` became `output_config.format` | the same |
| `citations-with-format` | One of the two: citations or a fixed format | the same |
| `strict-schema` | `additionalProperties: false` on every object, no unsupported keywords, no recursion | [schema rules](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules) |
| `first-block` | `next(b.text for b in response.content if b.type == "text")` | [thinking](https://platform.claude.com/docs/en/build-with-claude/thinking/reference/configuration) |
| `unchecked-stop-reason` | Handle `max_tokens`, `refusal`, `model_context_window_exceeded`, and `schema_enforcement_failed` before you use the text | [stop reasons](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons) |
| `long-request` | Stream. The SDKs refuse a plain request that could take longer than ten minutes, from about 21,333 output tokens | [errors](https://platform.claude.com/docs/en/api/errors) |
| `asks-for-reasoning` | Ask for a short explanation of the result, or read summarized thinking | [thinking](https://platform.claude.com/docs/en/build-with-claude/thinking/reference/configuration) |

## Tools

| Rule | Replace with | Source |
|---|---|---|
| `forced-tool-choice` | `tool_choice: {"type": "auto"}`, the instruction in the prompt, and `strict: true` for the format. For plain extraction, `output_config.format` without a tool | [define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools#forcing-tool-use) |
| `computer-tool-version` | `computer_toolset_20260801` on the Claude API; Bedrock still takes `computer_20251124` for some models | [computer use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool#earlier-tool-versions) |
| `toolset-field` | Only `configs`, `cache_control`, and `allowed_callers` in a toolset entry | the same |
| `deferred-tools` | At least one tool without `defer_loading`, and no `cache_control` on a deferred one | [tool search](https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool) |
| `async-tools` | A running result needs `{"type": "wait_20261101", "name": "wait"}` in `tools`, and carries `status` without `is_error`. Not in a batch, and not with the tool runner | [async tool errors](https://platform.claude.com/docs/en/agents-and-tools/tool-use/async-tool-errors) |
| `advisor-model` | An advisor from the row of your model. The advisor is at least as capable as the model that asks | [advisor tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/advisor-tool#model-compatibility) |
| `mcp-connector`, `mcp-server-name` | Exactly one `mcp_toolset` for each server, and a name of letters, digits, `_`, and `-` | [MCP connector](https://platform.claude.com/docs/en/agents-and-tools/mcp-connector#validation-rules) |

## Refusals and cut-off answers

| Rule | Replace with | Source |
|---|---|---|
| `fallback-model` | At most three permitted models, each once, in the order below; or `"default"` with the header `server-side-fallback-2026-07-01` | [fallback models](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback/reference/fallback-models#permitted-fallback-models) |
| `resumable-messages` | Read the token in `stop_details.resumption`, and send it back. A request with an output format or a strict tool gets no token at `max_tokens` | [resumption](https://platform.claude.com/docs/en/build-with-claude/resumption-requests) |

| Model of the request | Permitted fallbacks |
|---|---|
| Fable 5.2 | Fable 5.1, Opus 5, Opus 4.8 |
| Fable 5.1, Fable 5 | Opus 5, Opus 4.8 |
| Opus 5.6 | Opus 5.5, Opus 5, Opus 4.8 |
| Opus 5.5 | Opus 5, Opus 4.8 |
| Opus 5 | Opus 4.8 |
| Sonnet 5.6 | Sonnet 5.5, Sonnet 5 |
| Sonnet 5.5 | Sonnet 5 |
| Haiku 5.5 | none: retry in your own code |

## Request fields

| Rule | Replace with | Source |
|---|---|---|
| `system-message` | The field `system` for the first instruction. The role `system` inside `messages` only later in the conversation, on a model that has it | [system messages](https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages#limitations) |
| `inference-geo` | Leave it out before Claude 4.6 | [data residency](https://platform.claude.com/docs/en/manage-claude/data-residency) |
| `task-budget` | A `total` of at least 20,000, on a model from the table | [task budgets](https://platform.claude.com/docs/en/build-with-claude/task-budgets) |
| `max-tokens-limit` | The limit of the model. In a batch, `output-300k-2026-03-24` raises it for some models | [batches](https://platform.claude.com/docs/en/build-with-claude/batch-processing) |

## History and cache

| Rule | Replace with | Source |
|---|---|---|
| `dropped-thinking` | Append `response.content` unchanged | [prefix checks](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks) |
| `history-trimming` | Server-side compaction or context editing, or start a new conversation from a summary | the same |
| `volatile-prefix` | Move dates, ids, and user names behind the last `cache_control` marker | [prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) |
| `cache-breakpoints` | At most four markers: tools, system, history | the same |
| `cache-minimum` | A longer stable prefix, or no marker. Below the minimum nothing is cached, and there is no error | [cache limitations](https://platform.claude.com/docs/en/build-with-claude/prompt-caching#cache-limitations) |

## Models and money

`old-price` compares a price table in your source with the [price page](https://platform.claude.com/docs/en/about-claude/pricing). Prices per token, per thousand, or per million fit, and so do batch, fast, and US-only prices; only a row that fits none of them is reported. `wrong-tokenizer` means that `tiktoken` or a similar package counts tokens for Claude: use `messages.count_tokens`.

`retired-model` and `deprecated-model` come from the [deprecation page](https://platform.claude.com/docs/en/about-claude/model-deprecations), with the date and the successor it names. `unknown-model` means that the id is newer than the table or misspelled: look it up, and do not "correct" it from memory.
