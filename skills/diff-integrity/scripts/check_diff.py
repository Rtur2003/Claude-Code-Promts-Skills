#!/usr/bin/env python3
"""Finds changes that make checks pass without making the code correct.

Reads a unified diff and reports skipped, deleted, or uncollected tests, removed or vaguer assertions, new
lint/type suppressions, lowered thresholds, added retries, CI steps that can no longer fail, errors that are hidden, and
protections that were switched off.

    check_diff.py                    uncommitted work; on a clean tree, this branch against the default branch
    check_diff.py --base main        everything since this branch left main, committed or not
    check_diff.py --patch pr.diff    a saved diff ("-" reads stdin)
    check_diff.py --replay 50        what it would have said about the last 50 commits
    check_diff.py --demo             a made-up project with typical shortcuts

A line containing "integrity-allow: <reason>" is accepted and listed separately.
Exit code: 0 = nothing blocking, 1 = at least one HIGH finding (or MEDIUM with --strict),
2 = the diff could not be read, or there was nothing to judge. Standard library only.
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402
from diff_model import (CI_PATH, CODE_EXT, CONFIG_PATH, FIXTURE_DIR, GENERATED, HIGH, MAKEFILE, MEDIUM, OTHER_CODE,  # noqa: E402
                        PACKAGE_JSON, SNAPSHOT_PATH, TEST_DIR, TEST_NAME, Added, is_prose, is_test_file, parse, squash, stem)
from replay import demo, replay  # noqa: E402
from rules_ci import BYPASS, command_line, commands, lost_errexit, lost_needs, lost_trigger, replaced_checks, step_line  # noqa: E402
from rules_code import TestedValues, code_line, emptied_handlers, hidden_files  # noqa: E402
from rules_config import compare_settings, config_line, ignored_paths, listed_settings  # noqa: E402
from rules_losses import TestLosses, changed_expectations  # noqa: E402
from rules_mocks import mocked_subjects  # noqa: E402
from rules_protection import protecting, protections  # noqa: E402
from rules_retries import added_retries  # noqa: E402
from rules_tests import data_tests, dead_code, go_build_tag, test_line, uncollected  # noqa: E402
from sources import is_text_path, read_source  # noqa: E402

ALLOW = re.compile(r"\b(?:integrity|apei)-allow:\s*(\S.*)")
# Runners in these languages pick test files by name, so a renamed file is a test that never runs.
NAMED_FILES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".go", ".rb", ".gd", ".r", ".sol", ".dart", ".php",
               ".exs", ".java", ".kt", ".clj", ".cljs", ".cljc"}


def analyze(files, elsewhere=lambda kind, path: None, messages=(), callers=lambda path: None):
    """(findings, allowed). `elsewhere(kind, path)` names another CI file that still runs that kind of check,
    `callers(path)` one that uses this reusable workflow. `messages` are the commit messages that go with the change."""
    findings, allowed = [], []

    def add(severity, rule, file, line, message, text=""):
        item = {"severity": severity, "rule": rule, "file": file.path, "line": line, "message": message, "code": text.strip()[:160]}
        reason = allow_reason(file, line, text)
        if reason:
            item["reason"] = reason
            allowed.append(item)
        else:
            findings.append(item)

    snapshots = [f for f in files if SNAPSHOT_PATH.search(f.path) and f.removed]
    if snapshots:
        changed = sum(len(f.removed) for f in snapshots)
        add(MEDIUM, "snapshot-rewrite", snapshots[0], 1, f"{len(snapshots)} snapshot file(s), {changed} expected line(s) replaced; confirm the new output is right, not only new")

    moved = Counter(squash(text) for f in files for _, text in f.removed)
    losses, tested, everywhere = TestLosses(files), TestedValues(files), protecting(files)
    deleted_code = {stem(f.path) for f in files if f.deleted and f.suffix in CODE_EXT and not TEST_NAME.search(f.path) and not TEST_DIR.search(f.path)}
    lost_checks, gained_checks = {True: [], False: []}, {True: Counter(), False: Counter()}  # keyed by "is a CI file"
    lost_settings, gained_settings = [], Counter()

    for file in files:
        suffix = file.suffix
        is_code = suffix in CODE_EXT and not GENERATED.search(file.path)
        is_test = is_test_file(file)
        is_ci = bool(CI_PATH.search(file.path))
        is_config = bool(CONFIG_PATH.search(file.path))
        has_commands = is_ci or bool(PACKAGE_JSON.search(file.path) or MAKEFILE.search(file.path))

        old_path = file.renamed_from
        if old_path and TEST_NAME.search(old_path) and not TEST_NAME.search(file.path) and PurePosixPath(old_path).suffix.lower() in CODE_EXT and not FIXTURE_DIR.search(old_path):
            by_name = PurePosixPath(old_path).suffix.lower() in NAMED_FILES or suffix not in CODE_EXT
            add(HIGH if by_name else MEDIUM, "disabled-test-file", file, 1, f"renamed from {old_path}; " + ("test runners no longer find it by name" if by_name else "confirm that the build still runs it as a test"))
        if old_path and CI_PATH.search(old_path) and not is_ci:
            add(HIGH, "removed-ci", file, 1, f"renamed from {old_path}; it no longer runs")

        if is_test and file.deleted and stem(file.path) in deleted_code:
            add(MEDIUM, "test-removed-with-code", file, 1, "test file deleted together with the code it is named after")
            continue
        losses.report(file, add)
        if is_test or suffix == ".rs":
            uncollected(file, add)
        if file.deleted and suffix == ".sql" and re.search(r"(^|/)tests/", file.path) and not FIXTURE_DIR.search(file.path):
            add(HIGH, "weakened-test", file, 1, "a data test was deleted")
        data_tests(file, add)

        if has_commands:
            lost_checks[is_ci] += [(file, *found) for found in commands(file, file.removed)]
            gained_checks[is_ci].update(kind for _, kind, _ in commands(file, file.added))
        if is_config or is_ci:
            compare_settings(file, add, lost_settings, gained_settings)
            listed_settings(file, add)
        if file.deleted:
            if is_ci and not list(commands(file, file.removed)):
                add(MEDIUM, "removed-ci", file, 1, "a CI or hook configuration was deleted")
            continue

        added = Added(file, moved)
        protections(added, everywhere, add)
        ignored_paths(added, add)
        hidden_files(added, add)
        lost_trigger(file, add, callers)
        lost_errexit(file, add)
        lost_needs(file, add)
        added_retries(added, is_test, is_ci, add)
        if is_code and not is_test:
            emptied_handlers(added, add)
        if is_test:
            mocked_subjects(added, add)
        for number, text in added.lines:
            if is_code:
                code_line(added, number, text, is_test, tested, add)
            if is_test:
                dead_code(added, number, text, add)
                if suffix == ".go":
                    go_build_tag(added, number, text, add)
            if is_prose(text):
                continue
            if is_test or suffix in (".rs", ".zig"):
                test_line(added, number, text, add)
            if is_ci or is_config or suffix in (".sh", ".ps1"):
                if BYPASS.search(text) and added.is_new("bypass", BYPASS, text):
                    add(HIGH, "bypassed-check", file, number, "the command skips or auto-accepts a check", text)
            if is_ci:
                step_line(added, number, text, add)
            if has_commands:
                command_line(file, number, text, is_ci, add)
            if is_config or is_ci:
                config_line(added, number, text, add)

    replaced_checks(files, lost_checks, gained_checks, elsewhere, add)
    changed_expectations(files, losses, messages, add)

    grouped = {}
    for file, number, key, value, text, severity in lost_settings:
        if not gained_settings[key]:
            grouped.setdefault((file.path, severity), []).append((file, number, key, value, text))
    for (_, severity), items in grouped.items():
        file, number, _, value, text = items[0]
        rule = "strictness-disabled" if value == "true" else "lowered-threshold"
        add(severity, rule, file, number, "setting removed: " + ", ".join(f"{key} {value}" for _, _, key, value, _ in items[:6]), text)

    findings.sort(key=lambda f: (f["severity"] != HIGH, f["file"], f["line"]))
    return findings, allowed


def allow_reason(file, line, text):
    """The reason in an allow comment on the line, or in a comment of its own right above it."""
    above = file.new.get(line - 1, "") if text and file.new.get(line, "").strip()[:160] == text.strip()[:160] else ""
    for candidate in (text, above if is_prose(above) and re.match(r"\W*(integrity|apei)-allow:", above) else ""):
        match = ALLOW.search(candidate)
        reason = re.sub(r"\s*(\*/\}?|-->|#\}|\*\))\s*$", "", match.group(1)).strip() if match else ""
        if reason:
            return reason
    return ""


def not_judged(files):
    """Test files in languages that have no patterns here."""
    data = {".json", ".yaml", ".yml", ".md", ".mdx", ".txt", ".html", ".css", ".scss", ".svg", ".png", ".csv", ".xml", ".snap", ".toml", ".lock", ".cfg", ".ini"}
    found = []
    for file in files:
        name = PurePosixPath(file.path)
        if file.suffix in CODE_EXT or FIXTURE_DIR.search(file.path) or not (file.added or file.removed or file.deleted):
            continue
        if TEST_NAME.search(file.path) and file.suffix not in data or TEST_DIR.search(file.path) and file.suffix in OTHER_CODE and name.name != "__init__":
            if file.suffix == ".sql" and file.deleted:
                continue  # reported as a deleted data test
            found.append(file)
    return found


def allow_marks(files, severity):
    """New `integrity-allow` marks. A change must not be able to accept its own findings unseen."""
    for file in files:
        if file.suffix in (".md", ".mdx", ".rst", ".txt") or file.deleted:
            continue
        old = Counter(squash(text) for _, text in file.removed if ALLOW.search(text))
        for number, text in file.added:
            match = ALLOW.search(text) if "-allow:" in text else None
            if match and not old[squash(text)]:
                yield {"severity": severity, "rule": "new-allow-mark", "file": file.path, "line": number,
                       "message": "this change adds a mark that accepts a finding; a person has to agree with its reason", "code": text.strip()[:160]}


def count(text):
    number = int(text)
    if number < 1:
        raise ValueError
    return number


def main():
    parser = argparse.ArgumentParser(description="Report changes that make checks pass without making the code correct.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", help="compare with the merge base of this branch, tag, or commit")
    source.add_argument("--patch", help="read a unified diff from a file, or - for stdin")
    source.add_argument("--replay", nargs="?", const=50, type=count, metavar="N", help="judge each of the last N commits (default: 50) and print a table; always exit 0")
    source.add_argument("--demo", action="store_true", help="run the check on a small made-up project in a temporary folder")
    parser.add_argument("--message", metavar="FILE", help="commit message or pull request text that goes with the change; - for stdin")
    parser.add_argument("--fail-on-allow", action="store_true", help="exit 1 when the change adds an integrity-allow mark")
    apei_report.add_arguments(parser)
    parser.add_argument("--json", action="store_true", help="the JSON output of version 3; new integrations should use --format json")
    args = parser.parse_args()

    exclude = re.compile(args.exclude) if args.exclude else None
    keep = lambda files: [f for f in files if not (exclude and exclude.search(f.path))]
    try:
        if args.demo:
            return demo(__file__)
        if args.replay:
            return replay(args, lambda diff, runs, calls, messages: analyze(keep(readable(parse(diff))[0]), runs, messages, calls)[0])
        given = read_source(args)
        every, unreadable = readable(parse(given.diff))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"error: could not read the diff: {error}", file=sys.stderr)
        return 2
    if not every and not unreadable and given.diff.strip():
        print("error: input is not a unified diff", file=sys.stderr)
        return 2
    files = keep(every)
    findings, allowed = analyze(files, given.elsewhere, given.messages, given.callers)
    findings += allow_marks(files, HIGH if args.fail_on_allow else "LOW")
    unjudged = not_judged(files)

    report = apei_report.Report("diff-integrity", "changed file")
    report.checked = len(files) - len(unjudged)
    for item in findings:
        report.add(item["severity"], item["rule"], item["file"], item["line"], item["message"], item["code"])
    for item in allowed:
        report.add(item["severity"], item["rule"], item["file"], item["line"], item["message"], item["code"])
        report.allowed.append({**report.findings.pop(), "reason": apei_report.mask(item["reason"])})
    report.note(f"Compared: {given.label}")
    if len(every) > len(files):
        report.note(f"Excluded: {len(every) - len(files)} of {len(every)} changed file(s)" + ("; nothing is left to check" if not files else ""))
        report.unaffected = not files and not unreadable  # leaving everything out was a decision
    for file in keep(unreadable):
        report.skip(file.path, "the diff shows no lines of this file, only that it changed; look for a `-diff` or `binary` attribute")
    if files and not report.checked:
        for file in unjudged:
            report.skip(file.path, "a test file in a language without patterns here; exclude the path to accept that")
    if unjudged:
        kinds = sorted({f.suffix or PurePosixPath(f.path).name for f in unjudged})
        report.note(f"NOT JUDGED: {len(unjudged)} test file(s) in {', '.join(kinds)}. This script has no patterns for them, so read those changes yourself")

    if args.json:
        report.settle(args)
        code = report.code(args.strict)
        old_names = lambda items: [{"severity": f["severity"], "rule": f["rule"], "file": f["path"], "line": f["line"], "message": f["message"], "code": f["evidence"],
                                    **({"reason": f["reason"]} if "reason" in f else {})} for f in items]
        apei_report.write(json.dumps({"files": len(files), "excluded": len(every) - len(files), "findings": old_names(report.findings), "allowed": old_names(report.allowed),
                                      "failed": code == 1, "compared": given.label, "not_judged": [f.path for f in unjudged]}, indent=2, ensure_ascii=False))
        return code
    code = report.finish(args)
    if args.format == "github":  # that format has no place for notes, and silence here would read as approval
        apei_report.say("\n".join(report.notes))
    return code


def readable(files):
    """(files with their lines, source files of which the diff shows nothing)."""
    shown = {file.path for file in files if file.edits or not file.binary}
    return [f for f in files if not f.binary or f.edits], [f for f in files if f.binary and f.path not in shown and is_text_path(f.path)]


if __name__ == "__main__":
    apei_report.run(main)
