#!/usr/bin/env python3
"""Reads the local transcripts of Claude Code: where did the tokens go, and what repeated itself?

    read_sessions.py                      sessions of this folder, last 30 days
    read_sessions.py --days 7 --all-projects
    read_sessions.py --session 3f9c1a0b   one session
    read_sessions.py PATH ...             transcript files or folders
    read_sessions.py --show-paths         file names and commands in full (secrets masked)

Offline. It prints tool names, sizes, and counts, never what was said. Costs are list prices from prices.json, not a bill.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = read, 2 = no transcript, or none could be read.
"""

import argparse
import collections
import datetime
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report  # noqa: E402

PRICES = json.loads((Path(__file__).resolve().parent / "prices.json").read_text(encoding="utf-8"))
STALE_AFTER = 90
KINDS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
SECRET = re.compile(r"(?i)()\b(?:sk-|ghp_|gho_|github_pat_|xox[abpr]-|AKIA|eyJ)[\w.-]{8,}|([\w-]*(?:token|passw(?:or)?d|secret|api[_-]?key|authorization)[\"']?\s*[=:]\s*(?:bearer\s+)?)[^\s\"']+|(\bbearer\s+)[^\s\"']+|(://)[^/\s:@]+:[^/\s@]+(?=@)|()\b(?=[\w+/-]*\d)(?=[\w+/-]*[A-Za-z])[\w+/]{32,}")
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
WAITS = {"AskUserQuestion", "ExitPlanMode", "Agent", "Task", "Workflow", "TaskOutput", "BashOutput", "Monitor", "ScheduleWakeup"}


class Reply:
    __slots__ = ("model", "usage", "session", "agent", "time", "cost", "tokens")

    def __init__(self, model, usage, session, agent, time):
        self.model, self.usage, self.session, self.agent, self.time = model, usage, session, agent, time


# ---------------------------------------------------------------- prices

def plain(model):
    """`us.anthropic.claude-opus-4-6-v1:0` and `claude-haiku-4-5-20251001[1m]` are models of the price table."""
    model = re.sub(r"\[.*\]$|@.*$", "", str(model or ""))
    model = re.sub(r"^.*(?=claude-)", "", model)
    return re.sub(r"-(?:\d{8})?(?:-?v\d(?::\d)?)?$", "", re.sub(r"-v\d(?::\d+)?$", "", model))


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else 0


def split(usage):
    """Tokens by kind. A write without a stated lifetime is counted as a 5-minute write."""
    detail = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    short, long = number(detail.get("ephemeral_5m_input_tokens")), number(detail.get("ephemeral_1h_input_tokens"))
    total = number(usage.get("cache_creation_input_tokens"))
    return dict(zip(KINDS, (number(usage.get("input_tokens")), max(short, total - long), long, number(usage.get("cache_read_input_tokens")), number(usage.get("output_tokens")))))


def hidden_steps(usage, model):
    """[(kind, model, usage)] for the steps of a request that its totals leave out: the advisor, a compaction on the server, and an attempt
    that was declined after it had written something. https://platform.claude.com/docs/en/agents-and-tools/tool-use/advisor-tool, and
    .../refusals-and-fallback/server-side-fallback/pricing. A declined attempt without output is billed in some categories only and is not counted."""
    steps = [s for s in usage.get("iterations") or [] if isinstance(s, dict)] if isinstance(usage.get("iterations"), list) else []
    replaced = any(s.get("type") == "fallback_message" for s in steps)
    last = max((n for n, s in enumerate(steps) if s.get("type") == "fallback_message"), default=-1)
    found = []
    for index, step in enumerate(steps):
        kind, own = step.get("type"), plain(step.get("model")) or model
        if kind in ("advisor_message", "compaction") or replaced and index < last and kind in ("message", "fallback_message") and number(step.get("output_tokens")):
            found.append(({"advisor_message": "advisor", "compaction": "compaction"}.get(kind, "declined attempt"), own, {**{k: usage.get(k) for k in ("inference_geo",)}, **step}))
    return found


def price_row(model, tokens, usage):
    """The five prices for this request, or None when the model is not in the table."""
    row = PRICES["models"].get(model)
    if row is None:
        return None
    long = PRICES["long_prompt"].get(model)
    if long and sum(tokens[k] for k in KINDS[:4]) > long["over"]:
        row = long["prices"]
    factor = 1
    if usage.get("speed") == "fast":
        if model not in PRICES["fast"]:
            return None
        factor = PRICES["fast"][model]
    if usage.get("inference_geo") == "us":
        factor *= PRICES["us_only_factor"]
    return [p * factor for p in row]


