#!/usr/bin/env python3
"""Audits GitHub Actions workflows and composite actions for ways an outsider can take them over.

    audit_workflows.py                 .github/workflows/ and every action.yml of the project
    audit_workflows.py ci.yml          one file, or a folder
    audit_workflows.py --base main     what this branch adds, and HIGH findings it causes on older lines

Offline and read-only. It parses the YAML and the `${{ }}` expressions, works out which triggers a
stranger can start, and follows `if:` guards and `needs:`. Exit code: 0 = no HIGH finding, 1 = HIGH
finding, 2 = nothing was checked or a file could not be read. Standard library only.
"""

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
import apei_yaml
import base_tree

# Runs with the repository's secrets and a possibly writable token, and a person without write access can start it.
PRIVILEGED = {"pull_request_target", "workflow_run", "issues", "issue_comment", "discussion", "discussion_comment", "fork", "watch", "gollum"}
# GitHub withholds secrets and gives a read-only token when these come from a fork.
FORK_LIMITED = {"pull_request", "pull_request_review", "pull_request_review_comment"}
LOW_TRUST_CACHE = PRIVILEGED - {"fork", "watch", "gollum"}
MAINTAINER_TYPES = {"labeled", "unlabeled", "assigned", "unassigned", "milestoned", "demilestoned", "pinned", "unpinned",
                    "locked", "unlocked", "transferred", "review_requested", "auto_merge_enabled", "enqueued"}
OUTSIDER_ACTIONS = {"opened", "edited", "created", "synchronize", "reopened", "completed", "requested", "ready_for_review", "closed", "submitted"}

# Payload text that a person without write access chooses freely. Numbers, ids, SHAs, and logins are not on it.
UNTRUSTED = re.compile(r"""^github\.(?:
      head_ref
    | event\.(?:issue|pull_request|discussion)\.(?:title|body)
    | event\.pull_request\.head\.(?:ref|label|repo\.(?:default_branch|description|homepage))
    | event\.(?:comment|review|review_comment)\.body
    | event\.pages\.\*?\w*\.?page_name | event\.pages\.\*\.(?:page_name|title)
    | event\.(?:head_commit|commits\.(?:\*|\d+))\.(?:message|(?:author|committer)\.(?:name|email))
    | event\.workflow_run\.(?:head_branch|display_title|head_commit\.(?:message|author\.(?:name|email))|pull_requests\.(?:\*|\d+)\.head\.ref|head_repository\.description)
    | event\.changes\.(?:title|body|head\.ref)\.from
)$""", re.X)
UNTRUSTED_OBJECT = re.compile(r"^github(?:\.event(?:\.(?:issue|pull_request|discussion|comment|review|head_commit|commits|workflow_run|changes|pages)(?:\.\*|\.head)?)?)?$")
COMMIT_TEXT = re.compile(r"^github\.event\.(?:head_commit|commits)\b")
PR_CODE = re.compile(r"^github\.(?:head_ref|event\.pull_request\.(?:head\.(?:sha|ref)|merge_commit_sha)|event\.workflow_run\.(?:head_sha|head_branch|head_commit\.id|pull_requests\.(?:\*|\d+)\.head\.(?:sha|ref)))$")
PR_REPO = re.compile(r"^github\.event\.(?:pull_request\.head\.repo|workflow_run\.head_repository)\.(?:full_name|name|owner\.login|clone_url|html_url|ssh_url)$")

SCRIPT_INPUTS = {"actions/github-script": "script", "azure/cli": "inlineScript", "azure/powershell": "inlineScript",
                 "appleboy/ssh-action": "script", "nick-fields/retry": "command", "nick-invision/retry": "command"}
OFFICIAL = {"actions", "github"}
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?$")

# Commands that run what the checkout contains: package scripts, build files, tests, project scripts.
EXECUTES = re.compile(r"""(?:^|[\s;&|(])(?:
      (?:npm|pnpm|yarn|bun)(?:\s+(?:ci|install|i|run|test|t|exec|build|lint|start|add)\b|\s*$)
    | npx\s | pip3?\s+install\s+(?:-e\s+)?(?:-r\s|\.|-e) | uv\s+(?:run|sync|pip\s+install) | poetry\s+(?:install|run) | tox\b | nox\b | pytest\b
    | python3?\s+(?:-m\s+(?:pytest|unittest|build|pip\s+install\s+[-.])|LOCAL\.py) | make(?:\s|$) | cmake\s | cargo\s+(?:build|test|run|clippy|bench)
    | go\s+(?:test|run|build|generate) | mvn\s | \./\S+ | gradle\s | bundle\s+(?:install|exec) | rake\b | composer\s+(?:install|run)
    | dotnet\s+(?:build|test|run|restore) | docker\s+(?:build|compose) | docker-compose\s | (?:bash|sh|node|ruby|perl)\s+LOCAL\.(?:sh|js|mjs|cjs|rb|pl) | pre-commit\s+run
    | terraform\s+(?:init|plan|apply) | mix\s | swift\s+(?:build|test) | deno\s+(?:task|run|test)
)""".replace("LOCAL", r"""(?!\S*(?:RUNNER_TEMP|runner\.temp|ACTION_PATH|action_path|\$\{?HOME))["']?[^/~\s"'-]\S*"""), re.X | re.M)
FETCHES_PR = re.compile(r"gh\s+pr\s+checkout\b|git\s+(?:fetch|pull)\s[^\n]*\bpull/[^\s:\"']*(?::(?P<name>[\w./-]+))?")
USES_FETCHED = r"git\s+(?:-C\s+\S+\s+)?(?:checkout|switch|merge|rebase|reset\s+--hard|worktree\s+add|cherry-pick|read-tree)\s[^\n]*(?:FETCH_HEAD|HEAD_SHA|head_sha|HEAD_REF|\bpr[-_/]|\bPR_{})"

# Words of a command or a script that change something outside the pull request.
COMMENT_TYPES = {"created", "edited", "deleted"}  # every `github.event.action` of a comment
POWERFUL = re.compile(r"(?<![a-z])(?:re-?)?(?:deploy\w*|releas\w*|publish\w*|promot\w*|rollback|roll-back|merge|terraform|tofu|kubectl|helm|pulumi|destroy|migrat\w*|provision\w*|ship(?:it)?|prod(?:uction)?|npm\s+publish|docker\s+push|cherry-?pick|backport)(?![a-z])", re.I)
WRITING = {"every scope", "contents", "packages", "deployments", "id-token", "actions", "pages", "attestations"}
CALLER = re.compile(r"github\.(?:triggering_)?actor|GITHUB_(?:TRIGGERING_)?ACTOR|\.user\??\.login|sender\??\.login|author_?association|\bis_?(?:team_?|org_?)?(?:member|collaborator|maintainer)|context\.actor|payload\.sender|/permission\b", re.I)

AGENT_ACTIONS = {
    # action: (name, who may start it by default)
    "anthropics/claude-code-action": ("Claude Code", "write"),
    "anthropics/claude-code-base-action": ("Claude Code (base action)", "anyone"),
    "anthropics/claude-code-action/base-action": ("Claude Code (base action)", "anyone"),
    "openai/codex-action": ("Codex", "write"),
    "google-github-actions/run-gemini-cli": ("Gemini CLI", "anyone"),
    "google-gemini/gemini-cli-action": ("Gemini CLI", "anyone"),
}
AGENT_CLI = re.compile(r"""(?:^|[;&|(]\s*|\bnpx\s+(?:-y\s+|--yes\s+)?|\btimeout\s+\S+\s+|\bthen\s+|\bdo\s+|["`]|^\s*)(?:[\w./$\{\}"-]*/)?(?:
      (?P<claude>(?:@anthropic-ai/claude-code(?:@\S+)?|claude)(?=[^\n]*\s(?:-p|--print)\b)[^\n]*)
    | (?P<codex>(?:@openai/codex(?:@\S+)?|codex)\s+(?:[^\n|;]*\s)?(?:exec|e|review)\s)
    | (?P<gemini>(?:@google/gemini-cli(?:@\S+)?|gemini)(?=[^\n]*\s(?:-p|--prompt|--yolo|-y)\b))
    | (?P<copilot>copilot(?=[^\n]*\s(?:-p|--prompt)\b))
    | (?P<cursor>cursor-agent(?=[^\n]*\s(?:-p|--print)\b))
    | (?P<opencode>opencode\s+run\s) | (?P<aider>aider(?=[^\n]*\s(?:-m|--message)\b)) | (?P<goose>goose\s+run\s) | (?P<amp>amp(?=[^\n]*\s(?:-x|--execute)\b))
)""", re.X | re.M)
OPEN_TOOLS = re.compile(r"dangerously-(?:skip-permissions|bypass-approvals)|bypassPermissions|danger-full-access|--yolo\b|--allow-all(?:-tools)?\b|--full-auto|(?<![\w-])-y(?![\w-])")
MODEL_KEY = re.compile(r"ANTHROPIC|CLAUDE|OPENAI|CODEX|GEMINI|GOOGLE_API|VERTEX|BEDROCK|COPILOT|CURSOR|OPENROUTER", re.I)


