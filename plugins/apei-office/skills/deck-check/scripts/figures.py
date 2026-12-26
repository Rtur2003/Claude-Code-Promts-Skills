"""Numbers on slides: which metric they belong to, and whether sums and percentages add up.

Two figures are compared only when label, period, and unit are the same, and rounding is allowed for:
"$4.2M" and "4,213,000" agree. Whatever cannot be tied to one label stays out.
"""

import re
from decimal import Decimal

from facts import figure_values, turkish_lower

SCALES = {"k": 10**3, "thousand": 10**3, "tausend": 10**3, "tsd": 10**3, "bin": 10**3, "m": 10**6, "mm": 10**6, "mn": 10**6, "mio": 10**6, "million": 10**6, "millions": 10**6, "millionen": 10**6, "milyon": 10**6,
          "b": 10**9, "bn": 10**9, "billion": 10**9, "billions": 10**9, "mrd": 10**9, "milliarden": 10**9, "milyar": 10**9, "trillion": 10**12, "trilyon": 10**12}
CURRENCY = r"US\$|[$\u20ac\u00a3\u20ba\u20b9]|\b(?:USD|EUR|GBP|TRY|TL|CHF|CAD|AUD|INR)\b"
SAME = {"US$": "$", "USD": "$", "EUR": "\u20ac", "GBP": "\u00a3", "TL": "\u20ba", "TRY": "\u20ba", "INR": "\u20b9"}
VALUE = re.compile(rf"(?P<money>{CURRENCY})?\s?(?P<sign>[-\u2212+]|\((?=[^()]*\)))?\s?(?P<money2>{CURRENCY})?\s?(?P<percent1>%)?(?<![\w.,])(?P<figure>\d[\d.,]*\d|\d)\)?\s?(?:(?P<scale>{'|'.join(sorted(SCALES, key=len, reverse=True))})\b\.?)?\s?(?P<after>%|percent\b|{CURRENCY})?", re.I)
ROUGH = re.compile(r"(?:[~\u2248<>\u2264\u2265+]|\b(?:about|around|approx\w*|circa|ca\.?|over|under|above|below|nearly|almost|more than|less than|at least|at most|up to|from|between|yakla\u015f\u0131k|fazla|en az|\u00fczeri\w*|rund|etwa|\u00fcber|bis zu)\.?)\s*$", re.I)
PERIOD = re.compile(r"\b(?:FY\s?'?\d{2,4}|(?:19|20)\d\d(?:\s?[/-]\s?\d{2,4})?|[QH][1-4]|Q[1-4]|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?|ytd|mtd|week \d+|month \d+|year \d+|day \d+|phase \d+|before|after|baseline|today|now|then|previous|prior|current|last|next)\b|['\u2019]\d\d\b", re.I)
FILLER = set("the a an of in on at for to our your its their and is was were are be with by as this that we have has had de la le und der die das ve ile bir i\u00e7in olan".split())
TOTAL = re.compile(r"\s*(?:grand |overall |sub-?)?(?:total|sum|totals)\s*:?\s*$|\s*(?:genel |ara )?toplam\s*:?\s*$|\s*(?:gesamt(?:summe)?|summe|zwischensumme|insgesamt)\s*:?\s*$|\s*total(?:e|es)?\s*:?\s*$", re.I)
SUBTOTAL = re.compile(r"\s*(?:sub-?total|ara toplam|zwischensumme)", re.I)
NOT_ADDED = re.compile(r"%|\b(?:avg|average|mean|median|rate|ratio|growth|margin|price|score|change|index|cagr|yoy|per|unit|rank|weight|accuracy|precision|recall|f1|roi|days?|date|year|ortalama|oran\w*|fiyat\w*|birim|art\u0131\u015f|b\u00fcy\u00fcme|schnitt|preis|anteil|share|id|no|nr)\b|\u00f8|\bp\.?p\.?\b", re.I)
SHARE = re.compile(r"\b(?:share|mix|allocation|split|distribution|breakdown|composition|weight(?:ing)?s?|proportion|% of|pay\u0131?|da\u011f\u0131l\u0131m\u0131?|a\u011f\u0131rl\u0131k|anteil|verteilung|aufteilung)\b", re.I)
SCALED = re.compile(r"\b(?:in|\u00d7|x)\s?(?:thousands?|millions?|billions?|k|m|mn|bn|tsd|mio|bin|milyon)\b|[$\u20ac\u00a3\u20ba]\s?(?:k|m|mm|mn|bn|b|000)\b|\((?:k|m|mn|bn)\)|['\u2019]000|\b000s?\b", re.I)


