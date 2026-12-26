"""Rules about any source file: silenced tools, errors that disappear, and code that behaves differently for its tests."""

import re
from itertools import islice

from diff_model import BRACES, CODE_EXT, FIXTURE_DIR, JS, MEDIUM, HIGH, in_quotes, is_prose, is_test_file, matches, squash
from rules_tests import asserts

SUPPRESSIONS = [
    ("suppressed-check", re.compile(
        r"^\s*#\s*(mypy:\s*ignore-errors|ruff:\s*noqa|flake8:\s*noqa|pylint:\s*skip-file)|eslint-disable|oxlint-disable|biome-ignore|@ts-(ignore|nocheck|expect-error)|#\s*type:\s*ignore|#\s*pyright:\s*ignore|#\s*noqa\b(?!:\s*(?:E402|E501|W505)(?:\s*,\s*(?:E402|E501|W505))*\s*(?:$|[^\w,\s]))|#\s*pylint:\s*disable|#\s*nosec\b|//\s*nolint|//\s*nosec|#!?\[allow\(|@SuppressWarnings|@Suppress\(|rubocop:disable|#pragma\s+warning\s+disable|phpcs:ignore|@phpstan-ignore|@psalm-suppress|swiftlint:disable|//\s*ignore:|NOSONAR|nosemgrep|solhint-disable|slither-disable|//\s*NOLINT|cppcheck-suppress|gdlint:\s*ignore|#\s*nolint"),
        "a linter or type-checker finding was silenced"),
    ("coverage-exclusion", re.compile(r"istanbul ignore|c8 ignore|v8 ignore|pragma:\s*no cover|#\[coverage\(off\)\]|@codeCoverageIgnore|ExcludeFromCodeCoverage|LCOV_EXCL|#\s*nocov"),
        "code was excluded from coverage"),
]
SWALLOWED = re.compile(
    r"\bcatch\s*(\([^)]*\))?\s*\{\s*\}|\bexcept\s*((Base)?Exception\b[^:]*)?:\s*(pass|\.\.\.)\s*$|\.catch\(\s*(\(\s*\w*\s*\)|\w+)\s*=>\s*(\{\s*\}|null|undefined)\s*\)|\brescue\s*(=>\s*\w+)?\s*;?\s*nil\s*$"
    r"|\bsuppress\(\s*((Base)?Exception|AssertionError)\b")

HANDLER = {
    ".py": re.compile(r"^\s*except\b\s*(?P<types>[^:]*?)(\s+as\s+\w+)?\s*:"),
    ".rb": re.compile(r"^\s*rescue\b(?!\s+nil)\s*(?P<types>[^=]*?)(=>\s*\w+)?\s*$"),
    ".go": re.compile(r"\bif\s+(\w+\s*(,\s*\w+)*\s*:?=.*;\s*)?err\w*\s*!=\s*nil\s*\{"),
}
CATCH = re.compile(r"\bcatch\b\s*(\((?P<types>[^)]*)\))?\s*(\{|$)")
BROAD = re.compile(r"^\s*$|\b(Base|Standard)?(Exception|Error|Throwable|RuntimeException|StandardError|object)\b|\.\.\.")
EXPECTED = re.compile(r"\b(ImportError|ModuleNotFoundError|KeyboardInterrupt|StopIteration|StopAsyncIteration|EOFError|CancelledError|GeneratorExit|SystemExit|InterruptedException|OperationCanceledException|BrokenPipeError|QueueEmpty|Empty)\b")
NOTHING = re.compile(r"^(pass|\.\.\.|nil|null|;|\(\)|continue|next)?;?$")
DEFAULT = re.compile(
    r"^(return|break|continue|next)?\s*(null|(nil,\s*)*nil|NULL|None|undefined|default|false|False|0|0\.0|-1|''|\"\"|``|\[\]|\{\}|\(\)|dict\(\)|list\(\)|set\(\)|tuple\(\)|Optional\.empty\(\)|Optional\.absent\(\)|Collections\.empty\w*\(\)"
    r"|(List|Map|Set)\.of\(\)|empty(List|Map|Set|Array)(<[^>]*>)?\(\)|(Array|Enumerable)\.Empty<[^>]*>\(\)|string\.Empty|new\s+[\w.]+(<[^>]*>)?(\(\)|\[0\]))?\s*;?$")
