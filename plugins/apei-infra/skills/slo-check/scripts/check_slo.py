#!/usr/bin/env python3
"""Error budget and burn rate arithmetic, and checks for Prometheus rules, metric labels, and runbooks.

    check_slo.py                                     rules, metric labels, and runbooks in the project
    check_slo.py monitoring/ --base main             a folder; what this branch adds or causes
    check_slo.py . --slo 99.9 --at 5m=30/2000 --at 1h=180/24000    would these alerts fire?
    check_slo.py budget --slo 99.9 --window 30d --bad 4200 --total 10000000 --elapsed 12d
    check_slo.py burn --slo 99.9 --window 28d --at 1h=180/24000 --at 5m=30/2000

Offline; it asks no Prometheus server. Exit code: 0 = no HIGH finding (or no alert fires), 1 = HIGH finding (or an
alert fires), 2 = something could not be checked or a window is missing. Standard library only.
"""

import argparse
import ast
import difflib
import json
import re
import sys
from fractions import Fraction
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
import apei_report
import apei_yaml
import base_tree

UNITS = {"ms": Fraction(1, 1000), "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "y": 31536000}
# https://sre.google/workbook/alerting-on-slos/ table 5-8: (severity, long window, short window, share of the budget)
WORKBOOK = (("page", "1h", "5m", Fraction(2, 100)), ("page", "6h", "30m", Fraction(5, 100)), ("ticket", "3d", "6h", Fraction(10, 100)))


# ---- arithmetic, in fractions so that no rounding changes a verdict

def seconds(text):
    """Seconds of a Prometheus duration such as 5m, 1h30m, or 30d. Raises ValueError."""
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|[smhdwy])", str(text))
    if not parts or "".join(a + b for a, b in parts) != str(text):
        raise ValueError(f"not a duration: {text}")
    return sum(Fraction(n) * UNITS[u] for n, u in parts)


def span(value):
    """A short text for a number of seconds."""
    value = int(round(value))
    out = []
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if value >= size:
            out.append(f"{value // size}{unit}")
            value %= size
    return " ".join(out[:2]) or "0s"


def show(number, digits=4):
    return f"{float(number):,.{digits}g}" if abs(number) < 1000 else f"{float(number):,.0f}"


def percent(number):
    return f"{float(number) * 100:.4g}%"


def objective(text):
    """99.9 or 0.999 as a fraction."""
    value = Fraction(str(text).rstrip("%"))
    value = value / 100 if value > 1 else value
    if not 0 < value < 1:
        raise ValueError("the objective must lie between 0 and 100%, for example 99.9")
    return value


def burn_rate(slo, bad, total):
    return Fraction(bad) / Fraction(total) / (1 - slo)


def needed_burn(share, window, period):
    """The burn rate that spends this share of the budget within the window."""
    return share * period / window


# ---- a PromQL parser that is large enough to tell what an expression does

WORD = re.compile(r"""\s*(?:\#[^\n]*(?:\n|\Z)\s*)*(?:
    (?P<duration>(?:\d+(?:ms|[smhdwy]))+(?!\w))
  | (?P<number>0x[0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|[Ii]nf\b|[Nn]a[Nn]\b)
  | (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`[^`]*`)
  | (?P<name>[a-zA-Z_][\w:]*|:+[a-zA-Z_][\w:]*)
  | (?P<end>\Z)
  | (?P<op>=~|!~|==|!=|<=|>=|[-+*/%^(){}\[\],=<>@:])
)""", re.X)
KEYWORDS = set("by without on ignoring group_left group_right bool offset and or unless atan2".split())
AGGREGATES = set("sum min max avg group stddev stdvar count count_values bottomk topk quantile limitk limit_ratio".split())
LEVELS = [{"or"}, {"and", "unless"}, {"==", "!=", "<=", "<", ">=", ">"}, {"+", "-"}, {"*", "/", "%", "atan2"}, {"^"}]


class PromError(ValueError):
    pass


class Node:
    """kind: number, string, metric (name, matchers, range, subquery), call (name, args, by), op (name, left, right)."""

    def __init__(self, kind, name="", args=(), **extra):
        self.kind, self.name, self.args = kind, name, list(args)
        self.range = self.by = self.without = self.offset = None
        self.matchers = []
        self.__dict__.update(extra)

    def walk(self, above=()):
        yield self, above
        for child in self.args:
            yield from child.walk((*above, self))


