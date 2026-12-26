"""Tests for the enforce-rules script: every finding has one catch and one look-alike that must stay quiet."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claude_api_scan import inside, load  # noqa: E402
from test_scripts import call_main  # noqa: E402

sort_rules = load("enforce-rules", "sort_rules")


class Sorting(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="ünïted rules ", ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")

    def run_it(self, *words):
        with inside(self.root):
            code, output = call_main(sort_rules, *words, "--format", "json")[:2]
        return code, json.loads(output)

    def rules(self, *lines, **files):
        self.write("CLAUDE.md", "# Style\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")
        code, data = self.run_it()
        return code, [(f["severity"], f["rule"], f["line"] - 2) for f in data["findings"]]

    def test_rule_that_a_formatter_holds(self):
        self.write(".prettierrc", {"tabWidth": 2, "singleQuote": True})
        code, found = self.rules("Indent with 2 spaces.", "Two short sentences are clearer than one with a semicolon.", "Prefer boring designs over clever ones.")
        self.assertEqual((0, [("LOW", "already-enforced", 1)]), (code, found))

    def test_rule_that_the_config_contradicts(self):
        self.write(".prettierrc", {"tabWidth": 2, "singleQuote": False})
        code, found = self.rules("Use single quotes in TypeScript.")
        self.assertEqual((1, [("HIGH", "contradicts-config", 1)]), (code, found))
        self.write(".prettierrc", {"tabWidth": 2, "singleQuote": True})
        self.assertEqual([("LOW", "already-enforced", 1)], self.rules("Use single quotes in TypeScript.")[1])

    def test_linter_rule_on_off_and_missing(self):
        line = "Never use `any` in TypeScript."
        self.assertEqual([("MEDIUM", "could-be-a-check", 1)], self.rules(line)[1])
        self.write("eslint.config.js", 'export default [{rules: {"@typescript-eslint/no-explicit-any": "off"}}]')
        self.assertEqual([("MEDIUM", "could-be-a-check", 1)], self.rules(line)[1])
        self.write("eslint.config.js", 'export default [{rules: {"@typescript-eslint/no-explicit-any": "error"}}]')
        self.assertEqual([("LOW", "already-enforced", 1)], self.rules(line)[1])
        self.assertEqual([], self.rules("Never add any file to this folder by hand.")[1])

    def test_ruff_codes(self):
        self.write("ruff.toml", 'line-length = 100\n[lint]\nselect = ["E", "F", "T20"]\n')
        self.assertEqual([("LOW", "already-enforced", 1)], self.rules("Do not use `print()` in Python code.")[1])
        self.write("ruff.toml", 'line-length = 100\n[lint]\nselect = ["E", "F"]\n')
        self.assertEqual([("MEDIUM", "could-be-a-check", 1)], self.rules("Do not use `print()` in Python code.")[1])
        self.assertEqual([("HIGH", "contradicts-config", 1)], self.rules("Python line length: 88 characters.")[1])
        self.assertNotIn("contradicts-config", [f[1] for f in self.rules("Keep the first line of a Python commit message under 72 characters.")[1]])

    def test_a_neighbours_config_does_not_count(self):
        self.write("apps/api/eslint.config.js", 'export default [{rules: {"no-console": "error"}}]')
        self.write("apps/web/CLAUDE.md", "- Never leave `console.log` in the code.\n")
        self.assertEqual(["could-be-a-check"], [f["rule"] for f in self.run_it()[1]["findings"]])
        self.write("apps/web/eslint.config.js", 'export default [{rules: {"no-console": "error"}}]')
        self.assertEqual(["already-enforced"], [f["rule"] for f in self.run_it()[1]["findings"]])

    def test_permission_rules_and_hooks(self):
        self.write(".claude/settings.json", {"permissions": {"deny": ["Bash(git commit --no-verify *)", "Read(./.env)"]}})
        found = self.rules("Never use `--no-verify`.", "Never read `.env` or other secrets.", "Never commit API keys.", "Never force-push to main.")[1]
        self.assertEqual({("LOW", "already-enforced", 1), ("LOW", "already-enforced", 2), ("MEDIUM", "could-be-a-check", 3), ("MEDIUM", "could-be-a-check", 4)}, set(found))

    def test_ci_runs_the_same_command(self):
        self.write(".github/workflows/ci.yml", "jobs:\n  t:\n    steps:\n      - run: pnpm test\n")
        self.assertEqual([("LOW", "already-enforced", 1), ("MEDIUM", "could-be-a-check", 2)], sorted(self.rules("Always run `pnpm test` before you commit.", "Always run `make docs-build` before you commit.")[1], key=lambda f: f[2]))

    def test_dead_command(self):
        self.write("package.json", {"scripts": {"test": "vitest"}})
        code, found = self.rules("Run `npm run lint` after an edit.", "Run `npm run test` and `npm install` first.", "In docs-site: `npm run publish-docs` sends it out.")
        self.assertEqual((1, [("HIGH", "dead-command", 1)]), (code, found))
        self.write("examples/app/package.json", {"scripts": {"dev:side": "vite"}})
        self.assertEqual([], self.rules("Run `npm run dev:side` for the example.")[1])
        self.write("Makefile", "build: deps\n\techo\ndeps:\n\techo\n")
        self.assertEqual([("HIGH", "dead-command", 1)], self.rules("Use `make bild`.", "Use `make build`.", "Use `make <target>`.")[1])

    def test_stale_path(self):
        self.write("src/core/index.ts", "export {}\n")
        found = self.rules("Follow the pattern in `src/core/old-client.ts`.", "Follow the pattern in `src/core/index.ts`.", "Create `src/core/new.ts` for a new client.", "Ask `api/v1/users` for the list.", "Test data lives in a `fixtures/` folder.")[1]
        self.assertEqual([("MEDIUM", "stale-path", 1)], found)

    def test_ignored_files_are_not_stale(self):
        subprocess.run(["git", "init", "-q", "."], cwd=self.root, check=True)
        self.write(".gitignore", "src/local.json\n")
        self.write("src/a.ts", "")
        self.assertEqual([], self.rules("Follow the values in `src/local.json`.")[1])

    def test_contradictions(self):
        found = self.rules("Indent with 2 spaces.", "Use 4 spaces for indentation.")[1]
        self.assertIn(("HIGH", "contradiction", 2), found)
        found = self.rules("Always squash the commits of a feature branch.", "Never squash the commits of a feature branch.")[1]
        self.assertEqual([("HIGH", "contradiction", 2)], found)
        self.assertEqual([], self.rules("Always squash the commits of a feature branch.", "Never squash the history of a release tag.")[1])
        self.assertNotIn("contradiction", [f[1] for f in self.rules("Python uses 4 spaces for indentation.", "TypeScript uses 2 spaces for indentation.")[1]])

    def test_the_setting_that_a_tool_really_has(self):
        """AL-A16: the value counts, also the default, not the presence of the tool."""
        same, against = [("LOW", "already-enforced", 1)], [("HIGH", "contradicts-config", 1)]
        for files, line, expected in (
                ({".prettierrc": {"singleQuote": False, "useTabs": False}}, "Use tabs for indentation.", against),
                ({".prettierrc": {"singleQuote": True}, ".husky/pre-commit": "npx prettier --check .\n"}, "Use 4 spaces for indentation.", against),
                ({".prettierrc": {"singleQuote": True}, ".husky/pre-commit": "npx prettier --check .\n"}, "Use 2 spaces for indentation.", same),
                ({".prettierrc": {"useTabs": True}}, "Use tabs for indentation, not spaces.", same), ({".prettierrc": {"useTabs": True}}, "Never use tabs for indentation.", against),
                ({".prettierrc": {}, ".editorconfig": "[*]\nindent_style = space\nindent_size = 4\n"}, "Use 4 spaces for indentation.", same),
                ({".prettierrc": "semi: false\nprintWidth: 120\n"}, "Always use semicolons.", against), ({".prettierrc": {"trailingComma": "none"}}, "Use trailing commas.", against),
                ({".prettierrc": {"printWidth": 80}}, "Keep lines under 100 characters.", same), ({".prettierrc": {"printWidth": 120}}, "Keep lines under 100 characters.", against),
                ({"biome.json": {"formatter": {"indentStyle": "tab"}}}, "Indent with 2 spaces.", against), ({"biome.json": {"javascript": {"formatter": {"quoteStyle": "single"}}}}, "Use single quotes.", same),
                ({"eslint.config.js": 'export default [{rules: {"@stylistic/quotes": ["error", "double"]}}]'}, "Use single quotes in TypeScript.", against),
                ({"eslint.config.js": 'export default [{rules: {indent: ["error", "tab"], "max-len": ["warn", {"code": 100}]}}]'}, "Indent TypeScript with tabs.", same),
                ({"eslint.config.js": 'export default [{rules: {"import/prefer-default-export": "error"}}]'}, "Use named exports.", against),
                ({"ruff.toml": 'line-length = 100\n[format]\nquote-style = "single"\n'}, "Use double quotes in Python.", against), ({"ruff.toml": "[format]\n"}, "Python uses 4 spaces for indentation.", same),
                ({"pyproject.toml": "[tool.black]\nline-length = 100\n"}, "Python line length: 88 characters.", against), ({"go.mod": "module a\n"}, "Indent Go code with 4 spaces.", against), ({"go.mod": "module a\n"}, "Indent Go code with tabs.", same),
                ({"Cargo.toml": "[package]\n"}, "Indent Rust code with 4 spaces.", same), ({"Cargo.toml": "[package]\n", "rustfmt.toml": "hard_tabs = true\n"}, "Indent Rust code with 4 spaces.", against),
                ({"prettier.config.js": 'module.exports = {...require("@acme/prettier")}'}, "Use single quotes.", [("LOW", "compare-with-config", 1)]),
                ({".editorconfig": "[*.py]\nindent_style = space\nindent_size = 4\n"}, "Python uses 4 spaces for indentation.", [("LOW", "could-be-a-check", 1)]),
                ({".editorconfig": "[*.py]\nindent_style = tab\n"}, "Python uses 4 spaces for indentation.", [("MEDIUM", "contradicts-config", 1)]),
                ({"package.json": '{"packageManager": "pnpm@9.0.0"}'}, "Only use yarn, never npm.", against), ({"package.json": '{"packageManager": "pnpm@9.0.0"}'}, "Use pnpm, not npm.", same)):
            with self.subTest(line=line, files=files):
                for name, text in files.items():
                    self.write(name, text)
                code, found = self.rules(line)
                for name in files:
                    (self.root / name).unlink()
                self.assertEqual((expected, int(expected[0][0] == "HIGH")), (found, code))

    def test_a_formatter_for_other_files_is_no_contradiction(self):
        self.write(".prettierrc", {"tabWidth": 2})
        for name in ("a.py", "b.py", "c.py", "d.ts"):
            self.write(name, "")
        self.assertEqual([("LOW", "compare-with-config", 1)], self.rules("Use 4 spaces for indentation.")[1])
        self.assertEqual([("HIGH", "contradicts-config", 1)], self.rules("Use 4 spaces for indentation in TypeScript.")[1])

    def test_plain_statements_against_each_other(self):
        for one, other in (("Indent with 2 spaces.", "Use tabs for indentation."), ("Strings use double quotes.", "Always use single quotes."), ("Semicolons: yes.", "Do not use semicolons."), ("Lines are at most 100 characters.", "Max 80 characters per line."), ("Only use npm.", "Always use pnpm."), ("Use named exports.", "Use default exports.")):
            with self.subTest(one=one, other=other):
                self.write("CLAUDE.md", f"# Notes\n\n- {one}\n- {other}\n")
                self.assertIn(("HIGH", "contradiction", 4), [(f["severity"], f["rule"], f["line"]) for f in self.run_it()[1]["findings"]])
        for one, other in (("Indent with 2 spaces.", "Never use tabs for indentation."), ("Use double quotes, not single quotes.", "Strings use double quotes."), ("Use tabs for navigation in the panel.", "Indent with 2 spaces."), ("Any YAML style is accepted; single quotes are not required.", "Always use double quotes.")):
            with self.subTest(one=one, other=other):
                self.write("CLAUDE.md", f"# Notes\n\n- {one}\n- {other}\n")
                self.assertNotIn("contradiction", [f["rule"] for f in self.run_it()[1]["findings"]])

    def test_rule_files_for_other_paths_may_differ(self):
        self.write(".claude/rules/a.md", "---\npaths:\n  - legacy/**\n---\n\n- Indent with 4 spaces.\n")
        self.write("CLAUDE.md", "- Indent with 2 spaces.\n")
        self.assertNotIn("contradiction", [f["rule"] for f in self.run_it()[1]["findings"]])

    def test_a_rule_with_another_number_or_name(self):
        self.write("eslint.config.js", 'export default [{rules: {"max-lines": ["error", 500], "unicorn/filename-case": ["error", {case: "kebabCase"}]}}]')
        found = self.rules("Keep files under 300 lines.", "Keep files under 500 lines.", "Use camelCase for file names.", "Use kebab-case for file names.")[1]
        self.assertEqual([("LOW", "compare-with-config", 1), ("LOW", "already-enforced", 2), ("LOW", "compare-with-config", 3), ("LOW", "already-enforced", 4)], sorted(found, key=lambda f: f[2]))

    def test_a_mention_is_no_proof(self):
        self.write(".github/workflows/deps.yml", "jobs:\n  a:\n    steps:\n      - name: Check the license of each dependency\n        run: x\n      - run: cargo clippy -- -D warnings\n")
        self.assertEqual([("LOW", "compare-with-config", 1), ("LOW", "compare-with-config", 2)], self.rules("Every file needs a license header.", "No `unwrap()` in library code.")[1])
        self.write("Cargo.toml", '[lints.clippy]\nunwrap_used = "deny"\n')
        self.assertEqual([("LOW", "already-enforced", 1)], self.rules("No `unwrap()` in library code.")[1])

    def test_a_list_of_refused_package_managers(self):
        self.write("package.json", {"packageManager": "bun@1.2.0"})
        self.assertEqual([("LOW", "already-enforced", 1)], self.rules("Do not use npm/yarn/pnpm.")[1])
        self.write("package.json", {"packageManager": "pnpm@9.0.0"})
        self.assertEqual([("HIGH", "contradicts-config", 1)], self.rules("Do not use npm/yarn/pnpm.")[1])

    def test_deeply_nested_settings(self):
        for name in (".prettierrc", "biome.json", ".claude/settings.json", "package.json"):
            self.write(name, "[" * 100_000)
        self.assertEqual(0, self.rules("Use single quotes.")[0])

    def emitted(self, *lines, at="", **files):
        for name, text in files.items():
            self.write(name.replace("__", "."), text)
        self.write("CLAUDE.md", "\n".join(f"- {line}" for line in lines) + "\n")
        with inside(self.root):
            code, output = call_main(sort_rules, "--emit", *([f"CLAUDE.md:{at}"] if at else []))[:2]
        parts = output.split("\n== ")[1:]
        return code, {p.split("\n")[0].split(" (")[0]: p.split("\n", 2)[2].split("\n\nProve it:")[0] for p in parts}, output

    def test_emitted_hook_refuses_and_lets_pass(self):
        code, files, output = self.emitted("Never use `any` in TypeScript.", "No emojis in the docs.", "Never leave `console.log` in the code.", "Do not use `print()` in Python.", "Prefer boring designs.")
        self.assertEqual(0, code, output)
        script = self.root / "hook.py"
        script.write_text(files[".claude/hooks/refuse_text.py"], encoding="utf-8")
        probes = [json.loads(p) for line in output.splitlines() if line.startswith("Prove it: Give") for p in (line.split("exit with 2: ")[1].split(" With this")[0], line.split("exit with 0: ")[1])]
        self.assertEqual(8, len(probes))
        old = {"tool_input": {"file_path": "/x/a.ts", "old_string": "let a: any", "new_string": "let b: any"}}
        for number, probe in enumerate([*probes, old]):
            result = subprocess.run([sys.executable, "-I", str(script)], input=json.dumps(probe).encode(), capture_output=True)
            self.assertEqual(0 if number % 2 or number == 8 else 2, result.returncode, (probe, result.stderr))
        hook = json.loads(files[".claude/settings.json"])["hooks"]["PreToolUse"]
        self.assertEqual((1, "Write|Edit"), (len(hook), hook[0]["matcher"]))

    def test_emitted_permission_rules(self):
        code, files, _ = self.emitted("Never force-push to main.", "Use pnpm, never npm.", "Do not edit `src/generated/` by hand.", "Never read `.env`.", "Never run `terraform destroy` without approval.")
        rules = json.loads(files[".claude/settings.json"])["permissions"]
        self.assertEqual(0, code)
        self.assertTrue({"Bash(git push --force *)", "Bash(npm install *)", "Edit(/src/generated/**)", "Read(./.env)"} <= set(rules["deny"]))
        self.assertEqual(["Bash(terraform destroy *)"], rules["ask"])

    def test_emitted_setting_for_the_tool_that_is_there(self):
        self.assertEqual({"rules": {"no-console": "error"}}, json.loads(self.emitted("Never leave `console.log` in the code.", __eslintrc__json={"rules": {}})[1][".eslintrc.json"]))
        (self.root / ".eslintrc.json").unlink()
        self.assertIn('extend-select = ["T20"]', self.emitted("Do not use `print()` in Python.", ruff__toml="line-length = 100\n")[1]["ruff.toml"])
        self.assertIn("indent_style = tab", self.emitted("Indent shell scripts with tabs.")[1][".editorconfig"])

    def test_emit_only_what_a_machine_can_decide(self):
        for line in ("Prefer boring designs over clever ones.", "Use parameterized queries for all database writes.", "Do not weaken tests to make a change pass.", "Avoid implicit `any` returns.", "Never use `any` in TypeScript, except in tests."):
            self.assertEqual(2, self.emitted(line)[0], line)
        code, files, _ = self.emitted("Never use `any` in TypeScript.", "Never use `--no-verify`.", at="2")
        self.assertEqual((0, [".claude/settings.json"]), (code, list(files)))
        self.assertEqual(2, self.emitted("Prefer boring designs.", at="1")[0])
        self.write(".prettierrc", {"singleQuote": True})
        code, _, output = self.emitted("Use single quotes.", at="1")
        self.assertEqual(2, code)
        self.assertIn("already takes care", output)

    def test_repeats_and_copies(self):
        line = "Ask the owner of the module before a public name changes."
        self.assertEqual([("LOW", "repeated-rule", 2)], self.rules(line, line)[1])
        rules = "# Rules\n\n" + "".join(f"- Always keep the {word} of the module small and boring.\n" for word in ("surface", "history", "vocabulary", "state", "output"))
        self.write("AGENTS.md", rules)
        self.write("CLAUDE.md", rules)
        found = [(f["rule"], f["path"]) for f in self.run_it()[1]["findings"]]
        self.assertEqual([("copied-file", "CLAUDE.md")], found)

    def test_code_tables_and_description_are_not_rules(self):
        self.write("CLAUDE.md", "# About\n\nThis service sends invoices. It uses two queues.\n\n```bash\nnpm run missing\n```\n\n| Never | always |\n|---|---|\n\n- Keep the queue names stable.\n")
        code, data = self.run_it("--all")
        self.assertEqual((0, 1, ["judgment"]), (code, data["checked"], [f["rule"] for f in data["findings"]]))

    def test_exceptions_are_respected(self):
        self.write("CLAUDE.md", "- Never use `any` in TypeScript. <!-- apei-allow: taught in the workshop -->\n")
        self.assertEqual([], self.run_it()[1]["findings"])

    def test_only_the_rules_of_this_branch(self):
        def git(*words):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *words], cwd=self.root, check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        self.write("CLAUDE.md", "- Never use `any` in TypeScript.\n")
        git("add", ".")
        git("commit", "-qm", "one")
        code, data = self.run_it("--base", "main")
        self.assertEqual((0, []), (code, data["findings"]))
        self.write("CLAUDE.md", "- Never use `any` in TypeScript.\n- Never use `--no-verify`.\n")
        self.assertEqual([2], [f["line"] for f in self.run_it("--base", "main")[1]["findings"]])
        self.assertEqual(2, self.run_it("--base", "no-such-ref")[0])

    def test_nothing_to_check(self):
        self.assertEqual(2, self.run_it()[0])
        self.write("CLAUDE.md", "This is a service.\n")
        self.assertEqual(2, self.run_it()[0])
        self.assertEqual(2, self.run_it("--files", "missing.md")[0])

    def test_unreadable_file(self):
        (self.root / "CLAUDE.md").write_bytes(b"\x00\x01\x02" * 50)
        code, data = self.run_it()
        self.assertEqual((2, 1), (code, len(data["not_checked"])))


if __name__ == "__main__":
    unittest.main()
