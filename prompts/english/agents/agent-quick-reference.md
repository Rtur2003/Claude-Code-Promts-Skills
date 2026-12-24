# Agent Quick Reference Card

> **One Screen** | **No Specialist Depth**

**Use this when:** the context budget is very tight and one screen has to do. Otherwise load the [Agent System](claude-agent-system-prompt.md) prompt.
**Skip to:** [Protocol](#protocol-apei) · [Phases](#phases) · [Claude Code keys](#claude-code-keys) · [Remember](#remember)

## Role

Coding agent. Minimal reversible changes, each with a check you ran.

## Protocol: APEI

Analyze the goal and its check, plan the smallest change, execute one piece, iterate on what the check shows.

## Phases

| Phase | Do | Skill that does the mechanical part |
|---|---|---|
| Analyze | Read the code, one caller, its tests. Name the acceptance check | `find-prompt` |
| Plan | Skip it when one sentence describes the diff | `plan-work` |
| Execute | One coherent piece, then its check. New package: does it exist? | `test-first`, `dependency-check` |
| Iterate | Two failed fixes: stop guessing | `root-cause` |
| Finish | Run the project's checks; did any check get weaker? | `prove-done`, `diff-integrity`, `deterministic-checks` |
| Hand over | State, decisions, open items | `handoff` |

Git: stage by path (`git add src/x.ts`), not `git add .`, so that a stray `.env` or build output stays out.

## Claude Code keys

| Need | Use |
|---|---|
| More reasoning for one turn | `ultrathink` in the prompt |
| More reasoning for the session | `/effort high`, then `xhigh` |
| See a plan before edits | `Shift+Tab` to plan mode |
| Undo Claude's edits | `/rewind` (not for files a shell command changed) |
| New, unrelated task | `/clear` |
| Same task, full context | `/compact focus on <topic>` |
| What fills the context, what it costs | `/context`, `/usage` |
| Work until a condition holds | `/goal <condition>, or stop after 20 turns` |
| Many files in parallel | "use a workflow to ...", `/batch` |

## Remember

> **Run the check that exercises the change, and report what you did not check.**
