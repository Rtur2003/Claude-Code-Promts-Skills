"""Tests for what every check inherits from shared/apei_report.py: safe output, the start wrapper, --exclude,
--limit, the baseline, --base without a relevant change, and the git helpers on unusual repositories."""

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import ROOT, TempCase, write  # noqa: E402

sys.path.insert(0, str(ROOT / "shared"))
import apei_mask  # noqa: E402
import apei_report  # noqa: E402

KEY = "sk-" + "ant-api03-" + "Zq8R" * 6 + "t5"
CSI = "\x1b[2K"


def finish(report, *argv, **more):
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", default=".")
    parser.add_argument("--base")
    apei_report.add_arguments(parser)
    args = parser.parse_args([str(a) for a in argv])
    vars(args).update(more)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = report.finish(args)
    return code, out.getvalue()


def report(*findings, checked=1):
    """A report with findings given as (severity, rule, path, line, message, evidence)."""
    made = apei_report.Report("demo-check")
    made.checked = checked
    for severity, rule, path, line, *rest in findings:
        made.add(severity, rule, path, line, *(rest or ["m"]))
    return made


class Masking(unittest.TestCase):
    def test_credentials(self):
        token, slack = "gh" + "p_" + "a1B2" * 9, "xox" + "b-" + "1234567890-abcdefABCDEF"
        for text, secret in ((f"key {KEY} here", KEY[14:]), (f"x={token}", token[4:]), (slack, slack[5:]),
                             ("run: npm test -- --token=" + "Hq7bK2vLp9 || true", "Hq7bK2vLp9"), ("PASSWORD=" + "correcthorse", "correcthorse"),
                             ('"client_secret": "' + "f8Kd02mZq1" + '"', "f8Kd02mZq1"), ("db = connect(password='" + "tiger-9" + "')", "tiger-9"),
                             ("password: '" + "*9k(Lm2&" + "'", "9k(Lm2&"),
                             ("postgresql+asyncpg://svc:" + "NqVwYS81VP" + "@db.acme.com/app", "NqVwYS81VP"), ("mutant of " + KEY[:26] + "...", KEY[14:26])):
            with self.subTest(text):
                self.assertNotIn(secret, apei_mask.mask(text))
                self.assertIn("***", apei_mask.mask(text))

    def test_ordinary_text_stays(self):
        for text in ("permissions: id-token: write", "token: ${{ secrets.GITHUB_TOKEN }}", "password: string", "token=user_token", "logger.info('x', token=access_token)", "secret: $DB_SECRET",
                     "password = os.environ['DB_PASSWORD']", "api_key=settings.api_key", "key: node-modules-v2", "max_tokens: 4096", "https://user@example.com:8080/path", "http://localhost:3000/a@b",
                     "sk-fading-circle-container", "private_key: ./certs/server.pem", "password=getpass()", "The password is required", "https://a:${PASS}@host", "tokens: 12000000",
                     '"change-password": "Alterar senha"'):
            with self.subTest(text):
                self.assertEqual(apei_mask.mask(text), text)

    def test_every_part_of_a_report_is_masked(self):
        made = report(("HIGH", "r", f"a/{KEY}.txt", 1, f"has {KEY}", f"x = {KEY}"))
        made.add("LOW", "r", "b.py", 1, "m", allow_in=[f"# apei-allow: old key {KEY}"])
        made.skip(f"{KEY}.yaml", f"cannot read {KEY}")
        made.note(f"note {KEY}")
        for form in ("text", "json", "sarif", "github"):
            with self.subTest(form):
                output = finish(made, "--format", form)[1]
                self.assertNotIn(KEY[14:], output)
                self.assertIn("***", output)

    def test_a_long_line_is_masked_before_it_is_cut(self):
        made = report(("HIGH", "r", "a", 1, "m", "x" * 130 + " " + KEY + "y" * 5000))
        self.assertNotIn(KEY[14:20], finish(made)[1])

    def test_linear_time(self):
        for piece in ("sk-", "password=", "://a:", "token ", "-", "a1", "-----BEGIN "):
            apei_mask.mask(piece * (200_000 // len(piece)))


class SafeOutput(unittest.TestCase):
    def test_control_characters_are_shown_not_obeyed(self):
        made = report(("HIGH", "r", f"a{CSI}.py", 1, f"m{CSI}\x9b1A", f"x \u202e y {CSI}"))
        made.skip(f"b{CSI}", f"why{CSI}")
        made.note(f"n{CSI}")
        for form in ("text", "json", "sarif", "github"):
            output = finish(made, "--format", form)[1]
            self.assertFalse(re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f\u202e]", output), form)
            if form in ("json", "sarif"):
                json.loads(output)
        self.assertIn("a\\u001b[2K.py:1", finish(made)[1])

    def test_ordinary_letters_stay(self):
        self.assertIn("süß/dosya_ığ.py:1  [r] Ünlü → 日本 👩‍💻", finish(report(("LOW", "r", "süß/dosya_ığ.py", 1, "Ünlü → 日本 👩‍💻")))[1])

    def test_a_file_name_cannot_add_a_line(self):
        output = finish(report(("LOW", "r", "a\nHIGH b.py", 1)))[1]
        self.assertIn("LOW    a\\nHIGH b.py:1", output)

    def test_workflow_commands(self):
        made = report(("MEDIUM", "r", "::stop-commands::zz ::x.py", 1, "m", "::add-mask::x"), ("LOW", "r", "b", 1, "##[group]"))
        made.skip("::set-output::", "  ::error::x")
        made.note("line\n  ::stop-commands::zz")
        with mock.patch.dict(os.environ, GITHUB_ACTIONS="true"):
            text = finish(made)[1]
            self.assertFalse([line for line in text.splitlines() if line.strip().startswith("::") or "##[" in line], text)
            annotations = [line for line in finish(made, "--format", "github")[1].splitlines() if line.strip().startswith("::")]
            self.assertEqual([line.split()[0] for line in annotations], ["::warning", "::notice"])
        with mock.patch.dict(os.environ, GITHUB_ACTIONS=""):
            self.assertIn("\n         ::add-mask::x\n", finish(made)[1])


class Options(TempCase):
    def test_the_summary_comes_first_and_long_lists_are_cut(self):
        made = report(*[("MEDIUM", "many", "a.py", n) for n in range(1, 15)], ("HIGH", "one", "b.py", 3))
        code, text = finish(made)
        lines = text.splitlines()
        self.assertEqual((code, lines[0]), (1, "demo-check: 1 high, 14 medium; 1 file checked"))
        self.assertEqual(sum("[many]" in line and "a.py" in line for line in lines), 10)
        self.assertIn("MEDIUM ... and 4 more [many]; --limit 0 lists them all", lines)
        self.assertEqual(finish(report(*[("LOW", "r", "a", n) for n in range(30)]), "--limit", 0)[1].count("[r]"), 30)
        self.assertNotIn("more", finish(report(*[("LOW", "r", "a", n) for n in range(10)]))[1])
        for form, key in (("json", '"rule"'), ("sarif", '"ruleId"'), ("github", "::notice")):
            self.assertEqual(finish(report(*[("LOW", "r", "a", n) for n in range(30)]), "--format", form)[1].count(key), 30, form)

    def test_exclude_covers_findings_and_unread_files(self):
        def made():
            result = report(("HIGH", "r", "tests/fixtures/a.py", 1))
            result.skip("tests/fixtures/bad.py", "cannot be parsed")
            return result
        self.assertEqual(finish(made())[0], 1)
        code, text = finish(made(), "--exclude", "^tests/fixtures/")
        self.assertEqual((code, text), (0, "demo-check: 0 high, 0 medium; 1 file checked\n"))
        other = made()
        other.skip("src/b.py", "cannot be parsed")
        self.assertEqual(finish(other, "--exclude", "^tests/fixtures/")[0], 2, "the other file is still not checked")
        with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit) as stop:
            finish(made(), "--exclude", "(")
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("not a valid regular expression", said.getvalue())

    def test_a_failed_comparison_cannot_be_excluded(self):
        made = report(checked=0)
        made.skip("main", "git cannot compare with this base")
        self.assertEqual(finish(made, "--base", "main", "--exclude", "main")[0], 2)

    def test_options_of_the_script_win(self):
        before = argparse.ArgumentParser()
        before.add_argument("--baseline", help="an earlier table")
        before.add_argument("--exclude", type=re.compile)
        apei_report.add_arguments(before)
        args = before.parse_args(["--baseline", "old.csv", "--exclude", "x", "--known-findings", "k.json"])
        self.assertEqual((args.baseline, args.known_findings), ("old.csv", "k.json"))
        self.assertIsInstance(args.exclude, re.Pattern)
        after = argparse.ArgumentParser()
        apei_report.add_arguments(after)
        after.add_argument("--baseline", type=float)
        after.add_argument("--exclude", action="append")
        self.assertEqual((after.parse_args(["--baseline", "4", "--exclude", "a"]).baseline, after.parse_args(["--exclude", "a"]).exclude), (4, ["a"]))
        calculator = argparse.ArgumentParser()
        apei_report.add_arguments(calculator, files=False)
        self.assertNotIn("--exclude", calculator.format_help())

    def test_base_is_no_abbreviation_of_baseline(self):
        parser = argparse.ArgumentParser()
        apei_report.add_arguments(parser)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["--base", "main"])


