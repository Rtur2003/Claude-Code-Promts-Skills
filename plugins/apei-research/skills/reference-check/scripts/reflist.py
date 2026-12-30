"""Reads references: BibTeX, RIS, CSL-JSON, and identifiers and reference lists in documents.

Standard library only.
"""

import json
import re
from urllib.parse import unquote

import plaintext

# Journals of Wiley, the American Meteorological Society, and others before about 2003 have angle brackets in the DOI:
# 10.1175/1520-0469(1963)020<0130:DNF>2.0.CO;2
ANGLE = r"<[^\s<>\"]{1,60}>\d\.\d\.[A-Z]{2};\d(?:-[\w#@*])?"
DOI = re.compile(rf"\b10\.\d{{4,9}}/[^\s\"<>\u201c\u201d]+(?:{ANGLE})?", re.I)
ARXIV_NEW = re.compile(r"(?:arxiv\s*[:.]\s*|arxiv\.org/(?:abs|pdf|html)/|10\.48550/arxiv\.)(\d{4}\.\d{4,6})(v\d+)?", re.I)
ARXIV_OLD = re.compile(r"(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)([a-z-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?", re.I)
PMID = re.compile(r"(?:\bpmid\s*:?\s*|pubmed\.ncbi\.nlm\.nih\.gov/|ncbi\.nlm\.nih\.gov/pubmed/)(\d{1,8})\b", re.I)
ISBN = re.compile(r"\bisbn(?:-1[03])?\s*:?\s*((?:97[89][- \u2010-\u2013]?)?(?:\d[- \u2010-\u2013]?){9}[\dXx])\b", re.I)
RFC = re.compile(r"(?:\bRFC[\s-]?|(?:rfc-editor\.org|datatracker\.ietf\.org|tools\.ietf\.org)/(?:rfc|doc|html|info)(?:/html)?/rfc)(\d{1,5})\b", re.I)
URL = re.compile(r"https?://[^\s\"<>{}\\^`|]+")
LATEX = {r"\ss": "ß", r"\o": "ø", r"\O": "Ø", r"\ae": "æ", r"\AE": "Æ", r"\aa": "å", r"\AA": "Å", r"\l": "ł", r"\L": "Ł", r"\i": "i", r"\j": "j", r"\oe": "œ", r"\&": "&", r"\%": "%", r"\_": "_", r"\$": "$", r"\#": "#", r"\textless": "<", r"\textgreater": ">"}


class Ref:
    __slots__ = ("path", "line", "key", "kind", "title", "authors", "year", "doi", "arxiv", "version", "pmid", "isbn", "rfc", "url", "text", "fields", "lines", "own")

    def __init__(self, path, line, key="", kind="", lines=None):
        self.path, self.line, self.key, self.kind, self.lines = path, line, key, kind, lines
        self.title = self.year = self.doi = self.arxiv = self.version = self.pmid = self.isbn = self.rfc = self.url = self.text = ""
        self.authors, self.fields = [], {}
        self.own = False  # structured data: title, authors, and year are separate fields

    @property
    def name(self):
        return self.key or self.doi or (f"arXiv:{self.arxiv}" if self.arxiv else "") or (f"PMID {self.pmid}" if self.pmid else "") or (f"ISBN {self.isbn}" if self.isbn else "") or \
            (f"RFC {self.rfc}" if self.rfc else "") or " ".join(self.text.split())[:60]

    def has_identifier(self):
        return bool(self.doi or self.arxiv or self.pmid or self.isbn or self.rfc)


def clean_doi(text):
    """The DOI without the punctuation and markup around it."""
    text = re.sub(r"\\([_%&#$])", r"\1", text)
    text = re.sub(r"(?i)%(?:2F|28|29|3[ABCE])", lambda m: unquote(m.group()), text)
    angle = re.search(ANGLE, text.replace("&lt;", "<").replace("&gt;", ">"), re.I)
    if angle:
        return angle.string[:angle.end()]
    text = re.split(r"\}\{|[\]}|,;'](?:\s|$)|\]\(|\\|\*\*|`|&(?:lt|gt|quot);|#|\?(?=[a-z]+=)", text)[0]
    while text:
        if text[-1] in ".,;:'!?*_`\u2019\u201d]}>/" or text[-1] == ")" and text.count("(") < text.count(")"):
            text = text[:-1]
        else:
            break
    return re.sub(r"(?i)(?:\.pdf|\.full|\.abstract|/full|/abstract|/pdf|/meta|/html)$", "", text)


