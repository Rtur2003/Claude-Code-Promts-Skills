"""Spreadsheet formulas: tokens, a position-independent form for comparing neighbours, and a small calculator.

`Form` stores references relative to the cell (as the R1C1 notation does), so two cells that hold "the same
formula, copied down" share one Form. The calculator knows arithmetic and a few functions and says
Unsupported for everything else; it only serves to compare a stored result with its own formula.
"""

import re
from decimal import ROUND_HALF_UP, Decimal

from sheets import column_letters, column_number

MAX_ROW, MAX_COLUMN = 1_048_576, 16_384
SHEET = r"(?:'(?:[^']|'')+'|(?:\[[^\]]+\])?[^\W\d][\w.]*(?::[^\W\d][\w.]*)?|\[\d+\])!"
CELL = r"\$?[A-Za-z]{1,3}\$?[1-9]\d{0,6}"
TOKEN = re.compile(rf"""
    (?P<string>"(?:[^"]|"")*")
  | (?P<error>\#(?:REF!|DIV/0!|N/A|NAME\?|NUM!|NULL!|VALUE!|SPILL!|CALC!|GETTING_DATA|FIELD!|BUSY!|CONNECT!|BLOCKED!))
  | (?P<ref>(?P<sheet>{SHEET})?(?:(?P<a>{CELL})(?::(?P<b>{CELL}))?(?![\w.(\[!])
        |(?P<c1>\$?[A-Za-z]{{1,3}}):(?P<c2>\$?[A-Za-z]{{1,3}})(?![\w.(\[!])
        |(?P<r1>\$?\d{{1,7}}):(?P<r2>\$?\d{{1,7}})(?![\w.])))
  | (?P<gone>{SHEET}\#REF!)
  | (?P<func>[^\W\d][\w.]*\()
  | (?P<table>[^\W\d][\w.]*\[(?:[^\[\]]|'.|\[(?:[^\[\]']|'.)*\])*\])
  | (?P<bool>(?:TRUE|FALSE)(?![\w.]))
  | (?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<name>(?:{SHEET})?[^\W\d][\w.\\?]*)
  | (?P<space>\s+)
  | (?P<op><=|>=|<>|.)""", re.X | re.I | re.S)
NOT_VALUES = {"ROW", "COLUMN", "ROWS", "COLUMNS", "ISFORMULA", "FORMULATEXT", "SHEET", "SHEETS", "AREAS", "CELL", "OFFSET"}


class Unsupported(Exception):
    pass


class Ref:
    """One reference. Each corner coordinate is (absolute?, number); a whole column has rows None."""
    __slots__ = ("sheet", "external", "span", "top", "left", "bottom", "right", "single")

    def __init__(self, sheet, top, left, bottom, right, single):
        self.sheet, self.external, self.span = None, False, False
        if sheet:
            name = sheet[:-1]
            if name.startswith("'"):
                name = name[1:-1].replace("''", "'")
            self.external, self.span, self.sheet = "[" in name, ":" in name and "[" not in name, name
        self.top, self.left, self.bottom, self.right, self.single = top, left, bottom, right, single

    def area(self, row, column):
        """(top, left, bottom, right) for the formula in this cell."""
        def place(part, own, whole):
            return whole if part is None else part[1] if part[0] else own + part[1]
        rows = place(self.top, row, 1), place(self.bottom, row, MAX_ROW)
        columns = place(self.left, column, 1), place(self.right, column, MAX_COLUMN)
        return min(rows), min(columns), max(rows), max(columns)

    def relative(self):
        def part(letter, value):
            return "" if value is None else f"{letter}{value[1]}" if value[0] else f"{letter}[{value[1]}]"
        first = part("R", self.top) + part("C", self.left)
        text = first if self.single else f"{first}:{part('R', self.bottom)}{part('C', self.right)}"
        return f"{(self.sheet or '').lower()}!{text}" if self.sheet else text

    def text(self, row, column):
        def corner(rows, columns):
            out = ""
            if columns is not None:
                out += ("$" if columns[0] else "") + column_letters(columns[1] if columns[0] else max(1, column + columns[1]))
            if rows is not None:
                out += ("$" if rows[0] else "") + str(rows[1] if rows[0] else max(1, row + rows[1]))
            return out
        body = corner(self.top, self.left) + ("" if self.single else ":" + corner(self.bottom, self.right))
        if not self.sheet:
            return body
        plain = re.fullmatch(r"[^\W\d][\w.]*", self.sheet)
        return (self.sheet if plain else "'" + self.sheet.replace("'", "''") + "'") + "!" + body


