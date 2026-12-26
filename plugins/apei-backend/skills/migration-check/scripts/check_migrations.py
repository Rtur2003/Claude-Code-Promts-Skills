#!/usr/bin/env python3
"""Finds database migrations that block traffic, fail on a table with rows, or break running code.

    check_migrations.py                        migrations that are not committed yet
    check_migrations.py --all                  every migration, as a survey: merged ones cannot be changed any more
    check_migrations.py --base main            only migrations this branch added or changed
    check_migrations.py db/001_add_email.sql   one file; the rest of its folder is read for context

Reads SQL, Alembic, Django, Rails, and TypeORM query strings; runs nothing and connects to nothing.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = not checked.
"""

import argparse
import ast
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import read_migrations as read  # noqa: E402
from read_migrations import Migration, Op  # noqa: E402
from sqlread import SqlError, tokenize  # noqa: E402

MIGRATION_DIR = re.compile(r"^(?:.*[-_.])?(?:migrations?|migrate)(?:[-_.].*)?$|^(?:drizzle|flyway|liquibase)$", re.I)
TEST_DIR = re.compile(r"(?:^|/)(?:tests?|__tests__|spec|specs|testdata|fixtures?|__fixtures__|examples?_test|node_modules|vendor)/", re.I)
NOT_MIGRATION = re.compile(r"(?:^|/)(?:schema|structure|latest|seeds?|dump|baseline_data)[\w.-]*\.sql$|(?:^|/)seeds?/", re.I)
DOWN_FILE = re.compile(r"(?:^|[/._-])(?:down|undo|rollback|revert)\.sql$|(?:^|/)U\d[\w.]*__[^/]*\.sql$|\.(?:down|undo|rollback)\.[\w.]*sql$", re.I)
DIALECT_DIR = {"postgres": "postgres", "postgresql": "postgres", "pg": "postgres", "mysql": "mysql", "mariadb": "mysql", "sqlite": "sqlite", "sqlite3": "sqlite",
               "mssql": "mssql", "sqlserver": "mssql", "oracle": "oracle", "clickhouse": "clickhouse", "cockroach": "cockroachdb", "cockroachdb": "cockroachdb"}
UNREADABLE = (
    ("Knex or Kysely builder calls", re.compile(r"\bknex\b|\bKysely\b|\.schema\s*\.\s*(?:createTable|alterTable|table|dropTable)|exports\.up\b")),
    ("Sequelize queryInterface calls", re.compile(r"\bqueryInterface\b")),
    ("Laravel migrations", re.compile(r"\bextends\s+Migration\b[\s\S]*Schema::")),
    ("Ecto migrations", re.compile(r"\buse\s+Ecto\.Migration\b")),
    ("EF Core migrations", re.compile(r":\s*Migration\b[\s\S]*MigrationBuilder")),
    ("goose Go migrations", re.compile(r"\bgoose\.AddMigration")),
    ("Flyway Java migrations", re.compile(r"\bBaseJavaMigration\b")),
    ("Liquibase changelogs", re.compile(r"<databaseChangeLog\b|^databaseChangeLog:", re.M)),
)
CODE_FILE = re.compile(r"\.(?:py|rb|js|jsx|ts|tsx|mjs|cjs|vue|svelte|go|java|kt|kts|cs|php|rs|ex|exs|scala|swift|dart|erb|haml|graphql|gql|hbs)$")
NOT_CODE = re.compile(r"(?:^|/)(?:docs?|locales?|i18n|translations?|changelog[^/]*|coverage|dist|build|generated|__generated__)/|(?:^|/)(?:schema\.rb|annotate[^/]*)$|"
                      r"\.(?:min\.js|d\.ts|snap)$|(?:^|/)[^/]*(?:_test|_spec|\.test|\.spec)\.\w+$|(?:^|/)test_[^/]*\.py$|(?:^|/)conftest\.py$", re.I)
COMMENT = re.compile(r"^\s*(?:#|//|\*|/\*|--|<!--)")
GENERIC = {"name", "type", "status", "state", "value", "data", "title", "description", "content", "settings", "position", "priority", "category", "username", "timezone", "language",
           "metadata", "password", "createdat", "updatedat", "deletedat", "userid", "version", "location", "address", "disabled", "enabled", "archived", "external",
           "externalid", "display", "displayname", "firstname", "lastname", "startdate", "enddate", "startedat", "endedat", "expiresat", "isactive", "isdefault", "authorid", "ownerid"}
UNKNOWN = {"", "?", "x_unknown", "none"}
WHY_TIMEOUT = "Without lock_timeout the statement can wait behind a long query while every later query on the table queues behind it."


