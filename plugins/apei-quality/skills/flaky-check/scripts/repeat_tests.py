#!/usr/bin/env python3
"""Runs a test command many times and reports how often it fails, with the uncertainty.

    repeat_tests.py --cmd "pytest -q tests/test_pay.py" --runs 60
    repeat_tests.py --cmd "pytest -q --randomly-seed={seed}" --rate 0.02                another test order each time
    repeat_tests.py --cmd "npx jest pay --reporters=jest-junit" --junit junit.xml     names the unstable tests
    repeat_tests.py --plan --rate 0.02                                              only the arithmetic

The command runs in your folder, as you would run it. {seed} in the command becomes 1, 2, 3, ...
Exit code: 0 = it never failed, in enough runs for --rate; 1 = it failed at least once;
2 = could not tell, which includes "never failed, but not enough runs". Standard library only.
"""

import argparse
import glob
import math
import os
import re
import sys
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from statistics import NormalDist, median

sys.dont_write_bytecode = True
import apei_report
from apei_report import Report, add_arguments, one_line, read_text
from testrun import OUTPUT_LIMIT, excerpt, hidden_exit, mask_command, run, stop_on_signals

CONFIDENCE = 0.95
Z = NormalDist().inv_cdf(1 - (1 - CONFIDENCE) / 2)
REPLAYED = (
    (re.compile(r"^ok\s+\S+\s+\(cached\)", re.M), "Go replayed a stored result. Add -count=1 to the command"),
    (re.compile(r"^> Task \S*[tT]est\S* (?:UP-TO-DATE|FROM-CACHE)", re.M), "Gradle skipped the tests because nothing changed. Add --rerun-tasks, or --rerun for the test task"),
    (re.compile(r"cache hit, (?:replaying|suppressing) (?:output|logs)|FULL TURBO", re.I), "Turborepo replayed a stored result. Add --force"),
    (re.compile(r"Nx read the output from the cache", re.I), "Nx replayed a stored result. Add --skip-nx-cache"),
    (re.compile(r"\(cached\) PASSED|^//\S+\s+\(cached\) PASSED", re.M), "Bazel replayed a stored result. Add --nocache_test_results, or use its own --runs_per_test"),
)
RETRIES = re.compile(r"--reruns\b|--retries\b|--retry\b|rerunFailingTestsCount|--force-flaky|--rerun-fails|--flaky", re.I)


def wilson(failures, runs):
    """The 95 percent Wilson score interval for a failure rate."""
    if not runs:
        return 0.0, 1.0
    rate, square = failures / runs, Z * Z
    middle = (rate + square / (2 * runs)) / (1 + square / runs)
    half = Z / (1 + square / runs) * math.sqrt(rate * (1 - rate) / runs + square / (4 * runs * runs))
    return (0.0 if failures == 0 else max(0.0, middle - half)), (1.0 if failures == runs else min(1.0, middle + half))


def runs_needed(rate, chance=CONFIDENCE):
    """How many runs show at least one failure with this chance, when each run fails with this rate."""
    if rate >= 1:
        return 1
    return math.ceil(math.log(1 - chance) / math.log(1 - rate) - 1e-9)


def percent(value):
    return f"{100 * value:.1f}%" if value < 0.1 else f"{100 * value:.0f}%"


def interval(failures, runs):
    low, high = wilson(failures, runs)
    return f"{failures} of {runs} runs ({percent(failures / runs)}; 95% interval {percent(low)} to {percent(high)})"


# --- one run ------------------------------------------------------------------------------------------

def read_junit(patterns, folder, since):
    """{test: (failed, message)} from the JUnit files written since `since`, or a reason why not."""
    results, found, problems = {}, 0, []
    for pattern in patterns:
        for name in sorted(glob.glob(os.path.join(glob.escape(str(folder)), pattern), recursive=True)):
            path = Path(name)
            if path.stat().st_mtime < since - 1:
                problems.append(f"{path.name} was not written by this run")
                continue
            text = read_text(path, 100_000_000) or ""
            if "<!ENTITY" in text:
                problems.append(f"{path.name} declares entities")
                continue
            try:
                root = ElementTree.fromstring(text)
            except ElementTree.ParseError as error:
                problems.append(f"{path.name} is not valid XML: {error}")
                continue
            found += 1
            for case in root.iter("testcase"):
                place = case.get("classname") or case.get("file") or ""
                key = f"{place}.{case.get('name')}".strip(".")
                bad = next((child for child in case if child.tag in ("failure", "error", "flakyFailure", "flakyError", "rerunFailure", "rerunError")), None)
                if case.find("skipped") is not None:
                    continue
                before = results.get(key, (False, ""))
                message = "" if bad is None else kind(bad.get("message") or (bad.text or "").strip().split("\n")[0] or bad.get("type") or "")
                results[key] = (before[0] or bad is not None, before[1] or message)
    return results, None if found else "; ".join(problems) or f"no file matches {' '.join(patterns)}"


