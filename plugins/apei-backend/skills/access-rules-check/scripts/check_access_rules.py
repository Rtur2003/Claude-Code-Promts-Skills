#!/usr/bin/env python3
"""Finds data that the wrong people can read or write: missing row level security, policies that are
always true, open Firebase rules, a service key in client code, and a route without its siblings' guard.

    check_access_rules.py              the whole project
    check_access_rules.py --base main  what this branch adds, or opens on an older table; all migrations are replayed

SQL migrations are replayed in order in memory, without a database. Nothing is executed.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = not checked.
"""

import argparse
import base64
import datetime
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import base_tree  # noqa: E402
import route_guards  # noqa: E402
from sqlread import SqlError, Statement, closing, commas, name_at, statements  # noqa: E402

# Since this day new tables in `public` get no grants for anon and authenticated in any Supabase project.
# https://supabase.com/changelog/45329-breaking-change-tables-not-exposed-to-data-and-graphql-api-automatically
NO_AUTO_GRANT = "20261030"
CLIENT_ROLES = {"anon", "authenticated", "public"}
TEST = re.compile(r"(?:^|/)(?:tests?|__tests__|spec|specs|testdata|fixtures?|__fixtures__|__mocks__|e2e|cypress|node_modules|vendor|pgtap)/|[._-](?:test|spec)\.\w+$|(?:^|/)test_[^/]*$", re.I)
DOWN = re.compile(r"(?:^|[/._-])(?:down|undo|rollback|revert)\.sql$", re.I)
DOWN_MARK = re.compile(r"^[ \t]*--\s*(?:\+goose\s+down|migrate:down|!downs|@undo|down migration)\b", re.I | re.M)
SIGNED_IN = re.compile(r"^[( ]*(?:(?:\( select )?auth \. role \( \)(?: \))? = 'authenticated'(?: :: text)?|(?:\( select )?auth \. uid \( \)(?: \))? is not null)[) ]*$")
PERSONAL = re.compile(r"^(?:e?mail|email_address|phone\w*|mobile\w*|ssn|password\w*|passwd|address|street\w*|birth\w*|dob|date_of_birth|iban|card_\w+|salary|api_key|secret\w*|access_token|refresh_token|stripe_\w+|ip_address)$")


class Table:
    def __init__(self, name, path, line):
        self.name, self.path, self.line = name, path, line
        self.rls, self.columns, self.grants, self.revoked = False, set(), {}, set()
        self.foreign = False
        self.policies = []


class Policy:
    def __init__(self, name, path, line):
        self.name, self.path, self.line = name, path, line
        self.command, self.roles, self.using, self.check, self.permissive = "ALL", ["public"], None, None, True


class Routine:
    def __init__(self, name, path, line):
        self.name, self.path, self.line = name, path, line
        self.definer = self.search_path = self.trigger = False
        self.body, self.revoked, self.granted, self.parameters = "", set(), set(), []
        self.born = path  # the file that created it first


    def give(self, roles, giving):
        self.revoked = self.revoked - roles if giving else self.revoked | roles
        self.granted = self.granted | roles if giving else self.granted - roles

    def callers(self):
        """The client roles that may call it. PUBLIC contains all of them. Supabase also grants EXECUTE to anon and
        authenticated by name, in projects that expose new objects, so a REVOKE from PUBLIC alone closes nothing."""
        if "public" not in self.revoked:
            return {"anon", "authenticated"}
        automatic = set() if dated_after(self.born) else {"anon", "authenticated"} - self.revoked
        return automatic | self.granted & {"anon", "authenticated"}


def dated_after(path):
    """Is this migration newer than the day on which Supabase stopped to expose new objects by itself?"""
    stamp = re.search(r"(?:^|/)(\d{8})\d*_", path)
    return bool(stamp and stamp.group(1) >= NO_AUTO_GRANT)


class View:
    def __init__(self, name, path, line, materialized):
        self.name, self.path, self.line, self.materialized = name, path, line, materialized
        self.invoker, self.sources, self.revoked, self.grants = False, set(), set(), {}


