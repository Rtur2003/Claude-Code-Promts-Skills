"""Reads .xlsx and .xlsm workbooks: values, formulas, number formats, hidden parts, tables, names, links.

Nothing is calculated and nothing is changed.
Edit shared/sheets.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.
"""

import datetime
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ooxml import OfficeError, Package, attributes, local

MAX_CELLS = 3_000_000
OTHER_FORMATS = {".xls": "the old binary format", ".xlsb": "the binary format", ".ods": "OpenDocument", ".numbers": "Apple Numbers"}
BUILTIN = {9: "0%", 10: "0.00%", 14: "m/d/yyyy", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM",
           20: "h:mm", 21: "h:mm:ss", 22: "m/d/yyyy h:mm", 45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0", 49: "@"}
CURRENCY = re.compile(r"\[\$([^\]-]+)(?:-[^\]]*)?\]|([€£¥₺₽₹$])|\"\s*(TL|TRY|EUR|USD|GBP|CHF)\s*\"")


class Cell:
    """kind: n number, s text, b true/false, e error, z empty. `raw` is the text in the file."""
    __slots__ = ("kind", "value", "raw", "formula", "master", "style", "member", "computed")

    def __init__(self, kind="z", value=None, raw="", style=0):
        self.kind, self.value, self.raw, self.style = kind, value, raw, style
        self.formula = self.master = self.member = None
        self.computed = False  # set by a check that calculated the value itself, because the file holds none


class Table:
    def __init__(self, name, area, columns, formulas, headers, totals):
        self.name, self.area, self.columns, self.formulas = name, area, columns, formulas
        self.first, self.last = area[0] + headers, area[2] - totals


class Sheet:
    def __init__(self, name, state):
        self.name, self.state = name, state
        self.cells = {}
        self.hidden_rows, self.hidden_columns, self.merges = set(), [], []
        self.filtered, self.tables, self.comments = False, [], {}
        self.is_chart = False

    def column_hidden(self, column):
        return any(first <= column <= last for first, last in self.hidden_columns)


class Workbook:
    def __init__(self):
        self.sheets, self.names, self.links = [], [], []
        self.formats, self.date1904, self.iterate, self.manual, self.macros = [], False, False, False, False
        self.recalculate = False  # the writing program asks for a calculation when the file is opened

    def format_of(self, cell):
        return self.formats[cell.style] if cell.style < len(self.formats) else ""


def column_number(letters):
    number = 0
    for letter in letters.upper():
        number = number * 26 + ord(letter) - 64
    return number


def column_letters(number):
    text = ""
    while number:
        number, rest = divmod(number - 1, 26)
        text = chr(65 + rest) + text
    return text


def address(row, column):
    return f"{column_letters(column)}{row}"


def parse_area(text):
    """'B2:C5' as (2, 2, 5, 3), or None."""
    match = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?", text.strip())
    if not match:
        return None
    left, top = column_number(match[1]), int(match[2])
    right, bottom = (column_number(match[3]), int(match[4])) if match[3] else (left, top)
    return min(top, bottom), min(left, right), max(top, bottom), max(left, right)


def format_kind(code):
    """'percent', 'date', a currency sign, 'text', or '' for a plain number."""
    first = code.split(";")[0]
    found = CURRENCY.search(first)
    if found:
        return (found[1] or found[2] or found[3]).strip()
    bare = re.sub(r'"[^"]*"|\\.|_.|\*.|\[[^\]]*\]', "", first)
    if "%" in bare:
        return "percent"
    if bare == "@":
        return "text"
    return "date" if re.search(r"[ymdhs]", bare, re.I) and "general" not in bare.lower() else ""


def exact_number(raw):
    """The number a spreadsheet shows: Excel keeps 15 significant digits, the file may hold 17."""
    number = Decimal(raw)
    if number and len(number.as_tuple().digits) > 15:
        number = number.quantize(Decimal(1).scaleb(number.adjusted() - 14))
    return number


def serial_date(number, date1904=False):
    """The day a serial number stands for. Serial 60 is 29 February 1900, a day that never was."""
    days = int(number)
    if date1904:
        start = datetime.date(1904, 1, 1)
    else:
        start = datetime.date(1899, 12, 31 if days < 60 else 30)
    return start + datetime.timedelta(days=days) if 0 < days < 2_900_000 else None


def rich_text(element):
    """Text of a shared or inline string, without the phonetic hints of Japanese files."""
    parts = []
    for child in element:
        name = local(child.tag)
        if name == "t":
            parts.append(child.text or "")
        elif name == "r":
            parts += [part.text or "" for part in child if local(part.tag) == "t"]
    return re.sub(r"_x000D_", "\n", "".join(parts))


def read_strings(package, part):
    result = []
    if part in package:
        depth = 0
        for event, element in package.stream(part):
            if local(element.tag) == "si":
                depth += 1 if event == "start" else -1
                if event == "end" and not depth:
                    result.append(rich_text(element))
                    element.clear()
    return result


def read_rich(package):
    """{vm number: (structure, fallback text)} for cells whose value is no plain number or text: a stock or
    place data type, a picture, a formatted number. The cell itself holds #VALUE!, for programs that do not
    know the type; only the structure "_error" is a real error. A part that cannot be read gives {}."""
    names = "xl/metadata.xml", "xl/richData/rdrichvalue.xml", "xl/richData/rdrichvaluestructure.xml"
    if any(name not in package for name in names):
        return {}
    kinds = [attributes(item).get("t", "") for item in package.tree(names[2]) if local(item.tag) == "s"]
    values, books, cells, where = [], [], [], []
    for event, element in package.stream(names[1]):
        if event == "end" and local(element.tag) == "rv":
            number = element.get("s", "")
            fallback = next((child.text or "" for child in element if local(child.tag) == "fb"), "")
            values.append((kinds[int(number)] if number.isdigit() and int(number) < len(kinds) else "", fallback))
            element.clear()
    for event, element in package.stream(names[0]):
        name = local(element.tag)
        if event == "start" and name in ("futureMetadata", "valueMetadata"):
            where = [name, element.get("name", "")]
        elif event == "end" and name == "rvb" and where[:1] == ["futureMetadata"]:
            books.append(int(element.get("i", 0)))
        elif event == "end" and name == "rc" and where[:1] == ["valueMetadata"]:
            cells.append(int(element.get("v", 0)))
        elif event == "end" and name == "bk":
            element.clear()
    return {number: values[books[v]] for number, v in enumerate(cells, 1) if v < len(books) and books[v] < len(values)}


def read_formats(package, part):
    root = package.tree(part) if part else None
    custom, result = {}, []
    for section in root if root is not None else ():
        if local(section.tag) == "numFmts":
            for item in section:
                data = attributes(item)
                custom[data.get("numFmtId")] = data.get("formatCode", "")
        elif local(section.tag) == "cellXfs":
            for item in section:
                number = attributes(item).get("numFmtId", "0")
                result.append(custom.get(number, BUILTIN.get(int(number) if number.isdigit() else 0, "")))
    return result


def read_table(package, part):
    root = package.tree(part)
    if root is None:
        return None
    data = attributes(root)
    area, columns, formulas = parse_area(data.get("ref", "")), [], {}
    for section in root:
        if local(section.tag) != "tableColumns":
            continue
        for item in section:
            name = re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), attributes(item).get("name", ""))
            columns.append(name.lower())
            for child in item:
                if local(child.tag) == "calculatedColumnFormula" and child.text and attributes(child).get("array") not in ("1", "true"):
                    formulas[name.lower()] = child.text
    name = data.get("displayName") or data.get("name", "")
    if not area or not name:
        return None
    return Table(name.lower(), area, columns, formulas, int(data.get("headerRowCount", 1)), int(data.get("totalsRowCount", 0)))


