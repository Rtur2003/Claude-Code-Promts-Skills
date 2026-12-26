"""A dbt project: models, their tests and settings, and SQL mistakes that give wrong numbers without an error.

It reads files only: no `dbt parse`, no warehouse. Standard library only, Python 3.10 or newer.
"""

import re
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import apei_yaml  # noqa: E402
from sql_shape import JINJA, REF, SOURCE, Group, Query, SqlError, is_subquery, op, plain_sql, walk_items, word  # noqa: E402

FINAL = re.compile(r"(?:^|/)(?:marts?|reporting|reports|final|gold|published?|exposures)(?:/|$)|(?:^|/)(?:fct|fact|dim|mart|rpt|report)_[^/]*$")
STAGING = re.compile(r"(?:^|/)(?:staging|stage|base|raw|bronze|landing|intermediate)(?:/|$)|(?:^|/)(?:stg|base|int|src)_[^/]*$")
UNIQUE = re.compile(r"unique|primary_key|\bpk\b", re.I)
WHOLE_NUMBERS = {"postgres", "redshift", "trino", "athena", "sqlserver", "synapse", "fabric", "sqlite", "materialize", "greenplum"}  # 1 / 2 = 0 here
FRACTIONS = {"bigquery", "snowflake", "databricks", "spark", "clickhouse", "duckdb", "mysql", "oracle"}
STAMP = re.compile(r"(?:_at|_ts|_timestamp|_datetime|_time|^timestamp|^created|^updated|^datetime)$", re.I)


def as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def test_names(items):
    """[(name, arguments)] for a list of tests, which may be strings or mappings."""
    result = []
    for item in as_list(items):
        if isinstance(item, str):
            result.append((item, {}))
        elif isinstance(item, dict) and item:
            name = item.get("test_name") or next(iter(item))
            inner = item.get(next(iter(item)))
            result.append((str(name), inner if isinstance(inner, dict) else item))
    return result


class Model:
    def __init__(self, name, path):
        self.name, self.path, self.config, self.sql, self.query, self.text = name, path, {}, "", None, ""
        self.unique, self.not_null, self.other_unique, self.described, self.columns = set(), set(), False, False, set()
        self.relations = {}  # column: name of the model it points to
        self.uses_incremental = False  # True, False, or None when a macro may hold the filter