class Checker:
    def __init__(self, root, args, report):
        self.root, self.args, self.report = root, args, report
        self.large = {t.strip().lower().removeprefix("public.") for t in (args.large or "").split(",") if t.strip()}
        self.base = apei_report.merge_base(root, args.base or "HEAD") if args.in_git else None
        self.names = apei_report.walk(root, args.exclude)
        self.words, self.sizes = None, defaultdict(int)
        self.no_timeout, self.one_way, self.sized = [], [], False
        self.new = set()  # migrations that are not shipped yet: only for these does it matter what the code names now

    # ---- finding and reading files

    def collect(self, wanted):
        """All migrations of the folders that hold a wanted file, grouped by the order they run in."""
        groups, unreadable, others = defaultdict(list), defaultdict(list), defaultdict(int)
        for name in self.names:
            suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            explicit = name in wanted
            if suffix not in ("sql", "py", "rb", "ts", "js", "mjs", "cjs", "php", "exs", "cs", "go", "java", "xml", "yaml", "yml") or (TEST_DIR.search(name) and not explicit):
                continue
            folder = name.rsplit("/", 1)[0] if "/" in name else ""
            in_folder = any(MIGRATION_DIR.match(part) for part in folder.split("/"))
            if not in_folder and not explicit and not (suffix == "sql" and re.search(r"(?:^|/)V\d[\w.]*__", name)) and suffix not in ("py", "rb"):
                continue
            if suffix == "py" and not (in_folder or "/versions/" in f"/{name}" or explicit):
                continue
            if suffix == "rb" and not (in_folder or explicit):
                continue
            if suffix == "sql" and not explicit and (NOT_MIGRATION.search(name) or DOWN_FILE.search(name)):
                continue
            text = apei_report.read_text(self.root / name)
            if text is None:
                if explicit or not self.judged or name in self.judged:
                    self.report.skip(name, "cannot be read as text")
                continue
            framework = self.classify(name, suffix, text)
            if framework:
                groups[self.group(name, framework)].append((name, text, framework))
            else:
                kind = next((k for k, pattern in UNREADABLE if pattern.search(text)), "")
                if kind and (not self.judged or name in self.judged):
                    unreadable[kind].append(name)
                elif explicit:
                    self.report.skip(name, "not recognized as a migration (SQL, Alembic, Django, Rails, or TypeORM)")
        for kind, names in sorted(unreadable.items()):
            self.report.skip(names[0] if len(names) == 1 else f"{names[0]} and {len(names) - 1} more", f"{kind} are not read")
        return groups

    @staticmethod
    def classify(name, suffix, text):
        if suffix == "sql":
            if "supabase/migrations" in name:
                return "supabase"
            if re.search(r"/migration\.sql$", name):
                return "prisma"
            if "--> statement-breakpoint" in text or re.search(r"(?:^|/)drizzle/", name):
                return "drizzle"
            if re.search(r"(?:^|/)[VR](?:\d[\w.]*)?__[^/]*$", name):
                return "flyway"
            return "golang-migrate" if name.endswith(".up.sql") else "sql"
        if suffix == "py":
            if re.search(r"^class Migration\b", text, re.M) and "operations" in text:
                return "django"
            if re.search(r"^def upgrade\(", text, re.M) and re.search(r"^down_revision\b", text, re.M):
                return "alembic"
        if suffix == "rb" and re.search(r"^[ \t]*class\s+\w+\s*<\s*[\w:]*Migration\b", text, re.M):
            return "rails"
        if suffix in ("ts", "js") and "queryRunner" in text and re.search(r"\basync\s+up\s*\(", text):
            return "typeorm"
        return ""

    @staticmethod
    def group(name, framework):
        parts = name.split("/")[:-1]
        if framework == "django":
            return "django", ""
        if framework == "rails":
            if parts and re.search(r"clickhouse|mysql|sqlite", parts[-1]):
                return "rails", "/".join(parts)  # a second database with its own folder
            return "rails", "/".join(p for p in parts if p not in ("migrate", "post_migrate"))
        if framework == "prisma":
            return "sql", "/".join(parts[:-1])
        plain = [i for i, p in enumerate(parts) if re.fullmatch(r"migrations?|migrate|drizzle|flyway|versions", p, re.I)]
        last = max(plain or [i for i, p in enumerate(parts) if MIGRATION_DIR.match(p)], default=len(parts) - 1)
        if len(parts) > last + 1 and parts[last + 1].lower() in DIALECT_DIR:
            last += 1
        return ("sql" if framework not in ("alembic", "typeorm") else framework), "/".join(parts[:last + 1])

    def parse(self, name, text, framework, mysql):
        migration = Migration(name, text, framework)
        migration.dialect = "mysql" if mysql else "postgres"
        if framework in ("django", "alembic"):
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
                migration.failed = f"Python syntax: {error}"
                return migration
            if framework == "alembic":
                read.read_alembic(migration, tree, mysql)
            else:
                parts = name.split("/")
                app = next((parts[i - 1] for i in range(len(parts) - 1, 0, -1) if MIGRATION_DIR.match(parts[i])), "app")
                read.read_django(migration, tree, app, mysql)
        elif framework == "rails":
            read.read_rails(migration, mysql)
        elif framework == "typeorm":
            read.read_typeorm(migration, text, mysql)
        else:
            read.read_sql(migration, text, mysql)
            if framework == "drizzle":
                migration.transaction = True
            elif framework == "flyway":
                migration.transaction = False if migration.transaction is None else migration.transaction
            elif framework == "golang-migrate":
                migration.down = (self.root / (name[:-len(".up.sql")] + ".down.sql")).is_file()
                migration.down_note = "there is no .down.sql file"
        return migration

    # ---- dialect

    def dialect(self, key, files):
        if self.args.dialect != "auto":
            return self.args.dialect, "--dialect"
        for part in key[1].lower().split("/"):
            word = next((w for w in re.split(r"[_.-]", part) if w in DIALECT_DIR), "")
            if word:
                return DIALECT_DIR[word], f"the folder {part}/"
        near = key[1].split("/")
        config = self.config_dialect(near)
        if config[0]:
            return config
        score = defaultdict(int)
        for _, text, framework in files:
            if framework == "supabase":
                return "postgres", "supabase/"
            for kind, pattern in SIGNS:
                score[kind] += len(pattern.findall(text[:200_000]))
        if score and max(score.values()) > 0:
            best = max(score, key=score.get)
            if score[best] >= 2 * max([v for k, v in score.items() if k != best] or [0]):
                return best, "the SQL syntax"
        return self.manifest_dialect(near)

    def config_dialect(self, near):
        tried = [n for n in self.names if re.search(r"(?:^|/)(?:migration_lock\.toml|drizzle\.config\.\w+|_journal\.json|database\.ya?ml|alembic\.ini|schema\.prisma|knexfile\.\w+|sqlc\.ya?ml|atlas\.hcl)$", n)]
        tried.sort(key=lambda n: -len([1 for a, b in zip(n.split("/"), near) if a == b]))
        for name in tried[:12]:
            text = apei_report.read_text(self.root / name) or ""
            match = re.search(r"""^[ \t]*(?:provider|["']?dialect["']?|adapter|sqlalchemy\.url|["']?client["']?|engine)\s*[:=]\s*["']?(postgres\w*|cockroachdb|mysql\w*|mariadb\w*|pg\b|turso|sqlite\w*|sqlserver|mssql|oracle|mongodb|singlestore)""", text, re.M | re.I)
            if match:
                return normal_dialect(match.group(1)), name
        return "", ""

    def manifest_dialect(self, near):
        found = defaultdict(set)
        for name in self.names:
            base = name.rsplit("/", 1)[-1]
            if base in ("package.json", "Gemfile", "pyproject.toml", "go.mod", "Cargo.toml", "Pipfile", "composer.json", "setup.cfg") or re.match(r"requirements[\w.-]*\.(?:txt|in)$", base):
                text = apei_report.read_text(self.root / name) or ""
                for kind, pattern in DRIVERS:
                    if pattern.search(text):
                        found[kind].add(name)
        if len(found) == 1:
            kind, names = found.popitem()
            return kind, f"the driver in {sorted(names, key=len)[0]}"
        return "", ""

    # ---- running

    def run(self, wanted, judged):
        self.judged = judged
        groups = self.collect(wanted)
        said = set()
        for key, files in sorted(groups.items()):
            if judged is not None and not any(name in judged for name, _, _ in files):
                continue
            dialect, why = self.dialect(key, files)
            label = key[1] or key[0]
            if dialect not in ("postgres", "mysql"):
                reason = f"{len(files)} file(s) for {dialect}: only PostgreSQL and MySQL rules exist" if dialect else "cannot tell the database: run again with --dialect postgres or --dialect mysql"
                self.report.skip(label, reason, incomplete=not dialect)
                continue
            if (label, dialect) not in said:
                said.add((label, dialect))
                self.report.note(f"{label}: judged as {dialect}, from {why}")
            migrations = [self.parse(name, text, framework, dialect == "mysql") for name, text, framework in files]
            self.replay(order(migrations), judged)
        self.timeout_finding()
        if self.sized:
            self.report.note(SIZE)
        for migration in self.one_way[-1:] if len(self.one_way) > 5 else self.one_way:
            more = f" So do {len(self.one_way) - 1} other migrations." if len(self.one_way) > 5 else ""
            self.report.add("LOW", "no-way-back", migration.path, 1, f"This migration cannot be rolled back: {migration.down_note or 'the down part is empty'}.{more} "
                            "Write the reverse step, or raise an error there that says why it is impossible.", allow_in=migration.lines)

    def replay(self, migrations, judged):
        final = State()
        for migration in migrations:
            for op in migration.ops:
                final.apply(op)
        state = State()
        fresh = set()  # tables that this change creates, so they are empty when it runs
        if judged is not None:
            seen = set()
            for migration in migrations:
                for op in migration.ops:
                    if op.kind == "create_table" and migration.path in judged and op.table.lower() not in seen:
                        fresh |= spellings(op)
                    seen.add(op.table.lower())
        for migration in migrations:
            judge = judged is None or migration.path in judged
            if judge:
                if migration.failed:
                    self.report.skip(migration.path, migration.failed)
                    continue
                self.report.checked += 1
                for line, reason in migration.unread:
                    self.report.skip(f"{migration.path}:{line}", reason, incomplete="only whole-table" not in reason)
                for line in dict.fromkeys(op.line for op in migration.ops if op.table == read.HOLE and not (op.kind in ("update", "delete") and op.where)):
                    self.report.skip(f"{migration.path}:{line}", "SQL for a table whose name is built at run time")
                Judge(self, migration, state, final, fresh if judged is not None else set()).run()
            else:
                for op in migration.ops:
                    state.apply(op)

    # ---- the rest of the repository

    def index(self):
        """{normalized identifier: set of code files}. Built once, when a drop or rename needs it."""
        if self.words is None:
            self.words = defaultdict(set)
            for name in self.names:
                if CODE_FILE.search(name) and not NOT_CODE.search(name) and not TEST_DIR.search(name) and not any(MIGRATION_DIR.match(p) for p in name.split("/")[:-1]):
                    for word in set(re.findall(r"[A-Za-z_]\w{2,}", apei_report.read_text(self.root / name, 2_000_000) or "")):
                        self.words[normal(word)].add(name)
        return self.words

    def users(self, table, column):
        """(proof, mentions): places that clearly read this table's column or this table, and files that
        only contain the name next to the table's name."""
        words = self.index()
        bare = table.split(".")[-1]
        table_name, wanted = singular(normal(bare)), normal(column or bare)
        files = words.get(wanted, set())
        if column:
            files = files & set().union(*(words.get(w, set()) for w in (table_name, table_name + "s", table_name + "es", re.sub(r"y$", "ies", table_name))))
        quoted, t = r"[\"'`]?", re.escape(bare)
        source = rf"(?:FROM|from|UPDATE|update|INTO|into|JOIN|join)\s+(?:\w+\.)?{quoted}{t}{quoted}"
        proof = re.compile(rf"\b{source}(?=\s|[;`\"')]|$)")
        sql = re.compile(r"\b(?:SELECT|select|INSERT|insert|DELETE|delete|UPDATE|update)\b.*\b(?:FROM|from|INTO|into|SET|set)\b")
        if column:
            proof = re.compile(rf"{proof.pattern}.*\b{re.escape(column)}\b|\b{re.escape(column)}\b.*{proof.pattern}")
        sure, mentions = self.declared(bare, column), []
        for name in sorted(files):
            for number, line in enumerate((apei_report.read_text(self.root / name) or "").splitlines(), 1):
                if COMMENT.match(line) or "ignored_columns" in line or not any(normal(w) == wanted for w in re.findall(r"[A-Za-z_]\w{2,}", line)):
                    continue
                if proof.search(line) and sql.search(line):
                    sure.append(f"{name}:{number}")
                    break
                if not mentions or not mentions[-1].startswith(name + ":"):
                    mentions.append(f"{name}:{number}")
        return sure, mentions

    def declared(self, table, column):
        """Where a schema file or model of this repository still declares the table, or its column."""
        found = []
        table_words = re.compile(rf"""(?:__tablename__\s*=|\b(?:pg|mysql|sqlite)Table\(|\bpgTableCreator\w*\(|@Entity\(|@Table\(\s*(?:name\s*=)?|\bmodel\s+)\s*["'`]?{re.escape(table)}["'`]?\s*[,)\n{{]|@@map\("{re.escape(table)}"\)""", re.I)
        any_table = re.compile(r"(?:__tablename__\s*=|\b(?:pg|mysql|sqlite)Table\(|@Entity\(|@Table\(|^[ \t]*model\s+\w+\s*\{)", re.M)
        field = re.compile(rf"""^[ \t]*{re.escape(column)}\s*[:=]\s*(?!relationship|relation\b)|^[ \t]*{re.escape(column)}\s+(?:String|Int|BigInt|Boolean|DateTime|Json|Float|Decimal|Bytes)\b|@map\("{re.escape(column)}"\)""", re.M) if column else None
        names = [n for n in self.names if n.endswith(".prisma")] + sorted(self.index().get(normal(table), set()))
        for name in names:
            text = apei_report.read_text(self.root / name, 2_000_000) or ""
            for match in table_words.finditer(text):
                if match.group().startswith("@@map"):
                    begin, end = text.rfind("model ", 0, match.start()), match.end()
                else:
                    following = any_table.search(text, match.end())
                    begin, end = match.start(), min(following.start() if following else len(text), match.end() + 20_000)
                    if name.endswith(".prisma"):
                        end = min(end, (text.find("\n}", begin) + 1) or end)
                hit = field.search(text, match.end() if not match.group().startswith("@@map") else begin, end) if field else match
                if hit:
                    found.append(f"{name}:{text.count(chr(10), 0, hit.start() + len(hit.group()) - len(hit.group().lstrip())) + 1}")
                    break
        return found

    def named_at_base(self, column):
        if not self.args.base or not self.base:
            return []
        camel = re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), column)
        out = apei_report.git(self.root, "grep", "-l", "-w", "-e", column, "-e", camel, self.base, "--", ".")
        names = [n.split(":", 1)[-1] for n in (out or "").splitlines()]
        return [n for n in names if CODE_FILE.search(n) and not NOT_CODE.search(n) and not TEST_DIR.search(n) and not any(MIGRATION_DIR.match(p) for p in n.split("/")[:-1])]

    def timeout_finding(self):
        if not self.no_timeout or "locktimeout" in self.index():
            return
        for name in self.names:
            if re.search(r"\.(?:ya?ml|toml|ini|cfg|env|sh|json|sql|conf)$|(?:^|/)\.env", name) and not any(MIGRATION_DIR.match(p) for p in name.split("/")[:-1]):
                if "lock_timeout" in (apei_report.read_text(self.root / name, 1_000_000) or ""):
                    return
        migration, line, what = self.no_timeout[-1]
        more = len(self.no_timeout) - 1
        self.report.add("LOW", "no-lock-timeout", migration.path, line, f"{what} runs without lock_timeout" + (f", as do {more} other migration(s)" if more else "")
                        + f". {WHY_TIMEOUT} Run SET lock_timeout = '5s' first, and retry.", allow_in=migration.lines)