def fill(ref, text):
    """Finds the identifiers in the text of a reference."""
    match = ARXIV_NEW.search(text) or ARXIV_OLD.search(text)
    if match and not ref.arxiv:
        ref.arxiv, ref.version = match.group(1), match.group(2) or ""
    for found in DOI.findall(text):
        doi = clean_doi(found)
        if re.match(r"10\.48550/arxiv\.", doi, re.I) or not re.match(r"10\.\d{4,9}/\S", doi):
            continue
        ref.doi = ref.doi or doi
    for pattern, name in ((PMID, "pmid"), (ISBN, "isbn"), (RFC, "rfc")):
        match = pattern.search(text)
        if match and not getattr(ref, name):
            setattr(ref, name, re.sub(r"[^\dXx]", "", match.group(1)).upper())
    if not ref.url and (match := URL.search(text)):
        ref.url = match.group().rstrip(".,;)")


# BibTeX

class BibError(ValueError):
    pass


def plain(text):
    """The text of a BibTeX value: accents become letters, braces and commands go."""
    text = re.sub(r"\\url\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\href\s*\{[^{}]*\}", "", text)  # the second part is what the reader sees
    # \c c is an accent; \copyright and \textit are not.
    text = re.sub(r"\{?\\([`'^\"~=.]|[uvHtcdbkr](?![A-Za-z]))\s*\{?\\?([A-Za-z])\}?\}?", lambda m: accent(m.group(1), m.group(2)), text)
    for command, letter in LATEX.items():
        text = re.sub(re.escape(command) + (r"(?![A-Za-z])\s*" if command[1].isalpha() else ""), letter, text)
    text = re.sub(r"\\(?:emph|textit|textbf|texttt|textsc|mathrm|text)\b\s*", "", text)
    text = re.sub(r"\\[A-Za-z]+\s*", " ", text)
    text = text.replace("~", " ").replace("---", "\u2014").replace("--", "\u2013")
    return " ".join(re.sub(r"[{}]", "", text).split())


