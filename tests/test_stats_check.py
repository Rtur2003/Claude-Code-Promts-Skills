"""Tests for plugins/apei-research/skills/stats-check. No network."""

import io
import itertools
import statistics
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_quote_check import docx, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("stats-check", "check_stats")
pvalues, statparse = tool.pvalues, tool.statparse


class Base(TempCase):
    def check(self, text, *args, name="paper.md"):
        write(self.root, {name: text})
        return call_main(tool, self.root / name, *args)

    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))


class Numbers(unittest.TestCase):
    def test_p_values_of_scipy(self):
        for kind, value, freedom, expected in (("t", 2.2, (28,), 0.03622548478), ("t", -4.93, (37,), 1.7509066051e-05), ("F", 3.45, (3, 147), 0.01826579624), ("F", 22.2, (2, 28), 1.67445126553e-06), ("F", 0.71, (10.5, 11), 0.70596196456), ("chi2", 52.2, (28,), 0.00363740263),
                                               ("chi2", 0.5, (1,), 0.47950012219), ("r", 0.52, (28,), 0.00322572523), ("z", 1.2, (), 0.23013934044), ("z", 10, (), 1.5239706048e-23), ("Q", 2.2, (2,), 0.3328710837)):
            self.assertAlmostEqual(pvalues.p_value(kind, value, freedom) / expected, 1, places=8, msg=(kind, value, freedom))

    def test_means_of_the_grim_paper(self):
        """The worked examples of Brown and Heathers (2017)."""
        for mean, count, possible in (("5.19", 28, False), ("3.87", 27, False), ("6.28", 52, False), ("3.77", 63, False), ("5.36", 44, True), ("5.63", 44, False), ("3.65", 37, True)):
            self.assertEqual(tool.possible(mean, count), possible, (mean, count))
        self.assertEqual(pvalues.nearest_means("5.19", 28), ("5.18", "5.21"))

    def test_every_real_sample_is_possible_and_the_rest_is_not(self):
        real = set()
        for sample in itertools.combinations_with_replacement(range(-3, 7), 5):
            for sd in (statistics.stdev(sample), statistics.pstdev(sample)):
                real.add((f"{sum(sample) / 5:.2f}", f"{sd:.2f}"))
        for tenth, sd in itertools.product(range(100, 201, 10), range(0, 160)):
            pair = f"{tenth / 100:.2f}", f"{sd / 100:.2f}"
            self.assertEqual(tool.possible(pair[0], 5) and pvalues.possible_sd(*pair, 5), pair in real, pair)


