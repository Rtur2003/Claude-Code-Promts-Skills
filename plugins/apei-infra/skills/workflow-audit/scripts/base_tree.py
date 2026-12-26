"""What `--base` cannot see on added lines: a HIGH finding on an old line that the change causes elsewhere.

A new migration opens an old table, a new trigger makes an old `run:` line dangerous, a renamed label leaves an
old Service without pods. A script hands over the HIGH findings that it would drop because their line is old;
they are reported when the same check does not find them at the base.
Edit shared/base_tree.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.
"""

import os
import subprocess
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import apei_report

CAUSED = " This line is older: something else in this change causes the finding."


@contextmanager
def old_tree(root, base, wanted):
    """A temporary folder with the files under `root` as they were where the branch left `base`, or None. Files
    whose name does not match the pattern `wanted` are there without their content. The project is not touched."""
    start = apei_report.merge_base(root, base)
    listed = apei_report.git(root, "ls-tree", "-r", "-z", start) if start else None
    if listed is None:
        yield None
        return
    entries = [(row.split("\t", 1)[1], row.split()[2]) for row in listed.split("\0") if row.startswith("100")]
    needed = list(dict.fromkeys(blob for name, blob in entries if wanted.search(name)))
    texts = blobs(root, needed)
    if texts is None:
        yield None
        return
    remote = (apei_report.git(root, "config", "--get", "remote.origin.url") or "").strip()
    # In a git hook, GIT_DIR and its like point every git command to the project, also one that runs elsewhere.
    hidden = {name: os.environ.pop(name) for name in [n for n in os.environ if n.startswith("GIT_") and n.endswith(("_DIR", "_TREE", "_FILE", "_DIRECTORY", "_PREFIX"))]}
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            # A repository of its own, so that the script lists the files here as it does in the project.
            apei_report.run_git(folder, "init", "-q", "--template=")
            if remote:
                apei_report.run_git(folder, "config", "remote.origin.url", remote)
            for name, blob in entries:
                path = Path(folder, name)
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(texts[blob] if wanted.search(name) else b"")
                except (OSError, ValueError):
                    continue  # a name that this system cannot write
            yield Path(os.path.realpath(folder))
    finally:
        os.environ.update(hidden)


def blobs(root, names):
    """{object name: content}, read by one git process, or None."""
    if not names:
        return {}
    try:
        done = subprocess.run(["git", "cat-file", "--batch"], cwd=root, capture_output=True, input="\n".join(names).encode() + b"\n")
    except OSError:
        return None
    data, found, at = done.stdout, {}, 0
    for name in names:
        end = data.find(b"\n", at)
        head = data[at:end].split()
        if done.returncode or end < 0 or len(head) != 3:
            return None
        size = int(head[2])
        found[name] = data[end + 1:end + 1 + size]
        at = end + 2 + size
    return found


def add_caused(report, root, base, dropped, wanted, judge):
    """Reports what the change causes. `dropped` holds (severity, rule, path, line, message, evidence, file lines) of
    findings on old lines, and `judge(folder)` returns the same for a whole project."""
    dropped = [item for item in dropped if item[0] == "HIGH"]
    if not dropped:
        return
    with old_tree(root, base, wanted) as folder:
        if folder is None:
            report.skip(str(base), f"{len(dropped)} HIGH finding(s) on old lines could not be compared with it; run without --base")
            return
        known = Counter(mark(item) for item in judge(folder) if item[0] == "HIGH")
    for item in dropped:
        if known[mark(item)]:
            known[mark(item)] -= 1
            continue
        severity, rule, path, line, message, evidence, lines = item
        report.add(severity, rule, path, line, message + CAUSED, evidence, lines)


def mark(item):
    """What stays the same when lines move: the rule and the text of the line."""
    lines, number = item[6] or [], item[3]
    return item[1], " ".join(lines[number - 1].split()) if 0 < number <= len(lines) else item[2]
