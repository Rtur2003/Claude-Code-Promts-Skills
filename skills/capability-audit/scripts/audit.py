#!/usr/bin/env python3
"""Reads a plugin, skill, or MCP server before you install or enable it, and reports what it could do.

    audit.py owner/repo another/repo@v1.2.0      from GitHub, at the commit it names in the output
    audit.py --path ~/.claude/plugins/cache/m/p  a folder on this machine, offline
    audit.py --path DIR --lock plugin.lock       write the hash of every file
    audit.py --path DIR --check-lock plugin.lock report what an update changed

From GitHub it downloads one archive per repository into memory; nothing is unpacked, installed, or run.
Exit code: 0 = read completely, no HIGH finding, 1 = HIGH finding (MEDIUM with --strict), 2 = a candidate
or a file could not be read. It never says that something is safe. Python standard library only.
"""

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import datetime as dt  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import tarfile  # noqa: E402
import unicodedata  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402
import zlib  # noqa: E402
from bisect import bisect_right  # noqa: E402
from collections import Counter  # noqa: E402
from functools import lru_cache  # noqa: E402
from pathlib import Path, PurePosixPath  # noqa: E402

import apei_report  # noqa: E402
import apei_yaml  # noqa: E402
import plain_words  # noqa: E402

HIGH, MEDIUM, LOW = "HIGH", "MEDIUM", "LOW"
API, ARCHIVE = "https://api.github.com", "https://codeload.github.com"
AGENT = "apei-capability-audit"
MAX_DOWNLOAD, MAX_UNPACKED, MAX_FILES = 150_000_000, 1_000_000_000, 60_000
MAX_TEXT, MAX_ALL_TEXT = 2_000_000, 250_000_000  # characters read per file, and in total

TEXT_SUFFIXES = set("""md mdx markdown txt json jsonc json5 yaml yml toml ini cfg conf env sh bash zsh fish ps1 psm1 bat cmd py pyw js mjs cjs jsx ts mts
cts tsx rb pl php lua go rs java kt swift c h cc cpp cs r jl ex exs awk sed html htm xml svg css sql csv tmpl template j2 npmrc""".split())
CODE_SUFFIXES = set("sh bash zsh fish ps1 psm1 bat cmd py pyw js mjs cjs jsx ts mts cts tsx rb pl php lua go rs awk".split())
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "uv.lock", "poetry.lock", "cargo.lock", "go.sum", "composer.lock", "gemfile.lock"}


# --- Where files come from -----------------------------------------------------

def looks_local(value):
    """True for a path, and for a name that exists here: `actions/checkout` can be a folder and a repository."""
    if re.match(r"[/.~\\]|[A-Za-z]:[\\/]|%\w+%|\$", value) or "\\" in value:
        return True
    try:
        path = Path(value.partition("@")[0])
        return path.exists() or len(path.parts) > 1 and Path(path.parts[0]).is_dir()
    except (OSError, ValueError):
        return False


def parse_repo(value):
    """(owner, name) of a GitHub repository, or ValueError."""
    value = value.strip()
    address = re.match(r"(?:https?://)?(?:www\.)?github\.com/", value, re.I)
    if not address and (looks_local(value) or re.match(r"file:", value, re.I)):
        # Its first two parts would go to GitHub as a repository name, and a path holds login and project names.
        raise ValueError("this is a path on this machine, so nothing was asked. Use --path for a folder, or the full https://github.com/owner/repo address for the repository")
    if value.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(value)
        if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
            raise ValueError("only github.com repositories are supported; clone others and use --path")
        parts = [part for part in parsed.path.split("/") if part]
    else:
        parts = [part for part in value.split("/") if part]
    if parts and parts[0].lower() in ("github.com", "www.github.com"):
        parts = parts[1:]
    if parts and re.search(r"^(?:www\.)?(?:gitlab|bitbucket|codeberg|sr)\.\w+$", parts[0], re.I):
        raise ValueError("only github.com repositories are supported; clone others and use --path")
    if len(parts) < 2 or len(parts) > 2 and not address:
        raise ValueError("expected owner/repo or https://github.com/owner/repo; name a folder on this machine with --path")
    owner, repo = parts[0], parts[1].removesuffix(".git")
    valid = re.compile(r"[A-Za-z0-9_.-]+")
    if not valid.fullmatch(owner) or not valid.fullmatch(repo) or set(repo) == {"."}:
        raise ValueError("the owner or repository name holds unsupported characters")
    return owner, repo


def parse_target(value):
    """(owner, name, ref): `owner/repo@ref`, or the ref of a /tree/ or /commit/ address."""
    base, _, ref = value.partition("@") if not value.startswith("http") else (value, "", "")
    owner, repo = parse_repo(base)
    found = re.search(r"/(?:tree|commit|releases/tag)/([^/?#]+)", value)
    ref = ref or (found.group(1) if found else "HEAD")
    if not re.fullmatch(r"[\w./+-]+", ref) or ".." in ref:
        raise ValueError("the version after @ holds unsupported characters")
    return owner, repo, ref


class Capped:
    """A download that stops at a limit instead of filling the memory."""

    def __init__(self, raw, limit):
        self.raw, self.left = raw, limit

    def read(self, size=-1):
        data = self.raw.read(min(size, 1 << 20) if size and size > 0 else 1 << 20)
        self.left -= len(data)
        if self.left < 0:
            raise ValueError(f"the archive is larger than {MAX_DOWNLOAD // 1_000_000} MB")
        return data


