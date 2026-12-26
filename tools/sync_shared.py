#!/usr/bin/env python3
"""Copies shared/*.py next to every script that imports them.

    sync_shared.py           update the copies
    sync_shared.py --check   exit 1 if a copy is missing, differs, or is no longer needed (the tests run this)

A skill folder has to work when it is copied alone, so each one carries what its scripts import.
Edit the file in shared/, never a copy. Standard library only.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = {path.stem: path for path in sorted((ROOT / "shared").glob("*.py"))}


def imports(text):
    return set(re.findall(r"^\s*(?:from|import)\s+(\w+)", text, re.M)) & set(SHARED)


def main():
    check, stale, folders = "--check" in sys.argv[1:], [], 0
    for folder in sorted({*ROOT.glob("skills/*/scripts"), *ROOT.glob("plugins/*/skills/*/scripts"), *ROOT.glob("plugins/*/scripts")}):
        needed, queue = set(), [p for p in folder.glob("*.py") if p.stem not in SHARED]
        while queue:
            new = imports(queue.pop().read_text(encoding="utf-8")) - needed
            needed |= new
            queue += [SHARED[name] for name in new]
        folders += bool(needed)
        for name, source in SHARED.items():
            copy = folder / source.name
            data = source.read_bytes().replace(b"\r\n", b"\n")
            if name in needed and (not copy.is_file() or copy.read_bytes().replace(b"\r\n", b"\n") != data):
                stale.append(copy)
                if not check:
                    copy.write_bytes(data)
            elif name not in needed and copy.is_file():
                stale.append(copy)
                if not check:
                    copy.unlink()
    for path in stale:
        print(("out of date: " if check else "updated: ") + path.relative_to(ROOT).as_posix())
    print(f"{folders} skill(s) use shared code, {len(stale)} file(s) {'out of date' if check else 'updated'}")
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
