#!/usr/bin/env python3
"""Compares the quotations and figures of a draft with its sources, word by word.

    check_quotes.py report.md --sources interviews/ data.csv
    check_quotes.py article.docx --sources sources/ --figures     figures only
    check_quotes.py article.docx --sources sources/ --quotes      quotations only

Every quotation has to occur in a source. Typographic quotes, line breaks, hyphenation, punctuation, capitals, ellipses, and
[insertions] are ignored; a changed, added, or missing word is not, and the difference is printed. Every figure has to occur in a source,
be a rounding of one, or follow from two source figures (which is listed for you to confirm); the rest is reported as unsupported.
Reads Markdown, text, Word, HTML, LaTeX, CSV, JSON, WebVTT, and SubRip. PDF: convert it with pdftotext first. No network.
Exit code: 0 = nothing HIGH, 1 = HIGH finding, 2 = no source could be read, some source could not be read, or nothing to check.
Standard library only.
"""

import argparse
import difflib
import functools
import math
import re
import sys
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402
import plaintext  # noqa: E402
import figures  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
LARGE_TABLE = 1_000  # rows; in raw data this long nearly every small number occurs, so a single cell proves nothing
MIN_WORDS = 5  # shorter phrases in quotation marks are mostly terms, titles, and irony
FILLERS = {"um", "uh", "er", "erm", "hm", "hmm", "mm", "mhm", "ah", "oh", "well", "so", "like", "yeah", "ok", "okay", "right", "you", "know", "i", "mean", "just", "actually", "yani", "şey", "hani", "işte", "ee", "eee"}
NEGATIONS = {"not", "no", "never", "neither", "nor", "nobody", "nothing", "without", "cannot", "deny", "denied", "denies", "false", "wrong", "unless", "hardly", "değil", "hiç", "asla", "yok", "nicht", "kein", "keine", "ne", "pas", "jamais", "nunca"}
TURNS = {"but", "however", "although", "except", "unless", "ama", "ancak", "fakat"}
OPPOSITES = {"increase", "decrease", "increased", "decreased", "increases", "decreases", "increasing", "decreasing", "include", "exclude", "included", "excluded", "includes", "excludes", "legal", "illegal", "able", "unable", "likely", "unlikely", "safe", "unsafe", "hyper", "hypo",
             "accept", "except", "accepted", "excepted", "public", "private", "inflation", "deflation", "import", "export", "imports", "exports", "could", "would", "should"}
STOP = set("""the a an and or of to in on at for from by with as is are was were be been it its this that these those than then we you they he she i our their his her has have had not no but if so
about more most less over under between into out up down all any some each per vs new other which who what when where how can could will would should may might also only such via bir ve ile bu için da de""".split())
_WORD = re.compile(r"\d+(?:[.,\u00a0\u202f']\d+)*|[^\W\d_]+(?:['\u2019\u02bc][^\W\d_]+)*")
_NOISE = re.compile(r"\ue000\d+\ue001|\[\^?\w{1,12}\](?!\()|\[?\b\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?\b\]?")
_CUT = re.compile(r"\[\s*(?:\.\s?){3,}\]|\[\s*\u2026\s*\]|\(\s*(?:\.\.\.|\u2026)\s*\)|(?:\.\s?){3,}|\u2026")
_SPEAKER = re.compile(r"\s*(?:\d+[.:)|]?\s+)?(?:\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s*)?((?:[A-ZÇĞİÖŞÜ][\w.'\u2019-]*|P\d+)(?:\s+[A-ZÇĞİÖŞÜ0-9][\w.'\u2019-]*){0,3})\s*(?:[(\[][^)\]\n]{0,40}[)\]])?:(?=\s|$)")
_SAID = r"(?:said|says|say|told|tells|added|adds|explained|explains|noted|notes|asked|asks|recalled|recalls|argued|argues|replied|replies|admitted|warned|warns|claimed|claims|wrote|writes|stated|states|according to|in the words of|dedi|diyor|belirtti|anlattı|sordu)"
_NO_SPEAKER = {"note", "notes", "warning", "tip", "important", "caution", "example", "examples", "date", "source", "sources", "title", "author", "url", "link", "subject", "summary", "location", "place", "duration", "topic", "participants",
               "transcript", "recording", "recorded", "file", "language", "tarih", "not", "kaynak", "konu", "yer", "süre", "katılımcılar", "datum", "ort", "from", "to", "cc", "http", "https", "todo", "update", "result", "results", "answer",
               "quote", "quotes", "support", "basis", "evidence", "ask", "format", "focus", "metrics", "action", "actions", "goal", "goals", "insight", "insights", "finding", "findings", "theme", "themes", "context", "reason",
               "rationale", "conclusion", "implication", "recommendation", "problem", "solution", "outcome", "impact", "risk", "definition", "description", "method", "approach", "process", "framework", "criteria", "frequency",
               "confidence", "why", "what", "how", "when", "where", "who", "if", "before", "after", "rule", "type", "status", "priority", "owner", "role", "name", "prompt", "response", "output", "input", "zitat", "beispiel",
               "alıntı", "örnek", "bulgu", "amaç"}
_NO_SPEAKER_NUMBER = re.compile(r"(?:step|part|phase|week|day|section|chapter|level|stage|option|example|case|tip|rule|figure|table|adım|bölüm|schritt|teil)\s*\d+$", re.I)
_ASKS = re.compile(r"(?:interviewer|moderator|host|researcher|facilitator|question|q|int|görüşmeci|araştırmacı|soru|s|sunucu|interviewerin|frage)\W*\d*$", re.I)
# The Turkish negative suffix in a verb (gelmedi, gelmemiş, gelmiyor, gelmez, gelmeyecek, gelmeyen, gelmemeli) and -siz.
_TURKISH_NEGATIVE = re.compile(r"\w{2}(?:m[ae](?:d[ıi]|m[ıi]ş|m[ae](?:k|l[ıi]|s[ıi])|z|y[ae]c[ae][kğ]|y[ae]n|y[ae]b[ıi]l|y[ıi]p|y[ıi]nc|s[ae]|s[ıi]n(?:l[ae]r)?$|ks[ıi]z)|m[ıiuü]yor|s[ıiuü]z(?:$|l[ıiuü][kğ]|d[ıiuü]|m[ıiuü]ş|c[ae]|l[ae]r))")
_REFERENCES = re.compile(r"(?:\d+\.?\s*)?(?:references|bibliography|sources|works cited|further reading|notes|endnotes|links|kaynaklar|kaynakça|literatur|quellen)\s*:?$", re.I)


class Word:
    __slots__ = ("norm", "text", "line", "sentence", "speaker")

    def __init__(self, norm, text, line, sentence, speaker):
        self.norm, self.text, self.line, self.sentence, self.speaker = norm, text, line, sentence, speaker


@functools.lru_cache(maxsize=200_000)
def normal(word):
    """One spelling for comparison: lower case, no apostrophes, no thousands separators, ligatures resolved."""
    if word[0].isdigit():
        readings = figures.parse_number(word)
        return format(readings[-1][0].normalize(), "f") if readings and len(readings) == 1 else re.sub(r"[ \u00a0\u202f']", "", word)
    word = unicodedata.normalize("NFKC", word).casefold().replace("\u0307", "")
    return re.sub(r"['\u2019\u02bc]", "", word)


