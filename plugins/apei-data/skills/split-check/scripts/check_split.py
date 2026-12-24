#!/usr/bin/env python3
"""Finds leaks between training and test data, in the data files and in the code that makes them.

    check_split.py train.csv valid.csv test.csv --target churned --group customer_id --time signed_up
    check_split.py data.csv --split-column split --target label      one file with a column that names the split
    check_split.py train.py analysis.ipynb                           code: what is fitted before the split
    check_split.py data/                                             folders train/ and test/ with images or sound: the same file in both
    check_split.py                                                   the project: code, and train/test files found by name

Tables: CSV, TSV, and JSONL, also with .gz. They are read row by row. Values are never printed.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = something was not checked,
also when no target column is known; --no-target says that there is none.
"""

import argparse
import ast
import os
import re
import statistics
import sys
import warnings
from collections import Counter
from hashlib import blake2b
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
from leak_source import check_source  # noqa: E402
from notebook_cells import NotebookError, python_of, read_ipynb  # noqa: E402
from split_tables import (MAX_NEAR, MISSING, SAMPLE, Keys, Table, auc, correlation, drift, key, moment, near_duplicates, number, plain, suffix)  # noqa: E402

TABLES = {".csv", ".tsv", ".jsonl", ".ndjson"}
MEDIA = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".ppm", ".pgm", ".heic", ".dcm", ".nii", ".mha", ".npy", ".npz", ".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".mp4", ".avi", ".mov", ".mkv", ".webm", ".pdf", ".pt", ".tfrecord"}
ROLE = (("test", re.compile(r"(?:^|[^a-z])(?:test|testing|holdout|hold_out|oot|eval|evaluation)(?:[^a-z]|$)", re.I)), ("validation", re.compile(r"(?:^|[^a-z])(?:val|valid|validation|dev)(?:[^a-z]|$)", re.I)),
        ("training", re.compile(r"(?:^|[^a-z])(?:train|training)(?:[^a-z]|$)", re.I)))
ROW_ID = re.compile(r"^(?:unnamed: ?\d*|index|idx|id|row_?(?:id|num|number|no)?|record_?id|uuid|guid|key|passengerid|.*[_ ]?(?:uuid|guid)|)$", re.I)
GROUP = re.compile(r"(?:^|_)(?:user|customer|client|patient|subject|person|member|account|household|family|speaker|author|student|session|visit|device|machine|store|shop|seller|merchant|company|document|doc|article|thread|"
                   r"conversation|video|scene|study|site|hospital|sensor|vehicle|driver|participant|respondent|donor|sample|image|img|product|item|listing|property)_?(?:id|no|nr|number|key|uuid|code)$", re.I)
TARGETS = ("target", "label", "labels", "y", "class", "outcome")
TIME = re.compile(r"(?:^|_)(?:date|datetime|time|timestamp|ts|created|day|month|created_at|updated_at)$|_(?:at|on)$", re.I)
TESTS = re.compile(r"(?:^|/)(?:tests?|testing|spec|fixtures?|node_modules)/|(?:^|/)(?:test_[^/]*|conftest)\.py$|_test\.py$")


def role_of(name):
    name = re.sub(r"\.gz$|\.\w+$", "", Path(name).name)
    return next((role for role, pattern in ROLE if pattern.search(name)), "")


def snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace(" ", "_").replace("-", "_").lower()


def share(part, whole):
    value = 100 * part / whole if whole else 0
    return f"{value:.1f}%" if value >= 0.1 or not part else "under 0.1%"


# ---------------------------------------------------------------- the report

NEEDS_TARGET = "target-copy, almost-the-target, filled-for-one-label, id-tells-the-target, label-written-differently, label-drift, label-missing-in-test, label-not-in-training, and same-row-other-label"


class SplitReport(apei_report.Report):
    """Says directly under the summary which checks did not run, because half a check looks like a whole one at the end of a list."""

    def __init__(self, *names):
        super().__init__(*names)
        self.gaps = []

    def gap(self, text):
        if text not in self.gaps:
            self.gaps.append(text)

    def as_text(self, code):
        head, _, rest = super().as_text(code).partition("\n")
        return "\n".join(filter(None, [head, *(apei_report.mask(g) for g in self.gaps), rest]))

    def as_json(self, code):
        self.notes += self.gaps
        return super().as_json(code)


# ---------------------------------------------------------------- one split

class Part:
    """One split: a table, or the rows of a table whose split column has one value."""

    def __init__(self, role, name, table, only=None):
        self.role, self.name, self.table, self.only = role, name, table, only
        self.count, self.sample, self.labels, self.values, self.times = 0, [], Counter(), {}, []

    def rows(self):
        if self.only is None:
            yield from self.table.rows()
            return
        column, wanted = self.only
        for line, row in self.table.rows():
            if row[column].strip().lower() == wanted:
                yield line, row


