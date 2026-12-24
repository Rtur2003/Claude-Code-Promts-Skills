# Database design and SQL

> **Schema decisions** | **Migrations without downtime** | **Plans read, not guessed**

**Use this when:** modeling tables, writing SQL, choosing a database or index, planning a schema change on a live system. For tuning one slow query on an existing database, load the database optimization prompt as well.

Versions checked on 24 December 2026. Every statement in this file that is marked "run" was executed on PostgreSQL 19.0 (PGlite 0.6.4).

## Role

Design schemas in which wrong data cannot be stored, and change them while the application is running. Read the query plan before you add an index, and the constraints before you trust a column.

## Protocol: DESIGN

```text
D  DISCOVER    List the questions the application asks, with rough row counts and frequency.
E  ENGINEER    Tables, keys, constraints, and what happens on delete.
S  SPECIFY     Write the real queries, including the paginated and the reporting ones.
I  INDEX       One index per question, checked with EXPLAIN on realistic volume.
G  GUARD       Roles, row level security, backups, and a restore that was tried.
N  NORMALIZE   Third normal form first. Denormalize for a measured read, and say who keeps it in step.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| Database | PostgreSQL | One process, one machine, read-mostly: SQLite. Scans over files or millions of rows on one machine: DuckDB |
| Primary key | `uuidv7()` (built in since PostgreSQL 18) or `bigint` identity | Ids are public and their creation time must stay secret: `gen_random_uuid()` |
| Money | Integer minor units, or `numeric(p, s)`, always with a currency column | Never `float` |
| Time | `timestamptz` | A wall-clock time that must not move (opening hours): `time` plus a zone name |
| Text | `text` with a `CHECK` on length where a limit matters | |
| Status | `text` with a `CHECK`, or a lookup table | A native `ENUM` cannot drop a value |
| Vectors | pgvector in the same database | Search load would starve the transactions: a separate store |
| Cache | None until a measured query needs it, then Valkey | |

### What happens on delete

Decide per relationship, and write it down in the schema.

| Child row | Rule |
|---|---|
| Has no meaning without its parent (order line, session) | `ON DELETE CASCADE` |
| Is a business record (order, invoice, payment, audit entry) | `ON DELETE RESTRICT`, and remove personal data in place |
| Is optional context (assignee) | `ON DELETE SET NULL` |

`ON DELETE CASCADE` from user to orders erases the sales history when one account is closed.

```sql
-- run on PostgreSQL 19.0
CREATE TABLE users (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    email      text NOT NULL,
    deleted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
-- unique among live users only, so an address can sign up again after deletion
CREATE UNIQUE INDEX users_email_live ON users (lower(email)) WHERE deleted_at IS NULL;

CREATE TABLE orders (
    id          uuid PRIMARY KEY DEFAULT uuidv7(),
    user_id     uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    status      text NOT NULL CHECK (status IN ('pending', 'paid', 'shipped', 'cancelled')),
    total_cents bigint NOT NULL CHECK (total_cents >= 0),
    currency    char(3) NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
-- serves "my latest orders" with a cursor, and the foreign key lookup
CREATE INDEX orders_user_created ON orders (user_id, created_at DESC, id DESC);
```

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| PostgreSQL | 19.0 (19 November 2026), 18.7 | Check that your provider offers 19. Read the [release notes](https://www.postgresql.org/docs/19/release-19.html) before the upgrade |
| pgvector / pgvectorscale | 1.0.0 / 0.9.1 | |
| Valkey / Redis | 9.2.2 / 8.12.2 | Valkey is BSD licensed; Redis is offered under RSALv2, SSPLv1, or AGPLv3 |
| SQLite | 3.55.0 | |
| DuckDB / Polars | 2.0.1 / 2.2.0 | |
| Atlas / pgroll / squawk | 1.4.0 / 0.16.3 / 2.76.0 | Declarative migrations / expand and contract / SQL migration linter |
| PGlite | 0.6.4, contains PostgreSQL 19.0 | Real PostgreSQL in Node for tests. One connection, no background workers |

What an upgrade to 19 changes without asking: JIT is off by default, new TOAST data is compressed with `lz4`, `json_array()` over no rows returns `[]` and not `NULL`, `io_workers` is gone from the settings (a config file that names it needs editing), and full text and `pg_trgm` indexes must be rebuilt because character classes now come from the database locale. New and useful: `REPACK (CONCURRENTLY)` instead of `VACUUM FULL`, and `INSERT ... ON CONFLICT DO SELECT ... RETURNING`.

## Phases

### Phase 1: model

- [ ] Write the ten most frequent queries before the tables.
- [ ] Every column: may it be null, and what does null mean?
- [ ] Every rule the business states ("one active subscription per account") is a constraint, not only application code.

### Phase 2: change a live schema

Never combine the steps in one deploy. Old code runs next to new code during a rollout.

1. Expand: add the new column or table, nullable, no rewrite.
2. Write both. Deploy.
3. Backfill in batches with a pause; commit each batch.
4. Validate the constraint. Read from the new place. Deploy.
5. Contract: stop writing the old column, deploy, drop it a release later.

```sql
-- run on PostgreSQL 19.0; NOT NULL ... NOT VALID needs 18 or newer
SET lock_timeout = '3s';   -- give up instead of queueing every other query behind you
ALTER TABLE orders ADD COLUMN note text;
ALTER TABLE orders ADD CONSTRAINT orders_note_nn NOT NULL note NOT VALID;
-- repeat until no row is updated
UPDATE orders SET note = ''
WHERE id IN (SELECT id FROM orders WHERE note IS NULL ORDER BY id LIMIT 1000);
ALTER TABLE orders VALIDATE CONSTRAINT orders_note_nn;
```

`CREATE INDEX CONCURRENTLY` cannot run inside a transaction, and many migration tools open one by default. When it fails it leaves an invalid index behind: look in `pg_index` for `indisvalid = false` and drop it.

### Phase 3: prove

```bash
squawk migrations/*.sql                                   # lock and rewrite hazards
psql "$TEST_DB" -v ON_ERROR_STOP=1 -f migrations/0042.sql  # without the flag psql continues after an error and exits 0
psql "$TEST_DB" -c "EXPLAIN (ANALYZE, BUFFERS) SELECT ..."
pg_restore --exit-on-error -d restore_test backup.dump    # a backup is proven by a restore
```

- [ ] Run the migration on a copy with production row counts and time it.
- [ ] Compare estimated and actual rows in the plan. A factor of ten means stale statistics or a correlation the planner cannot see.
- [ ] Test with at least two concurrent connections if the code locks or counts.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Row level security and the table owner | The owner skips every policy. Checked here: the owner saw 2 rows, the app role 1 | Connect as a role that owns nothing, or `FORCE ROW LEVEL SECURITY` |
| A view over a protected table | Runs with the rights of its owner, so the policy is bypassed. Checked here | `CREATE VIEW ... WITH (security_invoker = true)` |
| `SET app.user_id` with a transaction pooler | The value stays on the connection and leaks into the next request | `SET LOCAL` or `set_config(name, value, true)` inside the transaction |
| `NOT IN (subquery)` when the subquery returns a null | No rows at all | `NOT EXISTS` |
| `UNIQUE (a, b)` with a nullable `b` | Duplicates with null are allowed | `UNIQUE NULLS NOT DISTINCT`, or `NOT NULL` |
| `LEFT JOIN` with a condition on the right table in `WHERE` | Becomes an inner join | Put the condition in `ON` |
| `created_at BETWEEN '2026-01-01' AND '2026-01-31'` | Loses the last day after midnight | `>= '2026-01-01' AND < '2026-02-01'` |
| Read, check in code, then write | Two requests both pass the check | Condition in the `UPDATE`, a constraint, or `SELECT ... FOR UPDATE` |
| `updated_at` as a version number | Two writes in one transaction or one clock tick are equal | An integer `version` column |
| Foreign key without an index on the child | Deleting a parent scans the child table | Index it |

MySQL differs in ways that matter for migrations: DDL commits implicitly, so a failed migration stays half applied.

## Check skills

| When | Skill |
|---|---|
| A migration was added or edited | `apei-backend:migration-check` |
| New table, policy, or view | `apei-backend:access-rules-check` |
| New column with personal data | `apei-backend:privacy-check` |
| Comparing two exports | `apei-office:reconcile-lists` |
| Before saying "done" | `apei:prove-done` |

## Remember

> The schema outlives the code. Make wrong data impossible to store, make every change in two deploys, and restore a backup before you need one.
