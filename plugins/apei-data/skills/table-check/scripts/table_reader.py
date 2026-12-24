"""Opens CSV, TSV, and JSONL files as they are found in real life: any delimiter, any encoding, broken rows.

Standard library only, Python 3.10 or newer.
"""

import codecs
import csv
import gzip
import io
import json
from collections import Counter
from pathlib import Path

DELIMITERS = ",;\t|"


class TableError(ValueError):
    pass


def suffix(path):
    name = str(path).lower()
    return Path(name[:-3] if name.endswith(".gz") else name).suffix


class Table:
    """columns, delimiter, encoding, and rows(). `bad_byte` is the line of the first byte that is not UTF-8."""

    def __init__(self, path, delimiter=None, encoding=None):
        self.path, self.json = path, suffix(path) in (".jsonl", ".ndjson")
        self.bad_byte, self.skip, self.guessed = 0, 0, False
        self.encoding = encoding or self.find_encoding()
        self.delimiter = delimiter or ("" if self.json else self.find_delimiter())
        self.header = True
        self.broken = []  # (line, message) for JSON lines that cannot be read
        self.columns = self.read_columns()

    def open_raw(self):
        return gzip.open(self.path, "rb") if str(self.path).endswith(".gz") else open(self.path, "rb")

    def open(self):
        return io.TextIOWrapper(self.open_raw(), encoding=self.encoding, errors="replace", newline="")

    def find_encoding(self):
        with self.open_raw() as file:
            head = file.read(4096)
            if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
                return "utf-16"
            if b"\0" in head:
                raise TableError("a binary file, or UTF-16 without a byte order mark")
            if not head.strip():
                raise TableError("the file is empty")
            file.seek(0)
            decoder, line, marks = codecs.getincrementaldecoder("utf-8")(), 1, Counter()
            while chunk := file.read(1 << 20):
                try:
                    decoder.decode(chunk)
                    line += chunk.count(b"\n")
                except UnicodeDecodeError as error:
                    self.bad_byte = line + chunk[:max(0, error.start)].count(b"\n")
                    marks.update(b for b in chunk if b >= 0x80)
                    break
        if not self.bad_byte:
            return "utf-8-sig"
        self.guessed = True
        turkish = sum(marks[b] for b in (0xD0, 0xDD, 0xDE, 0xF0, 0xFD, 0xFE))
        return "cp1254" if turkish > 0.15 * sum(marks.values()) else "cp1252"

    def find_delimiter(self):
        if suffix(self.path) == ".tsv":
            return "\t"
        with self.open() as file:
            lines = [line for _, line in zip(range(200), file)]
        if lines and lines[0].lower().startswith("sep=") and len(lines[0].strip()) == 5:
            self.skip = 1  # a hint for Excel
            return lines[0].strip()[4]
        best, score = ",", 0
        for delimiter in DELIMITERS:
            try:
                widths = Counter(len(row) for row in csv.reader(lines, delimiter=delimiter) if row)
            except csv.Error:
                continue
            if not widths:
                continue
            width, count = widths.most_common(1)[0]
            value = (count / sum(widths.values()), width) if width > 1 else (0, 0)
            if value[0] > 0.5 and value[1] * value[0] > score:
                best, score = delimiter, value[1] * value[0]
        return best

    def read_columns(self):
        if self.json:
            names = {}
            for number, (_, row) in enumerate(self.objects()):
                names.update(dict.fromkeys(row))
                if number >= 2000:
                    break
            self.broken = []
            return list(names)
        with self.open() as file:
            for _ in range(self.skip):
                file.readline()
            return next((row for row in csv.reader(file, delimiter=self.delimiter) if row), [])

    def objects(self):
        with self.open() as file:
            for number, line in enumerate(file, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    self.broken.append((number, "not valid JSON"))
                    continue
                if isinstance(row, dict):
                    yield number, row
                else:
                    self.broken.append((number, "not a JSON object"))

    def rows(self):
        """(line where the row starts, cells). A row may have another width than the header; the caller decides."""
        if self.json:
            for number, row in self.objects():
                yield number, [text_of(row.get(c)) for c in self.columns] + [""] * bool(set(row) - set(self.columns))
            return
        with self.open() as file:
            for _ in range(self.skip):
                file.readline()
            reader = csv.reader(file, delimiter=self.delimiter)
            first, before = self.header, self.skip
            try:
                for row in reader:
                    start, before = before + 1, reader.line_num + self.skip
                    if first and row:
                        first = False
                    elif row:
                        yield start, row
            except csv.Error as error:
                raise TableError(f"line {before + 1}: {error}") from error


def text_of(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)
