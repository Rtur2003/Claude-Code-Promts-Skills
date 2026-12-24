"""Tests for the code that the check scripts share: the report format, the git helpers, and the YAML reader."""

import argparse
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "shared"))

import apei_report  # noqa: E402
import apei_yaml  # noqa: E402


def run(report, **options):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = report.finish(argparse.Namespace(**{"format": "text", "strict": False, **options}))
    return code, out.getvalue()


class ReportFormat(unittest.TestCase):
    def report(self, *severities, checked=1):
        report = apei_report.Report("demo-check")
        report.checked = checked
        for index, severity in enumerate(severities, 1):
            report.add(severity, "rule-x", "src/a b,c.py", index, "line one\nline 100%", "x = 1")
        return report

    def test_exit_codes(self):
        self.assertEqual(run(self.report())[0], 0)
        self.assertEqual(run(self.report("MEDIUM"))[0], 0)
        self.assertEqual(run(self.report("MEDIUM"), strict=True)[0], 1)
        self.assertEqual(run(self.report("HIGH"))[0], 1)
        code, text = run(self.report(checked=0))
        self.assertEqual(code, 2)
        self.assertIn("nothing was checked", text)

    def test_unchecked_input_is_never_a_pass(self):
        report = self.report()
        report.skip("b.yaml", "unreadable")
        code, text = run(report)
        self.assertEqual(code, 2)
        self.assertIn("b.yaml: unreadable", text)
        optional = self.report()
        optional.skip("c.bin", "binary", incomplete=False)
        self.assertEqual(run(optional)[0], 0)

    def test_allow_needs_a_reason(self):
        for line, allowed in (("x  # apei-allow: legacy table, see #12", True), ("x  # apei-allow:", False), ("x  <!-- apei-allow: -->", False)):
            report = apei_report.Report("demo-check")
            report.checked = 1
            report.add("HIGH", "r", "a.py", 2, "m", allow_in=["y", line])
            self.assertEqual(run(report)[0], 0 if allowed else 1, line)

    def test_json_sarif_and_github(self):
        data = json.loads(run(self.report("HIGH"), format="json")[1])
        self.assertEqual((data["exit_code"], data["findings"][0]["rule"]), (1, "rule-x"))
        sarif = json.loads(run(self.report("HIGH", "LOW"), format="sarif")[1])
        result = sarif["runs"][0]["results"][0]
        self.assertEqual((result["level"], result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]), ("error", "src/a%20b%2Cc.py"))
        line = run(self.report("HIGH"), format="github")[1].splitlines()[0]
        self.assertEqual(line, "::error file=src/a b%2Cc.py,line=1,title=demo-check%3A rule-x::line one%0Aline 100%25")


class GitHelpers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
                       cwd=self.root, check=True, capture_output=True)

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def test_added_lines(self):
        self.git("init", "-q", "-b", "main")
        self.put("süß dir/a.txt", "one\n-- two\nthree\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        self.git("checkout", "-q", "-b", "work")
        self.put("süß dir/a.txt", "one\n++ new\n@@ -1 +1 @@\nthree\nlast")
        self.put("new.txt", "hello\n")
        expected = {"süß dir/a.txt": {2: "++ new", 3: "@@ -1 +1 @@", 5: "last"}, "new.txt": {1: "hello"}}
        self.assertEqual(apei_report.added_lines(self.root), expected)
        self.git("add", "-A")
        self.git("commit", "-qm", "work")
        self.assertEqual(apei_report.added_lines(self.root), {})
        self.assertEqual(apei_report.added_lines(self.root, "main"), expected)
        self.assertIsNone(apei_report.added_lines(self.root, "no-such-branch"))
        self.assertEqual(apei_report.show(self.root, "main", "süß dir/a.txt"), "one\n-- two\nthree\n")

    def test_walk_without_git(self):
        self.put("a.py", "")
        self.put("node_modules/b.js", "")
        self.put("x/c.py", "")
        self.assertEqual(apei_report.walk(self.root), ["a.py", "x/c.py"])
        self.assertEqual(apei_report.walk(self.root, exclude="^x/"), ["a.py"])

    def test_read_text(self):
        self.put("a", "x")
        (self.root / "b").write_bytes(b"\0\1")
        (self.root / "c").write_bytes("ü".encode("utf-16"))
        self.assertEqual([apei_report.read_text(self.root / n) for n in "abcd"], ["x", None, "ü", None])


class Yaml(unittest.TestCase):
    def check(self, text, expected):
        self.assertEqual(apei_yaml.load(text), expected)

    def test_block_style(self):
        self.check("a: 1\nb:\n- x\n-   y: 2\n    z: ~\nc:\n  d: 'it''s'  # note\n", {"a": 1, "b": ["x", {"y": 2, "z": None}], "c": {"d": "it's"}})
        self.check("on: push\nyes: true\nport: 08\nurl: http://x/#y\n", {"on": "push", "yes": True, "port": "08", "url": "http://x/#y"})
        self.check("- - 1\n  - 2\n-\n  - 3\n", [[1, 2], [3]])

    def test_scalars(self):
        self.check("a: |\n  x\n    y\n\n  z\nb: >-\n  one\n  two\n\n  three\nc: |+\n  k\n\n", {"a": "x\n  y\n\nz\n", "b": "one two\nthree", "c": "k\n\n"})
        self.check('a: "x\\u00fc\\n\\\n   y"\nb: plain\n  goes on\n', {"a": "xü\ny", "b": "plain goes on"})

    def test_flow_style(self):
        self.check("a: [1, 'b', {c: d, e: [f]}, ]\nb: {x: 'y: z',\n  # note\n  w: https://h/p}\n", {"a": [1, "b", {"c": "d", "e": ["f"]}], "b": {"x": "y: z", "w": "https://h/p"}})

    def test_anchors_merges_and_tags(self):
        self.check("base: &b {a: 1, c: 2}\nx:\n  <<: *b\n  a: 9\ny: !Ref Name\nz: *b\n", {"base": {"a": 1, "c": 2}, "x": {"a": 9, "c": 2}, "y": "Name", "z": {"a": 1, "c": 2}})

    def test_documents(self):
        self.assertEqual(apei_yaml.load_all("# only a comment\n"), [])
        self.assertEqual(apei_yaml.load_all("--- # first\na: 1\n---\nb: 2\n...\n"), [{"a": 1}, {"b": 2}])

    def test_line_numbers(self):
        data = apei_yaml.load("# c\njobs:\n  test:\n    steps:\n      - run: a\n      - {uses: b,\n         with: c}\n")
        steps = data["jobs"]["test"]["steps"]
        self.assertEqual((data.lines["jobs"], steps.lines[0], steps[0].lines["run"], steps[1].lines["with"]), (2, 5, 5, 7))

    def test_errors_carry_the_line(self):
        for text, line in (("a: 1\n\tb: 2\n", 2), ("a: [1, 2\nb: 3\n", 2), ("a: 1\na: 2\n", 2), ("a: *none\n", 1), ("a:\n  b: 1\n c: 2\n", 3), ("a: b: c\n", 1), ("x: 1\na: b: c\n\nd: 2\n", 2), ("x: 1\na: b: c\n  goes on\n", 2), ("? x\n: y\n", 1)):
            with self.subTest(text=text), self.assertRaises(apei_yaml.YamlError) as caught:
                apei_yaml.load(text)
            self.assertEqual(caught.exception.line, line, text)


if __name__ == "__main__":
    unittest.main()
