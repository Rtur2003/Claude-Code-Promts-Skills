# Example: an API that dies after ten bad requests

> **Recorded on 24 December 2026** with Express 5.3.0, pg 8.23.1, and PostgreSQL 16.16 on one machine. The shop is invented; the outputs are real and shortened.

**For:** developers with an error whose message points at the wrong place.
**Prompt:** [Debugging & Troubleshooting](../agents/debugging-troubleshooting-prompt.md) · **Skills:** [`root-cause`](../../../skills/root-cause/SKILL.md), [`test-first`](../../../skills/test-first/SKILL.md)

## The report

"Orders stopped loading. The database is up. A restart fixes it for a while."

```json
{"error":"timeout exceeded when trying to connect"}
```

## Analyze: reproduce, then predict

The message names the connection, so the first ideas are the network, the database, and the pool size. The database is awake and nearly idle:

```text
 state | count
 idle  |    10
```

Ten connections, all idle, and the pool has `max: 10`. Idle for the database means "no query running". It does not say whether the application still holds them. That gives a prediction that can fail: *if the application never returns connections, the pool will show 10 total, 0 idle, although no request is running.*

```text
pool total/idle/waiting  10 0 0
```

It holds them. Which code takes a connection and does not give it back? One function uses `connect()`:

```js
export async function getOrders(pool, userId) {
  const client = await pool.connect();
  const { rows } = await client.query('SELECT * FROM orders WHERE user_id = $1', [userId]);
  client.release();
  return rows;
}
```

`release()` runs only when the query succeeds. Second prediction: *ten failing queries are enough to break it, and the eleventh request fails even when it is valid.* An id that is not a number makes the query fail:

```text
200 user=7
500 user=abc      (ten times)
500 user=7   {"error":"timeout exceeded when trying to connect"}
```

Cause proven: the request that shows the error is healthy. The ten before it did the damage.

## Plan

| Option | Verdict |
|---|---|
| Raise `max` to 50 | Moves the failure to the fiftieth bad request |
| Restart when the pool is empty | Hides it |
| `try { … } finally { client.release() }` | Correct. Needed when several queries share a transaction |
| `pool.query(…)` | Correct, and nothing can be forgotten. Right for a single query |

## Execute: the test first

```js
test('a failed query gives its connection back', async () => {
  for (let i = 0; i < 10; i++) await assert.rejects(getOrders(pool, 'abc'));
  assert.equal((await getOrders(pool, 7)).length, 10);
});
```

It fails with the same message as production. Then the fix:

```js
export async function getOrders(pool, userId) {
  const { rows } = await pool.query('SELECT * FROM orders WHERE user_id = $1', [userId]);
  return rows;
}
```

```text
$ python3 skills/test-first/scripts/prove_test.py --cmd "npm test"
with the change      exit 0  1.0s
without the change   exit 1  2.8s
PROVEN: the tests fail without the change.
```

The replay of the report, after the fix: the last request answers 200, and the pool shows `1 1 0`.

## Iterate: what else has this shape?

- Search for every `pool.connect()` and look for a `finally`. Here there was one place; in a larger service this search is the most valuable step.
- `user=abc` should be a 400, not a 500. That is a separate change. It would have hidden this bug, not fixed it.
- The test runner needed `node --test --test-force-exit`: `pool.end()` waits for leaked connections forever, so without the flag the failing test hangs instead of failing.

## What this shows

- The error message was true and named the victim, not the cause.
- `idle` in `pg_stat_activity` looked like proof that the pool was fine. Asking the pool itself settled it.
- Each step was a prediction that could have been wrong. A larger pool would have looked like a fix until the next bad link.
