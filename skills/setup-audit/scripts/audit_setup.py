#!/usr/bin/env python3
"""Checks a Claude Code setup for parts that silently do nothing, and for credentials in it.

A matcher that can never match, a hook script without the execute bit, a misspelled deny rule, or a rule
file with the wrong field produces no error in a session. This script finds those, and ends with a
summary: what loads at the start, what runs on events, and what never fires.

    audit_setup.py [project]          audit the project (default: current directory)
    audit_setup.py --user             also audit ~/.claude (or the folder in CLAUDE_CONFIG_DIR)
    audit_setup.py --installed        also audit the enabled plugins of that folder
    audit_setup.py --max-tokens 4000  fail when the startup estimate is above a budget

Read-only and offline; it never runs a hook and never prints a credential. Exit code: 0 = no HIGH finding,
1 = HIGH finding (MEDIUM with --strict) or budget exceeded, 2 = no configuration found, or a file could
not be read. Standard library only.
"""

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import difflib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
from collections import Counter  # noqa: E402
from pathlib import Path  # noqa: E402

import apei_report  # noqa: E402
import apei_yaml  # noqa: E402
from apei_mask import ISSUED, KEY_BLOCK, is_reference  # noqa: E402

HIGH, MEDIUM, LOW = "HIGH", "MEDIUM", "LOW"

# https://code.claude.com/docs/en/hooks (read 2026-12-23)
EVENTS = """SessionStart Setup SessionEnd UserPromptSubmit UserPromptExpansion PreSkillShellCommand PreToolUse PermissionRequest
PermissionDenied PostToolUse PostToolUseFailure PostToolBatch Notification MessageDisplay SubagentStart SubagentStop TaskCreated
TaskCompleted TeammateIdle Stop StopFailure Interrupt InstructionsLoaded ConfigChange CwdChanged DirectoryAdded FileChanged
WorktreeCreate WorktreeRemove PreCompact PostCompact PreModelSwitch PostModelSwitch Elicitation ElicitationResult""".split()
TOOL_EVENTS = {"PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionRequest", "PermissionDenied"}
IF_EVENTS = TOOL_EVENTS | {"PreSkillShellCommand"}  # "on other events, a hook with `if` set doesn't run"
NO_MATCHER = set("UserPromptSubmit PostToolBatch Stop TeammateIdle TaskCreated TaskCompleted WorktreeCreate WorktreeRemove MessageDisplay CwdChanged".split())
MATCHER_VALUES = {
    "SessionStart": "startup resume clear compact fork", "Setup": "init maintenance", "PreCompact": "manual auto", "PostCompact": "manual auto",
    "SessionEnd": "clear resume logout prompt_input_exit other", "DirectoryAdded": "slash_command register_repo_root", "Interrupt": "user session system",
    "ConfigChange": "user_settings project_settings local_settings policy_settings skills", "PreSkillShellCommand": "Bash PowerShell",
    "InstructionsLoaded": "session_start nested_traversal path_glob_match include compact"}
HOOK_TYPES = ("command", "http", "mcp_tool", "prompt", "agent")
GUARD_EVENTS = {"PreToolUse", "UserPromptSubmit", "PreSkillShellCommand"}

# https://code.claude.com/docs/en/tools-reference (read 2026-12-23)
TOOLS = set("""Agent Artifact AskUserQuestion Bash CodeHost CronCreate CronDelete CronList Edit EndConversation EnterPlanMode EnterWorktree
ExitPlanMode ExitWorktree Glob Grep ListAgents ListConnectors ListMcpResourcesTool ListPlugins ListSkills LSP McpEvents Monitor NotebookEdit
PowerShell propose_skills PushNotification Read ReadMcpResourceTool ReadNotifications RemoteTrigger REPL ReportFindings ScheduleWakeup
SearchMcpRegistry SearchPlugins SearchSkills SendMessage SendUserFile ShareOnboardingGuide Skill SubagentHandback SuggestConnectors
SuggestPluginInstall SuggestSkills TaskCreate TaskGet TaskList TaskStop TaskUpdate TodoWrite ToolSearch WaitForMcpServers WebFetch WebSearch
Workflow Write""".split())
FORMER_TOOLS = set("Task MultiEdit LS NotebookRead KillShell KillBash BashOutput TaskOutput SlashCommand AgentOutputTool SendFeedback TeamCreate TeamDelete Brief".split())  # older names, not typos
NEAR_TOOLS = TOOLS - {"LSP", "REPL"}

# https://code.claude.com/docs/en/sub-agents#frontmatter-reference and /settings-reference#settings-index (read 2026-12-23)
AGENT_FIELDS = set("""name description tools disallowedTools model permissionMode maxTurns autoCompactWindow skills mcpServers hooks memory background
omitClaudeMd effort isolation color initialPrompt experimental""".split())
PLUGIN_AGENT_IGNORES = {"permissionMode", "hooks", "mcpServers", "initialPrompt"}
NOT_IN_PROJECT = set("""askUserQuestionTimeout appendPlugins autoContinueAtUsageLimit autoMode axScreenReader bashEditDiffEnabled customHeadersHelper
desktopSessionCleanupPeriodDays dialogExpiry footerLinksRegexes forceLoginGatewayUrl modelPicker pluginConfigs prependPlugins processWrapper spellcheck
sshConfigs sshHostCommands vimInsertModeRemaps skipDangerousModePermissionPrompt syncClaudeAiPlugins syncClaudeAiSkills useAutoModeDuringPlan""".split())
LOCAL_IS_FINE = {"skipDangerousModePermissionPrompt", "syncClaudeAiPlugins", "syncClaudeAiSkills", "useAutoModeDuringPlan"}

# https://platform.claude.com/docs/en/about-claude/model-deprecations (read 2026-12-23)
RETIRED = re.compile(r"claude-(?:2(?:\.\d)?|instant|3(?:-\d)?-(?:opus|sonnet|haiku)|opus-4-1|opus-4-2025|opus-4-0|sonnet-4-2025|sonnet-4-0|sonnet-4-5)(?![\w.-]*\.md)[\w.-]*")

SECRET_NAME = re.compile(r"token|secret|passwo?r?d|passwd|api[_-]?key|authorization|access[_-]?key|private[_-]?key", re.I)
NOT_A_SECRET = re.compile(r"[_-](?:url|uri|file|path|dir|endpoint|host|name|id|type|ttl|expiry|expires|header|prefix|env|limit|count|budget)$|tokens$|^max", re.I)
PLACEHOLDER = re.compile(r"example|placeholder|your[-_ ]?|x{4,}|<[^>]*>?|\.\.\.|redacted|dummy|fake|change[-_]?me|insert|replace|\*{3,}|sk-test|^test", re.I)
WEAK = set("""postgres postgresql password passwd pass root admin test testing secret guest mysql mariadb user dev development local localhost minio minioadmin
docker token none null true false empty env stdin file disabled required default 1234 12345 123456 redis rabbitmq""".split())
VALUE = r"(\"[^\"]*\"|'[^']*'|[^\s;&|)\"']+)"
IN_COMMAND = [  # (what it is, pattern whose last group is the value, shortest value worth a finding)
    ("a password in a variable", re.compile(r"(?<![\w$])\w*(?:PASSWORD|PASSWD|PGPASS|MYSQL_PWD)\w*=" + VALUE, re.I), 4),
    ("a key in a variable", re.compile(r"(?<![\w$-])\w*(?:TOKEN|SECRET|API_?KEY|ACCESS_?KEY)=" + VALUE, re.I), 12),
    ("an sshpass password", re.compile(r"\bsshpass\s+-p\s*" + VALUE), 4),
    ("an authorization header", re.compile(r"\b(?:Authorization|X-Api-Key|Api-Key|X-Auth-Token|Private-Token)\s*:\s*(?:(?:Bearer|Basic|Token|ApiKey)\s+)?([^\s\"'\\)]+)", re.I), 12),
    ("a key in a URL", re.compile(r"[?&](?:api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password|key)=([^&\s\"'\\)#]+)", re.I), 8),
    ("a password option", re.compile(r"(?<!\S)--(?:password|passwd|pass)(?:=|\s+)" + VALUE, re.I), 4),
    ("a token option", re.compile(r"(?<!\S)--(?:token|api-?key|secret|access-token|auth-token|secret-key)(?:=|\s+)" + VALUE, re.I), 12),
    ("a database password", re.compile(r"\b(?:mysql|mysqldump|mysqladmin|mariadb)\b[^|;&]*?\s-p([^\s\"')]{4,})"), 4),
    ("a curl password", re.compile(r"\bcurl\b[^|;&]*?\s(?:-u|--user)\s+[\"']?[^\s:\"']+:([^\s\"')]+)"), 4),
    ("a password in a connection string", re.compile(r"\w://[^\s/:@${}]*:([^\s/@]{4,})@(?!localhost|127\.|\[::1\]|host\.docker\.internal)"), 4),
]

