#!/usr/bin/env python3
"""Asks the package registry whether declared dependencies are real.

Language models invent plausible package names, and attackers register them. This script looks each
name up on its public registry (npm, PyPI, crates.io, Go, RubyGems, Packagist, NuGet, pub.dev, Hex, Maven
Central). It reports packages and versions that do not exist, releases that were published and then removed,
very new packages, names one typo away from a popular package, deprecated releases, and npm install scripts.

    check_deps.py                        every manifest under the current directory
    check_deps.py --base main            only what this branch added or changed since it left main
    check_deps.py npm:left-pad pypi:requests==2.32.3 go:github.com/spf13/cobra@v1.8.0
    check_deps.py --list                 show what would be looked up; no network
    check_deps.py --osv                  also ask api.osv.dev: known malware, and vulnerabilities of exact versions
    check_deps.py --licenses             also list what the registries say about licenses

Privacy: package names are sent to the public registries. Not sent: names that a manifest in the same
repository defines, names that the project assigns to a private registry, every name of an ecosystem
whose default registry is replaced by a private one, and names that match --private.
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
import sys
from collections import Counter

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apei_report  # noqa: E402
import dep_registries as registries  # noqa: E402
from dep_licenses import judge_license  # noqa: E402
from dep_manifests import (  # noqa: E402,F401
    PARSE_ERRORS, UNREAD, Dep, Project, line_of, normalized, parse_cargo, parse_package_json, parse_pyproject, parse_requirements, parser_for)
from dep_registries import HOSTS, LOOKUP, TITLES, exact_version  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
ALIASES = {"rubygems": "gem", "packagist": "composer", "cargo": "crates", "golang": "go"}

POPULAR = {
    "npm": "react react-dom next vue svelte express fastify koa axios lodash typescript eslint prettier vite vitest jest webpack rollup esbuild zod chalk commander dotenv uuid moment dayjs mongoose prisma drizzle-orm redis ioredis socket.io passport jsonwebtoken bcrypt cors helmet nodemon playwright puppeteer cypress tailwindcss postcss autoprefixer styled-components framer-motion redux zustand graphql rxjs sharp stripe openai yargs inquirer semver debug request cheerio jquery three d3 storybook turbo electron cross-env".split(),
    "pypi": "requests numpy pandas scipy matplotlib flask django fastapi pydantic sqlalchemy pytest boto3 botocore urllib3 httpx aiohttp celery redis pillow scikit-learn tensorflow torch transformers openai anthropic langchain httpx2 beautifulsoup4 lxml selenium playwright cryptography pyyaml jinja2 click typer rich uvicorn gunicorn psycopg2 psycopg alembic black ruff mypy setuptools wheel tqdm python-dotenv opencv-python colorama paramiko".split(),
    "crates": "serde serde_json tokio reqwest clap anyhow thiserror rand regex axum actix-web hyper tracing tracing-subscriber chrono uuid sqlx diesel rayon itertools futures bytes base64 log env_logger once_cell".split(),
    "go": "github.com/gin-gonic/gin github.com/spf13/cobra github.com/spf13/viper github.com/stretchr/testify github.com/gorilla/mux github.com/sirupsen/logrus github.com/google/uuid github.com/labstack/echo/v4 github.com/gofiber/fiber/v2 github.com/go-chi/chi/v5 github.com/jackc/pgx/v5 github.com/redis/go-redis/v9 go.uber.org/zap gorm.io/gorm google.golang.org/grpc".split(),
    "gem": "rails sinatra puma sidekiq devise rspec rubocop nokogiri faraday httparty rest-client activerecord activesupport redis bootsnap capybara factory_bot pundit kaminari jekyll fastlane cocoapods".split(),
    "composer": "laravel/framework symfony/symfony symfony/console guzzlehttp/guzzle monolog/monolog phpunit/phpunit doctrine/orm twig/twig nesbot/carbon ramsey/uuid league/flysystem phpstan/phpstan pestphp/pest vlucas/phpdotenv".split(),
    "nuget": "Newtonsoft.Json Serilog AutoMapper Dapper MediatR FluentValidation NUnit xunit Moq Polly EntityFramework Swashbuckle.AspNetCore Microsoft.EntityFrameworkCore StackExchange.Redis RabbitMQ.Client CsvHelper FluentAssertions Hangfire".split(),
    "pub": "http provider riverpod flutter_riverpod flutter_bloc go_router firebase_core shared_preferences path_provider url_launcher cached_network_image freezed json_serializable equatable get_it sqflite".split(),
    "hex": "phoenix ecto ecto_sql postgrex phoenix_live_view phoenix_html plug_cowboy bandit absinthe tesla finch swoosh credo dialyxir ex_doc".split(),
    "maven": "org.springframework.boot:spring-boot-starter-web com.google.guava:guava org.junit.jupiter:junit-jupiter org.mockito:mockito-core com.squareup.okhttp3:okhttp com.fasterxml.jackson.core:jackson-databind org.apache.commons:commons-lang3 org.slf4j:slf4j-api ch.qos.logback:logback-classic org.projectlombok:lombok".split(),
}
# npm scopes that belong to well-known projects. Whoever owns a scope one letter away can copy every package name in it.
SCOPES = ("nestjs angular babel vueuse radix-ui tanstack reduxjs hookform playwright testing-library storybook typescript-eslint aws-sdk azure google-cloud anthropic-ai "
          "openai modelcontextprotocol prisma supabase sentry apollo nuxtjs sveltejs vitejs vitest capacitor react-native react-navigation shopify stripe octokit langchain "
          "vercel auth0 opentelemetry fastify rollup esbuild tailwindcss headlessui heroicons fortawesome changesets commitlint graphql-codegen graphql-tools floating-ui "
          "dnd-kit tiptap faker-js solana openzeppelin walletconnect eslint docusaurus cloudflare databricks elastic mongodb-js contentful firebase").split()
# The name that people import or say, and the package that provides it. On PyPI the left name is another project, a stand-in, or empty.
IMPORT_NAMES = {"sklearn": "scikit-learn", "pytorch": "torch", "cv2": "opencv-python", "bs4": "beautifulsoup4", "dotenv": "python-dotenv",
                "jwt": "PyJWT", "serial": "pyserial", "crypto": "pycryptodome", "skimage": "scikit-image", "docx": "python-docx", "pil": "pillow"}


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


# The author's own summary says that there is nothing to use. Only believed for a package with few releases.
SQUATTED = re.compile(r"\b(?:slop|typo)[- ]?squat\w*\s+(?:security\s+)?(?:research|test|experiment|demo|placeholder|proof|canary|package)|\bdependency[- ]confusion\s+(?:research|test|experiment|demo|proof|poc)"
                      r"|\b(?:security\s+)?research\s+(?:package|placeholder)\b|\bsecurity\s+research\s*(?:only|purposes?|\.|$)", re.I)
RESERVED = re.compile(r"\bplaceholder\s+(?:package|name|project|release|only|for\s+(?:an?\s+)?(?:upcoming|future|planned|the\s+name))|\bpackage\s+placeholder\b|\b(?:name|package)\s+(?:is\s+)?(?:placeholder|reserved)\b|^\W*(?:reserved|placeholder)\s+(?:for|by)\b"
                      r"|\bcontains?\s+no\s+code\b|\bno\s+code\s+yet\b|^\W*(?:placeholder|reserved)\W*$", re.I)


def lookalike(dep):
    if dep.ecosystem == "npm" and dep.name.startswith("@"):
        scope, _, rest = dep.name[1:].lower().partition("/")
        near = None if scope in SCOPES else next((known for known in SCOPES if len(known) >= 5 and one_edit_apart(scope, known)), None)
        return f"@{near}/{rest}" if near else None
    squash = lambda n: re.sub(r"[-_.]", "", n.lower())
    name, popular = dep.name.lower(), [known.lower() for known in POPULAR[dep.ecosystem]]
    if name in popular or dep.ecosystem in ("pypi", "crates") and name.replace("_", "-") in [known.replace("_", "-") for known in popular]:
        return None
    if dep.ecosystem == "go" and re.sub(r"/v\d+$", "", name) in [re.sub(r"/v\d+$", "", known) for known in popular]:
        return None  # another major version of the same module
    for known in popular:
        if squash(name) == squash(known) and dep.ecosystem == "npm" or len(known) >= 5 and one_edit_apart(name, known):
            return known
    return None


def established(info, age_days):
    """Old and often released, like preact next to react: a neighbour, not an impostor."""
    return age_days is not None and age_days >= 3 * 365 and info.get("releases", 0) >= 8


def parse_date(text):
    date = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", text).replace("Z", "+00:00"))
    return date if date.tzinfo else date.replace(tzinfo=datetime.timezone.utc)


REMOVED = ("published on {date} and later removed. Registries do that to compromised releases; an author can also withdraw one. Search lockfiles, "
           "caches, and CI for it. Until you know why it was removed, treat a machine that installed it as exposed and rotate the credentials it could read")


def judge(dep, info, max_age_days, now):
    out, where = [], TITLES[dep.ecosystem]
    meant = IMPORT_NAMES.get(dep.name.lower()) if dep.ecosystem == "pypi" else None
    if info is None:
        hint = f". You import `{dep.name}`, but the package is called {meant}" if meant else ""
        if dep.ecosystem == "go":
            hint = ". If it is a private module, set GOPRIVATE"
        if dep.ecosystem == "maven":  # settings.xml on another machine can add repositories
            return [(MEDIUM, "not-found", "is not on Maven Central, the only repository this build declares. Check the coordinates in the library's documentation")]
        return [(HIGH, "not-found", f"does not exist on {where}; the name may be invented, and anyone could register it{hint}")]
    if info.get("quarantined"):
        return [(HIGH, "quarantined", f"{where} has quarantined this project, usually because of suspected malware")]
    if info.get("unpublished"):
        when = f" on {info['removed_on'][:10]}" if info.get("removed_on") else ""
        gone = f"every version was removed from the registry{when}" if dep.ecosystem == "npm" else f"{where} knows the name but offers no release of it"
        return [(HIGH, "unpublished", gone + (f". The package that people mean by it is {meant}" if meant else ""))]
    if info.get("placeholder") == "name":
        out.append((MEDIUM, "placeholder", "holds no code; npm only reserves the name. If you meant the Node.js built-in module, remove this dependency"))
    elif info.get("placeholder"):
        out.append((HIGH, "removed-malware", "the registry replaced this package with a security placeholder, which it does for malware"))
    elif info.get("published_then_removed"):
        out.append((HIGH, "removed-version", f"version {info['missing_version']} was " + REMOVED.format(date=info["published_then_removed"][:10])))
    elif info.get("missing_version"):
        past = "was never published" if info.get("keeps_history") else f"is not on {where}: it was never published, or it was deleted ({where} does not say which)"
        out.append((MEDIUM if dep.ecosystem == "maven" else HIGH, "version-not-found", f"version {info['missing_version']} {past}"))
    if meant:
        out.append((MEDIUM, "import-name", f"this is not the library that is imported or known as `{dep.name}`; that package is called {meant}"))
    near = None if info.get("placeholder") or meant else lookalike(dep)
    young = (now - parse_date(info["created"])).days if info.get("created") else None
    text = " ".join(str(info.get("text") or "").split())
    if not info.get("placeholder") and info.get("releases", 0) <= 3 and (SQUATTED.search(text) or RESERVED.search(text)):
        own = info.get("address") and not SQUATTED.search(text)
        out.append((MEDIUM if own else HIGH, "placeholder", f"its own summary says that it is no library: \"{text[:90]}\". " + (
            "Somebody only keeps the name for later. Remove it, or use the package that holds the code" if own else "Somebody registered a name that people or models guess. Remove it, and find the real package in the library's documentation")))
    elif not info.get("placeholder") and info.get("releases") == 1 and info.get("address") is False and not (near and young is not None and young < 365) and (young is not None and young < 365 or not text):
        out.append((MEDIUM, "thin-package", "one release, no project page" + (", and no description" if not text else f", first published {young} day(s) ago")
                    + ". Names that a model invented and somebody registered later look like this. Read its files before you install it"))
    if near and not established(info, young) and not (young is None and info.get("releases", 0) >= 20):
        fresh = young is not None and young < 365 and info.get("releases", 0) < 8
        out.append((HIGH if fresh else MEDIUM, "lookalike", f"one typo away from the popular package {near}" + (f" and only {young} days old" if fresh else "")))
    if young is not None and young < max_age_days:
        out.append((MEDIUM, "new-package", f"first published {young} day(s) ago with {info['releases']} release(s)"))
    if info.get("deprecated"):
        out.append((MEDIUM, "deprecated", " ".join(info["deprecated"].split())[:200]))
    if info.get("install_scripts"):
        out.append((MEDIUM, "install-script", f"runs code at install time ({', '.join(info['install_scripts'])})"))
    return out


def parse_argument(text):
    kinds = "|".join([*LOOKUP, *ALIASES])
    match = re.match(rf"({kinds}):((?:@[^/]+/)?[^@=<>~!\s\[]+)(?:\[[^\]]*\])?@?(.*)$", text)
    if not match:
        raise argparse.ArgumentTypeError(f"'{text}' is not <registry>:<name>[@version], with one of {', '.join(LOOKUP)} as the registry")
    ecosystem, name, spec = match.groups()
    ecosystem = ALIASES.get(ecosystem, ecosystem)
    if ecosystem == "maven" and name.count(":") == 2:
        name, _, spec = name.rpartition(":")
    if ecosystem == "maven" and name.count(":") != 1:
        raise argparse.ArgumentTypeError(f"'{text}' is not maven:<group>:<artifact>[@version]")
    if spec[:1].isdigit():  # "crates:serde@1.0.0" asks about that version, not a compatible one
        spec = {"pypi": "==", "crates": "="}.get(ecosystem, "v" if ecosystem == "go" else "") + spec
    return Dep(ecosystem, name, spec, "command line")


# --- Which names to ask about ---------------------------------------------------

class Collected:
    def __init__(self):
        self.deps, self.errors, self.unread, self.manifests, self.new, self.changed_versions = [], [], [], 0, 0, 0


def changed_paths(root, start):
    diff = apei_report.git(root, "diff", "--name-only", "--no-renames", "--relative", "-z", start, "--", ".") or ""
    new = apei_report.git(root, "ls-files", "-z", "-o", "--exclude-standard") or ""
    return set(filter(None, (diff + "\0" + new).split("\0")))


def collect(project, start):
    result = Collected()
    failures = []
    manifests = project.manifests(failures)
    result.manifests = len(manifests)
    changed = changed_paths(project.root, start) if start else None
    before, names_before = set(), set()
    for path in sorted(changed or ()):
        parser = manifests.get(path) or parser_for(path)
        text = apei_report.show(project.root, start, path) if parser else None
        if text:
            try:
                old = parser(text.lstrip("\ufeff"), path)
            except PARSE_ERRORS:
                continue
            before |= {dep.key() for dep in old}
            names_before |= {(dep.ecosystem, normalized(dep.ecosystem, dep.name)) for dep in old}
    names = {}
    for path, parser in manifests.items():
        if start and path not in changed:
            continue
        try:
            deps = project.apply_settings(path, parser(project.read(path), path))
        except PARSE_ERRORS as error:
            failures.append((path, str(error).splitlines()[0] if str(error) else type(error).__name__))
            continue
        for dep in deps:
            names.setdefault((dep.ecosystem, normalized(dep.ecosystem, dep.name)), []).append(dep)
    result.errors = [(path, reason) for path, reason in failures if not start or path in changed]
    result.unread = [path for path in project.unread if not start or path in changed]
    for name, group in names.items():
        # One name can stand in several manifests. If one of them says that it is private, it is private.
        private = next((dep.private for dep in group if dep.private), "")
        held = next((dep.held for dep in group if dep.held), "")
        others = ", ".join(sorted({dep.others for dep in group if dep.others}))
        unique = {}
        for dep in group:
            dep.private, dep.held, dep.others = private, held, others
            if dep.key() not in before:
                unique.setdefault(dep.key(), dep)
        result.deps += unique.values()
        if unique:
            result.new += name not in names_before
            result.changed_versions += name in names_before
    return result


def typed(project, packages):
    """Names from the command line follow the registry settings of the project folder they are typed in."""
    held = {}
    for path in [name for name in project.files if "/" not in name and parser_for(name)]:
        project.groups = {}
        try:
            for dep in project.apply_settings(path, parser_for(path)(project.read(path), path)):
                if dep.held:
                    held.setdefault(dep.ecosystem, dep.held)
        except PARSE_ERRORS:
            pass
    project.groups = {}
    project.apply_settings("", packages)
    for dep in packages:
        dep.held = dep.held or held.get(dep.ecosystem, "")
    return packages


def split_private(deps, project, patterns, public, own_names):
    """(to look up, private by declaration, not known whether private)"""
    local = project.local_names() if own_names else set()
    send, private, held = [], [], []
    for dep in deps:
        name = normalized(dep.ecosystem, dep.name)
        if any(fnmatch.fnmatch(dep.name, p) for p in patterns) or (dep.ecosystem, name) in local or (dep.ecosystem, name.split(":")[0] + ":*") in local:
            private.append(dep)
        elif any(fnmatch.fnmatch(dep.name, p) for p in public):
            send.append(dep)
        else:
            (private if dep.private else held if dep.held else send).append(dep)
    return send, private, held


# --- Known vulnerabilities --------------------------------------------------------

def vulnerabilities(deps, pool):
    """[(dep, severity, rule, message)] from OSV for names with an exact version."""
    exact = deps
    found = registries.osv_query(exact) if exact else {}
    ids = sorted({identifier for group in found.values() for identifier in group})
    records = dict(zip(ids, pool.map(registries.osv_record, ids)))
    out = []
    for index, group in found.items():
        dep, issues, seen = exact[index], [], set()
        for identifier in sorted(group, key=lambda i: (not i.startswith("MAL-"), not i.startswith("GHSA-"), i)):
            record = records[identifier]
            if record.get("withdrawn") or seen & {identifier, *record.get("aliases", [])}:
                continue
            seen |= {identifier, *record.get("aliases", [])}
            issues.append(record)
        malware = next((r for r in issues if r["id"].startswith("MAL-")), None)
        if malware:
            out.append((dep, HIGH, "known-malware", f"{malware['id']} lists this version as malicious. Remove it and treat every machine that installed it as exposed"))
            continue
        if not issues:
            continue
        issues.sort(key=lambda r: -registries.severity_level(r))
        worst = registries.severity_level(issues[0])
        fixes = [registries.nearest_fix(r, dep) for r in issues]
        known = [fix for fix in fixes if fix]
        fix = f"The nearest version that fixes {'it' if len(issues) == 1 else 'all of them' if len(known) == len(issues) else f'{len(known)} of them'} is {max(known, key=registries.version_key)}" if known else "OSV lists no fixed version"
        listed = "; ".join(f"{r['id']} ({' '.join(str(r.get('summary') or 'no summary').split())[:80]})" for r in issues[:3])
        more = f"; and {len(issues) - 3} more" if len(issues) > 3 else ""
        out.append((dep, HIGH if worst >= 3 else LOW if worst == 1 else MEDIUM, "known-vulnerability",
                    f"{len(issues)} known {'vulnerability' if len(issues) == 1 else 'vulnerabilities'}: {listed}{more}. {fix}"))
    return out


def malware_by_name(deps, facts, pool):
    """[(dep, severity, rule, message)] for names without an exact version. Only malware records are looked at:
    ordinary ones cannot be judged without knowing the version that gets installed."""
    found = {index: [i for i in ids if i.startswith("MAL-")] for index, ids in (registries.osv_query(deps) if deps else {}).items()}
    ids = sorted({identifier for group in found.values() for identifier in group})
    records = dict(zip(ids, pool.map(registries.osv_record, ids)))
    out = []
    for index, group in found.items():
        dep, past = deps[index], {}
        for identifier in group:
            if records[identifier].get("withdrawn"):
                continue
            versions = registries.malicious_versions(records[identifier], dep)
            latest = (facts.get(dep.key()) or {}).get("latest")
            if versions is None or latest and registries.find(dep.ecosystem, latest, versions):
                what = "this package" if versions is None else f"its newest version {latest}"
                out.append((dep, HIGH, "known-malware", f"{identifier} lists {what} as malicious. Remove it and treat every machine that installed it as exposed"))
                break
            past[identifier] = versions
        else:
            if any(past.values()):
                named = sorted(set().union(*past.values()), key=registries.version_key)
                out.append((dep, LOW, "past-malware", f"{', '.join(past)} lists {'an earlier version' if len(named) == 1 else f'{len(named)} earlier versions'} as malicious ({', '.join(named[:5])}{', ...' if len(named) > 5 else ''}). "
                            "Look for that in your lockfile"))
    return out


def list_licenses(report, entries, record):
    counts, silent = Counter(), Counter()
    for dep, names in entries:
        if names is None:
            silent[TITLES[dep.ecosystem]] += 1
            continue
        counts[" or ".join(names)[:60] or "none named"] += 1
        problem = judge_license(names)
        if problem:
            record(dep, LOW, *problem)
    if counts:
        report.note("licenses, as the registries state them: " + ", ".join(f"{name} ({number})" for name, number in counts.most_common(12)) + (f", and {len(counts) - 12} more kinds" if len(counts) > 12 else ""))
    if silent:
        report.note("licenses not known: " + ", ".join(f"{number} on {title}" for title, number in silent.items()) + ". The address that is asked there does not name one")


# --- Output ------------------------------------------------------------------------

class DependencyReport(apei_report.Report):
    """Manifests that declare nothing to look up were checked, although no package was."""

    compared = False

    def code(self, strict=False):
        self.checked, real = self.checked or int(self.compared), self.checked
        try:
            return super().code(strict)
        finally:
            self.checked = real

    def summary(self, code):
        text = super().summary(code)
        return text.replace("nothing was checked", "part of the input could not be checked") if code == 2 and self.compared and self.skipped else text


def main():
    parser = argparse.ArgumentParser(description="Check that declared dependencies exist and look legitimate.")
    parser.add_argument("packages", nargs="*", type=parse_argument, help=f"<registry>:<name>[@version]; the registry is one of {', '.join(LOOKUP)}")
    parser.add_argument("--root", default=".", help="directory to search for manifests")
    parser.add_argument("--base", help="only check dependencies that this branch added or changed since it left this git ref")
    parser.add_argument("--exclude", metavar="REGEX", type=apei_report.expression, help="ignore manifests whose path matches, such as test fixtures")
    parser.add_argument("--private", action="append", default=[], metavar="PATTERN", help="never send names matching this pattern")
    parser.add_argument("--public", action="append", default=[], metavar="PATTERN", help="send names matching this pattern although a private registry is configured")
    parser.add_argument("--osv", action="store_true", help="also send the names and exact versions to api.osv.dev; reports known malware, and known vulnerabilities of exact versions")
    parser.add_argument("--licenses", action="store_true", help="also list the licenses that the registries name; missing, unclear, limited, and strong copyleft ones are LOW findings")
    parser.add_argument("--new-days", type=int, default=30, help="report packages younger than this (default 30)")
    parser.add_argument("--list", action="store_true", help="print the names that would be looked up and exit")
    parser.add_argument("--json", action="store_true", help="JSON with the keys checked, findings, unchecked, private_skipped, errors, and not_read")
    apei_report.add_arguments(parser)
    args = parser.parse_args()

    if not os.path.isdir(args.root):
        print(f"error: {args.root} is not a directory", file=sys.stderr)
        return 2
    project = Project(args.root, args.exclude)
    start = None
    if args.base and not args.packages:
        start = apei_report.merge_base(args.root, args.base)
        if not start:
            print(f"error: '{args.base}' is not a commit in this repository", file=sys.stderr)
            return 2

    if args.packages:
        found = Collected()
        found.deps = typed(project, args.packages)
    else:
        found = collect(project, start)
        if not found.manifests and not start:
            print("nothing was checked: no dependency manifest that this script can read"
                  + (f"; cannot read {', '.join(found.unread[:5])}" if found.unread else ""), file=sys.stderr)
            return 2
    deps, private, held = split_private(found.deps, project, args.private, args.public, own_names=not args.packages)

    if args.list:
        for dep in deps:
            print(f"{dep}  ({dep.source})  -> {HOSTS[dep.ecosystem]}" + (" and api.osv.dev" if args.osv else ""))
        for dep in held:
            print(f"not sent: {dep}  ({dep.source}): {dep.held}")
        for path, reason in found.errors:
            print(f"UNREAD {path}: {reason}")
        print(f"{len(deps)} name(s) would be sent to public registries; {len(private)} private or local name(s) skipped, "
              f"{len(held)} not sent because of a private registry")
        return 2 if found.errors or held else 0

    report = DependencyReport("dependency-check", "package")
    report.compared = bool(start or found.manifests)
    unchecked, findings, facts, licenses = [], [], {}, {}
    for dep in deps:
        dep.licenses_wanted = args.licenses
    now = datetime.datetime.now(datetime.timezone.utc)

    def check(dep):
        try:
            info = LOOKUP[dep.ecosystem](dep)
            if dep.others and (info is None or info.get("missing_version") and not info.get("published_then_removed")):
                what = "" if info is None else f"version {info['missing_version']} is "
                return dep, None, f"{what}not on {TITLES[dep.ecosystem]}, but the project also uses {dep.others}, which this script does not ask"
            return dep, info, None
        except Exception as error:  # a registry problem must be reported, never read as "fine"
            return dep, None, f"{type(error).__name__}: {error}"

    def record(dep, severity, rule, message):
        findings.append({"severity": severity, "rule": rule, "package": str(dep), "source": dep.source, "message": message})
        text = None if dep.source == "command line" else project.texts.get(dep.source)
        lines = text.splitlines() if text and not dep.source.endswith(".json") else None
        report.add(severity, rule, "" if text is None else dep.source, line_of(text, dep), f"{dep} {message}", allow_in=lines)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for dep, info, error in pool.map(check, deps):
            if error:
                unchecked.append({"package": str(dep), "error": error})
                report.skip(dep, error)
                continue
            report.checked += 1
            facts[dep.key()] = info
            if args.licenses and info:
                licenses.setdefault((dep.ecosystem, normalized(dep.ecosystem, dep.name)), (dep, info.get("licenses")))
            for severity, rule, message in judge(dep, info, args.new_days, now):
                record(dep, severity, rule, message)
        if args.osv:
            try:
                exact = [dep for dep in deps if exact_version(dep.ecosystem, dep.spec)]
                open_ended = [dep for dep in deps if dep not in exact]
                for item in vulnerabilities(exact, pool) + malware_by_name(open_ended, facts, pool):
                    record(*item)
                if open_ended:
                    report.note(f"known vulnerabilities: {len(open_ended)} name(s) have no exact version, so only malware records were looked up for them. What gets installed is in the lockfile")
            except Exception as error:
                unchecked.append({"package": "known vulnerabilities", "error": f"{type(error).__name__}: {error}"})
                report.skip("known vulnerabilities (api.osv.dev)", f"{type(error).__name__}: {error}")
    if args.licenses:
        list_licenses(report, licenses.values(), record)

    for dep in held:
        unchecked.append({"package": str(dep), "error": f"not sent: {dep.held}"})
    for reason in dict.fromkeys(dep.held for dep in held):
        names = [str(dep) for dep in held if dep.held == reason]
        report.skip(", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else ""),
                    f"not sent, because {reason}, so the names may be private. Add --public 'name*' for public ones, or --private '*' to accept the gap")
    for path, reason in found.errors:
        report.skip(path, reason)
    if found.unread:
        # On a branch, a changed file that cannot be read may be the one that adds the package.
        for path in found.unread:
            report.skip(path, "NOT READ (unsupported format)" + ("; it changed on this branch" if start else ""), incomplete=bool(start))
    if start:
        report.note(f"this change adds {found.new} direct dependenc{'y' if found.new == 1 else 'ies'}"
                    + (f" and changes the version of {found.changed_versions}" if found.changed_versions else ""))
    if private:
        report.note(f"{len(private)} private or local name(s) were not sent")

    report.settle(args)
    code = report.code(args.strict)
    if args.json:
        order = {HIGH: 0, MEDIUM: 1, LOW: 2}
        kept = {(item["message"], item["rule"]) for item in report.findings}
        findings = [f for f in findings if (apei_report.mask(f"{f['package']} {f['message']}"), f["rule"]) in kept]
        findings.sort(key=lambda f: (order[f["severity"]], f["package"]))
        print(json.dumps({"checked": report.checked, "findings": findings, "unchecked": unchecked, "private_skipped": len(private),
                          "errors": [f"{path}: {reason}" for path, reason in found.errors], "not_read": found.unread, "allowed": report.allowed,
                          "added": found.new if start else None}, indent=2, ensure_ascii=False))
        return code
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
