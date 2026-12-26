---
name: long-run
description: Plans and tracks work that takes hours or several sessions, with a task ledger in which "done" needs a command that exits 0. Use when a task is too big for one conversation, before starting /goal, /loop, or a workflow, for overnight runs, or to pick up such work again.
argument-hint: "[goal]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/progress.py" status *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" status *) Bash(python "${CLAUDE_SKILL_DIR}/scripts/progress.py" next *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" next *)
---

# Long run

Long work fails in known ways: the agent starts everything at once, calls a feature finished after a unit test, or a new session does not know what the last one tried ([Anthropic's account](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)). The remedy is a list outside the conversation, one item at a time, and a proof for each. This script keeps the list as JSON and refuses to mark an item done until its command has passed.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" init "Move billing to the new API" --limit "do not touch the schema"
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" add "Port the client" --proof "npm test -- client"
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" add "Port the webhook" --proof "npm test -- webhook" --after 1
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" next              # goal, limits, next item, notes
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" start 1
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" prove 1           # exit 0 makes it done
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" verify            # repeats proofs that are older than the code
python3 "${CLAUDE_SKILL_DIR}/scripts/progress.py" status
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Also: `block 2 "needs a key"`, `note 1 "..."`, `reopen 1 "why"`, and `seen 3 "what was observed"` for items added with `--look` instead of `--proof`. Exit code 0 = done as asked, and for `status` and `verify` that everything is done and proven on the present code; 1 = open or refused; 2 = no ledger, or it cannot be read.

`prove` and `verify` run commands of your project, so they are not pre-approved here.

| State | Meaning |
|---|---|
| `done` | The proof passed on exactly this code |
| `older` | It passed, and files have changed since. `verify` runs it again, and opens the item if it fails |
| `seen` | A person or agent looked. The report counts these apart |
| `doing`, `todo`, `blocked` | Open. Someone who writes "done" into the file by hand gets `doing` |

## Steps

1. **Cut the work** into items of one sitting, each with a proof that fails now. For a feature, take the check closest to the user: a request to the endpoint, a browser test. Write the limits in the user's words.
2. **Show the list to the user** before a run without supervision: the items, the proofs, how it runs, and what it may cost.
3. **Work on one item.** Start with `next`, end with `prove` and a commit. After three failures the script asks for another approach: write down what was ruled out, then block or ask.
4. **Before you say it is finished**, run `verify --all`. A later item may have broken an earlier one.
5. **Report** the output of `status`, with what is blocked and what was only looked at.

Read [references/claude-code-features.md](references/claude-code-features.md) when you choose how the run keeps going: `/goal`, `/loop`, background sessions, workflows, worktrees, budgets, and what survives a restart.

## Keep it going

| Situation | Use |
|---|---|
| Work through the list in this session | `/goal progress.py status prints "ALL DONE", or stop after 40 turns` in auto mode |
| Wait for something outside, such as CI | `/loop 10m ...`, or a background command that ends when it is ready |
| Many equal, independent items | A workflow or subagents, each in its own worktree |
| Without an open session | A routine, or `claude -p` with `--max-budget-usd` in CI |

The judge behind `/goal` [reads the conversation and runs nothing](https://code.claude.com/docs/en/goal), so the condition has to be something that Claude prints. That is what `status` is for.

## With other skills

- `prove-done` finds and runs the checks of the whole project, for one change. Use its command as a proof here.
- `handoff` writes what a ledger cannot hold: decisions, dead ends, and the state of git. Write one when a session ends in the middle of an item.

## Traps

- **A proof that passes before the work** proves nothing. The script says so when the code did not change between `start` and `prove`.
- **`npm test | tail` and `|| true`** hide the exit code, and `true`, `cat FILE`, or `test 1 = 1` cannot fail. Such proofs are refused. `prove` also keeps an item open when no test ran or every test was skipped.
- **The agent weakens the test** to get to "done". The ledger does not see that; run `diff-integrity` on the branch.
- **`/rewind` restores files that were edited with Claude's tools**, not what [shell commands changed](https://code.claude.com/docs/en/checkpointing). Commit after every item.
- **More agents are not faster** when items touch the same files.

## Limits

- The ledger proves that a command exited with 0, not that the command checks the right thing.
- Any change to any file makes proofs older, a text file too. That is strict on purpose. Files that git ignores do not count.
- `.progress.json` holds your titles, notes, and commands. Keep keys out of it, and decide whether it belongs into git: yes when others continue the work.
- Not worth it for work of an hour. Claude's own task list is enough there.

## Measured

On 24 December 2026: 19 tests on made-up projects, among them a "done" typed into the file, an edit after a proof, a proof that ran no test, and a damaged ledger. The rule for worthless proofs refused 25 of 3,396 distinct `package.json` scripts of 150 public projects for a hidden exit code, and 9 that only print something. Whether agents finish more with it has not been measured.

## Remember

> A long run is many short ones with a memory. The memory is a file, and "done" is an exit code.
