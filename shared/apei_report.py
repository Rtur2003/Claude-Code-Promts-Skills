"""Findings, output formats, exit codes, and git helpers shared by the check scripts.

The original is shared/apei_report.py. Copies live next to the scripts that import it, because a skill
folder has to work on its own. Edit the original, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked and nothing blocking, 1 = at least one HIGH finding (or MEDIUM with --strict),
2 = something that was asked for could not be checked, or nothing was checked at all.
With --base, a change that has nothing for this check gives 0: the comparison worked, and it is empty.

A script ends with `apei_report.run(main)`, so that a crash is exit code 2 and never looks like a finding.
"""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import warnings
from collections import Counter
from pathlib import Path

from apei_mask import flat, mask, no_commands, visible

if sys.version_info < (3, 10):  # an old Python would stop later with exit code 1, which means "finding"
    sys.stderr.write("NOT CHECKED: this script needs Python 3.10 or newer; this is %d.%d\n" % sys.version_info[:2])
    sys.exit(2)

SEVERITIES = ("HIGH", "MEDIUM", "LOW")
ALLOW = re.compile(r"\bapei-allow:\s*(\S.*)")
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", "target", "__pycache__", ".venv", "venv", ".tox",
             ".next", ".nuxt", ".svelte-kit", ".gradle", "Pods", "DerivedData", ".terraform", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", "coverage", ".idea", ".cache"}


# ---------------------------------------------------------------- collecting