class Replay:
    """The state of the database after all migrations, as far as access is concerned."""

    def __init__(self, report):
        self.report = report
        self.tables, self.views, self.routines = {}, {}, {}
        self.auto_rls = self.dynamic_rls = False
        self.lines, self.waiting = {}, defaultdict(list)
        self.closed_tables, self.closed_routines = set(), set()  # ALTER DEFAULT PRIVILEGES ... REVOKE
        self.buckets, self.altered = {}, []  # public storage buckets, and ALTER TABLE on tables that Supabase owns

    def table(self, name):
        return self.tables.get(name) or self.tables.get(name.lower())

    def run(self, path, text):
        self.lines[path] = text.splitlines()
        down = DOWN_MARK.search(text)
        try:
            parsed = statements(text[:down.start()] if down else text)
        except SqlError as error:
            self.report.skip(path, f"line {error.line}: {error}")
            return False
        for st in parsed:
            self.statement(path, st)
        return True

    def statement(self, path, st):
        first, second = st.up(0), st.up(1)
        if first == "DO":
            self.block(path, next((t for t in st if t.kind == "str"), None))
        elif first == "CREATE":
            self.create(path, st)
        elif first == "ALTER" and second == "TABLE":
            self.alter_table(path, st)
        elif first == "ALTER" and second == "DEFAULT":
            revoke = st.has("REVOKE")
            roles = {t.text.lower() for t in st[st.has("FROM") + 1:] if t.kind in ("word", "name")} if revoke > 0 and st.has("FROM") > 0 else set()
            if st.has("TABLES") > 0:
                self.closed_tables |= roles & CLIENT_ROLES
            elif st.has("FUNCTIONS") > 0 or st.has("ROUTINES") > 0:
                # the grant to PUBLIC is a global default, so a REVOKE for one schema does not remove it
                self.closed_routines |= roles & (CLIENT_ROLES - {"public"} if st.has("IN", "SCHEMA") > 0 else CLIENT_ROLES)
        elif first == "ALTER" and second == "POLICY":
            self.policy(path, st, 2, True)
        elif first == "ALTER" and second in ("FUNCTION", "PROCEDURE", "ROUTINE"):
            name, after = name_at(st, 2)
            for routine in self.routines.get(name, []):
                routine.search_path = routine.search_path or st.has("SEARCH_PATH", start=after) > 0
                if st.has("SECURITY", "INVOKER", start=after) > 0:
                    routine.definer = False
        elif first == "ALTER" and second in ("VIEW", "MATERIALIZED"):
            view = self.views.get(name_at(st, 2)[0])
            if view and "security_invoker" in st.text().lower():
                view.invoker = on(st)
        elif first == "DROP":
            self.drop(st)
        elif first in ("GRANT", "REVOKE"):
            self.grant(path, st)
        elif first in ("INSERT", "UPDATE") and name_at(st, 1 + (first == "INSERT"))[0] == "storage.buckets":
            self.bucket(path, st)

    def bucket(self, path, st):
        """INSERT INTO storage.buckets (id, name, public) VALUES ('a', 'a', true), and UPDATE ... SET public = ... WHERE id = 'a'."""
        if st.up(0) == "UPDATE":
            named = [t.text for t in st[max(st.has("WHERE"), 0):] if t.kind == "str"]
            switch = next((st.up(n + 2) for n in range(len(st)) if st.up(n) == "PUBLIC" and n + 2 < len(st) and st[n + 1].text == "="), "")
            for name in named if switch in ("TRUE", "FALSE") else ():
                self.buckets.pop(name, None)
                if switch == "TRUE":
                    self.buckets[name] = (path, st.line)
            return
        opened = next((n for n in range(len(st)) if st[n].text == "("), len(st))
        columns = [part[0].text.lower() for part in commas(st, opened + 1, closing(st, opened)) if part]
        at = st.has("VALUES")
        if at < 0 or "public" not in columns or "id" not in columns:
            return
        at += 1
        while at < len(st) and st[at].text == "(":
            row = commas(st, at + 1, closing(st, at))
            if len(row) == len(columns):
                name, public = row[columns.index("id")], row[columns.index("public")]
                if name and name[0].kind == "str" and public.up(0) == "TRUE":
                    self.buckets[name[0].text] = (path, name[0].line)
            at = closing(st, at) + 2

    def block(self, path, body):
        if not body:
            return
        lowered = body.text.lower()
        if "row level security" in lowered and "execute" in lowered:
            self.dynamic_rls = True
        try:
            for st in statements(body.text, False, body.line):
                start = max([n + 1 for n in range(len(st)) if st.up(n) in ("BEGIN", "THEN", "ELSE", "LOOP")], default=0)
                inner = Statement(st[start:])
                if inner.up(0) in ("CREATE", "ALTER", "GRANT", "REVOKE", "DROP"):
                    self.statement(path, inner)
        except SqlError:
            self.report.skip(f"{path}:{body.line}", "a DO block that cannot be split into statements")

    def create(self, path, st):
        at = 1
        if st.up(at) == "OR":
            at += 2
        while st.up(at) in ("UNLOGGED", "RECURSIVE", "GLOBAL", "LOCAL"):
            at += 1
        what = st.up(at)
        if what in ("TEMP", "TEMPORARY"):
            return
        foreign = what == "FOREIGN" and st.up(at + 1) == "TABLE"
        if foreign:
            what, at = "TABLE", at + 1
        if what == "TABLE":
            at += 1 + (3 if st.up(at + 1) == "IF" else 0)
            name, at = name_at(st, at)
            if name and name not in self.tables:
                table = self.tables[name] = Table(name, path, st.line)
                table.revoked = set(self.closed_tables)
                table.foreign = foreign
                if at < len(st) and st[at].text == "(":
                    for part in commas(st, at + 1, closing(st, at)):
                        if part and part[0].kind in ("word", "name"):
                            table.columns.add(part[0].text.lower())
        elif what == "POLICY":
            self.policy(path, st, at + 1, False)
        elif what in ("FUNCTION", "PROCEDURE"):
            self.routine(path, st, at + 1)
        elif what in ("VIEW", "MATERIALIZED"):
            materialized = what == "MATERIALIZED"
            at += 1 + materialized
            at += 3 if st.up(at) == "IF" else 0
            name, at = name_at(st, at)
            view = self.views[name] = View(name, path, st.line, materialized)
            body = st.has("AS", start=at)
            head = Statement(st[at:body if body > 0 else None])
            view.invoker = "security_invoker" in head.text().lower() and on(head)
            view.sources = {name_at(st, n + 1)[0] for n in range(at, len(st)) if st.up(n) in ("FROM", "JOIN") and n + 1 < len(st) and st[n + 1].kind in ("word", "name")}
        elif what == "EVENT" and st.up(at + 1) == "TRIGGER":
            function = st.has("FUNCTION") if st.has("FUNCTION") > 0 else st.has("PROCEDURE")
            name = name_at(st, function + 1)[0] if function > 0 else ""
            if any("row level security" in r.body.lower() for r in self.routines.get(name, [])):
                self.auto_rls = True

    def policy(self, path, st, at, change):
        name = st[at].text if at < len(st) else ""
        on_at = st.has("ON", start=at + 1)
        if on_at < 0:
            return
        table_name, _ = name_at(st, on_at + 1)
        table = self.table(table_name)
        existing = next((p for p in (table.policies if table else self.waiting[table_name]) if p.name == name), None)
        if change and not existing:
            return
        policy = existing if change else Policy(name, path, st.line)
        for index in range(on_at + 1, len(st)):
            word = st.up(index)
            if depth(st, on_at, index):
                continue
            if word == "AS" and st.up(index + 1) in ("PERMISSIVE", "RESTRICTIVE"):
                policy.permissive = st.up(index + 1) == "PERMISSIVE"
            elif word == "FOR":
                policy.command = st.up(index + 1)
            elif word == "TO" and not (change and st.up(index - 1) == "RENAME"):
                roles, scan = [], index + 1
                while scan < len(st) and st[scan].kind in ("word", "name") and st.up(scan) not in ("USING", "WITH"):
                    roles.append(st[scan].text.lower())
                    scan += 1
                    if scan < len(st) and st[scan].text == ",":
                        scan += 1
                        continue
                    break
                policy.roles = roles or policy.roles
            elif word == "USING":
                policy.using = st.text(index + 1, closing(st, index + 1) + 1).lower()
            elif word == "CHECK" and st.up(index - 1) == "WITH":
                policy.check = st.text(index + 1, closing(st, index + 1) + 1).lower()
        if not change:
            holder = table.policies if table else self.waiting[table_name]
            holder[:] = [p for p in holder if p.name != name] + [policy]

    def routine(self, path, st, at):
        name, at = name_at(st, at)
        routine = Routine(name, path, st.line)
        routine.definer = st.has("SECURITY", "DEFINER", start=at) > 0
        routine.search_path = st.has("SEARCH_PATH", start=at) > 0
        returns = st.has("RETURNS", start=at)
        routine.trigger = returns > 0 and returns + 1 < len(st) and st[returns + 1].text.lower() in ("trigger", "event_trigger")
        routine.body = max((t.text for t in st if t.kind == "str"), key=len, default="") or st.text(at)
        arguments = signature(st, at)
        routine.arguments = arguments
        for part in commas(st, at + 1, closing(st, at)) if arguments else ():
            part = Statement(part[1:]) if part and part.up(0) in ("IN", "INOUT", "VARIADIC") else part
            if len(part) > 1 and part.up(0) != "OUT":
                routine.parameters.append(part[0].text.lower())
        routine.revoked = set(self.closed_routines)
        known = self.routines.get(name, [])
        for old in [r for r in known if types(r.arguments) == types(arguments)]:  # CREATE OR REPLACE keeps the rights
            routine.revoked, routine.granted, routine.born = old.revoked, old.granted, old.born
        same = [r for r in known if types(r.arguments) != types(arguments)]
        self.routines[name] = [*same, routine]

    def alter_table(self, path, st):
        at = 2 + (2 if st.up(2) == "IF" else 0)
        at += st.up(at) == "ONLY"
        name, at = name_at(st, at)
        table = self.table(name)
        if name in ("storage.objects", "realtime.messages", "auth.users") and st.has("ROW", "LEVEL", "SECURITY", start=at) > 0:
            self.altered.append(Table(name, path, st.line))
        for action in commas(st, at):
            if action.has("ROW", "LEVEL", "SECURITY") >= 0 and action.up(0) in ("ENABLE", "DISABLE"):
                if table:
                    table.rls = action.up(0) == "ENABLE"
            elif action.starts("RENAME", "TO") and table:
                new = name_at(action, 2)[0]
                prefix = name.rsplit(".", 1)[0] + "." if "." in name else ""
                self.tables.pop(name, None)
                table.name = prefix + new
                self.tables[table.name] = table
            elif action.starts("SET", "SCHEMA") and table:
                self.tables.pop(name, None)
                schema = name_at(action, 2)[0]
                table.name = name.rsplit(".", 1)[-1] if schema == "public" else f"{schema}.{name.rsplit('.', 1)[-1]}"
                self.tables[table.name] = table
            elif action.up(0) == "ADD" and table and action.up(1) != "CONSTRAINT":
                start = 1 + (action.up(1) == "COLUMN")
                start += 3 if action.up(start) == "IF" else 0
                if start < len(action):
                    table.columns.add(action[start].text.lower())

    def drop(self, st):
        what, at = st.up(1), 2
        if what == "MATERIALIZED":
            what, at = "VIEW", 3
        if what == "POLICY":
            at += 2 if st.up(at) == "IF" else 0
            on_at = st.has("ON", start=at)
            table = self.table(name_at(st, on_at + 1)[0]) if on_at > 0 else None
            if table and at < len(st):
                table.policies = [p for p in table.policies if p.name != st[at].text]
            return
        at += 2 if st.up(at) == "IF" else 0
        for part in commas(st, at):
            name = name_at(part, 0)[0]
            if what == "TABLE":
                self.tables.pop(name, None)
            elif what == "VIEW":
                self.views.pop(name, None)
            elif what in ("FUNCTION", "PROCEDURE"):
                self.routines.pop(name, None)

    def grant(self, path, st):
        giving = st.up(0) == "GRANT"
        on_at, to_at = st.has("ON"), st.has("TO" if giving else "FROM")
        if on_at < 0 or to_at < 0:
            return
        rights = {st.up(n) for n in range(1, on_at)}
        rights = {"SELECT", "INSERT", "UPDATE", "DELETE", "EXECUTE"} if "ALL" in rights else rights
        roles = {t.text.lower() for t in st[to_at + 1:] if t.kind in ("word", "name")}
        if st.has("ALL", "TABLES", start=on_at) > 0:
            targets = [t for t in [*self.tables.values(), *self.views.values()] if schema_of(t.name) in {x.text.lower() for x in st[on_at:to_at]}]
        elif st.up(on_at + 1) in ("FUNCTION", "ROUTINE", "PROCEDURE"):
            for part in commas(st, on_at + 2, to_at):
                for routine in self.routines.get(name_at(part, 0)[0], []):
                    routine.give(roles, giving)
            return
        elif st.has("FUNCTIONS", start=on_at) > 0 or st.has("ROUTINES", start=on_at) > 0:
            for routine in [r for rs in self.routines.values() for r in rs]:
                if schema_of(routine.name) in {x.text.lower() for x in st[on_at:to_at]}:
                    routine.give(roles, giving)
            return
        elif st.up(on_at + 1) in ("SCHEMA", "SEQUENCE", "ALL", "TYPE", "DATABASE", "TABLES", "SEQUENCES"):
            return
        else:
            start = on_at + 1 + (st.up(on_at + 1) == "TABLE")
            names = [name_at(part, 0)[0] for part in commas(st, start, to_at)]
            targets = [t for n in names for t in (self.table(n), self.views.get(n)) if t]
        for target in targets:
            for role in roles & CLIENT_ROLES:
                if giving:
                    target.grants.setdefault(role, (set(), path, st.line))[0].update(rights)
                    target.revoked.discard(role)
                else:
                    if role in target.grants:
                        target.grants[role][0].difference_update(rights)
                    if {"SELECT", "INSERT", "UPDATE", "DELETE"} <= rights:
                        target.revoked.add(role)


