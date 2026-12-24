# MySQL (InnoDB): what each rule stands on

Read this when a finding is about MySQL or MariaDB. Checked against the MySQL 8.4 manual on 23 December
2026: [online DDL operations](https://dev.mysql.com/doc/refman/8.4/en/innodb-online-ddl-operations.html) and
[its limitations](https://dev.mysql.com/doc/refman/8.4/en/innodb-online-ddl-limitations.html). MariaDB differs in details that this script does not know.

| Change | Writes allowed | Table copied or rebuilt |
|---|---|---|
| Secondary index, also unique | yes | no |
| `SPATIAL` index | no | no |
| `FULLTEXT` index | no | rebuilt for the first one, unless the table has a column `FTS_DOC_ID`; no for later ones |
| Add or drop a column | yes (not for `AUTO_INCREMENT`) | no with `ALGORITHM=INSTANT` |
| Rename a column, same type | yes | no |
| Change the data type | **no** | copied |
| Longer `VARCHAR`, same number of length bytes | yes | no |
| `VARCHAR` that grows past 255 bytes, or gets shorter | **no** | copied |
| `NULL` to `NOT NULL` | yes | rebuilt |
| Append a value at the end of an `ENUM` | yes | no |
| Insert or remove an `ENUM` value elsewhere | **no** | copied |
| Add a foreign key, `foreign_key_checks = 1` | **no** | copied |
| Add a foreign key, `foreign_key_checks = 0` | yes | no, and old rows are not checked |
| `CONVERT TO CHARACTER SET` | **no** | rebuilt when the encoding differs |
| Add a `STORED` generated column | **no** | copied |

## Working rules

1. Write the algorithm you expect into the statement: `ALTER TABLE t ADD COLUMN c INT, ALGORITHM=INSTANT;` or
   `..., ALGORITHM=INPLACE, LOCK=NONE;`. MySQL then refuses instead of silently copying the table.
2. DDL [commits before and after itself](https://dev.mysql.com/doc/refman/8.4/en/implicit-commit.html). `START TRANSACTION` around a migration does not make it
   atomic: when statement 3 of 5 fails, 1 and 2 stay. One schema change per migration.
3. Every online change still needs a short exclusive metadata lock at the end. One idle transaction that
   touched the table blocks it, and all later queries queue behind it. Set `lock_wait_timeout` for the session.
4. Replicas replay the change after the source has finished, so a one-hour rebuild can mean an hour of lag.
5. `ADD COLUMN c INT NOT NULL` without a default fills old rows with the type's
   [implicit default](https://dev.mysql.com/doc/refman/8.4/en/data-type-defaults.html), 0 or an empty string. PostgreSQL would refuse; MySQL does not tell you.
6. For copies on big tables use gh-ost or pt-online-schema-change.