def accent(mark, letter):
    import unicodedata
    combining = {"`": "\u0300", "'": "\u0301", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328", "r": "\u030a", "d": "\u0323", "b": "\u0331", "t": "\u0361"}
    return unicodedata.normalize("NFC", letter + combining[mark])


def bibtex(path, text):
    refs, macros, lines, problems = [], {}, text.split("\n"), []
    at, size = 0, len(text)
    while True:
        at = text.find("@", at)
        if at < 0:
            break
        match = re.compile(r"@\s*([A-Za-z]+)\s*([{(])\s*").match(text, at)
        line_start = text.rfind("\n", 0, at) + 1
        if not match or text[line_start:at].strip().startswith("%"):
            at += 1
            continue
        kind, line, closer = match.group(1).lower(), text.count("\n", 0, at) + 1, "}" if match.group(2) == "{" else ")"
        at = match.end()
        if kind in ("comment", "preamble"):
            at = _skip(text, at, closer)
            continue
        ref = Ref(path, line, "", kind, lines)
        ref.own = True
        if kind != "string":
            found = re.compile(r"([^\s,(){}\"]*)\s*(,|[})])").match(text, at)
            if not found:
                problems.append((line, f"entry @{kind} has no key and comma at its start"))
                continue
            ref.key, at = found.group(1), found.end()
            if found.group(2) != ",":
                continue
        while at < size:
            found = re.compile(r"[\s,]*").match(text, at)
            at = found.end()
            if at < size and text[at] == closer:
                at += 1
                break
            found = re.compile(r"([^\s=,{}\"]+)\s*=\s*").match(text, at)
            if not found:
                problems.append((line, f"entry {ref.key or kind}: cannot read the field at line {text.count(chr(10), 0, at) + 1}; a comma, quote, or brace is probably missing before it"))
                at = text.find("\n@", at)
                at = size if at < 0 else at
                break
            name = found.group(1).lower()
            value, at = _value(text, found.end(), macros)
            following = re.compile(r"\s*(.?)", re.S).match(text, at)
            if following.group(1) not in (",", closer, ""):
                problems.append((text.count("\n", 0, following.start(1)) + 1, f"entry {ref.key or kind}: a comma is missing after the field {name}, where BibTeX stops"))
            if kind == "string":
                macros[name] = value
            elif name not in ref.fields:
                ref.fields[name] = value
        if kind != "string":
            refs.append(_bib_ref(ref))
    return refs, problems


def _skip(text, at, closer):
    depth, opener = 1, "{" if closer == "}" else "("
    while at < len(text) and depth:
        depth += (text[at] == opener) - (text[at] == closer)
        at += 1
    return at


def _value(text, at, macros):
    parts, size = [], len(text)
    while at < size:
        while at < size and text[at].isspace():
            at += 1
        if at >= size:
            break
        if text[at] == "{":
            depth, start = 1, at + 1
            at += 1
            while at < size and depth:
                if text[at] == "\\":
                    at += 1
                elif text[at] in "{}":
                    depth += 1 if text[at] == "{" else -1
                at += 1
            parts.append(text[start:at - 1])
        elif text[at] == '"':
            depth, start = 0, at + 1
            at += 1
            while at < size and (text[at] != '"' or depth):
                if text[at] == "\\":
                    at += 1
                elif text[at] in "{}":
                    depth += 1 if text[at] == "{" else -1
                at += 1
            parts.append(text[start:at])
            at += 1
        else:
            match = re.compile(r"[^\s,#{}()\"]+").match(text, at)
            if not match:
                break
            word = match.group()
            parts.append(word if word.isdigit() else macros.get(word.lower(), word))
            at = match.end()
        match = re.compile(r"\s*#").match(text, at)
        if not match:
            break
        at = match.end()
    return "".join(parts), at


def _bib_ref(ref):
    fields = ref.fields
    ref.title = plain(fields.get("title", ""))
    names = [n for n in re.split(r"\s+and\s+", " ".join((fields.get("author") or fields.get("editor") or "").split())) if n]
    ref.authors = [plain(n) if n.startswith("{") and n.endswith("}") and "," not in n else family(plain(n)) for n in names]
    match = re.search(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)", fields.get("year") or fields.get("date") or "")
    ref.year = match.group() if match else ""
    if fields.get("doi"):
        value = re.sub(r"\$([<>])\$", r"\1", fields["doi"].replace("\\_", "_"))
        found = DOI.search(plain(value).replace(" ", "")) or DOI.search(value)
        ref.doi = clean_doi(found.group()) if found else fields["doi"].strip()
        if re.fullmatch(r"(?:https?://doi\.org/)?(?:10/)?[a-z0-9]{3,8}", ref.doi, re.I) and "10" in ref.doi[:22]:
            ref.doi, ref.url = "", f"https://doi.org/{ref.doi.rpartition('/')[2]}"  # a short DOI of shortdoi.org, which the registries cannot search
        arxiv = re.match(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", ref.doi, re.I)
        if arxiv:
            ref.arxiv, ref.doi = arxiv.group(1), ""
    if fields.get("isbn"):
        value = re.sub(r"(?i)\bisbn\b|\b1[03]\s*:|-1[03]\b(?=\s*:?\s*\d)", " ", fields["isbn"])
        ref.isbn = re.sub(r"[^\dXx]", "", re.split(r"[,;/(]|\s+(?=97[89])", value.strip())[0]).upper()
    if fields.get("pmid"):
        ref.pmid = re.sub(r"\D", "", fields["pmid"])
    eprint = fields.get("eprint", "").strip()
    if (fields.get("archiveprefix", fields.get("eprinttype", "")).lower() == "arxiv" or fields.get("primaryclass")) and (match := re.fullmatch(r"(?:arxiv:)?(\d{4}\.\d{4,6}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?", eprint, re.I)):
        ref.arxiv, ref.version = match.group(1), match.group(2) or ""
    rest = " ".join(fields.get(n, "") for n in ("url", "howpublished", "journal", "note", "number", "series", "volume", "journaltitle")).replace("\\_", "_")
    keep = ref.doi
    fill(ref, rest)
    if keep:
        ref.doi = keep
    ref.text = f"{', '.join(ref.authors)}. {ref.title}. {plain(fields.get('journal') or fields.get('journaltitle') or fields.get('booktitle') or fields.get('publisher') or '')} {ref.year}"
    return ref


def family(name):
    """The family name of "Lopez, Maria" or "Maria Lopez"."""
    name = name.strip()
    if "," in name:
        return name.split(",")[0].strip()
    words = name.split()
    if len(words) > 1 and re.fullmatch(r"(?:[A-Z]\.?){1,3}", words[-1]) and not re.fullmatch(r"(?:[A-Z]\.?){1,3}", words[0]):
        return " ".join(words[:-1])  # "Lopez M"
    start = next((i for i, w in enumerate(words[1:-1], 1) if w in ("von", "van", "de", "der", "den", "del", "della", "di", "da", "dos", "la", "le", "ten", "ter")), len(words) - 1)
    return " ".join(words[start:]) if words else ""


# RIS and CSL-JSON

def ris(path, text):
    refs, ref, lines = [], None, text.split("\n")
    for number, row in enumerate(lines, 1):
        match = re.match(r"\s*([A-Z][A-Z0-9])\s\s?-\s?(.*)$", row)
        if not match:
            continue
        tag, value = match.group(1), match.group(2).strip()
        if tag == "TY":
            ref = Ref(path, number, "", value.lower(), lines)
            ref.own = True
        elif ref is None:
            continue
        elif tag == "ER":
            fill(ref, " ".join([ref.url, ref.fields.get("text", "")]))
            ref.text = f"{', '.join(ref.authors)}. {ref.title}. {ref.year}"
            refs.append(ref)
            ref = None
        elif tag in ("TI", "T1") and not ref.title:
            ref.title = value
        elif tag in ("AU", "A1"):
            ref.authors.append(family(value))
        elif tag in ("PY", "Y1", "DA") and not ref.year:
            ref.year = (re.search(r"\d{4}", value) or [""])[0]
        elif tag == "DO":
            found = DOI.search(value)
            ref.doi = clean_doi(found.group()) if found else value
        elif tag == "SN" and re.fullmatch(r"[\d -]{10,17}[\dXx]?", value) and len(re.sub(r"[^\dXx]", "", value)) in (10, 13):
            ref.isbn = re.sub(r"[^\dXx]", "", value).upper()
        elif tag in ("T2", "BT") and ref.kind in ("chap", "conf", "cpaper"):
            ref.fields["booktitle"] = value
        elif tag == "UR":
            ref.url = value
        elif tag == "ID":
            ref.key = value
        elif tag in ("M1", "N1", "AN", "C2"):
            ref.fields["text"] = ref.fields.get("text", "") + " " + value
    return refs, [] if ref is None else [(ref.line, "the last record has no ER line")]


def csl(path, text):
    data = json.loads(text)
    items = data.get("references", data.get("items")) if isinstance(data, dict) else data
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items) or not any("title" in i and ("author" in i or "issued" in i or "DOI" in i) for i in items):
        return None
    refs, lines = [], text.split("\n")
    for item in items:
        probe = json.dumps(str(item.get("id", item.get("title", ""))), ensure_ascii=False)
        ref = Ref(path, text.count("\n", 0, max(0, text.find(probe))) + 1, str(item.get("id", "")), str(item.get("type", "")), lines)
        ref.own = True
        ref.title = str(item.get("title", ""))
        ref.authors = [str(a.get("family") or a.get("literal") or "") for a in item.get("author", []) if isinstance(a, dict)]
        if ref.kind in ("chapter", "paper-conference"):
            ref.fields["booktitle"] = str(item.get("container-title") or "")
        try:
            ref.year = str(item["issued"]["date-parts"][0][0])
        except (KeyError, IndexError, TypeError):
            ref.year = (re.search(r"\d{4}", str(item.get("issued", ""))) or [""])[0]
        fill(ref, " ".join([str(item.get("DOI", "")), str(item.get("URL", "")), "pmid " + str(item["PMID"]) if item.get("PMID") else "", "isbn " + str(item["ISBN"]) if item.get("ISBN") else ""]))
        ref.text = f"{', '.join(ref.authors)}. {ref.title}. {ref.year}"
        refs.append(ref)
    return refs


# documents

HEADING = re.compile(r"(?:\d+\.?\s*)?(?:references|bibliography|works cited|literature(?: cited)?|sources|further reading|kaynakça|kaynaklar|literaturverzeichnis|quellen|références|bibliographie|referencias|bibliografía)\s*:?\s*$", re.I)


def document(path, doc):
    """(references, citations, listed numbers): every identifier in the text, and each entry of the reference list."""
    refs, inside, numbers, count = [], False, {}, 0
    for block in doc.blocks:
        if block.kind == "code":
            continue
        raw = _raw(doc, block)
        if block.kind == "heading":
            inside = bool(HEADING.match(block.text.strip()))
            count = 0
            continue
        for offset, part, number in _entries(block, raw, inside):
            count += 1
            ref = Ref(path, block.line + offset, "", "text", doc.lines)
            ref.text = " ".join(plaintext.inline(part).split()) if doc.raw else " ".join(part.split())
            fill(ref, part)
            if inside:
                ref.kind = "entry"
                numbers[number or (str(count) if block.kind == "item" and block.cells and re.match(r"\d", block.cells[0]) else "")] = ref
                split_entry(ref)
                refs.append(ref)
            elif ref.has_identifier():
                refs += _each(ref, part, block, offset, doc)
    return refs, {k: v for k, v in numbers.items() if k}


def _raw(doc, block):
    if doc.lines is None or doc.path.suffix.lower() not in plaintext.MARKDOWN:
        return block.text
    return "\n".join(doc.lines[block.line - 1:block.line + block.text.count("\n")])


def _entries(block, raw, inside):
    """Splits a reference list that is one paragraph into its entries."""
    rows = raw.split("\n")
    marks = [i for i, row in enumerate(rows) if re.match(r"\s*(?:\[\^?[\w-]{1,20}\]:?|\(?\d{1,3}[.)])\s+\S", row)]
    if inside and len(marks) >= 1:
        for i, start in enumerate(marks):
            end = marks[i + 1] if i + 1 < len(marks) else len(rows)
            part = "\n".join(rows[start:end])
            number = re.match(r"\s*(?:\[\^?([\w-]{1,20})\]:?|\(?(\d{1,3})[.)])", part)
            yield start, part[number.end():], number.group(1) or number.group(2)
    elif inside and len(rows) > 1 and block.kind in ("text", "quote"):
        starts = _starts(rows)
        for start, end in zip(starts, [*starts[1:], len(rows)]):
            yield start, "\n".join(rows[start:end]), ""
    else:
        yield 0, raw, ""


_YEAR = re.compile(r"(?<![\d/.:-])(?:1[89]\d\d|20\d\d)[a-z]?(?![\d/:-])|\b(?:in press|forthcoming|n\.d\.|baskıda)")
# "Lopez, M.", "Lopez M,", "M. Lopez,", "Lopez, Maria.", "World Health Organization. (2020)"
AUTHOR = re.compile(r"\s*(?:[^\W\d_][\w'\u2019-]+(?:\s+[\w'\u2019-]+){0,2},\s+(?:[^\W\d_a-z]\.|[^\W\d_a-z][\w'\u2019-]+[.,&]?\s)|[^\W\d_a-z][\w'\u2019-]+\s[^\W\d_a-z]{1,3}[,.]|(?:[^\W\d_a-z]\.[\s-]?){1,3}[^\W\d_a-z][\w'\u2019-]+|[^\W\d_a-z][^.\n]{3,90}\.?\s\()")


def _starts(rows):
    """The lines on which an entry begins, in a list without empty lines, numbers, or bullets: pasted from Word or a chat."""
    bare = [DOI.sub(" ", URL.sub(" ", row)) for row in rows]
    has = [bool(_YEAR.search(b)) for b in bare]
    named = [bool(DOI.search(row)) for row in rows]
    starts, year, doi = [0], has[0], named[0]
    for i in range(1, len(rows)):
        fresh = AUTHOR.match(rows[i]) and (year or doi) and (has[i] or i + 1 < len(rows) and has[i + 1] and not AUTHOR.match(rows[i + 1]))
        if fresh or named[i] and doi and not URL.match(rows[i].strip()):
            starts.append(i)
            year, doi = has[i], named[i]
        else:
            year, doi = year or has[i], doi or named[i]
    return starts


def _each(ref, part, block, offset, doc):
    """A paragraph can hold several identifiers: one reference for each of them."""
    found, seen = [], set()
    for name, pattern in (("doi", DOI), ("arxiv", ARXIV_NEW), ("arxiv", ARXIV_OLD), ("pmid", PMID), ("isbn", ISBN), ("rfc", RFC)):
        for match in pattern.finditer(part):
            one = Ref(ref.path, block.line + offset + part.count("\n", 0, match.start()), "", "text", doc.lines)
            fill(one, match.group())
            value = getattr(one, name)
            if value and (name, value) not in seen:
                seen.add((name, value))
                # The words of the same line, up to the identifier, may hold the title.
                row = part[part.rfind("\n", 0, match.start()) + 1:]
                one.text = " ".join(plaintext.inline(row.split("\n")[0]).split())
                found.append(one)
    return found


def split_entry(ref):
    """The year, and the quoted title when there is one. Free text is otherwise compared as a whole."""
    years = re.findall(r"(?<![\d/.:-])(1[89]\d\d|20\d\d)(?![\d/:-])", URL.sub(" ", DOI.sub(" ", ref.text)))
    in_brackets = re.search(r"\((1[89]\d\d|20\d\d)[a-z]?\)", ref.text)
    ref.year = in_brackets.group(1) if in_brackets else years[-1] if len(set(years)) == 1 else ""
    quoted = re.search(r"[\u201c\"]([^\u201c\u201d\"]{15,300})[\u201d\"]", ref.text)
    ref.title = quoted.group(1).strip(" ,.") if quoted else ""


def citations(doc):
    """{key: line} of \\cite{...} and [@key], and {number: line} of [12]."""
    keys, numbers = {}, {}
    if doc.path.suffix.lower() == ".tex":
        for number, row in enumerate(doc.lines, 1):
            row = re.sub(r"(?<!\\)%.*", "", row)
            for match in re.finditer(r"\\(?:[A-Za-z]*cite[A-Za-z]*|nocite)\*?(?:\s*\[[^\]]*\]){0,2}\s*\{([^{}]*)\}", row):
                for key in match.group(1).split(","):
                    if key.strip():
                        keys.setdefault(key.strip(), number)
        return keys, numbers
    inside = False
    for block in doc.blocks:
        if block.kind == "heading":
            inside = bool(HEADING.match(block.text.strip()))
        if block.kind in ("code", "heading") or inside:
            continue
        raw = re.sub(r"`[^`]*`", lambda m: " " * len(m.group()), _raw(doc, block))
        for match in re.finditer(r"(?<![\w.@/])@([A-Za-z0-9_][\w:.#$%&+?<>~/-]*\w)(?=[\];,\s.)]|$)", raw):
            before = raw[:match.start()]
            if before.rfind("[") > before.rfind("]") and not re.match(r"[^\[\]\n]*\]\(", raw[match.end():]):  # [@name](address) is a person
                keys.setdefault(match.group(1), block.line + raw.count("\n", 0, match.start()))
        for match in re.finditer(r"(?<![\w\])])\s?\[(\d{1,3}(?:\s?[,;\u2013-]\s?\d{1,3})*)\](?![(:\[])", raw):
            for piece in re.split(r"[,;]", match.group(1)):
                ends = [int(n) for n in re.findall(r"\d+", piece)]
                for value in range(ends[0], ends[-1] + 1) if len(ends) == 2 and 0 < ends[1] - ends[0] < 60 else ends:
                    numbers.setdefault(str(value), block.line + raw.count("\n", 0, match.start()))
    return keys, numbers
