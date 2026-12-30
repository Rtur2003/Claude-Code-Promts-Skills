"""Asks the public registries about identifiers: doi.org, Crossref, DataCite, arXiv, PubMed, Open Library, RFC Editor.

Each function returns {identifier: Record, MISSING, or Unknown(reason)}. One request at a time for each host, with a pause between them.
Standard library only.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ElementTree
from urllib.parse import quote, urlsplit

MISSING = "missing"
GROUP = re.compile(r"\b(collaborations?|consortium|team|group|developers|project|community)\b", re.I)
AGENT = "reference-check/4.0 (Python urllib)"
# Seconds between two requests to a host. Sources: the terms of each service, listed in references/registries.md.
PATIENCE = {"export.arxiv.org": 90}  # seconds; it took 44 for three ids on 30 December 2026, others answer within a few
PAUSE = {"api.crossref.org": 1.1, "export.arxiv.org": 3.1, "eutils.ncbi.nlm.nih.gov": 0.4, "openlibrary.org": 1.1, "api.datacite.org": 0.3, "doi.org": 0.5, "www.rfc-editor.org": 0.5}
LAST = {}
MAILTO = ""  # only what the user passes with --mailto
FIELDS = "DOI,title,subtitle,original-title,author,editor,issued,published-print,updated-by,type"


class Unknown(str):
    """The registry gave no answer; the text says why."""


class Record:
    def __init__(self, source, title="", authors=(), year="", titles=(), notices=(), doi="", obsoleted=(), comment=""):
        self.source, self.title, self.authors, self.year, self.doi = source, title, [a for a in authors if a.strip()], str(year or ""), doi
        self.titles = [t for t in (title, *titles) if t]
        self.notices, self.obsoleted, self.comment = list(notices), list(obsoleted), comment


def fetch(url):
    """(status, body). Raises OSError when there is no answer. The tests replace this function."""
    host = urlsplit(url).netloc
    for attempt in range(3):
        wait = LAST.get(host, 0) + PAUSE.get(host, 1) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json, application/atom+xml, */*;q=0.5"}), timeout=PATIENCE.get(host, 30)) as answer:
                return answer.status, answer.read(20_000_000)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                return error.code, error.read(2000)
            delay = error.headers.get("Retry-After", "")
            time.sleep(min(int(delay) if delay.isdigit() else 5 * (attempt + 1), 30))
        except http.client.HTTPException as error:
            raise OSError(str(error) or "broken answer") from None
        finally:
            LAST[host] = time.monotonic()
    raise OSError("no answer")


def ask(url):
    """The decoded JSON, MISSING for 404, or Unknown."""
    host = urlsplit(url).netloc
    try:
        status, body = fetch(url)
    except OSError as error:
        reason = getattr(error, "reason", None) or error
        return Unknown(f"{host} did not answer ({reason})")
    if status == 404:
        return MISSING
    if status != 200:
        return Unknown(f"{host} answered HTTP {status}")
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        return Unknown(f"{host} sent something that is not JSON")


def chunks(items, size):
    items = list(items)
    return [items[i:i + size] for i in range(0, len(items), size)]


def agencies(dois):
    """{doi: 'Crossref', 'DataCite', ..., MISSING, or Unknown} from doi.org."""
    result = {}
    groups = chunks([d for d in dois if "," not in d], 20) + [[d] for d in dois if "," in d]
    for group in groups:
        answer = ask("https://doi.org/doiRA/" + ",".join(quote(d, safe="/:;()._-") for d in group))
        if isinstance(answer, Unknown) or not isinstance(answer, list):
            result.update(dict.fromkeys(group, answer if isinstance(answer, Unknown) else Unknown("doi.org gave an unexpected answer")))
            continue
        told = {str(a.get("DOI", "")).lower(): a for a in answer if isinstance(a, dict)}
        for position, doi in enumerate(group):
            item = told.get(doi.lower()) or (answer[position] if len(answer) == len(group) else {})
            state = str(item.get("status", ""))
            result[doi] = item["RA"] if item.get("RA") else MISSING if "does not exist" in state or "Invalid" in state else Unknown(f"doi.org says: {state or 'nothing'}")
    return result


def _mail(mark):
    return f"{mark}mailto={quote(MAILTO)}" if MAILTO else ""


def crossref(dois):
    result = {}
    simple = [d for d in dois if not re.search(r"[,:\s]", d)]
    for group in chunks(simple, 20):
        if len(group) == 1:
            continue
        answer = ask("https://api.crossref.org/works?filter=" + ",".join("doi:" + quote(d, safe="/().;_-") for d in group) + f"&rows={len(group)}&select={FIELDS}" + _mail("&"))
        if isinstance(answer, dict):
            for item in answer.get("message", {}).get("items", []):
                found = next((d for d in group if d.lower() == str(item.get("DOI", "")).lower()), None)
                if found:
                    result[found] = work(item)
        elif isinstance(answer, Unknown):
            result.update(dict.fromkeys(group, answer))
    for doi in dois:
        if doi not in result:
            answer = ask("https://api.crossref.org/works/" + quote(doi, safe="") + _mail("?"))
            result[doi] = work(answer.get("message", {})) if isinstance(answer, dict) else answer
    return result


def search(text):
    """Up to five Crossref records that are most like a reference without an identifier."""
    answer = ask("https://api.crossref.org/works?query.bibliographic=" + quote(text[:400]) + f"&rows=5&select={FIELDS}" + _mail("&"))
    return [work(i) for i in answer.get("message", {}).get("items", [])] if isinstance(answer, dict) else answer if isinstance(answer, Unknown) else []


def work(item):
    def first(name):
        value = item.get(name)
        return [str(v) for v in value if v] if isinstance(value, list) else [str(value)] if value else []

    title = (first("title") or [""])[0]
    people = [str(a.get("family") or a.get("name") or "") for name in ("author", "editor") for a in item.get(name) or [] if isinstance(a, dict)]
    years = []
    for name in ("issued", "published-print"):
        try:
            years.append(str(item[name]["date-parts"][0][0] or ""))
        except (KeyError, IndexError, TypeError):
            pass
    notices = [(str(u.get("type", "")).lower(), str(u.get("DOI", "")), str((u.get("updated") or {}).get("date-time", ""))[:10]) for u in item.get("updated-by") or [] if isinstance(u, dict)]
    record = Record("Crossref", title, people, years[0] if years else "", [f"{title}: {s}" for s in first("subtitle")] + first("original-title") + first("title")[1:], notices, str(item.get("DOI", "")))
    record.years = {y for y in years if y}
    return record


def datacite(dois):
    result = {}
    for doi in dois:
        answer = ask("https://api.datacite.org/dois/" + quote(doi, safe="/"))
        if not isinstance(answer, dict):
            result[doi] = answer
            continue
        data = (answer.get("data") or {}).get("attributes") or {}
        titles = [str(t.get("title", "")) for t in data.get("titles") or [] if isinstance(t, dict)] or [""]
        result[doi] = Record("DataCite", titles[0], [str(c.get("familyName") or c.get("name") or "") for c in data.get("creators") or []], data.get("publicationYear"), titles[1:], doi=doi)
    return result


ATOM, ARXIV = "{http://www.w3.org/2005/Atom}", "{http://arxiv.org/schemas/atom}"


def last_name(name):
    """The last word, or all of "LIGO Scientific Collaboration"."""
    words = name.split()
    return " ".join(words) if words and GROUP.search(words[-1]) else words[-1] if words else ""


def arxiv(ids):
    result = {}
    waiting = chunks(ids, 50)
    while waiting:
        group = waiting.pop(0)
        problem, entries = "", []
        try:
            status, body = fetch(f"https://export.arxiv.org/api/query?max_results={len(group)}&id_list=" + ",".join(quote(i, safe="/.") for i in group))
            if b"<!ENTITY" in body or b"<!DOCTYPE" in body:
                raise OSError("unexpected answer")
            if status not in (200, 400):
                raise OSError(f"HTTP {status}")
            entries = list(ElementTree.fromstring(body).iter(ATOM + "entry"))
        except (OSError, ElementTree.ParseError) as error:
            result.update(dict.fromkeys(group, Unknown(f"export.arxiv.org did not answer ({getattr(error, 'reason', None) or error})")))
            continue
        # One malformed id turns the whole answer into a single entry "Error", which says nothing about the other ids.
        if status == 400 or any("/api/errors" in entry.findtext(ATOM + "id", "") for entry in entries):
            problem = " ".join(entries[0].findtext(ATOM + "summary", "").split()) if entries else f"HTTP {status}"
            if len(group) > 1:
                waiting += [[i] for i in group]
            else:
                result[group[0]] = MISSING if "incorrect id" in problem else Unknown(f"export.arxiv.org says: {problem or 'error'}")
            continue
        for entry in entries:
            number = re.sub(r"^.*?/abs/|v\d+$", "", entry.findtext(ATOM + "id", "").strip())
            found = next((i for i in group if i.lower() == number.lower() or i.split("/")[-1] == number.split("/")[-1]), None)
            if found:
                result[found] = Record("arXiv", " ".join(entry.findtext(ATOM + "title", "").split()), [last_name(a.findtext(ATOM + "name", "")) for a in entry.iter(ATOM + "author")],
                                       entry.findtext(ATOM + "published", "")[:4], comment=entry.findtext(ARXIV + "comment", ""))
        for number in group:  # an unknown id is left out of the answer, without an error
            result.setdefault(number, MISSING)
    return result


def pubmed(ids):
    result = {}
    for group in chunks(ids, 100):
        answer = ask("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&retmode=json&id=" + ",".join(group))
        data = answer.get("result", {}) if isinstance(answer, dict) else None
        for number in group:
            item = data.get(number) if data is not None else None
            if data is None:
                result[number] = answer if isinstance(answer, Unknown) else Unknown("eutils.ncbi.nlm.nih.gov gave an unexpected answer")
            elif not item:
                result[number] = Unknown("PubMed left this id out of its answer")
            elif item.get("error"):
                result[number] = MISSING
            else:
                kinds = [str(k).lower() for k in item.get("pubtype") or []]
                notices = [("retraction", "", "")] if "retracted publication" in kinds else [("expression_of_concern", "", "")] if "expression of concern" in kinds else []
                people = [" ".join(w for w in str(a.get("name", "")).split() if not re.fullmatch(r"[A-Z]{1,3}", w)) for a in item.get("authors") or []]
                result[number] = Record("PubMed", str(item.get("title", "")).strip("[]."), people, (re.search(r"\d{4}", str(item.get("pubdate", ""))) or [""])[0], notices=notices)
    return result


def books(isbns):
    result = {}
    for group in chunks(isbns, 20):
        answer = ask("https://openlibrary.org/api/books?format=json&jscmd=data&bibkeys=" + ",".join("ISBN:" + i for i in group))
        for number in group:
            if not isinstance(answer, dict):
                result[number] = answer if isinstance(answer, Unknown) else Unknown("openlibrary.org gave an unexpected answer")
                continue
            item = answer.get("ISBN:" + number)
            title = str(item.get("title", "")) if item else ""
            result[number] = Record("Open Library", title, [str(a.get("name", "")).split()[-1] for a in item.get("authors") or [] if str(a.get("name", "")).split()], "",
                                    [f"{title}: {item['subtitle']}"] if item.get("subtitle") else []) if item else MISSING
    return result


def rfcs(numbers):
    result = {}
    for number in numbers:
        answer = ask(f"https://www.rfc-editor.org/rfc/rfc{int(number)}.json")
        if isinstance(answer, dict):
            result[number] = Record("RFC Editor", " ".join(str(answer.get("title", "")).split()), [str(a).split(",")[0].split()[-1] for a in answer.get("authors") or [] if str(a).split(",")[0].split()],
                                    (re.search(r"\d{4}", str(answer.get("pub_date", ""))) or [""])[0], obsoleted=[str(o).strip().replace("RFC", "RFC ").replace("RFC 0", "RFC ") for o in answer.get("obsoleted_by") or [] if str(o).strip()])
        else:
            result[number] = answer
    return result
