"""Reads the prose of a document as blocks with line numbers.

    document = read("draft.docx")
    for block in document.blocks: block.kind, block.text, block.line, block.level

Kinds: text, heading, item, row (cells joined with " | "), quote, code, cue.
Formats: Markdown, reStructuredText and plain text, HTML, Word (.docx), LaTeX (basic), CSV/TSV, JSON and JSON Lines, WebVTT, SubRip.
A Word file has no lines, so `line` is the paragraph number there.
Edit shared/plaintext.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only.
"""

import csv
import html
import io
import json
import re
import xml.etree.ElementTree as ElementTree
import zipfile
from html.parser import HTMLParser
from pathlib import Path

MARKDOWN = {".md", ".markdown", ".mdx", ".mdown", ".rst", ".adoc", ".qmd", ".rmd"}
FORMATS = MARKDOWN | {".txt", ".text", ".html", ".htm", ".xhtml", ".docx", ".tex", ".csv", ".tsv", ".json", ".jsonl", ".vtt", ".srt"}
MAX_BYTES = 50_000_000
MAX_XML = 200_000_000
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class DocError(ValueError):
    """The file could not be read as a document. The message says why and what to do."""


class Block:
    __slots__ = ("kind", "text", "line", "level", "cells")

    def __init__(self, kind, text, line, level=0, cells=None):
        self.kind, self.text, self.line, self.level, self.cells = kind, text, line, level, cells

    def line_at(self, offset):
        return self.line + self.text.count("\n", 0, offset)


class Document:
    def __init__(self, path, blocks, lines=None, raw=""):
        self.path, self.blocks, self.lines, self.raw = path, blocks, lines, raw
        self.paged = lines is None  # line numbers are paragraph numbers


