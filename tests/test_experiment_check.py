"""Tests for plugins/apei-data/skills/experiment-check.

Where the expected numbers come from:
- sample sizes and power: the examples in R's documentation of power.prop.test and power.t.test
- Newcombe interval: Newcombe 1998, "Interval estimation for the difference between independent proportions", example (a), method 10
- group sequential limits: the values of the Lan-DeMets functions for five equal looks that ldbounds and gsDesign print
- distribution values: standard tables. During development all functions were also compared with SciPy 1.16.3 and statsmodels 0.14.6.
"""

import csv
import json
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notebook_check import load
from test_scripts import TempCase, call_main

tool = load("experiment-check", "check_experiment.py")
stats = tool.stats


def out(*args):
    return call_main(tool, *args)


def data(*args):
    code, output = out(*args, "--format", "json")
    return code, json.loads(output)


class Distributions(unittest.TestCase):
    def test_tables(self):
        self.assertAlmostEqual(stats.chi_square_tail(3.841459, 1), 0.05, places=6)
        self.assertAlmostEqual(stats.chi_square_tail(18.307038, 10), 0.05, places=6)
        self.assertAlmostEqual(stats.chi_square_tail(124.342113, 100), 0.05, places=6)
        self.assertAlmostEqual(stats.t_quantile(0.05, 10), 2.228139, places=5)
        self.assertAlmostEqual(stats.t_quantile(0.01, 30), 2.749996, places=5)
        self.assertAlmostEqual(stats.t_two_sided(12.706205, 1), 0.05, places=6)
        self.assertAlmostEqual(stats.beta_lower(2, 3, 0.5), 0.6875)
        self.assertAlmostEqual(stats.beta_lower(5, 1, 0.9), 0.9 ** 5)

    def test_fisher_tea_tasting(self):
        self.assertAlmostEqual(stats.fisher(3, 4, 1, 4), 34 / 70)

    def test_newcombe(self):
        low, high = stats.newcombe(48, 80, 56, 70)  # 56/70 - 48/80
        self.assertEqual((round(low, 4), round(high, 4)), (0.0524, 0.3339))
        low, high = stats.newcombe(0, 10, 0, 10)
        self.assertTrue(-1 <= low < 0 < high <= 1)

    def test_corrections(self):
        values = [0.01, 0.04, 0.03, 0.005]
        for one, two in zip(stats.holm(values), [0.03, 0.06, 0.06, 0.02]):
            self.assertAlmostEqual(one, two)
        for one, two in zip(stats.benjamini_hochberg(values), [0.02, 0.04, 0.04, 0.02]):
            self.assertAlmostEqual(one, two)


class Planning(unittest.TestCase):
    def test_r_examples(self):
        self.assertAlmostEqual(stats.power_proportions(0.5, 0.75, 50, 50), 0.740, places=3)
        self.assertEqual(stats.sample_size(lambda n: stats.power_proportions(0.5, 0.75, n, n), 0.9), 77)  # 76.7
        self.assertAlmostEqual(stats.power_means(1, 1, 20, 20), 0.8690, places=4)
        self.assertEqual(stats.sample_size(lambda n: stats.power_means(1, 1, n, n), 0.9), 23)  # 22.02

    def test_plan(self):
        code, result = data("plan", "--baseline", "4%", "--mde", "10%", "--per-day", "5000")
        self.assertEqual(code, 0)
        n = result["results"]["n_control"]
        self.assertGreaterEqual(stats.power_proportions(0.04, 0.044, n, n), 0.8)
        self.assertLess(stats.power_proportions(0.04, 0.044, n - 1, n - 1), 0.8)
        self.assertEqual(result["results"]["planned_days"] % 7, 0)
        self.assertEqual(data("plan", "--baseline", "0.04", "--mde", "0.4pp")[1]["results"]["n_control"], n)

    def test_smallest_effect_is_the_way_back(self):
        n = data("plan", "--baseline", "4%", "--mde", "0.4pp")[1]["results"]["n_control"]
        self.assertAlmostEqual(data("plan", "--baseline", "4%", "--n", n)[1]["results"]["minimum_detectable_effect"], 0.004, places=5)

    def test_more_arms_need_more_units(self):
        two, four = (data("plan", "--mean", "25", "--sd", "40", "--mde", "abs:1", "--arms", a)[1]["results"]["n_control"] for a in ("2", "4"))
        self.assertGreater(four, two)

    def test_bad_input(self):
        for args in (("--baseline", "4"), ("--baseline", "4%"), ("--baseline", "4%", "--mde", "10"), ("--mean", "3", "--mde", "10%"), ("--baseline", "95%", "--mde", "10%"), ("--baseline", "x", "--mde", "10%")):
            self.assertEqual(out("plan", *args)[0], 2, args)