# ---- expressions: https://docs.github.com/en/actions/reference/workflows-and-actions/expressions

TOKEN = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<num>-?(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?))|(?P<op>&&|\|\||==|!=|<=|>=|[<>!()\[\],.*])|(?P<name>[A-Za-z_][\w-]*))")


class Expression:
    """Parses one expression into tuples: ("path", text) ("str", v) ("call", name, args) ("and"|"or", a, b) ("cmp", op, a, b) ("not", a) ("lit", v)."""

    def __init__(self, text):
        self.tokens, at = [], 0
        text = text.strip()
        while at < len(text):
            match = TOKEN.match(text, at)
            if not match or match.end() == at:
                raise ValueError(text)
            self.tokens.append((match.lastgroup, match.group(match.lastgroup)))
            at = match.end()
        self.at = 0
        self.tree = self.chain("||")
        if self.at != len(self.tokens):
            raise ValueError(text)

    def peek(self):
        return self.tokens[self.at][1] if self.at < len(self.tokens) and self.tokens[self.at][0] == "op" else None

    def take(self, value=None):
        if self.at >= len(self.tokens) or (value is not None and self.peek() != value):
            raise ValueError("unexpected token")
        self.at += 1
        return self.tokens[self.at - 1]

    def chain(self, op):
        left = self.chain("&&") if op == "||" else self.compare()
        while self.peek() == op:
            self.take()
            left = ("or" if op == "||" else "and", left, self.chain("&&") if op == "||" else self.compare())
        return left

    def compare(self):
        left = self.unary()
        while self.peek() in ("==", "!=", "<", ">", "<=", ">="):
            left = ("cmp", self.take()[1], left, self.unary())
        return left

    def unary(self):
        if self.peek() == "!":
            self.take()
            return ("not", self.unary())
        return self.primary()

    def primary(self):
        kind, value = self.take()
        if kind == "str":
            return ("str", value[1:-1].replace("''", "'"))
        if kind == "num":
            return ("lit", value)
        if value == "(":
            inner = self.chain("||")
            self.take(")")
            return self.access(inner)
        if kind != "name":
            raise ValueError("unexpected token")
        if value.lower() in ("true", "false", "null"):
            return ("lit", value.lower())
        if self.peek() == "(":
            self.take()
            args = []
            while self.peek() != ")":
                args.append(self.chain("||"))
                if self.peek() == ",":
                    self.take()
            self.take(")")
            return self.access(("call", value.lower(), args))
        return self.access(("path", value.lower()))

    def access(self, node):
        while self.peek() in (".", "["):
            if self.take()[1] == ".":
                part = self.take()[1]
            else:
                inner = self.chain("||") if self.peek() != "*" else ("str", self.take()[1])
                self.take("]")
                part = inner[1] if inner[0] in ("str", "lit") else "*"
            if node[0] == "path":
                node = ("path", f"{node[1]}.{part}" if node[1].startswith(("steps", "needs", "env", "secrets", "inputs", "jobs", "vars")) else f"{node[1]}.{part}".lower())
        return node


def parse(text):
    try:
        return Expression(text).tree
    except (ValueError, IndexError, RecursionError):
        return None


def embedded(text):
    """The parsed expressions inside `${{ }}` with their source text."""
    found = []
    for match in re.finditer(r"\$\{\{(.*?)\}\}", text, re.S):
        body = match.group(1)
        found.append((match.group(0), parse(body), match.start()))
    return found


def sources(tree):
    """Paths whose text can come out of the expression. A comparison or contains() only yields true or false."""
    if tree is None:
        return []
    kind = tree[0]
    if kind == "path":
        return [tree[1]]
    if kind == "or":
        return sources(tree[1]) + sources(tree[2])
    if kind == "and":
        return sources(tree[2])
    if kind == "call" and tree[1] in ("format", "join", "tojson", "fromjson", "case"):
        return [p for arg in tree[2] for p in sources(arg)]
    return []


def paths(tree):
    """Every path mentioned anywhere in the expression."""
    if not isinstance(tree, tuple):
        return []
    if tree[0] == "path":
        return [tree[1]]
    children = tree[2] if tree[0] == "call" else tree[1:]
    return [p for child in children for p in paths(child)]


ACTOR = re.compile(r"^github\.(?:actor|triggering_actor|actor_id|event\.sender\.(?:login|type|id)|event\.(?:pull_request|issue|comment|review|discussion)\.user\.(?:login|type|id)|event\.workflow_run\.(?:actor|triggering_actor)\.login)$")
SAME_REPO = re.compile(r"^github\.event\.(?:pull_request\.head\.repo|workflow_run\.head_repository)\.(?:full_name|id|owner\.login|owner\.id|node_id)$|^github\.event\.pull_request\.head\.user\.login$")
OWN = re.compile(r"^github\.(?:repository|repository_id|repository_owner|repository_owner_id|event\.repository\.\w+|event\.repository\.owner\.login|event\.pull_request\.base\.repo\.[\w.]+)$")
ASSOCIATION = re.compile(r"^github\.event\.(?:comment|issue|pull_request|review|discussion)\.author_association$")
FORK_FLAG = re.compile(r"^github\.event\.(?:pull_request\.head\.repo|workflow_run\.head_repository)\.fork$")
MERGED = "github.event.pull_request.merged"  # a maintainer has accepted the code
TRUSTED_ROLES = {"OWNER", "MEMBER", "COLLABORATOR"}
LABELS = re.compile(r"^github\.event\.(?:label\.name|(?:pull_request|issue)\.labels(?:\.\*\.name|\.\*)?)$")


TEMPLATE_LABELS = set()  # labels that an issue form of this repository sets by itself: whoever opens the issue sets them


def by_template(event, value):
    return event == "issues" and str(value).lower() in TEMPLATE_LABELS


def possible(tree, event):
    """(can be true, can be false) when a person without write access causes `event`."""
    either = (True, True)
    if tree is None:
        return either
    kind = tree[0]
    if kind == "lit":
        return (tree[1] not in ("false", "null", "0"), tree[1] in ("false", "null", "0"))
    if kind == "not":
        return possible(tree[1], event)[::-1]
    if kind in ("and", "or"):
        a, b = possible(tree[1], event), possible(tree[2], event)
        return (a[0] and b[0], a[1] or b[1]) if kind == "and" else (a[0] or b[0], a[1] and b[1])
    if kind == "path":
        return (True, False) if FORK_FLAG.match(tree[1]) else (False, True) if tree[1] == MERGED else either
    if kind == "cmp":
        op, left, right = tree[1:]
        if left[0] != "path" and right[0] == "path":
            left, right = right, left
        if op not in ("==", "!=") or left[0] != "path":
            return either
        name, value = left[1], right[1] if right[0] in ("str", "lit") else None
        result = either
        if name == "github.event_name" and value:
            result = (value == event, value != event)
        elif name == "github.event.workflow_run.event" and value:
            result = either if value in PRIVILEGED | FORK_LIMITED else (False, True)
        elif name == "github.event.action" and value and (value in MAINTAINER_TYPES or value not in COMMENT_TYPES and event in ("issue_comment", "discussion_comment")):
            result = (False, True)
        elif ACTOR.match(name) and (value or right[0] == "path"):
            result = (False, True)
        elif SAME_REPO.match(name) and (value or (right[0] == "path" and OWN.match(right[1]))):
            result = (False, True)
        elif right[0] == "path" and SAME_REPO.match(right[1]) and OWN.match(name):
            result = (False, True)
        elif ASSOCIATION.match(name) and value:
            result = (False, True) if value in TRUSTED_ROLES else either
        elif name == MERGED and value in ("true", "false"):
            result = (value != "true", value == "true")
        elif FORK_FLAG.match(name) and value in ("true", "false"):
            result = (value == "true", value != "true")
        elif LABELS.match(name) and value:
            result = either if by_template(event, value) else (False, True)
        return result[::-1] if op == "!=" else result
    if kind == "call" and tree[1] == "contains" and len(tree[2]) == 2:
        where, what = tree[2]
        if where[0] == "call" and where[1] == "fromjson" and where[2]:
            where = where[2][0]
        if where[0] == "str" and what[0] == "path":
            words = set(re.findall(r"[\w-]+", where[1]))
            if ASSOCIATION.match(what[1]):
                return (False, True) if words <= TRUSTED_ROLES else either
            if ACTOR.match(what[1]):
                return (False, True)
            if what[1] == "github.event_name":
                return (event in words, event not in words)
        if where[0] == "path" and what[0] == "path" and ACTOR.match(what[1]) and where[1].startswith(("vars.", "env.", "secrets.")):
            return (False, True)
        if where[0] == "path" and LABELS.match(where[1]):
            return either if what[0] == "str" and by_template(event, what[1]) else (False, True)
    return either


