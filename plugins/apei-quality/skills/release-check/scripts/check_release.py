#!/usr/bin/env python3
"""Checks what a package would publish, before it is published.

    check_release.py                               the project in this folder: versions, changelog, tag, npm contents
    check_release.py pkg-1.2.0.tgz dist/*.whl      built packages: npm, sdist, wheel, crate, gem, VSIX, NuGet
    npm pack --dry-run --json --ignore-scripts | check_release.py -      npm's own list, files read from this folder
    check_release.py --as-package public/          every file of a folder that is uploaded as it is

Exit code: 0 = nothing blocking, 1 = at least one HIGH finding, 2 = something could not be checked.
Reads archives in memory, extracts and runs nothing, and never prints a secret. Standard library only.
"""

import argparse
import gzip
import json
import re
import sys
import tarfile
import zipfile
import zlib
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
import apei_report
import apei_yaml
from apei_report import Report, add_arguments, git, read_text

READ_LIMIT = 3_000_000        # bytes of one file that are read
TOTAL_LIMIT = 400_000_000     # bytes of one package that are read
UNPACKED_LIMIT = 4_000_000_000
FILE_LIMIT = 200_000
VERSION = re.compile(r"(?<![\w.])v?(\d+\.\d+(?:\.\d+)?(?:[-.+]?[0-9A-Za-z]+(?:[-.][0-9A-Za-z]+)*)?)(?![\w])")
# label, texts of which one has to be in the file before the slower pattern is tried, pattern
SECRETS = tuple((label, starts.split(), re.compile(pattern)) for label, starts, pattern in (
    ("AWS access key", "AKIA ASIA", r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    ("Anthropic key", "sk-ant-", r"\bsk-ant-[\w-]{24,}"),
    ("OpenAI key", "sk-proj- sk-svcacct- sk-admin- T3BlbkFJ", r"\bsk-(?:proj|svcacct|admin)-[\w-]{24,}|\bsk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}\b"),
    ("GitHub token", "ghp_ gho_ ghu_ ghs_ ghr_ github_pat_", r"\bgh[pousr]_[A-Za-z0-9]{36}\b|\bgithub_pat_\w{60,}"),
    ("GitLab token", "glpat-", r"\bglpat-[\w-]{20,}"),
    ("npm token", "npm_", r"\bnpm_[A-Za-z0-9]{36}\b"),
    ("PyPI token", "pypi-AgEI", r"\bpypi-AgEI[\w-]{50,}"),
    ("Slack token", "xoxb- xoxp- xoxa- xoxs- hooks.slack.com", r"\bxox[bpas]-\d+-[A-Za-z0-9-]{20,}|hooks\.slack\.com/services/T\w+/B\w+/\w{20,}"),
    ("Stripe live key", "k_live_", r"\b[sr]k_live_[A-Za-z0-9]{20,}"),
    ("SendGrid key", "SG.", r"\bSG\.[\w-]{22}\.[\w-]{43}"),
    ("Hugging Face token", "hf_", r"\bhf_[A-Za-z0-9]{34}\b"),
    ("private key", "-----BEGIN", r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----(?:\\n|\\r|[\s\"'+,])*(?:[\w-]+: [^\n]*\s+)*[A-Za-z0-9+/=]{40,}"),
    ("registry password", "_authToken _password _auth", r"(?m)^[ \t]*(?://[^\s=]+:)?(?:_authToken|_password|_auth)\s*=\s*(?!\$\{)[\w+/=.-]{12,}"),
    ("URL with a password", "postgres mysql mongodb redis amqp", r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:/@\"'<>{}$]+:(?!(?:password|pass|pw|secret|postgres|root|admin|user|test|guest|example|\*+|x+)@)[^\s@/\"'<>{}$]{6,}@(?!localhost|127\.|host\b|0\.0\.0\.0|example|db\b|postgres\b|mysql\b|redis\b|mongo\b)[\w.-]+\.[a-z]{2,}"),
))
PLACEHOLDER = re.compile(r"example|placeholder|redacted|your[-_]|x{8}|0{8}|1{8}|a{8}|123456789012345|1234567890abcdef|abcdefghijklmnop|a1b2c3|dummy|fake|\.\.\.", re.I)
TEST_PLACE = re.compile(r"(^|/)(t|unit|tests?|testing|__tests__|specs?|testdata|fixtures?|__fixtures__|test[-_]?data|examples?|docs?|e2e|cypress|mocks?|__mocks__)/|[._-](test|spec)\.\w+$|(^|/)test_[^/]+\.py$|_test\.\w+$", re.I)
ONLY_TEST = re.compile(r"(^|/)(tests|__tests__|specs?|testdata|__fixtures__|__snapshots__|__mocks__|e2e|cypress)/|[._-](test|spec|e2e)\.[cm]?[jt]sx?$|(^|/)test_[^/]+\.py$|_test\.(py|go|rb)$", re.I)
JUNK = re.compile(r"(^|/)(\.DS_Store|Thumbs\.db|desktop\.ini|npm-debug\.log[^/]*|yarn-error\.log|\.nyc_output/.*|__pycache__/.*|\.pytest_cache/.*|\.idea/.*|\.vscode/.*|\.tsbuildinfo|coverage/(lcov.*|clover\.xml|coverage-final\.json))$|\.(swp|orig|rej|bak|pyc|tsbuildinfo)$")
DATA = re.compile(r"\.(sqlite3?|db|dump|sql\.gz|pgdump|kdbx|p12|pfx|jks|keystore)$|(^|/)(id_rsa|id_ed25519|id_ecdsa|\.pypirc|\.netrc|\.pgpass|credentials\.json|service[-_]account[\w-]*\.json)$", re.I)
ENV_FILE = re.compile(r"(^|/)\.env(\.[\w-]+)*$")
ENV_SAMPLE = re.compile(r"example|sample|template|dist|defaults?|schema|test|ci$", re.I)
AGENT = re.compile(r"^(\.claude|\.cursor|\.codex|\.gemini|\.windsurf|\.aider[^/]*|\.continue|\.roo|\.kiro)(/|$)|^(CLAUDE\.local\.md|\.mcp\.json|\.cursorrules)$")
HOME = re.compile(rb"(?:/Users/|/home/|[A-Za-z]:\\+Users\\+)(?!runner\b|user\b|username\b|circleci\b|travis\b|vsts\b|node\b|ubuntu\b|me\b|you\b|foo\b|bar\b|john\b|jane\b|alice\b|bob\b|name\b|linuxbrew\b|vscode\b|gitpod\b|public\b|shared\b|default\b|administrator\b|app\b|web_user\b|example\b|xxx)([A-Za-z][\w.-]{2,30})[/\\]", re.I)
LICENCE = re.compile(r"(^|/)(licen[cs]es?|copying|unlicense)([-._][^/]*)?$|(^|/)licen[cs]es?/", re.I)
LOCAL_DEPENDENCY = re.compile(r"^(file|link|portal|workspace|catalog):")


class Unreadable(Exception):
    pass


class Package:
    """The files of a package: sizes for all of them, content for those that are worth reading."""

    def __init__(self, label, kind="folder"):
        self.label, self.kind, self.sizes, self.data, self.unread = label, kind, {}, {}, 0

    def text(self, path):
        data = self.data.get(path)
        return None if data is None else data.decode("utf-8", "replace")

    def json(self, path):
        try:
            value = json.loads((self.text(path) or "").lstrip("\ufeff"))
            return value if isinstance(value, dict) else {}
        except (ValueError, RecursionError):
            return {}


def readable(name, size):
    return size <= READ_LIMIT and not re.search(r"\.(png|jpe?g|gif|webp|avif|ico|woff2?|ttf|otf|eot|mp[34]|webm|wav|zip|gz|tgz|xz|bz2|7z|br|so|dll|dylib|exe|node|wasm|pdf|class|jar|a|lib|o|onnx|bin)$", name, re.I)


# --- reading packages ---------------------------------------------------------------------------------

def read_tar(stream, package):
    total = unpacked = 0
    with tarfile.open(fileobj=stream, mode="r|*") as archive:
        for member in archive:
            if not member.isfile():
                continue
            name = str(PurePosixPath(member.name.replace("\\", "/"))).lstrip("/")
            unpacked += member.size
            if len(package.sizes) >= FILE_LIMIT or unpacked > UNPACKED_LIMIT:
                raise Unreadable("it unpacks to more than this script reads")
            package.sizes[name] = member.size
            if readable(name, member.size) and total < TOTAL_LIMIT:
                package.data[name] = archive.extractfile(member).read(READ_LIMIT + 1)
                total += member.size
            else:
                package.unread += member.size > READ_LIMIT or total >= TOTAL_LIMIT


def read_zip(path, package):
    total = 0
    with zipfile.ZipFile(path) as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        if len(members) > FILE_LIMIT or sum(m.file_size for m in members) > UNPACKED_LIMIT:
            raise Unreadable("it unpacks to more than this script reads")
        for member in members:
            name = str(PurePosixPath(member.filename.replace("\\", "/"))).lstrip("/")
            package.sizes[name] = member.file_size
            if readable(name, member.file_size) and total < TOTAL_LIMIT and not member.flag_bits & 1:
                with archive.open(member) as handle:
                    package.data[name] = handle.read(READ_LIMIT + 1)
                total += len(package.data[name])
            else:
                package.unread += member.file_size > READ_LIMIT


def read_archive(path):
    package, name = Package(path.name), path.name.lower()
    try:
        if name.endswith((".whl", ".zip", ".vsix", ".nupkg", ".jar")):
            read_zip(path, package)
            package.kind = {"whl": "wheel", "vsix": "npm"}.get(name.rsplit(".", 1)[-1], "zip")
            if package.kind == "npm":
                strip(package, "extension/")
        elif name.endswith(".gem"):
            with tarfile.open(path, "r:") as outer:
                inner = outer.extractfile("data.tar.gz")
                read_tar(inner, package)
            package.kind = "gem"
        elif name.endswith((".tgz", ".tar.gz", ".crate", ".tar.bz2", ".tar.xz", ".tar")):
            with path.open("rb") as handle:
                read_tar(handle, package)
            tops = {n.split("/", 1)[0] for n in package.sizes}
            if len(tops) == 1 and all("/" in n for n in package.sizes):
                strip(package, next(iter(tops)) + "/")
            package.kind = "crate" if name.endswith(".crate") else "npm" if "package.json" in package.sizes and "PKG-INFO" not in package.sizes else "sdist" if "PKG-INFO" in package.sizes else "tar"
        else:
            raise Unreadable("not a package format this script reads (tgz, tar.gz, whl, crate, gem, vsix, nupkg, zip)")
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, KeyError, zlib.error, gzip.BadGzipFile, NotImplementedError, RuntimeError, OSError) as error:
        raise Unreadable(f"damaged or unreadable: {type(error).__name__}")
    if not package.sizes:
        raise Unreadable("it holds no files")
    return package


def strip(package, prefix):
    cut = lambda name: name[len(prefix):] if name.startswith(prefix) else name
    package.sizes = {cut(n): s for n, s in package.sizes.items()}
    package.data = {cut(n): d for n, d in package.data.items()}


def read_files(label, kind, root, names):
    package = Package(label, kind)
    for name in names:
        path = root / name
        try:
            size = path.stat().st_size
            package.sizes[name] = size
            if readable(name, size):
                package.data[name] = path.read_bytes()
        except OSError:
            package.sizes.setdefault(name, 0)
            package.unread += 1
    return package


# --- checks on the contents ---------------------------------------------------------------------------

def some(names, limit=4):
    names = sorted(names)
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def size_text(size):
    return f"{size / 1_000_000:.1f} MB" if size >= 100_000 else f"{size / 1000:.0f} kB"


def check_contents(package, report):
    names, label = package.sizes, package.label
    open_source = is_open(package)
    add = lambda severity, rule, path, message: report.add(severity, rule, f"{label}: {path}" if path else label, 0, message)

    found = [n for n in names if n.startswith(".git/") or "/.git/" in n]
    if found:
        add("HIGH", "git-folder", "", f"The package contains the .git folder ({len(found)} files): your whole history, with everything that was ever deleted from it. Exclude it.")
    for name in names:
        if ENV_FILE.search(name) and not ENV_SAMPLE.search(name.rsplit("/", 1)[-1][4:]):
            assigned = re.search(r"(?m)^[ \t]*(?:export\s+)?\w+\s*=\s*[^\s#]", package.text(name) or "")
            inside = TEST_PLACE.search(name) or package.kind == "repository" and re.search(r"(^|/)(evals?|templates?|samples?|demos?)/", name)
            if assigned:
                add("LOW" if inside else "HIGH", "env-file", name, "An environment file with values would be public. Exclude it" + (", or rename it to .env.example if it holds no real values." if inside else
                    ", and change every password in it if a version with this file was ever published."))
        elif name.endswith("settings.local.json"):
            add("HIGH", "agent-settings", name, "Personal agent settings would be public. Approved commands in this file often hold passwords and tokens. " + ("Take it out with `git rm --cached`, add it to .gitignore, and check it for "
                "secrets: it stays in the history." if package.kind == "repository" else "Exclude .claude/ and check the file for secrets: npm's default excludes do not cover it."))
        elif DATA.search(name) and not TEST_PLACE.search(name) and names[name]:
            add("MEDIUM", "data-file", name, "This looks like a database, key store, or credential file. Make sure that it is meant to be public.")
    agent = [n for n in names if AGENT.match(n) and not n.endswith("settings.local.json")]
    if agent and package.kind != "repository" and not any(n.startswith(".claude-plugin/") for n in names):
        add("MEDIUM", "agent-files", "", f"The package contains your coding agent's project files: {some(agent)}. Users do not need them, and they can name internal systems. Exclude them.")
    samples = []
    for name, data in package.data.items():
        likely = [(kind, pattern) for kind, starts, pattern in SECRETS if any(start.encode() in data for start in starts)]
        if not likely or b"\0" in data[:4000]:
            continue
        text = data.decode("utf-8", "replace")
        for kind, pattern in likely:
            hit = next((m for m in pattern.finditer(text) if not PLACEHOLDER.search(m.group())), None)
            if hit:
                if TEST_PLACE.search(name):
                    samples.append(name)
                    break
                mild = name.endswith((".md", ".rst", ".txt", ".d.ts", ".map")) or name in ("PKG-INFO", "METADATA")
                line = text.count("\n", 0, hit.start()) + 1
                report.add("MEDIUM" if mild else "HIGH", "secret", f"{label}: {name}", line, f"This line holds what looks like a real {kind} (value not shown)."
                           + (" It may be test data or an example; if it is not, revoke it and take it out." if mild else " Revoke it first, then take it out: a published version stays downloadable."))
                break
    if samples:
        add("LOW", "sample-secret", "", f"{len(samples)} files in test, example, or documentation folders hold what looks like a key: {some(samples)}. Make sure that each was made for that purpose only.")
    maps = {n: package.json(n) for n in names if n.endswith(".map") and n in package.data}
    full = [n for n, m in maps.items() if any(m.get("sourcesContent") or [])]
    weight, total = sum(names[n] for n in full), sum(names.values())
    if full and (not open_source or weight > total / 2 and weight > 100_000):
        add("LOW" if open_source else "MEDIUM", "source-maps", "", f"{len(full)} source maps carry the complete original source ({size_text(weight)} of {size_text(total)}): {some(full, 2)}. "
            + ("Fine for open source, but they are more than half of the package." if open_source else "The package does not name an open licence, so this may publish code that you meant to keep. Build without sourcesContent."))
    lost = [n for n, m in maps.items() if not any(m.get("sourcesContent") or []) and m.get("sources") and not any(resolve(n, m.get("sourceRoot"), s) in names for s in m["sources"] if isinstance(s, str))]
    if lost:
        add("LOW", "dead-source-maps", "", f"{len(lost)} source maps point at source files that are not in the package, so they help nobody: {some(lost, 2)}. Ship the sources, or leave the maps out.")
    junk = [n for n in names if JUNK.search(n) and n != "Cargo.toml.orig"]
    if junk:
        add("LOW", "leftovers", "", f"Files that no user needs: {some(junk)}.")
    nested = [n for n in names if re.search(r"(^|/)node_modules/", n) and not TEST_PLACE.search(n.split("node_modules/")[0])]
    if nested and package.kind in ("npm", "sdist", "wheel") and not bundled(package):
        add("MEDIUM", "node-modules", "", f"{len(nested)} files from node_modules are in the package, but package.json does not list bundled dependencies: {some(nested, 2)}. Exclude them.")
    if package.kind in ("npm", "wheel"):
        tests = [n for n in names if ONLY_TEST.search(n) and not n.startswith("node_modules/") and not re.search(r"\.dist-info/", n)]
        weight = sum(names[n] for n in tests)
        if len(tests) >= 3 and weight > 20_000:
            add("LOW", "tests-included", "", f"{len(tests)} test files ({size_text(weight)} of {size_text(sum(names.values()))}) are in the package: {some(tests, 2)}. Exclude them unless users run them.")
    big = [n for n, size in names.items() if size > 10_000_000]
    if big:
        add("LOW", "large-file", "", f"Files over 10 MB: {', '.join(f'{n} ({size_text(names[n])})' for n in sorted(big, key=names.get, reverse=True)[:4])}. Check that users need them.")
    homes = [n for n, m in maps.items() if HOME.search("\n".join([str(m.get("sourceRoot")), *map(str, m.get("sources") or [])]).encode())]
    homes += [n for n, d in package.data.items() if re.search(r"\.(tsbuildinfo|pc|pth|cmake|la)$|(^|/)direct_url\.json$", n) and HOME.search(d)]
    if homes:
        add("LOW", "local-path", "", f"{len(homes)} files contain a path below somebody's home folder, which shows a user name: {some(homes, 3)}. Build in CI, or use relative paths.")
    if not any(LICENCE.search(n) for n in names) and package.kind != "folder" and not declares_licence(package):
        add("LOW", "no-licence", "", "The package has no licence file and names no licence. Without one, others are not allowed to use it.")
    if package.kind in ("npm", "sdist", "crate", "gem") and not any(re.search(r"(^|/)readme([-._][^/]*)?$", n, re.I) for n in names):
        add("LOW", "no-readme", "", "The package has no README, so its page in the registry will be empty.")
    if package.unread:
        report.note(f"{label}: {package.unread} files over {size_text(READ_LIMIT)} were listed, but not searched for secrets.")


def resolve(name, base, target):
    parts = name.split("/")[:-1]
    for part in f"{base or ''}/{target}".replace("\\", "/").split("/"):
        if part == "..":
            parts = parts[:-1]
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def is_open(package):
    licence = package.json("package.json").get("license") if package.kind == "npm" else None
    if isinstance(licence, dict):
        licence = licence.get("type")
    return package.kind not in ("npm", "folder") or bool(licence) and not re.search(r"unlicensed|see licen|proprietary|commercial", str(licence), re.I)


def declares_licence(package):
    if package.kind == "npm":
        return bool(package.json("package.json").get("license") or package.json("package.json").get("licenses"))
    text = next((package.text(n) or "" for n in package.sizes if n in ("PKG-INFO", "Cargo.toml") or n.endswith(".dist-info/METADATA")), "")
    return bool(re.search(r"(?mi)^(license(-expression|-file)?\s*[:=]\s*\S|classifier: license)", text)) or package.kind in ("gem", "zip", "tar")


def bundled(package):
    data = package.json("package.json")
    return bool(data.get("bundledDependencies") or data.get("bundleDependencies"))


# --- npm ----------------------------------------------------------------------------------------------

def check_npm(package, report):
    names, data, label = package.sizes, package.json("package.json"), package.label
    if not data:
        report.skip(label, "package.json is missing or not valid JSON")
        return
    add = lambda severity, rule, message: report.add(severity, rule, f"{label}: package.json", 0, message)
    clean = lambda target: str(PurePosixPath(target)).lstrip("/") if not target.startswith("../") else target
    has = lambda target, ends=("",): any(clean(target + end) in names for end in ends)

    exports = data.get("exports")
    main = data.get("main")
    if isinstance(main, str) and main.strip() and not has(main, ("", ".js", ".json", ".node", ".cjs", "/index.js", "/index.json", "/index.node")):
        spare = "index.js" in names
        add("MEDIUM" if exports or spare else "HIGH", "missing-entry", f"`main` points at {main}, which is not in the package. "
            + ("Only old tools read it, because `exports` is set." if exports else "Node falls back to index.js with a deprecation warning." if spare else "`require` of this package will fail.") + " Build before you pack, or correct `files` and `main`.")
    for field, severity, ends in (("module", "MEDIUM", ("", ".js", ".mjs", "/index.js")), ("types", "MEDIUM", ("", ".ts", ".d.ts", "/index.d.ts")), ("typings", "MEDIUM", ("", ".d.ts", "/index.d.ts")),
                                  ("browser", "MEDIUM", ("", ".js", "/index.js")), ("unpkg", "LOW", ("", ".js")), ("jsdelivr", "LOW", ("", ".js")), ("style", "LOW", ("", ".css"))):
        target = data.get(field)
        if isinstance(target, str) and target and not target.startswith("http") and not has(target, ends):
            effect = {"types": "TypeScript users get no types", "typings": "TypeScript users get no types", "module": "Bundlers that read it will fail"}.get(field, "Tools that read it will not find the file")
            if exports and field in ("types", "typings"):
                effect = "Projects whose TypeScript settings do not read `exports` get no types"
            add(severity, "missing-entry", f"`{field}` points at {target}, which is not in the package. {effect}.")
    if exports is not None:
        check_exports(exports, names, clean, add)
    commands = data.get("bin")
    commands = {data.get("name", "bin"): commands} if isinstance(commands, str) else commands if isinstance(commands, dict) else {}
    for name, target in commands.items():
        if not isinstance(target, str):
            continue
        if not has(target, ("", ".js")):
            add("HIGH", "missing-entry", f"The command `{name}` points at {target}, which is not in the package. Installing it gives a command that does not start.")
            continue
        start = package.data.get(clean(target), b"#!")[:3]
        if start.replace(b"\xef\xbb\xbf", b"")[:2] != b"#!" and not re.search(r"\.(exe|cmd|ps1)$", target) and b"\0" not in package.data.get(clean(target), b"")[:200]:
            add("MEDIUM", "no-shebang", f"The command `{name}` ({target}) does not start with `#!/usr/bin/env node`. On Linux and macOS the shell will try to run it as a shell script.")
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    for hook in ("preinstall", "install", "postinstall"):
        for target in re.findall(r"(?:^|&&|;|\|\|)\s*node\s+(?!-)([\w./@-]+)", str(scripts.get(hook, ""))):
            if not has(target, ("", ".js", ".cjs", "/index.js")) and "||" not in scripts[hook]:
                add("HIGH", "missing-install-script", f"`{hook}` runs {target}, which is not in the package, so `npm install` of this package fails.")
    for group in ("dependencies", "peerDependencies", "optionalDependencies"):
        local = [f"{n}: {v}" for n, v in (data.get(group) or {}).items() if isinstance(v, str) and LOCAL_DEPENDENCY.match(v)] if isinstance(data.get(group), dict) else []
        if local and package.kind == "npm":
            own = all(v.split(": ")[1].startswith(("workspace:", "catalog:")) for v in local)
            add("HIGH", "local-dependency", f"`{group}` has entries that only work in your repository: {some(local, 3)}. Users cannot install this package. "
                + ("pnpm, Yarn, and Bun replace these when they pack; `npm publish` does not." if own else "Use a published version."))


def check_exports(exports, names, clean, add):
    broken = {}

    def visit(node, place, condition):
        if isinstance(node, str):
            if not node.startswith("./") or node.endswith("/"):  # whole folders: an old form that Node 17 and later ignore
                return
            target = clean(node)
            if "*" in target:
                left, _, right = target.partition("*")
                right = right.split("*")[-1]
                found = any(n.startswith(left) and n.endswith(right) for n in names)
            else:
                found = target in names
            if not found:
                broken.setdefault("pattern" if "*" in target and not condition else condition, []).append(f"{place} -> {node}")
        elif isinstance(node, list):
            if node and not any(isinstance(item, str) and clean(item) in names for item in node):
                visit(next((i for i in node if isinstance(i, (str, dict))), None), place, condition)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key.startswith("."):
                    visit(value, key, "")
                else:
                    # the outer unusual condition decides: {"development": {"import": ...}}
                    visit(value, place, condition if condition in ("types", "custom") else key if key == "types" else "" if key in
                          ("import", "require", "default", "node", "browser", "module", "module-sync") else "custom")
    visit(exports, ".", "")
    for condition, places in broken.items():
        if condition == "types":
            add("MEDIUM", "missing-entry", f"`exports` names type files that are not in the package: {some(places, 3)}. TypeScript users get no types there.")
        elif condition == "pattern":
            add("MEDIUM", "missing-entry", f"`exports` has patterns that match no file in the package: {some(places, 3)}. Remove them, or ship the files.")
        elif condition == "custom":
            add("LOW", "missing-entry", f"`exports` has special conditions that point at files outside the package: {some(places, 3)}. They break for anyone who turns the condition on.")
        else:
            add("HIGH", "missing-entry", f"`exports` points at files that are not in the package: {some(places, 3)}. Importing them fails with ERR_MODULE_NOT_FOUND. Build before you pack, or correct `files`.")


# --- Python -------------------------------------------------------------------------------------------

def headers(text):
    found = {}
    for line in (text or "").split("\n\n")[0].split("\n"):
        key, colon, value = line.partition(": ")
        if colon and not line[0].isspace():
            found.setdefault(key.lower(), []).append(value.strip())
    return found


def check_python(package, report):
    names, label = package.sizes, package.label
    info = next((n for n in names if re.fullmatch(r"[^/]+\.dist-info/METADATA", n)), "PKG-INFO")
    meta = headers(package.text(info))
    if not meta:
        report.skip(label, f"{info} is missing or empty")
        return
    name, version = meta.get("name", ["?"])[0], meta.get("version", ["?"])[0]
    plain = lambda text: re.sub(r"[-_.]+", "-", text).lower()
    parts = re.match(r"(.+?)-(\d[^-]*?)(?:-|\.tar|\.zip)", label)
    if parts and plain(parts.group(2).replace("_", "+")) != plain(version):
        report.add("HIGH", "version-mismatch", f"{label}: {info}", 0, f"The file name says version {parts.group(2)}, the metadata says {version}. Build again from a clean folder.")
    local = [r for r in meta.get("requires-dist", []) if re.search(r"@\s*file:", r)]
    if local:
        report.add("HIGH", "local-dependency", f"{label}: {info}", 0, "A requirement points at a folder on the machine that built it (`@ file:`). Users cannot install this package.")
    if package.kind != "wheel":
        return
    code = [n for n in names if not re.match(r"[^/]+\.(dist-info|data)/", n)]
    tops = {n.split("/", 1)[0] for n in code if n.endswith((".py", ".pyi", ".so", ".pyd")) and "/" in n}
    generic = sorted(tops & {"tests", "test", "docs", "doc", "examples", "example", "scripts", "src", "benchmarks", "build", "tools", "utils"} - {plain(name), name.lower()})
    if generic:
        report.add("MEDIUM", "generic-top-level", label, 0, f"The wheel installs {' and '.join(f'`{g}/`' for g in generic)} directly into site-packages, where every project shares one name. It can hide "
                   "another package's folder or the user's own `tests`. Leave it out in the build settings.")
    if not code and not any(".data/" in n for n in names):
        report.add("HIGH", "empty-package", label, 0, "The wheel has metadata but no code. The build settings did not find the package folder.")
    entry = next((n for n in names if n.endswith(".dist-info/entry_points.txt")), None)
    section = ""
    for line in (package.text(entry) or "").split("\n") if entry else ():
        section = line.strip(" []") if line.startswith("[") else section
        match = re.match(r"([\w.-]+)\s*=\s*([\w.]+)\s*(?::|$|\[)", line)
        if match and section in ("console_scripts", "gui_scripts") and match.group(2).split(".")[0] in {n.split("/")[0].split(".")[0] for n in code}:
            module = match.group(2).replace(".", "/")
            if not any(n.startswith((module + ".", module + "/")) for n in code):
                report.add("HIGH", "missing-entry", f"{label}: {entry}", 0, f"The command `{match.group(1)}` starts {match.group(2)}, which is not in the wheel. It will fail with ModuleNotFoundError.")


# --- the source folder --------------------------------------------------------------------------------

def manifests(root, report):
    """[(file, version)] of the manifests in one folder."""
    found = []
    for name in ("package.json", "package-lock.json", "npm-shrinkwrap.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "gemini-extension.json", "composer.json", "deno.json", "jsr.json"):
        text = read_text(root / name)
        if text is not None:
            try:
                version = json.loads(text).get("version")
            except (ValueError, AttributeError, RecursionError):
                report.skip(name, "not valid JSON")
                continue
            if isinstance(version, str):
                found.append((name, version))
    for name, places in (("pyproject.toml", (("project",), ("tool", "poetry"))), ("Cargo.toml", (("package",), ("workspace", "package")))):
        if not (root / name).is_file():
            continue
        try:
            import tomllib
        except ImportError:
            report.skip(name, "reading TOML needs Python 3.11 or newer")
            continue
        try:
            data = tomllib.loads(read_text(root / name) or "")
        except (tomllib.TOMLDecodeError, RecursionError):
            report.skip(name, "not valid TOML")
            continue
        for place in places:
            table = data
            for key in place:
                table = table.get(key, {}) if isinstance(table, dict) else {}
            if isinstance(table, dict) and isinstance(table.get("version"), str):
                found.append((name, table["version"]))
    text = read_text(root / "setup.cfg") or ""
    match = re.search(r"(?ms)^\[metadata\].*?^version\s*=\s*(\d[\w.+-]*)\s*$", text)
    if match:
        found.append(("setup.cfg", match.group(1)))
    if any(n in ("pyproject.toml", "setup.cfg") for n, _ in found):
        for path in sorted([*root.glob("*/__init__.py"), *root.glob("src/*/__init__.py")]):
            match = re.search(r"(?m)^__version__\s*(?::\s*\w+\s*)?=\s*[\"'](\d[^\"']*)[\"']", read_text(path) or "")
            if match and not TEST_PLACE.search(path.relative_to(root).as_posix() + "/"):
                found.append((path.relative_to(root).as_posix(), match.group(1)))
    return found


def package_names(root):
    """What the manifests call the package. Release tools put that in front of the version in a tag."""
    names = []
    for file in ("package.json", ".claude-plugin/plugin.json"):
        try:
            names.append(json.loads(read_text(root / file) or "{}").get("name"))
        except (ValueError, AttributeError, RecursionError):
            pass
    for file in ("pyproject.toml", "Cargo.toml"):
        names += re.findall(r"(?m)^name[ \t]*=[ \t]*[\"']([\w.-]+)[\"']", read_text(root / file) or "")[:1]
    return [name for name in dict.fromkeys(names) if isinstance(name, str) and name]


def tag_names(root, version):
    """The spellings of a release tag. `claude plugin tag` makes `name--v1.2.0`, changesets `name@1.2.0`, cargo-release and release-please `name-v1.2.0`."""
    return [f"v{version}", version, *(f"{name}{joint}{version}" for name in package_names(root) for joint in ("--v", "-v", "@", "/v", "-"))]


def repository_name(root):
    """owner/name on a forge, from the remote or from package.json, or None."""
    places = [git(root, "remote", "get-url", "origin") or ""]
    for file in ("package.json", ".claude-plugin/plugin.json"):
        try:
            place = json.loads(read_text(root / file) or "{}").get("repository")
            places.append(str(place.get("url") if isinstance(place, dict) else place))
        except (ValueError, AttributeError, RecursionError):
            pass
    for place in places:
        match = re.search(r"(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org)[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", place.strip()) or re.fullmatch(r"(?:github:)?([\w.-]+/[\w.-]+)", place.strip())
        if match:
            return match.group(1)
    return None


def check_named_tags(root, version, report):
    """Tags that the README tells people to use, such as `uses: owner/repo@v4.0.0`, and that do not exist."""
    own = repository_name(root)
    if not own or git(root, "rev-parse", "HEAD") is None:
        return
    pattern = re.compile(re.escape(own) + r"(?:\.git)?(?:/(?!blob/|tree/|raw/|releases/|issues/|pull/|actions/)[\w./-]+)?"
                         # `#123` is an issue, and `@2-x` could be anything; `@v4` and `#v1.2.0` are tags
                         r"(?:@(?=v\d|\d+\.\d)|#(?:semver:)?(?=v?\d+\.\d))(v?\d+(?:\.\d+)*(?:-[\w.]+)?)(?![\w.]*[\w])", re.I)
    pages = [p for p in (git(root, "ls-files", "-z", "--", "*.md", "*.mdx", "*.rst") or "").split("\0") if p and not re.search(r"(^|/)(changelog|changes|history|releases?|news)\b|(^|/)(node_modules|vendor|tests?|fixtures?)/", p, re.I)]
    used = {}
    for page in pages[:2000]:
        for number, line in enumerate((read_text(root / page) or "").splitlines(), 1):
            for match in pattern.finditer(line):
                used.setdefault(match.group(1), (page, number, line, re.split(r"[@#]", match.group(0))[0]))
    tags = set(filter(None, (git(root, "tag", "--list") or "").split("\n")))
    if not used:
        return
    if not tags and (git(root, "rev-parse", "--is-shallow-repository") or "").strip() == "true":
        report.skip("tags in the README", "this clone is shallow and has no tags. Run `git fetch --tags` and check again")
        return
    plain = lambda text: text.lower().lstrip("v")
    for tag, (page, number, line, called) in used.items():
        if tag in tags or any(git(root, "rev-parse", "--verify", "--quiet", ref + tag) for ref in ("refs/heads/", "refs/remotes/origin/")):
            continue
        make = f"git tag {tag} && git push origin {tag}"
        special = next((t for t in tags if version and plain(tag) == plain(version) and t in tag_names(root, version)), None)
        if version and plain(tag) == plain(version):
            report.add("MEDIUM", "tag-to-create", page, number, f"People are told to use {called}@{tag}, and that tag does not exist yet. Everyone who copies this line gets an error until it does. Create it on the released commit: `{make}`."
                       + (f" The tag {special} does not serve this line." if special else " `claude plugin tag` does not create it: that makes <plugin name>--v<version>." if (root / ".claude-plugin").is_dir() else ""), line)
        elif re.fullmatch(r"v?\d+", tag) and any(plain(t).startswith(plain(tag) + ".") for t in tags):
            report.add("HIGH", "missing-tag", page, number, f"People are told to use {called}@{tag}, a tag that moves with each {tag}.x release. It does not exist. Create it, and move it with every release: `git tag -f {tag} && git push -f origin {tag}`.", line)
        else:
            report.add("HIGH", "missing-tag", page, number, f"People are told to use {called}@{tag}, and there is no such tag{'' if tags else ', because this repository has no tags at all'}. Correct the line, or create the tag: `{make}`.", line)


def check_versions(root, report):
    found = manifests(root, report)
    same = lambda version: re.sub(r"(?:\.0)+$", "", re.sub(r"[-_.]?(?:dev|rc|alpha|beta|a|b)[-_.]?(?=\d)", lambda m: m.group().strip("-_.").replace("alpha", "a").replace("beta", "b"), version.lower().lstrip("v")).split("+")[0])
    if not found:
        return None
    real = [item for item in found if not re.match(r"0\.0\.0\b", item[1])]  # 0.0.0 is a placeholder that release tools replace
    versions, found = {same(version) for _, version in real}, real or found
    if len(versions) > 1:
        listed = ", ".join(f"{name} {version}" for name, version in found)
        groups = ({"package.json", "package-lock.json", "npm-shrinkwrap.json"}, {n for n, _ in found if n in ("pyproject.toml", "setup.cfg") or n.endswith("__init__.py")})
        if any(len({same(v) for n, v in found if n in group}) > 1 for group in groups):
            report.add("HIGH", "version-mismatch", found[0][0], 0, f"Files that describe the same package do not agree on its version: {listed}. Set them all to the version you release.")
        else:
            report.add("MEDIUM", "version-mismatch", found[0][0], 0, f"The manifests in this folder have different versions: {listed}. If they are released together, set them all to the same version.")
    version = found[0][1]
    if not versions:
        report.note(f"The version is {version}, which release tools replace when they publish. Versions, tag, and changelog were not compared.")
        return version
    names = {p.name for p in root.iterdir() if p.is_file()}
    changelog = next((n for pattern in (r"changelog", r"history", r"changes", r"news", r"releases") for n in sorted(names) if re.fullmatch(pattern + r"(\.(md|rst|txt|markdown))?", n, re.I)), None)
    if changelog and re.fullmatch(r"v?\d+(\.\d+)+", version):  # a pre-release seldom gets an entry of its own
        text = read_text(root / changelog) or ""
        listed = VERSION.findall(text)
        if listed and same(version) not in {same(v) for v in listed}:
            waiting = re.search(r"unreleased", text[:3000], re.I)
            report.add("MEDIUM", "changelog-gap", changelog, 0, f"The changelog has no entry for {version}; its newest version is {listed[0]}."
                       + (" Rename the \"Unreleased\" section." if waiting else " Add one, or bump the version if this release has another number."))
    if [n for n, _ in found if n not in ("package-lock.json",)] == ["package.json"] and re.search(r'"private"\s*:\s*true', read_text(root / "package.json") or ""):
        return version  # the root of a monorepo: its version is not published
    tagged = [t for t in (git(root, "tag", "--points-at", "HEAD") or "").split("\n") if re.search(r"\d+\.\d+", t)]
    numbers = {same(VERSION.search(t).group(1)): t for t in tagged if VERSION.search(t)}
    if len(numbers) == 1 and same(version) not in numbers:
        report.add("HIGH", "tag-mismatch", found[0][0], 0, f"This commit is tagged {next(iter(numbers.values()))}, but the manifest says {version}. The registry will show {version}. Correct the one that is wrong.")
    elif not tagged and git(root, "rev-parse", "HEAD"):
        for tag in tag_names(root, version):
            if git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"):
                report.add("MEDIUM", "already-tagged", found[0][0], 0, f"Version {version} is already tagged as {tag} on another commit. Registries refuse the same version twice, so choose the next number.")
                break
    return version


def predict_npm(root, data):
    """The exact list of files that npm would pack, or a reason why only npm can tell."""
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    files = data.get("files")
    if not isinstance(files, list):
        return None, "without a `files` list, npm decides from .npmignore and .gitignore"
    if any(s in scripts for s in ("prepack", "prepare", "prepublishOnly", "prepublish")):
        return None, "a prepack, prepare, or prepublishOnly script creates files first"
    if data.get("bundleDependencies") or data.get("bundledDependencies"):
        return None, "it bundles dependencies"
    wanted = set()
    for entry in files:
        entry = str(entry)
        if re.search(r"[*?!{}\[\]()\\]", entry):
            return None, f"`files` has the pattern {entry}"
        path = root / entry.lstrip("/")
        if path.is_symlink():
            return None, f"{entry} is a link"
        if path.is_file():
            wanted.add(path)
        for child in sorted(path.rglob("*")) if path.is_dir() else ():
            if child.name in (".npmignore", ".gitignore"):
                return None, f"{child.relative_to(root).as_posix()} changes what is packed"
            if child.is_symlink():
                return None, "it contains links"
            if child.name == "node_modules":
                return None, f"{child.relative_to(root).as_posix()} is inside a listed folder, and npm packs it"
            relative = child.relative_to(root).as_posix()
            if child.is_file() and not re.search(r"(^|/)(\.git|\.svn|\.hg|CVS|node_modules|\.DS_Store|\._[^/]*)(/|$)|(^|/)(\.npmrc|npm-debug\.log)$|\.orig$|(^|/)\.[^/]*\.swp$", relative):
                wanted.add(child)
    for child in root.iterdir():
        if child.is_file() and re.fullmatch(r"package\.json|(readme|copying|licen[cs]e)(\..*[^~$])?", child.name, re.I):
            wanted.add(child)
    commands = data.get("bin")
    required = [data.get("main"), data.get("browser"), *(commands.values() if isinstance(commands, dict) else [commands])]
    for name in required:
        if isinstance(name, str) and (root / name).is_file():
            wanted.add(root / name)
    return sorted({p.resolve().relative_to(root).as_posix() for p in wanted}), None


def check_action(root, file, report):
    """action.yml: people run the files of the tagged commit, so what is not committed does not exist for them."""
    try:
        data = apei_yaml.load(read_text(file) or "")
        runs = data.get("runs") if isinstance(data, dict) else None
    except (apei_yaml.YamlError, RecursionError) as error:
        report.skip(file.name, f"not valid YAML ({error})")
        return
    if not isinstance(runs, dict):
        report.add("HIGH", "missing-entry", file.name, 0, "There is no `runs:` block, so GitHub cannot start this action.")
        return
    wanted = [(key, runs.get(key)) for key in ("main", "pre", "post")]
    if str(runs.get("image") or "").strip() and not str(runs["image"]).startswith("docker://"):
        wanted.append(("image", runs["image"]))
    for step in runs.get("steps") if isinstance(runs.get("steps"), list) else ():
        text = str(step.get("run") or "") if isinstance(step, dict) else ""
        wanted += [("run", name) for name in re.findall(r"(?:\$\{?GITHUB_ACTION_PATH\}?|\$\{\{\s*github\.action_path\s*\}\})/([\w./-]+\.\w+)", text)]
    tracked = git(root, "ls-files", "-z", "--", ".")
    newest = [t for t in (git(root, "tag", "--sort=-creatordate") or "").split("\n") if t][:3]
    for key, name in wanted:
        name = str(name or "").strip().removeprefix("./")
        if not name or "$" in name:
            continue
        released = next((t for t in newest if git(root, "cat-file", "-e", f"{t}:./{name}") is not None), None)
        if released and (tracked is None or name not in tracked.split("\0")):
            report.note(f"{file.name}: `{key}` needs {name}, which is not in git here but is in {released}. Your release step adds it, so check the tagged commit too.")
        elif not (root / name).is_file():
            report.add("HIGH", "missing-entry", file.name, 0, f"`{key}` needs {name}, which does not exist here. Build it and commit it: GitHub runs what is in the tagged commit and builds nothing.")
        elif tracked is not None and name not in tracked.split("\0"):
            report.add("HIGH", "missing-entry", file.name, 0, f"`{key}` needs {name}, which is not in git (ignored or new). GitHub runs what is in the tagged commit, so commit it.")


def check_repository(root, report):
    """An action or a plugin has no archive: every tracked file at the tag is what people get."""
    tracked = [n for n in (git(root, "ls-files", "-z", "--", ".") or "").split("\0") if n and (root / n).is_file() and not (root / n).is_symlink()]
    if not tracked:
        report.skip("the files that people get", "nothing is in git yet, and an action or a plugin is installed from the repository")
        return
    inspect(read_files("the repository", "repository", root, tracked[:FILE_LIMIT]), report)


def check_folder(root, report):
    version = check_versions(root, report)
    check_named_tags(root, version, report)
    npm = root / "package.json"
    known = version is not None
    action = next((root / n for n in ("action.yml", "action.yaml") if (root / n).is_file()), None)
    if action:
        known = True
        check_action(root, action, report)
    if action or (root / ".claude-plugin").is_dir():
        known = True
        check_repository(root, report)
    if (root / ".claude-plugin").is_dir():
        report.note("Claude Code plugin: `claude plugin validate . --strict` checks the manifest itself. `claude plugin tag --push` creates and pushes <plugin name>--v<version>.")
    if npm.is_file():
        known = True
        try:
            data = json.loads(read_text(npm) or "")
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            report.skip("package.json", "not valid JSON")
        elif data.get("private") is True:
            report.note("package.json is private, so npm refuses to publish it. Its contents were not checked.")
        else:
            gone = [str(f) for f in data.get("files") or [] if not re.search(r"[*?!{}\[\]()]", str(f)) and not (root / str(f).lstrip("/")).exists()]
            if gone:
                report.add("MEDIUM", "missing-files-entry", "package.json", 0, f"`files` lists {some(gone)}, which does not exist. If the build creates it, build first; otherwise npm packs without it and says nothing.")
            names, reason = (None, "the project is not built yet") if gone else predict_npm(root, data)
            if names is None:
                report.skip("npm package contents", f"{reason}. Build the project, run `npm pack --dry-run --json --ignore-scripts`, and pipe the output into this script with -")
            else:
                inspect(read_files("npm package", "npm", root, names), report)
    if any((root / n).is_file() for n in ("pyproject.toml", "setup.py", "setup.cfg")):
        known = True
        built = sorted([*root.glob("dist/*.whl"), *root.glob("dist/*.tar.gz")])
        if not npm.is_file() or built:
            report.skip("Python package contents", (f"dist/ has built packages; pass them, for example dist/{built[0].name}" if built else "only the build decides them. Build into an empty folder (`python3 -m build` or `uv build`) and pass dist/*.whl and dist/*.tar.gz"))
    if (root / "Cargo.toml").is_file():
        known = True
        report.skip("crate contents", "run `cargo package`, which publishes nothing, and pass the .crate file from target/package. `cargo package --list` shows the names only")
    if not known:
        report.skip(str(root), "no package manifest here. Pass built packages, or a folder with --as-package")
    else:
        report.checked += 1


def read_npm_list(text, root, report):
    """Packages from the output of `npm pack --dry-run --json`."""
    start = min((i for i in (text.find("["), text.find("{")) if i >= 0), default=-1)
    try:
        data = json.loads(text[start:]) if start >= 0 else None
    except (ValueError, RecursionError):
        data = None
    items = data if isinstance(data, list) else [data] if isinstance(data, dict) and "files" in data else list(data.values()) if isinstance(data, dict) else []
    items = [i for i in items if isinstance(i, dict) and isinstance(i.get("files"), list)]
    if not items:
        report.skip("the list", "not the output of `npm pack --dry-run --json`")
        return
    for item in items:
        names = [f["path"] for f in item["files"] if isinstance(f, dict) and isinstance(f.get("path"), str) and ".." not in f["path"].split("/")]
        own = json.loads(read_text(root / "package.json") or "{}")
        if not isinstance(own, dict) or own.get("name") != item.get("name"):
            report.skip(str(item.get("name")), "its files are not in this folder. Run this script in the folder of the package, or pass --root")
            continue
        inspect(read_files(f"{item.get('name')}@{item.get('version')}", "npm", root, names), report)


def inspect(package, report):
    report.checked += 1
    check_contents(package, report)
    if package.kind == "npm":
        check_npm(package, report)
    elif package.kind in ("wheel", "sdist"):
        check_python(package, report)
    report.note(f"{package.label}: {len(package.sizes)} files, {size_text(sum(package.sizes.values()))} unpacked.")


def main():
    parser = argparse.ArgumentParser(description="Check what a package would publish: secrets, leftovers, missing files, and versions that disagree.")
    parser.add_argument("paths", nargs="*", default=["."], help="built packages, a project folder, or - for the JSON of `npm pack --dry-run --json` (default: .)")
    parser.add_argument("--as-package", metavar="DIR", action="append", default=[], help="treat every file in this folder as published")
    parser.add_argument("--root", default=".", help="with -: the folder of the package (default: here)")
    add_arguments(parser)
    args = parser.parse_args()
    report = Report("release-check", "item")
    for name in args.paths if args.paths != ["."] or not args.as_package else []:
        path = Path(name)
        if name == "-":
            read_npm_list(sys.stdin.read(), Path(args.root).resolve(), report)
        elif path.is_dir():
            check_folder(path.resolve(), report)
        elif path.suffix == ".json" and path.is_file():
            read_npm_list(read_text(path) or "", Path(args.root).resolve(), report)
        elif path.is_file():
            try:
                inspect(read_archive(path), report)
            except Unreadable as reason:
                report.skip(name, str(reason))
        else:
            report.skip(name, "does not exist")
    for name in args.as_package:
        folder = Path(name).resolve()
        names = [p.relative_to(folder).as_posix() for p in sorted(folder.rglob("*")) if p.is_file()] if folder.is_dir() else []
        if names:
            inspect(read_files(name, "folder", folder, names), report)
        else:
            report.skip(name, "is not a folder with files")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
