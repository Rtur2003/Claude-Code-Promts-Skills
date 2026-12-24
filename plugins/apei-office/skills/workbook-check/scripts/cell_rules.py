"""Rules for check_workbook.py that need more than one look at a cell: the edge of a block, short rows, a cell
added a second time, a lookup table that slides away, and files that hold no calculated results."""

from collections import defaultdict

from formulas import Calculator, Form, Unsupported
from sheets import address

AGGREGATES = {"SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "PRODUCT", "COUNT", "SUBTOTAL", "STDEV"}
CALCULATED = {"SUM", "AVERAGE", "MIN", "MAX", "COUNT", "PRODUCT", "ABS", "ROUND", "IF"}  # what formulas.Calculator knows
TABLES = {"VLOOKUP": (1,), "HLOOKUP": (1,), "LOOKUP": (1, 2), "MATCH": (1,), "XLOOKUP": (1, 2), "XMATCH": (1,), "INDEX": (0,),
          "RANK": (1,), "RANK.EQ": (1,), "RANK.AVG": (1,), "PERCENTRANK": (0,)}
SLIP = {"operator": "The references are the same, only a sign or an operator differs. ", "range": "Only the length of the range differs. ",
        "function": "The references are the same, only the function differs. ", "neighbour": "It reads the same cell as the formula next to it. "}


class Results:
    """A file written by a program often holds formulas without results. The simple ones are calculated here,
    so that totals and patterns can be checked anyway; the file itself is not changed."""

    def __init__(self, checker):
        self.blank, self.left, sheets = {}, {}, checker.sheets
        book, forms = checker.book, checker.forms
        stored = [sheets[name].cells[p] for name, places in forms.items() for p in places]
        if book.recalculate and len(stored) > 2 and all(c.kind == "n" and c.raw in ("0", "0.0") for c in stored):
            for cell in stored:  # XlsxWriter stores 0 everywhere and asks Excel to calculate
                cell.kind, cell.value = "z", None
        for name, places in forms.items():
            self.blank[name] = [p for p in places if sheets[name].cells[p].kind == "z"]
        self.never = [name for name, places in self.blank.items() if places and len(places) == len(forms[name])]
        self.calculate(checker)

    def calculate(self, checker):
        calculator, waiting = Calculator(checker.lookup, 6_000_000), []
        for name in self.never:
            for place in sorted(self.blank[name]):
                form = checker.forms[name][place]
                if form.functions <= CALCULATED and not form.has_error and all(k not in ("name", "table", "error") for k, _ in form.tokens):
                    waiting.append((name, place, form))
        for turn in range(60):  # a formula waits until its inputs have a value; most sheets need two or three rounds
            rest = []
            for item in waiting if turn % 2 == 0 else reversed(waiting):
                name, place, form = item
                try:
                    value = calculator.result(form, name, *place)
                except (Unsupported, RecursionError, OverflowError):
                    rest.append(item)
                    continue
                cell = checker.sheets[name].cells[place]
                value = 0.0 if value is None else value
                cell.kind = "b" if isinstance(value, bool) else "n" if isinstance(value, float) else "s"
                cell.value, cell.computed = value, True
            if len(rest) == len(waiting) or calculator.budget < 0:
                break
            waiting = rest if turn % 2 == 0 else rest[::-1]
        for name in self.never:
            missing = [p for p in self.blank[name] if checker.sheets[name].cells[p].kind == "z" and not checker.forms[name][p].has_error]
            if missing:
                self.left[name] = missing


# --- the edge of a block, and rows with few formulas ---------------------------------------------------------

def edge_or_short_run(checker, sheet, axis, cells, groups, weak):
    """One odd cell next to at least 3 equal formulas (2 for another operator), or between two of them. The evidence is thinner than in
    the middle of a long block, so the neighbours' formula has to make sense in the cell."""
    for index, (key, start, end) in enumerate(groups):
        if start != end or key is None:
            continue
        before, after = groups[index - 1] if index else None, groups[index + 1] if index + 1 < len(groups) else None
        size = lambda group: group[2] - group[1] + 1 if group and isinstance(group[0], Form) else 0
        left, right = size(before), size(after)
        if left and right and before[0] is after[0]:
            near, form, count, edge = before, before[0], left + right, False
            if count > 3:
                continue  # patterns() reports these
        else:
            near, far = (before, after) if left >= right else (after, before)
            form, count, edge = near[0] if near else None, max(left, right), True
            if count < (3 if key == "n" else 2) or far and (far[0] == "n" or size(far) > 1):
                continue
        place = cells[start]
        if key == "n":
            if checker.moves(form, axis) and not own_line(form, axis, place) and has_inputs(checker, form, sheet, place):
                weak.setdefault(place, (axis, form, count, edge, ""))
        elif form is not key and checker.moves(form, axis):
            step = 1 if near is after else -1
            slip = slip_of(key, form, place, cells[start + step])
            if slip and not (edge and (slip == "function" or count < 3 and slip != "operator")):
                weak.setdefault(place, (axis, form, count, edge, slip))


def slip_of(own, form, place, neighbour):
    """The kind of slip, a key of SLIP, when it is all that differs between two formulas."""
    if len(own.tokens) != len(form.tokens) or [k for k, _ in own.tokens] != [k for k, _ in form.tokens]:
        return ""
    kinds = set()
    for (kind, one), (_, two) in zip(own.tokens, form.tokens):
        if kind != "ref":
            if one != two and kind == "func" and {one, two} <= {"SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTA"}:
                kinds.add("function")
            elif one != two:
                if kind != "op" or one not in "+-*/" or two not in "+-*/":
                    return ""
                kinds.add("operator")
        elif one.relative() != two.relative():
            if one.single and two.single and one.sheet == two.sheet and one.area(*place) == two.area(*neighbour):
                kinds.add("neighbour")
                continue
            sides = [getattr(one, side) == getattr(two, side) for side in ("top", "left", "bottom", "right")]
            if one.single or two.single or one.sheet != two.sheet or sum(sides) != 3 or not own.functions & AGGREGATES:
                return ""
            kinds.add("range")
    return kinds.pop() if len(kinds) == 1 else ""


def numbers_in(checker, sheet, ref, place, least=1):
    """Does this reference, seen from this cell, reach at least one number? None when it cannot be told."""
    target = checker.sheets.get((ref.sheet or sheet.name).lower())
    if target is None or ref.external or ref.span:
        return None
    top, left, bottom, right = ref.area(*place)
    if target is sheet and top <= place[0] <= bottom and left <= place[1] <= right or min(ref.top or (True, 1), ref.left or (True, 1)) is None:
        return None
    if ref.single:
        cell = target.cells.get((top, left))
        return cell is not None and cell.kind == "n"
    if (bottom - top + 1) * (right - left + 1) > 5000:
        return None
    return any((c := target.cells.get((r, k))) is not None and c.kind == "n" for r in range(top, bottom + 1) for k in range(left, right + 1))


def own_line(form, axis, place):
    """=C6+C7 in C8, =C5*(1+D17) in D5: a statement or a growth series, where a typed number is often the start."""
    return any(ref.sheet is None and (a := ref.area(*place))[axis] <= place[axis] <= a[axis + 2] for _, ref in form.inputs)


def has_inputs(checker, form, sheet, place):
    return bool(form.inputs) and all(numbers_in(checker, sheet, ref, place) for _, ref in form.inputs)


def shorter_than_siblings(checker, sheet, taken):
    """=SUM(E4:E19) while two or more other totals nearby all take E4:E20."""
    groups = defaultdict(list)
    for place, form, function, ref, area in checker.ranges(sheet):
        if area[1] == area[3] and area[2] > area[0] and ref.top[0] == ref.bottom[0] or area[0] == area[2] and area[3] > area[1] and ref.left[0] == ref.right[0]:
            groups[(ref.sheet or sheet.name).lower(), area[0], area[1], area[0] == area[2]].append((place, form, function, area))
    for (name, *_, across), items in groups.items():
        ends = defaultdict(dict)
        for place, form, function, area in items:
            ends[area[2:]][place] = form, function, area
        if len(ends) != 2:
            continue
        few, many = sorted(ends.values(), key=len)
        (place, (form, function, short)), = list(few.items())[:1]
        long = next(iter(many.values()))[2]
        target = checker.sheets.get(name)
        if len(few) != 1 or len(many) < 2 or short[2:] >= long[2:] or function not in ("SUM", "AVERAGE") or place in taken or target is None:
            continue
        missed = [(short[0], c) for c in range(short[3] + 1, long[3] + 1)] if across else [(r, short[1]) for r in range(short[2] + 1, min(long[2], short[2] + 500) + 1)]
        numbers = [p for p in missed if (c := target.cells.get(p)) is not None and c.kind == "n" and c.value and p != place]
        if numbers and len(missed) <= max(3, (long[2] - long[0] + long[3] - long[1]) // 4):
            others = ", ".join(address(*p) for p in sorted(many)[:4])
            checker.add("MEDIUM", "range-stops-short", sheet, place, f"{function} stops before {address(*numbers[0])}, but the other totals over the same line ({others}) go up to {address(*long[2:])}. Extend the range, or say why.", form.text(*place))


# --- a cell added a second time -------------------------------------------------------------------------------

def terms(form):
    """[(sign, tokens)] of a formula that is a plain sum, such as =SUM(B2:B9)+B4-C1."""
    result, sign, current, depth = [], "+", [], 0
    for token in form.tokens:
        kind, value = token
        if depth == 0 and kind == "op" and value in "+-" and current:
            result.append((sign, current))
            sign, current = value, []
            continue
        depth += (kind == "func" or token == ("op", "(")) - (token == ("op", ")"))
        current.append(token)
    return [*result, (sign, current)]


def added_again(checker, sheet):
    """=SUM(B1:B2)+B2, and SUM ranges that overlap."""
    again = {}
    for place, form in checker.forms[sheet.name.lower()].items():
        if "SUM" not in form.functions or sum(k == "ref" for k, _ in form.tokens) < 2:
            continue
        added = []
        for sign, tokens in terms(form):
            refs = [v for k, v in tokens if k == "ref"]
            plain = tokens[0] == ("func", "SUM") and all(k == "ref" or (k, v) in (("op", ","), ("op", ")")) for k, v in tokens[1:]) and tokens[-1] == ("op", ")")
            if sign == "+" and (plain or len(tokens) == 1 and refs):
                added += [ref for ref in refs if not ref.external and not ref.span and ref.top and ref.left]
        if len(added) < 2 or not any(not ref.single for ref in added):
            continue
        areas = [((ref.sheet or sheet.name).lower(), ref.area(*place), ref) for ref in added]
        for index, (name, one, first) in enumerate(areas):
            for other, two, second in areas[index + 1:]:
                top, left, bottom, right = max(one[0], two[0]), max(one[1], two[1]), min(one[2], two[2]), min(one[3], two[3])
                target = checker.sheets.get(name)
                if name != other or top > bottom or left > right or first.single and second.single or target is None:
                    continue
                spots = [p for p in target.cells if top <= p[0] <= bottom and left <= p[1] <= right] if (bottom - top + 1) * (right - left + 1) > 5000 else \
                    [(r, k) for r in range(top, bottom + 1) for k in range(left, right + 1)]
                if any((c := target.cells.get(p)) is not None and c.kind == "n" and c.value for p in spots):
                    again.setdefault(place, (form, (top, left), (bottom, right)))
    for block in checker.blocks(again):
        form, first, last = again[block[0]]
        also = f" The next {len(block) - 1} cells do the same." if len(block) > 1 else ""
        cells = address(*first) + (":" + address(*last) if first != last else "")
        checker.add("HIGH", "counted-twice", sheet, block[0], f"{cells} is inside a range that this formula adds up, and it is added once more. Take one of the two out.{also}",
                    form.text(*block[0]), last=block[-1])


# --- a table that slides away ---------------------------------------------------------------------------------

def sliding_ranges(checker, sheet):
    """=VLOOKUP(A2,F1:G20,2,0) copied down: every copy looks one row lower, and the first rows of the table are lost."""
    forms, runs = checker.forms[sheet.name.lower()], defaultdict(list)
    for (row, column), form in forms.items():
        if form.functions & TABLES.keys():
            runs[id(form), column].append(row)
    for (_, column), rows in sorted(runs.items(), key=lambda item: (min(item[1]), item[0][1])):
        rows.sort()
        form = forms[rows[0], column]
        if len(rows) < 2 or rows[-1] - rows[0] > 3 * len(rows):
            continue
        slides = []
        for name, position, ref in form.placed():
            if ref.single or position not in TABLES.get(name, ()) or ref.external or ref.span or not ref.top or not ref.left or ref.top[0] or ref.bottom[0] or ref.top[1] == ref.bottom[1]:
                continue
            target = checker.sheets.get((ref.sheet or sheet.name).lower())
            top, left, bottom, right = ref.area(rows[0], column)
            if target is None or right - left > 200 or target is sheet and top == rows[0] + 1:
                continue  # a range that starts below its own row looks for the next match on purpose
            lost_rows = range(top, min(ref.area(rows[-1], column)[0], bottom + 1, top + 5000))
            keep = f"{address(top, left)}:{address(bottom, right)}"
            fixed = "$" + address(top, left).rstrip("0123456789") + f"${top}:$" + address(bottom, right).rstrip("0123456789") + f"${bottom}"
            filled = [r for r in lost_rows if any((c := target.cells.get((r, k))) is not None and c.kind in "ns" for k in range(left, right + 1))]
            failed = missed_keys(checker, sheet, target, form, name, ref, rows, column, lost_rows) if filled else []
            slides.append((len(failed), len(filled), keep, fixed, failed))
        if slides:
            keep, fixed = (" and ".join(dict.fromkeys(s[i] for s in slides)) for i in (2, 3))
            _, filled, _, _, failed = max(slides, key=lambda s: s[:2])
            one = " and " not in keep
            text = f"The range{'' if one else 's'} {keep} {'is' if one else 'are'} written without $, so {'it moves' if one else 'they move'} down with each copy. "
            if failed:
                checker.add("HIGH", "sliding-range", sheet, (failed[0], column), text + f"In {len(failed)} cell{'s' if len(failed) > 1 else ''} the value looked for stands in a row above the range that is left, so it is not found. Write {fixed} and copy it down again.",
                            form.text(failed[0], column))
            elif filled:
                checker.add("MEDIUM", "sliding-range", sheet, (rows[0], column), text + f"The last copy, {address(rows[-1], column)}, no longer sees the first {filled} filled row{'s' if filled > 1 else ''} of the table. Write {fixed} and copy it down again.",
                            f"{form.text(rows[0], column)} ... {form.text(rows[-1], column)}")
            else:
                checker.add("LOW", "sliding-range", sheet, (rows[0], column), text + f"Today that loses only empty rows. Write {fixed}.", form.text(rows[0], column))


def missed_keys(checker, sheet, target, form, name, ref, rows, column, lost_rows):
    """Rows whose lookup value is in the lost part of the table and not in the part that is left."""
    if name not in ("VLOOKUP", "MATCH", "XLOOKUP") or form.tokens[0][1] != name or len(form.tokens) < 4 or form.tokens[1][0] != "ref" or not form.tokens[1][1].single or form.tokens[2] != ("op", ","):
        return []
    key, first = form.tokens[1][1], ref.area(rows[0], column)[1]
    source = checker.sheets.get((key.sheet or sheet.name).lower())
    if source is None or key.external or key.span:
        return []
    norm = lambda cell: None if cell is None or cell.kind not in "ns" else (cell.kind, cell.value.casefold() if cell.kind == "s" else cell.value)
    where = defaultdict(list)
    for r in range(lost_rows.start, min(ref.area(rows[-1], column)[2], lost_rows.start + 20_000) + 1):
        value = norm(target.cells.get((r, first)))
        if value:
            where[value].append(r)
    failed = []
    for row in rows:
        top, _, bottom, _ = ref.area(row, column)
        found = where.get(norm(source.cells.get(key.area(row, column)[:2])), ())
        if found and not any(top <= r <= bottom for r in found) and any(r < top for r in found):
            failed.append(row)
    return failed
