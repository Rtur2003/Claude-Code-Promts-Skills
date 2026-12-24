"""Tests for plugins/apei-backend/skills/access-rules-check. No network, no database."""

import base64
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_migration_check import SKILLS, inside, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("access-rules-check", "check_access_rules")
OLD, NEW = "supabase/migrations/20250101000000_a.sql", "supabase/migrations/20261201000000_b.sql"
OWNER = "using ((select auth.uid()) = user_id)"


class Base(TempCase):
    def check(self, files, *args):
        write(self.root, files)
        with inside(self.root):
            return call_main(tool, *args)

    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))

    def only(self, output, *expected):
        self.assertEqual(self.rules(output), sorted(expected), output)

    def sql(self, text, path=OLD, **more):
        return self.check({path: text, **more})[1]


class Supabase(Base):
    TABLE = "create table public.notes (id bigint, user_id uuid, body text);\nalter table notes enable row level security;\n"

    def test_table_without_row_level_security(self):
        code, output = self.check({OLD: "create table notes (id int);"})
        self.only(output, ("HIGH", "rls-disabled"))
        self.assertEqual(code, 1)
        self.only(self.sql("create table \"public\".\"notes\" (id int);\nALTER TABLE ONLY public.notes ENABLE ROW LEVEL SECURITY;"))
        self.only(self.sql("create table private.notes (id int);"))
        self.only(self.sql("create table notes (id int);\ndrop table notes;"))
        self.only(self.sql("create table notes (id int);\nrevoke all on table notes from anon, authenticated;"))
        self.only(self.sql("-- create table notes (id int);\nselect 'create table x (id int)';"))

    def test_a_policy_that_is_switched_off(self):
        policy = lambda command, test: self.sql(self.TABLE + f"create policy p on notes for {command} to authenticated {test};")
        for test in ("(select auth.uid()) = user_id or true", "(select auth.uid()) = user_id OR 1 = 1", "((select auth.uid()) = user_id or (true))", "user_id = user_id", "auth.uid() = user_id or 'a' = 'a'", "auth.uid() = user_id or not false"):
            output = policy("update", f"using ({test})")
            self.only(output, ("HIGH", "policy-always-true"))
            self.assertIn("The test is switched off", output)
        self.only(policy("insert", "with check ((select auth.uid()) = user_id or true)"), ("HIGH", "policy-always-true"))
        self.only(policy("select", "using ((select auth.uid()) = user_id or true)"), ("MEDIUM", "policy-always-true"))
        for test in ("(select auth.uid()) = user_id and true", "(select auth.uid()) = user_id or body = 'true'", "(select auth.uid()) = user_id or 1 = 0", "((select auth.uid()) = user_id or true) and body is not null", "auth.uid() = user_id or shared is true"):
            self.only(policy("update", f"using ({test})"))

    def test_the_default_changed_on_30_october_2026(self):
        (self.root / "supabase").mkdir()
        self.only(self.sql("create table notes (id int);", NEW), ("MEDIUM", "rls-disabled"))
        self.only(self.sql("create table notes (id int);\ngrant select on public.notes to anon;", NEW), ("HIGH", "rls-disabled"))

    def test_later_migrations_and_config_count(self):
        self.only(self.check({OLD: "create table notes (id int);", NEW: "alter table notes enable row level security;"})[1])
        self.only(self.sql("create table app.notes (id int);", **{"supabase/config.toml": '[api]\nenabled = true\nschemas = ["public", "app"]\n'}), ("HIGH", "rls-disabled"), )

    def test_event_trigger_that_enables_it(self):
        trigger = ("create function rls_auto() returns event_trigger language plpgsql set search_path = '' as $$ begin execute format('alter table %I enable row level security', 'x'); end $$;\n"
                   "create event trigger ensure_rls on ddl_command_end execute function rls_auto();\ncreate table notes (id int);")
        self.only(self.sql(trigger))

    def test_policies(self):
        policy = lambda rest: self.sql(self.TABLE + f'create policy "p" on notes {rest};')
        self.only(policy("for update using (true)"), ("HIGH", "policy-always-true"))
        self.only(policy("using (1 = 1)"), ("HIGH", "policy-always-true"))
        self.only(policy("for insert to anon with check (true)"), ("MEDIUM", "policy-always-true"))
        self.only(policy("for delete to authenticated using (auth.role() = 'authenticated')"), ("MEDIUM", "policy-any-user"))
        self.only(policy("for insert"), ("MEDIUM", "policy-matches-nothing"))
        self.only(policy(f"for update {OWNER} with check (true)"), ("MEDIUM", "policy-allows-handover"))
        self.only(policy("for select using ((auth.jwt() -> 'user_metadata' ->> 'role') = 'admin')"), ("HIGH", "user-metadata-in-policy"))
        for harmless in ("for select using (true)", f"for update {OWNER}", f"for all to authenticated {OWNER}", "for all to service_role using (true) with check (true)",
                         "as restrictive for all using (true)"):
            self.only(policy(harmless))

    def test_replaced_policy_is_forgotten(self):
        self.only(self.sql(self.TABLE + f'create policy "p" on notes using (true);\ndrop policy if exists "p" on public.notes;\ncreate policy "p" on notes {OWNER};'))
        self.only(self.sql(self.TABLE + f'create policy "p" on notes using (true);\nalter policy "p" on notes {OWNER};'))

    def test_policy_without_rls_and_public_personal_data(self):
        self.only(self.sql(f'create table notes (id int);\ncreate policy "p" on notes {OWNER};'), ("HIGH", "policy-without-rls"))
        self.only(self.sql("create table people (id int, email text);\nalter table people enable row level security;\ncreate policy p on people for select using (true);"), ("MEDIUM", "personal-data-public"))

    def test_functions(self):
        body = lambda extra, text="select 1", returns="int": self.sql(self.TABLE + f"create or replace function public.f() returns {returns} language sql {extra} as $$ {text} $$;")
        self.only(body("security definer"), ("MEDIUM", "definer-search-path"), ("MEDIUM", "definer-callable"))
        self.only(body("security definer set search_path = ''", "select count(*) from public.notes where user_id = auth.uid()"))
        self.only(body("security definer set search_path = ''", returns='"trigger"'))
        self.only(body("security invoker"))
        self.only(self.sql(self.TABLE + "create function f() returns int language sql security definer as $$ select 1 $$;\nalter function f() set search_path = '';\nrevoke execute on function f() from public, anon;"))

    def test_revoke_needs_every_role(self):
        make = "create function public.f() returns int language sql security definer set search_path = '' as $$ select 1 $$;\n"
        for revoke, words in (("revoke execute on function f() from public;", "FROM PUBLIC".lower()), ("revoke execute on function f() from anon;", "public still has")):
            output = self.sql(self.TABLE + make + revoke)
            self.only(output, ("MEDIUM", "definer-callable"))
            self.assertIn(words, output.lower())
        self.only(self.sql(self.TABLE + make + "create function g() returns int language sql as $$ select 1 $$;\nrevoke all on function g(), public.f() from public, anon, authenticated;"))
        self.only(self.sql(self.TABLE + make + "revoke all on function f() from public, anon;\n" + make.replace("create", "create or replace")))
        default = "alter default privileges for role postgres {}revoke execute on functions from public, anon;\n"
        self.only(self.sql(self.TABLE + default.format("") + make))
        self.only(self.sql(self.TABLE + default.format("in schema public ") + make), ("MEDIUM", "definer-callable"))
        (self.root / OLD).unlink()
        self.only(self.sql(self.TABLE + make + "revoke all on function f() from public;", NEW))
        self.only(self.sql(self.TABLE + make + "revoke all on function f() from public;\ngrant execute on function f() to anon;", NEW), ("MEDIUM", "definer-callable"))

    def test_the_caller_is_checked_in_a_helper(self):
        helper = "create function is_mine(x int) returns bool language sql as $$ select auth.uid() is not null $$;\ncreate function via(x int) returns bool language sql as $$ select is_mine(x) $$;\n"
        self.only(self.sql(self.TABLE + helper + "create function f() returns int language sql security definer set search_path = '' as $$ select 1 where public.via(1) $$;"))

    def test_function_that_runs_any_sql(self):
        make = lambda body, extra="security definer set search_path = ''", name="sql_text": self.sql(
            self.TABLE + f"create or replace function public.exec_sql({name} text) returns void language plpgsql {extra} as $$ begin {body}; end $$;")
        self.only(make("execute sql_text"), ("HIGH", "function-runs-any-sql"))
        self.only(make("execute 'select json_agg(t) from (' || sql_text || ') t'"), ("HIGH", "function-runs-any-sql"))
        self.only(make("execute sql_text", ""), ("MEDIUM", "function-runs-any-sql"))
        for harmless in ("execute 'refresh materialized view x'", "execute format('select %L', sql_text)", "execute 'select ' || quote_literal(sql_text)", "execute 'select $1' using sql_text",
                         "if auth.uid() is null then raise exception 'no'; end if; execute sql_text"):
            self.assertNotIn("function-runs-any-sql", make(harmless))
        closed = "create function exec_sql(q text) returns void language plpgsql security definer set search_path = '' as $$ begin execute q; end $$;\nrevoke all on function exec_sql(text) from public, anon, authenticated;"
        self.only(self.sql(self.TABLE + closed))

    def test_tables_that_supabase_owns_and_foreign_tables(self):
        self.only(self.sql("alter table storage.objects enable row level security;"), ("MEDIUM", "managed-table-altered"))
        self.only(self.sql("create foreign table public.legacy (id int) server s;"), ("MEDIUM", "foreign-table-exposed"))
        self.only(self.sql("create foreign table public.legacy (id int) server s;\nrevoke all on public.legacy from anon, authenticated;"))
        self.only(self.sql("create foreign table private.legacy (id int) server s;"))

    def test_listing_a_public_bucket(self):
        text = "insert into storage.buckets (id, name, public) values ('a', 'a', {}), ('b', 'b', false);\ncreate policy p on storage.objects for select using (bucket_id = '{}'{});"
        self.only(self.sql(text.format("true", "a", "")), ("LOW", "public-bucket-listing"))
        for harmless in (text.format("false", "a", ""), text.format("true", "b", ""), text.format("true", "a", " and owner_id = 'x'"), text.format("true", "a", "") + "\nupdate storage.buckets set public = false where id = 'a';"):
            self.only(self.sql(harmless))

    def test_anonymous_sign_ins(self):
        policy = self.TABLE + "create policy p on notes for delete to authenticated using (auth.uid() is not null);"
        self.assertNotIn("anonymous", self.sql(policy))
        self.assertIn("anonymous sign-ins are on", self.sql(policy, **{"supabase/config.toml": "[auth]\nenable_anonymous_sign_ins = true\n"}))

    def test_neon_is_not_supabase(self):
        text = "create table a (id int);\ncreate table b (id int, user_id text);\nalter table b enable row level security;\ncreate policy p on b using (user_id = auth.uid());"
        self.only(self.sql(text, "database/migrations/1_a.sql"), ("HIGH", "rls-disabled"))
        self.only(self.sql("-- Neon Database\n" + text, "database/migrations/1_a.sql"))
        self.only(self.sql(text, "database/migrations/1_a.sql", **{"package.json": '{"dependencies": {"@neondatabase/serverless": "1"}}'}))
        self.only(self.sql(text, "database/migrations/1_a.sql", **{"package.json": '{"dependencies": {"@neondatabase/serverless": "1", "@supabase/supabase-js": "2"}}'}), ("HIGH", "rls-disabled"))

    def test_views(self):
        self.only(self.sql(self.TABLE + "create view v as select * from notes;"), ("MEDIUM", "view-bypasses-rls"))
        self.only(self.sql(self.TABLE + "create view v with (security_invoker = on) as select * from notes;"))
        self.only(self.sql(self.TABLE + "create view v as select * from notes;\nalter view v set (security_invoker = true);"))
        self.only(self.sql(self.TABLE + "create view people as select id, email from auth.users;"), ("HIGH", "view-exposes-auth-users"))
        self.only(self.sql(self.TABLE + "create materialized view v as select * from notes;"), ("MEDIUM", "view-bypasses-rls"))

    def test_storage(self):
        policy = "create policy p on storage.objects for insert to authenticated with check (bucket_id = 'a'{});"
        self.only(self.sql(policy.format("")), ("MEDIUM", "storage-open-write"))
        self.only(self.sql(policy.format(" and (storage.foldername(name))[1] = auth.uid()::text")))

    def test_allow_marker(self):
        self.only(self.sql("-- apei-allow: public lookup table, read only\ncreate table countries (id int);"))


