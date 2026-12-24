"""Tests for plugins/apei-office/skills/reconcile-lists. The amounts are invented."""

import csv
import datetime
import json
import random
import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write
from test_workbook_check import formula, load, make_xlsx

tool = load("reconcile-lists", "reconcile")
tables = load("reconcile-lists", "tables")


def read_result(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


class ListCase(TempCase):
    def compare(self, a, b, *args):
        """{(severity, rule, file, row)}; a and b are the texts of the two files."""
        folder = self.root / "Kasa defteri şubat"
        write(folder, {"a.csv": a, "b.csv": b})
        return self.run_tool(folder / "a.csv", folder / "b.csv", *args)

    def run_tool(self, *args):
        self.code, output = call_main(tool, *args, "--format", "json")
        self.data = json.loads(output)
        self.notes = "\n".join(self.data["notes"])
        return {(f["severity"], f["rule"], Path(f["path"]).stem, f["line"]) for f in self.data["findings"]}


class Reading(unittest.TestCase):
    def numbers(self, *values, forced=None):
        numbers, problems, style = tables.read_numbers(list(enumerate(values)), forced)
        return [n for _, n in numbers], [p[0] for p in problems], style

    def test_decimal_marks_are_decided_by_the_column(self):
        D = Decimal
        self.assertEqual(self.numbers("1.234,50", "1.234", "7")[0], [D("1234.50"), D(1234), D(7)])
        self.assertEqual(self.numbers("1,234.50", "1,234", "(5.00)", "3.10-", "$ 1'000.25", "−4.20", "12,34,567.80")[0], [D("1234.50"), D(1234), D(-5), D("-3.10"), D("1000.25"), D("-4.20"), D("1234567.80")])
        self.assertEqual(self.numbers("5.00 DR", "5.00 CR", "1 234.50 EUR", "₺12.00")[0], [D(-5), D(5), D("1234.50"), D(12)])
        self.assertEqual(self.numbers("0.1", "1079.3400000000001")[0], [D("0.1"), D("1079.34")])

    def test_ambiguity_is_reported(self):
        self.assertIsNone(self.numbers("1.234", "5.678")[2])
        self.assertIsNone(self.numbers("1,50", "2.50")[2])
        self.assertEqual(self.numbers("1.234", "5.678", forced=".")[0], [Decimal("1.234"), Decimal("5.678")])
        self.assertEqual(self.numbers("10.50", "1.234", "n/a")[1], [2, 1])  # 1.234 beside cents may be a thousand

    def test_dates(self):
        day = datetime.date
        read = lambda *values, forced=None: tables.read_dates(list(enumerate(values)), forced)
        self.assertEqual([d for _, d in read("13/02/2026", "03/04/2026")[0]], [day(2026, 2, 13), day(2026, 4, 3)])
        self.assertEqual([d for _, d in read("02/13/2026", "03/04/2026")[0]], [day(2026, 2, 13), day(2026, 3, 4)])
        self.assertIsNone(read("03/04/2026", "05/06/2026")[2])
        self.assertIsNone(read("13/02/2026", "02/13/2026")[2])
        self.assertEqual(read("13/02/2026", "99/99/2026", "03/04/2026")[2], "dmy")  # one impossible date decides nothing
        self.assertEqual([d for _, d in read("5 Ocak 2026", "01.03.2026", "Tue 10/14/25", "2026-02-01T10:00", "20260203", "March 5, 2026")[0]],
                         [day(2026, 1, 5), day(2026, 3, 1), day(2025, 10, 14), day(2026, 2, 1), day(2026, 2, 3), day(2026, 3, 5)])


class Matching(ListCase):
    A = "Invoice no,Date,Amount\nF-1,2026-03-01,100.00\nF-2,2026-03-02,250.50\n"

    def test_everything_matches(self):
        self.assertEqual(self.compare(self.A, "Ref;Date;Amount\nF-2;02.03.2026;250,50\nf 1;01.03.2026;100,00\n"), set())
        self.assertEqual(self.code, 0)
        self.assertIn("A minus B = 0.00", self.notes)

    def test_one_cent_is_found(self):
        found = self.compare(self.A, "Invoice no,Date,Amount\nF-1,2026-03-01,100.00\nF-2,2026-03-02,250.51\n")
        self.assertEqual((found, self.code), ({("HIGH", "amount-differs", "a", 3)}, 1))
        self.assertEqual(self.compare(self.A, "Invoice no,Date,Amount\nF-1,2026-03-01,100.00\nF-2,2026-03-02,250.51\n", "--tolerance", "0.01"), set())

    def test_sum_that_floats_get_wrong(self):
        rows = "ref,date,amount\n" + "".join(f"K{i},2026-01-05,0.10\n" for i in range(30))
        self.compare(rows, "ref,date,amount\nX9,2026-01-05,3.00\n")
        self.assertRegex(self.notes, r"all rows +30 rows +3\.00 +1 row +3\.00")

    def test_amount_and_date_window(self):
        bank = "date,text,amount\n2026-03-03,transfer,100.00\n2026-03-20,transfer,250.50\n"
        self.assertEqual(self.compare(self.A, bank), {("HIGH", "open-item", "a", 3), ("HIGH", "open-item", "b", 3)})
        self.assertIn("18 days away", self.data["findings"][0]["message"])
        self.assertEqual(self.compare(self.A, bank, "--days", "20"), set())

    def test_reference_inside_the_text(self):
        self.assertEqual(self.compare(self.A, "date,text,amount\n2026-05-03,PAYMENT INV F-1 THANKS,100.00\n2026-05-20,REF/F-2,250.50\n"), set())
        self.assertIn("reference in the text 2", self.notes)

    def test_keys_with_other_headers(self):
        self.assertEqual(self.compare("entry_id,txn_ref,date,amount\nL1,T-901,2026-01-01,5.00\nL2,T-902,2026-01-02,6.00\n", "txn_id,date,amount\nT-902,2026-02-02,6.00\nT-901,2026-02-01,5.00\n"), set())

    def test_opposite_sign(self):
        self.assertEqual(self.compare(self.A, "ref,date,amount\nF-1,2026-03-01,-100.00\nF-2,2026-03-02,-250.50\n"), set())
        self.assertIn("opposite sign", self.notes)
        self.assertEqual(self.compare(self.A, "ref,date,amount\nF-1,2026-03-01,-100.00\nF-2,2026-03-02,-250.50\n", "--sign", "same", "--key-only"), {("HIGH", "amount-differs", "a", 2), ("HIGH", "amount-differs", "a", 3)})

    def test_debit_and_credit_columns(self):
        self.assertEqual(self.compare("Tarih;Belge No;Borç;Alacak\n01.03.2026;F-1;100,00;\n02.03.2026;F-2;;250,50\n", "date,ref,amount\n2026-03-01,F-1,100.00\n2026-03-02,F-2,-250.50\n"), set())

    def test_money_received_is_shown_without_a_minus(self):
        bank = "Tarih;Açıklama;Borç;Alacak\n01.10.2026;HAVALE INV-101;;12.500,00\n02.10.2026;HAVALE INV-102;;3.250,50\n03.10.2026;HESAP ÜCRETİ;45,20;\n05.10.2026;GELEN HAVALE;;780,00\n06.10.2026;HAVALE INV-107;;500,00\n"
        books = "Tarih;Fatura No;Tutar\n01.10.2026;INV-101;12.500,00\n02.10.2026;INV-102;3.250,50\n04.10.2026;INV-103;990,00\n06.10.2026;INV-107;510,00\n"
        self.compare(bank, books, "--out", self.root / "out.csv")
        shown = "\n".join(f["message"] + " | " + f["evidence"] for f in self.data["findings"])
        for text in ("780.00 (Alacak)", "45.20 (Borç)", "INV-103, 2026-10-04, 990.00", "A has 500.00 (Alacak) and B has 510.00: a difference of 10.00"):
            self.assertIn(text, shown)
        self.assertNotRegex(shown, r"-\d+[.,\d]*\.\d\d")
        self.assertIn("a minus sign stands for 'Alacak'", self.notes)
        self.assertIn("money that came in", self.notes)
        written = (self.root / "out.csv").read_text(encoding="utf-8-sig")
        self.assertRegex(written, r"-780,00;;GELEN HAVALE;;Alacak")
        self.assertRegex(written, r"INV-103;2026-10-04;-990,00;;;;sign turned")

    def test_a_list_with_its_own_signs_keeps_them(self):
        self.compare("ref,date,amount\nF-1,2026-03-01,-100.00\nF-2,2026-03-02,40.00\n", "ref,date,amount\nF-3,2026-05-01,-7.00\n")
        shown = "\n".join(f["evidence"] for f in self.data["findings"])
        self.assertTrue("-100.00" in shown and "-7.00" in shown and " 40.00" in shown, shown)
        self.assertNotIn("minus sign", self.notes)

    def test_column_that_says_debit_or_credit(self):
        books = "Ref,Date,Amount\nF-1,2026-03-01,-100.00\nF-2,2026-03-02,250.50\n"
        for debit, credit, header in (("DEBIT", "CREDIT", "Type"), ("B", "A", "B/A"), ("Borç", "Alacak", "Yön"), ("S", "H", "S/H"), ("DR", "CR", "Dr/Cr")):
            bank = f"Ref;Date;{header};Amount\nF-1;2026-03-01;{debit};100.00\nF-2;2026-03-02;{credit};250.50\n"
            self.assertEqual(self.compare(bank, books), set(), header)
            self.assertIn("debits count as minus", self.notes)
        signed = "Ref,Date,Type,Amount\nF-1,2026-03-01,DEBIT,-100.00\nF-2,2026-03-02,CREDIT,250.50\n"
        self.assertEqual(self.compare(signed, books), set())  # the amounts have their sign already
        self.assertIn("were not used", self.notes)
        kinds = "Ref,Date,Type,Amount\nF-1,2026-03-01,A,-100.00\nF-2,2026-03-02,C,250.50\n"  # grades, not sides
        self.assertEqual(self.compare(kinds, books), set())
        self.assertNotIn("debit", self.notes)
        self.compare(kinds, books, "--type-a", "Type")
        self.assertEqual(self.code, 2)
        self.compare("Ref,Date,D/C,Amount\nF-1,2026-03-01,D,100.00\nF-2,2026-03-02,,250.50\n", books)
        self.assertEqual((self.code, self.data["not_checked"][0]["path"][-7:]), (1, "a.csv:3"))

    def test_opposite_signs_ask_for_the_column(self):
        self.compare(self.A + "F-3,2026-03-02,5.00\nF-4,2026-03-02,6.00\n", "Ref,Date,Amount\nF-1,2026-03-01,-100.00\nF-2,2026-03-02,250.50\nF-3,2026-03-02,5.00\nF-4,2026-03-02,6.00\n")
        self.assertIn("Is there a column that says debit or credit?", self.notes)

    def test_payment_and_receipt_columns(self):
        self.assertEqual(self.compare("Date,Ref,Payment,Receipt\n2026-03-01,F-1,100.00,\n2026-03-02,F-2,,250.50\n", "Ref,Date,Amount\nF-1,2026-03-01,-100.00\nF-2,2026-03-02,250.50\n"), set())
        self.assertIn("'Receipt' minus 'Payment', key 'Ref'", self.notes)
        self.assertNotIn("opposite sign", self.notes)

    def test_turkish_references_and_the_text_of_open_items(self):
        bank = "Tarih;Açıklama;İşlem Tutarı;B/A\n12.03.2026;EFT ABC LTD FTR-2026-110;4.365,73;B\n14.03.2026;HESAP İŞLETİM ÜCRETİ;25,50;B\n"
        ledger = "Tarih;Fiş No;Cari;Borç;Alacak\n12.03.2026;FTR-2026-110;ABC LTD;0,00;4.391,23\n"
        self.assertEqual(self.compare(bank, ledger), {("HIGH", "amount-differs", "a", 2), ("HIGH", "open-item", "a", 3)})
        text = json.dumps(self.data, ensure_ascii=False)
        self.assertIn("HESAP İŞLETİM ÜCRETİ", text)
        self.assertIn("exactly the difference in the matched pairs, so it is probably the fee", text)
        self.assertIn("no reference column was recognized", self.notes)
        self.assertIn("name it with --key-a: Tarih, Açıklama", self.notes)

    def test_one_text_that_names_several_invoices(self):
        books = "Invoice no,Date,Amount\n" + "".join(f"INV-{n},2026-01-0{n - 100},{n}.00\n" for n in range(101, 107))
        bank = "Date,Text,Amount\n2026-03-05,Payment INV-101 INV-102 INV-103 INV-104 and INV-105,515.00\n2026-03-06,INV-106,106.00\n"
        self.assertEqual(self.compare(bank, books), set())
        self.assertEqual({f[1] for f in self.compare(bank.replace("515", "505"), books)}, {"amount-differs"})
        one = "Date,Text,Amount\n2026-03-05,INV-102 replaces INV-101,102.00\n"
        self.assertEqual(self.compare(one, "Invoice no,Date,Amount\nINV-101,2026-01-01,101.00\nINV-102,2026-01-02,102.00\n"), {("HIGH", "open-item", "b", 2)})

    def test_stated_fee_explains_the_difference(self):
        ledger = "Ref,Date,Amount\n" + "".join(f"PAY-{n}00,2026-03-01,{n}00.00\n" for n in range(1, 6))
        payout = "Ref,Date,Amount,Fee\n" + "".join(f"PAY-{n}00,2026-03-02,{n * 100 - n}.00,{n}.00\n" for n in range(1, 6))
        self.assertEqual({f[:2] for f in self.compare(ledger, payout)}, {("LOW", "fee-taken-off")})
        self.assertIn("together 15.00", self.data["findings"][0]["message"])
        self.assertEqual({f[1] for f in self.compare(ledger, payout.replace("297.00", "296.00"))}, {"fee-taken-off", "amount-differs"})

    def test_fee_and_the_tax_on_it(self):
        ledger = "Ref,Date,Amount\nPAY-100,2026-03-01,100.00\nPAY-200,2026-03-01,200.00\n"
        payout = "Ref,Date,net_amount,fee_cents,tax_on_fee_cents,fee_id\nPAY-100,2026-03-01,97.60,2.00,0.40,9\nPAY-200,2026-03-01,195.20,4.00,0.80,8\n"
        self.assertEqual({f[:2] for f in self.compare(ledger, payout, "--amount-b", "net_amount")}, {("LOW", "fee-taken-off")})

    def test_lists_with_their_own_numbers(self):
        self.assertEqual(self.compare("id,date,amount\n1,2026-01-01,5.00\n2,2026-01-02,7.00\n", "id,date,amount\n10,2026-01-01,5.00\n11,2026-01-02,7.00\n"), set())
        self.assertIn("no reference in common", self.notes)

    def test_same_gap_and_fee_hints(self):
        ledger = "Ref,Date,Amount\nAB-1001,2026-03-01,100.00\nAB-1002,2026-03-01,205.00\nAB-1003,2026-03-01,390.00\n"
        self.compare(ledger, "Ref,Date,Amount\nAB-1001,2026-03-01,98.50\nAB-1002,2026-03-01,203.50\nAB-1003,2026-03-01,390.00\n")
        self.assertIn("2 pairs differ by the same 1.50", self.notes)
        self.compare("Date,Text,Amount\n2026-03-01,x,1000.00\n2026-03-01,z,77.00\n", "Date,Text,Amount\n2026-03-02,y,985.00\n")
        self.assertIn("row 2 on the other side is 15.00 (1.50%) smaller: a fee or a discount taken off?", json.dumps(self.data))

    def test_value_date_beside_the_booking_date(self):
        bank = "Booking date,Value date,Text,Amount\n2026-03-10,2026-03-02,transfer,100.00\n"
        books = "Date,Text,Amount\n2026-03-01,x,100.00\n"
        self.assertEqual(self.compare(bank, books), set())
        self.assertEqual(len(self.compare(bank, books, "--date-a", "Booking date")), 2)

    def test_same_reference_in_two_currencies(self):
        self.compare("Ref,Date,Amount,Currency\nK-10,2026-01-01,100.00,USD\n", "Ref,Date,Amount,Currency\nK-10,2026-01-01,3450.00,TRY\n")
        self.assertIn("1 USD = 34.5000 TRY", json.dumps(self.data))
        self.assertEqual(self.code, 1)

    def test_another_reference_with_the_same_amount(self):
        rows = "Ref,Date,Amount\n" + "".join(f"INV-90{n},2026-01-01,{n}7.00\n" for n in range(1, 7))
        self.assertEqual(self.compare(rows + "ZX-55512,2026-01-01,500.00\n", rows + "AB-90377,2026-01-01,500.00\n"), {("HIGH", "open-item", "a", 8), ("HIGH", "open-item", "b", 8)})
        self.assertIn("but another reference (AB-90377)", json.dumps(self.data))
        self.assertEqual(self.compare(rows + "ZX-55512,2026-01-01,500.00\n", rows + "ZX-5512,2026-01-01,500.00\n"), {("LOW", "reference-differs", "a", 8)})

    def test_one_payment_for_two_invoices(self):
        found = self.compare(self.A + "F-3,2026-03-02,980.17\n", "date,text,amount\n2026-03-03,collective,350.50\n2026-03-03,other,980.17\n")
        self.assertEqual((found, self.code), ({("MEDIUM", "group-match", "a", 2)}, 0))

    def test_group_that_is_not_unique_stays_open(self):
        a = "ref,date,amount\n" + "".join(f"Q-{i},2026-03-01,{v}\n" for i, v in enumerate((10, 20, 30, 40)))
        self.compare(a, "date,text,amount\n2026-03-01,x,50.00\n")
        self.assertIn("several selections of 2 rows", json.dumps(self.data))
        self.assertEqual(len([f for f in self.data["findings"] if f["rule"] == "open-item"]), 5)

    def test_duplicate(self):
        found = self.compare(self.A + "F-2,2026-03-02,250.50\n", self.A)
        self.assertEqual(found, {("HIGH", "open-item", "a", 4), ("HIGH", "possible-duplicate", "a", 4)})
        fees = "date,text,amount\n2026-03-01,fee,1.00\n2026-04-01,fee,1.00\n"
        self.assertEqual(self.compare(fees, fees), set())  # the same fee every month is no duplicate

    def test_paid_twice_with_the_reference_in_the_text(self):
        bank = "Date;Text;Amount\n05.03.2026;INV-1043 Demir;2.310,50\n06.03.2026;INV-1043 Demir;2.310,50\n09.03.2026;Rent;700,00\n"
        books = "Reference,Posted,Amount\nINV-1043,2026-03-04,2310.50\nR-7,2026-03-09,700.00\n"
        self.assertEqual(self.compare(bank, books), {("HIGH", "open-item", "a", 3), ("HIGH", "possible-duplicate", "a", 3)})
        self.assertIn("date 'Posted'", self.notes)  # a column full of dates, whatever its name

    def test_two_date_columns_are_not_guessed(self):
        self.compare("Ref,Booked,Shipped,Amount\nA-1,2026-03-01,2026-03-02,5.00\n", "Ref,Amount\nA-1,5.00\n")
        self.assertIn("no dates", self.notes)

    def test_currency_is_respected(self):
        euro, dollar = ("ref,date,amount,currency\nK-10,2026-01-01,5.00," + c + "\n" for c in ("EUR", "USD"))
        self.assertEqual(self.compare(euro, dollar), {("HIGH", "open-item", "a", 2), ("HIGH", "open-item", "b", 2)})
        self.assertEqual(self.compare(euro, "ref,date,amount\nK-10,2026-01-01,5.00\n"), set())
        self.compare(euro + "K-11,2026-01-01,5.00,USD\n", "ref,date,amount\nK-10,2026-01-01,5.00\nK-11,2026-01-01,5.00\n")
        self.assertEqual(self.code, 2)

    def test_total_lines(self):
        self.assertEqual(self.compare(self.A + "Total,,350.50\n", self.A), set())
        self.assertIn("equals the rows above", self.notes)
        self.assertEqual(self.compare(self.A + "Toplam,,351.50\n", self.A), {("MEDIUM", "total-line", "a", 4)})

    def test_hints(self):
        self.compare("ref,date,amount\nA-1,2026-01-01,540.00\nA-2,2026-01-01,12.00\n", "date,text,amount\n2026-01-01,x,450.00\n2026-01-01,y,1200.00\n")
        text = json.dumps(self.data)
        self.assertIn("same digits in another order", text)
        self.assertIn("a decimal mark may be lost", text)

    def test_unclear_input_stops(self):
        for a in ("ref,date,amount\nA-1,2026-01-01,1.234\nA-2,2026-01-01,5.678\n", "ref,date,amount\nA-1,03/04/2026,5.00\n", "ref,when\nA-1,x\n", ""):
            self.assertEqual(self.compare(a, self.A), set())
            self.assertEqual(self.code, 2)
        self.assertEqual(self.compare("ref,date,amount\nA-1,03/04/2026,5.00\n", "ref,date,amount\nA-1,2026-04-03,5.00\n", "--date-order", "dmy"), set())
        self.compare(self.A + "F-3,2026-03-02,abc\n", self.A)
        self.assertEqual((self.code, self.data["not_checked"][0]["path"][-7:]), (2, "a.csv:4"))

    def test_xlsx_and_where(self):
        cells = {"A1": "Account", "B1": "Ref", "C1": "Date", "D1": "Amount"}
        for row, (account, ref, amount) in enumerate((("1020", "F-1", 100), ("1020", "F-2", 250.50000000000003), ("3000", "F-1", -100)), 2):
            cells |= {f"A{row}": account, f"B{row}": ref, f"C{row}": {"v": 46082, "fmt": "date"}, f"D{row}": amount}
        book = make_xlsx(self.root / "defter.xlsx", {"Ledger": cells, "Notes": {"#state": "hidden", "A1": "x"}})
        write(self.root, {"b.csv": self.A})
        self.assertEqual(self.run_tool(book, self.root / "b.csv", "--where-a", "Account=1020"), set())
        self.assertIn("2 of 3 rows", self.notes)
        self.run_tool(make_xlsx(self.root / "f.xlsx", {"S": {"A1": "Ref", "B1": "Amount", "A2": "F-1", "B2": formula("1+1")}}), self.root / "b.csv")
        self.assertIn("no stored result", self.data["not_checked"][0]["reason"])

    def test_result_file(self):
        out = self.root / "sonuç.csv"
        self.compare("ref,date,amount\n=1+1,2026-01-01,5.00\n", "ref,date,amount\n=1+1,2026-01-01,5.00\n", "--out", out)
        rows = read_result(out)
        self.assertEqual([(r["status"], r["reference"]) for r in rows], [("reference", "'=1+1")] * 2)  # not a formula for Excel
        with self.assertRaises(SystemExit):
            self.compare(self.A, self.A, "--out", self.root / "Kasa defteri şubat" / "a.csv")

    def test_result_file_has_the_form_of_list_a(self):
        out = self.root / "sonuç.csv"
        self.compare("Ref;Tarih;Tutar\nF-1;01.03.2026;1.100,5\n", "ref,date,amount\nF-1,2026-03-01,1100.50\n", "--out", out)
        self.assertIn("1;reference;A;2;F-1;2026-03-01;1100,50;", out.read_text(encoding="utf-8-sig"))
        self.compare("ref,date,amount\nF-1,2026-03-01,7\n", "Ref;Tarih;Tutar\nF-1;01.03.2026;7,00\n", "--out", out)  # its own file is replaced
        self.assertIn("1,reference,A,2,F-1,2026-03-01,7.00,", out.read_text(encoding="utf-8-sig"))
        book = make_xlsx(self.root / "a.xlsx", {"S": {"A1": "Ref", "B1": "Amount", "A2": "F-1", "B2": 729.93}})
        write(self.root, {"b.csv": "Ref;Tutar\nF-1;729,93\n"})
        self.run_tool(book, self.root / "b.csv", "--out", out)
        self.assertIn("1;reference;A;2;F-1;;729,93;", out.read_text(encoding="utf-8-sig"))

    def test_another_file_is_not_overwritten(self):
        write(self.root, {"keep.txt": "my notes\n"})
        for target in (self.root / "keep.txt", self.root / "none" / "x.csv", self.root):
            with self.assertRaises(SystemExit) as stop:
                self.compare(self.A, self.A, "--out", target)
            self.assertEqual(stop.exception.code, 2)
        self.assertEqual((self.root / "keep.txt").read_text(encoding="utf-8"), "my notes\n")
        self.compare(self.A, self.A, "--out", self.root / "keep.txt", "--force")
        self.assertIn("reference", (self.root / "keep.txt").read_text(encoding="utf-8-sig"))

    def test_amounts_on_the_command_line(self):
        near = "Invoice no,Date,Amount\nF-1,2026-03-01,100.00\nF-2,2026-03-02,250.48\n"
        self.assertEqual(self.compare(self.A, near, "--tolerance", "0,02"), set())
        self.assertEqual(self.compare(self.A, near, "--tolerance", "0.020"), set())
        for bad in ("abc", "1.234"):
            with self.assertRaises(SystemExit) as stop:
                self.compare(self.A, near, "--tolerance", bad)
            self.assertEqual(stop.exception.code, 2)

    def test_no_row_and_no_cent_gets_lost(self):
        for seed in range(12):
            pick, sides = random.Random(seed), ([], [])
            for number in range(60):
                amount, day, ref = Decimal(pick.randrange(-90000, 90000)) / 100, datetime.date(2026, 1, 1) + datetime.timedelta(pick.randrange(60)), f"INV-{number:03}"
                for side in sides:
                    if pick.random() < 0.85:
                        side.append((ref if pick.random() < 0.6 else "", day, amount))
            texts = ["ref,date,amount\n" + "".join(f"{r},{d},{a}\n" for r, d, a in side) for side in sides]
            self.compare(*texts, "--out", self.root / "out.csv")
            rows = read_result(self.root / "out.csv")
            for name, side in zip("AB", sides):
                own = [Decimal(r["amount"]) for r in rows if r["list"] == name]
                self.assertEqual((len(own), sum(own)), (len(side), sum(a for _, _, a in side)))
            self.assertEqual(self.data["not_checked"], [])


class Invoices(ListCase):
    LINES = "Item,Qty,Unit price,VAT %,Amount\nA,3,1.15,20,3.45\nB,7,0.99,20,6.93\nC,1,12.49,20,12.49\nD,2,5.55,10,11.10\n"

    def invoice(self, text, *args):
        write(self.root, {"fatura.csv": text})
        return self.run_tool("--invoice", self.root / "fatura.csv", *args)

    def test_names_the_rounding_rule(self):
        self.assertEqual(self.invoice(self.LINES + "Subtotal,,,,33.97\nVAT,,,,5.68\nTotal,,,,39.65\n"), set())
        self.assertIn("the sum per rate, rounded once = 5.68. The other rule would give 5.69", self.notes)
        self.assertEqual({r for _, r, _, _ in self.invoice(self.LINES + "Subtotal,,,,33.97\nVAT,,,,5.69\nTotal,,,,39.66\n")}, {"tax-rounding"})
        self.invoice(self.LINES + "Subtotal,,,,33.97\nVAT,,,,5.69\nTotal,,,,39.66\n", "--rounding", "total")
        self.assertEqual(self.code, 1)

    def test_wrong_totals(self):
        found = self.invoice(self.LINES.replace("6.93", "6.39") + "Subtotal,,,,33.97\nVAT,,,,6.00\nTotal,,,,40.97\n")
        self.assertEqual({(s, r) for s, r, _, _ in found}, {("HIGH", "line-amount"), ("HIGH", "net-total"), ("HIGH", "tax-total"), ("HIGH", "gross-total")})

    def test_rows_below_the_subtotal(self):
        lines = "Item,Qty,Price,Amount\nChair,4,45.00,180.00\nDesk,1,220.00,220.00\nSubtotal,,,400.00\n"
        self.assertEqual((self.invoice(lines + "Shipping,,,25.00\nSales tax (8%),,,32.00\nTotal,,,457.00\n"), self.code), (set(), 0))
        self.assertIn("Shipping 25.00", self.notes)
        for wrong in ("475.00", "407.00"):  # shipping is never taken off
            self.assertEqual({r for _, r, _, _ in self.invoice(lines + f"Shipping,,,25.00\nSales tax (8%),,,32.00\nTotal,,,{wrong}\n")}, {"gross-total"})
        for deposit in ("150.00", "-150.00"):
            self.assertEqual((self.invoice(lines + f"VAT,,,80.00\nTotal,,,480.00\nLess deposit paid,,,{deposit}\nAmount due,,,330.00\n"), self.code), (set(), 0))
        self.assertEqual(self.invoice(lines + "VAT,,,80.00\nTotal,,,480.00\nLess deposit paid,,,150.00\nAmount due,,,480.00\n"), {("HIGH", "gross-total", "fatura", 8)})

    def test_discount_and_tax_below_the_subtotal(self):
        lines = "Item,Qty,Price,VAT %,Amount\nA,2,50,20,100.00\nB,1,300,20,300.00\nSubtotal,,,,400.00\nDiscount 10%,,,,40.00\nNet,,,,360.00\n"
        self.assertEqual((self.invoice(lines + "VAT,,,,72.00\nTotal,,,,432.00\n"), self.code), (set(), 0))
        self.assertEqual((self.invoice(lines + "VAT,,,,75.00\nTotal,,,,435.00\n"), self.code), (set(), 2))  # not from the lines: say so
        self.assertEqual({r for _, r, _, _ in self.invoice(lines.replace("360.00", "350.00"))}, {"net-total"})

    def test_sections_with_their_own_subtotals(self):
        text = "Item,Qty,Price,Amount\nA,2,50,100.00\nSubtotal,,,100.00\nB,1,300,300.00\nSubtotal,,,300.00\nTotal,,,400.00\n"
        self.assertEqual((self.invoice(text), self.code), (set(), 0))
        self.assertEqual({r for _, r, _, _ in self.invoice(text.replace("300.00\nTotal", "310.00\nTotal"))}, {"net-total", "gross-total"})

    def test_turkish_invoice_with_discount(self):
        text = "Açıklama;Miktar;Birim Fiyat;İskonto %;KDV Oranı;Tutar\nKalem;10;1.250,00;10;20;11.250,00\nAra Toplam;;;;;11.250,00\nHesaplanan KDV;;;;;2.250,00\nGenel Toplam;;;;;13.500,00\n"
        self.assertEqual((self.invoice(text), self.code), (set(), 0))

    def test_total_row_under_the_columns(self):
        lines = "Item,Qty,Unit price,Discount,Net,VAT %,VAT\nA,2,50.00,,100.00,20,20.00\nB,1,63.93,,63.93,20,12.79\nC,5,10.00,,50.00,20,10.00\n"
        self.assertEqual((self.invoice(lines + "Total,,,,213.93,,42.79\n"), self.code), (set(), 0))
        self.assertIn("3 lines, net 213.93", self.notes)
        self.assertEqual({r for _, r, _, _ in self.invoice(lines + "Total,,,,215.93,,42.79\n")}, {"net-total"})
        gross = "\n".join(line + end for line, end in zip(lines.splitlines(), (",Gross", ",120.00", ",76.72", ",60.00"))) + "\nTotal,8,,,213.93,,42.79,256.72\n"
        self.assertEqual((self.invoice(gross), self.code), (set(), 0))
        self.assertEqual({r for _, r, _, _ in self.invoice(gross.replace("256.72", "265.72"))}, {"gross-total"})

    def test_hours_and_rate(self):
        self.assertEqual(self.invoice("Task,Hours,Rate,Amount\nBuild,2,750,1550\nTest,1,100,100\nTotal,3,,1650\n"), {("HIGH", "line-amount", "fatura", 2)})
        self.invoice("Task,Hours,Tariff group,Amount\nBuild,2,X,1500\nTotal,2,,1500\n")
        self.assertIn("quantity times price was not checked", self.notes)

    def test_totals_typed_with_a_comma(self):
        self.assertEqual((self.invoice(self.LINES, "--tax-total", "5,68", "--gross-total", "39,65"), self.code), (set(), 0))
        self.assertEqual({r for _, r, _, _ in self.invoice(self.LINES, "--tax-total", "3.805,47")}, {"tax-total"})

    def test_no_totals_is_not_a_pass(self):
        self.invoice(self.LINES)
        self.assertEqual(self.code, 2)
        self.assertEqual((self.invoice(self.LINES, "--net-total", "33.97", "--tax-total", "5.68", "--gross-total", "39.65"), self.code), (set(), 0))


if __name__ == "__main__":
    unittest.main()
