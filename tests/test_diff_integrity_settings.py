"""Tests for what diff-integrity says about CI files, package scripts, and tool settings. No network, standard library only."""

import unittest

from test_diff_integrity import CI, JOB, PACKAGE, RUN, edit, file_diff
from test_diff_integrity_assertions import HIGH, MEDIUM, QUIET, Base

QUIETLY = (QUIET, set())


def workflow(trigger, steps):
    return [*trigger, "jobs:", "  ci:", "    runs-on: ubuntu-latest", "    steps:", *(f"      - run: {step}" for step in steps)]


def whole(path, before, after):
    """A diff that shows the file from its first line, as the script reads CI files in a repository."""
    import difflib
    body = [line for line in difflib.unified_diff(before, after, f"a/{path}", f"b/{path}", lineterm="", n=9999)]
    return "\n".join([f"diff --git a/{path} b/{path}", *body]) + "\n"


class Table(Base):
    def check(self, cases):
        for name, expected, diff in cases:
            with self.subTest(name):
                self.assertEqual(self.top(diff), expected)


class Commands(Table):
    def test_makefile_dash(self):
        high = (HIGH, {"unfailable-step"})
        self.check([(command, high, edit("Makefile", ["test:"], [f"\t{command}"], [f"\t-{command}"], [])) for command in ("go test ./...", "cargo test", "npm test", "pytest -q")])
        self.check([
            ("with a space", high, edit("Makefile", ["test:"], ["\tpytest -q"], ["\t- pytest -q"], [])),
            ("with @", high, edit("Makefile", ["test:"], ["\t@pytest -q"], ["\t@-pytest -q"], [])),
            ("clean-up", QUIETLY, edit("Makefile", ["clean:"], ["\trm -rf out"], ["\t-rm -rf out"], [])),
            ("dash removed", QUIETLY, edit("Makefile", ["test:"], ["\t-go test ./..."], ["\tgo test ./..."], [])),
        ])

    def test_the_same_command_that_proves_less(self):
        step = lambda old, new, extra=(): edit(CI, JOB, [f"      - run: {old}"], [f"      - run: {new}", *extra], [])
        narrowed, nothing = (HIGH, {"narrowed-check"}), (HIGH, {"unfailable-step"})
        self.check([
            ("warnings", narrowed, step("cargo clippy -- -D warnings", "cargo clippy")),
            ("warnings, set elsewhere", QUIETLY, edit(CI, ["env:", "  RUSTFLAGS: -D warnings", *JOB], ["      - run: cargo clippy -- -D warnings"], ["      - run: cargo clippy"], [])),
            ("warnings in the environment", QUIETLY, edit(CI, JOB, ["      - run: cargo clippy -- -D warnings"], ["      - env:", "          CARGO_BUILD_WARNINGS: deny", "        run: cargo clippy"], [])),
            ("compiles only", nothing, step("cargo test --all-features", "cargo test --no-run")),
            ("compiles first", QUIETLY, step("cargo test", "cargo test --no-run", ["      - run: cargo test"])),
            ("lists only", nothing, step("pytest", "pytest --collect-only")),
            ("skips Maven tests", nothing, step("mvn verify", "mvn verify -DskipTests")),
            ("library only", (MEDIUM, {"narrowed-check"}), step("cargo test --all-features", "cargo test --lib")),
            ("one file", narrowed, step("pytest", "pytest tests/test_billing.py")),
            ("usual folder", QUIETLY, step("pytest", "pytest tests/")),
            ("split", QUIETLY, step("pytest", "pytest tests/unit", ["      - run: pytest tests/api"])),
            ("one package", (MEDIUM, {"narrowed-check"}), step("go test ./...", "go test ./pay")),
            ("more", QUIETLY, step("pytest tests/unit", "pytest tests")),
        ])

    def test_package_scripts(self):
        script = lambda name, old, new: file_diff(PACKAGE, [f'    "{name}": "{old}"'], [f'    "{name}": "{new}"'])
        one_line = lambda old, new: file_diff(PACKAGE, [f'{{"scripts":{{"test":"{old}","build":"tsc"}}}}'], [f'{{"scripts":{{"test":"{new}","build":"tsc"}}}}'])
        self.check([
            ("one linted file", (HIGH, {"narrowed-check"}), script("lint", "eslint .", "eslint src/a.ts")),
            ("one test file", (HIGH, {"narrowed-check"}), script("test", "node --test", "node --test test/a.test.js")),
            ("lint folder", QUIETLY, script("lint", "eslint .", "eslint src")),
            ("next", (HIGH, {"bypassed-check"}), script("build", "next build", "next build --no-lint")),
            ("one line, thrown away", (HIGH, {"unfailable-step"}), one_line("vitest run", "vitest run || exit 0")),
            ("one line, echo", (HIGH, {"unfailable-step"}), one_line("vitest run", "echo ok")),
            ("one line, one name", (HIGH, {"narrowed-check"}), one_line("node --test", "node --test --test-name-pattern=a")),
            ("a package removed with its folder", QUIETLY, "".join(whole(f"examples/old/{name}", lines, []).replace(f"+++ b/examples/old/{name}", "+++ /dev/null") for name, lines in (("package.json", ["{", '    "typecheck": "tsc",', "}"]), ("index.ts", ["x()"])))),
            ("one line, unchanged script", QUIETLY, file_diff(PACKAGE, ['{"version":"1.0.0","scripts":{"test":"vitest run"}}'], ['{"version":"1.0.1","scripts":{"test":"vitest run"}}'])),
        ])

    def test_another_tool_for_the_same_check(self):
        step = lambda old, new: edit(CI, JOB, [f"      - run: {old}"], [f"      - run: {new}"], [])
        lost = (HIGH, {"removed-check"})
        self.check([
            ("unittest", QUIETLY, step("npm test", "python3 -m unittest tests.test_a")),
            ("unittest removed", lost, step("python3 -m unittest tests.test_a", "python3 -m build")),
            ("tox lint", QUIETLY, step("tox run -e lint", "ruff check")),
            ("tox tests replaced by lint", lost, step("tox -e py312", "tox -e lint")),
            ("unknown runner", lost, step("hvigorw test", "hvigorw build")),
            ("nx, only what changed", (MEDIUM, {"narrowed-check"}), step("yarn test", "yarn nx affected --target=test")),
            ("could not fail before", QUIETLY, edit(CI, JOB, ["      - run: uv run pytest", "        continue-on-error: true"], ["      - run: ruff check"], [])),
        ])