class Baseline(TempCase):
    OLD = ("HIGH", "r", "a.py", 5, "Bad call; the other one is on line 9.", "f(x)")

    def file(self):
        return self.root / "known.json"

    def test_known_findings_do_not_fail_and_new_ones_do(self):
        code, text = finish(report(self.OLD, self.OLD), "--write-baseline", self.file())
        self.assertEqual(code, 0, text)
        self.assertIn("Wrote 2 finding(s)", text)
        moved = (*self.OLD[:3], 50, self.OLD[4].replace("line 9", "line 61"), self.OLD[5])
        code, text = finish(report(moved, moved), "--baseline", self.file())
        self.assertEqual((code, text), (0, "demo-check: 0 high, 0 medium, 2 in the baseline; 1 file checked\n"))
        self.assertEqual(finish(report(moved, moved, moved), "--baseline", self.file())[0], 1, "a third one is new")
        for changed in (("MEDIUM", *self.OLD[1:]), (*self.OLD[:2], "b.py", *self.OLD[3:]), (*self.OLD[:5], "f(y)")):
            code, text = finish(report(changed), "--baseline", self.file(), "--strict")
            self.assertEqual(code, 1, changed)
        data = json.loads(finish(report(self.OLD), "--baseline", self.file(), "--format", "json")[1])
        self.assertEqual((data["exit_code"], len(data["findings"]), len(data["baselined"])), (0, 0, 1))

    def test_what_is_gone_is_said(self):
        finish(report(self.OLD), "--write-baseline", self.file())
        self.assertIn("1 finding(s) in the baseline", finish(report(), "--baseline", self.file())[1])
        self.assertNotIn("in the baseline", finish(report(), "--baseline", self.file(), base="main")[1], "with --base most of the project was not judged")

    def test_several_checks_share_a_file_and_no_secret_gets_in(self):
        finish(report((*self.OLD[:4], f"key {KEY}")), "--write-baseline", self.file())
        other = apei_report.Report("other-check")
        other.checked = 1
        other.add("HIGH", "x", "b", 1, "m")
        finish(other, "--write-baseline", self.file())
        text = self.file().read_text(encoding="utf-8")
        self.assertEqual(sorted(json.loads(text)["checks"]), ["demo-check", "other-check"])
        self.assertNotIn(KEY[14:], text)

    def test_unread_files_are_not_part_of_a_baseline(self):
        made = report()
        made.skip("b.yaml", "cannot be read")
        self.assertEqual(finish(made, "--write-baseline", self.file())[0], 2)

    def test_what_cannot_work_is_not_a_pass(self):
        self.assertEqual(finish(report(), "--baseline", self.file())[0], 2, "no such file")
        write(self.root, {"known.json": '{"name": "my-package"}\n', "list.json": '{"apei-baseline": 1, "checks": {"demo-check": [{}]}}'})
        self.assertEqual(finish(report(), "--baseline", self.file())[0], 2, "not a baseline")
        self.assertEqual(finish(report(), "--baseline", self.root / "list.json")[0], 2, "damaged")
        self.assertEqual(finish(report(self.OLD), "--write-baseline", self.file())[0], 1)
        self.assertIn("my-package", self.file().read_text(encoding="utf-8"), "a file that is something else is left alone")
        self.assertEqual(finish(report(), "--write-baseline", self.root / "no" / "x.json")[0], 2)
        code, text = finish(report(), "--write-baseline", self.root / "new.json", "--base", "main")
        self.assertEqual((code, (self.root / "new.json").exists()), (2, False), text)


