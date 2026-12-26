#!/usr/bin/env python3
"""Reads a specification and lists what a developer or tester cannot act on.

    check_spec.py docs/prd.md                      one or more files (Markdown, text, Word, HTML, CSV with one story in each row)
    check_spec.py specs/ --tests tests/            also: requirement ids that no test names, and ids in tests that the spec lacks
    check_spec.py docs/prd.md --base main          only findings on lines that this branch added

Checked: user stories without acceptance criteria, requirements that only a vague word describes (English and Turkish), two values for the
same named quantity, ids that are defined twice or never, open points (TBD), an item both in and out of scope, abbreviations that are never
explained, and a missing list of non-goals or a success measure without a starting value.
Exit code: 0 = nothing HIGH, 1 = HIGH finding, 2 = a file could not be read, or no requirement was found. No network.
Standard library only.
"""

import argparse
import difflib
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402
import plaintext  # noqa: E402
from specwords import BLANK, KNOWN, MODAL, NAMES, OPEN, SECTIONS, VAGUE, WEAK  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
SUFFIXES = {".md", ".markdown", ".mdx", ".rst", ".txt", ".docx", ".html", ".htm", ".csv", ".tsv", ".adoc"}
ID = re.compile(r"\b((?:[A-Z][A-Z0-9]{0,9}-)+\d{1,5}(?:\.\d{1,3})*[a-z]?|(?:FR|NFR|US|REQ|AC|UC|BR|SR|TR|SC|R|F|G|S)-?\d{1,4}(?:\.\d{1,3})*[a-z]?)(?![\w-]|\.\d)")
NOT_IDS = re.compile(r"^(?:UTF|ISO|RFC|SHA|AES|RSA|MD|HTTP|TLS|SSL|IPV|ES|H|MP|COVID|GPT|CVE|CWE|PEP|WCAG|P|V|Q|T|A|B|C|E|X|N|M|L|K|I|S3|F\d+|EC\d|RS|HS|BASE|WIN|MAC|IOS|LTE|USB|CP|EN|DIN|TS|BCP|STD|SOC|PCI|NIST|FIPS|GB|JIS|LATIN|WINDOWS|CC|OWASP|SLSA|ADR|PSD|PM|AM|BM|TOP|UTC|GMT|G|R)-?\d", re.I)
STORY = re.compile(r"\bAs an? [^.\n]{2,80}?[, ]+\s*I (?:want|need|can|would like|should|expect|must)\b|\bBir [^.\n]{2,60} olarak\b", re.I)
GHERKIN = re.compile(r"^\W*(?:given|when|then|scenario|and|diyelim|eğer|o zaman|senaryo)\b", re.I | re.M)
NUMBER = re.compile(r"(?<![\w.,-])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(%|percent\b|per cent\b|(?:milli)?seconds?\b|secs?\b|ms\b|s\b|minutes?\b|mins?\b|hours?\b|hrs?\b|h\b|days?\b|weeks?\b|months?\b|years?\b|kb\b|mb\b|gb\b|tb\b|users?\b|requests?\b|characters?\b|chars?\b|items?\b|rows?\b|records?\b|attempts?\b|"
                    r"retries\b|pages?\b|files?\b|saniye\b|dakika\b|saat\b|gün\b|hafta\b|ay\b|yıl\b|kullanıcı\b|istek\b|karakter\b|deneme\b|kayıt\b|px\b|usd\b|eur\b|tl\b)?", re.I)
MEASURED = re.compile(r"\d")
UNITS = {"ms": ("time", 0.001), "millisecond": ("time", 0.001), "s": ("time", 1), "sec": ("time", 1), "second": ("time", 1), "saniye": ("time", 1), "min": ("time", 60), "minute": ("time", 60), "dakika": ("time", 60), "h": ("time", 3600), "hr": ("time", 3600), "hour": ("time", 3600), "saat": ("time", 3600),
         "day": ("time", 86400), "gün": ("time", 86400), "week": ("time", 604800), "hafta": ("time", 604800), "month": ("month", 1), "ay": ("month", 1), "year": ("month", 12), "yıl": ("month", 12), "kb": ("size", 1), "mb": ("size", 1024), "gb": ("size", 1024 ** 2), "tb": ("size", 1024 ** 3), "%": ("percent", 1), "percent": ("percent", 1), "per cent": ("percent", 1)}