def types(arguments):
    """A signature without defaults, which CREATE OR REPLACE may change."""
    return re.sub(r"\s+(?:default|=)\s+[^,]*?(?=,|\)$)", "", arguments)


def signature(st, at):
    if at < len(st) and st[at].text == "(":
        return st.text(at, closing(st, at) + 1).lower()
    return ""


def on(st):
    match = re.search(r"security_invoker\s*(?:=\s*'?(\w+))?", st.text().lower())
    return bool(match) and match.group(1) in (None, "true", "on", "1", "yes")


def depth(st, start, end):
    return sum((t.text == "(") - (t.text == ")") for t in st[start:end] if t.kind == "op")


def schema_of(name):
    return name.rsplit(".", 1)[0] if "." in name else "public"


PIECE = re.compile(r"""'(?:[^'\\]|''|\\.)*'|"(?:[^"\\]|\\.)*"|[A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*|\d+(?:\.\d+)?|===?|!==?|<>|&&|\|\||::|[<>]=|\S""")
SQL_WORDS, RULE_WORDS = ("or", "and", "not", ("=",), ("<>", "!=")), ("||", "&&", "!", ("==", "==="), ("!=", "!=="))


def constant(expression, words=SQL_WORDS):
    """True or False when a condition has that value for everybody, as `owner = me or true` has; otherwise None."""
    either, both, no, same, other = words

    def split(tokens, word):
        parts, deep = [[]], 0
        for token in tokens:
            deep += (token in "([{") - (token in ")]}")
            if token == word and not deep:
                parts.append([])
            else:
                parts[-1].append(token)
        return parts

    def value(tokens):
        while len(tokens) > 1 and tokens[0] == "(" and tokens[-1] == ")":
            deep = 0
            for at, token in enumerate(tokens):
                deep += (token == "(") - (token == ")")
                if not deep:
                    break
            if at < len(tokens) - 1:
                break
            tokens = tokens[1:-1]
        for word, decides in ((either, True), (both, False)):
            parts = split(tokens, word)
            if len(parts) > 1:
                found = [value(p) for p in parts]
                return decides if decides in found else None if None in found else not decides
        if tokens[:1] == [no]:
            inner = value(tokens[1:])
            return None if inner is None else not inner
        if words is SQL_WORDS:
            tokens = tokens[1:] if tokens[:1] == ["select"] else tokens
            tokens = tokens[:-2] if tokens[-2:] in (["::", "boolean"], ["::", "bool"]) else tokens
        if tokens in (["true"], ["false"]):
            return tokens == ["true"]
        if len(tokens) == 3 and tokens[1] in same + other and re.match(r"['\"\w]", tokens[0]):
            one, two = (re.sub(r"\s", "", t) if t[0] not in "'\"" else t for t in (tokens[0], tokens[2]))
            if one == two:
                return tokens[1] in same
            if all(re.match(r"['\"\d]|(?:true|false)$", t) for t in (one, two)) and one[0].isdigit() == two[0].isdigit() and one[0].isalpha() == two[0].isalpha():
                return tokens[1] in other
        return None
    try:
        return value(PIECE.findall(expression))
    except RecursionError:
        return None