def read_cells(package, part, sheet, strings, budget, rich):
    arrays, masters, row_number, column = [], {}, 0, 0
    for event, element in package.stream(part):
        name = local(element.tag)
        if event == "start":
            if name == "row":
                given = element.get("r")
                row_number, column = int(given) if given else row_number + 1, 0
                if element.get("hidden") in ("1", "true"):
                    sheet.hidden_rows.add(row_number)
            continue
        if name == "c":
            place = parse_area(element.get("r", ""))
            row, column = (place[0], place[1]) if place else (row_number, column + 1)
            read_cell(element, row, column, sheet, strings, arrays, masters, rich)
            element.clear()
            budget[0] -= 1
            if budget[0] < 0:
                raise OfficeError(f"has more than {MAX_CELLS:,} cells")
        elif name == "row":
            element.clear()
        elif name == "col" and element.get("hidden") in ("1", "true"):
            sheet.hidden_columns.append((int(element.get("min", 0)), int(element.get("max", 0))))
        elif name == "mergeCell":
            area = parse_area(element.get("ref", ""))
            if area:
                sheet.merges.append(area)
        elif name == "filterColumn":
            sheet.filtered = True
    for area, owner in arrays:
        if (area[2] - area[0] + 1) * (area[3] - area[1] + 1) > 200_000:
            continue
        for row in range(area[0], area[2] + 1):
            for col in range(area[1], area[3] + 1):
                cell = sheet.cells.get((row, col))
                if cell is not None and (row, col) != owner and cell.formula is None:
                    cell.member = owner


