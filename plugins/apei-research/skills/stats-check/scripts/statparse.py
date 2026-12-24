"""Finds reported statistics in text: t(28) = 2.20, p = .036; F(2, 45) = 3,21; p < 0,05; 95% CI [0.2, 0.6]; 48 of 160 (30%).

Points and commas as decimal marks, with or without the zero in front. Standard library only.
"""

import re
import unicodedata

_MAP = {**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2212\ufe63\uff0d", "-"), "\uab53": "χ", "\u03a7": "χ", "\u2a7d": "≤", "\u2a7e": "≥", "\u2264": "≤", "\u2265": "≥"}
_CACHE = {}


def flat(text):
    """The same text with one kind of minus, space, digit, and letter. Every position stays where it was."""
    if text.isascii():
        return text.replace("\n", " ").replace("\t", " ")
    out = []
    for char in text:
        if char not in _CACHE:
            plain = _MAP.get(char) or unicodedata.normalize("NFKC", char)
            _CACHE[char] = " " if char.isspace() else plain if len(plain) == 1 else char
        out.append(_CACHE[char])
    return "".join(out)


OP = r"(?P<{0}><=|>=|=<|=>|[=<>≤≥])"
_NUM = r"-?\s?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d])|\d*[.,]\d+|\d+)"
_EXP = r"(?:\s?(?:[x×·*]\s?10\s?\^?\s?\{?\s?-\s?\d{1,3}\}?|[eE]\s?-\s?\d{1,3}))?"
_NAME = (r"(?:χ[\s^_~{]{0,3}2[}^~]{0,2}|χ|[Cc]hi[\s_^{-]{0,2}2\}?|[Cc]hi[- ]?squared?|[Kk]i[- ]kare|[Xx][\s_^{~]{0,2}2[}^~]{0,2}|Q(?:[- _]?(?:within|between|[wbmsWBMS]))?|[tT]|F|r|[zZ])")
_WORD = r"(?:[- ]?(?:tests?|values?|statistics?|stat|ratio|değeri|testi|[Ww]ert)\b)?"
STAT = re.compile(r"(?<![\w.\\])(?P<name>" + _NAME + r")" + _WORD + r"[\s$*]*(?:_?\s?[(\[{]\s*(?P<inner>[^()\[\]{}]{1,40}?)\s*[)\]}]|(?P<sub>\d{1,3}(?:,\s?\d{1,4})?(?=\s*[=<>≤≥])))?\s*" + OP.format("op") + r"\s*(?P<value>" + _NUM + r")(?![\d%])(?!\s?%)")
_SIDES = r"(?:one|two|1|2)[- ]?(?:tailed|sided)"
P = re.compile(r"(?<![\w.\\])(?:" + _SIDES + r"\s+)?(?P<p>[pP])(?:(?P<adjusted>[\s_]?[_\s]\{?\(?(?:adj|corr|bonf|holm|fdr|fwe|tukey|perm|GG|HF)\w*\.?\)?\}?|adj)|[\s_-]?(?:values?|val|değeri|[Ww]ert)\b)?(?P<many>'?s)?\s*(?:\(\s*" + _SIDES + r"\s*\)|_\{?" + _SIDES + r"\}?)?[\s$]*"
               r"(?:" + OP.format("pop") + r"[\s$]*(?P<pvalue>10\s?\^?\s?\{?\s?-\s?\d{1,3}\}?|-?\d*[.,]\d+" + _EXP + r"|-?\d+" + _EXP + r"|n\.?\s?s\b\.?)(?!\d))")
NS = re.compile(r"(?<![\w.])n\.?\s?s\.?(?![\w.])")
_GAP = re.compile(r"[\s,;:()\[\]|$&]*(?:(?:and|with|ve|und)\s+)?")
_CI = r"(?:\d\d(?:[.,]\d)?\s?%?-?\s?)?(?:CI|CrI|HDI|GA|KI|confidence interval|güven aralığı)(?:s|_\w+|\s?\d\d%?)?\s*[=:]?\s*[(\[{]?\s*-?[\d.,]+\s*(?:[,;]|to\b|-|ile\b)\s*-?[\d.,]+\s*[)\]}]?"
_FILL = re.compile(_CI + r"|(?:partial\s|generalized\s|Cohen'?s?\s|Hedges'?\s|adjusted\s|kısmi\s)?(?P<what>[^\W\d][\w'’^{}~.-]{0,14}|[ηωεφR]\s?\^?\{?2\}?)\s?(?:\(\s*[^()=<>]{1,12}\s*\))?\s*(?P<fop><=|>=|[=<>≤≥≈±])\s*(?P<fvalue>" + _NUM + _EXP + r")(?:\s*[,;]\s*(?P<second>\d+(?:\.\d+)?)(?=\s*[,;)]))?%?")
_DF = re.compile(r"(?:df|d\.f\.|dof|DF)[12]?$|sd$")


class Number:
    """A printed number: every way to read it, half a unit of its last digit, and its text with a decimal point."""

    def __init__(self, text, comma=False, group=True):
        text = re.sub(r"\s", "", text)
        power = re.search(r"(?:[x×·*]10\^?\{?|[eE])(-?\d+)\}?$", text)
        if power:
            text = text[:power.start()]
        elif match := re.fullmatch(r"10\^?\{?(-\d+)\}?", text):
            power, text = match, "1"
        self.sign = -1 if text.startswith("-") else 1
        digits = text.lstrip("-")
        self.scale = 10.0 ** int(power.group(1)) if power else 1.0
        readings = []
        if "," in digits:
            whole = re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", digits)
            if whole and group and digits[0] != "0" and not (comma and digits.count(",") == 1):
                readings.append(digits.replace(",", ""))
            if digits.count(",") == 1 and "." not in digits:
                readings.append(digits.replace(",", "."))
            if not readings and re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d+", digits):
                readings.append(digits.replace(".", "").replace(",", "."))
            if comma and whole:
                readings.append(digits.replace(",", ""))
        elif digits.count(".") <= 1:
            readings.append(digits)
        self.texts = [("0" if r.startswith(".") else "") + r for r in dict.fromkeys(readings)]
        self.text = self.texts[0] if self.texts else ""

    def bounds(self, text=None):
        """(value, half a unit of the last digit)"""
        text = text or self.text
        return self.sign * float(text) * self.scale, 0.5 * 10.0 ** -len(text.partition(".")[2]) * self.scale

    @property
    def value(self):
        return self.bounds()[0]


class PValue:
    alpha = 0.05  # what "n.s." means

    def __init__(self, op, text, start, end, shown, comma=False, adjusted=False, many=False):
        self.op = {"<=": "≤", "=<": "≤", ">=": "≥", "=>": "≥"}.get(op, op)
        self.ns = bool(re.match(r"n", text))
        self.number = None if self.ns else Number(text, comma, group=False)
        self.start, self.end, self.shown, self.adjusted, self.many = start, end, " ".join(shown.split()), adjusted, many

    def significant(self, alpha):
        """True, False, or None when the text does not say."""
        if self.ns:
            return False
        value = self.number.value
        if self.op == "=":
            return None if value == alpha else value < alpha
        if self.op in "<≤":
            return True if value <= alpha else None
        return False if value >= alpha else None

    def fits(self, low, high):
        """Whether a p-value between low and high can be printed like this."""
        if self.ns:
            return high > self.alpha
        value, half = self.number.bounds()
        tiny = 1e-12 + high * 1e-9
        if self.op == "=":
            return low <= value + 2 * half + tiny and high >= value - half - tiny  # rounded, or cut off
        return low < value + tiny if self.op in "<≤" else high > value - tiny


class Result:
    __slots__ = ("kind", "name", "freedoms", "op", "value", "p", "start", "end", "shown", "total")

    def __init__(self, **fields):
        for name in self.__slots__:
            setattr(self, name, fields.get(name))


def kind_of(name):
    first = name[0]
    return "chi2" if first in "χcCkKxX" else {"T": "t", "Z": "z"}.get(first, first)


def freedoms(kind, inner, comma):
    """([degrees of freedom in every reading], N) from "28", "2, 45", "1, N = 90", "df = 28"; or (None, None)."""
    inner = re.sub(r"\b(?:df|sd|d\.f\.)\s*=?\s*", "", inner).strip()
    total = re.search(r"[,;]?\s*[Nn]\s*=\s*(\d[\d,.]*)\s*$", inner)
    if total:
        inner = inner[:total.start()].strip()
    size = int(re.sub(r"\D", "", total.group(1))) if total else None
    number = r"\d+(?:[.,]\d+)?"
    if kind == "F":
        for pattern in (rf"({number})\s*[;/|]\s*({number})", rf"(\d+(?:\.\d+)?)\s*,\s*(\d{{1,3}},\d{{3}}|\d+(?:\.\d+)?)", rf"(\d+,\d+)\s*,\s+(\d+(?:,\d+)?)", rf"(\d+)\s+(\d+)"):
            match = re.fullmatch(pattern, inner)
            if match:
                second = match.group(2)
                second = second.replace(",", "") if re.fullmatch(r"\d{1,3},\d{3}", second) and not comma else second.replace(",", ".")
                return [(float(match.group(1).replace(",", ".")), float(second))], size
        return None, size
    if re.fullmatch(r"\d+(?:\.\d+)?", inner):
        return [(float(inner),)], size
    if re.fullmatch(r"\d{1,3},\d{3}", inner) and not comma:
        return [(float(inner.replace(",", "")),)], size
    if re.fullmatch(r"\d+,\d+", inner) and comma:
        return [(float(inner.replace(",", ".")),)], size
    return None, size


def decimal_comma(text):
    """Whether the document writes 0,05."""
    commas = len(re.findall(r"[=<>≤≥]\s*-?\d*,\d{1,3}(?![\d,])", text))
    return commas > len(re.findall(r"[=<>≤≥]\s*-?\d*\.\d", text))


def p_values(text, comma):
    """Every p-value of a text."""
    found = [PValue(m["pop"], m["pvalue"], m.start("p"), m.end(), text[m.start("p"):m.end()], comma, bool(m["adjusted"]), bool(m["many"])) for m in P.finditer(text)]
    return [p for p in found if p.ns or p.number.texts]


def results(text, comma):
    """[Result] for every test statistic that is followed by a p-value, and the number that lacks its degrees of freedom."""
    found, bare, at = [], 0, 0
    while match := STAT.search(text, at):
        at = match.end()
        kind = kind_of(match["name"])
        inner = match["inner"] or (match["sub"] if match["name"] in ("t", "F") else None)
        if match["sub"] and match["name"] not in ("t", "F") and kind != "chi2":
            continue
        listed, total = freedoms(kind, inner, comma) if inner else (None, None)
        if inner and not listed and kind != "z":
            continue
        end, p, second = match.end(), None, []
        for _ in range(8):
            end = _GAP.match(text, end).end()
            if hit := P.match(text, end):
                p = PValue(hit["pop"], hit["pvalue"], hit.start("p"), hit.end(), text[hit.start("p"):hit.end()], comma, bool(hit["adjusted"]), bool(hit["many"]))
                end = hit.end()
                break
            if hit := NS.match(text, end):
                p = PValue("=", "ns", hit.start(), hit.end(), hit.group(), comma)
                end = hit.end()
                break
            fill = _FILL.match(text, end)
            if not fill or fill["what"] and STAT.match(text, end) and (fill["what"][0] in "tFχzZQ" or STAT.match(text, end)["inner"]):
                break
            if fill["what"] and _DF.match(fill["what"]):
                second.append(fill["fvalue"] + (", " + fill["second"] if fill["second"] else ""))
            end = fill.end()
        if p is None or not p.ns and not p.number.texts:
            continue
        link = text[match.end():p.start]
        if link.count(")") + link.count("]") > link.count("(") + link.count("["):
            continue  # "(r(229) = -.04), p = .015": the p-value stands outside the brackets and belongs to something else
        if kind == "z" and not p.ns and p.number.value >= 2:
            continue  # z = 2, p = 3 in a formula
        at = max(at, end)
        if not listed and kind != "z" and second:
            listed, total = freedoms(kind, ", ".join(second[:2] if kind == "F" else second[:1]), comma)
        if not listed and kind != "z":
            bare += 1
            continue
        value = Number(match["value"], comma)
        if value.texts:
            op = {"<=": "<", "=<": "<", "≤": "<", ">=": ">", "=>": ">", "≥": ">"}.get(match["op"], match["op"])
            found.append(Result(kind=kind, name=match["name"], freedoms=listed or [()], op=op, value=value, p=p, start=match.start(), end=p.end, shown=" ".join(text[match.start():p.end].split()), total=total))
    return found, bare


# ---------------------------------------------------------------- intervals, shares, sizes

_ESTIMATE = re.compile(r"(?<![\w.])(?P<what>a?[OHR]R|IRR|PR|[bBβgd]|beta|MD|SMD|ATE|[Mm]ean difference|difference|M_?\{?[Dd]iff\}?|ΔM|Δ|r|[Ee]stimate|[Ee]st\.?)\s*(?:=|:|of|was)?\s*(?P<value>" + _NUM + r")(?P<percent>\s?%)?")
_INTERVAL = re.compile(r"(?P<level>\d\d(?:[.,]\d)?)\s?%?-?\s?(?:CI|confidence interval|GA|güven aralığı|KI)(?:_\w+)?\s*[=:]?\s*[(\[{]?\s*(?P<low>-?\s?\d*[.,]?\d+)\s*(?P<between>,|;|to\b|-|ile\b)\s*(?P<high>-?\s?\d*[.,]?\d+)(?!\d)(?P<percent>\s?%)?")
RATIOS = {"OR", "HR", "RR", "IRR", "PR"}


def intervals(text, comma):
    """[(name, [estimates], low, high, level, start, end)] where estimates stand right before the interval. In "B = 2.4, SE = 0.4, beta = .47,
    95% CI [1.7, 3.1]" it belongs to the first of two, so all of them are returned, the nearest first."""
    found = []
    for match in _INTERVAL.finditer(text):
        near, end = [], match.start()
        for est in reversed(list(_ESTIMATE.finditer(text, max(0, match.start() - 160), match.start()))):
            if not _linked(text, est.end(), end):
                break
            end = est.start()
            if bool(est["percent"]) == bool(match["percent"]):
                near.append(est)
        low, high = Number(match["low"], comma), Number(match["high"], comma)
        values = [Number(est["value"], comma) for est in near]
        if values and low.texts and high.texts and all(v.texts for v in values):
            found.append((near[0]["what"].strip(), values, low, high, float(match["level"].replace(",", ".")), near[0].start(), match.end()))
    return found


def _linked(text, at, end):
    """Whether only standard errors, tests, and the like stand between two places."""
    for _ in range(7):
        at = _GAP.match(text, at).end()
        if at >= end:
            return True
        step = P.match(text, at) or STAT.match(text, at) or _FILL.match(text, at)
        if not step or re.match(r"(?:M|SD|Mean)\b", step.group()):
            return False
        at = step.end()
    return False


_COUNT, _TOTAL = r"(?P<count>\d{1,3}(?:[,.]\d{3})+|\d+)", r"(?P<total>\d{1,3}(?:[,.]\d{3})+|\d+)"
_SHARE = r"(?P<share>\d+(?:[.,]\d+)?)"
SHARES = (re.compile(rf"(?<![\d.,/-]){_COUNT}\s?(?:of|out of|/|von|sur)\s?(?:the\s|all\s|these\s|our\s)?{_TOTAL}(?![\d/.])(?:\s[^\W\d]+){{0,4}}\s?[(\[]\s?{_SHARE}\s?%\s?[)\],;]"),
          re.compile(rf"(?<![\d.,-]){_SHARE}\s?%\s?[(\[]\s?(?:n\s?=\s?)?{_COUNT}\s?(?:of|out of|/|von)\s?(?:the\s|all\s)?{_TOTAL}\s?[)\]]"),
          re.compile(rf"(?<![\d.,/-]){_TOTAL}\s(?:kişiden|katılımcıdan|öğrenciden|hastadan|kişinin|katılımcının|öğrencinin|hastanın)\s{_COUNT}(?:'?\w{{1,6}})?\s?[(\[]\s?%\s?{_SHARE}\s?[)\]]"))


def shares(text):
    """[(count, total, printed share, start, end)] for "48 of 160 (30%)" and "30% (48/160)"."""
    found = []
    for pattern in SHARES:
        for match in pattern.finditer(text):
            count, total = (int(re.sub(r"\D", "", match[name])) for name in ("count", "total"))
            if total and count <= total:
                found.append((count, total, match["share"].replace(",", "."), match.start(), match.end()))
    return found


_MEAN = re.compile(r"(?<![\w.])(?:M|Mean|mean|X̄|x̄|Ort\.?|ortalama)\s*=\s*(?P<mean>-?\d+[.,]\d+)")
_SD = re.compile(r"(?<![\w.])(?:SD|S\.D\.|s\.d\.|SS|Ss|std\.?)\s*=\s*(?P<sd>\d*[.,]\d+)")
_N = re.compile(r"(?<![\w.])[nN]\s*=\s*(?P<n>\d+)(?![\d.,]\d)")


def means(text):
    """[(mean, sd or "", n, start)] from one pair of brackets or one list: "M = 3.47, SD = 1.02, n = 19"."""
    found = []
    for match in _MEAN.finditer(text):
        end, sd, size = match.end(), "", None
        for _ in range(4):
            gap = re.compile(r"[\s,;]*").match(text, end).end()
            hit = _SD.match(text, gap) or _N.match(text, gap)
            if not hit:
                break
            if "sd" in hit.groupdict():
                sd = hit["sd"].replace(",", ".")
            else:
                size = int(hit["n"])
            end = hit.end()
        if size is None:  # n in front: "(n = 19, M = 3.47, SD = 1.02)"
            front = re.search(r"(?<![\w.])[nN]\s*=\s*(\d+)[\s,;]*$", text[max(0, match.start() - 20):match.start()])
            size = int(front.group(1)) if front else None
        if size:
            found.append((match["mean"].replace(",", "."), ("0" if sd.startswith(".") else "") + sd, size, match.start()))
    return found