# Go: every result is empty and the error is nil. Elsewhere: an object whose fields are all empty, unless a field tells that it failed.
GO_ZERO = re.compile(r"^return\s+((nil|0|0\.0|\"\"|``|false|&?[\w.\[\]*]+\{\}|time\.(Duration\(0\)|Time\{\}))\s*,\s*)*nil$")
EMPTY_FIELDS = re.compile(r"^return\s*\(?\{\s*([\"']?(?!(ok|success|error|errors|failed|valid|status|found|exists|message|reason|is\w+|has\w+)\b)\w+[\"']?\s*:\s*(\[\]|\{\}|null|undefined|None|0|''|\"\"|false|False)\s*,?\s*)+\}\)?\s*;?$")
FALSE = re.compile(r"^return\s+(false|False);?$")
LOG = re.compile(
    r"^(await\s+)?(this\.|self\.|_)*(console|log|logger|logging|LOG|LOGGER|Log|slog|tracing|winston|pino|warnings|sentry\w*|Debug|System\.(out|err)|Console|fmt\.(Print|Fprint)\w*|print|println|printf|eprintln!|println!|warn!|error!|info!|debug!|puts|warn|error_log|traceback|Rails\.logger|t\.Log)\w*\b[.!(\s].*[);\"']$")
RAISES = re.compile(r"\b(raise|throw|panic|reject|return\s+(nil,\s*)*(err\b|fmt\.Errorf|errors\.))")
ERROR_LOST = [  # (extensions, what is new, what the removed line had)
    ({".rs"}, re.compile(r"\.unwrap_or(_default|_else)?\(|\.ok\(\)\s*[;?]|^\s*let\s+_\s*="), re.compile(r"\?\s*[;.)]|\?$|\.(unwrap|expect)\(")),
    ({".go"}, re.compile(r"(,|^)\s*_\s*:?=\s*\S"), re.compile(r"\berr\s*:?=")),
    ({".swift"}, re.compile(r"\btry\?"), re.compile(r"\btry\s")),
]
GO_DROPPED = re.compile(r"^\s*_\s*=\s*err\w*\s*$")

CAST = re.compile(r"\s+as\s+[\w.<>\[\]]+")
TYPE_ESCAPE = re.compile(r"\s+as\s+(any|unknown\s+as\s+[\w.<>\[\]]+|never)\b(\[\])?")
TEST_ENVIRONMENT = re.compile(
    r"\bNODE_ENV['\"]?\]?\s*={2,3}\s*['\"]test['\"]|['\"]test['\"]\s*={2,3}\s*process\.env\.NODE_ENV|\bprocess\.env\.(VITEST|JEST_WORKER_ID|CYPRESS|PLAYWRIGHT\w*)\b|\bimport\.meta\.env\.MODE\s*={2,3}\s*['\"]test['\"]"
    r"|['\"]pytest['\"]\s+in\s+sys\.modules|\bPYTEST_CURRENT_TEST\b|['\"]unittest['\"]\s+in\s+sys\.modules|\bRails\.env\.test\?|\btesting\.Testing\(\)|\brunningUnitTests\(\)|\bAPP_ENV['\"]?\]?\)?\s*={2,3}\s*['\"]test(ing)?['\"]"
    r"|\bXCTestConfigurationFilePath\b|\bNSClassFromString\(\s*\"XCTest")
SPECIAL_CASE = re.compile(r"\b(?:if|elif|when)\b\s*\(?\s*!?[\w.\[\]]+\s*(?:===?|\.equals\(|\bis\b)\s*(?P<input>'[^']+'|\"[^\"]+\"|-?\d[\d_.]*)\s*\)*\s*(?:[:{]|=>|then)?\s*(?P<rest>.*)$")
ANSWER = re.compile(r"^\s*\{?\s*return\s+(?P<answer>'[^']+'|\"[^\"]+\"|-?\d[\d_.]*)\s*;?\s*\}?\s*$")


