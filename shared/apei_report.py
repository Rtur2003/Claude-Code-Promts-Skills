"""Findings, output formats, exit codes, and git helpers shared by the check scripts.

The original is shared/apei_report.py. Copies live next to the scripts that import it, because a skill
folder has to work on its own. Edit the original, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked and nothing blocking, 1 = at least one HIGH finding (or MEDIUM with --strict),
2 = something that was asked for could not be checked, or nothing was checked at all.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

SEVERITIES = ("HIGH", "MEDIUM", "LOW")
ALLOW = re.compile(r"\bapei-allow:\s*(\S.*)")
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", "target", "__pycache__", ".venv", "venv", ".tox",
             ".next", ".nuxt", ".svelte-kit", ".gradle", "Pods", "DerivedData", ".terraform", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", "coverage", ".idea", ".cache"}


class Report:
    """Collects findings. `checked` counts the things that were really inspected."""

    def __init__(self, tool, unit="file"):
        self.tool, self.unit = tool, unit
        self.checked = 0
        self.findings, self.allowed, self.skipped, self.notes = [], [], [], []
        self.incomplete = False

    def add(self, severity, rule, path, line, message, evidence="", allow_in=None):
        """Adds a finding. `allow_in` is the list of file lines: an `apei-allow: reason` on the line
        or the line above moves the finding to the ALLOWED list."""
        if severity not in SEVERITIES:
            raise ValueError(severity)
        item = {"severity": severity, "rule": rule, "path": str(path).replace(os.sep, "/") if path else "",
                "line": int(line or 0), "message": message, "evidence": one_line(evidence)}
        reason = allow_reason(allow_in, item["line"]) if allow_in else ""
        if reason:
            item["reason"] = reason
            self.allowed.append(item)
        else:
            self.findings.append(item)

    def skip(self, path, reason, incomplete=True):
        """Records something that was not checked. With incomplete=True the run cannot exit 0."""
        self.skipped.append({"path": str(path).replace(os.sep, "/"), "reason": reason})
        self.incomplete = self.incomplete or incomplete

    def note(self, text):
        self.notes.append(text)

    def code(self, strict=False):
        levels = {f["severity"] for f in self.findings}
        if "HIGH" in levels or (strict and "MEDIUM" in levels):
            return 1
        return 2 if self.incomplete or not self.checked else 0

    def count(self, severity):
        return sum(f["severity"] == severity for f in self.findings)

    def finish(self, args=None):
        """Prints the report in the requested format and returns the exit code."""
        strict, fmt = getattr(args, "strict", False), getattr(args, "format", "text")
        code = self.code(strict)
        self.findings.sort(key=lambda f: (SEVERITIES.index(f["severity"]), f["path"], f["line"], f["rule"]))
        write({"json": self.as_json, "sarif": self.as_sarif, "github": self.as_github}.get(fmt, self.as_text)(code))
        return code

    def summary(self, code):
        parts = [f"{self.count(s)} {s.lower()}" for s in SEVERITIES if s != "LOW" or self.count(s)]
        if self.allowed:
            parts.append(f"{len(self.allowed)} allowed")
        text = f"{self.tool}: {', '.join(parts)}; {self.checked} {self.unit}{'' if self.checked == 1 else 's'} checked"
        if self.skipped:
            text += f", {len(self.skipped)} not checked"
        if code == 2:
            text += ". NOT A PASS: " + ("part of the input could not be checked" if self.checked else "nothing was checked")
        return text

    def as_text(self, code):
        out = []
        for f in self.findings:
            out.append(f"{f['severity']:<6} {where(f) + '  ' if f['path'] else ''}[{f['rule']}] {f['message']}")
            if f["evidence"]:
                out.append(f"         {f['evidence']}")
        if self.allowed:
            out.append("ALLOWED (a reviewer should read each reason):")
            out += [f"  {where(f)}  [{f['rule']}] {f['reason']}" for f in self.allowed]
        if self.skipped:
            out.append("NOT CHECKED:")
            out += [f"  {s['path']}: {s['reason']}" for s in self.skipped[:20]]
            if len(self.skipped) > 20:
                out.append(f"  ... and {len(self.skipped) - 20} more (--format json lists all)")
        out += self.notes
        return "\n".join([*out, self.summary(code)])

    def as_json(self, code):
        return json.dumps({"tool": self.tool, "exit_code": code, "checked": self.checked, "unit": self.unit,
                           "findings": self.findings, "allowed": self.allowed, "not_checked": self.skipped,
                           "notes": self.notes}, indent=2, ensure_ascii=False)

    def as_sarif(self, code):
        level = {"HIGH": "error", "MEDIUM": "warning", "LOW": "note"}
        rules = sorted({f["rule"] for f in self.findings})
        results = []
        for f in self.findings:
            result = {"ruleId": f["rule"], "level": level[f["severity"]], "message": {"text": f["message"]}}
            if f["path"]:
                place = {"artifactLocation": {"uri": quote_uri(f["path"])}}
                if f["line"]:
                    place["region"] = {"startLine": f["line"]}
                result["locations"] = [{"physicalLocation": place}]
            results.append(result)
        return json.dumps({
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": f"apei {self.tool}", "rules": [{"id": r} for r in rules]}},
                      "invocations": [{"executionSuccessful": code != 2, "exitCode": code}], "results": results}],
        }, indent=2, ensure_ascii=False)

    def as_github(self, code):
        """Workflow commands that GitHub turns into annotations on the changed lines."""
        level = {"HIGH": "error", "MEDIUM": "warning", "LOW": "notice"}
        out = []
        for f in self.findings:
            place = [f"file={gh_escape(f['path'], True)}"] if f["path"] else []
            if place and f["line"]:
                place.append(f"line={f['line']}")
            place.append(f"title={gh_escape(self.tool + ': ' + f['rule'], True)}")
            out.append(f"::{level[f['severity']]} {','.join(place)}::{gh_escape(f['message'])}")
        out += [f"not checked: {gh_escape(s['path'])}: {gh_escape(s['reason'])}" for s in self.skipped]
        return "\n".join([*out, self.summary(code)])


def add_arguments(parser):
    """The options every check script has."""
    parser.add_argument("--format", choices=("text", "json", "sarif", "github"), default="text", help="output format (default: text)")
    parser.add_argument("--strict", action="store_true", help="exit 1 on MEDIUM findings too")


def write(text):
    """Prints text on any console; a Windows code page must not turn a finding into a crash."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "ascii"
        print(text.encode(encoding, "replace").decode(encoding))


