"""Tests for the flaky-check skill of the quality pack."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write

FOLDER = Path(__file__).resolve().parent.parent / "plugins" / "apei-quality" / "skills" / "flaky-check" / "scripts"


def load():
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("quality_repeat_tests", FOLDER / "repeat_tests.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))


tool = load()
# Fails on the runs whose number is in the first argument, and writes a JUnit file when told to.
FAKE = """
import pathlib, sys
state = pathlib.Path("count.txt")
number = int(state.read_text()) + 1 if state.exists() else 1
state.write_text(str(number))
bad = number in [int(n) for n in sys.argv[1].split(",") if n]
if len(sys.argv) > 2:
    fail = f'<failure message="expected 3 but got {number} at 0x7f{number}a"/>' if bad else ""
    pathlib.Path(sys.argv[2]).write_text(f'<testsuites><testsuite><testcase classname="pay" name="steady"/>'
        f'<testcase classname="pay" name="late">{fail}</testcase><testcase name="off"><skipped/></testcase></testsuite></testsuites>')
print("1 failed" if bad else "2 passed")
sys.exit(bad)
"""


class Arithmetic(unittest.TestCase):
    def test_wilson_against_known_values(self):
        # Newcombe (1998), Statistics in Medicine 17:857, table I, method 3
        for failures, runs, low, high in ((81, 263, 0.2553, 0.3662), (15, 148, 0.0624, 0.1605), (0, 20, 0.0, 0.1611), (1, 29, 0.0061, 0.1718)):
            found = tool.wilson(failures, runs)
            self.assertAlmostEqual(found[0], low, 4)
            self.assertAlmostEqual(found[1], high, 4)
        self.assertEqual(tool.wilson(5, 5)[1], 1.0)

    def test_runs_needed(self):
        for rate, runs in ((0.05, 59), (0.01, 299), (0.5, 5), (1, 1)):
            self.assertEqual(tool.runs_needed(rate), runs)
            self.assertGreaterEqual(1 - (1 - rate) ** runs, 0.95)
            self.assertTrue(runs == 1 or 1 - (1 - rate) ** (runs - 1) < 0.95)

    def test_messages_are_grouped(self):
        self.assertEqual(tool.kind("got 12 at 0x7fa1"), tool.kind("got 9 at 0x81cc"))
        self.assertNotEqual(tool.kind("got 12"), tool.kind("timed out"))


class Repeat(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "my projekt ü"
        write(self.root, {"fake.py": FAKE})

    def check(self, failing, *args, junit=False, command=None):
        (self.root / "count.txt").unlink(missing_ok=True)
        command = command or f'"{sys.executable}" -S fake.py "{failing}"' + (" out.xml" if junit else "")
        return call_main(tool, "--root", self.root, "--cmd", command, *(["--junit", "*.xml"] if junit else []), *args)

    def test_flaky_command(self):
        status, output = self.check("2,5", "--runs", "8")
        self.assertEqual(status, 1, output)
        self.assertIn("[flaky-command] The command failed in 2 of 8 runs (25%; 95% interval 7.1% to 59%)", output)
        self.assertIn("11 runs without a failure", output)
        self.assertIn("1 failed", output)

    def test_flaky_test_is_named(self):
        status, output = self.check("2,5", "--runs", "6", junit=True)
        self.assertEqual(status, 1, output)
        self.assertIn("[flaky-test] pay.late failed in 2 of 6 runs", output)
        self.assertIn("expected <n> but got <n> at <id>", output)
        self.assertNotIn("steady", output)
        self.assertNotIn("different ways", output)

    def test_steady_failure_is_not_called_flaky(self):
        status, output = self.check("1,2,3", "--runs", "3")
        self.assertEqual(status, 1, output)
        self.assertIn("[always-fails] The command failed in all 3 runs", output)
        status, output = self.check("1,2,3", "--runs", "3", junit=True)
        self.assertIn("[always-fails] pay.late failed in all 3 runs", output)
        self.assertNotIn("flaky-", output.split("flaky-check:")[0])

    def test_enough_runs_or_not(self):
        status, output = self.check("", "--runs", "3")
        self.assertEqual(status, 2, output)
        self.assertIn("not enough runs. No failure in 3 runs. That still allows a failure rate of up to 56%", output)
        self.assertIn("takes 59 runs", output)
        status, output = self.check("", "--rate", "0.5")
        self.assertEqual(status, 0, output)
        self.assertIn("No failure in 5 runs", output)
        status, output = self.check("", "--rate", "0.5", "--time", "0")
        self.assertEqual(status, 2, output)
        self.assertIn("after 1 of 5", output)

    def test_seed(self):
        by_seed = f'"{sys.executable}" -S -c "import sys; print(\'1 failed\'); sys.exit({{seed}} in (4, 6))"'
        status, output = self.check("", "--runs", "7", command=by_seed)
        self.assertEqual(status, 1, output)
        self.assertIn("Failed with seed 4, 6.", output)
        self.assertIn("Seed 4 failed again in 3 of 3 extra runs", output)
        self.assertIn("4 in (4, 6)", output)
        status, output = self.check("", "--runs", "3", command=f'"{sys.executable}" -S fake.py 2 && echo {{seed}}')
        self.assertIn("Seed 2 failed again in only 0 of 3 extra runs", output)

    def test_a_command_that_hides_its_exit_code(self):
        failing = f'"{sys.executable}" -S fake.py "1,2"'
        for command in (failing + " | tail -1", failing + " || true", failing + "; echo {seed}"):
            with self.subTest(command):
                status, output = self.check("", "--runs", "2", command=command)
                self.assertEqual(status, 2, output)
                self.assertIn("a failure of it would not show", output)
                self.assertFalse((self.root / "count.txt").exists())
        self.assertEqual(self.check("", "--runs", "2", command=failing + " && echo {seed}")[0], 1)

    def test_timeout_counts_as_failure(self):
        slow = f'"{sys.executable}" -S -c "import time; time.sleep(9)"'
        status, output = self.check("", "--runs", "1", "--timeout", "1", command=slow)
        self.assertEqual(status, 1, output)
        self.assertIn("1 of these runs hit the limit of 1s", output)

    def test_could_not_tell(self):
        for text, reason in (("ok  \tx/pay\t(cached)", "-count=1"), ("> Task :test UP-TO-DATE", "Gradle skipped"), ("collected 0 items", "no tests ran"),
                             ("cache hit, replaying logs", "--force"), ("0 examples, 0 failures", "no tests ran"), ("> Task :test NO-SOURCE", "no tests ran"),
                             ("running 0 tests\n\ntest result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 9 filtered out", "no tests ran"), ("2 skipped in 0.1s", "every test was skipped")):
            with self.subTest(reason):
                write(self.root, {"say.py": f"print({text!r})\n"})
                status, output = self.check("", "--runs", "2", command=f'"{sys.executable}" -S say.py')
                self.assertEqual(status, 2, output)
                self.assertIn(reason, output)
        status, output = self.check("", "--runs", "3", command=f'"{sys.executable}" -S -c "import sys; print(\'no tests ran in 0.1s\'); sys.exit(5)"')
        self.assertEqual(status, 2, output)  # not "a broken test or a bug"
        self.assertIn("exit 5, but its output says: no tests ran", output)
        write(self.root, {"old.xml": "<testsuite/>"})
        import os
        os.utime(self.root / "old.xml", (1, 1))
        status, output = self.check("", "--rate", "0.5", "--junit", "old.xml")
        self.assertEqual(status, 2, output)
        self.assertIn("old.xml was not written by this run", output)
        self.assertEqual(self.check("", "--runs", "1", command="no-such-program-here")[0] in (1, 2), True)

    def test_a_failure_without_tests_after_good_runs_is_flaky(self):
        script = "import pathlib, sys\nold = pathlib.Path('n').exists()\npathlib.Path('n').write_text('x')\nprint('no tests ran in 0.1s' if old else '1 passed in 0.1s')\nsys.exit(5 * old)\n"
        write(self.root, {"late.py": script})
        status, output = self.check("", "--runs", "2", command=f'"{sys.executable}" -S late.py')
        self.assertEqual(status, 1, output)
        self.assertIn("[flaky-command]", output)

    def test_endless_output(self):
        status, output = self.check("", "--runs", "1", "--timeout", "60", command=f'"{sys.executable}" -S -c "while True: print(chr(121) * 9999)"')
        self.assertEqual(status, 2, output)
        self.assertIn("printed more than", output)

    def test_json_and_plan(self):
        status, output = self.check("1", "--runs", "2", "--format", "json")
        self.assertEqual(json.loads(output)["findings"][0]["rule"], "flaky-command")
        status, output = call_main(tool, "--plan", "--rate", "0.01")
        self.assertEqual(status, 0)
        self.assertIn("299 runs", output)
        with self.assertRaises(SystemExit):
            call_main(tool, "--plan", "--rate", "5")


if __name__ == "__main__":
    unittest.main()