SIGNS = (
    ("mysql", re.compile(r"\bENGINE\s*=|\bAUTO_INCREMENT\b|`\w+`\s+(?:VARCHAR|INT|BIGINT|TEXT|DATETIME)|\bMODIFY\s+COLUMN\b|\bALGORITHM\s*=", re.I)),
    ("postgres", re.compile(r"\bCONCURRENTLY\b|\$\$|::\w|\bTIMESTAMPTZ\b|\bJSONB\b|\b(?:BIG)?SERIAL\b|\bWITH(?:OUT)? TIME ZONE\b|\bALTER COLUMN\b|\bCREATE TYPE\b|\bUSING\s+(?:btree|gin|gist)\b|\bpostgresql_|\bTIMESTAMP\(3\)", re.I)),
    ("sqlite", re.compile(r"\bAUTOINCREMENT\b|\bPRAGMA\b|\bWITHOUT ROWID\b", re.I)),
    ("mssql", re.compile(r"\bNVARCHAR\b|\[dbo\]|^GO\s*$|\bIDENTITY\(1", re.I | re.M)),
    ("clickhouse", re.compile(r"\bENGINE\s*=\s*\w*MergeTree\b[\s\S]{0,3}", re.I)),
)
DRIVERS = (
    ("postgres", re.compile(r"psycopg|asyncpg|^[ \t]*gem\s+[\"']pg[\"']|\"pg\"\s*:|\"postgres\"\s*:|jackc/pgx|lib/pq|tokio-postgres|sqlx.*postgres", re.M)),
    ("mysql", re.compile(r"mysqlclient|PyMySQL|aiomysql|^[ \t]*gem\s+[\"'](?:mysql2|trilogy)[\"']|\"mysql2?\"\s*:|go-sql-driver/mysql|sqlx.*mysql", re.M | re.I)),
)


def normal_dialect(name):
    name = name.lower()
    return ("cockroachdb" if name.startswith("cockroach") else "postgres" if name.startswith(("postgres", "pg")) else "mysql" if name.startswith(("mysql", "maria"))
            else "mssql" if name in ("sqlserver", "mssql") else "sqlite" if name.startswith(("sqlite", "turso")) else name)


def normal(word):
    return word.replace("_", "").lower()


def singular(word):
    return word[:-3] + "y" if word.endswith("ies") else word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def spellings(op):
    """The names of its table. Django's model `shop.item` is the table `shop_item` in the SQL of RunSQL."""
    table = op.table.lower()
    return {table, table.replace(".", "_")} if op.django else {table}


def natural(text):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", text) if p]


def order(migrations):
    """The order a runner would use: the revision chain for Alembic, otherwise the file names."""
    if migrations and migrations[0].framework == "rails":
        return sorted(migrations, key=lambda m: natural(m.path.rsplit("/", 1)[-1]))
    migrations = sorted(migrations, key=lambda m: natural(m.path))
    if not migrations or migrations[0].framework != "alembic":
        return migrations
    children, placed, result = defaultdict(list), set(), []
    for m in migrations:
        parents = m.parent if isinstance(m.parent, (tuple, list)) else [m.parent]
        children[parents[-1] if parents else None].append(m)
    queue = list(children[None])
    while queue:
        m = queue.pop(0)
        if m.path not in placed:
            placed.add(m.path)
            result.append(m)
            queue += children.get(m.revision, []) if m.revision else []
    return result + [m for m in migrations if m.path not in placed]


