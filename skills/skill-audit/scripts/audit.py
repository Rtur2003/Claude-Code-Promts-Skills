#!/usr/bin/env python3
"""Checks skill folders for everything that can be told without running a model.

    audit.py                          .claude/skills and ~/.claude/skills (or $CLAUDE_CONFIG_DIR/skills)
    audit.py skills plugins/*/skills  these folders (a skills folder, one skill, a plugin, or a repository)
    audit.py --portable skills        also hold the skills to the open Agent Skills format, for claude.ai,
                                      the Skills API, and other agents

It reads the frontmatter, the names, the links, and the size, adds up what the descriptions cost in every
session, and compares all descriptions with each other to find the pairs a model could confuse.
Read-only and offline. Exit code: 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict),
2 = no skill was found, or a file could not be read. Python standard library only.
"""

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import difflib  # noqa: E402
import functools  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
from collections import Counter, defaultdict  # noqa: E402
from pathlib import Path  # noqa: E402
from urllib.parse import unquote  # noqa: E402

import apei_report  # noqa: E402
import apei_yaml  # noqa: E402

# https://code.claude.com/docs/en/skills#frontmatter-reference (read 2026-12-23)
SPEC_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
CLAUDE_FIELDS = SPEC_FIELDS | {"when_to_use", "argument-hint", "arguments", "disable-model-invocation", "user-invocable", "disallowed-tools",
                               "model", "effort", "context", "agent", "background", "hooks", "paths", "shell"}
WRONG_FIELD = {"tools": "allowed-tools", "globs": "paths", "when-to-use": "when_to_use", "trigger": "when_to_use", "triggers": "when_to_use"}
NAME_LIMIT, DESCRIPTION_LIMIT, COMPATIBILITY_LIMIT = 64, 1024, 500  # agentskills.io/specification
LISTING_LIMIT = 1536  # Claude Code cuts description + when_to_use here
LISTING_FALLBACK = 8000  # characters for all skills together when the context size is unknown; otherwise 1% of the window
BODY_LINES, BODY_TOKENS = 500, 5000  # "keep SKILL.md under 500 lines"; compaction brings back the first 5,000 tokens

# https://code.claude.com/docs/en/commands (read 2026-12-23), aliases included
BUILTIN = set("""access add-dir advisor agents allowed-tools android app artifacts auto-mode-setup autocompact autofix-pr background bashes bg
big-bets branch btw buddy bug cd changelog checkpoint chrome clear color compact config context continue copy cost desktop diff effort exit export
fast feedback focus fork goal heapdump help hooks ide import init insights install-github-app install-slack-app ios keybindings list-agents login
logout mcp memory mobile model new notifications output-style passes peers permissions plan plugin plugin-authoring powerup privacy-settings project
quit radio rate-limit-options rc recap release-notes reload-plugins reload-skills remote-control remote-env rename reset restart resume rewind
routines sandbox schedule scroll-speed security-review settings setup-bedrock setup-vertex share skill-doctor skills stats status statusline stickers
stop subtask tags tasks team-onboarding teleport terminal-setup theme tp tui ultrareview undo update upgrade usage usage-credits voice web-setup
workflows""".split())
BUNDLED = set("""artifact-capabilities artifact-diagramming batch checkup claude-api claude-approvals claude-in-chrome code-review dataviz debug
deep-research design design-sync doctor eval-builder fewer-permission-prompts loop motion proactive review run-skill-generator simplify slides
update-config whiteboard workflow-authoring""".split())  # run and verify are left out: the docs tell projects to replace them
NEVER_LOADS = {"ship": "the bundled /ship", "ship-local": "the bundled /ship", "steward": "the bundled /steward",
               "synced": "the folder for skills from claude.ai", "anthropic-skills": "the prefix for skills from claude.ai"}

