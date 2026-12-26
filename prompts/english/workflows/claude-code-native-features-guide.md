# Claude Code Native Features Guide

> **Permission Modes** | **Checkpoints & Context** | **Headless** | **Commands**

**Use this when:** you need to know what a current Claude Code build can do by itself, before you write a skill, hook, or script for it.
**Skip to:** [Permissions](#permission-modes) · [Checkpoints and context](#checkpoints-and-context) · [Headless](#headless-mode) · [Commands](#commands-worth-knowing) · [New since October](#new-since-october-2026)

Checked on 24 December 2026 against the [documentation](https://code.claude.com/docs/llms.txt) and the [changelog](https://code.claude.com/docs/en/changelog) up to 2.1.358.

## Role

You use what is built in first. Model memory of Claude Code is out of date within weeks, so check a feature here or in the docs before you state it.

## Protocol: DRIVE

```
D → DECIDE   — One-sentence diff: do it. Open approach: plan mode
R → RESTRICT — Mode and rules that fit the risk
I → ISOLATE  — Subagents for reading, /clear between tasks
V → VERIFY   — A check Claude can run; /rewind when a try fails
E → EXTEND   — Headless, scheduled, or cloud, when nobody has to watch
```

Effort, `ultrathink`, `/goal`, and plan mode in detail: [thinking and planning prompt](../agents/claude-code-modes-prompt.md).

## Permission modes

| Mode | Value | Runs without asking |
|---|---|---|
| Manual | `default` | Reads |
| Accept edits | `acceptEdits` | Also edits and simple file commands in the working folders |
| Plan | `plan` | Reads and commands the classifier approves |
| Auto | `auto` | What the safety classifier lets through |
| Don't ask | `dontAsk` | Only what is allowed in advance; the rest is denied |
| Bypass | `bypassPermissions` | Everything. Containers only |

- **Auto is the starting mode** in the terminal and VS Code (2.1.283+). `-p` and the Agent SDK start in Manual, where a call that needs approval is denied unless a rule, hook, or callback allows it.
- `auto` and `bypassPermissions` as `defaultMode` are ignored in project and local settings.
- Deny rules hold in every mode.

Auto mode blocks by default, among others: `curl | bash`, sending private data elsewhere, production deploys and migrations, mass deletion in the cloud, granting access, force push, `git reset --hard`, `git clean -fd`, amending pushed commits, `terraform destroy`, printing live credentials, and pointing a git remote or API address to a third party. It allows local work, installing declared dependencies, and pushing to branches of the same repository. `claude auto-mode defaults` prints the full list.

It is a model's judgment, not a boundary. Rules that must hold go into deny rules or a [hook](../agents/hooks-automation-prompt.md).

### Sandbox

`/sandbox` isolates shell commands from the file system and network on macOS, Linux, and WSL2. File tools, hooks, mods, and local MCP servers run outside it. `sandbox.filesystem.ask` lists paths that ask first (2.1.354+). Run untrusted code in a container or VM; `--restricted` takes away code execution and `WebFetch` for a session that only reads.

## Checkpoints and context

| Tool | Know this |
|---|---|
| `/rewind`, `Esc Esc` | Conversation, files, or both; or summarize from or up to a point. Snapshots of the last 100 checkpoints, for about 30 days |
| What it misses | Files that only shell commands changed, and usually a subagent's edits. It does not replace git |
| `/clear` | A new task. Also after two failed corrections, with a better prompt |
| `/compact focus on <topic>` | The same task, shorter |
| `/autocompact` | Compaction starts near 400K tokens on 1M models. `/autocompact 1M` moves it |
| `/context all` | What fills the window, item by item |
| `/btw <question>` | An answer that never enters the history |

After compaction the root `CLAUDE.md` is read again; loaded skills return shortened, 5,000 tokens each; things you only said may be gone.

## Headless mode

```bash
claude -p "list all API endpoints" --output-format json
claude -p "summarize CHANGES.md" --bare --tools "Read" --max-turns 5
tail -200 app.log | claude -p "flag anomalies" --max-budget-usd 0.50
```

- **`-p` runs a repository's hooks and MCP servers without a trust question.** `--bare` leaves out hooks, skills, agents, MCP servers, memory, and `CLAUDE.md`. It needs `ANTHROPIC_API_KEY`; your subscription login is not used.
- `--tools` limits which built-in tools exist. `--allowedTools` only approves in advance and removes nothing.
- `--permission-prompts none` denies what nobody can answer. `--max-turns` and `--max-budget-usd` end the run.
- `--json-schema '<schema>'` returns checked JSON. `stream-json` prints one event per line and needs `--verbose`.
- `--no-session-persistence` leaves no session on disk.

## Sessions and surfaces

| Need | Use |
|---|---|
| Continue | `claude --continue`, `claude --resume` |
| Try another direction | `/branch` |
| Copy into the background | `/fork`; `/background` sends this session there; `claude agents` lists them |
| Another folder | `/cd`, `/add-dir`, `claude --worktree` |
| Cloud | `claude --cloud "<task>"`, back with `claude --teleport`. Runs from the repository, so `~/.claude` skills and settings are missing there |
| Phone or browser | `/remote-control` |
| On a schedule | `/schedule` (cloud, a fresh session each time); `/loop` (this session, while it is open) |
| In CI | [GitHub Actions](https://code.claude.com/docs/en/github-actions), `anthropics/claude-code-action` |
| In your program | [Agent SDK](agent-sdk-guide.md) |

Skills that need a file from your machine fail in the cloud and in scheduled runs. Commit them to the repository.

## Output styles

`/output-style` picks one of Default, Proactive, Concise, Explanatory, Learning, or your own Markdown file in `.claude/output-styles/`:

```markdown
---
name: evidence
description: Every claim comes with the command that shows it
keep-coding-instructions: true
---

Name the command and its result behind each claim. Say "not checked" where there is none.
```

`keep-coding-instructions` is `false` unless you set it, and then Claude Code's own coding guidance is removed. Subagents don't see the style. The status line comes from `statusLine` in settings or `/statusline`; the setting for subagent rows was removed in 2.1.323.

## Commands worth knowing

| Job | Commands |
|---|---|
| Quality | `/code-review [level] [PR] [--fix]`, `/code-review ultra` (cloud, several agents), `/eval-builder` (does the review catch your past bugs?), `/security-review`, `/simplify`, `/verify` and `/run` (start the app and look), `/diff` |
| Large work | `/batch`, `/goal`, `/subtask`, `/workflows`, `/deep-research` |
| Pull requests | `/ship`, `/steward` (watches a pull request), `/autofix-pr` |
| Setup | `/init`, `/memory`, `/permissions`, `/hooks`, `/mcp`, `/plugin`, `/config key=value`, `/import` (from Codex, Gemini CLI, Cursor) |
| Health | `/doctor`, `/doctor prompt-audit`, `/skill-doctor`, `/status`, `/debug` |
| Cost | `/usage`, `/context`, `/insights` |
| API work | `/claude-api`, with `migrate`, `prompt-audit`, `harness-audit`, `cost-optimize` |

`/code-review`, `/security-review`, and `/doctor` use a model. The skills in this repository (`diff-integrity`, `setup-audit`, `skill-audit`, and others) are scripts with exit codes, so they also work in CI.

### Review: tune it, then measure it

- **`REVIEW.md`** in the repository root holds rules for reviews only: what counts as important, which paths to skip, what to check. `/code-review` follows the copy on the remote's default branch (2.1.333+), and so does the managed [Code Review](https://code.claude.com/docs/en/code-review-customize). Subfolders can have their own. The managed service leaves out what a compiler or type checker finds (since 18 December 2026), so run those yourself; `prove-done` does.
- On Fable and on Opus from 5.5, `/code-review` below `max` hides nits and bugs that were there before. `--include-nits` and `--include-pre-existing` show them. `--stack` reviews a branch with those it is stacked on (2.1.352+).
- **[`/eval-builder`](https://code.claude.com/docs/en/eval-builder)** (public beta, claude.ai subscription, telemetry on) runs `/code-review` on old pull requests that introduced a bug and on healthy ones, and reports bugs caught and comments per healthy pull request. Aim for 20 of each before you trust a change to `REVIEW.md`. The runs count toward your usage.
- **Two official security plugins.** [`security-guidance`](https://code.claude.com/docs/en/security-guidance) reviews what Claude writes in the same session; [`claude-security`](https://code.claude.com/docs/en/claude-security) scans a repository or a diff with several agents and drafts patches. Install with `/plugin install <name>@claude-plugins-official`. They overlap with our `security-reviewer` agent, which reads one change once and writes nothing. If you have them, you don't need ours.

## New since October 2026

| Version, date | Change |
|---|---|
| 2.1.355 to 2.1.358, 22 to 24 Dec | Fixes; on Windows, auto mode checks an `rm` whose target is not written out |
| 2.1.354, 21 Dec | Opus 5.6 and Sonnet 5.6 are the defaults; files to and from connectors; `sandbox.filesystem.ask`; `/goal` takes 8,000 characters; a warning when `MEMORY.md` is over its load limit |
| 2.1.353, 18 Dec | Skills from MCP servers are generally available; auto mode shows Claude your deny rules, so it runs into them less often |
| 2.1.352 | `/code-review --stack`; deny and ask rules on one parameter of an MCP tool, `mcp__github__create_pull_request(repo:acme*)`; `sandbox.network.allowLocalPorts` (macOS); `pluginRedirects` for admins |
| 2.1.349 | A project's `enabledPlugins` no longer loads plugins nobody installed; 64 subagents at once; [events from MCP servers](https://code.claude.com/docs/en/mcp#subscribe-to-events-from-an-mcp-server) (opt-in beta on Pro, Max, Ultra); a built-in Claude Platform plugin that searches the API docs |
| 2.1.348 | `MEMORY.md` is no longer presented to Claude as instructions to follow exactly |
| 2.1.347 | `/eval-builder`. Allow rules such as `Bash(rm *)` no longer cover the command when `xargs` runs it |
| 2.1.345, 10 Dec | Auto mode ignores approvals from skill and agent hooks; workflows can be resumed |
| 2.1.332, 25 Nov | `PreSkillShellCommand` hook |
| 2.1.331 | `optionalDependencies` for plugins |
| 2.1.323, 12 Nov | `engines` in the plugin manifest; the plugin setting `agent` is deprecated |
| 2.1.287, 1 Oct | [Mods](../agents/claude-code-plugins-prompt.md#mods): plugins that change the interface, not sandboxed |

## Remember

> **Look for the built-in feature first, give Claude a check it can run, and put rules that must hold outside the prompt.**
