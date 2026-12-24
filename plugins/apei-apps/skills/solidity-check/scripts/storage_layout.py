"""Compares the storage of upgradeable contracts between two versions. A proxy keeps the old data, so every old variable has to stay in its place."""

import re

import apei_report
from contract_rules import UPGRADEABLE
from contracts import Source, place

GAP = re.compile(r"^__gap(_\w+)?$|^_{1,2}\w*gap\w*$")
NAMESPACE = re.compile(r"@custom:storage-location\s+(erc7201:[\w.:-]+)[^\n]*\n(?:\s*(?:\*/|///?[^\n]*|\*[^\n]*)\n)*\s*struct\s+(\w+)")
UPGRADES_FROM = re.compile(r"@custom:oz-upgrades-from\s+(?:[\w./-]+:)?(\w+)")


def is_upgradeable(project, contract):
    return any(UPGRADEABLE.search(n) for n in project.ancestors(contract)) or any(GAP.match(v.name) for v in contract.variables) or UPGRADEABLE.search(contract.name)


def compare(root, base, project, report, everything):
    """Every contract that exists in both versions of a changed file."""
    start = apei_report.merge_base(root, base)
    if not start:
        return
    changed = apei_report.git(root, "diff", "--name-only", "-z", "--no-renames", "--relative", start, "--", "*.sol")
    names, plain, seen = set(filter(None, (changed or "").split("\0"))), [], 0
    old_sources = {}
    for source in project.sources:
        if source.name in names:
            text = apei_report.show(root, start, source.name)
            if text is not None:
                old_sources[source.name] = Source(source.name, text)
    from check_solidity import Project
    past = Project(list(old_sources.values()) + [s for s in project.sources if s.name not in names])
    for source in project.sources:
        for contract in source.contracts if source.name in old_sources else ():
            old = next((c for c in old_sources[source.name].contracts if c.name == contract.name), None)
            if not old or contract.kind in ("interface", "library"):
                continue
            before, after = [(v.name, v.type) for v in old.stored()], [(v.name, v.type) for v in contract.stored()]
            if before != after or old.bases != contract.bases:
                if everything or is_upgradeable(project, contract) or is_upgradeable(past, old):
                    seen += 1
                    differences(project, past, old, contract, report)
                elif before != after[:len(before)]:
                    plain.append(contract.name)
        if source.name in old_sources:
            namespaces(old_sources[source.name], source, report)
    if plain:
        report.note(f"The storage of {', '.join(plain[:5])} changed in a way that breaks a proxy. They do not look upgradeable, so this is fine for a new deployment; otherwise run with --proxies.")
    if seen:
        report.note(f"{seen} upgradeable contract(s) with a changed layout were compared. Bases from packages are not visible here; `forge inspect <Contract> storageLayout` and the OpenZeppelin Upgrades plugin see them.")


def annotated(project, report):
    """`@custom:oz-upgrades-from VaultV1` names the version before in the same tree."""
    for source in project.sources:
        for match in UPGRADES_FROM.finditer(source.raw):
            line = source.raw.count("\n", 0, match.end()) + 1
            contract = next((c for c in source.contracts if c.line >= line), None)
            old = project.by_name.get(match.group(1), [])
            if contract and len(old) == 1 and old[0] is not contract and old[0].name not in project.ancestors(contract):
                differences(project, project, old[0], contract, report)