class Report:
    """Collects findings. `checked` counts the things that were really inspected."""

    def __init__(self, tool, unit="file"):
        self.tool, self.unit = tool, unit
        self.checked = 0
        self.findings, self.allowed, self.skipped, self.notes = [], [], [], []
        self.baselined = []  # findings that --baseline knows
        self.incomplete = False
        self.unaffected = False  # the comparison with --base worked and held nothing for this check
        self.limit = 0  # text format: findings to print for each rule, 0 = all
        self.settled = False

    def add(self, severity, rule, path, line, message, evidence="", allow_in=None):
        """Adds a finding. `allow_in` is the list of file lines: an `apei-allow: reason` on the line
        or the line above moves the finding to the ALLOWED list."""
        if severity not in SEVERITIES:
            raise ValueError(severity)
        item = {"severity": severity, "rule": rule, "path": mask(str(path).replace(os.sep, "/")) if path else "",
                "line": int(line or 0), "message": mask(message), "evidence": one_line(mask(str(evidence).lstrip()[:4000]))}
        reason = allow_reason(allow_in, item["line"]) if allow_in else ""
        if reason:
            item["reason"] = mask(reason)
            self.allowed.append(item)
        else:
            self.findings.append(item)

    def skip(self, path, reason, incomplete=True):
        """Records something that was not checked. With incomplete=True the run cannot exit 0."""
        self.skipped.append({"path": mask(str(path).replace(os.sep, "/")), "reason": mask(reason), "incomplete": bool(incomplete)})
        self.incomplete = self.incomplete or incomplete

    def note(self, text):
        self.notes.append(text)

    # ---- the options that every script has

    def settle(self, args):
        """Applies --exclude, --base, and the baseline to what was collected. `finish` does it; a script
        that needs `code()` earlier calls this first."""
        if self.settled or args is None:
            return
        self.settled = True
        self.limit = getattr(args, "limit", 0) or 0
        base = getattr(args, "base", None)
        given = getattr(args, "path", None) or getattr(args, "paths", None) or getattr(args, "root", None) or "."
        given = [str(p) for p in (given if isinstance(given, (list, tuple)) else [given])]
        if getattr(args, "exclude", None):
            self.leave_out(re.compile(args.exclude), {str(base), *given})
        folders = {p if os.path.isdir(p) else os.path.dirname(p) or "." for p in given}
        folders = [f for f in sorted(folders) if os.path.isdir(f)]
        if base and self.incomplete:
            self.forgive_old(folders, str(base), {str(base), *given})
        self.use_baseline(getattr(args, "known_findings", None), getattr(args, "write_baseline", None), bool(base))
        if base and not self.checked and not self.incomplete and not self.findings:
            if any(merge_base(f, str(base)) for f in folders):
                self.unaffected = True
                self.notes.insert(0, f"Since {base}, nothing in this change concerns this check.")

    def leave_out(self, pattern, named):
        """Drops what lies in excluded paths. What the user named, such as the base, can still fail."""
        for name in ("findings", "allowed"):
            setattr(self, name, [f for f in getattr(self, name) if not (f["path"] and pattern.search(f["path"]))])
        kept = [s for s in self.skipped if s["path"] in named or not pattern.search(s["path"])]
        if len(kept) < len(self.skipped):
            self.skipped, self.incomplete = kept, any(s.get("incomplete", True) for s in kept)

    def forgive_old(self, folders, base, named):
        """With --base, a file that could not be read and that the change does not touch is listed, but does
        not block. It still does when the change has files of the same type, because those may depend on it."""
        changed = [changed_files(f, base) for f in folders]
        if None in changed:
            return
        changed = set().union(*changed)
        kinds = {os.path.splitext(name)[1].lower() for name in changed}
        tops = [git(f, "rev-parse", "--show-toplevel") for f in folders]
        for item in self.skipped:
            name = re.sub(r":\d+$", "", item["path"])
            if name in named:
                continue
            for folder in [*folders, *(t.strip() for t in tops if t)]:
                path = os.path.realpath(os.path.join(folder, name))
                if os.path.isdir(path):
                    old = not any(c.startswith(os.path.join(path, "")) for c in changed)
                else:
                    old = os.path.isfile(path) and path not in changed and os.path.splitext(name)[1].lower() not in kinds
                if old:
                    item["incomplete"] = False
        self.incomplete = any(s.get("incomplete", True) for s in self.skipped)

    def use_baseline(self, read_from, write_to, only_a_part):
        """Moves known findings to `baselined`. The same finding twice needs two entries."""
        if write_to and only_a_part:
            self.skip(write_to, "a baseline is a record of the whole project, so it was not written; leave out --base")
            write_to = None
        if not read_from and not write_to:
            return
        marks = [fingerprint(f) for f in self.findings]
        known = Counter()
        if read_from:
            try:
                known.update({e["fingerprint"]: e["count"] for e in read_baseline(read_from).get(self.tool, [])})
            except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
                self.skip(read_from, f"the baseline cannot be read ({type(error).__name__}), so every finding counts as new")
        if write_to:
            try:
                write_baseline(write_to, self.tool, self.findings, marks)
            except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
                self.skip(write_to, f"the baseline was not written: {error}")
            else:
                self.note(f"Wrote {len(marks)} finding(s) of {self.tool} to {write_to}. From now on, --baseline {write_to} leaves them out.")
                known = Counter(marks)
        new = []
        for finding, mark in zip(self.findings, marks):
            (self.baselined if known[mark] > 0 else new).append(finding)
            known[mark] -= 1
        self.findings = new
        gone = sum(count for count in known.values() if count > 0)
        if gone and not only_a_part:  # with --base most of the project was not judged
            self.note(f"{gone} finding(s) in the baseline {read_from} are gone. Write it again with --write-baseline, so that they cannot come back unnoticed.")

    # ---- the result

    def code(self, strict=False):
        levels = {f["severity"] for f in self.findings}
        if "HIGH" in levels or (strict and "MEDIUM" in levels):
            return 1
        return 2 if self.incomplete or not (self.checked or self.unaffected) else 0

    def count(self, severity):
        return sum(f["severity"] == severity for f in self.findings)

    def finish(self, args=None):
        """Prints the report in the requested format and returns the exit code."""
        self.settle(args)
        strict, fmt = getattr(args, "strict", False), getattr(args, "format", "text")
        code = self.code(strict)
        self.findings.sort(key=lambda f: (SEVERITIES.index(f["severity"]), f["path"], f["line"], f["rule"]))
        text = {"json": self.as_json, "sarif": self.as_sarif, "github": self.as_github}.get(fmt, self.as_text)(code)
        write(no_commands(text) if fmt == "text" else text)
        return code

    def summary(self, code):
        parts = [f"{self.count(s)} {s.lower()}" for s in SEVERITIES if s != "LOW" or self.count(s)]
        if self.allowed:
            parts.append(f"{len(self.allowed)} allowed")
        if self.baselined:
            parts.append(f"{len(self.baselined)} in the baseline")
        text = f"{self.tool}: {', '.join(parts)}; {self.checked} {self.unit}{'' if self.checked == 1 else 's'} checked"
        if self.skipped:
            text += f", {len(self.skipped)} not checked"
        if code == 2:
            text += ". NOT A PASS: " + ("part of the input could not be checked" if self.checked else "nothing was checked")
        return text

    def as_text(self, code):
        """The summary comes first, because a long output is often cut at the end."""
        out, shown = [self.summary(code)], Counter()
        for f in self.findings:
            shown[f["severity"], f["rule"]] += 1
            if self.limit and shown[f["severity"], f["rule"]] > self.limit:
                continue
            out.append(f"{f['severity']:<6} {where(f) + '  ' if f['path'] else ''}[{f['rule']}] {f['message']}")
            if f["evidence"]:
                out.append(f"         {f['evidence']}")
        if self.limit:
            out += [f"{severity:<6} ... and {count - self.limit} more [{rule}]; --limit 0 lists them all" for (severity, rule), count in shown.items() if count > self.limit]
        if self.allowed:
            out.append("ALLOWED (a reviewer should read each reason):")
            out += [f"  {where(f)}  [{f['rule']}] {f['reason']}" for f in self.allowed]
        if self.skipped:
            most = 20 if self.limit else len(self.skipped)
            out.append("NOT CHECKED:")
            out += [f"  {flat(s['path'])}: {s['reason']}" for s in self.skipped[:most]]
            if len(self.skipped) > most:
                out.append(f"  ... and {len(self.skipped) - most} more; --limit 0 lists them all")
        return visible("\n".join(out + [mask(n) for n in self.notes]))

    def as_json(self, code):
        return json_text({"tool": self.tool, "exit_code": code, "checked": self.checked, "unit": self.unit,
                          "findings": self.findings, "allowed": self.allowed, "baselined": self.baselined, "not_checked": self.skipped,
                          "notes": [mask(n) for n in self.notes]})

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
        return json_text({
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": f"apei {self.tool}", "rules": [{"id": r} for r in rules]}},
                      "invocations": [{"executionSuccessful": code != 2, "exitCode": code}], "results": results}],
        })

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
        plain = [f"not checked: {gh_escape(s['path'])}: {gh_escape(s['reason'])}" for s in self.skipped] + [self.summary(code)]
        return visible("\n".join([*out, *map(no_commands, plain)]))


