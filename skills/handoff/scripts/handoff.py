#!/usr/bin/env python3
"""Starts a handoff note with facts from git, and later checks whether they still hold.

    handoff.py --new handoff.md      write the note's skeleton, with the state of the repository
    handoff.py --check handoff.md    compare the note with the repository as it is now

--new also lists the note in .git/info/exclude, so that it is not committed by accident.
Exit code: 0 = done / nothing changed, 1 = the repository or the note needs attention, 2 = could not check.
Standard library only.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
import apei_report  # noqa: E402

STATE = re.compile(r"<!-- handoff-state (\{.*\}) -->")
PATH = re.compile(r"`((?:[\w.-]+/)+[\w.-]+\.[A-Za-z]\w*)(?::\d+)?`")

SECTIONS = """## Goal

<what the user wants, in their words, and how they will know it is done>

## Done

- <what works now, with the command that shows it and its exit code>

## Not done

- <what is left, including anything started and broken>

## Decided

- <choices the user made, and choices you made without asking, marked as such>

## Ruled out

- <what was tried and failed, and why, so that nobody tries it again>

## Next step

<one concrete action: the file to open or the command to run>
"""


PLACEHOLDERS = {line for line in SECTIONS.splitlines() if line.endswith(">")}


class CannotCheck(Exception):
    pass


def git(root, *args, check=True):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if check and result.returncode != 0:
        raise CannotCheck(result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return result.stdout.decode("utf-8", "replace").strip("\n")


def names(root, *args):
    result = subprocess.run(["git", *args, "-z"], cwd=root, capture_output=True)
    if result.returncode != 0:
        raise CannotCheck(result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return [os.fsdecode(name) for name in result.stdout.split(b"\0") if name]


def digest(path):
    """A short hash of a file, link, or nested repository. Line endings do not count as a change."""
    if os.path.islink(path):
        data = os.fsencode(os.readlink(path))
    elif os.path.isdir(path):
        parts = (["rev-parse", "HEAD"], ["diff", "HEAD"], ["status", "--porcelain"])
        data = b"".join(subprocess.run(["git", *part], cwd=path, capture_output=True).stdout for part in parts)
    elif not os.path.lexists(path):
        return "deleted"
    else:
        with open(path, "rb") as handle:
            data = handle.read()
        if b"\0" not in data:
            data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:12]


def relative(root, path):
    """The path inside the repository with forward slashes, or None if it is elsewhere."""
    try:
        name = os.path.relpath(os.path.realpath(path), os.path.realpath(root)).replace(os.sep, "/")
    except ValueError:  # another drive on Windows
        return None
    return None if name.startswith("../") else name


def state(root, note):
    """Branch, commit, and a short hash of every uncommitted file except the note."""
    head = git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False)
    paths = names(root, "diff", "--no-renames", "--name-only", "HEAD") if head else names(root, "ls-files")
    paths += names(root, "ls-files", "--others", "--exclude-standard")
    files = {}
    for path in sorted(set(paths) - {relative(root, note)}):
        try:
            files[path] = digest(os.path.join(root, path))
        except OSError:
            files[path] = "unreadable"
    return {"branch": git(root, "branch", "--show-current") or "detached", "head": head, "files": files}


def exclude(root, note):
    path = relative(root, note)
    if path is None:
        return
    if subprocess.run(["git", "check-ignore", "-q", path], cwd=root, capture_output=True).returncode == 0:
        return
    target = os.path.join(root, git(root, "rev-parse", "--git-path", "info/exclude"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "a", encoding="utf-8", newline="\n") as handle:
        handle.write("\n/" + re.sub(r"([\\*?\[ ])", r"\\\1", path) + "\n")


def new(root, note):
    if os.path.exists(note):
        raise CannotCheck(f"{note} already exists; read it, then delete it or choose another name")
    now = state(root, note)
    written = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    commit = git(root, "log", "-1", "--format=%h %s") if now["head"] else "no commits yet"
    record = json.dumps(now, sort_keys=True).replace("-", "\\u002d")  # "--" would end the HTML comment
    lines = ["# Handoff", "", f"Written {written}. Everything here was true then; check it before acting on it.", ""]
    lines += [f"<!-- handoff-state {record} -->", "", "## Repository", ""]
    lines += [f"- Branch: `{now['branch']}`", f"- Last commit: `{commit.replace('`', chr(39))}`"]
    lines += [f"- Uncommitted files: {len(now['files']) or 'none'}"]
    lines += [f"  - `{path}`{f' ({mark})' if mark in ('deleted', 'unreadable') else ''}" for path, mark in list(now["files"].items())[:40]]
    if len(now["files"]) > 40:
        lines.append(f"  - and {len(now['files']) - 40} more")
    with open(note, "w", encoding="utf-8", errors="replace", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n\n" + SECTIONS)
    exclude(root, note)
    apei_report.say(f"wrote {note}; replace every <...> with what the next session needs")
    return 0


def check(root, note):
    try:
        with open(note, encoding="utf-8") as handle:
            text = handle.read()
    except UnicodeDecodeError:
        raise CannotCheck(f"{note} is not UTF-8 text")
    except OSError as error:
        raise CannotCheck(str(error))
    match = STATE.search(text)
    if not match:
        raise CannotCheck(f"{note} has no state recorded by handoff.py")
    try:
        then = json.loads(match.group(1))
        old_files = dict(then["files"])
        old_head, old_branch = then["head"], then["branch"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise CannotCheck(f"the state recorded in {note} is damaged")
    now, problems = state(root, note), []

    if now["branch"] != old_branch:
        problems.append(f"the branch is now {now['branch']}, it was {old_branch}")
    if now["head"] != old_head:
        known = re.fullmatch(r"[0-9a-f]{40,64}", old_head or "") and not subprocess.run(
            ["git", "merge-base", "--is-ancestor", old_head, "HEAD"], cwd=root, capture_output=True).returncode
        if known:
            log = git(root, "log", "--format=%h %s", f"{old_head}..HEAD").splitlines()
            problems.append(f"{len(log)} new commit(s): " + "; ".join(log[:5]) + ("; ..." if len(log) > 5 else ""))
        elif not old_head:
            problems.append("the repository had no commits yet, and has now")
        elif git(root, "rev-parse", "--is-shallow-repository", check=False) == "true":
            problems.append("the commit it was written on is not in this shallow clone; run git fetch --unshallow to see what came after it")
        else:
            problems.append("the commit it was written on is not part of the current branch")
    for path in sorted(set(old_files) | set(now["files"])):
        before, after = old_files.get(path), now["files"].get(path)
        if before != after:
            change = "has new uncommitted changes" if before is None else "is no longer uncommitted" if after is None else "changed since"
            problems.append(f"{path} {change}")
    blanks = sum(line.strip() in PLACEHOLDERS for line in text.splitlines())
    if blanks:
        problems.append(f"{blanks} section(s) were never filled in")

    for problem in problems[:30]:
        apei_report.say(f"- {problem}")
    if len(problems) > 30:
        apei_report.say(f"- and {len(problems) - 30} more")
    for path in sorted(set(PATH.findall(text)) - set(old_files))[:10]:
        if not path.startswith(".") and not os.path.exists(os.path.join(root, path)):
            apei_report.say(f"  for information: `{path}` is mentioned but does not exist (a planned file, or one that is gone)")
    apei_report.say("the note no longer matches; check the points above before acting on it" if problems else "the repository is as the note describes")
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser(description="Write or check a handoff note for the next session.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--new", metavar="FILE")
    action.add_argument("--check", metavar="FILE")
    args = parser.parse_args()
    try:
        root = git(".", "rev-parse", "--show-toplevel")
        return new(root, os.path.abspath(args.new)) if args.new else check(root, os.path.abspath(args.check))
    except (CannotCheck, OSError, ValueError) as reason:
        print(f"error: {reason}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    apei_report.run(main)
