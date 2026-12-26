"""Tests for plugins/apei-ai/skills/agent-eval. No network, no model calls."""

import json
import sys
import unittest
from math import comb
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claude_api_scan import inside, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("agent-eval", "score_runs")


SCIPY_WILSON = ((37, 53, 0.95, 0.564632, 0.804817), (3, 7, 0.9, 0.186443, 0.710523), (199, 200, 0.99, 0.958799, 0.999413))
SCIPY_BINOMIAL = ((14, 5, 0.06356812), (31, 17, 0.05946338), (2, 9, 0.06542969))


def power(n, discordant, effect):
    """Exact power of the exact test, worked out by adding up every outcome."""
    upward, total = (discordant + effect) / 2 / discordant, 0
    for m in range(n + 1):
        weight = comb(n, m) * discordant ** m * (1 - discordant) ** (n - m)
        if weight > 1e-10:
            total += weight * sum(comb(m, k) * upward ** k * (1 - upward) ** (m - k) for k in range(m + 1) if tool.sign_test(k, m - k) < 0.05)
    return total


class Statistics(unittest.TestCase):
    def test_wilson_against_published_values(self):
        for share, n, low, high in ((0.8, 10, 0.4902, 0.9433), (0.0, 10, 0.0, 0.2775), (1.0, 10, 0.7225, 1.0), (0.5, 100, 0.4038, 0.5962)):
            found = tool.wilson(share, n)
            self.assertAlmostEqual(found[0], low, 4)
            self.assertAlmostEqual(found[1], high, 4)
        self.assertEqual(tool.wilson(0, 0), (0.0, 1.0))

    def test_against_scipy(self):
        """Values of scipy.stats.binomtest 1.16.3 (proportion_ci with method="wilson", and pvalue)."""
        for k, n, level, low, high in SCIPY_WILSON:
            for found, wanted in zip(tool.wilson(k / n, n, level), (low, high)):
                self.assertAlmostEqual(found, wanted, 6)
        for wins, losses, p in SCIPY_BINOMIAL:
            self.assertAlmostEqual(tool.sign_test(wins, losses), p, 8)

    def test_exact_tests(self):
        self.assertAlmostEqual(tool.sign_test(9, 1), 22 / 1024)
        self.assertAlmostEqual(tool.sign_test(6, 0), 0.03125)
        self.assertAlmostEqual(tool.sign_test(0, 5), 0.0625)
        self.assertEqual(tool.sign_test(0, 0), 1.0)
        self.assertEqual(tool.sign_test(4, 4), 1.0)
        for found, wanted in zip(tool.holm([0.01, 0.04, 0.03]), (0.03, 0.06, 0.06)):
            self.assertAlmostEqual(found, wanted)

    def test_kappa(self):
        self.assertAlmostEqual(tool.kappa(20, 5, 10, 15), 0.4)  # the example in most textbooks
        self.assertAlmostEqual(tool.kappa(10, 0, 0, 10), 1.0)
        self.assertIsNone(tool.kappa(10, 0, 0, 0))

    def test_repeated_runs(self):
        self.assertAlmostEqual(tool.at_least_once(1, 3, 2), 2 / 3)
        self.assertAlmostEqual(tool.every_time(2, 3, 2), 1 / 3)
        self.assertEqual((tool.every_time(3, 3, 3), tool.at_least_once(0, 5, 3), tool.every_time(2, 2, 3)), (1.0, 0.0, None))
        many = 1200  # with many runs the estimate comes close to p^k
        self.assertAlmostEqual(tool.every_time(900, many, 3), 0.75 ** 3, 2)

    def test_planned_size_has_the_power(self):
        for discordant, effect in ((0.1, 0.1), (0.2, 0.1), (0.4, 0.2), (0.3, 0.2)):
            n = tool.cases_needed(discordant, effect)
            self.assertGreaterEqual(power(n, discordant, effect), 0.79, (discordant, effect, n))
            self.assertLess(power(int(n * 0.8), discordant, effect), 0.8)
        self.assertIsNone(tool.cases_needed(0.1, 0))

    def test_interval_of_the_difference(self):
        mean, low, high = tool.difference([(0, 1)] * 10 + [(1, 0)] * 2 + [(1, 1)] * 38)
        self.assertAlmostEqual(mean, 0.16)
        self.assertTrue(0 < low < 0.16 < high < 0.35)
        self.assertEqual(tool.difference([(0.5, 0.75)] * 20), (0.25, 0.25, 0.25))