# ---------------------------------------------------------------- options, start, and output

def add_arguments(parser, files=True):
    """The options every check script has. Where a script has its own option of the same name, that one wins.
    `files=False` is for a calculator, whose findings are not about places in files."""
    parser.allow_abbrev = False  # `--base` must not mean --baseline in a script without --base
    for group in (parser, *parser._action_groups, *parser._mutually_exclusive_groups):
        group.conflict_handler = "resolve"  # for an option that the script adds later
    taken = {option for action in parser._actions for option in action.option_strings}

    def option(name, **settings):
        if name not in taken:
            parser.add_argument(name, **settings)
    option("--format", choices=("text", "json", "sarif", "github"), default="text", help="output format (default: text)")
    option("--strict", action="store_true", help="exit 1 on MEDIUM findings too")
    if not files:
        return
    known = "--known-findings" if "--baseline" in taken else "--baseline"
    option("--exclude", metavar="REGEX", type=expression, help="ignore paths that match, such as test fixtures")
    option(known, metavar="FILE", dest="known_findings", help="leave out the findings recorded in FILE, so that only new ones count")
    option("--write-baseline", metavar="FILE", help=f"record the findings of today in FILE, for {known}")
    option("--limit", metavar="N", type=int, default=10, help="text format: findings to print for each rule (default: 10; 0 = all)")


def expression(text):
    """An argparse type: a regular expression that compiles, still as text."""
    try:
        re.compile(text)
    except (re.error, RecursionError, OverflowError) as error:
        raise argparse.ArgumentTypeError(f"not a valid regular expression: {error}")
    return text


