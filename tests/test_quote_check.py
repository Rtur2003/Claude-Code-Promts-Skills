"""Tests for plugins/apei-research/skills/quote-check. No network."""

import importlib.util
import io
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write  # noqa: E402

SKILLS = Path(__file__).resolve().parent.parent / "plugins" / "apei-research" / "skills"
HELPERS = ("plaintext", "pvalues", "statparse", "cues", "languages", "figures", "reflist", "refregistries", "specwords", "docpages", "docfacts", "docexports", "lexcode")


def load(skill, script):
    """The other test files of apei-research use this too. Imports a script by path, with the helper modules of its own folder."""
    folder = SKILLS / skill / "scripts"
    for name in HELPERS:
        sys.modules.pop(name, None)
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location(f"{skill.replace('-', '_')}_{script}", folder / f"{script}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(folder))


def docx(path, *paragraphs):
    """A Word file with (style, text) paragraphs; text may hold ready XML runs."""
    body = "".join(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>{text if text.startswith("<w:") else f"<w:r><w:t>{text}</w:t></w:r>"}</w:p>' for style, text in paragraphs)
    data = f'<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", data)
    Path(path).write_bytes(buffer.getvalue())


tool = load("quote-check", "check_quotes")
plaintext, figures = tool.plaintext, tool.figures
INTERVIEW = """# Interview 3 with Maria Lopez

Interviewer: How did the launch go?

Maria Lopez: Honestly, we didn’t expect it. The launch cost us 1.2 million euros, and only 48 of 160
stores had stock on day one. I don't think the product is unsafe, but I would not ship it again with-
out a second test.

Interviewer: Would you call the project a failure?

Maria Lopez: Revenue fell by 12.46 percent in the first quarter, from 82 to 71.8 million. It was a disappointment, however we learned a lot.

Jan Novak: We fixed the supply chain in March 2024. Um, you know, it was hard work for everybody.
"""


class Base(TempCase):
    def check(self, draft, *args, sources=None, name="draft.md"):
        write(self.root, {f"src/{k}": v for k, v in (sources or {"interview-3.md": INTERVIEW}).items()})
        write(self.root, {name: draft})
        return call_main(tool, self.root / name, "--sources", self.root / "src", *args)

    def rules(self, output):
        return sorted(line.split("[")[1].split("]")[0] for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))


class Quotes(Base):
    def test_verbatim_in_other_typography(self):
        for quote in ('"We didn\'t expect it. The launch cost us 1.2 million euros"', "\u201cI would not ship it again without a second test\u201d", "\u201eonly 48 of 160 stores had stock on day one\u201c", '"[W]e fixed the supply chain in March 2024."',
                      "\u00abThe launch cost us 1.2 million euros \u2026 on day one\u00bb", '"The launch cost us [the company] 1.2 million euros"', '"only 48 of\n160 stores **had stock** on day one"'):
            code, output = self.check(f"One of them said: {quote}\n", "--quotes")
            self.assertEqual((code, self.rules(output)), (0, []), f"{quote}\n{output}")

    def test_changes_are_shown(self):
        for quote, rule, part in (("we fixed the supply chain in April 2024", "altered-quote", "[source: March -> draft: April]"), ("I would never ship it again without a second test", "altered-quote", "[source: not -> draft: never]"),
                                  ("only 48 of 160 stores had stock", None, ""), ("only 84 of 160 stores had stock on day one", "altered-quote", "48"), ("The launch cost us 1.2 billion euros", "altered-quote", "million"),
                                  ("I would ship it again without a second test", "silent-cut", "not"), ("only 48 of 160 shops had stock on day one", "altered-quote", "stores"), ("we fixed the suply chain in March 2024", "quote-spelling", "supply")):
            output = self.check(f'She said: "{quote}."\n', "--quotes")[1]
            self.assertEqual(self.rules(output), [rule] if rule else [], output)
            self.assertIn(part, output)

    def test_invented_quotation(self):
        code, output = self.check('"The customers have been telling us this for years and nobody listened," one manager said.\n', "--quotes")
        self.assertEqual((code, self.rules(output)), (1, ["quote-not-found"]))

    def test_own_labels_and_titles_are_no_high_finding(self):
        code, output = self.check('We call this the "launch first and test it later" pattern. It is in "The Mythical Man Month Of Launches" too. A "smart" move.\n', "--quotes")
        self.assertEqual((code, self.rules(output)), (0, ["quote-not-found", "title-not-found"]))

    def test_speaker(self):
        self.assertEqual(self.rules(self.check('"We fixed the supply chain in March 2024," said Maria Lopez.\n', "--quotes")[1]), ["wrong-speaker"])
        self.assertEqual(self.rules(self.check('"We fixed the supply chain in March 2024," said Jan Novak.\n', "--quotes")[1]), [])
        words = '"We fixed the supply chain in March 2024."'
        for form in ("{}: %s", "**{}:** %s", "%s \u2014 {}", "%s \u2013 {}, team lead", "%s ({})", "%s ({}, 2024)", "> %s\n> \u2014 {}"):
            with self.subTest(form=form):
                draft = form % words
                self.assertEqual(self.rules(self.check(draft.format("Maria Lopez") + "\n", "--quotes")[1]), ["wrong-speaker"])
                self.assertEqual(self.rules(self.check(draft.format("Jan Novak") + "\n", "--quotes")[1]), [])
        for draft in (f"{words} \u2014 Lopez, however, disagreed.", f"{words} (Lopez, however, disagreed)", f"A question for Lopez: {words}"):
            with self.subTest(draft=draft):
                output = self.check(draft + "\n", "--quotes")[1]
                self.assertEqual(self.rules(output), [])
                self.assertIn("For 1 quotation the draft names no speaker that the script recognizes", output)

    def test_one_person_with_two_labels(self):
        talk = {"talk.txt": "DAVID CARROLL: Welcome to the show about space travel for everybody.\n\nCARROLL: We really had to repair the panel by hand outside.\n\nNOVAK: Nobody had trained for that at all before.\n\n"
                            "JOHN SMITH: The budget was gone by the end of June.\n\nJANE SMITH: The budget came back in the autumn of that year.\n\nCARROLL: So we did it twice and it worked.\n\nNOVAK: That is the short version of it.\n"}
        words = '"We really had to repair the panel by hand outside."'
        for name in ("David Carroll", "Carroll", "Dr. Carroll", "DAVID CARROLL"):
            for form in ("{}: %s", "%s ({})", "%s said {}."):
                self.assertEqual(self.rules(self.check((form % words).format(name) + "\n", "--quotes", sources=talk)[1]), [], form + name)
        self.assertEqual(self.rules(self.check(f"{words} said Novak.\n", "--quotes", sources=talk)[1]), ["wrong-speaker"])
        budget = '"The budget was gone by the end of June," said {}.\n'
        self.assertEqual(self.rules(self.check(budget.format("Jane Smith"), "--quotes", sources=talk)[1]), ["wrong-speaker"])
        for name in ("John Smith", "J. Smith", "Smith"):
            self.assertEqual(self.rules(self.check(budget.format(name), "--quotes", sources=talk)[1]), [], name)

    def test_words_in_front_of_a_colon_that_are_no_people(self):
        notes = "Quote: the museum was hard to find behind the market.\n\nSupport: the visitor says it was worth the way.\n\nQuote: the mirror room is just gorgeous in the evening.\n\nSupport: the end of the tour disappoints most people.\n"
        talk = "VISITOR: The mirror room is just gorgeous in the evening.\n\nGUIDE: Thank you for coming on such a day.\n\nVISITOR: Overall it was worth it for that alone.\n\nGUIDE: Come back in the spring.\n"
        sources = {"notes.md": notes, "talk.txt": talk}
        self.assertEqual(self.rules(self.check('Quote: "Overall it was worth it for that alone."\n', "--quotes", sources=sources)[1]), [])
        self.assertEqual(self.rules(self.check('Guide: "Overall it was worth it for that alone."\n', "--quotes", sources=sources)[1]), ["wrong-speaker"])

    def test_meaning_that_a_cut_changes(self):
        self.assertEqual(self.rules(self.check('"It was a disappointment ... we learned a lot," she said.\n', "--quotes")[1]), ["cut-changes-meaning"])
        self.assertEqual(self.rules(self.check('"The product is unsafe, but I would not ship it again," she said.\n', "--quotes")[1]), ["negation-before-quote"])
        self.assertEqual(self.rules(self.check('She does not think that "the product is unsafe, but I would not ship it again".\n', "--quotes")[1]), [])

    def test_filler_words(self):
        self.assertEqual(self.rules(self.check('"In March 2024. It was hard work for everybody," he said.\n', "--quotes")[1]), ["cleaned-quote"])

    def test_source_of_the_words(self):
        sources = {"interview-3.md": INTERVIEW, "memo.md": "# Memo\n\nThe budget is closed until further notice from the board.\n"}
        for draft, rule in (("“The budget is closed until further notice” ([interview](src/interview-3.md)).", ["wrong-source"]), ("“The budget is closed until further notice”[^1].\n\n[^1]: Interview, src/interview-3.md", ["wrong-source"]),
                            ("“The budget is closed until further notice” ([memo](src/memo.md)).", []), ("“The budget is closed until further notice” (see https://example.org/x).", []),
                            ("As the CDC [says](https://example.org/report): “the rate has gone up in all states since then”.", ["source-missing"])):
            self.assertEqual(self.rules(self.check(draft + "\n", "--quotes", sources=sources)[1]), rule, draft)

    def test_same_words_in_two_sources(self):
        text = "The budget is closed until further notice.\n"
        self.assertEqual(self.rules(self.check("“The budget is closed until further notice.”\n", sources={"a.txt": text, "b.txt": text})[1]), ["ambiguous-quote"])


class Figures(Base):
    def test_supported(self):
        for text in ("It cost €1.2 million.", "Revenue fell by 12.5%.", "Revenue fell 12.46 per cent.", "48 of 160 stores had stock.", "From 82 to 71.8 million.", "Fixed in March 2024.", "In 2024 it was fixed.", "It is in Table 3, section 4.2, and version 2.1 [12].",
                     "Nearly half a page in COVID-19 and GPT-4 times.", "Kosten: 1,2 Millionen Euro.", "Ciro yüzde 12,5 düştü."):
            code, output = self.check(text + "\n", "--figures")
            self.assertEqual(self.rules(output), [], f"{text}\n{output}")

    def test_derived_is_listed_not_hidden(self):
        output = self.check("30% of the stores had stock on day one.\n", "--figures")[1]
        self.assertEqual(self.rules(output), [])
        self.assertIn("30% = 48 of 160", output)
        output = self.check("In all, 400 responses came in.\n", "--figures", sources={"survey.csv": "region,responses\nNorth,120\nSouth,80\nWest,200\n"})[1]
        self.assertIn("400 = total of column 'responses'", output)

    def test_unsupported(self):
        for text, rule in (("77% of the managers agree.", "unsupported-figure"), ("The launch cost us 1.2 billion euros.", "figure-differs"), ("Fixed on 5 May 2023.", "unsupported-date"), ("Fixed in 2019.", "unsupported-figure"), ("Revenue fell by 12.4%.", "rounding")):
            self.assertEqual(self.rules(self.check(text + "\n", "--figures")[1]), [rule], text)

    def test_number_words_in_the_source(self):
        found = figures.scan("about fifteen thousand people, three hundred and fifty shops, twenty-three days, two and a half years", source=True)
        self.assertEqual([int(f.values[0][0] * 10) for f in found], [150000, 3500, 230, 25])

    def test_readings_of_a_number(self):
        for text, expected in (("1.234,56", [1234.56]), ("1,234.56", [1234.56]), ("1,234", [1234]), ("1.234", [1.234, 1234]), ("12,5", [12.5]), ("12 000", [12000])):
            self.assertEqual([float(v) for v, _ in figures.parse_number(text)], expected, text)

    def test_raw_data_does_not_support_every_number(self):
        table = "id,value\n" + "".join(f"{i},{i % 97}\n" for i in range(1500))
        self.assertEqual(self.rules(self.check("77 shops have closed.\n", "--figures", sources={"raw.csv": table})[1]), ["unsupported-figure"])


class Files(Base):
    def test_word_and_captions(self):
        (self.root / "src").mkdir()
        docx(self.root / "src" / "ses kaydı.docx", ("Normal", "Bu ürün <w:del/>".replace("<w:del/>", "") + "geçen yıl hiç satılmadı."), ("Normal", "<w:r><w:t>We never saw </w:t></w:r><w:del><w:r><w:delText>all of </w:delText></w:r></w:del><w:r><w:t>the final numbers for May.</w:t></w:r>"))
        write(self.root, {"src/call.vtt": "WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\n<v Ann>The new door is far too\n\n00:00:04.000 --> 00:00:06.000\n<v Ann>heavy for my mother.\n"})
        docx(self.root / "taslak metin.docx", ("Heading1", "Rapor"), ("Normal", "\u201cBu ürün geçen yıl hiç satılmadı\u201d dedi. \u201cWe never saw the final numbers for May,\u201d he said. \u201cThe new door is far too heavy for my mother,\u201d said Ann."))
        code, output = call_main(tool, self.root / "taslak metin.docx", "--sources", self.root / "src")
        self.assertEqual((code, self.rules(output)), (0, []), output)
        self.assertIn("3 verbatim", output)

    def test_page_furniture_of_pdftotext(self):
        page = "Annual report 2024\n\nThe committee has decided {0}\n{1}\n\f"
        text = page.format("to close", "11") + "Annual report 2024\n\nthe northern office by the end of June.\n12\n\f" + page.format("nothing", "13") + page.format("more", "14")
        self.assertEqual(self.rules(self.check('It "has decided to close the northern office by the end of June".\n', "--quotes", sources={"report.txt": text})[1]), [])

    def test_not_checked(self):
        self.assertEqual(call_main(tool, self.root / "none.md", "--sources", self.root / "src")[0], 2)
        code, output = self.check("Plain text without any claim.\n")
        self.assertEqual(code, 2)
        code, output = self.check('He said: "The rate has gone up in all the states since then."\n', sources={"a.md": "Nothing of interest here.\n", "report.pdf": "%PDF"})
        self.assertEqual(code, 2)
        self.assertIn("pdftotext", output)
        self.assertIn("could not be read, so it may be there", output)

    def test_refuses_xml_entities(self):
        (self.root / "src").mkdir()
        with zipfile.ZipFile(self.root / "src" / "a.docx", "w") as archive:
            archive.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY a "b">]><x/>')
        with self.assertRaises(plaintext.DocError):
            plaintext.read(self.root / "src" / "a.docx")

    def test_signs_and_tables_of_latex(self):
        text = "\\begin{document}\nWe had $\\chi^2(1) \\leq 3$ and 5\\,\\% \\chinook.\n\\begin{tabular}{l@{\\hspace{1cm}}c}\nA \\& B & \\textbf{3.4} \\\\ \\hline\n\\end{tabular}\nRock \\& roll.\n\\end{document}\n"
        blocks = [(b.kind, b.text.strip(), b.line) for b in plaintext.parse(text, ".tex")]
        self.assertIn(("row", "A & B | 3.4", 4), blocks)
        self.assertIn("χ^2(1) ≤3", blocks[0][1])
        self.assertEqual(blocks[-1], ("text", "Rock & roll.", 6))

    def test_formats(self):
        write(self.root, {"a.html": "<head><title>T</title></head><script>no()</script><h2>Head</h2><p>One <b>two</b><br>three</p><blockquote>Said so</blockquote><table><tr><td>a<td>b</tr></table>", "b.tex": "\\begin{document}\n\\section{Intro}\n``Quoted text'' % comment\n\\cite{x}\n\\end{document}\n",
                                "c.srt": "1\n00:00:01,000 --> 00:00:02,000\nHello &amp; bye\n", "d.json": '{"n": [{"text": "A\\u00e9"}, {"count": 12}]}'})
        self.assertEqual([(b.kind, b.text) for b in plaintext.read(self.root / "a.html").blocks], [("heading", "Head"), ("text", "One two"), ("text", "three"), ("quote", "Said so"), ("row", "a | b")])
        self.assertEqual([(b.kind, b.text.strip(), b.line) for b in plaintext.read(self.root / "b.tex").blocks], [("heading", "Intro", 2), ("text", "\u201cQuoted text\u201d", 3)])
        self.assertEqual([(b.text, b.line) for b in plaintext.read(self.root / "c.srt").blocks], [("Hello & bye", 3)])
        self.assertEqual([b.text for b in plaintext.read(self.root / "d.json").blocks], ["A\u00e9", "count 12"])


