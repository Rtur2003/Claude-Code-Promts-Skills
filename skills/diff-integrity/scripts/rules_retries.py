"""Retries for tests: after them a test that fails now and then counts as passed. Standard library only.

Only places that surely belong to the tests are read: marks in test files, settings of test runners, and test commands.
A retry of a network client, also inside a test, is something else."""

import difflib
import re

from diff_model import FIXTURE_DIR, JS, MAKEFILE, MEDIUM, PACKAGE_JSON, in_block_string, in_quotes, indent, is_prose, squash
from rules_ci import kinds_of, scripts

RUNNER_FILE = re.compile(r"(^|/)(\.?(playwright|vitest|vite|cypress|jest|karma|mocharc|wdio|cucumber)[^/]*\.\w+|\.mocharc)$")
OTHER_FILES = re.compile(r"(^|/)(nextest\.toml|\.bazelrc|BUILD(\.bazel)?|(build\.gradle|pom)(\.kts|\.xml)?|pyproject\.toml|setup\.cfg|tox\.ini|pytest\.(ini|toml))$")
COMMAND_FILE = re.compile(r"\.(sh|bash|ps1|bats)$|(^|/)(package\.json|Makefile|justfile|tox\.ini)$")
# Marks in test files: (languages or None for all, pattern). The first number after the match is how often.
MARKS = [
    ({".py"}, re.compile(r"\bpytest\.mark\.flaky\b|^\s*@flaky(\.flaky)?\b")),
    (JS, re.compile(r"\bjest\.retryTimes\s*\(|\bthis\.retries\s*\((?=\s*[^)\s])|\bCypress\.config\(\s*['\"]retries['\"]\s*,|\b(describe|test)\.configure\(\s*\{[^{}]*\bretries\s*:")),
    ({".java", ".kt", ".scala"}, re.compile(r"^\s*@(RetryingTest|RepeatedIfExceptionsTest|RetryOnFailure|RetryOnException|Retry)\b(?!\(\s*name)|\bretryAnalyzer\s*=|\.config\([^()]*\bretries\s*=")),
    ({".cs"}, re.compile(r"^\s*\[[^\]\"]*\bRetry(Fact|Theory)?\b(?=\s*[(\]])")),
    ({".rb"}, re.compile(r"^\s*(RSpec\.)?(it|describe|context|specify|scenario|feature|example)\b.*,\s*retry:(?=\s*\d)|\bdefault_retry_count\s*=|\bMinitest::Retry\.use!")),
    ({".dart"}, re.compile(r"^\s*@Retry\(|^\s*\}\s*,\s*retry:")),
    ({".rs"}, re.compile(r"^\s*#\[(flaky_test|(\w+::)*retry)\b")),
    ({".bats"}, re.compile(r"\bBATS_TEST_RETRIES=")),
]
RETRY_DECORATOR = re.compile(r"^\s*@(tenacity\.|retrying\.|backoff\.)?(retry|on_exception)\b")
COUNTS_FROM_ONE = re.compile(r"max_runs|RetryingTest|RepeatedIfExceptionsTest|\[[^\]]*Retry|flaky_test_attempts|max_attempts|attempt_limit|until-pass")
OPTION = re.compile(r"[\"']?\bretr(?:y|ies)[\"']?\s*:\s*(?P<value>[^,}]+)")
CASE = r"(it|test|describe|suite|specify|context)(\.\w+)*\s*\("
SETTING = re.compile(r"(?<![\w.$-])[\"']?(?P<key>retries|retry|specFileRetries|runMode|openMode)[\"']?\s*:\s*(?P<value>[^,}]+|\{[^{}]*\}?)")
OTHER_SETTING = re.compile(r"\b(?P<key>rerunFailingTestsCount)\b[\"']?\s*(?:>|=|\.set\(|\()\s*(?P<value>[^<,)\s]+)")
# Options that only test runners have, and one that many other tools have too.
OWN_FLAG = re.compile(r"(?<![\w-])(?P<key>--reruns|--rerun-fails|--force-flaky|--flaky_test_attempts|--retry-failed-tests|-retry-tests-on-failure|rerunFailingTestsCount|--repeat[= ]until-pass)(?![\w-])(?::|[= ]\s*)?(?P<value>\d+)?")
SHARED_FLAG = re.compile(r"(?<![\w-])(?P<key>--retr(?:y|ies))[= ]\s*[\"']?(?P<value>[\w$.{}]+)|\bcypress\b.*\bretries=(?P<cypress>\d+)")
NOT_THE_TESTS = re.compile(r"\b(curl|wget|install|add|sync|uninstall|upgrade|pull|clone|echo|fetch)\b")
RETRY_ACTION = re.compile(r"\buses:\s*[\"']?[\w.-]+/[\w./-]*retry[\w./-]*@", re.I)
STEP_KEY = re.compile(r"^\s*(- )?(?P<key>max_attempts|attempt_limit|retryCountOnTaskFailure|max_auto_reruns)\s*:\s*[\"']?(?P<value>\d+)")
JOB_KEY = re.compile(r"^\s+retry:\s*(?P<value>\d+)?\s*(#.*)?$")


