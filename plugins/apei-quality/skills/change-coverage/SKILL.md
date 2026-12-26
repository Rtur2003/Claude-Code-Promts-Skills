---
name: change-coverage
description: Lists the changed lines that no test runs, error handling first, by comparing an existing coverage report with the diff. Use when someone asks "is my change tested", "what is not covered in this PR", or wants a coverage limit for new code only, after tests ran with coverage.
argument-hint: "[coverage/lcov.info] [--base main] [--min 80]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/uncovered_changes.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/uncovered_changes.py" *)
---

# Change coverage

A project at 85% can merge a change that no test ever runs. This script reads the report your coverage tool already writes, looks only at the lines you changed, and lists the ones that never ran. Error handling comes first, because that is what new tests miss most: in one study, tests of agent-written pull requests missed 81% (Python) and 86% (Java) of the changed lines inside `try`/`catch` ([arXiv 2607.18057](https://arxiv.org/pdf/2607.18057)).

## Run it

Run the tests with coverage first. Then:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/uncovered_changes.py"                                    # uncommitted lines, usual report names
python3 "${CLAUDE_SKILL_DIR}/scripts/uncovered_changes.py" coverage/lcov.info --base main     # what this branch added
python3 "${CLAUDE_SKILL_DIR}/scripts/uncovered_changes.py" coverage.xml --base main --min 80  # a limit for CI
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

| Tool | Command that writes a report it reads |
|---|---|
| coverage.py | `coverage run --source=src -m pytest`, then `coverage xml`, `json`, or `lcov` |
| Jest, Vitest, c8, nyc | the `lcov` or `json` reporter |
| Node's own runner | `node --test --experimental-test-coverage --test-reporter=lcov --test-reporter-destination=lcov.info` |
| Go | `go test -coverpkg=./... -coverprofile=cover.out ./...` |
| JVM, .NET, Rust, C++ | JaCoCo XML, Cobertura XML, or lcov |

Several reports can be passed at once; a line counts as run if one of them ran it. Exit code 0 = checked, 1 = below `--min` (or a MEDIUM finding with `--strict`), 2 = something could not be checked. With `--base`, a change without code is 0 and needs no report.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `below-minimum` | HIGH | Tests run less of the change than `--min` asks for |
| `untested-error-path` | MEDIUM | A line that raises, rejects, or returns an error, or that stands in a `catch`, never ran |
| `untested-block` | MEDIUM | Five or more changed lines in a row never ran |
| `untested-line`, `untested-branch` | LOW | A smaller gap, or an `if` that only ever went one way |

"Not checked" matters as much as the findings. A changed file that is missing from the report was never loaded by a test, or your settings leave it out. A **stale** report was made before the last edit, so its line numbers are wrong. Run the tests again; do not work around it.

## Act on the findings

1. Take the error paths first. Make the failure happen: a dependency that throws, a full disk, a refused request. Check what the caller gets, not only that something was raised.
2. For a block, ask which user action reaches it. If none does, delete the code.
3. Leave trivial lines. Mark a lasting exception with `apei-allow: reason`, not with the coverage tool's own ignore comment, which hides the line from everyone.

Do not add a test that only calls the code to turn the line green. When the line is covered, `mutation-check` shows whether the test would notice a bug in it.

## Traps

- **coverage.py leaves out files that no test imports**, unless you give `--source` ([docs](https://github.com/coveragepy/coveragepy/blob/main/doc/source.rst)). Without it, a new file with no test does not lower the percentage.
- **Go counts only the package under test by default.** Code that is tested from another package shows as not covered until you add `-coverpkg=./...` ([docs](https://pkg.go.dev/cmd/go)).
- **JaCoCo does not mark a line that ends in an exception** as run ([FAQ](https://github.com/jacoco/jacoco/blob/master/org.jacoco.doc/docroot/doc/faq.html)). For Java and Kotlin, check whether a test exists before you write one.
- V8-based reports (Node, c8, Vitest's default) list blank lines and comments as run. The script leaves them out, so its percentage can be lower than the tool's.

## When a dedicated tool is better

If the project already uses Codecov, Coveralls, SonarQube, or `diff-cover`, use its result in CI. This script needs no account and no installation, and it reads error paths first.

## When not to use it

Not without a coverage report: it never runs your tests. Not as a target for people, because covered is not the same as checked.

## Measured

On 23 December 2026 we compared it with coverage.py's own count for a new file in this library: both say that 542 of 600 statements ran. The readers parsed all 30 lcov, Cobertura, and JaCoCo files in the test data of ReportGenerator and diff-cover, and refused the 15 in other formats.

## Limits

- Error paths are recognized from the line and its indentation, so one that is written in an unusual way is reported as an ordinary line.
- Clover, SonarQube, and binary formats such as `.coverage` and `jacoco.exec` are not read.
- If two files could match a path in the report, the script asks for `--map OLD=NEW` instead of guessing.
- Statements that span lines are judged where they start, as the tools do.

## Remember

> Covered means that the line ran once. Start with the error paths that never ran, and check what the caller gets.
