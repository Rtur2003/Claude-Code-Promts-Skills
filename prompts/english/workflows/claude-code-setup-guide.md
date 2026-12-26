# Claude Code Setup & Integration Guide

> **Install the Library** | **Lay Out `.claude/`** | **Verify the Setup**

**Use this when:** bringing this library into a project, laying out `.claude/` for a repository of a given size, or moving from pasted prompts and `.claude/commands/` to skills and rules.
**Skip to:** [Use the library](#phase-1-use-the-library) · [Layouts](#phase-2-lay-out-the-project) · [Skeleton](#phase-3-write-the-files) · [Several sessions](#work-across-sessions) · [Verify](#phase-4-verify)

Checked on 24 December 2026, Claude Code 2.1.358. What each file may contain, precedence, and permission rules: [workflow and configuration prompt](../agents/claude-code-workflow-prompt.md).

## Role

You set up a project so that a new session works from its first message, and so that a teammate gets the same behavior after `git clone`.

## Protocol: SETUP

```
S → SOURCE  — Plugin first; copy a prompt only if you will change it
E → ENTRY   — A short root CLAUDE.md with the commands
T → TOPICS  — .claude/rules/ with paths:, skills for procedures
U → USERS   — What is shared (committed) and what is personal
P → PROVE   — setup-audit, then one real task in a fresh session
```

## Phases

### Phase 1: Use the library

```text
/plugin install apei --marketplace Rtur2003/Claude-Code-Promts-Skills
/apei:find-prompt review the login change
```

| Way | When | Cost |
|---|---|---|
| **Plugin** | Default. Skills, guards, review agents, prompts on demand | Names and descriptions in every session |
| Clone, then `claude --plugin-dir <path>` | Trying it, or changing it | The same, this session only |
| Copy one prompt into `.claude/skills/<name>/SKILL.md` | Your team wants its own version | Loaded when used. Add `name` and `description` in the frontmatter |
| Paste a prompt into `CLAUDE.md` | Don't | Its full length in every session, and it pushes your own rules out |

Two prompts rarely need to be loaded together. If they are, the [conflict precedence](../agents/claude-agent-system-prompt.md#instruction-conflict-precedence) decides.

### Phase 2: Lay out the project

#### One application

```
app/
├── CLAUDE.md                     # commands, decisions, traps
├── .claude/
│   ├── settings.json             # permissions, hooks (committed)
│   ├── settings.local.json       # yours (ignored by git)
│   ├── rules/tests.md            # paths: ["**/*.test.ts"]
│   └── skills/release/SKILL.md   # disable-model-invocation: true
└── .mcp.json                     # shared servers, ${VAR} for tokens
```

#### Monorepo

```
repo/
├── CLAUDE.md                     # map of packages, commands for all, dependency rule
├── .claude/settings.json
├── .claude/rules/                # rules that cross packages
├── packages/api/CLAUDE.md        # loads when Claude reads something in packages/api
└── packages/api/.claude/skills/  # the same
```

- A session started in `packages/api` loads that file and the root one. A session started at the root loads the others on demand. `claudeMdExcludes` keeps files of other teams out. More: [monorepo prompt](../agents/monorepo-complex-projects-prompt.md).
- Use a nested `CLAUDE.md` for what a folder *is*, and a rule with `paths:` for a kind of file that lives in many folders.
- Several repositories with the same setup: a [plugin](../agents/claude-code-plugins-prompt.md), not a copied folder.

`.claude/commands/<name>.md` still works and is the older format. Move a file to `.claude/skills/<name>/SKILL.md` when you touch it; the command name stays.

### Phase 3: Write the files

`/init` writes a first `CLAUDE.md` from the code. Then cut it: remove everything Claude could read itself, and add what it could not.

```markdown
# CLAUDE.md

## Commands
- Install: `pnpm install` (Node 26, pnpm 12)
- One test: `pnpm vitest run path/to/file.test.ts`
- Everything CI runs: `pnpm check`

## Map
- `src/billing/` talks to Stripe only through `gateway.ts`

## Decisions
- Dates are UTC in the database and in the API

## Traps
- `pnpm db:reset` deletes the local database without asking
```

`.claude/settings.json`:

```json
{
  "permissions": {
    "allow": ["Bash(pnpm vitest run *)", "Bash(pnpm check)", "Bash(git commit *)"],
    "ask": ["Bash(git push *)", "Bash(pnpm db:reset)"],
    "deny": ["Read(**/.env)", "Edit(**/.env)"]
  },
  "hooks": {
    "PostToolUse": [
      { "matcher": "Write|Edit",
        "hooks": [ { "type": "command", "command": "node", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/format.mjs"] } ] }
    ]
  }
}
```

`format.mjs` is in the [hook recipes](../agents/hooks-automation-prompt.md#recipes). Guards against destructive commands and leaked keys come with the plugin.

Personal files: `~/.claude/CLAUDE.md` for habits ("answer in German, code in English"), `~/.claude/settings.json` for mode, model, and effort. They don't reach cloud sessions or teammates.

Commit: `CLAUDE.md`, `.claude/` without `settings.local.json`, `.mcp.json`. Ignore: `CLAUDE.local.md`, `.claude/settings.local.json`, `.claude/worktrees/`.

### Phase 4: Verify

1. `setup-audit`: dead hooks and rules, misspelled tools, commands in `CLAUDE.md` that don't exist, literal tokens, startup cost.
2. `/context all`: are the expected memory files, rules, and skills loaded?
3. Edit one file and see the hook run. Try one denied command and see it blocked.
4. A fresh session with a real small task. What it had to ask or guess is what `CLAUDE.md` lacks.

## Work across sessions

- State of the work belongs into git, an issue, or a handoff file, **not** into `CLAUDE.md`. `handoff` writes one and checks it against the repository when the next session starts.
- Decisions that stay go into `CLAUDE.md` or an ADR; the plan of a large feature into `SPEC.md` or `plan.md` on its branch.
- Two streams at once: one worktree and one session each.
- `/memory` opens the instruction files and Claude's own notes. It does not save the state of your work.

## Troubleshooting

| Symptom | Look at |
|---|---|
| The plugin's skills are missing | `/plugin`, Errors tab. In a team repository each person installs the plugin once |
| A skill is there but never chosen | `skill-audit`; the listing budget is shared by all skills |
| Hooks run on Linux and not on Windows | Git Bash missing, or a script checked out with CRLF |
| It works locally and not in the cloud | The file is in `~/.claude`, not in the repository |

## Remember

> **A good setup is short: commands, decisions, traps, a few rules with a scope, and guards that were seen to work.**
