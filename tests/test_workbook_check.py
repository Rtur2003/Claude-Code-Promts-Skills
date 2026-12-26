"""Tests for plugins/apei-office/skills/workbook-check, and the .xlsx and .docx builders for the whole pack."""

import importlib.util
import json
import re
import sys
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main

PACK = Path(__file__).resolve().parent.parent / "plugins" / "apei-office" / "skills"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
FORMATS = {"general": 0, "percent": 1, "euro": 2, "dollar": 3, "date": 4}


def load(skill, script):
    """The script as a module. Its neighbours (sheets, doctext, ...) come fresh from the same folder."""
    folder = PACK / skill / "scripts"
    names = [p.stem for p in folder.glob("*.py")]
    saved = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location(f"office_{skill}_{script}".replace("-", "_"), folder / f"{script}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(folder))
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(saved)
    return module


def rels(items):
    body = "".join(f'<Relationship Id="{i}" Type="{REL}/{kind}" Target="{escape(target)}"' + (f' TargetMode="{mode}"' if mode else "") + "/>" for i, kind, target, mode in items)
    return f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>'


def save(path, parts):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return path


def formula(text, value=None, **more):
    """A formula cell; more: attrs of the <f> element, fmt number format, t cell type."""
    return {"f": text, "v": value, **more}


def column(letter, first, values):
    return {f"{letter}{first + i}": v for i, v in enumerate(values)}


def cell_xml(address, value):
    value = value if isinstance(value, dict) else {"v": value}
    v, text, style, kind, body = value.get("v"), value.get("f"), FORMATS[value.get("fmt", "general")], value.get("t", ""), ""
    if text is not None:
        attributes = "".join(f' {k}="{x}"' for k, x in value.get("attrs", {}).items())
        body = f"<f{attributes}>{escape(text)}</f>" if text else f"<f{attributes}/>"
    if isinstance(v, str) and not kind:
        if text is None:
            return f'<c r="{address}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>'
        kind = "str"
    if v is not None:
        body += f"<v>{escape(str(v))}</v>"
    return f'<c r="{address}" s="{style}"' + (f' t="{kind}"' if kind else "") + f">{body}</c>"


def make_xlsx(path, sheets, names=(), links=(), calc="", extra=None, comments=None):
    """sheets: {name: {address: value}} with the special keys #state, #hidden_rows, #merge, #filter."""
    parts, relations, entries = {}, [("rId90", "styles", "styles.xml", "")], []
    for number, (name, cells) in enumerate(sheets.items(), 1):
        rows = {}
        for address, value in cells.items():
            if not address.startswith("#"):
                letters, row = re.fullmatch(r"([A-Z]+)(\d+)", address).groups()
                rows.setdefault(int(row), []).append(((len(letters), letters), cell_xml(address, value)))
        data = "".join(f'<row r="{r}"' + (' hidden="1"' if r in cells.get("#hidden_rows", ()) else "") + ">" + "".join(x for _, x in sorted(items)) + "</row>" for r, items in sorted(rows.items()))
        merges = "".join(f'<mergeCell ref="{m}"/>' for m in cells.get("#merge", ()))
        parts[f"xl/worksheets/sheet{number}.xml"] = (
            f'<worksheet xmlns="{MAIN}"><sheetData>{data}</sheetData>' + ('<autoFilter ref="A1:B9"><filterColumn colId="0"/></autoFilter>' if cells.get("#filter") else "")
            + (f"<mergeCells>{merges}</mergeCells>" if merges else "") + "</worksheet>")
        relations.append((f"rId{number}", "worksheet", f"worksheets/sheet{number}.xml", ""))
        entries.append(f'<sheet name="{escape(name)}" sheetId="{number}" state="{cells.get("#state", "visible")}" r:id="rId{number}"/>')
        if comments and name in comments:
            items = "".join(f'<comment ref="{a}"><text><t>{escape(t)}</t></text></comment>' for a, t in comments[name].items())
            parts[f"xl/comments{number}.xml"] = f'<comments xmlns="{MAIN}"><commentList>{items}</commentList></comments>'
            parts[f"xl/worksheets/_rels/sheet{number}.xml.rels"] = rels([("rId1", "comments", f"../comments{number}.xml", "")])
    parts["xl/styles.xml"] = (f'<styleSheet xmlns="{MAIN}"><numFmts><numFmt numFmtId="170" formatCode="&quot;€&quot;#,##0.00"/><numFmt numFmtId="171" formatCode="[$$-409]#,##0.00"/></numFmts>'
                              '<cellXfs><xf numFmtId="0"/><xf numFmtId="10"/><xf numFmtId="170"/><xf numFmtId="171"/><xf numFmtId="14"/></cellXfs></styleSheet>')
    for number, target in enumerate(links, 1):
        relations.append((f"rId{90 + number}", "externalLink", f"externalLinks/externalLink{number}.xml", ""))
        parts[f"xl/externalLinks/externalLink{number}.xml"] = f'<externalLink xmlns="{MAIN}"/>'
        parts[f"xl/externalLinks/_rels/externalLink{number}.xml.rels"] = rels([("rId1", "externalLinkPath", target, "External")])
    defined = "".join(f'<definedName name="{n}">{escape(t)}</definedName>' for n, t in names)
    parts["xl/workbook.xml"] = (f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>{"".join(entries)}</sheets>'
                                + (f"<definedNames>{defined}</definedNames>" if defined else "") + (f"<calcPr {calc}/>" if calc else "") + "</workbook>")
    parts["xl/_rels/workbook.xml.rels"] = rels(relations)
    parts["_rels/.rels"] = rels([("rId1", "officeDocument", "xl/workbook.xml", "")])
    return save(path, {**parts, **(extra or {})})


def run(text, mark=""):
    return f'<w:r>{mark}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def inserted(text):
    return f'<w:ins w:author="A">{run(text)}</w:ins>'


def deleted(text):
    return f'<w:del w:author="A"><w:r><w:delText xml:space="preserve">{escape(text)}</w:delText></w:r></w:del>'


def make_docx(path, paragraphs, comments=(), tracking=False, footnotes=()):
    """paragraphs: text, ready XML that starts with <w:, or (list level, either). Lists print 1. / 1.1 / (a)."""
    body, head = "", f'xmlns:w="{WORD}"'
    for item in paragraphs:
        level, content = item if isinstance(item, tuple) else (None, item)
        properties = "" if level is None else f'<w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="1"/></w:numPr></w:pPr>'
        body += f"<w:p>{properties}{content if content.startswith('<w:') else run(content)}</w:p>"
    levels = "".join(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{f}"/><w:lvlText w:val="{t}"/></w:lvl>'
                     for i, (f, t) in enumerate((("decimal", "%1."), ("decimal", "%1.%2"), ("lowerLetter", "(%3)"))))
    parts = {"word/document.xml": f"<w:document {head}><w:body>{body}</w:body></w:document>",
             "word/numbering.xml": f'<w:numbering {head}><w:abstractNum w:abstractNumId="0">{levels}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>',
             "word/settings.xml": f"<w:settings {head}>{'<w:trackRevisions/>' if tracking else ''}</w:settings>",
             "_rels/.rels": rels([("rId1", "officeDocument", "word/document.xml", "")])}
    links = [("rId1", "numbering", "numbering.xml", ""), ("rId2", "settings", "settings.xml", "")]
    for number, (kind, element, texts) in enumerate((("comments", "comment", comments), ("footnotes", "footnote", footnotes)), 3):
        if texts:
            parts[f"word/{kind}.xml"] = f"<w:{kind} {head}>" + "".join(f"<w:{element}><w:p>{run(t)}</w:p></w:{element}>" for t in texts) + f"</w:{kind}>"
            links.append((f"rId{number}", kind, f"{kind}.xml", ""))
    parts["word/_rels/document.xml.rels"] = rels(links)
    return save(path, parts)


tool = load("workbook-check", "check_workbook")


class WorkbookCase(TempCase):
    def check(self, sheets, *args, name="Bütçe 2026/plan şu.xlsx", **more):
        """{(severity, rule, place)}; place is what follows the # in the path. The exit code goes to self.code."""
        path = make_xlsx(self.root / name, sheets, **more)
        self.code, output = call_main(tool, path, "--format", "json", *args)
        self.data = json.loads(output)
        return {(f["severity"], f["rule"], f["path"].partition("#")[2]) for f in self.data["findings"]}

    def message(self, rule):
        return next(f["message"] + " | " + f["evidence"] for f in self.data["findings"] if f["rule"] == rule)


class Patterns(WorkbookCase):
    def products(self, **replace):
        cells = {"A1": "qty", "B1": "price", "C1": "sum"}
        for row in range(2, 10):
            cells |= {f"A{row}": row, f"B{row}": 10, f"C{row}": formula(f"A{row}*B{row}", row * 10)}
        return cells | replace

    def test_typed_number_over_a_formula(self):
        self.assertEqual(self.check({"Sales": self.products(C5=55)}), {("HIGH", "typed-over-formula", "Sales!C5")})
        self.assertEqual(self.code, 1)
        self.assertIn("55 typed; the neighbours use =A5*B5; the formula would give 50", self.message("typed-over-formula"))

    def test_same_value_or_a_carried_value_is_milder(self):
        self.assertEqual(self.check({"S": self.products(C5=50)}), {("MEDIUM", "typed-over-formula", "S!C5")})
        years, value = {"A1": 2020, "A6": 2030}, 2020
        for row in range(2, 10):
            value = 2030 if row == 6 else value + 1
            years.setdefault(f"A{row}", formula(f"A{row - 1}+1", value))
        self.assertEqual(self.check({"S": years}), {("MEDIUM", "typed-over-formula", "S!A6")})

    def test_quiet_on_inputs_and_short_runs(self):
        self.assertEqual(self.check({"S": self.products(C10=7) | column("D", 2, [1, 2, 3, 4, 5, 6, 7, 8])}), set())
        self.assertEqual(self.check({"S": {"A1": formula("B1*2", 2), "B1": 1, "A2": 9, "A3": formula("B3*2", 2), "B3": 1}}), set())  # no input for A2
        typed = {f"A{r}": formula(f"{r * 1000}+500", r * 1000 + 500) for r in range(1, 9)} | {"A4": 77}
        self.assertEqual(self.check({"S": typed}), set())  # inputs written as sums

    def test_typed_at_the_edge_of_a_block(self):
        table = {f"{c}{n}": 10 * n + i for n in range(2, 7) for i, c in enumerate("BCDE")}
        table |= {f"F{n}": formula(f"SUM(B{n}:E{n})", 40 * n + 6) for n in range(2, 7)}
        total = {f"{c}7": formula(f"SUM({c}2:{c}6)", 200 + 5 * i) for i, c in enumerate("BCDE")}
        for place in ("F2", "F6"):
            self.assertEqual(self.check({"S": table | {place: 12345}}), {("MEDIUM", "typed-over-formula", f"S!{place}")})
            self.assertEqual(self.check({"S": table | total | {place: 12345}}), {("MEDIUM", "typed-over-formula", f"S!{place}")})
        self.assertIn("the formula would give 246", self.message("typed-over-formula"))
        self.assertEqual(self.check({"S": table | total}), set())

    def test_quiet_on_opening_values(self):
        growth = {"A1": "Sales", "B1": 100, "C1": formula("B1*(1+C2)", 110), "D1": formula("C1*(1+D2)", 121), "E1": formula("D1*(1+E2)", 133.1), "F1": formula("E1*(1+F2)", 146.41)} | {f"{c}2": 0.1 for c in "BCDEF"}
        self.assertEqual(self.check({"S": growth | {"C1": 108, "D1": formula("C1*(1+D2)", 118.8), "E1": formula("D1*(1+E2)", 130.68), "F1": formula("E1*(1+F2)", 143.748)}}), set())  # two years of history
        capex = {f"{c}1": n for n, c in enumerate("BCDEF")} | {"B3": 0} | {f"{c}3": formula(f"{c}1*100", 100 * n) for n, c in enumerate("CDEF", 1)}
        self.assertEqual(self.check({"S": capex}), set())  # nothing in the year of construction

    def test_three_cells_are_enough_when_the_formula_fits(self):
        rows = {f"{c}2": v for c, v in zip("BCD", (100, 120, 130))} | {f"{c}3": v for c, v in zip("BCD", (40, 45, 50))}
        good = {f"{c}4": formula(f"{c}2-{c}3", v) for c, v in zip("BCD", (60, 75, 80))}
        self.assertEqual(self.check({"S": rows | good}), set())
        self.assertEqual(self.check({"S": rows | good | {"C4": 999}}), {("MEDIUM", "typed-over-formula", "S!C4")})
        self.assertEqual(self.check({"S": rows | good | {"C4": formula("C2*C3", 5400)}}), {("MEDIUM", "broken-pattern", "S!C4")})
        turns = {f"{c}{r}": r + n for n, c in enumerate("CDE") for r in range(1, 7)} | {f"B{r}": formula(f"{'SUM' if r % 2 else 'MAX'}(C{r}:E{r})", 3 * r + 3 if r % 2 else r + 2) for r in range(1, 7)}
        self.assertEqual(self.check({"S": turns}), set())  # sum and maximum take turns
        self.check({"S": rows | good | {"C4": formula("C2*C3", 5400)}})
        self.assertEqual(self.check({"S": rows | good | {"D4": formula("D2*D3", 6500)}}), {("MEDIUM", "broken-pattern", "S!D4")})
        self.assertIn("only a sign or an operator differs", self.message("broken-pattern"))

    def test_bridge_from_budget_to_actual(self):
        cells = column("B", 1, [900, -50, -20, 30, 860]) | {"B6": formula("SUM(B2:B4)", -40)}
        self.assertEqual(self.check({"S": cells}), set())
        self.assertEqual(self.check({"S": cells | {"B5": 77}}), {("HIGH", "range-stops-short", "S!B6")})

    def test_lines_left_out_on_purpose(self):
        excluding = {f"{c}1": v for c, v in zip("BCD", (10, 20, 5))} | {"E1": formula("SUM(B1:C1)", 30), "F1": formula("SUM(B1:D1)", 35)}
        self.assertEqual(self.check({"S": excluding}), set())  # total without and with the last line
        parts = column("B", 1, [formula("C1", 900), formula("C2", 100), formula("C3", 70), formula("C4", 30)]) | column("C", 1, [900, 100, 70, 30]) | {"B5": formula("SUM(B1:B2)", 1000)}
        self.assertEqual(self.check({"S": parts}), set())  # 100, of which 70 and 30
        running = {f"{c}{r}": v for r in (1, 2, 3) for c, v in zip("AB", (r, 7 * r))} | {f"C{r}": formula(f"SUM($A$1:A{r})", r * (r + 1) // 2) for r in (1, 2, 3)}
        self.assertEqual(self.check({"S": running}), set())

    def test_the_same_deviation_in_every_block_is_a_decision(self):
        cells = {}
        for row in (1, 4, 7):
            cells |= {f"{c}{row}": 10 * n + row for n, c in enumerate("ABCDEFGH", 1)}
            cells |= {f"{c}{row + 1}": formula(f"{c}{row}-{b}{row}" if c != "D" else f"D{row}-B{row}", 10 if c != "D" else 20) for b, c in zip("ABCDEFG", "BCDEFGH")}
        self.assertEqual({s for s, r, _ in self.check({"S": cells})}, {"MEDIUM"})
        self.assertEqual({s for s, r, _ in self.check({"S": {k: v for k, v in cells.items() if k[1:] in "12"}})}, {"HIGH"})

    def test_one_total_ends_earlier_than_the_others(self):
        cells = column("B", 1, range(1, 11)) | {"D1": formula("MAX(B1:B10)", 10), "D2": formula("AVERAGE(B1:B10)", 5.5), "D4": formula("SUM(B1:B9)", 45)}
        self.assertEqual(self.check({"S": cells}), {("MEDIUM", "range-stops-short", "S!D4")})
        self.assertEqual(self.check({"S": column("B", 1, range(1, 11)) | {"D1": formula("SUM(B$1:B2)", 3), "D4": formula("SUM(B$1:B5)", 15), "D7": formula("SUM(B$1:B5)", 15)}}), set())

    def test_same_cell_as_the_formula_beside_it(self):
        cells = column("A", 1, [1, 2, 3, 4, 5, 6]) | {f"B{r}": formula(f"A{r}*2", 2 * r) for r in range(2, 7)} | {"B1": formula("A2*2", 4)}
        self.assertEqual(self.check({"S": cells}), {("MEDIUM", "broken-pattern", "S!B1")})
        self.assertIn("reads the same cell", self.message("broken-pattern"))

    def test_other_operator_and_equal_results(self):
        other = self.products(C5=formula("A5+B5", 15))
        self.assertEqual(self.check({"S": other}), {("HIGH", "broken-pattern", "S!C5")})
        self.assertEqual(self.check({"S": self.products(C5=formula("A5*B4", 50))}), {("LOW", "broken-pattern", "S!C5")})  # 10 in both rows today

    def test_range_that_is_shorter_than_its_neighbours(self):
        cells = {f"{c}{r}": r for c in "BCDE" for r in (1, 2)} | {f"{c}3": formula(f"SUM({c}1:{c}2)", 3) for c in "CDE"} | {"B3": formula("SUM(B1:B1)", 1)}
        self.assertEqual({(s, p) for s, _, p in self.check({"S": cells})}, {("HIGH", "S!B3")})

    def test_shared_and_array_formulas(self):
        shared = column("A", 1, range(1, 9)) | {"B1": formula("A1*2", 2, attrs={"t": "shared", "ref": "B1:B8", "si": "0"})}
        shared |= {f"B{r}": formula("", 2 * r, attrs={"t": "shared", "si": "0"}) for r in range(2, 9)}
        self.assertEqual(self.check({"S": shared}), set())
        self.assertEqual(self.check({"S": shared | {"B5": 11}}), {("HIGH", "typed-over-formula", "S!B5")})
        spill = column("A", 1, range(1, 9)) | column("B", 1, range(2, 17, 2)) | {"B1": formula("A1:A8*2", 2, attrs={"t": "array", "ref": "B1:B8"})}
        self.assertEqual(self.check({"S": spill}), set())

    def test_broken_pattern(self):
        found = self.check({"S": self.products(B5=11, C5=formula("A5*B5", 55), C6=formula("A6*B5", 66))})
        self.assertEqual(found, {("HIGH", "broken-pattern", "S!C6")})
        self.assertIn("=A6*B5; the neighbours use =A6*B6; shows 66, the pattern would give 60", self.message("broken-pattern"))

    def test_quiet_when_a_whole_row_differs_or_totals_cross(self):
        rows = {f"B{r}": 1 for r in range(1, 11)}
        for row in range(1, 11):
            for letter, before in zip("CDEF", "BCDE"):
                rows[f"{letter}{row}"] = formula(f"{before}{row}*1" if row != 5 else f"{letter}4-{letter}3+1", 1)
        self.assertEqual(self.check({"S": rows}), set())
        cross = {f"{c}{r}": 1 for c in "ABCDFGHI" for r in range(1, 5)} | {f"E{r}": formula(f"SUM(A{r}:D{r})", 4) for r in range(1, 5)}
        cross |= {f"{c}5": formula(f"SUM({c}1:{c}4)", 4) for c in "ABCDFGHI"} | {"E5": formula("SUM(A5:D5)", 16)}
        self.assertEqual(self.check({"S": cross}), set())

    def test_same_cell_on_many_sheets_is_one_finding(self):
        sheets = {name: self.products(C5=55) for name in ("North", "South", "East")}
        self.assertEqual(self.check(sheets), {("HIGH", "typed-over-formula", "North!C5")})
        self.assertIn("2 more sheets: South, East", self.message("typed-over-formula"))
        self.assertEqual(len(self.check(sheets, "--all")), 3)

    def test_comment_accepts_an_override(self):
        self.check({"S": self.products(C5=55)}, comments={"S": {"C5": "apei-allow: price agreed by phone on 3 March"}})
        self.assertEqual((self.data["findings"], self.code, self.data["allowed"][0]["reason"]), ([], 0, "price agreed by phone on 3 March"))


class Totals(WorkbookCase):
    def test_range_stops_short(self):
        cells = column("B", 1, [10, 20, 30, 40]) | {"B5": formula("SUM(B1:B3)", 60)}
        self.assertEqual(self.check({"S": cells}), {("HIGH", "range-stops-short", "S!B5")})
        self.assertIn("leaves out B4", self.message("range-stops-short"))
        self.assertEqual(self.check({"S": {"A1": 1, "B1": 2, "C1": 3, "D1": formula("SUM(A1:B1)", 3)}}), {("HIGH", "range-stops-short", "S!D1")})
        table = {f"{k}{r}": r for k in "BCDEF" for r in (1, 2, 3)} | {f"{k}4": formula(f"SUM({k}1:{k}3)", 6) for k in "BCDF"} | {"E4": formula("SUM(E1:E2)", 3)}
        self.assertEqual(self.check({"S": table}), {("HIGH", "range-stops-short", "S!E4")})  # one mistake, not also a broken pattern

    def test_quiet_on_full_ranges_windows_and_other_lines(self):
        full = {"B1": 2025} | column("B", 2, [10, 20, 30]) | {"B5": formula("SUM(B2:B4)", 60)}  # a year as header
        window = column("A", 1, [1, 2, 3, 4, 5, 6]) | {f"C{r}": formula(f"SUM(A{r}:A{r + 1})", 2 * r + 1) for r in range(1, 5)}
        tax = column("B", 1, [10, 20]) | {"B3": formula("SUM(B1:B2)", 30), "B4": formula("B3*D1", 6), "D1": 0.2, "B5": formula("B3+B4", 36)}
        for cells in (full, window, tax):
            self.assertEqual(self.check({"S": cells}), set())

    def test_subtotal_counted_twice(self):
        cells = column("B", 1, [10, 20]) | {"B3": formula("SUM(B1:B2)", 30), "B4": 5, "B5": 6, "B6": formula("SUM(B4:B5)", 11), "B7": formula("SUM(B1:B6)", 82)}
        self.assertEqual(self.check({"S": cells}), {("HIGH", "counted-twice", "S!B7")})
        for good in ("SUM(B1:B6)/2", "B3+B6"):
            self.assertEqual(self.check({"S": cells | {"B7": formula(good, 41)}}), set())

    def test_quarter_subtotals_inside_a_year_total(self):
        months = {"B": 10, "C": 20, "D": 30, "F": 40, "G": 50, "H": 60}
        rows = {f"{k}{r}": n + r for k, n in months.items() for r in (5, 6, 7)}
        add = lambda r, *letters: sum(rows[f"{k}{r}"] for k in letters)
        quarters = {f"{q}{r}": formula(f"SUM({a}{r}:{z}{r})", add(r, a, m, z)) for r in (5, 6, 7) for q, a, m, z in (("E", *"BCD"), ("I", *"FGH"))}
        year = {f"J{r}": formula(f"E{r}+I{r}", add(r, *months)) for r in (5, 6, 7)}
        value = lambda k: sum((rows | {p: c["v"] for p, c in quarters.items()})[f"{k}{r}"] for r in (5, 6, 7))
        totals = {f"{k}8": formula(f"SUM({k}5:{k}7)", value(k)) for k in "BCDEFGHI"}
        whole = value("E") + value("I")
        good = rows | quarters | year | totals
        self.assertEqual(self.check({"S": good | {"J8": formula("SUM(B8:I8)", 2 * whole)}}), {("HIGH", "counted-twice", "S!J8")})  # E8 is =SUM(E5:E7)
        for right in ("SUM(J5:J7)", "E8+I8"):
            self.assertEqual(self.check({"S": good | {"J8": formula(right, whole)}}), set(), right)
        for quarter in ("SUM(B1:D1)", "B1+C1+D1", "SUM(B1,C1,D1)"):  # one line on its own
            line = {"B1": 1, "C1": 2, "D1": 3, "E1": formula(quarter, 6), "F1": 4, "G1": 5, "H1": 7, "I1": formula(quarter.replace("B", "F").replace("C", "G").replace("D", "H"), 16)}
            self.assertEqual(self.check({"S": line | {"J1": formula("SUM(B1:I1)", 44)}}), {("HIGH", "counted-twice", "S!J1")}, quarter)

    def test_totals_that_cross_other_kinds_of_lines_stay_quiet(self):
        # C is a share of B, not a sum of its neighbours; the total row adds both ways without a subtotal column
        table = {f"{k}{r}": n * r for k, n in (("B", 10), ("C", 20), ("D", 30)) for r in (1, 2, 3)}
        totals = {"B4": formula("SUM(B1:B3)", 60), "C4": formula("SUM(C1:C3)", 120), "D4": formula("SUM(D1:D3)", 180), "E4": formula("SUM(B4:D4)", 360)}
        across = {f"E{r}": formula(f"SUM(B{r}:D{r})", 60 * r) for r in (1, 2, 3)}
        self.assertEqual(self.check({"S": table | totals}), set())  # 60 + 120 = 180 by chance, no line of D is a subtotal
        self.assertEqual(self.check({"S": table | totals | across}), set())

    def test_a_cell_added_a_second_time(self):
        cells = {"B1": 100, "B2": 50, "C1": 1, "C2": 2}
        self.assertEqual(self.check({"S": cells | {"B3": formula("SUM(B1:B2)+B2", 200)}}), {("HIGH", "counted-twice", "S!B3")})
        self.assertEqual(self.check({"S": cells | {"D3": formula("SUM(B1:B2,B2:C2)", 202)}}), {("HIGH", "counted-twice", "S!D3")})
        for good in ("SUM(B1:B2)-B2", "SUM(B1:B2)+C2", "SUM(B1:B2)+B2*0", "SUM(B1:B2)+SUM(C1:C2)", "MAX(B1:B2)+B2"):
            self.assertNotIn("counted-twice", {r for _, r, _ in self.check({"S": cells | {"D3": formula(good, 1)}})}, good)

    def test_subtotal_of_one_line(self):
        cells = {"B1": 5, "B2": 7, "B3": formula("SUM(B1:B1)", 5), "B4": formula("SUM(B1:B3)", 17)}
        self.assertIn(("HIGH", "counted-twice", "S!B4"), self.check({"S": cells}))

    def test_a_total_that_holds_itself_is_one_finding(self):
        cells = column("B", 1, [10, 20]) | {"B3": formula("SUM(B1:B2)", 30), "B4": formula("SUM(B1:B4)", 0)}
        self.assertEqual({r for _, r, p in self.check({"S": cells}) if p == "S!B4"}, {"circular"})

    def test_table_that_slides_away(self):
        names = ["Ada", "Bo", "Cem", "Dee", "Eli"]
        table = column("F", 1, names) | column("G", 1, [1, 2, 3, 4, 5]) | column("A", 1, ["Eli", "Dee", "Ada", "Cem"])
        slides = {f"B{r}": formula(f"VLOOKUP(A{r},F{r}:G{r + 4},2,FALSE)", v) for r, v in zip(range(1, 5), (5, 4, 0, 0))}
        self.assertEqual({f for f in self.check({"S": table | slides}) if f[1] == "sliding-range"}, {("HIGH", "sliding-range", "S!B3")})
        self.assertIn("Write $F$1:$G$5", self.message("sliding-range"))
        self.assertEqual({f for f in self.check({"S": table | slides | {"A3": "Eli", "A4": "Eli"}}) if f[1] == "sliding-range"}, {("MEDIUM", "sliding-range", "S!B1")})
        two = {f"B{r}": formula(f"XLOOKUP(A{r},F{r}:F{r + 4},G{r}:G{r + 4})", 1) for r in range(1, 5)}
        self.assertEqual(sum(r == "sliding-range" for _, r, _ in self.check({"S": table | two})), 1)
        self.assertIn("The ranges F1:F5 and G1:G5 are written without $", self.message("sliding-range"))
        for good in ("VLOOKUP(A{r},F$1:G$5,2,FALSE)", "MATCH(F{r},F{n}:F{e},0)", "VLOOKUP(A{r},F:G,2,FALSE)", "MATCH(A{r},F{r}:J{r},0)", "COUNTIF(A$1:A{r},A{r})"):
            cells = {f"B{r}": formula(good.format(r=r, n=r + 1, e=r + 6), 1) for r in range(1, 5)}
            self.assertNotIn("sliding-range", {r for _, r, _ in self.check({"S": table | cells})}, good)

    def test_text_number_under_row_and_column_totals(self):
        cells = {f"{c}{r}": 10 * r for c in "BCDE" for r in range(2, 6)} | {"D2": "3020"}
        cells |= {f"F{r}": formula(f"SUM(B{r}:E{r})", 40 * r if r > 2 else 60) for r in range(2, 6)}
        cells |= {f"{c}6": formula(f"SUM({c}2:{c}5)", 140 if c != "D" else 120) for c in "BCDE"}
        for text in ("D2", "D3"):
            both = cells | {"D2": 20, "F2": formula("SUM(B2:E2)", 80), "D6": formula("SUM(D2:D5)", 110), "D3": "30", "F3": formula("SUM(B3:E3)", 90)} if text == "D3" else cells
            self.assertEqual(self.check({"S": both}), {("HIGH", "number-as-text", f"S!{text}")})

    def test_text_number_that_only_another_sheet_reads(self):
        sheets = {"Budget": {"A1": "Bonus", "B1": "1,250"}, "Summary": {"C3": formula("SUM(Budget!B1:B1)", 0)}}
        self.assertEqual(self.check(sheets), {("HIGH", "number-as-text", "Budget!B1")})
        self.assertIn("Summary!C3", self.message("number-as-text"))
        self.assertEqual(self.check({"Budget": {"A1": "Room", "B1": "1,250"}}), set())
        self.assertEqual({s for s, _, _ in self.check({"S": {"A1": 5, "A2": "0", "A3": formula("SUM(A1:A2)", 5)}})}, {"LOW"})  # a zero changes nothing

    def test_numbers_as_text(self):
        cells = column("B", 1, [10, "20", 30]) | {"B4": formula("SUM(B1:B3)", 40)}
        self.assertEqual(self.check({"S": cells}), {("HIGH", "number-as-text", "S!B2")})
        ids = column("A", 1, ["001", "002", "003"]) | column("B", 1, [1, 2, 3])
        self.assertEqual(self.check({"S": ids}), set())

    def test_hidden_rows_in_a_visible_total(self):
        cells = column("B", 1, [10, 20, 30]) | {"B4": formula("SUM(B1:B3)", 60)}
        self.assertEqual(self.check({"S": cells | {"#hidden_rows": (2,), "#filter": True}}), {("MEDIUM", "hidden-cells-in-total", "S!B4")})
        self.assertIn("SUBTOTAL(109", self.message("hidden-cells-in-total"))
        self.assertEqual(self.check({"S": cells | {"C9": 1, "#hidden_rows": (9,)}}), set())


class Results(WorkbookCase):
    def test_old_result(self):
        self.assertEqual(self.check({"S": {"A1": 5, "A2": 7, "A3": formula("A1+A2", 11)}}), {("HIGH", "old-result", "S!A3")})
        self.assertIn("stores 11, but the formula with the stored inputs gives 12", self.message("old-result"))

    def test_noise_and_unknown_functions_are_no_old_result(self):
        cells = {"A1": 43.1, "A2": 43.2, "A3": formula("(A1-A2)+1", 0.899999999999999), "A4": formula("SUMIFS(A1:A2,A1:A2,1)", 99), "C1": formula('IF(A1>40,ROUND(A1*2%,2),"")', 0.86), "D1": formula("-2^2", 4)}
        self.assertEqual({r for _, r, _ in self.check({"S": cells})}, set())

    def test_never_calculated(self):
        self.assertEqual(self.check({"S": {"A1": 1, "A2": formula("A1*3")}}), {("MEDIUM", "never-calculated", "S!A2")})
        self.assertEqual(self.code, 0)
        self.check({"S": {"A1": 1, "A2": formula("A1*3"), "A3": formula("TODAY()")}})
        self.assertEqual(self.code, 2)  # a part could not be judged
        self.assertIn("1 of 2 formulas", self.data["not_checked"][0]["reason"])

    def test_missing_results_are_calculated_for_the_check(self):
        cells = column("B", 1, [10, 20]) | {"B3": formula("SUM(B1:B2)"), "B4": 5, "B5": formula("SUM(B4:B4)"), "B6": formula("SUM(B1:B5)"), "C1": formula("B6*2")}
        self.assertIn(("HIGH", "counted-twice", "S!B6"), self.check({"S": cells}))
        zeros = {"A1": 5, "A2": 6} | {f"B{r}": formula(f"A{r}*2", 0) for r in (1, 2)} | {"B3": formula("SUM(B1:B2)", 0)}
        self.assertEqual(self.check({"S": zeros}, calc='fullCalcOnLoad="1"'), {("MEDIUM", "never-calculated", "S!B1")})  # as XlsxWriter does
        self.assertIn(("HIGH", "old-result", "S!B1"), self.check({"S": zeros}))

    def test_errors_name_the_source_only(self):
        cells = {"A1": 0, "A2": formula("1/A1", "#DIV/0!", t="e"), "A3": formula("A2+1", "#DIV/0!", t="e"), "C5": formula("#REF!*2", "#REF!", t="e"), "D7": formula("IFERROR(#REF!,0)", 0)}
        self.assertEqual(self.check({"S": cells}), {("MEDIUM", "error-value", "S!A2"), ("HIGH", "error-value", "S!C5"), ("HIGH", "dead-reference", "S!D7")})
        self.check({"S": {"A1": 1, "B1": 2, "C1": formula("VLOOKUP(A1,A1:B1,6,FALSE)", "#REF!", t="e")}})
        self.assertIn("a row or column that its table does not have", self.message("error-value"))
        self.check({"S": cells})
        self.assertTrue(any("in 1 cell:" in f["message"] and "1 more cells only pass an error on" in f["message"] for f in self.data["findings"]))

    def test_a_dead_reference_without_a_result(self):
        self.check({"S": {"A1": formula("SUM(#REF!)")}})
        self.assertNotIn("shows a result", self.message("dead-reference"))
        self.check({"S": {"A1": formula("IFERROR(#REF!,0)", 0)}})
        self.assertIn("although the cell shows a result", self.message("dead-reference"))

    def test_a_stock_or_a_picture_in_a_cell_is_no_error(self):
        rich = "http://schemas.microsoft.com/office/spreadsheetml/2017/richdata"
        parts = {"xl/metadata.xml": f'<metadata xmlns="{MAIN}" xmlns:x="{rich}"><futureMetadata name="XLRICHVALUE">' + "".join(f'<bk><extLst><ext><x:rvb i="{i}"/></ext></extLst></bk>' for i in range(3))
                 + "</futureMetadata><valueMetadata>" + "".join(f'<bk><rc t="1" v="{i}"/></bk>' for i in range(3)) + "</valueMetadata></metadata>",
                 "xl/richData/rdrichvaluestructure.xml": f'<rvStructures xmlns="{rich}"><s t="_linkedentitycore"/><s t="_formattednumber"/><s t="_error"/></rvStructures>',
                 "xl/richData/rdrichvalue.xml": f'<rvData xmlns="{rich}"><rv s="0"><v>1</v></rv><rv s="1"><fb>12.5</fb><v>0</v></rv><rv s="2"><v>8</v></rv></rvData>'}
        data = "".join(f'<row r="{n}"><c r="A{n}" t="e" vm="{n}"><v>#VALUE!</v></c></row>' for n in (1, 2, 3)) + '<row r="4"><c r="A4"><f>A2*2</f><v>24</v></c></row>'
        parts["xl/worksheets/sheet1.xml"] = f'<worksheet xmlns="{MAIN}"><sheetData>{data}</sheetData></worksheet>'
        self.assertEqual(self.check({"S": {"A1": 1}}, extra=parts), {("HIGH", "error-value", "S!A3"), ("HIGH", "old-result", "S!A4")})
        self.assertIn("gives 25", self.message("old-result"))

    def test_circular(self):
        loop = {"A1": formula("B1+1", 0), "B1": formula("C1", 0), "C1": formula("SUM(A1:A2)", 0), "A2": 1}
        self.assertIn(("HIGH", "circular", "S!A1"), self.check({"S": loop}))
        self.assertIn("A1 -> B1 -> C1 -> A1", self.message("circular"))
        self.assertIn(("MEDIUM", "circular", "S!A1"), self.check({"S": loop}, calc='iterate="1"'))
        self.assertEqual(self.check({"S": {"A1": formula("ROW(A1)", 1), "B2": formula("SUBTOTAL(9,B1:B3)", 1), "C3": formula("COLUMNS(A1:C3)", 3), "D4": formula('MID(CELL("filename",D4),1,3)', "a")}}), set())

    def test_long_running_total(self):
        cells = column("A", 1, [1] * 1500) | {f"B{r}": formula(f"SUM(A$1:A{r})", r) for r in range(1, 1501)}
        self.assertEqual(self.check({"S": cells}), set())


class Hidden(WorkbookCase):
    def test_sheets(self):
        sheets = {"Report": {"A1": formula("Rates!A1*2", 4), "A2": formula("Deep!A1", 1)}, "Rates": {"A1": 2, "#state": "hidden"}, "Deep": {"A1": 1, "#state": "veryHidden"}, "Note": {"A1": "x", "#state": "hidden"}}
        self.assertEqual(self.check(sheets), {("LOW", "hidden-sheet", "Rates"), ("MEDIUM", "hidden-sheet", "Deep"), ("LOW", "hidden-sheet", "Note")})
        self.assertIn("Note (1 filled cell)", json.dumps(self.data))
        self.assertEqual(self.check({"S": {"A1": 1}, "Empty": {"#state": "hidden"}}), set())

    def test_links_names_and_modes(self):
        found = self.check({"S": {"A1": formula("[1]Data!A1", 3), "C2": formula("gone*2", 0)}}, links=["file:///C:/Users/somebody/Desktop/Rates%202025.xlsx"], names=[("gone", "Old!#REF!"), ("fine", "S!$A$1")], calc='calcMode="manual"')
        self.assertEqual({(s, r) for s, r, _ in found}, {("MEDIUM", "external-link"), ("HIGH", "dead-name"), ("MEDIUM", "manual-calculation")})
        self.assertIn("Rates 2025.xlsx", self.message("external-link"))
        self.assertNotIn("somebody", json.dumps(self.data))  # a path can hold a person's name

    def test_volatile_and_typed_rates(self):
        cells = {"A1": 10, "A2": 20, "B1": formula("A1*0.18", 1.8), "B2": formula("A2*0.18", 3.6), "C1": formula("NOW()", 46000), "D1": formula("A1*12/100", 1.2), "D2": formula("A2*12/100", 2.4)}
        self.assertEqual(self.check({"S": cells}), {("LOW", "typed-rate", "S!B1"), ("LOW", "volatile", "S!C1")})

    def test_mixed_units(self):
        percent = [{"v": v, "fmt": "percent"} for v in (0.1, 0.2, 0.18, 0.05, 0.3, 0.25)]
        euros = [{"v": v, "fmt": "euro"} for v in (10, 20, 30, 40, 50, 60)]
        for values in (percent + [18], [*percent, {"v": 18, "fmt": "percent"}], [*euros, {"v": 70, "fmt": "dollar"}]):
            self.assertEqual(self.check({"S": column("B", 1, values)}), {("MEDIUM", "mixed-units", "S!B7")})
        key_figures = column("B", 1, percent) | column("C", 1, percent) | {"B7": 2, "C7": 3}  # a row of its own kind
        self.assertEqual(self.check({"S": key_figures}), set())

    def test_value_under_a_merge(self):
        self.assertEqual(self.check({"S": {"A1": 5, "B1": 7, "#merge": ("A1:B1",)}}), {("MEDIUM", "value-under-merge", "S!B1")})
        self.assertEqual(self.check({"S": {"A1": "Title", "#merge": ("A1:B1",)}}), set())


class Input(WorkbookCase):
    def test_tokens(self):
        forms = tool.Forms()
        text = "=IF('My ''Sheet'''!$A$1>1.5e3,SUM(B2:B$9,Sheet2!C:C,3:4),LOG10(X1)&\"A1\")+Table1[[#This Row],[Net]]-[1]x!B2+#REF!"
        form = forms.get(text, 5, 2)
        self.assertEqual([v.relative() for k, v in form.tokens if k == "ref"], ["my 'sheet'!R1C1", "R[-3]C[0]:R9C[0]", "sheet2!C[1]:C[1]", "R[-2]:R[-1]", "R[-4]C[22]", "[1]x!R[-3]C[0]"])
        self.assertEqual(form.functions, {"IF", "SUM", "LOG10"})
        self.assertIs(form, forms.get(text.replace("B2:B$9", "B3:B$9").replace("3:4", "4:5").replace("X1", "X2").replace("x!B2", "x!B3"), 6, 2))

    def test_nothing_to_check(self):
        self.assertEqual(call_main(tool, self.root)[0], 2)
        self.assertEqual(call_main(tool, self.root / "none.xlsx")[0], 2)

    def test_unreadable_files(self):
        for name, data in (("old.xls", b"\xd0\xcf\x11\xe0" + b"0" * 600), ("locked.xlsx", b"\xd0\xcf\x11\xe0" + b"0" * 600), ("torn.xlsx", b"PK\x03\x04 torn")):
            (self.root / name).write_bytes(data)
        code, output = call_main(tool, self.root)
        self.assertEqual(code, 2)
        for words in ("save it as .xlsx", "password", "not a readable Office file"):
            self.assertIn(words, output)

    def test_entities_are_refused(self):
        bomb = f'<!DOCTYPE x [<!ENTITY a "aaaa">]><worksheet xmlns="{MAIN}"><sheetData/></worksheet>'
        for data in (bomb.encode(), bomb.encode("utf-16")):
            code, output = call_main(tool, make_xlsx(self.root / "bomb.xlsx", {"S": {"A1": 1}}, extra={"xl/worksheets/sheet1.xml": data}))
            self.assertEqual(code, 2)
            self.assertIn("DTD", output)

    def test_size_limit(self):
        path, limits = make_xlsx(self.root / "a.xlsx", {"S": {"A1": 1}}), tool.read_workbook.__globals__["Package"].__init__.__globals__
        old, limits["TOTAL_LIMIT"] = limits["TOTAL_LIMIT"], 100
        try:
            code, output = call_main(tool, path)
        finally:
            limits["TOTAL_LIMIT"] = old
        self.assertEqual(code, 2)
        self.assertIn("too large", output)

    def test_sheet_option(self):
        sheets = {"A": {"A1": 5, "A2": formula("A1", 6)}, "B": {"A1": 5, "A2": formula("A1", 7)}}
        self.assertEqual(self.check(sheets, "--sheet", "b"), {("HIGH", "old-result", "B!A2")})
        self.check(sheets, "--sheet", "C")
        self.assertEqual(self.code, 2)

    def test_demo(self):
        before = set(self.root.iterdir())
        code, output = call_main(tool, "--demo")
        self.assertEqual(code, 0)
        for words in ("typed-over-formula", "number-as-text", "range-stops-short", "counted-twice", "hidden-sheet", "made-up budget"):
            self.assertIn(words, output)
        self.assertNotIn("old-result", output)  # the sample's own sums are right
        self.assertEqual(set(self.root.iterdir()), before)

    def test_other_formats(self):
        path = make_xlsx(self.root / "a.xlsx", {"S": {"A1": 5, "A2": formula("A1", 6)}})
        self.assertIn("::error file=", call_main(tool, path, "--format", "github")[1])
        self.assertEqual(json.loads(call_main(tool, path, "--format", "sarif")[1])["runs"][0]["results"][0]["ruleId"], "old-result")


if __name__ == "__main__":
    unittest.main()
