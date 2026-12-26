#!/usr/bin/env python3
"""Checks a table of marks against its rubric, and compares the people who marked.

    check_grades.py scores.csv --rubric rubric.csv
    check_grades.py scores.csv --rubric rubric.csv --bands "A=90,B=80,C=70"    also grades and near misses
    check_grades.py scores.csv --id candidate --grader interviewer --total sum   when the columns have other names

scores.csv: one row for each paper and marker with one column for each criterion, or one row for each single mark (criterion, score).
rubric.csv: criterion, max, and where needed min, step, weight. A Markdown table or JSON works too.
Checked: marks out of range, missing marks, totals and grades that do not follow from the marks, papers entered twice, markers who are
stricter than others on the same papers, agreement (quadratic weighted kappa), pairs of marks that lie far apart, criteria that separate
nobody, near misses, and comments that sound unlike the mark. A finding names the row, never the person: no name, id, or comment is printed.
Exit code: 0 = nothing HIGH, 1 = HIGH finding, 2 = nothing could be checked, or a part could not. No network.
Standard library only.
"""

import argparse
import csv
import io
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
ROLES = {
    "id": r"(?:student|candidate|applicant|participant|paper|essay|submission|script|learner|pupil|author|proposal|manuscript|öğrenci|aday|başvuru)(?:[ _-]?(?:id|no|nr|number|name|code|numarası|adı))?|id|no|name|email|e-mail|ad soyad",
    "grader": r"(?:grader|marker|rater|reviewer|interviewer|assessor|examiner|judge|evaluator|scorer|teacher|panelist|ta|değerlendiren|öğretmen|hakem|jüri|puanlayan)(?:[ _-]?(?:id|name|no|adı))?|(?:graded|marked|reviewed|scored|evaluated)[ _-]?by",
    "total": r"(?:total|sum|overall|final|average|avg|mean|weighted average)(?:[ _-]?(?:score|mark|marks|points|grade))?|(?:genel )?toplam(?: puan)?|(?:(?:genel|ağırlıklı|not|dönem|yıl sonu) )*ortalama(?:sı)?|ort\.?|başarı notu|percent(?:age)?|%",
    "grade": r"(?:letter[ _-]?)?grade|band|result|decision|harf(?: notu)?|not|sonuç|karar",
    "comment": r"(?:comment|feedback|note|remark|rationale|justification|yorum|açıklama|geri bildirim|gerekçe)s?(?:\b.*)?",
    "criterion": r"criterion|criteria|dimension|rubric[ _-]?item|competency|question|kriter|ölçüt|soru",
    "score": r"score|mark|marks|points|rating|puan",
}
IGNORED = re.compile(r"(?:date|time|timestamp|submitted|group|class|section|course|round|attempt|email|e-mail|first[ _-]?name|last[ _-]?name|surname|gender|age|school|role|position|tarih|sınıf|şube|grup|url|link|file|status|order|row|index)(?:[ _-].*)?$", re.I)
GOOD = re.compile(r"\b(?:excellent|outstanding|perfect|flawless|exemplary|superb|brilliant|exceptional|very strong|strong hire|mükemmel|kusursuz|harika|çok başarılı|örnek niteliğinde)\b", re.I)
POOR = re.compile(r"\b(?:missing|incomplete|does not (?:address|answer|meet)|fails? to|failed to|incorrect|no evidence|not attempted|very weak|off[- ]topic|plagiari\w*|unsupported|major (?:errors?|gaps?)|eksik|yetersiz|yanlış|cevaplanmamış|konu dışı|çok zayıf)\b", re.I)
SOFTENED = re.compile(r"\b(?:not|no|never|without|nothing|isn'?t|wasn'?t|minor|only|almost|nearly|değil|hiçbir|yok)\b(?:\W+\w+){0,2}\W*$", re.I)


class Problem(ValueError):
    pass


