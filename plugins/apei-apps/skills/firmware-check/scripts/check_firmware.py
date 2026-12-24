#!/usr/bin/env python3
"""Checks C and C++ firmware for interrupt handler mistakes, and a linker map for the memory budget.

    check_firmware.py                              the sources of this project
    check_firmware.py --base main src/             only findings on lines this branch added
    check_firmware.py --map build/app.map          flash and RAM per memory region; exit 1 when one is over
    check_firmware.py --map new.map --baseline old.map --max-growth 2K      what grew, per object file
    arm-none-eabi-size app.elf | check_firmware.py --map - --flash 256K --ram 64K

It reads files only: no build, no board, nothing is executed. Standard library only.
Exit code: 0 = no HIGH finding and inside the budget, 1 = HIGH finding (--strict: MEDIUM too), 2 = something could not be checked.
"""

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import apei_code  # noqa: E402
import apei_report  # noqa: E402
import memory_map  # noqa: E402
from boards import Boards  # noqa: E402
from isr_rules import Project  # noqa: E402

SOURCES = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".ino", ".pde")
VENDOR = re.compile(r"(?i)(^|/)(managed_components|\.pio|\.platformio|esp-idf|cmsis\w*|stm32\w*_hal_driver|drivers/stm32[^/]*|node_modules|third_party|thirdparty|vendor|freertos[\w-]*|nrf5?_sdk|pico-sdk)/")
TESTS = re.compile(r"(?i)(^|/)(tests?|\w+_tests?|test_\w+|unittests?|mocks?|simulator)/")


def sources(root, exclude):
    for name in apei_report.walk(root, exclude):
        if name.lower().endswith(SOURCES) and not VENDOR.search(name) and not TESTS.search(name) and not apei_code.GENERATED_PATH.search(name):
            yield name


def check_sources(folders, args, report):
    for root in folders:
        single = root.is_file()
        base = root.parent if single else root
        if not root.exists():
            report.skip(root, "no such file or folder")
            continue
        names = [root.name] if single else list(sources(root, args.exclude))
        part = apei_report.Report("firmware-check")
        project = Project(part, Boards(base, names if single else apei_report.walk(root, args.exclude)))
        for name in names:
            text = apei_report.read_text(base / name, 3_000_000)
            if text is None:
                part.skip(name, "binary, too large, or unreadable")
            else:
                project.add_file(name, text)
        project.check()
        if args.base:
            added = apei_report.added_lines(base, args.base)
            if added is None:
                part.skip(base, f"git cannot compare with {args.base}")
            else:
                part.findings = [f for f in part.findings if f["line"] in added.get(f["path"], ())]
                part.allowed = [f for f in part.allowed if f["line"] in added.get(f["path"], ())]
        prefix = "" if len(folders) == 1 and not single else (root.parent if single else root).as_posix() + "/"
        prefix = "" if prefix == "./" else prefix
        for item in (*part.findings, *part.allowed, *part.skipped):
            item["path"] = prefix + item["path"]
        report.findings += part.findings
        report.allowed += part.allowed
        report.skipped += part.skipped
        report.notes += part.notes
        report.checked += part.checked
        report.incomplete = report.incomplete or part.incomplete


def main():
    parser = argparse.ArgumentParser(description="Check firmware sources for interrupt mistakes, or a linker map for the memory budget. Reads files only.")
    parser.add_argument("paths", nargs="*", help="source folders or files (default: this folder, unless --map is given)")
    parser.add_argument("--base", metavar="REF", help="report only findings on lines added since REF")
    parser.add_argument("--map", metavar="FILE", help="GNU ld map file, or the output of `size` (- reads standard input)")
    parser.add_argument("--baseline", metavar="FILE", help="map file or `size` output of the version before")
    parser.add_argument("--flash", metavar="SIZE", type=memory_map.size, help="flash for the program, such as 256K; replaces the region sizes in the map")
    parser.add_argument("--ram", metavar="SIZE", type=memory_map.size, help="RAM for static data, such as 64K")
    parser.add_argument("--max-growth", metavar="SIZE", type=memory_map.size, help="with --baseline: exit 1 when flash or RAM grew by more than this")
    parser.add_argument("--top", metavar="N", type=int, default=10, help="object files to list (default: 10)")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if not args.map and (args.baseline or args.flash or args.ram or args.max_growth):
        parser.error("--baseline, --flash, --ram, and --max-growth need --map")
    report = apei_report.Report("firmware-check", unit="file")
    if args.map:
        memory_map.check(args, report)
    if args.paths or not args.map:
        check_sources([Path(p) for p in args.paths or ["."]], args, report)
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
