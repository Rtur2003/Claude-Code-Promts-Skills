"""Tests for plugins/apei-data/skills/notebook-check. Notebooks are built here at run time."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import ROOT, TempCase, call_main, write


def load(skill, script):
    folder = ROOT / "plugins" / "apei-data" / "skills" / skill / "scripts"
    shared = {"apei_report", "apei_yaml", "sqlread", "notebook_cells"}
    for name in {p.stem for p in folder.glob("*.py")} - shared:
        sys.modules.pop(name, None)
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location(f"{skill.replace('-', '_')}_{script[:-3]}", folder / script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(folder))
    return module


tool = load("notebook-check", "check_notebooks.py")
KEY = "AKIA" + "Q3E7RT5YB2WK9XMP"


def code(source, count=None, outputs=(), **metadata):
    return {"cell_type": "code", "execution_count": count, "metadata": metadata, "outputs": list(outputs), "source": source.splitlines(keepends=True)}


def text(value):
    return {"output_type": "stream", "name": "stdout", "text": [value]}


def error(name):
    return {"output_type": "error", "ename": name, "evalue": "", "traceback": []}


def book(*cells, **metadata):
    cells = [{"cell_type": "markdown", "metadata": {}, "source": ["# Title"]}, *cells]
    return json.dumps({"cells": cells, "metadata": {"language_info": {"name": "python"}, **metadata}, "nbformat": 4, "nbformat_minor": 5}, indent=1)


class NotebookCase(TempCase):
    def check(self, content, *args, name="notes é 1.ipynb"):
        write(self.root, {name: content})
        code_, output = call_main(tool, self.root / name, "--format", "json", *args)
        self.output, self.findings = output, json.loads(output)["findings"]
        return code_, {(f["severity"], f["rule"]) for f in self.findings}

    def rules(self, *cells, **metadata):
        return {r for _, r in self.check(book(*cells, **metadata))[1]}


class Order(NotebookCase):
    def test_clean_notebook(self):
        self.assertEqual(self.check(book(code("import math", 1), code("x = math.pi", 2), code("print(x)", 3, [text("3.14")]))), (0, set()))

    def test_numbers_that_go_down(self):
        self.assertEqual(self.check(book(code("a = 1", 5), code("b = 2", 3)))[1], {("MEDIUM", "out-of-order")})
        self.assertEqual(self.check(book(code("a = 1", 1), code("b = 2", 4)))[1], {("LOW", "not-a-fresh-run")})

    def test_cell_that_never_ran(self):
        self.assertIn("never-ran", self.rules(code("a = 1", 1), code("b = 2"), code("c = 3", 2)))
        self.assertNotIn("never-ran", self.rules(code("a = 1", 1), code("# later"), code("c = 3", 2), code("draft = 4")))
        self.assertEqual(self.rules(code("a = 1"), code("b = a")), set())  # outputs were stripped on purpose

    def test_output_from_another_order(self):
        cells = [code("df = 1", 1), code("print(df)", 5, [text("2")]), code("df = df + 1", 4)]
        self.assertIn(("HIGH", "output-from-other-order"), self.check(book(*cells))[1])
        self.assertIn("cell 4", self.findings[0]["message"])
        same = [code("import json", 1), code("print(json)", 5, [text("2")]), code("import json", 4)]
        self.assertNotIn("output-from-other-order", self.rules(*same))

    def test_output_older_than_its_input(self):
        self.assertIn("older-than-its-input", self.rules(code("limit = 10", 9), code("print(limit)", 3, [text("5")])))
        self.assertNotIn("older-than-its-input", self.rules(code("import os", 9), code("print(os.sep)", 3, [text("/")])))


class Names(NotebookCase):
    def test_a_result_that_inherits_an_old_value(self):
        """`rate` was changed and run again, the cell between was not, and the print shows the old total."""
        old = {"older-than-its-input"}
        self.assertLessEqual(old, self.rules(code("rate = 0.2", 7), code("total = 100 * rate", 2), code("print(total)", 3, [text("20")])))
        self.assertNotIn("older-than-its-input", self.rules(code("rate = 0.2", 7), code("total = 100 * rate", 8), code("print(total)", 9, [text("20")])))
        self.assertNotIn("older-than-its-input", self.rules(code("rate = 0.2", 7), code("total = 100 * rate", 2), code("print('a')", 3, [text("a")])))
        self.assertNotIn("older-than-its-input", self.rules(code("def f():\n    return 1", 7), code("g = f", 2), code("x = 3", 3), code("print(x)", 4, [text("3")])))

    def test_a_change_in_place_further_down(self):
        other = "output-from-other-order"
        make = code("import pandas as pd\ndf = pd.DataFrame({'a': [1]})", 1)
        for change in ("df['b'] = 2", "df.loc[0, 'a'] = 5", "df.drop(columns='a', inplace=True)", "del df['a']", "if df.size:\n    df.columns = ['z']"):
            self.assertIn(other, self.rules(make, code("print(df)", 5, [text("a")]), code(change, 4)), change)
        for quiet in ("print(df['a'])", "def f(df):\n    df['b'] = 1", "other = df.copy()\nother['b'] = 1", "df.drop(columns='a', inplace=False)"):
            self.assertNotIn(other, self.rules(make, code("print(df)", 5, [text("a")]), code(quiet, 4)), quiet)
        self.assertNotIn(other, self.rules(make, code("df['b'] = 2", 2), code("print(df)", 3, [text("a")])))

    def test_shell_words_without_a_mark(self):
        self.assertEqual(self.rules(code("pwd", 1, [text("/x")]), code("ls -la", 2, [text("a")]), code("ls", 3, [text("a")])), set())
        self.assertIn("lost-definition", self.rules(code("la - ls", 1, [text("1")])))
        self.assertNotIn("lost-definition", self.rules(code("%memit total = sum(range(9))\nprint(total)", 1, [text("36")])))

    def test_keys_outside_of_python(self):
        key = "ghp_" + "a8Kd92LmQz7Xc4Vb1Nq5Wt0Ey3Ru6Io8Pa2S"
        for cell in ({"cell_type": "markdown", "metadata": {}, "source": "use " + key}, code(f"%%bash\ncurl -H 'Authorization: {key}' x.org", 1), code(f"# old: {key}\nx = 1", 1)):
            self.assertIn("secret-in-code", self.rules(cell))
            self.assertNotIn(key[4:20], self.output)
        self.assertEqual(self.rules({"cell_type": "markdown", "metadata": {}, "source": "use ghp_" + "x" * 36}), set())
        self.assertIn("environment-in-output", self.rules(code("import os\nprint(os.environ)", 1, [text("environ({'HOME': '/x', 'PATH': '/bin'})")])))
        self.assertNotIn("environment-in-output", self.rules(code("print(1)", 1, [text("set PATH and HOME first")])))

    def test_outputs_without_numbers(self):
        self.rules(code("x = 1"), code("print(x)", None, [text("2")]))
        self.assertIn("outputs without run numbers", self.output)

    def test_r_notebook_edited_in_vs_code(self):
        cell = {**code("palette <- c(A = 'red')", 1), "metadata": {"vscode": {"languageId": "python"}}}
        self.assertEqual(self.rules(cell, kernelspec={"name": "ir"}, language_info={"name": "R"}), set())

    def test_lost_definition(self):
        code_, found = self.check(book(code("print(df.shape)", 4, [text("(3, 2)")])))
        self.assertEqual(code_, 1)
        self.assertIn(("HIGH", "lost-definition"), found)
        self.assertIn(("MEDIUM", "undefined-name"), self.check(book(code("print(df.shape)")))[1])
        self.assertIn("lost-definition", self.rules(code("df = df.dropna()", 4)))

    def test_used_before_defined(self):
        self.assertIn(("HIGH", "used-before-defined"), self.check(book(code("print(total)", 2), code("total = 1", 1)))[1])

    def test_a_branch_that_did_not_run_proves_nothing(self):
        found = self.check(book(code("try:\n    x = 1\nexcept HTTPError:\n    pass", 1)))[1]
        self.assertEqual(found, {("MEDIUM", "undefined-name")})

    def test_names_that_come_from_elsewhere(self):
        for source in ("from math import *", "%run helpers.py", "%pylab inline", "globals()['x'] = 1", "exec(open('a.py').read())"):
            self.assertEqual(self.rules(code(source, 1), code("print(sin(x))", 2)), set(), source)

    def test_scopes(self):
        source = ("import os\ndef area(r, *rest, unit='cm', **more):\n    half = r / 2\n    return [half * k for k in range(3)], more, rest, unit, later()\n"
                  "class Box:\n    side = 2\n    double = side * 2\n    def grow(self):\n        return self.side, __class__\n"
                  "values = {name: n for name, n in zip('ab', range(2)) if n}\nwith open(os.devnull) as handle:\n    first, *others = [1, 2]\n"
                  "if (size := len(others)) > 1:\n    print(size, display(handle), _)\nmatch first:\n    case [head, *tail]:\n        print(head, tail)\n"
                  "for i in range(3):\n    if i:\n        print(before)\n    before = i\n")
        self.assertEqual(self.rules(code(source, 1), code("def later():\n    return 1", 2)), set())
        self.assertIn("undefined-name", self.rules(code("def f():\n    return missing_thing", 1)))

    def test_ipython_syntax(self):
        cells = [code("%load_ext autoreload\n!pip install pandas==2.3.0\nfiles = !ls\nprint(files)", 1), code("%%time\nimport json", 2), code("%time total = 3", 3), code("%%bigquery frame --params $total\nselect 1", 4),
                 code("print(frame, total, json)\njson?\n?total", 5), code("%%bash\nif [ -f x ]; then echo $HOME; fi", 6), code("text = '''\n%not a magic\n!nor this\n'''\nprint(text)", 7), code("pip install pandas==2.3.0", 8), code("  print(1)\n  print(2)", 9),
                 code("import numpy as np\n%timeit np.sum(np.arange(10),\n     axis=0)", 10), code("%%cython\ndef fast(int n):\n    return n", 11), code("fast(3)\nawait_result = 1", 12)]
        self.assertEqual(self.rules(*cells), set())

    def test_code_that_does_not_parse(self):
        self.assertIn(("MEDIUM", "does-not-parse"), self.check(book(code("x = foo(1,\ny = 2")))[1])
        self.assertIn("python-2", self.rules(code("print 'hello'")))
        self.assertEqual(self.rules(code("library(dplyr)\nx <- 1"), language_info={"name": "R"}), set())


class Outputs(NotebookCase):
    def test_errors(self):
        self.assertIn(("MEDIUM", "error-in-output"), self.check(book(code("1 / 0", 1, [error("ZeroDivisionError")])))[1])
        self.assertIn(("LOW", "error-in-output"), self.check(book(code("x = 1", 1, [error("KeyboardInterrupt")])))[1])
        self.assertEqual(self.rules(code("1 / 0", 1, [error("ZeroDivisionError")], tags=["raises-exception"])), set())

    def test_secrets_are_never_printed(self):
        write(self.root, {"a.ipynb": book(code("x = 1", 1, [text(f"key {KEY}")]), code(f"token = '{KEY}'", 2))})
        code_, output = call_main(tool, self.root)
        self.assertEqual(code_, 1)
        self.assertIn("secret-in-output", output)
        self.assertIn("secret-in-code", output)
        self.assertNotIn(KEY, output)
        self.assertNotIn(KEY[4:], output)

    def test_no_secret(self):
        link = "https://files.example.com/a?X-Amz-Credential=" + KEY + "/2026"
        for value in ("AKIA" + "IOSFODNN7EXAMPLE", link, "postgres://user:password@localhost/db", "sk-" + "learn-is-a-library-with-long-names"):
            self.assertEqual(self.rules(code("x = 1", 1, [text(value)])), set(), value)
        self.assertIn("secret-in-output", self.rules(code("x = 1", 1, [text("postgres://app:9kQz7vRt2w" + "@db.shop-prod.net/x")])))

    def test_personal_data(self):
        people = "\n".join(f"{n}.meyer@posteo.de" for n in ("ada", "bo", "cem", "dan"))
        code_, found = self.check(book(code("x = 1", 1, [{"output_type": "execute_result", "data": {"text/html": [people]}, "metadata": {}, "execution_count": 1}])))
        self.assertIn(("MEDIUM", "personal-data-in-output"), found)
        self.assertNotIn("posteo", json.dumps(self.findings))
        self.assertEqual(self.rules(code("x = 1", 1, [text("info@posteo.de a@example.com x@y.png 4111-22")])), set())
        self.assertIn("payment card number", self.message(code("x = 1", 1, [text("credit_card 4539 1488 0343 6467")])))
        self.assertIn("IBAN", self.message(code("x = 1", 1, [text("DE89 3704 0044 0532 0130 00")])))
        self.assertEqual(self.rules(code("x = 1", 1, [text("credit_card 4539 1488 0343 6468 4242 4242 4242 4242, DE89 3704 0044 0532 0130 01")])), set())

    def message(self, *cells):
        self.check(book(*cells))
        return " ".join(f["message"] for f in self.findings)

    def test_size_and_home_path(self):
        self.assertIn("large-output", self.rules(code("x = 1", 1, [text("0123456789" * 150_000)])))
        self.assertIn("home-path-in-output", self.rules(code("x = 1", 1, [text("/Users/jdoe/env/lib/python3.12/site.py: warning")])))
        self.assertEqual(self.rules(code("x = 1", 1, [text("/home/jovyan/work/a.py /Users/username/a.py")])), set())


class Code(NotebookCase):
    def test_paths(self):
        self.assertIn(("MEDIUM", "path-of-one-machine"), self.check(book(code("p = '/Users/jdoe/data/a.csv'")))[1])
        self.assertIn("path-of-one-machine", self.rules(code(r"p = r'D:\data\a.csv'")))
        self.assertNotIn("jdoe", json.dumps(self.findings))
        self.assertEqual(self.rules(code("p = '/content/a.csv'\nq = '/home/<user>/x/'\nr = 'data/a.csv'\ns = 'https://x.org/home/a/b'")), set())

    def test_installs(self):
        self.assertIn("install-without-version", self.rules(code("!pip install pandas numpy==2.0")))
        self.assertIn("`pandas`", self.findings[0]["message"])
        self.assertNotIn("numpy", self.findings[0]["message"])
        self.assertEqual(self.rules(code("%pip install -q pandas==2.3 -r requirements.txt git+https://github.com/a/b 'x>=1'\n!pip install --upgrade pip")), set())

    def test_seed(self):
        self.assertIn(("LOW", "no-seed"), self.check(book(code("import numpy as np\nx = np.random.normal(size=3)")))[1])
        for source in ("import numpy as np\nnp.random.seed(1)\nx = np.random.normal(size=3)", "import numpy as np\nrng = np.random.default_rng(0)\nx = rng.normal()", "import random\nr = random.Random(3)"):
            self.assertEqual(self.rules(code(source)), set())


class Metadata(NotebookCase):
    def test_kernel(self):
        self.assertIn("kernel-mismatch", self.rules(code("x = 1"), kernelspec={"name": "ir", "language": "R"}))
        self.assertIn("private-kernel", self.rules(code("x = 1"), kernelspec={"name": "my-thesis", "language": "python"}))
        self.assertEqual(self.rules(code("x = 1"), kernelspec={"name": "python3", "language": "python"}), set())

    def test_widgets(self):
        self.assertIn("broken-widget-state", self.rules(code("x = 1"), widgets={"application/vnd.jupyter.widget-state+json": {"abc": {}}}))
        self.assertEqual(self.rules(code("x = 1"), widgets={"application/vnd.jupyter.widget-state+json": {"state": {}, "version_major": 2}}), set())


class Files(NotebookCase):
    def test_broken_files(self):
        self.assertEqual(self.check('{"cells": [')[1], {("HIGH", "not-json")})
        sides = "<" * 7 + " ours\n1\n" + "=" * 7 + "\n2\n" + ">" * 7 + " theirs\n"
        self.assertEqual(self.check('{"cells": [\n' + sides + "]}")[1], {("HIGH", "conflict-in-notebook")})
        self.assertEqual(self.check('{"a": 1}')[0], 2)
        self.assertEqual(call_main(tool, self.root / "missing.ipynb")[0], 2)
        (self.root / "bin.ipynb").write_bytes(b"\0\1\2")
        self.assertEqual(call_main(tool, self.root / "bin.ipynb")[0], 2)

    def test_nothing_to_check(self):
        write(self.root, {"a.py": "x = 1\n"})
        self.assertEqual(call_main(tool, self.root)[0], 2)

    def test_old_format(self):
        old = {"nbformat": 3, "nbformat_minor": 0, "metadata": {}, "worksheets": [{"cells": [{"cell_type": "code", "language": "python", "input": ["x = lost\n"], "prompt_number": 3, "outputs": [], "metadata": {}}]}]}
        self.assertIn(("HIGH", "lost-definition"), self.check(json.dumps(old))[1])

    def test_line_numbers(self):
        content = book(code("import os\nprint(os.sep)\nprint(gone)", 1))
        self.check(content)
        self.assertIn("gone", content.split("\n")[self.findings[0]["line"] - 1])

    def test_script_notebooks(self):
        self.assertEqual(self.check("# %%\nimport os\n# %% [markdown]\n# text\n# %%\nprint(os.sep, spark)\n", name="a.py")[1], set())
        self.assertEqual(self.check("# %%\nx = 1\n# %%\nprint(y)\n", name="a.py")[1], {("MEDIUM", "undefined-name")})
        databricks = "# Databricks notebook source\n# MAGIC %md\n# MAGIC # Title\n\n# COMMAND ----------\n\n# MAGIC %sql\n# MAGIC select 1\n\n# COMMAND ----------\n\ndf = spark.table('a')\ndisplay(df)\n"
        self.assertEqual(self.check(databricks, name="b.py"), (0, set()))

    def test_allow_comment(self):
        found = self.check(book(code("p = '/Users/jdoe/data/a.csv'  # apei-allow: record of the first run")))
        self.assertEqual(found, (0, set()))

    def test_base(self):
        write(self.root, {"a.ipynb": book(code("print(gone)", 1), code("x = 1", 2))})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        code_, output = call_main(tool, self.root, "--base", "main")
        self.assertEqual(code_, 0)
        self.assertIn("nothing in this change concerns this check", output)
        write(self.root, {"a.ipynb": book(code("print(gone)", 1), code("x = 1", 2), code("print(other)", 3))})
        code_, output = call_main(tool, self.root, "--base", "main")
        self.assertEqual(code_, 1)
        self.assertIn("`other`", output)
        self.assertNotIn("`gone`", output)
        self.assertEqual(call_main(tool, self.root, "--base", "nowhere")[0], 2)


if __name__ == "__main__":
    unittest.main()