class PlainPostgres(Base):
    def test_sibling_with_the_same_owner_column(self):
        protected = "".join(f"create table {t} (id int, tenant_id int);\nalter table {t} enable row level security;\ncreate policy p on {t} using (tenant_id = current_setting('app.t')::int);\n" for t in ("a", "b"))
        self.only(self.sql(protected + "create table c (id int, tenant_id int);\ncreate table countries (id int);", "db/migrations/1.sql"), ("MEDIUM", "rls-missing-on-sibling"))

    def test_a_project_without_policies_is_not_judged(self):
        code, output = self.check({"db/migrations/1.sql": "create table c (id int, tenant_id int);"})
        self.only(output)
        self.assertEqual(code, 2)  # nothing in here can be checked, and that is not a pass


class Firebase(Base):
    HEAD = "rules_version = '2';\nservice cloud.firestore {{\n  match /databases/{{database}}/documents {{\n    match {} {{\n      allow {};\n    }}\n  }}\n}}\n"

    def rules_file(self, path, allow):
        return self.check({"firestore.rules": self.HEAD.format(path, allow)}, "--today", "2026-12-23")[1]

    def test_firestore(self):
        everything = "/{document=**}"
        self.only(self.rules_file(everything, "read, write: if true"), ("HIGH", "rules-open"))
        self.only(self.rules_file(everything, "read, write"), ("HIGH", "rules-open"))
        self.only(self.rules_file(everything, "read"), ("HIGH", "rules-open"))
        self.only(self.rules_file(everything, "read, write: if request.time < timestamp.date(2027, 1, 20)"), ("HIGH", "rules-test-mode"))
        self.only(self.rules_file(everything, "read, write: if request.time < timestamp.date(2026, 1, 20)"), ("MEDIUM", "rules-test-mode"))
        self.only(self.rules_file("/posts/{id}", "write: if request.auth != null"), ("MEDIUM", "rules-any-user"))
        for harmless in ("read: if true", "create: if request.auth != null", "write: if request.auth.uid == resource.data.owner", "read, write: if false; // allow write: if true"):
            self.only(self.rules_file("/posts/{id}", harmless))

    def test_a_test_that_is_switched_off(self):
        for condition in ("isOwner(id) || true", "true || isOwner(id)", "isOwner(id) || 1 == 1", "(isOwner(id) || (true))", "isOwner(id) || !false", "isOwner(id) || (true && 'a' == 'a')", "request.auth.uid == request.auth.uid"):
            output = self.rules_file("/users/{id}", f"write: if {condition}")
            self.only(output, ("HIGH", "rules-open"))
            self.assertIn("The test is switched off", output)
        self.only(self.rules_file("/users/{id}", "read: if isOwner(id) || true"), ("MEDIUM", "rules-open"))
        for condition in ("isOwner(id) && true", "isOwner(id) || false", "isOwner(id) || resource.data.open == true", "isOwner(id) || 1 == 2", "isOwner(id) || 'true' == request.auth.token.admin", "(isOwner(id) || true) && request.auth.uid == id", "!(isOwner(id) || true)", "isOwner(id) /* || true */"):
            self.only(self.rules_file("/users/{id}", f"write: if {condition}"))
        self.only(self.check({"database.rules.json": '{ "rules": { "users": { "$id": { ".write": "auth.uid === $id || true" } } } }'})[1], ("HIGH", "rules-open"))
        self.only(self.check({"database.rules.json": '{ "rules": { "users": { "$id": { ".write": "auth.uid === $id || data.val() === true" } } } }'})[1])

    def test_realtime_database(self):
        data = lambda text: self.check({"database.rules.json": text}, "--today", "2026-12-23")[1]
        self.only(data('{ "rules": { ".read": true, ".write": true } }'), ("HIGH", "rules-open"), ("HIGH", "rules-open"))
        self.only(data('{ // note\n "rules": { "posts": { ".read": true, "$id": { ".write": "auth.uid === $id" } } } }'))
        self.only(data('{ "rules": { ".write": "now < 1800000000000" } }'), ("HIGH", "rules-test-mode"))
        self.only(data('{ "rules": { ".write": "auth !== null" } }'), ("MEDIUM", "rules-any-user"))
        self.assertEqual(self.check({"database.rules.json": "{ rules"})[0], 2)


    def test_email_from_the_token(self):
        rule = "read: if request.auth.token.email == 'boss@example.com'"
        self.only(self.rules_file("/admin/{id}", rule), ("MEDIUM", "rules-unverified-email"))
        self.only(self.rules_file("/admin/{id}", rule + " && request.auth.token.email_verified == true"))
        self.only(self.rules_file("/admin/{id}", "read: if request.auth.uid == id; // not request.auth.token.email"))

    def test_sql_connect_mutations(self):
        op = lambda head, body: self.check({"dataconnect/app/ops.gql": f"# comment\n{head} {{\n  {body}\n}}\n"})[1]
        self.only(op("mutation Drop($id: UUID!) @auth(level: PUBLIC)", "movie_delete(id: $id)"), ("HIGH", "connector-open"))
        self.only(op("mutation Edit($id: UUID!) @auth(level: USER)", "movie_update(id: $id, data: {title: \"x\"})"), ("MEDIUM", "connector-any-user"))
        for head, body in (("mutation Drop @auth(level: PUBLIC, insecureReason: \"a public guest book\")", "entry_insert(data: {})"), ("query All @auth(level: PUBLIC)", "movies { id }"),
                           ("mutation Add @auth(level: USER)", "movie_insert(data: {title: \"x\"})"), ("mutation Edit($id: UUID!) @auth(level: USER)", "movie_update(first: {where: {owner: {eq_expr: \"auth.uid\"}}})"),
                           ("mutation Drop @auth(level: NO_ACCESS)", "movie_delete(id: 1)")):
            self.only(op(head, body))