# https://code.claude.com/docs/en/memory: "target under 200 lines per CLAUDE.md file"
MEMORY_LINES = 200
# The same page (read 2026-12-24): of an automatic MEMORY.md the first 200 lines or 25 KB load, whichever comes first.
INDEX_LINES, INDEX_BYTES = 200, 25_000
# https://code.claude.com/docs/en/code-review-customize (read 2026-12-24)
REVIEW_BYTES, REVIEW_FILES, REVIEW_LINKS, REVIEW_SKILL_BYTES = 150_000, 8, 64, 30_000
LISTING_LIMIT = 1536  # description + when_to_use are cut here in the skill listing

# Findings about something that is there and has no effect; the summary at the end lists them.
NEVER = {"dead-matcher", "dead-condition", "unknown-event", "unknown-hook-type", "hook-shape", "missing-script", "not-executable", "windows-line-endings",
         "no-interpreter-line", "exit-1-guard", "missing-tool", "exec-form", "no-substitution", "unknown-variable", "dead-permission", "ignored-mode",
         "ignored-setting", "ignored-effort", "invalid-json", "missing-import", "import-depth", "agents-md-unread", "cursor-rule", "dead-paths",
         "incomplete-agent", "unknown-tool", "memory-cut", "dead-include", "ignored-field", "missing-type", "missing-command", "hooks-off", "plugin-not-installed"}


def config_home():
    """~/.claude, or the folder that CLAUDE_CONFIG_DIR names. Claude Code reads one of them, not both."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def there(path, kind="exists"):
    """`exists`, `is_file`, or `is_dir` for a path that a file names: text can be too long or hold bytes that no path has."""
    try:
        return getattr(Path(path), kind)()
    except (OSError, ValueError, RuntimeError):
        return False


class Audit:
    def __init__(self, root):
        self.root = Path(root)
        self.report = apei_report.Report("setup-audit")
        self.context = []  # (group, label, characters)
        self.later = Counter()  # what loads only when needed
        self.events = Counter()  # event -> hooks
        self.hooks_off = False
        self.found = set()  # configuration files that exist
        self.files = None  # every file of the project, listed when first needed

    def shown(self, path):
        path = Path(os.path.abspath(path))
        for base, prefix in ((self.root, ""), (Path.home(), "~/")):
            try:
                return prefix + path.relative_to(base).as_posix()
            except ValueError:
                pass
        return str(path)

    def add(self, severity, rule, path, message, line=0, lines=None):
        self.report.add(severity, rule, self.shown(path), line, message, "", lines)

    def open(self, path):
        """The text of a configuration file, or None; counts what was really read."""
        path = Path(path)
        if not path.is_file():
            return None
        text = apei_report.read_text(path)
        key = str(path.resolve())
        if text is None:
            self.report.skip(self.shown(path), "cannot be read as text")
        elif key not in self.found:
            self.report.checked += 1
        self.found.add(key)
        return text

    def elsewhere(self, token):
        """True when some folder of the project has this path, or git ignores it."""
        if self.files is None:
            self.files = apei_report.walk(self.root)
        token = token.removeprefix("./")
        return any(f.endswith("/" + token) for f in self.files) or apei_report.git(self.root, "check-ignore", "-q", "--", token) is not None

    def tracked(self, path):
        folder = Path(path).resolve().parent
        return bool(folder.is_dir() and apei_report.git(folder, "ls-files", "--error-unmatch", "--", Path(path).name))


# --- Credentials ---------------------------------------------------------------

def literal(value, shortest):
    """True when a value is written out, not a variable, a wildcard, a path, or a well-known local default."""
    value = re.sub(r"(?::\*|\s\*)$", "", value.strip("\"'\\ "))
    if shortest > 4 and not re.search(r"\d|[a-z][A-Z]", value):
        return False  # words such as `my-app-signing-key` name a secret, they are not one
    if len(value) < shortest or value.lower() in WEAK or re.search(r"[$`*{}<>]|%\w+%", value) or PLACEHOLDER.search(value):
        return False
    return not re.match(r"~?\.{0,2}/[\w.-]+(/|\.\w+$)|-", value)


def secret_in(text):
    """What kind of credential a command or a value holds, or None. Never returns the credential."""
    # The key formats are those that every script here hides in its output.
    if any(len(m[2]) >= 16 and re.search(r"\d", m[2]) and not is_reference(m[2]) and not PLACEHOLDER.search(m[0]) for m in ISSUED.finditer(text)) or "BEGIN" in text and KEY_BLOCK.search(text):
        return "a live-looking key"
    for kind, pattern, shortest in IN_COMMAND:
        for match in pattern.finditer(text):
            if literal(match.group(match.lastindex), shortest):
                return kind
    return None


def named_secret(name, value):
    return bool(SECRET_NAME.search(name) and not NOT_A_SECRET.search(name) and literal(value, 12))


def credential(audit, path, place, kind, line=0):
    """Reports a credential; the severity depends on whether other people get the file."""
    personal = os.path.abspath(path).startswith(os.path.join(os.path.abspath(config_home()), ""))
    local = Path(path).name in ("settings.local.json", "CLAUDE.local.md") or audit.shown(path).startswith("~/") or personal
    if audit.tracked(path):
        audit.add(HIGH, "credential", path, f"{place} holds {kind}, and the file is in git, so it is in the history as well. Rotate it, then read it from a variable.", line)
    elif local:
        audit.add(MEDIUM, "credential", path, f"{place} holds {kind} in plain text. Backups, npm packages, and `git add -f` carry this file away. Rotate it if it was ever shared, and read it from a variable.", line)
    else:
        audit.add(HIGH, "credential", path, f"{place} holds {kind}, and this file is meant to be shared. Rotate it, then read it from a variable.", line)


def strings(data, place=""):
    """Every string in a JSON document with its place, such as permissions.allow[3]."""
    if isinstance(data, dict):
        for key, value in data.items():
            yield from strings(value, f"{place}.{key}" if place else str(key))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from strings(value, f"{place}[{index}]")
    elif isinstance(data, str):
        yield place, data


def line_of(text, value):
    """The line of a JSON string, or 0."""
    for spelled in (json.dumps(value), json.dumps(value, ensure_ascii=False)):
        at = text.find(spelled)
        if at >= 0:
            return text.count("\n", 0, at) + 1
    return 0


def check_secrets(audit, path, text, data):
    for place, value in strings(data):
        name = re.split(r"[.\[]", place)[-1]
        kind = secret_in(value) or ("a written-out key" if re.search(r"(?:^|\.)(?:env|headers)\.[^.]+$", place) and named_secret(name, value) else None)
        if kind:
            credential(audit, path, place, kind, line_of(text, value))


# --- Shapes --------------------------------------------------------------------

def section(audit, path, data, key):
    """data[key] when it is an object; reports any other shape instead of crashing on it."""
    value = data.get(key)
    if value is not None and not isinstance(value, dict):
        audit.add(HIGH, "invalid-shape", path, f"`{key}` must be a JSON object")
    return value if isinstance(value, dict) else {}


def items(value):
    return value if isinstance(value, list) else []


def load_json(audit, path, what="the file is not applied"):
    text = audit.open(path)
    if text is None:
        return None, None
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("the top level must be an object")
        return data, text
    except (ValueError, RecursionError) as error:
        audit.add(HIGH, "invalid-json", path, f"not valid JSON ({error}); {what}", getattr(error, "lineno", 0))
        return None, text


def read(path):
    return apei_report.read_text(path) if Path(path).is_file() else None


def frontmatter(text):
    """(fields, body, error). The fields are None when there is no frontmatter or it is not YAML."""
    match = re.match(r"---[ \t]*\r?\n(.*?)(?:^|\n)---[ \t]*(?:\r?\n|\Z)", text, re.S)
    if not match:
        return None, text, None
    source = match.group(1)
    # Claude Code repairs an unquoted value such as `description: Use when: x`; do the same.
    quoted = "\n".join(re.sub(r"^([A-Za-z_][\w-]*):[ \t]+(?![\"'|>])(\S.*?)[ \t]*$", lambda m: f"{m[1]}: '" + m[2].replace("'", "''") + "'", line) for line in source.split("\n"))
    for attempt in (source, quoted):
        try:
            fields = apei_yaml.load(attempt)
            return (fields if isinstance(fields, dict) else apei_yaml.Map()), text[match.end():], None
        except (apei_yaml.YamlError, RecursionError) as problem:
            error = str(problem)
    return None, text[match.end():], error


def listed(value):
    """A YAML list or a comma-separated string as a list."""
    if isinstance(value, list):
        return [str(v).strip() for v in value]
    return [v.strip() for v in re.findall(r"(?:\([^)]*\)|\{(?:[^{}]|\{[^{}]*\})*\}|[^,])+", str(value or "")) if v.strip()]


def is_true(value):
    return str(value).lower() in ("true", "yes", "on", "1")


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
            if not target or not there(imported, "is_file"):
                # "@scope/package" and "@someone" are ordinary text, so only report what looks like a file.
                known_folder = "/" in target and "." in target.rsplit("/", 1)[1] and there(Path(path).parent / target.split("/")[0], "is_dir")
                if re.search(r"\.(md|mdc|markdown|txt)$", target, re.I) or known_folder or re.match(r"(~|\.{1,2})/.*\.\w+$", target):
                    audit.add(HIGH, "missing-import", path, f"@{target[:200]} does not exist, so nothing is imported", number)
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
    for left, right in re.findall(r"^([^\s:=#][^:=#\n]*)::?(?!=)([^=#\n]*)(?:#.*)?$", text, re.M):
        names = right.split() if left.strip() == ".PHONY" else left.split()
        if any("%" in n or "$" in n for n in names):
            return None
        targets.update(names)
    return targets


def just_recipes(root):
    """Recipe names in the justfile, or None when they cannot be listed completely."""
    name = next((n for n in ("justfile", "Justfile", ".justfile") if (root / n).is_file()), None)
    text = read(root / name) if name else None
    if text is None or re.search(r"^(?:import|mod)\??\s|^set fallback", text, re.M):
        return None
    return set(re.findall(r"^@?([A-Za-z_][\w-]*)(?:[ \t]+[^:\n]*)?:(?!=)", text, re.M)) | set(re.findall(r"^alias\s+([\w-]+)\s*:=", text, re.M))


PROGRAMS = set("eslint tslint tsc vitest jest prettier next vite biome tsx playwright turbo nx webpack rollup".split())
SCRIPT_NAMES = {"test", "start", "build", "dev", "lint", "format", "typecheck"}


def stale_commands(command, scripts, targets, recipes=None, server=False):
    """Messages for npm scripts, make targets, and just recipes in a command that do not exist."""
    if scripts is not None:
        for tool, script in re.findall(r"\b(npm|pnpm|yarn|bun) run(?:-script)? ([^\s;&|<>()'\"]+)", command):
            script = script.rstrip(".,")
            if script in scripts or script.endswith(":") or not re.fullmatch(r"[A-Za-z][\w:-]*", script):
                continue
            # `yarn run` and `bun run` also start installed programs such as eslint.
            if tool in ("yarn", "bun") and script in PROGRAMS:
                continue
            if tool in ("yarn", "bun") and not difflib.get_close_matches(script, scripts, 1, 0.7):
                continue
            yield f"no package.json defines the script '{script}'"
        for script in re.findall(r"(?:^|&&\s*)npm (test|t|start)(?=\s|$)", command):
            script = "test" if script == "t" else script
            if script not in scripts and not (script == "start" and server):
                yield f"no package.json defines the script '{script}'"
        for tool, script in re.findall(r"(?:^|&&\s*)(pnpm|yarn) ([A-Za-z][\w:-]*)(?=\s|$)", command):
            # Without `run` these also start installed programs, so only plain script names and typos count.
            typo = ":" in script and difflib.get_close_matches(script, scripts, 1, 0.8)
            if script not in scripts and (script in SCRIPT_NAMES or typo) and not (tool == "yarn" and script == "start" and server):
                yield f"no package.json defines the script '{script}'"
    if not re.search(r"\bcd\s", command):
        for tool, known, names in (("make", targets, "target"), ("just", recipes, "recipe")):
            for target in re.findall(r"(?:^|&&\s*)" + tool + r" ([a-z][\w-]*)(?![\w.=/:-])", command) if known is not None else ():
                if target not in known:
                    yield f"the {'Makefile' if tool == 'make' else 'justfile'} has no {names} '{target}'"


class Project:
    """What the commands in a memory file can refer to."""

    def __init__(self, root):
        self.scripts, self.targets, self.recipes = package_scripts(root), make_targets(root), just_recipes(root)
        self.server = (root / "server.js").is_file()

    def stale(self, command):
        return stale_commands(command, self.scripts, self.targets, self.recipes, self.server)


# The line says itself that the file is personal, is written later, or is somewhere else.
NOT_COMMITTED = re.compile(r"ignored?\b|settings\.local|\bcreat|\bgenerat|\bwrit|\bsaved?\b|\bpersist|\bemit|\bproduc|\bexample|\be\.g\.|\blegacy|\bremoved|\bdeleted|\bno longer", re.I)


def check_memory(audit, path, project):
    text = audit.open(path)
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
        if kind := secret_in(line):
            credential(audit, path, "this line", kind, number)
        for model in RETIRED.findall(line):
            if not re.search(r"retired|deprecated|don't|do not|never|legacy", line, re.I):
                audit.add(MEDIUM, "retired-model", path, f"{model} is retired; API requests for it fail", number, lines)
        # Outside a code block only `code spans` are commands; "make sure" is English.
        commands = [] if fence else [line.strip().removeprefix("$ ")] if fenced else re.findall(r"`([^`]+)`", line)
        for command in commands:
            for message in project.stale(command.strip()):
                audit.add(HIGH, "stale-command", path, message, number, lines)
            token = command.strip()
            if re.fullmatch(r"(?:\./)?[\w.@-]+(?:/[\w.@-]+)+\.\w{1,6}", token) and not re.search(r"\b(your|my|example|path|foo|bar|x)\b|\.\.\.|N{3}|X{3}|YYYY", token):
                first = token.removeprefix("./").split("/")[0]
                if there(audit.root / first, "is_dir") and not there(audit.root / token) and not there(path.parent / token) and not audit.elsewhere(token) and not NOT_COMMITTED.search(line):
                    audit.add(LOW, "stale-path", path, f"{token} does not exist", number, lines)


# --- Automatic memory and review instructions ------------------------------------

def reads_both(home):
    """Does the user's setting "Project instructions" load AGENTS.md next to CLAUDE.md?"""
    try:
        configs = (json.loads(read(home / "settings.json") or "{}")).get("pluginConfigs") or {}
        return any(((configs.get(name) or {}).get("options") or {}).get("instructionFiles") == "claude-md-and-agents-md" for name in ("cc-plugin-agents-md@builtin", "agents-md@builtin"))
    except (ValueError, AttributeError):
        return False