class State:
    """What earlier migrations left behind: column facts per table, and validated NOT NULL checks."""

    def __init__(self):
        self.tables, self.checks, self.partitioned = {}, {}, set()
        self.checked, self.unproven = set(), {}  # tables with a validated CHECK, and CHECK constraints that wait for VALIDATE
        self.default_partition = {}

    def column(self, table, column):
        return self.tables.get(table.lower(), {}).get((column or "").lower())

    def apply(self, op):
        table, column = op.table.lower(), (op.column or "").lower()
        columns = self.tables.setdefault(table, {}) if table else {}
        if op.kind == "create_table":
            self.tables[table] = dict(op.columns or {})
            if op.partitioned:
                self.partitioned.add(table)
            if op.checked:
                self.checked.add(table)
            if op.default_of:
                self.default_partition[op.default_of.lower()] = op.table
        elif op.kind == "attach" and op.default:
            self.default_partition[table] = op.target
        elif op.kind == "detach" and self.default_partition.get(table, "").lower() == op.target.lower():
            self.default_partition.pop(table, None)
        elif op.kind in ("add_column", "new_column", "modify", "alter_field"):
            columns[column] = op.spec
        elif op.kind == "drop_column":
            columns.pop(column, None)
        elif op.kind == "drop_table":
            self.tables.pop(table, None)
            for parent in [p for p, partition in self.default_partition.items() if partition.lower() == table]:
                self.default_partition.pop(parent)
        elif op.kind == "rename_column" and op.to:
            columns[op.to.lower()] = columns.pop(column, {})
        elif op.kind == "rename_table" and op.to:
            self.tables[op.to.lower()] = self.tables.pop(table, {})
        elif op.kind == "change_type":
            columns[column] = {**(columns.get(column) or {}), "type": op.type}
        elif op.kind in ("set_not_null", "drop_not_null"):
            columns[column] = {**(columns.get(column) or {}), "not_null": op.kind == "set_not_null"}
        elif op.kind == "add_check":
            match = re.fullmatch(r"[(\s\"]*(?:\w+\s*\.\s*)?(\w+)[\s\"]+is not null[)\s]*", op.condition or "")
            if match:
                self.checks[(table, op.name or "")] = (match.group(1), not op.not_valid)
            if op.not_valid:
                self.unproven[(table, op.name or "")] = table
            else:
                self.checked.add(table)
        elif op.kind == "add_not_null":
            self.checks[(table, op.name or "")] = (column, not op.not_valid)
        elif op.kind == "validate":
            if (table, op.name or "") in self.checks:
                self.checks[(table, op.name or "")] = (self.checks[(table, op.name or "")][0], True)
            if self.unproven.pop((table, op.name or ""), None):
                self.checked.add(table)
        elif op.kind == "drop_constraint":
            self.checks.pop((table, op.name or ""), None)

    def proven_not_null(self, table, column):
        return any(t == table.lower() and c == (column or "").lower() and valid for (t, _), (c, valid) in self.checks.items())


# ---------------------------------------------------------------- rules

SIZE = "Locks and rewrites are MEDIUM because their cost grows with the table, which this script cannot see. Name big or busy tables with --large to make them HIGH."


