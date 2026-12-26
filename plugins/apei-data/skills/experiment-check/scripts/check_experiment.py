#!/usr/bin/env python3
"""Plans an A/B test and says whether its result may be read.

    check_experiment.py plan --baseline 4% --mde 10% --per-day 5000
    check_experiment.py read --control 480/12000 --variant 560/12000 --planned 12000 --days 14
    check_experiment.py read --csv results.csv --arm group --metric revenue --unit user_id --planned 12000
    check_experiment.py srm 50210/48900
    check_experiment.py adjust 0.012 0.034 0.21
    check_experiment.py looks --looks 5

Standard library only, Python 3.10 or newer. No network.

Exit codes: 0 = calculated, and the result may be read; 1 = do not read it (the split is wrong, units are in two arms, or the
planned sample is not reached); 2 = the input could not be used.
"""

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import stats  # noqa: E402

SRM_LIMIT = 0.001
CONTROL_NAMES = ("control", "a", "ctrl", "baseline", "holdout", "0", "false", "off", "original")


class InputError(ValueError):
    pass


def amount(text):
    """'4%' -> 0.04, '%4,5' -> 0.045, '0,04' -> 0.04, '1,200' -> 1200, '1.234,56' -> 1234.56"""
    shown = str(text).strip()
    percentage = shown.startswith("%") or shown.endswith("%")
    text = re.sub(r"_|(?<=\d)[ \u00a0\u202f](?=\d{3})", "", shown).strip("% ")
    if re.fullmatch(r"[-+]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?", text) and not (percentage and text.count(",") == 1 and "." not in text):
        text = text.replace(",", "")
    elif re.fullmatch(r"[-+]?[1-9]\d{0,2}(?:(?:\.\d{3})+,\d+|(?:\.\d{3}){2,})", text) or re.fullmatch(r"[-+]?\d*,\d+", text):
        text = text.replace(".", "").replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        raise InputError(f"`{shown}` is not a number (write 0.04 or 4%)") from None
    if not math.isfinite(value):
        raise InputError(f"`{shown}` is not a finite number")
    return value / 100 if percentage else value


def whole(text):
    """A number of units. It has no fraction, so 12,000 and 12.000 and 12 000 are all twelve thousand."""
    text = str(text).strip()
    if re.fullmatch(r"[1-9]\d{0,2}(?:([.,_ \u00a0\u202f'])\d{3})(?:\1\d{3})*", text):
        return int(re.sub(r"\D", "", text))
    if not re.fullmatch(r"\d+(?:\.0+)?", text):
        raise InputError(f"`{text}` is not a whole number of units, for example 12000")
    return int(text.split(".")[0])


def units(text):
    """An argparse type."""
    try:
        return whole(text)
    except InputError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def listed(text):
    """The parts of `a,b,c`, or of `a;b;c` where the comma is the decimal mark."""
    return text.split(";" if ";" in text else ",")


def fraction(text):
    parts = text.split("/")
    if len(parts) != 2:
        raise InputError(f"`{text}` has to be events/units, for example 480/12000")
    count, total = map(whole, parts)
    if not 0 <= count <= total or not total:
        raise InputError(f"`{text}`: there cannot be more events than units. For events per unit above one use --csv or --control-mean")
    return count, total


def effect(text, base):
    """The smallest effect worth finding, as an absolute difference: 10% is relative, 0.4pp is absolute, abs:3 is absolute."""
    text = text.strip()
    if text.startswith("%"):
        text = text[1:] + "%"
    if text.endswith("pp"):
        return amount(text[:-2]) / 100
    if text.startswith("abs:"):
        return amount(text[4:])
    if not text.endswith("%"):
        raise InputError(f"--mde {text}: write 10% for a relative change, 0.4pp for percentage points, or abs:3 for a difference in units")
    return amount(text) * base


def percent(value, digits=2):
    return f"{100 * value:.{digits}f}%"


def signed(value, digits=2):
    return f"{100 * value:+.{digits}f}%"


def small(p):
    return "p < 0.0001" if p < 0.0001 else f"p = {p:.4f}"


def show(value):
    return f"{value:,.4g}" if abs(value) < 10_000 else f"{value:,.0f}"


class Result(apei_report.Report):
    """A report that also carries the numbers for --format json."""

    def __init__(self, unit):
        super().__init__("experiment-check", unit)
        self.numbers, self.verdict = {}, ""

    def as_json(self, code):
        data = json.loads(super().as_json(code))
        return json.dumps({**data, "verdict": self.verdict, "results": self.numbers}, indent=2, ensure_ascii=False)

    def end(self, args, verdict=""):
        if verdict:
            self.verdict = verdict.split(":")[0].lower()
            self.note(f"VERDICT  {verdict}")
        return self.finish(args)


# ---------------------------------------------------------------- plan