def split_words(text, line=1, sentence=0, speaker=""):
    words, last = [], 0
    clean = _NOISE.sub(lambda m: " " * len(m.group()), text.replace("\u00ad", ""))
    clean = re.sub(r"(?<=[^\W\d_])[-\u2010\u2011]\n\s*(?=[^\W\d_])", lambda m: "-" + " " * (len(m.group()) - 1), clean) if "\n" in clean else clean
    newlines = [i for i, c in enumerate(text.replace("\u00ad", "")) if c == "\n"]
    for match in _WORD.finditer(clean):
        between = clean[last:match.start()]
        if re.search(r"[.!?][\"')\u201d\u2019\]]*\s", between + " " if between.endswith((".", "!", "?")) else between):
            sentence += 1
        words.append(Word(normal(match.group()), match.group(), line + bisect_right(newlines, match.start()), sentence, speaker))
        last = match.end()
    return words, sentence


class Source:
    def __init__(self, path, name, document):
        self.path, self.name, self.blocks = path, name, document.blocks
        self.title = next((b.text for b in document.blocks if b.kind == "heading"), "")
        self.url = (re.search(r"^(?:source|url|link|canonical)\s*:\s*[\"'<]?(https?://[^\s\"'>]+)", document.raw[:3000], re.M | re.I) or [None, ""])[1]
        self.words, self.speakers, sentence, voice = [], set(), 0, ""
        running = _page_furniture(document.raw) if "\f" in document.raw else set()
        labels = Counter(m.group(1).strip() for b in document.blocks if b.kind in ("text", "cue") for row in b.text.split("\n") if (m := _SPEAKER.match(row)))
        turns = sum(count for count in labels.values() if count >= 2)  # a transcript, and not a text with "Note:" here and there
        blocks = sum(b.kind in ("text", "cue") for b in document.blocks)
        people = {name for name in labels if name.casefold() not in _NO_SPEAKER and not set(name.casefold().split()[-1:]) & _NO_SPEAKER and not _NO_SPEAKER_NUMBER.match(name)}
        # One question and one answer is an interview too, when somebody asks or nearly every paragraph starts with a name.
        short = len(people) >= 2 and (any(_ASKS.match(name) for name in people) or blocks >= 2 and sum(labels[n] for n in people) >= 0.8 * blocks)
        named = people if len(people) >= 2 and (turns >= 3 and turns >= 0.4 * blocks and turns >= 2 * len(people) or short) else set()
        self.large, texts = sum(b.kind == "row" for b in document.blocks) > LARGE_TABLE, set()
        for block in document.blocks:
            rows = block.text.split("\n") if named or running else [block.text]
            if self.large and block.kind == "row":  # only cells that hold a phrase, each text once
                rows = [c for c in block.cells if c.count(" ") >= 3 and c not in texts]
                texts.update(rows)
                for cell in rows:
                    words, sentence = split_words(cell, block.line, sentence + 1)
                    self.words += words
                continue
            for offset, row in enumerate(rows):
                if running and re.sub(r"\d+", "#", row.strip("\f ")) in running:
                    continue
                match = _SPEAKER.match(row) if named else None
                if match and match.group(1).strip() in named:
                    voice = match.group(1).strip()
                    row = " " * match.end() + row[match.end():]
                    sentence += 1
                words, sentence = split_words(row, block.line + offset, sentence, voice)
                if block.kind != "cue" and offset == len(rows) - 1:
                    sentence += 1
                self.words += words
        self.speakers = named
        self.starts, parts, at = [], [], 0
        for word in self.words:
            self.starts.append(at)
            parts.append(word.norm)
            at += len(word.norm)
        self.stream, self.size = "".join(parts), at
        self.where = defaultdict(list)
        for index, word in enumerate(self.words):
            self.where[word.norm].append(index)
        self._groups = self._index = None

    def find(self, needle, start=0, limit=None):
        """Word index ranges where the letters of `needle` occur at word borders."""
        at = self.stream.find(needle, self.starts[start] if start < len(self.starts) else self.size)
        while at >= 0:
            first = bisect_right(self.starts, at) - 1
            last = bisect_right(self.starts, at + len(needle) - 1) - 1
            if limit is not None and first > limit:
                return
            end = self.starts[last] + len(self.words[last].norm)
            if self.starts[first] == at and end == at + len(needle):
                yield first, last
            at = self.stream.find(needle, at + 1)

    @property
    def groups(self):
        """Figures that stand together, one group for each paragraph, table row, and table column."""
        if self._groups is None:
            self.read_figures()
        return self._groups

    @property
    def index(self):
        """{size class: [(figure, group)]}, at most three places for each value."""
        if self._index is None:
            self.read_figures()
        return self._index

    def read_figures(self):
        self._groups, self._index, self.dates, seen, texts, tables, table = [], defaultdict(list), [], Counter(), set(), [], []
        self.seen, self.tables = seen, {}  # how often each figure occurs; the table that a row belongs to
        for block in self.blocks:
            row = block.kind == "row"
            if row:
                table.append(block)
                if self.large:
                    cells = [c for c in block.cells if c and c not in texts]  # each different cell text once
                    texts.update(cells)
                    self._add([f for cell in cells for f in figures.cell_figures(cell) if f.kind in ("date", "year") or f.values and 1900 <= f.values[0][0] <= 2100], block, seen)
                    continue
                self._groups.append(self._add([f for cell in block.cells for f in figures.cell_figures(cell)], block, seen))
                continue
            if table:
                tables.append(table)
                table = []
            for part in split_long(block):
                self._groups.append(self._add(figures.scan(part.text, source=True), part, seen))
        for table in [*tables, table]:
            if not self.large and len(table) > 1:
                self.tables.update((id(block), table) for block in table[1:])
            if len(table) > 2:
                self._columns(table)

    def _add(self, found, block, seen):
        group = Group(found, block, "row" if block.kind == "row" else "")
        for figure in found:
            key = place_key(figure)
            seen[key] += 1
            if seen[key] <= 3:
                if figure.kind == "date":
                    self.dates.append((self, group, figure))
                for value, _ in figure.values:
                    self._index[bucket(value)].append((self, group, figure))
        return group

    def _columns(self, table):
        header = table[0].cells
        for column in range(min(len(header), 200)):
            values = [v for block in table[1:] if column < len(block.cells) and (v := figures.plain_value(block.cells[column])) is not None]
            if len(values) >= 2:
                total = sum(values, Decimal(0))
                shares = _SHARE.search(header[column]) or any("%" in b.cells[column] for b in table[1:] if column < len(b.cells)) or all(0 <= v <= 1 for v in values)
                for value, what in ((total, "total"), (total / len(values), "mean")):
                    figure = figures.Figure("percent" if shares else "number", [(value, Decimal(1))], "", 0, 0, f"{what} of column {header[column]!r}")
                    self._groups.append(Group([figure], table[0], "column", stems(header[column])))
        for count, what in ((len(table) - 1, "number of rows below the header"), (len(table), "number of rows")):
            self._groups.append(Group([figures.Figure("number", [(Decimal(count), Decimal(1))], "", 0, 0, what)], table[0], "column", set()))


_SHARE = re.compile(r"%|percent|per cent|\bpct\b|share|rate\b|ratio|proportion|yüzde|oran|prozent|anteil", re.I)


def place_key(figure):
    return figure.kind, figure.unit, str(figure.date) if figure.date else figure.values[0][0]


def split_long(block):
    """A transcript without empty lines is one block; its lines are looked at one by one."""
    rows = block.text.split("\n")
    if len(rows) <= 6:
        return [block]
    return [plaintext.Block(block.kind, row, block.line + i) for i, row in enumerate(rows) if row.strip()]


class Group:
    __slots__ = ("figures", "block", "kind", "_stems")

    def __init__(self, found, block, kind, words=None):
        self.figures, self.block, self.kind, self._stems = found, block, kind, words

    @property
    def stems(self):
        if self._stems is None:
            self._stems = stems(self.block.text)
        return self._stems


