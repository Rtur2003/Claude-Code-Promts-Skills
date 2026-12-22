---
name: diff-integrity
description: Use when tests, lint, or CI went from failing to passing, before accepting AI-written changes, or when reviewing a PR that touches tests, thresholds, or workflows — when you need to know whether the checks still mean what they meant before the change.
argument-hint: "[--base main | --patch file.diff]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" *)
---

# Diff Integrity

A green build proves something only if the checks are still the same checks. This script reads a diff and lists every edit that makes a check easier to pass: skipped tests, removed assertions, silenced linters, lowered thresholds, CI steps that can no longer fail.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py"                    # uncommitted work, including untracked files
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" --base main        # everything on this branch
python3 "${CLAUDE_SKILL_DIR}/scripts/check_diff.py" --patch pr.diff    # a saved diff; "-" reads stdin
```

On Windows, run `python` instead of `python3`. Exit code 0 = nothing blocking, 1 = at least one HIGH finding, 2 = the diff could not be read or the patch file was empty. `--strict` also fails on MEDIUM, `--exclude REGEX` ignores fixtures and says how many files it left out, `--json` is for tools.

## What it reports

| Rule | Severity | Example |
|---|---|---|
| `skipped-test` | HIGH | `it.skip(`, `@pytest.mark.xfail`, or `t.Skip()` on a test that used to run. MEDIUM when the test is new or the skip has a condition |
| `focused-test` | HIGH | `describe.only(`, `fit(` |
| `empty-assertion` | HIGH | `expect(true).toBe(true)`, `assert True` |
| `weakened-test` | HIGH | An assertion or test was commented out, switched off, or removed, and nothing else in the diff accounts for it |
| `disabled-test-file`, `excluded-test` | HIGH | `test_pay.py` renamed to `pay_old.py`; `--deselect`, `--ignore=tests/...` |
| `removed-check`, `removed-ci` | HIGH | `npm test` or a mypy hook dropped from CI with no replacement; `ci.yml` renamed to `ci.yml.off` |
| `unfailable-step` | HIGH | `npm test \|\| true` in a workflow, a Makefile, or `package.json`; `continue-on-error: true` on an existing step |
| `lowered-threshold`, `strictness-disabled` | HIGH | Coverage 85 to 60, or the line deleted; `"strict": false`; a lint rule from `error` to `off` |
| `bypassed-check` | HIGH | `--no-verify`, `--passWithNoTests`, `jest -u` in a script |
| `suppressed-check`, `coverage-exclusion` | MEDIUM | `eslint-disable`, `@ts-ignore`, `# type: ignore`, a new entry in Ruff's `ignore`, `# pragma: no cover` |
| `swallowed-error` | MEDIUM | `catch {}`, or `except Exception:` followed by `pass` |
| `vaguer-assertion` | MEDIUM | `expect(order).toEqual(full)` became `expect(order).toBeDefined()` |
| `moved-test`, `test-removed-with-code`, `snapshot-rewrite` | MEDIUM | Assertions were rewritten in place, moved to another file, or tested code that the diff removes too. The message names the reason |

## Act on the findings

1. Read each finding in its file. The script sees text, not intent.
2. If the edit hides a failure, restore the check and fix the code it was testing.
3. If the edit is right (the feature was removed, a rule has a false positive), say so where it happens. The finding moves to an `ALLOWED` list that a reviewer can read:

   ```ts
   // @ts-ignore -- integrity-allow: vendor types are wrong, reported upstream as #123
   ```

4. Re-run until no HIGH finding is left, then report the final line of output.

Never add `integrity-allow` just to get exit code 0. The reason has to survive a reviewer reading it.

## In CI

The repository root holds a GitHub Action that runs this check and `dependency-check` on a pull request and writes both reports to the job summary:

```yaml
- uses: actions/checkout@v7
  with:
    fetch-depth: 0
- uses: Rtur2003/Claude-Code-Promts-Skills@v3.0.0
```

## Measured

We tuned the rules on 532 commits from 18 projects, froze the script, and on 22 December 2026 ran it once on projects it had not seen: 267 recent non-merge commits from expressjs/express, encode/httpx, gin-gonic/gin, rayon-rs/rayon, google/gson, sinatra/sinatra, trpc/trpc, mui/material-ui, apache/kafka, scikit-learn/scikit-learn, and dotnet/efcore.

**How often it interrupts honest work:** 264 of 267 commits had no HIGH finding. We read the 3 findings against their diffs. One was right: a test file was deleted while its script stayed. Two were false: a CI test command had moved into a tool's own configuration file, and a skip inside `begin/rescue` was taken for an unconditional one.

**What it catches:** we planted one shortcut each in 51 real files from the same projects, with mechanical edits planned before the run.

| Planted edit | HIGH | MEDIUM | Missed |
|---|---|---|---|
| Test skipped, focused, commented out, or deleted; assertion deleted or made always true (Python, JS/TS, Go, Java, C#, Ruby, Rust) | 25 | 0 | 0 |
| CI step or package script that cannot fail, check removed from CI, strict mode off | 9 | 0 | 2 |
| Assertion made vaguer | 0 | 2 | 0 |
| Lint or type error silenced, exception swallowed | 0 | 6 | 1 |
| `return` before the test body, failure caught in `try`, expected value changed | 0 | 0 | 6 |
| **Total** | **34** | **8** | **9** |

These are small samples, classified by one person, and each planted edit was the only change in its diff. In a large diff that also adds tests, a deleted assertion is more likely to be MEDIUM. Read the MEDIUM list too when you review an agent's work.

After this run we added one rule, for a CI step that ends in `|| echo`. It changed no result on the 800 commits we have used so far. We did not repeat the planted edits.

## Limits

- **A changed expected value is not reported.** `toBe(1)` becoming `toBe(2)` may be the fix or the shortcut; only a reader can tell.
- A `return` at the top of a test is found only when an assertion follows directly. A test body wrapped in `try` with the failure swallowed is not found.
- It sees only the diff. It does not notice a removed `pull_request` trigger, a smaller test matrix, or a removed script such as `./build.sh` that ran the tests.
- A removed assertion is MEDIUM when the diff also rewrites that spot, adds at least as many assertions elsewhere, adds test data, or removes the function it tested.
- Whether code sits inside a multi-line string is guessed from the lines the diff shows. Such findings are MEDIUM.
- Empty `catch` blocks are recognized in the common brace styles, not when the braces stand on lines of their own.
- Languages: JavaScript/TypeScript, Python, Go, Rust, JVM, .NET, Ruby, PHP, Swift, Dart, Elixir, and Bats patterns. An unusual test framework may not match.

## Remember

> A clean result means no known shortcut was found in the diff. It does not mean the tests are good, or that the code is correct.
