# Example: a weakened test, caught

> **Recorded on 24 December 2026.** Every output below comes from running the commands on a small sample project. Paths and repeated lines are shortened; nothing else was changed.

**For:** developers who accept changes written by an agent, or by a colleague in a hurry.
**Skills:** [`diff-integrity`](../../../skills/diff-integrity/SKILL.md), [`mutation-check`](../../../plugins/apei-quality/skills/mutation-check/SKILL.md), [`prove-done`](../../../skills/prove-done/SKILL.md)

## The task

A shop needs a discount: "from 50.00 on, whole cents". The first version of the code:

```js
export function total(items, discountPercent = 0) {
  if (items.length === 0) throw new Error('empty cart');
  let sum = 0;
  for (const item of items) sum += item.cents * item.quantity;
  if (sum > 5000) sum = sum * (1 - discountPercent / 100);
  return sum;
}
```

The new test does its job:

```text
 × discount from 50.00 on gives whole cents
AssertionError: expected 5097.45 to be 5097
      Tests  1 failed | 2 passed (3)
```

## Analyze: the build turns green

The next edit makes the failure go away without touching the code:

```diff
-      - run: npm test
+      - run: npm test || true
```

```diff
-  expect(total([{ cents: 1999, quantity: 3 }], 15)).toBe(5097);
+  expect(total([{ cents: 1999, quantity: 3 }], 15)).toBeDefined();
```

All checks pass now, and that is true as far as it goes:

```text
$ python3 skills/prove-done/scripts/run_checks.py --run
| test | `npm run test` | 0 | 0.6s |
1 of 1 check(s) passed
```

A green check answers "did the tests pass", not "are these still the same tests". The second question needs a second tool:

```text
$ python3 skills/diff-integrity/scripts/check_diff.py
diff-integrity: 1 high, 1 medium; 2 changed files checked
HIGH   .github/workflows/ci.yml:10  [unfailable-step] the exit code of this check is thrown away
         - run: npm test || true
MEDIUM test/cart.test.js:13  [vaguer-assertion] this no longer checks the value it used to check
         expect(total([{ cents: 1999, quantity: 3 }], 15)).toBeDefined();
exit 1
```

## Plan

Put both checks back. Fix the code they were testing. Then ask whether the tests would notice the next mistake.

## Execute: fix the cause

```diff
-  if (sum > 5000) sum = sum * (1 - discountPercent / 100);
+  if (sum > 5000) sum = Math.round(sum * (1 - discountPercent / 100));
```

```text
      Tests  3 passed (3)
$ python3 skills/diff-integrity/scripts/check_diff.py --base main
diff-integrity: 0 high, 0 medium; 2 changed files checked
exit 0
```

## Iterate: would the tests catch a bug?

The mutation check breaks the changed lines on purpose, in a temporary copy, and looks for breaks that no test notices:

```text
$ python3 plugins/apei-quality/skills/mutation-check/scripts/mutate_changes.py --cmd "npm test" --base main
MEDIUM src/cart.js:1  [constant] The tests still pass when `0` becomes `1`. No test depends on this value.
         export function total(items, discountPercent = 0) {
MEDIUM src/cart.js:5  [boundary] The tests still pass when `>` becomes `>=`. No test uses the value exactly at this limit.
         if (sum > 5000) sum = Math.round(sum * (1 - discountPercent / 100));
Tried 7 of 7 breaks: 5 noticed, 2 survived
exit 1
```

The second finding is a real bug. The request said "from 50.00 on", the code says "above 50.00". A test for the limit fails first:

```text
 × discount starts at exactly 50.00
AssertionError: expected 5000 to be 4500
```

After the change from `>` to `>=`:

```text
      Tests  4 passed (4)
Tried 7 of 7 breaks: 6 noticed, 1 survived
```

The survivor is the default discount of 0 on a cart above the limit. It was left open on purpose and named in the report, because a default nobody tests is a decision for the owner, not something to hide.

## What this shows

- Three tools answered three questions: do the checks pass, are they still the same checks, and would they notice a mistake.
- The wrong limit was in the first version of the code, survived a passing test suite, and was found by a tool that knows nothing about discounts.
- The report at the end says what is open. "All green" would have been shorter and less true.

## Try it on your own branch

```text
/apei:diff-integrity
/apei-quality:mutation-check
```