class Results(Base):
    def test_right_results_are_quiet(self):
        for text in ("t(28) = 2.20, p = .036", "*t*(28) = 2.20, *p* < .05", "F(3, 147) = 3.45, p = .02", "F (2; 45) = 3,21; p = 0,05", "χ²(1, N = 11,455) = 16.78, p <.001", "$\\chi^2(2) = 7.10$, $p = .029$", "r(28) = .20, p = .29", "z = 1.95, p = .05", "t = 2.2, df = 28, p = .036", "Q(2) = 2.20, p = .33",
                     "t(28) < 1, n.s.", "t(28) = 1.10, ns", "t(1,234) = 2.20, p = .028", "t(45.3) = 2.20, p = .033", "F(1, 28) = 4.84, MSE = 2.1, ηp² = .15, p = .036", "t(48) = 1.82, p < .05, all tests were one-tailed.", "t(50) = 6.1, p = 1.5e-7", "t(50) = 6.1, p < 10^-6", "χ2(1) = 3.84, p = .05"):
            code, output = self.check(f"We found this ({text}).\n")
            self.assertEqual((code, self.rules(output)), (0, []), f"{text}\n{output}")
            self.assertIn("1 result checked", output, text)

    def test_the_decision_differs(self):
        """Decision errors from the tests of statcheck (Nuijten and Epskamp), and decimal commas."""
        for text in ("t(28) = 1.20, p = .03", "t(28) = 2.20, p = .06", "F(2, 28) = 22.20, p = .06", "F(2, 28) = 2.20, p = .03", "r(28) = .22, p = .03", "r(28) = .52, p = .06", "chi2(28) = 2.20, p = .03", "chi2(28) = 52.20, p = .06", "z = 1.20, p = .03", "z = 2.20, p = .06", "Q(28) = 52.20, p = .06", "t(100)=1, p < 0.001",
                     "t(28) = 1,20; p = ,03", "χ²(28) = 52,20; p = 0,06", "t(28) = 2.90, ns"):
            code, output = self.check(f"We found this ({text}).\n")
            self.assertEqual((code, self.rules(output)), (1, [("HIGH", "p-decision")]), f"{text}\n{output}")
        self.assertIn("p = .0072", output)

    def test_other_differences_are_questions(self):
        for text, rule in (("t(148) = .73, p = .763", "p-differs"), ("t(28) = 1.80, p = .041", "one-sided-p"), ("t(359) = 3.52, p = 1.00", "one-sided-p"), ("t(40) = 5.10, p > .001", "p-differs"), ("F(1, 46) = 6.95, p = 011", "impossible-value"), ("r(28) = 26.05, p = .10", "impossible-value"), ("t(28) = 2.1, p = 4.5", "impossible-value"),
                           ("F(64, 4) = 0.998, p = .416", "p-differs")):
            code, output = self.check(f"We found this ({text}).\n")
            self.assertEqual((code, self.rules(output)), (0, [("MEDIUM", rule)]), f"{text}\n{output}")
        self.assertIn("exchanged", output)
        code, output = self.check("All p-values are Bonferroni corrected. We found t(27) = 3.08, p = .12.\n")
        self.assertEqual((code, self.rules(output)), (0, [("MEDIUM", "corrected-p")]))

    def test_what_is_not_recomputed(self):
        for text in ("The data are statistically equivalent, r(229) = -0.04, p = .015.", "t(28) = 1.20, p_adj = .03", "For z = 2 and p = 3 the sum is 5.", "(r(229) = -0.04), p = .015", "All effects of t(28) = 1.2 were small, ps > .2."):
            code, output = self.check(text + "\n")
            self.assertEqual((code, self.rules(output)), (2, []), f"{text}\n{output}")
        output = self.check("We found t = 1.20, p = .03.\n")[1]
        self.assertIn("1 test statistic(s) with a p-value have no degrees of freedom", output)

    def test_alpha_and_all(self):
        self.assertEqual(self.check("t(28) = 2.20, p = .005.\n", "--alpha", "0.01")[0], 1)
        output = self.check("t(28) = 2.20, p = .036.\n", "--all")[1]
        self.assertIn("t(28) = 2.20, p = .036  ->  p = .0362", output)


class OtherChecks(Base):
    def test_intervals(self):
        for text, rule in (("b = 0.45, SE = 0.10, 95% CI [0.65, 0.95]", "outside-its-interval"), ("OR = 1.4, 95% CI [0.9, 2.1], p = .001", "interval-and-p"), ("d = 0.4, 95% CI [0.2, 0.6], p = .21", "interval-and-p"), ("b = 0.45, 95% CI [0.65, 0.25]", "interval-reversed")):
            self.assertEqual(self.rules(self.check(f"It was {text}.\n")[1]), [("MEDIUM", rule)], text)
        for text in ("b = 0.45, SE = 0.10, 95% CI [0.25, 0.65], p < .001", "OR = 1.4, 95% CI [1.1, 1.9], p = .01", "OR 0,8; 95% GA 0,6-0,9", "B = 2.40, SE = 0.37, β = .47, t = 6.52, p < .001, 95% CI [1.67, 3.13]", "d = 0.4, 95% CI [0.0, 0.8], p = .04", "b = 0.4, 90% CI [-0.1, 0.9], p = .04"):
            self.assertEqual(self.rules(self.check(f"It was {text}. In all, 1 of 2 (50%).\n")[1]), [], text)

    def test_shares_and_sizes(self):
        for text in ("48 of 160 stores (32%) opened", "48 of 160 stores (31%) opened", "32% (48/160) opened", "160 kişiden 48'i (%32) geldi"):
            self.assertEqual(self.rules(self.check(text + ".\n")[1]), [("MEDIUM", "share-differs")], text)
        for text in ("48 of 160 stores (30%) opened", "12.6% (38/301) opened", "2 of 3 (66.6%) and 2 of 3 (67%)", "2 of 3 (66%) and 1 of 8 (13%)", "160 kişiden 48'i (%30) geldi"):
            self.assertEqual(self.check(text + ".\n")[0], 0, text)
            self.assertEqual(self.rules(self.check(text + ".\n")[1]), [], text)
        self.assertEqual(self.rules(self.check("N = 90 took part (control: n = 45; treatment: n = 44).\n")[1]), [("MEDIUM", "sizes-do-not-add-up")])
        for text in ("N = 90 took part (control: n = 45; treatment: n = 45).", "Of N = 400 people, some were ill (n = 12) or away (n = 9)."):
            self.assertEqual(self.rules(self.check(text + "\n")[1]), [], text)

    def test_words(self):
        for text in ("There was no significant difference between men and women, t(20) = 5.0, p < .001.", "The groups were significantly different (p = .34).", "Gruplar arasında anlamlı bir fark bulunmamıştır (p < 0,01).", "Gruplar arasında anlamlı bir fark bulunmuştur (p > 0,05)."):
            self.assertEqual(self.rules(self.check(text + "\n")[1]), [("MEDIUM", "words-and-p")], text)
        for text in ("The difference was not significant (p = .34).", "The drug led to significant decreases (p < .01) in area and had no significant effect on time.", "It resulted in significant gains (p < .01).", "The effect was marginally significant (p = .07).", "It is significant if p > .05 is not the case.", "No comparison between sessions was significant (p = .4).",
                     "The significant weights are shown (p = .39).", "Anlamlı bir fark (p<0,05) bulunmuştur.", "After correction it was not significant (p = .03).", "No difference reached significance at p < .05."):
            self.assertEqual(self.rules(self.check(text + " t(28) = 2.20, p = .036.\n")[1]), [], text)

    def test_zero(self):
        code, output = self.check("t(28) = 5.20, p = .000.\n\nt(28) = 6.20, p = 0,000.\n")
        self.assertEqual((code, self.rules(output)), (0, [("LOW", "p-is-zero")]))
        self.assertIn("Also line 3.", output)

    def test_whole_numbers(self):
        text = "They answered on a 7-point scale (M = 5.19, SD = 1.34, n = 28).\n"
        code, output = self.check(text)
        self.assertEqual((code, self.rules(output)), (0, [("MEDIUM", "impossible-mean")]))
        self.assertIn("5.18 or 5.21", output)
        self.assertEqual(self.rules(self.check(text.replace("5.19", "5.18").replace("1.34", "0.10"))[1]), [("MEDIUM", "impossible-sd")])
        self.assertEqual(self.rules(self.check(text.replace("5.19", "5.18"))[1]), [])
        times = "Reaction times were short (M = 5.19, SD = 1.34, n = 28).\n"
        code, output = self.check(times)
        self.assertEqual(code, 2)
        self.assertIn("--whole", output)
        self.assertEqual(self.rules(self.check(times, "--whole")[1]), [("MEDIUM", "impossible-mean")])
        self.assertEqual(self.rules(self.check(times, "--whole", "--items", "4")[1]), [])