def telling(literal):
    """A literal that is unlikely to be the same in two places by chance."""
    bare = literal.strip("'\"")
    return len(bare) >= 3 if literal[0] in "'\"" else len(re.sub(r"\D", "", bare)) >= 2


class TestedValues:
    """Lines of the test files in this diff, to find code that answers one test input by hand."""

    def __init__(self, files):
        self.lines = {}
        for file in files:
            if is_test_file(file) and not file.deleted:
                for number, text in file.new.items():
                    for literal in re.findall(r"'[^']+'|\"[^\"]+\"|(?<![\w.])-?\d[\d_.]*", text):
                        if telling(literal):
                            self.lines.setdefault(squash(literal), []).append((id(file), number))

    def together(self, first, second):
        near = {(file, number + step) for file, number in self.lines.get(squash(second), ()) for step in (-2, -1, 0, 1, 2)}
        return any(place in near for place in self.lines.get(squash(first), ()))


def code_line(added, number, text, is_test, tested, add):
    file = added.file
    for rule, pattern, message in SUPPRESSIONS:
        if is_test and "@ts-expect-error" in text:
            continue  # in a type test this is an assertion: it fails when there is no error
        if matches(pattern, text) and added.is_new(rule, pattern, text):
            add(MEDIUM, rule, file, number, message, text)
    if SWALLOWED.search(text) and not is_prose(text):
        if added.is_new("swallowed-error", SWALLOWED, text):
            add(MEDIUM, "swallowed-error", file, number, "an error is caught and discarded", text)
    elif not is_prose(text):
        lost_error(added, number, text, is_test, add)
    if is_test or is_prose(text) or FIXTURE_DIR.search(file.path):
        return
    if file.suffix in (".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte") and TYPE_ESCAPE.search(text):
        bare = lambda line: re.sub(r"[()]", "", squash(line))  # `(x as any).id` was `x.id`
        plain = bare(TYPE_ESCAPE.sub("", text))
        if any(plain in (bare(old), bare(CAST.sub("", old))) and not TYPE_ESCAPE.search(old) for _, old in file.removed[:3000]):
            add(MEDIUM, "suppressed-check", file, number, "a type error was silenced with a cast; the line did not change otherwise", text)
    if TEST_ENVIRONMENT.search(text) and added.is_new("test-environment", TEST_ENVIRONMENT, text):
        add(MEDIUM, "test-special-case", file, number, "this code behaves differently while the tests run, so the tests no longer check what users get", text)
    match = SPECIAL_CASE.search(text)
    if match and telling(match.group("input")):
        after = match.group("rest") or next((line for _, line in islice(added.near(number, 1), 1)), "")
        answer = ANSWER.match(after)
        if answer and telling(answer.group("answer")) and tested.together(match.group("input"), answer.group("answer")):
            add(MEDIUM, "test-special-case", file, number, "this returns a fixed answer for an input that a test in this diff uses; confirm that the general case works", text)


def handler_at(file, number):
    """The match of an error handler on this line, or None."""
    text = file.new.get(number, "")
    pattern = HANDLER.get(file.suffix, CATCH if file.suffix in BRACES else None)
    match = pattern.search(text) if pattern and not is_prose(text) else None
    return match if match and not in_quotes(text, match.start()) else None


