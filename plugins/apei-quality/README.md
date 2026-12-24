# APEI quality

Checks for the moment between "the code is written" and "it is shipped". Each skill answers one question that people usually answer by feeling, and backs the answer with a script.

```text
/plugin install apei-quality --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | Question | Runs your code |
|---|---|---|
| [mutation-check](skills/mutation-check/SKILL.md) | Would these tests notice a bug in the lines I changed? | Yes, in a temporary copy |
| [change-coverage](skills/change-coverage/SKILL.md) | Which changed lines does no test run, above all error handling? | No, reads a coverage report |
| [flaky-check](skills/flaky-check/SKILL.md) | How often does this test fail, and is the fix proven? | Yes, many times |
| [reuse-check](skills/reuse-check/SKILL.md) | Does this helper exist already, what did the change copy, and (`--compare`) what do two services have in common? | No |
| [pr-check](skills/pr-check/SKILL.md) | Does the diff contain what the description says? | No |
| [release-check](skills/release-check/SKILL.md) | What would the package really publish? | No |

The scripts need Python 3.10 or newer, and git for the ones that read a diff. They install nothing and send nothing. The two that run your test command ask for permission each time, because only you know what that command touches.

## Example

A function with a limit and an error, and two tests that both pass. `mutation-check` on the change, shortened:

```text
$ mutate_changes.py --cmd "python3 -m unittest -q"
mutation-check: 0 high, 8 medium; 14 mutations checked
MEDIUM pay.py:7  [boundary] The tests still pass when `<` becomes `<=`. No test uses the value exactly at this limit. ...
         if amount < 0:
MEDIUM pay.py:8  [removed-error] The tests still pass when `raise ValueError("negative")` is removed. No test expects this error. ...
         raise ValueError("negative")
MEDIUM pay.py:9  [condition] The tests still pass when `and` becomes `or`. No test tells the two outcomes of this condition apart. ...
         if member and amount >= LIMIT:
Tried 14 of 14 breaks: 6 noticed, 8 survived, 0 timed out, 0 did not compile. One test run takes 0.1s.
```

## How they fit together

1. `reuse-check --index` before you write a helper.
2. `change-coverage` after the tests ran, then `mutation-check` on the lines that are covered.
3. `flaky-check` when a test fails without a reason, and again after the fix.
4. `pr-check` on the description before you open the pull request.
5. `release-check` before you publish.

The core plugin `apei` has the neighbors of these skills: `test-first` shows that a new test fails without the change, `diff-integrity` finds weakened tests, and `prove-done` runs the project's own checks.

Each `SKILL.md` says what was measured, on which projects, and what the script cannot see. MIT licensed.
