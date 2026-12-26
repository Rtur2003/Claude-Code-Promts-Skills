"""Tests for plugins/apei-office/skills/schedule-check. Two examples come with published answers."""

import json
import random
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write
from test_workbook_check import load, make_xlsx

tool = load("schedule-check", "check_schedule")
network = load("schedule-check", "network")

# Reliable Construction Co., Hillier and Lieberman, Introduction to Operations Research, 11th edition, web chapter 22:
# 44 weeks, critical path A-B-C-E-F-J-L-N, variance 9, about 0.84 for 47 weeks
HOUSE = """Activity,Immediate predecessors,Optimistic,Most likely,Pessimistic
A,-,1,2,3
B,A,2,3.5,8
C,B,6,9,18
D,C,4,5.5,10
E,C,1,4.5,5
F,E,4,4,10
G,D,5,6.5,11
H,"E, G",5,8,17
I,C,3,7.5,9
J,"F, I",3,9,9
K,J,4,4,4
L,J,1,5.5,7
M,H,1,2,3
N,"K, L",5,5.5,9
"""
PLAN = "ID,Task,Duration,Predecessors,Start,Finish,Owner\n1,Design,5,,2026-03-02,2026-03-06,Ann\n2,Build,10d,1,2026-03-09,2026-03-20,Ben\n3,Test,1w,2,2026-03-23,2026-03-27,Ann\n"


class PlanCase(TempCase):
    def check(self, text, *args, name="proje planı 2026/plan ş.csv"):
        """{(severity, rule, row)}; notes joined in self.notes."""
        write(self.root, {name: text})
        self.code, output = call_main(tool, self.root / name, "--format", "json", *args)
        self.data = json.loads(output)
        self.notes = "\n".join(self.data["notes"])
        return {(f["severity"], f["rule"], f["line"]) for f in self.data["findings"]}

    def text(self):
        return json.dumps(self.data, ensure_ascii=False)


class Textbook(PlanCase):
    def test_hillier_house(self):
        self.assertEqual(self.check(HOUSE, "--start", "2026-01-05", "--deadline", "2026-03-10"), {("LOW", "open-end", 14)})
        self.assertIn("Earliest finish: 44 working days", self.notes)
        self.assertIn("Decided by: A (2) -> B (4) -> C (10) -> E (4) -> F (5) -> J (8) -> L (5) -> N (6)", self.notes)
        self.assertIn("standard deviation 3.00", self.notes)
        self.assertIn("Chance to meet the deadline: about 84%", self.notes)  # 47 working days

    def test_wikipedia_pert_table_in_markdown(self):
        table = "Our plan:\n\n| Activity | Predecessor | Optimistic | Normal | Pessimistic |\n|---|---|---|---|---|\n| A | — | 2 | 4 | 6 |\n| B | — | 3 | 5 | 9 |\n| C | A | 4 | 5 | 7 |\n| D | A | 4 | 6 | 10 |\n| E | B, C | 4 | 5 | 7 |\n| F | D | 3 | 4 | 8 |\n| G | E | 3 | 5 | 8 |\n"
        self.check(table, name="plan.md")
        self.assertIn("Earliest finish: 19.5 working days", self.notes)
        self.assertIn("Decided by: A (4) -> C (5.17) -> E (5.17) -> G (5.17)", self.notes)
        self.assertRegex(self.notes, r"B +5\.33 +0 +5\.33 +3\.83 +3\.83")


