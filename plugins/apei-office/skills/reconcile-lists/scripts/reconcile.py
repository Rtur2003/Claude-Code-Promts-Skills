#!/usr/bin/env python3
"""Compares two lists of amounts and proves that every row and every cent is accounted for.

    reconcile.py ledger.xlsx bank.csv                               columns are found by their headers
    reconcile.py ledger.csv bank.csv --key "Invoice no"             match by this column first
    reconcile.py a.csv b.csv --days 5 --tolerance 0.05              dates may be 5 days apart, amounts 5 cents
    reconcile.py a.csv b.csv --out result.csv                       write every row with its match
    reconcile.py bank.csv ledger.csv --type-a "D/C"                 this column says debit or credit
    reconcile.py --invoice invoice.xlsx                             check the arithmetic of one invoice

Order of matching: same reference, references named in the other text, same amount near the same date, then one amount against several rows.
All amounts are exact decimals. Files are only read; nothing is sent anywhere.
Exit codes: 0 = everything matches, 1 = open items or a wrong total, 2 = something could not be read or decided.
"""

import argparse
import csv
import datetime
import difflib
import re
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
from invoice import check_invoice
from tables import TableError, find_column, fold, read_dates, read_numbers, read_table, typed_number

AMOUNT = ["amount", "tutar", "islem tutari", "betrag", "montant", "importe", "transaction amount", "net amount", "total amount", "value", "total", "toplam"]
DEBIT = ["debit", "borc", "soll", "withdrawal", "withdrawals", "paid out", "money out", "debits"]
CREDIT = ["credit", "alacak", "haben", "deposit", "deposits", "paid in", "money in", "credits"]
MONEY_OUT = {"withdrawal", "withdrawals", "paid out", "money out", "payment", "payments", "cikan", "giden", "odenen"}
MONEY_IN = {"deposit", "deposits", "paid in", "money in", "receipt", "receipts", "giren", "gelen", "yatan"}
DATE = ["date", "tarih", "islem tarihi", "transaction date", "posting date", "booking date", "value date", "invoice date", "fatura tarihi", "datum", "fecha"]
KEY = ["reference", "ref", "ref no", "reference no", "reference number", "invoice", "invoice no", "invoice number", "invoice #", "fatura no", "belge no", "referans", "referans no",
       "document", "document no", "document number", "transaction id", "order id", "order no", "payment reference", "check number", "cheque no", "num", "number", "id",
       "fis no", "fis numarasi", "evrak no", "evrak numarasi", "belge numarasi", "fatura numarasi", "dekont no", "islem no", "siparis no", "makbuz no", "takip no",
       "rechnungsnummer", "rechnungsnr", "belegnummer", "belegnr", "buchungsnummer", "numero de facture", "n° facture", "piece", "voucher no", "voucher number"]
FEE = r"\b(?:fees?|commissions?|bank charges?|komisyon(?:u|lar)?|masraf[ıi]?|kesinti|gebuhr|gebuehr|frais)\b"
VALUE_DATE = ["value date", "valor", "valor tarihi", "valuta", "valutadatum", "wertstellung", "date de valeur", "effective date"]
# words of a column that says on which side an amount stands: (debit, credit)
MARKERS = (({"debit", "d", "dr", "db", "dbit"}, {"credit", "c", "cr", "crdt"}), ({"borc", "b"}, {"alacak", "a"}), ({"soll", "s"}, {"haben", "h"}),
           ({"withdrawal", "money out", "paid out", "out", "outgoing", "gider", "cikis", "giden"}, {"deposit", "money in", "paid in", "in", "incoming", "gelir", "giris", "gelen"}))
OUT_HEADER = ["match", "status", "list", "row", "reference", "date", "amount", "currency", "text", "note"]  # and, last, "column" since 24 December 2026
CURRENCY = ["currency", "ccy", "currency code", "para birimi", "doviz", "waehrung", "devise"]
TEXT = ["description", "aciklama", "memo", "details", "narrative", "payee", "name", "counterparty", "cari", "text"]
TOTAL_WORDS = {"total", "grand total", "totals", "sum", "toplam", "genel toplam", "summe", "gesamt", "total general"}
BALANCE_WORDS = ("opening balance", "closing balance", "balance brought forward", "balance carried forward", "devreden bakiye", "acilis bakiyesi", "kapanis bakiyesi")
CENT = Decimal("0.01")
SHOWN = 40


class Row:
    __slots__ = ("side", "line", "key", "shown_key", "amount", "date", "other_date", "currency", "text", "words", "status", "group", "note", "fee", "written", "column")

    def __init__(self, side, line, key, amount, date, currency, text, everything=""):
        self.side, self.line, self.shown_key, self.amount, self.date, self.currency, self.text = side, line, key, amount, date, currency, text
        self.key = "".join(tokens(key))  # INV-0104, inv 0104, and INV/0104 are one reference
        self.words = tokens(everything)
        self.status, self.group, self.note = "", 0, ""
        self.fee = Decimal(0)
        self.other_date = None  # the value date, when the list has a booking date too
        self.written, self.column = amount, ""  # the amount as the file shows it, and "Debit" or "Credit" when that says the direction

    def describe(self):
        text = apei_report.one_line(self.text, 60) if self.text and self.text != self.shown_key else ""
        return ", ".join(filter(None, (self.shown_key, self.date.isoformat() if self.date else "", self.said(), text)))

    def said(self):
        return money(self.written) + (" " + self.currency if self.currency else "") + (f" ({self.column})" if self.column else "")


class Match:
    def __init__(self, kind, left, right, note=""):
        self.kind, self.left, self.right, self.note = kind, left, right, note
        self.difference = total(left) - total(right)


def tokens(text):
    return re.findall(r"[^\W_]+", fold(text))


def gap_in_days(one, two):
    """Days between two rows, None without dates. A value date that fits is as good as the booking date."""
    if one.date is None or two.date is None:
        return None
    return min(abs((a - b).days) for a in (one.date, one.other_date or one.date) for b in (two.date, two.other_date or two.date))


def total(rows):
    return sum((r.amount for r in rows), Decimal(0))


def said(rows):
    """A sum as the reader of the file sees it: 'Credit 780.00' has no minus there."""
    columns = {r.column for r in rows}
    if len(columns) == 1 and columns != {""} and all(r.written >= 0 for r in rows):
        return f"{money(sum((r.written for r in rows), Decimal(0)))} ({columns.pop()})"
    return money(sum((r.written for r in rows), Decimal(0)) if columns == {""} else total(rows))


