"""What a repository really has: scripts, make targets, flags, environment variables, versions, and every word of its code.

Standard library only.
"""

import ast
import json
import re

import apei_report
import apei_yaml

DOC = re.compile(r"\.(md|mdx|markdown|rst|adoc|txt|html?|svg|ipynb|po|pot|csv)$", re.I)
SKIPPED = re.compile(r"(^|/)(node_modules|vendor|third_party|dist|\.git|\.yarn)/|\.min\.\w+$|(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|uv\.lock|Cargo\.lock|go\.sum|composer\.lock|Gemfile\.lock)$|\.(map|snap|lock|png|jpe?g|gif|woff2?|ico|pdf|zip|gz|wasm|bin|so|dylib|exe|jar|mp4|webp|ttf|eot)$", re.I)
TESTS = re.compile(r"(^|/)(tests?|__tests__|specs?|e2e|testdata|fixtures|examples?|benchmarks?|docs?)/|[._]test\.\w+$|(^|/)test_\w+\.py$|\.spec\.\w+$|(^|/)conftest\.py$", re.I)
EXAMPLE_ENV = re.compile(r"(^|/)(\.env[\w.-]*\.(example|sample|template|dist|defaults?)|\.env[-.](example|sample|template|dist)[\w.-]*|(example|sample|template)\.env|env\.(example|sample|template))$", re.I)
ENV_READS = [re.compile(p) for p in (
    r"os\.environ(?:\.get|\.setdefault|\.pop)?\s*[\[(]\s*[rf]?['\"](?P<name>[A-Za-z_]\w*)['\"]\s*(?P<default>,)?", r"\bos\.getenv\(\s*['\"](?P<name>[A-Za-z_]\w*)['\"]\s*(?P<default>,)?",
    r"\benviron(?:\.get)?\s*[\[(]\s*['\"](?P<name>[A-Za-z_]\w*)['\"]\s*(?P<default>,)?",
    r"\bprocess\.env\.(?P<name>[A-Za-z_]\w*)\s*(?P<default>\|\||\?\?|\?)?", r"\bprocess\.env\[\s*['\"](?P<name>[A-Za-z_]\w*)['\"]\s*\]\s*(?P<default>\|\||\?\?|\?)?",
    r"\bimport\.meta\.env\.(?P<name>[A-Za-z_]\w*)\s*(?P<default>\|\||\?\?|\?)?", r"\b(?:Deno\.env\.get|Bun\.env\.get)\(\s*['\"](?P<name>[A-Za-z_]\w*)['\"]\s*\)\s*(?P<default>\|\||\?\?)?",
    r"\bos\.(?:Getenv|LookupEnv)\(\s*\"(?P<name>[A-Za-z_]\w*)\"\s*\)(?P<default>\s{99})?", r"\benv(?:::var|::var_os|!)\(\s*\"(?P<name>[A-Za-z_]\w*)\"\s*\)(?P<default>\s*\.(?:ok|unwrap_or))?",
    r"\bENV(?:\.fetch)?[\[(]\s*['\"](?P<name>[A-Za-z_]\w*)['\"]\s*(?P<default>,|\]\s*\|\|)?", r"\bSystem\.getenv\(\s*\"(?P<name>[A-Za-z_]\w*)\"\s*\)(?P<default>\s*\?:)?",
    r"\bEnvironment\.GetEnvironmentVariable\(\s*\"(?P<name>[A-Za-z_]\w*)\"\s*\)\s*(?P<default>\?\?)?", r"\bgetenv\(\s*['\"](?P<name>[A-Za-z_]\w*)['\"]\s*\)\s*(?P<default>\?:|\?\?)?", r"\benv\(\s*['\"](?P<name>[A-Z][A-Z0-9_]+)['\"]\s*(?P<default>,)?")]
