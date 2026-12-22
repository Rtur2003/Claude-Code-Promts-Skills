"""Tests for the scripts of test-first and handoff. No network, standard library only."""

import os
import shutil
import subprocess
import sys
import unittest

from test_scripts import TempCase, load, write

PYTHON = f'"{sys.executable}"'


class ProveTest(TempCase):
    def prove(self, *args, module="test_pay"):
        result = self.script("test-first", "prove_test.py", "--cmd", f"{PYTHON} -m unittest {module}", *args)
        return result.returncode, result.stdout + result.stderr

    def setUp(self):
        super().setUp()
        write(self.root, {
            "pay.py": "def fee(x):\n    return x\n",
            "test_pay.py": "import unittest\nimport pay\n\nclass T(unittest.TestCase):\n    def test_zero(self):\n        self.assertEqual(pay.fee(0), 0)\n",
            ".gitignore": "node_modules/\n",
        })
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def add_test(self, line):
        path = self.root / "test_pay.py"
        path.write_text(path.read_text() + f"\n    def test_new(self):\n        {line}\n", newline="\n")

    def test_verdicts(self):
        code, output = self.prove()
        self.assertEqual(code, 2, output)
        self.assertIn("no changed test files", output)

        write(self.root, {"pay.py": "def fee(x):\n    return x * 2\n"})
        self.add_test("self.assertEqual(pay.fee(0), 0)")
        code, output = self.prove()
        self.assertEqual(code, 1, output)
        self.assertIn("also pass without the change to pay.py", output)

        # Installed packages are linked into the copy, and survive its removal.
        write(self.root, {"node_modules/dep/index.js": "keep me"})
        self.add_test("import os; self.assertTrue(os.path.exists('node_modules/dep/index.js')); self.assertEqual(pay.fee(2), 4)")
        code, output = self.prove()
        self.assertEqual(code, 0, output)
        self.assertIn("PROVEN: the tests fail without the change", output)
        self.assertIn("2 != 4", output)
        self.assertEqual((self.root / "node_modules/dep/index.js").read_text(), "keep me")
        self.assertEqual((self.root / "pay.py").read_text(), "def fee(x):\n    return x * 2\n")
        worktrees = os.listdir(self.root / ".git" / "worktrees") if (self.root / ".git" / "worktrees").exists() else []
        self.assertEqual(worktrees, [])

    def test_branch_missing_name_and_failures(self):
        self.git("switch", "-qc", "feature")
        write(self.root, {
            "refund.py": "def refund(x):\n    return -x\n",
            "test_refund.py": "import unittest\nimport refund\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(refund.refund(1), -1)\n",
        })
        self.git("add", ".")
        self.git("commit", "-qm", "refund")
        code, output = self.prove("--base", "trunk", module="test_refund")
        self.assertEqual(code, 0, output)
        self.assertIn("PROVEN, weakly", output)

        write(self.root, {"refund.py": "def refund(x):\n    return x\n"})
        code, output = self.prove("--base", "trunk", module="test_refund")
        self.assertEqual(code, 1, output)
        self.assertIn("fails with the change in place", output)

        self.assertEqual(self.prove("--base", "no-such-branch")[0], 2)
        write(self.root, {"refund.py": "def refund(x):\n    return -x\n"})
        empty = self.script("test-first", "prove_test.py", "--base", "trunk", "--cmd", f"{PYTHON} -c \"print('collected 0 items')\"")
        self.assertEqual(empty.returncode, 2, empty.stdout)
        missing = self.script("test-first", "prove_test.py", "--base", "trunk", "--cmd", "no-such-program-here")
        self.assertIn(missing.returncode, (1, 2), missing.stdout)

    def test_it_refuses_what_it_cannot_judge(self):
        write(self.root, {"pay.py": "def fee(x):\n    return x * 2\n", "run/tool.py": "", ".gitignore": "run/\n"})
        self.add_test("self.assertEqual(pay.fee(2), 4)")
        for command, reason in (
            ("npm ci && npm test", "installs packages"),
            ("uv sync; pytest", "installs packages"),
            (f'cd "{self.root}" && pytest', "names this folder"),
            (f"{PYTHON} run/tool.py", "does not track"),
        ):
            result = self.script("test-first", "prove_test.py", "--cmd", command)
            self.assertEqual(result.returncode, 2, command + result.stdout)
            self.assertIn(reason, result.stdout)
        for command in ("npm run install-check", "pnpm i18n:test", "npm test", "uv run pytest", "yarn test"):
            self.assertFalse(load("test-first", "prove_test.py").INSTALLS.search(command), command)
        result = self.script("test-first", "prove_test.py", "--timeout", "2", "--cmd", f'{PYTHON} -c "import time; time.sleep(60)"')
        self.assertEqual(result.returncode, 2)
        self.assertIn("did not finish", result.stdout)

    def test_it_leaves_other_git_state_alone(self):
        # Another worktree whose drive is offline, and the index that git hands to a pre-commit hook.
        other = self.root.parent / (self.root.name + "-other")
        self.addCleanup(shutil.rmtree, str(other) + "-offline", True)
        self.git("worktree", "add", "-q", "--detach", str(other))
        os.rename(other, str(other) + "-offline")
        write(self.root, {"pay.py": "def fee(x):\n    return x * 2\n", "test_old.py": "import unittest\n"})
        self.add_test("self.assertEqual(pay.fee(2), 4)")
        self.git("add", ".")
        before = subprocess.run(["git", "diff", "--cached", "--stat"], cwd=self.root, capture_output=True).stdout
        os.environ["GIT_INDEX_FILE"] = str(self.root / ".git" / "index")
        try:
            code, output = self.prove()
        finally:
            del os.environ["GIT_INDEX_FILE"]
        self.assertEqual(code, 0, output)
        self.assertEqual(subprocess.run(["git", "diff", "--cached", "--stat"], cwd=self.root, capture_output=True).stdout, before)
        self.assertEqual(len(os.listdir(self.root / ".git" / "worktrees")), 1)

    def test_a_deleted_test_does_not_count_as_a_failure(self):
        broken = "import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('old')\n"
        write(self.root, {"test_broken.py": broken})
        self.git("add", ".")
        self.git("commit", "-qm", "broken test")
        (self.root / "test_broken.py").unlink()
        write(self.root, {"pay.py": "def fee(x):\n    return x * 2\n"})
        self.add_test("self.assertEqual(1, 1)")
        result = self.script("test-first", "prove_test.py", "--tests", "./test_pay.py", "test_pay.py", "--cmd", f"{PYTHON} -m unittest discover")
        self.assertEqual(result.returncode, 0, "with explicit --tests the old test stays: " + result.stdout)
        result = self.script("test-first", "prove_test.py", "--cmd", f"{PYTHON} -m unittest discover")
        self.assertEqual(result.returncode, 1, result.stdout)

    def test_paths(self):
        tool = load("test-first", "prove_test.py")
        for path in ("src/pay.test.ts", "tests/pay.py", "pay_test.go", "src/PayTest.java", "test_pay.py", "a/__tests__/x.js", "spec/pay_spec.rb", "app/tests.py", "Tests/Pay.cs"):
            self.assertTrue(tool.TEST_PATH.search(path), path)
        for path in ("src/pay.ts", "src/latest.py", "contest/main.go", "src/inspect.ts", "attestation.py", "src/Manifest.java", "src/Audit.java", "Latest.php", "Commit.kt"):
            self.assertFalse(tool.TEST_PATH.search(path), path)