ABBREVIATION = re.compile(r"(?<![\w./&#$@<-])([A-Z][A-Z0-9]{1,5}(?:/[A-Z]{1,4})?)(s?)(?![\w/&-]|\.\w)")


# A goal that already is a measure: "reduce repeated searches by 30%", "from 4% to 12%", "tekrarlanan aramaları %30 azaltmak".
CHANGE = re.compile(r"\b(?:reduc|cut|lower|decreas|increas|rais|grow|improv|doubl|halv|artır|arttır|azalt|düşür|yükselt|çıkar)\w*\b[^.\n]{0,80}\d|\d[^.\n]{0,80}\b(?:artır|arttır|azalt|düşür|yükselt|çıkar)\w*|\bfrom\s+[^\s\d]{0,2}\d[^.\n]{0,40}\bto\s+[^\s\d]{0,2}\d", re.I)
LIMIT = re.compile(r"\b(up to|at most|at least|no more than|no fewer than|not more than|a maximum of|a minimum of|max(?:imum)?\.?|min(?:imum)?\.?|en fazla|en çok|en az)\s+(\d{1,3}(?:,\d{3})+|\d+(?:[.,]\d+)?)(?![\d%])(\s?%|\s+[^\W\d_]+)?", re.I)
GENERIC = set("""user users person people member members customer customers system app application must shall should will may can cannot able allow allowed allows be is are has have total overall at once each per single one given any every in the a an of on for to and or
that this it they their them its so kullanıcı kullanıcılar kişi üye sistem bir toplam toplamda aynı anda her bu ve ile için""".split())


class Item:
    """One requirement, story, or criterion with its section names, outermost first."""
    __slots__ = ("block", "text", "line", "trail", "part")

    def __init__(self, block, text, line, trail, part):
        self.block, self.text, self.line, self.trail, self.part = block, text, line, trail, part


class Spec:
    def __init__(self, path, document):
        self.path, self.document, self.items, self.headings = path, document, [], []
        trail = []
        for block in document.blocks:
            if block.kind == "code":
                continue
            if block.kind == "heading" or bold_heading(block):
                level = block.level if block.kind == "heading" else (trail[-1][0] + 1 if trail and trail[-1][0] < 90 else 91 if not trail else trail[-1][0])
                trail = [t for t in trail if t[0] < level]
                name = re.sub(r"[*_:]+$", "", block.text.strip("*_ ")).strip()
                trail.append((level, name))
                self.headings.append((block.line, level, name))
                if block.kind == "heading":
                    self.items.append(Item(block, block.text, block.line, [t[1] for t in trail], "heading"))
                continue
            names = [t[1] for t in trail]
            part = next((p for n in reversed(names) for p in ("criteria", "out", "in", "metric", "open", "glossary", "requirements") if SECTIONS[p].match(n)), "")
            self.items.append(Item(block, block.text, block.line, names, part))

    def parts(self, *wanted):
        return [i for i in self.items if i.part in wanted and i.block.kind != "heading"]

    @property
    def body(self):
        return [i for i in self.items if i.part != "heading"]


def bold_heading(block):
    return block.kind == "text" and "\n" not in block.text and len(block.text) < 60 and any(p.match(block.text.rstrip(":").strip()) for p in SECTIONS.values()) and not block.text.rstrip().endswith((".", ","))


