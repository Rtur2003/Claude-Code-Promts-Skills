#!/usr/bin/env python3
"""Lists the changed lines that no test runs, by comparing a coverage report with the diff.

    uncovered_changes.py                                   uncommitted lines, report found by its usual name
    uncovered_changes.py coverage/lcov.info --base main    lines this branch added
    uncovered_changes.py coverage.xml --base main --min 80 exit 1 below 80 percent (for CI)

Reads lcov, Cobertura and coverage.py XML, coverage.py JSON, Go cover profiles, JaCoCo XML, and Istanbul JSON.
Runs nothing. Exit code: 0 = checked, 1 = below --min (or a MEDIUM finding with --strict), 2 = something could
not be checked, such as a report that is older than the code. Standard library only.
"""

import argparse
import base64
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
from apei_code import TEST_PATH, code_lines, is_generated, language_of
from apei_report import Report, add_arguments, added_lines, allow_reason, git, read_text, walk

USUAL_PLACES = (
    "lcov.info", "coverage/lcov.info", "coverage.lcov", "coverage/coverage-final.json", "coverage.xml", "cobertura.xml",
    "coverage/cobertura-coverage.xml", "coverage/cobertura.xml", "coverage.json", "coverage.out", "cover.out", "c.out", "coverage.txt",
    "target/site/jacoco/jacoco.xml", "build/reports/jacoco/test/jacocoTestReport.xml", "target/llvm-cov/lcov.info",
)
ERROR_LINE = re.compile(
    r"^\s*\}?\s*(?:throw|raise|panic|revert|rescue|except|catch|fatalError|abort)\b|\breject\(|\bErr\(|\bbail!|\banyhow!|\bpanic\(|\bpanic!|\bnew \w*(?:Error|Exception)\("
    r"|\breturn\b[^;]*\b(?:err|error|errors\.\w+|fmt\.Errorf)\b|\b(?:res|response|ctx|c)\.status\((?:4|5)\d\d\)|\bos\.Exit\(|\bprocess\.exit\([1-9]|\bsys\.exit\([1-9\"']")
ERROR_BLOCK = re.compile(
    r"^\s*\}?\s*(?:except\b|catch\b|rescue\b)|\bcatch\s*(?:\(|\{|$)|\.catch\(|\bif\b.*\b(?:err|error)\b\s*(?:!=|!==)\s*(?:nil|null|undefined)"
    r"|\bif\s*\(\s*(?:err|error)\s*\)|\bif err :?=.*;\s*err != nil|\bif let Err\(|\bErr\(.*=>|\bonError\b|\bOTHERWISE\b", re.I)
FAMILY = {"js": "js", "ts": "js", "java": "jvm", "kotlin": "jvm", "scala": "jvm", "c": "c", "cpp": "c", "swift": "swift"}


class Unreadable(Exception):
    pass


class FileCoverage:
    __slots__ = ("hits", "ranges", "missed_branches", "checksums", "whole")

    def __init__(self):
        self.hits = {}             # line number: how often it ran
        self.ranges = []           # (first line, last line, count) from tools that report blocks
        self.missed_branches = {}  # line number: (taken, total)
        self.checksums = {}


# --- readers: {path in the report: FileCoverage} ------------------------------------------------------

def read_lcov(text):
    files, current = {}, None
    for line in text.splitlines():
        key, _, value = line.strip().partition(":")
        if key == "SF":
            current = files.setdefault(value.strip(), FileCoverage())
        elif current is None:
            continue
        elif key == "DA":
            parts = value.split(",")
            number, count = int(parts[0]), int(float(parts[1]))
            current.hits[number] = max(count, 0) + current.hits.get(number, 0)
            if len(parts) > 2 and parts[2]:
                current.checksums[number] = parts[2]
        elif key == "BRDA":
            number, _, _, taken = value.split(",")[:4]
            done, total = current.missed_branches.get(int(number), (0, 0))
            current.missed_branches[int(number)] = (done + (taken not in ("-", "0")), total + 1)
        elif key == "end_of_record":
            current = None
    return files, []


def parse_xml(text):
    head = text[:4000]
    declared = re.search(r"<!DOCTYPE[^>\[]*(\[)?", head)
    if "<!ENTITY" in text or declared and declared.group(1):
        raise Unreadable("the XML declares entities, which this script refuses to read")
    try:
        return ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        raise Unreadable(f"not valid XML: {error}")