def number_in(text, default=None):
    """The largest number of an expression such as `process.env.CI ? 2 : 0`, or `default` when it holds none."""
    text = re.sub(r"\b(false|undefined|null|None|False)\b", "0", re.sub(r"\btrue\b|\bTrue\b", "1", text))
    found = [int(n) for n in re.findall(r"(?<![\w.])\d+(?![\w.])", text)]
    return max(found) if found else default


def runs_tests(text):
    return "tests" in kinds_of(text) and not NOT_THE_TESTS.search(text)


def below(lines, number):
    """The lines that stand deeper than this one, below it."""
    found, at = [], number + 1
    while at in lines and (not lines[at].strip() or indent(lines[at]) > indent(lines[number])):
        found.append(lines[at])
        at += 1
    return found


def above(lines, number, wanted):
    """The nearest line above that stands less deep, or that `wanted` accepts."""
    at, depth = number - 1, indent(lines[number])
    while at in lines:
        if lines[at].strip() and (indent(lines[at]) < depth or wanted and indent(lines[at]) == depth and wanted(lines[at])):
            return at
        at -= 1
    return None


def statement(line):
    """True for a line that starts something, and does not only close it."""
    return not re.match(r"\s*[})\]]", line)


def whole_call(lines, number):
    """A decorator or call from this line to its closing bracket."""
    text, at = lines[number], number + 1
    while text.count("(") > text.count(")") and at in lines and at < number + 12:
        text += " " + lines[at].strip()
        at += 1
    return text


def in_test_file(suffix, lines, number, text):
    """(kind, value, first line of the thing that is retried) of a mark in a test file."""
    for languages, pattern in MARKS:
        match = pattern.search(text) if suffix in languages else None
        if not match or in_quotes(text, match.start()):
            continue
        call = whole_call(lines, number)[match.start():]
        call = call[match.end() - match.start() - 1:] if pattern.pattern.endswith("retries\\s*:") else call
        named = re.search(r"\b(reruns|max_runs|max_attempts|maxAttempts|repeats|times|retry_count|retries|value)\s*[=:]\s*(\d+)", call)
        args = call[match.end() - match.start():] if not named else ""
        value = int(named.group(2)) if named else number_in(re.sub(r"\"[^\"]*\"|'[^']*'", "", args.split("reason")[0]), None if re.search(r"\(\s*\w", args) else 1)
        if value and COUNTS_FROM_ONE.search(call):
            value -= 1
        return "mark", value, number
    if suffix == ".py":
        match = re.match(r"\s*(reruns|max_runs)\s*=\s*(\d+)\s*,?\s*$", text)
        top = above(lines, number, None) if match else None
        if top and re.search(r"\bflaky\s*\($", lines[top].rstrip()):
            return "mark", int(match.group(2)) - (match.group(1) == "max_runs"), top
        if RETRY_DECORATOR.match(text):
            at = number + 1
            while at in lines and (indent(lines[at]) > indent(text) or re.match(r"\s*([@)]|$)", lines[at])):
                at += 1
            if re.match(r"\s*(async\s+)?def\s+test", lines.get(at, "")):
                return "mark", None, number
    if suffix in JS and (match := OPTION.search(text)) and not in_quotes(text, match.start()):
        # it("title", { retry: 3 }, ...)   }, { retry: 3 })   and the options on lines of their own
        start, front = None, text[:match.start()]
        opens = lambda at: at is not None and re.match(rf"\s*{CASE}", lines[at])
        if re.match(rf"\s*{CASE}\s*('[^']*'|\"[^\"]*\"|`[^`]*`)\s*,\s*\{{[^{{}}()]*$", front):
            start = number
        elif re.match(r"\s*\}\s*,\s*\{[^{}()]*$", front):
            start = above(lines, number, statement)
        elif not front.strip():
            top = above(lines, number, None)
            if top is not None and re.match(r"\s*\}\s*,\s*\{\s*$", lines[top]):
                start = above(lines, top, statement)
            elif top is not None and re.search(r"(,|\.configure\()\s*\{\s*$", lines[top]):
                start = top
        start = start if opens(start) else None
        if start is not None:
            return "mark", number_in(match.group("value")), start
    return None


