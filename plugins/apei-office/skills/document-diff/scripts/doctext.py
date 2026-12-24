"""Reads .docx, .md, .txt, and (with an installed pdftotext) .pdf into paragraphs with clause numbers and marks.

Word stores automatic numbers such as "5.2(a)" nowhere in the text; they are computed here from the list
definitions, because a reference can only be checked against them.
Edit shared/doctext.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.
"""

import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import apei_report
from ooxml import OfficeError, Package, attributes, local

ROMAN = (("m", 1000), ("cm", 900), ("d", 500), ("cd", 400), ("c", 100), ("xc", 90), ("l", 50), ("xl", 40), ("x", 10), ("ix", 9), ("v", 5), ("iv", 4), ("i", 1))
CLAUSE_WORD = r"(?:section|clause|article|paragraph|sec\.|art\.|madde|md\.|§)"
TYPED = re.compile(rf"""^\s*(?:
    (?P<word>{CLAUSE_WORD})\s*(?P<number>\d+(?:\.\d+)*|[IVXLC]+)(?=[\s.:)\-\u2013\u2014]|$)[.:)]?
  | (?P<path>\d{{1,3}}(?:\.\d{{1,3}})+)\.?\)?(?=\s|$)
  | (?P<one>\d{{1,2}})\s?[.)](?=\s)
  | \((?P<sub>[a-z]{{1,2}}|[ivx]{{1,5}}|\d{{1,2}}|[A-Z])\)(?=\s)
  | (?P<loose>[a-z]|[ivx]{{2,4}})[.)](?=\s)
  )\s*[-\u2013\u2014:.]?\s*""", re.X | re.I)


class DocumentError(ValueError):
    pass


class Paragraph:
    """`text` is the current text, `before` the text with every tracked change rejected.
    `path` is the clause position, ('5', '2', 'a'); `typed` says that the number is part of the text."""
    __slots__ = ("line", "text", "before", "label", "path", "typed", "kind", "bold", "highlighted", "inserted", "deleted", "prompt")

    def __init__(self, line, text, kind="body"):
        self.line, self.text, self.before, self.kind = line, text, text, kind
        self.label, self.path, self.typed = "", (), False
        self.bold, self.highlighted, self.inserted, self.deleted, self.prompt = [], [], [], [], False


class Document:
    def __init__(self, path):
        self.path = Path(path)
        self.is_word = self.path.suffix.lower() in (".docx", ".docm", ".dotx")
        self.paragraphs, self.comments, self.tracking, self.authors = [], [], False, 0
        self.source = ""  # how the text was won, when that limits what can be said about it

    def where(self, paragraph):
        """(path, line) for a finding. Word has no lines, so the clause or paragraph number stands in the path."""
        name = self.path.as_posix()
        if not self.is_word:
            return name, paragraph.line
        return f"{name}#{('clause ' + clause(paragraph.path)) if paragraph.path else 'paragraph ' + str(paragraph.line)}", 0

    def body(self):
        return [p for p in self.paragraphs if p.kind != "toc"]


def clause(path):
    """('5', '2', 'a') as '5.2(a)'"""
    text = ""
    for part in path:
        text += (("." if text else "") + part) if part.isdigit() and "(" not in text else f"({part})" if text else part
    return text


def roman(number):
    text = ""
    for letters, value in ROMAN:
        while number >= value:
            text, number = text + letters, number - value
    return text


def from_roman(text):
    total, rest = 0, text.lower()
    for letters, value in ROMAN:
        while rest.startswith(letters):
            total, rest = total + value, rest[len(letters):]
    return total if not rest and total and roman(total) == text.lower() else None


