# Example: a race test that did not catch the race

> **Recorded on 24 December 2026** with Node 22.24, pg 8.23.1, and PostgreSQL 16.16. The outputs are real and shortened.

**For:** developers who test code that several users run at the same time.
**Prompt:** [Testing Strategies](../agents/testing-strategies-prompt.md) · **Skills:** [`test-first`](../../../skills/test-first/SKILL.md), [`flaky-check`](../../../plugins/apei-quality/skills/flaky-check/SKILL.md), [`mutation-check`](../../../plugins/apei-quality/skills/mutation-check/SKILL.md)

## The task

"Two customers bought the last item." The code:

```js
export async function placeOrder(pool, productId, quantity) {
  const { rows } = await pool.query('SELECT stock FROM products WHERE id = $1', [productId]);
  if (rows[0].stock < quantity) return { ok: false, reason: 'out of stock' };
  await pool.query('UPDATE products SET stock = stock - $2 WHERE id = $1', [productId, quantity]);
  return { ok: true };
}
```

## Analyze: which kind of test can see this?

A test with a mocked database cannot: the mock does what the author expects. One buyer at a time cannot either. It takes a real PostgreSQL and at least two buyers between the `SELECT` and the `UPDATE`.

The test refuses to run without its own database, because it empties a table:

```js
const url = process.env.TEST_DATABASE_URL;           // no fallback: the test empties a table
if (!url) throw new Error('TEST_DATABASE_URL is not set');
```

## Plan and execute: the obvious test

```js
test('ten buyers at once, one item: one sale', async () => {
  const results = await Promise.all(Array.from({ length: 10 }, () => placeOrder(pool, 1, 1)));
  assert.equal(results.filter((r) => r.ok).length, 1);
});
```

It passes. The bug is still there:

```text
ok 1 - sells the last one
ok 2 - refuses when there is not enough
ok 3 - ten buyers at once, one item: one sale
```

Twenty runs against the broken code show how little that result was worth:

| Test | Broken code caught |
|---|---|
| Ten buyers, fresh pool | 2 of 20 runs (3 of 20 in an earlier series) |
| Ten buyers, all connections opened first | 20 of 20 (18 of 20 in an earlier series) |
| Two buyers, held at the row by a lock | 20 of 20, and no luck involved |

With a fresh pool the first buyer already has a connection and is done before the others have opened theirs. `Promise.all` starts things together. It does not make them overlap.

## Iterate: force the overlap

Hold the row, wait until both buyers are stuck at it, then let go:

```js
test('two buyers at once, one item: one sale', async () => {
  const holder = await pool.connect();
  await holder.query('BEGIN');
  await holder.query('SELECT 1 FROM products WHERE id = 1 FOR UPDATE');
  const buyers = [placeOrder(pool, 1, 1), placeOrder(pool, 1, 1)];
  await waitUntilBlocked(2);
  await holder.query('COMMIT');
  holder.release();

  const results = await Promise.all(buyers);
  assert.equal(results.filter((r) => r.ok).length, 1);
  assert.equal(await stock(), 0);
});
```

`waitUntilBlocked` asks PostgreSQL instead of sleeping:

```sql
SELECT count(*) FROM pg_stat_activity
WHERE datname = current_database() AND wait_event_type = 'Lock';
```

Now it fails for the right reason, every time: `2 !== 1`.

The fix is one statement that checks and changes together:

```js
export async function placeOrder(pool, productId, quantity) {
  const { rowCount } = await pool.query(
    'UPDATE products SET stock = stock - $2 WHERE id = $1 AND stock >= $2',
    [productId, quantity],
  );
  return rowCount === 1 ? { ok: true } : { ok: false, reason: 'out of stock' };
}
```

## Is the test itself any good?

```text
$ prove_test.py --cmd "npm test"
with the change      exit 0  0.4s
without the change   exit 1  0.4s
PROVEN: the tests fail without the change.

$ repeat_tests.py --cmd "npm test" --runs 60
No failure in 60 runs. That still allows a failure rate of up to 6.0% (95% interval).

$ mutate_changes.py --cmd "npm test" --base main
Tried 5 of 5 breaks: 5 noticed, 0 survived
```

Read the second one closely. Sixty green runs are not "never fails", and the tool says so.

## What this shows

- A green test is evidence only after you have seen it fail. This one was green because a connection was slow to open.
- When a test depends on timing, control the timing. A lock is better than ten buyers, and ten buyers are better than `sleep`.
- One slow and honest test against a real database was worth more here than any number of mocked ones.
