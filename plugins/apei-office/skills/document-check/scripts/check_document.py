#!/usr/bin/env python3
"""Checks how a contract, policy, or other formal document holds together. English and Turkish.

    check_document.py contract.docx                 one document (.docx, .md, .txt, .pdf)
    check_document.py contract.docx --final         it goes out for signature: leftovers count as errors
    check_document.py contract.docx --obligations   also list every shall, must, may, and shall not
    check_document.py contracts/                    every document in a folder

Dead clause and exhibit references, defined terms that are missing, unused, or defined twice, blanks and
brackets, comments, tracked changes, highlights, impossible dates, words against figures, party names,
numbering gaps. It checks structure only. It gives no legal advice and sends nothing anywhere.
Exit codes: 0 = nothing that must be fixed, 1 = at least one HIGH finding, 2 = something was not checked.
"""

import argparse
import re
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
from doctext import DocumentError, clause, documents, from_roman, read_document
from duties import Parties, duties, language, same_words
from facts import comma_decimals, find_dates, in_form, turkish_lower, words_against_figures

WEEKDAY = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
QUOTE = "[\u201c\u201d\u201e\u00ab\u00bb\"\u2018\u2019']"
QUOTED = re.compile(r"[\u201c\u201d\u201e\u00ab\"]\s*([^\W\d_][^\u201c\u201d\u00ab\u00bb\"]{0,60}?)[\s,.;]*[\u201d\u201c\u00bb\"]|(?<!\w)\u2018([^\W\d_][^\u2018\u2019]{0,60}?)\u2019(?!\w)")

# --- references --------------------------------------------------------------------------------------------
NUMBER = r"\d{1,3}(?:\.\d{1,3})*(?:\s?\([a-zA-Z0-9]{1,4}\))*"
JOIN = r"(?:\s*(?:,|;|&)\s*(?:and\s+|or\s+)?|\s+(?:and|or|to|through|and/or|ve|veya|ile)\s+|\s*[-\u2013]\s*)"
REFERENCE = re.compile(rf"\b(?:sections?|clauses?|articles?|paragraphs?|sub-?(?:section|clause|paragraph)s?)\s+(?P<list>{NUMBER}(?:{JOIN}(?:(?:section|clause|article)\s+)?{NUMBER})*|[IVXLC]{{1,6}}\b)(?![\w%-]|\.\d)", re.I)
TURKISH_REFERENCE = re.compile(rf"\b(?:madde|MADDE|Madde)\s+(?P<list>\d{{1,3}}(?:\.\d{{1,3}})*)(?!\w|\.\d)|(?<![\w.,])(?P<list2>\d{{1,3}}(?:\.\d{{1,3}})*)\.?\s?(?:['\u2019]?(?:inci|nci|\u0131nc\u0131|nc\u0131|\u00fcnc\u00fc|nc\u00fc|uncu|ncu)\s+)?(?:maddesi|maddenin|maddede|maddeye|maddeden|maddeler|madde\s+h\u00fck)|(?<![\w.,])(?P<list3>\d{{1,3}}(?:\.\d{{1,3}})+)\.?\s?madde(?!\w)", re.I)
FOREIGN_AFTER = re.compile(r"\s*(?:\([^)]{0,40}\)\s*)?(?:,?\s*(?:as amended,?\s*)?(?:of|under|in|to|from)\s+(?!this\b|these\b|the (?:foregoing|above|present)\b)(?:the|that|such|its|a|an|any|each|title|part|schedule|exhibit|annex|appendix|chapter|[\"\u201cA-Z]|\d)|['\u2019]?\s*(?:u\.?s\.?c|c\.?f\.?r)|\s+(?:[A-Z][\w.]*\s+)?(?:Act|Code|Law|Regulation|GDPR)\b|\s+(?:GDPR|TFEU|TEU|DSGVO|HIPAA|CCPA|CPRA|KVKK)\b)", re.I)
FOREIGN_BEFORE = re.compile(r"(?:\b(?:Act|Code|GDPR|Law|Laws|Regulation|Regulations|Rules?|Directive|Treaty|Convention|Charter|Statutes?|Constitution|Standard|USC|CFR|IRC|DGCL|UCC)(?:\s+\d+)?(?:\s*\([^)]*\))?|U\.S\.C\.|C\.F\.R\.|\u00a7)[,\s]*(?:in\s+|under\s+|at\s+)?$")
TURKISH_LAW = re.compile(r"(?:kanun|y\u00f6netmeli|t\u00fcz\u00fc|tebli\u011f|kararname|anayasa|kvkk|tbk|ttk|hmk|tmk|tck|\u0130ik|i\u0307ik|gvk|vuk|gdpr|say\u0131l\u0131|mevzuat|t\u00fcketici|direktif|s\u00f6zle\u015fmeler)[^.;]{0,60}$", re.I)
ATTACHMENT = re.compile(r"\b(?P<word>Exhibits?|Schedules?|Annex(?:es)?|Appendi(?:x|ces)|Attachments?|EXHIBIT|SCHEDULE|ANNEX|APPENDIX|ATTACHMENT)\s+(?P<name>\d{1,2}(?:\.\d{1,2})?(?:-\d{1,2})?|[A-Z](?:-\d{1,2})?|[IVX]{1,5})(?![\w-]|\.\d)")
TURKISH_ATTACHMENT = re.compile(r"(?<![\w-])(?P<word>EK|Ek)\s?[-\u2013: ]\s?(?P<name>\d{1,2}|[A-Z\u00c7\u011e\u0130\u00d6\u015e\u00dc])(?![\w])")

