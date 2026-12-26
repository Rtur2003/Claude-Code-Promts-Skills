#!/usr/bin/env python3
"""Sorts the rules in CLAUDE.md, AGENTS.md, and other agent instructions: which could a tool enforce, which are out of date?

    sort_rules.py                   the project
    sort_rules.py --all             also list the rules that need judgment, and stay
    sort_rules.py --base main       only rules that this branch added
    sort_rules.py --files docs/AGENT.md    another instruction file
    sort_rules.py --emit CLAUDE.md:12      print a ready check for the rule on this line (no line: for every rule that can have one)

It reads the instruction files and the configuration of linters, formatters, hooks, and CI. Nothing is executed.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = sorted, nothing contradicts, 1 = a contradiction or a dead command (or MEDIUM with --strict), 2 = no instruction file, or one could not be read.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import emit_checks  # noqa: E402
import layout_settings  # noqa: E402
from rule_topics import TOPICS  # noqa: E402

FILES = re.compile(r"(?:^|/)(?:CLAUDE(?:\.local)?|AGENTS(?:\.override)?|GEMINI|AGENT|CONVENTIONS)\.md$|(?:^|/)\.claude/rules/.+\.md$|(?:^|/)\.cursor/rules/.+\.mdc?$|(?:^|/)\.(?:cursorrules|windsurfrules|clinerules)$|(?:^|/)\.github/(?:copilot-instructions\.md|instructions/.+\.md)$")
NOT_OURS = re.compile(r"(?:^|/)(?:node_modules|vendor|third_party|tests?|testdata|fixtures?|examples?|templates?|scaffolds?|dist|build|skills|translations|i18n)/")

STRONG = re.compile(r"\b(?:must(?: not)?|never|always|do not|don't|shall|should(?:n't| not)?|avoid|ensure|make sure|required|forbidden|prohibited|not allowed|mandatory|cannot|can't|only)\b", re.I)
VERBS = set("""use run keep write add follow put place check test name call create prefer remove delete update read import export return handle validate log commit push open close
include exclude document format lint sort order group limit wrap split extract reuse mark set pass define declare avoid ensure respect apply stick start stop ask confirm verify review
load store cache mock cover assert build install pin bump tag merge rebase squash sign match return treat consider think leave stay do make take look show explain respond reply answer
type annotate comment describe refactor fix edit modify change change touch generate register implement extend compose colocate co-locate minimize maximise maximize preserve maintain escape sanitize default""".split())
STYLE_SECTION = re.compile(r"styl|format|convention|lint|naming|rule|guideline|standard|practice|commit|don't|do not|never|always|must", re.I)
LANGUAGES = (("python", r"\bpython\b|\.py\b|\bpytest\b"), ("go", r"\bgolang\b|\bgo (?:code|files?)\b|\.go\b"), ("rust", r"\brust\b|\.rs\b|\bcargo\b"), ("js", r"\btypescript\b|\bjavascript\b|\bts\b|\bjs\b|\.tsx?\b|\.jsx?\b|\breact\b"),
             ("css", r"\bcss\b|\bscss\b|\btailwind"), ("ruby", r"\bruby\b|\.rb\b"), ("java", r"\bjava\b|\.java\b"), ("kotlin", r"\bkotlin\b|\.kt\b"), ("swift", r"\bswift\b"), ("yaml", r"\bya?ml\b"), ("sql", r"\bsql\b"), ("markdown", r"\bmarkdown\b|\.md\b"), ("shell", r"\bbash\b|\bshell\b|\.sh\b"), ("html", r"\bhtml\b"), ("c", r"\bc\+\+|\.cpp\b|\bc code\b"), ("json", r"\bjson\b"), ("php", r"\bphp\b"))


LAYOUT = re.compile(r"\W*(?:in \w+,? |(?:for )?(?:all |our )?(?:python|typescript|javascript|js|ts|go|rust|java|css|html)(?: (?:code|files?))?:? )?(?:indent\w*|tabs?|strings?|quotes?|semi-?colons?|lines?|line (?:length|width)|max\w*|trailing commas?|single|double|(?:\d|two|four|eight)[- ]spaces?|spaces|no (?:semi|tabs|trailing))\b", re.I)


class Rule:
    def __init__(self, path, line, text, section, strong):
        self.path, self.line, self.text, self.section, self.strong = path, line, text, section, strong

    def plain(self):
        return re.sub(r"[*_`]", "", self.linkless())

    def linkless(self):
        return re.sub(r"\]\([^()\s]*\)", "]", self.text)

    def languages(self):
        text = re.sub(r"[\w./-]+\.mdc?\b", "", self.text)
        return {name for name, pattern in LANGUAGES if re.search(pattern, text, re.I)}

    def language(self):
        """The language that the rule, or failing that its headings, name. More than one counts as none."""
        for source in (self.text, re.sub(r"[\w./-]+\.mdc?\b", "", self.section)):
            found = {name for name, pattern in LANGUAGES if re.search(pattern, source, re.I)}
            if found:
                return found.pop() if len(found) == 1 else ""
        return ""


# ---------------------------------------------------------------- instruction files

def read_rules(path, text):
    """(rules, number of other statements). Code, tables, headings, and comments are left out."""
    lines, rules, others, headings, block = text.split("\n"), [], 0, [], []
    at = 0
    if lines and lines[0].strip() == "---":
        at = next((i + 1 for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
    fence, comment = "", False

    def flush():
        nonlocal others
        if not block:
            return
        first, words = block[0][0], " ".join(part.strip() for _, part in block)
        item = re.match(r"\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?", block[0][1])
        words = words[item.end() - len(block[0][1]) + len(block[0][1].lstrip()):] if item else words
        section = " > ".join(h for _, h in headings)
        for offset, sentence in sentences(words):
            strong = bool(STRONG.search(sentence))
            line = line_of(block, offset, bool(item))
            if is_rule(sentence, bool(item), section, strong):
                rules.append(Rule(path, line, sentence.strip(), section, strong))
            elif len(sentence.split()) > 2:
                others += 1
        block.clear()

    for number in range(at, len(lines)):
        line = lines[number]
        stripped = line.strip()
        if fence:
            fence = "" if stripped.startswith(fence) else fence
            continue
        if comment or stripped.startswith("<!--"):
            comment = "-->" not in stripped
            continue
        mark = re.match(r"(`{3,}|~{3,})", stripped)
        if mark:
            flush()
            fence = mark.group(1)
            continue
        heading = re.match(r"(#{1,6})\s+(.*)", stripped)
        if heading:
            flush()
            level = len(heading.group(1))
            headings[:] = [h for h in headings if h[0] < level] + [(level, heading.group(2).strip("# "))]
            continue
        if not stripped or stripped.startswith("|") or re.fullmatch(r"[-*_=\s]{3,}", stripped):
            flush()
            continue
        if re.match(r"\s*(?:[-*+]|\d+[.)])\s+", line):
            flush()
        block.append((number + 1, line))
    flush()
    return rules, others


def line_of(block, offset, item):
    if item and len(block) == 1:
        return block[0][0]
    used = 0
    for number, part in block:
        used += len(part.strip()) + 1
        if offset < used:
            return number
    return block[-1][0]


def sentences(text):
    """(offset, sentence). A dot inside code or a file name does not end one."""
    masked = re.sub(r"`[^`]*`|\([^()]*\)|\be\.g\.|\bi\.e\.|\betc\.|\bvs\.", lambda m: "x" * len(m.group()), text)
    start = 0
    for match in re.finditer(r"[.!?](?:\*\*|\")?\s+(?=[A-Z*`\"])", masked):
        yield start, text[start:match.end()].strip()
        start = match.end()
    if text[start:].strip():
        yield start, text[start:].strip()


def is_rule(sentence, item, section, strong):
    label = re.sub(r"^\*\*[^*]{1,60}\*\*\s*[:.–-]?\s*", "", sentence) if item else sentence
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", label)
    if not words or sentence.endswith(":") and len(sentence) < 60 or sentence.endswith("?"):
        return False
    first = words[0].lower()
    if first in ("this", "these", "it", "they", "some", "because", "since", "there", "both", "that", "otherwise", "ci") and not re.search(r"\b(?:must|never|always)\b", sentence, re.I):
        return False
    if len(words) <= 14 and LAYOUT.match(label) and any(stated_value(t, label) for t in ("indentation", "quotes", "semicolons", "line length", "trailing commas")):
        return True
    if first in VERBS and (item or strong or len(words) < 30):
        return True
    if strong:
        return True
    return item and (first == "no" or bool(STYLE_SECTION.search(section)) and len(words) < 25 and not re.match(r"[`\w./-]+\s*[:–-]\s", label))


# ---------------------------------------------------------------- what is enforced already

class Project:
    """The configuration files of linters, formatters, hooks, and CI, as text."""

    KNOWN = (("eslint", r"(?:^|/)(?:\.eslintrc(?:\.\w+)?|eslint\.config\.\w+)$"), ("prettier", r"(?:^|/)(?:\.prettierrc(?:\.\w+)?|prettier\.config\.\w+)$"), ("biome", r"(?:^|/)biome\.jsonc?$"), ("editorconfig", r"(?:^|/)\.editorconfig$"), ("tsconfig", r"(?:^|/)tsconfig[\w.-]*\.json$"),
             ("ruff", r"(?:^|/)\.?ruff\.toml$"), ("flake8", r"(?:^|/)\.flake8$"), ("mypy", r"(?:^|/)\.?mypy\.ini$"), ("pyright", r"(?:^|/)pyrightconfig\.json$"), ("pylint", r"(?:^|/)\.?pylintrc$"), ("isort", r"(?:^|/)\.isort\.cfg$"), ("golangci", r"(?:^|/)\.golangci\.\w+$"),
             ("rustfmt", r"(?:^|/)(?:\.?rustfmt|Cargo)\.toml$"), ("clippy", r"(?:^|/)\.?clippy\.toml$"), ("gofmt", r"(?:^|/)go\.mod$"), ("precommit", r"^\.pre-commit-config\.ya?ml$"), ("lefthook", r"(?:^|/)\.?lefthook(?:-local)?\.\w+$"), ("lintstaged", r"(?:^|/)(?:\.lintstagedrc(?:\.\w+)?|lint-staged\.config\.\w+)$"),
             ("commitlint", r"(?:^|/)(?:\.commitlintrc(?:\.\w+)?|commitlint\.config\.\w+)$"), ("stylelint", r"(?:^|/)(?:\.stylelintrc(?:\.\w+)?|stylelint\.config\.\w+)$"), ("markdownlint", r"(?:^|/)\.markdownlint[\w.-]*$"), ("rubocop", r"(?:^|/)\.rubocop\.yml$"), ("swiftlint", r"(?:^|/)\.swiftlint\.yml$"),
             ("swiftformat", r"(?:^|/)\.swiftformat$"), ("ktlint", r"(?:^|/)\.ktlint$"), ("detekt", r"(?:^|/)detekt[\w.-]*\.yml$"), ("checkstyle", r"(?:^|/)checkstyle[\w.-]*\.xml$"), ("php-cs-fixer", r"(?:^|/)\.php-cs-fixer(?:\.dist)?\.php$"), ("clang-format", r"(?:^|/)\.clang-format$"), ("dprint", r"(?:^|/)\.?dprint\.jsonc?$"),
             ("ls-lint", r"(?:^|/)\.ls-lint\.yml$"), ("depcruise", r"(?:^|/)\.dependency-cruiser\.\w+$"), ("importlinter", r"(?:^|/)\.importlinter$"), ("vale", r"(?:^|/)\.vale\.ini$"), ("gitleaks", r"(?:^|/)\.gitleaks\.toml$"), ("knip", r"(?:^|/)knip\.\w+$"), ("package", r"(?:^|/)package\.json$"), ("pyproject", r"(?:^|/)(?:pyproject\.toml|setup\.cfg|tox\.ini)$"),
             ("ci", r"^(?:\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.yml|\.circleci/config\.yml|azure-pipelines\.yml|Jenkinsfile)$"), ("settings", r"(?:^|/)\.claude/settings\.json$"), ("hookscripts", r"(?:^|/)(?:\.claude/hooks/[^/]+|\.husky/[^/]+)$"), ("coverage", r"(?:^|/)(?:jest|vitest|vite)\.config\.\w+$|(?:^|/)\.(?:coveragerc|nycrc)(?:\.\w+)?$|(?:^|/)codecov\.yml$"), ("make", r"(?:^|/)(?:GNU)?[Mm]akefile$|(?:^|/)[Jj]ustfile$|(?:^|/)[Tt]askfile\.ya?ml$"))

    def __init__(self, root, names):
        self.root, self.names, self.texts = root, set(names), {}
        self.partial = unchecked(root)
        self.names |= self.partial
        for tool, pattern in self.KNOWN:
            found = sorted((n for n in names if re.search(pattern, n) and not NOT_OURS.search(n)), key=lambda n: (n.count("/"), n))[:40]
            for name in found:
                text = apei_report.read_text(root / name, 1_000_000)
                if text is not None:
                    self.texts.setdefault(tool, []).append((name, text))
        self.embedded()
        self.permissions = {"deny": [], "ask": []}
        self.hooks = []
        for name, text in self.texts.get("settings", []):
            try:
                data = json.loads(text)
            except (ValueError, RecursionError):
                continue
            for kind in self.permissions:
                self.permissions[kind] += [(name, str(r)) for r in (data.get("permissions") or {}).get(kind) or []]
            self.hooks += [(name, json.dumps(data.get("hooks") or {}))]
        self.hooks += self.texts.get("hookscripts", [])
        self.scripts = {}
        outside = [n for n in names if n.endswith("package.json") and NOT_OURS.search(n) and not re.search(r"(?:^|/)(?:node_modules|vendor)/", n)][:300]  # a line may well name a script of an example
        for name, text in self.texts.get("package", []) + [(n, apei_report.read_text(root / n, 1_000_000) or "{}") for n in outside]:
            try:
                self.scripts[name] = set(json.loads(text).get("scripts") or {})
            except (ValueError, AttributeError, RecursionError):
                self.scripts[name] = None
        self.targets = {"make": set(), "just": set()}
        for name, text in self.texts.get("make", []):
            kind = "just" if "just" in name.lower().rsplit("/", 1)[-1] else "make"
            for line in re.findall(r"^@?([\w.%/ -]+?)(?:[ \t]+[^:=\n]*)?:(?!=)", text, re.M):
                self.targets[kind] |= set(line.split())
            self.targets[kind] |= set(re.findall(r"^alias ([\w-]+)", text, re.M))

    def embedded(self):
        """Tools that are configured inside package.json, pyproject.toml, or the pre-commit file."""
        for name, text in self.texts.get("package", []):
            for tool, key in (("eslint", r'"eslintConfig"'), ("prettier", r'"prettier"\s*:\s*[{"]'), ("commitlint", r'"commitlint"\s*:\s*\{'), ("lintstaged", r'"lint-staged"\s*:\s*[{\[]'), ("coverage", r'"coverageThreshold"'), ("stylelint", r'"stylelint"\s*:\s*\{'), ("knip", r'"knip"\s*:\s*[{"]')):
                if re.search(key, text):
                    try:
                        text_of = json.dumps(json.loads(text)[key.split('"')[1]], indent=1)
                    except (ValueError, KeyError, TypeError, RecursionError):
                        text_of = text
                    self.texts.setdefault(tool, []).append((name, text_of))
        for name, text in self.texts.get("pyproject", []):
            for tool, key in (("ruff", r"\[tool\.ruff"), ("black", r"\[tool\.black\]"), ("isort", r"\[tool\.isort\]|^\[isort\]"), ("mypy", r"\[tool\.mypy\]|^\[mypy\]"), ("pyright", r"\[tool\.(?:based)?pyright\]"), ("flake8", r"^\[flake8\]"), ("pylint", r"\[tool\.pylint"), ("coverage", r"fail[_-]under"), ("importlinter", r"\[tool\.importlinter\]"), ("bandit", r"\[tool\.bandit"), ("commitizen", r"\[tool\.commitizen\]")):
                if re.search(key, text, re.M):
                    self.texts.setdefault(tool, []).append((name, text))
        for source in ("precommit", "ci"):
            for name, text in self.texts.get(source, []):
                for tool in ("gitleaks", "trufflehog", "detect-secrets", "semgrep", "bandit", "commitizen", "commitlint", "codeql", "black", "isort", "axe", "pa11y", "lighthouse", "gofmt", "goimports", "interrogate", "pydocstyle"):
                    if re.search(r"(?<![a-z])" + tool + r"(?![a-z])", text):
                        self.texts.setdefault(tool, []).append((name, text))

    def enforced_by(self, checks, language, text="", modules=(), home="", named=frozenset()):
        """(name of the check, file) for the first check that is switched on for the folder of the rule, or None."""
        for check in checks:
            tool, _, rule = check.partition(":")
            if TOOL_LANGUAGE.get(tool) and (language and language not in TOOL_LANGUAGE[tool] or named and not named & TOOL_LANGUAGE[tool]):
                continue
            if check == "deny:Read(" and not re.search(r"\b(?:read|open|cat)\b", text, re.I):
                continue  # it does not stop a commit
            found = self.gate(text) if tool == "gate" else self.one(tool, rule, home)
            if found and (not modules or self.names_one(found[1], modules)):
                return found
        return None

    def gate(self, text):
        """A hook or CI job that runs what the rule names: tests, linter, types, build, format."""
        wanted = [pattern for word, pattern in GATES if re.search(word, text, re.I)]
        commands = [re.sub(r"^(?:(?:npm|pnpm|yarn|bun|npx|uv|hatch|poetry) )(?:run )?", "", c).split(" -")[0].strip() for c in re.findall(r"`([^`]*[a-z] [^`]*)`", text)]
        for source in ("hookscripts", "lefthook", "precommit", "ci"):
            for name, held in self.texts.get(source, []):
                if source == "hookscripts" and not re.search(r"pre-?(?:commit|push)|stop", name, re.I):
                    continue
                if wanted and all(re.search(pattern, held, re.I) for pattern in wanted) and (not commands or any(c in held for c in commands)):
                    return ("CI" if source == "ci" else "a git hook", name)
        return None

    def names_one(self, where, modules):
        """A ban on imports covers this rule only when the configuration names the same module."""
        text = apei_report.read_text(self.root / where, 1_000_000) or ""
        return any(m.strip("*/") in text for m in modules)

    def near(self, tool, home):
        """Files of a tool that speak for this folder: its own, one above it, or one below it, but not a neighbour's."""
        for name, text in self.texts.get(tool, []):
            place = name.rsplit("/", 1)[0] if "/" in name else ""
            if not place or not re.match(r"\.\w|scripts?/|tools?/", name) and (f"{home}/".startswith(f"{place}/") or not home or f"{place}/".startswith(f"{home}/")):
                yield name, text

    def runs(self, tool):
        """Something in the project starts the formatter, so its defaults have an effect."""
        words = {"prettier": r"\bprettier(?![\w-])[\"' ]*(?:,\s*[\"'])?(?:-|\.|\S*[*/])|mirrors-prettier|pretty-quick", "biome": r"\bbiome(?:js/biome)?(?:@\S+)? (?:format|check|ci)\b|biome-(?:format|check)", "ruff": r"ruff-format|ruff format", "black": r"\bblack\b(?! ?\])"}.get(tool)
        return words is None or any(re.search(words, text) for source in ("package", "precommit", "ci", "lintstaged", "make", "hookscripts", "lefthook", "settings") for _, text in self.texts.get(source, []))

    def others(self, languages, home):
        """More than a tenth of the code in this folder is in languages that these tools do not touch."""
        if not languages:
            return False
        counts = {}
        for name in self.names:
            if (not home or name.startswith(f"{home}/")) and (match := re.search(r"\.(\w+)$", name)):
                language = SUFFIXES.get(match.group(1).lower())
                if language:
                    counts[language] = counts.get(language, 0) + 1
        return 10 * sum(n for language, n in counts.items() if language not in languages) > sum(counts.values())

    def one(self, tool, rule, home=""):
        if tool in ("deny", "ask"):
            return next(((f"permission rule `{r}`", n) for n, r in self.permissions[tool] if rule in r), None)
        if tool == "hook":
            return next(((f"a hook that mentions `{rule}`", n) for n, text in self.hooks if re.search(re.escape(rule), text, re.I)), None)
        if tool == "file":
            return (rule, rule) if rule in self.names else None
        if tool == "ci":
            return next(((f"CI step with `{rule}`", n) for n, text in self.texts.get("ci", []) if re.search(r"(?:run|uses|name|- )\b[^\n]*(?<!--)" + re.escape(rule), text, re.I)), None)
        if tool in ("package", "pyproject", "settings", "precommit", "lefthook", "golangci", "markdownlint") and rule:
            return next(((f"`{rule}`", n) for n, text in self.texts.get(tool, []) if rule in text), None)
        if tool == "ruff-format":
            return next((("ruff format", n) for source in ("precommit", "ci", "package", "make", "hookscripts") for n, text in self.texts.get(source, []) if re.search(r"ruff-format|ruff format", text)), None) or next((("ruff format", n) for n, t in self.texts.get("ruff", []) if re.search(r"\[(?:tool\.ruff\.)?format\]", t)), None)
        if tool == "editorconfig":
            return None  # it reaches editors, not agents, and its values are compared in layout_settings.py
        everywhere = tool in ("gitleaks", "trufflehog", "detect-secrets", "semgrep", "codeql", "axe", "pa11y", "lighthouse", "commitlint", "commitizen", "coverage")
        for name, text in self.texts.get(tool, []) if everywhere else self.near(tool, home):
            if not rule:
                return (tool, name)
            if tool == "ruff":
                if ruff_on(text, rule):
                    return (f"Ruff `{rule}`", name)
            elif tool == "eslint":
                if eslint_on(text, rule):
                    return (f"ESLint `{rule}`", name)
            elif tool == "biome":
                if rule == "format" and not re.search(r'"formatter"\s*:\s*\{[^{}]*"enabled"\s*:\s*false', text) or rule != "format" and re.search(rule + r'"?\w*"?\s*:\s*(?:\{[^{}]*"level"\s*:\s*)?"(?:error|warn|on)"', text) or rule in ("noExplicitAny", "useConst", "noVar", "noDoubleEquals", "a11y") and "recommended\": false" not in text and '"off"' not in text[max(0, text.find(rule)):text.find(rule) + 40]:
                    return (f"Biome {'formatter' if rule == 'format' else '`' + rule + '`'}", name)
            elif re.search(re.escape(rule) + r"[\"']?\s*[:=]\s*[\"']?(?:true|error|warn|strict|\[|\{|\d)", text, re.I) or tool == "prettier" and rule in text:
                return (f"{tool} `{rule}`", name)
        return None