def where(finding):
    return f"{finding['path']}:{finding['line']}" if finding["line"] else finding["path"]


def one_line(text, limit=160):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def allow_reason(lines, number):
    """The reason in an `apei-allow:` comment on the given line or the one above, or an empty string."""
    for index in (number - 1, number - 2):
        if 0 <= index < len(lines):
            match = ALLOW.search(lines[index])
            reason = re.sub(r"\s*(\*/|-->|--%>|#\}|\*\))\s*$", "", match.group(1)).strip() if match else ""
            if len(reason) >= 4:
                return reason
    return ""


def gh_escape(text, is_property=False):
    text = str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if is_property else text


def quote_uri(path):
    from urllib.parse import quote
    return quote(path)


def read_text(path, limit=20_000_000):
    """The text of a file, or None when it is binary, too large, or unreadable."""
    try:
        path = Path(path)
        if path.stat().st_size > limit:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    for mark, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            return data.decode(encoding, "replace")
    return None if b"\0" in data[:8000] else data.decode("utf-8", "replace")


def git(root, *args):
    """Output of a read-only git command, or None when it fails or git is missing."""
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root, capture_output=True, stdin=subprocess.DEVNULL)
    except OSError:
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def walk(root, exclude=None):
    """Every file under root as a relative POSIX path. In a git repository: tracked files plus new
    ones that are not ignored. Otherwise: everything outside the usual build and package folders."""
    root = Path(root)
    listed = git(root, "ls-files", "-z", "-co", "--exclude-standard")
    if listed is not None:
        names = sorted(set(filter(None, listed.split("\0"))))
        names = [n for n in names if (root / n).is_file()]
    else:
        names = []
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            names += [(Path(folder) / f).relative_to(root).as_posix() for f in files]
        names.sort()
    pattern = re.compile(exclude) if exclude else None
    return [n for n in names if not (pattern and pattern.search(n))]


def merge_base(root, base):
    """The commit where the current branch left `base`, or None."""
    found = git(root, "merge-base", base, "HEAD")
    if found is None:
        found = git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    return found.strip() if found and found.strip() else None


def added_lines(root, base=None):
    """{path: {line number: text}} for lines added since the merge base with `base`, or since HEAD.
    Uncommitted and untracked files count as added. None when git cannot answer."""
    start = merge_base(root, base) if base else "HEAD"
    if start is None:
        return None
    diff = git(root, "diff", "--no-color", "--no-ext-diff", "--no-renames", "--relative", "-U0", start, "--", ".")
    if diff is None:
        return None
    result, path, number, left, right = {}, None, 0, 0, 0
    for line in diff.split("\n"):
        if left or right:  # inside a hunk, so a content line can never look like a header
            if line.startswith("+"):
                if path is not None:
                    result.setdefault(path, {})[number] = line[1:].rstrip("\r")
                number, right = number + 1, right - 1
            elif line.startswith("-"):
                left -= 1
            continue
        if line.startswith("+++ "):
            name = line[4:].split("\t")[0].strip('"')
            path = name[2:] if name.startswith("b/") else None
        elif line.startswith("@@"):
            match = re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if match:
                left = int(match.group(1)) if match.group(1) else 1
                number, right = int(match.group(2)), int(match.group(3)) if match.group(3) else 1
    for name in filter(None, (git(root, "ls-files", "-z", "-o", "--exclude-standard") or "").split("\0")):
        text = read_text(Path(root) / name)
        if text is not None:
            result[name] = dict(enumerate(text.splitlines(), 1))
    return result


def show(root, ref, path):
    """The content of a file at a git ref, or None when it does not exist there."""
    return git(root, "show", f"{ref}:./{path}")
