"""Finds figures (numbers, percentages, money, dates) in text and compares them.

A figure keeps every value it could mean: "1.234" is 1.234 or 1234, "03/04/2024" is in March or in April.
Standard library only.
"""

import re
from decimal import Decimal, InvalidOperation

SCALES = {"thousand": 3, "k": 3, "bin": 3, "tausend": 3, "mille": 3, "mil": 3, "million": 6, "millions": 6, "m": 6, "mn": 6, "mm": 6, "mio": 6, "milyon": 6, "millionen": 6, "millones": 6,
          "billion": 9, "billions": 9, "bn": 9, "b": 9, "milyar": 9, "milliarden": 9, "mrd": 9, "milliards": 9, "trillion": 12, "trillions": 12, "tn": 12, "trilyon": 12}
CURRENCY = {"$": "USD", "us$": "USD", "usd": "USD", "dollar": "USD", "dollars": "USD", "dolar": "USD", "€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR", "avro": "EUR", "£": "GBP", "gbp": "GBP",
            "pounds": "GBP", "sterlin": "GBP", "¥": "JPY", "jpy": "JPY", "yen": "JPY", "₺": "TRY", "try": "TRY", "tl": "TRY", "lira": "TRY", "₹": "INR", "inr": "INR", "rupees": "INR", "chf": "CHF", "cad": "CAD", "aud": "AUD", "cny": "CNY"}
MONTHS = {name: number for number, names in enumerate((
    "january jan ocak", "february feb şubat", "march mar mart", "april apr nisan", "may mayıs", "june jun haziran", "july jul temmuz", "august aug ağustos",
    "september sep sept eylül", "october oct ekim", "november nov kasım", "december dec aralık"), 1) for name in names.split()}
WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}

_MONTH = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b\.?"
_DATES = (
    (re.compile(r"(?<![\d.-])(\d{4})-(\d{2})(?:-(\d{2}))?(?![\d-])"), "ymd"),
    (re.compile(r"(?<![\d./])(\d{1,2})([./])(\d{1,2})\2(\d{4}|\d{2})(?![\d./])"), "either"),
    (re.compile(rf"(?<![\d.,])(\d{{1,2}})(?:st|nd|rd|th)?\.?(?:\s?[-\u2013]\s?\d{{1,2}}(?:st|nd|rd|th)?\.?)?\s+(?:of\s+)?({_MONTH})(?:,?\s+(\d{{4}}))?(?!\w)", re.I), "dmy"),
    (re.compile(rf"(?<!\w)({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?!\d|[.,]\d)(?:\s?[-\u2013]\s?\d{{1,2}}(?:st|nd|rd|th)?(?!\d))?(?:,?\s+(\d{{4}}))?(?!\w)", re.I), "mdy"),
    (re.compile(rf"(?<!\w)({_MONTH}),?\s+(\d{{4}})(?!\w)", re.I), "my"),
)
_GROUP = r"\d{1,3}(?:[ \u00a0\u202f\u2009]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:'\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)*"
_SYMBOL = r"US\$|[$€£¥₺₹]"
_SCALE = "|".join(sorted((s for s in SCALES if len(s) > 1 and s not in ("mm", "mil")), key=len, reverse=True))
_NUMBER = re.compile(
    rf"(?P<money>{_SYMBOL}|\b(?:USD|EUR|GBP|TRY|JPY|INR|CHF|CAD|AUD|CNY)\s?)?\s?(?P<percent>%|\by[üu]zde\s)?(?P<sign>(?<![\w)%\x01.])[-\u2212])?(?P<number>{_GROUP})"
    r"(?:(?P<tight>[kKmMbB]|bn|mn|tn)(?![\w])|(?P<space>[ \u00a0-]?)(?P<scale>" + _SCALE + r")\.?(?!\w))?"
    r"(?:\s?(?P<after>%|percentage points?|percent(?:age)?\b|per\s+cent\b|pct\b|pp\b|" + _SYMBOL + r"|(?:USD|EUR|GBP|TRY|JPY|INR|TL|dollars?|dolar|euros?|avro|pounds|lira|yen|rupees)\b))?", re.I)
