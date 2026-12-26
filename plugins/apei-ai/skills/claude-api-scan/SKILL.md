---
name: claude-api-scan
description: Finds Claude API calls that fail or behave differently on current models, such as budget_tokens, temperature, prefill, forced tools, and retired model ids. Use when upgrading a Claude model, when the Messages API answers 400 or 404, or before merging code that calls Anthropic, Bedrock, or Vertex.
argument-hint: "[path ...] [--base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/scan_api.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/scan_api.py" *)
---

# Claude API scan

A new model id is a one-word change, and the request around it was written for the old one. Parameters that were normal in 2025 now return 400, retired ids return 404, and `content[0].text` breaks as soon as the answer starts with a thinking block. This script reads the calls, looks the model up in a dated table, and reports only what that model rejects or does differently.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/scan_api.py"                    # the project
python3 "${CLAUDE_SKILL_DIR}/scripts/scan_api.py" src/ worker.ts     # folders or files
python3 "${CLAUDE_SKILL_DIR}/scripts/scan_api.py" --base main        # calls that this branch touched
python3 "${CLAUDE_SKILL_DIR}/scripts/scan_api.py" --format sarif     # or github, json
python3 "${CLAUDE_SKILL_DIR}/scripts/scan_api.py" --models           # prices, limits, and dates of every model
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, or there was nothing to check. Test folders are left out unless you pass `--tests`. A comment `apei-allow: reason` accepts a finding.

It reads Python, notebooks, JavaScript, TypeScript, Rust, Go, Java, Kotlin, C#, Ruby, PHP, the JSON in `curl` calls, JSON, YAML, TOML, and `.env` files. A file in another language that names a Claude model, or an SDK call that it cannot follow, is listed as not checked, and the exit code is 2. It sends nothing.

## What the findings mean

| Group | Findings |
|---|---|
| Rejected with 400 | `budget-tokens`, `budget-size`, `thinking-disabled`, `between-tools`, `adaptive-unsupported`, `effort-level`, `sampling-parameter`, `forced-tool-choice`, `prefill`, `cache-breakpoints`, `output-format`, `citations-with-format`, `strict-schema`, `computer-tool-version`, `toolset-field`, `deferred-tools`, `beta-missing`, `batch-parameter`, `advisor-model`, `fallback-model`, `async-tools`, `system-message`, `inference-geo`, `task-budget`, `mcp-connector` |
| Model is gone, or not known | `retired-model`, `no-such-model`, `text-completions` (HIGH), `deprecated-model`, `unknown-model` |
| Works, and gives a wrong result | `first-block`, `unchecked-stop-reason`, `dropped-thinking`, `history-trimming`, `asks-for-reasoning`, `resumable-messages`, `old-price`, `wrong-tokenizer` |
| Works, and costs or fails later | `volatile-prefix`, `long-request`, `max-tokens-limit`, `old-beta-header`, `fast-mode`, `cache-minimum` |

HIGH means that the model in the call is known and the documentation states the error. When the model comes from outside the file, the finding is MEDIUM and names the condition, or there is none. Read [references/rules.md](references/rules.md) when you fix a finding: it has the replacement for each rule. The output ends with the documentation page of every rule that it reports.

## How to act

1. Fix HIGH findings of one call together. Half a migration still returns 400.
2. Do not go back to an old model to keep `temperature` or `budget_tokens`. Say in the prompt what the setting was for, and set the depth with `output_config.effort`.
3. For JSON answers, replace the prefill and the "answer only with JSON" line by `output_config.format`, and check `stop_reason` before you parse.
4. Send one real request per changed call before you say it works. The table is right on its date, and your account, region, or gateway can differ. A request costs money, so ask first if nobody approved it.
5. Then compare answers, not only status codes. Defaults for thinking and effort differ between models, and so do length and cost. The skill `agent-eval` scores such a comparison.

## Traps

- **"Tests pass" says little here.** Most test suites mock the client, and a mock accepts every parameter.
- **A retired id can still answer** on Bedrock or on Google's platform, which keep [their own dates](https://platform.claude.com/docs/en/about-claude/model-deprecations). Such findings are MEDIUM for that reason.
- **`temperature: 0` never meant "the same answer every time"**, so removing it loses less than it seems.
- **Wrappers lag.** LangChain, LiteLLM, or a gateway may add `temperature` on its own. The script sees your code, not theirs: look at the request that goes out.
- **An edited history** (cut to the last N messages, or with thinking blocks filtered out) passes on old models and [returns 400 on the newest](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks).
- **The table gets old.** After 90 days the script says so in its output. `scripts/models.json` holds every value, date, and source; update it from the pages listed there.

## Limits and better tools

- Values are followed inside one file: constants, defaults, dictionaries, spreads, simple branches. A model id that arrives from a database, an import, or a request is unknown.
- In Rust, Go, Java, C#, Ruby, and PHP it reads the request where it is written: builders, structs, named arguments, and raw JSON. It does not follow helper functions there, and `first-block` stays MEDIUM.
- `beta-missing` looks at the whole project, so one file that names the header is enough to keep it quiet.
- It does not judge prompts. Anthropic's bundled skill `claude-api` does: `/claude-api migrate` rewrites calls for a chosen model, `prompt-audit` looks at prompt text. This script is the check for CI, for a large code base, and for afterwards.
- Code for OpenAI, Gemini, and other providers is ignored on purpose, including clients that only share the shape of the request.

## Measured

On 24 December 2026:

- 15 public projects not used while writing the rules (8,008 files, among them LangChainGo, Spring AI, LangChain4j, rig, and Aider): 19 HIGH, 9 MEDIUM, 15 LOW, 10 files named as not checked. All 19 HIGH were read, and none is false: 18 retired models and one Text Completions call.
- 113 skill and plugin repositories (47,061 files): 16 HIGH, 19 MEDIUM, 10 LOW. All HIGH are retired models.
- The 99 requests that Anthropic's documentation shows in nine languages: no HIGH. With every model replaced by `claude-haiku-4-5` there are 34, with `claude-opus-5-6` there are 13, and each of the nine languages gives the same ones.

## Remember

> A new model is a new contract. Change the id last, after the calls fit it.
