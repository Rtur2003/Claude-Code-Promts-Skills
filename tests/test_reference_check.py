"""Tests for plugins/apei-research/skills/reference-check. No network: the registries are stubs with the answer shapes of the real ones."""

import datetime
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_quote_check import docx, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("reference-check", "check_references")
reflist, registries = tool.reflist, tool.registries


def crossref(doi, title, family, year, updates=(), subtitle=""):
    return {"DOI": doi.lower(), "title": [title], "subtitle": [subtitle] if subtitle else [], "author": [{"given": "A", "family": f} for f in family.split()], "issued": {"date-parts": [[year, 3]]},
            "updated-by": [{"DOI": "10.1/notice", "type": kind, "source": "retraction-watch", "updated": {"date-time": "2020-02-03T00:00:00Z"}} for kind in updates]}


WORKS = {w["DOI"]: w for w in (
    crossref("10.1234/good.1", "A study of slow reading in primary schools", "Lopez Demir", 2019), crossref("10.1234/gone.2", "RETRACTED: Fast reading cures everything", "Fake", 2015, ["correction", "retraction"]),
    crossref("10.1234/doubt.3", "Measuring attention with a stopwatch", "Novak", 2018, ["expression_of_concern"]), crossref("10.1234/other_4", "Deep sea fish of the northern Atlantic", "Haddock", 2001),
    crossref("10.1234/sub.5", "Reading rooms", "Weiß", 2020, subtitle="a history of quiet places"))}
ARXIV = '''<?xml version='1.0' encoding='UTF-8'?><feed xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns="http://www.w3.org/2005/Atom">{}</feed>'''
ENTRY = "<entry><id>http://arxiv.org/abs/{}v2</id><title>{}</title><published>{}-05-01T00:00:00Z</published><author><name>Ada {}</name></author>{}</entry>"
PAPERS = {"1706.03762": ENTRY.format("1706.03762", "Attention Is All\n  You Need", 2017, "Vaswani", ""), "2001.00001": ENTRY.format("2001.00001", "A flawed proof of everything", 2020, "Smith", "<arxiv:comment>This paper is withdrawn by the author</arxiv:comment>")}


def answer(url):
    """What the registries send, by address."""
    url = unquote(url)
    host, rest = url.split("/")[2], url.split("/", 3)[3]
    if host == "doi.org":
        found = []
        for doi in rest.removeprefix("doiRA/").split(","):
            agency = "Crossref" if doi.lower() in WORKS else "DataCite" if doi.startswith("10.5281") else "mEDRA" if doi.startswith("10.7777") else ""
            found.append({"DOI": doi, "RA": agency} if agency else {"DOI": doi, "status": "DOI does not exist"})
        return 200, json.dumps(found)
    if host == "api.crossref.org":
        if "query.bibliographic" in rest:
            return 200, json.dumps({"message": {"items": [WORKS["10.1234/good.1"], WORKS["10.1234/gone.2"]]}})
        if "filter=" in rest:
            wanted = [f.removeprefix("doi:").lower() for f in rest.split("filter=")[1].split("&")[0].split(",")]
            return 200, json.dumps({"message": {"items": [WORKS[d] for d in wanted if d in WORKS]}})
        doi = rest.removeprefix("works/").lower()
        return (200, json.dumps({"message": WORKS[doi]})) if doi in WORKS else (404, "Resource not found.")
    if host == "api.datacite.org":
        return 200, json.dumps({"data": {"attributes": {"titles": [{"title": "Reading speed dataset"}], "creators": [{"name": "Lopez, Ana", "familyName": "Lopez"}], "publicationYear": 2021}}})
    if host == "export.arxiv.org":
        return 200, ARXIV.format("".join(PAPERS.get(i, "") for i in rest.split("id_list=")[1].split(",")))
    if host == "eutils.ncbi.nlm.nih.gov":
        result = {"uids": []}
        for number in rest.split("&id=")[1].split(","):
            result[number] = {"uid": number, "title": "Vaccines and nothing else.", "authors": [{"name": "Wakefield AJ"}], "pubdate": "1998 Feb 28", "pubtype": ["Journal Article", "Retracted Publication"]} if number == "9500320" else {"uid": number, "error": "cannot get document summary"}
        return 200, json.dumps({"result": result})
    if host == "openlibrary.org":
        return 200, json.dumps({f"ISBN:{i}": {"title": "Slow reading", "authors": [{"name": "John Miedema"}]} for i in ["9780980200447"] if i in rest})
    if host == "www.rfc-editor.org":
        return (200, json.dumps({"title": " Hypertext Transfer Protocol -- HTTP/1.1 ", "authors": ["R. Fielding"], "pub_date": "June 1999", "obsoleted_by": ["RFC7230", "RFC7231"]})) if "rfc2616." in rest else (404, "")
    raise AssertionError(url)