_LABEL = re.compile(
    r"(?:\b(?:fig(?:ure|s)?|table|tab|section|sec|chapter|ch|appendix|page|pages|pp?|step|part|phase|vol(?:ume)?|issue|no|nr|item|question|version|release|python|node(?:\.js)?|java|php|ruby|windows|ios|android|level|tier|type|"
    r"by|licen[sc]e|rule|article|art|clause|equation|eq|line|lines|row|day|week|round|grade|class|room|iso|rfc|ieee|http|port|şekil|tablo|bölüm|sayfa|madde|s)\.?:?|§|#|№)\s*(?:[\d.]+\s*(?:[-\u2013,&]|and|to)\s*)*$|\bper\s$", re.I)

_ATTACHED_BEFORE = re.compile(r"[A-Za-z_]$|\b(?:19|20)\d\d[-\u2013/]$|[A-Za-z]-$|[\w)]/$|\d[:.]$|\[$|\x01$|#$")
_ATTACHED_AFTER = re.compile(r"[A-Za-z_\]\x01]|[:/]\d|-(?:digit|bit|char)")
_UNIT = re.compile(r"(?:x|ms|s|kg|km|cm|mm|nm|m|g|mg|[KMGT]i?B|h|min|[kMG]?Hz|[kMG]?W|[kMG]?Wh)\b(?!\x01)")


class Figure:
    __slots__ = ("kind", "values", "unit", "start", "end", "text", "scaled", "date")

    def __init__(self, kind, values, unit, start, end, text, scaled=False, date=None):
        self.kind, self.values, self.unit = kind, values, unit
        self.start, self.end, self.text, self.scaled, self.date = start, end, text, scaled, date


def parse_number(text):
    """[(value, decimals)] for every way to read the digits."""
    text = re.sub(r"[ \u00a0\u202f\u2009']", "", text)
    marks = [c for c in text if c in ".,"]
    readings = set()
    try:
        if not marks:
            readings.add((Decimal(text), 0))
        elif len(set(marks)) == 2 and marks.count(marks[-1]) == 1:
            point = max(text.rfind("."), text.rfind(","))
            whole, part = re.sub(r"[.,]", "", text[:point]), text[point + 1:]
            readings.add((Decimal(f"{whole}.{part}"), len(part)))
        elif len(set(marks)) == 1:
            parts = text.split(marks[0])
            grouped = all(len(p) == 3 for p in parts[1:]) and 1 <= len(parts[0]) <= 3 and parts[0] != "0"
            if grouped:
                readings.add((Decimal("".join(parts)), 0))
            if len(parts) == 2 and not (grouped and marks[0] == ","):
                readings.add((Decimal(f"{parts[0]}.{parts[1]}"), len(parts[1])))
    except InvalidOperation:
        pass
    return sorted(readings)


def dates(text):
    """[(start, end, [(year, month, day)])]; an unknown part is None."""
    found, taken = [], []
    for pattern, order in _DATES:
        for match in pattern.finditer(text):
            if any(s < match.end() and match.start() < e for s, e in taken):
                continue
            g = match.groups()
            if re.search(r"(?<!\w)(?:may|mar|mart|dec|sep)\b", match.group()):  # "it may 12 times", not the month
                continue
            if order == "ymd":
                options = [(int(g[0]), int(g[1]), int(g[2]) if g[2] else None)]
            elif order == "either":
                year = int(g[3]) + (2000 if len(g[3]) == 2 else 0)
                options = [(year, int(g[2]), int(g[0]))] + ([(year, int(g[0]), int(g[2]))] if g[1] == "/" else [])
            elif order == "dmy":
                options = [(int(g[2]) if g[2] else None, _month(g[1]), int(g[0]))]
            elif order == "mdy":
                options = [(int(g[2]) if g[2] else None, _month(g[0]), int(g[1]))]
            else:
                options = [(int(g[1]), _month(g[0]), None)]
            options = [o for o in options if 1 <= (o[1] or 0) <= 12 and (o[2] is None or 1 <= o[2] <= 31) and (o[0] is None or 1000 <= o[0] <= 2200)]
            if options:
                found.append((match.start(), match.end(), options))
                taken.append(match.span())
    return found


