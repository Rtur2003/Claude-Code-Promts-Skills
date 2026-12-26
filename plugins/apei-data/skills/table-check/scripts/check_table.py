#!/usr/bin/env python3
"""Checks a table before somebody calculates with it.

    check_table.py orders.csv --key order_id
    check_table.py orders.csv --ref customer_id=customers.csv:id
    check_table.py export.csv --baseline last_month.csv
    check_table.py data/                                       every table in a folder

Reads CSV, TSV, and JSONL, also with .gz, row by row. It prints counts, line numbers, and column names, never a
value. Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = not checked.
"""

import argparse
import re
import statistics
import sys
import unicodedata
from collections import Counter
from hashlib import blake2b
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
from cells import MONTHS, NUMBERS, READ_AS_EMPTY, SHEET_DATE, broken_encoding, classify, difference, folded, value_of  # noqa: E402
from table_reader import Table, TableError, suffix  # noqa: E402

DISTINCT = 20_000
SAMPLE = 20_000
MAX_KEYS = 3_000_000
TABLES = {".csv", ".tsv", ".jsonl", ".ndjson"}
INVISIBLE = re.compile(r"[\u00a0\u00ad\u200b-\u200f\u2028\u2029\u202a-\u202e\u2060\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]")
CODE = re.compile(r"(?:^|_)(?:zip|zip_?code|postal|postal_?code|postcode|posta_kodu|plz|cep|fips|ean|gtin|upc|barcode|barkod|isbn|sku|iban|npi|naics|account_(?:no|number)|hesap_no|tckn|vkn|imei|iccid|routing)(?:_|$|\d)", re.I)
LONG_ID = re.compile(r"(?:^|_)(?:id|no|nr|number|code|phone|telephone|mobile|tel|telefon|gsm|ean|gtin|upc|barcode|barkod|isbn|sku|imei|iccid|account|order|tracking|npi|tckn)(?:_|$|\d)", re.I)
TOTALS = {"total", "totals", "grand total", "sum", "toplam", "genel toplam", "summe", "gesamt", "subtotal", "ara toplam"}
SENTINELS = {-1.0, -9.0, -99.0, -999.0, -9999.0, -99999.0, 999.0, 9999.0, 99999.0, 999999.0, 9999999.0, 99999999.0, 999999999.0, -2147483648.0, 2147483647.0, 8888.0, 88888.0}
FAR_CODES = [v for v in sorted(SENTINELS) if abs(v) >= 99]
NEAR_CODES = [-1, -2, -3, -4, -5, -6, -7, -8, -9, -66, -77, -88, -97, -98]  # "refused", "not asked" in surveys
SCALE_CODES = {66, 77, 88, 95, 96, 97, 98, 99, *(-n for n in (66, 77, 88, 97, 98, 99))}
BELOW_ZERO = re.compile(r"day|dy$|time|week|hour|minute|month|visit|offset|lag|diff|change|delta|temp|balance|net|return|shift|score_?change|elevation|depth|_x$|_y$|^[xyz]$|coord|lat|lon", re.I)  # small numbers under zero are ordinary there
_YEAR, _MONTH = r"(?:1[89]|20)\d\d", "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
PERIOD = re.compile(rf"{_YEAR}(?:[-/. ]?(?:0?[1-9]|1[0-2]|[QWH]\d{{1,2}}|[-/]\d\d))?|[QWH]\d{{1,2}}[-/. ]?(?:{_YEAR}|\d\d)|(?:0?[1-9]|1[0-2])[-/.]{_YEAR}|{_MONTH}(?:[ -]?(?:{_YEAR}|\d\d))?|\d{{1,2}}[-. ]{_MONTH}(?:[-. ]\d{{2,4}})?|{_YEAR}[- ]{_MONTH}", re.I)
STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR GU VI AS MP".split())
COUNTRIES = set("AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR "
                "GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT "
                "MU MV MW MX MY MZ NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US "
                "UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW EU EL UK XK".split())
REGIONS = {"EU", "AS", "AF", "SA", "OC", "AN", "EMEA", "APAC", "LATAM", "LA", "ME", "AP", "ROW"}
PLACE = re.compile(r"(?:^|_)(?:country|countries|nation|nationality|iso2?c?|iso_?a2|alpha_?2|cc|geo|region|continent|market|territory|ulke|ülke|kita|kıta|bolge|bölge|land|pays|pais)(?:_|$|\d)", re.I)
SENTINEL_DATES = {(1970, 1, 1), (1900, 1, 1), (1899, 12, 30), (1899, 12, 31), (1, 1, 1), (9999, 12, 31), (1901, 1, 1), (1753, 1, 1), (2999, 12, 31), (3000, 1, 1)}


def snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(name)).replace(" ", "_").replace("-", "_").replace(".", "_").lower()


def count(number, one, many=None):
    return f"{number:,} {one if number == 1 else many or one + 's'}"


def share(part, whole):
    value = 100 * part / whole if whole else 0
    return f"{value:.1f}%" if value >= 0.1 or not part else "under 0.1%"


def mark(cells):
    return blake2b("\x1f".join(cells).encode("utf-8", "replace"), digest_size=8).digest()


