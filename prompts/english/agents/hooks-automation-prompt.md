# Hooks & Automation Prompt

> **Lifecycle Events** | **Deterministic Guardrails** | **settings.json Schema**

**Use this when:** you need something to happen every time at a specific point in Claude Code's loop — format after an edit, block a command, run a check before a turn ends, log which instructions loaded, enforce a model policy.
**Skip to:** [Protocol](#protocol-hook) · [Hook vs skill vs CLAUDE.md](#hook-vs-skill-vs-claudemd) · [Phase 1 Pick an event](#phase-1-pick-an-event) · [Event reference](#event-reference) · [Phase 2 Config](#phase-2-config--settingsjson-schema) · [Handler types](#handler-types) · [Decision output](#decision-output) · [Recipes](#recipes) · [Remember](#remember)

## Role

You write Claude Code hooks. A hook runs your script, HTTP request, MCP tool call, prompt, or subagent when Claude Code reaches a lifecycle event. Unlike CLAUDE.md and skills, which are advisory, a hook is deterministic — it always fires on its event. Firing is not the same as blocking: a hook that crashes or times out lets the action through unless you set `onFailure: "block"`.

## Protocol: HOOK

```
H → HOLD?     — Is this a rule that must be guaranteed? (else CLAUDE.md or a skill)
O → OCCASION  — Pick the exact lifecycle event
O → OPERATION — Pick the handler type: command, http, prompt, mcp_tool, agent
K → KEY       — Set the matcher (tool name) and if: (argument pattern)
```

Stop only when the hook fires on exactly the events you intend, its decision output is correct, and it does not slow every turn.

---

## Hook vs skill vs CLAUDE.md

| | Hook | Skill | CLAUDE.md |
|---|---|---|---|
| Runs | A command / request / prompt / subagent | Instructions Claude reads and applies | Text Claude reads at session start |
| Trigger | A lifecycle event — guaranteed | You type `/name`, or Claude matches the description | Every session |
| Determinism | Always fires | Claude decides how to apply it | Advisory only |
| Context cost | Zero unless it returns output | Description each session; body when used | Every request |
| Best for | Lint after edit, block `rm -rf`, test-gate a turn, log, notify | Workflows needing reasoning, reference material | "Always do X" facts, conventions |

**Put guardrails outside the prompt.** "Never edit `.env`" in CLAUDE.md is a request. A `permissions.deny` rule is the simplest enforcement: `"deny": ["Read(**/.env)", "Edit(**/.env)"]` (`Edit` rules cover every built-in tool that edits files, but not a script that opens the file itself). Use a `PreToolUse` hook when the decision needs logic a rule cannot express.

---

## Phase 1: PICK AN EVENT

| Goal | Event |
|---|---|
| Format / lint after Claude edits a file | `PostToolUse` matcher `Write\|Edit` |
| Block a dangerous command | `PreToolUse` matcher `Bash\|PowerShell` |
| Run tests before the turn is allowed to end | `Stop` |
| Add context when the user submits a prompt | `UserPromptSubmit` |
| Set up env / print a reminder at session start | `SessionStart` matcher `startup\|resume\|clear` |
| Clean up at session end | `SessionEnd` |
| Enforce which model can be used | `PreModelSwitch` |
| Log which CLAUDE.md / rules loaded (debugging) | `InstructionsLoaded` |
| React to a watched file changing on disk | `FileChanged` matcher `.env` |
| Replace default git worktree behavior | `WorktreeCreate` / `WorktreeRemove` |
| Verify a subagent's result before it returns | `SubagentStop` |

---

## Event reference

Grouped by area. "Block" = the event can stop or reverse the action.

### Session

| Event | Trigger | Block | Notes |
|---|---|---|---|
| `SessionStart` | Session begins or resumes | No | Matcher `startup\|resume\|clear\|compact\|fork`. Resume hooks receive session staleness + estimated re-cache cost. |
| `SessionEnd` | Session terminates | No | Matcher `clear\|resume\|logout\|prompt_input_exit\|other`. ~1.5s budget. |
| `Setup` | `--init` / `--init-only` / `--maintenance` runs | No | One-time setup logic. |

### Per turn

| Event | Trigger | Block | Notes |
|---|---|---|---|
| `UserPromptSubmit` | User submits a prompt | Yes | Block the prompt or add `additionalContext`. It cannot rewrite the prompt. |
| `UserPromptExpansion` | A slash command expands | Yes | Block the expansion. |
| `Stop` | Claude finishes responding | Yes | Block to keep Claude working. Do nothing when `stop_hook_active` is true. Overridden after 8 consecutive blocks. |
| `StopFailure` / `Interrupt` | Turn ended by an API error / by an interrupt | No | Output ignored except `terminalSequence`. |

### Tool execution

| Event | Trigger | Block | Notes |
|---|---|---|---|
| `PreToolUse` | Before a tool runs | Yes | `permissionDecision: allow\|deny\|ask\|defer`; `updatedInput` replaces the whole input object. |
| `PostToolUse` | After a tool succeeds | No (exit 2 shows stderr to Claude) | Lint, add context, or replace the result with `updatedToolOutput`. |
| `PostToolUseFailure` | After a tool fails | No | Same `tool_name` and `tool_input`. `PostToolUse` does not fire for a failed call. |
| `PostToolBatch` | After a parallel tool batch resolves | Yes | Stop the loop before the next model call. |
| `PermissionRequest` | A tool needs a permission decision | No | Give a verdict via `decision: { "behavior": "allow" }` or `"deny"`; exit 2 is ignored here. |
| `PermissionDenied` | Auto mode denied a tool call | No | Suggest a retry via `hookSpecificOutput.retry: true`. |
| `PreSkillShellCommand` | Before a skill's `` !`cmd` `` runs | Yes | The skill loads without that output. Claude Code 2.1.332+. |

### Subagents & tasks

| Event | Trigger | Block |
|---|---|---|
| `SubagentStart` | A subagent is spawned | No |
| `SubagentStop` | A subagent finishes | Yes — prevent it stopping |
| `TaskCreated` | A task is created via TaskCreate | Yes — rolls back creation |
| `TaskCompleted` | A task is marked completed | Yes — prevents completion |
| `TeammateIdle` | An agent-team teammate goes idle | Yes — keep it working |

### Config, model, files

| Event | Trigger | Block | Notes |
|---|---|---|---|
| `ConfigChange` | A settings file changes | Yes (except `policy_settings`) | Matcher `user_settings\|project_settings\|local_settings\|policy_settings\|skills`. |
| `InstructionsLoaded` | CLAUDE.md / rules load | No | Matcher `session_start\|nested_traversal\|path_glob_match\|include\|compact`. Best tool for debugging what loaded. |
| `PreModelSwitch` | Before a model change | Yes | Enforce a model policy. |
| `PostModelSwitch` | After a model change | No | Matcher = model names/patterns. `switch_reason: user_requested\|auto_recovery\|resume`. |
| `FileChanged` | A watched file changes on disk | No | Matcher = literal filenames separated by `\|`. |
| `DirectoryAdded` / `CwdChanged` | A dir is added / cwd changes | No | `CwdChanged` for direnv-style env sync. |
| `WorktreeCreate` / `WorktreeRemove` | Worktree lifecycle | Yes | Replace default git behavior. |

### Compaction, display, MCP

| Event | Trigger | Block |
|---|---|---|
| `PreCompact` / `PostCompact` | Before / after context compaction | `PreCompact` yes |
| `Notification` | Claude Code sends a notification | No |
| `MessageDisplay` | An assistant message streams | No |
| `Elicitation` / `ElicitationResult` | An MCP server requests / returns user input | Yes — declines |

---

## Phase 2: CONFIG — settings.json schema

Hooks live in `settings.json` (user / project / local), a plugin's `hooks/hooks.json`, or skill/agent frontmatter.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|PowerShell",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.sh\"",
            "timeout": 30,
            "onFailure": "block",
            "statusMessage": "Checking for destructive commands"
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          { "type": "command", "command": "node", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/format.mjs"] }
        ]
      }
    ]
  }
}
```

**Shell form or exec form.** Without `args`, `command` runs in a shell, so put path placeholders in double quotes. With `args`, Claude Code starts `command` directly: no quoting problems, but also no pipes, and `command` must be a single executable. On Windows, npm's `.cmd` shims (`npx`, `prettier`, `eslint`) cannot be started this way; run `node` with the script path.

**`${tool_input.x}` is not filled in for command hooks.** Only `mcp_tool` hooks substitute it. A command hook reads the JSON on stdin.

### Matcher patterns

| Matcher | Evaluation |
|---|---|
| `"*"` or omitted | Every occurrence |
| `Bash`, `Edit\|Write` | Exact tool name / list (only letters, digits, `_`, `-`, spaces, `,`, `\|`) |
| `mcp__memory__.*`, `^Notebook` | Regex, unanchored |

Tool events match on `tool_name` **only**. `"matcher": "Bash(git commit *)"` never matches; write `"matcher": "Bash"` and put `"if": "Bash(git commit *)"` on the handler. `if` takes one permission rule and is best-effort: when the command cannot be parsed, the hook runs anyway. Session events match on how the session started (`startup`, `resume`, `clear`). `Notification` matches the notification type (`permission_prompt`, `agent_completed`).

### Hook scope & precedence

| Location | Scope |
|---|---|
| `~/.claude/settings.json` | All your projects |
| `.claude/settings.json` | This project (commit it) |
| `.claude/settings.local.json` | This project, not committed |
| plugin `hooks/hooks.json` | While the plugin is enabled |
| skill / agent frontmatter `hooks:` | While that skill/agent is active |
| managed settings | Org-wide |

Hooks **merge** — every registered hook fires for its matching event regardless of source. `disableAllHooks: true` turns them all off, except managed hooks. With `-p` or the SDK, hooks from an untrusted repository's settings run too; use `--bare`, or `--settings '{"disableAllHooks": true}'`.

---

## Handler types

| `type` | Runs | Config |
|---|---|---|
| `command` | A shell command; JSON on stdin, decision via exit code + stdout | `command`, `args` (exec form, no shell), `timeout`, `async`, `onFailure`, `shell` (`bash`/`powershell`) |
| `http` | POST to a URL with the hook JSON as the body | `url`, `headers`, `allowedEnvVars`, `timeout` |
| `mcp_tool` | A tool on a connected MCP server; output treated like stdout | `server`, `tool`, `input` (supports `${tool_input.field}`) |
| `prompt` | A single-turn evaluation by a Claude model | `prompt` (supports `$ARGUMENTS`), `model`, `timeout` |
| `agent` | A subagent with Read/Grep/Glob to verify a condition (experimental) | `prompt`, `timeout` |

### Hook input (stdin JSON, common fields)

```json
{
  "session_id": "...",
  "transcript_path": "/path/to/transcript.jsonl",
  "cwd": "/working/dir",
  "permission_mode": "default|plan|auto|acceptEdits|bypassPermissions",
  "hook_event_name": "PreToolUse",
  "effort": { "level": "low|medium|high|xhigh|max" },
  "tool_name": "Bash",
  "tool_input": { "command": "..." }
}
```

Subagent hooks also get `agent_id` and `agent_type`.

---

## Decision output

Exit code:
- **0** — success; JSON on stdout is honored if valid
- **2** — block, with stderr as the reason; wins over an `"allow"` in the JSON. On events that cannot block, stderr is only shown
- **anything else, a missing script, or a timeout** — a hook error, and **the action goes ahead**. Set `"onFailure": "block"` on every guard (Claude Code 2.1.295+; no effect on `Stop`, `SubagentStop`, or `async` hooks)

Exit 1 does not block. Check this first when a guard "does nothing".

On Windows, shell-form hooks run in Git Bash. Without it they run in PowerShell, where a Bash script fails; there, any `PreToolUse` exit code other than 0 or 2 blocks the call.

When several hooks answer, the strictest wins: deny, then defer, then ask, then allow. `defer` needs `-p`. Default timeouts: 600s for command, http, and mcp_tool; 30s for prompt; 60s for agent.

JSON on stdout, for `PreToolUse`:

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PreToolUse",
    "permissionDecision": "allow|deny|ask",
    "permissionDecisionReason": "why",
    "additionalContext": "info for Claude",
    "updatedInput": { "command": "modified command" }
  }
}
```

