"""Turns migration files into a list of operations that the rules can judge.

Read: SQL (also what Prisma, Drizzle, Flyway, goose, dbmate, sqlx, golang-migrate, and Supabase use),
Django and Alembic (through ast), Rails (a line reader for the migration DSL), and the SQL strings of
TypeORM. Nothing is executed. What cannot be read is recorded in Migration.unread.
"""

import ast
import re

from sqlread import SqlError, Statement, closing, commas, name_at, statements


class Op:
    """One schema or data operation. Attributes that were not set read as None."""

    def __init__(self, kind, table="", line=0, column="", **more):
        self.kind, self.table, self.line, self.column = kind, table, line, column
        self.__dict__.update(more)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None

    def __repr__(self):
        return f"Op({self.__dict__})"


class Migration:
    def __init__(self, path, text, framework):
        self.path, self.framework = path, framework
        self.lines = text.splitlines()
        self.ops, self.unread = [], []
        self.transaction = None      # True, False, or None when the runner decides
        self.down = None             # True, False, or None when the framework expects none
        self.down_note = ""
        self.dialect = ""
        self.revision = self.parent = None
        self.failed = ""
        self.empty_database = False  # runs only on a new installation, where every table is empty


# ---------------------------------------------------------------- SQL

DOWN = re.compile(r"^[ \t]*(?:--|#)\s*(?:\+goose\s+down\b|migrate:down\b|!downs\b|@undo\b|down migration\b|\+migrate\s+down\b|\+micrate\s+down\b)", re.I | re.M)
UP = re.compile(r"^[ \t]*(?:--|#)\s*(?:\+goose\s+up\b|migrate:up\b|!ups\b|up migration\b|\+migrate\s+up\b|\+micrate\s+up\b)", re.I | re.M)
NO_TX = re.compile(r"^[ \t]*--\s*(?:\+goose\s+NO\s+TRANSACTION|migrate:up\b.*transaction:\s*false|no-transaction|\+migrate\s+up\b.*notransaction|atlas:txmode\s+none)", re.I | re.M)


def read_sql(migration, text, mysql):
    down = DOWN.search(text)
    marked = UP.search(text)
    if marked:
        migration.down = bool(down and text[down.end():].strip(" \n\r\t;"))
        migration.transaction = not NO_TX.search(text) if re.search(r"goose|migrate:", marked.group(), re.I) else None
        if migration.framework == "sql":
            migration.framework = "goose" if "goose" in marked.group().lower() else "dbmate" if "migrate:up" in marked.group() else "sql"
    elif NO_TX.search(text):
        migration.transaction = False
    if down and (not marked or marked.start() < down.start()):
        text = text[:down.start()]
    elif down and marked:
        text = "\n" * text.count("\n", 0, marked.start()) + text[marked.start():]
    try:
        parsed = statements(text, mysql)
    except SqlError as error:
        migration.failed = f"line {error.line}: {error}"
        return
    sql_ops(migration, parsed, mysql)


def sql_ops(migration, parsed, mysql):
    for statement in parsed:
        migration.ops += sql_statement(migration, statement, mysql)


def text_ops(migration, text, line, mysql):
    """Operations of a SQL string inside another language."""
    try:
        parsed = statements(text, mysql, line)
    except SqlError as error:
        migration.unread.append((error.line, f"SQL string: {error}"))
        return []
    found = []
    for statement in parsed:
        found += sql_statement(migration, statement, mysql)
    return found


def sql_statement(migration, st, mysql):
    first, second, line = st.up(0), st.up(1), st.line
    if first == "DO" and not mysql:
        body = next((t for t in st if t.kind == "str"), None)
        return block_ops(migration, body, mysql) if body else []
    if first in ("BEGIN", "START"):
        return [Op("begin", line=line)]
    if first in ("COMMIT", "END", "ROLLBACK"):
        return [Op("commit", line=line)]
    if first == "SET" or (first == "SELECT" and st.has("SET_CONFIG") > 0):
        text = st.text().lower()
        if "lock_timeout" in text or "lock_wait_timeout" in text:
            return [Op("lock_timeout", line=line)]
        if "foreign_key_checks" in text:
            return [Op("fk_checks_off", line=line, off=text.rstrip().endswith(("0", "off")))]
        return []
    if first == "CREATE":
        return create_ops(st, mysql)
    if first == "ALTER" and second == "TABLE":
        return alter_table(st, mysql)
    if first == "ALTER" and second == "TYPE":
        return alter_type(st)
    if first == "ALTER" and second == "INDEX":
        return []
    if first == "DROP":
        return drop_ops(st, mysql)
    if first == "RENAME" and second == "TABLE":
        return [Op("rename_table", name_at(part, 0)[0], line) for part in commas(st, 2)]
    if first == "TRUNCATE":
        start = 2 if second == "TABLE" else 1
        start += st.up(start) == "ONLY"
        return [Op("truncate", name_at(part, 0)[0], line, cascade=st.up(len(st) - 1) == "CASCADE") for part in commas(st, start)]
    if first == "WITH":  # a data-changing statement after its CTEs
        for index in range(len(st)):
            if st.up(index) in ("UPDATE", "DELETE") and depth_at(st, index) == 0 and st[index - 1].text == ")":
                return data_ops(Statement(st[index:]), line)
        return []
    if first in ("UPDATE", "DELETE"):
        return data_ops(st, line)
    if first in ("VACUUM", "CLUSTER", "REINDEX") and not mysql:
        if first == "VACUUM" and st.has("FULL") < 0:
            return []
        if st.has("CONCURRENTLY") > 0:
            return [Op("concurrent", line=line, what="REINDEX CONCURRENTLY")]
        at = next((n for n in range(1, len(st)) if st.up(n) not in ("FULL", "TABLE", "INDEX", "VERBOSE", "ANALYZE", "SCHEMA", "DATABASE", "SYSTEM")
                   and st[n].kind in ("word", "name")), len(st))
        return [Op("maintenance", name_at(st, at)[0], line, what="VACUUM FULL" if first == "VACUUM" else first)]
    if first == "REFRESH" and st.has("CONCURRENTLY") < 0:
        return [Op("refresh", name_at(st, 3)[0], line)]
    if first == "LOCK" and not mysql:
        start = 2 if second == "TABLE" else 1
        return [Op("lock_table", name_at(st, start)[0], line)] if st.has("SHARE", "UPDATE") < 0 else []
    return []


def depth_at(st, end):
    return sum((t.text == "(") - (t.text == ")") for t in st[:end] if t.kind == "op")


def block_ops(migration, body, mysql):
    """Statements inside DO $$ ... $$. Conditions are ignored: the statement may run."""
    try:
        parsed = statements(body.text, mysql, body.line)
    except SqlError as error:
        migration.unread.append((error.line, f"DO block: {error}"))
        return []
    found = []
    for st in parsed:
        start = 0
        for index in range(len(st)):
            if st.up(index) in ("BEGIN", "THEN", "ELSE", "LOOP") and depth_at(st, index) == 0:
                start = index + 1
        inner = Statement(st[start:])
        if inner.up(0) in ("END", "COMMIT", "ROLLBACK", "BEGIN", "START"):
            continue
        if inner.up(0) == "EXECUTE":
            text = executed_text(inner)
            ops = text_ops(migration, text, inner.line, mysql) if text else []
            if not text or (HOLE in text and not ops) or any(HOLE in op.table for op in ops):
                migration.unread.append((inner.line, "EXECUTE in a DO block builds its SQL at run time"))
            found += [op for op in ops if HOLE not in op.table]
            continue
        found += sql_statement(migration, inner, mysql)
    return found