class Figure:
    """`step` is the last place that is shown: 0.1 million for 4.2M. `unit` is '%', a currency sign, or ''. `about`: the title of its chart."""
    __slots__ = ("value", "step", "unit", "text", "start", "end", "plain", "about")

    def __init__(self, value, step, unit, text, start, end, plain, about=""):
        self.value, self.step, self.unit, self.text, self.start, self.end, self.plain, self.about = value, step, unit, text, start, end, plain, about

    def agrees(self, other):
        """True when both can be the same number, rounded differently."""
        return abs(self.value - other.value) <= max(self.rough(), other.rough()) / 2

    def rough(self):
        """1,200 may stand for 1,234; 1,234 stands for itself."""
        step = self.step
        while self.value and step < abs(self.value) and self.value % (step * 10) == 0:
            step *= 10
        return step if step > self.step else self.step


def figures(text, comma=False):
    """Every quantity in a text. Years, dates, phone numbers, and versions are left out."""
    result = []
    for match in VALUE.finditer(text):
        raw, scale = match["figure"].rstrip(".,"), (match["scale"] or "")
        if scale in ("m", "b", "M", "B", "MM", "K", "k", "mm") and scale in ("m", "b", "mm") and not (match["money"] or match["money2"]):
            continue  # 5 m is a length
        values = figure_values(raw)
        if not values:
            continue
        # "5.000" is five thousand in a deck that writes 1.234,5 and five in one that writes 1,234.5
        value = max(values) if len(values) == 1 or ("." if comma else ",") in raw and not raw.startswith("0") else min(values)
        end = match.start() + len(match.group().rstrip())
        before, after = text[:match.start()], text[end:]
        unit = "%" if match["percent1"] or (match["after"] or "").lower() in ("%", "percent") else SAME.get((match["money"] or match["money2"] or match["after"] or "").upper(), match["money"] or match["money2"] or match["after"] or "")
        if re.match(r"[\w/:]|[.,-]\d|\s?[x\u00d7]\b", after) or re.search(r"[\w/:#]$|\d[-\u2013.]$", before):
            continue
        if not unit and not scale and re.fullmatch(r"(?:19|20)\d\d", raw):
            continue
        whole = value == max(values) and len(values) == 2 or not re.search(r"[.,]", raw) or len(re.split(r"[.,]", raw)[-1]) == 3 and len(re.findall(r"[.,]", raw)) >= 1 and value == int(value) and len(values) == 1
        decimals = 0 if whole else len(re.split(r"[.,]", raw)[-1])
        times = SCALES.get(scale.lower(), 1)
        negative = match["sign"] and match["sign"] in "-\u2212("
        result.append(Figure((-value if negative else value) * times, Decimal(10) ** -decimals * times, unit, " ".join(match.group().split()), match.start(), end, not scale and not decimals))
    return result


