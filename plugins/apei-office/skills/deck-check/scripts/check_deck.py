#!/usr/bin/env python3
"""Checks a slide deck for figures that contradict each other and for things that should not leave the house.

    check_deck.py "Q3 review.pptx"           one deck (.pptx, .pptm, .ppsx)
    check_deck.py decks/                     every deck in a folder
    check_deck.py deck.pptx --limit 0        list everything

The same metric with two values, table totals and shares that do not add up, chart labels that differ from their
data, references to slides that do not exist, leftover template text, comments, notes, hidden slides, dead file links,
links that lead elsewhere than their text says, missing titles and picture descriptions, tiny letters.
The deck is only read. Nothing is sent anywhere, and no link is opened.
Exit codes: 0 = no HIGH finding, 1 = at least one HIGH finding, 2 = something was not checked.
"""

import argparse
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.dont_write_bytecode = True
import apei_report
from deck import read_deck
from facts import comma_decimals, find_dates
from figures import TOTAL, Figure, figures, grid, is_label, label_key, labelled, only_figure, sentence_facts, wrong_shares, wrong_totals
from ooxml import OfficeError

ENDINGS = (".pptx", ".pptm", ".ppsx", ".ppsm", ".potx")
OTHERS = {".ppt": "the old PowerPoint format", ".odp": "OpenDocument", ".key": "Keynote"}
TEMPLATE = re.compile(r"\b(?:click (?:here )?to (?:add|edit|enter)\b.{0,40}|lorem ipsum\b.{0,30}|(?:insert|add|enter|type) (?:your |the )?(?:title|subtitle|text|name|logo|image|picture|content|caption|company name|date)(?: here)?$|your (?:text|title|logo|name|company(?: name)?|subtitle)(?: goes)? here|"
                      r"ba\u015fl\u0131k (?:eklemek|d\u00fczenlemek) i\u00e7in|metin eklemek i\u00e7in|titel hinzuf\u00fcgen|text hinzuf\u00fcgen|cliquez pour|haga clic para)", re.I)
WHOLE = re.compile(r"(?i)\s*(?:(?:presentation|slide|chart|section|your) (?:sub)?title|company name|your name|firstname lastname|name surname|subtitle|x{3,}|sunum ba\u015fl\u0131\u011f\u0131|titel der pr\u00e4sentation)\s*")
MARK = re.compile(r"(?<!\w)(?:TBD|TBC|TBA|TODO|FIXME|XXX+|xxx+|XX(?=\s?[%$\u20ac]))(?!\w)|(?<=[$\u20ac\u00a3])[Xx]{1,4}\b|\b[Xx]{1,3}%|(?<=[:=] )\?{2,}|\[(?i:insert|add|enter|your|company|client|customer)\b[^\]]{0,60}\]|\[(?i:date|name|title|logo|number|amount|tbd|x{2,}|\u2026|\.\.\.|\u25cf|_+)\]|<(?i:insert|company|client|customer|your)\b[^>]{0,40}>|\{\{[^}]{1,60}\}\}")
SLIDE = re.compile(r"\b(?:slides?|folien?|slayt(?:lar)?)\s+#?(?P<one>\d{1,3})(?:\s*(?:[-\u2013,&]|to|and|bis|und|ve)\s*(?P<two>\d{1,3}))?(?![\w%]|[.,:/]\d)|(?<![\w.,])(?P<three>\d{1,3})\.?\s*(?:numaral\u0131\s+)?slayt(?=\w*\b)", re.I)
PRIVATE = re.compile(r"\b(?:confidential|internal(?: only| use)?|do not (?:share|show|mention|say)|don['\u2019]t (?:share|show|mention|say|tell)|not for (?:the )?(?:client|customer|distribution)|off the record|between us|gizli|payla\u015fmay\w*|s\u00f6yleme\w*|intern|vertraulich|nicht (?:zeigen|erw\u00e4hnen))\b", re.I)
EMPTY_ALT = re.compile(r"(?i)^(?:(?:picture|image|grafik|bild|resim|graphic|photo|img|screenshot|google shape;.*|shape|object)[\s_-]*\d*|.*\.(?:png|jpe?g|gif|bmp|svg|emf|wmf|tiff?|webp))$|automatically generated|otomatik olarak olu\u015fturul|automatisch generiert")
HOST = re.compile(r"(?i)(?<![@\w.-])(?:https?://)?((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:com|org|net|edu|gov|int|io|ai|dev|app|co|info|biz|me|tv|eu|uk|de|fr|es|it|nl|be|ch|at|pl|se|no|dk|fi|ie|pt|gr|tr|ru|cn|jp|kr|in|au|nz|ca|us|br|mx|za|sg|hk|il|cz|ro|hu|ua)(?:\.[a-z]{2})?)(?![\w.-]*@)(?=[/?#:\s).,;]|$)")
SHORTENER = re.compile(r"(?:^|\.)(?:bit\.ly|t\.co|goo\.gl|tinyurl\.com|ow\.ly|aka\.ms|lnkd\.in|buff\.ly|youtu\.be|forms\.gle|g\.co|rebrand\.ly|is\.gd|t\.ly|go\.microsoft\.com|doi\.org|fb\.me|amzn\.to|git\.io|hubs\.ly|qrco\.de|shorturl\.at|cutt\.ly)$")
SOURCE = re.compile(r"(?i)^\s*(?:sources?|note|notes|\*|\u00b9|kaynak|quelle|\u00a9|copyright|image|photo|icons?)\b")
CONTINUED = re.compile(r"(?i)\s*[(\[]?(?:cont(?:inued|'d|d)?\.?|devam\w*|forts\.?|\d+\s*(?:/|of|von)\s*\d+|\d+|[ivx]+)[)\]]?\s*$")
MANY = 12


