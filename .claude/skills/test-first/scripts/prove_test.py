#!/usr/bin/env python3
"""Shows whether the changed tests really depend on the change they came with.

    prove_test.py --cmd "npm test -- pay"              uncommitted work against HEAD
    prove_test.py --cmd "pytest tests/test_pay.py" --base main    a whole branch

It runs the command twice: in your working tree, and in a temporary git worktree that has your
new tests but the old code. The first run must pass and the second must fail. Installed
dependencies (node_modules, .venv, vendor) are linked into the temporary copy, not duplicated,
so a command that installs packages is refused.
Exit code: 0 = proven, 1 = not proven, 2 = could not tell.
Standard library only.
"""

import argparse
import glob
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

TEST_PATH = re.compile(
    r"(?i:(^|/)(tests?|specs?|__tests__|__snapshots__|__mocks__|testdata|fixtures|e2e|cypress)/)"
    r"|(^|/)(test_[^/]+|conftest|tests?)\.py$|(?i:[._-](test|tests|spec|e2e)\.\w+$)|_test\.\w+$"
    r"|[a-z0-9_](Test|Tests|Spec|IT)\.(java|kt|kts|cs|scala|swift|php)$"
)
IGNORED_PATH = re.compile(r"(?i:\.(md|mdx|rst|pyc)$|(^|/)(LICENSE|CHANGELOG)(\.txt)?$|(^|/)__pycache__/)")
DEPENDENCIES = {"node_modules", ".venv", "venv", "vendor"}
INSTALLS = re.compile(
    r"\b(npm|pnpm|yarn|bun)\s+(ci|i|install|add|update|upgrade|remove|prune)\b|(^|[;&|]\s*)yarn\s*($|[;&|])|\bpip3?\s+(un)?install\b"
    r"|\buv\s+(sync|add|remove|lock)\b|\b(poetry|pdm|pipenv|composer|bundle)\s+(install|sync|add|update|require|remove)\b"
)
NOTHING_RAN = re.compile(
    r"no tests? (ran|found|were (run|found)|files? found|to run)|ran 0 tests|collected 0 items|\[no test files\]|no test suite found", re.I
)
SOMETHING_RAN = re.compile(r"^ok\s+\S|\b[1-9]\d* (passed|passing|failed|failing)\b|\bRan [1-9]", re.M)
NOT_BUILT = re.compile(
    r"ModuleNotFoundError|ImportError|Cannot find (module|name)|Failed to resolve import|is not a function|is not defined"
    r"|has no (attribute|exported member)|unresolved import|cannot find (function|value|type|symbol)|undefined: |CS0(103|117|246)|NameError"
)
# Git sets these for hooks. Inherited, they would point our git commands at the user's own index.
GIT_VARIABLES = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_IMPLICIT_WORK_TREE", "GIT_INTERNAL_SUPER_PREFIX", "GIT_QUARANTINE_PATH",
}
ENVIRONMENT = {key: value for key, value in os.environ.items() if key.upper() not in GIT_VARIABLES}


class Inconclusive(Exception):
    pass


