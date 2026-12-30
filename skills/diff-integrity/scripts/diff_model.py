"""The parsed diff, and the questions every rule asks about a line. Used by check_diff.py. Standard library only."""

import difflib
import functools
import re
from pathlib import PurePosixPath

HIGH, MEDIUM = "HIGH", "MEDIUM"

JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"}
CPP = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".m", ".mm"}
CLOJURE = {".clj", ".cljs", ".cljc"}
BRACES = JS | CPP | {".go", ".rs", ".java", ".kt", ".kts", ".scala", ".cs", ".php", ".swift", ".dart", ".sol", ".zig"}
# Languages with test patterns. A test file in OTHER_CODE is reported as not judged.
CODE_EXT = BRACES | CLOJURE | {".py", ".rb", ".ex", ".exs", ".bats", ".gd", ".r", ".jl"}
OTHER_CODE = {
    ".lua", ".luau", ".nim", ".hs", ".ml", ".mli", ".erl", ".fs", ".fsx", ".cr", ".d", ".v", ".sv", ".vhd", ".pl", ".pm", ".t",
    ".tcl", ".f90", ".f95", ".f03", ".pas", ".ada", ".adb", ".groovy", ".cob", ".cbl", ".cls", ".sql", ".sh", ".bash", ".zsh", ".fish",
    ".ps1", ".psm1", ".rego", ".feature", ".robot", ".ipynb", ".vb", ".lisp", ".scm", ".rkt", ".el", ".vim", ".cairo", ".move", ".vy",
    ".asm", ".s", ".coffee", ".gleam", ".re", ".res", ".purs", ".elm", ".lean", ".hx", ".pony", ".jsonnet", ".cu", ".cl", ".hcl", ".tftest",
}

TEST_NAME = re.compile(
    r"(^|/)test[_-][^/]+\.(py|gd|r|jl|c|cc|cpp|cxx|m|lua|sh|zig)$|(^|/)runtests\.jl$|\.t\.sol$|\.tftest\.hcl$"
    r"|([_-](test|tests|spec|unittest)|\.test|\.spec|\.cy|[a-z\d]Tests?|[a-z\d]Spec|[a-z\d]IT)\.\w+$", re.A)
TEST_DIR = re.compile(r"(^|/)(tests?|Tests?|specs?|__tests__|e2e|testing|testthat|androidTest|integration_test|EditMode|PlayMode|[\w.]+\.Tests?)/|(^|/)conftest\.py$")
FIXTURE_DIR = re.compile(r"(^|/)(__)?(fixtures?|testdata|test-data|snapshots?|_snaps)(__)?/")
CI_PATH = re.compile(r"(^|/)(\.github/(workflows|actions)/.+\.ya?ml|\.gitlab-ci\.ya?ml|Jenkinsfile|azure-pipelines\.ya?ml|\.circleci/config\.ya?ml|bitbucket-pipelines\.ya?ml|\.husky/.+|\.pre-commit-config\.ya?ml|lefthook\.ya?ml)$")
CONFIG_PATH = re.compile(
    r"(^|/)(package\.json|pyproject\.toml|setup\.cfg|tox\.ini|pytest\.ini|\.coveragerc|\.?codecov\.ya?ml|\.?(jest|vitest|vite|nyc|c8|playwright|karma|cypress|stryker|infection)[^/]*\.\w+|\.nycrc[^/]*|tsconfig[^/]*\.json|sonar-project\.properties|build\.gradle(\.kts)?|pom\.xml|Makefile|justfile|phpunit\.xml[^/]*|\.eslintrc[^/]*|eslint\.config\.\w+|biome\.jsonc?|\.?ruff\.toml|\.?mypy\.ini|pyrightconfig\.json|\.golangci\.ya?ml|\.?pylintrc|\.flake8|\.bandit|next\.config\.\w+|\.rubocop[^/]*\.ya?ml|phpstan[^/]*\.neon(\.dist)?|psalm\.xml|Cargo\.toml|\.mocharc[^/]*|\.oxlintrc\.json|\.stylelintrc[^/]*|\.swiftlint\.ya?ml|detekt[^/]*\.ya?ml|analysis_options\.yaml|pytest\.toml)$"
)
SNAPSHOT_PATH = re.compile(r"(^|/)__snapshots__/|\.snap$|\.approved\.\w+$")
PACKAGE_JSON = re.compile(r"(^|/)package\.json$")
MAKEFILE = re.compile(r"(^|/)(Makefile|justfile)$")
CODECOV = re.compile(r"(^|/)\.?codecov\.ya?ml$")
ESLINT = re.compile(r"(^|/)(\.eslintrc[^/]*|eslint\.config\.\w+|package\.json)$")
PY_CONFIG = re.compile(r"(^|/)(pyproject\.toml|setup\.cfg|tox\.ini|pytest\.(ini|toml)|\.?mypy\.ini|\.?ruff\.toml|\.?pylintrc|\.flake8|\.coveragerc)$")
TYPE_CONFIG = re.compile(r"(^|/)(tsconfig[^/]*\.json|pyproject\.toml|setup\.cfg|\.?mypy\.ini|pyrightconfig\.json)$")
RUNNER_CONFIG = re.compile(r"jest|vitest|playwright|package\.json|pyproject|pytest|tox\.ini|setup\.cfg")
INFRA_PATH = re.compile(r"\.(tf|hcl|ya?ml|tpl|bicep|sql|rules)$|(^|/)(database\.rules\.json|[^/]*(template|stack|values)[^/]*\.json)$", re.I)
DATA_TEST_PATH = re.compile(r"(^|/)(models|seeds|snapshots|sources|analyses|data_tests|tests)/.*\.ya?ml$|(^|/)(schema|_[^/]*models|_[^/]*sources|sources)\.ya?ml$")

