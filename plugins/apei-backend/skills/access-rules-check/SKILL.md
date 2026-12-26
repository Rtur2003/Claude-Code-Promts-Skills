---
name: access-rules-check
description: Finds data that the wrong people can read or write - Supabase tables without row level security, policies that are always true, open Firebase rules, a service key in browser code, a route without the login check its siblings have. Use when adding a table, policy, or endpoint, before launch, or when asked if user data is safe.
argument-hint: "[project folder | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_access_rules.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_access_rules.py" *)
---

# Access rules check

With Supabase and Firebase the browser talks to the database, so the rules are the only thing between a visitor and every row. A missing rule causes no error and no failing test. This script replays the SQL migrations in memory and reads the rule files. It opens no connection.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_access_rules.py"                # the whole project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_access_rules.py" --base main    # what this branch adds, or opens on an older table; the mode for CI
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something was not checked, or there was nothing to check.

## What it reports

| Rule | Severity | Meaning and first step |
|---|---|---|
| `rls-disabled` | HIGH | A table in an exposed schema without row level security. MEDIUM when the migration is dated after 30 October 2026 and nothing grants access |
| `policy-without-rls` | HIGH | Policies exist, but nothing switches row level security on, so they do nothing |
| `policy-always-true` | HIGH | `using (true)` for UPDATE, DELETE, or ALL, and a test that is switched off: `owner = auth.uid() or true`, `or 1 = 1`, `user_id = user_id`. MEDIUM for INSERT with only `true`, which can be a contact form, and for a switched-off test on SELECT |
| `user-metadata-in-policy` | HIGH | The policy trusts `user_metadata`, which users can edit |
| `view-exposes-auth-users` | HIGH | A public view reads `auth.users` |
| `rules-open`, `rules-test-mode` | HIGH | Firestore, Storage, or Realtime Database rules that let everyone in, now or until a date, also behind a test that is switched off: `isOwner(id) \|\| true`. MEDIUM for such a test on reading one path |
| `secret-in-public-variable`, `service-key-in-client`, `service-key-committed` | HIGH | The key that skips all policies reaches the browser or the repository. Replace the key first, then fix the code |
| `policy-any-user`, `rules-any-user`, `policy-allows-handover`, `storage-open-write`, `personal-data-public` | MEDIUM | The rule asks whether someone is signed in, not who. With open sign-up that is everyone |
| `function-runs-any-sql` | HIGH | `exec_sql(sql text)` and its like: a function that EXECUTEs its argument and that `anon` can call. MEDIUM without SECURITY DEFINER |
| `definer-search-path`, `definer-callable`, `view-bypasses-rls`, `foreign-table-exposed` | MEDIUM | Runs with the owner's rights, or cannot have policies at all |
| `managed-table-altered` | MEDIUM | `ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY` fails, and the whole migration with it |
| `rules-unverified-email` | MEDIUM | A Firebase rule trusts the e-mail address in the token without `email_verified` |
| `connector-open`, `connector-any-user` | HIGH, MEDIUM | A Firebase SQL Connect mutation that is PUBLIC, or that never compares `auth.uid` |
| `public-bucket-listing` | LOW | A policy that lets clients list a whole public bucket. Downloads work without it |
| `rls-missing-on-sibling` | MEDIUM | Outside Supabase: a table with the same tenant column as protected tables, but without protection |
| `route-without-guard` | MEDIUM, LOW | Most routes in this file have a guard and this one does not (Express, Fastify, Hono, Next.js, FastAPI, Flask, Django). For each open route there must be two guarded ones when it writes. A route that reads is MEDIUM from five, LOW from three |

## Act on the findings

1. Start with keys: a leaked service key makes every policy useless. Changing the code is not enough, the old key has to be replaced in the dashboard.
2. Then tables without protection, then rules that are always true.
3. For each table write down who may read, insert, update, and delete. One policy per action. No policy means no access, which is a good default.
4. Test as a stranger and as the wrong user, not only as the owner. In SQL: `set local role authenticated; set local request.jwt.claims = '{"sub": "another-user"}';` in a transaction, then try to read and change a row.
5. For a route or table that is open on purpose, write the reason: `-- apei-allow: public list of countries, read only`.

