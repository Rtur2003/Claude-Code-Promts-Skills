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
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apei_report  # noqa: E402
from apei_report import say  # noqa: E402
from testrun import OUTPUT_LIMIT, excerpt, hidden_exit, run, stop_on_signals  # noqa: E402

TEST_PATH = re.compile(
    r"(?i:(^|/)(tests?|specs?|__tests__|__snapshots__|__mocks__|testdata|fixtures|testfixtures|e2e|cypress|integration_tests?|androidtest|features/step_definitions)/)"
    r"|(^|/)[\w.]*(\.|[a-z0-9]|UI|Unit|Integration)Tests?/|(^|/)src/test[A-Z]\w*/"  # MyApp.Tests/, MyAppUITests/, src/testDebug/
    r"|(^|/)(test_[^/]+|conftest|tests?)\.py$|(^|/)test_[^/]+\.(gd|c|cc|cpp|jl|lua)$|(?i:[._-](test|tests|spec|e2e|cy)\.\w+$)|_test\.\w+$"
    r"|[a-z0-9_](Test|Tests|Spec|IT)\.(java|kt|kts|cs|fs|vb|scala|swift|php|groovy|m|mm)$|(^|/)test-[^/]+\.[rR]$|(^|/)t/[^/]+(/[^/]+)*\.t$|\.(feature|t\.sol|bats|snap)$"
)
IGNORED_PATH = re.compile(r"(?i:\.(md|mdx|rst|pyc)$|(^|/)(LICENSE|CHANGELOG)(\.txt)?$|(^|/)__pycache__/)")
DEPENDENCIES = {"node_modules", ".venv", "venv", "vendor"}
INSTALLS = re.compile(
    r"\b(npm|pnpm|yarn|bun)\s+(ci|i|install|add|update|upgrade|remove|prune)\b|(^|[;&|]\s*)yarn\s*($|[;&|])|\bpip3?\s+(un)?install\b"
    r"|\buv\s+(sync|add|remove|lock)\b|\b(poetry|pdm|pipenv|composer|bundle)\s+(install|sync|add|update|require|remove)\b"
)
# Without the change the old code may lack a name, a parameter, or a file that the new tests use. Then the tests
# fail before they check anything, so a test without a single assertion fails too.
MISSING = re.compile("|".join((
    r"ModuleNotFoundError|ImportError|NameError|has no attribute|unexpected keyword argument|takes (?:no|\d+|from \d+ to \d+) (?:positional )?arguments? but|missing \d+ required",  # Python
    r"does not provide an export named|Named export '[^']+' not found|Export named '[^']+' not found|No matching export in|ERR_MODULE_NOT_FOUND|ERR_PACKAGE_PATH_NOT_EXPORTED"  # JavaScript
    r"|Cannot find (?:module|package|name)|Failed to (?:resolve import|load url)|is not a (?:function|constructor)|is not defined|\bTS\d{4,5}\b|has no exported member",
    r"error\[E\d{4}\]|unresolved import|could not compile|cannot find (?:function|value|type|symbol|macro|trait|method|crate|struct|derive|attribute)|no (?:method|field|variant|associated \w+|function)\b[^\n]* (?:named|found)",  # Rust
    r"undefined: |undefined \(type|\[(?:build|setup) failed\]|(?:not enough|too many) arguments in call|unknown field",  # Go
    r"cannot be resolved|COMPILATION ERROR|Compilation (?:failed|error)|NoSuchMethodError|NoClassDefFoundError|package [\w.]+ does not exist|:compile\w*(?:Test|Kotlin|Java|Scala|Groovy)\w* FAILED"  # JVM
    r"|Unresolved reference|is not a member of|not found: (?:value|type|object)|MissingMethodException|MissingPropertyException",
    r"\berror (?:CS|FS|BC)\d{4}\b|does not contain a definition for|MissingMethodException",  # .NET
    r"Call to undefined (?:function|method)|Class \"[^\"]+\" not found|Undefined (?:constant|class constant|property)|Unknown named parameter|Interface \"[^\"]+\" not found|Too few arguments to function",  # PHP
    r"NoMethodError|undefined method (?!.* for nil)|uninitialized constant|undefined local variable or method|cannot load such file|wrong number of arguments|unknown keywords?:|missing keywords?:",  # Ruby
    r"UndefinedFunctionError|\(CompileError\)|is undefined or private|module [\w.]+ is not (?:available|loaded)|undefined (?:variable|function)|\(KeyError\)[^\n]*struct",  # Elixir
    r"cannot find '[^']+' in scope|has no member|value of type|extra arguments? at position|no such module",  # Swift
    r"was not declared|undefined reference to|no member named|undeclared (?:identifier|\()|implicit declaration of|No such file or directory\n[^\n]*#include|fatal error: ",  # C and C++
    r"Method not found:|Getter not found:|isn't defined for|Undefined name|No named parameter|Error when reading '",  # Dart
)))
NIL = re.compile(r"NoMethodError[^\n]*for nil|undefined method [^\n]* for nil")  # the old code returned nil: that is behavior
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


