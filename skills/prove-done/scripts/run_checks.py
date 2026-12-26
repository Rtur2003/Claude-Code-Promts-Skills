#!/usr/bin/env python3
"""Finds the checks a project already defines, runs them, and prints their real exit codes.

    run_checks.py                    list the checks it found; runs nothing
    run_checks.py --run              run all of them, except those that change files or need more than this machine
    run_checks.py --run test lint    run only the checks with these labels
    run_checks.py --run --cmd "npm run test:e2e"    add a command it did not find

The script adds no pipes of its own. A command that hides its exit code, such as `jest || true` or
`npm test | tail`, is marked, and a 0 from it does not count as a pass. The same holds for a test command
that ran no tests or skipped every one. The fingerprint identifies the exact working tree that was checked: if the code
changes afterwards, the fingerprint changes and the evidence no longer applies.
Exit code: 0 = every check passed, 1 = a check failed, 2 = nothing ran, or a 0 proves nothing because the
check hides its exit code or ran no tests, or a label that you named does not exist.
Standard library only.
"""

import argparse
import hashlib
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from check_table import Check, ci_commands, discover, manifests  # noqa: E402
import apei_report  # noqa: E402
from apei_report import json_text, say, write  # noqa: E402
from testrun import OUTPUT_LIMIT, excerpt, hidden_exit, is_check, mask_command, nothing_ran, run, stop_on_signals  # noqa: E402

# --- Judging ------------------------------------------------------------------------------

def hidden_check(check):
    return hidden_exit(check.command) or next((reason for body in check.bodies if (reason := hidden_exit(body))), None)


# --- Evidence ----------------------------------------------------------------------------

def fingerprint(root):
    """Hash of HEAD plus every tracked change and untracked file, or None outside git."""
    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True)

    head = git("rev-parse", "--verify", "HEAD")
    if head.returncode != 0:
        return None
    digest = hashlib.sha256(head.stdout)
    digest.update(git("diff", "HEAD", "--binary", "--no-ext-diff").stdout)
    top = git("rev-parse", "--show-toplevel").stdout.decode("utf-8", "surrogateescape").strip()
    for name in sorted(git("ls-files", "--others", "--exclude-standard", "-z", "--full-name").stdout.split(b"\0")):
        if name:
            digest.update(name)
            try:
                with open(os.path.join(top, os.fsdecode(name)), "rb") as handle:
                    digest.update(hashlib.sha256(handle.read()).digest())
            except OSError:
                pass
    return digest.hexdigest()[:12]


def judge_result(check, code, output, empty=None):
    """"failed", "hidden", "empty", or "passed"."""
    empty = check.label in ("test", "custom", "check") and (nothing_ran(output) if empty is None else empty)
    if code == 0:
        return "hidden" if hidden_check(check) else "empty" if empty else "passed"
    return "empty" if code == 5 and empty else "failed"  # pytest and unittest return 5 when they collect nothing


# --- Output ----------------------------------------------------------------------------------

def show_problems(problems):
    for problem in problems:
        say(problem if problem.startswith("no check is labelled") else f"cannot read {problem}")


def show_nothing(root, problems):
    say("no checks found. Pass one with --cmd, or state that this change is not verified.")
    show_problems(problems)
    seen = manifests(root)
    if seen:
        say(f"manifests: {', '.join(seen[:12])}" + (f" and {len(seen) - 12} more" if len(seen) > 12 else ""))
    commands = ci_commands(root)
    likely = [item for item in commands if is_check(item[1]) and not re.search(r"\$\{\{|--(help|version)\b", item[1])]
    if likely:
        say("commands in the CI configuration that look like checks (read them, then pass one with --cmd):")
        for name, command in likely[:15]:
            say(f"  {mask_command(command)[:140]}   ({name})")


def show_list(checks, notes, problems):
    for check in checks:
        extra = "  runs with CI=true" if check.note else ""
        say(f"{check.label:<10} {mask_command(check.command):<45} ({mask_command(' '.join(check.source.split()))[:120]}){extra}")
    for check in checks:
        if check.hold:
            say(f"not run unless named: `{mask_command(check.command)}`: {check.hold}")
        if hidden_check(check):
            say(f"warning: `{mask_command(check.command)}`: {hidden_check(check)}; a 0 from it proves nothing")
    show_problems(problems)
    for note in notes:
        say(f"note: {note}")
    say("nothing was run; add --run to execute")