class Column:
    """What was seen in one column. It keeps counts, line numbers, and up to 20,000 different values to compare them."""

    def __init__(self, name):
        self.name, self.rows = name, 0
        self.kinds, self.first = Counter(), {}
        self.values, self.full = {}, False  # value: [count, first line]
        self.known = {}
        self.missing, self.units, self.bools = Counter(), {}, Counter()
        self.orders, self.separators, self.sentinel_dates = {}, Counter(), [0, 0]
        self.iso_low, self.iso_high = 0, 0  # ISO dates with a day up to 12, and later
        self.widths, self.zeros, self.zero_widths, self.long_round, self.long = Counter(), [0, 0], Counter(), 0, [0, 0]
        self.marks = {}  # rule: [count, first line]
        self.sample, self.step, self.numbers = [], 1, 0

    def note(self, rule, line):
        entry = self.marks.setdefault(rule, [0, line])
        entry[0] += 1

    def add(self, raw, line):
        self.rows += 1
        known = self.known.get(raw)
        if known is None:
            known = self.look(raw)
            if len(self.known) < DISTINCT:
                self.known[raw] = known
        kind, detail, marks, text = known
        for rule in marks:
            self.note(rule, line)
        self.kinds[kind] += 1
        self.first.setdefault(kind, line)
        entry = self.values.get(text)
        if entry:
            entry[0] += 1
        elif len(self.values) < DISTINCT:
            self.values[text] = [1, line]
        else:
            self.full = True
        if kind == "missing":
            self.missing[detail] += 1
        elif kind == "unit":
            self.units.setdefault(detail, [0, line])[0] += 1
        elif kind == "bool":
            self.bools[detail] += 1
        elif kind == "date":
            order, year, one, two, separator = detail
            self.orders.setdefault(order, [0, line])[0] += 1
            self.separators[separator] += 1
            if order == "ymd":
                self.iso_low += two <= 12
                self.iso_high += two > 12
            if order in ("ymd", "same", "dmy", "either") and ((year, one, two) if order == "ymd" else (year, two, one)) in SENTINEL_DATES:
                self.sentinel_dates[0] += 1
                self.sentinel_dates[1] = self.sentinel_dates[1] or line
        elif kind == "int":
            digits = len(text.lstrip("+-"))
            self.widths[digits] += 1
            if digits > 1 and text.lstrip("+-")[0] == "0":
                self.zeros[0] += 1
                self.zero_widths[digits] += 1
                self.zeros[1] = self.zeros[1] or line
            if digits >= 11:
                self.long[0] += 1
                if digits >= 16:
                    self.long[1] += 1
                    self.long_round += text.endswith("0" * (digits - 15))
        if kind in NUMBERS or kind == "unit":
            self.numbers += 1
            if self.numbers % self.step == 0:
                self.sample.append((text, kind, line))
                if len(self.sample) > SAMPLE:
                    self.sample = self.sample[1::2]
                    self.step *= 2

    def look(self, raw):
        text, marks = raw.strip(" \t"), []
        if text != raw and text:
            marks.append("outer-spaces")
        if not raw.isascii() or not raw.isprintable():
            if INVISIBLE.search(raw):
                marks.append("invisible-characters")
                text = INVISIBLE.sub(lambda m: " " if m.group() == "\u00a0" else "", text).strip()
            if "\ufffd" in raw:
                marks.append("lost-characters")
            elif broken_encoding(raw):
                marks.append("broken-encoding")
        kind, detail = classify(text)
        if kind == "science" and re.search(r"[eE]\+\d\d$", text):
            marks.append("shortened")
        if kind == "text":
            if text[0] == "=" and re.match(r"=(?:[A-Z][A-Z0-9.]*\(|.*[|!])", text):
                marks.append("formula-in-cell")
            if len(text) <= 7 and SHEET_DATE.match(text):
                marks.append("turned-into-date")
        return kind, detail, marks, text

    # ---- conclusions

    def filled(self):
        return self.rows - self.kinds["empty"] - self.kinds["missing"]

    def count_of(self, *kinds):
        return sum(self.kinds[k] for k in kinds)

    def is_numeric(self):
        return self.count_of(*NUMBERS, "unit") >= 0.9 * max(1, self.filled()) and self.filled() > 0

    def decimal_comma(self):
        return self.kinds["comma"] > self.kinds["point"]

    def is_period(self):
        """Dates, months, or quarters: each new file has new ones."""
        filled = self.filled()
        return self.count_of("date") >= 0.5 * max(1, filled) or filled > 0 and sum(n for v, (n, _) in self.values.items() if PERIOD.fullmatch(v)) >= 0.9 * filled

    def type_name(self):
        filled = self.filled()
        if not filled:
            return "empty"
        for name, kinds in (("date", ("date",)), ("yes/no", ("bool",)), ("whole number", ("int",)), ("number", tuple(NUMBERS)), ("amount with a unit", ("unit",))):
            if self.count_of(*kinds) >= 0.95 * filled:
                return name
        return "text"

    def count_of_zero(self):
        return self.values.get("0", (0,))[0]

    def times(self, number):
        """(how often this whole number stands in the column, first line)."""
        found = [e for e in (self.values.get(f"{number:.0f}{end}") for end in ("", ".0", ".00")) if e]
        if found or not self.full:
            return sum(e[0] for e in found), min((e[1] for e in found), default=0)
        lines = [line for value, line in self.parsed() if value == number]
        return len(lines) * self.step, min(lines, default=0)

    def parsed(self):
        comma = self.decimal_comma()
        return [(v, line) for text, kind, line in self.sample if (v := value_of(text, kind, comma)) is not None]


