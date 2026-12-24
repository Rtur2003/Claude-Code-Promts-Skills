#!/usr/bin/env python3
"""Deterministic structural audit for the prompt library.

    audit.py [repository | prompts/english | one-file.md] [--json] [--strict]

Findings are errors. Warnings mark wording that costs tokens or makes current models
worse; they need a human look and fail the run only with --strict.

Exit code: 0 = no findings, 1 = findings (with --strict also warnings),
2 = nothing could be audited, or the audit stopped on an error.
"""

import argparse
import json
import re
import sys
from pathlib import Path


# https://platform.claude.com/docs/en/about-claude/model-deprecations (checked 2026-12-24)
RETIRED_IDS = (
    "claude-1",
    "claude-2",
    "claude-instant",
    "claude-3-",
    "claude-opus-4-0",
    "claude-opus-4-1",
    "claude-opus-4-2025",
    "claude-sonnet-4-0",
    "claude-sonnet-4-2025",
    "claude-sonnet-4-5",
    "gpt-4o",
)

# Still answers today, so it is a warning, with the date it stops.
DEPRECATED_IDS = {"claude-opus-4-5": "retires on 2027-01-22"}

VAGUE_PHRASES = (
    "consider the trade-offs",
    "ensure quality",
    "use best practices",
    "handle appropriately",
)


# Every limit is generous on purpose: a warning should be worth reading.
MAX_EMPHASIS = 4         # all-caps orders in prose
MAX_FENCE_SHARE = 0.6    # of the non-blank lines
MIN_FENCED_LINES = 60    # below this, one example can be most of a short prompt
MAX_CHECKBOXES = 14
MAX_BARE_RULES = 4       # "Never X." with nothing that says why
MAX_REMEMBER_WORDS = 90

EMPHASIS = re.compile(r"\b(?:MUST(?: NOT)?|NEVER|ALWAYS|CRITICAL|IMPORTANT|MANDATORY|DO NOT|DON'T)\b")
BARE_RULE = re.compile(r"^(?:[-*+]|\d+\.)\s+\W*(?:never|always|do not|don't)\b", re.I)
REASON = re.compile(
    r"\b(?:because|since|so that|so|otherwise|or|unless|until|except|if|when|where|before|after|use|instead|which|that|it|they|this)\b|[:;(]|\w\. \w",
    re.I,
)
# A sentence that argues against the pattern, or quotes it, is not an instruction to do it.
AGAINST = re.compile(
    r"\b(?:don['’]t|do not|does nothing|adds nothing|never|avoid|instead of|not ask|no longer|"
    r"useless|harmful|delete|remove|drop|refus\w+|warns?|wrong|bad)\b",
    re.I,
)
WORDING = (
    (
        re.compile(r"\b(?:think|reason|work)(?: \w+){0,2} step[- ]by[- ]step\b|\btake a deep breath\b|\bthink (?:very |really )?hard(?:er)?\b", re.I),
        "asks the model to think step by step; current models do, and effort controls how much",
    ),
    (
        re.compile(r"\b(?:double|triple)[- ]check\b|\bcheck (?:your (?:work|answer)|everything) (?:again|twice)\b", re.I),
        "asks for a second look without saying what to run; name the command or the check",
    ),
    (
        re.compile(r"\balways (?:use|spawn|start|launch|delegate to)\b.{0,40}\b(?:sub-?agents?|agents)\b|\bdelegate (?:everything|all)\b", re.I),
        "orders delegation in every case; say for which work it pays off",
    ),
    (
        re.compile(r"<thinking>|\b(?:show|write out|print|include|explain) your (?:full |complete |entire )?(?:reasoning|chain of thought|thought process)\b", re.I),
        "asks for the reasoning in the answer; current Claude models can refuse that. Ask for a short explanation",
    ),
    (
        re.compile(r"\b(?:at most|no more than|under|fewer than|less than|maximum(?: of)?|max\.?|≤|<=) ?\d+ words\b", re.I),
        "limits the answer by a word count; say who reads it and what it must contain",
    ),
    (
        re.compile(r"\b(?:be (?:very |extremely )?thorough|make sure to be|high-quality,? (?:clean )?code|clean and maintainable|follow (?:industry )?best practices|as appropriate|in a robust way)\b", re.I),
        "says nothing that can be checked; name the decision, tool, or limit",
    ),
)