WHEN = re.compile(r"\bwhen(?:ever)?\b|\bif (?:the|a|an|you|they|it|there|someone|claude|asked)\b|\btrigger(?:s|ed|ing)?\b"
                  r"|\b(?:used?|useful|using|usage|invoke[ds]?|call|activates?|applies|apply|load|run this|consult|reach for|ideal|suitable|intended|designed|meant)\b"
                  r"[^.]{0,80}?\b(?:for|before|after|during|while|to|on|as|in|with|at)\b"
                  r"|\b(?:asks?|asked|asking|says?|mentions?|requests?|wants?|needs?|keywords?|user (?:types|provides|pastes|shares))\b|\bfor (?:tasks|requests|questions|any|all|projects)\b", re.I)
ONLY_WHEN = re.compile(r"(?:always |also |must |only |do not |don't |not |never |proactively )*(?:(?:use|invoke|trigger|activate|apply|load)\w*(?: (?:this|the|it|skill|guide|proactively|automatically|only|also))* )?(?:when|whenever|if|before|after|during)\b", re.I)
ENGLISH = re.compile(r"\b(?:the|and|for|of|to|with|when|or|from|your|is|by|on)\b", re.I)
STEP = re.compile(r"(?:^|[\s(])(?:step )?([1-9])[.)]\s|\bstep ([1-9])\b", re.I)
SEQUENCE = re.compile(r"(?:^|[.,;:(]\s*(?:and |but )?)(first|then|next|after that|afterwards|finally|lastly)\b", re.I)
FIRST_PERSON = re.compile(r"(?:^|[.!?]\s+)(?:I|I'll|I'm|We|You) (?:can|will|help|am|are|use|create|write|review)\b")
HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u00a0\ue000-\uf8ff\x00-\x1f\x7f<>]|  |^ | $")
WORD = re.compile(r"[a-z][a-z0-9+#.-]*[a-z0-9+#]|[a-z]", re.I)
STOP = set("""a about across after against all also an and any applies apply are as ask asked asking asks at avoid based be before between build building but
by can check checks code common create creates creating do does each etc even existing explicit explicitly file files for from general get guide has have
help helps how if in including into invoke is it its just keywords like make makes making more must need needed needs new not of on only or other out
over project projects request requests say says should skill skills such support supports task tasks than that the their them then there these they this
those through to trigger triggers tool tools use used useful user users uses using via want wants was were what when whenever where whether which while
who will with within without work working works workflow workflows you your""".split())
# 6,964 public skills in 76 collections had 12 pairs above this on 23 December 2026; lower values mostly name honest siblings (one per SDK or format).
OVERLAP = 0.85


def main():
    parser = argparse.ArgumentParser(description="Check skill folders for the faults that keep a skill from loading, being chosen, or being complete.")
    parser.add_argument("paths", nargs="*", help="skills folders, single skills, plugins, or repositories (default: .claude/skills and ~/.claude/skills)")
    parser.add_argument("--portable", action="store_true", help="hold skills to the Agent Skills format: other fields and names are errors there")
    parser.add_argument("--context", type=int, default=200_000, metavar="TOKENS", help="context window used for the listing budget (default: 200000)")
    parser.add_argument("--overlap", type=float, default=OVERLAP, metavar="0..1", help=f"report pairs of descriptions above this similarity (default: {OVERLAP})")
    apei_report.add_arguments(parser)
    args = parser.parse_args()

    report = apei_report.Report("skill-audit", "skill")
    personal = config_home() / "skills"
    if not args.paths and (unusable := unusable_home()):
        report.note(unusable)
    paths = args.paths or [p for p in (Path(".claude/skills"), personal) if p.is_dir()]
    skills, seen = [], set()
    for path in map(Path, paths):
        if not path.exists():
            report.skip(path, "no such file or folder")
            continue
        for skill in find(path):
            if skill.real not in seen:
                seen.add(skill.real)
                skills.append(skill)
    for skill in skills:
        check(report, skill, args.portable)
    if skills:
        custom_fields(report, skills, args.portable)
        collisions(report, skills)
        budget(report, skills, args.context)
        overlaps(report, skills, args.overlap)
    for path in map(Path, paths):
        count_synced(report, path)
    if not skills:
        report.note("No SKILL.md was found. Pass the folder that holds the skills, for example: audit.py .claude/skills path/to/plugin/skills")
    return report.finish(args)


