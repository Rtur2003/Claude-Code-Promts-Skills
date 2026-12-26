"""Tests for changelog-from-commits (what it keeps, which range it takes, when it refuses) and for handoff in a shallow clone. No network."""

import subprocess
import unittest

from test_hooks import BASH
from test_scripts import SKILLS, TempCase

SCRIPT = SKILLS / "changelog-from-commits" / "scripts" / "generate.sh"


@unittest.skipUnless(BASH, "bash is required")
class Changelog(TempCase):
    def commit(self, *messages):
        for message in messages:
            self.git("commit", "-q", "--allow-empty", "-m", message)

    def run_in(self, folder, *args):
        return subprocess.run([BASH, SCRIPT.as_posix(), *args], cwd=folder, capture_output=True, text=True, encoding="utf-8", timeout=120)

    def setUp(self):
        super().setUp()
        self.repo = self.root / "my repo é"
        self.repo.mkdir()
        self.root, self.top = self.repo, self.root
        self.git("init", "-q", "-b", "main")

    def test_the_footer_text_is_kept(self):
        self.commit("feat: footer\n\nSome body text.\n\nBREAKING CHANGE: the config moved\nto another file.\nNote: rename it by hand\n\nSigned-off-by: a <a@example.invalid>\nRefs: #12",
                    "fix!: only a mark", "chore: two\n\nBREAKING-CHANGE: first\nBREAKING CHANGE:\n  second")
        out = self.run_in(self.repo).stdout
        breaking = out.split("###")[0]
        self.assertRegex(breaking, r"- feat: footer \(\w+\)\n  the config moved\n  to another file\.\n  Note: rename it by hand\n")
        self.assertRegex(breaking, r"- fix!: only a mark \(\w+\)\n")
        self.assertRegex(breaking, r"- chore: two \(\w+\)\n  first\n  second\n")
        for other in ("Signed-off-by", "Refs", "Some body text"):
            self.assertNotIn(other, out)

    def test_ordinary_text_about_breaking_changes_is_not_one(self):
        self.commit("docs: explain\n\nThis is not a BREAKING CHANGE: it only says so.")
        self.assertNotIn("BREAKING CHANGES", self.run_in(self.repo).stdout)

    def test_unfinished_tags_do_not_start_the_range(self):
        self.commit("feat: one")
        self.git("tag", "v1.2.0")
        self.commit("feat: two")
        self.git("tag", "v2-rc")
        self.commit("feat: three")
        self.git("tag", "nightly")
        self.commit("feat: four")
        result = self.run_in(self.repo)
        self.assertEqual([word in result.stdout for word in ("one", "two", "three", "four")], [False, True, True, True])
        self.assertIn("range: v1.2.0..HEAD", result.stderr)
        self.assertIn("nightly, v2-rc", result.stderr)
        self.git("tag", "pkg-3.0.0")
        self.commit("fix: five")
        self.assertIn("range: pkg-3.0.0..HEAD", self.run_in(self.repo).stderr)
        self.assertNotIn("range:", self.run_in(self.repo, "nightly").stderr, "an explicit start needs no comment")

    def test_without_a_release_tag_it_says_so(self):
        self.commit("feat: one")
        self.git("tag", "nightly")
        self.commit("feat: two")
        result = self.run_in(self.repo)
        self.assertIn("one", result.stdout)
        self.assertIn("whole history", result.stderr)
        self.assertIn("nightly", result.stderr)

    def test_reverts(self):
        self.commit("feat: z", 'Revert "feat: z"\n\nThis reverts commit 0123456789abcdef0123456789abcdef01234567.', "Reverting is hard")
        out = self.run_in(self.repo).stdout
        self.assertRegex(out, r'### Reverts\n\n- Revert "feat: z" \(\w+, reverts 0123456\w*\)\n')
        self.assertRegex(out, r"### Other\n\n- Reverting is hard")

    def test_a_shallow_clone_is_not_silently_partial(self):
        self.commit("feat: one", "feat: two", "feat: three")
        clone = self.top / "clone"
        subprocess.run(["git", "clone", "-q", "--depth", "2", self.repo.as_uri(), str(clone)], check=True, capture_output=True)
        cut = self.run_in(clone)
        self.assertEqual((cut.returncode, cut.stdout), (2, ""))
        self.assertIn("--unshallow", cut.stderr)
        inside = self.run_in(clone, "HEAD~1")
        self.assertEqual(inside.returncode, 0, inside.stderr)
        self.assertIn("three", inside.stdout)

    def test_what_cannot_be_read(self):
        self.commit("feat: one")
        self.assertEqual(self.run_in(self.repo, "HEAD", "no-such").returncode, 2)
        empty = self.run_in(self.repo, "HEAD", "HEAD")
        self.assertEqual((empty.returncode, empty.stdout), (0, ""))
        self.assertIn("No commits in range", empty.stderr)
        self.assertEqual(self.run_in(self.top).returncode, 2)


class HandoffInAShallowClone(TempCase):
    def test_a_commit_beyond_the_cut_is_not_called_foreign(self):
        source = self.root / "source"
        source.mkdir()
        top, self.root = self.root, source
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "one")
        self.assertEqual(self.script("handoff", "handoff.py", "--new", "note.md").returncode, 0)
        for message in ("two", "three"):
            self.git("commit", "-q", "--allow-empty", "-m", message)
        clone = top / "clone"
        subprocess.run(["git", "clone", "-q", "--depth", "1", source.as_uri(), str(clone)], check=True, capture_output=True)
        (clone / "note.md").write_bytes((source / "note.md").read_bytes())
        self.root = clone
        result = self.script("handoff", "handoff.py", "--check", "note.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not in this shallow clone", result.stdout)
        self.assertNotIn("not part of the current branch", result.stdout)


if __name__ == "__main__":
    unittest.main()