def prose_lines(text: str) -> tuple[list[tuple[int, str]], int, int]:
    """Lines outside code fences, the number of fenced lines, and of all non-blank lines."""
    prose, fenced, total, fence = [], 0, 0, ""
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            total += 1
        marker = re.match(r"\s*(`{3,}|~{3,})", line)
        if fence:
            fenced += bool(line.strip())
            if marker and marker.group(1).startswith(fence) and line.strip() == marker.group(1):
                fence = ""
        elif marker:
            fence = marker.group(1)
            fenced += 1
        else:
            prose.append((number, line))
    return prose, fenced, total


def warnings_for(text: str) -> list[str]:
    """Wording that a person should look at. Counts leave out code and template fences."""
    prose, fenced, total = prose_lines(text)
    found = []

    emphasis = sum(len(EMPHASIS.findall(re.sub(r"`[^`]*`", "", line))) for _, line in prose)
    if emphasis > MAX_EMPHASIS:
        found.append(f"{emphasis} all-caps orders; emphasis everywhere makes a model over-apply the rule")
    if fenced >= MIN_FENCED_LINES and fenced > MAX_FENCE_SHARE * total:
        found.append(f"{fenced} of {total} lines are code or templates; keep what the reader can't write alone")
    boxes = len(re.findall(r"^\s*[-*+] \[[ xX]\]", text, re.MULTILINE))
    if boxes > MAX_CHECKBOXES:
        found.append(f"{boxes} checkboxes; keep the ones that decide something")

    bare = [n for n, line in prose if BARE_RULE.match(line.strip()) and not REASON.search(BARE_RULE.sub("", line.strip()))]
    if len(bare) > MAX_BARE_RULES:
        found.append(f"{len(bare)} rules without a reason (first in line {bare[0]}); a reason lets the model judge new cases")

    for number, line in prose:
        plain = re.sub(r"[\"“][^\"”]*[\"”]", "", line)  # quoted text is an example
        for pattern, message in WORDING:
            hit = pattern.search(plain)
            if hit and not AGAINST.search(plain):
                found.append(f"line {number}: \"{hit.group(0)}\" {message}")

    remember = re.search(r"^## Remember\s*$(.*)\Z", text, re.MULTILINE | re.DOTALL)
    if remember:
        words = len(re.findall(r"\w+", remember.group(1)))
        if words > MAX_REMEMBER_WORDS:
            found.append(f"Remember has {words} words; it should hold the one thing to keep, not the prompt again")

    for number, line in enumerate(text.splitlines(), start=1):
        for model_id, note in DEPRECATED_IDS.items():
            if model_id in line.lower() and not re.search(r"retire|legacy|deprecated", line, re.I):
                found.append(f"line {number} uses a deprecated model: {model_id} {note}")
    return found


def retired_models(text: str) -> list[str]:
    """Retired IDs are allowed on a line, or under a heading, that says they are retired."""
    findings = []
    heading = ""
    for line_number, line in enumerate(text.splitlines(), start=1):
        lower_line = line.lower()
        if line.startswith("#"):
            heading = lower_line
        if re.search(r"retired|legacy|deprecated", lower_line + heading):
            continue
        for model_id in RETIRED_IDS:
            if model_id in lower_line:
                findings.append(
                    f"line {line_number} presents retired model identifier: {model_id}"
                )
    return findings