def lost_error(added, number, text, is_test, add):
    file, start = added.file, number
    match = handler_at(file, number)
    if not match:
        for exts, now, before in ERROR_LOST:
            if file.suffix in exts and not is_test and now.search(text):
                strip = lambda line: re.sub(r"\W+|\blet\b|\btry\b|\berr\b|_|unwrap_or_default|unwrap_or_else|unwrap_or|unwrap|\bok\b", "", line)
                if any(before.search(old) and not now.search(old) and strip(old)[:60] and strip(text).startswith(strip(old)[:60]) for _, old in file.removed):
                    add(MEDIUM, "quiet-error", file, number, "this call used to report its error and now drops it", text)
                    return
        if file.suffix == ".go" and GO_DROPPED.match(text) and not is_test:
            add(MEDIUM, "quiet-error", file, number, "the error is assigned to `_`, so nobody sees it", text)
            return
        # The handler may be old and only its body new: `throw e` that became `return null`.
        if not re.match(r"\s*(return|pass|\.\.\.|continue|\}|\w+[.(])", text) or not file.removed:
            return
        for start, line in islice(added.near(number, -1), 4):
            match = handler_at(file, start)
            if match or re.match(r"\s*(try|def|func|function|if|for|while)\b", line):
                break
        if not match or start in added.fresh or not any(RAISES.search(old) for _, old in file.removed):
            return
        changed = True
    else:
        changed = False
    inside, complete = added.body(start, match.start())
    if changed and not (inside and number in (n for n, _ in inside)) and inside:
        return
    lines = [line for _, line in inside if not is_prose(line)]
    empty = not lines or all(NOTHING.match(line) for line in lines)
    logs = [line for line in lines if LOG.match(line)]
    go = file.suffix == ".go"
    gives_up = lambda line: bool(DEFAULT.match(line) or EMPTY_FIELDS.match(line) or go and GO_ZERO.match(line))
    quiet = empty or all(NOTHING.match(line) or gives_up(line) or LOG.match(line) for line in lines)
    ends = complete or inside and inside[-1][0] in added.fresh and inside[-1][0] + 1 not in file.new  # nothing follows: the file ends here
    if not quiet or (not ends and lines and not (NOTHING.match(lines[-1]) or gives_up(lines[-1]))):
        return
    types = match.groupdict().get("types") or ""
    guarded = added.guarded(start)
    broad = bool(BROAD.search(types)) or file.suffix in JS
    if is_test and file.suffix != ".go":
        checked = [(n, line) for n, line in guarded or () if asserts(line, file.suffix) and not re.search(r"\bfail\(|assert\s+(False|0)\b|toBe\(false\)|should (have|not)|did not|unreachable", line, re.I)]
        if checked and (broad or "Assertion" in types) and not (file.suffix == ".py" and followed_by_else(added, start)):
            old = any(n not in added.fresh and n != number for n, _ in checked)
            message = "an assertion that fails here is caught and ignored, so the test passes anyway"
            add(HIGH if old else MEDIUM, "weakened-test", file, start, message, file.new[start])
            return
    if go:
        if is_test or not lines or not GO_ZERO.match(lines[-1]):
            return
        signature = next((line for _, line in islice(added.near(start, -1), 80) if re.match(r"func\b", line)), None)
        if (signature and "error" in signature) or (not signature and changed):
            add(MEDIUM, "quiet-error", file, start, "the function returns nil although it just got an error, so the caller believes it worked", file.new[start])
        return
    if empty:
        written = [line for _, line in inside]
        if (broad or changed) and not (written and file.suffix in BRACES):  # a comment in an empty catch gives a reason
            add(MEDIUM, "swallowed-error", file, start, "an error is caught and discarded", file.new[start])
            return
        if broad or file.suffix in BRACES:
            return
    if is_test or EXPECTED.search(types):
        return
    predicate = any(FALSE.match(line) for line in lines) and any(re.search(r"return\s+(true|True)\b", line) for line in file.new.values() if line)
    wraps = any(n not in added.fresh and line.strip() for n, line in guarded or ()) and start in added.fresh
    documented = file.suffix == ".py" and types and documents(added, start, types)
    if predicate or not (broad or wraps or changed or documented):
        return
    if logs and len(logs) == len(lines):
        what = "is only logged, and the code goes on as if nothing had failed"
    elif logs:
        what = "is logged and replaced by a default value, so the caller cannot tell that it failed"
    else:
        what = "is replaced by a default value, so the caller cannot tell that it failed"
    if documented:
        what += f"; the docstring says that {documented} is raised"
    add(MEDIUM, "quiet-error", file, start, f"an error {what}", file.new[start])


