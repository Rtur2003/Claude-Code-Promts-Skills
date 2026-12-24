"""Tests for plugins/apei-backend/skills/migration-check. No network, no database."""

import contextlib
import importlib.util
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write  # noqa: E402

SKILLS = Path(__file__).resolve().parent.parent / "plugins" / "apei-backend" / "skills"
SHARED = ("apei_report", "apei_yaml")


def load(skill, script):
    """The other test files of apei-backend use this too. Imports a script by path. Its helper modules come from its own folder, not from another skill."""
    folder = SKILLS / skill / "scripts"
    for path in folder.glob("*.py"):
        if path.stem not in SHARED:
            sys.modules.pop(path.stem, None)
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location(f"{skill.replace('-', '_')}_{script}", folder / f"{script}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        while str(folder) in sys.path:
            sys.path.remove(str(folder))


@contextlib.contextmanager
def inside(folder):
    before = Path.cwd()
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(before)


tool = load("migration-check", "check_migrations")
sqlread = sys.modules["sqlread"]
ROOT = "db/migrations"


class Base(TempCase):
    def check(self, *args, strict=False):
        with inside(self.root):
            return call_main(tool, *args, *(["--strict"] if strict else []))

    def sql(self, text, *args, name="002_change.sql", before="", dialect="postgres"):
        write(self.root, {f"{ROOT}/001_init.sql": before or "CREATE TABLE users (id bigint PRIMARY KEY, name varchar(50), age integer);", f"{ROOT}/{name}": text})
        return self.check(f"{ROOT}/{name}", "--dialect", dialect, *args)

    def rules(self, output):
        return [line.split("[")[1].split("]")[0] for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW"))]

    def has(self, output, severity, rule):
        self.assertTrue(any(line.startswith(severity) and f"[{rule}]" in line for line in output.splitlines()), f"no {severity} {rule} in:\n{output}")

    def quiet(self, output, rule):
        self.assertNotIn(f"[{rule}]", output)


class Tokenizer(unittest.TestCase):
    def texts(self, sql, mysql=False):
        return [s.text() for s in sqlread.statements(sql, mysql)]

    def test_strings_quotes_and_comments_hide_semicolons(self):
        sql = "SELECT 'a;''b' /* x; /* nested; */ */ -- y;\n, $tag$ ; $$ ; $tag$, \"q;\"\"r\", E'c\\';d'; SELECT 2"
        self.assertEqual(len(self.texts(sql)), 2)
        self.assertEqual(self.texts("SELECT 'it\\'; SELECT 2"), ["SELECT 'it\\'", "SELECT 2"])          # standard strings have no escapes
        self.assertEqual(len(self.texts("SELECT 'it\\'; # no\n', `a;b`; SELECT 2 # c", True)), 2)

    def test_routines_and_delimiters(self):
        body = "CREATE FUNCTION f() RETURNS int LANGUAGE sql BEGIN ATOMIC SELECT 1; SELECT CASE WHEN true THEN 1 END; END; SELECT 3"
        self.assertEqual(len(self.texts(body)), 2)
        trigger = "DELIMITER $$\nCREATE TRIGGER t BEFORE INSERT ON a FOR EACH ROW BEGIN SET @x = 1; END$$\nDELIMITER ;\nDROP TABLE b;"
        self.assertEqual(len(self.texts(trigger, True)), 2)
        plain = "CREATE TRIGGER t BEFORE INSERT ON a FOR EACH ROW BEGIN IF x THEN SET y = 1; END IF; END; DROP TABLE b"
        self.assertEqual(len(self.texts(plain, True)), 2)

    def test_unfinished_input_is_an_error_with_a_line(self):
        for sql in ("SELECT 1;\nSELECT 'x", "SELECT 1;\n$$ x", "SELECT 1;\n/* x"):
            with self.assertRaises(sqlread.SqlError) as caught:
                sqlread.statements(sql)
            self.assertEqual(caught.exception.line, 2)

    def test_line_numbers(self):
        self.assertEqual([s.line for s in sqlread.statements("SELECT '\n\n';\n/*\n*/ SELECT 2")], [1, 5])


class PostgresRules(Base):
    def test_index(self):
        code, output = self.sql("CREATE INDEX i ON users (name);")
        self.has(output, "MEDIUM", "index-blocks-writes")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.sql("CREATE INDEX i ON users (name);", "--large", "users")[0], 1)
        for harmless in ("CREATE INDEX CONCURRENTLY i ON users (name);", "CREATE TABLE t (id int);\nCREATE INDEX i ON public.t (id);", "CREATE INDEX i ON ONLY users (name);",
                         "-- CREATE INDEX i ON users (name);\nSELECT 'CREATE INDEX i ON users (name);';"):
            self.quiet(self.sql(harmless)[1], "index-blocks-writes")

    def test_concurrently_and_transactions(self):
        index = "CREATE INDEX CONCURRENTLY i ON users (name);"
        self.has(self.sql(f"BEGIN;\n{index}\nCOMMIT;")[1], "HIGH", "concurrently-in-transaction")
        self.has(self.sql(f"-- +goose Up\n{index}\n-- +goose Down\nDROP INDEX i;")[1], "HIGH", "concurrently-in-transaction")
        self.has(self.sql(f"{index}\nALTER TABLE users DROP COLUMN age;")[1], "MEDIUM", "concurrently-with-others")
        for harmless in (index, f"-- +goose NO TRANSACTION\n-- +goose Up\n{index}\n-- +goose Down\nDROP INDEX i;", f"SET lock_timeout = '5s';\n{index}",
                         f"-- migrate:up transaction:false\n{index}\n-- migrate:down\nDROP INDEX i;"):
            output = self.sql(harmless)[1]
            self.assertNotIn("concurrently-", output)

    def test_partitioned_table(self):
        before = "CREATE TABLE logs (id int, at date) PARTITION BY RANGE (at);"
        self.has(self.sql("CREATE INDEX CONCURRENTLY i ON logs (id);", before=before)[1], "HIGH", "concurrently-on-partitioned")
        self.has(self.sql("CREATE INDEX i ON logs (id);", before=before)[1], "MEDIUM", "index-blocks-writes")
        self.assertEqual(self.rules(self.sql("CREATE INDEX i ON ONLY logs (id);", before=before)[1]), ["no-lock-timeout"])

    def test_detach_partition_locks_every_partition(self):
        before = "CREATE TABLE logs (id int, at date) PARTITION BY RANGE (at);\nCREATE TABLE logs_1 PARTITION OF logs FOR VALUES FROM ('2025-01-01') TO ('2025-02-01');"
        detach = "ALTER TABLE logs DETACH PARTITION logs_1"
        code, output = self.sql(f"{detach};", before=before)
        self.has(output, "MEDIUM", "detach-blocks-table")
        self.has(output, "LOW", "no-lock-timeout")
        self.assertEqual(self.sql(f"{detach};", "--large", "logs", before=before)[0], 1)
        for harmless in (f"{detach} CONCURRENTLY;", f"{detach} FINALIZE;"):
            self.assertEqual(self.rules(self.sql(harmless, before=before)[1]), [])
        self.has(self.sql(f"BEGIN;\n{detach} CONCURRENTLY;\nCOMMIT;", before=before)[1], "HIGH", "concurrently-in-transaction")
        fallback = before + "\nCREATE TABLE logs_rest PARTITION OF logs DEFAULT;"
        self.has(self.sql(f"{detach} CONCURRENTLY;", before=fallback)[1], "HIGH", "concurrently-on-partitioned")
        self.quiet(self.sql(f"{detach} CONCURRENTLY;", before=fallback + "\nDROP TABLE logs_rest;")[1], "concurrently-on-partitioned")

    def test_attach_partition_scans_a_table_with_rows(self):
        before = "CREATE TABLE logs (id int, at date) PARTITION BY RANGE (at);\nCREATE TABLE old (id int, at date);"
        attach = "ALTER TABLE logs ATTACH PARTITION {} FOR VALUES FROM ('2025-01-01') TO ('2025-02-01');"
        proof = "\nALTER TABLE old ADD CONSTRAINT c CHECK (at IS NOT NULL AND at >= '2025-01-01' AND at < '2025-02-01')"
        self.has(self.sql(attach.format("old"), before=before)[1], "MEDIUM", "attach-scans-partition")
        self.assertEqual(self.sql(attach.format("old"), "--large", "old", before=before)[0], 1)
        self.has(self.sql(attach.format("old"), before=before + proof + " NOT VALID;")[1], "MEDIUM", "attach-scans-partition")
        for proven in (proof + ";", proof + " NOT VALID;\nALTER TABLE old VALIDATE CONSTRAINT c;"):
            self.quiet(self.sql(attach.format("old"), before=before + proven)[1], "attach-scans-partition")
        fresh = "CREATE TABLE new (LIKE logs);\n" + attach.format("new")
        self.quiet(self.sql(fresh, before=before)[1], "attach-scans-partition")
        self.quiet(self.sql("ALTER INDEX i ATTACH PARTITION j;", before=before)[1], "attach-scans-partition")
        output = self.sql(fresh, before=before + "\nCREATE TABLE logs_rest PARTITION OF logs DEFAULT;")[1]
        self.has(output, "MEDIUM", "attach-scans-partition")
        self.assertIn("default partition logs_rest", output)
        renamed = "ALTER TABLE old RENAME TO old_rows;\nCREATE TABLE old (LIKE old_rows) PARTITION BY RANGE (at);\nDO $$ BEGIN EXECUTE format('ALTER TABLE old ATTACH PARTITION old_rows FOR VALUES FROM (MINVALUE) TO (%L)', now()); END $$;"
        output = self.sql(renamed, before=before)[1]
        self.has(output, "MEDIUM", "attach-scans-partition")
        self.assertNotIn("NOT CHECKED", output)

    def test_only_a_table_that_did_not_exist_counts_as_new(self):
        index = "CREATE INDEX i ON {} (name);"
        for sql in ("ALTER TABLE users RENAME TO users_old;\nCREATE TABLE users (id int);\n" + index.format("users_old"), "CREATE TABLE IF NOT EXISTS users (id int);\n" + index.format("users")):
            self.has(self.sql(sql)[1], "MEDIUM", "index-blocks-writes")
        for sql in ("ALTER TABLE users RENAME TO users_old;\nCREATE TABLE users (id int);\n" + index.format("users"), "CREATE TABLE t (id int);\nALTER TABLE t RENAME TO u;\n" + index.format("u")):
            self.quiet(self.sql(sql)[1], "index-blocks-writes")

    def test_execute_in_a_do_block(self):
        self.has(self.sql("DO $$ BEGIN EXECUTE 'CREATE INDEX i ON users (name)'; END $$;")[1], "MEDIUM", "index-blocks-writes")
        for unknown in ("format('CREATE INDEX i ON %I (name)', t)", "'CREATE INDEX i ON ' || t", "statement"):
            code, output = self.sql(f"DO $$ BEGIN EXECUTE {unknown}; END $$;")
            self.assertEqual(code, 2, output)
            self.quiet(output, "index-blocks-writes")

    def test_cascade_is_named(self):
        for sql, words in (("DROP TABLE users CASCADE;", "every foreign key that points to it"), ("ALTER TABLE users DROP COLUMN age CASCADE;", "every view and foreign key"), ("TRUNCATE users CASCADE;", "empties every table with a foreign key to users")):
            self.assertIn(words, self.sql(sql)[1])
            self.assertNotIn("CASCADE", self.sql(sql.replace(" CASCADE", ""))[1])

    def test_foreign_keys_switched_off_and_primary_key_gone(self):
        self.has(self.sql("ALTER TABLE users DISABLE TRIGGER ALL;")[1], "MEDIUM", "disables-foreign-keys")
        self.quiet(self.sql("ALTER TABLE users DISABLE TRIGGER USER;")[1], "disables-foreign-keys")
        self.has(self.sql("ALTER TABLE users DROP CONSTRAINT users_pkey;")[1], "LOW", "drops-primary-key")
        for harmless in ("ALTER TABLE users DROP CONSTRAINT users_pkey, ADD PRIMARY KEY (id, name);", "ALTER TABLE users DROP CONSTRAINT users_name_key;"):
            self.quiet(self.sql(harmless)[1], "drops-primary-key")

    def test_failed_concurrent_build_that_a_retry_hides(self):
        build = "CREATE INDEX CONCURRENTLY IF NOT EXISTS i ON users (name);"
        self.has(self.sql(build)[1], "LOW", "hides-failed-index")
        for harmless in ("DROP INDEX CONCURRENTLY IF EXISTS i;\n" + build, "CREATE INDEX CONCURRENTLY i ON users (name);", "CREATE INDEX IF NOT EXISTS i ON users (name);"):
            self.quiet(self.sql(harmless)[1], "hides-failed-index")

    def test_prisma_sends_the_whole_file_as_one_message(self):
        index = "CREATE INDEX CONCURRENTLY i ON users (name);"
        for text, found in ((f"SET lock_timeout = '5s';\n{index}", True), (index, False)):
            write(self.root, {"prisma/migrations/2_x/migration.sql": text})
            output = self.check("prisma/migrations/2_x/migration.sql", "--dialect", "postgres")[1]
            self.assertEqual("[concurrently-with-others]" in output, found, output)

    def test_large_is_not_asked_for_twice(self):
        output = self.sql("ALTER TABLE users ADD CONSTRAINT u UNIQUE (name);")[1]
        self.assertEqual(output.count("--large"), 1, output)
        output = self.sql("ALTER TABLE users ADD CONSTRAINT u UNIQUE (name);", "--large", "users")[1]
        self.assertIn("You named this table", output)
        self.assertNotIn("Name big or busy tables", output)

    def test_not_null_column(self):
        code, output = self.sql("ALTER TABLE users ADD COLUMN email text NOT NULL;")
        self.has(output, "HIGH", "not-null-without-default")
        self.assertEqual(code, 1)
        for harmless in ("ALTER TABLE users ADD COLUMN email text NOT NULL DEFAULT '';", "ALTER TABLE users ADD COLUMN email text;", "ALTER TABLE users ADD n int GENERATED ALWAYS AS (age) VIRTUAL NOT NULL;",
                         "TRUNCATE users;\nALTER TABLE users ADD COLUMN email text NOT NULL;"):
            self.quiet(self.sql(harmless)[1], "not-null-without-default")

    def test_defaults_that_rewrite(self):
        for sql in ("ADD COLUMN k uuid DEFAULT gen_random_uuid()", "ADD COLUMN n bigserial", "ADD n int GENERATED ALWAYS AS (age * 2) STORED", "ADD n bigint GENERATED BY DEFAULT AS IDENTITY"):
            self.has(self.sql(f"ALTER TABLE users {sql};")[1], "MEDIUM", "rewrites-table")
        for sql in ("ADD COLUMN t timestamptz NOT NULL DEFAULT now()", "ADD COLUMN a jsonb DEFAULT '{}'::jsonb", "ADD COLUMN n numeric(4,2) DEFAULT 0.5"):
            self.assertEqual(self.rules(self.sql(f"SET lock_timeout='2s';\nALTER TABLE users {sql};")[1]), [])
        self.has(self.sql("ALTER TABLE users ADD c text DEFAULT my_code();")[1], "LOW", "default-function")

    def test_type_changes_use_the_old_type(self):
        self.has(self.sql("ALTER TABLE users ALTER COLUMN age TYPE bigint;")[1], "MEDIUM", "rewrites-table")
        self.has(self.sql("ALTER TABLE users ALTER name TYPE varchar(20);")[1], "MEDIUM", "rewrites-table")
        for new in ("varchar(100)", "text", "character varying"):
            self.quiet(self.sql(f"ALTER TABLE users ALTER COLUMN name SET DATA TYPE {new};")[1], "rewrites-table")
        self.has(self.sql("ALTER TABLE other ALTER COLUMN c TYPE bigint;")[1], "LOW", "type-change-unknown")

    def test_one_statement_is_one_finding(self):
        output = self.sql("ALTER TABLE users ALTER age TYPE bigint, ALTER id TYPE numeric(20);")[1]
        self.assertEqual(self.rules(output).count("rewrites-table"), 1)
        self.assertIn("and 1 more column(s)", output)

    def test_constraints(self):
        for sql in ("ADD CONSTRAINT f FOREIGN KEY (age) REFERENCES ages (id)", "ADD CONSTRAINT c CHECK (age > 0)", "ADD CHECK (age > 0)"):
            self.has(self.sql(f"ALTER TABLE users {sql};")[1], "MEDIUM", "constraint-scans-table")
            self.quiet(self.sql(f"ALTER TABLE users {sql} NOT VALID;")[1], "constraint-scans-table")
        self.quiet(self.sql("ALTER TABLE users ADD COLUMN a int REFERENCES ages (id);")[1], "constraint-scans-table")  # no default: validation is skipped
        self.has(self.sql("ALTER TABLE users ADD CONSTRAINT u UNIQUE (name);")[1], "MEDIUM", "unique-builds-index")
        self.quiet(self.sql("ALTER TABLE users ADD CONSTRAINT u UNIQUE USING INDEX u_idx;")[1], "unique-builds-index")
        together = "BEGIN; ALTER TABLE users ADD CONSTRAINT c CHECK (age > 0) NOT VALID; ALTER TABLE users VALIDATE CONSTRAINT c; COMMIT;"
        self.has(self.sql(together)[1], "MEDIUM", "validated-too-early")
        self.quiet(self.sql(together.replace("; ALTER TABLE users V", "; COMMIT; ALTER TABLE users V"))[1], "validated-too-early")

    def test_set_not_null_after_a_validated_check(self):
        change = "ALTER TABLE users ALTER COLUMN age SET NOT NULL;"
        self.has(self.sql(change)[1], "MEDIUM", "not-null-scans-table")
        before = "CREATE TABLE users (id int, age int);\nALTER TABLE users ADD CONSTRAINT c CHECK (age IS NOT NULL) NOT VALID;"
        self.has(self.sql(change, before=before)[1], "MEDIUM", "not-null-scans-table")
        self.quiet(self.sql(change, before=before + "\nALTER TABLE users VALIDATE CONSTRAINT c;")[1], "not-null-scans-table")

    def test_backfill(self):
        self.has(self.sql("ALTER TABLE users ADD a int;\nUPDATE users SET a = 1 WHERE a IS NULL;")[1], "MEDIUM", "backfill-under-lock")
        self.has(self.sql("UPDATE users SET age = 1;")[1], "MEDIUM", "backfill-whole-table")
        self.has(self.sql("WITH x AS (SELECT 1) DELETE FROM users;")[1], "MEDIUM", "backfill-whole-table")
        for harmless in ("UPDATE users SET age = 1 WHERE id = 5;", "CREATE TABLE t (a int); UPDATE t SET a = 1;"):
            self.assertNotIn("backfill", self.sql(harmless)[1])

    def test_enum_value_used_in_the_same_transaction(self):
        before = "CREATE TYPE mood AS ENUM ('ok'); CREATE TABLE users (id int, m mood);"
        use = "ALTER TYPE mood ADD VALUE 'sad';\n{}UPDATE users SET m = 'sad' WHERE id = 1;"
        self.has(self.sql("BEGIN;\n" + use.format("") + "\nCOMMIT;", before=before)[1], "HIGH", "enum-value-used-early")
        self.quiet(self.sql("BEGIN;\n" + use.format("COMMIT;\n"), before=before)[1], "enum-value-used-early")
        self.quiet(self.sql("ALTER TYPE mood ADD VALUE 'sad';", before=before)[1], "enum-value-used-early")

    def test_do_blocks_are_read_and_function_bodies_are_not(self):
        self.has(self.sql("DO $$ BEGIN\n ALTER TABLE users ADD CONSTRAINT f FOREIGN KEY (age) REFERENCES a (id);\nEXCEPTION WHEN duplicate_object THEN null; END $$;")[1], "MEDIUM", "constraint-scans-table")
        self.assertEqual(self.rules(self.sql("CREATE FUNCTION f() RETURNS void AS $$ BEGIN UPDATE users SET age = 1; DROP TABLE users; END $$ LANGUAGE plpgsql;")[1]), [])

    def test_lock_timeout(self):
        self.has(self.sql("ALTER TABLE users ADD a int;")[1], "LOW", "no-lock-timeout")
        self.quiet(self.sql("SET LOCAL lock_timeout = '5s';\nALTER TABLE users ADD a int;")[1], "no-lock-timeout")
        write(self.root, {"config/database.yml": "production:\n  adapter: postgresql\n  variables:\n    lock_timeout: 5s\n"})
        self.quiet(self.sql("ALTER TABLE users ADD a int;")[1], "no-lock-timeout")

    def test_allow_marker_needs_a_reason(self):
        output = self.sql("-- apei-allow: the table has 40 rows\nCREATE INDEX i ON users (name);")[1]
        self.assertIn("ALLOWED", output)
        self.quiet(output.split("ALLOWED")[0], "index-blocks-writes")


class MysqlRules(Base):
    def my(self, sql):
        return self.sql(sql, dialect="mysql", before="CREATE TABLE `users` (`id` int, `name` varchar(50), `kind` ENUM('a','b')) ENGINE=InnoDB;")[1]

    def test_rules(self):
        self.has(self.my("ALTER TABLE `users` MODIFY `name` TEXT;"), "MEDIUM", "rewrites-table")
        self.has(self.my("ALTER TABLE users MODIFY COLUMN name VARCHAR(300);"), "MEDIUM", "rewrites-table")
        self.has(self.my("ALTER TABLE users MODIFY kind ENUM('b','a');"), "MEDIUM", "rewrites-table")
        self.has(self.my("ALTER TABLE users ADD CONSTRAINT f FOREIGN KEY (id) REFERENCES o (id);"), "MEDIUM", "constraint-scans-table")
        self.has(self.my("ALTER TABLE users ADD FULLTEXT KEY ft (name);"), "MEDIUM", "index-blocks-writes")
        self.has(self.my("ALTER TABLE users ADD (age INT NOT NULL);"), "MEDIUM", "implicit-default")
        self.has(self.my("ALTER TABLE users CHANGE name full_name VARCHAR(50);"), "MEDIUM", "renames-in-place")

    def test_online_changes_stay_quiet(self):
        for sql in ("CREATE INDEX i ON users (name);", "ALTER TABLE users ADD INDEX i (name);", "ALTER TABLE users MODIFY name VARCHAR(60);", "ALTER TABLE users MODIFY kind ENUM('a','b','c');",
                    "SET foreign_key_checks = 0; ALTER TABLE users ADD CONSTRAINT f FOREIGN KEY (id) REFERENCES o (id);", "ALTER TABLE users ADD age INT NOT NULL DEFAULT 0;"):
            self.assertEqual(self.rules(self.my(sql)), [], sql)


class Frameworks(Base):
    def one(self, name, text, *more, **files):
        write(self.root, {name: text, **files})
        return self.check(name, "--dialect", "postgres", *more)[1]

    def test_django(self):
        first = ("from django.db import migrations, models\n\nclass Migration(migrations.Migration):\n    operations = [migrations.CreateModel(name='Order', fields=["
                 "('id', models.AutoField(primary_key=True)), ('note', models.CharField(max_length=10, null=True))])]\n")
        head = "from django.db import migrations, models\nfrom django.contrib.postgres.operations import AddIndexConcurrently\n\ndef fill(apps, schema_editor):\n    Order = apps.get_model('shop', 'Order')\n    Order.objects.update(note='')\n\n"
        def migration(operations, extra=""):
            return self.one("shop/migrations/0002_x.py", f"{head}class Migration(migrations.Migration):\n    {extra}\n    operations = [{operations}]\n", **{"shop/migrations/0001_initial.py": first})
        self.has(migration("migrations.AddField('order', 'user', models.ForeignKey('auth.User', null=True, on_delete=models.CASCADE))"), "MEDIUM", "index-blocks-writes")
        self.has(migration("migrations.AddField('order', 'n', models.IntegerField())"), "HIGH", "not-null-without-default")
        self.quiet(migration("migrations.AddField('order', 'n', models.IntegerField())", "replaces = [('shop', '0001_initial')]"), "not-null-without-default")
        for harmless in ("models.CharField(max_length=9, blank=True)", "models.DateTimeField(auto_now=True)", "models.ForeignKey('x.Y', null=True, on_delete=models.CASCADE)"):
            self.quiet(migration(f"migrations.AddField('order', 'n', {harmless})"), "not-null-without-default")
        self.has(migration("AddIndexConcurrently('order', models.Index(fields=['note'], name='n'))"), "HIGH", "concurrently-in-transaction")
        self.quiet(migration("AddIndexConcurrently('order', models.Index(fields=['note'], name='n'))", "atomic = False"), "concurrently-in-transaction")
        self.has(migration("migrations.AlterField('order', 'note', models.CharField(max_length=10))"), "MEDIUM", "not-null-scans-table")
        self.has(migration("migrations.AlterField('order', 'note', models.IntegerField(null=True))"), "MEDIUM", "rewrites-table")
        self.assertEqual([r for r in self.rules(migration("migrations.AlterField('order', 'note', models.CharField(max_length=40, null=True, help_text='x'))")) if r != "no-lock-timeout"], [])
        output = migration("migrations.RunPython(fill)")
        self.has(output, "MEDIUM", "backfill-whole-table")
        self.has(output, "LOW", "no-way-back")
        self.assertIn("NOT CHECKED", output)
        self.quiet(migration("migrations.RunPython(fill, migrations.RunPython.noop)"), "no-way-back")
        self.has(migration("migrations.RunSQL('ALTER TABLE shop_order ADD COLUMN z int NOT NULL', 'SELECT 1')"), "HIGH", "not-null-without-default")

    def test_alembic(self):
        head = "import sqlalchemy as sa\nfrom alembic import op\nrevision = 'b'\ndown_revision = 'a'\n\ndef upgrade():\n"
        def migration(body, down="    op.drop_column('users', 'x')"):
            return self.one("app/versions/b_x.py", head + "".join(f"    {line}\n" for line in body.split("\n")) + f"\ndef downgrade():\n{down}\n")
        self.has(migration("op.add_column('users', sa.Column('email', sa.String(80), nullable=False))"), "HIGH", "not-null-without-default")
        self.quiet(migration("op.add_column('users', sa.Column('note', sa.Text(), nullable=False, server_default=''))"), "not-null-without-default")
        self.has(migration("op.add_column('users', sa.Column('note', sa.Text(), nullable=False, default=''))"), "HIGH", "not-null-without-default")
        self.quiet(migration("op.add_column('users', sa.Column('on', sa.Boolean(), nullable=False, server_default=sa.text('false')))"), "not-null-without-default")
        self.has(migration("op.create_index('i', 'users', ['x'], postgresql_concurrently=True)"), "HIGH", "concurrently-in-transaction")
        self.assertNotIn("concurrently-", migration("with op.get_context().autocommit_block():\n    op.create_index('i', 'users', ['x'], postgresql_concurrently=True)"))
        self.has(migration("with op.batch_alter_table('users') as b:\n    b.alter_column('x', existing_type=sa.Integer(), type_=sa.BigInteger())"), "MEDIUM", "rewrites-table")
        self.has(migration("op.create_foreign_key('f', 'users', 'orgs', ['o'], ['id'])", "    pass"), "LOW", "no-way-back")
        self.quiet(migration("op.create_foreign_key('f', 'users', 'orgs', ['o'], ['id'], postgresql_not_valid=True)"), "constraint-scans-table")
        self.has(migration("op.execute('UPDATE users SET x = 1')"), "MEDIUM", "backfill-whole-table")
        self.assertIn("NOT CHECKED", migration("op.execute(QUERY)"))

    def test_rails(self):
        def migration(body, extra=""):
            return self.one("db/migrate/20260101000000_x.rb", f"class X < ActiveRecord::Migration[8.0]\n  {extra}\n  def change\n    {body}\n  end\nend\n")
        self.has(migration("add_index :users, :email"), "MEDIUM", "index-blocks-writes")
        self.has(migration("add_index :users, :email, algorithm: :concurrently"), "HIGH", "concurrently-in-transaction")
        self.assertEqual(self.rules(migration("add_index :users, :email, algorithm: :concurrently", "disable_ddl_transaction!")), [])
        self.has(migration("add_reference :users, :team,\n      foreign_key: true"), "MEDIUM", "index-blocks-writes")
        self.has(migration("add_column :users, :age, :integer, null: false # default: 0"), "HIGH", "not-null-without-default")
        self.quiet(migration("add_column :users, :age, :integer, null: false, default: 0"), "not-null-without-default")
        self.has(migration("change_column_null :users, :age, false"), "MEDIUM", "not-null-scans-table")
        self.quiet(migration("add_foreign_key :users, :teams, validate: false"), "constraint-scans-table")
        self.quiet(migration("create_table :users do |t|\n      t.string :email, null: false\n      t.index :email\n    end\n    add_index :users, :email"), "index-blocks-writes")
        output = migration("execute <<~SQL\n      ALTER TABLE users ADD COLUMN z int NOT NULL\n    SQL")
        self.has(output, "HIGH", "not-null-without-default")
        self.has(output, "LOW", "no-way-back")
        only_down = "class X < ActiveRecord::Migration[8.0]\n  def up\n    add_column :users, :a, :integer\n  end\n  def down\n    drop_table :users\n    add_index :users, :a\n  end\nend\n"
        self.assertEqual(self.rules(self.one("db/migrate/20260101000000_x.rb", only_down)), ["no-lock-timeout"])

    def test_typeorm_and_drizzle(self):
        text = ("export class A implements MigrationInterface {\n  public async up(queryRunner: QueryRunner) {\n    await queryRunner.query(`ALTER TABLE \"users\" ADD \"email\" text NOT NULL`);\n  }\n"
                "  public async down(queryRunner: QueryRunner) {\n    await queryRunner.query(`DROP TABLE \"users\"`);\n  }\n}\n")
        output = self.one("src/migrations/1-a.ts", text)
        self.assertEqual(self.rules(output), ["not-null-without-default", "no-lock-timeout"])
        output = self.one("drizzle/0001_x.sql", "CREATE INDEX CONCURRENTLY i ON users (name);--> statement-breakpoint\nSELECT 1;")
        self.has(output, "HIGH", "concurrently-in-transaction")

    def test_builder_calls_are_not_a_pass(self):
        write(self.root, {"migrations/1_x.js": "exports.up = (knex) => knex.schema.alterTable('users', (t) => t.dropColumn('a'));\n"})
        code, output = self.check(".", "--dialect", "postgres")
        self.assertEqual(code, 2, output)
        self.assertIn("Knex", output)
    def test_sql_in_several_pieces(self):
        """The rest of a joined string is not passed over in silence."""
        typeorm = "import { QueryRunner } from 'typeorm';\nexport class A {\n  public async up(queryRunner: QueryRunner) {\n    await queryRunner.query('ALTER TABLE \"users\" ' +\n      'ADD \"x\" int NOT NULL'%s);\n  }\n  public async down(queryRunner: QueryRunner) {}\n}\n"
        self.has(self.one("src/migrations/1-a.ts", typeorm % ""), "HIGH", "not-null-without-default")
        self.assertIn("built at run time", self.one("src/migrations/1-a.ts", typeorm % " + rest"))
        rails = "class A < ActiveRecord::Migration[7.1]\n  def change\n    execute \"ALTER TABLE users \" \\\n            \"ADD COLUMN x int NOT NULL\"\n    change_table :users do |t|\n      t.change_null :email, false\n      t.foreign_key :companies\n    end\n  end\nend\n"
        output = self.one("db/migrate/20240101000000_a.rb", rails)
        for severity, rule in (("HIGH", "not-null-without-default"), ("MEDIUM", "not-null-scans-table"), ("MEDIUM", "constraint-scans-table")):
            self.has(output, severity, rule)

    def test_alembic_calls_that_cannot_be_read(self):
        head = "from alembic import op\nimport sqlalchemy as sa\nrevision = '1'\ndown_revision = None\ndef upgrade():\n    op.execute(%s)\ndef downgrade():\n    pass\n"
        name = "alembic/versions/1_a.py"
        self.has(self.one(name, head % "'ALTER TABLE users ADD COLUMN {} int NOT NULL'.format('x')"), "HIGH", "not-null-without-default")
        for unread in ("load('big.sql')", "'DROP TABLE {}'.format(name)", "f'ALTER TABLE {t} ADD COLUMN x int NOT NULL'"):
            write(self.root, {name: head % unread})
            code, output = self.check(name, "--dialect", "postgres")
            self.assertEqual(code, 2, f"{unread}\n{output}")
        for fine in ("users.insert().values(x=1)", "sa.text('UPDATE users SET x = :x WHERE id = 1').bindparams(x=1)", "f'UPDATE {t} SET x = 1 WHERE id = 1'"):
            write(self.root, {name: head % fine})
            self.assertEqual(self.check(name, "--dialect", "postgres")[0], 0, fine)
        self.assertIn("update() of SQLAlchemy", self.one(name, head % "users.update().values(x=1)"))

    def test_django_table_that_run_sql_calls_by_its_sql_name(self):
        text = ("from django.db import migrations, models\n\nclass Migration(migrations.Migration):\n    operations = [migrations.CreateModel(name='Item', fields=[('id', models.AutoField(primary_key=True))]),\n"
                "                  migrations.RunSQL('CREATE INDEX i ON shop_item (id); ALTER TABLE shop_item ADD COLUMN z int NOT NULL', '')]\n")
        self.assertEqual(self.rules(self.one("shop/migrations/0001_a.py", text)), [])



class Repository(Base):
    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        write(self.root, {f"{ROOT}/001_init.sql": "CREATE TABLE orders (id bigserial PRIMARY KEY, legacy_total int, coupon_code text);\nCREATE INDEX i ON orders (id);",
                          f"{ROOT}/002_old.sql": "CREATE INDEX j ON orders (coupon_code);",
                          "app/orders.py": 'def load(db):\n    return db.execute("SELECT id, legacy_total FROM orders WHERE id = 1")\n',
                          "app/coupons.py": "def code(order):\n    return order.coupon_code\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature")

    def branch(self, files, *args):
        write(self.root, files)
        self.git("add", "-A")
        self.git("commit", "-qm", "change")
        return self.check("--base", "main", "--dialect", "postgres", *args)

    def test_only_new_migrations_are_judged(self):
        code, output = self.branch({f"{ROOT}/003_x.sql": "ALTER TABLE orders ADD COLUMN note text;"})
        self.assertEqual(code, 0, output)
        self.assertEqual(self.rules(output), ["no-lock-timeout"])
        self.assertIn("1 migration checked", output)

    def test_dropped_column_that_a_query_still_reads(self):
        code, output = self.branch({f"{ROOT}/003_x.sql": "ALTER TABLE orders DROP COLUMN legacy_total;"})
        self.assertEqual(code, 1, output)
        self.has(output, "HIGH", "drops-in-use")
        self.assertIn("app/orders.py:2", output)

    def test_drop_in_the_same_change_as_the_code(self):
        output = self.branch({f"{ROOT}/003_x.sql": "ALTER TABLE orders DROP COLUMN legacy_total;", "app/orders.py": "def load(db):\n    return db.execute(\"SELECT id FROM orders\")\n"})[1]
        self.has(output, "MEDIUM", "drops-in-use")
        self.assertIn("in the same change", output)

    def test_declared_in_a_prisma_model(self):
        write(self.root, {"schema.prisma": "model Order {\n  id Int @id\n  legacy_total Int?\n  @@map(\"orders\")\n}\n"})
        self.assertIn("schema.prisma:3", self.branch({"app/orders.py": "", f"{ROOT}/003_x.sql": "ALTER TABLE orders DROP COLUMN legacy_total;"})[1])

    def test_edited_renamed_and_moved_migrations(self):
        code, output = self.branch({f"{ROOT}/002_old.sql": "CREATE INDEX j ON orders (id, coupon_code);"})
        self.assertEqual(code, 1)
        self.has(output, "HIGH", "edited-merged-migration")
        self.git("switch", "-q", "main")
        self.git("switch", "-qc", "comment")
        self.quiet(self.branch({f"{ROOT}/002_old.sql": "-- why: search by coupon\nCREATE INDEX j\n  ON orders (coupon_code);\n"})[1], "edited-merged-migration")
        self.git("switch", "-q", "main")
        self.git("switch", "-qc", "rename")
        self.git("mv", f"{ROOT}/002_old.sql", f"{ROOT}/002_new.sql")
        self.has(self.branch({"x.txt": "x"})[1], "HIGH", "edited-merged-migration")
        self.git("switch", "-q", "main")
        self.git("switch", "-qc", "move")
        self.git("mv", "db", "database")
        self.quiet(self.branch({"x.txt": "x"})[1], "edited-merged-migration")

    def test_no_migration_changed(self):
        code, output = self.branch({"app/new.py": "x = 1\n"})
        self.assertEqual(code, 0, output)
        self.assertIn("No migration was added or changed", output)

    def test_default_is_what_is_not_committed(self):
        code, output = self.check("--dialect", "postgres")
        self.assertEqual(code, 2, output)
        self.assertIn("--all for a survey", output)
        self.assertIn("2 migrations checked", self.check("--dialect", "postgres", "--all")[1])
        write(self.root, {f"{ROOT}/003_x.sql": "ALTER TABLE orders ADD COLUMN note text NOT NULL;"})
        code, output = self.check("--dialect", "postgres")
        self.assertEqual(code, 1, output)
        self.assertIn("1 migration checked", output)

    def test_unknown_base(self):
        self.assertEqual(self.check("--base", "nope")[0], 2)


class Input(Base):
    def test_nothing_unreadable_and_odd_paths(self):
        code, output = self.check(".")
        self.assertEqual(code, 2, output)
        write(self.root, {f"{ROOT}/001 näme.sql": "SELECT 'open"})
        code, output = self.check(".", "--dialect", "postgres")
        self.assertEqual(code, 2, output)
        self.assertIn("line 1", output)
        write(self.root, {f"{ROOT}/001 näme.sql": "ALTER TABLE a ADD b int NOT NULL;"})
        code, output = self.check(f"{ROOT}/001 näme.sql", "--dialect", "postgres")
        self.assertEqual(code, 1, output)
        self.assertIn("001 näme.sql:1", output)
        self.assertEqual(self.check("missing.sql")[0], 2)

    def test_a_migration_that_is_no_text_does_not_stop_the_others(self):
        write(self.root, {f"{ROOT}/001.sql": "ALTER TABLE a ADD b int NOT NULL;"})
        (self.root / ROOT / "002.sql").write_bytes("DROP TABLE a;".encode("utf-16-le"))
        code, output = self.check(".", "--dialect", "postgres")
        self.assertEqual(code, 1, output)
        self.assertIn("[not-null-without-default]", output)
        self.assertIn("002.sql: cannot be read as text", output)

    def test_dialect_detection(self):
        write(self.root, {"migrations/1.sql": "ALTER TABLE a ADD b int;"})
        code, output = self.check(".")
        self.assertEqual(code, 2)
        self.assertIn("cannot tell the database", output)
        write(self.root, {"migrations/1.sql": "ALTER TABLE a ADD b timestamptz;"})
        self.assertIn("judged as postgres", self.check(".")[1])
        write(self.root, {"migrations/migration_lock.toml": 'provider = "mysql"\n'})
        self.assertIn("judged as mysql, from migrations/migration_lock.toml", self.check(".")[1])
        write(self.root, {"migrations/migration_lock.toml": 'provider = "sqlite"\n'})
        self.assertEqual(self.check(".")[0], 2)


if __name__ == "__main__":
    unittest.main()