class Handoff(TempCase):
    def handoff(self, *args):
        result = self.script("handoff", "handoff.py", *args)
        return result.returncode, result.stdout + result.stderr

    def test_new_then_check(self):
        self.assertEqual(self.handoff("--new", "handoff.md")[0], 2)  # not a repository
        self.git("init", "-q", "-b", "trunk")
        write(self.root, {"src/a.py": "a = 1\n", "b--c.txt": "x\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "first `commit`")
        write(self.root, {"src/a.py": "a = 2\n", "b--c.txt": "y\n"})
        code, output = self.handoff("--new", "handoff.md")
        self.assertEqual(code, 0, output)
        note = self.root / "handoff.md"
        text = note.read_text(encoding="utf-8")
        self.assertIn("- `src/a.py`", text)
        self.assertNotIn("--", text.split("handoff-state")[1].split("-->")[0])
        self.assertEqual(self.handoff("--new", "handoff.md")[0], 2, "an existing note must not be overwritten")

        code, output = self.handoff("--check", "handoff.md")
        self.assertEqual(code, 1)
        self.assertIn("never filled in", output)
        blanks = load("handoff", "handoff.py").PLACEHOLDERS
        filled = "\n".join("- <https://example.com/issues/12>" if line in blanks else line for line in text.splitlines())
        note.write_text(filled, encoding="utf-8", newline="\n")
        self.assertEqual(self.handoff("--check", "handoff.md"), (0, "the repository is as the note describes\n"))

        note.write_text(filled + "\nSee `src/gone.py:3`.\n", encoding="utf-8", newline="\n")
        write(self.root, {"src/a.py": "a = 3\n", "new.py": "n\n"})
        self.git("add", "b--c.txt")
        self.git("commit", "-qm", "second")
        code, output = self.handoff("--check", "handoff.md")
        self.assertEqual(code, 1)
        for expected in ("1 new commit(s)", "src/a.py changed since", "new.py has new", "b--c.txt is no longer", "`src/gone.py` is mentioned"):
            self.assertIn(expected, output)
        self.assertNotIn("handoff.md has new", output)

        note.write_text("# Handoff\n", encoding="utf-8")
        self.assertEqual(self.handoff("--check", "handoff.md")[0], 2)
        note.write_bytes("# Übergabe\n".encode("utf-16"))
        self.assertEqual(self.handoff("--check", "handoff.md")[0], 2)

    def test_a_note_passed_to_another_clone(self):
        self.git("init", "-q", "-b", "trunk")
        write(self.root, {"a.py": "a = 1\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "first")
        self.assertEqual(self.handoff("--new", "for you [wip].md")[0], 0)
        note = self.root / "for you [wip].md"
        blanks = load("handoff", "handoff.py").PLACEHOLDERS
        note.write_text("\n".join("nothing" if line in blanks else line for line in note.read_text(encoding="utf-8").splitlines()), encoding="utf-8")
        status = subprocess.run(["git", "status", "--porcelain"], cwd=self.root, capture_output=True, text=True).stdout
        self.assertEqual(status, "", "the note must be excluded")
        (self.root / ".git" / "info" / "exclude").write_text("")  # as in a fresh clone
        code, output = self.handoff("--check", note.name)
        self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()
