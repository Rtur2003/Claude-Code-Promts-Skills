"""Tests for the GitHub Action: inputs, the runner behind them, annotations, job summary, and SARIF. No network."""

import json
import os
import re
import subprocess
import sys
import unittest

from test_hooks import BASH
from test_scripts import ROOT, SKILLS, TempCase, load, write

ENTRY = SKILLS / "diff-integrity" / "scripts" / "ci.sh"
RUNNER = SKILLS / "diff-integrity" / "scripts" / "ci.py"
SETTINGS = ("BASE", "BASE_REF", "CHECKS", "STRICT", "EXCLUDE", "FAIL_ON_ALLOW", "GITHUB_EVENT_PATH", "ANNOTATIONS", "SARIF_FILE", "DEPENDENCIES", "PRIVATE", "OSV",
            "GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY")
TEST = "it('a', () => {\n  expect(a).toBe(1)\n})\n"


class ActionFile(unittest.TestCase):
    def test_every_input_reaches_the_script(self):
        text = (ROOT / "action.yml").read_text(encoding="utf-8")
        inputs = re.findall(r"^  ([\w-]+):$", text.split("inputs:")[1].split("\nruns:")[0], re.M)
        self.assertEqual(set(inputs), {"base", "checks", "strict", "exclude", "fail-on-allow", "annotations", "sarif-file", "dependencies", "private", "osv"})
        runner = RUNNER.read_text(encoding="utf-8")
        for name in inputs:
            with self.subTest(name):
                variable = name.upper().replace("-", "_")
                self.assertIn(f"{variable}: ${{{{ inputs.{name} }}}}", text)
                self.assertIn(f'"{variable}"', runner)
        self.assertNotRegex(text.split("run: ")[1], r"\$\{\{", "an input inside the script text could run code")

    def test_core_checks_exist_and_are_described(self):
        table = load("diff-integrity", "ci.py")
        described = (ROOT / "action.yml").read_text(encoding="utf-8")
        for name, path in table.CHECKS.items():
            self.assertIn(name, described)
            self.assertTrue(path.startswith(("skills/", "plugins/")) and f"/{name}/scripts/" in path, path)
        for name in table.DEFAULT.split():
            self.assertTrue((ROOT / table.CHECKS[name]).is_file())