SUFFIXES = {**dict.fromkeys(("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts", "vue", "svelte"), "js"), "py": "python", "go": "go", "rs": "rust", "java": "java", "kt": "kotlin", "rb": "ruby", "php": "php", "swift": "swift",
            **dict.fromkeys(("c", "cc", "cpp", "h", "hpp"), "c"), "cs": "csharp", "scala": "scala", "dart": "dart", "ex": "elixir", "lua": "lua"}
GATES = ((r"\btests?\b", r"\btests?\b|pytest|vitest|jest"), (r"\blint", r"lint|ruff|clippy|biome|flake8"), (r"\btype-?check|\btypes\b", r"type-?check|tsc|mypy|pyright"), (r"\bbuild\b", r"\bbuild\b|compile"), (r"\bformat|\bprettier\b", r"format|fmt|prettier|black"), (r"\bchecks?\b(?!.*\b(?:test|lint|type|build))", r"\bcheck|pre-commit"))
TOOL_LANGUAGE = {"eslint": {"js", "css", "html", "json"}, "prettier": {"js", "css", "html", "json", "markdown", "yaml"}, "biome": {"js", "css", "json"}, "tsconfig": {"js"}, "ruff": {"python"}, "ruff-format": {"python"}, "black": {"python"}, "isort": {"python"}, "flake8": {"python"}, "mypy": {"python"}, "pyright": {"python"}, "pylint": {"python"},
                 "golangci": {"go"}, "gofmt": {"go"}, "goimports": {"go"}, "rustfmt": {"rust"}, "clippy": {"rust"}, "swiftlint": {"swift"}, "swiftformat": {"swift"}, "ktlint": {"kotlin"}, "detekt": {"kotlin"}, "rubocop": {"ruby"}, "stylelint": {"css"}, "clang-format": {"c"}, "php-cs-fixer": {"php"}, "checkstyle": {"java"}, "markdownlint": {"markdown"}}