def run_tests(command, folder, top, timeout):
    # The same search path in both runs. It comes before an editable install, which points at the working tree.
    paths = [folder, os.path.join(folder, "src"), top, os.path.join(top, "src"), ENVIRONMENT.get("PYTHONPATH", "")]
    env = {
        **ENVIRONMENT, "CI": "true", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.pathsep.join(filter(None, paths)),
        "UV_NO_SYNC": "1",  # `uv run` would otherwise rewrite the linked environment
    }
    done = run(command, folder, timeout, env)
    if done.flooded:
        raise Inconclusive(f"the command printed more than {OUTPUT_LIMIT // 1_000_000} MB and was stopped")
    if done.code is None:
        raise Inconclusive(f"the command did not finish within {timeout} seconds")
    if done.code in (126, 127, 9009):
        raise Inconclusive(f"the command could not start: {done.text.strip()[-300:]}")
    return done


def shown(text, lines):
    return "\n".join("    " + line for line in excerpt(text, lines).split("\n"))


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
    hidden = hidden_exit(args.cmd)
    if hidden:
        raise Inconclusive(f"a failure of this command would not show: {hidden}. Pass only the test command")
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

    done = run_tests(args.cmd, here, root, args.timeout)
    say(f"with the change      exit {done.code}  {done.seconds:.1f}s")
    if done.code != 0 and done.empty:
        say(shown(done.text, args.tail))
        raise Inconclusive(f"{done.empty}, says the output. Check the path or the filter in the command")
    if done.code != 0:
        say(shown(done.text, args.tail))
        say("NOT PROVEN: the command fails with the change in place.")
        return 1
    if done.empty:
        say(shown(done.text, args.tail))
        raise Inconclusive(f"the command passed, but its output says: {done.empty}")

    usual = set(done.text.splitlines())  # what the command prints anyway, such as a warning about an optional module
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
        done = run_tests(args.cmd, folder, copy, args.timeout)
    finally:
        remove_copy(root, holder, copy, links, admin)

    say(f"without the change   exit {done.code}  {done.seconds:.1f}s  ({len(code)} code file(s) as in {base[:8]}, {len(tests)} test file(s) kept)")
    if done.code == 0 and done.empty:
        say(shown(done.text, args.tail))
        raise Inconclusive(f"without the change the command passed, but its output says: {done.empty}")
    if done.code == 0:
        covered = {os.path.realpath(p) for p in (here, root, os.path.join(here, "src"), os.path.join(root, "src"))}
        reason = uses_new_code(root, folders, covered)
        if reason:
            raise Inconclusive(f"{reason}, so the second run may have used the new code")
        say(f"NOT PROVEN: the tests also pass without the change to {', '.join(code[:3])}{' and others' if len(code) > 3 else ''}.")
        return 1
    say(shown(done.text, args.tail))
    if MISSING.search(NIL.sub("", "\n".join(line for line in done.text.splitlines() if line not in usual))):
        say("PROVEN, weakly: without the change something is missing, such as a module, a function, or a parameter. If that is your")
        say("new code, the tests reach it, but a test without any assertion would fail in the same way: break the behavior on")
        say("purpose and see them fail. If it is anything else, such as an installed package, this proves nothing.")
    elif done.empty:
        raise Inconclusive(f"without the change, the output says: {done.empty}, so this failure says nothing")
    else:
        say("PROVEN: the tests fail without the change. Check above that they fail for the reason you expect.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Check that the changed tests fail without the change they came with.")
    parser.add_argument("--cmd", required=True, help="the narrowest command that runs the changed tests")
    parser.add_argument("--base", default="HEAD", help="commit or branch that holds the old code (default HEAD)")
    parser.add_argument("--tests", nargs="+", metavar="PATH", help="test files or folders, if their paths are unusual")
    parser.add_argument("--root", default=".", help="folder to run the command in")
    parser.add_argument("--timeout", type=int, default=600, help="seconds allowed per run (default 600)")
    parser.add_argument("--tail", type=int, default=15, help="output lines shown for a failure, the errors first (default 15)")
    args = parser.parse_args()
    stop_on_signals()  # to clean up when an outer timeout or a closed terminal stops us
    try:
        return prove(args)
    except Inconclusive as reason:
        say(f"COULD NOT TELL: {reason}.")
    except (OSError, ValueError, shutil.Error) as error:
        say(f"COULD NOT TELL: {type(error).__name__}: {error}.")
    except KeyboardInterrupt:
        say("COULD NOT TELL: interrupted.")
    return 2


if __name__ == "__main__":
    apei_report.run(main)