def main():
    parser = argparse.ArgumentParser(description="Run a project's own checks and report their real exit codes.")
    parser.add_argument("labels", nargs="*", help="only run checks with these labels, such as test or lint")
    parser.add_argument("--run", action="store_true", help="execute the checks (default: only list them)")
    parser.add_argument("--cmd", action="append", default=[], help="an extra command to run; repeatable")
    parser.add_argument("--root", default=".", help="project directory")
    parser.add_argument("--timeout", type=int, default=900, help="seconds allowed per check (default 900)")
    parser.add_argument("--tail", type=int, default=25, help="output lines shown for a failure (default 25)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()
    stop_on_signals()

    if not os.path.isdir(args.root):
        print(f"error: {args.root} is not a directory", file=sys.stderr)
        return 2
    notes, problems = [], []
    checks = discover(args.root, notes, problems)
    known = list(dict.fromkeys(check.label for check in checks))
    unknown = [label for label in dict.fromkeys(args.labels) if label not in known]
    if args.labels:
        checks = [check for check in checks if check.label in args.labels]
        problems += [f"no check is labelled '{label}'. Labels in this project: {', '.join(known)}" for label in unknown if known]
    checks += [Check("custom", command, "--cmd") for command in args.cmd]

    if not checks:
        if known and not args.json:
            show_problems(problems)
            say("nothing was run")
        elif args.json:
            write(json_text({"results": [], "passed": False, "problems": problems, "manifests": manifests(args.root),
                              "candidates": [mask_command(command) for _, command in ci_commands(args.root) if is_check(command)]} if args.run else []))
        else:
            show_nothing(args.root, problems)
        return 2
    if not args.run:
        if args.json:
            write(json_text([{"label": c.label, "command": mask_command(c.command), "source": mask_command(c.source), "hides_exit_code": hidden_check(c), "not_run_because": c.hold or None} for c in checks]))
        else:
            show_list(checks, notes, problems)
        return 0

    held = [check for check in checks if check.hold and check.label not in args.labels]
    checks = [check for check in checks if check not in held]
    before = fingerprint(args.root)
    results = []
    for check in checks:
        done = run(check.command, args.root, args.timeout)
        verdict = judge_result(check, done.code, done.text, done.empty)
        results.append({"label": check.label, "command": mask_command(check.command), "exit_code": done.code, "seconds": round(done.seconds, 1), "verdict": verdict,
                        "hides_exit_code": hidden_check(check), "no_tests": done.empty if verdict == "empty" else None, "too_much_output": done.flooded,
                        "left_process": done.left, "output": excerpt(done.text, args.tail)})
    after = fingerprint(args.root)
    verdicts = [result["verdict"] for result in results]
    status = 1 if "failed" in verdicts else 2 if not results or problems or set(verdicts) != {"passed"} else 0

    if args.json:
        write(json_text({"fingerprint": before, "tree_changed_during_run": before != after, "results": results, "passed": status == 0, "problems": problems,
                          "not_run": [{"label": c.label, "command": mask_command(c.command), "reason": c.hold} for c in held]}))
        return status

    for result in results:
        if result["verdict"] in ("failed", "empty"):
            say(f"--- {result['command']}: errors and last lines, {args.tail} at most")
            say(result["output"])
            say("")
    if results:
        say("| Check | Command | Exit code | Time |")
        say("|---|---|---|---|")
    for result in results:
        words = {"hidden": " (hidden)", "empty": f" ({result['no_tests']})"}
        code = "stopped" if result["too_much_output"] else "timed out" if result["exit_code"] is None else result["exit_code"]
        shown = result["command"].replace("|", "\\|")
        say(f"| {result['label']} | `{shown}` | {code}{words.get(result['verdict'], '')} | {result['seconds']}s |")
    say("")
    if before:
        say(f"working tree fingerprint: {before}" + ("  (the checks modified files; re-run on the final tree)" if before != after else ""))
    for result in results:
        if result["verdict"] == "hidden":
            say(f"warning: `{result['command']}`: {result['hides_exit_code']}, so its 0 is not a pass. Run the underlying command directly")
        if result["verdict"] == "empty":
            say(f"warning: `{result['command']}`: {result['no_tests']}, so it proves nothing")
        if result["too_much_output"]:
            say(f"note: `{result['command']}` printed more than {OUTPUT_LIMIT // 1_000_000} MB and was stopped. If that is normal for it, send the output to a file")
        if result["left_process"]:
            say(f"note: `{result['command']}` left a process running; it was stopped")
    for check in held:
        say(f"not run: `{mask_command(check.command)}`: {check.hold}. Name its label to run it")
    show_problems(problems)
    say(f"{verdicts.count('passed')} of {len(results)} check(s) passed" + (f", {len(held)} not run" if held else ""))
    return status


if __name__ == "__main__":
    apei_report.run(main)