ESLINT_PRESETS = (("no-explicit-any", r"typescript-eslint/recommended|tseslint\.configs\.(?:recommended|strict)|configs\[[\"']recommended|typescript-eslint/strict|next/typescript"), ("ban-ts-comment", r"typescript-eslint/recommended|tseslint\.configs\.(?:recommended|strict)|next/typescript"),
                  ("no-unused-vars", r"eslint:recommended|js\.configs\.recommended|typescript-eslint/recommended|tseslint\.configs|airbnb|standard|next/typescript"), ("no-empty", r"eslint:recommended|js\.configs\.recommended|airbnb|standard"), ("prefer-const", r"typescript-eslint/recommended|tseslint\.configs|airbnb|standard"), ("no-var", r"typescript-eslint/recommended|tseslint\.configs|airbnb|standard"),
                  ("eqeqeq", r"airbnb|standard"), ("no-console", r"airbnb"), ("no-default-export", r"$^"), ("jsx-a11y", r"airbnb(?!-base)|next/core-web-vitals|eslint-config-next"), ("no-floating-promises", r"recommendedTypeChecked|strictTypeChecked|recommended-type-checked|recommended-requiring-type-checking"), ("no-eval", r"airbnb|standard"))


def eslint_on(text, rule):
    position = text.find(rule)
    while position >= 0:
        if not re.match(r"[\w/-]*[\"']?\s*:\s*\[?\s*(?:[\"']off[\"']|0\b)", text[position + len(rule):]):
            return True
        position = text.find(rule, position + 1)
        if position < 0:
            return False
    return any(name == rule and re.search(pattern, text) for name, pattern in ESLINT_PRESETS)