def _page_furniture(raw):
    """Headers, footers, and page numbers that pdftotext leaves between two pages."""
    edges = Counter()
    for page in raw.split("\f"):
        rows = [r.strip() for r in page.split("\n") if r.strip()]
        edges.update({re.sub(r"\d+", "#", r) for r in rows[:2] + rows[-2:]})
    return {row for row, count in edges.items() if count >= 3 or row == "#"}


def stems(text):
    return {w.casefold()[:5] for w in re.findall(r"[^\W\d_]{3,}", text) if w.casefold() not in STOP}


class Quote:
    def __init__(self, block, start, end, inner, kind):
        self.block, self.start, self.end, self.text, self.kind = block, start, end, inner, kind
        self.line = block.line_at(start)
        self.words = split_words(re.sub(r"\[(\w)\]", r"\1", inner))[0]


_PAIRS = (("\u201c", "\u201d\u201c"), ("\u00ab", "\u00bb"), ("\u201e", "\u201c\u201d"), ("\u300c", "\u300d"))


def quotes_in(block):
    """Quotations of a paragraph: curly, straight, low, and angle quotation marks, or a whole block quotation."""
    text = re.sub(r"`[^`]*`", lambda m: re.sub(r"[^\n]", "\x02", m.group()), block.text)
    if block.kind == "quote" and not re.match(r"\s*(?:\[!|\*\*|note\b|tip\b|warning\b|important\b|not:)", block.text, re.I):
        body = re.split(r"\n\s*(?=[\u2014\u2013-]{1,3}\s?\w)", text)[0].strip(" \n\"\u201c\u201d")
        start = text.find(body)
        return [Quote(block, start, start + len(body), body, "block")]
    found, at = [], 0
    while at < len(text):
        char = text[at]
        closers = next((c for o, c in _PAIRS if o == char), None)
        if closers:
            end = min((i for c in closers if (i := text.find(c, at + 1)) >= 0), default=-1)
            following = text.find(char, at + 1)
            if end < 0 or 0 <= following < end and char not in closers:
                end = -1 if end < 0 else end
            if end < 0:
                end = len(text)
        elif char == '"' and (at == 0 or not (text[at - 1].isalnum() or text[at - 1] in "=\\")) and at + 1 < len(text) and not text[at + 1].isspace():
            end = next((i for i in range(at + 1, len(text)) if text[i] == '"' and not text[i - 1].isspace() and (i + 1 == len(text) or not text[i + 1].isalnum())), -1)
            if end < 0:
                at += 1
                continue
        else:
            at += 1
            continue
        found.append(Quote(block, at + 1, end, text[at + 1:end], "inline"))
        at = end + 1
    return found


