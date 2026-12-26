"""Arithmetic of one invoice: each line, the tax, and the totals, with the rounding rule that explains them."""

import re
from collections import defaultdict
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from pathlib import Path

import apei_report
from tables import TableError, find_column, fold, read_numbers, read_table

CENT = Decimal("0.01")
COLUMNS = {
    "quantity": ["quantity", "qty", "miktar", "adet", "menge", "units", "hours", "saat"],
    "price": ["unit price", "price", "birim fiyat", "birim fiyati", "rate per unit", "einzelpreis", "fiyat", "unit cost"],
    "discount": ["discount %", "discount", "iskonto", "iskonto %", "indirim", "rabatt"],
    "net": ["net", "net amount", "line total", "line net", "net total", "mal hizmet tutari", "ara tutar", "tutar", "amount", "total excl. vat", "line amount", "nettobetrag"],
    "rate": ["vat %", "vat rate", "tax rate", "tax %", "kdv %", "kdv orani", "gst %", "gst rate", "mwst %", "tva %", "sales tax rate"],
    "tax": ["vat amount", "tax amount", "vat", "tax", "kdv tutari", "kdv", "gst", "gst amount", "mwst"],
    "gross": ["gross", "gross amount", "total incl. vat", "line total incl. vat", "kdv dahil tutar", "genel tutar", "total", "toplam"],
}
LABELS = (
    ("gross", r"(grand |invoice )?total( due| payable| amount| incl.*| \(incl.*)?|amount due|balance due|gross( total)?|genel toplam|odenecek( toplam)? tutar|toplam|vergiler dahil toplam.*"),
    ("net", r"sub ?total|net( total)?|total (net|excl.*|before tax)|ara toplam|mal(/| )hizmet toplam.*|matrah|tax ?able amount"),
    ("tax", r"(total )?(vat|tax|gst|sales tax|kdv|mwst|tva|hesaplanan kdv|kdv toplam\w*)( total| amount)?( ?\(?%? ?[\d.,]+ ?%?\)?)?"),
)


TAKEN_OFF = re.compile(r"\b(?:less|minus|paid|payments?|pre-?pa\w+|deposits?|advance|discount|rebate|credit|withh\w+|retention|tevkifat\w*|stopaj\w*|iskonto\w*|indirim\w*|kapora\w*|avans\w*|mahsup\w*|rabatt|skonto|anzahlung\w*|abzug\w*)\b")


def cents(value, rule=ROUND_HALF_UP):
    return value.quantize(CENT, rule)


def show(value):
    return f"{value.quantize(CENT) if value == value.quantize(CENT) else value.normalize():,f}"


def reach(start, steps):
    """The sums that `start` can become with these rows. A discount may be printed without its minus."""
    sums = {start}
    for _, name, value in steps:
        sums = {s + value for s in sums} | {s - value for s in sums if value > 0 and TAKEN_OFF.search(fold(name))}
    return sums


