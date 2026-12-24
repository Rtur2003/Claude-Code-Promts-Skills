"""Where the diff comes from: the working tree, a branch, a commit, or a saved patch. Used by check_diff.py and replay.py.
Standard library only."""

import difflib
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

from diff_model import CI_PATH, CODE_EXT, CONFIG_PATH, DATA_TEST_PATH, INFRA_PATH, OTHER_CODE, TEST_DIR, TEST_NAME, is_prose
from rules_ci import NOT_A_COMMAND, kinds_of
from rules_config import IGNORE_FILE

MOST_WHOLE, MOST_TESTS = 200, 600  # files that are read with more context than usual


class Source:
    """A diff and what the rules may ask about its surroundings."""

    def __init__(self, diff, label, elsewhere=lambda kind, path: None, messages=(), callers=lambda path: None):
        self.diff, self.label, self.elsewhere, self.messages, self.callers = diff, label, elsewhere, messages, callers


def git(*args, stdin=None):
    result = subprocess.run(["git", *args], capture_output=True, **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return result.stdout.decode("utf-8", "replace")


def commit(ref):
    """The commit that a ref names, or an empty string."""
    try:
        return git("rev-parse", "--verify", "--quiet", ref + "^{commit}").strip()
    except RuntimeError:
        return ""


def decode(data):
    """Text in the encoding that its first bytes show. PowerShell writes a redirected diff as UTF-16."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    head = data[:400]
    if head.count(b"\0") > len(head) // 3:
        return data.decode("utf-16-le" if head[1::2].count(0) > head[::2].count(0) else "utf-16-be", "replace")
    return data.decode("utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8", "replace")


def default_branch():
    """The branch that this work will be merged into: the remote's default branch, else main or master."""
    try:
        remotes = sorted(git("remote").split(), key=lambda name: name != "origin")
    except RuntimeError:
        remotes = []
    for remote in remotes[:3]:
        try:
            return git("symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD").strip()
        except RuntimeError:
            for name in (f"{remote}/main", f"{remote}/master"):
                if commit("refs/remotes/" + name):
                    return name
    return next((name for name in ("main", "master") if commit("refs/heads/" + name)), None)


def is_text_path(path):
    """A file that has to be readable: a change that git calls binary here was hidden, or is in another encoding."""
    return PurePosixPath(path).suffix.lower() in CODE_EXT | OTHER_CODE or any(p.search(path) for p in (CI_PATH, CONFIG_PATH, INFRA_PATH, IGNORE_FILE))


def collect(top, start, end=None):
    """The diff from `start` to `end`, or to the working tree with its new files. CI, configuration, and
    infrastructure files come whole, because their meaning depends on lines far above. Test files come with
    enough context to see which test a line belongs to."""
    options = ["--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/", "--find-renames"]
    where = [start] + ([end] if end else [])
    names = git("-C", top, "diff", "--name-status", "-z", *options[1:3], "--find-renames", *where).split("\0")
    whole, tests, index = [], [], 0
    while index + 1 < len(names):
        status, path = names[index], names[index + 1]
        index += 3 if status[:1] in "RC" else 2
        if status[:1] != "M":
            continue
        if any(p.search(path) for p in (CI_PATH, CONFIG_PATH, INFRA_PATH, DATA_TEST_PATH)) and not re.search(r"\.sql$|lock\.ya?ml$", path):
            whole.append(path)
        elif PurePosixPath(path).suffix.lower() in CODE_EXT and (TEST_NAME.search(path) or TEST_DIR.search(path) or path.endswith((".rs", ".zig"))):
            tests.append(path)
    whole, tests = whole[:MOST_WHOLE], tests[:MOST_TESTS]
    run = lambda *extra: git("-C", top, "-c", "core.quotepath=off", "diff", *options, *extra)
    diff = run("--unified=5", *where, "--", ".", *(f":(exclude,literal,top){path}" for path in whole + tests))
    for paths, context in ((tests, 150), (whole, 5000)):
        if paths:
            diff += run(f"--unified={context}", *where, "--", *(f":(literal,top){path}" for path in paths))
    diff += hidden(top, diff, where, run)
    return diff if end else (diff.removesuffix("\n") + untracked(top)).removeprefix("\n")


def hidden(top, diff, where, run):
    """The diff of source files that git calls binary, because of an attribute or because they are UTF-16."""
    paths = [name for line in re.findall(r"^Binary files (.*) differ$", diff, re.M) for name in [re.sub(r"^\"?b/|\"$", "", line.rsplit(" and ", 1)[-1])] if is_text_path(name)]
    found = ""
    for path in paths[:50]:
        def content(ref):
            try:
                if ref:
                    done = subprocess.run(["git", "-C", top, "show", f"{ref}:{path}"], capture_output=True, stdin=subprocess.DEVNULL)
                    return done.stdout if done.returncode == 0 else b""
                return Path(top, path).read_bytes()
            except OSError:
                return b""
        old, new = content(where[0]), content(where[1] if len(where) > 1 else None)
        if b"\0" in old[:4000] + new[:4000] and not is_utf16(new or old):
            continue
        lines = [decode(data).replace("\r\n", "\n").split("\n") for data in (old, new)]
        body = list(difflib.unified_diff(*lines, f"a/{path}", f"b/{path}", lineterm="", n=5)) if max(map(len, lines)) < 20000 else []
        if body:
            found += "\n".join([f"diff --git a/{path} b/{path}", *body]) + "\n"
    return found


def is_utf16(data):
    return data.startswith((b"\xff\xfe", b"\xfe\xff")) or data[:400].count(b"\0") > len(data[:400]) // 3


def untracked(top):
    """New files are part of the work too, and `git diff` does not show them."""
    diff = ""
    for path in git("-C", top, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if not path or not is_text_path(path) and not path.endswith(".gitattributes"):
            continue
        try:
            if not os.path.isfile(os.path.join(top, path)):
                continue
            lines = decode(Path(top, path).read_bytes()).removesuffix("\n").split("\n")
        except OSError:
            continue
        diff += f"\ndiff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + line for line in lines)
    return diff + "\n" if diff else "\n"


def ci_files(top, end=None):
    """{path: text} of the CI files as they are after the change, read once and only when a rule asks."""
    cache = {}

    def files():
        if not cache:
            listed = git("-C", top, "ls-tree", "-r", "-z", "--name-only", end) if end else git("-C", top, "ls-files", "-z", "-co", "--exclude-standard")
            cache[""] = ""
            for name in [name for name in listed.split("\0") if CI_PATH.search(name)][:MOST_WHOLE]:
                try:
                    cache[name] = git("-C", top, "show", f"{end}:{name}") if end else Path(top, name).read_text(encoding="utf-8", errors="replace")
                except (OSError, RuntimeError):
                    cache[name] = ""
        return cache

    def runs(kind, path):
        """Another CI file that still runs this kind of check."""
        return next((name for name, text in files().items() if name != path and any(kind in kinds_of(line) for line in text.split("\n") if not is_prose(line) and not NOT_A_COMMAND.search(line))), None)

    def calls(path):
        """A CI file that uses this reusable workflow."""
        name = PurePosixPath(path).name
        return next((other for other, text in files().items() if other != path and re.search(rf"\buses:\s*[\"']?\./\S*{re.escape(name)}\b", text)), None)
    return runs, calls


def messages_between(start, end="HEAD"):
    try:
        return [text for text in git("log", "--format=%B%x00", "-n", "200", f"{start}..{end}").split("\0") if text.strip()]
    except RuntimeError:
        return []


def read_source(args):
    """The Source for the options of check_diff.py. Raises ValueError when there is nothing to compare."""
    given = []
    if args.message:
        given = [decode(sys.stdin.buffer.read() if args.message == "-" else Path(args.message).read_bytes())]
    if args.patch:
        diff = decode(sys.stdin.buffer.read() if args.patch == "-" else Path(args.patch).read_bytes())
        if not diff.strip():
            raise ValueError("the patch is empty, so nothing was checked")
        return Source(diff, "a saved diff; settings outside its context lines are not visible", messages=given)
    top = git("rev-parse", "--show-toplevel").strip()
    if not commit("HEAD"):
        raise ValueError("this repository has no commit yet, so there is nothing to compare with")

    def since(ref):
        try:
            return git("merge-base", ref, "HEAD").strip()
        except RuntimeError:
            if not commit(ref):
                raise ValueError(f"'{ref}' is not a branch, tag, or commit here")
            raise ValueError(f"no common history with '{ref}'; fetch the full history first (git fetch --unshallow, or fetch-depth: 0 in actions/checkout)")

    runs, calls = ci_files(top)
    if args.base:
        start = since(args.base)
        return Source(collect(top, start), f"{args.base} (from {start[:9]}) to the working tree", runs, given + messages_between(start), calls)
    diff = collect(top, "HEAD")
    if diff.strip():
        return Source(diff, "uncommitted changes only; add --base to include the commits of this branch", runs, given, calls)
    branch = default_branch()
    if not branch:
        raise ValueError("no uncommitted changes, and no default branch to compare with; pass --base REF")
    start = since(branch)
    diff = collect(top, start) if start != commit("HEAD") else ""
    if not diff.strip():
        raise ValueError(f"no uncommitted changes, and nothing here that {branch} does not have; pass --base REF, for example --base HEAD~1 for the last commit")
    count = git("rev-list", "--count", f"{start}..HEAD").strip()
    return Source(diff, f"no uncommitted changes, so {count} commit(s) since {branch} (from {start[:9]}) were judged", runs, given + messages_between(start), calls)