def findings_for(path: Path, repo_root: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    findings: list[str] = []

    if "workflows" in path.parts:
        return retired_models(text)

    if re.search(
        r"compatibility stub|archived prompt|use .*archive|^# Deprecated:",
        text,
        re.I | re.MULTILINE,
    ):
        return findings

    if "## Role" not in text:
        findings.append("missing ## Role")
    if not re.search(
        r"^## .*?(Protocol|Core Loop|Workflow|Process|Cycle)",
        text,
        re.MULTILINE,
    ):
        findings.append("missing a protocol heading")
    if not re.search(
        r"^#{2,3} .*?(Phase|Phases|Protocol|Core Loop|Workflow|Process|Cycle|Loop|Steps)",
        text,
        re.MULTILINE,
    ):
        findings.append("missing ## Phase(s)")
    if "## Remember" not in text:
        findings.append("missing ## Remember")
    else:
        headings = re.findall(r"^## (.+)$", text, re.MULTILINE)
        if headings[-1] != "Remember":
            findings.append("## Remember is not the final ## heading")

    if path.parent.name == "agents":
        if "**Use this when:**" not in text:
            findings.append("agent prompt missing **Use this when:**")
        skip_match = re.search(r"\*\*Skip to:\*\*\s*(.+)", text)
        if not skip_match:
            findings.append("agent prompt missing **Skip to:**")
        elif len(re.findall(r"\[[^\]]+\]\([^)]+\)", skip_match.group(1))) < 3:
            findings.append("**Skip to:** should contain 3–5 real links")

    lower = text.lower()
    for phrase in VAGUE_PHRASES:
        if phrase in lower:
            findings.append(f"vague advice phrase: {phrase}")

    findings.extend(retired_models(text))

    if path.name not in {"claude-agent-system-prompt.md", "quick-reference-prompt.md"}:
        relative = path.relative_to(repo_root).as_posix()
        agent_index = (repo_root / "prompts/english/agents/INDEX.md").read_text(
            encoding="utf-8"
        )
        global_index = (repo_root / "prompts/english/INDEX.md").read_text(
            encoding="utf-8"
        )
        name = path.name
        if name not in agent_index and name not in global_index:
            findings.append(f"prompt is not named in either prompt index: {relative}")

    return findings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("target", nargs="?", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="fail on warnings too")
    args = parser.parse_args()

    target = Path(args.target).resolve()
    if not target.exists():
        print(f"error: {args.target} does not exist", file=sys.stderr)
        return 2
    if (target / "prompts" / "english").is_dir():
        target = target / "prompts" / "english"
    repo_root = target
    while not (repo_root / "prompts").exists() and repo_root != repo_root.parent:
        repo_root = repo_root.parent
    if not (repo_root / "prompts").exists():
        repo_root = target if target.is_dir() else target.parent

    if target.is_dir():
        candidates = []
        for relative_dir in (
            "agents",
            "project-types",
            "base",
            "workflows",
        ):
            directory = target / relative_dir
            if directory.exists():
                candidates.extend(directory.rglob("*.md"))
        files = sorted(p for p in candidates if "archive" not in p.parts)
    else:
        files = [target]
    files = [p for p in files if p.name != "INDEX.md"]
    if not files:
        print(f"error: no prompts found under {target}; nothing was audited", file=sys.stderr)
        return 2
    results, warnings = {}, {}
    for path in files:
        if local := findings_for(path, repo_root):
            results[path.as_posix()] = local
        if local := warnings_for(path.read_text(encoding="utf-8")):
            warnings[path.as_posix()] = local

    if args.json:
        print(json.dumps({"audited": len(files), "findings": results, "warnings": warnings}, indent=2))
    else:
        for path in sorted({*results, *warnings}):
            print(path)
            for finding in results.get(path, []):
                print(f"  - {finding}")
            for warning in warnings.get(path, []):
                print(f"  ~ {warning}")
        if not results:
            print(f"clean: {len(files)} files passed the structure, metadata, and catalog checks")
        if warnings:
            count = sum(map(len, warnings.values()))
            print(f"{count} warnings in {len(warnings)} files: wording to look at, not errors")

    return 1 if results or (args.strict and warnings) else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except Exception as error:  # Python would answer with exit code 1, which means "findings" here
        print(f"error: the audit stopped, so nothing is certain: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(2)