class Runner(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "my repo é"
        write(self.root, {"tests/a.test.ts": TEST, "README.md": "x\n"})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        self.git("checkout", "-qb", "topic")

    def change(self, files):
        write(self.root, files)
        self.git("add", ".")
        self.git("commit", "-qm", "change")

    def run_ci(self, entry=(sys.executable, RUNNER.as_posix()), **settings):
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
        env.update({"BASE": "main", "CHECKS": "diff-integrity", "GITHUB_STEP_SUMMARY": (self.root.parent / "summary.md").as_posix(), **settings})
        result = subprocess.run(entry, cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def summary(self):
        return (self.root.parent / "summary.md").read_text(encoding="utf-8")

    @unittest.skipUnless(BASH, "bash is required")
    def test_the_shell_entry_point_passes_the_exit_code_on(self):
        self.change({"tests/a.test.ts": TEST.replace("it(", "it.skip(")})
        self.assertEqual(self.run_ci((BASH, ENTRY.as_posix())).returncode, 1)
        self.assertEqual(self.run_ci((BASH, ENTRY.as_posix()), BASE="gone").returncode, 2)

    def test_annotations_only_on_github_and_only_when_wanted(self):
        self.change({"tests/a.test.ts": TEST.replace("it(", "it.skip(")})
        marked = self.run_ci(GITHUB_ACTIONS="true").stdout
        self.assertRegex(marked, r"(?m)^::error file=tests/a\.test\.ts,line=1,title=diff-integrity%3A skipped-test::")
        self.assertNotIn("::error", self.run_ci(GITHUB_ACTIONS="true", ANNOTATIONS="false").stdout)
        self.assertNotIn("::", self.run_ci().stdout)

    def test_lines_of_the_pull_request_cannot_give_the_runner_commands(self):
        self.change({"tests/a.test.ts": TEST + "::add-mask::x it.only('b', () => {})\n"})
        lines = self.run_ci(GITHUB_ACTIONS="true").stdout.splitlines()
        stop = next(i for i, line in enumerate(lines) if line.startswith("::stop-commands::"))
        token = lines[stop].split("::")[2]
        planted = next(i for i, line in enumerate(lines) if line.strip().startswith("::add-mask::"))
        self.assertTrue(stop < planted < lines.index(f"::{token}::"))

    def test_the_summary_fence_is_longer_than_any_in_the_report(self):
        self.change({"tests/a.test.ts": TEST + "it.only('b', () => run(`````x`````))\n"})
        self.run_ci()
        fence = re.search(r"^(`+)text$", self.summary(), re.M).group(1)
        self.assertEqual(len(fence), 6)
        self.assertEqual(self.summary().count(f"\n{fence}\n"), 1)

    def test_sarif_is_written_also_when_the_job_fails(self):
        self.change({"tests/a.test.ts": TEST.replace("it(", "it.skip(")})
        result = self.run_ci(SARIF_FILE="out/apei.sarif")
        self.assertEqual(result.returncode, 1)
        data = json.loads((self.root / "out/apei.sarif").read_text(encoding="utf-8"))
        self.assertEqual(data["version"], "2.1.0")
        [run] = data["runs"]
        self.assertEqual(run["results"][0]["ruleId"], "skipped-test")
        place = run["results"][0]["locations"][0]["physicalLocation"]
        self.assertEqual((place["artifactLocation"]["uri"], place["region"]["startLine"]), ("tests/a.test.ts", 1))

    def test_exclude_reaches_every_check(self):
        self.change({"tests/fixtures/x/package.json": '{"dependencies": {"no-such-package-apei": "1.0.0"}}\n'})
        result = self.run_ci(CHECKS="diff-integrity dependency-check", EXCLUDE="^tests/fixtures/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("no-such-package-apei", result.stdout)

    def test_excluded_and_unrelated_changes_pass_but_no_change_does_not(self):
        self.assertEqual(self.run_ci().returncode, 2, "nothing differs from main")
        self.change({"tests/a.test.ts": TEST.replace("it(", "it.skip(")})
        result = self.run_ci(EXCLUDE="^tests/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("nothing in this change concerns this check", result.stdout)

    def test_excluded_files_that_cannot_be_read(self):
        """A project keeps broken fixtures on purpose; `exclude` has to make the job green again."""
        self.change({"e2edata/w/bad.py": "def f(:\n", "e2edata/locales/de.json": "{", "e2edata/locales/en.json": "{}"})
        for check in ("privacy-check", "locale-check"):
            with self.subTest(check):
                self.assertNotEqual(self.run_ci(CHECKS=check).returncode, 0)
                result = self.run_ci(CHECKS=check, EXCLUDE="^e2edata/")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("bad.py", result.stdout)
        self.change({"src/worse.py": "def g(:\n"})
        self.assertEqual(self.run_ci(CHECKS="privacy-check", EXCLUDE="^e2edata/").returncode, 2, "this one is not excluded")

    def test_credentials_stay_out_of_the_log_and_the_summary(self):
        key = "sk-ant-" + "api03-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
        password = "hunter2" + "Xy9Qz"
        self.change({"tests/a.test.ts": TEST + f"it.skip('uses {key}', () => {{}})  // integrity-allow: needs {key}\nit.only('b', () => login('--token={password}'))\n",
                     ".github/workflows/ci.yml": f"on: pull_request\njobs:\n  a:\n    steps:\n      - run: npm test -- --token={password} || true\n"})
        result = self.run_ci(GITHUB_ACTIONS="true", SARIF_FILE="out/apei.sarif")
        self.assertEqual(result.returncode, 1, result.stdout)
        for name, text in (("log", result.stdout + result.stderr), ("summary", self.summary()), ("SARIF", (self.root / "out/apei.sarif").read_text(encoding="utf-8"))):
            with self.subTest(name):
                self.assertNotIn(key, text)
                self.assertNotIn(password, text)
        self.assertIn("***", result.stdout)

    def test_new_allow_marks_are_a_notice_or_a_failure(self):
        self.change({"src/a.ts": "// @ts-ignore integrity-allow: vendor bug\nexport const a = 1\n"})
        self.assertRegex(self.run_ci(GITHUB_ACTIONS="true").stdout, r"(?m)^::notice file=src/a\.ts,line=1,title=diff-integrity%3A new-allow-mark::")
        self.assertEqual((self.run_ci().returncode, self.run_ci(FAIL_ON_ALLOW="true").returncode), (0, 1))

    def test_the_title_of_the_pull_request_is_a_claim(self):
        self.change({"tests/a.test.ts": TEST.replace("toBe(1)", "toBe(2)")})
        write(self.root.parent, {"event.json": json.dumps({"pull_request": {"title": "Fix off-by-one in the cart"}})})
        self.assertEqual(self.run_ci().returncode, 0)
        result = self.run_ci(GITHUB_EVENT_PATH=(self.root.parent / "event.json").as_posix())
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("expected-value-changed", result.stdout)

    def test_strict(self):
        self.change({"src/a.ts": "// @ts-ignore\nexport const a: number = 'x'\n"})
        self.assertEqual((self.run_ci().returncode, self.run_ci(STRICT="true").returncode), (0, 1))

    def test_a_language_without_patterns_is_not_a_pass(self):
        self.change({"spec/pay_spec.lua": "it('pays', function() end)\n"})
        result = self.run_ci()
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("NOT JUDGED: 1 test file(s) in .lua", result.stdout)
        self.assertEqual(self.run_ci(EXCLUDE=r"\.lua$").returncode, 0, "excluding it is a decision")

    def test_wrong_settings_stop_the_run(self):
        self.change({"src/a.ts": "export const a = 1\n"})
        for settings, message in (({"CHECKS": "diff-integrity no-such"}, "unknown check 'no-such'"), ({"EXCLUDE": "("}, "not a valid regular expression"),
                                  ({"STRICT": "yes"}, "must be true or false"), ({"BASE": ""}, "no base"), ({"BASE": "gone"}, "no common history"),
                                  ({"CHECKS": "dependency-check", "DEPENDENCIES": "false"}, "no check is switched on")):
            with self.subTest(settings):
                result = self.run_ci(**settings)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn(message, result.stderr)

    def test_a_check_whose_script_is_missing(self):
        tool = load("diff-integrity", "ci.py")
        tool.CHECKS["ghost"] = "plugins/none/skills/ghost/scripts/ghost.py"
        os.environ["CHECKS"] = "ghost"
        self.addCleanup(os.environ.pop, "CHECKS", None)
        with self.assertRaisesRegex(tool.Stop, "the script of 'ghost' is missing"):
            tool.chosen()

    def test_a_check_that_crashes_is_not_a_pass(self):
        self.change({"src/a.ts": "export const a = 1\n"})
        write(self.root.parent, {"broken.py": "raise SystemExit('boom')\n"})
        tool = load("diff-integrity", "ci.py")
        tool.CHECKS["broken"], tool.ROOT = "broken.py", self.root.parent
        report, code, text = tool.run("broken", "main", "")
        self.assertEqual((code, report.incomplete), (2, True))
        self.assertIn("boom", text)

    def test_private_names_and_osv_are_passed_on(self):
        write(self.root.parent, {"skills/echo.py": "import json, sys\nprint(json.dumps({'tool': 't', 'unit': 'x', 'checked': 1, 'findings': [], 'allowed': [], 'not_checked': [], 'notes': sys.argv[1:]}))\n"})
        tool = load("diff-integrity", "ci.py")
        tool.CHECKS["dependency-check"], tool.ROOT = "skills/echo.py", self.root.parent
        for name, value in (("PRIVATE", "@acme/* internal-*"), ("OSV", "true")):
            os.environ[name] = value
            self.addCleanup(os.environ.pop, name, None)
        report, code, _ = tool.run("dependency-check", "main", "^x/")
        self.assertEqual(code, 0)
        self.assertEqual(report.notes, ["--base", "main", "--format", "json", "--exclude", "^x/", "--private", "@acme/*", "--private", "internal-*", "--osv"])


if __name__ == "__main__":
    unittest.main()
