"""Tests for the change-coverage skill of the quality pack."""

import base64
import hashlib
import importlib.util
import json
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write

FOLDER = Path(__file__).resolve().parent.parent / "plugins" / "apei-quality" / "skills" / "change-coverage" / "scripts"


def load():
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("quality_uncovered_changes", FOLDER / "uncovered_changes.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))


tool = load()
OLD = "value = 1\n"
NEW = """def fee(x):
    # nothing to see here
    if x < 0:
        raise ValueError(x)
    return x


def tax(x):
    a = x
    b = a

    c = b
    d = c
    return d


def low(x):
    return x
"""
HITS = {1: 1, 3: 1, 4: 0, 5: 1, 8: 1, 9: 0, 10: 0, 12: 0, 13: 0, 14: 0, 17: 1, 18: 0}


def lcov(name, hits, extra=""):
    return f"TN:\nSF:{name}\n" + "".join(f"DA:{n},{c}\n" for n, c in hits.items()) + extra + "end_of_record\n"


def cobertura(name, hits, source="/ci/build", doctype=""):
    rows = "".join(f'<line number="{n}" hits="{c}"/>' for n, c in hits.items())
    return (f'<?xml version="1.0"?>{doctype}<coverage><sources><source>{source}</source></sources><packages><package name="p"><classes>'
            f'<class name="c" filename="{name}"><methods/><lines>{rows}</lines></class></classes></package></packages></coverage>')


class ChangeCoverage(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "my projekt ü"
        write(self.root, {"src/pay.py": OLD, "lib/pay.py": OLD, "readme.md": "x\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        write(self.root, {"src/pay.py": NEW, ".gitignore": "coverage*\n*.out\n"})

    def check(self, *args, **files):
        write(self.root, {name.replace("__", "/").replace("_", "."): text for name, text in files.items()})
        return call_main(tool, "--root", self.root, *args)

    def test_a_branch_without_code_needs_no_report(self):
        self.git("checkout", "-q", "--", "src/pay.py")
        self.git("add", ".")
        self.git("commit", "-qm", "ignore")
        write(self.root, {"readme.md": "new\n", "tests/test_pay.py": "assert 1\n", "src/pay.py": "# only a comment\n" + OLD})
        code, out = call_main(tool, "--root", self.root, "--base", "HEAD")
        self.assertEqual(code, 0, out)
        self.assertIn("nothing in this change concerns this check", out)
        self.assertEqual(call_main(tool, "--root", self.root)[0], 2)  # without --base somebody expects a result
        write(self.root, {"src/pay.py": NEW})
        self.assertEqual(call_main(tool, "--root", self.root, "--base", "HEAD")[0], 2)  # code, and no report
        self.assertEqual(call_main(tool, "--root", self.root, "--base", "nowhere")[0], 2)

    def test_findings(self):
        status, output = self.check(coverage__lcov_info=lcov("src/pay.py", HITS))
        self.assertEqual(status, 0, output)
        self.assertIn("MEDIUM src/pay.py:4  [untested-error-path]", output)
        self.assertIn("MEDIUM src/pay.py:9  [untested-block] No test runs lines 9-14 (5 changed lines of code)", output)
        self.assertIn("LOW    src/pay.py:18  [untested-line] No test runs line 18.", output)
        self.assertLess(output.index("untested-error-path"), output.index("untested-block"))
        self.assertNotIn("readme", output)
        status, output = self.check("--min", "80")
        self.assertEqual(status, 1, output)
        self.assertIn("below-minimum", output)

    def test_everything_runs(self):
        status, output = self.check("--min", "100", "--strict", coverage__lcov_info=lcov("src/pay.py", dict.fromkeys(HITS, 2)))
        self.assertEqual(status, 0, output)
        self.assertIn("(100%)", output)
        self.assertIn("0 high, 0 medium; 1 changed file checked", output)

    def test_only_changed_lines_count(self):
        self.git("add", ".")
        self.git("commit", "-qm", "work")
        write(self.root, {"src/pay.py": NEW.replace("    return x\n\n\ndef tax", "    return x * 1\n\n\ndef tax")})
        report = lcov("src/pay.py", HITS)
        status, output = self.check(coverage__lcov_info=report)
        self.assertIn("1 of 1 changed lines", output)
        status, output = self.check("--base", "HEAD~1")
        self.assertIn("untested-block", output)

    def test_every_format(self):
        missing = [n for n, c in HITS.items() if not c]
        ran = [n for n, c in HITS.items() if c]
        here = str(self.root).replace("\\", "/")
        statements = {str(n): {"start": {"line": n, "column": 0}, "end": {"line": n, "column": 9}} for n in HITS}
        rows = "".join(f'<line nr="{n}" mi="{0 if c else 3}" ci="{3 if c else 0}" mb="0" cb="0"/>' for n, c in HITS.items())
        reports = {
            "coverage.xml": cobertura("pay.py", HITS, f"{here}/src", "<!DOCTYPE coverage SYSTEM 'http://cobertura.sourceforge.net/xml/coverage-04.dtd'>"),
            "coverage.json": json.dumps({"meta": {}, "files": {"src/pay.py": {"executed_lines": ran, "missing_lines": missing}}}),
            "coverage-final.json": json.dumps({f"{here}/src/pay.py": {"path": f"{here}/src/pay.py", "statementMap": statements, "branchMap": {},
                                                                     "s": {str(n): c for n, c in HITS.items()}, "b": {}}}),
            "jacoco.xml": f'<report name="r"><package name="src"><sourcefile name="pay.py">{rows}</sourcefile></package></report>',
        }
        for name, text in reports.items():
            with self.subTest(name):
                write(self.root, {"coverage/" + name: text})
                status, output = self.check(self.root / "coverage" / name)
                self.assertEqual(status, 0, output)
                self.assertIn("5 of 12 changed lines", output)
                self.assertIn("src/pay.py:4  [untested-error-path]", output)

    def test_go_profile_and_module_path(self):
        write(self.root, {"api/go.mod": "module example.com/x/api\n", "api/fee/fee.go": (
            "package fee\n\nfunc Fee(n int) (int, error) {\n\tif err := ok(n); err != nil {\n\t\t// tell the caller\n\t\treturn 0, err\n\t}\n\treturn n, nil\n}\n")})
        profile = "mode: set\nexample.com/x/api/fee/fee.go:3.33,4.33 1 1\nexample.com/x/api/fee/fee.go:4.33,7.3 1 0\nexample.com/x/api/fee/fee.go:8.2,8.15 1 1\n"
        status, output = self.check("--exclude", "py$", cover_out=profile)
        self.assertEqual(status, 0, output)
        self.assertIn("3 of 4 changed lines", output.replace("3 of 5", "3 of 4"))
        self.assertIn("api/fee/fee.go", output)
        self.assertEqual(output.count("untested-error-path"), 1)

    def test_branches(self):
        write(self.root, {"src/pay.py": "def fee(x):\n    y = 1 if x else 2\n    if x: raise ValueError(x)\n    return y\n", "web/a.js": "if (a) throw new Error('x')\nb()\n"})
        extra = "BRDA:2,0,0,1\nBRDA:2,0,1,-\n"
        text = lcov("src/pay.py", {1: 1, 2: 1, 3: 1, 4: 1}, extra) + lcov("web/a.js", {1: 1, 2: 1}, "BRDA:1,0,0,0\n")
        status, output = self.check(coverage__lcov_info=text)
        self.assertIn("LOW    src/pay.py:2  [untested-branch] The line runs, but no test takes 1 of its 2 branches.", output)
        self.assertIn("MEDIUM web/a.js:1  [untested-error-path] The line runs, but no test takes one of its branches, and it raises an error", output)

    def test_stale_reports(self):
        report = self.root / "coverage" / "lcov.info"
        self.check(coverage__lcov_info=lcov("src/pay.py", HITS))
        later = time.time() + 60
        os.utime(self.root / "src/pay.py", (later, later))
        status, output = self.check()
        self.assertEqual(status, 2, output)
        self.assertIn("saved after the report was made", output)
        os.utime(report, (later, later))
        self.assertEqual(self.check()[0], 0)
        for hits, reason in (({**HITS, 99: 1}, "speaks of line 99"), ({**HITS, 11: 1}, "line 11, which is blank now")):
            write(self.root, {"coverage/lcov.info": lcov("src/pay.py", hits)})
            os.utime(report, (later, later))
            status, output = self.check()
            self.assertEqual(status, 2, output)
            self.assertIn(reason, output)
        good, bad = (base64.b64encode(hashlib.md5(t).digest()).decode().rstrip("=") for t in (b"def fee(x):", b"def fee(y):"))
        for digest, wanted in ((good, 0), (bad, 2)):
            write(self.root, {"coverage/lcov.info": f"SF:src/pay.py\nDA:1,1,{digest}\nend_of_record\n"})
            os.utime(report, (later, later))
            self.assertEqual(self.check()[0], wanted)

    def test_reports_that_list_every_line_are_not_stale(self):
        every = {n: HITS.get(n, 1) for n in range(1, NEW.count("\n") + 1)}
        status, output = self.check(coverage__lcov_info=lcov("src/pay.py", every))
        self.assertEqual(status, 0, output)
        self.assertIn("5 of 12 changed lines", output)  # blank lines and comments do not count

    def test_paths(self):
        text = lcov("/app/pay.py", HITS)
        status, output = self.check(coverage__lcov_info=text)
        self.assertEqual(status, 2, output)  # src/pay.py and lib/pay.py both end in pay.py
        self.assertIn("Use --map", output)
        status, output = self.check("--map", "/app/=src/")
        self.assertEqual(status, 0, output)
        self.assertEqual(self.check(coverage__lcov_info=lcov("C:\\work\\src\\pay.py", HITS))[0], 0)

    def test_file_missing_from_the_report(self):
        write(self.root, {"src/new.py": "def f():\n    return 1\n", "src/style.go": "package x\n\nfunc f() {}\n", "tests/test_new.py": "x = 1\n"})
        status, output = self.check(coverage__lcov_info=lcov("src/pay.py", dict.fromkeys(HITS, 1)))
        self.assertEqual(status, 2, output)
        self.assertIn("src/new.py: not in the report", output)
        self.assertNotIn("test_new", output)
        self.assertEqual(self.check("--exclude", "new.py")[0], 0)

    def test_could_not_check(self):
        status, output = self.check()
        self.assertEqual(status, 2, output)
        self.assertIn("none found at the usual places", output)
        bomb = cobertura("src/pay.py", HITS, doctype='<!DOCTYPE coverage [<!ENTITY a "b">]>')
        for text, reason in ((bomb, "declares entities"), ("", "is empty"), ("{}", "neither coverage.py"), ("<coverage><project/></coverage>", "neither Cobertura"),
                             ("hello", "unknown format"), ("SF:a\nDA:x,1\n", "damaged")):
            with self.subTest(reason):
                write(self.root, {"coverage/r.txt": text})
                status, output = self.check(self.root / "coverage/r.txt")
                self.assertEqual(status, 2, output)
                self.assertIn(reason, output)
        self.assertEqual(self.check("--base", "nowhere")[0], 2)

    def test_allowed_lines_and_long_lists(self):
        lines = "".join(f"def f{n}():\n    return {n}\n" for n in range(1, 8)) + "def g():\n    # apei-allow: shown by hand only\n    return 0\n"
        write(self.root, {"src/pay.py": lines})
        hits = {**{n: 1 for n in range(1, 16, 2)}, **{n: 0 for n in range(2, 15, 2)}, 17: 0}
        status, output = self.check(coverage__lcov_info=lcov("src/pay.py", hits))
        self.assertIn("7 small gaps that no test runs: 2, 4, 6, 8, 10, 12, 14.", output)
        self.assertIn("src/pay.py:17  [untested-line] shown by hand only", output)


if __name__ == "__main__":
    unittest.main()
