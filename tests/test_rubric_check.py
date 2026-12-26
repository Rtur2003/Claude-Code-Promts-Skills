"""Tests for plugins/apei-research/skills/rubric-check. No network."""

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_quote_check import load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("rubric-check", "check_grades")
RUBRIC = "criterion,max,step\nThesis,10,0.5\nEvidence,10,0.5\nStyle,5,0.5\n"
HEADER = "Student,Marker,Thesis,Evidence,Style,Total,Grade,Comment\n"


class Base(TempCase):
    def check(self, scores, *args, rubric=RUBRIC, name="scores.csv", kind="rubric.csv"):
        write(self.root, {name: scores, **({kind: rubric} if rubric else {})})
        return call_main(tool, self.root / name, *(["--rubric", self.root / kind] if rubric else []), *args)

    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))


class Statistics(unittest.TestCase):
    def test_kappa_against_published_values(self):
        # benhamner/Metrics (Python and R tests), and Artstein and Poesio (2008) as used in the tests of scikit-learn
        for a, b, value in (([1, 2, 3], [1, 2, 3], 1.0), ([1, 2, 1], [1, 2, 2], 0.4), ([1, 2, 3, 1, 2, 2, 3], [1, 2, 3, 1, 2, 3, 2], 0.75), ([1, 2, 3, 1, 2, 3], [1, 2, 3, 1, 3, 2], 0.75), ([1, 3, 5], [2, 4, 6], 0.8421052631578947), ([1, 3, 3, 5], [2, 4, 5, 6], 0.6956521739130435),
                            ([0] * 46 + [1] * 44 + [2] * 10, [0] * 50 + [1] * 40 + [2] * 10, 0.9541)):
            self.assertAlmostEqual(tool.weighted_kappa(a, b), value, places=4)
        self.assertIsNone(tool.weighted_kappa([3, 3, 3], [3, 3, 3]))

    def test_t_quantile(self):
        for df, value in ((4, 2.776), (9, 2.262), (29, 2.045), (100, 1.984)):
            self.assertAlmostEqual(tool.t_quantile(df), value, delta=0.03)


