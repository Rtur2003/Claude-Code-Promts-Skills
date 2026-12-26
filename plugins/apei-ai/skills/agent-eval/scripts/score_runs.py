#!/usr/bin/env python3
"""Scores the results of an evaluation. It reads files and calls no model.

    score_runs.py check cases.jsonl                      is the case file fit for use?
    score_runs.py score results.jsonl                    pass rate, pass@k, pass^k, cost, unstable cases
    score_runs.py score results.jsonl --baseline old     the same, and every other variant against `old`, case by case
    score_runs.py compare cases.jsonl old.jsonl new.jsonl    all of it in one step: case file, both results, verdict
    score_runs.py plan --base 0.70 --effect 0.10         how many cases show such a difference
    score_runs.py judge labels.jsonl --observed 0.86     does a model judge agree with people?

A result line:  {"case": "refund-late", "variant": "new", "run": 1, "pass": true, "cost_usd": 0.012}
                `pass` may be "unknown"; `score` from 0 to 1 works with --threshold.
                The benchmark.json of skill-creator and the JSON of `claude plugin eval` work too.
A case line:    {"id": "refund-late", "input": "...", "expect": "act", "graders": [{"type": "code", "check": "..."}], "source": "ticket 4711"}
A label line:   {"case": "refund-late", "human": true, "judge": false}

Standard library only, Python 3.10 or newer.
Exit codes: 0 = scored, and no variant is worse; 1 = a variant is worse than the baseline, a limit is missed, or a case file has a HIGH finding;
2 = not enough data to tell, or a file could not be read.
"""

import argparse
import json
import random
import re
import sys
from math import ceil, comb, sqrt
from pathlib import Path
from statistics import NormalDist

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import result_formats  # noqa: E402

RESAMPLES = 4000


# ---------------------------------------------------------------- statistics

def z_value(confidence):
    return NormalDist().inv_cdf(0.5 + confidence / 2)


def wilson(share, n, confidence=0.95):
    """Wilson score interval for a share of n."""
    if n <= 0:
        return 0.0, 1.0
    z = z_value(confidence)
    middle = (share + z * z / (2 * n)) / (1 + z * z / n)
    half = z * sqrt(share * (1 - share) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, middle - half), min(1.0, middle + half)


def sign_test(wins, losses):
    """Two-sided exact binomial test at 1/2. For one run per case this is the exact McNemar test."""
    n, k = wins + losses, min(wins, losses)
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def holm(values):
    """Holm's correction for several comparisons, in the order given."""
    order, result, highest = sorted(range(len(values)), key=lambda i: values[i]), [0.0] * len(values), 0.0
    for rank, index in enumerate(order):
        highest = max(highest, min(1.0, (len(values) - rank) * values[index]))
        result[index] = highest
    return result


def at_least_once(passed, runs, k):
    """Estimate of pass@k for one case: the share of k-run draws with at least one pass. None with fewer than k runs."""
    return None if runs < k else 1 - comb(runs - passed, k) / comb(runs, k)


def every_time(passed, runs, k):
    """Estimate of pass^k: the share of k-run draws in which all pass."""
    return None if runs < k else comb(passed, k) / comb(runs, k)


def cases_needed(discordant, effect, alpha=0.05, power=0.8):
    """Pairs for McNemar's test (Connor 1987), plus 1/effect because the exact test is stricter than the formula assumes.
    `discordant` is the share of cases where the two differ, `effect` the difference of the pass rates."""
    if effect == 0:
        return None
    discordant = max(discordant, abs(effect))
    normal = NormalDist()
    top = normal.inv_cdf(1 - alpha / 2) * sqrt(discordant) + normal.inv_cdf(power) * sqrt(max(0.0, discordant - effect ** 2))
    return ceil(top ** 2 / effect ** 2 + 1 / abs(effect))