def money(value):
    exact = value.quantize(CENT) if value == value.quantize(CENT) else value.normalize()
    return f"{exact:,f}"


# --- reading -----------------------------------------------------------------------------------------------

def options_of(args, side):
    return {name: getattr(args, f"{name}_{side}") or getattr(args, name) for name in ("key", "amount", "date", "decimal", "sheet", "currency", "type", "where")}


def open_list(path, side, args, notes):
    """The table of one list, reduced to the rows that --where asks for."""
    options = options_of(args, side)
    known = {n for group in (AMOUNT, DEBIT, CREDIT, DATE, KEY, CURRENCY, TEXT) for n in group}
    table = read_table(path, known, options["sheet"], notes, (options["key"], options["amount"], options["date"], options["currency"], options["type"]))
    if options["where"]:
        name, _, wanted = options["where"].partition("=")
        index = find_column(table, (), name.strip())
        before = len(table.rows)
        table.rows = [(line, row) for line, row in table.rows if index < len(row) and fold(row[index]) == fold(wanted)]
        notes.append(f"{Path(path).name}: {len(table.rows)} of {before} rows have {options['where']}; the others are left out.")
    return table


def one_with(table, pattern, unless="(?!)"):
    """Indexes of the columns whose header has this word in it."""
    return [i for i, h in enumerate(table.header) if re.search(pattern, fold(h)) and not re.search(unless, fold(h))]


def marker_column(table, name=None):
    """(index, debit words, credit words) of the column that says debit or credit for each row, or None."""
    for index in [find_column(table, (), name)] if name else range(len(table.header)):
        header = set(tokens(table.header[index]))
        words = {fold(row[index]).rstrip(".") for _, row in table.rows if index < len(row) and isinstance(row[index], str) and row[index] and not re.search(r"\d", row[index])}
        filled = sum(index < len(row) and row[index] not in ("", None) for _, row in table.rows)
        if not words or filled * 2 < len(table.rows):
            continue
        for debit, credit in MARKERS:
            if words <= debit | credit and (words & debit and words & credit or name or header & (debit | credit)):
                return index, debit, credit
    if name:
        raise TableError(f"column '{name}' does not hold debit and credit marks only, such as D/C, DR/CR, or Borç/Alacak")
    return None


def is_dates(table, index):
    values = [row[index] for _, row in table.rows if index < len(row) and row[index] not in ("", None)]
    written = all(isinstance(v, datetime.date) or isinstance(v, str) and re.search(r"\d[-/.]\d", v) for v in values)
    return bool(values) and written and len(values) * 2 >= len(table.rows) and not read_dates(list(enumerate(values)), "dmy")[1]


def common_key(tables, args):
    """The pair of columns that share the most references, such as 'txn_ref' here and 'txn_id' there."""
    choices = []
    for table, side in zip(tables, "ab"):
        name, columns = options_of(args, side)["key"], {}
        for index, header in enumerate(table.header):
            if name and index != find_column(table, (), name):
                continue
            if not name and re.search(r"amount|tutar|betrag|debit|credit|balance|bakiye|date|tarih|qty|price|withdraw|deposit|paid|money|\b(?:fees?|borc|alacak|soll|haben|komisyon|masraf)\b|^(?:payments?|receipts?|giren|cikan)$", fold(header)):
                continue
            values = {"".join(tokens(row[index])) for _, row in table.rows if index < len(row) and re.search(r"\d", str(row[index]))}
            if name or len(values) * 2 >= len(table.rows) or fold(header) in KEY:
                columns[index] = values
        choices.append(columns)
    best = (0, 0, None, None)
    for a, ours in choices[0].items():
        for b, theirs in choices[1].items():
            shared = len(ours & theirs)
            named = (fold(tables[0].header[a]) in KEY) + (fold(tables[1].header[b]) in KEY)
            if shared and shared * 5 >= min(len(ours), len(theirs)):
                best = max(best, (shared, named, a, b), key=lambda c: c[:2])
    if best[2] is not None:
        return best[2], best[3]
    return tuple(found if (found := find_column(t, KEY, options_of(args, s)["key"])) is not None else next(iter(one_with(t, r"\b(?:ref|reference|referans|invoice|fatura|belge)\b", "date|tarih|amount|tutar|type")), None)
                 for t, s in zip(tables, "ab"))