def listed(numbers):
    """'slides 2, 5, 9 and 14 more'"""
    numbers = sorted(set(numbers))
    text = ", ".join(map(str, numbers[:MANY]))
    return ("slide " if len(numbers) == 1 else "slides ") + text + (f" and {len(numbers) - MANY} more" if len(numbers) > MANY else "")


def short(text, limit=70):
    return apei_report.one_line(text, limit)


def value_shown(value):
    return f"{value.normalize():,f}"


GENERAL = set("""result highlight overview summary executive key main number figure fact metric kpi performance financial finance business company quarter quarterly annual yearly year month monthly period
report review update status glance dashboard outlook recap closing conclusion introduction agenda headline team board meeting slide deck topline numbers bottom line where stand did how what happened
revenue sale profit churn customer cost margin growth earning
\u00f6zet sonu\u00e7 sonu\u00e7lar sonu\u00e7lar\u0131 rapor raporu genel bak\u0131\u015f finansal \u00e7eyrek y\u0131ll\u0131k g\u00f6sterge g\u00f6stergeler ergebnis ergebnisse \u00fcberblick zusammenfassung kennzahlen quartal bericht""".split())


class Checker:
    def __init__(self, report, path, deck):
        self.report, self.path, self.deck = report, Path(path), deck
        self.shown = [s for s in deck.slides if not s.hidden]
        text = " ".join(s.text for slide in deck.slides for s in slide.shapes)
        self.comma = comma_decimals(text, "")

    def add(self, severity, rule, slide, message, evidence=""):
        self.report.add(severity, rule, f"{self.path.as_posix()}#slide {slide.number}" if slide else self.path.as_posix(), 0, message, evidence)

    def run(self):
        self.report.checked += len(self.deck.slides)
        self.tables()
        self.charts()
        self.metrics()
        self.slide_numbers()
        self.leftovers()
        self.inside()
        self.links()
        self.titles()
        self.pictures()
        self.places()
        self.footers()

    # --- figures ----------------------------------------------------------------------------------------

    def tables(self):
        for slide in self.deck.slides:
            for shape in slide.shapes:
                for name, expected, total, sure, count, across in wrong_totals(shape.rows, self.comma):
                    self.add("HIGH" if sure else "MEDIUM", "wrong-total", slide, f"Table, {'row' if across else 'column'} \"{short(name, 40)}\": the {count} parts add up to {value_shown(expected)}, but the total says {total.text}. "
                             + ("Correct the total or the parts; someone will add it up in the meeting." if sure else "The difference is small enough to come from rounding; say \"rounded\" below the table, or correct it."), f"difference {value_shown(total.value - expected)}")
                for name, added, whole, count in wrong_shares(shape.rows, self.comma):
                    self.add("HIGH" if whole else "MEDIUM", "wrong-share", slide, f"Table, column \"{short(name, 40)}\": the {count} percentages add up to {value_shown(added)}%, " + ("but the total says 100%." if whole else "not 100%. If they are shares of one whole, something is missing or counted twice."))

    def charts(self):
        for slide in self.deck.slides:
            for shape in slide.shapes:
                for chart in shape.charts:
                    round_one = chart.kind in ("pieChart", "pie3DChart", "doughnutChart", "ofPieChart")
                    for name, values, code, typed, show_value, show_percent in chart.series:
                        self.labels(slide, chart, values, code, typed)
                        if not round_one or len(values) < 2 or min(values.values()) < 0:
                            continue
                        added, percent = sum(values.values()), "%" in code
                        whole = 1 if percent else 100
                        says_percent = percent or bool(re.search(r"%|percent|share|pay\u0131|y\u00fczde|anteil", f"{name} {chart.title}", re.I))
                        digits = re.search(r"\.(0+)", code)
                        step = max((10.0 ** -(len(digits[1]) if digits else 0)) / (100 if percent else 1), 0)
                        room = len(values) * step / 2
                        if says_percent and show_value and not show_percent and abs(float(added) - whole) > room + 1e-9 and (0.5 * whole < added < 1.5 * whole):
                            self.add("HIGH" if percent else "MEDIUM", "wrong-share", slide, f"The slices of the chart{' ' + repr(short(name or chart.title, 40)) if name or chart.title else ''} add up to {value_shown(round(added * (100 if percent else 1), 2))}%, not 100%. A pie shows parts of one whole: a part is missing, counted twice, or several answers were possible, and then a bar chart fits.")

    def labels(self, slide, chart, values, code, typed):
        """A label that somebody typed over the number of the chart."""
        added = sum(values.values())
        for index, text in typed.items():
            figure, value = only_figure(text, self.comma), values.get(index)
            if figure is None or value is None or not value:
                continue
            shown = figure.value
            candidates = [value, value * 100] if figure.unit == "%" else [value * t for t in (1, 1000, 10**6, 10**9)] + [value / t for t in (1000, 10**6, 10**9)]
            if figure.unit == "%" and added:
                candidates.append(value / added * 100)
            if not any(abs(abs(c) - abs(shown)) <= max(figure.step, abs(shown) / 200) for c in candidates):
                self.add("HIGH", "label-against-chart", slide, f"The label of {repr(short(chart.categories.get(index) or 'point ' + str(index + 1), 40))} says {figure.text}, but the chart draws {value_shown(value * 100) + '%' if '%' in code else value_shown(value)}. The label was typed by hand and stayed when the data changed.")

    def facts(self):
        """(label text, Figure, slide, group key) for every figure that has one clear label."""
        for slide in self.deck.slides:
            for shape in slide.shapes:
                if shape.holder in ("ftr", "sldNum", "dt"):
                    continue
                if shape.kind == "table":
                    yield from self.table_facts(slide, grid(shape.rows))
                    continue
                for chart in shape.charts:
                    yield from self.chart_facts(slide, chart)
                texts = [p.text for p in shape.paragraphs if p.text]
                for text in texts:
                    found = labelled(text, self.comma)
                    for label, figure in [found] if found else sentence_facts(text, self.comma):
                        yield label, figure, slide
                if len(texts) == 2:
                    for one, two in (texts, texts[::-1]):
                        figure = only_figure(one, self.comma)
                        if figure and (figure.unit or figure.value >= 10) and is_label(two):
                            yield two, figure, slide
            groups = defaultdict(list)
            for shape in slide.shapes:
                if shape.group and shape.kind == "text" and shape.text:
                    groups[shape.group].append(shape.text)
            yield from self.cards(slide)
            for texts in groups.values():
                if len(texts) == 2:
                    for one, two in (texts, texts[::-1]):
                        figure = only_figure(one, self.comma)
                        if figure and (figure.unit or figure.value >= 10) and is_label(two):
                            yield two, figure, slide

    @staticmethod
    def chart_facts(slide, chart):
        """Only points whose series and category have a name; "Series 1" is none."""
        for name, values, code, _, _, _ in chart.series:
            if not is_label(name) or re.match(r"(?i)(?:series?|column|sales)$|\w+\s?\d{1,2}$", name) or len(values) > 24:
                continue
            unit = "%" if "%" in code else next((sign for sign in "$\u20ac\u00a3\u20ba" if sign in code), "")
            for index, value in values.items():
                category = chart.categories.get(index, "")
                if category and len(category) < 40 and value:
                    value = value * 100 if unit == "%" else value
                    yield f"{name} | {category}", Figure(value, Decimal(10) ** min(0, value.normalize().as_tuple().exponent), unit, f"{value_shown(round(value, 2))}{unit if unit == '%' else ''} (chart)", 0, 0, False, chart.title or ""), slide

    def cards(self, slide):
        """A big number in its own box with one label right above or below it."""
        boxes = [s for s in slide.shapes if s.kind == "text" and s.box and s.text and not s.group and s.holder not in ("ftr", "sldNum", "dt", "title", "ctrTitle")]
        for shape in boxes:
            figure = only_figure(shape.text, self.comma) if len(shape.text) < 24 else None
            if not figure or not (figure.unit or figure.value >= 10):
                continue
            x, y, w, h = shape.box
            near = []
            for other in boxes:
                if other is shape or not is_label(other.text):
                    continue
                ox, oy, ow, oh = other.box
                overlap = min(x + w, ox + ow) - max(x, ox)
                gap = max(oy - (y + h), y - (oy + oh))
                if overlap >= 0.6 * min(w, ow) and ow < 2.5 * w and gap <= 0.6 * h:
                    near.append(other)
            if len(near) == 1:
                yield near[0].text, figure, slide

    def table_facts(self, slide, rows):
        if len(rows) < 2 or len(rows[0]) < 2:
            return
        for row in rows[1:]:
            for column in range(1, len(row)):
                figure = only_figure(row[column], self.comma)
                if figure and is_label(row[0]) and rows[0][column] and not TOTAL.match(row[0]) and not figures(rows[0][column]) and len(rows[0][column]) < 40:
                    yield f"{row[0]} | {rows[0][column]}", figure, slide

    def metrics(self):
        """The same label, period, and unit with different values on different slides."""
        known = defaultdict(list)
        for label, figure, slide in self.facts():
            key = label_key(label.replace("|", " "))
            if key:
                known[key[0], key[1], figure.unit].append((label, figure, slide))
        clashes = []
        for (names, periods, unit), entries in known.items():
            places = {}
            for label, figure, slide in entries:
                places.setdefault(slide.number, []).append((label, figure, slide))
            if len(places) < 2 or any(len({f.value for _, f, _ in items}) > 1 for items in places.values()):
                continue  # one slide shows several values for this label, so the label alone does not say which is meant
            values = []
            for items in places.values():
                if not any(items[0][1].agrees(v[1]) for v in values):
                    values.append(items[0])
            if len(values) == 2:
                clashes.append((names, periods, values, len(places)))
        pairs = Counter(frozenset(v[2].number for v in values) for _, _, values, _ in clashes)
        agreed = Counter()
        for entries in known.values():
            for one in entries:
                for two in entries:
                    if one[2].number < two[2].number and one[1].agrees(two[1]):
                        agreed[frozenset((one[2].number, two[2].number))] += 1
        for names, periods, values, count in clashes:
            slides = frozenset(v[2].number for v in values)
            if pairs[slides] > 1 and pairs[slides] > agreed[slides] and not (self.heading(values[0][2]) and all(self.general(v[2]) for v in values)):
                continue  # two slides of one build, such as Germany and France: every value differs on purpose
            (label, one, first), (_, two, second) = values
            if not periods and (a := self.period_of(first)) and (b := self.period_of(second)) and a != b:
                continue  # "Churn: 5%" under "Q2 2026" and under "Q3 2026"
            # what the slide is about can be part of the label
            topics = [label_key(CONTINUED.sub("", self.heading(s)) or "") for s in (first, second)]
            charts = [" ".join(re.findall(r"\w+", f.about.lower())) for f in (one, two)]
            if all(charts) and charts[0] != charts[1] and len({re.sub(r"\b(?:\d+|[a-z])\b", "#", c) for c in charts}) == 1:
                continue  # "Income, product 1" and "Income, product 4"
            same_topic = topics[0] == topics[1] or not topics[0] or not topics[1]
            if not periods and not same_topic and ("|" in label or pairs[slides] > 1 or not set(names) - {"per", "unit", "total", "average", "number", "value", "count", "sum", "mean", "median", "min", "max"}):
                continue  # the same table for another subject
            sure = (bool(periods) or same_topic and len(names) >= 2) and not (all(charts) and charts[0] != charts[1])
            self.add("HIGH" if sure else "MEDIUM", "two-values", second, f"\"{short(label.replace(' | ', ', '), 60)}\" is {two.text} here and {one.text} on slide {first.number}. "
                     + ("Find out which one is right and change the other." if sure else "If both mean the same thing, one is out of date. If not, say in the label what differs."), f"slide {first.number}: {short(self.heading(first), 60)} | slide {second.number}: {short(self.heading(second), 60)}")

        self.metrics_by_title()

    def metrics_by_title(self):
        """"Revenue: $4.2M" under the title "Q3 2026" against "Revenue reached $4.5M in Q3 2026": the title of the slide, or of
        the deck, names the period that the label leaves out. Only under titles that name no subject of their own."""
        known = defaultdict(list)
        for label, figure, slide in self.facts():
            key = label_key(label) if "|" not in label else None
            around = self.period_of(slide) if key else None
            if key:
                whole = around if around and (not key[1] or key[1] < around and not any(p.isdigit() for p in key[1])) else key[1]
                known[key[0], whole, figure.unit].append((label, figure, slide, key[1]))
        for (_, period, _), entries in known.items():
            places = defaultdict(list)
            for entry in entries:
                places[entry[2].number].append(entry)
            if not period or len({e[3] for e in entries}) < 2 or any(len({e[1].value for e in items}) > 1 for items in places.values()):
                continue
            values = []
            for items in places.values():
                if not any(items[0][1].agrees(v[1]) for v in values):
                    values.append(items[0])
            if len(values) != 2 or values[0][3] == values[1][3] or not all(self.general(v[2]) for v in values):
                continue
            (label, one, first, own), (other, two, second, _) = values
            named = " ".join(sorted((p.upper() if not p.isdigit() else "20" + p if len(p) == 2 else p for p in period), key=lambda p: p.isdigit()))
            self.add("MEDIUM", "two-values", second, f"\"{short(other, 60)}\" is {two.text} here, and \"{short(label, 60)}\" is {one.text} on slide {first.number}. One of them names no period, but by the title {'there' if len(own) < len(period) else 'here'} or on the first slide it is {named} too. "
                     "If both mean the same thing, one is out of date. If not, say in the label what differs.", f"slide {first.number}: {short(self.heading(first), 60)} | slide {second.number}: {short(self.heading(second), 60)}")

    def period_of(self, slide):
        """The one quarter or year that the title of the slide names, or else the title of the first slide."""
        for title in (self.heading(slide), self.heading(self.deck.slides[0])):
            found = {p for p in (label_key(f"{title} period") or ((), ()))[1]}
            if found:
                kinds = [bool(re.fullmatch(r"\d{2}(?:\d{2})?", p)) for p in found]
                exact = all(kind or re.fullmatch(r"[qh][1-4]", p) for kind, p in zip(kinds, found))
                return frozenset(found) if exact and kinds.count(True) == 1 and len(found) <= 2 else None
        return None

    @staticmethod
    def heading(slide):
        """The title, or the first short text of a slide whose layout has no title box."""
        return slide.title or next((s.text for s in slide.shapes if s.kind == "text" and len(s.text) <= 90 and s.holder not in ("ftr", "sldNum", "dt") and re.search(r"[^\W\d_]{3}", s.text) and not figures(s.text)), "")

    @staticmethod
    def general(slide):
        """A title such as "Key figures Q3 2026" or none: it does not limit the figures to a country, a product, or a scenario."""
        key = label_key(CONTINUED.sub("", Checker.heading(slide)))
        return not key or set(key[0]) <= GENERAL

    # --- what the text points to ------------------------------------------------------------------------

    def slide_numbers(self):
        last = max(self.deck.first + len(self.deck.slides) - 1, len(self.deck.slides))
        hidden = {s.number + self.deck.first - 1 for s in self.deck.slides if s.hidden}
        for slide in self.deck.slides:
            for where, text in [("", p.text) for s in slide.shapes for p in s.paragraphs] + [("The notes: ", slide.notes)]:
                for match in SLIDE.finditer(text):
                    if not match["two"] and re.fullmatch(r"\W*", text[:match.start()] + text[match.end():]) or re.match(r"\s*(?:of|/|von|in|from)\s+(?!this|the (?:appendix|end))\w|\s+(?:slides?|decks?|presentations?)\b", text[match.end():], re.I):
                        continue  # a page label, or another deck
                    numbers = [int(match[g]) for g in ("one", "two", "three") if match[g]]
                    dead = [n for n in numbers if n > last]
                    if dead:
                        self.add("MEDIUM" if where else "HIGH", "dead-slide-reference", slide, f"{where}\"{match.group().strip()}\" is mentioned, but the last slide is {last}. Point to the right slide, or name the topic instead of a number.", short(text[max(0, match.start() - 60):match.end() + 60], 150))
                    elif set(numbers) & hidden and not where:
                        self.add("MEDIUM", "dead-slide-reference", slide, f"\"{match.group().strip()}\" is mentioned, but that slide is hidden, so the audience never sees it.", short(text[max(0, match.start() - 60):match.end() + 60], 150))

    def leftovers(self):
        found, empty = defaultdict(list), []
        for slide in self.deck.slides:
            for shape in slide.shapes:
                if shape.holder and shape.holder not in ("ftr", "sldNum", "dt", "pic", "obj", "chart", "tbl", "media") and shape.kind == "text" and not shape.text:
                    empty.append(slide.number)
                for paragraph in shape.paragraphs:
                    text = paragraph.text
                    match = MARK.search(text) or TEMPLATE.search(text) or shape.kind == "text" and WHOLE.fullmatch(text)
                    if match:
                        found[slide].append(match.group().strip())
                    elif text and shape.holder and shape.prompt == shape.text and shape.holder not in ("ftr", "sldNum", "dt") and re.search(r"(?i)\b(?:click|tap|titles?|text|subtitle|name|insert|add|edit|your|here|placeholder|ba\u015fl\u0131k|metin|titel)\b", text):
                        found[slide].append(text)
        if len(found) > 4:
            texts = list(dict.fromkeys(short(t, 40) for items in found.values() for t in items))
            self.add("MEDIUM", "leftover", next(iter(found)), f"Text of the template or marks for something open are still on {listed(s.number for s in found)}. Replace or delete them.", " | ".join(texts[:6]))
            found = {}
        for slide, texts in found.items():
            self.add("MEDIUM", "leftover", slide, "Text of the template or a mark for something open is still here. Replace or delete it.", " | ".join(short(t, 50) for t in list(dict.fromkeys(texts))[:5]))
        if empty:
            self.add("LOW", "empty-box", None, f"Empty text boxes of the layout on {listed(empty)}. The show does not display them, but whoever opens the file sees \"Click to add text\".")

    def inside(self):
        """What travels with the file although nobody sees it in the show."""
        hidden = [s for s in self.deck.slides if s.hidden]
        if hidden:
            self.add("MEDIUM", "hidden-slide", hidden[0], f"{len(hidden)} hidden slide{'s' if len(hidden) > 1 else ''} ({listed(s.number for s in hidden)}). Whoever gets the file can read them. Delete them in the copy that you send.", " | ".join(short(s.title or next((x.text for x in s.shapes if x.text), ""), 50) for s in hidden[:4]))
        comments = [(s, c) for s in self.deck.slides for c in s.comments]
        if comments:
            self.add("MEDIUM", "comment", comments[0][0], f"{len(comments)} comment{'s are' if len(comments) > 1 else ' is'} in the file ({listed(s.number for s, _ in comments)}). Read and delete them before it leaves.", " | ".join(short(c, 60) for _, c in comments[:3]))
        notes = [s for s in self.deck.slides if len(re.findall(r"\w+", s.notes)) >= 2]
        private = [s for s in notes if (m := PRIVATE.search(s.notes)) and not re.search(r"(?i)\b(?:not?|non)\b[^.]{0,40}$", s.notes[:m.start()])]
        if private:
            match = PRIVATE.search(private[0].notes)
            self.add("MEDIUM", "speaker-notes", private[0], f"The speaker notes on {listed(s.number for s in private)} sound as if they were not meant for others, and they leave with the file.", short(private[0].notes[max(0, match.start() - 60):match.end() + 60], 150))
        elif notes:
            self.add("LOW", "speaker-notes", notes[0], f"{listed(s.number for s in notes).capitalize()} {'have' if len(notes) > 1 else 'has'} speaker notes. They leave with the file; read them or remove them in the copy that you send.", short(notes[0].notes, 90))
        pages = [(s, x) for s in self.deck.slides for x in s.shapes if self.outside(x) and x.text]
        if pages:
            self.add("MEDIUM", "off-slide", pages[0][0], f"Text beside the slide on {listed(s.number for s, _ in pages)}. The show does not display it, but it is in the file.", " | ".join(short(x.text, 50) for _, x in pages[:4]))

    def outside(self, shape):
        wide, high = self.deck.size
        if not shape.box or not wide or not high:
            return False
        left, top, w, h = shape.box
        return left >= wide or top >= high or left + w <= 0 or top + h <= 0

    def links(self):
        targets, self.elsewhere = defaultdict(list), {}
        for slide in self.deck.slides:
            uses = [(text, key, action) for s in slide.shapes for p in s.paragraphs for text, key, action in p.links] + [(s.text, *s.link) for s in slide.shapes if s.link]
            for text, key, action in uses:
                kind, target, external = slide.relations.get(key, ("", "", False))
                if external and target:
                    self.host(slide, text, target)
            for kind, target, external in slide.relations.values():
                if external and target and kind != "hyperlink" or external and not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]+:", target) or external and target.lower().startswith("file:"):
                    targets[kind, target.split("!")[0] if target.lower().startswith("file:") else target].append(slide)
        for (named, real), places in self.elsewhere.items():
            self.add("MEDIUM", "link-elsewhere", places[0][0], f"The text of a link on {listed(s.number for s, _ in places)} names {named}, but it opens {real}. Usually a copied link that was not changed. Correct it, or show the real address.", short(places[0][1], 90))
        for (kind, target), slides in targets.items():
            self.file_link(kind, target, slides)

    def host(self, slide, text, target):
        """The text of a link names one website and the link opens another."""
        text = " ".join(text.split())
        shown, parts = HOST.search(text) if re.match(r"(?i)\W{0,2}(?:https?:|www\.)|\S+$", text) and not re.search(r"(?i)\.(?:pdf|mp4|docx?|pptx?|xlsx?|zip|png|jpe?g)$", text) else None, urlsplit(target) if target.lower().startswith(("http://", "https://")) else None
        if not shown or not parts or not parts.hostname:
            return
        real = parts.hostname.lower()
        if real.endswith("safelinks.protection.outlook.com") or real in ("www.google.com", "google.com") and parts.path == "/url":
            inner = parse_qs(parts.query)
            real = (urlsplit((inner.get("url") or inner.get("q") or [""])[0]).hostname or real).lower()
        named = shown[1].lower()
        if self.site(named) != self.site(real) and not SHORTENER.search(real) and not SHORTENER.search(named) and not re.search(rf"(?:^|\W){re.escape(named)}(?:\W|$)", unquote(target).lower()):
            self.elsewhere.setdefault((named, real), []).append((slide, text))

    @staticmethod
    def site(host):
        parts = host.removeprefix("www.").split(".")
        return ".".join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "gov", "edu", "ac", "gob", "gen", "bel", "k12") else parts[-2:])

    def file_link(self, kind, target, slides):
        name = re.split(r"[\\/]", unquote(target.split("#")[0]))[-1] or "a folder"
        what = {"hyperlink": "A link", "image": "A picture", "video": "A video", "media": "A video or sound", "audio": "A sound", "oleObject": "A linked table or object", "package": "A linked table"}.get(kind, "A linked file")
        if re.match(r"(?i)https?:|mailto:|tel:", target):
            if kind != "hyperlink" and not re.search(r"(?i)youtube|youtu\.be|vimeo|loom|stream", target):
                self.add("LOW", "linked-file", slides[0], f"{what} is loaded from the web ({urlsplit(target).hostname}) on {listed(s.number for s in slides)}. Without a connection it stays empty.")
            return
        if re.match(r"(?i)file:|[a-z]:[\\/]|\\\\|/(?:users|home|volumes)/", unquote(target)):
            self.add("MEDIUM", "linked-file", slides[0], f"{what} points to a file on the computer of the author ({short(name, 60)}). It fails everywhere else. Insert the file, or put it online and link that.")
        elif not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]+:", target) and target.split("#")[0]:
            if re.match(r"(?i)www\.", target):
                self.add("MEDIUM", "linked-file", slides[0], f"The link {short(target, 60)} has no https:// in front, so PowerPoint looks for a file of that name. Write the full address.")
                return
            try:
                there = (self.path.parent / unquote(target.split("#")[0])).exists()
            except (OSError, ValueError):
                there = False
            if not there:
                self.add("MEDIUM", "linked-file", slides[0], f"{what} points to the file {short(name, 60)}, which is not next to the deck. Send it along in the same place, insert it, or correct the link.")

    # --- readers ----------------------------------------------------------------------------------------

    def titles(self):
        missing = [s.number for s in self.shown if not s.title and any(x.text or x.kind != "text" for x in s.shapes)]
        if missing and len(missing) < len(self.shown):
            self.add("LOW", "no-title", None, f"No title on {listed(missing)}. Screen readers and the outline move from title to title. A title can be hidden from view and still be there.")
        elif missing:
            self.report.note(f"{self.path.name}: no slide uses the title box of its layout. Screen readers and the outline find no titles.")
        same = defaultdict(list)
        for slide in self.shown:
            if slide.title and not CONTINUED.search(slide.title):
                same[" ".join(slide.title.lower().split())].append(slide.number)
        repeated = {title: numbers for title, numbers in same.items() if len(numbers) > 1}
        if repeated:
            self.add("LOW", "same-title", None, f"{len(repeated)} title{'s are' if len(repeated) > 1 else ' is'} used on more than one slide. Say in the title what is different, or number them (1/2, 2/2).", " | ".join(f"\"{short(t, 40)}\": {listed(n)}" for t, n in list(repeated.items())[:4]))

    def pictures(self):
        without, weak = [], []
        for slide in self.shown:
            for shape in slide.shapes:
                if shape.kind not in ("picture", "chart", "diagram", "media") or shape.decorative or shape.hidden:
                    continue
                if not shape.alt:
                    without.append(slide.number)
                elif EMPTY_ALT.search(shape.alt):
                    weak.append(slide.number)
        if without or weak:
            self.add("LOW", "no-description", None, " ".join(filter(None, (f"{len(without)} pictures, charts, or videos have no description (alternative text): {listed(without)}." if without else "", f"{len(weak)} have only a file name or a description that a program made: {listed(weak)}." if weak else "")))
                     + " People who cannot see them learn nothing. Describe what each one shows, or mark it as decorative.")

    def places(self):
        small, cut = defaultdict(list), []
        wide, high = self.deck.size
        for slide in self.shown:
            for shape in slide.shapes:
                if shape.holder in ("ftr", "sldNum", "dt") or shape.kind in ("chart", "diagram"):
                    continue
                for paragraph in shape.paragraphs:
                    if paragraph.size and paragraph.size < 9.5 and len(re.findall(r"\w", paragraph.text)) >= 12 and not SOURCE.match(paragraph.text) and not self.outside(shape):
                        small[slide.number].append((paragraph.size, paragraph.text))
                if shape.box and shape.text and wide and not self.outside(shape):
                    left, top, w, h = shape.box
                    over = max(-left, left + w - wide, 0) / max(w, 1), max(-top, top + h - high, 0) / max(h, 1)
                    if max(over) > 0.25:
                        cut.append((slide.number, shape.text))
        if small:
            size, text = min((entry for entries in small.values() for entry in entries), key=lambda e: e[0])
            self.add("LOW", "small-text", None, f"Letters below 10 points on {listed(small)}, the smallest {size:.3g}. Nobody reads them from the back of a room.", short(text, 90))
        if cut:
            self.add("LOW", "cut-off", None, f"A box with text sticks out over the edge on {listed(n for n, _ in cut)}. Look whether words are cut off.", short(cut[0][1], 90))

    def footers(self):
        """A date in the footer that is older than the last change of the file."""
        saved = re.match(r"(\d{4})", self.deck.modified)
        dates = defaultdict(list)
        for slide in self.shown:
            for shape in slide.shapes:
                if shape.holder == "ftr" or shape.holder == "dt" and shape.fixed_date:
                    found = find_dates(shape.text, "dmy")
                    years = {d[2].year for d in found if d[2]} or {int(y) for y in re.findall(r"(?<![\d.,])(20\d\d)(?![\d.,-]*\d)", shape.text)}
                    if years and saved and max(years) < int(saved[1]):
                        dates[shape.text].append(slide.number)
        for text, numbers in list(dates.items())[:3]:
            self.add("LOW" if re.search(r"\u00a9|copyright|\(c\)", text, re.I) else "MEDIUM", "old-date", None, f"The footer on {listed(numbers)} says \"{short(text, 60)}\", but the file was last changed in {saved[1]}. Check whether the date came along from an older deck.")


