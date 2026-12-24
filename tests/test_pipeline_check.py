"""Tests for plugins/apei-data/skills/pipeline-check. Airflow, Dagster, Prefect, and dbt are not installed and not needed."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notebook_check import load
from test_scripts import TempCase, call_main, write

tool = load("pipeline-check", "check_pipelines.py")
shape = sys.modules["sql_shape"]

DAG = """import pendulum
import requests
from datetime import datetime, timedelta
from airflow import DAG
from airflow.decorators import task
from airflow.models import Variable
from airflow.operators.python import PythonOperator
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

"""
GOOD = "with DAG('a', schedule='@daily', start_date=pendulum.datetime(2025, 1, 1), catchup=False, default_args={'retries': 2}) as dag:\n"


class PipelineCase(TempCase):
    def check(self, files, *args, path=""):
        write(self.root, files)
        code, self.output = call_main(tool, self.root / path, "--format", "json", *args)
        self.findings = json.loads(self.output)["findings"]
        return code, {(f["severity"], f["rule"]) for f in self.findings}

    def line(self, rule):
        return next(f["line"] for f in self.findings if f["rule"] == rule)


class Airflow(PipelineCase):
    def rules(self, body, top=DAG):
        return self.check({"dags/my é dag.py": top + body})[1]

    def test_good_dag(self):
        body = GOOD + "    @task\n    def load(data_interval_start=None):\n        started = datetime.now()\n        rows = requests.get('https://x.org', params={'day': data_interval_start}).json()\n        print(datetime.now() - started, rows, Variable.get('a'))\n    load()\n"
        self.assertEqual(self.check({"dags/a.py": DAG + body}), (0, set()))

    def test_calls_while_parsing(self):
        self.assertEqual(self.rules("tables = requests.get('https://x.org').json()\n" + GOOD + "    pass\n"), {("HIGH", "call-while-parsing")})
        self.assertEqual(self.rules("def tables():\n    return requests.get('https://x.org').json()\n" + GOOD + "    for t in tables():\n        pass\n"), {("HIGH", "call-while-parsing")})
        self.assertIn("called on line", self.findings[0]["message"])
        self.assertEqual(self.rules(GOOD + "    key = Variable.get('key')\n"), {("MEDIUM", "variable-while-parsing")})
        self.assertEqual(self.rules("hook = PostgresHook('db')\nrows = hook.get_records('select 1')\n" + GOOD + "    pass\n"), {("HIGH", "call-while-parsing")})
        self.assertEqual(self.rules("def later():\n    return requests.get('https://x.org')\n" + GOOD + "    PythonOperator(task_id='x', python_callable=later)\nif __name__ == '__main__':\n    print(requests.get('https://x.org'))\n"), set())

    def test_start_date(self):
        make = lambda start, schedule="'@daily'": f"dag = DAG('a', schedule={schedule}, start_date={start}, catchup=False, default_args={{'retries': 1}})\n"
        self.assertEqual(self.rules(make("datetime.now()")), {("HIGH", "moving-start-date")})
        self.assertEqual(self.rules("begin = datetime.utcnow() - timedelta(days=1)\n" + make("begin")), {("MEDIUM", "moving-start-date")})
        self.assertEqual(self.rules(make("days_ago(2)")), {("MEDIUM", "moving-start-date")})
        self.assertEqual(self.rules(make("datetime.now()", "None")), set())
        self.assertEqual(self.rules(make("datetime(2025, 1, 1)")), set())

    def test_habits_are_said_once(self):
        dag = DAG + "dag = DAG('{}', schedule='@daily', start_date=datetime(2025, 1, 1))\n"
        self.assertEqual(self.check({"dags/a.py": dag.format("a"), "dags/b.py": dag.format("b")})[1], {("LOW", "catchup-not-decided"), ("LOW", "no-retries")})
        self.assertEqual(len(self.findings), 2)

    def test_habits_that_are_fine(self):
        self.assertEqual(self.rules("dag = DAG('a', schedule=None, default_args=dict(retries=1))\n"), set())

    def test_now_in_task(self):
        wrap = lambda line: GOOD + f"    @task\n    def load():\n        {line}\n    load()\n"
        self.assertEqual(self.rules(wrap("path = f\"s3://b/{datetime.now().strftime('%Y-%m-%d')}/x\"")), {("MEDIUM", "now-in-task")})
        self.assertEqual(self.rules(wrap("since = datetime.utcnow() - timedelta(days=1)")), {("MEDIUM", "now-in-task")})
        self.assertEqual(self.rules(wrap("loaded_at = datetime.now().isoformat()")), set())
        self.assertEqual(self.rules(wrap("print(datetime.now().isoformat())")), set())

    def test_sql_in_operators(self):
        sql = lambda text: GOOD + f"    SQLExecuteQueryOperator(task_id='x', sql='''{text} ''')\n"
        self.assertEqual(self.rules(sql("select * from a where day = current_date")), {("MEDIUM", "now-in-task")})
        self.assertEqual(self.rules(sql("select *, now() as loaded_at from a where day = '{{ ds }}'")), set())
        self.assertEqual(self.rules(sql("insert into a select * from b where day = '{{ ds }}'")), {("MEDIUM", "append-on-rerun")})
        for again in ("delete from a where day = '{{ ds }}'; insert into a select 1", "insert into a select 1 on conflict (id) do nothing", "merge into a using b on a.id = b.id when not matched then insert values (1)"):
            self.assertEqual(self.rules(sql(again)), set(), again)

    def test_append(self):
        wrap = lambda line: GOOD + f"    @task\n    def load(df):\n        {line}\n    load()\n"
        self.assertEqual(self.rules(wrap("df.to_sql('t', con, if_exists='append')")), {("MEDIUM", "append-on-rerun")})
        self.assertEqual(self.rules(wrap("df.write.mode('append').saveAsTable('t')")), {("MEDIUM", "append-on-rerun")})
        self.assertEqual(self.rules(wrap("df.to_sql('t', con, if_exists='replace')")), set())
        self.assertEqual(self.rules(wrap("con.execute('delete from t where day = 1'); df.to_sql('t', con, if_exists='append')")), set())

    def test_hidden_failure(self):
        wrap = lambda handler: GOOD + f"    @task\n    def load():\n        try:\n            rows = fetch()\n            store(rows)\n        except Exception as error:\n            {handler}\n    load()\n"
        self.assertEqual(self.rules(wrap("print(error)")), {("MEDIUM", "hidden-failure")})
        self.assertEqual(self.rules(wrap("print(error); raise")), set())
        self.assertEqual(self.rules(wrap("raise AirflowFailException(error)")), set())

    def test_same_id(self):
        dag = DAG + GOOD + "    pass\n"
        self.assertEqual(self.check({"dags/a.py": dag, "dags/sub/b.py": dag})[1], {("MEDIUM", "same-dag-id")})

    def test_same_id_in_two_projects(self):
        dag = DAG + GOOD + "    pass\n"
        self.assertEqual(self.check({"one/dags/a.py": dag, "two/dags/b.py": dag})[1], set())

    def test_other_tools(self):
        dagster = "from dagster import asset\nfrom datetime import datetime\n@asset{}\ndef sales():\n    return read(datetime.now().strftime('%Y'))\n"
        self.assertEqual(self.check({"a.py": dagster.format("(partitions_def=daily)")})[1], {("MEDIUM", "now-in-task")})
        self.assertEqual(self.check({"a.py": dagster.format("")}), (0, set()))
        self.assertEqual(self.check({"a.py": "import requests\nfrom prefect import flow, task\nx = requests.get('https://x.org')\n@task\ndef a():\n    pass\n"})[1], {("HIGH", "call-while-parsing")})

    def test_allow_and_base(self):
        write(self.root, {"dags/a.py": DAG + GOOD + "    key = Variable.get('key')\n"})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        text = DAG + GOOD + "    key = 'key'\n    other = Variable.get('other')\n"
        self.assertEqual(self.check({"dags/a.py": text}, "--base", "main")[1], {("MEDIUM", "variable-while-parsing")})
        self.assertEqual(len(self.findings), 1)
        self.assertEqual(self.check({"dags/a.py": text.replace("('other')", "('other')  # apei-allow: cached for ten minutes")}, "--base", "main"), (0, set()))
        self.assertEqual(self.check({}, "--base", "nowhere")[0], 2)


class Dbt(PipelineCase):
    def project(self, files, *args, settings="", models=""):
        base = {"dbt_project.yml": "name: shop\nmodel-paths: [models]\n" + settings, "models/schema.yml": "models:\n  - name: orders\n    columns:\n      - name: order_id\n        data_tests: [unique, not_null]\n"
                "  - name: items\n    columns:\n      - name: item_id\n        data_tests: [unique, not_null]\n      - name: order_id\n        data_tests:\n          - not_null\n          - relationships:\n              arguments:\n                to: ref('orders')\n                field: order_id\n" + models,
                "models/orders.sql": "select order_id, amount from {{ source('raw', 'orders') }}\n", "models/items.sql": "select item_id, order_id from {{ source('raw', 'items') }}\n"}
        return self.check({**base, **files}, *args)[1]

    def test_clean_project(self):
        self.assertEqual(self.project({"seeds/countries.csv": "a\n1\n"}), set())

    def test_tables_that_are_written_out(self):
        found = self.project({"models/x.sql": "with totals as (select 1 as a)\nselect *\nfrom analytics.orders o\njoin totals on true\nleft join raw_data.payments p on p.id = o.id\n"})
        self.assertLessEqual({("HIGH", "table-instead-of-ref"), ("MEDIUM", "table-instead-of-source")}, found)
        self.assertEqual(self.line("table-instead-of-ref"), 3)
        quiet = "with orders as (select * from {{ ref('orders') }}), t as (select extract(day from orders.day) as d, x is distinct from y as z from orders, orders.lines as line, unnest(orders.tags))\nselect * from t join {{ target.schema }}.other on true join lateral flatten(input => t.d) f on true\n"
        self.assertNotIn("table-instead", str(self.project({"models/x.sql": quiet})))

    def test_incremental(self):
        config = "{{{{ config(materialized='incremental'{}) }}}}\nselect 1 as id from {{{{ ref('orders') }}}}\n{}"
        where = "{% if is_incremental() %} where day >= (select max(day) from {{ this }}) {% endif %}\n"
        for extra, rest, wanted in (("", "", {("HIGH", "incremental-doubles")}), ("", where, {("MEDIUM", "incremental-without-key")}), (", unique_key='id'", where, set()), (", unique_key='id'", "", {("LOW", "incremental-reads-all")}),
                                    (", incremental_strategy='insert_overwrite'", "", set()), (", incremental_strategy='append'", where, set()), (", incremental_strategy='append'", "", {("MEDIUM", "incremental-doubles")}), ("", "{{ my_filter('day') }}\n", set())):
            self.assertEqual(self.project({"models/x.sql": config.format(extra, rest)}) - {("LOW", "no-key-test")}, wanted, (extra, rest))
        self.assertEqual(self.project({"models/big/large.sql": "select 1 as id from {{ ref('orders') }}\n", "models/x.sql": "select 1 as a"}, settings="models:\n  shop:\n    big:\n      +materialized: incremental\n") - {("LOW", "no-key-test")}, {("HIGH", "incremental-doubles")})

    def test_key_tests(self):
        self.assertEqual(self.project({"models/marts/fct_sales.sql": "select 1 as id from {{ ref('orders') }}"}), {("MEDIUM", "no-key-test")})
        self.assertEqual(self.project({"models/marts/fct_sales.sql": "select 1 as id from {{ ref('orders') }}"}, models="  - name: fct_sales\n    data_tests:\n      - dbt_utils.unique_combination_of_columns:\n          arguments:\n            combination_of_columns: [a, b]\n"), set())
        self.assertEqual(self.project({"models/marts/fct_sales.sql": "select 1 as id from {{ ref('orders') }}"}, models="  - name: fct_sales\n    columns:\n      - name: id\n        tests: [unique]\n"), {("LOW", "key-may-be-null")})

    def test_star_and_freshness(self):
        found = self.project({"models/marts/dim_a.sql": "select * from {{ ref('orders') }}", "models/src.yml": "sources:\n  - name: raw\n    tables:\n      - name: orders\n      - name: items\n        config:\n          freshness: {warn_after: {count: 1, period: day}}\n"},
                             models="  - name: dim_a\n    columns:\n      - name: id\n        tests: [unique, not_null]\n")
        self.assertEqual(found, {("LOW", "star-in-final-model"), ("LOW", "source-without-freshness")})
        self.assertIn("1 of 2 source tables", " ".join(f["message"] for f in self.findings))

    def test_sum_after_a_join(self):
        model = "select {}\nfrom {{{{ ref('orders') }}}} as o\nleft join {{{{ ref('items') }}}} as i on o.order_id = i.order_id\ngroup by 1\n"
        self.assertIn(("HIGH", "sum-counts-twice"), self.project({"models/x.sql": model.format("o.order_id, sum(o.amount) as total")}))
        for quiet in ("o.order_id, count(i.item_id) as n", "o.order_id, max(o.amount) as total", "o.order_id, sum(i.price) as total"):
            self.assertNotIn(("HIGH", "sum-counts-twice"), self.project({"models/x.sql": model.format(quiet)}), quiet)
        through = "with o as (select * from {{ ref('orders') }}), i as (select order_id, count(*) as n from {{ ref('items') }} group by 1)\nselect sum(o.amount) from o join i on o.order_id = i.order_id"
        self.assertNotIn(("HIGH", "sum-counts-twice"), self.project({"models/x.sql": through}))

    def test_one_file(self):
        write(self.root, {"dbt_project.yml": "name: shop\n", "models/a.sql": "select 1 as a", "models/b.sql": "select * from prod.a"})
        code, output = call_main(tool, self.root / "models" / "b.sql")
        self.assertEqual(code, 1)
        self.assertIn("table-instead-of-ref", output)
        self.assertNotIn("models/a.sql", output)

    def test_a_file_that_is_no_model(self):
        """An analysis is read as SQL, with the tests of the project. What was not read is not counted."""
        query = "select o.order_id, sum(o.amount) from {{ ref('orders') }} o left join {{ ref('items') }} i on o.order_id = i.order_id where i.state = 'paid' group by 1\n"
        self.project({"analyses/é q.sql": query, "macros/m.sql": "{% macro m() %} trim(x) {% endmacro %}\n", "models/odd.sql": "{{ build_it('a') }}\n", "models/off.sql": "{{ config(enabled=false) }}\nselect 1 as a\n"})
        code, found = self.check({}, path="analyses/é q.sql")
        self.assertEqual((code, found), (1, {("MEDIUM", "left-join-undone"), ("HIGH", "sum-counts-twice")}))
        self.assertIn('"checked": 1', self.output)
        for name in ("macros/m.sql", "models/odd.sql", "models/off.sql"):
            code, found = self.check({}, path=name)
            self.assertEqual((code, found - {("LOW", "no-key-test")}), (2, set()), name)
            self.assertIn('"checked": 0', self.output)

    def test_broken_sql_is_not_counted(self):
        self.project({"models/broken.sql": "select 'open"})
        result = json.loads(self.output)
        self.assertEqual((result["checked"], [s["path"] for s in result["not_checked"]]), (2, ["models/broken.sql"]))

    def test_loose_sql_is_named(self):
        self.check({"dags/a.py": DAG + GOOD + "    pass\n", "sql/report.sql": "select 1 as a"})
        self.assertIn("1 SQL file outside of a dbt project was not read, such as sql/report.sql", self.output)


class Sql(PipelineCase):
    def rules(self, text, *args):
        return self.check({"query é.sql": text}, *args, path="query é.sql")[1]

    def test_not_in(self):
        self.assertEqual(self.rules("select * from a where id not in (select customer_id from b where day > 1)"), {("MEDIUM", "not-in-with-null")})
        for quiet in ("select * from a where id not in (select customer_id from b where customer_id is not null)", "select * from a where id not in (1, 2)", "select * from a where id in (select customer_id from b)", "select * from a where id not in (select coalesce(x, 0) from b)"):
            self.assertEqual(self.rules(quiet), set(), quiet)

    def test_between(self):
        self.assertEqual(self.rules("select * from a where created_at between '2025-01-01' and '2025-01-31'"), {("MEDIUM", "between-on-time")})
        for quiet in ("select * from a where created_at between '2025-01-01' and '2025-01-31 23:59:59'", "select * from a where day between '2025-01-01' and '2025-01-31'", "select * from a where n between 1 and 2"):
            self.assertEqual(self.rules(quiet), set(), quiet)

    def test_left_join(self):
        self.assertEqual(self.rules("select * from a left join b on a.id = b.id where a.x = 1 and b.state = 'paid'"), {("MEDIUM", "left-join-undone")})
        for quiet in ("select * from a left join b on a.id = b.id and b.state = 'paid' where a.x = 1", "select * from a left join b on a.id = b.id where b.id is null", "select * from a left join b on a.id = b.id where b.state = 'paid' or b.id is null",
                      "select * from a join b on a.id = b.id where b.state = 'paid'", "select * from a left join b on a.id = b.id where coalesce(b.state, 'paid') = 'paid'", "select * from (select * from b where b.x = 1) c left join b on b.id = c.id"):
            self.assertEqual(self.rules(quiet), set(), quiet)

    def test_division(self):
        share = "select sum(case when paid then 1 else 0 end) / count(*) from a"
        self.assertEqual(self.rules(share), {("LOW", "whole-number-division")})
        self.assertEqual(self.rules(share, "--dialect", "postgres"), {("HIGH", "whole-number-division")})
        self.assertEqual(self.rules(share, "--dialect", "bigquery"), set())
        self.assertEqual(self.rules("select count(a) / nullif(count(*), 0) from a", "--dialect", "redshift"), {("HIGH", "whole-number-division")})
        for quiet in ("select 1.0 * count(a) / count(*) from a", "select sum(amount) / count(*) from a", "select count(a)::float / count(*) from a", "select sum(case when paid then 1.0 else 0 end) / count(*) from a"):
            self.assertEqual(self.rules(quiet, "--dialect", "postgres"), set(), quiet)

    def test_base_for_one_file(self):
        text = "select * from a left join b on a.id = b.id where b.state = 'paid'\n"
        self.git("init", "-q", "-b", "main")
        write(self.root, {"q.sql": text})
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.assertEqual(self.check({"q.sql": text + "and a.x = 1\n"}, "--base", "main", path="q.sql"), (0, set()))
        self.assertEqual(self.check({"q.sql": "\n" + text.replace("paid", "open")}, "--base", "main", path="q.sql")[1], {("MEDIUM", "left-join-undone")})

    def test_not_checked(self):
        self.assertEqual(self.check({"a.sql": "select 'open"}, path="a.sql")[0], 2)
        self.assertEqual(self.check({"a.sql": "update a set b = 1"}, path="a.sql")[0], 2)
        self.assertEqual(call_main(tool, self.root / "missing.sql")[0], 2)
        self.assertEqual(self.check({"b.py": "x = 1\n"}, path="b.py")[0], 2)

    def test_nothing_to_check(self):
        self.assertEqual(self.check({"a.txt": "x"})[0], 2)


class Jinja(unittest.TestCase):
    def test_lines_and_names_stay(self):
        text = "{{ config(\n  materialized='table',\n  post_hook=\"{{ grant('a') }}\"\n) }}\n{# from x.y #}\nselect *\nfrom {{ ref('shop', 'orders') }}\n"
        sql, config = shape.plain_sql(text)
        self.assertEqual(sql.count("\n"), text.count("\n"))
        self.assertIn("from __ref__orders", sql)
        self.assertEqual(config["materialized"], "table")

    def test_structure(self):
        query = shape.Query("with a as (select 1), b as (select * from a union all select * from c) select b.x from b left join (select 2) as d using (x) where x in (select y from e)")
        self.assertEqual(set(query.ctes), {"a", "b"})
        self.assertEqual(len(query.ctes["b"]), 2)
        self.assertEqual([(t.name, t.alias, t.join) for t in query.final[0].tables], [("b", "b", "from"), ("", "d", "left")])
        self.assertEqual(len(query.selects), 6)


if __name__ == "__main__":
    unittest.main()
