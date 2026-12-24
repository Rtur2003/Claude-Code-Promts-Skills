"""Tests for skills/setup-audit/scripts/audit_setup.py. No network, standard library only.
The older cases are in test_scripts.py; every rule here has one case that is caught and one look-alike that is not."""

import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write  # noqa: E402

FOLDER = Path(__file__).resolve().parent.parent / "skills" / "setup-audit" / "scripts"
sys.dont_write_bytecode = True


def load():
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("setup_audit_script", FOLDER / "audit_setup.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))


TOOL = load()
FAKE = "q7Rt5Lm2" + "Xv9Bn4Kp"  # not a real key


class SetupAudit(TempCase):
    def setUp(self):
        super().setUp()
        self.project, self.home = self.root / "my projekt", self.root / "home"
        self.project.mkdir()
        self.home.mkdir()
        self.variables = {}

    def audit(self, files, *args):
        write(self.project, {name: text if isinstance(text, str) else json.dumps(text) for name, text in files.items()})
        with mock.patch.object(Path, "home", return_value=self.home), mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            for name in ("CLAUDE_CODE_PLUGIN_CACHE_DIR", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_PROJECT_DIR_NAME"):
                os.environ.pop(name, None)
            os.environ.update(self.variables)
            code, out = call_main(TOOL, self.project, "--json", *args)
        return code, json.loads(out)

    def found(self, files, *args):
        return {(f["severity"], f["rule"]) for f in self.audit(files, *args)[1]["findings"]}

    def rules(self, files, *args):
        return {rule for _, rule in self.found(files, *args)}

    def settings(self, data, *args):
        return self.rules({".claude/settings.json": data}, *args)

    def hook(self, command="true", event="PreToolUse", matcher="Edit", **more):
        return self.settings({"hooks": {event: [{"matcher": matcher, "hooks": [{"type": "command", "command": command, **more}]}]}})

    # --- hooks

    def test_matchers(self):
        for matcher in ("bash", "Editt", "mcp__memory", "Edit|write", "^bash$", "Bash(git *)"):
            self.assertIn("dead-matcher", self.hook(matcher=matcher), matcher)
        for matcher in ("Edit", "Edit|Write", "Edit, Write", "mcp__memory__.*", "mcp__memory__read", "Edit|MultiEdit|Write", "^Notebook", "*", "Bash|PowerShell", "Task"):
            self.assertEqual(self.hook(matcher=matcher), set(), matcher)
        self.assertIn("dead-matcher", self.hook(event="SessionStart", matcher="Startup"))
        self.assertEqual(self.hook(event="SessionStart", matcher="startup|resume"), set())
        self.assertEqual(self.hook(event="SubagentStart", matcher="my-reviewer"), set())
        self.assertEqual(self.hook(event="Stop", matcher="Bash"), {"ignored-matcher"})
        self.assertEqual(self.hook(event="PreSkillShellCommand", matcher="Bash|PowerShell"), set(), "a documented event since 2.1.332")

    def test_conditions(self):
        for more in ({"event": "Stop", "matcher": "", "if": "Bash(git *)"}, {"matcher": "Edit", "if": "Bash(git *)"}, {"matcher": "Bash|PowerShell", "if": "bash(git *)"},
                     {"matcher": "Bash|PowerShell", "if": "Bash(git *) && Bash(npm *)"}):
            self.assertIn("dead-condition", self.hook(**more), more)
        for more in ({"matcher": "Bash|PowerShell", "if": "Bash(git push *)"}, {"matcher": "", "if": "Edit(*.ts)"}, {"matcher": "Bash|PowerShell", "if": "Monitor(tail *)"},
                     {"matcher": "Bash|PowerShell", "if": "Bash(a && b)"}):
            self.assertEqual(self.hook(**more), set(), more)

    def test_hook_type_and_the_file_it_takes_down(self):
        bad = {"hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "comand", "command": "true"}]}]}}
        code, report = self.audit({".claude/settings.json": bad})
        self.assertEqual((code, report["findings"][0]["rule"]), (1, "unknown-hook-type"))
        self.assertIn("whole settings file", report["findings"][0]["message"])
        for hook in ({"type": "prompt", "prompt": "x"}, {"type": "http", "url": "https://x.example"}, {"type": "mcp_tool", "server": "a", "tool": "b"}):
            self.assertEqual(self.settings({"hooks": {"Stop": [{"hooks": [hook]}]}}), set())
        self.assertEqual(self.settings({"hooks": {"Stop": [{"hooks": [{"type": "command"}]}]}}), {"hook-shape"})
        self.assertEqual(self.settings({"hooks": {"_note": "ours"}}), {"unknown-event"})

    @unittest.skipIf(os.name == "nt", "Windows has no execute bit")
    def test_execute_bit(self):
        script = {".claude/hooks/x.sh": "#!/bin/bash\nexit 0\n", ".claude/hooks/x.py": "print(1)\n"}
        write(self.project, script)
        direct, launched = '"$CLAUDE_PROJECT_DIR"/.claude/hooks/x.sh', 'bash "$CLAUDE_PROJECT_DIR"/.claude/hooks/x.sh'
        self.assertEqual(self.hook(direct), {"not-executable"})
        self.assertEqual(self.hook(launched), set())
        (self.project / ".claude/hooks/x.sh").chmod(0o755)
        self.assertEqual(self.hook(direct), set())
        (self.project / ".claude/hooks/x.py").chmod(0o755)
        self.assertEqual(self.hook('"$CLAUDE_PROJECT_DIR"/.claude/hooks/x.py'), {"no-interpreter-line"})
        self.assertEqual(self.hook('python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/x.py'), set())

    def test_line_endings(self):
        write(self.project, {".claude/hooks/x.sh": "#!/bin/bash\r\nexit 0\r\n", ".claude/hooks/x.py": "import sys\r\n"})
        self.assertEqual(self.hook('bash "$CLAUDE_PROJECT_DIR"/.claude/hooks/x.sh'), {"windows-line-endings"})
        self.assertEqual(self.hook('python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/x.py'), set(), "Python reads both")

    def test_made_up_variables(self):
        for command in ("prettier --write $CLAUDE_FILE_PATH", 'echo "$CLAUDE_TOOL_INPUT" | cat', "eslint ${CLAUDE_FILE_PATHS}", "x $TOOL_INPUT_file_path"):
            self.assertEqual(self.hook(command), {"unknown-variable"}, command)
        for command in ('echo "$CLAUDE_PROJECT_DIR" $CLAUDE_CODE_SESSION_ID', 'f="${CLAUDE_FILE_PATH:-none}"; echo "$f"', 'CLAUDE_FILE_PATH=a; echo "$CLAUDE_FILE_PATH"',
                        "echo '$CLAUDE_ENV_FILE'"):
            self.assertEqual(self.hook(command), set(), command)

    def test_a_guard_that_exits_with_one(self):
        for body in ('if true; then\n  echo "Blocked: no push to main" >&2\n  exit 1\nfi\n', 'echo "not allowed"; exit 1\n'):
            write(self.project, {".claude/hooks/g.sh": body})
            self.assertEqual(self.hook('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/g.sh"'), {"exit-1-guard"}, body)
        self.assertEqual(self.hook('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/g.sh"', onFailure="block"), set())
        self.assertEqual(self.hook('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/g.sh"', event="PostToolUse"), set(), "it cannot block there anyway")
        for body in ('echo "Blocked" >&2\nexit 2\n', 'echo "usage: g.sh FILE" >&2\nexit 1\n', '# denied files exit 1\nexit 0\n'):
            write(self.project, {".claude/hooks/g.sh": body})
            self.assertEqual(self.hook('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/g.sh"'), set(), body)

    def test_missing_script_of_another_machine(self):
        _, report = self.audit({".claude/settings.json": {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "bash /opt/nobody/here/stop.sh"}]}]}}})
        self.assertIn("CLAUDE_PROJECT_DIR", report["findings"][0]["message"])

    # --- permissions and settings

    def test_dead_permission_rules(self):
        for rule in ("Reed(./.env)", "bash(rm *)", "Write(src/**)", "Grep(docs/**)", "Bash(command:rm *)", "Bash(git:* push)", "Bash(rm *", "Bash: sudo", "mcp__db(table:x)"):
            self.assertEqual(self.found({".claude/settings.json": {"permissions": {"deny": [rule]}}}), {("HIGH", "dead-permission")}, rule)
        for rule in ("Read(./.env)", "Bash(rm *)", "Write", "Edit(src/**)", "Bash(npm:*)", "mcp__*", "mcp__db__query(table:x)", "WebFetch(domain:x.example)", "Agent(model:opus)",
                     "TaskOutput", "Bash(run_in_background:true)", "Read(//tmp/**)"):
            self.assertEqual(self.found({".claude/settings.json": {"permissions": {"deny": [rule]}}}), set(), rule)

    def test_allow_rules(self):
        self.assertEqual(self.found({".claude/settings.json": {"permissions": {"allow": ["*"]}}}), {("MEDIUM", "dead-permission")})
        for rule in ("Bash(python -c *)", "Bash(node:*)", "Bash(npx *)", "Bash(sudo *)", "PowerShell(pwsh *)"):
            self.assertEqual(self.settings({"permissions": {"allow": [rule]}}), {"broad-allow"}, rule)
        for rule in ("Bash(python3 scripts/check.py *)", "Bash(npm test)", "Bash(npx eslint *)", "mcp__db__*", "Edit", "WebSearch"):
            self.assertEqual(self.settings({"permissions": {"allow": [rule]}}), set(), rule)

    def test_missing_helpers(self):
        self.assertEqual(self.found({".claude/settings.json": {"apiKeyHelper": "./tools/key.sh --json"}}), {("HIGH", "missing-script")})
        self.assertEqual(self.found({".claude/settings.json": {"statusLine": {"type": "command", "command": "bash .claude/line.sh"}}}), {("MEDIUM", "missing-script")})
        write(self.project, {"tools/key.sh": "echo x\n"})
        self.assertEqual(self.found({".claude/settings.json": {"apiKeyHelper": "bash tools/key.sh"}}), set())
        self.assertEqual(self.found({".claude/settings.json": {"apiKeyHelper": "vault read -field=key secret/claude"}}), set())

    def test_settings_that_are_ignored(self):
        self.assertEqual(self.settings({"autoMode": {"allow": []}, "spellcheck": True}), {"ignored-setting"})
        self.assertEqual(self.settings({"effortLevel": "max"}), {"ignored-effort"})
        self.assertEqual(self.settings({"effortLevel": "high", "model": "opus", "language": "turkish"}), set())
        self.assertEqual(self.rules({".claude/settings.json": {}, ".claude/settings.local.json": {"skipDangerousModePermissionPrompt": True}}), set())
        write(self.home, {".claude/settings.json": json.dumps({"effortLevel": "high", "autoMode": {}})})
        self.assertEqual(self.settings({}, "--user"), {"ignored-effort"})
        write(self.home, {".claude/settings.json": json.dumps({"modelSettings": {"claude-opus-5-6": {"effortLevel": "high"}}})})
        self.assertEqual(self.settings({}, "--user"), set())

    def test_hooks_switched_off(self):
        hooks = {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}
        self.assertEqual(self.settings({"disableAllHooks": True, "hooks": hooks}), {"hooks-off"})
        self.assertEqual(self.settings({"disableAllHooks": False, "hooks": hooks}), set())

    def test_retired_models(self):
        retired = "claude-3-5-" + "haiku-20241022"
        agent = "---\nname: a\ndescription: d\nmodel: {}\n---\nx\n"
        self.assertEqual(self.settings({"model": retired}), {"retired-model"})
        self.assertEqual(self.settings({"env": {"ANTHROPIC_DEFAULT_HAIKU_MODEL": retired}}), {"retired-model"})
        self.assertEqual(self.settings({"model": "claude-opus-5-6[1m]", "env": {"ANTHROPIC_MODEL": "sonnet"}}), set())
        self.assertEqual(self.settings({"model": "us.anthropic." + retired + "-v1:0"}), set(), "another provider keeps its own dates")
        self.assertEqual(self.rules({".claude/settings.json": {}, ".claude/agents/a.md": agent.format(retired)}), {"retired-model"})
        self.assertEqual(self.rules({".claude/agents/a.md": agent.format("inherit")}), set())

    # --- credentials

    def test_credentials_in_rules_and_hooks(self):
        bad = [f"PGPASSWORD={FAKE} psql -h db.corp.net", f"PGPASSWORD=\"{FAKE[:9]}\" psql", f"sshpass -p {FAKE} ssh me@host", f"curl -H 'Authorization: Bearer {FAKE}' https://x.example",
               f"curl https://x.example/v1?api_key={FAKE}", f"tool --password {FAKE[:8]}", f"tool --token={FAKE}", f"mysql -u root -p{FAKE[:8]} shop", f"curl -u me:{FAKE} https://x.example"]
        for command in bad:
            code, report = self.audit({".claude/settings.json": {"permissions": {"allow": [f"Bash({command})"]}}})
            self.assertEqual([(f["severity"], f["rule"]) for f in report["findings"]], [("HIGH", "credential")], command)
            self.assertNotIn(FAKE[:8], json.dumps(report), "the report must not repeat it")
            self.assertEqual(self.hook(command), {"credential"}, command)
        good = ["PGPASSWORD=$PGPASSWORD psql", 'PGPASSWORD="${DB_PASS}" psql', "PGPASSWORD=postgres psql -h localhost", "PGPASSWORD=* psql *", "sshpass -p $PASS ssh me@host", "sshpass -f pw.txt ssh me",
                "curl -H 'Authorization: Bearer $TOKEN' https://x.example", "curl https://x.example/v1?api_key=${KEY}", "tool --password $PASS", "tool --token YOUR_TOKEN_HERE", "mysql -u root -p shop",
                "MAX_TOKENS=128000 node run.js", "gcloud secrets versions access latest --secret=my-signing-key-name", "SECRET_KEY_FILE=/run/secrets/key node run.js"]
        for command in good:
            self.assertEqual(self.settings({"permissions": {"ask": [f"Bash({command})"]}}), set(), command)

    def test_credential_severity_follows_git(self):
        files = {".claude/settings.local.json": {"env": {"MY_API_KEY": FAKE}}}
        self.assertEqual(self.found(files), {("MEDIUM", "credential")})
        self.git("init", "-q")
        self.git("add", "-f", ".")
        self.assertEqual(self.found(files), {("HIGH", "credential"), ("MEDIUM", "tracked-local-file")})

    # --- MCP servers, rules, agents, plugins, memory

    def test_mcp(self):
        server = lambda **more: self.rules({".mcp.json": {"mcpServers": {"a": more}}})
        self.assertEqual(server(command="no-such-program-here"), {"missing-command"})
        self.assertEqual(server(command="./tools/server"), {"missing-command"})
        self.assertEqual(server(command="git", args=["x"]), set())
        self.assertEqual(server(command="${HOME}/bin/server"), set())
        self.assertEqual(server(type="http", url=f"https://x.example/mcp?api_key={FAKE}"), {"credential"})
        self.assertEqual(server(type="http", url="https://x.example/mcp?api_key=${KEY}"), set())

    def test_rule_files(self):
        rule = lambda front, **files: self.rules({".claude/rules/r.md": f"---\n{front}\n---\nUse tabs.\n", "src/app/main.ts": "x", "docs/ö.md": "x", **files})
        self.assertEqual(rule("globs: '**/*.ts'\nalwaysApply: false"), {"cursor-rule"})
        self.assertEqual(rule("description: x\nalwaysApply: true"), set(), "it does load in every session")
        for dead in ("paths: lib/**/*.ts", "paths:\n  - '**/*.go'\n  - 'web/**'", "paths: /*.ts"):
            self.assertEqual(rule(dead), {"dead-paths"}, dead)
        for live in ("paths: src/**/*.ts", "paths: '*.md'", "paths: 'src/**/*.{js,ts}'", "paths:\n  - lib/**\n  - src/app/", "paths: '**/*'", "paths: src/app/[lm]ain.ts", "paths: docs/ö.md"):
            self.assertEqual(rule(live), set(), live)

    def test_agents(self):
        agent = lambda front: self.rules({".claude/agents/a.md": f"---\nname: a\ndescription: d\n{front}\n---\nx\n"})
        for front in ("tools: Reed, Grpe", "tools: Read, Grpe", "tools: [codebase, runTests]"):
            self.assertEqual(agent(front), {"unknown-tool"}, front)
        for front in ("allowedTools: Read", "max_turns: 5", "disallowed-tools: Bash"):
            self.assertEqual(agent(front), {"ignored-field"}, front)
        for front in ("tools: Read, Grep, mcp__db__*", "tools:\n  - Read\n  - Bash(git *)", "maxTurns: 5\ncolor: blue", "team: web", "tools: '*'"):
            self.assertEqual(agent(front), set(), front)
        self.assertEqual(self.rules({".claude/agents/a.md": "---\nname: a\n---\nx\n"}), {"incomplete-agent"})
        self.assertEqual(self.rules({".claude/agents/a.md": "# Notes about our agents\n"}), set())

    def test_plugin_folder(self):
        files = {".claude-plugin/plugin.json": {"name": "p", "themes": "./themes"}, "settings.json": {"agent": "x"}}
        self.assertEqual(self.rules(files), {"deprecated-plugin-key"})
        self.assertEqual(self.rules({".claude-plugin/plugin.json": {"name": "p", "experimental": {"themes": "./themes"}}, "settings.json": {}}), set())
        self.assertEqual(self.rules({"hooks/hooks.json": {"Stop": []}}), {"hook-shape"})
        self.assertEqual(self.rules({"hooks/hooks.json": {"modules": ["./register.js"]}}), set())
        self.assertEqual(self.rules({"agents/a.md": "---\nname: a\ndescription: d\npermissionMode: plan\n---\nx\n"}), {"ignored-field"})

    def test_stale_commands(self):
        base = {"package.json": {"scripts": {"dev": "vite", "lint:fix": "eslint --fix"}}, "justfile": "set shell := ['bash']\nbuild target='all': deps\n  true\ndeps:\n  true\n",
                "Makefile": "index: ## make index REPO=owner/repo\n\ttrue\n"}
        for command in ("npm start", "pnpm test", "npm run-script gone", "pnpm lint:fx", "just biuld", "npm t"):
            self.assertEqual(self.rules({**base, "CLAUDE.md": f"Run `{command}`.\n"}), {"stale-command"}, command)
        for command in ("npm run dev", "pnpm dev", "pnpm install", "pnpm eslint .", "just build web", "just --list", "make index REPO=a/b", "yarn run release:<name>", "yarn"):
            self.assertEqual(self.rules({**base, "CLAUDE.md": f"Run `{command}`.\n"}), set(), command)
        self.assertEqual(self.rules({**base, "server.js": "", "CLAUDE.md": "Run `npm start`.\n"}), set(), "npm start runs server.js without a script")

    def test_installed_plugins(self):
        folder = self.home / ".claude/plugins/cache/m/p/1.0.0"
        write(folder, {".claude-plugin/plugin.json": '{"name": "p"}', "skills/x/SKILL.md": "---\nname: x\ndescription: Reads files. Use when asked.\n---\n",
                       "hooks/hooks.json": json.dumps({"hooks": {"PreToolUse": [{"matcher": "bash", "hooks": [{"type": "command", "command": "bash ${CLAUDE_PLUGIN_ROOT}/no.sh"}]}]}})})
        write(self.home, {".claude/plugins/installed_plugins.json": json.dumps({"version": 2, "plugins": {"p@m": [{"scope": "user", "installPath": str(folder), "version": "1.0.0"}]}})})
        files = {".claude/settings.json": {"enabledPlugins": {"p@m": True, "off@m": False}}}
        self.assertEqual(self.rules(files), set())
        self.assertEqual(self.rules(files, "--installed"), {"dead-matcher", "missing-script"})
        self.assertEqual(self.rules({".claude/settings.json": {"enabledPlugins": {"gone@m": True}}}, "--installed"), {"plugin-not-installed"})

    def test_another_configuration_folder(self):
        write(self.root, {"work/settings.json": '{"hooks": {"PreToolUse": [{"matcher": "bash", "hooks": [{"type": "command", "command": "true"}]}]}, "enabledPlugins": {"p@m": true}}',
                          "work/plugins/installed_plugins.json": json.dumps({"plugins": {"p@m": [{"installPath": str(self.root / "cache/p")}]}}),
                          "cache/p/.claude-plugin/plugin.json": '{"name": "p"}', "home/.claude/settings.json": '{"model": "claude-2.1"}'})
        self.variables = {"CLAUDE_CONFIG_DIR": str(self.root / "work")}
        code, report = self.audit({"CLAUDE.md": "Text\n"}, "--user", "--installed")
        self.assertEqual((code, {f["rule"] for f in report["findings"]}), (1, {"dead-matcher"}), "the folder that is not used is not read, and the plugin is found")
        self.assertIn("CLAUDE_CONFIG_DIR names it", " ".join(report["notes"]))
        self.variables = {"CLAUDE_CONFIG_DIR": "~/work"}
        self.assertIn("does not expand", " ".join(self.audit({}, "--user")[1]["notes"]))
        self.variables = {"CLAUDE_CONFIG_DIR": str(self.root / "nothing")}
        (self.project / "CLAUDE.md").unlink()
        code, report = self.audit({}, "--user")
        self.assertEqual(code, 2)
        self.assertNotIn("add --user", " ".join(report["notes"]).lower())

    def test_a_token_that_no_path_can_be(self):
        code, report = self.audit({"CLAUDE.md": "See @" + "a" * 5000 + " and @docs/" + "b" * 400 + ".md and `src/" + "c" * 400 + ".py`\n", "src/x.py": "", "docs/x.md": ""})
        self.assertEqual((code, {f["rule"] for f in report["findings"]}), (1, {"missing-import", "stale-path"}))

    def test_key_formats_of_the_shared_list(self):
        for key in ("hf" + "_aB3dE5fG7hJ9kL1mN2pQ4rS6tU8v", "sk-ant-" + "api03-" + "aB3dE5fG7hJ9kL1mN2pQ4rS6", "glsa" + "_aB3dE5fG7hJ9kL1mN2pQ4rS6tU8v", "dop" + "_v1_aB3dE5fG7hJ9kL1mN2pQ4rS6tU8v"):
            code, report = self.audit({"CLAUDE.md": f"Log in with {key}\n"})
            self.assertEqual({f["rule"] for f in report["findings"]}, {"credential"}, key[:6])
            self.assertNotIn(key, json.dumps(report))
        for text in ("Keys start with sk-ant-api03-...", "The prefix hf_ marks a token", "glpat-xxxxxxxxxxxxxxxxxxxx1", "Use $GITHUB_TOKEN, not ghp_..."):
            self.assertEqual(self.rules({"CLAUDE.md": text + "\n"}), set(), text)

    def test_automatic_memory(self):
        name = "".join(c if c.isascii() and c.isalnum() else "-" for c in str(self.project))
        index = self.home / ".claude/projects" / name / "memory/MEMORY.md"
        write(self.home, {str(index.relative_to(self.home)): "- a line\n" * 200})
        self.assertEqual(self.rules({"CLAUDE.md": "Text\n"}, "--user"), set())
        index.write_text("- a line\n" * 260, encoding="utf-8")
        self.assertEqual(self.found({}, "--user"), {("MEDIUM", "memory-cut")})
        index.write_text("- " + "word " * 6000, encoding="utf-8")
        self.assertEqual(self.rules({}, "--user"), {"memory-cut"})
        self.assertEqual(self.rules({}), set(), "your own files are read only with --user")
        index.unlink()
        self.assertEqual(self.rules({".claude/agent-memory/reviewer/MEMORY.md": "- a line\n" * 260}), {"memory-cut"})

    def test_review_instructions(self):
        good = "# Review\n\nReport at most five Nits. Ask @alice about style.\n\n@security-rules.md\n\n@.claude/skills/api/SKILL.md\n"
        files = {"security-rules.md": "x", ".claude/skills/api/SKILL.md": "---\nname: api\ndescription: Reviews an API. Use when asked.\n---\nText\n"}
        self.assertEqual(self.rules({"REVIEW.md": good, **files}), set())
        self.assertEqual(self.found({"REVIEW.md": good + "@docs/style.md\n", "docs/style.md": "x"}), {("HIGH", "dead-include")}, "only files beside REVIEW.md are included")
        self.assertEqual(self.found({"REVIEW.md": "@gone.md\n"}), {("HIGH", "dead-include")})
        self.assertEqual(self.found({"REVIEW.md": "```\n@security-rules.md\n```\n"}), {("MEDIUM", "dead-include")})
        self.assertEqual(self.rules({"REVIEW.md": "@alice\n[a](https://x.example) " * 70}), set())
        self.assertEqual(self.found({"REVIEW.md": "[a](docs/a.md) " * 65}), {("HIGH", "review-limit")})

    def test_both_instruction_files(self):
        files = {"CLAUDE.md": "Text\n", "AGENTS.md": "Other\n"}
        self.assertEqual(self.rules(files), {"agents-md-unread"})
        write(self.home, {".claude/settings.json": json.dumps({"pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles": "claude-md-and-agents-md"}}}})})
        self.assertEqual(self.rules(files), set())

    def test_summary(self):
        hooks = {"PreToolUse": [{"matcher": "bash", "hooks": [{"type": "command", "command": "true"}]}]}
        write(self.project, {"CLAUDE.md": "Use tabs.\n", ".claude/settings.json": json.dumps({"hooks": hooks}), ".claude/rules/a.md": "---\npaths: '*.md'\n---\nx\n"})
        code, out = call_main(TOOL, self.project)
        self.assertEqual(code, 1)
        for expected in ("Loads at the start of every session", "Loads only when needed: 1 rules with paths:", "Runs on events: PreToolUse (1)", "Never fires or is ignored: 1", "dead-matcher"):
            self.assertIn(expected, out)

    def test_nothing_or_unreadable_is_not_clean(self):
        code, out = call_main(TOOL, self.project)
        self.assertEqual(code, 2)
        self.assertIn("No Claude Code configuration", out)
        (self.project / "CLAUDE.md").write_bytes(b"\0\1\2")
        self.assertEqual(call_main(TOOL, self.project)[0], 2)
        self.assertEqual(call_main(TOOL, self.root / "nope")[0], 2)

    def test_allow_comment(self):
        self.assertEqual(self.rules({"package.json": {"scripts": {}}, "CLAUDE.md": "<!-- apei-allow: runs in the other repository -->\nRun `npm run deploy`.\n"}), set())


if __name__ == "__main__":
    unittest.main()