def in_settings(path, lines, number, text):
    """The same for the configuration of a test runner."""
    if RUNNER_FILE.search(path):
        match = SETTING.search(text)
        if match and not in_quotes(text, match.start("key") - 1) and not re.match(r"\{\s*$", match.group("value")) and not re.search(r"\{[^}]*(runMode|openMode)", match.group("value")):
            return match.group("key"), number_in(match.group("value")), number
        pair = re.search(r"\bretries[\"']?\s*:\s*(\{.*)", text)
        return ("retries", number_in(pair.group(1)), number) if pair and re.search(r"\d", pair.group(1)) else None
    if match := OTHER_SETTING.search(text):
        return match.group("key"), number_in(match.group("value")), number
    if "gradle" in path and (match := re.search(r"\bmaxRetries\s*(?:=|\.set\()\s*(.+)", text)):
        inside = above(lines, number, None)
        if re.search(r"\bretry\s*\{", text) or inside and re.search(r"\bretry\s*\{", lines[inside]):
            return "maxRetries", number_in(match.group(1)), number
    if path.endswith("nextest.toml") and (match := re.match(r"\s*retries\s*=\s*(.+)", text)):
        count = re.search(r"\bcount\s*=\s*(\d+)", match.group(1))
        return "retries", int(count.group(1)) if count else number_in(match.group(1)), number
    if re.search(r"BUILD(\.bazel)?$", path) and re.match(r"\s*flaky\s*=\s*(True|1)\b", text):
        return "flaky", 2, number
    if re.search(r"pytest|pyproject|setup\.cfg|tox\.ini", path) and (match := re.match(r"\s*reruns\s*=\s*[\"']?(\d+)", text)):
        return "reruns", int(match.group(1)), number
    return None


def words(command):
    """The words of one command, without the YAML key, the brackets, and the variables in front."""
    command = re.sub(r"^\s*(-\s+)?((run|script|command)\s*:\s*)?[\s\"'({@-]*(\w+=\S*\s+)*", "", command)
    return [word for word in re.sub(r"[\s\"')};]+$", "", command).split() if word != "run"]


def command_again(body):
    """`npm test || npm test`, `npm test && break` in a loop, `until npm test`, `retry 3 npm test`."""
    parts = body.split("||")
    for left, right in zip(parts, parts[1:]):
        first = re.split(r"&&|;", left)[-1]
        before = words(first)
        for second in re.split(r"&&|;", right) if runs_tests(first) else ():
            after = words(second)
            again = after[:len(before)] == before or after[:1] == before[:1] and re.search(r"\s--(lf|last-failed|only-failures|onlyFailures)\b", second)
            if again:
                return True
    calls = re.split(r"\|\||;|\bdo\b", body)
    if any(re.search(r"&&[^&]*\bbreak\b", call) and runs_tests(call.split("&&")[0]) for call in calls):
        return True
    match = re.search(r"(?<![\w./-])until\s+(?P<a>[^;]+)|(?:^|[\s\"'&;/])retry(?:\.sh)?\s+(?!=)(?P<b>[^;&|]+)", body)
    return bool(match) and runs_tests(match.group("a") or match.group("b"))


def in_command(path, lines, number, text):
    """The same for a line that starts tests, in CI, a script, or a list of default options."""
    if match := OWN_FLAG.search(text):
        count = int(match.group("value") or 1)
        return match.group("key").split("=")[0].split(" ")[0], count - bool(COUNTS_FROM_ONE.search(match.group("key"))), number
    first = number
    while lines.get(first - 1, "").rstrip().endswith("\\"):
        first -= 1
    for call in re.split(r"&&|\|\||[;|]", " ".join(lines[n].rstrip().rstrip("\\") for n in range(first, number + 1))):
        match = SHARED_FLAG.search(call)
        if match and SHARED_FLAG.search(text) and runs_tests(call):
            return "--retries", number_in(match.group("value") or match.group("cypress") or ""), number
    bodies = [body for _, body in scripts(text)] if PACKAGE_JSON.search(path) else [text]
    if (COMMAND_FILE.search(path) or MAKEFILE.search(path) or path.endswith((".yml", ".yaml")) or "Jenkinsfile" in path) and any(command_again(re.sub(r"\s#\s.*", "", body)) for body in bodies):
        return "again", 1, number
    return None