def difference(pairs, confidence=0.95):
    """(mean difference, low, high) of [(a, b)] per case."""
    n, gaps = len(pairs), [b - a for a, b in pairs]
    mean = sum(gaps) / n
    if all(g in (-1, 0, 1) for g in gaps):  # one run per case: Agresti and Min (2005), half a case added to each cell
        wins, losses, size = sum(g > 0 for g in gaps) + 0.5, sum(g < 0 for g in gaps) + 0.5, n + 2
        middle = (wins - losses) / size
        half = z_value(confidence) * sqrt(max(0.0, (wins + losses) / size - middle ** 2) / size)
        return mean, max(-1.0, middle - half), min(1.0, middle + half)
    draw = random.Random(20261224)  # several runs: draws whole cases again, always in the same order
    means = sorted(sum(draw.choices(gaps, k=n)) / n for _ in range(RESAMPLES))
    tail = int((1 - confidence) / 2 * RESAMPLES)
    return mean, means[tail], means[-tail - 1]


def kappa(both, first, second, neither):
    """Cohen's kappa for a 2x2 table."""
    n = both + first + second + neither
    seen = (both + neither) / n
    chance = ((both + first) * (both + second) + (second + neither) * (first + neither)) / n ** 2
    return None if chance == 1 else (seen - chance) / (1 - chance)


# ---------------------------------------------------------------- reading

class Unreadable(Exception):
    pass


foreign = {}  # {path: format} for files that another tool wrote


def lines_of(path):
    text = sys.stdin.read() if path == "-" else apei_report.read_text(path, 200_000_000)
    if text is None:
        raise Unreadable(f"{path}: missing, binary, or too large")
    rows = []
    if text.lstrip().startswith("{"):
        try:
            made, kind = result_formats.rows_of(json.loads(text))
        except (ValueError, RecursionError, KeyError, TypeError, AttributeError):
            made = None  # JSON lines
        if made is not None:
            if not made:
                raise Unreadable(f"{path}: this file of {kind} holds no scored run")
            foreign[str(path)] = kind
            return list(enumerate(made, 1))
    if text.lstrip().startswith("["):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError) as error:
            raise Unreadable(f"{path}: not JSON ({error})") from None
        rows = list(enumerate(data, 1))
    else:
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    rows.append((number, json.loads(line)))
                except (ValueError, RecursionError):
                    raise Unreadable(f"{path}:{number}: not JSON") from None
    bad = next((n for n, row in rows if not isinstance(row, dict)), None)
    if bad:
        raise Unreadable(f"{path}:{bad}: not an object")
    if not rows:
        raise Unreadable(f"{path}: no lines")
    return rows


def verdict(row, key, threshold, where):
    """True, False, or None for "unknown"."""
    value = row.get(key)
    if value is None and "score" in row and key == "pass":
        score = row["score"]
        if threshold is None:
            raise Unreadable(f"{where}: the line has `score`; say from which value on it passes with --threshold")
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            raise Unreadable(f"{where}: `score` is not a number")
        return score >= threshold
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("pass", "passed", "true", "yes", "1", "correct"):
        return True
    if text in ("fail", "failed", "false", "no", "0", "incorrect"):
        return False
    if text in ("unknown", "unclear", "error", "n/a"):
        return None
    raise Unreadable(f"{where}: `{key}` is missing or not one of true, false, \"unknown\"")


class Variant:
    def __init__(self, name):
        self.name, self.runs, self.unknown, self.cost, self.priced, self.seconds = name, {}, 0, 0.0, 0, []

    def add(self, case, passed, row):
        if passed is None:
            self.unknown += 1
        else:
            self.runs.setdefault(case, []).append(passed)
        cost = row.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            self.cost, self.priced = self.cost + cost, self.priced + 1
        if isinstance(row.get("seconds"), (int, float)):
            self.seconds.append(row["seconds"])

    def rates(self):
        return {case: sum(runs) / len(runs) for case, runs in self.runs.items()}