def plan(args):
    report = Result("plan")
    alpha, power, arms = amount(args.alpha), amount(args.power), args.arms
    if not 0 < alpha < 0.5 or not 0.5 <= power < 1 or arms < 2:
        raise InputError("alpha has to be between 0 and 0.5, power between 0.5 and 1, and there are at least 2 arms")
    each = alpha / (arms - 1)
    means = args.mean is not None
    if means == (args.baseline is not None) or means and args.sd is None:
        raise InputError("give --baseline for a rate, or --mean and --sd for an average")
    base = amount(args.mean if means else args.baseline)
    if means and amount(args.sd) <= 0 or not means and not 0 < base < 1:
        raise InputError("--sd has to be positive" if means else "--baseline has to be between 0 and 1, for example 4% or 0.04")
    ratio = args.ratio

    def reach(n, delta):
        other = max(2, round(n * ratio))
        if means:
            return stats.power_means(delta, amount(args.sd), n, other, each)
        return stats.power_proportions(base, base + delta, n, other, each)
    unit = show if means else percent
    if args.n:
        limit = 100 * amount(args.sd) if means else (1 - base) * (1 - 1e-9)
        delta = stats.solve(lambda d: reach(args.n, d) - power, 0, limit)
        if reach(args.n, delta) < power - 1e-6:
            raise InputError(f"with {args.n:,} units in each arm no effect reaches this power")
        report.note(f"With {args.n:,} units in the control arm: the smallest effect found with {power:.0%} power is {unit(delta)} absolute, {signed(delta / base)[1:] if base else 'n/a'} relative ({unit(base)} to {unit(base + delta)}).")
        report.numbers = {"n_control": args.n, "minimum_detectable_effect": delta}
        n = args.n
    else:
        if not args.mde:
            raise InputError("give --mde (the smallest change that would matter to you), or --n to see what a sample can find")
        delta = effect(args.mde, base)
        if not delta or not means and not 0 < base + delta < 1:
            raise InputError("--mde leads to a rate outside 0 to 1, or is zero")
        n = stats.sample_size(lambda k: reach(k, delta), power)
        report.note(f"Units needed: {n:,} in the control arm{f', {round(n * ratio):,} in each variant' if ratio != 1 else ', the same in each variant'}. "
                    f"This finds a change from {unit(base)} to {unit(base + delta)} ({signed(delta / base) if base else unit(delta)} relative) in {power:.0%} of tests, with {alpha:.0%} false alarms when nothing changes (two-sided).")
        report.numbers = {"n_control": n, "n_variant": round(n * ratio), "effect": delta}
    total = n + round(n * ratio) * (arms - 1)
    if arms > 2:
        report.note(f"{arms - 1} variants are compared with one control, so each comparison uses alpha {each:.4g} (Bonferroni).")
    report.note(f"All arms together: {total:,} units.")
    if args.per_day:
        if not whole(args.per_day):
            raise InputError("--per-day has to be more than zero")
        days = math.ceil(total / whole(args.per_day))
        weeks = max(1, math.ceil(days / 7))
        report.numbers.update(total=total, days=days, planned_days=7 * weeks)
        report.note(f"Duration: {days:,} days at {whole(args.per_day):,} new units per day. Run {weeks} full week{'' if weeks == 1 else 's'} ({7 * weeks} days), because weekdays differ from weekends.")
        if weeks == 1:
            report.add("LOW", "short-test", "", 0, "One week shows one weekend, and users who react to anything new. Two full weeks are safer.")
        if days > 56:
            report.add("MEDIUM", "long-test", "", 0, f"{days} days is too long for most tests: cookies expire, and the product changes. Test a larger effect, use a metric closer to the change, or reduce the variance with --covariate.")
    if not means and min(base, base + delta) * n < 10:
        report.add("MEDIUM", "few-events", "", 0, "Fewer than 10 events are expected in an arm, so the formula is not exact. Plan a longer test.")
    report.note("Write these numbers down before the start: the metric, the sample, and the day on which you will read the result.")
    report.checked = 1
    return report.end(args)


# ---------------------------------------------------------------- the split

def sample_ratio(counts, expected):
    """(p-value, expected counts) of a chi-square test of the split."""
    total, weight = sum(counts), sum(expected)
    wanted = [total * e / weight for e in expected]
    statistic = sum((c - w) ** 2 / w for c, w in zip(counts, wanted))
    return stats.chi_square_tail(statistic, len(counts) - 1), wanted


def parts(text, count):
    values = [amount(p) for p in re.split(r"[/:;]" if re.search(r"[/:;]", text) else ",", text)]
    if len(values) != count or min(values) <= 0:
        raise InputError(f"--expected needs {count} positive parts, for example 50/50")
    return values