# ---------------------------------------------------------------- transcripts

def moment(record):
    try:
        found = datetime.datetime.fromisoformat(str(record.get("timestamp")).replace("Z", "+00:00"))
        return found if found.tzinfo else found.replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8", "surrogatepass")).hexdigest()


def size_of(content):
    """Characters of text in a tool result. Pictures are left out: their base64 says nothing about their tokens."""
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(size_of(part) for part in content)
    if isinstance(content, dict):
        return 0 if content.get("type") in ("image", "document") else size_of(content.get("text") or content.get("content") or "")
    return 0


class Sessions:
    def __init__(self, since=None):
        self.since = since
        self.replies = {}      # message id -> Reply; one reply is written once per content block, and again in a fork
        self.calls = {}        # tool call id -> details
        self.compactions = {}  # record id -> (session, agent, time, trigger)
        self.errors = collections.Counter()
        self.own_cost = {}
        self.files = self.lines = self.bad = self.no_usage = 0
        self.unreadable = []

    def read(self, path):
        inside = "subagents" in path.parts
        session_of_file = path.parts[path.parts.index("subagents") - 1] if inside and path.parts.index("subagents") else path.stem
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                self.files += 1
                for line in handle:
                    if not line.strip() or line.startswith('{"type":"api-request'):
                        continue
                    self.lines += 1
                    try:
                        record = json.loads(line)
                    except (ValueError, RecursionError):
                        self.bad += 1
                        continue
                    if isinstance(record, dict):
                        self.take(record, session_of_file, inside)
        except OSError as error:
            self.unreadable.append((path, error.strerror or "unreadable"))

    def take(self, record, session_of_file, inside):
        kind, time = record.get("type"), moment(record)
        session = str(record.get("sessionId") or session_of_file)
        if kind == "cost-state":
            self.own_cost[session] = number(record.get("totalCostUSD"))
            return
        if self.since and time and time < self.since:
            return
        agent = str(record.get("agentId") or "subagent") if inside or record.get("isSidechain") else ""
        if kind == "system" and record.get("subtype") == "compact_boundary":
            detail = record.get("compactMetadata") or record.get("compact_metadata") or {}
            self.compactions.setdefault(record.get("uuid") or id(record), (session, agent, time, detail.get("trigger") if isinstance(detail, dict) else None))
        message = record.get("message")
        if not isinstance(message, dict):
            return
        content = message.get("content") if isinstance(message.get("content"), list) else []
        if kind == "assistant":
            self.reply(record, message, session, agent, time)
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("id"):
                    given = block.get("input") if isinstance(block.get("input"), dict) else {}
                    self.calls.setdefault(block["id"], {"name": str(block.get("name")), "input": given, "session": session, "agent": agent, "start": time, "model": plain(message.get("model")), "size": None})
        elif kind == "user":
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id") in self.calls:
                    call = self.calls[block["tool_use_id"]]
                    if call["size"] is None:
                        call.update(size=size_of(block.get("content")), result=digest(block.get("content")), end=time, failed=bool(block.get("is_error")))

    def reply(self, record, message, session, agent, time):
        usage, model = message.get("usage"), str(message.get("model") or "")
        if record.get("isApiErrorMessage") or model == "<synthetic>":
            self.errors[str(record.get("error") or "unknown")[:40]] += 1
            return
        if not isinstance(usage, dict):
            self.no_usage += 1
            return
        key = message.get("id") or record.get("uuid")
        known = self.replies.get(key)
        if known is None:
            self.replies[key] = Reply(plain(model), usage, session, agent, time)
        elif number(usage.get("output_tokens")) >= number(known.usage.get("output_tokens")):
            known.usage = usage  # the last block of a reply carries the final count


# ---------------------------------------------------------------- what the numbers say

