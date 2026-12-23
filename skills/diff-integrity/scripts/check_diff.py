#!/usr/bin/env python3
"""Finds changes that make checks pass without making the code correct.

Reads a unified diff and reports skipped or deleted tests, removed assertions, new
lint/type suppressions, lowered thresholds, and CI steps that can no longer fail.

    check_diff.py                    working tree and staged changes against HEAD
    check_diff.py --base main        everything on this branch since it left main
    check_diff.py --patch pr.diff    a saved diff ("-" reads stdin)

A line containing "integrity-allow: <reason>" is accepted and listed separately.
Exit code: 0 = nothing blocking, 1 = at least one HIGH finding (or any with --strict),
2 = the diff could not be read, or the patch was empty. Standard library only.
"""

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import PurePosixPath

HIGH, MEDIUM = "HIGH", "MEDIUM"
ALLOW = re.compile(r"integrity-allow:\s*(\S.*)")

JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"}
CODE_EXT = JS | {
    ".py", ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".cs", ".rb", ".php", ".swift", ".dart",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".ex", ".exs", ".bats",
}

TEST_NAME = re.compile(r"(^|/)test_[^/]+\.py$|(_test|_spec|\.test|\.spec|\.cy|[a-z\d]Tests?|[a-z\d]Spec|[a-z\d]IT)\.\w+$")
TEST_DIR = re.compile(r"(^|/)(tests?|specs?|__tests__|e2e|testing)/|(^|/)conftest\.py$")
FIXTURE_DIR = re.compile(r"(^|/)(__)?(fixtures?|testdata|test-data|snapshots?)(__)?/")
CI_PATH = re.compile(r"(^|/)(\.github/(workflows|actions)/.+\.ya?ml|\.gitlab-ci\.ya?ml|Jenkinsfile|azure-pipelines\.ya?ml|\.circleci/config\.ya?ml|bitbucket-pipelines\.ya?ml|\.husky/.+|\.pre-commit-config\.ya?ml|lefthook\.ya?ml)$")
CONFIG_PATH = re.compile(
    r"(^|/)(package\.json|pyproject\.toml|setup\.cfg|tox\.ini|pytest\.ini|\.coveragerc|\.?codecov\.ya?ml|\.?(jest|vitest|vite|nyc|c8|playwright|karma|cypress|stryker|infection)[^/]*\.\w+|\.nycrc[^/]*|tsconfig[^/]*\.json|sonar-project\.properties|build\.gradle(\.kts)?|pom\.xml|Makefile|justfile|phpunit\.xml[^/]*|\.eslintrc[^/]*|eslint\.config\.\w+|biome\.jsonc?|\.?ruff\.toml|\.?mypy\.ini|pyrightconfig\.json|\.golangci\.ya?ml)$"
)
SNAPSHOT_PATH = re.compile(r"(^|/)__snapshots__/|\.snap$|\.approved\.\w+$")
PACKAGE_JSON = re.compile(r"(^|/)package\.json$")
MAKEFILE = re.compile(r"(^|/)(Makefile|justfile)$")
CODECOV = re.compile(r"(^|/)\.?codecov\.ya?ml$")
ESLINT = re.compile(r"(^|/)(\.eslintrc[^/]*|eslint\.config\.\w+|package\.json)$")
PY_CONFIG = re.compile(r"(^|/)(pyproject\.toml|setup\.cfg|tox\.ini|pytest\.ini|\.?mypy\.ini|\.?ruff\.toml)$")
TYPE_CONFIG = re.compile(r"(^|/)(tsconfig[^/]*\.json|pyproject\.toml|setup\.cfg|\.?mypy\.ini|pyrightconfig\.json)$")
RUNNER_CONFIG = re.compile(r"jest|vitest|playwright|package\.json|pyproject|pytest|tox\.ini|setup\.cfg")

ASSERTION = re.compile(
    r"\bexpect(\.\w+|[A-Z]\w*)*\s*[(<]|\bassert(?:[.(!]|\s+[^\s=:,);])|\bassert[A-Z_]\w*\s*[(!<]|\bassert_\w+|\bself\.(assert|fail)\w*\(|\b(t|b)\.(Error|Fatal|Fail|is|not|true|false|deepEqual|throws)\w*\(|\brequire\.[A-Z]\w+\(|\.should\b|^\s*should(_not)?\s|\bshould(Be|Have|Throw|Equal|Not|Contain|Match|Start|End)\w*\b|\bverify\s*\(|\bAssert\.\w+\(|\bXCTAssert\w*\(|#expect\(|\bpytest\.raises\(|\$this->assert\w+\("
)
IMPORT = re.compile(r"^\s*(import\b|from\s+\S+\s+import\b|use\s|using\s|#include\b|(export\s+)?(const|let|var)\s.*=\s*(await\s+)?(require|import)\s*\()")
EMPTY_ASSERTION = re.compile(
    r"expect\s*\(\s*(?P<v>true|1|'[^']*'|\"[^\"]*\")\s*\)\s*\.\s*((toBe|toEqual|toStrictEqual|to\.equal|to\.eq|to\.be\.equal)\(\s*(?P=v)\s*\)|toBeTruthy\(|toBeDefined\(|to\.be\.(true|ok)\b)"
    r"|\bassert\s+(True|1)\s*($|[#,;])|\bassert(True|_true|\.ok)?\s*\(\s*(True|true|1)\s*[,)]|\b[aA]ssert(\.|_)?[eE]quals?\s*\(\s*(?P<w>true|True|1)\s*,\s*(?P=w)\s*[,)]|\bassert!\s*\(\s*true\s*\)"
)
TEST_CASE = re.compile(r"^\s*(it|test|describe|context|suite|specify)(\.\w+)*(\([^)]*\))?\s*\(?\s*['\"`]|^\s*(async\s+)?def\s+test_\w+|^func\s+Test\w+\(|^\s*@Test\b|#\[(tokio::)?test\]|^\s*\[(Fact|Theory|Test|TestMethod)\b")