def number(text):
    """The value of "7", "7.5", "7,5", "%40", or "7/10", or None."""
    text = str(text).strip().replace("\u00a0", "")
    match = re.fullmatch(r"%?\s*([+-]?\d+(?:[.,]\d+)?)\s*(?:/\s*\d+(?:[.,]\d+)?|%|pts?|points?|puan)?", text)
    return float(match.group(1).replace(",", ".")) if match else None


def read_table(path):
    text = apei_report.read_text(path)
    if text is None:
        raise Problem("cannot be read as text: export the sheet as CSV (UTF-8)")
    text = text.lstrip("\ufeff")
    head = text.split("\n", 1)[0]
    mark = max(",;\t|", key=head.count)
    reader, rows, at = csv.reader(io.StringIO(text), delimiter=mark if head.count(mark) else ","), [], 1
    try:
        for row in reader:
            if any(c.strip() for c in row):
                rows.append((at, [c.strip() for c in row]))
            at = reader.line_num + 1
    except csv.Error as error:
        raise Problem(f"broken CSV ({error})") from None
    if len(rows) < 2:
        raise Problem("has no rows below the header")
    return rows


class Criterion:
    def __init__(self, name, top, low=0.0, step=None, weight=1.0):
        self.name, self.top, self.low, self.step, self.weight = name, top, low, step, weight


def read_rubric(path):
    """([Criterion], {grade: lower limit})"""
    text, bands = apei_report.read_text(path) or "", {}
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except (ValueError, RecursionError) as error:
            raise Problem(f"broken JSON ({error})") from None
        if isinstance(data, dict):
            bands = {str(k): float(v) for k, v in data.get("bands", {}).items()}
        items = data.get("criteria", []) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [{"criterion": k, "max": v} if not isinstance(v, dict) else {"criterion": k, **v} for k, v in items.items()]
        rows = [{str(k).lower(): v for k, v in i.items()} for i in items if isinstance(i, dict)]
    elif path.suffix.lower() in (".md", ".markdown"):
        lines = [[c.strip(" *`") for c in re.split(r"(?<!\\)\|", row.strip().strip("|"))] for row in text.split("\n") if row.count("|") >= 2]
        lines = [r for r in lines if not all(re.fullmatch(r":?-+:?", c) or not c for c in r)]
        if len(lines) < 2:
            raise Problem("holds no table with the columns criterion and max")
        rows = [dict(zip([h.lower() for h in lines[0]], r)) for r in lines[1:]]
    else:
        table = read_table(path)
        rows = [dict(zip([h.lower() for h in table[0][1]], r)) for _, r in table[1:]]

    def pick(row, *names):
        return next((row[k] for n in names for k in row if re.fullmatch(n, k.strip())), None)

    criteria = []
    for row in rows:
        name = pick(row, "criterion", "criteria", "name", "dimension", "item", "kriter", "ölçüt", "question", "soru", "competency")
        top = pick(row, r"max(?:imum)?(?:[ _-]?(?:score|points|marks))?", "points", "marks", "score", "out of", "puan", "en (?:yüksek|çok)", "azami.*")
        if name and re.fullmatch(r"(?i)total|sum|toplam", str(name).strip()):
            continue
        if not name or number(top) is None:
            raise Problem(f"every criterion needs a name and a maximum; row {rows.index(row) + 1} has none")
        written = str(pick(row, "weight", "ağırlık", "factor", "katsayı") or "").strip()
        weight, percent = number(written), "%" in written
        if written and weight is None:
            raise Problem(f"the weight of {name} is no number, so no total could be checked")
        criteria.append(Criterion(str(name).strip(), number(top), number(pick(row, r"min(?:imum)?.*", "en (?:az|düşük)") or "") or 0.0, number(pick(row, "step", "increment", "adım") or ""), (weight / 100 if percent else weight) if weight is not None else 1.0))
    if not criteria:
        raise Problem("holds no criterion")
    return criteria, bands


def squash(text):
    return re.sub(r"[\W_]+", "", re.sub(r"\([^)]*\)|/\s*\d+.*$", "", str(text).casefold()))


