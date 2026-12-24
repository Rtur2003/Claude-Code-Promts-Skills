"""Says what one cell is: a number in one of the usual notations, a date and its order, an amount with a unit, or text.

Standard library only, Python 3.10 or newer.
"""

import re
import unicodedata
from datetime import date

MISSING = {"na", "n/a", "#n/a", "nan", "null", "none", "nil", "?", "-", "--", "---", ".", "..", "missing", "unknown", "undefined", "not available", "yok", "boş", "bos", "bilinmiyor", "k.a.", "\\n", "(null)", "<na>", "(blank)"}
READ_AS_EMPTY = {"na", "n/a", "#n/a", "nan", "null", "none", "<na>"}  # what pandas turns into a gap without being asked
TRUE_FALSE = {"true": "true/false", "false": "true/false", "yes": "yes/no", "no": "yes/no", "y": "y/n", "n": "y/n", "evet": "evet/hayır", "hayır": "evet/hayır", "t": "t/f", "f": "t/f"}
SHEET_ERROR = re.compile(r"#(?:REF!|DIV/0!|VALUE!|NAME\?|NUM!|NULL!|SPILL!|CALC!|BA[ŞS]V!|SAYI/0!|DE[ĞG]ER!|AD\?|YOK|WERT!|BEZUG!|NV)\Z|#{4,}\Z")
_INT = re.compile(r"[-+]?\d+\Z")
_PLAIN = re.compile(r"[-+]?\d*\.\d+\Z")
_COMMA = re.compile(r"[-+]?\d+,\d+\Z")
_ONE_GROUP = re.compile(r"[-+]?[1-9]\d{0,2}([.,])\d{3}\Z")
_GROUPS = re.compile(r"[-+]?[1-9]\d{0,2}(?:([.,])\d{3})(?:\1\d{3})+\Z")
_FULL_COMMA = re.compile(r"[-+]?[1-9]\d{0,2}(?:\.\d{3})+,\d+\Z")
_FULL_POINT = re.compile(r"[-+]?[1-9]\d{0,2}(?:,\d{3})+\.\d+\Z")
_SPACED = re.compile(r"[-+]?[1-9]\d{0,2}(?:[ \u00a0\u202f']\d{3})+(?:[.,]\d+)?\Z")
_SCIENCE = re.compile(r"[-+]?\d+(?:[.,]\d+)?[eE][-+]?\d+\Z")
UNITS = {"kg": "kg", "g": "g", "gr": "g", "mg": "mg", "lb": "lb", "lbs": "lb", "oz": "oz", "ton": "t", "cm": "cm", "mm": "mm", "m": "m", "km": "km", "ft": "ft", "inch": "in", "in": "in", "mi": "mi", "miles": "mi", "yd": "yd", "l": "l", "lt": "l",
         "ml": "ml", "cl": "cl", "gal": "gal", "°c": "°C", "°f": "°F", "kwh": "kWh", "mwh": "MWh", "kb": "KB", "mb": "MB", "gb": "GB", "tb": "TB", "ms": "ms", "sec": "s", "min": "min", "mins": "min", "hr": "h", "hrs": "h", "hours": "h", "days": "d",
         "%": "%", "₺": "TRY", "tl": "TRY", "try": "TRY", "$": "$", "usd": "$", "us$": "$", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP", "¥": "¥", "jpy": "¥", "chf": "CHF"}
MONEY = {"TRY", "$", "EUR", "GBP", "¥", "CHF"}
_WITH_UNIT = re.compile(r"([^\d\s.,+-]{0,3})\s?([-+]?\d[\d.,]*)\s?([^\d\s.,+-]{0,5})\.?\Z")
MONTHS = {name: number for number, names in enumerate(("jan oca ocak january", "feb şub şubat february", "mar mart march", "apr nis nisan april", "may mayıs", "jun haz haziran june", "jul tem temmuz july", "aug ağu ağustos august",
                                                       "sep sept eyl eylül september", "oct eki ekim october", "nov kas kasım november", "dec ara aralık december"), 1) for name in names.split()}
_ISO = re.compile(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})(?:[T ]\d{1,2}:\d\d.*)?\Z")
_LOCAL = re.compile(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})(?:,? \d{1,2}:\d\d.*)?\Z")
_WORDS = re.compile(r"(\d{1,2})[ .-]+([^\W\d]{3,9})\.?,?[ .-]+(\d{4}|\d{2})(?: .*\d:\d\d.*)?\Z|([^\W\d]{3,9})\.? (\d{1,2}),? (\d{4})\Z")
SHEET_DATE = re.compile(r"(?:\d{1,2}[-.](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Oca|Şub|Nis|Haz|Tem|Ağu|Eyl|Eki|Kas|Ara)|(?:Mar|Sep|Dec|Oct|Eyl|Eki)-\d{2})\Z")


def possible(year, month, day):
    try:
        date(year, month, day)
        return True
    except ValueError:
        return False


