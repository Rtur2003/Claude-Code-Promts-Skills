#!/usr/bin/env python3
"""Checks a Unity, Godot, or Unreal project for broken references between files and for mistakes in per-frame code.

    check_game.py                     every engine project below this folder
    check_game.py --base main         only findings on lines or files this branch changed, plus references to assets it deleted
    check_game.py Assets/Scripts      one folder of a project; references are still looked up in the whole project

It reads files only: no engine, no build, nothing of the project is executed. Standard library only.
Exit code: 0 = no HIGH finding, 1 = HIGH finding (--strict: MEDIUM too), 2 = something could not be checked.
"""

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report  # noqa: E402
import godot_rules  # noqa: E402
import unity_rules  # noqa: E402
import unreal_rules  # noqa: E402

MARKERS = ("project.godot", "ProjectSettings/ProjectVersion.txt")


def project_root(folder):
    """The folder with the engine's project file at or above the given one, so that a subfolder can be checked."""
    for candidate in (folder, *folder.parents):
        if any((candidate / m).is_file() for m in MARKERS) or any(candidate.glob("*.uproject")):
            return candidate
        if (candidate / ".git").exists():
            break
    return folder


class Tree:
    def __init__(self, root, exclude):
        self.root = root
        self.names = apei_report.walk(root, exclude)
        self.known = set(self.names)

    def text(self, name, limit=40_000_000):
        return apei_report.read_text(self.root / name, limit)


def main():
    parser = argparse.ArgumentParser(description="Check a Unity, Godot, or Unreal project for broken references and per-frame mistakes. Reads files only.")
    parser.add_argument("paths", nargs="*", default=["."], help="project folder, or a folder inside a project (default: this folder)")
    parser.add_argument("--base", metavar="REF", help="report only what changed since REF")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("game-check")
    for path in map(Path, args.paths):
        if not path.is_dir():
            report.skip(path, "no such folder")
            continue
        root = project_root(path.resolve())
        inside = path.resolve().relative_to(root).as_posix()
        part, tree = apei_report.Report("game-check"), Tree(root, args.exclude)
        unity_rules.Unity(tree, part, args.base).run()
        godot_rules.Godot(tree, part).run()
        unreal_rules.Unreal(tree, part).run()
        if args.base:
            added = apei_report.added_lines(root, args.base)
            if added is None:
                part.skip(path, f"git cannot compare with {args.base}")
            else:
                part.findings = [f for f in part.findings if f["rule"] in unity_rules.CHANGE_RULES or f["path"] in added and (not f["line"] or f["line"] in added[f["path"]])
                                 or f["rule"] == "meta-missing" and any(n == f["path"] or n.startswith(f["path"] + "/") for n in added)]
                part.allowed = [f for f in part.allowed if f["line"] in added.get(f["path"], ())]
        if inside != ".":
            part.findings = [f for f in part.findings if f["path"].startswith(inside + "/")]
            part.allowed = [f for f in part.allowed if f["path"].startswith(inside + "/")]
        for name in ("findings", "allowed", "skipped"):
            for item in getattr(part, name):
                item["path"] = item["path"] if len(args.paths) == 1 else f"{root.name}/{item['path']}"
            getattr(report, name).extend(getattr(part, name))
        report.notes += part.notes
        report.checked += part.checked
        report.incomplete = report.incomplete or part.incomplete
    if not report.checked and not report.skipped:
        report.note("No Unity (Assets with .meta files), Godot (project.godot), or Unreal (.uproject) project here.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
