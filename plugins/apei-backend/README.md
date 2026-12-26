# APEI backend

Four checks for backend changes that pass every test and hurt after the deploy: a migration that locks a busy table, an API change that breaks clients, a table that anyone can read, and personal data in logs.

They read files in your repository. They open no connection to a database or a server, install nothing, and change nothing.

```text
/plugin install apei-backend --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | What it finds |
|---|---|
| [migration-check](skills/migration-check/SKILL.md) | Migrations that lock or rewrite a table, fail as soon as there are rows, or drop a column that the code still uses (SQL, Django, Alembic, Rails, TypeORM; PostgreSQL and MySQL). Also the steps of a schema change without downtime |
| [contract-diff](skills/contract-diff/SKILL.md) | Changes to OpenAPI, Swagger, JSON Schema, GraphQL, or protobuf files that break existing clients, judged separately for requests and responses |
| [access-rules-check](skills/access-rules-check/SKILL.md) | Supabase tables without row level security, policies and Firebase or SQL Connect rules that let everyone in, service keys in browser code, a route without the guard its siblings have |
| [privacy-check](skills/privacy-check/SKILL.md) | Passwords, tokens, and personal data in log calls, plus new trackers and outside services |

## What it looks like

This is real output for a small sample project, shortened. The migration has three lines and would run without an error on a laptop:

```sql
CREATE INDEX orders_customer_idx ON orders (customer_id);
ALTER TABLE orders ALTER COLUMN amount TYPE bigint;
ALTER TABLE orders DROP COLUMN legacy_code;
```

```text
migration-check: 1 high, 2 medium, 1 low; 2 migrations checked
HIGH   db/migrations/002_orders.sql:3  [drops-in-use] Dropping orders.legacy_code, but the code still uses it: src/orders.ts:1. ...
MEDIUM db/migrations/002_orders.sql:1  [index-blocks-writes] Building an index on orders without CONCURRENTLY blocks every INSERT, UPDATE, and DELETE until it is done. ...
MEDIUM db/migrations/002_orders.sql:2  [rewrites-table] orders.amount goes from integer to bigint: the whole table and its indexes are rewritten. ...
LOW    db/migrations/002_orders.sql:1  [no-lock-timeout] CREATE INDEX runs without lock_timeout. ...
```

## Use it

Ask in your own words ("is this migration safe to deploy?", "did I break the API?") or run the scripts yourself. All four take `--base main` to judge only what a branch adds or causes, which is the mode for CI, and `--format json`, `sarif`, or `github`. Exit code 0 means no HIGH finding, 1 means at least one, 2 means something could not be checked. A finding you accept stays in the file with its reason: `apei-allow: reason`.

Needs Python 3.10 or newer, and git for `--base`.

## What it does not do

The scripts cannot see how large a table is, how busy it is, or which clients still use a field. Each skill names what to ask for. They also do not replace a security review or legal advice. Every skill has a "Limits" section and a "Measured" section with the results on real projects.

## License

MIT, see [LICENSE](LICENSE).