class Row:
    """All marks of one marker for one paper."""
    __slots__ = ("line", "paper", "grader", "marks", "total", "totals", "grade", "comment", "raw")

    def __init__(self, line, paper, grader):
        self.line, self.paper, self.grader = line, paper, grader
        self.marks, self.raw, self.total, self.totals, self.grade, self.comment = {}, {}, None, [], "", ""


def roles(header, args, criteria=None):
    """{role: column}; the options win over the names in the rubric, and those over the guesses: "Final" is often an exam."""
    found = {}
    taken = {squash(c.name) for c in criteria or ()}
    free = {i for i, h in enumerate(header) if squash(h) not in taken}
    for role in ROLES:
        given = getattr(args, role, None)
        if given:
            match = next((i for i, h in enumerate(header) if h.casefold() == given.casefold()), None)
            if match is None:
                raise Problem(f"has no column called \"{given}\" (--{role})")
            found[role] = match
    for role, pattern in ROLES.items():
        if role not in found:
            matches = [i for i, h in enumerate(header) if i in free and i not in found.values() and re.fullmatch(pattern, h.strip(), re.I)]
            if role == "total":
                matches.sort(key=lambda i: squash(header[i]) == "final")  # an exam, when another column is the total
            if matches:
                found[role] = matches[0]
    return found


def load(table, criteria, args, report, path):
    """([Row], [Criterion]). Without a rubric the maxima come from headers such as "Thesis (10)" or "Thesis /10"."""
    header = table[0][1]
    where = roles(header, args, criteria)
    if "total" in where and "grade" not in where and not any(number(r[where["total"]]) is not None for _, r in table[1:] if len(r) > where["total"]):
        where["grade"] = where.pop("total")  # letters under "final grade"
    if "criterion" in where and "score" in where:
        names = {squash(r[where["criterion"]]) for _, r in table[1:] if len(r) > where["criterion"]}
        columns = None
    else:
        columns = {}
        taken = {i for role, i in where.items() if role not in ("criterion", "score") or getattr(args, role, None)}
        more = [i for i, h in enumerate(header) if i not in taken and re.fullmatch(ROLES["total"], h.strip(), re.I) and squash(h) not in ({squash(c.name) for c in criteria} if criteria else {"final"})]
        taken.update(more)  # a total and an average
        for index, title in enumerate(header):
            if index in taken or not title or not criteria and IGNORED.match(title):
                continue
            columns[index] = title
        names = {squash(t) for t in columns.values()}
    if criteria is None:
        criteria = []
        if columns is not None:
            for index, title in list(columns.items()):
                values = [number(r[index]) for _, r in table[1:] if index < len(r) and r[index]]
                if not values or sum(v is not None for v in values) < 0.7 * len(values):
                    del columns[index]
                    continue
                top = re.search(r"(?:\(|/|out of\s*)\s*(?:max\.?\s*)?(\d+(?:[.,]\d+)?)", title)
                criteria.append(Criterion(title, number(top.group(1)) if top else None))
        else:
            criteria = [Criterion(n, None) for n in dict.fromkeys(r[where["criterion"]] for _, r in table[1:] if len(r) > where["criterion"])]
        if any(c.top is None for c in criteria):
            report.skip("rubric", "no maximum is known, so range and totals by weight were not checked: pass --rubric")
    by_name = {squash(c.name): c for c in criteria}
    absent = [c.name for c in criteria if squash(c.name) not in names]
    if absent:
        report.add(HIGH, "criterion-missing", path, 1, f"The rubric has {len(absent)} criteri{'on' if len(absent) == 1 else 'a'} without marks in the table: {', '.join(absent[:6])}. Check the spelling of the column, or mark it.")
    rows, papers = [], {}
    if columns is not None:
        extra = [t for t in columns.values() if squash(t) not in by_name and not IGNORED.match(t)]
        if extra:
            report.note(f"Columns that are not in the rubric were left out: {len(extra)}. If one of them is a criterion, add it to the rubric.")
        for line, cells in table[1:]:
            cells = cells + [""] * (len(header) - len(cells))
            row = Row(line, cells[where["id"]].casefold() if "id" in where else f"#{line}", cells[where["grader"]].casefold() if "grader" in where else "")
            for index, title in columns.items():
                criterion = by_name.get(squash(title))
                if criterion:
                    row.raw[criterion.name] = cells[index]
            row.total = cells[where["total"]] if "total" in where else ""
            row.totals = [(header[i], cells[i]) for i in ([where["total"]] if "total" in where else []) + more]
            row.grade = cells[where["grade"]] if "grade" in where else ""
            row.comment = " ".join(cells[i] for i, h in enumerate(header) if re.fullmatch(ROLES["comment"], h.strip(), re.I) or i == where.get("comment"))
            rows.append(row)
    else:
        for line, cells in table[1:]:
            cells = cells + [""] * (len(header) - len(cells))
            key = (cells[where["id"]].casefold() if "id" in where else "", cells[where["grader"]].casefold() if "grader" in where else "")
            row = papers.get(key)
            if row is None:
                row = papers[key] = Row(line, *key)
                rows.append(row)
            criterion = by_name.get(squash(cells[where["criterion"]]))
            if criterion is None:
                report.add(HIGH, "unknown-criterion", path, line, "The rubric has no criterion with the name in this row.")
            elif criterion.name in row.raw:
                report.add(HIGH, "marked-twice", path, line, f"The same marker gave this paper a second mark for {criterion.name} (first on line {row.line} or later). Keep one.")
            else:
                row.raw[criterion.name] = cells[where["score"]]
            row.comment += " " + (cells[where["comment"]] if "comment" in where else "")
    if "id" not in where:
        report.note("No column names the paper, so papers that were marked twice cannot be compared: pass --id COLUMN.")
    return rows, criteria, where


