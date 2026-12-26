"""Dates, amounts, and number words in English, Turkish, and German text.

Edit shared/facts.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
"""

import datetime
import re
from decimal import Decimal, InvalidOperation

MONTHS = {}
for number, names in enumerate(("january jan ocak januar", "february feb \u015fubat februar", "march mar mart m\u00e4rz", "april apr nisan", "may may\u0131s mai", "june jun haziran juni", "july jul temmuz juli",
                                "august aug a\u011fustos", "september sept sep eyl\u00fcl", "october oct ekim oktober okt", "november nov kas\u0131m", "december dec aral\u0131k dezember dez"), 1):
    MONTHS.update(dict.fromkeys(names.split(), number))
WEEKDAYS = {name: number for number, names in enumerate(("monday pazartesi montag", "tuesday sal\u0131 dienstag", "wednesday \u00e7ar\u015famba mittwoch", "thursday per\u015fembe donnerstag",
                                                         "friday cuma freitag", "saturday cumartesi samstag sonnabend", "sunday pazar sonntag")) for name in names.split()}
MONTH = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b\.?"
WEEKDAY = "(?:" + "|".join(sorted(WEEKDAYS, key=len, reverse=True)) + r")"
DATE = re.compile(rf"""
    (?:(?P<wd>{WEEKDAY})(?:\s+g\u00fcn\u00fc)?,?\s+(?:the\s+|de[nmr]\s+)?)?
    (?: (?P<d1>\d{{1,2}})(?:st|nd|rd|th|\.)?(?:\s+day)?(?:\s+of)?\s+(?P<m1>{MONTH}),?\s+(?P<y1>(?:19|20)\d\d)
      | (?P<m2>{MONTH})\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y2>(?:19|20)\d\d)
      | (?P<y3>(?:19|20)\d\d)-(?P<m3>\d\d)-(?P<d3>\d\d)
      | (?P<a>\d{{1,2}})(?P<s>[./])(?P<b>\d{{1,2}})(?P=s)(?P<y4>(?:19|20)\d\d) )
    (?![\d/]|-\w)(?:\s+(?P<wd2>{WEEKDAY})\b)?""", re.X | re.I)