def decks(paths, report):
    for name in paths:
        path = Path(name)
        if path.is_dir():
            for item in apei_report.walk(path):
                ending = Path(item).suffix.lower()
                if Path(item).name.startswith("~$"):
                    continue
                if ending in ENDINGS:
                    yield path / item
                elif ending in OTHERS:
                    report.skip(path / item, f"{OTHERS[ending]}; save it as .pptx and run again")
        elif not path.is_file():
            report.skip(path, "no such file or folder")
        elif path.suffix.lower() in ENDINGS:
            yield path
        else:
            report.skip(path, f"{OTHERS.get(path.suffix.lower(), 'not a PowerPoint file')}; save it as .pptx and run again")


def main():
    parser = argparse.ArgumentParser(description="Checks slide decks (.pptx) for contradicting figures, wrong totals, dead references, leftovers, and things that leave with the file.")
    parser.add_argument("paths", nargs="*", default=["."], help="decks or folders (default: this folder)")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("deck-check", "slide")
    for path in decks(args.paths, report):
        try:
            deck = read_deck(path)
        except OfficeError as error:
            report.skip(path, str(error).replace(".xlsx or .docx", ".pptx"))
            continue
        if not deck.slides:
            report.skip(path, "has no slides")
            continue
        Checker(report, path, deck).run()
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