HOLE = "x_unknown"


def executed_text(st):
    """The SQL of EXECUTE '...' or EXECUTE format('...', ...), with a placeholder for each value that only the
    run knows, or an empty string when the text itself is put together at run time."""
    if len(st) > 1 and st[1].kind == "str" and (len(st) == 2 or st.up(2) in ("USING", "INTO")):
        return st[1].text
    if st.up(1) == "FORMAT" and len(st) > 3 and st[2].text == "(" and st[3].kind == "str" and closing(st, 2) in (len(st), len(st) - 1) and st[4:5] and st[4].text in (",", ")"):
        return re.sub(r"%(?:\d+\$)?(?:-?\d+)?([IsL%])", lambda m: {"L": "'x'", "%": "%"}.get(m.group(1), HOLE), st[3].text)
    return ""


def data_ops(st, line):
    kind = "update" if st.up(0) == "UPDATE" else "delete"
    start = 1
    while st.up(start) in ("FROM", "ONLY", "LOW_PRIORITY", "IGNORE", "QUICK"):
        start += 1
    table, _ = name_at(st, start)
    where = next((n for n in range(len(st)) if st.up(n) == "WHERE" and depth_at(st, n) == 0), -1)
    condition = Statement(st[where + 1:]) if where > 0 else None
    null_column = ""
    if condition and len(condition) <= 6 and condition.has("IS", "NULL") > 0:
        null_column = name_at(condition, 0)[0].split(".")[-1]
    limited = st.has("LIMIT") > 0
    strings = [t.text for t in st if t.kind == "str"]
    return [Op(kind, table, line, where=bool(condition), null_column=null_column, limited=limited, strings=strings)]


def create_ops(st, mysql):
    line, at = st.line, 1
    if st.up(at) == "OR":
        at += 2
    temporary = False
    while st.up(at) in ("GLOBAL", "LOCAL", "TEMPORARY", "TEMP", "UNLOGGED", "UNIQUE", "FULLTEXT", "SPATIAL", "RECURSIVE", "FOREIGN"):
        temporary = temporary or st.up(at).startswith("TEMP")
        at += 1
    what = st.up(at)
    if what == "TABLE":
        at += 1
        maybe = st.has("IF", "NOT", "EXISTS") == at
        at += 3 * maybe
        table, at = name_at(st, at)
        columns = {}
        if at < len(st) and st[at].text == "(":
            for part in commas(st, at + 1, closing(st, at)):
                if part and not (part[0].kind == "word" and part.up(0) in TABLE_ITEMS):
                    column, spec = column_spec(part, mysql)
                    columns[column.lower()] = spec
        parent = st.has("PARTITION", "OF") + 2
        parent, after = name_at(st, parent) if parent > 1 else ("", at)
        return [Op("create_table", table, line, columns=columns, temporary=temporary, partitioned=st.has("PARTITION", "BY") > 0, checked=st.has("CHECK") > 0, if_not_exists=maybe,
                   default_of=parent if parent and any(st.up(n) == "DEFAULT" and depth_at(st, n) == 0 for n in range(after, len(st))) else "")]
    if what == "INDEX":
        unique, kind = st.up(1) == "UNIQUE" or st.up(3) == "UNIQUE", st.up(1)
        at += 1
        concurrent = st.up(at) == "CONCURRENTLY"
        on = st.has("ON", start=at)
        only = st.up(on + 1) == "ONLY"
        table, after = name_at(st, on + 1 + only) if on > 0 else ("", at)
        index_name = name_at(st, at + concurrent + (3 if st.up(at + concurrent) == "IF" else 0))[0] if st.up(at + concurrent) != "ON" else ""
        return [Op("add_index", table, line, concurrent=concurrent, unique=unique, only=only, index=index_name,
                   slow=mysql and kind in ("FULLTEXT", "SPATIAL"), if_not_exists=st.up(at + concurrent) == "IF")]
    if what == "TYPE":
        name, after = name_at(st, at + 1)
        if st.up(after) == "AS" and st.up(after + 1) == "ENUM":
            return [Op("create_type", name, line)]
    if what == "TRIGGER" and not mysql:
        on = st.has("ON")
        return [Op("add_trigger", name_at(st, on + 1)[0], line)] if on > 0 else []
    return []


def drop_ops(st, mysql):
    line, what, at = st.line, st.up(1), 2
    concurrent = st.up(at) == "CONCURRENTLY"
    at += concurrent
    if st.up(at) == "IF":
        at += 2
    if what in ("TABLE", "INDEX", "TYPE"):
        kind = {"TABLE": "drop_table", "INDEX": "drop_index", "TYPE": "drop_type"}[what]
        return [Op(kind, name_at(part, 0)[0], line, concurrent=concurrent, cascade=not mysql and st.up(len(st) - 1) == "CASCADE") for part in commas(st, at)]
    return []


def alter_type(st):
    name, at = name_at(st, 2)
    if st.up(at) == "ADD" and st.up(at + 1) == "VALUE":
        value = next((t.text for t in st[at + 2:] if t.kind == "str"), "")
        return [Op("enum_add", name, st.line, value=value)]
    if st.up(at) == "RENAME" and st.up(at + 1) == "VALUE":
        value = next((t.text for t in st[at + 2:] if t.kind == "str"), "")
        return [Op("enum_rename", name, st.line, value=value)]
    if st.up(at) == "RENAME" and st.up(at + 1) == "TO":
        return [Op("rename_type", name, st.line, to=name_at(st, at + 2)[0])]
    return []


TABLE_ITEMS = {"CONSTRAINT", "PRIMARY", "UNIQUE", "FOREIGN", "CHECK", "EXCLUDE", "LIKE", "INDEX", "KEY", "FULLTEXT", "SPATIAL", "PERIOD"}
_AFTER_TYPE = {"NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK", "GENERATED", "CONSTRAINT", "COLLATE", "AUTO_INCREMENT",
               "COMMENT", "ON", "KEY", "FIRST", "AFTER", "AS", "USING", "STORAGE", "COMPRESSION", "INVISIBLE", "VISIBLE", "CHARACTER", "CHARSET"}
VOLATILE = {"random", "gen_random_uuid", "gen_random_bytes", "uuid_generate_v1", "uuid_generate_v1mc", "uuid_generate_v4", "uuidv4", "uuidv7",
            "clock_timestamp", "timeofday", "nextval", "setval", "txid_current", "random_normal"}
STABLE = {"now", "current_timestamp", "current_date", "current_time", "localtime", "localtimestamp", "statement_timestamp", "transaction_timestamp",
          "timezone", "to_timestamp", "md5", "lower", "upper", "coalesce", "jsonb_build_object", "json_build_object", "jsonb_build_array",
          "to_jsonb", "current_setting", "current_user", "date_trunc", "array", "cast", "decode", "encode", "make_interval", "to_tsvector",
          "concat", "extract", "nullif", "json_array", "json_object", "digest", "session_user", "format", "interval", "row", "sha256"}


