"""The structure of a SELECT statement: CTEs, tables with their aliases, joins, and clauses. Also turns dbt's Jinja into plain names.

Standard library only, Python 3.10 or newer, with sqlread.py next to it.
"""

import ast
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sqlread import SqlError, tokenize  # noqa: E402

REF = "__ref__"
SOURCE = "__source__"
JINJA = "__jinja__"
_QUOTED = r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\""  # inside {{ }}, a string may hold {{ }} itself
_JINJA = re.compile(r"\{#.*?#\}|\{\{-?((?:" + _QUOTED + r"|(?!\}\})[^'\"]|['\"])*?)-?\}\}|\{%-?((?:" + _QUOTED + r"|(?!%\})[^'\"]|['\"])*?)-?%\}", re.S)
_REF = re.compile(r"^\s*(?:builtins\.)?ref\(\s*(?:(['\"])([\w.-]+)\1\s*,\s*)?(['\"])([\w.-]+)\3\s*(?:,\s*v(?:ersion)?\s*=\s*[^)]*)?\)\s*$")
_SOURCE = re.compile(r"^\s*(?:builtins\.)?source\(\s*(['\"])([^'\"]+)\1\s*,\s*(['\"])([^'\"]+)\3\s*\)\s*$")


def plain_sql(text):
    """(SQL, config) for a dbt file. `ref` and `source` become names, other expressions become a placeholder, blocks and comments
    disappear, and every line keeps its number. config is {name: value}; a value that only dbt can compute is None."""
    config = {}

    def replace(match):
        lines = "\n" * match.group().count("\n")
        body = match.group(1)
        if body is None:
            return " " + lines
        if found := _REF.match(body):
            return f"{REF}{found.group(4)}{lines}".replace("-", "_") if "-" in found.group(4) else REF + found.group(4) + lines
        if found := _SOURCE.match(body):
            return SOURCE + re.sub(r"\W", "_", f"{found.group(2)}__{found.group(4)}") + lines
        if re.match(r"\s*config\s*\(", body):
            config.update(read_config(body.strip()))
            return " " + lines
        before = text[max(0, match.start() - 1):match.start()]
        after = text[match.end():match.end() + 1]
        name = JINJA if not (before.isalnum() or before in "_'\"" or after.isalnum() or after == "_") else "j"
        return name + lines
    return _JINJA.sub(replace, text), config


def read_config(body):
    try:
        call = ast.parse(re.sub(r"\btrue\b", "True", re.sub(r"\bfalse\b", "False", body)), mode="eval").body
    except (SyntaxError, ValueError):
        return {name: None for name in re.findall(r"\b(\w+)\s*=(?!=)", body)}
    result = {}
    for item in getattr(call, "keywords", ()):
        try:
            result[item.arg] = ast.literal_eval(item.value)
        except (ValueError, SyntaxError, TypeError):
            result[item.arg] = None
    return result


# ---------------------------------------------------------------- the tree

class Group(list):
    """What stands between two parentheses: tokens and further groups."""

    line = 0


def tree(text):
    try:
        tokens = list(tokenize(text, "`" in text))
    except SqlError:  # BigQuery and Spark write strings in double quotes and escape with a backslash, PostgreSQL does not
        tokens = list(tokenize(text, "`" not in text))
    root = Group()
    stack = [root]
    for token in tokens:
        if token.kind == "op" and token.text == "(":
            group = Group()
            group.line = token.line
            stack[-1].append(group)
            stack.append(group)
        elif token.kind == "op" and token.text == ")":
            if len(stack) == 1:
                raise SqlError("a parenthesis is closed that was never opened", token.line)
            stack.pop()
        else:
            stack[-1].append(token)
    return root


def word(item):
    return item.text.upper() if not isinstance(item, Group) and item.kind == "word" else ""


def op(item):
    return item.text if not isinstance(item, Group) and item.kind == "op" else ""


CLAUSES = {"SELECT", "FROM", "WHERE", "GROUP", "HAVING", "ORDER", "QUALIFY", "LIMIT", "WINDOW"}
STOP = CLAUSES | {"ON", "USING", "JOIN", "LEFT", "RIGHT", "FULL", "INNER", "OUTER", "CROSS", "NATURAL", "UNION", "INTERSECT", "EXCEPT", "AS", "LATERAL", "ASOF", "PIVOT", "UNPIVOT", "TABLESAMPLE", "FOR", "SEMI", "ANTI", "WITH", "ANY", "GLOBAL", "MATCH_RECOGNIZE"}


class Table:
    def __init__(self, name, alias, line, kind, group=None):
        self.name, self.alias, self.line, self.join, self.group, self.on = name, alias, line, kind, group, []


