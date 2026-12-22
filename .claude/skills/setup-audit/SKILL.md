---
name: setup-audit
description: Use when Claude did something that settings.json, a deny rule, a hook, or CLAUDE.md should have prevented, when a hook never fires or does nothing, when sessions start with a lot of context already used, or after cloning or changing a project's Claude Code configuration — finds stale commands, dead hooks, risky permissions, and literal credentials.
argument-hint: "[project path] [--user]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" *)
---

# Setup Audit

Most Claude Code configuration mistakes are silent. A hook whose script is missing fails and the action goes ahead; a matcher that never matches looks the same as one that never needed to fire. This script finds those mistakes and estimates what the setup adds to every session.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py"                      # the current project
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" --user               # count ~/.claude in the estimate too
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" --max-tokens 4000    # fail CI above a context budget
```

On Windows, run `python` instead of `python3`. The script is read-only and offline, and it never runs the hooks it inspects. Exit code 0 = no HIGH finding, 1 = HIGH finding or over budget, 2 = usage error.

## What it finds

| Area | Findings |
|---|---|
| `CLAUDE.md`, `AGENTS.md`, `.claude/rules/` | `npm run` scripts and `make` targets that do not exist, missing `@imports`, paths that are gone, retired model IDs, files over the 200-line target, an `AGENTS.md` nothing loads |
| Hooks | Unknown event names, matchers such as `Bash(git *)` that can never match, missing script files, `${tool_input...}` in command hooks, `jq` used where it is not installed, `args` misuse |
| Permissions | Rules that pre-approve every shell command, `defaultMode` values that project settings ignore |
| `.mcp.json` | Literal tokens, a `url` without a `type`, SSE transport, unpinned `npx` servers |
| Skills and subagents | Missing frontmatter, descriptions past the listing limit |
| Context | Estimated tokens loaded at startup, by group, with the largest items |

## Fix in this order

1. **Credentials.** Rotate the key first, then replace the value with `${VAR}`. Removing the text does not revoke it.
2. **Dead hooks.** After the fix, trigger the hook once and watch it act. A hook that has never fired is not known to work.
3. **Stale commands.** Each one costs a failed attempt in every session. Correct it or delete it.
4. **Context size.** Move topic-specific rules to `.claude/rules/` with a `paths:` list, and procedures to skills. An `@import` splits a file but loads the same number of tokens.

Show the user what you plan to change before editing shared settings; those files affect everyone on the project.

## Limits

- Token counts are estimates at four characters per token. `/context all` shows the real figures for a session.
- User, managed, and plugin settings are not audited, so a hook defined there is not seen.
- A hook's script is found when the command names it directly or through a known launcher (`bash`, `python`, `node`, `uv run`, `npx tsx`, `timeout`, and similar). Other commands are not judged, and neither is a command that starts with `cd` or tests that the file exists.
- Commands in `CLAUDE.md` are checked when they are in a code span or a fenced block. Make targets are skipped when the Makefile builds its target list dynamically or includes a file that cannot be read.
- The event and model lists carry the date they were checked at the top of the script.

## Remember

> Configuration that has never been seen working is a guess. Audit it, then trigger it once.