class Splits:
    def __init__(self, report, parts, args):
        self.report, self.parts, self.args = report, parts, args
        self.train = parts[0]
        self.columns = self.train.table.columns
        self.position = {p.name: {c: n for n, c in enumerate(p.table.columns)} for p in parts}
        self.ignored = {i.strip() for text in args.ignore or () for i in text.split(",")}
        self.target = None if args.no_target else args.target or next((c for c in self.columns if c.lower() in TARGETS), None)

    def add(self, severity, rule, part, message, line=0):
        self.report.add(severity, rule, part.name, line, message)

    def run(self):
        if not self.check_options():
            return
        self.read()
        self.report.checked += len(self.parts)
        for part in self.parts:
            if part.table.ragged:
                self.report.skip(part.name, f"{part.table.ragged} row(s) have more or fewer cells than the header and were left out", incomplete=part.table.ragged > 0.01 * max(part.count, 1))
        self.check_schema()
        self.check_duplicates()
        self.check_groups()
        self.check_time()
        self.check_near()
        if self.target:
            self.check_target()
        elif not self.args.no_target:
            # The checks on rows, groups, and dates are complete without a target. Still not a pass: the leaks that raise a
            # score most sit in the target checks, and a green run would say that they were looked for.
            self.report.gap(f"DID NOT RUN: {NEEDS_TARGET}. No column is named as the target, and none is called {', '.join(TARGETS[:-1])}, or {TARGETS[-1]}. Name it with --target, or say --no-target if these tables have none.")
            self.report.skip(self.train.name, "no target column is known, so nothing was compared with the target (--target NAME, or --no-target)")
        self.unasked()
        self.check_features()

    def unasked(self):
        """What only the user can switch on. The columns that look like groups or dates were tried already, so this is no reason for exit 2."""
        missing = [f"{rule} ({option}{', only guessed from column names' if guessed else ''})" for rule, option, given, guessed in (
            ("shared-group", "--group", self.args.group, any(GROUP.search(snake(c)) for c in self.features)),
            ("future-in-training", "--time", self.args.time, any(TIME.search(snake(c)) and self.mostly_dates(c) for c in self.features))) if not given]
        if missing:
            self.report.gap(f"NOT ASKED FOR: {' and '.join(missing)}. Name the column if one person, thing, or source has several rows, or if the rows have a date.")
        lacking = [p.role for p in self.parts[1:] if self.target and self.target not in self.position[p.name]]
        if lacking:
            self.report.gap(f"NOTHING TO COMPARE: the labels of the {' and '.join(lacking)} data, which has no column `{self.target}`.")

    def check_options(self):
        for name, column in (("--target", self.args.target), ("--time", self.args.time), *(("--group", g) for g in self.args.group or ()), *(("--text", t) for t in self.args.text or ())):
            if column and column not in self.columns:
                self.report.skip(self.train.name, f"{name} {column}: there is no such column")
        return not self.report.incomplete

    def read(self):
        """First pass: counts and a sample of rows spread over the file."""
        for part in self.parts:
            step, target = 1, self.position[part.name].get(self.target)
            for line, row in part.rows():
                part.count += 1
                if target is not None:
                    if len(part.labels) <= 1000 or row[target] in part.labels:
                        part.labels[row[target].strip()] += 1
                if part.count % step == 0:
                    part.sample.append((line, row))
                    if len(part.sample) > SAMPLE:
                        part.sample = part.sample[1::2]
                        step *= 2
        sample = self.train.sample
        self.features = []
        self.row_ids = set()
        for index, column in enumerate(self.columns):
            if column in self.ignored or column == self.target or self.train.only and index == self.train.only[0]:
                continue
            values = [row[index] for _, row in sample]
            if sample and ROW_ID.match(snake(column)) and len(set(values)) >= 0.98 * len(values) and len(values) > 1:
                self.row_ids.add(column)
            else:
                self.features.append(column)

    def cells(self, part, columns):
        positions = [self.position[part.name].get(c) for c in columns]
        return positions if None not in positions else None

    # ---- rows in two splits

    def check_schema(self):
        for part in self.parts[1:]:
            if part.table is self.train.table:
                continue
            here, there = set(self.columns) - {self.target} - self.ignored, set(part.table.columns) - {self.target} - self.ignored
            missing, extra = sorted(here - there), sorted(there - here)
            if missing or extra:
                pieces = [f"without {', '.join(f'`{c}`' for c in missing[:4])}{' and more' if len(missing) > 4 else ''}"] if missing else []
                pieces += [f"with {', '.join(f'`{c}`' for c in extra[:4])}{' and more' if len(extra) > 4 else ''} in addition"] if extra else []
                self.add("MEDIUM", "different-columns", part, f"The {part.role} data comes {' and '.join(pieces)}. A column that exists only in the training data is often known only after the outcome.")

    def check_duplicates(self):
        common = [c for c in self.features if all(c in self.position[p.name] for p in self.parts)]
        if not common or not self.train.count:
            return
        rich, why = self.informative(common)
        seen, where = Keys(), self.cells(self.train, common)
        target = self.position[self.train.name].get(self.target)
        repeats, answers = 0, {}
        for line, row in self.train.rows():
            mark = key([plain(row[i]) for i in where])
            if seen.kept(mark) and mark in seen.lines:
                repeats += 1
            seen.add(mark, line)
            if target is not None and mark in seen.lines:
                answers.setdefault(mark, plain(row[target]))
        own = repeats * seen.part / self.train.count
        previous = [(self.train, seen)]
        for part in self.parts[1:]:
            where, mine = self.cells(part, common), Keys()
            hits, first, other, other_first = {p.name: 0 for p, _ in previous}, {}, 0, None
            label = self.position[part.name].get(self.target)
            for line, row in part.rows():
                mark = key([plain(row[i]) for i in where])
                mine.add(mark, line)
                for earlier, marks in previous:
                    if marks.kept(mark) and mark in marks.lines:
                        hits[earlier.name] += marks.part
                        first.setdefault(earlier.name, (line, marks.lines[mark]))
                        if earlier is self.train and label is not None and mark in answers and answers[mark] != plain(row[label]):
                            other += marks.part
                            other_first = other_first or line
            for earlier, marks in previous:
                count = min(hits[earlier.name], part.count)
                if not count:
                    continue
                about = "about " if marks.part > 1 else ""
                line, source = first[earlier.name]
                text = f"{about}{count:,} of {part.count:,} {part.role} rows ({share(count, part.count)}) also stand in the {earlier.role} data, ignoring case, spaces, and row ids. First: row at line {line} equals line {source} of {earlier.name}."
                if not rich:
                    if count > 0.02 * part.count:
                        self.add("LOW", "same-rows", part, f"{text[0].upper()}{text[1:]} {why}, so many of these can be chance. Check whether they are the same people or things.", line)
                    continue
                big = count >= 0.01 * part.count and count > 1 or count >= 1000
                hint = f" The {earlier.role} data repeats {share(own * earlier.count, earlier.count)} of its own rows, so remove duplicates before you split." if earlier is self.train and own > 0.005 else ""
                self.add("HIGH" if big else "MEDIUM", "same-rows", part, f"{text[0].upper()}{text[1:]} The model has seen them, so the score is too good. Remove duplicates first, then split.{hint}", line)
            if other and rich:
                self.add("MEDIUM" if other >= 0.01 * part.count else "LOW", "same-row-other-label", part, f"{other:,} {'row' if other == 1 else 'rows'} with features from the training data {'has' if other == 1 else 'have'} another `{self.target}` than in the training data. The labels contradict each other, so no model can get both right.", other_first or 0)
            previous.append((part, mine))
        for column in self.row_ids:
            self.shared_row_ids(column)

    def informative(self, columns):
        """Whether two equal rows are the same thing. Text says so at once. Otherwise: how many training rows would equal a given
        row by chance, if the three most telling columns were independent? Five yes/no columns repeat all the time."""
        sample = self.train.sample[:20_000]
        size, meet = len(sample), []
        if size < 20:
            return True, ""
        for index in self.cells(self.train, columns):
            counts = Counter(row[index] for _, row in sample)
            if len(counts) > 0.5 * size and sum(len(v) * n for v, n in counts.items()) / size >= 25:
                return True, ""
            meet.append(sum(n * (n - 1) for n in counts.values()) / (size * (size - 1)))
        chance = self.train.count
        for part in sorted(meet)[:3]:
            chance *= part
        return chance < 0.01, "The columns hold few different values"

    def shared_row_ids(self, column):
        at = self.position[self.train.name][column]
        values = [row[at] for _, row in self.train.sample[:1000]]
        numbers = [number(v) for v in values]
        if None not in numbers and (numbers[0] in (0, 1) or numbers == sorted(numbers)):
            return  # a counter that starts again in every file
        shown = f"`{column}`" if column else "first, unnamed column"
        known = Keys()
        for line, row in self.train.rows():
            known.add(key([plain(row[at])]), line)
        for part in self.parts[1:]:
            here = self.position[part.name].get(column)
            if here is None:
                continue
            count = sum(known.part for _, row in part.rows() if known.kept(k := key([plain(row[here])])) and k in known.lines and plain(row[here]) not in MISSING)
            if count:
                self.add("HIGH" if count >= 0.01 * part.count else "MEDIUM", "same-ids", part, f"{count:,} of {part.count:,} {part.role} rows ({share(count, part.count)}) have a value in the {shown} that also stands in the training data, and that column is different in every training row. They are the same records.")

    # ---- groups and time

    def check_groups(self):
        chosen = [g for text in self.args.group or () for g in [text] if g in self.columns]
        guessed = [] if chosen else [c for c in self.features if GROUP.search(snake(c))][:6]
        for column in chosen or guessed:
            known, at = Keys(), self.position[self.train.name][column]
            for line, row in self.train.rows():
                if plain(row[at]) not in MISSING:
                    known.add(key([plain(row[at])]), line)
            repeated = len(known.lines) * known.part < 0.9 * self.train.count
            for part in self.parts[1:]:
                here = self.position[part.name].get(column)
                if here is None or not (chosen or repeated):
                    continue
                rows, groups, first = 0, set(), 0
                for line, row in part.rows():
                    mark = key([plain(row[here])])
                    if known.kept(mark) and mark in known.lines and plain(row[here]) not in MISSING:
                        rows += known.part
                        groups.add(mark)
                        first = first or line
                if not rows:
                    continue
                rows = min(rows, part.count)
                facts = f"{len(groups) * known.part:,} values of `{column}` are in both the training and the {part.role} data; they make up {share(rows, part.count)} of the {part.role} rows."
                if chosen:
                    self.add("HIGH", "shared-group", part, f"{facts} The model can recognize the {column} instead of learning the rule. Split by group (`GroupShuffleSplit`, `GroupKFold`, or `StratifiedGroupKFold`).", first)
                elif len(known.lines) * known.part > 50:
                    self.add("MEDIUM", "maybe-shared-group", part, f"{facts} If the model has to work for new ones, split by group. If it always meets known ones, say so in the report and use `--ignore {column}`.", first)

    def check_time(self):
        column = self.args.time
        guessed = None
        if not column:
            guessed = next((c for c in self.features if TIME.search(snake(c)) and self.mostly_dates(c)), None)
        if not (column or guessed):
            return
        ranges = []
        for part in self.parts:
            at = self.position[part.name].get(column or guessed)
            if at is None:
                return
            low = high = None
            read = bad = 0
            for _, row in part.rows():
                when = moment(row[at], self.args.time_format)
                if when is None:
                    bad += plain(row[at]) not in MISSING
                    continue
                read += 1
                low, high = when if low is None else min(low, when), when if high is None else max(high, when)
            if bad > 0.01 * max(read, 1) or not read:
                if column:
                    self.report.skip(part.name, f"--time {column}: {bad:,} values are not dates that can be read without doubt; give --time-format, for example %d.%m.%Y")
                return
            ranges.append((part, at, low, high))
        train, at, low, high = ranges[0]
        for part, here, start, end in ranges[1:]:
            if start > high:
                continue
            late = sum(1 for _, row in train.rows() if (when := moment(row[at], self.args.time_format)) is not None and when > start)
            if not late:
                continue
            facts = f"{share(late, train.count)} of the training rows are later than the first {part.role} row (`{column or guessed}`)"
            if column:
                self.add("HIGH", "future-in-training", part, f"{facts}, so the model learns from the time that it has to predict. Cut by date: everything before the cut trains, everything after it tests.")
            elif self.args.time is None:
                self.add("LOW", "maybe-future-in-training", part, f"{facts}. That is right for a random split. If the model will predict the future, split by date and run again with `--time {guessed}`.")

    def mostly_dates(self, column):
        at = self.position[self.train.name][column]
        values = [row[at] for _, row in self.train.sample[:300] if row[at].strip()]
        return len(values) > 10 and sum(moment(v) is not None and not re.fullmatch(r"\d{1,8}", v.strip()) for v in values) > 0.95 * len(values)

    # ---- text

    def text_columns(self):
        if self.args.text:
            return [t for t in self.args.text if t in self.columns]
        sample, result = self.train.sample[:2000], []
        for column in self.features:
            values = [row[self.position[self.train.name][column]] for _, row in sample]
            words = [v.count(" ") + 1 for v in values if v.strip()]
            if words and statistics.mean(words) >= 6 and len(set(values)) > 0.5 * len(values):
                result.append(column)
        return result[:3]

    def check_near(self):
        if self.args.no_near:
            return
        for column in self.text_columns():
            at = self.position[self.train.name][column]
            for part in self.parts[1:]:
                here = self.position[part.name].get(column)
                if here is None:
                    continue
                step = part.count // MAX_NEAR + 1
                texts = {line: row[here][:20_000] for n, (line, row) in enumerate(part.rows()) if n % step == 0 and len(row[here]) >= 30}
                if not texts:
                    continue
                found = near_duplicates(texts, ((line, row[at][:20_000]) for line, row in self.train.rows() if len(row[at]) >= 30))
                if found:
                    line, (source, alike) = min(found.items(), key=lambda f: (-f[1][1], f[0]))
                    self.add("MEDIUM" if len(found) >= 0.01 * len(texts) else "LOW", "near-duplicates", part, f"{'About ' if step > 1 else ''}{len(found) * step:,} of {part.count:,} {part.role} texts in `{column}` ({share(len(found), len(texts))}) are at least 80% the same as a training text, and not identical. "
                             f"Closest pair: line {line} and line {source} of {self.train.name} ({alike:.0%}). Read a few pairs. If they are the same item, put each cluster of near duplicates into one split.", line)

    # ---- the target

    def check_target(self):
        counted = [p for p in self.parts if sum(v for k, v in p.labels.items() if k.lower() not in MISSING)]
        if self.train not in counted:
            return
        classes = {k for k in self.train.labels if k.lower() not in MISSING}
        numeric = len(classes) > 20 and all(number(c) is not None for c in list(classes)[:500])
        for part in counted[1:]:
            if numeric or len(classes) > min(1000, 0.2 * self.train.count):
                continue
            new = [k for k in part.labels if k.lower() not in MISSING and k not in classes]
            letters = lambda text: re.sub(r"[\W_]+", "", text).casefold()
            if new and {letters(k) for k in new} <= {letters(k) for k in classes} - {""}:
                self.add("HIGH", "label-written-differently", part, f"{len(new)} value(s) of `{self.target}` ({sum(part.labels[k] for k in new):,} rows) are labels of the training data in another spelling: a dot, a space, or upper case. Every prediction for them counts as wrong. Clean the labels in both files.")
                continue
            if new:
                rows = sum(part.labels[k] for k in new)
                self.add("MEDIUM" if rows >= 0.01 * part.count else "LOW", "label-not-in-training", part, f"{len(new)} value(s) of `{self.target}` ({rows:,} row(s)) do not occur in the training data, so the model cannot get them right.")
            lost = [k for k in classes if k not in part.labels and self.train.labels[k] >= 0.01 * self.train.count]
            if lost and part.count >= 100:
                self.add("MEDIUM", "label-missing-in-test", part, f"{len(lost)} of {len(classes)} values of `{self.target}` do not occur in the {part.role} data, so nothing is measured for them. Use a stratified split.")
            distance, chance = drift(self.train.labels, part.labels)
            if distance > 0.05 and chance < 0.001 and part.count >= 100 and not new:
                self.add("MEDIUM" if distance > 0.1 else "LOW", "label-drift", part, f"The shares of `{self.target}` differ from the training data by {distance:.0%} (total variation, p < 0.001). Either the split is not random, or one of the files was resampled. "
                         "A test set has to look like the real world, not like a balanced training set.")
        self.check_copies(numeric, classes)

    def check_copies(self, numeric, classes):
        at = self.position[self.train.name][self.target]
        sample = [row for _, row in self.train.sample if row[at].strip().lower() not in MISSING]
        if len(sample) < 50 and len(classes) > 1:
            self.report.gap(f"DID NOT RUN: target-copy, almost-the-target, and filled-for-one-label. {len(sample)} training rows with a label are too few to tell a copy of the target from chance; 50 are needed.")
            self.report.skip(self.train.name, "too few rows with a label to look for features that copy the target")
        if len(sample) < 50 or len(classes) < 2 or not numeric and len(classes) > 0.2 * len(sample):
            return
        labels = [row[at].strip() for row in sample]
        ys = [number(v) for v in labels] if numeric else None
        common = Counter(labels).most_common(1)[0][1] / len(labels)
        self.close, copies = [], []
        for column in self.features:
            index = self.position[self.train.name][column]
            values = [row[index].strip() for row in sample]
            if numeric:
                if None not in ys:
                    self.numeric_copy(column, values, ys)
                continue
            groups = {}
            for value, label in zip(values, labels):
                groups.setdefault(value, Counter())[label] += 1
            if values == labels or len(groups) == len(set(labels)) and all(len(c) == 1 for c in groups.values()) and len({next(iter(c)) for c in groups.values()}) == len(groups):
                copies.append(column)
                continue
            missing = [v.lower() in MISSING for v in values]
            if 0.02 < sum(missing) / len(missing) < 0.98:
                filled = Counter(label for label, gap in zip(labels, missing) if not gap)
                empty = Counter(label for label, gap in zip(labels, missing) if gap)
                top, count = filled.most_common(1)[0]
                if count / sum(filled.values()) >= 0.97 and count >= 0.4 * Counter(labels)[top] and Counter(labels)[top] / len(labels) < 0.8 and sum(empty.values()):
                    self.add("MEDIUM", "filled-for-one-label", self.train, f"`{column}` is filled almost only when `{self.target}` has one certain value ({count / sum(filled.values()):.1%} of the filled rows). Whether it is empty gives the answer away. It was probably recorded after the outcome.")
                    continue
            pure = sum(c.most_common(1)[0][1] for c in groups.values()) / len(labels)
            if len(groups) <= len(labels) / 5 and pure >= 0.99 and common < 0.9 and (1 - pure) < 0.1 * (1 - common):
                self.close.append(f"`{column}` alone gives the right `{self.target}` in {pure:.1%} of the rows")
                continue
            if len(set(labels)) == 2:
                parsed = [number(v) for v in values]
                known = [(n, label) for n, label in zip(parsed, labels) if n is not None]
                if len(known) > 0.5 * len(values) and len({n for n, _ in known}) > 10:
                    first = labels[0]
                    split = [n for n, label in known if label == first], [n for n, label in known if label != first]
                    if all(len(s) >= 20 for s in split):
                        area = auc(*split)
                        if max(area, 1 - area) >= 0.99:
                            self.close.append(f"`{column}` alone separates the two labels almost perfectly (AUC {max(area, 1 - area):.3f})")
        if copies:
            names = ", ".join(f"`{c}`" for c in copies[:5]) + (" and more" if len(copies) > 5 else "")
            self.add("HIGH", "target-copy", self.train, f"{names} {'is' if len(copies) == 1 else 'are'} `{self.target}` under another name: every value belongs to exactly one label. Remove {'it' if len(copies) == 1 else 'them'} from the features.")
        if len(self.close) > 5:
            self.add("MEDIUM", "almost-the-target", self.train, f"{self.close[0]}, and {len(self.close) - 1} more columns do the same. They look like repeated measurements of one thing. Ask which of them are known at the moment of the prediction.")
        else:
            for text in self.close:
                self.add("MEDIUM", "almost-the-target", self.train, f"{text}. Ask when this value is known: if it is written down after the outcome or computed from it, it is a leak.")
        for column in self.row_ids:
            values = [number(row[self.position[self.train.name][column]]) for row in sample]
            if len(set(labels)) == 2 and None not in values and len(values) >= 500:
                split = [n for n, label in zip(values, labels) if label == labels[0]], [n for n, label in zip(values, labels) if label != labels[0]]
                if all(len(s) >= 50 for s in split) and max(area := auc(*split), 1 - area) >= 0.65:
                    self.add("MEDIUM", "id-tells-the-target", self.train, f"The row id in {f'`{column}`' if column else 'the first, unnamed column'} predicts `{self.target}` (AUC {max(area, 1 - area):.2f}): the rows were collected or sorted by outcome. Drop the id, shuffle, and look for other columns that follow the order.")

    def numeric_copy(self, column, values, ys):
        pairs = [(n, y) for v, y in zip(values, ys) if (n := number(v)) is not None]
        if len(pairs) < 50 or len({n for n, _ in pairs}) < 10:
            return
        r = abs(correlation([p[0] for p in pairs], [p[1] for p in pairs]))
        if r >= 0.999999:
            self.add("HIGH", "target-copy", self.train, f"`{column}` is `{self.target}` in another unit or under another name (correlation {r:.6f}). Remove it from the features.")
        elif r >= 0.99:
            self.close.append(f"`{column}` follows `{self.target}` almost exactly (correlation {r:.4f})")

    # ---- features

    def check_features(self):
        for column in sorted(self.row_ids):
            self.add("LOW", "row-id-as-feature", self.train, f"{f'`{column}`' if column else 'The first, unnamed column'} is different in every row, so a model can only learn the order of the file from it. Leave it out of the features.")
        new_values = []
        for part in self.parts[1:]:
            if len(part.sample) < 100 or len(self.train.sample) < 100:
                continue
            for column in self.features:
                a, b = self.position[self.train.name][column], self.position[part.name].get(column)
                if b is None or TIME.search(snake(column)) or self.mostly_dates(column):
                    continue
                one, two = Counter(plain(row[a]) for _, row in self.train.sample), Counter(plain(row[b]) for _, row in part.sample)
                if sum(n for v, n in two.items() if number(v) is not None) > 0.5 * len(part.sample):
                    continue
                if len(one) <= 200 and len(one) < 0.2 * len(self.train.sample) and len(self.train.sample) == self.train.count:
                    unseen = sum(n for v, n in two.items() if v not in one)
                    if unseen > 0.02 * len(part.sample) and unseen >= 5:
                        new_values.append((part, column, unseen / len(part.sample)))
        for part, column, part_share in new_values[:5]:
            self.add("LOW", "values-not-in-training", part, f"{part_share:.1%} of the {part.role} rows have a `{column}` that the training data never shows. Say what the model should do with it, for example `handle_unknown=\"ignore\"`.")