# --- Finding skills ------------------------------------------------------------

def config_home():
    """~/.claude, or the folder that CLAUDE_CONFIG_DIR names. Claude Code reads one of them, not both."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def unusable_home():
    value = os.environ.get("CLAUDE_CONFIG_DIR", "")
    if value.startswith("~"):
        return f"CLAUDE_CONFIG_DIR is '{value}'. Claude Code does not expand the ~, so it makes a new folder of that name in each project. Write the full path."
    return ""


def synced(path):
    """Is this below the folder where Claude Code keeps the skills from claude.ai? They load from there, as `anthropic-skills:<name>`,
    and the next sync overwrites every change. https://code.claude.com/docs/en/skills#how-synced-skills-behave (read 2026-12-24)"""
    parts = [part.lower() for part in Path(path).parts]
    return any(a == "skills" and b in ("synced", ".trash") for a, b in zip(parts, parts[1:]))


class Skill:
    def __init__(self, file):
        self.file, self.folder = file, file.parent
        self.real = file.resolve()
        self.shown = home_relative(file)
        above = [p for p in self.real.parents if p.name == "skills"]
        self.root = next((p for p in above), self.real.parent.parent)  # the skills folder it belongs to
        self.fields, self.text, self.listing, self.hidden = {}, "", "", False
        own = self.root.parent.name == ".claude" or self.root == (config_home() / "skills").resolve()
        self.kind = "synced" if synced(self.real) else "claude" if own else "plugin" if manifest(self.root.parent) else "other"

    @property
    def key(self):
        return str(self.fields.get("name") or self.real.parent.name).strip()


def manifest(folder):
    for parent in (folder, *folder.parents[:3]):
        if (parent / ".claude-plugin" / "plugin.json").is_file():
            return parent
    return None


def home_relative(path):
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return path.as_posix()


def find(path):
    """Every SKILL.md under a path. A SKILL.md below another skill is an example or a template, not a skill."""
    if path.is_file():
        return [Skill(path)] if path.name.lower() == "skill.md" else []
    found = []
    for folder, dirs, files in os.walk(path, followlinks=False):
        if "SKILL.md" in files:
            found.append(Skill(Path(folder) / "SKILL.md"))
            dirs[:] = []
            continue
        # A skill folder may be a link to a folder elsewhere; Claude Code follows it.
        found += [Skill(Path(folder) / d / "SKILL.md") for d in dirs if (Path(folder) / d).is_symlink() and (Path(folder) / d / "SKILL.md").is_file()]
        dirs[:] = sorted(d for d in dirs if d not in apei_report.SKIP_DIRS and not (Path(folder) / d).is_symlink()
                         and (synced(path) or not synced(Path(folder).resolve() / d)))
    return sorted(found, key=lambda s: s.shown)


def count_synced(report, path):
    """The skills from claude.ai are not judged, but they take their share of the listing."""
    if synced(path) or not (path / "synced").is_dir():
        return
    size = count = 0
    for file in sorted((path / "synced").glob("[!.]*/[!.]*/SKILL.md")):
        match = re.match(r"---[ \t]*\r?\n(.*?)(?:^|\n)---", apei_report.read_text(file) or "", re.S)
        fields = parse(match.group(1), lambda *_: None) if match else None
        count, size = count + 1, size + len(file.parent.name) + min(len(str((fields or {}).get("description") or "")), LISTING_LIMIT)
    if count:
        report.note(f"{count} skill(s) synced from claude.ai in {home_relative(path / 'synced')} were not judged: the next sync overwrites changes there. Their descriptions add about {size:,} characters to the same listing. "
                    "Edit them on claude.ai; `syncClaudeAiSkills: false` in your user settings stops the sync.")


# --- One skill -----------------------------------------------------------------

