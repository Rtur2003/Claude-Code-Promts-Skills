"""Tests for plugins/apei-research/skills/spec-check. No network."""

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_quote_check import docx, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("spec-check", "check_spec")
GOOD = """# Shared lists

## Goals

- Two people can edit one list

## Non-goals

- Offline editing

## Requirements

- REQ-1: The list page must load within 800 ms for 95% of requests.
- REQ-2: An owner must be able to remove a person. The removed person gets a 404 page.
- REQ-3: The session timeout is 15 minutes.
- REQ-4: The invitation e-mail must arrive within 60 seconds, see REQ-2.
- REQ-5: At most 50 people can share one list.

## User stories

As an owner, I want to remove a person so that they lose access.

**Acceptance criteria**

- Given a removed person, when they open the link, then they see the 404 page.

## Success metrics

- Shared lists: from 4% of accounts today to 12% by the end of June
"""


class Base(TempCase):
    def check(self, text, *args, name="prd.md", **files):
        write(self.root, {name: text, **files})
        return call_main(tool, self.root / name, *args)

    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))

    def with_line(self, line, section="Requirements"):
        return GOOD.replace(f"## {section}\n\n", f"## {section}\n\n{line}\n")


class Rules(Base):
    def test_a_good_spec_is_quiet(self):
        code, output = self.check(GOOD)
        self.assertEqual((code, self.rules(output)), (0, []), output)

    def test_vague_words(self):
        for line, word in (("- REQ-9: The search must be fast.", "fast"), ("- REQ-9: Kayıt formu kullanıcı dostu olmalı.", "kullanıcı dostu"), ("- REQ-9: Sayfa hızlı açılmalıdır.", "hızlı"), ("- REQ-9: Errors shall be handled appropriately.", "appropriately"),
                           ("- REQ-9: The export must support CSV, XLSX, etc.", "etc."), ("- REQ-9: The system should be scalable.", "scalable")):
            output = self.check(self.with_line(line))[1]
            self.assertEqual(self.rules(output), [("MEDIUM", "vague")], f"{line}\n{output}")
            self.assertIn(f'"{word}"', output)

    def test_vague_words_with_a_measure_or_in_a_name(self):
        for line in ("- REQ-9: The search must be fast: 95 of 100 answers within 300 ms.", "- REQ-9: The page must open in the \"Quick\" tab.", "- REQ-9: The service must use FastAPI and a secure cookie.", "- REQ-9: Must the search be fast?", "- REQ-9: Sayfa 2 saniyede hızlı açılmalı."):
            self.assertEqual(self.rules(self.check(self.with_line(line))[1]), [], line)
        self.assertEqual(self.rules(self.check(GOOD + "\n## Background\n\nThe old tool was fast and simple, and people liked it.\n")[1]), [])

    def test_story_without_criteria(self):
        story = "As a guest, I want to open a shared list so that I can read it.\n"
        output = self.check(GOOD + "\n## More stories\n\n" + story)[1]
        self.assertEqual(self.rules(output), [("LOW", "no-criteria")])  # the document has a list of criteria elsewhere
        output = self.check("# Stories\n\n### US-1\n\n" + story + "\n### US-2\n\nBir üye olarak listeyi silmek istiyorum.\n\n- Given a list, when I delete it, then it is gone.\n")[1]
        self.assertEqual(self.rules(output), [("MEDIUM", "no-criteria")])

    def test_open_points(self):
        for line in ("- REQ-9: The limit is TBD.", "- REQ-9: Limit daha sonra belirlenecek.", "- REQ-9: Files up to XX% of the quota must be kept.", "- REQ-9: The owner must be [insert role]."):
            self.assertIn(("MEDIUM", "open-point"), self.rules(self.check(self.with_line(line))[1]), line)
        self.assertEqual(self.rules(self.check(GOOD + "\n## Open questions\n\n- The limit is TBD, Ana decides by 3 March.\n")[1]), [])

    def test_two_values_for_one_quantity(self):
        code, output = self.check(GOOD + "\n## Security\n\nThe session timeout is 30 minutes.\n")
        self.assertEqual((code, self.rules(output)), (0, [("MEDIUM", "conflicting-values")]))
        self.assertIn("15 minutes on line", output)
        for text in ("The session timeout is 900 seconds.", "The session timeout is 30 minutes if the person is an admin.", "The login timeout is 30 minutes."):
            self.assertEqual(self.rules(self.check(GOOD + f"\n## Security\n\n{text}\n")[1]), [], text)

    def test_two_limits_for_one_thing(self):
        self.assertIn(("MEDIUM", "conflicting-values"), self.rules(self.check(self.with_line("- REQ-8: A user can save up to 20 searches.\n- REQ-9: Users must be able to save up to 50 searches."))[1]))
        self.assertIn(("MEDIUM", "conflicting-values"), self.rules(self.check(self.with_line("- REQ-8: Kullanıcı en fazla 20 arama kaydedebilmeli.\n- REQ-9: Bir kullanıcı en fazla 50 arama kaydedebilmeli."))[1]))
        for first, second in (("A free user can save up to 20 searches.", "A paying user can save up to 50 searches."), ("A user can save up to 20 searches.", "A user must save at least 1 searches."), ("A user can save up to 20 searches.", "A user can save up to 50 filters."),
                              ("A file must hold up to 1 GB.", "A file must hold up to 1024 MB."), ("A user can save up to 20 searches.", "A user can save up to 20 searches."), ("Up to 2 may be shown.", "Up to 3 may be shown.")):
            self.assertNotIn(("MEDIUM", "conflicting-values"), self.rules(self.check(self.with_line(f"- REQ-8: {first}\n- REQ-9: {second}"))[1]), first + second)

    def test_a_goal_can_be_the_measure(self):
        bare = GOOD[:GOOD.index("## Success metrics")]
        self.assertIn(("LOW", "no-measure"), self.rules(self.check(bare)[1]))
        for goal in ("Reduce repeated searches by 30% by June 2026 (today: 5.2 per user per day)", "Shared lists: from 4% to 12% of accounts", "Tekrarlanan aramaları %30 azaltmak"):
            self.assertNotIn(("LOW", "no-measure"), self.rules(self.check(bare.replace("- Two people can edit one list", "- " + goal))[1]), goal)

    def test_long_tokens_take_no_time(self):
        start = time.monotonic()
        self.check(self.with_line("- REQ-9: The key must be " + "0123456789abcdef" * 6000))
        self.assertLess(time.monotonic() - start, 3)

    def test_scope(self):
        template = "# PRD\n\n## Goals\n\n### Business goals\n\n- Bullet list.\n\n### User goals\n\n- Bullet list.\n\n### Non-goals\n\n- Bullet list.\n\n## Requirements\n\n- The page must load in 2 s.\n"
        self.assertNotIn(("HIGH", "in-and-out"), self.rules(self.check(template)[1]))
        self.assertEqual(self.rules(self.check(self.with_line("- Two people can edit one list", "Non-goals"))[1]), [("HIGH", "in-and-out")])
        self.assertEqual(self.rules(self.check(self.with_line("- Two people can edit one shared list", "Non-goals"))[1]), [("MEDIUM", "in-and-out")])

    def test_ids(self):
        code, output = self.check(self.with_line("- REQ-3: Admins must see a log of all removals."))
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "duplicate-id")]))
        self.assertEqual(self.rules(self.check(self.with_line("- REQ-9: The log must follow REQ-77."))[1]), [("MEDIUM", "unknown-id")])
        table = "\n## Tracing\n\n| Id | Test |\n|---|---|\n| REQ-3 | login.spec |\n| REQ-4 | mail.spec |\n\nREQ-3 departs from ISO-8601 and PROJ-3856, REQ-02 does not.\n"
        self.assertEqual(self.rules(self.check(GOOD + table)[1]), [])

    def test_tickets_are_no_requirements(self):
        text = "- PROJ-3856: The badge must show 3 digits.\n- PROJ-3857: The badge must be 20 px high.\n- The colour must follow PROJ-1200 with 3 steps.\n"
        self.assertEqual(self.rules(self.check(text)[1]), [])

    def test_missing_sections(self):
        text = GOOD.replace("## Non-goals\n\n- Offline editing\n\n", "").replace("from 4% of accounts today to 12%", "12% of accounts")
        self.assertEqual(self.rules(self.check(text)[1]), [("LOW", "measure-without-baseline"), ("LOW", "no-non-goals")])
        text = GOOD.replace("- Shared lists: from 4% of accounts today to 12% by the end of June", "- People like the feature")
        self.assertEqual(self.rules(self.check(text)[1]), [("MEDIUM", "measure-without-number")])

    def test_abbreviations(self):
        output = self.check(GOOD + "\n## Notes\n\nThe DLQ holds failed mails. The DLQ is read by the PSP. The payment service provider (PSP) answers over HTTP. HTTP and PDF are fine, PDF too. Use PATH, the path.\n\nPATH again.\n")[1]
        self.assertEqual(self.rules(output), [("LOW", "unexplained-abbreviation")])
        self.assertIn("DLQ", output)
        self.assertNotIn("PSP", output)