def is_true(expression):
    return expression is not None and constant(expression.lower()) is True


def switched_off(expression, words=SQL_WORDS):
    """A sentence about a condition that looks like a test and lets everybody through, or an empty string."""
    text = " ".join(expression.split())
    return f" The test is switched off: `{apei_report.one_line(text, 80)}` is true for everybody." if re.search(r"[A-Za-z_]", re.sub(r"\b(?:true|select|boolean|bool)\b", "", text)) and constant(text.lower() if words is SQL_WORDS else text, words) else ""


def runs_its_argument(routine):
    """The parameter that EXECUTE runs as SQL text, or an empty string. A value inside a string, quote_ident(),
    quote_literal(), or format() does not count."""
    for match in re.finditer(r"\bexecute\b(?!\s+(?:on|procedure|function)\b)([^;]*)", routine.body, re.I):
        text = re.sub(r"'(?:[^']|'')*'", " ", match.group(1))
        text = re.split(r"\b(?:into|using)\b", text, flags=re.I)[0]
        text = re.sub(r"\b(?:quote_\w+|format)\s*\((?:[^()]|\([^()]*\))*\)", " ", text, flags=re.I)
        words = {w.lower() for w in re.findall(r"[A-Za-z_]\w*", text)}
        found = next((p for p in routine.parameters if p in words), "")
        if found:
            return found
    return ""


# ---------------------------------------------------------------- SQL rules

CALLER = re.compile(r"auth\s*\.\s*(?:uid|jwt|role|email)|current_setting|request\.jwt|current_\w*(?:user|role|account)|has_(?:role|permission|access)|is_\w*(?:admin|member|owner)", re.I)