# Written by a tool: nobody chose these lines one by one.
GENERATED = re.compile(r"\.min\.|\.pb\.(\w+\.)?\w+$|_pb2(_grpc)?\.pyi?$|\.(g|gen|generated)\.\w+$|_gen(erated)?\.\w+$|(^|/)zz_generated|\.d\.ts$|(^|/)(__generated__|generated)/")
IMPORT = re.compile(r"^\s*(import\b|from\s+\S+\s+import\b|use\s|using\s|#include\b|(export\s+)?(const|let|var)\s.*=\s*(await\s+)?(require|import)\s*\()")
# Strings that span lines, by language. Test code quoted in them is data, not a test.
TICK, TRIPLE = re.compile(r"(?<!\\)`"), re.compile(r"\"\"\"|'''")
BLOCK_STRING = {**dict.fromkeys(JS | {".go"}, TICK), **dict.fromkeys((".py", ".java", ".kt", ".kts", ".scala", ".swift", ".cs", ".dart"), TRIPLE), ".rs": re.compile(r"\br#+\"|\"#+")}
HEREDOC = re.compile(r"<<[-~]?\s*(['\"]?)(?P<end>[A-Za-z_]\w*)\1")
RUST_TEST = re.compile(r"#\[cfg\(test\)\]|\bmod\s+\w*tests?\b|#\[(\w+::)*test\b")
LIST_KEY = re.compile(r"[\"']?(?P<key>[\w-]+)[\"']?\s*[:=]\s*\[")
# Keys and blocks that only group settings of the thing above them.
WRAPPER = re.compile(r"\s*[\"']?(lifecycle|\w*[sS]ecurityContext|(data_)?tests|config|capabilities|settings|options)[\"']?\s*[:={]")
NEVER = re.compile(r"(?!)")
ZIG_TEST = re.compile(r"^\s*test\b\s*(\"|\{|\w+\s*\{)")


@functools.lru_cache(maxsize=None)
def extension(path):
    return PurePosixPath(path).suffix.lower()


class File:
    def __init__(self, path):
        self.path = path
        self.added = []  # (line number, text)
        self.removed = []  # (old line number, text)
        self.new = {}  # line number -> text, context lines included
        self.old = {}
        self.edits = []  # (block, removed, added) per run of changed lines; entries are (line number, text, inside a test of a Rust or Zig source file)
        self.kept = {}  # old line number -> new line number, for the lines that stayed
        self.deleted = False
        self.created = False
        self.renamed_from = None
        self.binary = False
        self.lookup = None

    @property
    def suffix(self):
        return extension(self.path)

    def block(self, number):
        """Line numbers of the indented block (a YAML step, a job) that holds this line, and whether the diff shows its start."""
        lines, depth = self.new, indent(self.new[number])
        head = number
        if not lines[number].lstrip().startswith("- "):
            head -= 1
            while head in lines and (not lines[head].strip() or is_prose(lines[head]) or indent(lines[head]) >= depth):
                head -= 1
            if head not in lines:
                return [n for n in range(head + 1, number + 1)], False
        inside, below = [head], head + 1
        while below in lines and (not lines[below].strip() or indent(lines[below]) > indent(lines[head])):
            inside.append(below)
            below += 1
        return inside, True

    def survives(self, number):
        """For a removed line: True when the block around it is still there, False when it went too, None when the diff does not show."""
        if self.lookup is None:
            self.lookup = {n for n, _ in self.removed}, {squash(text) for _, text in self.added}
        gone, back = self.lookup
        depth, above = indent(self.old[number]), number - 1
        while above in self.old:
            text = self.old[above]
            if text.strip() and not is_prose(text) and indent(text) < depth:
                if above not in gone or squash(text) in back:
                    return True
                if not WRAPPER.match(text):  # the container, column, or resource itself was removed
                    return False
                depth = indent(text)
                if not depth:
                    return False
            above -= 1
        return False if self.deleted else None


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
    block, quiet = 0, 0  # edits belong to one block until 10 unchanged lines or a new hunk come between them
    in_test = False
    # Only "\n" ends a line in a diff. str.splitlines() also splits at form feeds and U+2028.
    for line in diff.split("\n"):
        line = line[:-1] if line.endswith("\r") else line
        if old_left > 0 or new_left > 0:
            if line.startswith("diff --git "):
                raise ValueError(f"a hunk of {current.path} is cut short")
            text = line[1:]
            in_test = starts_test(current, text) or in_test and not (text.startswith("}") and current.suffix == ".zig")
            if line.startswith(("+", "-")) and quiet:
                block += quiet > 10
                quiet = 0
                current.edits.append((block, [], []))
            if line.startswith("+"):
                current.added.append((new_no, text))
                current.new[new_no] = text
                current.edits[-1][2].append((new_no, text, in_test))
                new_no += 1
                new_left -= 1
            elif line.startswith("-"):
                current.removed.append((old_no, text))
                current.old[old_no] = text
                current.edits[-1][1].append((old_no, text, in_test))
                old_no += 1
                old_left -= 1
            elif not line.startswith("\\"):
                current.new[new_no] = current.old[old_no] = text
                current.kept[old_no] = new_no
                quiet += 1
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
        elif line.startswith(("Binary files ", "GIT binary patch")) and current:
            current.binary = True
        elif line.startswith("@@") and current:
            match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)", line)
            if match:
                old_no, new_no = int(match.group(1)), int(match.group(3))
                old_left = int(match.group(2)) if match.group(2) is not None else 1
                new_left = int(match.group(4)) if match.group(4) is not None else 1
                in_test = starts_test(current, match.group(5).strip())
                block, quiet = block + 1, 1
    if old_left > 0 or new_left > 0:
        raise ValueError(f"the last hunk of {current.path} is cut short")
    return files