class Check:
    def __init__(self, report, name, path, args, added=None):
        self.report, self.name, self.path, self.args = report, name, path, args
        self.table, self.columns, self.count = None, [], 0
        self.other_width, self.blank_ends = {}, 0

    def add(self, severity, rule, message, line=0):
        self.report.add(severity, rule, self.name, line, message)

    def column(self, severity, rule, column, message, line=0):
        self.add(severity, rule, f"`{shown(column.name)}`: {message}", line)

    # ---- reading

    def read(self):
        self.table = Table(self.path, self.args.delimiter, self.args.encoding)
        if not self.table.columns:
            raise TableError("no header and no rows")
        names = [c.strip().lstrip("\ufeff") for c in self.table.columns]
        names = self.fit_header(names)
        self.columns = [Column(n or f"column {i}") for i, n in enumerate(names, 1)]
        width, seen, self.repeated, first_repeat = len(names), {}, 0, 0
        chosen = self.key_positions(names)
        keys, self.key_repeats, self.key_empty = {}, [0, 0], [0, 0]
        guesses = {} if chosen else {i: {} for i, n in enumerate(names) if re.search(r"(?:^|_)(?:id|uuid|guid|key)$", snake(n))}
        guess_repeats = {i: [0, 0] for i in guesses}
        self.last, self.swallowed = [], None
        for line, row in self.table.rows():
            self.count += 1
            if len(row) != width:
                if len(row) == width + 1 and not row[-1]:
                    self.blank_ends += 1
                    row = row[:-1]
                elif not any(cell.strip() for cell in row):
                    self.count -= 1
                    continue
                else:
                    entry = self.other_width.setdefault("more" if len(row) > width else "fewer", [0, line, max(map(len, row))])
                    entry[0] += 1
                    continue
            for column, cell in zip(self.columns, row):
                column.add(cell, line)
                if "\n" in cell and (inside := self.rows_inside(cell)):
                    self.swallowed = self.swallowed or [0, line]
                    self.swallowed[0] += inside
            if len(seen) < MAX_KEYS:
                whole = mark(row)
                if whole in seen:
                    self.repeated += 1
                    first_repeat = first_repeat or line
                else:
                    seen[whole] = line
            if chosen:
                cells = [" ".join(row[i].split()) for i in chosen]
                if not all(cells):
                    self.key_empty[0] += 1
                    self.key_empty[1] = self.key_empty[1] or line
                elif (one := mark(cells)) in keys:
                    self.key_repeats[0] += 1
                    self.key_repeats[1] = self.key_repeats[1] or line
                elif len(keys) < MAX_KEYS:
                    keys[one] = line
            for index, known in guesses.items():
                if guess_repeats[index][0] <= 1000 and row[index].strip() and len(known) < 200_000:
                    if (one := mark([row[index].strip()])) in known:
                        guess_repeats[index][0] += 1
                        guess_repeats[index][1] = guess_repeats[index][1] or line
                    else:
                        known[one] = line
            self.last = [*self.last[-2:], (line, row)]
        self.first_repeat, self.guess_repeats = first_repeat, guess_repeats
        self.names = names

    def rows_inside(self, cell):
        """How many lines of a cell look like rows of this table: a quotation mark that opened there was closed far below."""
        lines = [text for text in cell.split("\n")[1:-1] if text.strip()]
        alike = sum(text.count(self.table.delimiter) == len(self.columns) - 1 for text in lines) if not self.table.json else 0
        return alike if len(self.columns) > 2 and alike >= 3 and alike >= 0.8 * len(lines) else 0

    def fit_header(self, names):
        """R writes row names without a name in the header; some exports end the header with a delimiter."""
        self.shifted, self.above = False, 0
        if self.table.json:
            return names
        widths = Counter(len(row) for _, (_, row) in zip(range(200), self.table.rows()))
        if not widths:
            return names
        width, times = widths.most_common(1)[0]
        if len(widths) > 3 and times < 0.6 * sum(widths.values()):
            raise TableError(f"the first rows have {len(widths)} different lengths, so this is a list and not a table")
        filled = sum(bool(n) for n in names)
        if filled <= 2 and filled < width - 1 and times >= 0.8 * sum(widths.values()):  # a title stands above the header
            line, row = next((line, row) for line, row in self.table.rows() if len(row) == width)
            self.above, self.table.skip, self.table.columns = line, line - 1, row
            return [c.strip() for c in row]
        if width == len(names) + 1 and times == sum(widths.values()):
            self.shifted = True
            return ["row name", *names]
        if width == len(names) - 1 and not names[-1]:
            return names[:-1]
        return names

    def key_positions(self, names):
        wanted = [k for text in self.args.key or () for k in text.split(",")]
        absent = [k for k in wanted if k not in names]
        if absent:
            raise TableError(f"--key: there is no column {', '.join(absent)}")
        return [names.index(k) for k in wanted]

    # ---- rules

    def run(self):
        self.read()
        self.report.checked += 1
        self.check_file()
        self.check_header()
        self.check_rows()
        constant, empty, extreme, spaces = [], [], [], []
        self.strange, self.mixed, self.marked, self.coded = [], [], {}, {}
        comma_file = any(c.kinds["comma"] >= 3 and c.decimal_comma() and c.is_numeric() for c in self.columns)
        for column in self.columns:
            if self.count >= 10 and column.rows and not column.filled():
                empty.append(column)
                continue
            if self.count >= 100 and len(column.values) == 1:
                constant.append(column)
            self.check_marks(column, spaces)
            self.check_numbers(column, comma_file)
            self.check_codes(column)
            self.check_dates(column)
            self.check_missing(column)
            self.check_types(column)
            self.check_categories(column)
            self.check_range(column, extreme)
        for columns, rule, text in ((empty, "empty-column", "no value at all"), (constant, "one-value", "the same value in every row"), (spaces, "outer-spaces", "spaces before or after some values, so that joins and filters miss them")):
            if columns:
                self.add("LOW", rule, f"{listed(columns)}: {text}.")
        if self.strange:
            words = list(dict.fromkeys(w for _, found in self.strange for w in found))
            cells = sum(sum(found.values()) for _, found in self.strange)
            self.add("MEDIUM", "missing-word", f"{listed([c for c, _ in self.strange])}: {count(cells, 'cell')} with a sign for \"no value\" ({', '.join(f'`{w}`' for w in words[:4])}) that readers do not know, so a number column becomes text. Give it as `na_values`.", min(c.first["missing"] for c, _ in self.strange))
        self.report_mixed()
        self.report_marks()
        self.report_codes()
        if extreme:
            self.add("LOW", "far-values", f"{', '.join(f'`{c.name}` (line {line})' for c, line in extreme[:6])}: a few values are very far from the rest. That can be true. Look at them before you calculate an average.")

    def report_mixed(self):
        """Text in number columns. When one row is the cause in many columns, it is said once."""
        by_line = {}
        for item in self.mixed:
            by_line.setdefault(item[3], []).append(item)
        for line, items in by_line.items():
            if len(items) >= 3:
                early = " It may be a second header row or a row with units." if line <= 5 else ""
                self.add("MEDIUM", "text-among-numbers", f"{listed([i[0] for i in items])}: this row has text where the other rows have numbers.{early} Every one of these columns becomes text.", line)
                continue
            for column, text, filled, _ in items:
                self.column("MEDIUM", "text-among-numbers", column, f"{count(text, 'cell')} of {filled:,} {'is' if text == 1 else 'are'} no number, so the whole column becomes text, or these rows are lost.", line)

    def check_file(self):
        table = self.table
        if table.bad_byte and table.guessed:
            guess = "Windows-1254 (Turkish)" if table.encoding == "cp1254" else "Windows-1252 (Western European)"
            self.add("MEDIUM", "not-utf-8", f"The file is not UTF-8, and line {table.bad_byte} has the first other byte. It looks like {guess}, which is a guess. Name the encoding when you read it, or letters turn into others, and save it as UTF-8.", table.bad_byte)
        if table.broken:
            line, reason = table.broken[0]
            self.add("HIGH", "broken-line", f"{count(len(table.broken), 'line')}: {reason}. Those rows are missing from everything that was counted here.", line)
        if self.swallowed:
            self.add("HIGH", "swallowed-rows", f"{count(self.swallowed[0], 'line')} that look like rows of this table stand inside a single cell. A quotation mark opens there and is closed far below, so every reader loses these rows, and they were not checked here. Double the mark, or export the file again.", self.swallowed[1])
        if self.other_width:
            total = sum(e[0] for e in self.other_width.values())
            line = min(e[1] for e in self.other_width.values())
            parts = " and ".join(f"{e[0]:,} with {k} cells" for k, e in self.other_width.items())
            quoted = max(e[2] for e in self.other_width.values()) > 2000
            hint = " One of them holds a very long cell, so a quotation mark is probably never closed." if quoted else " Usually a delimiter or a line break stands inside a value without quotes."
            self.add("HIGH", "ragged-rows", f"{count(total, 'row')} of {self.count:,} {'does' if total == 1 else 'do'} not have the {len(self.columns)} cells of the header ({parts}). Their values stand in the wrong column, or the reader drops them.{hint}", line)
        if self.above:
            self.add("MEDIUM", "lines-above-header", f"The column names are on line {self.above}, below a title or notes. A reader takes the first line as the header. Skip {self.above - 1} line(s) when you read the file, or remove them.", self.above)
        if self.shifted:
            self.add("MEDIUM", "header-too-short", "The header has one name fewer than the rows have cells. Some readers take the first column as row names, others move every name one column to the left. Give that column a name.", 1)
        if table.delimiter not in (",", "", "\t") and suffix(self.path) == ".csv":
            self.report.note(f"{self.name}: the delimiter is `{table.delimiter}`, so a reader that expects commas sees one column.")

    def check_header(self):
        raw = self.table.columns
        kinds = [classify(n.strip())[0] for n in self.names if n]
        if kinds and not self.table.json and sum(k in NUMBERS or k == "date" for k in kinds) > 0.3 * len(kinds) and not all(re.fullmatch(r"(?:1[5-9]|2[01])\d\d(?:-\d\d|\.0)?|\d{1,3}", n) for n, k in zip([n for n in self.names if n], kinds) if k in NUMBERS or k == "date"):
            self.add("MEDIUM", "no-header", "The first line looks like data, so a reader takes it as column names and one row is lost. Read it with no header, and give the names yourself.", 1)
            return
        twice = [n for n, k in Counter(self.names).items() if k > 1 and n]
        if twice:
            self.add("HIGH", "same-column-name", f"{len(twice)} column {'name stands' if len(twice) == 1 else 'names stand'} in the header twice ({', '.join(f'`{n}`' for n in twice[:4])}). A reader keeps one of them or renames it without a word.", 1)
        blank = sum(not n and c.filled() > 0 for n, c in list(zip(self.names, self.columns))[1:])
        if blank:
            self.add("LOW", "unnamed-column", f"{count(blank, 'column')} without a name.", 1)
        padded = [n for n in raw if n != n.strip()]
        if padded and not self.table.json:
            self.add("LOW", "header-spaces", f"{count(len(padded), 'column name')} with a space at the edge, so `table[\"name\"]` does not find {'it' if len(padded) == 1 else 'them'}.", 1)

    def check_rows(self):
        if self.repeated:
            only = " There is no column that tells two real events apart, so ask before you delete them." if not self.args.key else ""
            self.add("MEDIUM" if self.repeated >= 0.001 * self.count else "LOW", "same-rows", f"{count(self.repeated, 'row')} ({share(self.repeated, self.count)}) {'is an exact copy' if self.repeated == 1 else 'are exact copies'} of an earlier row. Sums and counts are too high if they came from a double load.{only}", self.first_repeat)
        if self.key_repeats[0]:
            self.add("HIGH", "key-not-unique", f"{count(self.key_repeats[0], 'row')} repeat{'s' if self.key_repeats[0] == 1 else ''} an earlier key (`{'`, `'.join(self.args.key)}`). A join on it multiplies rows, and every sum after that join is wrong.", self.key_repeats[1])
        if self.key_empty[0]:
            self.add("HIGH", "key-empty", f"{count(self.key_empty[0], 'row')} without a complete key.", self.key_empty[1])
        for index, (repeats, line) in self.guess_repeats.items():
            column = self.columns[index]
            if 0 < repeats <= min(1000, 0.02 * self.count) and self.count >= 50:
                self.column("MEDIUM", "almost-unique", column, f"looks like a key and is unique except for {count(repeats, 'row')}. Find out whether these are copies, or say which columns together are the key (`--key`).", line)
        if len(self.last) == 3 and self.count >= 5:
            for line, row in self.last:
                first = next((c.strip().lower().strip(" :*") for c in row if c.strip()), "")
                if first in TOTALS and sum(bool(c.strip()) for c in row) > 1:
                    self.add("MEDIUM", "total-row", "The last rows hold a total. Every sum over the column counts it twice.", line)
                    break

    def check_marks(self, column, spaces):
        found = column.marks
        if "outer-spaces" in found:
            spaces.append(column)
        for rule, severity, text in (
                ("lost-characters", "HIGH", "the replacement character `\ufffd`. Letters were lost in an earlier conversion and cannot be brought back from this file. Export it again"),
                ("broken-encoding", "HIGH", "UTF-8 that was read as Windows-1252, so one letter became two odd ones. Repair the conversion where the file was made, or encode as cp1252 and decode as UTF-8 once"),
                ("invisible-characters", "MEDIUM", "invisible characters such as a non-breaking space or a zero-width mark. Two values that look the same are different then"),
                ("formula-in-cell", "MEDIUM", "text that starts like a spreadsheet formula. A spreadsheet runs it when somebody opens the file, which is also a known attack. Put an apostrophe in front, or remove it"),
                ("turned-into-date", "MEDIUM", "text like `1-Mar` or `Sep-02`: a spreadsheet turned a name or a code into a date. Get the values from the source again")):
            if rule in found and not (rule == "turned-into-date" and found[rule][0] > 0.2 * column.filled()):
                self.marked.setdefault((rule, severity, text), []).append((column, *found[rule]))
        if column.kinds["error"]:
            self.marked.setdefault(("spreadsheet-error", "HIGH", "an error text of a spreadsheet, such as a broken reference or `####`. Repair the workbook and export again"), []).append((column, column.kinds["error"], column.first["error"]))

    def report_marks(self):
        for (rule, severity, text), items in self.marked.items():
            number, rows = sum(i[1] for i in items), sum(i[0].rows for i in items)
            if severity == "HIGH" and number < 0.001 * rows:
                severity = "MEDIUM"
            self.add(severity, rule, f"{listed([i[0] for i in items])}: {count(number, 'cell')} with {text}.", min(i[2] for i in items))

    def check_numbers(self, column, comma_file):
        kinds, filled = column.kinds, column.filled()
        numbers = column.count_of(*NUMBERS)
        if numbers >= 0.5 * max(filled, 1) and filled:
            comma, point = kinds["comma"] + kinds["groups-point"], kinds["point"] + kinds["groups-comma"]
            if comma and point:
                self.column("HIGH", "mixed-decimal-marks", column, f"{comma:,} numbers are written with a decimal comma (12,5) and {point:,} with a decimal point (12.5). One of the two groups is read as text or as a number that is 10, 100, or 1000 times too large.",
                            max(column.first.get(k, 0) for k in ("comma", "point")) or column.first.get("groups-point") or 0)
            elif comma:
                unsure = kinds["point3"]
                text = f"{count(comma, 'number')} with a decimal comma. pandas and most databases read them as text; use `decimal=\",\"` and `thousands=\".\"`."
                if unsure:
                    text += f" {unsure:,} cells such as 1.234 mean one thousand two hundred and thirty-four here, and a default reader takes them as 1.234, without an error."
                self.column("MEDIUM" if unsure else "LOW", "decimal-comma", column, text, column.first["point3"] if unsure else column.first.get("comma", 0))
            elif kinds["point3"] and comma_file and not point:
                self.column("MEDIUM", "decimal-comma", column, f"{count(kinds['point3'], 'cell')} written like 1.234 in a file whose other columns use the decimal comma, so they are probably thousands. A default reader makes them 1000 times too small.", column.first["point3"])
            elif kinds["point3"] >= 5 and self.table.delimiter == ";" and kinds["point3"] == numbers:
                self.column("MEDIUM", "unclear-point", column, f"every number is written like 1.234, and `;` between the columns is usual where the comma is the decimal mark. If these are thousands, a default reader makes them 1000 times too small, without an error. Ask which one it is.", column.first["point3"])
            elif kinds["comma3"] and not kinds["point"] and not kinds["groups-comma"] and kinds["comma3"] >= 0.8 * numbers and not kinds["int"]:
                self.column("LOW", "unclear-comma", column, f"{count(kinds['comma3'], 'cell')} written like 1,234. Nothing in the column says whether that is 1234 or 1.234. Ask, and set `thousands` or `decimal` when you read it.", column.first["comma3"])
        measured = column.kinds["unit"] + numbers >= 0.8 * filled
        if len(column.units) > 1 and measured:
            names = ", ".join(f"{u} ({e[0]:,})" for u, e in sorted(column.units.items(), key=lambda e: -e[1][0]))
            self.column("HIGH", "mixed-units", column, f"the values have different units: {names}. A sum or an average over them has no meaning. Convert them, and keep the unit in its own column.", max(e[1] for e in column.units.values()))
        elif column.units and numbers >= 3 and column.kinds["unit"] >= 3 and measured:
            unit = next(iter(column.units))
            self.column("MEDIUM", "unit-sometimes", column, f"{count(column.kinds['unit'], 'cell')} with the unit {unit} and {numbers:,} without one. Do the others mean the same unit?", column.first["unit"])

    def check_codes(self, column):
        numbers, integers, name = column.count_of(*NUMBERS), column.kinds["int"], snake(column.name)
        science, line = column.marks.get("shortened", (0, 0))
        if science and (column.long[0] >= 0.5 * max(1, integers) and integers > 0 or LONG_ID.search(name) and not column.kinds["point"]):
            self.column("HIGH", "digits-lost", column, f"{count(science, 'cell')} written like 1.23E+15 in a column of long numbers. A spreadsheet shortened them, and the last digits are gone. Export the column again as text.", line)
        elif column.long[1] >= 5 and column.long_round >= 0.95 * column.long[1]:
            self.column("HIGH", "digits-lost", column, f"{count(column.long[1], 'number')} with 16 or more digits, and all end in zeros after the 15th digit. A spreadsheet keeps 15 digits, so the real ends are gone. Export the column again as text.", column.first["int"])
        elif column.long[1] and not column.zeros[0]:
            self.column("LOW", "long-numbers", column, "numbers with 16 or more digits. A spreadsheet and any reader that uses floating point change the last digits. Read the column as text.", column.first["int"])
        if integers < 0.9 * max(1, column.filled()) or not integers:
            return
        lost = self.zeros_partly_lost(column, integers) if column.zeros[0] else None
        if lost:
            width, shorter, line = lost
            self.column("MEDIUM", "zeros-lost", column, f"codes with {width} digits, {column.zeros[0]:,} of them start with a zero, and {count(shorter, 'value')} {'has' if shorter == 1 else 'have'} fewer digits and no zero in front. The zeros were lost in a part of the rows, "
                        f"as when two exports are put together, so a join misses those. Read the column as text (`dtype=str`), and get that part again, or fill it up to {width} digits if the code always has that length.", line)
        elif column.zeros[0]:
            self.column("LOW", "codes-with-zeros", column, f"{count(column.zeros[0], 'value')} start{'s' if column.zeros[0] == 1 else ''} with a zero, so this is a code and not a number. Read it as text (`dtype=str`), or the zeros disappear.", column.zeros[1])
        elif CODE.search(name) and numbers >= 20:
            width, common = column.widths.most_common(1)[0]
            shorter = sum(n for w, n in column.widths.items() if width - 3 <= w < width)
            longer = sum(n for w, n in column.widths.items() if w > width)
            if width >= 4 and shorter and longer <= 0.02 * integers and common >= 0.5 * integers and shorter < common:
                self.column("MEDIUM", "zeros-lost", column, f"most values have {width} digits, {shorter:,} have fewer, and none starts with a zero. A spreadsheet or a number column probably removed the leading zeros. Fill them up to {width} digits only if that is the rule for this code.", column.first["int"])

    @staticmethod
    def zeros_partly_lost(column, integers):
        """(digits, shorter values, line) when every code that starts with a zero has one length, and others are shorter."""
        width, same = column.zero_widths.most_common(1)[0]
        shorter = sum(n for w, n in column.widths.items() if width - 3 <= w < width) - column.count_of_zero()
        longer = sum(n for w, n in column.widths.items() if w > width)
        if width < 4 or same < column.zeros[0] or column.zeros[0] < 3 or shorter < 2 or longer > 0.02 * integers or column.widths[width] < 0.5 * integers:
            return None
        lines = [line for text, (_, line) in column.values.items() if text.isdigit() and text != "0" and width - 3 <= len(text) < width]
        return width, shorter, min(lines, default=column.first["int"])

    def check_dates(self, column):
        dates, orders = column.kinds["date"], column.orders
        if not dates:
            return
        impossible = orders.get("impossible")
        if impossible and dates >= 0.5 * column.filled():
            self.column("HIGH", "impossible-date", column, f"{count(impossible[0], 'date')} that cannot exist, such as 31 April or month 13. A reader turns them into gaps or moves them.", impossible[1])
        if dates < 0.5 * column.filled():
            return
        day_first, month_first, unsure, iso = (orders.get(k, [0, 0]) for k in ("dmy", "mdy", "either", "ymd"))
        local = day_first[0] + month_first[0] + unsure[0]
        if day_first[0] and month_first[0]:
            self.column("HIGH", "mixed-date-order", column, f"{count(day_first[0], 'date')} can only be day/month and {count(month_first[0], 'date')} only month/day. {count(unsure[0], 'date')} could be both, and nobody can tell from this file which is right. Go back to the source.", max(day_first[1], month_first[1]))
        elif iso[0] >= 5 and local >= 5 and not column.iso_high and not unsure[0]:
            self.column("HIGH", "dates-swapped", column, f"all {iso[0]:,} ISO dates have a day up to 12, and all {local:,} other dates a day after 12. That happens when a program reads dates in the wrong order and leaves the impossible ones as text: in the ISO dates day and month are swapped. Read the original file again with the right order.", iso[1])
        elif local and iso[0] or orders.get("words") and (local or iso[0]):
            self.column("MEDIUM", "mixed-date-formats", column, f"dates in {sum(bool(v[0]) for v in (iso, orders.get('words', [0, 0]), [local, 0]))} formats ({iso[0]:,} ISO, {local:,} with numbers in local order, {orders.get('words', [0])[0]:,} with month names). Readers guess for each cell.", max(iso[1], day_first[1], month_first[1], unsure[1]))
        elif unsure[0] and not day_first[0] and not month_first[0] and "." not in "".join(column.separators):
            self.column("MEDIUM", "unclear-date-order", column, f"every date could be day/month or month/day (all {unsure[0]:,} have both parts up to 12). pandas and Excel choose by their own rule. Ask, then give the format when you read it.", unsure[1])
        elif day_first[0] and not month_first[0] and unsure[0] and "/" in "".join(column.separators):
            self.column("LOW", "day-first", column, f"the dates are day/month, which {count(day_first[0], 'row')} prove. A US default swaps the other {unsure[0]:,}. Give the format when you read it, for example `format=\"%d/%m/%Y\"`.", unsure[1])
        if column.kinds["int"] >= 3 and column.kinds["int"] < dates:
            values = [v for v, _ in column.parsed()]
            if values and sum(20_000 < v < 60_000 for v in values) > 0.9 * len(values):
                self.column("HIGH", "excel-day-number", column, f"{count(column.kinds['int'], 'cell')} such as 45000 among the dates. They are the day numbers of a spreadsheet (days since 1899-12-30).", column.first["int"])
        number, line = column.sentinel_dates
        if number >= max(2, 5 * dates / max(1, len(column.values))):
            self.column("MEDIUM", "date-as-missing", column, f"{count(number, 'cell')} hold{'s' if number == 1 else ''} a date that usually means \"no date\", such as 1970-01-01, 1900-01-01, or 9999-12-31. Turn them into gaps before you calculate a duration or a minimum.", line)

    def check_missing(self, column):
        numeric = column.is_numeric()
        words = Counter(column.missing)
        styles = len(words) + bool(column.kinds["empty"])
        strange = {w: n for w, n in words.items() if w not in READ_AS_EMPTY}
        if numeric and strange:
            self.strange.append((column, strange))
        elif styles > 1 and words:
            self.column("LOW", "missing-styles", column, f"{styles} ways to say \"no value\" ({', '.join([*(f'`{w}`' for w in list(words)[:4]), *(['empty'] if column.kinds['empty'] else [])])}). Ask whether they mean different things, such as \"not asked\" and \"no answer\".", column.first["missing"])
        if "na" in words and "NA" in column.values and not column.full:
            self.check_na(column, words["na"])
        if not numeric:
            return
        if found := self.number_codes(column):
            self.coded.setdefault((found[0], found[3]), []).append((column, *found[1:3]))

    def report_codes(self):
        """Numbers that stand for a gap; said once for all columns that use the same ones."""
        for (codes, likely), items in self.coded.items():
            shown, one = " and ".join(filter(None, [", ".join(map(str, codes[:-1])), str(codes[-1])])), len(codes) == 1
            why = "" if codes[0] < -99 or codes[0] > 99 else ", such as refused or not asked"
            self.add("MEDIUM" if likely else "LOW", "number-as-missing", f"{listed([i[0] for i in items])}: {shown} {'stands' if one else 'stand'} here {count(sum(i[1] for i in items), 'time')}, away from all other values, so {'it' if one else 'they'} {'probably' if likely else 'may'} mean{'s' if one and likely else ''} \"no value\"{why}. "
                     f"{'It changes' if one else 'They change'} every average. Turn {'it into a gap' if one else 'them into gaps, and look in the codebook first, because they may mean different things'}.", min(i[2] for i in items))

    def check_na(self, column, times):
        """`NA` in a column of country or region codes. In a column of US states it can only be a gap."""
        codes = {v for v in column.values if v and v != "NA" and v.lower() not in READ_AS_EMPTY}
        two = {v for v in codes if re.fullmatch(r"[A-Z]{2}", v)}
        named = bool(PLACE.search(snake(column.name)))
        if len(two) < 0.8 * len(codes) or len(codes) < 3 or two <= STATES and not named:
            return
        if len(two & COUNTRIES) >= 0.9 * len(two) and (named or len(two) >= 4) or named and (len(two) >= 10 or codes <= REGIONS | COUNTRIES):
            self.column("MEDIUM", "na-is-a-code", column, f"`NA` stands among two-letter codes {count(times, 'time')}, and there it can mean Namibia or North America. pandas turns it into a gap; read the column with `keep_default_na=False`. If a program such as R wrote the file, `NA` may also be its word for a gap, so ask.", column.values["NA"][1])

    @staticmethod
    def number_codes(column):
        """(codes, rows, first line, likely) for numbers that stand for "no value", or None."""
        parsed = [v for v, _ in column.parsed()]
        if len(parsed) < 30:
            return None
        special = SENTINELS | set(NEAR_CODES) | SCALE_CODES
        seen = {v for v in parsed if v > 5 and v not in special}
        short = 9 in seen and seen <= {8, 9}  # a scale up to 5, and then nothing before 8
        others = [v for v in parsed if v not in special and not (short and v > 5)]
        if len(others) < 30:
            return None
        low, high = min(others), max(others)
        rows = len(parsed) * column.step
        hits = {}
        for value in FAR_CODES:
            times, line = column.times(value)
            if not times:
                continue
            far = value < 0 <= low or value <= -999 and value < 3 * low and times >= 3 or value > 0 and value > (3 if times >= 3 else 20) * max(abs(high), abs(low))
            if far:
                hits[value] = times, line
        regular = sorted(set(others))
        scale = not column.full and high <= 10 and low >= 0 and 2 <= len(regular) and all(v == int(v) for v in regular) and len(regular) >= (high - low) / 2
        negative = {v: column.times(v) for v in NEAR_CODES} if low >= 0 else {}
        negative = {v: found for v, found in negative.items() if found[0]}
        if len(negative) > 1 and (min(negative) == -len(negative) or max(negative) - min(negative) >= len(negative) and min(negative) > -66):  # -1, -2, -3 are ordinary differences, and -7 with -1 are days before a start
            negative = {}
        if BELOW_ZERO.search(snake(column.name)):
            negative = {v: found for v, found in negative.items() if v <= -66}
        for value, (times, line) in negative.items():
            if value <= -66 or (high > 20 or scale and high > 1 and low >= 1 or len(negative) > 1) and times >= 3 and times >= 0.01 * rows and (value in (-1, -9) or len(negative) > 1 and value in (-7, -8)):
                hits[value] = times, line
        if scale and not hits:
            present = {v: column.times(v) for v in SCALE_CODES if v > 0}
            hits = {v: found for v, found in present.items() if found[0]}
        likely = bool(hits)
        if short and scale and not hits and low == 1 and rows >= 100 and column.times(9)[0] >= 3:
            hits = {v: found for v in (8, 9) if (found := column.times(v))[0]}
        if not hits:
            return None
        codes = tuple(sorted(map(int, hits)))
        return codes, sum(times for times, _ in hits.values()), min(line for _, line in hits.values()), likely

    def check_types(self, column):
        filled = column.filled()
        if filled < 20:
            return
        numbers = column.count_of(*NUMBERS, "unit")
        text = column.count_of("text", "bool", "date")
        if 0 < text <= 0.1 * filled and numbers >= 0.9 * filled:
            kind = next(k for k in ("text", "date", "bool") if column.kinds[k])
            self.mixed.append((column, text, filled, column.first[kind]))
        dates, others = column.kinds["date"], filled - column.kinds["date"]
        if dates >= 0.9 * filled and column.kinds["text"] and others <= 0.1 * filled:
            self.column("MEDIUM", "text-among-dates", column, f"{count(column.kinds['text'], 'cell')} {'is' if column.kinds['text'] == 1 else 'are'} no date that can be read.", column.first["text"])
        flags = column.kinds["bool"]
        if flags and len(column.bools) > 1 and flags + column.kinds["int"] >= 0.95 * filled:
            self.column("MEDIUM", "mixed-yes-no", column, f"yes and no are written in {len(column.bools)} ways ({', '.join(column.bools)}).", column.first["bool"])
        elif flags and column.kinds["int"] and flags + column.kinds["int"] >= 0.95 * filled and set(v for v in column.values if v.isdigit()) <= {"0", "1"}:
            self.column("MEDIUM", "mixed-yes-no", column, f"{flags:,} cells say {next(iter(column.bools))} and {column.kinds['int']:,} say 0 or 1.", column.first["int"])

    def check_categories(self, column):
        """Spellings of one category: only for text that repeats, because two similar names of people can be two people."""
        if column.full or column.kinds["text"] < 0.5 * max(1, column.filled()) or len(column.values) > 0.5 * self.count or len(column.values) > 5000 or self.count < 20:
            return
        groups = {}
        for value, (number, line) in column.values.items():
            if value and len(value) <= 80 and re.search(r"[^\W\d]", value):
                groups.setdefault(folded(value), []).append((number, line, value))
        same = [sorted(g, reverse=True) for g in groups.values() if len(g) > 1]
        if not same:
            return
        rows = sum(sum(n for n, _, _ in g[1:]) for g in same)
        reasons = Counter(difference(g[0][2], other[2]) for g in same for other in g[1:])
        line = min(g[1][1] for g in same)
        first = next(g for g in same if g[1][1] == line)
        self.column("MEDIUM", "spelling-variants", column, f"{count(len(same), 'category', 'categories')} written in more than one way; the ways differ in {' and in '.join(k for k, _ in reasons.most_common(3))}. {count(rows, 'row')} fall{'s' if rows == 1 else ''} out of a group or a join. Compare line {first[0][1]} with line {line}.", line)

    def check_range(self, column, extreme):
        if not column.is_numeric():
            return
        name, parsed = snake(column.name), column.parsed()
        if len(parsed) < 20:
            return
        limits = next((v for pattern, v in ((r"^(?:lat|latitude|enlem)$|_lat(?:itude)?$", (-90, 90, "a latitude")), (r"^(?:lon|lng|long|longitude|boylam)$|_(?:lon|lng|longitude)$", (-180, 180, "a longitude")), (r"^(?:age|yas|yaş)$", (0, 125, "an age"))) if re.search(pattern, name)), None)
        if limits:
            low, high, what = limits
            wrong = [(v, line) for v, line in parsed if not low <= v <= high and v not in SENTINELS]
            other_scale = what == "a longitude" and all(0 <= v <= 360 for v, _ in parsed)  # counted from 0 to 360
            if wrong and len(wrong) < 0.05 * len(parsed) and not other_scale:  # more than that is another unit, such as an age in months
                self.column("MEDIUM" if what == "an age" else "HIGH", "impossible-number", column, f"{count(len(wrong) * column.step, 'value')} outside {low} to {high}, which {what} cannot be{' in years. Are some of them in months or days?' if what == 'an age' else '.'}", wrong[0][1])
                return
            zero = [line for v, line in parsed if v == 0]
            if "itude" in what and len(zero) >= 3 and sum(abs(v) < 1 for v, _ in parsed) < 2 * len(zero):
                self.column("MEDIUM", "number-as-missing", column, f"0 stands here {len(zero) * column.step:,} times. On a map that is the sea off West Africa, so it probably means \"no position\".", zero[0])
        values = sorted(v for v, _ in parsed)
        if len(values) < 100:
            return
        quarter, middle, upper = (values[int(len(values) * q)] for q in (0.25, 0.5, 0.75))
        spread = upper - quarter
        if spread > 0:
            far = [(abs(v - middle), line) for v, line in parsed if abs(v - middle) > 100 * spread and v not in SENTINELS]
            if far and len(far) <= max(3, 0.001 * len(values)):
                extreme.append((column, max(far)[1]))

    # ---- other files

    def check_reference(self, text):
        match = re.fullmatch(r"([^=]+)=(.+):([^:]+)", text)
        if not match:
            raise TableError(f"--ref {text}: write column=file.csv:column")
        column, path, other = match.groups()
        if column not in self.names:
            raise TableError(f"--ref: there is no column {column}")
        if not Path(path).is_file():
            raise TableError(f"--ref: there is no file {path}")
        table = Table(path)
        names = [c.strip() for c in table.columns]
        if other not in names:
            raise TableError(f"--ref: {path} has no column {other}")
        index, known, loose = names.index(other), set(), set()
        for _, row in table.rows():
            if index < len(row) and row[index].strip():
                known.add(row[index].strip())
                loose.add(loosely(row[index]))
        here, lost, near, values, first = self.names.index(column), 0, 0, set(), 0
        for line, row in self.table.rows():
            value = row[here].strip() if here < len(row) else ""
            if not value or value in known or value.lower() in READ_AS_EMPTY:
                continue
            first = first or line
            lost += 1
            values.add(mark([value]))
            near += loosely(value) in loose
        if lost:
            hint = f" {near:,} of them match when case, spaces, leading zeros, and `.0` are ignored, so the two files write the same key in two ways." if near else ""
            self.add("HIGH", "missing-reference", f"`{column}`: {count(lost, 'row')} ({share(lost, self.count)}, {count(len(values), 'different value')}) not found in `{other}` of {path}. An inner join drops them without a message.{hint}", first)
        else:
            self.report.note(f"{self.name}: every `{column}` is in `{other}` of {path}.")

    def compare(self, old):
        """This file against an earlier one."""
        mine, before = {c.name: c for c in self.columns}, {c.name: c for c in old.columns}
        gone, new = [n for n in before if n not in mine], [n for n in mine if n not in before]
        if gone:
            self.add("HIGH", "column-gone", f"{', '.join(f'`{n}`' for n in gone[:6])}: in {old.name}, and not in this file." + (f" New here: {', '.join(f'`{n}`' for n in new[:6])}. Was it renamed?" if new else ""))
        elif new:
            self.add("LOW", "column-new", f"{', '.join(f'`{n}`' for n in new[:6])}: not in {old.name}.")
        if old.count and (self.count < 0.5 * old.count or self.count > 2 * old.count):
            self.add("MEDIUM", "row-count", f"{self.count:,} rows, and {old.count:,} in {old.name}. A load may be incomplete or doubled.")
        else:
            self.report.note(f"{self.name}: {self.count:,} rows, {old.name}: {old.count:,}.")
        for name, column in mine.items():
            earlier = before.get(name)
            if not earlier or not earlier.rows or not column.rows:
                continue
            one, two = earlier.type_name(), column.type_name()
            if one != two and "empty" not in (one, two) and {one, two} != {"whole number", "number"}:
                self.column("HIGH", "type-changed", column, f"was {one} and is now {two}.", column.first.get("text", 0))
                continue
            gaps, more = 1 - earlier.filled() / earlier.rows, 1 - column.filled() / column.rows
            if more > gaps + 0.05 and more > 1.5 * gaps:
                self.column("HIGH" if more > 0.95 > gaps + 0.1 else "MEDIUM", "more-gaps", column, f"{more:.0%} of the cells are empty, and {gaps:.0%} were in {old.name}.")
            if column.is_numeric() and earlier.is_numeric():
                a, b = ([v for v, _ in c.parsed()] for c in (earlier, column))
                if len(a) >= 30 and len(b) >= 30:
                    x, y = statistics.median(map(abs, a)), statistics.median(map(abs, b))
                    if x and y and not 0.2 < y / x < 5:
                        self.column("MEDIUM", "other-scale", column, f"the typical size is {y / x:.3g} times that of {old.name}. Was the unit changed, for example cents to euros?")
            elif not column.full and not earlier.full and not column.is_period() and not earlier.is_period() and len(earlier.values) <= 200 and column.rows >= 100 and earlier.rows >= 100:
                new_rows = sum(n for v, (n, _) in column.values.items() if v and v not in earlier.values)
                distance = sum(abs(column.values.get(v, (0,))[0] / column.rows - earlier.values.get(v, (0,))[0] / earlier.rows) for v in {*column.values, *earlier.values}) / 2
                if distance > 0.2:
                    self.column("MEDIUM", "other-shares", column, f"the shares of the categories moved by {distance:.0%} against {old.name}; {count(new_rows, 'row')} with a value that did not exist there.")