class Marks:
    def __init__(self, rows, criteria, bands, args, report, path):
        self.rows, self.criteria, self.bands, self.args, self.report, self.path = rows, criteria, bands, args, report, path
        self.labels = {}
        for row in rows:
            if row.grader and row.grader not in self.labels:
                self.labels[row.grader] = f"marker {letters(len(self.labels))}"
        self.scale = sum(c.top * c.weight for c in criteria) if all(c.top is not None for c in criteria) else None

    def add(self, severity, rule, line, message):
        self.report.add(severity, rule, self.path, line, message)

    def each_mark(self):
        empty = set()
        for criterion in self.criteria:
            if len(self.rows) > 1 and not any(r.raw.get(criterion.name, "").strip() for r in self.rows):
                empty.add(criterion.name)  # one line for the column, not one for each student
                if any(criterion.name in r.raw for r in self.rows):
                    self.add(MEDIUM, "missing-mark", self.rows[0].line, f"The column {criterion.name} is empty in all {len(self.rows)} rows, so no total could be checked. Enter the marks, or take the criterion out of the rubric.")
        for row in self.rows:
            for criterion in self.criteria:
                if criterion.name in empty:
                    continue
                raw = row.raw.get(criterion.name, "")
                self.report.checked += 1
                if raw.strip() in ("", "-", "n/a", "N/A"):
                    self.add(MEDIUM, "missing-mark", row.line, f"No mark for {criterion.name}." + (" The row has a total all the same, so the gap was counted as zero or forgotten." if row.total else ""))
                    continue
                value = number(raw)
                if value is None:
                    self.add(HIGH, "not-a-number", row.line, f"The mark for {criterion.name} is not a number, so sums skip it without a word.")
                    continue
                row.marks[criterion.name] = value
                if criterion.top is not None and not criterion.low <= value <= criterion.top:
                    self.add(HIGH, "out-of-range", row.line, f"{criterion.name}: {show(value)} is outside {show(criterion.low)} to {show(criterion.top)}.")
                elif criterion.step and abs((value - criterion.low) / criterion.step - round((value - criterion.low) / criterion.step)) > 1e-6:
                    self.add(MEDIUM, "off-step", row.line, f"{criterion.name}: {show(value)} is no step of {show(criterion.step)}, which the rubric asks for.")

    def result(self, row):
        """The total that the marks give, or None when one is missing."""
        if len(row.marks) < len(self.criteria):
            return None
        return sum(row.marks[c.name] * c.weight for c in self.criteria)

    def totals(self):
        """Every column that is a total or an average, against the formula that most of its rows follow."""
        for index in range(max((len(r.totals) for r in self.rows), default=0)):
            self.one_total(index)

    def one_total(self, index):
        kinds = Counter()
        checks = []
        weights = sum(c.weight for c in self.criteria)
        for row in self.rows:
            title, raw = row.totals[index]
            wanted, given = self.result(row), number(raw) if raw else None
            if wanted is None or given is None:
                continue
            options = {"sum": wanted, "plain": sum(row.marks.values())}
            if self.scale:
                options["percent"] = wanted / self.scale * 100
                plain = sum(c.top for c in self.criteria)
                options["plain percent"] = sum(row.marks.values()) / plain * 100 if plain else 0
            options["mean"] = statistics.fmean(row.marks.values())
            options["weighted mean"] = wanted / weights if weights else 0
            fits = {k for k, v in options.items() if abs(v - given) <= 0.5 * 10 ** -decimals(raw) + 1e-9}
            kinds.update(fits)
            checks.append((row, given, options, fits))
        if not checks:
            return
        kind, count = max(((k, kinds[k]) for k in ("sum", "percent", "plain", "plain percent", "mean", "weighted mean")), key=lambda p: p[1])
        self.report.checked += len(checks)
        if count < 0.5 * len(checks) or count < 2 and len(checks) > 2:
            text = f"the column {title} follows neither the sum, the weighted sum, the percentage, nor the mean of the marks in most rows ({count} of {len(checks)} fit), so the formula is unknown"
            if index:
                self.report.note(f"Not checked: {text}.")
            else:
                self.report.skip("totals", text)
            return
        label = "total" if index == 0 and len(self.rows[0].totals) == 1 else f"column {title}"
        for row, given, options, fits in checks:
            if kind not in fits:
                self.add(HIGH, "wrong-total", row.line, f"The {label} says {show(given)}, the marks give {show(round(options[kind], 2))} ({'weighted ' if kind == 'sum' and any(c.weight != 1 for c in self.criteria) else ''}{kind.replace('plain', 'unweighted')}).")

    def duplicates(self):
        seen = {}
        for row in self.rows:
            key = (row.paper, row.grader)
            if row.paper.startswith("#") or not row.paper:
                continue
            if key in seen:
                self.add(HIGH, "marked-twice", row.line, f"The same paper{' by the same marker' if row.grader else ''} is already on line {seen[key]}. Averages count it twice.")
            else:
                seen[key] = row.line

    def grades(self):
        """Grade against the band, equal totals with different grades, and totals just below a border."""
        results = [(row, self.result(row)) for row in self.rows]
        results = [(r, v) for r, v in results if v is not None]
        borders = sorted(((limit, name) for name, limit in self.bands.items()), reverse=True)
        percent = bool(borders) and self.scale and self.scale != 100 and max(b for b, _ in borders) > self.scale or bool(borders and self.args.percent)
        graded = [(r, v) for r, v in results if r.grade]
        if borders and self.scale:
            near = []
            margin = self.args.near if self.args.near is not None else (1.0 if percent else self.scale / 100)
            for row, value in results:
                level = value / self.scale * 100 if percent else value
                right = next((name for limit, name in borders if level >= limit - 1e-9), None)
                if row.grade:
                    self.report.checked += 1
                    if right is not None and row.grade.casefold() != right.casefold():
                        rounded = next((name for limit, name in borders if round(level) >= limit), None)
                        self.add(HIGH if rounded is None or rounded.casefold() != row.grade.casefold() else MEDIUM, "wrong-grade", row.line,
                                 f"{show(round(level, 2))} is grade {right} by the bands, the table says {row.grade}." + (" It fits only after rounding: apply the same rule to every paper." if rounded and rounded.casefold() == row.grade.casefold() else ""))
                if any(0 < limit - level <= margin for limit, _ in borders):
                    near.append((row.line, level, next(name for limit, name in reversed(borders) if limit > level)))
            if near:
                self.add(LOW, "near-border", near[0][0], f"{len(near)} result{'s' if len(near) > 1 else ''} within {show(margin)} below a border: lines {', '.join(str(n[0]) for n in near[:12])}{' and more' if len(near) > 12 else ''}. Read these again before the grades go out, and the ones just above the border with the same care.")
        elif graded:
            groups = defaultdict(set)
            for row, value in graded:
                groups[round(value, 6)].add(row.grade.casefold())
            for value, names in groups.items():
                self.report.checked += 1
                if len(names) > 1:
                    lines = [r.line for r, v in graded if round(v, 6) == value]
                    self.add(HIGH, "tie-with-two-grades", lines[0], f"{show(value)} points got {len(names)} different grades (lines {', '.join(map(str, lines[:8]))}). Equal results need equal grades, or a written reason.")

    def markers(self):
        """Compares two markers on the papers that both have marked."""
        papers = defaultdict(dict)
        for row in self.rows:
            if row.grader and row.paper and not row.paper.startswith("#") and row.grader not in papers[row.paper]:
                papers[row.paper][row.grader] = row
        graders = list(self.labels)
        if len(graders) < 2:
            return
        output, pairs, span = [], 0, self.scale or 0
        for a, b in combinations(graders, 2):
            both = [(p[a], p[b]) for p in papers.values() if a in p and b in p]
            totals = [(self.result(x), self.result(y), x, y) for x, y in both]
            totals = [t for t in totals if t[0] is not None and t[1] is not None]
            if not totals:
                continue
            pairs += 1
            self.report.checked += len(totals)
            n, gaps = len(totals), [x - y for x, y, _, _ in totals]
            middle = statistics.fmean(gaps)
            span_here = span or max(max(x, y) for x, y, _, _ in totals) or 1
            text = f"  {self.labels[a]} and {self.labels[b]}: {n} shared papers, mean difference {show(round(abs(middle), 2))} of {show(span_here)}"
            if n >= 5:
                spread = statistics.stdev(gaps)
                half = t_quantile(n - 1) * spread / n ** 0.5
                text += f" (95% interval {show(round(middle - half, 2))} to {show(round(middle + half, 2))})"
                if abs(middle) > half and abs(middle) >= 0.03 * span_here:
                    strict, mild = (a, b) if middle < 0 else (b, a)
                    self.add(MEDIUM, "marker-severity", totals[0][2].line, f"On the same {n} papers {self.labels[strict]} gives {show(round(abs(middle), 1))} points less than {self.labels[mild]} (of {show(span_here)}). Let both explain two of these papers to each other before you adjust any mark.")
            if n >= 10:
                kappa = weighted_kappa([t[0] for t in totals], [t[1] for t in totals])
                close = sum(abs(g) <= 0.05 * span_here for g in gaps) / n
                text += f", kappa {kappa:.2f}" if kappa is not None else ", kappa undefined (no spread)"
                text += f", {close:.0%} within 5% of the scale"
                weak = []
                for criterion in self.criteria:
                    values = [(x.marks.get(criterion.name), y.marks.get(criterion.name)) for x, y in both]
                    values = [v for v in values if None not in v]
                    k = weighted_kappa([v[0] for v in values], [v[1] for v in values]) if len(values) >= 10 else None
                    if k is not None:
                        weak.append((k, criterion.name))
                if weak and min(weak)[0] < 0.6:
                    k, name = min(weak)
                    self.add(MEDIUM if n >= 20 else LOW, "low-agreement", totals[0][2].line, f"{self.labels[a]} and {self.labels[b]} agree least on {name}: quadratic weighted kappa {k:.2f} on {n} papers. The wording of this criterion leaves room; look for the sentence that both read differently.")
            else:
                text += "; too few papers for an agreement figure (10 or more)"
            output.append(text)
            far = [(x.line, y.line, abs(g)) for (_, _, x, y), g in zip(totals, gaps) if abs(g) >= self.args.apart / 100 * span_here]
            if far:
                far.sort(key=lambda f: -f[2])
                self.add(MEDIUM, "far-apart", far[0][0], f"{len(far)} paper{'s' if len(far) > 1 else ''} with at least {show(self.args.apart)}% of the scale between the two marks: lines {', '.join(f'{x}/{y}' for x, y, _ in far[:10])}{' and more' if len(far) > 10 else ''}. A third person should mark them without seeing either mark.")
        if output:
            self.report.note("\n".join(["MARKERS ON THE SAME PAPERS:", *output[:20], *([f"  ... and {len(output) - 20} more pairs"] if len(output) > 20 else [])]))
        elif pairs == 0:
            means = {g: [self.result(r) for r in self.rows if r.grader == g and self.result(r) is not None] for g in graders}
            rows = [f"  {self.labels[g]}: {len(v)} papers, mean {show(round(statistics.fmean(v), 1))}" for g, v in means.items() if v]
            self.report.note("\n".join(["NO PAPER WAS MARKED BY TWO PEOPLE. Different means can come from different papers, so strictness cannot be compared. Have about ten papers marked twice.", *rows[:20]]))
        self.report.note("Markers are named in order of appearance: " + ", ".join(f"{label} first on line {next(r.line for r in self.rows if r.grader == g)}" for g, label in list(self.labels.items())[:12]))

    def spread(self):
        """What the distribution says about the rubric."""
        if len(self.rows) < 10:
            return
        for criterion in self.criteria:
            values = [r.marks[criterion.name] for r in self.rows if criterion.name in r.marks]
            if len(values) >= 10:
                most, count = Counter(values).most_common(1)[0]
                if count >= 0.9 * len(values):
                    self.add(LOW, "flat-criterion", 1, f"{criterion.name}: {count} of {len(values)} marks are {show(most)}. The criterion separates nobody: it is a minimum requirement, or it was not really marked.")
        if len(self.criteria) >= 3 and all(c.top for c in self.criteria):
            full = [r for r in self.rows if len(r.marks) == len(self.criteria)]
            for grader in self.labels or {"": ""}:
                mine = [r for r in full if r.grader == grader or not self.labels]
                same = [r for r in mine if len({round(r.marks[c.name] / c.top, 2) for c in self.criteria}) == 1 and 0 < r.marks[self.criteria[0].name] < self.criteria[0].top]
                if len(mine) >= 10 and len(same) >= 0.6 * len(mine):
                    self.add(LOW, "same-mark-everywhere", same[0].line, f"{self.labels.get(grader, 'The table')}: {len(same)} of {len(mine)} papers have the same level in all {len(self.criteria)} criteria. That often means one overall impression was copied into each column.")
        results = [v for r in self.rows if (v := self.result(r)) is not None]
        if len(results) >= 10:
            ordered = statistics.quantiles(results, n=4)
            self.report.note(f"Totals: {len(results)} results, lowest {show(round(min(results), 2))}, quartiles {', '.join(show(round(q, 2)) for q in ordered)}, highest {show(round(max(results), 2))}" + (f", scale to {show(self.scale)}" if self.scale else ""))

    def comments(self):
        if not self.scale:
            return
        low, high = [], []
        for row in self.rows:
            value = self.result(row)
            if value is None or not row.comment.strip():
                continue
            self.report.checked += 1
            level = value / self.scale
            good = [m for m in GOOD.finditer(row.comment) if not SOFTENED.search(row.comment[:m.start()])]
            poor = [m for m in POOR.finditer(row.comment) if not SOFTENED.search(row.comment[:m.start()])]
            if level <= 0.5 and good and not poor:
                low.append(row.line)
            elif level >= 0.85 and poor and not good:
                high.append(row.line)
        for lines, text in ((low, "praise beside a mark in the lower half"), (high, "a serious fault beside a mark in the top 15%")):
            if lines:
                self.add(LOW, "comment-and-mark", lines[0], f"{len(lines)} comment{'s' if len(lines) > 1 else ''} with {text}: line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines[:12]))}{' and more' if len(lines) > 12 else ''}. Judged by single words, so read them: the comment may be right and the mark slipped a column, or the reverse.")

    def run(self):
        self.each_mark()
        self.duplicates()
        self.totals()
        self.grades()
        self.markers()
        self.spread()
        self.comments()