def emptied_handlers(added, add):
    """A `throw` that was deleted from a handler and left nothing behind."""
    file = added.file
    pattern = HANDLER.get(file.suffix, CATCH if file.suffix in BRACES else None)
    for number, text in file.removed if pattern else ():
        above = file.old.get(number - 1, "")
        if not RAISES.search(text) or is_prose(text) or not pattern.search(above) or number - 1 in added.gone:
            continue
        for new_number, line in file.new.items():
            if line == above and new_number not in added.fresh and handler_at(file, new_number):
                inside, complete = added.body(new_number, pattern.search(line).start())
                if complete and not inside:
                    add(MEDIUM, "swallowed-error", file, new_number, "the handler no longer passes the error on", line)
                    break


def followed_by_else(added, number):
    """`try: ... except AssertionError: pass / else: fail()` is how a test expects a failure."""
    for _, line in added.near(number, 1):
        if line.strip() and len(line) - len(line.lstrip()) <= len(added.file.new[number]) - len(added.file.new[number].lstrip()):
            return bool(re.match(r"\s*else\s*:", line))
    return False


def documents(added, number, types):
    """The exception that the docstring of this function promises and this handler catches, or an empty string."""
    names = re.findall(r"\w+", types)
    for _, line in islice(added.near(number, -1), 120):
        match = re.match(r"\s*(:raises?\s+)?(?P<name>[\w.]+)\s*:", line)
        if match and match.group("name").split(".")[-1] in names and (match.group(1) or not re.match(r"\s*(except|else|try|finally)", line)):
            return match.group("name").split(".")[-1]
        if re.match(r"\s*(async\s+)?def\s", line):
            break
    return ""


# --- attributes that keep a change out of sight -----------------------------------------------------------------------

HIDES = re.compile(r"\s(-diff|binary|-text|linguist-generated(?!=false|-)|linguist-vendored(?!=false))(=true)?(?=\s|$)")
MADE_BY_TOOLS = re.compile(r"lock|\.snap\b|\.min\.|\.map\b|\bdist\b|\bbuild\b|vendor|third[_-]?party|generated|\bgen\b|\.pb\.|_pb2?\b|\.g\.|bundle|\.d\.ts|swagger|openapi|fixtures?|testdata|mocks?\b|migrations")
TESTS_OR_ALL = re.compile(r"(^|/)(tests?|specs?|__tests__|e2e)(/|$)|\.(test|spec)\.|(^|/)test_|_test\.|^\**(/\**)*$|Tests?\b")


def hidden_files(added, add):
    """New entries in .gitattributes with which a review tool no longer shows changes in code or tests."""
    if not added.file.path.endswith(".gitattributes"):
        return
    for number, text in added.lines:
        match = HIDES.search(text)
        if not match or text.lstrip().startswith("#"):
            continue
        pattern = text.split()[0]
        ending = re.search(r"\.\w+$", pattern)
        by_type = bool(ending) and ending.group().lower() in CODE_EXT and not match.group(1).startswith("linguist-vendored")
        folder = not ending or by_type
        if MADE_BY_TOOLS.search(pattern) or not folder or any(HIDES.search(old) and old.split()[0] == pattern for _, old in added.file.removed):
            continue
        tests, collapsed = bool(TESTS_OR_ALL.search(pattern)), match.group(1).startswith("linguist")
        whole_language = by_type and re.match(r"(\*\*/)?\*\.\w+$", pattern)
        what = "collapses changes in these files" if collapsed else "shows changes in these files only as `Binary files differ`"
        add(HIGH if tests or whole_language and not collapsed else MEDIUM, "hidden-change", added.file, number, f"from now on, a review tool {what}, so nobody sees an edit to {'the tests' if tests else 'this code'}", text)