def check_ratio(report, counts, expected, names):
    chance, wanted = sample_ratio(counts, expected)
    report.numbers["sample_ratio_p"] = chance
    listed = ", ".join(f"{n} {c:,} (expected {w:,.0f})" for n, c, w in zip(names, counts, wanted))
    if chance < SRM_LIMIT:
        report.add("HIGH", "sample-ratio-mismatch", "", 0, f"The arms do not have the planned sizes: {listed}, {small(chance)}. Users are missing or counted twice in one arm, and those are rarely average users, so any difference in the metrics can come from that. "
                   "Do not read the metrics. Find the cause: assignment, redirects, bots, logging, or a filter applied after the assignment.")
        return False
    verdict = "no sign of a sample ratio mismatch" if chance >= 0.05 else f"uneven, but not below the limit of {SRM_LIMIT:g} for a mismatch; look at it again with more data"
    report.note(f"Split: {listed}, {small(chance)}: {verdict}.")
    return True


def srm(args):
    report = Result("split")
    counts = [whole(c) for c in re.split(r"[/ ]+", " ".join(args.counts).strip())]
    if len(counts) < 2 or min(counts) < 0 or not sum(counts):
        raise InputError("give the number of units in each arm, for example 50210/48900")
    good = check_ratio(report, counts, parts(args.expected, len(counts)) if args.expected else [1] * len(counts), [f"arm {n}" for n in range(1, len(counts) + 1)])
    report.checked = 1
    return report.end(args, "" if good else "do not read yet: the split is wrong")


def adjust(args):
    report = Result("p-value")
    values = [amount(v) for v in args.p]
    if any(not 0 <= v <= 1 for v in values):
        raise InputError("p-values are between 0 and 1")
    alpha, first, second = amount(args.alpha), stats.holm(values), stats.benjamini_hochberg(values)
    report.note(f"{'p':>10} {'Holm':>10} {'BH':>10}")
    for value, one, two in zip(values, first, second):
        report.note(f"{value:>10.4g} {one:>10.4g} {two:>10.4g}")
    report.note(f"Under {alpha:g}: {sum(v < alpha for v in values)} raw, {sum(v < alpha for v in first)} with Holm (at most {alpha:.0%} chance of any false alarm), "
                f"{sum(v < alpha for v in second)} with Benjamini-Hochberg (at most {alpha:.0%} of the findings are false on average). Count every metric and segment that you looked at, not only the good ones.")
    report.numbers = {"p": values, "holm": first, "benjamini_hochberg": second}
    report.checked = len(values)
    return report.end(args)


def shares_of(args):
    if args.at:
        shares = [amount(s) for s in listed(args.at)]
        if shares != sorted(set(shares)) or not 0 < shares[0] or shares[-1] > 1 + 1e-9:
            raise InputError("--at needs growing shares of the planned sample up to 1, for example 0.25,0.5,1")
        return shares
    if not args.looks or not 1 <= args.looks <= 60:
        raise InputError("--looks has to be between 1 and 60")
    return [n / args.looks for n in range(1, args.looks + 1)]


def looks(args):
    report = Result("look")
    alpha, shares, kind = amount(args.alpha), shares_of(args), "Pocock" if args.spending == "pocock" else "O'Brien-Fleming"
    limits = stats.bounds(shares, alpha, stats.spend_pocock if args.spending == "pocock" else stats.spend_obrien_fleming)
    report.note(f"{'look':>4} {'share':>7} {'|z| over':>9} {'p under':>10}")
    for number, (share, limit) in enumerate(zip(shares, limits), 1):
        report.note(f"{number:>4} {share:>7.1%} {limit:>9.3f} {math.erfc(limit / math.sqrt(2)):>10.2g}")
    report.note(f"Stop early only when |z| is over the limit of that look. All looks together keep the false alarms at {alpha:.0%} (Lan-DeMets, {kind} type).")
    report.numbers = {"shares": shares, "z": limits}
    report.checked = len(shares)
    return report.end(args)


# ---------------------------------------------------------------- read: input

class Arm:
    """One arm. Rates have `events`; everything else has a mean and the variance of one unit."""

    def __init__(self, name, n, events=None, mean=None, variance=None, moments=None):
        self.name, self.n, self.events, self.mean, self.variance, self.moments = name, n, events, mean, variance, moments


def from_flags(args):
    if args.control:
        arms = [Arm("control", total, events=count) for count, total in [fraction(args.control)]]
        arms += [Arm(f"variant {i}" if len(args.variant or ()) > 1 else "variant", total, events=count) for i, (count, total) in enumerate(map(fraction, args.variant or ()), 1)]
        return [("rate", arms)]
    arms = []
    for number, text in enumerate([args.control_mean, *(args.variant_mean or ())]):
        given = listed(text)
        if len(given) != 3:
            raise InputError(f"`{text}` has to be mean,standard deviation,units, for example 25.4,40.1,12000, or with decimal commas 25,4;40,1;12000")
        values = [amount(given[0]), amount(given[1]), whole(given[2])]
        if values[1] < 0 or values[2] < 2:
            raise InputError(f"`{text}`: a standard deviation is not negative, and an arm has at least two units")
        arms.append(Arm("control" if not number else f"variant {number}" if len(args.variant_mean or ()) > 1 else "variant", values[2], mean=values[0], variance=values[1] ** 2))
    return [("mean", arms)]