def loosely(text):
    text = unicodedata.normalize("NFKC", text).strip().casefold()
    text = text[:-2] if re.fullmatch(r"\d+\.0", text) else text
    return text.lstrip("0") or "0"


def shown(name):
    return name if len(name) <= 48 else name[:45] + "..."


def listed(columns):
    return ", ".join(f"`{shown(c.name)}`" for c in columns[:6]) + (f" and {len(columns) - 6} more" if len(columns) > 6 else "")


def main():
    parser = argparse.ArgumentParser(description="Checks CSV, TSV, and JSONL tables: broken rows and letters, repeated rows and keys, mixed dates, decimal commas, units, codes that lost their zeros, numbers that mean \"no value\", and spellings of one category.")
    parser.add_argument("path", nargs="*", default=["."], help="files, or folders with tables (default: .)")
    parser.add_argument("--key", action="append", help="column that has to be unique; repeat it, or separate with commas, for a key of several columns")
    parser.add_argument("--ref", action="append", metavar="COLUMN=FILE:COLUMN", help="every value of COLUMN has to occur in a column of another file")
    parser.add_argument("--baseline", help="an earlier version of the same table to compare with")
    parser.add_argument("--delimiter", help="delimiter, when the guess is wrong")
    parser.add_argument("--encoding", help="encoding, when the guess is wrong, for example cp1254")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    args.key = [k for text in args.key or () for k in text.split(",")]
    args.delimiter = "\t" if args.delimiter in ("\\t", "tab") else args.delimiter
    report = apei_report.Report("table-check", "table")
    files = []
    for path in args.path:
        if Path(path).is_dir():
            files += [(n, Path(path) / n) for n in apei_report.walk(path, args.exclude) if suffix(n) in TABLES]
        elif Path(path).is_file():
            files.append((path, Path(path)))
        else:
            report.skip(path, "no such file or folder")
    if len(files) > 1 and (args.key or args.ref or args.baseline):
        parser.error("--key, --ref, and --baseline need one file")
    for name, path in files:
        if suffix(path) in (".xlsx", ".xls", ".parquet", ".ods"):
            report.skip(name, "not a text table; export it as CSV first")
            continue
        check = Check(report, name, path, args)
        try:
            check.run()
            for text in args.ref or ():
                check.check_reference(text)
            if args.baseline:
                old = Check(apei_report.Report("old"), args.baseline, Path(args.baseline), argparse.Namespace(delimiter=None, encoding=None, key=[]))
                old.read()
                check.compare(old)
        except (TableError, OSError, EOFError, LookupError) as error:
            report.skip(name, str(error))
    if not files and not report.skipped:
        report.note("No CSV, TSV, or JSONL file found.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