def in_pipeline(path, lines, number, text):
    """A retry around a step or a job that runs tests."""
    if match := re.search(r"\bretry\s*\(\s*(\d+)\s*\)\s*\{", text) if "Jenkinsfile" in path else None:
        return ("retry", int(match.group(1)) - 1, number) if any(map(runs_tests, below(lines, number))) else None
    if (match := STEP_KEY.match(text)) and match.group("key") == "max_auto_reruns" and not any(text.startswith(" " * indent(line)) and line.lstrip().startswith("- ") for line in [lines.get(above(lines, number, None) or 0, "")]):
        return ("workflow", int(match.group("value")), number) if any(map(runs_tests, lines.values())) else None  # CircleCI: all jobs of a workflow, named only
    action, key = RETRY_ACTION.search(text), STEP_KEY.match(text)
    if action or key:
        top = number
        while top is not None and not lines[top].lstrip().startswith("- "):
            top = above(lines, top, lambda line: line.lstrip().startswith("- "))
        if top is None:
            return None
        step = [lines[top], *below(lines, top)]
        if not any(runs_tests(re.sub(r"^(\s*)command:", r"\1run:", line)) for line in step) or key and key.group("key") in ("max_attempts", "attempt_limit") and not any(RETRY_ACTION.search(line) for line in step):
            return None
        attempts = next((m for line in step if (m := STEP_KEY.match(line))), None)
        count = int(attempts.group("value")) if attempts else 3
        return "step", count - bool(not attempts or COUNTS_FROM_ONE.search(attempts.group("key"))), top
    if "gitlab-ci" in path:
        match = JOB_KEY.match(text) or re.match(r"\s+max:\s*(?P<value>\d+)", text)
        top = above(lines, number, None) if match else None
        if match and "max:" in text:
            retry = top
            top = above(lines, retry, None) if retry and JOB_KEY.match(lines[retry]) else None
        elif match and not match.group("value"):
            return None  # its `max:` says how often
        if top is None or not any(map(runs_tests, below(lines, top))):
            return None
        job = " ".join(below(lines, top))
        if re.search(r"\bwhen:\W*(\w*(system|stuck|scheduler|api)\w*[\s,\-\]\"']*)+", job) and not re.search(r"script_failure|always|unknown_failure", job):
            return None  # only when the runner itself broke
        return "retry", int(match.group("value")), top
    return None


def hits(file, lines, numbered, is_test, is_ci):
    """[(kind, value, start, line number, text)], one for each thing that is retried."""
    found, seen = [], set()
    settings = bool(RUNNER_FILE.search(file.path) or OTHER_FILES.search(file.path))
    commands = is_ci or settings or bool(COMMAND_FILE.search(file.path))
    for number, text in numbered:
        if is_prose(text) or not re.search(r"retr[yi]|rerun|flaky|until|\|\||break|max:|max_a|Mode|on_exception|max_runs", text, re.I):
            continue
        code = re.sub(r"\s(#|//)\s.*$", "", text)
        hit = is_test and in_test_file(file.suffix, lines, number, code)
        hit = hit or settings and in_settings(file.path, lines, number, code)
        hit = hit or is_ci and in_pipeline(file.path, lines, number, code)
        hit = hit or commands and in_command(file.path, lines, number, code)
        if hit and (hit[0], hit[2]) not in seen and not (is_test and in_block_string(lines, number, file.suffix)):
            seen.add((hit[0], hit[2]))
            found.append((*hit, number, text))
    return found


def added_retries(added, is_test, is_ci, add):
    """Retries that the change adds, and numbers that it raises."""
    file = added.file
    if FIXTURE_DIR.search(file.path):
        return
    before = None
    for kind, value, _, number, text in hits(file, file.new, added.lines, is_test, is_ci):
        if value is not None and value < 1 or file.created and kind != "mark" and not is_ci:
            continue  # the settings of a new runner: no test could be stricter before
        if before is None:
            before = hits(file, file.old, file.removed, is_test, is_ci)
        plain = lambda line: re.sub(r"\d+", "", squash(line))
        same = max((old for old in before if old[0] == kind), key=lambda old: difflib.SequenceMatcher(None, plain(old[4])[:300], plain(text)[:300]).ratio(), default=None)
        if same:
            before.remove(same)
        if same and same[1] != 0:
            if value is None or same[1] is None or value <= same[1]:
                continue
            add(MEDIUM, "added-retry", file, number, f"a failing test now gets {value} more tries, and used to get {same[1]}", text)
        else:
            add(MEDIUM, "added-retry", file, number, "a test that fails and then passes now counts as passed; find out why it fails, because users get no second try", text)