class SqlRules:
    def __init__(self, replay, report, supabase, schemas, keep, anonymous, dropped):
        self.r, self.report, self.supabase, self.schemas, self.keep = replay, report, supabase, schemas, keep
        self.known, self.dropped = None, dropped
        self.anonymous = anonymous  # anonymous sign-ins are on, so `authenticated` is every visitor

    def add(self, severity, rule, item, message):
        if self.keep(item.path, item.line):
            self.report.add(severity, rule, item.path, item.line, message, allow_in=self.r.lines.get(item.path))
        else:
            self.dropped.append((severity, rule, item.path, item.line, message, "", self.r.lines.get(item.path)))

    def run(self):
        for table in self.r.tables.values():
            for policy in self.r.waiting.pop(table.name, []):
                table.policies.append(policy)
        with_rls = [t for t in self.r.tables.values() if t.rls or t.policies]
        for table in self.r.tables.values():
            self.table(table, with_rls)
        for name, policies in self.r.waiting.items():
            if self.supabase and name == "storage.objects":
                for policy in policies:
                    self.policy(policy, name, None)
        for view in self.r.views.values():
            self.view(view)
        for routine in [r for rs in self.r.routines.values() for r in rs]:
            self.routine(routine)
        if self.supabase:
            for table in self.r.altered:
                self.add("MEDIUM", "managed-table-altered", table, f"ALTER TABLE {table.name} ... ROW LEVEL SECURITY fails with 'must be owner of table', and the CLI then rolls back the whole migration, policies included. "
                         "Supabase owns this table and has the protection switched on already. Delete the line.")
            self.listing(self.r.waiting.get("storage.objects", []) + [p for t in self.r.tables.values() if t.name == "storage.objects" for p in t.policies])

    def listing(self, policies):
        for policy in policies:
            test = re.sub(r"\s+", " ", policy.using or "").strip("() ")
            named = re.fullmatch(r"bucket_id = '([^']*)'(?: :: text)?", test)
            if policy.permissive and policy.command in ("SELECT", "ALL") and set(policy.roles) & CLIENT_ROLES and named and named.group(1) in {b.lower() for b in self.r.buckets}:
                self.add("LOW", "public-bucket-listing", policy, f'Policy "{policy.name}" lets clients list every file of the public bucket {named.group(1)}. Files in a public bucket open by their address without any policy, '
                         "so drop this one unless the app really shows a list.")

    def reachable(self, item):
        """Can an anonymous or signed-in client reach it through the Data API? True, False, or None for "not since the
        change of 30 October 2026, unless it is granted somewhere else"."""
        if schema_of(item.name) not in self.schemas:
            return False
        if any(rights & {"SELECT", "INSERT", "UPDATE", "DELETE"} for role, (rights, _, _) in item.grants.items()):
            return True
        if {"anon", "authenticated"} <= item.revoked:
            return False
        return None if dated_after(item.path) else True

    def table(self, table, with_rls):
        if table.foreign:
            if self.supabase and self.reachable(table):
                self.add("MEDIUM", "foreign-table-exposed", table, f"Foreign table {table.name} is in an exposed schema, and row level security does not exist for foreign tables, so every client can read all its rows. "
                         f"Move it to a private schema, or REVOKE SELECT ON {table.name} FROM anon, authenticated.")
            return
        if not table.rls:
            if table.policies:
                self.add("HIGH", "policy-without-rls", table, f"{table.name} has {len(table.policies)} policy(ies), but these files never enable row level security on it, so on a new database they do nothing. "
                         f"Add ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY, also if someone switched it on by hand.")
            elif self.supabase:
                reach = self.reachable(table)
                if reach and not self.r.auto_rls:
                    severity = "MEDIUM" if self.r.dynamic_rls else "HIGH"
                    self.add(severity, "rls-disabled", table, f"{table.name} is in an exposed schema without row level security, so anyone who has the public key can read and change every row. "
                             f"Run ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY, then add a policy for each access that is really needed."
                             + (" (A DO block enables it for some tables at run time; check whether this is one.)" if self.r.dynamic_rls else ""))
                elif reach is None and not self.r.auto_rls:
                    self.add("MEDIUM", "rls-disabled", table, f"{table.name} has no row level security. New tables are not exposed since 30 October 2026 unless you grant access, so nobody reaches it yet, "
                             "but the first GRANT to anon or authenticated opens every row. Enable row level security now.")
            else:
                self.sibling(table, with_rls)
            return
        for policy in table.policies:
            self.policy(policy, table.name, table)

    def sibling(self, table, with_rls):
        """Outside Supabase: only a table that holds the same owner column as the protected ones."""
        shared = [c for c in table.columns if re.fullmatch(r"(?:tenant|org|organi[sz]ation|account|workspace|team|company|customer|user|owner)_?id", c)]
        protected = [t for t in with_rls if t.rls and t.columns & set(shared)]
        if len(protected) >= 2:
            self.add("MEDIUM", "rls-missing-on-sibling", table, f"{table.name} has {shared[0]} but no row level security, unlike {', '.join(t.name for t in protected[:3])}. "
                     "If the application role relies on policies, this table shows every owner's rows.")

    def policy(self, policy, table_name, table):
        clients = set(policy.roles) & CLIENT_ROLES
        if not policy.permissive or not clients:
            return
        who = "anyone" if clients & {"anon", "public"} else "every visitor (anonymous sign-ins are on in config.toml, and they get the role authenticated)" if self.anonymous else "every signed-in user"
        label = f'Policy "{policy.name}" on {table_name}'
        command = policy.command
        writes = {"INSERT": "insert rows", "UPDATE": "change every row", "DELETE": "delete every row", "ALL": "read, change, and delete every row"}.get(command, "")
        expressions = " ".join(filter(None, (policy.using, policy.check)))
        if re.search(r"user_metadata|raw_user_meta_data", expressions) and self.supabase:
            self.add("HIGH", "user-metadata-in-policy", policy, f"{label} trusts user_metadata, which users can change themselves with updateUser(). Use app_metadata or a table that only the server writes.")
        test = policy.check if command == "INSERT" else policy.using
        if command == "INSERT" and policy.check is None and policy.using is None:
            self.add("MEDIUM", "policy-matches-nothing", policy, f"{label} is for INSERT but has no WITH CHECK, so it allows nothing. Add WITH CHECK (...).")
        elif writes and is_true(test):
            off = switched_off(test)
            if command == "INSERT" and not off:
                self.add("MEDIUM", "policy-always-true", policy, f"{label} lets {who} {writes} with any content, also in someone else's name. Fine for a contact form; otherwise check the owner column.")
            else:
                self.add("HIGH", "policy-always-true", policy, f"{label} is always true, so {who} can {writes}. Replace {'it' if off else 'true'} with a test on the owner, such as (select auth.uid()) = user_id.{off}"
                         + (" If it is meant for the service role, drop it: that role bypasses row level security." if re.search(r"service|admin|system", policy.name, re.I) else ""))
        elif writes and test and SIGNED_IN.match(re.sub(r"\s+", " ", test)):
            self.add("MEDIUM", "policy-any-user", policy, f"{label} only asks whether someone is signed in, so every account can {writes}. With open sign-up that is everyone"
                     + (", and here even without one: anonymous sign-ins are on in config.toml." if self.anonymous else ".") + " Test the owner or a role.")
        elif command in ("UPDATE", "ALL") and is_true(policy.check) and policy.using and not is_true(policy.using):
            self.add("MEDIUM", "policy-allows-handover", policy, f"{label} limits which rows can be changed, but WITH CHECK (true) lets a user write any owner into them. Leave WITH CHECK out to reuse the USING test, or repeat it.")
        elif table_name == "storage.objects" and writes and test and not re.search(r"auth\s*\.|owner|current_setting|exists|foldername", test):
            self.add("MEDIUM", "storage-open-write", policy, f"{label} checks the bucket but not the user, so {who} can {writes.replace('row', 'file')} in it. Test the owner or a folder named after the user.")
        elif command == "SELECT" and is_true(policy.using) and (off := switched_off(policy.using)):
            self.add("MEDIUM", "policy-always-true", policy, f"{label} lets {who} read every row.{off}")
        elif command == "SELECT" and is_true(policy.using) and table and (clients & {"anon", "public"} or self.anonymous):
            personal = sorted(c for c in table.columns if PERSONAL.match(c))
            if personal:
                self.add("MEDIUM", "personal-data-public", policy, f"{label} lets {who} read every row, and the table has {', '.join(personal[:4])}. Move public fields to their own table or limit the policy.")

    def view(self, view):
        if schema_of(view.name) not in self.schemas or not self.supabase and not any(t.rls for t in self.r.tables.values()):
            return
        if self.supabase and "auth.users" in view.sources and self.reachable(view) is not False:
            self.add("HIGH", "view-exposes-auth-users", view, f"View {view.name} reads auth.users and is in an exposed schema, so clients can read account data such as e-mail addresses. Move it to a private schema or revoke access.")
            return
        behind = [s for s in view.sources if (t := self.r.table(s)) and t.rls]
        if not behind or self.supabase and not self.reachable(view):
            return
        if view.materialized:
            if self.supabase:
                self.add("MEDIUM", "view-bypasses-rls", view, f"Materialized view {view.name} holds a copy of {behind[0]} and cannot have row level security. Move it out of the exposed schema or revoke access.")
        elif not view.invoker:
            self.add("MEDIUM", "view-bypasses-rls", view, f"View {view.name} runs with its owner's rights, so the policies on {', '.join(sorted(behind)[:3])} do not apply to people who query it. "
                     "Create it WITH (security_invoker = true) (PostgreSQL 15 or newer).")

    def checkers(self):
        """The bare names of all functions that look at who is calling, also through another function."""
        if self.known is None:
            routines = [r for rs in self.r.routines.values() for r in rs]
            self.known = {r.name.split(".")[-1].lower() for r in routines if CALLER.search(r.body)}
            called = [(r.name.split(".")[-1].lower(), {w.lower() for w in re.findall(r"\b([A-Za-z_]\w*)\s*\(", r.body)}) for r in routines]
            while found := {name for name, calls in called if name not in self.known and calls & self.known}:
                self.known |= found
        return self.known

    def routine(self, routine):
        checks_caller = routine.name.split(".")[-1].lower() in self.checkers()
        called = self.supabase and schema_of(routine.name) in self.schemas and not routine.trigger and "anon" in routine.callers() and not checks_caller
        argument = runs_its_argument(routine) if called else ""
        left = "" if not {"public", "anon"} & routine.revoked else "The REVOKE in these files is not enough: PUBLIC still has the right. " if "public" not in routine.revoked else \
            "The REVOKE from PUBLIC in these files is not enough: Supabase also grants EXECUTE on new functions to anon and authenticated by name. "
        if argument:
            self.add("HIGH" if routine.definer else "MEDIUM", "function-runs-any-sql", routine, f"Function {routine.name} runs its argument {argument} as SQL, and anyone with the public key can call it through /rest/v1/rpc/{routine.name.split('.')[-1]}"
                     + (". It is SECURITY DEFINER, so that is full access to the database, past every policy. " if routine.definer else ", limited only by the grants and policies of their role. ")
                     + left + "Drop it, or REVOKE EXECUTE FROM PUBLIC, anon, authenticated.")
        if not routine.definer or not (self.supabase or any(t.rls for t in self.r.tables.values())):
            return
        if not routine.search_path:
            self.add("MEDIUM", "definer-search-path", routine, f"Function {routine.name} is SECURITY DEFINER without a fixed search_path. A caller can put an object of their own in front and have it run with the owner's rights. "
                     "Add SET search_path = '' and write schema names in the body.")
        if called and not argument:
            self.add("MEDIUM", "definer-callable", routine, f"Function {routine.name} skips row level security and can be called by anyone through /rest/v1/rpc, and it never looks at who is calling. {left}"
                     f"Run REVOKE EXECUTE ON FUNCTION {routine.name} FROM PUBLIC, anon, authenticated, or check auth.uid() inside.")