def condition(value):
    """The tree of an `if:` value, which may stand with or without `${{ }}`."""
    if value is None:
        return ("lit", "true")
    if isinstance(value, bool):
        return ("lit", str(value).lower())
    text = str(value).strip()
    whole = re.fullmatch(r"\$\{\{(.*)\}\}", text, re.S)
    if whole and "${{" not in whole.group(1):
        text = whole.group(1)
    return parse(text)


# ---- the model

def as_list(value):
    return [] if value is None else list(value) if isinstance(value, list) else [value]


def mapping(value):
    return value if isinstance(value, dict) else {}


def triggers(document):
    """{event: its settings}. `on:` is a string in YAML 1.2 and True for YAML 1.1 readers; apei_yaml keeps the string."""
    on = document.get("on", document.get("true"))
    if isinstance(on, dict):
        return {str(k): v for k, v in on.items()}
    return {str(name): None for name in as_list(on)}


class File:
    def __init__(self, name, text, document):
        self.name, self.lines, self.doc = name, text.splitlines(), document
        self.on = triggers(document)
        self.jobs = {str(k): v for k, v in mapping(document.get("jobs")).items() if isinstance(v, dict)}

    def line_of(self, node, key, needle=None):
        """The line of a key, or of the first line at or below it that holds `needle`."""
        start = node.lines.get(key, getattr(node, "line", 0)) if hasattr(node, "lines") else 0
        if needle:
            first = needle.split("\n")[0]
            for number in range(start, min(start + 600, len(self.lines)) + 1):
                if number and first in self.lines[number - 1]:
                    return number
        return start

    def steps(self, job):
        return [s for s in as_list(job.get("steps")) if isinstance(s, dict)]


def split_uses(value):
    """("owner/repo", "path inside", "ref") of a `uses:` value that names a repository, or None."""
    match = re.match(r"([\w.-]+/[\w.-]+)((?:/[^@\s]+)?)@(\S+)$", str(value or "").strip())
    return (match.group(1).lower(), match.group(2).strip("/"), match.group(3)) if match else None


def action_name(step):
    parts = split_uses(step.get("uses"))
    return "" if not parts else "/".join(filter(None, parts[:2]))


def local_target(value):
    """The folder or file of a `uses:` in this repository: `./path`, or `$/path` for the workflow's own commit."""
    match = re.match(r"(?:\.|\$)/(.+)$", str(value or "").strip())
    return match.group(1).strip("/") if match else ""


def truthy(value):
    return str(value).strip().lower() == "true"


def version(ref, comment=""):
    """(major, exact) of a tag such as v4, v4.2.2, or a SHA with a `# v4.2.2` comment. (None, True) when unknown."""
    match = re.match(r"v?(\d+)(\.\d+)*$", ref) or (SHA.match(ref) and re.search(r"\bv?(\d+)((?:\.\d+)*)\b", comment))
    if not match:
        return None, bool(SHA.match(ref))
    return int(match.group(1)), bool(SHA.match(ref)) or "." in ref