class Base(TempCase):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.fetch, registries.fetch = registries.fetch, self.stub
        self.addCleanup(setattr, registries, "fetch", self.fetch)

    def stub(self, url):
        self.asked.append(url)
        status, body = answer(url)
        return status, body.encode()

    def check(self, files, *args):
        write(self.root, files)
        return call_main(tool, self.root, *args)

    def rules(self, output):
        return sorted(line.split("[")[1].split("]")[0] for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))


def entry(key="a", kind="article", **fields):
    return f"@{kind}{{{key},\n" + "".join(f"  {k} = {{{v}}},\n" for k, v in fields.items()) + "}\n"


GOOD = {"title": "A Study of {Slow} Reading in Primary Schools", "author": "Lopez, Ana and Demir, Can", "year": "2019", "doi": "10.1234/good.1"}


class Registries(Base):
    def test_a_correct_reference_is_quiet(self):
        code, output = self.check({"refs.bib": entry(**GOOD) + entry("b", title="Attention is All you Need", author="Ada Vaswani", year="2017", eprint="1706.03762", archiveprefix="arXiv")
                                   + entry("c", title="Reading Rooms: A History of Quiet Places", author="Wei{\\ss}, Eva", year="2021", doi="https://doi.org/10.1234/SUB.5") + entry("d", kind="book", title="Slow reading", author="Miedema, John", isbn="978-0-9802004-4-7")})
        self.assertEqual((code, self.rules(output)), (0, ["year-differs"]), output)

    def test_findings(self):
        for fields, code, rule in (
                ({"doi": "10.1234/invented.9"}, 1, "not-found"), ({"doi": "10.1234/other\\_4"}, 1, "wrong-work"), ({"doi": "10.1234/gone.2", "title": "Fast reading cures everything", "author": "Fake, F", "year": "2015"}, 1, "retracted"),
                ({"doi": "10.1234/doubt.3", "title": "Measuring attention with a stopwatch", "author": "Novak, J", "year": "2018"}, 0, "expression-of-concern"), ({"year": "2012"}, 0, "year-mismatch"), ({"author": "Somebody, Else"}, 0, "author-mismatch"),
                ({"doi": "", "eprint": "1706.09999", "archiveprefix": "arXiv"}, 1, "not-found"), ({"doi": "", "eprint": "2001.00001", "archiveprefix": "arXiv", "title": "A flawed proof of everything", "author": "Smith, A", "year": "2020"}, 0, "withdrawn"),
                ({"doi": "", "pmid": "9500320", "title": "Vaccines and nothing else", "author": "Wakefield, A", "year": "1998"}, 1, "retracted"), ({"doi": "", "pmid": "99999999"}, 1, "not-found"), ({"doi": "", "isbn": "9780306406157"}, 0, "isbn-unknown"),
                ({"doi": "10.1234/gone.2", "title": "RETRACTED: Fast reading cures everything", "author": "Fake, F", "year": "2015"}, 0, "retracted")):
            result, output = self.check({"refs.bib": entry(**{k: v for k, v in {**GOOD, **fields}.items() if v})})
            self.assertEqual((result, self.rules(output)), (code, [rule]), f"{fields}\n{output}")

    def test_reference_without_identifier(self):
        bare = {k: v for k, v in GOOD.items() if k != "doi"}
        code, output = self.check({"refs.bib": entry(**bare)})
        self.assertEqual((code, self.rules(output)), (0, ["add-doi"]))
        self.assertIn("10.1234/good.1", output)
        code, output = self.check({"refs.bib": entry(**{**bare, "title": "Neural correlates of imaginary schools", "author": "Nobody, N"})})
        self.assertEqual((code, self.rules(output)), (0, ["no-match"]))
        self.assertEqual(self.check({"refs.bib": entry(**bare)}, "--no-search")[0], 2)

    def test_what_was_not_looked_up_is_no_pass(self):
        bare = {k: v for k, v in GOOD.items() if k != "doi"}
        code, output = self.check({"refs.bib": entry("b", **GOOD) + entry(kind="misc", **bare)})
        self.assertEqual((code, self.rules(output)), (2, []))
        self.assertIn("refs.bib: 1 entry without an identifier not looked up", output)
        self.assertIn("line 7.", output)
        self.assertEqual(self.check({"refs.bib": entry("b", **GOOD) + "% apei-allow: read in the library on 3 May\n" + entry(kind="misc", **bare)})[0], 0)
        output = self.check({"refs.bib": entry("b", **GOOD) + entry(kind="misc", **bare)}, "--list")[1]
        self.assertIn("WOULD NOT BE LOOKED UP (1): lines ", output)

    def test_a_list_without_empty_lines(self):
        """Pasted from Word or a chat: one entry on each line, or an entry on two lines."""
        text = ("# T\n\n## References\n\nLopez, A. and Demir, C. (2019). A study of slow reading in primary schools. Nature. https://doi.org/10.1234/good.1\n"
                "Nguyen, T. (2020). Classroom feedback at scale. Journal of X, 3(1).\nhttps://doi.org/10.1234/invented.9\n"
                "Lopez A, Demir C. A study of slow reading\nin primary schools. Journal of Reading. 2019;3:1-9.\n"
                "Smith, J. (2020). Something plausible about teaching. Journal of X, 3(1).\n")
        code, output = self.check({"a.md": text})
        self.assertEqual((code, self.rules(output)), (1, ["add-doi", "no-match", "not-found"]), output)
        self.assertIn("a.md:6  [not-found]", output)
        self.assertIn("4 references checked", output)
        code, output = self.check({"a.md": "# T\n\n## References\n\n1. Lopez, A. and Demir, C. (2019). A study of slow reading in primary schools. https://doi.org/10.1234/good.1\n2. Smith, J. (2020). Something plausible about teaching. Journal of X, 3(1).\n"})
        self.assertEqual((code, self.rules(output)), (0, ["no-match"]), output)
        self.assertIn("2 references checked", output)

    def test_one_entry_on_several_lines_stays_one(self):
        rows = "Lopez, A., Demir, C., & Novak, J. (2019). A study of\nslow reading in primary schools.\nNature, 521(3), 436-444.\nhttps://doi.org/10.1234/good.1".split("\n")
        self.assertEqual(reflist._starts(rows), [0])
        self.assertEqual(reflist._starts([*rows, "World Bank. (2021). A report.", "M. Rossi, \u201cA thing,\u201d 2010.", "Çelik, Ş. (2020). Okuma."]), [0, 4, 5, 6])

    def test_links_to_read_are_no_references(self):
        code, output = self.check({"refs.bib": entry(**GOOD), "a.md": "# T\n\n## Further reading\n\n- [The guide](https://example.org/guide), a good start\n- The help page of the tool\n"})
        self.assertEqual((code, self.rules(output)), (0, []), output)

    def test_text_references(self):
        text = """# Report

See [A study of slow reading in primary schools](https://doi.org/10.1234/good.1) and RFC 2616.

Also 10.1234/invented.9.

## References

1. Lopez, A. and Demir, C. (2019). A study of slow reading in primary schools. https://doi.org/10.1234/good.1
2. Lopez, A. (2019). A study of slow reading in primary schools. doi:10.1234/other_4.
"""
        code, output = self.check({"rapport été.md": text})
        self.assertEqual((code, self.rules(output)), (1, ["not-found", "rfc-obsolete", "wrong-work"]), output)
        self.assertIn("rapport été.md:5", output)
        self.assertIn("RFC 7230", output)

    def test_one_malformed_arxiv_id_says_nothing_about_the_others(self):
        """The user manual: a malformed id is answered with one entry "Error", whatever else was asked."""
        error = '<entry><id>http://arxiv.org/api/errors#incorrect_id_format_for_x</id><title>Error</title><summary>incorrect id format for x</summary></entry>'

        def stub(url):
            asked = unquote(url).split("id_list=")[1].split(",")
            return 200, ARXIV.format(error if "2001.0000x" in asked else "".join(PAPERS.get(i, "") for i in asked)).encode()
        registries.fetch = stub
        found = registries.arxiv(["1706.03762", "2001.0000x", "2002.09999"])
        self.assertEqual((found["1706.03762"].year, found["2001.0000x"], found["2002.09999"]), ("2017", registries.MISSING, registries.MISSING))

    def test_other_agency_and_dataset(self):
        code, output = self.check({"refs.bib": entry(title="Something in Italian here", author="Rossi, M", year="2010", doi="10.7777/x") + entry("b", title="Reading speed dataset", author="Lopez, Ana", year="2021", doi="10.5281/zenodo.1")})
        self.assertEqual((code, self.rules(output)), (0, []))
        self.assertIn("mEDRA", output)

    def test_no_answer_is_not_a_pass(self):
        def silent(url):
            raise OSError("no route")
        registries.fetch = silent
        code, output = self.check({"refs.bib": entry(**GOOD)})
        self.assertEqual(code, 2)
        self.assertIn("doi.org did not answer (no route)", output)
        registries.fetch = lambda url: (500, b"")
        self.assertEqual(self.check({"refs.bib": entry(**GOOD)})[0], 2)

    def test_crossref_without_the_record_does_not_mean_invented(self):
        registries.fetch = lambda url: (200, json.dumps([{"DOI": "10.1234/x", "RA": "Crossref"}]).encode()) if "doiRA" in url else (404, b"Resource not found.")
        self.assertEqual(self.check({"refs.bib": entry(**{**GOOD, "doi": "10.1234/x"})})[0], 0)

    def test_what_is_sent(self):
        code, output = self.check({"refs.bib": entry(**GOOD) + entry("b", title="A title about secret plans", author="Lopez, Ana", year="2019")}, "--list")
        self.assertEqual((code, self.asked), (0, []))
        self.assertIn("10.1234/good.1", output)
        self.assertIn("secret plans", output)
        self.check({"refs.bib": entry(**GOOD)})
        self.assertFalse([u for u in self.asked if "mailto" in u or "@" in u])
        self.assertNotIn("@", registries.AGENT)