# ---------------------------------------------------------------- input

def tables(report, chosen, args):
    """Checks one set of files that belong together."""
    try:
        opened = [(name, Table(path)) for name, path in chosen]
        if not all(table.header for _, table in opened):
            report.note("The first line holds data, not names, so the columns are called column1, column2, and so on.")
    except (OSError, ValueError, EOFError) as error:
        report.skip(chosen[0][0] if len(chosen) == 1 else ", ".join(n for n, _ in chosen), f"cannot be read as a table: {error}")
        return
    if args.split_column:
        name, table = opened[0]
        if args.split_column not in table.columns:
            report.skip(name, f"--split-column {args.split_column}: there is no such column")
            return
        at = table.columns.index(args.split_column)
        values = Counter(row[at].strip().lower() for _, row in table.rows())
        named = [(role_of(v) or v, v) for v in values if v]
        if len(named) < 2 or len(named) > 6:
            report.skip(name, f"`{args.split_column}` has {len(named)} different values; 2 to 6 were expected")
            return
        parts = [Part(role, f"{name} ({value})", table, (at, value)) for role, value in named]
    else:
        parts = [Part(role_of(name), name, table) for name, table in opened]
    if len(parts) < 2:
        report.skip(parts[0].name, "one table alone cannot be compared; give the test file too, or --split-column")
        return
    if not any(p.role == "training" for p in parts):
        parts[0].role = "training"
    for number_, part in enumerate(parts):
        part.role = part.role or ("test" if number_ == len(parts) - 1 else "validation")
    parts.sort(key=lambda p: ("training", "validation", "test").index(p.role) if p.role in ("training", "validation", "test") else 1)
    try:
        Splits(report, parts, args).run()
    except (ValueError, EOFError, OSError) as error:
        report.skip(parts[0].name, f"cannot be read to the end: {error}")