class Judge:
    def __init__(self, checker, migration, state, final, fresh):
        self.c, self.m, self.state, self.final = checker, migration, state, final
        self.mysql = migration.dialect == "mysql"
        self.fresh = fresh
        fresh |= {name for op in migration.ops if op.kind == "create_table" and op.table.lower() not in state.tables for name in spellings(op)}
        self.gone = {op.table.lower() for op in migration.ops if op.kind == "drop_table"}
        self.fresh_types = {op.table.lower() for op in migration.ops if op.kind == "create_type"}
        self.explicit = self.timeout = self.checks_off = False
        self.locked, self.added, self.pending, self.emptied = {}, set(), {}, set()
        self.new, self.said = migration.path in checker.new, {}

    def add(self, severity, rule, op, message, sized=False):
        if sized and {op.table.lower(), *([op.target.lower()] if op.kind in ("attach", "detach") else [])} & self.c.large:
            severity, message = "HIGH", message + " You named this table with --large."
        elif sized:
            self.c.sized = True
        key = (severity, rule, op.table.lower(), op.same_statement)
        if op.same_statement and rule in ("rewrites-table", "not-null-scans-table") and key in self.said:
            finding, first, count = self.said[key]  # one ALTER TABLE makes one pass, however many columns it changes
            self.said[key] = (finding, first, count + 1)
            finding["message"] = f"{first} (and {count} more column(s) in this statement)"
            return
        self.c.report.add(severity, rule, self.m.path, op.line, message, allow_in=self.m.lines)
        if self.c.report.findings and self.c.report.findings[-1]["message"] == message:
            self.said[key] = (self.c.report.findings[-1], message, 1)

    def in_transaction(self, op):
        if op.outside:
            return False
        return True if self.explicit else self.m.transaction

    def run(self):
        for index, op in enumerate(self.m.ops):
            if self.m.empty_database:
                pass
            elif op.kind == "begin":
                self.explicit = True
            elif op.kind == "commit":
                self.explicit = False
                self.locked.clear()
                self.pending.clear()
            elif op.kind == "lock_timeout":
                self.timeout = True
            elif op.kind == "fk_checks_off":
                self.checks_off = op.off
            else:
                self.judge(op, index)
            if op.kind == "create_table" and not (op.if_not_exists and op.table.lower() in self.state.tables):
                self.fresh |= spellings(op)
            elif op.kind == "rename_table" and op.to and op.table.lower() in self.fresh:
                self.fresh.remove(op.table.lower())
                self.fresh.add(op.to.lower())
            self.state.apply(op)
        if self.m.down is False:
            self.c.one_way.append(self.m)

    def judge(self, op, index):
        table = op.table.lower()
        if op.kind == "enum_add":
            self.enum_add(op, index)
            return
        if op.concurrent:
            self.concurrently(op)
        if table in self.emptied and op.kind != "rename_table":
            return
        if op.kind == "truncate" or (op.kind == "delete" and not op.where and not op.limited):
            self.emptied.add(table)
        if op.kind == "rename_table" and op.to and table in self.emptied:
            self.emptied.add(op.to.lower())
        if table in UNKNOWN or (table in self.fresh and op.kind != "attach") or op.temporary or op.kind in ("create_table", "new_column", "create_type", "drop_type", "rename_type", "concurrent"):
            return
        if table in self.gone and op.kind != "drop_table":
            return
        if op.kind == "add_column":
            self.added.add((table, (op.column or "").lower()))
        handler = getattr(self, "mysql_" + op.kind if self.mysql and hasattr(self, "mysql_" + op.kind) else "on_" + op.kind, None)
        if handler:
            handler(op)
        if not self.mysql and op.kind in LOCKS and not op.concurrent:
            for name in spellings(op):
                self.locked.setdefault(name, op)
            if not self.timeout and (not self.c.no_timeout or self.c.no_timeout[-1][0] is not self.m):
                self.c.no_timeout.append((self.m, op.line, LOCKS[op.kind]))

    # ---- transactions

    def concurrently(self, op):
        what = op.what or {"add_index": "CREATE INDEX CONCURRENTLY", "drop_index": "DROP INDEX CONCURRENTLY"}.get(op.kind, "This concurrent statement")
        state = self.in_transaction(op)
        if self.mysql:
            return
        if state:
            how = {"django": "Set atomic = False on the Migration class.", "rails": "Add disable_ddl_transaction! to the class.",
                   "alembic": "Put it inside `with op.get_context().autocommit_block():`.", "goose": "Add `-- +goose NO TRANSACTION`.", "dbmate": "Write `-- migrate:up transaction:false`.",
                   "drizzle": "Drizzle's migrator wraps all pending files in one transaction, so build the index outside it.",
                   "typeorm": "Set `transaction = false` on the migration class."}.get(self.m.framework, "Move it out of BEGIN ... COMMIT.")
            if self.m.framework == "alembic" and self.alembic_autocommit():
                return
            self.add("HIGH", "concurrently-in-transaction", op, f"{what} fails inside a transaction, and this migration runs in one. {how}")
        elif state is None and len([o for o in self.m.ops if o.kind != "lock_timeout" or self.m.framework in ("prisma", "golang-migrate")]) > 1:
            self.add("MEDIUM", "concurrently-with-others", op, f"{what} shares its file with other statements. Several statements sent in one message run as one transaction, "
                     "where this one fails. Give it a migration file of its own.")

    def alembic_autocommit(self):
        return any(re.search(r"isolation_level\s*=\s*[\"']AUTOCOMMIT|transactional_ddl\s*=\s*False", apei_report.read_text(self.c.root / n) or "")
                   for n in self.c.names if n.endswith("env.py"))

    def enum_add(self, op, index):
        if self.mysql or op.table.lower() in self.fresh_types or not op.value or not self.in_transaction(op) and self.m.transaction is False:
            return
        for later in self.m.ops[index + 1:]:
            if later.kind == "commit":
                return
            spec = later.spec or {}
            if op.value in (later.strings or []) or f"'{op.value}'" in (spec.get("default") or ""):
                severity = "HIGH" if self.in_transaction(op) else "MEDIUM"
                self.add(severity, "enum-value-used-early", later, f"The enum value added on line {op.line} is used in the same transaction. PostgreSQL refuses it until the transaction "
                         "that added it has committed. Use the value in the next migration.")
                return

    # ---- indexes and constraints

    def on_add_index(self, op):
        if op.table.lower() in self.state.partitioned:
            if op.concurrent:
                self.add("HIGH", "concurrently-on-partitioned", op, f"{op.table} is partitioned, and PostgreSQL cannot build an index on a partitioned table CONCURRENTLY, so this fails. "
                         "CREATE INDEX ... ON ONLY the parent, build the index on each partition CONCURRENTLY, then ALTER INDEX ... ATTACH PARTITION.")
            elif not op.only:
                self.add("MEDIUM", "index-blocks-writes", op, f"Building an index on the partitioned table {op.table} blocks writes to every partition until it is done. CREATE INDEX ... ON ONLY the parent, "
                         "build the index on each partition CONCURRENTLY, then ALTER INDEX ... ATTACH PARTITION.", sized=True)
            return
        if op.concurrent and op.if_not_exists and op.index and not self.mysql and not any(o.kind == "drop_index" and o.table.lower() == op.index.lower() and o.line <= op.line for o in self.m.ops):
            self.add("LOW", "hides-failed-index", op, f"IF NOT EXISTS hides a failed build: a CREATE INDEX CONCURRENTLY that stopped half-way leaves {op.index} behind as INVALID, and the next run sees the name "
                     f"and reports success. Put DROP INDEX CONCURRENTLY IF EXISTS {op.index} before it, or check pg_index.indisvalid afterwards.")
        if op.only or op.concurrent:
            return
        self.add("MEDIUM", "index-blocks-writes", op, f"Building an index on {op.table} without CONCURRENTLY blocks every INSERT, UPDATE, and DELETE until it is done. "
                 + self.advice({"django": "Use AddIndexConcurrently with atomic = False.", "rails": "Use algorithm: :concurrently with disable_ddl_transaction!.",
                                "alembic": "Use postgresql_concurrently=True inside autocommit_block()."}, "Use CREATE INDEX CONCURRENTLY, outside a transaction."), sized=True)

    def on_together(self, op):
        old = self.together if hasattr(self, "together") else None
        self.together = op
        if old is None:
            self.on_add_index(op) if not op.unique else self.on_add_unique(op)

    def on_add_unique(self, op):
        if op.using:
            return
        self.add("MEDIUM", "unique-builds-index", op, f"Adding a UNIQUE constraint to {op.table} builds its index under an ACCESS EXCLUSIVE lock: reads and writes wait, and it fails if duplicates exist. "
                 "Create the unique index CONCURRENTLY first, then ADD CONSTRAINT ... UNIQUE USING INDEX.", sized=True)

    def on_add_pk(self, op):
        if not op.using:
            self.add("MEDIUM", "unique-builds-index", op, f"Adding a primary key to {op.table} builds its index under an ACCESS EXCLUSIVE lock. "
                     "Create the unique index CONCURRENTLY first, make the columns NOT NULL safely, then ADD PRIMARY KEY USING INDEX.", sized=True)

    def on_add_exclude(self, op):
        self.add("MEDIUM", "unique-builds-index", op, f"An EXCLUDE constraint on {op.table} builds its index while reads and writes wait, and it cannot be added NOT VALID. "
                 "Plan a quiet moment, or enforce the rule on a new table.", sized=True)

    def on_add_fk(self, op):
        if op.not_valid:
            self.pending[(op.table.lower(), op.name or "")] = op
        elif not op.new_column:
            self.add("MEDIUM", "constraint-scans-table", op, f"Adding this foreign key checks every row of {op.table} while writes wait on both tables (SHARE ROW EXCLUSIVE). "
                     + self.advice({"rails": "Add it with validate: false, then validate_foreign_key in the next migration.",
                                    "alembic": "Add it with postgresql_not_valid=True, then VALIDATE CONSTRAINT in the next migration."},
                                   "Add it NOT VALID, then VALIDATE CONSTRAINT in a later transaction."), sized=True)

    def on_add_check(self, op):
        if op.not_valid:
            self.pending[(op.table.lower(), op.name or "")] = op
        else:
            self.add("MEDIUM", "constraint-scans-table", op, f"Adding this CHECK reads every row of {op.table} under an ACCESS EXCLUSIVE lock, so reads and writes wait. "
                     + self.advice({"django": "Use AddConstraintNotValid, then ValidateConstraint in the next migration.",
                                    "rails": "Add it with validate: false, then validate_check_constraint in the next migration."},
                                   "Add it NOT VALID, then VALIDATE CONSTRAINT in a later transaction."), sized=True)

    def on_add_not_null(self, op):
        if op.not_valid:
            self.pending[(op.table.lower(), op.name or "")] = op
        else:
            self.on_set_not_null(op)

    def on_validate(self, op):
        first = self.pending.get((op.table.lower(), op.name or ""))
        if first and self.in_transaction(op):
            self.add("MEDIUM", "validated-too-early", op, f"The constraint was added NOT VALID on line {first.line} of the same transaction, so its lock is still held while VALIDATE reads the "
                     "whole table. Validate in a separate migration.", sized=True)

    def on_set_not_null(self, op):
        if self.state.proven_not_null(op.table, op.column) or (self.state.column(op.table, op.column) or {}).get("not_null"):
            return
        self.add("MEDIUM", "not-null-scans-table", op, f"SET NOT NULL on {op.table}.{op.column} reads every row under an ACCESS EXCLUSIVE lock, and fails if one is NULL. "
                 "Add CHECK (column IS NOT NULL) NOT VALID, validate it in a later migration, then SET NOT NULL skips the scan. PostgreSQL 18 also takes NOT NULL ... NOT VALID.", sized=True)

    def on_attach(self, op):
        partition, fallback = op.target.lower(), self.state.default_partition.get(op.table.lower(), "")
        if fallback.lower() in self.fresh | {partition}:
            fallback = ""
        if partition not in self.fresh | self.emptied and partition not in self.state.checked:
            also = f", and so is the default partition {fallback}" if fallback else ""
            self.add("MEDIUM", "attach-scans-partition", op, f"ATTACH PARTITION reads every row of {op.target} to prove the bounds while {op.target} is locked for reads and writes (ACCESS EXCLUSIVE){also}. "
                     f"First add a CHECK to {op.target} that says the same as the bounds, with IS NOT NULL for the partition key, NOT VALID, and validate it in an earlier transaction. Then the scan is skipped.", sized=True)
        elif fallback and not op.default and fallback.lower() not in self.state.checked:
            self.add("MEDIUM", "attach-scans-partition", op, f"ATTACH PARTITION reads every row of the default partition {fallback} under an ACCESS EXCLUSIVE lock, to prove that none belongs into {op.target}. "
                     f"Add a validated CHECK to {fallback} that excludes the new bounds first, and the scan is skipped.", sized=True)

    def on_detach(self, op):
        fallback = self.state.default_partition.get(op.table.lower(), "")
        if op.concurrent:
            if fallback and fallback.lower() != op.target.lower():
                self.add("HIGH", "concurrently-on-partitioned", op, f"{op.table} has the default partition {fallback}, and PostgreSQL refuses DETACH ... CONCURRENTLY while a default partition exists.")
            return
        self.add("MEDIUM", "detach-blocks-table", op, f"DETACH PARTITION locks all of {op.table}, not only {op.target}: reads and writes on every partition wait (ACCESS EXCLUSIVE). "
                 + ("CONCURRENTLY is refused here because of the default partition, so use a short lock_timeout and retry." if fallback else
                    "From PostgreSQL 14, use DETACH PARTITION ... CONCURRENTLY outside a transaction. It is refused if there is a default partition; then use a short lock_timeout and retry."), sized=True)

    def on_disable_triggers(self, op):
        self.add("MEDIUM", "disables-foreign-keys", op, f"DISABLE TRIGGER ALL also switches off the triggers that enforce foreign keys on {op.table}. Rows that break a foreign key get in, and ENABLE does not check them "
                 "afterwards. Use DISABLE TRIGGER USER, which keeps the foreign keys.")

    def on_drop_constraint(self, op):
        if self.mysql or (op.name or "").lower() != op.table.lower().split(".")[-1] + "_pkey" or any(o.kind == "add_pk" and o.table.lower() == op.table.lower() for o in self.m.ops):
            return
        self.add("LOW", "drops-primary-key", op, f"{op.table} is left without a primary key. If the table is published for logical replication, every UPDATE and DELETE on it fails from then on, "
                 "unless REPLICA IDENTITY names another unique index.")

    # ---- columns

    def on_add_column(self, op):
        spec = op.spec or {}
        name = f"{op.table}.{op.column}"
        if spec.get("identity") or spec.get("stored") or (spec.get("volatile") and not spec["volatile"].endswith("?")):
            cause = "a stored generated column" if spec.get("stored") else "an identity column" if spec.get("identity") else f"the volatile default {spec['volatile']}"
            self.add("MEDIUM", "rewrites-table", op, f"Adding {name} with {cause} rewrites the whole table and its indexes under an ACCESS EXCLUSIVE lock. "
                     "Add the column without a default, set the default for new rows, fill old rows in batches.", sized=True)
        elif spec.get("volatile"):
            self.add("LOW", "default-function", op, f"The default of {name} calls {spec['volatile'][:-1]}(). If that function is VOLATILE, which is what CREATE FUNCTION makes it unless told "
                     "otherwise, the whole table is rewritten under a lock.")
        if spec.get("not_null") and not spec.get("default") and not spec.get("identity") and not spec.get("generated") and not spec.get("implicit") and self.sure_field(op, spec):
            self.add("HIGH", "not-null-without-default", op, f"{name} is NOT NULL and has no default, so this fails as soon as {op.table} has one row. "
                     + self.advice({"alembic": "Give it a server_default: default= exists only in Python and never reaches the database. Or add it nullable, backfill, then NOT NULL."},
                                   "Add it with a constant default (no rewrite since PostgreSQL 11), or nullable first and NOT NULL after the backfill."))
        if op.django:
            if spec.get("unique") or spec.get("index"):
                self.on_add_index(op)
        elif spec.get("unique") or spec.get("primary"):
            self.on_add_unique(op)
        if spec.get("check") and not op.django:
            self.on_add_check(op)
        if spec.get("references") and spec.get("default") and not op.django:
            self.on_add_fk(op)

    @staticmethod
    def sure_field(op, spec):
        return not op.django or spec.get("references") or spec.get("class") in read.DJANGO_TYPES and not spec.get("implicit")

    def on_alter_field(self, op):
        old, new = self.state.column(op.table, op.column), op.spec
        if not old or new.get("many") or old.get("unknown"):
            return
        if new["not_null"] and not old.get("not_null"):
            self.on_set_not_null(op)
        if new["type"] != old.get("type") and "relation" not in (new["type"], old.get("type")):
            self.type_change(op, old.get("type", ""), new["type"])
        if (new["unique"] and not old.get("unique")) or (new["index"] and not old.get("index") and not old.get("unique")):
            self.on_add_index(op)

    def on_change_type(self, op):
        old = op.old or (self.state.column(op.table, op.column) or {}).get("type", "")
        self.type_change(op, old, op.type)

    def type_change(self, op, old, new):
        verdict = postgres_type_change(old, new, op.using)
        name = f"{op.table}.{op.column}"
        if verdict == "unknown":
            self.add("LOW", "type-change-unknown", op, f"{name} becomes {new}, and its old type is not in these files. Unless both are the same character type, the table is rewritten "
                     "under an ACCESS EXCLUSIVE lock. Check the old type.")
        elif verdict:
            self.add("MEDIUM", "rewrites-table", op, f"{name} goes from {old or 'another type'} to {new}: {verdict} Reads and writes wait (ACCESS EXCLUSIVE). "
                     "Add a new column, write to both, backfill in batches, switch reads, drop the old one later.", sized=True)

    def on_drop_column(self, op):
        self.removal(op, f"{op.table}.{op.column}", op.column, "Dropping")

    def on_rename_column(self, op):
        self.removal(op, f"{op.table}.{op.column}", op.column, "Renaming")

    def on_drop_table(self, op):
        self.removal(op, f"table {op.table}", "", "Dropping")

    def on_rename_table(self, op):
        self.removal(op, f"table {op.table}", "", "Renaming")

    def removal(self, op, label, column, verb):
        rename = verb == "Renaming"
        table = op.table.lower()
        kept = self.final.column(op.table, column) if column else table in self.final.tables and self.final.tables[table]
        if kept is not None and kept is not False and kept != {}:
            return  # a later migration brings the name back
        if column and (table, column.lower()) in self.added:
            return
        word = normal(column or op.table.split(".")[-1])
        clear = word not in GENERIC and (len(word) >= 9 or "_" in (column or op.table).strip("_") and len(word) >= 7)
        elsewhere = [t for t, columns in self.final.tables.items() if column and t != table and column.lower() in columns]
        sure, mentions = self.c.users(op.table, column) if self.new and len(word) > 2 else ([], [])
        extra = "" if not op.cascade else (" CASCADE also deletes every view that reads it and every foreign key that points to it, and says so only in a NOTICE. Drop those by name instead." if not column else
                                           " CASCADE also deletes every view and foreign key that depends on it, and says so only in a NOTICE.")
        listed = lambda places: ", ".join(places[:3]) + (f" and {len(places) - 3} more" if len(places) > 3 else "")
        later = ("Add the new name, write to both, move the readers, and drop the old one in a later release." if rename
                 else "Remove the code first, deploy it, and drop in a later release.")
        rule = "renames-in-place" if rename else "drops-in-use"
        if sure:
            self.add("HIGH", rule, op, f"{verb} {label}, but the code still uses it: {listed(sure)}. That fails the moment this runs. {later}{extra}")
        elif rename:
            self.add("MEDIUM", rule, op, f"Renaming {label} breaks every running instance that still uses the old name, in the seconds or minutes of a deploy. {later}"
                     + (f" The name also appears in {listed(mentions)}." if mentions and clear else ""))
        elif mentions and clear and not elsewhere:
            self.add("MEDIUM", rule, op, f"Dropping {label}: files that also name the table still contain this name ({listed(mentions)}). Check whether they read it. {later}{extra}")
        else:
            before = self.c.named_at_base(column or op.table.split(".")[-1]) if clear and self.new and not elsewhere else []
            if before:
                self.add("MEDIUM", rule, op, f"Dropping {label} in the same change that removes the code using it ({listed(before)}). During a deploy the old version still runs and fails. {later}{extra}")
            else:
                self.add("LOW", "drops-data", op, f"Dropping {label} deletes its data for good. Check reports, other services, and backups first.{extra}"
                         + (" The name is too common to tell from here whether code still uses it." if mentions else ""))

    # ---- data

    def on_update(self, op):
        self.whole_table(op, "UPDATE")

    def on_delete(self, op):
        self.whole_table(op, "DELETE")

    def whole_table(self, op, verb):
        table = op.table.lower()
        full = not op.where or (op.null_column and (table, op.null_column.lower()) in self.added)
        if op.limited or not full:
            return
        lock = self.locked.get(table)
        if lock and not self.mysql and self.in_transaction(op) is not False:
            self.add("MEDIUM", "backfill-under-lock", op, f"{verb} of all rows of {op.table} in the same transaction as the schema change on line {lock.line}: its ACCESS EXCLUSIVE lock is held "
                     f"until the last row is done, so even reads wait. Move the backfill to its own migration or script and work in batches.", sized=True)
        else:
            self.add("MEDIUM", "backfill-whole-table", op, f"{verb} touches every row of {op.table} in one statement, so every row stays locked until it ends. "
                     "Work in batches of a few thousand rows and commit after each.", sized=True)

    def on_truncate(self, op):
        self.add("MEDIUM", "truncate", op, f"TRUNCATE empties {op.table} and blocks all access while it runs. Confirm that the data can go on every environment this migration reaches."
                 + (f" CASCADE also empties every table with a foreign key to {op.table}." if op.cascade else ""))

    def on_rewrite(self, op):
        self.add("MEDIUM", "rewrites-table", op, f"{op.what} rewrites {op.table} while other sessions wait. Plan a window, or copy to a new table in batches.", sized=True)

    def on_maintenance(self, op):
        self.add("MEDIUM", "rewrites-table", op, f"{op.what} locks {op.table} for its whole run. Run it outside the migration, or use the CONCURRENTLY form where one exists.", sized=True)

    def on_refresh(self, op):
        self.add("LOW", "refresh-blocks-reads", op, f"REFRESH MATERIALIZED VIEW {op.table} blocks reads until it is done. CONCURRENTLY avoids that when the view has a unique index.")

    def on_lock_table(self, op):
        self.add("MEDIUM", "explicit-lock", op, f"LOCK TABLE {op.table} holds other sessions back until the transaction ends. Keep only fast statements after it.", sized=True)

    # ---- MySQL

    def mysql_add_index(self, op):
        if op.slow:
            self.add("MEDIUM", "index-blocks-writes", op, f"Building a FULLTEXT or SPATIAL index on {op.table} does not permit concurrent writes in InnoDB. Plan a window or use an online schema change tool.", sized=True)

    def mysql_add_unique(self, op):
        self.add("LOW", "unique-may-fail", op, f"The UNIQUE key on {op.table} is built online, but fails if duplicates exist or appear during the build. Check for duplicates first.")

    def mysql_together(self, op):
        pass

    def mysql_add_pk(self, op):
        self.add("MEDIUM", "rewrites-table", op, f"Adding a primary key rebuilds {op.table}. Writes are allowed, but the rebuild needs disk space and delays replicas.", sized=True)

    def mysql_drop_pk(self, op):
        self.add("MEDIUM", "rewrites-table", op, f"Dropping the primary key of {op.table} copies the table and blocks writes. Drop and add the key in one ALTER TABLE, which can run in place.", sized=True)

    def mysql_add_fk(self, op):
        if op.new_column or self.checks_off:
            return
        self.add("MEDIUM", "constraint-scans-table", op, f"With foreign_key_checks on, adding a foreign key copies {op.table} and blocks writes. "
                 "Check for orphans, then add it with SET foreign_key_checks = 0 so that it runs in place. MySQL does not check old rows in that mode.", sized=True)

    def mysql_add_check(self, op):
        self.add("MEDIUM", "constraint-scans-table", op, f"Adding a CHECK constraint verifies every row of {op.table}, and fails if one breaks it.", sized=True)

    def mysql_add_column(self, op):
        spec = op.spec or {}
        name = f"{op.table}.{op.column}"
        if spec.get("stored") or spec.get("auto"):
            self.add("MEDIUM", "rewrites-table", op, f"Adding {name} as {'a STORED generated' if spec.get('stored') else 'an AUTO_INCREMENT'} column rebuilds {op.table} and blocks writes.", sized=True)
        elif spec.get("not_null") and not spec.get("default") and not spec.get("generated") and not op.django:
            self.add("MEDIUM", "implicit-default", op, f"{name} is NOT NULL without a DEFAULT. MySQL fills existing rows with the type's implicit default, such as 0 or an empty string, without a warning. "
                     "Name the default, or add the column nullable and fill it.")

    def mysql_modify(self, op):
        old = (self.state.column(op.table, op.column) or {}).get("type", "")
        self.mysql_type(op, old, op.type)

    def mysql_change_type(self, op):
        self.mysql_type(op, op.old or (self.state.column(op.table, op.column) or {}).get("type", ""), op.type)

    def mysql_alter_field(self, op):
        old = self.state.column(op.table, op.column) or {}
        if old and op.type != old.get("type") and "relation" not in (op.type, old.get("type")):
            self.mysql_type(op, old.get("type", ""), op.type)

    def mysql_set_not_null(self, op):
        self.add("LOW", "not-null-scans-table", op, f"Making {op.table}.{op.column} NOT NULL rebuilds the table. Writes are allowed, but it fails if a row is NULL and it delays replicas.", sized=True)

    def mysql_type(self, op, old, new):
        verdict = mysql_type_change(old, new)
        name = f"{op.table}.{op.column}"
        if verdict == "unknown":
            self.add("LOW", "type-change-unknown", op, f"{name} is redefined as {new}, and its old type is not in these files. A type change copies the table and blocks writes; "
                     "a longer VARCHAR within the same length byte does not. Add ALGORITHM=INPLACE, LOCK=NONE, so that MySQL refuses instead of blocking.")
        elif verdict:
            self.add("MEDIUM", "rewrites-table", op, f"{name} goes from {old} to {new}: {verdict} Use an online schema change tool, or a new column that is filled in batches.", sized=True)

    def advice(self, by_framework, other):
        return by_framework.get(self.m.framework, other)


