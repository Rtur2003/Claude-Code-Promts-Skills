---
name: setup-audit
description: "Finds the parts of a Claude Code setup that silently do nothing: dead hooks, permission rules that never match, stale commands, ignored settings, plus credentials in settings and MCP files. Use when Claude did something a hook, deny rule, or CLAUDE.md should have stopped, or a session starts half full."
argument-hint: "[project path] [--user] [--installed]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" *)
---

# Setup audit

Most configuration mistakes are silent. A matcher written `bash` never matches, a deny rule `Write(.env)` stops nothing, and a hook script without the execute bit fails while the action goes ahead. All three look like a guard that never had to act. This script finds them and ends with a summary: what loads at the start, what runs on events, and what never fires.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py"                      # the current project
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" --user --installed   # also your user folder and the enabled plugins
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_setup.py" --max-tokens 4000    # fail CI above a context budget
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. The script is read-only and offline, never runs a hook, and never prints a credential. Your user folder is `~/.claude`, or the one that `CLAUDE_CONFIG_DIR` names.

Exit code 0 = no HIGH finding, 1 = HIGH finding (with `--strict` also MEDIUM) or over budget, 2 = no configuration found, or a file could not be read.

## What it finds

| Area | Findings |
|---|---|
| Hooks | Unknown events and types, matchers and `if` conditions that can never match, missing scripts, no execute bit, Windows line endings, variables that Claude Code does not set (`$CLAUDE_FILE_PATH`), guards that exit with 1 instead of 2, `jq` that is not installed |
| Permissions | Rules with a misspelled tool, `Write(path)` and `Grep(path)` rules (only `Edit` and `Read` rules are checked for files), rules that pre-approve any code |
| Credentials | Keys and passwords in permission rules, hook commands, `env`, and `.mcp.json`; HIGH when the file is in git or meant to be shared |
| Settings | Keys that project settings ignore, `effortLevel` in user settings, retired models, a missing `apiKeyHelper` script, `disableAllHooks` |
| Memory and rules | `npm`, `pnpm`, `make`, and `just` commands that do not exist, missing `@imports`, Cursor's `globs:` instead of `paths:`, `paths:` that match no file, an automatic `MEMORY.md` that is longer than what loads |
| Code Review | `@file` lines in `REVIEW.md` that are not included, and a `REVIEW.md` over the limits |
| Agents, plugins, MCP | Unknown tools and fields, deprecated plugin keys, servers without a type or whose command is not installed |
| Context | Estimated tokens at startup, by group, with the largest items |

## Fix in this order

1. **Credentials.** Rotate the key first, then read it from a variable. Deleting the text does not revoke it, and it stays in the git history. "Yes, and don't ask again" saves the whole command, so passwords typed in a command end up in `settings.local.json`.
2. **Dead deny rules and guards.** They promise protection that is not there. After the fix, trigger each one once and watch it act.
3. **Stale commands.** Each costs a failed attempt in every session. Correct it or delete it.
4. **Context size.** Move topic rules to `.claude/rules/` with `paths:`, and procedures to skills. An `@import` splits a file but loads the same number of tokens.

Show the user what you plan to change before you edit shared settings. `missing-command` and `missing-tool` describe this machine only; do not remove a server because it is not installed here.

## Facts that are easy to get wrong

Read in the official docs on 24 December 2026. "Tried" means that Claude Code 2.1.357 was started on a test project.

- Matchers are exact and case-sensitive unless they hold a character other than letters, digits, `_`, `-`, space, `,`, `|`. For a whole MCP server write `mcp__name__.*`. ([hooks](https://code.claude.com/docs/en/hooks))
- One broken `PreToolUse` or `PermissionRequest` entry (wrong `type`, no `command`, no `hooks` list) makes Claude Code refuse the **whole settings file**, deny rules included. In other events only that entry is lost. (Tried.)
- Exit code 1 does not block. Use exit 2, or `"onFailure": "block"` for a guard that must hold when it crashes.
- `Write(src/**)` never matches as allow, ask, or deny. `Edit(src/**)` covers all file-editing tools. ([permissions](https://code.claude.com/docs/en/permissions), tried.)
- A top-level `effortLevel` in `~/.claude/settings.json` is ignored for Opus 5.5, Sonnet 5.5, Haiku 5.5, Fable 5.2, and newer. In project settings it works. ([model configuration](https://code.claude.com/docs/en/model-config))
- `CLAUDE_CONFIG_DIR` replaces `~/.claude` completely, and Claude Code does not expand a `~` in it.
- Only the first 200 lines or 25 KB of an automatic `MEMORY.md` load. ([memory](https://code.claude.com/docs/en/memory))
- `REVIEW.md` includes only files at the repository root and `.claude/skills/<name>/SKILL.md`. Any other `@path` stays in the text as it is. ([code review](https://code.claude.com/docs/en/code-review))
- `AGENTS.md` is read only when there is no `CLAUDE.md`, unless a setting asks for both.
- Hooks get their data as JSON on stdin. `PreToolUse` does not see commands that a skill injects; `PreSkillShellCommand` does.

## Related tools

`claude doctor` in the shell lists invalid settings and some dead permission rules without a model call, and `/status` lists matchers that never match. Neither reads hook scripts, memory files, or credentials, and neither is a CI check.

## Limits

- Token counts are estimates at four characters per token. `/context` shows the real figures.
- Managed settings and settings passed on the command line are not read.
- A hook's script is found when the command names it directly or through a known launcher (`bash`, `python`, `node`, `uv run`, `npx tsx`, and similar). Commands that start with `cd` or test that a file exists are not judged.
- Commands in memory files count when they are in a code span or a fenced block.
- A credential is found by its shape or by the words around it. A password with neither is missed, so an empty result is not proof.
- Tool, event, setting, and model lists carry their date at the top of the script.

Measured on 23 December 2026 on 131 public projects with hooks or permission settings (2,202 files, 668 hooks). On the 90 used for tuning: 87 HIGH. On the other 41, first run: 2 false alarms among 25 HIGH, both fixed; now 32 HIGH, none judged false. The most common are deny rules on `Write(path)`, hook scripts that are not in the repository, and made-up variables.

## Remember

> A guard that has never been seen acting is a guess. Audit it, then trigger it once.