def run(main):
    """Starts a script: UTF-8 on every console, and exit code 2 for an error that nobody expected.
    An uncaught exception would end with 1, and here that means "finding"."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    warnings.simplefilter("ignore")  # an old escape such as "\." in the inspected code is not our news
    try:
        code = main()
    except KeyboardInterrupt:
        sys.stderr.write("NOT CHECKED: stopped\n")
        code = 130
    except SystemExit as stop:
        if not isinstance(stop.code, str):  # argparse gives 2, --help gives 0
            raise
        sys.stderr.write(f"{visible(mask(stop.code))}\n")
        code = 2
    except BrokenPipeError:  # `script | head`: the reader has what it wanted, but no result was reached
        silence()
        code = 2
    except Exception as error:
        sys.stderr.write(f"{Path(sys.argv[0]).name}: NOT CHECKED. {crash(error)}\n")
        code = 2
    try:
        if sys.stdout:
            sys.stdout.flush()
    except BrokenPipeError:
        silence()
    sys.exit(2 if code is None else code)


def crash(error):
    """One line about an unexpected error, with the place in the script."""
    trace, place = error.__traceback__, ""
    while trace:
        place, trace = f"{Path(trace.tb_frame.f_code.co_filename).name}:{trace.tb_lineno}", trace.tb_next
    text = visible(mask(one_line(error, 200)))
    return f"The script stopped at {place} with {type(error).__name__}{': ' + text if text else ''}. This is a fault of the script or an input it cannot handle; it says nothing about the project."


def write(text):
    """Prints text on any console; a Windows code page must not turn a finding into a crash."""
    text = visible(str(text).replace("\r\n", "\n"))
    try:
        try:
            print(text, flush=True)
        except UnicodeEncodeError:
            encoding = sys.stdout.encoding or "ascii"
            print(text.encode(encoding, "replace").decode(encoding), flush=True)
    except BrokenPipeError:
        silence()  # the exit code still counts


def say(text):
    """`write` for text that a script puts together itself: without credentials and workflow commands."""
    write(no_commands(visible(mask(str(text).replace("\r\n", "\n")))))


def silence():
    """After a broken pipe: the interpreter must not complain again when it flushes at the end."""
    try:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- helpers for text

def json_text(data):
    return visible(json.dumps(data, indent=2, ensure_ascii=False))


def where(finding):
    return f"{flat(finding['path'])}:{finding['line']}" if finding["line"] else flat(finding["path"])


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
    return quote(path, errors="surrogateescape")


# ---------------------------------------------------------------- baseline

def fingerprint(finding):
    """The same for a finding whose lines moved: neither its line nor a line named in the message counts."""
    message = re.sub(r"(\b(?:lines?|rows?|cells?) |:)\d+(?:(?:, | and |-| to )\d+)*", r"\1#", finding["message"])
    parts = finding["severity"], finding["rule"], finding["path"], message, finding["evidence"]
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogatepass")).hexdigest()[:24]


def read_baseline(path):
    """{tool: entries}. One file can hold the findings of several checks."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("apei-baseline") != 1 or not isinstance(data.get("checks"), dict):
        raise ValueError("this file is not a baseline")
    return data["checks"]


