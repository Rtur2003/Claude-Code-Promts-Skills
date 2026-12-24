#!/usr/bin/env python3
"""Recomputes the statistics that a text reports, and lists what does not fit together.

    check_stats.py paper.docx                 one or more files (Markdown, text, LaTeX, Word, HTML), or a folder
    check_stats.py - < results.txt            text that you paste
    check_stats.py thesis.tex --all           also every recomputed p-value, to compare by eye
    check_stats.py paper.md --whole           the means are averages of whole numbers (ages, ratings, counts): test all of them

Checked: p-values against t, F, chi-square, r, z, and Q with their degrees of freedom (two-sided; one-sided where the text says so), with
all rounding allowed for; confidence intervals against estimate and p; "48 of 160 (30%)"; group sizes that do not add up to N; means and
SDs that whole numbers cannot have (GRIM and GRIMMER); p = .000; and "significant" beside p > .05. English and Turkish, points and commas.
A finding is a question for the author, not a verdict: a typing error, a rounded input, or a correction that the text does not mention can
explain it. Exit code: 0 = nothing HIGH, 1 = HIGH finding, 2 = a file could not be read, or no result was found. No network.
Standard library only.
"""

import argparse
import math
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402
import plaintext  # noqa: E402
import pvalues  # noqa: E402
import statparse  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
SUFFIXES = {".md", ".markdown", ".qmd", ".rmd", ".rst", ".txt", ".tex", ".docx", ".html", ".htm"}
ONE_SIDED = re.compile(r"\b(?:one|1|single)[- ]?(?:tailed|sided)|\bdirectional (?:test|hypothes)|\btek (?:yönlü|kuyruklu)|\beinseitig|\bunilat[eé]ral", re.I)
CORRECTED = re.compile(r"\b(?:bonferroni|holm|šid[aá]k|sidak|tukey|scheff[eé]|benjamini|fdr|false discovery|corrected|adjusted (?:p|for multiple)|permutation|bootstrap\w*|exact test|yates|düzeltilmiş|düzeltme\w*)\b", re.I)
EQUIVALENCE = re.compile(r"\bequivalen(?:t|ce)\b|\bTOST\b|\bnon-?inferior", re.I)  # tested against another value than zero
SPHERICITY = re.compile(r"\b(?:greenhouse|huynh|sphericity|küresellik)\b", re.I)
WHOLE = re.compile(r"\blikert\b|\b\d+[- ]point\b|\bnumber of\b|\bhow many\b|\bin years\b|\byears old\b|\b(?:mean|average) age\b|\bage[sd]?\s*\(|\byaş(?:ı|ları)?\b|\bsayısı\b|\b[5-9]'?l[iıüu] (?:ölçek|likert)", re.I)
ITEMS = re.compile(r"\bitems?\b|\bmadde\w*|\bsubscales?\b|\bcomposite\b|\baveraged?\b|\bfactor scores?\b|\bstandardi[sz]ed\b|\bweighted\b", re.I)
SENTENCE = re.compile(r"(?<=[.!?])[)\]\"\u201d]?\s+(?=[A-ZÇĞİÖŞÜÄÉ(\[\"\u201c])")
CLAUSE = re.compile(r";|,?\s\b(?:but|while|whereas|however|although|though|yet|ancak|fakat|ama|iken|whilst)\b", re.I)


class Text:
    """A document as passages with their first line; a table row is one passage."""

    def __init__(self, name, document):
        self.name, self.lines, self.passages, self.tables, table = name, document.lines, [], [], []
        for block in document.blocks:
            if block.kind == "code":
                continue
            block.text = re.sub(r"\\(?:mathit|mathrm|text|textit|emph|operatorname)\{([^{}\n]*)\}", r"\1", plaintext.signs(block.text))
            if block.kind == "row" and block.cells:
                table.append(block)
            elif table:
                self.tables.append((table, self.passages[-1] if self.passages else None))
                table = []
            self.passages.append((statparse.flat(block.text), block))
        if table:
            self.tables.append((table, None))
        self.whole = "\n".join(p[0] for p in self.passages)
        self.comma = statparse.decimal_comma(self.whole)
        self.one_sided, self.corrected, self.sphericity = (bool(p.search(self.whole)) for p in (ONE_SIDED, CORRECTED, SPHERICITY))


