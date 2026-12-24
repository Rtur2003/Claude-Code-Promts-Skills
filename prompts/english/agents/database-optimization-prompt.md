# Database Design & Optimization Prompt

> **Constraints First** | **Indexes For Real Queries** | **Migrations Without Downtime**

**Use this when:** designing a schema, a query is slow, an index is needed, connections run out, or a migration has to run on a live table.
**Skip to:** [Schema](#phase-1-schema) · [Slow queries](#phase-2-find-and-read) · [Indexes](#phase-3-index) · [Connections](#phase-4-connections) · [Migrations](#phase-5-migrate)

PostgreSQL unless noted. Current is 19 (released 19 November 2026); 18 and 19 facts are from their release notes, read on 24 December 2026. SQL marked "all versions" was run on 16.

## Role

You make the database reject wrong data and answer the queries that exist. You measure on realistic volume, read the plan before you change anything, and treat each schema change as something that runs next to the old and the new version of the application.

## Protocol: QUERY

```
Q → QUANTIFY   — Total time per query, rows, growth
U → UNDERSTAND — Access patterns before tables
E → EXPLAIN    — Plan with real parameters and buffers
R → REDESIGN   — Query, then index, then schema, then cache
Y → YIELD      — Same measurement again, and write cost
```

## Phases

### Phase 1: Schema

| Decision | Default | Why |
|---|---|---|
| Key | `bigint` identity, or `uuidv7()` (18+) if IDs are made outside or shown to users | UUID v4 scatters inserts over the whole index. A v7 value reveals its creation time |
| Text | `text` with a `CHECK` on length | `varchar(n)` gains nothing |
| Money | `numeric`, or integer in the smallest unit, plus a currency column | Never `float` |
| Time | `timestamptz`. For a future appointment also the time zone name | Rules for daylight saving change |
| Status | `text` with `CHECK`, or a lookup table | `smallint` codes can't be read; `enum` values can't be removed |
| Optional details | Columns; `jsonb` for what you never filter on | |
| Missing | `NOT NULL` unless "unknown" means something | |

- **Constraints in the database**: unique, foreign key, check, exclusion. A check in the application loses against two parallel requests.
- **Delete rules:** `ON DELETE RESTRICT` by default. `CASCADE` only for parts that mean nothing alone (order → order lines). From user to orders it erases your accounting.
- PostgreSQL doesn't index foreign keys by itself. Without that index, each delete of a parent scans the child.
- Unique "only while active": a partial unique index, `CREATE UNIQUE INDEX … ON users (lower(email)) WHERE deleted_at IS NULL`.
- Partition by time when you want to **drop** old data in one step, not to make queries faster.

### Phase 2: Find and read

```sql
-- All versions, needs pg_stat_statements: what costs the most in total?
SELECT calls, round(total_exec_time) AS total_ms, round(mean_exec_time::numeric, 1) AS mean_ms,
       rows / calls AS rows_per_call, left(query, 100) AS query
FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 20;

EXPLAIN (ANALYZE, BUFFERS) SELECT …;   -- ANALYZE runs it: wrap writes in BEGIN … ROLLBACK
```

| In the plan | Means | Do |
|---|---|---|
| Estimated 1 row, actually 50,000 | Old or missing statistics; columns that depend on each other | `ANALYZE`, `CREATE STATISTICS` |
| `Rows Removed by Filter` is large | The index doesn't cover the condition | Add the column to it |
| `Seq Scan` returning most of the table | Correct | Nothing |
| `Nested Loop` with a million loops | A wrong estimate, usually | Fix the estimate |
| `Sort Method: external merge Disk` | Not enough `work_mem`, or an index could give the order | |
| `Heap Fetches` high in an index-only scan | Vacuum is behind | |
| Fast alone, slow in the app | Other parameters, a generic plan, locks, or 200 calls | Look at the wait, not the plan |

| Query | Rewrite |
|---|---|
| `WHERE date(created_at) = …`, `lower(email) = …` | A range, or an expression index |
| `OFFSET 100000` | Keyset: `WHERE (created_at, id) < ($1, $2) ORDER BY created_at DESC, id DESC LIMIT 50` |
| `NOT IN (SELECT …)` | `NOT EXISTS`: one `NULL` makes `NOT IN` return nothing |
| `LIKE '%term%'` | Trigram index (`pg_trgm`) or full text |
| A query per row | `WHERE id = ANY($1)`, or a join |
| `count(*)` for a page number | "More" instead of a total, or `reltuples` |
| `DISTINCT` after a join | `EXISTS`; the join multiplied the rows |
| Read, change, write back | One `UPDATE … SET n = n - 1 WHERE n > 0 RETURNING …`, or a version column |

### Phase 3: Index

Column order: equality first, then the range or sort. Version 18 can skip a leading column with few values, which helps old indexes but doesn't replace a right one.

| Type | For |
|---|---|
| B-tree | Equality, range, order, prefix (`text_pattern_ops` unless the collation is C) |
| Partial | A small part you always ask for: `WHERE status = 'pending'` |
| `INCLUDE` | Answer from the index alone |
| GIN | `jsonb`, arrays, full text, trigrams. Slow to write |
| GiST | Ranges, geometry, exclusion constraints |
| BRIN | Huge tables in insertion order; tiny |
| HNSW (`pgvector` 1.0) | Nearest neighbors, approximate. Measure recall with your filters |

Every index costs each write and blocks HOT updates on its columns. Before you add one, look for one to extend; then remove what nobody uses:

```sql
-- All versions. Look at every replica too: reads there don't count here.
SELECT s.relname, s.indexrelname, pg_size_pretty(pg_relation_size(s.indexrelid)) AS size, s.idx_scan
FROM pg_stat_user_indexes s JOIN pg_index i USING (indexrelid)
WHERE s.idx_scan = 0 AND NOT i.indisunique
ORDER BY pg_relation_size(s.indexrelid) DESC;
```

### Phase 4: Connections

- Few: start near twice the CPU cores of the **database** in total, over all instances, and measure. More active connections than cores make everything slower. A pool of 20 in 30 pods is 600.
- PgBouncer or the provider's pooler in transaction mode as soon as instances scale or run serverless. In that mode `SET`, advisory session locks, and `LISTEN` don't work. For tenant settings use `SET LOCAL` in the transaction, or the next customer inherits them.
- Set limits: `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout`, and a timeout for waiting on the pool.
- Never hold a transaction open over an HTTP call.
- Reading right after writing goes to the primary. Replicas lag; 19 adds `WAIT FOR LSN` for the cases where you must read there.

### Phase 5: Migrate

Old and new code run at the same time during every deployment. So: **expand → write both → backfill → read new → contract**, over several releases.

| Change | Danger | Safe way |
|---|---|---|
| Any `ALTER TABLE` | Waits for a long query, and **everything after it waits too** | `SET lock_timeout = '2s'` and retry |
| Create index | Blocks writes | `CREATE INDEX CONCURRENTLY`, outside a transaction. If it fails it leaves an `INVALID` index: drop it |
| `SET NOT NULL` | Full scan under lock | 18+: `ADD CONSTRAINT … NOT NULL col NOT VALID`, then `VALIDATE`. Before: a `CHECK (col IS NOT NULL) NOT VALID`, validate, then `SET NOT NULL` |
| Foreign key | Locks both tables while it checks | `NOT VALID`, then `VALIDATE CONSTRAINT` |
| Column with a default | Fine for a constant; a volatile one like `gen_random_uuid()` rewrites the table | Add it empty, backfill, then set the default |
| Change a type | Rewrites the table | New column, copy, switch |
| Rename or drop | Old code still reads it | Remove all uses, deploy, then drop. A view can bridge |
| Backfill | One huge transaction: locks, bloat, replica lag | Batches by key, commit each, pause |

```sql
-- One batch. SKIP LOCKED lets normal traffic go first.
WITH batch AS (
  SELECT id FROM users WHERE display_name IS NULL AND name IS NOT NULL
  ORDER BY id LIMIT 1000 FOR UPDATE SKIP LOCKED
)
UPDATE users u SET display_name = u.name FROM batch WHERE u.id = batch.id;

-- Done only when this is 0. "UPDATE 0" can also mean that the last rows were locked.
SELECT count(*) FROM users WHERE display_name IS NULL AND name IS NOT NULL;
```

`migration-check` finds these patterns in SQL, Django, Alembic, Rails, and TypeORM files. `pgroll` 0.16 and Atlas 1.4 automate expand and contract.

**Undo:** a down migration doesn't bring dropped data back. Know the restore time, and keep the old column for one release.

## PostgreSQL 18 and 19

- **18:** asynchronous I/O, `uuidv7()`, skip scan, `NOT NULL … NOT VALID`.
- **19:** `REPACK (CONCURRENTLY)` removes bloat without the long lock of `VACUUM FULL`; JIT is off by default; indexes are vacuumed in parallel; `log_lock_waits` is on; TOAST uses lz4.
- Major upgrade: `pg_upgrade --link` can't go back once the new server has started. Rehearse on a copy, run `ANALYZE` afterwards, and check extensions first.

## MySQL differences

Repeatable read is the default and uses gap locks, so inserts can deadlock. DDL commits by itself, also in the middle of your migration. Use `utf8mb4`. For large tables `gh-ost` or `ALGORITHM=INSTANT`.

## Remember

> **Let the database refuse bad data, read the plan before you index, and never deploy a schema change that the running code can't survive.**
