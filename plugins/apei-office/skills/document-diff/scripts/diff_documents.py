#!/usr/bin/env python3
"""Compares two versions of a document and reports the changes that have consequences.

    diff_documents.py old.docx new.docx            .docx, .md, .txt, or .pdf, also mixed
    diff_documents.py old.docx new.docx --all      also list changes of wording only

English, Turkish, and German. Reported: changed numbers, amounts, percentages, dates, and periods; shall that
became may; an added or removed "not"; another party that has the duty or the right; clauses added, removed, or
moved; references that now point to another clause; and, when the new Word file tracks changes, edits that were made
without a trace. It compares words, not meaning. No legal advice; nothing is sent anywhere.
Exit codes: 0 = no HIGH finding, 1 = at least one HIGH finding, 2 = something was not checked.
"""

import argparse
import re
import sys
from collections import Counter
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
from doctext import DocumentError, clause, read_document
from duties import BOTH, OTHER, WE, YOU, Parties, duties, language, same_words
from facts import ENGLISH_RUN, GERMAN_RUN, TURKISH_RUN, comma_decimals, english_number, figure_values, find_dates, german_number, in_form, turkish_lower, turkish_number

UNITS = {"business day": r"(?:business |working )days?|i\u015f g\u00fcn\u00fc|werktag(?:e|en|s|es)?|arbeitstag(?:e|en|s|es)?", "day": r"(?:calendar |consecutive )?days?|g\u00fcn|(?:kalender)?tag(?:e|en|s|es)?",
         "week": r"weeks?|hafta|wochen?", "month": r"(?:calendar )?months?|ay(?!r)|monat(?:e|en|s|es)?", "year": r"years?|y\u0131l|jahr(?:e|en|s|es)?", "hour": r"hours?|saat|stunden?", "minute": r"minutes?|dakika|minuten?"}
UNIT = "|".join(UNITS.values())
MONEY = r"US\$|[$\u20ac\u00a3\u20ba]|USD|EUR|GBP|TRY|TL|CAD|AUD|CHF|Euro"
SAME_MONEY = {"US$": "USD", "$": "USD", "\u20ac": "EUR", "EURO": "EUR", "\u00a3": "GBP", "\u20ba": "TRY", "TL": "TRY"}
NUMBER = re.compile(rf"(?P<money>(?:{MONEY})\s?)?(?<![\w.])(?P<figure>\d[\d.,]*\d|\d)(?:\s*\([^()]{{0,60}}\))?\s?(?:(?P<percent>%|percent\b|per cent\b|prozent\b)|(?P<after>{MONEY})(?!\w)|(?P<unit>{UNIT})(?!\w)|(?P<scale>thousand|million|billion|bin|milyon|milyar|tausend|millionen|mio)\b)?", re.I)
# "(EU) 2016/679", "Data Protection Act 2018", "6098 sayılı": names of laws and years, not quantities
LAW_NUMBER = re.compile(r"\b\d{1,4}/\d{2,4}(?:/[A-Z]{2,3})?\b|\b\d{3,5}(?=\s+say\u0131l\u0131)|(?<![\w.,$\u20ac\u00a3\u20ba])(?:19|20)\d\d(?![\w%]|[.,]\d|\s?(?:" + MONEY + r"|%|" + UNIT + r")(?!\w))", re.I)
WORDED = {lang: re.compile(rf"(?<![\w-])(?P<words>{run})\s*(?:\((?P<figure>\d[\d.,]*)\s*%?\)\s*)?(?P<unit>{UNIT}|percent|per cent|prozent)?(?!\w)", re.I)
          for lang, run in (("en", ENGLISH_RUN), ("tr", f"{ENGLISH_RUN}|{TURKISH_RUN}"), ("de", GERMAN_RUN))}
REFERENCE = re.compile(r"\b(?:sections?|clauses?|articles?|madde|ziffer|abschnitt)\s+(\d{1,3}(?:\.\d{1,3})*(?:\([a-z0-9]{1,4}\))*)|(?<![\w.,])(\d{1,3}(?:\.\d{1,3})*)\.?\s?(?:['\u2019]?(?:inci|nci|\u0131nc\u0131|nc\u0131|\u00fcnc\u00fc|nc\u00fc|uncu|ncu)\s+)?madde(?=si|nin|de|ye)", re.I)
# Limiting words that say the same thing have one name. "at-least" and "at-most" come from same_words().
LIMITING = (
    ("not", r"not|no|nor|neither|never|none|nobody|hi\u00e7bir|de\u011fil(?:dir)?|nicht|keine?[nrms]?|kein"), ("except", r"except|hari\u00e7|au\u00dfer"), ("only", r"only|ancak|nur"),
    ("without", r"without|olmaks\u0131z\u0131n|olmadan|ohne"),
)
NEGATION = re.compile(r"\b(?:" + "|".join(f"(?P<{name}>{pattern})" for name, pattern in LIMITING) + r")\b", re.I)
BOUND = re.compile(r"\bat-(?:least|most)\b|\bexceed\b")
# Taking one of these away or putting it in changes how far a right goes.
STRONG = re.compile(r"\b(?:non-exclusive|exclusive|non-transferable|transferable|irrevocable|revocable|perpetual|unlimited|gross|m\u00fcnhas\u0131r\w*|s\u0131n\u0131rs\u0131z|a\u011f\u0131r kusur\w*|gayrikabili\s?r\u00fccu|ausschlie\u00dflich|unwiderruflich\w*|unbeschr\u00e4nkt\w*|grob\w*)\b", re.I)
SCOPE = re.compile(r"\b(?:reasonable|material|wil+ful|intentional|knowingly|written|prior|aggregate|best efforts|immediately|promptly|direct|indirect|worldwide|royalty-free|makul|yaz\u0131l\u0131|\u00f6nceden|derhal|do\u011frudan|dolayl\u0131|"
                   r"schriftlich|unverz\u00fcglich|vors\u00e4tzlich\w*|angemessen\w*)\b", re.I)
