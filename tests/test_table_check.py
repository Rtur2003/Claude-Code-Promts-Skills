"""Tests for plugins/apei-data/skills/table-check. Tables are written here at run time."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notebook_check import load
from test_scripts import TempCase, call_main, write

tool = load("table-check", "check_table.py")
cells = sys.modules["cells"]


class TableCase(TempCase):
    def check(self, content, *args, name="my é table.csv", encoding="utf-8"):
        path = self.root / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode(encoding))
        code, self.output = call_main(tool, path, "--format", "json", *args)
        self.findings = json.loads(self.output)["findings"]
        return code, {(f["severity"], f["rule"]) for f in self.findings}

    def column(self, values, *args, name="value", other=None):
        """A table with an id, one neighbor column, and the given values."""
        other = other or (lambda n: f"w{n % 7}")
        lines = [f"no;{name};note"] + [f"{n};{v};{other(n)}" for n, v in enumerate(values, 1)]
        return self.check("\n".join(lines) + "\n", *args)[1]

    def line(self, rule):
        return next(f["line"] for f in self.findings if f["rule"] == rule)


class File(TableCase):
    def test_clean(self):
        self.assertEqual(self.check("id,name,amount\n1,Ada,2.50\n2,Bo,3.10\n3,\"Cem, Jr\",4.00\n"), (0, set()))

    def test_encodings(self):
        code, found = self.check("ad,şehir\nAyşe,İğdır\nIşık,Muş\n", encoding="cp1254")
        self.assertEqual(found, {("MEDIUM", "not-utf-8")})
        self.assertIn("Turkish", self.findings[0]["message"])
        self.check("nom,ville\nZoé,Orléans\n", encoding="cp1252")
        self.assertIn("Western", self.findings[0]["message"])
        self.assertEqual(self.check("ad,şehir\nAyşe,İğdır\n", encoding="utf-8-sig")[1], set())
        self.assertEqual(self.check("ad,şehir\nAyşe,İğdır\n", encoding="utf-16")[1], set())

    def test_damaged_letters(self):
        broken = "München".encode().decode("cp1252")
        self.assertEqual(self.column([broken, "Köln", "Bonn"]), {("HIGH", "broken-encoding")})
        self.assertEqual(self.column(["M\ufffdnchen", "Köln", "Bonn"]), {("HIGH", "lost-characters")})
        self.assertEqual(self.column(["Ävrö", "Ça va", "naïve â propos", "Ã", "São Paulo", "ÂGE"]), set())

    def test_rows(self):
        code, found = self.check("id,name,amount\n1,a,2\n2,b,c,3\n4,d\n")
        self.assertEqual((code, found), (1, {("HIGH", "ragged-rows")}))
        self.assertEqual(self.findings[0]["line"], 3)
        self.assertEqual(self.check("id,name\n1,\"two\nlines\"\n2,b\n")[1], set())
        self.assertEqual(self.check("id,name,\n1,a,\n2,b,\n\n")[1], set())

    def test_rows_inside_one_cell(self):
        rows = [f"{n},item {n},{n * 2}" for n in range(1, 40)]
        rows[9], rows[29] = '10,"5 inch pipe,20', '30,"6 inch pipe,60'  # the second mark closes the first one
        code, found = self.check("id,name,qty\n" + "\n".join(rows) + "\n")
        self.assertEqual((code, found, self.line("swallowed-rows")), (1, {("HIGH", "swallowed-rows")}, 11))
        self.assertIn("19 lines", self.output)
        letter = '"Dear Ada,\nthe parts, screws, and nuts are here.\nPlease check them, then sign.\nMany thanks, Bo\nand Cem"'
        self.assertEqual(self.check(f"id,name,note\n1,Ada,{letter}\n2,Bo,none\n"), (0, set()))

    def test_header(self):
        self.assertEqual(self.check("id,name,name\n1,a,b\n")[1], {("HIGH", "same-column-name")})
        self.assertEqual(self.check("1,2.5,Ada\n2,3.5,Bo\n3,4.5,Cem\n")[1], {("MEDIUM", "no-header")})
        self.assertEqual(self.check("country,2019,2020\nTR,1,2\n")[1], set())
        self.assertEqual(self.check("Report for May\n\nid,name,amount\n1,a,2\n2,b,3\n3,c,4\n4,d,4\n5,e,4\n")[1], {("MEDIUM", "lines-above-header")})
        self.assertEqual(self.findings[0]["line"], 3)

    def test_delimiters(self):
        for mark in ";\t|":
            self.assertEqual(self.check(f"id{mark}name{mark}note\n1{mark}a, b{mark}c\n2{mark}d, e{mark}f\n"), (0, set()))
        self.assertEqual(self.check("sep=;\nid;name\n1;a\n2;b\n"), (0, set()))

    def test_copies_and_totals(self):
        self.assertEqual(self.check("day,shop,amount\n1,a,2\n1,b,3\n1,a,2\n")[1], {("MEDIUM", "same-rows")})
        self.assertEqual(self.check("shop,amount\na,2\nb,3\nc,2\nd,4\nToplam,11\n")[1], {("MEDIUM", "total-row")})

    def test_json_lines(self):
        self.assertEqual(self.check('{"id": 1, "a": "x"}\n{"id": 2, "a": null}\n', name="a.jsonl"), (0, set()))
        self.assertEqual(self.check('{"id": 1}\n{"id": \n', name="a.jsonl")[1], {("HIGH", "broken-line")})

    def test_not_checked(self):
        self.assertEqual(self.check("")[0], 2)
        self.assertEqual(self.check(b"\0\1\2\3")[0], 2)
        self.assertEqual(call_main(tool, self.root / "none.csv")[0], 2)
        self.assertEqual(self.check("id\n1\n", "--key", "nope")[0], 2)
        write(self.root, {"empty/a.txt": "x"})
        self.assertEqual(call_main(tool, self.root / "empty")[0], 2)


class Numbers(TableCase):
    def test_decimal_marks(self):
        self.assertEqual(self.column(["12,5", "3,25", "7,1"]), {("LOW", "decimal-comma")})
        self.assertEqual(self.column(["12,5", "1.234", "7,1"]), {("MEDIUM", "decimal-comma")})
        self.assertEqual(self.column(["12,5", "12.5", "7,1"]), {("HIGH", "mixed-decimal-marks")})
        self.assertEqual(self.column(["1.234,56", "7,1", "12.345,00", "3"]), {("LOW", "decimal-comma")})
        self.assertEqual(self.column(["1,234.56", "7.1", "12,345.00", "3"]), set())
        self.assertEqual(self.column(["1.234", "2.345", "3.456"]), set())  # three decimals or thousands: the file gives no hint
        self.assertIn(("MEDIUM", "decimal-comma"), self.column(["1.234", "2.345", "3.456"], other=lambda n: f"{n},5"))
        self.assertEqual(self.column(["1,234", "2,345", "3,456"]), {("LOW", "unclear-comma")})
        self.assertEqual(self.column(["1.234", "2.345", "3.456", "1.200", "9.050"]), {("MEDIUM", "unclear-point")})
        self.assertEqual(self.column(["1.234", "2.345", "0.456", "1.2", "9.05"]), set())

    def test_values(self):
        for text, comma, value in (("1.234,56", True, 1234.56), ("1,234.56", False, 1234.56), ("12,5", True, 12.5), ("1.234", True, 1234), ("1.234", False, 1.234), ("1.234.567", True, 1234567), ("1 234,5", True, 1234.5), ("1,234", False, 1234), ("1,234", True, 1.234)):
            self.assertAlmostEqual(cells.value_of(text, cells.classify(text)[0], comma), value, msg=text)

    def test_units(self):
        self.assertEqual(self.column(["12 kg", "7 kg", "30 lb"]), {("HIGH", "mixed-units")})
        self.assertEqual(self.column(["₺12,50", "7,10 TL", "€3,20"]), {("HIGH", "mixed-units")})
        self.assertEqual(self.column(["12 kg", "7 kg", "30 kg"]), set())
        self.assertEqual(self.column(["MI-05", "IN-07", "12 A", "4 B"]), set())
        self.assertEqual(self.column(["12 kg", "7 kg", "30 kg", "8", "9", "11"]), {("MEDIUM", "unit-sometimes")})

    def test_no_value(self):
        base = [str(20 + n % 40) for n in range(200)]
        self.assertEqual(self.column([*base, "-999", "-999", "-999"]), {("MEDIUM", "number-as-missing")})
        self.assertEqual(self.column([*base, "9999", "9999", "9999"]), {("MEDIUM", "number-as-missing")})
        self.assertEqual(self.column([str(n * 100) for n in range(120)] + ["999"] * 3), set())
        self.assertEqual(self.column([str(n - 1) for n in range(100)]), set())
        self.assertIn(("MEDIUM", "missing-word"), self.column([*base, "-", "yok"]))
        self.assertEqual(self.column([*base, "", "NA"]), {("LOW", "missing-styles")})

    def test_codes_of_a_survey(self):
        found = {("MEDIUM", "number-as-missing")}
        scale = [str(1 + n % 5) for n in range(120)]
        self.assertEqual(self.column([*scale, *["99"] * 28]), found)
        self.assertEqual(self.line("number-as-missing"), 122)
        self.assertIn("88, 98 and 99 stand", (self.column([*scale, "88", "98", "99"]), self.findings[0]["message"])[1])
        self.assertEqual(self.column([*scale, *["-9"] * 4, *["-8"] * 3]), found)
        self.assertEqual(self.column([*scale, *["9"] * 8]), {("LOW", "number-as-missing")})
        many = "\n".join(["a,b,c,d"] + [",".join([str(1 + n % 4)] * 4) for n in range(100)] + ["99,99,99,99"] * 9)
        self.assertEqual(self.check(many)[1] - {("MEDIUM", "same-rows")}, found)  # one finding for four questions
        self.assertEqual(sum(f["rule"] == "number-as-missing" for f in self.findings), 1)
        self.assertEqual(self.column([str(n % 40) for n in range(200)] + ["-1"] * 9, name="visit_day"), set())  # the day before the first one
        for quiet in ([*scale, "6", "7", "9", "9", "9"], [str(n % 100) for n in range(300)], [str(n % 13 - 3) for n in range(200)], [str(1 + n % 12) for n in range(100)] + ["99"], [*scale, *["0", "-1"] * 9], ["0", "1", "-1"] * 60,
                      [str(n % 30) for n in range(200)] + ["-7", "-1"] * 9):
            self.assertEqual(self.column(quiet), set(), quiet[-3:])

    def test_a_code_in_one_row(self):
        amounts = [f"{20 + n % 170}.50" for n in range(400)]
        for code in ("-999", "-99", "-9999.00", "99999"):
            self.assertEqual(self.column([*amounts, code]), {("MEDIUM", "number-as-missing")}, code)
        self.assertEqual(self.column([*amounts, "999"]), set())  # one large bill
        self.assertEqual(self.column([f"{n - 200}" for n in range(400)] + ["-999"]), set())

    def test_text_among_numbers(self):
        self.assertEqual(self.column([str(n) for n in range(100)] + ["about 7"]), {("MEDIUM", "text-among-numbers")})
        self.assertEqual(self.line("text-among-numbers"), 102)

    def test_impossible(self):
        self.assertEqual(self.column([f"{n % 90}.5" for n in range(100)] + ["141.2"], name="latitude"), {("HIGH", "impossible-number")})
        self.assertEqual(self.column([f"{n * 3}.5" for n in range(100)], name="longitude"), set())  # 0 to 360


class Codes(TableCase):
    def test_lost_zeros(self):
        short = ["1234", "934"] * 5 + [str(10_000 + n * 37) for n in range(60)]
        self.assertEqual(self.column(short, name="zip"), {("MEDIUM", "zeros-lost")})
        self.assertEqual(self.column(["01234", "00934", *short[10:]], name="zip"), {("LOW", "codes-with-zeros")})
        self.assertEqual(self.column(short, name="amount"), set())

    def test_zeros_lost_in_a_part(self):
        """Two exports in one file: one kept the zeros, one did not."""
        kept, rest = [f"0{1000 + n}" for n in range(138)], [str(10_000 + n * 91) for n in range(208)]
        self.assertEqual(self.column([*kept, *rest, *(str(2000 + n) for n in range(54))], name="zip"), {("MEDIUM", "zeros-lost")})
        self.assertIn("54 values have fewer", self.findings[0]["message"])
        self.assertEqual(self.line("zeros-lost"), 348)
        for quiet in ([*kept, *rest], ["01", "011", "0111", "02", "1", "11", "111", "1111"] * 9, [*kept, *rest, "0", "0", "0"], [f"{n:03}" for n in range(200)] + ["1000", "10000"] * 40):
            self.assertEqual(self.column(quiet, name="zip"), {("LOW", "codes-with-zeros")})

    def test_lost_digits(self):
        numbers = [str(8_690_000_000_000 + n) for n in range(30)]
        self.assertEqual(self.column([*numbers, "8.69E+12"], name="barcode"), {("HIGH", "digits-lost")})
        self.assertEqual(self.column([str(4_000_000_000_000_000 + n * 10 ** 7) for n in range(30)], name="tracking"), {("HIGH", "digits-lost")})
        self.assertEqual(self.column(["1.2E+15", "3.4E+12", "5.0E+13"], name="energy"), set())

    def test_spreadsheet_damage(self):
        self.assertEqual(self.column(["12", "#REF!", "13"]), {("HIGH", "spreadsheet-error")})
        self.assertEqual(self.column(["#sale", "#NVIDIA", "#1"]), set())
        self.assertEqual(self.column([f"GENE{n}" for n in range(40)] + ["2-Sep"]), {("MEDIUM", "turned-into-date")})
        self.assertEqual(self.column(["=SUM(A1:A3)", "x", "y"]), {("MEDIUM", "formula-in-cell")})
        self.assertEqual(self.column(["= to", "+90 212", "-", "@ada"]) - {("LOW", "missing-styles")}, set())

    def test_two_letter_codes(self):
        codes = [a + b for a in "BCDEFG" for b in "ABCDE"]
        self.assertEqual(self.column([*codes, "NA"], name="country"), {("MEDIUM", "na-is-a-code")})
        self.assertEqual(self.column(["US", "DE", "FR", "GB", "NA"] * 30, name="country"), {("MEDIUM", "na-is-a-code")})
        self.assertEqual(self.column(["EU", "AS", "SA", "NA"] * 30, name="continent"), {("MEDIUM", "na-is-a-code")})
        self.assertEqual(self.column(["US", "DE", "FR", "GB", "NA"] * 30, name="sent_to"), {("MEDIUM", "na-is-a-code")})
        self.assertEqual(self.column(["CA", "TX", "NY", "IL", "DE", "NA"] * 30, name="state"), set())
        self.assertEqual(self.column(["AB", "AO", "BB", "OO", "NA"] * 30, name="blood"), set())
        self.assertEqual(self.column(["low", "mid", "high", "NA"] * 30, name="region"), set())


class Dates(TableCase):
    def test_order(self):
        self.assertEqual(self.column(["13/04/2025", "04/25/2025", "03/04/2025"]), {("HIGH", "mixed-date-order")})
        self.assertEqual(self.column(["03/04/2025", "05/06/2025", "07/08/2025"]), {("MEDIUM", "unclear-date-order")})
        self.assertEqual(self.column(["03.04.2025", "05.06.2025", "17.08.2025"]), set())
        self.assertEqual(self.column(["2025-04-03", "2025-12-31"]), set())

    def test_swapped_by_a_spreadsheet(self):
        swapped = [f"2025-{1 + n % 12:02}-{1 + n * 5 % 12:02}" for n in range(12)] + [f"{13 + n}/03/2025" for n in range(8)]
        self.assertEqual(self.column(swapped), {("HIGH", "dates-swapped")})
        self.assertEqual(self.column(["2025-04-23", *swapped]), {("MEDIUM", "mixed-date-formats")})

    def test_impossible(self):
        self.assertEqual(self.column(["2025-02-30", "2025-02-28", "2025-03-01"]), {("HIGH", "impossible-date")})
        self.assertEqual(self.column(["2024-02-29", "29.02.2024", "31.12.2025"]), {("MEDIUM", "mixed-date-formats")})

    def test_day_numbers_and_empty_dates(self):
        dates = [f"2025-{1 + n % 12:02}-{1 + n % 28:02}" for n in range(60)]
        self.assertEqual(self.column([*dates, "45001", "45002", "45300"]), {("HIGH", "excel-day-number")})
        self.assertEqual(self.column([*dates, *["1970-01-01"] * 6]), {("MEDIUM", "date-as-missing")})

    def test_versions_are_no_dates(self):
        self.assertEqual(self.column(["1.2.3", "10.20.30", "2.13.99"]), set())


class Categories(TableCase):
    def test_variants(self):
        for one, two, reason in (("Izmir", "IZMIR", "upper and lower"), ("Ankara", "Ankara ", "spaces"), ("İstanbul", "istanbul", "Turkish"), ("ISPARTA", "ısparta", "Turkish"), ("Café", "Cafe\u0301", "Unicode")):
            found = self.column([one] * 15 + [two] * 3 + ["Bursa"] * 12)
            self.assertIn(("MEDIUM", "spelling-variants") if one != two.strip() else ("LOW", "outer-spaces"), found, one)
            if one != two.strip():
                self.assertIn(reason, " ".join(f["message"] for f in self.findings))
                self.assertNotIn(one, self.output)
        self.assertEqual(self.column(["A+", "A", "A-", "B"] * 10), set())

    def test_invisible(self):
        self.assertIn(("MEDIUM", "invisible-characters"), self.column(["Ankara", "Ankara\u200b", "Bursa\u00a0Merkez"]))

    def test_yes_and_no(self):
        self.assertEqual(self.column(["yes", "no", "TRUE", "FALSE"] * 6), {("MEDIUM", "mixed-yes-no")})
        self.assertEqual(self.column(["yes", "no"] * 12), set())


class Keys(TableCase):
    def test_key(self):
        content = "order,line,amount\n1,1,5\n1,2,6\n2,1,7\n2,1,8\n,1,9\n"
        self.assertEqual(self.check(content, "--key", "order,line")[1], {("HIGH", "key-not-unique"), ("HIGH", "key-empty")})
        self.assertEqual(self.line("key-not-unique"), 5)
        self.assertEqual(self.check(content.replace("2,1,8\n,1,9\n", ""), "--key", "order,line"), (0, set()))

    def test_almost_unique(self):
        ids = [str(n) for n in range(100)] + ["7"]
        self.assertEqual(self.check("order_id,amount\n" + "\n".join(f"{i},{n}" for n, i in enumerate(ids)) + "\n")[1], {("MEDIUM", "almost-unique")})

    def test_reference(self):
        write(self.root, {"customers.csv": "id,name\n007,Ada\n8,Bo\n"})
        reference = f"customer={self.root / 'customers.csv'}:id"
        code, found = self.check("order,customer\n1,7\n2,8\n3,9\n4,\n", "--ref", reference)
        self.assertEqual((code, found), (1, {("HIGH", "missing-reference")}))
        self.assertIn("2 rows (50.0%, 2 different values)", self.findings[0]["message"])
        self.assertIn("1 of them match when", self.findings[0]["message"])
        self.assertEqual(self.check("order,customer\n1,007\n2,8\n", "--ref", reference), (0, {("LOW", "codes-with-zeros")}))
        self.assertEqual(self.check("order,customer\n1,007\n", "--ref", "customer=none.csv:id")[0], 2)

    def test_baseline(self):
        make = lambda count, amount=lambda n: n + 100, kind="ab", head="id,amount,kind": head + "\n" + "\n".join(f"{n},{amount(n)},{kind[n % len(kind)]}" for n in range(count)) + "\n"
        write(self.root, {"old.csv": make(300)})
        old = ("--baseline", str(self.root / "old.csv"))
        self.assertEqual(self.check(make(310), *old), (0, set()))
        self.assertIn(("HIGH", "column-gone"), self.check(make(300, head="id,total,kind"), *old)[1])
        self.assertEqual(self.check(make(300, lambda n: (n + 100) * 100), *old)[1], {("MEDIUM", "other-scale")})
        self.assertIn(("MEDIUM", "more-gaps"), self.check(make(300, lambda n: "" if n % 3 else n + 100), *old)[1])
        self.assertIn(("HIGH", "type-changed"), self.check(make(300, lambda n: f"n{n}"), *old)[1])
        self.assertEqual(self.check(make(300, kind="aaac"), *old)[1], {("MEDIUM", "other-shares")})
        self.assertEqual(self.check(make(100), *old)[1], {("MEDIUM", "row-count")})

    def test_a_new_month_is_no_change(self):
        for old, new in ((lambda n: f"2025-03-{1 + n % 28:02}", lambda n: f"2025-04-{1 + n % 28:02}"), (lambda n: "2025-03", lambda n: "2025-04"), (lambda n: "March 2025", lambda n: "April 2025"), (lambda n: "Q1 2025", lambda n: "Q2 2025"),
                         (lambda n: f"2025-W{10 + n % 4}", lambda n: f"2025-W{14 + n % 4}"), (lambda n: f"{1 + n % 28:02}.03.2025", lambda n: f"{1 + n % 28:02}.04.2025")):
            write(self.root, {"old.csv": "id,when\n" + "\n".join(f"{n},{old(n)}" for n in range(200)) + "\n"})
            self.assertEqual(self.check("id,when\n" + "\n".join(f"{n},{new(n)}" for n in range(200)) + "\n", "--baseline", str(self.root / "old.csv"))[1] - {("LOW", "one-value")}, set(), new(1))
        write(self.root, {"old.csv": "id,shop\n" + "\n".join(f"{n},Shop {n % 9}" for n in range(200)) + "\n"})
        found = self.check("id,shop\n" + "\n".join(f"{n},Shop {20 + n % 9}" for n in range(200)) + "\n", "--baseline", str(self.root / "old.csv"))[1]
        self.assertEqual(found, {("MEDIUM", "other-shares")})


class Privacy(TableCase):
    def test_no_value_is_printed(self):
        rows = [f"{n},person{n}@posteo.de,+90 532 000 {n:04}" for n in range(60)]
        _, _ = self.check("id,email,phone\n" + "\n".join([*rows, rows[0], "7,PERSON7@posteo.de,=cmd|x!A1"]) + "\n")
        for private in ("posteo", "532", "cmd|"):
            self.assertNotIn(private, self.output)


class Folder(TableCase):
    def test_folder(self):
        write(self.root, {"a/one.csv": "id,name\n1,a\n", "a/two é.tsv": "id\tname\n1\ta\n2\ta\tb\n", "a/readme.md": "x"})
        code, output = call_main(tool, self.root / "a")
        self.assertEqual(code, 1)
        self.assertIn("two é.tsv:3", output)
        self.assertIn("2 tables checked", output)


if __name__ == "__main__":
    unittest.main()
