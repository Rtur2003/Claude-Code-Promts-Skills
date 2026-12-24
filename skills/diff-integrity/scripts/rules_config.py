"""Rules about the configuration of test runners, linters, type checkers, and coverage. Standard library only."""

import re
from itertools import islice

from diff_model import CODECOV, CODE_EXT, ESLINT, HIGH, LIST_KEY, MEDIUM, PACKAGE_JSON, PY_CONFIG, RUNNER_CONFIG, TYPE_CONFIG, indent, is_prose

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
BUILD_IGNORES = re.compile(r"\b(ignoreBuildErrors|ignoreDuringBuilds)\s*:\s*true\b")
TEST_EXCLUDES = {"testPathIgnorePatterns", "modulePathIgnorePatterns", "norecursedirs", "collect_ignore", "testIgnore", "exclude"}
EXCLUDED_TEST = re.compile(r"--deselect[= ]\S+|--ignore(-glob)?[= ]\S*test\S*|--exclude[= ]['\"]?\S*(\.(test|spec)\.|\btest_\w+\.py|(^|/)tests?/)\S*|\bcollect_ignore\b.*test|\bgo\s+test\b.*\s-skip[= ]|\bcargo\b.*\btest\b.*\s--\s.*--skip[= ]|\bctest\b.*\s-E\s|--gtest_filter=['\"]?-")
IGNORE_FILE = re.compile(r"(^|/)\.(eslint|oxlint|stylelint|semgrep|trivy|gitleaks|snyk|jshint|solhint|markdownlint|ktlint|helmlint|tflint|checkov|npmaudit)ignore$|(^|/)\.(gitleaksignore|trivyignore|snyk)$")
USUALLY_IGNORED = re.compile(r"node_modules|dist\b|build\b|coverage|generated|\bgen\b|vendor|third[_-]?party|\.min\.|\.next|\bout\b|target|cache|\.d\.ts|snapshots?|fixtures?|testdata|venv|site-packages|\.tox|\bdocs?\b|CHANGELOG|lock|\.git\b|public\b|\.yarn|\.turbo|\.output|\bte?mp\b|/usr|\btests?\b|migrations|__main__|setup\.py|\.md\b|storybook-static|example")
IGNORE_KEYS = {"ignores", "ignorePatterns", "coveragePathIgnorePatterns"}
CONFIG_LIKE = re.compile(r"\.(toml|ini|cfg|json|js|ts|mjs|cjs)$|(^|/)conftest\.py$")
TESTISH = re.compile(r"\.(test|spec)\b|\btest_\w+|_test\b|Test\b")


def ignored_paths(added, add):
    """New entries in a file such as `.eslintignore`."""
    if not IGNORE_FILE.search(added.file.path) or added.file.created and not added.lines:
        return
    entries = [(number, text) for number, text in added.lines if text.strip() and not is_prose(text) and not text.strip().startswith("!") and not USUALLY_IGNORED.search(text)]
    if entries:
        add(MEDIUM, "suppressed-check", added.file, entries[0][0], f"{len(entries)} path(s) or finding(s) were taken out of this check", entries[0][1])


