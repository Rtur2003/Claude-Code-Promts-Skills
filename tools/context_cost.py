#!/usr/bin/env python3
"""Counts what each plugin adds to every session, keeps the table in docs/context-cost.md, and enforces a budget.

    context_cost.py           update the table
    context_cost.py --check   write nothing; exit 1 if the table is out of date or a plugin is over its budget (CI, tests)

Claude Code puts the name, `description`, and `when_to_use` of each skill and agent into every session
(https://code.claude.com/docs/en/plugins/measure), at most 1,536 characters per skill
(https://code.claude.com/docs/en/skills#skill-descriptions-are-cut-short). A skill with
`disable-model-invocation: true` is not listed. Tokens are an estimate: characters divided by four. On 24 December
2026 that was within 2% of `claude plugin details` (2.1.358) for the five plugins that existed then.
Standard library only.
"""

import argparse
import sys
from pathlib import Path

from library import ROOT, between, plugins, put

# Estimated tokens a plugin may add to every session. Raise a number only on purpose: every user pays it on every turn.
BUDGET = {"apei": 1500}
PACK_BUDGET = 600
DESCRIPTION_LIMIT = 1536
CHARACTERS_PER_TOKEN = 4
PAGE = "docs/context-cost.md"


def listed(plugin, component):
    """Characters of one entry, in the form `- plugin:name: description`. 0 when Claude never sees it."""
    if component.field("disable-model-invocation").lower() == "true":
        return 0
    text = " ".join(filter(None, (component.field("description"), component.field("when_to_use"))))
    if component.kind == "skill":
        text = text[:DESCRIPTION_LIMIT]
    return len(f"- {plugin.name}:{component.name}: {text}")


def tokens(characters):
    return round(characters / CHARACTERS_PER_TOKEN)


def measure(everything):
    rows = []
    for plugin in everything:
        skills = sum(listed(plugin, skill) for skill in plugin.skills)
        agents = sum(listed(plugin, agent) for agent in plugin.agents)
        budget = BUDGET.get(plugin.name, PACK_BUDGET)
        rows.append((plugin.name, len(plugin.skills), len(plugin.agents), skills, agents, tokens(skills + agents), budget))
    return rows


def table(rows):
    lines = ["| Plugin | Skills | Agents | Characters | Tokens per session (estimate) | Budget |", "|---|---|---|---|---|---|"]
    lines += [f"| `{name}` | {skills} | {agents} | {a + b:,} | {cost:,} | {budget:,} |"
              for name, skills, agents, a, b, cost, budget in rows if skills or agents]
    skill_characters = sum(row[3] for row in rows)
    total = sum(row[3] + row[4] for row in rows)
    lines.append(f"| **Everything (`apei-all`)** | {sum(r[1] for r in rows)} | {sum(r[2] for r in rows)} | {total:,} | {tokens(total):,} | |")
    share = [f"{tokens(skill_characters) / (window / 100):.0%} of the list of a {window:,}-token model" for window in (200_000, 1_000_000)]
    lines += ["", f"All skills together take about {tokens(skill_characters):,} tokens in the skill list. That is {share[0]}, and {share[1]}."]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if the table is out of date or a budget is exceeded")
    parser.add_argument("--root", type=Path, default=ROOT, help="library folder (default: this one)")
    args = parser.parse_args(argv)
    root, stale = args.root.resolve(), []
    try:
        everything = plugins(root)
        broken = [item for plugin in everything for item in plugin.skills + plugin.agents if item.problem]
        rows = measure(everything)
        page = root / PAGE
        put(page, between(page.read_text(encoding="utf-8"), "context-cost", table(rows)), args.check, stale, root)
    except (OSError, ValueError) as error:
        print(f"NOT CHECKED: {type(error).__name__}: {error}")
        return 2
    for name, skills, agents, a, b, cost, budget in rows:
        print(f"{name:16} {cost:6,} of {budget:,} tokens" + ("   OVER BUDGET: shorten descriptions, or split the plugin" if cost > budget else ""))
    for item in broken:
        print(f"NOT CHECKED: {item.path.relative_to(root).as_posix()}: {item.problem}")
    for name in stale:
        print(("out of date: " if args.check else "updated: ") + name)
    if any(row[5] > row[6] for row in rows) or (args.check and stale):
        return 1
    return 2 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