class Checker:
    def __init__(self, report, args):
        self.report, self.args, self.added = report, args, None

    def add(self, severity, rule, spec, line, message, evidence=""):
        if self.added is not None and line not in self.added.get(spec.path, ()):
            return
        self.report.add(severity, rule, spec.path, line, message, evidence, spec.document.lines)

    def check(self, spec):
        found = self.requirements(spec)
        self.report.checked += len(found)
        self.stories(spec)
        self.vague(spec, found)
        self.open_points(spec)
        self.quantities(spec)
        self.scope(spec)
        self.sections(spec, found)
        self.abbreviations(spec)

    @staticmethod
    def requirements(spec):
        """Items that promise something: they have a modal verb, an id, a story, or stand in a list of requirements or criteria."""
        found = []
        for item in spec.body:
            if item.part in ("open", "glossary", "out"):
                continue
            listed = item.block.kind in ("item", "row") and item.part in ("requirements", "criteria")
            if listed or MODAL.search(item.text) and (item.block.kind in ("item", "row") or own_id(item.text)) or STORY.search(item.text):
                found.append(item)
        return found

    def stories(self, spec):
        """A user story needs criteria: below it, in its section, or in its table row."""
        items, bare = spec.items, []
        for index, item in enumerate(items):
            if not STORY.search(item.text) or item.part in ("open", "out") or re.search(r"\[[^\]]*\]|<[a-z ]+>|\{[^}]*\}", STORY.search(item.text).group()):
                continue
            if re.search(r"\bso that\b.*\n.*\n", item.text) and re.search(r"(?m)^[ \t]*[-*]", item.text):
                continue
            level = item.block.level if item.block.kind == "heading" else 99
            covered = item.block.kind == "row" and (len([c for c in item.block.cells if len(c) > 15]) > 1)
            table = spec.path.endswith((".csv", ".tsv"))
            if table:
                covered = any(f.line == item.line and f.text.startswith("Acceptance criteria:") for f in items[index + 1:index + 2]) or bool(GHERKIN.search(item.text))
            for follow in items[index + 1:index + 60] if not table else ():
                if covered or STORY.search(follow.text) or follow.block.kind == "heading" and (follow.block.level <= level and level < 99 or level == 99 and follow.block.level <= self.level_of(items, index)):
                    if not covered and STORY.search(follow.text):
                        # Several stories in a row may share the criteria that follow the last one.
                        continue_group = any(self.criterion(f) for f in items[index + 1:index + 40] if f.trail[:1] == item.trail[:1])
                        covered = continue_group and item.block.kind == "item"
                    break
                if self.criterion(follow):
                    covered = True
                    break
            if not covered:
                bare.append(item)
        if self.added is not None:
            bare = [i for i in bare if i.line in self.added.get(spec.path, ())]
        if bare:
            what = "This story has" if len(bare) == 1 else f"{len(bare)} stories have"
            rest = f" Also lines {', '.join(str(i.line) for i in bare[1:9])}{' and more' if len(bare) > 9 else ''}." if len(bare) > 1 else ""
            shared = bool(spec.parts("criteria")) or spec.path.endswith((".csv", ".tsv")) and any(i.text.startswith("Acceptance criteria:") for i in items)
            self.add(LOW if shared else MEDIUM, "no-criteria", spec, bare[0].line, f"{what} no acceptance criteria of {'its' if len(bare) == 1 else 'their'} own, so nobody can say when {'it is' if len(bare) == 1 else 'each is'} done. " +
                     ("Other criteria exist in the document: say which of them belong to which story, or add some." if shared else "Write two to five checks for each: a normal case, a limit, and a refusal.") + rest, bare[0].text)

    @staticmethod
    def level_of(items, index):
        return next((i.block.level for i in reversed(items[:index]) if i.block.kind == "heading"), 0)

    @staticmethod
    def criterion(item):
        return item.part == "criteria" or bool(GHERKIN.search(item.text)) or any(SECTIONS["criteria"].match(row.strip("*_ ").rstrip(":")) for row in item.text.split("\n")) or bool(re.search(r"\b(?:acceptance criteria|kabul kriter\w*)\b", item.text, re.I))

    def vague(self, spec, found):
        for item in found:
            text = NAMES.sub(lambda m: "x" * len(m.group()), re.sub(r"`[^`]*`|\"[^\"\n]*\"|\u201c[^\u201d\n]*\u201d", lambda m: "x" * len(m.group()), item.text))
            strict = item.part == "criteria" or bool(own_id(item.text))
            for offset, sentence in sentences(text):
                if measured(sentence) or sentence.rstrip().endswith("?"):
                    continue
                for pattern, instead in VAGUE.items():
                    match = re.search(rf"(?<![\w-])(?:{pattern})(?![\w-])", sentence, re.I)
                    if not match:
                        continue
                    weak = bool(WEAK.fullmatch(match.group()))
                    if weak and not strict:
                        continue
                    line = item.block.line_at(offset + match.start())
                    self.add(LOW if weak else MEDIUM, "vague", spec, line, f"\"{match.group()}\" cannot be tested. Write {instead}.", sentence)
                    break

    def open_points(self, spec):
        for item in spec.items:
            if item.part in ("open",):
                continue
            text = re.sub(r"`[^`]*`", lambda m: "x" * len(m.group()), item.text)
            for pattern, what in ((OPEN, "is still open"), (BLANK, "was never filled in")):
                match = pattern.search(text)
                if match:
                    strong = item.part in ("criteria", "requirements", "metric", "in") or own_id(item.text)
                    self.add(MEDIUM if strong else LOW, "open-point", spec, item.block.line_at(match.start()), f"\"{match.group()}\" {what}. Decide it, or move it to the open questions with a name and a date.", item.text)

    def quantities(self, spec):
        """"session timeout: 15 minutes" here and "session timeout of 30 minutes" there."""
        values = defaultdict(list)
        self.limits(spec)
        for item in spec.body:
            if item.part in ("open", "glossary"):
                continue
            for offset, sentence in sentences(item.text):
                if re.search(r"\b(?:from|currently|today|was|previous\w*|instead of|e\.g\.|example|phase|v\d|baseline|if|when|unless|except|for (?:free|paid|admin|enterprise|pro)\w*)\b", sentence, re.I):
                    continue
                for name, value, unit, shown, at in named_values(sentence):
                    values[name, unit].append((value, shown, item.block.line_at(offset + at), " > ".join(item.trail[-1:]), sentence))
        for (name, _), found in values.items():
            different = {}
            for value, shown, line, where, sentence in found:
                different.setdefault(value, (shown, line, where, sentence))
            if len(different) > 1:
                (first, line1, _, _), (second, line2, _, sentence) = list(different.values())[:2]
                if line1 != line2:
                    self.add(MEDIUM, "conflicting-values", spec, line2, f"\"{name}\" is {second} here and {first} on line {line1}. If both are right, name the difference; if not, correct one.", sentence)

    def limits(self, spec):
        """"save up to 20 searches" here and "save up to 50 searches" there: the same sentence with another limit."""
        found = defaultdict(dict)
        for item in spec.body:
            if item.part in ("open", "glossary", "out"):
                continue
            for offset, sentence in sentences(item.text):
                limit = one_limit(without_id(sentence, own_id(sentence)) if own_id(sentence) else sentence)
                if limit:
                    key, value, shown = limit
                    found[key].setdefault(value, (shown, item.block.line_at(offset), sentence))
        for places in found.values():
            if len(places) > 1:
                (first, line1, _), (second, line2, sentence) = list(places.values())[:2]
                if line1 != line2:
                    self.add(MEDIUM, "conflicting-values", spec, line2, f"The limit is \"{second}\" here and \"{first}\" on line {line1}, for the same thing. If both are right, name the difference; if not, correct one.", sentence)

    def scope(self, spec):
        inside, outside = spec.parts("in"), spec.parts("out")
        places = defaultdict(set)
        for item in inside + outside:
            places[" ".join(phrase(item.text))].add(tuple(item.trail))
        for out in outside:
            words = phrase(out.text)
            if len(words) < 1 or len(places[" ".join(words)]) > 2 or out.block.kind not in ("item", "row") or re.fullmatch(r"\W*(?:[\[{<][^\]}>]*[\]}>]|\.{3}|\u2026)\W*", out.text):  # filler of a template
                continue
            for item in inside:
                if item.block.kind not in ("item", "row") or item.trail == out.trail:
                    continue
                other = phrase(item.text)
                if words == other:
                    self.add(HIGH, "in-and-out", spec, out.line, f"Out of scope here, and in scope on line {item.line}. Decide which one holds.", out.text)
                    break
                if min(len(words), len(other)) >= 3 and difflib.SequenceMatcher(None, words, other, autojunk=False).ratio() >= 0.8:
                    self.add(MEDIUM, "in-and-out", spec, out.line, f"Nearly the same as line {item.line}, which is in scope: \"{apei_report.one_line(item.text, 90)}\". Say where the border runs.", out.text)
                    break

    def sections(self, spec, found):
        """Only for a document that reads like a product specification."""
        names = [n for _, _, n in spec.headings]
        has = {p: any(SECTIONS[p].match(n) for n in names) or bool(spec.parts(p)) for p in SECTIONS}
        product = has["in"] or has["metric"] or any(STORY.search(i.text) for i in spec.items) or re.search(r"\bprd\b|product requirements", spec.path + " " + (names[0] if names else ""), re.I)
        if len(found) < 5 or not product or not has["requirements"] and not (has["in"] and has["criteria"]) or spec.path.endswith((".csv", ".tsv")):
            return
        first = spec.headings[0][0] if spec.headings else 1
        everything = "\n".join(i.text for i in spec.items)
        if not has["out"] and not re.search(r"\b(?:out of scope|not in scope|non-goals?|won'?t (?:do|support|build)|kapsam dışı\w*)\b", everything, re.I):
            self.add(LOW, "no-non-goals", spec, first, "The document never says what is left out. Two or three non-goals that somebody would otherwise expect save the longest discussion.")
        metrics = [i for i in spec.parts("metric") if i.block.kind in ("item", "row", "text")]
        if not has["metric"] and not re.search(r"\b(?:success (?:metric|criteri|measure)|kpi|measur\w+ by|başarı ölçüt)\w*", everything, re.I) and not any(CHANGE.search(i.text) for i in spec.parts("in")):
            self.add(LOW, "no-measure", spec, first, "No success measure. Name one number that should change, its value today, the target, and the date you look.")
        elif metrics:
            text = "\n".join(i.text for i in metrics)
            goals = [i for i in metrics if i.block.kind in ("item", "row") and re.search(r"\d|\b(?:increas|reduc|decreas|improv|grow|art|azal)\w*", i.text, re.I)]
            if not MEASURED.search(text):
                real = any(re.search(r"metric|kpi|key result|okr|measure|metrik|ölçüm", n, re.I) for n in metrics[0].trail)
                self.add(MEDIUM if real else LOW, "measure-without-number", spec, metrics[0].line, "The success measures hold no number, so every result will count as success.", metrics[0].text)
            elif goals and not re.search(r"\b(?:from|baseline|current(?:ly)?|today|as[- ]is|now|before|previous\w*|last (?:month|quarter|year)|vs\.?|versus|compared|şu an\w*|mevcut|bugün\w*|başlangıç)\b|\u2192|->", text, re.I):
                self.add(LOW, "measure-without-baseline", spec, goals[0].line, "The success measures name targets, but no value of today. Without it nobody can tell later whether the change did it.", goals[0].text)

    def abbreviations(self, spec):
        text = "\n".join(i.text for i in spec.items)
        explained = {m.group(1).upper() for m in re.finditer(r"\(\s*[\"\u201c]?([A-Z][A-Za-z0-9/]{1,7}?)s?[\"\u201d]?\s*[),;]", text)} | {m.group(1).upper() for m in re.finditer(r"\b([A-Z][A-Z0-9/]{1,7})s?\s*(?:\(\s*[A-Za-z][a-z]+|[:=\u2013\u2014]\s*[A-Z]?[a-z]+|stands for|means|is an?\b)", text)}
        for item in spec.parts("glossary"):
            explained |= {w.upper() for w in re.findall(r"\b[A-Z][A-Za-z0-9/]{1,9}\b", item.text.split("\n")[0][:60])}
        used, prefixes = defaultdict(list), {re.match(r"[A-Z]+", i).group() for i in ID.findall(text)}
        for item in spec.items:
            if item.block.kind == "heading" and item.text.isupper():
                continue
            clean = re.sub(r"`[^`]*`|https?://\S+|\"[^\"\n]*\"", lambda m: " " * len(m.group()), item.text)
            if sum(w.isupper() for w in re.findall(r"[^\W\d_]{2,}", clean)) > 0.5 * max(4, len(re.findall(r"[^\W\d_]{2,}", clean))):
                continue  # a line in capitals
            for match in ABBREVIATION.finditer(clean):
                used[match.group(1)].append(item.block.line_at(match.start()))
        small = set(re.findall(r"(?<![\w-])[a-z]{2,6}(?![\w-])", text))  # "PATH" is only the word path in capitals
        missing = [(name, lines) for name, lines in used.items() if len(lines) >= 2 and name not in KNOWN and name not in explained and name not in prefixes and name.lower() not in small and not re.fullmatch(r"[A-Z]\d+|\w\w?\d\d+", name)]
        if missing and len(missing) <= 25:
            missing.sort(key=lambda m: m[1][0])
            self.add(LOW, "unexplained-abbreviation", spec, missing[0][1][0], f"Used, but never written out: {', '.join(f'{n} (line {lines[0]})' for n, lines in missing[:10])}{' and more' if len(missing) > 10 else ''}. Write each one out once, or add a short glossary.")

    # ids across all files

    def ids(self, specs, tests):
        defined, used = defaultdict(list), defaultdict(list)
        for spec in specs:
            for item in spec.items:
                key = own_id(item.text) if item.block.kind != "row" else next((k for c in item.block.cells[:2] if (k := own_id(c))), "")
                if key:
                    defined[key].append((spec, item))
                for match in ID.finditer(item.text):
                    if match.group(1) != key and not NOT_IDS.match(match.group(1)):
                        used[match.group(1)].append((spec, item, item.block.line_at(match.start())))
        families = defaultdict(set)
        for key in defined:
            families[family(key)].add(key)
        families = {f: keys for f, keys in families.items() if (len(keys) >= 2 or f in ("FR", "NFR", "REQ", "US", "UC", "BR", "AC")) and not NOT_IDS.match(next(iter(keys))) and numbered(keys)}
        defined = {k: v for k, v in defined.items() if family(k) in families}
        for key, places in defined.items():
            same_file = [p for p in places if p[0] is places[0][0] and (p[1].block.kind == "row" or not re.match(r"\s+[a-z]", p[1].text.partition(key)[2]))]  # "FR-3 departs from" talks about it
            if not same_file:
                continue
            texts = {" ".join(phrase(without_id(i.text, key))) for _, i in same_file}
            kinds = {(i.block.kind, tuple(i.trail)) for _, i in same_file}
            if len(same_file) > 1 and len(texts) > 1 and "" not in texts and len({k for k, _ in kinds}) == 1 and not any(a.startswith(b[:40]) or b.startswith(a[:40]) for a in texts for b in texts if a != b) and not any(difflib.SequenceMatcher(None, a, b).ratio() > 0.6 for a in texts for b in texts if a != b):
                if len({t for _, t in kinds}) > 1 and same_file[0][1].block.kind == "row":
                    continue  # the same id in a requirements table and in a tracing table
                spec, item = same_file[1]
                self.add(HIGH, "duplicate-id", spec, item.line, f"{key} is defined twice with different texts (first on line {same_file[0][1].line}). A test or ticket that names it can mean either.", item.text)
        if self.added is not None or len(specs) < 40:
            plain = {re.sub(r"-?0*(\d)", r"-\1", k, count=1) for k in defined}  # AC09 and AC-9 are the same id
            for key, places in used.items():
                if family(key) in families and key not in defined and re.sub(r"-?0*(\d)", r"-\1", key, count=1) not in plain and not any(k.startswith(key + ".") or key.startswith(k + ".") for k in defined):
                    spec, item, line = places[0]
                    self.add(MEDIUM, "unknown-id", spec, line, f"{key} is referred to, but nothing in the files that were read defines it. The {family(key)} ids that exist: {spread(families[family(key)])}.", item.text)
        if tests is not None:
            self.traced(defined, families, tests)

    def traced(self, defined, families, tests):
        named, count = defaultdict(list), 0
        names = "|".join(sorted(map(re.escape, families), key=len, reverse=True)).replace(r"\-", "[-_]?") or "(?!)"
        pattern = re.compile(rf"(?:(?<![A-Za-z0-9])((?i:{names}))|(?<=[a-z])({names}))[-_ ]?0*(\d{{1,5}}(?:[._]\d{{1,3}})*[a-z]?)(?![0-9a-z])")
        for root in tests:
            root = Path(root)
            for path in [root] if root.is_file() else [root / n for n in apei_report.walk(root)]:
                text = apei_report.read_text(path, 3_000_000)
                if text is None:
                    continue
                count += 1
                for number, row in enumerate(text.split("\n"), 1):
                    for match in pattern.finditer(row):
                        named[f"{(match.group(1) or match.group(2)).upper()}-{match.group(3).replace('_', '.')}"].append((path, number))
        if not count:
            self.report.skip(", ".join(map(str, tests)), "no test file could be read")
            return
        known = {f"{family(k)}-{k[len(family(k)):].lstrip('-').lstrip('0') or '0'}": k for k in defined}
        if not defined:
            self.report.skip("--tests", "the specification defines no requirement ids such as REQ-12, so nothing can be traced")
            return
        for dashed, key in known.items():
            spec, item = defined[key][0]
            if item.part not in ("out", "open") and family(key) not in ("AC", "SC", "G", "KR") and dashed not in named and not any(n.startswith(dashed + ".") for n in named):
                self.add(MEDIUM, "no-test", spec, item.line, f"{key}: no file under {', '.join(map(str, tests))} names this id. Either nothing tests it, or the test does not say so.", item.text)
        for name, places in named.items():
            prefix = name.rpartition("-")[0]
            if name not in known and prefix in families and not any(k.startswith(name + ".") or name.startswith(k + ".") for k in known):
                path, number = places[0]
                self.report.add(MEDIUM, "test-for-unknown-id", path, number, f"The test names {name}, which the specification does not define. The requirement was removed or renumbered.")