def natural(text):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", text) if p]


def supabase_project(path):
    """The folder that holds supabase/, when the path is that folder or lies in it. Otherwise None."""
    path = path.resolve()
    return next((p.parent for p in (path, *path.parents) if p.name == "supabase" and any((p / k).is_dir() for k in ("migrations", "schemas")) and not (p / ".git").exists()), None)


def supabase_files(root, exclude):
    return [n for n in apei_report.walk(root, exclude) if n.startswith("supabase/") or n.endswith("package.json")]


def check_sql(root, names, report, keep, dropped):
    """Groups SQL files per project (each supabase/ folder on its own) and replays them. Findings on lines that do
    not count go into the list `dropped`."""
    groups = defaultdict(list)
    for name in names:
        if not name.endswith(".sql") or TEST.search(name) or DOWN.search(name) or re.search(r"(?:^|/)seeds?[\w.-]*\.sql$|(?:^|/)seeds?/", name, re.I):
            continue
        match = re.match(r"(.*?(?:^|/)supabase)/(migrations|schemas)/", name)
        if match:
            groups[(match.group(1), match.group(2))].append(name)
        else:
            groups[(migration_root(name), "sql")].append(name)
    manifests = " ".join(apei_report.read_text(root / n) or "" for n in names if re.search(r"(?:^|/)package\.json$", n))
    supabase_code, neon_code = "@supabase/" in manifests, "@neondatabase/" in manifests
    for (folder, kind), files in sorted(groups.items()):
        if kind == "schemas" and (folder, "migrations") in groups:
            continue
        texts = {n: apei_report.read_text(root / n) for n in files}
        for name in [n for n, t in texts.items() if t is None]:
            report.skip(name, "cannot be read as text")
            del texts[name]
        whole = "\n".join(texts.values())
        if kind == "sql" and not re.search(r"\brow\s+level\s+security\b|\bcreate\s+policy\b", whole, re.I):
            continue
        # Neon and others also offer auth.uid() and the role authenticated, but no Data API that is on by itself.
        other_host = bool(re.search(r"\bneon(?:db|\.tech|\.com)?\b", whole, re.I)) and not re.search(r"supabase", whole, re.I) or neon_code and not supabase_code
        supabase = kind != "sql" or not other_host and bool(re.search(r"\bauth\.uid\s*\(|\bto\s+(?:anon|authenticated)\b|\bstorage\.objects\b", whole, re.I)) and (supabase_code or "auth.uid" in whole)
        schemas = exposed(root, folder) if kind != "sql" else {"public"}
        replay = Replay(report)
        for name in sorted(texts, key=natural):
            report.checked += replay.run(name, texts[name])
        anonymous = kind != "sql" and bool(re.search(r"(?m)^[ \t]*enable_anonymous_sign_ins[ \t]*=[ \t]*true\b", apei_report.read_text(root / folder / "config.toml") or ""))
        SqlRules(replay, report, supabase, schemas, keep, anonymous, dropped).run()
        enabled = sum(t.rls for t in replay.tables.values())
        report.note(f"{folder or '.'}: replayed {len(texts)} SQL file(s) as {'a Supabase project' if supabase else 'plain PostgreSQL' + (' (the files or package.json name Neon, and nothing names Supabase)' if other_host and kind == 'sql' else '')}; {len(replay.tables)} table(s), {enabled} with row level security"
                    + ("; an event trigger enables it for new tables" if replay.auto_rls else ""))


def migration_root(name):
    parts = name.split("/")[:-1]
    for index, part in enumerate(parts):
        if re.search(r"migrat|drizzle|schemas?$|^sql$|^db$", part, re.I):
            return "/".join(parts[:index + 1])
    return "/".join(parts)


def exposed(root, folder):
    text = apei_report.read_text(root / folder / "config.toml") or ""
    match = re.search(r"^\[api\][^\[]*?^schemas\s*=\s*\[([^\]]*)\]", text, re.M | re.S)
    found = set(re.findall(r"[\"']([^\"']+)[\"']", match.group(1))) if match else {"public"}
    return found - {"storage", "graphql_public"} or {"public"}


# ---------------------------------------------------------------- Firebase

RULE_TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|\s+|[A-Za-z_][\w.]*|\d+|/(?:\{[\w=*]+\}|\$\([^)]*\)|[\w$.%-]+)|&&|\|\||==|!=|<=|>=|.', re.S)


def rules_tokens(text):
    found, line = [], 1
    for match in RULE_TOKEN.finditer(text):
        value = match.group()
        if not value.isspace() and value[:2] not in ("//", "/*"):
            found.append((value, line))
        line += value.count("\n")
    return found


def check_rules_file(report, name, text, today):
    """Firestore and Storage rules: every `allow` with the path it stands on."""
    tokens, path, stack, at = rules_tokens(text), [], [], 0
    lines = text.splitlines()
    while at < len(tokens):
        value, line = tokens[at]
        if value == "match":
            at += 1
            pattern = ""
            while at < len(tokens) and tokens[at][0] != "{":
                pattern += tokens[at][0]
                at += 1
            stack.append(pattern)
        elif value == "{":
            stack.append("")
        elif value == "}":
            if stack:
                stack.pop()
        elif value == "allow":
            at += 1
            verbs, condition = [], []
            while at < len(tokens) and tokens[at][0] not in (":", ";"):
                if tokens[at][0] != ",":
                    verbs.append(tokens[at][0])
                at += 1
            if at < len(tokens) and tokens[at][0] == ":":
                at += 2  # skip `: if`
                while at < len(tokens) and tokens[at][0] != ";" and not (tokens[at][0] in ("allow", "match", "}") and not balance(condition)):
                    condition.append(tokens[at][0])
                    at += 1
                if at < len(tokens) and tokens[at][0] != ";":
                    at -= 1
            judge_allow(report, name, lines, line, "".join(s for s in stack if s), verbs, " ".join(condition), today)
        at += 1


def balance(tokens):
    return sum((t == "(") + (t == "[") - (t == ")") - (t == "]") for t in tokens)