def column_spec(st, mysql):
    """(name, facts) of a column definition: `name type ... constraints`."""
    if not st:
        return "", {}
    name, at = name_at(st, 0)
    end, depth = at, 0
    while end < len(st):
        token = st[end]
        if depth == 0 and token.kind == "word" and st.up(end) in _AFTER_TYPE and not (st.up(end) == "CHARACTER" and end == at) and end > at:
            break
        if token.kind == "op":
            depth += (token.text == "(") - (token.text == ")")
        end += 1
    kind = st.text(at, end).lower().replace(" ( ", "(").replace(" )", ")").replace(" , ", ",").replace(" . ", ".")
    spec = {"type": kind, "not_null": st.has("NOT", "NULL", start=end) >= 0, "primary": st.has("PRIMARY", "KEY", start=end) >= 0,
            "unique": any(st.up(n) == "UNIQUE" for n in range(end, len(st))), "references": st.has("REFERENCES", start=end) >= 0,
            "check": st.has("CHECK", start=end) >= 0, "default": None, "volatile": "", "identity": st.has("AS", "IDENTITY", start=end) >= 0,
            "auto": st.has("AUTO_INCREMENT", start=end) >= 0,
            "stored": st.has("AS", start=end) >= 0 and st.has("STORED", start=end) >= 0,
            "generated": (st.has("GENERATED", start=end) >= 0 or (mysql and st.has("AS", start=end) >= 0))}
    if re.fullmatch(r"(?:small|big)?serial[248]?", kind):
        spec["volatile"], spec["default"] = kind, kind
    where = st.has("DEFAULT", start=end)
    if where >= 0 and not (st.up(where - 1) == "BY"):
        spec["default"], spec["volatile"] = default_facts(st, where + 1)
    return name, spec


def default_facts(st, at):
    """(default text, name of a volatile or unknown function in it)."""
    end, depth = at, 0
    while end < len(st):
        if depth == 0 and end > at and st.up(end) in _AFTER_TYPE:
            break
        if st[end].kind == "op":
            depth += (st[end].text == "(") - (st[end].text == ")")
        end += 1
    risky = ""
    for index in range(at, end - 1):
        if st[index].kind in ("word", "name") and st[index + 1].text == "(" and st[index - 1].text != "::":
            function = st[index].text.lower()
            if function in VOLATILE:
                risky = function
            elif function not in STABLE and not risky and not re.match(r"(?:var|n?var)?char|numeric|decimal|timestamp|time|bit", function):
                risky = function + "?"
    return st.text(at, end), risky


def alter_table(st, mysql):
    at = 2
    if st.up(at) == "IF":
        at += 2
    at += st.up(at) == "ONLY"
    table, at = name_at(st, at)
    if at < len(st) and st[at].text == "*":
        at += 1
    actions = commas(st, at)
    options = " ".join(a.text().upper().replace(" ", "") for a in actions if a.up(0) in ("ALGORITHM", "LOCK"))
    found = []
    for action in actions:
        if action and action.up(0) not in ("ALGORITHM", "LOCK"):
            found += alter_action(table, action, mysql)
    for op in found:
        op.online, op.same_statement = options, st.line
    return found


def alter_action(table, a, mysql):
    verb, line = a.up(0), a.line
    if verb == "ADD":
        at = 1
        name = ""
        if a.up(1) == "CONSTRAINT":
            at = 2
            if a.up(2) not in ("FOREIGN", "CHECK", "UNIQUE", "PRIMARY") or a[2].kind == "name":
                name, at = name_at(a, 2)
        elif a[1:2] and a[1].text == "(":  # MySQL: ADD (a INT, b INT)
            return [add_column(table, part, mysql) for part in commas(a, 2, closing(a, 1))]
        what = a.up(at)
        valid = a.has("NOT", "VALID") >= 0 or a.has("NOT", "ENFORCED") >= 0
        using = a.has("USING", "INDEX") >= 0
        if what == "FOREIGN":
            return [Op("add_fk", table, line, not_valid=valid, name=name, target=name_at(a, a.has("REFERENCES") + 1)[0] if a.has("REFERENCES") > 0 else "")]
        if what == "CHECK":
            return [Op("add_check", table, line, not_valid=valid, name=name, condition=a.text(at + 1, closing(a, at + 1) + 1).lower())]
        if what == "EXCLUDE":
            return [Op("add_exclude", table, line, name=name)]
        if what == "NOT" and a.up(at + 1) == "NULL":
            return [Op("add_not_null", table, line, name_at(a, at + 2)[0], not_valid=valid, name=name)]
        if what == "PRIMARY":
            return [Op("add_pk", table, line, using=using, name=name)]
        if what == "UNIQUE":
            return [Op("add_unique", table, line, using=using, name=name)]
        if mysql and what in ("INDEX", "KEY", "FULLTEXT", "SPATIAL"):
            return [Op("add_index", table, line, slow=what in ("FULLTEXT", "SPATIAL"))]
        if what in ("PARTITION", "GENERATED"):
            return []
        if at > 1:
            return []
        at += what == "COLUMN"
        if a.up(at) == "IF":
            at += 3
        return [add_column(table, Statement(a[at:]), mysql)]
    if verb == "DROP":
        what = a.up(1)
        if what in ("CONSTRAINT", "INDEX", "KEY", "FOREIGN", "CHECK", "PARTITION", "EXPRESSION"):
            return [Op("drop_constraint", table, line, name=name_at(a, 4 if a.up(2) == "IF" else 2)[0])]
        if what == "PRIMARY":
            return [Op("drop_pk", table, line)]
        at = 1 + (what == "COLUMN")
        if a.up(at) == "IF":
            at += 2
        return [Op("drop_column", table, line, name_at(a, at)[0], cascade=not mysql and a.up(len(a) - 1) == "CASCADE")]
    if verb == "RENAME":
        what = a.up(1)
        if what in ("TO", "AS"):
            return [Op("rename_table", table, line, to=name_at(a, 2)[0])]
        if what in ("CONSTRAINT", "INDEX", "KEY"):
            return []
        old, at = name_at(a, 1 + (what == "COLUMN"))
        if a.up(at) == "TO":
            return [Op("rename_column", table, line, old, to=name_at(a, at + 1)[0])]
        return [Op("rename_table", table, line, to=old)] if mysql else []
    if verb == "ALTER":
        if a.up(1) in ("CONSTRAINT", "INDEX"):
            return []
        column, at = name_at(a, 1 + (a.up(1) == "COLUMN"))
        rest = Statement(a[at:])
        if rest.starts("SET", "NOT", "NULL"):
            return [Op("set_not_null", table, line, column)]
        if rest.starts("DROP", "NOT", "NULL"):
            return [Op("drop_not_null", table, line, column)]
        if rest.starts("TYPE") or rest.starts("SET", "DATA", "TYPE"):
            begin = 1 if rest.up(0) == "TYPE" else 3
            using = rest.has("USING")
            _, spec = column_spec(Statement([a[at - 1], *rest[begin:using if using > 0 else None]]), mysql)
            return [Op("change_type", table, line, column, type=spec.get("type", ""), using=using > 0)]
        return []
    if verb in ("MODIFY", "CHANGE") and mysql:
        at = 1 + (a.up(1) == "COLUMN")
        column, after = name_at(a, at)
        found = []
        if verb == "CHANGE":
            new, _ = name_at(a, after)
            if new.lower() != column.lower():
                found.append(Op("rename_column", table, line, column, to=new))
                column = new
            _, spec = column_spec(Statement(a[after:]), mysql)
        else:
            _, spec = column_spec(Statement(a[at:]), mysql)
        return [*found, Op("modify", table, line, column, type=spec.get("type", ""), spec=spec)]
    if verb == "VALIDATE":
        return [Op("validate", table, line, name=name_at(a, 2)[0])]
    if verb == "SET" and a.up(1) in ("LOGGED", "UNLOGGED", "TABLESPACE", "ACCESS"):
        return [Op("rewrite", table, line, what="SET " + a.up(1))]
    if verb == "SET" and a.up(1) == "SCHEMA":
        return [Op("rename_table", table, line, to="")]
    if verb == "CONVERT" or (verb == "ENGINE" and mysql) or (verb == "PARTITION" and mysql) or verb == "FORCE" and mysql:
        return [Op("rewrite", table, line, what={"CONVERT": "CONVERT TO CHARACTER SET", "PARTITION": "PARTITION BY"}.get(verb, verb))]
    if verb == "ATTACH":
        target, at = name_at(a, 2)
        return [Op("attach", table, line, target=target, default=a.up(at) == "DEFAULT")]
    if verb == "DETACH" and a.has("FINALIZE") < 0:
        return [Op("detach", table, line, target=name_at(a, 2)[0], concurrent=a.up(len(a) - 1) == "CONCURRENTLY", what="DETACH PARTITION ... CONCURRENTLY")]
    if verb == "DISABLE" and a.up(1) == "TRIGGER" and a.up(2) == "ALL":
        return [Op("disable_triggers", table, line)]
    return []


