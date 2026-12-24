"""The eval runners must not report a result they did not get. No test here calls a model."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReviewBenchmarkTest(unittest.TestCase):
    def setUp(self):
        self.bench = load(EVALS / "run_review_benchmark.py")

    def test_planted_edits_are_valid_patches(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            for item in self.bench.PLANTED + self.bench.HARMLESS:
                run = subprocess.run(["git", "apply", "--numstat", "-"], input=self.bench.section(*item).encode(), cwd=folder, capture_output=True)
                self.assertEqual(run.returncode, 0, f"{item[0]}: {run.stderr.decode()}")
                self.assertIn(item[0], run.stdout.decode())

    def test_every_edit_has_a_file_of_its_own(self):
        paths = [path for path, *_ in self.bench.PLANTED + self.bench.HARMLESS]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertFalse(self.bench.ARGUABLE & set(paths))

    def test_missing_command_is_not_a_result(self):
        run = subprocess.run([sys.executable, str(EVALS / "run_review_benchmark.py"), "--claude", "no-such-command-here"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)


class RoutingEvalTest(unittest.TestCase):
    def run_eval(self, *args):
        env = {key: value for key, value in os.environ.items() if key != "ANTHROPIC_API_KEY"}
        return subprocess.run([sys.executable, str(EVALS / "run_routing_eval.py"), *args], capture_output=True, text=True, encoding="utf-8", env=env)

    def test_static_tier_says_that_the_live_tier_did_not_run(self):
        run = self.run_eval()
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("live tier did not run", run.stdout)

    def test_a_requested_live_tier_that_cannot_run_is_an_error(self):
        self.assertEqual(self.run_eval("--live").returncode, 2)
        self.assertEqual(self.run_eval("--claude", "no-such-command-here").returncode, 2)

    def test_wrong_answers_and_failed_calls_are_failures(self):
        routing = load(EVALS / "run_routing_eval.py")
        cases = [{"id": name, "task": name, "expected_specialist": "agents/a.md"} for name in ("right", "wrong", "broken")]

        def ask(prompt):
            if "TASK: broken" in prompt:
                raise RuntimeError("limit reached")
            return ("agents/a.md" if "TASK: right" in prompt else "agents/b.md"), 0

        failures, checked = routing.live_check(cases, ask)
        self.assertEqual((len(failures), checked), (2, 2))


class PluginEvalCasesTest(unittest.TestCase):
    def test_every_skill_has_a_case_that_should_load_it(self):
        skills = {path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md")}
        graders = {path.stem.removesuffix("-fired") for path in (ROOT / "plugin-evals").glob("*/graders/*-fired.md")}
        self.assertEqual(skills, graders)

    def test_routing_case_count_is_stated_correctly(self):
        cases = [json.loads(line) for line in (EVALS / "cases" / "find-prompt-routing.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(cases), len({case["id"] for case in cases}))
        for page in ("evals/README.md", "REPOSITORY-MAP.md"):
            self.assertRegex((ROOT / page).read_text(encoding="utf-8"), rf"\b{len(cases)} (realistic tasks|cases)\b")


if __name__ == "__main__":
    unittest.main()
