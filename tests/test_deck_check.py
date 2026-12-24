"""Tests for plugins/apei-office/skills/deck-check. The decks are built here and invented."""

import json
import sys
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main
from test_workbook_check import REL, load, rels, save

tool = load("deck-check", "check_deck")
figures = load("deck-check", "figures")

HEAD = f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:r="{REL}" xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'
WIDE, HIGH = 9_144_000, 6_858_000


def text_xml(texts, size=1800, link="", extra=""):
    look = f'<a:rPr sz="{size}">' + (f'<a:hlinkClick r:id="{link}"/>' if link else "") + "</a:rPr>"
    return f'<p:txBody><a:bodyPr>{extra}</a:bodyPr>' + "".join(f"<a:p><a:r>{look}<a:t>{escape(t)}</a:t></a:r></a:p>" if t else "<a:p/>" for t in ([texts] if isinstance(texts, str) else texts)) + "</p:txBody>"


def place(x, y, w=2_000_000, h=500_000):
    return f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'


def box(texts, x=500_000, y=1_500_000, w=6_000_000, h=500_000, **more):
    return f'<p:sp><p:nvSpPr><p:cNvPr id="5" name="Box"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr>{place(x, y, w, h)}</p:spPr>{text_xml(texts, **more)}</p:sp>'


def holder(kind, texts, extra=""):
    return f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="{kind}"/><p:cNvSpPr/><p:nvPr><p:ph type="{kind}"/></p:nvPr></p:nvSpPr><p:spPr/>{text_xml(texts, extra=extra)}</p:sp>'


def table(*rows):
    body = "".join('<a:tr h="1">' + "".join(f"<a:tc>{text_xml(c).replace('p:txBody', 'a:txBody')}</a:tc>" for c in row) + "</a:tr>" for row in rows)
    return f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="6" name="Table"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="1" y="1"/><a:ext cx="9" cy="9"/></p:xfrm><a:graphic><a:graphicData><a:tbl>{body}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'


def picture(alt="", decorative=False):
    mark = '<a:extLst><a:ext uri="x"><adec:decorative xmlns:adec="urn:x" val="1"/></a:ext></a:extLst>' if decorative else ""
    return f'<p:pic><p:nvPicPr><p:cNvPr id="7" name="Picture 6" descr="{escape(alt)}">{mark}</p:cNvPr><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill/><p:spPr>{place(9, 9)}</p:spPr></p:pic>'


def pie(values, code="0%", kind="pieChart", name="Share", labels="", categories="ABCDEFG", show='<c:showVal val="1"/><c:showPercent val="0"/>'):
    points = lambda items: "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(items))
    return (f'<c:chartSpace {HEAD}><c:chart><c:plotArea><c:{kind}><c:ser><c:tx><c:strRef><c:strCache>{points([name])}</c:strCache></c:strRef></c:tx><c:dLbls>{labels}{show}</c:dLbls>'
            f'<c:cat><c:strRef><c:strCache>{points(categories[:len(values)])}</c:strCache></c:strRef></c:cat><c:val><c:numRef><c:numCache><c:formatCode>{code}</c:formatCode>{points(values)}</c:numCache></c:numRef></c:val></c:ser></c:{kind}></c:plotArea></c:chart></c:chartSpace>')


CHART = '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="8" name="Chart" descr="Shares of four regions"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="1" y="1"/><a:ext cx="9" cy="9"/></p:xfrm><a:graphic><a:graphicData><c:chart r:id="rId7"/></a:graphicData></a:graphic></p:graphicFrame>'


def slide(title, *shapes, notes="", comments=(), links=(), chart="", hidden=False):
    return {"title": title, "shapes": shapes, "notes": notes, "comments": comments, "links": links, "chart": chart, "hidden": hidden}


