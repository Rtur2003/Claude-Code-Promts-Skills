---
name: pipeline-check
description: Checks dbt projects, Airflow, Dagster, and Prefect code, and SQL files for wrong numbers without an error, such as joins that lose or double rows, inserts that repeat on a retry, moving dates, incremental models without a key, and missing key tests. Use when a dashboard total is off, or a DAG or model changes.
argument-hint: "[path] [--base main] [--dialect postgres]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_pipelines.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_pipelines.py" *)
---

# Pipeline check

A pipeline is judged by its color, and the worst mistakes are green: a join that counts revenue twice, a retry that loads a day again, a WHERE that turns a LEFT JOIN into an INNER JOIN. This script reads the DAG files, the models, and the tests that the project already has, and puts them together. For example, it uses your own `unique` and `relationships` tests to prove that a sum is taken after a one-to-many join.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_pipelines.py"                          # the project: Python pipelines and dbt
python3 "${CLAUDE_SKILL_DIR}/scripts/check_pipelines.py" --base main              # only what this branch changed; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/check_pipelines.py" models/marts/fct_x.sql   # one model, read with the project around it
python3 "${CLAUDE_SKILL_DIR}/scripts/check_pipelines.py" report.sql --dialect postgres                 # any SELECT, also an analysis or a test in a dbt project
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something was not checked. dbt and Airflow do not have to be installed, and no database is asked.

## In SQL and dbt

| Rule | Severity | Meaning |
|---|---|---|
| `sum-counts-twice` | HIGH | `SUM` or `AVG` over the one side after a one-to-many join, proven by the tests of the project |
| `incremental-doubles` | HIGH | Incremental, no `unique_key`, no `is_incremental()` filter: each run adds all rows again |
| `table-instead-of-ref` | HIGH | A model of this project is written as a table name |
| `whole-number-division` | HIGH when the database is known, else LOW | `count(a) / count(*)` is 0 in PostgreSQL, Redshift, Trino, and SQL Server |
| `left-join-undone` | MEDIUM | `WHERE b.state = 'x'` after `LEFT JOIN b` |
| `not-in-with-null` | MEDIUM | One empty value in the subquery, and the result is empty |
| `between-on-time` | MEDIUM | A time `BETWEEN` two dates loses the last day after midnight |
| `incremental-without-key`, `table-instead-of-source` | MEDIUM | Rows can repeat; the lineage has a hole |
| `no-key-test` | MEDIUM for final models, else LOW | Nothing would notice a join that multiplies rows |
| `key-may-be-null`, `source-without-freshness`, `star-in-final-model`, `incremental-reads-all` | LOW | Hints, one line for the project |

## In Python

| Rule | Severity | Meaning |
|---|---|---|
| `call-while-parsing` | HIGH | A request or query outside of a task runs whenever the file is parsed |
| `moving-start-date` | HIGH for `now()`, MEDIUM for `days_ago` and others | The start moves with every parse |
| `append-on-rerun` | MEDIUM | INSERT or append without a delete, merge, or overwrite |
| `now-in-task` | MEDIUM | The clock decides which data is read or where it is written |
| `hidden-failure` | MEDIUM | The task catches every error and stays green |
| `variable-while-parsing`, `same-dag-id` | MEDIUM | Load on the metadata database; one of two DAGs is not shown |
| `catchup-not-decided`, `no-retries` | LOW | Defaults that differ between versions, or that fail on one timeout |

## Act on it

1. **Measure before you repair.** For `sum-counts-twice`, `left-join-undone`, and `incremental-doubles`, give the user a query that shows the size of the error: rows and sum before and after the join, or rows per key. Somebody has to know which reports were wrong, and since when.
2. Add the test that would have caught it in the same change: `unique` and `not_null` on the key of the result.
3. **Repeatable first, retries second.** `retries` on a task that appends turns one failure into double rows. Fix `append-on-rerun` before you follow `no-retries`.
4. An incremental model that was wrong stays wrong after the fix. It needs `dbt run --full-refresh` for that model and what depends on it. That can cost money and time, and it deletes history that the source no longer has, so ask first.
5. Accept a finding in place: `-- apei-allow: reason` or `# apei-allow: reason`.

## Traps

- **`unique` in dbt ignores NULL.** A key without `not_null` can be empty in any number of rows and pass.
- Without a `unique_key`, [most adapters only append](https://docs.getdbt.com/docs/build/incremental-models). With one, empty values in it still give duplicates.
- **Airflow 3 changed two defaults**: `catchup` is now False, and a plain cron string starts a run at its time and not at the end of an interval ([release notes](https://airflow.apache.org/docs/apache-airflow/stable/release_notes.html)). `{{ ds }}` can then mean another day than before. Set both on purpose before an upgrade.
- Airflow [advises against](https://airflow.apache.org/docs/apache-airflow/3.1.4/faq.html) `datetime.now()` as a start date. `now()` inside a task is a trap as well: a retry after midnight takes another day.
- `COUNT(DISTINCT id)` hides a fan-out in the count while the sum next to it is still wrong. `SELECT DISTINCT` on top hides it for a while.
- `COUNT(b.id)` after a LEFT JOIN counts matches, `COUNT(*)` counts one for a customer without any.
- Late rows: a filter on the event time misses what arrives tomorrow for yesterday. Filter on the load time, or go back a few days and merge.

## When not to use it

For SQL style use sqlfluff. To run the tests, compile, or see the columns use dbt itself (`dbt build`). [dbt-project-evaluator](https://github.com/dbt-labs/dbt-project-evaluator) checks more of the project's structure and needs a warehouse. `ruff` with the `AIR` rules finds what Airflow 3 removed. For table changes use `migration-check` in apei-backend.

## Limits

- Jinja is read, not run: `ref`, `source`, `config`, and `is_incremental` are understood. When a macro builds the SQL or the filter, the rules stay silent.
- `sum-counts-twice` needs a `unique` test on both models and a `relationships` test between them. Without those tests it says nothing, which is not a pass. That is one more reason to add them.
- In a project, only dbt models are read. SQL files outside of a dbt project are counted in a note; name one to check it. A model that is switched off, or whose SQL comes from a macro, is reported as not checked.
- Python is followed inside one file. A request inside an imported helper is not seen.
- SQL is read for PostgreSQL, MySQL, BigQuery, Snowflake, Redshift, Databricks, Trino, and DuckDB. Scripts with procedures are not.

## Measured

24 December 2026. Five public projects not used for tuning (317 DAG files, assets, and models): 1 HIGH, which is right (`start_date` is `datetime.now()`), and 44 MEDIUM. In the round before, eight other projects gave 2 HIGH, both too severe: a start date of "yesterday at midnight" also moves, but it does run. That case is MEDIUM now. Among the 7,481 models of one large public project: 1 HIGH, right. After the changes of the second round, 13 public projects (1,552 files and models) gave the same findings as before: 1 HIGH, 31 MEDIUM.

## Remember

> Green means that it ran. Whether the rows are right is what the tests on the keys have to say.