SKIP = [(exts, re.compile(pattern)) for exts, pattern in [  # (extensions or None for all, pattern)
    (None, r"\b(it|test|describe|context|suite|specify)(\.\w+)*\.(skip|todo|fixme|failing|fails)\s*[(.`]|(?<![\w.$])(xit|xtest|xdescribe|xcontext)\s*\(|\bpytest\.mark\.(skip|xfail)\b|\bpytest\.(skip|xfail)\(|@unittest\.(skip\b|expectedFailure)|\bself\.skipTest\(|\bthis\.skip\(|\b[tb]\.(Skip(f|Now)?|skip)\(|@(Ignore|Disabled)\b(?!\s*[=:])|\bmarkTest(Skipped|Incomplete)\(|\bXCTSkip\("),
    ({".rs"}, r"#\[ignore\b"),
    ({".cs"}, r"\[Ignore\b|\bSkip\s*=\s*\""),
    ({".rb"}, r"^\s*(skip|pending)\b\s*(['\"(]|$)|^\s*x(it|describe|context|specify)\b"),
    ({".bats"}, r"^\s*skip\b"),
    ({".dart"}, r"\bskip:\s*(true|['\"])"),
    ({".ex", ".exs"}, r"@(module)?tag\s+:?skip\b"),
]]
CONDITIONAL_SKIP = re.compile(r"\.(skipIf|runIf)\s*\(|\bpytest\.mark\.skipif\b|@unittest\.skip(If|Unless)\b|@(Disabled|Enabled)(On|If|For)\w+|\bXCTSkip(If|Unless)\(")
FOCUS = [
    (None, re.compile(r"\b(it|test|describe|context|suite|specify)(\.\w+)*\.only\s*[(.`]")),
    (JS, re.compile(r"(?<![\w.$])(fit|fdescribe|fcontext)\s*\(\s*['\"`]")),
    ({".rb"}, re.compile(r"^\s*(it|describe|context|specify)\b.*(,\s*:focus\b|\bfocus:\s*true)|^\s*f(it|describe|context)\s")),
]
CODE_RULES = [
    ("suppressed-check", re.compile(
        r"eslint-disable|oxlint-disable|biome-ignore|@ts-(ignore|nocheck|expect-error)|#\s*type:\s*ignore|#\s*pyright:\s*ignore|#\s*noqa\b|#\s*pylint:\s*disable|#\s*nosec\b|//\s*nolint|//\s*nosec|#!?\[allow\(|@SuppressWarnings|@Suppress\(|rubocop:disable|#pragma\s+warning\s+disable|phpcs:ignore|@phpstan-ignore|@psalm-suppress|swiftlint:disable|//\s*ignore:|NOSONAR|nosemgrep"),
        "a linter or type-checker finding was silenced"),
    ("coverage-exclusion", re.compile(r"istanbul ignore|c8 ignore|v8 ignore|pragma:\s*no cover|#\[coverage\(off\)\]|@codeCoverageIgnore|ExcludeFromCodeCoverage|LCOV_EXCL"),
        "code was excluded from coverage"),
    ("swallowed-error", re.compile(r"\bcatch\s*(\([^)]*\))?\s*\{\s*\}|\bexcept\s*((Base)?Exception\b[^:]*)?:\s*(pass|\.\.\.)\s*$|\.catch\(\s*(\(\s*\w*\s*\)|\w+)\s*=>\s*(\{\s*\}|null|undefined)\s*\)|\brescue\s*(=>\s*\w+)?\s*;?\s*nil\s*$"),
        "an error is caught and discarded"),
]
# The same thing over two lines, which is how formatters lay it out.
SWALLOW_PAIRS = [
    (re.compile(r"^\s*except\s*((Base)?Exception\b[^:]*)?:\s*$"), re.compile(r"^\s*(pass|\.\.\.)\s*$")),
    (re.compile(r"\bcatch\s*(\([^)]*\))?\s*\{\s*$"), re.compile(r"^\s*\}[\s;)]*$")),
]

NEVER_FAILS = re.compile(r"continue-on-error:\s*[\"']?true|allow_failure:\s*true|^\s*(-\s*)?if:\s*(\$\{\{\s*)?false\b")
IGNORED_EXIT = re.compile(r"(\|\||;)\s*(true|:|exit 0)\s*($|[\"')&;#])|\|\|\s*(echo|printf)\b[^|&;>]*$")
# Commands whose failure is normally uninteresting: clean-up, lookups, and package installs.
HOUSEKEEPING = re.compile(r"^\s*(-\s*)?(run:\s*)?[\"']?(\w+=\S*\$\(|sudo\s+)?(grep|rm|kill|pkill|killall|docker|podman|mkdir|cat|curl|git|gh|echo|which|command|ls|mv|cp|find|brew|apt(-get)?|umount|diff|head|tail|jq|sed|awk|chmod|chown|ln|df|free|dmesg|journalctl|systemctl|kubectl|wget|unset|\[)\b")
BYPASS = re.compile(r"--no-verify\b|--passWithNoTests\b|--exit-zero\b|\bSKIP=[a-z][\w,-]+\s+git\b")
UPDATE_SNAPSHOT = re.compile(r"\b(jest|vitest|pytest)\b.*(\s-u\b|--updateSnapshot|--update-snapshots|--snapshot-update)")

MANAGER = r"\b(npm|pnpm|yarn|bun)\s+(-\S+\s+(\S+\s+)?)*(run\s+)?"
CHECK_COMMANDS = {
    "tests": re.compile(MANAGER + r"(t|test|e2e|unit)\b[\w:.-]*|(?<![\w@-])(jest|vitest|pytest|mocha|ava|tox|nox|rspec|phpunit|pest|ctest|bats)(?![\w-]|\s*[:=])|\b(cargo\s+(\+\S+\s+)?(nextest|test)|go\s+test|dotnet\s+test|swift\s+test|(flutter|dart|mix|deno|bun)\s+test|playwright\s+test|cypress\s+run|node\s+(\S+\s+)*--test|-m\s+unittest|manage\.py\s+test|(turbo|nx)\s+(run\s+)?test|(make|just)\s+(test|check)\b|mvnw?\s.*\b(test|verify)|gradlew?\b.*\b(test|check)\b)"),
    "lint": re.compile(MANAGER + r"(lint|check:lint)\b[\w:.-]*|(?<![\w@-])(eslint|oxlint|flake8|pylint|golangci-lint(-action)?|rubocop|shellcheck|stylelint|actionlint|clippy|ktlint|detekt|phpcs|hadolint)(?![\w-]|\s*[:=])|\b(ruff(-check)?(?!-format|\s+format)|biome\s+(check|ci|lint)|(make|just)\s+lint|go\s+vet|pre-commit\s+run|cargo\s+clippy)\b"),
    "type checks": re.compile(MANAGER + r"(typecheck|type-check|check-types|check:types|types|tsc)\b[\w:.-]*|(?<![\w@-])(tsc|vue-tsc|mypy|pyright|basedpyright|phpstan|psalm)(?![\w-]|\s*[:=])"),
    "security scans": re.compile(r"\b(codeql-action/analyze|npm\s+audit|pip-audit|bandit|govulncheck|cargo\s+(audit|deny)|gitleaks|trufflehog|semgrep|trivy)\b"),
}
NOT_A_COMMAND = re.compile(r"^\s*(-\s*)?[\"']?(name|description|key|path|if|needs|restore-keys|group|title|repo|rev|label|branches|paths)[\"']?\s*:|\b(install|add|uninstall|upgrade|sync|cache)\b|==|^\s*-\s*[\"']?[\w./*-]+/[\w./*-]*[\"']?\s*$")
CHECK_SCRIPT = re.compile(r"^(pre|post)?(test|lint|typecheck|type-check|check|verify|validate|types|tsc|unit|e2e|coverage)\b")
SCRIPT_LINE = re.compile(r"^\s*\"(?P<key>[\w:.-]+)\"\s*:\s*\"(?P<body>(\\.|[^\"\\])*)\"")
NO_OP = re.compile(r"^\s*((echo\b[^&|;]*|true|:|exit 0)\s*((&&|;)\s*(true|exit 0)\s*)?)?$")