def own_id(text):
    """The id at the start of a requirement: "REQ-12: ...", "**FR-3** ...", "[US-4] ..."."""
    match = re.match(r"[\W_]*" + ID.pattern + r"(?:\s*[:.)\]|\u2013\u2014-]|\s+\S|\W*$)", text)
    return match.group(1) if match and not NOT_IDS.match(match.group(1)) else ""


def without_id(text, key):
    return text.partition(key)[2].lstrip("*_`]) :.|\u2013\u2014-") or text


def family(key):
    return re.match(r"(?:[A-Z][A-Z0-9]*-)*[A-Z]+", key).group().rstrip("-")


def numbered(keys):
    """REQ-1 to REQ-12 are requirements; PROJ-3856 and PROJ-3860 are tickets, whose text lives in the tracker."""
    numbers = {int(re.search(r"\d+", k[len(family(k)):]).group()) for k in keys}
    return min(numbers) <= 20 or min(numbers) % 100 <= 1 or max(numbers) - min(numbers) <= 3 * len(numbers) and len(numbers) >= 5


def spread(keys):
    ordered = sorted(keys, key=lambda k: [int(n) for n in re.findall(r"\d+", k)])
    return ", ".join(ordered) if len(ordered) <= 4 else f"{ordered[0]} to {ordered[-1]}"