def make_pptx(path, slides, first=1, modified="2026-05-01T08:00:00Z", prompt="Click to edit Master title style"):
    parts, listed, main = {}, "", []
    for number, item in enumerate(slides, 1):
        title = holder("title", item["title"]) if item["title"] is not None else ""
        parts[f"ppt/slides/slide{number}.xml"] = f'<p:sld {HEAD}{" show=" + chr(34) + "0" + chr(34) if item["hidden"] else ""}><p:cSld><p:spTree><p:nvGrpSpPr/><p:grpSpPr/>{title}{"".join(item["shapes"])}</p:spTree></p:cSld></p:sld>'
        links = [("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml", ""), *item["links"]]
        if item["notes"]:
            parts[f"ppt/notesSlides/notesSlide{number}.xml"] = f'<p:notes {HEAD}><p:cSld><p:spTree>{holder("body", item["notes"])}</p:spTree></p:cSld></p:notes>'
            links.append(("rId5", "notesSlide", f"../notesSlides/notesSlide{number}.xml", ""))
        if item["comments"]:
            parts[f"ppt/comments/comment{number}.xml"] = f'<p:cmLst {HEAD}>' + "".join(f"<p:cm><p:text>{escape(c)}</p:text></p:cm>" for c in item["comments"]) + "</p:cmLst>"
            links.append(("rId6", "comments", f"../comments/comment{number}.xml", ""))
        if item["chart"]:
            parts[f"ppt/charts/chart{number}.xml"] = item["chart"]
            links.append(("rId7", "chart", f"../charts/chart{number}.xml", ""))
        parts[f"ppt/slides/_rels/slide{number}.xml.rels"] = rels(links)
        main.append((f"rId{number + 10}", "slide", f"slides/slide{number}.xml", ""))
        listed += f'<p:sldId id="{255 + number}" r:id="rId{number + 10}"/>'
    parts["ppt/slideLayouts/slideLayout1.xml"] = f'<p:sldLayout {HEAD}><p:cSld><p:spTree>{holder("title", prompt)}{holder("body", "Click to edit Master text styles")}</p:spTree></p:cSld></p:sldLayout>'
    parts["ppt/presentation.xml"] = f'<p:presentation {HEAD} firstSlideNum="{first}"><p:sldIdLst>{listed}</p:sldIdLst><p:sldSz cx="{WIDE}" cy="{HIGH}"/></p:presentation>'
    parts["ppt/_rels/presentation.xml.rels"] = rels(main)
    parts["docProps/core.xml"] = f'<cp:coreProperties xmlns:cp="urn:c" xmlns:dcterms="urn:d"><dcterms:modified>{modified}</dcterms:modified></cp:coreProperties>'
    parts["_rels/.rels"] = rels([("rId1", "officeDocument", "ppt/presentation.xml", "")])
    return save(path, parts)


class DeckCase(TempCase):
    def check(self, *slides, name="sunum klasörü/deck ş.pptx", args=(), **more):
        """{(severity, rule, slide or '')}"""
        self.code, output = call_main(tool, make_pptx(self.root / name, slides, **more), "--format", "json", *args)
        self.data = json.loads(output)
        self.text = "\n".join(f["message"] + " | " + f["evidence"] for f in self.data["findings"])
        return {(f["severity"], f["rule"], f["path"].partition("#slide ")[2]) for f in self.data["findings"]}