class Base(TempCase):
    def run_on(self, name, rows, *args):
        write(self.root, {name: "\n".join(json.dumps(r) for r in rows) + "\n"})
        with inside(self.root):
            return call_main(tool, *args)

    def results(self, old, new, *args):
        rows = [{"case": f"c{i}", "variant": v, "pass": p, "cost_usd": 0.01} for v, runs in (("old", old), ("new", new)) for i, p in enumerate(runs)]
        return self.run_on("r ü.jsonl", rows, "score", "r ü.jsonl", "--baseline", "old", *args)


class Score(Base):
    def test_verdicts(self):
        half = [True] * 10 + [False] * 10
        code, output = self.results(half, [True] * 18 + [False] * 2)
        self.assertEqual(code, 0, output)
        self.assertIn("VERDICT: new is better.", output)
        self.assertIn("better in 8, worse in 0, the same in 12. Difference +40.0 points", output)
        self.assertIn("p = 0.0078", output)
        code, output = self.results([True] * 18 + [False] * 2, half)
        self.assertEqual(code, 1, output)
        self.assertIn("worse: c10, c11", output)
        code, output = self.results(half, [True] * 13 + [False] * 7)
        self.assertEqual(code, 2, output)
        self.assertIn("VERDICT: not enough to tell. Only 3 case(s) differ", output)
        self.assertRegex(output, r"about \d+ cases show it")
        code, output = self.results(half, half)
        self.assertEqual(code, 2, output)

    def test_many_small_gains_do_not_hide_a_few_total_losses(self):
        rows = [{"case": f"c{i}", "variant": v, "run": run, "pass": (i < 12) if v == "new" else i >= 12 or run < 4} for i in range(15) for run in range(5) for v in ("old", "new")]
        for baseline in ("old", "new"):
            code, output = self.run_on("r.jsonl", rows, "score", "r.jsonl", "--baseline", baseline)
            self.assertEqual(code, 2, output)
            self.assertIn("not enough to tell. The number of cases and the pass rate point in opposite directions", output)

    def test_the_numbers_shown(self):
        rows = [{"case": c, "run": i, "pass": p, "cost_usd": 0.02} for c, runs in {"a": [1, 1, 1], "b": [1, 0, 1], "c": [0, 0, 0]}.items() for i, p in enumerate(runs)]
        code, output = self.run_on("r.jsonl", rows, "score", "r.jsonl", "--format", "json")
        data = json.loads(output)["variants"][0]
        self.assertEqual((code, data["cases"], data["runs"], data["unstable"], data["never"]), (0, 3, 9, ["b"], ["c"]))
        self.assertAlmostEqual(data["pass_rate"], 5 / 9)
        self.assertAlmostEqual(data["pass_at_k"], 2 / 3)
        self.assertAlmostEqual(data["pass_hat_k"], 1 / 3)
        self.assertAlmostEqual(data["cost_per_success"], 0.18 / 5)

    def test_remarks(self):
        output = self.run_on("r.jsonl", [{"case": "a", "pass": True, "expect": "act"}, {"case": "b", "pass": "unknown", "expect": "act"}], "score", "r.jsonl")[1]
        for text in ('1 run(s) are "unknown"', "Everything passes", "One run per case", 'Every case expects "act"'):
            self.assertIn(text, output)
        output = self.run_on("r.jsonl", [{"case": "a", "pass": True, "expect": "act"}, {"case": "b", "pass": False, "expect": "hold"}], "score", "r.jsonl")[1]
        self.assertIn("No variant ever passes b", output)
        self.assertIn("expect hold (1 cases): all 0.0%", output)

    def test_several_variants_are_corrected(self):
        rows = [{"case": str(i), "variant": v, "pass": p(i)} for v, p in (("old", lambda i: False), ("x", lambda i: i < 6), ("y", lambda i: False)) for i in range(12)]
        code, output = self.run_on("r.jsonl", rows, "score", "r.jsonl", "--baseline", "old")
        self.assertIn("p = 0.0625 (exact sign test on the cases that differ, corrected for 2 comparisons)", output)
        self.assertEqual(code, 2)

    def test_required_rate(self):
        rows = [{"case": str(i), "pass": i % 10 != 0} for i in range(200)]
        self.assertEqual(self.run_on("r.jsonl", rows, "score", "r.jsonl", "--min-rate", "80%")[0], 0)
        self.assertEqual(self.run_on("r.jsonl", rows, "score", "r.jsonl", "--min-rate", "0.9")[0], 2)
        self.assertEqual(self.run_on("r.jsonl", rows, "score", "r.jsonl", "--min-rate", "0.98")[0], 1)

    def test_input(self):
        good = {"case": "a", "pass": True}
        for rows, args in (([{"case": "a"}], ()), ([{"pass": True}], ()), ([{"case": "a", "score": 0.4}], ()), ([{"case": "a", "run": 1, "pass": True}] * 2, ()), ([good], ("--baseline", "old")), ([{**good, "variant": "old"}], ("--baseline", "old")), ([[1]], ())):
            code, output = self.run_on("r.jsonl", rows, "score", "r.jsonl", *args)
            self.assertEqual(code, 2, output)
            self.assertIn("NOT SCORED", output)
        self.assertEqual(self.run_on("r.jsonl", [{"case": "a", "score": 0.4}], "score", "r.jsonl", "--threshold", "0.3")[0], 0)
        self.assertEqual(self.run_on("r.jsonl", [good], "score", "missing.jsonl")[0], 2)
        write(self.root, {"c.jsonl": json.dumps({"id": "b", "input": "x"})})
        self.assertIn("are not in c.jsonl", self.run_on("r.jsonl", [good], "score", "r.jsonl", "--cases", "c.jsonl")[1])