LOCKS = {"add_column": "ADD COLUMN", "drop_column": "DROP COLUMN", "change_type": "ALTER COLUMN TYPE", "set_not_null": "SET NOT NULL", "add_fk": "ADD FOREIGN KEY",
         "add_check": "ADD CHECK", "add_unique": "ADD UNIQUE", "add_pk": "ADD PRIMARY KEY", "add_exclude": "ADD EXCLUDE", "drop_table": "DROP TABLE", "rename_table": "RENAME TABLE",
         "rename_column": "RENAME COLUMN", "drop_index": "DROP INDEX", "add_index": "CREATE INDEX", "truncate": "TRUNCATE", "drop_constraint": "DROP CONSTRAINT", "alter_field": "ALTER COLUMN",
         "add_trigger": "CREATE TRIGGER", "rewrite": "ALTER TABLE", "add_not_null": "ADD NOT NULL", "drop_not_null": "DROP NOT NULL",
         "detach": "DETACH PARTITION", "disable_triggers": "DISABLE TRIGGER"}


KNOWN_TYPES = {"varchar", "text", "citext", "char", "integer", "bigint", "smallint", "numeric", "real", "double precision", "float", "boolean", "date", "time", "timestamp",
               "timestamptz", "interval", "uuid", "json", "jsonb", "bytea", "inet", "cidr", "macaddr", "money", "xml", "bit", "varbit", "tsvector", "hstore"}


