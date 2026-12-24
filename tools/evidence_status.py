#!/usr/bin/env python3
"""Lists for every skill how it was measured, taken from its own SKILL.md, in docs/evidence-status.md.

    evidence_status.py           update the table
    evidence_status.py --check   write nothing; exit 1 if the table is out of date (CI, tests)

The result column quotes the start of the Measured note word for word, so that no number is typed twice. A note is
a `## Measured` section, or text from a sentence that starts with "Measured on". No note means "not measured".
Standard library only.
"""

import argparse
import re
import sys
from pathlib import Path

from library import ROOT, between, plugins, put

PAGE = "docs/evidence-status.md"
DATE = re.compile(r"\b(\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4})\b")
LENGTH = 450
# Their note reports formulas, simulations, or made-up data, not projects of other people. Move a name out when that changes.
MADE_UP = {"agent-eval", "experiment-check", "flaky-check", "long-run", "rubric-check", "session-cost"}


def note(text):
    """The paragraphs of the Measured note, or []."""
    body = text.split("\n---\n", 1)[-1]
    section = re.search(r"^## Measured\b[^\n]*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    if section:
        blocks = re.split(r"\n\s*\n", section.group(1).strip())
    else:
        inline = re.search(r"(?:^|(?<=[.!?] ))\**Measured on \d.*?(?=^#|\Z)", body, re.M | re.S)
        blocks = re.split(r"\n\s*\n", inline.group(0)) if inline else []
    return [block.strip() for block in blocks if block.strip()]


def quote(blocks):
    """The first sentences, at least two, up to about LENGTH characters. `[table]` and `[…]` mark what is left out."""
    sentences, size, cut = [], 0, False
    for block in blocks:
        if block.startswith(("|", "```")):
            sentences.append("[table]")
            continue
        plain = " ".join(re.sub(r"^[-*] ", "", line.strip()) for line in block.splitlines())
        plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", plain).replace("|", "\\|")
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9*`\"])|(?<=\*\*)\s+(?=[A-Z0-9])", plain):
            if len(sentences) > 1 and size + len(sentence) > LENGTH:
                cut = True
                break
            sentences.append(sentence)
            size += len(sentence) + 1
        if cut:
            break
    return " ".join(sentences) + (" […]" if cut else "")


def rows(everything, root):
    for plugin in everything:
        for skill in plugin.skills:
            blocks = note(skill.text)
            dates = DATE.findall("\n".join(blocks))
            link = "../" + skill.path.relative_to(root).as_posix()
            mark = "**No real projects.** " if skill.name in MADE_UP else ""
            yield (plugin.name, f"[`{skill.name}`]({link})", "script" if skill.scripts else "judgment",
                   dates[0] if dates else "-", mark + quote(blocks) if blocks else "not measured", bool(blocks))


def table(everything, root):
    items = list(rows(everything, root))
    scripts = [row for row in items if row[2] == "script"]
    lines = [f"{len(items)} skills: {len(scripts)} run a script, and {sum(row[5] for row in scripts)} of those have a measurement. "
             f"The other {len(items) - len(scripts)} are written guidance, and {sum(row[5] for row in items if row[2] == 'judgment')} of them have one."]
    made_up = [row[1] for row in items if "**No real projects.**" in row[4]]
    if made_up:
        lines += ["", f"{len(made_up)} of the measurements used formulas, simulations, or made-up data, not real projects: {', '.join(made_up)}. "
                  "They show that the arithmetic is right, not how the skill does on your files."]
    for plugin in everything:
        own = [row for row in items if row[0] == plugin.name]
        if own:
            lines += ["", f"## {plugin.name}", "", "| Skill | Kind | Date | How it was measured, and the result |", "|---|---|---|---|"]
            lines += [f"| {name} | {kind} | {date} | {result} |" for _, name, kind, date, result, _ in own]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if the table is out of date")
    parser.add_argument("--root", type=Path, default=ROOT, help="library folder (default: this one)")
    args = parser.parse_args(argv)
    root, stale = args.root.resolve(), []
    try:
        everything = plugins(root)
        page = root / PAGE
        put(page, between(page.read_text(encoding="utf-8"), "evidence-status", table(everything, root)), args.check, stale, root)
    except (OSError, ValueError) as error:
        print(f"NOT CHECKED: {type(error).__name__}: {error}")
        return 2
    for name in stale:
        print(("out of date: " if args.check else "updated: ") + name)
    missing = [f"{plugin.name}:{skill.name}" for plugin in everything for skill in plugin.skills if not note(skill.text)]
    print(f"{sum(len(plugin.skills) for plugin in everything)} skills, not measured: {', '.join(missing) or 'none'}")
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
