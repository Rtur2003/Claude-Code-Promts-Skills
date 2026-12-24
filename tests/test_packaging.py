"""Tests for tools/: the manifests of other hosts, the context budget, and the evidence table."""

import contextlib
import importlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
library, build_manifests, context_cost, evidence_status = (
    importlib.import_module(name) for name in ("library", "build_manifests", "context_cost", "evidence_status"))
RUN_ONCE = "run: python tools/{}.py"


def run(tool, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = tool.main(list(args))
    return code, out.getvalue()


class ThisLibrary(unittest.TestCase):
    def test_generated_files_are_current(self):
        for tool in (build_manifests, context_cost, evidence_status):
            name = tool.__name__
            with self.subTest(tool=name):
                code, output = run(tool, "--check")
                self.assertEqual(code, 0, output + RUN_ONCE.format(name))

    def test_portable_manifest_has_only_fields_of_the_specification(self):
        manifest = library.read_json(ROOT / "plugin.json")
        self.assertEqual(manifest["$schema"], "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json")
        self.assertLessEqual(set(manifest), {"$schema", "name", "version", "description", "author", "homepage", "repository", "license", "keywords", "extensions"})

    def test_marketplaces_point_to_real_folders_with_skills(self):
        for name, source in ((".agents/plugins/marketplace.json", lambda e: e["source"]["path"]), (".cursor-plugin/marketplace.json", lambda e: e["source"])):
            market = library.read_json(ROOT / name)
            for entry in market["plugins"]:
                with self.subTest(file=name, plugin=entry["name"]):
                    self.assertTrue(any((ROOT / source(entry)).glob("skills/*/SKILL.md")))
            self.assertNotIn("apei-all", [entry["name"] for entry in market["plugins"]], "no other host installs dependencies")

    def test_no_gemini_extension(self):
        # It would load hooks/ and agents/, which are written for Claude Code. See docs/install.md.
        self.assertFalse((ROOT / "gemini-extension.json").exists())

    def test_commands_and_plugins_in_the_docs_exist(self):
        plugins = {plugin.name: plugin for plugin in library.plugins()}
        for page in (*(ROOT / "docs").glob("*.md"), ROOT / "plugins/apei-all/README.md"):
            text = page.read_text(encoding="utf-8")
            for name, command in sorted(set(re.findall(r"/(apei[a-z-]*):([a-z0-9-]+)", text))):
                with self.subTest(page=page.name, command=f"/{name}:{command}"):
                    self.assertIn(name, plugins)
                    known = [skill.name for skill in plugins[name].skills] + [path.stem for path in plugins[name].folder.glob("workflows/*.js")]
                    self.assertIn(command, known)
            for name in sorted(set(re.findall(r"`(apei(?:-[a-z]+)?)`", text)) - {"apei-allow"}):
                with self.subTest(page=page.name, plugin=name):
                    self.assertIn(name, plugins)

    def test_output_style_keeps_the_coding_instructions(self):
        text = (ROOT / "output-styles/evidence.md").read_text(encoding="utf-8")
        self.assertIn("\nkeep-coding-instructions: true\n", text)
        self.assertNotIn("force-for-plugin", text)


class Fixture(unittest.TestCase):
    """A small library in a folder with a space and a non-ASCII letter."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base)
        self.root = self.base / "my lib é"
        self.plugin("", "core", [("alpha", {"scripts": True})])
        self.plugin("plugins/pack-one", "pack-one", [("beta", {})])
        self.plugin("plugins/apei-all", "apei-all", [], dependencies=[])
        self.write(".claude-plugin/marketplace.json", {
            "name": "market", "description": "A market.", "owner": {"name": "O"},
            "plugins": [{"name": "core", "description": "The core.", "source": "./"}], "renames": {"old": "core"}})
        for page, marker in (("context-cost", "context-cost"), ("evidence-status", "evidence-status")):
            self.write(f"docs/{page}.md", f"# T\n\n<!-- {marker}:start -->\n<!-- {marker}:end -->\n\nEnd.\n")

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

    def plugin(self, folder, name, skills, **more):
        prefix = folder + "/" if folder else ""
        self.write(prefix + ".claude-plugin/plugin.json", {
            "name": name, "displayName": "D", "description": f"Does {name}. More text.", "version": "1.2.3", "author": {"name": "A"},
            "homepage": "https://example.com", "repository": "https://example.com", "license": "MIT", "keywords": ["k"], "engines": {"claude-code": "*"}, **more})
        for skill, options in skills:
            self.skill(prefix, skill, **options)

    def skill(self, prefix, name, scripts=False, fields="", body="", title=None, sentence=True):
        text = f"---\nname: {title or name}\ndescription: Checks {name}. Use when asked.\n{fields}---\n\n# T\n\n"
        if scripts:
            self.write(f"{prefix}skills/{name}/scripts/x.py", "")
            text += "Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.\n\n" if sentence else ""
        self.write(f"{prefix}skills/{name}/SKILL.md", text + body)

    def tool(self, tool, *args):
        return run(tool, "--root", str(self.root), *args)

    def json(self, name):
        return library.read_json(self.root / name)


class Manifests(Fixture):
    def test_build_then_check(self):
        code, output = self.tool(build_manifests, "--check")
        self.assertEqual(code, 1)
        self.assertIn("out of date: plugin.json", output)
        self.assertFalse((self.root / "plugin.json").exists(), "--check wrote a file")
        self.assertEqual(self.tool(build_manifests)[0], 0)
        self.assertEqual(self.tool(build_manifests, "--check")[0], 0)

        self.assertEqual(set(self.json("plugin.json")) - {"$schema"}, set(build_manifests.AGENT_PLUGINS_FIELDS))
        self.assertEqual(self.json("plugins/apei-all/.claude-plugin/plugin.json")["dependencies"], ["core", "pack-one"])
        market = self.json(".claude-plugin/marketplace.json")
        self.assertEqual([entry["name"] for entry in market["plugins"]], ["core", "pack-one", "apei-all"])
        self.assertEqual(market["plugins"][0]["description"], "The core.", "a text written by hand was replaced")
        self.assertEqual((market["plugins"][1]["description"], market["renames"]), ("Does pack-one.", {"old": "core"}))
        for name in (".agents/plugins/marketplace.json", ".cursor-plugin/marketplace.json"):
            self.assertEqual([entry["name"] for entry in self.json(name)["plugins"]], ["core", "pack-one"])

    def test_new_version_and_new_pack_make_it_out_of_date(self):
        self.tool(build_manifests)
        self.plugin("", "core", [], version="1.2.4")
        output = self.tool(build_manifests, "--check")[1]
        self.assertIn("out of date: plugin.json", output)
        self.assertIn("version 1.2.3, but the core plugin has 1.2.4", output)
        self.plugin("", "core", [])
        self.plugin("plugins/pack-two", "pack-two", [("gamma", {})])
        self.assertIn("out of date: .claude-plugin/marketplace.json", self.tool(build_manifests, "--check")[1])
        self.assertEqual(self.tool(build_manifests)[0], 0)
        self.assertIn("pack-two", self.json("plugins/apei-all/.claude-plugin/plugin.json")["dependencies"])

    def test_problems(self):
        self.tool(build_manifests)

        def expect(words):
            code, output = self.tool(build_manifests)
            self.assertEqual(code, 1, output)
            self.assertIn(words, output)

        steps = {
            "no .claude-plugin/plugin.json yet": lambda: (self.root / "plugins/pack-x/skills").mkdir(parents=True),
            "name is 'other', but the folder is 'pack-one'": lambda: self.plugin("plugins/pack-one", "other", []),
            "version '1.2' is not X.Y.Z": lambda: self.plugin("plugins/pack-one", "pack-one", [], version="1.2"),
            "license is missing": lambda: self.plugin("plugins/pack-one", "pack-one", [], license=""),
            "author may only have": lambda: self.plugin("plugins/pack-one", "pack-one", [], author={"name": "A", "phone": "1"}),
            "name is 'gamma', but the folder is 'beta'": lambda: self.skill("plugins/pack-one/", "beta", title="gamma"),
            "add \"Outside Claude Code": lambda: self.skill("plugins/pack-one/", "beta", scripts=True, sentence=False),
            "description has 1131 characters": lambda: self.write("plugins/pack-one/skills/beta/SKILL.md", "---\nname: beta\ndescription: " + "x" * 1131 + "\n---\n"),
            "skill alpha is in core and in pack-one": lambda: self.skill("plugins/pack-one/", "alpha"),
            "skills/empty: no SKILL.md": lambda: (self.root / "skills/empty").mkdir(),
        }
        for words, step in steps.items():
            with self.subTest(words=words):
                saved = self.base / "saved"
                shutil.copytree(self.root, saved)
                step()
                expect(words)
                shutil.rmtree(self.root)
                saved.rename(self.root)

    def test_marketplace_entries_without_folder_or_with_another_source(self):
        self.tool(build_manifests)
        market = self.json(".claude-plugin/marketplace.json")
        market["plugins"][1]["source"] = "./plugins/wrong"
        market["plugins"].append({"name": "ghost", "description": "Gone.", "source": "./plugins/ghost"})
        market["renames"]["older"] = "nobody"
        self.write(".claude-plugin/marketplace.json", market)
        output = self.tool(build_manifests, "--check")[1]
        for words in ("ghost has no folder", "expected './plugins/pack-one'", "renames sends older to nobody"):
            self.assertIn(words, output)

    def test_unreadable_manifest_is_not_a_pass(self):
        self.write("plugins/pack-one/.claude-plugin/plugin.json", "{")
        code, output = self.tool(build_manifests, "--check")
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", output)


class ContextCost(Fixture):
    def test_table_budget_and_hidden_skills(self):
        self.assertEqual(self.tool(context_cost, "--check")[0], 1)
        self.assertEqual(self.tool(context_cost)[0], 0)
        self.assertEqual(self.tool(context_cost, "--check")[0], 0)
        page = (self.root / "docs/context-cost.md").read_text(encoding="utf-8")
        entry = "- pack-one:beta: Checks beta. Use when asked."
        self.assertIn(f"| `pack-one` | 1 | 0 | {len(entry)} | {round(len(entry) / 4)} | 600 |", page)
        self.assertTrue(page.startswith("# T\n") and page.endswith("End.\n"))

        self.skill("plugins/pack-one/", "beta", fields="disable-model-invocation: true\n")
        self.tool(context_cost)
        self.assertIn("| `pack-one` | 1 | 0 | 0 | 0 |", (self.root / "docs/context-cost.md").read_text(encoding="utf-8"))

        # One entry never counts more than the 1,536 characters that Claude Code lists, so two are needed to pass 600 tokens.
        for name in ("beta", "gamma"):
            self.skill("plugins/pack-one/", name, fields="when_to_use: " + "y" * 9000 + "\n")
        code, output = self.tool(context_cost)
        self.assertEqual(code, 1)
        self.assertRegex(output, r"pack-one +77\d of 600 tokens +OVER BUDGET")

    def test_missing_markers_and_broken_frontmatter(self):
        self.write("skills/alpha/SKILL.md", "no frontmatter")
        code, output = self.tool(context_cost)
        self.assertEqual(code, 2)
        self.assertIn("skills/alpha/SKILL.md: no frontmatter", output)
        self.write("docs/context-cost.md", "# T\n")
        self.assertEqual(self.tool(context_cost)[0], 2)


class EvidenceStatus(Fixture):
    def cells(self, body):
        self.skill("plugins/pack-one/", "beta", body=body)
        self.assertEqual(self.tool(evidence_status)[0], 0)
        page = (self.root / "docs/evidence-status.md").read_text(encoding="utf-8")
        row = next(line for line in page.splitlines() if line.startswith("| [`beta`]"))
        return [cell.strip() for cell in re.split(r"(?<!\\)\|", row)[2:-1]]

    def test_notes(self):
        self.assertEqual(self.cells("Text.\n"), ["judgment", "-", "not measured"])
        self.assertEqual(self.cells("## Measured\n\nOn 24 December 2026, on 3 projects: 1 HIGH.\nTwo were read.\n\n## Limits\n\nNone of 9.\n"),
                         ["judgment", "24 December 2026", "On 24 December 2026, on 3 projects: 1 HIGH. Two were read."])
        self.assertEqual(self.cells("Tested with tables. Measured on 1 May 2027: `a | b` in [x](y.md).\n\n## Remember\n\nEnd.\n"),
                         ["judgment", "1 May 2027", "Measured on 1 May 2027: `a \\| b` in x."])

    def test_notes_without_real_projects_are_marked(self):
        self.skill("plugins/pack-one/", "flaky-check", body="## Measured\n\nOn 24 December 2026 we compared the formula.\n")
        self.cells("## Measured\n\nOn 24 December 2026, on 3 projects: 1 HIGH.\n")
        page = (self.root / "docs/evidence-status.md").read_text(encoding="utf-8")
        self.assertIn("1 of the measurements used formulas, simulations, or made-up data, not real projects: [`flaky-check`]", page)
        self.assertEqual(page.count("**No real projects.**"), 1)

    def test_long_notes_are_cut_at_a_sentence_and_marked(self):
        cell = self.cells("## Measured\n\n1 May 2027, first.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n" + "A sentence that goes on for a while here. " * 30)[2]
        self.assertTrue(cell.startswith("1 May 2027, first. [table] A sentence"))
        self.assertTrue(cell.endswith("while here. […]"))
        self.assertLess(len(cell), 520)

    def test_check_mode(self):
        self.assertEqual(self.tool(evidence_status, "--check")[0], 1)
        self.tool(evidence_status)
        self.assertEqual(self.tool(evidence_status, "--check")[0], 0)
        page = (self.root / "docs/evidence-status.md").read_text(encoding="utf-8")
        self.assertIn("2 skills: 1 run a script, and 0 of those have a measurement.", page)


if __name__ == "__main__":
    unittest.main()
