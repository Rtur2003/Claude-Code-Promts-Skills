#!/usr/bin/env python3
"""A task ledger for work that outlives one conversation. An item becomes "done" only when its proof command exits 0.

    progress.py init "Move billing to the new API" --limit "do not touch the schema"
    progress.py add "Port the client" --proof "npm test -- client"
    progress.py add "Port the webhook" --proof "npm test -- webhook" --after 1
    progress.py next                     what to do now, with the goal and the limits
    progress.py start 1
    progress.py prove 1                  runs the proof; exit 0 makes the item done
    progress.py block 2 "needs a sandbox key"
    progress.py note 1 "the old client retries twice, keep that"
    progress.py verify                   runs the proofs again that are older than the code; --all runs every one
    progress.py status

The ledger is .progress.json in the project (--file changes it). `prove` and `verify` run the commands in it.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = done as asked (`status`, `verify`: everything is done and proven on this code), 1 = open or refused, 2 = no ledger, or it cannot be read.
"""

import argparse
import datetime
import hashlib
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
from apei_report import json_text, say, write as show  # noqa: E402
from testrun import OUTPUT_LIMIT, excerpt, mask_command, run, stop_on_signals, worthless  # noqa: E402

VERSION = 1
STATES = ("todo", "doing", "blocked", "done")


class Refused(Exception):
    """The request is not done, with the reason."""


class Unreadable(Exception):
    """There is no ledger to work with."""


# ---------------------------------------------------------------- the file

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Unreadable(f"{path.name} does not exist. Start with: init \"the goal\"") from None
    except (OSError, ValueError) as error:
        raise Unreadable(f"{path.name} cannot be read: {error}. Restore it from git or from a copy; do not write a new one by hand.") from None
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("items"), list):
        raise Unreadable(f"{path.name} is not a ledger of this script.")
    if fault := repair(data):
        raise Unreadable(f"{path.name} was changed by hand: {fault}. Correct that place, or restore the file from git.")
    return data


def repair(data):
    """Fills in what an edit by hand may have left out. Returns what cannot be understood, or None."""
    def is_texts(value):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    data.setdefault("goal", "")
    data["limits"] = data.get("limits") or []
    if not isinstance(data["goal"], str) or not is_texts(data["limits"]):
        return "`goal` has to be text and `limits` a list of texts"
    seen = set()
    for place, item in enumerate(data["items"], 1):
        if not isinstance(item, dict):
            return f"item {place} is not an object"
        if isinstance(item.get("id"), bool) or not isinstance(item.get("id"), (int, str)) or str(item["id"]) in seen:
            return f"the `id` of item {place} is missing, or another item has it"
        seen.add(str(item["id"]))
        if item.get("state") not in STATES or not isinstance(item.get("title"), str):
            return f"item {item['id']} needs a `title` and a `state`, one of {', '.join(STATES)}"
        for name in ("proof", "look", "reason"):
            if not isinstance(item.get(name), (str, type(None))):
                return f"`{name}` of item {item['id']} has to be text"
        item["proof"] = item.get("proof") or None
        item["after"], item["notes"] = item.get("after") or [], item.get("notes") or []
        if not isinstance(item["after"], list) or not all(isinstance(a, (int, str)) for a in item["after"]) or not is_texts(item["notes"]):
            return f"`after` and `notes` of item {item['id']} have to be lists"
        if not isinstance(item.get("failed", 0), int):
            return f"`failed` of item {item['id']} has to be a number"
        if not isinstance(item.get("proven") or {}, dict):
            return f"`proven` of item {item['id']} is not an object"
    return None


def write(path, data):
    """In one step, so that a stopped session never leaves half a file."""
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:  # as for any new file; mkstemp would make it readable for its owner only
        mask = os.umask(0)
        os.umask(mask)
        mode = 0o666 & ~mask
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", errors="backslashreplace") as out:
            out.write(text)
        os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