class Looks(unittest.TestCase):
    def test_published_limits(self):
        shares = [0.2, 0.4, 0.6, 0.8, 1]
        for one, two in zip(stats.bounds(shares), [4.8769, 3.3569, 2.6803, 2.2898, 2.0310]):
            self.assertAlmostEqual(one, two, delta=0.0002)
        for one, two in zip(stats.bounds(shares, spend=stats.spend_pocock), [2.4380, 2.4268, 2.4101, 2.3966, 2.3859]):
            self.assertAlmostEqual(one, two, delta=0.0002)
        self.assertAlmostEqual(stats.bounds([1])[0], 1.959964, places=4)

    def test_false_alarms_by_simulation(self):
        """2,000 tests without any difference, each looked at ten times."""
        generator, looks, runs = random.Random(20261224), 10, 2000
        limits = stats.bounds([n / looks for n in range(1, looks + 1)])
        factors = [stats.always_valid_factor(n / looks) for n in range(1, looks + 1)]
        naive = spending = always = 0
        for _ in range(runs):
            total, zs = 0.0, []
            for n in range(1, looks + 1):
                total += generator.gauss(0, 1)
                zs.append(abs(total) / math.sqrt(n))
            naive += any(z > 1.96 for z in zs)
            spending += any(z > limit for z, limit in zip(zs, limits))
            always += any(z > factor for z, factor in zip(zs, factors))
        self.assertGreater(naive / runs, 0.15)
        self.assertAlmostEqual(spending / runs, 0.05, delta=0.015)
        self.assertLess(always / runs, 0.05)

    def test_early_look(self):
        code, result = data("read", "--control", "480/12000", "--variant", "560/12000", "--look", "2", "--looks", "4", "--planned", "24000")
        self.assertEqual((code, result["verdict"]), (0, "ship decision not supported"))
        code, result = data("read", "--control", "480/12000", "--variant", "640/12000", "--look", "2", "--looks", "4", "--planned", "24000")
        self.assertEqual((code, result["verdict"]), (0, "ship decision supported"))
        code, result = data("read", "--control", "480/12000", "--variant", "560/12000", "--always-valid", "--planned", "24000")
        self.assertEqual((code, result["verdict"]), (0, "ship decision not supported"))
        self.assertEqual(out("read", "--control", "48/1200", "--variant", "56/1200", "--always-valid")[0], 2)