TOPICS = (
    ("liability", r"liabilit|\bliable|consequential damages|sorumluluk|sorumlu |haftung|haftet"), ("indemnity", r"indemnif|indemnit|hold harmless|tazmin|freistell"),
    ("termination", r"terminat|\bcancel(?:s|led|lation)? (?:of )?(?:this|the) (?:agreement|contract|order|subscription)|cancellation (?:fee|period|right)|fesih|feshed|feshet|sona er|k\u00fcndig"), ("governing law or courts", r"governing law|governed by|jurisdiction|arbitrat|\bcourts? of\b|\blaws? of (?!the parties)|uygulanacak hukuk|hukuku uygulan|yetkili(?:dir)? mahkeme|mahkeme\w* .{0,30}yetkili|tahkim|gerichtsstand|es gilt .{0,30}recht"),
    ("renewal", r"\brenew(?:s|ed|al|als|ing)?\b|successive (?:terms?|periods?)|extends? automatically|automatically extend|roll(?:s|ed)? over|\buza(?:r|t\u0131l|m\u0131\u015f|yaca|t\u0131r)|yenilen|verl\u00e4nger"),
    ("payment", r"\bfees?\b|\bpay(?:s|able|ment)?\b|invoice|\binterest\b|\u00f6deme|\u00f6der|\u00fccret|fatura|faiz|zahlung|\bzahlen|verg\u00fctung|rechnung"), ("penalty", r"penalt|liquidated damages|cezai \u015fart|gecikme cezas|vertragsstrafe"), ("confidentiality", r"confidential|gizli|vertraulich|geheimhalt"),
    ("intellectual property", r"intellectual property|copyright|patent|licen[cs]e|fikri m\u00fclkiyet|lisans|nutzungsrecht|urheber"), ("exclusivity", r"(?<!non-)(?<!non)exclusiv|m\u00fcnhas\u0131r|exklusiv|ausschlie\u00dflich"), ("warranty", r"warrant|garanti|taahh\u00fct|gew\u00e4hrleist"),
    ("personal data", r"personal data|gdpr|kvkk|ki\u015fisel veri|personenbezogen"), ("assignment", r"\bassign(?:ment|s|ed)?\b|devred|devret|devir|abtret|\u00fcbertrag"), ("non-compete", r"non-?compet|non-?solicit|\bcompete|rekabet|wettbewerb"),
    ("insurance", r"\binsur|sigorta|versicher"), ("audit", r"\baudit|denetim"),
)
LAW_TOPIC = dict(TOPICS)["governing law or courts"]
HEAVY = {"liability", "indemnity", "termination", "governing law or courts", "renewal", "penalty", "non-compete", "payment", "exclusivity"}
# In a sentence about these, every changed word is worth a look.
READ_ALL = {"liability", "indemnity", "termination", "governing law or courts", "renewal", "penalty", "non-compete", "exclusivity", "assignment"}
SMALL_WORDS = set("""a an the and or of to in on at by for with from as is are be been being was were it its this that these those such any all each every other same which who whom whose if when where then there their they them his her he she not no shall will must may can
do does did has have had hereby herein hereof hereto hereunder thereof thereto thereunder said aforementioned agreement contract upon percent per cent under into onto per via also only than so
bir bu \u015fu o ve veya ile i\u00e7in de da ki i\u015fbu her t\u00fcm b\u00fct\u00fcn olan olarak ise s\u00f6zle\u015fme s\u00f6zle\u015fmenin s\u00f6zle\u015fmeyi
der die das den dem des ein eine einer eines einem einen und oder von vom zu zum zur im in am an auf mit f\u00fcr bei als ist sind wird werden hat haben sich es er sie dieser diese dieses vertrag vertrages vertrags""".split())
PLACES = {"english": "england", "wales": "england", "british": "unitedkingdom", "american": "unitedstates", "scottish": "scotland", "irish": "ireland", "german": "germany", "deutschland": "germany", "deutsches": "germany", "deutsche": "germany", "deutschen": "germany", "alman": "germany", "almanya": "germany", "french": "france", "frans\u0131z": "france", "dutch": "netherlands", "swiss": "switzerland", "schweizer": "switzerland", "\u0131sv\u0131\u00e7re": "switzerland", "isvi\u00e7re": "switzerland",
          "turkish": "turkey", "t\u00fcrkiye": "turkey", "t\u00fcrk": "turkey", "\u0131ngiliz": "england", "ingiliz": "england", "ingiltere": "england", "austrian": "austria", "\u00f6sterreichisches": "austria", "\u00f6sterreich": "austria", "spanish": "spain", "italian": "italy", "polish": "poland", "swedish": "sweden", "danish": "denmark", "indian": "india", "canadian": "canada", "australian": "australia"}
NO_PLACE = set("""state states republic federal kingdom united law laws court courts commercial high supreme district county city commonwealth province territory chamber arbitration rules international the this agreement contract section clause party parties any all each no
mahkeme mahkemeleri mahkemesi mahkemelerinin icra daireleri dairesi merkez cumhuriyeti kanunlar\u0131 kanunu hukuku s\u00f6zle\u015fme s\u00f6zle\u015fmenin i\u015fbu bu taraflar recht rechts gerichtsstand gericht gerichte es bundesrepublik ausschlie\u00dflicher vertrag""".split())


def plain(text):
    """Text without differences that change nothing: quotes, dashes, spaces, capital letters."""
    text = re.sub(r"[\u201c\u201d\u201e\u00ab\u00bb\"]", '"', text)
    text = re.sub(r"[\u2018\u2019]", "'", re.sub(r"[\u2010-\u2015]", "-", text.replace("\u00a0", " ")))
    return " ".join(turkish_lower(text).split())


def content(paragraph, text=None):
    """The paragraph without its own typed number."""
    text = paragraph.text if text is None else text
    return text[len(paragraph.label):].strip(" .:)-\u2013") if paragraph.typed and text.startswith(paragraph.label) else text