def read_cell(element, row, column, sheet, strings, arrays, masters, rich):
    kind, style = element.get("t", "n"), int(element.get("s", 0) or 0)
    raw, inline, formula, data = None, None, None, {}
    for child in element:
        name = local(child.tag)
        if name == "v":
            raw = child.text or ""
        elif name == "is":
            inline = rich_text(child)
        elif name == "f":
            formula, data = child.text or "", child.attrib
    cell = Cell(style=style)
    if inline is not None:
        cell.kind, cell.value, cell.raw = "s", inline, inline
    elif raw is not None and (raw != "" or kind == "str"):
        cell.raw = raw
        if kind == "s":
            index = int(raw) if raw.isdigit() else -1
            cell.kind, cell.value = "s", strings[index] if 0 <= index < len(strings) else ""
        elif kind in ("str", "inlineStr"):
            cell.kind, cell.value = "s", raw
        elif kind == "b":
            cell.kind, cell.value = "b", raw in ("1", "true")
        elif kind == "e":
            cell.kind, cell.value = "e", raw
            structure, fallback = rich.get(int(element.get("vm", "0")) if element.get("vm", "0").isdigit() else 0, ("_error", ""))
            if structure != "_error":
                try:
                    cell.kind, cell.value, cell.raw = "n", float(fallback), fallback
                except ValueError:
                    cell.kind, cell.value, cell.raw = "d", "[data type]", ""
        elif kind == "d":
            cell.kind, cell.value = "d", raw
        else:
            try:
                cell.kind, cell.value = "n", float(raw)
            except ValueError:
                cell.kind, cell.value = "s", raw
    if formula is not None:
        mode = data.get("t", "")
        if mode == "shared" and not formula:
            cell.master = masters.get(data.get("si"))
            cell.formula = "" if cell.master else None
        else:
            cell.formula = formula
            if mode == "shared":
                masters[data.get("si")] = (row, column)
        if mode in ("array", "dataTable"):
            area = parse_area(data.get("ref", "")) or (row, column, row, column)
            arrays.append((area, (row, column)))
            cell.member = (row, column)
            if mode == "dataTable":
                cell.formula = None
    if cell.kind != "z" or cell.formula is not None:
        sheet.cells[row, column] = cell


def read_comments(package, part, sheet):
    root = package.tree(part)
    for item in root.iter() if root is not None else ():
        if local(item.tag) in ("comment", "threadedComment"):
            place = parse_area(item.get("ref", ""))
            if place:
                text = "".join(t.text or "" for t in item.iter() if local(t.tag) in ("t", "text"))
                sheet.comments[place[0], place[1]] = sheet.comments.get((place[0], place[1]), "") + " " + text


