# Example: Express 4 to Express 5, compared answer by answer

> **Recorded on 24 December 2026** with Express 4.22.3 and 5.3.0. The app is small and written for this example; the outputs are real and shortened.

**For:** developers who upgrade a framework under a running product.
**Prompt:** [Migration & Upgrade](../agents/migration-upgrade-prompt.md) · **Skills:** [`contract-diff`](../../../plugins/apei-backend/skills/contract-diff/SKILL.md), [`dependency-check`](../../../skills/dependency-check/SKILL.md)

## The task

"Upgrade to Express 5. Customers must not notice." The app has five routes and no tests.

## Analyze: read the guide, then look at your own code

The [migration guide](https://expressjs.com/en/guide/migrating-5.html) lists every change. Four places in this app match:

| In the code | In Express 5 |
|---|---|
| `app.get('/old/*', …)` | A wildcard needs a name: `/*path` |
| `req.query.filter?.maxPrice` | The simple query parser no longer builds nested objects |
| `req.body.quantity ?? 1` | `req.body` is `undefined` without a body; it was `{}` |
| `async` handler that throws | A rejected promise reaches the error handler |

The first one stops the server at startup, so nobody ships it. The next two change answers and log nothing.

## Plan: the old version is the specification

Without tests, the running version is the only complete description of what customers get. So both versions run side by side, get the same requests, and every difference is printed:

```js
const requests = [
  ['GET', '/products'],
  ['GET', '/products?filter[maxPrice]=500'],
  ['GET', '/products/1'],
  ['GET', '/products/99'],
  ['POST', '/orders', '{"quantity":3}'],
  ['POST', '/orders'],
  ['GET', '/old/2'],
  ['GET', '/nowhere'],
];

for (const request of requests) {
  const [a, b] = [await ask(oldServer, request), await ask(newServer, request)];
  if (a === b) { console.log(`same  ${request.slice(0, 2).join(' ')}`); continue; }
  different++;
  console.log(`DIFF  ${request.slice(0, 2).join(' ')}\n  old: ${a}\n  new: ${b}`);
}
```

`ask` returns status, `Location`, and body as one string, with a limit of two seconds. In a real project, take the requests from the access log, with personal data removed, and send only reads to production.

To run both in one project, install them under two names: `npm i express4@npm:express@4 express5@npm:express@5`.

## Execute: first the crash, then the comparison

```text
could not compare: Missing parameter name at index 6: /old/*
```

After the wildcard has a name:

```text
same  GET /products
DIFF  GET /products?filter[maxPrice]=500
  old: 200 [{"id":1,"name":"Bread","price":300}]
  new: 200 [{"id":1,"name":"Bread","price":300},{"id":2,"name":"Cake","price":2400}]
same  GET /products/1
DIFF  GET /products/99
  old: TimeoutError
  new: 404 {"error":"no such product"}
same  POST /orders
DIFF  POST /orders
  old: 201 {"quantity":1}
  new: 500 {"error":"Cannot read properties of undefined (reading 'quantity')"}
same  GET /old/2
same  GET /nowhere
5 same, 3 different
```

Look at the first difference. Status 200, valid JSON, no error in the log, and the price filter does nothing. A smoke test that checks for status 200 passes.

## Iterate: decide on every difference

| Difference | Decision |
|---|---|
| The filter is ignored | Restore: `app.set('query parser', 'extended')` |
| An order without a body gives 500 | Fix: `req.body?.quantity ?? 1` |
| An unknown product: endless waiting before, 404 now | Keep. The old version was broken: the rejected promise went nowhere |

```text
7 same, 1 different
```

The script still exits with 1, because one difference is left. It goes into the pull request in one sentence: "Unknown products now answer 404. Before, the request hung until the client gave up."

## Roll out, and the way back

- Two deployments: first the new version for a small share of requests, then all of them. Compare error rate and response sizes, since the broken filter would have shown as larger answers.
- The way back is the old image. That works here because nothing in the database changes. As soon as a migration also changes stored data, plan the way back for the data separately.
- Remove the `express4` alias and the comparison script when the old version is gone.

## What this shows

- The loudest change was harmless. The quiet one would have reached customers.
- "Same as before" can be tested without a single existing test, as long as the old version still runs.
- Not every difference is a mistake. Each one needs a decision that somebody can read later.
- Not covered: requests nobody thought of. The list is as good as the log it comes from.
