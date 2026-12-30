#!/usr/bin/env python3
"""Asks the registries whether cited works exist, are what the reference says, and have not been retracted.

    check_references.py                       every .bib, .ris, CSL-JSON, .tex, .md, and .docx file under the current directory
    check_references.py paper.tex refs.bib    these files
    check_references.py --list                what would be sent, and the checks that need no network
    check_references.py --base main           only references that this branch added or changed

DOIs are looked up at doi.org, Crossref, and DataCite; arXiv ids at arXiv; PubMed ids at NCBI; ISBNs at Open Library; RFC numbers at the
RFC Editor. A structured reference without an identifier is searched at Crossref by author, title, and year; --no-search turns that off.
Without a network: ISBN check digits, impossible arXiv ids, duplicate entries and keys, works that are cited but not listed, and the reverse.
Privacy: identifiers and, for the search, the text of the reference are sent. No contact address, unless you pass --mailto.
Exit code: 0 = nothing HIGH, 1 = HIGH finding, 2 = a registry could not be asked, or there was no reference to check.
Standard library only.
"""

import argparse
import datetime
import difflib
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402
import plaintext  # noqa: E402
import reflist  # noqa: E402
import refregistries as registries  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
LISTS = {".bib", ".ris", ".json"}
DOCUMENTS = {".md", ".markdown", ".mdx", ".qmd", ".rmd", ".rst", ".txt", ".tex", ".docx", ".html", ".htm"}
NOT_SEARCHED = {"misc", "online", "software", "manual", "webpage", "unpublished", "electronic", "www", "phdthesis", "mastersthesis", "thesis", "patent", "booklet", "dataset", "elec", "comp", "icomm", "text", "entry", "techreport", "report", "rprt"}
GONE = {"retraction": "retracted", "withdrawal": "withdrawn", "removal": "removed", "partial_retraction": "partly retracted"}


def main():
    parser = argparse.ArgumentParser(description="Checks that cited works exist, match their reference, and are not retracted.")
    parser.add_argument("paths", nargs="*", default=["."], help="files or folders (default: current directory)")
    parser.add_argument("--base", metavar="REF", help="only references that this branch added or changed since it left REF")
    parser.add_argument("--list", action="store_true", help="show what would be sent and to whom, and run only the checks that need no network")
    parser.add_argument("--no-search", action="store_true", help="do not search Crossref for references without an identifier")
    parser.add_argument("--mailto", metavar="ADDRESS", default="", help="contact address for Crossref's faster pool; sent to Crossref only")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("reference-check", "reference")
    registries.MAILTO = args.mailto
    refs, cites, numbered, listed = [], {}, [], {}
    for path, name in files(args, report):
        try:
            read(path, name, report, refs, cites, numbered, listed)
        except (plaintext.DocError, reflist.BibError) as error:
            report.skip(name, str(error))
    structure(report, refs, cites, numbered, listed)
    if args.base:
        refs = changed(args, report, refs)
    offline(report, refs)
    if args.list:
        plan(report, refs, args)
        report.checked = max(report.checked, len(refs))
        return report.finish(args)
    lookup(report, refs, args)
    return report.finish(args)


def files(args, report):
    for given in map(Path, args.paths):
        if given.is_file():
            yield given, str(given)
        elif given.is_dir():
            for name in apei_report.walk(given, args.exclude):
                suffix = Path(name).suffix.lower()
                if suffix in LISTS | DOCUMENTS and not re.search(r"(^|/)(package(-lock)?|tsconfig[^/]*|composer)\.json$", name):
                    yield given / name, name if str(given) == "." else (given / name).as_posix()
        else:
            report.skip(given, "does not exist")