class Keys(Base):
    def test_a_placeholder_and_a_list_of_allowed_strings_are_no_key(self):
        name = "sb_" + "secret_"
        self.only(self.check({"docs/a.js": f"const k = '{name}0123456789abcdefghijklmnop'", ".gitleaks.toml": f"regexes = ['{name}{'a1' * 15}']\n"})[1])

    def test_public_variables_and_client_files(self):
        self.only(self.check({".env.example": "NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY=\nNEXT_PUBLIC_SUPABASE_ANON_KEY=\nSUPABASE_SERVICE_ROLE_KEY=\n"})[1], ("HIGH", "secret-in-public-variable"))
        self.only(self.check({".env.example": "", "app/a.tsx": "'use client'\nconst k = process.env.SUPABASE_SERVICE_ROLE_KEY\n", "app/b.ts": "const k = process.env.SUPABASE_SERVICE_ROLE_KEY\n"})[1], ("HIGH", "service-key-in-client"))

    def test_written_keys_are_found_and_never_printed(self):
        part = lambda data: base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
        token = lambda role, issuer: ".".join((part({"alg": "HS256"}), part({"iss": issuer, "role": role}), "s" * 30))
        secret = "sb_" + "secret_" + "a1" * 15
        files = {"a.js": f'const a = "{token("service_role", "supabase")}"', "b.js": f'const b = "{secret}"', "c.js": f'const c = "{token("anon", "supabase")}"', "d.js": f'const d = "{token("service_role", "supabase-demo")}"'}
        output = self.check(files)[1]
        self.only(output, ("HIGH", "service-key-committed"), ("HIGH", "service-key-committed"))
        self.assertNotIn(secret, output)
        self.assertNotIn("eyJ", output)