class Workflows(Table):
    def test_triggers(self):
        both, tests = ["on:", "  push:", "  pull_request:"], ["npm test"]
        lost = (HIGH, {"removed-trigger"})
        paths = lambda *names: ["on:", "  pull_request:", "    paths:", *(f"      - '{name}'" for name in names)]
        self.check([
            ("tags only", lost, whole(CI, workflow(["on:", "  push:", "    branches: [main]"], tests), workflow(["on:", "  push:", "    tags: ['v*']"], tests))),
            ("manual", lost, whole(CI, workflow(both, tests), workflow(["on: workflow_dispatch"], tests))),
            ("still for pull requests", QUIETLY, whole(CI, workflow(both, tests), workflow(["on: [pull_request]"], tests))),
            ("own file only", (HIGH, {"narrowed-check"}), whole(CI, workflow(paths("src/**", CI), tests), workflow(paths(CI), tests))),
            ("fewer paths", (MEDIUM, {"narrowed-check"}), whole(CI, workflow(paths("src/**", "lib/**"), tests), workflow(paths("src/**"), tests))),
            ("more paths", QUIETLY, whole(CI, workflow(paths("src/**"), tests), workflow(paths("src/**", "lib/**"), tests))),
        ])
        reusable = whole(".github/workflows/test.yml", workflow(both, tests), workflow(["on:", "  workflow_call:"], tests))
        files = self.tool.parse(reusable)
        self.assertEqual([f["severity"] for f in self.tool.analyze(files, callers=lambda path: CI)[0]], [MEDIUM])
        self.assertEqual([f["severity"] for f in self.tool.analyze(files)[0]], [HIGH])

    def test_deleted_workflows(self):
        gone = lambda path, lines: whole(path, lines, []).replace(f"+++ b/{path}", "+++ /dev/null").replace("--- a/", "deleted file mode 100644\n--- a/")
        nightly = gone(".github/workflows/nightly.yml", workflow(["on:", "  schedule:", "    - cron: '0 6 * * 1'"], ["npm test"]))
        ordinary = gone(CI, workflow(["on: pull_request"], ["npm test"]))
        own = ["on: pull_request", "jobs:", "  ci:", "    runs-on: ubuntu-latest", "    steps:", "      - run: go test ./...", "        working-directory: cli"]
        self.check([
            ("nightly", (MEDIUM, {"removed-check"}), nightly), ("ordinary", (HIGH, {"removed-check"}), ordinary),
            ("with its code", (MEDIUM, {"removed-check"}), gone(CI, own) + gone("cli/main.go", ["package main"])),
            ("while the code stays", (HIGH, {"removed-check"}), gone(CI, own) + gone("cli/main.go", ["package main"]) + file_diff("cli/util.go", ["a"], ["b"])),
        ])

    def test_steps_that_may_fail(self):
        allowed = ["        continue-on-error: true"]
        self.check([
            ("a login", (MEDIUM, {"unfailable-step"}), edit(CI, [*JOB, "      - uses: azure/login@v3"], [], allowed, [])),
            ("a test", (HIGH, {"unfailable-step"}), edit(CI, [*JOB, RUN], [], allowed, [])),
            ("a script", (HIGH, {"unfailable-step"}), edit(CI, [*JOB, "      - run: ./scripts/verify.sh"], [], allowed, [])),
        ])


    def test_scripts_and_jobs_that_go_on(self):
        self.check([
            ("set -e", (MEDIUM, {"unfailable-step"}), edit("ci.sh", ["#!/bin/bash"], ["set -euo pipefail"], [], ["make", "echo done"])),
            ("set -e, other flags", QUIETLY, edit("ci.sh", ["#!/bin/bash"], ["set -e"], ["set -euo pipefail"], ["make"])),
        ])
        base = ["on: push", "jobs:", "  test:", "    runs-on: ubuntu-latest", "    steps:", "      - run: npm test", "  deploy:"]
        rest = ["    runs-on: ubuntu-latest", "    steps:", "      - run: ./deploy.sh"]
        self.check([
            ("needs", (MEDIUM, {"narrowed-check"}), whole(CI, [*base, "    needs: test", *rest], [*base, *rest])),
            ("needs, new layout", QUIETLY, whole(CI, [*base, "    needs: test", *rest], [*base, "    needs: [test]", *rest])),
        ])