def read(path, name, report, refs, cites, numbered, listed):
    suffix = path.suffix.lower()
    if suffix in LISTS:
        text = apei_report.read_text(path)
        if text is None:
            report.skip(name, "cannot be read as text")
            return
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if suffix == ".json":
            if '"title"' not in text or not re.search(r'"(?:issued|DOI|author)"', text):
                return
            try:
                found = reflist.csl(name, text)
            except (ValueError, RecursionError, AttributeError):
                return
            refs += found or []
            return
        found, problems = (reflist.bibtex if suffix == ".bib" else reflist.ris)(name, text)
        for line, message in problems:
            report.add(HIGH, "broken-entry", name, line, f"{message[0].upper()}{message[1:]}.", allow_in=text.split("\n"))
        refs += found
        for ref in found:
            listed.setdefault(name, {}).setdefault(ref.key, []).append(ref)
        return
    if path.stat().st_size > 5_000_000 and suffix != ".docx":
        report.skip(name, "larger than 5 MB", incomplete=False)
        return
    document = plaintext.read(path)
    found, numbers = reflist.document(name, document)
    refs += found
    if document.lines is None:
        return
    keys, used = reflist.citations(document)
    for key, line in keys.items():
        cites.setdefault(key, (name, line, document.lines))
    if suffix == ".tex":
        for match in re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^{}]+)\}", document.raw):
            listed.setdefault(name, {}).setdefault(match.group(1).strip(), [])
    if numbers:
        numbered.append((name, document, numbers, used))


def key_of(text):
    """Letters and digits only, without accents, markup, or a "RETRACTED:" in front, for comparing titles."""
    text = re.sub(r"<[^<>]{1,40}>|\$[^$]*\$|&[a-z]+;", " ", text)
    text = unicodedata.normalize("NFKD", text).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("ß", "ss").replace("ø", "o").replace("ł", "l").replace("æ", "ae").replace("ı", "i")
    text = re.sub(r"^\W*(?:retracted|withdrawn|retraction)(?: article| paper)?\W+", "", text)
    return " ".join(re.findall(r"\w+", text))


# without a network