def sentences(text):
    """[(offset, sentence)]"""
    at = 0
    for match in re.finditer(r"(?<=[.!?;])\s+(?=[^\W\da-z]|\W)|\n\s*(?=[-*\u2022])|\s\|\s", text):
        if text[at:match.start()].strip():
            yield at, text[at:match.start()]
        at = match.end()
    if text[at:].strip():
        yield at, text[at:]


def measured(sentence):
    """Whether a sentence has a number that is not only an id, a list number, or a version."""
    rest = ID.sub(" ", sentence)
    rest = re.sub(r"^\W*\d+[.)]\s", " ", rest)
    return bool(re.search(r"\d", rest)) or bool(re.search(r"\b(?:RFC|WCAG|ISO|within (?:one|two|a|an)|at most (?:one|two|three)|exactly (?:one|two)|zero|bir|iki|üç) ", rest))


def phrase(text):
    """The meaning-bearing words of a scope item."""
    text = re.sub(r"\([^)]*\)|`|\*", " ", text.split("\n")[0])
    text = re.split(r"\s[\u2013\u2014-]\s|:\s|\.\s", text)[0]
    stop = "the a an and or of to in on for with support will not no we be is are any this that via by from bir ve ile için de da".split()
    return [re.sub(r"(?<=\w{4})(?:s|ing|ed)$", "", w) for w in re.findall(r"[^\W_]+", text.casefold()) if w not in stop]