class Dates(PlanCase):
    def test_clean_plan(self):
        self.assertEqual((self.check(PLAN), self.code), (set(), 0))
        self.assertIn("20 working days from 2026-03-02, that is 2026-03-27", self.notes)

    def test_dates_against_dependencies(self):
        self.assertEqual(self.check(PLAN.replace("2026-03-23,2026-03-27", "2026-03-18,2026-03-24")), {("HIGH", "date-against-dependency", 4), ("HIGH", "impossible-end", 4)})
        self.assertIn("Earliest possible: 2026-03-23", self.text())
        self.assertIn(("MEDIUM", "date-against-dependency", 3), self.check(PLAN.replace("2026-03-09,2026-03-20", "2026-03-06,2026-03-19")))  # same day

    def test_table_shows_dates_and_milestones_on_the_right_day(self):
        self.check("ID,Task,Duration,Predecessors\n1,Build,5,\n2,Paint,3,\n3,Handover,0,1;2\n", "--start", "2026-03-02")
        rows = [line.split() for line in self.notes.splitlines()]
        self.assertIn(["3", "Handover", "0", "2026-03-06", "2026-03-06", "2026-03-06", "0", "0", "critical"], rows)
        self.assertIn(["2", "Paint", "3", "2026-03-02", "2026-03-04", "2026-03-04", "2", "2"], rows)

    def test_holidays_and_working_days(self):
        write(self.root, {"tatil.csv": "date,name\n2026-03-04,A\n2026-03-05,B\n"})
        self.check(PLAN, "--holidays", self.root / "tatil.csv")
        self.assertIn("that is 2026-03-31; 2 holidays considered", self.notes)
        self.check("task,duration\nA,5\n", "--start", "2026-03-05", "--workdays", "sun-thu")
        self.assertIn("that is 2026-03-11", self.notes)
        self.check(PLAN, "--holidays", self.root / "missing.csv")
        self.assertEqual(self.code, 2)

    def test_deadline(self):
        self.assertIn(("HIGH", "deadline", 4), self.check(PLAN, "--deadline", "2026-03-20"))
        self.assertEqual(self.check(PLAN, "--deadline", "2026-03-27"), {("MEDIUM", "no-buffer", 4)})
        self.assertEqual(self.check(PLAN, "--deadline", "2026-04-03"), set())
        self.check("task,duration\nA,5\n", "--deadline", "2026-04-03")
        self.assertEqual(self.code, 2)  # no start, so nothing to compare

    def test_single_rows(self):
        self.assertIn(("HIGH", "finish-before-start", 2), self.check(PLAN.replace("2026-03-02,2026-03-06", "2026-03-06,2026-03-02")))
        self.assertEqual(self.check(PLAN.replace("1w", "9d")), {("MEDIUM", "duration-mismatch", 4), ("HIGH", "impossible-end", 4)})
        self.assertIn(("LOW", "day-off", 4), self.check(PLAN.replace("2026-03-27", "2026-03-28")))

    def test_day_and_month_unclear(self):
        self.check("task,duration,start\nA,5,03/04/2026\n")
        self.assertEqual(self.code, 2)
        self.check("task,duration,start\nA,5,03/04/2026\n", "--date-order", "dmy")
        self.assertIn("from 2026-04-03", self.notes)


class Phases(PlanCase):
    """What an export of Microsoft Project looks like: rows for the phases between the tasks."""
    EXPORT = """ID,Active,Task Mode,Task Name,Duration,Start,Finish,Predecessors,Resource Names
1,Yes,Auto Scheduled,Phase 1,18 days,2026-03-02,2026-03-25,,
2,Yes,Auto Scheduled,Design,8 days,2026-03-02,2026-03-11,,Ann
3,Yes,Auto Scheduled,Build,10 days,2026-03-12,2026-03-25,2,Ben
4,Yes,Auto Scheduled,Phase 2,10 days,2026-03-26,2026-04-08,1,
5,Yes,Auto Scheduled,Test,6 days,2026-03-26,2026-04-02,3,Ann
6,Yes,Auto Scheduled,Launch,4 days,2026-04-03,2026-04-08,5,Ben
"""
    CHAIN = "Decided by: 2 Design (8) -> 3 Build (10) -> 5 Test (6) -> 6 Launch (4)"

    def test_phase_rows_are_no_tasks(self):
        lines = self.EXPORT.strip().split("\n")
        level = [f"{line},{end}" for line, end in zip(lines, ("Outline Level", 1, 2, 2, 1, 2, 2))]
        summary = [f"{line},{end}" for line, end in zip(lines, ("Summary", "Yes", "No", "No", "Yes", "No", "No"))]
        for rows, why in ((lines, "nobody owns them"), (level, "outline level"), (summary, "column for summary tasks")):
            self.assertEqual((self.check("\n".join(rows) + "\n"), self.code), (set(), 0), why)
            self.assertIn(self.CHAIN, self.notes)
            self.assertIn(why, self.notes)
            self.assertIn("1 Phase 1, 4 Phase 2", self.notes)

    def test_a_long_task_beside_short_ones_stays_a_task(self):
        self.check(self.EXPORT.replace("Predecessors,Resource Names\n1,Yes,Auto Scheduled,Phase 1,18 days,2026-03-02,2026-03-25,,", "Predecessors,Resource Names\n1,Yes,Auto Scheduled,Support,18 days,2026-03-02,2026-03-25,,Cem"))
        self.assertIn("Support", self.notes)
        self.assertIn("1 headline row was left out", self.notes)

    def test_columns_without_a_start_date_are_explained(self):
        self.check("id,task,duration\n1,a,5\n")
        self.assertIn("columns count working days", self.notes)
        self.check("id,task,duration\n1,a,5\n", "--start", "2026-03-02")
        self.assertNotIn("columns count working days", self.notes)