class Reading(unittest.TestCase):
    def verdict(self, *args):
        code, result = data("read", *args)
        self.result = result
        return code, result["verdict"], {f["rule"] for f in result["findings"]}

    def test_supported(self):
        self.assertEqual(self.verdict("--control", "480/12000", "--variant", "560/12000", "--planned", "12000", "--days", "14"), (0, "ship decision supported", set()))
        found = self.result["results"]["comparisons"][0]
        self.assertAlmostEqual(found["p"], 0.0112, places=4)
        self.assertGreater(found["low"], 0)

    def test_the_verdict_promises_no_minimum(self):
        shown = out("read", "--control", "480/12000", "--variant", "560/12000", "--planned", "12000")[1]
        self.assertIn("The cautious end of the interval is +0.15 points", shown)
        self.assertNotIn("at least", shown)
        self.assertNotIn("holds only if", shown)
        self.assertIn("holds only if the sample and the end of the test were fixed", out("read", "--control", "480/12000", "--variant", "560/12000")[1])

    def test_not_supported(self):
        self.assertEqual(self.verdict("--control", "480/12000", "--variant", "500/12000", "--planned", "12000")[:2], (0, "ship decision not supported"))
        self.assertEqual(self.verdict("--control", "560/12000", "--variant", "480/12000", "--planned", "12000")[:2], (0, "ship decision not supported"))
        self.assertEqual(self.verdict("--control", "560/12000", "--variant", "480/12000", "--planned", "12000", "--lower-is-better")[:2], (0, "ship decision supported"))

    def test_do_not_read(self):
        self.assertEqual(self.verdict("--control", "480/12000", "--variant", "600/12000", "--planned", "40000"), (1, "do not read yet", {"too-early"}))
        self.assertEqual(self.verdict("--control", "480/12000", "--variant", "600/11000", "--planned", "11000"), (1, "do not read yet", {"sample-ratio-mismatch"}))
        self.assertEqual(self.verdict("--control", "4320/108000", "--variant", "480/12000", "--planned", "12000", "--expected", "90/10")[0], 0)

    def test_warnings(self):
        self.assertIn("no-plan", self.verdict("--control", "480/12000", "--variant", "560/12000")[2])
        self.assertIn("few-events", self.verdict("--control", "1/20", "--variant", "6/20", "--planned", "20")[2])
        self.assertIn("part-of-a-week", self.verdict("--control", "480/12000", "--variant", "560/12000", "--planned", "12000", "--days", "10")[2])

    def test_several_arms_are_corrected(self):
        one = ("--control", "400/10000", "--variant", "458/10000", "--planned", "10000")
        self.assertEqual(self.verdict(*one)[1], "ship decision supported")
        self.assertEqual(self.verdict(*one, "--variant", "405/10000", "--variant", "410/10000")[1], "ship decision not supported")

    def test_means(self):
        self.assertEqual(self.verdict("--control-mean", "25.4,40,12000", "--variant-mean", "27.4,41,12000", "--planned", "12000")[:2], (0, "ship decision supported"))

    def test_bad_input(self):
        for args in (("--control", "5/4", "--variant", "1/2"), ("--control", "1/2"), ("--control-mean", "1,2", "--variant-mean", "1,2,3"), ("--csv", "missing.csv", "--arm", "a", "--metric", "b")):
            self.assertEqual(out("read", *args)[0], 2, args)


class Notation(unittest.TestCase):
    def test_amounts(self):
        for text, value in (("4%", 0.04), ("4,5%", 0.045), ("%4", 0.04), ("%4,5", 0.045), ("0,045", 0.045), ("1,200", 1200), ("1.234,56", 1234.56), ("1,234.56", 1234.56), ("1 234,5", 1234.5), ("-0,5", -0.5), ("10,500%", 0.105), ("1.234.567", 1234567), ("2.345", 2.345), ("1e-3", 0.001)):
            self.assertAlmostEqual(tool.amount(text), value, msg=text)
        for text in ("4,5,6", "x", "", "%", "1,2.3", "nan"):
            self.assertRaises(tool.InputError, tool.amount, text)

    def test_units_have_no_fraction(self):
        for text in ("12000", "12,000", "12.000", "12 000", "12_000", "12000.0", "12000.000"):
            self.assertEqual(tool.whole(text), 12000, text)
        for text in ("12.5", "12,50", "0.123", "-4", "1.234,5", "1.234 567"):
            self.assertRaises(tool.InputError, tool.whole, text)

    def test_both_notations_give_the_same(self):
        same = lambda one, two: self.assertEqual(data(*one)[1]["results"], data(*two)[1]["results"])
        same(("plan", "--baseline", "4.5%", "--mde", "10%", "--per-day", "5000"), ("plan", "--baseline", "%4,5", "--mde", "%10", "--per-day", "5.000"))
        same(("plan", "--baseline", "4.5%", "--mde", "0.4pp"), ("plan", "--baseline", "4,5%", "--mde", "0,4pp"))
        same(("read", "--control-mean", "25.4,40.5,12000", "--variant-mean", "27.4,41,12000"), ("read", "--control-mean", "25,4;40,5;12.000", "--variant-mean", "27,4;41;12.000"))
        same(("read", "--control", "480/12000", "--variant", "560/12000"), ("read", "--control", "480/12.000", "--variant", "560/12,000"))
        same(("srm", "50210/48900"), ("srm", "50.210/48.900"))
        same(("adjust", "0.012", "0.034"), ("adjust", "0,012", "0,034"))
        same(("looks", "--at", "0.25,0.5,1"), ("looks", "--at", "0,25;0,5;1"))