def weighted_kappa(a, b):
    """Quadratic weighted kappa. None when nobody's marks vary. Also right for half points, because only distances count."""
    n = len(a)
    if not n:
        return None
    observed = sum((x - y) ** 2 for x, y in zip(a, b)) / n
    mean_a, mean_b = sum(a) / n, sum(b) / n
    # The mean squared distance between every mark of one person and every mark of the other.
    chance = sum((x - mean_a) ** 2 for x in a) / n + sum((y - mean_b) ** 2 for y in b) / n + (mean_a - mean_b) ** 2
    return 1 - observed / chance if chance > 1e-12 else None


def t_quantile(df, p=0.975):
    """Student's t quantile (Cornish-Fisher expansion), within about 1 per cent from 4 degrees of freedom."""
    z = statistics.NormalDist().inv_cdf(p)
    return z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2) + (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / (384 * df ** 3)


def letters(index):
    return chr(65 + index) if index < 26 else f"{chr(64 + index // 26)}{chr(65 + index % 26)}"


def show(value):
    return f"{value:g}" if abs(value) < 1e6 else str(value)


def decimals(text):
    match = re.search(r"[.,](\d+)", str(text))
    return len(match.group(1)) if match else 0


def bands_of(text):
    found = {}
    for part in re.split(r"[,;]", text):
        name, _, limit = part.partition("=")
        if number(limit) is None:
            raise argparse.ArgumentTypeError('write it like "A=90,B=80,C=70"')
        found[name.strip()] = number(limit)
    return found


def main():
    parser = argparse.ArgumentParser(description="Checks marks against a rubric and compares markers. Prints row numbers, never names, ids, or comments.")
    parser.add_argument("scores", help="CSV with the marks")
    parser.add_argument("--rubric", help="CSV, Markdown table, or JSON with criterion, max, and where needed min, step, weight")
    parser.add_argument("--bands", type=bands_of, default={}, metavar="LIST", help='lower limit of each grade, for example "A=90,B=80,C=70"')
    parser.add_argument("--percent", action="store_true", help="the bands are percentages of the scale")
    parser.add_argument("--near", type=float, metavar="POINTS", help="how close below a border counts as near (default: 1%% of the scale)")
    parser.add_argument("--apart", type=float, default=20, metavar="PERCENT", help="difference between two markers that needs a third (default: 20)")
    for role in ("id", "grader", "total", "grade", "comment", "criterion", "score"):
        parser.add_argument(f"--{role}", metavar="COLUMN", help=f"name of the {role} column")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("rubric-check", "mark")
    path = Path(args.scores)
    try:
        criteria, bands = read_rubric(Path(args.rubric)) if args.rubric else (None, {})
    except Problem as error:
        report.skip(args.rubric, str(error))
        return report.finish(args)
    try:
        rows, criteria, _ = load(read_table(path), criteria, args, report, path)
        if not criteria:
            raise Problem("no column with marks found: name the criteria in a rubric (--rubric)")
    except Problem as error:
        report.skip(path, str(error))
        return report.finish(args)
    Marks(rows, criteria, args.bands or bands, args, report, path).run()
    report.note("Rows are line numbers of the file. No name, id, or comment is printed.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
