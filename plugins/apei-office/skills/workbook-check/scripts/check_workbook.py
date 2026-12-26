#!/usr/bin/env python3
"""Finds the mistakes in a spreadsheet that its numbers do not show.

    check_workbook.py budget.xlsx                 one workbook (.xlsx or .xlsm)
    check_workbook.py reports/                    every workbook in a folder
    check_workbook.py budget.xlsx --sheet Costs   only findings on this sheet
    check_workbook.py budget.xlsx --all           do not shorten long lists
    check_workbook.py --demo                      a made-up budget with typical mistakes

Typed numbers over formulas, formulas that break the pattern of their row or column, totals that stop short
or count twice, numbers stored as text, errors, circular references, old results, hidden and linked data.
The file is only read. Macros are never run and links are never opened.
Exit codes: 0 = nothing that must be fixed, 1 = at least one HIGH finding, 2 = something was not checked.
"""

import argparse
import re
import sys
import tempfile
from bisect import bisect_left, insort
from collections import Counter, defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
from cell_rules import SLIP, Results, added_again, edge_or_short_run, numbers_in, shorter_than_siblings, sliding_ranges, slip_of
from demo_workbook import write_demo
from formulas import Calculator, Form, Forms, Unsupported
from ooxml import OfficeError
from sheets import OTHER_FORMATS, address, column_letters, format_kind, parse_area, read_workbook