def words(text):
    return re.findall(r"\w+(?:[.,'\u2019-]\w+)*|[^\w\s]", text)


def likeness(one, two):
    """0 to 1; a cheap comparison of the word sets first, the exact one only where it can matter."""
    a, b = Counter(one), Counter(two)
    shared = sum((a & b).values())
    return 2 * shared / (len(one) + len(two)) if one or two else 1.0


# --- pairing -----------------------------------------------------------------------------------------------

class Side:
    def __init__(self, paragraphs, texts):
        self.paragraphs, self.texts = paragraphs, texts
        self.keys = [plain(t) for t in texts]
        self.words = [k.split() for k in self.keys]


def pair(old, new):
    """[(old index or None, new index or None, moved)]"""
    matcher = SequenceMatcher(None, old.keys, new.keys, autojunk=len(old.keys) > 5000)
    pairs, left, right = [], [], []
    for kind, a1, a2, b1, b2 in matcher.get_opcodes():
        if kind == "equal":
            pairs += [(a, b, False) for a, b in zip(range(a1, a2), range(b1, b2))]
            continue
        scores = []
        if (a2 - a1) * (b2 - b1) <= 40_000:
            for a in range(a1, a2):
                for b in range(b1, b2):
                    score = likeness(old.words[a], new.words[b])
                    if score >= 0.5:
                        scores.append((score, -abs((a - a1) - (b - b1)), a, b))
        used_a, used_b, block = set(), set(), []
        for _, _, a, b in sorted(scores, reverse=True):
            if a not in used_a and b not in used_b:
                used_a.add(a)
                used_b.add(b)
                block.append((a, b))
        for a in range(a1, a2):  # the same clause number and the same subject: written anew, not another clause
            if a not in used_a and old.paragraphs[a].path:
                b = next((b for b in range(b1, b2) if b not in used_b and new.paragraphs[b].path == old.paragraphs[a].path), None)
                if b is not None and likeness(old.words[a], new.words[b]) >= 0.3 and len({w[:5] for w in old.words[a] if len(w) > 4} & {w[:5] for w in new.words[b] if len(w) > 4}) >= 2:
                    used_a.add(a)
                    used_b.add(b)
                    block.append((a, b))
        block.sort()
        rising, last = longest_rising([b for _, b in block]), -1
        for a, b in block:
            pairs.append((a, b, b not in rising))
        left += [a for a in range(a1, a2) if a not in used_a]
        right += [b for b in range(b1, b2) if b not in used_b]
    # what is left over may have moved to another place
    places = {}
    for b in right:
        places.setdefault(new.keys[b], []).append(b)
    rest = []
    for a in left:
        found = places.get(old.keys[a])
        if found and len(old.words[a]) >= 4:
            b = found.pop(0)
            right.remove(b)
            pairs.append((a, b, True))
        else:
            rest.append(a)
    if len(rest) * len(right) <= 250_000:
        scores = sorted(((likeness(old.words[a], new.words[b]), a, b) for a in rest for b in right if len(old.words[a]) >= 8 and len(new.words[b]) >= 8), reverse=True)
        used_a, used_b = set(), set()
        for score, a, b in scores:
            if score < 0.75:
                break
            if a not in used_a and b not in used_b:
                used_a.add(a)
                used_b.add(b)
                pairs.append((a, b, True))
        rest, right = [a for a in rest if a not in used_a], [b for b in right if b not in used_b]
    return pairs + [(a, None, False) for a in rest] + [(None, b, False) for b in right]


def sentences(text):
    return re.split(r"(?<=[.;])(?<!\d\.)(?<!\bLtd\.)(?<!\u015eti\.)(?<!\bNo\.)(?<!\bNr\.)(?<!\bInc\.)(?<!\bCo\.)(?<!\bvb\.)\s+(?=[^\W\d_a-z\u00e7\u011f\u0131\u00f6\u015f\u00fc])", text)


def longest_rising(numbers):
    """The numbers of a longest increasing run; everything outside it changed places."""
    best = []
    for number in numbers:
        candidate = max((b for b in best if b[-1] < number), key=len, default=[])
        best.append([*candidate, number])
        best.sort(key=len, reverse=True)
        del best[60:]
    return set(max(best, key=len, default=[]))


# --- facts of a paragraph ----------------------------------------------------------------------------------

def blank(text, start, end):
    return text[:start] + " " * (end - start) + text[end:]