def check(report, skill, portable):
    try:
        data = skill.file.read_bytes()
    except OSError as error:
        report.skip(skill.shown, f"cannot be read ({error.strerror})")
        return
    report.checked += 1
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        line = data[:error.start].count(b"\n") + 1
        report.add("HIGH", "not-utf8", skill.shown, line, "This file is not UTF-8, so characters are lost or the skill is refused. Save it as UTF-8.")
        text = data.decode("utf-8", "replace")
    skill.text = text
    lines = text.splitlines()
    add = lambda severity, rule, line, message, evidence="": report.add(severity, rule, skill.shown, line, message, evidence, lines)

    match = re.match(r"---[ \t]*\r?\n(.*?)(?:^|\n)---[ \t]*(?:\r?\n|\Z)", text, re.S)
    if not match:
        add("HIGH", "no-frontmatter", 1, "There is no frontmatter between `---` lines that starts on line 1. Claude Code then treats the whole file as text and has no description to match.")
        return
    fields = parse(match.group(1), add)
    if fields is None:
        return
    skill.fields = fields
    skill.hidden = str(fields.get("disable-model-invocation", "")).lower() in ("true", "yes", "on", "1")
    at = lambda name: fields.lines.get(name, 0) + 1

    check_name(add, skill, at, portable)
    check_fields(add, fields, at, portable)
    check_description(add, skill, at, portable)
    body = text[match.end():]
    check_links(add, skill, body, text[:match.end()].count("\n"))
    count, tokens = body.count("\n") + 1, len(body) // 4
    if count > BODY_LINES or tokens > BODY_TOKENS:
        over = f"{count} lines (the docs advise under {BODY_LINES})" if count > BODY_LINES else f"about {tokens} tokens"
        add("LOW", "long-body", 0, f"The body is {over}. It stays in context after loading, and after a compaction only the first {BODY_TOKENS:,} tokens come back. Keep the rules at the top and move detail to a file that is read when needed.")


def parse(source, add):
    """The fields, or None when no YAML reader accepts them."""
    try:
        fields = apei_yaml.load(source)
    except (apei_yaml.YamlError, RecursionError) as error:
        repaired = "\n".join(re.sub(r"^([A-Za-z_][\w-]*):[ \t]+(?![\"'|>])(\S.*?)[ \t]*$", lambda m: f"{m[1]}: '" + m[2].replace("'", "''") + "'", line) for line in source.replace("\r\n", "\n").split("\n"))
        line = getattr(error, "line", 1) + 1
        reason = re.sub(r"^line \d+: ", "", str(error)) or "nested too deeply"
        try:
            fields = apei_yaml.load(repaired)
        except (apei_yaml.YamlError, RecursionError):
            add("HIGH", "invalid-yaml", line, f"The frontmatter is not valid YAML ({reason}). Claude Code loads the skill without any field, so it never matches a request. Put the value in quotes.")
            return None
        add("MEDIUM", "invalid-yaml", line, f"This is not valid YAML ({reason}). The validator of Claude Code 2.1.357 lets it pass, but strict readers such as claude.ai uploads and other agents reject the file. Put the value in quotes.")
    if not isinstance(fields, apei_yaml.Map):
        add("HIGH", "invalid-yaml", 2, "The frontmatter is not a list of `field: value` lines, so no field is read.")
        return None
    return fields