class Locked:
    """One writer at a time: several agents may share a ledger."""

    def __init__(self, path):
        self.path, self.name = path, path.with_name(path.name + ".lock")

    def __enter__(self):
        limit = time.monotonic() + 10
        while True:
            try:
                os.close(os.open(self.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    old = time.time() - self.name.stat().st_mtime > 60
                except OSError:
                    continue
                if old:
                    self.name.unlink(missing_ok=True)  # its owner was stopped
                elif time.monotonic() > limit:
                    raise Refused(f"another process holds {self.name.name}. Try again.") from None
                else:
                    time.sleep(0.05)

    def __exit__(self, *_):
        self.name.unlink(missing_ok=True)


def fingerprint(root, ledger):
    """An id of the content of the project without the ledger. A commit does not change it, an edit does."""
    names = [n for n in apei_report.walk(root) if (root / n).resolve() not in (ledger, ledger.with_name(ledger.name + ".lock"))]
    digest = hashlib.sha256()
    for name in names:
        digest.update(name.encode("utf-8", "surrogateescape") + b"\0")
        try:
            digest.update(hashlib.sha256((root / name).read_bytes()).digest())
        except OSError:
            digest.update(b"unreadable")
    return digest.hexdigest()[:12]


# ---------------------------------------------------------------- proofs

def judge(done):
    """(passed, why not)"""
    if done.flooded:
        return False, f"it printed more than {OUTPUT_LIMIT // 1_000_000} MB and was stopped"
    if done.code is None:
        return False, "it did not finish in time"
    if done.code or done.empty:
        return False, f"exit {done.code}" + (f", but {done.empty}" if done.empty else "")
    return True, ""


def proven(item, tree=None):
    """Whether a done item carries a valid record; with a tree, whether it is of this code."""
    proof = item.get("proven") or {}
    if item.get("proof") is None:
        return bool(proof.get("seen"))
    return proof.get("exit") == 0 and proof.get("command") == item["proof"] and isinstance(proof.get("tree"), str) and (tree is None or proof.get("tree") == tree)


def real_state(item):
    """A "done" that somebody typed into the file counts as open."""
    return "doing" if item["state"] == "done" and not proven(item) else item["state"]


# ---------------------------------------------------------------- commands

def find(data, wanted):
    for item in data["items"]:
        if str(item["id"]) == str(wanted):
            return item
    raise Refused(f"there is no item {wanted}")


def waits_for(data, item):
    states = {str(i["id"]): real_state(i) for i in data["items"]}
    return [w for w in item.get("after", []) if states.get(str(w)) != "done"]


def init(args, path, root):
    if path.exists():
        data = read(path)
        if any(real_state(i) != "done" for i in data["items"]):
            raise Refused(f"{path.name} still has open items for \"{data['goal']}\". Finish them, or use another --file.")
    write(path, {"version": VERSION, "goal": args.goal, "limits": args.limit, "started": now(), "items": []})
    say(f"Started {path.name}. Add items with: add \"title\" --proof \"command\"")
    return 0


def add(args, path, root):
    if bool(args.proof) == bool(args.look):
        raise Refused("an item needs --proof \"command that exits 0 only when it is done\", or --look \"what a person must see\" when no command can tell")
    if args.proof and (reason := worthless(args.proof)):
        raise Refused(f"this proof proves nothing: {reason}")
    with Locked(path):
        data = read(path)
        for other in args.after:
            find(data, other)
        number = max((int(i["id"]) for i in data["items"] if str(i["id"]).isdigit()), default=0) + 1
        item = {"id": number, "title": args.title, "state": "todo", "proof": args.proof, "after": [int(a) if a.isdigit() else a for a in args.after]}
        if args.look:
            item["look"] = args.look
        data["items"].append(item)
        write(path, data)
    say(f"{number}  {args.title}")
    return 0


def start(args, path, root):
    tree = fingerprint(root, path)
    with Locked(path):
        data = read(path)
        item = find(data, args.id)
        if waiting := waits_for(data, item):
            raise Refused(f"{args.id} waits for {', '.join(map(str, waiting))}")
        if real_state(item) == "done":
            raise Refused(f"{args.id} is done. Reopen it with: reopen {args.id} \"why\"")
        others = [i for i in data["items"] if real_state(i) == "doing" and i is not item]
        item.update(state="doing", tree_at_start=tree)
        write(path, data)
    say(f"{item['id']}  {item['title']}\n   proof: {proof_text(item)}")
    if others:
        say(f"Also in progress: {', '.join(str(i['id']) for i in others)}. One at a time is easier to pick up again.")
    return 0


def prove(args, path, root):
    data = read(path)
    item = find(data, args.id)
    if item.get("proof") is None:
        raise Refused(f"{args.id} has no command. After looking: seen {args.id} \"what was observed\"")
    if waiting := waits_for(data, item):
        raise Refused(f"{args.id} waits for {', '.join(map(str, waiting))}")
    if reason := worthless(item["proof"]):
        raise Refused(f"the proof of {args.id} proves nothing: {reason}")
    command, tree = item["proof"], fingerprint(root, path)
    say(f"$ {mask_command(command)}")
    done = run(command, root, args.timeout, dict(os.environ))
    seconds, (passed, why) = round(done.seconds, 1), judge(done)
    own_files = passed and fingerprint(root, path) != tree
    with Locked(path):
        data = read(path)
        item = find(data, args.id)
        if passed:
            item.update(state="done", proven={"command": command, "exit": 0, "seconds": seconds, "tree": tree, "at": now()})
            item.pop("failed", None)
        else:
            item.update(state="doing", failed=item.get("failed", 0) + 1)
        write(path, data)
    if passed:
        say(f"exit 0 after {seconds} s: {args.id} is done")
        if own_files:
            say("Files changed while it ran, so the proof already counts as older. If the command writes them, list them in .gitignore.")
        if item.get("tree_at_start") == tree:
            say("Nothing in the project changed since the item was started, so this command passed without the work. Check that it can fail.")
        return 0
    show_end(done.text)
    say(f"{why} after {seconds} s: {args.id} stays open")
    if item["failed"] >= 3:
        say(f"This was attempt {item['failed']}. Another try of the same kind is unlikely to help: write down what was ruled out (note {args.id} \"...\"), then change the approach or block it and ask.")
    return 1


def show_end(text):
    for line in excerpt(text, 12).split("\n"):
        if line.strip():
            say("   " + line[:200])


def seen(args, path, root):
    with Locked(path):
        data = read(path)
        item = find(data, args.id)
        if item.get("proof"):
            raise Refused(f"{args.id} has a command. Run: prove {args.id}")
        if waiting := waits_for(data, item):
            raise Refused(f"{args.id} waits for {', '.join(map(str, waiting))}")
        item.update(state="done", proven={"seen": args.text, "at": now()})
        write(path, data)
    say(f"{args.id} is done, on somebody's word: {args.text}")
    return 0


def change(state):
    def apply(args, path, root):
        with Locked(path):
            data = read(path)
            item = find(data, args.id)
            if state:
                item["state"] = state
                item.pop("proven", None)
            if state == "blocked":
                item["reason"] = args.text
            else:
                item.setdefault("notes", []).append(args.text)
            write(path, data)
        say(f"{args.id}  {item['title']}: {state or 'note added'}")
        return 0
    return apply


def proof_text(item):
    return mask_command(item["proof"]) if item["proof"] else f"a person looks: {item.get('look') or ''}"


def upcoming(data):
    ready = [i for i in data["items"] if real_state(i) in ("doing", "todo") and not waits_for(data, i)]
    return min(ready, key=lambda i: real_state(i) != "doing", default=None)


def head(data):
    say(f"GOAL   {data['goal']}")
    for limit in data.get("limits", []):
        say(f"LIMIT  {limit}")


def following(args, path, root):
    data = read(path)
    head(data)
    item = upcoming(data)
    if item is None:
        blocked = [i for i in data["items"] if real_state(i) == "blocked"]
        for entry in blocked:
            say(f"BLOCKED {entry['id']}  {entry['title']}: {entry.get('reason') or ''}")
        say("Nothing can be started: a person has to unblock it." if blocked else "Every item is done. Run: verify" if data["items"] else "The ledger has no items yet.")
        return 1 if blocked or not data["items"] else 0
    say(f"NEXT   {item['id']}  {item['title']}" + ("  (already started)" if real_state(item) == "doing" else ""))
    say(f"PROOF  {proof_text(item)}")
    if item.get("failed"):
        say(f"FAILED {item['failed']} time(s) so far")
    for note in item.get("notes", [])[-5:]:
        say(f"NOTE   {note}")
    return 0


def verify(args, path, root):
    data, tree = read(path), fingerprint(root, path)
    done = [i for i in data["items"] if i["state"] == "done" and i.get("proof")]
    chosen = [i for i in done if args.all or not proven(i, tree)]
    results = {}
    for item in chosen:
        command = item["proof"]
        if command not in results:
            say(f"$ {mask_command(command)}")
            ended = run(command, root, args.timeout, dict(os.environ))
            results[command] = (*judge(ended), round(ended.seconds, 1), ended.text)
        passed, why, seconds, text = results[command]
        with Locked(path):
            fresh = read(path)
            entry = find(fresh, item["id"])
            if passed:
                entry["proven"] = {"command": command, "exit": 0, "seconds": seconds, "tree": tree, "at": now()}
            else:
                entry.update(state="todo")
                entry.pop("proven", None)
                entry.setdefault("notes", []).append(f"worked before, failed on {now()[:10]}: {why}")
            write(path, fresh)
        if not passed:
            show_end(text)
        say(f"{item['id']}  {item['title']}: {'still holds' if passed else why + ', open again'}")
    if not chosen:
        say("Every proof is of the code as it is now." if done else "Nothing with a command is done yet.")
    return status(args, path, root)


def status(args, path, root):
    data, tree = read(path), fingerprint(root, path)
    rows, counts = [], dict.fromkeys(("done", "older", "seen", "doing", "blocked", "todo"), 0)
    for item in data["items"]:
        state = real_state(item)
        proof = item.get("proven") or {}
        if state == "done" and item.get("proof") is None:
            state, detail = "seen", str(proof["seen"])
        elif state == "done" and not proven(item, tree):
            state, detail = "older", f"proven {str(proof.get('at') or 'at an unknown time')[:18]} on other code: `{mask_command(item['proof'])}`"
        elif state == "done":
            detail = f"`{mask_command(item['proof'])}` exit 0" + (f", {proof['seconds']} s" if "seconds" in proof else "")
        elif state == "blocked":
            detail = item.get("reason") or ""
        elif item["state"] == "done":
            detail = "marked done without a proof: counts as open"
        else:
            waiting = waits_for(data, item)
            detail = f"after {', '.join(map(str, waiting))}" if waiting else f"failed {item['failed']} time(s)" if item.get("failed") else ""
        counts[state] += 1
        rows.append((state, item, detail))
    finished = bool(rows) and counts["done"] + counts["seen"] == len(rows)
    code = 0 if finished else 1
    if getattr(args, "format", "text") == "json":
        show(json_text({"goal": data["goal"], "limits": data.get("limits", []), "tree": tree, "finished": finished, "counts": counts, "items": [{"id": i["id"], "title": i["title"], "state": s, "detail": d} for s, i, d in rows]}))
        return code
    head(data)
    for state, item, detail in rows:
        say(f"{state:<8}{item['id']:>3}  {item['title']}" + (f"  ({detail})" if detail else ""))
    total = counts["done"] + counts["older"] + counts["seen"]
    extra = [text for count, text in ((counts["older"], f"{counts['older']} proven on older code: run verify"), (counts["seen"], f"{counts['seen']} on somebody's word"), (counts["blocked"], f"{counts['blocked']} blocked")) if count]
    say(f"{'ALL DONE' if finished else 'OPEN'}: {total} of {len(rows)} done" + (f", {', '.join(extra)}" if extra else "") + f". Code {tree}")
    return code


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--file", default=".progress.json", help="the ledger (default: .progress.json); its folder is the project")
    parser = argparse.ArgumentParser(description="A task ledger where done needs a proof.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, function, text, *arguments):
        sub = commands.add_parser(name, help=text, parents=[common])
        for names, options in arguments:
            sub.add_argument(*names, **options)
        sub.set_defaults(function=function)

    number, timeout = (("id",), {}), (("--timeout",), {"type": float, "default": 900, "help": "seconds per command (default: 900)"})
    form = (("--format",), {"choices": ("text", "json"), "default": "text"})
    command("init", init, "start a ledger", (("goal",), {}), (("--limit",), {"action": "append", "default": [], "help": "something the user ruled out, in their words"}))
    command("add", add, "add an item", (("title",), {}), (("--proof",), {"help": "command that exits 0 only when the item is done"}), (("--look",), {"help": "what a person has to see, when no command can tell"}), (("--after",), {"nargs": "+", "default": [], "metavar": "ID"}))
    command("next", following, "what to do now")
    command("start", start, "mark an item as in progress", number)
    command("prove", prove, "run the proof of an item", number, timeout)
    command("seen", seen, "finish an item that has no command", number, (("text",), {}))
    command("block", change("blocked"), "wait for a person or another system", number, (("text",), {}))
    command("reopen", change("todo"), "open an item again", number, (("text",), {}))
    command("note", change(None), "keep something the next session needs", number, (("text",), {}))
    command("verify", verify, "run the proofs again", (("--all",), {"action": "store_true", "help": "also those that are of the current code"}), timeout, form)
    command("status", status, "show the ledger", form)
    args = parser.parse_args()
    stop_on_signals()  # so that a proof that is running is stopped too
    path = Path(args.file).resolve()
    try:
        if not path.parent.is_dir():
            raise Unreadable(f"{path.parent} is not a folder")
        return args.function(args, path, path.parent)
    except Refused as reason:
        say(f"refused: {reason}")
        return 1
    except Unreadable as reason:
        say(f"cannot work: {reason}")
        return 2


if __name__ == "__main__":
    apei_report.run(main)