def as_date(text):
    """(kind, year, first, second, separator) or None. Kinds: ymd, dmy, mdy, either, words, impossible."""
    if not (6 <= len(text) <= 40) or not text[-1].isdigit() and not text[0].isdigit():
        return None
    if match := _ISO.match(text):
        year, month, day = int(match[1]), int(match[3]), int(match[4])
        if month > 12 and possible(year, day, month):
            return ("ydm", year, day, month, match[2])
        return ("ymd" if possible(year, month, day) else "impossible", year, month, day, match[2])
    if match := _LOCAL.match(text):
        one, two, year = int(match[1]), int(match[3]), int(match[4])
        if match[2] == "." and len(match[4]) == 2 and not (one <= 31 and two <= 12):
            return None  # a version or a chapter number
        year += (2000 if year < 70 else 1900) if len(match[4]) == 2 else 0
        as_day, as_month = possible(year, two, one), possible(year, one, two)
        kind = "either" if as_day and as_month and one != two else "dmy" if as_day else "mdy" if as_month else "impossible"
        if one == two and as_day:
            kind = "same"
        if kind == "impossible" and (one > 31 or two > 31 or one == 0 or two == 0 or one > 12 and two > 12 and match[2] != "/"):
            return None
        return (kind, year, one, two, match[2] + ("yy" if len(match[4]) == 2 else ""))
    if match := _WORDS.match(text):
        day, name, year = (match[1], match[2], match[3]) if match[1] else (match[5], match[4], match[6])
        month = MONTHS.get(name.lower())
        if month:
            year = int(year) + ((2000 if int(year) < 70 else 1900) if len(year) == 2 else 0)
            return ("words" if possible(year, month, int(day)) else "impossible", year, int(day), month, "")
    return None


def classify(text):
    """(kind, detail). Kinds: empty, missing, int, point, comma, point3, comma3, groups-point, groups-comma, spaced, science, unit, date, bool, error, text."""
    if not text:
        return "empty", None
    low = text.lower()
    if low in MISSING:
        return "missing", low
    first = text[0]
    if first.isdigit() or first in "-+.":
        if _INT.match(text):
            return "int", None
        if match := _ONE_GROUP.match(text):
            return ("point3" if match[1] == "." else "comma3"), None
        if match := _GROUPS.match(text):
            return ("groups-point" if match[1] == "." else "groups-comma"), None
        if _PLAIN.match(text):
            return "point", None
        if _COMMA.match(text):
            return "comma", None
        if _FULL_COMMA.match(text):
            return "comma", "grouped"
        if _FULL_POINT.match(text):
            return "point", "grouped"
        if _SCIENCE.match(text):
            return "science", None
        if _SPACED.match(text):
            return "spaced", None
    if first == "#" and SHEET_ERROR.match(text):
        return "error", None
    found = as_date(text) if len(text) <= 40 else None
    if found:
        return "date", found
    if low in TRUE_FALSE:
        return "bool", TRUE_FALSE[low]
    if len(text) <= 24 and (match := _WITH_UNIT.match(text)) and bool(match[1]) != bool(match[3]):
        unit = UNITS.get((match[1] or match[3]).lower())
        if unit and (match[3] or unit in MONEY) and classify(match[2])[0] in NUMBERS:
            return "unit", unit
    return "text", None


NUMBERS = {"int", "point", "comma", "point3", "comma3", "groups-point", "groups-comma", "spaced", "science"}


def value_of(text, kind, comma):
    """The number behind a cell, or None. `comma` says that the column uses decimal commas."""
    if kind == "unit":
        text = _WITH_UNIT.match(text)[2]
        kind = classify(text)[0]
    if kind not in NUMBERS:
        return None
    text = re.sub(r"[ \u00a0\u202f']", "", text)
    if kind in ("comma", "point3", "groups-point") and (comma or kind != "point3") or kind == "spaced" and "," in text:
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", ".") if kind == "comma3" and comma else text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


_TURKISH = str.maketrans({"İ": "i", "I": "i", "ı": "i"})


def folded(text):
    """The same word for two spellings that differ in case, spaces, Unicode form, or the Turkish i."""
    text = unicodedata.normalize("NFKC", text).translate(_TURKISH).casefold()
    text = " ".join(re.sub(r"[\u200b-\u200f\u2060\ufeff\u00ad]", "", text).replace("i\u0307", "i").split())
    return text.strip(" .,;:'\"") if len(text) > 3 else text


def difference(one, two):
    """In what two spellings of one value differ."""
    if " ".join(one.split()) == " ".join(two.split()):
        return "spaces"
    if unicodedata.normalize("NFKC", one) == unicodedata.normalize("NFKC", two):
        return "the Unicode form of the letters"
    if one.casefold() == two.casefold():
        return "upper and lower case"
    if one.translate(_TURKISH).casefold() == two.translate(_TURKISH).casefold():
        return "the Turkish dotted and dotless i"
    return "case, spaces, or punctuation"


def broken_encoding(text):
    """True for text such as `MÃ¼nchen`: UTF-8 bytes that somebody read as Windows-1252 or 1254."""
    if text.isascii() or not re.search(r"[ÃÄÅÂâ][\u0080-\u00bf\u0152-\u0192\u02c6\u02dc\u2013-\u2122ŸŽžŠšŒœƒ]", text):
        return False
    for encoding in ("cp1252", "cp1254", "latin-1"):
        try:
            back = text.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        return len(back) < len(text)
    return False
