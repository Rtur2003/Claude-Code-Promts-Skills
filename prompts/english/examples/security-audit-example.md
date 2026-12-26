# Example: three clean scans and five open doors

> **Recorded on 24 December 2026** with Express 5.3.0, jsonwebtoken 9.0.3, pg 8.23.1, and PostgreSQL 16.16. The API is written for this example with common mistakes in it. The outputs are real. Attack only systems you own or have written permission to test.

**For:** developers and reviewers of an API that holds user data.
**Prompt:** [Security Audit](../agents/security-audit-prompt.md) · **Skills:** [`deterministic-checks`](../../../skills/deterministic-checks/SKILL.md), [`access-rules-check`](../../../plugins/apei-backend/skills/access-rules-check/SKILL.md), [`mutation-check`](../../../plugins/apei-quality/skills/mutation-check/SKILL.md)

## The code under review

```js
app.use((req, res, next) => {
  try {
    req.user = jwt.verify(req.headers.authorization?.split(' ')[1], process.env.JWT_SECRET);
    next();
  } catch {
    res.status(401).json({ error: 'not signed in' });
  }
});

app.get('/users/:id', async (req, res) => {
  const { rows } = await pool.query('SELECT * FROM users WHERE id = $1', [req.params.id]);
  res.json(rows[0]);
});

app.patch('/users/:id', async (req, res) => {
  const fields = Object.keys(req.body);
  const set = fields.map((field, i) => `${field} = $${i + 2}`).join(', ');
  const { rows } = await pool.query(
    `UPDATE users SET ${set} WHERE id = $1 RETURNING *`,
    [req.params.id, ...Object.values(req.body)],
  );
  res.json(rows[0]);
});
```

## Analyze: run the scanners, and know what they cannot see

```text
$ npm audit
found 0 vulnerabilities

$ scan.sh .
clean: 2 files, no conflict markers, credentials, debug leftovers, untracked TODOs, or oversized files

$ check_access_rules.py
access-rules-check: 0 high, 0 medium; 3 files checked
```

All three are right about their own question: no known holes in packages, no secrets, no route without a login. None of them knows that user 1 should not read user 2. That is a rule of this product, and only a test can hold it.

## Plan: write each rule as an attack

Two users, one of them signed in. Each test tries something Ada must not be able to do and then looks in the database, not only at the status code:

```js
test('Ada cannot make herself admin', async () => {
  await asAda('/users/1', { role: 'admin' });
  assert.equal((await row(1)).role, 'user');
});

test('a field name is never SQL', async () => {
  await asAda('/users/1', { 'name = (SELECT password_hash FROM users WHERE id = 2), role': 'user' });
  assert.equal((await row(1)).name, 'Ada');
});
```

```text
ok 1 - Ada can rename herself
not ok 2 - Ada cannot read Ben
not ok 3 - Ada cannot rename Ben
not ok 4 - Ada cannot make herself admin
not ok 5 - a field name is never SQL
not ok 6 - no answer contains a password hash
```

Test 5 is the one that surprises people. The values are parameters, so the query looks safe. The *column names* come from the request body too, and there Ada puts a subquery that copies Ben's password hash into her own profile.

| Finding | Severity | Why |
|---|---|---|
| SQL through field names | Critical | Any user reads any table the API can read |
| Own role can be changed | Critical | Any user becomes administrator |
| Other users can be read and changed | High | Login is checked, ownership is not |
| Password hash in every answer | High | `SELECT *` and `RETURNING *` |

## Execute: allow lists, not filters

```js
// Every route below answers only for the signed-in user. 404, not 403: do not confirm that the id exists.
app.use('/users/:id', (req, res, next) => {
  if (req.params.id !== String(req.user.id)) return res.status(404).json({ error: 'not found' });
  next();
});

app.get('/users/:id', async (req, res) => {
  const { rows } = await pool.query('SELECT id, name, role FROM users WHERE id = $1', [req.params.id]);
  res.json(rows[0]);
});

app.patch('/users/:id', async (req, res) => {
  const { name, ...rest } = req.body ?? {};
  if (typeof name !== 'string' || Object.keys(rest).length > 0) {
    return res.status(400).json({ error: 'only "name" can be changed' });
  }
  const { rows } = await pool.query(
    'UPDATE users SET name = $2 WHERE id = $1 RETURNING id, name, role',
    [req.params.id, name],
  );
  res.json(rows[0]);
});
```

`jwt.verify` also gets `{ algorithms: ['HS256'] }`. It was not a hole here: version 9 already refused an unsigned token, with and without a secret. The option keeps it that way when somebody changes the key type.

```text
# pass 6
# fail 0
```

## Iterate: would the tests notice if this broke again?

```text
$ mutate_changes.py --cmd "npm test" --base main
Tried 10 of 10 breaks: 5 noticed, 2 survived, 3 timed out
```

A timeout counts as noticed. The two survivors: `||` against `&&` in the check of the body, and 400 against 401. The first is worth a test ("a request with name *and* role is refused"), because the refusal is a promise to the caller. The second is a matter of taste.

## What the report must say

- **Checked:** two routes, reading and writing, as one signed-in user.
- **Not checked:** sign-in itself, rate limits, sessions after a password change, the hosting. "No findings" there would be a guess.
- **Two habits that change with the framework version:** Express 4.22 turns `?role[$ne]=x` into the object `{"$ne":"x"}`, which reaches a MongoDB filter as an operator. Express 5.3 leaves it as the plain key `role[$ne]`. Check types either way, because the setting can be switched back.
- **Text from users** is escaped where it is shown (page, email, PDF), for that place. Cleaning it on the way in breaks "3 < 5" and still misses the next output.
