#!/usr/bin/env python3
"""Runs the checks of action.yml on a pull request and writes the log, annotations, job summary, and SARIF file.

Settings come from environment variables, because action.yml passes its inputs that way:
BASE or BASE_REF, CHECKS, STRICT, EXCLUDE, FAIL_ON_ALLOW, DEPENDENCIES, PRIVATE, OSV, ANNOTATIONS, SARIF_FILE.
Exit code: 0 = clean, 1 = a blocking finding, 2 = a check could not run. Standard library only.
"""

import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
DEFAULT = "diff-integrity dependency-check"
CHECKS = {  # name: script below the root of the action
    "diff-integrity": "skills/diff-integrity/scripts/check_diff.py",
    "dependency-check": "skills/dependency-check/scripts/check_deps.py",
    "workflow-audit": "plugins/apei-infra/skills/workflow-audit/scripts/audit_workflows.py",
    "migration-check": "plugins/apei-backend/skills/migration-check/scripts/check_migrations.py",
    "privacy-check": "plugins/apei-backend/skills/privacy-check/scripts/check_privacy.py",
    "locale-check": "plugins/apei-web/skills/locale-check/scripts/check_locales.py",
    "a11y-check": "plugins/apei-web/skills/a11y-check/scripts/check_a11y.py",
    "claude-api-scan": "plugins/apei-ai/skills/claude-api-scan/scripts/scan_api.py",
}
SUMMARY_LIMIT = 200_000  # GitHub refuses a step summary over 1 MiB


class Stop(Exception):
    """Something that makes the whole run useless."""


def setting(name, default=""):
    return os.environ.get(name, "").strip() or default


def on(name, default):
    value = setting(name, default).lower()
    if value not in ("true", "false"):
        raise Stop(f"{name.lower().replace('_', '-')} must be true or false, not '{value}'")
    return value == "true"


def git(*args):
    done = subprocess.run(["git", *args], capture_output=True, stdin=subprocess.DEVNULL)
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def find_base():
    base = setting("BASE") or (f"origin/{setting('BASE_REF')}" if setting("BASE_REF") else "")
    if not base:
        raise Stop("no base to compare with. Run on pull_request events, or set the 'base' input.")
    start = git("merge-base", base, "HEAD")
    if not start:
        raise Stop(f"no common history with '{base}'. Use actions/checkout with fetch-depth: 0.")
    if not git("diff", "--name-only", start) and not git("ls-files", "--others", "--exclude-standard"):
        raise Stop(f"nothing differs from '{base}', so nothing was checked.")
    return base


def chosen():
    names = list(dict.fromkeys(re.split(r"[\s,]+", setting("CHECKS", DEFAULT))))
    if not on("DEPENDENCIES", "true"):
        names = [name for name in names if name != "dependency-check"]
    for name in names:
        if name not in CHECKS:
            raise Stop(f"unknown check '{name}'. Known: {', '.join(CHECKS)}.")
        if not (ROOT / CHECKS[name]).is_file():
            raise Stop(f"the script of '{name}' is missing ({CHECKS[name]}). Use a version of this action that contains it.")
    if not names:
        raise Stop("no check is switched on.")
    return names


def pull_request_title():
    """What the pull request says about itself. diff-integrity compares a claimed fix with the changed files."""
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        return str(event["pull_request"]["title"])
    except (KeyError, OSError, TypeError, ValueError):
        return ""


def run(name, base, exclude):
    """(report, exit code, extra text) of one check."""
    command, given = [sys.executable, str(ROOT / CHECKS[name]), "--base", base, "--format", "json"], None
    if exclude:
        command += ["--exclude", exclude]
    if name == "diff-integrity":
        command += ["--fail-on-allow"] if on("FAIL_ON_ALLOW", "false") else []
        if title := pull_request_title():
            command, given = [*command, "--message", "-"], title.encode("utf-8")
    if name == "dependency-check":
        command += [part for pattern in re.split(r"[\s,]+", setting("PRIVATE")) if pattern for part in ("--private", pattern)]
        command += ["--osv"] if on("OSV", "false") else []
    done = subprocess.run(command, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, **({"stdin": subprocess.DEVNULL} if given is None else {"input": given}))
    output, errors = done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace").strip()
    report = apei_report.Report(name)
    try:
        data = json.loads(output)
        report.tool, report.unit, report.checked = data["tool"], data["unit"], data["checked"]
        report.findings, report.allowed, report.skipped, report.notes = data["findings"], data["allowed"], data["not_checked"], data["notes"]
    except (ValueError, KeyError, TypeError):
        report.incomplete = True
        return report, 2, "\n".join(filter(None, [output.strip(), errors, f"{name} gave no report (exit code {done.returncode})"]))
    report.settled, report.limit = True, 0  # the script has applied its options; a job log may be long
    report.incomplete = done.returncode == 2 and bool(report.checked or report.skipped)
    if exclude:  # also for a file that a script could not read
        report.leave_out(re.compile(exclude), {base})
    if not report.checked and not report.findings and not report.skipped:
        report.unaffected = True
        return report, 0, "\n".join(filter(None, [errors, "nothing in this change concerns this check"]))
    report.unaffected = not report.incomplete
    return report, report.code(on("STRICT", "false")), errors


def show(title, text):
    """Log text can hold lines of the pull request, and the runner obeys lines that look like `::command::`."""
    token = secrets.token_hex(16)
    apei_report.write(f"::stop-commands::{token}\n== {title}\n{text}\n\n::{token}::" if on_github() else f"== {title}\n{text}\n")


def on_github():
    return os.environ.get("GITHUB_ACTIONS") == "true"


def summarize(title, text):
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    if len(text) > SUMMARY_LIMIT:
        text = text[:SUMMARY_LIMIT] + "\n... shortened; the log has the rest"
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    with open(target, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"### {title}\n\n{fence}text\n{text}\n{fence}\n\n")


def main():
    try:
        exclude = setting("EXCLUDE")
        try:
            re.compile(exclude)
        except re.error as error:
            raise Stop(f"the 'exclude' input is not a valid regular expression: {error}")
        annotate, strict = on("ANNOTATIONS", "true"), on("STRICT", "false")
        on("OSV", "false"), on("FAIL_ON_ALLOW", "false")
        names, base = chosen(), find_base()
    except Stop as reason:
        print(f"error: {apei_report.mask(reason)}", file=sys.stderr)
        return 2
    codes, runs = [], []
    for name in names:
        report, code, extra = run(name, base, exclude)
        shown = report.as_text(code) if report.checked or report.findings or report.skipped or report.notes else ""
        text = apei_report.visible(apei_report.mask("\n".join(filter(None, [extra, shown]))))  # the log of a public repository is public
        show(name, text)
        summarize(name, text)
        if annotate and on_github():
            lines = [line for line in report.as_github(code).split("\n") if line.startswith("::")]
            if code == 2:
                lines.append(f"::error title={name}::{apei_report.gh_escape('this check could not judge the whole change; see the log')}")
            if lines:
                apei_report.write("\n".join(lines))
        codes.append(code)
        runs += json.loads(report.as_sarif(code))["runs"]
    if setting("SARIF_FILE"):
        path = Path(setting("SARIF_FILE"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0", "runs": runs}, indent=2, ensure_ascii=False), encoding="utf-8")
    return 1 if 1 in codes else 2 if 2 in codes else 0  # a finding outranks an incomplete check


if __name__ == "__main__":
    apei_report.run(main)