class Start(TempCase):
    """`run(main)`, in a process of its own."""

    def start(self, body, *args, **options):
        write(self.root, {"tool.py": f"import sys\nsys.path.insert(0, {str(ROOT / 'shared')!r})\nsys.dont_write_bytecode = True\nimport apei_report\n\ndef main():\n"
                          + textwrap.indent(textwrap.dedent(body), "    ") + "\n\napei_report.run(main)\n"})
        return subprocess.run([sys.executable, "tool.py", *args], cwd=self.root, capture_output=True, timeout=60, **options)

    def test_exit_codes(self):
        for body, code in (("return 0", 0), ("return 1", 1), ("sys.exit(0)", 0), ("sys.exit(2)", 2), ("sys.exit('cannot')", 2), ("return None", 2), ("raise KeyboardInterrupt", 130),
                           ("raise TypeError('x')", 2), ("def deep(n): return deep(n + 1)\ndeep(0)", 2), ("raise MemoryError", 2), ("raise BrokenPipeError", 2)):
            with self.subTest(body):
                self.assertEqual(self.start(body).returncode, code)

    def test_a_crash_says_that_nothing_is_known(self):
        done = self.start(f"text = None\nraise ValueError('bad {CSI} {KEY}')")
        said = done.stderr.decode("utf-8")
        self.assertIn("tool.py: NOT CHECKED. The script stopped at tool.py:8 with ValueError: bad", said)
        self.assertNotIn(KEY[14:], said)
        self.assertNotIn("\x1b", said)
        self.assertNotIn("Traceback", said)

    def test_windows_console(self):
        done = self.start("print('Şifre ✕')\nprint('ı', file=sys.stderr)\nreturn 0", env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
        self.assertEqual((done.returncode, done.stdout.decode("utf-8").strip(), done.stderr.decode("utf-8").strip()), (0, "Şifre ✕", "ı"))

    @unittest.skipIf(os.name == "nt", "POSIX pipes")
    def test_a_closed_pipe_keeps_the_exit_code(self):
        reader, writer = os.pipe()
        os.close(reader)
        write(self.root, {"tool.py": f"import sys\nsys.path.insert(0, {str(ROOT / 'shared')!r})\nsys.dont_write_bytecode = True\nimport apei_report\n\ndef main():\n    apei_report.write('x' * 200000)\n    print('y')\n    return 1\n\napei_report.run(main)\n"})
        done = subprocess.run([sys.executable, "tool.py"], cwd=self.root, stdout=writer, stderr=subprocess.PIPE, timeout=60)
        os.close(writer)
        self.assertEqual((done.returncode, done.stderr), (1, b""))

    def test_warnings_about_the_inspected_code(self):
        done = self.start(r"""
            import ast
            ast.parse('import re\nre.compile("a\\.b")')
            return 0""")
        self.assertEqual((done.returncode, done.stderr), (0, b""))


class Repositories(TempCase):
    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")

    def commit(self, files, message="x"):
        write(self.root, files)
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def branch(self, files):
        self.commit({"a.py": "one\ntwo\n", "notes.txt": "job\n", "old.py": "".join(f"line {n}\n" for n in range(20)), "x.sql": "a\n"})
        self.git("checkout", "-q", "-b", "work")
        write(self.root, files)

    def added(self):
        return apei_report.added_lines(self.root, "main")

    def test_settings_of_the_user_do_not_matter(self):
        self.branch({"a.py": "one\nnew\ntwo\n"})
        write(self.root, {"sub/b.py": "b\n"})
        expected = {"a.py": {2: "new"}, "sub/b.py": {1: "b"}}
        self.assertEqual(self.added(), expected)
        for name, value in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("diff.srcPrefix", "x/"), ("diff.interHunkContext", "9"), ("diff.external", "false"), ("diff.renames", "copies"),
                            ("color.ui", "always"), ("diff.context", "7"), ("diff.wsErrorHighlight", "all"), ("diff.relative", "true"), ("core.quotePath", "true")):
            with self.subTest(name):
                self.git("config", name, value)
                self.assertEqual(self.added(), expected)
                self.git("config", "--unset", name)

    def test_attributes_do_not_hide_lines(self):
        self.branch({"a.py": "one\ntwo\nbad()\n", ".gitattributes": "* -diff\n", "new.py": "x\n"})
        self.git("add", "-A")
        (self.root / "logo.png").write_bytes(b"\x89PNG\0\0\1")
        self.git("add", "-A")
        result = self.added()
        self.assertEqual((result["a.py"], result["new.py"]), ({3: "bad()"}, {1: "x"}))
        self.assertNotIn("logo.png", result)

    def test_utf_16(self):
        self.commit({"a.py": ""})
        (self.root / "q.sql").write_bytes("select 1\nselect 2\n".encode("utf-16"))
        self.commit({})
        self.git("checkout", "-q", "-b", "work")
        (self.root / "q.sql").write_bytes("select 1\ndrop table a\nselect 2\n".encode("utf-16"))
        self.assertEqual(self.added(), {"q.sql": {2: "drop table a"}})

    @unittest.skipIf(os.name == "nt", "such names do not exist on Windows")
    def test_unusual_file_names(self):
        self.branch({})
        names = ['we"ird.py', "back\\slash.py", "tab\tx.py", "new\nline.py", "two words.py", "ö.py", " b/c.py"]
        raw = os.fsencode(str(self.root)) + b"/caf\xe9.py"
        write(self.root, dict.fromkeys(names, "x\n"))
        try:
            with open(raw, "wb") as file:
                file.write(b"x = '\xe9'\n")
            names.append("caf\udce9.py")
        except OSError:                                                    # macOS stores only names that are UTF-8
            raw = None
        self.git("add", "-A")
        self.assertEqual(sorted(self.added()), sorted(names))
        if raw:
            self.assertEqual(self.added()["caf\udce9.py"], {1: "x = '\ufffd'"})
        self.assertLessEqual(set(names), set(apei_report.walk(self.root)))
        for form in ("text", "json", "sarif", "github"):  # and such a name can be printed
            output = finish(report(("LOW", "r", "caf\udce9.py", 1)), "--format", form)[1]
            output.encode("utf-8")
            self.assertIn("caf%E9.py" if form == "sarif" else "caf\\udce9.py", output)

    def test_a_renamed_file_is_not_new(self):
        self.branch({})
        self.git("mv", "old.py", "moved.py")
        self.assertEqual(self.added(), {})
        write(self.root, {"moved.py": (self.root / "moved.py").read_text(encoding="utf-8") + "more\n"})
        self.assertEqual(self.added(), {"moved.py": {21: "more"}})

    def test_a_rename_that_brings_a_file_to_life_is_new(self):
        self.branch({".github/workflows/readme.md": "x\n"})
        self.git("mv", "notes.txt", ".github/workflows/job.yml")
        self.assertEqual(self.added()[".github/workflows/job.yml"], {1: "job"})

    @unittest.skipIf(os.name == "nt", "needs links and pipes")
    def test_pipes_and_links_are_left_alone(self):
        write(self.root, {"p/a.py": "x\n", "out/secret.py": "x\n"})
        os.mkfifo(self.root / "p/pipe.py")
        os.symlink(self.root / "gone.py", self.root / "p/dangling.py")
        os.symlink("a.py", self.root / "p/same.py")
        os.symlink(self.root / "out/secret.py", self.root / "p/outside.py")
        self.assertIsNone(apei_report.read_text(self.root / "p/pipe.py"))
        with mock.patch.object(apei_report, "git", return_value=None):  # as in a folder without git
            self.assertEqual(apei_report.walk(self.root / "p"), ["a.py", "same.py"])
        self.assertEqual(apei_report.walk(self.root / "p"), ["a.py", "outside.py", "same.py"], "the link stays inside this repository")

    def test_windows_line_endings_are_plain_ones(self):
        """Rules with `$` or `\\n---` used to miss their text in a checkout with CRLF."""
        for data in (b"a\r\n---\r\nb\n", b"\xef\xbb\xbfa\r\n---\r\nb\n", "\ufeffa\r\n---\r\nb\n".encode("utf-16-le")):
            self.assertEqual(apei_report.decode(data), "a\n---\nb\n")

    @unittest.skipUnless(Path("/dev/fd").is_dir() and os.name != "nt", "needs /dev/fd")
    def test_a_pipe_from_the_shell_is_read(self):
        reader, writer = os.pipe()
        os.write(writer, b"hello")
        os.close(writer)
        self.assertEqual(apei_report.read_text(f"/dev/fd/{reader}"), "hello")
        os.close(reader)

    def base(self, made, *argv):
        return finish(made, self.root, "--base", "main", *argv)

    def test_a_change_that_does_not_concern_the_check_passes(self):
        self.branch({"NOTES.md": "x\n"})
        code, text = self.base(report(checked=0))
        self.assertEqual(code, 0)
        self.assertIn("Since main, nothing in this change concerns this check.", text)
        self.assertEqual(finish(report(checked=0), self.root)[0], 2, "without --base nothing was checked")
        self.assertEqual(finish(report(checked=0), self.root, "--base", "no-such")[0], 2)
        self.assertEqual(self.base(report(("HIGH", "r", "a", 1), checked=0))[0], 1)

    def test_an_old_unreadable_file_does_not_block_a_change_elsewhere(self):
        self.branch({"NOTES.md": "x\n"})

        def made(name):
            result = report()
            result.skip(name, "cannot be parsed")
            return result
        code, text = self.base(made("a.py:3"))
        self.assertEqual(code, 0)
        self.assertIn("a.py:3: cannot be parsed", text)
        self.assertEqual(self.base(made("NOTES.md"))[0], 2, "this one was changed")
        self.assertEqual(self.base(made("the tests"))[0], 2, "no file")
        write(self.root, {"b.py": "x\n"})
        self.assertEqual(self.base(made("a.py"))[0], 2, "a changed file of the same type may depend on it")


if __name__ == "__main__":
    unittest.main()
