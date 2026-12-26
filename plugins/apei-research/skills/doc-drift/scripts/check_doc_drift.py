#!/usr/bin/env python3
"""Compares what the documentation says with what the repository has, in both directions.

    check_doc_drift.py                    every page of the repository
    check_doc_drift.py --base main        only drift that this branch brings in (a page or the code changed)
    check_doc_drift.py --only env,flags   some of: commands, flags, env, versions, imports, options, paths

Checked: npm scripts, make and just targets, script files, and compose services in commands; flags of the project's own programs; environment
variables in documentation, .env.example, and code; runtime versions against the manifests; imports in Python and JavaScript examples
against the real exports; option names in tables; file paths and directory trees. Links and anchors are the job of doc-link-audit.
Reads files only: no command of the project is run, no network, and no value of an environment file is read or shown.
Exit code: 0 = nothing HIGH, 1 = HIGH finding, 2 = there was nothing to compare, or git could not answer.
Standard library only.
"""

import argparse
import difflib
import io
import posixpath
import re
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402
import docexports  # noqa: E402
import docpages  # noqa: E402
from docfacts import EXAMPLE_ENV, KNOWN_ENV, Facts, squash  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
CHECKS = ("commands", "flags", "env", "versions", "imports", "options", "paths")
# Pages that describe another time or another project.
OLD = re.compile(r"(^|/)(change-?log|changes|history|release[-_ ]?notes?|releases?|news|upgrad\w*|migrat\w*|what'?s-?new|roadmap|authors|security|code_of_conduct|license)[\w.-]*\.(md|mdx|rst|markdown)$"
                 r"|(^|/)(change-?logs?|releases?|release-?notes?|blogs?|posts|archived?|old|legacy|versioned_docs|adrs?|decisions|rfcs?|proposals?|designs?|specs?|plans?|node_modules|vendor|third_party|fixtures|testdata|__fixtures__|tests?|templates?|boilerplates?|starters?|scaffolds?|ISSUE_TEMPLATE|\.changeset|migrations?|upgrading|news|i18n|locales?|translations?)/", re.I)
OPERATIONS = re.compile(r"(^|/)(readme|contributing|development|developing|hacking|agents|claude|install\w*|setup|getting[-_]started|building|testing)[\w.-]*\.(md|mdx|rst|markdown)$|(^|/)(runbooks?|playbooks?|operations|ops|sop|dev|development|contributing|internals?)/", re.I)
ELSEWHERE = re.compile(r"\b(?:npm (?:create|init)|npx (?:--yes |-y )?create-|yarn create|pnpm create|bun create|bunx create-|cargo new|rails new|django-admin startproject|uv init|poetry new|git clone (?!\S*(?:OWN)))", re.I)
PLACEHOLDER = re.compile(r"[<>{}*$\[\]|]|\.\.\.|\u2026|path/to|your|(^|[/_-])(my|foo|bar|baz|xxx+|some|example|sample|demo|name|dummy|X|Y|N)([/_.-]|$)|X\.Y|YYYY|\bNN+\b", re.I)
MAKING = re.compile(r"\b(?:recommend\w*|compiled|built|exclud\w*|suppos\w*|example (?:config\w*|\w+ script|file)|creat\w*|add(?:ing)? (?:a|an|the|your|this|new)|new file|generat\w*|writes?|written|produc\w*|outputs?|sav\w*|will (?:be|appear|contain)|e\.g\.|for example|such as|for instance|would|should (?:be|look)|make (?:a|sure)|touch|mkdir|if you|optional\w*|no longer|remov\w*|delet\w*|deprecat\w*|"
                    r"renam\w*|was|were|used to|previous\w*|instead of|old|legacy|formerly|download\w*|not (?:commit|check|track)\w*|ignored?|gitignore\w*|your|user'?s|consumer|template|legacy|planned|todo|future)\b", re.I)
NPM_KNOWN = {"install", "i", "ci", "add", "remove", "rm", "uninstall", "update", "up", "upgrade", "publish", "link", "unlink", "pack", "exec", "dlx", "x", "create", "init", "config", "login", "logout", "whoami", "audit", "outdated", "list", "ls", "view", "info", "why", "root", "bin", "prune", "dedupe",
             "store", "patch", "patch-commit", "rebuild", "import", "fetch", "deploy", "env", "setup", "cache", "version", "workspaces", "workspace", "help", "run", "run-script", "global", "node", "plugin", "set", "licenses", "server", "approve-builds", "self-update", "recursive", "m", "multi", "pm", "repl", "completions"}