class Project:
    def __init__(self, report, root, folder, names, added):
        self.report, self.root, self.folder, self.added = report, root, folder, added
        prefix = folder + "/" if folder else ""
        self.files = [n[len(prefix):] for n in names if n.startswith(prefix)]
        self.prefix, self.models, self.sources, self.others, self.lines = prefix, {}, [], set(), {}
        self.dialect, self.reads_all = "", []

    def shown(self, path):
        return self.prefix + path

    def add(self, severity, rule, path, line, message):
        if self.added is not None:
            changed = self.added.get(self.shown(path))
            if changed is None or line and line not in changed:
                return
        self.report.add(severity, rule, self.shown(path), line, message, allow_in=self.lines.get(path))

    # ---- reading

    def read_yaml(self, path):
        text = apei_report.read_text(self.root / self.shown(path))
        if text is None:
            return []
        self.lines[path] = text.split("\n")
        try:
            return apei_yaml.load_all(text)
        except apei_yaml.YamlError as error:
            self.report.skip(self.shown(path), f"YAML: {error}", incomplete="{{" not in text and "{%" not in text)
            return []

    def read(self):
        documents = self.read_yaml("dbt_project.yml")
        self.settings = documents[0] if documents and isinstance(documents[0], dict) else {}
        if not documents:
            return False
        self.name = str(self.settings.get("name") or "")
        paths = lambda *keys, default: [str(p).strip("./").rstrip("/") for k in keys if self.settings.get(k) for p in as_list(self.settings[k])] or default
        self.model_paths, seeds, snapshots = paths("model-paths", "source-paths", default=["models"]), paths("seed-paths", "data-paths", default=["seeds", "data"]), paths("snapshot-paths", default=["snapshots"])
        packages = str(self.settings.get("packages-install-path") or "dbt_packages")
        inside = lambda name, folders: any(name.startswith(f + "/") for f in folders) and not name.startswith((packages + "/", "dbt_modules/", "target/"))
        for name in self.files:
            stem = PurePosixPath(name).stem
            if inside(name, self.model_paths) and name.endswith((".sql", ".py")):
                self.models[re.sub(r"\.v\d+$", "", stem)] = Model(stem, name)
            elif inside(name, seeds) and name.endswith(".csv") or inside(name, snapshots) and name.endswith(".sql"):
                self.others.add(stem)
        for name in self.files:
            if name.endswith((".yml", ".yaml")) and inside(name, [*self.model_paths, *seeds, *snapshots]):
                for document in self.read_yaml(name):
                    if isinstance(document, dict):
                        self.read_properties(name, document)
        for model in self.models.values():
            if model.path.endswith(".sql"):
                self.read_model(model)
        self.dialect = self.find_dialect()
        return True

    def find_dialect(self):
        """The database, when a requirements file or profile names one adapter."""
        found = set()
        for name in self.files:
            if PurePosixPath(name).name in ("profiles.yml", "requirements.txt", "pyproject.toml", "Pipfile", "requirements.in"):
                text = apei_report.read_text(self.root / self.shown(name)) or ""
                found |= set(re.findall(r"dbt-(\w+)", text)) | set(re.findall(r"^[ \t]*type:\s*['\"]?(\w+)", text, re.M))
        found &= WHOLE_NUMBERS | FRACTIONS
        return found.pop() if len(found) == 1 else ""

    def read_properties(self, path, document):
        for item in as_list(document.get("models")):
            model = self.models.get(str(item.get("name"))) if isinstance(item, dict) else None
            if model is None:
                continue
            model.described = True
            for key in ("config", "meta"):
                if isinstance(item.get(key), dict) and key == "config":
                    model.config.update(item[key])
            tests = test_names(item.get("tests")) + test_names(item.get("data_tests"))
            for version in as_list(item.get("versions")):
                if isinstance(version, dict):
                    tests += test_names(version.get("tests")) + test_names(version.get("data_tests"))
            keys = [c for c in as_list(item.get("constraints")) if isinstance(c, dict) and c.get("type") in ("primary_key", "unique")]
            for name, arguments in tests:
                if UNIQUE.search(name):
                    column = arguments.get("column_name")
                    model.unique.add(str(column).lower()) if isinstance(column, str) else setattr(model, "other_unique", True)
            model.other_unique = model.other_unique or bool(keys)
            for column in as_list(item.get("columns")):
                if not isinstance(column, dict):
                    continue
                name = str(column.get("name")).lower()
                model.columns.add(name)
                for constraint in as_list(column.get("constraints")):
                    kind = constraint.get("type") if isinstance(constraint, dict) else None
                    if kind in ("primary_key", "unique"):
                        model.unique.add(name)
                    if kind in ("primary_key", "not_null"):
                        model.not_null.add(name)
                for test, arguments in test_names(column.get("tests")) + test_names(column.get("data_tests")):
                    if UNIQUE.search(test):
                        model.unique.add(name)
                    if "not_null" in test or "primary_key" in test:
                        model.not_null.add(name)
                    if test == "relationships":
                        inner = arguments.get("arguments") if isinstance(arguments.get("arguments"), dict) else arguments
                        target = re.search(r"ref\(\s*['\"]([\w.-]+)", str(inner.get("to")))
                        if target and inner.get("field"):
                            model.relations[name] = (target.group(1), str(inner["field"]).lower())
        for source in as_list(document.get("sources")):
            if isinstance(source, dict):
                self.sources.append((path, source))
        for item in as_list(document.get("snapshots")) + as_list(document.get("seeds")):
            if isinstance(item, dict):
                self.others.add(str(item.get("name")))

    def folder_config(self, path):
        """Settings from dbt_project.yml that reach this model by its folder."""
        node = self.settings.get("models")
        node = node if isinstance(node, dict) else {}
        result = {}
        parts = PurePosixPath(path).with_suffix("").parts
        base = next((m for m in self.model_paths if path.startswith(m + "/")), "models")
        for step in [None, self.name, *parts[len(PurePosixPath(base).parts):]]:
            if step is not None:
                node = node.get(step) if isinstance(node, dict) else None
            if not isinstance(node, dict):
                break
            result.update({str(k).lstrip("+"): v for k, v in node.items() if str(k).startswith("+") or not isinstance(v, dict)})
        return result

    def read_model(self, model):
        text = apei_report.read_text(self.root / self.shown(model.path))
        if text is None:
            self.report.skip(self.shown(model.path), "unreadable")
            return
        model.text, self.lines[model.path] = text, text.split("\n")
        model.sql, written = plain_sql(text)
        model.config = {**self.folder_config(model.path), **model.config, **written}
        body = re.sub(r"\{\{-?\s*config\s*\(.*?\)\s*-?\}\}", "", text, flags=re.S)
        model.uses_incremental = bool(re.search(r"is_incremental|incremental|\bthis\b", body, re.I))
        macros = set(re.findall(r"\{[{%]-?\s*(?:call\s*(?:\([^)]*\))?\s*)?((?:\w+\.)?\w+)\s*\(", body)) - {"ref", "source", "var", "env_var", "set", "if", "for", "config"}
        if not model.uses_incremental and any(not m.startswith(("dbt_utils.", "dbt.")) for m in macros):
            model.uses_incremental = None
        try:
            model.query = Query(model.sql)
        except (SqlError, RecursionError) as error:
            self.report.skip(self.shown(model.path), f"SQL: {error}", incomplete=False)

    # ---- rules

    def run(self):
        if not self.read():
            return 0
        if not self.models:
            return 0
        for model in self.models.values():
            if model.config.get("enabled") is False:
                continue
            self.check_incremental(model)
            if model.query:
                self.check_tables(model)
                check_sql(model.query, lambda *a, m=model: self.add(a[0], a[1], m.path, a[2], a[3]), self.dialect, self, model)
        changed = [m for m in self.reads_all if self.added is None or self.shown(m.path) in self.added]
        if changed:
            names = ", ".join(f"`{m.name}`" for m in changed[:5]) + (f" and {len(changed) - 5} more" if len(changed) > 5 else "")
            self.report.add("LOW", "incremental-reads-all", self.shown(changed[0].path), 0, f"{len(changed)} incremental {'model has' if len(changed) == 1 else 'models have'} a `unique_key` and no `is_incremental()` filter ({names}), so every run reads and merges all rows. Filter on a load time, with some overlap for late rows, or make it a table.")
        self.check_tests()
        self.check_star()
        self.check_sources()
        return len(self.read_models())

    def read_models(self):
        """The models whose content was really read; one with broken SQL stands under NOT CHECKED."""
        return [m for m in self.models.values() if m.query is not None or not m.path.endswith(".sql")]

    def check_incremental(self, model):
        config = model.config
        if config.get("materialized") != "incremental":
            return
        if "unique_key" in config and config["unique_key"] is None and "unique_key" not in model.text:
            config = {k: v for k, v in config.items() if k != "unique_key"}
        line = next((n for n, text in enumerate(self.lines.get(model.path, []), 1) if "incremental" in text), 1)
        strategy = str(config.get("incremental_strategy") or "")
        replaces = re.search(r"overwrite|microbatch|replace|partition", strategy) or strategy and strategy not in ("append", "merge", "delete+insert")
        has_key = "unique_key" in config
        unknown = "incremental_strategy" in config and config["incremental_strategy"] is None
        if has_key or replaces or unknown:
            if has_key and model.uses_incremental is False and not replaces and model.path.endswith(".sql"):
                self.reads_all.append(model)
            return
        if model.path.endswith(".py"):
            return
        if model.uses_incremental is None:
            return
        if not model.uses_incremental:
            if strategy == "append":
                if not re.search(r"\bnow\s*\(|current_(?:timestamp|date)|getdate|sysdate|run_started_at|invocation_id", model.text, re.I):
                    self.add("MEDIUM", "incremental-doubles", model.path, line, "The model appends and has no `is_incremental()` filter, so every run adds all rows of the query again. That is right only for a log of snapshots, and then each row needs the time of the run.")
                return
            self.add("HIGH", "incremental-doubles", model.path, line, "The model is incremental without a `unique_key` and without an `is_incremental()` filter. Most adapters append then, so every run adds all rows again. Add both, or make it a table.")
        elif strategy == "append":
            return
        else:
            self.add("MEDIUM", "incremental-without-key", model.path, line, "The model is incremental without a `unique_key`, and most adapters only append then. A late row, an overlap in the filter, or a rerun gives duplicates. Set `unique_key`, a strategy that overwrites partitions, or `incremental_strategy=\"append\"` to say that it is meant.")

    def check_tables(self, model):
        """Tables that are written out in place of ref() and source()."""
        known = set(self.models) | self.others
        lower = {k.lower(): k for k in known}
        for select in model.query.selects:
            aliases = {t.alias for t in select.tables} | set(model.query.ctes)
            for table in select.tables:
                name = table.name
                if not name or name.startswith((REF, SOURCE)) or JINJA in name or "()" in name or table.group is not None or name.lower() in model.query.ctes:
                    continue
                parts = name.lower().split(".")
                if len(parts) > 1 and (parts[0] in aliases - {table.alias} or parts[0] in model.query.ctes or parts[0].startswith((REF, SOURCE)) or "information_schema" in parts):
                    continue
                end = lower.get(parts[-1])
                if end and end != model.name and not (len(parts) == 1 and any(t is not table and t.alias == parts[0] for t in select.tables)):
                    self.add("HIGH", "table-instead-of-ref", model.path, table.line, f"`{name}` is the model `{end}` of this project, written as a table name. dbt does not know the order then, and a development run reads production. Write `{{{{ ref('{end}') }}}}`.")
                elif len(parts) > 1:
                    self.add("MEDIUM", "table-instead-of-source", model.path, table.line, f"`{name}` is written out, so it is not in the lineage, and every environment reads the same table. Declare it under `sources` and use `source()`.")

    def check_tests(self):
        chosen = [m for m in self.models.values() if m.config.get("materialized") != "ephemeral" and m.config.get("enabled") is not False and (self.added is None or self.shown(m.path) in self.added)]
        without = [m for m in chosen if not m.unique and not m.other_unique]
        final = [m for m in without if FINAL.search(PurePosixPath(m.path).with_suffix("").as_posix())]
        names = lambda models: ", ".join(f"`{m.name}`" for m in sorted(models, key=lambda m: m.name)[:6]) + (f" and {len(models) - 6} more" if len(models) > 6 else "")
        place = "dbt_project.yml"
        total = lambda models: sum(bool(FINAL.search(PurePosixPath(m.path).with_suffix("").as_posix())) for m in models)
        if final:
            self.report.add("MEDIUM", "no-key-test", self.shown(place if len(final) > 1 else final[0].path), 0, f"{len(final)} of {total(chosen)} final models have no test that a row is unique: {names(final)}. A join that multiplies rows then goes into every report. Add `unique` and `not_null` on the key, or `dbt_utils.unique_combination_of_columns`.")
        rest = [m for m in without if m not in final]
        if rest:
            self.report.add("LOW", "no-key-test", self.shown(place if len(rest) > 1 else rest[0].path), 0, f"{len(rest)} other models have no test that a row is unique: {names(rest)}.")
        gaps = [m for m in chosen if m.unique and not m.not_null & m.unique and not m.other_unique]
        if gaps:
            self.report.add("LOW", "key-may-be-null", self.shown(place if len(gaps) > 1 else gaps[0].path), 0, f"{names(gaps)}: the key has a `unique` test and no `not_null` test. `unique` leaves out empty values, so any number of rows without a key pass.")

    def check_star(self):
        found = []
        for model in self.models.values():
            if model.query and FINAL.search(PurePosixPath(model.path).with_suffix("").as_posix()) and (self.added is None or self.shown(model.path) in self.added):
                for select in model.query.final:
                    items = select.clauses.get("SELECT", [])
                    if len(items) == 1 and op(items[0]) == "*" and len(select.tables) == 1 and select.tables[0].name.startswith((REF, SOURCE)):
                        found.append(model)
        if found:
            self.report.add("LOW", "star-in-final-model", self.shown(found[0].path), 0, f"{len(found)} final {'model selects' if len(found) == 1 else 'models select'} `*` from another model ({', '.join(f'`{m.name}`' for m in found[:5])}), so a new or renamed column upstream changes the report without a review. Name the columns.")

    def check_sources(self):
        stale, tables = [], 0
        for path, source in self.sources:
            if self.added is not None and self.shown(path) not in self.added:
                continue
            config = source.get("config") if isinstance(source.get("config"), dict) else {}
            whole = source.get("freshness") or config.get("freshness")
            for table in as_list(source.get("tables")):
                if not isinstance(table, dict):
                    continue
                tables += 1
                inner = table.get("config") if isinstance(table.get("config"), dict) else {}
                if not (whole or table.get("freshness") or inner.get("freshness")):
                    stale.append((path, f"{source.get('name')}.{table.get('name')}"))
        if stale:
            names = ", ".join(f"`{n}`" for _, n in stale[:5]) + (f" and {len(stale) - 5} more" if len(stale) > 5 else "")
            self.report.add("LOW", "source-without-freshness", self.shown(stale[0][0]), 0, f"{len(stale)} of {tables} source tables have no `freshness`, so nobody hears when a load stops: {names}. `dbt build` is green on old data.")


