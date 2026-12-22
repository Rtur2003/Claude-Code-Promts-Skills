---
name: deterministic-checks
description: Use before committing, opening a PR, or reporting a task done — when you want ground-truth confirmation there are no conflict markers, live-looking credentials, debug leftovers, untracked TODOs, or oversized files, without spending a model turn re-reading every file yourself.
---

# Deterministic Checks

## Overview

A shell script that scans a repository for five specific, mechanically-detectable problems and reports file:line locations. Zero model cost — it never asks a model to "be careful" about something a regex can already prove.

**Core principle:** If a check can be regex or `wc -c`, it should never be a paragraph of instructions asking the model to look carefully. Reserve judgment calls for the model; hand mechanical checks to the script.

## What it checks

| Check | Catches | Misses (by design) |
|---|---|---|
| Conflict markers | `<<<<<<<`, `=======`, `>>>>>>>` at line start | Markers inside a fenced Markdown block, which are treated as documentation |
| Live-looking credentials | Private keys and tokens from AWS, Anthropic, OpenAI, OpenRouter, GitHub, GitLab, Stripe, Slack, Google, npm, PyPI, Hugging Face, SendGrid, DigitalOcean, and Shopify. The value itself is never printed | Passwords and tokens without a recognizable prefix; obvious placeholders such as `AKIA...EXAMPLE` |
| Debug leftovers | `console.log`, `debugger`, `breakpoint()`, `pdb.set_trace()`, `binding.pry`, `dbg!()`, `var_dump()` | Commented-out lines, `.min.js` files, and languages not listed in `scan.awk` |
| Untracked TODO/FIXME | `TODO`/`FIXME`/`XXX` in source files with no `#123`, `TICKET-123`, or URL on the line | TODOs that reference a ticket, names such as `const TODO = 1`, `.min.js` files, and Markdown files |
| Oversized files | Any file over 5MB, excluding lockfiles and `.min.js` | Those excluded files |

## Usage

```bash
bash ".agents/skills/deterministic-checks/scripts/scan.sh" [path]   # defaults to .
```

Exit code 0 = clean, 1 = findings printed to stdout, 2 = nothing could be scanned: no files, only binary files, or awk failed. Images, archives, and other binary files are checked for size only. UTF-16 files are read when they start with a byte order mark. Needs only bash, awk, and find. In a Git repo it scans tracked + untracked-but-not-ignored files (via `git ls-files`); outside Git it walks the filesystem, skipping `node_modules`, `.git`, `.claude/worktrees`, `dist`, `build`, and `vendor`.

Set `SCAN_NO_GIT=1` when project policy forbids even read-only Git commands. The script then uses the filesystem walk regardless of repository state:

```bash
SCAN_NO_GIT=1 bash ".agents/skills/deterministic-checks/scripts/scan.sh" .
```

**Excluding a path** (e.g. a docs file that intentionally shows conflict-marker syntax):

```bash
SCAN_EXCLUDE='path/to/docs-with-examples\.md' bash ".agents/skills/deterministic-checks/scripts/scan.sh" .
```

`SCAN_EXCLUDE` is an extended regular expression matched against each file path.

## Known false-positive class

A file that documents these patterns outside a fenced block can still match: a security post with a realistic fake key, or test fixtures. Build fake credentials at run time in tests (`"AK" + "IA..."`), and exclude a path with `SCAN_EXCLUDE` when that is not possible. Prefer that over loosening a rule, because a loosened rule also misses real keys.

## When to use vs. when not to

**Use before:** committing, opening a PR, reporting "done" on a task that touched files, merging a branch.

**Don't use for:** language-specific type checking, style/formatting (use the project's linter), security review beyond the credential formats above (use `agents/security-audit-prompt.md` for judgment-requiring review), or as a substitute for tests.

## Wiring it as a hook instead of running it manually

This is also usable as a `Stop` hook so it runs automatically instead of you remembering to invoke it — see the `hooks/hooks.json` pattern in [`agents/hooks-automation-prompt.md`](../../../prompts/english/agents/hooks-automation-prompt.md). The script's exit code 1 does **not** block anything by itself: Claude Code treats it as a non-blocking hook error. To send Claude back to work, the hook must exit 2 with the findings on stderr, and must do nothing when `stop_hook_active` is true:

```bash
#!/usr/bin/env bash
input="$(cat)"
case "$input" in *'"stop_hook_active":true'*|*'"stop_hook_active": true'*) exit 0 ;; esac
findings="$(bash .claude/skills/deterministic-checks/scripts/scan.sh "$CLAUDE_PROJECT_DIR")" && exit 0
printf '%s\n' "$findings" >&2
exit 2
```

## Remember

> This script proves the absence of five specific problems. It proves nothing else. Don't report "clean" as "reviewed" — it's a floor, not a review.
