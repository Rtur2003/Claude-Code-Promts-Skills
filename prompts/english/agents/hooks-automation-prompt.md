# Hooks & Automation Prompt

> **Lifecycle Events** | **Guards That Fail Closed** | **Tested Payloads**

**Use this when:** something must happen, or must never happen, at a fixed point in Claude Code's loop: block a command, format after an edit, check before a turn ends, log or notify.
**Skip to:** [Phase 1 Event](#phase-1-pick-the-event) · [Event reference](#event-reference) · [Phase 2 Configure](#phase-2-configure) · [Output](#phase-3-answer) · [Recipes](#recipes)

Checked on 24 December 2026 against the [hooks reference](https://code.claude.com/docs/en/hooks), Claude Code 2.1.358.

## Role

You write hooks: code that Claude Code runs on an event, whatever the model thinks. A hook always fires on its event. It blocks only if its output says so, and a hook that crashes lets the action through unless you tell it not to.

## Protocol: HOOK

```
H → HOLD?     — Must it hold every time? Then first try a deny rule, it is simpler
O → OCCASION  — The one event where the fact is known
O → OPERATION — command, http, mcp_tool, prompt, or agent
K → KEEP IT   — onFailure: "block", then trigger it once and see it block
```

| Need | Use |
|---|---|
| "Never read `.env`" | Deny rules: `"deny": ["Read(**/.env)", "Edit(**/.env)"]`. They cover the file tools and the shell commands Claude Code recognizes, not a script that opens the file |
| "Never run a command that matches a rule with logic" | `PreToolUse` **and** `PreSkillShellCommand` |
| "Usually do X" | `CLAUDE.md` or a skill |

## Phases

### Phase 1: Pick the event

| Goal | Event, matcher |
|---|---|
| Block a command | `PreToolUse`, `Bash\|PowerShell`; add `PreSkillShellCommand` with the same script |
| Format after an edit | `PostToolUse`, `Write\|Edit` |
| Check before the turn ends | `Stop` |
| Check a subagent's result | `SubagentStop` |
| Add context to a prompt, or refuse one | `UserPromptSubmit` (since 2.1.348 it also sees `attachments`) |
| Set up at session start | `SessionStart`, `startup\|resume\|clear\|compact\|fork` |
| Save state before compaction | `PreCompact` |
| Confirm an expensive model | `PreModelSwitch`, for example `.*fable.*` |
| See which rules loaded | `InstructionsLoaded` |
| Hide a secret in a tool's output | `PostToolUse` with `updatedToolOutput` |

### Event reference

"Blocks" means exit code 2 stops or reverses the action.

| Area | Blocks | Reports only |
|---|---|---|
| Tools | `PreToolUse`, `PreSkillShellCommand` (2.1.332+), `PostToolBatch` | `PostToolUse` (exit 2 shows stderr to Claude), `PostToolUseFailure`, `PermissionDenied`; `PermissionRequest` decides through JSON |
| Turn | `UserPromptSubmit`, `UserPromptExpansion`, `Stop` | `StopFailure`, `Interrupt` (2.1.335+), `MessageDisplay`, `Notification` |
| Agents and tasks | `SubagentStop`, `TaskCreated`, `TaskCompleted`, `TeammateIdle` | `SubagentStart` |
| Model and context | `PreModelSwitch`, `PreCompact` | `PostModelSwitch`, `PostCompact` |
| Session and files | `ConfigChange` (not managed), `WorktreeCreate` and `WorktreeRemove` (any exit code but 0) | `SessionStart`, `SessionEnd`, `Setup`, `InstructionsLoaded`, `CwdChanged`, `DirectoryAdded`, `FileChanged` |
| MCP | `Elicitation`, `ElicitationResult` | |

- `PostToolUse` does not fire for a failed call; that is `PostToolUseFailure`.
- `PreSkillShellCommand` runs before a command that a skill injects while it loads. `PreToolUse` never sees those. Only `command`, `http`, and `mcp_tool` hooks work there, in settings or a plugin, not in the skill's own frontmatter. Claude Code older than 2.1.332 shows a warning dialog for a settings file that names it.
- `PreModelSwitch` and `PostModelSwitch` give `from_model`, `to_model`, and `source`: `command`, `picker`, or `sdk`; after a switch also `auto` and `resume`.
- `Monitor` commands match a `Bash` matcher (2.1.314+), so a Bash guard covers them.

### Phase 2: Configure

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash|PowerShell",
        "hooks": [ { "type": "command", "command": "bash \"${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.sh\"", "timeout": 30, "onFailure": "block" } ] }
    ],
    "PreSkillShellCommand": [
      { "matcher": "Bash|PowerShell",
        "hooks": [ { "type": "command", "command": "bash \"${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.sh\"", "timeout": 30, "onFailure": "block" } ] }
    ]
  }
}
```

| Setting | Know this |
|---|---|
| `matcher` | `*` or nothing: always. Letters, digits, `_`, `-`, spaces, `,`, and `\|` only: exact names. Anything else: a regular expression. Case matters, `bash` matches nothing, and an MCP server needs `mcp__memory__.*` |
| `if` | One permission rule, `"if": "Bash(git commit *)"`. A matcher sees only the tool name. If the command can't be parsed, the hook runs anyway |
| `args` | With it, the program starts without a shell: no quoting problems and no pipes. On Windows it can't start `.cmd` shims such as `npx` |
| `onFailure: "block"` | Crash, missing script, or timeout stops the action (2.1.295+; `mcp_tool` 2.1.328+). No effect on `Stop`, `SubagentStop`, `TaskCompleted`, `TeammateIdle`, or background hooks |
| `async`, `asyncRewake` | Runs in the background and can't block. `asyncRewake` wakes Claude when it exits 2 |
| `timeout` | Default 600 s for command, http, mcp_tool; 60 s agent; 30 s prompt, `UserPromptSubmit`, `Interrupt`, and the model events; 10 s `MessageDisplay`; 1.5 s `SessionEnd` |

Places: user, project, and local settings, a plugin's `hooks/hooks.json`, managed settings, and the frontmatter of a skill or agent (a skill's hooks last until `/clear` or `/resume`). All of them run; none overrides another. `disableAllHooks` turns off everything except managed hooks. **`claude -p` runs a repository's hooks without a trust question**, so use `--bare` for code you don't know.

Input arrives as JSON on stdin: `session_id`, `prompt_id`, `transcript_path`, `cwd`, `scratchpad_dir`, `permission_mode` (`default`, `plan`, `acceptEdits`, `auto`, `dontAsk`, `bypassPermissions`), `effort.level`, `model`, `context_window.context_window_size`, `hook_event_name`, and for tools `tool_name`, `tool_input`, `tool_use_id`. Subagents add `agent_id` and `agent_type`. `${tool_input.x}` works only in `mcp_tool` hooks.

### Phase 3: Answer

| Exit code | Meaning |
|---|---|
| 0 | Fine. JSON on stdout is read if it is the only thing there |
| 2 | Block; stderr is the reason. It beats an `allow` in JSON |
| Anything else, a missing script, a timeout | Error, and **the action goes ahead** unless `onFailure` is `block` |

```json
{ "hookSpecificOutput": { "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "why" } }
```

- `PreToolUse` takes `allow`, `deny`, `ask`, `defer` (only with `-p`), plus `updatedInput` (replaces the whole input) and `additionalContext`. The strictest answer of all hooks wins.
- `Stop`, `SubagentStop`, `UserPromptSubmit`, `PostToolUse`, `PreCompact` take `{"decision": "block", "reason": "why"}`.
- Auto mode ignores an `allow` from a skill, command, or agent hook (2.1.345+). Denials always count.
- `Stop` may send Claude back 8 times in a row; a tool call resets the count.
- `prompt` and `agent` hooks ask a model: 12 at a time per event, 24 per session. Use them for judgment, not for a guard.

## Recipes

Without `jq`: it is missing on many machines, and a guard that pipes into it exits 127, which lets the action through.

**Format after an edit** (`"command": "node", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/format.mjs"]`, not `async`, or it can overwrite the next edit):

```js
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

const root = process.env.CLAUDE_PROJECT_DIR;
const file = JSON.parse(readFileSync(0, "utf8")).tool_input.file_path;
execFileSync(process.execPath, [`${root}/node_modules/prettier/bin/prettier.cjs`, "--write", "--ignore-unknown", file]);
```

**Tests before the turn ends:**

```bash
#!/usr/bin/env bash
case "$(cat)" in *'"stop_hook_active":true'* | *'"stop_hook_active": true'*) exit 0 ;; esac
output="$(npm test --silent 2>&1)" && exit 0
printf 'Tests fail. Fix the cause before finishing.\n%s\n' "$(tail -n 40 <<<"$output")" >&2
exit 2
```

This runs the suite after every turn. [`proof-gate.sh`](../../../hooks/scripts/proof-gate.sh) runs nothing itself and only sends Claude back when code changed and no passing check followed.

**Keep an expensive model for approved work:** matcher `.*fable.*` on `PreModelSwitch`, command `echo 'Fable needs approval' >&2; exit 2`.

**Ready in this repository:** [`block-destructive-commands.sh`](../../../hooks/scripts/block-destructive-commands.sh) (parses quotes, flags, and wrappers; a regular expression on `rm -rf` misses `rm -r -f`), [`block-secret-writes.sh`](../../../hooks/scripts/block-secret-writes.sh), and their wiring in [`hooks.json`](../../../hooks/hooks.json).

### When a hook does nothing

1. `setup-audit` finds missing scripts, matchers that never match, unknown events, and a missing `jq`. `/status` lists dead matchers too (2.1.327+).
2. Send a payload by hand and read the exit code: `echo '{"tool_name":"Bash","tool_input":{"command":"ls"}}' | bash .claude/hooks/guard.sh; echo $?`
3. `claude --debug-file hooks.log`, then read which hooks matched and what they returned.
4. On Windows a shell-form hook needs Git Bash. Without it PowerShell runs it, and any exit code of a guard other than 0 or 2 blocks.

A command that Claude Code moved to the background by itself can reach `PostToolUse` as an empty success (2.1.349+). A hook that records "tests passed" has to look at the output, not only at the event.

## Remember

> **A guard you have not seen block something is not a guard. Set `onFailure: "block"`, cover injected commands, and trigger it once.**
