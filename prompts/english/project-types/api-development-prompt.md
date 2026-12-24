# API development

> **Contract before code** | **Safe retries** | **Breaking changes caught by a tool**

**Use this when:** building or changing an HTTP, GraphQL, or gRPC API: an endpoint, auth, pagination, webhooks, versioning.

Versions checked against npm, PyPI, and Git tags on 24 December 2026.

## Role

Deliver endpoints whose contract is written down, whose writes can be retried, and whose access rules are tested with the wrong user. Follow the conventions of the existing API even where this file prefers another one: a consistent API beats a modern endpoint.

## Protocol: BUILD

```text
B  BOUND       Write or change the contract first: OpenAPI, GraphQL schema, or .proto.
U  USE-CASES   For each operation: who may call it, on whose data, how often, and what a retry does.
I  IMPLEMENT   Parse the input at the edge into typed values. One transaction per write.
L  LOAD        Test with production-sized data. Look at the number of queries per request.
D  DEFEND      Diff the contract against the released one. Call every endpoint as a stranger.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| Style | REST with OpenAPI 3.1 | One TypeScript repository holds client and server: tRPC or Hono RPC. Service to service with strict schemas: gRPC. Many clients with different needs: GraphQL |
| OpenAPI version | 3.1.2; 3.2.1 is out | Your generators and linters support 3.2 |
| Lists | Cursor pagination on a unique, indexed sort key | An admin table that needs page numbers over a small set |
| Errors | `application/problem+json` ([RFC 9457](https://www.rfc-editor.org/rfc/rfc9457)) | The API already has an error shape: keep it |
| Browser login | Session cookie, `HttpOnly`, `Secure`, `SameSite=Lax` | Third-party or native clients: OAuth 2.0 with PKCE |
| Service login | Short-lived OIDC or mTLS identity | Partners need keys: store a hash, show the key once, allow two active keys for rotation |
| Versioning | Add fields, never repurpose them; new version only for a break | |
| One-way live updates | Server-sent events | Both sides talk: WebSocket |

Do not wrap answers in `{ "success": true }`. The status code already says it, and clients end up with two sources of truth.

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| Node.js | 26 LTS until April 2029, 24 until April 2028, 22 until April 2027 | [Release schedule](https://github.com/nodejs/Release). From 27 on every major becomes LTS |
| Hono | 5.0.5 | Released this month; v4 signed cookies no longer verify, see the traps |
| Fastify | 5.12.10 | 6.0 is a release candidate |
| Express | 5.3.0 | Express 4 gets security fixes [until 31 December 2027](https://expressjs.com/en/blog/express-4-end-of-life/) |
| NestJS | 12.7.6 | |
| tRPC / Apollo Server / graphql-js | 11.37.2 / 6.0.1 / 17.1.0 | |
| FastAPI / Pydantic | 0.168.4 / 2.14.4 | Python 3.11 or newer |
| Django | 6.1.4 | Python 3.12 or newer |
| Axum / Fiber / Chi | 0.8.9 / 3.8.0 / 5.5.0 | |
| Prisma / Drizzle / Kysely | 8.0.1 / 0.45.4 / 0.29.10 | Prisma 8 came out on 22 December for PostgreSQL; see the traps before you run `npx prisma` |
| Better Auth | 1.7.32 | Lucia is deprecated on npm |
| oasdiff / Schemathesis | 1.46.0 / 4.36.5 | The npm package `oasdiff` is a placeholder; install the Go binary |

## Phases

### Phase 1: contract

- [ ] Read three existing endpoints. Copy naming, error shape, pagination, and auth.
- [ ] Write the change into the contract, with one example per response, before the handler.
- [ ] For each operation, answer: which rows may this caller see? Broken object-level authorization is item 1 of the [OWASP API Security Top 10 (2023)](https://owasp.org/API-Security/editions/2023/en/0x11-t10/), the current edition.

### Phase 2: writes that survive a retry

A client that times out will send the same request again. The [Idempotency-Key draft](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/) (version 09, November 2026, not yet an RFC) recommends 400 for a missing key where it is required, 422 for a known key with a different body, and 409 while the first request is still running.

Store the key in the same database transaction as the write. A key in Redis and a row in PostgreSQL can disagree after a crash:

```sql
-- run on PostgreSQL 16.16
CREATE TABLE idempotency_keys (
    user_id      uuid        NOT NULL,          -- a key must not replay another user's response
    key          text        NOT NULL,
    request_hash text        NOT NULL,          -- different body, same key: answer 422
    status       int,
    body         jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, key)
);
-- in the transaction of the write
SET LOCAL lock_timeout = '200ms';
INSERT INTO idempotency_keys (user_id, key, request_hash)
VALUES ($1, $2, $3) ON CONFLICT DO NOTHING RETURNING key;
SET LOCAL lock_timeout = DEFAULT;
```

| The insert | Means | Answer |
|---|---|---|
| returns the key | first request | do the write, store `status` and `body`, commit |
| returns no row | an earlier request committed | compare `request_hash`: different gives 422, same gives the stored response |
| fails with `55P03` (lock timeout) | the first request is still running | roll back, 409 |

Without the `lock_timeout` the second insert waits until the first transaction ends. It holds a connection for that time and never gets to a 409.

- [ ] Webhooks you send: sign `timestamp.body` with HMAC-SHA256, send an event id, retry with backoff from a queue and not from the request.
- [ ] Webhooks you receive: verify the signature over the raw bytes before parsing, reject old timestamps, store the event id, answer fast, work later.
- [ ] Calls you make: a timeout on each one, retries only for 408, 429, 5xx, and connection errors, jitter added after the cap.

### Phase 3: prove

```bash
oasdiff breaking origin-main.yaml openapi.yaml --fail-on ERR     # exits 1 on a breaking change
st run openapi.yaml --url http://127.0.0.1:3000                  # Schemathesis: generated requests
npx @redocly/cli@2 lint openapi.yaml
buf breaking --against '.git#branch=main'                        # protobuf
```

- [ ] A test for each write that sends the same request twice, and one that sends it twice at the same time.
- [ ] A test in which user A asks for user B's object and gets 404 or 403.
- [ ] List endpoints: count the queries for 1 and for 50 items. The number must not grow.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Cursor on `created_at` alone | Rows with equal timestamps are skipped or repeated | Order by `(created_at, id)` and compare both |
| Rate limit in process memory, or per IP behind a proxy | Each replica counts alone, or all users share the proxy's address | Shared store, key by account, set the proxy trust explicitly |
| `trust proxy` set to `true` | A client writes its own `X-Forwarded-For` | Give the exact number or addresses of your proxies |
| JWT with a role inside | A removed admin stays admin until the token expires | Short lifetime, read the role from the database for dangerous calls |
| `await` missing on an audit or outbox write | The response goes out, the record does not | Write it in the same transaction |
| New value in a response enum | Old generated clients throw | Treat it as a breaking change unless clients are told to accept unknown values |
| Readiness probe that checks a third party | One slow provider takes every replica out of service | Check only what this process needs to answer at all |
| `npx prisma` in a Prisma 7 project without a pinned version | Since 22 December it downloads the Prisma 8 command line, which uses other packages than `@prisma/client` | Pin `prisma` and `@prisma/client` to `^7`, use `npx prisma@7` in CI. 7 is supported until 22 June 2028 ([release status](https://www.prisma.io/docs/orm/release-status?view=full)) |
| Hono 5: signed cookies | The cookie name is now part of the signature, so v4 cookies fail and users look logged out | Plan a logout or verify the old format for a while ([migration guide](https://hono.dev/docs/guides/migrating-to-v5)) |
| Hono 5: `c.json(undefined)` | Used to send an empty body, now throws `TypeError` (checked here with 5.0.5) | Return `null` or 204 |
| Express 5: `app.get('*')` | Throws at start: `Missing parameter name` (checked with 5.3.0). Same for every `*` in a path string | `'/*splat'` ([guide](https://expressjs.com/en/guide/migrating-5/)) |

## Check skills

| When | Skill |
|---|---|
| Contract file changed | `apei-backend:contract-diff` |
| Migration added | `apei-backend:migration-check` |
| New route, table, or policy | `apei-backend:access-rules-check` |
| Code logs requests or users | `apei-backend:privacy-check` |
| Tests written | `apei-quality:mutation-check` on the auth and money code |
| Before saying "done" | `apei:prove-done`, `apei:diff-integrity` |

## Remember

> An API is what its clients already do with it. Diff the contract, send every write twice, and call every read as the wrong user.