def add_column(table, part, mysql):
    name, spec = column_spec(part, mysql)
    return Op("add_column", table, part.line, name, spec=spec, type=spec.get("type", ""))


# ---------------------------------------------------------------- Python helpers

def literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None


def call_name(node):
    """The dotted name of a call or attribute: op.add_column, models.CharField."""
    node = node.func if isinstance(node, ast.Call) else node
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    elif isinstance(node, ast.Call):
        parts.append(call_name(node) + "()")
    return ".".join(reversed(parts))


def argument(call, index, name):
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return call.args[index] if index is not None and index < len(call.args) and not isinstance(call.args[index], ast.Starred) else None


def is_true(node):
    return isinstance(node, ast.Constant) and node.value is True


def is_false(node):
    return isinstance(node, ast.Constant) and node.value is False


# ---------------------------------------------------------------- Alembic

def read_alembic(migration, tree, mysql):
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    values = {}
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for target in targets:
            if isinstance(target, ast.Name):
                values[target.id] = literal(node.value) if node.value else None
    migration.revision, migration.parent = values.get("revision"), values.get("down_revision")
    migration.transaction = True
    upgrade = functions.get("upgrade")
    reader = _Alembic(migration, functions, values, mysql)
    reader.body(upgrade.body, None, True)
    migration.ops = reader.ops
    downgrade = functions.get("downgrade")
    if migration.ops:
        real = [n for n in (downgrade.body if downgrade else []) if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
        migration.down = bool(real) and not all(isinstance(n, ast.Pass) for n in real)
        migration.down_note = "downgrade() is empty"


class _Alembic:
    def __init__(self, migration, functions, values, mysql):
        self.migration, self.functions, self.values, self.mysql = migration, functions, values, mysql
        self.ops, self.calls = [], []

    def body(self, nodes, batch, transaction):
        for node in nodes:
            if isinstance(node, (ast.With, ast.AsyncWith)):
                inner, tx = dict(batch or {}), transaction
                for item in node.items:
                    if isinstance(item.context_expr, ast.Call):
                        name = call_name(item.context_expr)
                        if name.endswith("batch_alter_table") and isinstance(item.optional_vars, ast.Name):
                            inner[item.optional_vars.id] = self.value(argument(item.context_expr, 0, "table_name")) or "?"
                        if name.endswith("autocommit_block"):
                            tx = False
                self.body(node.body, inner, tx)
            elif isinstance(node, (ast.If, ast.For, ast.While, ast.Try)):
                self.body(node.body, batch, transaction)
                self.body(getattr(node, "orelse", []), batch, transaction)
                self.body([x for h in getattr(node, "handlers", []) for x in h.body], batch, transaction)
                self.body(getattr(node, "finalbody", []), batch, transaction)
            elif isinstance(node, (ast.Expr, ast.Assign, ast.Return)) and node.value is not None:
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                    self.values[node.targets[0].id] = literal(node.value)
                for call in [c for c in ast.walk(node.value) if isinstance(c, ast.Call)]:
                    self.call(call, batch or {}, transaction)

    def value(self, node):
        if isinstance(node, ast.Name):
            return self.values.get(node.id)
        return literal(node) if node is not None else None

    def add(self, kind, table, node, transaction, column="", **more):
        self.ops.append(Op(kind, str(table or "?"), node.lineno, str(column or ""), outside=not transaction, **more))

    def call(self, node, batch, tx):
        name = call_name(node)
        owner, _, method = name.rpartition(".")
        if not owner and name in self.functions and name not in self.calls:
            self.calls.append(name)
            self.body(self.functions[name].body, None, tx)
            return
        table = batch.get(owner)
        shift = 0 if table else 1  # batch operations do not repeat the table name
        if owner != "op" and not table:
            if name.endswith("execute") and node.args:
                self.execute(node, tx)
            return
        def arg(index, key):
            return self.value(argument(node, index, key))
        first = table or arg(0, "table_name")
        if method == "add_column":
            column = argument(node, shift, "column")
            if isinstance(column, ast.Call):
                self.add("add_column", first, node, tx, literal(argument(column, 0, "name")), **alchemy_column(column))
        elif method == "create_table":
            columns = {}
            for item in node.args[1:]:
                if isinstance(item, ast.Call) and call_name(item).split(".")[-1] == "Column":
                    facts = alchemy_column(item)
                    columns[str(literal(argument(item, 0, "name"))).lower()] = facts["spec"]
            self.add("create_table", arg(0, "table_name"), node, tx, columns=columns)
        elif method == "create_index":
            self.add("add_index", table or arg(1, "table_name"), node, tx, index=arg(0, "index_name"), unique=is_true(argument(node, 3 - (not shift), "unique")),
                     concurrent=is_true(argument(node, None, "postgresql_concurrently")))
        elif method == "drop_index":
            self.add("drop_index", table or arg(1, "table_name"), node, tx, concurrent=is_true(argument(node, None, "postgresql_concurrently")))
        elif method == "create_foreign_key":
            self.add("add_fk", table or arg(1, "source_table"), node, tx, target=arg(2 - (not shift), "referent_table"),
                     not_valid=is_true(argument(node, None, "postgresql_not_valid")))
        elif method == "create_check_constraint":
            self.add("add_check", table or arg(1, "table_name"), node, tx, name=arg(0, "constraint_name"), condition=str(arg(2 - (not shift), "condition") or "").lower(),
                     not_valid=is_true(argument(node, None, "postgresql_not_valid")))
        elif method == "create_unique_constraint":
            self.add("add_unique", table or arg(1, "table_name"), node, tx)
        elif method == "create_primary_key":
            self.add("add_pk", table or arg(1, "table_name"), node, tx)
        elif method == "create_exclude_constraint":
            self.add("add_exclude", table or arg(1, "table_name"), node, tx)
        elif method == "drop_column":
            self.add("drop_column", first, node, tx, arg(shift, "column_name"))
        elif method == "drop_table":
            self.add("drop_table", arg(0, "table_name"), node, tx)
        elif method == "drop_constraint":
            self.add("drop_constraint", table or arg(1, "table_name"), node, tx, name=arg(0, "constraint_name"))
        elif method == "rename_table":
            self.add("rename_table", arg(0, "old_table_name"), node, tx, to=arg(1, "new_table_name"))
        elif method == "alter_column":
            column = arg(shift, "column_name")
            if argument(node, None, "new_column_name") is not None:
                self.add("rename_column", first, node, tx, column, to=arg(None, "new_column_name"))
            if is_false(argument(node, None, "nullable")):
                self.add("set_not_null", first, node, tx, column)
            new = argument(node, None, "type_")
            if new is not None:
                self.add("change_type", first, node, tx, column, type=alchemy_type(new), old=alchemy_type(argument(node, None, "existing_type")),
                         using=argument(node, None, "postgresql_using") is not None)
        elif method == "execute":
            self.execute(node, tx)
        elif method == "bulk_insert":
            pass
        elif method in ("batch_alter_table", "get_bind", "get_context", "f", "autocommit_block", "drop_table_comment", "create_table_comment",
                        "invoke", "get_context().autocommit_block", "inline_literal"):
            pass

    def execute(self, node, tx):
        value = node.args[0]
        while isinstance(value, ast.Call) and call_name(value).split(".")[-1] in ("text", "strip", "dedent", "DDL", "bindparams", "execution_options") and (value.args or isinstance(value.func, ast.Attribute)):
            value = value.args[0] if value.args and call_name(value).split(".")[-1] in ("text", "dedent", "DDL") else value.func.value
        sql = self.value(value)
        if isinstance(sql, str):
            line = value.lineno
            found = text_ops(self.migration, sql, line, self.mysql)
            for op in found:
                op.outside = not tx
            self.ops += found
        elif isinstance(value, ast.JoinedStr) or isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "format" and isinstance(self.value(value.func.value), str):
            sql = "".join(str(v.value) if isinstance(v, ast.Constant) else "x_unknown" for v in value.values) if isinstance(value, ast.JoinedStr) else re.sub(r"\{\w*\}", "x_unknown", self.value(value.func.value))
            found = text_ops(self.migration, sql, value.lineno, self.mysql)
            for op in found:
                op.outside = not tx
            self.ops += found
        elif isinstance(value, ast.Call) and (builder := re.search(r"(?:^|\.)(update|delete|insert|select)(?:\(\)|$)", call_name(value))):
            if builder.group(1) in ("update", "delete"):
                self.migration.unread.append((node.lineno, f"{builder.group(1)}() of SQLAlchemy: only whole-table statements in SQL text are recognized"))
        else:
            self.migration.unread.append((node.lineno, "execute() of SQL that is built at run time"))


def alchemy_type(node):
    if node is None:
        return ""
    name = call_name(node).split(".")[-1].lower() if isinstance(node, (ast.Call, ast.Attribute, ast.Name)) else ""
    args = [literal(a) for a in node.args] if isinstance(node, ast.Call) else []
    if isinstance(node, ast.Call):
        args += [literal(k.value) for k in node.keywords if k.arg in ("length", "precision", "scale")]
        if name in ("datetime", "timestamp") and is_true(argument(node, None, "timezone")):
            return "timestamptz"
    name = {"string": "varchar", "unicode": "varchar", "integer": "integer", "biginteger": "bigint", "smallinteger": "smallint", "unicodetext": "text",
            "datetime": "timestamp", "autostring": "varchar"}.get(name, name)
    numbers = [str(a) for a in args if isinstance(a, int) and not isinstance(a, bool)]
    return f"{name}({','.join(numbers)})" if numbers and name in ("varchar", "numeric", "char") else name


def alchemy_column(call):
    default = argument(call, None, "server_default")
    text, volatile = None, ""
    if default is not None and not (isinstance(default, ast.Constant) and default.value is None):
        inner = default.args[0] if isinstance(default, ast.Call) and default.args else default
        raw = literal(inner)
        text = (raw or "''") if isinstance(raw, str) else "?"
        if isinstance(default, ast.Call) and call_name(default).split(".")[-1] == "text" and isinstance(raw, str):
            try:
                parsed = statements("x int default " + raw)
                text, volatile = default_facts(parsed[0], 3) if parsed else (raw, "")
            except (SqlError, IndexError):
                pass
        elif isinstance(default, ast.Call) and call_name(default).startswith(("func.", "sa.func.")):
            function = call_name(default).split(".")[-1].lower()
            volatile = function if function in VOLATILE else ""
    kinds = [a for a in call.args[1:] if isinstance(a, (ast.Call, ast.Attribute, ast.Name))]
    keys = [a for a in call.args if isinstance(a, ast.Call) and call_name(a).split(".")[-1] == "ForeignKey"]
    identity = any(isinstance(a, ast.Call) and call_name(a).split(".")[-1] == "Identity" for a in call.args)
    computed = [a for a in call.args if isinstance(a, ast.Call) and call_name(a).split(".")[-1] == "Computed"]
    kind = alchemy_type(kinds[0]) if kinds else ""
    spec = {"type": kind, "not_null": is_false(argument(call, None, "nullable")) or is_true(argument(call, None, "primary_key")), "default": text, "volatile": volatile,
            "references": bool(keys), "unique": is_true(argument(call, None, "unique")), "index": is_true(argument(call, None, "index")), "primary": is_true(argument(call, None, "primary_key")),
            "identity": identity, "stored": bool(computed) and not is_false(argument(computed[0], None, "persisted")), "generated": bool(computed)}
    return {"spec": spec, "type": kind}


# ---------------------------------------------------------------- Django

DJANGO_TYPES = {"CharField": "varchar", "SlugField": "varchar", "URLField": "varchar", "EmailField": "varchar", "FileField": "varchar", "ImageField": "varchar",
                "TextField": "text", "IntegerField": "integer", "PositiveIntegerField": "integer", "AutoField": "integer", "BigIntegerField": "bigint",
                "BigAutoField": "bigint", "PositiveBigIntegerField": "bigint", "SmallIntegerField": "smallint", "PositiveSmallIntegerField": "smallint",
                "DecimalField": "numeric", "DateTimeField": "timestamptz", "DateField": "date", "BooleanField": "boolean", "NullBooleanField": "boolean",
                "JSONField": "jsonb", "UUIDField": "uuid", "FloatField": "double precision", "BinaryField": "bytea", "GenericIPAddressField": "inet",
                "FilePathField": "varchar", "CommaSeparatedIntegerField": "varchar", "DurationField": "interval", "TimeField": "time"}
_LENGTHS = {"SlugField": 50, "URLField": 200, "EmailField": 254, "FileField": 100, "ImageField": 100, "FilePathField": 100}


def django_field(node):
    """Facts of models.SomeField(...)."""
    if not isinstance(node, ast.Call):
        return {"type": "", "unknown": True}
    name = call_name(node).split(".")[-1]
    relation = name in ("ForeignKey", "OneToOneField") or name.endswith(("ForeignKey", "OneToOneField"))
    kind = "relation" if relation else DJANGO_TYPES.get(name, name)
    length = literal(argument(node, None, "max_length")) or _LENGTHS.get(name)
    if kind == "varchar" and isinstance(length, int):
        kind = f"varchar({length})"
    if kind == "numeric":
        kind = f"numeric({literal(argument(node, None, 'max_digits'))},{literal(argument(node, None, 'decimal_places'))})"
    true = lambda key: is_true(argument(node, None, key))
    database_default = argument(node, None, "db_default")
    unique = true("unique") or true("primary_key") or name.endswith("OneToOneField")
    return {"type": kind, "class": name, "not_null": not true("null") and name != "NullBooleanField", "default": argument(node, None, "default") is not None or database_default is not None,
            "volatile": "", "references": relation, "constraint": not is_false(argument(node, None, "db_constraint")), "unique": unique,
            "index": (not is_false(argument(node, None, "db_index")) if relation else true("db_index")) or name == "SlugField" and not is_false(argument(node, None, "db_index")),
            "many": name.endswith("ManyToManyField"), "generated": name == "GeneratedField", "implicit": true("auto_now") or true("auto_now_add") or (true("blank") and kind.startswith(("varchar", "text", "bytea"))),
            "stored": name == "GeneratedField" and is_true(argument(node, None, "db_persist"))}


def read_django(migration, tree, app, mysql):
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Migration"]
    migration.transaction = not mysql
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            values[node.targets[0].id] = literal(node.value)
    irreversible = []
    for node in classes[-1].body:
        if not (isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None):
            continue
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target
        name = target.id if isinstance(target, ast.Name) else ""
        if name == "atomic" and is_false(node.value):
            migration.transaction = False
        elif name == "replaces" or name == "initial" and is_true(node.value):
            migration.empty_database = True  # Django skips a squashed migration where the replaced ones have run
        elif name == "operations":
            if isinstance(node.value, ast.List):
                for item in node.value.elts:
                    django_operation(migration, item, app, mysql, functions, values, irreversible)
            else:
                migration.unread.append((node.lineno, "the operations list is built at run time"))
    if migration.ops or irreversible:
        migration.down = not irreversible
        migration.down_note = "no reverse for " + ", ".join(f"{what} on line {line}" for what, line in irreversible[:3])


def django_operation(migration, node, app, mysql, functions, values, irreversible):
    if not isinstance(node, ast.Call):
        migration.unread.append((node.lineno, "an operation that is built at run time"))
        return
    name, line = call_name(node).split(".")[-1], node.lineno
    arg = lambda index, key: literal(argument(node, index, key))
    model = f"{app}.{str(arg(0, 'model_name') or arg(0, 'name') or '?').lower()}"
    add = lambda kind, column="", **more: migration.ops.append(Op(kind, model, line, str(column or ""), django=True, **more))
    if name == "SeparateDatabaseAndState":
        inner = argument(node, 0, "database_operations")
        for item in inner.elts if isinstance(inner, ast.List) else []:
            django_operation(migration, item, app, mysql, functions, values, irreversible)
    elif name == "CreateModel":
        columns, fields = {}, argument(node, 1, "fields")
        for pair in fields.elts if isinstance(fields, ast.List) else []:
            if isinstance(pair, ast.Tuple) and len(pair.elts) == 2:
                columns[str(literal(pair.elts[0])).lower()] = django_field(pair.elts[1])
        add("create_table", columns=columns)
    elif name == "DeleteModel" or name == "SafeDeleteModel":
        add("drop_table")
    elif name == "RenameModel":
        add("rename_table", to=f"{app}.{str(arg(1, 'new_name')).lower()}")
    elif name == "AddField":
        spec = django_field(argument(node, 2, "field"))
        if not spec.get("many"):
            add("add_column", arg(1, "name"), spec=spec, type=spec["type"])
    elif name in ("RemoveField", "SafeRemoveField"):
        add("drop_column", arg(1, "name"))
    elif name == "RenameField":
        add("rename_column", arg(1, "old_name"), to=arg(2, "new_name"))
    elif name == "AlterField":
        spec = django_field(argument(node, 2, "field"))
        add("alter_field", arg(1, "name"), spec=spec, type=spec["type"])
    elif name in ("AddIndex", "AddIndexConcurrently"):
        add("add_index", concurrent=name != "AddIndex")
    elif name in ("RemoveIndex", "RemoveIndexConcurrently"):
        add("drop_index", concurrent=name != "RemoveIndex")
    elif name in ("AddConstraint", "AddConstraintNotValid"):
        constraint = argument(node, 1, "constraint")
        kind = call_name(constraint).split(".")[-1] if isinstance(constraint, ast.Call) else ""
        add({"UniqueConstraint": "add_unique", "ExclusionConstraint": "add_exclude"}.get(kind, "add_check"), not_valid=name != "AddConstraint",
            name=literal(argument(constraint, None, "name")) if isinstance(constraint, ast.Call) else "", condition="")
    elif name in ("AlterUniqueTogether", "AlterIndexTogether"):
        if arg(1, "unique_together" if "Unique" in name else "index_together"):
            add("together", unique="Unique" in name, sets=arg(1, "unique_together" if "Unique" in name else "index_together"))
    elif name == "RunSQL":
        django_sql(migration, node, mysql, values, irreversible)
    elif name == "RunPython":
        if argument(node, 1, "reverse_code") is None:
            irreversible.append(("RunPython", line))
        code = argument(node, 0, "code")
        function = functions.get(code.id) if isinstance(code, ast.Name) else None
        if function is None:
            if not call_name(code).endswith("noop"):
                migration.unread.append((line, "RunPython code outside this file"))
        else:
            python_backfill(migration, function, app)
            migration.unread.append((function.lineno, "RunPython code: only whole-table update() and delete() calls are recognized"))
    elif name not in ("AlterModelOptions", "AlterModelManagers", "AlterModelTable", "AlterModelTableComment", "AlterOrderWithRespectTo", "RenameIndex", "RemoveConstraint",
                      "ValidateConstraint", "AlterConstraint"):
        if name.endswith("Extension"):
            return
        migration.unread.append((line, f"custom operation {name}"))


def django_sql(migration, node, mysql, values, irreversible):
    sql = argument(node, 0, "sql")
    reverse = argument(node, 1, "reverse_sql")
    if reverse is None:
        irreversible.append(("RunSQL", node.lineno))
    items = sql.elts if isinstance(sql, (ast.List, ast.Tuple)) else [sql]
    for item in items:
        if isinstance(item, (ast.Tuple, ast.List)) and item.elts:
            item = item.elts[0]
        text = values.get(item.id) if isinstance(item, ast.Name) else literal(item)
        if isinstance(item, ast.Call) and call_name(item).endswith((".strip", "dedent")):
            text = literal(item.args[0] if item.args else item.func.value)
        if isinstance(text, str):
            migration.ops += text_ops(migration, text, item.lineno, mysql)
        elif text is None and not (isinstance(item, ast.Attribute) and item.attr == "noop"):
            migration.unread.append((node.lineno, "RunSQL with SQL that is built at run time"))


def python_backfill(migration, function, app):
    """Model.objects.update(...), .all().update(...), .all().delete()."""
    loops = [n for n in ast.walk(function) if isinstance(n, (ast.For, ast.While))]
    inside = {id(x) for loop in loops for x in ast.walk(loop)}
    models = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and call_name(node.value).endswith("get_model") and isinstance(node.targets[0], ast.Name):
            label, _, model = ".".join(str(p).lower() for p in map(literal, node.value.args) if p).rpartition(".")
            # The label can be longer than the folder: authentik_providers_rac lives in rac/.
            models[node.targets[0].id] = f"{app if label.endswith(app.lower()) else label}.{model}"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("update", "delete") and id(node) not in inside:
            chain = call_name(node)
            match = re.fullmatch(r"(\w+)\.(?:objects|_default_manager|_base_manager)(?:\.(?:all|using)\(\))*\.(update|delete)", chain)
            if match and match.group(1) in models:
                migration.ops.append(Op(match.group(2), models[match.group(1)], node.lineno, where=False, django=True, strings=[]))


# ---------------------------------------------------------------- Rails

_RB_SYMBOL = r"""(?::(\w+)|:?["']([\w.]+)["'])"""
_RB_OPEN = re.compile(r"(?:^\s*(?:def|class|module|if|unless|case|begin|while|until|for)\b|(?:=|\breturn)\s*(?:if|case|begin|unless)\b|\bdo\b(?:\s*\|[^|]*\|)?\s*$)")
_RB_STRING = re.compile(r"""\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')""")
_RB_HEREDOC = re.compile(r"<<[~-]?(['\"`]?)([A-Z_][A-Za-z_]*)\1")


def ruby_code(line):
    """The line without its comment; quotes are respected."""
    quote = ""
    for index, char in enumerate(line):
        if quote:
            quote = "" if char == quote and line[index - 1] != "\\" else quote
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index].rstrip()
    return line.rstrip()