# Set by the system, a CI service, a host, or a library, so no project documents them.
KNOWN_ENV = re.compile(r"^(PATH|HOME|USER|USERNAME|USERPROFILE|SHELL|PWD|OLDPWD|TMP|TEMP|TMPDIR|LANG|LC_\w+|TERM|COLORTERM|TERM_PROGRAM\w*|EDITOR|VISUAL|PAGER|DISPLAY|HOSTNAME|TZ|CI|DEBUG|PORT|HOST|NODE_ENV|NODE_OPTIONS|NODE_PATH|NO_COLOR|FORCE_COLOR|"
                       r"(HTTPS?|NO|ALL)_PROXY|(https?|no|all)_proxy|APPDATA|LOCALAPPDATA|PROGRAMFILES|ProgramFiles|SYSTEMROOT|SystemRoot|WINDIR|COMSPEC|PYTHON\w+|VIRTUAL_ENV|CONDA_\w+|XDG_\w+|SSH_\w+|DBUS_\w+|WAYLAND_\w+|"
                       r"(GITHUB|RUNNER|ACTIONS|GITLAB|CI|CIRCLE|TRAVIS|BUILDKITE|JENKINS|TEAMCITY|APPVEYOR|BITBUCKET|DRONE|CODESPACE\w*|GITPOD|VERCEL|NETLIFY|RENDER|RAILWAY|FLY|HEROKU|DYNO|AWS|AZURE|GOOGLE|GCP|GCLOUD|KUBERNETES|NPM|npm|YARN|PNPM|BUN|DENO|JEST|VITEST|PLAYWRIGHT|"
                       r"CARGO|RUST|GO|JAVA|GRADLE|MAVEN|RAILS|RACK|BUNDLE|GEM|DOCKER|COMPOSE|BUILDPLATFORM|TARGET\w*|COREPACK|NEXT_RUNTIME|NEXT_PHASE|OTEL|CLAUDE|JPY|COLAB|KAGGLE|WSL|MSYS\w*|ANDROID|XCODE)(_\w+)?|DEV|PROD|MODE|SSR|BASE_URL|NEXT_RUNTIME|__\w+)$")


