"""Tests for the ledger of the long-run skill."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claude_api_scan import inside, load  # noqa: E402
from test_scripts import TempCase, call_main  # noqa: E402

tool = load("long-run", "progress")
PY = f'"{sys.executable}"'
HAS_A = f'{PY} -c "import os,sys; sys.exit(not os.path.exists(\'a.txt\'))"'


class Ledger(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "ünï code"
        self.root.mkdir()

    def do(self, *words):
        with inside(self.root):
            return call_main(tool, *words)

    def begin(self, *proofs):
        self.assertEqual(0, self.do("init", "Ship it", "--limit", "leave the schema alone")[0])
        for number, proof in enumerate(proofs, 1):
            self.assertEqual(0, self.do("add", f"Item {number}", "--proof", proof)[0])

    def state(self):
        return {i["id"]: i["state"] for i in json.loads(self.do("status", "--format", "json")[1])["items"]}

    def test_done_needs_a_proof(self):
        self.begin(HAS_A)
        self.do("start", 1)
        code, output = self.do("prove", 1)
        self.assertEqual((1, {1: "doing"}), (code, self.state()))
        self.assertIn("stays open", output)
        (self.root / "a.txt").write_text("x")
        code, output = self.do("prove", 1)
        self.assertEqual((0, {1: "done"}), (code, self.state()))
        self.assertNotIn("passed without the work", output)
        self.assertEqual(0, self.do("status")[0])

    def test_a_typed_done_does_not_count(self):
        self.begin(HAS_A)
        path = self.root / ".progress.json"
        data = json.loads(path.read_text())
        data["items"][0]["state"] = "done"
        path.write_text(json.dumps(data))
        code, output = self.do("status")
        self.assertEqual(1, code)
        self.assertIn("without a proof", output)
        data["items"][0]["proven"] = {"command": "something else", "exit": 0, "tree": "x", "seconds": 1, "at": "2026-01-01T00:00:00Z"}
        path.write_text(json.dumps(data))
        self.assertEqual({1: "doing"}, self.state())

    def test_an_edit_makes_a_proof_old_and_a_commit_does_not(self):
        self.git("init", "-q")
        self.begin(HAS_A)
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        (self.root / "a.txt").write_text("x")
        self.do("prove", 1)
        self.git("add", ".")
        self.git("commit", "-qm", "two")
        self.assertEqual({1: "done"}, self.state())
        (self.root / "b.txt").write_text("y")
        self.assertEqual({1: "older"}, self.state())
        self.assertEqual(1, self.do("status")[0])
        self.assertEqual(0, self.do("verify")[0])
        self.assertEqual({1: "done"}, self.state())
        (self.root / "a.txt").unlink()
        code, output = self.do("verify")
        self.assertEqual((1, {1: "todo"}), (code, self.state()))
        self.assertIn("open again", output)

    def test_proofs_that_prove_nothing(self):
        self.begin()
        for proof in ("true", "echo done", "npm test || true", "npm test | tail -5", "npm test; ls", "npm test &", "git status", "bash -c 'npm test | tail -5'",
                      "true;", "true && true", "cd . && true", "npm test || (exit 0)", "npm test || /bin/true", "! false", "cat README.md"):
            code, output = self.do("add", "x", "--proof", proof)
            self.assertEqual(1, code, proof)
            self.assertIn("proves nothing", output)
        for proof in ("npm test", "npm run build && npm test", "bash -c 'set -o pipefail; npm test | tail -5'", "curl -s localhost | grep -q ok", 'node -e "a(); b()"', "git diff --exit-code"):
            self.assertEqual(0, self.do("add", "x", "--proof", proof)[0], proof)
        self.assertEqual(0, self.do("add", "x", "--proof", "npm test || exit")[0])  # a bare `exit` returns the failure before it
        self.assertEqual(1, self.do("add", "x")[0])

    def test_no_test_ran(self):
        self.begin(f'{PY} -c "print(\'0 examples, 0 failures\')"', f'{PY} -c "print(\'2 skipped in 0.1s\')"', f'{PY} -c "print(\':test NO-SOURCE\')"')
        for number, reason in ((1, "no tests ran"), (2, "every test was skipped"), (3, "no tests ran")):
            code, output = self.do("prove", number)
            self.assertEqual(1, code, output)
            self.assertIn(reason, output)

    def test_no_test_ran_in_one_of_two_suites(self):
        self.begin(f'{PY} -c "print(\'collected 0 items\')"', f'{PY} -c "print(\'collected 0 items in x, 3 passed\')"')
        self.assertEqual(1, self.do("prove", 1)[0])
        self.assertEqual(0, self.do("prove", 2)[0])

    def test_passes_without_the_work(self):
        self.begin(f'{PY} -c "print(1)"')
        self.do("start", 1)
        self.assertIn("passed without the work", self.do("prove", 1)[1])

    def test_order(self):
        self.begin(HAS_A)
        self.do("add", "Second", "--proof", HAS_A, "--after", 1)
        self.assertEqual(1, self.do("start", 2)[0])
        self.assertEqual(1, self.do("prove", 2)[0])
        output = self.do("next")[1]
        self.assertIn("NEXT   1", output)
        self.assertIn("LIMIT  leave the schema alone", output)
        (self.root / "a.txt").write_text("x")
        self.do("prove", 1)
        self.assertIn("NEXT   2", self.do("next")[1])
        self.assertEqual(1, self.do("add", "x", "--proof", "npm test", "--after", 9)[0])

    def test_blocked_notes_and_repeated_failure(self):
        self.begin(HAS_A)
        for _ in range(2):
            self.assertNotIn("attempt", self.do("prove", 1)[1])
        self.assertIn("attempt 3", self.do("prove", 1)[1])
        self.do("note", 1, "the retry is not the cause")
        self.assertIn("the retry is not the cause", self.do("next")[1])
        self.do("block", 1, "needs a key")
        code, output = self.do("next")
        self.assertEqual(1, code)
        self.assertIn("needs a key", output)
        self.do("reopen", 1, "the key is here")
        self.assertEqual({1: "todo"}, self.state())

    def test_items_that_a_person_looks_at(self):
        self.begin()
        self.do("add", "Looks right on a phone", "--look", "no overlap at 360 px")
        self.assertEqual(1, self.do("prove", 1)[0])
        self.assertEqual(0, self.do("seen", 1, "checked at 360 px")[0])
        code, output = self.do("status")
        self.assertEqual(0, code)
        self.assertIn("on somebody's word", output)
        self.do("add", "Tested", "--proof", HAS_A)
        self.assertEqual(1, self.do("seen", 2, "works")[0])

    def test_a_proof_that_writes_files(self):
        self.begin(f'{PY} -c "open(\'log.txt\', \'a\').write(\'x\')"')
        self.assertIn("Files changed while it ran", self.do("prove", 1)[1])

    def test_timeout(self):
        self.begin(f'{PY} -c "import time; time.sleep(30)"')
        code, output = self.do("prove", 1, "--timeout", 0.3)
        self.assertEqual(1, code)
        self.assertIn("did not finish in time", output)

    def test_verify_runs_a_shared_command_once(self):
        count = f'{PY} -c "open(\'../runs\', \'a\').write(\'x\')"'
        self.begin(count, count)
        self.do("prove", 1)
        self.do("prove", 2)
        self.do("verify", "--all")
        self.assertEqual("xxx", (self.root.parent / "runs").read_text())

    def test_open_ledger_is_not_overwritten(self):
        self.begin(HAS_A)
        self.assertEqual(1, self.do("init", "Another goal")[0])
        (self.root / "a.txt").write_text("x")
        self.do("prove", 1)
        self.assertEqual(0, self.do("init", "Another goal")[0])
        self.assertEqual(1, self.do("status")[0])  # no items is not "all done"

    def test_a_console_with_another_code_page(self):
        script = Path(tool.__file__)
        def call(*words):
            return subprocess.run([sys.executable, str(script), *words], cwd=self.root, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
        self.assertEqual(0, call("init", "Ödeme akışı ✕").returncode)
        added = call("add", "Şifre ekranı", "--proof", f'{PY} -c "import sys; sys.stdout.buffer.write(chr(10005).encode() * 3); sys.exit(1)"')
        self.assertEqual((0, "1  Şifre ekranı"), (added.returncode, added.stdout.decode("utf-8").strip()), added.stderr)
        for words, code in ((("next",), 0), (("status",), 1), (("prove", "1"), 1), (("verify",), 1), (("status", "--format", "json"), 1)):
            done = call(*words)
            self.assertEqual(code, done.returncode, done.stderr)
            self.assertNotIn(b"Traceback", done.stderr)
        self.assertEqual({1: "doing"}, self.state())

    def test_a_ledger_that_was_edited_by_hand(self):
        path = self.root / ".progress.json"
        item = {"id": 1, "title": "A", "state": "todo", "proof": HAS_A}
        for change, code, text in (
            ({"proof": None}, 0, "a person looks"), ({"proof": 5}, 2, "`proof` of item 1 has to be text"), ({"id": None}, 2, "`id` of item 1"), ({"state": "finished"}, 2, "one of todo, doing"),
            ({"notes": "x"}, 2, "have to be lists"), ({"after": None, "notes": None}, 0, "NEXT"), ({"failed": "2"}, 2, "has to be a number"), ({"proven": 1}, 2, "is not an object"),
            ({"state": "blocked", "reason": None}, 1, "BLOCKED"), ({"state": "done", "proven": {"exit": 0, "command": HAS_A}}, 0, "NEXT"),
        ):
            with self.subTest(change):
                path.write_text(json.dumps({"version": 1, "goal": "G", "items": [{**item, **change}]}))
                got, output = self.do("next")
                self.assertEqual(code, got, output)
                self.assertIn(text, output)
        del item["proof"]
        path.write_text(json.dumps({"version": 1, "goal": "G", "items": [item]}))
        self.assertEqual(0, self.do("next")[0])
        path.write_text(json.dumps({"version": 1, "goal": "G", "items": [{**item, "proof": HAS_A, "state": "done", "proven": {"exit": 0, "command": HAS_A, "tree": "x"}}]}))
        code, output = self.do("status")
        self.assertEqual(1, code)
        self.assertIn("proven at an unknown time on other code", output)
        path.write_text(json.dumps({"version": 1, "items": [{**item}, {**item}]}))
        self.assertIn("another item has it", self.do("status")[1])

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_others_can_read_the_ledger(self):
        path = self.root / ".progress.json"
        old = os.umask(0o022)
        try:
            self.begin(HAS_A)
            self.assertEqual(0o644, path.stat().st_mode & 0o777)
            path.chmod(0o664)
            self.do("note", 1, "x")
            self.assertEqual(0o664, path.stat().st_mode & 0o777)
        finally:
            os.umask(old)

    def test_credentials_in_a_proof_are_not_printed(self):
        secret = "hunter" + "2pass"
        self.begin(f'{HAS_A} --token={secret}')
        (self.root / "a.txt").write_text("x")
        for words in (("start", 1), ("next",), ("prove", 1), ("status",), ("status", "--format", "json"), ("verify", "--all")):
            self.assertNotIn(secret, self.do(*words)[1], words)
        self.assertIn(secret, (self.root / ".progress.json").read_text())

    def test_no_ledger_or_a_broken_one(self):
        for words in (("status",), ("next",), ("verify",), ("prove", 1), ("add", "x", "--proof", "npm test")):
            self.assertEqual(2, self.do(*words)[0], words)
        (self.root / ".progress.json").write_text("{broken")
        self.assertEqual(2, self.do("status")[0])
        self.assertEqual(2, self.do("init", "x")[0])
        (self.root / ".progress.json").write_text('{"tasks": []}')
        self.assertEqual(2, self.do("status")[0])


if __name__ == "__main__":
    unittest.main()