def structure(report, refs, cites, numbered, listed):
    """Duplicate keys and entries, cited but not listed, listed but not cited."""
    for name, entries in listed.items():
        works = defaultdict(list)
        for key, found in entries.items():
            if len(found) > 1 and key:
                report.add(HIGH, "duplicate-key", name, found[1].line, f"The key {key} is defined twice (first on line {found[0].line}). BibTeX stops with an error or uses the first entry only.", allow_in=found[1].lines)
            for ref in found:
                if ref.doi:
                    works["doi " + ref.doi.lower()].append(ref)
                elif len(ref.title) > 15:
                    works[key_of(ref.title) + " " + ref.year + " " + key_of(ref.fields.get("volume", "") + ref.fields.get("pages", "") + ref.fields.get("edition", ""))].append(ref)
        for group in works.values():
            different = [r for r in group if r.key != group[0].key]
            titles = [key_of(r.title) for r in group]
            other = next((r for r in group[1:] if group[0].doi and min(len(titles[0]), len(key_of(r.title))) > 8 and likeness(titles[0], key_of(r.title)) < 0.55 and not same_work(group[0], r)), None)
            if other:
                report.add(HIGH, "same-doi", name, other.line, f"{other.name} and {group[0].name} (line {group[0].line}) are two different works with the same DOI {other.doi}: \"{apei_report.one_line(other.title, 80)}\" and \"{apei_report.one_line(group[0].title, 80)}\". One of the two DOIs is wrong. Look up both titles; do not delete an entry.", allow_in=other.lines)
            elif different and not (len({key_of(r.title) for r in group}) == len(group) and all(r.kind in ("inbook", "incollection") for r in group)):
                report.add(MEDIUM, "duplicate-entry", name, different[0].line, f"{different[0].name} is the same work as {group[0].name} on line {group[0].line}. It will be listed twice; keep one and change the citations.", allow_in=different[0].lines)
    if listed and cites and "*" not in cites:
        known = {key for entries in listed.values() for key in entries}
        lower = {k.lower(): k for k in known}
        wanted = [k for k, (name, _, _) in cites.items() if name.endswith(".tex") or looks_like_key(k, known)]
        citing = {cites[k][0] for k in wanted if k.lower() in lower}
        wanted = [k for k in wanted if cites[k][0].endswith(".tex") or cites[k][0] in citing]  # a page that cites no known key thanks people
        absent = [k for k in wanted if k.lower() not in lower]
        elsewhere = len(absent) >= 10 and len(absent) > 0.3 * len(wanted)
        if elsewhere:
            report.skip(", ".join(list(listed)[:3]), f"{len(absent)} of {len(wanted)} cited keys are in none of the bibliography files that were read ({', '.join(absent[:4])}, ...). Their file is probably somewhere else: pass it too")
        for key, (name, line, lines) in cites.items():
            if elsewhere or key in known or re.search(r"[#\\]", key) or key not in wanted:
                continue
            if name.endswith(".tex") and key.lower() in lower:
                report.add(MEDIUM, "key-case", name, line, f"{key} is cited, the entry is called {lower[key.lower()]}. BibTeX accepts that, biber and Pandoc do not.", allow_in=lines)
                continue
            close = lower.get(key.lower()) or next(iter(difflib.get_close_matches(key, known, 1, 0.85)), "")
            report.add(HIGH, "cited-not-listed", name, line, f"{key} is cited, but no entry has this key." + (f" Did you mean {close}?" if close else " The text will show a question mark or the bare key."), allow_in=lines)
        for name, entries in listed.items():
            used = {k.lower() for k in cites}
            unused = [k for k in entries if k and k.lower() not in used and entries[k]]
            if unused and len(unused) <= 0.6 * len(entries):  # more than that: a shared bibliography, not a leftover
                report.add(LOW, "listed-not-cited", name, entries[unused[0]][0].line, f"{len(unused)} of {len(entries)} entries are not cited in the files that were read: {', '.join(unused[:8])}{' and more' if len(unused) > 8 else ''}.")
    for name, document, numbers, used in numbered:
        digits = {n for n in numbers if n.isdigit()}
        if not used or len(digits) < 2:
            continue
        top = max(map(int, digits))
        for number, line in used.items():
            if number not in digits and int(number) <= 3 * top + 10:
                report.add(HIGH, "cited-not-listed", name, line, f"[{number}] is cited, but the reference list has no entry {number} (it ends at {top}).", allow_in=document.lines)
        unused = sorted(digits - set(used), key=int)
        if unused and len(unused) < len(digits):
            report.add(LOW, "listed-not-cited", name, numbers[unused[0]].line, f"Entries that the text never cites: {', '.join(unused[:12])}{' and more' if len(unused) > 12 else ''}.")


def same_work(a, b):
    """A translation or a chapter can have another title, but then author and year are the same."""
    return bool(a.authors and b.authors and key_of(a.authors[0]) == key_of(b.authors[0]) and a.year == b.year)


def looks_like_key(key, known):
    """In Markdown, [@name] can be a person. A citation key looks like the other keys of the file."""
    return bool(re.search(r"\d", key) and any(re.search(r"\d", k) for k in known))


def offline(report, refs):
    for ref in refs:
        if ref.isbn and issn_ok(ref.isbn):
            report.checked += 1
            report.add(LOW, "issn-not-isbn", ref.path, ref.line, f"{ref.isbn[:4]}-{ref.isbn[4:]} is the ISSN of a journal, not an ISBN. Reference managers export it this way; move it to the issn field.", ref.name, ref.lines)
            ref.isbn = ""
        elif ref.isbn and not isbn_ok(ref.isbn):
            report.checked += 1
            report.add(HIGH, "isbn-checksum", ref.path, ref.line, f"ISBN {ref.isbn} is not valid: {'it has ' + str(len(ref.isbn)) + ' digits' if len(ref.isbn) not in (10, 13) else 'the check digit is wrong'}. Copy it again from the book or the catalog.", ref.name, ref.lines)
            ref.isbn = ""
            ref.fields["bad"] = "isbn"
        if ref.doi and not re.match(r"10\.\d{4,9}/\S+$", ref.doi):
            report.checked += 1
            if re.match(r"(?:\d+\.)*\d+/\S+$", ref.doi):
                report.add(LOW, "handle-not-doi", ref.path, ref.line, f"{ref.doi} is a Handle, not a DOI, so the link that a style builds from it does not work. Move it to the url field: https://hdl.handle.net/{ref.doi}", ref.name, ref.lines)
                ref.doi = ""
                continue
            report.add(HIGH, "bad-doi", ref.path, ref.line, f"\"{ref.doi}\" is not a DOI. A DOI starts with 10., a number, and a slash.", ref.name, ref.lines)
            ref.doi = ""
            ref.fields["bad"] = "doi"
        problem = arxiv_problem(ref.arxiv)
        if problem:
            report.checked += 1
            report.add(HIGH, "impossible-id", ref.path, ref.line, f"arXiv:{ref.arxiv} cannot exist: {problem}.", ref.name, ref.lines)
            ref.arxiv = ""
            ref.fields["bad"] = "arxiv"


