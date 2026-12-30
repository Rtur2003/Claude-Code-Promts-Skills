"""The Stop hook behind integrity-gate.sh: python integrity_gate.py observe|on < event.json

Judges the uncommitted change, plus the commits of this session where that is certain: git prints
"[branch 1a2b3c4] subject" for each commit, so a commit counts when the session's transcript holds
that line and every commit after it does too. A branch switch, a pull, or a commit made elsewhere
ends the walk.

It prints one JSON object or nothing. No problem keeps Claude from finishing. When the time ran out,
the user is told once, because silence would read as "nothing found".
"""

import hashlib
import importlib.util
import json
import os
import py_compile
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

# For everything together; the hook itself is stopped after 15. The tests allow more on a slow machine.
SECONDS = float(os.environ.get("INTEGRITY_GATE_SECONDS") or 8)
START = time.monotonic()
SHOWN = 6
COMMITTED = re.compile(rb"\[[^\[\]\n\"\\]{1,200} ([0-9a-f]{7,40})\] ")
CHECK = Path(__file__).resolve().parents[3] / "skills" / "diff-integrity" / "scripts" / "check_diff.py"
# The project's own git configuration must not start a program just because Claude finished.
ENV = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1",
       "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": "false"}


def left():
    return max(0.1, SECONDS - (time.monotonic() - START))