def git(root, *args, check=True):
    try:
        result = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, *args], cwd=root, capture_output=True, env=ENVIRONMENT)
    except FileNotFoundError:
        raise Inconclusive("git is not installed")
    if check and result.returncode != 0:
        raise Inconclusive(result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return result.stdout


def names(output):
    return [os.fsdecode(name) for name in output.split(b"\0") if name]


def is_dependency(path):
    return bool(DEPENDENCIES.intersection(path.split("/")))


def changed_files(root, base):
    """Paths added or edited, and paths deleted, between base and the working tree."""
    edited = names(git(root, "diff", "--no-renames", "--diff-filter=d", "--name-only", "-z", base, "--"))
    deleted = names(git(root, "diff", "--no-renames", "--diff-filter=D", "--name-only", "-z", base, "--"))
    edited += names(git(root, "ls-files", "--others", "--exclude-standard", "-z"))
    return [path for path in edited if not is_dependency(path)], deleted


def dependency_folders(root):
    listed = names(git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"))
    listed += names(git(root, "ls-files", "--others", "--exclude-standard", "--directory", "-z"))
    found = {path.rstrip("/") for path in listed if path.rstrip("/").rsplit("/", 1)[-1] in DEPENDENCIES}
    return sorted(path for path in found if not is_dependency(path.rpartition("/")[0]) and os.path.isdir(os.path.join(root, path)))


def link(source, target):
    try:
        os.symlink(source, target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        # A junction needs no administrator rights.
        import _winapi
        _winapi.CreateJunction(source, target)


def is_link(path):
    if not os.path.lexists(path):
        return False
    here = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return os.path.islink(path) or os.path.normcase(os.path.realpath(path)) != os.path.normcase(here)


def unlink(path):
    """Removes the link itself. Neither call can delete what the link points to."""
    try:
        os.unlink(path)
    except OSError:
        os.rmdir(path)


def inside(path, root):
    return os.path.normcase(os.path.realpath(path)).startswith(os.path.normcase(os.path.realpath(root)) + os.sep)


def uses_new_code(root, folders, covered):
    """A reason why the copy may have loaded code from the working tree after all, or None."""
    for folder in (os.path.join(root, name) for name in folders):
        if os.path.basename(folder) == "node_modules":
            for name in os.listdir(folder):
                path = os.path.join(folder, name)
                for entry in [os.path.join(path, child) for child in os.listdir(path)] if name.startswith("@") and os.path.isdir(path) else [path]:
                    if inside(entry, root) and not inside(entry, folder) and not is_dependency(os.path.relpath(os.path.realpath(entry), root).replace(os.sep, "/")):
                        return "node_modules links to packages in this repository"
        patterns = ("Lib/site-packages/*.pth", "lib/python*/site-packages/*.pth")
        for path in [found for pattern in patterns for found in glob.glob(os.path.join(glob.escape(folder), pattern))]:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in map(str.strip, handle):
                    if line and not line.startswith("import ") and os.path.isdir(line) and inside(line, root) and os.path.realpath(line) not in covered:
                        return "the virtual environment points to a folder in this repository"
    return None


def stop(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run(command, folder, top, timeout):
    # The same search path in both runs. It comes before an editable install, which points at the working tree.
    paths = [folder, os.path.join(folder, "src"), top, os.path.join(top, "src"), ENVIRONMENT.get("PYTHONPATH", "")]
    env = {
        **ENVIRONMENT, "CI": "true", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.pathsep.join(filter(None, paths)),
        "UV_NO_SYNC": "1",  # `uv run` would otherwise rewrite the linked environment
    }
    started = time.monotonic()
    # A file, not a pipe: a background process that keeps a pipe open would outlast the timeout.
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            command, cwd=folder, shell=True, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            env=env, start_new_session=os.name != "nt",
        )
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            stop(process)
            raise Inconclusive(f"the command did not finish within {timeout} seconds")
        except BaseException:
            stop(process)
            raise
        if os.name != "nt":
            stop(process)  # anything the command left running in its own process group
        output.seek(0)
        text = output.read().decode("utf-8", "replace")
    if process.returncode in (126, 127, 9009):
        raise Inconclusive(f"the command could not start: {text.strip()[-300:]}")
    return process.returncode, time.monotonic() - started, text


def nothing_ran(text):
    return NOTHING_RAN.search(text) and not SOMETHING_RAN.search(text)


def tail(text, lines):
    return "\n".join("    " + line for line in text.rstrip().splitlines()[-lines:])


def copy_path(source, target):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.isdir(source) and not os.path.islink(source):
        shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git"))
    else:
        if os.path.lexists(target):
            os.unlink(target)
        shutil.copy2(source, target, follow_symlinks=False)


def line_endings(root):
    """Git options that check files out as they are here, and the tracked files that are exceptions."""
    found = {"lf": [], "crlf": []}
    for entry in names(git(root, "ls-files", "--eol", "-z")):
        info, _, path = entry.partition("\t")
        fields = info.split()
        if len(fields) > 1 and fields[0] == "i/lf" and fields[1] in ("w/lf", "w/crlf"):
            found[fields[1][2:]].append(path)
    if len(found["crlf"]) > len(found["lf"]):
        return ["-c", "core.autocrlf=true"], found["lf"]
    return ["-c", "core.autocrlf=false", "-c", "core.eol=lf"], found["crlf"]


def untracked_tool(command, here, folder, edited, root):
    """A path in the command that exists here but not in the copy, and is not part of the change."""
    for word in re.findall(r"\"[^\"]+\"|'[^']+'|[^\s;&|()<>]+", command):
        word = word.strip("\"'")
        if not re.search(r"[/\\.]", word) or os.path.isabs(word) or word.startswith("-") or word.strip("./\\") == "":
            continue
        source = os.path.join(here, word)
        if os.path.exists(source) and not os.path.exists(os.path.join(folder, word)):
            path = os.path.relpath(source, root).replace(os.sep, "/")
            if not any(path == name or name.startswith(path + "/") for name in edited):
                return word
    return None


def remove_copy(root, holder, copy, links, admin):
    for path in links:
        try:
            if is_link(path):
                unlink(path)
        except OSError:
            pass
    alive = [path for path in links if is_link(path)]
    if alive:
        print(f"warning: the temporary copy at {holder} was kept, because it still holds links to your dependencies. "
              f"Remove these links before you delete it: {', '.join(alive)}", file=sys.stderr)
        return
    git(root, "worktree", "remove", "--force", copy, check=False)
    shutil.rmtree(holder, ignore_errors=True)
    if os.path.exists(holder):
        print(f"warning: a running process may still use the temporary copy at {holder}; delete it later", file=sys.stderr)
    # Not `git worktree prune`: it would also drop worktrees whose drive is offline at the moment.
    elif admin and os.path.basename(os.path.dirname(admin)) == "worktrees" and os.path.isdir(admin):
        shutil.rmtree(admin, ignore_errors=True)


def selected_tests(args, here, root):
    chosen = []
    for name in args.tests:
        path = next((p for p in (os.path.join(here, name), os.path.join(root, name)) if os.path.exists(p)), None)
        if path is None:
            raise Inconclusive(f"--tests {name} does not exist")
        chosen.append(os.path.relpath(os.path.realpath(path), root).replace(os.sep, "/"))
    return lambda path: any(name == "." or path == name or path.startswith(name + "/") for name in chosen)


def prove(args):
    here = os.path.realpath(args.root)
    if not os.path.isdir(here):
        raise Inconclusive(f"{args.root} is not a directory")
    if INSTALLS.search(args.cmd):
        raise Inconclusive("the command installs packages, which would change your own dependencies. Pass only the test command")
    root = os.path.realpath(git(here, "rev-parse", "--show-toplevel").decode("utf-8").strip())
    spellings = {os.path.normcase(root), os.path.normcase(root).replace("\\", "/")}
    if any(s in os.path.normcase(text) or s in text.lower() for s in spellings for text in (args.cmd, ENVIRONMENT.get("PYTHONPATH", ""))):
        raise Inconclusive("the command or PYTHONPATH names this folder, so the second run would use the new code. Use relative paths")
    base = git(root, "rev-parse", "--verify", "--quiet", args.base + "^{commit}", check=False).decode().strip()
    if not base:
        raise Inconclusive(f"'{args.base}' is not a commit")
    base = git(root, "merge-base", base, "HEAD", check=False).decode().strip() or base

    edited, deleted = changed_files(root, base)
    is_test = selected_tests(args, here, root) if args.tests else TEST_PATH.search
    tests = [path for path in edited if is_test(path)]
    code = [path for path in edited + deleted if not is_test(path) and not IGNORED_PATH.search(path)]
    if not tests:
        raise Inconclusive("no changed test files. Name them with --tests if they have unusual paths")
    if not code:
        raise Inconclusive("only tests changed, so there is no code change for them to prove")
    if any(entry.startswith("160000 ") for entry in names(git(root, "ls-files", "--stage", "-z"))):
        raise Inconclusive("this repository has submodules, which would be empty in the temporary copy")

    status, seconds, output = run(args.cmd, here, root, args.timeout)
    print(f"with the change      exit {status}  {seconds:.1f}s")
    if status != 0:
        print(tail(output, args.tail))
        print("NOT PROVEN: the command fails with the change in place.")
        return 1
    if nothing_ran(output):
        print(tail(output, args.tail))
        raise Inconclusive("the command passed, but its output says that no tests ran")

    folders = dependency_folders(root)
    options, exceptions = line_endings(root)
    holder = tempfile.mkdtemp(prefix="prove-test-")
    copy = os.path.join(os.path.realpath(holder), "copy")
    folder = os.path.normpath(os.path.join(copy, os.path.relpath(here, root)))
    links, admin = [], None
    try:
        git(root, *options, "worktree", "add", "--detach", "--quiet", copy, base)
        admin = os.path.realpath(git(copy, "rev-parse", "--absolute-git-dir").decode("utf-8").strip())
        for path in filter(is_test, deleted):
            if os.path.lexists(os.path.join(copy, path)):
                os.unlink(os.path.join(copy, path))
        for path in tests:
            copy_path(os.path.join(root, path), os.path.join(copy, path))
        for path in set(exceptions).difference(edited, deleted):
            if os.path.isfile(os.path.join(copy, path)):
                shutil.copy2(os.path.join(root, path), os.path.join(copy, path))
        for path in folders:
            target = os.path.join(copy, path)
            if not os.path.lexists(target) and os.path.isdir(os.path.dirname(target)):
                links.append(target)
                link(os.path.join(root, path), target)
        if not os.path.isdir(folder):
            raise Inconclusive("this folder does not exist in the base commit; run from a parent folder")
        missing = untracked_tool(args.cmd, here, folder, edited, root)
        if missing:
            raise Inconclusive(f"the command uses {missing}, which git does not track, so the copy does not have it")
        status, seconds, output = run(args.cmd, folder, copy, args.timeout)
    finally:
        remove_copy(root, holder, copy, links, admin)

    print(f"without the change   exit {status}  {seconds:.1f}s  ({len(code)} code file(s) as in {base[:8]}, {len(tests)} test file(s) kept)")
    if status == 0:
        covered = {os.path.realpath(p) for p in (here, root, os.path.join(here, "src"), os.path.join(root, "src"))}
        reason = uses_new_code(root, folders, covered)
        if reason:
            raise Inconclusive(f"{reason}, so the second run may have used the new code")
        print(f"NOT PROVEN: the tests also pass without the change to {', '.join(code[:3])}{' and others' if len(code) > 3 else ''}.")
        return 1
    print(tail(output, args.tail))
    if NOT_BUILT.search(output):
        print("PROVEN, weakly: without the change something is missing, such as a module or a function. If that is your new code,")
        print("the tests reach it, but this does not show what they check: break the behavior on purpose and see them fail.")
        print("If it is anything else, such as an installed package, this proves nothing.")
    elif nothing_ran(output):
        raise Inconclusive("without the change no tests ran, so this failure says nothing")
    else:
        print("PROVEN: the tests fail without the change. Check above that they fail for the reason you expect.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Check that the changed tests fail without the change they came with.")
    parser.add_argument("--cmd", required=True, help="the narrowest command that runs the changed tests")
    parser.add_argument("--base", default="HEAD", help="commit or branch that holds the old code (default HEAD)")
    parser.add_argument("--tests", nargs="+", metavar="PATH", help="test files or folders, if their paths are unusual")
    parser.add_argument("--root", default=".", help="folder to run the command in")
    parser.add_argument("--timeout", type=int, default=600, help="seconds allowed per run (default 600)")
    parser.add_argument("--tail", type=int, default=15, help="output lines shown for a failure (default 15)")
    args = parser.parse_args()
    for name in ("SIGTERM", "SIGHUP"):  # clean up when an outer timeout or a closed terminal stops us
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: sys.exit(2))
    try:
        return prove(args)
    except Inconclusive as reason:
        print(f"COULD NOT TELL: {reason}.")
    except (OSError, ValueError, shutil.Error) as error:
        print(f"COULD NOT TELL: {type(error).__name__}: {error}.")
    except KeyboardInterrupt:
        print("COULD NOT TELL: interrupted.")
    return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.exit(main())
