#!/usr/bin/env python3
"""Checks a project's Claude Code setup for parts that silently do nothing.

A stale command in CLAUDE.md, a hook whose script is missing, a matcher that never
matches, or a hook that needs an uninstalled `jq` produces no error in a session.
This script finds those, and estimates what the setup adds to every session's context.

    audit_setup.py [project]          audit the project (default: current directory)
    audit_setup.py --user             also count ~/.claude in the context estimate
    audit_setup.py --max-tokens 4000  fail when the startup estimate is above a budget

Read-only and offline; it never runs a hook. Exit code: 0 = no HIGH finding,
1 = HIGH finding or budget exceeded, 2 = usage error. Standard library only.
"""

import argparse
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

HIGH, MEDIUM, NOTE = "HIGH", "MEDIUM", "NOTE"

# https://code.claude.com/docs/en/hooks (checked 2026-12-22)
EVENTS = """SessionStart Setup InstructionsLoaded UserPromptSubmit UserPromptExpansion MessageDisplay PreToolUse
PermissionRequest PostToolUse PostToolUseFailure PostToolBatch PermissionDenied Notification SubagentStart SubagentStop
TaskCreated TaskCompleted Stop StopFailure Interrupt TeammateIdle ConfigChange CwdChanged DirectoryAdded FileChanged
WorktreeCreate WorktreeRemove PreCompact PostCompact SessionEnd Elicitation ElicitationResult PreModelSwitch
PostModelSwitch PreSkillShellCommand""".split()
TOOL_EVENTS = {"PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionRequest", "PermissionDenied"}

# https://platform.claude.com/docs/en/about-claude/model-deprecations (checked 2026-12-22)
RETIRED = re.compile(r"claude-(?:2(?:\.\d)?|instant|3(?:-\d)?-(?:opus|sonnet|haiku)|opus-4-1|opus-4-2025|opus-4-0|sonnet-4-2025|sonnet-4-0|sonnet-4-5)[\w.-]*")
SECRET = re.compile(r"sk-ant-[\w-]{24,}|sk-(?:proj|svcacct|admin)-[\w-]{24,}|\bsk-[A-Za-z0-9]{32,}|A(?:KIA|SIA)[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{36}|github_pat_\w{60,}|glpat-[\w-]{20,}|xox[abps]-[\w-]{20,}|[sr]k_live_[A-Za-z0-9]{20,}|AIza[\w-]{35}|npm_[A-Za-z0-9]{36}")
# A password inside a connection string. Local databases with a default password are not worth an alarm.
URL_PASSWORD = re.compile(r"\w://[^\s/:@${}]*:[^\s/@${}]{4,}@(?!localhost|127\.|\[::1\]|host\.docker\.internal)")
SECRET_NAME = re.compile(r"token|secret|password|api[_-]?key|authorization", re.I)
NOT_A_SECRET = re.compile(r"[_-](?:url|uri|file|path|dir|endpoint|host|name|id|type|ttl|expiry|expires|header|prefix)$", re.I)
PLACEHOLDER = re.compile(r"example|placeholder|your[-_ ]|x{6,}|<[^>]+>|\.\.\.", re.I)

# https://code.claude.com/docs/en/memory: "target under 200 lines per CLAUDE.md file"
MEMORY_LINES = 200
LISTING_LIMIT = 1536  # description + when_to_use are cut here in the skill listing


class Audit:
    def __init__(self, root):
        self.root = root
        self.findings = []
        self.context = []  # (group, label, characters)

    def add(self, severity, rule, path, message, line=None):
        try:
            shown = Path(path).resolve().relative_to(self.root).as_posix()
        except ValueError:
            shown = str(path)
        self.findings.append({"severity": severity, "rule": rule, "file": shown, "line": line, "message": message})


def live_secret(value):
    found = SECRET.search(value)
    return bool(found and not PLACEHOLDER.search(found.group(0)) or URL_PASSWORD.search(value) and not PLACEHOLDER.search(value))