def counted(number, style):
    if style in ("lowerLetter", "upperLetter"):
        text = chr(97 + (number - 1) % 26) * ((number - 1) // 26 + 1) if number > 0 else ""
        return text.upper() if style == "upperLetter" else text
    if style in ("lowerRoman", "upperRoman"):
        text = roman(number) if 0 < number < 4000 else ""
        return text.upper() if style == "upperRoman" else text
    if style in ("bullet", "none"):
        return ""
    return f"{number:02d}" if style == "decimalZero" else str(number)


# --- Word --------------------------------------------------------------------------------------------------

class Numbering:
    """The list definitions of a Word file and the running counters."""

    def __init__(self, package, parts):
        self.levels, self.lists, self.styles, self.counters, self.started = {}, {}, {}, {}, set()
        links, linked = {}, {}
        root = package.tree(parts["numbering"]) if "numbering" in parts else None
        for item in root if root is not None else ():
            data = attributes(item)
            if local(item.tag) == "abstractNum":
                number, levels = data.get("abstractNumId"), {}
                for child in item:
                    if local(child.tag) == "lvl":
                        levels[int(attributes(child).get("ilvl", 0))] = self.level(child)
                    elif local(child.tag) == "numStyleLink":
                        links[number] = attributes(child).get("val")
                    elif local(child.tag) == "styleLink":
                        linked[attributes(child).get("val")] = number
                self.levels[number] = levels
            elif local(item.tag) == "num":
                abstract, overrides = None, {}
                for child in item:
                    if local(child.tag) == "abstractNumId":
                        abstract = attributes(child).get("val")
                    elif local(child.tag) == "lvlOverride":
                        start = next((attributes(c).get("val") for c in child if local(c.tag) == "startOverride"), None)
                        new = next((self.level(c) for c in child if local(c.tag) == "lvl"), None)
                        overrides[int(attributes(child).get("ilvl", 0))] = (int(start) if start and start.isdigit() else None, new)
                self.lists[data.get("numId")] = (abstract, overrides)
        for number, style in links.items():
            if style in linked:
                self.levels[number] = self.levels.get(linked[style], {})
        root = package.tree(parts["styles"]) if "styles" in parts else None
        for item in root if root is not None else ():
            if local(item.tag) == "style":
                info = {"base": None, "list": None, "level": None, "name": "", "outline": None}
                for child in item.iter():
                    name, value = local(child.tag), attributes(child).get("val")
                    key = {"basedOn": "base", "numId": "list", "ilvl": "level", "name": "name", "outlineLvl": "outline"}.get(name)
                    if key:
                        info[key] = value
                self.styles[attributes(item).get("styleId")] = info

    @staticmethod
    def level(item):
        found = {local(c.tag): attributes(c).get("val", "") for c in item}
        start = found.get("start", "1")
        return {"start": int(start) if start.isdigit() else 1, "style": found.get("numFmt", "decimal"), "text": found.get("lvlText", ""), "legal": "isLgl" in found}

    def style(self, name, key):
        for _ in range(20):
            info = self.styles.get(name)
            if info is None:
                return None
            if info[key] is not None and info[key] != "":
                return info[key]
            name = info["base"]
        return None

    def number(self, list_id, level):
        """(label as printed, own number, level) and moves the counter on."""
        if list_id in (None, "0") or list_id not in self.lists:
            return "", "", 0
        abstract, overrides = self.lists[list_id]
        levels = self.levels.get(abstract, {})
        definition = (overrides.get(level) or (None, None))[1] or levels.get(level)
        if definition is None:
            return "", "", 0
        counter = self.counters.setdefault(abstract, {})
        if (list_id, level) not in self.started and overrides.get(level, (None,))[0] is not None:
            counter[level] = overrides[level][0] - 1
        self.started.add((list_id, level))
        counter[level] = counter.get(level, definition["start"] - 1) + 1
        for deeper in [k for k in counter if k > level]:
            del counter[deeper]
        if definition["style"] in ("bullet", "none") and "%" not in definition["text"]:
            return "", "", level

        def part(match):
            index = int(match[1]) - 1
            info = (overrides.get(index) or (None, None))[1] or levels.get(index) or definition
            return counted(counter.get(index, info["start"]), "decimal" if definition["legal"] else info["style"])

        return re.sub(r"%(\d)", part, definition["text"]), counted(counter[level], definition["style"]), level


def read_word(path):
    document = Document(path)
    try:
        with Package(path) as package:
            main = package.main_part("word/document.xml")
            relations = [(k, t) for k, t, external in package.relations(main).values() if not external and t in package]
            parts = dict(relations)
            numbering = Numbering(package, parts)
            settings = package.tree(parts["settings"]) if "settings" in parts else None
            for item in settings if settings is not None else ():
                if local(item.tag) == "trackRevisions" and attributes(item).get("val") not in ("0", "false"):
                    document.tracking = True
            authors, stack = set(), []
            root = package.tree(main)
            if root is None or local(root.tag) != "document":
                raise OfficeError("not a Word document")
            for kind, target in [("body", main)] + [(k, t) for k, t in relations if k in ("header", "footer", "footnotes", "endnotes")]:
                tree = root if target == main else package.tree(target)
                for element, in_table in word_paragraphs(tree):
                    paragraph = read_paragraph(element, len(document.paragraphs) + 1, kind if kind != "body" else "table" if in_table else "body", numbering, stack, authors)
                    if paragraph is not None:
                        document.paragraphs.append(paragraph)
            for kind, target in relations:
                if kind == "comments":
                    for item in package.tree(target):
                        if local(item.tag) == "comment":
                            document.comments.append(" ".join("".join(t.text or "" for t in item.iter() if local(t.tag) == "t").split()))
            document.authors = len(authors)
    except OfficeError as error:
        raise DocumentError(str(error)) from None
    return document


def word_paragraphs(root):
    """Every paragraph in reading order with a flag for table cells. Drop-in copies for old versions are skipped."""
    stack = [(root, False)]
    while stack:
        element, in_table = stack.pop()
        name = local(element.tag)
        if name == "Fallback":
            continue
        if name == "p":
            yield element, in_table
            stack += [(box, in_table) for box in reversed([e for e in element.iter() if local(e.tag) == "txbxContent"][:50])]
            continue
        stack += [(child, in_table or name == "tc") for child in reversed(element)]


def read_paragraph(element, line, kind, numbering, stack, authors):
    now, before = [], []
    paragraph = Paragraph(line, "", kind)
    list_id = level = style = outline = None

    def walk(node, change):
        nonlocal list_id, level, style, outline
        for child in node:
            name = local(child.tag)
            if name == "pPr":
                for item in child:
                    kind_, value = local(item.tag), attributes(item).get("val")
                    if kind_ == "pStyle":
                        style = value
                    elif kind_ == "outlineLvl":
                        outline = value
                    elif kind_ == "numPr":
                        for part in item:
                            if local(part.tag) == "numId":
                                list_id = attributes(part).get("val")
                            elif local(part.tag) == "ilvl":
                                level = attributes(part).get("val")
            elif name == "r":
                run(child, change)
            elif name in ("ins", "moveTo", "del", "moveFrom"):
                authors.add(attributes(child).get("author"))
                walk(child, "added" if name in ("ins", "moveTo") else "removed")
            elif name == "sdt":
                if any(local(e.tag) == "showingPlcHdr" for e in child.iter()):
                    paragraph.prompt = True
                walk(child, change)
            elif name in ("Fallback", "txbxContent", "sdtPr", "rPr"):
                continue
            else:
                walk(child, change)

    def run(node, change):
        text, bold, marked = [], False, False
        for child in node:
            name = local(child.tag)
            if name == "rPr":
                for item in child:
                    value = attributes(item).get("val")
                    bold = bold or local(item.tag) == "b" and value not in ("0", "false")
                    marked = marked or local(item.tag) == "highlight" and value != "none"
            elif name in ("t", "delText"):
                text.append(child.text or "")
            elif name in ("tab", "br", "cr", "ptab"):
                text.append(" ")
            elif name == "noBreakHyphen":
                text.append("-")
        text = "".join(text)
        if not text:
            return
        if change != "removed":
            now.append(text)
            if bold:
                paragraph.bold.append(text)
            if marked and text.strip():
                paragraph.highlighted.append(text)
        if change != "added":
            before.append(text)
        if change:
            (paragraph.inserted if change == "added" else paragraph.deleted).append(text)

    walk(element, None)
    paragraph.text, paragraph.before = " ".join("".join(now).split()), " ".join("".join(before).split())
    if not paragraph.text and not paragraph.before:
        return None
    name = (numbering.style(style, "name") or "").lower()
    if name.startswith(("toc ", "table of")):
        paragraph.kind = "toc"
        return paragraph
    if kind == "body" and (outline or name.startswith("heading") or name in ("title", "subtitle")):
        paragraph.kind = "heading"
    list_id = list_id if list_id is not None else numbering.style(style, "list")
    level = int(level if level is not None else numbering.style(style, "level") or 0)
    label, own, level = numbering.number(list_id, level)
    if label:
        paragraph.label = label.strip()
        decimals = re.fullmatch(r"\D{0,12}?(\d+(?:\.\d+)+)\.?\)?", paragraph.label)
        del stack[level:]
        stack += [""] * (level - len(stack))
        if decimals:
            stack[:] = decimals[1].split(".")
        else:
            stack.append(own.lower())
        paragraph.path = tuple(p for p in stack if p)
    elif kind in ("body", "table"):
        typed_number(paragraph, stack)
    return paragraph


# --- numbers typed into the text ---------------------------------------------------------------------------

def typed_number(paragraph, stack):
    """Reads '5.2', 'Section 5', 'Madde 5 -', '(a)' at the start of a paragraph and sets its clause position."""
    match = TYPED.match(paragraph.text)
    if not match:
        return
    if match["word"] or match["path"] or match["one"]:
        number = match["number"] or match["path"] or match["one"]
        if match["word"] and re.match(r"\s*(?:(?:and|or|to|of|ve|veya|through|shall|hereof|above|below)\b|\(|,|'|\u2019)", paragraph.text[match.end():], re.I):
            return  # "Section 5 of this Agreement applies ..." is a sentence
        if not number[0].isdigit():
            value = from_roman(number)
            if value is None:
                return
            number = str(value)
        stack[:] = number.split(".")
    else:
        own = (match["sub"] or match["loose"]).lower()
        depth = next((i for i, part in enumerate(stack) if not part.isdigit() and (i or len(own) == 1)), len(stack))
        siblings = stack[depth:]
        if siblings and follows(siblings[0], own):
            del stack[depth:]
        elif len(siblings) > 1 and follows(siblings[1], own):
            del stack[depth + 1:]
        elif siblings and own in ("i", "a", "1"):
            del stack[depth + 1:]
        else:
            del stack[depth:]
        stack.append(own)
    paragraph.path, paragraph.label, paragraph.typed = tuple(stack), match.group().strip(), True


def follows(one, two):
    if one.isalpha() and two.isalpha() and len(one) == len(two) == 1 and ord(two) == ord(one) + 1:
        return True
    first, second = from_roman(one), from_roman(two)
    return bool(first and second and second == first + 1) or one.isdigit() and two.isdigit() and int(two) == int(one) + 1


# --- plain text and Markdown -------------------------------------------------------------------------------

def read_plain(path):
    text = apei_report.read_text(path)
    if text is None:
        raise DocumentError("cannot be read (binary, larger than 20 MB, or no access)")
    document, markdown = Document(path), Path(path).suffix.lower() in (".md", ".markdown")
    outline = []  # the open list items as (indentation, clause path)
    if "\ufffd" in text and not markdown:
        text = Path(path).read_bytes().decode("cp1254", "replace")
    if markdown:
        text = re.sub(r"\A---\n.*?\n---\n", lambda m: "\n" * m.group().count("\n"), text, flags=re.S)
        text = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group().count("\n"), text, flags=re.S)
    block, start, indent, fenced, stack = [], 0, 0, False, []

    def close():
        if block:
            add_plain(document, start, " ".join(block), markdown, stack, outline, indent)
            block.clear()

    for number, line in enumerate(text.splitlines(), 1):
        if markdown and re.match(r"\s*(```|~~~)", line):
            close()
            fenced = not fenced
            continue
        if fenced:
            continue
        if not line.strip():
            close()
            continue
        starts = TYPED.match(line) or re.match(r"\s*(?:#{1,6}\s|[-*+\u2022\u25cf]\s|\||>|\d+[.)]\s|\*\*\(?\d)", line)
        if starts or (block and markdown and block[0].lstrip().startswith(("#", "|"))):
            close()
        if not block:
            start, indent = number, len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
        block.append(line.strip())
    close()
    return document


