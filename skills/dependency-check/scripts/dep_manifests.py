"""Reads dependency manifests for check_deps.py: which names a project declares, where, and which of
them belong to a private registry and must not be sent anywhere.

A parser takes (text, path) and returns a list of Dep. It raises ValueError, RuntimeError, or a similar
error when the file cannot be read, and the caller reports that. Standard library only.
"""

import ast
import configparser
import fnmatch
import json
import os
import re
import subprocess
import warnings
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import apei_yaml
from apei_report import read_text, walk

try:
    import tomllib
except ImportError:
    tomllib = None

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "env", "dist", "build", "target", "vendor", "__pycache__", ".next", ".tox",
             "site-packages", ".gradle", "bower_components", "Pods", ".dart_tool", "deps", "_build"}
PARSE_ERRORS = (ValueError, OSError, RuntimeError, AttributeError, TypeError, KeyError, RecursionError, SyntaxError, configparser.Error)


class Dep:
    """One declared dependency. `private` says why its name must never be sent. `held` says why it is not
    known whether the name is private. `others` names public registries that may also serve it."""

    def __init__(self, ecosystem, name, spec="", source="", private="", held="", others=""):
        self.ecosystem, self.name, self.spec, self.source = ecosystem, name, (spec or "").strip(), source
        self.private, self.held, self.others = private, held, others

    def key(self):
        return (self.ecosystem, self.name, self.spec)

    def __str__(self):
        return f"{self.ecosystem}:{self.name}" + (f"@{self.spec}" if self.spec else "")


def normalized(ecosystem, name):
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", name).lower()
    if ecosystem == "crates":
        return name.replace("_", "-").lower()
    return name.lower() if ecosystem in ("nuget", "composer") else name


# --- Which hosts are public ----------------------------------------------------

# The default registry and its mirrors. A private name cannot be on them.
DEFAULT_HOSTS = {
    "npm": ("registry.npmjs.org", "registry.yarnpkg.com", "registry.npmmirror.com"),
    "pypi": ("pypi.org", "pypi.python.org", "files.pythonhosted.org", "pypi.tuna.tsinghua.edu.cn", "mirrors.aliyun.com"),
    "crates": ("index.crates.io", "crates.io", "github.com/rust-lang/crates.io-index", "rsproxy.cn"),
    "gem": ("rubygems.org", "index.rubygems.org", "gems.ruby-china.com"),
    "composer": ("packagist.org", "repo.packagist.org"),
    "nuget": ("api.nuget.org", "nuget.org", "www.nuget.org"),
    "maven": ("repo1.maven.org", "repo.maven.apache.org", "maven.aliyun.com"),
    "go": ("proxy.golang.org", "goproxy.io", "goproxy.cn"),
    "pub": ("pub.dev", "pub.dartlang.org"),
    "hex": ("hex.pm", "repo.hex.pm"),
}
# Public, but with packages of their own. A name that the default registry lacks may be there.
OTHER_HOSTS = {
    "pypi": ("test.pypi.org", "download.pytorch.org", "data.pyg.org"),
    "composer": ("wpackagist.org", "packages.drupal.org", "asset-packagist.org"),
    "nuget": ("pkgs.dev.azure.com/dnceng/public",),
    "maven": ("maven.google.com", "dl.google.com", "plugins.gradle.org", "jitpack.io", "jcenter.bintray.com", "oss.sonatype.org",
              "s01.oss.sonatype.org", "central.sonatype.com", "repo.spring.io", "packages.confluent.io", "repository.apache.org",
              "repository.jboss.org", "packages.jetbrains.team", "maven.pkg.jetbrains.space", "cache-redirector.jetbrains.com",
              "www.jetbrains.com", "maven.fabricmc.net", "maven.minecraftforge.net", "maven.neoforged.net", "repo.papermc.io",
              "hub.spigotmc.org"),
}


def host_kind(ecosystem, url):
    """"default", "other", or "private" for the address of a registry."""
    match = re.match(r"(?:sparse\+|registry\+)?https?://(?:[^@/]*@)?([^/:?#]+)(?::\d+)?([^?#]*)", url.strip())
    if not match:
        return "private"
    address = match.group(1).lower() + match.group(2)
    listed = lambda hosts: any(address == host or address.startswith(host + "/") for host in hosts)
    return "default" if listed(DEFAULT_HOSTS[ecosystem]) else "other" if listed(OTHER_HOSTS.get(ecosystem, ())) else "private"


def shown_host(url):
    """The host only: a registry address can carry a user name and a password."""
    match = re.match(r"(?:sparse\+|registry\+)?https?://(?:[^@/]*@)?([^/:?#]+)", url.strip())
    return match.group(1) if match else "a local or unknown feed"


def mark(deps, ecosystem, urls, where):
    """Applies registry addresses that hold for a whole file."""
    kinds = [(host_kind(ecosystem, url), shown_host(url)) for url in urls if url]
    private = next((host for kind, host in kinds if kind == "private"), None)
    others = ", ".join(sorted({host for kind, host in kinds if kind == "other"}))
    for dep in deps:
        if dep.ecosystem == ecosystem and not dep.private:
            if private:
                dep.held = dep.held or f"{where} names the registry {private}"
            dep.others = dep.others or others
    return deps


# --- Small helpers -------------------------------------------------------------

def strip_comments(text, line="#", block=None):
    """Removes comments, keeps strings and line breaks. `line` and `block` are the comment markers."""
    parts = [r'"(?:\\.|[^"\\\n])*"', r"'(?:\\.|[^'\\\n])*'"]
    comments = [re.escape(line) + r"[^\n]*"] if line else []
    if block:
        comments.insert(0, re.escape(block[0]) + r"[\s\S]*?(?:" + re.escape(block[1]) + r"|\Z)")
    pattern = re.compile(f"({'|'.join(parts)})|({'|'.join(comments)})")
    return pattern.sub(lambda m: m.group(1) if m.group(1) is not None else "\n" * m.group(2).count("\n"), text)


