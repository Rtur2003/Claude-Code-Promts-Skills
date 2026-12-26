---
name: deterministic-checks
description: Scans a repository for conflict markers, live-looking credentials, private files git would take, debug leftovers, untracked TODOs, and oversized files, and prints file and line. Use when asked to check for secrets or leftovers, before a commit or pull request, or before reporting a task done.
argument-hint: "[path ...]"
allowed-tools: Bash(bash "${CLAUDE_SKILL_DIR}/scripts/scan.sh" *)
---

# Deterministic checks

A shell script finds six problems that a pattern can prove, so nobody has to read every file for them. It makes no model call and no network request.

## Run it

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/scan.sh" [folder]                  # defaults to .
bash "${CLAUDE_SKILL_DIR}/scripts/scan.sh" src/a.ts src/b.ts         # only these files
bash "${CLAUDE_SKILL_DIR}/scripts/scan.sh" --format github [folder]  # or json, sarif
```

Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. It needs bash, awk, and find. On Windows, run it in Git Bash.

| Exit code | Meaning |
|---|---|
| 0 | Nothing found in the files it read |
| 1 | Findings on stdout |
| 2 | Nothing could be scanned: no files, only binary files, or awk failed. This is not "clean" |

In a Git repository it reads tracked files and untracked files that are not ignored. Elsewhere it walks the folder and skips `node_modules`, `.git`, `.claude/worktrees`, `dist`, `build`, `vendor`, `.venv`, and `__pycache__`.

## What a finding means

| Finding | What it caught | What to do |
|---|---|---|
| Conflict markers | `<<<<<<<`, `=======`, `>>>>>>>` at the start of a line, outside fenced Markdown | Finish the merge |
| Possible credentials | A private key, one of nearly 100 vendor prefixes, a password in a connection string, a Supabase `service_role` key, a bot token, a wallet phrase, or a long random literal under a name such as `API_SECRET` | If it was ever pushed, replace the key at the vendor first. Deleting the line does not take it back |
| Private file not ignored by git | A key file such as `id_ed25519` or `*.jks`, `.env.local`, or an env file with filled-in secrets | Add it to `.gitignore`. If it is tracked, also `git rm --cached` it and replace the secret |
| Debug leftovers | `debugger`, `breakpoint()`, `pdb.set_trace()`, `binding.pry`, `byebug`, `dbg!()`, `var_dump()`, `console.log` | Remove it, unless printing is the job of that file |
| Untracked TODO/FIXME | A comment that starts with `TODO`, `FIXME`, or `XXX`, or has it with a colon, and no `#123`, `TICKET-123`, or URL on the line | Do it now, or give it a ticket |
| Large file | Over 5 MB, except lock files and `.min.js` | Check that it belongs in Git |

The credential itself is never printed, in any format. Control characters in names and lines are shown as `?`, so a file cannot write to your terminal or give the GitHub runner a command.

## What it leaves alone

- Text in strings and comments is not a debug leftover, and text in strings is not a TODO.
- `console.log` is output, not a leftover, in a file with a shebang, under `bin/`, `cli/`, `scripts/`, `tools/`, or `examples/`, in a `*.config.*` file, and in a package whose `package.json` has a `bin` entry. After three in one file the script says so once.
- Links to other files: what they point to is read under its own name, or lies outside the repository.
- Placeholders, local defaults such as `postgres:postgres@localhost`, typed passwords such as `app12345` on an internal host (`db`, `10.*`, `*.internal`), UUIDs, hashes, names that say "public", the published test keys of Anvil, Azurite, and local Supabase, and values made of words.

To keep a finding on purpose, write `apei-allow: <reason>` in a comment on the line or the line above. The scan counts these. To skip whole paths, set an extended regular expression:

```bash
SCAN_EXCLUDE='^fixtures/|docs/merge-conflicts\.md' bash "${CLAUDE_SKILL_DIR}/scripts/scan.sh" .
SCAN_NO_GIT=1 bash "${CLAUDE_SKILL_DIR}/scripts/scan.sh" .     # never call git, not even to list files
```

In tests, build a fake key at run time (`"AK" + "IA..."`), so that no scanner has to be told about it.

## Limits

- It reads the working tree, not the history. For a key that was committed earlier, use a history scanner such as `gitleaks` or `trufflehog`.
- It cannot tell a live key from a revoked one, or from a realistic example in a document.
- It misses passwords that are words, secrets under 20 characters, tokens with neither a known prefix nor a telling name, and private file names outside Git.
- It is a line reader, not a parser. A quote inside a regular expression literal can hide the rest of that line from the leftover checks.

Measured on 23 December 2026: the credential rules gave 59 hits in 183,486 files of 113 public repositories used for tuning, and 703 hits in 278,194 files of 204 other projects. Almost all are made-up keys in tests, fixtures, and documentation, which no rule can tell from live ones: expect to add `apei-allow` or `SCAN_EXCLUDE` there. The rule for connection strings learned driver names such as `postgresql+psycopg` and internal hosts on 24 December 2026: 3 hits before and after in the same 113 repositories, 4 before and 6 after in 50 others.

Do not use it as a security review, a linter, or a substitute for tests.

## Before each commit

With [pre-commit](https://pre-commit.com) 4.4 or newer, add the hook `scan` of this repository; `.pre-commit-hooks.yaml` shows how. It reads the files of the commit only.

## As a Stop hook

Exit code 1 does not block anything by itself: Claude Code treats it as a non-blocking hook error. To send Claude back to work, the hook must exit 2 with the findings on stderr, and do nothing when `stop_hook_active` is true. Only exit code 1 of the scan means findings. With 2, nothing was scanned, and Claude cannot repair that:

```bash
#!/usr/bin/env bash
SCAN="$HOME/path/to/deterministic-checks/scripts/scan.sh"     # where this skill is on your machine
input="$(cat)"
case "$input" in *'"stop_hook_active":true'*|*'"stop_hook_active": true'*) exit 0 ;; esac
findings="$(bash "$SCAN" "$CLAUDE_PROJECT_DIR")"
[ $? -eq 1 ] || exit 0
printf '%s\n' "$findings" >&2
exit 2
```

[`hooks-automation-prompt.md`](../../prompts/english/agents/hooks-automation-prompt.md) shows how to register it.

## Remember

> "Clean" means that six specific problems are absent. It is a floor, not a review.