def check_invoice(args, report):
    path, notes = Path(args.invoice).as_posix(), []
    known = {name for names in COLUMNS.values() for name in names}
    table = read_table(args.invoice, known, args.sheet, notes)
    places = {}
    for name, aliases in COLUMNS.items():
        index = find_column(table, aliases)
        if index is not None and index not in places.values():
            places[name] = index
    if "net" not in places and "gross" in places and "tax" not in places:
        places["net"] = places.pop("gross")  # a plain "Total" column without any tax column
    if "net" not in places:
        raise TableError(f"has no column with line amounts that can be recognized. Columns: {', '.join(h for h in table.header if h)}")
    if "price" not in places and "quantity" in places:  # Hours, Rate, Amount
        index = next((i for i, h in enumerate(table.header) if fold(h) in ("rate", "hourly rate", "daily rate", "day rate", "ucret", "saat ucreti", "gunluk ucret", "stundensatz", "satz", "tarif") and i not in places.values()), None)
        if index is not None:
            places["price"] = index
    lines, totals, extras = [], {}, []
    for line, row in table.rows:
        label = next((fold(v).rstrip(": ") for v in row if isinstance(v, str) and re.search(r"[^\W\d]", v)), "")
        filled = sum(v not in ("", None) for v in row)
        kind = next((k for k, pattern in LABELS if re.fullmatch(pattern, label)), None)
        cell = {name: row[index] for name, index in places.items() if index < len(row) and row[index] not in ("", None) and fold(row[index]).rstrip(": ") != label}
        if kind and filled > 3 and (cell.get("price") is not None or not cell):
            kind = None  # a product that is called "Total ..."
        if kind and len(cell.keys() & {"net", "tax", "gross"}) > 1:  # a total row with one sum under each column
            for name in cell.keys() & {"net", "tax", "gross"}:
                totals.setdefault(name, []).append((line, cell[name]))
        elif kind == "gross" and "net" in cell and ("quantity" in cell or filled > 3) and {"tax", "gross", "rate"} & places.keys():
            totals.setdefault("net", []).append((line, cell["net"]))
        elif kind:
            totals.setdefault(kind, []).append((line, next(v for v in reversed(row) if v not in ("", None))))
        elif filled > 1:
            # below the first subtotal, a row without quantity and price is shipping, a deposit, or a tax held back
            below = "net" in totals and "quantity" in places and not cell.keys() & {"quantity", "price"}
            (extras if below else lines).append((line, row))
    if len(extras) > 6 or extras and any(line > extras[0][0] for line, _ in lines):  # sections, each with its own subtotal
        lines, extras = sorted(lines + extras, key=lambda item: item[0]), []
    values, styles = {}, set()
    for name, index in places.items():
        cells = [(line, row[index] if index < len(row) else "") for line, row in lines]
        percent = [(line, re.sub(r"%", "", v).strip() if isinstance(v, str) else v) for line, v in cells]
        numbers, problems, style = read_numbers(percent, args.decimal)
        if style is None:
            line, value, why = problems[-1]
            raise TableError(f"row {line}, column '{table.header[index]}': \"{value}\" {why}. Say which mark is the decimal one with --decimal")
        styles.add(style)
        for line, value, why in problems:
            report.skip(f"{path}:{line}", f"'{table.header[index]}' is \"{value[:40]}\", which {why}")
        values[name] = dict(numbers)
        values[name, "percent"] = {line for line, v in cells if isinstance(v, str) and "%" in v}
    style = args.decimal or ("," if "," in styles else ".")
    stated = {}
    for kind, items in totals.items():
        numbers = [read_numbers([(line, value)], style)[0] for line, value in items]
        numbers = [n[0][1] for n in numbers if n and n[0][1] is not None]
        if numbers:
            stated[kind] = (sum(numbers, Decimal(0)) if kind == "tax" else numbers[-1], items[-1][0])
        if kind == "net" and len(numbers) > 1 and not extras and sum(numbers, Decimal(0)) == sum((n for n in values["net"].values() if n), Decimal(0)):
            stated[kind] = (sum(numbers, Decimal(0)), items[-1][0])  # a subtotal for each section
    steps = []
    for line, row in extras:
        numbers = read_numbers([(line, next(v for v in reversed(row) if v not in ("", None)))], style)[0]
        if not numbers or numbers[0][1] is None:
            report.skip(f"{path}:{line}", "a row below the subtotal has no amount that can be read")
        else:
            steps.append((line, apei_report.one_line(next((v for v in row if isinstance(v, str) and re.search(r"[^\W\d]", v)), "?"), 40), numbers[0][1]))
    if steps:
        notes.append("Counted as additions or deductions, because they stand below the subtotal: " + ", ".join(f"{name} {show(value)}" for _, name, value in steps) + ".")
    for kind in ("net", "tax", "gross"):
        given = getattr(args, f"{kind}_total")
        if given is not None:
            stated[kind] = (given, 0)
    net = {line: n for line, n in values["net"].items() if n is not None}
    if not net:
        raise TableError("has no invoice lines with an amount")
    report.checked = 1
    rates = {line: r for line, r in values.get("rate", {}).items() if r is not None}
    if rates and max(rates.values()) < 1 and any(rates.values()) and not values.get(("rate", "percent")):
        rates = {line: r * 100 for line, r in rates.items()}
        notes.append("Tax rates below 1 were read as fractions: 0.2 is 20%.")
    for line, amount in net.items():
        quantity, price = values.get("quantity", {}).get(line), values.get("price", {}).get(line)
        if quantity is not None and price is not None:
            exact = quantity * price
            discount = values.get("discount", {}).get(line) or Decimal(0)
            header = fold(table.header[places["discount"]]) if "discount" in places else ""
            options = [exact - discount] if discount and "%" not in header and line not in values["discount", "percent"] else []
            if not options or 0 < discount <= 100:
                options.append(exact * (100 - discount) / 100)
            if all(abs(amount - option) > CENT / 2 and amount != cents(option, ROUND_HALF_EVEN) for option in options):
                report.add("HIGH", "line-amount", path, line, f"Quantity times price{' less discount' if discount else ''} is {show(cents(options[-1]))}, but the line says {show(amount)}.", f"{quantity.normalize():f} x {price.normalize():f}" + (f", discount {discount.normalize():f}" if discount else ""))
        tax, gross = values.get("tax", {}).get(line), values.get("gross", {}).get(line)
        if tax is not None and line in rates and abs(tax - amount * rates[line] / 100) > CENT / 2:
            report.add("HIGH", "line-tax", path, line, f"{rates[line].normalize():f}% of {show(amount)} is {show(cents(amount * rates[line] / 100))}, but the line says {show(tax)}.")
        if gross is not None and tax is not None and gross != amount + tax:
            report.add("HIGH", "line-gross", path, line, f"{show(amount)} plus tax {show(tax)} is {show(amount + tax)}, but the line says {show(gross)}.")
    net_sum = sum(net.values(), Decimal(0))
    # "Subtotal, Discount, Net": the lines belong to the first of the two
    above = [step for step in steps if "net" in stated and step[0] < stated["net"][1]]
    below = [step for step in steps if step not in above and ("gross" not in stated or not stated["gross"][1] or step[0] < stated["gross"][1])]
    if "net" in stated and stated["net"][0] not in reach(net_sum, above):
        report.add("HIGH", "net-total", path, stated["net"][1], f"The lines add up to {show(net_sum)}, the net total says {show(stated['net'][0])}: a difference of {show(stated['net'][0] - net_sum)}.")
    base = stated["net"][0] if "net" in stated else net_sum
    tax_total = None
    if "tax" in stated:
        tax_total = stated["tax"][0]
        if not rates and tax_total and base:
            notes.append(f"No tax rate per line; the stated tax is {(tax_total / base * 100).quantize(CENT)}% of the net total.")
        elif rates:
            check_tax(args, report, path, net, rates, base if steps else None, tax_total, stated["tax"][1], notes)
    elif any(v is not None for v in values.get("tax", {}).values()):
        tax_total = sum((v for v in values["tax"].values() if v is not None), Decimal(0))
    if "gross" in stated:
        expected = base + (tax_total or Decimal(0))
        expected = min(reach(expected, below), key=lambda value: abs(stated["gross"][0] - value))
        gap = stated["gross"][0] - expected
        extra = "".join(f", with {name} {show(value)}," for _, name, value in below)
        if tax_total is None and rates and any(rates.values()):
            report.skip(path, "no tax total was found, so the grand total was not checked")
        elif gap and abs(gap) <= Decimal("0.05"):
            report.add("MEDIUM", "gross-total", path, stated["gross"][1], f"Net {show(base)} plus tax {show(tax_total or Decimal(0))}{extra} is {show(expected)}, the total says {show(stated['gross'][0])}. A difference this small is usually rounding; an invoice should show it on its own line.")
        elif gap:
            report.add("HIGH", "gross-total", path, stated["gross"][1], f"Net {show(base)} plus tax {show(tax_total or Decimal(0))}{extra} is {show(expected)}, but the total says {show(stated['gross'][0])}: a difference of {show(gap)}.")
    if not stated:
        report.skip(path, "no totals were found; give them with --net-total, --tax-total, --gross-total")
    notes.append(f"{len(net)} lines, net {show(net_sum)}. Columns: " + ", ".join(f"{name} '{table.header[index]}'" for name, index in places.items()) + ".")
    if "quantity" in places and "price" not in places:
        notes.append("No price column was recognized, so quantity times price was not checked. Columns: " + ", ".join(h for h in table.header if h) + ".")
    for note in notes:
        report.note(note)