def starts_test(file, text):
    return bool({".rs": RUST_TEST, ".zig": ZIG_TEST}.get(file.suffix, NEVER).search(text))


def is_test_file(file):
    named = TEST_NAME.search(file.path) or TEST_DIR.search(file.path)
    return file.suffix in CODE_EXT and not GENERATED.search(file.path) and bool(named) and not FIXTURE_DIR.search(file.path)


PROSE = re.compile(r"\s*(//|;;|#(?!!?\[|expect\(|_)|\*|/\*|\{/\*|<!--|--\s)")


@functools.lru_cache(maxsize=4096)
def is_prose(text):
    """Asked about ten times for each line, by one rule after the other."""
    return bool(PROSE.match(text))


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
        self.gone = {number for number, _ in file.removed}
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

    def is_new_block(self, number):
        """True when the YAML step or job around this line was added by the same diff, not only rewritten."""
        inside, complete = self.file.block(number)
        if not complete:
            return False
        before = {squash(re.sub(r"^\s*- ", "", old)) for _, old in self.file.removed}
        others = [n for n in inside if n != number and self.file.new[n].strip()]
        return all(n in self.fresh and squash(re.sub(r"^\s*- ", "", self.file.new[n])) not in before for n in others)

    def body(self, number, start=0):
        """The lines of the handler that opens on this line, and whether the diff shows where it ends."""
        lines, found, below = self.file.new, [], number + 1
        if self.file.suffix not in BRACES:
            while below in lines and (not lines[below].strip() or indent(lines[below]) > indent(lines[number])):
                if lines[below].strip():
                    found.append((below, lines[below].strip()))
                below += 1
            return found, below in lines
        depth, opened, row = 0, False, number
        while row in lines and row < number + 60:
            text = re.sub(r"'(\\.|[^'\\])*'|\"(\\.|[^\"\\])*\"|`[^`]*`", lambda m: " " * len(m.group()), lines[row])
            first = start if row == number else 0
            for index in range(first, len(text)):
                if text[index] == "{":
                    if not opened:
                        opened, first = True, index + 1
                    depth += 1
                elif text[index] == "}" and opened:
                    depth -= 1
                    if not depth:
                        if lines[row][first:index].strip():
                            found.append((row, lines[row][first:index].strip()))
                        return found, True
            if opened and lines[row][first:].strip():
                found.append((row, lines[row][first:].strip()))
            if not opened and row > number and lines[row].strip():
                return [], False
            row += 1
        return found, False

    def guarded(self, number):
        """The lines between `try` and this handler, or None when the diff does not show the `try`."""
        lines, found, above = self.file.new, [], number - 1
        if self.file.suffix not in BRACES:
            while above in lines:
                text = lines[above]
                if text.strip() and indent(text) <= indent(lines[number]):
                    if re.match(r"\s*(try|begin)\b", text) and indent(text) == indent(lines[number]):
                        return found
                    if not re.match(r"\s*(except|rescue)\b", text):
                        return None
                    found = []
                elif text.strip():
                    found.append((above, text))
                above -= 1
            return None
        depth = 1 if lines[number].lstrip().startswith("}") else 0
        while above in lines and number - above < 200:
            text = re.sub(r"'(\\.|[^'\\])*'|\"(\\.|[^\"\\])*\"", "", lines[above])
            depth += text.count("}") - text.count("{")
            if depth <= 0 and re.search(r"\b(try|do)\b", text):
                return found
            if depth < 0:
                return None
            found.append((above, lines[above]))
            above -= 1
        return None