class Routes(Base):
    def test_express(self):
        text = ("const router = express.Router()\nrouter.get('/orders', requireAuth, list)\nrouter.post('/orders', requireAuth, create)\nrouter.put('/orders/:id', [requireAuth, body('x')], update)\n"
                "router.delete('/orders/:id', remove)\nrouter.post('/login', login)\n")
        output = self.check({"src/orders.js": text})[1]
        self.only(output, ("MEDIUM", "route-without-guard"))
        self.assertIn("src/orders.js:5", output)
        self.only(self.check({"src/orders.js": text.replace("express.Router()\n", "express.Router()\nrouter.use(requireAuth)\n")})[1])
        self.only(self.check({"src/orders.js": text.replace("', remove)", "', async (req, res) => { if (!req.user) return res.sendStatus(401); })")})[1])

    def test_an_open_read_is_a_hint(self):
        text = lambda guarded: "const router = express.Router()\n" + "".join(f"router.get('/a{n}', requireAuth, f)\n" for n in range(guarded)) + "router.get('/reminders/preview', preview)\n"
        self.only(self.check({"src/a.js": text(5)})[1], ("MEDIUM", "route-without-guard"))
        code, output = self.check({"src/a.js": text(3)})
        self.only(output, ("LOW", "route-without-guard"))
        self.assertEqual(code, 0)
        self.only(self.check({"src/a.js": text(2)})[1])

    def test_nothing_to_compare_with(self):
        self.only(self.check({"src/open.js": "app.get('/a', a)\napp.post('/b', b)\napp.delete('/c', c)\n"})[1])

    def test_next_route_handlers(self):
        text = "export async function GET(req) {\n  const s = await getServerSession()\n  return x\n}\nexport async function DELETE(req) {\n  await db.delete()\n  return x\n}\n"
        self.only(self.check({"app/api/a/route.ts": text})[1], ("MEDIUM", "route-without-guard"))
        self.only(self.check({"app/api/a/route.ts": text.replace("  await db", "  await requireAdmin(req)\n  await db")})[1])

    def test_python(self):
        fast = ("from fastapi import APIRouter, Depends\nrouter = APIRouter()\n" + "".join(f"@router.get('/a{n}')\ndef a{n}(user=Depends(get_current_user)):\n    return 1\n" for n in range(3))
                + "@router.delete('/x')\ndef remove():\n    return 1\n@router.get('/health')\ndef health():\n    return 1\n")
        output = self.check({"api/a.py": fast})[1]
        self.only(output, ("MEDIUM", "route-without-guard"))
        self.assertIn("DELETE /x", output)
        self.only(self.check({"api/a.py": fast.replace("APIRouter()", "APIRouter(dependencies=[Depends(require_user)])")})[1])
        self.only(self.check({"api/a.py": fast.replace("Depends(get_current_user)", "Depends(get_db_session)")})[1])
        flask = "".join(f"@app.route('/a{n}', methods=['POST'])\n@login_required\ndef a{n}():\n    return ''\n" for n in range(3)) + "@app.route('/b', methods=['POST'])\ndef b():\n    return ''\n"
        self.only(self.check({"api/a.py": flask})[1], ("MEDIUM", "route-without-guard"))
        django = "from django.contrib.auth.decorators import login_required\n" + "".join(f"@login_required\ndef a{n}(request):\n    return 1\n" for n in range(3)) + "def b(request):\n    if request.method == 'POST':\n        save(request.POST)\n"
        self.only(self.check({"api/a.py": "", "shop/views.py": django})[1], ("MEDIUM", "route-without-guard"))