def check_tax(args, report, path, net, rates, other_base, tax_total, line, notes):
    """Two legal roundings give two totals that differ by some cents; name the one the invoice uses."""
    missing = [n for n in net if n not in rates]
    if missing:
        report.skip(f"{path}:{missing[0]}", f"{len(missing)} lines have no tax rate, so the tax total was not checked")
        return
    groups = defaultdict(Decimal)
    for number, amount in net.items():
        groups[rates[number]] += amount
    by_line = sum((cents(amount * rates[n] / 100) for n, amount in net.items()), Decimal(0))
    by_rate = sum((cents(amount * rate / 100) for rate, amount in groups.items()), Decimal(0))
    detail = "; ".join(f"{rate.normalize():f}% of {show(amount)} = {show(cents(amount * rate / 100))}" for rate, amount in sorted(groups.items()))
    fits = [name for name, value in (("total", by_rate), ("line", by_line)) if value == tax_total]
    if not fits and other_base is not None and len(groups) == 1 and cents(other_base * next(iter(groups)) / 100) == tax_total:
        notes.append(f"Tax: {next(iter(groups)).normalize():f}% of {show(other_base)} = {show(tax_total)}.")
    elif not fits and other_base is not None:
        report.skip(f"{path}:{line}" if line else path, f"the tax total {show(tax_total)} does not follow from the lines alone (they give {show(by_rate)}); rows below the subtotal, such as shipping or a discount, may change the tax")
    elif not fits:
        report.add("HIGH", "tax-total", path, line, f"The tax total says {show(tax_total)}. Tax on the sum per rate gives {show(by_rate)}, tax rounded on each line gives {show(by_line)}. Neither fits.", detail)
    elif args.rounding and args.rounding not in fits:
        report.add("HIGH", "tax-rounding", path, line, f"The tax total {show(tax_total)} fits rounding per {'rate' if fits[0] == 'total' else 'line'}, not the rule you asked for, which gives {show(by_line if args.rounding == 'line' else by_rate)}.", detail)
    elif by_rate == by_line:
        notes.append(f"Tax: {detail}. Both roundings (per line, per rate) give {show(tax_total)}.")
    else:
        used = "the sum per rate, rounded once" if fits[0] == "total" else "each line, rounded, then added"
        notes.append(f"Tax rounding rule: {used} = {show(tax_total)}. The other rule would give {show(by_line if fits[0] == 'total' else by_rate)}.")
        if fits[0] == "line":
            report.add("LOW", "tax-rounding", path, line, "The tax is rounded on each line. European e-invoices (EN 16931, rule BR-CO-17) calculate it on the sum per rate, so an electronic invoice with this total can be refused.", detail)