def _month(name):
    return MONTHS.get(name.lower().rstrip("."), 0)


def scan(text, source=False):
    """The figures of a text. In a draft, numbers that only label something ("Table 3", "v2.1", "[12]") are left out;
    with source=True everything is kept, because more evidence cannot cause a false alarm."""
    found = []
    masked = re.sub(r"https?://\S+|www\.\S+|\b[\w./-]*[_/][\w./-]*\.[A-Za-z]\w{1,5}\b|\b10\.\d{4,9}/\S+|\S+@\S+\.\w+|\ue000\d+\ue001", lambda m: "\x01" * len(m.group()), text)
    for start, end, options in dates(masked):
        found.append(Figure("date", [], "", start, end, text[start:end], date=options))
        masked = masked[:start] + "\x01" * (end - start) + masked[end:]
    for match in _NUMBER.finditer(masked):
        start, end = match.start("number"), match.end()
        before, after = masked[max(0, start - 80):start], masked[end:end + 80]  # a copy of the whole text for each number would be quadratic
        readings = parse_number(match.group("number"))
        if not readings:
            continue
        tight, scale, tail = match.group("tight"), match.group("scale"), (match.group("after") or "").lower()
        symbol = (match.group("money") or "").strip().lower()
        if tight and not symbol and tight in ("m", "b", "M", "B", "k") and not source and tight.islower() and tight != "k":
            tight, end, after = None, match.end("number"), masked[match.end("number"):match.end("number") + 80]  # "5m" is five metres
        if tight and not symbol and re.search(r"[A-Za-z]$", before):
            continue  # B2B
        percent = match.group("percent") or tail in ("%", "percent", "percentage", "pct") or tail.startswith("per")
        percent = percent or not tail and bool(re.match(r"\s?[-\u2013]\s?\d+(?:[.,]\d+)?\s?(?:%|per ?cent)", after))
        points = tail.startswith("percentage point") or tail == "pp"
        money = CURRENCY.get(symbol) or CURRENCY.get(tail)
        if not source and not (percent or money or scale or tight):
            if re.match(r"0\d", match.group("number")) and "." not in match.group("number") or re.match(r"\s*(?:International|Unported)\b", after):
                continue  # a code such as 0880, the version of a license
            if _ATTACHED_BEFORE.search(before) or _LABEL.search(before[-40:]) or _ATTACHED_AFTER.match(after) and not _UNIT.match(after):
                continue
        power = SCALES.get((scale or tight or "").lower().rstrip("."), 0) if scale or tight else 0
        factor = Decimal(10) ** power
        sign = -1 if match.group("sign") else 1
        values = [(value * factor * sign, Decimal(10) ** -places * factor) for value, places in readings]
        kind = "points" if points else "percent" if percent else "money" if money else "number"
        plain = kind == "number" and not power
        if plain and re.fullmatch(r"(?:1[5-9]|20)\d\d", match.group("number")) and not re.match(r"\s?(?:[a-zçğıöşü]+s\b)", after):
            kind = "year"
        begin = min(x for x in (match.start("money"), match.start("percent"), match.start("sign"), start) if x >= 0)
        found.append(Figure(kind, values, money or "", begin, end, text[begin:end].strip(), bool(power)))
    if source:
        found += _spelled(masked)
    return sorted(found, key=lambda f: f.start)


_PLAIN = re.compile(r"\s*([-\u2212]?)(\d+(?:[.,]\d+)*)\s*(%?)\s*")


def plain_cell(cell):
    """The figure of a table cell that holds only a number, or None."""
    match = _PLAIN.fullmatch(cell)
    readings = parse_number(match.group(2)) if match else None
    if not readings:
        return None
    sign = -1 if match.group(1) else 1
    return Figure("percent" if match.group(3) else "number", [(v * sign, Decimal(10) ** -p) for v, p in readings], "", 0, 0, cell.strip())


