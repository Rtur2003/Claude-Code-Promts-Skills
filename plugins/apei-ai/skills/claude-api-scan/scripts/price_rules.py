"""Compares prices that a project writes down for Claude models with the price page.

Used by scan_api.py. A price may be stated per token, per thousand, or per million, in dollars or cents, and with one
factor for the whole row (batch, fast mode, US-only). Only a row that fits none of these is reported.
"""

import re

COMMON = (1, 1e-3, 1e-6, 100)  # units far enough apart to name the one that a wrong row uses
SCALES = (1, 1e-3, 1e-6, 100, 1e-1, 1e-4)
FACTORS = (1, 0.5, 1.1, 2, 0.55)
INPUT = re.compile(r"(?:base_?)?(?:input|prompt|in)(?:_?(?:cost|price|rate|usd|tokens?|per_?\w+|_?mtok|1?[mk]))*", re.I)
OUTPUT = re.compile(r"(?:output|completion|out)(?:_?(?:cost|price|rate|usd|tokens?|per_?\w+|_?mtok|1?[mk]))*", re.I)
READ = re.compile(r"(?:(?:cached?_?(?:input_?)?(?:read|hit)s?|cached(?:_?input)?)(?:_?input)?|input_?cache_?read)(?:_?(?:tokens?|cost|price|rate|per_?\w+|_?mtok|1?[mk]))*", re.I)


def number(value):
    return value.value if value is not None and value.kind == "num" and value.value > 0 else None


def row(value):
    """(input, output, cache read) of `{"input": 5, "output": 25}` or `(5.0, 25.0)`, or None."""
    if value.kind == "list" and len(value.value) == 2:
        pair = [number(v) for v in value.value]
        return (*pair, None) if None not in pair and pair[1] > pair[0] else None
    if value.kind != "dict":
        return None
    found = {}
    for name, pattern in (("in", INPUT), ("out", OUTPUT), ("read", READ)):
        hits = [number(v) for k, v in value.value.items() if isinstance(k, str) and pattern.fullmatch(k.replace("-", "_"))]
        found[name] = hits[0] if len(hits) == 1 else None
    return (found["in"], found["out"], found["read"]) if found["in"] and found["out"] else None


def close(a, b):
    return abs(a - b) <= 1e-6 * max(abs(a), abs(b))


def difference(stated, official):
    """None when the row fits the page, else (stated input, output, read) in dollars per million tokens."""
    best = None
    for prices in official:
        for scale in SCALES:
            for factor in FACTORS:
                if close(stated[0], prices[0] * scale * factor) and close(stated[1], prices[4] * scale * factor):
                    if stated[2] is None or close(stated[2], prices[3] * scale * factor):
                        return None
                    return tuple(round(v / scale, 6) for v in stated)
            if scale not in COMMON:
                continue
            distance = max(stated[0] / prices[0] / scale, prices[0] * scale / stated[0]) + max(stated[1] / prices[4] / scale, prices[4] * scale / stated[1])
            if best is None or distance < best[0]:
                best = distance, scale
    if best[0] > 40:
        return None  # other units, or not a price at all
    return tuple(None if v is None else round(v / best[1], 6) for v in stated)


def rows_of(value):
    """[(model text, line, row)] in `{"claude-...": {...}}`."""
    if value.kind != "dict":
        return
    for key, held in value.value.items():
        if isinstance(key, str) and "claude-" in key:
            prices = row(held)
            if prices:
                yield key, held.line, prices


def money(value):
    return f"${value:g}"