def facts(text, lang, parties=None):
    """{kind: [(key, as shown), ...]} in reading order. '30 days', 'thirty days', and 'thirty (30) days' have one key."""
    text = same_words(text, lang)
    text = re.sub(r"\bNo\.\s?(?=\d)|(?<![\w-])\+?\d{1,4}(?:[- ]\d{2,4}){2,}(?![\w-])", " ", text)  # "No. 5" and telephone numbers
    found = {"date": [], "amount": [], "number": [], "year": [], "force": [], "negation": [], "bound": [], "strong": [], "scope": [], "reference": []}
    for start, end, value, shown, _ in find_dates(text):
        shown = value.isoformat() if value else shown
        found["date"].append((shown, shown))
        text = blank(text, start, end)
    for match in reversed(list(REFERENCE.finditer(text))):
        found["reference"].insert(0, (match[1] or match[2]).replace(" ", "").lower())
        text = blank(text, *match.span())
    for match in LAW_NUMBER.finditer(text):
        found["year"].append((match.group(), match.group()))
        text = blank(text, *match.span())
    entries, comma = [], comma_decimals(text, lang)
    for match in list(WORDED[lang].finditer(text)):
        value = next((v for number in (english_number, german_number) if lang != "tr" or number is english_number for v in [number(match["words"]) if fits(number, match["words"]) else None] if v is not None), None)
        if value is None and lang == "tr":
            value = turkish_number(match["words"])
        if value is None or not (match["unit"] or match["figure"] or value >= 11):
            continue
        entries.append((match.start(), "number", number_key(Decimal(value), "", match["unit"], None), with_unit(match["figure"] or in_form(value, comma), match["unit"], None, value == 1)))
        text = blank(text, *match.span())
    for match in NUMBER.finditer(text):
        values = figure_values(match["figure"])
        if not values or text[match.end("figure"):match.end("figure") + 1].isalpha() and not (match["unit"] or match["percent"] or match["after"] or match["scale"]):
            continue  # "37signals" and "5th" are not quantities
        value = max(values)  # "5.000": five thousand in most contracts, and the same in both versions
        money, unit = (match["money"] or match["after"] or "").strip().upper(), "percent" if match["percent"] else match["unit"]
        shown = with_unit(match["figure"].rstrip(".,"), unit, match["scale"], value == 1)
        shown = f"{match['money'].strip()}{'' if match['money'].strip()[-1] in SYMBOLS else ' '}{shown}" if match["money"] else f"{shown} {match['after']}" if match["after"] else shown
        entries.append((match.start(), "amount" if money else "number", number_key(value, money, unit, match["scale"]), shown))
    for _, kind, key, shown in sorted(entries, key=lambda e: e[0]):
        found[kind].append((key, shown))
    found["force"], rest = duties(text, lang, parties)
    found["negation"] = [(m.lastgroup, m.group().lower()) for m in NEGATION.finditer(rest)]
    found["bound"] = [(m.group(), m.group().replace("-", " ")) for m in BOUND.finditer(text)]
    found["strong"] = [(m.group().lower()[:12], m.group().lower()) for m in STRONG.finditer(text)]
    found["scope"] = [(m.group().lower()[:9], m.group().lower()) for m in SCOPE.finditer(text)]
    return found


SYMBOLS = "$\u20ac\u00a3\u20ba"


def fits(number, text):
    return re.fullmatch({english_number: ENGLISH_RUN, german_number: GERMAN_RUN}[number], text, re.I)


def unit_name(unit):
    """'day' for 'Tage', 'gün', and 'calendar days'; '%' for every way to write percent."""
    if not unit:
        return ""
    return "%" if unit.lower() in ("percent", "per cent", "prozent", "%") else next((n for n, p in UNITS.items() if re.fullmatch(p, unit, re.I)), unit.lower())


def scale_name(scale):
    return {"bin": "thousand", "tausend": "thousand", "milyon": "million", "millionen": "million", "mio": "million", "milyar": "billion"}.get(scale.lower(), scale.lower()) if scale else ""


