"""Airflow, Dagster, and Prefect files: what runs on every parse, what a rerun does twice, and dates that move.

It reads the syntax tree and never imports the file. Standard library only, Python 3.10 or newer.
"""

import ast
import re

SOURCES = re.compile(r"^[ \t]*(?:from|import)\s+(airflow|dagster|prefect)\b", re.M)
NOW = re.compile(r"^(?:datetime\.)*(?:datetime|date)\.(?:now|utcnow|today)$|^pendulum\.(?:now|today|yesterday|tomorrow)$|^timezone\.utcnow$|^(?:\w+\.)*Timestamp\.(?:now|today)$")
MOVING = re.compile(NOW.pattern + r"|^(?:\w+\.)*days_ago$")
NETWORK = re.compile(r"^(?:requests|httpx)\.(?:get|post|put|patch|delete|head|request)$|^urllib\.request\.(?:urlopen|urlretrieve)$|^urlopen$|^(?:psycopg2?|pymysql|mysql\.connector|pyodbc|cx_Oracle|oracledb|snowflake\.connector|redshift_connector|duckdb|pymssql|clickhouse_connect)\.connect$|"
                     r"^(?:pd|pandas)\.read_(?:sql|sql_query|sql_table|gbq)$|^subprocess\.(?:run|check_output|check_call|call)$|^os\.system$")
HOOK_READS = {"get_records", "get_first", "get_pandas_df", "get_df", "get_conn", "run", "read_key", "list_keys", "get_sqlalchemy_engine", "execute", "query"}
SETTINGS = re.compile(r"^(?:\w+\.)*(?:Variable\.get|BaseHook\.get_connection|Connection\.get_connection_from_secrets)$")
SAFE_AGAIN = re.compile(r"\bon\s+conflict\b|\bon\s+duplicate\b|\bmerge\s+into\b|\binsert\s+overwrite\b|\bdelete\s+from\b|\btruncate\b|\bdrop\s+table\b|\bcreate\s+or\s+replace\b|\bnot\s+exists\b|\binsert\s+(?:or\s+)?(?:ignore|replace)\b|\breplace\s+into\b|\bleft\s+join\b.*\bis\s+null\b", re.I | re.S)
INSERT = re.compile(r"\binsert\s+into\s+(?!.{0,80}\bvalues\s*\(\s*%s\s*\)\s*$)", re.I)


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Call):
        inner = dotted(node.func)
        return ".".join([inner + "()", *reversed(parts)]) if inner else ""
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def last(node):
    return dotted(node).rsplit(".", 1)[-1]


def keyword(call, *names):
    return next((k.value for k in call.keywords if k.arg in names), None)


def literal(node):
    return node.value if isinstance(node, ast.Constant) else None


def outside_functions(nodes):
    """The nodes that run when the block runs: not the bodies of functions and lambdas."""
    queue = list(nodes)
    while queue:
        node = queue.pop(0)
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            queue += [*node.decorator_list, *node.args.defaults]
        elif isinstance(node, ast.If) and re.search(r"__name__|TYPE_CHECKING", ast.unparse(node.test)):
            queue += node.orelse
        elif not isinstance(node, ast.Lambda):
            queue += ast.iter_child_nodes(node)


