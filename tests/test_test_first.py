"""Tests for test-first: which changed files count as tests. The runs themselves are tested in test_workflow_scripts.py."""

import shutil
import sys
import unittest

from test_scripts import TempCase, load, write

tool = load("test-first", "prove_test.py")


class TestPaths(unittest.TestCase):
    def test_tests_of_each_ecosystem(self):
        for path in ("app/src/androidTest/java/x/Flow.kt", "app/src/testDebug/java/x/Helper.kt", "integration_test/app_flow.dart", "cypress/support/commands.ts", "src/login.cy.ts",
                     "MyApp.Tests/Helpers/Builder.cs", "src/MyApp.UnitTests/Fake.cs", "MyAppTests/Helper.swift", "MyAppUITests/Launch.swift", "t/01-basic.t", "t/lib/more.t",
                     "features/pay.feature", "features/step_definitions/pay.rb", "test_player.gd", "scenes/test_enemy.gd", "src/Pay.t.sol", "checks/run.bats", "src/__snapshots__/a.snap",
                     "tests/testthat/test-pay.R", "test_uart.c", "lib/pay_test.exs", "src/a.e2e.ts", "src/PayTests.fs", "pay.spec.js", "src/testFixtures/Data.kt"):
            self.assertTrue(tool.TEST_PATH.search(path), path)

    def test_code_with_similar_names(self):
        for path in ("src/latest/a.ts", "src/contest/main.go", "lib/attest/sign.rs", "src/protest.gd", "app/src/main/java/x/Flow.kt", "src/Contests/List.cs", "src/fastest.R", "src/greatest/a.c",
                     "t/template.html", "src/feature.ts", "features/pay.ts", "src/testing.ts", "src/Token.sol", "src/scy.ts", "src/legacy.ts", "Latest.fs", "src/manifest.gd", "MyApp/Helper.cs",
                     "scripts/bats.sh", "src/snap.ts", "src/Testimonials/a.tsx", "ui/components/testRun/Issue.vue", "models/payments/test_payment.rb"):
            self.assertFalse(tool.TEST_PATH.search(path), path)


class SomethingIsMissing(unittest.TestCase):
    """Without the change, the first group fails before any assertion, the second one because of the behavior."""

    def test_missing(self):
        for text in (
            "SyntaxError: The requested module '../src/cart.js' does not provide an export named 'vat'", "SyntaxError: Named export 'vat' not found. The requested module './cart.js' is a CommonJS module",
            "SyntaxError: Export named 'vat' not found in module '/a/cart.ts'.", 'No matching export in "src/cart.ts" for import "vat"', "TypeError: (0 , _cart.vat) is not a function", "TypeError: Cart is not a constructor",
            "ReferenceError: vat is not defined", "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/a/b.js'", "Failed to resolve import \"./cart\" from \"src/a.test.ts\"",
            "vat.test.ts(1,9): error TS2305: Module '\"./cart\"' has no exported member 'vat'.", "TS2339 [ERROR]: Property 'vat' does not exist on type 'Cart'.", "error TS2554: Expected 1 arguments, but got 2.",
            "error[E0599]: no method named `deposit` found for struct `A` in the current scope", "error[E0432]: unresolved import `x::vat`", "error[E0061]: this function takes 1 argument but 2 arguments were supplied",
            "./a_test.go:3:31: A{}.V undefined (type A has no field or method V)", "./a_test.go:3:5: undefined: Vat", "FAIL\tx [build failed]",
            "[ERROR] COMPILATION ERROR :\n[ERROR] CartTest.java:[2,43] cannot find symbol", "CartTest.java:2: error: cannot find symbol", "> Task :compileTestKotlin FAILED\ne: CartTest.kt:3:9 Unresolved reference 'vat'.",
            "CartTests.cs(9,18): error CS1061: 'Cart' does not contain a definition for 'Vat'", "error CS1501: No overload for method 'Vat' takes 2 arguments", "error CS0246: The type or namespace name 'Cart' could not be found",
            "Error: Call to undefined method Cart::vat()", 'Error: Class "App\\Cart" not found', "Error: Unknown named parameter $vip", "ArgumentCountError: Too few arguments to function Cart::vat()",
            "NoMethodError: undefined method `vat' for an instance of Cart", "NameError: uninitialized constant Cart", "cannot load such file -- ./cart", "ArgumentError: wrong number of arguments (given 2, expected 1)",
            "** (UndefinedFunctionError) function Cart.vat/1 is undefined or private", "** (CompileError) test/cart_test.exs:4: undefined function vat/1", "error: undefined variable \"vat\"",
            "AttributeError: module 'pay' has no attribute 'fee'", "TypeError: fee() got an unexpected keyword argument 'vip'", "TypeError: fee() takes 1 positional argument but 2 were given", "error: cannot find 'vat' in scope",
            "a.c:3:5: error: implicit declaration of function 'vat'", "undefined reference to `vat'", "Error: The method 'vat' isn't defined for the class 'Cart'.",
        ):
            self.assertTrue(tool.MISSING.search(tool.NIL.sub("", text)), text)

    def test_behavior(self):
        for text in (
            "AssertionError: 2 != 4", "error: '3 == 6'\n  name: 'AssertionError'\n  expected: 6\n  actual: 3", "expect(received).toBe(expected) // Object.is equality\n\nExpected: 6\nReceived: 3",
            "assertion `left == right` failed\n  left: 1\n right: 2", "--- FAIL: TestV (0.00s)\n    a_test.go:4: got 1, want 2", "org.opentest4j.AssertionFailedError: expected: <3> but was: <1>", "Assert.Equal() Failure: Values differ",
            "Failed asserting that 1 matches expected 2.", "Expected: 3\n  Actual: 1", "NoMethodError: undefined method `name' for nil", "** (ExUnit.AssertionError)\nAssertion with == failed\n  left:  1\n  right: 2",
            "XCTAssertEqual failed: (\"1\") is not equal to (\"2\")", "ZeroDivisionError: division by zero", "Error: Test timed out in 5000ms.",
        ):
            self.assertFalse(tool.MISSING.search(tool.NIL.sub("", text)), text)


