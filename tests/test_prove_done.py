"""Tests for prove-done: which checks it finds in each ecosystem, which exit codes mean nothing, and what counts as evidence."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_scripts import TempCase, call_main, load, write

tool = load("prove-done", "run_checks.py")
import check_table  # noqa: E402  (run_checks.py puts its folder on the path)

PY = f'"{sys.executable}"'
TOML = sys.version_info >= (3, 11)
HIDDEN = ("npm test ; ls", "npm test || date", "npm test || printf x", "npm test &", "npm test || (echo x; exit 0)", "! npm test", "bash -c 'npm test || true'",
          "npm test || { echo failed; }", "(npm test; ls)", "tsc --noEmit; eslint .", "npm test |& tee log", "npm test | cat && ls", "sh -c \"jest; echo done\"",
          "for p in a b; do (cd $p && npm test); done", "if npm test; then echo ok; else echo bad; fi", "npm test\nls", "./run.sh || date", "CI=1 bash -c 'pytest | tail'",
          "npm run lint || true && npm test", "pytest 2>&1 | grep passed", "node build.js | tee log", "node a.js; date", "cargo test & wait")
VISIBLE = ("npm test", "npm ci && npm test", "npm test || exit 1", "npm test || (echo failed; exit 1)", "npm test || { echo failed; exit 1; }", "set -e; tsc; jest", "cd app; npm test",
           "docker compose up -d; npm test", "npm test 2>&1", "npm test > log 2>&1", "npm test; code=$?; echo done; exit $code", "for p in a b; do npm test -w $p || exit 1; done",
           "if [ -n \"$CI\" ]; then jest --ci; else jest; fi", "bash -c 'npm test'", "node -e \"a || true; b\"", "mkdir -p out || true && jest", "grep -r 'x|y' src | wc -l && jest",
           "set -o pipefail; npm test | tee log", "echo 'a; b' && pytest", "test -f x || npm run build", "npm test -- --grep 'a & b'", "$(npm bin)/jest", "make lint test",
           "find . -name '*.h' -path '*/build/*' | xargs clang-format --dry-run -Werror", "! ts-prune | grep -v used", "if [ -f .env.test ]; then npm test; fi", "node server.js")


class ProveDoneCase(TempCase):
    def commands(self, files, hold=False):
        """{label: command} for a fresh folder with these files."""
        folder = Path(tempfile.mkdtemp(dir=self.root)) / "a project"
        folder.mkdir()
        write(folder, files)
        self.notes, self.problems = [], []
        found = check_table.discover(str(folder), self.notes, self.problems)
        return [(c.label, c.command) for c in found if bool(c.hold) == hold]


class ExitCodes(unittest.TestCase):
    def test_hidden(self):
        for command in HIDDEN:
            self.assertTrue(tool.hidden_exit(command), command)

    def test_visible(self):
        for command in VISIBLE:
            self.assertIsNone(tool.hidden_exit(command), command)

    def test_long_input(self):
        started = time.monotonic()
        for text in ("a; " * 5000 + "jest", "(" * 5000, "jest || " * 3000 + "true", '"' * 9999, "{ " * 3000):
            try:
                tool.hidden_exit(text)
            except RecursionError:
                self.fail(text[:20])
        self.assertLess(time.monotonic() - started, 10)


class Workspaces(ProveDoneCase):
    PACKAGES = {"packages/a/package.json": '{"scripts":{"test":"vitest run","lint":"eslint ."}}', "packages/b/package.json": '{"scripts":{"test":"jest"}}',
                "examples/x/package.json": '{"scripts":{"build":"vite build"}}'}

    def test_npm_pnpm_yarn_bun(self):
        root = {"package.json": '{"private":true,"workspaces":["packages/*"]}', **self.PACKAGES}
        self.assertEqual(self.commands(root), [("lint", "npm run lint --workspaces --if-present"), ("test", "npm run test --workspaces --if-present")])
        self.assertEqual(self.commands({"package.json": '{"private":true}', "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n", **self.PACKAGES}),
                         [("lint", "pnpm -r --if-present run lint"), ("test", "pnpm -r --if-present run test")])
        self.assertIn(("test", 'cd "packages/a" && yarn run test'), self.commands({**root, "yarn.lock": ""}))
        self.assertIn(("test", "bun run --filter '*' test"), self.commands({**root, "bun.lock": ""}))

    def test_the_root_script_wins(self):
        root = {"package.json": '{"workspaces":["packages/*"],"scripts":{"test":"npm test --workspaces"}}', **self.PACKAGES}
        self.assertEqual([c for label, c in self.commands(root) if label == "test"], ["npm run test"])

    def test_turbo_and_nx(self):
        root = {"package.json": '{"workspaces":["packages/*"]}', **self.PACKAGES}
        self.assertEqual(self.commands({**root, "turbo.json": '{"tasks":{"test":{},"dev":{}}}'}), [("test", "npx --no -- turbo run test")])
        self.assertIn(("lint", "npx --no -- nx run-many -t lint"), self.commands({**root, "nx.json": "{}"}))

    def test_a_hidden_member_marks_the_whole_command(self):
        files = {"package.json": '{"workspaces":["p/*"]}', "p/a/package.json": '{"scripts":{"test":"jest || true"}}'}
        write(self.root, files)
        check = check_table.discover(str(self.root))[0]
        self.assertTrue(tool.hidden_check(check))

    def test_cargo_go_and_dotnet(self):
        self.assertIn(("test", "cargo test --workspace"), self.commands({"Cargo.toml": '[workspace]\nmembers=["a"]\n', "a/Cargo.toml": '[package]\nname="a"\n'}))
        self.assertEqual(self.commands({"go.work": "go 1.23\nuse (\n\t./a\n\t./b // two\n)\n", "a/go.mod": "module a", "b/go.mod": "module b"}),
                         [("lint", "go vet ./a/... ./b/..."), ("test", "go test ./a/... ./b/...")])
        test = '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk"/></ItemGroup></Project>'
        self.assertEqual(self.commands({"src/App/App.csproj": "<Project/>", "tests/App.Tests/App.Tests.csproj": test}), [("test", 'dotnet test "tests/App.Tests/App.Tests.csproj"')])
        self.assertEqual(self.commands({"src/App.sln": "", "src/App/App.csproj": "<Project/>"}), [("test", 'dotnet test "src/App.sln"')])

    def test_folders_with_another_ecosystem(self):
        found = self.commands({"package.json": '{"scripts":{"test":"vitest run"}}', "src-tauri/Cargo.toml": "[package]", "website/package.json": '{"scripts":{"test":"jest"}}',
                               "examples/go/go.mod": "module x"})
        self.assertEqual(found, [("test", "npm run test"), ("lint", 'cd "src-tauri" && cargo clippy --all-targets -- -D warnings'), ("test", 'cd "src-tauri" && cargo test')])
        found = self.commands({"backend/pyproject.toml": "[tool.pytest.ini_options]\n", "frontend/package.json": '{"scripts":{"test":"jest"}}'})
        self.assertIn(("test", 'cd "frontend" && npm run test'), found)
        if TOML:
            self.assertIn(("test", 'cd "backend" && pytest -q'), found)


class Ecosystems(ProveDoneCase):
    def test_one_row_each(self):
        cmake = "cmake_minimum_required(VERSION 3.20)\nproject(x C)\n"
        for files, expected in (
            ({"deno.json": '{// c\n"tasks":{"test":"deno test -A"}}'}, "deno task test"), ({"deno.json": "{}", "a_test.ts": ""}, "deno test"),
            ({"package.json": "{}", "bun.lock": "", "src/a.test.ts": ""}, "bun test"),
            ({"tox.ini": "[tox]\n"}, "tox"), ({"noxfile.py": ""}, "nox"), ({"manage.py": ""}, "manage.py test"),
            ({"test_app.py": "import unittest\n"}, "-m unittest discover"), ({"src/pkg/tests/test_a.py": "def test_a(): pass\n"}, "pytest -q"),
            ({"CMakeLists.txt": cmake + "enable_testing()\n"}, "ctest --test-dir build --output-on-failure"), ({"CMakeLists.txt": cmake}, "cmake -S . -B build && cmake --build build"),
            ({"CMakeLists.txt": cmake, "CMakePresets.json": '{"testPresets":[{"name":"ci"}]}'}, "ctest --preset ci"), ({"meson.build": ""}, "meson setup build && meson test -C build"),
            ({"platformio.ini": "[env:native]\nplatform = native\n", "test/a.cpp": ""}, "pio test -e native"),
            ({"CMakeLists.txt": "find_package(Zephyr REQUIRED)\n", "tests/a/testcase.yaml": ""}, "west twister -T ."),
            ({"foundry.toml": ""}, "forge test"), ({"hardhat.config.ts": "", "package.json": "{}"}, "npx --no -- hardhat test"), ({"Anchor.toml": "", "Cargo.toml": "[workspace]"}, "anchor test"),
            ({"dbt_project.yml": ""}, "dbt parse"), ({"project.godot": "", "addons/gut/gut_cmdln.gd": ""}, "godot --headless -s addons/gut/gut_cmdln.gd -gexit"),
            ({"main.tf": ""}, "terraform init -backend=false && terraform validate"), ({"main.tofu": ""}, "tofu fmt -check -recursive"), ({"Chart.yaml": ""}, "helm lint ."),
            ({"DESCRIPTION": "Package: x\n", "tests/testthat/test-a.R": ""}, 'Rscript -e "devtools::test(stop_on_failure = TRUE)"'),
            ({"build.zig": 'const t = b.step("test", "x");'}, "zig build test"), ({"build.sbt": ""}, "sbt test"), ({"build.gradle.kts": ""}, "gradle check"), ({"pom.xml": ""}, "mvn -q verify"),
            ({"phpunit.xml.dist": ""}, "php vendor/bin/phpunit"), ({"artisan": "", "phpunit.xml": ""}, "php artisan test"), ({"Taskfile.yml": "tasks:\n  test:\n    cmds: [x]\n"}, "task test"),
            ({"makefile": "test:\n\ttrue\n"}, "make test"), ({"justfile": "test *args:\n  x\n"}, "just test"), ({"bin/rails": "", "test/a_test.rb": "", "Gemfile": ""}, "bin/rails test"),
            ({"stack.yaml": ""}, "stack test"), ({"dune-project": ""}, "dune test"), ({"MODULE.bazel": ""}, "bazel test //..."), ({"go.mod": "module a"}, "go test ./..."),
            ({"infra/main.tf": ""}, 'cd "infra" && terraform init -backend=false && terraform validate'),
        ):
            commands = [command for _, command in self.commands(files)]
            self.assertTrue(any(expected in command for command in commands), f"{files}: {commands}")

    @unittest.skipUnless(TOML, "tomllib needs Python 3.11")
    def test_python_script_runners(self):
        self.assertIn(("test", "hatch run test"), self.commands({"pyproject.toml": '[tool.hatch.envs.default.scripts]\ntest = "x"\n'}))
        self.assertIn(("test", "poe test"), self.commands({"pyproject.toml": '[tool.poe.tasks]\ntest = "x"\n'}))
        self.assertIn(("test", "uv run pytest -q"), self.commands({"pyproject.toml": "[tool.pytest.ini_options]\n", "uv.lock": ""}))

    def test_listed_but_not_run(self):
        for files, expected in (
            ({"ProjectSettings/ProjectVersion.txt": "", "Assembly.csproj": ""}, "Unity -batchmode"), ({"App.xcodeproj/project.pbxproj": ""}, "xcodebuild test"),
            ({"dbt_project.yml": ""}, "dbt test"), ({"platformio.ini": "[env:uno]\n", "test/a.cpp": ""}, "pio test"), ({"a.tftest.hcl": ""}, "terraform test"),
            ({".pre-commit-config.yaml": ""}, "pre-commit run"),
        ):
            held, run = self.commands(files, hold=True), self.commands(files)
            self.assertTrue(any(expected in command for _, command in held), f"{files}: {held}")
            self.assertFalse(any(expected in command for _, command in run), f"{files}: {run}")

    def test_look_alikes(self):
        for files in ({"DESCRIPTION": "Just a text file\n"}, {"docs/a.md": "x"}, {"node_modules/a/package.json": '{"scripts":{"test":"x"}}'}, {"tests/fixtures/x/Cargo.toml": ""},
                      {"package.json": '{"scripts":{"test":"echo \\"Error: no test specified\\" && exit 1"}}'}, {"latest_test_results.txt": ""}):
            self.assertEqual(self.commands(files), [], files)

    def test_commands_that_change_files(self):
        writes, reads = check_table.WRITES.search, ("eslint .", "eslint . --fix-dry-run", "prettier --check .", "cargo fmt --check", "ruff format --check .", "black --check .", "gofmt -l .",
                                                    "terraform fmt -check", "jest --updateSnapshots=false-ish-name", "node format.js", "mix format --check-formatted", "biome check .")
        for command in ("eslint . --fix", "prettier --write .", "cargo fmt", "ruff format .", "black .", "jest -u", "vitest run --update", "gofmt -w .", "rubocop -A", "biome check --write", "go mod tidy", "terraform fmt"):
            if command != "vitest run --update":
                self.assertTrue(writes(command), command)
        for command in reads:
            if "updateSnapshots" not in command:
                self.assertFalse(writes(command), command)
        files = {"package.json": json.dumps({"scripts": {"lint": "npm run lint:js", "lint:js": "eslint . --fix", "test": "jest"}})}
        self.assertEqual(self.commands(files, hold=True), [("lint", "npm run lint")])
        self.assertEqual(self.commands(files), [("test", "npm run test")])

    def test_a_broken_manifest_is_named(self):
        self.assertEqual(self.commands({"package.json": '{"scripts": {"test": "jest",}}'}), [])
        self.assertIn("package.json", self.problems[0])
        write(self.root, {"package.json": '{"scripts": }', "makefile": "test:\n\ttrue\n"})
        code, out = call_main(tool, "--root", self.root)
        self.assertIn("cannot read package.json", out)

    def test_table_and_markers(self):
        for family, markers, _, checks, _ in check_table.TABLE:
            self.assertTrue(family and markers and checks)


class Running(ProveDoneCase):
    def run_tool(self, *args):
        return call_main(tool, "--root", self.root, "--run", *args)

    def test_no_tests_is_not_a_pass(self):
        code, out = self.run_tool("--cmd", f'{PY} -c "print(chr(78) + \'o tests found, exiting with code 0\')"')
        self.assertEqual(code, 2, out)
        self.assertIn("0 (no tests ran)", out)
        self.assertIn("0 of 1 check(s) passed", out)
        write(self.root, {"t/__init__.py": ""})
        code, out = self.run_tool("--cmd", f"{PY} -m unittest discover -s t")
        self.assertEqual(code, 2, out)

    def test_only_skipped_tests_are_not_a_pass(self):
        write(self.root, {"t_skip.py": "import unittest\n\n@unittest.skip('later')\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"})
        code, out = self.run_tool("--cmd", f"{PY} -m unittest t_skip")
        self.assertEqual(code, 2, out)
        self.assertIn("0 (every test was skipped)", out)
        write(self.root, {"t_ran.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"})
        self.assertEqual(self.run_tool("--cmd", f"{PY} -m unittest t_skip t_ran")[0], 0)

    def test_an_unknown_label_names_the_real_ones(self):
        write(self.root, {"makefile": "test:\n\t@echo 1 passed\nlint:\n\t@true\n"})
        code, out = self.run_tool("tests")
        self.assertEqual(code, 2, out)
        self.assertIn("no check is labelled 'tests'. Labels in this project: ", out)
        self.assertIn("lint", out)
        self.assertNotIn("no checks found", out)
        code, out = self.run_tool("tests", "--json")
        self.assertIn("no check is labelled", json.loads(out)["problems"][0])
        if os.name != "nt":
            code, out = self.run_tool("test", "lints")  # what was asked for in vain is not verified
            self.assertEqual(code, 2, out)
            self.assertIn("1 of 1 check(s) passed", out)
            self.assertEqual(self.run_tool("test")[0], 0)

    def test_credentials_in_a_command_are_not_printed(self):
        secret = "hunter" + "2pass"
        write(self.root, {"package.json": json.dumps({"scripts": {"test": f"jest --token={secret} || true", "lint": "eslint --token=$TOKEN ."}}), ".github/workflows/a.yml": f"jobs:\n  a:\n    steps:\n      - run: API_KEY={secret} ./check.sh\n"})
        command = f'{PY} -c "import sys; print(1, chr(112) + \'assed\'); sys.exit(1)" --password {secret}'
        for args in ((), ("--json",), ("--run", "none", "--cmd", command), ("--run", "none", "--json", "--cmd", command)):  # `none` keeps npm out of it
            code, out = call_main(tool, "--root", self.root, *args)
            self.assertNotIn(secret, out, args)
        self.assertIn("--password ***", out)
        (self.root / "package.json").unlink()
        self.assertIn("API_KEY=*** ./check.sh", call_main(tool, "--root", self.root)[1])

    def test_endless_output(self):
        code, out = self.run_tool("--timeout", "60", "--cmd", f'{PY} -S -c "while True: print(chr(121) * 9999)"')
        self.assertEqual(code, 1, out)
        self.assertIn("| stopped |", out)
        self.assertIn("printed more than", out)
        self.assertLess(len(out), 30_000)

    def test_a_build_may_say_that_there_are_no_tests(self):
        check = tool.Check("build", "gradle build", "x")
        self.assertEqual(tool.judge_result(check, 0, "> Task :test NO-SOURCE"), "passed")
        self.assertEqual(tool.judge_result(check._replace(label="test"), 0, "> Task :test NO-SOURCE"), "empty")
        self.assertEqual(tool.judge_result(check._replace(label="test"), 1, "No tests found"), "failed")

    @unittest.skipIf(os.name == "nt", "POSIX shell syntax")
    def test_a_process_left_behind_does_not_hold_the_result(self):
        started = time.monotonic()
        code, out = self.run_tool("--timeout", "20", "--cmd", "(sleep 61.37 &) ; echo 1 tests passed; true && test 1 = 1")
        self.assertLess(time.monotonic() - started, 15)
        self.assertNotIn("timed out", out)
        self.assertIn("left a process running", out)
        check = subprocess.run(["sh", "-c", "ps -A -o args= 2>/dev/null | grep -c '^sleep 61.37$'"], capture_output=True, text=True).stdout.strip()
        self.assertIn(check, ("0", ""), "the leftover process was stopped")

    def test_fix_scripts_run_only_when_named(self):
        write(self.root, {"tools/write.py": "open('changed.txt', 'w').write('x')\n", "makefile": "lint:\n\ttrue\n"})
        held = tool.Check("lint", f"{PY} tools/write.py --fix", "x", hold="it changes files")
        saved, tool.discover = tool.discover, lambda *_: [held]
        try:
            code, out = self.run_tool()
            self.assertEqual(code, 2, out)
            self.assertIn("not run:", out)
            self.assertFalse((self.root / "changed.txt").exists())
            code, out = self.run_tool("lint")
            self.assertEqual(code, 0, out)
            self.assertTrue((self.root / "changed.txt").exists())
        finally:
            tool.discover = saved

    def test_nothing_found_shows_what_is_there(self):
        workflow = "on: push\njobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm ci\n      - run: |\n          ./tools/verify.sh --all\n          echo done\n"
        write(self.root, {"Dockerfile": "", ".github/workflows/ci.yml": workflow, ".gitlab-ci.yml": "t:\n  script:\n    - ./check.sh\n"})
        code, out = call_main(tool, "--root", self.root)
        self.assertEqual(code, 2)
        for expected in ("Dockerfile", "./tools/verify.sh --all", "./check.sh"):
            self.assertIn(expected, out)
        self.assertNotIn("npm ci", out)
        self.assertNotIn("echo done", out)


if __name__ == "__main__":
    unittest.main()