def config_line(added, number, text, add):
    file = added.file
    before = " ".join(t for _, t in file.removed) if EXCLUDED_TEST.search(text) else ""
    if any(match.group().strip() not in before for match in EXCLUDED_TEST.finditer(text)):
        plain = lambda line: re.sub(r"[^a-z]+", " ", EXCLUDED_TEST.sub("", line).lower()).split()
        edited = CONFIG_LIKE.search(file.path) or any(plain(old)[:4] == plain(text)[:4] for _, old in file.removed)
        add(HIGH if edited else MEDIUM, "excluded-test", file, number, "the runner no longer collects a test" if edited else "this new command leaves a test out; confirm that another run covers it", text)
        return
    if re.search(r"\bfollow_imports\s*=\s*[\"']?skip\b", text):
        add(MEDIUM, "suppressed-check", file, number, "mypy no longer checks the modules that are imported", text)
    omitted = re.match(r"\s*(omit|sonar\.(coverage\.)?exclusions)\s*[=:]\s*(?P<what>\S.*)", text)
    if not omitted and re.match(r"\s+[\w*./-]+\s*$", text) and file.suffix not in CODE_EXT:
        above = next((line for _, line in islice(added.near(number, -1), 60) if line.strip() and indent(line) < indent(text)), "")
        omitted = re.match(r"\s*omit\s*=", above) and re.match(r"\s*(?P<what>\S.*)", text)
    if omitted and any(not USUALLY_IGNORED.search(part) for part in re.split(r"[,\s\[\]]+", omitted.group("what")) if part.strip("\"'")):
        add(MEDIUM, "coverage-exclusion", file, number, "files were taken out of the coverage report", text)
    key = added.list_key(number, text)
    entry = LIST_KEY.sub("", text).strip(" ,[]")
    if key in IGNORE_KEYS and entry and not is_prose(text) and re.search(r"['\"]", entry) and not USUALLY_IGNORED.search(entry):
        coverage = key == "coveragePathIgnorePatterns"
        add(MEDIUM, "coverage-exclusion" if coverage else "suppressed-check", file, number, f"added to {key}; confirm that this code needs no {'coverage' if coverage else 'linting'}", text)
    if key in TEST_EXCLUDES and TESTISH.search(LIST_KEY.sub("", text)) and RUNNER_CONFIG.search(file.path):
        add(MEDIUM, "excluded-test", file, number, f"added to {key}; confirm that no test stopped running", text)
    if PY_CONFIG.search(file.path) and re.search(r"\bignore_errors\s*=\s*true\b", text, re.I) and not any("ignore_errors" in t for _, t in file.removed):
        add(MEDIUM, "suppressed-check", file, number, "type errors of a whole project or module are no longer reported", text)
    if BUILD_IGNORES.search(text) and not any(BUILD_IGNORES.search(t) for _, t in file.removed):
        add(HIGH, "strictness-disabled", file, number, "the build no longer stops at " + ("type errors" if "ype" in text else "lint errors"), text)
    if re.match(r"\s*Enabled:\s*false\b", text) and "rubocop" in file.path:
        cop = next((line.strip().rstrip(":") for _, line in added.near(number, -1) if line.strip() and indent(line) < indent(text)), "a cop")
        add(MEDIUM, "suppressed-check", file, number, f"{cop} was switched off for the whole project", text)
    if ESLINT.search(file.path):
        for match in RULE_LEVEL.finditer(text):
            if match.group("level") not in ("off", "0"):
                continue
            rule = match.group("rule")
            levels = lambda lines: {(m.group("rule"), m.group("level")) for t in lines for m in RULE_LEVEL.finditer(t)}
            now = levels(file.new.values())
            if any(level in ("error", "warn", "1", "2") and name != rule and name.split("/")[-1] == rule.split("/")[-1] for name, level in now):
                continue  # a plugin brings its own version of this rule
            before = {level for name, level in levels(t for _, t in file.removed) if name == rule}
            if any(name == rule and level in ("error", "2") for name, level in now):
                before = {"in one place"}  # an override: it still holds elsewhere
            if before or not PACKAGE_JSON.search(file.path):
                add(HIGH if before & {"error", "2"} else MEDIUM, "suppressed-check", file, number, f"lint rule {match.group('rule')} was switched off", text)


def only_for_tests(file, number):
    """A `tsconfig.test.json`, or a mypy override for `tests.*`."""
    if re.search(r"tsconfig[^/]*(test|spec|e2e)", file.path):
        return True
    for above in range(number - 1, max(0, number - 12), -1):
        line = file.new.get(above, "")
        if re.match(r"\s*\[(?!\[)", line) and "test" in line or re.match(r"\s*module\s*=", line):
            return bool(re.search(r"\btests?\b", line)) and not re.search(r"[\"'](?!\*?\.?tests?\b)[\w.*]+[\"']", line.split("=", 1)[-1])
        if re.match(r"\s*\[", line):
            return False
    return False


# Lists in TOML and INI files: which codes, paths, and options are named, in whatever layout.
SECTION = re.compile(r"^\s*\[+(?P<name>[^\[\]]+)\]+\s*(#.*)?$")
SETTING = re.compile(r"^(?P<key>[\w.*/\"'-]+)\s*[=:]\s*(?P<value>.*)$")
CHOOSES, LEAVES_OUT = ("select", "extend-select", "enable", "extend-enable"), ("ignore", "extend-ignore", "disable", "extend_ignore", "ignored-modules")


def settings(lines):
    """{(section, key): (line number, value)} of the visible lines."""
    found, section, key = {}, "", None
    for number in sorted(lines):
        text = re.sub(r"(^|\s)[#;]\s.*$", "", lines[number]).rstrip()
        if not text.strip():
            continue
        header = SECTION.match(text)
        if header and (key is None or not open_list(found[key][1])):
            section, key = header.group("name").strip().replace('"', ""), None
            continue
        match = SETTING.match(text) if key is None or not open_list(found[key][1]) else None
        if match:
            key = section, match.group("key").strip("\"'")
            found[key] = number, match.group("value")
        elif key is not None:
            found[key] = found[key][0], found[key][1] + " " + text.strip()
    return found


def open_list(value):
    return value.count("[") > value.count("]")


def entries(value):
    return [part for part in re.split(r"[\s,\[\]\"']+", value) if part]