SMALL = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALES = {"thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}
ENGLISH = {**SMALL, **TENS, "fourty": 40, "hundred": 100, **SCALES}
TURKISH = {"s\u0131f\u0131r": 0, "bir": 1, "iki": 2, "\u00fc\u00e7": 3, "d\u00f6rt": 4, "be\u015f": 5, "alt\u0131": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10, "yirmi": 20, "otuz": 30, "k\u0131rk": 40,
           "elli": 50, "altm\u0131\u015f": 60, "yetmi\u015f": 70, "seksen": 80, "doksan": 90, "y\u00fcz": 100, "bin": 1000, "milyon": 1_000_000, "milyar": 1_000_000_000}
GERMAN = {"null": 0, "ein": 1, "zwei": 2, "drei": 3, "vier": 4, "f\u00fcnf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zw\u00f6lf": 12, "sechzehn": 16, "siebzehn": 17,
          "zwanzig": 20, "drei\u00dfig": 30, "dreissig": 30, "vierzig": 40, "f\u00fcnfzig": 50, "sechzig": 60, "siebzig": 70, "achtzig": 80, "neunzig": 90}
# Every repetition has an upper bound: a long run of digits, spaces, or number words must not cost quadratic time.
ENGLISH_RUN = r"(?:(?:" + "|".join(sorted(ENGLISH, key=len, reverse=True)) + r")\b(?:\s{0,20}-\s{0,20}|\s{1,20}and\s{1,20}(?=(?:" + "|".join(ENGLISH) + r")\b)|,?\s{1,20})?){1,40}"
TURKISH_RUN = r"(?:(?:" + "|".join(sorted(TURKISH, key=len, reverse=True)) + r")\s{0,20}){1,40}"
FIGURE = r"(?P<sign>[$\u20ac\u00a3\u20ba%]|(?:USD?|US\$|EUR|GBP|TRY|TL|CAD|AUD)\s?)?\s?(?P<figure>\d[\d.,]{0,40}\d|\d)(?!\d{0,40}(?:st|nd|rd|th)\b)"
GERMAN_RUN = r"(?:(?:" + "|".join(sorted([*GERMAN, "eins", "einhundert", "hundert", "tausend", "und"], key=len, reverse=True)) + r"){1,20}(?:e[nrms]?)?|(?:eine|zwei|drei|vier|f\u00fcnf|sechs|sieben|acht|neun|zehn)\s{1,5}Million(?:en)?)"
UNIT_WORDS = r"(?:(?:U\.?S\.?|United States|Canadian|Australian|Turkish|T\u00fcrk|Pounds?|Sterling|Dollars?|Euros?|Liras?\u0131?|TL|USD|EUR|GBP|Kuru\u015f|percent|per cent|per centum|only|and|No|00|/|100)[\s,]{0,20}){0,20}"
WORDS_FIRST = re.compile(rf"(?<![\w-])(?P<words>{ENGLISH_RUN})(?P<cents>and\s{{1,20}}\d\d/100\s{{1,20}})?{UNIT_WORDS}\(\s{{0,20}}{FIGURE}\s{{0,20}}(?P<after>[^()]{{0,12}})\)", re.I)
FIGURE_FIRST = re.compile(rf"(?<![\w.,]){FIGURE}\s{{0,20}}%?\s?[^\W\d]{{0,12}}\.?\s{{0,20}}\(\s{{0,20}}(?:only\s{{1,20}})?(?P<words>{ENGLISH_RUN}){UNIT_WORDS}\)", re.I)
TURKISH_FIRST = re.compile(rf"(?<![\w-])(?:y\u00fczde\s{{1,20}})?(?P<words>{TURKISH_RUN})\s{{0,20}}{UNIT_WORDS}\(\s{{0,20}}{FIGURE}\s{{0,20}}(?P<after>[^()]{{0,12}})\)", re.I)
TURKISH_LAST = re.compile(rf"(?<![\w.,]){FIGURE}\s{{0,20}}[.\-,]{{0,9}}\s?[^\W\d]{{0,12}}\.?\s{{0,20}}\(\s{{0,20}}#?\s{{0,20}}(?:yaln\u0131z\s{{0,20}}:?\s{{0,20}})?(?:y\u00fczde\s{{1,20}})?(?P<words>{TURKISH_RUN})\s{{0,20}}(?P<units>[^()\d]{{0,60}})#?\s{{0,20}}\)", re.I)

GERMAN_FIRST = re.compile(rf"(?<![\w-])(?P<words>{GERMAN_RUN})\s{{0,20}}(?:Euro|EUR|Prozent|Cent)?\s{{0,5}}\(\s{{0,20}}{FIGURE}\s{{0,20}}(?P<after>[^()]{{0,12}})\)", re.I)
GERMAN_LAST = re.compile(rf"(?<![\w.,]){FIGURE}\s{{0,20}}(?:Euro|EUR|\u20ac|%|Prozent)?\s{{0,5}}\(\s{{0,20}}(?:in\s{{1,5}}Worten:?\s{{0,20}})?(?P<words>{GERMAN_RUN})\s{{0,20}}(?:Euro|EUR|Prozent|Tagen?|Wochen?|Monaten?|Jahren?)?\s{{0,20}}\)", re.I)


def lower(text):
    """Lower case that keeps the Turkish i apart: 'YİRMİ' and 'KIRK' come out as they are written small."""
    return text.replace("\u0130", "i").lower()


def turkish_lower(text):
    return text.replace("\u0130", "i").replace("I", "\u0131").lower()


def find_dates(text, order=""):
    """[(start, end, date or None, text, weekday number or None)]. None as date: this day does not exist.
    A form like 03/04/2026 is left out unless one part is above 12 or an order is given."""
    result = []
    for match in DATE.finditer(text):
        if match["d1"]:
            year, month, day = match["y1"], MONTHS.get(lower(match["m1"]).rstrip(".")) or MONTHS.get(turkish_lower(match["m1"]).rstrip(".")), match["d1"]
        elif match["d2"]:
            year, month, day = match["y2"], MONTHS.get(lower(match["m2"]).rstrip(".")) or MONTHS.get(turkish_lower(match["m2"]).rstrip(".")), match["d2"]
        elif match["y3"]:
            year, month, day = match["y3"], match["m3"], match["d3"]
        else:
            one, two = int(match["a"]), int(match["b"])
            first_is_day = match["s"] == "." or order == "dmy" or one > 12
            if match["s"] == "/" and not order and one <= 12 and two <= 12 and one != two:
                continue
            if match["s"] == "." and one <= 12 < two:
                first_is_day = False  # 9.13.2024 is how some Americans write 13 September
            day, month, year = (one, two, match["y4"]) if first_is_day else (two, one, match["y4"])
        if not month:
            continue
        try:
            value = datetime.date(int(year), int(month), int(day))
        except ValueError:
            value = None
        name = match["wd"] or match["wd2"]
        result.append((match.start(), match.end(), value, match.group().strip(), WEEKDAYS.get(lower(name), WEEKDAYS.get(turkish_lower(name))) if name else None))
    return result


def english_number(text):
    """The value of number words, or None when they do not form one number."""
    total, group, last = 0, 0, None
    for word in re.findall(r"[a-z]+", text.lower()):
        if word == "and":
            continue
        value = ENGLISH[word]
        if value == 100:
            if group > 99 or last in ("scale", "hundred"):
                return None
            group, last = max(group, 1) * 100, "hundred"
        elif value >= 1000:
            if last in (None, "scale") or total and value >= smallest:
                return None
            total, group, last, smallest = total + max(group, 1) * value, 0, "scale", value
        elif word in TENS or word == "fourty":
            if last in ("ones", "tens"):
                return None
            group, last = group + value, "tens"
        else:
            if last == "ones" or last == "tens" and not 0 < value < 10:
                return None
            group, last = group + value, "ones"
    return total + group if last else None


def turkish_number(text):
    """Turkish number words, written apart or in one word as on cheques: 'iki bin be\u015f y\u00fcz', 'ikibinbe\u015fy\u00fcz'."""
    rest, words = re.sub(r"\s+", "", turkish_lower(text)), []
    names = sorted(TURKISH, key=len, reverse=True)
    while rest:
        name = next((n for n in names if rest.startswith(n)), None)
        if name is None:
            return None
        words.append(TURKISH[name])
        rest = rest[len(name):]
    total, group, smallest, hundred, ten, one = 0, 0, None, False, False, 0
    for value in words:
        if value >= 1000:
            if smallest and value >= smallest or not group and value != 1000:
                return None
            total, smallest = total + max(group, 1) * value, value
            group, hundred, ten, one = 0, False, False, 0
        elif value == 100:
            if hundred or ten or one == 1:
                return None
            group, hundred, one = max(one, 1) * 100, True, 0
        elif value >= 10:
            if ten or one:
                return None
            group, ten = group + value, True
        else:
            if one:
                return None
            group, one = group + value, value
    return total + group if words else None


def german_number(text):
    """German number words, one word up to a million: 'f\u00fcnfundvierzig', 'zw\u00f6lftausendf\u00fcnfhundert'."""
    word = text.lower().strip()
    million = re.fullmatch(r"(\w+)\s+million(?:en)?", word)
    if million:
        value = german_number(million[1])
        return value and value * 1_000_000
    word = re.sub(r"^ein(?:e[nrms]?|s)$", "ein", word)
    word = re.sub(r"eins$", "ein", word)

    def below(part, limit):
        for name, size in (("tausend", 1000), ("hundert", 100)):
            if size < limit and name in part:
                left, _, right = part.partition(name)
                left = below(left, size) if left else 1
                right = below(re.sub(r"^und(?=\w)", "", right), size) if right else 0
                return None if left is None or right is None else left * size + right
        if part in GERMAN:
            return GERMAN[part]
        ones, _, tens = part.partition("und")
        if tens in GERMAN and GERMAN[tens] >= 20 and 0 < GERMAN.get(ones, 0) < 10:
            return GERMAN[tens] + GERMAN[ones]
        teen = part.removesuffix("zehn")
        return GERMAN[teen] + 10 if part.endswith("zehn") and 3 <= GERMAN.get(teen, 0) <= 9 and teen not in ("sechs", "sieben") else None
    return below(word, 1_000_000)


def figure_values(text):
    """Every value a figure can stand for: '5.000' is 5000 in Turkish and 5 in English."""
    text, values = text.strip(".,"), set()
    for mark, group in ((".", ","), (",", ".")):
        if re.fullmatch(rf"\d+|\d{{1,3}}(?:{re.escape(group)}\d{{3}})+", text.split(mark)[0]) and text.count(mark) <= 1 and group not in text.partition(mark)[2]:
            try:
                values.add(Decimal(text.replace(group, "").replace(mark, ".")))
            except InvalidOperation:
                continue
    return values


def words_against_figures(text):
    """[(text, value of the words, figure)] where an amount in words and its figure do not agree."""
    found, seen = [], set()
    for pattern, number in ((WORDS_FIRST, english_number), (FIGURE_FIRST, english_number), (TURKISH_FIRST, turkish_number), (TURKISH_LAST, turkish_number), (GERMAN_FIRST, german_number), (GERMAN_LAST, german_number)):
        for match in pattern.finditer(text):
            groups = match.groupdict()
            value, figures = number(match["words"]), figure_values(match["figure"])
            before = text[max(0, match.start() - 12):match.start()].lower()
            if value is None or not figures or match.start("figure") in seen:
                continue
            if re.search(r"(?:half|quarter|third|point|virg\u00fcl|bu\u00e7uk|no\.?|number|plus|\d|/)[\s-]*$", before) or re.search(r"half|quarter|third|point|virg\u00fcl|bu\u00e7uk", match.group(), re.I):
                continue
            if re.match(r"\s*(?:[-\u2013/]\s*\d|th|st|nd|rd|\.|'?inci|'?nci)", groups.get("after") or "") or re.search(r"[^\W\d]", groups.get("units") or "") and not re.match(r"\s*(?:t\u00fcrk|tl|lira|euro|avro|dolar|abd|amerikan|kuru\u015f|adet|g\u00fcn|ay|y\u0131l|hafta|saat|i\u015f)", turkish_lower(groups["units"])):
                continue
            # cents: "five thousand and 50/100 dollars ($5,000.50)", or the figure has cents that the words leave out
            if any(f == value or f == int(f) == value or groups.get("cents") and int(f) == value for f in figures):
                seen.add(match.start("figure"))
                continue
            if any(int(f) == value for f in figures) and re.search(r"kuru\u015f|cent|/100", text[match.start():match.end() + 40], re.I):
                continue
            seen.add(match.start("figure"))
            found.append((" ".join(match.group().split()), value, match["figure"]))
    return found


def comma_decimals(text, language=""):
    """True when the text writes 1.234,50 and not 1,234.50. Without a clear figure, the language decides."""
    comma = len(re.findall(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?(?![\d.,]*\d)|(?<![\d.,])\d+,\d{1,2}(?![\d.,]*\d)", text))
    point = len(re.findall(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?(?![\d.,]*\d)", text))
    return comma > point if comma or point else language in ("tr", "de")


def in_form(value, comma):
    """A number with separators the way the document writes them."""
    shown = f"{value:,}" if isinstance(value, int) else f"{value.normalize():,f}"
    return shown.translate(str.maketrans(",.", ".,")) if comma else shown
