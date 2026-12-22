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
SKILLS = sorted(p.parent.name for p in (ROOT / ".claude/skills").glob("*/SKILL.md"))
AGENTS = sorted(p.stem for p in (ROOT / ".claude/agents").glob("*.md"))


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class Consistency(unittest.TestCase):
    def test_version_matches_the_changelog(self):
        released = re.search(r"^## \[(\d+\.\d+\.\d+)\]", read("CHANGELOG.md"), re.M).group(1)
        self.assertEqual(PLUGIN["version"], released)

    def test_plugin_name(self):
        self.assertEqual([p["name"] for p in MARKET["plugins"]], [PLUGIN["name"]])
        self.assertIsNone(re.match(r"(claude|anthropics?|cc-plugin)-", PLUGIN["name"]), "reserved prefix; `claude plugin validate` rejects it")

    def test_every_agent_is_registered(self):
        self.assertEqual(sorted(Path(p).stem for p in PLUGIN["agents"]), AGENTS)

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

    def test_stated_counts(self):
        for path in (*ROOT.glob("*.md"), ROOT / "llms.txt"):
            if path.name == "CHANGELOG.md":
                continue
            for count in re.findall(r"\b(\d+) (?:bundled |Claude Code )?skills\b", path.read_text(encoding="utf-8")):
                with self.subTest(file=path.name):
                    self.assertEqual(int(count), len(SKILLS))

    def test_secret_rules_are_the_same_in_both_places(self):
        self.assertEqual(read("hooks/scripts/lib/secrets.awk"), read(".claude/skills/deterministic-checks/scripts/secrets.awk"))

    def test_cross_agent_copies_are_current(self):
        result = subprocess.run([sys.executable, str(ROOT / ".agents/skills/sync.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + "run: python .agents/skills/sync.py")

    def test_shell_and_awk_files_use_unix_line_endings(self):
        for folder in ("hooks", ".claude", ".agents"):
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