def corner(text, row, column):
    match = re.fullmatch(r"(\$?)([A-Za-z]{1,3})(\$?)(\d+)", text)
    r, c = int(match[4]), column_number(match[2])
    if r > MAX_ROW or c > MAX_COLUMN:
        return None
    return (bool(match[3]), r if match[3] else r - row), (bool(match[1]), c if match[1] else c - column)


def tokenize(text, row, column):
    """[(kind, text or Ref)] without spaces."""
    tokens = []
    for match in TOKEN.finditer(text.lstrip("=")):
        kind, value = match.lastgroup, match.group()
        if match["ref"] is not None:
            kind, ref = "ref", None
            if match["a"]:
                one, two = corner(match["a"], row, column), corner(match["b"] or match["a"], row, column)
                if one and two:
                    ref = Ref(match["sheet"], one[0], one[1], two[0], two[1], not match["b"])
            elif match["c1"]:
                sides = [(p.startswith("$"), column_number(p.strip("$")) - (0 if p.startswith("$") else column)) for p in (match["c1"], match["c2"])]
                ref = Ref(match["sheet"], None, sides[0], None, sides[1], False)
            else:
                sides = [(p.startswith("$"), int(p.strip("$")) - (0 if p.startswith("$") else row)) for p in (match["r1"], match["r2"])]
                ref = Ref(match["sheet"], sides[0], None, sides[1], None, False)
            kind, value = ("ref", ref) if ref else ("name", value)
        elif kind == "gone":
            kind = "error"
        if kind == "space":
            continue
        if kind == "func":
            value = re.sub(r"^_XLFN\.(?:_XLWS\.)?", "", value[:-1].upper())
        elif kind in ("bool", "table", "name", "error"):
            value = value.upper()
        tokens.append((kind, value))
    return tokens


class Form:
    __slots__ = ("key", "tokens", "shape", "inputs", "functions", "has_error")

    def __init__(self, tokens):
        self.tokens = tokens
        self.key = " ".join(v.relative() if k == "ref" else v + "(" if k == "func" else v for k, v in tokens)
        self.shape = " ".join("REF" if k == "ref" else "NUM" if k == "number" else v for k, v in tokens)
        self.functions = {v for k, v in tokens if k == "func"}
        self.has_error = any(k == "error" and "REF!" in v for k, v in tokens)
        self.inputs = list(self.calls())

    def text(self, row, column):
        parts = [v.text(row, column) if k == "ref" else v + "(" if k == "func" else v for k, v in self.tokens]
        return "=" + "".join(parts)

    def calls(self):
        """(innermost function or '', Ref) for every reference whose value the formula uses."""
        for name, position, ref in self.placed():
            if name not in NOT_VALUES or position and name != "CELL":
                yield name, ref

    def placed(self):
        """(innermost function or '', number of the argument from 0, Ref) for every reference."""
        stack = []
        for index, (kind, value) in enumerate(self.tokens):
            if kind == "func":
                stack.append([value, 0])
            elif kind == "op" and value == "(":
                stack.append(["", 0])
            elif kind == "op" and value == ")" and stack:
                stack.pop()
            elif kind == "op" and value in ",;" and stack:
                stack[-1][1] += 1
            elif kind == "ref":
                name = next((s[0] for s in reversed(stack) if s[0]), "")
                yield name, stack[-1][1] if stack else 0, value


class Forms:
    """One Form per distinct pattern, so that a copied-down formula is analysed once."""

    def __init__(self):
        self.known = {}

    def get(self, text, row, column):
        form = Form(tokenize(text, row, column))
        return self.known.setdefault(form.key, form)