def percent(value):
    """A p-value as people print it."""
    if value < 0.0001:
        return "< .0001"
    return "= " + f"{value:.4f}".rstrip("0").lstrip("0").ljust(4, "0") if value < 0.99995 else "= 1.00"


def show(value):
    return f"{value:g}"


class Checker:
    def __init__(self, report, args):
        self.report, self.args, self.alpha = report, args, args.alpha
        self.table, self.counts = [], dict.fromkeys(("bare", "adjusted", "means"), 0)

    def add(self, text, severity, rule, line, message, evidence=""):
        self.report.add(severity, rule, text.name, line, message, evidence, text.lines)

    def check(self, text):
        self.zeros = []
        for passage, block in text.passages:
            line = lambda at, b=block: b.line_at(at)
            found, bare = statparse.results(passage, text.comma)
            self.counts["bare"] += bare
            for result in found:
                self.result(text, passage, result, line(result.start))
            self.ranges(text, passage, line, found)
            self.zero(text, passage, line)
            for start, sentence in sentences(passage):
                self.wording(text, sentence, line(start), block)
                self.sizes(text, sentence, line(start))
            self.shares(text, passage, line)
            self.means(text, passage, line)
        for table, before in text.tables:
            self.columns(text, table, before)
        if self.zeros:
            self.add(text, LOW, "p-is-zero", self.zeros[0], f"A p-value printed as .000 or 0 is never zero. Write p < .001.{also(self.zeros)}")

    # ---- a test statistic and its p-value

    def result(self, text, passage, result, line):
        p, kind = result.p, result.kind
        around = passage[max(0, passage.rfind(". ", 0, result.start)):result.end + 60]
        if p.adjusted or p.many or EQUIVALENCE.search(around):
            self.counts["adjusted"] += 1
            return
        problem = self.impossible(result)
        if problem:
            self.report.checked += 1
            self.add(text, MEDIUM, "impossible-value", line, f"{result.shown}: {problem}")
            return
        ranges = self.ranges_of(result)
        if not ranges:
            return
        self.report.checked += 1
        point = pvalues.p_value(kind, result.value.value, result.freedoms[0])
        self.table.append(f"  {text.name}:{line}: {result.shown}  ->  p {percent(point) if result.op == '=' else 'only bounded'}")
        if any(p.fits(low, high) for low, high in ranges):
            return
        has_sides = kind in ("t", "r", "z") or kind == "F" and result.freedoms[0][0] == 1 and p.op == "="
        half_fits = has_sides and any(p.fits(low / 2, high / 2) for low, high in ranges)
        other_side = has_sides and not p.ns and p.op == "=" and p.number.value > 0.5 and any(p.fits(1 - high / 2, 1 - low / 2) for low, high in ranges)
        if (half_fits or other_side) and (ONE_SIDED.search(around) or text.one_sided):
            return
        low, high = ranges[0]
        shown = f"about {percent(point).removeprefix('= ')}" if result.op == "=" else f"between {low:.3g} and {high:.3g}"
        statistic = " ".join(passage[result.start:p.start].split()).rstrip(" ,;:([$")
        statistic = re.sub(r"\W+(?:with|and|ve|und)$", "", statistic)
        start = f"{statistic} gives p {percent(point)}" if result.op == "=" else f"{statistic} gives a p {shown}"
        if not p.ns and p.op == "=" and p.number.value < 0.001 and high < 0.001:
            return
        if half_fits:
            self.add(text, MEDIUM, "one-sided-p", line, f"{start} (two-sided), and the text has half of that: {p.shown}. Was it a one-sided test? Then say so there; otherwise the p-value should be doubled.")
            return
        if other_side:
            self.add(text, MEDIUM, "one-sided-p", line, f"{start} (two-sided); the text has {p.shown}, which is what a one-sided test gives when the difference points the other way. Was the direction set the wrong way round?")
            return
        if not p.ns and p.op == "=" and result.op == "=" and min(abs(p.number.value - v) for r in ranges for v in r) <= 0.03 * p.number.value:
            return  # a difference that no reader would act on, for example from a statistic that was cut off
        claimed = p.significant(self.alpha)
        found = True if high <= self.alpha else False if low > self.alpha else None
        hint = self.hint(result)
        larger = not p.ns and p.op == "=" and p.number.value > high or p.ns
        if larger and (text.corrected or kind == "F" and text.sphericity and result.freedoms[0][0] > 1):
            self.add(text, MEDIUM, "corrected-p", line, f"{start}, and the text has a larger one: {p.shown}. Is it corrected for several tests or for sphericity? Then say so beside the value.")
            return
        if None not in (claimed, found) and claimed != found:
            self.add(text, HIGH, "p-decision", line, f"{start}, which is {'' if found else 'not '}significant at {show(self.alpha)}; the text has {p.shown}, which says the opposite. Which number was copied wrongly: the statistic, the degrees of freedom, or p?{hint}")
        else:
            self.add(text, MEDIUM, "p-differs", line, f"{start}; the text has {p.shown}, which does not fit even with rounding. Compare all three numbers with the output of the program.{hint}")

    def impossible(self, result):
        value, p = result.value.value, result.p
        if not p.ns and (p.number.value > 1 or p.number.value < 0 or re.fullmatch(r"0\d+", p.number.text)):
            return "a p-value lies between 0 and 1. Is a decimal point missing?"
        if result.kind == "r" and abs(value) > 1:
            return "a correlation lies between -1 and 1. Is a decimal point missing?"
        if result.kind in ("F", "chi2", "Q") and value < 0 and not result.shown.replace(" ", "").count("=-"):
            return ""
        if result.kind in ("F", "chi2", "Q") and value < 0:
            return f"{result.name} cannot be negative. Is the sign a dash, or was another statistic meant?"
        return ""

    def ranges_of(self, result):
        """The p-values that the printed, rounded statistic allows, for each way to read the numbers."""
        found = []
        for reading in result.value.texts:
            value, half = result.value.bounds(reading)
            value = abs(value)
            if result.kind == "r" and value > 1:
                continue
            for freedom in result.freedoms:
                options = [freedom, (freedom[0] - 2,)] if result.kind == "r" and freedom[0] > 3 else [freedom]  # some write r(N)
                for option in options:
                    high = pvalues.p_value(result.kind, max(0.0, value - half), option)
                    low = pvalues.p_value(result.kind, value + half, option)
                    if not math.isnan(high):
                        found.append((low if result.op != ">" else 0.0, high if result.op != "<" else 1.0))
        return found

    def hint(self, result):
        """A slip that would explain the difference."""
        p, freedom = result.p, result.freedoms[0]
        if not p.ns and p.op in "<≤>≥":
            flipped = statparse.PValue(">" if p.op in "<≤" else "<", p.number.text, p.start, p.end, p.shown)
            if any(flipped.fits(low, high) for low, high in self.ranges_of(result)):
                return f" With \"{flipped.op}\" instead of \"{p.op}\" it would fit."
        if result.kind == "F":
            result.freedoms = [freedom[::-1]]
            fits = any(p.fits(low, high) for low, high in self.ranges_of(result))
            result.freedoms = [freedom]
            if fits and freedom[0] != freedom[1]:
                return " With the two degrees of freedom exchanged it would fit."
        return ""

    # ---- intervals, shares, sizes, words

    def ranges(self, text, passage, line, results):
        for name, values, low, high, level, start, end in statparse.intervals(passage, text.comma):
            self.report.checked += 1
            (a, ah), (b, bh) = low.bounds(), high.bounds()
            shown = " ".join(passage[start:end].split())
            if a > b:
                self.add(text, MEDIUM, "interval-reversed", line(start), f"{shown}: the lower limit is above the upper one. Are they exchanged, or is a sign missing?")
                continue
            if all(v + h < a - ah or v - h > b + bh for v, h in (value.bounds() for value in values)):
                self.add(text, MEDIUM, "outside-its-interval", line(start), f"{shown}: the estimate lies outside its own interval. Is a sign or a digit wrong, or does the interval belong to another value?")
                continue
            if len(values) > 1:
                continue
            null = 1.0 if name.lstrip("a") in statparse.RATIOS else 0.0
            near = [p for p in statparse.p_values(passage[start:end + 40], text.comma) if not p.many and not p.adjusted]
            following = re.match(r"[\s,;)\]]*[pP]\s?[<=>≤≥]", passage[end:end + 40])
            near = [p for p in near if p.end <= end - start or following and p.start <= end - start + following.end()]
            claimed = near[0].significant(0.05) if len(near) == 1 else None
            if level != 95 or claimed is None or a - ah <= null <= a + ah or b - bh <= null <= b + bh or not near[0].ns and near[0].op == "=" and abs(near[0].number.value - 0.05) < 0.01:
                continue
            if claimed == (a < null < b):
                self.add(text, MEDIUM, "interval-and-p", line(start), f"{shown}: the interval {'includes' if a < null < b else 'excludes'} {null:g}, but the text has {near[0].shown}. A 95% interval and a two-sided test usually agree. Do they come from the same model?")

    def zero(self, text, passage, line):
        for p in statparse.p_values(passage, text.comma):
            if not p.ns and p.number.value == 0 and p.op in "=<≤":
                self.zeros.append(line(p.start))

    def shares(self, text, passage, line):
        for count, total, share, start, end in statparse.shares(passage):
            self.report.checked += 1
            places = len(share.partition(".")[2])
            if abs(count / total * 100 - float(share)) >= 0.9999 * 10 ** -places:  # rounded or cut off is fine, and both stay below one unit
                self.add(text, MEDIUM, "share-differs", line(start), f"\"{passage[start:end].strip()}\": {count} of {total} is {count / total * 100:.{max(places, 1)}f}%. Which of the three numbers is wrong?")

    def sizes(self, text, sentence, line):
        whole = re.findall(r"(?<![\w.])N\s*=\s*(\d{1,3}(?:,\d{3})+|\d+)(?![.,]?\d)", sentence)
        parts = [int(n.replace(",", "")) for n in re.findall(r"(?<![\w.])n(?:_?\{?\w{1,12}\}?)?\s*=\s*(\d{1,3}(?:,\d{3})+|\d+)(?![.,]?\d)", sentence)]
        if len(whole) != 1 or len(parts) < 2:
            return
        total = int(whole[0].replace(",", ""))
        self.report.checked += 1
        if sum(parts) != total and total not in parts and abs(sum(parts) - total) <= max(1, 0.1 * total) and len(re.findall(r"\bn", sentence)) >= len(parts):
            self.add(text, MEDIUM, "sizes-do-not-add-up", line, f"The groups ({' + '.join(map(str, parts))}) make {sum(parts)}, and the sentence says N = {total}. Did somebody drop out, or is a number wrong?", sentence)

    def wording(self, text, sentence, line, block):
        if block.kind == "row":
            return
        for clause in CLAUSE.split(sentence):
            values = statparse.p_values(clause, text.comma)
            sides = [p.significant(0.05) for p in values]
            if not sides or None in sides or len(set(sides)) != 1:
                continue
            claim = claims(clause, values[0].start)
            if claim is not None:
                self.report.checked += 1
                if claim != sides[0]:
                    self.add(text, MEDIUM, "words-and-p", line, f"The words say {'significant' if claim else 'not significant'}, the p-value{'s' if len(sides) > 1 else ''} beside {'them say' if len(sides) > 1 else 'them says'} the opposite. Which one is meant?", clause)

    # ---- whole-number data

    def means(self, text, passage, line):
        for mean, sd, size, start in statparse.means(passage):
            around = passage[max(0, start - 200):start + 80]
            self.mean(text, line(start), mean, sd, size, bool(WHOLE.search(around)) and not ITEMS.search(around))

    def mean(self, text, line, mean, sd, size, known):
        items = self.args.items
        places = len(mean.partition(".")[2])
        if size < 2 or size * items >= 10 ** places and not sd:
            return
        if not (known or self.args.whole):
            self.counts["means"] += 1
            return
        self.report.checked += 1
        who = f"{size} people with {items} items each" if items > 1 else f"{size} whole numbers"
        if not possible(mean, size * items):
            low, high = pvalues.nearest_means(mean, size * items)
            self.add(text, MEDIUM, "impossible-mean", line, f"M = {mean} with n = {size}: {who} give {low} or {high}, but not {mean}. Did fewer people answer, is it an average of several items (--items), or is a digit wrong?")
        elif sd and items == 1 and not pvalues.possible_sd(mean, sd, size):
            self.add(text, MEDIUM, "impossible-sd", line, f"M = {mean}, SD = {sd}, n = {size}: the mean is possible for whole numbers, this SD with it is not. Did fewer people answer, or is a digit wrong?")

    def columns(self, text, table, before):
        """Tables with columns such as n, M, SD, or t, df, p."""
        roles = {}
        for index, cell in enumerate(table[0].cells):
            name = re.sub(r"[\s.*_$\\{}]", "", statparse.flat(cell))
            role = {"n": "n", "N": "n", "M": "mean", "Mean": "mean", "mean": "mean", "X̄": "mean", "x̄": "mean", "Ort": "mean", "Ortalama": "mean", "SD": "sd", "StdDev": "sd", "SS": "sd", "Ss": "sd", "t": "t", "z": "z", "Z": "z", "df": "df", "DF": "df",
                    "Sd": "df", "sd": "df", "χ2": "chi2", "χ^2": "chi2", "X2": "chi2", "Chi2": "chi2", "p": "p", "P": "p", "pvalue": "p", "p-value": "p", "Sig": "p", "Sig(2-tailed)": "p"}.get(name)
            if role:
                roles.setdefault(role, []).append(index)
        if any(len(v) > 1 for v in roles.values()):
            return
        roles = {k: v[0] for k, v in roles.items()}
        if "df" in roles and "sd" not in roles and table[0].cells[roles["df"]].strip(" .*") == "sd" and "mean" in roles:
            roles["sd"] = roles.pop("df")
        kind = next((k for k in ("t", "chi2", "z") if k in roles), None)
        hint = bool(before and WHOLE.search(before[0]) and not ITEMS.search(before[0]))
        for block in table[1:]:
            cells = [statparse.flat(c).strip(" $") for c in block.cells]
            cell = lambda role: cells[roles[role]] if role in roles and roles[role] < len(cells) else ""
            if kind and "p" in roles and (kind == "z" or "df" in roles):
                stars = lambda c: re.sub(r"\s*(?:\*+|†)$", "", c)
                p = re.sub(r"^p\s*", "", stars(cell("p")))
                inner = f"({cell('df')})" if kind != "z" else ""
                if re.fullmatch(r"[<>=]?\s*\d*[.,]?\d+", p) and re.fullmatch(r"-?\d*[.,]?\d+", stars(cell(kind))):
                    row = f"{'χ2' if kind == 'chi2' else kind}{inner} = {stars(cell(kind))}, p {p if p[0] in '<>=' else '= ' + p}"
                    for result in statparse.results(row, text.comma or "," in p)[0]:
                        self.result(text, row, result, block.line)
                        if not result.p.ns and result.p.number.value == 0:
                            self.zeros.append(block.line)
            if "mean" in roles and "n" in roles and re.fullmatch(r"\d+[.,]\d+", cell("mean")) and re.fullmatch(r"\d{1,4}", cell("n")):
                sd = cell("sd") if re.fullmatch(r"\d*[.,]\d+", cell("sd")) else ""
                self.mean(text, block.line, cell("mean").replace(",", "."), ("0" if sd[:1] in (".", ",") else "") + sd.replace(",", "."), int(cell("n")), hint)

    def finish(self):
        c = self.counts
        if self.args.all and self.table:
            self.report.note("\n".join(["RECOMPUTED (two-sided for t, r, and z):", *self.table]))
        if c["bare"]:
            self.report.note(f"{c['bare']} test statistic(s) with a p-value have no degrees of freedom beside them, so they were not recomputed.")
        if c["adjusted"]:
            self.report.note(f"{c['adjusted']} p-value(s) are marked as adjusted, stand for several tests, or belong to an equivalence test, and were not recomputed.")
        if c["means"]:
            self.report.note(f"{c['means']} mean(s) with n were not tested, because the text does not say that the data are whole numbers. If they are (ratings, ages in years, counts), add --whole, and --items K for an average of K items.")