def load(path, side, table, key, args, report, notes):
    """Rows of one list. Raises TableError where only a guess would go on."""
    options = options_of(args, side)
    amount = find_column(table, AMOUNT, options["amount"])
    if amount is None and len(found := one_with(table, r"\b(?:amount|tutar|tutari|betrag|montant)\b", r"tax|vat|fee|kdv|balance")) == 1:
        amount = found[0]
    debit = credit = None
    if not options["amount"]:
        debit, credit = find_column(table, DEBIT), find_column(table, CREDIT)
        if debit is None or credit is None:
            sides = [[i for i, h in enumerate(table.header) if fold(h) in words] for words in (MONEY_OUT, MONEY_IN)]
            if amount is None and all(len(side) == 1 for side in sides):
                debit, credit = sides[0][0], sides[1][0]
        if debit is not None and credit is not None and debit != credit:
            amount = None
            if fold(table.header[debit]) in MONEY_OUT and fold(table.header[credit]) in MONEY_IN:
                debit, credit = credit, debit  # a bank statement: money that comes in is plus
    if amount is None and (debit is None or credit is None):
        raise TableError(f"has no amount column that can be recognized; name it with --amount-{side}. Columns: {', '.join(h for h in table.header if h)}")
    date = find_column(table, DATE, options["date"])
    if date is None and (found := one_with(table, r"\b(?:date|tarihi|datum)\b|\bat$", r"due|creat|updat|ingest|vade")):
        date = found[0]
    if date is None:  # no telling name, but only one column is full of dates
        found = [i for i in range(len(table.header)) if i not in (amount, debit, credit) and is_dates(table, i)]
        date = found[0] if len(found) == 1 else None
    fee = [i for i in one_with(table, FEE, r"%|\b(?:rate|id|no|type|date|code|percent|oran|orani)\b") if i not in (amount, debit, credit)]
    second = find_column(table, VALUE_DATE)
    second = second if date is not None and second != date and not options["date"] else None
    marker = marker_column(table, options["type"]) if amount is not None or options["type"] else None
    currency, text = find_column(table, CURRENCY, options["currency"]), find_column(table, TEXT)
    key = None if key in (amount, date, debit, credit, *fee) else key
    # total and balance lines are not entries
    entries, summary = [], []
    for line, row in table.rows:
        words = {fold(v).rstrip(":") for v in row if isinstance(v, str) and v}
        special = "total" if words & TOTAL_WORDS else "balance" if any(w.startswith(BALANCE_WORDS) for w in words) else ""
        if special and not args.keep_totals:
            summary.append((special, line, row))
        elif any(v not in ("", None) for v in row):
            entries.append((line, row))
    columns = [amount] if amount is not None else [debit, credit]
    amounts = defaultdict(list)
    for index in columns:
        cells = [(line, row[index] if index < len(row) else "") for line, row in entries]
        numbers, problems, style = read_numbers(cells, options["decimal"])
        header = table.header[index]
        table.decimal = style if any(isinstance(v, str) and style and style in v for _, v in cells) else table.decimal
        if style is None:
            line, value, why = problems[-1]
            raise TableError(f"row {line}, column '{header}': \"{value}\" {why}. Say which mark is the decimal one: --decimal-{side} . or --decimal-{side} ,")
        for line, value, why in problems:
            report.skip(f"{Path(path).as_posix()}:{line}", f"'{header}' is \"{apei_report.one_line(value, 40)}\", which {why}")
        for line, number in numbers:
            amounts[line].append(number)
        others = [read_numbers([(line, row[index] if index < len(row) else "")], style)[0] for _, line, row in summary]
        for item, other in zip(summary, others):
            amounts["total", item[1]].append(other[0][1] if other else None)
    signed = marker and any(n and n < 0 for place, numbers in amounts.items() if not isinstance(place, tuple) for n in numbers)
    dates, second_dates = {}, {}
    fees = {}
    for index in fee:  # a fee and the tax on it stand in two columns
        for line, n in read_numbers([(line, row[index] if index < len(row) else "") for line, row in entries], options["decimal"])[0]:
            fees[line] = fees.get(line, 0) + abs(n or 0)
    if second is not None:
        second_dates = dict(read_dates([(line, row[second] if second < len(row) else "") for line, row in entries], args.date_order)[0])
        notes.append(f"{Path(path).name}: a payment may fit by '{table.header[date]}' or by '{table.header[second]}'.")
    if date is not None:
        found, problems, order = read_dates([(line, row[date] if date < len(row) else "") for line, row in entries], args.date_order)
        if order is None:
            line, value, why = problems[-1]
            raise TableError(f"row {line}, column '{table.header[date]}': \"{value}\" {why}. Say which: --date-order dmy or --date-order mdy")
        dates = dict(found)
        if problems:
            notes.append(f"{Path(path).name}: {len(problems)} dates could not be read (first: row {problems[0][0]}); those rows are matched without a date.")

    def value_of(parts):
        if len(columns) == 1:
            return parts[0] if parts else None
        if not parts or parts == [None, None]:
            return None
        return (parts[0] or 0) - (parts[1] or 0)

    def column_of(parts, row):
        """(the amount as written, the word for its direction) where debit and credit have columns or marks of their own."""
        if len(columns) == 2:
            filled = [(n, table.header[c]) for n, c in zip(parts, columns) if n]
            return filled[0] if len(filled) == 1 else None
        return (parts[0], str(row[marker[0]]).strip()) if marker and not signed else None

    rows, unread = [], {int(s["path"].rsplit(":", 1)[1]) for s in report.skipped if s["path"].startswith(f"{Path(path).as_posix()}:")}
    for line, row in entries:
        number = value_of(amounts[line])
        if line in unread:
            continue
        if number is None:
            report.skip(f"{Path(path).as_posix()}:{line}", "has no amount", incomplete=any(isinstance(v, str) and v for i, v in enumerate(row) if i in (key, date)))
            continue
        cell = lambda index: str(row[index]) if index is not None and index < len(row) and row[index] is not None else ""
        if marker and not signed:
            side_word = fold(cell(marker[0])).rstrip(".")
            if side_word not in marker[1] | marker[2]:
                report.skip(f"{Path(path).as_posix()}:{line}", f"'{table.header[marker[0]]}' does not say debit or credit, so the sign of the amount is unknown")
                continue
            number = -number if side_word in marker[1] else number
        rows.append(Row(side, line, cell(key), Decimal(number), dates.get(line), cell(currency).upper(), cell(text),
                        " | ".join(str(v) for i, v in enumerate(row) if i not in (date, second, marker[0] if marker else None, *columns) and isinstance(v, (str, Decimal)))))
        rows[-1].written, rows[-1].column = column_of(amounts[line], row) or (rows[-1].amount, "")
        rows[-1].other_date, rows[-1].fee = second_dates.get(line), fees.get(line) or Decimal(0)
    where = Path(path).as_posix()
    for special, line, _ in summary:
        number = value_of(amounts["total", line])
        if number is None or special == "balance":
            notes.append(f"{Path(path).name}: row {line} is a {special} line and is left out.")
            continue
        above = sum((r.amount for r in rows if r.line < line), Decimal(0))
        if marker and not signed and abs(number) == abs(above):
            number = above
        if abs(number - above) < CENT:
            notes.append(f"{Path(path).name}: the total in row {line} equals the rows above it ({money(number)}); it is left out.")
        else:
            report.add("MEDIUM", "total-line", where, line, f"The file's own total line says {money(number)}, the rows above it add up to {money(above)}. The line is left out here. Find out which rows it covers.")
    names = [f"amount '{table.header[amount]}'" if amount is not None else f"'{table.header[debit]}' minus '{table.header[credit]}'"]
    names += [f"{label} '{table.header[index]}'" for label, index in (("key", key), ("date", date), ("currency", currency)) if index is not None]
    if marker:
        notes.append(f"{Path(path).name}: " + (f"some amounts are negative already, so the marks in '{table.header[marker[0]]}' were not used." if signed else f"'{table.header[marker[0]]}' says debit or credit; debits count as minus, credits as plus, in sums. Single amounts are shown as the file has them, with that word behind them."))
    elif len(columns) == 2:
        plus, minus = table.header[debit], table.header[credit]
        whose = "" if fold(plus) in MONEY_IN else f" On a bank statement '{minus}' is money that came in; in your own books of the bank account it is money that went out."
        notes.append(f"{Path(path).name}: in sums, a minus sign stands for '{minus}' and a plus for '{plus}'.{whose} Single amounts are shown without a sign, with the column behind them.")
    if key is None:
        notes.append(f"{Path(path).name}: no reference column was recognized, so rows are matched by amount, date, and text only. If one of these holds the reference, name it with --key-{side}: {', '.join(h for h in table.header if h)}.")
    notes.append(f"{'A' if side == 'a' else 'B'} = {Path(path).name}: {len(rows)} row{'' if len(rows) == 1 else 's'}; {', '.join(names)}.")
    if len(columns) == 2 and len(rows) > 3 and not sum(r.amount for r in rows) and not options["where"]:
        notes.append(f"{Path(path).name}: debits equal credits, so this looks like a whole journal. Compare one account: --where-{side} \"{next((h for h in table.header if re.search('account|hesap|konto', fold(h))), 'account')}=...\".")
    return rows