class Audit:
    def __init__(self, report, root, added=None, owner=""):
        self.report, self.root, self.added, self.owner = report, Path(root), added, owner
        self.files, self.script_inputs, self.names, self.locked, self.broken = {}, {}, {}, None, False
        self.agents, self.only, self.dropped = [], None, []

    def add(self, severity, rule, file, lines, message, evidence=""):
        if self.only and file.name != self.only:
            return
        lines = [n for n in (lines if isinstance(lines, list) else [lines]) if n] or [1]
        if self.added is not None and not any(n in self.added.get(file.name, {}) for n in lines):
            self.dropped.append((severity, rule, file.name, lines[0], message, evidence, file.lines))
            return
        self.report.add(severity, rule, file.name, lines[0], message, evidence, file.lines)

    def load(self, name, path):
        text = apei_report.read_text(path)
        try:
            document = apei_yaml.load(text) if text is not None else None
        except apei_yaml.YamlError as error:
            text, document = None, f"YAML: {error}"
        if text is None:
            self.broken = True
            if self.only in (None, name):
                self.report.skip(name, document or "unreadable")
            return
        if not isinstance(document, dict) or not ("jobs" in document or "runs" in document):
            self.report.skip(name, "no jobs: or runs: key, so this is neither a workflow nor an action", incomplete=False)
            return
        self.report.checked += self.only in (None, name)
        self.files[name] = File(name, text, document)

    # ---- who can start it

    def outsider_events(self, file):
        """Triggers that a person without write access can cause: {event: "open" | "maintainer"}."""
        found = {}
        for event, settings in file.on.items():
            if event not in PRIVILEGED | FORK_LIMITED:
                continue
            types = {str(t) for t in as_list(mapping(settings).get("types"))}
            found[event] = "maintainer" if types and types <= MAINTAINER_TYPES and not (event == "issues" and "labeled" in types and TEMPLATE_LABELS) else "open"
            if event == "workflow_run" and not self.upstream_is_open(settings):
                del found[event]
        return found

    def upstream_is_open(self, settings):
        """False when every workflow this one waits for is in this repository and only starts on trusted events."""
        for name in as_list(mapping(settings).get("workflows")):
            upstream = self.names.get(str(name))
            if upstream is None or set(upstream.on) & (PRIVILEGED | FORK_LIMITED):
                return True
        return not as_list(mapping(settings).get("workflows"))

    def reach(self, file, job_id, step=None, seen=()):
        """{event: "open" | "maintainer"} for the events with which an outsider gets to this job and step."""
        job = file.jobs[job_id]
        result = {}
        for event, how in self.outsider_events(file).items():
            conditions = [condition(job.get("if"))] + ([condition(step.get("if"))] if step else [])
            if all(possible(tree, event)[0] for tree in conditions):
                result[event] = how
        always = re.search(r"\b(?:always|failure|cancelled)\s*\(", str(job.get("if", "")))
        if not always:
            for need in as_list(job.get("needs")):
                if str(need) in file.jobs and str(need) != job_id and str(need) not in seen:
                    before = self.reach(file, str(need), None, (*seen, job_id))
                    result = {e: h for e, h in result.items() if e in before}
        return result

    @staticmethod
    def permission_check(file, job_id, step=None):
        """A permission lookup in the job or in one it needs, or an `if:` on an output that sounds like a decision
        (`allowed`, `should_run`). What the script behind it decides is not known, so this only lowers the severity."""
        for holder in (file.jobs[job_id], step or {}):
            for path in paths(condition(holder.get("if"))):
                if re.match(r"(?:steps|needs)\..+\.outputs\.\S*(?:allow|auth|trust|permi|member|approv|safe|maintain|collab|should|skip|run|eligib|valid|proceed|continue|can_)", path, re.I):
                    return True
        for name in [job_id, *map(str, as_list(file.jobs[job_id].get("needs")))]:
            for step in file.steps(mapping(file.jobs.get(name))):
                text = f"{step.get('uses', '')} {step.get('run', '')} {mapping(step.get('with')).get('script', '')}"
                if re.search(r"(?i)permission|membership|check-(?:team|member)|(?:team|member)-check|authoriz", str(step.get("uses") or "")):
                    return True
                if re.search(r"collaborators/|getCollaboratorPermissionLevel|check-(?:user|actor)-permission|getMembershipForUser|author_association|team-membership|/memberships?/", text):
                    return True
        return False

    # ---- values

    def environment(self, file, job, step):
        merged = {}
        for scope in (file.doc.get("env"), job.get("env"), step.get("env")):
            merged.update({str(k): v for k, v in mapping(scope).items()})
        return merged

    def taint(self, file, job, step, tree, depth=0):
        """Untrusted payload paths that the value of an expression can carry, following env and job outputs."""
        found = []
        for path in sources(tree):
            if UNTRUSTED.match(path) or UNTRUSTED_OBJECT.match(path):
                found.append(path)
            elif depth < 4 and path.startswith("env."):
                value = self.environment(file, job, step).get(path[4:])
                found += self.taint_text(file, job, step, value, depth + 1)
            elif depth < 4 and (match := re.match(r"needs\.([^.]+)\.outputs\.([^.]+)$", path)):
                other = mapping(file.jobs.get(match.group(1)))
                found += self.taint_text(file, other, {}, mapping(other.get("outputs")).get(match.group(2)), depth + 1)
        return found

    def taint_text(self, file, job, step, text, depth=0):
        return [p for _, tree, _ in embedded(str(text or "")) for p in self.taint(file, job, step, tree, depth)]

    def permissions(self, file, job):
        """("unset" | "read" | "write", the scopes with write access)."""
        value = job.get("permissions", file.doc.get("permissions", "unset"))
        if value == "unset":
            return "unset", []
        if isinstance(value, str):
            return ("write", ["every scope"]) if value == "write-all" else ("read", [])
        scopes = [str(k) for k, v in mapping(value).items() if v == "write"]
        return ("write", scopes) if scopes else ("read", [])

    @staticmethod
    def secrets(*nodes):
        """Names of secrets used in the given nodes, without the automatic token."""
        names = set()

        def visit(node):
            if isinstance(node, dict):
                for value in node.values():
                    visit(value)
            elif isinstance(node, list):
                for value in node:
                    visit(value)
            elif isinstance(node, str) and "${{" in node:
                for _, tree, _ in embedded(node):
                    for path in paths(tree):
                        if path == "secrets" or path.startswith("secrets."):
                            names.add(path[8:] or "all of them")
        for node in nodes:
            visit(node)
        return sorted(n for n in names if n.upper() != "GITHUB_TOKEN")

    # ---- rules

    def run(self):
        for file in self.files.values():
            if file.jobs and file.doc.get("name"):
                self.names[str(file.doc["name"])] = file
            self.names.setdefault(file.name, file)
        TEMPLATE_LABELS.clear()
        TEMPLATE_LABELS.update(template_labels(self.root))
        for file in self.files.values():
            self.script_inputs[file.name] = self.find_script_inputs(file)
        for file in self.files.values():
            self.pinning(file)
            if file.jobs:
                self.workflow(file)
            else:
                self.composite(file)

    @staticmethod
    def scripts(step):
        """(holder node, key, text) of everything in a step that is executed as code."""
        found = []
        if isinstance(step.get("run"), str):
            found.append((step, "run", step["run"]))
        key = SCRIPT_INPUTS.get(action_name(step))
        with_ = mapping(step.get("with"))
        if key and isinstance(with_.get(key), str):
            found.append((with_, key, with_[key]))
        return found

    def find_script_inputs(self, file):
        """Inputs of a local action or reusable workflow that end up inside a script: {input: line}."""
        found = {}
        if file.jobs:
            if "workflow_call" not in file.on:
                return found
            steps = [(job, s) for job in file.jobs.values() for s in file.steps(job)]
        else:
            steps = [({}, s) for s in as_list(mapping(file.doc.get("runs")).get("steps")) if isinstance(s, dict)]
        for job, step in steps:
            env = self.environment(file, job, step)
            for node, key, text in self.scripts(step):
                for source, tree, _ in embedded(text):
                    for path in sources(tree):
                        if path.startswith("env.") and path[4:] in env:
                            inner = [p for _, t, _ in embedded(str(env[path[4:]] or "")) for p in sources(t)]
                        else:
                            inner = [path]
                        for item in inner:
                            if item.startswith("inputs."):
                                found.setdefault(item[7:], file.line_of(node, key, source))
        return found

    def composite(self, file):
        steps = [s for s in as_list(mapping(file.doc.get("runs")).get("steps")) if isinstance(s, dict)]
        file.jobs = {}
        for step in steps:
            for node, key, text in self.scripts(step):
                for source, tree, _ in embedded(text):
                    if found := self.taint(file, {}, step, tree):
                        self.add("HIGH", "script-injection", file, file.line_of(node, key, source),
                                 f"`{found[0]}` is pasted into a script before the shell starts. Every workflow that uses this action on an issue, comment, or pull request event runs what a stranger wrote there. Pass it through `env:` and use the quoted shell variable.", source)
            self.unsecure(file, step)
        names = self.script_inputs.get(file.name)
        if names:
            first = min(names.values())
            self.add("LOW", "input-in-script", file, [first, *names.values()],
                     f"{len(names)} input(s) are pasted into a script: {', '.join(sorted(names)[:5])}. A caller that passes a branch name or a title gets it executed. Hand inputs over through `env:`.")

    def workflow(self, file):
        self.token(file)
        self.references(file)
        self.dead_upstream(file)
        self.runner(file)
        for job_id, job in file.jobs.items():
            self.injection(file, job_id, job)
            self.environment_file(file, job_id, job)
            self.pr_checkout(file, job_id, job)
            self.agent(file, job_id, job)
            self.command(file, job_id, job)
            self.artifacts(file, job_id, job)
            self.secret_scope(file, job_id, job)
            self.cache(file, job_id, job)
            self.conditions(file, job_id, job)
        self.unsecure_commands(file)

    def injection(self, file, job_id, job):
        for step in file.steps(job):
            for node, key, text in self.scripts(step):
                for source, tree, _ in embedded(text):
                    found = self.taint(file, job, step, tree)
                    if found:
                        self.inject(file, job_id, step, file.line_of(node, key, source), found[0], source, "a script")
            if folder := local_target(step.get("uses")):
                self.passed_input(file, job_id, job, step, folder)
        if folder := local_target(job.get("uses")):
            self.passed_input(file, job_id, job, job, folder)

    def passed_input(self, file, job_id, job, holder, folder):
        """An untrusted value handed to a local action or workflow that pastes this input into a script."""
        for name in (folder, *(f"{folder}/{n}".lstrip("/") for n in ("action.yml", "action.yaml"))):
            for key, value in mapping(holder.get("with")).items():
                if str(key) in self.script_inputs.get(name, {}):
                    found = self.taint_text(file, job, holder if holder is not job else {}, value)
                    if found:
                        self.inject(file, job_id, None if holder is job else holder, file.line_of(holder["with"], key), found[0], str(value),
                                    f"a script in {name}, line {self.script_inputs[name][str(key)]}")

    def inject(self, file, job_id, step, line, path, source, sink):
        reach = self.reach(file, job_id, step)
        self_written = re.match(r"github\.event\.(comment|review|review_comment)\.body$", path)
        fix = "Set it in `env:` and use the quoted shell variable, for example \"$TITLE\"."
        job = file.jobs[job_id]
        level, scopes = self.permissions(file, job)
        if event := next((e for e in reach if e in PRIVILEGED and reach[e] == "open" and self.carries(path, e)), None):
            gate = self.permission_check(file, job_id, step)
            text = f"`{path}` is pasted into {sink} before the shell starts, and a stranger can trigger this with `{event}`: the text they write runs with this job's token and secrets. {fix}"
            if gate:
                text += " A check that this script cannot follow stands before it; confirm that it stops strangers."
            self.add("MEDIUM" if gate else "HIGH", "script-injection", file, line, text, source)
        elif any(e in FORK_LIMITED and self.carries(path, e) for e in reach):
            self.add("MEDIUM", "script-injection", file, line,
                     f"`{path}` is pasted into {sink} before the shell starts, so the author of a pull request can run commands here. From a fork the job has no secrets and a read-only token, which limits the damage until the trigger changes. {fix}", source)
        elif any(self.carries(path, e) for e in self.outsider_events(file)) and not self_written:
            self.add("MEDIUM", "script-injection", file, line,
                     f"`{path}` is pasted into {sink}. A guard keeps strangers from starting this job, but they still choose the text, and it runs when a maintainer starts it. {fix}", source)
        elif COMMIT_TEXT.match(path) and "push" in file.on:
            power = "a token that can write" if level == "write" else "this job's token"
            self.add("MEDIUM", "script-injection", file, line,
                     f"`{path}` is pasted into {sink}. Commit messages and author names of merged pull requests are written by their authors, so they reach the shell with {power}. {fix}", source)

    @staticmethod
    def carries(path, event):
        """Whether the payload of this event has that field with text from an outsider."""
        if event == "workflow_run":
            return "workflow_run" in path or path in ("github", "github.event")
        if COMMIT_TEXT.match(path):
            return False
        if path in ("github", "github.event"):
            return True
        if path == "github.head_ref" or ".pull_request." in path or path.startswith("github.event.pull_request"):
            return event.startswith("pull_request")
        for word, events in ((".issue", ("issues", "issue_comment")), (".discussion", ("discussion", "discussion_comment")),
                             (".comment", ("issue_comment", "discussion_comment", "pull_request_review_comment")), (".review", ("pull_request_review", "pull_request_review_comment")),
                             (".pages", ("gollum",)), (".changes", ("issues", "issue_comment", "pull_request", "pull_request_target", "discussion", "discussion_comment"))):
            if path.startswith("github.event" + word):
                return event in events
        return False

    def environment_file(self, file, job_id, job):
        """Untrusted text written to GITHUB_ENV or GITHUB_PATH: a line break in it sets any variable for later steps."""
        for step in file.steps(job):
            text = step.get("run")
            if not isinstance(text, str) or not re.search(r"GITHUB_(?:ENV|PATH)\b", text):
                continue
            reach = [e for e, how in self.reach(file, job_id, step).items() if e in PRIVILEGED and how == "open"]
            if not reach:
                continue
            env = self.environment(file, job, step)
            for name, value in env.items():
                found = self.taint_text(file, job, step, value)
                if found and any(re.search(r"\$\{?" + re.escape(name) + r"\b", line) and re.search(r"GITHUB_(?:ENV|PATH)", line) for line in text.splitlines()):
                    many_lines = re.search(r"body$|message$|^github(?:\.event)?$", found[0])
                    self.add("HIGH" if many_lines else "MEDIUM", "environment-injection", file, file.line_of(step, "run", "GITHUB_"),
                             f"`{found[0]}` is written to GITHUB_ENV or GITHUB_PATH. " + ("A line break in it sets any variable for the later steps, for example LD_PRELOAD. " if many_lines else "Check that it cannot hold a line break. ") + "Use GITHUB_OUTPUT, or write only values you computed.")

    # ---- pull request code in a privileged job

    def fetched_code(self, file, job, step, event):
        """(line, what, path, blocked by checkout) when this step brings in code from an outsider."""
        with_ = mapping(step.get("with"))
        if action_name(step) == "actions/checkout":
            ref, repository = str(with_.get("ref") or ""), str(with_.get("repository") or "")
            hits = [p for text in (ref, repository) for _, tree, _ in embedded(text) for p in self.expand(file, job, step, tree)]
            named = [p for p in hits if PR_CODE.match(p) or PR_REPO.match(p)]
            pull = re.search(r"refs/pull/|\bpull/\$\{\{", ref)
            unsafe = truthy(with_.get("allow-unsafe-pr-checkout"))
            looked_up = [p for p in hits if re.match(r"(?:steps|needs)\.", p) and re.search(r"sha|ref|branch|head" if event == "issue_comment" or unsafe else r"head|pr_?sha", p, re.I)]
            if event == "workflow_run":
                named = [p for p in named if "workflow_run" in p or PR_REPO.match(p)]
            if not (named or pull or looked_up):
                return None
            line = file.line_of(with_, "ref" if ref else "repository")
            uses_line = file.lines[file.line_of(step, "uses") - 1] if file.line_of(step, "uses") else ""
            major, exact = version(split_uses(step["uses"])[2], uses_line.partition("#")[2])
            floating = (major or 0) >= 2 and not exact
            blocked = event in ("pull_request_target", "workflow_run") and not unsafe and (floating or (major or 0) >= 7)
            return line, named[0] if named else pull.group(0) if pull else looked_up[0], str(with_.get("path") or ""), blocked
        if isinstance(step.get("run"), str) and (match := FETCHES_PR.search(step["run"])):
            if not match.group(0).startswith("gh") and " pull " not in match.group(0):  # a fetch alone changes no file
                steps = file.steps(job)
                after = "\n".join([step["run"][match.end():], *(str(s.get("run", "")) for s in steps[next(i for i, s in enumerate(steps) if s is step) + 1:])])
                name = re.escape(match.group("name") or "FETCH_HEAD")
                if not re.search(USES_FETCHED.replace("{}", "|" + name), after):
                    return None
            return file.line_of(step, "run", match.group(0)), match.group(0), "", False
        return None

    def expand(self, file, job, step, tree, depth=0):
        """Paths behind an expression, following env and job outputs."""
        found = []
        for path in sources(tree):
            value = None
            if path.startswith("env."):
                value = self.environment(file, job, step).get(path[4:])
            elif match := re.match(r"needs\.([^.]+)\.outputs\.([^.]+)$", path):
                value = mapping(mapping(file.jobs.get(match.group(1))).get("outputs")).get(match.group(2))
            inner = [p for _, t, _ in embedded(str(value or "")) for p in self.expand(file, job, step, t, depth + 1)] if value and depth < 4 else []
            found += inner or [path]
        return found

    def runs_code(self, step, folder):
        """What in this step runs files of the checkout, or an empty string."""
        text = step.get("run")
        if isinstance(text, str):
            if FETCHES_PR.search(text):
                text = text[FETCHES_PR.search(text).end():]
            code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
            if folder and folder not in code and folder not in str(step.get("working-directory", "")):
                return ""
            if match := EXECUTES.search(code) or AGENT_CLI.search(code):
                return " ".join(match.group(0).split()).strip("(;&|\"` ")[:60]
        if str(step.get("uses", "")).startswith("./") and not folder:
            return f"the local action {step['uses']}"
        if AGENT_ACTIONS.get(action_name(step), ("", ""))[1] == "anyone" and not folder:
            return f"{AGENT_ACTIONS[action_name(step)][0]}, which reads instructions and hooks from the checkout"
        return ""

    def pr_checkout(self, file, job_id, job):
        steps = file.steps(job)
        for index, step in enumerate(steps):
            reach = self.reach(file, job_id, step)
            for event in [e for e in ("pull_request_target", "workflow_run", "issue_comment") if e in reach]:
                fetched = self.fetched_code(file, job, step, event)
                if not fetched:
                    continue
                line, what, folder, blocked = fetched
                run = next(((s, r) for s in [step, *steps[index + 1:]] if (r := self.runs_code(s, folder.removeprefix("./"))) and self.reach(file, job_id, s).get(event)), None)
                level, _ = self.permissions(file, job)
                secrets = self.secrets(job, file.doc.get("env"))
                strong = level != "read" or bool(secrets)
                power = f"secrets ({', '.join(secrets[:3])})" if secrets else "a write token" if level == "write" else "a token whose rights are not limited here" if level == "unset" else "a read-only token"
                gate = self.permission_check(file, job_id, step) or reach[event] == "maintainer" or bool(job.get("environment"))
                trigger = file.line_of(file.doc.get("on") if hasattr(file.doc.get("on"), "lines") else file.doc, event if hasattr(file.doc.get("on"), "lines") else "on")
                if blocked:
                    severity = "MEDIUM"
                    text = f"`{event}` checks out the pull request's code (`{what}`). Since 20 July 2026 this version of actions/checkout refuses that for forks, so the step fails for outside contributors. Use `pull_request` for the build, and do not set allow-unsafe-pr-checkout to silence it."
                elif run and strong and not gate:
                    severity = "HIGH"
                    text = f"`{event}` checks out a stranger's code (`{what}`), then runs it with {power}: {run[1]}. Whoever opens a pull request owns this job. Build in a `pull_request` workflow without secrets, and pass results on as data."
                else:
                    severity = "MEDIUM"
                    why = ("a label, an environment, or a check that this script cannot follow stands before it; confirm that it stops strangers, and that the code cannot change after the approval" if run and gate else
                           "the token is read-only and no secret is named in the job, so keep it that way" if run else
                           "nothing here obviously runs it; keep it as data, and out of the workspace root")
                    text = f"`{event}` checks out a stranger's code (`{what}`) next to {power}; {why}."
                self.add(severity, "pr-code-in-privileged-job", file, [line, trigger, *([file.line_of(run[0], "run" if "run" in run[0] else "uses")] if run else [])], text)
                return

    def token(self, file):
        top = file.doc.get("permissions", "unset")
        open_events = [e for e in self.outsider_events(file) if e in PRIVILEGED and any(e in self.reach(file, i) for i in file.jobs)]
        if top == "write-all" or any(j.get("permissions") == "write-all" for j in file.jobs.values()):
            holder = file.doc if top == "write-all" else next(j for j in file.jobs.values() if j.get("permissions") == "write-all")
            self.add("HIGH" if open_events else "MEDIUM", "wide-token", file, file.line_of(holder, "permissions"),
                     "`permissions: write-all` hands every scope to every step, third-party actions included" + (f", and strangers can start this with `{open_events[0]}`" if open_events else "") + ". List the scopes that are used.")
        elif isinstance(top, dict) and len(file.jobs) > 1:
            scopes = [str(k) for k, v in top.items() if v == "write"]
            inheriting = [j for j in file.jobs.values() if "permissions" not in j]
            if scopes and len(inheriting) > 1:
                self.add("LOW", "wide-token", file, file.line_of(file.doc, "permissions"),
                         f"{len(inheriting)} jobs inherit write access to {', '.join(scopes[:4])}. Set it on the job that needs it.")
        if top == "unset":
            bare = [j for j in file.jobs.values() if "permissions" not in j]
            if bare:
                self.add("MEDIUM" if open_events else "LOW", "no-permissions", file, file.line_of(file.doc, "jobs"),
                         "No `permissions:`, so the token gets the repository default, which can be read and write on every scope" + (f"; `{open_events[0]}` lets strangers start this" if open_events else "") + ". Start with `permissions: contents: read`.")

    def pinning(self, file):
        self.load_lock()
        holders = []
        for job in file.jobs.values():
            if isinstance(job.get("uses"), str):
                holders.append((job, job["uses"], True))
            holders += [(s, s["uses"], False) for s in file.steps(job) if isinstance(s.get("uses"), str)]
        if not file.jobs:
            holders += [(s, s["uses"], False) for s in as_list(mapping(file.doc.get("runs")).get("steps")) if isinstance(s, dict) and isinstance(s.get("uses"), str)]
        locked, groups, official = file.name in (self.locked or ()), {}, []
        for node, value, reusable in holders:
            parts = split_uses(value)
            if not parts or SHA.match(parts[2]) or "${{" in value or (locked and not reusable):
                continue
            owner = parts[0].split("/")[0]
            if owner in OFFICIAL or owner == self.owner:
                official.append((file.line_of(node, "uses"), value.strip()))
            else:
                names = self.secrets(node.get("with"), node.get("env"), node.get("secrets"))
                if node.get("secrets") == "inherit":
                    names = ["all secrets"]
                group = groups.setdefault(value.strip(), ([], set(), reusable))
                group[0].append(file.line_of(node, "uses"))
                group[1].update(names)
        for value, (lines, names, reusable) in groups.items():
            kind = "reusable workflow" if reusable else "action"
            self.add("MEDIUM", "unpinned-action", file, lines,
                     f"The third-party {kind} `{value}` follows a tag or branch that its owner, or whoever takes over the account, can move" + (f"; it receives {', '.join(sorted(names)[:3])}" if names else "")
                     + ". Pin the full commit SHA with the version in a comment" + ("." if reusable else ", or lock the workflow with `gh actions-lock`."))
        if official:
            unique = sorted({v for _, v in official})
            self.add("LOW", "unpinned-action", file, [n for n, _ in official], f"{len(unique)} action(s) from GitHub or your own account use a tag: {', '.join(unique[:4])}{' ...' if len(unique) > 4 else ''}.")

    def load_lock(self):
        """Workflows covered by .github/workflows/actions.lock, which pins their actions by commit."""
        if self.locked is not None:
            return
        self.locked = set()
        text = apei_report.read_text(self.root / ".github/workflows/actions.lock")
        if text:
            try:
                self.locked = {str(k) for k in mapping(mapping(apei_yaml.load(text)).get("workflows"))}
            except apei_yaml.YamlError as error:
                self.report.skip(".github/workflows/actions.lock", f"YAML: {error}")

    def secret_scope(self, file, job_id, job):
        uses = str(job.get("uses", ""))
        if job.get("secrets") == "inherit" and uses and not local_target(uses):
            owner = uses.split("/")[0].lower()
            if owner != self.owner:
                self.add("MEDIUM", "secrets-inherit", file, file.line_of(job, "secrets"),
                         f"`secrets: inherit` hands every secret of this repository to {uses.split('@')[0]}. Name the ones it needs.")
        for holder in [job, *file.steps(job)]:
            for key in ("env", "with", "run"):
                for source, tree, _ in embedded("\n".join(map(str, holder[key].values())) if isinstance(holder.get(key), dict) else str(holder.get(key) or "")):
                    if "secrets.*" in sources(tree):
                        self.add("LOW", "all-secrets", file, file.line_of(holder, key, source), "A secret is looked up by a computed name, so GitHub hands the runner every secret of the repository. Name it, or map the names in the caller.", source)
                    elif "secrets" in sources(tree):
                        outside = split_uses(holder.get("uses")) and split_uses(holder.get("uses"))[0].split("/")[0] not in OFFICIAL | {self.owner}
                        self.add("HIGH" if outside else "MEDIUM", "all-secrets", file, file.line_of(holder, key, source),
                                 "The whole `secrets` context is handed over" + (" to a third-party action" if outside else "") + ", including secrets that are added later. Name the ones that are needed.", source)
        for name, box in [("container", job.get("container")), *mapping(job.get("services")).items()]:
            password = mapping(mapping(box).get("credentials")).get("password")
            if password and "${{" not in str(password):
                self.add("HIGH", "hard-coded-password", file, file.line_of(box["credentials"], "password"), f"The registry password of `{name}` is written in the workflow. Replace it with a secret, and change the password.")

    def runner(self, file):
        jobs = []
        for job_id, job in file.jobs.items():
            value = job.get("runs-on")
            labels = as_list(mapping(value).get("labels") if isinstance(value, dict) else value)
            if any("self-hosted" in str(label) for label in labels) and self.reach(file, job_id).get("pull_request") == "open":
                jobs.append((job_id, file.line_of(job, "runs-on")))
        if jobs:
            self.add("MEDIUM", "self-hosted-runner", file, [n for _, n in jobs],
                     f"Pull requests run on your own machine ({', '.join(j for j, _ in jobs[:3])}). In a public repository a fork's code then executes there, and what it leaves behind stays for the next job. Use hosted or single-use runners, or require approval for every outside contributor.")

    def artifacts(self, file, job_id, job):
        kept = None
        for step in file.steps(job):
            with_ = mapping(step.get("with"))
            if action_name(step) == "actions/checkout" and str(with_.get("persist-credentials", "true")).lower() != "false" and not with_.get("path"):
                line = file.line_of(step, "uses")
                major, _ = version(split_uses(step["uses"])[2], file.lines[line - 1].partition("#")[2] if line else "")
                kept = line if major is not None and major < 6 else kept
            if action_name(step) == "actions/upload-artifact" and kept and truthy(with_.get("include-hidden-files")):
                whole = [p for p in str(with_.get("path", "")).split() if re.fullmatch(r"\.|\./|\*\*?|\./\*\*?|\$\{\{\s*github\.workspace\s*\}\}/?", p)]
                if whole and not re.search(r"!\S*\.git\b", str(with_.get("path", ""))):
                    self.add("HIGH", "token-in-artifact", file, [file.line_of(with_, "path"), kept],
                             "The artifact holds the whole workspace with hidden files, and actions/checkout before v6 keeps the token in .git/config. Anyone who can download the artifact gets it while the job runs. Set `persist-credentials: false`, or upload the build folder only.")

    def cache(self, file, job_id, job):
        mode = job.get("cache-mode", file.doc.get("cache-mode"))
        events = [e for e in self.reach(file, job_id) if e in LOW_TRUST_CACHE]
        if mode in ("write", "write-only") and events:
            holder = job if "cache-mode" in job else file.doc
            self.add("HIGH", "cache-write", file, file.line_of(holder, "cache-mode"),
                     f"`cache-mode: {mode}` lifts the read-only cache that GitHub gives `{events[0]}` runs. A stranger who gets code or files into this job can plant a cache that your release workflow restores. Remove it, and fill the cache from a `push` workflow.")

    def unsecure_commands(self, file):
        for holder in [file.doc, *file.jobs.values(), *(s for j in file.jobs.values() for s in file.steps(j))]:
            self.unsecure(file, holder)

    def unsecure(self, file, holder):
        env = mapping(holder.get("env"))
        if truthy(env.get("ACTIONS_ALLOW_UNSECURE_COMMANDS")):
            self.add("HIGH", "unsecure-commands", file, file.line_of(env, "ACTIONS_ALLOW_UNSECURE_COMMANDS"),
                     "ACTIONS_ALLOW_UNSECURE_COMMANDS lets anything a step prints set environment variables and PATH for later steps. Remove it, and write to $GITHUB_ENV and $GITHUB_PATH.")

    # ---- references that lead nowhere

    def dead_upstream(self, file):
        settings = file.on.get("workflow_run")
        known = {n for n, f in self.names.items() if f.jobs}
        whole = (self.root / ".github/workflows").is_dir() and file.name.startswith(".github/workflows/")
        for name in as_list(mapping(settings).get("workflows")):
            if whole and str(name) not in known and not re.search(r"[*?\[]", str(name)) and not self.broken:
                close = "; names are compared exactly" if str(name).lower() in {k.lower() for k in known} else ""
                self.add("MEDIUM", "dead-trigger", file, file.line_of(settings, "workflows"),
                         f"`workflow_run` waits for \"{name}\", but no workflow here has that name{close}. It never fires for that name. (GitHub's own workflows, such as CodeQL default setup, are not visible in the files.)")

    def references(self, file):
        for job_id, job in file.jobs.items():
            needs = [str(n) for n in as_list(job.get("needs"))]
            for need in needs:
                if need not in file.jobs:
                    self.add("HIGH", "unknown-job", file, file.line_of(job, "needs"), f"Job `{job_id}` needs `{need}`, which does not exist. GitHub rejects the whole file, so none of its jobs run.")
            seen, queue = set(), list(needs)
            while queue:
                name = queue.pop()
                if name == job_id:
                    self.add("HIGH", "needs-cycle", file, file.line_of(job, "needs"), f"Job `{job_id}` waits for itself through `needs`. GitHub rejects the file.")
                    break
                if name not in seen and name in file.jobs:
                    seen.add(name)
                    queue += [str(n) for n in as_list(file.jobs[name].get("needs"))]
            earlier = set()
            for part, scope in [("", {k: v for k, v in job.items() if k not in ("steps", "outputs")}), *[("step", s) for s in file.steps(job)], ("outputs", {"outputs": job.get("outputs")})]:
                self.dangling(file, job_id, job, needs, scope, earlier if part else None)
                if part == "step" and scope.get("id"):
                    earlier.add(str(scope["id"]).lower())

    def dangling(self, file, job_id, job, needs, scope, earlier):
        all_ids = {str(s["id"]).lower() for s in file.steps(job) if s.get("id")}
        texts = []

        def visit(node, key=None):
            if isinstance(node, dict):
                for k, v in node.items():
                    visit(v, k)
            elif isinstance(node, list):
                for v in node:
                    visit(v, key)
            elif isinstance(node, str):
                if "${{" in node:
                    texts.extend((source, tree) for source, tree, _ in embedded(node))
                elif key == "if":
                    texts.append((node.strip().split("\n")[0], condition(node)))
        visit(scope)
        for source, tree in texts:
            for path in paths(tree):
                parts = path.split(".")
                if len(parts) < 3 or "*" in parts[:2]:
                    continue
                line = file.line_of(scope if hasattr(scope, "lines") else job, None, source) if hasattr(scope, "lines") else file.line_of(job, None, source)
                line = line or getattr(scope, "line", 0) or job.line
                if parts[0] == "needs" and parts[1] not in {n for n in needs}:
                    if parts[1] in file.jobs or needs:
                        self.add("MEDIUM", "dead-reference", file, line, f"`{path}` is always empty: job `{job_id}` does not list `{parts[1]}` in `needs`.", source)
                elif parts[0] == "needs" and parts[2] == "outputs" and len(parts) > 3 and "*" not in parts:
                    other = file.jobs.get(parts[1], {})
                    if other and "uses" not in other and parts[3].lower() not in {str(k).lower() for k in mapping(other.get("outputs"))}:
                        self.add("MEDIUM", "dead-reference", file, line, f"`{path}` is always empty: job `{parts[1]}` declares no output `{parts[3]}`.", source)
                elif parts[0] == "steps" and earlier is not None and parts[1].lower() not in earlier:
                    why = "the step runs later" if parts[1].lower() in all_ids else "no step in this job has that id"
                    self.add("MEDIUM", "dead-reference", file, line, f"`{path}` is always empty: {why}.", source)

    def conditions(self, file, job_id, job):
        for holder in [job, *file.steps(job)]:
            value = holder.get("if")
            if isinstance(value, str) and "${{" in value and not re.fullmatch(r"\s*\$\{\{(?:(?!\}\}).)*\}\}", value, re.S):
                rest = re.sub(r"\$\{\{.*?\}\}", "", value, flags=re.S)
                if rest:
                    what = "a line break after `}}` (from `if: |` or `if: >`)" if not rest.strip() else "text outside `${{ }}`"
                    self.add("HIGH", "always-true-condition", file, file.line_of(holder, "if"),
                             f"This `if:` is always true: with {what}, GitHub builds a string, and a string that is not empty counts as true. Write the condition without `${{{{ }}}}`.", value)
            tree = condition(value) if value is not None else None
            events = [e for e in file.on if e in ("pull_request_target", "workflow_run", "issue_comment")]
            if tree and events and self.actor_is_bot(tree):
                self.add("MEDIUM", "spoofable-bot-check", file, file.line_of(holder, "if"),
                         "`github.actor` is whoever caused the last event, not who wrote the code: a stranger's branch passes once the bot touches it. Compare `github.event.pull_request.user.login`.", str(value))

    def actor_is_bot(self, tree):
        if not isinstance(tree, tuple):
            return False
        if tree[0] == "cmp" and tree[1] == "==":
            pair = {tree[2][:2], tree[3][:2]}
            return any(p[0] == "path" and p[1] in ("github.actor", "github.triggering_actor") for p in pair) and any(p[0] == "str" and p[1].endswith("[bot]") for p in pair)
        children = tree[2] if tree[0] == "call" else tree[1:]
        return any(self.actor_is_bot(c) for c in children)

    # ---- AI agents: untrusted input, secrets, and the power to act must not meet in one job

    def command(self, file, job_id, job):
        """A comment, an issue, or a discussion starts a job that holds something, and nobody asks who wrote it."""
        steps = file.steps(job)
        if any(action_name(s) in AGENT_ACTIONS or AGENT_CLI.search(str(s.get("run") or "")) for s in steps):
            return  # `agent` judges these
        reach = [e for e, how in self.reach(file, job_id).items() if how == "open" and e in ("issue_comment", "discussion_comment", "issues", "discussion")]
        if not reach or self.permission_check(file, job_id) or job.get("environment"):
            return
        code = " ".join(f"{s.get('run', '')} {mapping(s.get('with')).get('script', '')} {' '.join(map(str, mapping(s.get('env')).values())) if s.get('run') else ''}" for s in steps)
        called, unread = self.called_code(job, steps)
        if CALLER.search(code + called) or job.get("uses") and re.search(r"(?m)^ {4}environment:", called):
            return  # a script in the job looks at the person; whether it does so rightly is not known
        level, scopes = self.permissions(file, job)
        in_script = [w for s in steps for w in re.findall(r"""["'](/[a-z][\w-]*)""", str(s.get("run") or "")) if re.search(r"(?i)comment|body", str(s.get("run")) + str(s.get("env")))]
        for step in steps or [job]:
            event = next((e for e in reach if step is job or e in self.reach(file, job_id, step)), None)
            if not event:
                continue
            names = self.secrets(step, job.get("env"), file.doc.get("env"), job.get("secrets")) or (["all secrets"] if job.get("secrets") == "inherit" else [])
            words = [w for holder in (job, step) for w in asked_for(condition(holder.get("if")))] or in_script
            label = next((v for holder in (job, step) for v in label_tests(condition(holder.get("if"))) if by_template(event, v)), "")
            if not (words or label):  # a job that greets, sorts, or announces every new issue is no command
                continue
            does = " ".join(str(step.get(k) or "") for k in ("name", "run", "uses")) + " " + job_id
            wide = sorted(set(scopes) & WRITING)
            if not (names or wide) or not (step.get("run") or step.get("uses")):
                continue
            powerful = POWERFUL.search(" ".join(words)) or POWERFUL.search(does)
            if not powerful:
                continue
            how = f"{'a comment' if 'comment' in event else 'an issue' if event == 'issues' else 'a discussion'} with `{words[0]}`" if words else f"an issue from the template that sets the label `{label}`"
            power = f"with {', '.join(names[:3])}" if names else f"with a token that can write {', '.join(wide[:3])}"
            self.add("MEDIUM" if unread else "HIGH", "stranger-starts-job", file, file.line_of(step, "run" if step.get("run") else "uses"),
                     f"`{event}` lets anyone with a GitHub account start this: {how} runs `{' '.join(powerful.group(0).split())}` {power}, and nothing {'in this file ' if unread else ''}asks who wrote it{f' (`{unread}` may ask, and was not read)' if unread else ''}. "
                     "Add `contains(fromJSON('[\"OWNER\",\"MEMBER\",\"COLLABORATOR\"]'), github.event.comment.author_association)` to the `if:`" + ("" if "comment" in event else " (`github.event.issue.author_association` for an issue)") + ", or use an environment that needs an approval.")
            return

    def called_code(self, job, steps):
        """(text of the scripts and the workflow in this repository that a job runs, the name of the first that cannot be read)."""
        names = [name for s in steps for name in re.findall(r"(?<![\w./$-])(?:\./)?((?:[\w.-]+/)*[\w.-]+\.(?:sh|bash|py|js|mjs|cjs|ts|rb))(?![\w./-])", str(s.get("run") or ""))]
        names += [local_target(s.get("uses")) for s in steps if local_target(s.get("uses"))] + ([local_target(job["uses"]) or str(job["uses"])] if job.get("uses") else [])
        found, unread = "", ""
        for name in names:
            path = self.root / name
            path = next((p for p in (path, path / "action.yml", path / "action.yaml") if p.is_file()), None) if ".." not in name and "@" not in name else None
            text = apei_report.read_text(path) if path else None
            if text is None:
                unread = unread or name
            found += "\n" + (text or "")
        return found, unread

    def agent(self, file, job_id, job):
        for step in file.steps(job):
            name = action_name(step)
            with_, run = mapping(step.get("with")), step.get("run") if isinstance(step.get("run"), str) else ""
            code = "\n".join(line for line in run.splitlines() if not line.lstrip().startswith("#"))
            cli = AGENT_CLI.search(code)
            if name in AGENT_ACTIONS:
                label, default = AGENT_ACTIONS[name]
                line = file.line_of(step, "uses")
            elif cli:
                label, default = f"{cli.lastgroup} CLI", "anyone"
                line = file.line_of(step, "run", cli.group(0).strip().split("\n")[-1][:40].strip()) or file.line_of(step, "run")
            else:
                continue
            opened = ""
            for key, wide in (("allowed_non_write_users", r"\*|\S"), ("allowed_bots", r"\*"), ("allow-users", r"\*")):
                if default == "write" and re.search(wide, str(with_.get(key) or "")):
                    opened = f"`{key}: {with_[key]}` switches off the action's own write-access check"
                    line = file.line_of(with_, key)
                    break
            reach = {e: h for e, h in self.reach(file, job_id, step).items() if e in PRIVILEGED}
            open_events = [e for e, how in reach.items() if how == "open"]
            entrance = open_events and (default == "anyone" or opened)
            settings = " ".join([str(with_.get(k) or "") for k in ("claude_args", "settings", "codex-args", "sandbox", "safety-strategy", "allowed_tools", "permission-profile")] + [code])
            level, scopes = self.permissions(file, job)
            names = self.secrets(step, job.get("env"), file.doc.get("env"))
            if self.only and file.name != self.only:
                continue
            extra = [n for n in names if not MODEL_KEY.search(n)]
            tools = self.tools(settings)
            acts = level != "read" or bool(extra)
            core = re.search(r'"core"\s*:\s*\[([^\]]*)\]', settings)  # Gemini CLI: the only tools it gets
            narrow = tools == "narrow" or re.search(r"\bread-only\b", settings) or (core and not re.search(r"shell|write|replace|web_fetch", core.group(1)))
            self.agents.append(f"  {file.name} job {job_id}, {label}: outsider input {'YES via ' + open_events[0] if entrance else 'only through a maintainer' if reach else 'no'}; "
                               f"secrets {', '.join(names[:3]) or 'none named'}; can act {'YES' if acts and not narrow else 'limited tools' if acts else 'no'}"
                               f" ({'token: ' + ', '.join(scopes[:3]) if scopes else 'token rights not set' if level == 'unset' else 'read-only token'})")
            if not entrance:
                continue
            if re.search(r"\bgh-aw\b|\bawf\s", code):  # GitHub Agentic Workflows: container, network allow list, separate write job
                self.agents[-1] += ", inside the gh-aw sandbox (check its network list and safe outputs in the .md source)"
                continue
            gate = self.permission_check(file, job_id, step)
            parts = [f"Strangers can steer {label} here through `{open_events[0]}`" + (f": {opened}" if opened else ""),
                     f"it holds {', '.join(names[:3]) if names else 'the workflow token'}" + (f" and a token that can write {', '.join(scopes[:3])}" if scopes else " and a token whose rights are not limited" if level == "unset" else "")]
            limited = level == "write" and set(scopes) <= {"issues", "discussions", "id-token", "models", "copilot-requests"} and not extra
            severity = "HIGH" if acts and not narrow and not gate and not limited else "MEDIUM"
            advice = "Take one of the three away: let only people with write access start it, drop the secrets, or give it read-only tools and token, and let a second job without the agent do the writing."
            self.add(severity, "agent-open-to-strangers", file, line, f"{parts[0]}, and {parts[1]}. Text in an issue or a pull request can then make it leak or change things. {advice}")

    @staticmethod
    def tools(text):
        if OPEN_TOOLS.search(text):
            return "open"
        match = re.search(r"--allowed-?[tT]ools[= ]+(?:\"([^\"]*)\"|'([^']*)'|(\S+))", text)
        if not match:
            return "default"
        listed = next(filter(None, match.groups()), "")
        wide = re.search(r"(?:^|[,\s])(?:Bash(?:\((?:\*|:\*|git:?\s?\*|gh:?\s?\*|gh api[^)]*|curl[^)]*|node[^)]*|python[^)]*|npm[^)]*)\))?|WebFetch|Write|Edit)(?=[,\s]|$)", listed)
        return "open" if wide else "narrow"