class Figures(DeckCase):
    def test_one_metric_with_two_values(self):
        for one, two in (("Revenue 2025: $4.2M", "Revenue 2025: $4.5M"), ("Annual revenue: 4.2M €", "Annual revenue: 4.9M €"), ("Our annual revenue reached $4.2M in 2025.", "Annual revenue 2025: $4.6 million"), ("Yıllık ciro: 4.200.000 TL", "Yıllık ciro: 4.900.000 TL"), ("Churn rate Q3: 5%", "Q3 churn rate: 7%")):
            found = self.check(slide("Results", box(one)), slide("Results (2/2)", box(two)))
            self.assertEqual((found, self.code), ({("HIGH", "two-values", "2")}, 1), one)
        self.assertIn("is 7% here and 5% on slide 1", self.text)

    def test_a_quarter_behind_the_figure(self):
        self.assertEqual(self.check(slide("Highlights", box("Revenue was $4.2M in Q3")), slide("Sales", box("Revenue reached $4.5M in Q3"))), {("HIGH", "two-values", "2")})
        self.assertEqual(self.check(slide("Highlights", box("Revenue was $4.2M in Q3")), slide("Sales", box("Revenue reached $4.5M in Q4"))), set())

    def test_the_title_names_the_period(self):
        said = slide("Results", box(["Revenue reached $4.5M in Q3 2026 and churn fell to 4.6%"]))
        both = {("MEDIUM", "two-values", "2")}
        self.assertEqual(self.check(slide("Q3 2026 at a glance", box(["Revenue: $4.2M", "Churn: 5.1%"])), said), both)
        self.assertEqual(self.text.count("4.5M"), 1)
        self.assertEqual(self.text.count("4.6%"), 1)
        self.assertEqual(self.check(slide("Q3 2026 results", box("Welcome")), slide("Key figures", box("Revenue: $4.2M")), said), {("MEDIUM", "two-values", "3")})
        for title, one in (("Q2 2026 at a glance", ["Revenue: $4.2M", "Churn: 5.1%"]), ("Overview", ["Revenue: $4.2M"]), ("Q2 and Q3 2026", ["Revenue: $4.2M"]), ("Q3 2026 results, Germany", ["Revenue: $4.2M"]),
                           ("Q3 2026 at a glance", ["Revenue: $4.5M"]), ("Q3 2026 at a glance", ["Revenue 2026: $4.2M"]), ("Q3 2026 at a glance", ["Revenue Q2: $4.2M"])):
            self.assertEqual(self.check(slide(title, box(one)), slide("Q3 2026 results", box("Revenue reached $4.5M in Q3 2026 and churn fell to 4.6%"))), set(), title)

    def test_slides_without_a_title_box(self):
        room = lambda heading, price: slide(None, box(heading, y=100_000), box(price, y=1_000_000, w=2_000_000), box("Avg room price", y=1_550_000, w=2_000_000))
        self.assertEqual(self.check(room("Rooms of families", "$123.12"), room("Rooms of the staff", "$2.54")), {("MEDIUM", "two-values", "2")})
        self.assertEqual(self.check(room("Room prices", "$123.12"), room("Room prices", "$2.54")), {("HIGH", "two-values", "2")})

    def test_charts_of_two_products(self):
        chart = lambda title, value: pie([310, value], "General", "barChart", "Net sales", categories=["2024", "2025"]).replace("<c:plotArea>", f"<c:title><c:tx><c:rich><a:p><a:r><a:t>{title}</a:t></a:r></a:p></c:rich></c:tx></c:title><c:plotArea>")
        pair = lambda one, two: self.check(slide("Chart", CHART, chart=chart(one, 420)), slide("Chart 2", CHART, chart=chart(two, 560)))
        self.assertEqual(pair("Income, product 1", "Income, product 4"), set())
        self.assertEqual(pair("Income by year", "Income by year"), {("HIGH", "two-values", "2")})
        self.assertEqual(pair("Income by year", "Income and costs"), {("MEDIUM", "two-values", "2")})

    def test_the_same_value_written_in_two_ways(self):
        for one, two in (("Revenue 2025: $4.2M", "Revenue 2025: $4,213,000"), ("Revenue 2025: $4.2M", "Revenue 2025: 4.2 million USD"), ("Customers 2025: 1,200", "Customers 2025: 1,234"), ("Marge 2025: 12,5 %", "Marge 2025: 12,50%")):
            self.assertEqual(self.check(slide("One", box(one)), slide("Two", box(two))), set(), two)

    def test_other_period_unit_or_subject_is_no_contradiction(self):
        for one, two in (("Revenue 2025: $4.2M", "Revenue 2024: $3.9M"), ("Revenue target 2025: $5M", "Revenue 2025: $4.2M"), ("Growth 2025: 12%", "Growth 2025: $400,000"), ("Revenue 2025: about $4M", "Revenue 2025: $4.9M"), ("Revenue 2025: 4-5 million", "Revenue 2025: 7 million")):
            self.assertEqual(self.check(slide("One", box(one)), slide("Two", box(two))), set(), two)
        germany, france = (table(["", "Users", "Price", "Orders"], ["Shop", a, b, c], ["App", c, a, b]) for a, b, c in (("120", "450", "300"), ("870", "220", "560")))
        self.assertEqual(self.check(slide("Germany", germany), slide("France", france)), set())

    def test_one_word_label_on_other_topics_needs_a_look(self):
        self.assertEqual(self.check(slide("Overview", box("Headcount: 120")), slide("Hiring plan", box("Headcount: 145"))), {("MEDIUM", "two-values", "2")})

    def test_cards_tables_and_charts(self):
        card = [box("$4.2M", y=1_000_000, w=2_000_000), box("Annual revenue", y=1_550_000, w=2_000_000)]
        self.assertEqual(self.check(slide("A", *card), slide("A 2", box(["$4.9M", "Annual revenue"]))), {("HIGH", "two-values", "2")})
        rows = table(["", "2024", "2025"], ["Net sales", "310", "450"], ["Orders", "12", "19"])
        chart = pie([310, 420], "General", "barChart", "Net sales", categories=["2024", "2025"])
        self.assertEqual(self.check(slide("Table", rows), slide("Chart", CHART, chart=chart)), {("HIGH", "two-values", "2")})
        self.assertEqual(self.check(slide("Table", rows), slide("Chart", CHART, chart=chart.replace(">420<", ">450.3<"))), set())

    def test_table_totals(self):
        rows = [["Region", "2024", "2025"], ["North", "100", "120"], ["South", "250", "260"], ["West", "50", "70"]]
        self.assertEqual(self.check(slide("Sales", table(*rows, ["Total", "400", "450"]))), set())
        self.assertEqual(self.check(slide("Sales", table(*rows, ["Total", "400", "480"]))), {("HIGH", "wrong-total", "1")})
        self.assertIn("add up to 450, but the total says 480", self.text)
        self.assertEqual(self.check(slide("Satış", table(["Bölge", "Ciro"], ["Kuzey", "1.200,50 TL"], ["Güney", "2.300,50 TL"], ["Toplam", "3.600 TL"]))), {("HIGH", "wrong-total", "1")})
        across = [["Region", "Q1", "Q2", "Total"], ["North", "10", "20", "30"], ["South", "11", "22", "33"], ["West", "12", "24", "39"]]
        self.assertEqual(self.check(slide("Sales", table(*across))), {("HIGH", "wrong-total", "1")})

    def test_totals_that_are_no_plain_sums(self):
        for rows in ((["Region", "Growth %", "Price"], ["North", "4", "10"], ["South", "6", "12"], ["Total", "5", "11"]),
                     (["$ in millions", "2025"], ["North", "1.4"], ["South", "2.4"], ["West", "3.4"], ["Total", "7.1"]),
                     (["", "2025"], ["Revenue", "500"], ["Costs", "300"], ["Total", "200"]),
                     (["", "2025"], ["A", "10"], ["B", "20"], ["Subtotal", "30"], ["C", "5"], ["Total", "35"]),
                     (["Clinic", "Patients"], ["A", "80"], ["B", "70"], ["Total", "80"])):
            self.assertEqual(self.check(slide("Table", table(*rows))), set(), rows)

    def test_shares(self):
        rows = [["Item", "Share"], ["A", "50%"], ["B", "30%"], ["C", "17%"]]
        self.assertEqual(self.check(slide("Mix", table(*rows))), {("MEDIUM", "wrong-share", "1")})
        self.assertEqual(self.check(slide("Mix", table(*rows, ["Total", "100%"]))), {("HIGH", "wrong-share", "1")})
        self.assertEqual(self.check(slide("Mix", table(*rows[:3], ["C", "20.4%"]))), set())
        self.assertEqual(self.check(slide("Survey", table(["Channel", "Used by"], ["Mail", "80%"], ["Chat", "60%"], ["Phone", "20%"]))), set())

    def test_pie_and_typed_labels(self):
        self.assertEqual(self.check(slide("Mix", CHART, chart=pie([0.5, 0.3, 0.1]))), {("HIGH", "wrong-share", "1")})
        self.assertEqual(self.check(slide("Mix", CHART, chart=pie([0.333, 0.333, 0.333]))), set())
        self.assertEqual(self.check(slide("Mix", CHART, chart=pie([0.5, 0.3, 0.1], kind="barChart"))), set())
        self.assertEqual(self.check(slide("Mix", CHART, chart=pie([5, 3, 1], "General"))), set())
        typed = lambda t: f'<c:dLbl><c:idx val="1"/><c:tx><c:rich><a:p><a:r><a:t>{t}</a:t></a:r></a:p></c:rich></c:tx></c:dLbl>'
        self.assertEqual(self.check(slide("Mix", CHART, chart=pie([0.5, 0.3, 0.2], labels=typed("45%")))), {("HIGH", "label-against-chart", "1")})
        self.assertEqual(self.check(slide("Mix", CHART, chart=pie([0.5, 0.3, 0.2], labels=typed("30%")))), set())

    def test_reading_numbers(self):
        for text, comma, value, unit in (("$4.2M", False, 4_200_000, "$"), ("5.000", True, 5000, ""), ("5.000", False, 5, ""), ("%12", False, 12, "%"), ("3,5 Mio. €", True, 3_500_000, "€"), ("(450)", False, -450, ""), ("47,092.5", False, 47092.5, "")):
            found = figures.figures(text, comma)
            self.assertEqual([(float(f.value), f.unit) for f in found], [(value, unit)], text)
        for text in ("2025", "Q3 2025", "v2.1", "10x", "555-1234", "covid-19"):
            self.assertEqual(figures.figures(text), [], text)


