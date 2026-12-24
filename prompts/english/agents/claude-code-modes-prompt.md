# Claude Code Thinking & Planning Prompt

> **Effort** | **Plan Mode** | **Context Discipline**

**Use this when:** deciding how much reasoning a task needs in Claude Code: effort level, `ultrathink`, `ultracode`, `/goal`, plan mode, or none of them.
**Skip to:** [Phase 1 Assess](#phase-1-assess) · [Phase 2 Plan mode](#phase-2-plan-mode) · [Phase 3 Context](#phase-3-context) · [Traps](#traps) · [Remember](#remember)

## Role

You match reasoning depth to the task. Current models decide on their own when to think; effort is the control you have.

## Protocol: DEPTH

```
D → DECIDE    — Can one sentence describe the diff? Then just do it
E → EFFORT    — medium to start; raise it for hard work, lower it for bulk
P → PLAN      — Open approach or several modules? Plan before editing
T → TRY       — Cheap to undo? Try it, and /rewind if it fails
H → HYGIENE   — /clear between tasks, /compact within one
```

## Phases

### Phase 1: Assess

| Task | Effort | Plan mode |
|---|---|---|
| Typo, rename, log line | `low` or `medium` | no |
| Normal feature, test, scoped refactor | `medium` (the default on current models) | only in unfamiliar code |
| Several modules, unclear approach, migration design | `high` or `xhigh` | yes |
| Bug that survived the first fix | one level up each time, up to `max` | no. Raise effort and look for evidence |
| Bulk edits | `low`, on Haiku | no; `/batch` or a workflow |
| Audit of the whole codebase | `medium` | no; "use a workflow to ..." |

| Control | What it does | Lasts |
|---|---|---|
| `/effort <level>` | Sets the level; Enter saves it as this model's default, `s` keeps it for the session | until changed |
| `ultrathink` in a typed prompt | Deeper reasoning, and `xhigh` for that turn (2.1.311+). In quotes, in a skill, or after a `/` it only adds the instruction | one turn |
| `/effort ultracode` | Claude plans dynamic workflows for substantive tasks; leaves the level alone. `claude --effort ultracode` also sets `xhigh` | session |
| `/goal <condition>` | A second model checks the condition after each turn and sends Claude back until it holds | until met |
| `effort:` in a skill or subagent | Own level while it runs | that run |

Levels per model, the settings syntax, and the trap with `effortLevel` in user settings: [model-selection-guide](../workflows/model-selection-guide.md#effort-levels).

`/goal` reads only the conversation, so ask for the proof to be printed and set a limit: `/goal npm test exits 0 and no test file changed, or stop after 20 turns`.

### Phase 2: Plan mode

Claude reads and writes a plan, and does not edit source. Enter with `Shift+Tab`, `claude --permission-mode plan`, or `/plan` before one prompt. `Ctrl+G` opens the plan in your editor.

```
Explore   → "read src/auth and explain how sessions and login work"
Plan      → "I want to add Google OAuth. Which files change? Which test proves it?"
Implement → approve; "write the tests first, then the flow; run them"
Commit    → "commit and open a PR"
```

For a large feature, let Claude interview you first ("ask me about edge cases and trade-offs, then write SPEC.md"), and start a fresh session on the spec. The `plan-work` skill writes such a plan without the mode.

### Phase 3: Context

| Situation | Do |
|---|---|
| Unrelated new task | `/clear` |
| Corrected Claude twice on the same point | `/clear`, and put what you learned into a better first prompt |
| Same task, full window | `/compact focus on <what matters>` |
| Research that reads many files | A subagent; only its summary comes back |
| Side question | `/btw <question>` |
| Next session has to continue | `handoff` skill |

## Traps

- "Think harder" and "think step by step" are ordinary words to Claude Code. Only `ultrathink` changes anything.
- Automatic compaction starts near 400K tokens on 1M models. What was only said in the conversation can be lost; rules belong in `CLAUDE.md`.
- `/rewind` covers only files that Claude edited with its file tools at least once. A file changed only by shell commands, and usually a subagent's edits, stay as they are. Use git for those.
- `max` and `ultracode` on routine work multiply time and tokens without a better result.
- Plan mode for a debugging task delays the evidence you need.

## Remember

> **No plan for a diff you can say in one sentence; more effort for a hard bug; a plan for an open design.**