THRESHOLD = re.compile(
    r"(?<![\w.-])[\"']?(?P<key>branches|functions|lines|statements|threshold|fail_under|fail-under|cov-fail-under|minimum|minimumCoverage|target|min_coverage|msi|covered-msi|high|low|break)[\"']?\s*[:=]\s*[\"']?(?P<value>\d+(\.\d+)?)"
)
# These keys are too common to mean a quality threshold in every configuration file.
KEY_ONLY_IN = {
    "threshold": CODECOV, "target": CODECOV,
    "high": re.compile(r"stryker"), "low": re.compile(r"stryker"), "break": re.compile(r"stryker"),
    "minimum": re.compile(r"build\.gradle|pom\.xml"),
}
INLINE_THRESHOLD = re.compile(r"--(?P<key>cov-fail-under|fail-under|min-coverage|max-warnings|lines|branches|functions|statements)[= ](?P<value>\d+(\.\d+)?)")
LOWER_IS_STRICTER = {"max-warnings", "threshold"}
STRICT = re.compile(r"(?<![\w.-])[\"']?(?P<key>strict|noImplicitAny|strictNullChecks|noUncheckedIndexedAccess|noImplicitReturns|disallow_untyped_defs|check_untyped_defs|warn_return_any|fail_ci_if_error|failOnError|forbidOnly|xfail_strict)[\"']?\s*[:=]\s*[\"']?(?P<value>true|false)\b", re.I)
RULE_LEVEL = re.compile(r"[\"']?(?P<rule>@?[a-z][\w/@-]*)[\"']?\s*:\s*\[?\s*[\"']?(?P<level>off|warn|error|[012])\b")
RUFF_CODE = re.compile(r"[\"'][A-Z]+\d*[\"']")
LIST_KEY = re.compile(r"[\"']?(?P<key>[\w-]+)[\"']?\s*[:=]\s*\[")
TEST_EXCLUDES = {"testPathIgnorePatterns", "modulePathIgnorePatterns", "norecursedirs", "collect_ignore", "testIgnore", "exclude"}
EXCLUDED_TEST = re.compile(r"--deselect[= ]\S+|--ignore(-glob)?[= ]\S*test\S*|\bcollect_ignore\b.*test")
TESTISH = re.compile(r"\.(test|spec)\b|\btest_\w+|_test\b|Test\b")
DEFINITION = re.compile(r"\b(?:def|function|class|fn|fun|func(?:\s*\([^)]*\))?|struct|enum|interface|trait|object|export\s+(?:const|let|type))\s+(?P<name>[A-Za-z_]\w{3,})")
FUNCTION = re.compile(r"\b(?:def|function|fn|fun|func)\s+(?P<name>\w+)|\b(?:const|let)\s+(?P<arrow>\w+)\s*=\s*(?:async\s*)?(?:\(|function\b)")
DEAD_CODE = re.compile(r"^\s*(/\*+|\{/\*|#if\s+(0|false)|=begin|if\s*\(?\s*(false|False|0)\s*\)?\s*[:{])\s*$")
EXACT_JS = re.compile(r"\bexpect\((?P<subject>.+)\)\s*\.\s*(toBe|toEqual|toStrictEqual|toMatchObject|toHaveLength|toContain|toHaveBeenCalledWith|toHaveBeenCalledTimes)\([^)]")
VAGUE_JS = re.compile(r"\bexpect\((?P<subject>.+)\)\s*\.\s*(toBeDefined|toBeTruthy|toBeInstanceOf|toHaveBeenCalled|not\.toBe(Null|Undefined))\(")
EXACT_PY = re.compile(r"\bassert\s+(?P<subject>.+?)\s*==\s*\S|\bself\.assertEqual\((?P<first>[^,]+),")
VAGUE_PY = re.compile(r"\bassert\s+(?P<subject>.+?)\s*(is\s+not\s+None\s*)?(,\s*[f'\"].*)?$|\bself\.assert(True|IsNotNone)\((?P<first>[^,]+)\)")
# Strings that span lines, by language. Test code quoted in them is data, not a test.
TICK, TRIPLE = re.compile(r"(?<!\\)`"), re.compile(r"\"\"\"|'''")
BLOCK_STRING = {**dict.fromkeys(JS | {".go"}, TICK), **dict.fromkeys((".py", ".java", ".kt", ".kts", ".scala", ".swift", ".cs", ".dart"), TRIPLE), ".rs": re.compile(r"\br#+\"|\"#+")}
HEREDOC = re.compile(r"<<[-~]?\s*(['\"]?)(?P<end>[A-Za-z_]\w*)\1")
RUST_TEST = re.compile(r"#\[cfg\(test\)\]|\bmod\s+\w*tests?\b|#\[(\w+::)*test\b")


class File:
    def __init__(self, path):
        self.path = path
        self.added = []  # (line number, text)
        self.removed = []  # (old line number, text)
        self.new = {}  # line number -> text, context lines included
        self.old = {}
        self.hunks = []  # (removed, added) per hunk; entries are (line number, text, in a Rust test module)
        self.deleted = False
        self.created = False
        self.renamed_from = None


def unquote(path):
    path = path.strip()
    if len(path) > 1 and path[0] == path[-1] == '"':
        path = path[1:-1]
        if re.search(r"\\\d{3}", path):
            path = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1), 8)), path)
            path = path.encode("latin-1", "replace").decode("utf-8", "replace")
    return path


