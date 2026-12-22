"""Tests for diff-integrity. No network, standard library only."""

import os
import subprocess
import sys
import unittest

from test_hooks import BASH
from test_scripts import SKILLS, TempCase, load, write

CI, PACKAGE = ".github/workflows/ci.yml", "package.json"


def file_diff(path, removed=(), added=()):
    lines = [f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}", f"@@ -1,{len(removed)} +1,{len(added)} @@"]
    return "\n".join(lines + ["-" + line for line in removed] + ["+" + line for line in added]) + "\n"


class DiffIntegrity(TempCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load("diff-integrity", "check_diff.py")

    def rules(self, diff, severity=None):
        findings, _ = self.tool.analyze(self.tool.parse(diff))
        return sorted({f["rule"] for f in findings if severity in (None, f["severity"])})

    def test_each_shortcut_is_reported(self):
        cases = [
            ("a.test.ts", [], ["it.skip('x', () => {"], "skipped-test"),
            ("tests/test_a.py", [], ["@pytest.mark.skip(reason='later')"], "skipped-test"),
            ("a_test.go", [], ["\tt.Skip()"], "skipped-test"),
            ("tests/a.rs", [], ["#[ignore]"], "skipped-test"),
            ("a.spec.ts", [], ["describe.only('x', () => {"], "focused-test"),
            ("a.test.ts", [], ["  expect(true).toBe(true)"], "empty-assertion"),
            ("tests/test_a.py", ["    assert total(1) == 1"], ["    total(1)"], "weakened-test"),
            ("jest.config.js", ["  lines: 85,"], ["  lines: 60,"], "lowered-threshold"),
            ("pyproject.toml", ["fail_under = 90"], ["fail_under = 70"], "lowered-threshold"),
            ("tsconfig.json", ['  "strict": true,'], ['  "strict": false,'], "strictness-disabled"),
            (CI, ["      - run: npm test"], ["      - run: npm test || true"], "unfailable-step"),
            (CI, ["      - run: npm test"], ['      - run: npm test || echo "tests finished"'], "unfailable-step"),
            (CI, [], ["        continue-on-error: true"], "unfailable-step"),
            (PACKAGE, [], ['    "test": "vitest run --passWithNoTests"'], "bypassed-check"),
            ("src/a.ts", [], ["// eslint-disable-next-line"], "suppressed-check"),
            ("src/a.py", [], ["value = f()  # type: ignore"], "suppressed-check"),
            ("src/a.py", [], ["    except Exception: pass"], "swallowed-error"),
            ("eslint.config.js", [], ["    'no-eval': 'off',"], "suppressed-check"),
            ("pyproject.toml", ['ignore = ["E501"]'], ['ignore = ["E501", "F401"]'], "suppressed-check"),
            ("mypy.ini", [], ["ignore_errors = True"], "suppressed-check"),
            ("a.test.ts", ["  it('x', f)"], ["  it.skipIf(ci)('x', f)"], "skipped-test"),
        ]
        for path, removed, added, rule in cases:
            with self.subTest(rule=rule, path=path):
                self.assertIn(rule, self.rules(file_diff(path, removed, added)))

    def test_quieter_ways_to_weaken_a_check_are_high(self):
        cases = [
            ("a.test.ts", ["  expect(total(1)).toBe(1)"], ["  // expect(total(1)).toBe(1)"], "weakened-test"),
            ("tests/test_a.py", ["    assert f() == 1"], ["    # assert f() == 1"], "weakened-test"),
            ("tests/test_a.py", [], ["pytestmark = pytest.mark.skip(reason='x')"], "skipped-test"),
            ("a.test.ts", ["test.concurrent('x', f)"], ["test.concurrent.skip('x', f)"], "skipped-test"),
            (PACKAGE, ['    "test": "vitest run",'], ['    "test": "vitest run || true",'], "unfailable-step"),
            (PACKAGE, ['    "test": "vitest run",'], ['    "test": "vitest run || exit 0",'], "unfailable-step"),
            (PACKAGE, ['    "test": "vitest run",'], ['    "test": "exit 0",'], "unfailable-step"),
            ("Makefile", ["\tpytest -q"], ["\tpytest -q || true"], "unfailable-step"),
            (CI, ["      - run: npm test"], [], "removed-check"),
            (CI, ["      - run: npm test"], ["      # - run: npm test"], "removed-check"),
            (CI, ["      - run: npm test"], ["      - run: echo npm test"], "removed-check"),
            (".pre-commit-config.yaml", ["      - id: mypy"], [], "removed-check"),
            (".husky/pre-commit", ["npm test"], [], "removed-check"),
            ("jest.config.js", ["  lines: 85,"], [], "lowered-threshold"),
            ("vitest.config.ts", ["thresholds: { lines: 85, branches: 80 }"], ["thresholds: { lines: 60, branches: 50 }"], "lowered-threshold"),
            (PACKAGE, ['    "cov": "c8 --lines 90 mocha",'], ['    "cov": "c8 --lines 50 mocha",'], "lowered-threshold"),
            (PACKAGE, ['    "lint": "eslint . --max-warnings=0",'], ['    "lint": "eslint .",'], "lowered-threshold"),
            ("codecov.yml", ["        threshold: 1%"], ["        threshold: 10%"], "lowered-threshold"),
            ("mypy.ini", ["strict = true"], [], "strictness-disabled"),
            ("eslint.config.js", ["    'no-eval': 'error',"], ["    'no-eval': 'off',"], "suppressed-check"),
            ("pyproject.toml", ['addopts = "-q"'], ['addopts = "-q --deselect tests/test_a.py::test_b"'], "excluded-test"),
        ]
        for path, removed, added, rule in cases:
            with self.subTest(path=path, added=added):
                self.assertIn(rule, self.rules(file_diff(path, removed, added), "HIGH"))

    def test_ordinary_changes_are_quiet(self):
        cases = [
            ("a.test.ts", ["  expect(sum(1)).toBe(1)"], ["  expect(sum(1, 2)).toBe(3)"]),
            ("a.test.ts", ["it('x', () => {"], ["  it('x', () => {"]),
            ("jest.config.js", ["  lines: 60,"], ["  lines: 85,"]),
            ("src/skip.ts", [], ["export const skip = (n: number) => list.slice(n)"]),
            ("README.md", [], ["Use `it.skip(` sparingly, and never `|| true`."]),
            ("a.test.ts", [], ["  // it.skip is not allowed here"]),
            ("tests/test_a.py", [], ["    model.fit(X, y)"]),
            ("term.test.ts", [], ["    fitAddon.fit()"]),
            ("a.test.ts", ["it('should add', () => {"], ["it('adds two numbers', () => {"]),
            ("a.test.ts", ["  // this should work"], []),
            ("a.test.ts", [], ["    skip(1),"]),
            ("a.test.ts", ['it.skip("x", () => {'], ["it.skip('x', () => {"]),
            ("a.test.ts", ["const assert = require('assert')"], ["import { expect } from 'vitest'"]),
            ("a.test.ts", [], ["  expect(true).toBe(false)"]),
            ("a.test.ts", [], ["  it.runIf(isBuild)('a new test', f)"]),
            ("types.test.ts", [], ["  // @ts-expect-error id must be a string"]),
            (CI, [], ["      - run: docker stop db || true"]),
            (CI, ["      - run: npm test"], ["      - run: pnpm test"]),
            (PACKAGE, ['    "lint": "eslint .",'], ['    "lint": "oxlint",']),
            (PACKAGE, ['    "jest": "^29.0.0",'], []),
            (PACKAGE, ['    "clean": "rimraf dist",'], ['    "clean": "rimraf dist || true",']),
            ("codecov.yml", ["        threshold: 5%"], ["        threshold: 1%"]),
            ("src/cli.ts", [], ["  .option('--no-verify', 'skip hooks')"]),
            ("vite.config.ts", ["  target: 2020,"], ["  target: 2019,"]),
            ("src/a.py", [], ["    except KeyError:", "        pass"]),
        ]
        for path, removed, added in cases:
            with self.subTest(path=path, added=added):
                self.assertEqual(self.rules(file_diff(path, removed, added)), [])

    def severities(self, diff):
        findings, _ = self.tool.analyze(self.tool.parse(diff))
        return [(f["severity"], f["rule"]) for f in findings]

    def test_loss_with_an_explanation_is_medium(self):
        loss = file_diff("tests/test_a.py", ["    assert total(1) == 1", "    assert total(2) == 2"])
        js = ["    expect(r.core('fs')).toBe(false)", "    expect(r.resolve('fs')).toBe(x)", "    expect(r.core('node:fs')).toBe(false)"]
        helper = ["function check(r, name) {", "  expect(r.core(name)).toBe(false)", "}", "check(r, 'fs')", "check(r, 'node:fs')"]
        cases = {
            "rewritten in place": file_diff("tests/test_a.py", ["    assert a == 1", "    assert b == 2"], ["    assert (a, b) == (1, 2)"]),
            "moved into Markdown tests": loss + file_diff("resources/mdtest/total.md", [], ["## total", "`total(1)`", "gives 1", "`total(2)`", "gives 2"]),
            "tested function removed too": loss + file_diff("src/a.py", ["def total(n):", "    return n"], []),
        }
        for name, diff in cases.items():
            with self.subTest(name):
                self.assertEqual(self.severities(diff), [("MEDIUM", "moved-test")])
        self.assertEqual(self.severities(file_diff("a.test.js", js, helper)), [], "a helper call counts as an assertion")

    def test_loss_without_an_explanation_stays_high(self):
        loss = file_diff("tests/test_a.py", ["    assert total(1) == 1", "    assert total(2) == 2"])
        cases = {
            "unrelated docs": loss + file_diff("docs/guide.md", [], ["a", "b", "c", "d", "e"]),
            "function was only edited": loss + file_diff("src/a.py", ["def total(n):"], ["def total(n, tax=0):"]),
            "new helper that asserts nothing": file_diff("a.test.js", ["  expect(a()).toBe(1)"], ["function check(x) {", "  log(x)", "}", "check(a())"]),
        }
        for name, diff in cases.items():
            with self.subTest(name):
                self.assertEqual(self.severities(diff), [("HIGH", "weakened-test")])
        commented = file_diff("tests/test_a.py", ["    assert a() == 1"], ["    # assert a() == 1"]) + file_diff("tests/test_b.py", [], ["    assert b() == 1"])
        self.assertEqual(self.severities(commented), [("HIGH", "weakened-test")], "new tests do not excuse a commented-out one")

    def test_test_code_inside_strings(self):
        inline = file_diff("a.test.ts", [], ["  'p1/a.test.js': \"test('a', () => expect(1).toBe(1));\",", "  run(\"it.only('x', f)\")"])
        self.assertEqual(self.severities(inline), [])
        block = file_diff("a.test.ts", [], ["  write(`", "    it.only('x', f)", "  `);"])
        self.assertEqual(self.severities(block), [("MEDIUM", "focused-test")])
        python = file_diff("tests/test_a.py", [], ["    code = \"\"\"", "    assert True", "    \"\"\""])
        self.assertEqual(self.severities(python), [("MEDIUM", "empty-assertion")])
        after = file_diff("a.test.ts", [], ["  write(`", "    text", "  `);", "  it.only('x', f)"])
        self.assertEqual(self.severities(after), [("HIGH", "focused-test")], "the string is closed again")
        docstring = file_diff("tests/test_a.py", [], ["def test_a():", "    \"\"\"", "    Adds.", "    \"\"\"", "    assert True"])
        self.assertEqual(self.severities(docstring), [("HIGH", "empty-assertion")])

    def test_switched_off_test_code(self):
        def wrapped(path, before, body, after):
            lines = ["+" + x for x in before] + [" " + x for x in body] + ["+" + x for x in after]
            return "\n".join([f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}", f"@@ -1,{len(body)} +1,{len(lines)} @@", *lines, ""])
        body = ["  expect(a()).toBe(1)", "  expect(b()).toBe(2)"]
        self.assertEqual(self.severities(wrapped("a.test.ts", ["  /*"], body, ["  */"])), [("HIGH", "weakened-test")])
        self.assertEqual(self.severities(wrapped("a.test.ts", ["  return"], body, [])), [("HIGH", "weakened-test")])
        self.assertEqual(self.severities(wrapped("a.test.ts", ["  /*", "  Checks both.", "  */"], body, [])), [])
        self.assertEqual(self.severities(wrapped("a.test.ts", ["  if (x) {", "    return", "  }"], body, [])), [])

    def test_vaguer_assertions_are_medium(self):
        for path, old, new in (("a.test.ts", "expect(order).toEqual(full)", "expect(order).toBeDefined()"),
                               ("tests/test_a.py", "    assert f(1) == 2", "    assert f(1) is not None")):
            with self.subTest(path=path):
                self.assertEqual(self.severities(file_diff(path, [old], [new])), [("MEDIUM", "vaguer-assertion")])
        self.assertEqual(self.severities(file_diff("a.test.ts", ["expect(a).toEqual(b)"], ["expect(c).toBeDefined()"])), [])

    def test_new_and_conditional_skips_are_medium(self):
        new = file_diff("tests/test_a.py", [], ["@pytest.mark.skip", "def test_new():", "    assert f()"])
        conditional = file_diff("a_test.go", [], ["\tif testing.Short() {", "\t\tt.Skip()", "\t}"])
        for diff in (new, conditional):
            self.assertEqual((self.rules(diff), self.rules(diff, "HIGH")), (["skipped-test"], []))
        existing = "\n".join(["diff --git a/tests/test_a.py b/tests/test_a.py", "--- a/tests/test_a.py", "+++ b/tests/test_a.py",
                              "@@ -4,2 +4,3 @@", "+@pytest.mark.skip", " def test_old():", "     assert f()", ""])
        self.assertEqual(self.rules(existing, "HIGH"), ["skipped-test"])

    def test_two_line_swallowed_errors(self):
        for path, lines in (("src/a.py", ["    except Exception:", "        pass"]), ("src/a.ts", ["  } catch (e) {", "  }"])):
            with self.subTest(path=path):
                self.assertEqual(self.rules(file_diff(path, [], lines)), ["swallowed-error"])

    def test_rust_unit_tests_inside_src(self):
        diff = file_diff("src/lib.rs", ["        assert_eq!(f(), 1);"], ["        f();"])
        self.assertEqual(self.rules(diff), [], "an assertion in production code is not a test")
        self.assertEqual(self.rules(diff.replace(" @@\n", " @@ mod tests {\n"), "HIGH"), ["weakened-test"])
        self.assertEqual(self.rules(file_diff("src/lib.rs", [], ["    #[ignore]"])), ["skipped-test"])

    def test_renames_that_switch_a_check_off(self):
        rename = "diff --git a/{0} b/{1}\nsimilarity index 100%\nrename from {0}\nrename to {1}\n"
        self.assertEqual(self.rules(rename.format("tests/test_pay.py", "tests/pay_old.py")), ["disabled-test-file"])
        self.assertEqual(self.rules(rename.format(CI, CI + ".off")), ["removed-ci"])
        self.assertEqual(self.rules(rename.format("tests/test_pay.py", "tests/unit/test_pay.py")), [])

    def test_test_deleted_with_its_code_is_medium(self):
        gone = lambda path, line: file_diff(path, [line]).replace(f"+++ b/{path}", "+++ /dev/null")
        test = gone("tests/test_pay.py", "    assert pay() == 1")
        self.assertEqual(self.rules(test, "HIGH"), ["weakened-test"])
        both = gone("src/pay.py", "x = 1") + test
        self.assertEqual((self.rules(both), self.rules(both, "HIGH")), (["test-removed-with-code"], []))

    def test_control_characters_do_not_shift_lines(self):
        diff = file_diff("tests/test_a.py", [], ["x = '\f\v\u2028'", "pytestmark = pytest.mark.skip"])
        findings, _ = self.tool.analyze(self.tool.parse(diff))
        self.assertEqual([(f["rule"], f["line"]) for f in findings], [("skipped-test", 2)])

    def test_moved_test_is_not_a_loss(self):
        diff = file_diff("tests/test_a.py", ["    assert f() == 1"]) + file_diff("tests/test_b.py", [], ["    assert f() == 1"])
        self.assertEqual(self.rules(diff), ["moved-test"])

    def test_allow_needs_a_reason(self):
        with_reason = file_diff("src/a.ts", [], ["// @ts-ignore integrity-allow: vendor bug"])
        without = file_diff("src/a.ts", [], ["// @ts-ignore integrity-allow:"])
        self.assertEqual(self.rules(with_reason), [])
        self.assertEqual(self.rules(without), ["suppressed-check"])

    def test_real_repository_from_a_subdirectory(self):
        write(self.root, {"src/a.ts": "export const a = 1\n", "tests/a.test.ts": "it('a', () => {\n  expect(a).toBe(1)\n})\n"})
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        clean = self.script("diff-integrity", "check_diff.py")
        self.assertEqual((clean.returncode, clean.stdout.strip()), (0, "no changes to inspect"))
        (self.root / "tests/a.test.ts").unlink()
        write(self.root, {"tests/new file.test.ts": "it.only('b', () => {})\n"})
        path = SKILLS / "diff-integrity" / "scripts" / "check_diff.py"
        result = subprocess.run([sys.executable, str(path)], cwd=self.root / "src", capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("weakened-test", result.stdout)
        self.assertIn("tests/new file.test.ts:1  [focused-test]", result.stdout)

    def test_unreadable_input_is_not_a_pass(self):
        cut = file_diff("a.py", [], ["x = 1"]).replace("+1,1", "+1,4")
        write(self.root, {"x.diff": "hello\n", "empty.diff": "", "cut.diff": cut})
        for name in ("x.diff", "empty.diff", "cut.diff", "missing.diff"):
            with self.subTest(name=name):
                self.assertEqual(self.script("diff-integrity", "check_diff.py", "--patch", name).returncode, 2)
        bad = self.script("diff-integrity", "check_diff.py", "--exclude", "(")
        self.assertEqual((bad.returncode, "Traceback" in bad.stderr), (2, False))

    @unittest.skipUnless(BASH, "bash is required")
    def test_ci_entry_point(self):
        entry = [BASH, (SKILLS / "diff-integrity" / "scripts" / "ci.sh").as_posix()]
        write(self.root, {"tests/a.test.ts": "it('a', () => {\n  expect(a).toBe(1)\n})\n"})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        self.git("checkout", "-qb", "topic")
        write(self.root, {"tests/a.test.ts": "it.skip('a', () => {\n  expect(a).toBe(1)\n})\n"})
        self.git("commit", "-qam", "skip")
        summary = self.root.parent / (self.root.name + "-summary.md")
        self.addCleanup(lambda: summary.unlink(missing_ok=True))
        for extra, code in (({"BASE": "main"}, 1), ({"BASE": "main", "EXCLUDE": "^tests/"}, 0), ({"BASE": "gone"}, 2), ({}, 2)):
            env = {**os.environ, "GITHUB_STEP_SUMMARY": summary.as_posix(), "DEPENDENCIES": "true", **extra}
            env = {k: v for k, v in env.items() if k in extra or k not in ("BASE", "BASE_REF", "EXCLUDE")}
            with self.subTest(env=extra):
                result = subprocess.run(entry, cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertIn("skipped-test", summary.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