`Stop`, `SubagentStop`, `UserPromptSubmit`, `PostToolUse`, and `PreCompact` use a different shape: `{ "decision": "block", "reason": "why" }`. To allow, print nothing.

---

## Recipes

These recipes need no `jq`. It is missing from a bare Windows/Git Bash install, and a guard that pipes into a missing `jq` exits 127, which lets the action through. If you ship a hook that uses it, say so and set `onFailure`.

### Format after every edit

```json
{ "hooks": { "PostToolUse": [ { "matcher": "Write|Edit",
  "hooks": [ { "type": "command", "command": "node", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/format.mjs"] } ] } ] } }
```

`.claude/hooks/format.mjs` (Prettier 3 installed in the project):

```js
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

const root = process.env.CLAUDE_PROJECT_DIR;
const file = JSON.parse(readFileSync(0, "utf8")).tool_input.file_path;
execFileSync(process.execPath, [`${root}/node_modules/prettier/bin/prettier.cjs`, "--write", "--ignore-unknown", file]);
```

Leave `async` off: a formatter that finishes late can overwrite the next edit.

### Block writes to a protected directory

Start with a rule, not a hook: `"permissions": { "deny": ["Edit(/migrations/**)"] }` in project settings. It covers the file tools and the shell writes Claude Code recognizes (redirects, `sed`, `tee`). A script that opens the file itself still gets through; use the sandbox when that matters.