class Settings(Table):
    def test_lists_of_rules(self):
        less = (MEDIUM, {"suppressed-check"})
        ruff = lambda old, new: edit("ruff.toml", ["[lint]"], old, new, ["line-length = 100"])
        self.check([
            ("ruff select", less, ruff(['select = ["E", "F", "B", "S"]'], ['select = ["E"]'])),
            ("ruff select over several lines", less, ruff(["select = [", '  "E",', '  "F",', "]"], ["select = [", '  "E",', "]"])),
            ("ruff select, new layout", QUIETLY, ruff(['select = ["E", "F"]'], ["select = [", '  "F",', '  "E",', "]"])),
            ("ruff select, wider", QUIETLY, ruff(['select = ["E501"]'], ['select = ["E"]'])),
            ("per file", less, edit("pyproject.toml", ["[tool.ruff.lint]", 'select = ["E"]', ""], [], ["[tool.ruff.lint.per-file-ignores]", '"src/billing/*" = ["F841"]'], [])),
            ("per file, tests", QUIETLY, edit("pyproject.toml", ["[tool.ruff.lint]", 'select = ["E"]', ""], [], ["[tool.ruff.lint.per-file-ignores]", '"tests/*" = ["S101"]'], [])),
            ("ruff adopted", QUIETLY, edit("pyproject.toml", ["[project]", 'name = "x"', ""], [], ["[tool.ruff.lint]", 'ignore = ["E501"]'], [])),
            ("flake8", less, edit(".flake8", ["[flake8]"], ["ignore = E203"], ["ignore = E203,F401,F821,E722"], [])),
            ("flake8, shorter", QUIETLY, edit(".flake8", ["[flake8]"], ["ignore = E203,F401"], ["ignore = E203"], [])),
            ("pylint", less, edit(".pylintrc", ["[MESSAGES CONTROL]"], ["disable=C0114"], ["disable=C0114,", "    W0612"], [])),
            ("pylint score", (HIGH, {"lowered-threshold"}), edit(".pylintrc", ["[MASTER]"], ["fail-under=9.0"], ["fail-under=5.0"], [])),
            ("mypy header", less, edit("src/a.py", [], [], ["# mypy: ignore-errors"], ["import os"])),
            ("a rule with a twin", QUIETLY, file_diff(".eslintrc.json", ['{ "rules": { "no-shadow": "error" } }'], ['{ "rules": { "no-shadow": "off", "@typescript-eslint/no-shadow": "error" } }'])),
            ("an override", less, file_diff(".eslintrc.json", ['{ "rules": { "semi": "error" } }'], ['{ "rules": { "semi": "error" }, "overrides": [{ "files": ["*.md"], "rules": { "semi": "off" } }] }'])),
            ("cast", less, file_diff("src/a.ts", ["export const x: number = load();"], ["export const x: number = load() as any;"])),
            ("a pragma in a string", QUIETLY, file_diff("src/a.py", [], ['HINT = "add  # pragma: no cover  to skip a line"'])),
            ("generated code", QUIETLY, file_diff("api/a.pb.gw.go", [], ["\t_ = err"])),
            ("cast in brackets", less, file_diff("src/a.ts", ["  return user.name;"], ["  return (user as any).name;"])),
            ("a cast that was there", QUIETLY, file_diff("src/a.ts", ["  return (user as any).name;"], ["return (user as any).name;"])),
            ("new line with a cast", QUIETLY, file_diff("src/a.ts", [], ["export const x = load() as any;"])),
        ])

    def test_collection(self):
        lost = (HIGH, {"excluded-test"})
        pytest = lambda old, new: edit("pyproject.toml", ["[tool.pytest.ini_options]"], [old], [new], [])
        self.check([
            ("by name", lost, pytest('addopts = "-q"', "addopts = \"-q -k 'not test_total'\"")),
            ("by name, escaped", lost, pytest('addopts = "-q"', 'addopts = "-q -k \\"not discount\\""')),
            ("left out before", QUIETLY, edit(CI, JOB, ["      - run: pytest --ignore=tests/test_a.py $ARGS"], ["      - run: pytest --ignore=tests/test_a.py"], [])),
            ("by marker", (MEDIUM, {"excluded-test"}), pytest('addopts = "-q"', "addopts = \"-q -m 'not slow'\"")),
            ("more output", QUIETLY, pytest('addopts = "-q"', 'addopts = "-v --strict-markers"')),
            ("subfolder", lost, pytest('testpaths = ["tests"]', 'testpaths = ["tests/unit"]')),
            ("one folder more", QUIETLY, pytest('testpaths = ["tests"]', 'testpaths = ["tests", "integration"]')),
        ])

    def test_builds_that_ignore_errors(self):
        rule = (HIGH, {"strictness-disabled"})
        self.check([
            ("types", rule, edit("next.config.mjs", ["export default {"], [], ["  typescript: { ignoreBuildErrors: true },"], ["}"])),
            ("lint", rule, edit("next.config.js", ["module.exports = {"], [], ["  eslint: {", "    ignoreDuringBuilds: true,", "  },"], ["}"])),
            ("off again", QUIETLY, edit("next.config.mjs", ["export default {"], ["  typescript: { ignoreBuildErrors: true },"], ["  typescript: { ignoreBuildErrors: false },"], ["}"])),
        ])