def judge_allow(report, name, lines, line, path, verbs, condition, today):
    path = re.sub(r"^/databases/\{\w+\}/documents|^/b/[^/]+/o", "", path) or path or "/"
    writes = [v for v in verbs if v in ("write", "create", "update", "delete")]
    everything = bool(re.fullmatch(r"/\{\w+=\*\*\}", path))
    always, off = constant(condition, RULE_WORDS), switched_off(condition, RULE_WORDS)
    condition = condition.strip("() ")
    storage = any("firebase.storage" in row for row in lines[:line])
    place = ("every file" if storage else "every document") if everything else path
    if condition == "" or always:
        if writes:
            report.add("HIGH", "rules-open", name, line, f"Anyone, also without an account, can {' and '.join(verbs)} {place}. Rules are combined with OR, so stricter rules elsewhere do not help. "
                       f"Require request.auth and test the owner.{off}", allow_in=lines)
        elif off and not everything:
            report.add("MEDIUM", "rules-open", name, line, f"Anyone, also without an account, can read {place}.{off}", allow_in=lines)
        elif everything:
            report.add("MEDIUM" if storage else "HIGH", "rules-open", name, line, f"Anyone, also without an account, can read {place}. Rules are combined with OR, so stricter rules elsewhere do not help.", allow_in=lines)
        return
    match = re.fullmatch(r"request\.time < timestamp\.date \( (\d+) , (\d+) , (\d+)", condition)
    if match:
        try:
            end = datetime.date(*map(int, match.groups()))
        except ValueError:
            end = None
        if end and end > today:
            report.add("HIGH", "rules-test-mode", name, line, f"Test mode: until {end} anyone, also without an account, can {' and '.join(verbs)} {place}. After that day every request is refused. Write real rules now.", allow_in=lines)
        elif end:
            report.add("MEDIUM", "rules-test-mode", name, line, f"Test mode ended on {end}, so every client request to {place} is refused since then. Write real rules; do not move the date.", allow_in=lines)
        return
    if re.fullmatch(r"request\.auth != null|request\.auth\.uid != null|request\.auth != null && request\.auth\.uid != null|isSignedIn \( |isAuthenticated \( ", condition) and set(writes) - {"create"}:
        report.add("MEDIUM", "rules-any-user", name, line, f"Every signed-in account can {' and '.join(verbs)} {place}, also other people's data. Compare request.auth.uid with the owner in the document or the path.", allow_in=lines)


def check_email_trust(report, name, lines):
    """An e-mail address from the token proves nothing until it is verified: anyone can sign up with any address."""
    if any("email_verified" in line.split("//")[0] for line in lines):
        return
    for number, line in enumerate(lines, 1):
        if re.search(r"\bauth\.token\.email\b(?!\w)", re.sub(r"//.*", "", line)):
            report.add("MEDIUM", "rules-unverified-email", name, number, "This rule trusts the e-mail address in the token, but nothing in the file asks for email_verified. With password sign-up anyone can register "
                       "somebody else's address. Add request.auth.token.email_verified == true.", allow_in=lines)
            return


# ---------------------------------------------------------------- Firebase SQL Connect (Data Connect)

OPERATION = re.compile(r"\b(query|mutation)\s+(\w+)[^{@]*?(?=@|\{)")
WRITES = re.compile(r"\b\w+_(?:insert|insertMany|upsert|upsertMany|update|updateMany|delete|deleteMany)\b")


def check_sql_connect(report, name, text, keep):
    """Operations of a connector: each one is an endpoint that clients call by name."""
    lines = text.splitlines()
    plain = re.sub(r'"""[\s\S]*?"""|"(?:[^"\\\n]|\\.)*"|#[^\n]*', lambda m: m.group() if m.group()[0] == '"' and m.group()[:3] != '"""' else re.sub(r"[^\n]", " ", m.group()), text)
    starts = list(OPERATION.finditer(plain))
    for match, after in zip(starts, [*starts[1:], None]):
        body = plain[match.start():after.start() if after else len(plain)]
        line = text.count("\n", 0, match.start()) + 1
        level = re.search(r"@auth\s*\([^)]*\blevel\s*:\s*(\w+)[^)]*\)", body)
        written = sorted(set(WRITES.findall(body)))
        if not level or not written or match.group(1) != "mutation" or "insecureReason" in level.group() or not keep(name, line):
            continue
        if level.group(1) == "PUBLIC":
            report.add("HIGH", "connector-open", name, line, f"Mutation {match.group(2)} is PUBLIC, so anyone, also without an account, can call {written[0]}. Use level: USER and compare the owner with auth.uid, "
                       "or give an insecureReason if this is meant.", allow_in=lines)
        elif level.group(1).startswith("USER") and "auth.uid" not in body and "@check" not in body and any(not re.search(r"_insert(?:Many)?$", w) for w in written):
            report.add("MEDIUM", "connector-any-user", name, line, f"Mutation {match.group(2)} only asks for a signed-in user and never compares auth.uid, so every account can call {written[0]} on other people's rows. "
                       'Add the owner to the filter, such as { eq_expr: "auth.uid" }.', allow_in=lines)


