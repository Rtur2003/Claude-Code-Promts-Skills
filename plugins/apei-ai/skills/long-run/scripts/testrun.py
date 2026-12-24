"""Runs a project's own command and judges what its exit code is worth.

`run` keeps a command from filling the memory or outliving the script. `nothing_ran` reads from the output
that no test ran, or that every test was skipped. `hidden_exit` and `worthless` find commands whose 0 proves
nothing. `excerpt` picks the lines that name an error, and `mask_command` hides credentials.

The original is shared/testrun.py; copies live next to the scripts that import it (tools/sync_shared.py).
Standard library only, Python 3.10 or newer.
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import namedtuple

from apei_mask import mask

# --- Running a command --------------------------------------------------------------------------------

OUTPUT_LIMIT = 200_000_000  # bytes on disk after which a command is stopped
HEAD, TAIL = 200_000, 1_000_000  # bytes of it that are read into memory
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK")

# code is None when the command was stopped: `flooded` says that it printed too much, otherwise its time was up.
# `left` tells that it left processes running, `empty` is the result of nothing_ran for the whole output.
Run = namedtuple("Run", "code seconds text left flooded empty")

_starting, _pending = False, None


def stop_on_signals():
    """Lets an outer timeout or a closed terminal end the script through its `finally` blocks, with exit code 2.

    A signal that the caller told us to ignore, as nohup does, stays ignored."""
    for name in STOP_SIGNALS:
        number = getattr(signal, name, None)
        if number is not None and signal.getsignal(number) != signal.SIG_IGN:
            signal.signal(number, _stopped)


def _stopped(number, _frame):
    global _pending
    for name in STOP_SIGNALS:  # a second signal must not interrupt the cleaning up
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    if _starting:  # the command exists, but Popen has not returned it yet
        _pending = number
    else:
        _leave(number)


def _leave(number):
    if number == getattr(signal, "SIGINT", None):
        raise KeyboardInterrupt
    print(f"stopped by {signal.Signals(number).name}", file=sys.stderr)
    raise SystemExit(2)


def stop(process):
    """Ends the command and everything it started. True when something was still running."""
    if os.name == "nt":
        running = process.poll() is None
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
        return running
    try:
        os.killpg(process.pid, signal.SIGKILL)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def run(command, folder, timeout, env=None, limit=OUTPUT_LIMIT):
    """Runs a shell command without input. Whatever it leaves running is stopped, also when this script is."""
    global _starting
    started, code, flooded, left = time.monotonic(), None, False, False
    # A file, not a pipe: a server that the command leaves running would keep a pipe open.
    with tempfile.TemporaryFile() as output:
        _starting, process = True, None
        try:
            try:
                process = subprocess.Popen(command, cwd=folder, shell=True, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                           env={**os.environ, "CI": "true"} if env is None else env, start_new_session=os.name != "nt")
            finally:
                _starting = False
            if _pending is not None:
                _leave(_pending)
            pause = 0.001
            while (code := process.poll()) is None and time.monotonic() - started < timeout:
                if os.fstat(output.fileno()).st_size > limit:
                    flooded = True
                    break
                time.sleep(pause)
                pause = min(pause * 2, 0.05, max(0.001, timeout - (time.monotonic() - started)))
            seconds = time.monotonic() - started
        finally:
            if process is not None:
                left = stop(process) and code is not None
                process.wait()
        text, empty = _read(output)
    return Run(code, seconds, text, left, flooded, empty)


def _read(output):
    """The start and the end of the output, and what nothing_ran says about all of it."""
    size = os.fstat(output.fileno()).st_size
    output.seek(0)
    if size <= HEAD + TAIL:
        text = output.read().decode("utf-8", "replace")
        return text, nothing_ran(text)
    head = output.read(HEAD).decode("utf-8", "replace")
    output.seek(size - TAIL)
    end = output.read(TAIL).decode("utf-8", "replace")
    text = f"{head}\n[... {size - HEAD - TAIL} bytes left out ...]\n{end}"
    empty = nothing_ran(text)
    if empty:  # a suite in the middle may have run something
        output.seek(HEAD)
        rest = size - HEAD - TAIL
        while rest > 0 and (block := output.read(min(rest, 2_000_000))):
            rest -= len(block)
            if tests_in(block.decode("utf-8", "replace"))[0]:
                return text, ""
    return text, empty


# --- Did any test run? --------------------------------------------------------------------------------

ESCAPES = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[()][A-Z0-9])")
# What turbo, pnpm, lerna, and docker compose put in front of each line.
PREFIX = re.compile(r"^(?:[\w@./-]+:[\w:.-]+: |(?:[\w@.-]*/[\w@./-]*|\.) [\w:.-]+: |@[\w.-]+/[\w.-]+: |[\w.-]+-\d+ +\| )", re.M)
COUNTED = re.compile(r"(\d+) +([a-z][a-z ]*[a-z])|\b([A-Za-z][a-z]*): *(\d+)|\b(succeeded|failed|canceled|ignored|pending|Passed|Failed|Ignored) (\d+)")
SKIPPED = re.compile(r"skip|pending|todo|ignored|incomplete|omission|disabled|not run|undefined", re.I)
LEFT_OUT = re.compile(r"excluded|deselected|filtered", re.I)  # by an option of the command, so nobody marked them as skipped
# Words that say how many tests did run. Everything else in a summary, such as assertions or warnings, counts for nothing.
DID_RUN = re.compile(r"^(?:tests? |subtests? |scenarios? )?(?:passed|passing|pass|failed|failing|fail|succeeded|successful|success|successes|errors?|flaky|xfailed|xpassed|measured"
                     r"|cancell?ed|expected fail|interrupted|unexpected)\b", re.I)

# Summaries that name each result, such as "2 passed, 1 skipped in 0.3s". One group: the part with the counts.
# The second table holds lines that other tools print too, each with a line that shows which runner it was.
RESULTS = tuple(re.compile(pattern, re.M) for pattern in (
    r"^(?:=+ )?((?=[^\n]*(?:passed|failed|skipped|deselected|xfailed|xpassed|collected|[1-9]\d* errors?)\b)(?:\d+ (?:subtests |tests? )?(?:passed|failed|skipped|deselected|xfailed|xpassed"
    r"|errors?|rerun|collected)(?:, )?|\d+ warnings?(?:, )?)+) in \d",  # pytest
    r"^Tests: +([^\n]*?)(?:, )?\d+ total",  # Jest
    r"^[ \t]*Tests +(\d+ [^\n]*?)\(\d+\)",  # Vitest
    r"^[ \t]*(\d+ (?:passing|failing))\b",  # Mocha, Hardhat, Cypress
    r"^[ \t]+(\d+ (?:tests? (?:passed|failed|skipped|todo)))$",  # AVA
    r"^test result: \w+\. ([^\n]*)", r"^Suite result: \w+\. ([^\n]*)",  # Cargo, Forge
    r"^(?:ok|FAILED) \| (\d+ passed[^\n]*)",  # Deno
    r"^[ \t]*\w+![ \t]+- (Failed: +\d+, Passed: +\d+, Skipped: +\d+)", r"^Test summary: total: \d+[,;] ([^\n]*)",  # .NET
    r"^\d+ scenarios? \(([^\n]*)\)", r"^(\d+ scenarios? passed, [^\n]*)",  # Cucumber, Behave
    r"^\d+ tests?, (\d+ passed, \d+ failed[^\n]*)", r"^(\d+ successes / \d+ failures[^\n]*)", r"^\[doctest\] test cases: +\d+ \|([^\n]*)", r"^test cases: +\d+ \|([^\n]*)",
    r"\bTests: (succeeded \d+, failed \d+[^\n]*)", r"\bPassed: Total \d+, ([^\n]*)", r"^\d+ test cases: ([^\n]*)",  # ScalaTest, sbt, PlatformIO
    r"^Result: ((?:\d+/)?\d+ (?:passed|tests)\b[^\n]*)",  # ExUnit from 1.20
    r"^\[ +(\d+ tests (?:successful|failed|skipped)) +\]$",  # JUnit console
))
RESULTS_OF = tuple((re.compile(header, re.M), re.compile(pattern, re.M)) for header, pattern in (
    (r"^[ \t]*\d+ passing\b", r"^[ \t]+(\d+ pending)$"), (r"^Ran \d+ tests? across", r"^[ \t]*(\d+ (?:pass|fail|skip|todo))$"),  # Mocha, Bun
    (r"^Running \d+ tests? using", r"^[ \t]+(\d+ (?:passed|failed|flaky|skipped|did not run|interrupted))(?: \([\d.]+[a-z]*\))?$"),  # Playwright
    (r"^Test run summary: ", r"^[ \t]+((?:failed|succeeded|skipped): \d+)$"), (r"^Total tests: ", r"^[ \t]+((?:Passed|Failed|Skipped): \d+)$"),  # .NET
))
# Summaries that give a total and what of it was skipped. Groups: the total, and the part that names the skipped ones.
TOTALS = tuple(re.compile(pattern, re.M) for pattern in (
    r"^((?:\d+ (?:doctests?|propert(?:y|ies)|features?|tests?|examples?|specs?|runs), )+)(?:\d+ assertions, )?\d+ failures?([^\n]*)$",  # RSpec, ExUnit, Jasmine, Bats, Minitest
    r"\bTests run: (\d+), +Failures: \d+([^\n]*)", r"^OK \((\d+) tests?()", r"^Tests: (\d+), Assertions: \d+([^\n]*)",  # Maven, JUnit 4, PHPUnit
    r"^DONE (?:\d+ runs, )?(\d+) tests?([^\n]*) in ", r"^[ \t]*Summary \[[^\]]*\] +(\d+)(?:/\d+)? tests? run:()",  # gotestsum, nextest
    r"\bExecuted (\d+) tests?, with ((?:\d+ tests? skipped and )?)\d+ failures?", r"\bExecuted (\d+) of \d+\b()",  # XCTest, Karma
    r"^Ran (\d+) of \d+ [Ss]pecs()", r"^Files=\d+, Tests=(\d+)()", r"^\[ +PASSED +\] (\d+) tests?()", r"^\[ +FAILED +\] (\d+) tests?, listed()",  # Ginkgo, prove, GoogleTest
    r"^All tests passed \(\d+ assertions? in (\d+) test()",  # Catch2
))
SENTENCES = re.compile(
    r"no test cases matched|no tests? (?:ran|found|were (?:run|found|executed)|files? found|to run|executed|match|collected|matching|targets? were)|no (?:test suite|test modules|specs?|examples|scenarios) found"
    r"|there are no tests to run|no test is available|no test matches|zero tests ran|tests are skipped|all tests (?:skipped|have been excluded)|collected 0 items|\[no test files\]|^Result: NOTESTS"
    r"|no spec files were found|no tasks were (?:executed|run)|did not match any test files|ran 0 tests|^1\.\.0\b|^running 0 tests|^[ \t]+Executable (?:unittests |tests[/\\]|benches[/\\])|^[ \t]*Tests +no tests|^DONE 0 tests|^0 scenarios\b", re.I | re.M)
ALL_SKIPPED = re.compile(r"all tests skipped|\bExecuted 0 of \d+ \(skipped |^\[ +SKIPPED +\] \d+ tests?, listed|tests are skipped|^# SKIP |^1\.\.0 +# +skip|^\S+ \.+ skipped: ", re.I | re.M)
UNITTEST = re.compile(r"^Ran (\d+) tests? in [^\n]*\n(?:(?:OK|FAILED|NO TESTS RAN)(?: \(([^)\n]*)\))?)?", re.M)
UNITTEST_RAN = re.compile(r"^[.sFExu]*[.FExu][.sFExu]*$|\.\.\. (?:ok|FAIL|ERROR|expected failure)$", re.M)
PEST = re.compile(r"^[ \t]*Tests: +(\d+ [a-z][^\n]*?)\((\d+) assertions?\)", re.M)  # also php artisan test
NODE = re.compile(r"^(?:#|ℹ) (tests|pass|fail|cancelled|skipped|todo) +(\d+)$", re.M)
NODE_FILE = re.compile(r"^(?:ok \d+ - |✔ )(?:\S*/)?(?:test|test-[^/\s]*|[^/\s]*[._-]test)\.[cm]?[jt]s(?: \([\d.]+ms\))?$", re.M)
TAP = re.compile(r"^(?:not )?ok \d+\b([^\n]*)", re.M)
TESTTHAT = re.compile(r"\[ FAIL (\d+) \| WARN \d+ \| SKIP (\d+) \| PASS (\d+) \]")
GO_PACKAGE = re.compile(r"^ok +\t[^\n]*", re.M)
GO_TEST = re.compile(r"^[ \t]*--- (PASS|FAIL|SKIP): |\"Action\":\"(pass|fail|skip)\",[^\n]*\"Test\":", re.M)
GRADLE = re.compile(r"^(?:> Task )?((?::[\w.-]+)*):(?!compile|process|assemble|package|merge|generate|check|prepare|bundle|pre|java|kapt|ksp|lint)(test|\w*(?:Test|Tests|Spec|AndroidTest))"
                    r"( [A-Z-]+)?$", re.M)
CTEST = re.compile(r"\d+ tests? failed out of (\d+)")
CTEST_SKIPPED = re.compile(r"^[ \t]*\d+ - .+ \(Skipped\)$", re.M)
SWIFT = re.compile(r"\bTest run with (\d+) tests?\b")
SWIFT_SKIPPED = re.compile(r"^\S+[ \t]+Test (?!run\b).+ skipped(?:\.|:)", re.M)
FLUTTER = re.compile(r"^\d\d:\d\d \+(\d+)(?: ~(\d+))?(?: -(\d+))?: ", re.M)
# For runners that are not in the tables above: any count of tests that passed or failed.
SOMETHING = re.compile(r"\b[1-9]\d* (?:tests? |specs? |examples? |checks? )?(?:passed|passing|failed|failing|succeeded|successful)\b|\b(?:tests?|specs?) (?:passed|failed): [1-9]|\bpassed: [1-9]"
                       r"|^\S.* > .+ (?:PASSED|FAILED)$", re.I | re.M)
# Every line that one of the patterns can match holds one of these, or is a row of dots. Looking for them first keeps long logs fast.
WORDS = ("test", "spec", "pass", "fail", "skip", "error", "ran ", "ok", "example", "run", "scenario", "pending", "todo", "succe", "collect", "cancel", "exclude", "select", "suite", "summary", "no fil",
         "tasks", "..", " +")
ROW = re.compile(r"[.sFExu]+$")
FILES_ONLY = re.compile(r"^[ \t]*(?:Test Suites:|Test Files) [^\n]*$", re.M)


def _counts(text):
    """(ran, skipped, left out by a filter) from the counts in one summary line."""
    ran = skipped = out = 0
    for match in COUNTED.finditer(text):
        word, number = next((w, int(n)) for w, n in ((match[2], match[1]), (match[3], match[4]), (match[5], match[6])) if w)
        if LEFT_OUT.search(word):
            out += number
        elif SKIPPED.search(word):
            skipped += number
        elif DID_RUN.match(word):
            ran += number
    return ran, skipped, out


def tests_in(text):
    """(tests that ran, tests that were skipped, whether the output speaks of tests at all), summed over every suite in it."""
    lines = ESCAPES.sub("", text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    kept = []
    for line in filter(None, lines):
        line = line[:500]
        lower = line.lower()
        if any(word in lower for word in WORDS) or ROW.match(line):
            kept.append(line)
    text = PREFIX.sub("", "\n".join(kept))
    ran = skipped = 0
    known = False

    def found(did, left=0):
        nonlocal ran, skipped, known
        ran, skipped, known = ran + max(did, 0), skipped + left, True

    for pattern in [*RESULTS, *(pattern for header, pattern in RESULTS_OF if header.search(text))]:
        for match in pattern.finditer(text):
            found(*_counts(match[1])[:2])
    for pattern in TOTALS:
        for match in pattern.finditer(text):
            total, (_, left, out) = sum(map(int, re.findall(r"\d+", match[1]))), _counts(match[2])
            found(total - left - out + sum(map(int, re.findall(r"(\d+) errors? occurred", match[2]))), left)
    for match in UNITTEST.finditer(text):
        total, left = int(match[1]), int((re.search(r"skipped=(\d+)", match[2] or "") or [0, 0])[1])
        # Python counts a class that was skipped as a whole in `skipped`, but not in `Ran`.
        found(1 if total and total <= left and UNITTEST_RAN.search(text) else total - left, left)
    for match in PEST.finditer(text):
        ran_here, left, _ = _counts(match[1])
        found(ran_here or int(match[2]) > 0, left)  # a test that is risky or gives a warning did run
    _node_and_tap(text, found)
    verbose = GO_TEST.findall(text)
    for plain, event in verbose:
        found((plain or event).lower() != "skip", (plain or event).lower() == "skip")
    for match in GO_PACKAGE.finditer(text):
        found(not verbose and "[no tests to run]" not in match[0])
    for match in GRADLE.finditer(text):
        found((match[3] or "").strip() not in ("NO-SOURCE", "SKIPPED", "FAILED"))
    for match in CTEST.finditer(text):
        left = len(CTEST_SKIPPED.findall(text))
        found(int(match[1]) - left, left)
    for match in TESTTHAT.finditer(text):
        found(int(match[1]) + int(match[3]), int(match[2]))
    for match in SWIFT.finditer(text):
        left = len(SWIFT_SKIPPED.findall(text))
        found(int(match[1]) - left, left)
    for match in FLUTTER.finditer(text):
        found(int(match[1]) + int(match[3] or 0), int(match[2] or 0))
    if not ran and SOMETHING.search(FILES_ONLY.sub("", text)):
        found(1)
    if not ran and not skipped and ALL_SKIPPED.search(text):
        found(0, 1)
    return ran, skipped, known or bool(SENTENCES.search(text))


def _node_and_tap(text, found):
    summary = NODE.findall(text)
    if summary:
        counts = {}
        for word, number in summary:
            counts[word] = counts.get(word, 0) + int(number)
        ran = sum(counts.get(word, 0) for word in ("pass", "fail", "cancelled", "todo"))
        if re.search(r"^1\.\.0$", text, re.M):  # a test file of which no test was selected counts as one that passed
            ran -= len(NODE_FILE.findall(text))
        return found(ran, counts.get("skipped", 0))
    for match in TAP.finditer(text):
        left = bool(re.search(r"#\s*skip", match[1], re.I))
        found(not left, left)
    return None


def nothing_ran(text):
    """Why a pass with this output proves nothing: "no tests ran", "every test was skipped", or "" when tests ran or nobody can tell."""
    ran, skipped, known = tests_in(text)
    return "" if ran or not known else "every test was skipped" if skipped else "no tests ran"


# --- Does a 0 from this command mean anything? --------------------------------------------------------

KNOWN = (r"jest|vitest|mocha|ava|tape|tap|karma|cypress|playwright|pytest|py\.test|unittest|tox|nox|mypy|pyright|basedpyright|flake8|pylint|ruff|tsc|vue-tsc|tsgo|svelte-check|eslint|oxlint"
         r"|biome|stylelint|clippy|rspec|rubocop|phpunit|pest|phpstan|psalm|ctest|bats|shellcheck|golangci-lint|gotestsum|ginkgo|detekt|ktlint|twister|nyc|c8")
CHECK = re.compile(rf"(?<![\w.-])({KNOWN}|tests?|specs?|lint|typecheck|type-check|check|verify|validate|vet|build|compile|e2e)(?![\w-])"
                   r"|[\w./-]*\b(tests?|spec|lint|check|verify)(\.(sh|js|mjs|cjs|ts|py|rb|php|ps1))?(?=\s|$)")
# Steps that prepare or report. Losing their exit code loses no evidence.
PREPARES = re.compile(r"\(?\s*([A-Za-z_]\w*=\S*\s*$|(echo|printf|cd|set|export|unset|mkdir|rm|rmdir|cp|mv|ln|touch|sleep|source|\.|true|:|date|ls|cat|env|pushd|popd|trap|wait|which|command|type"
                      r"|test|\[+|kill|pkill|docker|rimraf|shx|del|exit|return|umask|ulimit|git|mktemp|tee|tail|head|grep|sed|awk|find|sort|jq|curl|tr|cut|xargs|npm (ci|i|install)|yarn install|pnpm (i|install)|pip3? install)(\s|$))")
FAILS = re.compile(r"(exit|return)(\s+([1-9]\d*|\"?\$\w*\??\"?))?$|false$|kill\b.*\$\$")
ENDS_WELL = re.compile(r"((/usr)?/bin/)?(true|echo|printf)\b|exit 0|:(\s|$)")
REPORTER = re.compile(r"(?:npx\s+)?(?:tap-[\w-]+|faucet)\b")  # these exit non-zero when a test failed
WRAPPED = re.compile(r"^(?:\w+=\S+\s+)*(?:env\s+)?(?:bash|sh|zsh|dash)\s+(?:-[a-z]*\s+)*?-[a-z]*c\s+(\"(?:\\.|[^\"\\])*\"|'[^']*')\s*$")
# Commands that succeed, or show something, whatever the state of the work. `test`, `ls FILE`, `grep`, and `command -v` can fail.
SAYS_NOTHING = re.compile(
    r"(?:(?:/usr)?/bin/)?(?:true|echo|printf|sleep|pwd|date|whoami|uname|clear|cat|head|tail|less|more|wc)(?:\s.*)?$|:(?:\s.*)?$|#.*$|ls$|(?:exit|return)(?:\s+0)?$|\w+=\S*$"
    r"|(?:cd|set|export|unset|source|\.|pushd|popd|trap|wait|umask|ulimit|mkdir|touch|tee)(?:\s.*)?$"
    r"|git (?:status|log|show|branch|diff|add|stash)\b(?!.*--(?:exit-code|quiet|check)).*$", re.S)
CONSTANT = re.compile(r"(?:test|\[\[?) (?!!?\s*-\w\s)[^$`]*$")  # `test 1 = 1`, `[ yes ]`
ALWAYS_WELL = re.compile(r"\s*(?:pass|exit\(0?\)|sys\.exit\(0?\)|import sys;? *sys\.exit\(0?\)|process\.exit\(0?\))?;?\s*$")
STARTERS = re.compile(r"^(?:(?:\w+=\S*|env|command(?!\s+-)|exec|sudo|time|nice|nohup|builtin|(?:ba|z|da)?sh -\w*c(?=\s+\w+$))\s+)+(?=\S)")


def split_steps(command):
    """[(step, operator behind it)] at the top level. Quotes, (...), {...}, and $(...) stay whole."""
    steps, current, depth, quote, i = [], "", 0, "", 0
    command = re.sub(r"\\\r?\n", " ", command)
    while i < len(command):
        c, pair = command[i], command[i:i + 2]
        if quote:
            current += c
            if c == "\\" and quote == '"' and i + 1 < len(command):
                current += command[i + 1]
                i += 1
            elif c == quote:
                quote = ""
        elif c == "\\" and i + 1 < len(command):
            current += pair
            i += 1
        elif c in "\"'`":
            quote = c
            current += c
        elif c == "(" or c == "{" and command[i + 1:i + 2] in (" ", "\n") and not current.strip():
            depth += 1
            current += c
        elif c == ")" or c == "}" and depth and re.search(r"[;\s]\s*$", current):
            depth = max(0, depth - 1)
            current += c
        elif depth:
            current += c
        elif pair in ("&&", "||", "|&"):
            steps.append((current.strip(), "|" if pair == "|&" else pair))
            current = ""
            i += 1
        elif c == "&" and (current.endswith((">", "<")) or command[i + 1:i + 2] == ">"):
            current += c  # 2>&1 and &>file
        elif c in ";|&\n":
            steps.append((current.strip(), ";" if c == "\n" else c))
            current = ""
        else:
            current += c
        i += 1
    steps.append((current.strip(), ""))
    return [(step, operator) for n, (step, operator) in enumerate(steps) if step or operator in ("&",)]


def unquoted(step):
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "Q", step)


def group(step):
    """The commands inside ( ... ) or { ...; }, or None."""
    match = re.fullmatch(r"\(([\s\S]*)\)|\{\s([\s\S]*?);?\s*\}", step)
    return (match.group(1) or match.group(2) or "") if match else None


def is_check(step):
    return bool(CHECK.search(unquoted(step))) and not PREPARES.match(step) or bool(group(step) and any(is_check(s) for s, _ in split_steps(group(step))))


def always_fails(step):
    """True when this step cannot turn a failure into a 0. A bare `exit` returns the failure before it."""
    inner = group(step)
    if inner is None:
        return bool(FAILS.match(step))
    return any(FAILS.match(s) for s, _ in split_steps(inner))


def hidden_exit(command):
    """Why a 0 from this command proves nothing, or None."""
    wrapped = WRAPPED.match(command.strip())
    if wrapped:
        return hidden_exit(wrapped.group(1)[1:-1])
    plain = unquoted(command)
    if not re.search(r"[;&|\n!(]|\bif\b", plain) or re.search(r"\bcase\b[\s\S]*\besac\b", plain):
        return None  # one command, or branches that this function does not follow
    strict, pipefail = re.search(r"\bset\s+-\w*e", plain), "pipefail" in plain
    if re.search(r"\b(for|while|until)\b[\s\S]*\bdo\b", plain) and CHECK.search(plain) and not strict and not re.search(r"\|\|\s*(exit|return|break|\{|\(|\w+=)|\bexit\b", plain):
        return "a loop returns only the result of its last round"
    steps = []
    for step, operator in split_steps(command):
        if re.match(r"(else|elif|fi|esac|;;)\b", step):
            steps.append(None)  # another branch: what came before it is not lost
        step = re.sub(r"^(if|elif|then|else|do|fi|done|esac)\b\s*", "", step) if not re.match(r"(if|elif)\s", step) else step
        if step:
            steps.append((step, operator))
    branches, current = [], []
    for item in steps:
        if item is None:
            branches.append(current)
            current = []
        else:
            current.append(item)
    for branch in filter(None, [*branches, current]):
        reason = _hidden_in(branch, strict, pipefail, plain)
        if reason:
            return reason
    return None


def _hidden_in(steps, strict, pipefail, plain):
    """The same for one sequence of steps without branches."""
    bare = lambda step: re.sub(r"^((if|elif)\s+|!\s*)+", "", step)
    any_check = any(is_check(bare(step)) for step, _ in steps)
    # When no step looks like a check, every step that does more than prepare counts.
    matters = lambda step: is_check(bare(step)) or not any_check and not PREPARES.match(bare(step)) and not re.match(r"(for|while|until|select)\s", step)
    first = 0  # where the current pipeline starts
    for n, (step, operator) in enumerate(steps):
        first = first if n and steps[n - 1][1] == "|" else n
        last = next((k for k in range(n, len(steps)) if steps[k][1] != "|"), n)
        following = steps[n + 1][0] if n + 1 < len(steps) else ""
        filtered = steps[first][0].startswith("!") and re.match(r"grep\b", steps[last][0])  # `! tool | grep x` fails when grep finds something
        if operator == "&" and matters(step):
            return "it runs in the background, so nobody sees its exit code"
        if re.match(r"!\s", step) and matters(step) and not filtered:
            return "`!` turns a failure into a 0"
        if re.match(r"(if|elif)\s", step) and is_check(bare(step)) and not re.search(r"\b(exit|return)\s+([1-9]|\$)|\bfalse\b", plain):
            return "its result is only used as a condition"
        inner = group(step)
        if inner is not None and (n == 0 or steps[n - 1][1] != "||"):
            reason = hidden_exit(inner)
            if reason:
                return reason
        if operator == "|" and not pipefail and not filtered and not REPORTER.match(following) and matters(step) and (any_check or last == len(steps) - 1):
            return "a pipe replaces its exit code"
        if operator == "||" and any(matters(s) for s, _ in steps[:n + 1]) and not always_fails(following) and not is_check(following):
            return "always exits 0" if ENDS_WELL.match(following) else f"`|| {mask_command(following)[:30]}` replaces its exit code"
        if operator == ";" and following and not strict and matters(step) and not FAILS.match(following) and not re.match(r"\w+=\$\?", following):
            return "always exits 0" if ENDS_WELL.match(following) else f"the `;` after `{mask_command(' '.join(step.split()))[:40]}` drops its exit code"
    return None


def says_nothing(command):
    """True when every step succeeds, or only shows something, whatever the state of the work."""
    wrapped = WRAPPED.match(command.strip())
    if wrapped:
        return says_nothing(wrapped.group(1)[1:-1])
    for step, _ in split_steps(command):
        bare = STARTERS.sub("", re.sub(r"^!\s*", "", step))
        inner = group(bare)
        if inner is not None:
            if not says_nothing(inner):
                return False
            continue
        code = re.fullmatch(r"\S*(?:python[\d.]*|node|ruby|perl|php)\"? -[cer] *(?:\"((?:\\.|[^\"\\])*)\"|'([^']*)')", bare)
        negated = step.startswith("!") and bare == "false"
        if not (negated or SAYS_NOTHING.match(unquoted(bare)) or CONSTANT.match(bare) or code and ALWAYS_WELL.match(code[1] or code[2] or "")):
            return False
    return True


def worthless(command):
    """Why exit code 0 of this command is no proof that some work is done, or None."""
    if says_nothing(command):
        return "it exits with 0 whatever the state of the work"
    return hidden_exit(command)


# --- What to show -------------------------------------------------------------------------------------

# What went wrong, and then lines that only say that or where something did.
REASON = re.compile(r"\b\w*(?:Error|Exception)\b(?!s?:? 0)|\berror(?:\[|: | (?:CS|TS)\d)|\bpanicked\b|\bassert(?:ion)?\b|^E  |\b(?:[Ee]xpected|[Aa]ctual|[Rr]eceived|got|left|right|want)\b *[:=]|\bfatal\b|\bpanic:")
FAILED = re.compile(r"^\s*(?:not ok|✕|✖|✗|×|✘|- |\+ )|\bFAIL(?:ED|URE)?\b|\b(?:undefined|not found|cannot|unexpected|expected)\b", re.I)
FOOTER = re.compile(
    r"^\s*$|^(?:#|ℹ) (?:tests|suites|pass|fail|cancelled|skipped|todo|duration_ms)\b|^\s*(?:---|\.\.\.|\d+\.\.\d+)$|^\s*(?:duration_ms|type|location|failureType|exitCode|signal|code):|^\s*stack: \|-"
    r"|^\s*error: '(?:test failed|\d+ subtests? failed)'|^\s*(?:# +)?at (?:async )?(?:node:|\S+ \(node:|.*node_modules/)|^\s*[\w.]+ \(node:|^npm (?:ERR!|error)|^\s*(?:# )?Node\.js v|^error: test failed, to rerun"
    r"|^\s*note: run with `RUST_BACKTRACE|^running \d+ tests?$|^test result: ok|^ +(?:Running|Doc-tests|Compiling|Finished) |^test \S+ \.\.\. ok$|^ok \d+ |^(?:FAILED|OK) \(|^FAIL$"
    r"|^\s*(?:Start at|Duration|Time:|Snapshots:)|^Picked up JAVA_TOOL_OPTIONS|^\[(?:INFO|ERROR)\](?: -+| *$| (?:Re-run Maven|For more information about|To see the full|\[Help \d))|^\s*at (?:org\.junit|java\.base|jdk\.)"
    r"|^> (?:Run with|Get more help)|^\* Try:")


def excerpt(text, limit):
    """At most `limit` lines: the first ones that name an error, with the lines around them, and the end.
    Without credentials, colors, and lines that only count."""
    lines = [line.rstrip()[:300] for line in ESCAPES.sub("", text).replace("\r\n", "\n").replace("\r", "\n").rstrip().split("\n")]
    if len(lines) <= limit:
        return mask("\n".join(lines))
    kept = [line for line in lines if not FOOTER.match(line)] or lines
    if len(kept) <= limit:
        return mask("\n".join(kept))
    chosen = set(range(len(kept) - max(1, limit // 3), len(kept)))
    for pattern in (REASON, FAILED):
        for index, line in enumerate(kept):
            if len(chosen) >= limit:
                break
            if pattern.search(line):
                chosen.update([near for near in (index, index - 1, index + 1, index + 2) if 0 <= near < len(kept)][:limit - len(chosen)])
    for index in range(len(kept) - 1, -1, -1):  # few lines name an error: more of the end
        if len(chosen) >= limit:
            break
        chosen.add(index)
    out, before = [], -1
    for index in sorted(chosen):
        if index != before + 1:
            out.append("[...]")
        out.append(kept[index])
        before = index
    return mask("\n".join(out))


VALUE = r"(?![$%<{*]|(?:true|false|null|none)\b)(?:\"[^\"$\n]+\"|'[^'\n]+'|[^\s\"'&|;,]+)"
IN_COMMANDS = (
    re.compile(r"(--?[\w-]{0,40}(?:token|password|passwd|passphrase|secret|api-?key|access-?key|private-?key|credentials?)(?![\w-])[= ]\s*)" + VALUE, re.I),
    re.compile(r"(\b\w{0,60}(?:TOKEN|PASSWORD|PASSWD|PASSPHRASE|SECRET|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|CREDENTIALS?)=)" + VALUE, re.I),
    re.compile(r"(\bAuthorization: *(?:Bearer|Basic|Token) +)(?![$%<{*])[^\s\"']+", re.I),
    re.compile(r"(\bcurl\b[^|;&]{0,300}\s(?:-u|--user) +[\"']?[^\s:\"'$]+:)(?![$%<{*])[^\s\"']+", re.I),
    re.compile(r"(://[^\s:/@\"']{0,200}:)(?![$%<{*])[^\s@/\"']+(?=@)"),
)


def mask_command(command):
    """A command line without the credentials in it, also short ones. References such as $TOKEN stay."""
    for pattern in IN_COMMANDS:
        command = pattern.sub(r"\1***", command)
    return mask(command)