class Offline(Base):
    def test_check_digits_and_ids(self):
        self.assertTrue(all(map(tool.isbn_ok, ("9780980200447", "0306406152", "080442957X"))))
        self.assertFalse(any(map(tool.isbn_ok, ("9780980200448", "0306406153", "978098020044", "1230980200447"))))
        today = datetime.date(2026, 12, 24)
        for number, wrong in (("1706.03762", False), ("0704.0001", False), ("2612.01234", False), ("1713.03762", True), ("1412.12345", True), ("1501.1234", True), ("2703.01234", True), ("0612.1234", True)):
            self.assertEqual(bool(tool.arxiv_problem(number, today)), wrong, number)

    def test_broken_entries(self):
        for text, rule in ((entry(**{**GOOD, "doi": "see the website"}), "bad-doi"), (entry(**{**GOOD, "doi": "20.500.12932/28690"}), "handle-not-doi"), (entry(isbn="978-0-9802004-4-8", title="Slow reading"), "isbn-checksum"), ("@article{a,\n title = {A study} author = {B}\n}\n", "broken-entry"),
                           (entry(**GOOD) + entry(title="Another work about something else"), "duplicate-key"), (entry(**GOOD) + entry("b", **GOOD), "duplicate-entry")):
            self.assertIn(rule, self.rules(self.check({"refs.bib": text}, "--list")[1]), text)

    def test_one_doi_for_two_works(self):
        other = {**GOOD, "title": "Deep sea fish of the northern Atlantic", "author": "Haddock, B", "year": "2001"}
        code, output = self.check({"refs.bib": entry(**GOOD) + entry("b", **other)}, "--list")
        self.assertEqual((code, self.rules(output)), (1, ["same-doi"]), output)
        self.assertIn("do not delete", output)
        translated = {**GOOD, "title": "Eine Untersuchung zum langsamen Lesen"}
        self.assertEqual(self.rules(self.check({"refs.bib": entry(**GOOD) + entry("b", **translated)}, "--list")[1]), ["duplicate-entry"])

    def test_cited_and_listed(self):
        bib = entry("lopez2019", **GOOD) + entry("novak2018", title="Measuring attention", year="2018") + entry("Weiss2020", title="Reading rooms", year="2020")
        code, output = self.check({"refs.bib": bib, "paper.tex": "\\begin{document}\nA \\citep[p.~3]{lopez2019, novak2081}. % \\cite{nothing}\n\\cite{weiss2020}\n\\end{document}\n"}, "--list")
        self.assertEqual((code, self.rules(output)), (1, ["cited-not-listed", "key-case", "listed-not-cited"]))
        self.assertIn("Did you mean novak2018?", output)
        text = "# T\n\nAs shown [1], and later [2, 5].\n\n## References\n\n[1] A. Lopez, One thing, 2019.\n[2] B. Demir, Another thing, 2020.\n[3] C. Novak, A third thing, 2021.\n"
        code, output = self.check({"refs.bib": "", "paper.tex": "", "paper.md": text}, "--list")
        self.assertEqual((code, self.rules(output)), (1, ["cited-not-listed", "listed-not-cited"]))
        self.assertIn("no entry 5", output)

    def test_a_person_in_brackets_is_no_citation(self):
        self.assertEqual(self.rules(self.check({"refs.bib": entry("lopez2019", **GOOD), "a.md": "Thanks to [@octocat] and `[@x2020]`, see [@lopez2019] and [@anna99](https://example.org).\n", "CHANGELOG.md": "Reported by [@bob42].\n"}, "--list")[1]), [])
        self.assertEqual(self.rules(self.check({"a.md": "See [@lopez2019] and [@lopez2091].\n"}, "--list")[1]), ["cited-not-listed"])

    def test_the_bibliography_is_elsewhere(self):
        cites = "".join(f"\\cite{{key{i}}}\n" for i in range(30))
        code, output = self.check({"refs.bib": entry("lopez2019", **GOOD), "a.tex": cites}, "--list")
        self.assertEqual((code, self.rules(output)), (2, []))

    def test_readers(self):
        refs, problems = reflist.bibtex("x", '@string{jr = "Journal of " # {Reading}}\n@comment{@article{no,}}\n@article{k, author = "M{\\"u}ller, J. and {World Health Organization} and Erdo\\u{g}an, A", title = {On {\\\'E}tudes}, journal = jr, year = 1999, pages = "1--2"}')
        self.assertEqual((problems, refs[0].authors, refs[0].title, refs[0].fields["journal"], refs[0].year), ([], ["M\u00fcller", "World Health Organization", "Erdo\u011fan"], "On \u00c9tudes", "Journal of Reading", "1999"))
        refs, _ = reflist.ris("x", "TY  - JOUR\nAU  - Lopez, Ana\nTI  - One thing\nPY  - 2019/03/01\nDO  - https://doi.org/10.1234/a(b)c\nER  - \n")
        self.assertEqual((refs[0].authors, refs[0].doi, refs[0].year), (["Lopez"], "10.1234/a(b)c", "2019"))
        refs = reflist.csl("x", json.dumps([{"id": "a", "title": "One thing", "author": [{"family": "Lopez"}], "issued": {"date-parts": [[2019]]}, "DOI": "10.1234/x"}]))
        self.assertEqual((refs[0].doi, refs[0].year), ("10.1234/x", "2019"))
        for text, doi in (("(10.1016/S0140-6736(97)11096-0).", "10.1016/S0140-6736(97)11096-0"), ("https://doi.org/10.1234/abc](x)", "10.1234/abc"), ("10.1234/abc.pdf;", "10.1234/abc")):
            self.assertEqual(reflist.clean_doi(reflist.DOI.search(text).group()), doi)

    def test_word(self):
        docx(self.root / "a.docx", ("Normal", "Text."), ("Heading1", "References"), ("Normal", "Lopez, A. (2019). A study of slow reading in primary schools. https://doi.org/10.1234/invented.9"))
        self.assertEqual(self.rules(call_main(tool, self.root / "a.docx")[1]), ["not-found"])

    def test_nothing_to_check(self):
        self.assertEqual(self.check({"a.md": "No reference here.\n"})[0], 2)
        self.assertEqual(call_main(tool, self.root / "none.bib")[0], 2)

    def test_base(self):
        write(self.root, {"refs.bib": entry(**{**GOOD, "doi": "10.1234/invented.1"})})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "a")
        code, output = self.check({"refs.bib": entry(**{**GOOD, "doi": "10.1234/invented.1"}) + entry("b", title="New work on something", author="X, Y", doi="10.1234/invented.2")}, "--base", "main")
        self.assertEqual((code, self.rules(output)), (1, ["not-found"]))
        self.assertIn("invented.2", output)
        self.assertEqual(self.check({}, "--base", "nowhere")[0], 2)


if __name__ == "__main__":
    unittest.main()
