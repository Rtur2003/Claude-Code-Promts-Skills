# PostgreSQL: what each rule stands on

Read this when a finding needs the exact lock, the version it depends on, or the full safe sequence.
Checked against the PostgreSQL 19 documentation on 23 December 2026. A table lock is held until the
transaction ends, so a fast statement in a slow transaction is a slow lock.

## Locks

| Statement | Lock | Reads wait | Writes wait | Source |
|---|---|---|---|---|
| Most `ALTER TABLE` forms, `DROP TABLE`, `TRUNCATE`, `VACUUM FULL`, `REINDEX` | ACCESS EXCLUSIVE | yes | yes | [Explicit locking](https://www.postgresql.org/docs/current/explicit-locking.html) |
| `ADD FOREIGN KEY` | SHARE ROW EXCLUSIVE, on both tables | no | yes | [ALTER TABLE](https://www.postgresql.org/docs/current/sql-altertable.html) |
| `CREATE INDEX` | SHARE | no | yes | [CREATE INDEX](https://www.postgresql.org/docs/current/sql-createindex.html) |
| `CREATE INDEX CONCURRENTLY`, `VALIDATE CONSTRAINT` | SHARE UPDATE EXCLUSIVE | no | no | the two pages above |
| `DETACH PARTITION`, `CREATE TABLE ... PARTITION OF` | ACCESS EXCLUSIVE on the partitioned table | yes | yes | [ALTER TABLE](https://www.postgresql.org/docs/current/sql-altertable.html), [CREATE TABLE](https://www.postgresql.org/docs/current/sql-createtable.html) |
| `DETACH PARTITION ... CONCURRENTLY` (from 14) | SHARE UPDATE EXCLUSIVE on the partitioned table | no | no | refused in a transaction, and while a default partition exists |
| `ATTACH PARTITION` | SHARE UPDATE EXCLUSIVE on the partitioned table, ACCESS EXCLUSIVE on the new and on the default partition | on those two | on those two | same page |

An `ALTER TABLE` that waits for its lock blocks everything that arrives after it, also plain reads.
That is why even an instant change needs `lock_timeout`.

## Rules

| Rule | Why | Safe sequence |
|---|---|---|
| `index-blocks-writes` | The table is locked against writes for one full scan | `CREATE INDEX CONCURRENTLY`, outside a transaction, in a migration of its own |
| `concurrently-in-transaction`, `concurrently-with-others` | It cannot run in a transaction block, and several statements in one simple query message [run as one transaction](https://www.postgresql.org/docs/current/protocol-flow.html) | One statement per file, transaction switched off for that file |
| `concurrently-on-partitioned` | Not supported on the partitioned parent | `CREATE INDEX ... ON ONLY parent`, then one concurrent build per partition, then `ALTER INDEX ... ATTACH PARTITION` |
| `rewrites-table` (type) | A type change rewrites the table and its indexes, unless the old type is binary coercible to the new one. `varchar(n)` to a longer `varchar` or `text` is free, `integer` to `bigint` is not | New column, write to both, fill in batches, switch reads, drop the old column in a later release |
| `rewrites-table` (new column) | A volatile default (`gen_random_uuid()`, `random()`, `clock_timestamp()`), a stored generated column, or an identity column rewrites. A constant or stable default such as `now()` does not, since version 11 | Add the column empty, `SET DEFAULT` for new rows, fill old rows in batches |
| `not-null-without-default` | Fails when the table has one row | Constant default in the same statement, or nullable, backfill, then the next line |
| `not-null-scans-table` | `SET NOT NULL` scans the whole table under ACCESS EXCLUSIVE, unless a valid CHECK constraint already proves it (since version 12) | See below |
| `constraint-scans-table` | Every row is checked while the lock is held | `NOT VALID` now, `VALIDATE CONSTRAINT` in the next migration |
| `validated-too-early` | In one transaction the strong lock of the first step is kept during the scan of the second | Two migrations |
| `unique-builds-index` | `ADD UNIQUE` and `ADD PRIMARY KEY` build the index under ACCESS EXCLUSIVE | `CREATE UNIQUE INDEX CONCURRENTLY`, then `ADD CONSTRAINT ... UNIQUE USING INDEX` |
| `attach-scans-partition` | Every row is compared with the bounds under ACCESS EXCLUSIVE, and the default partition is read too | A CHECK with the same bounds **and** `IS NOT NULL` for the key, `NOT VALID`, validated in an earlier transaction. Without `IS NOT NULL` it does not count as proof, and the scan runs (tried on 16) |
| `detach-blocks-table` | The lock covers every partition, not only the detached one | `DETACH PARTITION ... CONCURRENTLY` in a file of its own |
| `hides-failed-index` | A failed concurrent build leaves an INVALID index with that name | `DROP INDEX CONCURRENTLY IF EXISTS`, then create without `IF NOT EXISTS` |
| `disables-foreign-keys` | `DISABLE TRIGGER ALL` includes the internal triggers behind foreign keys, and `ENABLE` checks no old rows | `DISABLE TRIGGER USER` |
| `drops-primary-key` | A published table without a replica identity refuses UPDATE and DELETE | `REPLICA IDENTITY USING INDEX` first, or drop and add the key in one statement |
| `enum-value-used-early` | A value from `ALTER TYPE ... ADD VALUE` [cannot be used until its transaction has committed](https://www.postgresql.org/docs/current/sql-altertype.html) | Add the value in one migration, use it in the next |
| `backfill-under-lock` | The lock from the schema change is held until the last row is updated | Backfill in its own migration or script, in batches |

## NOT NULL on a big table

```sql
-- migration 1
SET lock_timeout = '5s';
ALTER TABLE users ADD CONSTRAINT users_email_not_null CHECK (email IS NOT NULL) NOT VALID;
-- backfill in batches, outside the migration
-- migration 2
ALTER TABLE users VALIDATE CONSTRAINT users_email_not_null;
-- migration 3: no scan, because the CHECK proves it
SET lock_timeout = '5s';
ALTER TABLE users ALTER COLUMN email SET NOT NULL;
ALTER TABLE users DROP CONSTRAINT users_email_not_null;
```

Put the last two in separate statements: the scan is skipped only when the CHECK is not dropped in the
same command. From version 18, `ADD CONSTRAINT ... NOT NULL email NOT VALID` followed by
`VALIDATE CONSTRAINT` does the same in two steps.

## Things that look dangerous and are not

- `ADD COLUMN ... REFERENCES other (id)` without a default does not scan the table: all values are NULL, so
  [the server skips the validation](https://github.com/postgres/postgres/blob/REL_19_STABLE/src/backend/parser/parse_utilcmd.c).
- `DROP COLUMN` is fast. It hides the column and frees no space.
- `ADD COLUMN ... NOT NULL DEFAULT 'x'` is fast on every supported version.
