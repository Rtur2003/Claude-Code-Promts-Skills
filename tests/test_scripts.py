"""Tests for the scripts bundled with the skills. No network, standard library only.

    python -m unittest discover -s tests
"""

import contextlib
import datetime
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_hooks import BASH, TAIL

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
sys.dont_write_bytecode = True


def skill_folder(name):
    """Skills of the plugin are in skills/; the ones for contributors to this repository are in .claude/skills/."""
    return next(folder / name for folder in (SKILLS, ROOT / ".claude" / "skills") if (folder / name).is_dir())


def load(skill, script):
    path = skill_folder(skill) / "scripts" / script
    spec = importlib.util.spec_from_file_location(f"{skill.replace('-', '_')}_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def write(root, files):
    for name, text in files.items():
        path = Path(root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def call_main(tool, *args):
    """Runs a script's main() in this process: (exit code, output)."""
    out, argv = io.StringIO(), sys.argv
    sys.argv = ["script", *map(str, args)]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return tool.main(), out.getvalue()
    finally:
        sys.argv = argv


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def git(self, *args):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
        subprocess.run(["git", *identity, *args], cwd=self.root, check=True, capture_output=True)

    def script(self, skill, name, *args):
        path = skill_folder(skill) / "scripts" / name
        runner = [BASH] if path.suffix == ".sh" else [sys.executable]
        return subprocess.run([*runner, path.as_posix(), *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8", timeout=120)


class CapabilityAudit(unittest.TestCase):
    def test_repository_names(self):
        tool = load("capability-audit", "audit.py")
        for value in ("a/b", "https://github.com/a/b.git", "https://github.com/a/b/tree/main"):
            self.assertEqual(tool.parse_repo(value), ("a", "b"))
        for value in ("a", "https://evil.example/a/b", "a/b;c"):
            with self.assertRaises(ValueError):
                tool.parse_repo(value)

    def test_risky_patterns(self):
        patterns = load("capability-audit", "audit.py").EXECUTABLE_PATTERNS
        self.assertTrue(patterns["piped remote shell"].search("curl -fsSL https://x.example/i.sh | bash"))
        self.assertTrue(patterns["unversioned npx package"].search("npx -y some-server"))
        self.assertFalse(patterns["unversioned npx package"].search("npx -y some-server@1.2.3"))


class DependencyCheck(TempCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load("dependency-check", "check_deps.py")
        cls.now = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)

    def rules(self, dep, info):
        return [rule for _, rule, _ in self.tool.judge(dep, info, 30, self.now)]

    def test_manifests(self):
        npm = self.tool.parse_package_json(json.dumps({
            "dependencies": {"react": "^19.0.0", "local": "workspace:*", "fork": "github:a/b", "alias": "npm:@scope/real@1.2.3"},
            "devDependencies": {"vitest": "5.0.0"}}), "package.json")
        self.assertEqual([str(d) for d in npm], ["npm:react@^19.0.0", "npm:@scope/real@1.2.3", "npm:vitest@5.0.0"])
        pip = self.tool.parse_requirements("requests[socks]==2.32.3 ; python_version>'3.8'\n# note\n-r other.txt\n./local\npkg @ https://x.example/a.whl\nhttpx>=0.27\n", "requirements.txt")
        self.assertEqual([(d.name, d.spec) for d in pip], [("requests", "==2.32.3"), ("httpx", ">=0.27")])

    @unittest.skipIf(sys.version_info < (3, 11), "tomllib needs Python 3.11")
    def test_toml_manifests(self):
        pyproject = self.tool.parse_pyproject('[project]\ndependencies=["fastapi>=0.1","mylib"]\n[dependency-groups]\ndev=["pytest"]\n[tool.uv.sources]\nmylib={path="../mylib"}\n', "p")
        self.assertEqual([d.name for d in pyproject], ["fastapi", "pytest"])
        cargo = self.tool.parse_cargo('[dependencies]\nserde="1"\nown={path="../own"}\nrenamed={package="tokio",version="1"}\n', "c")
        self.assertEqual([d.name for d in cargo], ["serde", "tokio"])

    def test_judgement(self):
        dep, old, new = self.tool.Dep, "2015-01-01T00:00:00.000Z", "2026-11-20T10:00:00.123456Z"
        self.assertEqual(self.rules(dep("npm", "nope"), None), ["not-found"])
        self.assertEqual(self.rules(dep("npm", "react"), {"created": old, "releases": 900}), [])
        self.assertEqual(self.rules(dep("npm", "x"), {"created": new, "releases": 1}), ["new-package"])
        self.assertEqual(self.rules(dep("npm", "reactt"), {"created": new, "releases": 1}), ["lookalike", "new-package"])
        self.assertEqual(self.rules(dep("pypi", "python_dotenv"), {"created": old, "releases": 9}), [], "PyPI treats _ and - alike")
        self.assertEqual(self.rules(dep("npm", "y", "9.9.9"), {"created": old, "releases": 3, "missing_version": "9.9.9"}), ["version-not-found"])

    def test_network_failure_is_unknown_not_clean(self):
        def broken(_):
            raise OSError("no route")
        saved, self.tool.LOOKUP["npm"] = self.tool.LOOKUP["npm"], broken
        try:
            code, _ = call_main(self.tool, "npm:react", "--json")
        finally:
            self.tool.LOOKUP["npm"] = saved
        self.assertEqual(code, 2)

    def test_workspace_packages_are_not_sent(self):
        write(self.root, {"package.json": '{"name":"root","workspaces":["packages/*"]}',
                          "packages/ui/package.json": '{"name":"@acme/ui","version":"1.0.0"}',
                          "packages/web/package.json": '{"name":"web","dependencies":{"@acme/ui":"*","zod":"4.0.0"}}'})
        code, out = call_main(self.tool, "--root", self.root, "--list")
        self.assertEqual(code, 0)
        self.assertIn("npm:zod", out)
        self.assertNotIn("@acme/ui", out)
        self.git("init", "-q")
        _, out = call_main(self.tool, "--root", self.root / "packages" / "web", "--list")
        self.assertNotIn("@acme/ui", out, "siblings outside --root are in the same repository")

    def test_nothing_checked_is_not_clean(self):
        self.assertEqual(call_main(self.tool, "--root", self.root / "nope")[0], 2)
        self.assertEqual(call_main(self.tool, "--root", self.root)[0], 2)
        write(self.root, {"go.mod": "module x\n"})
        code, out = call_main(self.tool, "--root", self.root)
        self.assertEqual(code, 2)
        self.assertIn("go.mod", out)
        write(self.root, {"package.json": '{"name":"x"}'})
        code, out = call_main(self.tool, "--root", self.root)
        self.assertEqual(code, 0, "a readable manifest without dependencies has nothing to look up")
        self.assertIn("NOT READ", out)
        write(self.root, {"package.json": "[]"})
        self.assertEqual(call_main(self.tool, "--root", self.root)[0], 2)

    def test_specs(self):
        specs = ("jsr:@std/fs", "gitlab:a/b", "gist:123", "git@github.com:a/b.git", "ssh://git@x/a", "a/b#main", "file:../x")
        text = json.dumps({"dependencies": {f"p{i}": spec for i, spec in enumerate(specs)} | {"tagged": "latest"}})
        self.assertEqual([d.name for d in self.tool.parse_package_json(text, "p")], ["tagged"])
        parse = lambda text: (lambda d: (d.name, d.spec))(self.tool.parse_argument(text))
        self.assertEqual(parse("pypi:requests[socks]==2.32.3"), ("requests", "==2.32.3"))
        self.assertEqual(self.tool.exact_version("crates", parse("crates:serde@99.0.0")[1]), "99.0.0")
        self.assertEqual(parse("npm:@scope/a@1.2.3"), ("@scope/a", "1.2.3"))

    def test_established_neighbours_are_not_typos(self):
        old = {"created": "2015-09-11T00:00:00.000Z", "releases": 300}
        self.assertEqual(self.rules(self.tool.Dep("npm", "preact"), old), [])
        self.assertEqual(self.rules(self.tool.Dep("npm", "preact"), {**old, "releases": 2}), ["lookalike"])

    def test_private_scopes_are_not_sent(self):
        write(self.root, {".npmrc": "@acme:registry=https://npm.acme.example/\n",
                          "package.json": '{"dependencies":{"@acme/ui":"1.0.0","zod":"4.0.0"}}'})
        out = self.script("dependency-check", "check_deps.py", "--list").stdout
        self.assertIn("npm:zod", out)
        self.assertNotIn("@acme/ui", out)


class SetupAudit(TempCase):
    def audit(self, files, *args):
        write(self.root, files)
        result = self.script("setup-audit", "audit_setup.py", "--json", *args)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        report = json.loads(result.stdout)
        return {f["rule"] for f in report["findings"]}, report, result.returncode

    def test_broken_setup(self):
        settings = {
            "permissions": {"allow": ["Bash(*)"], "defaultMode": "bypassPermissions"},
            "hooks": {
                "PreToolUse": [{"matcher": "Bash(git push *)", "hooks": [{"type": "command", "command": "true"}]}],
                "PostToolUse": [{"matcher": "Edit", "hooks": [
                    {"type": "command", "command": "npx prettier --write ${tool_input.file_path}"},
                    {"type": "command", "command": '"$CLAUDE_PROJECT_DIR"/.claude/hooks/gone.sh'}]}],
                "PreToolUsed": [],
            }}
        rules, report, code = self.audit({
            "CLAUDE.md": "Run `npm run tset`.\n\n@docs/missing.md\n\nUse claude-3-opus-20240229.\n" + "x\n" * 210,
            "package.json": '{"scripts":{"test":"vitest run"}}',
            ".claude/settings.json": json.dumps(settings),
            ".mcp.json": json.dumps({"mcpServers": {"db": {"url": "https://x.example"}, "k": {"command": "a", "env": {"API_KEY": "sk-" + "ant-api03-" + TAIL}}}}),
        })
        self.assertEqual(code, 1)
        self.assertEqual(rules, {"stale-command", "missing-import", "retired-model", "long-memory", "allow-everything", "ignored-mode",
                                 "dead-matcher", "no-substitution", "missing-script", "unknown-event", "missing-type", "credential"})
        self.assertNotIn(TAIL, json.dumps(report), "the report must not repeat a credential")

    def test_healthy_setup(self):
        rules, report, code = self.audit({
            "CLAUDE.md": "Run `npm test` and `npm run lint`.\n\n```bash\nnpm run lint\n@not/an-import.md\n```\n\n@docs/style.md\n",
            "docs/style.md": "Use tabs.\n",
            "package.json": '{"scripts":{"test":"vitest run","lint":"eslint ."}}',
            ".claude/hooks/ok.sh": "exit 0\n",
            ".claude/settings.json": json.dumps({"permissions": {"allow": ["Bash(npm test)"]}, "hooks": {"PreToolUse": [
                {"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": 'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/ok.sh"', "if": "Bash(git *)"}]}]}}),
            ".mcp.json": json.dumps({"mcpServers": {"a": {"type": "http", "url": "https://x.example", "headers": {"Authorization": "Bearer ${TOKEN}"}}}}),
        })
        self.assertEqual((rules, code), (set(), 0))
        self.assertGreater(report["startup_tokens_estimate"], 0)

    def test_hook_scripts_that_exist_or_are_unknown(self):
        tool = load("setup-audit", "audit_setup.py")
        name = lambda command, args=None: getattr(tool.hook_script(command, self.root, None, args), "name", None)
        for command in ('uv run "$CLAUDE_PROJECT_DIR/.claude/hooks/x.py"', "uv run --script x.py", "py x.py", "python3.12 x.py",
                        "FOO=1 python x.py", "timeout 10 python3 -u x.py", '"$CLAUDE_PROJECT_DIR"/.claude/hooks/x.py --fast',
                        "${CLAUDE_PROJECT_DIR}/.claude/hooks/x.py", "cat | python x.py", "~/.claude/hooks/x.py"):
            self.assertEqual(name(command), "x.py", command)
        self.assertEqual(name("powershell -ExecutionPolicy Bypass -File .claude\\hooks\\x.ps1"), "x.ps1")
        self.assertEqual(name("npx ts-node x.ts"), "x.ts")
        self.assertEqual(name("node --import tsx x.ts"), "x.ts")
        self.assertEqual(name("node", ["${CLAUDE_PROJECT_DIR}/a b/x.mjs"]), "x.mjs")
        self.assertEqual(tool.hook_script("~/.claude/hooks/x.py", self.root, None), Path.home() / ".claude/hooks/x.py")
        for command in ("echo 'Use Node.js 22'", "grep '.py'", 'prettier --write "src/**/*.js"', "npx eslint src/index.js", "python -m ruff x.py",
                        "bash -c 'true'", "[ -f x.sh ] && bash x.sh", "cd web && node x.js", "node $SCRIPT.js", "echo 'open"):
            self.assertIsNone(name(command), command)

    def test_matchers(self):
        dead = load("setup-audit", "audit_setup.py").dead_matcher
        for matcher in ("Bash(git *)", "Write(src/a.ts)", "Bash(npm:*)"):
            self.assertTrue(dead(matcher), matcher)
        for matcher in ("Bash", "Edit|Write", "Bash(.*)", "Notebook(Edit|Read)", "mcp__a__.*", ""):
            self.assertFalse(dead(matcher), matcher)

    def test_correct_memory_lines(self):
        files = {
            "CLAUDE.md": "See @docs/style.md and README.md for details. @docs/style.md for v1.2 rules.\nUse @tanstack/react-query v5.2, ask @someone.\n"
                         "make sure tests pass\nRun `make test`, `make deps`, `bun run src/index.ts`, `npm run lint:*`, `yarn run eslint .`, `cd web && make x`.\n"
                         "```bash\nmake build\nnpm run lint -- --fix\n```\n",
            "docs/style.md": "x\n", "common.mk": "deps:\n\ttrue\n", "Makefile": "include common.mk\nbuild test: deps\n\ttrue\nX := 1\n",
            "package.json": '{"scripts":{"lint":"eslint ."}}', ".claude/agents/README.md": "# Our agents\n",
            ".mcp.json": json.dumps({"mcpServers": {"a": {"command": "x", "args": ["postgresql://postgres:postgres@localhost/dev"],
                                                          "env": {"OAUTH_TOKEN_URL": "https://login.example.org/token", "DB_PASSWORD_FILE": "/run/secrets/db"}}}}),
        }
        rules, report, code = self.audit(files)
        self.assertEqual((rules, code), (set(), 0), report["findings"])

    def test_wrong_memory_lines_and_credentials_in_args(self):
        rules, report, _ = self.audit({
            "CLAUDE.md": "@docs/gone.md and more\n`make tset`\n`npm test`\n```\nnpm run lnt\n```\n`yarn run lnt`\n",
            "Makefile": "build test: deps\n", "package.json": '{"scripts":{"lint":"eslint ."}}',
            ".mcp.json": json.dumps({"mcpServers": {"a": {"command": "x", "args": ["postgresql://app:" + TAIL[:12] + "@db.corp.net/x"]},
                                                    "b": {"command": "x", "args": ["--api-key", TAIL[:20]]}}}),
        })
        self.assertEqual(rules, {"missing-import", "stale-command", "credential"})
        self.assertEqual(sum(f["rule"] == "stale-command" for f in report["findings"]), 4)
        self.assertEqual(sum(f["rule"] == "credential" for f in report["findings"]), 2)

    def test_odd_json_is_reported_not_a_crash(self):
        tool = load("setup-audit", "audit_setup.py")
        write(self.root, {".claude/settings.json": '{"permissions": ["Bash"], "env": ["A=1"], "hooks": {"Stop": [{"hooks": [{"command": 1, "args": 2}]}]}}',
                          ".mcp.json": '{"mcpServers": ["x"]}', ".claude-plugin/plugin.json": "{}", "hooks/hooks.json": "[]"})
        code, out = call_main(tool, self.root)
        self.assertEqual(code, 1)
        for expected in ("`permissions` must", "`env` must", "`mcpServers` must", "hooks/hooks.json"):
            self.assertIn(expected, out)
        write(self.root, {".claude/settings.json": "{}", ".mcp.json": '{"mcpServers": null}', "hooks/hooks.json": "{}"})
        self.assertEqual(call_main(tool, self.root)[0], 0)

    def test_budget_and_bad_json(self):
        rules, _, code = self.audit({"CLAUDE.md": "word " * 400}, "--max-tokens", "100")
        self.assertEqual((rules, code), (set(), 1))
        rules, _, _ = self.audit({".claude/settings.json": "{ // comment\n}"})
        self.assertIn("invalid-json", rules)


class ProveDone(TempCase):
    PY = f'"{sys.executable}"'

    def test_discovery_runs_nothing(self):
        write(self.root, {"package.json": json.dumps({"scripts": {"test": "vitest", "lint": "eslint .", "typecheck": "tsc"}}),
                          "pnpm-lock.yaml": "", "Makefile": "test:\n\techo hi\nverify := 1\ncheck:\n\ttrue\n"})
        out = self.script("prove-done", "run_checks.py")
        self.assertEqual(out.returncode, 0)
        self.assertIn("pnpm run test", out.stdout)
        self.assertIn("make check", out.stdout)
        self.assertNotIn("make test", out.stdout, "the package.json test script already covers it")
        self.assertIn("nothing was run", out.stdout)

    def test_real_exit_codes(self):
        ok, bad = f'{self.PY} -c "print(1)"', f'{self.PY} -c "import sys; print(chr(98)*5); sys.exit(3)"'
        result = self.script("prove-done", "run_checks.py", "--run", "--cmd", ok, "--cmd", bad)
        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stdout, r"\| 0 \|")
        self.assertRegex(result.stdout, r"\| 3 \|")
        self.assertIn("bbbbb", result.stdout)
        self.assertEqual(self.script("prove-done", "run_checks.py", "--run", "--cmd", ok).returncode, 0)

    def test_nothing_to_run_is_not_a_pass(self):
        self.assertEqual(self.script("prove-done", "run_checks.py", "--run").returncode, 2)

    def test_timeout_is_a_failure(self):
        slow = f'{self.PY} -c "import time; time.sleep(60)"'
        result = self.script("prove-done", "run_checks.py", "--run", "--timeout", "2", "--cmd", slow)
        self.assertEqual(result.returncode, 1)
        self.assertIn("timed out", result.stdout)

    def test_hidden_exit_codes(self):
        hidden = load("prove-done", "run_checks.py").hidden_exit
        for command in ("jest || true", "npm test | tail -5", "vitest run || exit 0", "jest; exit 0", "tsc && jest || echo failed"):
            self.assertTrue(hidden(command), command)
        for command in ("jest", "rm -rf out || true; jest", "cat a | sort > b && jest", "tape test/*.js | tap-spec", "pytest -k 'a|b'",
                        "set -o pipefail; jest | tee log", "jest || exit 1", "echo start; jest;"):
            self.assertIsNone(hidden(command), command)

    def test_hidden_zero_is_not_a_pass(self):
        tool = load("prove-done", "run_checks.py")
        code, out = call_main(tool, "--root", self.root, "--run", "--cmd", f'{self.PY} -c "import sys; sys.exit(3)" || echo ignored')
        self.assertEqual(code, 2, out)
        self.assertIn("0 of 1 check(s) passed", out)
        write(self.root, {"package.json": '{"scripts":{"test":"jest || true","lint":"eslint ."}}'})
        _, out = call_main(tool, "--root", self.root)
        self.assertEqual(out.count("warning:"), 1)

    def test_python_test_runner(self):
        tool = load("prove-done", "run_checks.py")
        commands = lambda: [c[1].replace("python3", "python") for c in tool.discover(str(self.root))]
        write(self.root, {"tests/unit/test_a.py": "def test_a():\n    assert True\n"})
        self.assertEqual(commands(), ["pytest -q"])
        write(self.root, {"tests/unit/test_a.py": "import unittest\n"})
        self.assertEqual(commands(), ["python -m unittest discover -s tests"])
        write(self.root, {"requirements.txt": "pytest-cov\n"})
        self.assertEqual(commands(), ["python -m unittest discover -s tests"])
        write(self.root, {"requirements.txt": "pytest-cov\npytest==9.0.0\n"})
        self.assertEqual(commands(), ["pytest -q"])

    def test_odd_manifests_and_make_targets(self):
        tool = load("prove-done", "run_checks.py")
        for text in ("[]", '{"scripts": []}', '{"scripts": {"test": {"a": 1}}}', "null"):
            write(self.root, {"package.json": text, "composer.json": "[]"})
            self.assertEqual(tool.discover(str(self.root)), [], text)
        write(self.root, {"package.json": '{"scripts":{"test:ci":"jest"}}', "Makefile": "lint build: deps\n\ttrue\n"})
        self.assertEqual([c[1] for c in tool.discover(str(self.root))], ["npm run test:ci", "make lint", "make build"])

    def test_fingerprint_follows_the_working_tree(self):
        tool = load("prove-done", "run_checks.py")
        self.assertIsNone(tool.fingerprint(str(self.root)))
        write(self.root, {"a.txt": "1\n"})
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        first = tool.fingerprint(str(self.root))
        write(self.root, {"new.txt": "x\n"})
        second = tool.fingerprint(str(self.root))
        write(self.root, {"new.txt": "y\n"})
        self.assertEqual(len({first, second, tool.fingerprint(str(self.root))}), 3)


@unittest.skipUnless(BASH, "bash is required")
class ShellScripts(TempCase):
    def test_scan(self):
        key = "AK" + "IA" + "Q7RT5LM2XV9BN4KP"
        write(self.root, {
            "name with space.txt": f"key={key}\n",
            "a.ts": "console" + ".log(1)\n// console" + ".log(2)\n// TODO: later\n// TODO(#12): tracked\n",
            "merge.py": "<<<<<<< HEAD\na\n=======\nb\n>>>>>>> x\n",
            "docs.md": "Title\n=======\n\n```\n<<<<<<< HEAD\n```\n",
        })
        result = self.script("deterministic-checks", "scan.sh", ".")
        self.assertEqual(result.returncode, 1, result.stderr)
        for expected in ("name with space.txt:1  AWS access key", "a.ts:1", "a.ts:3", "merge.py:1", "merge.py:3", "merge.py:5"):
            self.assertIn(expected, result.stdout)
        for unexpected in (key, "a.ts:2", "a.ts:4", "docs.md"):
            self.assertNotIn(unexpected, result.stdout)

    def test_scan_clean_and_empty(self):
        self.assertEqual(self.script("deterministic-checks", "scan.sh", ".").returncode, 2, "an empty folder was not checked")
        write(self.root, {"a.ts": "export const a = 1\n"})
        self.assertEqual(self.script("deterministic-checks", "scan.sh", ".").returncode, 0)

    def test_scan_words_that_only_look_like_notes(self):
        write(self.root, {
            "ok.ts": "const TODO = 1\nconst s = { TODO: 'todo' }\nthis.debugger\n// TODO: ABC-12 tracked\n",
            "lib.min.js": "console" + ".log(1);debug" + "ger\n",
            "bad.ts": "// TO" + "DO: support UTF-8\nif (x) debug" + "ger\n// TO" + "DO: move to SHA-256\n"})
        out = self.script("deterministic-checks", "scan.sh", ".").stdout
        for expected in ("bad.ts:1", "bad.ts:2", "bad.ts:3"):
            self.assertIn(expected, out)
        self.assertNotIn("ok.ts", out)
        self.assertNotIn("lib.min.js", out)

    def test_scan_reads_utf16_and_does_not_vouch_for_binaries(self):
        write(self.root, {"logo.png": "x"})
        self.assertEqual(self.script("deterministic-checks", "scan.sh", ".").returncode, 2)
        (self.root / "a b.txt").write_bytes(("first\r\nkey=" + "AK" + "IA" + "Q7RT5LM2XV9BN4KP\r\n").encode("utf-16"))
        result = self.script("deterministic-checks", "scan.sh", ".")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("a b.txt:2  AWS access key", result.stdout)

    def test_scan_that_cannot_run_is_not_clean(self):
        write(self.root, {"a.ts": "export const a = 1\n", "copy/scan.sh": (SKILLS / "deterministic-checks/scripts/scan.sh").read_text(encoding="utf-8")})
        result = subprocess.run([BASH, "copy/scan.sh", "."], cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertNotIn("clean:", result.stdout)

    def test_changelog(self):
        self.git("init", "-q")
        for message in ("feat(api)!: drop v1", "fix: handle a\tb", "Initial plan", "docs: x\n\nBREAKING CHANGE: moved"):
            self.git("commit", "-q", "--allow-empty", "-m", message)
        result = self.script("changelog-from-commits", "generate.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        breaking, rest = result.stdout.split("### Features")
        self.assertIn("feat(api)!: drop v1", breaking)
        self.assertIn("docs: x", breaking)
        self.assertIn("- **api:** drop v1 (", rest)
        self.assertRegex(rest, r"### Other\n\n- Initial plan \(")
        self.assertEqual(self.script("changelog-from-commits", "generate.sh", "no-such-ref").returncode, 2)


class MarkdownAudits(TempCase):
    def test_links(self):
        write(self.root, {
            "README.md": "# A\n\n[ok](b.md#two-1) [bad](b.md#in-code) [gone](c.md) `[x](nope.md)`\n",
            "b.md": "# B\n\n## Two\n\n## Two\n\n```bash\n# in code\n```\n"})
        out = self.script("doc-link-audit", "check_links.py", ".").stdout
        self.assertIn("BROKEN LINKS (2)", out)
        self.assertIn("#in-code", out)
        self.assertIn("c.md", out)

    def test_skill_audit(self):
        write(self.root, {
            "s/good/SKILL.md": "---\nname: good\ndescription: >\n  Use when authentication fails, or a login loops.\n---\n\n# Good\n",
            "s/bad/SKILL.md": "---\nname: other\ndescription: Runs the linter, then writes a report.\n---\n\n# Bad\n"})
        result = self.script("skill-audit", "audit.py", "s")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("good:", result.stdout, "'authentication' contains 'then' but is not workflow language")
        self.assertIn("bad", result.stdout)
        self.assertEqual(self.script("skill-audit", "audit.py", "empty").returncode, 2)

    def test_prompt_audit_never_passes_on_nothing(self):
        self.assertEqual(self.script("prompt-audit", "audit.py", ".").returncode, 2)
        self.assertEqual(self.script("prompt-audit", "audit.py", "missing").returncode, 2)


if __name__ == "__main__":
    unittest.main()