def sets_by_name(names):
    """Groups files in one folder that differ only in the word for the split: data/train.csv with data/test.csv."""
    groups = {}
    for name in names:
        role = role_of(name)
        if suffix(name) in TABLES and role:
            stem = re.sub("|".join(p.pattern for _, p in ROLE), "*", Path(name).name.lower(), count=1)
            groups.setdefault((str(Path(name).parent), stem), {})[name] = role
    return [list(files) for files in groups.values() if len(files) > 1 and "training" in files.values() and len(set(files.values())) == len(files)]


def all_files(folder):
    """Every file, also what git ignores, because data usually is."""
    for place, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in apei_report.SKIP_DIRS and not d.startswith("."))
        for name in sorted(files):
            yield (Path(place) / name).relative_to(folder).as_posix()


def folder_sets(names):
    """[{role: (folder, files)}] for folders that lie side by side, such as data/train and data/test."""
    groups = {}
    for name in names:
        if suffix(name) not in MEDIA:
            continue
        parts = PurePosixPath(name).parts[:-1]
        at = next((n for n, part in enumerate(parts) if role_of(part + ".")), None)
        if at is None:
            continue
        role, stem = role_of(parts[at] + "."), re.sub("|".join(p.pattern for _, p in ROLE), "*", parts[at].lower(), count=1)
        groups.setdefault(("/".join(parts[:at]), stem), {}).setdefault(role, ("/".join(parts[:at + 1]), []))[1].append(name)
    return [roles for roles in groups.values() if len(roles) > 1]