NOTHING = ("", "na", "nan", "null", "none")
_POINT = re.compile(r"[-+]?(?:\d+|[1-9]\d{0,2}(?:,\d{3})+)?(?:\.\d+)?\Z")
_COMMA = re.compile(r"[-+]?(?:\d+|[1-9]\d{0,2}(?:\.\d{3})+)?(?:,\d+)?\Z")


def decimal_mark(path, columns, delimiter):
    """"," or "." for the numbers of a file. A cell such as 1.234 fits both, so other cells have to decide."""
    proof, unsure = {}, 0
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, delimiter=delimiter)
        for row in reader:
            for column in columns:
                text = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d)", "", (row.get(column) or "").strip())
                if "," not in text and "." not in text or "e" in text.lower():
                    continue
                if re.fullmatch(r"[-+]?[1-9]\d{0,2}[.,]\d{3}", text):
                    if "," in text or delimiter == ";":
                        unsure = unsure or reader.line_num
                elif _POINT.match(text) or _COMMA.match(text):
                    proof.setdefault("." if _POINT.match(text) else ",", (reader.line_num, column))
    if len(proof) == 2:
        (one, first), (two, second) = proof["."], proof[","]
        raise InputError(f"line {one} (`{first}`) has a decimal point and line {two} (`{second}`) a decimal comma, so the numbers cannot be read in one way. Get the file again in one format")
    if unsure and not proof:
        raise InputError(f"line {unsure}: a number such as 1.234 or 1,234 can be one and a bit or more than a thousand, and no other cell says which. Give --decimal comma or --decimal point")
    return next(iter(proof), ".")


def value_of(row, column, line, decimal="."):
    text = (row.get(column) or "").strip()
    if text.lower() in NOTHING:
        return None
    if text.lower() in ("true", "false"):
        return float(text.lower() == "true")
    plain = text if text.isdigit() else re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3})", "", text)
    if decimal == "," and re.search(r"\d[eE][-+]?\d", plain):
        plain = plain.replace(",", ".")
    elif decimal == ",":
        plain = plain.replace(".", "").replace(",", ".") if _COMMA.match(plain) else ""
    elif "," in plain:
        plain = plain.replace(",", "") if _POINT.match(plain) else ""
    try:
        value = float(plain)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise InputError(f"line {line}: `{column}` holds text that is not a number{' with a decimal comma' if decimal == ',' else ''}. Run table-check on the file first")
    return value