def section(audit, path, data, key):
    """data[key] when it is an object; reports any other shape instead of crashing on it."""
    value = data.get(key)
    if value is not None and not isinstance(value, dict):
        audit.add(HIGH, "invalid-shape", path, f"`{key}` must be a JSON object")
    return value if isinstance(value, dict) else {}


def items(value):
    return value if isinstance(value, list) else []


def read(path):
    try:
        return Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def frontmatter(text):
    """Top-level scalar fields only; enough for name, description, paths, and flags."""
    match = re.match(r"---\r?\n(.*?)\r?\n---\s*(?:\n|$)", text, re.S)
    if not match:
        return None, text
    fields, key = {}, None
    for line in match.group(1).splitlines():
        top = re.match(r"([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if top:
            key = top.group(1)
            value = top.group(2).strip()
            fields[key] = "" if value in (">", "|", ">-", "|-", ">+", "|+") else value.strip("\"'")
        elif key and line.strip():
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields, text[match.end():]


def without_code(text):
    """Blanks fenced blocks and code spans, keeping line numbers."""
    text = re.sub(r"^(```|~~~).*?^\1[^\n]*$", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S | re.M)
    return re.sub(r"`[^`\n]*`", "", text)


# --- Memory files --------------------------------------------------------------

def load_memory(audit, path, hops=0, seen=None):
    """Returns the characters loaded by a memory file, following @imports (4 hops)."""
    seen = seen if seen is not None else set()
    real = Path(path).resolve()
    if real in seen:
        return 0
    seen.add(real)
    text = read(path)
    if text is None:
        return 0
    total = len(re.sub(r"<!--.*?-->", "", text, flags=re.S))
    for number, line in enumerate(without_code(text).splitlines(), 1):
        for target in re.findall(r"(?:^|\s)@((?:[^\s\\]|\\ )+)", line):
            target = target.rstrip(".,;:!?)\"'").replace("\\ ", " ")
            imported = Path(os.path.expanduser(target)) if target.startswith("~") else Path(path).parent / target
            if not target or not imported.is_file():
                # "@scope/package" and "@someone" are ordinary text, so only report what looks like a file.
                known_folder = "/" in target and "." in target.rsplit("/", 1)[1] and (Path(path).parent / target.split("/")[0]).is_dir()
                if re.search(r"\.(md|mdc|markdown|txt)$", target, re.I) or known_folder or re.match(r"(~|\.{1,2})/.*\.\w+$", target):
                    audit.add(HIGH, "missing-import", path, f"@{target} does not exist, so nothing is imported", number)
            elif hops >= 4:
                audit.add(MEDIUM, "import-depth", path, f"@{target} is more than 4 hops deep and is not loaded", number)
            else:
                total += load_memory(audit, imported, hops + 1, seen)
    return total


def package_scripts(root):
    names, found = set(), False
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "dist", "build", "vendor", ".next")]
        if Path(folder).relative_to(root).parts[3:]:
            dirs[:] = []
        if "package.json" in files:
            try:
                names |= set((json.loads(read(Path(folder) / "package.json")) or {}).get("scripts") or {})
                found = True
            except (ValueError, AttributeError, TypeError):
                pass
    return names if found else None


def make_targets(root):
    """Target names in the Makefile, or None when they cannot be listed completely."""
    name = next((n for n in ("GNUmakefile", "makefile", "Makefile") if (root / n).is_file()), None)
    if name is None:
        return None
    text = read(root / name) or ""
    for included in re.findall(r"^[-s]?include\s+(.+)$", text, re.M):
        for part in included.split("#")[0].split():
            extra = read(root / part)
            if extra is None or re.search(r"^[-s]?include\s", extra, re.M):
                return None
            text += "\n" + extra
    if re.search(r"\$\(eval\b", text):
        return None
    targets = set()
    for left, right in re.findall(r"^([^\s:=#][^:=#\n]*)::?(?!=)([^=\n]*)$", text, re.M):
        names = right.split() if left.strip() == ".PHONY" else left.split()
        if any("%" in n or "$" in n for n in names):
            return None
        targets.update(names)
    return targets