# --- matching ----------------------------------------------------------------------------------------------

def choose_sign(left, right, wanted):
    """1 or -1: do both lists show money in the same direction? A bank and its customer often do not."""
    if wanted != "auto":
        return (1 if wanted == "same" else -1), ""
    ours = Counter((r.currency, r.amount) for r in left)
    same = sum((ours & Counter((r.currency, r.amount) for r in right)).values())
    opposite = sum((ours & Counter((r.currency, -r.amount) for r in right)).values())
    if opposite > same and opposite >= 2 * max(1, same):
        return -1, f"B shows amounts with the opposite sign ({opposite} against {same} equal amounts); they were turned around: in sums, plus and minus of B are swapped, so that they follow A. Single rows of B are shown as they stand in the file. Force it with --sign same."
    return 1, ""


def near(left, right, days):
    gap = gap_in_days(left, right)
    return gap is None or gap <= days


def match_by_key(left, right, tolerance):
    """Rows with the same reference. What differs in amount is reported as a difference, not as two open items."""
    groups = defaultdict(lambda: ([], []))
    for side, rows in enumerate((left, right)):
        for row in rows:
            if row.key:
                groups[row.currency, row.key][side].append(row)
    matches = []
    for ours, theirs in groups.values():
        if not ours or not theirs:
            continue
        ours, theirs = list(ours), list(theirs)
        for row in list(ours):
            same = min((r for r in theirs if abs(r.amount - row.amount) <= tolerance), key=lambda r: (abs(r.amount - row.amount), gap_in_days(r, row) or 0), default=None)
            if same:
                matches.append(Match("reference", [row], [same]))
                ours.remove(row)
                theirs.remove(same)
        for row in list(ours):  # the same payment less the fee that one list states
            same = next((r for r in theirs if (fee := row.fee + r.fee) and abs(abs(r.amount - row.amount) - fee) <= tolerance), None)
            if same:
                matches.append(Match("fee taken off", [row], [same]))
                ours.remove(row)
                theirs.remove(same)
        if ours and theirs:
            equal = abs(total(ours) - total(theirs)) <= tolerance
            matches.append(Match("reference, summed" if equal and len(ours) + len(theirs) > 2 else "reference" if equal else "amount differs", ours, theirs))
    return matches


def match_by_list(left, right, tolerance):
    """One text that names several references of the other side: 'payment for INV-101, INV-102, INV-107'."""
    matches, used = [], set()
    for flip in (False, True):
        rows, others = (right, left) if flip else (left, right)
        first_word = defaultdict(list)
        for other in others:
            own = tokens(other.shown_key)
            if own and len(other.shown_key.strip()) >= 3 and any(c.isdigit() for c in other.shown_key):
                first_word[other.currency, own[0]].append((own, other))
        for row in rows:
            if id(row) in used:
                continue
            named = {}
            for at, word in enumerate(row.words):
                for own, other in first_word.get((row.currency, word), ())[:200]:
                    if row.words[at:at + len(own)] == own and id(other) not in used and id(other) != id(row):
                        named.setdefault(tuple(own), []).append(other)
            if len(named) < 2 or any(len(found) > 1 for found in named.values()):
                continue
            group = sorted((found[0] for found in named.values()), key=lambda r: r.line)
            equal = abs(total(group) - row.amount) <= tolerance
            if any(abs(r.amount - row.amount) <= tolerance for r in group):
                continue  # 'INV-101 replaces INV-099' is about one of them
            if not equal and (min(len("".join(own)) for own in named) < 6 or (total(group) > 0) != (row.amount > 0)):
                continue  # short numbers in a text may be anything
            used |= {id(row), *map(id, group)}
            matches.append(Match("references in the text" if equal else "amount differs", *((group, [row]) if flip else ([row], group))))
    return matches


def match_by_mention(left, right, tolerance):
    """The reference of one side inside the reference or text of the other: 'REF-INV-104', 'CHECK 1037'."""
    matches, used = [], set()
    for exact, flip in ((True, False), (True, True), (False, False), (False, True)):  # equal amounts first
        rows, others = (right, left) if flip else (left, right)
        index = defaultdict(list)
        for other in others:
            words = other.words
            for at, word in enumerate(words):
                index[other.currency, word].append((other, words, at))
        for row in rows:
            own = tokens(row.shown_key)
            size = len(row.shown_key.strip())
            if id(row) in used or not own or size < 3 or not any(c.isdigit() for c in row.shown_key):
                continue
            rare = min(range(len(own)), key=lambda i: len(index.get((row.currency, own[i]), ())))  # "0104" says more than "inv"
            found = {id(o): o for o, words, at in index.get((row.currency, own[rare]), ())[:500] if at >= rare and words[at - rare:at - rare + len(own)] == own and id(o) not in used}
            equal = [o for o in found.values() if abs(o.amount - row.amount) <= tolerance]
            equal.sort(key=lambda o: gap_in_days(o, row) or 0)
            other = equal[0] if equal else next(iter(found.values())) if len(found) == 1 and size >= 6 and not exact else None
            if other is not None:
                used |= {id(row), id(other)}
                pair = ([other], [row]) if flip else ([row], [other])
                matches.append(Match("reference in the text" if equal else "amount differs", *pair))
    return matches


