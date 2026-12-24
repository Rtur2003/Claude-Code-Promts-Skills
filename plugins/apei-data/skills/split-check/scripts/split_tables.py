"""Reads training, validation, and test tables row by row and compares them. Memory stays bounded: row hashes are
sampled by their value, so the same row is kept or dropped in every file.

Standard library only, Python 3.10 or newer.
"""

import csv
import gzip
import io
import json
import math
import re
import statistics
import unicodedata
import zlib
from datetime import datetime, timezone
from hashlib import blake2b
from pathlib import Path

MAX_KEYS = 1_500_000  # hashes held at once
SAMPLE = 100_000      # rows held for the checks that need values
MAX_NEAR = 100_000    # test texts compared with every training text
BANDS, WIDTH = 5, 3
MISSING = {"", "na", "n/a", "nan", "null", "none", "?", "-"}


class TableError(ValueError):
    pass


def open_text(path):
    raw = gzip.open(path, "rb") if str(path).endswith(".gz") else open(path, "rb")
    head = raw.read(4)
    raw.seek(0)
    encoding = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    if encoding != "utf-16" and b"\0" in head:
        raise TableError("a binary file")
    return io.TextIOWrapper(raw, encoding=encoding, errors="replace", newline="")


def suffix(path):
    name = str(path).lower()
    return Path(name[:-3] if name.endswith(".gz") else name).suffix


class Table:
    """columns: the header, or column1, column2, ... when the first line holds data. rows(): (line number, list of strings) for every row."""

    def __init__(self, path, limit=10_000):
        self.path, self.kind = path, "json" if suffix(path) in (".jsonl", ".ndjson") else "csv"
        self.delimiter, self.columns, self.ragged, self.header = ",", [], 0, True
        csv.field_size_limit(2 ** 31 - 1)
        with open_text(path) as file:
            if self.kind == "json":
                seen = {}
                for _, line in zip(range(limit), file):
                    if line.strip():
                        row = json.loads(line)
                        if not isinstance(row, dict):
                            raise TableError("a line is not a JSON object")
                        seen.update(dict.fromkeys(row))
                self.columns = list(seen)
            else:
                first = file.readline()
                counts = {d: first.count(d) for d in ",\t;|"}
                self.delimiter = max(counts, key=counts.get) if any(counts.values()) else ","
                if suffix(path) == ".tsv":
                    self.delimiter = "\t"
                file.seek(0)
                self.columns = [c.strip() for c in next(csv.reader(file, delimiter=self.delimiter), [])]
                if sum(number(c) is not None for c in self.columns) > 0.3 * len(self.columns) and not all(re.fullmatch(r"\d{1,4}|", c) for c in self.columns):
                    self.header, self.columns = False, [f"column{n}" for n in range(1, len(self.columns) + 1)]
        if not self.columns:
            raise TableError("no columns")
        if len(set(self.columns)) != len(self.columns):
            raise TableError("two columns have the same name")

    def rows(self):
        width = len(self.columns)
        with open_text(self.path) as file:
            if self.kind == "json":
                for number, line in enumerate(file, 1):
                    if line.strip():
                        row = json.loads(line)
                        if isinstance(row, dict):
                            yield number, [text_of(row.get(c)) for c in self.columns]
            else:
                reader = csv.reader(file, delimiter=self.delimiter)
                if self.header:
                    next(reader, None)
                for row in reader:
                    if len(row) == width:
                        yield reader.line_num, row
                    elif row:
                        self.ragged += 1