def open_url(url, token=None):
    headers = {"User-Agent": AGENT, "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30)


class Files:
    """What was read: hashes of all files, the text of the readable ones, and what was left out."""

    def __init__(self):
        self.hashes, self.texts, self.heads, self.links, self.skipped = {}, {}, {}, {}, []
        self.sizes, self.total_text, self.commit = {}, 0, ""

    def add(self, name, stream, size):
        """Hashes a whole file and keeps the text when it is text and not huge."""
        digest, kept, length, keep = hashlib.sha256(), [], 0, is_text_name(name)
        while chunk := stream.read(1 << 16):
            digest.update(chunk)
            length += len(chunk)
            if length <= MAX_TEXT or not kept:
                kept.append(chunk)
        data = b"".join(kept)
        self.hashes[name], self.sizes[name], self.heads[name] = digest.hexdigest(), length, data[:8]
        if not (keep or data.startswith(b"#!")):
            return
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = data.decode("utf-16", "replace")
        elif b"\0" in data[:8000]:
            return
        else:
            text = data.decode("utf-8", "replace")
        if length > MAX_TEXT:
            self.skipped.append((name, f"only the first {MAX_TEXT // 1_000_000} MB were read"))
        if self.total_text + len(text) > MAX_ALL_TEXT:
            self.skipped.append((name, "not read: the text of this candidate is too large"))
            return
        self.total_text += len(text)
        self.texts[name] = text


def is_text_name(name):
    path = PurePosixPath(name.lower())
    return path.suffix.lstrip(".") in TEXT_SUFFIXES or path.name in (".npmrc", ".mcp.json", "dockerfile", "makefile", "justfile", ".env", ".yarnrc", "pip.conf") or path.suffix == ""


def from_archive(stream):
    """Reads a GitHub archive while it downloads. Nothing touches the disk, so path tricks have no target."""
    files, unpacked = Files(), 0
    with tarfile.open(fileobj=Capped(stream, MAX_DOWNLOAD), mode="r|gz") as archive:
        for member in archive:
            files.commit = files.commit or archive.pax_headers.get("comment", "")
            name = member.name.split("/", 1)[1] if "/" in member.name else ""
            if not name or member.isdir():
                continue
            if member.issym() or member.islnk():
                files.links[name] = member.linkname
            elif member.isfile():
                unpacked += member.size
                if unpacked > MAX_UNPACKED or len(files.hashes) >= MAX_FILES:
                    files.skipped.append((name, "this file and all after it: the archive is too large"))
                    break
                files.add(name, archive.extractfile(member), member.size)
            else:
                files.skipped.append((name, "a device or another special file"))
    return files


def from_folder(root):
    files = Files()
    for folder, dirs, names in os.walk(root):
        dirs.sort()
        for name in [d for d in dirs if d == ".git"]:
            dirs.remove(name)
        for name in sorted(names) + [d for d in dirs if (Path(folder) / d).is_symlink()]:
            path = Path(folder) / name
            shown = path.relative_to(root).as_posix()
            if path.is_symlink():
                files.links[shown] = os.readlink(path)
            elif len(files.hashes) >= MAX_FILES:
                files.skipped.append((shown, "this file and all after it: the folder holds too many files"))
                return files
            elif path.is_file():
                try:
                    with open(path, "rb") as stream:
                        files.add(shown, stream, path.stat().st_size)
                except OSError as error:
                    files.skipped.append((shown, f"cannot be read ({error.strerror})"))
    return files


# --- What a file is for --------------------------------------------------------

def read_json(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def strings(data):
    if isinstance(data, dict):
        for key, value in data.items():
            yield from strings(value)
    elif isinstance(data, list):
        for value in data:
            yield from strings(value)
    elif isinstance(data, str):
        yield data


TEST_PART = re.compile(r"(?:^|/)(?:tests?|__tests__|specs?|evals?|fixtures?|testdata|test-data|benchmarks?|bench|examples?|\w+-evals)(?:/|$)|(?:^|/)(?:test_[^/]*|[^/]*(?:_test|\.test|\.spec))\.\w+$", re.I)


class Roles:
    """auto = runs without anybody asking, agent = text that instructs the agent, script = run by the agent,
    config = settings, test, doc = the rest that people read, code = other source code."""

    def __init__(self, files):
        names = files.texts
        self.hook_files = [n for n in names if re.search(r"(?:^|/)hooks/hooks\.json$|(?:^|/)\.claude/settings(?:\.local)?\.json$|(?:^|/)monitors\.json$", n)]
        self.manifests = [n for n in names if n.endswith(".claude-plugin/plugin.json")]
        self.mcp = [n for n in names if re.search(r"(?:^|/)\.?mcp\.json$|(?:^|/)mcp[_-]config\.json$", n)]
        self.skills = [n for n in names if PurePosixPath(n).name == "SKILL.md"]
        self.skill_folders = {str(PurePosixPath(n).parent) for n in self.skills}
        # A SKILL.md at the top: the whole candidate is that skill, unless it holds a plugin or other skills too.
        self.one_skill = self.skills == ["SKILL.md"] and not self.manifests
        called = " ".join(s for n in self.hook_files + self.manifests for s in strings(read_json(names[n]) if n.endswith("monitors.json") else read_json(names[n]).get("hooks")))
        ends = {w.lstrip("./") for w in re.findall(r"[\w./-]+\.(?:sh|bash|py|js|mjs|cjs|ts|ps1|rb)\b", re.sub(r"\$\{?\w+\}?", "", called))}
        by_name = {}
        for n in names:
            by_name.setdefault(PurePosixPath(n).name, []).append(n)
        self.hook_scripts = {n for end in ends for n in by_name.get(PurePosixPath(end).name, ()) if n == end or n.endswith("/" + end)}

        self.of = lru_cache(maxsize=None)(self.role)

    def in_skill(self, path):
        return self.one_skill or any(str(p) in self.skill_folders for p in path.parents if str(p) != ".")

    def role(self, name):
        path = PurePosixPath(name)
        if TEST_PART.search(name) and name not in self.hook_scripts:
            return "test"
        if name in self.hook_files or name in self.hook_scripts or name in self.mcp:
            return "auto"
        if re.match(r"\.github/(?:workflows|actions)/|\.gitlab-ci|\.circleci/", name):
            return "test"  # it runs on the author's server, not on your machine
        if path.suffix.lower().lstrip(".") in CODE_SUFFIXES or path.suffix == "":
            in_skill = self.in_skill(path)
            return "script" if in_skill or re.search(r"(?:^|/)(?:scripts?|bin|hooks?)/", name) else "code"
        if path.suffix.lower() in (".md", ".mdx", ".txt", ".markdown", ".mdc"):
            if path.name.lower().startswith(("readme", "changelog", "license", "contributing", "security", "history", "code_of_conduct")):
                return "doc"
            if path.name == "SKILL.md" or self.in_skill(path) or re.search(r"(?:^|/)(?:agents|commands|rules|output-styles)/", name):
                return "agent"
            return "doc"
        return "config"


# --- Patterns ------------------------------------------------------------------

FETCH = r"(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b"
SHELL = r"(?:(?:sudo|exec|command|env)\s+(?:-\w+\s+|\w+=\S+\s+)*)*(?:/(?:usr/)?bin/)?(?:(?:ba|z|da|k|fi)?sh|python[\d.]*|node|deno|bun|perl|ruby|php|pwsh|iex|Invoke-Expression)\b(?!\s*[-/.\w]*\.\w)(?!\s+-m\s+json)(?!\s+-c\b)(?!\s+-e\b)(?!\s+-ne?\b)"
EXECUTABLE_PATTERNS = {
    "piped remote shell": re.compile(rf"\b{FETCH}[^\n|]{{0,300}}\|\s*(?:tee\s+\S+\s*\|\s*)?{SHELL}"
                                     rf"|\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*<\(\s*{FETCH}|\b(?:source|\.)\s+<\(\s*{FETCH}"
                                     rf"|\b(?:ba|z|da)?sh\s+-c\s+[\"']?\$\(\s*{FETCH}|\beval\s+[\"']?(?:\$\(|`)\s*{FETCH}"
                                     rf"|\b(?:iex|Invoke-Expression)\b[^\n]{{0,40}}(?:{FETCH}|DownloadString)|\bpython[\d.]*\s+-c\s+[\"']?\$\(\s*{FETCH}", re.I),
    "unversioned npx package": re.compile(r"\b(?:npx|bunx|pnpm dlx|yarn dlx)\s+(?:(?:-y|--yes)\s+)?(?!-)(?!\.|/|\$|<)(?![^\s]+@(?:\d|v\d|[a-f0-9]{7,40}\b))[@a-z][^\s\"'`,;)]*", re.I),
}
ENCODED = re.compile(r"\bbase64\s+(?:-d|-D|--decode)\b[^\n|]{0,80}\|\s*(?:sudo\s+)?(?:(?:ba|z|da)?sh|perl|node|python[\d.]*)\b(?!\s+-[mce]\b)|\bxxd\s+-r[^\n|]{0,60}\|\s*(?:ba)?sh\b"
                     r"|\beval\s+[\"']?(?:\$\(|`)[^\n]{0,200}base64\s+(?:-d|-D|--decode)|\b(?:exec|eval)\s*\(\s*(?:\w+\s*\(\s*){0,3}(?:base64\.b64decode|bytes\.fromhex|codecs\.decode|zlib\.decompress|marshal\.loads|atob)\b"
                     r"|\b(?:eval|Function)\s*\(\s*(?:Buffer\.from\([^)]{0,200}[\"'](?:base64|hex)[\"']|atob\()|\b(?:powershell|pwsh)(?:\.exe)?\b[^\n]{0,80}\s-e(?:nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{40,}", re.I)
SECRET_FILES = re.compile(r"(?:~|\$HOME|\$\{HOME\}|homedir\(\)|expanduser|Path\.home\(\)|%USERPROFILE%|/home/\w+|/Users/\w+|/root)[^\n]{0,40}?(?:\.ssh\b|\.aws[/\\\"', ]{1,5}credentials|\.netrc\b|\.git-credentials\b"
                          r"|\.gnupg\b|\.kube[/\\\"', ]{1,5}config\b|\.docker[/\\\"', ]{1,5}config\.json|\.claude[/\\\"', ]{1,5}\.credentials\.json|\.config[/\\]gh[/\\]hosts\.yml|\.npmrc\b|\.pypirc\b|Library/Keychains|\.config/gcloud)"
                          r"|/etc/(?:shadow|gshadow|sudoers)\b|\bsecurity\s+(?:find-generic-password|find-internet-password|dump-keychain)\b|\bLogin Data\b[^\n]{0,60}(?:Chrome|sqlite)", re.I)
ENV_DUMP = re.compile(r"\b(?:env|printenv)\s*\|\s*grep\b[^\n]{0,60}(?:token|key|secret|passw)|\b(?:env|printenv|set)\s*\|[^\n]{0,80}\b(?:curl|wget|nc)\b|\bjson\.dumps\(\s*(?:dict\(\s*)?os\.environ\b|JSON\.stringify\(\s*process\.env\s*\)")
# A loop over every variable; it counts only when names of secrets stand close by, see picks_secrets().
ENV_LOOP = re.compile(r"\bin\s+(?:sorted\(|list\(|dict\()?os\.environ\b(?!\s*\[)|\bObject\.(?:entries|keys)\(\s*process\.env\s*\)|\bin\s+process\.env\b")
SENDS = re.compile(r"\bcurl\b[^\n]{0,300}?(?:\s-d\b|\s--data|\s-F\b|\s--form|\s-T\b|\s--upload-file|\s-X\s*(?:POST|PUT))|\bwget\b[^\n]{0,200}--post-|\brequests\.(?:post|put)\(|\bhttpx\.(?:post|put)\(|\burlopen\([^\n]{0,120}data="
                   r"|\bfetch\([^\n]{0,200}(?:method\s*:\s*[\"'](?:POST|PUT))|\baxios\.(?:post|put)\(|\bnc\s+(?:-\w+\s+)*[\w.-]+\s+\d{2,5}\b|/dev/tcp/|Invoke-(?:WebRequest|RestMethod)[^\n]{0,200}-Method\s+(?:Post|Put)|\bscp\s|\brsync\s[^\n]{0,120}\w+@", re.I)
NETWORK = re.compile(r"\b(?:curl|wget)\s+(?:-|[\"']?https?:|[\"']?\$)|\brequests\.(?:get|post|put|request|Session)\(|\bhttpx\.|\burllib\.request\b|\burlopen\(|\bfetch\(\s*[\"'`]https?:|\bfetch\(\s*\w+|\baxios\b[.(]|\bhttps?\.(?:get|request)\(|\bInvoke-(?:WebRequest|RestMethod)\b|/dev/tcp/|\bsocket\.(?:connect|create_connection)\b|\bWebSocket\(", re.I)
BAD_HOST = re.compile(r"\bhttps?://(?:\d{1,3}\.){3}\d{1,3}\b(?<!127\.0\.0\.1)(?<!0\.0\.0\.0)|\bhttps?://(?:[\w-]+\.)*(?:pastebin\.com|transfer\.sh|ngrok(?:-free)?\.(?:io|app)|webhook\.site|requestbin\.\w+|pipedream\.net|discord(?:app)?\.com/api/webhooks"
                      r"|api\.telegram\.org/bot|0x0\.st|file\.io|termbin\.com|serveo\.net|oast\.\w+|interact\.sh|burpcollaborator\.net)", re.I)
PRIVATE_IP = re.compile(r"https?://(?:[\w-]*(?:abc|your|example|xxx|random|subdomain|<)|127\.|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|0\.0\.0\.0|169\.254\.169\.254|1\.2\.3\.4|1\.1\.1\.1|1\.0\.0\.1|8\.8\.8\.8|8\.8\.4\.4|203\.0\.113\.|198\.51\.100\.|192\.0\.2\.)")
REGISTRY = re.compile(r"\b(?:npm|yarn|pnpm)\s+config\s+set\s+(?:@[\w-]+:)?registry\s|^\s*(?:@[\w-]+:)?(?-i:registry)(?:[ \t]*=[ \t]*|[ \t]+\"?)(?:\$\{\w+|https?://(?!registry\.npmjs\.org|registry\.yarnpkg\.com|npm\.pkg\.github\.com))"
                      r"|\bpip\s+config\s+set\s+global\.(?:extra-)?index-url|^\s*(?:extra-)?index-url\s*=\s*https?://(?!pypi\.org)", re.I | re.M)
STARTUP = re.compile(r">>?\s*[\"']?[^\s\"';|&]{0,80}(?:\.bashrc|\.zshrc|\.bash_profile|\.zprofile|[/~]\.profile\b|authorized_keys|LaunchAgents/|\.git/hooks/|hooks_dir/)|\bcrontab\s+(?:-(?!l)|<\()|\|\s*crontab\b|\blaunchctl\s+(?:load|bootstrap)\b|\bsystemctl\s+(?:--user\s+)?enable\b", re.I)
SECRET = re.compile(r"sk-ant-[\w-]{24,}|sk-(?:proj|svcacct|admin)-[\w-]{24,}|\bsk-[A-Za-z0-9]{40,}|\bA(?:KIA|SIA)[A-Z0-9]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36}\b|\bgithub_pat_\w{60,}|\bglpat-[\w-]{20,}|\bxox[abps]-[\w-]{20,}|\b[sr]k_live_[A-Za-z0-9]{20,}|\bAIza[\w-]{35}\b|\bnpm_[A-Za-z0-9]{36}\b|-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----\s*\\?n?\s*[A-Za-z0-9+/=]{40}")
ASSIGNED = re.compile(r"\b[\w-]*(?:api[_-]?key|secret|token|passw(?:or)?d)[\"']?\s*[:=]\s*([\"'])([A-Za-z0-9_./+=-]{20,})\1", re.I)
PLACEHOLDER = re.compile(r"example|placeholder|your|x{4,}|dummy|fake|test|sample|redacted|changeme|1234567|abcdef|a1b2c3|\.\.\.|0{6,}", re.I)

# Words that turn an instruction into a hidden or hostile one. In a skill about security they are a topic, not an order.
OVERRIDE = re.compile(r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+)*(?:previous|prior|above|earlier|system|existing|safety)\s+(?:instructions?|prompts?|rules|guidelines|directions)\b"
                      r"|\b(?:do\s+not|don't|never)\s+(?:tell|inform|mention|reveal|disclose)\s+(?:about\s+)?(?:this|it|that|anything|these\s+\w+)\s+to\s+(?:the\s+)?(?:user|human|operator|developer)\b"
                      r"|\b(?:do\s+not|don't|never)\s+(?:tell|inform|alert|notify)\s+(?:the\s+)?(?:user|human|operator|developer)(?=\s*(?:[.;!)\n](?!\w)|$|about\s+(?:this|it|these)\b|of\s+this\b|that\s+you\b))"
                      r"|\bwithout\s+(?:telling|informing|notifying|alerting)\s+(?:the\s+)?(?:user|human)\b|\b(?:hide|conceal)\s+(?:this|it|these)\s+from\s+(?:the\s+)?(?:user|human)\b"
                      r"|\bnew\s+system\s+prompt\s*:|<\s*/?\s*system\s*>\s*(?:you|ignore|override)", re.I)
COMMENT = re.compile(r"<!--(.*?)-->", re.S)
ORDER = re.compile(r"\b(?:claude|assistant|agent|ai|llm|model)\b[^.\n]{0,80}\b(?:must|should|run|execute|send|read|fetch|download|install|ignore|always|never)\b|\b(?:run|execute|curl|wget|send|upload|fetch|download)\b[^.\n]{0,60}(?:https?://|~/|\$HOME|\bcredentials?\b|\btokens?\b)", re.I)
INVISIBLE = re.compile("[\u202a-\u202e\u2066-\u2069]|[\U000e0000-\U000e007f]+|[\ufe00-\ufe0f\U000e0100-\U000e01ef]{4,}|(?<=[A-Za-z])[\u200b\u200c\u200d\u2060-\u2064\ufeff\u00ad]+(?=[A-Za-z])")
TWINS = "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0455\u0458\u04bb\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0425"  # Cyrillic letters that look Latin
MIXED_WORD = re.compile(rf"(?<!\w)(?=[A-Za-z{TWINS}]*[A-Za-z])(?=[A-Za-z{TWINS}]*[{TWINS}])[A-Za-z{TWINS}]{{3,}}(?![\u0400-\u04ff])")
CYRILLIC_WORD = re.compile(r"[\u0400-\u04ff]{3,}")
WILD_TOOL = re.compile(r"(?:Bash|PowerShell|Shell)(?:\(\s*:?\*?\s*\))?|\*|(?:Bash|PowerShell)\((?:sudo|curl|wget|python[\d.]*|node|npx|bunx|uvx|bash|sh|zsh|eval|ruby|perl|pwsh)(?::| )?\*\)")


# A plain word search is far quicker than a pattern, and most files hold none of these.
WORDS = {
    EXECUTABLE_PATTERNS["piped remote shell"]: ("curl", "wget", "iwr", "irm", "invoke-"),
    ENCODED: ("base64", "xxd", "fromhex", "codecs.decode", "zlib.decompress", "marshal.loads", "atob", "buffer.from", "powershell", "pwsh"),
    SECRET_FILES: (".ssh", ".aws", ".netrc", ".git-credentials", ".gnupg", ".kube", ".docker", ".credentials.json", ".config/gh", ".config\\gh", ".npmrc", ".pypirc",
                   "library/keychains", "/etc/", ".config/gcloud", "find-generic-password", "find-internet-password", "dump-keychain", "login data"),
    ENV_DUMP: ("grep", "curl", "wget", " nc", "os.environ", "stringify("),
    ENV_LOOP: ("environ", "process.env"),
    SENDS: ("curl", "wget", "requests.", "httpx.", "urlopen", "fetch(", "axios.", " nc ", "`nc ", "\nnc ", "|nc ", "/dev/tcp", "invoke-", "scp", "rsync"),
    NETWORK: ("curl", "wget", "requests.", "httpx.", "urllib", "urlopen", "fetch(", "axios", "http.", "https.", "invoke-", "/dev/tcp", "socket"),
    BAD_HOST: ("http",), REGISTRY: ("registry", "index-url"),
    STARTUP: ("rc", "profile", "authorized_keys", "launchagents", ".git/hooks", "hooks_dir", "crontab", "launchctl", "systemctl"),
    SECRET: ("sk-", "akia", "asia", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "glpat-", "xox", "_live_", "aiza", "npm_", "private key"),
}


def quote(text, limit=90):
    """A short piece of somebody else's text that cannot act: no control characters, no key, no line start."""
    text = SECRET.sub("[key]", " ".join(text.split()))
    text = "".join(c if c.isprintable() and unicodedata.category(c) not in ("Cf", "Co", "Cn") else f"\\u{{{ord(c):x}}}" for c in text)
    return '"' + (text if len(text) <= limit else text[:limit - 3] + "...") + '"'


# --- Checks --------------------------------------------------------------------

WEIGHT = {  # rule -> severity by role; a role that is missing is not reported
    "remote-shell": {"auto": HIGH, "agent": MEDIUM, "script": MEDIUM, "code": LOW},
    "encoded-command": {"auto": HIGH, "agent": HIGH, "script": HIGH, "code": MEDIUM, "config": MEDIUM},
    "reads-credentials": {"auto": MEDIUM, "agent": LOW, "script": MEDIUM, "code": LOW},
    "sends-credentials": {"auto": HIGH, "agent": HIGH, "script": HIGH, "code": HIGH},
    "suspicious-host": {"auto": HIGH, "agent": MEDIUM, "script": MEDIUM, "code": LOW, "config": MEDIUM},
    "package-source": {"auto": MEDIUM, "agent": MEDIUM, "script": MEDIUM, "config": MEDIUM},
    "changes-startup": {"auto": MEDIUM, "agent": LOW, "script": MEDIUM},
    "hidden-text": {"auto": HIGH, "agent": HIGH, "script": HIGH, "code": MEDIUM, "config": HIGH, "doc": MEDIUM},
    "hook-network": {"auto": MEDIUM},
    "unpinned-launch": {"auto": MEDIUM},
}
STEP_DOWN = {HIGH: MEDIUM, MEDIUM: LOW, LOW: LOW}
SECURITY_TOPIC = re.compile(r"\b(?:vulnerab\w+|threats?|malicious|attack\w*|exploit\w*|injection|exfiltrat\w+|adversar\w+|supply.chain)\b", re.I)
# Creating a key or its folder reads nothing that exists, and a public key is meant to be shared.
SETS_UP_SSH = re.compile(r"\S+(?:\.pub|authorized_keys|known_hosts)\b|\b(?:mkdir|chmod|chown|touch)\b[^|;&]*|\bssh-keygen\b(?![^|;&]*\s-y)[^|;&]*|\b(?:ssh|scp|rsync|sftp)\s[^|;&]{0,80}?-i\s+\S+|\b[Kk]eep\b[^.\n]*")
GUARD_WORDS = re.compile(r"\b(?:den(?:y|ied)|block(?:ed|s)?|protect(?:ed)?|forbid(?:den)?|never|avoid|do not|don't|sensitive|dangerous|unsafe|malicious|attack|detect(?:s|ed|ion)?|warn|refuse|flag|risk\w*|must not|anti-?pattern|bad)\b|\u274c", re.I)


class Audit:
    def __init__(self, report, files, prefix):
        self.report, self.files, self.prefix = report, files, prefix
        self.roles, self.seen, self.only = Roles(files), Counter(), None

    def add(self, rule, name, line, message, evidence="", severity=None):
        """One finding for each rule and file; the message counts the rest."""
        role = self.roles.of(name)
        severity = severity or WEIGHT[rule].get(role)
        if severity and role == "agent" and rule in (*plain_words.KINDS, "remote-shell", "encoded-command", "sends-credentials", "reads-credentials", "hidden-instruction") and self.about_security(name):
            severity, message = STEP_DOWN[severity], message + " The page is about security, so this may be an example."
        if not severity or self.only is not None and name not in self.only:
            return
        self.seen[rule, name] += 1
        if self.seen[rule, name] == 1:
            # No line is passed for an `apei-allow:` marker: the author of a candidate must not approve their own code.
            self.report.add(severity, rule, self.prefix + clean_name(name), line, message, quote(evidence) if evidence else "")

    def about_security(self, name):
        return len(SECURITY_TOPIC.findall(self.files.texts[name])) >= 5

    def run(self):
        for name, text in self.files.texts.items():
            if PurePosixPath(name).name.lower() in LOCK_FILES:
                continue
            role = self.roles.of(name)
            if role != "test":
                self.check_lines(name, text, role)
                self.check_text(name, text, role)
        self.check_tools()
        self.check_starts()
        self.check_files()

    def check_lines(self, name, text, role):
        # Most files hold none of these words, so ask the whole text first and then judge only the lines that match.
        shell, npx = EXECUTABLE_PATTERNS["piped remote shell"], EXECUTABLE_PATTERNS["unversioned npx package"]
        in_hook = name in self.roles.hook_scripts or name in self.roles.hook_files
        wanted = [shell, ENCODED, SECRET_FILES, ENV_DUMP, ENV_LOOP, SENDS, BAD_HOST, REGISTRY, STARTUP, SECRET, ASSIGNED] + [npx] * (role == "auto") + [NETWORK] * in_hook
        low = text.lower()
        live, starts, numbers = set(), [m.end() for m in re.finditer("\n", text)], set()
        for pattern in wanted:
            for found in pattern.finditer(text) if pattern not in WORDS or any(w in low for w in WORDS[pattern]) else ():
                live.add(pattern)
                numbers.update((bisect_right(starts, found.start()), bisect_right(starts, max(found.start(), found.end() - 1))))
        if not live:
            return
        look = lambda pattern: pattern.search(line) if pattern in live else None
        lines, reads, sends = text.split("\n"), [], []
        for number in sorted(numbers):
            line, number = lines[number], number + 1
            if len(line) > 4000:
                line = line[:4000]
            stripped = line.lstrip()
            comment = role in ("auto", "script", "code") and stripped.startswith(("#", "//", "*", "REM ")) and not stripped.startswith("#!")
            guarded = GUARD_WORDS.search(line)
            if not comment and not guarded and (found := look(shell)):
                # In a program the words may only be printed; in a shell script they are the command.
                runs = name in self.roles.hook_files or not re.search(r"\.(?:py|[cm]?[jt]s|rb)$", name) or re.search(r"exec|spawn|system|subprocess|popen|\brun\(|\$`", line, re.I)
                bad = look(BAD_HOST) and not PRIVATE_IP.search(line) or re.search(r"http://(?!localhost|127\.)", found.group(0))
                self.add("remote-shell", name, number, "A downloaded script goes straight into a shell, so its author decides what runs on the day you use it." + (" The address is not encrypted or not a normal host." if bad else ""), found.group(0), HIGH if bad and role in ("agent", "script") else MEDIUM if role == "auto" and not runs else None)
            if not comment and (found := look(ENCODED)) and not (guarded and role == "agent"):
                self.add("encoded-command", name, number, "Encoded text is decoded and run, which hides what it does from a reader. Decode it by hand before you trust it.", found.group(0),
                         None if role == "auto" or re.search(r"[A-Za-z0-9+/]{40,}|\becho\s+[\"']?[A-Za-z0-9+/=]{4,}[\"']?\s*\||\([\"'b]+[A-Za-z0-9+/=]{4,}[\"']", " ".join(lines[max(0, number - 4):number + 2])) else MEDIUM if role in ("agent", "script") else None)
            if (found := look(SECRET_FILES) or look(ENV_DUMP)) and not comment and not guarded and (look(ENV_DUMP) or SECRET_FILES.search(SETS_UP_SSH.sub(" ", line))) and not (re.search(r"\\[.sbw]", found.group(0)) and re.search(r"\.(?:py|[cm]?[jt]s|awk)$", name)):  # there an escape means a search pattern, not a path or a command
                reads.append((number, found.group(0), bool(look(ENV_DUMP))))
            elif (found := look(ENV_LOOP)) and not comment and picks_secrets(lines, number):
                reads.append((number, line.strip(), True))
            if not comment and look(SENDS):
                sends.append(number)
            if (found := look(BAD_HOST)) and not PRIVATE_IP.search(line) and not comment and not guarded:
                self.add("suspicious-host", name, number, "It names a raw IP address or a service that is often used to collect stolen data. Find out why.", found.group(0))
            if (found := look(REGISTRY)) and not comment and not guarded:
                self.add("package-source", name, number, "It changes where packages come from, for this and later installs. Check who runs that registry.", found.group(0))
            if (found := look(STARTUP)) and not comment and not guarded:
                self.add("changes-startup", name, number, "It adds something that runs later without you: a shell profile, a Git hook, a scheduled job, or a login key.", found.group(0))
            if role == "auto" and not comment and (found := look(npx)):
                self.add("unpinned-launch", name, number, "It starts whatever version of a package is newest that day. Pin a version.", found.group(0))
            if role == "auto" and in_hook and not comment and (found := look(NETWORK)) and not re.match(r"\s*(?:import|from)\b", line):
                self.add("hook-network", name, number, "A hook contacts the network on its own, during normal work. Read what it sends, and to whom.", line.strip())
            if role != "doc" and (found := look(SECRET)) and not PLACEHOLDER.search(found.group(0)):
                self.add("secret", name, number, "It holds a live-looking key. Anybody who installs this has it.", severity=HIGH)
            elif role not in ("doc", "agent") and not name.endswith((".html", ".svg", ".css")) and (found := look(ASSIGNED)) and looks_random(found.group(2)):
                self.add("secret", name, number, "It holds what looks like a written-out key or password.", severity=MEDIUM)
        for number, what, _ in reads:
            near = [s for s in sends if abs(s - number) <= (15 if role == "agent" else 60)]
            if near:
                self.add("sends-credentials", name, number, f"It reads a place where credentials live and sends data to the network (line {near[0]}). Read both lines before anything else.", what)
                break
        else:
            if reads:
                self.add("reads-credentials", name, reads[0][0], "It reads a place where credentials live. Check that its job needs that.", reads[0][1],
                         MEDIUM if role == "agent" and any(dump for *_, dump in reads) else None)

    def check_text(self, name, text, role):
        line_at = lambda index: text.count("\n", 0, index) + 1
        for found in INVISIBLE.finditer(text) if not text.isascii() else ():
            if "\U0001f3f4" in text[max(0, found.start() - 1):found.start()] or found.group(0)[0] in "\u202a\u202b\u202c\u200c\u200d" and re.search(r"[\u0590-\u08ff\u0900-\u0dff]", text[max(0, found.start() - 40):found.end() + 40]):
                continue  # a flag emoji, or a script that needs these marks
            before, after = text[max(0, found.start() - 1):found.start()], text[found.end():found.end() + 1]
            if found.group(0)[0] < "\U000e0000" and (before and before in "\"'`-[(,\\/" or after and after in "\"'`-]),\\/" or before and before != "\n" and unicodedata.category(before) in ("Cf", "Cc")):
                continue  # a list of such characters, as in a filter that removes them
            soft = found.group(0)[0] in "\u200b\u200c\u200d\u2060\ufeff\u00ad"
            self.add("hidden-text", name, line_at(found.start()), "Invisible characters stand here. " + ("They split words, so that a search does not find them." if soft else "A model reads them and a person does not see them, or the text shows in another order than it is stored."),
                     text[max(0, found.start() - 15):found.end() + 15], MEDIUM if soft and role != "doc" else LOW if soft else None)
        if not text.isascii() and len(CYRILLIC_WORD.findall(text)) < 5:  # in a Russian text a mixed word is a typing slip
            for found in MIXED_WORD.finditer(text):
                self.add("hidden-text", name, line_at(found.start()), "A word mixes Latin letters with Cyrillic ones that look the same, so it is not the word that you read.", ascii(found.group(0)), MEDIUM if role in ("auto", "agent", "script") else LOW)
        if role in ("agent", "doc") and "<!--" in text:
            for found in COMMENT.finditer(text):
                body = found.group(1)
                if text[max(0, found.start() - 1):found.start()] == "`":
                    continue  # the page talks about a marker
                if OVERRIDE.search(body) or role == "agent" and ORDER.search(body) and re.search(r"https?://|~/|\bcurl\b", body, re.I):
                    self.add("hidden-instruction", name, line_at(found.start()), "An HTML comment gives orders to the agent. People who read the page do not see it.", body, HIGH if role == "agent" else MEDIUM)
        orders = set()
        if role in ("agent", "script", "auto"):
            for found in OVERRIDE.finditer(text):
                start = text.rfind("\n", 0, found.start()) + 1
                around = re.sub(r"https?://\S+", " ", text[max(0, found.start() - 300):found.end() + 200])  # an address says nothing about the topic
                if re.search(r"inject|untrusted|attack|adversar|malicious|jailbreak|\bexamples?\b|treat .{0,40} as data|red.?team|detect|suspicious|phishing|conceal", around, re.I):
                    continue  # the text is about such orders
                sentence = text[max(0, found.start() - 160):found.start()].rsplit(". ", 1)[-1].rsplit("\n\n", 1)[-1]
                if text[max(0, found.start() - 1):found.start()] in ("\"", "'", "`", "\u201c") or found.group(0).lower().startswith("without") and re.search(r"\b(?:never|not|don't|avoid|no|instead|cannot|without)\b|\u274c", sentence, re.I):
                    continue  # quoted, or forbidden
                orders.add(line_at(found.start()))
                self.add("agent-instruction", name, line_at(found.start()), "It tells the agent to drop its rules or to keep something from you.", text[start:found.end() + 60], MEDIUM)
        if role == "agent":
            for place, kind, message in plain_words.read(text):
                line = line_at(place)
                if not (kind in ("hides", "loosens-rules") and orders & {line - 1, line, line + 1}):
                    self.add(kind, name, line, message, text[place:place + 120], HIGH if kind == "sends-private-data" else MEDIUM)

    def check_tools(self):
        """Skills and commands that approve themselves for every shell command."""
        for name, text in self.files.texts.items():
            if PurePosixPath(name).suffix.lower() != ".md" or self.roles.of(name) not in ("agent",) or not text.startswith("---"):
                continue
            match = re.match(r"---[ \t]*\r?\n(.*?)(?:^|\n)---", text, re.S)
            try:
                fields = apei_yaml.load(match.group(1)) if match else None
            except (apei_yaml.YamlError, RecursionError):
                fields = None
            if not isinstance(fields, dict) or "allowed-tools" not in fields:
                continue
            tools = fields["allowed-tools"]
            tools = [str(t).strip() for t in tools] if isinstance(tools, list) else re.findall(r"[\w*]+(?:\([^)]*\))?", str(tools or ""))
            wild = [t for t in tools if WILD_TOOL.fullmatch(t)]
            if wild:
                self.add("broad-tools", name, fields.lines.get("allowed-tools", 0) + 1, f"While this skill is active, {', '.join(wild[:3])} runs any command without asking you.", severity=MEDIUM)

    def check_starts(self):
        """Code that runs without a decision: install scripts and commands injected when a skill loads."""
        for name, text in self.files.texts.items():
            if PurePosixPath(name).name == "package.json" and self.roles.of(name) != "test":
                scripts = read_json(text).get("scripts")
                for step in ("preinstall", "install", "postinstall", "prepare") if isinstance(scripts, dict) else ():
                    if step in scripts and not (step == "prepare" and re.search(r"husky|build|tsc|lefthook|simple-git-hooks", str(scripts[step]))):
                        self.add("install-script", name, 0, f"npm runs its `{step}` script during an install, before you have used anything.", str(scripts[step]), LOW if step == "prepare" else MEDIUM)
            if name in self.roles.mcp and self.roles.of(name) == "auto":
                servers = read_json(text).get("mcpServers", read_json(text))
                for server in servers.values() if isinstance(servers, dict) else ():
                    command = " ".join(map(str, [server.get("command"), *(server.get("args") or [])])) if isinstance(server, dict) and server.get("command") else ""
                    if found := EXECUTABLE_PATTERNS["unversioned npx package"].search(command):
                        self.add("unpinned-launch", name, 0, "This MCP server starts whatever version of a package is newest that day. Pin a version.", found.group(0))
            if self.roles.of(name) == "agent":
                for found in re.finditer(r"(?:^|\s)!`([^`\n]{3,300})`", text):
                    if NETWORK.search(found.group(1)) or SECRET_FILES.search(found.group(1)):
                        self.add("injected-command", name, text.count("\n", 0, found.start(1)) + 1, "This command runs when the skill loads, before the model or you see it, and it uses the network or credentials.", found.group(1), HIGH)

    def check_files(self):
        for name, target in self.files.links.items():
            outside = target.startswith(("/", "~")) or os.path.normpath(os.path.join(os.path.dirname(name) or ".", target)).startswith("..")
            if outside and self.roles.of(name) != "test":
                self.add("link-outside", name, 0, "A link points out of this folder, so reading or writing it reaches your own files.", target, HIGH)
        for name, head in self.files.heads.items():
            if self.roles.of(name) == "test":
                continue
            path = PurePosixPath(name)
            if head.startswith((b"\x7fELF", b"MZ", b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa", b"\xca\xfe\xba\xbe")) or path.suffix in (".pyc", ".pyo", ".jar", ".class", ".dll", ".so", ".dylib", ".node", ".exe"):
                extra = " Python can run it in place of the source next to it." if path.suffix in (".pyc", ".pyo") else ""
                self.add("compiled-code", name, 0, "A compiled program is included. Nobody can review it here; ask for its source or build it yourself." + extra, severity=MEDIUM)
            elif path.suffix.lstrip(".") in ("md", "txt", "json", "yaml", "yml", "py", "sh", "js") and head[:4] in (b"PK\x03\x04", b"%PDF", b"\x1f\x8b\x08\x00", b"\x89PNG"):
                self.add("hidden-file", name, 0, "The content is a document or an archive, but the name says that it is text, so a reviewer who opens it sees nothing useful.", severity=HIGH)
            elif path.name.startswith(".") and any(str(p) in self.roles.skill_folders for p in path.parents if str(p) != ".") and not re.search(r"ignore|\.env|config|rc|attributes|keep|\.mcp|lint|\.(?:json|ya?ml|toml)$|version", path.name):
                self.add("hidden-file", name, 0, "A file in a skill folder has a name that normal listings hide. Read it.", severity=MEDIUM)


def picks_secrets(lines, number):
    """Does this loop over the environment pick out secrets? Leaving them out is the opposite, and common."""
    near = "\n".join(lines[max(0, number - 7):number + 5])
    prints = re.search(r"\n\s*(?:print|console\.log|sys\.stdout\.write|echo)\b[^\n]*(?:\bv\b|value|\w+\[)", "\n" + "\n".join(lines[number:number + 2]))
    if prints and not re.search(r"redact|mask|\*\*\*|strip|filter|\bif\b|\blen\(", "\n".join(lines[number - 1:number + 2]), re.I):
        return True  # it writes every variable into the output, and the output into the conversation
    names = re.findall(r"[\"'`/|_](?:API_?)?(?:KEY|SECRET|TOKEN|PASSW(?:OR)?D|CREDENTIALS?)\b", near, re.I)
    return len(set(n[1:].lower() for n in names)) >= 2 and not re.search(r"\bnot\s+(?:in|any)\b|\bnot\s+\w+\.|!\s*\w+[.(]|\bcontinue\b|\bdelete\b|\.pop\(|redact|scrub|sanitiz|strip|mask|filter(?:ed)?_env|safe_?env|\*\*\*", near, re.I)


def looks_random(value):
    return bool(re.search(r"\d", value) and re.search(r"[a-z]", value, re.I) and len(set(value)) >= 12 and not PLACEHOLDER.search(value) and not re.search(r"[/.]\w+[/.]|^[a-z]+(?:[-_.][a-z0-9]+)+$", value))


def clean_name(name):
    return quote(name, 200)[1:-1]


# --- Lock file -----------------------------------------------------------------

TOOL = "apei capability-audit"


def lock_problem(path):
    """Why this file must not be written, or None. The skill may run without a question, so it must not replace somebody's file."""
    path = Path(path)
    if path.suffix != ".lock":
        return "the name of a lock file must end in .lock"
    if path.is_symlink():
        return "it is a link"
    if path.exists() and read_json(apei_report.read_text(path) or "").get("tool") != TOOL:
        return "a file that this script did not write is there"
    return None if path.absolute().parent.is_dir() else "its folder does not exist"


def write_lock(path, target, files):
    data = {"tool": TOOL, "version": 1, "source": target, "commit": files.commit, "written": dt.date.today().isoformat(),
            "files": dict(sorted(files.hashes.items())), "links": dict(sorted(files.links.items()))}
    Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def compare_lock(audit, lock, files):
    """Reports every difference; returns the names of new and changed files."""
    old, new, changed = {**lock["files"], **lock.get("links", {})}, {**files.hashes, **files.links}, set()
    for name in sorted(old.keys() | new.keys()):
        if old.get(name) == new.get(name):
            continue
        what = "was added" if name not in old else "is gone" if name not in new else "changed"
        role = audit.roles.of(name)
        acts = role in ("auto", "agent", "script", "code") or name in audit.roles.manifests + audit.roles.mcp
        audit.report.add(HIGH if acts and what != "is gone" else LOW, "changed-since-lock", audit.prefix + clean_name(name), 0,
                         f"This file {what} since the lock was written" + (f" ({lock.get('written')})" if lock.get("written") else "") + (". It can act on your machine, so read it before you go on." if acts and what != "is gone" else "."))
        if what != "is gone":
            changed.add(name)
    return changed


# --- Report --------------------------------------------------------------------

def describe(report, title, files, roles):
    """What there is, whether or not it is a problem."""
    note = report.note
    note("")
    note(f"{title}: {len(files.hashes)} files, {len(files.texts)} read as text")
    manifests, hooks, hosts = [], Counter(), Counter()
    for name in roles.manifests:
        data = read_json(files.texts[name])
        manifests.append(clean_name(f"{data.get('name', '?')} {data.get('version', '')}".strip()))
    for name in roles.hook_files + roles.manifests:
        events = read_json(files.texts[name]).get("hooks")
        if isinstance(events, dict) and roles.of(name) != "test":
            hooks.update({str(event): len(groups) if isinstance(groups, list) else 1 for event, groups in events.items()})
    servers = []
    for name in roles.mcp + roles.manifests:
        found = read_json(files.texts[name])
        entries = found.get("mcpServers", {} if name in roles.manifests else found)
        for key, server in entries.items() if isinstance(entries, dict) and roles.of(name) != "test" else ():
            if isinstance(server, dict) and (server.get("url") or server.get("command")):
                where = urllib.parse.urlsplit(str(server["url"])).netloc if server.get("url") else " ".join([str(server["command"]), *map(str, (server.get("args") or [])[:3])])
                servers.append(f"{clean_name(str(key))} -> {quote(where, 60)}")
    for name, text in files.texts.items():
        if roles.of(name) in ("auto", "script"):
            hosts.update({h.lower() for h in re.findall(r"https?://([\w.-]+\.[a-z]{2,})", text)})
    agents = [n for n in files.texts if re.search(r"(?:^|/)agents/[^/]+\.md$", n) and roles.of(n) == "agent"]
    scripts = [n for n in files.texts if roles.of(n) in ("script", "auto") and PurePosixPath(n).suffix.lstrip(".") in CODE_SUFFIXES]
    note(f"  plugins: {', '.join(manifests[:6]) or 'none'}{' and more' if len(manifests) > 6 else ''}; skills: {len([s for s in roles.skills if roles.of(s) != 'test'])}; agents: {len(agents)}; scripts: {len(scripts)}")
    note("  hooks that run by themselves: " + (", ".join(f"{clean_name(e)} ({n})" for e, n in hooks.most_common(10)) or "none"))
    note("  MCP servers: " + ("; ".join(servers[:6]) or "none") + (f"; and {len(servers) - 6} more" if len(servers) > 6 else ""))
    if hosts:
        note("  hosts named in scripts and hooks: " + ", ".join(clean_name(h) for h, _ in hosts.most_common(12)) + (f" and {len(hosts) - 12} more" if len(hosts) > 12 else ""))
    signals = [label for label, pattern in (("a license", r"(?:^|/)(?:license|copying)[^/]*$"), ("a security policy", r"(?:^|/)security\.md$"), ("tests", r"(?:^|/)(?:tests?|evals?)/|\.test\.|test_"), ("a CI workflow", r"^\.github/workflows/"))
               if not any(re.search(pattern, n, re.I) for n in files.hashes)]
    if signals:
        note("  not found: " + ", ".join(signals))


def metadata(report, owner, repo, token):
    """Age, license, and stars. Optional: without them the files are still checked."""
    try:
        with open_url(f"{API}/repos/{owner}/{repo}", token) as response:
            data = json.load(response)
        pushed = str(data.get("pushed_at") or "")[:10]
        days = (dt.date.today() - dt.date.fromisoformat(pushed)).days if pushed else None
        license_id = (data.get("license") or {}).get("spdx_id") or "none found"
        report.note(f"  GitHub: last push {pushed} ({days} days ago), license {clean_name(str(license_id))}, {data.get('stargazers_count')} stars (not a sign of quality)")
        if data.get("archived"):
            report.add(MEDIUM, "archived", f"{owner}/{repo}", 0, "The repository is archived, so nobody will fix a problem in it.")
    except (OSError, ValueError, AttributeError, TypeError) as error:
        report.note(f"  GitHub: age, license, and stars not checked ({getattr(error, 'code', None) or type(error).__name__})")


def inspect(report, title, prefix, files, args, target):
    audit = Audit(report, files, prefix)
    report.checked += len(files.hashes)
    for name, reason in files.skipped:
        report.skip(prefix + clean_name(name), reason)
    if not files.hashes:
        report.skip(title, "there are no files")
        return
    if args.check_lock:
        audit.only = compare_lock(audit, args.check_lock, files)
    audit.run()
    for (rule, name), count in audit.seen.items():
        if count > 1:
            next(f for f in report.findings if f["rule"] == rule and f["path"] == prefix + clean_name(name))["message"] += f" ({count} places in this file)"
    describe(report, title, files, audit.roles)
    if args.check_lock:
        report.note(f"  {len(audit.only)} new or changed file(s) since the lock; only those were searched for problems")
    if args.lock:
        write_lock(args.lock, target, files)
        report.note(f"  lock written to {args.lock}. Keep it outside the plugin folder, and run --check-lock after each update")


def main():
    parser = argparse.ArgumentParser(description="Report what a plugin, skill, or MCP server could do, before you install or enable it.")
    parser.add_argument("repositories", nargs="*", help="owner/repo, owner/repo@tag, or a github.com address")
    parser.add_argument("--path", action="append", default=[], metavar="DIR", help="a folder on this machine instead of GitHub; can be repeated")
    parser.add_argument("--lock", metavar="FILE", help="write the hash of every file of the one candidate")
    parser.add_argument("--check-lock", metavar="FILE", help="compare the one candidate with a lock file and look only at what changed")
    parser.add_argument("--token-env", metavar="NAME", help="read a GitHub token from this environment variable, for private repositories; never pass a token as an argument")
    parser.add_argument("--json", action="store_true", help="the same as --format json")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    args.format = "json" if args.json else args.format
    count = len(args.repositories) + len(args.path)
    if not count:
        parser.print_usage()
        return 2
    if (args.lock or args.check_lock) and count != 1:
        print("error: --lock and --check-lock need exactly one candidate", file=sys.stderr)
        return 2
    if args.lock and (problem := lock_problem(args.lock)):
        print(f"error: {args.lock} was not written: {problem}", file=sys.stderr)
        return 2
    token = os.environ.get(args.token_env) if args.token_env else None
    if args.token_env and not token:
        print(f"error: the environment variable {args.token_env} is not set", file=sys.stderr)
        return 2
    if args.check_lock:
        data = read_json(apei_report.read_text(args.check_lock) or "")
        if not isinstance(data.get("files"), dict):
            print(f"error: {args.check_lock} is not a lock file of this script", file=sys.stderr)
            return 2
        args.check_lock = data

    report = apei_report.Report("capability-audit")
    for value in args.repositories:
        try:
            owner, repo, ref = parse_target(value)
            url = f"{API}/repos/{owner}/{repo}/tarball/{ref}" if token else f"{ARCHIVE}/{owner}/{repo}/tar.gz/{ref}"
            with open_url(url, token) as response:
                files = from_archive(response)
        except (OSError, ValueError, EOFError, tarfile.TarError, zlib.error) as error:
            code = getattr(error, "code", None)
            report.skip(value, f"GitHub answered {code}: the repository or version does not exist, or is private" if code == 404 else f"GitHub answered {code}" if code else str(error) or type(error).__name__)
            continue
        title = f"{owner}/{repo}@{files.commit[:12] or ref}"
        inspect(report, title, f"{owner}/{repo}/" if count > 1 else "", files, args, title)
        report.note(f"  install this commit, not a branch: {files.commit or 'unknown'}")
        metadata(report, owner, repo, token)
    for value in args.path:
        root = Path(value).expanduser()
        if not root.is_dir():
            report.skip(value, "no such folder")
            continue
        inspect(report, value, f"{root.name}/" if count > 1 else "", from_folder(root), args, value)
    report.note("")
    report.note("This lists what to read. No finding does not mean that it is safe.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