def match_by_amount(left, right, tolerance, days):
    """Same amount within the date window. Closest amount first, then closest date."""
    by_currency = defaultdict(list)
    for row in right:
        by_currency[row.currency].append(row)
    pairs = []
    for rows in by_currency.values():
        rows.sort(key=lambda r: (r.amount, r.date.toordinal() if r.date else 0))
    levels = {currency: [r.amount for r in rows] for currency, rows in by_currency.items()}
    for row in left:
        amounts = levels.get(row.currency, [])
        found = by_currency[row.currency][bisect_left(amounts, row.amount - tolerance):bisect_right(amounts, row.amount + tolerance)]
        found = [r for r in found if near(row, r, days)]
        distance = lambda other: days if (gap := gap_in_days(other, row)) is None else gap
        found.sort(key=lambda r: (abs(r.amount - row.amount), distance(r)))
        for other in found[:30]:
            gap = distance(other)
            pairs.append((abs(other.amount - row.amount), gap, row.line, other.line, row, other, len(found)))
    pairs.sort(key=lambda p: p[:4])
    used, matches = set(), []
    for _, gap, _, _, row, other, choices in pairs:
        if id(row) in used or id(other) in used:
            continue
        used |= {id(row), id(other)}
        notes = []
        if row.key and other.key:
            notes.append("references differ")
        if choices > 1:
            notes.append(f"{choices} rows had this amount")
        matches.append(Match("amount and date" if row.date and other.date else "amount only", [row], [other], "; ".join(notes)))
    return matches


def alike(one, two):
    """Could the second reference be the first one, mistyped or cut off?"""
    if min(len(one), len(two)) >= 6 and (one.startswith(two) or two.startswith(one)):
        return True
    return difflib.SequenceMatcher(None, one, two, False).ratio() >= 0.8


def without_other_references(found, matches):
    """When most rows match by reference, two different references are two different things, even with the same
    amount on the same day. Such pairs are taken back; the rows stay open with a hint."""
    proven = sum(len(m.left) for m in matches if m.kind.startswith(("reference", "amount differs", "fee")))
    kept = []
    for match in found:
        row, other = match.left[0], match.right[0]
        if row.key and other.key and proven >= 3 and proven * 2 >= len(found) and not alike(row.key, other.key):
            row.note = f"row {other.line} on the other side has this amount and a near date, but another reference ({apei_report.one_line(other.shown_key, 40)})"
            other.note = f"row {row.line} on the other side has this amount and a near date, but another reference ({apei_report.one_line(row.shown_key, 40)})"
        else:
            kept.append(match)
    return kept


def match_less_fee(left, right, tolerance, days, known):
    """Same date window, and the amounts differ by exactly the fee that one list states for the row."""
    found = []
    for rows in (left, right):
        if not any(r.fee for r in rows):
            continue
        for row in rows:
            row.amount += row.fee if row.amount > 0 else -row.fee
        pairs = match_by_amount(left, right, tolerance, days)
        for row in rows:
            row.amount -= row.fee if row.amount > 0 else -row.fee
        used = {id(r) for m in found for r in (*m.left, *m.right)}
        for match in without_other_references([m for m in pairs if m.left[0].fee or m.right[0].fee], known):
            if id(match.left[0]) not in used and id(match.right[0]) not in used:
                found.append(Match("fee taken off", match.left, match.right, match.note))
    return found


def explain_fees(matches, tolerance):
    """A pair whose amounts differ by exactly the stated fee is no open question."""
    for match in matches:
        fees = [sum((r.fee for r in side), Decimal(0)) for side in (match.left, match.right)]
        if match.kind == "amount differs" and any(fee and abs(abs(match.difference) - fee) <= tolerance for fee in fees):
            match.kind = "fee taken off"


def subsets(target, rows, tolerance, largest):
    """Up to two different selections of rows that add up to the target, smallest first."""
    values = [r.amount for r in rows]

    def same_kind(one, two):  # exchanging one of two identical entries is not another answer
        return sorted((values[i], rows[i].key) for i in one) == sorted((values[i], rows[i].key) for i in two)

    for size in range(2, largest + 1):
        found, steps = [], [120_000]

        def search(start, left, chosen):
            steps[0] -= 1
            if len(found) > 1 or steps[0] < 0:
                return
            if len(chosen) == size:
                if abs(left) <= tolerance and not (found and same_kind(found[0], chosen)):
                    found.append(chosen)
                return
            for index in range(start, len(values) - (size - len(chosen)) + 1):
                rest = left - values[index]
                if (rest >= -tolerance) if target > 0 else (rest <= tolerance):
                    search(index + 1, rest, [*chosen, index])

        search(0, target, [])
        if found or steps[0] < 0:
            return [[rows[i] for i in chosen] for chosen in found], size
    return [], largest


def chance(count, size, target, tolerance):
    """How many selections of this size would hit the target by accident, if amounts were spread evenly."""
    selections = 1
    for step in range(size):
        selections = selections * (count - step) // (step + 1)
    return selections * float((2 * tolerance / CENT + 1) * CENT / abs(target))


def match_groups(left, right, tolerance, days, largest):
    """One payment for several invoices, or one invoice paid in parts. Only a single clear answer counts."""
    matches, open_left, open_right = [], list(left), list(right)
    for flip in (False, True):
        singles, many = (open_right, open_left) if flip else (open_left, open_right)
        for row in sorted(singles, key=lambda r: -abs(r.amount)):
            if not row.amount:
                continue
            rows = [r for r in many if r.currency == row.currency and r.amount and (r.amount > 0) == (row.amount > 0) and abs(r.amount) <= abs(row.amount) + tolerance and near(r, row, days)]
            rows.sort(key=lambda r: (gap_in_days(r, row) or 0, r.line))
            rows = rows[:24]
            if len(rows) < 2:
                continue
            found, size = subsets(row.amount, rows, tolerance, largest)
            if len(found) > 1:
                row.note = f"several selections of {size} rows on the other side add up to it"
            elif found and chance(len(rows), size, row.amount, tolerance) > 0.05:
                row.note = "rows " + ", ".join(str(r.line) for r in found[0]) + " on the other side add up to it, which can be chance with this many open rows"
            elif found:
                group = sorted(found[0], key=lambda r: r.line)
                matches.append(Match("sum of several rows", group if flip else [row], [row] if flip else group))
                singles.remove(row)
                for item in group:
                    many.remove(item)
    return matches