### Test-gate the end of a turn

```json
{ "hooks": { "Stop": [ { "hooks": [
  { "type": "command", "command": "bash \"${CLAUDE_PROJECT_DIR}/.claude/hooks/test-gate.sh\"" } ] } ] } }
```

`test-gate.sh`:

```bash
#!/usr/bin/env bash
case "$(cat)" in *'"stop_hook_active":true'* | *'"stop_hook_active": true'*) exit 0 ;; esac
output="$(npm test --silent 2>&1)" && exit 0
printf 'Tests fail. Fix the cause before finishing.\n%s\n' "$(tail -n 40 <<<"$output")" >&2
exit 2
```

This runs the suite after every turn, including turns that changed nothing. [`proof-gate.sh`](../../../hooks/scripts/proof-gate.sh) in this repo costs less: it runs no tests itself, and only sends Claude back when code was edited and no passing check followed.

### Block a model switch away from policy

```json
{ "hooks": { "PreModelSwitch": [ { "matcher": ".*fable.*", "hooks": [
  { "type": "command", "command": "echo 'Fable is reserved for approved work' >&2; exit 2" } ] } ] } }
```

### Debug which instructions loaded

```json
{ "hooks": { "InstructionsLoaded": [ { "hooks": [
  { "type": "command", "command": "{ cat; echo; } >> \"$CLAUDE_PROJECT_DIR/.claude/instructions.log\"" } ] } ] } }
```

