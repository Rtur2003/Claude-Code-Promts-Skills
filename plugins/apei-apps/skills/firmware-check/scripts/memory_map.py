"""Reads a GNU ld map file or the output of `size`, and compares it with a budget and an older build."""

import argparse
import re
import sys
from collections import defaultdict

import apei_report

NOT_LOADED = re.compile(r"^\.(debug|zdebug|stab|comment|symtab|strtab|shstrtab|ARM\.attributes|riscv\.attributes|gnu\.(attributes|lto|warning|build)|xt\.|xtensa|note\.gnu\.gold|flash_rodata_dummy|\w*dummy|llvm)|^/DISCARD/|\.dummy$|_dummy$|noload")
ZEROED = re.compile(r"^\._?(bss|sbss|tbss|noinit|heap|stack|user_heap|uninit|noload|dma_?buf\w*bss)|\.bss$|noinit|\.heap|\.stack|_bss$")  # takes RAM, but has no copy in flash
OUTPUT = re.compile(r"^(\.?[\w.$-]+)(?:\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)(?:\s+load address 0x([0-9a-f]+))?)?\s*$")
INPUT = re.compile(r"^ (\*fill\*|COMMON|\.?[\w.$*:<>,~()-]+)?\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)(?:\s+(\S.*))?$")
WRAPPED = re.compile(r"^\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)(?:\s+(?:load address 0x([0-9a-f]+)|(\S.*)))?\s*$")


class MapError(ValueError):
    pass


def size(text):
    match = re.fullmatch(r"(?i)\s*(0x[0-9a-f]+|\d+(?:\.\d+)?)\s*(k|m)?(i?b)?\s*", text)
    if not match:
        raise argparse.ArgumentTypeError(f"not a size: {text} (write 65536, 64K, or 1M)")
    number = int(match.group(1), 16) if match.group(1).lower().startswith("0x") else float(match.group(1))
    return int(number * {"k": 1024, "m": 1024 * 1024, "": 1}[(match.group(2) or "").lower()])


class Region:
    def __init__(self, name, start, length, flags):
        self.name, self.start, self.length = name, start, length
        low = name.lower()
        if re.search(r"(?<!prog)ram|dtcm|ccm|itcm", low) or low == "data" or "bss" in low:
            self.kind = "RAM"
        elif re.search(r"flash|rom|text|code|qspi|eeprom|fuse|lock|signature|config", low) or "w" not in flags:
            self.kind = "flash"
        else:
            self.kind = "RAM"
        self.program = not re.search(r"eeprom|fuse|lock|signature|user_signatures", low)
        self.used = 0


class Usage:
    """Totals of one build. `objects` is {(kind, object file): bytes}."""

    def __init__(self):
        self.regions, self.flash, self.ram, self.objects = [], 0, 0, defaultdict(int)


def read(text):
    if "Linker script and memory map" in text or "Memory Configuration" in text:
        return read_map(text)
    return read_size(text)


def read_size(text):
    usage, found = Usage(), False
    for line in text.splitlines():
        if match := re.match(r"\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+[0-9a-f]+(?:\s+(.+))?$", line):
            code, data, bss, total = map(int, match.groups()[:4])
            if code + data + bss == total:
                usage.flash, usage.ram, found = usage.flash + code + data, usage.ram + data + bss, True
                name = (match.group(5) or "").strip()
                usage.objects["flash", name] += code + data
                usage.objects["RAM", name] += data + bss
        elif (match := re.match(r"(\.[\w.]+)\s+(\d+)\s+(\d+)\s*$", line)) and not NOT_LOADED.search(match.group(1)):
            name, length, address = match.group(1), int(match.group(2)), int(match.group(3))
            found = True
            is_data, is_bss = name.startswith((".data", ".tdata")), name.startswith((".bss", ".noinit", ".sbss", ".stack", ".heap", "._user_heap"))
            usage.ram += length if is_data or is_bss else 0
            usage.flash += length if not is_bss else 0
            del address
    if not found:
        raise MapError("neither a GNU ld map file nor the output of `size`")
    return usage