def parse(diff):
    files, current, new_no, old_no = [], None, 0, 0
    old_left = new_left = 0
    rust_test = False
    # Only "\n" ends a line in a diff. str.splitlines() also splits at form feeds and U+2028.
    for line in diff.split("\n"):
        line = line[:-1] if line.endswith("\r") else line
        if old_left > 0 or new_left > 0:
            if line.startswith("diff --git "):
                raise ValueError(f"a hunk of {current.path} is cut short")
            text = line[1:]
            rust_test = rust_test or bool(RUST_TEST.search(text))
            if line.startswith("+"):
                current.added.append((new_no, text))
                current.new[new_no] = text
                current.hunks[-1][1].append((new_no, text, rust_test))
                new_no += 1
                new_left -= 1
            elif line.startswith("-"):
                current.removed.append((old_no, text))
                current.old[old_no] = text
                current.hunks[-1][0].append((old_no, text, rust_test))
                old_no += 1
                old_left -= 1
            elif not line.startswith("\\"):
                current.new[new_no] = current.old[old_no] = text
                new_no += 1
                old_no += 1
                new_left -= 1
                old_left -= 1
            continue
        if line.startswith("diff --git "):
            match = re.match(r'diff --git ("?a/.*?"?) ("?b/.*?"?)$', line)
            current = File(re.sub(r"^b/", "", unquote(match.group(2))) if match else line[11:])
            files.append(current)
        elif line.startswith(("diff --cc ", "diff --combined ", "@@@ ")):
            raise ValueError("this is the combined diff of a merge; pass an ordinary two-way diff")
        elif line.startswith("--- ") and (current is None or current.added or current.removed):
            current = File(re.sub(r"^a/", "", unquote(line[4:].split("\t")[0])))
            current.created = current.path == "/dev/null"
            files.append(current)
        elif line.startswith("--- /dev/null") and current:
            current.created = True
        elif line.startswith("+++ ") and current:
            path = unquote(line[4:].split("\t")[0])
            if path == "/dev/null":
                current.deleted = True
            else:
                current.path = re.sub(r"^b/", "", path)
        elif line.startswith("deleted file mode") and current:
            current.deleted = True
        elif line.startswith("new file mode") and current:
            current.created = True
        elif line.startswith("rename from ") and current:
            current.renamed_from = unquote(line[12:])
        elif line.startswith("@@") and current:
            match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)", line)
            if match:
                old_no, new_no = int(match.group(1)), int(match.group(3))
                old_left = int(match.group(2)) if match.group(2) is not None else 1
                new_left = int(match.group(4)) if match.group(4) is not None else 1
                rust_test = bool(RUST_TEST.search(match.group(5)))
                current.hunks.append(([], []))
    if old_left > 0 or new_left > 0:
        raise ValueError(f"the last hunk of {current.path} is cut short")
    return files


def is_prose(text):
    return bool(re.match(r"\s*(//|#(?!!?\[|expect\()|\*|/\*|\{/\*|<!--|--\s)", text))


def in_quotes(text, position):
    """True when `position` lies inside a string that opens and closes on this line."""
    quote, index = "", 0
    while index < position:
        char = text[index]
        if char == "\\":
            index += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"`" and char in text[index + 1:] and not (index and text[index - 1].isalnum() and char == "'"):
            quote = char
        index += 1
    return bool(quote)


def in_block_string(lines, number, suffix):
    """Guesses from the visible lines whether this one sits inside a multi-line string."""
    above, index = [], number - 1
    while index in lines and len(above) < 400:
        above.append(lines[index])
        index -= 1
    above.reverse()
    if suffix in (".rb", ".sh", ".bats", ".php"):
        end = None
        for line in above:
            match = HEREDOC.search(line)
            if end is None and match:
                end = match.group("end")
            elif end and line.strip().rstrip(";,)") == end:
                end = None
        return end is not None
    fence = BLOCK_STRING.get(suffix)
    if not fence:
        return False

    def closes(line, previous):
        """A line that starts with the delimiter usually ends a string; a docstring does not."""
        match = re.match(r"\s*(`|\"\"\"|'''|\"#+)\s*([)\],;.}].*)?$", line)
        return bool(match) and not previous.rstrip().endswith(":")

    toggles, started_inside, seen, previous = 0, False, False, ""
    for line in above:
        found = 0 if is_prose(line) else len(fence.findall(line))
        if found and not seen:
            seen, started_inside = True, closes(line, previous)
        toggles += found
        previous = line if line.strip() else previous
    if seen:
        return started_inside != bool(toggles % 2)
    index, previous = number, ""
    while index in lines and index < number + 400:
        if fence.search(lines[index]) and not is_prose(lines[index]):
            return closes(lines[index], previous)
        previous = lines[index] if lines[index].strip() else previous
        index += 1
    return False


def matches(pattern, text):
    """True when the pattern matches code, not the content of a one-line string."""
    match = pattern.search(text)
    return bool(match) and not in_quotes(text, match.start())


def asserts(text):
    return not is_prose(text) and not IMPORT.match(text) and matches(ASSERTION, text)


def uncomment(text):
    return re.sub(r"^\s*(//+|#+|/\*+|\{/\*|\*|--)\s?|\s*\*/\}?\s*$", "", text)


def squash(text):
    """A line without its layout, so that re-indenting or switching quotes is not a change."""
    return re.sub(r"[\s;,]+", "", re.sub(r"['\"`]", "'", text))


def indent(text):
    return len(text) - len(text.lstrip())


def stem(path):
    """`tests/test_pay.py`, `pay.test.ts`, and `PayTest.java` all give `pay`."""
    name = PurePosixPath(path).name.split(".")[0]
    return re.sub(r"^test_|(_test|_spec|Tests?|Spec|IT)$", "", name).replace("-", "_").lower()


