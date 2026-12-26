"""The made-up budget behind `check_workbook.py --demo`: a small .xlsx with five typical mistakes."""

import zipfile
from xml.sax.saxutils import escape

SPACE = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
QUARTERS = "BCDE"


def costs():
    """{cell: value or (formula, stored result)}"""
    rows = [("Rent", 9000, 9000, 9000, 9000), ("Salaries", 42000, 42000, 44500, 44500), ("Travel", 2100, 1850, "900", 2400),
            ("Software", 1200, 1200, 1350, 1350), ("Training", 0, 600, 0, 600)]
    cells = {"A1": "Cost", "F1": "Year"} | {f"{c}1": f"Q{i}" for i, c in enumerate(QUARTERS, 1)}
    for number, (name, *values) in enumerate(rows, 2):
        cells |= {f"A{number}": name} | {f"{c}{number}": v for c, v in zip(QUARTERS, values)}
        cells[f"F{number}"] = f"SUM(B{number}:E{number})", sum(v for v in values if not isinstance(v, str))
    cells["F5"] = 4800  # typed over the formula
    cells["A7"] = "Total"
    for at, letter in enumerate(QUARTERS):
        last = 5 if letter == "E" else 6  # the last quarter forgets the last line
        cells[f"{letter}7"] = f"SUM({letter}2:{letter}{last})", sum(r[at + 1] for r in rows[:last - 1] if not isinstance(r[at + 1], str))
    cells["F7"] = "SUM(F2:F6)", sum(v[1] if isinstance(v, tuple) else v for v in (cells[f"F{r}"] for r in range(2, 7)))
    cells |= {"A9": "Total with training", "F9": ("SUM(F2:F6)+F6", cells["F7"][1] + cells["F6"][1])}
    return cells


def sheet_xml(cells):
    rows = {}
    for place, value in cells.items():
        formula, value = value if isinstance(value, tuple) else (None, value)
        text = f"<f>{escape(formula)}</f>" if formula else ""
        body = f't="inlineStr"><is><t>{escape(value)}</t></is>' if isinstance(value, str) else f">{text}<v>{value}</v>"
        rows.setdefault(int(place[1:]), []).append(f'<c r="{place}" {body}</c>')
    data = "".join(f'<row r="{number}">{"".join(sorted(row))}</row>' for number, row in sorted(rows.items()))
    return f'<worksheet xmlns="{SPACE}"><sheetData>{data}</sheetData></worksheet>'


def write_demo(path):
    links = lambda items: f'<Relationships xmlns="{PACKAGE}">' + "".join(f'<Relationship Id="rId{n}" Type="{OFFICE}/{kind}" Target="{target}"/>' for n, (kind, target) in enumerate(items, 1)) + "</Relationships>"
    pay = {"A1": "Name", "B1": "Pay per year"} | {f"A{n}": f"Person {n - 1}" for n in range(2, 5)} | {f"B{n}": 40000 + 2500 * n for n in range(2, 5)}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("_rels/.rels", links([("officeDocument", "xl/workbook.xml")]))
        archive.writestr("xl/_rels/workbook.xml.rels", links([("worksheet", "worksheets/sheet1.xml"), ("worksheet", "worksheets/sheet2.xml")]))
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{SPACE}" xmlns:r="{OFFICE}"><sheets><sheet name="Costs" sheetId="1" r:id="rId1"/><sheet name="Pay" sheetId="2" state="hidden" r:id="rId2"/></sheets></workbook>')
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml(costs()))
        archive.writestr("xl/worksheets/sheet2.xml", sheet_xml(pay))