def run(command, folder=None):
    """(exit code, output). Raises TimeoutExpired in time, also when a program that git started, such as a filter,
    keeps the pipe open: subprocess.run would wait for that one on Windows."""
    process = subprocess.Popen(command, cwd=folder, env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")
    try:
        out, _ = process.communicate(timeout=left())
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        raise
    return process.returncode, out


def git(top, *args):
    code, out = run(["git", "-C", top, *args])
    if code:
        raise OSError("git failed")
    return out


def session_base(top, transcript):
    """The commit before the first one that this session made, or HEAD."""
    try:
        with open(os.path.expanduser(transcript), "rb") as handle:
            handle.seek(max(0, handle.seek(0, os.SEEK_END) - 8_000_000))
            made = {match.decode() for match in COMMITTED.findall(handle.read())}
    except (OSError, ValueError):
        made = set()
    base = "HEAD"
    if made:
        for line in git(top, "rev-list", "--parents", "--max-count=50", "HEAD").decode().splitlines():
            commit, *parents = line.split()
            if len(parents) != 1 or not any(commit.startswith(short) for short in made):
                break
            base = parents[0]
    return base


def state_of(top, head, base, status):
    """Changes whenever the judged change does, so that the same state is not judged twice."""
    digest = hashlib.sha256(f"{head} {base} ".encode() + status)
    for entry in status.split(b"\0")[:3000]:
        try:
            info = os.stat(os.path.join(os.fsencode(top), entry[3:]))
            digest.update(b"%d %d " % (info.st_mtime_ns, info.st_size))
        except (OSError, ValueError):
            continue
    return digest.hexdigest()


def compiled(cache):
    """Keeps the compiled modules of the check in the plugin's data folder, because the check itself
    writes none. That takes about half of its time away. Without them it is only slower."""
    folder = os.path.abspath(cache)
    if os.name == "nt" and folder[1:2] == ":":
        folder = "\\\\?\\" + folder         # Python puts the whole path of the source below it, and Windows stops at 260 characters
    sys.pycache_prefix = folder
    try:
        for source in CHECK.parent.glob("*.py"):
            target = Path(importlib.util.cache_from_source(str(source)))
            if source != CHECK and not (target.is_file() and target.stat().st_mtime >= source.stat().st_mtime):
                py_compile.compile(str(source), str(target))
    except OSError:
        return
    ENV["PYTHONPYCACHEPREFIX"] = folder


def judge(top, base):
    """The findings of check_diff.py, or None when it could not judge the change. Raises TimeoutExpired."""
    code, out = run([sys.executable, str(CHECK), "--base", base, "--format", "json"], top)
    if code not in (0, 1):
        return None
    return json.loads(out.decode("utf-8", "replace"))["findings"]


def one_line(text, limit):
    text = "".join(c if c.isprintable() else " " for c in str(text))
    return text if len(text) <= limit else text[:limit - 3] + "..."


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.glob("*.json"):
        if time.time() - old.stat().st_mtime > 30 * 86400:
            old.unlink()
    part = path.with_suffix(f".{os.getpid()}.part")
    part.write_text(json.dumps(state), encoding="utf-8")
    os.replace(part, path)


def main(mode):
    event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    if event.get("stop_hook_active") or event.get("permission_mode") == "plan" or not CHECK.is_file():
        return
    # Agents that still work have not finished the change either.
    if any(task.get("type") in ("subagent", "workflow", "teammate") for task in event.get("background_tasks") or []):
        return
    places = git(event.get("cwd") or ".", "rev-parse", "--show-toplevel", "--absolute-git-dir", "HEAD")
    top, folder, head = places.decode("utf-8", "surrogateescape").replace("\r", "").rstrip("\n").split("\n")
    # In the middle of a merge or a rebase the change is mostly the work of others.
    if any(os.path.exists(os.path.join(folder, name)) for name in ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD")):
        return

    data = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(os.path.expanduser("~"), ".cache", "claude-integrity-gate")
    path = Path(data) / "integrity-gate" / (hashlib.sha256(os.fsencode(top)).hexdigest()[:24] + ".json")
    try:
        before = json.loads(path.read_text(encoding="utf-8"))
        told, judged, wait = before["told"], before["judged"], before.get("wait", 0)
    except (OSError, ValueError, KeyError, TypeError):
        told, judged, wait = {}, "", 0
    if time.time() < wait:
        return
    try:
        base = session_base(top, event.get("transcript_path") or "")
        status = git(top, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
        if base == "HEAD" and not status:
            return
        now = mode + state_of(top, head, base, status)
        if now == judged:
            return
        compiled(Path(data) / "integrity-gate" / "compiled")
        findings = judge(top, base)
    except subprocess.TimeoutExpired:    # do not spend the same seconds after every answer
        save(path, {"judged": "", "told": told, "wait": time.time() + 1800})
        if not wait:                     # the first time in a row
            print(json.dumps({"systemMessage": f"diff-integrity: the change could not be judged in {SECONDS:g} seconds, so nobody looked for switched-off tests in it. "
                              "To check it, run /apei:diff-integrity. This is said once, and the next try is in half an hour."}))
        return
    if findings is None:
        save(path, {"judged": now, "told": told})
        return
    high = {hashlib.sha256(f"{f['rule']}\n{f['path']}\n{f.get('evidence') or f['message']}".encode("utf-8", "replace")).hexdigest()[:16]: f
            for f in findings if f["severity"] == "HIGH"}
    new = [finding for key, finding in high.items() if key not in told.get(mode, [])]
    # What is gone from the change may be reported again if it comes back.
    save(path, {"judged": now, "told": {**told, mode: sorted(high)}})
    if not new:
        return

    lines = [f"- {one_line(f['path'], 160)}:{f['line']}  {one_line(f['message'], 260)}" for f in new[:SHOWN]]
    if len(new) > SHOWN:
        lines.append(f"- and {len(new) - SHOWN} more")
    what = "the uncommitted change" if base == "HEAD" else "the change since this session's first commit"
    if mode == "on":
        text = (f"diff-integrity found something in {what} that can make checks pass without the code being right:\n" + "\n".join(lines) +
                "\n\nFor each one: restore the check and fix the cause. If it is right as it is, write `integrity-allow: <the real reason>` in a comment "
                "on that line and tell the user about it. If the change is not yours, leave it and say so. Do not invent a reason. "
                "This is said once per finding; you can finish after answering it.")
        print(json.dumps({"decision": "block", "reason": text}))
    else:
        text = (f"diff-integrity: {what} holds something that can make checks pass without the code being right.\n" + "\n".join(lines) +
                "\nAsk Claude about it, or run /apei:diff-integrity. Each finding is shown once. The apei option integrity_gate switches this off, or to `on` to let Claude answer first.")
        print(json.dumps({"systemMessage": text}))


if __name__ == "__main__":
    if sys.version_info >= (3, 10) and sys.argv[1:] in (["observe"], ["on"]):
        try:
            main(sys.argv[1])
        except Exception:                # silence is the contract; the check itself reports its problems
            pass