class Files(Base):
    def test_tables(self):
        turkish = "| Grup | N | Ort. | SS | sd | t | p |\n|---|---|---|---|---|---|---|\n| A | 30 | 3,45 | 1,2 | 58 | 2,20 | ,032 |\n| B | 30 | 3,45 | 1,2 | 58 | 1,20 | ,032* |\n"
        code, output = self.check(turkish)
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "p-decision")]), output)
        self.assertIn("paper.md:4", output)
        tex = "\\begin{document}\nX $\\chi^2(1) = 0.50$, $p \\leq .01$.\n\\begin{tabular}{l@{\\hspace{1cm}}ccc}\nA & \\textit{t} & df & \\textit{p} \\\\ \\hline\nx & 2.20 & 28 & .036 \\\\\ny & 1.20 & 28 & .036 \\\\\n\\end{tabular}\n\\end{document}\n"
        code, output = self.check(tex, name="tez özeti 1.tex")
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "p-decision")] * 2), output)
        self.assertIn(".tex:6", output)

    def test_word_and_pasted_text(self):
        docx(self.root / "a b.docx", ("Normal", "<w:r><w:t>We found </w:t></w:r><w:r><w:t>t(28) = 1.20, </w:t></w:r><w:r><w:t>p = .03.</w:t></w:r>"))
        self.assertEqual(call_main(tool, self.root / "a b.docx")[0], 1)
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO("χ²(28) = 52,20; p = 0,06".encode()))):
            code, output = call_main(tool, "-")
        self.assertEqual(code, 1)
        self.assertIn("(pasted text):1", output)

    def test_not_checked(self):
        self.assertEqual(self.check("Nothing to compute here.\n")[0], 2)
        self.assertEqual(call_main(tool, self.root / "none.md")[0], 2)
        write(self.root, {"d/a.md": "t(28) = 2.20, p = .036.\n"})
        (self.root / "d" / "b.txt").write_bytes(b"\0\1")
        self.assertEqual(call_main(tool, self.root / "d")[0], 2)

    def test_an_accepted_finding(self):
        self.assertEqual(self.check("<!-- apei-allow: checked with the output on 3 May -->\nt(28) = 1.20, p = .03.\n")[0], 0)


if __name__ == "__main__":
    unittest.main()