def split_type(kind):
    kind = kind.lower().strip().replace("[ ]", "[]")
    match = re.match(r"(character varying|double precision|[a-z_][\w.]*)\s*(?:\(([\d, ]+)\))?\s*(.*)$", kind)
    if not match:
        return kind, []
    base, numbers = match.group(1).strip(), [int(n) for n in re.findall(r"\d+", match.group(2) or "")]
    rest = match.group(3).strip()
    base = {"character varying": "varchar", "int": "integer", "int4": "integer", "int8": "bigint", "int2": "smallint", "decimal": "numeric", "bool": "boolean", "character": "char",
            "bpchar": "char", "timestamp with time zone": "timestamptz", "timestamp without time zone": "timestamp", "serial": "integer", "bigserial": "bigint", "float8": "double precision",
            "float4": "real"}.get(base, base)
    if base == "timestamp" and rest.startswith("with time zone"):
        base = "timestamptz"
    if rest.startswith("without time zone"):
        rest = ""
    return base + ("[]" if "[" in rest else "") + (" unsigned" if "unsigned" in rest else ""), numbers


def postgres_type_change(old, new, using=False):
    """An empty string when no rewrite is needed, "unknown", or the reason."""
    if not new or new in ("?", "none"):
        return "unknown"
    (a, x), (b, y) = split_type(old), split_type(new)
    if not old or a.rstrip("[]") not in KNOWN_TYPES or b.rstrip("[]") not in KNOWN_TYPES and a != b:
        return "unknown"
    text = ("varchar", "text", "citext")
    if a in text and b in text and "citext" not in (a, b):
        if b == "text" or not y:
            return ""
        if a == "varchar" and x and y[0] >= x[0]:
            return ""
        return "a shorter or new length limit is checked against every row, and the statement fails if one is too long."
    if a == b:
        if a == "numeric" and (not y or (x and len(x) == len(y) and x[1:] == y[1:] and y[0] >= x[0])):
            return ""
        if a in ("numeric", "char", "bit", "varbit") and x != y:
            return "the whole table is rewritten."
        return ""
    if {a, b} == {"timestamp", "timestamptz"}:
        return "the table is rewritten unless the session time zone is UTC, and a wrong time zone shifts every value."
    return "the whole table and its indexes are rewritten."