def asked_for(tree):
    """The words that a condition looks for in the text of a comment, a title, or a body."""
    if not isinstance(tree, tuple):
        return []
    if tree[0] in ("cmp", "call"):
        inner = tree[2] if tree[0] == "call" else tree[2:]
        if any(isinstance(n, tuple) and n[0] == "path" and re.search(r"\.(?:body|title)$", n[1]) for n in inner) and (tree[0] == "call" or tree[1] == "=="):
            return [n[1] for n in inner if isinstance(n, tuple) and n[0] == "str" and n[1]]
    if tree[0] == "not":
        return []
    children = tree[2] if tree[0] == "call" else tree[1:]
    return [w for child in children for w in asked_for(child)]


def label_tests(tree):
    """The label names that a condition compares with."""
    if not isinstance(tree, tuple):
        return []
    inner = tree[2] if tree[0] == "call" else tree[1:]
    if any(isinstance(n, tuple) and n[0] == "path" and LABELS.match(n[1]) for n in inner):
        return [n[1] for n in inner if isinstance(n, tuple) and n[0] == "str"]
    return [w for child in inner for w in label_tests(child)]


def template_labels(root):
    """Labels in the issue templates and forms. GitHub sets them for everyone who uses the template."""
    found = set()
    folder = Path(root) / ".github" / "ISSUE_TEMPLATE"
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        text = apei_report.read_text(path, 200_000) if path.suffix.lower() in (".md", ".yml", ".yaml") else None
        if text and path.suffix.lower() == ".md":
            text = text.split("---")[1] if text.startswith("---") and text.count("---") > 1 else ""
        try:
            labels = mapping(apei_yaml.load(text)).get("labels") if text else None
        except apei_yaml.YamlError:
            continue
        for label in as_list(labels):
            found |= {part.strip().lower() for part in str(label).split(",") if part.strip()}
    return found


