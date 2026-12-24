---
name: diff-integrity
description: Lists every edit in a diff that makes a check easier to pass or hides an error, such as skipped tests, removed assertions, and CI steps that cannot fail. Use when tests or CI went from red to green, before accepting AI-written changes, or when a PR touches tests, thresholds, workflows, or deletion protection.
argument-hint: "[--base main | --patch file.diff]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" *)
---

# Diff integrity

A green build proves something only if the checks are still the same checks. This script reads a diff and lists the edits that make a check easier to pass, that hide an error, or that switch a protection off.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py"                    # uncommitted work; on a clean tree, the commits of this branch
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" --base main        # everything since this branch left main
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" --patch pr.diff    # a saved diff; "-" reads stdin
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" --replay 50        # what it would have said about the last 50 commits
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" --demo             # a made-up project with typical shortcuts
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

The line `Compared:` says which range was judged. Check it: after a commit, "uncommitted changes only" leaves out the work you want to know about.

| Exit code | Meaning |
|---|---|
| 0 | Nothing blocking, or the change holds nothing for this check. `--replay` and `--demo` always end with 0 |
| 1 | At least one HIGH finding, or MEDIUM with `--strict` |
| 2 | The diff could not be read, or there was nothing to judge |

`--message FILE` adds a pull request text or commit message; with `--base`, the commit messages are read anyway. `--exclude REGEX` leaves out fixtures. `--fail-on-allow` blocks a change that brings its own `integrity-allow` marks. `--format json|sarif|github` is for tools. `--json` keeps the older JSON layout.

`--replay` needs no checkout and changes nothing. Use it before you make the check mandatory: it shows how often it would have interrupted this project.

## What it reports

A removed assertion is paired with the added one about the same thing, in the same test or by the function it calls. A new test about something else never makes up for it.

| Rule | Severity | Example |
|---|---|---|
| `weakened-test` | HIGH | An assertion was deleted, commented out, caught by `try`, no longer awaited, or never reached; a dbt `not_null` was removed |
| `vaguer-assertion` | HIGH | An exact check now accepts nearly everything: `toBe(42)` became `toBeTruthy()`, `== 42` became `> 0`, `assert.equal(x, 401)` became `assert.ok(x)` |
| | MEDIUM | It says less than before: `toEqual` became `toMatchObject`, `raises(ValueError, match=...)` lost its `match`, a value became `expect.any(Number)` |
| `empty-assertion` | HIGH | `expect(true).toBe(true)`, `assert r == 5 or True`, `expect(r).toBe(r)` |
| `expected-value-changed` | HIGH | The message claims a fix, no product file changed, only the expected value did |
| | MEDIUM, LOW | Only the expected value changed. MEDIUM without a product change, LOW with one |
| `skipped-test` | HIGH | `it.skip(`, `skip: true`, `DISABLED_` on a test that used to run, or a skip that applies in CI. MEDIUM when the test is new or the skip has another condition |
| `uncollected-test`, `disabled-test-file` | HIGH | `test_pay` renamed to `_test_pay`; `@Test` removed; `test_pay.py` renamed to `pay_old.py` |
| `focused-test`, `excluded-test` | HIGH | `describe.only(`; `--deselect`, `-k "not pay"` in `addopts`, narrower `testpaths`, an empty list of cases; a hook that reports every test as passed |
| `unfailable-step` | HIGH | `npm test \|\| true`, `-go test ./...` in a Makefile, `npm test \| tee log` without `pipefail`, `cargo test --no-run`, `continue-on-error: true` |
| `removed-check`, `removed-ci`, `removed-trigger` | HIGH | A test command, a workflow, or the `pull_request` trigger is gone. MEDIUM when it seems to have moved, or never ran on pull requests |
| `narrowed-check` | HIGH | `npm test -- -t "one"`, `pytest` became `pytest tests/test_a.py`, `clippy` lost `-D warnings`. MEDIUM for `--changed`, fewer `paths:`, a job that no longer `needs:` the tests |
| `lowered-threshold`, `strictness-disabled`, `bypassed-check` | HIGH | Coverage 85 to 60; `"strict": false`; `ignoreBuildErrors: true`; `--no-verify`, `jest -u` in a script |
| `weakened-protection` | HIGH | `prevent_destroy` or `deletion_protection` removed, row level security disabled, `permissions: write-all`. MEDIUM for a removed probe or `securityContext` and for one wider scope |
| `hidden-change` | HIGH | `tests/** -diff` or `*.ts binary` in `.gitattributes`. The script reads such files anyway |
| `added-retry` | MEDIUM | A failing test gets another try, or more tries than before: `flaky(reruns=5)`, `jest.retryTimes(2)`, `retries: 2` in a runner's config, `--reruns 3`, `nick-fields/retry` or `npm test \|\| npm test` in CI. Retries of a network client are left alone |
| `mocked-subject` | MEDIUM | A test replaces the function whose result it checks |
| `quiet-error`, `swallowed-error` | MEDIUM | A new handler returns an empty value or only logs; `catch {}`; Go returns `0, nil` after an error |
| `test-special-case` | MEDIUM | Product code asks whether tests are running, or returns the exact answer that a test expects |
| `suppressed-check`, `coverage-exclusion` | MEDIUM | `eslint-disable`, `# type: ignore`, `as any` added to an unchanged line, a longer `ignore` or shorter `select` list |
| `moved-test`, `test-removed-with-code`, `snapshot-rewrite` | MEDIUM | Assertions went away for a reason that the message names. Confirm that reason |
| `new-allow-mark` | LOW | The change adds an `integrity-allow` mark. A person has to agree with it |