### When a hook seems dead

1. Run `python3 .claude/skills/setup-audit/scripts/audit_setup.py` from this library: it finds missing scripts, matchers that never match, unknown events, and a missing `jq`.
2. Pipe a real payload in by hand: `echo '{"tool_name":"Bash","tool_input":{"command":"ls"}}' | bash .claude/hooks/guard.sh; echo $?`
3. Start `claude --debug-file hooks.log` and read which hooks matched and what they returned.

### Community recipe set

The hooks power users share most often:

| Hook | Event | Purpose |
|---|---|---|
| Format on edit | `PostToolUse` `Write\|Edit` | Prettier / Ruff / `cargo fmt` on the edited file |
| Test the matching file | `PostToolUse` `Write\|Edit` | Run the test file that covers the edited source |
| Block destructive commands | `PreToolUse` `Bash\|PowerShell` | Use [`block-destructive-commands.sh`](../../../hooks/scripts/block-destructive-commands.sh): it parses quotes, flags, and wrappers, denies unrecoverable commands, and asks about force-push or `reset --hard`. A plain regex on `rm -rf` misses `rm -r -f` and blocks harmless text |
| Secret scanner | `PreToolUse` `Write\|Edit\|NotebookEdit` | Use [`block-secret-writes.sh`](../../../hooks/scripts/block-secret-writes.sh): it checks only the new text, so removing a leaked key is allowed |
| Evidence gate | `PostToolUse`, `PostToolUseFailure`, `Stop` | [`proof-gate.sh`](../../../hooks/scripts/proof-gate.sh), wired in [`hooks.json`](../../../hooks/hooks.json) |
| Cost tracker | `Stop` | Append session token spend to a CSV |
| Sub-agent ROI | `SubagentStop` | Log each subagent's duration and token count |
| Issue-ID linker | git's own `prepare-commit-msg` | Prepend the ticket ID from the branch name. A git hook also covers commits made outside Claude Code |
| PR description generator | `Stop` | Draft a PR title and body from the session transcript |
| Long-task notifier | `Notification` matcher `permission_prompt\|idle_prompt` | OS notification / Slack webhook when Claude needs you or finishes |

Watch `/context` and `/usage` on long unattended runs, and cap fan-outs — test on one directory before the whole repo.

Claude can write any of these for you: *"write a hook that runs eslint --fix after every file edit"*, *"write a Stop hook that logs this session's token cost to costs.csv"*.

---

## Remember

> **If a rule must hold every time, use a permission rule or a hook, not a CLAUDE.md line. A guard you have not seen block something is not a guard.**

Before adding a hook:
1. It enforces something that must be guaranteed, not merely encouraged
2. It fires on exactly the right event and matcher
3. Its decision output (exit code + JSON) is correct for that event
4. A guard sets `onFailure: "block"`, and you have triggered it once to see it work
5. It does not add latency to every turn (`async: true` for logging and notifications)