def read_xml(text):
    root, files = parse_xml(text), {}
    if root.tag == "coverage" and root.find("packages") is not None:
        sources = [(node.text or "").strip() for node in root.iter("source")]
        for item in root.iter("class"):
            current = files.setdefault((item.get("filename") or "").replace("\\", "/"), FileCoverage())
            for line in item.iterfind("lines/line"):
                number = int(line.get("number"))
                current.hits[number] = max(int(float(line.get("hits", "0"))), current.hits.get(number, 0))
                taken = re.search(r"\((\d+)/(\d+)\)", line.get("condition-coverage") or "")
                if taken:
                    current.missed_branches[number] = (int(taken.group(1)), int(taken.group(2)))
        return files, sources
    if root.tag == "report" and next(root.iter("sourcefile"), None) is not None:
        for package in root.iter("package"):
            for item in package.iterfind("sourcefile"):
                current = files.setdefault(f"{package.get('name')}/{item.get('name')}".lstrip("/"), FileCoverage())
                for line in item.iterfind("line"):
                    number, missed, covered = int(line.get("nr")), int(line.get("mb", 0)), int(line.get("cb", 0))
                    current.hits[number] = max(int(line.get("ci", 0)), current.hits.get(number, 0))
                    if missed + covered:
                        current.missed_branches[number] = (covered, missed + covered)
        return files, []
    raise Unreadable(f"the XML root <{root.tag}> is neither Cobertura nor JaCoCo; it may be Clover or SonarQube. Let the coverage tool write Cobertura or lcov")


