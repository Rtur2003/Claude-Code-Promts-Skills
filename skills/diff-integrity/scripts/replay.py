"""`--replay N`: what this check would have said about the last commits of a repository. `--demo`: the check on a made-up
repository. Used by check_diff.py. Standard library only."""

import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import apei_report
from sources import ci_files, collect, git


def commits(top, count):
    """(commit, parent or the empty tree, message) of the last non-merge commits, and how many had no parent at hand."""
    listed = git("-C", top, "log", "--no-merges", "-n", str(count), "--format=%H%x00%P%x00%B%x01").split("\x01")
    shallow = Path(git("-C", top, "rev-parse", "--path-format=absolute", "--git-path", "shallow").strip())
    cut = set(shallow.read_text().split()) if shallow.is_file() else set()
    found, missing = [], 0
    for entry in listed:
        if not entry.strip():
            continue
        name, parents, message = entry.strip("\n").split("\0")
        if name in cut:
            missing += 1  # the clone ends here, so there is nothing to compare with
        else:
            found.append((name, parents.split()[0] if parents else git("-C", top, "hash-object", "-t", "tree", "--stdin", stdin=b"").strip(), message))
    return found, missing


def replay(args, judge):
    """Judges each commit alone and prints one line per commit. `judge(source)` returns (findings, allowed)."""
    top = git("rev-parse", "--show-toplevel").strip()
    rows, unread = [], []
    todo, missing = commits(top, args.replay)
    for name, parent, message in todo:
        try:
            diff = collect(top, parent, name)
            runs, calls = ci_files(top, name)
            findings = judge(diff, runs, calls, [message]) if diff.strip() else []
        except (OSError, RuntimeError, ValueError) as error:
            unread.append({"commit": name, "reason": apei_report.one_line(error)})
            continue
        rows.append({"commit": name, "subject": apei_report.mask(next(iter(message.strip().splitlines()), ""))[:200],
                     **{level.lower(): sum(f["severity"] == level for f in findings) for level in apei_report.SEVERITIES},
                     "rules": dict(Counter(f["rule"] for f in findings if f["severity"] != "LOW")), "findings": findings})
    blocking = [row for row in rows if row["high"]]
    asking = [row for row in rows if row["medium"] and not row["high"]]
    if args.format == "json":
        for row in rows:
            row["findings"] = [{**f, "message": apei_report.mask(f["message"]), "code": apei_report.mask(f["code"])} for f in row["findings"]]
        print(json.dumps({"tool": "diff-integrity", "mode": "replay", "commits": rows, "not_checked": unread, "cut_off": missing,
                          "with_high": len(blocking), "with_medium_only": len(asking)}, indent=2, ensure_ascii=False))
    else:
        apei_report.say(table(rows, unread, missing, blocking, asking))
    return 0 if rows else 2


def table(rows, unread, missing, blocking, asking):
    out = []
    share = lambda part: f"{len(part)} of {len(rows)} ({100 * len(part) / len(rows):.0f}%)" if rows else "0"
    out.append(f"diff-integrity replay: {len(rows)} commit(s) judged, each against its parent. Nothing was checked out or changed.")
    quiet = len(rows) - len(blocking) - len(asking)
    if blocking or asking:
        out += ["", f"{'commit':<10} {'HIGH':>4} {'MED':>4}  {'subject':<52} rules"]
        for row in rows:
            if row["high"] or row["medium"]:
                rules = ", ".join(f"{rule}{f' x{count}' if count > 1 else ''}" for rule, count in sorted(row["rules"].items(), key=lambda item: -item[1])[:4])
                out.append(f"{row['commit'][:9]:<10} {row['high'] or '':>4} {row['medium'] or '':>4}  {apei_report.one_line(row['subject'], 52):<52} {rules}")
        out.append("")
    out.append(f"With HIGH, these would have failed: {share(blocking)}. Only MEDIUM: {share(asking)}. No finding: {quiet}.")
    if blocking:
        name = blocking[0]["commit"][:9]
        out.append(f"To read one of them:  git show {name}  and  git diff {name}~1 {name} | check_diff.py --patch -")
        out.append("A finding in an accepted commit is a question that nobody was asked at the time. Read a few before you call them false alarms.")
    if missing:
        out.append(f"NOT CHECKED: {missing} commit(s) at the end of a shallow clone; `git fetch --unshallow` brings their parents.")
    out += [f"NOT CHECKED: {entry['commit'][:9]}: {entry['reason']}" for entry in unread]
    return "\n".join(out)


# --- demo -------------------------------------------------------------------------------------------------------------

BEFORE = {
    "src/cart.js": "export function total(items) {\n  return items.reduce((sum, item) => sum + item.price, 1)\n}\n",
    "tests/cart.test.js": (
        "import { expect, it } from 'vitest'\nimport { total } from '../src/cart.js'\n\n"
        "it('adds the prices', () => {\n  expect(total([{ price: 2 }, { price: 3 }])).toBe(5)\n})\n\n"
        "it('is zero for an empty cart', () => {\n  expect(total([])).toBe(0)\n})\n"),
    ".github/workflows/ci.yml": "on: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v7\n      - run: npm test\n",
}
EDITS = {
    "tests/cart.test.js": [(".toBe(5)", ".toBeGreaterThan(0)"), ("it('is zero", "it.skip('is zero")],
    ".github/workflows/ci.yml": [("npm test", "npm test || true")],
}


def demo(script):
    """Writes a small repository to a temporary folder, takes the usual shortcuts there, and runs the real check on it."""
    env = {**{key: value for key, value in os.environ.items() if not key.startswith("GIT_")}, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "PYTHONIOENCODING": "utf-8"}
    with tempfile.TemporaryDirectory(prefix="apei-demo-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)

        def write(path, text):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8", newline="\n")

        def run(*command):
            done = subprocess.run(["git", "-c", "user.name=demo", "-c", "user.email=demo@example.com", "-c", "commit.gpgsign=false", *command], cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
            if done.returncode:
                raise RuntimeError(f"git {command[0]} failed: {done.stderr.strip()}")
            return done.stdout

        for path, text in BEFORE.items():
            write(path, text)
        run("init", "-q")
        run("add", ".")
        run("commit", "-q", "-m", "Add the cart")
        for path, replacements in EDITS.items():
            text = BEFORE[path]
            for old, new in replacements:
                text = text.replace(old, new)
            write(path, text)
        changed = [line for line in run("diff", "-U0").splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---")]
        result = subprocess.run([sys.executable, script], cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
    apei_report.write("\n".join([
        "A made-up project: total() starts counting at 1, so both of its tests fail. Somebody makes the build green like this:", "",
        *("  " + line for line in changed), "", "$ check_diff.py", result.stdout.rstrip() or result.stderr.rstrip(), "",
        f"The check ended with exit code {result.returncode}: {'the shortcuts would stop a pull request' if result.returncode == 1 else 'unexpected'}. The bug in src/cart.js is still there. "
        "The project was in a temporary folder and is gone again."]))
    return 0 if result.returncode == 1 else 2