def digest(path, limit=None):
    mark = blake2b(digest_size=16)
    with open(path, "rb") as file:
        if limit:
            mark.update(file.read(limit))
        else:
            while chunk := file.read(1 << 20):
                mark.update(chunk)
    return mark.digest()


def same_files(report, root, roles):
    """The same picture or recording in two splits, byte for byte. Only files of one size are read."""
    order = [r for r in ("training", "validation", "test") if r in roles]
    sizes = {}
    for role in order:
        for name in roles[role][1]:
            try:
                size = os.path.getsize(root / name)
            except OSError:
                continue
            if size:
                sizes.setdefault(size, []).append((role, name))
    found = {}
    for size, files in sizes.items():
        if len({role for role, _ in files}) < 2:
            continue
        for limit in (65536, None) if size > 65536 else (None,):
            marks = {}
            for role, name in files:
                try:
                    marks.setdefault(digest(root / name, limit), []).append((role, name))
                except OSError as error:
                    report.skip(name, f"cannot be read: {error.strerror}")
            files = [entry for group in marks.values() if len({role for role, _ in group}) > 1 for entry in group]
        for group in marks.values():
            first = {}
            for role, name in group:
                first.setdefault(role, []).append(name)
            for n, one in enumerate(order):
                for two in order[n + 1:]:
                    if one in first and two in first:
                        entry = found.setdefault((one, two), [0, first[one][0], first[two][0]])
                        entry[0] += len(first[two])
    for (one, two), (number, left, right) in found.items():
        total = len(roles[two][1])
        report.add("HIGH" if number >= 0.01 * total else "MEDIUM", "same-files", right, 0, f"{number:,} of {total:,} files ({share(number, total)}) in `{roles[two][0]}` are also in `{roles[one][0]}`, byte for byte, for example {left}. The model has seen them, so the {two} score is too good. Keep each file, and all files of one person or recording, in one split.")
    report.checked += len(order)