class PipelineFile:
    def __init__(self, text, tree, add):
        self.text, self.tree, self.add = text, tree, add
        self.kinds = set(SOURCES.findall(text))
        self.parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        self.functions = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.names = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self.names[node.targets[0].id] = node.value
        self.dags, self.undecided, self.fragile = [], 0, 0  # lines of a DAG without `catchup`, and without `retries`

    def decorators(self, function):
        return [(dotted(d.func if isinstance(d, ast.Call) else d), d) for d in function.decorator_list]

    def run(self):
        """Checks the file and returns True when it defines a pipeline."""
        calls = [n for n in ast.walk(self.tree) if isinstance(n, ast.Call)]
        airflow = "airflow" in self.kinds
        builders = [f for f in self.functions.values() if airflow and any(re.fullmatch(r"(?:\w+\.)*dag", name) for name, _ in self.decorators(f))]
        self.dags = [c for c in calls if airflow and last(c.func) == "DAG" and dotted(c.func).count("(") == 0] + [d for f in builders for name, d in self.decorators(f) if last_part(name) == "dag" and isinstance(d, ast.Call)]
        tasks = self.tasks(calls)
        if not self.dags and not tasks and not builders:
            return False
        parse_time = list(self.tree.body) + [n for f in builders for n in f.body]
        self.check_parse_time(parse_time, "airflow" if airflow else next(iter(self.kinds)))
        if airflow:
            for dag in self.dags:
                self.check_dag(dag, calls)
            self.check_operators(calls)
        for function, kind, decorator in tasks:
            self.check_task(function, kind, decorator)
        return True

    def tasks(self, calls):
        """[(function, framework, decorator)]"""
        result, seen = [], set()
        for function in self.functions.values():
            for name, decorator in self.decorators(function):
                end, first = last_part(name), name.split(".")[0]
                kind = "airflow" if "airflow" in self.kinds and (first == "task" or end == "task") else "prefect" if "prefect" in self.kinds and end == "task" else "dagster" if "dagster" in self.kinds and end in ("asset", "op", "multi_asset") else ""
                if kind and function not in seen:
                    seen.add(function)
                    result.append((function, kind, decorator))
        if "airflow" in self.kinds:
            for call in calls:
                target = keyword(call, "python_callable")
                function = self.functions.get(target.id) if isinstance(target, ast.Name) else None
                if function and function not in seen:
                    seen.add(function)
                    result.append((function, "airflow", None))
        return result

    # ---- rules

    def check_parse_time(self, body, framework):
        said, called, self.settings = 0, [], []
        for node in outside_functions(body):
            if not isinstance(node, ast.Call):
                continue
            name = dotted(node.func)
            if name in self.functions and not self.functions[name].decorator_list:
                called.append((self.functions[name], node.lineno))
            said += self.slow_call(node, name, node.lineno, "", framework) if said < 6 else 0
        for function, line in called[:20]:
            for node in outside_functions(function.body):
                if isinstance(node, ast.Call) and said < 6:
                    said += self.slow_call(node, dotted(node.func), node.lineno, f" (`{function.name}` is called on line {line}, outside of any task)", framework)

        if self.settings:
            line, name, through = self.settings[0]
            more = f" So do {len(self.settings) - 1} more places in this file." if len(self.settings) > 1 else ""
            self.add("MEDIUM", "variable-while-parsing", line, f"`{name}` asks the metadata database again and again, whenever Airflow parses the file{through}.{more} Use a template (`{{{{ var.value.name }}}}`, `{{{{ conn.name }}}}`), or read it inside a task.")

    def slow_call(self, node, name, line, through, framework):
        when = "again and again, whenever Airflow parses the file" if framework == "airflow" else "every time the code is loaded"
        owner = re.sub(r"\(\).*", "", name.rsplit(".", 1)[0]) if "." in name else ""
        made = dotted(self.names[owner].func) if owner in self.names and isinstance(self.names[owner], ast.Call) else owner
        if NETWORK.match(name) or name.rsplit(".", 1)[-1] in HOOK_READS and made.endswith("Hook"):
            self.add("HIGH", "call-while-parsing", line, f"`{name.replace('()', '')}` runs {when}{through}, and not only in a run. When that server is slow or down, the pipeline cannot be loaded at all. Move the call into a task.")
            return 1
        if framework == "airflow" and SETTINGS.match(name):
            self.settings.append((line, name, through))
        return 0

    def resolve(self, node):
        return self.names.get(node.id, node) if isinstance(node, ast.Name) else node

    def defaults(self, dag):
        """{name: node} of default_args, when it is written in this file."""
        node = self.resolve(keyword(dag, "default_args"))
        if isinstance(node, ast.Dict):
            return {literal(k): v for k, v in zip(node.keys, node.values) if k is not None}, None in node.keys
        if isinstance(node, ast.Call) and last(node.func) == "dict":
            return {k.arg: k.value for k in node.keywords}, any(k.arg is None for k in node.keywords)
        return {}, node is not None

    def check_dag(self, dag, calls):
        defaults, unknown = self.defaults(dag)
        unknown = unknown or any(k.arg is None for k in dag.keywords)
        schedule = keyword(dag, "schedule", "schedule_interval", "timetable")
        never = schedule is None and "schedule_interval" not in self.text or isinstance(schedule, ast.Constant) and schedule.value in (None, "@once")
        start = keyword(dag, "start_date") or defaults.get("start_date")
        moving = self.moving(start)
        if moving and not never:
            now = isinstance(self.resolve(start), ast.Call) and bool(NOW.match(dotted(self.resolve(start).func)))  # and not "midnight of yesterday"
            why = "The first interval never ends, so the scheduler may never start a run. " if now else "Which runs exist then depends on the day on which somebody looks. "
            gone = "`days_ago` is also gone in Airflow 3. " if "days_ago" in moving else ""
            self.add("HIGH" if now else "MEDIUM", "moving-start-date", start.lineno, f"`start_date` uses `{moving}`, so it moves with every parse. {why}{gone}Write a fixed date, for example `pendulum.datetime(2025, 1, 1, tz=\"UTC\")`.")
        if not never and not unknown and keyword(dag, "catchup") is None:
            self.undecided = self.undecided or dag.lineno
        if not unknown and "retries" not in defaults and not any(keyword(c, "retries") is not None for c in calls):
            self.fragile = self.fragile or dag.lineno

    def moving(self, node):
        node = self.resolve(node)
        for part in ast.walk(node) if node is not None else ():
            if isinstance(part, ast.Call) and MOVING.match(dotted(part.func)):
                return ast.unparse(part)[:40]
        return ""

    def check_operators(self, calls):
        """SQL that stands in the arguments of an operator."""
        for call in calls:
            if not re.search(r"(?:Operator|Sensor)$", last(call.func)):
                continue
            sql = self.resolve(keyword(call, "sql", "query"))
            texts = [n for n in ast.walk(sql) if isinstance(n, ast.Constant) and isinstance(n.value, str)] if sql is not None else []
            whole = " ".join(t.value for t in texts)
            for text in texts:
                self.sql_text(text, whole)

    def sql_text(self, node, whole):
        match = re.search(r"\b(?:where|and|between|on)\b[^;]{0,200}?\b(current_date|current_timestamp|getdate\s*\(\)|now\s*\(\)|sysdate)", node.value, re.I)
        if match:
            line = node.lineno + node.value.count("\n", 0, match.start(1))
            self.add("MEDIUM", "now-in-task", line, f"The query filters on `{match.group(1).upper()}`. A rerun for last Tuesday then reads today's rows. Use the date of the run: `{{{{ ds }}}}` or `{{{{ data_interval_start }}}}`.")
        self.insert(node, whole, whole)

    def insert(self, node, whole, scope):
        match = INSERT.search(whole)
        if match and INSERT.search(node.value) and not SAFE_AGAIN.search(scope):
            inside = INSERT.search(node.value)
            self.add("MEDIUM", "append-on-rerun", node.lineno + node.value.count("\n", 0, inside.start()), "A plain INSERT: when the task is retried or cleared, the rows are there twice. Delete the period first in the same transaction, or use MERGE, `ON CONFLICT`, or an overwrite of the partition.")

    def check_task(self, function, kind, decorator):
        partitioned = kind == "dagster" and isinstance(decorator, ast.Call) and keyword(decorator, "partitions_def") is not None
        body = [n for statement in function.body for n in ast.walk(statement)]
        texts = [n for n in body if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        scope = " ".join(t.value for t in texts) + (" delete from " if any(isinstance(n, ast.Call) and re.search(r"delete|truncate|remove|unlink|rmtree", last(n.func)) for n in body) else "")
        if kind == "airflow" or partitioned:
            for node in body:
                if isinstance(node, ast.Call) and NOW.match(dotted(node.func)) and self.decides(node):
                    name = "the partition key" if partitioned else "`data_interval_start` or `logical_date` from the context"
                    self.add("MEDIUM", "now-in-task", node.lineno, f"`{ast.unparse(node)[:40]}` decides here which data is read or written. A retry after midnight or a rerun for an old day takes other data. Use {name}.")
                    break
        for node in body:
            if isinstance(node, ast.Call):
                how = literal(keyword(node, "if_exists")) if last(node.func) == "to_sql" else literal(node.args[0]) if last(node.func) == "mode" and node.args else literal(keyword(node, "mode")) if last(node.func) in ("save", "saveAsTable", "parquet", "write_deltalake", "insertInto") else None
                if how == "append" and not SAFE_AGAIN.search(scope):
                    self.add("MEDIUM", "append-on-rerun", node.lineno, f"`{last(node.func)}` appends. When the task is retried or cleared, the rows are there twice. Delete the rows of the period first, or overwrite its partition.")
        for node in texts:
            parent = self.parents.get(node)
            if not isinstance(parent, ast.Expr):  # not a docstring
                self.insert(node, node.value, scope)
        self.check_hidden_failure(function)

    def decides(self, node):
        """Whether the current time is turned into a date, a name, or a limit. Measuring how long something took is fine."""
        parent = self.parents.get(node)
        while isinstance(parent, (ast.Attribute, ast.Call, ast.BinOp, ast.keyword)):
            if isinstance(parent, ast.Attribute) and parent.attr in ("strftime", "isoformat", "date", "to_date_string", "format", "replace", "year", "month", "day"):
                return not self.logged(parent)
            if isinstance(parent, ast.BinOp) and isinstance(parent.op, (ast.Sub, ast.Add)):
                other = parent.right if any(n is node for n in ast.walk(parent.left)) else parent.left
                return any(isinstance(n, ast.Call) and last(n.func) in ("timedelta", "duration", "relativedelta", "DateOffset", "Timedelta") for n in ast.walk(other))
            parent = self.parents.get(parent)
        return False

    def logged(self, node):
        """The time goes to a person or into a column such as `loaded_at`; it does not choose the data."""
        while isinstance(self.parents.get(node), ast.Attribute) or isinstance(self.parents.get(node), ast.Call) and self.parents[node].func is node:
            node = self.parents[node]
        returned = isinstance(self.parents.get(node), ast.Return)
        while node is not None and not isinstance(node, ast.stmt):
            if isinstance(node, ast.Call) and re.search(r"^(?:print|(?:\w+\.)*(?:log|logger|logging|_log)\.\w+)$", dotted(node.func)):
                return True
            node = self.parents.get(node)
        names = [t.id for t in getattr(node, "targets", ()) if isinstance(t, ast.Name)]
        return any(re.search(r"(?:_at|time|timestamp|loaded|created|updated|run_id|now)$", n) for n in names) or returned

    def check_hidden_failure(self, function):
        body = [n for n in function.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)) and not isinstance(n, (ast.Import, ast.ImportFrom))]
        for node in body:
            if not isinstance(node, ast.Try) or sum(1 for _ in ast.walk(node)) < 0.6 * sum(1 for n in body for _ in ast.walk(n)):
                continue
            for handler in node.handlers:
                caught = {last(t) for t in (handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type])} if handler.type is not None else {""}
                inside = [n for part in handler.body for n in ast.walk(part)]
                acts = any(isinstance(n, (ast.Raise, ast.Return, ast.Yield, ast.Continue)) and not (isinstance(n, ast.Return) and (n.value is None or literal(n.value) in (None, False))) or isinstance(n, ast.Call) and re.search(r"fail|alert|slack|exit|notify|raise|retry", dotted(n.func), re.I) for n in inside)
                if caught & {"", "Exception", "BaseException"} and not acts:
                    self.add("MEDIUM", "hidden-failure", handler.lineno, f"`{function.name}` catches every error and only notes it, so the task is green when nothing was loaded, and the tasks behind it run on old data. Raise the error again after you logged it.")


def last_part(name):
    return name.rsplit(".", 1)[-1]


def dag_ids(tree):
    """[(dag id, line)] for ids that are written out."""
    result = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and last(node.func) == "DAG":
            value = literal(keyword(node, "dag_id")) or (literal(node.args[0]) if node.args else None)
            if isinstance(value, str):
                result.append((value, node.lineno))
    return result
