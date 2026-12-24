"""Tests for skills/skill-audit/scripts/audit.py. No network, standard library only."""

import importlib.util
import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write  # noqa: E402

FOLDER = Path(__file__).resolve().parent.parent / "skills" / "skill-audit" / "scripts"
sys.dont_write_bytecode = True


def load():
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("skill_audit_script", FOLDER / "audit.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))


TOOL = load()
GOOD = "Extracts tables from PDF files. Use when the user asks to read a PDF."


def skill(description=GOOD, name="x", extra="", body="# Title\n"):
    lines = [f"name: {name}"] + ([f"description: {description}"] if description else []) + ([extra] if extra else [])
    return "---\n" + "\n".join(lines) + "\n---\n\n" + body


class SkillAudit(TempCase):
    def audit(self, files, *args, paths=("skills",)):
        write(self.root, files)
        with mock.patch.object(Path, "home", return_value=self.root / "home"):
            code, out = call_main(TOOL, *[self.root / p for p in paths], "--format", "json", *args)
        return code, json.loads(out)

    def rules(self, text, *args, folder="x", root="skills"):
        shutil.rmtree(self.root / root, ignore_errors=True)
        code, report = self.audit({f"{root}/{folder}/SKILL.md": text}, *args, paths=(root,))
        return {f["rule"] for f in report["findings"]}

    def test_what_and_when_is_clean(self):
        for description in (GOOD, "Finds dead links in Markdown files; run this before a release or when a link check fails.",
                            "Formats commit messages. For requests such as \"write my commit message\".",
                            "Explains why a build fails when it passes the first time then fails next run."):
            self.assertEqual(self.rules(skill(f"'{description}'")), set(), description)

    def test_missing_halves(self):
        self.assertEqual(self.rules(skill("Extracts tables from PDF files and saves them as CSV.")), {"missing-when"})
        self.assertEqual(self.rules(skill("Use when authentication fails, or a login loops.")), {"missing-what"})
        self.assertEqual(self.rules(skill("Extracts tables from PDF files.", extra="when_to_use: read a PDF, get a table")), set())
        self.assertEqual(self.rules(skill("Extracts tables from PDF files.", extra="disable-model-invocation: true")), set(), "nobody matches requests against it")
        self.assertEqual(self.rules(skill("Extrae las tablas de los documentos y las guarda como texto separado por comas en una carpeta nueva.")), set(), "not judged: not English")

    def test_steps_need_a_real_list(self):
        self.assertIn("lists-steps", self.rules(skill("'Use when shipping. First run the tests, then build, and finally publish the image.'")))
        self.assertIn("lists-steps", self.rules(skill("'Ships code: 1) test 2) build 3) publish. Use when asked.'")))
        self.assertNotIn("lists-steps", self.rules(skill("'Hardens a repo. Use when you need to: (1) audit it (2) add tests (3) raise the level.'")))
        self.assertNotIn("lists-steps", self.rules(skill("'Use when a test passes once and then fails. Finds the shared state.'")))

    def test_invalid_yaml(self):
        code, report = self.audit({"skills/x/SKILL.md": skill('"Use when x', extra="license: MIT")})
        self.assertEqual((code, report["findings"][0]["rule"]), (1, "invalid-yaml"))
        code, report = self.audit({"skills/x/SKILL.md": skill('Reads PDFs. Use when: foo: bar "x')})
        self.assertEqual((code, [(f["severity"], f["rule"]) for f in report["findings"]]), (0, [("MEDIUM", "invalid-yaml")]), "Claude Code repairs this one, others do not")
        self.assertEqual(self.rules("# No frontmatter\n"), {"no-frontmatter"})
        self.assertEqual(self.rules("---\r\nname: x\r\ndescription: " + GOOD + "\r\n---\r\n\r\nText\r\n"), set(), "Windows line endings")
        self.assertEqual(self.rules("---\r\nname: x\r\ndescription: Reads logs: finds errors. Use when a log is long.\r\n---\r\n\r\nText\r\n"), {"invalid-yaml"}, "both, and the name is fine")
        broken = self.audit({"skills/x/SKILL.md": "---\nname: x\ndescription: Reads logs: finds errors.\n  Use when a log is long.\n---\n\nText\n"})[1]["findings"]
        self.assertEqual([(f["severity"], f["rule"], f["line"]) for f in broken], [("HIGH", "invalid-yaml", 3)], "Claude Code drops every field of this one")

    def test_fields(self):
        for wrong in ("argument_hint: a", "allowedTools: Read", "tools: Read, Grep", "triggers: [pdf]"):
            self.assertEqual(self.rules(skill(extra=wrong)), {"misspelled-field"}, wrong)
        self.assertEqual(self.rules(skill("", extra="descripton: Reads files when asked")), {"misspelled-field", "missing-description"})
        for own in ("version: 1.0.0", "tags: [pdf]", "tools: [cursor, codex]", "argument-hint: '[file]'", "metadata:\n  tools: Read"):
            self.assertEqual(self.rules(skill(extra=own)), set(), own)
        self.assertEqual(self.rules(skill(extra="argument-hint: '[file]'"), "--portable"), {"not-portable"})
        self.assertEqual(self.rules(skill(extra="license: MIT\ncompatibility: needs git"), "--portable"), set())

    def test_limits(self):
        long = "Reads files when asked. " + "word " * 230
        self.assertEqual(self.rules(skill(long)), {"description-length"})
        self.assertEqual(self.rules(skill(extra="when_to_use: " + "word " * 320)), {"listing-cut"})
        self.assertEqual(self.rules(skill(name="a" * 65), folder="a" * 65), {"name-length"})
        self.assertEqual(self.rules(skill(body="line\n" * 501)), {"long-body"})
        self.assertEqual(self.rules(skill(body="line\n" * 400)), set())

    def test_names(self):
        self.assertEqual(self.rules(skill(name="y")), {"name-mismatch"})
        self.assertEqual(self.rules(skill(name="PDF_Reader"), folder="PDF_Reader"), {"name-format"})
        self.assertEqual(self.rules(skill(name='"x\\u200b"')), {"refused-name"})
        self.assertEqual(self.rules(skill(name="doctor"), folder="doctor", root=".claude/skills"), {"builtin-name"})
        self.assertEqual(self.rules(skill(name="ship"), folder="ship", root=".claude/skills") & {"reserved-name"}, {"reserved-name"})

    def test_plugin_skill_may_use_a_builtin_name(self):
        write(self.root, {"p/.claude-plugin/plugin.json": "{}"})
        self.assertEqual(self.rules(skill(name="doctor"), folder="doctor", root="p/skills"), set())
        self.assertEqual(self.rules(skill(name="verify"), folder="verify", root="s/.claude/skills"), set(), "the docs tell projects to have one")

    def test_links(self):
        body = "[a](references/here.md#part) [b](https://x.example/y.md) [c](#top) [text](url) `references/{name}.md`\n\n```\n[d](references/gone.md)\n```\n" \
               "For example `references/finance.md`. Run `${CLAUDE_SKILL_DIR}/scripts/run.py` and see `references/other.md`.\n"
        code, report = self.audit({"skills/x/SKILL.md": skill(body=body), "skills/x/references/here.md": "x", "skills/x/scripts/run.py": "",
                                   "skills/y/SKILL.md": skill(name="y", description="Deploys a website. Use when asked to deploy."), "skills/y/references/other.md": "x"})
        self.assertEqual((code, report["findings"]), (0, []))
        code, report = self.audit({"skills/x/SKILL.md": skill(body="[a](references/gone.md)\n\n```bash\npython3 \"${CLAUDE_SKILL_DIR}/scripts/gone.py\" .\n```\n\nRead `references/lost.md`.\n")})
        self.assertEqual([(f["severity"], f["line"]) for f in report["findings"]], [("HIGH", 6), ("HIGH", 9), ("MEDIUM", 12)])

    def test_nested_skill(self):
        _, report = self.audit({".claude/skills/group/x/SKILL.md": skill(), ".claude/skills/y/SKILL.md": skill(name="y", description="Deploys a website. Use when asked to deploy."),
                                ".claude/skills/y/templates/demo/SKILL.md": "a template"}, paths=(".claude/skills",))
        self.assertEqual([(f["rule"], f["path"].split("/skills/")[1]) for f in report["findings"]], [("nested-skill", "group/x/SKILL.md")])
        write(self.root, {"p/.claude-plugin/plugin.json": '{"skills": ["./skills/group"]}'})
        self.assertEqual(self.rules(skill(), folder="group/x", root="p/skills"), set(), "the manifest names the folder")

    def test_personal_skill_hides_the_project_one(self):
        files = {"home/.claude/skills/x/SKILL.md": skill("Reads PDFs. Use when asked to."), "repo/.claude/skills/x/SKILL.md": skill()}
        code, report = self.audit(files, paths=("home/.claude/skills", "repo/.claude/skills"))
        self.assertEqual((code, [(f["severity"], f["rule"]) for f in report["findings"]]), (1, [("HIGH", "shadowed-skill")]))
        code, report = self.audit({"a/skills/x/SKILL.md": skill(), "b/skills/x/SKILL.md": skill()}, paths=("a/skills", "b/skills"))
        self.assertEqual((code, report["findings"]), (0, []), "plugin skills carry the name of their plugin")

    def test_skills_from_claude_ai_are_left_alone(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        place = "home/.claude/skills/synced/1f0a/"
        files = {place + "docs/SKILL.md": skill("Makes documents.", "docs"), place + "deep-research/SKILL.md": skill("Researches.", "deep-research"),
                 "home/.claude/skills/synced/.bucket/x/SKILL.md": skill(), "home/.claude/skills/x/SKILL.md": skill()}
        code, report = self.audit(files, paths=())
        self.assertEqual((code, report["checked"], report["findings"]), (0, 1, []))
        self.assertIn("2 skill(s) synced from claude.ai", " ".join(report["notes"]))
        _, report = self.audit({}, paths=("home/.claude/skills/synced/1f0a",))
        self.assertEqual({f["rule"] for f in report["findings"]}, {"missing-when"}, "named on purpose, it is read, without advice to move it")
        self.assertIn("nested-skill", {f["rule"] for f in self.audit({"home/.claude/skills/group/y/SKILL.md": skill(name="y")}, paths=("home/.claude/skills",))[1]["findings"]})

    def test_another_configuration_folder(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        files = {"home/.claude/skills/x/SKILL.md": skill(), "work/skills/y/SKILL.md": skill(name="y"), "work/skills/doctor/SKILL.md": skill("Deploys a website. Use when asked to deploy.", "doctor")}
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "work")}):
            code, report = self.audit(files, paths=())
            self.assertEqual((report["checked"], [f["rule"] for f in report["findings"]]), (2, ["builtin-name"]))
            _, report = self.audit({"repo/.claude/skills/y/SKILL.md": skill("Reads PDFs. Use when asked.", "y")}, paths=("work/skills", "repo/.claude/skills"))
            self.assertIn("shadowed-skill", {f["rule"] for f in report["findings"]})
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "~/work"}):
            self.assertIn("does not expand", " ".join(self.audit({}, paths=())[1]["notes"]))

    def test_overlap(self):
        a = "Generates the weekly sales report from CRM exports with charts, totals, targets, regional forecasts, churn, margins, and pipeline value. Use when the user asks for sales numbers."
        files = {"skills/sales-report/SKILL.md": skill(a, "sales-report"), "skills/sales-summary/SKILL.md": skill(a, "sales-summary"),
                 "skills/pdf/SKILL.md": skill(name="pdf"), "skills/deploy/SKILL.md": skill("Deploys the website to staging. Use when asked to deploy.", "deploy")}
        _, report = self.audit(files)
        self.assertEqual({f["rule"] for f in report["findings"]}, {"overlapping-description"})
        self.assertIn("sales-report / sales-summary", "\n".join(report["notes"]))
        files.pop("skills/sales-summary/SKILL.md")
        (self.root / "skills/sales-summary/SKILL.md").unlink()
        self.assertEqual(self.audit(files)[1]["findings"], [])

    def test_budget(self):
        words = "alpha beta gamma delta epsilon zeta eta theta iota kappa lamda mu".split()
        files = {f"skills/s{i}/SKILL.md": skill(f"Handles {words[i]} files. Use when asked. " + f"{words[i]}{i} " * 100, f"s{i}") for i in range(12)}
        _, report = self.audit(files)
        self.assertEqual({f["rule"] for f in report["findings"]}, {"listing-budget"})
        self.assertIn("most expensive", "\n".join(report["notes"]))
        self.assertEqual(self.audit(files, "--context", "1000000")[1]["findings"], [])

    def test_not_utf8_is_a_finding_not_a_crash(self):
        path = self.root / "skills" / "ä b" / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(skill("Liest Dateien f\u00fcr PDF. Use when asked.", "ä b").encode("latin-1"))
        code, report = self.audit({})
        self.assertEqual(code, 1)
        self.assertIn("not-utf8", {f["rule"] for f in report["findings"]})

    def test_nothing_checked(self):
        self.assertEqual(self.audit({"skills/README.md": "x"})[0], 2)
        self.assertEqual(self.audit({"skills/x/SKILL.md": skill()}, paths=("skills", "missing"))[0], 2)

    def test_allow_comment_and_strict(self):
        text = skill("Extracts tables from PDF files.").replace("description:", "# apei-allow: only people start it\ndescription:")
        self.assertEqual(self.rules(text), set())
        self.assertEqual(self.audit({"skills/x/SKILL.md": skill(extra="tools: Read, Grep")}, "--strict")[0], 1)


if __name__ == "__main__":
    unittest.main()
