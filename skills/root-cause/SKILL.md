---
name: root-cause
description: Use for a bug, failing or flaky test, crash, regression, or "it worked yesterday" — especially when one fix has already failed — before changing code, so that the fix targets a demonstrated cause instead of a plausible one.
argument-hint: "[symptom, error, or failing command]"
---

# Root Cause

A fix that makes the symptom disappear without explaining it has usually moved the bug. Find the cause first, prove it, then change as little as possible.

## 1. Make it fail on demand

Write down one command that shows the failure, and run it. Read the whole error, starting from the first one; later errors are often consequences.

If it fails only sometimes, measure how often: run it 20 times and record the count. You need that number to know later whether you fixed it. If it does not fail at all here, compare versions, environment variables, data, time zone, and concurrency with the place where it does.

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

Test the prediction, not the fix. If the prediction fails, drop the hypothesis and say so. Keep a short list of what you ruled out and how, so that nobody repeats it.

## 4. Fix it, with a test that knew

1. Write a test that reproduces the bug. Run it and see it fail **for the reason you stated**.
2. Make the smallest change that removes the cause.
3. See the test pass. Run the command from step 1, 20 times if it was flaky.
4. Undo the fix for a moment and see the test fail again. A test that passes either way proves nothing. The `test-first` skill has a script that does this in a separate copy.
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

## Remember

> If you cannot say why the bug happened, you cannot say that it is fixed.
