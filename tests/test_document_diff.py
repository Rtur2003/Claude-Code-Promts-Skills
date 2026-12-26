"""Tests for plugins/apei-office/skills/document-diff. The contracts are invented."""

import json
import os
import shutil
import stat
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write
from test_workbook_check import deleted, inserted, load, make_docx, run

tool = load("document-diff", "diff_documents")

OLD = """# Supply agreement

1. Payment. The Customer shall pay each invoice within thirty (30) days. The Customer pays USD 5,000 per month.
2. Liability. The liability of the Supplier is capped at 10% of the yearly fee, except as stated in Section 4.
3. Termination. Either party may terminate this agreement on 60 days written notice.
4. Confidentiality. The Supplier shall not disclose the data of the Customer.
5. Law. This agreement is governed by the laws of Ireland. The Supplier and the Customer accept the courts of Dublin.
"""
TURKISH = "MADDE 1 – ÜCRET\n1.1. Müşteri, bedeli otuz (30) gün içinde ödemelidir.\n1.2. Aylık bedel 5.000 TL’dir.\n\nMADDE 2 – SÜRE\n2.1. Sözleşme 1 Mart 2026 tarihinde başlar.\n"


class DiffCase(TempCase):
    def compare(self, old, new, *args):
        folder = self.root / "sürümler 2026"
        write(folder, {"eski ş.md": old, "yeni ş.md": new})
        return self.run_tool(folder / "eski ş.md", folder / "yeni ş.md", *args)

    def run_tool(self, *args):
        """{(severity, rule)}"""
        self.code, output = call_main(tool, *args, "--format", "json")
        self.data = json.loads(output)
        self.text = "\n".join([f["message"] + " | " + f["evidence"] for f in self.data["findings"]] + self.data["notes"])
        return {(f["severity"], f["rule"]) for f in self.data["findings"]}

    def change(self, one, two, *args, text=OLD):
        self.assertIn(one, text)
        return self.compare(text, text.replace(one, two), *args)