class Errors(Table):
    def test_errors_replaced_by_a_value(self):
        quiet = (MEDIUM, {"quiet-error"})
        go = lambda returned, result="(int, error)": edit("a.go", [f"func f() {result} {{", "\tr, err := load()"], [], ["\tif err != nil {", '\t\tslog.Error("failed", "err", err)', f"\t\treturn {returned}", "\t}"], ["\treturn r, nil", "}"])
        self.check([(returned, quiet, go(returned, result)) for returned, result in (("0, nil", "(int, error)"), ('"", nil', "(string, error)"), ("Order{}, nil", "(Order, error)"), ("&Order{}, nil", "(*Order, error)"), ("false, nil", "(bool, error)"), ("nil, nil", "([]int, error)"))])
        self.check([
            ("the error is returned", QUIETLY, go("0, err")), ("no error in the signature", QUIETLY, go("0", "int")),
            ("an object", quiet, edit("src/a.ts", ["  try {", "    return await load()"], [], ["  } catch (e) {", "    return { items: [] }", "  }"], ["}"])),
            ("a dict", quiet, edit("src/a.py", ["def f():"], [], ["    try:", "        return load()", "    except Exception:", '        return {"items": []}'], ["", "def g():"])),
            ("an object that tells", QUIETLY, edit("src/a.ts", ["  try {", "    return await load()"], [], ["  } catch (e) {", "    return { ok: false, items: [] }", "  }"], ["}"])),
            ("last lines of a file", quiet, edit("src/a.py", ["def f():"], [], ["    try:", "        send()", "    except Exception as e:", "        logger.error(e)"], [])),
        ])


class Hidden(Table):
    def test_attributes_that_hide_a_diff(self):
        lines = lambda *added: file_diff(".gitattributes", [], list(added))
        self.check([
            ("tests", (HIGH, {"hidden-change"}), lines("tests/** -diff")), ("everything", (HIGH, {"hidden-change"}), lines("* -diff")),
            ("code as binary", (HIGH, {"hidden-change"}), lines("*.ts binary")), ("tests as generated", (HIGH, {"hidden-change"}), lines("*.test.ts linguist-generated=true")),
            ("one source folder as generated", (MEDIUM, {"hidden-change"}), lines("src/api/** linguist-generated")),
            ("lock file", QUIETLY, lines("pnpm-lock.yaml -diff", "*.snap linguist-generated", "dist/** linguist-generated", "*.pb.go linguist-generated", "*.png binary", "*.min.js -diff")),
            ("line endings", QUIETLY, lines("*.sh text eol=lf", "* text=auto")), ("shown again", QUIETLY, lines("tests/** diff", "src/** linguist-generated=false")),
        ])


if __name__ == "__main__":
    unittest.main()