def isbn_ok(isbn):
    if len(isbn) == 10 and re.fullmatch(r"\d{9}[\dX]", isbn):
        return sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(isbn)) % 11 == 0
    if len(isbn) == 13 and isbn.isdigit():
        return isbn[:3] in ("978", "979") and sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(isbn)) % 10 == 0
    return False


def issn_ok(number):
    return bool(re.fullmatch(r"\d{7}[\dX]", number)) and sum((8 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(number)) % 11 == 0


def arxiv_problem(number, today=None):
    match = re.fullmatch(r"(\d\d)(\d\d)\.(\d+)", number or "")
    if not match:
        return ""
    today = today or datetime.date.today()
    year, month, digits = 2000 + int(match.group(1)), int(match.group(2)), len(match.group(3))
    if not 1 <= month <= 12:
        return f"{number[:4]} is not a year and month"
    if (year, month) < (2007, 4):
        return "ids of this form start in April 2007"
    if (year, month) > (today.year, today.month) and (today + datetime.timedelta(days=2)).strftime("%y%m") < number[:4]:
        return "the month in the id lies in the future"
    if digits != (5 if year >= 2015 else 4):
        return f"ids from {year} have {5 if year >= 2015 else 4} digits after the point"
    return ""


def changed(args, report, refs):
    roots = {Path(p) if Path(p).is_dir() else Path(p).parent for p in args.paths}
    keep = []
    for root in roots:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this ref")
            return []
        files = {(root / n).as_posix() if str(root) != "." else n: set(lines) for n, lines in added.items()}
        by_file = defaultdict(list)
        for ref in refs:
            by_file[Path(ref.path).as_posix()].append(ref)
        for name, group in by_file.items():
            starts = sorted({r.line for r in group})
            for ref in group:
                after = next((s for s in starts if s > ref.line), ref.line + 40)
                if any(ref.line <= n < after for n in files.get(name, ())) and ref not in keep:
                    keep.append(ref)
    return keep


def plan(report, refs, args):
    sent = defaultdict(list)
    for ref in refs:
        for name, host in (("doi", "doi.org, then api.crossref.org or api.datacite.org"), ("arxiv", "export.arxiv.org"), ("pmid", "eutils.ncbi.nlm.nih.gov"), ("isbn", "openlibrary.org"), ("rfc", "www.rfc-editor.org")):
            if getattr(ref, name):
                sent[host].append(getattr(ref, name))
        if searchable(ref) and not args.no_search:
            sent["api.crossref.org (search by the text of the entry)"].append(sent_text(ref))
        elif (ref.doi or ref.isbn) and ref.fields.get("booktitle") and not args.no_search:
            sent["api.crossref.org (search by the text of the entry, only if its DOI or ISBN turns out to be that of the whole book)"].append(sent_text(ref))
    rows = ["WOULD BE SENT (nothing was sent now):"]
    for host, values in sent.items():
        values = sorted(set(values))
        rows += [f"  {host}: {len(values)}", *(f"    {v}" for v in values[:200])]
    report.note("\n".join(rows) if sent else "No identifier to look up.")
    left = [r for r in refs if left_out(r) or args.no_search and searchable(r)]
    if left:
        report.note(f"WOULD NOT BE LOOKED UP ({len(left)}): lines " + ", ".join(f"{r.path}:{r.line}" for r in left[:30]) + (" and more" if len(left) > 30 else ""))


def searchable(ref):
    """Whether Crossref can be asked for a reference without an identifier."""
    if ref.has_identifier() or ref.fields.get("bad"):
        return False
    if not ref.own:  # one entry of a list in a document: journal articles, chapters, and books, not web pages
        return ref.kind == "entry" and bool(ref.year) and not ref.url and len(ref.text.split()) >= 7
    return ref.kind.lower() not in NOT_SEARCHED and len(ref.title.split()) >= 3 and bool(ref.authors)


def sent_text(ref):
    """What a search sends: the entry, never the text around it."""
    return " ".join(ref.text.split())[:400]


def left_out(ref):
    """An entry that no registry here can answer for: a web page, software, a thesis, a report, or one that is too short to search."""
    if not ref.own and (ref.kind != "entry" or not ref.year and not reflist.AUTHOR.match(ref.text)):
        return False  # a list of links under "Further reading"
    return not ref.has_identifier() and not ref.fields.get("bad") and not searchable(ref) and len(ref.text.split()) >= 3 \
        and not apei_report.allow_reason(ref.lines or [], ref.line)


# with the registries

def lookup(report, refs, args):
    def values(name):
        return sorted({getattr(r, name) for r in refs if getattr(r, name)})

    dois = values("doi")
    agency = registries.agencies(dois) if dois else {}
    works = {d: a for d, a in agency.items() if a == registries.MISSING or isinstance(a, registries.Unknown)}
    details = {**registries.crossref([d for d in dois if agency[d] == "Crossref"]), **registries.datacite([d for d in dois if agency[d] == "DataCite"])}
    works.update({d: a for d, a in details.items() if a != registries.MISSING})  # doi.org knows it, so it exists
    tables = {"doi": works}
    for name, ask in (("arxiv", registries.arxiv), ("pmid", registries.pubmed), ("isbn", registries.books), ("rfc", registries.rfcs)):
        found = values(name)
        tables[name] = ask(found) if found else {}
    silent, elsewhere = defaultdict(list), defaultdict(int)
    for ref in refs:
        asked, books, confirmed = [n for n in ("doi", "arxiv", "pmid", "isbn", "rfc") if getattr(ref, n)], 0, 0
        for name in asked:
            value = getattr(ref, name)
            answer = tables[name].get(value)
            if answer is None:
                elsewhere[agency.get(value, "another agency")] += 1
                report.checked += 1
                continue
            if isinstance(answer, registries.Unknown):
                silent[str(answer)].append(ref)
                continue
            report.checked += 1
            of_a_book = judge(report, ref, name, value, answer, len(asked))
            books += bool(of_a_book)
            confirmed += not of_a_book and answer != registries.MISSING
        # The number of the book says nothing about the chapter, so the chapter is searched like a work without a number.
        if not asked and searchable(ref) or books and not confirmed:
            if args.no_search:
                silent["its number is that of the whole book, and --no-search is set" if books else "it has no identifier, and --no-search is set"].append(ref)
            else:
                without_identifier(report, ref, silent)
    for reason, group in silent.items():
        for ref in group:
            report.skip(f"{ref.path}:{ref.line} {ref.name}", reason)
    left = defaultdict(list)
    for ref in refs:
        if left_out(ref):
            left[ref.path].append(ref.line)
    for path, lines in left.items():
        report.skip(path, f"{len(lines)} entr{'y' if len(lines) == 1 else 'ies'} without an identifier not looked up, because the registries hardly know web pages, software, theses, and reports: line{'s' if len(lines) > 1 else ''} "
                          f"{', '.join(map(str, lines[:20]))}{' and more' if len(lines) > 20 else ''}. Open each one yourself; `apei-allow: seen on <date>` on its line settles it")
    for name, count in elsewhere.items():
        report.note(f"{count} DOI registered at {name}: it exists; title and retraction were not checked.")
    if not report.checked and not refs and not args.base:
        report.skip(", ".join(map(str, args.paths)), "no reference found")


NAMES = {"doi": "DOI ", "arxiv": "arXiv:", "pmid": "PubMed id ", "isbn": "ISBN ", "rfc": "RFC "}


def judge(report, ref, name, value, answer, asked):
    shown = NAMES[name] + value

    def add(severity, rule, message, evidence=""):
        report.add(severity, rule, ref.path, ref.line, message, evidence, ref.lines)

    if answer == registries.MISSING:
        if name == "isbn":
            add(LOW, "isbn-unknown", f"Open Library does not know {shown}. The check digit is right, and its catalog is not complete: look in a national library catalog.", ref.name)
        else:
            where = {"doi": "doi.org", "arxiv": "arXiv", "pmid": "PubMed", "rfc": "the RFC Editor"}[name]
            add(HIGH, "not-found", f"{shown} does not exist at {where}. Look the work up by its title before you correct the number; the work itself may be invented.", ref.name)
        return
    return verdict(add, ref, answer, shown, name)


def verdict(add, ref, record, shown, name):
    """Compares the reference with the record, and reports retractions. True when the number is that of the book around the work."""
    source = record.source
    aware = re.search(r"retract|withdrawn", f"{ref.title} {ref.text} {ref.fields.get('note', '')}", re.I)
    kinds = [n for n in record.notices if n[0] in GONE]
    flagged = re.match(r"\W*(retracted|withdrawn)\b", record.title, re.I)
    if kinds or flagged:
        kind, doi, date = kinds[0] if kinds else (flagged.group(1).lower(), "", "")
        text = f"{shown} was {GONE.get(kind, kind)}" + (f" on {date}" if date else "") + (f" (notice: {doi})" if doi else "") + "."
        add(LOW if aware else HIGH, "retracted", text + (" The reference says so." if aware else " Do not rest a claim on it. If you cite it as an example, say that it is retracted."), record.title)
    elif any(n[0] == "expression_of_concern" for n in record.notices):
        add(MEDIUM, "expression-of-concern", f"The journal published an expression of concern about {shown}. Read it before you rely on the work.", record.title)
    if name == "arxiv" and re.search(r"\bwithdrawn\b", record.comment, re.I):
        add(MEDIUM, "withdrawn", f"{shown}: the authors' comment says it is withdrawn.", record.comment)
    if record.obsoleted:
        add(LOW, "rfc-obsolete", f"{shown} is obsoleted by {', '.join(record.obsoleted[:4])}. Cite the newer one unless you mean the old text.", record.title)
    if not record.title:
        return
    likeness, comparable = title_match(ref, record)
    if not comparable:
        return
    if likeness < 0.55 and name == "doi" and "/zenodo." in shown.lower() and same_software(ref, record):
        likeness = 0.55
    mine = [key_of(a) for a in ref.authors if key_of(a) and key_of(a) != "others"] if ref.own else []
    text = f" {key_of(ref.text)} "
    names = [repaired(a, mine or text.split()) for a in record.authors if key_of(a)]
    first_known = bool(names) and (any(same_name(names[0], m) for m in mine) if mine else f" {names[0]} " in text or names[0].split()[-1] in text.split())
    any_known = first_known or bool(mine and any(same_name(n, m) for n in names for m in mine[:1]))
    # Asked before the likeness counts: "Handbook of X: a chapter" is like "Handbook of X", and that proves nothing.
    if name in ("doi", "isbn") and key_of(ref.title) not in map(key_of, record.titles) and of_the_book(ref, record):
        if name == "doi":
            add(LOW, "title-differs", f"{shown} belongs to the whole book, \"{apei_report.one_line(record.title, 120)}\", not to this chapter. Use the DOI of the chapter if it has one.", ref.title or ref.text)
        return True
    if likeness < 0.55:
        severity = MEDIUM if any_known or name == "isbn" else HIGH
        add(severity, "wrong-work", f"{shown} belongs to another work: \"{apei_report.one_line(record.title, 120)}\"" + (f" by {record.authors[0]}" + (" and others" if len(record.authors) > 1 else "") if record.authors else "") +
            f" ({source}). The reference says: \"{apei_report.one_line(ref.title or ref.text, 120)}\". One of the two is wrong.")
        return
    if likeness < 0.85:
        add(LOW, "title-differs", f"{source} has another title for {shown}: \"{apei_report.one_line(record.title, 140)}\".", ref.title or ref.text)
    if name == "isbn":
        return
    groups = names and any(registries.GROUP.search(a) for a in (record.authors[0], *ref.authors[:1]))
    if groups and mine and not any_known:
        add(LOW, "author-order", f"{source} names {record.authors[0]} first for {shown}, the reference {ref.authors[0]}. One of them is a group, so compare the lists yourself.", ref.text)
    elif names and (mine or not ref.own) and not any_known and (mine or len(ref.text.split()) > 8):
        add(MEDIUM, "author-mismatch", f"{source} names {', '.join(record.authors[:3])}{' and others' if len(record.authors) > 3 else ''} as authors of {shown}. The first author is not in the reference.", ref.text)
    elif mine and names and not first_known:
        add(LOW, "author-order", f"The first author of {shown} is {record.authors[0]}, whom the reference does not name.", ref.text)
    if ref.year and record.year:
        years = [int(y) for y in getattr(record, "years", {record.year}) if y.isdigit()] or [int(record.year)]
        gap = min((abs(int(ref.year) - y) for y in years), default=0)
        if name in ("arxiv", "rfc") and int(ref.year) >= years[0] and gap <= 5:
            return  # the year of the later journal version
        if gap >= 1 and source == "DataCite" and int(ref.year) < min(years):
            add(LOW, "year-differs", f"{source} dates {shown} to {record.year}, the reference to {ref.year}. A DOI for all versions of software or data carries the year of the newest one.", record.title)
        elif gap > 1:
            add(MEDIUM, "year-mismatch", f"{source} dates {shown} to {record.year}, the reference to {ref.year}.", record.title)
        elif gap == 1:
            add(LOW, "year-differs", f"{source} dates {shown} to {record.year}, the reference to {ref.year}. Online and print often differ by a year.", record.title)


def same_name(a, b):
    return a == b or a.split()[-1] == b.split()[-1] or a in b.split() or b in a.split() or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def of_the_book(ref, record):
    """A chapter or a paper in proceedings is often given with the number of the volume around it. Titles of volumes
    share most of their words, so they have to be the same, up to a subtitle, and must not differ in a number."""
    bare = lambda title: re.sub(r"^(?:the|a|an) ", "", key_of(title))
    book = bare(reflist.plain(ref.fields.get("booktitle", "")))
    for title in map(bare, record.titles if book else ()):
        short, long = sorted((book, title), key=len)
        digits = [set(re.findall(r"\d+", t)) for t in (book, title)]
        if (short == long or len(short.split()) >= 3 and long.startswith(short + " ")) and (digits[0] == digits[1] or not all(digits)):
            return True
    return False


def repaired(author, known):
    """The name for comparing. A letter that the registry itself lost ("N\ufffdd\ufffdlec") fits any letter."""
    if "\ufffd" in author:
        pattern = r"\w{1,2}".join(re.escape(key_of(part)) for part in re.split("\ufffd+", author))
        return next((k for k in known if re.fullmatch(pattern, k)), key_of(author))
    return key_of(author)


def same_software(ref, record):
    """Zenodo names a release "owner/repository: v1.2", and the reference names the program."""
    for one, others in ((record.title, [ref.title or ref.text]), (ref.title, record.titles)):
        match = re.match(r"[\w.-]+/([\w.-]+)", one)
        if match and len(key_of(match.group(1))) >= 4 and any(f" {key_of(match.group(1))} " in f" {key_of(o)} " for o in others):
            return True
    return False


def title_match(ref, record):
    """(likeness from 0 to 1, whether the reference holds a title that can be compared)."""
    wanted = key_of(ref.title)
    if len(wanted.split()) >= 2:
        return max(likeness(wanted, key_of(t)) for t in record.titles), True
    if ref.own or ref.kind != "entry":
        return 1, False
    words = set(key_of(reflist.URL.sub(" ", reflist.DOI.sub(" ", ref.text))).split())
    if len(words) < 6:
        return 1, False
    best = 0
    for title in record.titles:
        long = [w for w in key_of(title).split() if len(w) > 3]
        if len(long) >= 2:
            best = max(best, sum(w in words for w in long) / len(long))
        else:
            return 1, False
    return best, True


def likeness(a, b):
    if a == b:
        return 1
    short, long = sorted((a, b), key=len)
    if len(short.split()) >= 3 and (long.startswith(short) or short in long and len(short) > 25):
        return 0.95  # the subtitle or a series name is missing
    return max(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio(), difflib.SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", ""), autojunk=False).ratio())


def inside(title, text):
    """How much of a title stands in the text of an entry, word after word: 1 for all of it."""
    words = title.split()
    if len(words) < 3:
        return 1.0 if len(title) >= 8 and f" {title} " in text else 0.0
    if f" {title} " in text:
        return 1.0
    return difflib.SequenceMatcher(None, words, text.split(), autojunk=False).find_longest_match().size / len(words)


def without_identifier(report, ref, silent):
    """Searches Crossref for a work without an identifier. Not found is a reason to look, never proof."""
    found = registries.search(sent_text(ref))
    if isinstance(found, registries.Unknown):
        silent[str(found)].append(ref)
        return
    report.checked += 1

    def add(severity, rule, message, evidence=""):
        report.add(severity, rule, ref.path, ref.line, message, evidence, ref.lines)

    mine, text = [key_of(a) for a in ref.authors if key_of(a)], f" {key_of(ref.text)} "
    best, score, copies = None, 0, set()
    for record in found:
        if ref.title:
            value = max((likeness(key_of(ref.title), key_of(t)) for t in record.titles), default=0)
        else:
            value = max((inside(key_of(t), text) for t in record.titles), default=0)
        known = any(same_name(key_of(a), m) for a in record.authors if key_of(a) for m in mine[:3]) if mine else any(f" {key_of(a)} " in text for a in record.authors[:3] if key_of(a))
        value -= 0 if known else 0.12
        if value >= 0.8:
            copies.add(record.doi)
        if ref.year and ref.year in getattr(record, "years", ()):
            value += 0.05
        if value > score:
            best, score = record, value
    if best is None or score < 0.8:
        near = f" The closest title is \"{apei_report.one_line(best.title, 100)}\" (DOI {best.doi})." if best and score >= 0.6 else ""
        add(MEDIUM, "no-match", f"Crossref has no work with this title and author.{near} Books, reports, and older or regional journals are often missing there, and so are invented references: find the work itself.", ref.text)
        return
    kinds = [n for n in best.notices if n[0] in GONE]
    if kinds:
        add(HIGH, "retracted", f"This work was {GONE[kinds[0][0]]}" + (f" on {kinds[0][2]}" if kinds[0][2] else "") + f" (DOI {best.doi}). Do not rest a claim on it.", best.title)
    if len(copies) > 1:
        add(LOW, "add-doi", f"Crossref has {len(copies)} records with this title ({', '.join(sorted(copies)[:3])}), for example a preprint, a reprint, or a copy that someone else registered. Take the DOI from the publisher's page.", best.title)
    else:
        add(LOW, "add-doi", f"Crossref has this work as DOI {best.doi}. Add it, so that readers and checks find the right one.", best.title)


if __name__ == "__main__":
    apei_report.run(main)
