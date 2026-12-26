---
name: flaky-check
description: Runs a test command many times, optionally in random order, and reports how often it fails with a confidence interval and how many runs would be enough. Use when a test "sometimes fails", passes on retry, or fails only in CI, and before anyone says a flaky test is fixed.
argument-hint: "--cmd \"pytest -q tests/test_pay.py\" [--rate 0.05]"
---

# Flaky check

One green rerun says almost nothing. A test that fails once in twenty runs passes ten runs in a row 60% of the time. This script repeats the command, counts, and says what the count allows you to claim. "Not enough runs" is one of its answers.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/repeat_tests.py" --plan --rate 0.02                          # how many runs are needed; runs nothing
python3 "${CLAUDE_SKILL_DIR}/scripts/repeat_tests.py" --cmd "pytest -q tests/test_pay.py"         # enough runs to see a 5% failure rate
python3 "${CLAUDE_SKILL_DIR}/scripts/repeat_tests.py" --cmd "npx jest pay --randomize --seed={seed}" --runs 100
python3 "${CLAUDE_SKILL_DIR}/scripts/repeat_tests.py" --cmd "pytest -q --junit-xml=out.xml" --junit out.xml     # names the tests
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

`--rate` is the smallest failure rate that matters to you. `{seed}` becomes a new number for each run. `--time` (900 seconds) and `--timeout` (300 seconds for each run) set the limits. The command runs in your folder many times, so check that it touches no real service and no shared database.

| Exit | Meaning |
|---|---|
| 0 | It never failed, in enough runs for the rate you asked about |
| 1 | It failed at least once |
| 2 | Could not tell. This includes "never failed, but too few runs", and a command that hides a failure, such as `pytest \| tail -1` |

## What the results mean

| Result | What to do |
|---|---|
| `always-fails` | Not flaky. Debug it like any other failure |
| `flaky-test`, `flaky-command` | Keep the rate and the interval. You need them to show that a fix worked |
| "failed in 2 different ways" | Expect two causes. Fix and measure them one at a time |
| "seed 7 failed again in 3 of 3 extra runs" | The order of the tests, or data made from the seed. The script prints the command to debug with |
| "failed again in only 1 of 3" | The seed does not explain it. Look at time, threads, the network, and shared files |
| "not enough runs" | Say so. Do not write "fixed" or "could not reproduce" |

## Act on it

1. Measure before you change anything. Without a rate from before, no number afterwards proves a fix.
2. Find the cause: shared state, order, a fixed wait, the clock or time zone, a random port, or a missing `await`.
3. Fix it, then repeat the number of runs that the script names under "To check a fix".

Do not fix a flaky test with a retry, a longer sleep, or a skip. If it has to leave CI today, say that it protects nothing until it returns, and open an issue with the measured rate. The defect may be in the product: a race that breaks one test in fifty also breaks one user in fifty.

## Traps

- **Stored results.** `go test` replays a passing result instead of running it, unless you add `-count=1` ([docs](https://pkg.go.dev/cmd/go)). Gradle, Bazel, Turborepo, and Nx do the same in their own ways. The script stops when it sees one of these messages.
- **Retries hide the failure.** With `--reruns`, `--retries`, or Surefire's rerun setting, the run is green although the test failed. The script warns, and it counts Surefire's `flakyFailure` entries.
- **A typo in a filter passes every time.** `cargo test`, `go test`, and others exit with 0 when no test matches. The script stops when the output says that no test ran, or that every test was skipped. `go test` tells only with `-v`.
- **Random order needs a plugin or a flag.** pytest has no random order of its own; [pytest-randomly](https://github.com/pytest-dev/pytest-randomly) adds `--randomly-seed`. Jest's `--randomize` shuffles only within a file ([docs](https://github.com/jestjs/jest/blob/main/docs/CLI.md)). Go has `-shuffle={seed}`. In current Vitest use `--sequence.shuffle --seed={seed}`; `--sequence.seed` is deprecated ([docs](https://github.com/vitest-dev/vitest/blob/main/docs/config/sequence.md)).
- **An idle laptop is not a busy CI runner.** If the test fails only in CI, no failure here proves little. Limit the CPU, or repeat the job in CI.
- Do not stop at the first failure and divide by the runs so far. That makes the rate look higher than it is.

## When not to use it

Not for a failure that you can already reproduce every time. For one test in a Go or Bazel project, `go test -count=100 -run TestPay` and `--runs_per_test` are faster; `--plan` tells you which number to use. If your CI keeps test history, look there first: it has hundreds of runs already.

## Measured

On 23 December 2026 we calculated the interval for true rates of 5%, 10%, and 30% with 20, 59, and 100 runs. It contains the true rate in 92% to 98% of cases. The formula is the Wilson score interval, and the tests compare it with published values.

## Limits

- The runs count as independent. A failure that comes in bursts, such as a slow network at noon, makes the interval too narrow.
- Without a JUnit report the script knows only that the command failed, not which test.
- It runs one copy at a time. Tests that fail only when others run beside them need the runner's parallel mode in `--cmd`.

## Remember

> "It passed when I ran it again" is a measurement with one run. Give the rate, the interval, and the number of runs.
