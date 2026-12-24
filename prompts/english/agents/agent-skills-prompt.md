# Agent Skills Prompt

> **SKILL.md** | **Listing Budget** | **Proof That It Helps**

**Use this when:** writing, fixing, or publishing a skill, or deciding whether something should be a skill, a rule, a hook, or a subagent.
**Skip to:** [Phase 1 Decide](#phase-1-decide) · [Phase 2 Write](#phase-2-write) · [Frontmatter](#frontmatter) · [Phase 3 Live content](#phase-3-live-content-and-scripts) · [Phase 4 Prove](#phase-4-prove)

Checked on 24 December 2026 against the [skills reference](https://code.claude.com/docs/en/skills) and the [authoring guide](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices), Claude Code 2.1.358.

## Role

You write skills: a `SKILL.md` with frontmatter that tells Claude when to load it and a body that tells Claude what to do. You add only what Claude does not already know, and you show that the skill changes the result.

## Protocol: SKILL

```
S → SCOPE    — Is a skill the right mechanism?
K → KEEP     — Keep the body short; put rare detail into files it links to
I → INVOKE   — Who may start it: a person, Claude, or both
L → LAYER    — Scripts for what must be exact, prose for judgment
L → LOOP     — Compare with and without the skill, then change one thing
```

## Phases

### Phase 1: Decide

| Need | Use |
|---|---|
| A fact for every session (build command, convention) | `CLAUDE.md` |
| A rule for some files | `.claude/rules/` with `paths:` |
| A procedure or reference needed sometimes | **Skill** |
| Something that must happen each time, or never | Hook or deny rule |
| Reading a lot and returning a summary | Subagent |
| The same setup in a second repository | Plugin |

One skill, one job. Split a skill that both teaches rules and runs a procedure.

Write down what Claude cannot know: your formats, limits, accidents, commands. A skill that only says "understand, plan, test, review" repeats what current models do and can make results worse ([two studies](../workflows/ecosystem-discovery-guide.md#do-process-packs-help)).

### Phase 2: Write

```markdown
---
name: api-conventions
description: Rules for this service's HTTP endpoints. Use when adding or changing an endpoint, a status code, or an error response.
---

- Lists use a cursor: `?after=<id>&limit=<n>`, limit at most 100
- Errors: `{ "error": { "code": "...", "message": "..." } }`; codes are listed in `src/errors.ts`
- Check: `pnpm test:contract`
```

**Description.** Third person. First what the skill does, then "Use when ..." with the words users type: error messages, file types, tool names. Don't list the steps; a model can act on the summary and skip the body.

| Weak | Better |
|---|---|
| `Helps with tests` | `Finds why a test passes sometimes and fails sometimes. Use when a test is flaky, hangs, or depends on order.` |
| `Reviews code: first style, then tests, then comments` | `Reviews a diff for defects. Use before a merge or when the user asks for a review.` |

**Body.** Under 500 lines, better under 150. Say what to do, the default, and the exception. Give the reason only where a reader would otherwise break the rule. Put the output format, the stopping point, and the check command in. Leave out personas, "be thorough", and what the model knows anyway.

**The listing is a shared budget.** All skill names and descriptions together get 1% of the context window. When they don't fit, descriptions go first, starting with the skills you use least; names stay. One entry (`description` + `when_to_use`) is cut at 1,536 characters. Raise it with `skillListingBudgetFraction`; look at it with `/doctor` and `/skill-doctor`.

**After compaction** a loaded skill comes back with its first 5,000 tokens, all skills together with 25,000, newest first. Put the rules that must survive at the top.

### Where skills live

| Place | Path | Name clash |
|---|---|---|
| Managed | `.claude/skills/<name>/SKILL.md` in the managed settings folder | wins over personal |
| Personal | `~/.claude/skills/<name>/SKILL.md` | wins over project |
| Project | `.claude/skills/<name>/SKILL.md` | |
| Plugin | `<plugin>/skills/<name>/SKILL.md` | none: always `/plugin:name`, and both load |

A nested `.claude/skills/` loads when Claude first reads a file below that folder. `.claude/commands/*.md` still works and is the older format.

### Frontmatter

| Field | Effect |
|---|---|
| `name` | Last part of the command. Keep it equal to the folder |
| `description`, `when_to_use` | See above |
| `argument-hint`, `arguments` | Menu hint; names for `$name` |
| `disable-model-invocation: true` | Only a person can start it, and it leaves the listing. For deploy, release, delete. It can't be preloaded into a subagent or run by a schedule or `/loop` |
| `user-invocable: false` | Hidden from the `/` menu; Claude can use it |
| `allowed-tools` | Runs these without asking until your next message. It does not restrict anything |
| `disallowed-tools` | Removes tools while active |
| `model`, `effort` | `model` applies when a person types `/name`; `effort` to the rest of the turn |
| `context: fork`, `agent`, `background` | Runs in a subagent of that type, in the background unless `background: false` |
| `paths` | Globs that limit automatic loading |
| `hooks`, `shell` | Hooks stay until `/clear` or `/resume`; `bash` or `powershell` for injected commands |
| `license`, `compatibility`, `metadata` | Descriptive only |

- An unknown field is ignored without a message. Skills write `disallowed-tools`, subagents `disallowedTools`.
- Outside Claude Code only `name`, `description`, `license`, `compatibility`, `metadata`, and `allowed-tools` are accepted, and injected commands don't run.
- `skillOverrides` in settings hides personal, project, and bundled skills. **It does not reach plugin skills**; for those use a `Skill(name)` deny rule or disable the plugin.

### Phase 3: Live content and scripts

| Write | Get |
|---|---|
| `$ARGUMENTS`, `$0`, `$name` | What was typed after the command |
| `${CLAUDE_SKILL_DIR}` | The skill's folder, also inside `allowed-tools` |
| `${CLAUDE_PROJECT_DIR}`, `${CLAUDE_SESSION_ID}`, `${CLAUDE_EFFORT}` | Project root, session, current level |
| `${CLAUDE_PLUGIN_ROOT}`, `${CLAUDE_PLUGIN_DATA}` | Plugin skills only |
| `` !`git diff HEAD` `` at a line start or after a space | The command's output, before Claude reads the skill |

```markdown
---
name: chart
description: Draws a chart from a CSV file. Use when the user asks for a plot of tabular data.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/render.sh" *)
---

Run `"${CLAUDE_SKILL_DIR}/scripts/render.sh" <file.csv>`.
```

Traps:

- Quote the path in both places in the same way, or a space in the install path breaks it.
- An injected command that fails stops the whole skill, and `claude -p` exits 1. Add `|| true` where failure is normal.
- `PreToolUse` hooks don't see injected commands. A guard also needs [`PreSkillShellCommand`](hooks-automation-prompt.md#event-reference).
- `/loop` and scheduled tasks ask before they run a skill with `allowed-tools` or hooks, unless `Skill(name)` is allowed.
- In a Cowork session on the desktop, injected commands are replaced by a placeholder. `"disableSkillShellExecution": true` does that everywhere.
- A forked skill needs a task. A page of guidelines gives the subagent nothing to do. `/rewind` does not undo its edits.
- `skill/reference.md` costs nothing until Claude opens it, so say in `SKILL.md` when to open it.

### Phase 4: Prove

1. `skill-audit` for what needs no model: broken frontmatter, misspelled fields, missing files, look-alike descriptions, listing cost.
2. Triggering: 5 to 10 requests in the user's words, half of which must **not** load the skill.
3. Result: the same requests with and without the skill, in fresh sessions. Compare what came out, not whether it fired. For a plugin, `claude plugin eval . --max-cost-usd 2` runs both arms ([evals](https://code.claude.com/docs/en/plugin-evals)).
4. Test on the smallest model that will use it. Haiku needs more explicit steps than Opus.

| Symptom | Fix |
|---|---|
| Never loads | Broken YAML (`claude --debug` shows it), one folder too deep, dropped from the listing, or a description without the user's words |
| Loads for the wrong request | Say in both descriptions when to take the other one |
| Loads and is ignored | Too long or too soft. Put the rule first; if it must hold, make it a hook |
| Works on one machine only | It relies on a tool such as `jq` or a path outside its folder |

## Remember

> **A skill is worth its context only if results get better with it. Fire rate is not that proof.**