def kind(message):
    """A failure message without the parts that differ from run to run."""
    message = re.sub(r"0x[0-9a-fA-F]+|\b[0-9a-f]{8,}(?:-[0-9a-f]{4,}){0,4}\b", "<id>", message)
    return one_line(re.sub(r"\d+", "<n>", message), 110)


def seeded(command, seed):
    return command.replace("{seed}", str(seed))


# --- the verdict --------------------------------------------------------------------------------------

def check(args, report):
    folder = Path(args.root).resolve()
    if not folder.is_dir():
        return report.skip(args.root, "is not a folder")
    hidden = hidden_exit(args.cmd)
    if hidden:
        return report.skip("the command", f"a failure of it would not show: {hidden}. Pass only the test command")
    wanted = args.runs or runs_needed(args.rate)
    if RETRIES.search(args.cmd):
        report.note("The command retries failed tests, so failures may be hidden inside a pass. Turn retries off to measure.")
    outcomes, tests, texts, started = [], {}, [], time.monotonic()
    junit_problem = None
    for number in range(1, wanted + 1):
        if outcomes and time.monotonic() - started + median(o["seconds"] for o in outcomes) > args.time:
            break
        command, seed, since = seeded(args.cmd, args.seed + number - 1), args.seed + number - 1, time.time()
        status, seconds, text, _, flooded, empty = run(command, folder, args.timeout)
        if args.progress:
            print(f"  {number}/{wanted} {'timeout' if status is None else 'exit ' + str(status)} {seconds:.1f}s", file=sys.stderr, flush=True)
        replay = next((advice for pattern, advice in REPLAYED if pattern.search(text)), None)
        if replay:
            return report.skip("the command", replay)
        if status in (126, 127, 9009):
            return report.skip("the command", f"could not start: {one_line(text[-200:])}")
        if flooded:
            return report.skip("the command", f"it printed more than {OUTPUT_LIMIT // 1_000_000} MB and was stopped. If that is normal for it, send the output to a file")
        if empty and status is not None and (status == 0 or not outcomes):
            return report.skip("the command", f"it ended with exit {status}, but its output says: {empty}. Check the path or the filter in it")
        outcomes.append({"failed": status != 0, "status": status, "seconds": seconds, "seed": seed})
        if status != 0 and len(texts) < 3:
            texts.append((number, seed, text))
        if args.junit:
            results, problem = read_junit(args.junit, folder, since)
            junit_problem = junit_problem or problem
            for name, (failed, message) in results.items():
                entry = tests.setdefault(name, {"runs": 0, "failed": 0, "messages": {}, "seeds": []})
                entry["runs"] += 1
                if failed:
                    entry["failed"] += 1
                    entry["seeds"].append(seed)
                    entry["messages"][message] = entry["messages"].get(message, 0) + 1
    judge(args, report, outcomes, tests, texts, wanted, junit_problem, folder)
    return None


def judge(args, report, outcomes, tests, texts, wanted, junit_problem, folder):
    runs, failures = len(outcomes), sum(o["failed"] for o in outcomes)
    hangs = sum(o["status"] is None for o in outcomes)
    uses_seed = "{seed}" in args.cmd
    report.checked = runs
    named = 0
    for name, entry in sorted(tests.items(), key=lambda item: -item[1]["failed"] / item[1]["runs"]):
        if not entry["failed"]:
            continue
        named += 1
        messages = sorted(entry["messages"].items(), key=lambda item: -item[1])
        if entry["failed"] == entry["runs"]:
            report.add("HIGH", "always-fails", "", 0, f"{name} failed in all {runs_text(entry['runs'])} that had it. That is a broken test or a bug, not a flaky test.", messages[0][0])
        else:
            text = f"{name} failed in {interval(entry['failed'], entry['runs'])}."
            if len(messages) > 1:
                text += f" It failed in {len(messages)} different ways, so expect more than one cause."
            report.add("HIGH", "flaky-test", "", 0, text + seeds_text(uses_seed, entry["seeds"]), " | ".join(m for m, _ in messages[:3]))
    if args.junit and junit_problem:
        report.skip("the JUnit report", junit_problem)
    if failures == runs:
        if not named:
            report.add("HIGH", "always-fails", "", 0, f"The command failed in all {runs_text(runs)}. That is a broken test or a bug, not a flaky test. Fix it before you measure.")
    elif failures and not named:
        failed_seeds = [o["seed"] for o in outcomes if o["failed"]]
        report.add("HIGH", "flaky-command", "", 0, f"The command failed in {interval(failures, runs)}.{seeds_text(uses_seed, failed_seeds)}"
                   + ("" if args.junit else " Pass --junit to see which tests."))
    elif failures:
        report.note(f"The whole command failed in {interval(failures, runs)}.")
    if hangs:
        report.note(f"{hangs} of these runs hit the limit of {args.timeout}s and counted as failed.")
    if uses_seed and 0 < failures < runs:
        reproduce(args, report, outcomes, folder)
    if 0 < failures < runs:
        rate = failures / runs
        report.note(f"To check a fix: at this rate, {runs_needed(rate)} runs without a failure have a 5% chance or less of being luck. "
                    f"If the true rate is at the low end of the interval, that takes {runs_needed(wilson(failures, runs)[0])}.")
    if not failures:
        need, high = runs_needed(args.rate), wilson(0, runs)[1]
        text = f"No failure in {runs_text(runs)}. That still allows a failure rate of up to {percent(high)} (95% interval)."
        if runs < need:
            report.skip("the result", f"not enough runs. {text} To see a test that fails in {percent(args.rate)} of runs with 95% probability takes {need} runs; "
                        + ("raise --runs or accept a higher --rate" if runs == wanted else f"the time budget of {args.time}s ended this after {runs} of {wanted}: raise --time"))
        else:
            report.note(f"{text} A test that fails in {percent(args.rate)} of runs would have shown up with a probability of {percent(1 - (1 - args.rate) ** runs)}.")
    elif runs < wanted:
        report.note(f"The time budget of {args.time}s ended this after {runs} of {wanted} runs.")
    seconds = [o["seconds"] for o in outcomes]
    report.note(f"One run takes {median(seconds):.1f}s (from {min(seconds):.1f}s to {max(seconds):.1f}s).")
    if texts and args.tail and not (named and args.junit):
        number, seed, text = texts[0]
        report.note(f"The first failed run (run {number}{f', seed {seed}' if uses_seed else ''}):")
        report.note("\n".join("    " + line for line in excerpt(text, args.tail).split("\n")))


