"""Tests for the mutation-check skill of the quality pack, and for the tokenizer it shares with its neighbours."""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write

SKILLS = Path(__file__).resolve().parent.parent / "plugins" / "apei-quality" / "skills"
PYTHON = f'"{sys.executable}"'


def load(skill, script):
    folder = SKILLS / skill / "scripts"
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location(f"quality_{script}", folder / f"{script}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(folder))


tool = load("mutation-check", "mutate_changes")
code = load("mutation-check", "apei_code")


def breaks(path, text, wanted=None):
    """What would be tried: {(line, old, new)}."""
    lines = wanted or range(1, text.count("\n") + 2)
    return {(m.line, m.text, m.new) for m in tool.mutants_of(path, text, lines)}


class Tokenizer(unittest.TestCase):
    def names(self, lang, text):
        return [t.text for t in code.tokenize(text, lang) if t.kind == "name"]

    def test_strings_and_comments_are_not_code(self):
        cases = {
            "js": "a = 'x < y'; // b < c\n/* d */ e = `t ${f(`g`)} h`; i = /j\\/[/]k/.test(l)",
            "go": "a := `x < y`\n// b\ne := 'q'; i(\"j\"); test(l)",
            "rust": "a::<'static>(r#\"x \" y\"#); /* b /* c */ d */ e('\\''); i('{'); test(l)",
            "kotlin": "a = \"x ${f(\"g\")} y\"\n/* /* b */ */ e = \"\"\"h \" h\"\"\"; i; test(l)",
            "csharp": "a = @\"x\"\"y\\\"; e = $\"{f(\"g\")}h\"; i = \"\"\"j \" j\"\"\"; test(l)",
            "ruby": "a = <<~X; e = %w[b c]\n  d < f\nX\ni = 1 # g\ntest(l)\n=begin\nh\n=end\n",
            "php": "<p>b</p><?php a('x'); e(); /* c */ i(<<<Q\n d\n Q); #g\ntest(l) ?> <b>h</b>",
            "swift": "a(#\"x \" y\"#); e(\"h \\(f(\"g\")) h\"); /* /* b */ */ i(); test(l)",
            "python": "a = '''x\n< y''' # b\ne = rb'\\'c'; i(test(l))",
        }
        for lang, text in cases.items():
            with self.subTest(lang):
                self.assertEqual([n for n in self.names(lang, text) if len(n) == 1], ["a", "e", "i", "l"])
                last = [t for t in code.tokenize(text, lang) if t.text == "l"][0]
                self.assertEqual(last.line, text[:last.start].count("\n") + 1)

    def test_unclosed_strings_stay_linear(self):
        started = time.monotonic()
        code.tokenize("`" * 40_001 + "/* " * 20_000, "js")
        code.tokenize("x = \"\"\"" + " \"\"\" '" * 20_000, "kotlin")
        self.assertLess(time.monotonic() - started, 2)


class Mutants(unittest.TestCase):
    def test_python(self):
        text = (
            "import log\n"
            "def f(a: int = 3, *, b=True):\n"
            "    'doc 1 < 2'\n"
            "    log.info('x %s', 1)\n"
            "    if a < 10 and not b:\n"
            "        raise ValueError('é')\n"
            "    total = 'é' + str(a); total += 'x'\n"
            "    notify(a)\n"
            "    return (a -  # minus, not +\n"
            "            1)\n"
            "if __name__ == '__main__':\n"
            "    f(1)\n")
        found = breaks("pay.py", text)
        self.assertLessEqual({(2, "3", "4"), (2, "True", "False"), (5, "<", "<="), (5, "and", "or"), (5, "not ", ""), (8, "notify(a)", "pass"),
                              (6, "raise ValueError('é')", "pass"), (9, "-", "+"), (10, "1", "2")}, found)
        self.assertFalse({line for line, _, _ in found} & {1, 3, 4, 7, 11, 12})
        self.assertNotIn((5, "10", "11"), found)  # the same as the limit itself
        self.assertEqual({line for line, _, _ in breaks("pay.py", text, {5})}, {5})

    def test_other_languages(self):
        cases = {
            "a.ts": ("if (a < b && !ok) { throw new Error('no'); }\nsave(a);\nreturn a * 2;\n",
                     {(1, "<", "<="), (1, "&&", "||"), (1, "!", ""), (1, "throw new Error('no')", ""), (2, "save(a)", ""), (3, "*", "/"), (3, "a * 2", "undefined")}),
            "a.go": ("if n > 1 || x == nil {\n\treturn 0, err\n}\nstore(n)\nreturn n*3, nil\n",
                     {(1, ">", ">="), (1, "||", "&&"), (1, "==", "!="), (2, "err", "nil"), (4, "store(n)", ""), (5, "*", "/"), (5, "3", "4")}),
            "a.rs": ("if a >= b { v.push(1); }\nlet x = true;\n", {(1, ">=", ">"), (1, "v.push(1)", ""), (2, "true", "false")}),
            "A.java": ("if (a != b) { throw new X(\"n\"); }\nlist.add(a);\nreturn name;\n",
                       {(1, "!=", "=="), (1, "throw new X(\"n\")", ""), (2, "list.add(a)", ""), (3, "name", "null")}),
            "a.sol": ("require(a > 0, \"no\");\nrevert Denied();\nemit Paid(a);\n", {(1, "require(a > 0, \"no\")", ""), (2, "revert Denied()", ""), (3, "emit Paid(a)", "")}),
            "a.rb": ("x = a and b\nraise Denied\nlist.push(a)\nreturn name\n", {(1, "and", "or"), (2, "raise Denied", "nil"), (3, "list.push(a)", "nil"), (4, "name", "nil")}),
            "a.kt": ("if (a !in b) { done() }\n", {(1, "!", ""), (1, "done()", "")}),
            "a.cs": ("if (a?.b == 1) Save();\n", {(1, "==", "!="), (1, "Save()", "")}),
            "a.php": ("<?php if ($a === $b) { save($a); }\nreturn $a;\n", {(1, "===", "!=="), (1, "save($a)", ""), (2, "$a", "null")}),
            "a.swift": ("guard a <= b else { return }\nstore(a)\n", {(1, "<=", "<"), (2, "store(a)", "")}),
        }
        for path, (text, expected) in cases.items():
            with self.subTest(path):
                self.assertLessEqual(expected, breaks(path, text))

    def test_look_alikes_are_left_alone(self):
        for path, text in {
            "a.ts": "const x: Map<string, Array<X>> = y as any;\nimport { a } from 'b1';\nfn<T>(a!);\nx!.y;\n",
            "a.go": "func (s *S) f(p *T, c <-chan int) []*T\nx := &T{}\nlog.Println(p)\nfmt.Printf(\"x\")\n",
            "a.rs": "let v: Vec<&'a str> = Vec::<&str>::new();\n#[derive(Debug, X(1))]\nprintln!(\"{}\", *p);\nlet f = || {};\nlet g = move || x;\n",
            "A.java": "List<String> a = new ArrayList<>();\n@Size(min = 1, max = 3)\nMap<String, List<X>> b;\nsuper(a);\nlogger.info(a);\n",
            "a.jsx": "const a = <p title=\"a\">Step 3 - go &amp; stop</p>;\nconst b = <T onClick={go(b)}>{t(\"x\")}</T>;\n",
            "a.rb": "class A::B::C::D < E::F\nend\nexecute(<<~SQL)\n  a < b\nSQL\nx = C === y\nreturn if x\nraise Denied if x\nputs(a)\nrequire \"json\"\n",
            "a.swift": "let a = try! b\nlet c = d!\n@available(iOS 15, *)\nfunc e() {}\n",
        }.items():
            with self.subTest(path):
                self.assertEqual(breaks(path, text), set())

    def test_names_with_a_hyphen_in_markup(self):
        text = ("export const B = ({ n, busy }) => (\n"
                "  <my-box aria-label=\"x\" data-test-id={n} data-open className=\"a\">\n"
                "    <button aria-hidden={n - 2 > 0} title=\"x\" data-active>\n"
                "      {n-1}\n"
                "    </button>\n"
                "  </my-box>\n"
                ");\n"
                "const c = total-n;\n")
        for path in ("a.tsx", "a.jsx"):
            self.assertEqual({(line, old) for line, old, new in breaks(path, text) if old == "-"}, {(3, "-"), (4, "-"), (8, "-")})

    def test_old_escapes_give_no_warning(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            self.assertTrue(breaks("a.py", "import re\nx = re.compile('a\\.b') if y > 1 else 2\n"))
        self.assertEqual([str(w.message) for w in seen], [])

    def test_a_limit_keeps_one_per_line(self):
        text = "".join(f"x{n} = a < {n} and b == {n}\n" for n in range(1, 41))
        mutants = tool.ordered(tool.mutants_of("x.py", text, range(1, 99)))
        self.assertEqual(len({m.line for m in tool.limited(mutants, 40)}), 40)
        some = [m.line for m in tool.limited(mutants, 10)]
        self.assertTrue(len(set(some)) == 10 and max(some) > 30, some)


class Run(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "my projekt ü"
        write(self.root, {
            "pay.py": "def fee(x, free=()):\n    return x\n",
            "test_pay.py": "import pay\nassert pay.fee(10) == 30\n",
        })
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.new = "def fee(x, free=()):\n    if x < 0:\n        raise ValueError(x)\n    return x * 3\n"
        write(self.root, {"pay.py": self.new})
        self.command = f"{PYTHON} -S test_pay.py"  # a plain script starts faster than a test runner

    def check(self, *args):
        status, output = call_main(tool, "--root", self.root, *args)
        self.assertEqual((self.root / "pay.py").read_text(encoding="utf-8"), self.new)
        return status, output

    def test_survivors_of_a_weak_test(self):
        # A temporary folder of its own: another run on this machine may have copies in the shared one.
        with tool.tempfile.TemporaryDirectory() as own, mock.patch.object(tool.tempfile, "tempdir", own):
            status, output = self.check("--cmd", self.command)
            self.assertEqual(os.listdir(own), [])
        self.assertEqual(status, 1, output)
        self.assertIn("pay.py:2  [boundary] The tests still pass when `<` becomes `<=`", output)
        self.assertIn("pay.py:3  [removed-error]", output)
        self.assertNotIn("pay.py:4", output)
        self.assertIn("Tried 5 of 5 breaks: 3 noticed, 2 survived", output)

    def test_a_strong_test_leaves_none(self):
        with (self.root / "test_pay.py").open("a", encoding="utf-8") as handle:
            handle.write("assert pay.fee(0) == 0\ntry:\n    pay.fee(-1)\nexcept ValueError:\n    raise SystemExit(0)\nassert False\n")
        self.git("add", ".")
        self.git("commit", "-qm", "work")
        status, output = self.check("--cmd", self.command, "--base", "HEAD~1", "--format", "json")
        self.assertEqual(status, 0, output)
        self.assertEqual(json.loads(output)["findings"], [])

    def test_could_not_tell(self):
        for args, reason in (
            (["--cmd", f"{PYTHON} -c \"import sys; sys.exit(3)\""], "unchanged tests fail"),
            (["--cmd", f"{PYTHON} -c \"print('Ran 0 tests')\""], "no tests ran"),
            (["--cmd", "npm ci && npm test"], "installs packages"),
            (["--cmd", f"cd \"{self.root}\" && pytest"], "names this folder"),
            (["--cmd", self.command, "--base", "nowhere"], "could not compare"),
            (["--cmd", self.command, "--files", "gone.py"], "not a file"),
            ([], "--cmd is missing"),
        ):
            with self.subTest(reason):
                status, output = self.check(*args)
                self.assertEqual(status, 2, output)
                self.assertIn(reason, output)

    def test_a_command_that_hides_its_exit_code(self):
        for command in (f"{self.command} | tail -1", f"{self.command} || true", f"{self.command}; echo done"):
            with self.subTest(command):
                status, output = self.check("--cmd", command)
                self.assertEqual(status, 2, output)
                self.assertIn("a failure of this command would not show", output)
                self.assertNotIn("never-loaded", output)
        status, output = self.check("--cmd", f"set -o pipefail; {self.command} 2>&1 && echo done", "--max", "1")
        self.assertNotIn("would not show", output)
        self.assertEqual(self.check("--list", "--cmd", "pytest | tail -1")[0], 0)  # runs nothing

    def test_only_skipped_tests(self):
        status, output = self.check("--cmd", f"{PYTHON} -S -c \"print('2 skipped in 0.1s')\"")
        self.assertEqual(status, 2, output)
        self.assertIn("every test was skipped", output)

    def test_a_branch_without_code(self):
        self.git("add", ".")
        self.git("commit", "-qm", "work")
        write(self.root, {"NOTES.md": "x\n"})
        status, output = self.check("--cmd", self.command, "--base", "HEAD")
        self.assertEqual(status, 0, output)
        self.assertIn("nothing in this change concerns this check", output)

    def test_settings_of_tools_are_left_out(self):
        write(self.root, {"vitest.config.ts": "export default { lines: 80 };\n", "web/.eslintrc.js": "module.exports = { a: 80 };\n", "app-config.ts": "export const limit = 80;\n"})
        status, output = self.check("--list")
        self.assertIn("vitest.config.ts: left out", output)
        self.assertIn(".eslintrc.js: left out", output)
        self.assertIn("app-config.ts:1  [constant]", output)
        self.assertIn("vitest.config.ts:1  [constant]", self.check("--list", "--files", "vitest.config.ts")[1])

    def test_no_credential_in_the_list(self):
        secret = "hunter" + "2" * 12
        write(self.root, {"other.py": f"def go(run):\n    run.login('{secret}')\n    run.start(password={'q' * 60 + secret!r}, n=1)\n"})
        status, output = self.check("--list", "--files", "other.py")
        self.assertIn("run.login", output)
        self.assertNotIn(secret[:9], output)
        self.assertNotIn("qqq", output)

    @unittest.skipIf(os.name == "nt", "links need a right on Windows")
    def test_links_never_lead_out_of_the_copy(self):
        outside = self.root.parent / "lib2"
        text = "def g(a):\n    if a > 1:\n        return 2\n    return 3\n"
        write(outside, {"loc.py": text})
        os.symlink(outside / "loc.py", self.root / "link.py")
        os.symlink(self.root / "pay.py", self.root / "same.py")
        os.symlink("pay.py", self.root / "near.py")
        # The tests note what the real files hold while they run.
        write(self.root, {"test_pay.py": "import sys\nimport link, near, pay, same\n"
                          f"seen = open({str(outside / 'loc.py')!r}).read() + open({str(self.root / 'pay.py')!r}).read()\n"
                          f"open({str(self.root.parent / 'log')!r}, 'a').write('ok ' if seen == {text + self.new!r} else 'CHANGED ')\n"
                          "assert link.g(5) == 2 and pay.fee(10) == same.fee(10) == near.fee(10) == 30\n"})
        status, output = self.check("--cmd", self.command)
        self.assertIn("Tried 5 of 5 breaks: 3 noticed, 2 survived", output)
        self.assertEqual(set((self.root.parent / "log").read_text().split()), {"ok"})
        self.assertEqual((outside / "loc.py").read_text(encoding="utf-8"), text)

    @unittest.skipIf(os.name == "nt", "links need a right on Windows")
    def test_writing_through_a_link_is_refused(self):
        copy = self.root.parent / "copy"
        (copy / "sub").mkdir(parents=True)
        os.symlink(self.root / "pay.py", copy / "pay.py")
        os.symlink(self.root, copy / "folder")
        for name in ("pay.py", "folder/pay.py", "../pay.py"):
            with self.assertRaises(tool.Inconclusive):
                tool.put(copy.resolve(), name, "broken")
        self.assertEqual((self.root / "pay.py").read_text(encoding="utf-8"), self.new)
        tool.put(copy.resolve(), "sub/new.py", "fine")

    def test_nothing_changed(self):
        self.git("checkout", "-q", "--", "pay.py")
        self.new = (self.root / "pay.py").read_text(encoding="utf-8")
        status, output = self.check("--cmd", self.command)
        self.assertEqual(status, 2, output)
        self.assertIn("no changed line", output)

    def test_file_the_tests_never_load(self):
        write(self.root, {"other.py": "def rate(x):\n    return x * 2\n"})
        status, output = self.check("--cmd", self.command, "--files", "other.py")
        self.assertEqual(status, 1, output)
        self.assertIn("HIGH   other.py  [never-loaded]", output)

    def test_budget_and_sample_are_reported(self):
        status, output = self.check("--cmd", self.command, "--max", "2")
        self.assertIn("--max 2 left out 3 of 5", output)
        status, output = self.check("--cmd", self.command, "--time", "0")
        self.assertEqual(status, 2, output)
        self.assertIn("time budget of 0s was used up", output)

    def test_timeout_is_its_own_result(self):
        self.new = "def fee(x, free=()):\n    n = 0\n    while n < x:\n        n += 1\n    return n * 3\n"
        write(self.root, {"pay.py": self.new})
        status, output = self.check("--cmd", self.command, "--timeout", "4", "--exclude", "nothing")
        self.assertIn("1 timed out", output)
        self.assertIn("pay.py:4 `+=` becomes `-=`", output)

    def test_list_runs_nothing(self):
        status, output = self.check("--list")
        self.assertEqual(status, 0, output)
        self.assertIn("pay.py:4  [arithmetic] `*` becomes `/`", output)
        self.assertIn("Nothing was run", output)

    def test_dependencies_are_linked_and_survive(self):
        write(self.root, {"node_modules/dep/index.js": "keep", ".gitignore": "node_modules/\n"})
        with (self.root / "test_pay.py").open("a", encoding="utf-8") as handle:
            handle.write("open('node_modules/dep/index.js').close()\n")
        status, output = self.check("--cmd", self.command)
        self.assertEqual(status, 1, output)
        self.assertEqual((self.root / "node_modules/dep/index.js").read_text(encoding="utf-8"), "keep")

    @unittest.skipUnless(os.name == "nt", "junctions exist on Windows only")
    def test_dependencies_without_the_right_to_make_links(self):
        # The Windows runners of GitHub may create symbolic links; most Windows users may not.
        with mock.patch.object(tool.os, "symlink", side_effect=OSError(1314, "privilege not held")):
            self.test_dependencies_are_linked_and_survive()

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_killed_in_the_middle(self):
        script = SKILLS / "mutation-check" / "scripts" / "mutate_changes.py"
        slow = self.command + " && sleep 0.2"
        for number, cleaned in ((signal.SIGTERM, True), (signal.SIGKILL, False)):
            holder = self.root.parent / f"tmp{number}"
            holder.mkdir()
            process = subprocess.Popen([sys.executable, str(script), "--root", str(self.root), "--cmd", slow, "--progress"], stderr=subprocess.PIPE,
                                       stdout=subprocess.DEVNULL, env={**os.environ, "TMPDIR": str(holder)})
            process.stderr.readline()  # the first break has been tried
            process.send_signal(number)
            process.wait(timeout=20)
            process.stderr.close()
            self.assertEqual((self.root / "pay.py").read_text(encoding="utf-8"), self.new)
            if cleaned:
                self.assertEqual(list(holder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
