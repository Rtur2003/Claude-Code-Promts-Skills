#!/usr/bin/env python3
"""Writes the plugin manifests of other hosts from the .claude-plugin/plugin.json files.

    build_manifests.py           update the generated files
    build_manifests.py --check   write nothing; exit 1 if a file is out of date or a rule is broken (CI, tests)

Edit only .claude-plugin/plugin.json of a plugin. Generated from it:

    plugin.json                       Agent Plugins 1.0, the core plugin (Codex, Copilot CLI, Cursor/Grok Build)
    .agents/plugins/marketplace.json  Codex: all plugins with skills
    .cursor-plugin/marketplace.json   Cursor/Grok Build: all plugins with skills
    plugins/apei-all/...              the list of dependencies in the bundle
    .claude-plugin/marketplace.json   entries for packs that are missing there; existing entries stay as they are

There is no gemini-extension.json on purpose: an extension also loads hooks/ and agents/ from the same folder, and
those are written for Claude Code. docs/install.md has the reasons and the command that works. Standard library only.
"""

import argparse
import re
import sys
from pathlib import Path

from library import ROOT, folders, plugins, put, read_json, to_json

BUNDLE = "apei-all"
# Codex accepts only 1.0.0, although 1.1.0 is published (codex-rs/utils/plugins/src/plugin_namespace.rs, 24 December 2026).
AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
# The schema is closed. An unknown field is ignored with a warning, any other mistake makes a host refuse the plugin.
AGENT_PLUGINS_FIELDS = ("name", "version", "description", "author", "homepage", "repository", "license", "keywords")
CODEX_CATEGORY = "Developer Tools"
SENTENCE = "Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file"
SEMVER = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?\Z")
KEBAB = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


def first_sentence(text):
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]


def agent_plugin(core):
    return {"$schema": AGENT_PLUGINS_SCHEMA, **{key: core.manifest[key] for key in AGENT_PLUGINS_FIELDS if key in core.manifest}}


def codex_marketplace(market, portable):
    return {
        "name": market["name"],
        "interface": {"displayName": "APEI"},
        "plugins": [{
            "name": plugin.name,
            "source": {"source": "local", "path": plugin.source},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": CODEX_CATEGORY,
        } for plugin in portable],
    }


def cursor_marketplace(market, portable, titles):
    return {
        "name": market["name"],
        "owner": {"name": market["owner"]["name"]},
        "metadata": {"description": market["description"]},
        "plugins": [{"name": plugin.name, "source": plugin.source, "description": titles[plugin.name]} for plugin in portable],
    }


def claude_marketplace(market, everything):
    known = {entry["name"] for entry in market["plugins"]}
    added = [{
        "name": plugin.name,
        "description": first_sentence(plugin.manifest.get("description", "")),
        "source": plugin.source,
        "category": "development",
        "tags": plugin.manifest.get("keywords", [])[:5],
        **{key: plugin.manifest[key] for key in ("homepage", "repository", "license") if key in plugin.manifest},
    } for plugin in everything if plugin.name not in known]
    if not added:
        return market
    entries = [*market["plugins"], *added]
    entries.sort(key=lambda entry: entry["name"] == BUNDLE)  # the bundle stays last
    return {**market, "plugins": entries}


def problems(root, everything, unfinished, market):
    """Rules that no generator can fix. Each line names the file and what to do."""
    found = [f"plugins/{path.name}: no .claude-plugin/plugin.json yet" for path in unfinished]
    core = everything[0]
    for plugin in everything:
        place = plugin.folder.relative_to(root).as_posix()
        place = "" if place == "." else place + "/"
        manifest = place + ".claude-plugin/plugin.json"
        if not plugin.core and plugin.name != plugin.folder.name:
            found.append(f"{manifest}: name is {plugin.name!r}, but the folder is {plugin.folder.name!r}")
        if not KEBAB.match(plugin.name) or len(plugin.name) > 64:
            found.append(f"{manifest}: name {plugin.name!r} has to be 1 to 64 lowercase letters, digits, and single hyphens")
        if not SEMVER.match(plugin.version):
            found.append(f"{manifest}: version {plugin.version!r} is not X.Y.Z")
        elif plugin.version != core.version:
            found.append(f"{manifest}: version {plugin.version}, but the core plugin has {core.version}; all parts are released together")
        for key in ("description", "license", "homepage", "repository"):
            if not isinstance(plugin.manifest.get(key), str) or not plugin.manifest[key].strip():
                found.append(f"{manifest}: {key} is missing")
        if set(plugin.manifest.get("author", {})) - {"name", "email", "url"}:
            found.append(f"{manifest}: author may only have name, email, and url (Agent Plugins)")
        if not plugin.skills and not plugin.dependencies:
            found.append(f"{manifest}: the plugin has no skills and no dependencies")
        for folder in sorted((plugin.folder / "skills").glob("*/")):
            if folder.is_dir() and not (folder / "SKILL.md").is_file():
                found.append(f"{place}skills/{folder.name}: no SKILL.md")
        for skill in plugin.skills:
            found += skill_problems(skill, skill.path.relative_to(root).as_posix())
    found += duplicates(everything)

    listed = {entry["name"]: entry for entry in market["plugins"]}
    if len(listed) != len(market["plugins"]):
        found.append(".claude-plugin/marketplace.json: a plugin is listed twice")
    real = {plugin.name: plugin for plugin in everything}
    for name, entry in listed.items():
        if name not in real:
            found.append(f".claude-plugin/marketplace.json: {name} has no folder with a manifest; remove the entry or add {entry.get('source')}")
        elif entry.get("source") != real[name].source:
            found.append(f".claude-plugin/marketplace.json: {name} has source {entry.get('source')!r}, expected {real[name].source!r}")
        elif "version" in entry and entry["version"] != real[name].version:
            found.append(f".claude-plugin/marketplace.json: {name} has version {entry['version']}, its plugin.json {real[name].version}; drop it here")
    for old, new in market.get("renames", {}).items():
        if new is not None and new not in listed and new not in market["renames"]:
            found.append(f".claude-plugin/marketplace.json: renames sends {old} to {new}, which is not listed")
    return found