def ruby_statements(lines):
    """(line number, code, heredoc text or None, heredoc line) with continuation lines joined."""
    index = 0
    while index < len(lines):
        start, code, body, body_line = index, ruby_code(lines[index]), None, 0
        index += 1
        if code.strip() == "=begin":
            while index < len(lines) and lines[index].strip() != "=end":
                index += 1
            index += 1
            continue
        while True:
            match = _RB_HEREDOC.search(code) if body is None else None
            if match:
                body_line, taken = index + 1, []
                while index < len(lines) and lines[index].strip() != match.group(2):
                    taken.append(lines[index])
                    index += 1
                index += 1
                body = "\n".join(taken)
                continue
            opened = code.count("(") + code.count("[") + code.count("{") - code.count(")") - code.count("]") - code.count("}")
            more = code.endswith((",", "\\", "&&", "||")) or opened > 0
            if not more or index >= len(lines) or index - start > 200:
                break
            code = code.rstrip("\\") + " " + ruby_code(lines[index]).strip()
            index += 1
        if code.strip():
            yield start + 1, code.strip(), body, body_line


def read_rails(migration, mysql):
    migration.transaction = not mysql
    stack, down, has_down, has_up, irreversible = [], 0, False, False, []
    in_change = False
    for line, code, heredoc, heredoc_line in ruby_statements(migration.lines):
        if re.match(r"disable_ddl_transaction!", code):
            migration.transaction = False
        if code == "end" or re.match(r"end\b(?!\s*=)", code):
            if stack:
                stack.pop()
            continue
        block = re.match(r"def\s+(?:self\.)?(\w+)", code)
        label = block.group(1) if block else ""
        if label == "down":
            has_down = True
        if label == "up":
            has_up = True
        in_down = "down" in stack
        created = re.match(r"create_table[\s(]+" + _RB_SYMBOL, code)
        changed = re.match(r"change_table[\s(]+" + _RB_SYMBOL, code)
        opens = bool(_RB_OPEN.search(code)) and not re.search(r"\bend\s*$", code) and not re.search(r"\bthen\b.*\bend\b", code)
        if re.match(r"(?:\w+\.)?down\s+(?:do|\{)", code):
            label = "down"
        elif re.match(r"(?:\w+\.)?up\s+(?:do|\{)", code) or re.match(r"(?:reversible|up_only)\b", code):
            label = "reversible"
        elif created or changed:
            variable = re.search(r"\|\s*(\w+)", code)
            label = ("new:" if created else "old:") + (created or changed).group((created or changed).lastindex) + ":" + (variable.group(1) if variable else "")
        if not in_down and label != "down":
            in_change = "change" in stack
            migration.ops += rails_ops(migration, line, code, heredoc, heredoc_line, stack, mysql)
            if in_change and "reversible" not in stack and re.match(r"(?:execute|change_column|remove_columns)\b(?!_)", code):
                irreversible.append(line)
        if opens:
            stack.append(label or "block")
    text = "\n".join(migration.lines)
    if migration.ops:
        migration.down = not (has_up and not has_down) and not irreversible
        migration.down_note = "def up without def down" if has_up else "line " + ", ".join(map(str, irreversible[:3])) + " cannot be reversed inside change"
        if "IrreversibleMigration" in text:
            migration.down = True