def check_name(add, skill, at, portable):
    folder, name = skill.real.parent.name, skill.fields.get("name")
    line = at("name")
    if name is None:
        if portable:
            add("HIGH", "missing-name", 1, "`name` is required by the Agent Skills format. Use the folder name.")
    else:
        name = str(name)
        if HIDDEN.search(name):
            add("HIGH", "refused-name", line, "The name holds a character that Claude Code refuses (invisible, control, `<`, `>`, or a double space), so typing it does not start the skill.")
        elif name != folder:
            add("MEDIUM" if portable else "LOW", "name-mismatch", line, f"`name` is '{name}' but the folder is '{folder}'. Claude Code accepts that; the Agent Skills format wants them equal, and people look for the skill under the wrong name.")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) and not HIDDEN.search(name):
            add("HIGH" if portable else "LOW", "name-format", line, f"'{name}' is not lowercase letters, digits, and single hyphens, which uploads and other agents require.")
        if len(name) > NAME_LIMIT:
            add("HIGH" if portable else "MEDIUM", "name-length", line, f"The name has {len(name)} characters; the Agent Skills limit is {NAME_LIMIT}.")
    if skill.kind == "claude":
        reserved = next((NEVER_LOADS[n.lower().split(":")[0]] for n in (folder,) if n.lower().split(":")[0] in NEVER_LOADS), None)
        command = next((n for n in (name, folder) if n in BUILTIN | BUNDLED), None)
        if reserved:
            add("HIGH", "reserved-name", 0, f"Claude Code keeps the name '{folder}' for {reserved} and does not load a skill of yours with it. Rename the folder.")
        elif command:
            what = "bundled skill" if command in BUNDLED else "built-in command"
            add("MEDIUM", "builtin-name", line, f"/{command} is a {what} (commands page, 23 December 2026), and this skill replaces it on this machine. Rename it unless that is what you want.")


def check_fields(add, fields, at, portable):
    for field in fields:
        if portable and field not in SPEC_FIELDS:
            add("HIGH", "not-portable", at(field), f"`{field}` is not in the Agent Skills format. claude.ai uploads and the Skills API refuse the file for it. Allowed: {', '.join(sorted(SPEC_FIELDS))}.")
        elif (meant := misread(fields, field)):
            add("MEDIUM", "misspelled-field", at(field), f"Claude Code ignores `{field}` without a message. Did you mean `{meant}`?")
    text = fields.get("compatibility")
    if isinstance(text, str) and len(text) > COMPATIBILITY_LIMIT:
        add("HIGH" if portable else "MEDIUM", "compatibility-length", at("compatibility"), f"`compatibility` has {len(text)} characters; the limit is {COMPATIBILITY_LIMIT}.")
    if "metadata" in fields and not isinstance(fields["metadata"], dict):
        add("MEDIUM", "metadata-shape", at("metadata"), "`metadata` must be a map of keys and values; Claude Code drops any other value.")


def meant_field(field):
    plain = re.sub(r"(?<=[a-z])(?=[A-Z])", "-", field).lower().replace("_", "-")
    if plain in WRONG_FIELD:
        return WRONG_FIELD[plain]
    if plain in CLAUDE_FIELDS:
        return plain
    close = difflib.get_close_matches(plain, CLAUDE_FIELDS, 1, 0.82)
    return close[0] if close else None


def misread(fields, field):
    """The field that a name was meant to be, unless it is somebody's own field."""
    if field in CLAUDE_FIELDS or not (meant := meant_field(str(field))) or meant in fields:
        return None
    if field == "tools" and not re.search(r"\b(?:Read|Write|Edit|Bash|Grep|Glob|WebFetch|WebSearch|Agent|Task)\b", str(fields[field])):
        return None  # some collections list the supported agents here
    return meant


