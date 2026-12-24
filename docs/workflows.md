# Workflows: many agents, one script

The core plugin ships three [dynamic workflows](https://code.claude.com/docs/en/workflows). A workflow is a script that starts agents, passes results on, and gives you one answer. They cost more than a normal request, because each agent reads for itself.

**State of testing:** the scripts are tested with stand-ins for the agents: normal runs, empty input, agents that fail, and the stop rules (`tests/test_workflows.py`). `claude plugin validate` accepts them. We have not run them with real agents yet, so begin with two or three files.

| Command | What it does | Agents |
|---|---|---|
| `/apei:verify-findings` | Reviews each changed file. For each finding, another agent tries to prove it wrong. You get what survived, what could not be decided, and what was refuted and why | 1, plus one per file, plus one per finding (at most 4 per file) |
| `/apei:check-claims` | Splits a report or pull request text into single claims and checks each in the repository. You get a table: true or false, "ran", "read", or "not verified", and the evidence | 1, plus one per claim (at most 25) |
| `/apei:sweep-change` | Makes the same small change in many files. One file first, then batches in separate worktrees, each checked by a second agent and your own test command | 4, plus two per batch of 5 files |

The first line of each run says how many agents it may start. Claude Code warns when a run plans more than 25. Stop a run in `/workflows` with `x`.

## Examples

```text
/apei:verify-findings
/apei:verify-findings {"base": "main", "perFile": 2}
/apei:verify-findings ["src/pay.ts", "src/refund.ts"]

/apei:check-claims {"file": "report.md"}

/apei:sweep-change {"change": "Replace getCwd() from utils with process.cwd()", "files": ["src/a.ts", "src/b.ts"], "check": "npm test"}
```

You can also describe the job and let Claude fill in the arguments. If something is missing, the workflow starts no agent and says what it needs.

## What to know before `sweep-change`

- Commit your work first. If one of the files has uncommitted changes, the run stops before it begins.
- The check has to pass when only a part of the files is changed. To rename a function that everything calls, add the new name first, sweep the callers, and remove the old name at the end.
- It changes the content of files. It does not move or delete them.
- A new worktree has no installed dependencies. Use a check that runs without them, or have Claude Code copy the folder with [`.worktreeinclude`](https://code.claude.com/docs/en/worktrees#copy-gitignored-files-into-worktrees), which takes time and space for each worktree.
- It stops when the first file fails, and again when more than half of a group of four batches fails. It repeats nothing.
- The result is in your working tree, not committed. With `"apply": false` it stays on separate commits.

## Before the first run

Workflows need a paid plan or API access. On Pro, turn on **Dynamic workflows** in `/config`. `claude -p` cannot ask you, so something has to allow the run beforehand: an allow rule, auto or bypass mode, a `PreToolUse` hook, or the program that starts Claude Code ([documentation](https://code.claude.com/docs/en/workflows#approve-the-plan-before-it-runs)). The rule `Workflow` allows all workflows, `Workflow(<name>)` one of them. We did not test that form with a plugin prefix, as in `Workflow(apei:verify-findings)`.

## When a workflow is too much

For one or two files, ask for the `diff-reviewer` or `claim-verifier` agent. For a yes or no about your tests, `/apei:prove-done` runs them without extra agents.