def from_csv(args, report):
    """Reads one row per unit, or adds up the rows of each unit when --unit names it."""
    metrics = args.metric or []
    if not metrics or not args.arm:
        raise InputError("--csv needs --arm (the column with the variant) and --metric")
    needed = [args.arm, *metrics, *([args.denominator] if args.denominator else []), *([args.covariate] if args.covariate else []), *([args.unit] if args.unit else [])]
    known_units, arms, empty, rows, flags = {}, {}, dict.fromkeys(metrics, 0), 0, set(metrics)
    csv.field_size_limit(2 ** 31 - 1)
    with open(args.csv, encoding="utf-8-sig", newline="") as file:
        first = file.readline()
        delimiter = max(",;\t|", key=first.count)
        file.seek(0)
        reader = csv.DictReader(file, delimiter=delimiter)
        absent = [c for c in needed if c not in (reader.fieldnames or ())]
        if absent:
            raise InputError(f"{args.csv} has no column {', '.join(f'`{c}`' for c in absent)}")
        numbers = [*metrics, *filter(None, (args.denominator, args.covariate))]
        mark = {"comma": ",", "point": "."}.get(args.decimal) or decimal_mark(args.csv, numbers, delimiter)
        if mark == ",":
            report.note(f"The numbers in {args.csv} were read with a decimal comma (12,5).")
        once_each = [m in (args.once or ()) for m in metrics]
        for row in reader:
            rows += 1
            name = (row[args.arm] or "").strip()
            if not name:
                raise InputError(f"line {reader.line_num}: no value in `{args.arm}`")
            values = []
            for metric in metrics:
                value = value_of(row, metric, reader.line_num, mark)
                empty[metric] += value is None
                values.append(value or 0.0)
                if value not in (None, 0.0, 1.0):
                    flags.discard(metric)
            below = value_of(row, args.denominator, reader.line_num, mark) or 0.0 if args.denominator else 1.0
            before = value_of(row, args.covariate, reader.line_num, mark) or 0.0 if args.covariate else 0.0
            if args.unit:
                known = known_units.setdefault(row[args.unit], [set(), [0.0] * len(metrics), 0.0, before])
                known[0].add(name)
                known[1] = [max(a, b) if once else a + b for a, b, once in zip(known[1], values, once_each)]
                known[2] += below if args.denominator else 0.0
            else:
                add_unit(arms, name, values, below, before)
    if args.once and (not args.unit or set(args.once) - flags):
        raise InputError("--once needs --unit" if not args.unit else f"--once: {', '.join(f'`{m}`' for m in args.once if m not in flags)} has to be a --metric with only 0 and 1")
    if args.unit:
        both = sum(len(u[0]) > 1 for u in known_units.values())
        if both:
            report.add("HIGH" if both >= 0.001 * len(known_units) else "MEDIUM", "unit-in-two-arms", args.csv, 0, f"{both:,} of {len(known_units):,} units (`{args.unit}`) are in more than one arm, so they saw both versions. They were left out here. Find out why the assignment changed; it often goes with a wrong split.")
        for names, sums, below, before in known_units.values():
            if len(names) == 1:
                add_unit(arms, next(iter(names)), sums, below if args.denominator else 1.0, before)
        if rows > len(known_units):
            report.note(f"{rows:,} rows were added up to {len(known_units):,} units, because the units were assigned to the arms, not the rows.")
            sums = [m for m in metrics if m in flags and m not in (args.once or ()) and not args.denominator]
            if sums:
                report.add("LOW", "flags-added-up", args.csv, 0, f"{', '.join(f'`{m}`' for m in sums)}: only 0 and 1, and a unit has several rows, so the numbers below are the average count for one unit and not a rate. For the share of units with at least one, add {' '.join(f'--once {m}' for m in sums)}.")
    elif rows:
        report.add("LOW", "no-unit", args.csv, 0, "Every row was taken as one independent unit. If a user can have several rows, give --unit, or the p-value will be far too small.")
    for metric, count in empty.items():
        if count:
            report.add("LOW", "empty-values", args.csv, 0, f"{count:,} empty values of `{metric}` were counted as 0. That is right when empty means that nothing happened, and wrong when it means that nobody measured.")
    if len(arms) < 2:
        raise InputError(f"`{args.arm}` has {len(arms)} value(s); at least two arms are needed")
    if len(arms) > 20:
        raise InputError(f"`{args.arm}` has {len(arms)} different values. Is this the column with the arm?")
    names = sorted(arms)
    control = args.control_name or next((n for wanted in CONTROL_NAMES for n in names if n.lower() == wanted), None)
    if control not in arms:
        raise InputError(f"which arm is the control? Give --control-name with one of: {', '.join(names)}")
    names = [control, *(n for n in names if n != control)]
    result = []
    for index, metric in enumerate(metrics):
        ready, kind = [], "ratio" if args.denominator else "mean"
        moments = [arms[n][index] for n in names]
        if min(m.n for m in moments) < 2:
            raise InputError("an arm has fewer than two units")
        if args.denominator and any(m.d <= 0 for m in moments):
            raise InputError(f"the sum of `{args.denominator}` is zero in an arm")
        if not args.denominator and not args.covariate and all(m.binary for m in moments):
            kind = "rate"
        theta = middle = 0.0
        if args.covariate:
            if args.denominator:
                raise InputError("--covariate and --denominator cannot be used together")
            spread = sum(m.xx for m in moments)
            theta = sum(m.xy for m in moments) / spread if spread else 0.0
            middle = sum(m.x * m.n for m in moments) / sum(m.n for m in moments)
            saved = 1 - sum(m.yy - 2 * theta * m.xy + theta * theta * m.xx for m in moments) / (sum(m.yy for m in moments) or 1)
            report.note(f"{metric}: `{args.covariate}` removes {saved:.0%} of the variance (CUPED). It must have been measured before the test began.")
        for name, m in zip(names, moments):
            if kind == "rate":
                ready.append(Arm(name, m.n, events=round(m.y * m.n)))
            elif kind == "ratio":
                value, variance = m.ratio()
                ready.append(Arm(name, m.n, mean=value, variance=variance, moments=m))
            else:
                variance = max(0.0, (m.yy - 2 * theta * m.xy + theta * theta * m.xx) / (m.n - 1))
                ready.append(Arm(name, m.n, mean=m.y - theta * (m.x - middle), variance=variance, moments=m))
        result.append((kind, ready, metric))
    return result


class Column(stats.Moments):
    binary = True

    def add(self, y, d=1.0, x=0.0):
        super().add(y, d, x)
        if y not in (0.0, 1.0):
            self.binary = False


def add_unit(arms, name, values, below, before):
    for column, value in zip(arms.setdefault(name, [Column() for _ in values]), values):
        column.add(value, below, before)


# ---------------------------------------------------------------- read: judgment