class PromQL:
    def __init__(self, text):
        self.tokens, at = [], 0
        while at < len(text):
            if not text[at:].strip():
                break
            match = WORD.match(text, at)
            if not match or match.end() == at:
                raise PromError(f"unreadable at `{text[at:at + 20].strip()}`")
            if match.lastgroup != "end":
                self.tokens.append((match.lastgroup, match.group(match.lastgroup)))
            at = match.end()
        self.at, self.depth = 0, 0

    def parse(self):
        node = self.binary(0)
        if self.at != len(self.tokens):
            raise PromError(f"unexpected `{self.tokens[self.at][1]}`")
        return node

    def peek(self):
        if self.at >= len(self.tokens):
            return None
        kind, value = self.tokens[self.at]
        return value.lower() if kind == "name" and value.lower() in KEYWORDS else value

    def take(self, value=None):
        if self.at >= len(self.tokens) or (value is not None and self.peek() != value):
            raise PromError(f"expected `{value}`" if value else "the expression ends too early")
        self.at += 1
        return self.tokens[self.at - 1]

    def binary(self, level):
        if level == len(LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() is not None and self.peek().lower() in LEVELS[level] and self.tokens[self.at][0] in ("op", "name"):
            name = self.take()[1].lower()
            if self.peek() == "bool":
                self.take()
            if self.peek() in ("on", "ignoring"):
                self.take()
                self.labels()
                if self.peek() in ("group_left", "group_right"):
                    self.take()
                    if self.peek() == "(":
                        self.labels()
            left = Node("op", name, [left, self.binary(level if name == "^" else level + 1)])
        return left

    def unary(self):
        if self.peek() in ("-", "+"):
            sign = self.take()[1]
            inner = self.unary()
            return Node("op", "*", [Node("number", value=Fraction(-1)), inner]) if sign == "-" else inner
        return self.postfix(self.primary())

    def labels(self):
        self.take("(")
        names = []
        while self.peek() != ")":
            names.append(self.take()[1].strip("\"'"))
            if self.peek() == ",":
                self.take()
        self.take(")")
        return names

    def primary(self):
        self.depth += 1
        if self.depth > 80:
            raise PromError("nested too deeply")
        kind, value = self.take()
        try:
            if value == "(":
                node = self.binary(0)
                self.take(")")
                return node
            if kind in ("number", "duration"):
                if kind == "duration":
                    return Node("number", value=seconds(value))
                return Node("number", value=Fraction(int(value, 16)) if value.startswith("0x") else Fraction(value) if value[0] not in "iInN" else Fraction(10 ** 300))
            if kind == "string":
                return Node("string", value)
            if value == "{":
                return self.selector("")
            if kind != "name":
                raise PromError(f"unexpected `{value}`")
            if value.lower() in AGGREGATES and self.peek() in ("(", "by", "without"):
                return self.aggregate(value.lower())
            if self.peek() == "(":
                self.take()
                args = []
                while self.peek() != ")":
                    args.append(self.binary(0))
                    if self.peek() == ",":
                        self.take()
                    elif self.peek() != ")":
                        raise PromError("expected `,` or `)`")
                self.take(")")
                return Node("call", value, args)
            if self.peek() == "{":
                self.take()
                return self.selector(value)
            return Node("metric", value)
        finally:
            self.depth -= 1

    def aggregate(self, name):
        node = Node("call", name, aggregate=True)
        for _ in range(2):
            if self.peek() in ("by", "without"):
                word = self.take()[1].lower()
                setattr(node, word, self.labels())
            elif self.peek() == "(" and not node.args:
                self.take()
                while self.peek() != ")":
                    node.args.append(self.binary(0))
                    if self.peek() == ",":
                        self.take()
                self.take(")")
        return node

    def selector(self, name):
        node = Node("metric", name)
        while self.peek() != "}":
            label = self.take()[1].strip("\"'")
            if self.peek() in ("=", "!=", "=~", "!~"):
                op = self.take()[1]
                value = self.take()[1][1:-1]
                if label == "__name__" and op == "=":
                    node.name = value
                node.matchers.append((label, op, value))
            elif not node.name:
                node.name = label  # {"metric.name"}: UTF-8 names in Prometheus 3
            if self.peek() == ",":
                self.take()
            elif self.peek() != "}":
                raise PromError("unreadable label matcher")
        self.take("}")
        return node

    def postfix(self, node):
        while self.peek() in ("[", "offset", "@"):
            word = self.take()[1].lower()
            if word == "[":
                size = self.window()
                if self.peek() == ":":
                    self.take()
                    if self.peek() != "]":
                        self.window()
                    self.take("]")
                    node = Node("subquery", "", [node], range=size)
                else:
                    self.take("]")
                    node.range = size
            elif word == "offset":
                if self.peek() == "-":
                    self.take()
                self.take()
                node.offset = True
            else:
                self.primary()
        return node

    def window(self):
        kind, value = self.take()
        if kind == "duration":
            return seconds(value)
        if kind == "number":
            return Fraction(value)
        raise PromError(f"`{value}` is not a duration")


def constant(node):
    """The value of an expression without metrics, or None."""
    if node.kind == "number":
        return node.value
    if node.kind == "op" and node.name in "+-*/":
        left, right = constant(node.args[0]), constant(node.args[1])
        if left is None or right is None or (node.name == "/" and right == 0):
            return None
        return {"+": left + right, "-": left - right, "*": left * right}[node.name] if node.name != "/" else left / right
    return None


# ---- what a rule file says

COUNTER_CALLS = {"rate", "irate", "increase"}
RESET_SAFE = COUNTER_CALLS | {"changes", "resets", "absent", "absent_over_time", "present_over_time", "count_over_time", "timestamp", "delta", "idelta", "deriv", "last_over_time", "max_over_time", "min_over_time", "avg_over_time",
                              "count", "group", "topk", "bottomk", "sum_over_time", "count_values", "xrate", "xincrease"}
GAUGE_NAME = re.compile(r"(?:^up$|_(?:info|ratio|percent|percentage|celsius|fahrenheit|temperature|utili[sz]ation|goroutines|in_use|in_flight|inflight|active|connections_current|pending|backlog|lag|free_bytes|avail_bytes|available_bytes|resident_memory_bytes|working_set_bytes|limit_bytes|size_bytes|capacity_bytes|timestamp_seconds|start_time_seconds|replicas|connections_active|open_connections|load(?:1|5|15))$"
                        r"|(?:^|_)(?:active|open|idle|busy|current|concurrent|connected|queued|running)_(?:connections|sessions|requests|clients|workers|threads|tasks|jobs|users)$|(?:^|_)queue_(?:length|depth|size)$|_in_progress$|_(?:used|free|available|reserved)_bytes$"
                        r"|^node_memory_\w+_bytes$|^node_filesystem_(?:avail|free|size)\w*$|^container_(?:memory_(?:usage_bytes|rss|cache|swap)|spec_\w+)$|^process_(?:open_fds|virtual_memory_bytes)$|^go_(?:goroutines|threads)$"
                        r"|^go_memstats_(?!\w*_total$)\w+$|^kube_(?!\w*_(?:total|bucket|count|sum)$)\w+$)")
EVENTS = re.compile(r"(?:errors?|fail(?:ures?|ed)|requests|timeouts?|exceptions|dropped|drops|restarts|retries|rejected|evict(?:ed|ions)|kills|crashes|panics|aborted|denied)_total$")
WIDE_LABEL = re.compile(r"^(?:user_?id|uid|user_?name|user|email|e?mail_address|phone|request_?id|trace_?id|span_?id|session_?id|correlation_?id|transaction_?id|order_?id|customer_?id|account_?id|message_?id|token|ip|ip_address|client_ip|remote_addr|user_agent|url|uri|full_path|raw_path|query|query_string|timestamp|uuid|guid|error_message|stack_?trace)$", re.I)


def urgent(rule):
    labels = rule.get("labels") if isinstance(rule.get("labels"), dict) else {}
    return any(str(v).lower() in ("page", "critical", "crit", "p1", "sev1") for k, v in labels.items() if "severity" in str(k) or "priority" in str(k))


class Audit:
    def __init__(self, report, root, added, slo=None, counts=None, period=2592000):
        self.report, self.root, self.added = report, Path(root), added
        self.slo, self.counts, self.period = slo, counts or {}, period
        self.recorded, self.declared, self.used, self.alerts = {}, {}, [], []
        self.unopened, self.scrape, self.unjudged = 0, None, {}
        self.names, self.dropped = set(), []

    def add(self, severity, rule, name, lines, number, message, evidence=""):
        if self.added is not None and number not in self.added.get(name, {}):
            self.dropped.append((severity, rule, name, number, message, evidence, lines))
            return
        self.report.add(severity, rule, name, number, message, evidence, lines)

    def rule_file(self, name, text, document):
        """Reads the groups of a Prometheus rule file or of a PrometheusRule object."""
        lines, found = text.splitlines(), 0
        spec = document.get("spec") if document.get("kind") == "PrometheusRule" else document
        groups = spec.get("groups") if isinstance(spec, dict) else None
        sets = [g.get("rules") for g in groups if isinstance(g, dict)] if isinstance(groups, list) else []
        rules = [r for rules in sets if isinstance(rules, list) for r in rules if isinstance(r, dict) and ("alert" in r or "record" in r)]
        for rule in rules:
            title = str(rule.get("alert") or rule.get("record"))
            line = rule.lines.get("alert", rule.lines.get("record", rule.line))
            try:
                tree = PromQL(str(rule.get("expr", ""))).parse()
            except (PromError, ValueError) as error:
                self.report.skip(f"{name}:{line}", f"{title}: not PromQL that this script reads ({error})")
                tree = None
            found += 1
            self.used.append((name, lines, rule, title, line, tree))
            if "record" in rule:
                self.recorded[title] = (name, line, tree)
        self.report.checked += bool(found)
        return found

    def rules(self):
        """Rules are judged when all files are read, because they refer to each other."""
        silent, hasty, self.astray = {}, {}, {}
        for name, lines, rule, title, line, tree in self.used:
            at = rule.lines.get("expr", line)
            if tree is not None:
                self.expression(name, lines, title, at, tree, "alert" in rule)
            if "alert" in rule:
                if level := self.waiting(rule, tree):
                    hasty.setdefault((name, level), (lines, line, []))[2].append(title)
                self.runbook(name, lines, rule, title, line, silent)
                if tree is not None:
                    self.threshold(name, lines, title, at, tree)
        for (name, file), (lines, line, anchors) in self.astray.items():
            self.add("MEDIUM", "dead-runbook", name, lines, line, f"{len(anchors)} runbook link(s) point to a heading that `{file}` does not have: {', '.join(anchors[:3])}{' ...' if len(anchors) > 3 else ''}. The reader lands at the top of the page.")
        for (name, level), (lines, line, titles) in hasty.items():
            self.add(level, "no-for", name, lines, line, f"{len(titles)} alert(s) look at one moment and have no `for`, so a single scrape sends a message: {', '.join(titles[:4])}{' ...' if len(titles) > 4 else ''}. Add `for: 5m`, or average over a longer range. A burn rate over an hour does not need it.")
        for (name, pages), (lines, line, titles) in silent.items():
            self.add("MEDIUM" if pages else "LOW", "no-runbook", name, lines, line, f"{len(titles)} alert(s){' that page someone' if pages else ''} have no runbook link: {', '.join(titles[:4])}{' ...' if len(titles) > 4 else ''}. Add a `runbook_url` annotation that says what to check first.")

    def expression(self, name, lines, title, at, tree, is_alert):
        seen = set()

        def once(severity, rule, key, message):
            if (rule, key) not in seen:
                seen.add((rule, key))
                self.add(severity, rule, name, lines, at, f"{title}: {message}")

        for node, above in tree.walk():
            calls = [a.name for a in above if a.kind == "call"]
            if node.kind == "call" and node.name in COUNTER_CALLS and node.args:
                inner = node.args[0]
                if inner.kind == "subquery" and any(n.kind == "call" and getattr(n, "aggregate", False) and not any(b.kind == "call" and b.name in COUNTER_CALLS for b in above_) for n, above_ in inner.walk()) and not any(n.kind == "call" and n.name in COUNTER_CALLS for n, _ in inner.walk()):
                    once("HIGH", "sum-before-rate", "s", f"`{node.name}` runs over an aggregate. When one instance restarts, the sum drops, and `{node.name}` reads that as a counter reset and reports a spike. Take the rate first: `sum({node.name}(...))`.")
                elif inner.kind == "metric":
                    self.counter_argument(once, node.name, inner)
            elif node.kind == "call" and node.name in ("delta", "idelta", "deriv", "predict_linear") and node.args and node.args[0].kind == "metric" and re.search(r"_total$", node.args[0].name) and node.name != "predict_linear":
                once("MEDIUM", "gauge-function-on-counter", node.args[0].name, f"`{node.name}` is for gauges. `{node.args[0].name}` is a counter, so a restart gives a large negative value. Use `increase` or `rate`.")
            elif node.kind == "call" and node.name == "histogram_quantile" and len(node.args) > 1:
                self.quantile(once, node.args[1])
            elif node.kind == "metric":
                if EVENTS.search(node.name) and node.range is None and is_alert and not set(calls) & RESET_SAFE and any(a.kind == "op" and a.name in (">", ">=", "<", "<=") for a in above) and "unless" not in [a.name for a in above] and not any(n.offset for n, _ in tree.walk()):
                    once("MEDIUM", "raw-counter", node.name, f"it compares the counter `{node.name}` itself. A counter only grows until a restart, so the alert fires once and stays, or goes quiet after a deploy. Use `increase({node.name}[5m])`.")
                if ":" in node.name and node.name not in self.recorded and self.recorded:
                    near = difflib.get_close_matches(node.name, self.recorded, 1, 0.8)
                    known_prefix = any(r.split(":")[0] == node.name.split(":")[0] and r.count(":") == node.name.count(":") for r in self.recorded)
                    if near or known_prefix:
                        once("MEDIUM", "unknown-recording-rule", node.name, f"no rule file here records `{node.name}`" + (f"; did you mean `{near[0]}`?" if near else "") + ". An alert on a series that does not exist never fires.")
        if not is_alert:
            grouped = {label for node, _ in tree.walk() if node.kind == "call" and node.by for label in node.by if WIDE_LABEL.match(label)}
            for label in sorted(grouped):
                once("MEDIUM", "high-cardinality", label, f"the recording rule keeps the label `{label}`, so it stores one series for each value. Drop it, or keep such detail in logs or traces.")

    def counter_argument(self, once, call, metric):
        kind, where = self.declared.get(metric.name) or (None, None)
        if kind == "gauge":
            once("HIGH", "rate-of-gauge", metric.name, f"`{call}` over `{metric.name}`, which is declared as a gauge in {where}. Every decrease counts as a counter reset, so the result is wrong. Use `delta`, `deriv`, or `avg_over_time`.")
        elif kind is None and GAUGE_NAME.search(metric.name) and not metric.name.endswith("_total"):
            once("MEDIUM", "rate-of-gauge", metric.name, f"`{call}` over `{metric.name}`, which is named like a gauge. If it can go down, the result is wrong. Use `delta`, `deriv`, or `avg_over_time`.")
        elif metric.name in self.recorded:
            tree = self.recorded[metric.name][2]
            if tree is not None and tree.kind == "call" and getattr(tree, "aggregate", False) and tree.name == "sum" and not any(n.kind == "call" and n.name in RESET_SAFE for n, _ in tree.walk()):
                once("HIGH", "sum-before-rate", metric.name, f"`{call}` over `{metric.name}`, which {self.recorded[metric.name][0]} records as a sum. When one instance restarts, the sum drops, and `{call}` reports a spike. Record `sum(rate(...))` instead.")
        if metric.range and self.scrape and metric.range < 2 * self.scrape:
            once("HIGH", "short-range", f"{metric.range}", f"`{call}(...[{span(metric.range)}])` with a scrape interval of {span(self.scrape)} sees fewer than two samples most of the time and returns nothing. Use at least four times the scrape interval.")

    @staticmethod
    def quantile(once, node):
        """Classic buckets need `le` until the quantile is taken. Native histograms have no buckets to lose."""
        while node.kind == "call" and not getattr(node, "aggregate", False) and node.args:
            node = node.args[0]
        buckets = [n for n, _ in node.walk() if n.kind == "metric" and n.name.endswith("_bucket")]
        if node.kind == "call" and buckets and ((node.by is not None and "le" not in node.by) or (node.without is not None and "le" in node.without) or (node.by is None and node.without is None)):
            once("HIGH", "quantile-without-le", buckets[0].name, f"`histogram_quantile` gets `{buckets[0].name}` without the `le` label, so it returns nothing. Keep it: `sum by (le, ...) (rate(...))`.")

    @staticmethod
    def waiting(rule, tree):
        """The severity for an alert without `for`, or None. One that already looks at minutes does not need it."""
        pause = rule.get("for")
        if tree is None or (pause and str(pause) not in ("0", "0s", "0m")):
            return None
        ranges = []
        for node, above in tree.walk():
            if node.kind == "metric":
                windows = [n.range for n in (node, *above) if n.range]
                recorded = re.search(r"(?:rate|increase)(\d+(?:ms|[smhdw]))", node.name)
                ranges.append(max(windows) if windows else seconds(recorded.group(1)) if recorded else 0)
        if not ranges or min(ranges) >= 300 or any(n.kind == "call" and n.name in ("absent", "changes", "resets") for n, _ in tree.walk()):
            return None
        return "MEDIUM" if pause is None and not min(ranges) and urgent(rule) else "LOW"  # `for: 0m` is somebody's decision

    def runbook(self, name, lines, rule, title, line, silent):
        notes = rule.get("annotations")
        notes = notes if isinstance(notes, dict) else {}
        key = next((k for k in notes if re.search(r"runbook|playbook", str(k), re.I)), None)
        value = str(notes.get(key) or "") if key else ""
        labels = rule.get("labels") if isinstance(rule.get("labels"), dict) else {}
        if not value and not any(re.search(r"runbook|https?://", str(v), re.I) for v in notes.values()):
            if str(labels.get("severity", "")).lower() in ("none", "info"):
                return
            entry = silent.setdefault((name, urgent(rule)), (lines, line, []))
            entry[2].append(title)
            return
        path = self.local_path(value)
        if path is None:
            self.unopened += value.startswith("http")
            return
        file, _, anchor = path.partition("#")
        candidates = [file.lstrip("/"), (PurePosixPath(name).parent / file).as_posix()]
        real = next((c for c in candidates if (self.root / c).exists()), None)
        at = notes.lines.get(key, line)
        if real is None:
            self.add("HIGH", "dead-runbook", name, lines, at, f"{title} points to the runbook `{file}`, which does not exist. Whoever is on call finds nothing.")
        elif anchor and real.endswith(".md"):
            text = apei_report.read_text(self.root / real) or ""
            if anchor.lower() not in headings(text):
                self.astray.setdefault((name, file), (lines, at, []))[2].append(f"`#{anchor}` ({title})")

    def local_path(self, value):
        """The path of a runbook that lies in this repository, or None."""
        if "{{" in value or "$" in value:
            return None
        if self.remote and (match := re.match(re.escape(self.remote) + r"/(?:blob|tree|raw)/[^/]+/(.+)$", value)):
            return match.group(1)
        return value if re.fullmatch(r"\.{0,2}/?[\w.@/-]+\.(?:md|adoc|rst|txt|html)(?:#[\w-]+)?", value) and "://" not in value else None

    # ---- burn rates in alert expressions

    def threshold(self, name, lines, title, at, tree):
        """Prints what an error ratio alert means for the budget, and whether it fires for the given counts."""
        parts = comparisons(tree)
        if parts is None:
            return
        words = []
        for part in flatten(parts):
            if part[0] == "cmp" and self.slo is not None:
                _, _, limit, window = part
                burn = limit / (1 - self.slo)
                share = burn * window / self.period
                words.append(f"{span(window)} over {percent(limit)} (burn rate {show(burn)}, {percent(share)} of the budget)")
                if limit >= 1 or share > 1:
                    self.add("HIGH", "alert-too-late", name, lines, at, f"{title}: {percent(limit)} errors over {span(window)} " + ("can never be exceeded." if limit >= 1 else f"means that {percent(share)} of the {span(self.period)} budget is gone before the alert can fire. Check the threshold: burn rate times {percent(1 - self.slo)}."))
        if self.slo is not None:
            verdict = decide(parts, self.counts) if self.counts else None
            state = "" if not self.counts else ": WOULD FIRE" if verdict else ": would not fire" if verdict is False else ": not judged, a window has no counts"
            self.alerts.append((verdict, f"  {title}{state}; " + ", ".join(words)))

    # ---- metrics in code

    def code(self, name, text):
        """Metric definitions with a label that has a value per user, request, or address."""
        found = python_metrics(text) if name.endswith(".py") else other_metrics(text)
        if found is None:
            return
        lines = text.splitlines()
        for kind, metric, labels, line in found:
            if metric and kind:
                full = metric if kind != "counter" or metric.endswith("_total") else metric + "_total"
                self.declared.setdefault(full, (kind, f"{name}:{line}"))
            wide = [label for label in labels if WIDE_LABEL.match(label)]
            if wide:
                self.add("MEDIUM", "high-cardinality", name, lines, line, f"The metric `{metric or '?'}` has the label `{wide[0]}`. Every new value is a new time series that stays in memory. Put it in a log line or a trace, and label by a small fixed set.")
        self.report.checked += bool(found)

    # ---- runbooks

    def runbook_page(self, name, text):
        """Commands in a runbook that name scripts, make targets, or npm scripts that are gone."""
        lines, fenced = text.splitlines(), None
        self.report.checked += 1
        for number, line in enumerate(lines, 1):
            fence = re.match(r"\s*(`{3,}|~{3,})(.*)", line)
            if fence:
                fenced = None if fenced is not None else fence.group(2).strip().lower().split(" ")[0]
                continue
            if fenced is not None:
                commands = [re.sub(r"^\s*[$#>]\s+", "", line).strip()] if fenced in ("", "sh", "bash", "shell", "console", "zsh", "shell-session") else []
            else:
                commands = [c.strip() for c in re.findall(r"`([^`]+)`", line)]
            for command in commands:
                for what, hard in self.missing(command, name):
                    self.add("HIGH" if hard else "MEDIUM", "stale-command", name, lines, number, f"The runbook says `{apei_report.one_line(command, 80)}`, but {what}. Someone finds that out during an outage.")

    def missing(self, command, name):
        """(what is gone, whether the command fails because of it). What cannot be judged goes to `unjudged`."""
        folder = PurePosixPath(name).parent
        if re.search(r"<[\w -]+>\S*/|\bcd\s", command) or not command.isascii():
            return
        runs = re.match(r"(?:sudo\s+)?(?:(?:ba|z)?sh|python3?|node|ruby|source|psql\s.*-f|kubectl\s+(?:apply|create|delete)\s.*-f)\s|\./", command)
        pattern = r"(?:^|\s)((?:\./)?[\w.@-]+(?:/[\w.@-]+)+\.(?:sh|bash|py|js|ts|rb|sql|ya?ml|json|tf))(?=[\s;|&]|$)"
        for path in re.findall(pattern, command) if runs else [command] if re.fullmatch(pattern, command) else []:
            plain = path.removeprefix("./")
            above = [folder, *folder.parents]  # a runbook may speak from any folder above it
            if any((self.root / a / plain).exists() for a in above):
                continue
            if runs and re.search(r"(?:^|/)(?:dist|build|out|target|node_modules|\.next|\.venv|venv)/", plain):
                self.unjudged.setdefault(name, []).append((command, "a build result, which is not in git"))
                continue
            if not any((self.root / a / plain.split("/")[0]).is_dir() for a in above):
                if runs:  # the script may belong to another repository, or lie on a server
                    self.unjudged.setdefault(name, []).append((command, f"no folder `{plain.split('/')[0]}` here" if "/" in plain else f"no `{plain}` here"))
                continue
            moved = [n for n in self.names if n.rsplit("/", 1)[-1] == plain.rsplit("/", 1)[-1]]
            yield f"`{plain}` does not exist" + (f" (there is {moved[0]})" if len(moved) == 1 else ""), bool(runs)
        if match := re.match(r"(?:sudo\s+)?make\s+([a-z][\w.-]*)(?=\s|$)", command):
            if self.targets is None:
                self.unjudged.setdefault(name, []).append((command, "no Makefile at the top of this repository"))
            elif match.group(1) not in self.targets:
                yield f"the Makefile has no target `{match.group(1)}`", True
        if match := re.match(r"(?:npm|pnpm)\s+run\s+([\w:.-]+)", command):
            if self.scripts is None:
                self.unjudged.setdefault(name, []).append((command, "no readable package.json here"))
            elif match.group(1) not in self.scripts:
                yield f"no package.json defines the script `{match.group(1)}`", True


def headings(text):
    found = set()
    for title in re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", text, re.M):
        found.add(re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", re.sub(r"[`*]", "", title).lower())))
    return found | {m.lower() for m in re.findall(r"(?:id|name)=[\"']([^\"']+)", text)}


def comparisons(tree):
    """("and"|"or", a, b) and ("cmp", op, limit, window) of an alert on error ratios, or None when it is something else."""
    if tree.kind == "call" and getattr(tree, "aggregate", False) and len(tree.args) == 1:
        tree = tree.args[0]  # max(ratio > limit) without (...), as sloth writes it
    if tree.kind != "op":
        return None
    if tree.name in ("and", "or"):
        left, right = comparisons(tree.args[0]), comparisons(tree.args[1])
        return (tree.name, left, right) if left and right else None
    if tree.name not in (">", ">="):
        return None
    limit, ratio = constant(tree.args[1]), tree.args[0]
    if limit is None or limit <= 0:
        return None
    scale = 1
    if ratio.kind == "op" and ratio.name == "*" and None not in (values := [constant(a) for a in ratio.args if constant(a) is not None]) and len(values) == 1 and values[0] in (1, 100):
        scale, ratio = values[0], next(a for a in ratio.args if constant(a) is None)
    limit = limit / scale
    windows, names = set(), []
    for node, _ in ratio.walk():
        if node.kind == "metric":
            names.append(node.name)
            recorded = re.search(r"(?:rate|increase|ratio|burn)_?(\d+(?:ms|[smhdw]))$", node.name)
            if node.range or recorded:
                windows.add(node.range or seconds(recorded.group(1)))
    share = (ratio.kind == "op" and ratio.name in ("/", "-")) or any(re.search(r"ratio|error.*per|burn", n) for n in names)
    if len(windows) != 1 or not share or limit > 1 or not re.search(r"err|fail|5\.\.|5xx|bad|ratio|burn|status|code", " ".join(names + [m[2] + m[0] for n, _ in ratio.walk() for m in n.matchers]), re.I):
        return None
    return ("cmp", tree.name, limit, windows.pop())


def flatten(parts):
    return [parts] if parts[0] == "cmp" else flatten(parts[1]) + flatten(parts[2])


def decide(parts, counts):
    """True or False, or None when a window has no counts."""
    if parts[0] == "cmp":
        _, op, limit, window = parts
        if window not in counts:
            return None
        bad, total = counts[window]
        return bool(total) and (Fraction(bad) / total > limit if op == ">" else Fraction(bad) / total >= limit)
    left, right = decide(parts[1], counts), decide(parts[2], counts)
    if parts[0] == "and":
        return False if left is False or right is False else None if None in (left, right) else True
    return True if left or right else None if None in (left, right) else False


# ---- metric definitions in source code

def python_metrics(text):
    if not re.search(r"\b(?:Counter|Gauge|Histogram|Summary)\s*\(", text) or "prometheus" not in text:
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if called in ("Counter", "Gauge", "Histogram", "Summary") and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                labels = next((k.value for k in node.keywords if k.arg == "labelnames"), node.args[2] if len(node.args) > 2 else None)
                names = [e.value for e in getattr(labels, "elts", []) if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                prefix = "_".join(k.value.value for word in ("namespace", "subsystem") for k in node.keywords if k.arg == word and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str))
                found.append((called.lower(), f"{prefix}_{node.args[0].value}" if prefix else node.args[0].value, names, node.lineno))
    return found


def other_metrics(text):
    """client_golang, prom-client, and the Ruby, Java, and Rust clients, by their usual spelling."""
    found = []
    for match in re.finditer(r"\b(?:prometheus|promauto|factory|promauto\.With\([\w.]+\))\.New(Counter|Gauge|Histogram|Summary)(Vec)?(?:Func)?\s*\(\s*(?:prometheus\.)?\w+Opts\s*\{(.*?)\}\s*(?:,\s*\[\]string\s*\{([^}]*)\})?", text, re.S):
        name = re.search(r"\bName:\s*\"([^\"]+)\"", match.group(3))
        prefix = [m.group(1) for word in ("Namespace", "Subsystem") if (m := re.search(word + r":\s*\"([^\"]+)\"", match.group(3)))]
        plain = not re.search(r"\b(?:Namespace|Subsystem):\s*[^\"\s]", match.group(3))
        found.append((match.group(1).lower() if plain else "", "_".join([*prefix, name.group(1)]) if name else "", re.findall(r"\"(\w+)\"", match.group(4) or ""), text.count("\n", 0, match.start()) + 1))
    for match in re.finditer(r"\bnew\s+(?:\w+\.)?(Counter|Gauge|Histogram|Summary)\s*(?:<[^>]*>)?\(\s*\{(.*?)\}\s*\)", text, re.S):
        name = re.search(r"\bname:\s*[\"'`]([^\"'`]+)", match.group(2))
        labels = re.search(r"\blabelNames:\s*\[([^\]]*)\]", match.group(2))
        if name:
            found.append((match.group(1).lower(), name.group(1), re.findall(r"[\"'`](\w+)[\"'`]", labels.group(1)) if labels else [], text.count("\n", 0, match.start()) + 1))
    for match in re.finditer(r"\b(Counter|Gauge|Histogram|Summary)\s*\.\s*(?:build|builder)\s*\((.*?)\)\s*[;]?\s*$|\bregister\s*\(\s*\"(\w+)\"[^;]*labelNames\(([^)]*)\)", text, re.S | re.M):
        labels = re.search(r"\.labelNames\(([^)]*)\)", text[match.start():match.start() + 600].split(";")[0])
        name = re.search(r"\.name\(\s*\"([^\"]+)\"", text[match.start():match.start() + 600].split(";")[0])
        if match.group(1) and name:
            found.append((match.group(1).lower(), name.group(1), re.findall(r"\"(\w+)\"", labels.group(1)) if labels else [], text.count("\n", 0, match.start()) + 1))
    return found


# ---- finding the files

def make_targets(root):
    """Target names, or None when there is no Makefile or it cannot be listed completely."""
    text = next((t for n in ("GNUmakefile", "makefile", "Makefile") if (t := apei_report.read_text(root / n)) is not None), None)
    if text is None or re.search(r"^[-s]?include\s|\$\(eval\b|^[^\t#\n]*%[^\n]*:", text, re.M):
        return None
    return {t for left in re.findall(r"^([^\s:=#][^:=#\n]*):(?!=)", text, re.M) for t in left.split()} | {t for right in re.findall(r"^\.PHONY\s*:(.*)$", text, re.M) for t in right.split()}


def npm_scripts(root, names):
    files = [n for n in names if n.rsplit("/", 1)[-1] == "package.json" and n.count("/") < 4]
    found = set()
    for name in files:
        try:
            found |= set(json.loads(apei_report.read_text(root / name) or "{}").get("scripts") or {})
        except (ValueError, AttributeError, TypeError, RecursionError):
            return None
    return found if files else None


def is_runbook(name):
    return name.lower().endswith((".md", ".mdx", ".adoc")) and bool(re.search(r"(?:^|/)(?:run-?books?|oncall|on-call)/", name, re.I) or re.search(r"run-?book", name.rsplit("/", 1)[-1], re.I)) and "template" not in name.rsplit("/", 1)[-1].lower()


READ = re.compile(r"\.(?:ya?ml|rules|mdx?|adoc|py|go|m?js|ts|java|kt|rb|sh)$|(?:^|/)(?:package\.json|[Mm]akefile|GNUmakefile)$")


def read_project(audit, report, root, chosen, exclude):
    """Reads rule files, runbooks, and metric definitions of a project folder and applies all rules."""
    names = apei_report.walk(root)
    audit.names = set(names)
    remote = re.search(r"github\.com[:/]+([\w.-]+/[\w.-]+?)(?:\.git)?\s*$", apei_report.git(root, "config", "--get", "remote.origin.url") or "")
    audit.remote = f"https://github.com/{remote.group(1)}" if remote else ""
    audit.targets, audit.scripts = make_targets(root), npm_scripts(root, names)
    inside = [n for n in names if chosen in (".", n) or n.startswith(chosen + "/")]
    inside = [n for n in inside if not (exclude and re.search(exclude, n))]
    if chosen == ".":
        inside = [n for n in inside if not re.search(r"(^|/)(testdata|test-data|fixtures?|__fixtures__)/", n)]
    pages, sources = [], []
    for name in inside:
        if name.endswith((".yml", ".yaml", ".rules")):
            text = apei_report.read_text(root / name)
            if text is None:
                continue
            if re.search(r"^[ \t]*scrape_interval:", text, re.M) and re.search(r"^scrape_configs:", text, re.M):
                if match := re.search(r"^global:\s*\n(?:\s+.*\n)*?\s+scrape_interval:\s*[\"']?(\w+)", text, re.M):
                    audit.scrape = max(audit.scrape or 0, seconds(match.group(1)))
            if not re.search(r"(?:^|[\s{\"'])(?:alert|record)[\"']?:\s", text) or not re.search(r"(?:^|[\s{,\"'])expr[\"']?:", text):
                continue
            try:
                for document in apei_yaml.load_all(text):
                    if isinstance(document, dict):
                        audit.rule_file(name, text, document)
            except apei_yaml.YamlError as error:
                template = re.search(r"\{\{-?\s*(?:\.|if|range|include|template|end|\$|with)", text)
                report.skip(name, f"{'a Helm template; render it with `helm template` first' if template else 'YAML'} ({error})")
        elif is_runbook(name):
            if any(f"{folder}/SKILL.md" in audit.names for folder in PurePosixPath(name).parents):
                report.skip(name, "part of an agent skill, so its commands belong to the repository where the skill is used", incomplete=False)
            else:
                pages.append(name)
        elif name.endswith((".py", ".go", ".js", ".ts", ".mjs", ".java", ".kt", ".rb")):
            sources.append(name)
    for name in sources:
        text = apei_report.read_text(root / name, 2_000_000)
        if text and re.search(r"prometheus|prom-client|promauto", text) and re.search(r"Counter|Gauge|Histogram|Summary", text):
            audit.code(name, text)
    audit.rules()
    for name in pages:
        audit.runbook_page(name, apei_report.read_text(root / name) or "")


def scan(args, report, slo, counts):
    path = Path(args.path)
    if not path.exists():
        report.skip(args.path, "no such file or folder")
        return report.finish(args)
    top = apei_report.git(path if path.is_dir() else path.parent, "rev-parse", "--show-toplevel")
    root = Path(top.strip()) if top else (path if path.is_dir() else path.parent)
    try:
        chosen = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        root, chosen = path if path.is_dir() else path.parent, "." if path.is_dir() else path.name
    added = None
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
    audit = Audit(report, root, added, slo, counts, seconds(args.window))
    read_project(audit, report, root, chosen, args.exclude)
    if args.base:
        def judge(folder):
            scratch = apei_report.Report("before")
            before = Audit(scratch, folder, {}, slo, counts, seconds(args.window))
            read_project(before, scratch, folder, chosen, args.exclude)
            return before.dropped
        base_tree.add_caused(report, root, args.base, audit.dropped, READ, judge)
    if audit.alerts:
        report.note(f"Error ratio alerts against {percent(slo)} over {args.window}:")
        report.notes += [text for _, text in audit.alerts[:40]]
        if any(verdict is None for verdict, _ in audit.alerts) and counts:
            report.skip("--at", "an alert needs a window that was not given")
    elif counts:
        report.skip("--at", "no alert compares an error ratio over one window with a fixed number")
    for name, commands in audit.unjudged.items():
        shown = "; ".join(f"`{apei_report.one_line(command, 60)}`: {why}" for command, why in commands[:3])
        report.skip(name, f"{len(commands)} command(s) not compared with this repository ({shown}{'; ...' if len(commands) > 3 else ''})", incomplete=False)
    if audit.unopened:
        report.note(f"{audit.unopened} runbook link(s) lead to other sites and were not opened.")
    if any(verdict for verdict, _ in audit.alerts):
        report.code = lambda strict=False: 1  # an alert that fires counts like a HIGH finding
    return report.finish(args)


# ---- the calculators

def budget(args):
    slo, window = objective(args.slo), seconds(args.window)
    elapsed = seconds(args.elapsed) if args.elapsed else window
    if elapsed > window or elapsed <= 0:
        raise ValueError("--elapsed must lie within --window")
    print(f"Objective {percent(slo)} over {args.window}: {percent(1 - slo)} may fail, which is {span((1 - slo) * window)} of full outage.")
    if args.bad is None:
        return 0
    if args.total is None:
        spent, passed = seconds(args.bad), elapsed
        allowed = (1 - slo) * window
        print(f"Bad time {span(spent)} of {span(allowed)}: {percent(spent / allowed)} of the budget is used.")
        used, rate = spent / allowed, spent / passed / (1 - slo)
    else:
        bad, total = Fraction(args.bad), Fraction(args.total)
        if total <= 0 or bad < 0 or bad > total:
            raise ValueError("--total must be positive, and --bad between 0 and --total")
        expected = total * window / elapsed
        allowed = (1 - slo) * expected
        used, rate = bad / allowed, burn_rate(slo, bad, total)
        print(f"Bad {show(bad)} of {show(total)} events ({percent(bad / total)})" + (f" in {args.elapsed}" if args.elapsed else "") + f". At this traffic the budget is {show(allowed)} bad events for {args.window}.")
        print(f"Used: {percent(used)} of the budget.")
    print(f"Burn rate: {show(rate)} (1 uses the budget up exactly at the end of the window).")
    if used >= 1:
        print("The budget is spent.")
        return 1
    if rate > 1:
        print(f"At this rate it is gone in {span((1 - used) * window / rate)}, before the window ends.")
    return 0


def burn(args):
    slo, window, counts = objective(args.slo), seconds(args.window), parse_counts(args.at)
    fires, missing = False, False
    for size in sorted(counts):
        bad, total = counts[size]
        if not total:
            print(f"{span(size)}: no events, so there is no error rate")
            continue
        rate = burn_rate(slo, bad, total)
        print(f"{span(size)}: {bad} of {total} failed ({percent(Fraction(bad, total))}), burn rate {show(rate)}, {percent(rate * size / window)} of the {args.window} budget spent in this window")
    print()
    alerts = [(severity, long, short, needed_burn(share, seconds(long), window), share) for severity, long, short, share in WORKBOOK]
    if args.rule:
        alerts = []
        for text in args.rule:
            long, short, rate = text.split(",")
            alerts.append(("rule", long, short, Fraction(rate), Fraction(rate) * seconds(long) / window))
    for severity, long, short, rate, share in alerts:
        limit = rate * (1 - slo)
        head = f"{severity:<6} {long}/{short} burn rate {show(rate)} (over {percent(limit)}, {percent(share)} of the budget)"
        if limit >= 1:
            print(f"{head}: can never fire, because the error rate cannot exceed 100%")
            continue
        sizes = [seconds(long), seconds(short)]
        if any(s not in counts for s in sizes):
            print(f"{head}: not judged, give --at for {' and '.join(t for t, s in zip((long, short), sizes) if s not in counts)}")
            missing = True
            continue
        over = [bool(counts[s][1]) and Fraction(counts[s][0], counts[s][1]) > limit for s in sizes]
        fires = fires or all(over)
        print(f"{head}: " + ("FIRES" if all(over) else "does not fire" + (f" ({long} is over, but {short} has recovered)" if over[0] else f" ({short} is over, but not yet {long})" if over[1] else "")))
        total = counts[sizes[0]][1]
        if total and Fraction(1, total) > limit:
            print(f"       With {total} events in {long}, a single failure fires this alert. Use a longer window, combine services, or add synthetic traffic.")
    if window != 2592000 and not args.rule:
        print(f"\nThe well-known 14.4, 6, and 1 hold for 30 days. For {args.window} the same shares of the budget need the rates above.")
    return 1 if fires else 2 if missing or not counts else 0


def parse_counts(values):
    counts = {}
    for text in values or []:
        match = re.fullmatch(r"(\w+)=(\d+)/(\d+)", text)
        if not match or int(match.group(2)) > int(match.group(3)):
            raise ValueError(f"--at needs WINDOW=BAD/TOTAL, for example 1h=180/24000: {text}")
        counts[seconds(match.group(1))] = (int(match.group(2)), int(match.group(3)))
    return counts


def main():
    argv = sys.argv[1:]
    if argv[:1] in (["budget"], ["burn"]):
        parser = argparse.ArgumentParser(prog=f"check_slo.py {argv[0]}", description="How much of the error budget is used." if argv[0] == "budget" else "Burn rates for given counts, and which multiwindow alerts fire.")
        parser.add_argument("--slo", required=True, help="objective in percent, for example 99.9")
        parser.add_argument("--window", default="30d", help="SLO window (default: 30d)")
        if argv[0] == "budget":
            parser.add_argument("--bad", help="failed events, or bad time such as 12m when there is no --total")
            parser.add_argument("--total", help="all events")
            parser.add_argument("--elapsed", help="how much of the window has passed (default: all of it)")
        else:
            parser.add_argument("--at", action="append", metavar="WINDOW=BAD/TOTAL", help="failed and total events in a window; once for each window")
            parser.add_argument("--rule", action="append", metavar="LONG,SHORT,RATE", help="judge this alert instead of the three from the SRE workbook, for example 1h,5m,14.4")
        args = parser.parse_args(argv[1:])
        try:
            return budget(args) if argv[0] == "budget" else burn(args)
        except (ValueError, ZeroDivisionError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    parser = argparse.ArgumentParser(description="Checks Prometheus alert and recording rules, metric labels in code, and the commands in runbooks. `check_slo.py budget --help` and `check_slo.py burn --help` do the arithmetic.")
    parser.add_argument("path", nargs="?", default=".", help="project, folder, or file (default: .)")
    parser.add_argument("--base", help="report findings on lines added since this branch or commit, and HIGH ones that the change causes on older lines")
    parser.add_argument("--slo", help="objective in percent; explains every error ratio alert in terms of the budget")
    parser.add_argument("--window", default="30d", help="SLO window (default: 30d)")
    parser.add_argument("--at", action="append", metavar="WINDOW=BAD/TOTAL", help="with --slo: failed and total events in a window, to see which alerts would fire")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("slo-check")
    try:
        slo, counts = objective(args.slo) if args.slo else None, parse_counts(args.at)
        seconds(args.window)
        if counts and slo is None:
            raise ValueError("--at needs --slo")
    except ValueError as error:
        parser.error(str(error))
    return scan(args, report, slo, counts)


if __name__ == "__main__":
    apei_report.run(main)
