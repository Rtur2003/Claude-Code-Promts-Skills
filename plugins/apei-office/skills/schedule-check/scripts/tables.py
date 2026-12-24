"""Reads a list from CSV, TSV, a Markdown table, or .xlsx, and turns text into exact numbers and dates.

"1.234" can be one thousand or one and a bit, and 03/04 can be March or April. The style is therefore decided
for a whole column from the values that allow only one reading. Without such a value the column is reported
as ambiguous and nothing is guessed.
Edit shared/tables.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.
"""

import csv
import datetime
import io
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ooxml import OfficeError
from sheets import OTHER_FORMATS, exact_number, find_sheet, format_kind, read_workbook, serial_date

MONTHS = {name: number for number, names in enumerate((
    "january jan ocak oca", "february feb şubat şub subat", "march mar mart", "april apr nisan nis", "may mayıs mayis", "june jun haziran haz",
    "july jul temmuz tem", "august aug ağustos ağu agustos", "september sep sept eylül eyl eylul", "october oct ekim eki", "november nov kasım kas kasim",
    "december dec aralık ara aralik"), 1) for name in names.split()}


class TableError(ValueError):
    pass


class Table:
    """`rows` is [(line or row number, [value, ...])]; a value is text, a Decimal, or a date."""

    def __init__(self, header, rows, header_line, mark=""):
        self.header, self.rows, self.header_line = header, rows, header_line
        self.mark = mark  # the separator of a CSV file, "" for other formats
        self.decimal = ""  # the decimal mark of its amounts, set by whoever reads them

    def column(self, index):
        return [(line, row[index] if index < len(row) else "") for line, row in self.rows]


def fold(text):
    """Lower case without accents, for comparing headers: 'TUTAR ' and 'Tutar', 'KDV ORANI' and 'KDV Oranı'."""
    text = unicodedata.normalize("NFKD", str(text).replace("İ", "i").replace("I", "i").replace("ı", "i").casefold())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).replace("_", " ").split())


def decode(data):
    for mark, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            return data.decode(encoding, "replace"), ""
    try:
        return data.decode("utf-8"), ""
    except UnicodeDecodeError:
        return data.decode("cp1254", "replace"), "not UTF-8, read as Windows text; check names with special letters"


def delimiter_of(text):
    """The separator that splits the first lines into the same number of columns."""
    lines, best = [line for line in text.splitlines()[:60] if line.strip()], (0, ",")
    for mark in (";", "\t", ",", "|"):
        try:
            widths = [len(row) for row in csv.reader(lines, delimiter=mark)]
        except csv.Error:
            continue
        usual = max(set(widths), key=widths.count) if widths else 0
        if usual > 1:
            best = max(best, (widths.count(usual) * (1 + min(usual, 8) / 100), mark), key=lambda b: b[0])
    return best[1]


def raw_rows(path, sheet=None, notes=None, info=None):
    """[(line number, [values])] of the file, without knowing which row is the header. The dict `info`
    receives the separator of a CSV file as "mark"."""
    path = Path(path)
    ending = path.suffix.lower()
    if ending in OTHER_FORMATS or ending in (".xlsx", ".xlsm"):
        try:
            book = read_workbook(path)
            chosen = find_sheet(book, sheet)
        except OfficeError as error:
            raise TableError(str(error)) from None
        rows, width = {}, max((c for _, c in chosen.cells), default=0)
        for (row, column), cell in chosen.cells.items():
            value = "" if cell.value is None else cell.value
            if cell.kind == "n":
                kind = format_kind(book.format_of(cell))
                try:
                    value = exact_number(cell.raw)
                except InvalidOperation:
                    value = cell.raw
                if kind == "date" and cell.value >= 1:
                    value = serial_date(cell.value, book.date1904) or value
            elif cell.kind in "bed":
                value = str(cell.value)
                if cell.kind == "d":
                    value = read_date(value[:10], "") or value
            elif cell.kind == "z" and cell.formula is not None:
                raise TableError(f"the formula in row {row} has no stored result; open the file in a spreadsheet program, save it, and run again")
            rows.setdefault(row, [""] * width)[column - 1] = value.strip() if isinstance(value, str) else value
        if notes is not None and (chosen.hidden_rows & set(rows)):
            notes.append(f"{path.name}: {len(chosen.hidden_rows & set(rows))} hidden or filtered rows are included.")
        return sorted(rows.items())
    try:
        data = path.read_bytes()
    except OSError as error:
        raise TableError(f"cannot be opened ({error.strerror or 'error'})") from None
    if len(data) > 200_000_000:
        raise TableError("is larger than 200 MB")
    text, warning = decode(data)
    if "\0" in text[:4000]:
        raise TableError("is not a text file")
    if warning and notes is not None:
        notes.append(f"{path.name}: {warning}.")
    if ending in (".md", ".markdown"):
        rows = []
        for number, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("|"):
                cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                    rows.append((number, cells))
            elif rows:
                break
        if not rows:
            raise TableError("has no table")
        return rows
    mark = "\t" if ending == ".tsv" else delimiter_of(text)
    if info is not None:
        info["mark"] = mark
    csv.field_size_limit(10_000_000)
    reader, rows, start = csv.reader(io.StringIO(text, newline=""), delimiter=mark), [], 1
    try:
        for row in reader:
            if any(cell.strip() for cell in row):
                rows.append((start, [cell.strip() for cell in row]))
            start = reader.line_num + 1
    except csv.Error as error:
        raise TableError(f"is not a readable CSV file ({error})") from None
    return rows