# ---------------------------------------------------------------- SQL

def column_of(item_list, at):
    """(alias or "", column, next index) for `a.b` or `b` at this place, or None."""
    items = item_list
    if at >= len(items) or isinstance(items[at], Group) or items[at].kind not in ("word", "name"):
        return None
    if at + 2 < len(items) and op(items[at + 1]) == "." and not isinstance(items[at + 2], Group) and items[at + 2].kind in ("word", "name"):
        return items[at].text.lower(), items[at + 2].text.lower(), at + 3
    return "", items[at].text.lower(), at + 1


def check_sql(query, add, dialect="", project=None, model=None):
    """Mistakes that run without an error. `add(severity, rule, line, message)`."""
    for select in query.selects:
        every = [i for part in select.clauses.values() for i in part]
        for items, at in walk_items(every):
            if word(items[at]) == "NOT" and at + 2 < len(items) and word(items[at + 1]) == "IN" and is_subquery(items[at + 2]) and own(items, every):
                check_not_in(items, at, add, project)
            elif word(items[at]) == "BETWEEN" and own(items, every):
                check_between(items, at, add)
            elif op(items[at]) == "/" and dialect not in FRACTIONS and own(items, every):
                check_division(items, at, add, dialect)
        check_left_join(select, add)
        if project:
            check_fan_out(select, query, add, project)