def compare(kind, control, variant, alpha):
    """{difference, low, high, p, z, error, relative...} for variant minus control."""
    if kind == "rate":
        x1, n1, x2, n2 = control.events, control.n, variant.events, variant.n
        low, high = stats.newcombe(x1, n1, x2, n2, alpha)
        z, p = stats.pooled_z(x1, n1, x2, n2)
        pooled = (x1 + x2) / (n1 + n2)
        exact = min(n1, n2) * min(pooled, 1 - pooled) < 5
        if exact:
            p = stats.fisher(x1, n1, x2, n2)
        a, b = x1 / n1, x2 / n2
        error = math.sqrt(a * (1 - a) / n1 + b * (1 - b) / n2)
        relative = stats.relative_interval(x1, n1, x2, n2, alpha)
        return {"control": a, "variant": b, "difference": b - a, "low": low, "high": high, "p": p, "z": z, "error": error, "relative": b / a - 1 if a else None, "relative_low": relative and relative[0], "relative_high": relative and relative[1],
                "method": "Fisher's exact test, Newcombe interval" if exact else "z test, Newcombe interval", "few": exact}
    difference, low, high, p, error = stats.welch(control.mean, control.variance, control.n, variant.mean, variant.variance, variant.n, alpha)
    base = control.mean
    return {"control": base, "variant": variant.mean, "difference": difference, "low": low, "high": high, "p": p, "z": difference / error if error else 0.0, "error": error, "relative": difference / base if base else None, "relative_low": None,
            "relative_high": None, "method": "Welch t test" + (", delta method for the ratio" if kind == "ratio" else ""), "few": min(control.n, variant.n) < 30}