def read_map(text):
    usage, lines = Usage(), text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("Memory Configuration"))
        body = next(i for i, line in enumerate(lines) if line.startswith("Linker script and memory map"))
    except StopIteration:
        raise MapError("the map file has no memory configuration or no memory map; link with -Wl,-Map=app.map") from None
    for line in lines[start:body]:
        if match := re.match(r"(\S+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s*(.*)$", line):
            name, origin, length = match.group(1), int(match.group(2), 16), int(match.group(3), 16)
            if name != "*default*" and length:
                usage.regions.append(Region(name, origin, length, match.group(4).split("!")[0]))
    if not usage.regions:
        raise MapError("the linker script names no MEMORY regions; use the output of `size` with --flash and --ram")

    def region_of(address):
        return next((r for r in usage.regions if r.start <= address < r.start + r.length), None)

    section = region = load = None
    pending = ""
    for line in lines[body + 1:]:
        if line.startswith(("OUTPUT(", "Cross Reference Table")):
            break
        if not line.strip():
            continue
        if line[0] not in " \t":
            match = OUTPUT.match(line)
            section, region, load, pending = None, None, None, ""
            if match and not NOT_LOADED.search(match.group(1)):
                if match.group(2) is None:
                    section, pending = match.group(1), "output"
                else:
                    section = match.group(1)
                    region, load = place(usage, region_of, *match.groups()[1:3], None if ZEROED.search(section) else match.group(4))
            continue
        if section is None:
            continue
        wrapped = WRAPPED.match(line)
        if pending == "output":
            pending = ""
            if wrapped and wrapped.group(4) is None:
                region, load = place(usage, region_of, wrapped.group(1), wrapped.group(2), None if ZEROED.search(section) else wrapped.group(3))
                continue
        if pending and wrapped:
            count(usage, region, load, region_of, wrapped.group(1), wrapped.group(2), wrapped.group(4))
            pending = ""
            continue
        if re.match(r"^ \.?[\w.$*:<>,~()-]+$", line) and not line.startswith(" *("):
            pending = "input"
            continue
        match = INPUT.match(line)
        if match and match.group(1) and not match.group(1).startswith("*("):
            count(usage, region, load, region_of, match.group(2), match.group(3), match.group(4) if match.group(1) != "*fill*" else "(padding)")
        pending = ""
    usage.flash = sum(r.used for r in usage.regions if r.kind == "flash" and r.program)
    usage.ram = sum(r.used for r in usage.regions if r.kind == "RAM")
    return usage


def place(usage, region_of, address, length, load):
    """Adds an output section to its region, and to the region it is copied from at start."""
    address, length = int(address, 16), int(length, 16)
    region, source = region_of(address), None
    if not region:
        return None, None
    if length:
        region.used += length
    if load and int(load, 16) != address:
        source = region_of(int(load, 16))
        if source and source is not region and length:
            source.used += length
    return region, source


def count(usage, region, load, region_of, address, length, name):
    length = int(length, 16)
    if not length or not region or not name or region_of(int(address, 16)) is not region:
        return
    match = re.search(r"([^/\\]+)\((.+?)\)$", name)
    label = f"{match.group(1)}({match.group(2)})" if match else re.split(r"[/\\]", name)[-1]
    usage.objects[region.kind, label] += length
    if load and load is not region:
        usage.objects[load.kind, label] += length


def human(number):
    return f"{number:,}"


def check(args, report):
    def load(path):
        try:
            text = sys.stdin.read() if path == "-" else apei_report.read_text(path, 200_000_000)
            if text is None:
                raise MapError("binary or unreadable")
            return read(text)
        except MapError as error:
            report.skip("standard input" if path == "-" else path, str(error))
            return None
    now = load(args.map)
    before = load(args.baseline) if args.baseline else None
    if not now:
        return
    shown = "standard input" if args.map == "-" else args.map
    report.checked += 1
    rows = [("memory", "used", "size", "%")]
    limits = []
    for kind, used, budget in (("flash", now.flash, args.flash), ("RAM", now.ram, args.ram)):
        if budget:
            limits.append((kind, used, budget))
        elif not now.regions:
            rows.append((kind, human(used), "-", "-"))
    if now.regions:
        for region in now.regions:
            if (region.kind == "flash" and args.flash or region.kind == "RAM" and args.ram) and region.program:
                continue
            if region.used:
                limits.append((region.name, region.used, region.length))
    for name, used, limit in limits:
        rows.append((name, human(used), human(limit), f"{100 * used / limit:.1f}"))
        if used > limit:
            report.add("HIGH", "over-budget", shown, 0, f"{name}: {human(used)} bytes used, {human(used - limit)} more than the {human(limit)} there are.")
        elif used > 0.95 * limit and limit >= 1024:  # not a vector table, which is always full
            report.add("MEDIUM", "near-budget", shown, 0, f"{name} is {100 * used / limit:.1f}% full ({human(limit - used)} bytes left)."
                       + (" The stacks and the heap have to fit into that rest." if name == "RAM" or "ram" in name.lower() and "prog" not in name.lower() else ""))
    widths = [max(len(r[c]) for r in rows) for c in range(4)]
    for row in rows:
        report.note("  ".join([row[0].ljust(widths[0]), *(row[c].rjust(widths[c]) for c in (1, 2, 3))]))
    if not limits:
        report.note("No size to compare with: pass --flash and --ram.")
    if before:
        growth = [(k, now.flash - before.flash if k == "flash" else now.ram - before.ram) for k in ("flash", "RAM")]
        report.note("against the baseline: " + ", ".join(f"{k} {d:+,} bytes" for k, d in growth))
        changes = [(now.objects.get(key, 0) - before.objects.get(key, 0), key) for key in {*now.objects, *before.objects}]
        for change, (kind, name) in sorted((c for c in changes if c[0]), key=lambda c: (-abs(c[0]), c[1]))[:args.top]:
            report.note(f"  {change:>+10,}  {kind:<5}  {name}")
        for kind, change in growth:
            if args.max_growth is not None and change > args.max_growth:
                report.add("HIGH", "growth", shown, 0, f"{kind} grew by {human(change)} bytes; {human(args.max_growth)} are allowed. The list shows which object files grew.")
    elif now.objects and args.top and now.regions:
        report.note("largest object files:")
        for (kind, name), used in sorted(now.objects.items(), key=lambda o: (-o[1], o[0]))[:args.top]:
            report.note(f"  {used:>10,}  {kind:<5}  {name}")