PROGRAMS = set("eslint tslint tsc vitest jest prettier next vite biome tsx playwright turbo nx webpack rollup".split())


def stale_commands(command, scripts, targets):
    """Messages for npm scripts and make targets in a command that do not exist."""
    if scripts is not None:
        for tool, script in re.findall(r"\b(npm|pnpm|yarn|bun) run ([^\s;&|<>()'\"]+)", command):
            script = script.rstrip(".,:")
            if script in scripts or not re.fullmatch(r"[A-Za-z][\w:-]*", script):
                continue
            # `yarn run` and `bun run` also start installed programs such as eslint.
            if tool in ("yarn", "bun") and script in PROGRAMS:
                continue
            if tool in ("yarn", "bun") and ":" not in script and not difflib.get_close_matches(script, scripts, 1, 0.7):
                continue
            yield f"no package.json defines the script '{script}'"
        if re.search(r"(?:^|&&\s*)npm (?:test|t)(?=\s|$)", command) and "test" not in scripts:
            yield "no package.json defines the script 'test'"
    if targets is not None and not re.search(r"\bcd\s", command):
        for target in re.findall(r"(?:^|&&\s*)make ([a-z][\w-]*)(?![\w.=/-])", command):
            if target not in targets:
                yield f"the Makefile has no target '{target}'"


def check_memory(audit, path, scripts, targets):
    text = read(path)
    if text is None:
        return
    lines = text.splitlines()
    if len(lines) > MEMORY_LINES:
        audit.add(MEDIUM, "long-memory", path, f"{len(lines)} lines; the docs target is under {MEMORY_LINES}. Move topic-specific rules to .claude/rules/ with paths:, and procedures to skills")
    fenced = False
    for number, line in enumerate(lines, 1):
        fence = re.match(r"\s*(```|~~~)", line)
        if fence:
            fenced = not fenced
        if live_secret(line):
            audit.add(HIGH, "credential", path, "contains a live-looking credential", number)
        for model in RETIRED.findall(line):
            if not re.search(r"retired|deprecated|don't|do not|never|legacy", line, re.I):
                audit.add(MEDIUM, "retired-model", path, f"{model} is retired; API requests for it fail", number)
        # Outside a code block only `code spans` are commands; "make sure" is English.
        commands = [] if fence else [line.strip().removeprefix("$ ")] if fenced else re.findall(r"`([^`]+)`", line)
        for command in commands:
            for message in stale_commands(command.strip(), scripts, targets):
                audit.add(HIGH, "stale-command", path, message, number)
            token = command.strip()
            if re.fullmatch(r"(?:\./)?[\w.@-]+(?:/[\w.@-]+)+\.\w{1,6}", token) and not re.search(r"\b(your|my|example|path|foo|bar)\b", token):
                first = token.removeprefix("./").split("/")[0]
                if (audit.root / first).is_dir() and not (audit.root / token).exists() and not (path.parent / token).exists():
                    audit.add(MEDIUM, "stale-path", path, f"{token} does not exist", number)


# --- Hooks and settings --------------------------------------------------------