def possible(mean, count):
    return bool(pvalues.possible_sums(mean, count))


def also(lines):
    rest = sorted(set(lines) - {lines[0]})
    return f" Also line{'s' if len(rest) > 1 else ''} {', '.join(map(str, rest[:10]))}{' and more' if len(rest) > 10 else ''}." if rest else ""


def sentences(passage):
    at = 0
    for match in SENTENCE.finditer(passage):
        yield at, passage[at:match.start()]
        at = match.end()
    yield at, passage[at:]


HEDGED = re.compile(r"\b(?:marginal\w*|approach\w*|trend\w*|nearly|almost|borderline|level|criterion|threshold|cut-?off|alpha|α|if|whether|when|except|other than|apart from|after|before|corrected|correction|adjust\w*|bonferroni|holm|fdr|only|longer|previous\w*|düzey\w*|sınır\w*|eğer|dışında|hariç|düzelt\w*|"
                    r"near|clinical\w*|practical\w*|assum\w*|consider\w*|defin\w*|denote\w*|indicat\w*|set at|kabul|10\s?%|expect\w*|predict\w*|hypothes\w*|would|should|could|bold|stars?|asterisk\w*|equivalen\w*|bayes\w*)\b", re.I)
NEGATED = re.compile(r"\b(?:not|no|nor|neither|never|without|cannot|fail\w* to|\w+n['\u2019]t)\s+(?:[\w-]+\s+){0,4}significan\w*|\b(?:non[-\s]?|in)significan\w*", re.I)
AFFIRMED = re.compile(r"\b(?:was|were|is|are|be|been|reached|remained|became|proved)\s+(?:(?:also|both|all|statistically|highly|very|again|still)\s+){0,2}significant\b|\b(?:found|find|show\w*|reveal\w*|observ\w*|had|has|yield\w*|(?:was|were|is|are) an?)\s+(?:(?:an?|statistically|highly|also)\s+){0,2}significant\b"
                      r"|\bsignificantly\s+(?:\w+er|more|less|differ\w*|correlat\w*|predict\w*|increas\w*|decreas\w*|reduc\w*|improv\w*|affect\w*)\b", re.I)