class Kinds(TempCase):
    def repository(self, old, new):
        write(self.root, old)
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        write(self.root, new)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_a_test_without_an_assertion_is_no_strong_proof(self):
        self.repository({"package.json": '{"type":"module"}', "src/cart.js": "export const a = 1;\n"},
                        {"src/cart.js": "export const a = 1;\nexport function vat(x) { return x * 0.19; }\n",
                         "test/vat.test.js": 'import { test } from "node:test";\nimport { vat } from "../src/cart.js";\ntest("vat", () => { vat(3); });\n'})
        result = self.script("test-first", "prove_test.py", "--cmd", "node --test test/vat.test.js")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PROVEN, weakly", result.stdout)
        self.assertIn("does not provide an export named 'vat'", result.stdout)
        self.assertNotIn("# cancelled", result.stdout)

    def test_a_warning_in_both_runs_does_not_weaken_the_proof(self):
        test = "print(\"optional: No module named 'fast', Cannot find module fast\")\nimport pay\nassert pay.fee(2) == 4, 'fee is wrong'\nprint('1 passed')\n"
        self.repository({"pay.py": "def fee(x):\n    return x\n"}, {"pay.py": "def fee(x):\n    return x * 2\n", "test_pay.py": test})
        result = self.script("test-first", "prove_test.py", "--cmd", f'"{sys.executable}" test_pay.py')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PROVEN: the tests fail", result.stdout)

    def test_a_command_that_hides_its_exit_code(self):
        self.repository({"pay.py": "def fee(x):\n    return x\n"}, {"pay.py": "def fee(x):\n    return x * 2\n", "test_pay.py": "import pay\nassert pay.fee(2) == 4\nprint('1 passed')\n"})
        for command in ("pytest -q test_pay.py | tail -3", "pytest -q test_pay.py || true", "pytest -q test_pay.py; echo done"):
            result = self.script("test-first", "prove_test.py", "--cmd", command)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("would not show", result.stdout)
        result = self.script("test-first", "prove_test.py", "--cmd", f'cd . && "{sys.executable}" test_pay.py')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_only_skipped_tests(self):
        test = "import unittest\n\nclass T(unittest.TestCase):\n    @unittest.skip('later')\n    def test_a(self):\n        pass\n"
        self.repository({"pay.py": "a = 1\n"}, {"pay.py": "a = 2\n", "test_pay.py": test})
        result = self.script("test-first", "prove_test.py", "--cmd", f'"{sys.executable}" -m unittest test_pay')
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("every test was skipped", result.stdout)

    def test_a_helper_in_a_test_project_is_no_code_change(self):
        write(self.root, {"src/App/Pay.cs": "a\n"})
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        write(self.root, {"App.Tests/Builder.cs": "b\n", "App.Tests/PayTests.cs": "c\n"})
        result = self.script("test-first", "prove_test.py", "--cmd", "dotnet test")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("only tests changed", result.stdout)


if __name__ == "__main__":
    unittest.main()
