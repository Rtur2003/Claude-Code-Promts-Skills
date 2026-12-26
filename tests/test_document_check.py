"""Tests for plugins/apei-office/skills/document-check. The contracts are invented."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write
from test_workbook_check import deleted, inserted, load, make_docx, run

tool = load("document-check", "check_document")
facts = load("document-check", "facts")

CLEAN = """# Service agreement

This agreement is made between Acme Widgets Ltd. (the “Supplier”) and Bolt Trading Ltd. (the “Customer”).

1. Definitions
1.1 “Services” means the work in Schedule 1.
1.2 “Fee” means USD 5,000 (five thousand US dollars).

2. Payment
2.1 The Customer shall pay the Fee for the Services within thirty (30) days.
2.2 Late payment is covered by clause 3.2(a).

3. Termination
3.1 The Supplier may end this agreement under clause 2.1.
3.2 Notice must be given:
(a) in writing; and
(b) before Monday, 5 January 2026.

Schedule 1 Services
"""
TURKISH = """HİZMET SÖZLEŞMESİ

İşbu sözleşme Örnek Yazılım A.Ş. (bundan sonra “Yüklenici” olarak anılacaktır) ile Deneme Ticaret Ltd. Şti. (“Müşteri”) arasında yapılmıştır.

MADDE 1 – KONU
1.1. “Hizmet”: Ek-1’de sayılan işlerdir.
1.2. Müşteri, Hizmet için 5.000,00 TL (beşbin Türk Lirası) öder.

MADDE 2 – SÜRE
2.1. Yüklenici işi otuz (30) gün içinde bitirmelidir.
2.2. Gecikmede 1.2 maddesi ve 6098 sayılı Türk Borçlar Kanunu’nun 125. maddesi uygulanır.

MADDE 3 – FESİH
3.1. Taraflar 5 Ocak 2026 Pazartesi gününe kadar Madde 2.1 uyarınca fesih bildirebilir.

