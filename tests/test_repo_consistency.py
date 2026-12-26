"""Keeps the catalogs, copies, and counts in this repository in agreement with the files."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
MARKET = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
SKILLS = sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md"))
AGENTS = sorted(p.stem for p in (ROOT / "agents").glob("*.md"))


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class Consistency(unittest.TestCase):
    def test_version_matches_the_changelog(self):
        released = re.search(r"^## \[(\d+\.\d+\.\d+)\]", read("CHANGELOG.md"), re.M).group(1)
        self.assertEqual(PLUGIN["version"], released)

    def test_plugin_names(self):
        folders = {path.name for path in (ROOT / "plugins").iterdir() if path.is_dir()}
        self.assertEqual({p["name"] for p in MARKET["plugins"]}, {PLUGIN["name"], *folders})
        for plugin in MARKET["plugins"]:
            self.assertIsNone(re.match(r"(claude|anthropics?|cc-plugin)-", plugin["name"]), "reserved prefix; `claude plugin validate` rejects it")

    def test_hook_scripts_exist_and_paths_are_quoted(self):
        hooks = read("hooks/hooks.json")
        for script in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)", hooks):
            self.assertTrue((ROOT / script).is_file(), script)
        self.assertEqual(hooks.count("${CLAUDE_PLUGIN_ROOT}"), hooks.count('\\"${CLAUDE_PLUGIN_ROOT}'), "an unquoted path breaks when it contains a space")

    def test_catalogs_name_every_skill_and_agent(self):
        for name in ("README.md", "REPOSITORY-MAP.md", "llms.txt"):
            text = read(name)
            for item in SKILLS + AGENTS:
                with self.subTest(file=name, item=item):
                    self.assertIn(item, text)

    def test_every_pack_and_its_skills_are_listed(self):
        router, index, readme, repository_map = (read(name) for name in ("skills/find-prompt/SKILL.md", "llms.txt", "README.md", "REPOSITORY-MAP.md"))
        for pack in sorted((ROOT / "plugins").iterdir()):
            own = read(f"plugins/{pack.name}/README.md")
            for text, where in ((index, "llms.txt"), (readme, "README.md"), (repository_map, "REPOSITORY-MAP.md")):
                with self.subTest(pack=pack.name, file=where):
                    self.assertIn(pack.name, text)
            for skill in sorted(path.parent.name for path in pack.glob("skills/*/SKILL.md")):
                with self.subTest(pack=pack.name, skill=skill):
                    self.assertIn(skill, own)
                    for text in (router, readme):
                        self.assertIn(f"`{skill}`", text)
                    self.assertIn(f"/skills/{skill}/", index)
                    self.assertTrue(list(pack.glob(f"evals/*/graders/{skill}-fired.md")), "no eval case that should load it")

    def test_stated_counts(self):
        packs = len(list((ROOT / "plugins").glob("*/skills/*/SKILL.md")))
        prompts = len([p for p in (ROOT / "prompts/english/agents").glob("*.md") if p.name != "INDEX.md"])
        self.assertIn(f"{len(SKILLS) + packs} skills in ten plugins", read("README.md"))
        self.assertIn(f"with {packs} skills", read("CHANGELOG.md"))
        self.assertIn(f"{prompts} agent prompts", read("README.md"))
        self.assertIn(f"{len(SKILLS)} skills", read("REPOSITORY-MAP.md"))

    def test_secret_rules_are_the_same_in_both_places(self):
        self.assertEqual(read("hooks/scripts/lib/secrets.awk"), read("skills/deterministic-checks/scripts/secrets.awk"))

    def test_copies_of_shared_code_are_current(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools/sync_shared.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + "run: python tools/sync_shared.py")

    def test_shell_and_awk_files_use_unix_line_endings(self):
        for folder in ("hooks", "skills", "plugins", ".claude"):
            for path in (*(ROOT / folder).rglob("*.sh"), *(ROOT / folder).rglob("*.awk")):
                with self.subTest(file=path.name):
                    self.assertNotIn(b"\r\n", path.read_bytes())

    def test_awk_stays_portable(self):
        # macOS ships an awk without gawk extensions, and older mawk has no {n} intervals.
        for path in (ROOT / "hooks/scripts/lib").glob("*.awk"):
            code = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
            with self.subTest(file=path.name):
                self.assertNotRegex(code, r"\b(gensub|strftime|systime|asorti?|PROCINFO|IGNORECASE)\b")
                self.assertNotRegex(code, r"[\])*+a-z]\{\d+(,\d*)?\}")


if __name__ == "__main__":
    unittest.main()