class Network(PlanCase):
    def test_missing_double_and_circular(self):
        self.assertEqual(self.check(PLAN.replace("1w,2,", "1w,2;7,")), {("HIGH", "missing-predecessor", 4)})
        self.assertIn("critical path was not calculated", self.text())
        self.assertIn(("HIGH", "duplicate-id", 4), self.check(PLAN.replace("3,Test", "2,Test")))
        self.assertIn(("HIGH", "cycle", 2), self.check("id,task,duration,depends on\nA,x,1,C\nB,y,1,A\nC,z,1,B\n"))
        self.assertIn("A -> B -> C -> A", self.text())

    def test_link_kinds_and_lags(self):
        self.check("id,task,duration,predecessors\n1,a,5,\n2,b,3,1SS+2d\n3,c,4,2FF+1 day\n4,d,2,3FS-1d\n")
        self.assertIn("Earliest finish: 7 working days", self.notes)
        self.assertIn("Decided by: 1 a (5) -> 2 b (3) -> 3 c (4) -> 4 d (2)", self.notes)

    def test_headline_rows_are_not_tasks(self):
        self.check("WBS;Task;Duration;Predecessors\n1;Phase one;99;\n1.1;a;3;\n1.2;b;4;1.1\n2;Phase two;99;1\n2.1;c;2;\n2.2;d;1;2.1\n")
        self.assertIn("2 headline rows were left out", self.notes)
        self.assertIn("Earliest finish: 10 working days", self.notes)

    def test_ids_as_exported_by_project_tools(self):
        self.check("ID,Task,Duration,Predecessors\n001,a,2 days,\n002,b,3 days,1\n")
        self.assertIn("Earliest finish: 5 working days", self.notes)
        self.check("Task,Duration,Predecessors\na,2,\nb,3,1\n")
        self.assertIn("read as positions in the list", self.notes)
        self.check("Task,Duration,Predecessors\na,2,\nb,3,41\n")
        self.assertEqual(self.code, 2)

    def test_durations(self):
        hours = Fraction(8)
        for text, days in (("5", 5), ("2 weeks", 10), ("1,5w", Fraction(15, 2)), ("16h", 2), ("1d 4h", Fraction(3, 2)), ("3 gün", 3), ("2 hafta", 10), ("0", 0), ("40 mins", Fraction(1, 12))):
            self.assertEqual(tool.read_length(text, hours), days, text)
        self.assertIsNone(tool.read_length("soon", hours))
        self.check("Görev;Süre;Öncül\nA;2h;\nB;3;A\n")
        self.assertEqual(self.code, 2)  # hours or hafta?
        self.assertIn("hafta", self.text())

    def test_no_owner_and_no_duration(self):
        self.assertEqual(self.check(PLAN.replace("10d,1,2026-03-09,2026-03-20,Ben", ",1,,,")), {("MEDIUM", "no-owner", 3), ("MEDIUM", "no-duration", 3)})
        self.assertEqual(self.code, 2)

    def test_written_dates_after_the_deadline(self):
        late = PLAN.replace("2026-03-23,2026-03-27", "2026-04-06,2026-04-10")
        self.assertEqual(self.check(late, "--deadline", "2026-03-31"), {("HIGH", "deadline", 4)})  # by the links alone there is room
        self.assertIn("only if the tasks start as early", self.notes)
        self.assertEqual((self.check(PLAN, "--deadline", "2026-03-31"), self.code), (set(), 0))

    def test_no_dependencies_is_no_answer(self):
        self.assertEqual((self.check("Task,Duration\nPlan,5\nBuild,10\nShip,2\n", "--start", "2026-03-02", "--deadline", "2026-03-30"), self.code), (set(), 2))
        self.assertNotIn("to spare", self.text())
        dated = "Task,Start,Finish\nPlan,2026-03-02,2026-03-06\nShip,2026-03-09,2026-04-10\n"
        self.assertEqual(self.check(dated, "--deadline", "2026-03-31"), {("HIGH", "deadline", 3)})
        self.assertEqual((self.check("Task,Duration\nPlan,5\n"), self.code), (set(), 0))

    def test_a_milestone_books_nobody(self):
        self.assertEqual(self.check(PLAN + "4,Go live,0,3,2026-03-27,2026-03-27,Ann\n"), set())

    def test_overbooked(self):
        both = "id,task,duration,predecessors,owner\n1,a,3,,Ann\n2,b,3,,\"Ann (50%), Ben\"\n3,c,2,\"1,2\",Ann\n"
        self.assertEqual(self.check(both), {("MEDIUM", "overbooked", 2)})
        self.assertIn("Ann is booked up to 150% on 3 working days", self.text())
        self.assertEqual(self.check(both.replace("3,,Ann\n", "3,,Ann [50%]\n")), set())

    def test_json_and_xlsx(self):
        self.check(json.dumps({"tasks": [{"id": 1, "title": "a", "duration": 2, "dependsOn": []}, {"id": 2, "title": "b", "duration": 3, "dependsOn": [1]}]}), name="plan.json")
        self.assertIn("Decided by: 1 a (2) -> 2 b (3)", self.notes)
        book = make_xlsx(self.root / "plan.xlsx", {"Plan": {"A1": "Task", "B1": "Days", "C1": "Depends on", "D1": "Start", "A2": "a", "B2": 2, "D2": {"v": 46083, "fmt": "date"}, "A3": "b", "B3": 3, "C3": "a"}})
        code, output = call_main(tool, book)
        self.assertIn("Earliest finish: 5 working days from 2026-03-02, that is 2026-03-06", output)

    def test_nothing_to_check(self):
        for name, text in (("plan.csv", ""), ("plan.json", "{"), ("plan.md", "no table"), ("plan.csv", "colour,size\nred,5\n")):
            self.check(text, name=name)
            self.assertEqual(self.code, 2)
        self.assertEqual(call_main(tool, self.root / "none.csv")[0], 2)


class Arithmetic(unittest.TestCase):
    def test_float_is_exact(self):
        """A task may grow by its float without moving the end, and by one day more it moves the end by one."""
        for seed in range(150):
            pick, tasks = random.Random(seed), {}
            for number in range(pick.randrange(1, 12)):
                links = [(str(j), "FS", Fraction(pick.randrange(-1, 3))) for j in pick.sample(range(number), min(number, pick.randrange(0, 4)))]
                tasks[str(number)] = network.Task(str(number), "", Fraction(pick.randrange(0, 9)), links, number)
            end = network.schedule(tasks)
            for task in tasks.values():
                room, before = task.float, task.duration
                task.duration = before + room
                self.assertEqual(network.schedule(tasks), end)
                task.duration = before + room + 1
                self.assertEqual(network.schedule(tasks), end + 1)
                task.duration = before
                network.schedule(tasks)

    def test_long_chain(self):
        tasks = {str(i): network.Task(str(i), "", Fraction(1), [(str(i - 1), "FS", Fraction(0))] if i else [], i) for i in range(5000)}
        self.assertIsNone(network.find_cycle(tasks))
        self.assertEqual(network.schedule(tasks), 5000)


if __name__ == "__main__":
    unittest.main()