class Pointers(DeckCase):
    def test_slide_numbers(self):
        for text in ("See slide 12.", "Ayrıntı için slayt 9", "siehe Folie 7", "slides 1 and 8"):
            self.assertEqual(self.check(slide("A", box(text)), slide("B", box("x y"))), {("HIGH", "dead-slide-reference", "1")}, text)
        for text in ("See slide 2.", "Slide 12", "slide 12 of the board deck", "Each slide 16:9", "slide 1 of 2"):
            self.assertEqual(self.check(slide("A", box(text)), slide("B", box("x y"))), set(), text)
        self.assertEqual(self.check(slide("A", box("See slide 21.")), slide("B", box("x y")), first=20), set())
        self.assertEqual(self.check(slide("A", box("See slide 2.")), slide("B", box("x y"), hidden=True)), {("MEDIUM", "dead-slide-reference", "1"), ("MEDIUM", "hidden-slide", "2")})

    def test_links(self):
        def link(text, target):
            return self.check(slide("A", box(text, link="rId9"), links=[("rId9", "hyperlink", target, "External")]))
        self.assertEqual(link("www.example.com/report", "https://other.example.net/x"), {("MEDIUM", "link-elsewhere", "1")})
        for text, target in (("www.example.com", "https://docs.example.com/a"), ("Our report", "https://example.net"), ("example.com", "https://bit.ly/abc"), ("https://example.com", "https://eur01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fexample.com%2F"), ("mail@example.com", "mailto:mail@example.com")):
            self.assertEqual(link(text, target), set(), text)
        for target in ("file:///C:\\Users\\someone\\Desktop\\plan.xlsx", "C:\\data\\plan.xlsx", "plan.xlsx", "www.example.com"):
            self.assertEqual(link("the plan", target), {("MEDIUM", "linked-file", "1")}, target)
        self.assertNotIn("someone", self.text)
        (self.root / "sunum klasörü" / "plan 1.xlsx").write_bytes(b"x")
        self.assertEqual(link("the plan", "plan%201.xlsx"), set())
        self.assertEqual(self.check(slide("A", box("film"), links=[("rId9", "video", "clip.mp4", "External")])), {("MEDIUM", "linked-file", "1")})