def read_table(path, known, sheet=None, notes=None, named=()):
    """A Table. `known` holds folded header names, `named` the ones the user gave: exports often start with a few
    lines about the account, so the header is the first row that contains them."""
    info = {}
    rows = raw_rows(path, sheet, notes, info)
    if not rows:
        raise TableError("is empty")
    wanted, best = {fold(n) for n in named if n}, None
    for index, (_, row) in enumerate(rows[:40]):
        names = {fold(v) for v in row if isinstance(v, str) and v}
        if wanted and wanted <= names:
            best = index
            break
        score = len(names & known)
        if not wanted and score >= 2 and best is None:
            best = index
    if best is None:
        best = next((i for i, (_, row) in enumerate(rows[:40]) if sum(isinstance(v, str) and bool(v) for v in row) >= 2), 0)
    line, header = rows[best]
    return Table([str(v) for v in header], rows[best + 1:], line, info.get("mark", ""))


def find_column(table, aliases, name=None):
    """Index of the column the user named (header, letter position as #3), or of the first alias; None if absent."""
    folded = [fold(h) for h in table.header]
    if name:
        if re.fullmatch(r"#\d+", name) and 0 < int(name[1:]) <= len(folded):
            return int(name[1:]) - 1
        if fold(name) in folded:
            return folded.index(fold(name))
        raise TableError(f"has no column '{name}'; it has: {', '.join(h for h in table.header if h)}")
    for alias in aliases:
        if alias in folded:
            return folded.index(alias)
    for alias in aliases:
        for index, header in enumerate(folded):
            if len(alias) > 3 and re.match(re.escape(alias) + r"\b[\s(\[]", header + " "):
                return index
    return None


# --- numbers -----------------------------------------------------------------------------------------------

UNITS = re.compile(r"(?i)(?:\b(?:usd|eur|gbp|try|tl|chf|jpy|cad|aud|inr|sek|nok|dkk|pln)\b|[€$£₺¥₹])")


def readings(text):
    """{'.': Decimal, ',': Decimal}: what the text means with a decimal point and with a decimal comma."""
    if len(text) > 200:  # no number
        return {}
    text = unicodedata.normalize("NFKC", text).replace("\u2212", "-").replace("\u2013", "-").strip()
    text = UNITS.sub("", text).strip()
    negative = False
    if re.fullmatch(r"\(.*\)", text):
        text, negative = text[1:-1].strip(), True
    side = re.search(r"(?i)\s*(cr|dr)\.?$", text)
    if side:
        text, negative = text[:side.start()], side[1].lower() == "dr"
    if text.endswith("-"):
        text, negative = text[:-1].strip(), True
    if text[:1] in "+-" and text:
        negative, text = negative != (text[0] == "-"), text[1:].strip()
    text = re.sub(r"(?<=\d)['\u2019 ](?=\d{3}(?!\d))", "", text)
    found = {}
    for mark, group in ((".", ","), (",", ".")):
        m, g = re.escape(mark), re.escape(group)
        if re.fullmatch(rf"(?:\d+|\d{{1,3}}(?:{g}\d{{3}})+|\d{{1,2}}(?:{g}\d{{2}})+{g}\d{{3}})?(?:{m}\d*)?", text) and re.search(r"\d", text):
            number = Decimal(text.replace(group, "").replace(mark, ".").rstrip(".") or "0")
            found[mark] = -number if negative else number
    return found


def typed_number(text, forced=None):
    """One number that somebody typed, such as an option on the command line. ValueError when it has none or two readings."""
    options = readings(text)
    if forced:
        options = {forced: options[forced]} if forced in options else {}
    elif re.match(r"\s*[-+]?0\.", text) and "." in options:  # 0.125 is no thousand
        options = {".": options["."]}
    if not options:
        raise ValueError(f"'{text}' is not a number")
    if len(set(options.values())) > 1:
        raise ValueError(f"'{text}' can mean {options['.'].normalize():f} or {options[','].normalize():f}; write it without a thousands mark")
    return next(iter(options.values()))