def named_values(sentence):
    """(name, value, unit family, shown, offset) for "session timeout: 15 minutes" and "the session timeout is 15 minutes"."""
    for match in re.finditer(r"(?<![\w-])((?:[^\W\d_][\w-]*\s+){0,4}[^\W\d_][\w-]*)\s*(?::|=|\bis\b(?: set to| limited to)?|\bof\b|\bshall be\b|\bmust be\b|\bwill be\b|\bshould be\b)\s*(?:at most|at least|up to|less than|more than|under|max(?:imum)?(?: of)?|min(?:imum)?(?: of)?|<=?|>=?|\u2264|\u2265|exactly)?\s*(?=\d)", sentence):
        if re.search(r"\d-$", sentence[:match.start(1)]):
            continue  # "100-component schematic" and "10-component schematic" are two things
        number = NUMBER.match(sentence, match.end())
        if not number or not number.group(2):
            continue
        words = [w for w in re.findall(r"[^\W_]+", match.group(1).casefold())]
        while words and words[0] in STARTERS:
            words.pop(0)
        words = words[-3:]
        if len(words) < 2 or words[-1] in STARTERS or set(words) & {"total", "each", "every", "between", "least", "most", "first", "second", "than", "within", "after"}:
            continue
        unit = number.group(2).lower().rstrip(".")
        kind, factor = UNITS.get(unit) or UNITS.get(unit.rstrip("s")) or (unit.rstrip("s"), 1)
        yield " ".join(words), round(float(number.group(1).replace(",", "")) * factor, 6), kind, number.group().strip(), match.start(1)


