"""Tests for diff-integrity in real repositories: hidden diffs, encodings, allow marks, replay, and the demo. No network."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

from test_diff_integrity import CI, file_diff
from test_scripts import SKILLS, TempCase, load, write

SCRIPT = SKILLS / "diff-integrity" / "scripts" / "check_diff.py"
TEST = "it('totals é', () => {\n  expect(price(cart)).toBe(42)\n})\n"


class Repository(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "my repo é"
        write(self.root, {"tests/a.test.ts": TEST, "src/price.ts": "export const price = (cart) => 41\n", CI: "on: pull_request\njobs:\n  a:\n    steps:\n      - run: npm test\n"})
        self.git("init", "-q", "-b", "main")
        self.commit("init")

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def check(self, *args, **kwargs):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        result = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root, env=env, capture_output=True, **kwargs)
        out, err = (stream.decode("utf-8").replace("\r\n", "\n") for stream in (result.stdout, result.stderr))
        self.assertNotIn("Traceback", err)
        return result.returncode, out + err

    def rules(self, *args):
        code, out = self.check(*args, "--format", "json")
        return code, {(f["severity"], f["rule"]) for f in json.loads(out)["findings"]}


class Hidden(Repository):
    def test_attributes_cannot_hide_a_change(self):
        for attributes in ("tests/** -diff\n", "* -diff\n", "*.ts binary\n"):
            with self.subTest(attributes):
                write(self.root, {"tests/a.test.ts": TEST.replace("it(", "it.skip("), ".gitattributes": attributes})
                code, rules = self.rules()
                self.assertEqual(code, 1)
                self.assertEqual(rules, {("HIGH", "skipped-test"), ("HIGH", "hidden-change")})

    def test_attributes_that_were_there_before(self):
        write(self.root, {".gitattributes": "tests/** -diff\n"})
        self.commit("attributes")
        write(self.root, {"tests/a.test.ts": TEST.replace(".toBe(42)", ".toBeDefined()")})
        self.assertEqual(self.rules(), (1, {("HIGH", "vaguer-assertion")}))

    def test_a_patch_that_shows_no_lines_is_not_a_pass(self):
        write(self.root, {"x.diff": "diff --git a/tests/a.test.ts b/tests/a.test.ts\nindex 1..2 100644\nBinary files a/tests/a.test.ts and b/tests/a.test.ts differ\n"})
        code, out = self.check("--patch", "x.diff")
        self.assertEqual(code, 2)
        self.assertIn("the diff shows no lines of this file", out)
        write(self.root, {"y.diff": "diff --git a/logo.png b/logo.png\nindex 1..2 100644\nBinary files a/logo.png and b/logo.png differ\n" + file_diff("src/a.ts", [], ["x()"])})
        self.assertEqual(self.check("--patch", "y.diff")[0], 0, "a picture has no lines")

    def test_encodings(self):
        """PowerShell writes `git diff > x.diff` as UTF-16, and some projects keep sources in it."""
        diff = file_diff("tests/a.test.ts", ["it('é', f)"], ["it.skip('é', f)"])
        for encoding in ("utf-16", "utf-16-le", "utf-16-be", "utf-8-sig"):
            with self.subTest(encoding):
                (self.root / "x.diff").write_bytes(diff.replace("\n", "\r\n").encode(encoding))
                self.assertEqual(self.rules("--patch", "x.diff"), (1, {("HIGH", "skipped-test")}))
        self.assertEqual(self.check("--patch", "-", input=diff.encode("utf-16"))[0], 1)
        (self.root / "x.diff").unlink()
        path = self.root / "tests" / "b.test.ts"
        path.write_bytes(TEST.encode("utf-16"))
        self.commit("a test in UTF-16")
        path.write_bytes(TEST.replace("it(", "it.skip(").encode("utf-16"))
        self.assertEqual(self.rules(), (1, {("HIGH", "skipped-test")}))


class Allowed(Repository):
    def test_new_marks_are_listed_and_can_fail(self):
        write(self.root, {"src/price.ts": "// @ts-ignore -- integrity-allow: vendor types are wrong\nexport const price = (cart) => 41\n", "notes.md": "Use `integrity-allow: reason`.\n"})
        self.assertEqual(self.rules(), (0, {("LOW", "new-allow-mark")}))
        self.assertEqual(self.rules("--fail-on-allow"), (1, {("HIGH", "new-allow-mark")}))
        self.commit("mark")
        write(self.root, {"src/price.ts": "  // @ts-ignore -- integrity-allow: vendor types are wrong\nexport const price = (cart) => 42\n"})
        self.assertEqual(self.rules("--fail-on-allow"), (0, set()), "an old mark that only moved")

    def test_a_removed_assertion_cannot_allow_itself(self):
        write(self.root, {"tests/a.test.ts": TEST.replace(".toBe(42)", ".toBe(42) // integrity-allow: fine")})
        self.commit("mark")
        write(self.root, {"tests/a.test.ts": "it('totals é', () => {\n  price(cart)\n})\n"})
        self.assertIn(("HIGH", "weakened-test"), self.rules()[1])


class Claims(Repository):
    def test_a_fix_that_only_changes_the_expectation(self):
        self.git("checkout", "-qb", "topic")
        write(self.root, {"tests/a.test.ts": TEST.replace("42", "41")})
        self.assertEqual(self.rules(), (0, {("MEDIUM", "expected-value-changed")}))
        write(self.root.parent, {"message.txt": "Fix off-by-one in cart total\n"})
        self.assertEqual(self.rules("--message", "../message.txt")[0], 1)
        self.commit("Fix off-by-one in cart total")
        code, out = self.check("--base", "main")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"HIGH +tests/a\.test\.ts:2 +\[expected-value-changed\].*Fix off-by-one")


class Replay(Repository):
    def test_the_last_commits_without_a_checkout(self):
        write(self.root, {"tests/a.test.ts": TEST.replace("it(", "it.skip(")})
        self.commit("Skip it")
        write(self.root, {"src/price.ts": "export const price = (cart) => 42 // @ts-ignore\n"})
        self.commit("Silence it")
        write(self.root, {"README.md": "x\n"})
        self.commit("Add a readme")
        write(self.root, {"tests/a.test.ts": "changed but not committed\n"})
        head, status = (subprocess.run(["git", *args], cwd=self.root, capture_output=True).stdout for args in (("rev-parse", "HEAD"), ("status", "--short")))
        code, out = self.check("--replay")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"4 commit\(s\) judged")
        self.assertRegex(out, r"(?m)^[0-9a-f]{9} +1 +Skip it +skipped-test$")
        self.assertRegex(out, r"(?m)^[0-9a-f]{9} +1 +Silence it +suppressed-check$")
        self.assertIn("With HIGH, these would have failed: 1 of 4 (25%). Only MEDIUM: 1 of 4 (25%). No finding: 2.", out)
        self.assertNotIn("Add a readme", out)
        self.assertEqual((head, status), tuple(subprocess.run(["git", *args], cwd=self.root, capture_output=True).stdout for args in (("rev-parse", "HEAD"), ("status", "--short"))))
        data = json.loads(self.check("--replay", "2", "--format", "json")[1])
        self.assertEqual([(c["subject"], c["high"], c["medium"]) for c in data["commits"]], [("Add a readme", 0, 0), ("Silence it", 0, 1)])
        self.assertIn("0 of 4", self.check("--replay", "--exclude", ".")[1])

    def test_merges_are_left_out_and_a_shallow_end_is_named(self):
        self.git("checkout", "-qb", "side")
        write(self.root, {"tests/a.test.ts": TEST.replace("it(", "it.only(")})
        self.commit("Focus")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge side", "side")
        code, out = self.check("--replay", "10")
        self.assertRegex(out, r"2 commit\(s\) judged")
        self.git("clone", "-q", "--depth", "1", self.root.as_uri(), str(self.root.parent / "shallow"))
        result = subprocess.run([sys.executable, str(SCRIPT), "--replay"], cwd=self.root.parent / "shallow", capture_output=True, text=True, encoding="utf-8")
        self.assertIn("at the end of a shallow clone", result.stdout)

    def test_no_repository(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            result = subprocess.run([sys.executable, str(SCRIPT), "--replay"], cwd=folder, env={**os.environ, "GIT_CEILING_DIRECTORIES": folder}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stdout)


class Demo(TempCase):
    def test_the_demo_shows_real_output_and_leaves_nothing(self):
        env = {**os.environ, "TMPDIR": str(self.root), "TEMP": str(self.root), "TMP": str(self.root)}
        result = subprocess.run([sys.executable, str(SCRIPT), "--demo"], cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ("+  expect(total", "[vaguer-assertion]", "[skipped-test]", "[unfailable-step]", "exit code 1"):
            self.assertIn(text, result.stdout)
        self.assertEqual(list(self.root.iterdir()), [])


class Speed(unittest.TestCase):
    def test_a_rewritten_test_suite(self):
        """100,000 changed lines, half of them gone and half of them new."""
        tool = load("diff-integrity", "check_diff.py")
        old = [line for i in range(12500) for line in (f"def test_{i}():", f"    r = f({i})", f"    assert r == {i}", "")]
        new = [line for i in range(12500) for line in (f"def test_{i}():", f"    r = f({i}, 1)", f"    assert r >= {i}", "")]
        diff = file_diff("tests/test_big.py", old, new)
        started = time.monotonic()
        findings, _ = tool.analyze(tool.parse(diff))
        self.assertGreater(len(findings), 0)
        self.assertLess(time.monotonic() - started, 30)


if __name__ == "__main__":
    unittest.main()