# --- defined terms -----------------------------------------------------------------------------------------
MEANS = r"(?:\s*\([^()]{0,60}\))?\s*,?\s*(?:shall\s+(?:mean|have)|means?|has the (?:same )?meaning|have the (?:same )?meanings?|refers? to|includes?|is defined|is the|are the|ifade eder|anlam\u0131na gelir|:|=)"
LINK_WORDS = re.compile(r"^(?:[\s,;:.]|\b(?:the|each|every|a|an|any|and|or|collectively|together|individually|jointly|referred|to|as|hereinafter|hereafter|hereunder|hereby|herein|also|called|in|this|these|with|its|their|affiliates?|such|is|are|being|agreement|document|"
                        r"bundan|b\u00f6yle|sonra|sonras\u0131nda|k\u0131saca|olarak|an\u0131lacakt\u0131r|an\u0131lacak|birlikte|ayr\u0131|ayr\u0131|i\u015fbu|s\u00f6zle\u015fmede|ve|veya|her|biri|taraf|taraflar|tek|ba\u015f\u0131na|adland\u0131r\u0131lacakt\u0131r|ile)\b|[\u201c\u201d\u201e\u00ab\u00bb\"'\u2018\u2019/])*$", re.I)
TURKISH_NAMED = re.compile(r"\s*(?:\([^)]*\))?\s*(?:olarak|diye|ad\u0131yla)\s+(?:k\u0131saca\s+)?(?:an\u0131l|adland\u0131r|ifade ed|tan\u0131mlan|belirt)", re.I)
POINTER = re.compile(r"\s*(?:has|have|shall have)\s+the\s+(?:same\s+)?meanings?\s+(?:set forth|given|ascribed|assigned|specified|defined|stated|provided|as)|\s*(?:is|are)\s+defined\s+in", re.I)
DETERMINER = r"(?:the|any|each|such|all|every|no|applicable|its|their|i\u015fbu|ilgili|s\u00f6z konusu|an\u0131lan|her bir|t\u00fcm|hi\u00e7bir)"
UPPER = "A-Z\u00c7\u011e\u0130\u00d6\u015e\u00dc\u00c9\u00c8\u00c0"
CANDIDATE = re.compile(rf"\b(?i:{DETERMINER})\s+((?:[{UPPER}][^\W\d_]*[a-z\u00e7\u011f\u0131\u00f6\u015f\u00fc][^\W\d_]*)(?:[ -](?:[{UPPER}][^\W\d_]*[a-z\u00e7\u011f\u0131\u00f6\u015f\u00fc][^\W\d_]*))*)(?:['\u2019]\w+)?")
COMMON = set("""agreement agreements contract section sections clause clauses article articles exhibit exhibits schedule schedules annex annexes appendix appendices attachment attachments party parties
paragraph paragraphs recital recitals preamble effective date addendum amendment policy policies terms conditions term act acts code law laws regulation regulations directive rule rules treaty convention constitution
court courts state states secretary commission commissioner department ministry agency authority board government republic kingdom union european united federal supreme district county city national international internal revenue
president director chief officer executive manager internet web world bank university institute association committee council chapter title part table figure annexe note notes signature page cover order form statement work
january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday english french german turkish american british canadian
kanun kanunu kanunun s\u00f6zle\u015fme s\u00f6zle\u015fmenin s\u00f6zle\u015fmede s\u00f6zle\u015fmeyi s\u00f6zle\u015fmeye taraf taraflar tarafa madde maddesi maddeler ek ekler y\u00f6netmelik t\u00fcrk t\u00fcrkiye mahkeme mahkemeleri icra kurul kurulu kurum kurumu bakanl\u0131k bakanl\u0131\u011f\u0131 cumhuriyeti""".split())

# --- leftovers ---------------------------------------------------------------------------------------------
LEFTOVERS = (
    ("blank", re.compile(r"_{3,}|(?:\.\s?){6,}(?!\s*\d+\s*$)|\u2026{2,}|\u2026\s?\u2026")),
    ("placeholder", re.compile(r"\[[\s\u25cf\u2022\u25aa*_.\u2026\u2013-]*\]|\[[\u25cf\u2022]+[^\]]{0,40}\]|\{\{[^}]{1,80}\}\}|<<[^>]{1,80}>>|<[A-Z][A-Z _]{2,40}>|(?<!\w)(?:TBD|TBC|TBA|XX+|xx+/xx+|lorem ipsum)(?!\w)|(?i:click (?:or tap )?(?:here )?to enter (?:text|a date))")),
    ("bracket", re.compile(r"\[(?!\d{1,3}\]|sic\]|\^|\.\.\.\]|\u2026\])[^\[\]]{1,300}\]")),
)
COMPANY = re.compile(rf"((?:[{UPPER}][\w&.\u2019'-]*,?\s+(?:(?:&|and|ve|of)\s+)?){{1,5}})(Ltd\.?\s*\u015eti\.?|Limited \u015eirketi|A\.\s?\u015e\.?|Anonim \u015eirketi|Ltd\.?|Limited|LTD|Inc\.?|INC\.?|LLC|L\.L\.C\.|LLP|L\.P\.|Corp\.?|Corporation|GmbH|AG|PLC|plc|S\.A\.|S\.r\.l\.|B\.V\.|N\.V\.|Pty)(?!\w)")
MODALS = (
    ("must not", re.compile(r"\b(?:shall|must|may|will)\s+not\b|\bshall\s+(?:under no|in no|have no)\b|(?<=\w)(?:amaz|emez|mayacakt\u0131r|meyecektir|mayacak|meyecek)(?:lar|ler)?(?!\w)|yasakt\u0131r", re.I)),
    ("must", re.compile(r"\b(?:shall|must|is required to|are required to|agrees? to|undertakes? to)\b|(?<=\w)(?:mal\u0131d\u0131r|melidir)(?:lar|ler)?\b|\b(?:zorunda|y\u00fck\u00fcml\u00fc|mecbur)(?:d\u0131r|d\u00fcr|dur|lar\u0131|)\w*|\b(?:taahh\u00fct|kabul ve taahh\u00fct) eder\w*|(?<=\w)(?:acakt\u0131r|ecektir)(?:lar|ler)?\b", re.I)),
    ("will", re.compile(r"\bwill\b", re.I)),
    ("may", re.compile(r"\bmay\b(?!\s+(?:19|20)?\d)|\bis entitled to\b|\bare entitled to\b|(?<=\w)(?:abilir|ebilir)(?:ler|lar)?\b|hakk\u0131na sahiptir", re.I)),
)
MODAL_NAMES = {"requires": "must", "forbids": "must not", "allows": "may"}