def strip_json(text):
    """JSON with comments, as database.rules.json allows, without changing line numbers."""
    return re.sub(r'"(?:[^"\\\n]|\\.)*"|//[^\n]*|/\*.*?\*/', lambda m: m.group() if m.group()[0] == '"' else re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def check_database_rules(report, name, text, today):
    try:
        data = json.loads(re.sub(r",(\s*[}\]])", r"\1", strip_json(text)))
    except (json.JSONDecodeError, RecursionError) as error:
        report.skip(name, f"not valid JSON: {error}")
        return
    lines = text.splitlines()

    def visit(node, path):
        for key, value in node.items():
            if key in (".read", ".write"):
                line = next((n for n, row in enumerate(lines, 1) if f'"{key}"' in row and (path == "/" or True) and spelled(value) in row.replace("'", '"').replace(" ", "")), 0)
                verb, plain = key[1:], re.sub(r"\s+", " ", str(value)).strip().lower()
                if constant(plain, RULE_WORDS) and (verb == "write" or path == "/" or switched_off(plain, RULE_WORDS)):
                    report.add("HIGH" if verb == "write" or path == "/" else "MEDIUM", "rules-open", name, line, f"Anyone, also without an account, can {verb} {'the whole database' if path == '/' else path}. A rule on a parent also covers everything below it.{switched_off(plain, RULE_WORDS)}", allow_in=lines)
                elif match := re.fullmatch(r"now < (\d{12,13})", plain):
                    end = datetime.datetime.fromtimestamp(int(match.group(1)) / 1000, datetime.timezone.utc).date()
                    severity = "HIGH" if end > today else "MEDIUM"
                    report.add(severity, "rules-test-mode", name, line, f"Test mode for {verb} at {path}: " + (f"open to everyone until {end}, then closed." if end > today else f"it ended on {end}, and every request is refused since then.")
                               + " Write real rules.", allow_in=lines)
                elif re.fullmatch(r"auth !==? null|auth\.uid !==? null", plain) and verb == "write":
                    report.add("MEDIUM", "rules-any-user", name, line, f"Every signed-in account can write {'the whole database' if path == '/' else path}. Compare auth.uid with the owner in the path.", allow_in=lines)
            elif isinstance(value, dict):
                visit(value, path.rstrip("/") + "/" + key)
    if isinstance(data, dict) and isinstance(data.get("rules"), dict):
        visit(data["rules"], "/")


def spelled(value):
    return json.dumps(value).replace("'", '"').replace(" ", "") if not isinstance(value, str) else value.replace("'", '"').replace(" ", "")


# ---------------------------------------------------------------- service key

PUBLIC_PREFIX = r"(?:NEXT_PUBLIC|VITE|EXPO_PUBLIC|REACT_APP|NUXT_PUBLIC|PUBLIC|GATSBY|VUE_APP)"
PUBLIC_SECRET = re.compile(rf"\b({PUBLIC_PREFIX}_\w*(?:SERVICE_ROLE|SERVICE_KEY|SECRET_KEY|SUPABASE_SECRET|ADMIN_KEY|PRIVATE_KEY)\w*)\b")
SERVICE_NAME = re.compile(r"\b(?:SUPABASE_SERVICE_ROLE_KEY|SUPABASE_SERVICE_KEY|SUPABASE_SECRET_KEYS?|SERVICE_ROLE_KEY)\b")
JWT = re.compile(r"\beyJ[\w-]{10,}\.(eyJ[\w-]{10,})\.[\w-]{20,}")
SECRET = re.compile(r"\bsb_secret_(?!\w*(?:0123456|1234567|abcdefg|xxxxx|example|placeholder|your_))[\w-]{20,}", re.I)
KEY_FILES = re.compile(r"\.(?:js|jsx|mjs|cjs|ts|tsx|vue|svelte|astro|html|dart|swift|kt|java|json|toml|ya?ml|py|rb|go|php|cs|sh|env|xml|plist)$|(?:^|/)\.env[\w.]*$")


def check_keys(report, name, text, keep):
    if not any(word in text for word in ("SERVICE_", "SECRET", "ADMIN_KEY", "PRIVATE_KEY", "sb_secret_", "eyJ")):
        return
    lines = text.splitlines()
    client = re.match(r"\s*(?:/\*.*?\*/\s*|//[^\n]*\n\s*)*[\"']use client[\"']", text, re.S) or name.endswith((".svelte", ".vue")) and "server" not in name
    for number, line in enumerate(lines, 1):
        if not keep(name, number):
            continue
        match = PUBLIC_SECRET.search(line)
        if match and not re.search(r"PUBLISHABLE|ANON", match.group(1)) and not re.match(r"\s*(?:#|//|\*)", line):
            report.add("HIGH", "secret-in-public-variable", name, number, f"{match.group(1)}: the prefix makes the build put this value into the JavaScript that every visitor downloads. Rename it without the prefix, use it on the server only, and replace the key.", allow_in=lines)
        elif client and SERVICE_NAME.search(line):
            report.add("HIGH", "service-key-in-client", name, number, "This file runs in the browser and uses the service key, which bypasses every row level security policy. Move the call to a server route.", allow_in=lines)
        if SECRET.search(line) or any(service_role(m.group(1)) for m in JWT.finditer(line)):
            report.add("HIGH", "service-key-committed", name, number, "A Supabase service key is written in this file. It bypasses row level security for every table. Replace the key in the dashboard, then read it from the environment.", allow_in=lines)


def service_role(payload):
    """True for a Supabase service_role token, except the public demo key of the local CLI."""
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return False
    return isinstance(data, dict) and data.get("role") == "service_role" and data.get("iss") != "supabase-demo"


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="Checks row level security, Firebase rules, service keys in client code, and routes that lack the guard of their siblings.")
    parser.add_argument("path", nargs="?", default=".", help="project folder or one file (default: the current folder)")
    parser.add_argument("--base", metavar="REF", help="report findings on lines added since the branch left REF, and HIGH ones that the change causes on older lines")
    parser.add_argument("--today", metavar="YYYY-MM-DD", type=datetime.date.fromisoformat, default=datetime.date.today(), help="date for expired test-mode rules (default: today)")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("access-rules-check")
    path = Path(args.path)
    if not path.exists():
        report.skip(args.path, "does not exist")
        return report.finish(args)
    root = path if path.is_dir() else path.parent
    names = [path.name] if path.is_file() else apei_report.walk(root, args.exclude)
    keep, inside, dropped = lambda name, line: True, "", []
    if project := supabase_project(path):
        # The state of a table is the sum of all migrations, so the whole folder is replayed for one file of it.
        inside = path.resolve().relative_to(project).as_posix()
        root, names = project, supabase_files(project, args.exclude)
        names += [inside] if path.is_file() and inside not in names else []
        keep = lambda name, line: name == inside or name.startswith(inside + "/")
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
        chosen = keep
        keep = lambda name, line: chosen(name, line) and line in added.get(name, {})

    check_sql(root, names, report, keep, dropped)
    if args.base and any(Path(n).as_posix().endswith((".sql", "/config.toml")) for n in apei_report.changed_files(root, args.base) or ()):
        def judge(folder):
            found = []
            check_sql(folder, supabase_files(folder, args.exclude) if inside else apei_report.walk(folder, args.exclude), apei_report.Report("before"), lambda name, line: False, found)
            return found
        base_tree.add_caused(report, root, args.base, dropped, re.compile(r"\.sql$|(?:^|/)(?:package\.json|config\.toml)$"), judge)
    for name in names:
        rules = name.endswith(".rules") or re.search(r"(?:^|/)[\w.-]*(?:database|firebase)[\w.-]*rules[\w.-]*\.json$", name)
        code = Path(name).suffix.lower() in route_guards.SUFFIXES
        connector = name.endswith((".gql", ".graphql"))
        if inside and name != inside and not name.startswith(inside + "/"):
            continue
        if not rules and not code and not connector and (not KEY_FILES.search(name) or name.endswith(".gitleaks.toml")) or TEST.search(name) or args.base and name not in added:
            continue
        text = apei_report.read_text(root / name, 3_000_000)
        if text is None:
            if rules or path.is_file():
                report.skip(name, "cannot be read as text")
            continue
        if connector:
            if "@auth" in text and re.search(r"@auth\s*\(\s*(?:level|expr|insecureReason)\s*:", text):
                report.checked += 1
                check_sql_connect(report, name, text, keep)
            continue
        report.checked += 1
        if rules:
            before = len(report.findings)
            if name.endswith(".json"):
                check_database_rules(report, name, text, args.today)
            elif "service" in text and "allow" in text:
                check_rules_file(report, name, text, args.today)
                check_email_trust(report, name, text.splitlines())
            report.findings[before:] = [f for f in report.findings[before:] if keep(name, f["line"])]
            continue
        check_keys(report, name, text, keep)
        if code:
            for severity, line, message in route_guards.unguarded(name, text, report):
                if keep(name, line):
                    report.add(severity, "route-without-guard", name, line, message, allow_in=text.splitlines())
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