EK-1 İŞ LİSTESİ
"""


class DocumentCase(TempCase):
    def check(self, content, *args, name="sözleşme taslağı/contract şu.md", **more):
        """{(severity, rule)}; `content` is text, or a list of paragraphs for a .docx file."""
        path = self.root / name
        if isinstance(content, str):
            write(self.root, {name: content})
        else:
            path = make_docx(path.with_suffix(".docx"), content, **more)
        self.code, output = call_main(tool, path, "--format", "json", *args)
        self.data = json.loads(output)
        self.text = json.dumps(self.data, ensure_ascii=False)
        return {(f["severity"], f["rule"]) for f in self.data["findings"]}

    def where(self, rule):
        return next(f["path"].partition("#")[2] or f["line"] for f in self.data["findings"] if f["rule"] == rule)


class Clean(DocumentCase):
    def test_clean_documents_are_quiet(self):
        for text in (CLEAN, TURKISH):
            self.assertEqual((self.check(text), self.code, self.data["not_checked"]), (set(), 0, []), text[:20])


class References(DocumentCase):
    def test_dead_clause(self):
        self.assertEqual(self.check(CLEAN.replace("clause 2.1", "clause 2.7")), {("HIGH", "dead-reference")})
        self.assertIn("clause 2 has 2.1, 2.2", self.text)
        self.assertEqual(self.where("dead-reference"), 14)
        self.assertEqual(self.check(CLEAN.replace("clause 2.1", "Section 9")), {("HIGH", "dead-reference")})
        self.assertEqual(self.check(CLEAN.replace("3.2(a)", "3.2(d)")), {("MEDIUM", "dead-reference")})

    def test_a_letter_in_a_clause_without_lettered_parts(self):
        plain = "Agreement\n\n1. Scope\nThe Supplier does the work.\n\n2. Payment\nThe Customer pays within thirty days.\n\n3. End\nEither side may end it.\n\n4. General\nSection 2(c) stays in force.\n"
        self.assertEqual(self.check(plain), {("MEDIUM", "dead-reference")})
        self.assertIn("clause 2 has no lettered parts", self.text)
        self.assertEqual(self.check(CLEAN.replace("clause 2.1", "clause 2.1(b)")), {("MEDIUM", "dead-reference")})
        inline = plain.replace("within thirty days", "(a) in full, (b) in euros, and (c) within thirty days")
        self.assertEqual(self.check(inline), set())
        self.assertEqual(self.check(inline.replace("2(c)", "2(d)")), {("MEDIUM", "dead-reference")})
        for lost in ("The Customer pays:\n- in full;\n- in euros;\n- on time.", "The Customer pays:\n\nin full;\n\nin euros;\n\non time."):  # a list that lost its letters
            self.assertEqual(self.check(plain.replace("The Customer pays within thirty days.", lost)), set(), lost)
        numbered = plain.replace("2. Payment\nThe Customer pays within thirty days.", "2. Payment. The Customer pays:\n\n    1. in full;\n\n    2. in euros;\n\n    3. on time.")
        self.assertEqual(self.check(numbered), set())
        self.assertEqual(self.check(plain.replace("The Customer pays within", "2.1 The Customer pays.\n2.2 It pays within")), {("MEDIUM", "dead-reference")})
        self.assertEqual(self.check(plain.replace("Section 2(c)", "Section 2(c) of the Companies Act")), set())

    def test_sections_of_a_law_are_not_references(self):
        for words in ("Section 9 of the Companies Act", "sections 4 and 5 of the Sale of Goods Act", "GDPR Article 28", "15 U.S.C. § 78", "Section 409A of the Code", "Article 6 GDPR"):
            self.assertEqual(self.check(CLEAN.replace("clause 2.1", words)), set(), words)

    def test_turkish(self):
        self.assertEqual(self.check(TURKISH.replace("Madde 2.1 uyar", "Madde 2.4 uyar")), {("HIGH", "dead-reference")})
        self.assertEqual(self.check(TURKISH.replace("1.2 maddesi", "7. maddesi")), {("HIGH", "dead-reference")})
        self.assertEqual(self.check(TURKISH.replace("Hizmet”: Ek-1", "Hizmet”: Ek-2")), {("MEDIUM", "missing-attachment")})

    def test_automatic_numbers_in_word(self):
        text = [(0, "Term"), (1, "This agreement starts on 1 March 2026."), (1, "It ends:"), (2, "after one year; or"), (2, "under clause 2.1."), (0, "Notices"), (1, "Notices under clause 1.2(b) must be written."), (0, "Law"), (1, "English law applies.")]
        self.assertEqual(self.check(text), set())
        self.assertEqual(self.check([*text[:6], (1, "Notices under clause 1.4 must be written."), *text[7:]]), {("HIGH", "dead-reference")})
        self.assertEqual(self.where("dead-reference"), "clause 2.1")

    def test_error_text_of_word_and_footnotes(self):
        self.assertEqual(self.check(["See Error! Reference source not found."]), {("HIGH", "dead-reference")})
        self.assertEqual(self.check([(0, "A"), (0, "B"), (0, "C")], footnotes=["Compare clause 8."]), {("HIGH", "dead-reference")})

    def test_unnumbered_document_is_not_a_pass(self):
        self.check("One text.\n\nSee clause 4, clause 5, and clause 6.\n")
        self.assertEqual(self.code, 2)

    def test_attachments(self):
        self.assertEqual(self.check(CLEAN.replace("work in Schedule 1", "work in Schedule 2")), {("MEDIUM", "missing-attachment")})
        self.assertEqual(self.check(CLEAN.replace("work in Schedule 1", "work in Exhibit B")), {("LOW", "missing-attachment")})

    def test_numbering(self):
        self.assertEqual(self.check(CLEAN.replace("2.2 Late payment is covered by clause 3.2(a).", "2.3 Late payment is covered by clause 3.2(a).\n2.4 Interest is 4%.\n2.6 Costs follow.")), {("MEDIUM", "numbering")})
        self.assertEqual(len(self.data["findings"]), 2)
        self.assertEqual(self.check("1. milk\n2. bread\n\nThen:\n\n1. pay\n2. leave\n4. sleep\n"), set())  # plain lists


class Terms(DocumentCase):
    def test_unused_and_defined_twice(self):
        self.assertEqual(self.check(CLEAN.replace("1.2 “Fee”", "1.2 “Tax” means VAT.\n1.3 “Fee”")), {("LOW", "unused-term")})
        self.assertEqual(self.check(CLEAN.replace("2.2 Late", "2.2 “Fee” means the price list.\n2.3 Late")), {("MEDIUM", "defined-twice")})
        self.assertEqual(self.check(CLEAN.replace("2.2 Late", "2.2 “Fee” has the meaning given in clause 1.2.\n2.3 Late")), set())

    def test_undefined(self):
        more = "2.3 The Goods are sold. The Customer inspects the Goods. Risk in the Goods passes.\n\n3. Term"
        self.assertEqual(self.check(CLEAN.replace("\n3. Term", more)), {("LOW", "undefined-term")})
        self.assertEqual(self.check(CLEAN.replace("\n3. Term", "2.3 The Supplier keeps the Source Code (as defined below).\n\n3. Term")), {("MEDIUM", "undefined-term")})
        self.assertEqual(self.check(CLEAN.replace("\n3. Term", "2.3 The Customers of the Supplier, the United Kingdom, the High Court, and every January count.\n\n3. Term")), set())

    def test_turkish_terms(self):
        self.assertEqual(self.check(TURKISH.replace("1.2. Müşteri", "1.2. “Bedel” ücreti ifade eder.\n1.3. Müşteri").replace("1.2 madde", "1.3 madde")), {("LOW", "unused-term")})
        self.assertEqual(self.check(TURKISH.replace("Yüklenici işi", "Yüklenici'nin ekibi işi")), set())  # endings count as use

    def test_company_names(self):
        self.assertEqual(self.check(CLEAN.replace("3.2 Notice", "3.2 For Acme Widgets PLC, notice")), {("MEDIUM", "party-name")})
        self.assertEqual(self.check(CLEAN.replace("3.2 Notice", "3.2 For Acme Widgtes Ltd., notice")), {("MEDIUM", "party-name")})
        self.assertEqual(self.check(CLEAN.replace("3.2 Notice", "3.2 For ACME Widgets Limited and Acme Widgets GmbH, notice")), set())


class Leftovers(DocumentCase):
    def test_blanks_placeholders_brackets(self):
        for text in ("Signed in ______ on time.", "The price is [●].", "The buyer is {{name}}.", "The buyer is [Company name].", "Delivery: TBD", "Bedel ………… TL olur."):
            self.assertEqual(self.check(text), {("MEDIUM", "leftover")}, text)
            self.assertEqual(self.check(text, "--final"), {("HIGH", "leftover")})
        for text in ("See the [price list](https://example.com) and note [1].", "- [ ] read\n- [x] sign", "He said “[t]he end” [sic].", "Name: ____________\n\nDate: ____________", "Payment ........ 4"):
            self.assertEqual(self.check(text), set(), text)

    def test_word_marks(self):
        text = ["Clean text.", run("Price ") + deleted("10") + inserted("12") + run(" euros.")]
        self.assertEqual(self.check(text), {("MEDIUM", "tracked-change")})
        self.assertEqual(self.check(["Clean text."], comments=["is this right?"]), {("MEDIUM", "comment")})
        self.assertEqual(self.check([run("open point", '<w:rPr><w:highlight w:val="yellow"/></w:rPr>')], "--final"), {("HIGH", "highlight")})
        self.assertEqual(self.check([run("bold", "<w:rPr><w:b/></w:rPr>")], "--final"), set())


class Facts(DocumentCase):
    def test_dates(self):
        for text in ("Due on 31 June 2026.", "Due on February 29, 2027.", "Son gün 31 Haziran 2026.", "Son gün 30.02.2026.", "On 2026-04-31."):
            self.assertEqual(self.check(text), {("HIGH", "impossible-date")}, text)
        for text in ("Due Tuesday, 5 January 2026.", "5 Ocak 2026 Salı günü."):
            self.assertEqual(self.check(text), {("HIGH", "weekday-mismatch")}, text)
        for text in ("Due on 29 February 2028.", "As of 9.13.2024.", "Due Monday, January 5, 2026.", "Section 31.6.2026-B", "Son gün 1 MAYIS 2026 Cuma."):
            self.assertEqual({r for _, r in self.check(text)} & {"impossible-date", "weekday-mismatch"}, set(), text)

    def test_words_against_figures(self):
        for text in ("within thirty (60) days", "Five Thousand Dollars ($50,000)", "15 (yirmi) gün", "50.000,00 TL (beşbin Türk Lirası)", "ten percent (15%)"):
            self.assertEqual(self.check(text), {("HIGH", "words-against-figures")}, text)
        for text in ("one or more (2)", "two and one-half (2.5)", "Five Thousand and 50/100 Dollars ($5,000.50)", "1.250,75 TL (binikiyüzelli TL yetmişbeş kuruş)", "yüzde on (%10)", "one hundred percent (100%)", "one to five (1-5)", "nineteen ninety (1990)"):
            self.assertEqual({r for _, r in self.check(text)}, set(), text)

    def test_number_words(self):
        for text, value in (("two million three hundred thousand and one", 2300001), ("ninety-nine", 99), ("twenty ten", None), ("hundred thousand", 100000)):
            self.assertEqual(facts.english_number(text), value, text)
        for text, value in (("ikibinbeşyüz", 2500), ("BEŞ BİN İKİ YÜZ ELLİ", 5250), ("KIRK", 40), ("onbir", 11), ("binyüz", 1100), ("üç yüz kırk beş bin altı yüz yedi", 345607), ("on on", None), ("biryüz", None)):
            self.assertEqual(facts.turkish_number(text), value, text)

    def test_obligations(self):
        self.check(CLEAN, "--obligations")
        self.assertIn("2.1          must", "\n".join(self.data["notes"]))
        self.assertIn("3.1          may", "\n".join(self.data["notes"]))
        self.check(TURKISH, "--obligations")
        self.assertIn("2.1          must", "\n".join(self.data["notes"]))
        self.assertNotIn("anılacaktır", "\n".join(self.data["notes"]))

    def test_obligations_in_a_list(self):
        self.check("1. Use. The Tenant shall not:\n\n(a) sublet the flat;\n\n(b) keep pets.\n\n2. Rent. The Tenant is responsible for the bills.\n\n3. End. Either party may end it.\n", "--obligations")
        lines = [" ".join(n.split()) for n in self.data["notes"]]
        for expected in ("1(a) must not Tenant (a) sublet", "1(b) must not Tenant (b) keep pets"):
            self.assertTrue(any(line.startswith(expected) for line in lines), (expected, lines))
        self.assertFalse(any(line.startswith("2 ") for line in lines))  # so the list has to say that it can miss one
        self.assertIn("not complete", " ".join(lines))

    def test_turkish_reference_with_the_number_first(self):
        text = "1. Konu\n1.1. Yazılım.\n\n2. Bedel\n2.1. Ödenir.\n2.2. Gecikme halinde {}. madde uygulanır.\n\n3. Süre\n3.1. Bir yıl.\n3.2. Yenilenir.\n"
        self.assertIn(("HIGH", "dead-reference"), {f[:2] for f in self.check(text.format("3.5"))})
        self.assertEqual(self.check(text.format("3.2")), set())
        self.assertEqual(self.check(text.format("6502 sayılı Kanun'un 48.1")), set())


    def test_turkish_duties_in_the_present_tense(self):
        self.check("""HİZMET SÖZLEŞMESİ