def rails_options(code):
    """key: value pairs of the last arguments, as text."""
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"(?<![\w:]):?(\w+)(?:\s*=>|:(?!:))\s*((?:\[[^\]]*\]|\{[^}]*\}|->\s*\{[^}]*\}|\"[^\"]*\"|'[^']*'|[^,()\s]+))", code)}


RAILS_TYPES = {"string": "varchar", "datetime": "timestamp", "timestamptz": "timestamptz", "decimal": "numeric", "bigint": "bigint", "integer": "integer", "references": "relation", "belongs_to": "relation"}


def rails_spec(kind, options):
    default = options.get("default")
    volatile = ""
    if default and "->" in default:
        match = re.search(r"([a-z_]\w*)\s*\(", default)
        volatile = match.group(1) if match and match.group(1) in VOLATILE else ""
    limit = options.get("limit")
    kind = {"8": "bigint", "2": "smallint"}.get(limit, kind) if kind == "integer" else kind
    base = RAILS_TYPES.get(kind, kind)
    return {"type": f"{base}({limit})" if limit and base in ("varchar", "char") else base, "not_null": options.get("null") == "false", "default": default if default != "nil" else None,
            "volatile": volatile, "references": False, "unique": False, "index": False, "primary": kind == "primary_key" or options.get("primary_key") == "true",
            "stored": options.get("stored") == "true" and "as" in options, "generated": "as" in options, "array": options.get("array") == "true"}