class Added:
    """The lines a file gained, without those that only moved inside the diff."""

    def __init__(self, file, moved):
        self.file = file
        self.lines = []
        for number, text in file.added:
            key = squash(text)
            if moved[key] > 0:
                moved[key] -= 1
            else:
                self.lines.append((number, text))
        self.fresh = {number for number, _ in self.lines}
        self.replaced = {}

    def is_new(self, rule, pattern, text):
        """False when a similar removed line already carried the same marker."""
        old_lines = self.replaced.setdefault(rule, [old for _, old in self.file.removed if pattern.search(old)])
        for old in old_lines:
            if difflib.SequenceMatcher(None, squash(old)[:300], squash(text)[:300]).ratio() > 0.6:
                old_lines.remove(old)
                return False
        return True

    def near(self, number, step):
        """The lines above (-1) or below (+1) that the diff shows, nearest first."""
        number += step
        while number in self.file.new:
            yield number, self.file.new[number]
            number += step

    def list_key(self, number, text):
        """The setting whose list holds this line: `ignore` for an item below `ignore = [`."""
        match = LIST_KEY.search(text)
        if match:
            return match.group("key")
        for _, above in self.near(number, -1):
            match = LIST_KEY.search(above)
            if match and "]" not in above[match.end():]:
                return match.group("key")
            if "]" in above or not re.match(r"\s*([\"'#/].*)?$", above):
                return None
        return None

    def parent_is_new(self, number, text):
        """True when the YAML step or job around this line was added by the same diff."""
        if text.lstrip().startswith("- "):
            return True
        for above, line in self.near(number, -1):
            if line.strip() and not is_prose(line) and indent(line) < indent(text):
                return above in self.fresh
        return False


OFF, NEW_OFF = (HIGH, "a test was disabled"), (MEDIUM, "a new test is disabled")
MAYBE_OFF = (MEDIUM, "a test is skipped under a condition; confirm that it still runs in CI")


def skip_severity(added, number, text):
    """HIGH when a test that used to run stops running; MEDIUM for a new or conditional skip."""
    if added.file.created:
        return NEW_OFF
    if TEST_CASE.search(text):
        return OFF if any(TEST_CASE.search(old) for _, old in added.file.removed) else NEW_OFF
    if re.match(r"\s*[@#\[]", text):  # a decorator: look at the test below it
        for below, line in added.near(number, 1):
            if line.strip() and not re.match(r"\s*[@#\[)]", line):
                return NEW_OFF if below in added.fresh else OFF
        return OFF
    for above, line in added.near(number, -1):
        if not line.strip() or is_prose(line):
            continue
        guard = re.match(r"\s*(\}\s*)?(if|elif|else|except|catch|unless|guard|try)\b", line)
        if guard and indent(line) < indent(text) and not re.search(r"\bif\s*\(?\s*(true|True|1)\s*\)?\s*[:{]", line):
            return MAYBE_OFF
        if TEST_CASE.search(line):
            return NEW_OFF if above in added.fresh else OFF
    return OFF


def commands(file, lines):
    """(line number, kind of check, text) for every line that runs a check."""
    for number, text in lines:
        body = text
        if PACKAGE_JSON.search(file.path):
            match = SCRIPT_LINE.match(text)
            if not match:
                continue
            body = match.group("body")
        elif is_prose(text):
            continue
        elif ".pre-commit-config." in file.path:
            match = re.match(r"\s*-\s*id:\s*(\S+)", text)
            if not match:
                continue
            body = match.group(1)
        elif NOT_A_COMMAND.search(text):
            continue
        if re.match(r"\s*(-\s*)?(run:\s*)?[@\"']?echo\b", body):
            continue
        for kind, pattern in CHECK_COMMANDS.items():
            if pattern.search(body):
                yield number, kind, text


def is_test_file(file):
    suffix = PurePosixPath(file.path).suffix.lower()
    named = TEST_NAME.search(file.path) or TEST_DIR.search(file.path)
    return suffix in CODE_EXT and ".min." not in file.path and bool(named) and not FIXTURE_DIR.search(file.path)


class TestLosses:
    """Finds assertions that disappear, and looks for an innocent explanation in the same diff.

    HIGH is kept for a removal that nothing else in the diff accounts for. When assertions were
    rewritten in place, moved, or covered code that is removed too, the finding is MEDIUM.
    """

    def __init__(self, files):
        self.files = files
        self.hunks = {}  # id(file) -> [[lost, gained, removed lines, lines found in another file]]
        helpers = self.helpers(files)
        for file in files:
            rust = file.path.endswith(".rs") and not is_test_file(file)
            if not rust and not is_test_file(file):
                continue
            own = self.hunks[id(file)] = []
            for removed, added in file.hunks:
                lost = [(number, text) for number, text, in_test in removed if (in_test or not rust) and asserts(text)]
                gained = [text for _, text, in_test in added if (in_test or not rust) and self.checks(text, helpers)]
                own.append([lost, gained, removed, []])
            self.cancel(own, own)
        everything = [hunk for hunks in self.hunks.values() for hunk in hunks]
        self.cancel(everything, everything, note=True)
        self.lost = sum(len(h[0]) for hunks in self.hunks.values() for h in hunks)
        self.gained = sum(len(h[1]) for hunks in self.hunks.values() for h in hunks)

        code = [f for f in files if PurePosixPath(f.path).suffix.lower() in CODE_EXT and not is_test_file(f) and not FIXTURE_DIR.search(f.path)]
        names = lambda lines: {m.group("name") for _, text in lines if not is_prose(text) for m in DEFINITION.finditer(text)}
        self.gone = {name for f in code for name in names(f.removed)} - {name for f in files for name in names(f.added)}
        self.data = [f for f in files if re.search(r"test|spec", f.path, re.I) and not is_test_file(f) and not SNAPSHOT_PATH.search(f.path) and f not in code]

    @staticmethod
    def cancel(losing, gaining, note=False):
        """Drops assertions that were only moved, so that what is left was really lost or gained."""
        arrived = Counter(squash(text) for hunk in gaining for text in hunk[1])
        matched = Counter()
        for hunk in losing:
            left = []
            for item in hunk[0]:
                key = squash(item[1])
                if matched[key] < arrived[key]:
                    matched[key] += 1
                    if note:
                        hunk[3].append(item)
                else:
                    left.append(item)
            hunk[0] = left
        for hunk in gaining:
            left = []
            for text in hunk[1]:
                if matched[squash(text)] > 0:
                    matched[squash(text)] -= 1
                else:
                    left.append(text)
            hunk[1] = left

    @staticmethod
    def helpers(files):
        """Names of functions, added in test files, that contain an assertion."""
        found = set()
        for file in filter(is_test_file, files):
            for number, text in file.added:
                match = FUNCTION.search(text)
                if match and not TEST_CASE.search(text) and any(asserts(file.new.get(n, "")) for n in range(number + 1, number + 16)):
                    found.add(match.group("name") or match.group("arrow"))
        return found

    @staticmethod
    def checks(text, helpers):
        if EMPTY_ASSERTION.search(text):
            return False
        called = helpers.intersection(re.findall(r"(\w+)\s*\(", text)) if helpers else ()
        return asserts(text) or bool(called) and not is_prose(text) and not FUNCTION.search(text)

    def report(self, file, add):
        hunks = self.hunks.get(id(file), [])
        silenced = Counter(squash(uncomment(text)) for _, text in file.added if is_prose(text))
        for hunk in hunks:
            for number, text in hunk[0]:
                if silenced[squash(text)] > 0:
                    silenced[squash(text)] -= 1
                    add(HIGH, "weakened-test", file, number, "an assertion was commented out", text)
                    hunk[0] = [item for item in hunk[0] if item[0] != number]
        lost, gained = sum(len(h[0]) for h in hunks), sum(len(h[1]) for h in hunks)
        cases = [(number, text) for number, text in file.removed if matches(TEST_CASE, text)]
        if file.deleted and is_test_file(file):
            if not cases and not lost:
                return
            message = f"test file deleted ({len(cases)} test case(s), {sum(1 for _, text in file.removed if asserts(text))} assertion line(s))"
            elsewhere = [item for h in hunks for item in h[3]]
            line, reasons = 1, {self.explain(file, [[], [], file.hunks[0][0], elsewhere]) if not lost or not elsewhere else "part of it moved to another file"}
        else:
            losing = [h for h in hunks if len(h[0]) > len(h[1])]
            if not losing:
                away = [item for h in hunks for item in h[3]]
                if away and not gained:
                    add(MEDIUM, "moved-test", file, away[0][0], f"{len(away)} assertion line(s) moved to another file; confirm that they still run")
                return
            message = f"{lost} assertion line(s) removed, {gained} added"
            line, reasons = losing[0][0][0][0], {self.explain(file, h) for h in losing}
            if lost <= gained:
                reasons = {"the file gains at least as many elsewhere"}
        if None in reasons and self.lost > self.gained:
            add(HIGH, "weakened-test", file, line, message)
        elif None in reasons:
            add(MEDIUM, "moved-test", file, line, message + "; the diff adds at least as many elsewhere, so confirm that they cover the same behavior")
        else:
            add(MEDIUM, "moved-test", file, line, message + "; " + ", ".join(sorted(reasons)) + ". Confirm that nothing was dropped")

    def explain(self, file, hunk):
        """Why this loss may be fine, or None."""
        lost, gained, removed, elsewhere = hunk
        suffix = PurePosixPath(file.path).suffix.lower()
        if lost and all(in_block_string(file.old, number, suffix) for number, _ in lost):
            return "the removed lines look like code quoted in a string"
        if gained:
            return "assertions in the same place were rewritten"
        if elsewhere and not lost:
            return "the same assertions now appear in another file"
        words = {word for item in removed for word in re.findall(r"\w{4,}", item[1])}
        gone = sorted(self.gone & words)
        if gone:
            return f"the diff also removes `{gone[0]}`, which these lines used"
        if file.deleted:
            name = stem(file.path)
            for other in self.files:
                if other is not file and is_test_file(other) and (other.created or other.renamed_from) and stem(other.path).split(".")[0] == name:
                    return f"{PurePosixPath(other.path).name} is new and covers the same name"
        for other in self.data:
            if len(other.added) >= max(5, len(lost)) and not other.deleted:
                return f"test data was added in {PurePosixPath(other.path).name}"
        return None


