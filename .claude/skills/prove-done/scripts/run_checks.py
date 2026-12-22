#!/usr/bin/env python3
"""Finds the checks a project already defines, runs them, and prints their real exit codes.

    run_checks.py                    list the checks it found; runs nothing
    run_checks.py --run              run all of them
    run_checks.py --run test lint    run only the checks with these labels
    run_checks.py --run --cmd "npm run test:e2e"    add a command it did not find

The script adds no pipes of its own. A command that hides its exit code, such as `jest || true` or
`npm test | tail`, is marked, and a 0 from it does not count as a pass.
The fingerprint identifies the exact working tree that was checked: if the code changes
afterwards, the fingerprint changes and the evidence no longer applies.
Exit code: 0 = every check passed, 1 = a check failed, 2 = nothing ran, or a
check that hides its exit code returned 0.
Standard library only.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

try:
    import tomllib
except ImportError:
    tomllib = None

SCRIPT_LABELS = [
    ("typecheck", ("typecheck", "type-check", "check-types", "types", "tsc")),
    ("lint", ("lint", "lint:check", "eslint")),
    ("format", ("format:check", "fmt:check", "prettier:check", "check:format")),
    ("test", ("test", "test:unit", "unit", "test:ci")),
    ("build", ("build",)),
    ("check", ("check", "verify", "validate")),
]
WATCHERS = re.compile(r"--watch(?!=false)|\bwatch\b|\bnext dev\b|\bvite\s*$|\bvitest\s*$")


NO_OP = r"(?:true|:|exit 0|echo\b[^;|&]*)"
REPORTER = re.compile(r"\|\s*(?:npx\s+)?(?:tap-[\w-]+|faucet)\b[^|]*$")  # these exit non-zero when a test failed


def hidden_exit(command):
    """Why a 0 from this command proves nothing, or None. Only the last step decides the exit code."""
    plain = re.sub(r"'[^']*'|\"[^\"]*\"", "Q", command)
    steps = re.split(r"(&&|;|\n)", plain.strip().rstrip(";"))
    last = steps[-1].strip()
    if re.search(r"\|\|\s*" + NO_OP + r"\s*$", last) or len(steps) > 2 and steps[-2] != "&&" and re.fullmatch(NO_OP, last):
        return "always exits 0"
    if re.search(r"(?<!\|)\|(?!\|)", last) and "pipefail" not in plain and not REPORTER.search(last):
        return "a pipe replaces its exit code"
    return None


def hidden_check(check):
    _, command, source, _ = check
    return hidden_exit(command) or (hidden_exit(source.split(": ", 1)[1]) if source.startswith("package.json: ") else None)


def read(path):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def node_checks(root):
    try:
        data = json.loads(read(os.path.join(root, "package.json")) or "{}")
    except ValueError:
        return []
    scripts = data.get("scripts") if isinstance(data, dict) else None
    if not isinstance(scripts, dict):
        return []
    manager = str(data.get("packageManager", "")).split("@")[0]
    if not manager:
        locks = (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"), ("bun.lockb", "bun"))
        manager = next((tool for lock, tool in locks if os.path.exists(os.path.join(root, lock))), "npm")
    found = []
    for label, names in SCRIPT_LABELS:
        for name in names:
            body = scripts.get(name, "")
            if not isinstance(body, str) or not body or "no test specified" in body:
                continue
            # A bare `vitest` watches for changes and would never exit.
            prefix = "CI" if WATCHERS.search(body) else ""
            found.append((label, f"{manager} run {name}", f"package.json: {body}", prefix))
            break
    return found


def python_test_style(root):
    """"pytest", "unittest", or None when tests/ holds no Python tests."""
    style = None
    for folder, dirs, files in os.walk(os.path.join(root, "tests")):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "__pycache__", ".venv")]
        for name in files:
            if re.fullmatch(r"test_.*\.py|.*_test\.py", name):
                if not re.search(r"^\s*(?:import|from) unittest\b(?!\.mock)", read(os.path.join(folder, name)), re.M):
                    return "pytest"
                style = "unittest"
    return style


def names_pytest(root):
    """True when the project lists pytest as a dependency or configures it outside pyproject.toml."""
    if "[pytest]" in read(os.path.join(root, "tox.ini")):
        return True
    files = [n for n in os.listdir(root) if re.fullmatch(r".*requirements.*\.(txt|in)|pyproject\.toml|setup\.(py|cfg)|Pipfile", n)]
    return any(re.search(r"(?:^|[\s\"'\[])pytest\s*(?:$|[\"'=<>~!,;\[\]])", read(os.path.join(root, n)), re.M) for n in files)


def python_checks(root):
    text = read(os.path.join(root, "pyproject.toml"))
    tool = {}
    if text and tomllib:
        try:
            tool = tomllib.loads(text).get("tool", {})
        except (ValueError, AttributeError):
            pass
    exists = lambda *names: any(os.path.exists(os.path.join(root, name)) for name in names)
    setup_cfg = read(os.path.join(root, "setup.cfg"))
    runner = "uv run " if exists("uv.lock") else "poetry run " if exists("poetry.lock") else ""
    found = []
    if "mypy" in tool or exists("mypy.ini", ".mypy.ini") or "[mypy]" in setup_cfg:
        found.append(("typecheck", f"{runner}mypy .", "mypy configuration", ""))
    elif "pyright" in tool or exists("pyrightconfig.json"):
        found.append(("typecheck", f"{runner}pyright", "pyright configuration", ""))
    if "ruff" in tool or exists("ruff.toml", ".ruff.toml"):
        found.append(("lint", f"{runner}ruff check .", "ruff configuration", ""))
    if "pytest" in tool or exists("pytest.ini", "conftest.py", "tests/conftest.py") or "[tool:pytest]" in setup_cfg:
        found.append(("test", f"{runner}pytest -q", "pytest configuration", ""))
    else:
        style = python_test_style(root)
        if style and (style == "pytest" or names_pytest(root)):
            found.append(("test", f"{runner}pytest -q", "tests/ directory", ""))
        elif style:
            python = "python" if runner or shutil.which("python") else "python3"
            found.append(("test", f"{runner}{python} -m unittest discover -s tests", "tests/ directory", ""))
    return found


def other_checks(root):
    exists = lambda name: os.path.exists(os.path.join(root, name))
    files = os.listdir(root)
    found = []
    if exists("Cargo.toml"):
        found += [("lint", "cargo clippy --all-targets -- -D warnings", "Cargo.toml", ""), ("test", "cargo test", "Cargo.toml", "")]
    if exists("go.mod"):
        found += [("lint", "go vet ./...", "go.mod", ""), ("test", "go test ./...", "go.mod", "")]
    if any(name.endswith((".sln", ".slnx", ".csproj")) for name in files):
        found.append(("test", "dotnet test", "solution or project file", ""))
    if exists("gradlew") or exists("gradlew.bat"):
        found.append(("test", "gradlew.bat check" if os.name == "nt" else "./gradlew check", "Gradle wrapper", ""))
    elif exists("pom.xml"):
        found.append(("test", "mvn -q verify", "pom.xml", ""))
    if exists("Gemfile") and exists("spec"):
        found.append(("test", "bundle exec rspec", "spec/ directory", ""))
    if exists("mix.exs"):
        found.append(("test", "mix test", "mix.exs", ""))
    if exists("pubspec.yaml"):
        tool = "flutter" if "sdk: flutter" in read(os.path.join(root, "pubspec.yaml")) else "dart"
        found += [("lint", f"{tool} analyze", "pubspec.yaml", ""), ("test", f"{tool} test", "pubspec.yaml", "")]
    if exists("Package.swift"):
        found.append(("test", "swift test", "Package.swift", ""))
    try:
        composer = json.loads(read(os.path.join(root, "composer.json")) or "{}").get("scripts") or {}
    except (ValueError, AttributeError):
        composer = {}
    found += [(name, f"composer run {name}", "composer.json", "") for name in ("lint", "test") if name in composer]
    return found


def task_runner_checks(root, have):
    found = []
    for filename, tool in (("Makefile", "make"), ("justfile", "just")):
        targets = {name for line in re.findall(r"^([A-Za-z][\w \t.-]*):(?!=)", read(os.path.join(root, filename)), re.M) for name in line.split()}
        for name in ("typecheck", "lint", "test", "check", "build"):
            if name in targets and name not in have:
                found.append((name, f"{tool} {name}", filename, ""))
                have.add(name)
    return found


def discover(root):
    found = node_checks(root) + python_checks(root) + other_checks(root)
    found += task_runner_checks(root, {label for label, *_ in found})
    return found


def fingerprint(root):
    """Hash of HEAD plus every tracked change and untracked file, or None outside git."""
    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True)

    head = git("rev-parse", "--verify", "HEAD")
    if head.returncode != 0:
        return None
    digest = hashlib.sha256(head.stdout)
    digest.update(git("diff", "HEAD", "--binary", "--no-ext-diff").stdout)
    for name in sorted(git("ls-files", "--others", "--exclude-standard", "-z", "--full-name").stdout.split(b"\0")):
        if name:
            digest.update(name)
            try:
                top = git("rev-parse", "--show-toplevel").stdout.decode().strip()
                with open(os.path.join(top, os.fsdecode(name)), "rb") as handle:
                    digest.update(hashlib.sha256(handle.read()).digest())
            except OSError:
                pass
    return digest.hexdigest()[:12]


def stop_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        import signal
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def run(command, root, timeout):
    started = time.monotonic()
    process = subprocess.Popen(
        command, cwd=root, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**os.environ, "CI": "true"}, start_new_session=os.name != "nt",
    )
    try:
        output = process.communicate(timeout=timeout)[0]
        code = process.returncode
    except subprocess.TimeoutExpired:
        stop_tree(process)
        output = process.communicate()[0]
        code = None
    return code, time.monotonic() - started, output.decode("utf-8", "replace")


def main():
    parser = argparse.ArgumentParser(description="Run a project's own checks and report their real exit codes.")
    parser.add_argument("labels", nargs="*", help="only run checks with these labels, such as test or lint")
    parser.add_argument("--run", action="store_true", help="execute the checks (default: only list them)")
    parser.add_argument("--cmd", action="append", default=[], help="an extra command to run; repeatable")
    parser.add_argument("--root", default=".", help="project directory")
    parser.add_argument("--timeout", type=int, default=900, help="seconds allowed per check (default 900)")
    parser.add_argument("--tail", type=int, default=25, help="output lines shown for a failure (default 25)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    if not os.path.isdir(args.root):
        print(f"error: {args.root} is not a directory", file=sys.stderr)
        return 2
    checks = discover(args.root)
    if args.labels:
        unknown = [label for label in args.labels if label not in {c[0] for c in checks}]
        checks = [c for c in checks if c[0] in args.labels]
        for label in unknown:
            print(f"warning: no check labelled '{label}' was found", file=sys.stderr)
    checks += [("custom", command, "--cmd", "") for command in args.cmd]

    if not checks:
        print("no checks found. Pass one with --cmd, or state that this change is not verified.")
        return 2
    if not args.run:
        if args.json:
            print(json.dumps([{"label": c[0], "command": c[1], "source": c[2], "hides_exit_code": hidden_check(c)} for c in checks], indent=2))
        else:
            for label, command, source, note in checks:
                print(f"{label:<10} {command:<45} ({source}){'  runs with CI=true' if note else ''}")
            for check in checks:
                if hidden_check(check):
                    print(f"warning: `{check[1]}` {hidden_check(check)}; a 0 from it proves nothing")
            print("nothing was run; add --run to execute")
        return 0

    before = fingerprint(args.root)
    results = []
    for check in checks:
        label, command = check[:2]
        code, seconds, output = run(command, args.root, args.timeout)
        results.append({"label": label, "command": command, "exit_code": code, "seconds": round(seconds, 1), "hides_exit_code": hidden_check(check), "output": output})
    after = fingerprint(args.root)
    failed = [r for r in results if r["exit_code"] != 0]
    unproven = [r for r in results if r["exit_code"] == 0 and r["hides_exit_code"]]
    status = 1 if failed else 2 if unproven else 0

    if args.json:
        for result in results:
            result["output"] = "\n".join(result["output"].splitlines()[-args.tail:])
        print(json.dumps({"fingerprint": before, "tree_changed_during_run": before != after, "results": results, "passed": status == 0}, indent=2))
        return status

    for result in failed:
        print(f"--- {result['command']}: last {args.tail} lines")
        print("\n".join(result["output"].splitlines()[-args.tail:]))
        print()
    print("| Check | Command | Exit code | Time |")
    print("|---|---|---|---|")
    for result in results:
        code = "timed out" if result["exit_code"] is None else result["exit_code"]
        shown = result["command"].replace("|", "\\|")
        print(f"| {result['label']} | `{shown}` | {code}{' (hidden)' if result in unproven else ''} | {result['seconds']}s |")
    print()
    if before:
        print(f"working tree fingerprint: {before}" + ("  (the checks modified files; re-run on the final tree)" if before != after else ""))
    for result in unproven:
        print(f"warning: `{result['command']}` {result['hides_exit_code']}, so its 0 is not a pass. Run the underlying command directly")
    print(f"{len(results) - len(failed) - len(unproven)} of {len(results)} check(s) passed")
    return status


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