def read(args):
    report = Result("comparison")
    alpha = amount(args.alpha)
    if not 0 < alpha < 0.5:
        raise InputError("--alpha has to be between 0 and 0.5")
    if args.csv:
        metrics = from_csv(args, report)
    elif args.control and args.variant or args.control_mean and args.variant_mean:
        metrics = [(*m, args.name) for m in from_flags(args)]
    else:
        raise InputError("give --control and --variant (events/units), --control-mean and --variant-mean (mean,sd,units), or --csv")
    if args.always_valid and not args.planned:
        raise InputError("--always-valid needs --planned, the sample for which the interval should be narrowest")
    if args.look and not (args.looks or args.at):
        raise InputError("--look needs --looks or --at, the plan that was fixed before the start")

    arms = metrics[0][1]
    good = check_ratio(report, [a.n for a in arms], parts(args.expected, len(arms)) if args.expected else [1] * len(arms), [a.name for a in arms])
    if args.days is not None and (args.days < 7 or args.days % 7):
        report.add("LOW", "part-of-a-week", "", 0, f"The test ran {args.days} days, which is not a whole number of weeks. Weekend users differ from weekday users.")
    smallest = min(a.n for a in arms)
    share = min(1.0, smallest / args.planned) if args.planned else 1.0
    early = bool(args.planned) and smallest < 0.99 * args.planned
    limit, factor, each = None, None, alpha / max(1, len(arms) - 1)
    if args.look:
        shares = shares_of(args)
        if not 1 <= args.look <= len(shares):
            raise InputError(f"--look has to be between 1 and {len(shares)}")
        limit = stats.bounds(shares[:args.look], each)[-1]
        report.note(f"Look {args.look} of {len(shares)}: |z| has to be over {limit:.3f} to stop now ({small(math.erfc(limit / math.sqrt(2)))}).")
        if args.planned and abs(share - shares[args.look - 1]) > 0.05:
            report.add("LOW", "look-not-as-planned", "", 0, f"{share:.0%} of the planned sample is in, and this look was planned at {shares[args.look - 1]:.0%}. Give the real shares with --at.")
    elif args.always_valid:
        factor = stats.always_valid_factor(smallest / args.planned, each)
        report.note(f"Always-valid intervals: {factor:.2f} standard errors on each side in place of {stats.Z(1 - each / 2):.2f}. You may look every day and stop at any time.")
    elif early:
        report.add("HIGH", "too-early", "", 0, f"{smallest:,} of {args.planned:,} planned units are in ({share:.0%}). Results jump around at this point, and stopping on a good day turns noise into a winner. Wait for the planned sample, or plan looks from the start (`--looks`, `--always-valid`).")
    elif not args.planned:
        report.add("MEDIUM", "no-plan", "", 0, "No planned sample was given. If the test was stopped because the result looked good, the p-value is wrong. Give --planned with the number from before the start.")

    # The first metric decides. The others are corrected as one family.
    primary, others = [], []
    for index, (kind, group, name) in enumerate(metrics):
        for variant in group[1:]:
            found = compare(kind, group[0], variant, each if index == 0 else alpha)
            wide = factor or (limit if index == 0 else None)
            if wide:
                found["low"], found["high"] = found["difference"] - wide * found["error"], found["difference"] + wide * found["error"]
                found["relative_low"] = found["relative_high"] = None
            found.update(metric=name, arm=variant.name, kind=kind)
            (others if index else primary).append(found)
            for arm in (group[0], variant):
                if arm.moments and kind == "mean" and arm.moments.y and arm.moments.largest > 0.05 * abs(arm.moments.y * arm.moments.n) and arm.n >= 100:
                    report.add("LOW", "one-unit-dominates", "", 0, f"{name}: one unit holds {arm.moments.largest / abs(arm.moments.y * arm.moments.n):.0%} of the total in `{arm.name}`. The average follows that unit. Cap the values at a limit chosen before the test, and compare both results.")
    for family in (primary, others):
        for item, holm, bh in zip(family, stats.holm([f["p"] for f in family]), stats.benjamini_hochberg([f["p"] for f in family])):
            item.update(holm=holm, bh=bh)
    if len(primary) > 1:
        report.note(f"The intervals of the primary metric hold for all {len(primary)} comparisons together (Bonferroni).")
    better = -1 if args.lower_is_better else 1
    for item in primary + others:
        describe(report, item, len(primary) if item in primary else len(others), item in primary, factor, limit)
    if len(others) > 1 and any(o["p"] < alpha <= o["bh"] for o in others):
        report.add("LOW", "many-metrics", "", 0, "Some secondary metrics are under alpha only before the correction for many comparisons. Treat them as ideas for the next test, not as results.")
    if any(f["few"] for f in primary):
        report.add("MEDIUM", "few-events", "", 0, "There are too few events or units for the usual approximation, so one more event can turn the result around.")
    report.numbers.update(comparisons=[{k: v for k, v in item.items() if k != "few"} for item in primary + others])
    report.checked = len(primary) + len(others)
    if not good or any(f["rule"] == "unit-in-two-arms" and f["severity"] == "HIGH" for f in report.findings):
        return report.end(args, "do not read yet: the arms are not comparable")
    if early and not (args.look or factor):
        return report.end(args, "do not read yet: the planned sample is not reached")

    def wins(item):
        if limit is not None:
            return item["z"] * better >= limit
        if factor:
            return min(item["low"] * better, item["high"] * better) > 0
        return item["holm"] < alpha and item["difference"] * better > 0 and min(item["low"] * better, item["high"] * better) > 0

    def loses(item):
        return wins({**item, "z": -item["z"], "difference": -item["difference"], "low": -item["high"], "high": -item["low"]})
    good_ones = [f for f in primary if wins(f)]
    unit = lambda f, v: show(v) if f["kind"] != "rate" else f"{100 * v:+.2f} points"
    if good_ones:
        best = max(good_ones, key=lambda f: f["difference"] * better)
        margin = min(best["low"] * better, best["high"] * better) * better
        text = f"ship decision supported: {best['arm']} is better on the primary metric. The cautious end of the interval is {unit(best, margin)}; plan with that, not with the middle"
        need = effect(args.mde, best["control"]) if args.mde else None
        if need is not None and abs(margin) < abs(need):
            text += f". The smallest change worth it was {unit(best, need)}, and the interval does not rule out less"
        if not args.planned and not args.look:
            text += ". This holds only if the sample and the end of the test were fixed before the start"
        return report.end(args, text + ". Look at the guardrail metrics before you ship")
    if any(loses(f) for f in primary):
        return report.end(args, "ship decision not supported: the variant is worse on the primary metric")
    if any(f["few"] for f in primary):
        return report.end(args, "ship decision not supported: there are too few events to decide")
    widest = max(primary, key=lambda f: max(abs(f["low"]), abs(f["high"])))
    still = "" if limit is None and not factor or not early else " Go on until the planned sample is reached."
    return report.end(args, f"ship decision not supported: no difference was shown. Effects from {unit(widest, widest['low'])} to {unit(widest, widest['high'])} fit the data, so this does not prove that there is none.{still}")


def describe(report, item, family, first, factor, limit):
    rate = item["kind"] == "rate"
    form = percent if rate else show
    middle = f"{100 * item['difference']:+.2f} points" if rate else f"{item['difference']:+.4g}"
    limits = f"{100 * item['low']:+.2f} to {100 * item['high']:+.2f}" if rate else f"{item['low']:+.4g} to {item['high']:+.4g}"
    relative = f", {signed(item['relative'], 1)} relative" if item["relative"] is not None else ""
    if item["relative_low"] is not None:
        relative += f" ({signed(item['relative_low'], 1)} to {signed(item['relative_high'], 1)})"
    corrected = f", {item['holm']:.4g} after Holm" + (f", {item['bh']:.4g} after Benjamini-Hochberg" if not first else "") if family > 1 else ""
    chance = "" if factor else f"; {small(item['p'])}{corrected}"
    report.note(f"{item['metric']}{'' if first else ' (secondary)'}, {item['arm']}: {form(item['control'])} -> {form(item['variant'])}, difference {middle} ({limits}){relative}{chance}. {'Always-valid interval' if factor else 'Interval at the limit of this look' if limit and first else item['method']}.")


# ---------------------------------------------------------------- command line