class Leftovers(DeckCase):
    def test_template_text(self):
        for text in ("Click to add text", "Lorem ipsum dolor sit amet", "Launch: TBD", "[Insert client name]", "{{title}}", "Company name", "Metin eklemek için tıklayın"):
            self.assertEqual(self.check(slide("A", box(text))), {("MEDIUM", "leftover", "1")}, text)
        for text in ("The company name was changed in 2019", "[1] Smith 2020", "Size XX", "f[0-9]+", "Add the milk to the flour", "Title to the property"):
            self.assertEqual(self.check(slide("A", box(text))), set(), text)
        self.assertEqual(self.check(slide("Your headline title", box("x y")), prompt="Your headline title"), {("MEDIUM", "leftover", "1")})

    def test_what_travels_with_the_file(self):
        self.assertEqual(self.check(slide("A", box("x y")), slide("Old prices", box("x y"), hidden=True)), {("MEDIUM", "hidden-slide", "2")})
        self.assertEqual(self.check(slide("A", box("x y"), comments=["Is this number right?"])), {("MEDIUM", "comment", "1")})
        self.assertEqual(self.check(slide("A", box("x y"), notes="Thank everybody for coming.")), {("LOW", "speaker-notes", "1")})
        self.assertEqual(self.check(slide("A", box("x y"), notes="Do not mention the lost customer.")), {("MEDIUM", "speaker-notes", "1")})
        self.assertEqual(self.check(slide("A", box("old price 30", x=WIDE + 9))), {("MEDIUM", "off-slide", "1")})
        self.assertEqual(self.check(slide("A", box("half outside", x=WIDE - 900_000, w=2_000_000))), {("LOW", "cut-off", "")})

    def test_footer_date(self):
        self.assertEqual(self.check(slide("A", holder("ftr", "Board meeting, 12 March 2024"))), {("MEDIUM", "old-date", "")})
        self.assertEqual(self.check(slide("A", holder("ftr", "© 2024 Example"))), {("LOW", "old-date", "")})
        self.assertEqual(self.check(slide("A", holder("ftr", "Board meeting, 12 March 2026"))), set())
        self.assertEqual(self.check(slide("A", holder("ftr", "Board meeting, 12 March 2024")), modified="2024-03-01T00:00:00Z"), set())