class Marks(Base):
    def test_a_right_table_is_quiet(self):
        code, output = self.check(HEADER + "Ada,x,8,7.5,4,19.5,B,Good\nBob,x,10,10,5,25,A,Excellent\nCem,x,\"6,5\",5,3,\"14,5\",C,Fine\n", "--bands", "A=22,B=18,C=12,D=0")
        self.assertEqual((code, self.rules(output)), (0, []), output)

    def test_findings_and_no_personal_data(self):
        for row, severity, rule in (("Ada,x,11,7,4,22,,", "HIGH", "out-of-range"), ("Ada,x,8,7,4,21,,", "HIGH", "wrong-total"), ("Ada,x,8,,4,12,,", "MEDIUM", "missing-mark"), ("Ada,x,8,good,4,12,,", "HIGH", "not-a-number"), ("Ada,x,8.3,7,4,19.3,,", "MEDIUM", "off-step"),
                                    ("Ada,x,8,7,4,19,A,", "HIGH", "wrong-grade"), ("Ada,x,9,8.5,4,21.5,A,", "MEDIUM", "wrong-grade"), ("Bob,x,5,5,5,15,C,", "HIGH", "marked-twice"), ("Ada,x,2,2,1,5,D,Excellent work with a clear point", "LOW", "comment-and-mark"), ("Ada,x,10,9,5,24,A,Two of the required sources are missing", "LOW", "comment-and-mark")):
            output = self.check(HEADER + "Bob,x,5,5,5,15,C,\nCem,x,6,6,3,15,C,\n" + row + "\n", "--bands", "A=22,B=18,C=12,D=0")[1]
            self.assertIn((severity, rule), self.rules(output), f"{row}\n{output}")
            self.assertLessEqual({r for _, r in self.rules(output)} - {"near-border"}, {rule}, output)
            for private in ("Ada", "Bob", "sources", "clear point"):
                self.assertNotIn(private, output)

    def test_softened_words_are_no_contradiction(self):
        self.assertEqual(self.rules(self.check(HEADER + "Ada,x,10,9,5,24,,Nothing is missing and there are only minor errors\nBob,x,2,2,1,5,,Not yet an excellent text\n")[1]), [])

    def test_ways_to_build_a_total(self):
        weighted = "criterion,max,weight\nThesis,10,2\nEvidence,10,1\nStyle,5,1\n"
        for rubric, rows in ((weighted, ["A,x,5,6,3,19,,", "B,x,8,7,4,27,,", "C,x,1,2,1,5,,"]), (RUBRIC, ["A,x,5,6,3,56,,", "B,x,8,7,4,76,,", "C,x,1,2,1,16,,"]), (RUBRIC, ["A,x,5,6,4,5,,", "B,x,8,8,5,7,,", "C,x,1,4,1,2,,"])):
            self.assertEqual(self.rules(self.check(HEADER + "\n".join(rows) + "\n", rubric=rubric)[1]), [], rows)
        code, output = self.check(HEADER + "A,x,5,6,3,900,,\nB,x,8,7,4,3,,\nC,x,1,2,1,44,,\n")
        self.assertEqual(code, 2)
        self.assertIn("formula is unknown", output)

    def test_an_exam_called_final_is_no_total(self):
        rubric = "criterion,max,weight\nMidterm,100,0.4\nFinal,100,0.6\n"
        code, output = self.check("student,Midterm,Final,Total,Grade\nw,50,60,56,C\nx,80,90,86,A\ny,60,60,70,C\n", rubric=rubric)
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "wrong-total")]), output)
        self.assertIn("scores.csv:4", output)
        output = self.check("student,Midterm (100),Final (100),Total\nw,50,60,110\nx,80,90,170\ny,60,60,130\n", rubric="")[1]  # also without a rubric
        self.assertEqual(self.rules(output), [("HIGH", "wrong-total")], output)
        output = self.check("student,Thesis,Evidence,Style,Final\nw,5,6,3,14\nx,8,7,4,19\ny,1,2,1,5\n")[1]  # alone, it is the total
        self.assertEqual(self.rules(output), [("HIGH", "wrong-total")], output)

    def test_averages_in_turkish(self):
        rubric = "kriter;max;ağırlık\nVize;100;%40\nFinal;100;%60\n"
        rows = "Öğrenci;Vize;Final;{};Harf Notu\nw;50,5;60;56,2;C\nx;80;90;86;A\ny;84,5;92,7;{};A\n"
        for title in ("Ortalama", "Not Ortalaması", "Başarı Notu", "Ağırlıklı Ortalama"):
            self.assertEqual(self.rules(self.check(rows.format(title, "89,4"), rubric=rubric)[1]), [], title)
            self.assertEqual(self.rules(self.check(rows.format(title, "94,4"), rubric=rubric)[1]), [("HIGH", "wrong-total")], title)
        code, output = self.check(rows.format("Ortalama", "89,4"), rubric=rubric.replace("%40", "az"))
        self.assertEqual(code, 2, output)

    def test_a_total_and_an_average(self):
        rows = "Student,Thesis,Evidence,Style,Total,Average\nw,5,6,4,15,5\nx,8,8,5,21,7\ny,1,4,1,6,{}\n"
        self.assertEqual(self.rules(self.check(rows.format(2))[1]), [])
        output = self.check(rows.format(7))[1]
        self.assertEqual(self.rules(output), [("HIGH", "wrong-total")])
        self.assertIn("column Average", output)

    def test_an_empty_or_missing_column_is_one_line(self):
        rows = "".join(f"s{i},5,,3,\n" for i in range(9))
        self.assertEqual(self.rules(self.check("Student,Thesis,Evidence,Style,Total\n" + rows)[1]), [("MEDIUM", "missing-mark")])
        self.assertEqual(self.rules(self.check("Student,Thesis,Style\n" + "".join(f"s{i},5,3\n" for i in range(9)))[1]), [("HIGH", "criterion-missing")])
        self.assertEqual(self.rules(self.check("Student,Thesis,Evidence,Style\nw,5,,3\nx,5,5,3\ny,5,,3\n")[1]), [("MEDIUM", "missing-mark")] * 2)

    def test_equal_totals_with_two_grades(self):
        self.assertEqual(self.rules(self.check(HEADER + "A,x,5,6,4,15,B,\nB,x,6,6,3,15,C,\n")[1]), [("HIGH", "tie-with-two-grades")])

    def test_near_border(self):
        output = self.check(HEADER + "A,x,9,8.5,4,21.5,B,\nB,x,9,9,4,22,A,\nC,x,5,5,5,15,C,\n", "--bands", "A=22,B=18,C=12,D=0", "--near", "0.5")[1]
        self.assertEqual(self.rules(output), [("LOW", "near-border")])

    def test_other_formats(self):
        long = "candidate;interviewer;competency;score;notes\n1;p;Thesis;8;\n1;p;Evidence;7;\n1;p;Style;4;\n2;p;Thesis;9;\n2;p;Thesis;9;\n2;p;Evidence;7;\n2;p;Style;6;\n2;p;Charm;5;\n"
        self.assertEqual(self.rules(self.check(long)[1]), [("HIGH", "marked-twice"), ("HIGH", "out-of-range"), ("HIGH", "unknown-criterion")])
        for kind, rubric in (("rubric.md", "| Criterion | Max |\n|---|---|\n| Thesis | 10 |\n| Evidence | 10 |\n| Style | 5 |\n| Total | 25 |\n"), ("rubric.json", '{"criteria": {"Thesis": 10, "Evidence": 10, "Style": {"max": 5}}, "bands": {"A": 20, "B": 0}}')):
            self.assertEqual(self.rules(self.check(HEADER + "A,x,5,6,14,25,,\n", rubric=rubric, kind=kind)[1]), [("HIGH", "out-of-range")])
        self.assertEqual(self.rules(self.check("Öğrenci,Tez (10),Kanıt /5,Toplam\nAda,8,6,14\nBob,8,4,12\n", rubric="", name="notlar listesi.csv")[1]), [("HIGH", "out-of-range")])

    def test_criterion_without_marks(self):
        self.assertIn(("HIGH", "criterion-missing"), self.rules(self.check("Student,Thesis,Evidence\nA,5,6\n")[1]))

    def test_not_checked(self):
        self.assertEqual(self.check("Student,Marker\nAda,x\n", rubric="")[0], 2)
        self.assertEqual(self.check("Student,Thesis\n", rubric="")[0], 2)
        self.assertEqual(call_main(tool, self.root / "none.csv")[0], 2)
        self.assertEqual(self.check(HEADER + "A,x,5,6,4,15,,\n", rubric="name,weight\nThesis,2\n")[0], 2)
        self.assertEqual(self.check("Student,Thesis,Style\nA,5,3\nB,6,2\n", rubric="")[0], 2)  # no maximum is known