def own(items, every):
    """A subquery is a Select of its own, so what stands in it is looked at there."""
    return items is every or not (items and word(items[0]) in ("SELECT", "WITH") if not isinstance(items[0], Group) else False)


def check_not_in(items, at, add, project):
    group = items[at + 2]
    where = next((n for n, i in enumerate(group) if word(i) == "WHERE"), len(group))
    start = 1 + (len(group) > 1 and word(group[1]) == "DISTINCT")
    found = column_of(group, start)
    text = " ".join(i.text.lower() for i in group if not isinstance(i, Group))
    if not found or f"{found[1]} is not null" in text or word(group[0]) == "WITH" or where < start:
        return
    end = found[2]
    if end < len(group) and word(group[end]) != "FROM":
        return  # an expression such as coalesce, or several columns
    if project:
        source = next((group[n + 1].text for n, i in enumerate(group[:-1]) if word(i) == "FROM" and not isinstance(group[n + 1], Group)), "")
        target = project.models.get(source[len(REF):]) if source.startswith(REF) else None
        if target and found[1] in target.not_null:
            return
    add("MEDIUM", "not-in-with-null", items[at].line, f"`NOT IN` with a subquery: one empty `{found[1]}` in it, and the condition is never true, so the result has no rows. Use `NOT EXISTS`, or add `where {found[1]} is not null`.")


