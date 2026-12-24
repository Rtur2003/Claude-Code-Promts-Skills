---
name: migration-check
description: Finds database migrations that lock or rewrite a table, fail as soon as there are rows, or drop a column the code still reads, in SQL, Django, Alembic, Rails, and TypeORM files. Use when a change adds or edits a migration, before a deploy with a schema change, when a migration hung, or to plan a zero-downtime schema change.
argument-hint: "[--base main | migration files] [--large users,orders]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_migrations.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_migrations.py" *)
---

# Migration check

A migration that takes 20 ms on a laptop can block every query for minutes on a table with rows. Frameworks generate such files without a word. This script reads the migrations in order, in memory, and says what each step locks, rewrites, or breaks. It connects to nothing.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_migrations.py"                                     # migrations that are not committed yet
python3 "${CLAUDE_SKILL_DIR}/scripts/check_migrations.py" --base main                         # what this branch adds; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/check_migrations.py" --base main --large users,orders    # name the big or busy tables
python3 "${CLAUDE_SKILL_DIR}/scripts/check_migrations.py" db/migrations/014_add_email.sql     # one file; its folder is read for context
python3 "${CLAUDE_SKILL_DIR}/scripts/check_migrations.py" --all --dialect mysql               # a survey of every migration, for MySQL
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something could not be checked. The report names the database it judged for and why. If it cannot tell, it stops and asks for `--dialect`.

Do not hand the user the raw list of an `--all` run: those migrations already ran, and nobody can change them. Use it to learn the habits of a project.

**HIGH** fails, or breaks running code, whatever the size of the table. **MEDIUM** costs as much time as the table has rows, which no script can see in a file. Ask the user which tables are large or busy, then pass them with `--large`: blocking changes to those become HIGH.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `not-null-without-default` | HIGH | A new NOT NULL column without a default fails on the first existing row |
| `concurrently-in-transaction`, `concurrently-on-partitioned` | HIGH | `CREATE INDEX CONCURRENTLY` where PostgreSQL refuses it |
| `enum-value-used-early` | HIGH | A new enum value is used in the transaction that adds it |
| `edited-merged-migration` | HIGH | A migration that is already in the base was edited or renamed. Databases that ran it keep the old schema |
| `drops-in-use`, `renames-in-place` | HIGH or MEDIUM | HIGH when a SQL string or a model still names the column or table. MEDIUM when the same change removes that code, or a file only mentions the name |
| `index-blocks-writes`, `unique-builds-index`, `constraint-scans-table`, `not-null-scans-table` | MEDIUM | Reads or writes wait for a scan of the whole table |
| `detach-blocks-table`, `attach-scans-partition` | MEDIUM | `DETACH PARTITION` locks every partition; `ATTACH PARTITION` scans a table that has rows and no matching CHECK |
| `rewrites-table` | MEDIUM | A type change, a volatile default, or a stored generated column. The old type comes from the earlier migrations |
| `backfill-under-lock`, `backfill-whole-table`, `validated-too-early` | MEDIUM | All rows in one statement, or slow work while a strong lock is held |
| `truncate`, `explicit-lock`, `implicit-default`, `disables-foreign-keys`, `deleted-migration` | MEDIUM | Needs a decision |
| `no-lock-timeout`, `no-way-back`, `drops-data`, `hides-failed-index`, `drops-primary-key`, `type-change-unknown`, others | LOW | Hints |

Tables created in the same migration, or in the same branch, are exempt from the size rules. A finding says so when `CASCADE` would take views and foreign keys along. For the exact lock, the version limits, and the safe SQL of a rule, read [references/postgresql.md](references/postgresql.md) or [references/mysql.md](references/mysql.md).

## Act on the findings

1. Fix every HIGH finding before the migration is merged. After the merge it can only be corrected by another migration.
2. For each MEDIUM finding, find out how many rows the table has and how often it is written. Under roughly a second of work on a quiet table, leave it and write the reason above the statement: `-- apei-allow: lookup table, 200 rows`.
3. Never put the slow part and the strong lock into one transaction. Split the file.
4. Do not edit a merged migration to please this check.

## Plan a change in steps

Use this when the user wants a change designed, or when a finding says "in a later release". During a deploy the old and the new code run side by side, so each schema state has to work with both. A rename or a new type takes four releases:

