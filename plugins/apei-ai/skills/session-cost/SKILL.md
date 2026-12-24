---
name: session-cost
description: Reads local Claude Code transcripts and shows where tokens and money went, by model, subagent, and tool, with repeated commands, huge results, cache misses, and slow calls. Use when Claude Code is expensive or slow, when a usage limit comes too early, or when a session ran in circles.
argument-hint: "[--days 7] [--all-projects] [--session ID]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/read_sessions.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/read_sessions.py" *)
---

# Session cost

`/usage` says how much a session used. This script says why: the same failing command eleven times, one log file of 60,000 tokens that every later request carries along, a cache that was thrown away by a model change. It reads the transcripts that Claude Code keeps on this machine and sends nothing.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/read_sessions.py"                         # this folder, last 30 days
python3 "${CLAUDE_SKILL_DIR}/scripts/read_sessions.py" --days 7 --all-projects
python3 "${CLAUDE_SKILL_DIR}/scripts/read_sessions.py" --session 3f9c1a0b      # one session
python3 "${CLAUDE_SKILL_DIR}/scripts/read_sessions.py" --show-paths            # commands and file names in full
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = read, 2 = no transcript with token counts. `--format json` gives everything as data, `--top 20` longer lists.

Transcripts hold the user's conversations. The output has tool names, counts, sizes, the first word of a command, and file types with a short id. Use `--show-paths` only when the user wants to see which file or command it was, and do not paste that output into an issue or a chat. Do not open the transcripts yourself to look for more.

## Reading the result

| Part | Look for |
|---|---|
| Share of cost | Cache reads above 40%: long conversations. Output above half: long answers or much thinking |
| Subagents | Their share, and whether they run on the expensive model |
| Tool results | Which tool fills the context. Sizes are characters divided by 4 |
| Biggest results | One result of 10,000 tokens is paid again in every request until the next compaction |
| Same call, same result | A loop, or polling by hand |
| Slowest calls | Slow tests and builds. Waiting for a permission counts too |
| Cache misses | Prompt parts that were cached and had to be paid again, with the likely cause |

## What to change

The script prints advice only where a number supports it; the limits are its own, not Anthropic's. In the usual order of effect:

1. **`/clear` between tasks** that do not need each other. A new task in an old conversation pays for the old one.
2. **Stop loops early.** After two identical failures the third attempt needs another approach. If the command in `CLAUDE.md` is wrong, correct it there (skill `enforce-rules`).
3. **Smaller results.** `--quiet`, a line range, `grep` before `cat`, a test runner that prints failures only.
4. **Reading in subagents**, on a cheaper model, with a short report as the result. That keeps the search out of the main conversation; it does not make the search free.
5. **Changes of model, effort, and MCP servers between tasks**, because they can [invalidate the cache](https://code.claude.com/docs/en/prompt-caching#actions-that-invalidate-the-cache).

Change one thing, work as usual for some days, and compare. A cheaper session that needs a second attempt is not cheaper.

## Traps

- **The sum is not a bill.** It is the [list price](https://platform.claude.com/docs/en/about-claude/pricing) of the API. On a subscription it is only a measure of how much was used, and an organization can have other rates.
- **One reply stands in several lines of a transcript**, and again in a resumed or forked session. The script counts it once. Tools that add up all lines report too much.
- **Some steps are missing from the totals of a reply**: the [advisor](https://platform.claude.com/docs/en/agents-and-tools/tool-use/advisor-tool), a compaction on the server, and an attempt that a [fallback model](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback/server-side-fallback/pricing) replaced. The script reads them from `usage.iterations` and prices each at its own model.
- **A pause longer than the cache lives** costs a full rewrite. The [lifetime](https://code.claude.com/docs/en/prompt-caching#cache-lifetime) is an hour for the main conversation on a subscription within its limits, otherwise five minutes.
- **The transcripts are deleted** after 30 days by default (`cleanupPeriodDays`).

## Limits and better tools

- The format is [internal to Claude Code and changes between versions](https://code.claude.com/docs/en/sessions#where-transcripts-are-stored). Unknown lines are skipped and broken ones counted. If the output says that much was left out, do not trust the sums.
- Requests outside the conversation, such as titles or the check of a permission, may be missing from the transcript.
- The price table has a date. After 90 days the script says how old it is. A model without a price is named and left out of the sum.
- `/usage` shows plan limits and attributes use to skills, plugins, and MCP servers, `/context` shows what fills the window now, and `/insights` writes a report on habits. For a team use [OpenTelemetry export](https://code.claude.com/docs/en/monitoring-usage), not transcripts.

## Measured

On 24 December 2026: 17 tests on made-up transcripts, with sums computed by hand from the price page. The price table agrees with that page for every model, and a test compares it with the table of `claude-api-scan`. The field names were compared with transcripts of Claude Code 2.1.295 to 2.1.357, which hold no billed reply, and with public test files of two other projects; the changelog of 2.1.358 names no change of the format. A file of 170 MB with 20,000 requests takes 1.4 seconds. The sums have not been compared with a real invoice.

## Remember

> The expensive part is rarely the answer. It is what every request carries along.
