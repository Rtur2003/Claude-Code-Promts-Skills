"""Tests for the pr-check skill of the quality pack."""

import importlib.util
import io
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write

FOLDER = Path(__file__).resolve().parent.parent / "plugins" / "apei-quality" / "skills" / "pr-check" / "scripts"


def load():
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("quality_check_pr", FOLDER / "check_pr.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))


tool = load()


class Text(unittest.TestCase):
    def claims(self, text):
        return [(verb, name) for _, verb, _, name, _ in tool.claims(tool.sentences(text))]

    def test_claims(self):
        for text, expected in (
            ("Adds `retry_count` to the client.", [("add", "retry_count")]),
            ("- Add `--dry-run`, `--force` and `SYNC_URL`\n- Removed `old_name()`", [("add", "--dry-run"), ("add", "--force"), ("add", "SYNC_URL"), ("remove", "old_name()")]),
            ("feat(api): introduce --page-size flag", [("add", "--page-size")]),
            ("This PR also updates src/pay.py and docs/pay.md.", [("change", "src/pay.py")]),
            ("- `src/pay.py`: round the fee\n- **`src/tax.py`** (new) - rates", [("change", "src/pay.py"), ("change", "src/tax.py")]),
            ("We've added a `Cart.total(x)` method which\nuses `Fee`.", [("add", "Cart.total(x)")]),
        ):
            with self.subTest(text):
                self.assertEqual(self.claims(text), expected)

    def test_other_sentences_are_not_claims(self):
        for text in (
            "Does not add `retry_count`.", "We will add `retry_count` later.", "TODO: remove `x_name`", "Should we add `retry_count`?", "- [ ] Added `retry_count`",
            "> Add `retry_count`", "```\nAdd `retry_count`\n```", "<!-- Add `retry_count` -->", "<details>\nAdds `retry_count`\n</details>", "Adds support for `numpy.float32`.",
            "Fixes a crash when `retry_count` is 0.", "Added a test case for `retry_count`", "Previously, `retry_count` was added by hand.", "Co-authored-by: Add `retry_count`",
        ):
            with self.subTest(text):
                self.assertEqual(self.claims(text), [])

    def test_long_text_is_read_in_a_moment(self):
        started = time.monotonic()
        for text in ("Adds " + "the new " * 40000, "<!-- " * 30000, "<details " * 20000, "* Remove " + "a/" * 50000):
            tool.check_tests(tool.sentences(text), [], None, "x")
        self.assertLess(time.monotonic() - started, 5)

    def test_diff_reader(self):
        changes = tool.parse_diff(
            "diff --git a/a b.py b/a b.py\nnew file mode 100644\n--- /dev/null\n+++ b/a b.py\n@@ -0,0 +1,2 @@\n+x = 1\n+--- a/nope\n"
            "diff --git a/old.py b/new.py\nsimilarity index 90%\nrename from old.py\nrename to new.py\n--- a/old.py\n+++ b/new.py\n@@ -3 +3 @@ def f\n-a\n+b\n\\ No newline at end of file\n"
            "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\n--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-z\n"
            "diff --git a/i.png b/i.png\nindex 1..2 100644\nBinary files a/i.png and b/i.png differ\n")
        self.assertEqual([(c.path, c.old, c.status, c.added, c.removed, c.binary) for c in changes], [
            ("a b.py", "a b.py", "A", ["x = 1", "--- a/nope"], [], False), ("new.py", "old.py", "R", ["b"], ["a"], False),
            ("gone.py", "gone.py", "D", [], ["z"], False), ("i.png", "i.png", "M", [], [], True)])
        plain = tool.parse_diff("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n--- a/y.py\n+++ b/y.py\n@@ -1 +1 @@\n-c\n+d\n")
        self.assertEqual([(c.path, c.added) for c in plain], [("x.py", ["b"]), ("y.py", ["d"])])


class PrCheck(TempCase):
    def setUp(self):
        super().setUp()
        self.text_file = self.root / "body ü.md"
        self.root = self.root / "my projekt ü"
        write(self.root, {"src/pay.py": "def fee(x):\n    return x\n\n\ndef old_rate():\n    return 1\n", "src/other.py": "legacy_name = 1\n", "package.json": '{"scripts": {"build": "x"}}', "Makefile": "check:\n\ttrue\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "work")
        write(self.root, {"src/pay.py": "def fee(x, retryCount=3):\n    # dry run\n    return x * retryCount\n", "docs/pay.md": "`--dry-run`\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "work")

    def check(self, text, *args):
        self.text_file.write_text(text, encoding="utf-8")
        return call_main(tool, self.text_file, "--root", self.root, *(args or ["--base", "trunk"]))

    def test_true_text_is_quiet(self):
        status, output = self.check("Add retries\n\n- Adds `retry_count` and `--dry-run`\n- Removes `old_rate()`\n- Updates `src/pay.py`, `pay.md`\n\nRun `npm run build` and `make check`.\nNo tests added.\n")
        self.assertEqual(status, 0, output)
        self.assertIn("0 high, 0 medium; 2 changed files checked", output)
        self.assertIn("Looked up 5 name(s)", output)

    def test_phantoms(self):
        status, output = self.check("Add retries\n\n- Adds `max_backoff` to the client\n- Creates `src/backoff.py`\n- Adds `legacy_name`\n- Removes `legacy_name`\n- Updated `src/other.py`\n")
        self.assertEqual(status, 1, output)
        for expected in ("HIGH   body ü.md:3  [phantom-name] The text says `max_backoff` was added", "HIGH   body ü.md:4  [phantom-file]", "body ü.md:5  [claim-not-in-diff] The text says `legacy_name` was added",
                         "body ü.md:6  [claim-not-in-diff] The text says `legacy_name` was removed", "MEDIUM body ü.md:7  [claim-not-in-diff] The text says `src/other.py` was changed"):
            self.assertIn(expected, output.replace(self.text_file.parent.as_posix() + "/", ""))

    def test_text_file_inside_the_project_proves_nothing(self):
        for name in ("description.md", "notes/pr text.md"):
            for tracked in (False, True):
                write(self.root, {name: "Adds `max_backoff` to the client. Removes the old `LegacyClient`.\n"})
                if tracked:
                    self.git("add", "-A")
                code, output = call_main(tool, self.root / name, "--root", self.root, "--base", "trunk", "--format", "json")
                self.assertEqual([(f["severity"], f["rule"]) for f in json.loads(output)["findings"]], [("HIGH", "phantom-name"), ("LOW", "unknown-names")], (name, tracked))
                self.assertEqual(code, 1)
            (self.root / name).unlink()

    def test_tests_claimed(self):
        for text in ("Add retries\n\nAdds unit tests for the retry loop.", "- [x] Added tests", "Fix fee and add regression tests"):
            with self.subTest(text):
                status, output = self.check(text)
                self.assertEqual(status, 1, output)
                self.assertIn("[tests-claimed]", output)
        for text in ("Tests will be added later.", "- [ ] Added tests", "Not tested with new tests", "Adds a test mode to the client", "Add tests and requirements.txt to sdist"):
            with self.subTest(text):
                self.assertNotIn("tests-claimed", self.check(text)[1])
        write(self.root, {"tests/test_pay.py": "def test_fee(): ...\n"})
        self.assertNotIn("tests-claimed", self.check("Adds unit tests for the retry loop.")[1])

    def test_lists_name_more_than_one_thing(self):
        for text, missing in (("Adds retries, a `--force-send` flag and `flush_all()`.", ["--force-send", "flush_all()"]), ("Add `retry_count` and a new `max_wait` option", ["max_wait"]),
                              ("Added `fee` with a `backoff_table` helper", ["backoff_table"])):
            with self.subTest(text):
                status, output = self.check(text)
                self.assertEqual(status, 1, output)
                for name in missing:
                    self.assertIn(f"The text says `{name}` was added", output)
        self.assertIn("[tests-claimed]", self.check("Adds retries, a `--dry-run` flag and unit tests.")[1])
        for text in ("Adds `retry_count`, so that `outside_name()` is called less.", "Adds `retry_count` and uses `outside_name()` for it.", "Adds `retry_count` to `outside_name()`, `other_name()` and tests"):
            with self.subTest(text):
                status, output = self.check(text)
                self.assertEqual(status, 0, output)
                self.assertNotIn("was added", output)

    def test_squashed_message_that_takes_tests_back(self):
        self.assertEqual(self.check("Reject fees\n\n* Add regression tests for fees\n\n* Delete tests/test_fee.py")[0], 0)
        self.assertEqual(self.check("Reject fees\n\n* Add regression tests for fees\n\n* Delete src/fee_old.py")[0], 1)

    def test_fix_that_changes_only_tests(self):
        write(self.root, {"tests/test_pay.py": "def test_fee():\n    assert fee(1) == 3\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "tests")
        write(self.root, {"tests/test_pay.py": "def test_fee():\n    assert fee(1) == 4\n"})
        for text in ("Fix rounding in fee()", "fix(pay): total is wrong for one item", "Rounding\n\nFixes a crash when the list is empty."):
            with self.subTest(text):
                status, output = self.check(text, "--base", "HEAD")
                self.assertEqual(status, 1, output)
                self.assertIn("[fix-only-in-tests]", output)
                self.assertIn("it rewrites lines in tests/test_pay.py", output)
        for text in ("Fix flaky test_fee", "test: fix the expected fee", "Correct the expectation of the fee test", "Fixes #12", "This does not fix the rounding", "Raise the expected fee"):
            with self.subTest(text):
                self.assertNotIn("[fix-", self.check(text, "--base", "HEAD")[1])
        write(self.root, {"src/pay.py": "def fee(x):\n    return round(x)\n"})
        self.assertNotIn("[fix-", self.check("Fix rounding in fee()", "--base", "HEAD")[1])

    def test_fix_that_only_adds_a_test_or_a_page(self):
        write(self.root, {"tests/test_new.py": "def test_fee():\n    assert fee(1) == 3\n"})
        status, output = self.check("Fix rounding in fee()", "--base", "HEAD")
        self.assertEqual(status, 0, output)
        self.assertIn("MEDIUM body ü.md:1  [fix-not-in-diff]", output.replace(self.text_file.parent.as_posix() + "/", ""))

    def test_settings_of_the_user_do_not_change_the_result(self):
        for name, value in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("diff.srcPrefix", "old/"), ("diff.renames", "false"), ("color.ui", "always"), ("diff.external", "false")):
            with self.subTest(name):
                self.git("config", name, value)
                status, output = self.check("- Adds `retry_count`\n- Updates `src/pay.py` and `docs/pay.md`")
                self.assertEqual(status, 0, output)
                self.assertIn("0 high, 0 medium", output)
                self.git("config", "--unset", name)

    def test_moved_and_quoted_names(self):
        self.git("mv", "src/other.py", "src/zahlung ü.py")
        self.git("commit", "-qm", "move")
        status, output = self.check("- Renames `src/other.py`\n- Removes `src/other.py`\n- Adds `retry_count`", "--base", "HEAD~1")
        self.assertNotIn("src/other.py` was", output)
        self.assertEqual([c.path for c in tool.parse_diff('diff --git "a/\\303\\274.py" "b/\\303\\274.py"\n--- "a/\\303\\274.py"\n+++ "b/\\303\\274.py"\n@@ -1 +1 @@\n-a\n+b\n')], ["ü.py"])

    def test_text_file_that_an_attribute_hides(self):
        write(self.root, {".gitattributes": "*.gen -diff\n", "src/a.gen": "table_one = 1\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "gen")
        status, output = call_main(tool, self.saved("Adds `table_one` and `table_two`"), "--root", self.root, "--base", "trunk")
        self.assertEqual(status, 1, output)
        self.assertIn("`table_two` was added", output)
        self.assertNotIn("`table_one` was added", output)

    def saved(self, text, encoding="utf-8"):
        self.text_file.write_text(text, encoding=encoding)
        return self.text_file

    def test_files_from_windows_shells(self):
        patch = self.text_file.parent / "pr.diff"
        patch.write_text("diff --git a/x.py b/x.py\r\n--- a/x.py\r\n+++ b/x.py\r\n@@ -1 +1 @@\r\n-a\r\n+load_all = 1\r\n", encoding="utf-16", newline="")
        status, output = call_main(tool, self.saved("Adds `load_all` and `x.py`", "utf-16"), "--patch", patch, "--root", self.root)
        self.assertEqual(status, 0, output)
        self.assertIn("0 high, 0 medium", output)

    def test_damaged_patch(self):
        self.assertEqual(tool.parse_diff("--- /dev/null\n+++ /dev/null\n@@ -1 +1 @@\n-a\n+b\n"), [])

    def test_commands_and_unknown_names(self):
        status, output = self.check("Add retries\n\nRun `npm run lint:all` first, then `make deploy`.\n```\nnpm run build\n```\nThis calls `computeBackoffTime()` once and `fee()` twice.\n")
        self.assertIn("`npm run lint:all` does not exist. No package.json has this script", output)
        self.assertIn("`make deploy` does not exist. No Makefile has this target", output)
        self.assertIn("LOW    ", output)
        self.assertIn("Neither the diff nor the repository contains `computeBackoffTime()`.", output)
        self.assertEqual(output.count("[unknown-command]"), 2)

    def test_open_claims_are_listed_not_judged(self):
        status, output = self.check("Add retries\n\nAll tests pass. This is 3x faster and backward compatible.\n")
        self.assertEqual(status, 0, output)
        self.assertIn("cannot show whether these are true", output)
        self.assertIn("line 3: This is 3x faster", output)

    def test_shape(self):
        write(self.root, {"src/new.py": "a = 1\nb = 2\nc = 3\n", ".env": "A=1\n", ".github/workflows/ci.yml": "on: push\n", "src/big.py": "x = 1\n" * 1200})
        status, output = self.check("docs: explain fees")
        self.assertIn("[type-mismatch] The title says \"docs\"", output)
        self.assertIn("MEDIUM .env  [stray-file]", output)
        self.assertIn("The diff also changes CI configuration", output)
        self.assertNotIn("CI configuration", self.check("Add fees and a workflow")[1])
        self.assertIn("[large-change] 12", self.check("Add fees")[1])

    def test_docs_title_with_comments_only(self):
        self.git("switch", "-qc", "two", "trunk")
        write(self.root, {"src/pay.py": "def fee(x):\n    \"\"\"What\n    it\n    does.\"\"\"\n    # one\n    # two\n    # three\n    return x\n\n\ndef old_rate():\n    return 1\n"})
        self.assertNotIn("type-mismatch", self.check("docs: explain fees")[1])

    def test_commit_patch_and_stdin(self):
        self.git("commit", "-q", "--allow-empty", "-m", "nothing")
        self.assertEqual(call_main(tool, "--commit", "HEAD", "--root", self.root)[0], 2)
        write(self.root, {"src/more.py": "x = 1\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "Add `load_all`\n\nAdds `src/more.py`.")
        status, output = call_main(tool, "--commit", "HEAD", "--root", self.root)
        self.assertEqual(status, 1, output)
        self.assertIn("commit message:1  [phantom-name]", output)
        self.assertNotIn("phantom-file", output)
        patch = self.text_file.parent / "pr.diff"
        patch.write_text("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n", encoding="utf-8")
        status, output = self.check("Adds `load_all`.", "--patch", patch)
        self.assertEqual(status, 0, output)
        self.assertIn("MEDIUM", output)
        self.assertIn("could not be looked up elsewhere", output)
        with mock.patch.object(sys, "stdin", io.StringIO("Adds `retry_count`.")):
            self.assertEqual(call_main(tool, "-", "--base", "trunk", "--root", self.root)[0], 0)

    def test_could_not_check(self):
        self.assertEqual(self.check("", "--base", "trunk")[0], 2)
        self.assertEqual(self.check("x", "--base", "nowhere")[0], 2)
        self.assertEqual(self.check("x", "--patch", self.root / "gone")[0], 2)
        self.assertEqual(call_main(tool, self.root / "gone.md", "--root", self.root)[0], 2)
        self.assertEqual(call_main(tool, "--commit", "nope", "--root", self.root)[0], 2)
        self.git("switch", "-q", "trunk")
        self.text_file.write_text("Add x", encoding="utf-8")
        self.assertIn("it is empty", call_main(tool, self.text_file, "--root", self.root)[1])


if __name__ == "__main__":
    unittest.main()