class Tables(Base):
    CSV = {"results.csv": "Dataset,Accuracy,Loss\nMNIST,91.4,0.21\nCIFAR,88.2,0.4\nSVHN,90.1,0.3\n"}

    def test_a_right_number_from_the_wrong_row_or_column(self):
        for draft, rule in (("Mean accuracy was 91.4% on CIFAR.", "other-row"), ("On MNIST the loss was 91.4.", "other-column")):
            code, output = self.check(draft + "\n", sources=self.CSV)
            self.assertEqual((code, self.rules(output)), (0, [rule]), output)
        self.assertIn("row MNIST, column Accuracy (results.csv:2)", output)

    def test_look_alikes_of_a_wrong_row(self):
        for draft in ("Mean accuracy was 91.4% on MNIST.", "MNIST is the easy one: accuracy was 91.4%, on CIFAR 88.2%.", "The best accuracy was 91.4%.", "On MNIST we got 91.4%. That is more than on CIFAR.", "The best accuracy was 91.4%, CIFAR came last. This was MNIST."):
            self.assertEqual(self.rules(self.check(draft + "\n", sources=self.CSV)[1]), [], draft)

    def test_a_figure_that_a_text_has_too(self):
        both = {**self.CSV, "notes.txt": "CIFAR reached 91.4% in the second run.\n"}
        self.assertEqual(self.rules(self.check("Mean accuracy was 91.4% on CIFAR.\n", sources=both)[1]), [])

    def test_rows_with_two_names(self):
        two = {"r.csv": "Data,Model,Accuracy\nMNIST,Basic,91.4\nCIFAR,Basic,88.2\nCIFAR,Large,93.5\n"}
        self.assertEqual(self.rules(self.check("The Large model beats the 91.4% of the Basic one.\n", sources=two)[1]), [])
        self.assertEqual(self.rules(self.check("Basic reached 91.4% on CIFAR.\n", sources=two)[1]), ["other-row"])

    def test_people_are_no_percentage(self):
        survey = {"survey.csv": "school,teachers,trained\nA,50,12\nB,80,30\nC,60,6\n"}
        self.assertEqual(self.rules(self.check("In school C only 16% were trained.\n", sources=survey)[1]), ["unsupported-figure"])
        output = self.check("In school C only 10% were trained, and 48 people in all three.\n", sources=survey)[1]
        self.assertEqual(self.rules(output), [], output)
        self.assertIn("6 of 60 (survey.csv:4, row C)", output)
        shares = {"survey.csv": "school,trained (%)\nA,20\nB,30\nC,25\n"}
        self.assertEqual(self.rules(self.check("On average 25% were trained at a school.\n", sources=shares)[1]), [])