def ruff_on(text, code):
    listed = lambda key: re.findall(r"[\"']([A-Z]+\d*)[\"']", " ".join(m.group(1) for m in re.finditer(r"(?m)^[ \t]*(?:extend-)?" + key + r"\s*=\s*\[(.*?)\]", text, re.S)))
    chosen, ignored = listed("select"), listed("ignore")
    chosen = chosen or ["E4", "E7", "E9", "F"]
    return any(c == "ALL" or code.startswith(c) or c.startswith(code) and c[len(code):].isdigit() for c in chosen) and not any(code.startswith(i) for i in ignored)


# ---------------------------------------------------------------- judging

PLACEHOLDER = re.compile(r"[<>*{}$\[\]|…]|\.\.\.|path/to|example|your[-_]|my[-_]|foo|bar\b|xxx|YYYY|NNN", re.I)
PATH = re.compile(r"(?:\.{0,2}/)?(?:[\w@.-]+/)+[\w@.-]*")
COMMAND = re.compile(r"^(?:(npm|pnpm|yarn|bun) (?:run |run-script )?([\w:.-]+)|(make|just) ([\w./-]+))(?:\s|$)")
BUILT_IN = set("""install i add remove rm uninstall ci test start stop restart run exec dlx x init create publish pack link unlink audit outdated update up upgrade why list ls login logout version view info cache config
workspace workspaces dedupe prune rebuild store import patch patch-commit deploy fetch root bin set-version build t it build-script approve-builds help global policies constraints node plugin rebuild search explain --version -v -r -w -F --filter --prefix --recursive repl pm""".split())