def hints(rows, others, days):
    """Why an open row may have no partner: a likely slip on the other side."""
    by_currency = defaultdict(list)
    for other in others:
        by_currency[other.currency].append(other)
    for row in rows:
        if row.note:
            continue
        for other in by_currency[row.currency][:2000]:
            digits = sorted(str(abs(row.amount).quantize(CENT))), sorted(str(abs(other.amount).quantize(CENT)))
            if row.amount == other.amount:
                row.note = f"the same amount is on the other side in row {other.line}, {gap_in_days(row, other)} days away" if row.date and other.date else ""
            elif row.amount == -other.amount:
                row.note = f"row {other.line} on the other side has this amount with the opposite sign"
            elif not near(row, other, days):
                continue
            elif digits[0] == digits[1] and (row.amount - other.amount) % 9 * 100 % 9 == 0 and abs(row.amount) > 10:
                row.note = f"row {other.line} on the other side has the same digits in another order ({other.said()})"
            elif row.amount in (other.amount * 100, other.amount / 100):
                row.note = f"row {other.line} on the other side is {other.said()}: a decimal mark may be lost"
            if row.note:
                break


def fee_hints(rows, others, days):
    """An open row that is a little larger or smaller than the only near row on the other side."""
    small = lambda one, two: one.currency == two.currency and one.amount * two.amount > 0 and 0 < abs(one.amount - two.amount) <= max(abs(one.amount), abs(two.amount)) * Decimal("0.05") and gap_in_days(one, two) is not None and near(one, two, days)
    if len(rows) * len(others) > 4_000_000:
        return
    for row in rows:
        found = [o for o in others if small(row, o)] if not row.note else []
        if len(found) == 1 and not found[0].note and sum(small(r, found[0]) for r in rows) == 1:
            other, gap = found[0], abs(row.amount - found[0].amount)
            share = (gap / max(abs(row.amount), abs(other.amount)) * 100).quantize(CENT)
            for one, two in ((row, other), (other, row)):
                one.note = f"row {two.line} on the other side is {money(gap)} ({share}%) {'larger' if abs(two.amount) > abs(one.amount) else 'smaller'}: a fee or a discount taken off?"


def currency_hints(left, right):
    """The same reference in two currencies: open, with the rate that the two amounts imply."""
    by_key = defaultdict(list)
    for row in right:
        if row.key:
            by_key[row.key].append(row)
    for row in left:
        found = by_key.get(row.key, []) if row.key else []
        if len(found) == 1 and found[0].currency != row.currency and row.amount and found[0].amount:
            other = found[0]
            one, two = sorted((row, other), key=lambda r: abs(r.amount))
            rate = f"1 {one.currency} = {abs(two.amount / one.amount).quantize(Decimal('0.0001'))} {two.currency}"
            for a, b in ((row, other), (other, row)):
                a.note = f"the same reference is on the other side in row {b.line} as {money(b.amount)} {b.currency}, a rate of {rate}. Compare it with the rate that was agreed"


def explain_differences(matches, open_rows, notes):
    """The same small gap in several pairs is a fee, and a gap of exactly twice the amount is a sign."""
    pairs = [m for m in matches if m.kind == "amount differs"]
    turned = [m for m in pairs if total(m.left) == -total(m.right)]
    if turned:
        notes.append(f"In {len(turned)} pair{'s' if len(turned) > 1 else ''} the amounts are equal with opposite signs. Is there a column that says debit or credit? Name it with --type-a or --type-b.")
    rest = [m for m in pairs if m not in turned]
    gaps = Counter(m.difference for m in rest if abs(m.difference) * 5 < abs(total(m.left)))
    if gaps and gaps.most_common(1)[0][1] > 1:
        gap, count = gaps.most_common(1)[0]
        notes.append(f"{count} pairs differ by the same {money(gap)}. A fixed fee per payment explains that; check it against the price list of the bank.")
    shares = Counter((abs(m.difference) / max(abs(total(m.left)), abs(total(m.right))) * 100).quantize(Decimal("0.1")) for m in rest if total(m.left) * total(m.right) > 0)
    if len(gaps) > 1 and shares and shares.most_common(1)[0][1] > 1 and shares.most_common(1)[0][1] * 2 >= len(rest):
        share, count = shares.most_common(1)[0]
        notes.append(f"{count} pairs differ by about {share}% of the amount, as a commission or a cash discount does.")
    whole = sum((m.difference for m in rest), Decimal(0))
    if whole:
        for row in open_rows:
            if abs(row.amount) == abs(whole):
                row.note = row.note or "exactly the " + (f"sum of the {len(rest)} differences" if len(rest) > 1 else "difference") + " in the matched pairs, so it is probably the fee, booked on its own line"


def duplicates(rows, report, path):
    """The same entry twice on one side."""
    seen = defaultdict(list)
    for row in rows:
        if row.key or row.date:
            seen[row.currency, row.key, row.amount, None if row.key else (row.date, fold(row.text))].append(row)
    for group in seen.values():
        if len(group) > 1 and group[0].amount:
            open_rows = [r for r in group if r.status == "open"]
            same_day = len({r.date for r in group}) == 1
            what = "the same reference and amount" if group[0].key else "the same date, amount, and text"
            report.add("HIGH" if open_rows and len(open_rows) < len(group) else "MEDIUM", "possible-duplicate", path, group[1].line,
                       f"{len(group)} rows have {what}: rows {', '.join(str(r.line) for r in group[:6])}{'' if same_day or not group[0].date else ', on different dates'}."
                       + (" The other side has it fewer times. Check for a double booking before you pay or post." if open_rows and len(open_rows) < len(group) else " Check that this is not a double booking."), group[0].describe())
    # without a reference column: the text names a reference that the other side has once
    named = {(r.currency, r.amount, fold(r.text)): r for r in rows if r.status == "reference in the text" and not r.key and r.text}
    for row in rows:
        twin = named.get((row.currency, row.amount, fold(row.text)))
        if twin and row.status == "open" and row.date != twin.date:
            report.add("HIGH", "possible-duplicate", path, row.line, f"The same amount and text as row {twin.line}, which already has its counterpart. Check for a double payment.", row.describe())


def reconcile(left, right, args, report, notes):
    tolerance = args.tolerance
    sign, why = choose_sign(left, right, args.sign)
    if why:
        notes.append(why)
    for row in right:
        row.amount *= sign
    matches = match_by_key(left, right, tolerance)

    def rest(rows):
        used = {id(r) for m in matches for r in (*m.left, *m.right)}
        return [r for r in rows if id(r) not in used]

    matches += match_by_list(rest(left), rest(right), tolerance)
    matches += match_by_mention(rest(left), rest(right), tolerance)
    explain_fees(matches, tolerance)
    dated = all(any(r.date for r in rows) for rows in (left, right))
    if not args.key_only:
        matches += without_other_references(match_by_amount(rest(left), rest(right), tolerance, args.days), matches)
        matches += match_less_fee(rest(left), rest(right), tolerance, args.days, matches)
        matches += match_groups(rest(left), rest(right), tolerance, args.days, args.group_size)
    open_left, open_right = rest(left), rest(right)
    currency_hints(open_left, open_right)
    explain_differences(matches, [*open_left, *open_right], notes)
    hints(open_left, open_right, args.days)
    hints(open_right, open_left, args.days)
    fee_hints(open_left, open_right, args.days)
    for number, match in enumerate(matches, 1):
        for row in (*match.left, *match.right):
            row.status, row.group = match.kind, number
    for row in (*open_left, *open_right):
        row.status = "open"
    if not dated and not args.key_only:
        notes.append("At least one list has no dates, so equal amounts were matched without looking at the time between them.")
    return matches, open_left, open_right