class Changes(DiffCase):
    def test_same_text(self):
        self.assertEqual((self.compare(OLD, OLD), self.code), (set(), 0))

    def test_figures(self):
        for one, two, words in (("thirty (30)", "sixty (60)", "30 days -> 60 days"), ("USD 5,000", "USD 50,000", "USD 5,000 -> USD 50,000"), ("10%", "100%", "10% -> 100%"), ("60 days", "60 business days", "60 days -> 60 business days")):
            self.assertEqual(self.change(one, two), {("HIGH", "changed")}, one)
            self.assertIn(words, self.text)
        self.assertEqual(self.code, 1)

    def test_same_figure_in_other_words_is_no_change(self):
        for one, two in (("thirty (30)", "30"), ("thirty (30)", "thirty"), ("USD 5,000", "USD 5,000.00"), ("10%", "10 percent"), ("each invoice", "every invoice")):
            self.assertEqual((self.change(one, two), self.code), (set(), 0), one)

    def test_duty_right_and_negation(self):
        self.assertEqual(self.change("shall pay", "may pay"), {("HIGH", "changed")})
        self.assertIn("shall -> may (it requires -> it allows)", self.text)
        self.assertEqual(self.change("shall not disclose", "shall disclose"), {("HIGH", "changed")})
        self.assertEqual(self.change(", except as stated", ", as stated"), {("HIGH", "changed")})
        self.assertEqual(self.change("shall not disclose", "won’t disclose"), set())
        for one, two in (("We are not bound", "We’re not bound"), ("Not one of us is bound", "No one of us is bound"), ("Our Terms of Policy apply", "Our Terms of Policies apply")):
            self.assertEqual(self.compare(OLD + one + " by this page.\n", OLD + two + " by this page.\n"), set(), one)

    def test_parties_names_and_scope(self):
        self.assertEqual(self.change("of the Supplier is capped", "of the Customer is capped"), {("HIGH", "changed")})
        self.assertIn("Supplier -> Customer", self.text)
        self.assertEqual(self.change("laws of Ireland", "laws of Delaware"), {("HIGH", "changed")})
        self.assertEqual(self.change("written notice", "notice"), {("MEDIUM", "changed")})

    def test_turkish(self):
        self.assertEqual(self.change("otuz (30)", "kırkbeş (45)", text=TURKISH), {("HIGH", "changed")})
        self.assertIn("30 days -> 45 days", self.text)
        self.change("5.000 TL", "50.000 TL", text=TURKISH)
        self.assertIn("5.000 TL -> 50.000 TL", self.text)  # in the form of the document
        self.assertEqual(self.change("ödemelidir", "ödeyebilir", text=TURKISH), {("HIGH", "changed")})
        self.change("1 Mart 2026", "1 Mayıs 2026", text=TURKISH)
        self.assertIn("2026-03-01 -> 2026-05-01", self.text)

    def test_the_last_line_claims_only_what_was_compared(self):
        self.compare(OLD + "6. Scope. The goods are dispatched on Mondays.\n", OLD + "6. Scope. The goods are delivered on Mondays.\n")
        self.assertIn("does not understand the sentences", self.text)
        self.assertNotIn("without a change", self.text)

    def test_added_renewal_clause(self):
        for clause in ("After that date this Agreement renews automatically for successive periods of twelve months.", "This Agreement will be renewed for a further year unless a party objects.",
                       "Sözleşme, süre sonunda kendiliğinden aynı süreyle uzar.", "Sözleşme aynı şartlarla yenilenmiş sayılır.", "Der Vertrag verlängert sich um ein Jahr."):
            self.assertEqual(self.compare(OLD, OLD + f"6. {clause}\n"), {("HIGH", "clause-added")}, clause)
            self.assertIn("renewal", self.text)
        self.assertEqual(self.compare(OLD, OLD + "6. The Customer may uzaktan call the Supplier.\n"), {("MEDIUM", "clause-added")})

    def test_laws_and_years_are_no_quantities(self):
        self.compare(OLD, OLD + "6. Data. Regulation (EU) 2016/679 and the Data Protection Act 2018 apply.\n")
        self.assertNotIn("Figures", self.text)
        self.assertEqual(self.compare(OLD + "6. The Data Protection Act 1998 applies.\n", OLD + "6. The Data Protection Act 2018 applies.\n"), {("HIGH", "changed")})
        self.assertIn("1998 -> 2018", self.text)

    def test_a_party_that_is_renamed_everywhere_is_one_finding(self):
        self.assertEqual(self.compare(OLD, OLD.replace("Customer", "Client")), {("MEDIUM", "renamed")})
        self.assertIn('"Customer" is called "Client"', self.text)
        self.assertEqual(self.compare(OLD, OLD.replace("Customer", "Client").replace("Client shall pay", "Supplier shall pay")), {("MEDIUM", "renamed"), ("HIGH", "changed")})

    def test_the_same_currency(self):
        self.assertEqual(self.change("USD 5,000", "$5,000"), set())
        self.assertEqual(self.change("USD 5,000", "€5,000"), {("HIGH", "changed")})

    def test_wording_only(self):
        self.assertEqual(self.change("Either party", "Each party"), set())
        self.assertIn("1 more paragraph changed in wording", self.text)
        self.assertEqual(self.change("Either party", "Each party", "--all"), {("LOW", "wording")})
        self.assertEqual(self.change("The Customer pays USD", "the customer pays USD"), set())
        self.assertIn("differ only in capital letters", self.text)


class Clauses(DiffCase):
    def lines(self, *numbers):
        head, *clauses = OLD.split("\n\n")[0], *OLD.split("\n\n")[1].strip().split("\n")
        return head + "\n\n" + "\n".join(f"{i}." + clauses[n - 1].split(".", 1)[1] for i, n in enumerate(numbers, 1)) + "\n"

    def test_removed_and_added(self):
        found = self.compare(OLD, self.lines(1, 2, 3, 4))
        self.assertEqual(found, {("HIGH", "clause-removed")})
        self.assertIn("governing law or courts", self.text)
        self.assertEqual(self.compare(OLD, OLD + "6. Renewal. This agreement renews itself automatically every year.\n"), {("HIGH", "clause-added")})
        self.assertEqual(self.compare(OLD, OLD + "6. Language. Both sides write to each other in English.\n"), {("MEDIUM", "clause-added")})
        self.assertEqual(self.compare(OLD, OLD + "6. Penalty. The Supplier owes a penalty of USD 900 for each day of delay.\n"), {("HIGH", "clause-added")})

    def test_moved_clause_and_stale_reference(self):
        found = self.compare(OLD, self.lines(1, 4, 2, 3, 5))
        self.assertEqual(found, {("LOW", "moved"), ("HIGH", "stale-reference")})
        self.assertIn("still says clause 4, but the old clause 4 is now 2", self.text)
        self.assertEqual(self.compare(OLD, self.lines(1, 4, 2, 3, 5).replace("Section 4", "Section 2")), {("LOW", "moved")})
        self.assertIn("1 clause references follow the new numbering", self.text)

    def test_reference_to_a_removed_clause(self):
        self.assertIn(("HIGH", "stale-reference"), self.compare(OLD, self.lines(1, 2, 3, 5)))
        self.assertIn("the old clause 4 was removed, and another clause has that number now", self.text)

    def test_changed_reference(self):
        self.assertEqual(self.change("Section 4", "Section 5"), {("HIGH", "reference")})