def plain_value(cell):
    """The number in a cell for a column total."""
    if len(cell) < 25 and re.fullmatch(r"-?\d+(?:\.\d+)?", cell):
        return Decimal(cell)
    figure = plain_cell(cell)
    return figure.values[-1][0] if figure else None


def cell_figures(cell):
    if " " not in cell and (len(cell) > 24 and re.search(r"[A-Za-z]{2}", cell) or not re.search(r"\d", cell)):
        return []  # a word, a hash, or an id
    figure = plain_cell(cell)
    return [figure] if figure else scan(cell, source=True)


_NUMBER_WORD = "(?:" + "|".join([*WORDS, *TENS, "hundred", "thousand", "million", "billion"]) + ")"
_SPELLED = re.compile(rf"\b(?:an?\s+(?=hundred|thousand|million|billion))?{_NUMBER_WORD}(?:(?:\s+and\s+|[\s-]+){_NUMBER_WORD})*(\s+and\s+a\s+half)?\b", re.I)


def _spelled(text):
    """Numbers written as words, so that "eleven" in a source supports "11" in the draft."""
    found = []
    for match in _SPELLED.finditer(text):
        words = [w for w in re.findall(r"[a-z]+", match.group().lower()) if w in WORDS or w in TENS or w in ("hundred", "thousand", "million", "billion")]
        total = part = 0
        singles, years = [], []
        for word in words:
            if word in WORDS or word in TENS:
                value = WORDS.get(word, TENS.get(word))
                if part % 100 and (value >= 10 or part % 10):  # "nineteen ninety", "two or three" without the "or"
                    years.append(part)
                    singles.append(total + part)
                    part = 0
                part += value
            elif word == "hundred":
                part = (part or 1) * 100
            else:
                total += (part or 1) * {"thousand": 1000, "million": 10 ** 6, "billion": 10 ** 9}[word]
                part = 0
        values = {Decimal(total + part), *map(Decimal, singles)}
        if years and 10 <= years[0] <= 20:
            values.add(Decimal(years[0] * 100 + part))
        if match.group(1):
            values = {v + Decimal("0.5") for v in values}
        found += [Figure("number", [(v, Decimal(1))], "", match.start(), match.end(), match.group()) for v in sorted(values)]
    return found


def same_kind(draft, source):
    """Whether two figures can state the same thing: a bare number in a table may be a percentage or an amount."""
    if draft.kind == source.kind:
        return draft.kind != "money" or draft.unit == source.unit
    bare = ("number", "year")
    return source.kind in bare or draft.kind in bare and source.kind in ("percent", "money", "points", *bare)


def match_values(draft, source, slack=Decimal(0)):
    """'exact', 'rounded', 'cut' (digits dropped instead of rounded), or None."""
    best = None
    for value, step in draft.values:
        for other, _ in source.values:
            for candidate in (other, other * 100) if draft.kind in ("percent", "points") and source.kind == "number" and abs(other) <= 1 else (other,):
                if value == candidate or draft.kind != "number" and value == -candidate:
                    return "exact"
                gap = abs(abs(value) - abs(candidate))
                if draft.scaled or step < 1 or draft.kind in ("percent", "points", "money") or abs(value) >= 100 and candidate != candidate.to_integral_value():
                    if gap <= step / 2 and gap < abs(value or 1) / 2:
                        best = "rounded"
                    elif gap < step and abs(value) < abs(candidate) and gap < abs(value or 1) / 5 and best is None:
                        best = "cut"
                if slack and gap <= abs(candidate) * slack:
                    best = "rounded"
    return best


def dates_agree(draft, source):
    return any(all(a is None or b is None or a == b for a, b in zip(x, y)) and (x[2] is None or y[2] is not None) and (x[1] is None or y[1] is not None)
               for x in draft for y in source)