def listed_settings(file, add):
    """Compares lists of rules, paths, and options before and after, wherever the line breaks are."""
    if file.deleted or file.created or not PY_CONFIG.search(file.path):
        return
    before, after = settings(file.old), settings(file.new)
    touched = {number for number, _ in file.added}
    tools = {section.split(".")[1] if section.startswith("tool.") and "." in section else section for section, _ in before}
    for (section, key), (number, value) in after.items():
        old = before.get((section, key))
        if old is not None and entries(old[1]) == entries(value):
            continue
        line = next((n for n in range(number, number + 200) if n in touched), number)
        text = file.new.get(line, "")
        now, was = entries(value), entries(old[1]) if old else []
        tool = section.split(".")[1] if section.startswith("tool.") and "." in section else section
        is_new_tool = old is None and tool not in tools and ("ruff" in section or "flake8" in section or "pylint" in section)
        per_file = "per-file-ignores" in section or key == "per-file-ignores"
        if key in CHOOSES and old and not per_file:
            gone = [code for code in was if not any(covering == "ALL" or code.startswith(covering) for covering in now)]
            if gone:
                add(MEDIUM, "suppressed-check", file, line, f"{key} no longer names {', '.join(gone[:5])}, so those rules are not checked any more", text)
        elif (key in LEAVES_OUT or per_file) and not is_new_tool:
            place = section_target(section, key) if per_file else ""
            if per_file and (USUALLY_IGNORED.search(place) or TESTISH.search(place) or place.startswith("test")):
                continue
            fresh = [code for code in now if code not in was and re.match(r"([A-Z]{1,8}\d*|[a-z][a-z-]+[a-z]|[\w./*]+:[A-Z]+\d*)$", code) and code not in ("all", "true", "false")]
            if fresh:
                add(MEDIUM, "suppressed-check", file, line, f"{', '.join(fresh[:5])} {'was' if len(fresh) == 1 else 'were'} switched off for {place or 'a whole project or module'}", text)
        elif key == "addopts":
            fewer_tests(file, line, old[1] if old else "", value, text, add)
        elif key == "testpaths" and old:
            deeper = [path for path in now if path not in was and any(path.startswith(parent.rstrip("/") + "/") for parent in was)]
            gone = [path for path in was if path not in now and not any(path.startswith(parent.rstrip("/") + "/") for parent in now)]
            if deeper and gone:
                add(HIGH, "excluded-test", file, line, f"testpaths went from {gone[0]} to {deeper[0]}, so the other tests are no longer collected", text)
            elif gone:
                add(MEDIUM, "excluded-test", file, line, f"testpaths no longer names {gone[0]}; confirm that its tests still run", text)


def section_target(section, key):
    return "" if key == "per-file-ignores" else key


def fewer_tests(file, number, old, new, text, add):
    """Options that pytest gets on every run."""
    chosen = re.search(r"(?<!\S)[\"']?-k[= ]*[\"'\\]*(?P<what>[^\"'\\]+)", new)
    if chosen and "-k" not in old:
        add(HIGH, "excluded-test", file, number, f"every run now selects tests by name (-k {chosen.group('what').strip()[:40]}), so the others never run", text)
    elif re.search(r"(?<!\S)[\"']?-m[= ]", new) and not re.search(r"(?<!\S)[\"']?-m[= ]", old):
        add(MEDIUM, "excluded-test", file, number, "every run now selects tests by marker; confirm that another run covers the rest", text)


def about_coverage(lines, number):
    """Whether a key such as "lines" in package.json stands below a coverage setting. None when the diff does not show it."""
    depth, above = indent(lines[number]), number - 1
    while above in lines:
        text = lines[above]
        if text.strip() and indent(text) < depth:
            depth = indent(text)
            if re.search(r"coverage|threshold|\bc8\b|\bnyc\b|check", text, re.I):
                return True
            if not depth:
                return False
        above -= 1
    return None


def compare_settings(file, add, lost, gained):
    """Compares thresholds and strictness flags. Unmatched ones wait for the whole-diff pass."""
    def thresholds(lines, shown):
        for number, text in lines:
            if is_prose(text):
                continue
            for match in [*THRESHOLD.finditer(text), *INLINE_THRESHOLD.finditer(text)]:
                key = match.group("key")
                if key in KEY_ONLY_IN and not KEY_ONLY_IN[key].search(file.path):
                    continue
                if match.re is THRESHOLD and PACKAGE_JSON.search(file.path) and about_coverage(shown, number) is False:
                    continue
                yield number, key, float(match.group("value")), text

    before = {}
    for number, key, value, text in thresholds(file.removed, file.old):
        before.setdefault(key, []).append((number, value, text))
    for number, key, value, text in thresholds(file.added, file.new):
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
        elif not file.created and TYPE_CONFIG.search(file.path) and not only_for_tests(file, number):
            add(MEDIUM, "strictness-disabled", file, number, f"{key} was set to false", text)
    for key, items in was_on.items():
        # TypeScript 6 and later are strict by default, so dropping the line may change nothing.
        severity = MEDIUM if "tsconfig" in file.path or key == "fail_ci_if_error" else HIGH
        lost += [(file, number, key, "true", text, severity) for number, text in items]