def check_between(items, at, add):
    before = items[at - 1] if at else None
    if before is None or isinstance(before, Group) or before.kind not in ("word", "name") or not STAMP.search(before.text) or word(before) in ("NOT",):
        return
    rest = [i for i in items[at + 1:at + 8]]
    end = next((n for n, i in enumerate(rest) if word(i) == "AND"), None)
    if end is None or end + 1 >= len(rest):
        return
    after = rest[end + 1:]
    value = after[1] if word(after[0]) in ("DATE", "TIMESTAMP") and len(after) > 1 else after[0]
    if not isinstance(value, Group) and value.kind == "str" and re.fullmatch(r"\d{4}-\d\d-\d\d", value.text):
        add("MEDIUM", "between-on-time", items[at].line, f"`{before.text} BETWEEN ... AND '{value.text}'` ends at midnight, so all of that last day after 00:00 is missing. Write `>= start AND < the day after the end`.")


def counts(items, at, step):
    """True when the operand next to `/` can only be a whole number: COUNT(...), or SUM(CASE ... THEN 1 ELSE 0 END)."""
    if step > 0:
        name, group = word(items[at + 1]) if at + 1 < len(items) else "", items[at + 2] if at + 2 < len(items) else None
    else:
        group, name = items[at - 1] if at >= 1 else None, word(items[at - 2]) if at >= 2 else ""
    if not isinstance(group, Group):
        return False
    if name == "NULLIF" and step > 0:
        return bool(group) and word(group[0]) in ("COUNT", "COUNTIF", "SUM") and len(group) > 1 and counts([None, *group], 0, 1)
    if name in ("COUNT", "COUNT_IF", "COUNTIF"):
        return True
    if name == "SUM" and group and word(group[0]) == "CASE":
        return all(not isinstance(i, Group) and (i.kind == "num" and re.fullmatch(r"\d+", i.text)) for n, i in enumerate(group) if n and word(group[n - 1]) in ("THEN", "ELSE"))
    return False