def one_limit(sentence):
    """(what is limited, value, shown) for a sentence with exactly one number, which is a limit; or None."""
    found = list(LIMIT.finditer(sentence))
    if len(found) != 1 or len(re.findall(r"\d+(?:[.,]\d+)*", sentence)) != 1 or not MODAL.search(sentence):
        return None
    match = found[0]
    kind = "min" if re.match(r"at least|no fewer|a min|min|en az", match.group(1), re.I) else "max"
    unit = (match.group(3) or "").strip().casefold()
    family_of, factor = UNITS.get(unit) or UNITS.get(unit.rstrip("s")) or (unit[:6], 1)
    rest = sentence[:match.start()] + " " + sentence[match.end():]
    words = [w for w in re.findall(r"[^\W\d_]+", rest.casefold()) if w not in GENERIC]
    if not family_of or unit in GENERIC or not words:
        return None  # "up to 5" says nothing about what
    return (kind, family_of, *sorted({w[:6] for w in words})), float(match.group(2).replace(",", "")) * factor, " ".join(match.group().split())


STARTERS = set("the a an our their its and or with has have a of for to in on is be that this must shall should will can may system user users if when where which by as at per".split())


def collect(args, report):
    specs = []
    for given in map(Path, args.paths):
        if given.is_dir():
            paths = [(given / n, (given / n).as_posix()) for n in apei_report.walk(given, args.exclude) if Path(n).suffix.lower() in SUFFIXES]
        elif given.is_file() or given.suffix:
            paths = [(given, given.as_posix())]
        else:
            paths = []
            report.skip(given, "does not exist")
        for path, name in paths:
            try:
                document = plaintext.read(path)
            except plaintext.DocError as error:
                report.skip(name, str(error))
                continue
            specs.append(Spec(name, join_columns(document) if path.suffix.lower() in (".csv", ".tsv") else document))
    return specs


