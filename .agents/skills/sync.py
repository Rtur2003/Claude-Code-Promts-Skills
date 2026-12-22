#!/usr/bin/env python3
"""Copies the host-neutral skills from .claude/skills to .agents/skills.

    sync.py           update the copies
    sync.py --check   exit 1 if a copy differs from its source (used by the tests)

.claude/skills is the only place to edit. `${CLAUDE_SKILL_DIR}` and `allowed-tools` are Claude Code
features, so the copies get a plain path and drop that line. find-prompt, capability-audit, and
prompt-audit are hand-written adapters and are not touched. Standard library only.
"""

import re
import sys
from pathlib import Path

SKILLS = (
    "changelog-from-commits", "dependency-check", "deterministic-checks", "diff-integrity",
    "doc-link-audit", "handoff", "plan-work", "prove-done", "root-cause", "skill-audit", "test-first",
)
ROOT = Path(__file__).resolve().parents[2]


def expected(name):
    source = ROOT / ".claude" / "skills" / name
    for path in sorted(source.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        data = path.read_bytes()
        if path.name == "SKILL.md":
            text = data.decode("utf-8")
            text = re.sub(r"^allowed-tools:.*\n", "", text, count=1, flags=re.M)
            text = text.replace("${CLAUDE_SKILL_DIR}", f".agents/skills/{name}")
            data = text.encode("utf-8")
        yield ROOT / ".agents" / "skills" / name / path.relative_to(source), data


def main():
    check = "--check" in sys.argv[1:]
    stale = []
    for name in SKILLS:
        for target, data in expected(name):
            if target.is_file() and target.read_bytes().replace(b"\r\n", b"\n") == data.replace(b"\r\n", b"\n"):
                continue
            stale.append(target.relative_to(ROOT).as_posix())
            if not check:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
    for path in stale:
        print(("differs: " if check else "updated: ") + path)
    print(f"{len(SKILLS)} skills, {len(stale)} file(s) {'out of date' if check else 'updated'}")
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