def check_description(add, skill, at, portable):
    fields, line = skill.fields, at("description")
    description = fields.get("description")
    if description is None or not str(description).strip():
        if portable or not skill.hidden:
            add("HIGH", "missing-description", 1, "There is no description, so Claude sees the first line of the body instead and cannot tell when to use the skill.")
        return
    description, extra = str(description).strip(), str(fields.get("when_to_use") or "").strip()
    skill.listing = f"{description} {extra}".strip()
    if len(description) > DESCRIPTION_LIMIT:
        add("HIGH" if portable else "MEDIUM", "description-length", line, f"The description has {len(description)} characters; the Agent Skills limit is {DESCRIPTION_LIMIT}, and uploads refuse more.")
    if len(skill.listing) > LISTING_LIMIT and not skill.hidden:
        add("MEDIUM", "listing-cut", line, f"description and when_to_use have {len(skill.listing)} characters; Claude Code cuts them at {LISTING_LIMIT}, so Claude never sees the end.", "never seen: " + skill.listing[LISTING_LIMIT:LISTING_LIMIT + 80])
    if re.search(r"<[a-zA-Z/][^>]*>", description):
        add("HIGH" if portable else "LOW", "angle-brackets", line, "Claude Code shows `<` and `>` in a description as `&lt;` and `&gt;`, and uploads refuse them. Write [name] instead.")
    letters = [c for c in skill.listing if c.isalpha()]
    if skill.hidden or sum(c.isascii() for c in letters) < 0.7 * len(letters) or len(description) > 80 and len(ENGLISH.findall(description)) < 2:
        return  # nobody matches a request against it, or it is not in English and these patterns say nothing
    if not extra and not WHEN.search(description):
        add("LOW", "missing-when", line, "The description says what the skill does but not when to use it. If Claude does not choose the skill by itself, add a sentence such as \"Use when ...\" with the words a user would say.")
    elif len(skill.listing) > 20 and all(ONLY_WHEN.match(part.strip()) for part in re.split(r"[.;!?]\s+|\s+[\u2014\u2013-]{1,2}\s+|:\s", description) if part.strip()):
        add("LOW", "missing-what", line, "The description says when to use the skill but not what it does. The docs ask for both; put the purpose first.")
    # "Use when you need to: (1) ... (2) ..." numbers the occasions, not the steps.
    steps = {int(m[1] or m[2]) for m in STEP.finditer(description) if not re.search(r"\b(?:when|if|for|to|needs?)\b[^.]*$", description[:m.start()], re.I)}
    words = {w.lower() for w in SEQUENCE.findall(description)}
    if len(steps) >= 3 and {1, 2, 3} <= steps or len(words) >= 3 or len(re.findall(r"\s(?:\u2192|->|=>)\s", description)) >= 3:
        add("LOW", "lists-steps", line, "The description lists the steps of the workflow. They do not help Claude to choose the skill and cost space in every session. Keep them in the body.")
    if match := FIRST_PERSON.search(description):
        add("LOW", "first-person", line, "The description speaks in the first or second person. It goes into the system prompt, so the docs ask for the third person (\"Processes files\").", match.group(0))