Bu sözleşme Örnek A.Ş. (bundan böyle "Yüklenici" olarak anılacaktır) ile Deneme Ltd. Şti. (bundan böyle "Müşteri" olarak anılacaktır) arasındadır.

1.1. Müşteri, Yüklenici'ye aylık 85.000 TL öder.
1.2. Faturalar 30 gün içinde ödenir.
1.3. Yüklenici gizli bilgileri kimseye açıklamaz.
1.4. Taraflar sözleşmeyi feshedebilir.
1.5. Sözleşme 1 Mart 2026 tarihinde yürürlüğe girer.
1.6. Ekler sözleşmenin ayrılmaz parçasıdır.
1.7. Bu karar geçerli olur.
""", "--obligations")
        lines = [" ".join(n.split()) for n in self.data["notes"]]
        for expected in ("1.1 must Müşteri", "1.2 must ?", "1.3 must not Yüklenici", "1.4 may each party"):
            self.assertTrue(any(line.startswith(expected) for line in lines), (expected, lines))
        for clause in ("1.5", "1.6", "1.7"):
            self.assertFalse(any(line.startswith(clause) for line in lines), (clause, lines))
        self.assertIn("present tense", self.text)

    def test_german(self):
        text = "Dienstvertrag zwischen der Muster GmbH und der Probe GmbH.\n\n1. Der Auftragnehmer hat die Leistung bis zum {} zu erbringen.\n2. Der Auftraggeber zahlt binnen dreißig ({}) Tagen und nicht später.\n3. Der Auftragnehmer darf die Unterlagen nicht weitergeben.\n"
        self.assertEqual(self.check(text.format("30. Juni 2026", "30"), "--obligations"), set())
        self.assertTrue(any("must not" in n and "Auftragnehmer" in n for n in self.data["notes"]))
        self.assertEqual(self.check(text.format("31. Juni 2026", "60")), {("HIGH", "impossible-date"), ("HIGH", "words-against-figures")})

    def test_amounts_in_the_form_of_the_document(self):
        self.check("Bedel 95.000 TL (seksenbeşbin Türk Lirası) olarak belirlenmiştir ve ödenir.")
        self.assertIn("The words say 85.000, the figure says 95.000", self.text)
        self.check("The fee is eighty-five thousand (95,000) dollars.")
        self.assertIn("The words say 85,000, the figure says 95,000", self.text)

    def test_german_number_words(self):
        for text, value in (("fünfundvierzig", 45), ("zwölftausendfünfhundert", 12500), ("siebzehn", 17), ("einhunderteins", 101), ("zwei Millionen", 2_000_000), ("und", None), ("dreizwei", None)):
            self.assertEqual(facts.german_number(text), value, text)


class Input(DocumentCase):
    def test_not_checked(self):
        for name, data in (("old.doc", b"\xd0\xcf\x11\xe0"), ("scan.pdf", b"%PDF"), ("torn.docx", b"PK torn"), ("empty.md", b"")):
            (self.root / name).write_bytes(data)
            code, output = call_main(tool, self.root / name)
            self.assertEqual(code, 2, name)
        self.assertEqual(call_main(tool, self.root / "none.md")[0], 2)

    def test_windows_text(self):
        (self.root / "eski.txt").write_bytes("Son gün 31 Haziran 2026, Ağrı.".encode("cp1254"))
        self.assertEqual(call_main(tool, self.root / "eski.txt")[0], 1)

    def test_folder(self):
        write(self.root, {"a.md": CLEAN, "b/c.txt": TURKISH})
        code, output = call_main(tool, self.root)
        self.assertEqual(code, 0)
        self.assertIn("2 documents checked", output)


if __name__ == "__main__":
    unittest.main()
