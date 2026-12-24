"""The hooks in .pre-commit-hooks.yaml. pre-commit itself is not needed: git and the entry script are.

    python -m unittest discover -s tests
"""

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "shared"))

import apei_yaml  # noqa: E402
from test_hooks import BASH, ROOT, path_with_the_windows_placeholder  # noqa: E402
from test_scripts import TempCase, write  # noqa: E402

RUN = ROOT / "hooks" / "pre-commit" / "run.sh"
TEST = "import x\n\n{}def test_a():\n    assert x.f() == 1\n\n\ndef test_b():\n    assert x.f() == 2\n"
MARK = "@pytest.mark." + "skip\n"


class Manifest(unittest.TestCase):
    def setUp(self):
        self.hooks = list(apei_yaml.load((ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")))

    def test_every_entry_can_start(self):
        self.assertEqual([hook["id"] for hook in self.hooks], ["diff-integrity", "scan", "dependency-check"])
        known = {"id", "name", "description", "entry", "language", "files", "pass_filenames", "require_serial", "stages", "minimum_pre_commit_version"}
        for hook in self.hooks:
            script, check = hook["entry"].split()
            with self.subTest(hook=hook["id"]):
                self.assertLessEqual(set(hook), known)
                self.assertEqual((ROOT / script, check), (RUN, hook["id"]))
                self.assertEqual(hook["language"], "unsupported_script")
        if os.name != "nt":
            self.assertTrue(os.access(RUN, os.X_OK), "pre-commit refuses an entry that is not executable")

    def test_dependency_check_wakes_up_for_every_file_it_reads(self):
        text = (ROOT / "skills/dependency-check/scripts/dep_manifests.py").read_text(encoding="utf-8")
        names = re.findall(r'"([^"]+)": parse_', text[text.index("PARSERS = {"):text.index("UNREAD = ")])
        self.assertGreater(len(names), 15)
        pattern = re.compile(next(hook["files"] for hook in self.hooks if hook["id"] == "dependency-check"))
        for name in names + ["requirements-dev.txt", "requirements/base.in", "App.csproj", "gradle/libs.versions.toml", "x.gemspec"]:
            self.assertTrue(pattern.search("apps/a/" + name) and pattern.search(name), name)
        for name in ("package-lock.json", "src/setup.ts", "README.md", "my-package.json.bak"):
            self.assertFalse(pattern.search(name), name)


@unittest.skipUnless(BASH, "bash is required")
class Entry(TempCase):
    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *arguments], cwd=self.root, capture_output=True, check=True)

    def run_hook(self, *arguments, env=None):
        return subprocess.run([BASH, RUN.as_posix(), *arguments], cwd=self.root, capture_output=True, text=True, encoding="utf-8", timeout=120, env={**os.environ, **(env or {})})

    def test_diff_integrity(self):
        self.git("init", "-q")
        write(self.root, {"test_x.py": TEST.format("")})
        self.git("add", ".")
        out = self.run_hook("diff-integrity")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("first commit", out.stdout)
        self.git("commit", "-qm", "start")
        write(self.root, {"x.py": "def f():\n    return 1\n", "test_new.py": "import pytest\n\n\n" + MARK + "def test_z():\n    assert f() == 1\n"})
        self.git("add", "x.py")
        out = self.run_hook("diff-integrity")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("test_new.py", out.stdout, "this file is not part of the commit")
        write(self.root, {"test_x.py": TEST.format(MARK)})
        self.git("add", "test_x.py")
        out = self.run_hook("diff-integrity", "--exclude", "^docs/")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("test_x.py", out.stdout)
        out = self.run_hook("diff-integrity", env={"PATH": path_with_the_windows_placeholder(self.root / ".git" / "path")})
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)

    def test_scan_and_unknown(self):
        self.git("init", "-q")
        write(self.root, {"a.py": "breakpoint()\n", "b.py": "x = 1\n"})
        self.assertEqual(self.run_hook("scan", "b.py").returncode, 0)
        self.assertEqual(self.run_hook("scan", "a.py", "b.py").returncode, 1)
        self.git("add", ".")
        self.git("commit", "-qm", "start")
        self.assertEqual(self.run_hook("something").returncode, 2)


if __name__ == "__main__":
    unittest.main()