class Ratio(unittest.TestCase):
    def test_srm(self):
        self.assertEqual(out("srm", "50210/48900")[0], 1)
        self.assertEqual(out("srm", "50100/49900")[0], 0)
        self.assertEqual(out("srm", "90210", "9890", "--expected", "90/10")[0], 0)
        self.assertEqual(out("srm", "100")[0], 2)

    def test_adjust(self):
        self.assertEqual([round(v, 4) for v in data("adjust", "0.01", "0.04", "0.03", "0.005")[1]["results"]["holm"]], [0.03, 0.06, 0.06, 0.02])
        self.assertEqual(out("adjust", "1.2")[0], 2)


class Table(TempCase):
    def write(self, head, rows, delimiter=","):
        path = self.root / "results é 1.csv"
        with open(path, "w", encoding="utf-8", newline="") as file:
            csv.writer(file, delimiter=delimiter).writerows([head, *rows])
        return path

    def read(self, path, *args):
        code, result = data("read", "--csv", path, "--arm", "arm", *args)
        return code, result

    def test_rate_and_mean(self):
        rows = [[n, "control" if n % 2 else "new", int(n % 25 < (1 if n % 2 else 3)), n % 7] for n in range(4000)]
        code, result = self.read(self.write(["user", "arm", "bought", "spent"], rows), "--unit", "user", "--metric", "bought", "--metric", "spent", "--planned", "2000")
        self.assertEqual(code, 0)
        kinds = [c["kind"] for c in result["results"]["comparisons"]]
        self.assertEqual(kinds, ["rate", "mean"])
        self.assertEqual(result["verdict"], "ship decision supported")

    def test_rows_of_one_unit_are_added_up(self):
        r = random.Random(1)
        rows = [[user, "a" if user % 2 else "b", r.random()] for user in range(400) for _ in range(5)]
        path = self.write(["user", "arm", "spent"], rows, ";")
        result = self.read(path, "--unit", "user", "--metric", "spent")[1]
        self.assertIn("2,000 rows were added up to 400 units", " ".join(result["notes"]))
        self.assertIn("no-unit", {f["rule"] for f in self.read(path, "--metric", "spent")[1]["findings"]})

    def test_units_in_two_arms(self):
        rows = [[user, arm, 1] for user in range(100) for arm in (("a", "b") if user < 5 else ("a",) if user % 2 else ("b",))]
        code, result = self.read(self.write(["user", "arm", "spent"], rows), "--unit", "user", "--metric", "spent")
        self.assertEqual((code, result["verdict"]), (1, "do not read yet"))
        self.assertIn("unit-in-two-arms", {f["rule"] for f in result["findings"]})

    def test_ratio_uses_the_spread_between_users(self):
        """Views of one user behave alike, so counting every view as independent makes the error too small."""
        r = random.Random(7)
        rows = []
        for user in range(4000):
            taste, views = r.betavariate(1, 9), r.randint(1, 40)
            rows.append([user, "a" if user % 2 else "b", sum(r.random() < taste for _ in range(views)), views])
        path = self.write(["user", "arm", "clicks", "views"], rows)
        found = self.read(path, "--metric", "clicks", "--denominator", "views")[1]["results"]["comparisons"][0]
        self.assertEqual(found["kind"], "ratio")
        views = [sum(row[3] for row in rows if row[1] == arm) for arm in "ab"]
        naive = math.sqrt(sum(0.1 * 0.9 / v for v in views))
        self.assertGreater(found["error"], 1.5 * naive)

    def test_decimal_commas(self):
        """The same table in English and in Turkish notation gives the same numbers."""
        r = random.Random(3)
        values = [[n, "a" if n % 2 else "b", round(r.expovariate(0.001), 2)] for n in range(400)]
        dotted = [[n, a, f"{v:,.2f}"] for n, a, v in values]
        comma = [[n, a, d.translate(str.maketrans(".,", ",."))] for n, a, d in dotted]
        plain = [[n, a, str(v).replace(".", ",")] for n, a, v in values]
        expected = self.read(self.write(["user", "arm", "spent"], values), "--metric", "spent")[1]["results"]
        for rows, mark in ((dotted, ","), (comma, ";"), (plain, ";"), (plain, "\t")):
            code, result = self.read(self.write(["user", "arm", "spent"], rows, mark), "--metric", "spent")
            self.assertEqual((code, result["results"]), (0, expected))
            self.assertEqual("decimal comma" in " ".join(result["notes"]), rows is not dotted)

    def test_decimal_mark_that_nobody_can_tell(self):
        rows = [[n, "a" if n % 2 else "b", "1.234" if n % 3 else 950 + n] for n in range(60)]
        path = self.write(["user", "arm", "spent"], rows, ";")
        code, text = out("read", "--csv", path, "--arm", "arm", "--metric", "spent")
        self.assertEqual(code, 2)
        high, low = (self.read(path, "--metric", "spent", "--decimal", mark)[1]["results"]["comparisons"][0]["control"] for mark in ("comma", "point"))
        self.assertGreater(high, 1000)
        self.assertLess(low, 400)
        rows[4][2], rows[5][2] = "12,5", "12.5"
        self.assertEqual(self.read_code(rows), 2)
        self.assertEqual(self.read_code([[n, "a" if n % 2 else "b", "1.234"] for n in range(60)], ","), 0)  # an English file

    def read_code(self, rows, mark=";"):
        return out("read", "--csv", self.write(["user", "arm", "spent"], rows, mark), "--arm", "arm", "--metric", "spent")[0]

    def test_flags_of_one_unit(self):
        """Three visits of a user with one purchase each are one buyer and three purchases."""
        rows = [[user, "a" if user % 2 else "b", int(user % 5 == 0 or user % 7 == visit)] for user in range(700) for visit in range(3)]
        path = self.write(["user", "arm", "bought"], rows)
        result = self.read(path, "--unit", "user", "--metric", "bought")[1]
        self.assertIn("flags-added-up", {f["rule"] for f in result["findings"]})
        self.assertEqual(result["results"]["comparisons"][0]["kind"], "mean")
        result = self.read(path, "--unit", "user", "--metric", "bought", "--once", "bought")[1]
        self.assertNotIn("flags-added-up", {f["rule"] for f in result["findings"]})
        found = result["results"]["comparisons"][0]
        buyers = {row[0] for row in rows if row[2] and row[1] == "a"}
        self.assertEqual((found["kind"], found["control"]), ("rate", len(buyers) / 350))
        one_row = self.write(["user", "arm", "bought"], [row for row in rows[::3]])
        self.assertNotIn("flags-added-up", {f["rule"] for f in self.read(one_row, "--unit", "user", "--metric", "bought")[1]["findings"]})
        self.assertEqual(out("read", "--csv", path, "--arm", "arm", "--metric", "bought", "--once", "bought")[0], 2)

    def test_covariate_reduces_the_error(self):
        r = random.Random(4)
        rows = []
        for user in range(3000):
            before = r.gauss(100, 20)
            rows.append([user, "a" if user % 2 else "b", before + r.gauss(0, 5), before])
        path = self.write(["user", "arm", "spent", "before"], rows)
        plain, less = (self.read(path, "--metric", "spent", *extra)[1]["results"]["comparisons"][0]["error"] for extra in ((), ("--covariate", "before")))
        self.assertLess(less, 0.4 * plain)

    def test_bad_tables(self):
        self.assertEqual(out("read", "--csv", self.write(["arm", "spent"], [["a", "x"], ["b", "1"]]), "--arm", "arm", "--metric", "spent")[0], 2)
        self.assertEqual(out("read", "--csv", self.write(["arm", "spent"], [["red", "1"], ["blue", "1"]] * 3), "--arm", "arm", "--metric", "spent")[0], 2)  # which one is the control?
        self.assertEqual(out("read", "--csv", self.write(["arm", "spent"], [["a", "1"]] * 3), "--arm", "arm", "--metric", "spent")[0], 2)
        self.assertEqual(out("read", "--csv", self.write(["arm", "spent"], [["a", "1"]] * 3), "--arm", "group", "--metric", "spent")[0], 2)

    def test_other_encoding(self):
        path = self.root / "a.csv"
        path.write_bytes("arm;spent\na;1\nb;2\nşube;3\n".encode("cp1254"))
        self.assertEqual(out("read", "--csv", path, "--arm", "arm", "--metric", "spent")[0], 2)

    def test_a_slightly_uneven_split_is_not_called_clean(self):
        code, text = out("srm", "12000/12400")
        self.assertEqual(code, 0)
        self.assertIn("uneven", text)
        self.assertNotIn("no sign", text)
        self.assertIn("no sign", out("srm", "12000/12050")[1])


if __name__ == "__main__":
    unittest.main()
