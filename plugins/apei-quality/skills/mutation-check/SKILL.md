---
name: mutation-check
description: Breaks the changed lines on purpose, one small edit at a time in a temporary copy, and lists the breaks that no test notices. Use when someone asks "are these tests any good", "would the tests catch a bug here", or "mutation testing", or when an agent wrote both the code and its tests.
argument-hint: "--cmd \"pytest tests/test_pay.py\" [--base main]"
---

# Mutation check

Coverage shows which lines the tests run. It does not show whether anyone checks the result. This script changes `<` to `<=`, `and` to `or`, a returned value to nothing, or takes out a call, and runs your tests each time. If they still pass, they do not protect that line.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/mutate_changes.py" --cmd "pytest -q tests/test_pay.py"        # uncommitted lines
python3 "${CLAUDE_SKILL_DIR}/scripts/mutate_changes.py" --cmd "npm test -- pay" --base main        # lines of this branch
python3 "${CLAUDE_SKILL_DIR}/scripts/mutate_changes.py" --cmd "go test ./pay" --files pay/fee.go   # every line of a file
python3 "${CLAUDE_SKILL_DIR}/scripts/mutate_changes.py" --list --base main                         # show the breaks, run nothing
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

Choose the narrowest test command: it runs once per break. `--max` (default 40) and `--time` (default 600 seconds) set the limits. The script says what they left out.

It runs your test command, so read the command before you approve it. The edits happen in a temporary copy of the project. Your files stay as they are, even if the run is killed: links are copied so that nothing leads back to them.

| Exit | Meaning |
|---|---|
| 0 | The tests noticed every break that was tried |
| 1 | At least one break survived |
| 2 | Could not tell: the command hides a failure (`pytest \| tail -1`), the unchanged tests fail in the copy, none of them ran, nothing can be broken, or time ran out |

## What the results mean

| Result | Meaning |
|---|---|
| `never-loaded` (HIGH) | The tests pass even when the file holds nonsense. They test something else, often an installed or built copy |
| `boundary` | No test uses the value exactly at the limit |
| `condition` | No test tells the two outcomes of `and`/`or`, `==`/`!=`, or `not` apart |
| `returned-value`, `removed-call` | The tests run the code but do not look at what it returns or does |
| `removed-error` | No test expects this error |
| `arithmetic`, `constant` | No test depends on this operator or number |
| timed out | Usually a loop that no longer ends, or that prints without end. The tests did not pass, so it counts as noticed |
| did not compile | Says nothing about the tests |

## Act on the results

1. Start with `never-loaded`. Until that is fixed, every other result is worthless.
2. Take survivors on conditions, returned values, and errors next. For each one, ask which wrong behavior a user would see, and write a test for that behavior.
3. Leave survivors that change nothing anyone could observe, such as a cache size or a log format. Mark a lasting one with `apei-allow: reason` on the line.
4. Run it again with the same command.

Do not write tests that repeat the code to kill a break, such as asserting that a constant is 100. Do not chase zero survivors. The number depends on which breaks were tried, so it is not a grade.

## Traps

- **Some breaks cannot be noticed.** `i < n` and `i != n` behave the same in a loop that counts up by one. Check this before you write a test for it.
- **Snapshots notice everything and mean little.** A snapshot that someone updates without reading "catches" every break. Look at what noticed it.
- **A linked package can point back to your real folder.** Then the tests load your files and not the copy. The script finds this as `never-loaded`.
- **Shared state makes false successes.** If one break leaves a bad database or file behind, later runs fail for that reason. The script runs the unchanged tests again at the end and tells you when they fail.
- In Go, the script swaps `return x, err` for `return x, nil`. A survivor there means that a failure could be reported as success without a test noticing.

## When a dedicated tool is better

For a whole code base, use [mutmut](https://github.com/boxed/mutmut) (Python), [StrykerJS](https://github.com/stryker-mutator/stryker-js), PIT (Java), or cargo-mutants (Rust). They know the types, pick the tests per break, and run in parallel. This script needs no setup and looks only at your change.

## When not to use it

Not for a slow suite that you cannot narrow down, for a flaky one (run `flaky-check` first), or for tests that write to a real service. To see whether a test fails without your change at all, `test-first` in the `apei` plugin is quicker.

## Measured

On 23 December 2026 we ran it on seven small projects of our own (Python, JavaScript, Go, Rust, Java, Ruby, PHP), each with two weak tests. It found the missing boundary and side-effect tests in all seven, and the untested error in six (Rust errors are not removed). We also generated breaks for public projects without running them: of 441 from nine projects that we had not used before, 436 still parsed. The five that did not were Ruby, and we fixed both causes. On this library's own `shared/apei_report.py`, 16 of 40 breaks survived.

## Limits

- It covers Python (parsed) and JavaScript, TypeScript, Go, Rust, Java, Kotlin, C#, Ruby, PHP, Swift, Solidity, Scala, Dart, C, and C++ (token by token). A break in a typed language may not compile. In [what it breaks](references/what-it-breaks.md) you find the list per language; read it when you expected a break that is missing.
- The copy has no files that git ignores, except `node_modules`, `.venv`, and `vendor`, which are linked. Tests that need `.env` or a build folder fail in the copy, and the script says so.
- What the test command writes into a linked dependency folder lands in the real one.
- After a hard kill, a folder named `mutation-check-...` stays in the temporary directory. Remove the links inside it before you delete it.

## Remember

> A survivor is a question, not a verdict: which bug could be here without anyone noticing? Answer it with a test, or with a reason.