def code(report, shown, path, added):
    text = apei_report.read_text(path, 300_000_000)
    if text is None:
        report.skip(shown, "not readable as text")
        return False
    lines, cells = text.split("\n"), []
    if shown.endswith(".ipynb"):
        try:
            book = read_ipynb(text)
        except (ValueError, NotebookError) as error:
            report.skip(shown, f"not a readable notebook: {error}")
            return False
        body = []
        for cell in book.code() if book.language == "python" else ():
            found = python_of(cell.source)
            for node in ast.walk(found.tree) if found.tree else ():
                if hasattr(node, "lineno"):
                    node.lineno = cell.at(node.lineno)
            body += found.tree.body if found.tree else []
            cells.append(cell)
        tree = ast.Module(body, [])
    else:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
            report.skip(shown, f"not valid Python: {getattr(error, 'msg', error)}", incomplete=False)
            return False

    def add(severity, rule, line, message):
        if added is not None and line not in added:
            return
        cell = next((c for c in cells if c.line <= line <= c.end), None)
        report.add(severity, rule, shown, line, f"Cell {cell.number}: {message}" if cell else message, allow_in=lines)
    try:
        return check_source(tree, add)
    except RecursionError:
        report.skip(shown, "nested too deeply")
        return False


def main():
    parser = argparse.ArgumentParser(description="Finds leaks between training and test data: rows, people, or time periods in both; features that copy the target; and code that fits something before the split or on the test set.")
    parser.add_argument("path", nargs="*", default=["."], help="train and test files (CSV, TSV, JSONL, .gz), Python files, notebooks, or a folder (default: .)")
    parser.add_argument("--target", help="column that the model predicts")
    parser.add_argument("--no-target", action="store_true", help="these tables have no column to predict: a run without the target checks may pass")
    parser.add_argument("--group", action="append", help="column whose values must not be in two splits, such as patient_id; can be repeated")
    parser.add_argument("--time", help="date column; the training rows must be earlier than the test rows")
    parser.add_argument("--time-format", help="strptime format for --time, for example %%d.%%m.%%Y")
    parser.add_argument("--text", action="append", help="text column to search for near duplicates (default: found by its content)")
    parser.add_argument("--ignore", action="append", help="columns to leave out, separated by commas")
    parser.add_argument("--split-column", help="one file: the column that says train, validation, or test")
    parser.add_argument("--no-near", action="store_true", help="skip the search for near duplicates")
    parser.add_argument("--base", help="only report code findings on lines added since this branch or commit, and only data files that changed")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if args.target and args.no_target:
        parser.error("--target and --no-target contradict each other")
    report = SplitReport("split-check", "input")
    given, folders = [], []
    for path in args.path:
        if Path(path).is_dir():
            folders.append(path)
        elif Path(path).is_file():
            given.append(path)
        else:
            report.skip(path, "no such file or folder")
    data = [p for p in given if suffix(p) in TABLES]
    scripts = [p for p in given if p.endswith((".py", ".ipynb"))]
    for path in given:
        if path not in data and path not in scripts:
            report.skip(path, "not a CSV, TSV, JSONL, Python, or notebook file")
    if data:
        tables(report, [(p, p) for p in data], args)
    for path in scripts:
        added = None
        if args.base:
            found = apei_report.added_lines(Path(path).parent, args.base)
            if found is None:
                report.skip(path, f"git cannot compare with {args.base}")
                continue
            added = found.get(Path(path).name, {})
        code(report, path, path, added)
        report.checked += path not in {s["path"] for s in report.skipped}
    if len(folders) > 1 and not args.base:  # train/ test/
        parts = {role_of(Path(f).name + "."): f for f in folders if role_of(Path(f).name + ".")}
        if len(parts) > 1:
            same_files(report, Path(), {role: (f, [(Path(f) / n).as_posix() for n in all_files(f) if suffix(n) in MEDIA]) for role, f in parts.items()})
    for folder in folders:
        changed = apei_report.added_lines(folder, args.base) if args.base else None
        if args.base and changed is None:
            report.skip(folder, f"git cannot compare with {args.base}")
            continue
        names = [n for n in apei_report.walk(folder, args.exclude) if changed is None or n in changed or suffix(n) in TABLES]
        if changed is None:
            files = [n for n in all_files(folder) if not (args.exclude and re.search(args.exclude, n))]
            for roles in folder_sets(files):
                same_files(report, Path(folder), roles)
            known = set(names)
            hidden = [n for n in files if suffix(n) in TABLES and n not in known]
            if folder != ".":  # a folder that was named is meant, also when git ignores it
                names += hidden
            elif ignored := sets_by_name(hidden):
                report.note(f"git ignores {', '.join(ignored[0][:3])}, so {'this set was' if len(ignored) == 1 else f'this and {len(ignored) - 1} other sets were'} not compared. Name the files to check them.")
        for name in names:
            if name.endswith((".py", ".ipynb")) and not TESTS.search(name):
                found = code(report, name, Path(folder) / name, changed.get(name, {}) if changed is not None else None)
                report.checked += bool(found)
        for files in sets_by_name(names):
            if changed is None or any(f in changed for f in files):
                tables(report, [(f, Path(folder) / f) for f in files], args)
        if not args.base and not report.checked and not report.skipped:
            report.note("Nothing to check: no code that trains a model, and no train and test files or folders that belong together by name. Name the files.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