def skill_problems(skill, place):
    if skill.problem:
        return [f"{place}: {skill.problem}"]
    found = []
    if skill.name != skill.folder:
        found.append(f"{place}: name is {skill.name!r}, but the folder is {skill.folder!r}; other hosts refuse that")
    if not KEBAB.match(skill.name) or len(skill.name) > 64:
        found.append(f"{place}: name {skill.name!r} breaks the Agent Skills rule: 1 to 64 lowercase letters, digits, single hyphens")
    if not 1 <= len(skill.field("description")) <= 1024:
        found.append(f"{place}: description has {len(skill.field('description'))} characters; Agent Skills allows 1 to 1,024")
    if len(skill.field("compatibility")) > 500:
        found.append(f"{place}: compatibility is over 500 characters")
    if skill.scripts and SENTENCE not in skill.text:
        found.append(f"{place}: add \"{SENTENCE}.\", or the script cannot be found on other hosts")
    return found


def duplicates(everything):
    """Some hosts copy all skills into one folder, where two of the same name overwrite each other."""
    seen, found = {}, []
    for plugin in everything:
        for skill in plugin.skills:
            if skill.name in seen:
                found.append(f"skill {skill.name} is in {seen[skill.name]} and in {plugin.name}; one would overwrite the other")
            seen.setdefault(skill.name, plugin.name)
    return found


def build(root, check):
    everything = plugins(root)
    unfinished = folders(root)[1]
    stale = []

    bundle = next((plugin for plugin in everything if plugin.name == BUNDLE), None)
    if bundle:
        parts = [plugin.name for plugin in everything if plugin is not bundle]
        put(bundle.folder / ".claude-plugin/plugin.json", to_json({**bundle.manifest, "dependencies": parts}), check, stale, root)
        bundle.manifest["dependencies"] = parts

    path = root / ".claude-plugin/marketplace.json"
    old = read_json(path)
    market = claude_marketplace(old, everything)
    if market is not old:
        put(path, to_json(market), check, stale, root)

    found = problems(root, everything, unfinished, market)
    order = [entry["name"] for entry in market["plugins"]]
    portable = sorted((plugin for plugin in everything if plugin.skills), key=lambda plugin: order.index(plugin.name))
    titles = {entry["name"]: entry["description"] for entry in market["plugins"]}
    for name, value in {
        "plugin.json": agent_plugin(everything[0]),
        ".agents/plugins/marketplace.json": codex_marketplace(market, portable),
        ".cursor-plugin/marketplace.json": cursor_marketplace(market, portable, titles),
    }.items():
        put(root / name, to_json(value), check, stale, root)
    return everything, stale, found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if something is out of date or wrong")
    parser.add_argument("--root", type=Path, default=ROOT, help="library folder (default: this one)")
    args = parser.parse_args(argv)
    try:
        everything, stale, found = build(args.root.resolve(), args.check)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"NOT CHECKED: {type(error).__name__}: {error}")
        return 2
    for name in stale:
        print(("out of date: " if args.check else "updated: ") + name)
    for line in found:
        print("PROBLEM: " + line)
    skills = sum(len(plugin.skills) for plugin in everything)
    print(f"{len(everything)} plugins, {skills} skills, {len(found)} problem(s), {len(stale)} file(s) {'out of date' if args.check else 'updated'}")
    return 1 if found or (args.check and stale) else 0


if __name__ == "__main__":
    sys.exit(main())