def find_files(root):
    names = apei_report.walk(root, r"(^|/)(node_modules|vendor|testdata|fixtures?|test-data|__fixtures__)/")
    inside = [n for n in names if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", n)]
    nested = [n for n in names if re.search(r"/\.github/workflows/[^/]+\.ya?ml$", n)]
    return inside + [n for n in names if re.search(r"(^|/)action\.ya?ml$", n)], nested


def remote_owner(root):
    url = apei_report.git(root, "config", "--get", "remote.origin.url") or ""
    match = re.search(r"github\.com[:/]+([\w.-]+)/", url)
    return match.group(1).lower() if match else ""


def main():
    parser = argparse.ArgumentParser(description="Finds GitHub Actions workflows and composite actions that outsiders can take over, unpinned actions, wide tokens, AI agents open to strangers, and dead references.")
    parser.add_argument("path", nargs="?", default=".", help="project folder, folder with workflow files, or one file (default: .)")
    parser.add_argument("--base", help="report findings that touch a line added since this branch or commit, and HIGH ones that the change causes on older lines")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("workflow-audit")
    path = Path(args.path)
    if not path.exists():
        report.skip(args.path, "no such file or folder")
        return report.finish(args)
    root, nested, only = path, [], None
    if path.is_file():
        path = path.resolve()
        inside = path.parent.name == "workflows" and path.parent.parent.name == ".github"
        root = path.parents[2] if inside else path.parent
        only = path.relative_to(root).as_posix()
        names = find_files(root)[0] if inside else [only]  # the others are read to resolve names, not reported
        names = names if only in names else [only, *names]
    else:
        names, nested = find_files(path)
        if not names:
            names, nested = [p.name for p in sorted(path.iterdir()) if p.is_file() and p.suffix in (".yml", ".yaml")] if path.name == "workflows" else [], nested
    added = None
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
    audit = Audit(report, root, added, remote_owner(root))
    audit.only = only
    for name in names:
        audit.load(name, root / name)
    audit.run()
    if args.base:
        def judge(folder):
            before = Audit(apei_report.Report("before"), folder, {}, audit.owner)
            for name in find_files(folder)[0] or [p.name for p in sorted(folder.iterdir()) if p.suffix in (".yml", ".yaml")]:
                before.load(name, folder / name)
            before.run()
            return before.dropped
        if any(re.search(r"(?:^|/)\.github/|(?:^|/)action\.ya?ml$", Path(n).as_posix()) for n in apei_report.changed_files(root, args.base) or ()):
            base_tree.add_caused(report, root, args.base, audit.dropped, re.compile(r"(?:^|/)\.github/|(?:^|/)action\.ya?ml$|\.(?:ya?ml|sh|bash|py|js|mjs|cjs|ts|rb)$"), judge)
    if audit.agents and args.format == "text":
        report.note("AI agent jobs (keep at most two of: outsider input, secrets, power to act):")
        report.notes += audit.agents[:20]
    if nested:
        report.note(f"{len(nested)} workflow file(s) in nested folders were left out, because GitHub does not run them there: {nested[0]}{' ...' if len(nested) > 1 else ''}")
    if (root / ".gitlab-ci.yml").is_file():
        report.skip(".gitlab-ci.yml", "GitLab CI is not covered by this script", incomplete=False)
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