def load_toml(text, source):
    if tomllib is None:
        raise RuntimeError(f"{source}: reading TOML needs Python 3.11 or newer")
    return tomllib.loads(text)


def load_xml(text):
    if re.search(r"<!(?:DOCTYPE|ENTITY)", text):
        raise ValueError("the file declares a DTD, which this script does not read")
    root = ElementTree.fromstring(text.lstrip("\ufeff"))
    for element in root.iter():
        if isinstance(element.tag, str):
            element.tag = element.tag.rsplit("}", 1)[-1]
    return root


def table(value):
    return value if isinstance(value, dict) else {}


# --- npm -----------------------------------------------------------------------

NOT_NPM = re.compile(r"(?!npm:)[a-z][a-z0-9+.-]*:|git@|[\w-]+/[\w.-]+(#|$)|\.{0,2}/|\$|-$")
NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def npm_dep(name, spec, source):
    if not isinstance(spec, str) or NOT_NPM.match(spec):
        return []
    alias = re.match(r"npm:((?:@[^/]+/)?[^@]+)(?:@(.+))?$", spec)
    if spec.startswith("npm:") and not alias:  # yarn writes "npm:^1.2.3"
        spec = spec[4:]
    elif alias and re.match(r"[\^~<>=v]*\d", alias.group(1)):
        spec, alias = alias.group(1), None
    return [Dep("npm", alias.group(1), alias.group(2), source) if alias else Dep("npm", name, spec, source)]


def forced_versions(entries, source):
    """`overrides` (npm, pnpm) and `resolutions` (yarn): the last package in the key is the one that is replaced."""
    found = []
    for key, value in table(entries).items():
        last = re.search(r"(?:^|[>/])\s*((?:@[^/@>\s]+/)?[^/@>\s]+)(?:@[^/>]*(?:/[^>]*)?)?$", key)
        if key == "." or not last:
            continue
        if isinstance(value, dict):
            found += npm_dep(last.group(1), value["."], source) if "." in value else []
            found += forced_versions(value, source)
        elif last.group(1) != "**":
            found += npm_dep(last.group(1), value, source)
    return found


def catalogs(data, source):
    groups = [table(data.get("catalog")), *(table(group) for group in table(data.get("catalogs")).values())]
    return [dep for group in groups for name, spec in group.items() for dep in npm_dep(name, spec, source)]


def parse_package_json(text, source):
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("the top level is not an object")
    found = [dep for section in NPM_SECTIONS for name, spec in (data.get(section) or {}).items() for dep in npm_dep(name, spec, source)]
    found += forced_versions(data.get("overrides"), source) + forced_versions(data.get("resolutions"), source)
    found += forced_versions(table(data.get("pnpm")).get("overrides"), source)
    found += catalogs(data, source) + catalogs(table(data.get("workspaces")), source)  # Bun
    return found


def parse_npm_yaml(text, source):
    """pnpm-workspace.yaml and .yarnrc.yml: catalogs, and the overrides that pnpm keeps there."""
    data = table(apei_yaml.load(text))
    return catalogs(data, source) + (forced_versions(data.get("overrides"), source) if source.endswith("workspace.yaml") else [])


def parse_deno(text, source):
    data = json.loads(re.sub(r",(\s*[}\]])", r"\1", strip_comments(text, "//", ("/*", "*/"))))
    found = []
    for spec in table(data.get("imports")).values():
        match = re.match(r"npm:/?((?:@[^/]+/)?[^@/]+)(?:@([^/]+))?", spec) if isinstance(spec, str) else None
        if match:
            found.append(Dep("npm", match.group(1), match.group(2), source))
    return found


# --- Python --------------------------------------------------------------------

REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*([^;#]*)")
INDEX_OPTION = re.compile(r"^[ \t]*(?:-i|--index-url|--extra-index-url|--pypi-url)(?:[ \t]*=[ \t]*|[ \t]+)[\"']?([^\s\"'#]+)", re.M)
INCLUDE = re.compile(r"^[ \t]*(?:-[rc]|--requirement|--constraint)(?:[ \t]*=[ \t]*|[ \t]*)[\"']?([^\s\"'#]+)", re.M)


def parse_requirement(line, source):
    if not line.strip() or line.lstrip().startswith(("#", "-", ".", "/")) or "://" in line or re.search(r"\s@\s", line):
        return []
    match = REQUIREMENT.match(line)
    return [Dep("pypi", match.group(1), match.group(2).strip().strip("()"), source)] if match else []


def parse_requirements(text, source):
    text = re.sub(r"\\\r?\n", " ", text)
    found = [dep for line in text.splitlines() for dep in parse_requirement(re.sub(r"\s--(hash|config-settings|global-option).*", "", line), source)]
    return mark(found, "pypi", INDEX_OPTION.findall(text), source)


def poetry_table(entries, sources, source):
    found = []
    for name, spec in table(entries).items():
        for item in spec if isinstance(spec, list) else [spec]:
            if name.lower() == "python" or isinstance(item, dict) and not item.get("version"):
                continue
            version = item.get("version") if isinstance(item, dict) else item
            dep = Dep("pypi", name, f"=={version}" if isinstance(version, str) and re.match(r"\d[\w.]*$", version) else "", source)
            named = sources.get(item.get("source")) if isinstance(item, dict) else None
            if named and host_kind("pypi", named) == "private":
                dep.private = f"assigned to {shown_host(named)}"
            found.append(dep)
    return found


def uv_indexes(uv):
    """(addresses that hold for every name, {index name: address})"""
    entries = [entry for entry in uv.get("index", []) if isinstance(entry, dict) and isinstance(entry.get("url"), str)]
    general = [entry["url"] for entry in entries if not entry.get("explicit")]
    general += [uv["index-url"]] if isinstance(uv.get("index-url"), str) else []
    general += [url for url in uv.get("extra-index-url", []) if isinstance(url, str)]
    return general, {entry.get("name"): entry["url"] for entry in entries}


def parse_pyproject(text, source):
    data = load_toml(text, source)
    project, tool = table(data.get("project")), table(data.get("tool"))
    lines = list(project.get("dependencies", []))
    for group in [*table(project.get("optional-dependencies")).values(), *table(data.get("dependency-groups")).values(),
                  *table(table(tool.get("pdm")).get("dev-dependencies")).values()]:
        lines += [item for item in group if isinstance(item, str)]
    uv = table(tool.get("uv"))
    lines += [item for item in uv.get("dev-dependencies", []) if isinstance(item, str)]
    lines += table(data.get("build-system")).get("requires", [])
    general, named = uv_indexes(uv)
    found = [dep for line in lines for dep in parse_requirement(line, source)]
    pinned = {normalized("pypi", name): value for name, value in table(uv.get("sources")).items()}
    keep = []
    for dep in found:
        entries = pinned.get(normalized("pypi", dep.name))
        for entry in entries if isinstance(entries, list) else [entries]:
            if isinstance(entry, dict) and "index" not in entry:
                break  # a path, a git repository, or a workspace member
            if isinstance(entry, dict) and host_kind("pypi", named.get(entry["index"], "?")) == "private":
                dep.private = "assigned to a private index in [tool.uv.sources]"
        else:
            keep.append(dep)
    poetry = table(tool.get("poetry"))
    sources = {entry.get("name"): entry.get("url", "") for entry in poetry.get("source", [])}
    general += [entry.get("url", "") for entry in poetry.get("source", []) if entry.get("priority") != "explicit"]
    general += [entry.get("url", "") for entry in table(tool.get("pdm")).get("source", [])]
    tables = [poetry.get("dependencies"), poetry.get("dev-dependencies")]
    tables += [table(group).get("dependencies") for group in table(poetry.get("group")).values()]
    for entries in tables:
        keep += poetry_table(entries, sources, source)
    return mark(keep, "pypi", general, source)


def parse_pipfile(text, source):
    data = load_toml(text, source)
    sources = {entry.get("name"): entry.get("url", "") for entry in data.get("source", [])}
    found = []
    for section in ("packages", "dev-packages"):
        for name, spec in table(data.get(section)).items():
            if isinstance(spec, dict) and set(spec) & {"path", "file", "git"}:
                continue
            version = spec.get("version", "") if isinstance(spec, dict) else spec
            dep = Dep("pypi", name, "" if version == "*" else version, source)
            if isinstance(spec, dict) and spec.get("index") and host_kind("pypi", sources.get(spec["index"], "?")) == "private":
                dep.private = "assigned to a private index"
            found.append(dep)
    return mark(found, "pypi", sources.values(), source)


def parse_setup_cfg(text, source):
    config = configparser.RawConfigParser()
    config.read_string(text)
    blocks = [config.get("options", key, fallback="") for key in ("install_requires", "setup_requires", "tests_require")]
    blocks += [value for _, value in config.items("options.extras_require")] if config.has_section("options.extras_require") else []
    return [dep for block in blocks for line in block.splitlines() for dep in parse_requirement(line, source)]


def parse_setup_py(text, source):
    """Reads literal lists only. Nothing is executed, so a computed list is reported as not readable."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # an old escape such as "\\." is no news for the reader of this report
        tree = ast.parse(text)
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            values[node.targets[0].id] = node.value

    def literal(node):
        node = values.get(node.id, node) if isinstance(node, ast.Name) else node
        try:
            return ast.literal_eval(node)
        except (ValueError, TypeError):
            raise ValueError("a dependency list in setup.py is computed, not written out") from None

    lines = []
    for call in ast.walk(tree):
        if isinstance(call, ast.Call) and (getattr(call.func, "id", "") == "setup" or getattr(call.func, "attr", "") == "setup"):
            for keyword in call.keywords:
                if keyword.arg in ("install_requires", "setup_requires", "tests_require"):
                    value = literal(keyword.value)
                    lines += [value] if isinstance(value, str) else value
                elif keyword.arg == "extras_require":
                    lines += [item for group in literal(keyword.value).values() for item in ([group] if isinstance(group, str) else group)]
    return [dep for block in lines for line in block.splitlines() for dep in parse_requirement(line, source)]


# --- Rust, Go, Ruby, PHP ---------------------------------------------------------

CARGO_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")


def parse_cargo(text, source):
    data = load_toml(text, source)
    tables = [data.get(key) for key in CARGO_TABLES] + [table(data.get("workspace")).get("dependencies")]
    for target in table(data.get("target")).values():
        tables += [target.get(key) for key in CARGO_TABLES]
    found = []
    for entries in tables:
        for name, spec in table(entries).items():
            private = ""
            if isinstance(spec, dict):
                if spec.get("path") or spec.get("git") or spec.get("workspace"):
                    continue
                if spec.get("registry") or spec.get("registry-index"):
                    private = "assigned to another registry"
                name, spec = spec.get("package", name), spec.get("version", "")
            found.append(Dep("crates", name, spec, source, private=private))
    return found


def parse_go_mod(text, source):
    """Direct requirements only. `// indirect` lines are the transitive tree."""
    found, replaced, block = [], set(), ""
    for line in text.splitlines():
        code, _, comment = line.partition("//")
        words = code.replace("(", " ( ").split()
        if not words:
            continue
        if words[-1] == "(":
            block = words[0]
            continue
        if words[0] == ")":
            block = ""
            continue
        verb, rest = (block, words) if block else (words[0], words[1:])
        if verb == "require" and len(rest) >= 2 and "indirect" not in comment.split():
            found.append(Dep("go", rest[0].strip('"`'), rest[1], source))
        elif verb == "replace" and "=>" in rest:
            left, right = rest[:rest.index("=>")], rest[rest.index("=>") + 1:]
            if left and right:
                replaced.add((left[0], left[1] if len(left) > 1 else ""))
                if len(right) >= 2 and not right[0].startswith((".", "/")):
                    found.append(Dep("go", right[0], right[1], source))
    return [dep for dep in found if not {(dep.name, ""), (dep.name, dep.spec)} & replaced]


GEM = re.compile(r"""^\s*gem\s*\(?\s*["']([^"']+)["']\s*,?(.*)$""")
GEMSPEC = re.compile(r"""\.add_(?:runtime_|development_)?dependency\s*\(?\s*["']([^"']+)["']\s*,?(.*)$""")


def gem_versions(rest):
    """The version strings right after the name, before any option."""
    versions = []
    for part in re.finditer(r"""\s*\[?\s*(?:(["'])([^"']*)\1(?!\s*=>)|(.))\s*\]?\s*,?""", rest):
        if part.group(3) is not None:
            break
        versions.append(part.group(2))
    return ", ".join(versions)


def parse_gemfile(text, source):
    text = re.sub(r",[ \t]*\n\s*", ", ", strip_comments(text))
    custom = "|".join(re.findall(r"git_source\s*\(?\s*:(\w+)", text))
    elsewhere = re.compile(r"\b(git|github|gist|bitbucket|gitlab|path" + (f"|{custom}" if custom else "") + r")\s*(:\s|=>)|:(git|github|path)\s*=>")
    found, blocks, general = [], [], []
    for line in text.splitlines():
        if re.match(r"\s*end\b", line):
            blocks = blocks[:-1]
            continue
        address = re.match(r"""\s*source\s*\(?\s*(?:["']([^"']+)["']|(\S+))""", line)
        opens = re.search(r"\bdo\b(\s*\|[^|]*\|)?\s*$", line) or re.match(r"\s*(if|unless|case|begin|def)\b", line)
        if address and not opens:
            general.append(address.group(1) or address.group(2))
        if opens:
            kind = re.match(r"\s*(path|git|github)\b", line)
            blocks.append(("skip", "") if kind else ("source", address.group(1) or "") if address else ("", ""))
            continue
        match = GEM.match(line) or GEMSPEC.search(line)
        if not match or any(kind == "skip" for kind, _ in blocks) or elsewhere.search(match.group(2)):
            continue
        dep = Dep("gem", match.group(1), gem_versions(match.group(2)), source)
        own = re.search(r"""\bsource(?::\s*|\s*=>\s*)["']([^"']+)["']""", match.group(2))
        address = own.group(1) if own else next((url for kind, url in reversed(blocks) if kind == "source"), None)
        if address is not None and host_kind("gem", address) == "private":
            dep.private = f"assigned to {shown_host(address)}"
        found.append(dep)
    return mark(found, "gem", general, source)


def parse_composer(text, source):
    data = json.loads(text)
    found = [Dep("composer", name, spec if isinstance(spec, str) else "", source)
             for section in ("require", "require-dev") for name, spec in (data.get(section) or {}).items() if "/" in name]
    repositories = data.get("repositories") or []
    general, inline, forks = [], set(), []
    for entry in repositories.values() if isinstance(repositories, dict) else repositories:
        kind, url = (entry.get("type"), str(entry.get("url", ""))) if isinstance(entry, dict) else (None, "")
        if kind == "composer" and isinstance(entry.get("only"), list) and host_kind("composer", url) == "private":
            for dep in found:
                if any(fnmatch.fnmatch(dep.name, pattern) for pattern in entry["only"]):
                    dep.private = f"assigned to {shown_host(url)}"
        elif kind == "composer":
            general.append(url)
        elif kind == "package":
            packages = entry.get("package") or []
            inline |= {item.get("name") for item in (packages if isinstance(packages, list) else [packages])}
        elif kind in ("vcs", "git", "github", "gitlab", "bitbucket", "svn", "hg"):
            forks.append(re.sub(r"\.git$", "", url).replace(":", "/").rstrip("/").lower().split("/"))
    for dep in found:
        vendor, _, name = dep.name.lower().partition("/")
        if any(name == parts[-1] or len(parts) > 1 and vendor == parts[-2] for parts in forks):
            dep.private = "the project takes it from a source repository"
    return mark([dep for dep in found if dep.name not in inline], "composer", general, source)


# --- .NET, Dart, Elixir, JVM -------------------------------------------------------

def msbuild_value(text, properties):
    for _ in range(5):
        text, count = re.subn(r"\$\((\w+)\)", lambda m: properties.get(m.group(1).lower(), m.group(0)), text)
        if not count:
            break
    return "" if "$(" in text else text


def parse_msbuild(text, source):
    root = load_xml(text)
    properties = {child.tag.lower(): (child.text or "").strip() for group in root.iter("PropertyGroup") for child in group}
    found = []
    for tag in ("PackageReference", "PackageVersion", "GlobalPackageReference", "PackageDownload"):
        for node in root.iter(tag):
            names = node.get("Include") or ""
            version = node.get("VersionOverride") or node.get("Version") or node.findtext("Version") or ""
            for name in filter(None, map(str.strip, names.split(";"))):
                if not re.search(r"[$@%]\(", name):
                    found.append(Dep("nuget", name, msbuild_value(version.strip(), properties), source))
    found += [Dep("nuget", node.get("id"), node.get("version"), source) for node in root.iter("package") if node.get("id")]
    urls = [url for key in ("restoresources", "restoreadditionalprojectsources") for url in re.split(r"[;\s]+", properties.get(key, ""))]
    return mark(found, "nuget", [url for url in urls if url and "$(" not in url], source)


def parse_pubspec(text, source):
    data = table(apei_yaml.load(text))
    found = []
    for section in ("dependencies", "dev_dependencies", "dependency_overrides"):
        for name, spec in table(data.get(section)).items():
            private = ""
            if isinstance(spec, dict):
                if "hosted" not in spec and set(spec) & {"sdk", "git", "path"}:
                    continue
                hosted = spec.get("hosted")
                url = hosted.get("url", "") if isinstance(hosted, dict) else hosted if isinstance(hosted, str) and "://" in hosted else "https://pub.dev"
                private = "" if host_kind("pub", url) != "private" else f"assigned to {shown_host(url)}"
                name = hosted.get("name", name) if isinstance(hosted, dict) else name
                spec = spec.get("version")
            found.append(Dep("pub", name, "" if spec in (None, "any") else str(spec), source, private=private))
    return found


def parse_mix(text, source):
    text = strip_comments(text)
    bodies = re.findall(r"^([ \t]*)defp?\s+\w*deps\w*\b[^\n]*\n([\s\S]*?)^\1end\b", text, re.M)
    text = "\n".join(body for _, body in bodies) if bodies else text
    found = []
    for name, rest in re.findall(r"\{\s*:(\w+)\s*,([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", text):
        if re.search(r"\b(git|github|path|in_umbrella):", rest):
            continue
        version = re.match(r'\s*"([^"]*)"', rest)
        if not version and not re.search(r"\b(only|hex|repo|organization|override|runtime):", rest):
            continue
        real = re.search(r'\bhex:\s*(?::(\w+)|"(\w+)")', rest)
        private = "assigned to a private Hex organization or repository" if re.search(r"\b(organization|repo):", rest) else ""
        found.append(Dep("hex", (real.group(1) or real.group(2)) if real else name, version.group(1) if version else "", source, private=private))
    return found


def child_text(node, name):
    child = node.find(name)
    return (child.text or "").strip() if child is not None else ""


def parse_pom(text, source):
    root = load_xml(text)
    parent = root.find("parent")
    group = child_text(root, "groupId") or (child_text(parent, "groupId") if parent is not None else "")
    properties = {"project.groupId": group, "project.artifactId": child_text(root, "artifactId"),
                  "project.version": child_text(root, "version") or (child_text(parent, "version") if parent is not None else "")}
    for block in root.iter("properties"):
        properties.update({child.tag: (child.text or "").strip() for child in block if isinstance(child.tag, str)})

    def value(text):
        for _ in range(5):
            text = re.sub(r"\$\{([^}]+)\}", lambda m: properties.get(m.group(1), m.group(0)), text)
        return text

    found = []
    nodes = [*root.iter("dependency"), *([parent] if parent is not None else []), *(p for p in root.iter("plugin") if child_text(p, "groupId"))]
    for node in nodes:
        name = f"{value(child_text(node, 'groupId'))}:{value(child_text(node, 'artifactId'))}"
        version = value(child_text(node, "version"))
        # lifecycle-mapping exists only inside Eclipse. A snapshot is never on Maven Central.
        if name == "org.eclipse.m2e:lifecycle-mapping" or child_text(node, "scope") == "system":
            continue
        version = "" if version.endswith("-SNAPSHOT") else version
        if "${" not in name and name.strip(":").count(":") == 1:
            found.append(Dep("maven", name, "" if "${" in version else version, source))
    return found


GRADLE_CALL = re.compile(
    r"""\b(?:\w*(?:[iI]mplementation|[aA]pi|[oO]nly|[cC]ompile|[rR]untime|[pP]rocessor|[cC]lasspath|[dD]esugaring)|kapt\w*|ksp\w*|platform|enforcedPlatform)
    \s*\(?\s*(?:(?:enforcedPlatform|platform)\s*\(\s*)?(["'])([\w.-]+):([\w.-]+)(?::([^"':@]*))?(?:[:@][^"']*)?\1""", re.X)
GRADLE_MAP = re.compile(r"""\bgroup\s*[:=]\s*["']([\w.-]+)["']\s*,\s*name\s*[:=]\s*["']([\w.-]+)["'](?:\s*,\s*version\s*[:=]\s*["']([^"']*)["'])?""")


def parse_gradle(text, source):
    text = strip_comments(text, "//", ("/*", "*/"))
    found = [(m.group(2), m.group(3), m.group(4)) for m in GRADLE_CALL.finditer(text)] + GRADLE_MAP.findall(text)
    return [Dep("maven", f"{group}:{name}", "" if "$" in (version or "") else version, source) for group, name, version in found]


def parse_version_catalog(text, source):
    data = load_toml(text, source)
    versions = table(data.get("versions"))
    found = []
    for spec in table(data.get("libraries")).values():
        if isinstance(spec, str):
            group, name, version = (spec.split(":") + ["", ""])[:3]
        else:
            group, name = spec["module"].split(":")[:2] if "module" in spec else (spec["group"], spec["name"])
            version = spec.get("version", "")
            version = versions.get(version["ref"], "") if isinstance(version, dict) and "ref" in version else version
        found.append(Dep("maven", f"{group}:{name}", version if isinstance(version, str) else "", source))
    return found


# --- Which file is which -----------------------------------------------------------

PARSERS = {
    "package.json": parse_package_json, "pnpm-workspace.yaml": parse_npm_yaml, ".yarnrc.yml": parse_npm_yaml,
    "deno.json": parse_deno, "deno.jsonc": parse_deno, "pyproject.toml": parse_pyproject, "Pipfile": parse_pipfile,
    "setup.cfg": parse_setup_cfg, "setup.py": parse_setup_py, "Cargo.toml": parse_cargo, "go.mod": parse_go_mod,
    "Gemfile": parse_gemfile, "gems.rb": parse_gemfile, "composer.json": parse_composer, "pubspec.yaml": parse_pubspec,
    "mix.exs": parse_mix, "pom.xml": parse_pom, "build.gradle": parse_gradle, "build.gradle.kts": parse_gradle,
    "packages.config": parse_msbuild, "Directory.Packages.props": parse_msbuild, "Directory.Build.props": parse_msbuild,
    "Directory.Build.targets": parse_msbuild,
}
# Dependency files this script cannot read. Naming them keeps "nothing found" from looking like a pass.
UNREAD = {"environment.yml", "environment.yaml", "Package.swift", "build.sbt", "Podfile", "Cartfile", "vcpkg.json", "conanfile.txt",
          "conanfile.py", "rebar.config", "deps.edn", "project.clj", "stack.yaml", "Project.toml", "paket.dependencies"}


def parser_for(path):
    name = os.path.basename(path)
    if name in PARSERS:
        return PARSERS[name]
    if re.match(r"(.*[-_.])?(requirements|constraints)([-_.].*)?\.(txt|in)$", name) or re.search(r"(^|/)requirements/[^/]+\.(txt|in)$", path):
        return parse_requirements
    if name.endswith((".csproj", ".fsproj", ".vbproj")):
        return parse_msbuild
    if name.endswith(".versions.toml"):
        return parse_version_catalog
    if name.endswith(".gemspec"):
        return parse_gemfile
    return None


def defined_names(path, text):
    """The packages that this manifest itself defines, as (ecosystem, name)."""
    kind = os.path.basename(path)
    if kind == "package.json":
        names = [("npm", json.loads(text).get("name"))]
    elif kind == "Cargo.toml":
        names = [("crates", table(load_toml(text, path).get("package")).get("name"))]
    elif kind == "pyproject.toml":
        data = load_toml(text, path)
        names = [("pypi", table(data.get("project")).get("name")), ("pypi", table(table(data.get("tool")).get("poetry")).get("name"))]
    elif kind == "setup.cfg":
        names = [("pypi", found) for found in re.findall(r"^name\s*=\s*(\S+)", text, re.M)[:1]]
    elif kind == "setup.py":
        names = [("pypi", found) for found in re.findall(r"""\bname\s*=\s*["']([^"']+)["']""", text)[:1]]
    elif kind == "go.mod":
        names = [("go", found) for found in re.findall(r"^[ \t]*module\s+[\"`]?([^\s\"`]+)", text, re.M)]
    elif kind == "composer.json":
        names = [("composer", json.loads(text).get("name"))]
    elif kind == "pubspec.yaml":
        names = [("pub", found) for found in re.findall(r"^name:\s*[\"']?(\w+)", text, re.M)]
    elif kind == "mix.exs":
        names = [("hex", found) for found in re.findall(r"\bapp:\s*:(\w+)", text)]
    elif kind.endswith(".gemspec"):
        names = [("gem", found) for found in re.findall(r"""\.name\s*=\s*["']([^"']+)["']""", text)]
    elif kind.endswith(("proj", ".props")):
        names = [("nuget", found) for found in re.findall(r"<PackageId>\s*([^<$\s]+)\s*</PackageId>", text)] or [("nuget", Path(path).stem)]
    elif kind == "pom.xml":
        root = load_xml(text)
        group = child_text(root, "groupId") or next((child_text(p, "groupId") for p in root.findall("parent")), "")
        names = [("maven", f"{group}:*")]  # the modules of one build share a group
    elif kind.startswith("build.gradle"):
        names = [("maven", f"{found}:*") for found in re.findall(r"""^[ \t]*group\s*=?\s*["']([\w.-]+)["']""", text, re.M)]
    else:
        names = []
    return {(ecosystem, normalized(ecosystem, name)) for ecosystem, name in names if isinstance(name, str) and name}


# --- The project -------------------------------------------------------------------

class Project:
    """The manifests under `root`, and the registry settings around them."""

    def __init__(self, root, exclude=None):
        self.root = os.path.realpath(root)
        top = subprocess.run(["git", "-C", self.root, "rev-parse", "--show-toplevel"], capture_output=True)
        self.top = os.path.realpath(top.stdout.decode("utf-8", "replace").strip()) if top.returncode == 0 else self.root
        self.exclude = re.compile(exclude) if exclude else None
        self.files = self.listed(self.root)
        self.unread = [path for path in self.files if os.path.basename(path) in UNREAD]
        self.texts = {}
        self.cache = {}

    def listed(self, folder):
        return [path for path in walk(folder) if not SKIP_DIRS.intersection(path.split("/")[:-1])
                and not (self.exclude and folder == self.root and self.exclude.search(path))]

    def read(self, path):
        if path not in self.texts:
            text = read_text(os.path.join(self.root, path))
            if text is None:
                raise ValueError("the file is missing, binary, or too large")
            self.texts[path] = text
        return self.texts[path]

    def manifests(self, errors):
        """{path: parser}, with the files that requirements files include under any name."""
        found = {path: parser for path in self.files if (parser := parser_for(path))}
        queue = [path for path, parser in found.items() if parser is parse_requirements]
        self.groups = {path: {path} for path in queue}
        while queue:
            path = queue.pop()
            try:
                included = INCLUDE.findall(self.read(path))
            except PARSE_ERRORS:
                continue  # reported when the file itself is parsed
            for name in included:
                target = os.path.normpath(os.path.join(os.path.dirname(path), name)).replace(os.sep, "/")
                if "://" in name or not os.path.isfile(os.path.join(self.root, target)):
                    errors.append((path, f"includes {name.split('://')[-1].split('@')[-1]}, which was not read" + ("" if "://" in name else " because it does not exist")))
                    continue
                if self.exclude and self.exclude.search(target):
                    continue
                if target not in found:
                    found[target] = parse_requirements
                    queue.append(target)
                merged = self.groups[path] | self.groups.get(target, {target})
                for member in merged:
                    self.groups[member] = merged
        return found

    def folders(self, path):
        """The folder of a manifest, its parents up to the repository, and the home folder."""
        folder = os.path.dirname(os.path.join(self.root, path))
        while True:
            yield folder
            if folder == self.top or not folder.startswith(self.top):
                break
            folder = os.path.dirname(folder)
        yield os.path.expanduser("~")

    def settings(self, path, names):
        for folder in self.folders(path):
            for name in names:
                full = os.path.join(folder, name)
                if full not in self.cache:
                    self.cache[full] = read_text(full) if os.path.isfile(full) else None
                if self.cache[full]:
                    yield full, self.cache[full]

    def local_names(self):
        """Names defined by the manifests of this repository, so that workspace packages stay private."""
        names = set()
        for path in self.listed(self.top):
            if parser_for(path):
                text = read_text(os.path.join(self.top, path))
                try:
                    names |= defined_names(path, text or "")
                except PARSE_ERRORS:
                    pass  # collect() reports manifests that cannot be read
        return names

    def apply_settings(self, path, deps):
        """Marks what the registry settings outside the manifest say about each name."""
        ecosystems = {dep.ecosystem for dep in deps}
        for ecosystem in ecosystems:
            chosen = [dep for dep in deps if dep.ecosystem == ecosystem]
            rule = SETTINGS.get(ecosystem)
            if rule:
                rule(self, path, chosen)
        return deps


def environment(*names):
    return [(name, value) for name in names if (value := os.environ.get(name, "").strip())]


def npm_settings(project, path, deps):
    scopes, general = {}, [(name, value) for name, value in environment("npm_config_registry", "NPM_CONFIG_REGISTRY", "YARN_NPM_REGISTRY_SERVER")]
    for full, text in project.settings(path, (".npmrc", ".yarnrc", ".yarnrc.yml", "bunfig.toml")):
        where = os.path.basename(full)
        if where == ".yarnrc.yml":
            try:
                data = table(apei_yaml.load(text))
            except apei_yaml.YamlError:
                data = {"npmRegistryServer": "?"}  # unreadable settings: send nothing
            for scope, entry in table(data.get("npmScopes")).items():
                scopes.setdefault("@" + scope.lstrip("@"), str(table(entry).get("npmRegistryServer") or ""))
            general += [(where, str(data["npmRegistryServer"]))] if data.get("npmRegistryServer") else []
        elif where == "bunfig.toml":
            section = re.search(r"^\[install\.scopes\]([^\[]*)", text, re.M)
            for scope, url in re.findall(r"""^[ \t]*["']?@?([\w-]+)["']?\s*=\s*(?:\{[^}\n]*url\s*=\s*)?["']([^"']+)""", section.group(1) if section else "", re.M):
                scopes.setdefault("@" + scope, url)
            section = re.search(r"^\[install\]([^\[]*)", text, re.M)
            general += [(where, url) for url in re.findall(r"""^[ \t]*registry\s*=\s*(?:\{[^}\n]*url\s*=\s*)?["']([^"']+)""", section.group(1) if section else "", re.M)]
        else:
            for scope, url in re.findall(r"^[ \t]*[\"']?(@[^:\s\"']+):registry[\"']?[ \t]*[= \t][ \t]*[\"']?([^\s\"']+)", text, re.M):
                scopes.setdefault(scope, url)
            general += [(where, url) for url in re.findall(r"^[ \t]*registry[ \t]*[= \t][ \t]*[\"']?([^\s\"']+)", text, re.M)]
    for dep in deps:
        scope = dep.name.split("/")[0]
        if scope in scopes and dep.name.startswith("@"):
            if scopes[scope] and host_kind("npm", scopes[scope]) == "private":
                dep.private = f"the scope {scope} is mapped to {shown_host(scopes[scope])}"
        elif general:
            mark([dep], "npm", [general[0][1]], general[0][0])


def python_settings(project, path, deps):
    for name, value in environment("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX", "UV_INDEX"):
        mark(deps, "pypi", [url.split("=", 1)[-1] if re.match(r"[\w-]+=http", url) else url for url in value.split()], f"the variable {name}")
    pip = ("pip.conf", "pip.ini", ".pip/pip.conf", ".config/pip/pip.conf", "Library/Application Support/pip/pip.conf", "AppData/Roaming/pip/pip.ini")
    for full, text in project.settings(path, (*pip, "uv.toml", ".config/uv/uv.toml")):
        if full.endswith("uv.toml"):
            urls = re.findall(r"""^[ \t]*(?:url|index-url)\s*=\s*["']([^"']+)""", text, re.M) + re.findall(r"""["'](https?://[^"']+)["']""", "".join(re.findall(r"^[ \t]*extra-index-url\s*=\s*(\[[^\]]*\])", text, re.M)))
        else:
            urls = [url for value in re.findall(r"^[ \t]*(?:extra-)?index-url\s*=\s*((?:.|\n[ \t]+)*)", text, re.M) for url in value.split()]
        mark(deps, "pypi", urls, os.path.basename(full))
    members = project.groups.get(path, ()) if hasattr(project, "groups") else ()
    for member in members:
        if member != path:
            mark(deps, "pypi", INDEX_OPTION.findall(project.read(member)), member)


def cargo_settings(project, path, deps):
    for full, text in project.settings(path, (".cargo/config.toml", ".cargo/config")):
        name = re.search(r"""^\[source\.["']?crates-io["']?\][^\[]*?^[ \t]*replace-with\s*=\s*["']([^"']+)""", text, re.M)
        if name:
            section = re.search(r"""^\[(?:source|registries)\.["']?""" + re.escape(name.group(1)) + r"""["']?\]([^\[]*)""", text, re.M)
            address = re.search(r"""^[ \t]*(?:registry|index)\s*=\s*["']([^"']+)""", section.group(1) if section else "", re.M)
            if address:
                mark(deps, "crates", [address.group(1)], ".cargo/" + os.path.basename(full))


def go_settings(project, path, deps):
    files = [os.environ.get("GOENV") or "", "~/.config/go/env", "~/Library/Application Support/go/env", "~/AppData/Roaming/go/env"]
    values = {}
    for name in files:
        text = read_text(os.path.expanduser(name)) if name and os.path.isfile(os.path.expanduser(name)) else ""
        for key, value in re.findall(r"^(\w+)=(.*)$", text or "", re.M):
            values.setdefault(key, value.strip())
    values.update(dict(environment("GOPRIVATE", "GONOPROXY", "GOPROXY")))
    patterns = [p.strip() for p in (values.get("GONOPROXY") or values.get("GOPRIVATE", "")).split(",") + values.get("GOPRIVATE", "").split(",") if p.strip()]
    servers = [part for part in re.split(r"[,|]", values.get("GOPROXY", "")) if part]
    for dep in deps:
        parts = dep.name.split("/")
        for pattern in patterns:
            size = pattern.count("/") + 1
            if len(parts) >= size and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pattern.split("/"))):
                dep.private = "GOPRIVATE or GONOPROXY covers it"
        if servers and not dep.private:
            urls = [url for url in servers if url not in ("direct", "off")]
            if urls:
                mark([dep], "go", urls, "GOPROXY")
            else:
                dep.held = f"GOPROXY={values['GOPROXY']} keeps names away from the public proxy"


def nuget_settings(project, path, deps):
    files = [*project.settings(path, ("nuget.config", "NuGet.Config", "NuGet.config", "Nuget.config", ".nuget/NuGet/NuGet.Config", "AppData/Roaming/NuGet/NuGet.Config"))]
    sources, mapping, seen = {"nuget.org": "https://api.nuget.org/v3/index.json"}, {}, set()
    for full, text in reversed(files):  # the nearest file has the last word
        if os.path.realpath(full).lower() in seen:
            continue
        seen.add(os.path.realpath(full).lower())
        try:
            root = load_xml(text)
        except (ValueError, ElementTree.ParseError):
            sources["unreadable"] = "?"
            continue
        for section in root.iter("packageSources"):
            for node in section:
                if node.tag == "clear":
                    sources = {}
                elif node.tag == "add":
                    sources[node.get("key", "")] = node.get("value", "")
        for section in root.iter("packageSourceMapping"):
            for node in section:
                if node.tag == "clear":
                    mapping = {}
                for child in node.iter("package"):
                    mapping.setdefault(child.get("pattern", "").lower(), set()).add(node.get("key", ""))
    private = {key for key, url in sources.items() if host_kind("nuget", url) == "private"}
    for dep in deps:
        name = dep.name.lower()
        patterns = [p for p in mapping if p == name or p.endswith("*") and name.startswith(p[:-1])]
        if patterns:
            keys = mapping[max(patterns, key=lambda p: (p == name, len(p)))]
            if keys <= private:
                dep.private = "package source mapping assigns it to a private feed"
                continue
            if not keys & private:
                continue
        mark([dep], "nuget", sources.values(), "nuget.config")


def composer_settings(project, path, deps):
    for full, text in project.settings(path, (".composer/config.json", ".config/composer/config.json")):
        urls = re.findall(r'"url"\s*:\s*"([^"]+)"', text)
        mark(deps, "composer", [url.replace("\\/", "/") for url in urls], os.path.basename(full))


def gem_settings(project, path, deps):
    for full, text in project.settings(path, (".bundle/config",)):
        mark(deps, "gem", re.findall(r"""^BUNDLE_MIRROR__[^:]*:\s*["']?(https?://[^\s"']+)""", text, re.M), ".bundle/config")


def pub_settings(project, path, deps):
    for name, value in environment("PUB_HOSTED_URL"):
        mark(deps, "pub", [value], f"the variable {name}")


def hex_settings(project, path, deps):
    for name, value in environment("HEX_MIRROR", "HEX_MIRROR_URL"):
        mark(deps, "hex", [value], f"the variable {name}")


def maven_settings(project, path, deps):
    """Repositories of the whole build: a parent POM or settings.gradle usually declares them for every module."""
    if "maven" not in project.cache:
        urls = []
        for name in project.listed(project.top):
            base = os.path.basename(name)
            if base == "pom.xml" or base.endswith((".gradle", ".gradle.kts")):
                text = read_text(os.path.join(project.top, name)) or ""
                if base == "pom.xml":
                    text = re.sub(r"<!--[\s\S]*?(?:-->|\Z)|<distributionManagement>[\s\S]*?</distributionManagement>", "", text)
                    urls += re.findall(r"<(?:repository|pluginRepository)>[\s\S]{0,2000}?<url>\s*([^<\s]+)", text)
                else:
                    text = strip_comments(text, "//", ("/*", "*/"))
                    text = re.sub(r"\bpublishing\s*\{[\s\S]*", "", text)
                    urls += re.findall(r"""\bmaven\s*(?:\{[^{}]*?\burl\s*(?:=|\()?\s*(?:=\s*)?(?:uri\s*\(\s*)?|\(\s*(?:url\s*=\s*)?)["']([^"']+)""", text)
                    urls += ["https://maven.google.com/"] * bool(re.search(r"\bgoogle\s*[({]", text))
                    urls += ["https://plugins.gradle.org/m2/"] * bool(re.search(r"\bgradlePluginPortal\s*[({]", text))
        for _, text in project.settings(path, (".m2/settings.xml",)):
            urls += re.findall(r"<(?:mirror|repository)>[\s\S]{0,2000}?<url>\s*([^<\s]+)", re.sub(r"<!--[\s\S]*?(?:-->|\Z)", "", text))
        project.cache["maven"] = urls
    mark(deps, "maven", [url for url in project.cache["maven"] if not url.startswith("file:")], "the build")


SETTINGS = {"npm": npm_settings, "pypi": python_settings, "crates": cargo_settings, "go": go_settings, "nuget": nuget_settings,
            "composer": composer_settings, "gem": gem_settings, "pub": pub_settings, "hex": hex_settings, "maven": maven_settings}


def line_of(text, dep):
    """The line that declares the dependency, or 0. A name can occur more than once, so prefer the line with the version."""
    if not text:
        return 0
    name = dep.name.split(":")[-1] if dep.ecosystem == "maven" else dep.name
    pattern = re.compile(r"(?<![\w.@/-])" + re.escape(name) + r"(?![\w/-])", re.I)
    hits = [(number, line) for number, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
    version = re.sub(r"^[=~^<>\s]+", "", dep.spec)
    return next((number for number, line in hits if version and version in line), hits[0][0] if hits else 0)