class Checker:
    def __init__(self, report, draft, sources, unread):
        self.report, self.draft, self.sources, self.unread = report, draft, sources, unread
        self.path = str(draft.path)
        self.all_sources = "the source" if len(sources) == 1 else f"the {len(sources)} sources that were read"
        self.targets, self.footnotes, self.counts, self.derived, self.approximate, self.in_tables = [], {}, Counter(), [], [], []
        self.people = defaultdict(list)  # last word of a name: every label that ends with it, as "CARROLL" and "DAVID CARROLL"
        for label in sorted({s for source in sources for s in source.speakers}):
            if len(label) > 2 and not re.match(r"(?:interviewer|speaker|q|a|host|moderator)\b", label, re.I):
                self.people[label.casefold().split()[-1]].append(label)

    def add(self, severity, rule, line, message, evidence=""):
        self.report.add(severity, rule, self.path, line, message, evidence, self.draft.lines)

    # where a sentence says it comes from

    def cited(self, text, start, end, only_after=False):
        """The sources that the sentence around a quotation or figure names."""
        after = re.split(r"(?<=[.!?])[\s\"\u201d]+(?=[A-ZÇĞİÖŞÜ\u201c\"])", text[end:end + 400])
        after = after[0] if len(after[0]) > 3 or len(after) == 1 else after[0] + after[1][:0]
        tail = re.match(r"[^\w\ue000]*(?:\ue000\d+\ue001\s?)+", text[end:end + 400])
        near = after if "\ue000" in after else tail.group() if tail else after
        names = self.resolve(near)
        if not names and not only_after:
            before = re.split(r"(?<=[.!?])\s+(?=[A-ZÇĞİÖŞÜ\u201c\"])", text[max(0, start - 300):start])[-1]
            names = self.resolve(before)
        return names

    def elsewhere(self, text, start, end):
        """The web page that a sentence cites and that is not among the sources, or an empty string."""
        window = text[max(0, start - 200):start].rpartition(". ")[2] + re.split(r"(?<=[.!?])\s+(?=[A-Z\u201c\"])", text[end:end + 300])[0]
        for index in re.findall(r"\ue000(\d+)\ue001", window):
            kind, value = self.targets[int(index)]
            value = self.footnotes.get(value, "") if kind == "note" else value
            match = re.search(r"https?://([^/\s]+)", value)
            if match and not self.target(self.targets[int(index)]):
                return match.group(1)
        return ""

    def resolve(self, text):
        found = set()
        for index in re.findall(r"\ue000(\d+)\ue001", text):
            found |= self.target(self.targets[int(index)])
        plain = " ".join(w.casefold() for w in re.findall(r"\w+", re.sub(r"\ue000\d+\ue001", " ", text)))
        for source in self.sources:
            stem = " ".join(w.casefold() for w in re.findall(r"[^\W_]+", source.path.stem))
            if len(stem) > 3 and (re.search(r"\d", stem) or " " in stem or source.path.name.casefold() in text.casefold()) and re.search(rf"\b{re.escape(stem)}\b", plain.replace("_", " ")):
                found.add(source)
        return found

    def target(self, target):
        """The sources that a link target, a footnote, or an entry of the reference list means."""
        kind, value = target
        if kind == "note":
            value = self.footnotes.get(value, "")
            if not value:
                return set()
        found = set()
        for source in self.sources:
            if source.path.name in value or source.url and source.url.rstrip("/") in value or len(source.title) > 12 and source.title.casefold() in value.casefold():
                found.add(source)
            elif kind == "link" and value.startswith("http") and len(source.path.stem) > 7 and source.path.stem.casefold() in value.casefold():
                found.add(source)
        return found

    # quotations

    def quote(self, quote):
        if len(quote.words) < 2 or re.match(r"\S+$", quote.text.strip()):
            return False
        text = quote.block.text
        pieces = [[w.norm for w in split_words(p)[0]] for p in self.pieces(quote.text)]
        pieces = [p for p in pieces if p]
        if not pieces:
            return False
        short = len(quote.words) < MIN_WORDS
        places = [(source, spans) for source in self.sources for spans in self.occurrences(source, pieces)] if not short else \
            next(([(source, spans[0])] for source in self.sources if (spans := self.occurrences(source, pieces, 1))), [])
        self.report.checked += 1
        if places:
            self.counts["verbatim"] += 1
            if not short:
                self.placed(quote, text, places)
            return True
        if short:
            self.counts["short"] += 1
            who = self.credited(text, quote)
            if who:
                self.add(MEDIUM, "quote-not-found", quote.line, f"The draft gives these words to {who}, and they are not in {self.all_sources}.", show(quote.text))
            return False
        self.missing(quote, pieces)
        return False

    @staticmethod
    def pieces(text):
        """Splits a quotation at ellipses and [insertions]; "[T]he" is one word."""
        text = re.sub(r"\[(\w{1,2})\](?=\w)", r"\1", text)
        text = re.sub(r"\[(?:sic|emphasis [^\]]*|italics [^\]]*)\]", " ", text, flags=re.I)
        text = _CUT.sub("\x03", text)
        return re.split(r"\x03|\[[^\]\ue000]*\]", text)

    @staticmethod
    def occurrences(source, pieces, limit=6):
        """Up to `limit` places where all pieces follow each other: a list of (first word, last word) for each piece."""
        found = []
        if len(pieces) > 1:  # the ellipsis may be a pause that the source has too
            for span in source.find("".join(w for p in pieces for w in p)):
                return [[span]]
        first = max(pieces, key=lambda p: len("".join(p))) if len(pieces) > 1 else pieces[0]
        if "".join(first) not in source.stream:
            return found
        for start, end in source.find("".join(pieces[0])):
            spans = [(start, end)]
            for piece in pieces[1:]:
                follow = next(source.find("".join(piece), spans[-1][1] + 1, spans[-1][1] + 600), None)
                if follow is None:
                    break
                spans.append(follow)
            if len(spans) == len(pieces):
                found.append(spans)
                if len(found) == (limit if len(pieces) == 1 else 60):
                    break
        return sorted(found, key=lambda spans: spans[-1][1] - spans[0][0])[:limit] if len(pieces) > 1 else found

    def placed(self, quote, text, places):
        """The words are right. Are the source, the speaker, and the cut?"""
        holders = {source for source, _ in places}
        cited = self.cited(text, quote.start, quote.end)
        source, spans = next(((s, p) for s, p in places if s in cited), places[0])
        first, last = source.words[spans[0][0]], source.words[spans[-1][1]]
        if cited and not cited & holders:
            self.add(HIGH, "wrong-source", quote.line, f"These words are not in {names(cited)}, which the sentence cites. They are in {names(holders)}.", f"{source.name}:{first.line}: {show(quote.text)}")
        elif not cited and len(holders) > 1:
            self.add(LOW, "ambiguous-quote", quote.line, f"These words occur in {len(holders)} sources ({names(holders)}). Say which one is meant.", show(quote.text))
        voices = {s.words[p[0][0]].speaker for s, p in places if s in (cited & holders or holders)}
        named = self.credited(text, quote)
        if "" in voices and self.somebody(text, quote):
            self.counts["speakers"] += 1
        elif voices and "" not in voices and not named:
            self.counts["unnamed"] += 1
        if named and voices and "" not in voices and not voices & set(named):
            self.add(HIGH, "wrong-speaker", quote.line, f"The draft gives these words to {named[0]}, but in {source.name}:{first.line} the speaker is {' or '.join(sorted(voices))}.", show(quote.text))
        elif len({source.words[a].speaker for a, _ in spans} | {last.speaker}) > 1:
            self.add(HIGH, "two-speakers", quote.line, f"The quotation joins words of different speakers ({source.name}:{first.line} to {last.line}).", show(quote.text))
        for (_, left), (right, _) in zip(spans, spans[1:]):
            cut = source.words[left + 1:right]
            sharp = next((w for w in cut if w.norm in NEGATIONS | TURNS or w.norm.endswith("nt") and w.text[-2:-1] in "'\u2019"), None)
            if sharp and len(cut) <= 80:
                self.add(MEDIUM, "cut-changes-meaning", quote.line, f"The words left out contain \"{sharp.text}\" ({source.name}:{sharp.line}). Check that the shortened quotation still says what the speaker said.",
                         "left out: " + " ".join(w.text for w in cut))
            elif len(cut) > 300:
                self.add(MEDIUM, "far-apart", quote.line, f"The parts around the ellipsis stand {len(cut)} words apart in {source.name}. Make it two quotations.", show(quote.text))
        start = spans[0][0]
        lead = []
        for word in reversed(source.words[max(0, start - 6):start]):
            if word.sentence != first.sentence or word.speaker != first.speaker:
                break
            lead.append(word)
        negation = next((w for w in lead if w.norm in NEGATIONS or w.norm.endswith("nt") and "t" == w.text[-1] and w.text[-2:-1] in "'\u2019"), None)
        around = {w.norm for w in split_words(text[max(0, quote.start - 120):quote.start])[0]}
        if negation and not around & NEGATIONS and not any(w.endswith("nt") for w in around):
            lead.reverse()
            self.add(MEDIUM, "negation-before-quote", quote.line, f"In {source.name}:{first.line} the same sentence begins with \"{' '.join(w.text for w in lead)}\". Quoted from the middle, it can say the opposite.", show(quote.text))

    def labels(self, name):
        """The labels in the sources that can mean the person whom the draft calls `name` ("Ann Kaya", "Kaya", "Dr. Kaya")."""
        def given(text):
            return [w for w in (w.strip(".'").casefold() for w in text.split()[:-1]) if w and w not in ("mr", "mrs", "ms", "dr", "prof", "professor", "sir", "by", "the")]
        known, own = self.people.get(name.split()[-1].strip(".'").casefold(), []), given(name)
        fit = [label for label in known if not own or not given(label) or own[0].startswith(given(label)[0]) or given(label)[0].startswith(own[0])]
        return fit or known

    def credited(self, text, quote):
        """The labels of the known speaker whom the draft names next to the quotation, or an empty list."""
        if not self.people:
            return []
        after, before = text[quote.end:quote.end + 70], text[max(0, quote.start - 70):quote.start]
        for pattern, piece in ((rf"^\W*{_SAID}\s+((?:[\w.'-]+\s?){{1,3}})", after), (rf"^\W*((?:[\w.'-]+\s){{1,3}}){_SAID}\b", after), (rf"((?:[\w.'-]+\s){{1,3}}){_SAID}\W*(?:that\W*)?$", before),
                               (rf"{_SAID}\s+((?:[\w.'-]+\s?){{1,3}})[,:]?\W*$", before)):
            match = re.search(pattern, piece, re.I)
            if match:
                written = []
                for word in re.findall(r"[\w'-]+", match.group(1)):
                    written += [word] if word[0].isupper() else []
                    if word[0].isupper() and word.casefold() in self.people:
                        return self.labels(" ".join(written))
        name = r"((?:[A-ZÇĞİÖŞÜ][\w.'-]*\s?){1,3})"
        # `Ann: "..."`, `"..." - Ann, teacher` at the end of a line, `"..." (Ann)` or `(Ann, 2024)`
        match = re.search(rf"(?:^|[.!?\n])[\s*_>-]*{name}[*_]*:[\s*_]*\W?$", before) \
            or re.match(rf"\W?\s*(?:[\u2014\u2013]\s*{name}(?=\.?\s*(?:\n|$)|,[^.,!?\n]{{0,40}}(?:\n|$))|\(\s*{name.replace('(', '(?P<second>', 1)}(?=\)|,[^.,()]{{0,30}}\)))", after)
        found = next(filter(None, match.groups()), "").split() if match else []
        return self.labels(" ".join(found)) if found else []

    @staticmethod
    def somebody(text, quote):
        """Whether the draft gives the words to a person by name."""
        after, before = text[quote.end:quote.end + 70], text[max(0, quote.start - 70):quote.start]
        name = r"[A-ZÇĞİÖŞÜ][\w'-]+(?:\s+[A-ZÇĞİÖŞÜ][\w'-]+)+"
        return bool(re.search(rf"^\W*(?i:{_SAID})\s+{name}|^\W*{name}\s+(?i:{_SAID})\b", after) or re.search(rf"{name}\s+(?i:{_SAID})\W*(?:that\W*)?$|{name}:\W*$", before))

    def missing(self, quote, pieces):
        wanted = [w for piece in pieces for w in piece]
        shown = [w for p in self.pieces(quote.text) for w in split_words(p)[0]]
        best = max((self.nearest(source, wanted) for source in self.sources), key=lambda b: b[0], default=(0, None, 0, 0))
        score, source, start, end = best
        title = sum(w.text[0].isupper() for w in quote.words if len(w.text) > 3) >= 0.7 * max(1, sum(len(w.text) > 3 for w in quote.words))
        unread = f" {len(self.unread)} source{'s' if len(self.unread) > 1 else ''} could not be read, so it may be there." if self.unread else ""
        if score >= (0.65 if len(wanted) >= 8 else 0.75):
            window = source.words[start:end]
            changes, picture = difference(shown, window)
            place = f"{source.name}:{window[0].line}"
            self.counts["altered"] += 1
            only_source = [w for kind, a, b in changes for w in b if kind == "insert"]
            if changes and all(kind == "insert" for kind, _, _ in changes) and all(w in FILLERS for w in only_source):
                self.add(LOW, "cleaned-quote", quote.line, f"Filler words from {place} are left out. Fine in most house styles; know yours.", picture)
            elif changes and all(kind == "replace" and len(a) == len(b) and all(slip(x, y) for x, y in zip(a, b)) for kind, a, b in changes):
                self.add(MEDIUM, "quote-spelling", quote.line, f"Nearly the words of {place}: one or more words are spelled or inflected differently. Copy the source, or mark the change with [brackets].", picture)
            elif changes and all(kind == "insert" for kind, _, _ in changes):
                self.add(HIGH, "silent-cut", quote.line, f"Words of {place} are missing without an ellipsis. Restore them, or mark the cut with \"...\".", picture)
            else:
                self.add(HIGH, "altered-quote", quote.line, f"Not the words of {place}. Quote the source exactly, or remove the quotation marks and paraphrase.", picture)
            return
        self.counts["not found"] += 1
        evidence = show(quote.text) + (f" | closest: {source.name}:{source.words[start].line}: {' '.join(w.text for w in source.words[start:end])}" if source and score >= 0.4 else "")
        cited = self.elsewhere(quote.block.text, quote.start, quote.end)
        if cited:
            self.add(MEDIUM, "source-missing", quote.line, f"The sentence cites a page on {cited} that is not among the sources, and the words are nowhere else. Save the page as text and check again.", evidence)
        elif title:
            self.add(LOW, "title-not-found", quote.line, "In quotation marks and in none of the sources. It looks like a title; if it is a quotation, it has no source.", evidence)
        elif not self.unread and quote.kind != "block" and not self.attributed(quote):
            self.add(MEDIUM, "quote-not-found", quote.line, f"These words are not in {self.all_sources}. If they are your own summary or a label, remove the quotation marks.", evidence)
        elif self.unread or quote.kind == "block":
            self.add(MEDIUM, "quote-not-found", quote.line, f"Not in {self.all_sources}.{unread}" + ("" if unread else " If this block is not a quotation, use another form of emphasis."), evidence)
        else:
            self.add(HIGH, "quote-not-found", quote.line, f"These words are not in {self.all_sources}. Find the source, or remove the quotation marks.", evidence)

    @staticmethod
    def attributed(quote):
        """Whether the draft presents the words as somebody's words, and not as a label of its own."""
        text = quote.block.text
        before, after = text[max(0, quote.start - 60):quote.start - 1], text[quote.end + 1:quote.end + 60]
        return len(quote.words) >= 14 or bool(re.search(r"[:,]\s*$|\bthat\s+$", before) or re.search(rf"\b{_SAID}\b", before + " " + after, re.I) or re.match(r"\s*[(\[\ue000]", after) or re.search(r"[.!?,]\W?$", quote.text))

    @staticmethod
    def nearest(source, wanted):
        """(similarity, source, first word, end) of the passage that is most like the wanted words."""
        votes = Counter()
        known = sorted(((len(source.where[w]), i) for i, w in enumerate(wanted) if w in source.where))
        for count, index in known[:16]:
            if count > 400:
                break
            for place in source.where[wanted[index]]:
                votes[(place - index) // 4] += 1
        best, tried = (0, source, 0, 0), set()
        for bucket, _ in votes.most_common(6):
            if bucket in tried:
                continue
            tried |= {bucket - 1, bucket, bucket + 1}
            start = max(0, bucket * 4 - 6)
            window = [w.norm for w in source.words[start:start + len(wanted) + len(wanted) // 2 + 16]]
            matcher = difflib.SequenceMatcher(None, wanted, window, autojunk=False)
            blocks = [b for b in matcher.get_matching_blocks() if b.size]
            while len(blocks) > 1 and blocks[0].size == 1 and blocks[1].b - blocks[0].b > 4 + blocks[1].a - blocks[0].a:
                blocks.pop(0)
            while len(blocks) > 1 and blocks[-1].size == 1 and blocks[-1].b - blocks[-2].b - blocks[-2].size > 4 + blocks[-1].a - blocks[-2].a - blocks[-2].size:
                blocks.pop()
            if not blocks:
                continue
            first = max(0, blocks[0].b - min(blocks[0].a, 6))
            last = min(len(window), blocks[-1].b + blocks[-1].size + min(len(wanted) - blocks[-1].a - blocks[-1].size, 6))
            score = 2 * sum(b.size for b in blocks) / (len(wanted) + last - first)
            if score > best[0]:
                best = (score, source, start + first, start + last)
        return best

    # figures

    def figure_blocks(self, blocks, quoted):
        self.everything = defaultdict(list)
        for source in self.sources:
            for key, places in source.index.items():
                self.everything[key] += places
        raw = [s.name for s in self.sources if s.large]
        if raw:
            self.report.note(f"Raw data ({', '.join(raw[:4])}{' and more' if len(raw) > 4 else ''}): only column totals, means, the number of rows, and years count as support, not single cells.")
        self.all_dates = [place for source in self.sources for place in source.dates]
        reported, repeated = {}, defaultdict(list)
        for block in blocks:
            text = re.sub(r"`[^`]*`", lambda m: "\x02" * len(m.group()), block.text)
            found = [f for f in figures.scan(text) if not any(q.block is block and q.start <= f.start < q.end for q in quoted)]
            supported, open_figures = [], []
            for figure in found:
                self.report.checked += 1
                self.counts["figures"] += 1
                state = self.look_up(figure, text)
                if state is None:
                    open_figures.append(figure)
                else:
                    supported.append(figure)
                    if state[0] in ("rounded", "cut"):
                        self.rounding(block, figure, state)
                    self.origin(block, text, figure, state[1])
                    self.cell(block, text, figure, state[1])
            for figure in open_figures:
                key = (figure.kind, figure.unit, figure.text.casefold())
                if key in reported:
                    self.counts["unsupported"] += 1
                    if reported[key] is not None:
                        repeated[reported[key]].append(block.line_at(figure.start))
                    continue
                before = len(self.report.findings)
                self.unsupported(block, text, figure, supported)
                reported[key] = before if len(self.report.findings) > before else None
        for index, lines in repeated.items():
            lines = sorted(set(lines) - {self.report.findings[index]["line"]})
            if lines:
                self.report.findings[index]["message"] += f" Also on line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines[:8]))}{' and more' if len(lines) > 8 else ''}."

    def look_up(self, figure, text):
        """(how, [places]) or None."""
        if figure.kind == "date":
            places = [p for p in self.all_dates if figures.dates_agree(figure.date, p[2].date)]
            if not places and all(o[1] and o[2] is None for o in figure.date):
                places = [p for p in self.all_dates if any(a[0] == b[0] and a[1] == b[1] for a in figure.date for b in p[2].date)]
            return ("exact", places) if places else None
        if figure.kind == "year":
            places = [p for v, _ in figure.values for p in self.everything.get(bucket(v), []) if any(x == v for x, _ in p[2].values)]
            places += [p for p in self.all_dates if any(o[0] == v for o in p[2].date for v, _ in figure.values)]
            named = [s for s in self.sources if re.search(rf"(?<!\d){figure.text}(?!\d)", s.path.name)]
            return ("exact", places) if places or named else None
        hedge = re.search(r"\b(?:about|around|roughly|approximately|approx|some|nearly|almost|over|more than|under|less than|up to|circa|ca|yaklaşık|neredeyse|yüzde)\.?\s*(?:US)?[$€£]?$|[~≈><]\s*$", text[max(0, figure.start - 16):figure.start], re.I)
        best, places = None, []
        near = {b for v, _ in figure.values for b in (bucket(v), bucket(v) - 1, bucket(v) + 1, bucket(v / 100), bucket(v / 100) - 1, bucket(v / 100) + 1)}
        for key in near:
            for place in self.everything.get(key, []):
                if figures.same_kind(figure, place[2]):
                    how = figures.match_values(figure, place[2], Decimal("0.05") if hedge else Decimal(0))
                    if how == "rounded" and hedge and re.match(r"over|more|under|less|up|nearly|almost|neredeyse", hedge.group(), re.I):
                        above = re.match(r"over|more", hedge.group(), re.I)
                        gap = abs(place[2].values[0][0]) - abs(figure.values[0][0])
                        how = how if (gap >= 0) == bool(above) else None
                    if how and (best is None or ORDER[how] <= ORDER[best]):
                        places = [p for p in places if best == how] if best != how else places
                        best = how
                        places.append(place)
        return (best, places) if best else None

    def rounding(self, block, figure, state):
        source, group, other = state[1][0]
        line = block.line_at(figure.start)
        if state[0] == "cut":
            self.add(MEDIUM, "rounding", line, f"{figure.text} cuts off digits: the source has {other.text}, which rounds to a different figure.", f"{source.name}:{group.block.line}: {show(group.block.text)}")
        elif not other.text.startswith(figure.text):
            self.approximate.append(f"  {self.path}:{line}: {figure.text} is rounded from {other.text} ({source.name}:{group.block.line})")

    def origin(self, block, text, figure, places):
        """A figure that a sentence takes from one source but that stands only in another."""
        if figure.kind in ("year", "date") or not places or any(v < 13 for v, _ in figure.values) and figure.kind == "number":
            return
        cited, holders = self.cited(text, figure.start, figure.end, True), {p[0] for p in places}
        if len(cited) == 1 and not cited & holders:
            self.add(MEDIUM, "wrong-source", block.line_at(figure.start), f"{figure.text} is not in {names(cited)}, which the sentence cites. It is in {names(holders)}.", show(text[max(0, figure.start - 60):figure.end + 60]))

    @staticmethod
    def names_row(source, block, sentence):
        """"In school C ..." and the row "C | 60 | 6" of a table with the column school."""
        table = source.tables.get(id(block))
        return bool(table) and any(mentions(sentence, cell, table[0].cells[i] if i < len(table[0].cells) else "") for i, cell in enumerate(block.cells))

    def cell(self, block, text, figure, places):
        """The right number from the wrong row: the figure stands in a table, and the sentence names another row or column of it."""
        if figure.kind in ("year", "date") or not places or figure.kind == "number" and all(abs(v) < 13 and v == v.to_integral_value() for v, _ in figure.values):
            return
        sentence, found = around(text, figure.start, figure.end), []
        for source, group, other in places:
            table = source.tables.get(id(group.block)) if group.kind == "row" else None
            if table is None or source.seen[place_key(other)] > 3:
                return  # also in running text, or in more places than were kept
            row = group.block.cells
            for column in (c for c, cell in enumerate(row) if any(place_key(f) == place_key(other) for f in figures.cell_figures(cell))):
                found.append((source, table, group.block, column))
        if not found:
            return
        line, (source, table, own, column) = block.line_at(figure.start), found[0]
        head = table[0].cells
        self.in_tables.append(f"  {self.path}:{line}: {figure.text} = {place_name(head, own, column)} ({source.name}:{own.line})")
        wrong = [self.other_cell(sentence, text, *f[1:]) for f in found]
        if all(wrong):
            what, name, value = wrong[0]
            self.add(MEDIUM, "other-" + what, line, f"{figure.text} is in {place_name(head, own, column)} of {source.name}:{own.line}, but the sentence names {name}, where the table has {value}. Take the figure of the one you mean.", sentence)

    @staticmethod
    def other_cell(sentence, paragraph, table, own, column):
        """("row" or "column", its name, its value) when the sentence names another one than the cell belongs to; or None."""
        head = table[0].cells

        def value(row, index):
            cell = row.cells[index] if index < len(row.cells) else ""
            return cell if figures.plain_value(cell.strip("*_ ").rstrip("%")) is not None else ""

        def named(row, text):
            return {i for i, cell in enumerate(row.cells) if i != column and mentions(text, cell, head[i] if i < len(head) else "")}
        numeric = sum(bool(value(own, i)) for i in range(len(own.cells)))
        if numeric > 2 and not stems(head[column] if column < len(head) else "") & stems(sentence):
            return None  # the number may be about something else
        here = named(own, paragraph)
        best = [r for r in table[1:] if r is not own and (m := named(r, sentence)) and len(m) > len(here) and value(r, column) and value(r, column) != value(own, column)
                and all(own.cells[i].casefold() == r.cells[i].casefold() for i in here if i < len(r.cells))]
        if best and not here - named(own, sentence) and len({value(r, column) for r in best}) == 1:
            label = " / ".join(best[0].cells[i] for i in sorted(named(best[0], sentence)))
            return "row", label, value(best[0], column)
        if column < len(head) and not mentions(paragraph, head[column]) and _WORD.search(head[column]):
            others = [i for i in range(len(head)) if i != column and value(own, i) and value(own, i) != value(own, column) and mentions(sentence, head[i])]
            if len(others) == 1 and (named(own, sentence) or len(table) == 2):
                return "column", head[others[0]], value(own, others[0])
        return None

    def unsupported(self, block, text, figure, supported):
        line = block.line_at(figure.start)
        sentence = around(text, figure.start, figure.end)
        shared = stems(sentence)
        if figure.kind == "date":
            if re.search(r"\b(?:published|posted|updated|accessed|retrieved|captured|downloaded|yayımlan\w*|erişim)\s*(?:on|at|:)?\s*$", text[max(0, figure.start - 24):figure.start], re.I):
                self.counts["own dates"] += 1  # when the draft or a source was published or read, which no source can say
                return
            same = next((p for p in self.all_dates if any(a[1] == b[1] and a[2] == b[2] and a[2] for a in figure.date for b in p[2].date)), None)
            hint = f" {same[0].name}:{same[1].block.line} has {same[2].text}." if same else ""
            self.counts["unsupported"] += 1
            self.add(MEDIUM, "unsupported-date", line, f"The date {figure.text} is not in {self.all_sources}.{hint}", sentence)
            return
        if figure.kind != "year":
            how = self.derive(figure, shared, supported, sentence)
            if how:
                self.counts["derived"] += 1
                self.derived.append(f"  {self.path}:{line}: {figure.text} = {how}")
                return
        self.counts["unsupported"] += 1
        twin = self.twin(figure, shared)
        if twin:
            source, group, other = twin
            self.add(HIGH, "figure-differs", line, f"The draft says {figure.text}, {source.name}:{group.block.line} says {other.text} in a sentence about the same thing.", show(group.block.text))
            return
        cited = self.elsewhere(text, figure.start, figure.end)
        if cited:
            self.add(MEDIUM, "source-missing", line, f"{figure.text}: the sentence cites a page on {cited} that is not among the sources. Save the page as text and check again.", sentence)
            return
        severity = LOW if figure.kind == "number" and not figure.scaled and all(abs(v) < 13 and v == v.to_integral_value() for v, _ in figure.values) else MEDIUM
        self.add(severity, "unsupported-figure", line, f"{figure.text} is not in {self.all_sources} and does not follow from two figures there. Name the source, or take it out.", sentence)

    def twin(self, figure, shared):
        """The same digits with another scale or unit, in a passage that shares words with the draft sentence."""
        digits = {v.normalize().as_tuple().digits for v, _ in figure.values if v}
        if not digits or max(len(d) for d in digits) < 2 or figure.kind == "year":
            return None
        for source in self.sources:
            for group in source.groups:
                if group.kind != "column" and len(shared & group.stems) >= 3:
                    for other in group.figures:
                        if group.kind != "row" and re.search(r"[\w/]-?$", group.block.text[:other.start][-2:]):
                            continue  # a name such as Qwen3-32B
                        if other.kind not in ("date", "year") and other.values and not figures.match_values(figure, other) or other.kind == "money" and figure.kind == "money" and other.unit != figure.unit:
                            if other.values and digits & {v.normalize().as_tuple().digits for v, _ in other.values if v} and written(figure) & written(other) and (figure.scaled or other.scaled or "" != figure.unit != other.unit != ""):
                                return source, group, other
        return None

    def derive(self, figure, shared, supported, sentence):
        """A sum, difference, ratio, or change of two source figures that stand together, as text; or None."""
        if figure.kind == "number" and all(abs(v) < 13 for v, _ in figure.values):
            return None  # small numbers follow from something by chance
        pools = [(None, None, [f for f in supported if f.values and f.kind != "year"])]
        for source in self.sources:
            for group in source.groups:
                if group.kind != "column" and (len(shared & group.stems) >= 2 or group.kind == "row" and self.names_row(source, group.block, sentence)):
                    pools.append((source, group, [f for f in group.figures if f.values and f.kind not in ("date", "year") and (f.text[0] in "$€£¥₺₹-%" or re.search(r"\d", f.text) or f.values[0][0] > 12)][:14]))
                elif group.kind == "column" and (not group.stems or group.stems & shared) and figures.match_values(figure, group.figures[0], Decimal("0.0005")) and figure.kind != "money" \
                        and (figure.kind not in ("percent", "points") or group.figures[0].kind == "percent"):  # 16 people on average are not 16%
                    if group.stems or figure.values[0][0] >= 13:
                        return f"{group.figures[0].text} ({source.name}:{group.block.line})"
        for source, group, pool in pools:
            place = f" ({source.name}:{group.block.line}{row_name(source, group.block)})" if source else " (figures of the same paragraph)"
            for i, a in enumerate(pool):
                for b in pool[i + 1:]:
                    text = combine(figure, a, b)
                    if text:
                        return text + place
        return None

    def finish(self):
        c = self.counts
        quotes = c["verbatim"] + c["altered"] + c["not found"] + c["short"]
        if quotes:
            parts = [f"{c[k]} {k}" for k in ("verbatim", "altered", "not found") if c[k]] + ([f"{c['short']} short phrases not found, which are mostly terms"] if c["short"] else [])
            self.report.note(f"Quotations: {quotes} ({', '.join(parts)})")
        if c["speakers"]:
            self.report.note(f"Who said it was not checked for {c['speakers']} quotation{'s' if c['speakers'] > 1 else ''}: the source has no lines of the form \"Name: text\".")
        if c["unnamed"]:
            self.report.note(f"For {c['unnamed']} quotation{'s' if c['unnamed'] > 1 else ''} the draft names no speaker that the script recognizes, so who said it was not compared.")
        if c["figures"]:
            self.report.note(f"Figures: {c['figures']} ({c['figures'] - c['unsupported'] - c['derived'] - c['own dates']} in a source, {c['derived']} derived, {c['unsupported']} unsupported)")
        for title, rows in (("DERIVED (confirm that the calculation is the one you mean):", self.derived), ("ROUNDED:", self.approximate), ("FROM A TABLE (confirm row and column):", self.in_tables)):
            if rows:
                self.report.note("\n".join([title, *rows[:15], *([f"  ... and {len(rows) - 15} more"] if len(rows) > 15 else [])]))


ORDER = {"exact": 0, "rounded": 1, "cut": 2}


def bucket(value):
    """Groups values that are within about 10 per cent of each other, so that a lookup reads three groups and not all figures."""
    value = abs(value)
    if value == 0:
        return -10_000
    if value > 1e300:  # more than a float can hold
        return 10_000
    return math.floor(math.log(value) / 0.11)


def written(figure):
    """The number as it stands in the text, without its scale: 1.2 for "1.2 million"."""
    found = re.search(r"\d[\d.,\u00a0\u202f' ]*\d|\d", figure.text)
    return {value.normalize() for value, _ in figures.parse_number(found.group())} if found else {v.normalize() for v, _ in figure.values}


def combine(figure, a, b):
    if a.kind == "money" and b.kind == "money" and a.unit != b.unit:
        return None
    x, y = a.values[-1][0], b.values[-1][0]
    options = []
    if figure.kind in ("percent", "points"):
        if a.kind == b.kind == "percent" or figure.kind == "points":
            options.append((abs(y - x), f"the difference between {a.text} and {b.text}"))
        if a.kind == b.kind == "percent":
            options.append((x + y, f"{a.text} + {b.text}"))
        if figure.kind == "percent" and a.kind != "percent" and b.kind != "percent":
            for p, q, m, n in ((x, y, a, b), (y, x, b, a)):
                if p:
                    options.append((abs(q - p) / abs(p) * 100, f"the change from {m.text} to {n.text}"))
                if q and abs(p) < abs(q):
                    options.append((p / q * 100, f"{m.text} of {n.text}"))
    elif {a.kind, b.kind} <= {"number", "money"} and (figure.kind != "money" or "money" in (a.kind, b.kind)):
        options += [(x + y, f"{a.text} + {b.text}"), (abs(y - x), f"the difference between {a.text} and {b.text}")]
    for value, text in options:
        for wanted, step in figure.values:
            loose = step / 2 if figure.kind in ("percent", "points") or figure.scaled else Decimal(0)
            if value and abs(abs(wanted) - value) <= loose:
                return text
    return None


def difference(draft, window):
    """[(kind, draft words, source words)] and a one-line picture of the changes."""
    matcher = difflib.SequenceMatcher(None, [w.norm for w in draft], [w.norm for w in window], autojunk=False)
    changes, picture = [], []
    for kind, a, b, c, d in matcher.get_opcodes():
        if kind == "equal":
            words = [w.text for w in draft[a:b]]
            picture.append(" ".join(words) if len(words) <= 6 else " ".join(words[:3] + ["..."] + words[-3:]))
            continue
        left, right = "".join(w.norm for w in draft[a:b]), "".join(w.norm for w in window[c:d])
        if left == right:
            picture.append(" ".join(w.text for w in draft[a:b]))
            continue
        changes.append((kind, [w.norm for w in draft[a:b]], [w.norm for w in window[c:d]]))
        picture.append(f"[source: {' '.join(w.text for w in window[c:d]) or '(nothing)'} -> draft: {' '.join(w.text for w in draft[a:b]) or '(nothing)'}]")
    return changes, " ".join(picture)


def slip(a, b):
    """A spelling or inflection variant: colour and color, report and reports. Never a number or a negation."""
    if a[0].isdigit() or b[0].isdigit() or {a, b} & (NEGATIONS | TURNS | OPPOSITES) or {a, b} & (figures.SCALES.keys() | figures.MONTHS.keys() | figures.WORDS.keys() | figures.TENS.keys()) or a.endswith("nt") != b.endswith("nt"):
        return False
    if bool(_TURKISH_NEGATIVE.search(a)) != bool(_TURKISH_NEGATIVE.search(b)):
        return False  # kullanmamıştı and kullanmıştı: had not used, had used
    return len(a) > 3 and len(b) > 3 and not (a.endswith(b) or b.endswith(a)) and difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.8


_COMMON = {"total", "count", "number", "year", "date", "name", "value", "values", "mean", "average", "rate", "share", "all", "sum", "percent", "percentage", "amount", "result", "results", "score", "size", "other", "yes", "no", "change", "toplam", "yıl", "oran", "sayı"}


@functools.lru_cache(maxsize=100_000)
def label_pattern(label, header):
    """How a sentence would name a row or column, or None when the label is no name."""
    words = re.findall(r"[^\W_]+", re.sub(r"\([^)]*\)|[%$€£]", " ", label))
    if not words or len(words) > 6 or re.match(r"\W*\d|\W*[+\u2212$€£]", label) or not re.search(r"[^\W\d_]", "".join(words)):
        return None
    if len(words) == 1 and words[0].casefold() in _COMMON | STOP:
        return None
    body = r"[\W_]+".join(map(re.escape, words))
    if len("".join(words)) <= 2:  # "C" only in "school C"
        before = re.findall(r"[^\W\d_]{3,}", header)
        return re.compile(rf"\b(?i:{re.escape(before[-1][:5])}\w*)\s+{body}\b") if before else None
    return re.compile(rf"(?<![\w-]){body}(?![\w-]|\.\d)", 0 if len("".join(words)) <= 3 else re.I)


def mentions(text, label, header=""):
    pattern = label_pattern(label, header) if len(label) <= 80 else None
    return bool(pattern and pattern.search(text))


def row_name(source, block):
    """", row MNIST" for a table row, or an empty string."""
    table = source.tables.get(id(block))
    label = table and next((c for c in block.cells if re.search(r"[^\W\d_]", c)), "")
    return f", row {apei_report.one_line(label, 40)}" if label else ""


def place_name(head, block, column):
    label = " / ".join(apei_report.one_line(c, 40) for i, c in enumerate(block.cells[:4]) if i != column and re.search(r"[^\W\d_]", c))
    title = head[column] if column < len(head) else ""
    return ", ".join(filter(None, (f"row {label}" if label else "", f"column {apei_report.one_line(title, 40)}" if title else ""))) or f"row {block.line}"


def around(text, start, end):
    left = max(text.rfind(m, 0, start) for m in (". ", "? ", "! ", "\n\n")) + 1
    right = min((i for m in (". ", "? ", "! ", "\n\n") if (i := text.find(m, end)) >= 0), default=len(text))
    return show(text[max(left, start - 200):min(right + 1, end + 200)])


def show(text):
    return " ".join(re.sub(r"\ue000\d+\ue001|\x02+", "", text).split())


def names(sources):
    listed = sorted(s.name for s in sources)
    return ", ".join(listed[:3]) + (f" and {len(listed) - 3} more" if len(listed) > 3 else "")


def mark_links(text, targets):
    """Replaces link targets and note numbers with markers that keep their position but are no words."""
    def marker(kind, value):
        targets.append((kind, value))
        return f"\ue000{len(targets) - 1}\ue001"

    def link(match):
        return match.group(1) + marker("link", match.group(2).strip().split(" ")[0].strip("<>"))

    text = re.sub(r"(?<!!)\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\(((?:[^()\n]|\([^()\n]*\))*)\)", link, text)
    return re.sub(r"\[\^([^\]\s]+)\](?!:)|\[(\d{1,3})\](?![(:\]])", lambda m: marker("note", m.group(1) or m.group(2)), text)


def load(path, base):
    """[(path, shown name)] of the readable and unreadable candidates in a file or folder."""
    if path.is_file():
        return [(path, path.name)]
    return [(path / n, n) for n in apei_report.walk(path)]


def main():
    parser = argparse.ArgumentParser(description="Compares the quotations and figures of a draft with its sources.")
    parser.add_argument("draft", nargs="+", help="the text to check (.md, .txt, .docx, .html, .tex, ...)")
    parser.add_argument("--sources", nargs="+", required=True, metavar="PATH", help="files or folders with the original material")
    parser.add_argument("--quotes", action="store_true", help="only quotations")
    parser.add_argument("--figures", action="store_true", help="only figures")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("quote-check", "item")
    drafts = [Path(d) for d in args.draft]
    own = {d.resolve() for d in drafts}
    sources, unread, seen = [], [], set()
    for given in map(Path, args.sources):
        if not given.exists():
            report.skip(given, "source does not exist")
            unread.append(given)
            continue
        for path, name in load(given, given):
            if path.resolve() in own | seen or args.exclude and re.search(args.exclude, name):
                continue
            seen.add(path.resolve())
            if path.suffix.lower() not in plaintext.FORMATS and path.suffix.lower() not in (".pdf", ".doc", ".odt", ".rtf", ".epub", ".xlsx", ".pptx") and path != given:
                continue  # pictures, code, and the like in a source folder
            try:
                sources.append(Source(path, name, plaintext.read(path)))
            except plaintext.DocError as error:
                report.skip(name, str(error))
                unread.append(path)
    sources = [s for s in sources if s.blocks]
    if not sources:
        report.skip(", ".join(args.sources), "no readable source")
        return report.finish(args)
    for path in drafts:
        try:
            document = plaintext.read(path)
        except plaintext.DocError as error:
            report.skip(path, str(error))
            continue
        checker = Checker(report, document, sources, unread)
        blocks = document.blocks
        if document.raw and path.suffix.lower() in plaintext.MARKDOWN | {".txt"}:
            blocks = plaintext.parse(mark_links(document.raw, checker.targets), path.suffix.lower())
        check(checker, blocks, args)
        checker.finish()
    return report.finish(args)


def check(checker, blocks, args):
    body, closing = [], False
    for block in blocks:
        note = re.match(r"\s*(?:\[\^([^\]\s]+)\]:|\[(\d{1,3})\]:?|\ue000(\d+)\ue001)\s*(.*)", block.text, re.S)
        if note and (closing or note.group(1) or note.group(2)) and not (note.group(3) and not closing):
            key = note.group(1) or note.group(2) or checker.targets[int(note.group(3))][1]
            checker.footnotes[key] = " ".join([note.group(4), *(v for k, v in (checker.targets[int(i)] for i in re.findall(r"\ue000(\d+)\ue001", note.group(4))))])
            continue
        if block.kind == "heading":
            closing = bool(_REFERENCES.match(block.text.strip()))
        elif closing:
            if block.kind == "item" and block.cells and block.cells[0].rstrip(".)").isdigit():
                checker.footnotes[block.cells[0].rstrip(".)")] = " ".join([block.text, *(checker.targets[int(i)][1] for i in re.findall(r"\ue000(\d+)\ue001", block.text))])
        if not closing and block.kind != "code":
            body.append(block)
    quotes = [q for block in body for q in quotes_in(block)]
    if not args.figures:
        confirmed = [q for q in quotes if checker.quote(q)]
    else:
        confirmed = [q for q in quotes if len(q.words) >= MIN_WORDS]
    if not args.quotes:
        checker.figure_blocks([b for b in body if b.kind != "heading"], [q for q in quotes if q in confirmed or len(q.words) >= MIN_WORDS])


if __name__ == "__main__":
    apei_report.run(main)