def write_baseline(path, tool, findings, marks):
    """Replaces the entries of one check. A file that is something else is left alone."""
    checks = read_baseline(path) if os.path.lexists(path) else {}
    entries = {}
    for finding, mark in zip(findings, marks):
        entry = entries.setdefault(mark, {"fingerprint": mark, "count": 0, **{k: finding[k] for k in ("severity", "rule", "path", "message")}})
        entry["count"] += 1
    checks[tool] = sorted(entries.values(), key=lambda e: (e["path"], e["rule"], e["message"], e["fingerprint"]))
    text = json_text({"apei-baseline": 1, "checks": dict(sorted(checks.items()))})
    Path(path).write_text(text + "\n", encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- files and git

def read_text(path, limit=20_000_000):
    """The text of a file, or None when it is binary, too large, unreadable, or no regular file. A pipe
    in a project folder would block forever; one that the shell opened, as in <(git diff), is read."""
    try:
        path = Path(path)
        status = path.stat()
        if status.st_size > limit or not stat.S_ISREG(status.st_mode) and not str(path).startswith(("/dev/fd/", "/dev/stdin", "/proc/self/fd/")):
            return None
        with open(path, "rb") as file:
            data = file.read(limit + 1)
    except (OSError, ValueError):
        return None
    return decode(data) if len(data) <= limit else None


def decode(data):
    """The text of these bytes, or None when they are no text. On Windows git writes CRLF by
    default; it becomes a plain line end here, so that a rule means the same on every system."""
    for start, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(start):
            return data.decode(encoding, "replace").replace("\r\n", "\n")
    return None if b"\0" in data[:8000] else data.decode("utf-8", "replace").replace("\r\n", "\n")


def git(root, *args):
    """Output of a read-only git command, or None when it fails or git is missing. In output that holds
    file names (-z and diff) a byte that is no UTF-8 survives, so that the file can still be opened."""
    output = run_git(root, *args)
    return None if output is None else output.decode("utf-8", "surrogateescape" if "-z" in args or args[0] == "diff" else "replace")


def run_git(root, *args):
    """The same as bytes. A repository can name a program in core.fsmonitor; it is not started."""
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false", *args], cwd=root, capture_output=True, stdin=subprocess.DEVNULL)
    except (OSError, ValueError):
        return None
    return done.stdout if done.returncode == 0 else None


def walk(root, exclude=None):
    """Every file under root as a relative POSIX path. In a git repository: tracked files plus new
    ones that are not ignored. Otherwise: everything outside the usual build and package folders.
    Left out are pipes, dangling links, and links to files outside the project."""
    root = Path(root)
    listed = git(root, "ls-files", "-z", "-co", "--exclude-standard")
    if listed is not None:
        names = sorted(set(filter(None, listed.split("\0"))))
    else:
        names = []
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            names += [(Path(folder) / f).relative_to(root).as_posix() for f in files]
        names.sort()
    pattern = re.compile(exclude) if exclude else None
    home = None
    result = []
    for name in names:
        if pattern and pattern.search(name):
            continue
        path = os.path.join(root, name)
        try:
            mode = os.lstat(path).st_mode
            if stat.S_ISLNK(mode):
                home = home or os.path.realpath((git(root, "rev-parse", "--show-toplevel") or "").strip() or root)
                target = os.path.realpath(path)
                mode = os.stat(target).st_mode if target.startswith(os.path.join(home, "")) else 0
        except (OSError, ValueError):
            continue
        if stat.S_ISREG(mode):
            result.append(name)
    return result


def merge_base(root, base):
    """The commit where the current branch left `base`, or None."""
    found = git(root, "merge-base", base, "HEAD")
    if found is None:
        found = git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    return found.strip() if found and found.strip() else None


def changed_files(root, base):
    """The full paths of all files that differ from the merge base, deleted and untracked ones too, or None."""
    top, start = git(root, "rev-parse", "--show-toplevel"), merge_base(root, base)
    listed = top and start and git(root, "diff", "--name-only", "--no-renames", "--no-relative", "-z", start, "--")
    if listed is None or not start:
        return None
    top = os.path.realpath(top.strip())
    names = listed.split("\0") + (git(top, "ls-files", "-z", "-o", "--exclude-standard") or "").split("\0")
    return {os.path.join(top, *name.split("/")) for name in names if name}


# Every setting that changes the form of a diff is named, because it can come from the user's configuration.
DIFF = ("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--find-renames", "--relative", "--src-prefix=a/", "--dst-prefix=b/",
        "--submodule=short", "--inter-hunk-context=0", "-U0")


def added_lines(root, base=None):
    """{path: {line number: text}} for lines added since the merge base with `base`, or since HEAD.
    Uncommitted and untracked files count as added; a renamed file only with its new lines.
    None when git cannot answer."""
    start = merge_base(root, base) if base else "HEAD"
    if start is None:
        return None
    diff = git(root, *DIFF, start, "--", ".")
    if diff is None:
        return None
    result = read_diff(root, diff)
    if re.search(r"(?m)^Binary files ", diff):
        result.update(hidden_lines(root, start))
    for name in filter(None, (git(root, "ls-files", "-z", "-o", "--exclude-standard") or "").split("\0")):
        text = None if (Path(root) / name).is_symlink() else read_text(Path(root) / name)
        if text is not None:
            result[name] = dict(enumerate(text.splitlines(), 1))
    return result


def read_diff(root, diff):
    """The added lines of a diff that was made with DIFF."""
    result, path, old, number, left, right = {}, None, "", 0, 0, 0
    for line in diff.split("\n"):
        if left or right:  # inside a hunk, so a content line can never look like a header
            if line.startswith("+"):
                if path is not None:
                    result.setdefault(path, {})[number] = line[1:].rstrip("\r").encode("utf-8", "surrogateescape").decode("utf-8", "replace")
                number, right = number + 1, right - 1
            elif line.startswith("-"):
                left -= 1
            continue
        if line.startswith("+++ "):
            name = git_name(line[4:])
            path = name[2:] if name.startswith("b/") else None
        elif line.startswith("rename from "):
            old = git_name(line[12:])
        elif line.startswith("rename to "):
            name = git_name(line[10:])
            if new_role(old, name):
                result[name] = dict(enumerate((read_text(Path(root) / name) or "").splitlines(), 1))
        elif line.startswith("@@"):
            match = re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if match:
                left = int(match.group(1)) if match.group(1) else 1
                number, right = int(match.group(2)), int(match.group(3)) if match.group(3) else 1
    return result


def hidden_lines(root, start):
    """Added lines of files that git calls binary although they are text: a line in .gitattributes
    (`*.py -diff`) or UTF-16 is enough for that, and the change must not vanish."""
    listed = git(root, "diff", "--numstat", "-z", "--no-ext-diff", "--no-textconv", "--no-renames", "--relative", start, "--", ".") or ""
    names = [entry[4:] for entry in listed.split("\0") if entry.startswith("-\t-\t")]
    texts = {name: read_text(Path(root) / name) for name in names}
    readable = [name for name in names if texts[name] is not None]
    result = {}
    kinds = {Path(name).suffix for name in readable}
    wanted = [n for n in names if texts[n] is not None or Path(n).suffix in kinds]  # with the old names of renamed files
    for at in range(0, len(wanted), 200):
        diff = run_git(root, "--literal-pathspecs", *DIFF, "--text", start, "--", *wanted[at:at + 200]) or b""
        result.update(read_diff(root, diff.decode("utf-8", "surrogateescape")))
    for name in readable:
        if any("\0" in line for line in result.get(name, {}).values()):  # UTF-16: compare the text, not the bytes
            before = set((decode(run_git(root, "show", f"{start}:./{name}") or b"") or "").splitlines())
            result[name] = {number: line for number, line in enumerate(texts[name].splitlines(), 1) if line not in before}
    return result


def git_name(text):
    """A file name as git prints it: C-style quotes around unusual names, a tab after one with spaces."""
    if not text.startswith('"'):
        return text.split("\t")[0]
    escapes = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    text = text[1:text.rindex('"')].encode("utf-8", "surrogateescape").decode("latin-1")
    text = re.sub(r"\\([0-7]{3}|.)", lambda m: chr(int(m[1], 8) if len(m[1]) == 3 else escapes.get(m[1], ord(m[1]))), text)
    return text.encode("latin-1").decode("utf-8", "surrogateescape")


ASLEEP = {"", ".txt", ".md", ".bak", ".old", ".orig", ".disabled", ".off", ".example", ".sample", ".template", ".tmpl", ".dist"}


def new_role(old, new):
    """True for a rename that brings old content to life: job.txt to job.yml, or a file moved to where GitHub
    runs it. Then every line counts as added."""
    old_kind, new_kind = Path(old).suffix.lower(), Path(new).suffix.lower()
    return old_kind in ASLEEP and new_kind not in ASLEEP or ".github/" in new and ".github/" not in old


def show(root, ref, path):
    """The content of a file at a git ref, or None when it does not exist there."""
    return git(root, "show", f"{ref}:./{path}")