def rails_ops(migration, line, code, heredoc, heredoc_line, stack, mysql):
    code = re.sub(r"^safety_assured\s*(?:\{\s*|do\s+)", "", code)
    code = re.sub(r"\s+(?:if|unless)\s+.*$", "", code) if not re.match(r"(?:if|unless)\b", code) else code
    options = rails_options(code)
    table_block = next((label for label in reversed(stack) if label.startswith(("new:", "old:"))), "")
    if table_block:
        state, table, variable = table_block.split(":", 2)
        match = re.match(re.escape(variable) + r"\.(\w+)\s*\(?\s*(.*)$", code) if variable else None
        if not match:
            return []
        method, rest = match.groups()
        names = re.findall(r"(?<![\w:]):(\w+)|(?:^|,\s*)[\"'](\w+)[\"']", re.split(r"\b\w+:\s|=>", rest)[0])
        names = [a or b for a, b in names]
        fresh = state == "new"
        if fresh:
            if method in ("references", "belongs_to"):
                return [Op("new_column", table, line, n + "_id", spec=rails_spec("bigint", options)) for n in names]
            return [Op("new_column", table, line, n, spec=rails_spec(method, options)) for n in names]
        return rails_change(method, table, names, options, line, rest)
    match = re.match(r"(\w+)[\s(]+" + _RB_SYMBOL + r"(.*)$", code)
    if re.match(r"(?:execute|exec_update|exec_delete|\w*connection\.execute)\b", code) or (re.match(r"\w+\s*=", code) and heredoc and re.search(r"sql", code, re.I)):
        text = heredoc
        begin = heredoc_line
        if text is None:
            call = code[code.index("execute") + 7:] if "execute" in code else code
            quoted = _RB_STRING.search(call)
            text, begin = (quoted.group(1) or quoted.group(2) or "", line) if quoted else (None, line)
            while quoted and (quoted := re.compile(r"\s*\+?" + _RB_STRING.pattern).match(call, quoted.end())):  # "..." \ "..." on the next line
                text += quoted.group(1) or quoted.group(2) or ""
        if text is None:
            migration.unread.append((line, "execute with SQL that is built at run time"))
            return []
        return text_ops(migration, re.sub(r"#\{[^}]*\}", "x_unknown", text), begin, mysql)
    if re.match(r"(?:disable_statement_timeout|set_lock_timeout|with_lock_retries|execute_with_lock_timeout)", code) or "lock_timeout" in code:
        return [Op("lock_timeout", line=line)]
    if not match:
        update = re.match(r"([A-Z][\w:]*)(?:\.unscoped)?(?:\.all)?\.(update_all|delete_all|destroy_all)\b", code)
        if update:
            return [Op("update" if update.group(2) == "update_all" else "delete", snake(update.group(1)), line, where=False, strings=[], model=True)]
        return []
    method, table, rest = match.group(1), match.group(2) or match.group(3), match.group(4)
    positional = re.split(r",?\s*(?:\b\w+:\s|:\w+\s*=>)", rest)[0]
    names = [a or b for a, b in re.findall(r"(?<![\w:]):(\w+)|[\"'](\w+)[\"']", positional)]
    if method == "create_table":
        return [Op("create_table", table, line, columns={}, temporary="temporary" in options)]
    if method == "create_join_table":
        other = names[0] if names else ""
        return [Op("create_table", options.get("table_name", "_".join(sorted([table, other]))).strip(":\"'"), line, columns={})]
    if method == "drop_table":
        return [Op("drop_table", table, line)]
    if method == "rename_table":
        return [Op("rename_table", table, line, to=names[0] if names else "")]
    if method == "add_column":
        if not names:
            return []
        spec = rails_spec(names[1] if len(names) > 1 else "", options)
        return [Op("add_column", table, line, names[0], spec=spec, type=spec["type"])]
    if method in ("add_reference", "add_belongs_to"):
        return rails_change("references", table, names[:1], options, line)
    if method == "add_timestamps":
        return [Op("add_column", table, line, "created_at", spec=rails_spec("datetime", {"null": options.get("null", "false"), **options}), type="timestamp")]
    if method in ("remove_column", "remove_columns"):
        return [Op("drop_column", table, line, n) for n in (names[:1] if method == "remove_column" else names)]
    if method in ("remove_reference", "remove_belongs_to"):
        return [Op("drop_column", table, line, n + "_id") for n in names[:1]]
    if method == "rename_column":
        return [Op("rename_column", table, line, names[0], to=names[1])] if len(names) > 1 else []
    if method == "add_index":
        return [Op("add_index", table, line, concurrent=options.get("algorithm") in (":concurrently", "concurrently"), unique=options.get("unique") == "true")]
    if method == "remove_index":
        return [Op("drop_index", table, line, concurrent=options.get("algorithm") == ":concurrently")]
    if method == "add_foreign_key":
        return [Op("add_fk", table, line, target=names[0] if names else "", not_valid=options.get("validate") == "false")]
    if method == "add_check_constraint":
        text = re.search(r"[\"']([^\"']+)[\"']", rest)
        return [Op("add_check", table, line, not_valid=options.get("validate") == "false", condition=(text.group(1) if text else "").lower(), name=options.get("name", "").strip("\"':"))]
    if method == "add_unique_constraint":
        return [Op("add_unique", table, line, using="using_index" in options)]
    if method == "add_exclusion_constraint":
        return [Op("add_exclude", table, line)]
    if method in ("validate_foreign_key", "validate_check_constraint", "validate_constraint"):
        return [Op("validate", table, line, name=options.get("name", "").strip("\"':"))]
    if method == "change_column":
        found = [Op("change_type", table, line, names[0], type=rails_spec(names[1], options)["type"], using="using" in options)] if len(names) > 1 else []
        if options.get("null") == "false" and names:
            found.append(Op("set_not_null", table, line, names[0]))
        return found
    if method == "change_column_null":
        return [Op("set_not_null", table, line, names[0])] if names and re.search(r",\s*false\b", rest) else []
    return []