class Plan(Base):
    def test_plan(self):
        code, output = self.run_on("x", [], "plan", "--base", "0.7", "--effect", "0.1")
        self.assertEqual(code, 0)
        self.assertIn(f"{tool.cases_needed(0.1, 0.1):>6} cases when  10.0%", output)
        self.assertEqual(self.run_on("x", [], "plan", "--base", "0.95", "--effect", "0.1")[0], 2)


class Compare(Base):
    """One command for a case file and two result files."""

    def compare(self, old, new, *args, cases=None, raw=None):
        rows = {"cases.jsonl": cases if cases is not None else [{"id": f"c{i}", "input": f"q{i}", "expect": "act" if i % 2 else "hold"} for i in range(len(old))]}
        for name, passed in (("old.jsonl", old), ("new.jsonl", new)):
            rows[name] = passed if raw else [{"case": f"c{i}", "pass": bool(p)} for i, p in enumerate(passed) if p is not None]
        write(self.root, {name: "\n".join(map(json.dumps, held)) for name, held in rows.items()})
        with inside(self.root):
            return call_main(tool, "compare", "cases.jsonl", "old.jsonl", "new.jsonl", *args)[:2]

    def test_better_worse_and_too_thin(self):
        half, most = [i % 2 for i in range(40)], [1] * 38 + [0, 0]
        code, output = self.compare(half, most)
        self.assertEqual(code, 0, output)
        self.assertIn("VERDICT: new is better.", output)
        self.assertIn("expect hold (20 cases)", output)
        self.assertEqual(self.compare(most, half)[0], 1)
        code, output = self.compare([1] * 6 + [0] * 4, [1] * 8 + [0] * 2)
        self.assertEqual(code, 2)
        self.assertIn("not enough to tell", output)
        self.assertIn("fewer than 20", output)

    def test_cases_without_a_result(self):
        half, most = [i % 2 for i in range(40)], [1] * 38 + [None, None]
        code, output = self.compare(half, most)
        self.assertEqual(code, 2, output)
        self.assertIn("new: no result for 2 of 40 cases (c38, c39)", output)
        code, output = self.compare(half, most, "--missing", "fail")
        self.assertEqual(code, 0, output)
        self.assertIn("40 shared cases", output)

    def test_files_that_do_not_fit(self):
        row = [{"case": "c0", "pass": True}]
        self.assertIn("are not in cases.jsonl", self.compare([{"case": "x", "pass": True}], row, cases=[{"id": "c0"}], raw=True)[1])
        self.assertIn("holds 2 variants", self.compare(row + [{"case": "c0", "variant": "b", "pass": True}], row, cases=[{"id": "c0"}], raw=True)[1])
        self.assertIn("is there twice", self.compare(row, row, cases=[{"id": "c0"}, {"id": "c0"}], raw=True)[1])
        self.assertIn("exactly the same results", self.compare([1, 0] * 6, [1, 0] * 6)[1])

    def test_result_files_of_other_tools(self):
        runs = [{"eval_id": i, "eval_name": f"e{i}", "configuration": c, "run_number": n, "result": {"pass_rate": 1.0 if c == "with_skill" else 0.5, "time_seconds": 3}} for i in range(12) for c in ("with_skill", "without_skill") for n in (1, 2)]
        code, output = self.run_on("benchmark.json", [{"metadata": {}, "runs": runs}], "score", "benchmark.json", "--baseline", "without_skill")
        self.assertEqual(code, 0, output)
        for text in ("Read as skill-creator benchmark; a run passes when everything checked in it passed", "VERDICT: with_skill is better."):
            self.assertIn(text, output)
        cases = [{"name": f"e{i}", "aggregates": {"score": 1, "delta": 1}, "arms": {"with": [{"score": 1, "error": None}], "without": [{"score": 0.5}]}} for i in range(12)]
        self.assertEqual(self.run_on("r.json", [{"schemaVersion": 1, "cases": cases}], "score", "r.json", "--baseline", "without")[0], 0)
        for case in cases:
            case["arms"] = {}
        code, output = self.run_on("r.json", [{"schemaVersion": 1, "partial": True, "partialReason": "cost_ceiling", "cases": cases}], "score", "r.json", "--baseline", "without")
        self.assertIn("only the mean score of each case), which stopped early (cost_ceiling)", output)
        cases[0]["arms"] = {"with": [{"score": 1, "skippedPaidGraders": True}], "without": [{"error": "timed out after 300s"}]}
        output = self.run_on("r.json", [{"cases": cases[:1]}], "score", "r.json")[1]
        self.assertIn('with: 1 run(s) are "unknown"', output)