def check_division(items, at, add, dialect):
    if not (counts(items, at, -1) and counts(items, at, 1)):
        return
    if at >= 3 and op(items[at - 3]) in ("*", "/"):  # 1.0 * count(a) / count(b)
        return
    if dialect:
        add("HIGH", "whole-number-division", items[at].line, f"Both sides are counts, and {dialect} divides whole numbers without the fraction: 1 / 2 is 0. Multiply by 1.0 first, or cast one side.")
    else:
        add("LOW", "whole-number-division", items[at].line, "Both sides are counts. PostgreSQL, Redshift, Trino, Athena, and SQL Server cut the fraction off here (1 / 2 is 0); BigQuery, Snowflake, and Databricks do not. Multiply by 1.0 if the first group is yours.")


def check_left_join(select, add):
    """A condition in WHERE on the right side of a LEFT JOIN throws away the rows that the LEFT JOIN kept."""
    optional = {}
    for n, table in enumerate(select.tables):
        if table.join == "left":
            optional[table.alias] = table
        elif table.join in ("right", "full"):
            return
    where = select.clauses.get("WHERE", [])
    if not optional or not where or any(word(i) == "OR" for i in where):
        return
    parts, current, between = [], [], False
    for item in where:
        if word(item) == "BETWEEN":
            between = True
        if word(item) == "AND" and not between:
            parts.append(current)
            current = []
            continue
        if word(item) == "AND":
            between = False
        current.append(item)
    for part in [*parts, current]:
        found = column_of(part, 0)
        if not found or found[0] not in optional or found[2] >= len(part):
            continue
        sign, following = part[found[2]], part[found[2] + 1:]
        if op(sign) in ("=", "<", ">", "<=", ">=", "<>", "!=") or word(sign) in ("IN", "LIKE", "ILIKE", "BETWEEN") or word(sign) == "NOT" and following and word(following[0]) in ("IN", "LIKE"):
            table = optional[found[0]]
            # A later inner join on this table drops the empty rows anyway.
            if any(t.join in ("inner", "from", "comma") and t is not table and any(not isinstance(i, Group) and i.text.lower() == found[0] for i in t.on) for t in select.tables[select.tables.index(table) + 1:]):
                continue
            add("MEDIUM", "left-join-undone", part[0].line, f"`{found[0]}` comes from a LEFT JOIN, and `WHERE {found[0]}.{found[1]} ...` drops every row without a match, so it works like an INNER JOIN. Move the condition into `ON`, or write INNER JOIN if that is meant.")
            return