def add_plain(document, line, text, markdown, stack, outline, indent):
    kind, bold = "body", []
    if markdown:
        if text.startswith("#"):
            kind, text = "heading", text.lstrip("#").strip().rstrip("#").strip()
        elif text.startswith("|"):
            kind, text = "table", text.strip("|")
        text = re.sub(r"!?\[([^\]]{0,1000})\]\([^)]{0,3000}\)", r"\1", text)
        text = re.sub(r"\[\^[^\]]{1,200}\]:?", "", text)
        text = re.sub(r"</?[a-zA-Z][^>]{0,2000}>", "", text)
        text = re.sub(r"^\s*(?:[-*+]|>)\s+(?:\[[ xX]\]\s+)?", "", text)
        bold = [m[1] or m[2] for m in re.finditer(r"\*\*(.+?)\*\*|__(.+?)__(?!_)", text)]
        text = re.sub(r"\*\*|(?<!\w)\*(?=\S)|(?<=\S)\*(?!\w)|(?<!_)__(?!_)|(?<![\w_])_(?=[^\W_])|(?<=[^\W_])_(?![\w_])|`", "", text)
        text = re.sub(r"\\([\[\]_*().#-])", r"\1", text)
    text = " ".join(text.replace("&nbsp;", " ").replace("&amp;", "&").split())
    if not text:
        return
    paragraph = Paragraph(line, text, kind)
    paragraph.bold = bold
    if re.search(r"(?<![.\u2026\s])[.\u2026\s]{4,}\d{1,3}$", text):
        paragraph.kind = "toc"
    else:
        while outline and outline[-1][0] >= indent:
            outline.pop()
        item = re.match(r"(\d{1,2}|[a-z]{1,4})[.)]\s", text)
        if item and outline and indent:  # "2." below "a." is a.2, not clause 2
            stack[:] = [*outline[-1][1], item[1]]
            paragraph.path, paragraph.label, paragraph.typed = tuple(stack), item.group().strip(), False
        else:
            typed_number(paragraph, stack)
        if paragraph.path:
            outline.append((indent, paragraph.path))
    document.paragraphs.append(paragraph)