class Word(DiffCase):
    TEXT = ["The Customer shall pay within 30 days.", "The Supplier delivers in May.", "Either party may leave on notice."]

    def word(self, paragraphs, **more):
        old = make_docx(self.root / "eski ş.docx", self.TEXT)
        return self.run_tool(old, make_docx(self.root / "yeni ş.docx", paragraphs, **more))

    def test_tracked_changes_are_reported_once(self):
        tracked = [run("The Customer shall pay within ") + deleted("30") + inserted("60") + run(" days."), *self.TEXT[1:]]
        self.assertEqual(self.word(tracked), {("HIGH", "changed")})
        self.assertIn("no edit was hidden", self.text)

    def test_untracked_edit(self):
        tracked = [run("The Customer shall pay within ") + deleted("30") + inserted("60") + run(" days."), "The Supplier delivers in July.", self.TEXT[2]]
        self.assertIn(("HIGH", "untracked-edit"), self.word(tracked))
        self.assertIn("[-may-] {+july+}".lower(), self.text.lower())
        self.assertIn(("HIGH", "untracked-edit"), self.word(self.TEXT[:2], tracking=True))

    def test_file_that_does_not_track(self):
        self.assertEqual(self.word([self.TEXT[0].replace("30", "60"), *self.TEXT[1:]]), {("HIGH", "changed")})
        self.assertIn("does not claim to", self.text)

    def test_deleted_paragraph_that_is_tracked(self):
        self.assertEqual(self.word([self.TEXT[0], deleted(self.TEXT[1]), self.TEXT[2]]), {("MEDIUM", "clause-removed")})


class Pdf(DiffCase):
    """A small program stands in for pdftotext, so the tests do not need one."""

    def fake(self, texts):
        folder = self.root / "bin"
        folder.mkdir(exist_ok=True)
        for name, text in texts.items():
            (self.root / name).write_bytes(b"%PDF-1.7")
            (folder / (name + ".out")).write_text(text, encoding="utf-8")
        program = folder / "pdftotext"
        program.write_text(f"#!{sys.executable}\nimport os, sys\nname = os.path.basename(sys.argv[-2])\nsys.stdout.buffer.write(open(os.path.join({str(folder)!r}, name + '.out'), 'rb').read())\n", encoding="utf-8")
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        before = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", before)
        os.environ["PATH"] = str(folder)

    @unittest.skipIf(os.name == "nt", "the stand-in is a script with a shebang line")
    def test_two_pdf_files(self):
        pages = ["Supply agreement\n\n1. Payment. The Customer shall pay each invoice within 30\ndays after it was\nPage 1\n\f", "Supply agreement\nreceived. The Supplier con-\nfirms the pay-\nment.\n2. Law. Irish law applies.\nPage 2\n\f"]
        text = "".join(pages)
        self.fake({"a.pdf": text, "b.pdf": text.replace("within 30\ndays after it was", "within 60 days after it\nwas"), "c.pdf": text.replace("30\ndays after it was", "30 days after it was"), "scan.pdf": "\f\f"})
        self.assertEqual(self.run_tool(self.root / "a.pdf", self.root / "b.pdf"), {("HIGH", "changed")})
        self.assertIn("30 days -> 60 days", self.text)
        self.assertIn("read with pdftotext", self.text)
        self.assertEqual((self.run_tool(self.root / "a.pdf", self.root / "c.pdf"), self.code), (set(), 0))
        self.run_tool(self.root / "a.pdf", self.root / "scan.pdf")
        self.assertEqual(self.code, 2)
        self.assertIn("probably a scan", json.dumps(self.data))

    def test_without_the_program(self):
        (self.root / "a.pdf").write_bytes(b"%PDF-1.7")
        original, tool.read_document.__globals__["shutil"].which = shutil.which, lambda name: None
        self.addCleanup(setattr, shutil, "which", original)
        self.run_tool(self.root / "a.pdf", self.root / "a.pdf")
        self.assertEqual(self.code, 2)
        self.assertIn("Let Claude read the PDF", json.dumps(self.data))


class Input(DiffCase):
    def test_not_checked(self):
        write(self.root, {"a.md": OLD, "empty.md": ""})
        (self.root / "b.pdf").write_bytes(b"%PDF")
        for other in ("none.md", "empty.md", "b.pdf"):
            self.assertEqual(call_main(tool, self.root / "a.md", self.root / other)[0], 2)


if __name__ == "__main__":
    unittest.main()