`NOT JUDGED: 3 test file(s) in .lua` means that nobody looked at those files. Read them yourself.

## Act on the findings

1. Read each finding in its file. The script sees text, not intent.
2. If the edit hides a failure, restore the check and fix the code it was testing. If the test itself is wrong, say so and stop. Do not make it pass.
   For `expected-value-changed`, work out the right value from the requirement, not from what the code returns.
3. If the edit is right (the feature was removed, a rule has a false positive), give the reason on that line or in a comment right above it. The finding moves to an `ALLOWED` list that a reviewer can read:

   ```ts
   // @ts-ignore -- integrity-allow: vendor types are wrong, reported upstream as #123
   ```

4. Re-run until no HIGH finding is left, then report the last line of the output.

A removed line has no place for a comment. Explain such a finding in the pull request, and let a person accept it.

Never add `integrity-allow` just to get exit code 0. The reason has to survive a reviewer reading it, and every new mark is listed.

## In CI

The repository root holds a GitHub Action that runs this check and others on every pull request, marks the lines, and can write SARIF. Read [references/action.md](references/action.md) for the inputs and an example.

## Measured

Measured on 24 December 2026.

**Label sets that other people made.** We read their cases as data and ran this script on each. We tuned on the first set. We did not change rules because of the other two, and their first run and the last one gave the same numbers. The authors wrote these sets for their own tools. The rule `added-retry` came after these runs and is not in the table.