def missing_things(rule, project):
    """(kind, what) for commands and paths that the rule names and the project does not have."""
    found = []
    if re.match(r"\W*(?:in|from|on) (?:the )?[\w-]+(?: repo(?:sitory)?)?:|.*\bother repo", rule.plain(), re.I):
        return found  # speaks about another project
    folder = rule.path.rsplit("/", 1)[0] if "/" in rule.path else ""
    creates = re.search(r"\b(?:create|new|add|generate|writes?|e\.g\.|for example|such as|like|would|will|don't|do not|never|no|not|built|reads|branch(?:es)?|artifacts?|materiali[sz]ed|optional(?:ly)?|if (?:it )?exists|if present|store|place|no longer|instead of|legacy|old|removed|deprecated|output|produces?)\b", re.sub(r"`[^`]*`", "", rule.text), re.I)
    for code in re.findall(r"`([^`\n]{2,120})`", rule.text):
        command = COMMAND.match(code.strip())
        if command:
            manager, script, builder, target = command.groups()
            if project.partial:
                continue  # the package.json that holds the script may be one of the files that are not here
            if manager and not PLACEHOLDER.search(script) and script not in BUILT_IN and project.scripts and all(s is not None for s in project.scripts.values()):
                known = set().union(*project.scripts.values())
                runs = re.match(r"(?:npm|pnpm|yarn|bun) run", code) is not None
                if script not in known and (runs or manager == "npm") and not script.startswith("-") and "." not in script:
                    found.append(("command", code.strip()))
            elif builder and project.targets[builder] and not PLACEHOLDER.search(target) and target not in project.targets[builder] and not target.startswith("-") and "/" not in target and not any("%" in t for t in project.targets[builder]) and not includes(project):
                found.append(("command", code.strip()))
            continue
        path = code.strip()
        if creates or not PATH.fullmatch(path) or PLACEHOLDER.search(path) or path.startswith(("@", "http", "~", "/")) or " " in path or re.search(r"\w@\w|^(?:vendor|node_modules)\b", path):
            continue
        if not re.search(r"\.[a-z]{1,5}$", path) and path.strip("/").count("/") == 0:
            continue  # `pages/` in a sentence is as often a convention as a place
        if not exists(project, folder, path) and not ignored(project.root, f"{folder}/{path}" if folder else path, path):
            found.append(("path", path))
    return found