LINK = re.compile(r"\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
OWN = re.compile(r"\$\{?(?:CLAUDE_)?SKILL_DIR\}?/([\w./-]*\w\.\w+)")
SPAN = re.compile(r"`(?:\./)?((?:references?|assets|templates|resources)/[\w./-]*\w\.(?:md|txt|json|ya?ml|py|sh|js|html|csv))`")

# The file belongs to an example, to another skill, or is written by the skill itself.
NOT_HERE = re.compile(r"\bexamples?\b|\be\.g\.|\bsuch as\b|\bemits?\b|\bsav(?:e|es|ed)\b|\bwrites?\b|\bcreates?\b|\bcache\b|\bif (?:the|it|present|you|`)|\bskill(?:'s)?\b.*`", re.I)


@functools.lru_cache(maxsize=None)
def neighbours(root):
    """Files such as `references/x.md` that some skill in the same folder has."""
    found = set()
    for skill in filter(Path.is_dir, root.iterdir()):
        for name in ("reference", "references", "assets", "templates", "resources"):
            for folder, _, files in os.walk(skill / name):
                found.update((Path(folder) / f).relative_to(skill).as_posix() for f in files)
    return found


def check_links(add, skill, body, offset):
    """Links and named files that are not in the skill folder."""
    fence, reported = "", set()
    for number, line in enumerate(body.splitlines(), offset + 1):
        mark = re.match(r"\s*(```+|~~~+)", line)
        if mark:
            fence = "" if fence and mark.group(1).startswith(fence) else fence or mark.group(1)
        targets = [("HIGH", t) for t in OWN.findall(line)]
        if not fence:
            clean = re.sub(r"`[^`]*`", "", line)
            targets += [("HIGH", t) for t in LINK.findall(clean)]
            if not NOT_HERE.search(line):
                targets += [("MEDIUM", t) for t in SPAN.findall(re.sub(r"\[[^\]]*\]\([^)]*\)", "", line)) if t not in neighbours(skill.root)]
        for severity, target in targets:
            path = unquote(target.split("#")[0].split("?")[0])
            if not path or re.match(r"[a-z][\w+.-]*:|/|~", path, re.I) or re.search(r"[{}$*<>|]|\.\.\.", path) or path in reported:
                continue
            if not re.search(r"\.\w{1,8}$|/$", path):
                continue  # [text](word) is usually a placeholder, and a page of a website
            if not (skill.folder / path).exists() and not (skill.real.parent / path).exists():
                reported.add(path)
                add(severity, "missing-file", number, f"{path} is not in the skill folder, so Claude is sent to a file that does not exist.")


# --- All skills together -------------------------------------------------------

def custom_fields(report, skills, portable):
    unknown = defaultdict(list)
    for skill in skills:
        for field in skill.fields:
            if field not in CLAUDE_FIELDS and not misread(skill.fields, field):
                unknown[str(field)].append(skill)
    if unknown and not portable:
        names = ", ".join(f"{field} ({len(where)})" for field, where in sorted(unknown.items(), key=lambda i: (-len(i[1]), i[0]))[:12])
        report.note(f"Fields that Claude Code ignores (number of skills): {names}. Put your own data under `metadata:`.")
    for skill in skills:
        depth = len(skill.real.parent.relative_to(skill.root).parts) if skill.root in skill.real.parents else 1
        if depth > 1 and skill.kind not in ("other", "synced") and not listed_folder(skill):
            report.add("MEDIUM", "nested-skill", skill.shown, 0, f"Claude Code reads only {skill.root.name}/<skill>/SKILL.md. This one is {depth - 1} level(s) deeper, so it does not load. Move the folder up, or list its parent under `skills` in plugin.json.")


def listed_folder(skill):
    """True when a plugin manifest names a folder above the skill, or the plugin that owns it is not found."""
    base = manifest(skill.root.parent)
    if skill.kind == "claude" or base is None:
        return False
    names = [base / ".claude-plugin" / "plugin.json", *(p / ".claude-plugin" / "marketplace.json" for p in (base, *base.parents[:3]))]
    text = " ".join(filter(None, map(apei_report.read_text, names)))
    parts = skill.real.parent.relative_to(skill.root).parts
    return any("/".join(parts[:n]) in text for n in range(1, len(parts) + 1))


def collisions(report, skills):
    """Personal beats project for the same name; two folders of one place cannot share a name either."""
    home, places = (config_home() / "skills").resolve(), defaultdict(list)
    for skill in skills:
        if skill.kind == "synced":
            continue  # they have a prefix of their own
        for name in {skill.key.lower(), skill.real.parent.name.lower()} if skill.kind == "claude" else {skill.key.lower()}:
            places[name].append(skill)
    for name, group in places.items():
        personal = [s for s in group if s.root == home]
        for skill in group:
            same = [s for s in group if s is not skill and s.root == skill.root and (skill.kind != "other" or s.real.parent.parent == skill.real.parent.parent)]
            if skill.kind == "claude" and personal and skill.root != home:
                severity = "LOW" if skill.text == personal[0].text else "HIGH"
                report.add(severity, "shadowed-skill", skill.shown, 0, f"{home_relative(home)} also has '{name}'. The personal one wins, so this one does not run as /{name} on this machine." + (" The two files are the same today." if severity == "LOW" else ""))
            elif same and skill.shown > same[0].shown:
                report.add("MEDIUM", "duplicate-name", skill.shown, skill.fields.lines.get("name", 0) + 1 if skill.fields else 0, f"{same[0].shown} uses the name '{name}' too, so /{name} can start only one of them.")


def budget(report, skills, context):
    limit = max(1, int(context * 0.01 * 4)) if context != 200_000 else LISTING_FALLBACK
    groups = defaultdict(list)
    for skill in skills:
        if not skill.hidden and skill.fields:
            groups[skill.root].append((len(skill.real.parent.name) + min(len(skill.listing), LISTING_LIMIT), skill))
    if not groups:
        return
    report.note(f"Listing cost (names and descriptions, in every session; all skills of a user share about {limit:,} characters, 1% of a {context:,}-token window at 4 characters per token):")
    ranked = sorted(groups.items(), key=lambda i: -sum(size for size, _ in i[1]))
    for root, items in ranked[:8]:
        total, items = sum(size for size, _ in items), sorted(items, key=lambda i: -i[0])
        report.note(f"  {home_relative(root)}: {total:,} characters in {len(items)} skill(s), {100 * total // limit}% of that")
        if len(items) > 1:
            report.note("    most expensive: " + ", ".join(f"{s.key} {size}" for size, s in items[:5]))
        if total > limit:
            severity = "MEDIUM" if total > 5 * limit else "LOW"
            report.add(severity, "listing-budget", home_relative(root), 0, f"The {len(items)} descriptions here need {total:,} characters, and the listing holds about {limit:,}. Claude Code then drops descriptions, least-used skills first, and those skills stop being chosen. Shorten them, split the plugin, or set `disable-model-invocation: true` on skills only people start.")
    if len(ranked) > 8:
        report.note(f"  ... and {len(ranked) - 8} more folder(s)")


def words(text):
    """Content words, cut to a crude stem so that `reviews` and `reviewing` meet."""
    result = []
    for word in WORD.findall(text.lower()):
        word = word.strip(".-")
        if word in STOP or len(word) < 2:
            continue
        for end in ("ations", "ation", "ings", "ing", "ies", "ers", "er", "ed", "es", "s"):
            if word.endswith(end) and len(word) - len(end) >= 4:
                word = word[:-len(end)]
                break
        result.append(word)
    return result


def similar_pairs(texts):
    """[(similarity, index, index)] for every pair that shares words: cosine of TF-IDF vectors."""
    bags = [Counter(words(t)) for t in texts]
    spread = Counter(w for bag in bags for w in bag)
    vectors = []
    for bag in bags:
        vector = {w: (1 + math.log(n)) * math.log(1 + len(bags) / spread[w]) for w, n in bag.items()}
        size = math.sqrt(sum(v * v for v in vector.values())) or 1
        vectors.append({w: v / size for w, v in vector.items()})
    where = defaultdict(list)
    for i, vector in enumerate(vectors):
        for w, v in vector.items():
            where[w].append((i, v))
    result = []
    common = max(50, len(bags) // 5)  # a word that a fifth of a large collection uses tells nothing apart
    for i, vector in enumerate(vectors):
        scores = defaultdict(float)
        for w, v in vector.items():
            if len(where[w]) <= common:
                for j, other in where[w]:
                    if j > i:
                        scores[j] += v * other
        result += [(s, i, j) for j, s in scores.items() if s >= 0.2 and len(bags[i]) >= 4 and len(bags[j]) >= 4]
    return sorted(result, reverse=True)


def overlaps(report, skills, threshold):
    """Compares what is listed together: descriptions with the same text in two copies of one skill are left out."""
    unique = {}
    for skill in skills:
        if skill.listing and not skill.hidden:
            unique.setdefault((skill.key.lower(), skill.listing), skill)
    listed = list(unique.values())
    pairs = similar_pairs([f"{s.key.replace('-', ' ')} {s.listing}" for s in listed])
    pairs = [(score, listed[i], listed[j]) for score, i, j in pairs if listed[i].key.lower() != listed[j].key.lower()]
    for score, a, b in pairs:
        if score < threshold:
            break
        report.add("MEDIUM", "overlapping-description", b.shown, b.fields.lines.get("description", 0) + 1, f"This description is nearly a copy of the one of '{a.key}' ({score:.2f} word overlap). Claude chooses by these words only. Merge the two skills, or say in each when to take the other.")
    if pairs and len(listed) > 2:
        report.note("Closest descriptions (word overlap, 1.00 = same words): " + "; ".join(f"{a.key} / {b.key} {score:.2f}" for score, a, b in pairs[:3]))


if __name__ == "__main__":
    apei_report.run(main)