class Tests(Base):
    def test_tracing(self):
        tests = {"tests/test_lists.py": "def test_req_1_load(): pass\n# REQ-2, REQ-3\nclass TestREQ4: pass\n# REQ-12\n"}
        code, output = self.check(GOOD, "--tests", self.root / "tests", **tests)
        self.assertEqual((code, self.rules(output)), (0, [("MEDIUM", "no-test"), ("MEDIUM", "test-for-unknown-id")]))
        self.assertIn("REQ-5: no file", output)
        self.assertIn("REQ-12", output)
        self.assertEqual(self.check("- The page must load within 3 seconds.\n", "--tests", self.root / "tests")[0], 2)
        self.assertEqual(self.check(GOOD, "--tests", self.root / "nowhere")[0], 2)


class Files(Base):
    def test_csv(self):
        rows = 'Issue key,Summary,Acceptance Criteria\nS-1,"As a guest, I want to read a list so that I know it",""\nS-2,"As an owner, I want to share a list so that others see it","Given a list, then 1 link exists"\nS-3,The export must be fast,\n'
        output = self.check(rows, name="stories.csv")[1]
        self.assertEqual(self.rules(output), [("LOW", "no-criteria"), ("MEDIUM", "vague")])

    def test_word(self):
        docx(self.root / "şartname 1.docx", ("Heading1", "Requirements"), ("ListParagraph", "FR-1: The form must be easy to use."), ("ListParagraph", "FR-1: The limit must be 5 files."))
        code, output = call_main(tool, self.root / "şartname 1.docx")
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "duplicate-id"), ("MEDIUM", "vague")]))

    def test_not_checked(self):
        self.assertEqual(self.check("# Notes\n\nNothing is promised in this text.\n")[0], 2)
        self.assertEqual(call_main(tool, self.root / "none.md")[0], 2)
        write(self.root, {"spec.pdf": "%PDF"})
        self.assertEqual(call_main(tool, self.root / "spec.pdf")[0], 2)

    def test_base_and_allow(self):
        text = self.with_line("- REQ-8: The search must be fast.")
        write(self.root, {"prd.md": text})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "a")
        code, output = self.check(text.replace("- REQ-1:", "- REQ-7: The form must be intuitive.\n- REQ-1:"), "--base", "main")
        self.assertEqual(self.rules(output), [("MEDIUM", "vague")])
        self.assertIn("intuitive", output)
        output = self.check(text.replace("must be fast.", "must be fast. <!-- apei-allow: measured in REQ-1 -->"))[1]
        self.assertEqual(self.rules(output), [])
        self.assertIn("ALLOWED", output)


if __name__ == "__main__":
    unittest.main()