class Scale(Base):
    def test_other_digits_are_another_figure(self):
        source = {"a.md": "The page waits fifteen steps: 15 min after the first page, the team is paged again.\n"}
        self.assertNotIn("figure-differs", self.rules(self.check("The team page waits after the first page for 150k users.\n", sources=source)[1]))
        source = {"a.md": "The page waits steps for 150 users after the first page of the team.\n"}
        self.assertIn("figure-differs", self.rules(self.check("The team page waits after the first page for 150k users.\n", sources=source)[1]))


class Negation(Base):
    def test_turkish(self):
        for said, written in (("kullanmamıştı", "kullanmıştı"), ("beğenmediler", "beğendiler"), ("kullanmıyorlar", "kullanıyorlar"), ("kullanmayacaklar", "kullanacaklar"), ("kullanmasınlar", "kullansınlar"), ("memnuniyetsizdi", "memnuniyetlidi")):
            for source, draft in ((said, written), (written, said)):
                code, output = self.check(f"Rapora göre \u201cöğretmenlerin yarısı yeni sistemi {draft}\u201d denildi.\n", sources={"r.txt": f"Rapor: öğretmenlerin yarısı yeni sistemi {source}.\n"})
                self.assertEqual((code, self.rules(output)), (1, ["altered-quote"]), f"{source} {draft}\n{output}")

    def test_other_endings_stay_a_matter_of_spelling(self):
        for source, draft in (("kullanıyorlar", "kullanıyorlardı"), ("kullanmadılar", "kullanmadıkları"), ("çalışmalarında", "çalışmalarını")):
            self.assertEqual(self.check(f"Rapora göre \u201cöğretmenlerin yarısı yeni sistemi {draft}\u201d denildi.\n", sources={"r.txt": f"Rapor: öğretmenlerin yarısı yeni sistemi {source}.\n"})[0], 0, source)


class Speakers(Base):
    MARIA = "Interviewer: How was it?\n\nMaria Lopez: The team was exhausted, and nobody slept that week.\n"
    ALI = "Interviewer: How was it?\n\nAli Yıldız: We were fine, and I liked the work a lot.\n"

    def test_one_answer_in_each_file(self):
        draft = '"The team was exhausted, and nobody slept that week," said {}.\n'
        self.assertEqual(self.rules(self.check(draft.format("Ali Yıldız"), sources={"maria.txt": self.MARIA, "ali.txt": self.ALI})[1]), ["wrong-speaker"])
        self.assertEqual(self.rules(self.check(draft.format("Maria Lopez"), sources={"maria.txt": self.MARIA, "ali.txt": self.ALI})[1]), [])

    def test_labels_that_are_no_people(self):
        article = "Date: 3 March\n\nSource: our own notes\n\nThe team was exhausted, and nobody slept that week.\n\nNote: More later.\n"
        output = self.check('"The team was exhausted, and nobody slept that week," said Ali Yıldız.\n', sources={"a.txt": article})[1]
        self.assertEqual(self.rules(output), [])
        self.assertIn("Who said it was not checked for 1 quotation:", output)


if __name__ == "__main__":
    unittest.main()