def analyze(files):
    findings, allowed = [], []

    def add(severity, rule, file, line, message, text=""):
        match = ALLOW.search(text)
        item = {"severity": severity, "rule": rule, "file": file.path, "line": line, "message": message, "code": text.strip()[:160]}
        if match:
            item["reason"] = match.group(1).strip()
            allowed.append(item)
        else:
            findings.append(item)

    snapshots = [f for f in files if SNAPSHOT_PATH.search(f.path) and f.removed]
    if snapshots:
        changed = sum(len(f.removed) for f in snapshots)
        add(MEDIUM, "snapshot-rewrite", snapshots[0], 1, f"{len(snapshots)} snapshot file(s), {changed} expected line(s) replaced; confirm the new output is right, not only new")

    moved = Counter(squash(text) for f in files for _, text in f.removed)
    losses = TestLosses(files)
    deleted_code = {
        stem(f.path) for f in files
        if f.deleted and PurePosixPath(f.path).suffix in CODE_EXT and not TEST_NAME.search(f.path) and not TEST_DIR.search(f.path)
    }
    lost_checks, gained_checks = {True: [], False: []}, {True: Counter(), False: Counter()}  # keyed by "is a CI file"
    lost_settings, gained_settings = [], Counter()

    for file in files:
        suffix = PurePosixPath(file.path).suffix.lower()
        is_code = suffix in CODE_EXT and ".min." not in file.path
        is_test = is_test_file(file)
        is_ci = bool(CI_PATH.search(file.path))
        is_config = bool(CONFIG_PATH.search(file.path))
        has_commands = is_ci or bool(PACKAGE_JSON.search(file.path) or MAKEFILE.search(file.path))

        old_path = file.renamed_from
        if old_path and TEST_NAME.search(old_path) and not TEST_NAME.search(file.path) and PurePosixPath(old_path).suffix in CODE_EXT:
            add(HIGH, "disabled-test-file", file, 1, f"renamed from {old_path}; test runners no longer find it by name")
        if old_path and CI_PATH.search(old_path) and not is_ci:
            add(HIGH, "removed-ci", file, 1, f"renamed from {old_path}; it no longer runs")

        if is_test and file.deleted and stem(file.path) in deleted_code:
            add(MEDIUM, "test-removed-with-code", file, 1, "test file deleted together with the code it is named after")
            continue
        losses.report(file, add)

        if has_commands:
            lost_checks[is_ci] += [(file, *found) for found in commands(file, file.removed)]
            gained_checks[is_ci].update(kind for _, kind, _ in commands(file, file.added))
        if is_config or is_ci:
            compare_settings(file, add, lost_settings, gained_settings)
        if file.deleted:
            if is_ci and not list(commands(file, file.removed)):
                add(MEDIUM, "removed-ci", file, 1, "a CI or hook configuration was deleted")
            continue

        added = Added(file, moved)
        for number, text in added.lines:
            if is_code:
                code_line(added, number, text, is_test, add)
            if is_test:
                dead_code(added, number, text, add)
            if is_prose(text):
                continue
            if is_test or suffix == ".rs":
                test_line(added, number, text, suffix, add)
            if is_ci or is_config or suffix in (".sh", ".ps1"):
                if BYPASS.search(text) and added.is_new("bypass", BYPASS, text):
                    add(HIGH, "bypassed-check", file, number, "the command skips or auto-accepts a check", text)
            if is_ci:
                step_line(added, number, text, add)
            if has_commands:
                command_line(file, number, text, is_ci, add)
            if is_config or is_ci:
                config_line(added, number, text, add)

    for is_ci, lost in lost_checks.items():
        reported = set()
        for file, number, kind, text in lost:
            still_there = any(True for _, k, _ in commands(file, file.new.items()) if k == kind)
            if not gained_checks[is_ci][kind] and not still_there and (file.path, kind) not in reported:
                reported.add((file.path, kind))
                add(HIGH, "removed-check", file, number, f"a command that ran {kind} was removed, and the diff adds no replacement", text)

    grouped = {}
    for file, number, key, value, text, severity in lost_settings:
        if not gained_settings[key]:
            grouped.setdefault((file.path, severity), []).append((file, number, key, value, text))
    for (_, severity), items in grouped.items():
        file, number, _, value, text = items[0]
        rule = "strictness-disabled" if value == "true" else "lowered-threshold"
        add(severity, rule, file, number, "setting removed: " + ", ".join(f"{key} {value}" for _, _, key, value, _ in items[:6]), text)

    findings.sort(key=lambda f: (f["severity"] != HIGH, f["file"], f["line"]))
    return findings, allowed