Do not silence a finding by writing `using (true)`: that turns the protection on and lets everyone in.

## Traps

- **An UPDATE policy without WITH CHECK is not a hole.** PostgreSQL [uses the USING expression for both](https://www.postgresql.org/docs/current/sql-createpolicy.html). The hole is `with check (true)`: users can then write another owner into their row.
- **UPDATE needs a SELECT policy as well**, or it changes zero rows without an error ([Supabase](https://supabase.com/docs/guides/database/postgres/row-level-security)).
- **Since 30 October 2026 new tables in `public` are not reachable** through the Supabase Data API without a GRANT, in all projects; older tables keep their grants ([changelog](https://supabase.com/changelog/45329-breaking-change-tables-not-exposed-to-data-and-graphql-api-automatically)). Error 42501 on a new table means a missing GRANT. Enable row level security before you add it.
- **Views skip row level security** unless they are created `with (security_invoker = true)`, which needs PostgreSQL 15.
- **Firebase rules are combined with OR.** One `match /{document=**}` with `if true` opens every collection, whatever the others say. In the Realtime Database a rule on a parent covers all children.
- **A function in `public` is an endpoint** at `/rest/v1/rpc/<name>`. Closing it takes one REVOKE for three roles, `FROM PUBLIC, anon, authenticated`: PostgreSQL grants EXECUTE to PUBLIC, and Supabase grants it to the other two by name ([default privileges](https://github.com/supabase/supabase/blob/master/apps/docs/content/guides/api/securing-your-api.mdx), read 24 December 2026). `REVOKE ... FROM PUBLIC` alone leaves it open in existing projects.
- **With anonymous sign-ins on, `authenticated` means every visitor.** The script reads `enable_anonymous_sign_ins` from `config.toml`; a switch in the dashboard it cannot see. `auth.role() = 'authenticated'` has the same gap.
- **In a public bucket no policy protects a download.** Everyone who has the path gets the file. Use a private bucket for files of one user.
- `NEXT_PUBLIC_`, `VITE_`, and `EXPO_PUBLIC_` variables are written into the JavaScript bundle at build time.
- New Supabase keys start with `sb_publishable_` (safe in a browser, protected by the policies) and `sb_secret_` (never in a browser).

## Measured

24 December 2026, current rules: 9 public projects that were not used for tuning (6,808 files) gave 20 HIGH, in three of them. I read the evidence of all 20: 14 policies open to everyone, 4 tables without row level security, and 2 `exec_sql` functions whose author had revoked PUBLIC only. All are what the message says. Of 15 projects used for tuning, 3 had such an `exec_sql` function, open to everyone, and one had 14 functions that a REVOKE from PUBLIC alone left open. A Neon project no longer counts as Supabase. The LOW form of `route-without-guard` did not fire in any of them.

Conditions that are always true through `|| true` or `or true` were added after that. On 113 public Firebase rules files from 84 repositories and on 114 other projects the results did not change: no such line was in them. So it raised no false alarm, and only made-up rules show that it works.

23 December 2026, before that. After the rules were settled, seven open-source projects that had not been used for tuning (about 24,000 files) gave no HIGH and 8 MEDIUM findings. All 8 were `route-without-guard`, and none was a hole: the routes were protected another way or open by design. Treat that rule as a question. While tuning, the official Supabase examples gave 14 HIGH findings, all tables that are really created without row level security, and the Firebase quickstarts 3.

## Limits

- It knows what the files say. Policies made in a dashboard, grants run by hand, and exposed schemas set outside `config.toml` are not visible. For a live Supabase project run the Security Advisor too ([splinter](https://github.com/supabase/splinter)); it reads the real database.
- It does not prove that a policy is right. `team_id = my_team()` is only as good as the function.
- `--base` reports MEDIUM and LOW only on lines that the branch added. A HIGH finding on an older line is reported when it was not there at the base.
- `route-without-guard` compares siblings in one file. A project where no route has a guard gives no finding, nor does one open route next to one or two guarded ones. A guard in a gateway or in middleware of another file is not seen.
- SQL that a DO block builds at run time is not followed; the message says so.
- For injection, session, and dependency problems use a security scanner such as Semgrep or CodeQL.

## Remember

> Try it as the wrong user. A rule that was never tested against someone else's row is a guess.