TURKISH_NO = re.compile(r"\b(?:değil\w*|yok\w*|\w+m[ae](?:mış|miş|dığı|diği|dı|di|makta|mekte|z)\w*|olmayan)\b", re.I)


def claims(clause, at):
    """What the words right before a p-value say: True for significant, False for not significant, None for neither or a hedge.
    The claim has to stand before the value and close to it, because a sentence can report several things."""
    if HEDGED.search(clause):
        return None
    before = clause[max(0, at - 170):at]
    if re.search(r"\bat\s*$", before):  # "significant at p < .05" is the level
        return None
    if turkish := list(re.finditer(r"\banlamlı\b", before, re.I)):
        between = before[turkish[-1].end():]
        if len(between) > 90:
            return None
        if TURKISH_NO.search(between):
            return False
        return None if TURKISH_NO.search(clause[at:]) or not re.search(r"\b(?:bulun|sapta|göster|görül|tespit|belirle|fark|ilişki|vardır)", between, re.I) else True
    if len(re.findall(r"signifi", clause, re.I)) != 1:
        return None
    for pattern, says in ((NEGATED, False), (AFFIRMED, True)):
        if match := pattern.search(before):
            if says and re.search(r"\b(?:not|no|none|nor|neither|never|few|\w+n['\u2019]t)\b", before, re.I):
                return None
            return says if len(statparse.STAT.sub("", before[match.end():])) <= 80 else None
    return None