def join_columns(document):
    """A story table: one row is one item, and a column of criteria counts as its criteria."""
    if not document.blocks:
        return document
    header = [c.casefold() for c in document.blocks[0].cells]
    criteria = [i for i, h in enumerate(header) if SECTIONS["criteria"].match(h) or "acceptance" in h or "kabul" in h]
    blocks = []
    for block in document.blocks[1:]:
        cells = block.cells + [""] * (len(header) - len(block.cells))
        text = " | ".join(c for i, c in enumerate(cells) if c and i not in criteria)
        blocks.append(plaintext.Block("item", text, block.line, 0, [""]))
        given = " ".join(cells[i] for i in criteria).strip()
        if given:
            blocks.append(plaintext.Block("item", "Acceptance criteria: " + given, block.line, 0, [""]))
    document.blocks = blocks
    return document


def main():
    parser = argparse.ArgumentParser(description="Finds requirements that cannot be tested, contradict each other, or were never decided.")
    parser.add_argument("paths", nargs="+", help="specification files or folders")
    parser.add_argument("--tests", action="append", metavar="PATH", help="tests that should name the requirement ids (can be repeated)")
    parser.add_argument("--base", metavar="REF", help="only findings on lines that this branch added since it left REF")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("spec-check", "requirement")
    specs = collect(args, report)
    checker = Checker(report, args)
    if args.base:
        checker.added = {}
        for spec in specs:
            folder = Path(spec.path).parent
            added = apei_report.added_lines(folder, args.base)
            if added is None:
                report.skip(spec.path, f"git cannot compare with {args.base}")
                return report.finish(args)
            checker.added[spec.path] = set(added.get(Path(spec.path).name, ()))
    for spec in specs:
        checker.check(spec)
    checker.ids(specs, args.tests)
    if specs and not report.checked and not report.incomplete:
        report.skip(", ".join(args.paths[:3]), "no requirement, user story, or acceptance criterion found")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