def proof(left, right, matches, open_left, open_right, names, report):
    """The table that shows both totals as matched plus open, and False when a cent or a row is missing."""
    out, sound = [], True
    for currency in sorted({r.currency for r in (*left, *right)}):
        pick = lambda rows: [r for r in rows if r.currency == currency]
        sides = []
        for rows, open_rows, side in ((left, open_left, "left"), (right, open_right, "right")):
            matched = [r for m in matches for r in pick(getattr(m, side))]
            sides.append((len(matched), total(matched), len(pick(open_rows)), total(pick(open_rows)), len(pick(rows)), total(pick(rows))))
            sound = sound and sides[-1][0] + sides[-1][2] == sides[-1][4] and sides[-1][1] + sides[-1][3] == sides[-1][5]
        gap = sum((m.difference for m in matches if pick(m.left)), Decimal(0))
        sound = sound and sides[0][5] - sides[1][5] == gap + sides[0][3] - sides[1][3]
        out.append(f"Closing proof{' ' + currency if currency else ''}:  {'A':>30} {'B':>30}")
        for label, count, amount in (("matched", 0, 1), ("only on this side", 2, 3), ("all rows", 4, 5)):
            out.append(f"  {label:<20}" + "".join(f" {sides[i][count]:>8} {'row ' if sides[i][count] == 1 else 'rows'} {money(sides[i][amount]):>16}" for i in (0, 1)))
        out.append(f"  A minus B = {money(sides[0][5] - sides[1][5])} = {money(gap)} differences in matches + {money(sides[0][3])} only in A - {money(sides[1][3])} only in B")
    if not sound:
        report.skip(" and ".join(names), "the closing proof does not add up; do not use this result")
    return out


def out_problem(path, force):
    """Why --out cannot be written, or an empty string. Only a file that this script wrote is replaced."""
    path = Path(path)
    if not path.parent.is_dir():
        return f"--out: the folder {path.parent} does not exist"
    if path.is_dir():
        return f"--out: {path} is a folder"
    if path.exists() and not force:
        try:
            with open(path, "rb") as handle:
                start = handle.read(200).decode("utf-8-sig", "replace")
        except OSError as error:
            return f"--out: {path} cannot be read ({error.strerror})"
        if re.split(r"[;,\t]", start.split("\r\n")[0].split("\n")[0])[:len(OUT_HEADER)] != OUT_HEADER:
            return f"--out: {path} exists and was not written by this script. Choose another name, or add --force to replace it"
    return ""


def write_result(path, rows, separator=",", decimal="."):
    """All rows with their match, in the separator and decimal mark of list A, so that the same Excel that
    wrote it can open the result. Text that a spreadsheet would run as a formula is quoted."""
    safe = lambda text: "'" + text if text[:1] in ("=", "+", "-", "@") else text
    exact = lambda value: f"{value.quantize(CENT) if value == value.quantize(CENT) else value.normalize():f}".replace(".", decimal)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=separator)
        writer.writerow([*OUT_HEADER, "column"])
        for row in sorted(rows, key=lambda r: (r.status == "open", r.group, r.side, r.line)):
            writer.writerow([row.group or "", row.status, row.side.upper(), row.line, safe(row.shown_key), row.date.isoformat() if row.date else "",
                             exact(row.amount), row.currency, safe(row.text), row.note, safe(row.column or ("sign turned" if row.amount and row.amount == -row.written else ""))])


def out_style(tables, args):
    """(separator, decimal mark) of list A, or of list B when A is a workbook."""
    for table, side in zip(tables, "ab"):
        if table.mark in (",", ";", "\t"):
            return table.mark, options_of(args, side)["decimal"] or table.decimal or ("," if table.mark == ";" else ".")
    comma = "," in (options_of(args, "a")["decimal"], options_of(args, "b")["decimal"])
    return (";", ",") if comma else (",", ".")