TOTALS = {"SUM", "AVERAGE", "COUNT", "MIN", "MAX", "PRODUCT", "SUBTOTAL", "AGGREGATE", "STDEV", "MEDIAN", "COUNTA"}
STOPS_SHORT = {"SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "STDEV", "SUBTOTAL"}
VOLATILE = {"NOW", "TODAY", "RAND", "RANDBETWEEN", "RANDARRAY", "OFFSET", "INDIRECT", "INFO"}
BRANCHES = {"IF", "IFS", "CHOOSE", "SWITCH", "IFERROR", "IFNA", "INDEX", "LOOKUP", "VLOOKUP", "HLOOKUP", "XLOOKUP"}
PLAIN_NUMBERS = {0, 1, 2, 3, 4, 5, 7, 10, 12, 24, 28, 29, 30, 31, 52, 60, 90, 100, 360, 365, 365.25, 366, 1000, 3600, 8760, 10000, 100000, 1000000, 1e9, 0.5, 0.25, 0.1, 0.01, 0.001}
TEXT_NUMBER = re.compile(r"[\s\u00a0]*[-+(]?[€$£₺]?\s?(?:\d{1,3}(?:[,.' \u00a0]\d{3})+|\d+)(?:[.,]\d+)?\s?[%€$£₺)]?[\s\u00a0]*")
LIMIT_PER_RULE = 8


class Checker:
    def __init__(self, report, path, book, only=None, show_all=False):
        self.report, self.path, self.book, self.only, self.show_all = report, path, book, only, show_all
        self.sheets = {s.name.lower(): s for s in book.sheets}
        self.known, self.forms = Forms(), {}
        self.pending, self.sums, self.counts = defaultdict(list), {}, {}
        self.tables = {t.name: (s, t) for s in book.sheets for t in s.tables}
        self.names = {}
        for sheet in book.sheets:
            forms = self.forms[sheet.name.lower()] = {}
            for (row, column), cell in sheet.cells.items():
                if cell.formula is None:
                    continue
                if cell.master and cell.master in forms:
                    forms[row, column] = forms[cell.master]
                elif cell.formula:
                    forms[row, column] = self.known.get(cell.formula, row, column)
        for name, scope, text, _ in book.names:
            if text and not name.startswith("_xlnm"):
                self.names[name.upper()] = Form(self.known.get(text, 1, 1).tokens)
        self.columns = {name: self.lines(sheet, 1) for name, sheet in self.sheets.items()}
        self.results = Results(self)
        self.calculator = Calculator(self.lookup)

    # --- helpers -------------------------------------------------------------------------------------

    def lines(self, sheet, axis):
        """{column: [rows with content]} for axis 1, {row: [columns]} for axis 0."""
        found = defaultdict(list)
        for place, cell in sheet.cells.items():
            if cell.kind != "z" or cell.formula is not None:
                found[place[axis]].append(place[1 - axis])
        for line in found.values():
            line.sort()
        return found

    def lookup(self, name, row, column):
        sheet = self.sheets.get(name.lower())
        if sheet is None or sheet.is_chart:
            raise Unsupported
        return sheet.cells.get((row, column))

    def place(self, sheet, row=None, column=None, last=None):
        name = sheet.name if re.fullmatch(r"[^\W\d][\w.]*", sheet.name) else "'" + sheet.name.replace("'", "''") + "'"
        spot = f"!{address(row, column)}" if row else ""
        if last and last != (row, column):
            spot += ":" + address(*last)
        return f"{self.path}#{name}{spot}"

    def add(self, severity, rule, sheet, place, message, evidence="", last=None):
        if self.only and (sheet is None or sheet.name.casefold() != self.only.casefold()):
            return
        path = self.place(sheet, *(place or ()), last=last) if sheet else self.path
        comment = sheet.comments.get(place, "") if sheet and place else ""
        reason = apei_report.allow_reason([comment], 1) if comment else ""
        if reason:
            self.report.allowed.append({"severity": severity, "rule": rule, "path": path, "line": 0, "message": message,
                                        "evidence": evidence, "reason": reason})
            return
        self.pending[rule, sheet.name if sheet else ""].append((severity, path, message, evidence))

    def flush(self):
        short = {item[1] for (rule, _), items in self.pending.items() if rule == "range-stops-short" for item in items if item[0] == "HIGH"}
        for (rule, _), items in self.pending.items():
            if rule == "broken-pattern":  # a total that is too short is one mistake, not two
                items[:] = [item for item in items if item[1] not in short]
        same = {}  # sheets made from one template carry the same mistake in the same cell
        for (rule, sheet), items in self.pending.items():
            for item in list(items):
                spot = item[1].rsplit("!", 1)
                if len(spot) == 2 and not self.show_all:
                    first = same.setdefault((rule, item[0], spot[1], item[2]), (item, []))
                    if first[0] is not item:
                        first[1].append(sheet)
                        items.remove(item)
        others = {id(item): sheets for item, sheets in same.values() if sheets}
        for (rule, _), items in self.pending.items():
            items.sort(key=lambda i: apei_report.SEVERITIES.index(i[0]))
            shown = items if self.show_all else items[:LIMIT_PER_RULE]
            for item in shown:
                severity, path, message, evidence = item
                if id(item) in others:
                    sheets = others[id(item)]
                    message += f" The same cell on {len(sheets)} more sheet{'s' if len(sheets) > 1 else ''}: {', '.join(sheets[:5])}{' ...' if len(sheets) > 5 else ''}."
                self.report.add(severity, rule, path, 0, message, evidence)
            rest = items[len(shown):]
            if rest:
                cells = ", ".join(i[1].rsplit("!", 1)[-1] for i in rest[:12]) + (" ..." if len(rest) > 12 else "")
                self.report.add(rest[0][0], rule, rest[0][1].rsplit("!", 1)[0], 0, f"{len(rest)} more of the same kind on this sheet: {cells}. `--all` lists them.")

    def number(self, value):
        return f"{value:,.10g}" if abs(value) < 1e15 else f"{value:.6g}"

    # --- one sheet -----------------------------------------------------------------------------------

    def run(self):
        self.report.checked += 1
        for name, sheet in self.sheets.items():
            if not sheet.is_chart:
                self.patterns(sheet)
                self.text_numbers(sheet)
                self.totals(sheet)
                sliding_ranges(self, sheet)
                self.errors(sheet)
                self.units(sheet)
                self.merged(sheet)
        self.old_results()
        self.circular()
        self.hidden()
        self.workbook_level()
        self.typed_rates()
        self.flush()

    def is_input(self, cell):
        return cell is not None and cell.kind == "n" and cell.formula is None and cell.member is None

    def segments(self, sheet, axis, least=4):
        """Runs of filled neighbouring cells along a column (axis 1) or a row (axis 0): [(row, column), ...]"""
        for fixed, line in (self.columns[sheet.name.lower()] if axis else self.lines(sheet, 0)).items():
            start = 0
            for index in range(1, len(line) + 1):
                if index == len(line) or line[index] != line[index - 1] + 1:
                    if index - start >= least:
                        yield [(p, fixed) if axis else (fixed, p) for p in line[start:index]]
                    start = index

    def patterns(self, sheet):
        """A number or another formula in the middle of cells that all hold the same formula."""
        forms, typed, odd, weak = self.forms[sheet.name.lower()], {}, {}, {}
        if not forms:
            return
        for axis in (1, 0):
            for cells in self.segments(sheet, axis, 3):
                groups, at = [], 0
                keys = [forms[p] if p in forms else "n" if self.is_input(sheet.cells[p]) else None for p in cells]
                while at < len(cells):
                    end = at
                    while end + 1 < len(cells) and keys[end + 1] is keys[at]:
                        end += 1
                    groups.append((keys[at], at, end))
                    at = end + 1
                edge_or_short_run(self, sheet, axis, cells, groups, weak)
                for index in range(1, len(groups) - 1):
                    key, start, end = groups[index]
                    before, after = groups[index - 1], groups[index + 1]
                    form = before[0]
                    if not isinstance(form, Form) or after[0] is not form or key is None:
                        continue
                    if not self.moves(form, axis) and (key == "n" or not form.inputs or form.functions & VOLATILE or [r.relative() for _, r in key.inputs] != [r.relative() for _, r in form.inputs]):
                        continue  # =5000+5000 or =6.4/J$1: an input written as a formula
                    left, right, size = before[2] - before[1] + 1, after[2] - after[1] + 1, end - start + 1
                    if left + right < 4 or size > max(1, (left + right) // 5):
                        continue
                    target = typed if key == "n" else odd
                    for place in cells[start:end + 1]:
                        target.setdefault(place, []).append((axis, form, left + right, key))
        for table in sheet.tables:
            for column, text in table.formulas.items():
                fixed = table.area[1] + table.columns.index(column)
                rows = range(table.first, table.last + 1)
                filled = [r for r in rows if (r, fixed) in forms]
                if len(filled) * 2 <= len(rows):
                    continue
                for row in rows:
                    if self.is_input(sheet.cells.get((row, fixed))) and (row, fixed) not in typed:
                        typed[row, fixed] = [(1, self.known.get(text, row, fixed), len(filled), "n")]
        self.report_typed(sheet, typed)
        self.report_odd(sheet, odd)
        self.report_weak(sheet, {p: hit for p, hit in weak.items() if p not in typed and p not in odd})

    def blocks(self, places):
        """Joins flagged neighbours into rectangles of one row or one column."""
        left = set(places)
        for place in sorted(places):
            if place not in left:
                continue
            for step in ((0, 1), (1, 0)):
                block = [place]
                while (block[-1][0] + step[0], block[-1][1] + step[1]) in left:
                    block.append((block[-1][0] + step[0], block[-1][1] + step[1]))
                if len(block) > 1 or step == (1, 0):
                    break
            left -= set(block)
            yield block

    def expected(self, form, sheet, place):
        try:
            value = self.calculator.result(form, sheet.name, *place)
        except (Unsupported, RecursionError, OverflowError):
            return None
        return value if isinstance(value, float) else None

    def report_typed(self, sheet, typed):
        for block in self.blocks(typed):
            first = block[0]
            axis, form, count, _ = max(typed[first], key=lambda t: t[2])
            cell = sheet.cells[first]
            expected = self.expected(form, sheet, first)
            series = self.is_series(form, axis)
            text = form.text(*first)
            line = f"{'column' if axis else 'row'}"
            if len(block) > 1:
                self.add("MEDIUM", "typed-over-formula", sheet, first,
                         f"{len(block)} cells hold typed numbers where the {count} neighbours in the same {line} calculate. "
                         "They stay as they are when the inputs change. Restore the formula, or mark them as inputs.",
                         f"{address(*first)} is {self.number(cell.value)}; its neighbours use {text}", last=block[-1])
                continue
            same = expected is not None and abs(expected - cell.value) <= 1e-6 * max(1.0, abs(expected))
            compared = "" if expected is None else f"; the formula would give {self.number(expected)}"
            if same:
                message = "The typed number equals what the formula gives today, but it will not follow when an input changes. Restore the formula."
            else:
                message = f"A typed number sits where {count} neighbours in the same {line} calculate. It will not follow the inputs. Restore the formula, or mark the cell as a deliberate override."
            unfilled = any(numbers_in(self, sheet, ref, first) is False for _, ref in form.inputs)  # nothing there to calculate from
            severity = "MEDIUM" if same or series or unfilled else "HIGH"
            self.add(severity, "typed-over-formula", sheet, first, message, f"{self.number(cell.value)} typed; the neighbours use {text}{compared}")

    @staticmethod
    def moves(form, axis):
        """Does a reference move along with the cell? If not, every neighbour gives the same result."""
        sides = [side for _, ref in form.inputs for side in ((ref.top, ref.bottom) if axis else (ref.left, ref.right))]
        return any(side is not None and not side[0] for side in sides) or any(k == "table" for k, _ in form.tokens)

    @staticmethod
    def is_series(form, axis):
        """=A1 copies another cell, =A1+1 below A1 counts on: a typed value there is often a deliberate restart."""
        refs = [v for k, v in form.tokens if k == "ref"]
        if len(refs) != 1 or not refs[0].single or refs[0].sheet is not None or any(k not in ("ref", "op", "number") or k == "op" and v not in "+-%()" for k, v in form.tokens):
            return False
        return not any(k == "number" for k, _ in form.tokens) or (refs[0].left if axis else refs[0].top) == (False, 0)

    def repeats(self, sheet, form, axis, index):
        """How often a formula stands in this column (axis 1) or row (axis 0)."""
        if sheet.name not in self.counts:
            self.counts[sheet.name] = Counter((id(f), axis, p[axis]) for p, f in self.forms[sheet.name.lower()].items() for axis in (0, 1))
        return self.counts[sheet.name][id(form), axis, index]

    def report_weak(self, sheet, weak):
        """Cells at the edge of a block, or in a row of three."""
        forms = self.forms[sheet.name.lower()]
        for place, (axis, form, count, edge, slip) in weak.items():
            steps = ((0, 1), (0, -1)) if axis else ((1, 0), (-1, 0))
            across = [(place[0] + a, place[1] + b) for a, b in steps]
            if any(p in weak and weak[p][4] == slip for p in across):
                continue  # a whole first or last line of another kind
            if edge and not slip and all(self.is_input(sheet.cells.get(p)) for p in across):
                continue  # it stands in a line of inputs
            now, expected = sheet.cells[place], self.expected(form, sheet, place)
            if now.kind != "n" or expected is None or not now.value and (edge or not expected):
                continue
            same = abs(expected - now.value) <= 1e-6 * max(1.0, abs(expected))
            line, where = "column" if axis else "row", "at the edge of" if edge else "between"
            if slip:
                if same or any(forms.get(p) is forms[place] for p in across) or self.repeats(sheet, forms[place], axis, place[axis]) > 1:
                    continue
                self.add("MEDIUM", "broken-pattern", sheet, place, f"This formula stands {where} {count} formulas in the same {line} that all follow one pattern, and it differs. {SLIP[slip]}Copy the neighbour's formula here, or note why this cell is special.",
                         f"{forms[place].text(*place)}; the neighbours use {form.text(*place)}; shows {self.number(now.value)}, the pattern would give {self.number(expected)}")
            else:
                message = f"A typed number stands {where} {count} formulas in the same {line}. " + ("It equals what their formula gives today, but it will not follow when an input changes. Restore the formula."
                          if same else "Their formula has all its inputs here too. Restore it, unless the number is an actual or agreed figure.")
                self.add("MEDIUM", "typed-over-formula", sheet, place, message, f"{self.number(now.value)} typed; the neighbours use {form.text(*place)}; the formula would give {self.number(expected)}")

    def report_odd(self, sheet, odd):
        forms = self.forms[sheet.name.lower()]
        for block in self.blocks(odd):
            first = block[0]
            axis, form, count, own = max(odd[first], key=lambda t: t[2])
            row, column = first
            steps = ((0, 1), (0, -1)) if axis else ((1, 0), (-1, 0))
            if len(block) > 1 or any(forms.get((row + a, column + b)) is own for a, b in steps):
                continue  # the neighbours across do the same: a row or column with its own meaning
            if own.functions & TOTALS and not form.functions & TOTALS:
                continue  # a subtotal between the lines
            along = [r.area(row, column)[axis] == r.area(row, column)[axis + 2] == first[axis] for f in (own, form) for _, r in f.inputs if not r.single]
            if own.functions & TOTALS and len(set(along)) == 2:
                continue  # where a row of totals meets a column of totals, one cell adds the other way
            if self.repeats(sheet, own, axis, first[axis]) > 1:
                continue  # it returns further along this line, so it is a kind of line of its own
            same_shape = own.shape == form.shape and own.functions == form.functions
            now, expected = sheet.cells[first], self.expected(form, sheet, first)
            values, today = "", ""
            if now.kind == "n" and expected is not None:
                if abs(now.value - expected) <= 1e-9 * max(1.0, abs(expected)):
                    if own.functions != form.functions:
                        continue
                    today = "Today both give the same result. "
                values = f"; shows {self.number(now.value)}, the pattern would give {self.number(expected)}"
            line = "column" if axis else "row"
            habit = self.repeats(sheet, own, 1 - axis, first[1 - axis]) > 2  # so in every block of the sheet
            operator = slip_of(own, form, first, first) == "operator"
            numbers_only = same_shape and [v.relative() for k, v in own.tokens if k == "ref"] == [v.relative() for k, v in form.tokens if k == "ref"]
            self.add("LOW" if today else "HIGH" if (same_shape and not numbers_only or operator) and values and not habit and not self.is_series(form, axis) else "MEDIUM", "broken-pattern", sheet, first,
                     f"This formula differs from the {count} neighbours in the same {line}, which all follow one pattern. "
                     + ("Only a reference or a number is different, as after a slip while copying. " if same_shape else SLIP["operator"] if operator else "")
                     + today + "Copy the neighbour's formula here, or note why this cell is special.",
                     f"{own.text(*first)}; the neighbours use {form.text(*first)}{values}")

    # --- totals --------------------------------------------------------------------------------------

    def ranges(self, sheet, single=False):
        """(place, form, function, Ref, area) for every range inside an aggregate function."""
        for place, form in self.forms[sheet.name.lower()].items():
            for function, ref in form.inputs:
                if function in STOPS_SHORT and (single or not ref.single) and not ref.external and not ref.span and ref.top and ref.left:
                    yield place, form, function, ref, ref.area(*place)

    def aggregate(self, sheet, place):
        form = self.forms[sheet.name.lower()].get(place)
        return form is not None and bool(form.functions & TOTALS)

    def totals(self, sheet):
        forms, short, doubled = self.forms[sheet.name.lower()], {}, {}
        for place, form, function, ref, area in self.ranges(sheet):
            target = self.sheets.get((ref.sheet or sheet.name).lower())
            if target is None or target.is_chart:
                continue
            top, left, bottom, right = area
            if left == right and bottom > top:
                step, ends = (1, 0), ((top, left), (bottom, left))
            elif top == bottom and right > left:
                step, ends = (0, 1), ((top, left), (top, right))
            elif top == bottom and place[1] == left and place[0] > bottom:
                step, ends = (1, 0), ((top, left), (bottom, left))
                if ref.top[0] != ref.bottom[0]:
                    continue  # the first line of a running total
            elif top == bottom and place[0] == top and place[1] > right and ref.left[0] == ref.right[0] and ref.top[0] == ref.bottom[0]:
                step, ends = (0, 1), ((top, left), (top, right))
            else:
                continue
            if target is sheet:
                gap = self.stops_short(sheet, place, form, step, ends)
                if gap:
                    short[place] = (function, area, gap, form)
            if function == "SUM" and "SUBTOTAL" not in form.functions and not (target is sheet and top <= place[0] <= bottom and left <= place[1] <= right):
                inner = self.double_count(target, area, step, ends, form)
                if inner:
                    doubled.setdefault(place, (area, inner, form, target))
        added_again(self, sheet)
        shorter_than_siblings(self, sheet, short)
        for block in self.blocks(short):
            function, area, gap, form = short[block[0]]
            cells = address(*gap[0]) + (":" + address(*gap[-1]) if len(gap) > 1 else "")
            numbers = [sheet.cells[g].value for g in gap]
            also = f" The next {len(block) - 1} cells have the same gap." if len(block) > 1 else ""
            across = area[0] == area[2]  # columns differ in kind more often than lines do
            alike = len({format_kind(self.book.format_of(sheet.cells[p])) for p in (*gap, area[2:])}) == 1
            severity = ("LOW" if across else "MEDIUM") if not any(numbers) else "MEDIUM" if function != "SUM" or ("op", "/") in form.tokens or not alike or across and len(block) > 2 else "HIGH"
            self.add(severity, "range-stops-short", sheet, block[0],
                     f"{function} leaves out {cells}, which holds numbers and lies between the range and this cell or directly at its edge. "
                     f"Extend the range, or say why those cells do not belong.{also}",
                     f"{form.text(*block[0])}; left out: {', '.join(self.number(n) for n in numbers[:4])}{' ...' if len(numbers) > 4 else ''}", last=block[-1])
        for block in self.blocks(doubled):
            area, inner, form, target = doubled[block[0]]
            also = f" The next {len(block) - 1} cells do the same." if len(block) > 1 else ""
            low, high = address(*inner[2][:2]), address(*inner[2][2:])
            crossing = "" if len(inner[1].inputs) > 1 or inner[1].inputs[0][1].area(*inner[0]) == inner[2] else f" and equals the sum of {low}:{high}"
            self.add("HIGH", "counted-twice", sheet, block[0],
                     f"This total adds the subtotal in {address(*inner[0])} and also the lines that subtotal already contains, so they count twice. "
                     f"Add the subtotals only, or use SUBTOTAL(9, ...) for all of them.{also}",
                     f"{form.text(*block[0])}; {address(*inner[0])} is {inner[1].text(*inner[0])}{crossing}", last=block[-1])

    def stops_short(self, sheet, place, form, step, ends):
        """Cells with numbers between the end of the range and the total below (or right of) it."""
        cells, forms = sheet.cells, self.forms[sheet.name.lower()]
        line = 1 if step == (1, 0) else 0
        if place[line] != ends[0][line] or place[1 - line] <= ends[1][1 - line]:
            return None
        if any(forms.get((place[0] + s * step[0], place[1] + s * step[1])) is form for s in (1, -1)):
            return None  # a moving window
        gap, spot = [], (ends[1][0] + step[0], ends[1][1] + step[1])
        while spot != place:
            cell = cells.get(spot)
            if cell is None or cell.kind != "n" or self.aggregate(sheet, spot) or len(gap) > 200:
                return None
            gap.append(spot)
            spot = (spot[0] + step[0], spot[1] + step[1])
        if not gap:
            return None
        last = cells.get(ends[1])
        if last is None or last.kind != "n":
            return None
        if (ends[1] in forms) != (gap[0] in forms):
            last_ones = [(ends[1][0] - n * step[0], ends[1][1] - n * step[1]) for n in range(ends[1][1 - line] - ends[0][1 - line] + 1)][:500]
            if len({p in forms for p in last_ones if (c := cells.get(p)) is not None and c.kind == "n"}) < 2:
                return None  # another kind of line, such as a tax line under the items
        value = lambda p: c.value if (c := cells.get(p)) is not None and c.kind == "n" else 0.0
        if value(ends[1]) and abs(sum(map(value, gap)) - value(ends[1])) <= 1e-9 * abs(value(ends[1])) and len(gap) > 1:
            return None  # "of which": the lines split up the one above them
        beyond = forms.get((place[0] + step[0], place[1] + step[1]))
        if beyond is not None and any(a[:2] == ends[0] and a[2] >= gap[-1][0] and a[3] >= gap[-1][1] for a in (r.area(place[0] + step[0], place[1] + step[1]) for _, r in beyond.inputs)):
            return None  # one total without the last line, the next one with it
        if len(gap) == 1:  # the end of a bridge: opening value plus the changes in the range
            inside = [value((r, c)) for r in range(ends[0][0], ends[1][0] + 1) for c in range(ends[0][1], ends[1][1] + 1)]
            opening = value((ends[0][0] - step[0], ends[0][1] - step[1]))
            if opening and abs(opening + sum(inside) - value(gap[0])) <= 1e-6 * abs(value(gap[0])):
                return None
        used = {r.area(*place) for _, r in form.inputs}
        return None if any(a[0] <= g[0] <= a[2] and a[1] <= g[1] <= a[3] for a in used for g in gap) else gap

    def double_count(self, target, area, step, ends, form):
        if any(k == "op" and v in "/-" for k, v in form.tokens):
            return None  # =SUM(...)/2 is a known way to undo it
        line = 1 if step == (1, 0) else 0
        subtotals = self.subtotals(target, line).get(ends[0][line], ())
        for at in range(bisect_left(subtotals, (ends[0][1 - line],)), len(subtotals)):
            position, low, high, spot = subtotals[at]
            if position > ends[1][1 - line]:
                return None
            if ends[0][1 - line] <= low and high <= ends[1][1 - line]:
                cells = [target.cells.get((spot[0], n) if line == 0 else (n, spot[1])) for n in range(low, min(high, low + 5000) + 1)]
                if any(c is not None and c.kind == "n" and c.value for c in cells):
                    return spot, self.forms[target.name.lower()][spot], (low, spot[1], high, spot[1]) if line else (spot[0], low, spot[0], high)
        return None

    def subtotals(self, sheet, line):
        """Cells that only add up a part of their own column (line 1) or row: {column: [(row, first, last, cell)]}"""
        key = sheet.name.lower(), line
        if key not in self.sums:
            along, across = self.plain_sums(sheet, line), self.plain_sums(sheet, 1 - line)
            found = self.sums[key] = defaultdict(list)
            for spot, (low, high) in along.items():
                found[spot[line]].append((spot[1 - line], low, high, spot))
            for spot, (low, high) in across.items():  # where a line of totals crosses a line of subtotals, the cell adds the other way
                lines = {along.get((spot[0], n) if line else (n, spot[1])) for n in range(low, min(high, low + 5000) + 1)
                         if (c := sheet.cells.get((spot[0], n) if line else (n, spot[1]))) is not None and c.kind == "n"}
                if len(lines) == 1 and None not in lines:
                    first, last = lines.pop()
                    if last - first < 5000 and self.adds_up(sheet, spot, [(n, spot[1]) if line else (spot[0], n) for n in range(first, last + 1)]):
                        found[spot[line]].append((spot[1 - line], first, last, spot))
            for items in found.values():
                items.sort()
        return self.sums[key]

    def plain_sums(self, sheet, line):
        """{cell: (first, last)} for =SUM(range), and =B9+C9+D9 or =SUM(B9,C9,D9) over neighbours, in the cell's own column (line 1) or row."""
        found, name = {}, sheet.name.lower()
        for spot, form in self.forms[name].items():
            refs = [v for k, v in form.tokens if k == "ref"]
            if any(r.external or r.span or r.sheet and r.sheet.lower() != name for r in refs):
                continue
            areas = [r.area(*spot) for r in refs]
            if not areas or any(not a[line] == a[line + 2] == spot[line] for a in areas):
                continue
            if form.functions == {"SUM"} and len(form.tokens) == 3 and not refs[0].single:
                found[spot] = areas[0][1 - line], areas[0][3 - line]
            elif len(refs) > 1 and all(r.single for r in refs) and "".join(v if k == "op" else k[0] for k, v in form.tokens) in ("r" + "+r" * (len(refs) - 1), "fr" + ",r" * (len(refs) - 1) + ")") and form.functions <= {"SUM"}:
                parts = sorted(a[1 - line] for a in areas)
                if parts == list(range(parts[0], parts[0] + len(parts))):
                    found[spot] = parts[0], parts[-1]
        return found

    @staticmethod
    def adds_up(sheet, spot, parts):
        values = [c.value for p in parts if (c := sheet.cells.get(p)) is not None and c.kind == "n"]
        total = sheet.cells.get(spot)
        return total is not None and total.kind == "n" and len(values) > 1 and spot not in parts and abs(sum(values) - total.value) <= 1e-9 * max(map(abs, values)) + 1e-12

    # --- cells ---------------------------------------------------------------------------------------

    def text_numbers(self, sheet):
        """Text that looks like a number: spreadsheets skip it in SUM without a word."""
        texts = defaultdict(list)
        for (row, column), cell in sheet.cells.items():
            if cell.kind == "s" and cell.formula is None and cell.member is None and TEXT_NUMBER.fullmatch(cell.value):
                texts[column].append(row)
        if not texts:
            return
        summed = defaultdict(list)
        for other in self.sheets.values():
            for place, form, function, ref, area in self.ranges(other, True) if not other.is_chart else ():
                if (ref.sheet or other.name).lower() == sheet.name.lower():
                    for column in range(area[1], min(area[3], area[1] + 200) + 1):
                        summed[column, area[0] if area[0] == area[2] else 0].append((area, other, place, function))
        known = {}
        for column, rows in texts.items():
            rows.sort()
            in_sum = [(r, hit) for r in rows for hit in [self.total_over(sheet, (r, column), [*summed.get((column, 0), ()), *summed.get((column, r), ())], known)] if hit]
            if in_sum:
                _, other, place, function = in_sum[0][1]
                harmless = function == "SUM" and all(not re.search(r"[1-9]", sheet.cells[r, column].value) for r, _ in in_sum)
                does = "adds up. The total" if function == "SUM" else f"reads with {function}. The result"
                self.add("LOW" if harmless else "HIGH", "number-as-text", sheet, (in_sum[0][0], column),
                         f"{len(in_sum)} number{'s are' if len(in_sum) > 1 else ' is'} stored as text inside a range that {self.place(other, *place).split('#', 1)[1] if other is not sheet else address(*place)} {does} silently leaves "
                         f"{'them' if len(in_sum) > 1 else 'it'} out. Convert to numbers (Data, Text to Columns, Finish).",
                         "cells: " + ", ".join(f'{address(r, column)} "{sheet.cells[r, column].value.strip()}"' for r, _ in in_sum[:10]) + (" ..." if len(in_sum) > 10 else ""))
                continue
            numbers = [r for r in self.columns[sheet.name.lower()][column] if sheet.cells[r, column].kind == "n"]
            if len(numbers) >= 3 and len(numbers) >= 3 * len(rows):
                near = [r for r in rows if all((c := sheet.cells.get((r + d, column))) is not None and (c.kind == "n" or r + d in rows) for d in (-1, 1))]
                if near:
                    self.add("MEDIUM", "number-as-text", sheet, (near[0], column),
                             f"{len(near)} cell{'s' if len(near) > 1 else ''} in a column of numbers hold{'' if len(near) > 1 else 's'} text that looks like a number. Totals, sorting, and lookups treat it as text.",
                             "cells: " + ", ".join(address(r, column) for r in near[:10]) + (" ..." if len(near) > 10 else ""))

    @staticmethod
    def total_over(sheet, spot, totals, known):
        """The first total that covers this text and also adds numbers in the same direction, or reads this cell alone."""
        for area, other, place, function in totals:
            top, left, bottom, right = area
            if not top <= spot[0] <= bottom:
                continue
            if (top, left) == (bottom, right):
                return area, other, place, function
            key = area if top == bottom else (area, spot[1])
            if key not in known:
                line = [(top, c) for c in range(left, min(right, left + 200) + 1)] if top == bottom else [(r, spot[1]) for r in range(top, min(bottom, top + 5000) + 1)]
                filled = [c for p in line if (c := sheet.cells.get(p)) is not None]
                known[key] = any(c.kind == "n" for c in filled) or len(filled) > 1 and all(c.kind == "s" and TEXT_NUMBER.fullmatch(c.value) for c in filled)
            if known[key]:
                return area, other, place, function
        return None

    def errors(self, sheet):
        forms, broken = self.forms[sheet.name.lower()], [p for p, c in sheet.cells.items() if c.kind == "e"]
        groups, spread = defaultdict(list), 0
        for place in sorted(broken):
            form = forms.get(place)
            if form is not None and not form.has_error and any(self.has_error_input(sheet, ref, place) for _, ref in form.inputs):
                spread += 1
                continue
            groups[sheet.cells[place].value].append(place)
        dead = [p for p, f in forms.items() if f.has_error and sheet.cells[p].kind != "e"]
        meaning = {"#REF!": "a formula points to a cell that was deleted", "#NAME?": "Excel does not know a name or function in the formula",
                   "#DIV/0!": "a division by zero or by an empty cell", "#N/A": "a lookup found nothing", "#VALUE!": "a formula received text where it needs a number",
                   "#NUM!": "a calculation has no valid result", "#NULL!": "two ranges in the formula do not meet"}
        for value, places in groups.items():
            more = f" {spread} more cells only pass an error on." if spread else ""
            form = forms.get(places[0])
            why = meaning.get(value, "the formula failed")
            if value == "#REF!" and form is not None and not form.has_error:
                why = "the formula asks for a row or column that its table does not have, or reads a file or range that is gone"
            self.add("MEDIUM" if value in ("#N/A", "#DIV/0!") else "HIGH", "error-value", sheet, places[0],
                     f"{value} in {len(places)} cell{'s' if len(places) > 1 else ''}: {why}.{more} Fix the source, do not hide it with IFERROR.",
                     (form.text(*places[0]) + "; " if form else "") + "cells: " + ", ".join(address(*p) for p in places[:10]) + (" ..." if len(places) > 10 else ""))
        if dead:
            self.add("HIGH", "dead-reference", sheet, dead[0],
                     f"{len(dead)} formula{'s contain' if len(dead) > 1 else ' contains'} #REF!, a reference to something that was deleted"
                     + (", although the cell shows a result" if sheet.cells[dead[0]].kind != "z" and not sheet.cells[dead[0]].computed else "") + ". Rebuild the reference.",
                     forms[dead[0]].text(*dead[0]))

    def has_error_input(self, sheet, ref, place):
        target = self.sheets.get((ref.sheet or sheet.name).lower())
        if target is None or ref.external or ref.span:
            return False
        top, left, bottom, right = ref.area(*place)
        if (bottom - top + 1) * (right - left + 1) > 20_000:
            return False
        return any((c := target.cells.get((r, k))) is not None and c.kind == "e" for r in range(top, bottom + 1) for k in range(left, right + 1))

    def units(self, sheet):
        """One cell of 18 between percentages like 0.18, or dollars between euros."""
        for cells in self.segments(sheet, 1):
            inputs = [p for p in cells if self.is_input(sheet.cells[p])]
            if len(inputs) < 6:
                continue
            kinds = {p: format_kind(self.book.format_of(sheet.cells[p])) for p in inputs}
            main, count = Counter(kinds.values()).most_common(1)[0]
            if main == "percent":
                size = sorted((abs(sheet.cells[p].value), p) for p in inputs if kinds[p] == main)
                if size[-1][0] >= 2 and size[-2][0] <= 1:
                    self.add("MEDIUM", "mixed-units", sheet, size[-1][1], f"This percentage is {size[-1][0]:.0%}, the other {count - 1} in this block are at most {size[-2][0]:.0%}. "
                             f"Check whether {size[-1][0]:.4g}% was meant: a cell formatted later shows 18 as 1800%.")
            others = [p for p in inputs if kinds[p] != main]
            if not others or len(others) * 5 > len(inputs) or main == "date" or any(kinds[p] in ("date", "text") for p in others):
                continue
            for place in others:
                kind, value = kinds[place], abs(sheet.cells[place].value)
                across = [sheet.cells.get((place[0], place[1] + d)) for d in (-1, 1)]
                if any(c is not None and c.kind == "n" and format_kind(self.book.format_of(c)) == kind for c in across):
                    continue
                largest = max(abs(sheet.cells[p].value) for p in inputs if kinds[p] == main)
                if main == "percent" and not kind and 2 <= value <= 100 * largest <= 100:
                    self.add("MEDIUM", "mixed-units", sheet, place, f"The other {count} values in this block are percentages up to {largest:.4g} (that is {largest:.0%}); this cell holds a plain {self.number(value)}, "
                             f"which calculates as {value:.0%}. Check whether {self.number(value / 100)} is meant.")
                elif main not in ("", "percent", "text") and kind not in ("", "percent", "text"):
                    self.add("MEDIUM", "mixed-units", sheet, place, f"This amount is in {kind}, the other {count} in this block are in {main}. A total over both is meaningless. Convert it or move it to its own column.")

    def merged(self, sheet):
        lost = [(area, p) for area in sheet.merges if (area[2] - area[0] + 1) * (area[3] - area[1] + 1) <= 10_000
                for p in ((r, c) for r in range(area[0], area[2] + 1) for c in range(area[1], area[3] + 1))
                if p != area[:2] and (cell := sheet.cells.get(p)) is not None and cell.kind == "n" and cell.value]
        for area, place in lost:
            self.add("MEDIUM", "value-under-merge", sheet, place, f"A merged cell covers a number that nobody sees and that totals still count. Unmerge {address(*area[:2])}:{address(*area[2:])} and look.",
                     f"{address(*place)} holds {self.number(sheet.cells[place].value)}")
        columns = self.columns[sheet.name.lower()]
        inside = [a for a in sheet.merges if a[2] > a[0] and any(len(columns.get(c, ())) and bisect_left(columns[c], a[2] + 1) < len(columns[c]) for c in range(a[1], min(a[3], a[1] + 50) + 1))
                  and sheet.cells.get(a[:2]) is not None and sheet.cells[a[:2]].kind == "n"]
        if inside:
            self.add("LOW", "merged-data", sheet, inside[0][:2], f"{len(inside)} merged block{'s' if len(inside) > 1 else ''} of numbers inside the data. Sorting, filtering, and pivot tables fail or miss rows there.")

    # --- the whole workbook --------------------------------------------------------------------------

    def old_results(self):
        """Stored results that are missing, or that differ from what the formula gives."""
        blank, never, left = self.results.blank, self.results.never, self.results.left
        if never:
            count = sum(len(blank[name]) for name in never)
            self.add("MEDIUM", "never-calculated", self.sheets[never[0]] if len(never) == 1 or self.only else None, min(blank[never[0]]) if len(never) == 1 else None,
                     f"None of the {count} formulas on {'this sheet' if len(never) == 1 else f'{len(never)} sheets'} has a stored result: a program wrote the file and no spreadsheet has calculated it. "
                     "Previews, imports, and scripts show empty cells or 0. Open it in Excel or LibreOffice, save it, and check again."
                     + (f" For this check {count - sum(map(len, left.values()))} of them were calculated here." if count > sum(map(len, left.values())) else ""), "" if len(never) == 1 else "sheets: " + ", ".join(self.sheets[n].name for n in never[:8]))
            for name, places in left.items():
                if not self.only or name == self.only.lower():
                    self.report.skip(self.place(self.sheets[name], *min(places), last=None), f"{len(places)} of {len(self.forms[name])} formulas on this sheet have no stored result and could not be calculated here, so wrong results, double totals, and odd cells that depend on them were not checked")
        stale = []
        for name, sheet in self.sheets.items():
            if name in never:
                continue
            forms = self.forms[name]
            empty = blank[name]
            if empty:
                self.add("LOW", "never-calculated", sheet, empty[0], f"{len(empty)} of {len(forms)} formulas have no stored result.", "cells: " + ", ".join(address(*p) for p in sorted(empty)[:10]))
            wrong = []
            for place, form in forms.items():
                cell = sheet.cells[place]
                if cell.kind != "n" or form.functions & VOLATILE:
                    continue
                if any((ref.sheet or name).lower() == name and (a := ref.area(*place))[0] <= place[0] <= a[2] and a[1] <= place[1] <= a[3] for _, ref in form.inputs):
                    continue  # it includes itself, which circular() reports
                try:
                    value = self.calculator.result(form, sheet.name, *place)
                except (Unsupported, RecursionError, OverflowError):
                    continue
                if isinstance(value, float) and abs(value - cell.value) > 1e-6 * max(1.0, abs(value), self.calculator.scale):
                    wrong.append((place, form, value))
            if wrong:
                stale.append((sheet, sorted(wrong, key=lambda w: w[0])))
        for sheet, wrong in stale[:1] if len(stale) > 3 and not self.only else stale:
            place, form, value = wrong[0]
            count = sum(len(w) for _, w in stale) if len(stale) > 3 and not self.only else len(wrong)
            more = f" {count} cells {'on ' + str(len(stale)) + ' sheets' if count != len(wrong) else 'on this sheet'} are out of date." if count > 1 else ""
            self.add("HIGH", "old-result", sheet, place,
                     f"The file stores {self.number(sheet.cells[place].value)}, but the formula with the stored inputs gives {self.number(value)}.{more} "
                     "Recalculate (Ctrl+Alt+F9 in Excel) before anyone uses these numbers.",
                     form.text(*place) + "".join(f"; {address(*p)}: {self.number(sheet.cells[p].value)}, should be {self.number(v)}" for p, _, v in wrong[1:4]))
        if self.calculator.budget < 0:
            self.report.note("Very large ranges: not every stored result was compared with its formula.")

    def circular(self):
        """Depth-first search over formulas. Per column, `waiting` finds unvisited formulas in a range and
        `open_rows` the ones on the current path, so long running totals stay fast."""
        waiting, open_rows, done, found = {}, defaultdict(list), set(), []
        for name, forms in self.forms.items():
            for row, column in forms:
                waiting.setdefault((name, column), []).append(row)
        rows_of = {key: sorted(rows) for key, rows in waiting.items()}
        used_columns = defaultdict(list)
        for name, column in rows_of:
            used_columns[name].append(column)
        skip = {key: list(range(len(rows) + 1)) for key, rows in rows_of.items()}

        def next_waiting(key, index):
            links = skip[key]
            while links[index] != index:
                links[index] = links[links[index]]
                index = links[index]
            return index

        def areas(node):
            name, row, column = node
            for function, ref in self.forms[name][row, column].inputs:
                target = (ref.sheet or name).lower()
                if ref.external or ref.span or target not in rows_of_sheet or function in ("SUBTOTAL", "AGGREGATE") and target == name:
                    continue
                top, left, bottom, right = ref.area(row, column)
                for col in (range(left, right + 1) if right - left < 60 else [c for c in used_columns[target] if left <= c <= right]):
                    if (target, col) in rows_of:
                        yield (target, col), top, bottom

        rows_of_sheet = {name for name, _ in rows_of}
        for start_name, forms in self.forms.items():
            for start in forms:
                if (start_name, *start) in done:
                    continue
                stack = []  # [cell, its ranges, the range being worked on]

                def enter(node):
                    key = (node[0], node[2])
                    done.add(node)
                    index = bisect_left(rows_of[key], node[1])
                    skip[key][index] = index + 1
                    insort(open_rows[key], node[1])
                    stack.append([node, areas(node), None])

                enter((start_name, *start))
                while stack:
                    frame = stack[-1]
                    node = frame[0]
                    if frame[2] is None:
                        frame[2] = next(frame[1], None)
                        if frame[2] is None:
                            stack.pop()
                            rows = open_rows[node[0], node[2]]
                            rows.pop(bisect_left(rows, node[1]))
                            continue
                        key, top, bottom = frame[2]
                        on_path = open_rows[key]
                        at = bisect_left(on_path, top)
                        if at < len(on_path) and on_path[at] <= bottom and len(found) < 50:
                            back = (key[0], on_path[at], key[1])
                            names = [f[0] for f in stack]
                            found.append(names[names.index(back):] + [back])
                    key, top, bottom = frame[2]
                    index = next_waiting(key, bisect_left(rows_of[key], top))
                    if index < len(rows_of[key]) and rows_of[key][index] <= bottom:
                        enter((key[0], rows_of[key][index], key[1]))
                    else:
                        frame[2] = None
        seen = set()
        for loop in sorted(found, key=len):
            if seen & set(loop):
                continue
            seen |= set(loop)
            name, row, column = loop[0]
            sheet = self.sheets[name]
            branch = any(self.forms[n][r, c].functions & BRANCHES for n, r, c in loop[:-1])
            path = " -> ".join((f"{self.sheets[n].name}!" if n != name else "") + address(r, c) for n, r, c in (loop if len(loop) <= 8 else loop[:4] + loop[-3:]))
            if self.book.iterate:
                self.add("MEDIUM", "circular", sheet, (row, column), "The result depends on itself, and iterative calculation is switched on. The numbers depend on how often the sheet was recalculated, and other people's Excel may show others. "
                         "Prefer a formula without a loop.", path)
            else:
                self.add("MEDIUM" if branch else "HIGH", "circular", sheet, (row, column),
                         ("This cell can depend on itself, through a formula with a condition or a lookup. " if branch else "The result depends on itself. Excel shows a warning and often 0. ") + "Take the cell itself out of the range it reads.", path)

    def hidden(self):
        """Hidden sheets, rows, and columns whose numbers reach a visible formula."""
        feeds, rows = defaultdict(set), {}
        for name, forms in self.forms.items():
            sheet = self.sheets[name]
            if sheet.state != "visible":
                continue
            for place, form in forms.items():
                for function, ref in form.inputs:
                    target = self.sheets.get((ref.sheet or name).lower())
                    if target is None or ref.external:
                        continue
                    if target.state != "visible":
                        feeds[target.name].add(name)
                    elif target is sheet and function == "SUM" and (sheet.hidden_rows or sheet.hidden_columns) and place not in rows and not ref.single and place[0] not in sheet.hidden_rows and not sheet.column_hidden(place[1]):
                        top, left, bottom, right = ref.area(*place)
                        if bottom - top > 5000 or right - left > 200:
                            continue
                        inside = [(r, c) for r in range(top, bottom + 1) for c in range(left, right + 1) if (cell := sheet.cells.get((r, c))) is not None and cell.kind == "n" and cell.value]
                        unseen = [p for p in inside if p[0] in sheet.hidden_rows or sheet.column_hidden(p[1])]
                        if unseen and len(unseen) < len(inside):
                            rows[place] = (sheet, unseen, form)
        for name, users in feeds.items():
            sheet = self.sheets[name.lower()]
            very = sheet.state == "veryHidden"
            who = ", ".join(sorted(self.sheets[u].name for u in users)[:4])
            self.add("MEDIUM" if very else "LOW", "hidden-sheet", sheet, None,
                     f"This sheet is hidden{' so that the Unhide menu does not list it' if very else ''}, and formulas on {who} use it. Read it before you trust or send the file"
                     + ("; only the VBA editor or another program makes it visible." if very else "."))
        idle = [s for name, s in self.sheets.items() if s.state == "hidden" and s.cells and s.name not in feeds and (not self.only or name == self.only.lower())]
        if idle:
            cells = ", ".join(f"{s.name} ({len(s.cells)} filled cell{'' if len(s.cells) == 1 else 's'})" for s in idle[:6]) + (" ..." if len(idle) > 6 else "")
            self.add("LOW", "hidden-sheet", idle[0] if len(idle) == 1 or self.only else None, None, f"Hidden, and no visible formula uses {'it' if len(idle) == 1 else 'them'}: {cells}. Read "
                     f"{'it' if len(idle) == 1 else 'them'} before you send the file: whoever gets it can show a hidden sheet with two clicks.")
        for name, sheet in self.sheets.items():
            if sheet.state == "veryHidden" and name not in {f.lower() for f in feeds} and sheet.cells:
                self.add("MEDIUM", "hidden-sheet", sheet, None, "This sheet is hidden so that the Unhide menu does not list it, and no visible formula uses it. Check what it holds before you send the file.")
        by_sheet = defaultdict(list)
        for place, (sheet, unseen, form) in rows.items():
            by_sheet[sheet.name].append((place, unseen, form))
        for name, items in by_sheet.items():
            items.sort(key=lambda i: i[0])
            place, unseen, form = items[0]
            sheet = self.sheets[name.lower()]
            hint = " A filter is on: SUM counts filtered rows too, SUBTOTAL(109, ...) does not." if sheet.filtered else ""
            self.add("MEDIUM", "hidden-cells-in-total", sheet, place, f"{len(items)} visible total{'s include' if len(items) > 1 else ' includes'} numbers in hidden rows or columns, so nobody can add up what they see.{hint}",
                     f"{form.text(*place)}; hidden: " + ", ".join(address(*p) for p in unseen[:8]))

    def workbook_level(self):
        book = self.book
        if book.links:
            users = [(s, p) for name, forms in self.forms.items() for s in [self.sheets[name]] for p, f in forms.items() if any(r.external for _, r in f.inputs)]
            where = f" First used in {self.place(*((users[0][0],) + users[0][1])).split('#', 1)[1]}, {len(users)} cells in all." if users else ""
            self.add("MEDIUM", "external-link", None, None, f"The workbook takes numbers from {len(book.links)} other file{'s' if len(book.links) > 1 else ''}. Whoever lacks them sees old values without a warning in the cell.{where} "
                     "Send the sources along, or paste the values and say so.", "files: " + ", ".join(sorted(set(book.links))[:6]))
        if book.manual:
            self.add("MEDIUM", "manual-calculation", None, None, "Calculation is set to manual: the numbers do not follow a change until someone presses F9, and Excel applies the setting to other files opened with it. Set it to automatic.")
        dead = sorted({name for name, _, text, _ in book.names if "#REF!" in text and not name.startswith("_xlnm")})
        if dead:
            used = [n for n in dead if any(v == n.upper() for form in self.known.known.values() for k, v in form.tokens if k == "name")]
            self.add("HIGH" if used else "LOW", "dead-name", None, None, f"{len(dead)} defined name{'s point' if len(dead) > 1 else ' points'} to deleted cells (#REF!)" + (f", and formulas use {', '.join(used[:4])}." if used else ", and no formula uses them.")
                     + " Repair or delete them in Formulas, Name Manager.", ", ".join(dead[:8]))
        volatile = defaultdict(list)
        for name, forms in self.forms.items():
            for place, form in forms.items():
                for function in form.functions & VOLATILE:
                    volatile[function].append((self.sheets[name], place))
        for function, users in sorted(volatile.items()):
            why = "a different result every time the file opens" if function in ("NOW", "TODAY", "RAND", "RANDBETWEEN", "RANDARRAY") else "a reference that no trace, rename, or this script can follow"
            self.add("LOW", "volatile", users[0][0], min(p for s, p in users if s is users[0][0]), f"{function} in {len(users)} cell{'s' if len(users) > 1 else ''}: {why}." + (" Type the date for a report that must stay as it is." if function in ("NOW", "TODAY") else ""))
        if book.macros:
            self.report.note(f"{self.path}: contains macros. They were not read, and they can change any number.")

    def typed_rates(self):
        """The same factor typed into many formulas: a rate that belongs into one labelled cell."""
        rates = defaultdict(list)
        for name, forms in self.forms.items():
            values = {}
            for place, form in forms.items():
                if id(form) not in values:
                    tokens, hits = form.tokens, set()
                    for index, (kind, value) in enumerate(tokens):
                        if kind == "number" and float(value) not in PLAIN_NUMBERS and form.inputs:
                            near = [tokens[i] for i in (index - 1, index + 1) if 0 <= i < len(tokens)]
                            percent = index + 1 < len(tokens) and tokens[index + 1] == ("op", "%")
                            if percent or any(k == "op" and v in "*/" for k, v in near):
                                hits.add(value + ("%" if percent else ""))
                    values[id(form)] = hits
                for value in values[id(form)]:
                    rates[value].append((name, *place))
        for value, places in rates.items():
            if len(places) >= 2 and not (value.isdigit() and 1900 < int(value) < 2100):
                name, *place = min(places)
                self.add("LOW", "typed-rate", self.sheets[name], tuple(place), f"The number {value} is typed into {len(places)} formulas. When it changes, one of them will be forgotten. Put it into one labelled cell and refer to that.",
                         self.forms[name][tuple(place)].text(*place))


def workbooks(paths, report):
    for name in paths:
        path = Path(name)
        if path.is_dir():
            for item in apei_report.walk(path):
                ending = Path(item).suffix.lower()
                if Path(item).name.startswith("~$"):
                    continue
                if ending in (".xlsx", ".xlsm"):
                    yield path / item
                elif ending in OTHER_FORMATS:
                    report.skip(path / item, f"{OTHER_FORMATS[ending]} is not readable here; save it as .xlsx and run again")
        elif path.is_file():
            yield path
        else:
            report.skip(path, "no such file or folder")


def demo(args):
    """Checks a made-up budget in a temporary folder. The findings are the point, so the exit code is 0."""
    report = apei_report.Report("workbook-check", "workbook")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = Path(folder, "demo.xlsx")
        write_demo(path)
        Checker(report, "Demo budget.xlsx", read_workbook(path), args.sheet, args.all).run()
    report.note("This was a made-up budget in a temporary folder, which is gone again. Check your own: check_workbook.py \"your file.xlsx\"")
    report.finish(args)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Finds typed-over formulas, broken patterns, short or double totals, and other mistakes in .xlsx and .xlsm files.")
    parser.add_argument("paths", nargs="*", default=["."], help="workbooks or folders (default: this folder)")
    parser.add_argument("--sheet", help="report only findings on this sheet")
    parser.add_argument("--demo", action="store_true", help="check a small made-up budget to see what the result looks like")
    parser.add_argument("--all", action="store_true", help="list every cell instead of shortening long lists")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if args.demo:
        return demo(args)
    report = apei_report.Report("workbook-check", "workbook")
    for path in workbooks(args.paths, report):
        try:
            book = read_workbook(path)
        except OfficeError as error:
            report.skip(path, str(error))
            continue
        if args.sheet and args.sheet.casefold() not in {s.name.casefold() for s in book.sheets}:
            report.skip(path, f"has no sheet '{args.sheet}'; it has: {', '.join(s.name for s in book.sheets)}")
            continue
        Checker(report, path.as_posix(), book, args.sheet, args.all).run()
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
