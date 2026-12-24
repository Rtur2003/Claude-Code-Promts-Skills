"""Turns the result files of other tools into result lines: {"case", "variant", "run", "score", "cost_usd", "seconds"}.

- `benchmark.json` of Anthropic's skill-creator (references/schemas.md of that skill): runs[].configuration, result.pass_rate
- `aggregate-result.json` of `claude plugin eval` (https://code.claude.com/docs/en/plugin-evals#json-result): cases[].arms
Read on 24 December 2026. `/eval-builder` keeps its files under .claude/code-review/eval/, and their format is not documented.
"""


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def benchmark(data):
    rows = []
    for run in data["runs"]:
        result = run.get("result") if isinstance(run.get("result"), dict) else {}
        score = number(result.get("pass_rate"))
        name = run.get("eval_id", run.get("eval_name"))
        row = {"case": f"{name} {run['eval_name']}" if run.get("eval_name") and str(run["eval_name"]) != str(name) else str(name), "variant": str(run.get("configuration", "all")), "run": run.get("run_number", 1)}
        rows.append({**row, **({"score": score} if score is not None else {"pass": "unknown"}), **({"seconds": result["time_seconds"]} if number(result.get("time_seconds")) is not None else {})})
    return rows


def plugin_eval(data):
    rows = []
    for case in data["cases"]:
        name, arms, whole = str(case.get("name")), case.get("arms") or {}, case.get("aggregates") or {}
        scored = [(arm, n, run) for arm in ("with", "without") for n, run in enumerate(arms.get(arm) or [], 1) if isinstance(run, dict)]
        if scored and all(number(run.get("score")) is not None or run.get("error") or run.get("aborted") for _, _, run in scored):
            for arm, n, run in scored:
                row = {"case": name, "variant": arm, "run": n}
                rows.append({**row, "pass": "unknown"} if run.get("skippedPaidGraders") else {**row, "score": number(run.get("score")) or 0})
        elif number(whole.get("score")) is not None:  # only the means of the case are there
            rows.append({"case": name, "variant": "with", "score": whole["score"]})
            if number(whole.get("delta")) is not None:
                rows.append({"case": name, "variant": "without", "score": round(whole["score"] - whole["delta"], 9)})
    return rows


def rows_of(data):
    """(rows, name of the format), or (None, "") when the document is none of the known formats."""
    if isinstance(data, dict) and isinstance(data.get("runs"), list) and data["runs"] and all(isinstance(r, dict) and "configuration" in r for r in data["runs"]):
        return benchmark(data), "skill-creator benchmark"
    if isinstance(data, dict) and isinstance(data.get("cases"), list) and any(isinstance(c, dict) and ("arms" in c or "aggregates" in c) for c in data["cases"]):
        return plugin_eval({**data, "cases": [c for c in data["cases"] if isinstance(c, dict)]}), "claude plugin eval" + ("" if any((c.get("arms") or {}).get("with") for c in data["cases"] if isinstance(c, dict)) else " (only the mean score of each case)") + (f", which stopped early ({data.get('partialReason')})" if data.get("partial") else "")
    return None, ""