def rails_change(method, table, names, options, line, rest=""):
    """One method of a change_table block, or add_reference."""
    if method in ("references", "belongs_to"):
        concurrent = "concurrently" in options.get("index", "")
        found = []
        for name in names:
            spec = rails_spec("bigint", options)
            key = options.get("foreign_key", "")
            spec["references"] = bool(key) and key != "false"
            found.append(Op("add_column", table, line, name + "_id", spec=spec, type="bigint"))
            if options.get("index") != "false":
                found.append(Op("add_index", table, line, concurrent=concurrent, unique="unique: true" in options.get("index", "")))
            if spec["references"] and "validate: false" not in key:
                found.append(Op("add_fk", table, line, new_column=True, target=""))
        return found
    if method == "index":
        return [Op("add_index", table, line, concurrent=options.get("algorithm") == ":concurrently")]
    if method in ("remove", "remove_references"):
        return [Op("drop_column", table, line, n) for n in names]
    if method == "rename":
        return [Op("rename_column", table, line, names[0], to=names[1])] if len(names) > 1 else []
    if method == "change":
        return [Op("change_type", table, line, names[0], type=rails_spec(names[1], options)["type"])] if len(names) > 1 else []
    if method == "timestamps":
        return [Op("add_column", table, line, "created_at", spec=rails_spec("datetime", {"null": "false", **options}), type="timestamp")]
    if method == "foreign_key":
        return [Op("add_fk", table, line, target=names[0] if names else "", not_valid=options.get("validate") == "false")]
    if method == "check_constraint":
        return [Op("add_check", table, line, not_valid=options.get("validate") == "false", condition="", name=options.get("name", "").strip("\"':"))]
    if method == "change_null":
        return [Op("set_not_null", table, line, names[0])] if names and re.search(r",\s*false\b", rest) else []
    if method in ("change_default", "remove_index", "remove_timestamps"):
        return []
    return [Op("add_column", table, line, n, spec=rails_spec(method, options), type=rails_spec(method, options)["type"]) for n in names]


def snake(name):
    """OrderItem -> order_items, close enough to the Rails table name for messages."""
    base = re.sub(r"(?<!^)(?=[A-Z])", "_", name.split("::")[-1]).lower()
    return base[:-1] + "ies" if re.search(r"[^aeiou]y$", base) else base if base.endswith("s") else base + "s"


# ---------------------------------------------------------------- TypeORM

_JS_STRING = re.compile(r"`((?:[^`\\]|\\.)*)`|'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"", re.S)


def read_typeorm(migration, text, mysql):
    """queryRunner.query("...") strings of the up() method."""
    start = re.search(r"\basync\s+up\s*\(", text)
    end = re.search(r"\basync\s+down\s*\(", text)
    begin = start.end() if start else 0
    stop = end.start() if end and end.start() > begin else len(text)
    migration.transaction = True
    if re.search(r"\btransaction\s*=\s*false", text):
        migration.transaction = False
    for call in re.finditer(r"\bqueryRunner\s*\.\s*(\w+)\s*\(\s*", text[begin:stop]):
        line = text.count("\n", 0, begin + call.end()) + 1
        if call.group(1) != "query":
            if call.group(1) not in ("startTransaction", "commitTransaction", "hasTable", "hasColumn", "getTable"):
                migration.unread.append((line, f"queryRunner.{call.group(1)}()"))
            continue
        pieces, at = [], begin + call.end()
        while quoted := _JS_STRING.match(text, at):
            pieces.append(next(g for g in quoted.groups() if g is not None))
            at = quoted.end()
            if plus := re.compile(r"\s*\+\s*").match(text, at):
                at = plus.end()
            else:
                break
        if not quoted:
            migration.unread.append((line, "query() of SQL that is built at run time"))
            continue
        sql = "".join(pieces)
        sql = re.sub(r"\\([`'\"])", r"\1", re.sub(r"\$\{[^}]*\}", "x_unknown", sql))
        migration.ops += text_ops(migration, sql, line, mysql)
    if migration.ops:
        migration.down = bool(end) and "query" in text[end.start():]
        migration.down_note = "down() is empty"
