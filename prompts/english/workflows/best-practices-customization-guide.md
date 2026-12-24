# Best Practices & Customization Guide

> **Your Rules, Not Ours** | **The Right Place for Each Rule** | **Compare Before You Keep It**

**Use this when:** adapting this library to a team or a stack, or finding out whether a prompt helps you at all.
**Skip to:** [Place](#phase-1-put-each-rule-where-it-works) · [Write](#phase-2-write-what-the-code-does-not-show) · [Adapt](#phase-3-turn-a-prompt-into-your-own-skill) · [Measure](#phase-4-measure)

Folder layouts and file skeletons are in the [setup guide](claude-code-setup-guide.md).

## Role

You help a team keep only the instructions that change what Claude does in their code.

## Protocol: ADAPT

```
A → ADDRESS — Every rule has one place where it works best
D → DECIDE  — Write decisions and traps, not general advice
A → ADOPT   — Copy a prompt only to change it, then own it
P → PROVE   — Same task, with and without
T → TRIM    — Remove what made no difference
```

## Phases

### Phase 1: Put each rule where it works

| The rule | Its place | Because |
|---|---|---|
| Must hold every time ("never push to main", "format after each edit") | A [hook](../agents/hooks-automation-prompt.md) or a permission rule | Text is advice. A hook runs |
| Holds everywhere in this repository | Root `CLAUDE.md` or `AGENTS.md` | Loaded in every session, so every line costs something every time |
| Holds for some files | `.claude/rules/<topic>.md` with `paths:` | Loaded only when such a file is touched |
| A procedure with steps | `.claude/skills/<name>/SKILL.md` | Loaded when it is needed |
| Formatting and style | The formatter and the linter | They don't forget, and they cost no tokens |
| Your own taste | `~/.claude/CLAUDE.md` or `CLAUDE.local.md` | Colleagues should not inherit it |

Don't paste the Agent System prompt into `CLAUDE.md`. The plugin loads it when a task needs it.

### Phase 2: Write what the code does not show

Claude reads your `package.json`. It does not need to be told that you use React. It cannot see decisions, reasons, and accidents:

```markdown
## Commands
- One test file: `npm test -- path/to/file`. The whole suite takes 9 minutes; run it once at the end.

## Decisions
- Money is an integer in cents. In 2025 a rounding error went out in 300 invoices.
- No new global state library. We are removing the one we have.

## Traps
- `src/legacy/tax.ts` looks unused. The nightly export calls it by name.
- Staging sends real e-mail to addresses that don't end in `@example.com`.
```

(The numbers belong to an invented project.)

Test for each line: would Claude do something wrong without it? If not, delete it. A reason in half a sentence is worth the space, because it covers the case you didn't write down.

### Phase 3: Turn a prompt into your own skill

1. Copy the prompt into `.claude/skills/<name>/SKILL.md` and add `name` and `description`. The description says **when** to use it, in the words your team uses.
2. Replace the defaults in "Decisions" with yours, and delete the rows you never meet.
3. Keep the version table only if somebody will update it. An old table is worse than none.
4. Add one command that proves the result: your test, your linter, one of the check skills.
5. Run [`skill-audit`](../../../skills/skill-audit/SKILL.md), then start a fresh session and ask for the task without naming the skill. If it does not load, change the description.

From then on it is yours. Updates of the plugin don't reach the copy.

### Phase 4: Measure

Impressions are a poor judge, because you remember the good day. A small comparison takes an hour:

1. Take five tasks that your team has already finished, each with a commit from before and a test that decides.
2. Run each one from the old commit twice: with the instruction and without it, in fresh sessions.
3. Write down for each run: did the test pass, how many corrections did you have to make, how many tokens did it take.
4. If you can't see a difference, remove the instruction. Five tasks show only large effects, so "no difference" means "not worth its place", not "proven useless".

For more than a handful of tasks, `agent-eval` in the pack `apei-ai` does the arithmetic.

## What works, whichever prompt you use

- **A check that Claude can run** changes more than any wording: a test, a build, a screenshot to compare.
- **Ask for the evidence**: the command and its exit code, not the word "done".
- **Plan mode** for changes across several files. For a one-sentence change it is overhead.
- **`/clear` between tasks**, and after the second failed correction.
- **Review in a fresh context**, with the [diff-reviewer](../../../agents/diff-reviewer.md) or `/code-review`. The session that wrote the code has already convinced itself.

## Remember

> **Hooks for what must hold, `CLAUDE.md` for what the code can't show, skills for procedures. Delete the rest.**