def collect(args, report):
    for given in args.paths:
        if given == "-":
            text = (sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode()).decode("utf-8", "replace").replace("\r\n", "\n")
            yield "(pasted text)", plaintext.Document(Path("pasted.md"), plaintext.parse(text, ".md"), text.split("\n"), text)
            continue
        path = Path(given)
        if path.is_dir():
            files = [(path / n, n if str(path) == "." else (path / n).as_posix()) for n in apei_report.walk(path, args.exclude) if Path(n).suffix.lower() in SUFFIXES]
        else:
            files = [(path, str(path))]
        for file, name in files:
            try:
                yield name, plaintext.read(file)
            except plaintext.DocError as error:
                report.skip(name, str(error))


def main():
    parser = argparse.ArgumentParser(description="Recomputes the statistics that a text reports and lists what does not fit together.")
    parser.add_argument("paths", nargs="+", help="files or folders, or - for text on standard input")
    parser.add_argument("--alpha", type=float, default=0.05, help="level of significance (default: 0.05)")
    parser.add_argument("--whole", action="store_true", help="the data are whole numbers: test every mean and SD with its n")
    parser.add_argument("--items", type=int, default=1, metavar="K", help="each person's score is the average of K whole-number items")
    parser.add_argument("--all", action="store_true", help="list every recomputed p-value")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if not 0 < args.alpha < 1 or args.items < 1:
        parser.error("--alpha lies between 0 and 1, and --items is at least 1")
    report = apei_report.Report("stats-check", "result")
    checker, statparse.PValue.alpha = Checker(report, args), args.alpha
    for name, document in collect(args, report):
        checker.check(Text(name, document))
    checker.finish()
    if not report.checked and not report.incomplete:
        report.skip(", ".join(args.paths[:3]), "no statistical result was found in a form that can be recomputed, such as t(28) = 2.20, p = .036")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