def main():
    parser = argparse.ArgumentParser(description="Plans A/B tests and judges whether a result may be read: sample size, duration, split, intervals, several metrics, and early looks.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, function, text):
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(run=function)
        if name != "srm":
            sub.add_argument("--alpha", default="5%", help="accepted share of false alarms, two-sided (default: 5%%)")
        apei_report.add_arguments(sub, files=False)
        return sub
    sub = command("plan", plan, "Sample size and duration, or the smallest effect that a sample can show.")
    sub.add_argument("--baseline", help="rate today, for example 4%%")
    sub.add_argument("--mean", help="average today, for a metric that is not a rate")
    sub.add_argument("--sd", help="standard deviation of one unit, with --mean")
    sub.add_argument("--mde", help="smallest change worth finding: 10%% (relative), 0.4pp (percentage points), abs:3 (units)")
    sub.add_argument("--n", type=units, help="units in the control arm; prints the smallest effect that they can show")
    sub.add_argument("--power", default="80%", help="chance to find that change (default: 80%%)")
    sub.add_argument("--arms", type=int, default=2, help="number of arms with the control (default: 2)")
    sub.add_argument("--ratio", type=float, default=1.0, help="size of a variant divided by the size of the control (default: 1)")
    sub.add_argument("--per-day", help="new units per day in the test, all arms together")
    sub = command("read", read, "Judges a result: split, interval, p-value, several arms and metrics.")
    sub.add_argument("--control", help="events/units, for example 480/12000")
    sub.add_argument("--variant", action="append", help="events/units; repeat for more arms")
    sub.add_argument("--control-mean", help="mean,standard deviation,units; with decimal commas 25,4;40,1;12000")
    sub.add_argument("--variant-mean", action="append", help="mean,standard deviation,units; repeat for more arms")
    sub.add_argument("--csv", help="file with one row per unit, or several rows per unit with --unit")
    sub.add_argument("--arm", help="with --csv: column with the arm")
    sub.add_argument("--control-name", help="with --csv: value of the control arm")
    sub.add_argument("--metric", action="append", help="with --csv: number column; the first one decides, others are secondary")
    sub.add_argument("--denominator", help="with --csv: column for a ratio such as clicks per page view (delta method)")
    sub.add_argument("--covariate", help="with --csv: the same metric from before the test, to reduce the variance (CUPED)")
    sub.add_argument("--unit", help="with --csv: column with the unit that was assigned, such as user_id")
    sub.add_argument("--once", action="append", metavar="METRIC", help="with --unit: count a 0/1 metric once for each unit, so that it is the share of units with at least one")
    sub.add_argument("--decimal", choices=("auto", "comma", "point"), default="auto", help="with --csv: decimal mark of the numbers (default: found in the file)")
    sub.add_argument("--name", default="metric", help="name to print for the metric")
    sub.add_argument("--expected", help="planned split, for example 50/50 or 90/10, control first (default: equal)")
    sub.add_argument("--planned", type=units, help="units in the smallest arm that were planned before the start")
    sub.add_argument("--days", type=int, help="how many days the test ran")
    sub.add_argument("--mde", help="smallest change worth shipping, as in plan")
    sub.add_argument("--lower-is-better", action="store_true", help="for metrics such as errors or refunds")
    sub.add_argument("--look", type=int, help="number of this look, for a plan with several looks")
    sub.add_argument("--looks", type=int, help="planned number of evenly spaced looks")
    sub.add_argument("--at", help="planned looks as shares of the sample, for example 0.25,0.5,1")
    sub.add_argument("--always-valid", action="store_true", help="interval that stays valid however often you look; needs --planned")
    sub = command("srm", srm, "Tests whether the arms have the planned sizes.")
    sub.add_argument("counts", nargs="+", help="units in each arm, for example 50210/48900")
    sub.add_argument("--expected", help="planned split (default: equal)")
    sub = command("adjust", adjust, "Corrects p-values for many comparisons.")
    sub.add_argument("p", nargs="+", help="all p-values that were looked at")
    sub = command("looks", looks, "Limits for a test that will be read several times.")
    sub.add_argument("--looks", type=int, help="number of evenly spaced looks")
    sub.add_argument("--at", help="shares of the planned sample, for example 0.25,0.5,1")
    sub.add_argument("--spending", choices=("obrien-fleming", "pocock"), default="obrien-fleming")
    args = parser.parse_args()
    try:
        return args.run(args)
    except InputError as error:
        print(f"error: {error}", file=sys.stderr)
    except UnicodeDecodeError as error:
        print(f"error: {args.csv} is not UTF-8 (byte {error.start}). Save it again as UTF-8, in Excel as \"CSV UTF-8\"", file=sys.stderr)
    except (OSError, csv.Error) as error:
        print(f"error: cannot read the file: {error}", file=sys.stderr)
    except (ValueError, OverflowError, ZeroDivisionError) as error:
        print(f"error: cannot calculate this: {error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    apei_report.run(main)