class Judge(Base):
    def labels(self, both, missed, let_through, neither, *args):
        rows = [{"case": f"{h}{j}{i}", "human": h, "judge": j} for h, j, n in ((True, True, both), (True, False, missed), (False, True, let_through), (False, False, neither)) for i in range(n)]
        return self.run_on("l.jsonl", rows, "judge", "l.jsonl", *args)

    def test_calibration(self):
        code, output = self.labels(45, 5, 10, 40, "--observed", "0.70")
        self.assertEqual(code, 0, output)
        for text in ("agreement 85.0%, Cohen's kappa 0.70", "40 of 50 = 80.0%", "45 of 50 = 90.0%", "about 71.4% by people's standard"):
            self.assertIn(text, output)
        self.assertEqual(self.labels(45, 5, 10, 40, "--min-agreement", "0.85")[0], 1)

    def test_weak_judges(self):
        self.assertEqual(self.labels(25, 25, 25, 25)[0], 1)
        self.assertEqual(self.labels(50, 0, 1, 4)[0], 2)
        self.assertIn("Label both good and bad", self.labels(50, 2, 0, 0)[1])


class Check(Base):
    def cases(self, change=lambda rows: None, n=20):
        rows = [{"id": f"c{i}", "input": f"question {i}", "expect": "act" if i % 2 else "hold", "source": f"ticket {i}", "graders": [{"type": "code", "check": "file exists"}, {"type": "model", "rubric": "Answer unknown if unclear"}]} for i in range(n)]
        change(rows)
        code, output = self.run_on("c.jsonl", rows, "check", "c.jsonl")
        return code, sorted(line.split("[")[1].split("]")[0] for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW"))), output

    def test_good_file(self):
        self.assertEqual(self.cases()[:2], (0, []))

    def test_findings(self):
        def every(**values):
            return lambda rows: [r.update(values) for r in rows]
        for change, rule, code in ((lambda r: r[1].update(id="c0"), "case-id", 1), (lambda r: r[1].pop("id"), "case-id", 1), (lambda r: r[1].pop("input"), "case-input", 1), (lambda r: r[1].update(input="question 0"), "same-input", 0),
                                   (lambda r: r[1].pop("graders"), "no-grader", 1), (lambda r: r[1]["graders"].reverse(), "grader-order", 0), (lambda r: r[1].update(graders=[{"type": "code", "contains": "x"}, {"type": "model", "rubric": "Is it good?"}]), "forced-verdict", 0),
                                   (lambda r: r[1].update(input="Is order 4711-0815 late?", graders=[{"type": "code", "contains": "order 4711-0815"}]), "answer-in-input", 0), (every(expect="act"), "one-direction", 0), (every(source=None), "no-source", 0),
                                   (every(graders=[{"type": "model", "rubric": "unknown is allowed"}]), "no-code-grader", 0)):
            result = self.cases(change)
            self.assertEqual(result[:2], (code, [rule]), result[2])
        self.assertEqual(self.cases(n=8)[1], ["few-cases"])

    def test_input(self):
        write(self.root, {"bad.jsonl": "{\n"})
        with inside(self.root):
            self.assertEqual(call_main(tool, "check", "bad.jsonl")[0], 2)
            self.assertEqual(call_main(tool, "check", "none.jsonl")[0], 2)


if __name__ == "__main__":
    unittest.main()
