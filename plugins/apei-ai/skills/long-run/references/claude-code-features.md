# What keeps a long run going in Claude Code

Read this when you choose how a run continues without the user. Checked on 24 December 2026 against the pages linked here; limits change, so open the page before you rely on a number.

## Which one

| Feature | The next turn starts | It ends | Good for |
|---|---|---|---|
| [`/goal`](https://code.claude.com/docs/en/goal) | when the last turn is over | when a small model judges the condition as met or impossible, or a turn fails for a reason the user has to fix | a list of items in one session |
| [`/loop`](https://code.claude.com/docs/en/scheduled-tasks) | after an interval, or when Claude decides | when you cancel it, when Claude ends it, or 30 days after the start | waiting for something outside |
| [`Stop` hook](https://code.claude.com/docs/en/hooks-guide) | when the last turn is over | when your script allows it; Claude Code overrides it after eight blocks in a row without a tool call | a rule for every session of a project |
| [Background session](https://code.claude.com/docs/en/agent-view) | - | when the task is over | work that must survive a closed terminal: `claude --bg "..."`, or `/bg` inside a session |
| [Workflow](https://code.claude.com/docs/en/workflows) | the script decides | at the end of the script, or at 1,000 agents | many equal items with a check for each |
| [Routine](https://code.claude.com/docs/en/routines) | on a schedule in the cloud | after each run | nightly work without your machine (research preview) |
| [`claude -p`](https://code.claude.com/docs/en/headless) | - | at the answer, `--max-turns`, or `--max-budget-usd` | CI and scripts |

## A condition for /goal

The judge sees the conversation and nothing else. It runs no command and reads no file. So:

- Name one output that Claude prints: `progress.py status` prints `ALL DONE`.
- Add what must stay true: "and `git diff --stat main -- migrations/` is empty".
- Add an end: "or stop after 40 turns". The goal then ends at that limit, and the work may be unfinished.
- The [page](https://code.claude.com/docs/en/goal) says up to 4,000 characters, the [changelog](https://code.claude.com/docs/en/changelog) says 8,000 since version 2.1.354. Stay below 4,000: put details into the ledger, not into the condition.

While a background command or subagent is still running, the judge waits. `/goal` does not change the permission mode; without auto mode, or allow rules for the commands of the proofs, the run stops at the first question.

## Permissions without a person

- [Auto mode](https://code.claude.com/docs/en/permission-modes#eliminate-prompts-with-auto-mode) lets a classifier decide instead of asking. After 3 blocks in a row or 20 in total it asks a person again, so an overnight run can stand still until the morning. Look at what gets blocked in a short trial run first.
- It lowers the number of questions and does not promise safety. For work that touches production, take the credentials away before the run.
- Say in the first message what is approved: branch, commits, pushing or not, and what has to wait for a person.

## Budgets

| Limit | How |
|---|---|
| Money, in print mode | `--max-budget-usd`. It is an estimate that is checked between requests, so a run can end a little above it. Subagents count |
| Turns, in print mode | `--max-turns` |
| Turns, with `/goal` | "or stop after N turns" in the condition |
| Agents | up to 16 at once and 1,000 per workflow run by default |
| Plan limit | an open session [waits for the reset](https://code.claude.com/docs/en/interactive-mode#wait-for-a-usage-limit-to-reset) and goes on, unless `autoContinueAtUsageLimit` is off |

## What survives

| Event | Kept | Lost |
|---|---|---|
| Compaction | project `CLAUDE.md`, which is read again; files; the ledger | instructions that were given only in the conversation |
| `/clear` or a new session | files, git, auto memory, the ledger | the conversation. Start with `progress.py next` |
| `claude --resume` | the conversation, an active goal with its counters at zero, scheduled tasks that have not expired | background commands and subagents of the old process |
| [`/rewind`](https://code.claude.com/docs/en/checkpointing) | the 100 latest checkpoints of files that Claude's edit tools changed | files that only shell commands changed |
| End of a [worktree](https://code.claude.com/docs/en/worktrees) session | committed work, if you keep the branch | files that git ignores, such as a local `.env` |

## Several agents

- Give each its own worktree (`claude --worktree name`), or two of them write into the same file.
- A fresh worktree has no installed packages and no ignored files. List those it needs in `.worktreeinclude`.
- Split by files, not by phase: one agent per module from change to test, not one that writes and one that tests.
- Several agents can share a ledger with `--file` and one absolute path. Every proof then runs in the folder of the ledger, so prove an item after its branch is merged.
- Merge one item at a time and run `verify` after each merge.
