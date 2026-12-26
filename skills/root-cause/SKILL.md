---
name: root-cause
description: Finds and proves the cause of a bug before any code is changed, so that the fix targets a demonstrated cause. Use for a failing or flaky test, crash, regression, wrong result, or "it worked yesterday", above all when one fix has already failed.
argument-hint: "[symptom, error, or failing command]"
---

# Root Cause

A fix that makes the symptom disappear without explaining it has usually moved the bug. Find the cause, prove it, then change as little as possible.

**Skip this skill** when the error message names the line and the reason, and one test shows that the fix works. It is for bugs that resisted the first fix, come and go, or show up far from where they start.

## 1. Make it fail on demand

Write down one command that shows the failure, and run it. Read from the first error; later ones are often consequences.

If it fails only sometimes, run it 20 times and record the count. You need that rate to know later whether you fixed it. If it does not fail here at all, compare versions, environment variables, data, time zone, and concurrency with the place where it does.

## 2. Narrow it down

Pick the cheapest cut that halves the search:

| Situation | Cut |
|---|---|
| It used to work | `git log` on the files involved, or `git bisect run <command>` |
| Fails with some inputs | Shrink the input until removing anything makes it pass |
| Fails in one environment | Change one difference at a time |
| Wrong value at the end | Print the value at each boundary; find the first place it is wrong |
| Fails only with other tests | Run it alone, then with half of the suite |

## 3. State the cause so that it can be wrong

> `<X>` at `file:line` causes this because `<mechanism>`. If that is true, then `<something not yet observed>`.

Test the prediction, not the fix. If it fails, drop the hypothesis and say so. Keep a short list of what you ruled out and how.

## 4. Fix it, with a test that knew

1. Write a test that reproduces the bug and see it fail **for the reason you stated**.
2. Make the smallest change that removes the cause, and see the test pass.
3. Undo the fix for a moment and see the test fail again. The `test-first` skill has a script that does this in a separate copy.
4. **For a flaky failure, 20 clean runs prove little.** They fit any failure rate up to about 14%. As a rule of thumb, divide 3 by the old rate: a test that failed 2 times in 20 needs about 30 clean runs, one that failed 1 time in 100 about 300. `flaky-check --plan` in `apei-quality` calculates it.
5. Search for the same mistake elsewhere. Fix it if it is in scope, report it if not.

## When it does not work

After two failed fixes, stop editing. Revert both and go back to step 2: something you believe about the system is false. List your assumptions and check the one you were surest of.

If you cannot find the cause, report what is known, what is ruled out, and the next measurement you would take. A retry, a longer timeout, or a null check may still be worth shipping as mitigation, but call it that.

## Report

```markdown
**Cause:** <mechanism, file:line>
**Evidence:** <the prediction that held; the test that fails without the fix>
**Fix:** <what changed>
**Also affected:** <other places, or "searched for <pattern>, none found">
**Not verified:** <for example, production load>
```

## Limits

- **Effect not measured.** We have not compared bug fixes with and without this skill, and there is reason for doubt: in a [test by an evaluation vendor](https://relai.ai/blog/1-2m-github-stars-6-skills-most-made-claude-code-codex-and-antigravity-worse) of December 2026 (15 bug fixes, six popular skill packs, four agents), 18 of 24 pairs did worse than no skill. Ours was not in it, and the sample is small. The authors' reading is that current models already know the general steps.
- So use it for the hard cases above, not for every bug.

## Remember

> If you cannot say why the bug happened, you cannot say that it is fixed.