def read_workbook(path):
    """A Workbook, or OfficeError with the reason."""
    ending = Path(path).suffix.lower()
    if ending in OTHER_FORMATS:
        raise OfficeError(f"{OTHER_FORMATS[ending]} is not readable here; save it as .xlsx and run again")
    book = Workbook()
    with Package(path) as package:
        main = package.main_part("xl/workbook.xml")
        root, relations = package.tree(main), package.relations(main)
        if root is None or local(root.tag) != "workbook":
            raise OfficeError("not a workbook")
        parts = {kind: target for kind, target, external in relations.values() if not external}
        book.macros = "vbaProject" in parts
        rich = read_rich(package)
        strings = read_strings(package, parts.get("sharedStrings", "?"))
        book.formats = read_formats(package, parts.get("styles"))
        budget, entries = [MAX_CELLS], []
        for section in root:
            name, data = local(section.tag), attributes(section)
            if name == "workbookPr":
                book.date1904 = data.get("date1904") in ("1", "true")
            elif name == "calcPr":
                book.iterate, book.manual = data.get("iterate") in ("1", "true"), data.get("calcMode") == "manual"
                book.recalculate = data.get("fullCalcOnLoad") in ("1", "true")
            elif name == "sheets":
                entries = [attributes(item) for item in section]
            elif name == "definedNames":
                for item in section:
                    info = attributes(item)
                    scope = info.get("localSheetId", "")
                    book.names.append((info.get("name", ""), int(scope) if scope.isdigit() else None, item.text or "", info.get("hidden") in ("1", "true")))
        for entry in entries:
            sheet = Sheet(entry.get("name", ""), entry.get("state", "visible"))
            book.sheets.append(sheet)
            kind, target, external = relations.get(entry.get("id", ""), ("", "", True))
            if kind != "worksheet" or external or target not in package:
                sheet.is_chart = True
                continue
            read_cells(package, target, sheet, strings, budget, rich)
            for kind, part, external in package.relations(target).values():
                if external or part not in package:
                    continue
                if kind == "table":
                    table = read_table(package, part)
                    if table:
                        sheet.tables.append(table)
                elif kind in ("comments", "threadedComment"):
                    read_comments(package, part, sheet)
        for kind, target, external in relations.values():
            if kind == "externalLink" and not external and target in package:
                places = [t for k, t, e in package.relations(target).values() if e]
                book.links.append(re.split(r"[\\/]", places[0].replace("%20", " "))[-1] if places else "?")
    return book


def find_sheet(book, name=None):
    """The named sheet, or the only visible one with content; OfficeError when that is not clear."""
    if name:
        for sheet in book.sheets:
            if sheet.name.casefold() == name.casefold():
                return sheet
        raise OfficeError(f"has no sheet '{name}'; it has: {', '.join(s.name for s in book.sheets)}")
    filled = [s for s in book.sheets if s.cells and s.state == "visible"]
    if len(filled) != 1:
        raise OfficeError("has several sheets; name the one to read: " + ", ".join(s.name for s in filled) if filled else "has no visible sheet with content")
    return filled[0]


def sheet_rows(book, sheet):
    """[(row number, [text, ...])]: numbers as exact text, dates as YYYY-MM-DD, errors as they are."""
    rows, width = {}, max((c for _, c in sheet.cells), default=0)
    for (row, column), cell in sheet.cells.items():
        text = "" if cell.value is None else str(cell.value)
        if cell.kind == "n":
            day = serial_date(cell.value, book.date1904) if format_kind(book.format_of(cell)) == "date" and cell.value >= 1 else None
            try:
                text = day.isoformat() if day else format(exact_number(cell.raw), "f")
            except InvalidOperation:
                text = cell.raw
        rows.setdefault(row, [""] * width)[column - 1] = text
    return sorted(rows.items())