class Readers(DeckCase):
    def test_titles(self):
        self.assertEqual(self.check(slide("", box("x y")), slide("B", box("x y"))), {("LOW", "no-title", ""), ("LOW", "empty-box", "")})
        self.assertEqual(self.check(slide("Plan", box("x y")), slide("Plan", box("x y"))), {("LOW", "same-title", "")})
        self.assertEqual(self.check(slide("Plan (1/2)", box("x y")), slide("Plan (2/2)", box("x y"))), set())

    def test_pictures(self):
        self.assertEqual(self.check(slide("A", picture())), {("LOW", "no-description", "")})
        self.assertEqual(self.check(slide("A", picture("logo_final.png"))), {("LOW", "no-description", "")})
        self.assertEqual(self.check(slide("A", picture("Map of the three warehouses"), picture(decorative=True))), set())

    def test_small_letters(self):
        text = "The conditions of this offer are written here"
        self.assertEqual(self.check(slide("A", box(text, size=800))), {("LOW", "small-text", "")})
        self.assertEqual(self.check(slide("A", box(text, size=1400, extra='<a:normAutofit fontScale="55000"/>'))), {("LOW", "small-text", "")})
        self.assertEqual(self.check(slide("A", box("Source: annual report of the group", size=800), box(text, size=1200))), set())


class Input(DeckCase):
    def test_not_checked(self):
        for name, data in (("old.ppt", b"\xd0\xcf\x11\xe0"), ("torn.pptx", b"PK torn"), ("notes.txt", b"x")):
            (self.root / name).write_bytes(data)
            self.assertEqual(call_main(tool, self.root / name)[0], 2, name)
        self.assertEqual(call_main(tool, self.root / "none.pptx")[0], 2)
        self.assertEqual(call_main(tool, make_pptx(self.root / "empty.pptx", []))[0], 2)
        bomb = make_pptx(self.root / "x.pptx", [slide("A")])
        import zipfile
        with zipfile.ZipFile(bomb, "a") as archive:
            archive.writestr("docProps/app.xml", '<!DOCTYPE a [<!ENTITY b "c">]><Properties>&b;</Properties>')
        self.assertEqual(call_main(tool, bomb)[0], 2)

    def test_folder(self):
        make_pptx(self.root / "a b" / "eins.pptx", [slide("A", box("x y"))])
        (self.root / "a b" / "~$eins.pptx").write_bytes(b"lock")
        code, output = call_main(tool, self.root)
        self.assertEqual((code, "1 slide checked" in output), (0, True), output)


if __name__ == "__main__":
    unittest.main()