# --- PDF ---------------------------------------------------------------------------------------------------

PDF_HELP = "Let Claude read the PDF and save its text word for word as .txt or .md, then run this on that file"


def read_pdf(path):
    """The text of a PDF through pdftotext, a program of Poppler or Xpdf that the user has installed.
    Nothing in Python's own library can read a PDF, and guessing at one would miss clauses without a word."""
    program = shutil.which("pdftotext")
    if not program or not os.path.isabs(program) or Path(program).resolve().parent == Path.cwd():
        raise DocumentError(f"PDF, and pdftotext is not installed. {PDF_HELP}")
    try:
        done = subprocess.run([program, "-enc", "UTF-8", str(Path(path).resolve()), "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise DocumentError(f"PDF, and pdftotext did not finish. {PDF_HELP}") from None
    if done.returncode:
        raise DocumentError("PDF that pdftotext cannot open (damaged, or protected with a password)")
    pages = done.stdout[:20_000_000].decode("utf-8", "replace").split("\f")
    if len(re.findall(r"[^\W\d_]", "".join(pages))) < 20 * max(1, len(pages) - 1):
        raise DocumentError(f"PDF without text on its pages, probably a scan. {PDF_HELP}")
    document, stack, outline = Document(path), [], []
    document.source = "read with pdftotext: comments, tracked changes, highlights, and the layout of tables are not in this text, and line numbers count the lines of the text"
    for number, text in join_lines(pages):
        add_plain(document, number, text, False, stack, outline, 0)
    return document


def join_lines(pages):
    """[(line, paragraph)]: without page numbers and running headers, and with sentences joined across lines and pages."""
    edge = Counter()
    for page in pages:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        edge.update({re.sub(r"\d+", "#", line) for line in lines[:2] + lines[-2:]})
    count = sum(bool(page.strip()) for page in pages)
    running = {line for line, times in edge.items() if times >= 2 and (times * 2 > count if count > 3 else times >= count)}
    result, number, open_line = [], 0, False
    for page in pages:
        for line in page.splitlines():
            number += 1
            text = line.strip()
            if not text or re.sub(r"\d+", "#", text) in running or re.fullmatch(r"(?:page|seite|sayfa)?\s*[-\u2013]?\s*\d{1,4}\s*(?:[-\u2013]|(?:of|von|/)\s*\d{1,4})?", text, re.I):
                if not text:
                    open_line = False
                continue
            before = result[-1][1] if result else ""
            # a paragraph goes on after a line break, and after a blank line or a page when the sentence is not over
            goes_on = open_line or before and not re.search(r"[.:;!?)\u201d\"]$", before) and text[0].islower()
            if before and goes_on and not TYPED.match(text) and not re.match(r"[-*\u2022\u25cf]\s", text):
                hyphen = re.search(r"[^\W\d_]{2,}-$", before) and text[0].islower() and not re.search(r"\b(?:non|co|sub|self|third|so|pre|re|e)-$", before, re.I)
                result[-1] = (result[-1][0], before[:-1] + text if hyphen else before + ("" if before.endswith("-") else " ") + text)
            else:
                result.append((number, text))
            open_line = True
    return result


LONGEST = 6000


def split_long(document):
    """A paragraph of a million letters is no paragraph. Cut at sentence ends, so that every check stays fast."""
    result = []
    for paragraph in document.paragraphs:
        text = paragraph.text
        if len(text) <= LONGEST or paragraph.inserted or paragraph.deleted:
            result.append(paragraph)
            continue
        start = 0
        while start < len(text):
            end = len(text)
            if end - start > LONGEST:
                end = max(text.rfind(mark, start + LONGEST // 2, start + LONGEST) for mark in (". ", "; "))
                end = end if end > 0 else max(text.rfind(" ", start + LONGEST // 2, start + LONGEST), start + LONGEST - 2)
                end += 2 if text[end:end + 2] in (". ", "; ") else 1
            part = Paragraph(paragraph.line, text[start:end].strip(), paragraph.kind)
            part.path, part.prompt = paragraph.path, paragraph.prompt
            if not start:
                part.label, part.typed, part.bold, part.highlighted = paragraph.label, paragraph.typed, paragraph.bold, paragraph.highlighted
            if part.text:
                result.append(part)
            start = end
    document.paragraphs = result
    return document


def read_document(path):
    """A Document, or DocumentError with the reason."""
    return split_long(read_any(path))


def read_any(path):
    ending = Path(path).suffix.lower()
    if ending == ".pdf":
        return read_pdf(path)
    if ending in (".docx", ".docm", ".dotx"):
        return read_word(path)
    if ending in (".md", ".markdown", ".txt", ""):
        return read_plain(path)
    reason = {".doc": "the old Word format", ".odt": "OpenDocument", ".rtf": "rich text"}.get(ending, "not a document format this script knows")
    raise DocumentError(f"{reason}; save it as .docx (or export the text) and run again")


def documents(paths, report):
    """Every document in the given files and folders."""
    for name in paths:
        path = Path(name)
        if path.is_dir():
            for item in apei_report.walk(path):
                if Path(item).suffix.lower() in (".docx", ".docm", ".md", ".markdown", ".txt", ".pdf") and not Path(item).name.startswith("~$"):
                    yield path / item
                elif Path(item).suffix.lower() in (".doc", ".odt", ".rtf"):
                    report.skip(path / item, "only .docx, .md, .txt, and .pdf are read; convert it first")
        elif path.is_file():
            yield path
        else:
            report.skip(path, "no such file or folder")