def analyse(data, top, show):
    replies = sorted(data.replies.values(), key=lambda r: (r.time is None, r.time and r.time.timestamp()))
    models, by_kind, unpriced = {}, collections.Counter(), collections.Counter()
    sessions = collections.defaultdict(lambda: {"cost": 0.0, "requests": 0, "agents": 0.0, "first": None, "last": None, "peak": 0})
    total = agents = searches = 0.0
    steps = collections.defaultdict(lambda: [0, 0.0])
    for r in replies:
        r.tokens = split(r.usage)
        row = price_row(r.model, r.tokens, r.usage)
        parts = [r.tokens[k] * p / 1e6 for k, p in zip(KINDS, row)] if row else []
        served = r.usage.get("server_tool_use") if isinstance(r.usage.get("server_tool_use"), dict) else {}
        search = number(served.get("web_search_requests")) * PRICES["web_search"]
        r.cost = sum(parts) + (search if row else 0)
        entry = models.setdefault(r.model or "unknown", {"requests": 0, **dict.fromkeys(KINDS, 0), "cost": 0.0 if row else None})
        entry["requests"] += 1
        for k in KINDS:
            entry[k] += r.tokens[k]
        if row:
            entry["cost"] = (entry["cost"] or 0.0) + r.cost
            for k, part in zip(KINDS, parts):
                by_kind[k] += part
            searches += search
        else:
            unpriced[r.model or "unknown"] += 1
        for name, model, usage in hidden_steps(r.usage, r.model):
            tokens = split(usage)
            row = price_row(model, tokens, usage)
            entry = models.setdefault(model or "unknown", {"requests": 0, **dict.fromkeys(KINDS, 0), "cost": 0.0 if row else None})
            entry["requests"] += 1
            for k in KINDS:
                entry[k] += tokens[k]
            if not row:
                unpriced[model or "unknown"] += 1
                continue
            parts = {k: tokens[k] * p / 1e6 for k, p in zip(KINDS, row)}
            by_kind.update(parts)
            entry["cost"] = (entry["cost"] or 0.0) + sum(parts.values())
            r.cost += sum(parts.values())
            steps[name][0] += 1
            steps[name][1] += sum(parts.values())
        total += r.cost
        agents += r.cost if r.agent else 0
        s = sessions[r.session]
        s["cost"] += r.cost
        s["agents"] += r.cost if r.agent else 0
        s["requests"] += 1
        s["first"], s["last"] = s["first"] or r.time, r.time or s["last"]
        s["peak"] = max(s["peak"], sum(r.tokens[k] for k in KINDS[:4]))
    misses = cache_misses(data, replies)
    calls = [c for c in data.calls.values() if c["size"] is not None]
    for c in calls:
        c["label"] = label(c, show)
        c["seconds"] = (c["end"] - c["start"]).total_seconds() if c["end"] and c["start"] else None
    results = collections.defaultdict(lambda: [0, 0])
    for c in calls:
        results[c["name"]][0] += 1
        results[c["name"]][1] += c["size"]
    loops = repeats(calls)
    slow = [c for c in calls if c["seconds"] and c["name"] not in WAITS]
    return {
        "files": data.files, "requests": len(replies), "cost_usd": round(total, 4), "web_search_usd": round(searches, 4),
        "claude_code_cost_usd": round(sum(v for k, v in data.own_cost.items() if k in sessions), 4) if any(k in sessions for k in data.own_cost) else None,
        "steps_inside_requests": {k: {"times": n, "cost_usd": round(c, 4)} for k, (n, c) in steps.items()}, "unpriced_requests": dict(unpriced), "models": models, "cost_by_kind": {k: round(by_kind[k], 4) for k in KINDS},
        "subagents": {"requests": sum(1 for r in replies if r.agent), "cost_usd": round(agents, 4), "share": round(agents / total, 3) if total else 0},
        "sessions": [{"id": k[:8], "day": v["first"].date().isoformat() if v["first"] else None, "cost_usd": round(v["cost"], 4), "requests": v["requests"], "largest_prompt": v["peak"], "compactions": sum(1 for c in data.compactions.values() if c[0] == k and not c[1])} for k, v in sorted(sessions.items(), key=lambda kv: -kv[1]["cost"])],
        "tools": [{"name": n, "calls": c, "result_tokens_about": s // 4} for n, (c, s) in sorted(results.items(), key=lambda kv: -kv[1][1])],
        "biggest_results": [{"tool": c["name"], "what": c["label"], "tokens_about": c["size"] // 4, "session": c["session"][:8]} for c in sorted(calls, key=lambda c: -c["size"])[:top] if c["size"] >= 8000],
        "repeats": loops[:top], "repeated": {"calls": len(loops), "tokens_about": sum(x["tokens_about"] for x in loops if not x["failed"])}, "cache_misses": misses,
        "slowest": [{"tool": c["name"], "what": c["label"], "seconds": round(c["seconds"]), "session": c["session"][:8]} for c in sorted(slow, key=lambda c: -c["seconds"])[:top] if c["seconds"] >= 30],
        "failed_calls": sum(c["failed"] for c in calls), "calls": len(calls),
        "compactions": len(data.compactions), "api_errors": dict(data.errors),
    }


def label(call, show):
    """What the call was about, without what it said: the program, or the file type and a short id."""
    given, name = call["input"], call["name"]
    command, path = given.get("command"), given.get("file_path") or given.get("path") or given.get("notebook_path")
    if isinstance(command, str):
        if show:
            return " ".join(SECRET.sub(lambda m: "".join(filter(None, m.groups())) + "***", command).split())[:110]
        words = [w for w in re.sub(r"^\s*(?:cd\s+\S+\s*(?:&&|;)\s*)+", "", command).split() if not re.match(r"\w+=", w)]
        first = re.sub(r"[^\w.+-]", "", words[0].rsplit("/", 1)[-1])[:20] if words else "?"
        return f"{first} … #{digest(command)[:4]}"
    if isinstance(path, str):
        return path if show else f"{'*' + Path(path).suffix if Path(path).suffix else 'a path'} #{digest(path)[:4]}"
    return "" if not given else f"#{digest(given)[:4]}"


def repeats(calls):
    """The same call with the same result, three times or more in one conversation, with no edit of that file in between."""
    groups, edited = {}, collections.Counter()
    for call in sorted(calls, key=lambda c: (c["start"] is None, c["start"] and c["start"].timestamp())):
        place = (call["session"], call["agent"])
        path = call["input"].get("file_path")
        if call["name"] in EDITS:
            edited[(place, path)] += 1
            continue
        if call["name"] in WAITS:
            continue
        key = (place, call["name"], digest(call["input"]), call["result"], edited[(place, path)] if path else 0)
        group = groups.setdefault(key, {"tool": call["name"], "what": call["label"], "times": 0, "tokens_about": 0, "session": call["session"][:8], "failed": call["failed"]})
        group["times"] += 1
        group["tokens_about"] += call["size"] // 4
    return sorted((g for g in groups.values() if g["times"] >= 3), key=lambda g: (-g["times"], -g["tokens_about"]))


def cache_misses(data, replies):
    """Requests that paid again for a prompt that the request before had already cached."""
    found, before = [], {}
    compacted = collections.defaultdict(list)
    for session, agent, time, _ in data.compactions.values():
        if time:
            compacted[(session, agent)].append(time)
    for r in replies:
        key = (r.session, r.agent)
        old, before[key] = before.get(key), r
        if old is None or r.time is None or old.time is None:
            continue
        held = old.tokens["cache_read"] + old.tokens["cache_write_5m"] + old.tokens["cache_write_1h"]
        if held < 10_000 or r.tokens["cache_read"] >= held / 2:
            continue
        paid = r.tokens["cache_write_5m"] + r.tokens["cache_write_1h"] + r.tokens["input"]
        again = min(paid, held - r.tokens["cache_read"])
        if again < held / 2 or any(old.time <= t <= r.time for t in compacted[key]):
            continue  # a shorter prompt, or a compaction, which has to write a new prefix
        minutes = (r.time - old.time).total_seconds() / 60
        lifetime = 60 if old.tokens["cache_write_1h"] or not old.tokens["cache_write_5m"] and r.tokens["cache_write_1h"] else 5
        cause = "another model" if r.model != old.model else f"a pause longer than the cache lives ({lifetime} min)" if minutes > lifetime else "the start of the prompt changed (tools, MCP servers, effort, or settings)"
        row = price_row(r.model, r.tokens, r.usage)
        found.append({"cause": cause, "tokens": again, "cost_usd": again * (row[2 if r.tokens["cache_write_1h"] else 1] - row[3]) / 1e6 if row else 0})
    summary = {}
    for miss in found:
        entry = summary.setdefault(miss["cause"], {"times": 0, "tokens": 0, "cost_usd": 0.0})
        entry["times"] += 1
        entry["tokens"] += miss["tokens"]
        entry["cost_usd"] = round(entry["cost_usd"] + miss["cost_usd"], 4)
    return summary


def advice(r):
    """[(what was seen, what to try)]. The limits are this script's own, not Anthropic's."""
    rows, total = [], r["cost_usd"]
    for loop in [x for x in r["repeats"] if x["failed"]][:2]:
        rows.append((f"{loop['tool']} {loop['what']} failed {loop['times']} times with the same result", "Stop at the second identical failure and change the approach. A line in CLAUDE.md names the command that works."))
    if r["repeated"]["tokens_about"]:
        rows.append((f"{r['repeated']['calls']} call(s) repeated three times or more with an unchanged result, about {human(r['repeated']['tokens_about'])} tokens", "For polling use Monitor or a background command. For a file that is read again and again, name the part that matters in CLAUDE.md."))
    big = [x for x in r["biggest_results"] if x["tokens_about"] >= 10_000]
    if big:
        rows.append((f"{len(big)} result(s) of 10k tokens or more, the largest about {human(big[0]['tokens_about'])} from {big[0]['tool']} {big[0]['what']}", "Every later request carries them. Filter in the command (`--quiet`, `grep`, `head`), read a range of lines, or let a subagent read and report."))
    lost = sum(x["cost_usd"] for x in r["cache_misses"].values())
    if total and lost >= 0.05 * total:
        worst = max(r["cache_misses"].items(), key=lambda kv: kv[1]["cost_usd"])
        rows.append((f"Cache misses cost about ${lost:.2f} ({lost / total:.0%}); most often: {worst[0]}", "Change model, effort, and MCP servers between tasks, not inside one. Before a long pause, `/compact` or a handoff note."))
    reads = r["cost_by_kind"]["cache_read"]
    if total and reads >= 0.4 * total:
        rows.append((f"{reads / total:.0%} of the cost is reading the conversation again", "Long conversations. `/clear` between tasks that do not need each other; `/context` shows what fills the window."))
    if r["subagents"]["share"] >= 0.4:
        rows.append((f"Subagents cost {r['subagents']['share']:.0%}", "Give search and reading to a cheaper model (`model:` in the agent file), and ask for a short report."))
    often = [s for s in r["sessions"] if s["compactions"] >= 3]
    if often:
        rows.append((f"{len(often)} session(s) with three or more compactions", "Split the work: skill `long-run` keeps the state outside the conversation."))
    if r["calls"] >= 20 and r["failed_calls"] >= 0.2 * r["calls"]:
        rows.append((f"{r['failed_calls']} of {r['calls']} tool calls failed", "Look at what fails: permission rules, a missing program, or a command that CLAUDE.md states wrongly."))
    return rows


# ---------------------------------------------------------------- output

def human(count):
    return f"{count / 1e6:.1f}M" if count >= 1e6 else f"{count / 1e3:.1f}k" if count >= 1e3 else str(int(count))


def as_text(r, top):
    out = [f"{len(r['sessions'])} session(s), {r['requests']} requests, about ${r['cost_usd']:.2f} at list price"]
    if r["claude_code_cost_usd"] is not None:
        out.append(f"Claude Code's own figure for these sessions, whole life: ${r['claude_code_cost_usd']:.2f}")
    out += ["", f"{'model':<20}{'requests':>9}{'input':>9}{'write':>9}{'read':>9}{'output':>9}{'cost':>10}"]
    for name, m in sorted(r["models"].items(), key=lambda kv: -(kv[1]["cost"] or 0)):
        out.append(f"{name:<20}{m['requests']:>9}{human(m['input']):>9}{human(m['cache_write_5m'] + m['cache_write_1h']):>9}{human(m['cache_read']):>9}{human(m['output']):>9}{'no price' if m['cost'] is None else '$%.2f' % m['cost']:>10}")
    total = r["cost_usd"]
    if total:
        k = r["cost_by_kind"]
        out.append(f"Share of cost: output {k['output'] / total:.0%}, cache reads {k['cache_read'] / total:.0%}, cache writes {(k['cache_write_5m'] + k['cache_write_1h']) / total:.0%}, new input {k['input'] / total:.0%}. Subagents {r['subagents']['share']:.0%}.")
    if r["steps_inside_requests"]:
        out.append("Steps inside requests, counted above under their own model: " + ", ".join(f"{k} {v['times']} x, ${v['cost_usd']:.2f}" for k, v in r["steps_inside_requests"].items()) + ".")
    if len(r["sessions"]) > 1:
        out += ["", "Most expensive sessions"] + [f"  {s['id']}  {s['day'] or '?':<11}${s['cost_usd']:<8.2f}{s['requests']:>5} requests, largest prompt {human(s['largest_prompt'])}, {s['compactions']} compaction(s)" for s in r["sessions"][:top]]
    if r["tools"]:
        out += ["", "Tool results (tokens are characters / 4)"] + [f"  {t['name'][:34]:<35}{t['calls']:>5} calls {human(t['result_tokens_about']):>8}" for t in r["tools"][:top]]
    for title, key, line in (("Biggest results", "biggest_results", lambda x: f"{human(x['tokens_about']):>7}  {x['tool']} {x['what']}  in {x['session']}"),
                             ("Same call, same result", "repeats", lambda x: f"{x['times']:>4} x  {x['tool']} {x['what']}{'  (failed)' if x['failed'] else ''}  in {x['session']}"),
                             ("Slowest calls (waiting for a permission counts too)", "slowest", lambda x: f"{x['seconds']:>5} s  {x['tool']} {x['what']}  in {x['session']}")):
        if r[key]:
            out += ["", title] + ["  " + line(x) for x in r[key]]
    if r["cache_misses"]:
        out += ["", "Cache misses"] + [f"  {m['times']:>3} x  {cause}: {human(m['tokens'])} tokens paid again, about ${m['cost_usd']:.2f}" for cause, m in sorted(r["cache_misses"].items(), key=lambda kv: -kv[1]["cost_usd"])]
    if r["api_errors"]:
        out += ["", "API errors: " + ", ".join(f"{k} {v}" for k, v in r["api_errors"].items())]
    out += ["", "What to try"] + ([f"  - {seen}\n    {act}" for seen, act in r["advice"]] or ["  Nothing stands out."])
    return "\n".join(out + [""] + r["notes"]).rstrip()


def default_root():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def folder_name(path):
    """How Claude Code names the folder of a project: everything but letters and digits becomes a dash."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))[:200]


def main():
    parser = argparse.ArgumentParser(description="Tokens, cost, repeats, and slow calls from local Claude Code transcripts. Offline.")
    parser.add_argument("paths", nargs="*", help="transcript files or folders (default: the sessions of the current folder)")
    parser.add_argument("--all-projects", action="store_true", help="every project on this machine")
    parser.add_argument("--session", metavar="ID", help="only this session (the start of its id is enough)")
    parser.add_argument("--days", type=float, default=30, help="how far back (default: 30; 0 = everything)")
    parser.add_argument("--top", type=int, default=5, help="rows per list (default: 5)")
    parser.add_argument("--show-paths", action="store_true", help="print file names and commands instead of a short id")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args()
    root, files = default_root(), []
    if args.paths:
        for given in map(Path, args.paths):
            files += sorted(given.rglob("*.jsonl")) if given.is_dir() else [given]
    else:
        here = folder_name(Path.cwd().resolve())
        folders = [root] if args.all_projects or args.session else [p for p in (root.iterdir() if root.is_dir() else []) if p.name == here or p.name.startswith(here + "--claude-worktrees-")]
        for folder in folders:
            files += sorted(folder.rglob("*.jsonl"))
    if args.session:
        files = [f for f in files if args.session in f.as_posix()]
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=args.days) if args.days > 0 and not args.session else None
    data = Sessions(since)
    for path in files:
        data.read(path)
    if not data.replies:
        where = "these paths" if args.paths else str(root).replace(str(Path.home()), "~")
        print(f"cannot work: no reply with token counts in {where}" + (f" ({data.files} file(s) read, {sum(data.errors.values())} API error(s))" if data.files else ". Transcripts may be switched off, older than `cleanupPeriodDays`, or under another folder: try --all-projects"))
        return 2
    result = analyse(data, args.top, args.show_paths)
    notes = [f"Prices of {PRICES['checked_on']} from {PRICES['source']}. On a subscription this is a measure, not a bill."]
    age = (datetime.date.today() - datetime.date.fromisoformat(PRICES["checked_on"])).days
    if age > STALE_AFTER:
        notes.append(f"The price table is {age} days old. Compare it with the page before you quote a sum.")
    if result["unpriced_requests"]:
        notes.append("Without a price, so not in the sum: " + ", ".join(f"{k} ({v})" for k, v in result["unpriced_requests"].items()))
    if data.bad or data.no_usage or data.unreadable:
        notes.append(f"Left out: {data.bad} broken line(s), {data.no_usage} repl(ies) without token counts, {len(data.unreadable)} unreadable file(s). Claude Code may change this format in any version.")
    result.update(advice=advice(result), notes=notes)
    if args.format == "json":
        apei_report.write(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        text = as_text(result, args.top)
        apei_report.say(text)
    return 0


if __name__ == "__main__":
    apei_report.run(main)