def number_key(value, money, unit, scale):
    times = {"thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}.get(scale_name(scale), 1)
    return (format((value * times).normalize(), "f"), SAME_MONEY.get(money, money), unit_name(unit))


def with_unit(figure, unit, scale, single):
    name = unit_name(unit)
    return figure + (f" {scale_name(scale)}" if scale else "") + ("%" if name == "%" else f" {name}{'' if single else 's'}" if name else "")


def stem(word):
    """'Policy' and 'Policies', 'US' and 'U.S.' are the same name."""
    word = word.replace(".", "").lower()
    return word[:-3] + "y" if word.endswith("ies") else word.rstrip("s")


def gone_and_new(one, two):
    """What only the old and only the new list has. Entries are (key, as shown), compared by key."""
    a, b = Counter(k for k, _ in one), Counter(k for k, _ in two)

    def left(items, other):
        spare, result = Counter(other), []
        for key, shown in items:
            if spare[key] > 0:
                spare[key] -= 1
            else:
                result.append(shown)
        return result
    return left(one, b), left(two, a)


def marked(old, new, limit=420):
    """The new sentence with [-removed-] and {+added+} words, cut to the changed places."""
    a, b, out, quiet = words(old), words(new), [], 6
    codes = SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    for index, (kind, a1, a2, b1, b2) in enumerate(codes):
        if kind == "equal":
            part = a[a1:a2]
            if len(part) > 2 * quiet:
                part = (part[:quiet] if index else []) + ["..."] + (part[-quiet:] if index < len(codes) - 1 else [])
            out += part
            continue
        if a2 > a1:
            out.append("[-" + " ".join(a[a1:a2]) + "-]")
        if b2 > b1:
            out.append("{+" + " ".join(b[b1:b2]) + "+}")
    return re.sub(r"\s+([,.;:)\]])(?!\+)", r"\1", re.sub(r"([(\[$\u20ac\u00a3])\s+", r"\1", " ".join(out)))[:limit]


# --- comparison --------------------------------------------------------------------------------------------

class Comparison:
    def __init__(self, report, old, new, show_all):
        self.report, self.old_doc, self.new_doc, self.show_all = report, old, new, show_all
        self.old = self.side([p for p in old.body() if p.text])
        self.new = self.side([p for p in new.body() if p.text])
        self.same_layout = not (old.source or new.source)
        self.mixed = bool(old.source) != bool(new.source)
        if not self.same_layout:  # a PDF breaks paragraphs elsewhere, so sentences are compared
            self.old, self.new = self.only_different(self.old, self.new), self.only_different(self.new, self.old)
        self.language = language(" ".join(self.new.texts[:300]))
        self.quiet = self.cosmetic = self.renumbered = 0
        # capitalized words that both versions use often: parties and defined terms
        counts = [Counter(re.findall(r"(?<=[a-z\u00e7\u011f\u0131\u00f6\u015f\u00fc,;(] )(?:[A-Z\u00c7\u011e\u0130\u00d6\u015e\u00dc][\w'\u2019]+)", " ".join(s.texts))) for s in (self.old, self.new)]
        self.terms = {re.sub(r"['\u2019]\w*$", "", w) for w in counts[0] if counts[0][w] >= 3} | {re.sub(r"['\u2019]\w*$", "", w) for w in counts[1] if counts[1][w] >= 3}
        self.parties = Parties(self.old.texts + self.new.texts, self.language)
        seen = Counter(a.name for t in self.old.texts + self.new.texts for a in self.parties.find(t) if a.name not in (BOTH, OTHER, WE, YOU))
        main = [name for name, _ in seen.most_common(2)]
        self.sides = set(main) if len(main) == 2 and sum(seen[n] for n in main) >= 0.8 * sum(seen.values()) else set()

    @staticmethod
    def side(paragraphs):
        return Side(paragraphs, [content(p) for p in paragraphs])

    @staticmethod
    def only_different(side, other):
        """The sentences of one side; those that stand word for word in the other version keep only their place."""
        squeeze = lambda t: re.sub(r"[\W_]", "", t)
        text = squeeze("".join(other.keys))
        paragraphs, texts = [], []
        for paragraph, whole in zip(side.paragraphs, side.texts):
            if squeeze(plain(whole)) in text:
                continue
            for part in sentences(whole):
                if squeeze(plain(part)) not in text:
                    paragraphs.append(paragraph)
                    texts.append(part)
        return Side(paragraphs, texts)

    def add(self, severity, rule, paragraph, message, evidence="", old=False):
        path, line = (self.old_doc if old else self.new_doc).where(paragraph)
        self.report.add(severity, rule, path, line, message, "")
        if evidence:
            self.report.findings[-1]["evidence"] = " ".join(evidence.split())

    def run(self):
        self.report.checked += 1
        pairs = pair(self.old, self.new)
        if self.renamed(pairs):
            pairs = pair(self.old, self.new)
        numbers = {}  # old clause number -> new clause number
        for a, b, _ in pairs:
            if a is not None and b is not None:
                one, two = self.old.paragraphs[a].path, self.new.paragraphs[b].path
                if one and two:
                    numbers.setdefault(clause(one), clause(two))
        self.numbers = numbers
        self.new_numbers = {clause(p.path) for p in self.new.paragraphs if p.path}
        self.lost = {clause(p.path) for p in self.old.paragraphs if p.path} - set(numbers)
        removed, added, moved = [], [], []
        for a, b, was_moved in pairs:
            if b is None:
                removed.append(a)
            elif a is None:
                added.append(b)
            else:
                if was_moved:
                    moved.append((a, b))
                self.changed(a, b)
        self.whole(removed, self.old, "clause-removed", "removed", True)
        self.whole(added, self.new, "clause-added", "added", False)
        moved.sort(key=lambda m: m[1])
        for index, (a, b) in enumerate(moved):
            one, two = self.old.paragraphs[a], self.new.paragraphs[b]
            if index and moved[index - 1] == (a - 1, b - 1) or len(self.old.words[a]) < 4:
                continue  # part of the block that was just reported
            place = f"from {clause(one.path)} to {clause(two.path)}" if one.path and two.path and one.path != two.path else "to another place"
            self.add("LOW", "moved", two, f"Moved {place}. The text is " + ("the same." if self.old.keys[a] == self.new.keys[b] else "also changed, see the other finding."), self.new.texts[b][:110])
        self.silent()
        if self.renumbered:
            self.report.note(f"{self.renumbered} clause references follow the new numbering correctly.")
        if self.cosmetic:
            self.report.note(f"{self.cosmetic} paragraphs differ only in capital letters, quotes, or punctuation.")
        if self.quiet and not self.show_all:
            self.report.note(f"{self.quiet} more paragraph{'s' if self.quiet > 1 else ''} changed in wording. The numbers, dates, duty words, and party names that this script knows are the same there, but it does not understand the sentences. Read them with `--all`.")

    def renamed(self, pairs):
        """A name that was replaced everywhere, such as Client by Customer, is one change and not fifty."""
        old_text, new_text = "\n".join(self.old.texts), "\n".join(self.new.texts)
        swaps = Counter()
        for a, b, _ in pairs:
            if a is None or b is None or self.old.keys[a] == self.new.keys[b]:
                continue
            one, two = words(self.old.texts[a]), words(self.new.texts[b])
            for kind, a1, a2, b1, b2 in SequenceMatcher(None, one, two, autojunk=False).get_opcodes():
                if kind == "replace" and a2 - a1 <= 3 and b2 - b1 <= 3:
                    x, y = (" ".join(re.sub(r"['\u2019]\w*$", "", w) for w in part) for part in (one[a1:a2], two[b1:b2]))
                    if x[:1].isupper() and y[:1].isupper():
                        swaps[x, y] += 1
        done = []
        for (x, y), count in swaps.most_common(20):
            if count < 3 or any(x in d or y in d for d in done) or re.search(rf"(?<!\w){re.escape(x)}", new_text) or re.search(rf"(?<!\w){re.escape(y)}", old_text):
                continue
            done.append((x, y))
            place = next(b for a, b, _ in pairs if a is not None and b is not None and re.search(rf"(?<!\w){re.escape(x)}", self.old.texts[a]))
            self.add("MEDIUM", "renamed", self.new.paragraphs[place], f"\"{x}\" is called \"{y}\" in the whole new version. Check that the definition still means the same. The other findings treat the two as one name.", self.new.texts[place][:160])
        for x, y in done:
            self.old = Side(self.old.paragraphs, [re.sub(rf"(?<!\w){re.escape(x)}", y, t) for t in self.old.texts])
        if done:
            self.parties = Parties(self.old.texts + self.new.texts, self.language)
            self.sides = {next((y for x, y in done if x == s), s) for s in self.sides}
        return done

    def changed(self, a, b):
        old_text, new_text = self.old.texts[a], self.new.texts[b]
        paragraph = self.new.paragraphs[b]
        one, two = facts(old_text, self.language, self.parties), facts(new_text, self.language, self.parties)
        self.references(one["reference"], two["reference"], paragraph, new_text, old_text)
        if self.old.keys[a] == self.new.keys[b]:
            self.cosmetic += old_text != new_text
            return
        found, severity, sure = [], "LOW", False

        def report(level, text):
            nonlocal severity, sure
            found.append(text)
            sure = sure or level == "HIGH" and text.startswith(("date", "amount", "number", "year", "law"))
            severity = min(severity, level, key=apei_report.SEVERITIES.index)

        a_words, b_words = words(plain(same_words(old_text, self.language))), words(plain(same_words(new_text, self.language)))
        codes = [c for c in SequenceMatcher(None, a_words, b_words, autojunk=False).get_opcodes() if c[0] != "equal"]
        touched = sum(max(a2 - a1, b2 - b1) for _, a1, a2, b1, b2 in codes)
        for kind, label in (("date", "date"), ("amount", "amount"), ("number", "number"), ("year", "year or number of a law")):
            gone, new = gone_and_new(one[kind], two[kind])
            if gone or new:
                report("HIGH", f"{label} {self.arrow(gone, new)}")
        gone, new = gone_and_new([(d.kind, d.shown) for d in one["force"]], [(d.kind, d.shown) for d in two["force"]])
        if gone or new:
            kinds = gone_and_new([(d.kind, d.kind) for d in one["force"]], [(d.kind, d.kind) for d in two["force"]])
            strong = gone and new or "forbids" in kinds[0] + kinds[1]
            report("HIGH" if strong else "MEDIUM", f"duty or right: {self.arrow(gone, new)}" + (f" (it {'/'.join(dict.fromkeys(kinds[0]))} -> it {'/'.join(dict.fromkeys(kinds[1]))})" if gone and new else ""))
        gone, new = gone_and_new(one["negation"], two["negation"])
        if gone or new:
            report("HIGH" if touched <= 6 else "MEDIUM", f"limiting word {self.arrow(gone, new)}")
        gone, new = gone_and_new(one["bound"], two["bound"])
        if gone or new:
            report("HIGH" if gone and new else "MEDIUM", f"limit {self.arrow(gone, new)}")
        for level, text in self.party_changes(old_text, new_text):
            report(level, text)
        swapped, others = self.names(old_text, new_text)
        if swapped:
            report("HIGH", "defined term " + ", ".join(f"{x} -> {y}" for x, y in swapped))
        places = self.places(old_text, new_text)
        if places:
            report("HIGH", f"law or courts {self.arrow(*places)}")
        elif others:
            company = any(re.search(r"\b(?:Ltd|Inc|LLC|GmbH|A\.\u015e|Corp)\b", " ".join(o)) for o in others)
            report("HIGH" if company else "MEDIUM", "name " + ", ".join(f"{x} -> {y}" for x, y in others))
        gone, new = gone_and_new(sorted(set(one["strong"])), sorted(set(two["strong"])))
        if gone or new:
            report("HIGH", f"scope word {self.arrow(gone, new)}")
        gone, new = gone_and_new(sorted(set(one["scope"])), sorted(set(two["scope"])))
        if gone or new:
            report("MEDIUM", f"scope word {self.arrow(gone, new)}")
        for kind, a1, a2, b1, b2 in codes:
            if kind == "replace" and {tuple(a_words[a1:a2]), tuple(b_words[b1:b2])} in ({("and",), ("or",)}, {("ve",), ("veya",)}, {("und",), ("oder",)}):
                report("MEDIUM", f"'{a_words[a1]}' became '{b_words[b1]}'")
        if not found:
            topics = self.wording_topics(old_text, new_text)
            if topics:
                report("MEDIUM", f"wording in a sentence about {', '.join(topics)}; read it, the script cannot tell what it means")
        rewritten = min(len(a_words), len(b_words)) > 12 and SequenceMatcher(None, a_words, b_words, autojunk=False).ratio() < 0.65
        if found and rewritten:  # single words say little here
            self.add("HIGH" if sure and not self.mixed else "MEDIUM", "rewritten", paragraph, "Largely rewritten; read both versions. In it: " + "; ".join(found) + ".", marked(old_text, new_text))
        elif found:
            self.add(severity, "changed", paragraph, "Changed: " + "; ".join(found) + ".", marked(old_text, new_text))
        elif re.sub(r"\W", "", self.old.keys[a]) == re.sub(r"\W", "", self.new.keys[b]):
            self.cosmetic += 1
        elif self.show_all:
            self.add("LOW", "wording", paragraph, "Wording changed.", marked(old_text, new_text))
        else:
            self.quiet += 1

    # --- who has the duty or the right ------------------------------------------------------------------

    def party_changes(self, old_text, new_text):
        """[(severity, text)]: another party stands where one stood, or the two changed places."""
        one, two = sentences(old_text), sentences(new_text)
        if len(one) != len(two):
            same = Counter(map(plain, one)) & Counter(map(plain, two))
            one, two = ([" ".join(s for s in items if plain(s) not in same)] for items in (one, two))
        result = []
        for before, after in zip(one, two):
            if plain(before) != plain(after):
                result += [found for found in self.sentence_parties(before, after) if found not in result]
        return result

    def sentence_parties(self, before, after):
        before, after = same_words(before, self.language), same_words(after, self.language)
        old, new = self.parties.find(before), self.parties.find(after)
        if not old and not new:
            return []
        if self.masked(before, old) == self.masked(after, new):  # nothing else changed, so each party can be compared with its place
            pairs = list(dict.fromkeys((x.name, y.name) for x, y in zip(old, new) if x.name != y.name))
            only_names = all((x in (WE, YOU)) == (y in (WE, YOU)) for x, y in pairs)
            return [("HIGH" if only_names else "MEDIUM", "party " + ", ".join(f"{x} -> {y}" for x, y in pairs))] if pairs else []
        one, two = duties(before, self.language, self.parties)[0], duties(after, self.language, self.parties)[0]
        # In a sentence that was written anew, or where "we" replaces a name, a word comparison proves little.
        alike = SequenceMatcher(None, self.masked(before, old).split(), self.masked(after, new).split(), autojunk=False).ratio() >= 0.5

        def level(left, right):
            pronoun = bool({WE, YOU} & set(left)) != bool({WE, YOU} & set(right))
            return "HIGH" if alike and not pronoun else "MEDIUM"
        verbs = [{d.verb: self.who(d) for d in items if d.verb and d.who and sum(e.verb == d.verb for e in items) == 1} for items in (one, two)]
        for verb in verbs[0].keys() & verbs[1].keys():
            if verbs[0][verb] != verbs[1][verb]:
                return [(level(verbs[0][verb], verbs[1][verb]), f"party that must or may do it: {' and '.join(sorted(verbs[0][verb]))} -> {' and '.join(sorted(verbs[1][verb]))}")]
        sets = [{a.name for a in items} for items in (old, new)]
        gone, new_names = sets[0] - sets[1], sets[1] - sets[0]
        if BOTH in gone | new_names and self.sides and self.sides <= (gone | new_names | sets[0] & sets[1]) and self.sides & (gone | new_names) and (self.sides <= sets[0] or self.sides <= sets[1]):
            gone, new_names = gone - self.sides - {BOTH}, new_names - self.sides - {BOTH}  # "the Supplier and the Customer" for "the parties"
        bearers = [Counter((d.kind, self.who(d)) for d in items if d.who) for items in (one, two)]
        moved = bearers[0] - bearers[1], bearers[1] - bearers[0]
        if gone and new_names:
            return [(level(gone, new_names), f"party {self.arrow(sorted(gone), sorted(new_names))}")]
        for kind in ("requires", "allows", "forbids"):
            left, right = ([who for (k, who) in part if k == kind] for part in moved)
            if left and right:
                return [("HIGH" if len(one) == len(two) and (gone or new_names) else "MEDIUM", f"party that must or may do it: {' and '.join(sorted(left[0]))} -> {' and '.join(sorted(right[0]))}")]
        if not gone and not new_names:
            roles = [{name: {a.role for a in items if a.name == name} for name in sets[0]} for items in (old, new)]
            for x in sets[0]:
                for y in sets[0]:
                    if x < y and roles[0][x] == roles[1][y] and roles[0][y] == roles[1][x] and roles[0][x] != roles[0][y] and "by" not in roles[0][x] | roles[0][y] | roles[1][x] | roles[1][y]:
                        return [("HIGH", f"{x} and {y} changed places")]
            return []
        gone, new_names = gone - {WE, YOU, OTHER}, new_names - {WE, YOU, OTHER}
        return [("MEDIUM", f"party {self.arrow(sorted(gone), sorted(new_names))}")] if gone or new_names else []

    def who(self, duty):
        return frozenset({BOTH}) if self.sides and self.sides <= set(duty.who) else frozenset(duty.who)

    @staticmethod
    def masked(text, actors):
        for actor in reversed(actors):
            text = text[:actor.start] + "#" + text[actor.end:]
        text = re.sub(r"\b(?:the|der|die|das|dem|den|des)\s+(?=#)", "", plain(text))
        return re.sub(r"\b(is|has|does|owes|pays)\b", lambda m: {"is": "are", "has": "have", "does": "do"}.get(m[1], m[1].rstrip("s")), text)

    def places(self, old_text, new_text):
        """(gone, new) countries and cities in a sentence about the governing law or the courts."""
        found = []
        for text in (old_text, new_text):
            names = {}
            for sentence in sentences(re.sub(r"\bUnited (?=States|Kingdom)", "United", text)):
                if not re.search(LAW_TOPIC, turkish_lower(sentence)):
                    continue
                for match in re.finditer(r"(?<![\w.])[A-Z\u00c7\u011e\u0130\u00d6\u015e\u00dc]\w+", sentence):
                    word = match.group()
                    low = PLACES.get(turkish_lower(word), PLACES.get(word.lower(), turkish_lower(word)))
                    if (match.start() or low in PLACES.values()) and not {low, word.lower()} & NO_PLACE and not any(word.lower() in t.lower() for t in self.parties.defined):
                        names.setdefault(low[:5], word)
            found.append(names)
        old, new = found
        gone, added = [old[k] for k in old if k not in new], [new[k] for k in new if k not in old]
        return (gone, added) if gone and added else None

    def wording_topics(self, old_text, new_text):
        """Topics of the sentences whose content words changed, if a change there can cost something."""
        one, two = Counter(map(plain, sentences(old_text))), Counter(map(plain, sentences(new_text)))
        left, right = " ".join((one - two).elements()), " ".join((two - one).elements())
        content_words = []
        for text in (left, right):
            text = same_words(text, self.language)
            text = self.masked(text, self.parties.find(text))
            content_words.append({w[:5] for w in re.findall(r"[^\W\d_]{2,}", text) if w not in SMALL_WORDS and not re.fullmatch(UNIT, w)})
        if content_words[0] == content_words[1]:
            return []
        return [name for name, pattern in TOPICS if name in READ_ALL and re.search(pattern, left + " " + right)]

    @staticmethod
    def arrow(gone, new):
        gone, new = [", ".join(dict.fromkeys(map(str, items))) for items in (gone, new)]
        return f"{gone} -> {new}" if gone and new else f"{gone} removed" if gone else f"{new} added"

    def names(self, old_text, new_text):
        """(replaced terms, other replaced names); the parties have their own rule."""
        a, b = words(old_text), words(new_text)
        strip = lambda items: [re.sub(r"['\u2019]\w*$", "", w) for w in items]
        swapped, others = [], []
        for kind, a1, a2, b1, b2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if kind != "replace" or a2 - a1 > 4 or b2 - b1 > 4 or a1 == 0 or a[a1 - 1] in ".:;":
                continue
            one, two = strip(a[a1:a2]), strip(b[b1:b2])
            if any(self.parties.find(" ".join(part)) for part in (one, two)) or {w.lower() for w in one + two} <= {"agreement", "contract"}:
                continue
            if len(one) == len(two) and all(x == y or (x in self.terms or y in self.terms) and x[:1].isupper() and y[:1].isupper() and stem(x) != stem(y) for x, y in zip(one, two)):
                swapped += [(x, y) for x, y in zip(one, two) if x != y]
            elif all(w[:1].isupper() and w[1:2].islower() for w in one + two) and not set(map(stem, one)) & set(map(stem, two)):
                others.append((" ".join(one), " ".join(two)))
        return swapped, others

    def references(self, before, after, paragraph, text, old_text):
        """A reference is right when it names the place where the old target now stands."""
        if not self.same_layout:
            before = after = []
        if len(before) != len(after):
            gone, new = gone_and_new([(self.numbers.get(r, r),) * 2 for r in before], [(r, r) for r in after])
            if (gone or new) and plain(text) != plain(old_text):
                self.add("MEDIUM", "reference", paragraph, f"Clause references changed: {self.arrow(gone, new)}.", marked(old_text, text))
            return
        for one, two in zip(before, after):
            target = self.numbers.get(one, one)
            if one == two and one in self.lost and self.numbers:
                self.add("HIGH", "stale-reference", paragraph, f"This still says clause {two}, but the old clause {one} was removed" + (", and another clause has that number now." if two in self.new_numbers else "."), text[:160])
            elif two == target:
                self.renumbered += one != two
            elif one == two:
                self.add("HIGH", "stale-reference", paragraph, f"This still says clause {two}, but the old clause {one} is now {target}. The reference points to another text.", text[:160])
            else:
                self.add("HIGH", "reference", paragraph, f"The reference changed from clause {one} to {two}" + (f"; the old target is now {target}." if target != one else "."), marked(old_text, text))

    def whole(self, items, side, rule, verb, old):
        """Added or removed text, joined to blocks."""
        blocks = []
        for index in sorted(items):
            if blocks and index == blocks[-1][-1] + 1 and (len(side.paragraphs[index].path) > 1 or not side.paragraphs[index].path):
                blocks[-1].append(index)
            else:
                blocks.append([index])
        for block in blocks:
            text = " ".join(side.texts[i] for i in block)
            if len(re.findall(r"[^\W\d]{2,}", text)) < 2 and not re.search(r"\d", text):
                continue
            topics = [name for name, pattern in TOPICS if re.search(pattern, turkish_lower(text))]
            known = facts(text, self.language)
            heavy = set(topics) & HEAVY or known["amount"] or known["date"]
            about = f" It concerns {', '.join(topics[:4])}." if topics else ""
            numbers = [shown for _, shown in [*known["amount"], *known["date"], *known["number"]]][:5]
            self.add("HIGH" if heavy and not self.mixed else "MEDIUM", rule, side.paragraphs[block[0]],
                     f"{len(block)} paragraph{'s' if len(block) > 1 else ''} {verb}.{about}" + (f" Figures in it: {', '.join(numbers)}." if numbers else ""), text[:300] + ("..." if len(text) > 300 else ""), old)

    def silent(self):
        """Edits that Word did not record, although the new file claims to show the changes."""
        marked_up = [p for p in self.new_doc.paragraphs if p.inserted or p.deleted]
        if not self.new_doc.is_word:
            return
        if not marked_up and not self.new_doc.tracking:
            self.report.note("The new file has no tracked changes and does not claim to; everything above comes from comparing the texts.")
            return
        paragraphs = [p for p in self.new_doc.body() if p.before]
        rejected = Side(paragraphs, [content(p, p.before) for p in paragraphs])
        silent = []
        for a, b, moved in pair(self.old, rejected):
            if a is None:
                silent.append((paragraphs[b], "added", rejected.texts[b][:200], False))
            elif b is None:
                silent.append((self.old.paragraphs[a], "removed", self.old.texts[a][:200], True))
            elif re.sub(r"\W", "", self.old.keys[a]) != re.sub(r"\W", "", rejected.keys[b]):
                silent.append((paragraphs[b], "changed", marked(self.old.texts[a], rejected.texts[b]), False))
            elif moved:
                silent.append((paragraphs[b], "moved", rejected.texts[b][:120], False))
        for paragraph, verb, evidence, old in silent[:25]:
            self.add("HIGH", "untracked-edit", paragraph, f"Text was {verb} without a tracked change, although this file tracks changes. Whoever reads only the marked changes misses it. Ask the other side about it.", evidence, old)
        if len(silent) > 25:
            self.report.note(f"{len(silent) - 25} more untracked edits. With this many, the two files may not be versions of one another, or tracking was off for a while.")
        elif not silent:
            self.report.note(f"Tracked changes: {len(marked_up)} paragraphs. With all of them rejected, the new file equals the old one, so no edit was hidden.")


def main():
    parser = argparse.ArgumentParser(description="Reports what changed between two versions of a document: numbers, dates, duties, parties, clauses, and untracked edits.")
    parser.add_argument("old", help="the earlier version (.docx, .md, .txt, .pdf)")
    parser.add_argument("new", help="the later version")
    parser.add_argument("--all", action="store_true", help="also list paragraphs where only the wording changed")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report, documents = apei_report.Report("document-diff", "pair"), []
    for path in (args.old, args.new):
        try:
            if not Path(path).is_file():
                raise DocumentError("no such file")
            document = read_document(path)
            if not any(p.text for p in document.paragraphs):
                raise DocumentError("has no text")
            documents.append(document)
            if document.source:
                report.note(f"{Path(path).name} was {document.source}.")
        except DocumentError as error:
            report.skip(path, str(error))
    if len(documents) == 2:
        if any(p.inserted or p.deleted for p in documents[0].paragraphs):
            report.note("The old file holds tracked changes of its own; it is read as if they were accepted.")
        if documents[0].source or documents[1].source:
            report.note("With a PDF, sentences are compared instead of paragraphs. Moved clauses, renumbering, and references that point to the wrong clause are not checked; compare the Word files for that."
                        + (" One file is a PDF and the other is not: line breaks, headers, and tables of contents can look like added and removed text, so those findings are MEDIUM at most." if bool(documents[0].source) != bool(documents[1].source) else ""))
        Comparison(report, *documents, args.all).run()
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