class Input(Base):
    def test_base_nothing_and_broken(self):
        self.assertEqual(self.check({})[0], 2)
        code, output = self.check({"supabase/migrations/20250101 ä.sql": "create table x (id int);\nselect 'open"})
        self.assertEqual(code, 2, output)
        with inside(self.root):
            self.assertEqual(call_main(tool, "missing")[0], 2)

    def test_base_reports_only_new_lines(self):
        self.git("init", "-q", "-b", "main")
        write(self.root, {OLD: "create table old (id int);"})
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        output = self.check({NEW: "create table fresh (id int);\ngrant select on fresh to anon;"}, "--base", "main")[1]
        self.only(output, ("HIGH", "rls-disabled"))
        self.assertIn("fresh", output)

    def test_base_sees_what_a_new_migration_opens(self):
        """The finding stands on the old line that made the table or the policy."""
        self.git("init", "-q", "-b", "main")
        safe = "".join(f"create table {t} (id int, user_id uuid);\nalter table {t} enable row level security;\n" for t in ("a", "b"))
        write(self.root, {OLD: f'{safe}create policy "own" on b for all {OWNER};\ncreate table known (id int);'})
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.only(self.check({NEW: "comment on table a is 'x';"}, "--base", "main")[1])
        code, output = self.check({NEW: 'alter table a disable row level security;\nalter policy "own" on b using (true);'}, "--base", "main")
        self.only(output, ("HIGH", "rls-disabled"), ("HIGH", "policy-always-true"))
        self.assertEqual(code, 1)
        self.assertNotIn("known", output)
        self.assertIn("This line is older", output)

    def test_a_path_inside_the_supabase_folder(self):
        """The folder supabase/ and one migration in it are read with all migrations, not as unknown SQL."""
        files = {OLD: "create table notes (id int);\ncreate table safe (id int);", NEW: "alter table safe enable row level security;", "supabase/config.toml": "[api]\n"}
        for path in ("supabase", "supabase/migrations", OLD):
            with self.subTest(path):
                code, output = self.check(files, path)
                self.only(output, ("HIGH", "rls-disabled"))
                self.assertIn("notes", output)
        self.only(self.check(files, NEW)[1])


if __name__ == "__main__":
    unittest.main()