class Markers(Base):
    def table(self, gap, shared=30, seed=1, noise=0.5):
        rng, rows = random.Random(seed), []
        for paper in range(shared):
            level = rng.uniform(0.4, 0.9)
            for marker, shift in (("Ms Miller", 0), ("Mr Demir", gap)):
                marks = [min(top, max(0, round((level * top + rng.uniform(-noise, noise) + shift) * 2) / 2)) for top in (10, 10, 5)]
                rows.append(f"P{paper},{marker},{marks[0]},{marks[1]},{marks[2]},{sum(marks)},,")
        return HEADER + "\n".join(rows) + "\n"

    def test_equal_markers(self):
        code, output = self.check(self.table(0))
        self.assertEqual((code, self.rules(output)), (0, []), output)
        self.assertIn("30 shared papers", output)
        self.assertIn("kappa 0.9", output)
        self.assertNotIn("Miller", output)

    def test_a_strict_marker(self):
        output = self.check(self.table(-1))[1]
        self.assertIn(("MEDIUM", "marker-severity"), self.rules(output))
        self.assertIn("marker B gives", output)

    def test_markers_who_disagree(self):
        rules = self.rules(self.check(self.table(0, noise=5))[1])
        self.assertIn(("MEDIUM", "far-apart"), rules)
        self.assertIn(("MEDIUM", "low-agreement"), rules)

    def test_no_shared_papers(self):
        output = self.check(HEADER + "A,x,5,6,4,15,,\nB,y,9,9,5,23,,\n")[1]
        self.assertEqual(self.rules(output), [])
        self.assertIn("NO PAPER WAS MARKED BY TWO PEOPLE", output)

    def test_columns_that_say_nothing(self):
        rows = "\n".join(f"P{i},x,{i % 8 + 1},{(i * 3) % 9 + 1},5,," for i in range(20))
        self.assertEqual(self.rules(self.check(HEADER + rows + "\n")[1]), [("LOW", "flat-criterion")])
        rows = "\n".join(f"P{i},x,{i % 4 * 2 + 2},{i % 4 * 2 + 2},{i % 4 + 1},," for i in range(20))
        self.assertEqual(self.rules(self.check(HEADER + rows + "\n")[1]), [("LOW", "same-mark-everywhere")])


if __name__ == "__main__":
    unittest.main()
