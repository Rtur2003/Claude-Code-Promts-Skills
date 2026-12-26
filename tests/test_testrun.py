"""Tests for shared/testrun.py: running a command safely, and judging what its output and its exit code are worth."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "shared"))

import testrun  # noqa: E402

PY = f'"{sys.executable}" -S'
UNITTEST = "-" * 70 + "\nRan {} in 0.001s\n\n{}\n"
NODE = "# tests {}\n# suites 0\n# pass {}\n# fail 0\n# cancelled 0\n# skipped {}\n# todo 0\n"
CARGO = "running {} tests\n\ntest result: ok. {} passed; 0 failed; {} ignored; 0 measured; {} filtered out; finished in 0.00s\n"
DOTNET = "{}!  - Failed:     0, Passed:     {}, Skipped:     {}, Total:     3, Duration: 5 ms - A.Tests.dll (net9.0)\n"
XCTEST = "Test Suite 'All tests' passed at 2026-12-24 10:00:00.000.\n\t Executed {} tests, with {}0 failures (0 unexpected) in 0.001 (0.002) seconds\n"

# Outputs of the runners themselves: pytest 9, unittest 3.11 to 3.13, Jest 30, Vitest 5, Mocha, Node 22, Playwright, AVA, Jasmine, tape, Bats,
# Bun, Deno, Go 1.27, gotestsum, Cargo, nextest, RSpec, Minitest, test-unit, PHPUnit 12, Pest, Maven, Gradle 8, CTest, and prove were run for them.
# .NET (vstest, dotnet/sdk), XCTest, Swift Testing, ExUnit, Dart, GoogleTest, Catch2, and Karma follow the reporters in their source code. The rest is written from memory of their output.
NONE = (
    "collected 0 items\n\n===== no tests ran in 0.01s =====", "no tests ran in 0.00s", "collected 2 items / 2 deselected / 0 selected\n\n===== 2 deselected in 0.01s =====",
    "t.py::test_a\n\n2 tests collected in 0.00s", UNITTEST.format("0 tests", "NO TESTS RAN"), UNITTEST.format("0 tests", "OK"),
    "No tests found, exiting with code 0", "Test Suites: 0 total\nTests:       0 total", "No test files found, exiting with code 0", "\n  0 passing (1ms)\n", "Error: No tests found.",
    NODE.format(0, 0, 0), "ℹ tests 0\nℹ pass 0", "TAP version 13\n1..0\n# Subtest: test/a.test.js\nok 1 - test/a.test.js\n" + NODE.format(1, 1, 0), "1..0",
    "Ran 0 of 2 specs\n0 specs, 0 failures", "Executed 0 of 0 SUCCESS", "The following filters did not match any test files in --cwd=\"/a\"",
    "ok | 0 passed | 0 failed (3ms)", "ok | 0 passed | 0 failed | 2 filtered out (2ms)", "error: No test modules found",
    "?   \tx/a\t[no test files]\nok  \tx/b\t0.003s [no tests to run]", "∅  a (1ms)\n\nDONE 0 tests in 0.001s",
    CARGO.format(0, 0, 0, 2) * 2, "     Summary [   0.000s] 0 tests run: 0 passed, 3 skipped\nerror: no tests to run", "    Finished `test` profile\n  Executable unittests src/lib.rs (target/debug/deps/x-e68)",
    "No examples found.\n\nFinished in 0.0004 seconds\n0 examples, 0 failures", "0 runs, 0 assertions, 0 failures, 0 errors, 0 skips", "No tests executed!", "   INFO  No tests found.",
    "[INFO] No tests to run.\n[INFO] BUILD SUCCESS", "Tests run: 0, Failures: 0, Errors: 0, Skipped: 0", "> Task :compileJava\n> Task :processTestResources NO-SOURCE\n> Task :test NO-SOURCE\nBUILD SUCCESSFUL",
    "No test is available in /a/A.Tests.dll. Make sure that test discoverer & executors are registered", "No test matches the given testcase filter `x` in /a/A.dll", "Test run summary: Zero tests ran - a.dll\n  total: 0\n  failed: 0\n  succeeded: 0\n  skipped: 0",
    XCTEST.format(0, ""), "✔ Test run with 0 tests passed after 0.001 seconds.", "No tests were found!!!", "0 tests, 0 failures", "There are no tests to run", "\nResult: 0 tests\n",
    "All tests have been excluded.\n\nFinished in 0.02 seconds\n2 tests, 0 failures, 2 excluded", "No tests ran.", "[==========] 0 tests from 0 test suites ran. (0 ms total)\n[  PASSED  ] 0 tests.",
    "No test cases matched 'zzz'\n===\nNo tests ran\n", "Can't run because no spec files were found.", "0 scenarios\n0 steps", "No tasks were executed as part of this run.",
)
SKIPPED = (
    "s                                    [100%]\n1 skipped in 0.00s", "=== 2 skipped, 1 warning in 0.01s ===", "s\n" + UNITTEST.format("1 test", "OK (skipped=1)"), "ss\n" + UNITTEST.format("1 test", "OK (skipped=2)"),
    UNITTEST.format("0 tests", "OK (skipped=1)"), "Test Suites: 1 skipped, 0 of 1 total\nTests:       1 skipped, 1 total", " Test Files  1 skipped (1)\n      Tests  2 skipped (2)", "  - a\n\n  0 passing (1ms)\n  1 pending\n",
    "﹣ a (1ms) # SKIP\n" + NODE.format(1, 0, 1).replace("#", "ℹ"), "Running 1 test using 1 worker\n  -  1 a.spec.js:1:47 › a\n\n  1 skipped\n", "  1 test skipped\n", "1 spec, 0 failures, 1 pending spec",
    "TAP version 13\n# SKIP a\n\n1..0\n# tests 0\n# pass  0\n", "1..1\nok 1 a # skip", "1 test, 0 failures, 1 skipped", "\n 0 pass\n 1 skip\n 0 fail\nRan 1 test across 1 file. [21.00ms]", "ok | 0 passed | 0 failed | 1 ignored (4ms)",
    "=== RUN   TestA\n    b_test.go:3: x\n--- SKIP: TestA (0.00s)\nPASS\nok  \tx/b\t0.002s", '{"Action":"skip","Package":"x/b","Test":"TestA","Elapsed":0}\n{"Action":"output","Package":"x/b","Output":"ok  \\tx/b\\t0.002s\\n"}',
    "DONE 1 tests, 1 skipped in 0.000s", CARGO.format(1, 0, 1, 0), "1 example, 0 failures, 1 pending", "1 runs, 0 assertions, 0 failures, 0 errors, 1 skips",
    "1 tests, 0 assertions, 0 failures, 0 errors, 0 pendings, 1 omissions, 0 notifications\n0% passed", "OK, but some tests were skipped!\nTests: 1, Assertions: 0, Skipped: 1.", "  Tests:    1 skipped (0 assertions)",
    "[WARNING] Tests run: 1, Failures: 0, Errors: 0, Skipped: 1, Time elapsed: 0.02 s -- in ATest\n[WARNING] Tests run: 1, Failures: 0, Errors: 0, Skipped: 1", "[INFO] Tests are skipped.",
    DOTNET.format("Skipped", 0, 3), "Test run summary: Passed! - a.dll\n  total: 2\n  failed: 0\n  succeeded: 0\n  skipped: 2", XCTEST.format(2, "2 tests skipped and "), "➜  Test a() skipped.\n✔ Test run with 1 test in 0 suites passed after 0.001 seconds.",
    "100% tests passed, 0 tests failed out of 1\n\nThe following tests did not run:\n\t  1 - a (Skipped)\n\t  2 - d (Disabled)", "2 tests, 0 failures, 2 skipped", "00:00 +0 ~2: All tests skipped.", "Executed 0 of 2 (skipped 2) SUCCESS",
    "[  PASSED  ] 0 tests.\n[  SKIPPED ] 2 tests, listed below:", "t/a.t .. skipped: no\nFiles=1, Tests=0,  0 wallclock secs\nResult: NOTESTS", "[ FAIL 0 | WARN 0 | SKIP 2 | PASS 0 ]", "web:test: Tests:       2 skipped, 2 total\nweb:test: ",
)
RAN = (
    "collected 0 items in x, 3 passed", "1 passed, 1 skipped in 0.02s", "=== 1 error in 0.10s ===", "s.\n" + UNITTEST.format("2 tests", "OK (skipped=1)"),
    "ss.\n" + UNITTEST.format("1 test", "OK (skipped=2)"), "setUpClass (t.S) ... skipped 'no'\ntest_a (t.T.test_a) ... ok\n" + UNITTEST.format("1 test", "OK (skipped=2)"),  # two classes skipped as a whole
    "Tests:       1 skipped, 1 passed, 2 total", "      Tests  1 passed | 1 skipped (2)", "\n  1 passing (3ms)\n  1 pending", NODE.format(2, 1, 1), "✔ a.test.js (36ms)\n" + NODE.format(1, 1, 0),
    "1..2\nok 1 a\nok 2 b # skip x", "2 tests, 0 failures, 1 skipped", "ok | 1 passed | 0 failed | 1 ignored (3ms)", "?   \tx/a\t[no test files]\nok  \tx/c\t0.003s", "ok  \tx/c\t(cached)",
    "--- SKIP: TestA (0.00s)\nok  \tx/b\t0.1s\n--- PASS: TestB (0.00s)\nok  \tx/c\t0.1s", "DONE 3 tests, 2 skipped in 0.029s",
    CARGO.format(2, 1, 1, 0) + "   Doc-tests x\n\n" + CARGO.format(0, 0, 0, 0), CARGO.format(0, 0, 0, 0) + CARGO.format(1, 0, 1, 0) + CARGO.format(1, 1, 0, 0), "     Summary [   0.006s] 1 test run: 1 passed, 2 skipped",
    "2 examples, 0 failures, 1 pending", "0 examples, 0 failures, 1 error occurred outside of examples", "2 runs, 1 assertions, 0 failures, 0 errors, 1 skips", "OK (1 test, 1 assertion)", "Tests: 2, Assertions: 1, Skipped: 1.",
    "  Tests:    1 skipped, 1 passed (1 assertions)", "Tests run: 2, Failures: 0, Errors: 0, Skipped: 1", "> Task :compileTestKotlin NO-SOURCE\n> Task :test\nBUILD SUCCESSFUL", "> Task :app:test NO-SOURCE\n> Task :lib:test UP-TO-DATE",
    "SkipTest > a() SKIPPED\n> Task :test", DOTNET.format("Passed", 3, 0), DOTNET.format("Skipped", 0, 3) + DOTNET.format("Passed", 1, 2), "Total tests: 3\n     Passed: 3\n Total time: 1.0 Seconds",
    "Test summary: total: 3, failed: 0, succeeded: 3, skipped: 0, duration: 1.2s", XCTEST.format(0, "") + "✔ Test run with 3 tests passed after 0.001 seconds.", XCTEST.format(3, "1 test skipped and "),
    "100% tests passed, 0 tests failed out of 2\n\nThe following tests did not run:\n\t  1 - a (Skipped)", "100% tests passed, 0 tests failed out of 3\nNo tests were found!!!", "3 doctests, 1 test, 0 failures, 1 excluded", "Result: 2/3 passed, 1 skipped",
    "00:01 +3 ~1: All tests passed!", "[==========] 3 tests from 1 test suite ran. (0 ms total)\n[  PASSED  ] 3 tests.", "All tests passed (3 assertions in 1 test case)", "Executed 3 of 3 SUCCESS", "All tests successful.\nFiles=2, Tests=2,  0 wallclock secs",
    "Suite result: ok. 3 passed; 0 failed; 0 skipped; finished in 1.2ms", "3 scenarios (3 passed)", "web:test: Tests:       2 passed, 2 total\napi:test: No tests found, exiting with code 0", "packages/a test:       Tests  3 passed (3)",
)
UNKNOWN = ("", "all good", "built, 0 errors", "\n  Skipped: 0\n  Failed: 0\nlinks checked", "  3 skipped\n", "✖ 3 problems (3 errors, 0 warnings)", "12 modules transformed in 0.5s", "0 errors in 0.5s", "3 warnings in 0.2s", "src/a.ts(1,2): error TS2304: x",
           "Success: no issues found in 4 source files", "BUILD SUCCESSFUL in 6s\n> Task :build", "Finished in 0.1 seconds")

WORTHLESS = ("true", "true;", "true && true", "cd . && true", "npm test || (exit 0)", "npm test || /bin/true", "! false", "cat README.md", "echo done", "npm test || true", "npm test | tail -5", "npm test; ls", "npm test &", "git status",
             "bash -c 'npm test | tail -5'", "", "  ", "# done", ":", "/usr/bin/true", "(exit 0)", "{ true; }", "exit 0", "test 1 = 1", "[ 1 ]", "[[ yes ]]", "sudo true", "FOO=1 true", "python3 -c 'pass'", "python -c \"\"", "node -e ''",
             "cat a | head -3", "ls", "git log --oneline -3", "sh -c true", "sh -c 'exit 0'", "touch done.txt", "mkdir -p out && echo ok", "node a.js; node b.js", "sleep 5 && date", "git add -A", "set -e; true", "! node a.js",
             "while true; do npm test; sleep 1; done")
PROOFS = ("npm test", "npm test || exit", "npm test || exit 1", "npm run build && npm test", "bash -c 'set -o pipefail; npm test | tail -5'", "curl -s localhost | grep -q ok", 'node -e "a(); b()"', "git diff --exit-code", "git diff --quiet HEAD",
          "test -f README.md", "[ -s out.txt ]", "ls dist/app.js", "grep -q x README.md", "! grep -rq TODO src", "command -v node", "cd app && npm test", "cd app; npm test", "set -e; a; b", "python3 -c \"import app\"", "test \"$(cat v)\" = 2", "[ $X = 1 ]",
          "cat a | grep -q b", "diff a b", "jq -e .x a.json", "docker compose up -d && npm test", "for f in *.sh; do bash -n $f || exit 1; done", "! test -e old.py", "[ ! -d x ]", "make", "true && npm test", "echo start && ./run.sh",
          "npm test > log; code=$?; cat log; exit $code", "trap 'rm x' EXIT; npm test", "export A=1; npm test")


class DidAnyTestRun(unittest.TestCase):
    def test_no_test(self):
        for text in NONE:
            self.assertEqual(testrun.nothing_ran(text), "no tests ran", text)

    def test_every_test_skipped(self):
        for text in SKIPPED:
            self.assertEqual(testrun.nothing_ran(text), "every test was skipped", text)

    def test_something_ran(self):
        for text in RAN:
            self.assertEqual(testrun.nothing_ran(text), "", text)
            self.assertGreater(testrun.tests_in(text)[0], 0, text)

    def test_nobody_can_tell(self):
        for text in UNKNOWN:
            self.assertEqual(testrun.nothing_ran(text), "", text)
            self.assertEqual(testrun.tests_in(text)[0], 0, text)

    def test_one_suite_that_ran_is_enough(self):
        for empty in (*NONE[1:12], *SKIPPED[:12]):
            self.assertEqual(testrun.nothing_ran(f"{empty}\n3 passed in 0.1s\n{empty}"), "", empty)

    def test_colors_and_carriage_returns(self):
        self.assertEqual(testrun.nothing_ran("\x1b[0m\x1b[32mok\x1b[0m | 0 passed | 0 failed \x1b[38;5;245m(3ms)\x1b[0m"), "no tests ran")
        self.assertEqual(testrun.nothing_ran("00:00 +0: loading\r00:01 +3: All tests passed!\r\n"), "")

    def test_long_output_stays_fast(self):
        started = time.monotonic()
        for text in ("\n" * 500_000, "a:" * 200_000, "1 passed, " * 40_000, "12" * 200_000, "2026-12-24 INFO request 12 served in 0.3s status 200\n" * 8_000, "us" * 200_000):
            testrun.nothing_ran(text)
            testrun.excerpt(text, 15)
        for text in ("curl -u a " * 20_000, "--token" * 30_000, "a://b" * 40_000, "tokenpassword" * 15_000):
            testrun.mask_command(text)
        self.assertLess(time.monotonic() - started, 20)


class WhatACommandProves(unittest.TestCase):
    def test_worthless(self):
        for command in WORTHLESS:
            self.assertTrue(testrun.worthless(command), command)

    def test_proofs(self):
        for command in PROOFS:
            self.assertIsNone(testrun.worthless(command), command)

    def test_credentials(self):
        key = "sk-" + "ant-api03-" + "a1" * 12
        for command, expected in (
            ("npm test -- --token=hunter2", "npm test -- --token=***"), ("deploy --password hunter2 --dry-run", "deploy --password *** --dry-run"), ("API_KEY=abc123 npm test", "API_KEY=*** npm test"),
            ("curl -u me:pw http://x", "curl -u me:*** http://x"), ("curl -H 'Authorization: Bearer abc.def' x", "curl -H 'Authorization: Bearer ***' x"), ("migrate postgres://u:pw@h/db", "migrate postgres://u:***@h/db"),
        ):
            self.assertEqual(testrun.mask_command(command), expected)
        self.assertNotIn("a1a1", testrun.mask_command(f"ask --with {key}"))
        for command in ("API_KEY=$KEY npm test", "npm test -- --token=$TOKEN", "npm run test:token", "login --token-file x", "pytest -k password", "gh auth login --with-token", "run --max-tokens 100", "git clone https://github.com/a/b"):
            self.assertEqual(testrun.mask_command(command), command)


class Excerpt(unittest.TestCase):
    TAP = ("TAP version 13\n" + "".join(f"# Subtest: fine {n}\nok {n} - fine {n}\n  ---\n  duration_ms: 1.2\n  type: 'test'\n  ...\n" for n in range(1, 9))
           + "# SyntaxError: The requested module '../src/cart.js' does not provide an export named 'vat'\n#     at ModuleJob._instantiate (node:internal/modules/esm/module_job:226:21)\n"
           "# Subtest: test/vat.test.js\nnot ok 9 - test/vat.test.js\n  ---\n  duration_ms: 48.1\n  failureType: 'testCodeFailure'\n  error: 'test failed'\n  code: 'ERR_TEST_FAILURE'\n  ...\n1..9\n" + NODE.format(9, 8, 0) + "# duration_ms 60.1\n")

    def test_the_reason_and_not_the_footer(self):
        shown = testrun.excerpt(self.TAP, 15)
        self.assertIn("does not provide an export named", shown)
        self.assertIn("not ok 9", shown)
        for noise in ("duration_ms", "# cancelled", "# todo"):
            self.assertNotIn(noise, shown)
        self.assertLessEqual(len(shown.split("\n")), 15 + 6)

    def test_an_early_reason_in_a_long_output(self):
        shown = testrun.excerpt("start\nTypeError: x is undefined\n" + "working\n" * 5000 + "done: 1 failed", 12)
        self.assertIn("TypeError: x", shown)
        self.assertIn("done: 1 failed", shown)

    def test_short_output_stays_whole(self):
        self.assertEqual(testrun.excerpt("a\n\n---\nb\n", 15), "a\n\n---\nb")
        self.assertNotIn("hunter2x", testrun.excerpt("PASSWORD=hunter2x", 15))


class Running(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def script(self, text):
        (self.folder / "a.py").write_text(text, encoding="utf-8")
        return f"{PY} a.py"

    def test_result(self):
        done = testrun.run(self.script("import os, sys\nsys.stdout.reconfigure(encoding='utf-8')\nprint('ş', os.environ['CI'])\nprint('no tests ran in 0.1s', file=sys.stderr)\nsys.exit(3)"), self.folder, 30)
        self.assertEqual((done.code, done.left, done.flooded, done.empty), (3, False, False, "no tests ran"))
        self.assertIn("true", done.text)

    def test_timeout(self):
        started = time.monotonic()
        done = testrun.run(self.script("import time\nprint('x', flush=True)\ntime.sleep(60)"), self.folder, 4)
        self.assertEqual((done.code, done.flooded, done.text.strip()), (None, False, "x"))
        self.assertLess(time.monotonic() - started, 20)

    def test_endless_output_is_stopped(self):
        started = time.monotonic()
        done = testrun.run(self.script("while True: print('y' * 99)"), self.folder, 60, limit=3_000_000)
        self.assertEqual((done.code, done.flooded), (None, True))
        self.assertLess(time.monotonic() - started, 30)
        self.assertLess(len(done.text), testrun.HEAD + testrun.TAIL + 200)

    def test_a_suite_in_the_middle_of_a_long_output_counts(self):
        text = "print('first')\nfor part in ('no tests ran in 0.1s', '{}', 'no tests ran in 0.1s'):\n    for _ in range(25000): print('z' * 60)\n    print(part)\n"
        done = testrun.run(self.script(text.format("3 passed in 0.1s")), self.folder, 60)
        self.assertEqual((done.code, done.empty), (0, ""))
        self.assertTrue(done.text.startswith("first"))
        self.assertIn("bytes left out", done.text)
        self.assertEqual(testrun.run(self.script(text.format("nothing")), self.folder, 60).empty, "no tests ran")

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_a_stopped_script_leaves_nothing_running(self):
        driver = f"import sys\nsys.path.insert(0, {str(ROOT / 'shared')!r})\nimport signal, testrun\nfor number in (1, 2, 15): signal.signal(number, signal.SIG_DFL)  # a shell starts background jobs with SIGINT ignored\ntestrun.stop_on_signals()\ntestrun.run('echo $$ > pid; sleep 47.31', '.', 60)\n"
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(number):
                (self.folder / "pid").unlink(missing_ok=True)
                process = subprocess.Popen([sys.executable, "-c", driver], cwd=self.folder, stderr=subprocess.DEVNULL)
                until = time.monotonic() + 15
                while not ((self.folder / "pid").exists() and (self.folder / "pid").read_text().strip()) and time.monotonic() < until:
                    time.sleep(0.02)
                shell = int((self.folder / "pid").read_text())
                process.send_signal(number)
                self.assertNotEqual(process.wait(timeout=15), 0)
                until = time.monotonic() + 5
                while self.group_lives(shell) and time.monotonic() < until:
                    time.sleep(0.02)
                self.assertFalse(self.group_lives(shell))

    @staticmethod
    def group_lives(leader):
        listed = subprocess.run(["ps", "-A", "-o", "pgid=,stat="], capture_output=True, text=True).stdout
        return any(line.split()[0] == str(leader) and not line.split()[1].startswith("Z") for line in listed.splitlines() if line.strip())

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_an_ignored_signal_stays_ignored(self):
        saved = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        others = {name: signal.getsignal(getattr(signal, name)) for name in ("SIGINT", "SIGTERM")}
        try:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)  # another test in this process may have set the handler already
            testrun.stop_on_signals()
            self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
            self.assertNotEqual(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)
        finally:
            signal.signal(signal.SIGHUP, saved)
            for name, handler in others.items():
                signal.signal(getattr(signal, name), handler)


if __name__ == "__main__":
    unittest.main()