def main():
    parser = argparse.ArgumentParser(usage="reconcile.py LIST_A LIST_B [options], or reconcile.py --invoice FILE [options]; --help lists the options", description="Reconciles two lists of amounts (CSV, TSV, .xlsx) with a closing proof, or checks the arithmetic of an invoice.")
    parser.add_argument("lists", nargs="*", metavar="FILE", help="list A and list B")
    parser.add_argument("--invoice", metavar="FILE", help="check one invoice: lines, tax, and totals")
    for name, text in (("key", "column with the reference"), ("amount", "column with the amount"), ("date", "column with the date"), ("currency", "column with the currency"),
                       ("type", "column that says debit or credit"), ("sheet", "sheet to read"), ("where", "use only rows where COLUMN=VALUE, such as Account=1020"), ("decimal", "decimal mark, '.' or ','")):
        for side in ("", "-a", "-b"):
            parser.add_argument(f"--{name}{side}", metavar={"decimal": "MARK", "where": "COLUMN=VALUE"}.get(name, "NAME"), choices=(".", ",") if name == "decimal" else None,
                                help=text + (" in both lists" if not side else f", only in list {side[1].upper()}"))
    parser.add_argument("--days", type=int, default=3, help="how far dates may lie apart when references do not match (default: 3)")
    parser.add_argument("--tolerance", default="0", metavar="AMOUNT", help="how far amounts may differ, such as 0.01 (default: 0)")
    parser.add_argument("--group-size", type=int, default=4, help="most rows that may add up to one amount (default: 4)")
    parser.add_argument("--sign", choices=("auto", "same", "opposite"), default="auto", help="does B show money in the same direction as A? (default: auto)")
    parser.add_argument("--date-order", choices=("dmy", "mdy"), help="how to read 03/04/2026 (default: decide from the column)")
    parser.add_argument("--key-only", action="store_true", help="match by reference only")
    parser.add_argument("--keep-totals", action="store_true", help="treat total and balance lines as entries")
    parser.add_argument("--out", metavar="FILE", help="write all rows with their match to this CSV file")
    parser.add_argument("--force", action="store_true", help="let --out replace a file that this script did not write")
    parser.add_argument("--rounding", choices=("line", "total"), help="invoice: accept only this tax rounding (default: name the one that fits)")
    for name in ("net", "tax", "gross"):
        parser.add_argument(f"--{name}-total", metavar="AMOUNT", help=f"invoice: the {name} total, when it is not in the file")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    for name in ("tolerance", "net_total", "tax_total", "gross_total"):
        try:
            if getattr(args, name) is not None:
                setattr(args, name, typed_number(getattr(args, name), args.decimal))
        except ValueError as error:
            parser.error(f"--{name.replace('_', '-')}: {error}")
    if args.invoice:
        report = apei_report.Report("reconcile-lists", "invoice")
        try:
            check_invoice(args, report)
        except TableError as error:
            report.skip(args.invoice, str(error))
        return report.finish(args)
    if len(args.lists) != 2:
        parser.error("name two lists, or --invoice FILE")
    if not 0 <= args.tolerance < 1000 or args.days < 0 or not 2 <= args.group_size <= 6:
        parser.error("--tolerance must be 0 to 1000, --days 0 or more, --group-size 2 to 6")
    if args.out and any(Path(args.out).resolve() == Path(p).resolve() for p in args.lists):
        parser.error("--out would overwrite one of the lists")
    if args.out and (problem := out_problem(args.out, args.force)):
        parser.error(problem)
    report, notes, sides = apei_report.Report("reconcile-lists", "row"), [], []
    tables = []
    for path, side in zip(args.lists, "ab"):
        try:
            tables.append(open_list(path, side, args, notes))
        except TableError as error:
            report.skip(path, str(error))
    try:
        keys = common_key(tables, args) if len(tables) == 2 else ()
    except TableError as error:
        report.skip(" and ".join(args.lists), str(error))
        keys = ()
    for path, side, table, key in zip(args.lists, "ab", tables, keys):
        try:
            sides.append(load(path, side, table, key, args, report, notes))
        except TableError as error:
            report.skip(path, str(error))
    if len(sides) < 2:
        return report.finish(args)
    left, right = sides
    currencies = [{r.currency for r in rows if r.currency} for rows in sides]
    if any(currencies) and not all(currencies):  # one list does not say its currency
        for rows in sides:
            for row in rows:
                row.currency = ""
        known = max(currencies, key=len)
        if len(known) > 1:
            report.skip(args.lists[0 if not currencies[0] else 1], f"has no currency, while the other list has {', '.join(sorted(known))}; equal amounts may be different money. Compare one currency at a time with --where")
        else:
            notes.append(f"Only one list names a currency ({', '.join(known)}); it is assumed for both.")
    for path, rows in zip(args.lists, sides):
        if not rows:
            report.skip(path, "has no rows with an amount")
    report.checked = len(left) + len(right)
    names = [Path(p).as_posix() for p in args.lists]
    matches, open_left, open_right = reconcile(left, right, args, report, notes)
    for path, rows, other in ((names[0], open_left, "B"), (names[1], open_right, "A")):
        rows.sort(key=lambda r: -abs(r.amount))
        for row in rows[:SHOWN]:
            report.add("HIGH", "open-item", path, row.line, f"No counterpart in {other}." + (f" Hint: {row.note}." if row.note else ""), row.describe())
        if len(rows) > SHOWN:
            report.add("HIGH", "open-item", path, 0, f"{len(rows) - SHOWN} more open rows, together {said(rows[SHOWN:])}. `--out result.csv` lists all.")
    other_names = [m for m in matches if "references differ" in m.note]
    if other_names and not any(m.kind.startswith(("reference", "amount differs", "fee")) for m in matches):
        notes.append("The two lists have no reference in common: they number their rows differently, or a wrong column was used. Rows were matched by amount and date.")
        other_names = []
        for match in matches:
            match.note = ""
    if len(other_names) > 5:
        report.add("LOW", "reference-differs", names[0], other_names[0].left[0].line, f"{len(other_names)} pairs were matched by amount and date although their references differ. Read them in the --out file.")
    fees = [m for m in matches if m.kind == "fee taken off"]
    if fees:
        report.add("LOW", "fee-taken-off", names[0], fees[0].left[0].line, f"{len(fees)} pair{'s differ' if len(fees) > 1 else ' differs'} by exactly the fee that the list states, together {money(sum((abs(m.difference) for m in fees), Decimal(0)))}. Book the fees as a cost of their own.")
    for match in matches:
        first = match.left[0]
        lines = f"A row {', '.join(str(r.line) for r in match.left[:8])} / B row {', '.join(str(r.line) for r in match.right[:8])}"
        if match.kind == "amount differs":
            report.add("HIGH", "amount-differs", names[0], first.line, f"Same reference{'' if first.key == match.right[0].key else ' (named in the text of the other row)'}, but A has {said(match.left)} and B has {said(match.right)}: a difference of {money(abs(match.difference) if any(r.column for r in (*match.left, *match.right)) or match.left[0].amount < 0 and match.right[0].amount < 0 else match.difference)}.", "; ".join(filter(None, (first.shown_key, lines))))
        elif match.kind == "sum of several rows":
            report.add("MEDIUM", "group-match", names[0], first.line, "Matched because several rows add up to one amount. The references do not prove it, so confirm it.", f"{lines}; {said(match.left)}")
        elif "references differ" in match.note and len(other_names) <= 5:
            report.add("LOW", "reference-differs", names[0], first.line, "Matched by amount and date, but the references differ. Look whether one was mistyped.", f"{first.shown_key} / {match.right[0].shown_key}; {lines}; {first.said()}")
    duplicates(left, report, names[0])
    duplicates(right, report, names[1])
    table = proof(left, right, matches, open_left, open_right, names, report)
    kinds = Counter(m.kind for m in matches)
    for note in notes:
        report.note(note)
    if kinds:
        report.note("Matched by: " + ", ".join(f"{kind} {count}" for kind, count in kinds.most_common()) + ".")
    for line in table:
        report.note(line)
    if args.out:
        separator, decimal = out_style(tables, args)
        try:
            write_result(args.out, [*left, *right], separator, decimal)
            report.note(f"Every row with its match is in {args.out}.")
        except OSError as error:
            report.skip(args.out, f"could not be written ({error.strerror or 'error'})")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