def read(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        raise DocError("PDF text cannot be read reliably without a PDF library: run `pdftotext -layout file.pdf file.txt` and pass the text file")
    if suffix in (".doc", ".odt", ".rtf", ".pages", ".epub", ".pptx", ".xlsx"):
        raise DocError(f"{suffix} is not read: save it as .docx, .txt, .csv, or .html")
    try:
        if path.stat().st_size > MAX_BYTES:
            raise DocError("larger than 50 MB")
        data = path.read_bytes()
    except OSError as error:
        raise DocError(f"cannot be read ({error.strerror})") from None
    if suffix == ".docx":
        return Document(path, _docx(data))
    text = decode(data)
    if text is None:
        raise DocError("binary file, not text")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return Document(path, parse(text, suffix), text.split("\n"), text)


def parse(text, suffix):
    """The blocks of a text with \n line ends. Also used on a text that a script changed first, as long as the lines stay."""
    reader = {".html": _html, ".htm": _html, ".xhtml": _html, ".tex": _tex, ".csv": _csv, ".tsv": _csv, ".json": _json, ".jsonl": _jsonl,
              ".vtt": _cues, ".srt": _cues}.get(suffix, _markdown if suffix in MARKDOWN else _plain)
    return reader(text)


def decode(data):
    for mark, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            return data.decode(encoding, "replace")
    if b"\0" in data[:8000]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")  # what older Windows programs write


# Markdown and plain text

_FENCE = re.compile(r"(`{3,}|~{3,})(.*)$")
_ITEM = re.compile(r"(\s*)([-*+•]|\d{1,3}[.)])\s+(?:\[([ xX])\]\s+)?(.*)$")
_HEADING = re.compile(r"\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_TAG = re.compile(r"</?[A-Za-z][^<>\n]*>")


def _blank(match):
    return "\n" * match.group().count("\n")


def _markdown(text):
    front = re.match(r"---[ \t]*\n.*?\n(?:---|\.\.\.)[ \t]*(?=\n|\Z)", text, re.S)
    if front:
        text = _blank(front) + text[front.end():]
    blocks, current, fence = [], None, None

    def add(kind, content, number, level=0, cells=None):
        blocks.append(Block(kind, content, number, level, cells))

    lines, in_comment, previous = text.split("\n"), False, ""
    for number, line in enumerate(lines, 1):
        bare = line.strip()
        inner = re.sub(r"^\s*(?:>\s?)+", "", line)
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{%d,}" % len(fence), inner.strip()):
                fence = current = None
            else:
                current.text += ("\n" if current.level else "") + line
                current.level = 1
            continue
        if not in_comment and (match := _FENCE.match(inner.strip())) and "`" not in match.group(2):
            fence = match.group(1)
            current = Block("code", "", number + 1, 0, [match.group(2).strip()])
            blocks.append(current)
            continue
        if "<!--" in line or in_comment:
            kept, at = "", 0
            while at < len(line):
                if in_comment:
                    end = line.find("-->", at)
                    in_comment, at = end < 0, len(line) if end < 0 else end + 3
                else:
                    start = line.find("<!--", at)
                    kept += line[at:] if start < 0 else line[at:start]
                    in_comment, at = start >= 0, len(line) if start < 0 else start + 4
            line, bare = kept, kept.strip()
            if not bare:
                continue
        if not bare or bare == ">":
            current = None
            continue
        if match := _HEADING.match(line):
            add("heading", inline(match.group(2)), number, len(match.group(1)))
            current = None
            continue
        if re.fullmatch(r"(=+|-+|~+|\^+|\"+)", bare) and len(bare) > 2 and current is not None and current.kind == "text" and "\n" not in current.text and previous.strip():
            current.kind, current.level = "heading", 1 if bare[0] == "=" else 2
            current = None
            continue
        if bare.startswith(">"):
            content = inline(re.sub(r"^\s*(?:>\s?)+", "", line))
            if current is not None and current.kind == "quote":
                current.text += "\n" + content
            else:
                current = Block("quote", content, number)
                blocks.append(current)
        elif bare.startswith("|") or bare.count("|") >= 2 and (current is None or current.kind == "row"):
            cells = [inline(c.strip()) for c in re.split(r"(?<!\\)\|", bare.strip("|"))]
            if not all(re.fullmatch(r":?-+:?", c) or not c for c in cells):
                current = Block("row", " | ".join(cells), number, 0, cells)
                blocks.append(current)
        elif (match := _ITEM.match(line)) and (current is None or current.kind != "text" or match.group(2) in "-*+•" or match.group(2)[0] == "1"):
            current = Block("item", inline(match.group(4)), number, len(match.group(1)), [match.group(2)])
            blocks.append(current)
        elif current is not None and current.kind in ("text", "item", "quote"):
            current.text += "\n" + inline(line.strip() if current.kind != "text" else line)
        else:
            current = Block("text", inline(line), number)
            blocks.append(current)
        previous = line
    return blocks


def _plain(text):
    blocks, current = [], None
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            current = None
        elif current is None:
            current = Block("text", line, number)
            blocks.append(current)
        else:
            current.text += "\n" + line
    return blocks


def inline(text):
    """Removes emphasis, link targets, tags, and escapes of one Markdown line, and keeps the words."""
    text = re.sub(r"!\[([^\]]*)\]\([^()]*(?:\([^()]*\))?[^()]*\)", r"\1", text)
    text = re.sub(r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\((?:[^()]|\([^()]*\))*\)", r"\1", text)
    text = re.sub(r"\[([^\[\]]+)\]\[[^\[\]]*\]", r"\1", text)
    text = _TAG.sub("", text)
    text = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*]+?)(?<=[^\s*])\*(?![\w*])", r"\1", text)
    text = re.sub(r"(?<![\w_])_(?=[^\s_])([^_]+?)(?<=[^\s_])_(?![\w_])", r"\1", text)
    return html.unescape(re.sub(r"\\([\\`*_{}\[\]()#+.!|<>$%&~^\"'-])", r"\1", text))


# HTML

class _HtmlReader(HTMLParser):
    BLOCKS = {"p", "div", "section", "article", "li", "td", "th", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "br", "ul", "ol", "table", "title",
              "header", "footer", "main", "figcaption", "caption", "dt", "dd", "hr", "body", "head", "nav", "aside", "form", "option", "summary", "details"}
    HIDDEN = {"script", "style", "template", "noscript", "svg", "head"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.parts, self.line, self.hidden, self.stack, self.cells = [], [], 0, [], [], None

    def flush(self, kind=None):
        text = re.sub(r"\s+", " ", "".join(self.parts)).strip()
        self.parts = []
        if not text:
            return
        if self.cells is not None:
            self.cells.append(text)
            return
        tag = next((t for t in reversed(self.stack) if t in ("blockquote", "li", "pre") or re.fullmatch(r"h[1-6]", t)), "")
        kind = {"blockquote": "quote", "li": "item", "pre": "code"}.get(tag) or ("heading" if tag else "text")
        self.blocks.append(Block(kind, text, self.line, int(tag[1]) if kind == "heading" else 0, [""] if kind in ("item", "code") else None))

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.append(tag)
            return
        if tag in self.HIDDEN:
            self.flush()
            self.hidden.append(tag)
            return
        if tag == "q":
            self.parts.append("\u201c")
        if tag in self.BLOCKS:
            self.flush()
            if tag == "tr":
                self.cells, self.row = [], self.getpos()[0]
            if tag not in ("br", "hr"):
                self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1] or tag == "body":
                self.hidden.pop()
            return
        if tag == "q":
            self.parts.append("\u201d")
        if tag in self.BLOCKS:
            self.flush()
            if tag == "tr" and self.cells is not None:
                if self.cells:
                    self.blocks.append(Block("row", " | ".join(self.cells), self.row, 0, self.cells))
                self.cells = None
            if tag in self.stack:
                while self.stack.pop() != tag:
                    pass

    def handle_data(self, data):
        if not self.hidden:
            if not self.parts:
                lead = len(data) - len(data.lstrip())
                self.line = self.getpos()[0] + data.count("\n", 0, lead)
            self.parts.append(data)


def _html(text):
    reader = _HtmlReader()
    reader.feed(text)
    reader.close()
    reader.hidden = []
    reader.flush()
    return reader.blocks


# Word

def _docx(data):
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = archive.namelist()
        parts = [n for n in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml") if n in names]
        if not parts:
            raise DocError("not a Word document (word/document.xml is missing)")
        blocks, number = [], 0
        for name in parts:
            if archive.getinfo(name).file_size > MAX_XML:
                raise DocError(f"{name} is larger than 200 MB when unpacked")
            root = safe_xml(archive.read(name))
            number = _docx_part(root, blocks, number)
        return blocks
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, EOFError) as error:
        raise DocError(f"not a readable .docx file ({error})") from None


def safe_xml(data):
    if re.search(rb"<!(?:DOCTYPE|ENTITY)", data):
        raise DocError("the XML declares a DTD or entities, which is refused")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        raise DocError(f"broken XML ({error})") from None


def _docx_part(root, blocks, number):
    parents = [root]

    def paragraph(node):
        style = node.find(f"{W}pPr/{W}pStyle")
        name = (style.get(W + "val") or "").lower() if style is not None else ""
        out = []
        for part in _runs(node):
            if part.tag == W + "t":
                out.append(part.text or "")
            elif part.tag in (W + "tab", W + "br", W + "cr"):
                out.append(" ")
            elif part.tag == W + "noBreakHyphen":
                out.append("-")
        listed = node.find(f"{W}pPr/{W}numPr") is not None
        heading = re.match(r"(?:heading|title|berschrift|balk|titre|ttulo)(\d?)", name)
        kind = "heading" if heading else "quote" if "quote" in name else "item" if listed or name.startswith("list") else "text"
        return kind, "".join(out).strip(), int(heading.group(1) or 1) if heading else 0

    def visit(node):
        nonlocal number
        for child in node:
            if child.tag == W + "p":
                number += 1
                kind, text, level = paragraph(child)
                if text:
                    blocks.append(Block(kind, text, number, level, [""] if kind == "item" else None))
            elif child.tag == W + "tbl":
                for row in child.iter(W + "tr"):
                    start, cells = number + 1, []
                    for cell in row.findall(W + "tc"):
                        inner = [paragraph(p)[1] for p in cell.iter(W + "p")]
                        number += len(inner)
                        cells.append(" ".join(filter(None, inner)))
                    if any(cells):
                        blocks.append(Block("row", " | ".join(cells), start, 0, cells))
            elif child.tag not in (W + "pPr", W + "sectPr", W + "del"):
                visit(child)

    for node in parents:
        visit(node)
    return number


def _runs(node):
    """Text nodes in reading order, without deleted text."""
    for child in node:
        if child.tag in (W + "del", W + "moveFrom", W + "pPr", W + "rPr"):
            continue
        if child.tag in (W + "t", W + "tab", W + "br", W + "cr", W + "noBreakHyphen"):
            yield child
        else:
            yield from _runs(child)


# LaTeX, tables, JSON, captions

# Commands that are a letter or a sign. The others have no text of their own and go.
_TEX_SIGNS = {**{name: chr(code) for name, code in zip("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi".split(), range(0x3b1, 0x3bf))},
              **dict(zip("pi rho sigma tau upsilon phi chi psi omega".split(), "πρστυφχψω")), "varepsilon": "ε", "varphi": "φ", "Delta": "Δ", "Sigma": "Σ", "Omega": "Ω", "chisq": "χ2",
              "leq": "≤", "le": "≤", "leqslant": "≤", "geq": "≥", "ge": "≥", "geqslant": "≥", "lt": "<", "gt": ">", "neq": "≠", "approx": "≈", "pm": "±", "times": "×", "cdot": "·", "minus": "-", "ldots": "…", "dots": "…"}
_TEX_SIGN = re.compile(r"\\(" + "|".join(sorted(_TEX_SIGNS, key=len, reverse=True)) + r")(?![A-Za-z])[ \t]*")


def signs(text):
    """Greek letters and signs instead of their TeX commands, also for formulas in Markdown. No line is added or lost."""
    return _TEX_SIGN.sub(lambda m: _TEX_SIGNS[m.group(1)], text) if "\\" in text else text


def _tex_rows(match):
    """The lines of a tabular as table rows of Markdown."""
    rows = []
    for row in match.group(2).split("\n"):
        row = re.sub(r"\\(?:multicolumn\{\d+\}|multirow\{[^{}]*\}(?:\[[^\]]*\])?)\{[^{}]*\}\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", row)
        cells = re.sub(r"\\\\(?:\[[^\]]*\])?|\\(?:hline|toprule|midrule|bottomrule|cline\{[^{}]*\}|cmidrule(?:\([^()]*\))?\{[^{}]*\})", " ", row)
        rows.append("| " + re.sub(r"(?<!\\)&", " | ", cells).strip() + " |" if re.search(r"(?<!\\)&", cells) else cells)
    return "\n" * match.group(1).count("\n") + "\n".join(rows)


def _tex(text):
    text = re.sub(r"(?<!\\)%[^\n]*", "", text)
    start = text.find(r"\begin{document}")
    if start >= 0:
        text = "\n" * text.count("\n", 0, start) + text[start + 16:]
    text = re.sub(r"\\begin\{(?:verbatim|lstlisting|equation\*?|align\*?|tikzpicture)\}.*?\\end\{(?:verbatim|lstlisting|equation\*?|align\*?|tikzpicture)\}", _blank, text, flags=re.S)
    text = re.sub(r"(\\begin\{(?:tabular[*xy]?|longtable|tabulary)\}(?:\{[^{}]*\}|\[[^\]]*\])*(?:\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\})?)(.*?)(?=\\end\{(?:tabular[*xy]?|longtable|tabulary)\})", _tex_rows, text, flags=re.S)
    text = signs(text)
    text = re.sub(r"\\(?:left|right|[bB]igg?[lr]?)(?=[()\[\]|.])", "", text)
    text = re.sub(r"\\[()]", "", text)  # the signs around a formula
    text = re.sub(r"\\enquote\*?\{([^{}]*)\}", "\u201c\\1\u201d", text)
    pieces = text.split("``")
    text = pieces[0] + "".join("\u201c" + p.replace("''", "\u201d", 1) if "''" in p else "``" + p for p in pieces[1:])
    text = re.sub(r"\\(?:chapter|(?:sub)*section|paragraph)\*?(?:\[[^\]]*\])?\{([^{}]*)\}", "# \\1", text)
    text = re.sub(r"\\begin\{(?:quote|quotation|displayquote)\}(.*?)\\end\{(?:quote|quotation|displayquote)\}", lambda m: re.sub(r"(?m)^(?=.*\S)", "> ", m.group(1)), text, flags=re.S)
    text = re.sub(r"\\[A-Za-z]*(?:cite|ref|label)[A-Za-z]*\*?(?:\[[^\]]*\])*\{[^{}]*\}", "", text)
    text = re.sub(r"\\(?:begin|end)\{[^{}]*\}(?:\[[^\]]*\])?", "", text)
    text = re.sub(r"\\(?:footnote|thanks)\{", " (", text)
    for _ in range(3):
        text = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\item\b", "- ", text)
    text = re.sub(r"\\([%$&#_{}])", r"\1", text).replace("~", " ").replace("---", "\u2014").replace("--", "\u2013").replace("\\,", " ")
    text = re.sub(r"\\[A-Za-z]+\*?", "", text)
    return _markdown(text)


def _csv(text):
    try:
        dialect = csv.Sniffer().sniff(text[:20000], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    dialect.strict = False
    blocks, reader = [], csv.reader(io.StringIO(text), dialect)
    try:
        at = 1
        for row in reader:
            if any(c.strip() for c in row):
                blocks.append(Block("row", " | ".join(c.strip().replace("\n", " ") for c in row), at, 0, [c.strip() for c in row]))
            at = reader.line_num + 1
    except csv.Error as error:
        raise DocError(f"broken CSV ({error})") from None
    return blocks


def _json_values(value, key=""):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _json_values(item, str(name))
    elif isinstance(value, list):
        for item in value:
            yield from _json_values(item, key)
    elif isinstance(value, str):
        yield value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield f"{key} {value}"


def _json(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise DocError(f"broken JSON ({error})") from None
    blocks, at = [], 0
    for value in _json_values(data):  # the same order as in the file, so the search only moves forward
        probe = json.dumps(value[:40], ensure_ascii=False)[1:-1]
        found = text.find(probe, at)
        if found < 0:
            found = text.find(json.dumps(value[:40])[1:-1], at)
        if found < 0:
            found = text.find(value.rpartition(" ")[2], at)
        at = max(at, found)
        blocks.append((value, at))
    result, line, last = [], 1, 0
    for value, at in blocks:
        line += text.count("\n", last, at)
        last = at
        result.append(Block("text", value.replace("\n", " "), line))
    return result


def _jsonl(text):
    blocks = []
    for number, line in enumerate(text.split("\n"), 1):
        if line.strip():
            try:
                blocks += [Block("text", v.replace("\n", " "), number) for v in _json_values(json.loads(line))]
            except (ValueError, RecursionError):
                raise DocError(f"broken JSON on line {number}") from None
    return blocks


def _cues(text):
    blocks, voice = [], ""
    for match in re.finditer(r"(?<![^\n])((?:[^\n]+(?:\n|\Z))+)", text):
        chunk = match.group(1)
        if "-->" not in chunk:
            continue
        line = text.count("\n", 0, match.start(1)) + 1
        rows = chunk.rstrip("\n").split("\n")
        start = next(i for i, row in enumerate(rows) if "-->" in row) + 1
        for offset, row in enumerate(rows[start:], start):
            speaker = re.match(r"\s*<v(?:\.[\w.]+)?\s+([^>]+)>", row)
            said = html.unescape(_TAG.sub("", re.sub(r"\{\\[^}]*\}", "", row))).strip()
            if speaker and speaker.group(1) != voice:
                voice = speaker.group(1)
                said = f"{voice}: {said}"
            if said:
                blocks.append(Block("cue", said, line + offset))
    return blocks
