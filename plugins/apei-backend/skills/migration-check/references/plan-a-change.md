# Plan a schema change without downtime

Read this when the user wants a change designed, not a finished migration judged: a rename, a new type, a
split, a mandatory column, a table that goes away. The PostgreSQL steps were run on version 16 on
24 December 2026. The MySQL facts come from [mysql.md](mysql.md).

## Ask first

1. Which database and version? How many rows, and how many writes per second?
2. Does the deploy run migrations before the new code starts? Do old and new instances overlap?
3. How far back must a rollback be possible: one release, or a week?
4. Is there a quiet hour? One blocking statement at night can be cheaper than four releases.
5. Who else reads the table: reports, replicas, change data capture, another service?

## Four releases

Additions run **before** the code that needs them. Removals run **after** the last code that uses them is gone.
So each release holds one kind of file. The example turns `users.fullname` into `users.display_name`.

| Release | Migration file, runs before the code | Code in this release | Rollback |
|---|---|---|---|
| 1 Expand | `010_add_display_name.sql`: new column, nullable, no backfill | Writes both columns, reads the old one | Free |
| between | No migration: a script or job fills old rows in batches | same | Stop the job |
| 2 Switch | `011_prove_display_name.sql`: index, CHECK `NOT VALID`; `012_validate_display_name.sql` | Reads the new column, still writes both | Free, because the old column is still written |
| 3 Stop | `013_relax_fullname.sql`: the new column becomes NOT NULL, the old one may be NULL | Writes only the new column | Needs a copy back from new to old |
| 4 Contract | `014_drop_fullname.sql`: drops the old column | No line names the old column | Only from a backup |

Three mistakes that this order prevents:

- **The backfill starts too early.** While an instance of the release before still runs, it writes rows without
  the new column. Start the backfill after the last old instance is gone, and count the empty rows again before release 2.
- **The old column stays mandatory.** If `fullname` is NOT NULL without a default, every insert fails as soon as the
  code stops writing it. Relax it in release 3, before that code starts.
- **The drop ships with the code that stops using it.** The migration runs first, and the old instances still read
  the column. The drop needs a release of its own.

## The files, with their locks

PostgreSQL. Each block is a file of its own; a lock is held until the transaction ends.

```sql
-- 010: ACCESS EXCLUSIVE for milliseconds, no scan
SET lock_timeout = '5s';
ALTER TABLE users ADD COLUMN display_name text;

-- the job, repeated for each id range, one commit per batch: locks only the rows it writes
UPDATE users SET display_name = fullname WHERE id > 0 AND id <= 5000 AND display_name IS NULL;

-- 011: ACCESS EXCLUSIVE for milliseconds, no scan. An index gets its own file: CREATE INDEX CONCURRENTLY
SET lock_timeout = '5s';
ALTER TABLE users ADD CONSTRAINT users_display_name_set CHECK (display_name IS NOT NULL) NOT VALID;

-- 012: SHARE UPDATE EXCLUSIVE, scans the table, reads and writes go on
ALTER TABLE users VALIDATE CONSTRAINT users_display_name_set;

-- 013: no scan, because the CHECK proves it
SET lock_timeout = '5s';
ALTER TABLE users ALTER COLUMN display_name SET NOT NULL;
ALTER TABLE users DROP CONSTRAINT users_display_name_set, ALTER COLUMN fullname DROP NOT NULL;

-- 014: ACCESS EXCLUSIVE for milliseconds, frees no space
SET lock_timeout = '5s';
ALTER TABLE users DROP COLUMN fullname;
```

The CHECK in 011 refuses a new row without `display_name`. So 011 may run only when all running code writes it,
which is true from release 1 on.

MySQL (InnoDB). Write the algorithm into each statement, so that it fails instead of blocking.

| File | Statement | Writes | Cost |
|---|---|---|---|
| 010 | `ADD COLUMN display_name VARCHAR(200), ALGORITHM=INSTANT` | go on | none |
| job | `UPDATE ... WHERE id BETWEEN ...` in batches | wait only for the same rows | replicas lag when the batches are large |
| 011 | `ADD INDEX ..., ALGORITHM=INPLACE, LOCK=NONE` | go on | one scan |
| 013 | `MODIFY display_name VARCHAR(200) NOT NULL, ALGORITHM=INPLACE, LOCK=NONE` | go on | rebuilds the table, and replicas repeat it |
| 014 | `DROP COLUMN fullname, ALGORITHM=INSTANT` | go on | none |

## The same plan for other changes

| Change | What differs |
|---|---|
| New type, such as `integer` to `bigint` | A new column with the new type. For a key, the foreign keys that point to it need the same four releases |
| New mandatory column | No old column: add it with a constant default in one step, or nullable, fill, then 011 to 013 |
| Split one column into two, or move columns to another table | Two targets, one backfill. Decide what happens to values that do not split |
| New foreign key | One `NOT VALID` file, one `VALIDATE` file. Look for orphans first. In MySQL it copies the table while `foreign_key_checks` is on |
| Rename a table in PostgreSQL | `ALTER TABLE users RENAME TO accounts; CREATE VIEW users AS SELECT * FROM accounts;` in one transaction. A plain view accepts writes, so old code goes on. Drop the view in the last release |
| Drop a column or a table | Only the end: remove the code, deploy, then drop. Rails also needs `ignored_columns` in the release before, because it caches the column list |
| Remove an enum value | PostgreSQL cannot do it. New type, new column, the four releases |

Tools help and mislead here. Prisma, Drizzle, Django, and Alembic all turn a renamed field in the model into one
migration that drops or renames at once. Create the file without running it (`prisma migrate dev --create-only`,
`makemigrations`, `alembic revision --autogenerate`), then split it by hand into the files above.

## Hand over

Give the user the table with the real file names, the code change of each release, the query that proves the
backfill is complete, and the point after which there is no way back. Then run the check on each file.
