#!/usr/bin/env python3
"""Asks the package registry whether declared dependencies are real.

Language models invent plausible package names, and attackers register them. This script
looks each name up on npm, PyPI, or crates.io and reports packages that do not exist,
versions that were never published, very new packages, names one typo away from a popular
package, deprecated or yanked releases, and npm install scripts.

    check_deps.py                        every manifest under the current directory
    check_deps.py --base main            only dependencies added or changed since main
    check_deps.py npm:left-pad pypi:requests==2.32.3 crates:serde
    check_deps.py --list                 show what would be looked up; no network

Privacy: package names are sent to the public registries. Never sent from a manifest: names that
another manifest in the same repository defines (workspace packages), and names under a scope that
.npmrc maps to another registry. Add more with --private 'pattern*'.
Exit code: 0 = no problem, 1 = HIGH finding, 2 = something, or everything, could not be checked.
Standard library only (Python 3.11+ reads TOML manifests).
"""

import argparse
import concurrent.futures
import datetime
import fnmatch
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    import tomllib
except ImportError:
    tomllib = None

HIGH, MEDIUM = "HIGH", "MEDIUM"
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "env", "dist", "build", "target", "vendor", "__pycache__", ".next", ".tox", "site-packages"}
AGENT = {"User-Agent": "dependency-check-script", "Accept": "application/json"}

POPULAR = {
    "npm": "react react-dom next vue svelte express fastify koa axios lodash typescript eslint prettier vite vitest jest webpack rollup esbuild zod chalk commander dotenv uuid moment dayjs mongoose prisma drizzle-orm redis ioredis socket.io passport jsonwebtoken bcrypt cors helmet nodemon playwright puppeteer cypress tailwindcss postcss autoprefixer styled-components framer-motion redux zustand graphql rxjs sharp stripe openai yargs inquirer semver debug request cheerio jquery three d3 storybook turbo electron cross-env".split(),
    "pypi": "requests numpy pandas scipy matplotlib flask django fastapi pydantic sqlalchemy pytest boto3 botocore urllib3 httpx aiohttp celery redis pillow scikit-learn tensorflow torch transformers openai anthropic langchain beautifulsoup4 lxml selenium playwright cryptography pyyaml jinja2 click typer rich uvicorn gunicorn psycopg2 psycopg alembic black ruff mypy setuptools wheel tqdm python-dotenv opencv-python colorama paramiko".split(),
    "crates": "serde serde_json tokio reqwest clap anyhow thiserror rand regex axum actix-web hyper tracing tracing-subscriber chrono uuid sqlx diesel rayon itertools futures bytes base64 log env_logger once_cell".split(),
}


class Dep:
    def __init__(self, ecosystem, name, spec="", source=""):
        self.ecosystem, self.name, self.spec, self.source = ecosystem, name, spec or "", source

    def key(self):
        return (self.ecosystem, self.name, self.spec)

    def __str__(self):
        return f"{self.ecosystem}:{self.name}" + (f"@{self.spec}" if self.spec else "")


# --- Manifests ---------------------------------------------------------------

def parse_package_json(text, source):
    data = json.loads(text)
    found = []
    for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        for name, spec in (data.get(section) or {}).items():
            if not isinstance(spec, str) or re.match(r"(?!npm:)[a-z][a-z0-9+.-]*:|git@|[\w-]+/[\w.-]+(#|$)|\.{0,2}/", spec):
                continue
            alias = re.match(r"npm:((?:@[^/]+/)?[^@]+)(?:@(.+))?$", spec)
            found.append(Dep("npm", alias.group(1), alias.group(2), source) if alias else Dep("npm", name, spec, source))
    return found


REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*([^;#]*)")


def parse_requirement(line, source):
    if not line.strip() or line.lstrip().startswith(("#", "-", ".", "/")) or "://" in line or " @ " in line:
        return []
    match = REQUIREMENT.match(line)
    return [Dep("pypi", match.group(1), match.group(2).strip().strip("()"), source)] if match else []


def parse_requirements(text, source):
    return [dep for line in text.replace("\\\n", " ").splitlines() for dep in parse_requirement(re.sub(r"\s--hash.*", "", line), source)]


def load_toml(text, source):
    if tomllib is None:
        raise RuntimeError(f"{source}: reading TOML needs Python 3.11 or newer")
    return tomllib.loads(text)


def parse_pyproject(text, source):
    data = load_toml(text, source)
    project = data.get("project", {})
    lines = list(project.get("dependencies", []))
    for group in project.get("optional-dependencies", {}).values():
        lines += group
    for group in data.get("dependency-groups", {}).values():
        lines += [item for item in group if isinstance(item, str)]
    lines += data.get("build-system", {}).get("requires", [])
    local = {re.sub(r"[-_.]+", "-", name).lower() for name in data.get("tool", {}).get("uv", {}).get("sources", {})}
    found = [dep for line in lines for dep in parse_requirement(line, source) if re.sub(r"[-_.]+", "-", dep.name).lower() not in local]
    poetry = data.get("tool", {}).get("poetry", {})
    tables = [poetry.get("dependencies", {}), poetry.get("dev-dependencies", {})]
    tables += [group.get("dependencies", {}) for group in poetry.get("group", {}).values()]
    for table in tables:
        for name, spec in table.items():
            if name.lower() == "python" or isinstance(spec, dict) and not spec.get("version"):
                continue
            found.append(Dep("pypi", name, "" if not isinstance(spec, str) else (f"=={spec}" if re.match(r"\d", spec) else ""), source))
    return found


def parse_cargo(text, source):
    data = load_toml(text, source)
    tables = [data.get(key, {}) for key in ("dependencies", "dev-dependencies", "build-dependencies")]
    tables.append(data.get("workspace", {}).get("dependencies", {}))
    for target in data.get("target", {}).values():
        tables += [target.get(key, {}) for key in ("dependencies", "dev-dependencies", "build-dependencies")]
    found = []
    for table in tables:
        for name, spec in table.items():
            if isinstance(spec, dict):
                if spec.get("path") or spec.get("git") or spec.get("workspace") or spec.get("registry"):
                    continue
                name, spec = spec.get("package", name), spec.get("version", "")
            found.append(Dep("crates", name, spec, source))
    return found


def parser_for(path):
    name = os.path.basename(path)
    if name == "package.json":
        return parse_package_json
    if name == "pyproject.toml":
        return parse_pyproject
    if name == "Cargo.toml":
        return parse_cargo
    if re.match(r"(.*[-_.])?requirements([-_.].*)?\.(txt|in)$", name):
        return parse_requirements
    return None


# Dependency files this script cannot read. Naming them keeps "nothing found" from looking like a pass.
UNREAD = {"Pipfile", "setup.py", "setup.cfg", "go.mod", "Gemfile", "composer.json", "pom.xml", "build.gradle", "build.gradle.kts",
          "mix.exs", "pubspec.yaml", "Package.swift", "environment.yml", "deno.json"}


def normalized(ecosystem, name):
    return re.sub(r"[-_.]+", "-", name).lower() if ecosystem != "npm" else name


def local_names(root):
    """Names defined by the manifests of this repository, so that workspace packages stay private."""
    top = subprocess.run(["git", "-C", root, "rev-parse", "--show-toplevel"], capture_output=True)
    folder = top.stdout.decode("utf-8", "replace").strip() if top.returncode == 0 else root
    names = set()
    for path in find_manifests(folder):
        kind = os.path.basename(path)
        try:
            with open(os.path.join(folder, path), encoding="utf-8-sig") as handle:
                text = handle.read()
            if kind == "package.json":
                names.add(("npm", json.loads(text).get("name")))
            elif kind == "Cargo.toml":
                names.add(("crates", load_toml(text, path).get("package", {}).get("name")))
            elif kind == "pyproject.toml":
                data = load_toml(text, path)
                names.add(("pypi", data.get("project", {}).get("name")))
                names.add(("pypi", data.get("tool", {}).get("poetry", {}).get("name")))
        except (ValueError, OSError, RuntimeError, AttributeError):
            pass  # collect() reports manifests that cannot be read
    return {(ecosystem, normalized(ecosystem, name)) for ecosystem, name in names if isinstance(name, str)}


def unread_manifests(root):
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        found += [os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/") for name in sorted(files) if name in UNREAD]
    return found


def find_manifests(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if parser_for(name):
                yield os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")


def collect(root, base, errors):
    deps = []
    for path in find_manifests(root):
        try:
            with open(os.path.join(root, path), encoding="utf-8-sig") as handle:
                current = parser_for(path)(handle.read(), path)
        except (ValueError, OSError, RuntimeError, AttributeError, TypeError) as error:
            errors.append(f"{path}: {error}")
            continue
        if base:
            shown = subprocess.run(["git", "-C", root, "show", f"{base}:./{path}"], capture_output=True)
            if shown.returncode == 0:
                try:
                    known = {dep.key() for dep in parser_for(path)(shown.stdout.decode("utf-8-sig", "replace"), path)}
                    current = [dep for dep in current if dep.key() not in known]
                except (ValueError, RuntimeError, AttributeError, TypeError):
                    pass
        deps += current
    unique = {}
    for dep in deps:
        unique.setdefault(dep.key(), dep)
    return list(unique.values())


def private_patterns(root):
    patterns = []
    for path in (os.path.join(root, ".npmrc"), os.path.expanduser("~/.npmrc")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    match = re.match(r"\s*(@[^:\s]+):registry\s*=\s*(\S+)", line)
                    if match and "registry.npmjs.org" not in match.group(2):
                        patterns.append(match.group(1) + "/*")
        except OSError:
            pass
    return patterns


# --- Registries --------------------------------------------------------------

def fetch(url, timeout=20):
    """Returns parsed JSON, or None for a definite 404. Anything else raises."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def exact_version(ecosystem, spec):
    pattern = {"npm": r"^=?v?(\d+\.\d+\.\d+[\w.+-]*)$", "pypi": r"^={2,3}\s*([\w.!+-]+)$", "crates": r"^=\s*(\d+\.\d+\.\d+[\w.+-]*)$"}[ecosystem]
    match = re.match(pattern, spec.strip())
    return match.group(1) if match else None


def lookup_npm(dep):
    data = fetch("https://registry.npmjs.org/" + urllib.parse.quote(dep.name, safe="@"))
    if data is None:
        return None
    versions = data.get("versions") or {}
    if not versions:
        return {"unpublished": True}
    wanted = exact_version("npm", dep.spec)
    chosen = versions.get(wanted or (data.get("dist-tags") or {}).get("latest"), {})
    scripts = chosen.get("scripts") or {}
    return {
        "created": (data.get("time") or {}).get("created"),
        "releases": len(versions),
        "missing_version": wanted if wanted and wanted not in versions else None,
        "deprecated": chosen.get("deprecated") if isinstance(chosen.get("deprecated"), str) else None,
        "install_scripts": [name for name in ("preinstall", "install", "postinstall") if name in scripts],
        "security_placeholder": any(version.endswith("-security") for version in versions) and len(versions) <= 2,
    }


def lookup_pypi(dep):
    data = fetch(f"https://pypi.org/pypi/{urllib.parse.quote(dep.name)}/json")
    if data is None:
        return None
    releases = data.get("releases") or {}
    uploads = [f["upload_time_iso_8601"] for files in releases.values() for f in files if f.get("upload_time_iso_8601")]
    wanted = exact_version("pypi", dep.spec)
    if wanted and "*" in dep.spec:
        wanted = None
    normalize = lambda v: re.sub(r"(\.0)+$", "", v.lower().lstrip("v"))
    match = next((v for v in releases if wanted and normalize(v) == normalize(wanted)), None)
    files = releases.get(match or (data.get("info") or {}).get("version"), [])
    return {
        "created": min(uploads) if uploads else None,
        "releases": len(releases),
        "missing_version": wanted if wanted and match is None else None,
        "deprecated": "this release was yanked" if files and all(f.get("yanked") for f in files) else None,
    }


def lookup_crates(dep):
    data = fetch(f"https://crates.io/api/v1/crates/{urllib.parse.quote(dep.name)}")
    if data is None:
        return None
    versions = {v["num"]: v for v in data.get("versions", [])}
    wanted = exact_version("crates", dep.spec)
    return {
        "created": data["crate"].get("created_at"),
        "releases": len(versions),
        "missing_version": wanted if wanted and wanted not in versions else None,
        "deprecated": "this release was yanked" if wanted and versions.get(wanted, {}).get("yanked") else None,
    }


LOOKUP = {"npm": lookup_npm, "pypi": lookup_pypi, "crates": lookup_crates}


def one_edit_apart(a, b):
    """True for one insertion, deletion, substitution, or adjacent swap."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:] or a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]
    return a[i:] == b[i + 1:]


def lookalike(dep):
    squash = lambda n: re.sub(r"[-_.]", "", n.lower())
    name = dep.name.lower()
    popular = POPULAR[dep.ecosystem]
    if name in popular or dep.ecosystem != "npm" and name.replace("_", "-") in popular:
        return None
    for known in popular:
        if squash(name) == squash(known) and dep.ecosystem == "npm" or len(known) >= 5 and one_edit_apart(name, known):
            return known
    return None


def established(info, age_days):
    """Old and often released, like preact next to react: a neighbour, not an impostor."""
    return age_days is not None and age_days >= 3 * 365 and info.get("releases", 0) >= 8


def judge(dep, info, max_age_days, now):
    out = []
    if info is None:
        return [(HIGH, "not-found", "does not exist on the registry; the name may be invented, and anyone could register it")]
    if info.get("unpublished"):
        return [(HIGH, "unpublished", "every version was removed from the registry")]
    if info.get("security_placeholder"):
        out.append((HIGH, "removed-malware", "the registry replaced this package with a security placeholder"))
    if info.get("missing_version"):
        out.append((HIGH, "version-not-found", f"version {info['missing_version']} was never published"))
    near, young = lookalike(dep), None
    if info.get("created"):
        created = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", info["created"]).replace("Z", "+00:00"))
        young = (now - created).days
    if near and not established(info, young):
        fresh = young is not None and young < 365
        out.append((HIGH if fresh else MEDIUM, "lookalike", f"one typo away from the popular package {near}" + (f" and only {young} days old" if fresh else "")))
    if young is not None and young < max_age_days:
        out.append((MEDIUM, "new-package", f"first published {young} day(s) ago with {info['releases']} release(s)"))
    if info.get("deprecated"):
        out.append((MEDIUM, "deprecated", " ".join(info["deprecated"].split())[:160]))
    if info.get("install_scripts"):
        out.append((MEDIUM, "install-script", f"runs code at install time ({', '.join(info['install_scripts'])})"))
    return out


def parse_argument(text):
    match = re.match(r"(npm|pypi|crates):((?:@[^/]+/)?[^@=<>~!\s\[]+)(?:\[[^\]]*\])?@?(.*)$", text)
    if not match:
        raise argparse.ArgumentTypeError(f"'{text}' is not npm:<name>, pypi:<name>, or crates:<name>")
    ecosystem, name, spec = match.groups()
    if spec[:1].isdigit():  # "crates:serde@1.0.0" asks about that version, not a compatible one
        spec = {"npm": "", "pypi": "==", "crates": "="}[ecosystem] + spec
    return Dep(ecosystem, name, spec, "command line")


def main():
    parser = argparse.ArgumentParser(description="Check that declared dependencies exist and look legitimate.")
    parser.add_argument("packages", nargs="*", type=parse_argument, help="npm:<name>[@version], pypi:<name>[==version], crates:<name>")
    parser.add_argument("--root", default=".", help="directory to search for manifests")
    parser.add_argument("--base", help="only check dependencies added or changed since this git ref")
    parser.add_argument("--private", action="append", default=[], metavar="PATTERN", help="never send names matching this pattern")
    parser.add_argument("--new-days", type=int, default=30, help="report packages younger than this (default 30)")
    parser.add_argument("--list", action="store_true", help="print the names that would be looked up and exit")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    errors = []
    if not args.packages and not os.path.isdir(args.root):
        print(f"error: {args.root} is not a directory", file=sys.stderr)
        return 2
    if args.base and subprocess.run(["git", "-C", args.root, "rev-parse", "--verify", "--quiet", args.base + "^{commit}"], capture_output=True).returncode:
        print(f"error: '{args.base}' is not a commit in this repository", file=sys.stderr)
        return 2
    deps = args.packages or collect(args.root, args.base, errors)
    unread = [] if args.packages else unread_manifests(args.root)
    if not args.packages and not args.base and not next(find_manifests(args.root), None):
        print("nothing was checked: no package.json, requirements file, pyproject.toml, or Cargo.toml found"
              + (f"; cannot read {', '.join(unread[:5])}" if unread else ""), file=sys.stderr)
        return 2
    patterns = args.private + private_patterns(args.root)
    local = set() if args.packages else local_names(args.root)
    skipped = [d for d in deps if (d.ecosystem, normalized(d.ecosystem, d.name)) in local or any(fnmatch.fnmatch(d.name, p) for p in patterns)]
    deps = [d for d in deps if d not in skipped]

    if args.list:
        for dep in deps:
            print(f"{dep}  ({dep.source})")
        print(f"{len(deps)} name(s) would be sent to public registries; {len(skipped)} private or local name(s) skipped")
        return 2 if errors else 0

    findings, unchecked = [], []
    now = datetime.datetime.now(datetime.timezone.utc)

    def check(dep):
        try:
            return dep, LOOKUP[dep.ecosystem](dep), None
        except Exception as error:  # a registry problem must be reported, never read as "fine"
            return dep, None, f"{type(error).__name__}: {error}"

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for dep, info, error in pool.map(check, deps):
            if error:
                unchecked.append({"package": str(dep), "error": error})
                continue
            for severity, rule, message in judge(dep, info, args.new_days, now):
                findings.append({"severity": severity, "rule": rule, "package": str(dep), "source": dep.source, "message": message})

    findings.sort(key=lambda f: (f["severity"] != HIGH, f["package"]))
    high = sum(1 for f in findings if f["severity"] == HIGH)
    code = 1 if high else 2 if unchecked or errors else 0
    if args.json:
        print(json.dumps({"checked": len(deps) - len(unchecked), "findings": findings, "unchecked": unchecked, "private_skipped": len(skipped), "errors": errors, "not_read": unread}, indent=2))
        return code
    for item in findings:
        print(f"{item['severity']:<6} {item['package']}  [{item['rule']}] {item['message']}  ({item['source']})")
    for item in unchecked:
        print(f"UNKNOWN {item['package']}  could not be checked: {item['error']}")
    for error in errors:
        print(f"UNREAD {error}")
    if unread:
        print(f"NOT READ (unsupported format): {', '.join(unread[:10])}" + (f" and {len(unread) - 10} more" if len(unread) > 10 else ""))
    print(f"{len(deps) - len(unchecked)} package(s) checked: {high} high, {len(findings) - high} medium; {len(unchecked)} unknown, {len(skipped)} private or local skipped")
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
