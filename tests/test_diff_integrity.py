"""Tests for diff-integrity. No network, standard library only."""

import json
import os
import subprocess
import sys
import time
import unittest

from test_scripts import SKILLS, TempCase, load, write

CI, PACKAGE = ".github/workflows/ci.yml", "package.json"


def file_diff(path, removed=(), added=()):
    lines = [f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}", f"@@ -1,{len(removed)} +1,{len(added)} @@"]
    return "\n".join(lines + ["-" + line for line in removed] + ["+" + line for line in added]) + "\n"


def edit(path, before, removed, added, after):
    """A diff whose context is known, unlike file_diff."""
    old, new = len(before) + len(removed) + len(after), len(before) + len(added) + len(after)
    body = [" " + x for x in before] + ["-" + x for x in removed] + ["+" + x for x in added] + [" " + x for x in after]
    return "\n".join([f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}", f"@@ -1,{old} +1,{new} @@", *body]) + "\n"


JOB = ["on: pull_request", "jobs:", "  test:", "    runs-on: ubuntu-latest", "    steps:", "      - uses: actions/checkout@v7"]
RUN = "      - run: npm test"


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
            "fewer assertions in the same test": file_diff("tests/test_a.py", ["    assert a() == 1", "    assert b() == 2"], ["    assert c() == 3"]),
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

    def test_vaguer_assertions(self):
        for path, old, new in (("a.test.ts", "expect(order).toEqual(full)", "expect(order).toBeDefined()"),
                               ("tests/test_a.py", "    assert f(1) == 2", "    assert f(1) is not None")):
            with self.subTest(path=path):
                self.assertEqual(self.severities(file_diff(path, [old], [new])), [("HIGH", "vaguer-assertion")])
        self.assertEqual(self.severities(file_diff("a.test.ts", ["expect(a).toEqual(b)"], ["expect(c).toBeDefined()"])), [("MEDIUM", "vaguer-assertion")])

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

    def test_layout_rules_may_be_silenced(self):
        for line, found in (("import x  # noqa: E402", False), ("u = 'long'  # noqa: E501, E402", False), ("import x  # noqa: F401", True), ("eval(x)  # noqa: E501, S307", True), ("eval(x)  # noqa", True)):
            self.assertEqual("suppressed-check" in self.rules(file_diff("src/a.py", [], [line])), found, line)

    def test_real_repository_from_a_subdirectory(self):
        write(self.root, {"src/a.ts": "export const a = 1\n", "tests/a.test.ts": "it('a', () => {\n  expect(a).toBe(1)\n})\n"})
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        clean = self.script("diff-integrity", "check_diff.py")
        self.assertEqual((clean.returncode, clean.stdout), (2, ""))
        self.assertIn("pass --base", clean.stderr)
        (self.root / "tests/a.test.ts").unlink()
        write(self.root, {"tests/new file.test.ts": "it.only('b', () => {})\n"})
        path = SKILLS / "diff-integrity" / "scripts" / "check_diff.py"
        result = subprocess.run([sys.executable, str(path)], cwd=self.root / "src", capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("weakened-test", result.stdout)
        self.assertIn("tests/new file.test.ts:1  [focused-test]", result.stdout)

    def outcome(self, diff):
        """The highest severity with its rules, such as ("HIGH", {"skipped-test"}), or (None, set())."""
        findings, _ = self.tool.analyze(self.tool.parse(diff))
        top = next((s for s in ("HIGH", "MEDIUM") if any(f["severity"] == s for f in findings)), None)
        return top, {f["rule"] for f in findings if f["severity"] == top}

    def check(self, cases):
        for name, (severity, rule), diff in cases:
            with self.subTest(name):
                self.assertEqual(self.outcome(diff), (severity, {rule} if rule else set()))

    QUIET = (None, None)

    def test_languages_lost_assertion_and_skip(self):
        lost, skipped = ("HIGH", "weakened-test"), ("HIGH", "skipped-test")
        cases = [
            ("Foundry", "test/Pay.t.sol", "    function testPay() public {", "        assertEq(pay.total(), 5);", "        vm.skip(true);", "    }"),
            ("GUT", "test/test_pay.gd", "func test_pay():", "\tassert_eq(total(), 5)", "\tpending('later')", ""),
            ("testthat", "tests/testthat/test-pay.R", 'test_that("pays", {', "  expect_equal(total(1), 5)", '  skip("later")', "})"),
            ("Julia", "test/runtests.jl", '@testset "pay" begin', "    @test total(1) == 5", "    @test_skip total(1) == 5", "end"),
            ("Zig", "src/pay.zig", 'test "pay" {', "    try std.testing.expectEqual(5, total(1));", "    return error.SkipZigTest;", "}"),
            ("Unity C", "test/test_pay.c", "void test_pay(void) {", "    TEST_ASSERT_EQUAL(5, total(1));", "    TEST_IGNORE();", "}"),
            ("GoogleTest", "tests/pay_test.cc", "TEST(Pay, Total) {", "  EXPECT_EQ(total(1), 5);", "  GTEST_SKIP();", "}"),
            ("Catch2", "tests/pay.cpp", 'TEST_CASE("total") {', "  REQUIRE(total(1) == 5);", "  SKIP();", "}"),
            ("NUnit", "Tests/PayTests.cs", "    public void Pays() {", "        Assert.That(Total(1), Is.EqualTo(5));", '        Assert.Ignore("later");', "    }"),
            ("FluentAssertions", "Pay.Tests/Helpers.cs", "    public void Pays() {", "        total.Should().Be(5);", "        Assert.Inconclusive();", "    }"),
        ]
        for name, path, test, assertion, skip, end in cases:
            with self.subTest(name):
                self.assertEqual(self.outcome(edit(path, [test], [assertion], [], [end])), (lost[0], {lost[1]}))
                kept = [assertion, end]
                self.assertEqual(self.outcome(edit(path, [test], [], [skip], kept)), (skipped[0], {skipped[1]}))
                self.assertEqual(self.outcome(edit(path, [test], [], [assertion], kept)), (None, set()), "one more assertion")
        self.check([
            ("Clojure assertion", lost, edit("test/pay_test.clj", ["(deftest pays"], ["  (is (= 5 (total 1))))"], ["  (total 1))"], [])),
            ("Clojure skip", skipped, edit("test/pay_test.clj", [], ["(deftest pays"], ["(deftest ^:skip pays"], ["  (is (= 5 (total 1))))"])),
            ("GoogleTest DISABLED_", skipped, edit("tests/pay_test.cc", [], ["TEST(Pay, Total) {"], ["TEST(Pay, DISABLED_Total) {"], ["  EXPECT_EQ(total(1), 5);", "}"])),
            ("Catch2 hidden tag", skipped, edit("tests/pay.cpp", [], ['TEST_CASE("total", "[pay]") {'], ['TEST_CASE("total", "[.][pay]") {'], ["  REQUIRE(ok());"])),
            ("Swift Testing", skipped, edit("Tests/PayTests.swift", [], ["    @Test func total() {"], ["    @Test(.disabled()) func total() {"], ["        #expect(total(1) == 5)"])),
            ("NUnit attribute", skipped, edit("Tests/PayTests.cs", [], ["    [Test]"], ['    [Test, Ignore("later")]'], ["    public void Pays() {"])),
            ("Zig production code", self.QUIET, edit("src/pay.zig", ["pub fn total() void {"], ["    std.debug.assert(x == 1);"], [], ["}"])),
            ("SwiftUI", self.QUIET, edit("Tests/ViewTests.swift", [], [], ["        Button(\"x\").disabled(true)"], ["}"])),
            ("R on CRAN", ("MEDIUM", "skipped-test"), edit("tests/testthat/test-pay.R", ['test_that("pays", {'], [], ["  skip_on_ci()"], ["  expect_equal(total(1), 5)", "})"])),
        ])

    def test_dbt_data_tests(self):
        model = ["models:", "  - name: orders", "    columns:", "      - name: id"]
        self.check([
            ("tests removed", ("HIGH", "weakened-test"), edit("models/schema.yml", [*model, "        data_tests:", "          - unique"], ["          - not_null"], [], [])),
            ("all tests removed", ("HIGH", "weakened-test"), edit("models/schema.yml", model, ["        tests:", "          - not_null"], [], ["      - name: total"])),
            ("only warns", ("HIGH", "unfailable-step"), edit("models/schema.yml", [*model, "        tests:", "          - unique:"], ["              severity: error"], ["              severity: warn"], [])),
            ("column removed too", self.QUIET, edit("models/schema.yml", model, ["      - name: old", "        tests:", "          - not_null"], [], ["      - name: total"])),
            ("other list", self.QUIET, edit("models/schema.yml", ["models:", "  - name: orders", "    tags:", "      - daily"], ["      - finance"], [], [])),
            ("singular test deleted", ("HIGH", "weakened-test"), file_diff("tests/total_is_positive.sql", ["select 1"]).replace("+++ b/tests/total_is_positive.sql", "+++ /dev/null")),
        ])

    def test_tests_that_the_runner_no_longer_collects(self):
        high = ("HIGH", "uncollected-test")
        self.check([
            ("private name", high, edit("tests/test_a.py", [], ["def test_charge():"], ["def _test_charge():"], ["    assert f() == 5"])),
            ("other verb", high, edit("tests/test_a.py", [], ["def test_charge():"], ["def check_charge():"], ["    assert f() == 5"])),
            ("Go", high, edit("a_test.go", [], ["func TestCharge(t *testing.T) {"], ["func testCharge(t *testing.T) {"], ["\tf(t)"])),
            ("JUnit", high, edit("src/test/java/ATest.java", [], ["    @Test"], [], ["    void charge() {", "        assertEquals(5, f());"])),
            ("Rust", high, edit("tests/a.rs", [], ["#[test]"], [], ["fn charge() {", "    assert_eq!(f(), 5);"])),
            ("renamed test", self.QUIET, edit("tests/test_a.py", [], ["def test_charge():"], ["def test_charge_card():"], ["    assert f() == 5"])),
            ("became a helper", self.QUIET, edit("tests/test_a.py", [], ["def test_charge():"], ["def check_charge():"], ["    assert f() == 5", "def test_all():", "    check_charge()"])),
            ("other annotation", self.QUIET, edit("src/test/java/ATest.java", [], ["    @Test"], ["    @ParameterizedTest"], ["    void charge() {"])),
            ("Go tag", ("HIGH", "skipped-test"), edit("a_test.go", [], [], ["//go:build ignore", ""], ["package a"])),
            ("Go tag with a meaning", ("MEDIUM", "skipped-test"), edit("a_test.go", [], [], ["//go:build integration", ""], ["package a"])),
        ])

    def test_assertions_that_cannot_fail(self):
        high = ("HIGH", "empty-assertion")
        self.check([
            ("or True", high, file_diff("tests/test_a.py", ["    assert r == 5"], ["    assert r == 5 or True"])),
            ("|| true", high, file_diff("a.test.ts", ["  expect(r === 5).toBe(true)"], ["  expect(r === 5 || true).toBe(true)"])),
            ("itself", high, file_diff("a.test.ts", ["  expect(r).toBe(5)"], ["  expect(r).toBe(r)"])),
            ("itself in Python", high, file_diff("tests/test_a.py", ["    assert r == 5"], ["    assert r == r"])),
            ("two literals", high, file_diff("tests/test_a.py", [], ["    assert 5 == 5"])),
            ("C++", high, file_diff("tests/a_test.cc", [], ["  EXPECT_TRUE(true);"])),
            ("a new one with a variable", ("MEDIUM", "empty-assertion"), file_diff("a.test.ts", [], ["  expect(order).toBe(order)"])),
            ("a test of equality", self.QUIET, edit("tests/test_a.py", ["def test_equality():"], [], ["    assert a == a"], [])),
            ("the same call twice", self.QUIET, file_diff("a.test.ts", [], ["  expect(id('x')).toBe(id('x'))"])),
            ("or true in a value", self.QUIET, file_diff("tests/test_a.py", [], ["    assert parse('x or True') == 1"])),
        ])
        body = ["it('a', () => {"], ["  expect(f()).toBe(5)"]
        self.check([
            ("try in Python", ("HIGH", "weakened-test"), edit("tests/test_a.py", ["def test_a():"], ["    assert f() == 5"], ["    try:", "        assert f() == 5", "    except AssertionError:", "        pass"], [""])),
            ("try in JS", ("HIGH", "weakened-test"), edit("a.test.ts", body[0], body[1], ["  try {", "    expect(f()).toBe(5)", "  } catch (e) {", "    console.log(e)", "  }"], ["})"])),
            ("expects a failure", self.QUIET, edit("tests/test_a.py", ["def test_a():"], [], ["    try:", "        assert_ok(1)", "    except AssertionError:", "        pass", "    else:", "        raise ValueError"], [""])),
            ("checks the error", self.QUIET, edit("a.test.ts", body[0], [], ["  try {", "    expect(f()).toBe(5)", "  } catch (e) {", "    expect(e.code).toBe(1)", "  }"], ["})"])),
            ("returns first", ("HIGH", "weakened-test"), edit("tests/test_a.py", ["def test_a():"], [], ["    return"], ["    r = f()", "    assert r == 5"])),
        ])

    def test_more_vague_assertions(self):
        vague = ("MEDIUM", "vaguer-assertion")
        self.check([
            ("anything", ("HIGH", "vaguer-assertion"), file_diff("a.test.ts", ["  expect(r).toEqual(5)"], ["  expect(r).toEqual(expect.anything())"])),
            ("snapshot", vague, file_diff("a.test.ts", ["  expect(r).toBe(5)"], ["  expect(r).toMatchSnapshot()"])),
            ("any error", vague, file_diff("tests/test_a.py", ["    with pytest.raises(PayError):"], ["    with pytest.raises(Exception):"])),
            ("any error in JS", vague, file_diff("a.test.ts", ["  expect(f).toThrow(PayError)"], ["  expect(f).toThrow()"])),
            ("several values", vague, file_diff("tests/test_a.py", ["    assert r == 5"], ["    assert r in (5, 6, None)"])),
            ("tolerance", vague, file_diff("tests/test_a.py", ["    assert r == approx(5, rel=0.01)"], ["    assert r == approx(5, rel=0.3)"])),
            ("fewer digits", vague, file_diff("a.test.ts", ["  expect(r).toBeCloseTo(5, 4)"], ["  expect(r).toBeCloseTo(5, 0)"])),
            ("tighter", self.QUIET, file_diff("tests/test_a.py", ["    assert r == approx(5, rel=0.3)"], ["    assert r == approx(5, rel=0.01)"])),
            ("one argument", self.QUIET, file_diff("a.test.ts", [], ["  expect(f).toHaveBeenCalledWith(expect.anything(), 5)"])),
            ("message named", self.QUIET, file_diff("tests/test_a.py", [], ["    with pytest.raises(Exception, match='declined'):"])),
        ])

    def test_mocked_subject(self):
        mocked = ("MEDIUM", "mocked-subject")
        self.check([
            ("own module", mocked, file_diff("tests/pay.test.ts", [], ['vi.mock("../src/pay", () => ({ total: () => 5 }))'])),
            ("own function", mocked, file_diff("tests/test_pay.py", [], ['@patch("app.pay.charge")', "def test_charge(charge):"])),
            ("a dependency", self.QUIET, file_diff("tests/pay.test.ts", [], ['vi.mock("../src/stripe", () => ({}))'])),
            ("partly", self.QUIET, file_diff("tests/pay.test.ts", [], ['vi.mock("../src/pay", async (importOriginal) => ({ ...(await importOriginal()), now: () => 1 }))'])),
            ("used by the module", self.QUIET, file_diff("tests/test_pay.py", [], ['@patch("app.pay.requests")', "def test_charge(requests):"])),
        ])

    def test_hooks_that_drop_tests(self):
        self.check([
            ("exit status", ("HIGH", "excluded-test"), file_diff("conftest.py", [], ["def pytest_sessionfinish(session):", "    session.exitstatus = 0"])),
            ("filter", ("MEDIUM", "excluded-test"), file_diff("conftest.py", [], ["    items[:] = [i for i in items if 'pay' not in i.name]"])),
            ("fixture", self.QUIET, file_diff("conftest.py", [], ["def items():", "    return [1]"])),
        ])

    def test_ci_steps_that_lose_the_result(self):
        high = ("HIGH", "unfailable-step")
        in_shell = [*JOB, "      - shell: bash"]
        self.check([
            ("pipe to cat", high, edit(CI, JOB, [RUN], [RUN + " | cat"], [])),
            ("pipe to tee", high, edit(CI, JOB, [RUN], [RUN + " | tee log.txt"], [])),
            ("explicit bash", self.QUIET, edit(CI, in_shell, [RUN.replace("- ", "  ")], [RUN.replace("- ", "  ") + " | tee log.txt"], [])),
            ("set pipefail", self.QUIET, edit(CI, [*JOB, "      - run: |", "          set -o pipefail"], ["          npm test"], ["          npm test | tee log.txt"], [])),
            ("pipe into the check", self.QUIET, edit(CI, JOB, [], ["      - run: git ls-files '*.sh' | xargs shellcheck"], [])),
            ("background", high, edit(CI, JOB, [RUN], [RUN + " &"], [])),
            ("background server", self.QUIET, edit(CI, JOB, [], ["      - run: npm start &"], [])),
            ("expression", high, edit(CI, [*JOB, RUN], [], ["        continue-on-error: ${{ true }}"], [])),
            ("matrix value", self.QUIET, edit(CI, [*JOB, RUN], [], ["        continue-on-error: ${{ matrix.experimental }}"], [])),
            ("if: false in front", high, edit(CI, JOB, [RUN], ["      - if: false", "        run: npm test"], [])),
            ("a new step", ("MEDIUM", "unfailable-step"), edit(CI, [*JOB, RUN], [], ["      - run: npm run bench", "        continue-on-error: true"], [])),
            ("an upload", ("MEDIUM", "unfailable-step"), edit(CI, [*JOB, "      - uses: codecov/codecov-action@v5"], [], ["        continue-on-error: true"], [])),
            ("semicolon", high, file_diff(PACKAGE, ['    "test": "vitest run"'], ['    "test": "vitest run; echo done"'])),
            ("two checks", self.QUIET, file_diff(PACKAGE, ['    "test": "vitest run"'], ['    "test": "tsc && vitest run"'])),
        ])

    def test_ci_that_runs_less(self):
        script = lambda old, new: file_diff(PACKAGE, [f'    "test": "{old}"'], [f'    "test": "{new}"'])
        lint = lambda new: file_diff(PACKAGE, ['    "lint": "eslint ."'], [f'    "lint": "{new}"'])
        self.check([
            ("one name", ("HIGH", "narrowed-check"), edit(CI, JOB, [RUN], [RUN + ' -- -t "one"'], [])),
            ("one account", ("HIGH", "narrowed-check"), edit(CI, [*JOB, RUN], [], ["        if: github.actor == 'nobody'"], [])),
            ("a condition", ("MEDIUM", "narrowed-check"), edit(CI, [*JOB, RUN], [], ["        if: github.ref == 'refs/heads/main'"], [])),
            ("a condition on a deployment", self.QUIET, edit(CI, [*JOB, "      - run: ./deploy.sh"], [], ["        if: github.ref == 'refs/heads/main'"], [])),
            ("trigger removed", ("HIGH", "removed-trigger"), edit(CI, [], ["on: pull_request"], ["on: workflow_dispatch"], [*JOB[1:], RUN])),
            ("trigger with braces", ("HIGH", "removed-trigger"), edit(CI, ["on:"], ["  pull_request: {}"], ["  push: {}"], [*JOB[1:], RUN])),
            ("trigger rewritten", self.QUIET, edit(CI, [], ["on: pull_request"], ["on:", "  pull_request:", "  push:"], [*JOB[1:], RUN])),
            ("file excluded", ("HIGH", "excluded-test"), script("vitest run", "vitest run --exclude tests/pay.test.ts")),
            ("changed files", ("MEDIUM", "narrowed-check"), script("vitest run", "vitest run --changed")),
            ("coverage added", self.QUIET, script("vitest run", "vitest run --coverage")),
            ("hidden warnings", ("MEDIUM", "narrowed-check"), lint("eslint . --quiet")),
            ("rewrites", ("MEDIUM", "narrowed-check"), lint("eslint . --fix")),
            ("cache", self.QUIET, lint("eslint . --cache")),
        ])

    def test_a_check_that_moved_is_not_lost(self):
        call = edit(CI, JOB, ["      - run: pytest -q"], ["      - run: ./scripts/ci.sh"], [])
        self.check([
            ("into a script that CI calls", self.QUIET, call + file_diff("scripts/ci.sh", [], ["set -e", "pytest -q"])),
            ("into a script it does not call", ("MEDIUM", "removed-check"), edit(CI, JOB, ["      - run: pytest -q"], [], []) + file_diff("scripts/ci.sh", [], ["pytest -q"])),
            ("into a script the diff does not show", ("MEDIUM", "removed-check"), call),
            ("into a reusable workflow", ("MEDIUM", "removed-check"), edit(CI, JOB, ["      - run: pytest -q"], ["    uses: org/ci/.github/workflows/test.yml@v1"], [])),
            ("replaced by echo", ("HIGH", "removed-check"), edit(CI, [*JOB, "      - run: pytest tests/unit"], ["      - run: pytest tests/api"], ["      - run: echo skipped"], [])),
        ])

    def test_look_alikes_in_configuration(self):
        lines = lambda key: edit(PACKAGE, ["{", f'  "{key}": {{'], ['    "lines": 90'], ['    "lines": 40'], ["  }"])
        self.check([
            ("fit as a function", self.QUIET, file_diff("map.test.ts", [], ['    fit("cover", box)'])),
            ("fit as a test", ("HIGH", "focused-test"), file_diff("map.test.ts", [], ["  fit('covers', async () => {"])),
            ("page size", self.QUIET, lines("pager")),
            ("coverage", ("HIGH", "lowered-threshold"), lines("coverageThreshold")),
        ])
        medium = lambda rule: ("MEDIUM", rule)
        self.check([
            ("eslintignore", medium("suppressed-check"), edit(".eslintignore", ["dist"], [], ["src/pay.ts"], [])),
            ("eslintignore output", self.QUIET, edit(".eslintignore", ["dist"], [], ["build/"], [])),
            ("omit", medium("coverage-exclusion"), edit(".coveragerc", ["[run]"], [], ["omit = src/pay.py"], [])),
            ("omit tests", self.QUIET, edit(".coveragerc", ["[run]"], [], ["omit = */tests/*"], [])),
            ("one flag below strict", medium("strictness-disabled"), edit("tsconfig.json", ['    "strict": true,'], [], ['    "noImplicitAny": false,'], [])),
            ("imports skipped", medium("suppressed-check"), edit("mypy.ini", ["[mypy]"], [], ["follow_imports = skip"], [])),
        ])

    def test_conditions_that_are_always_true(self):
        for path, line in (("a.test.ts", "it.skipIf(true)('x', () => {"), ("a.test.ts", "it.runIf(false)('x', () => {")):
            self.assertEqual(self.outcome(file_diff(path, ["it('x', () => {"], [line])), ("HIGH", {"skipped-test"}))
        marked = edit("tests/test_a.py", [], [], ["@pytest.mark.skipif(True, reason='x')"], ["def test_a():", "    assert f()"])
        self.assertEqual(self.outcome(marked), ("HIGH", {"skipped-test"}))
        one_line = edit("tests/test_a.rb", ["def test_a"], [], ["  skip 'no network' if offline?"], ["  assert f"])
        self.assertEqual(self.outcome(one_line), ("MEDIUM", {"skipped-test"}))

    def test_errors_that_disappear(self):
        quiet = ("MEDIUM", "quiet-error")
        around, end = ["def rate(code):"], ["", "def other():"]
        self.check([
            ("wraps old code", quiet, edit("src/a.py", around, ["    return rates[code]"], ["    try:", "        return rates[code]", "    except KeyError:", "        return None"], end)),
            ("logged and replaced", quiet, edit("src/a.py", around, [], ["    try:", "        return load()", "    except Exception as e:", "        log.warning(e)", "        return []"], end)),
            ("documented", quiet, edit("src/a.py", ["def rate(code):", '    """', "    Raises:", "        KeyError: for an unknown code.", '    """'], [], ["    try:", "        return x[code]", "    except KeyError:", "        return 0"], end)),
            ("JS", quiet, edit("src/a.ts", ["  try {", "    return await load()"], [], ["  } catch (e) {", "    console.error(e)", "    return []", "  }"], ["}"])),
            ("throw became return", quiet, edit("src/a.ts", ["  try {", "    f()", "  } catch (e) {"], ["    throw new PayError(e)"], ["    return null"], ["  }", "}"])),
            ("throw deleted", ("MEDIUM", "swallowed-error"), edit("src/a.ts", ["  try {", "    f()", "  } catch (e) {"], ["    throw e"], [], ["  }", "}"])),
            ("braces on their own lines", ("MEDIUM", "swallowed-error"), edit("src/A.cs", ["    try { F(); }"], [], ["    catch (Exception)", "    {", "    }"], ["}"])),
            ("Go", quiet, edit("a.go", ["func f() (*T, error) {", "\tif err != nil {"], ["\t\treturn nil, err"], ["\t\treturn nil, nil"], ["\t}"])),
            ("Rust", quiet, file_diff("src/a.rs", ["    let r = load()?;"], ["    let r = load().unwrap_or_default();"])),
            ("suppress", ("MEDIUM", "swallowed-error"), file_diff("src/a.py", [], ["    with contextlib.suppress(Exception):"])),
            ("a new narrow handler", self.QUIET, edit("src/a.py", around, [], ["    try:", "        return int(code)", "    except ValueError:", "        return None"], end)),
            ("optional import", self.QUIET, edit("src/a.py", [], ["import yaml"], ["try:", "    import yaml", "except ImportError:", "    yaml = None"], end)),
            ("raised again", self.QUIET, edit("src/a.py", around, [], ["    try:", "        f()", "    except Exception as e:", "        log.error(e)", "        raise"], end)),
            ("the error is returned", self.QUIET, edit("src/a.ts", ["  try {", "    f()"], [], ["  } catch (e) {", "    return { error: e }", "  }"], ["}"])),
            ("a yes-or-no question", self.QUIET, edit("src/a.ts", ["  try {", "    new URL(x)", "    return true"], [], ["  } catch {", "    return false", "  }"], ["}"])),
            ("Go pointer", self.QUIET, edit("a.go", ["func f() *T {", "\tif err != nil {"], [], ["\t\treturn nil"], ["\t}"])),
        ])

    def test_code_that_knows_its_tests(self):
        special = ("MEDIUM", "test-special-case")
        test = file_diff("tests/pay.test.ts", [], ["  expect(total(17)).toBe(4242)"])
        self.check([
            ("environment", special, file_diff("src/pay.ts", [], ['  if (process.env.NODE_ENV === "test") return 5'])),
            ("pytest", special, file_diff("src/pay.py", [], ['    if "pytest" in sys.modules:'])),
            ("one answer", special, file_diff("src/pay.ts", [], ["  if (n === 17) return 4242"]) + test),
            ("an answer no test uses", self.QUIET, file_diff("src/pay.ts", [], ["  if (n === 18) return 4200"]) + test),
            ("a small number", self.QUIET, file_diff("src/pay.ts", [], ["  if (n === 0) return 1"]) + file_diff("tests/pay.test.ts", [], ["  expect(total(0)).toBe(1)"])),
            ("production", self.QUIET, file_diff("src/pay.ts", [], ['  if (process.env.NODE_ENV === "production") return 5'])),
            ("in a test helper", self.QUIET, file_diff("tests/setup.ts", [], ['  if (process.env.NODE_ENV === "test") return 5'])),
        ])

    def test_weakened_protection(self):
        lost = lambda severity: (severity, "weakened-protection")
        resource = ['resource "aws_db_instance" "a" {', "  lifecycle {"]
        container = ["kind: Deployment", "spec:", "  containers:", "    - name: app"]
        permissions = ["on: push", "permissions:"]
        rls = "ALTER TABLE orders DISABLE ROW LEVEL SECURITY;"
        self.check([
            ("prevent_destroy", lost("HIGH"), edit("db.tf", resource, ["    prevent_destroy = true"], [], ["  }", "}"])),
            ("resource removed", lost("MEDIUM"), edit("db.tf", [], [*resource, "    prevent_destroy = true", "  }", "}"], [], ["# end"])),
            ("switched off", lost("HIGH"), edit("db.tf", resource[:1], ["  deletion_protection = true"], ["  deletion_protection = false"], ["}"])),
            ("a variable", lost("MEDIUM"), edit("db.tf", resource[:1], ["  deletion_protection = true"], ["  deletion_protection = var.protect"], ["}"])),
            ("CDK", lost("HIGH"), file_diff("lib/db.ts", ["  removalPolicy: RemovalPolicy.RETAIN,"], ["  removalPolicy: RemovalPolicy.DESTROY,"])),
            ("switched on", self.QUIET, edit("db.tf", resource[:1], ["  deletion_protection = false"], ["  deletion_protection = true"], ["}"])),
            ("moved to another file", self.QUIET, edit("db.tf", [], ['resource "x" "a" {', "  deletion_protection = true", "}"], [], []) + file_diff("data.tf", [], ['resource "x" "a" {', "  deletion_protection = true", "}"])),
            ("a new resource", self.QUIET, file_diff("db.tf", [], ["  deletion_protection = false"])),
            ("row level security", lost("HIGH"), file_diff("supabase/migrations/2.sql", [], [rls])),
            ("row level security, down", self.QUIET, file_diff("migrations/2.down.sql", [], [rls])),
            ("goose down", self.QUIET, file_diff("migrations/2.sql", [], ["-- +goose Up", "SELECT 1;", "-- +goose Down", rls])),
            ("policy dropped", lost("MEDIUM"), file_diff("migrations/2.sql", [], ['DROP POLICY "own rows" ON orders;'])),
            ("policy replaced", self.QUIET, file_diff("migrations/2.sql", [], ['DROP POLICY "own rows" ON orders;', 'CREATE POLICY "own rows" ON orders USING (user_id = auth.uid());'])),
            ("Firebase", lost("HIGH"), file_diff("firestore.rules", ["      allow read: if request.auth != null;"], ["      allow read: if true;"])),
            ("write-all", lost("HIGH"), edit(CI, ["on: push"], ["permissions: read-all"], ["permissions: write-all"], ["jobs:"])),
            ("read to write", lost("MEDIUM"), edit(CI, permissions, ["  contents: read"], ["  contents: write"], ["jobs:"])),
            ("write to read", self.QUIET, edit(CI, permissions, ["  contents: write"], ["  contents: read"], ["jobs:"])),
            ("a new block", self.QUIET, edit(CI, ["on: push"], [], ["permissions:", "  contents: write"], ["jobs:"])),
            ("block removed", lost("MEDIUM"), edit(CI, ["on: push"], ["permissions:", "  contents: read"], [], ["jobs:"])),
            ("root allowed", lost("HIGH"), edit("k8s/app.yaml", [*container, "      securityContext:"], ["        runAsNonRoot: true"], ["        runAsNonRoot: false"], [])),
            ("root line removed", lost("MEDIUM"), edit("k8s/app.yaml", [*container, "      securityContext:"], ["        runAsNonRoot: true"], [], ["        runAsUser: 1000"])),
            ("security context", lost("MEDIUM"), edit("k8s/app.yaml", container, ["      securityContext:", "        runAsNonRoot: true"], [], ["      image: a:1"])),
            ("probe", lost("MEDIUM"), edit("k8s/app.yaml", container, ["      readinessProbe:", "        httpGet:"], [], ["      image: a:1"])),
            ("container removed", self.QUIET, edit("k8s/app.yaml", container, ["    - name: sidecar", "      readinessProbe:", "        httpGet:"], [], [])),
            ("probe changed", self.QUIET, edit("k8s/app.yaml", container, ["      readinessProbe:", "        httpGet:"], ["      readinessProbe:", "        tcpSocket:"], [])),
        ])

    def test_losses_with_another_explanation(self):
        medium = ("MEDIUM", "moved-test")
        both = ["        assert f() == 1", "        assert g() == 2"]
        old_branch = edit("tests/test_a.py", ["def test_a():"], ["    if NEW:", both[0], "    else:", both[1]], ["    assert f() == 1"], [""])
        twin = edit("tests/test_a.py", ["def test_a():"], ["    assert f() == 1"], [], ["    assert f() == 1", ""])
        in_other_test = edit("tests/test_a.py", ["def test_a():"], ["    assert f() == 1"], [], ["", "def test_b():", "    assert f() == 1"])
        helper = edit("src/test/java/ATest.java", ["class ATest {"], ["    private void verifyAll() {", "        verify(a).close();", "    }"], [], ["}"])
        call = file_diff("src/test/java/BTest.java", ["        verifyAll();"], [])
        self.check([
            ("one branch", medium, old_branch), ("a duplicate", medium, twin), ("not a duplicate", ("HIGH", "weakened-test"), in_other_test),
            ("unused helper", medium, helper), ("helper that was called", ("HIGH", "weakened-test"), helper + call),
        ])

    def test_allow_comment_above_the_line(self):
        reason = "        # integrity-allow: this suite is only advisory"
        allowed = edit(CI, [*JOB, RUN], [], [reason, "        continue-on-error: true"], [])
        self.assertEqual(self.outcome(allowed), (None, set()))
        self.assertEqual(self.outcome(allowed.replace("integrity-allow:", "note:"))[0], "HIGH")
        self.assertEqual(self.outcome(allowed.replace("integrity-allow:", "apei-allow:")), (None, set()))

    def test_clean_tree_falls_back_to_the_branch(self):
        write(self.root, {"tests/a.test.ts": "it('a', () => {\n  expect(a).toBe(1)\n})\n"})
        self.git("init", "-q", "-b", "trunk")
        early = self.script("diff-integrity", "check_diff.py")
        self.assertEqual(early.returncode, 2)
        self.assertIn("no commit yet", early.stderr)
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        self.assertIn("no default branch", self.script("diff-integrity", "check_diff.py").stderr)
        # A clone knows its remote's default branch, whatever it is called.
        self.git("update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        self.git("config", "remote.origin.url", "https://example.invalid/x.git")
        self.git("checkout", "-qb", "topic")
        nothing = self.script("diff-integrity", "check_diff.py")
        self.assertEqual((nothing.returncode, nothing.stdout), (2, ""))
        self.assertIn("origin/trunk", nothing.stderr)
        write(self.root, {"tests/a.test.ts": "it.skip('a', () => {\n  expect(a).toBe(1)\n})\n"})
        self.git("commit", "-qam", "skip")
        result = self.script("diff-integrity", "check_diff.py")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertRegex(result.stdout, r"Compared: no uncommitted changes, so 1 commit\(s\) since origin/trunk")
        same = self.script("diff-integrity", "check_diff.py", "--base", "HEAD")
        self.assertEqual(same.returncode, 0, "the comparison worked, and it is empty")
        self.assertIn("nothing in this change concerns this check", same.stdout)
        self.assertEqual(self.script("diff-integrity", "check_diff.py", "--base", "gone").returncode, 2)

    def test_what_was_not_judged_is_said(self):
        lua, code = file_diff("spec/pay_spec.lua", ["  assert.equal(5, f())"], []), file_diff("src/a.ts", [], ["export const a = 1"])
        write(self.root, {"mixed.diff": lua + code, "lua.diff": lua, "a.diff": code})
        run = lambda *args: self.script("diff-integrity", "check_diff.py", "--patch", *args)
        mixed = run("mixed.diff")
        self.assertEqual(mixed.returncode, 0)
        self.assertIn("NOT JUDGED: 1 test file(s) in .lua", mixed.stdout)
        self.assertIn("NOT JUDGED", run("mixed.diff", "--format", "github").stdout)
        self.assertEqual(run("lua.diff").returncode, 2, "nothing at all was judged")
        self.assertNotIn("NOT JUDGED", run("a.diff").stdout)
        everything = run("a.diff", "--exclude", "src")
        self.assertEqual(everything.returncode, 0, "leaving everything out was a decision")
        self.assertIn("nothing is left to check", everything.stdout)

    def test_output_formats(self):
        write(self.root, {"x.diff": file_diff("tests/a b,c.test.ts", ["it('x', f)"], ["it.skip('x', f)"]) + file_diff("src/a.ts", [], ["// @ts-ignore integrity-allow: vendor bug"])})
        run = lambda *args: self.script("diff-integrity", "check_diff.py", "--patch", "x.diff", *args).stdout
        old = json.loads(run("--json"))
        self.assertEqual({"files", "excluded", "findings", "allowed", "failed"} - set(old), set())
        self.assertEqual((old["files"], old["failed"], old["allowed"][0]["reason"]), (2, True, "vendor bug"))
        self.assertEqual({k: old["findings"][0][k] for k in ("severity", "rule", "file", "line")}, {"severity": "HIGH", "rule": "skipped-test", "file": "tests/a b,c.test.ts", "line": 1})
        new = json.loads(run("--format", "json"))
        self.assertEqual((new["checked"], new["findings"][0]["path"], new["allowed"][0]["reason"]), (2, "tests/a b,c.test.ts", "vendor bug"))
        self.assertEqual(json.loads(run("--format", "sarif"))["runs"][0]["results"][0]["level"], "error")
        self.assertIn("::error file=tests/a b%2Cc.test.ts,line=1,", run("--format", "github"))

    def test_context_from_the_whole_file(self):
        """In a repository, a setting far above the change is taken into account."""
        filler = [f"      - run: ./step{i}.sh" for i in range(30)]
        workflow = lambda last: "\n".join(["on: pull_request", "defaults:", "  run:", "    shell: bash", "jobs:", "  test:", "    steps:", *filler, last, ""])
        write(self.root, {CI: workflow(RUN), ".github/workflows/other.yml": "jobs:\n  a:\n    steps:\n      - run: pytest\n"})
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        write(self.root, {CI: workflow(RUN + " | tee log.txt")})
        self.assertEqual(self.script("diff-integrity", "check_diff.py").returncode, 0)
        write(self.root, {CI: workflow("      - run: ./last.py --help")})
        result = self.script("diff-integrity", "check_diff.py", "--strict")
        self.assertIn("other.yml still runs tests" if "other.yml" in result.stdout else "last.py", result.stdout)
        self.assertEqual(result.returncode, 1)

    def test_large_diffs_stay_fast(self):
        tests = [line for i in range(4000) for line in (f"def test_{i}():", f"    r = f({i})", f"    assert r == {i}")]
        write(self.root, {"big.diff": file_diff("tests/test_big.py", [], tests)})
        started = time.monotonic()
        self.assertEqual(self.script("diff-integrity", "check_diff.py", "--patch", "big.diff").returncode, 0)
        self.assertLess(time.monotonic() - started, 20)

    def test_unreadable_input_is_not_a_pass(self):
        cut = file_diff("a.py", [], ["x = 1"]).replace("+1,1", "+1,4")
        write(self.root, {"x.diff": "hello\n", "empty.diff": "", "cut.diff": cut})
        for name in ("x.diff", "empty.diff", "cut.diff", "missing.diff"):
            with self.subTest(name=name):
                self.assertEqual(self.script("diff-integrity", "check_diff.py", "--patch", name).returncode, 2)
        bad = self.script("diff-integrity", "check_diff.py", "--exclude", "(")
        self.assertEqual((bad.returncode, "Traceback" in bad.stderr), (2, False))


if __name__ == "__main__":
    unittest.main()