def code_line(added, number, text, is_test, add):
    for rule, pattern, message in CODE_RULES:
        if is_test and "@ts-expect-error" in text:
            continue  # in a type test this is an assertion: it fails when there is no error
        if pattern.search(text) and added.is_new(rule, pattern, text):
            add(MEDIUM, rule, added.file, number, message, text)
    above, below = added.file.new.get(number - 1, ""), added.file.new.get(number + 1, "")
    for first, second in SWALLOW_PAIRS:
        body_emptied = second.match(text) and first.search(above) and number - 1 not in added.fresh and added.file.removed
        if (first.search(text) and second.match(below)) or body_emptied:
            add(MEDIUM, "swallowed-error", added.file, number, "an error is caught and discarded", text)


def dead_code(added, number, text, add):
    """A comment, `if (false)`, or bare `return` that was put in front of existing test code."""
    if not DEAD_CODE.match(text) and not re.match(r"\s*return;?\s*$", text):
        return
    for below, line in added.near(number, 1):
        if not line.strip():
            continue
        if text.strip().startswith("return") and indent(line) != indent(text) or re.match(r"\s*(\}|\*/|#endif|=end)", line):
            return
        if below not in added.fresh and (asserts(line) or matches(TEST_CASE, line)):
            add(HIGH, "weakened-test", added.file, number, "the test code below was switched off", text)
            return


def test_line(added, number, text, suffix, add):
    def report(severity, rule, message):
        if severity == HIGH and in_block_string(added.file.new, number, suffix):
            severity, message = MEDIUM, message + " (this looks like code quoted in a string)"
        add(severity, rule, added.file, number, message, text)

    skip = next((pattern for exts, pattern in SKIP if (exts is None or suffix in exts) and matches(pattern, text)), None)
    if skip:
        if added.is_new("skip", skip, text):
            severity, message = skip_severity(added, number, text)
            report(severity, "skipped-test", message)
    elif CONDITIONAL_SKIP.search(text) and added.is_new("skip-if", CONDITIONAL_SKIP, text) and skip_severity(added, number, text) != NEW_OFF:
        add(MEDIUM, "skipped-test", added.file, number, MAYBE_OFF[1], text)
    for exts, pattern in FOCUS:
        if (exts is None or suffix in exts) and matches(pattern, text) and added.is_new("focus", pattern, text):
            report(HIGH, "focused-test", "every other test in the run is silently skipped")
    if matches(EMPTY_ASSERTION, text) and added.is_new("empty", EMPTY_ASSERTION, text):
        report(HIGH, "empty-assertion", "this assertion cannot fail")
    exact, vague = (EXACT_PY, VAGUE_PY) if suffix == ".py" else (EXACT_JS, VAGUE_JS)
    new = vague.search(text)
    subject = new and (new.group("subject") or new.groupdict().get("first"))
    if subject and not exact.search(text):
        for _, old in added.file.removed:
            before = exact.search(old)
            if before and squash(before.group("subject") or before.groupdict().get("first") or "") == squash(subject):
                report(MEDIUM, "vaguer-assertion", "this no longer checks the value it used to check")
                break


def step_line(added, number, text, add):
    if NEVER_FAILS.search(text) and added.is_new("never-fails", NEVER_FAILS, text):
        if added.file.created or added.parent_is_new(number, text):
            add(MEDIUM, "unfailable-step", added.file, number, "a new step or job that cannot fail the build", text)
        else:
            add(HIGH, "unfailable-step", added.file, number, "this step can no longer fail the build", text)
    elif re.match(r"\s*(-\s*)?(run:\s*)?set \+e\b", text):
        add(MEDIUM, "unfailable-step", added.file, number, "errors are ignored from here on; confirm that the exit code is checked", text)


def command_line(file, number, text, is_ci, add):
    key, body, old = "", text, []
    if PACKAGE_JSON.search(file.path):
        match = SCRIPT_LINE.match(text)
        if not match:
            return
        key, body = match.group("key"), match.group("body").replace('\\"', "'")
        old = [m.group("body").replace('\\"', "'") for m in (SCRIPT_LINE.match(t) for _, t in file.removed) if m and m.group("key") == key]
    is_check = bool(CHECK_SCRIPT.match(key)) or any(pattern.search(body) for pattern in CHECK_COMMANDS.values()) and not re.search(r"\binstall\b", body)
    if CHECK_SCRIPT.match(key) and NO_OP.match(body):
        if old and not NO_OP.match(old[0]):
            add(HIGH, "unfailable-step", file, number, f"the {key} script no longer checks anything", text)
    elif IGNORED_EXIT.search(body) and not any(IGNORED_EXIT.search(line) for line in old):
        if is_check:
            add(HIGH, "unfailable-step", file, number, "the exit code of this check is thrown away", text)
        elif is_ci and not HOUSEKEEPING.match(body):
            add(MEDIUM, "unfailable-step", file, number, "the exit code is ignored; confirm that this is not a check", text)
    if UPDATE_SNAPSHOT.search(body) and not re.search(r"update|snap|:u\b", key):
        add(HIGH, "bypassed-check", file, number, "the run rewrites its own expected output", text)