class Drift:
    def __init__(self, facts, report, only, everything=False):
        self.facts, self.report, self.only = facts, report, only
        self.pages = []
        for path in facts.files:
            if path.lower().endswith(docpages.PAGES) and (everything or not OLD.search(path) and not self.translated(path)):
                text = facts.read(path)
                if text is None:
                    report.skip(path, "cannot be read as text")
                    continue
                self.pages.append(docpages.Page(path, text.replace("\r\n", "\n")))
        self.said, self._foreign = set(), {}

    def translated(self, path):
        """docs/ja/guide.md next to docs/en/guide.md or docs/guide.md: the original is enough."""
        match = re.search(r"(^|/)(ar|bn|cs|de|es|fa|fr|he|hi|hu|id|it|ja|ko|nl|pl|pt|ro|ru|sv|th|tr|uk|vi|zh)([-_][A-Za-z]{2,4})?/", path)
        if not match:
            return False
        before, after = path[:match.start(2)], path[match.end():]
        return any(before + original + after in self.facts.known for original in ("", "en/", "en-US/", "root/"))

    def add(self, severity, rule, page, line, message, evidence=""):
        key = (rule, page.path if hasattr(page, "path") else page, message)
        if key not in self.said:
            self.said.add(key)
            self.report.add(severity, rule, page.path if hasattr(page, "path") else page, line, message, evidence, page.lines if hasattr(page, "lines") else None)

    def run(self):
        chosen = [n for n in CHECKS if not self.only or n in self.only]
        if self.facts.absent:
            self.report.skip("sparse checkout", f"{len(self.facts.absent)} tracked files are not on this disk, so only paths were compared")
            chosen = [n for n in chosen if n == "paths"]
        for name in chosen:
            getattr(self, "check_" + name)()

    # commands

    def shell(self):
        """(page, code block or None, line, words, text) for each command in the documentation."""
        if not hasattr(self, "_shell"):
            self._shell = []
            for page in self.pages:
                for code in page.codes:
                    if code.lang in docpages.SHELL or code.lang in ("", "text", "txt", "plaintext") and re.match(r"\s*(?:[$%>] )?(?:npm|pnpm|yarn|bun|make|just|docker|python3?|bash|sh|node|\./|cd|git|go|cargo|uv|poetry)\b", code.text):
                        self._shell += [(page, code, line, words, text) for line, words, text in docpages.commands(code)]
                for span in page.spans:
                    if re.match(r"(?:npm|pnpm|yarn|bun|make|just|docker compose|docker-compose|python3?|bash|sh|node|\./)\s*[\w./-]", span.text) and not PLACEHOLDER.search(span.text.split("--")[0]):
                        self._shell += [(page, None, span.line, words, span.row) for words in docpages.split_line(span.text)]
        return self._shell

    def check_commands(self):
        scripts, make, just = self.facts.package_scripts(), self.facts.make_targets(), self.facts.just_recipes()
        services = self.facts.compose_services()
        every = set().union(*scripts.values()) if scripts else set()
        folder, block = "", None
        for page, code, line, words, text in self.shell():
            if code is not block or code is None:
                block, folder = code, None
            elsewhere = code is not None and ELSEWHERE.search(code.text)
            program, rest = words[0], words[1:]
            if program == "cd":
                folder = rest[0] if rest else None
                continue
            if elsewhere or self.foreign(page) or len(words) > 1 and PLACEHOLDER.search(rest[0]):
                continue
            if program in ("npm", "pnpm", "yarn", "bun") and scripts:
                self.npm(page, line, program, rest, text, every, scripts)
            elif program == "make" and (make[0] or make[1]) and make[2] and "-f" not in rest:
                skip = False
                for word in rest:
                    if skip or word.startswith("-") or "=" in word or not re.fullmatch(r"[\w./-]+", word):
                        skip = word in ("-C", "-f", "-j", "-l", "-o", "-W", "-I")
                        continue
                    self.report.checked += 1
                    if word not in make[0] and not any(p.match(word) for p in make[1]) and word not in self.facts.known and word not in self.facts.folders:
                        self.missing(page, line, "missing-target", f"make {word}", "Makefile", word, make[0], text)
            elif program == "just" and just[0] and just[1] and rest and re.fullmatch(r"[a-z][\w-]*", rest[0]):
                self.report.checked += 1
                if rest[0] not in just[0]:
                    self.missing(page, line, "missing-target", f"just {rest[0]}", "justfile", rest[0], just[0], text)
            elif program in ("docker-compose", "docker") and services:
                self.compose(page, line, rest[1:] if program == "docker" and rest[:1] == ["compose"] else rest if program != "docker" else [], services, text)
            self.script_file(page, code, line, words, text, folder)

    def missing(self, page, line, rule, command, where, name, known, text):
        if re.search(r"\brepo(?:sitory)?'s\b|\bother repo", text):
            return
        close = next(iter(difflib.get_close_matches(name, known, 1, 0.75)), "")
        hint = f" Did you mean {close}?" if close else ""
        self.add(HIGH if OPERATIONS.search(page.path) else MEDIUM, rule, page, line, f"`{command}` does not exist: no {where} in this repository defines {name}.{hint}", text)

    def npm(self, page, line, program, rest, text, every, scripts):
        words, skip = [], False
        for word in rest:
            if skip:
                skip = False
            elif word in ("--filter", "-F", "-w", "--workspace", "--prefix", "-C", "--dir", "--cwd"):
                skip = True
            elif word == "--":
                break
            elif not word.startswith("-"):
                words.append(word)
        if words[:1] == ["workspace"] and program == "yarn":
            words = words[2:]
        if not words:
            return
        explicit = words[0] in ("run", "run-script")
        if explicit:
            words = words[1:]
            if not words:
                return
        name = words[0]
        if not explicit:
            if program in ("npm", "bun") and name not in ("test", "start", "stop", "restart") or program == "bun" or name in NPM_KNOWN or ":" not in name and name not in ("test", "start"):
                return
        if not re.fullmatch(r"(?=.*\w)[\w:.@/-]+", name) or program == "bun" and re.search(r"[./]", name):
            return
        self.report.checked += 1
        if name in every or name in ("start", "restart", "stop") and "server.js" in self.facts.known or name == "env":
            return
        shown = f"{program} {'run ' if explicit else ''}{name}"
        if name in ("dev", "build", "start", "test", "lint", "preview", "serve", "format"):
            if OPERATIONS.search(page.path):
                self.add(MEDIUM, "missing-script", page, line, f"`{shown}` does not exist: no package.json in this repository defines {name}. Fine only if the text speaks of the reader's own project.", text)
            return
        self.missing(page, line, "missing-script", shown, "package.json", name, every, text)

    def compose(self, page, line, rest, services, text):
        rest = [w for i, w in enumerate(rest) if not (i and rest[i - 1] in ("-f", "--file", "-p", "--project-name", "--profile", "--env-file"))]
        words = [w for w in rest if not w.startswith("-")]
        if not words or words[0] not in ("up", "exec", "logs", "run", "restart", "stop", "start", "build", "pull", "rm", "kill") or any(w in ("-f", "--file", "-u", "-e", "-w", "--tail", "-n", "-t") for w in rest):
            return
        for name in words[1:] if words[0] not in ("exec", "run") else words[1:2]:
            if re.fullmatch(r"[a-z][\w-]*", name):
                self.report.checked += 1
                if name not in services:
                    self.missing(page, line, "missing-service", f"docker compose {words[0]} {name}", "compose file", name, services, text)

    def script_file(self, page, code, line, words, text, folder):
        """./scripts/x.sh, bash x.sh, python tools/x.py, node x.js"""
        program, rest = words[0], words[1:]
        if program in ("bash", "sh", "zsh", "python", "python3", "py", "node", "ruby", "perl", "deno", "tsx", "ts-node", "source", "."):
            module = program.startswith("py") and rest[:1] == ["-m"]
            if module:
                self.python_module(page, line, rest[1:], text)
                return
            target = next((w for w in rest if not w.startswith("-")), "") if not rest[:1] or rest[0] not in ("-c", "-e", "-s", "run", "eval", "-lc") else ""
        else:
            target = program if program.startswith("./") or "/" in program and re.search(r"\.(sh|py|js|rb|ts|bash|pl)$", program) else ""
        target = target.replace("\\", "/")
        if not target or not re.search(r"\.(sh|py|js|mjs|ts|rb|bash|pl)$|^\./[\w-]+$", target) or target.startswith(("/", "~", "http", "../")) or PLACEHOLDER.search(target):
            return
        made = code is not None and re.search(r"(?:>|-o|-O|touch|cat|curl|wget|tee|cp|mv|chmod|clone|unzip|tar)\b", code.text) and target.rpartition("/")[2] in re.sub(re.escape(text), "", code.text, count=1)
        clean = posixpath.normpath(target)
        self.report.checked += 1
        if self.exists(clean, page.path, folder) or made:
            return
        name = clean.rpartition("/")[2]
        same = [f for f in sorted(self.facts.known) if f.rpartition("/")[2] == name]
        top = clean.partition("/")[0]
        if same and not folder:
            if "/" in clean and not any(f.endswith("/" + clean) for f in same):
                self.add(HIGH if OPERATIONS.search(page.path) else MEDIUM, "moved-file", page, line, f"`{target}` does not exist. The repository has {', '.join(same[:3])}.", text)
        elif not same and "/" in clean and (top in self.facts.folders or target.startswith("./")) and not MAKING.search(text) and OPERATIONS.search(page.path):
            if not self.ignored(clean):
                self.add(HIGH, "missing-file", page, line, f"`{target}` does not exist, and no file in the repository has this name.", text)

    def foreign(self, page):
        """A guide in the documentation that walks through another repository."""
        if not hasattr(page, "lines"):
            return False
        if page.path not in self._foreign:
            text = "\n".join(page.lines)
            self._foreign[page.path] = not OPERATIONS.search(page.path) and bool(re.search(r"(^|/)examples?[-_/]", page.path) or re.search(r"\bgit clone\b|\bnpx (?:-y )?degit\b", text))
        return self._foreign[page.path]

    def python_module(self, page, line, rest, text):
        exports = self.python()
        name = rest[0] if rest else ""
        if "." not in name or not re.fullmatch(r"[\w.]+", name):
            return
        found = exports.module(name)
        if found is None:
            return
        self.report.checked += 1
        if not found:
            self.add(HIGH if OPERATIONS.search(page.path) else MEDIUM, "missing-file", page, line, f"`python -m {name}`: the package has no such module.", text)

    def exists(self, path, page, folder=None):
        """Whether a path exists from the root, from the page's folder or one above it, or inside a package."""
        if folder:
            inside = posixpath.normpath(posixpath.join(folder, path))
            if inside in self.facts.known or inside in self.facts.folders:
                return True
        base = page.rpartition("/")[0]
        while True:
            joined = posixpath.normpath(posixpath.join(base, path))
            if joined in self.facts.known or joined in self.facts.folders:
                return True
            if not base:
                break
            base = base.rpartition("/")[0]
        return any(f.endswith("/" + path) for f in self.facts.known) or any(f.endswith("/" + path) for f in self.facts.folders)

    def ignored(self, path):
        return any(apei_report.git(self.facts.root, "check-ignore", "-q", "--", p) is not None for p in (path, path + "/"))

    # flags

    def check_flags(self):
        programs = {p for p in self.facts.programs() if p not in ("npm", "node", "python", "git", "docker", "go", "cargo", "uv", "make", "test", "run", "server", "app", "main", "cli", "start")}
        documented, spelled = defaultdict(set), None
        cache = {}
        for page, code, line, words, text in self.shell():
            words = words[1:] if words[0] in ("npx", "bunx", "uvx", "pipx") and len(words) > 1 else words[2:] if words[:2] in (["uv", "run"], ["poetry", "run"], ["pnpm", "exec"], ["pnpm", "dlx"]) else words
            if not words:
                continue
            program, script = posixpath.basename(re.sub(r"(?<=.)@[\w.-]+$", "", words[0])), ""
            if program in ("python", "python3", "py") and len(words) > 1 and words[1].endswith(".py"):
                script = next((f for f in (posixpath.normpath(words[1]), posixpath.normpath(posixpath.join(page.path.rpartition("/")[0], words[1]))) if f in self.facts.known), "")
            elif program not in programs:
                continue
            flags = []
            for word in words[1:]:
                if word == "--":
                    break
                match = re.fullmatch(r"(--[A-Za-z][\w-]*)(?:=.*)?", word)
                if match:
                    flags.append(match.group(1))
            if script:
                if script not in cache:
                    cache[script] = self.facts.script_flags(script)
                known, sure = cache[script]
                for flag in flags:
                    self.report.checked += 1
                    if sure and flag not in known and not any(k.startswith(flag) for k in known) and flag != "--help":
                        close = next(iter(difflib.get_close_matches(flag, known, 1, 0.7)), "")
                        self.add(HIGH, "unknown-flag", page, line, f"{script} has no option {flag}." + (f" Did you mean {close}?" if close else ""), text)
            elif program in programs and flags:
                spelled = self.facts.spellings if spelled is None else spelled
                for flag in flags:
                    self.report.checked += 1
                    documented[program].add(flag)
                    name = squash(flag)
                    if name not in spelled and not (name.startswith("no") and name[2:] in spelled) and flag not in ("--help", "--version", "--verbose"):
                        self.add(MEDIUM, "unknown-flag", page, line, f"`{program} {flag}`: nothing in the code is called {flag[2:]}, in any spelling.", text)
        self.undocumented_flags(documented)

    def undocumented_flags(self, documented):
        """Flags that the parser defines and no page mentions, when the pages mention most of the others."""
        defined = {f: p for f, p in self.facts.defined_flags().items() if len(f) > 4 and f not in ("--help", "--version")}
        if len(defined) < 5 or len(documented) != 1:
            return
        pages = " ".join("\n".join(p.lines) for p in self.pages)
        absent = {f: p for f, p in defined.items() if not re.search(re.escape(f) + r"(?![\w-])", pages)}
        self.report.checked += len(defined)
        if absent and len(absent) <= 0.4 * len(defined):
            path, line = next(iter(absent.values()))
            self.add(LOW, "undocumented-flag", path, line, f"{len(absent)} of {len(defined)} options are in the code and on no page: {', '.join(sorted(absent)[:10])}{' and more' if len(absent) > 10 else ''}.")

    # environment variables

    def check_env(self):
        reads, examples = self.facts.env_reads(), self.facts.env_examples()
        listed = {name for names in examples.values() for name in names}
        if not reads and not examples:
            return
        words, spelled = self.facts.words, self.facts.spellings
        prefixes = {squash(n.split("_")[0]) for n in [*reads, *listed] if "_" in n}

        def used(name):
            if name in words or squash(name) in spelled:
                return True
            parts = name.split("_")
            if words & {"auto_envvar_prefix", "AutomaticEnv", "SetEnvPrefix", "env_prefix", "envPrefix", "EnvironmentPrefix", "AddEnvironmentVariables"} and squash(parts[-1]) in spelled:
                return True  # a library builds the names from the option names
            return any(len(squash("_".join(parts[i:]))) > 4 and squash("_".join(parts[i:])) in spelled for i in range(1, len(parts)))

        loaded = any("env_file" in (self.facts.read(f) or "") for f in self.facts.named(r"compose[\w.-]*\.ya?ml$"))
        for path, names in examples.items():
            for name, line in names.items():
                self.report.checked += 1
                if not KNOWN_ENV.match(name) and not used(name):
                    self.add(LOW if loaded else MEDIUM, "dead-variable", path, line, f"{name} is in the example file, but nothing in the repository uses the name." + (" A container may read it through env_file." if loaded else " Remove it, or find out what stopped reading it."))
        mentioned = set()
        for page in self.pages:
            mentioned |= set(re.findall(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b|\b[A-Z]{4,}\b", "\n".join(page.lines)))
            for line, name, row in self.env_mentions(page):
                self.report.checked += 1
                if name in listed or used(name) or KNOWN_ENV.match(name) or re.match(r"(?:YOUR|MY|SOME|EXAMPLE|FOO|XXX)_", name):
                    continue
                if squash(name.split("_")[0]) in prefixes:
                    close = next(iter(difflib.get_close_matches(name, [*reads, *listed], 1, 0.8)), "")
                    self.add(MEDIUM, "unknown-variable", page, line, f"{name} is documented, but nothing in the repository reads it." + (f" Did you mean {close}?" if close else ""), row)
        if examples:
            for path, names in examples.items():
                folder = path.rpartition("/")[0]
                nearest = [(n, places) for n, places in sorted(reads.items()) if any(self.nearest_example(p, examples) == path for p, _, _ in places)]
                hidden = [(n, places) for n, places in nearest if n not in listed and n not in mentioned and not KNOWN_ENV.match(n) and not all(d for _, _, d in places) and len(n) > 3 and n.upper() == n
                          and not all(re.search(r"(^|/)(scripts?|tools?|config|migrations?|e2e|\.\w+|build|deploy\w*|ci|__mocks__|playground)/|(^|/)[\w.-]*config\.\w+$", p) for p, _, _ in places)]
                self.report.checked += len(nearest)
                if hidden and len(names) >= 3:
                    first = hidden[0][1][0]
                    self.add(LOW, "undocumented-variable", path, 1, f"The code reads {len(hidden)} variable{'s' if len(hidden) > 1 else ''} without a default that no example file and no page names: {', '.join(n for n, _ in hidden[:8])}{' and more' if len(hidden) > 8 else ''}.",
                             f"for example {hidden[0][0]} at {first[0]}:{first[1]}" + (f" (under {folder})" if folder else ""))

    @staticmethod
    def nearest_example(path, examples):
        folder = path.rpartition("/")[0]
        while True:
            found = next((e for e in examples if e.rpartition("/")[0] == folder), None)
            if found or not folder:
                return found
            folder = folder.rpartition("/")[0]

    @staticmethod
    def env_mentions(page):
        """(line, name, text) where a page clearly names an environment variable."""
        for code in page.codes:
            if code.lang in docpages.SHELL or code.lang in ("env", "dotenv", "ini", "", "properties"):
                for offset, row in enumerate(code.text.split("\n")):
                    for name in re.findall(r"(?:^|\s|export\s|-e\s|--env\s|ENV\s)([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)=", row):
                        if not re.search(rf"\$\{{?{name}\b|^\s*#", code.text if f"{name}=$(" in row else row):
                            local = re.search(rf"\$\{{?{name}\b", code.text)
                            if not local:
                                yield code.line + offset, name, row
        for span in page.spans:
            match = re.fullmatch(r"\$?\{?([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\}?(?:=.*)?", span.text)
            if match and re.search(r"\benv(?:ironment|\b)|\bexport\b|variable", span.row + " " + span.heading, re.I) and not MAKING.search(span.row):
                yield span.line, match.group(1), span.row

    # versions

    def check_versions(self):
        pattern = re.compile(r"\b(Node(?:\.?js)?|Python|Go(?:lang)?|Rust)\s*(?:version\s*)?(>=|\u2265|>|=>|~|\^)?\s*v?(\d+(?:\.\d+){0,2})(?:\.x)?\s*(\+|or (?:later|newer|higher|above|greater)|and (?:later|newer|above|up|higher))?(?![\w.]*\d)", re.I)
        names = {"node": "Node.js", "python": "Python", "go": "Go", "golang": "Go", "rust": "Rust"}
        for page in self.pages:
            if not OPERATIONS.search(page.path):
                continue
            floors = self.facts.runtime_floor(page.path.rpartition("/")[0])
            if not floors:
                continue
            for line, row, heading in page.prose:
                for match in pattern.finditer(re.sub(r"[`*]|\]\([^)]*\)|\[", "", row)):
                    if not (match.group(2) or match.group(4) or re.search(r"\b(?:requir\w*|need\w*|prerequisite\w*|minimum|at least)\b", row + " " + heading, re.I)):
                        continue
                    name = names[re.sub(r"\W|js", "", match.group(1).lower()) or "node"]
                    if name not in floors or match.group(1) == "go":
                        continue
                    floor, path = floors[name]
                    said = tuple(map(int, match.group(3).split(".")[:2]))
                    self.report.checked += 1
                    size = min(len(said), len(floor)) if len(said) > 1 else 1
                    if name != "Node.js" and len(said) < 2:
                        continue
                    if said[:size] < floor[:size] and not re.search(r"\b(?:drop\w*|no longer|older|until|before|support for)\b", row, re.I):
                        self.add(HIGH, "version-too-old", page, line, f"The page asks for {name} {match.group(3)}{' or newer' if match.group(2) or match.group(4) else ''}, but {path} refuses anything below {'.'.join(map(str, floor))}.", row)
                    elif said[:size] > floor[:size] and (match.group(2) or match.group(4)):
                        self.add(LOW, "version-differs", page, line, f"The page asks for {name} {match.group(3)}, {path} accepts {'.'.join(map(str, floor))} and newer.", row)
        self.own_versions()

    def own_versions(self):
        for name, (version, path) in self.facts.own_versions().items():
            quoted = re.escape(name)
            pattern = re.compile(rf"(?:(?:npm (?:i|install)|yarn add|pnpm add|bun add)\s[^\n]*(?<![\w/@-]){quoted}@|pip install [^\n]*(?<![\w-]){quoted}==|^{quoted}\s*=\s*(?:\{{\s*version\s*=\s*)?\"|(?:unpkg\.com|cdn\.jsdelivr\.net/npm)/{quoted}@)[\^~=v]*(\d+(?:\.\d+)+)", re.M)
            current = tuple(int(n) for n in re.findall(r"\d+", version)[:3])
            for page in self.pages:
                for match in pattern.finditer("\n".join(page.lines)):
                    said = tuple(int(n) for n in match.group(1).split(".")[:3])
                    self.report.checked += 1
                    line = "\n".join(page.lines).count("\n", 0, match.start(1)) + 1
                    if said > current[:len(said)]:
                        self.add(MEDIUM, "version-ahead", page, line, f"The page installs {name} {match.group(1)}, but {path} is at {version}.", match.group())
                    elif said[0] < current[0] or current[0] == 0 and said[:1] == (0,) and said[1] < current[1]:
                        self.add(LOW, "version-behind", page, line, f"The page installs {name} {match.group(1)}, {path} is at {version}: readers of this page get an old release.", match.group())

    # imports in examples

    def python(self):
        if not hasattr(self, "_python"):
            self._python = docexports.PythonExports(self.facts.known, self.facts.read)
        return self._python

    def check_imports(self):
        python = self.python()
        packages = docexports.packages(self.facts.files, self.facts.read)
        script = docexports.ScriptExports(self.facts.known, self.facts.read, packages)
        for page in self.pages:
            for code in page.codes:
                around = f"{code.lead} {code.heading}"
                if re.search(r"\b(?:before|old|previous\w*|deprecat\w*|removed|renamed|instead of|no longer|legacy|v\d+ code|don'?t|incorrect|wrong|bad)\b", around, re.I) or re.search(r"(?:#|//)\s*(?:before|old|wrong|bad|deprecated|removed)\b|[\u274c]", code.text, re.I):
                    continue
                if code.lang in ("python", "py", "python3", "pycon", "ipython", "") and python.roots and re.search(r"\bimport\b", code.text):
                    self.python_block(page, code, python)
                elif code.lang in ("js", "jsx", "ts", "tsx", "javascript", "typescript", "vue", "svelte", "mjs", "astro", "mdx") and packages:
                    self.script_block(page, code, script)

    def python_block(self, page, code, python):
        for offset, module, names in docexports.python_imports(code.text):
            top = module.partition(".")[0]
            if len(python.roots.get(top, ())) != 1:
                continue
            row = code.text.split("\n")[offset].strip() if offset < code.text.count("\n") + 1 else ""
            path = python.module(module)
            self.report.checked += 1
            if path == "":
                parent, _, last = module.rpartition(".")
                if parent and not self.python_parent_known(python, parent):
                    continue
                self.add(HIGH, "missing-module", page, code.line + offset, f"The example imports {module}, and the package has no such module.", row)
                continue
            for name in names:
                if python.has(module, name) is False:
                    other = next((f for f in self.where_python(python, module.partition(".")[0], name)), "")
                    self.add(HIGH, "missing-export", page, code.line + offset, f"{module} has no {name}." + (f" It is defined in {other}." if other else ""), row)

    @staticmethod
    def python_parent_known(python, parent):
        path = python.module(parent)
        return path is not None and (not path or python.names(path) is not None)

    def where_python(self, python, top, name):
        for path in self.facts.files:
            if path.startswith(python.roots[top][0] + "/") and path.endswith(".py") and re.search(rf"^(?:class|def|async def) {re.escape(name)}\b|^{re.escape(name)}\s*[:=]", self.facts.read(path) or "", re.M):
                yield path

    def script_block(self, page, code, script):
        for offset, module, names in docexports.script_imports(code.text):
            path = script.entry(module)
            if not path or path.endswith(".vue"):
                continue
            known = script.names(path)
            self.report.checked += 1
            if known is None or not known:
                continue
            for name in names:
                if name not in known:
                    close = next(iter(difflib.get_close_matches(name, known, 1, 0.8)), "")
                    if name == "default":
                        self.add(MEDIUM, "missing-export", page, code.line + offset, f"'{module}' has no default export ({path}).", code.text.split("\n")[offset].strip())
                    else:
                        self.add(HIGH, "missing-export", page, code.line + offset, f"'{module}' does not export {name} ({path})." + (f" Did you mean {close}?" if close else ""), code.text.split("\n")[offset].strip())

    # option tables

    def check_options(self):
        """Names in the first column of a table about options or settings that occur nowhere in the code."""
        spelled = None
        for page in self.pages:
            tables = defaultdict(list)
            for line, header, cells, heading in page.tables:
                match = re.fullmatch(r"\W*`-{0,2}([A-Za-z][\w.-]{3,})`\W*", cells[0]) if cells else None
                if match and header and re.search(r"\b(?:option|setting|key|parameter|param|prop|property|field|config\w*|argument|flag|variable)s?\b", header[0], re.I):
                    tables[(tuple(header), heading)].append((line, match.group(1), cells))
            for rows in tables.values():
                if len(rows) < 3:
                    continue
                spelled = self.facts.spellings if spelled is None else spelled
                absent = [(line, name) for line, name, cells in rows if squash(name.rpartition(".")[2]) not in spelled and squash(name.replace(".", "_")) not in spelled]
                self.report.checked += len(rows)
                if absent and len(absent) <= 0.34 * len(rows):  # more: the table describes something outside this repository
                    for line, name in absent:
                        self.add(MEDIUM, "unknown-option", page, line, f"`{name}` is documented as an option, but the name occurs nowhere in the code, in any spelling. The other {len(rows) - len(absent)} names of this table do.", page.lines[line - 1])

    # paths and trees

    def check_paths(self):
        candidates = []
        for page in self.pages:
            for span in page.spans if not self.foreign(page) else ():
                text = span.text.replace("\\", "/")
                text = re.sub(r"(?::\d+(?:-\d+)?|#L?\d+\S*)$", "", text).removeprefix("./")
                if not re.fullmatch(r"[\w.@()+-]+(?:/[\w.@()+-]+)+/?", text) or PLACEHOLDER.search(text) or MAKING.search(span.row) or MAKING.search(span.heading):
                    continue
                top = text.partition("/")[0]
                if top not in self.facts.folders or not re.search(r"\.[A-Za-z]\w{0,9}$", text.rstrip("/")) or EXAMPLE_ENV.search(text) or re.search(r"\.(?:org|com|io|dev|net|app)$|@[^/]*$|^\.(?:claude|vscode|cursor|idea)/settings", text):
                    continue
                if top in ("docs", "src", "test", "tests", "app", "lib", "config", "scripts", "public", "pages") and "/" in page.path and not OPERATIONS.search(page.path) and page.path.partition("/")[0] in ("docs", "doc", "documentation", "website", "www", "site") \
                        and not any(f.endswith("/" + text.rpartition("/")[2]) for f in self.facts.known):
                    continue  # a user guide that speaks of the reader's project
                self.report.checked += 1
                if not self.exists(text.rstrip("/"), page.path):
                    candidates.append((page, span, text))
            for code in page.codes:
                self.tree(page, code)
        for page, span, text in candidates:
            if self.ignored(text) or any(part in ("dist", "build", "out", "target", "coverage", "node_modules", ".next", "bin", "obj") for part in text.split("/")[:-1]):
                continue
            stem = re.sub(r"\.\w+$", "", text)
            if any(f.startswith(stem + ".") for f in self.facts.known) and re.search(r"\.(js|mjs|cjs|css|d\.ts)$", text):
                continue  # the built form of a source file
            same = [f for f in sorted(self.facts.known) if f.rpartition("/")[2] == text.rpartition("/")[2]]
            if len(same) == 1:
                self.add(MEDIUM, "moved-file", page, span.line, f"`{text}` does not exist. The repository has {same[0]}.", span.row)
            else:
                self.add(MEDIUM, "missing-file", page, span.line, f"`{text}` does not exist.", span.row)

    def tree(self, page, code):
        """A directory tree drawn with box characters, compared entry by entry when most of it exists."""
        if not re.search(r"[\u251c\u2514]\u2500|^[ \t]*[|+`]--", code.text, re.M) or MAKING.search(code.lead):
            return
        stack, entries, top = [], [], ""
        for offset, row in enumerate(code.text.split("\n")):
            match = re.match(r"([\s\u2502\u251c\u2514\u2500\u00a0|+`-]*)([^\s#]+(?: [^\s#(<\u2190\u2014-]+)*)", row)
            if not match or not match.group(2):
                continue
            depth, name = len(match.group(1)), re.split(r"\s{2,}|\t| #| //| <-| \u2190| - | \u2014 ", match.group(2))[0].strip()
            if not match.group(1).strip():
                stack, top = [], name.strip("/.")
                continue
            while stack and stack[-1][0] >= depth:
                stack.pop()
            clean = name.rstrip("/")
            if not re.fullmatch(r"[\w.@()\[\]+-]+(?:/[\w.@()\[\]+-]+)*", clean) or set(clean) <= {"."}:
                stack.append((depth, None))
                continue
            entries.append((code.line + offset, [n for _, n in stack] + [clean], row, name.endswith("/")))
            stack.append((depth, clean))
        entries = [(line, "/".join(parts), row) for line, parts, row, _ in entries if None not in parts and not PLACEHOLDER.search("/".join(parts))]
        if len(entries) < 4:
            return
        base = page.path.rpartition("/")[0]
        best = max(("", base, top, f"{base}/{top}".strip("/")), key=lambda b: sum(self.there(b, p) for _, p, _ in entries))
        absent = [(line, p, row) for line, p, row in entries if not self.there(best, p)]
        self.report.checked += len(entries)
        if not absent or len(absent) > 0.34 * len(entries):
            return
        gone = {p for _, p, _ in absent}
        for line, path, row in absent:
            full = f"{best}/{path}".strip("/")
            if path.rpartition("/")[0] not in gone and not self.ignored(full) and not re.search(r"(^|/)(node_modules|dist|build|\.env[\w.]*|coverage|target|out|venv|\.venv)(/|$)", path) and not re.search(r"generated|optional|gitignored?|created", row, re.I):
                self.add(MEDIUM, "tree-out-of-date", page, line, f"The tree lists {full}, which does not exist. The other {len(entries) - len(absent)} entries of this tree do.", row)

    def there(self, base, path):
        full = posixpath.normpath(f"{base}/{path}".strip("/"))
        return full in self.facts.known or full in self.facts.folders


def compare(root, args, report):
    """Runs the checks on the merge base too, and keeps what is new on this branch."""
    start = apei_report.merge_base(root, args.base)
    if start is None:
        report.findings = []  # nobody can tell which of them are new
        report.skip(args.base, "git does not know this ref")
        return
    try:
        done = subprocess.run(["git", "archive", "--format=tar", start], cwd=root, capture_output=True, stdin=subprocess.DEVNULL)
    except OSError:
        done = None
    if done is None or done.returncode:
        report.findings = []
        report.skip(args.base, "git archive failed")
        return
    with tempfile.TemporaryDirectory(prefix="doc-drift-", ignore_cleanup_errors=True) as folder:
        with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
            for member in archive:
                target = Path(folder, member.name).resolve()
                if member.isfile() and target.is_relative_to(Path(folder).resolve()):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.extractfile(member).read())
        before = apei_report.Report("doc-drift")
        Drift(Facts(Path(folder), args.exclude), before, args.only, args.all_pages).run()
    known = {(f["rule"], f["path"], f["message"], f["evidence"]) for f in before.findings + before.allowed}
    report.findings = [f for f in report.findings if (f["rule"], f["path"], f["message"], f["evidence"]) not in known]
    report.note(f"{len(known)} findings that were there before this branch are left out.") if known else None


def main():
    parser = argparse.ArgumentParser(description="Compares commands, flags, variables, versions, imports, options, and paths in the documentation with the repository.")
    parser.add_argument("path", nargs="?", default=".", help="the repository (default: current directory)")
    parser.add_argument("--base", metavar="REF", help="only drift that is new since this branch left REF")
    parser.add_argument("--only", type=lambda v: set(v.split(",")), default=set(), metavar="LIST", help=f"some of: {', '.join(CHECKS)}")
    parser.add_argument("--all-pages", action="store_true", help="also changelogs, blog posts, migration guides, design documents, and templates")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if args.only - set(CHECKS):
        parser.error(f"--only takes {', '.join(CHECKS)}")
    report = apei_report.Report("doc-drift", "statement")
    root = Path(args.path)
    if not root.is_dir():
        report.skip(root, "is not a folder: give the repository, because a page is compared with the code")
        return report.finish(args)
    drift = Drift(Facts(root, args.exclude), report, args.only, args.all_pages)
    if not drift.pages:
        if args.base:
            return report.finish(args)
        report.skip(root, "no documentation page (Markdown or reStructuredText) found")
        return report.finish(args)
    drift.run()
    if args.base:
        compare(root, args, report)
    report.note(f"Pages read: {len(drift.pages)}")
    if not report.checked and not args.base:
        report.skip(root, "the pages hold no command, option, variable, version, import, or path that can be compared")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