def model_behind(name, query, project, depth=0):
    """The model that a table name stands for: ref(), or a CTE that only passes one model on."""
    if name.startswith(REF):
        return project.models.get(name[len(REF):])
    selects = query.ctes.get(name.lower())
    if not selects or len(selects) != 1 or depth > 5:
        return None
    select = selects[0]
    if len(select.tables) != 1 or select.clauses.get("GROUP") or select.clauses.get("QUALIFY") or select.tables[0].group is not None or any(word(i) == "DISTINCT" for i in select.clauses.get("SELECT", [])[:1]):
        return None
    if any(isinstance(i, Group) or word(i) in ("CASE", "AS") for i in select.clauses.get("SELECT", [])):
        return None  # a renamed column could be the key
    return model_behind(select.tables[0].name, query, project, depth + 1)


def check_fan_out(select, query, add, project):
    """SUM over the one side of a one-to-many join. Reported only when the tests of the project prove both sides."""
    behind = {t.alias: model_behind(t.name, query, project) for t in select.tables}
    for table in select.tables[1:]:
        many = behind.get(table.alias)
        on = table.on
        if many is None or not many.unique or len(on) != 7 or op(on[3]) != "=" or op(on[1]) != "." or op(on[5]) != ".":
            continue
        one, two = column_of(on, 0), column_of(on, 4)
        mine, other = (one, two) if one[0] == table.alias else (two, one)
        if mine[0] != table.alias or other[0] not in behind:
            continue
        base = behind[other[0]]
        if base is None or other[1] not in base.unique or mine[1] in many.unique or many.relations.get(mine[1], (None, None))[1] != other[1]:
            continue
        for items, at in walk_items(select.clauses.get("SELECT", [])):
            if word(items[at]) in ("SUM", "AVG") and at + 1 < len(items) and isinstance(items[at + 1], Group):
                inner = column_of(items[at + 1], 0)
                if inner and inner[0] == other[0] and inner[2] == len(items[at + 1]):
                    add("HIGH", "sum-counts-twice", items[at].line, f"`{word(items[at])}({inner[0]}.{inner[1]})` is taken after the join with `{many.name}`, which has several rows for one `{base.name}` (its tests say so). Every value is counted once for each of them. Aggregate `{many.name}` first, or sum before the join.")
                    return