def fold(text):
    return " ".join(turkish_lower(text).split())


class Checker:
    def __init__(self, report, document, final):
        self.report, self.document, self.final = report, document, final
        self.body = document.body()
        self.main = [p for p in self.body if p.kind in ("body", "heading", "table")]
        text = " ".join(p.text for p in self.main[:400])
        self.turkish = len(re.findall(r"[\u0131\u011f\u015f\u0130\u011e\u015e]|\bve\b", text)) > len(text) / 400

    def add(self, severity, rule, paragraph, message, evidence=""):
        path, line = self.document.where(paragraph) if paragraph else (self.document.path.as_posix(), 0)
        self.report.add(severity, rule, path, line, message, evidence)

    def around(self, paragraph, start, end, room=55):
        text = paragraph.text
        left, right = max(0, start - room), min(len(text), end + room)
        return ("..." if left else "") + text[left:right] + ("..." if right < len(text) else "")

    def run(self):
        self.report.checked += 1
        self.references()
        self.attachments()
        self.numbering()
        self.terms()
        self.leftovers()
        self.word_marks()
        self.dates()
        self.amounts()
        self.companies()

    # --- references -------------------------------------------------------------------------------------

    def references(self):
        known, children = set(), defaultdict(set)
        for paragraph in self.main:
            path = tuple((str(from_roman(p) or p) if i == 0 and not p.isdigit() and len(p) > 1 else p) for i, p in enumerate(paragraph.path))
            # numbers in the running text: "Liability. 11.1 Neither party ... 11.2 The cap ..."
            inline = [tuple(m[1].split(".")) for m in re.finditer(r"(?:^|[.;:)]\s)(\d{1,2}(?:\.\d{1,2})+)\.?\s+(?=[^\W\d_a-z])", paragraph.text)]
            for found in [path, *inline]:
                for depth in range(1, len(found) + 1):
                    known.add(found[:depth])
                    children[found[:depth - 1]].add(found[depth - 1])
        self.known = known
        tops = {int(p) for p in children[()] if p.isdigit()}
        broken = [(p, m) for p in self.body for m in re.finditer(r"(?:Error!\s*(?:Reference source not found|Bookmark not defined)|Hata!\s*(?:Ba\u015fvuru kayna\u011f\u0131 bulunamad\u0131|Yer i\u015fareti tan\u0131mlanmam\u0131\u015f))\.?", p.text, re.I)]
        for paragraph, match in broken[:20]:
            self.add("HIGH", "dead-reference", paragraph, "Word could not find the target of this cross-reference and prints an error message instead. Insert the reference again.", self.around(paragraph, *match.span()))
        dead = defaultdict(list)
        for paragraph in self.body:
            for match in self.found_references(paragraph.text):
                for number in re.finditer(NUMBER if match["kind"] == "number" else r"[IVXLC]+", match["list"]):
                    raw = number.group()
                    path = tuple(p.lower() for p in re.findall(r"[a-zA-Z0-9]+", raw)) if match["kind"] == "number" else (str(from_roman(raw)),)
                    if path in known or not path[0].isdigit():
                        continue
                    dead[path].append((paragraph, match["start"], match["end"], raw))
        if len(tops) < 3 or max(tops) > 400:
            if dead:
                count = sum(map(len, dead.values()))
                self.report.skip(self.document.path, f"{count} clause references: the document's own clause numbers were not recognized", incomplete=count > 2)
            return
        starts = sum(p.path == ("1",) for p in self.main)
        if starts >= 6 and dead:  # several numbered parts: judge only inside a clause that exists once
            total = sum(map(len, dead.values()))
            counts = Counter(p.path for p in self.main)
            dead = {path: uses for path, uses in dead.items() if any(path[:d] in known and path[:d + 1] not in known and counts[(*path[:d], "1")] == 1 for d in range(1, len(path)))}
            left = total - sum(map(len, dead.values()))
            if left:
                self.report.skip(self.document.path, f"{left} clause references without a visible target: the numbering starts at 1 in {starts} places, so check the file part by part", incomplete=left > 2)
        lettered = {path: uses for path, uses in dead.items() if len(path) == 2 and path[1].isdigit() and (path[0],) in known and children[(path[0],)] and not any(c.isdigit() for c in children[(path[0],)])}
        if len(lettered) > 1:
            path, uses = next(iter(lettered.items()))
            self.add("MEDIUM", "dead-reference", uses[0][0], f"{len(lettered)} references have the form {uses[0][3]}, but the parts of the clauses are lettered: ({'), ('.join(sorted(children[(path[0],)])[:3])}). The numbering style was changed or lost in a conversion. Make both the same.",
                     "references: " + ", ".join(u[0][3] for u in list(lettered.values())[:10]))
            dead = {path: uses for path, uses in dead.items() if path not in lettered}
        law = re.search(r"[\u201c\"](?:the )?(?:Act|Code|Regulations?)[\u201d\"]", " ".join(p.text for p in self.main)) or any(re.search(r"\bActs?$|\bCode$|Regulations?$|GDPR$|Kanun$|KVKK$", term) for term in self.definitions())
        beyond = {path: uses for path, uses in dead.items() if (path[0],) not in known and not law and int(path[0]) <= 2 * max(tops) + 5}
        if len({path[0] for path in beyond}) > 1:
            paragraph, start, end, raw = next(iter(beyond.values()))[0]
            self.add("MEDIUM", "dead-reference", paragraph, f"{len(beyond)} references go to clauses that this file does not have ({', '.join(u[0][3] for u in list(beyond.values())[:6])}; its clauses go from {min(tops)} to {max(tops)}). "
                     "If they belong to another document, such as the main contract, name it there. If not, they are dead.", self.around(paragraph, start, end))
            dead = {path: uses for path, uses in dead.items() if path not in beyond}
        for path, uses in dead.items():
            paragraph, start, end, raw = uses[0]
            if (path[0],) not in known and (law or int(path[0]) > 2 * max(tops) + 5):
                continue  # most likely a section of a statute the text has named before
            more = f" It is used in {len(uses)} places." if len(uses) > 1 else ""
            if (path[0],) not in known:
                self.add("HIGH", "dead-reference", paragraph, f"There is no clause {raw}; the clauses go from {min(tops)} to {max(tops)}.{more} It probably moved or was deleted: point to the right one. If another document is meant, name it.", self.around(paragraph, start, end))
                continue
            depth = next(d for d in range(1, len(path)) if path[:d + 1] not in known)
            siblings = children[path[:depth]]

            def listed(parts, parent=clause(path[:depth])):
                numbers = sorted(int(s) for s in parts if s.isdigit())
                if len(numbers) > 3:
                    return f"{parent}.{numbers[0]} to {parent}.{numbers[-1]}"
                return ", ".join([f"{parent}.{n}" for n in numbers] or [f"({s})" for s in sorted(parts, key=lambda s: (len(s), s))[:8]])

            alike = [s for s in siblings if s.isdigit() == path[depth].isdigit()]
            if alike:
                parent = clause(path[:depth])
                self.add("HIGH" if path[depth].isdigit() and len(alike) > 1 and starts < 6 else "MEDIUM", "dead-reference", paragraph, f"There is no {raw}: clause {parent} has {listed(alike)}.{more} Point to the right one.", self.around(paragraph, start, end))
            elif depth == 1 and path[1].isdigit():
                self.add("MEDIUM", "dead-reference", paragraph, f"Clause {path[0]} exists, but no part numbered {raw}{'; its parts are ' + listed(siblings) if siblings else ''}.{more} Check where this points.", self.around(paragraph, start, end))
            elif path[depth].isalpha() and (letters := self.letters_in(path[:depth])) is not None and path[depth] not in letters:
                has = f"only {listed(letters)}" if letters else "no lettered parts"
                self.add("MEDIUM", "dead-reference", paragraph, f"There is no {raw}: clause {clause(path[:depth])} has {has}.{more} Point to the right one, or drop the letter.", self.around(paragraph, start, end))

    def letters_in(self, path):
        """The parts (a), (b), ... that the text of one clause names, or None when it cannot be told: the clause exists
        twice, or it holds a list or several paragraphs whose letters may be lost."""
        at = [i for i, p in enumerate(self.main) if p.path == path]
        if len(at) != 1 or not all(p.isdigit() for p in path):
            return None
        inside = [self.main[at[0]]]
        for paragraph in self.main[at[0] + 1:]:
            if paragraph.path and paragraph.path[:len(path)] != path or paragraph.kind == "heading" and not paragraph.path:
                break
            inside.append(paragraph)
        plain = [p for p in inside[1:] if not p.path and p.text.strip()]
        if any(p.path[len(path)].isdigit() and not (p.label or p.text).lstrip("( ").startswith(clause(path)) for p in inside if len(p.path) > len(path)):
            return None  # "1.", "2.", "3." under clause 1: a copy that turned (a), (b), (c) into numbers
        text = " ".join(p.text for p in inside)
        letters = set(m.lower() for m in re.findall(r"(?<!\w)\(?([a-zA-Z]{1,4})\)", text) if len(m) == 1 or from_roman(m))
        if letters:
            named = [l for l in "abcdefghijklmnopqrstuvwxyz" if l in letters]
            return set(named) if named[:2] == ["a", "b"] else None
        if len(plain) > 1 or any(re.match(r"\s*(?:[-*\u2022\u25cf\u25aa\u25e6\u2013]|\w{1,3}[.)])\s", p.text) or p.kind == "table" for p in plain):
            return None
        return letters

    def found_references(self, text):
        for match in REFERENCE.finditer(text):
            before, after = text[:match.start()], text[match.end():]
            listed = match["list"]
            while (following := re.match(rf"{JOIN}(?:sections?|clauses?|articles?)\s+{NUMBER}", after, re.I)):
                after = after[following.end():]  # "Section 3 or Section 4 of the Act": the law belongs to both
            after = re.sub(r"^(?:\s*(?:,|and|or|to|-|\u2013)\s*\([a-zA-Z0-9]{1,4}\))+", "", after)
            if FOREIGN_AFTER.match(after) or FOREIGN_BEFORE.search(before[-60:]) or not match.group()[1].isupper() and re.search(r"(?:[a-z\d,;)]|\bthe)\s+[A-Z]\w+\s$", before[-60:]):
                continue
            if not re.search(r"\d", listed):
                if listed.upper() != listed or from_roman(listed) is None:
                    continue
                yield {"kind": "roman", "list": listed, "start": match.start(), "end": match.end()}
                continue
            yield {"kind": "number", "list": re.sub(r"(?i)section|clause|article", "", listed), "start": match.start(), "end": match.end()}
        for match in TURKISH_REFERENCE.finditer(text):
            if TURKISH_LAW.search(text[max(0, match.start() - 90):match.start()]) or re.match(r"\s*(?:['\u2019]\w+\s+)?(?:say\u0131l\u0131|kanun)", text[match.end():], re.I):
                continue
            if match.start() < 3:
                continue  # the clause's own heading
            yield {"kind": "number", "list": match["list"] or match["list2"] or match["list3"], "start": match.start(), "end": match.end()}

    def attachments(self):
        """Exhibits and schedules that the text names but the file does not contain."""
        present, used, kinds = set(), defaultdict(list), set()
        singular = {"exhibits": "exhibit", "schedules": "schedule", "annexes": "annex", "appendices": "appendix", "attachments": "attachment"}
        for paragraph in self.document.paragraphs:
            for pattern in (ATTACHMENT, TURKISH_ATTACHMENT):
                for match in pattern.finditer(paragraph.text):
                    word = singular.get(match["word"].lower(), match["word"].lower())
                    name = (word, match["name"].upper())
                    if match.start() <= 1 and not re.match(r"\s*(?:to|of|and|or|shall|sets?|contains?|is|are|hereto|lists?|describes?|includes?|may|will|applies|uyar\u0131nca|kapsam\u0131nda)\b", paragraph.text[match.end():]) and len(paragraph.text) < 200:
                        present.add(name)
                        kinds.add(word)
                    elif not re.match(r"\s*(?:of|to|under|in)\s+(?:the|that|such)\s+[A-Z]", paragraph.text[match.end():]) or re.match(r"\s*(?:of|to)\s+(?:the|this)\s+(?:Agreement|Contract)", paragraph.text[match.end():]):
                        used[name].append((paragraph, match))
        missing = defaultdict(list)
        for (word, name), places in used.items():
            if (word, name) not in present:
                missing[word].append((name, places))
        for word, items in missing.items():
            title = "Ek" if word == "ek" else word.capitalize()
            names = ", ".join(f"{title} {name}" for name, _ in items[:10]) + (" ..." if len(items) > 10 else "")
            paragraph, match = items[0][1][0]
            there = sorted((n for w, n in present if w == word), key=lambda n: (len(n), n))
            if there:
                self.add("MEDIUM", "missing-attachment", paragraph, f"The text refers to {names}, but this file contains only {title} {', '.join(there[:8])}{' ...' if len(there) > 8 else ''}. Add what is missing or correct the reference.", self.around(paragraph, *match.span()))
            else:
                self.add("LOW", "missing-attachment", paragraph, f"{names}: named in the text and not part of this file. Check that {'they are' if len(items) > 1 else 'it is'} sent along.", self.around(paragraph, *match.span()))

    def numbering(self):
        """Gaps and repeats in numbers that somebody typed. Word's automatic numbers cannot have them."""
        typed = [p for p in self.main if p.typed and p.path and all(part.isdigit() for part in p.path)]
        groups = defaultdict(list)
        for paragraph in typed:
            if len(paragraph.path) > 1 or paragraph.kind == "heading" or re.match(r"[^\W\d]", paragraph.label):
                groups[paragraph.path[:-1]].append(paragraph)
        for parent, items in groups.items():
            numbers = [int(p.path[-1]) for p in items]
            if len(numbers) < 3 or numbers.count(1) > 1 or sum(b <= a for a, b in zip(numbers, numbers[1:])) > max(1, len(numbers) // 5):
                continue  # separate lists, or not a sequence
            for before, after in zip(items, items[1:]):
                one, two = int(before.path[-1]), int(after.path[-1])
                if two == one:
                    self.add("MEDIUM", "numbering", after, f"The number {clause(after.path)} is used twice. A reference to it is ambiguous.", after.text[:90])
                elif one + 1 < two <= one + 3 and (*parent, str(one + 1)) not in self.known:
                    missing = clause((*parent, str(one + 1)))
                    self.add("MEDIUM", "numbering", after, f"The numbering jumps from {clause(before.path)} to {clause(after.path)}. Was {missing} deleted? References after it may be off by one.", after.text[:90])

    # --- defined terms ----------------------------------------------------------------------------------

    def definitions(self):
        """{term: [(paragraph, start, end, is a pointer to another place)]}"""
        found = defaultdict(list)
        for paragraph in self.main:
            text = paragraph.text
            quoted = list(QUOTED.finditer(text))
            for index, match in enumerate(quoted):
                term = (match[1] or match[2]).strip()
                first = next((c for c in term if c.isalpha()), "")
                if not first.isupper() or len(term.split()) > 7:
                    continue
                before, after = text[:match.start()], text[match.end():]
                opened = before.rfind("(")
                inside = opened > before.rfind(")") and ")" in after
                if inside:
                    around = before[opened + 1:] + " " + after[:after.index(")")]
                    if LINK_WORDS.match(re.sub(QUOTED, " ", around)):
                        found[term].append((paragraph, match.start(), match.end(), False))
                        continue
                joined = after
                if index + 1 < len(quoted) and re.fullmatch(r"\s*(?:,|or|and|,\s*(?:or|and)|ve|veya)\s*", text[match.end():quoted[index + 1].start()]):
                    joined = text[quoted[index + 1].end():]
                if re.match(MEANS, joined, re.I) and (match.start() < 40 or not re.match(r"\s*(?:is the|are the|includes?|:)", joined)):
                    found[term].append((paragraph, match.start(), match.end(), bool(POINTER.match(joined))))
                elif TURKISH_NAMED.match(after) or match.start() < 12 and re.match(r"[^.]{0,300}?\b(?:ifade eder|anlam\u0131na gelir)", after) or re.search(r"(?:hereinafter|hereafter|bundan (?:sonra|b\u00f6yle)|k\u0131saca)[^.]{0,40}$|\b(?:is|are|be|deemed|constitutes?|called|termed)\s+(?:to be\s+)?(?:an?\s+|the\s+)?$", before, re.I):
                    found[term].append((paragraph, match.start(), match.end(), False))
            head = re.match(rf"(?:\([a-z]+\)|[\d.]+)?\s*((?:[{UPPER}][\w/&\u2019'-]*\s?(?:of |and |ve )?){{1,6}}?)(?:\s*(?:,|or|and)\s+((?:[{UPPER}][\w-]*\s?){{1,3}}))?\s*(?:shall mean|means?\b|has the meaning|have the meaning|ifade eder)", text)
            if head and not (quoted and quoted[0].start() < head.end()):
                for group in (1, 2):
                    if head[group]:
                        found[head[group].strip()].append((paragraph, head.start(group), head.end(group), bool(POINTER.match(text[head.end():]) or POINTER.match(text[head.end(1):]))))
        return found

    @staticmethod
    def forms(term):
        """Spellings that count as the same term: plural, singular, and with Turkish endings."""
        forms = {term}
        if term.endswith("ies"):
            forms.add(term[:-3] + "y")
        if term.endswith("s"):
            forms |= {term[:-1], term[:-2] if term.endswith("es") else term[:-1]}
        if term.endswith("y"):
            forms.add(term[:-1] + "ies")
        return forms | {term + "s", term + "es"}

    def terms(self):
        found = self.definitions()
        if not found:
            return
        everything = [p for p in self.body if p.text]
        part, parts = 0, {}  # an attached form may name its parties again
        for paragraph in self.main:
            if len(paragraph.text) < 120 and re.match(r"\s*(?:ATTACHMENT|EXHIBIT|SCHEDULE|ANNEX|APPENDIX|EK)\b|\s*(?:Attachment|Exhibit|Schedule|Annex|Appendix|Ek)[\s-]+[A-Z0-9]", paragraph.text):
                part += 1
            parts[id(paragraph)] = part
        texts = "\n".join(p.text for p in everything)
        small = "\n".join(fold(p.text) for p in everything)
        for term, places in found.items():
            real = [p for p in places if not p[3] and parts[id(p[0])] == parts[id(places[0][0])]]
            if len({id(p[0]) for p in real}) > 1 and not term.isupper() and fold(term) not in ("agreement", "contract", "s\u00f6zle\u015fme", "you", "party", "parties"):
                self.add("MEDIUM", "defined-twice", real[1][0], f"\"{term}\" is defined in {len(real)} places. If the two definitions differ, the document has two meanings for one word. Keep one and refer to it.",
                         "; ".join(self.around(p, s, e, 45) for p, s, e, _ in real[:2]))
            pattern = r"(?<!\w)(?:" + "|".join(re.escape(fold(f)) for f in sorted(self.forms(term), key=len, reverse=True)) + r")" + (r"\w*" if self.turkish else r"(?!\w)")
            uses = len(re.findall(pattern, small))
            if uses <= len(places):
                self.add("LOW", "unused-term", places[0][0], f"\"{term}\" is defined and never used. Often a clause that needed it was deleted, or the text says it in other words.", self.around(*places[0][:3]))
        known = {fold(f) for term in found for f in self.forms(term)}
        known_words = {w for k in known for w in k.split()}
        headings = {fold(p.text[len(p.label):] if p.typed else p.text).strip(" .:") for p in self.main if p.kind == "heading" or len(p.text) < 60}
        promised = set()
        for paragraph in everything:
            for match in re.finditer(rf"\b((?:[{UPPER}][\w-]*\s(?:of |and )?){{1,5}})\(as defined (?:below|above|herein|in (?:this|section|clause|article)[^)]{{0,30}}|elsewhere[^)]*)\)", paragraph.text):
                words = match[1].split()
                while words and (fold(words[0]) in ("the", "any", "all", "each", "such", "if", "of", "no") or fold(" ".join(words)) not in known and len(words) > 1 and fold(" ".join(words[1:])) in known):
                    words.pop(0)
                phrase = " ".join(words)
                if phrase and not any(fold(" ".join(words[i:])) in known for i in range(len(words))) and phrase not in promised and not re.search(QUOTE + re.escape(phrase) + r"[,.]?" + QUOTE, texts):
                    promised.add(phrase)
                    self.add("MEDIUM", "undefined-term", paragraph, f"The text says that \"{phrase}\" is defined elsewhere in the document, but no definition was found. Add it or take the promise out.", self.around(paragraph, *match.span()))
        if len(found) < 3:
            return
        candidates, first = Counter(), {}
        for paragraph in everything:
            if paragraph.kind == "heading" or paragraph.text.isupper():
                continue
            for match in CANDIDATE.finditer(paragraph.text):
                phrase = match[1]
                if re.match(r"\s*(?:Act|Code|Law|Rules?|Regulations?|v\.)\b|-", paragraph.text[match.end():]):
                    continue
                candidates[phrase] += 1
                first.setdefault(phrase, (paragraph, match.start(1), match.end(1)))
        shown = 0
        for phrase, count in candidates.most_common():
            words = fold(phrase).replace("-", " ").split()
            stem = {w[:-1] if w.endswith("s") else w for w in words}
            if count < 2 or phrase in promised or fold(phrase) in known or fold(phrase) in headings or set(words) & COMMON or stem & COMMON or all(w in known_words or w.rstrip("s") in known_words for w in words):
                continue
            if self.turkish and any(fold(phrase).startswith(k) for k in known):
                continue
            total = len(re.findall(rf"(?<!\w){re.escape(phrase)}(?!\w)", texts))
            shown += 1
            if total >= 3 and shown <= 12 and not re.search(QUOTE + re.escape(phrase) + r"s?[,.]?" + QUOTE, texts):
                self.add("LOW", "undefined-term", first[phrase][0], f"\"{phrase}\" is written like a defined term ({total} uses), but no definition was found. Define it, use the defined word, or write it small. A proper name needs nothing.", self.around(*first[phrase]))

    # --- leftovers --------------------------------------------------------------------------------------

    def leftovers(self):
        severity = "HIGH" if self.final else "MEDIUM"
        found = defaultdict(list)
        for paragraph in self.body:
            text = paragraph.text
            if paragraph.prompt:
                found["placeholder"].append((paragraph, text[:60]))
            taken = []
            for kind, pattern in LEFTOVERS:
                for match in pattern.finditer(text):
                    if any(s < match.end() and match.start() < e for s, e in taken):
                        continue
                    if kind == "bracket" and (re.fullmatch(r"\[[a-z]\]|\[\d[\d,\s\u2013-]*\]|\[[^\W\d]\w{0,20}\](?=\w)", match.group()) or re.search(r"\w$", text[:match.start()]) and re.match(r"\[\w+\]", match.group())):
                        continue
                    if kind == "bracket" and not self.document.is_word and re.match(r"[(\[:]", text[match.end():]):
                        continue
                    taken.append(match.span())
                    found[kind].append((paragraph, match.group()[:60]))
        what = {"blank": ("blank to fill in", "blanks to fill in"), "placeholder": ("placeholder", "placeholders"), "bracket": ("piece of text in square brackets, usually an open choice or a drafting note", "pieces of text in square brackets, usually open choices or drafting notes")}
        for kind, places in found.items():
            examples = list(dict.fromkeys(e for _, e in places))
            signature = kind == "blank" and all(re.match(r"(?i)\W*(?:signature|signed by|name|print(?:ed)? name|title|date|by|witness|imza|\u0130mza|ad\u0131|soyad|tarih|ka\u015fe|unvan)\b", p.text) or re.fullmatch(r"[^.;]{0,40}:|\W*\w{0,3}\W*", re.sub(r"_{3,}|\u2026+|\.{3,}", " ", p.text).strip()) for p, _ in places)
            if signature:
                self.report.note(f"{self.document.path.name}: {len(places)} blanks look like signature lines.")
                continue
            self.add(severity, "leftover", places[0][0], f"{len(places)} {what[kind][len(places) > 1]}. Fill in or take out before anyone signs.",
                     ("clauses: " + ", ".join(list(dict.fromkeys(clause(p.path) for p, _ in places if p.path))[:8]) + "; " if any(p.path for p, _ in places) else "") + " | ".join(examples[:5]))

    def word_marks(self):
        document = self.document
        if not document.is_word:
            return
        severity = "HIGH" if self.final else "MEDIUM"
        changed = [p for p in document.paragraphs if p.inserted or p.deleted]
        if changed:
            self.add(severity, "tracked-change", changed[0], f"{len(changed)} paragraphs still hold tracked changes from {document.authors or 1} {'person' if document.authors < 2 else 'people'}. Whoever opens the file sees the old wording. Accept or reject each one.",
                     (f"added: {' '.join(changed[0].inserted)[:70]}" if changed[0].inserted else "") + (f" deleted: {' '.join(changed[0].deleted)[:70]}" if changed[0].deleted else ""))
        if document.comments:
            self.add(severity, "comment", None, f"{len(document.comments)} comments are in the file. They go to the other side with it. Read and delete them.", " | ".join(c[:60] for c in document.comments[:3]))
        marked = [p for p in document.paragraphs if p.highlighted]
        if marked:
            self.add(severity, "highlight", marked[0], f"{len(marked)} paragraphs have highlighted text, usually a mark for something open.", " | ".join("".join(p.highlighted)[:50] for p in marked[:4]))

    # --- facts ------------------------------------------------------------------------------------------

    def dates(self):
        for paragraph in self.body:
            for start, end, value, text, weekday in find_dates(paragraph.text):
                if value is None:
                    self.add("HIGH", "impossible-date", paragraph, f"The date {text} does not exist. Correct it; a deadline that hangs on it is open to dispute.", self.around(paragraph, start, end))
                elif weekday is not None and weekday != value.weekday():
                    self.add("HIGH", "weekday-mismatch", paragraph, f"{value.isoformat()} is a {WEEKDAY[value.weekday()]}, but the text says {WEEKDAY[weekday]}. Find out whether the day or the date is meant.", self.around(paragraph, start, end))

    def amounts(self):
        comma = comma_decimals(" ".join(p.text for p in self.body), language(" ".join(p.text for p in self.main[:400])))
        for paragraph in self.body:
            for text, value, figure in words_against_figures(paragraph.text):
                self.add("HIGH", "words-against-figures", paragraph, f"The words say {in_form(value, comma)}, the figure says {figure}. Which one counts is then open to dispute. Make both the same.", text)

    def companies(self):
        """One company with two legal forms or two spellings."""
        names = defaultdict(dict)
        for paragraph in self.body:
            for match in COMPANY.finditer(paragraph.text):
                words = match[1].replace(",", " ").split()
                while words and (fold(words[0]) == "agreement" or words[0].lower() in ("the", "and", "between", "by", "with", "of", "for", "to", "from", "in", "at", "this", "ve", "ile")):
                    words.pop(0)
                if words:
                    form = re.sub(r"[.\s]", "", match[2]).lower()
                    form = {"limited": "ltd", "incorporated": "inc", "corporation": "corp", "anonim\u015firketi": "a\u015f", "limited\u015firketi": "ltd\u015fti"}.get(form, form)
                    names[fold(" ".join(words))].setdefault(form, (paragraph, match.group().strip()))
        families = ({"ltd", "plc", "llp"}, {"inc", "corp", "llc", "lp"}, {"a\u015f", "ltd\u015fti"}, {"gmbh", "ag"}, {"bv", "nv"})
        for base, every in names.items():
            for family in families:  # an Inc. and a B.V. are a group; an Inc. and an LLC of one name are a slip
                forms = {k: v for k, v in every.items() if k in family}
                if len(forms) < 2:
                    continue
                shown = [f[1] for f in forms.values()]
                self.add("MEDIUM", "party-name", list(forms.values())[1][0], f"One company appears with different legal forms: {'; '.join(shown[:4])}. They would be different companies. Take the name from the company register.")
        bases = sorted(names)
        for index, one in enumerate(bases[:300]):
            for two in bases[index + 1:300]:
                bare = [w.translate(str.maketrans("\u0131\u011f\u00fc\u015f\u00f6\u00e7", "igusoc")) for w in (one, two)]
                if len(one) >= 6 and one not in two and two not in one and (bare[0] == bare[1] or SequenceMatcher(None, *bare).ratio() >= 0.88):
                    a, b = next(iter(names[one].values())), next(iter(names[two].values()))
                    self.add("MEDIUM", "party-name", b[0], f"Two very similar company names: {a[1]} and {b[1]}. Check whether one is a typing error.")

    def obligations(self):
        """The list for the reader: who must, may, or must not do what."""
        lang = language(" ".join(p.text for p in self.main[:400]))
        parties, out, counts, unnamed = Parties([p.text for p in self.main], lang), [], Counter(), 0
        opened = None  # (path, kind, who) of "The Tenant shall not:", whose list items carry the duty on
        for paragraph in self.main:
            inherited = opened if opened and paragraph.path[:len(opened[0])] == opened[0] and len(paragraph.path) > len(opened[0]) else None
            opened = inherited
            for sentence in re.split(r"(?<=[.;])(?<!\d\.)(?<!\bLtd\.)(?<!\u015eti\.)(?<!\bNo\.)(?<!\bInc\.)(?<!\bAbs\.)(?<!\bNr\.)\s+(?=[^\W\d_a-z\u00e7\u011f\u0131\u00f6\u015f\u00fc])", paragraph.text):
                bare = re.sub(r"(?i)olarak an\u0131lacakt\u0131r", "", sentence)
                known = duties(same_words(bare, lang), lang, parties)[0]
                kind = next((k for k, pattern in MODALS if pattern.search(bare)), None)
                if lang != "en" and kind is None and known:  # "öder" and "hat zu zahlen" are duties without a "shall"
                    kind = next(MODAL_NAMES[k] for k in ("forbids", "requires", "allows") if any(d.kind == k for d in known))
                if kind is None and inherited:
                    kind, who = inherited[1:]
                    out.append(f"  {clause(paragraph.path):<12} {kind:<9} {' and '.join(who) or '?':<14} {apei_report.one_line(sentence, 170)}")
                elif kind:
                    counts[kind] += 1
                    who = next((d.who for d in known if d.who and MODAL_NAMES[d.kind] == kind.replace("will", "must")), ())
                    unnamed += not who
                    path, line = self.document.where(paragraph)
                    place = clause(paragraph.path) or (f"line {line}" if line else f"paragraph {paragraph.line}")
                    out.append(f"  {place:<12} {kind:<9} {' and '.join(who) or '?':<14} {apei_report.one_line(sentence, 170)}")
                    if sentence.rstrip().endswith(":") and paragraph.path:
                        opened = (paragraph.path, kind, who)
        name = self.document.path.name
        if lang == "en" and not counts and len(re.findall(r"\b(?:the|and|of)\b", " ".join(p.text for p in self.main), re.I)) < 5:
            self.report.skip(self.document.path, "the list of duties: duty words are known in English, Turkish, and German")
        self.report.note(f"{name}: " + (", ".join(f"{n} {k}" for k, n in counts.most_common()) or "no duty words found") + ". The wording decides, so read each clause. The list is not complete: a duty in other words (\"is responsible for\", \"is payable\") is not in it.")
        if unnamed:
            self.report.note(f"A ? stands where the script found no party in the sentence ({unnamed} times). That is common in passive sentences; look who is meant.")
        if lang == "tr":
            self.report.note("Turkish duties in the present tense (\u00f6der, teslim eder) are found by the ending of the verb. A plain statement can be among them, and a sentence that ends in another way can be missing.")
        for line in out:
            self.report.note(line)


def main():
    parser = argparse.ArgumentParser(description="Checks references, defined terms, leftovers, dates, and amounts in .docx, .md, .txt, and .pdf documents. Structure only, no legal advice.")
    parser.add_argument("paths", nargs="*", default=["."], help="documents or folders (default: this folder)")
    parser.add_argument("--final", action="store_true", help="the document goes out for signature: blanks, comments, and tracked changes are errors")
    parser.add_argument("--obligations", action="store_true", help="list every sentence with shall, must, may, or shall not")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("document-check", "document")
    for path in documents(args.paths, report):
        try:
            document = read_document(path)
        except DocumentError as error:
            report.skip(path, str(error))
            continue
        if not document.paragraphs:
            report.skip(path, "has no text")
            continue
        checker = Checker(report, document, args.final)
        checker.run()
        if document.source:
            report.note(f"{Path(path).name} was {document.source}.")
        if args.obligations:
            checker.obligations()
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