def read_results(path, threshold):
    variants, seen, expect, rows = {}, set(), {}, lines_of(path)
    if str(path) in foreign and threshold is None:
        threshold = 1  # a run passes when everything that was checked in it passed
    for number, row in rows:
        where = f"{path}:{number}"
        case = row.get("case", row.get("id"))
        if case is None:
            raise Unreadable(f"{where}: `case` is missing")
        case, name = str(case), str(row.get("variant", "all"))
        if "run" in row:
            key = (case, name, str(row["run"]))
            if key in seen:
                raise Unreadable(f"{where}: case {case}, variant {name}, run {row['run']} is in the file twice")
            seen.add(key)
        if row.get("expect"):
            expect[case] = str(row["expect"])
        variants.setdefault(name, Variant(name)).add(case, verdict(row, "pass", threshold, where), row)
    return variants, expect


# ---------------------------------------------------------------- score

def percent(value):
    return f"{100 * value:.1f}%"


def summarize(variant, k, confidence):
    rates = variant.rates()
    n, total = len(rates), sum(map(len, variant.runs.values()))
    if not n:
        return {"variant": variant.name, "cases": 0, "runs": 0, "unknown": variant.unknown}
    rate = sum(rates.values()) / n
    low, high = wilson(rate, n, confidence)
    counted = [(sum(r), len(r)) for r in variant.runs.values() if len(r) >= k]
    passed = sum(map(sum, variant.runs.values()))
    return {"variant": variant.name, "cases": n, "runs": total, "unknown": variant.unknown, "pass_rate": rate, "low": low, "high": high, "k": k, "k_cases": len(counted),
            "pass_at_k": sum(at_least_once(p, r, k) for p, r in counted) / len(counted) if counted else None, "pass_hat_k": sum(every_time(p, r, k) for p, r in counted) / len(counted) if counted else None,
            "cost_usd": variant.cost if variant.priced else None, "cost_complete": variant.priced == total + variant.unknown, "cost_per_success": variant.cost / passed if variant.priced and passed else None,
            "median_seconds": sorted(variant.seconds)[len(variant.seconds) // 2] if variant.seconds else None,
            "unstable": sorted(c for c, r in variant.runs.items() if 0 < sum(r) < len(r)), "never": sorted(c for c, r in variant.runs.items() if not sum(r))}


def compare(base, other, confidence):
    a, b = base.rates(), other.rates()
    shared = sorted(set(a) & set(b))
    result = {"baseline": base.name, "variant": other.name, "cases": len(shared), "unpaired": len(set(a) ^ set(b))}
    if not shared:
        return {**result, "p": 1.0, "verdict": "no shared cases"}
    better, worse = [c for c in shared if b[c] > a[c]], [c for c in shared if b[c] < a[c]]
    mean, low, high = difference([(a[c], b[c]) for c in shared], confidence)
    return {**result, "better": better, "worse": worse, "same": len(shared) - len(better) - len(worse), "difference": mean, "low": low, "high": high, "p": sign_test(len(better), len(worse))}


def judge_pair(pair, p, alpha):
    if "difference" not in pair:
        return pair["verdict"]
    won = len(pair["better"]) - len(pair["worse"])
    if p < alpha and won * pair["difference"] > 0:  # many small gains can hide a few total failures; then neither is better
        return "better" if won > 0 else "worse"
    return "not enough to tell"


def needed(pair, alpha):
    n = pair["cases"]
    changed = (len(pair["better"]) + len(pair["worse"])) / n
    gap = (len(pair["better"]) - len(pair["worse"])) / n
    return cases_needed(changed, gap, alpha) if gap else None


def score(args):
    variants, expect = read_results(args.results, args.threshold)
    if args.cases:
        known = {}
        for number, row in lines_of(args.cases):
            known[str(row.get("id"))] = row
        expect = {c: str(r["expect"]) for c, r in known.items() if r.get("expect")} | expect
        strange = {c for v in variants.values() for c in v.runs} - set(known)
        if strange:
            raise Unreadable(f"{args.results}: {len(strange)} case(s) are not in {args.cases}, for example {sorted(strange)[0]}")
    return present(variants, expect, args, [])


def compare_files(args):
    """The case file, the old results, and the new results in one step."""
    problems, known = [], {}
    for number, row in lines_of(args.cases):
        name = str(row.get("id", ""))
        if not name or name in known:
            problems.append(f"{args.cases}:{number}: " + (f"`{name}` is there twice" if name else "a case without `id`"))
        known[name] = row
    if problems:
        raise Unreadable("; ".join(problems[:3]) + ". `check` lists everything about the case file")
    variants, expect, code, out = {}, {c: str(r["expect"]) for c, r in known.items() if r.get("expect")}, 0, []
    for path, fallback in ((args.old, "old"), (args.new, "new")):
        found, more = read_results(path, args.threshold)
        if len(found) != 1:
            raise Unreadable(f"{path}: holds {len(found)} variants ({', '.join(sorted(found)[:4])}). Give one file for each, or use `score --baseline`")
        label, held = Path(path).stem, next(iter(found.values()))
        held.name = label if label not in variants and path != "-" else fallback
        if held.name in variants:
            raise Unreadable(f"{path}: both files are called {label}; rename one")
        strange = sorted(set(held.runs) - set(known))
        if strange:
            raise Unreadable(f"{path}: {len(strange)} case(s) are not in {args.cases}, for example {strange[0]}")
        variants[held.name], expect = held, more | expect
        gone = sorted(set(known) - set(held.runs))
        if gone and args.missing == "fail":
            for case in gone:
                held.runs[case] = [False]
            out.append(f"{held.name}: {len(gone)} case(s) without a result count as failed.")
        elif gone:
            code = 2
            out.append(f"{held.name}: no result for {len(gone)} of {len(known)} cases ({', '.join(gone[:5])}{', ...' if len(gone) > 5 else ''}). A run that crashed is a failure: write a line with \"pass\": false, or pass --missing fail. Until then the comparison leaves these cases out.")
    old, new = variants
    args.baseline = old
    if variants[old].runs == variants[new].runs and sum(map(len, variants[old].runs.values())) >= 10:
        out.append("Both files hold exactly the same results. Is one a copy of the other?")
    runs = [sorted({len(r) for r in v.runs.values()}) for v in variants.values()]
    if runs[0] != runs[1]:
        out.append(f"The number of runs per case differs ({old}: {', '.join(map(str, runs[0]))}; {new}: {', '.join(map(str, runs[1]))}). The one with fewer runs has the coarser rates.")
    if len(known) < 20:
        out.append(f"{len(known)} cases. With fewer than 20 only a very large difference can show.")
    return present(variants, expect, args, out, code)


def present(variants, expect, args, notes, least=0):
    """Table, remarks, and verdicts. `least` is the exit code when nothing is worse."""
    rows = [summarize(v, args.k, args.confidence) for v in variants.values()]
    out, code = [], 0
    out += [f"Read as {kind}; a run passes {'when everything checked in it passed' if args.threshold is None else f'from {args.threshold:g} on'}." for kind in dict.fromkeys(foreign.values())]
    out.append(f"{'variant':<16}{'cases':>6}{'runs':>6}{'pass rate':>11}  {f'{args.confidence:.0%} interval':<18}{'pass@' + str(args.k):>8}{'pass^' + str(args.k):>8}{'cost/pass':>11}")
    share = lambda v: percent(v) if v is not None else "-"
    for r in rows:
        if not r["cases"]:
            out.append(f"{r['variant'][:15]:<16}{0:>6}  every run is unknown")
            continue
        cost = f"${r['cost_per_success']:.4f}" if r["cost_per_success"] is not None else "-"
        interval = f"{percent(r['low'])} to {percent(r['high'])}"
        out.append(f"{r['variant'][:15]:<16}{r['cases']:>6}{r['runs']:>6}{percent(r['pass_rate']):>11}  {interval:<18}{share(r['pass_at_k']):>8}{share(r['pass_hat_k']):>8}{cost:>11}")
    out += remarks(rows, variants, expect, args) + notes
    pairs = []
    if args.baseline:
        if args.baseline not in variants:
            raise Unreadable(f"no variant is called {args.baseline}; there are {', '.join(sorted(variants))}")
        base = variants[args.baseline]
        pairs = [compare(base, v, args.confidence) for v in variants.values() if v is not base]
        if not pairs:
            raise Unreadable(f"there is no second variant to compare with {args.baseline}")
        for pair, p in zip(pairs, holm([q["p"] for q in pairs])):
            pair["p_holm"], pair["verdict"] = p, judge_pair(pair, p, args.alpha)
            out += explain(pair, len(pairs), args)
            code = max(code, {"worse": 1, "better": 0}.get(pair["verdict"], 2)) if code != 1 else 1
    elif len(variants) > 1:
        out.append(f"{len(variants)} variants; name the old one with --baseline to compare them case by case.")
    if args.min_rate is not None:
        for r in rows:
            if not r["cases"] or r["low"] < args.min_rate:
                missed = r["cases"] and r["high"] < args.min_rate
                out.append(f"{r['variant']}: the required {percent(args.min_rate)} is " + (f"missed: even the upper end of the interval is {percent(r['high'])}." if missed else f"not shown: the lower end of the interval is {percent(r['low']) if r['cases'] else 'unknown'}. Add cases."))
                code = 1 if missed or code == 1 else 2
    if not any(r["cases"] for r in rows) or not code:
        code = 2 if not any(r["cases"] for r in rows) else least
    if args.format == "json":
        apei_report.write(json.dumps({"variants": rows, "comparisons": pairs, "notes": notes, "exit_code": code}, indent=2, ensure_ascii=False))
    else:
        apei_report.say("\n".join(out))
    return code


def remarks(rows, variants, expect, args):
    out = []
    names = lambda items: ", ".join(items[:6]) + (f" and {len(items) - 6} more" if len(items) > 6 else "")
    for r in rows:
        if r["unknown"]:
            out.append(f"{r['variant']}: {r['unknown']} run(s) are \"unknown\" and count neither way. Read them: a grader that cannot decide is a grader to fix.")
        if r["cases"] and r["unstable"]:
            out.append(f"{r['variant']}: passes only sometimes: {names(r['unstable'])}.")
        if r["cases"] and r["cost_usd"] is not None and not r["cost_complete"]:
            out.append(f"{r['variant']}: some runs have no `cost_usd`, so the cost per pass is too low.")
    scored = [r for r in rows if r["cases"]]
    if scored:
        never = sorted(set.intersection(*(set(r["never"]) | (set(c for v in variants.values() for c in v.runs) - set(variants[r["variant"]].runs)) for r in scored)))
        if never:
            out.append(f"No variant ever passes {names(never)}. Check the case first: a task nobody can pass usually has a broken grader or a missing detail.")
        if all(r["pass_rate"] >= 0.99 for r in scored):
            out.append("Everything passes. This set can show a loss, and no improvement: add harder cases from real failures.")
        if all(r["runs"] == r["cases"] for r in scored):
            out.append("One run per case: how stable a case is cannot be seen. Three to five runs show it.")
        elif any(r["k_cases"] < r["cases"] for r in scored):
            out.append(f"pass@{args.k} and pass^{args.k} use only the cases with at least {args.k} runs.")
        sides = {}
        for case in {c for v in variants.values() for c in v.runs}:
            if case in expect:
                sides.setdefault(expect[case], []).append(case)
        if len(sides) > 1:
            for side, cases in sorted(sides.items()):
                shares = []
                for v in variants.values():
                    held = [rate for c, rate in v.rates().items() if c in set(cases)]
                    shares.append(f"{v.name} {percent(sum(held) / len(held))}" if held else f"{v.name} -")
                out.append(f"expect {side} ({len(cases)} cases): " + ", ".join(shares))
        elif len(sides) == 1:
            out.append(f"Every case expects \"{next(iter(sides))}\". Add cases for the opposite, or a system that always does it scores best.")
    return out


def explain(pair, count, args):
    head = f"\n{pair['variant']} against {pair['baseline']}, {pair['cases']} shared cases"
    if "difference" not in pair:
        return [head + ": nothing to compare"]
    names = lambda items: ", ".join(items[:8]) + (f" and {len(items) - 8} more" if len(items) > 8 else "")
    out = [head + (f" ({pair['unpaired']} without a partner left out)" if pair["unpaired"] else ""),
           f"  better in {len(pair['better'])}, worse in {len(pair['worse'])}, the same in {pair['same']}. Difference {100 * pair['difference']:+.1f} points ({args.confidence:.0%} interval {100 * pair['low']:+.1f} to {100 * pair['high']:+.1f})."]
    out.append(f"  p = {pair['p_holm']:.4f} (exact sign test on the cases that differ{f', corrected for {count} comparisons' if count > 1 else ''})")
    if pair["worse"]:
        out.append(f"  worse: {names(pair['worse'])}")
    if pair["verdict"] in ("better", "worse"):
        out.append(f"  VERDICT: {pair['variant']} is {pair['verdict']}.")
        return out
    changed = len(pair["better"]) + len(pair["worse"])
    text = "  VERDICT: not enough to tell."
    if changed < 6 and count == 1 and args.alpha == 0.05:
        text += f" Only {changed} case(s) differ, and fewer than 6 cannot give p < 0.05 even if all point the same way."
    more = needed(pair, args.alpha)
    if (len(pair["better"]) - len(pair["worse"])) * pair["difference"] < 0:
        text += " The number of cases and the pass rate point in opposite directions: read the cases that got worse."
    elif more and more > pair["cases"]:
        text += f" If the difference is really this big, about {more} cases show it with 80% certainty."
    elif not more:
        text += " The two are level here; `plan` says how many cases a difference that matters to you would need."
    out.append(text)
    return out


# ---------------------------------------------------------------- plan, judge, check

def plan(args):
    if not 0 < args.base < 1 or not 0 < args.base + args.effect < 1 or not args.effect:
        raise Unreadable("--base and --base plus --effect must lie between 0 and 1, and --effect must not be 0")
    new = args.base + args.effect
    unrelated = args.base * (1 - new) + new * (1 - args.base)
    rows = [("the two agree wherever they can", abs(args.effect)), ("half way", (abs(args.effect) + unrelated) / 2), ("the two fail on unrelated cases", unrelated)] if args.discordant is None else [("as given", args.discordant)]
    out = [f"To show a change from {percent(args.base)} to {percent(new)} (p < {args.alpha}, {args.power:.0%} certainty, the same cases for both):"]
    out += [f"  {cases_needed(share, args.effect, args.alpha, args.power):>6} cases when {percent(share):>6} of them turn out differently ({name})" for name, share in rows]
    out.append("Several runs of one case do not replace cases: they show how stable a case is.")
    apei_report.say("\n".join(out))
    return 0


def judge(args):
    table, unknown, wrong = [0, 0, 0, 0], 0, {"passes": [], "fails": []}
    for number, row in lines_of(args.labels):
        where = f"{args.labels}:{number}"
        human, said = verdict(row, "human", None, where), verdict(row, "judge", None, where)
        if human is None:
            continue
        if said is None:
            unknown += 1
            continue
        table[(0 if said else 1) if human else (2 if said else 3)] += 1
        if human != said:
            wrong["passes" if said else "fails"].append(str(row.get("case", number)))
    both, missed, let_through, neither = table  # people pass and judge passes, people pass only, judge passes only, neither
    good, bad = both + missed, let_through + neither
    if not good or not bad:
        raise Unreadable(f"{args.labels}: people {'passed' if good else 'failed'} every case with a verdict. Label both good and bad answers, or the judge's errors stay invisible")
    n = good + bad
    agreement, chance = (both + neither) / n, kappa(both, missed, let_through, neither)
    catches, accepts = neither / bad, both / good
    out = [f"{n} labelled answers, {good} good and {bad} bad by the people's verdict" + (f"; the judge said \"unknown\" {unknown} times" if unknown else ""),
           f"agreement {percent(agreement)}, Cohen's kappa {chance:.2f}" if chance is not None else f"agreement {percent(agreement)}",
           f"finds bad answers:   {neither} of {bad} = {percent(catches)} ({args.confidence:.0%} interval {' to '.join(map(percent, wilson(catches, bad, args.confidence)))})",
           f"accepts good answers: {both} of {good} = {percent(accepts)} ({args.confidence:.0%} interval {' to '.join(map(percent, wilson(accepts, good, args.confidence)))})"]
    if wrong["passes"]:
        out.append("lets through what people reject: " + ", ".join(wrong["passes"][:8]) + (f" and {len(wrong['passes']) - 8} more" if len(wrong["passes"]) > 8 else ""))
    if wrong["fails"]:
        out.append("rejects what people accept: " + ", ".join(wrong["fails"][:8]) + (f" and {len(wrong['fails']) - 8} more" if len(wrong["fails"]) > 8 else ""))
    code = 0
    if catches + accepts <= 1:
        out.append("VERDICT: this judge is no better than a coin. Do not use its numbers.")
        code = 1
    elif min(good, bad) < 20:
        out.append(f"VERDICT: not enough labels to trust the judge. {min(good, bad)} on the smaller side leaves the interval above; aim for 50 good and 50 bad.")
        code = 2
    elif args.min_agreement is not None and min(catches, accepts) < args.min_agreement:
        out.append(f"VERDICT: below the required {percent(args.min_agreement)} on one side. Read the cases above and sharpen the rubric.")
        code = 1
    if args.observed is not None and code != 1:
        true = min(1.0, max(0.0, (args.observed + catches - 1) / (catches + accepts - 1)))
        out.append(f"A pass rate of {percent(args.observed)} by this judge means about {percent(true)} by people's standard (corrected for the two error rates above).")
    if args.format == "json":
        apei_report.write(json.dumps({"labels": n, "unknown": unknown, "agreement": agreement, "kappa": chance, "finds_bad": catches, "accepts_good": accepts, "exit_code": code}, indent=2))
    else:
        apei_report.say("\n".join(out))
    return code


def check(args):
    report = apei_report.Report("agent-eval", "case")
    try:
        rows = lines_of(args.cases)
    except Unreadable as error:
        report.skip(args.cases, str(error).split(": ", 1)[-1])
        return report.finish(args)
    seen, inputs, sides, kinds, unsourced = {}, {}, {}, [], 0
    for number, row in rows:
        report.checked += 1
        add = lambda severity, rule, text: report.add(severity, rule, args.cases, number, text)
        name = str(row.get("id", ""))
        if not name:
            add("HIGH", "case-id", "The case has no `id`, so its results cannot be paired between two variants.")
        elif name in seen:
            add("HIGH", "case-id", f"`{name}` is also in line {seen[name]}. Results of the two would be mixed.")
        seen.setdefault(name, number)
        text = json.dumps(row.get("input"), sort_keys=True, ensure_ascii=False)
        if row.get("input") in (None, "", {}, []):
            add("HIGH", "case-input", f"`{name}` has no `input`.")
        elif text in inputs:
            add("MEDIUM", "same-input", f"`{name}` has the same input as line {inputs[text]}. It counts twice and says nothing new.")
        inputs.setdefault(text, number)
        graders = row.get("graders")
        if not isinstance(graders, list) or not graders or not all(isinstance(g, dict) and g.get("type") in ("code", "model", "human") for g in graders):
            add("HIGH", "no-grader", f"`{name}` needs `graders`, a list of objects whose `type` is code, model, or human.")
            continue
        types = [g["type"] for g in graders]
        kinds.append(types)
        if types != sorted(types, key=("code", "model", "human").index):
            add("LOW", "grader-order", f"`{name}`: put code graders first. They are free and exact, and a failed one saves the model call.")
        for grader in graders:
            if grader["type"] == "model" and not re.search(r"unknown|cannot tell|can't tell|not sure|unclear", json.dumps(grader), re.I):
                add("LOW", "forced-verdict", f"`{name}`: the model grader has no way out. Let it answer \"unknown\" when the material does not say, or it guesses.")
            for value in grader.values():
                if grader["type"] == "code" and isinstance(value, str) and len(value) > 11 and isinstance(row.get("input"), str) and value.lower() in row["input"].lower():
                    add("MEDIUM", "answer-in-input", f"`{name}`: the text that the grader looks for (\"{apei_report.one_line(value, 40)}\") is in the input. Repeating the question would pass.")
        sides.setdefault(str(row.get("expect", "")), []).append(name)
        unsourced += not row.get("source")
    total = len(rows)
    if total < 20:
        report.add("MEDIUM", "few-cases", args.cases, 0, f"{total} cases. Start with 20 to 50 from real failures; with fewer, only a very large difference can show.")
    if set(sides) == {""}:
        report.add("MEDIUM", "one-direction", args.cases, 0, "No case has `expect`. Mark what should happen (act, hold back, refuse), and have cases where the right answer is to do nothing.")
    elif len([s for s in sides if s]) == 1:
        report.add("MEDIUM", "one-direction", args.cases, 0, f"Every case expects \"{next(s for s in sides if s)}\". Add cases for the opposite, or a system that always does it scores best.")
    if kinds and all("code" not in k for k in kinds):
        report.add("MEDIUM", "no-code-grader", args.cases, 0, "No case has a code grader. Most outcomes leave a trace that code can check: a file, a status, a tool call, a number.")
    if unsourced * 2 > total:
        report.add("LOW", "no-source", args.cases, 0, f"{unsourced} of {total} cases have no `source`. Note the ticket, log, or transcript each one came from, so that a doubtful case can be looked up.")
    return report.finish(args)


def share_value(text):
    value = float(text[:-1]) / 100 if text.endswith("%") else float(text)
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError("must lie between 0 and 1")
    return value


def confidence_value(text):
    value = share_value(text)
    if not 0.5 <= value < 1:
        raise argparse.ArgumentTypeError("must be at least 0.5 and below 1")
    return value


def main():
    parser = argparse.ArgumentParser(description="Scores evaluation results: pass rates with intervals, paired comparison, stability, cost, and judge calibration. Calls no model.")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("score", help="score a result file")
    one.add_argument("results", help="JSONL or a JSON array, or - for standard input")
    one.add_argument("--baseline", help="the variant that the others are compared with")
    one.add_argument("--cases", help="the case file, to check the names and to split by `expect`")
    five = commands.add_parser("compare", help="case file, old results, and new results in one step")
    five.add_argument("cases", help="the case file")
    five.add_argument("old", help="results of the old variant")
    five.add_argument("new", help="results of the new variant")
    five.add_argument("--missing", choices=("report", "fail"), default="report", help="what a case without a result means (default: report it, with exit code 2)")
    for command in (one, five):
        command.add_argument("--k", type=int, default=3, help="k in pass@k and pass^k (default: 3)")
        command.add_argument("--threshold", type=float, help="`score` counts as a pass from this value on")
        command.add_argument("--min-rate", type=share_value, help="fail when the pass rate is below this")
        command.add_argument("--alpha", type=share_value, default=0.05, help="significance level (default: 0.05)")
    two = commands.add_parser("plan", help="how many cases are needed")
    two.add_argument("--base", type=share_value, required=True, help="pass rate today")
    two.add_argument("--effect", type=float, required=True, help="the change that matters, such as 0.1 or -0.05")
    two.add_argument("--discordant", type=share_value, help="share of cases that turn out differently, if you know it")
    two.add_argument("--alpha", type=share_value, default=0.05)
    two.add_argument("--power", type=share_value, default=0.8)
    three = commands.add_parser("judge", help="compare a model judge with people")
    three.add_argument("labels")
    three.add_argument("--observed", type=share_value, help="pass rate that the judge reported, to be corrected")
    three.add_argument("--min-agreement", type=share_value, help="fail when either side is below this")
    four = commands.add_parser("check", help="check a case file")
    four.add_argument("cases")
    apei_report.add_arguments(four)
    for command in (one, three, five):
        command.add_argument("--confidence", type=confidence_value, default=0.95)
        command.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args()
    if getattr(args, "k", 1) < 1:
        parser.error("--k must be at least 1")
    foreign.clear()
    try:
        return {"score": score, "plan": plan, "judge": judge, "check": check, "compare": compare_files}[args.command](args)
    except Unreadable as error:
        apei_report.say(f"NOT SCORED: {error}")
        return 2


if __name__ == "__main__":
    apei_report.run(main)