def text_of(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def plain(value):
    """The same content written in another way counts as the same: case, spaces, Unicode forms, 1.0 and 1."""
    value = value.strip()
    if value.isascii():
        if value[-2:] == ".0" and value[:-2].lstrip("-").isdigit():
            value = value[:-2]
        value = value.lower()
    else:
        value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(value.split()) if " " in value or "\n" in value or "\t" in value else value


def key(values):
    return int.from_bytes(blake2b("\x1f".join(values).encode("utf-8", "replace"), digest_size=8).digest(), "big")


class Keys:
    """A map from hash to the first line. When it is full, it keeps every second hash, then every fourth, and so on."""

    def __init__(self, limit=MAX_KEYS):
        self.lines, self.limit, self.part = {}, limit, 1

    def kept(self, value):
        return value % self.part == 0

    def add(self, value, line):
        if value % self.part == 0:
            self.lines.setdefault(value, line)
            if len(self.lines) > self.limit:
                self.part *= 2
                self.lines = {k: v for k, v in self.lines.items() if k % self.part == 0}


# ---------------------------------------------------------------- numbers and dates

_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?\Z")


def number(value):
    value = value.strip()
    return float(value) if _NUMBER.match(value) else None


_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d", "%Y-%m", "%Y")


def moment(value, form=None):
    """Seconds since 1970, or None. A date such as 03/04/2025 needs `form`, because nobody can tell day from month."""
    value = value.strip()
    if not value:
        return None
    if form:
        try:
            return datetime.strptime(value, form).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return None
    if re.fullmatch(r"\d{10}(?:\.\d+)?|\d{13}", value):
        return float(value) / (1000 if len(value) == 13 else 1)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00") if value.endswith("Z") else value)
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        pass
    for candidate in _FORMATS:
        try:
            return datetime.strptime(value, candidate).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- near duplicates

_WORDS = re.compile(r"\w+")


def shingles(text):
    """Hashes of three-word runs, or of five-letter runs for a short text."""
    words = _WORDS.findall(text.casefold())
    if len(words) >= 12:
        return {zlib.crc32(" ".join(words[n:n + 3]).encode("utf-8", "replace")) for n in range(len(words) - 2)}
    joined = " ".join(words)
    return {zlib.crc32(joined[n:n + 5].encode("utf-8", "replace")) for n in range(max(1, len(joined) - 4))}


def bands(marks):
    """Five keys from one MinHash with 15 bins. Two texts that share 80% of their shingles have a common key in about 97 of 100 cases."""
    bins = [None] * (BANDS * WIDTH)
    size = len(bins)
    for mark in marks:
        mark = (mark * 2654435761 ^ mark >> 13) & 0xffffffff
        index, rest = mark % size, mark // size
        if bins[index] is None or rest < bins[index]:
            bins[index] = rest
    filled = [n for n in range(size) if bins[n] is not None]
    if len(filled) < size:  # an empty bin borrows from the next full one
        for n in range(size):
            if bins[n] is None:
                source = next((f for f in filled if f > n), filled[0])
                bins[n] = bins[source] + (n - source) % size * 7919 + 1
    return [(b, *bins[b * WIDTH:(b + 1) * WIDTH]) for b in range(BANDS)]


def near_duplicates(test_texts, train_rows, wanted=0.8):
    """test_texts: {line: text}. train_rows: iterable of (line, text). Returns {test line: (training line, similarity)} for pairs that are similar and not equal."""
    index, marks = {}, {}
    for line, text in test_texts.items():
        marks[line] = shingles(text)
        for band in bands(marks[line]):
            index.setdefault(band, []).append(line)
    index = {band: lines for band, lines in index.items() if len(lines) <= 50}  # a phrase that fills the whole file proves nothing
    found = {}
    for train_line, text in train_rows:
        mine = shingles(text)
        for candidate in {line for band in bands(mine) for line in index.get(band, ())}:
            if candidate in found:
                continue
            other = marks[candidate]
            alike = len(mine & other) / len(mine | other)
            if wanted <= alike and plain(text) != plain(test_texts[candidate]):
                found[candidate] = (train_line, alike)
    return found


# ---------------------------------------------------------------- statistics

def chi_square_p(statistic, freedom):
    """Upper tail by Wilson and Hilferty. Good to about two digits, which is enough next to an effect size."""
    if freedom < 1 or statistic <= 0:
        return 1.0
    z = ((statistic / freedom) ** (1 / 3) - (1 - 2 / (9 * freedom))) / math.sqrt(2 / (9 * freedom))
    return 1 - statistics.NormalDist().cdf(z)


def drift(one, two):
    """Total variation distance of two {value: count} and the p-value of a chi-square test."""
    a, b = sum(one.values()), sum(two.values())
    if not a or not b:
        return 0.0, 1.0
    values = set(one) | set(two)
    distance = sum(abs(one.get(v, 0) / a - two.get(v, 0) / b) for v in values) / 2
    statistic = 0.0
    for v in values:
        total = one.get(v, 0) + two.get(v, 0)
        for count, size in ((one.get(v, 0), a), (two.get(v, 0), b)):
            expected = total * size / (a + b)
            statistic += (count - expected) ** 2 / expected
    return distance, chi_square_p(statistic, len(values) - 1)


def auc(positive, negative):
    """The chance that a positive row has the higher value; ties count half."""
    merged = sorted([(v, 1) for v in positive] + [(v, 0) for v in negative])
    rank, total, index = 1, 0.0, 0
    while index < len(merged):
        end = index
        while end < len(merged) and merged[end][0] == merged[index][0]:
            end += 1
        total += (rank + (end - index - 1) / 2) * sum(m[1] for m in merged[index:end])
        rank, index = rank + end - index, end
    n, m = len(positive), len(negative)
    return (total - n * (n + 1) / 2) / (n * m)


def correlation(xs, ys):
    try:
        return statistics.correlation(xs, ys)
    except statistics.StatisticsError:
        return 0.0