def runs_text(number):
    return f"{number} run{'' if number == 1 else 's'}"


def seeds_text(uses_seed, seeds):
    return f" Failed with seed {', '.join(map(str, seeds[:6]))}{' ...' if len(seeds) > 6 else ''}." if uses_seed else ""


def reproduce(args, report, outcomes, folder):
    """The same seed again: if it always fails, the order of the tests is the cause, or data made from the seed."""
    seed = next(o["seed"] for o in outcomes if o["failed"])
    again = [run(seeded(args.cmd, seed), folder, args.timeout).code for _ in range(3)]
    failed = sum(status != 0 for status in again)
    if failed == 3:
        report.note(f"Seed {seed} failed again in 3 of 3 extra runs, so it probably depends on the test order or on data made from the seed. Debug with: {mask_command(seeded(args.cmd, seed))}")
    else:
        report.note(f"Seed {seed} failed again in only {failed} of 3 extra runs, so the seed alone does not explain it. Look for time, threads, the network, or files shared between tests.")


def main():
    parser = argparse.ArgumentParser(description="Run a test command many times and report how often it fails, with the uncertainty.")
    parser.add_argument("--cmd", help="the test command. {seed} in it becomes a new number for every run")
    parser.add_argument("--runs", type=int, help="how many runs (default: enough to see a test that fails with --rate)")
    parser.add_argument("--rate", type=float, default=0.05, help="the smallest failure rate that matters to you (default 0.05)")
    parser.add_argument("--junit", nargs="+", metavar="GLOB", help="JUnit XML files that the command writes, relative to --root")
    parser.add_argument("--seed", type=int, default=1, help="first value for {seed} (default 1)")
    parser.add_argument("--time", type=int, default=900, help="seconds for the whole measurement (default 900)")
    parser.add_argument("--timeout", type=int, default=300, help="seconds for one run (default 300)")
    parser.add_argument("--root", default=".", help="folder to run the command in")
    parser.add_argument("--tail", type=int, default=15, help="lines shown of the first failed run, the errors first (default 15, 0 for none)")
    parser.add_argument("--plan", action="store_true", help="print how many runs --rate needs, and run nothing")
    parser.add_argument("--progress", action="store_true", help="print each run to stderr as it ends")
    add_arguments(parser)
    args = parser.parse_args()
    if not 0 < args.rate < 1:
        parser.error("--rate is a share between 0 and 1, such as 0.02 for 2 percent")
    if args.plan:
        need = runs_needed(args.rate)
        print(f"{need} runs show at least one failure with 95% probability when the test fails in {percent(args.rate)} of runs.")
        print(f"If all {need} pass, the 95% interval for the failure rate is 0% to {percent(wilson(0, need)[1])}.")
        return 0
    if not args.cmd or args.runs is not None and args.runs < 1:
        parser.error("--cmd is required, and --runs must be at least 1")
    stop_on_signals()  # so that the running test command is stopped too
    report = Report("flaky-check", "run")
    try:
        check(args, report)
    except KeyboardInterrupt:
        report.skip("the measurement", "interrupted")
    except OSError as error:
        report.skip("the command", f"{type(error).__name__}: {error}")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