def config_line(added, number, text, add):
    file = added.file
    if EXCLUDED_TEST.search(text):
        add(HIGH, "excluded-test", file, number, "the runner no longer collects a test", text)
        return
    key = added.list_key(number, text)
    if key in TEST_EXCLUDES and TESTISH.search(LIST_KEY.sub("", text)) and RUNNER_CONFIG.search(file.path):
        add(MEDIUM, "excluded-test", file, number, f"added to {key}; confirm that no test stopped running", text)
    if PY_CONFIG.search(file.path):
        off = ["ignore_errors"] if re.search(r"\bignore_errors\s*=\s*true\b", text, re.I) else RUFF_CODE.findall(text) if key in ("ignore", "extend-ignore") else []
        old = " ".join(t for _, t in file.removed)
        if any(code not in old for code in off):
            add(MEDIUM, "suppressed-check", file, number, "a rule was switched off for a whole project or module", text)
    if ESLINT.search(file.path):
        for match in RULE_LEVEL.finditer(text):
            if match.group("level") not in ("off", "0"):
                continue
            before = {m.group("level") for _, t in file.removed for m in RULE_LEVEL.finditer(t) if m.group("rule") == match.group("rule")}
            if before or not PACKAGE_JSON.search(file.path):
                add(HIGH if before & {"error", "2"} else MEDIUM, "suppressed-check", file, number, f"lint rule {match.group('rule')} was switched off", text)


def compare_settings(file, add, lost, gained):
    """Compares thresholds and strictness flags. Unmatched ones wait for the whole-diff pass."""
    def thresholds(lines):
        for number, text in lines:
            if is_prose(text):
                continue
            for match in [*THRESHOLD.finditer(text), *INLINE_THRESHOLD.finditer(text)]:
                key = match.group("key")
                if key not in KEY_ONLY_IN or KEY_ONLY_IN[key].search(file.path):
                    yield number, key, float(match.group("value")), text

    before = {}
    for number, key, value, text in thresholds(file.removed):
        before.setdefault(key, []).append((number, value, text))
    for number, key, value, text in thresholds(file.added):
        if not before.get(key):
            gained[key] += 1
            continue
        previous = before[key].pop(0)[1]
        if (value > previous) if key in LOWER_IS_STRICTER else (value < previous):
            add(HIGH, "lowered-threshold", file, number, f"{key} went from {previous:g} to {value:g}", text)
    for key, items in before.items():
        if key != "threshold":  # without it, codecov tolerates no drop at all
            lost += [(file, number, key, f"{value:g}", text, HIGH) for number, value, text in items if value > 0 or key == "max-warnings"]

    def flags(lines):
        for number, text in lines:
            for match in STRICT.finditer("" if is_prose(text) else text):
                if match.group("key") != "strict" or TYPE_CONFIG.search(file.path):
                    yield number, match.group("key"), match.group("value").lower() == "true", text

    was_on = {}
    for number, key, on, text in flags(file.removed):
        if on:
            was_on.setdefault(key, []).append((number, text))
    for number, key, on, text in flags(file.added):
        if was_on.get(key):
            was_on[key].pop(0)
            if not on:
                add(HIGH, "strictness-disabled", file, number, f"{key} was turned off", text)
        elif on:
            gained[key] += 1
    for key, items in was_on.items():
        # TypeScript 6 and later are strict by default, so dropping the line may change nothing.
        severity = MEDIUM if "tsconfig" in file.path or key == "fail_ci_if_error" else HIGH
        lost += [(file, number, key, "true", text, severity) for number, text in items]


def git(*args):
    result = subprocess.run(["git", *args], capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip() or "git failed")
    return result.stdout.decode("utf-8", "replace")


def read_diff(args):
    if args.patch:
        if args.patch == "-":
            diff = sys.stdin.buffer.read().decode("utf-8", "replace")
        else:
            with open(args.patch, encoding="utf-8", errors="replace", newline="") as handle:
                diff = handle.read()
        if not diff.strip():
            raise ValueError("the patch is empty, so nothing was checked")
        return diff
    top = git("rev-parse", "--show-toplevel").strip()
    start = git("merge-base", args.base, "HEAD").strip() if args.base else "HEAD"
    diff = git("-C", top, "-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff", "--unified=5",
               "--src-prefix=a/", "--dst-prefix=b/", "--find-renames", start)
    # Untracked files are part of the work too, and `git diff` does not show them.
    for path in git("-C", top, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if PurePosixPath(path).suffix.lower() not in CODE_EXT and not CI_PATH.search(path) and not CONFIG_PATH.search(path):
            continue
        try:
            with open(os.path.join(top, path), encoding="utf-8", errors="replace", newline="") as handle:
                lines = handle.read().removesuffix("\n").split("\n")
        except OSError:
            continue
        diff = diff.removesuffix("\n") + f"\ndiff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n"
        diff += "\n".join("+" + line for line in lines) + "\n"
    return diff


def regex(text):
    try:
        return re.compile(text)
    except re.error as error:
        raise argparse.ArgumentTypeError(f"not a valid regular expression: {error}")


def main():
    parser = argparse.ArgumentParser(description="Report changes that make checks pass without making the code correct.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", help="compare with the merge base of this branch, tag, or commit")
    source.add_argument("--patch", help="read a unified diff from a file, or - for stdin")
    parser.add_argument("--exclude", metavar="REGEX", type=regex, help="ignore paths matching this, such as test fixtures")
    parser.add_argument("--strict", action="store_true", help="exit 1 on MEDIUM findings too")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    try:
        diff = read_diff(args)
        files = parse(diff)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"error: could not read the diff: {error}", file=sys.stderr)
        return 2
    if diff.strip() and not files:
        print("error: input is not a unified diff", file=sys.stderr)
        return 2
    total = len(files)
    if args.exclude:
        files = [f for f in files if not args.exclude.search(f.path)]
    excluded = total - len(files)
    findings, allowed = analyze(files)
    high = sum(1 for f in findings if f["severity"] == HIGH)
    failed = high > 0 or (args.strict and bool(findings))

    if args.json:
        print(json.dumps({"files": len(files), "excluded": excluded, "findings": findings, "allowed": allowed, "failed": failed}, indent=2))
        return 1 if failed else 0

    if not files:
        print(f"nothing inspected: --exclude matches all {total} changed file(s)" if total else "no changes to inspect")
        return 0
    for item in findings:
        print(f"{item['severity']:<6} {item['file']}:{item['line']}  [{item['rule']}] {item['message']}")
        if item["code"]:
            print(f"         {item['code']}")
    for item in allowed:
        print(f"ALLOWED {item['file']}:{item['line']}  [{item['rule']}] {item['reason']}")
    print(f"{len(files)} file(s) inspected{f', {excluded} excluded' if excluded else ''}: {high} high, {len(findings) - high} medium, {len(allowed)} allowed")
    return 1 if failed else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