def label_key(text):
    """(content words, periods) of a label, or None when it holds no word that says what is counted."""
    low = turkish_lower(text) if re.search("[\u0131\u0130\u011f\u015f]", text) else text.lower()
    periods = frozenset(re.sub(r"[\s'\u2019]", "", p).removeprefix("fy").removeprefix("20") for p in PERIOD.findall(low))
    rest = PERIOD.sub(" ", low)
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[^\W\d_][\w&'-]*", rest)]
    words = tuple(sorted({w for w in words if w not in FILLER}))
    return (words, periods) if any(len(w) > 1 for w in words) else None


def only_figure(text, comma=False):
    """The single figure of a text such as '$4.2M' or '+12%', or None."""
    found = figures(text, comma)
    return found[0] if len(found) == 1 and not re.search(r"\w", text[:found[0].start] + text[found[0].end:]) and not ROUGH.search(text[:found[0].start]) and not text.rstrip().endswith("+") else None


COLON = re.compile(r"^\s*(?P<label>[^:=]{3,60}?)\s*[:=]\s*(?P<rest>.{1,40})$")
LABELLED = re.compile(r"^\s*(?P<label>[^:=]{3,60}?)\s*(?:\s[-\u2013\u2014]\s|\s(?:is|was|of|reached|totaled|totalled|amounts to|stands at)\s)\s*(?P<rest>.{1,40})$")


def labelled(text, comma=False):
    """(label, Figure) of 'Revenue 2025: $4.2M', or None."""
    match = COLON.match(text) or LABELLED.match(text)
    if not match or re.search(r"\d", PERIOD.sub("", match["label"])):
        return None
    rest = re.sub(r"\s*\((?:[^()]*)\)\s*$", "", match["rest"]).rstrip(" .;")
    figure = only_figure(rest, comma)
    if figure is None or not (figure.unit or figure.value >= 10 or figure.step < 1):
        return None
    return match["label"], figure


METRIC = (r"revenues?|sales|turnover|arr|mrr|profits?|income|ebitda|ebit|margins?|earnings|loss(?:es)?|costs?|expenses?|spend(?:ing)?|budget|funding|investment|valuation|market size|tam|sam|som|headcount|employees|staff|customers|users|clients|subscribers|"
          r"visitors|orders|units|conversion rate|churn(?: rate)?|retention(?: rate)?|growth(?: rate)?|market share|nps|roi|accuracy|population|respondents|participants|"
          r"ciro|gelir|k\u00e2r|kar marj\u0131|sat\u0131\u015flar|maliyet|b\u00fct\u00e7e|m\u00fc\u015fteri say\u0131s\u0131|\u00e7al\u0131\u015fan say\u0131s\u0131|umsatz|gewinn|kosten|mitarbeiter|kunden")
SENTENCE = re.compile(rf"(?P<label>(?:[^\W\d_][\w&'-]*\s){{0,2}}\b(?:{METRIC})\b(?:\s(?:in|for)\s(?:FY\s?)?(?:Q[1-4]\s)?(?:19|20)\d\d)?)\s(?:of|was|were|is|are|reached|reaches|hit|(?:grew|rose|fell|dropped|increased|decreased|climbed) to|stands? at|totall?ed|came to)\s(?P<rest>[^\s](?:[^.;]|\.(?=\d)){{0,60}})", re.I)


def sentence_facts(text, comma=False):
    """[(label, Figure)] of 'annual revenue reached $4.2M in 2025'."""
    result, match, at = [], None, 0
    while match := SENTENCE.search(text, at):
        at = match.start("rest")  # "revenue reached $4.5M and churn fell to 4%" holds two
        found = figures(match["rest"], comma)
        if not found or found[0].start > 1 or ROUGH.search(match["rest"][:found[0].start]) or not (found[0].unit or found[0].value >= 10):
            continue
        behind = match["rest"][found[0].end:]
        period = re.match(r"\s(?:in|for|by|during)\s((?:FY\s?)?(?:Q[1-4]\s)?(?:19|20)\d\d|[QH][1-4]\b)", behind, re.I)
        if re.match(r"\s*(?:per\b|/|to\b|[-\u2013]|\+|or\b|a (?:day|week|month|year)\b)", behind) or not period and re.match(r"\s(?:in|for|from|among|by|at|on|with|of)\s", behind):
            continue  # "revenue of $5M in Germany": the rest belongs to the label, and it can be anything
        words = match["label"].split()
        while words and words[0].lower() in FILLER | {"with", "where", "then", "so", "but", "while", "when", "if"}:
            words.pop(0)
        result.append((" ".join(words) + (" " + period[1] if period else ""), found[0]))
    return result


def is_label(text):
    return 3 <= len(text) <= 48 and len(text.split()) <= 6 and bool(re.search(r"[^\W\d_]{2}", text)) and not figures(PERIOD.sub("", text)) and not re.search(r"[.!?:;]\s*$|https?:|@", text)


# --- tables ------------------------------------------------------------------------------------------------

def grid(rows):
    width = max(map(len, rows), default=0)
    return [[(cell or "").strip() for cell in row] + [""] * (width - len(row)) for row in rows]


def within(difference, cells, total, scaled):
    """(it adds up, it could be rounding) for a difference between the parts and the total."""
    if not difference:
        return True, False
    rounding = (sum(c.step for c in cells) + total.step) / 2
    exact = all(c.plain and c.step == 1 for c in [*cells, total]) and not scaled
    return abs(difference) <= rounding and not exact, abs(difference) <= rounding


def wrong_totals(rows, comma=False):
    """[(what, expected, shown, sure)] for total rows and total columns whose parts do not add up."""
    rows = grid(rows)
    if len(rows) < 3:
        return []
    header, scaled = rows[0], bool(SCALED.search(" ".join(map(" ".join, rows))))
    result = down(rows, header, scaled, comma)
    turned = [list(column) for column in zip(*rows)]
    if TOTAL.match(header[-1]) and len(header) > 3:
        result += down([[row[0], *row[1:]] for row in turned], turned[0], scaled, comma, across=True)
    return result


def down(rows, header, scaled, comma, across=False):
    totals = [i for i, row in enumerate(rows) if i and TOTAL.match(row[0])]
    if not totals:
        return []
    last, found, good = totals[-1], [], 0
    if last < 3 or SUBTOTAL.match(rows[last][0]) or any(row[0].strip() == "" and any(row) for row in rows[1:last]):
        return []
    for column in range(1, len(header)):
        if NOT_ADDED.search(header[column]):
            continue
        cells = [(i, only_figure(rows[i][column], comma)) for i in range(1, last)]
        total = only_figure(rows[last][column], comma)
        empty = [i for i, c in cells if c is None and rows[i][column].strip(" -\u2013\u2014") and not re.fullmatch(r"(?i)n/?a|tbd|x", rows[i][column].strip())]
        parts = [(i, c) for i, c in cells if c is not None]
        if total is None or empty or len(parts) < 2 or any(c.unit != total.unit and c.unit and total.unit for _, c in parts) or total.unit == "%":
            continue
        plain, marks = [c for i, c in parts if i not in totals], [c for i, c in parts if i in totals]
        sums = [sum(c.value for c in plain)]
        negative = [c for i, c in parts if i not in totals and re.search(r"\b(?:less|minus|cost|costs|expenses?|discount|tax|deductions?|gider\w*|indirim|abz\u00fcglich)\b", rows[i][0], re.I)]
        if negative:
            sums += [sums[0] - 2 * sum(c.value for c in negative), sum(c.value if c not in negative else -abs(c.value) for c in plain)]
        if marks:
            behind = [c for i, c in parts if i > max(t for t in totals if t < last)]
            sums += [sum(c.value for c in marks), sum(c.value for c in marks) + sum(c.value for c in behind), sum(c.value for c in behind)]
        checks = [within(total.value - s, plain, total, scaled) for s in sums]
        if any(ok for ok, _ in checks):
            good += 1
            continue
        values = [c.value for c in plain]
        if any(abs(total.value - v) <= total.step for v in (max(values), min(values), sum(values) / len(values))) or not total.value:
            continue  # the largest or the average, called a total
        near = abs(total.value - sums[0]) <= abs(sums[0]) / 4
        found.append((header[column] or f"column {column + 1}", sums[0], total, near, checks[0][1], len(plain)))
    return [(name, expected, total, (near or good) and not rounding, count, across) for name, expected, total, near, rounding, count in found if near or good]


def wrong_shares(rows, comma=False):
    """[(column, sum, says 100)] where percentages of a whole do not make 100."""
    rows, result = grid(rows), []
    if len(rows) < 4:
        return []
    for column in range(1, len(rows[0])):
        body = [row for row in rows[1:] if not TOTAL.match(row[0])]
        total = next((only_figure(row[column], comma) for row in rows[1:] if TOTAL.match(row[0])), None)
        cells = [only_figure(row[column], comma) for row in body]
        if any(c is None or c.unit != "%" or c.value < 0 for c in cells) or len(cells) < 3:
            continue
        whole = total is not None and total.unit == "%" and total.value == 100
        if not whole and not SHARE.search(rows[0][column]):
            continue
        added = sum(c.value for c in cells)
        if abs(added - 100) > sum(c.step for c in cells) / 2 and (whole or 50 < added < 150):
            result.append((rows[0][column] or f"column {column + 1}", added, whole, len(cells)))
    return result