| Release | Migration, before the code | Code |
|---|---|---|
| 1 Expand | Adds the new column, nullable | Writes both, reads the old one |
| then | A job fills old rows in batches, after the last old instance is gone | same |
| 2 Switch | Index, `NOT VALID` constraint, and in the next file `VALIDATE` | Reads the new one, writes both |
| 3 Stop | New column NOT NULL, old column nullable | Writes only the new one |
| 4 Contract | Drops the old column | No line names it |

Read [references/plan-a-change.md](references/plan-a-change.md) before you write such a plan: it has the questions to ask, the files with their locks for PostgreSQL and MySQL, and the variants for other changes. If the user can afford a maintenance window, say so: one blocking statement at night is often better than four releases.

## Traps

- **`lock_timeout` matters for instant changes too.** A 1 ms `ALTER TABLE` waits behind one long query, and everything after it waits behind the `ALTER`. Set `lock_timeout` to a few seconds and retry.
- **`CREATE INDEX CONCURRENTLY IF NOT EXISTS` hides a failed build.** After a failure an INVALID index stays, and the next run sees the name and reports success. [Drop it first](https://www.postgresql.org/docs/current/sql-createindex.html).
- **SQLAlchemy `default=` is not a database default.** Only `server_default=` reaches existing rows.
- **Django removes the database default after `AddField`.** Old code that still runs then inserts without the column and fails. Use `db_default` (Django 5.0) or a nullable column for the first release.
- **MySQL has no transactional DDL.** When statement 3 of 5 fails, the first two stay.
- **Drizzle's migrator runs all pending files in one transaction** ([source](https://github.com/drizzle-team/drizzle-orm/blob/main/drizzle-orm/src/pg-core/dialect.ts), read 23 December 2026), so one `CONCURRENTLY` cannot work there.
- `ADD COLUMN ... NOT NULL DEFAULT 'x'` is fast since PostgreSQL 11, and `NOT NULL ... NOT VALID` exists since 18. Older advice says otherwise.

## Measured

23 December 2026. Real commits that added migrations were replayed with `--base` on seven open-source projects (documenso, formbricks, umami, plane, hoppscotch, trigger.dev, rubygems.org): 112 commits gave 8 HIGH and 204 MEDIUM findings. I read the 8: five new NOT NULL columns without a default and three edited migrations, all really in the commit. MEDIUM is a question about size, so expect about two per migration in projects that do not split their changes, and none in one that does (rubygems.org: 0 in 25). Separately, 24 projects with about 11,250 migrations were read with `--all` without a crash, and a project for ClickHouse was refused as unknown. The rules were tuned on 20 of those projects.

24 December 2026, after the partition and CASCADE rules: `--all` on 18 public projects (1,577 migrations) gave 9 HIGH, all a new NOT NULL column without a default, and all true. The new rules gave 7 `attach-scans-partition` in one project and 12 `disables-foreign-keys` in another, each confirmed in the file. On the [labelled files of migrationpilot](https://github.com/mickelsamuel/migrationpilot/tree/main/bench/corpus), used only as an outside test: all 26 unsafe files get a finding (12 HIGH with `--large users,orders`, 8 MEDIUM, 6 LOW), and of 16 safe files 12 are quiet and 4 get MEDIUM `concurrently-with-others`, which is right only for a runner that sends the whole file as one message.

## Limits

- It cannot see table sizes, traffic, long-running queries, replicas, or triggers. A clean result is not a promise about time.
- Knex, Kysely, Sequelize, Laravel, Ecto, EF Core, Liquibase, and Go or Java migrations are listed as not checked (exit 2). SQL that a program builds at run time is listed too; `EXECUTE format('...')` is read when the table name stands in the text. An `update()` or `delete()` that SQLAlchemy builds is listed, not judged. In a `RunPython` function only whole-table `update()` and `delete()` calls are recognized.
- Whether code still uses a column is a text search. A name built at run time, another service, or a report is not found.
- For a second opinion on SQL files use [squawk](https://github.com/sbdchd/squawk); for Rails use [strong_migrations](https://github.com/ankane/strong_migrations), which also stops the migration when it runs.
- Do not use it for schema design or slow queries.

## Remember

> The file shows what a migration locks. Only the size and the traffic of the table show for how long, so ask for them.