class Select:
    """One SELECT with its clauses at its own level; subqueries are Groups inside them."""

    def __init__(self, items):
        self.clauses, name = {}, None
        self.line = next((i.line for i in items), 0)
        for item in items:
            if word(item) in CLAUSES and not (word(item) == "FROM" and name == "SELECT" and self.clauses["SELECT"] and word(self.clauses["SELECT"][-1]) == "DISTINCT" and len(self.clauses["SELECT"]) > 1 and word(self.clauses["SELECT"][-2]) in ("IS", "NOT")):
                name = word(item)
                self.clauses.setdefault(name, [])
            elif name:
                self.clauses[name].append(item)
        self.tables = self.read_tables(self.clauses.get("FROM", []))

    def read_tables(self, items):
        """Tables of the FROM clause. `join` is "from", "comma", "left", "inner", and so on."""
        result, at, kind = [], 0, "from"
        while at < len(items):
            item, up = items[at], word(items[at])
            if up in ("LEFT", "RIGHT", "FULL", "CROSS", "INNER", "NATURAL", "ASOF", "SEMI", "ANTI", "GLOBAL", "ANY"):
                kind = up.lower() if kind in ("done", "from", "comma") or up in ("SEMI", "ANTI") else kind
                at += 1
            elif up in ("OUTER", "LATERAL"):
                at += 1
            elif up == "JOIN":
                kind = "inner" if kind == "done" else kind
                at += 1
                at = self.table(items, at, kind, result)
                kind = "done"
            elif op(item) == ",":
                at = self.table(items, at + 1, "comma", result)
                kind = "done"
            elif kind == "from" and not result:
                at = self.table(items, at, "from", result)
                kind = "done"
            else:
                if result and up not in ("ON", "USING"):
                    result[-1].on.append(item)
                at += 1
        return result

    @staticmethod
    def table(items, at, kind, result):
        while at < len(items) and word(items[at]) in ("LATERAL", "ONLY"):
            at += 1
        if at >= len(items):
            return at
        first, group, parts = items[at], None, []
        if isinstance(first, Group):
            group, at = first, at + 1
        else:
            while at < len(items) and not isinstance(items[at], Group) and items[at].kind in ("word", "name", "num"):
                if parts and word(items[at]) in STOP:
                    break
                parts.append(items[at].text)
                at += 1
                if at < len(items) and op(items[at]) in (".", "-"):  # my-project.dataset.table in BigQuery
                    parts.append(op(items[at]))
                    at += 1
                    continue
                break
            if not parts:
                return at + 1
            if at < len(items) and isinstance(items[at], Group):
                group, at, parts = items[at], at + 1, [*parts, "()"]  # a table function
        alias = ""
        if at < len(items) and word(items[at]) == "AS":
            at += 1
        if at < len(items) and not isinstance(items[at], Group) and items[at].kind in ("word", "name") and (items[at].kind == "name" or word(items[at]) not in STOP):
            alias, at = items[at].text, at + 1
        name = "".join(parts)
        result.append(Table(name, (alias or name.rsplit(".", 1)[-1]).lower(), first.line, kind, group))
        return at


class Query:
    """A whole statement: `ctes` maps a name to its list of Selects, `selects` holds every Select of the file."""

    def __init__(self, text):
        self.ctes, self.selects, self.final = {}, [], []
        self.final = self.read(tree(text))

    def read(self, items):
        items = list(items)
        while items and op(items[-1]) == ";":
            items.pop()
        at = next((n for n, i in enumerate(items) if word(i) in ("WITH", "SELECT") or isinstance(i, Group)), None)
        if at is None:
            return []
        if word(items[at]) == "WITH":
            at += 1
            while at < len(items):
                if word(items[at]) == "RECURSIVE":
                    at += 1
                if at + 1 >= len(items) or isinstance(items[at], Group):
                    break
                name, scan = items[at].text.lower(), at + 1
                while scan < len(items) and not (word(items[scan]) == "AS"):
                    scan += 1
                scan += 1
                while scan < len(items) and word(items[scan]) in ("NOT", "MATERIALIZED"):
                    scan += 1
                if scan >= len(items) or not isinstance(items[scan], Group):
                    break
                self.ctes[name] = []
                self.ctes[name] = self.read(items[scan])
                at = scan + 1
                if at < len(items) and op(items[at]) == ",":
                    at += 1
                    continue
                if at < len(items) and word(items[at]) == "SELECT" or at < len(items) and isinstance(items[at], Group):
                    break
                if at < len(items) and not isinstance(items[at], Group) and at + 1 < len(items) and word(items[at + 1]) == "AS":
                    continue  # a comma that stood inside a Jinja block
                break
        result, part = [], []
        for item in [*items[at:], None]:
            if item is None or word(item) in ("UNION", "INTERSECT", "EXCEPT", "MINUS"):
                if part:
                    result += self.one(part)
                part = []
            elif not (word(item) in ("ALL", "DISTINCT") and not part):
                part.append(item)
        return result

    def one(self, items):
        if len(items) == 1 and isinstance(items[0], Group):
            return self.read(items[0])
        select = Select(items)
        self.selects.append(select)
        for item in items:
            self.inside(item)
        return [select]

    def inside(self, item):
        """Subqueries, wherever they stand in an expression."""
        if not isinstance(item, Group):
            return
        first = next((i for i in item if not isinstance(i, Group)), None)
        if first is not None and word(first) in ("SELECT", "WITH") and item[0] is first:
            self.read(item)
        else:
            for part in item:
                self.inside(part)


def walk_items(items):
    """Every (list, index) below and including `items`."""
    for index, item in enumerate(items):
        yield items, index
        if isinstance(item, Group):
            yield from walk_items(item)


def is_subquery(item):
    return isinstance(item, Group) and bool(item) and word(item[0]) in ("SELECT", "WITH")