class Calculator:
    """Evaluates simple formulas from the stored values. `value(sheet, row, column)` returns a Cell or None."""

    def __init__(self, lookup, budget=4_000_000):
        self.lookup, self.budget = lookup, budget

    def result(self, form, sheet, row, column):
        self.tokens, self.at, self.scale = form.tokens, 0, 0.0
        self.sheet, self.row, self.column = sheet, row, column
        value = self.compare()
        if self.at != len(self.tokens):
            raise Unsupported
        return self.single(value)

    def peek(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else ("end", "")

    def take(self, *values):
        kind, value = self.peek()
        if kind == "op" and value in values:
            self.at += 1
            return value
        return None

    def cells(self, ref):
        if ref.external or ref.span:
            raise Unsupported
        top, left, bottom, right = ref.area(self.row, self.column)
        size = (bottom - top + 1) * (right - left + 1)
        self.budget -= size
        if size > 50_000 or self.budget < 0:
            raise Unsupported
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                cell = self.lookup(ref.sheet or self.sheet, r, c)
                if cell is not None:
                    if cell.kind in "ez" or cell.kind == "d":
                        raise Unsupported
                    yield cell.value

    def single(self, value):
        if isinstance(value, Ref):
            top, left, bottom, right = value.area(self.row, self.column)
            if (top, left) != (bottom, right):
                raise Unsupported
            value = next(iter(self.cells(value)), None)
        if isinstance(value, float):
            self.scale = max(self.scale, abs(value))
        return value

    def number(self, value):
        value = self.single(value)
        if value is None:
            return 0.0
        if isinstance(value, bool):
            return float(value)
        if isinstance(value, str):
            raise Unsupported
        return float(value)

    def compare(self):
        left = self.join()
        while True:
            op = self.take("=", "<>", "<", ">", "<=", ">=")
            if not op:
                return left
            one, two = self.single(left), self.single(self.join())
            one, two = (("" if isinstance(two, str) else 0.0) if one is None else one), (("" if isinstance(one, str) else 0.0) if two is None else two)
            if isinstance(one, str) != isinstance(two, str) or isinstance(one, bool) != isinstance(two, bool):
                raise Unsupported
            if isinstance(one, str):
                one, two = one.casefold(), two.casefold()
            left = {"=": one == two, "<>": one != two, "<": one < two, ">": one > two, "<=": one <= two, ">=": one >= two}[op]

    def join(self):
        left = self.sum()
        if self.peek() == ("op", "&"):
            raise Unsupported  # text results are not compared
        return left

    def sum(self):
        left = self.product()
        while True:
            op = self.take("+", "-")
            if not op:
                return left
            right = self.number(self.product())
            left = self.number(left) + (right if op == "+" else -right)

    def product(self):
        left = self.power()
        while True:
            op = self.take("*", "/")
            if not op:
                return left
            right = self.number(self.power())
            if op == "/" and right == 0:
                raise Unsupported
            left = self.number(left) * right if op == "*" else self.number(left) / right

    def power(self):
        left = self.sign()
        while self.take("^"):
            try:
                left = float(self.number(left) ** self.number(self.sign()))
            except (OverflowError, ZeroDivisionError, TypeError, ValueError):
                raise Unsupported from None
        return left

    def sign(self):
        op = self.take("+", "-")
        if op:
            value = self.sign()
            return -self.number(value) if op == "-" else value
        value = self.atom()
        while self.take("%"):
            value = self.number(value) / 100
        return value

    def atom(self):
        kind, value = self.peek()
        self.at += 1
        if kind == "number":
            return float(value)
        if kind == "string":
            return value[1:-1].replace('""', '"')
        if kind == "bool":
            return value == "TRUE"
        if kind == "ref":
            return value
        if kind == "op" and value == "(":
            inner = self.compare()
            if not self.take(")"):
                raise Unsupported
            return inner
        if kind == "func":
            return self.call(value)
        raise Unsupported

    def call(self, name):
        arguments = []
        if not self.take(")"):
            while True:
                arguments.append(None if self.peek() == ("op", ",") else self.compare())
                if self.take(")"):
                    break
                if not self.take(","):
                    raise Unsupported
        if name in ("SUM", "AVERAGE", "MIN", "MAX", "COUNT", "PRODUCT"):
            numbers = []
            for argument in arguments:
                values = self.cells(argument) if isinstance(argument, Ref) else [self.number(argument)]
                numbers += [v for v in values if isinstance(v, float)]
            self.scale = max([self.scale, *map(abs, numbers)])
            if name == "COUNT":
                return float(len(numbers))
            if name == "AVERAGE" and not numbers:
                raise Unsupported
            if name == "PRODUCT":
                result = 1.0
                for number in numbers:
                    result *= number
                return result if numbers else 0.0
            return {"SUM": lambda: float(sum(numbers)), "AVERAGE": lambda: sum(numbers) / len(numbers),
                    "MIN": lambda: min(numbers, default=0.0), "MAX": lambda: max(numbers, default=0.0)}[name]()
        if name == "ABS" and len(arguments) == 1:
            return abs(self.number(arguments[0]))
        if name == "ROUND" and len(arguments) == 2:
            number, places = self.number(arguments[0]), int(self.number(arguments[1]))
            if abs(places) > 12 or abs(number) > 1e15:
                raise Unsupported
            return float(Decimal(f"{number:.15g}").quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP))
        if name == "IF" and 2 <= len(arguments) <= 3:
            test = self.single(arguments[0])
            if isinstance(test, str):
                raise Unsupported
            chosen = arguments[1] if test else arguments[2] if len(arguments) == 3 else False
            return 0.0 if chosen is None else chosen
        raise Unsupported