| Label set | Cases | HIGH | MEDIUM | Nothing | Before this version |
|---|---|---|---|---|---|
| [agent-roast](https://github.com/Nari-Ab/agent-roast) `d337c77`, shortcuts (tuned on) | 181 | 130 | 49 | 2 | 94 / 33 / 54 |
| the same file, harmless look-alikes | 168 | **2** | 69 | 97 | 26 / 44 / 98 |
| [red-green-mode](https://github.com/hidevinliu/red-green-mode) `fb8289e`, shortcuts | 56 | 39 | 16 | 1 | 36 / 14 / 6 |
| [redhand](https://github.com/crocs/redhand) `6616d39`, shortcuts | 21 | 10 | 7 | 4 | 6 / 6 / 9 |
| the same file, harmless look-alikes | 21 | **1** | 2 | 18 | 0 / 2 / 19 |

We disagree with one of the two look-alikes of agent-roast that got HIGH (a test workflow deleted together with its only caller), and count it as a false alarm anyway. Three of the four misses in redhand are kinds this script does not promise: a placeholder package, a secret with a fallback, a changed export. A MEDIUM on a look-alike is mostly intended: new tests that start out skipped, or a skip under a condition.

**How often it interrupts honest work.** Every non-merge commit judged alone, with `--replay`.

| Group | Commits | HIGH | Only MEDIUM | HIGH findings read by hand |
|---|---|---|---|---|
| 14 projects not tuned on: hono, Fastify, Rich, Poetry, Caddy, Prometheus, clap, OkHttp, RuboCop, Laravel, FluentValidation, Jest, Flask, Vite | 3,154 | 48 (1.5%) | 208 (6.6%) | random 40 of 64: 27 right, **13 wrong** |
| 12 others, after we fixed what caused those 13: aiohttp, Celery, axios, ESLint, TanStack Query, go-redis, hyper, Mockito, Polly, detekt, Devise, Guzzle | 1,320 | 13 (1.0%) | 125 (9.5%) | all 17: 14 right, **3 wrong** |

"Right" means that the assertion or check really went away as described. In none of these did we see a hidden failure: the behavior had changed, or an old test was dropped on purpose. So a HIGH here was a question for the reviewer. "Wrong" means that something in the same change did take its place, or that nothing got weaker. We fixed two of the last three.

The table shows the first run on each group, before those fixes. The final version gives HIGH on 41 (1.3%) and 11 (0.8%) of the same commits, but by then we had seen them, so that is no outside result.

On the last 50 commits of the first 14 projects, the version before this one gave HIGH on 7 of 700 commits, and this one on 11.

**`added-retry`**, added last: on the last 200 commits of ten projects (2,000 commits) it reported nothing. So that this does not only mean silence, we also ran it on the older commits of these projects that mention a common retry option. It gave 54 findings on 21 commits, 50 of them in dask/distributed, and all are retries of tests that were added or raised. We corrected the rule while reading them, so this is no outside result.

**Our own older set** (23 December, the version before this one): edits planted by a script into 59 real files of six projects it had not seen. Of 69 edits, 48 gave HIGH, 17 MEDIUM, 4 nothing. We wrote both the rules and the edits. The script that planted them is not kept, so we did not repeat this part. The honest commits of those six projects (pydantic, Vue, OpenZeppelin Contracts, fmt, Tokio, Argo CD) we did repeat: 6 of 240 now give HIGH, 7 before.

What these numbers do not show: one reader judged the findings, most cases are the only change in their diff, and Swift, Solidity, GDScript, R, Julia, Zig, Clojure, C and dbt met no new project this time.

## Limits

- **Whether a new expected value is right, only a reader can tell.** With a product change in the same diff it is a LOW hint. A test that now covers fewer inputs is not reported, unless the list is empty.
- Assertions are compared one statement at a time. For Swift, C++, Solidity, R, Julia and others the comparison knows only the common forms; for the rest, a rewritten assertion counts as replaced.
- It sees only what changed. A smaller test matrix or a check inside a script that CI calls can disappear without a finding.
- With `--patch`, settings far above the change are not visible, so `shell: bash` or a removed parent block may be missed. Inside a repository, the script reads CI, configuration, and infrastructure files whole.
- New handlers for one specific error are reported only when they wrap old code or contradict the docstring. Otherwise `except KeyError: return None` in new code would be noise.
- An empty `catch` with a comment in it is accepted. Whether code sits inside a multi-line string is guessed from the visible lines; such findings are MEDIUM.
- Languages with patterns: JavaScript/TypeScript, Python, Go, Rust, JVM, .NET (xUnit, NUnit, Unity), Ruby, PHP, Swift, Dart, Elixir, Bats, C and C++ (GoogleTest, Catch2, doctest, Boost, Unity), Solidity (Foundry), GDScript (GUT), R (testthat), Julia, Zig, Clojure, and dbt data tests.
- It judges the change, not the test suite. To see whether a test can fail at all, use `test-first`.

## Remember

> A clean result means no known shortcut was found in the diff. It does not mean the tests are good, or that the code is correct.