def read_numbers(values, forced=None):
    """([(line, Decimal or None)], problems, style). Text without digits is a problem; empty cells give None.
    problems: [(line, text, reason)]. style None means the whole column is ambiguous."""
    points, commas, unclear, parsed, problems = [], [], [], [], []
    for line, value in values:
        if isinstance(value, Decimal) or value == "" or value is None:
            parsed.append((line, value or None if value != 0 else value, ""))
            continue
        options = readings(value) if isinstance(value, str) else {}
        if not options:
            problems.append((line, str(value), "is not a number"))
        parsed.append((line, options or None, value))
        if len(options) == 1:
            (points if "." in options else commas).append((line, value))
        elif options and options["."] != options[","]:
            unclear.append((line, value))
    style = forced
    if not style:
        if points and commas:
            line, value = min(points, commas, key=len)[0]
            return [], problems + [(line, value, "uses another decimal mark than the rest of its column")], None
        if not points and not commas and unclear:
            line, value = unclear[0]
            return [], problems + [(line, value, "can mean two different numbers, and nothing else in the column decides it")], None
        style = "," if commas else "."
    places = {len(re.sub(r"[^\d.,]", "", v).split(style)[-1]) for _, v in (points if style == "." else commas) if style in v}
    result, doubtful = [], {line for line, value in unclear if style in value}
    for line, value, text in parsed:
        if isinstance(value, dict):
            if style not in value:
                problems.append((line, text, "does not fit the decimal mark of its column"))
                value = None
            elif line in doubtful and places and places <= {1, 2} and not forced:
                problems.append((line, text, "has three digits after the decimal mark while the column has two; it may be a thousand"))
                value = None
            else:
                value = exact_number(value[style])  # 1079.3400000000001 is a program's 1079.34
        result.append((line, value))
    return result, problems, style


# --- dates -------------------------------------------------------------------------------------------------

WEEKDAY = re.compile(r"(?i)^(?:mon|tue|wed|thu|fri|sat|sun|paz|pts|sal|\u00e7ar|per|cum|cts)[^\W\d]*\.?,?\s+(?=\d)")


def make_date(year, month, day):
    try:
        return datetime.date(year + (2000 if year < 70 else 1900) if year < 100 else year, month, day)
    except ValueError:
        return None


def read_date(text, order):
    """A date from one text; `order` is 'dmy', 'mdy', or '' (then only forms with a single reading count)."""
    text = re.sub(r"[T ]\d{1,2}:\d{2}.*$", "", str(text).strip())
    match = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text) or re.fullmatch(r"((?:19|20)\d\d)(\d\d)(\d\d)", text)
    if match:
        return make_date(int(match[1]), int(match[2]), int(match[3]))
    match = re.fullmatch(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{2}|\d{4})", text)
    if match:
        order = order or ("dmy" if match[2] == "." or match[1] == match[3] else "")
        day, month = (match[1], match[3]) if order == "dmy" else (match[3], match[1])
        return make_date(int(match[4]), int(month), int(day)) if order else None
    match = re.fullmatch(r"(\d{1,2})[\s.-]+([^\W\d]+)\.?[\s,.-]+(\d{2}|\d{4})", text)
    if match and match[2].lower() in MONTHS:
        return make_date(int(match[3]), MONTHS[match[2].lower()], int(match[1]))
    match = re.fullmatch(r"([^\W\d]+)\.?\s+(\d{1,2}),?\s+(\d{4})", text)
    if match and match[1].lower() in MONTHS:
        return make_date(int(match[3]), MONTHS[match[1].lower()], int(match[2]))
    return None


def read_dates(values, forced=None):
    """([(line, date or None)], problems, order). order None means day and month cannot be told apart."""
    order, unclear, first, second = forced or "", None, 0, 0
    values = [(line, WEEKDAY.sub("", value.strip()) if isinstance(value, str) else value) for line, value in values]
    if not forced:
        for line, value in values:
            match = re.match(r"(\d{1,2})([-/])(\d{1,2})\2\d{2,4}\b", value) if isinstance(value, str) else None
            if match:
                one, two = int(match[1]), int(match[3])
                if one > 12 and two > 12:
                    continue  # 99-99-2026 is no date and decides nothing
                first, second = first + (one > 12), second + (two > 12)
                if one != two and one <= 12 and two <= 12:
                    unclear = unclear or (line, value)
        if first and second:
            line, value = next((n, v) for n, v in values if isinstance(v, str) and (m := re.match(r"(\d{1,2})[-/](\d{1,2})[-/]", v)) and int(m[1 if first < second else 2]) > 12 >= int(m[2 if first < second else 1]))
            return [], [(line, value, "puts day and month in another order than the rest of its column")], None
        if unclear and not first and not second:
            return [], [(*unclear, "can be day/month or month/day, and nothing else in the column decides it")], None
        order = "dmy" if first else "mdy" if second else ""
    result, problems = [], []
    for line, value in values:
        if isinstance(value, datetime.date) or value in ("", None):
            result.append((line, value or None))
            continue
        day = read_date(value, order if forced or not re.match(r"\d{1,2}\.\d", str(value)) else "dmy") if isinstance(value, str) else None
        if day is None:
            problems.append((line, str(value), "is not a date"))
        result.append((line, day))
    return result, problems, order