def mysql_type_change(old, new):
    if not old or not new:
        return "unknown"
    (a, x), (b, y) = split_type(old), split_type(new)
    if a == b == "varchar" and x and y:
        if y[0] >= x[0] and (x[0] < 256) == (y[0] < 256) and (x[0] < 64) == (y[0] < 64):
            return ""
        if y[0] >= x[0]:
            return "the length may need a second length byte (from 256 bytes, which is 64 characters in utf8mb4), which copies the table and blocks writes." if x[0] < 256 else ""
        return "a shorter VARCHAR copies the table and blocks writes."
    if a.startswith("enum") and b.startswith("enum"):
        before, after = re.findall(r"'([^']*)'", old), re.findall(r"'([^']*)'", new)
        return "" if after[:len(before)] == before else "removing or reordering ENUM members copies the table and blocks writes."
    return "" if (a, x if a not in ("integer", "bigint", "smallint", "tinyint", "mediumint") else 0) == (b, y if a not in ("integer", "bigint", "smallint", "tinyint", "mediumint") else 0) \
        else "changing the data type copies the table and blocks writes."


# ---------------------------------------------------------------- merged migrations

def same_code(name, old, new):
    """True when only comments or layout changed, or only the way back."""
    suffix = name.rsplit(".", 1)[-1]
    try:
        if suffix == "sql":
            cut = lambda t: t[:m.start()] if (m := read.DOWN.search(t)) else t
            strip = lambda t: [(x.kind, x.text) for x in tokenize(cut(t))]
            return strip(old) == strip(new)
        if suffix == "py":
            return upgrade_dump(old) == upgrade_dump(new)
        if suffix == "rb":
            strip = lambda t: [read.ruby_code(line).strip() for line in t.splitlines() if read.ruby_code(line).strip()]
            return strip(old) == strip(new)
    except (SqlError, SyntaxError, ValueError):
        pass
    return "".join(old.split()) == "".join(new.split())


def identity(name):
    """The name a runner stores: the folder for Prisma, otherwise the file."""
    parts = name.split("/")
    return parts[-2] if parts[-1] == "migration.sql" and len(parts) > 1 else parts[-1]


def upgrade_dump(text):
    tree = ast.parse(text)
    keep = [n for n in tree.body if not (isinstance(n, ast.FunctionDef) and n.name == "downgrade") and not isinstance(n, (ast.Import, ast.ImportFrom))
            and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    return [ast.dump(n) for n in keep]


def edited(checker, judged):
    """Migrations that exist at the base and were changed, renamed, or deleted since."""
    if not checker.base:
        return
    out = apei_report.git(checker.root, "diff", "--name-status", "--no-renames", "--relative", "-z", checker.base, "--", ".")
    if out is None:
        return
    fields = out.split("\0")
    changes = dict(zip(fields[1::2], fields[0::2]))
    added = {n: apei_report.read_text(checker.root / n) for n, s in changes.items() if s == "A"}
    where = f"in {checker.args.base}" if checker.args.base else "committed"
    for name, status in sorted(changes.items()):
        folder = name.rsplit("/", 1)[0] if "/" in name else ""
        suffix = name.rsplit(".", 1)[-1]
        if not any(MIGRATION_DIR.match(p) or p == "versions" for p in folder.split("/")) or TEST_DIR.search(name) or NOT_MIGRATION.search(name) or DOWN_FILE.search(name):
            continue
        if status not in ("M", "D") or suffix not in ("sql", "py", "rb", "ts", "js") or (judged is not None and status == "M" and name not in judged and checker.args.paths):
            continue
        old = apei_report.show(checker.root, checker.base, name)
        if old is None or not (suffix == "sql" or Checker.classify(name, suffix, old) or any(p.search(old) for _, p in UNREADABLE)):
            continue
        if status == "M":
            new = apei_report.read_text(checker.root / name) or ""
            if not same_code(name, old, new):
                checker.report.add("HIGH", "edited-merged-migration", name, 0, f"This migration is already {where} and was edited. Databases that ran it will not run it again, so they keep the old "
                                   "schema, and checksum-based tools refuse to start. Restore it and put the change in a new migration.", allow_in=new.splitlines()[:1])
        else:
            renamed = next((n for n, text in added.items() if text and same_code(name, old, text)), "")
            if renamed and identity(renamed) == identity(name):
                continue  # the folder moved, and the name that the runner stores is the same
            if renamed:
                checker.report.add("HIGH", "edited-merged-migration", name, 0, f"This migration is already {where} and was renamed to {renamed}. Runners know migrations by name, so it runs a second time. Keep the old name.")
            else:
                checker.report.add("MEDIUM", "deleted-migration", name, 0, f"This migration is already {where} and was deleted. A new database will miss it, and databases that ran it may refuse to start. "
                                   "Fine only as part of a planned squash.")


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="Checks database migrations for locks, table rewrites, statements that fail, and changes that break running code.")
    parser.add_argument("paths", nargs="*", default=[], help="a project folder, a migration folder, or migration files (default: the current folder)")
    parser.add_argument("--base", metavar="REF", help="judge only migrations added or changed since the branch left REF")
    parser.add_argument("--all", action="store_true", help="also judge migrations that are already committed")
    parser.add_argument("--dialect", choices=("auto", "postgres", "mysql"), default="auto", help="the database (default: detected and printed)")
    parser.add_argument("--large", metavar="TABLES", help="comma-separated tables that are big or busy; blocking changes to them become HIGH")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("migration-check", "migration")

    given = [Path(p) for p in args.paths] or [Path(".")]
    missing = [p for p in given if not p.exists()]
    for path in missing:
        report.skip(path, "does not exist")
    given = [p.resolve() for p in given if p.exists()]
    if not given:
        return report.finish(args)
    root = given[0] if len(given) == 1 and given[0].is_dir() else Path.cwd().resolve()
    if any(root != p and root not in p.parents for p in given):
        root = given[0].parent if given[0].is_file() else given[0]
    top = apei_report.git(root, "rev-parse", "--show-toplevel")
    args.in_git = bool(top)
    if top and Path(top.strip()).resolve() in [root, *root.parents]:
        root = Path(top.strip()).resolve()  # the code search and the dialect need the whole repository
    checker = Checker(root, args, report)

    folders = [p.relative_to(root).as_posix() for p in given if p.is_dir() and (p == root or root in p.parents)]
    wanted = {p.relative_to(root).as_posix() for p in given if p.is_file() and root in p.parents}
    judged = None
    if args.base:
        lines = apei_report.added_lines(root, args.base)
        if lines is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
        judged = {n for n in lines if under(n, folders) or n in wanted}
    elif wanted or args.all or not top or folders != ["."]:
        chosen = [f for f in folders if f != "."]
        judged = {n for n in checker.names if n in wanted or under(n, chosen)} if wanted or chosen else None
    else:
        judged = {n for n in apei_report.added_lines(root) or () if under(n, folders)}
    # Only for a migration that has not shipped does it matter what the code names now.
    checker.new = judged if judged is not None and not args.all and (args.base or wanted or folders == ["."]) else set()
    checker.names = sorted({*checker.names, *wanted})
    checker.run(wanted, judged)
    edited(checker, judged)
    if args.base and not report.checked and not report.skipped and not report.findings:
        report.note(f"No migration was added or changed since {args.base}.")
    if judged is not None and not args.base and not args.all and not wanted and not report.checked and not report.skipped and not report.findings:
        report.note("There is no uncommitted migration here. Use --base main for a branch, or --all for a survey of the old ones.")
    return report.finish(args)


def under(name, folders):
    return any(f == "." or name == f or name.startswith(f + "/") for f in folders)


if __name__ == "__main__":
    apei_report.run(main)