def ignored(root, *paths):
    """Files that git leaves out exist on some machines and not on others."""
    try:
        return subprocess.run(["git", "check-ignore", "--no-index", "--", *paths], cwd=root, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def unchecked(root):
    """The files of the commit when this is a sparse checkout, where a missing file proves nothing."""
    def git(*words):
        try:
            return subprocess.run(["git", *words], cwd=root, capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError, ValueError):
            return ""
    return set(git("ls-files", "-z").split("\0")) - {""} if git("config", "--get", "core.sparseCheckout").strip() == "true" else set()


def includes(project):
    return any(re.search(r"^-?include\b|^!?import\??\b|^mod\b|^includes:", text, re.M) for _, text in project.texts.get("make", []))


def exists(project, folder, path):
    path = re.sub(r"^\./", "", path).rstrip("/")
    if not path or path.startswith("../"):
        return True
    if not hasattr(project, "folders"):
        project.folders = {"/".join(n.split("/")[:i]) for n in project.names for i in range(1, n.count("/") + 1)}
        project.tails = {}
        for name in project.names | project.folders:
            project.tails.setdefault(name.rsplit("/", 1)[-1], []).append(name)
    if (project.root / folder / path).exists() or (project.root / path).exists():
        return True
    last = path.rsplit("/", 1)[-1]
    if any(n == path or n.endswith("/" + path) for n in project.tails.get(last, [])):
        return True
    # A first folder that the project does not know is an outside path, a package name, or an API route.
    first = path.split("/")[0]
    return "/" in path and first not in project.folders and (not folder or f"{folder}/{first}" not in project.folders) or re.search(r"\.(?:env|local)|node_modules|dist|build|target|coverage|\.cache|tmp|logs?/", path) is not None


FILLER = set("the a an of for to in and or by with from on all is are be it this that these those your you we our must always never not do don't should use please when if as at any every each only also".split())


def content_words(text):
    return frozenset(w for w in re.findall(r"[a-z0-9_./-]{2,}", re.sub(r"[*_`]", "", text.lower())) if w.strip(".") not in FILLER)


NEGATIVE = re.compile(r"\b(?:never|not|don't|no|avoid|without|forbidden|cannot|shouldn't)\b", re.I)


NUMBER = {"two": "2", "three": "3", "four": "4", "eight": "8"}
MANAGERS = r"\b(pnpm|yarn|bun|npm|uv|poetry|pip)\b"


def stated_value(name, text):
    """The value that a sentence about layout asks for, or None. `spaces` is any number of them, `<=100` a limit."""
    text = re.sub(r"[*_`]", "", text.lower()).replace("’", "'")
    if name == "indentation":
        if re.search(r"\b(?:continuation|nested|yaml|list|bullet|hanging|makefile|navigation|browser|panel|click|open|unless|except)", text):
            return None
        spaces = {NUMBER.get(n, n) for n in re.findall(r"\b(\d|two|three|four|eight)[- ]spaces?\b", text)}
        no_tabs = re.search(r"\b(?:no|not|never|don't|avoid|without|instead of|over|rather than)\b(?: (?:use|using|hard|with|indent|any))* tabs?\b", text)
        tabs = not no_tabs and (re.search(r"\btabs?\b", text) and re.search(r"\bindent", text) or re.search(r"\btabs?\b,? (?:not|over|instead of|rather than|never)\b.{0,12}\bspaces?\b", text) or re.fullmatch(r"\W*(?:always |please |only )?(?:use )?(?:hard )?tabs\W*", text))
        if tabs and (spaces or re.search(r"\bspaces\b", text)) and not re.search(r"\b(?:not|never|over|instead of|rather than|no)\b.{0,20}\bspaces?\b", text):
            return None
        if re.search(r"\b(?:not|never|don't|avoid)\b(?: \w+){0,2} (?:\d|two|four|eight)[- ]spaces?\b", text) and not tabs:
            return None
        return "tabs" if tabs else spaces.pop() if len(spaces) == 1 else "spaces" if no_tabs and not spaces else None
    if name == "quotes":
        if re.search(r"\bjsx|unless|except|contain|docstring|escap|shell|bash|\bsql\b|\byaml\b|not required|accepted|optional|either|\bjson\b", text):
            return None
        named = {kind for kind in ("single", "double") if re.search(rf"\b{kind}\b", text)}
        refused = {kind for kind in named if re.search(rf"\b(?:no|not|never|don't|avoid|over|instead of|rather than)\b(?: (?:use|using))? {kind}\b", text)}
        wanted = named - refused if len(named) == 2 else {"single", "double"} - named if refused else named
        return wanted.pop() if len(wanted) == 1 and (len(named) == 1 or refused) else None
    if name == "semicolons":
        if re.search(r"\b(?:unless|except|only (?:when|where))\b", text):
            return None
        if re.search(r"\b(?:never|don't|do not|not) (?:omit|skip|leave)", text):
            return "yes"
        return "no" if re.search(r"\bno (?:unnecessary )?semi|\bomit|\bwithout semi|\b(?:don't|do not|never|not) (?:use|add|write) semi|\bavoid semi|semi-?colons?: (?:no|false|off|never)", text) else "yes" if re.search(r"\b(?:always|use|with|required?|end)\b|semi-?colons?: (?:yes|true|on|always)", text) else None
    if name == "trailing commas":
        if re.search(r"\b(?:unless|except|only)\b", text):
            return None
        return "no" if re.search(r"\b(?:no|never|avoid|without|don't use|do not use|omit) trailing", text) else "yes" if re.search(r"\b(?:always|use|with|required?|add|include|keep|prefer)\b", text) else None
    if name == "line length":
        found = set(re.findall(r"\b(\d{2,3})\b(?=[- ]?(?:char|col|$|\)|,|\.|;| line| limit| max))", text))
        limit = re.search(r"\b(?:max(?:imum)?|under|below|within|limit(?:ed)?|at most|no more than|up to|exceed|over|longer|shorter)\b|[<≤]", text)
        return ("<=" if limit else "") + found.pop() if len(found) == 1 else None
    if name == "default exports":
        named, default = r"\bnamed exports?\b", r"\bdefault exports?\b"
        if re.search(r"\b(?:unless|except|pages?|routes?|where|when|if|both)\b", text):
            return None
        if re.search(r"\b(?:no|not|never|avoid|don't|over|instead of|rather than|without)\b(?: (?:use|using))? default exports?\b", text):
            return "named"
        if re.search(r"\b(?:no|not|never|avoid|don't|over|instead of|rather than)\b(?: (?:use|using))? named exports?\b", text):
            return "default"
        return "named" if re.search(named, text) and not re.search(default, text) else "default" if re.search(default, text) and not re.search(named, text) else None
    if name == "package manager":
        refused = re.search(r"\b(?:never|not|don't)(?: (?:use|run))?\s+((?:" + MANAGERS + r"(?:\s*[,/]\s*(?:or )?| or | and )?)+)", text)
        match = re.search(r"\b(?:use|only|always use|prefer)\b[^.]{0,12}?" + MANAGERS, re.sub(r"\b(?:never|not|don't) (?:use|run)\b", "", text))
        named = set(re.findall(MANAGERS, refused.group(1))) if refused else set()
        return match.group(1) if match and match.group(1) not in named else "!" + ",".join(sorted(named)) if named and not re.search(r"\b(?:to|for|when|if|in|unless|except)\b", text) else None
    return None


def agrees(value, real):
    """Does a setting do what the sentence asks for? A stricter width does."""
    if value.startswith("<=") and real.isdigit():
        return int(real) <= int(value[2:])
    if value.startswith("!"):
        return real != layout_settings.UNKNOWN and real not in value[1:].split(",")
    return value == real or value == "spaces" and real.isdigit()


def opposite(one, other):
    """Two sentences that cannot both be followed."""
    if one.startswith("!") and other.startswith("!"):
        return False
    if one.startswith("<=") or other.startswith("<="):
        return one.lstrip("<=") != other.lstrip("<=")
    if one.startswith("!") or other.startswith("!"):
        return not (agrees(one, other) if one.startswith("!") else agrees(other, one))
    return not agrees(one, other) and not agrees(other, one)


def shown(rule):
    return apei_report.one_line(rule.text, 150)


class Sorter:
    def __init__(self, report, project, texts, keep, everything):
        self.report, self.project, self.texts, self.keep, self.everything = report, project, texts, keep, everything
        self.open = []
        self.counts = dict.fromkeys(("contradiction", "stale", "enforced", "compare with a setting", "could be a check", "repeated", "judgment"), 0)

    def add(self, severity, kind, rule, message, group):
        self.counts[group] += 1
        if self.keep(rule):
            self.report.add(severity, kind, rule.path, rule.line, message, shown(rule), allow_in=self.texts[rule.path].split("\n"))

    def run(self, rules):
        done = set()
        self.copies(rules, done)
        self.repeats(rules, done)
        stated = {}
        for rule in rules:
            if id(rule) in done:
                continue
            if self.stale(rule):
                continue
            topics = [t for t in TOPICS if t["pattern"].search(rule.plain() if "`" not in t["pattern"].pattern else rule.linkless()) and not (t["unless"] and t["unless"].search(rule.text)) and self.fits(t, rule)
                      and not (t["name"] == "line length" and re.search(r"commit|pull request|\bPR\b", rule.section, re.I))]
            if not topics:
                self.judgment(rule)
                continue
            first = topics[0]
            value = stated_value(first["name"], rule.text) if first["name"] in layout_settings.TOPICS else None
            if value:
                stated.setdefault((first["name"], rule.language() or first["language"]), []).append((value, rule))
            if self.layout(topics, rule):
                continue
            self.check(topics, rule)
        self.opposites(stated)

    @staticmethod
    def fits(topic, rule):
        language = rule.language()
        return not topic["language"] or not language or language == topic["language"] or language in ("css", "html")

    def check(self, topics, rule):
        language = rule.language()
        modules = [m for m in re.findall(r"`([@\w./*-]{3,})`|(@[\w-]+/[\w*-]+)", rule.text) for m in m if m]
        covered = [(t, self.holds(t, rule) if t["name"] in layout_settings.TOPICS else self.project.enforced_by(t["checks"], language or t["language"], rule.text, modules if t["name"] in ("forbidden imports", "import paths") else (), folder(rule.path), rule.languages())) for t in topics]
        if all(found for _, found in covered):
            what, where = covered[0][1]
            if re.match(r"a hook that|CI step", what) and covered[0][0]["name"] not in ("format after a change", "commit messages", "Go and Rust habits"):
                self.compare(rule, f"{what[0].upper() + what[1:]} in `{where}` may hold this ({covered[0][0]['name']}). A mention is no proof.")
                return
            missing = self.not_in_config(covered[0][0]["name"], rule, where, what)
            if missing:
                self.compare(rule, f"{what[0].upper() + what[1:]} in `{where}` is about {covered[0][0]['name']}, and {missing} does not stand there.")
                return
            if covered[0][0]["checks"] == ["gate"]:
                message = f"{what[0].upper() + what[1:]} in `{where}` has a step of this kind, so a forgotten run is caught there. Compare the two, and keep the line only if an earlier run saves time."
            else:
                below = where.rsplit("/", 1)[0] if "/" in where and not where.startswith(".") else ""
                only = f" (only for `{below}/`)" if below and not f"{folder(rule.path)}/".startswith(f"{below}/") else ""
                message = f"{what[0].upper() + what[1:]} in `{where}` already takes care of {covered[0][0]['name']}{only}. Delete the line, or keep only what the tool cannot know."
            self.add("LOW", "already-enforced", rule, message, "enforced")
            return
        open_topic = next(t for t, found in covered if not found)
        self.open += [(rule, t["name"], stated_value(t["name"], rule.text)) for t, found in covered if not found]
        partly = next((f for _, f in covered if f), None)
        self.add("MEDIUM" if rule.strong else "LOW", "could-be-a-check", rule, f"A tool can hold this ({open_topic['name']}): {open_topic['fix']}" + (f" {partly[0]} in `{partly[1]}` covers another part of the line." if partly else ""), "could be a check")

    def stale(self, rule):
        gone = missing_things(rule, self.project)
        if not gone:
            return False
        commands = [w for k, w in gone if k == "command"]
        if commands:
            self.add("HIGH", "dead-command", rule, f"`{commands[0]}` does not exist in this project. An agent tries it, fails, and guesses. Correct it or delete the line.", "stale")
        else:
            self.add("MEDIUM", "stale-path", rule, f"{', '.join(f'`{w}`' for _, w in gone[:3])} {'does' if len(gone) == 1 else 'do'} not exist here. Models tend to follow the text over the code, so an old line misleads. Correct it or delete it.", "stale")
        return True

    def judgment(self, rule):
        self.counts["judgment"] += 1
        if self.everything and self.keep(rule):
            self.report.add("LOW", "judgment", rule.path, rule.line, "Needs judgment: keep it, if it is still true and says something the code does not show.", shown(rule))

    def holds(self, topic, rule):
        what, real = self.verdict(topic["name"], stated_value(topic["name"], rule.text), rule)
        return (real.tool, real.where) if what == "same" else None

    def not_in_config(self, name, rule, where, what=""):
        """The number or naming style of the line, when the configuration does not mention it. A rule that is on can have another value."""
        text = apei_report.read_text(self.project.root / where, 1_000_000) or ""
        if name == "suppressing the checker" and "ban-ts-comment" in what and not re.search(r"@ts-", rule.text):
            return "the comment that the line forbids"
        if name == "secrets" and re.search(r"gitleaks|trufflehog|detect-secrets", what, re.I) and re.search(r"\b(?:logs?|logging|outputs?|messages?|responses?|pages)\b", rule.text, re.I):
            return "what a program prints"
        if name == "naming" and "Ruff" in what:
            return next((f"the `{w}` of the line" for w in re.findall(r"\b(?:camelCase|kebab-case)\b", rule.text)), "")
        if name == "naming":
            wanted = re.findall(r"\b(?:camelCase|PascalCase|snake_case|kebab-case|SCREAMING_SNAKE_CASE|UPPER_SNAKE_CASE|UPPER_CASE)\b", rule.text)
            plain = re.sub(r"[-_\s]", "", text.lower()).replace("screaming", "").replace("uppersnake", "upper")
            return next((f"the `{w}` of the line" for w in wanted if re.search(r"naming-convention|filename-case|check-file|ls:|useNaming|useFilenaming", text) and re.sub(r"[-_]", "", w.lower()).replace("screaming", "").replace("uppersnake", "upper") not in plain), "")
        if name == "format after a change":
            named = set(re.findall(r"\b(prettier|biome|dprint|oxfmt|gofmt|rustfmt|black|ruff)\b", rule.text.lower()))
            return f"`{sorted(named)[0]}` from the line" if named and not any(n in text.lower() for n in named) and not re.search(r"lint-?staged", where) else ""
        if name == "Go and Rust habits" and (wanted := re.search(r"\b(unwrap|expect)\(\)", rule.text)):
            held = " ".join(t for tool in ("rustfmt", "clippy", "ci") for _, t in self.project.texts.get(tool, []))
            return "" if f"{wanted.group(1)}_used" in held else f"`clippy::{wanted.group(1)}_used`, which is off by default and holds the ban,"
        if name in ("size of functions and files", "coverage", "runtime version"):
            wanted = re.findall(r"\b\d+(?:\.\d+)?\b", rule.plain())
            return f"the {wanted[0]} of the line" if wanted and re.search(r"\d", text) and not any(re.search(rf"(?<!\d){re.escape(w)}(?!\d)", text) for w in wanted) else ""
        return ""

    def verdict(self, name, value, rule):
        """(what, setting): the real setting of the tools against the value in the line. None when no tool has a word on it."""
        language = next((t["language"] for t in TOPICS if t["name"] == name), "") or rule.language()
        named = rule.languages() if not language else {language}
        said = [s for s in layout_settings.settings(self.project, name, folder(rule.path)) if not named or not s.languages or named & s.languages]
        said = [s for s in said if s.tool != "EditorConfig"] or said
        said = [s for s in said if re.search(rf"\b{re.escape(s.tool.split()[0])}\b", rule.text, re.I)] or said
        if not said:
            return None, None
        same = [s for s in said if value and agrees(value, s.value)]
        unread = [s for s in said if s.value == layout_settings.UNKNOWN]
        if same:
            return "editor" if same[0].tool == "EditorConfig" else "same", same[0]
        if value and not unread and all(s.written or self.project.runs(s.tool.split()[0].lower()) for s in said) and (named or not self.project.others(frozenset().union(*(s.languages for s in said)), folder(rule.path))):
            return "against", said[0]
        return "compare", (unread or said)[0]

    def layout(self, topics, rule):
        """Rules about layout, compared with the value of the setting. Returns True when that settles the line."""
        judged = [(t["name"], value, *self.verdict(t["name"], value, rule)) for t in topics if t["name"] in layout_settings.TOPICS for value in [stated_value(t["name"], rule.text)]]
        hit = next((j for j in judged if j[2] == "against"), None) or (judged[0] if judged and len(topics) == 1 else None)
        if hit is None or hit[2] is None:
            return False
        name, value, what, real = hit
        if what == "editor":
            self.open.append((rule, name, value))
        ask = (value or "").replace("<=", "at most ")
        if what == "editor":
            self.add("MEDIUM" if rule.strong else "LOW", "could-be-a-check", rule, f"`{real.where}` says the same, and it only reaches editors that read it. Run a formatter, or `editorconfig-checker` in CI, and delete the line.", "could be a check")
        elif what == "same":
            stricter = f" (its limit is {real.value})" if value.startswith("<=") and value[2:] != real.value else ""
            self.add("LOW", "already-enforced", rule, f"{real.tool} in `{real.where}` already takes care of {name}{stricter}{'' if real.written else ', with its default'}. Delete the line, or keep only what the tool cannot know.", "enforced")
        elif what == "against":
            does = f"{real.tool} is set to \"{real.value}\" in `{real.where}`" if real.written else f"{real.tool} (`{real.where}`) uses its default, \"{real.value}\""
            effect = "The agent writes one form and the tool rewrites it to the other." if real.rewrites else "One of the two is wrong."
            self.add("HIGH" if real.tool != "EditorConfig" else "MEDIUM", "contradicts-config", rule, f"The line asks for {name} \"{ask}\", and {does}. {effect} Decide, and delete the line: the tool holds it.", "contradiction")
        else:
            known = f" (\"{real.value}\")" if real.value != layout_settings.UNKNOWN else ""
            why = "its setting could not be read" if not known else "the value in the line could not be read" if not value else "it may not cover the files that the line is about, or nothing here starts it"
            self.compare(rule, f"{real.tool} in `{real.where}` decides {name}{known}, and {why}.")
        return True

    def compare(self, rule, message):
        self.add("LOW", "compare-with-config", rule, f"{message} Compare the two. When they agree, delete the line.", "compare with a setting")

    def opposites(self, stated):
        for (name, _), entries in stated.items():
            entries = [(value, rule) for value, rule in entries if not scoped(self.texts[rule.path])]
            for index, (value, rule) in enumerate(entries):
                clash = next(((v, other) for v, other in entries[:index] if opposite(value, v) and folder(rule.path) == folder(other.path)), None)
                if clash:
                    first_value, first = clash
                    self.add("HIGH", "contradiction", rule, f"This says {name} \"{value.replace('<=', 'at most ')}\", and `{first.path}:{first.line}` says \"{first_value.replace('<=', 'at most ')}\". The agent picks one of them at random. Keep one.", "contradiction")

    def copies(self, rules, done):
        """A whole file that repeats another one."""
        files = {}
        for rule in rules:
            files.setdefault(rule.path, []).append(rule)
        names = sorted(files, key=lambda n: (n.count("/"), n != "AGENTS.md", n))
        for i, name in enumerate(names):
            mine = {r.text for r in files[name]}
            for other in names[:i]:
                theirs = {r.text for r in files[other]}
                if folder(name) == folder(other) and len(mine) >= 4 and len(mine & theirs) >= 0.9 * len(mine):
                    first = files[name][0]
                    self.add("LOW", "copied-file", first, f"`{name}` repeats `{other}` ({len(mine & theirs)} of {len(mine)} rules). Two copies drift apart. " + (f"Write `@{other}` in `{name}` and nothing else." if name.endswith("CLAUDE.md") else "Keep one and point to it."), "repeated")
                    done |= {id(r) for r in files[name]}
                    break

    def repeats(self, rules, done):
        seen, twins = {}, {}
        for rule in rules:
            if id(rule) in done:
                continue
            words = content_words(rule.text)
            if len(words) < 4:
                continue
            for key in sorted(words)[:3]:
                for other, other_words in seen.get(key, ()):
                    same = len(words & other_words) / len(words | other_words)
                    if same < 0.85 or id(rule) in done:
                        continue
                    if bool(NEGATIVE.search(rule.text)) != bool(NEGATIVE.search(other.text)) and folder(rule.path) == folder(other.path) and rule.strong and other.strong and same >= 0.9:
                        self.add("HIGH", "contradiction", rule, f"This is the opposite of `{other.path}:{other.line}` (\"{apei_report.one_line(other.text, 80)}\"). Keep one.", "contradiction")
                        done.add(id(rule))
                    elif bool(NEGATIVE.search(rule.text)) == bool(NEGATIVE.search(other.text)) and set(re.findall(r"\d+", rule.text)) == set(re.findall(r"\d+", other.text)) and same >= 0.95:
                        twins.setdefault((rule.path, other.path), []).append((rule, other))
                        done.add(id(rule))
            for key in sorted(words)[:3]:
                seen.setdefault(key, []).append((rule, words))
        for (_, source), pairs in twins.items():
            pairs = [p for p in pairs if self.keep(p[0])] or pairs
            if len(pairs) > 3:
                lines = ", ".join(str(r.line) for r, _ in pairs[:8]) + (", …" if len(pairs) > 8 else "")
                self.add("LOW", "repeated-rule", pairs[0][0], f"{len(pairs)} rules of this file stand in `{source}` too (lines {lines}). Keep them in one place: the file that every agent reads, or the folder above.", "repeated")
                self.counts["repeated"] += len(pairs) - 1
                continue
            for rule, other in pairs:
                self.add("LOW", "repeated-rule", rule, f"`{other.path}:{other.line}` says the same. One place is enough; the second one is forgotten at the next change.", "repeated")


def emit(sorter, wanted):
    """Prints ready checks. Exit code 0 when there is at least one, else 2."""
    groups = []
    for rule, topic, value in sorter.open:
        if sorter.keep(rule) and (wanted == "all" or wanted == f"{rule.path}:{rule.line}"):
            found = emit_checks.examples(topic, rule, value, sorter.project, folder(rule.path))
            if found:
                groups.append((rule, topic, found))
    if groups:
        apei_report.say(emit_checks.show(groups))
        apei_report.say(f"\n{len(groups)} rule(s) with a ready check. Nothing was written. Prove that a check fires before you delete the line.")
        return 0
    said = [f["message"] for f in sorter.report.findings if wanted == f"{f['path']}:{f['line']}"]
    apei_report.say(" ".join(said) + " No ready example exists for it." if said else "No rule that a machine can decide stands there." if wanted != "all" else "No rule here can have a ready check: they are enforced already, or they need judgment.")
    return 2


def scoped(text):
    """A rule file for some paths only. Two of them can say different things."""
    head = re.match(r"---\n(.*?)\n---", text, re.S)
    return bool(head and re.search(r"(?m)^(?:paths|globs|applyTo)\s*:\s*(?!\s*[\"']?\*\*(?:/\*)?[\"']?\s*$)", head.group(1)))


def folder(path):
    """The folder that a file speaks for."""
    path = re.sub(r"(?:^|/)\.(?:claude|cursor|github)(?:/.*)?$", "", path) if re.search(r"(?:^|/)\.(?:claude|cursor|github)/", path) else path.rsplit("/", 1)[0] if "/" in path else ""
    return path


def main():
    parser = argparse.ArgumentParser(description="Sorts the rules in agent instructions into enforced, enforceable, stale, repeated, and those that need judgment.")
    parser.add_argument("path", nargs="?", default=".", help="project folder (default: the current folder)")
    parser.add_argument("--files", nargs="+", metavar="FILE", help="read these instruction files instead of the usual ones")
    parser.add_argument("--base", metavar="REF", help="only rules that were added since the branch left REF")
    parser.add_argument("--all", action="store_true", help="list the rules that need judgment too")
    parser.add_argument("--emit", nargs="?", const="all", metavar="FILE:LINE", help="print a ready hook, permission rule, or setting for this rule, or for every rule that can have one")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("enforce-rules", "rule")
    root = Path(args.path)
    if not root.is_dir():
        report.skip(args.path, "is not a folder")
        return report.finish(args)
    names = apei_report.walk(root, args.exclude)
    keep = lambda rule: True
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
        keep = lambda rule: rule.line in added.get(rule.path, {})
    chosen = args.files or [n for n in names if FILES.search(n) and not NOT_OURS.search(n)]
    texts, rules, others = {}, [], 0
    for name in chosen:
        path = root / name
        if path.is_symlink() and not args.files:
            continue  # CLAUDE.md -> AGENTS.md
        text = apei_report.read_text(path, 2_000_000)
        if text is None:
            report.skip(name, "missing, binary, or unreadable")
            continue
        texts[name] = text
        found, rest = read_rules(name, text)
        rules, others = rules + found, others + rest
    if not chosen:
        report.note("No CLAUDE.md, AGENTS.md, or rule file was found. Name one with --files.")
    sorter = Sorter(report, Project(root, names), texts, keep, args.all)
    sorter.run(rules)
    if args.emit and not report.skipped:
        return emit(sorter, args.emit.replace("\\", "/").removeprefix("./"))
    report.checked = sum(keep(r) for r in rules)
    if texts and not report.checked:
        report.note("The files hold no line that reads like a rule." if not args.base else "This branch added no rule.")
    if sorter.project.partial:
        report.note("This is a sparse checkout: commands were not compared with package.json, and paths were compared with git's list of files.")
    if rules:
        parts = [f"{count} {name}" for name, count in sorter.counts.items() if count]
        report.note(f"{len(rules)} rules in {len(texts)} file(s): {', '.join(parts)}. {others} other statements describe the project and were not judged.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