def automatic_memory(root, home, settings):
    """The MEMORY.md that Claude keeps for this project. All folders and worktrees of one repository share it."""
    folder = settings.get("autoMemoryDirectory")
    if isinstance(folder, str) and folder.startswith(("/", "~/")):
        return Path(os.path.expanduser(folder)) / "MEMORY.md"
    top = (apei_report.git(root, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip()
    top = Path(top).parent if top.endswith("/.git") else root
    name = os.environ.get("CLAUDE_CODE_PROJECT_DIR_NAME") if os.environ.get("CLAUDE_CONFIG_DIR") else None
    return home / "projects" / (name or re.sub(r"[^A-Za-z0-9]", "-", str(top))) / "memory" / "MEMORY.md"


def check_index(audit, path, loads):
    text = audit.open(path)
    if text is None:
        return
    lines, size = text.count("\n") + 1, len(text.encode("utf-8", "replace"))
    if lines > INDEX_LINES + 1 or size > INDEX_BYTES:
        audit.add(MEDIUM, "memory-cut", path, f"{lines} lines, {size:,} bytes. Only the first {INDEX_LINES} lines or 25 KB load, so Claude never sees the rest. Keep one line for each entry and move details to files beside it")
    if kind := next(filter(None, map(secret_in, text.splitlines())), None):
        credential(audit, path, "this file", kind)
    if loads:
        audit.context.append(("memory files", audit.shown(path), len("\n".join(text.splitlines()[:INDEX_LINES])[:INDEX_BYTES])))


def check_review(audit, root):
    """REVIEW.md at the top of the repository: instructions for Code Review and /code-review. Bad include lines are skipped in silence."""
    path = root / "REVIEW.md"
    text = audit.open(path)
    if text is None:
        return
    lines, total, files, links = text.splitlines(), len(text.encode("utf-8", "replace")), [], 0
    count_links = lambda part: sum(not re.match(r"https?:|mailto:|#", target) for target in re.findall(r"\[[^\]\n]*\]\(\s*<?([^)\s>]+)", part))
    links, fence = count_links(text), ""
    for number, line in enumerate(lines, 1):
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if mark:
            fence = "" if fence and mark[1].startswith(fence) else fence or mark[1]
        target = re.fullmatch(r"@(\S+)\s*", line)
        if not target:
            continue
        name, is_skill = target[1], re.fullmatch(r"\.claude/skills/[^/]+/SKILL\.md", target[1])
        part = read(root / name) if there(root / name, "is_file") and (is_skill or "/" not in name) else None
        if fence and re.search(r"\.\w{2,8}$", name):
            audit.add(MEDIUM, "dead-include", path, f"@{name[:120]} stands in a code block, so Code Review does not include the file", number, lines)
        elif part is None:
            if is_skill or re.search(r"\.(?:md|mdc|txt)$", name, re.I):
                why = "it is no file beside REVIEW.md" if "/" in name and not is_skill else "the file does not exist"
                audit.add(HIGH, "dead-include", path, f"@{name[:120]} is not included: {why}. Reviews get the line as text, without the rules. Put the file at the repository root, or name a skill as .claude/skills/<folder>/SKILL.md", number, lines)
        else:
            size = len(part.encode("utf-8", "replace"))
            files.append(name)
            total += size
            links += 0 if is_skill else count_links(part)
            if is_skill and size > REVIEW_SKILL_BYTES:
                audit.add(MEDIUM, "dead-include", path, f"@{name} has {size:,} bytes; Code Review skips a skill file above {REVIEW_SKILL_BYTES:,}", number, lines)
    if links > REVIEW_LINKS:
        audit.add(HIGH, "review-limit", path, f"{links} links to files. Above {REVIEW_LINKS}, Code Review skips the whole REVIEW.md")
    if total > REVIEW_BYTES:
        audit.add(MEDIUM, "review-limit", path, f"REVIEW.md and what it includes have {total:,} bytes; files above {REVIEW_BYTES:,} in total are skipped")
    if len(set(files)) > REVIEW_FILES:
        audit.add(MEDIUM, "review-limit", path, f"{len(set(files))} included files; Code Review takes {REVIEW_FILES}")


# --- Rules with paths ----------------------------------------------------------

def glob_regex(pattern):
    """A path-scoped rule's pattern as a regular expression over paths relative to the project."""
    pattern = pattern.strip().replace("\\", "/")
    anchored, pattern = pattern.startswith(("/", "./")), re.sub(r"^\.?/", "", pattern)
    out, i = "" if anchored or "/" in pattern.rstrip("/") else "(?:.*/)?", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "[" and "]" in pattern[i + 2:]:
            end = pattern.index("]", i + 2)
            out, i = out + "[" + re.sub(r"^!", "^", pattern[i + 1:end]).replace("[", "\\[") + "]", end + 1
        else:
            out, i = out + {"*": "[^/]*", "?": "[^/]"}.get(pattern[i], re.escape(pattern[i])), i + 1
    return re.compile(out.rstrip("/") + r"(?:/.*)?\Z")  # a folder stands for everything in it


def expand_braces(pattern, budget=1000):
    done, queue = [], [pattern]
    while queue:
        text = queue.pop()
        match = re.search(r"\{([^{}]*,[^{}]*)\}", text)
        if not match:
            done.append(text)
        elif len(done) + len(queue) < budget:
            queue += [text[:match.start()] + part + text[match.end():] for part in match.group(1).split(",")]
    return done


def check_rule(audit, path, files):
    text = audit.open(path) or ""
    fields, _, error = frontmatter(text)
    if error:
        audit.add(MEDIUM, "invalid-frontmatter", path, f"the frontmatter is not valid YAML ({error}), so Claude Code ignores it and loads this rule in every session", 2)
    fields = fields or {}
    patterns = listed(fields.get("paths"))
    if not patterns:
        audit.context.append(("rules without paths:", audit.shown(path), len(text)))
        always = any(str(f).lower() == "alwaysapply" and is_true(v) for f, v in fields.items())
        wrong = next((f for f in fields if str(f).lower() in ("globs", "glob", "path", "applyto", "alwaysapply")), None)
        if wrong and not always:
            audit.add(MEDIUM, "cursor-rule", path, f"`{wrong}` is a field of another tool. Claude Code reads only `paths:` here and loads this rule in every session", fields.lines.get(wrong, 0) + 1)
        return
    audit.later["rules with paths:"] += 1
    expanded = [glob_regex(p) for pattern in patterns for p in expand_braces(pattern)]
    if files is not None and not any(p.match(f) for p in expanded for f in files):
        audit.add(MEDIUM, "dead-paths", path, f"no file in this project matches {', '.join(patterns[:4])}, so this rule never loads", fields.lines.get("paths", 0) + 1)


# --- Hooks ---------------------------------------------------------------------

def suggest(name):
    """The documented tool that a misspelled name was meant to be, or None."""
    same = next((t for t in TOOLS if t.lower() == name.lower()), None)
    close = difflib.get_close_matches(name, NEAR_TOOLS, 1, 0.75) if len(name) > 2 else []
    return same or (close[0] if close else None)


def dead_matcher(matcher):
    """True for a permission rule such as Bash(git *) used as a matcher, which only sees the tool name."""
    rule = re.match(r"([A-Z]\w*)\((.*[ *:./].*)\)$", matcher)
    if not rule:
        return False
    try:
        return not re.search(matcher, rule.group(1))
    except re.error:
        return True


def exact_names(matcher):
    """The names an exact matcher lists, or None for a regular expression."""
    return [n for n in re.split(r"\s*[|,]\s*", matcher.strip()) if n] if re.fullmatch(r"[\w\s,|-]+", matcher) else None


def matcher_problem(event, matcher):
    """(severity, why) when a matcher can never match, or matches less than it says."""
    if matcher in ("", "*"):
        return None
    if event in NO_MATCHER:
        return LOW, f"{event} has no matcher support, so '{matcher}' is ignored and the hook runs every time"
    names = exact_names(matcher)
    if event in MATCHER_VALUES:
        known = MATCHER_VALUES[event].split()
        if names and not set(names) & set(known):
            return HIGH, f"{event} matcher '{matcher}' never matches; the values are {', '.join(known)}"
        return None
    if event not in TOOL_EVENTS:
        return None
    if dead_matcher(matcher):
        return HIGH, f"{event} matcher '{matcher}' never matches: matchers test the tool name only. Use matcher '{matcher.split('(')[0]}' with \"if\": \"{matcher}\""
    if names is None:
        try:
            pattern = re.compile(matcher)
        except re.error:
            return None  # JavaScript may still accept it
        if "mcp" in matcher or any(pattern.search(t) for t in TOOLS | FORMER_TOOLS) or pattern.search("mcp__server__tool"):
            return None
        return MEDIUM, f"{event} matcher '{matcher}' matches no documented tool name (they are case-sensitive)"
    unknown = [n for n in names if n not in TOOLS | FORMER_TOOLS and not (n.startswith("mcp__") and n.count("__") > 1)]
    for name in unknown:
        if name.startswith("mcp__"):
            return HIGH, f"{event} matcher '{name}' is compared as a whole name and matches no tool; write '{name}__.*' for every tool of that server"
    better = {n: suggest(n) for n in unknown if suggest(n)}
    if better:
        fix = ", ".join(f"'{wrong}' should be '{right}'" for wrong, right in better.items())
        return HIGH, f"{event} matcher '{matcher}' {'never matches' if len(unknown) == len(names) else 'matches only in part'}: names are exact and case-sensitive, and {fix}"
    if len(unknown) == len(names):
        return MEDIUM, f"{event} matcher '{matcher}' matches no documented tool"
    return None


def condition_problem(event, matcher, condition):
    """Why a hook with this `if` never runs, or None."""
    if event not in IF_EVENTS:
        return f"{event} hooks with `if` never run; `if` works only on tool events"
    if re.search(r"\)\s*(&&|\|\||,|\|)\s*\w", condition):
        return f"`if` holds one permission rule, and '{condition}' joins several; use one hook for each"
    tool = condition.split("(")[0].strip()
    if re.fullmatch(r"\w+", tool) and not tool.startswith("mcp__"):
        if tool not in TOOLS | FORMER_TOOLS and suggest(tool):
            return f"`if` names the tool '{tool}'; did you mean '{suggest(tool)}'?"
        names = exact_names(matcher) if matcher not in ("", "*") else None
        if names and tool in TOOLS and tool not in names and not (tool in ("Bash", "Monitor") and set(names) & {"Bash", "Monitor"}):
            return f"the matcher '{matcher}' and `if` '{condition}' name different tools, so the hook never runs"
    return None


# Names that people and models write, and that no documentation lists. Hooks get this data as JSON on stdin.
MADE_UP = re.compile(r"\$(?:\{)?(CLAUDE_(?:FILE_PATHS?|TOOL_\w+|(?:USER_)?PROMPT|HOOK_\w+|EVENT\w*|NOTIFICATION\w*|MESSAGE|COMMAND|TRANSCRIPT\w*|LAST_\w+|RESPONSE|SESSION_ID)|TOOL_INPUT\w*|TOOL_NAME)\b(?!\}?\w)(:?[-=+?])?")
PRINTS = re.compile(r"\b(?:echo|print|printf|console\.\w+|write|cat|Write-\w+)\b|>&2")
REFUSES = re.compile(r"\b(?:block(?:ed|ing|s)?|den(?:y|ied)|refus(?:e|ed|ing)|forbidden|not allowed|prohibited|reject(?:ed|ing)?)\b", re.I)
EXIT_ONE = re.compile(r"\bexit 1\b|\bsys\.exit\(1\)|\bprocess\.exit\(1\)|\bexit\(1\)")
REAL_BLOCK = re.compile(r"\bexit 2\b|exit\(2\)|return 2\b|exitCode\s*=\s*2|permissionDecision|[\"']?decision[\"']?\s*:|[\"']continue[\"']\s*:|\bexit \$|exit\(\w*[a-z]\w*")


def made_up_variables(text, known=()):
    """Variables in a command or a shell script that Claude Code does not set."""
    names = {}
    for match in MADE_UP.finditer(text):
        names.setdefault(match.group(1), []).append(match.group(2))
    return [n for n, uses in names.items() if n not in known and not any(uses) and not re.search(rf"\b{n}=|\b(?:read|for|local|export)\b[^\n;]*\b{n}\b", text)]


def check_hook_file(audit, path, event, script, how):
    """What stops an existing hook script from starting."""
    try:
        with open(script, "rb") as file:
            data = file.read(200_000)
    except OSError:
        audit.report.skip(audit.shown(script), "cannot be read")
        return
    first = data.split(b"\n", 1)[0]
    if how == "direct":
        if os.name != "nt" and not os.access(script, os.X_OK):
            audit.add(HIGH, "not-executable", path, f"{event} starts {script.name} directly, but it has no execute bit; the hook fails and the action goes ahead. Run chmod +x, or start it with bash or python3")
        if not first.startswith(b"#!") and script.suffix in (".py", ".js", ".mjs", ".cjs", ".ts", ".rb"):
            audit.add(HIGH, "no-interpreter-line", path, f"{event} starts {script.name} directly, but it has no #! line, so the shell reads it as a shell script")
    if first.endswith(b"\r") and (how == "shell" or how == "direct" and first.startswith(b"#!")):
        audit.add(HIGH, "windows-line-endings", path, f"{script.name} has Windows line endings, so {'its #! line names no program' if how == 'direct' else 'the shell fails on it'} on Linux and macOS. Convert it and add `*.sh text eol=lf` to .gitattributes")


# Seen with Claude Code 2.1.357 on 23 December 2026: other events only lose the broken entry.
VOIDS = ". Claude Code then refuses this whole settings file, its deny rules included"


def check_hooks(audit, path, hooks, plugin_root=None, text="", known=(), personal=False):
    in_settings = plugin_root is None
    if not isinstance(hooks, dict):
        audit.add(HIGH, "hook-shape", path, "`hooks` must be an object keyed by event name")
        return
    for event, groups in hooks.items():
        if event not in EVENTS:
            close = difflib.get_close_matches(event, EVENTS, 1, 0.6)
            audit.add(HIGH if close else MEDIUM, "unknown-event", path, f"'{event}' is not a documented hook event" + (f"; did you mean {close[0]}?" if close else ""), line_of(text, event))
            if not close:
                continue
        broken = VOIDS if event in ("PreToolUse", "PermissionRequest") and in_settings else ""
        if not isinstance(groups, list):
            audit.add(HIGH, "hook-shape", path, f"{event} must be a list of {{matcher, hooks}} groups" + broken)
            continue
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                audit.add(HIGH, "hook-shape", path, f"{event}: each entry needs a `hooks` list" + broken)
                continue
            matcher = str(group.get("matcher") or "")
            problem = matcher_problem(event, matcher)
            if problem:
                audit.add(problem[0], "ignored-matcher" if event in NO_MATCHER else "dead-matcher", path, problem[1], line_of(text, matcher))
            if event == "PreToolUse" and matcher == "Bash":
                audit.add(LOW, "powershell-gap", path, "a guard on Bash alone does not see the PowerShell tool; use 'Bash|PowerShell'")
            for hook in group["hooks"]:
                if isinstance(hook, dict):
                    audit.events[event] += 1
                    check_hook(audit, path, event, matcher, hook, plugin_root, text, known, personal, broken)


def check_hook(audit, path, event, matcher, hook, plugin_root, text, known, personal, broken):
    kind = hook.get("type")
    if kind not in HOOK_TYPES:
        close = difflib.get_close_matches(str(kind), HOOK_TYPES, 1, 0.6)
        audit.add(HIGH, "unknown-hook-type", path, f"{event}: " + (f"the hook type '{kind}' does not exist" if kind else "a hook has no `type`") + f"; use {close[0] if close else ', '.join(HOOK_TYPES)}" + broken)
        if kind and not close:
            return
    if hook.get("if") and (why := condition_problem(event, matcher, str(hook["if"]))):
        audit.add(HIGH, "dead-condition", path, why, line_of(text, str(hook["if"])))
    if kind in HOOK_TYPES and kind != "command":
        return
    command, extra = str(hook.get("command") or ""), [str(a) for a in items(hook.get("args"))]
    line = line_of(text, command)
    if not command.strip():
        audit.add(HIGH, "hook-shape", path, f"{event}: a command hook has no `command`" + broken)
        return
    if any("${tool_input" in part for part in [command, *extra]):
        audit.add(HIGH, "no-substitution", path, f"{event}: ${{tool_input...}} is not filled in for command hooks; read the JSON on stdin", line)
    if extra and " " in command.strip() and not os.path.exists(command):
        audit.add(HIGH, "exec-form", path, f"{event}: with `args`, '{apei_report.one_line(command, 60)}' is started as one executable name; put the extra words in `args`", line)
    script, how = hook_start(command, audit.root, plugin_root, extra)
    body = command
    if script is not None:
        if not there(script):
            if not (personal and audit.root in script.parents):  # a hook in ~/.claude may serve only some projects
                outside = script.is_absolute() and audit.root not in script.parents
                audit.add(HIGH, "missing-script", path, f"{event} runs {audit.shown(script) if outside else script.name}, which does not exist; the hook fails and the action goes ahead" + (". An absolute path works on one machine only; start it with \"$CLAUDE_PROJECT_DIR\"" if outside and not personal and plugin_root is None else ""), line)
            return
        check_hook_file(audit, path, event, script, how)
        body += "\n" + (read(script) or "")
    code = "\n".join(row for row in body.splitlines() if not row.lstrip().startswith(("#", "//")))
    if re.search(r"(^|[|(;&]|\$\()\s*jq\s", code, re.M) and not re.search(r"\b(command -v|which|type|hash)\s+jq\b", code) and not shutil.which("jq"):
        audit.add(HIGH, "missing-tool", path, f"{event} hook needs jq, which is not installed here; the hook fails and the action goes ahead", line)
    shell_code = code if script is None or script.suffix in (".sh", ".bash", "") else command
    for name in made_up_variables(shell_code, known):
        audit.add(HIGH, "unknown-variable", path, f"{event} uses ${name}, which Claude Code does not set, so it is empty; the hook gets its data as JSON on stdin", line)
    if event in GUARD_EVENTS and hook.get("onFailure") != "block" and not REAL_BLOCK.search(code):
        rows = code.splitlines()
        for index, row in enumerate(rows):
            near = " ".join(r for r in rows[max(0, index - 3):index + 1] if PRINTS.search(r))
            if EXIT_ONE.search(row) and REFUSES.search(near):
                audit.add(HIGH, "exit-1-guard", path, f"{event}: {script.name if script else 'the command'} says that it blocks and then exits with 1. Only exit code 2 blocks; with 1 the action goes ahead", line)
                break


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
    """(script, how) for the script that one simple command runs. How: started by a "shell", by an "other"
    program, or "direct"ly, which needs the execute bit. (None, "") when it cannot be told."""
    launched, nothing = False, (None, "")
    while words:
        if re.match(r"\w+=", words[0]):
            words = words[1:]
        elif words[0] == "timeout":
            words = (skip_flags(words[1:]) or [])[1:]
        elif tuple(words[:2]) in RUN_PAIRS or words[0] in RUNNERS:
            words = skip_flags(words[2 if tuple(words[:2]) in RUN_PAIRS else 1:])
            launched = True
        elif INTERPRETER.match(words[0]):
            how = "shell" if re.search(r"(?:^|/)(?:ba|z|da)?sh$", words[0]) else "other"
            words = skip_flags(words[1:])
            return (words[0], how) if words and SCRIPT_FILE.search(words[0]) else nothing
        else:
            # A bare name is looked up on PATH, so only a path (or `uv run x.py`) names a project file.
            return (words[0], "other" if launched else "direct") if SCRIPT_FILE.search(words[0]) and ("/" in words[0] or launched) else nothing
    return nothing


def hook_script(command, root, plugin_root, args=None):
    """The script file a hook command runs, if it can be told statically."""
    return hook_start(command, root, plugin_root, args)[0]


def hook_start(command, root, plugin_root, args=None, helper=False):
    """(path, how) of the script file a command runs, or (None, ""). A helper such as apiKeyHelper may be a path without an extension."""
    def expand(text):
        for name, value in (("CLAUDE_PROJECT_DIR", root), ("CLAUDE_PLUGIN_ROOT", plugin_root), ("HOME", Path.home())):
            if value:
                text = re.sub(r"\$(?:\{" + name + r"\}|" + name + r"\b)", lambda _: str(value).replace("\\", "/"), text)
        return text

    if args:
        commands = [[command, *args]]
    else:
        if re.search(r"(\[|\btest)\s+-[efrx]\s|(^|[;&]\s*)cd\s", command):
            return None, ""  # guarded by its own existence check, or relative to another folder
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
            return None, ""
    # Variables are filled in last, so that a space in the project path does not split a word.
    word, how = next((found for found in map(script_word, commands) if found[0]), ("", ""))
    if helper and not word and commands and len(commands[0]) and "/" in commands[0][0]:
        word, how = commands[0][0], "direct"
    word = expand(word)
    if not word or "$" in word or "*" in word:
        return None, ""
    word = os.path.expanduser(word)
    if os.name == "nt":
        word = re.sub(r"^/([A-Za-z])/", r"\1:/", word)  # Git Bash spelling of a drive
    path = Path(word)
    return (path if path.is_absolute() else Path(root) / path), how


# --- Permission rules ----------------------------------------------------------

PATH_TOOLS = {"Write": "Edit", "NotebookEdit": "Edit", "MultiEdit": "Edit", "Glob": "Read", "Grep": "Read"}
CONTENT_FIELD = {"Bash": "command", "PowerShell": "command", "Read": "file_path", "Edit": "file_path", "Write": "file_path", "WebFetch": "url"}
ANY_CODE = re.compile(r"(?:Bash|PowerShell)\((?:sudo|rm|curl|wget|python[\d.]*|py|node|deno|bun|npx|bunx|uvx|pnpm dlx|yarn dlx|ruby|perl|php|pwsh|bash|sh|zsh|eval|xargs|env"
                      r"|ssh|docker (?:exec|run)|mise exec|direnv exec|devbox run|uv run)(?: -{1,2}[A-Za-z-]+)?(?::| )?\*\)")


def rule_problem(rule, kind):
    """(severity, why) when a permission rule cannot do what it says. A dead deny rule lets the call through."""
    guard = kind != "allow"
    strong, weak = (HIGH, MEDIUM) if guard else (MEDIUM, LOW)
    after = " The call it should stop goes ahead." if kind == "deny" else ""
    match = re.fullmatch(r"([^()]+)(?:\((.*)\))?", rule.strip(), re.S)
    if not match:
        return strong, f"'{rule}' is not a valid rule; it has to be Tool or Tool(pattern).{after}"
    tool, spec = match.group(1).strip(), match.group(2)
    if (colon := re.match(r"(\w+)\s*:\s*(\S.*)", tool)) and colon.group(1) in TOOLS:
        return strong, f"'{apei_report.one_line(rule, 60)}' matches no tool; the pattern goes in parentheses, as in {colon.group(1)}({apei_report.one_line(colon.group(2), 30)} *).{after}"
    if "*" in tool:
        if not guard and not re.match(r"mcp__[^*]+__", tool):
            return MEDIUM, f"'{rule}' approves nothing: allow rules take * in a tool name only after mcp__<server>__"
        return None
    if tool.startswith("mcp__"):
        if spec is not None and (not guard or tool.count("__") < 2):
            return strong, f"'{rule}' never matches: " + ("allow rules for MCP tools take no parentheses" if not guard else "a parameter rule has to name one MCP tool") + f".{after}"
        return None
    if "_" in tool or tool in FORMER_TOOLS and tool not in PATH_TOOLS or tool == "Cd":
        return None
    if tool not in TOOLS and tool not in PATH_TOOLS:
        better = suggest(tool)
        return (strong if better else weak), f"'{apei_report.one_line(rule, 60)}' matches no tool, names are case-sensitive" + (f"; did you mean {better}?" if better else ".") + after
    if tool in PATH_TOOLS and spec and spec.strip() not in ("*", "**") and not re.match(r"\w+\s*:", spec):
        return strong, f"'{apei_report.one_line(rule, 60)}' never matches: file permissions are checked against Edit and Read rules only. Write {PATH_TOOLS[tool]}({apei_report.one_line(spec, 40)}).{after}"
    if spec and tool in CONTENT_FIELD and re.match(CONTENT_FIELD[tool] + r"\s*:", spec):
        return strong, f"'{apei_report.one_line(rule, 60)}' is ignored: the {CONTENT_FIELD[tool]} cannot be matched by name. Write {tool}(pattern).{after}"
    if spec and tool in ("Bash", "PowerShell") and re.search(r":\*.", spec):
        return strong, f"'{apei_report.one_line(rule, 60)}' takes the colon literally, because :* works only at the end. Use a space and *.{after}"
    return None


def check_permissions(audit, path, permissions, text, scope):
    mode = permissions.get("defaultMode")
    if mode in ("auto", "bypassPermissions") and scope != "user":
        audit.add(MEDIUM, "ignored-mode", path, f"defaultMode '{mode}' is ignored in project settings; set it in ~/.claude/settings.json", line_of(text, mode))
    for kind in ("allow", "ask", "deny"):
        for rule in items(permissions.get(kind)):
            rule = str(rule)
            line = line_of(text, rule)
            if secret_in(rule):
                continue  # reported as a credential; do not repeat the rule
            if problem := rule_problem(rule, kind):
                audit.add(problem[0], "dead-permission", path, f"{kind} rule {problem[1]}", line)
            elif kind == "allow" and re.fullmatch(r"(Bash|PowerShell)(\(\s*(\*|:\*)?\s*\))?", rule):
                audit.add(HIGH if scope == "project" else MEDIUM, "allow-everything", path, f"'{rule}' pre-approves every shell command" + (" for everyone who clones this project" if scope == "project" else ""), line)
            elif kind == "allow" and ANY_CODE.fullmatch(rule):
                audit.add(MEDIUM, "broad-allow", path, f"'{rule}' pre-approves arbitrary code; name the exact script or subcommand", line)


# --- Settings ------------------------------------------------------------------

def check_model(audit, path, place, value, line=0):
    name = re.sub(r"\[1m\]$", "", str(value).strip())
    if RETIRED.fullmatch(name) and not re.search(r"latest-", name):
        audit.add(HIGH, "retired-model", path, f"{place} is {name}, which is retired; requests for it fail on Anthropic's own API. Use an alias such as `opus`, or a current model", line)


def check_settings(audit, path, scope="project", in_plugin=None):
    data, text = load_json(audit, path)
    if data is None:
        return {}
    line = lambda key: line_of(text, key)
    check_secrets(audit, path, text, data)
    check_permissions(audit, path, section(audit, path, data, "permissions"), text, scope)
    env = section(audit, path, data, "env")
    for name, value in env.items():
        if re.fullmatch(r"ANTHROPIC_(?:DEFAULT_\w+_|SMALL_FAST_)?MODEL|CLAUDE_CODE_SUBAGENT_MODEL", name):
            check_model(audit, path, f"env.{name}", value, line(name))
    for key in ("model", "advisorModel"):
        check_model(audit, path, key, data.get(key) or "", line(key))
    for value in items(data.get("fallbackModel")) or [data.get("fallbackModel") or ""]:
        check_model(audit, path, "fallbackModel", value, line("fallbackModel"))

    level = data.get("effortLevel")
    if level in ("max", "ultracode"):
        audit.add(MEDIUM, "ignored-effort", path, f"effortLevel does not accept '{level}'; the settings key takes low, medium, high, or xhigh", line("effortLevel"))
    elif level and scope == "user":
        audit.add(MEDIUM, "ignored-effort", path, "in user settings, a top-level effortLevel is ignored for Opus 5.5, Sonnet 5.5, Haiku 5.5, Fable 5.2, and newer models. Run /effort once for each model, or set it under modelSettings", line("effortLevel"))
    if scope != "user":
        for key in data.keys() & NOT_IN_PROJECT:
            if scope == "project" or key not in LOCAL_IS_FINE:
                audit.add(MEDIUM, "ignored-setting", path, f"`{key}` is read only from user or managed settings, so it does nothing here; move it to ~/.claude/settings.json", line(key))

    for name in ("apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "gcpAuthRefresh", "otelHeadersHelper", "statusLine", "fileSuggestion"):
        value = data.get(name)
        command = value.get("command") if isinstance(value, dict) else value
        if isinstance(command, str):
            script, how = hook_start(command, audit.root, None, helper=True)
            if script is not None and not there(script):
                audit.add(HIGH if name == "apiKeyHelper" else MEDIUM, "missing-script", path, f"{name} runs {script.name}, which does not exist here" + ("; Claude Code gets no credential from it" if name == "apiKeyHelper" else ""), line(command))
    if "hooks" in data:
        before = sum(audit.events.values())
        check_hooks(audit, path, data["hooks"], text=text, known=set(env), personal=scope == "user")
        if data.get("disableAllHooks") is True and sum(audit.events.values()) > before:
            audit.add(MEDIUM, "hooks-off", path, "disableAllHooks is true, so the hooks in this file do not run", line("disableAllHooks"))
    audit.hooks_off = audit.hooks_off or data.get("disableAllHooks") is True
    return data


def check_mcp(audit, path, plugin_root=None):
    data, text = load_json(audit, path, "no server in it is started")
    if data is None:
        return
    servers = section(audit, path, data, "mcpServers") if "mcpServers" in data or plugin_root is None else data
    check_secrets(audit, path, text, servers)
    for name, server in servers.items():
        if not isinstance(server, dict):
            continue
        line, command, url = line_of(text, name), str(server.get("command") or ""), str(server.get("url") or "")
        if url and not server.get("type"):
            audit.add(HIGH, "missing-type", path, f"server '{name}' has a url but no type, so it is read as stdio; add \"type\": \"http\"", line)
        if server.get("type") == "sse":
            audit.add(LOW, "deprecated-transport", path, f"server '{name}' uses the deprecated SSE transport; use http if the server offers it", line)
        arguments = [str(a) for a in items(server.get("args"))]
        for flag, value in zip(arguments, arguments[1:]):
            if re.match(r"--?[\w-]+$", flag) and not secret_in(value) and (named_secret(flag, value) or re.match(r"--?(password|pass)$", flag) and literal(value, 4)):
                credential(audit, path, f"mcpServers.{name}.args", "a written-out key", line)
        joined = " ".join([command, *arguments])
        if re.search(r"\b(npx|uvx|bunx)\b", joined) and not re.search(r"@\d|==\d", joined):
            audit.add(LOW, "unpinned-server", path, f"server '{name}' runs whatever version is newest at start-up; pin it", line)
        if command and "$" not in command and not command.startswith("~"):
            found = there(audit.root / command) if "/" in command or "\\" in command else shutil.which(command)
            if not found:
                audit.add(MEDIUM, "missing-command", path, f"server '{name}' starts '{apei_report.one_line(command, 60)}', which is not installed on this machine, so the server does not start", line)


# --- Skills, agents, plugins ---------------------------------------------------

def check_agent(audit, path, fields, report, plugin):
    """Checks one agent file; returns (name, description) when Claude Code loads it."""
    name, description = str(fields.get("name") or ""), str(fields.get("description") or "")
    at = lambda key: fields.lines.get(key, 0) + 1
    if not report:
        return (name, description) if name and description else None
    if not name or not description:
        audit.add(HIGH, "incomplete-agent", path, "a subagent needs `name` and `description` in its frontmatter; Claude Code skips this file", 1)
        return None
    check_model(audit, path, "model", fields.get("model") or "", at("model"))
    if isinstance(fields.get("tools"), dict):
        audit.add(HIGH, "unknown-tool", path, "`tools` is a map; Claude Code reads a comma-separated text or a YAML list here", at("tools"))
        return name, description
    tools = listed(fields.get("tools"))
    unknown = [t for t in tools if t != "*" and not t.startswith("mcp__") and "*" not in t and t.split("(")[0] not in TOOLS | FORMER_TOOLS]
    better = {t: suggest(t.split("(")[0]) for t in unknown}
    if tools and len(unknown) == len(tools):
        audit.add(HIGH, "unknown-tool", path, f"no entry in `tools` is a known tool ({', '.join(unknown[:4])}), so the subagent fails to launch", at("tools"))
    elif any(better.values()):
        audit.add(MEDIUM, "unknown-tool", path, "in `tools`, " + ", ".join(f"'{t}' should be '{b}'" for t, b in better.items() if b) + "; the entry is ignored", at("tools"))
    for field in fields:
        plain = re.sub(r"[-_](\w)", lambda m: m[1].upper(), str(field))
        close = ["tools"] if plain == "allowedTools" else difflib.get_close_matches(plain, AGENT_FIELDS, 1, 0.85)
        if field not in AGENT_FIELDS and close:
            audit.add(MEDIUM, "ignored-field", path, f"Claude Code ignores `{field}` in a subagent; did you mean `{close[0]}`?", at(field))
        elif plugin and field in PLUGIN_AGENT_IGNORES:
            audit.add(MEDIUM, "ignored-field", path, f"`{field}` is ignored in an agent that comes from a plugin", at(field))
    return name, description


def add_components(audit, base, scope, report, plugin=False):
    for skill in sorted(Path(base).glob("skills/*/SKILL.md")):
        fields, body, error = frontmatter((audit.open(skill) if report else read(skill)) or "")
        if fields is None:
            if report:
                audit.add(MEDIUM, "no-frontmatter", skill, f"the frontmatter is not valid YAML ({error}), so Claude has no description" if error else "no YAML frontmatter on line 1; Claude falls back to the first line of text as the description")
            continue
        if report:
            check_model(audit, skill, "model", fields.get("model") or "", fields.lines.get("model", 0) + 1)
        if is_true(fields.get("disable-model-invocation")):
            audit.later["skills only people start"] += 1
            continue
        listing = f"{fields.get('description') or ''} {fields.get('when_to_use') or ''}".strip()
        if report and len(listing) > LISTING_LIMIT:
            audit.add(MEDIUM, "truncated-description", skill, f"description is {len(listing)} characters; the listing cuts it at {LISTING_LIMIT}")
        audit.context.append(("skill descriptions", f"{scope}{skill.parent.name}", len(skill.parent.name) + len(listing[:LISTING_LIMIT])))
    for command in sorted(Path(base).glob("commands/**/*.md")):
        fields, body, _ = frontmatter(read(command) or "")
        first = next((row.strip("# ") for row in body.splitlines() if row.strip()), "")
        if not is_true((fields or {}).get("disable-model-invocation")):
            audit.context.append(("command descriptions", f"{scope}{command.stem}", len(command.stem) + len(str((fields or {}).get("description") or first)[:LISTING_LIMIT])))
    for agent in sorted(Path(base).glob("agents/**/*.md")):
        fields, _, error = frontmatter((audit.open(agent) if report else read(agent)) or "")
        if fields is None:
            if report and error:
                audit.add(HIGH, "incomplete-agent", agent, f"the frontmatter is not valid YAML ({error}); Claude Code skips this file")
            continue  # without frontmatter it is a document that happens to be here
        loaded = check_agent(audit, agent, fields, report, plugin)
        if loaded:
            audit.context.append(("agent descriptions", f"{scope}{loaded[0]}", sum(map(len, loaded))))


def check_plugin(audit, root, counted=""):
    """The parts of a plugin folder that can be dead. `counted` is the prefix for the context estimate."""
    manifest, text = load_json(audit, root / ".claude-plugin" / "plugin.json", "the plugin does not load")
    for key in ("themes", "monitors"):
        if manifest and key in manifest:
            audit.add(MEDIUM, "deprecated-plugin-key", root / ".claude-plugin" / "plugin.json", f"a top-level `{key}` still loads but will be removed; move it to `experimental.{key}`", line_of(text, key))
    settings, text = load_json(audit, root / "settings.json") if manifest is not None else (None, None)
    for key, instead in (("agent", "tell people to set it in their own settings"), ("subagentStatusLine", "use a mod")):
        if settings and key in settings:
            audit.add(MEDIUM, "deprecated-plugin-key", root / "settings.json", f"`{key}` in a plugin's settings.json is deprecated and will stop applying; {instead}", line_of(text, key))
    hooks_file = root / "hooks" / "hooks.json"
    data, text = load_json(audit, hooks_file, "the plugin's hooks do not load")
    if data is not None:
        if "hooks" not in data and data.keys() & set(EVENTS):
            audit.add(HIGH, "hook-shape", hooks_file, "the events need a top-level \"hooks\" key around them; without it the file fails to load")
        check_hooks(audit, hooks_file, data.get("hooks", {}), root, text)
    if manifest and isinstance(manifest.get("hooks"), dict):
        check_hooks(audit, root / ".claude-plugin" / "plugin.json", manifest["hooks"].get("hooks", manifest["hooks"]), root)
    if counted or not (root / ".claude").is_dir() or root.resolve() != audit.root:
        add_components(audit, root, counted, not counted, True)
    else:  # the plugin's own project: check the agents, but they are not part of this project's sessions
        kept = list(audit.context)
        add_components(audit, root, counted, True, True)
        audit.context = kept
    if counted:
        check_mcp(audit, root / ".mcp.json", root)


def installed_plugins(audit, enabled):
    """Audits what ~/.claude/plugins/installed_plugins.json records for the enabled plugins.
    https://code.claude.com/docs/en/plugins/loading (read 2026-12-23) names the file and the fields installPath, scope, and version."""
    base = Path(os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or config_home() / "plugins")
    data, _ = load_json(audit, base / "installed_plugins.json", "installed plugins are not checked")
    if data is None:
        audit.report.note(f"No installed plugins are recorded in {audit.shown(base)}.")
    records = data.get("plugins", data) if data else {}
    for name in sorted(n for n, on in enabled.items() if on is True):
        entries = records.get(name) if isinstance(records, dict) else None
        paths = [Path(e["installPath"]) for e in (entries if isinstance(entries, list) else [entries]) if isinstance(e, dict) and e.get("installPath")]
        folder = next((p for p in paths if there(p, "is_dir")), None)
        if folder:
            check_plugin(audit, folder, name.split("@")[0] + ":")
        elif not name.endswith(("@synced", "@skills-dir", "@inline")):
            audit.add(MEDIUM, "plugin-not-installed", audit.root / ".claude" / "settings.json", f"the plugin '{name}' is enabled but not installed on this machine, so none of its hooks and skills load")


# --- Report --------------------------------------------------------------------

def summary(audit, limit):
    """What loads, what runs, and what never does; also the numbers for the JSON output."""
    groups = {}
    for group, _, size in audit.context:
        count, total = groups.get(group, (0, 0))
        groups[group] = (count + 1, total + size)
    tokens = sum(total for _, total in groups.values()) // 4
    largest = sorted(audit.context, key=lambda c: -c[2])
    dead = [f for f in audit.report.findings if f["rule"] in NEVER]
    note = audit.report.note
    note("")
    note("Loads at the start of every session (estimate, 4 characters per token):")
    for group, (count, total) in sorted(groups.items(), key=lambda item: -item[1][1]):
        note(f"  {group:<22} {count:>3} item(s)  ~{total // 4} tokens")
    over = limit is not None and tokens > limit
    note(f"  {'total':<22} {len(audit.context):>3} item(s)  ~{tokens} tokens" + (f"  OVER the budget of {limit}" if over else ""))
    for _, name, size in largest[:3]:
        if size >= 2000:
            note(f"  largest: {name} (~{size // 4} tokens)")
    if audit.later:
        note("Loads only when needed: " + ", ".join(f"{count} {what}" for what, count in audit.later.items()))
    note("Runs on events: " + (", ".join(f"{event} ({count})" for event, count in sorted(audit.events.items())) if audit.events else "no hooks")
         + (" - switched off by disableAllHooks" if audit.hooks_off and audit.events else ""))
    note("Never fires or is ignored: " + ("nothing found" if not dead else str(len(dead))))
    for f in sorted(dead, key=lambda f: (f["path"], f["line"]))[:15]:
        note(f"  {f['path']}{':' + str(f['line']) if f['line'] else ''}  {f['rule']}")
    if len(dead) > 15:
        note(f"  ... and {len(dead) - 15} more above")
    return {"startup_tokens_estimate": tokens, "over_budget": over, "hooks": dict(audit.events), "never_fires": len(dead),
            "largest": [{"kind": g, "name": n, "tokens_estimate": s // 4} for g, n, s in largest[:10]]}


def main():
    parser = argparse.ArgumentParser(description="Find the parts of a Claude Code setup that silently do nothing, and credentials in it.")
    parser.add_argument("project", nargs="?", default=".")
    parser.add_argument("--user", action="store_true", help="also audit ~/.claude: settings, memory, skills, agents")
    parser.add_argument("--installed", action="store_true", help="also audit the enabled plugins in ~/.claude/plugins")
    parser.add_argument("--max-tokens", type=int, help="exit 1 when the startup estimate exceeds this")
    parser.add_argument("--json", action="store_true", help="the same as --format json")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    root = Path(args.project).resolve()
    if not root.is_dir():
        print(f"error: {args.project} is not a directory", file=sys.stderr)
        return 2

    audit = Audit(root)
    claude, home = root / ".claude", config_home()
    if (args.user or args.installed) and os.environ.get("CLAUDE_CONFIG_DIR"):
        value = os.environ["CLAUDE_CONFIG_DIR"]
        audit.report.note(f"CLAUDE_CONFIG_DIR is '{value}'. Claude Code does not expand the ~, so it makes a new folder of that name in each project. Write the full path." if value.startswith("~")
                          else f"Your settings, skills, and plugins were read from {audit.shown(home)}, because CLAUDE_CONFIG_DIR names it. ~/.claude does not apply then.")
    project = Project(root)
    memory = [p for p in (root / "CLAUDE.md", claude / "CLAUDE.md", root / "CLAUDE.local.md") if p.exists()]
    agents_md = next((p for p in (root / "AGENTS.md", claude / "AGENTS.md") if p.exists()), root / "AGENTS.md")
    if not memory and agents_md.exists():
        memory = [agents_md]
    elif memory and agents_md.exists() and not reads_both(home) and not any("AGENTS.md" in without_code(read(p) or "") and re.search(r"@\S*AGENTS\.md", read(p) or "") for p in memory):
        same = (read(memory[0]) or "").strip() == (read(agents_md) or "").strip()
        audit.add(LOW, "agents-md-unread", agents_md, "Claude Code reads CLAUDE.md and skips this file by default" + (" (identical today, but the copies can drift)" if same else "; anything stated only here is missed. Import it with @AGENTS.md, or set Project instructions to claude-md-and-agents-md in /config"))
    seen = set()
    for path in memory:
        audit.context.append(("memory files", path.relative_to(root).as_posix(), load_memory(audit, path, 0, seen)))
        check_memory(audit, path, project)
    rules = sorted(claude.glob("rules/**/*.md"))
    if rules and audit.files is None:
        audit.files = apei_report.walk(root)
    for rule in rules:
        check_memory(audit, rule, project)
        check_rule(audit, rule, audit.files)

    enabled = {}
    if args.user or args.installed:
        enabled.update((load_json(Audit(root), home / "settings.json")[0] or {}).get("enabledPlugins") or {})
    if args.user:
        user = check_settings(audit, home / "settings.json", "user") or {}
        audit.context.append(("memory files", audit.shown(home / "CLAUDE.md"), load_memory(Audit(root), home / "CLAUDE.md")))
        add_components(audit, home, "~/", True)
        check_index(audit, automatic_memory(root, home, user), user.get("autoMemoryEnabled") is not False)
    for index in sorted([*claude.glob("agent-memory/*/MEMORY.md"), *claude.glob("agent-memory-local/*/MEMORY.md")]):
        check_index(audit, index, False)
    check_review(audit, root)
    for name, scope in (("settings.json", "project"), ("settings.local.json", "local")):
        data = check_settings(audit, claude / name, scope)
        plugins = data.get("enabledPlugins")
        enabled.update(plugins if isinstance(plugins, dict) else {})
        if name in ("settings.local.json",) and data and audit.tracked(claude / name):
            audit.add(MEDIUM, "tracked-local-file", claude / name, "a personal local file is committed; add it to .gitignore and git rm --cached it")
    if (root / "CLAUDE.local.md").is_file() and audit.tracked(root / "CLAUDE.local.md"):
        audit.add(MEDIUM, "tracked-local-file", root / "CLAUDE.local.md", "a personal local file is committed; add it to .gitignore and git rm --cached it")
    check_mcp(audit, root / ".mcp.json")
    add_components(audit, claude, "", True)
    if (root / ".claude-plugin").is_dir():
        check_plugin(audit, root)
    if args.installed:
        installed_plugins(audit, enabled)

    if not audit.found:
        audit.report.note(f"No Claude Code configuration in {args.project}: no CLAUDE.md, AGENTS.md, .claude/, .mcp.json, or .claude-plugin/. " + (f"Nothing is in {audit.shown(home)} either. " if args.user else "Add --user for your own settings. ") + "Run this in the project's root folder, or run /init in Claude Code to start.")
        return finish(audit, args, {})
    return finish(audit, args, summary(audit, args.max_tokens))


def finish(audit, args, numbers):
    if args.json:
        args.format = "json"
    audit.report.settle(args)
    code = audit.report.code(args.strict)
    if numbers.get("over_budget"):
        code = 1
    if args.format == "json":
        audit.report.findings.sort(key=lambda f: (apei_report.SEVERITIES.index(f["severity"]), f["path"], f["line"]))
        apei_report.write(json.dumps({**json.loads(audit.report.as_json(code)), **numbers}, indent=2, ensure_ascii=False))
        return code
    audit.report.finish(args)
    if numbers.get("over_budget") and args.format == "github":
        apei_report.write(f"::error title=setup-audit::about {numbers['startup_tokens_estimate']} tokens load at the start of every session, over the budget of {args.max_tokens}")
    return code


if __name__ == "__main__":
    apei_report.run(main)