SCRIPT_FILE = re.compile(r"\.(?:sh|bash|py|js|mjs|cjs|ts|mts|ps1|rb)$")
INTERPRETER = re.compile(r"(?:.*/)?(?:bash|sh|zsh|python[\d.]*|py|node|bun|deno|pwsh|powershell|ruby|tsx|ts-node)(?:\.exe)?$", re.I)
RUNNERS = {"npx", "bunx", "uvx", "env", "nice", "nohup", "exec", "time", "sudo"}  # start the command that follows
RUN_PAIRS = {("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("pnpm", "exec"), ("pnpm", "dlx"), ("bun", "run"), ("deno", "run")}
VALUE_FLAGS = {"-executionpolicy", "-ep", "-windowstyle", "-r", "--require", "--import", "--loader", "--with", "--python",
               "--extra", "--group", "--directory", "--project", "--env-file", "-w", "-x", "-p", "--package"}


def skip_flags(words):
    """Drops leading options; returns None when an option means that no script file follows."""
    while words and words[0].startswith("-"):
        flag = words[0].lower()
        if flag in ("-c", "-m", "-e", "--eval", "-command", "-encodedcommand", "--print"):
            return None
        words = words[2:] if flag in VALUE_FLAGS else words[1:]
    return words


def script_word(words):
    """The script that one simple command runs, or None when it cannot be told."""
    launched = False
    while words:
        if re.match(r"\w+=", words[0]):
            words = words[1:]
        elif words[0] == "timeout":
            words = (skip_flags(words[1:]) or [])[1:]
        elif tuple(words[:2]) in RUN_PAIRS or words[0] in RUNNERS:
            words = skip_flags(words[2 if tuple(words[:2]) in RUN_PAIRS else 1:])
            launched = True
        elif INTERPRETER.match(words[0]):
            words = skip_flags(words[1:])
            return words[0] if words and SCRIPT_FILE.search(words[0]) else None
        else:
            # A bare name is looked up on PATH, so only a path (or `uv run x.py`) names a project file.
            return words[0] if SCRIPT_FILE.search(words[0]) and ("/" in words[0] or launched) else None
    return None


def hook_script(command, root, plugin_root, args=None):
    """The script file a hook command runs, if it can be told statically."""
    def expand(text):
        for name, value in (("CLAUDE_PROJECT_DIR", root), ("CLAUDE_PLUGIN_ROOT", plugin_root), ("HOME", Path.home())):
            if value:
                text = re.sub(r"\$(?:\{" + name + r"\}|" + name + r"\b)", lambda _: str(value).replace("\\", "/"), text)
        return text

    if args:
        commands = [[command, *args]]
    else:
        if re.search(r"(\[|\btest)\s+-[efrx]\s|(^|[;&]\s*)cd\s", command):
            return None  # guarded by its own existence check, or relative to another folder
        lexer = shlex.shlex(re.sub(r"\\(?=[\w.])", "/", command), posix=True, punctuation_chars=True)
        lexer.whitespace_split, lexer.commenters = True, ""
        commands = [[]]
        try:
            for word in lexer:
                if word and set(word) <= set("();<>|&"):
                    commands.append([])
                else:
                    commands[-1].append(word)
        except ValueError:
            return None
    # Variables are filled in last, so that a space in the project path does not split a word.
    word = expand(next(filter(None, map(script_word, commands)), ""))
    if not word or "$" in word or "*" in word:
        return None
    word = os.path.expanduser(word)
    if os.name == "nt":
        word = re.sub(r"^/([A-Za-z])/", r"\1:/", word)  # Git Bash spelling of a drive
    path = Path(word)
    return path if path.is_absolute() else Path(root) / path


def dead_matcher(matcher):
    """True for a permission rule such as Bash(git *) used as a matcher, which only sees the tool name."""
    rule = re.match(r"([A-Z]\w*)\((.*[ *:./].*)\)$", matcher)
    if not rule:
        return False
    try:
        return not re.search(matcher, rule.group(1))
    except re.error:
        return True


def check_hooks(audit, path, hooks, plugin_root=None):
    if not isinstance(hooks, dict):
        audit.add(HIGH, "hook-shape", path, "`hooks` must be an object keyed by event name")
        return
    for event, groups in hooks.items():
        if event not in EVENTS:
            close = difflib.get_close_matches(event, EVENTS, 1, 0.6)
            audit.add(HIGH if close else MEDIUM, "unknown-event", path, f"'{event}' is not a documented hook event" + (f"; did you mean {close[0]}?" if close else ""))
        if not isinstance(groups, list):
            audit.add(HIGH, "hook-shape", path, f"{event} must be a list of {{matcher, hooks}} groups")
            continue
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                audit.add(HIGH, "hook-shape", path, f"{event}: each entry needs a `hooks` list")
                continue
            matcher = str(group.get("matcher") or "")
            if event in TOOL_EVENTS and dead_matcher(matcher):
                audit.add(HIGH, "dead-matcher", path, f"{event} matcher '{matcher}' never matches: matchers test the tool name only. Use matcher '{matcher.split('(')[0]}' with \"if\": \"{matcher}\"")
            if event == "PreToolUse" and matcher == "Bash":
                audit.add(NOTE, "powershell-gap", path, "a guard on Bash alone does not see the PowerShell tool; use 'Bash|PowerShell'")
            for hook in group["hooks"]:
                if not isinstance(hook, dict) or hook.get("type", "command") != "command":
                    continue
                command = str(hook.get("command", ""))
                extra = [str(a) for a in items(hook.get("args"))]
                parts = [command] + extra
                if any("${tool_input" in part for part in parts):
                    audit.add(HIGH, "no-substitution", path, f"{event}: ${{tool_input...}} is not filled in for command hooks; read the JSON on stdin")
                if extra and " " in command.strip() and not os.path.exists(command):
                    audit.add(HIGH, "exec-form", path, f"{event}: with `args`, '{command}' is started as one executable name; put the extra words in `args`")
                script = hook_script(command, audit.root, plugin_root, extra)
                body = command
                if script is not None:
                    if not script.exists():
                        audit.add(HIGH, "missing-script", path, f"{event} runs {script.name}, which does not exist; the hook fails and the action goes ahead")
                        continue
                    body += "\n" + (read(script) or "")
                code = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("#"))
                if re.search(r"(^|[|(;&]|\$\()\s*jq\s", code, re.M) and not re.search(r"\b(command -v|which|type|hash)\s+jq\b", code) and not shutil.which("jq"):
                    audit.add(HIGH, "missing-tool", path, f"{event} hook needs jq, which is not installed here; the hook fails and the action goes ahead")


def check_settings(audit, path):
    text = read(path)
    if text is None:
        return
    try:
        data = json.loads(text)
    except ValueError as error:
        audit.add(HIGH, "invalid-json", path, f"not valid JSON ({error}); the file is not applied")
        return
    if not isinstance(data, dict):
        audit.add(HIGH, "invalid-json", path, "settings must be a JSON object")
        return
    permissions = section(audit, path, data, "permissions")
    mode = permissions.get("defaultMode")
    if mode in ("auto", "bypassPermissions"):
        audit.add(MEDIUM, "ignored-mode", path, f"defaultMode '{mode}' is ignored in project settings; set it in ~/.claude/settings.json")
    for rule in items(permissions.get("allow")):
        if re.fullmatch(r"(Bash|PowerShell)(\(\s*(\*|:\*)?\s*\))?", str(rule)):
            audit.add(HIGH, "allow-everything", path, f"'{rule}' pre-approves every shell command for everyone who clones this project")
        elif re.match(r"Bash\((sudo|rm|curl|python3?|node|npx|bunx|uvx|pnpm dlx|ruby|perl|bash|sh|eval|xargs)[ :]?\*\)", str(rule)):
            audit.add(MEDIUM, "broad-allow", path, f"'{rule}' pre-approves arbitrary code; name the exact script or subcommand")
    for name, value in section(audit, path, data, "env").items():
        if live_secret(str(value)):
            audit.add(HIGH, "credential", path, f"env.{name} holds a live-looking credential")
    if "hooks" in data:
        check_hooks(audit, path, data["hooks"])


def check_mcp(audit, path):
    text = read(path)
    if text is None:
        return
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("the top level must be an object")
    except ValueError as error:
        audit.add(HIGH, "invalid-json", path, f"not a valid MCP configuration ({error})")
        return
    for name, server in section(audit, path, data, "mcpServers").items():
        if not isinstance(server, dict):
            continue
        if server.get("url") and not server.get("type"):
            audit.add(HIGH, "missing-type", path, f"server '{name}' has a url but no type, so it is read as stdio; add \"type\": \"http\"")
        if server.get("type") == "sse":
            audit.add(NOTE, "deprecated-transport", path, f"server '{name}' uses the deprecated SSE transport; use http if the server offers it")
        for group in ("env", "headers"):
            for key, value in section(audit, path, server, group).items():
                value = str(value)
                literal = "${" not in value and len(value) >= 12 and not PLACEHOLDER.search(value)
                if live_secret(value) or literal and SECRET_NAME.search(key) and not NOT_A_SECRET.search(key):
                    audit.add(HIGH, "credential", path, f"server '{name}' has a literal value in {group}.{key}; use ${{{key.upper().replace('-', '_')}}}")
        arguments = [str(a) for a in items(server.get("args"))]
        after_flag = [value for flag, value in zip(arguments, arguments[1:]) if re.match(r"--?[\w-]+$", flag) and SECRET_NAME.search(flag)
                      and not NOT_A_SECRET.search(flag) and not value.startswith("-") and "${" not in value and len(value) >= 12 and not PLACEHOLDER.search(value)]
        if after_flag or any(live_secret(part) for part in arguments):
            audit.add(HIGH, "credential", path, f"server '{name}' has a literal credential in args; use ${{VAR}}")
        if live_secret(str(server.get("url") or "")):
            audit.add(HIGH, "credential", path, f"server '{name}' has a literal credential in its url; use ${{VAR}}")
        command = " ".join([str(server.get("command", ""))] + arguments)
        if re.search(r"\b(npx|uvx|bunx)\b", command) and not re.search(r"@\d|==\d", command):
            audit.add(NOTE, "unpinned-server", path, f"server '{name}' runs whatever version is newest at start-up; pin it")


# --- Context estimate ----------------------------------------------------------

def add_components(audit, base, scope, report):
    for skill in sorted(Path(base).glob("skills/*/SKILL.md")):
        fields, _ = frontmatter(read(skill) or "")
        if fields is None:
            if report:
                audit.add(MEDIUM, "no-frontmatter", skill, "no YAML frontmatter on line 1; Claude falls back to the first line of text as the description")
            continue
        if fields.get("disable-model-invocation", "").lower() == "true":
            continue
        listing = (fields.get("description", "") + " " + fields.get("when_to_use", "")).strip()
        if report and len(listing) > LISTING_LIMIT:
            audit.add(MEDIUM, "truncated-description", skill, f"description is {len(listing)} characters; the listing cuts it at {LISTING_LIMIT}")
        audit.context.append(("skill descriptions", f"{scope}{skill.parent.name}", len(skill.parent.name) + len(listing[:LISTING_LIMIT])))
    for agent in sorted(Path(base).glob("agents/**/*.md")):
        fields, _ = frontmatter(read(agent) or "")
        if fields is None and agent.stem.upper() == "README":
            continue
        if not fields or not fields.get("name") or not fields.get("description"):
            if report:
                audit.add(HIGH, "incomplete-agent", agent, "a subagent needs `name` and `description` in its frontmatter")
            continue
        audit.context.append(("agent descriptions", f"{scope}{fields['name']}", len(fields["name"]) + len(fields["description"])))
    for rule in sorted(Path(base).glob("rules/**/*.md")):
        text = read(rule) or ""
        fields, _ = frontmatter(text)
        if not (fields and "paths" in fields):
            audit.context.append(("rules without paths:", f"{scope}{rule.name}", len(text)))


def main():
    parser = argparse.ArgumentParser(description="Find parts of a Claude Code setup that silently do nothing.")
    parser.add_argument("project", nargs="?", default=".")
    parser.add_argument("--user", action="store_true", help="include ~/.claude in the context estimate")
    parser.add_argument("--max-tokens", type=int, help="exit 1 when the startup estimate exceeds this")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()
    root = Path(args.project).resolve()
    if not root.is_dir():
        print(f"error: {args.project} is not a directory", file=sys.stderr)
        return 2

    audit = Audit(root)
    claude = root / ".claude"
    scripts = package_scripts(root)
    targets = make_targets(root)

    memory = [p for p in (root / "CLAUDE.md", claude / "CLAUDE.md", root / "CLAUDE.local.md") if p.exists()]
    agents_md = root / "AGENTS.md"
    if not memory and agents_md.exists():
        memory = [agents_md]
    elif memory and agents_md.exists() and not any("AGENTS.md" in without_code(read(p) or "") and re.search(r"@\S*AGENTS\.md", read(p) or "") for p in memory):
        same = (read(memory[0]) or "").strip() == (read(agents_md) or "").strip()
        audit.add(NOTE, "agents-md-unread", agents_md, "Claude Code reads CLAUDE.md and skips this file by default" + (" (identical today, but the copies can drift)" if same else "; anything stated only here is missed. Import it with @AGENTS.md"))
    seen = set()
    for path in memory:
        audit.context.append(("memory files", path.relative_to(root).as_posix(), load_memory(audit, path, 0, seen)))
        check_memory(audit, path, scripts, targets)
    for rule in sorted(claude.glob("rules/**/*.md")):
        check_memory(audit, rule, scripts, targets)

    for name in ("settings.json", "settings.local.json"):
        check_settings(audit, claude / name)
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", ".claude/settings.local.json", "CLAUDE.local.md"], capture_output=True) if shutil.which("git") else None
    if tracked is not None and tracked.stdout.strip():
        audit.add(MEDIUM, "tracked-local-file", root / tracked.stdout.decode().split()[0], "a personal local file is committed; add it to .gitignore and git rm --cached it")
    check_mcp(audit, root / ".mcp.json")
    if (root / ".claude-plugin").is_dir():
        text = read(root / "hooks" / "hooks.json")
        if text:
            try:
                data = json.loads(text)
                if not isinstance(data, dict):
                    raise ValueError("the top level must be an object")
                check_hooks(audit, root / "hooks" / "hooks.json", data.get("hooks", {}), root)
            except ValueError as error:
                audit.add(HIGH, "invalid-json", root / "hooks" / "hooks.json", f"not valid JSON ({error})")

    add_components(audit, claude, "", True)
    if args.user:
        home = Path.home() / ".claude"
        audit.context.append(("memory files", "~/.claude/CLAUDE.md", load_memory(Audit(root), home / "CLAUDE.md")))
        add_components(audit, home, "~/", False)

    order = {HIGH: 0, MEDIUM: 1, NOTE: 2}
    audit.findings.sort(key=lambda f: (order[f["severity"]], f["file"], f["line"] or 0))
    groups = {}
    for group, _, size in audit.context:
        count, total = groups.get(group, (0, 0))
        groups[group] = (count + 1, total + size)
    tokens = sum(total for _, total in groups.values()) // 4
    high = sum(1 for f in audit.findings if f["severity"] == HIGH)
    over = args.max_tokens is not None and tokens > args.max_tokens

    if args.json:
        largest = sorted(audit.context, key=lambda c: -c[2])[:10]
        print(json.dumps({"findings": audit.findings, "startup_tokens_estimate": tokens, "over_budget": over,
                          "largest": [{"kind": g, "name": n, "tokens_estimate": s // 4} for g, n, s in largest]}, indent=2))
        return 1 if high or over else 0

    for f in audit.findings:
        print(f"{f['severity']:<6} {f['file']}{':' + str(f['line']) if f['line'] else ''}  [{f['rule']}] {f['message']}")
    if audit.findings:
        print()
    print("Loaded into every session (estimate, 4 characters per token):")
    for group, (count, total) in sorted(groups.items(), key=lambda item: -item[1][1]):
        print(f"  {group:<22} {count:>3} item(s)  ~{total // 4} tokens")
    print(f"  {'total':<22} {len(audit.context):>3} item(s)  ~{tokens} tokens" + (f"  OVER the budget of {args.max_tokens}" if over else ""))
    for group, name, size in sorted(audit.context, key=lambda c: -c[2])[:3]:
        if size >= 2000:
            print(f"  largest: {name} (~{size // 4} tokens)")
    print(f"{high} high, {sum(1 for f in audit.findings if f['severity'] == MEDIUM)} medium, {sum(1 for f in audit.findings if f['severity'] == NOTE)} note(s)")
    return 1 if high or over else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