def differences(project, past, old, new, report):
    source = new.source

    def add(severity, line, message):
        report.add(severity, "storage-layout", source.name, line, message, allow_in=source.lines)
    before, after = old.stored(), new.stored()
    lines = {v.name: v.line for v in after}
    if old.bases != new.bases and [b for b in new.bases if b in old.bases] != old.bases[:len([b for b in new.bases if b in old.bases])] or [b for b in old.bases if b not in new.bases]:
        add("HIGH" if [b for b in old.bases if b in new.bases] != [b for b in new.bases if b in old.bases] else "MEDIUM", new.line,
            f"The bases of `{new.name}` changed from {', '.join(old.bases) or 'none'} to {', '.join(new.bases) or 'none'}. Their variables come first in storage, in this order, so what follows can move. Check with `forge inspect {new.name} storageLayout`.")
    elif (extra := [b for b in new.bases if b not in old.bases]) and new.bases[:len(old.bases)] != old.bases or extra and before:
        known = [b for b in extra if b in project.by_name and not any(c.stored() for c in project.by_name[b])]
        if len(known) < len(extra) and not all(re.match(r"I[A-Z]", b) for b in extra):
            add("MEDIUM", new.line, f"`{new.name}` has a new base ({', '.join(extra)}). If it has state variables, they push the variables of `{new.name}` to other slots. Check with `forge inspect {new.name} storageLayout`.")
    real_before, real_after = [v for v in before if not GAP.match(v.name)], [v for v in after if not GAP.match(v.name)]
    names_after = {v.name: k for k, v in enumerate(real_after)}
    placed_old, placed_new = place([(v.name, v.type) for v in before], past), place([(v.name, v.type) for v in after], project)
    if placed_old and placed_new:
        slots = {(slot, offset): (name, kind) for name, kind, slot, offset in placed_new[0]}
        for name, kind, slot, offset in placed_old[0]:
            if GAP.match(name):
                continue
            there = slots.get((slot, offset))
            if there == (name, kind):
                continue
            if there and there[1] == kind and name not in names_after:
                add("LOW", lines.get(there[0], new.line), f"`{name}` is now called `{there[0]}` and keeps its slot {slot}. Fine if it is only a new name; the old value is still in there.")
                continue
            moved = next((s for n, _, s, _ in placed_new[0] if n == name), None)
            if moved is not None and next(k for n, k, _, _ in placed_new[0] if n == name) != kind and moved == slot:
                add("HIGH", lines[name], f"`{name}` in `{new.name}` changed its type from `{kind}` to `{next(k for n, k, _, _ in placed_new[0] if n == name)}`. The proxy still holds the old bytes in slot {slot}. Add a new variable at the end and move the value.")
            else:
                culprit = there[0] if there else name
                add("HIGH", lines.get(culprit, new.line), f"Storage of `{new.name}` moved: slot {slot} held `{name}` and " + (f"is now read as `{there[0]}`" if there else "nothing starts there now") + (f", while `{name}` reads slot {moved}." if moved is not None else ".")
                    + " Behind a proxy the old data stays where it was, so balances and owners get mixed up. Keep the order, and add new variables only at the end.")
            return
        gap_old = any(GAP.match(v.name) for v in before)
        if gap_old and placed_old[1] != placed_new[1]:
            gap = next((v for v in after if GAP.match(v.name)), None)
            add("HIGH", gap.line if gap else new.line, f"`{new.name}` used {placed_old[1]} slots with its gap and now uses {placed_new[1]}. Contracts that inherit from it move by the difference. Make the gap {'smaller' if placed_new[1] > placed_old[1] else 'larger'} by {abs(placed_new[1] - placed_old[1])}.")
        return
    for position, variable in enumerate(real_before):
        here = real_after[position] if position < len(real_after) else None
        if here and (here.name, here.type) == (variable.name, variable.type):
            continue
        if here and here.type == variable.type and variable.name not in names_after:
            add("LOW", here.line, f"`{variable.name}` is now called `{here.name}`. Fine if it is only a new name; the old value is still in the slot.")
            continue
        add("HIGH", here.line if here else new.line, f"Storage of `{new.name}` changed at position {position + 1}: it was `{variable.type} {variable.name}` and is " + (f"`{here.type} {here.name}`." if here else "gone.")
            + " Behind a proxy the old data stays where it was. Keep the order and the types, and add new variables only at the end.")
        return


def namespaces(old, new, report):
    """ERC-7201 structs: the same rules, one struct per namespace."""
    def read(source):
        structs = dict(source.structs)
        for contract in source.contracts:
            structs.update(contract.structs)
        return {space: (name, structs.get(name, []), source.raw.count("\n", 0, at) + 1) for space, name, at in ((m.group(1), m.group(2), m.end()) for m in NAMESPACE.finditer(source.raw))}
    before, after = read(old), read(new)
    for space, (name, fields, line) in after.items():
        if space in before:
            was = before[space][1]
            for position, field in enumerate(was):
                here = fields[position] if position < len(fields) else None
                if here == field:
                    continue
                if here and here[1] == field[1] and field[0] not in [f[0] for f in fields]:
                    continue  # renamed in place
                report.add("HIGH", "storage-layout", new.name, line, f"The namespace `{space}` changed at field {position + 1} of `{name}`: it was `{field[1]} {field[0]}` and is " + (f"`{here[1]} {here[0]}`." if here else "gone.")
                           + " Behind a proxy the old data stays where it was. Add new fields only at the end.", allow_in=new.lines)
                break