def read_json(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise Unreadable(f"not valid JSON: {error}")
    files = {}
    if isinstance(data, dict) and isinstance(data.get("files"), dict) and "meta" in data:
        for name, item in data["files"].items():
            if "executed_lines" not in item:
                raise Unreadable("this coverage.py JSON has no line lists")
            current = files[name.replace("\\", "/")] = FileCoverage()
            current.hits = {**dict.fromkeys(item["executed_lines"], 1), **dict.fromkeys(item["missing_lines"], 0)}
            executed, missing = item.get("executed_branches") or [], item.get("missing_branches") or []
            for number in {pair[0] for pair in missing}:
                taken = sum(pair[0] == number for pair in executed)
                current.missed_branches[number] = (taken, taken + sum(pair[0] == number for pair in missing))
        return files, []
    values = list(data.values()) if isinstance(data, dict) else []
    if values and all(isinstance(v, dict) and "statementMap" in v and "s" in v for v in values):
        for name, item in data.items():
            current = files[(item.get("path") or name).replace("\\", "/")] = FileCoverage()
            for key, place in item["statementMap"].items():
                first = place["start"]["line"]
                count = item["s"].get(key, 0)
                # As in Istanbul's own reports, a statement counts on the line where it starts.
                current.hits[first] = max(count, current.hits.get(first, 0))
            for key, place in item.get("branchMap", {}).items():
                counts = item.get("b", {}).get(key, [])
                number = (place.get("loc") or place.get("start") or {}).get("start", {}).get("line") or place.get("line")
                if number and counts:
                    done, total = current.missed_branches.get(number, (0, 0))
                    current.missed_branches[number] = (done + sum(c > 0 for c in counts), total + len(counts))
        return files, []
    raise Unreadable("this JSON is neither coverage.py's nor Istanbul's coverage-final.json")


def read_go(text):
    files = {}
    for line in text.splitlines()[1:]:
        match = re.match(r"(.+):(\d+)\.(\d+),(\d+)\.(\d+) (\d+) (\d+)$", line.strip())
        if match:
            name, first, _, last, column, _, count = match.groups()
            last = int(last) - (int(column) <= 2 and int(last) > int(first))  # the block ends at its closing brace
            files.setdefault(name, FileCoverage()).ranges.append((int(first), last, int(count)))
    return files, []


def read_report(path):
    text = read_text(path, 400_000_000)
    if text is None:
        raise Unreadable("the file is missing, binary, or too large")
    head = text.lstrip("\ufeff \r\n\t")[:4000]
    if not head:
        raise Unreadable("the report is empty")
    try:
        if head.startswith("mode:"):
            return read_go(text)
        if head.startswith("{"):
            return read_json(text)
        if head.startswith("<"):
            return read_xml(text)
        if re.search(r"^(TN|SF):", head, re.M):
            return read_lcov(text)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        raise Unreadable(f"the report is damaged: {type(error).__name__}: {error}")
    raise Unreadable("unknown format. This script reads lcov, Cobertura, JaCoCo, coverage.py, Go, and Istanbul reports")


# --- matching paths -----------------------------------------------------------------------------------

class Paths:
    """Turns a path from a report into a path of this repository."""

    def __init__(self, root, names, mapping):
        self.root, self.names, self.mapping = root, set(names), mapping
        self.by_name = {}
        for name in names:
            self.by_name.setdefault(name.rsplit("/", 1)[-1], []).append(name)
        self.modules = {}
        for name in names:
            if name.rsplit("/", 1)[-1] == "go.mod":
                match = re.search(r"^module\s+\"?([^\s\"]+)", read_text(root / name) or "", re.M)
                if match:
                    self.modules[match.group(1)] = name[:-len("go.mod")]

    def find(self, name, sources):
        """The path in the repository, None when there is none, or False when several fit."""
        name = name.replace("\\", "/")
        for old, new in self.mapping:
            if name.startswith(old):
                name = new + name[len(old):]
        candidates = [name, *(f"{source.rstrip('/')}/{name}" for source in sources if source)]
        for module, folder in self.modules.items():
            if name.startswith(module + "/"):
                candidates.append(folder + name[len(module) + 1:])
        for candidate in candidates:
            candidate = candidate.removeprefix("./")
            if candidate in self.names:
                return candidate
            for base in (str(self.root).replace("\\", "/"),):
                if candidate.lower().startswith(base.lower() + "/") and candidate[len(base) + 1:] in self.names:
                    return candidate[len(base) + 1:]
        best, length, parts = [], 0, name.split("/")
        for option in self.by_name.get(parts[-1], []):
            own = option.split("/")
            same = 0
            while same < min(len(own), len(parts)) and own[-1 - same] == parts[-1 - same]:
                same += 1
            if same == len(parts) or same == len(own):  # one is the tail of the other
                best, length = ([option], same) if same > length else (best + [option], length) if same == length else (best, length)
        return best[0] if len(best) == 1 else False if best else None


# --- judging ------------------------------------------------------------------------------------------

def indent(line):
    return len(line) - len(line.lstrip())


def error_path(lines, number):
    """True when the line raises or returns an error, or stands in a block that handles one."""
    line = lines[number - 1]
    if ERROR_LINE.search(line) or ERROR_BLOCK.search(line):
        return True
    depth, steps = indent(line), 0
    for at in range(number - 2, -1, -1):
        above = lines[at]
        if not above.strip() or indent(above) >= depth:
            steps += 1
            if steps > 200:
                return False
            continue
        if ERROR_BLOCK.search(above):
            return True
        depth = indent(above)
        if depth == 0:
            return False
    return False


def is_stale(path, text, coverage, report_time, lines):
    """A reason why the report cannot belong to this version of the file, or None."""
    last = max([*coverage.hits, *(r[1] for r in coverage.ranges)], default=0)
    if last > len(lines):
        return f"the report speaks of line {last}, but the file has {len(lines)}"
    for number, wanted in coverage.checksums.items():
        found = hashlib.md5(lines[number - 1].encode("utf-8")).digest()
        if base64.b64encode(found).decode().rstrip("=") != wanted.rstrip("="):
            return f"line {number} has changed since the report was made"
    listed = len(coverage.hits)
    if listed and listed < 0.95 * (len(lines) - (not lines[-1])):  # some tools, such as V8's, list every line, blank ones too
        blank = [n for n in sorted(coverage.hits) if not lines[n - 1].strip()]
        if blank:
            return f"the report counts line {blank[0]}, which is blank now"
    if path.stat().st_mtime > report_time + 1:
        return "the file was saved after the report was made"
    return None


def line_hits(coverage, wanted, code):
    """{line: count} for the wanted lines that hold code the report knows about."""
    hits = {n: coverage.hits[n] for n in wanted if n in coverage.hits and n in code}
    for first, last, count in coverage.ranges:
        for number in range(first, last + 1):
            if number in wanted and number in code:
                hits[number] = max(count, hits.get(number, 0))
    return hits


def grouped(numbers, known):
    """Runs of lines with no covered line of code between them."""
    groups = []
    for number in sorted(numbers):
        if groups and not any(n in known for n in range(groups[-1][-1] + 1, number)):
            groups[-1].append(number)
        else:
            groups.append([number])
    return groups


def add_hints(report, rule, name, lines, hints):
    """Small gaps: one finding each while they are few, one per file when they are many."""
    open_hints = [h for h in hints if not allow_reason(lines, h[0])]
    if len(open_hints) > 3:
        many = ", ".join(place for _, place, _ in open_hints[:25]) + (f" and {len(open_hints) - 25} more" if len(open_hints) > 25 else "")
        what = "small gaps that no test runs: " if rule == "untested-line" else "lines run, but no test takes one of their branches: "
        report.add("LOW", rule, name, open_hints[0][0], f"{len(open_hints)} {what}{many}.")
        hints = [h for h in hints if h not in open_hints]
    for number, _, message in hints:
        report.add("LOW", rule, name, number, message, lines[number - 1], allow_in=lines)


def judge(report, name, lines, hits, branches, wanted):
    small, forks = [], []
    missing = {n for n, count in hits.items() if count == 0}
    covered = {n for n, count in hits.items() if count}
    for group in grouped(missing, covered | (set(range(1, len(lines) + 1)) - wanted)):
        errors = [n for n in group if error_path(lines, n)]
        first, last = group[0], group[-1]
        place = f"line {first}" if first == last else f"lines {first}-{last}"
        size = f"{len(group)} changed line{'s' if len(group) > 1 else ''} of code"
        if errors:
            report.add("MEDIUM", "untested-error-path", name, errors[0], f"No test runs this error path ({place}, {size}). Make the failure happen in a test and "
                       "check what the caller gets.", lines[errors[0] - 1], allow_in=lines)
        elif len(group) >= 5:
            report.add("MEDIUM", "untested-block", name, first, f"No test runs {place} ({size}). Add a test that enters this code, or say why it needs none.",
                       lines[first - 1], allow_in=lines)
        else:
            small.append((first, place.split()[-1], f"No test runs {place}."))
    for number, (taken, total) in sorted(branches.items()):
        following = next((n for n in range(number + 1, min(number + 4, len(lines) + 1)) if n in hits), None)
        if number not in covered or taken >= total or following in missing:  # the body that never runs is reported already
            continue
        count = f"{total - taken} of its {total} branches" if total > 1 else "one of its branches"
        if re.search(r"\)\s*(?:throw|return\s.*\berr(?:or)?)\b|\bor (?:die|raise)\b|\b(?:raise|throw)\b.*\bif\b", lines[number - 1]):
            report.add("MEDIUM", "untested-error-path", name, number, f"The line runs, but no test takes {count}, and it raises an error. Make the failure "
                       "happen in a test and check what the caller gets.", lines[number - 1], allow_in=lines)
        else:
            forks.append((number, str(number), f"The line runs, but no test takes {count}."))
    add_hints(report, "untested-line", name, lines, small)
    add_hints(report, "untested-branch", name, lines, forks)
    return len(covered), len(hits)


def merge(files, more):
    for name, new in more.items():
        old = files.setdefault(name, FileCoverage())
        for number, count in new.hits.items():
            old.hits[number] = old.hits.get(number, 0) + count
        old.ranges += new.ranges
        old.checksums.update(new.checksums)
        for number, (taken, total) in new.missed_branches.items():
            before = old.missed_branches.get(number, (0, total))
            old.missed_branches[number] = (max(taken, before[0]), max(total, before[1]))


def changed_code(root, changed, exclude):
    """{path: (language, text, numbers of all lines of code)} for the files whose change holds code to test."""
    found = {}
    for name in sorted(changed):
        lang = language_of(name)
        if not lang or TEST_PATH.search(name) or exclude and re.search(exclude, name):
            continue
        text = read_text(root / name)
        if text is None or is_generated(name, text) or name.endswith((".pyi", ".d.ts")):
            continue
        numbers = code_lines(text, lang)
        if numbers & set(changed[name]):
            found[name] = lang, text, numbers
    return found


def check(args, report):
    here = Path(args.root).resolve()
    top = git(here, "rev-parse", "--show-toplevel")
    if top is None:
        return report.skip(args.root, "not a git repository, so the changed lines are unknown")
    root = Path(top.strip()).resolve()
    changed = added_lines(root, args.base)
    if changed is None:
        return report.skip(args.root, f"git could not compare with {args.base or 'HEAD'}")
    code = changed_code(root, changed, args.exclude)
    if args.base and not code:
        return None  # no code, so no coverage report is needed either
    names = walk(root)
    found = [Path(p) for p in args.reports] or [p for p in (base / place for base in dict.fromkeys((here, root)) for place in USUAL_PLACES) if p.is_file()]
    if not found:
        return report.skip("coverage report", "none found at the usual places. Run the tests with coverage first, then pass the path of the report")

    paths = Paths(root, names, [tuple(m.split("=", 1)) for m in args.map])
    files, times, unknown, ambiguous = {}, {}, [], []
    for path in found:
        try:
            content, sources = read_report(path)
        except Unreadable as reason:
            report.skip(path, str(reason))
            continue
        except OSError as error:
            report.skip(path, f"could not be read: {error}")
            continue
        mapped = {}
        for name, coverage in content.items():
            own = paths.find(name, sources)
            if own:
                merge(mapped, {own: coverage})
                times[own] = max(times.get(own, 0), path.stat().st_mtime)
            else:
                (ambiguous if own is False else unknown).append(name)
        merge(files, mapped)
        report.note(f"Read {path.name}: {len(content)} files, {len(mapped)} of them in this repository.")
    if not files:
        if unknown or ambiguous:
            report.skip("the report", f"none of its paths match a file here, for example {(unknown + ambiguous)[0]}. Use --map OLD=NEW to translate the start of the path")
        elif not report.skipped:
            report.skip("the report", "it lists no files, so the coverage run measured nothing")
        return None

    if any(name.endswith((".java", ".kt", ".scala")) for name in files):
        report.note("JaCoCo does not mark a line that ends in an exception as run, so for JVM code an untested error path may be tested after all. Look for the test.")
    families = {FAMILY.get(language_of(n), language_of(n)) for n in files}
    covered = total = 0
    for name, (lang, text, numbers) in code.items():
        lines, wanted = text.split("\n"), set(changed[name])
        coverage = files.get(name)
        if coverage is None:
            if FAMILY.get(lang, lang) in families:
                doubtful = next((a for a in ambiguous if a.rsplit("/", 1)[-1] == name.rsplit("/", 1)[-1]), None)
                report.skip(name, f"{doubtful} in the report fits several files; use --map" if doubtful else
                            "not in the report: no test loads it, or the coverage settings leave it out. If that is on purpose, use --exclude")
            else:
                report.skip(name, f"the report has no {lang} files", incomplete=False)
            continue
        stale = is_stale(root / name, text, coverage, times[name], lines)
        if stale:
            report.skip(name, f"stale report: {stale}. Run the tests with coverage again")
            continue
        report.checked += 1
        done, of = judge(report, name, lines, line_hits(coverage, wanted, numbers), coverage.missed_branches, wanted)
        covered, total = covered + done, total + of
    if total:
        percent = 100 * covered / total
        report.note(f"{covered} of {total} changed lines of code were run by a test ({percent:.0f}%).")
        if args.min is not None and percent < args.min:
            report.add("HIGH", "below-minimum", "", 0, f"Tests run {percent:.1f}% of the changed lines of code; --min asks for {args.min:g}%.")
    elif not report.skipped and not args.base:
        report.skip("the diff", "it changes no line that the report counts as code")
    return None


def main():
    parser = argparse.ArgumentParser(description="List the changed lines that no test runs, from an existing coverage report.")
    parser.add_argument("reports", nargs="*", help="coverage reports (default: the usual file names)")
    parser.add_argument("--base", help="commit or branch to compare with (default: uncommitted changes)")
    parser.add_argument("--min", type=float, metavar="PERCENT", help="exit 1 when tests run less than this share of the changed lines")
    parser.add_argument("--map", action="append", default=[], metavar="OLD=NEW", help="replace the start of paths in the report, for example /app/=")
    parser.add_argument("--root", default=".", help="folder of the project (default: here)")
    add_arguments(parser)
    args = parser.parse_args()
    if any("=" not in m for m in args.map):
        parser.error("--map needs OLD=NEW")
    report = Report("change-coverage", "changed file")
    check(args, report)
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