class Facts:
    def __init__(self, root, exclude=None):
        self.root = root
        self.files = apei_report.walk(root, exclude)
        listed = apei_report.git(root, "ls-files", "-z", "-t") or ""
        self.absent = {n[2:] for n in listed.split("\0") if n.startswith("S ")}  # a sparse checkout: tracked, but not on this disk
        self.known = set(self.files) | self.absent
        self.folders = {"/".join(f.split("/")[:i]) for f in self.known for i in range(1, f.count("/") + 1)}
        self._text, self._words, self._stems = {}, None, None

    def read(self, path):
        if path not in self._text:
            self._text[path] = apei_report.read_text(self.root / path, 2_000_000) if path in self.known and path not in self.absent else None
        return self._text[path]

    def named(self, pattern):
        return [f for f in self.files if re.search(pattern, f)]

    @property
    def words(self):
        """Every identifier-like word outside the documentation, and in example files under their own names."""
        if self._words is None:
            self._words, self.flags = set(), set()
            for path in self.files:
                if DOC.search(path) and not path.endswith("CMakeLists.txt") or SKIPPED.search(path) or EXAMPLE_ENV.search(path) or path == ".env":
                    continue
                text = apei_report.read_text(self.root / path, 1_500_000)
                if text:
                    self._words.update(re.findall(r"[A-Za-z_][\w-]*", text))
        return self._words

    @property
    def spellings(self):
        """The words without case and separators: maxRetries, max_retries, and MAX-RETRIES are one."""
        if self._stems is None:
            self._stems = {squash(part) for word in self.words for part in {word, *re.split(r"--|(?<=\w)-", word)}}
        return self._stems

    # commands

    def package_scripts(self):
        """{folder: set of script names} for each package.json."""
        found = {}
        for path in self.named(r"(^|/)package\.json$"):
            if "node_modules/" in path:
                continue
            try:
                data = json.loads(self.read(path) or "")
            except (ValueError, RecursionError):
                continue
            if isinstance(data, dict):
                scripts = data.get("scripts")
                found[path.rpartition("/")[0]] = set(scripts) if isinstance(scripts, dict) else set()
        return found

    def make_targets(self):
        """(names, patterns, certain): certain is False when targets are generated."""
        names, patterns, certain = set(), [], True
        for path in self.named(r"(^|/)(GNUm|M|m)akefile(\.\w+)?$|\.(mk|mak)$"):
            text = re.sub(r"\\\r?\n", " ", self.read(path) or "")
            if re.search(r"\$\((?:eval|foreach|call)|^[ \t]*-?include\s+[^\n]*(?:\$|https?:|/)", text, re.M):
                certain = False
            for match in re.finditer(r"^(?![\t#])([^\s:=#][^:=#\n]*?)\s*::?(?!=)", text, re.M):
                for name in match.group(1).split():
                    if "%" in name or "$" in name:
                        patterns.append(re.compile(re.sub(r"\\?\$\\?[({][^)}]*\\?[)}]|%", ".+", re.escape(name).replace(r"\%", "%")) + "$"))
                    else:
                        names.add(name)
            for match in re.finditer(r"^\.PHONY\s*:\s*(.*)$", text, re.M):
                names |= set(match.group(1).split())
        if self.named(r"(^|/)(CMakeLists\.txt|configure(\.ac|\.in)?|meson\.build|Makefile\.(am|in)|[\w-]+\.pro)$"):
            certain = False
        return names, patterns, certain

    def just_recipes(self):
        names, certain = set(), True
        for path in self.named(r"(^|/)\.?[Jj]ustfile$|\.just$"):
            text = self.read(path) or ""
            certain = certain and not re.search(r"^import|^mod\s", text, re.M)
            names |= set(re.findall(r"^@?([A-Za-z_][\w-]*)(?:\s+[^:=\n]*)?:(?!=)", text, re.M)) | set(re.findall(r"^alias\s+([\w-]+)", text, re.M))
        return names, certain

    def compose_services(self):
        names = set()
        for path in self.named(r"(^|/)(docker-)?compose[\w.-]*\.ya?ml$"):
            try:
                data = apei_yaml.load(self.read(path) or "")
            except apei_yaml.YamlError:
                return None
            if isinstance(data, dict):
                if data.get("include"):
                    return None
                if isinstance(data.get("services"), dict):
                    names |= {str(k) for k in data["services"]}
        return names

    # command line programs

    def programs(self):
        """Names that this repository installs as commands."""
        names = set()
        for path in self.named(r"(^|/)package\.json$"):
            if TESTS.search(path):
                continue
            try:
                data = json.loads(self.read(path) or "")
            except (ValueError, RecursionError):
                continue
            tool = data.get("bin") if isinstance(data, dict) else None
            names |= set(tool) if isinstance(tool, dict) else {str(data.get("name", "")).rpartition("/")[2]} if isinstance(tool, str) else set()
        for path in self.named(r"(^|/)(pyproject\.toml|setup\.cfg|setup\.py|Cargo\.toml)$"):
            if TESTS.search(path):
                continue
            text = self.read(path) or ""
            for section in re.findall(r"^\[(?:project\.scripts|tool\.poetry\.scripts)\]\s*\n((?:(?!\[)[^\n]*\n?)*)", text, re.M):
                names |= set(re.findall(r"^[\"']?([\w.-]+)[\"']?\s*=", section, re.M))
            names |= set(re.findall(r"^[ \t]*['\"]?([\w-]+)\s*=\s*[\w.]+:\w+", (re.search(r"console_scripts['\"]?\s*[=:]\s*(.*?)(?:\]|\n\n|\n\[)", text, re.S) or ["", ""])[1], re.M))
            names |= set(re.findall(r"\[\[bin\]\]\s*\nname\s*=\s*\"([\w-]+)\"", text))
        for path in self.named(r"\.go$")[:4000]:
            if "cmd" in path and not TESTS.search(path):
                text = self.read(path) or ""
                if "cobra.Command{" in text and re.search(r"(^|/)root\w*\.go$|(^|/)main\.go$", path):
                    names |= set(re.findall(r"\bUse:\s*\"([\w-]+)", text))
        return {n for n in names if n and len(n) > 1}

    def script_flags(self, path, depth=0):
        """(flags of an argparse script and its local imports, whether every flag is known)."""
        try:
            tree = ast.parse(self.read(path) or "")
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return set(), False
        flags, sure, uses = set(), True, False
        folder = path.rpartition("/")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "add_argument":
                    uses = True
                    values = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                    flags |= {v for v in values if v.startswith("-")}
                    sure = sure and len(values) == len(node.args)
                    if any(k.arg == "action" and "BooleanOptional" in ast.dump(k.value) for k in node.keywords):
                        flags |= {"--no-" + v[2:] for v in values if v.startswith("--")}
                elif node.func.attr == "parse_known_args":
                    sure = False
            elif isinstance(node, (ast.Import, ast.ImportFrom)) and depth < 3:
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] + [a.name for a in node.names]
                for name in names:
                    local = f"{folder}/{name.replace('.', '/')}.py".lstrip("/")
                    if local in self.known and local != path:
                        more, _ = self.script_flags(local, depth + 1)
                        flags |= more
        return flags, sure and (uses or depth > 0)

    def defined_flags(self):
        """{long flag: (path, line)} from the usual parsers, outside tests."""
        found = {}
        patterns = (
            (r"\.py$", r"(?:\.add_argument|\boption|\.Option|typer\.Option)\(\s*(?:[^()\n]*?,\s*)?((?:['\"]-{1,2}[\w/-]+['\"]\s*,?\s*)+)"),
            (r"\.[cm]?[jt]s$", r"\.(?:option|requiredOption|addOption)\(\s*(?:new Option\(\s*)?(['\"](?:-\w,?\s*)?--[\w-]+[^'\"]*['\"])"),
            (r"\.go$", r"Flags\(\)\.\w+\(\s*(?:&?[\w.]+(?:\[[^\]]*\])?,\s*)?\"([a-z][\w-]*)\""),
        )
        for suffix, pattern in patterns:
            for path in self.named(suffix):
                if TESTS.search(path) or SKIPPED.search(path):
                    continue
                text = self.read(path) or ""
                for match in re.finditer(pattern, text):
                    names = re.findall(r"--([A-Za-z][\w-]*)", match.group(1)) if suffix != r"\.go$" else [match.group(1)]
                    for name in names:
                        found.setdefault("--" + name, (path, text.count("\n", 0, match.start()) + 1))
        return found

    # environment variables

    def env_reads(self):
        """{name: [(path, line, has a default)]} in code that is not a test."""
        found = {}
        for path in self.files:
            if DOC.search(path) or SKIPPED.search(path) or TESTS.search(path) or not re.search(r"\.(py|[cm]?[jt]sx?|vue|svelte|astro|go|rs|rb|java|kt|php|cs|rake)$", path):
                continue
            text = self.read(path)
            if not text or not re.search(r"env", text, re.I):
                continue
            for pattern in ENV_READS:
                for match in pattern.finditer(text):
                    start = text.rfind("\n", 0, match.start()) + 1
                    row = text[start:match.start()]
                    if re.match(r"\s*(?:#|//|\*|--)", row):
                        continue
                    found.setdefault(match.group("name"), []).append((path, text.count("\n", 0, match.start()) + 1, bool(match.group("default")) or bool(re.search(r"\b(?:if|has|in|typeof|when)\b[^=]*$|[!?]\s*$", row))))
        return found

    def env_examples(self):
        """{path: {name: line}}. Only names are read, never values."""
        found = {}
        for path in self.files:
            if EXAMPLE_ENV.search(path) and not re.search(r"(^|/)(node_modules|fixtures|testdata)/", path):
                names = {}
                for number, row in enumerate((self.read(path) or "").split("\n"), 1):
                    match = re.match(r"\s*(#?)\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", row)
                    if match and (not match.group(1) or re.match(r"\s*#\s*(?:export\s+)?[A-Z][A-Z0-9_]*=", row)):
                        names.setdefault(match.group(2), number)
                if names:
                    found[path] = names
        return found

    # versions

    def runtime_floor(self, folder):
        """{'Node.js': ((18,), path), ...}: the oldest version that the nearest manifests accept."""
        found = {}
        while True:
            prefix = folder + "/" if folder else ""
            for name, file, pattern in (("Node.js", "package.json", None), ("Python", "pyproject.toml", r"^(?:requires-python|python)\s*=\s*[\"']([^\"']+)"), ("Python", "setup.cfg", r"^[ \t]*python_requires\s*=\s*(.+)$"),
                                        ("Python", "setup.py", r"python_requires\s*=\s*[\"']([^\"']+)"), ("Go", "go.mod", r"^go\s+([\d.]+)"), ("Rust", "Cargo.toml", r"^rust-version\s*=\s*[\"']([^\"']+)")):
                path = prefix + file
                if name in found or path not in self.known:
                    continue
                text = self.read(path) or ""
                if pattern is None:
                    try:
                        value = json.loads(text).get("engines", {}).get("node", "")
                    except (ValueError, AttributeError, RecursionError):
                        continue
                else:
                    match = re.search(pattern, text, re.M)
                    value = match.group(1) if match else ""
                floor = lowest(str(value), bare=name in ("Go", "Rust"))
                if floor:
                    found[name] = (floor, path)
            if not folder:
                return found
            folder = folder.rpartition("/")[0]

    def own_versions(self):
        """{package name: (version, manifest)} for what this repository publishes."""
        found = {}
        for path in self.named(r"(^|/)(package\.json|pyproject\.toml|Cargo\.toml)$"):
            if TESTS.search(path) or re.search(r"(^|/)(templates?|playgrounds?)/", path):
                continue
            text = self.read(path) or ""
            if path.endswith(".json"):
                try:
                    data = json.loads(text)
                except (ValueError, RecursionError):
                    continue
                name, version = (data.get("name"), data.get("version")) if isinstance(data, dict) and not data.get("private") else (None, None)
            else:
                section = (re.search(r"^\[(?:project|tool\.poetry|package)\]\s*\n((?:(?!\[)[^\n]*\n?)*)", text, re.M) or ["", ""])[1]
                name = (re.search(r"^name\s*=\s*[\"']([^\"']+)", section, re.M) or [None, None])[1]
                version = (re.search(r"^version\s*=\s*[\"']([^\"']+)", section, re.M) or [None, None])[1]
            if name and isinstance(version, str) and re.match(r"\d+\.\d+", version) and not version.startswith("0.0.0"):
                found[name] = (version, path)
        return found


def squash(word):
    return re.sub(r"[-_]", "", word).lower()


def lowest(text, bare=False):
    """The oldest version of a range such as ">=18.17 <23" or "^3.9", or None when there is no lower limit."""
    floors = []
    for part in text.split("||"):
        match = re.search(r"(?:>=|\^|~=?|==)\s*v?(\d+(?:\.\d+)*)", part) or re.fullmatch(r"\s*v?(\d+(?:\.\d+)*)(?:\.[x*])*\s*", part)
        if not match:
            return None
        floors.append(tuple(map(int, match.group(1).split(".")[:2])))
    return min(floors) if floors else None
