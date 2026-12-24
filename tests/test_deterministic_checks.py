"""scan.sh: which files it reads, what it reports, and what it leaves alone.

    python -m unittest discover -s tests
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_hooks import BASH  # noqa: E402
from test_scripts import SKILLS, TempCase, write  # noqa: E402

SCAN = SKILLS / "deterministic-checks" / "scripts" / "scan.sh"
KEY = "gh" + "p_" + "Zq8Rt5Lm2Xv9Bn4Kp7Ws1Yc6Hd3Jf0Gg5Tr8"
TODO = "TO" + "DO"


@unittest.skipUnless(BASH, "bash is required")
class Scan(TempCase):
    def scan(self, *arguments, **env):
        return subprocess.run([BASH, SCAN.as_posix(), *arguments], cwd=self.root, capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, **env}, timeout=120)

    def git(self, *arguments):
        subprocess.run(["git", *arguments], cwd=self.root, capture_output=True, check=True)

    def test_unusual_file_names_are_scanned(self):
        names = ["with space.ts", "ünïcode-ğ.ts", "$dollar;semi.ts", "a=b.ts", "-dash.ts", "it's.ts"]
        if os.name != "nt":
            names += ['quo"te.ts', "back\\slash.ts", "new\nline.ts", "tab\there.ts"]
        for name in names:
            (self.root / name).write_text(f"const t = '{KEY}'\n", encoding="utf-8")
        self.git("init", "-q")
        for env in ({}, {"SCAN_NO_GIT": "1"}):
            out = self.scan(**env)
            with self.subTest(env=env):
                self.assertEqual(out.returncode, 1)
                self.assertEqual(out.stdout.count("GitHub token"), len(names), out.stdout)
                self.assertNotIn(KEY, out.stdout)

    def test_private_files_that_git_would_take(self):
        write(self.root, {".env": "NODE_ENV=production\nPAYMENT_API_KEY=live-9f8e7d6c5b\n", "deploy/id_ed25519": "x\n", "app/release.jks": "x\n",
                          "app/debug.keystore": "x\n", "certs/ca.pem": "-----BEGIN CERTIFICATE-----\n", "web/.env": "PUBLIC_URL=/\nAPP_SECRET=\nDB_PASSWORD=postgres\n",
                          ".env.example": "PAYMENT_API_KEY=live-9f8e7d6c5b\n", "ok.ts": "export {}\n"})
        self.assertNotIn("PRIVATE FILE", self.scan(SCAN_NO_GIT="1").stdout, "without git nobody can tell whether the file is shared")
        self.git("init", "-q")
        out = self.scan()
        reported = [line.split()[0] for line in out.stdout.split("PRIVATE FILE NOT IGNORED BY GIT:\n")[1].split("\n\n")[0].splitlines()]
        self.assertEqual(sorted(reported), [".env:2", "app/release.jks", "deploy/id_ed25519"])
        self.assertNotIn("9f8e7d6c", out.stdout)
        write(self.root, {".gitignore": ".env\n*.jks\nid_*\n"})
        self.assertEqual(self.scan().returncode, 0, "ignored files are private already")

    def test_printing_that_is_not_a_leftover(self):
        log = "console.log('x')\n"
        write(self.root, {"src/a.ts": log, "bin/tool.js": log, "scripts/seed.mjs": log, "run.js": "#!/usr/bin/env node\n" + log, "vite.config.ts": log,
                          "packages/cli-tool/package.json": '{\n  "name": "x",\n  "bin": "index.js"\n}\n', "packages/cli-tool/src/main.ts": log,
                          "src/b.ts": "const s = \"console.log(1)\"; const t = 'debugger;'\n/* console.log(1)\n   debugger;\n*/\nconst u = `\nconsole.log(2)\n`\n",
                          "src/c.ts": "console.log(1) // eslint-disable-line no-console\n", "src/d.py": '"""\nbreakpoint()\n"""\nx = 1  # breakpoint()\n'})
        out = self.scan().stdout
        self.assertIn("src/a.ts:1", out)
        self.assertEqual(out.count("console.log") + out.count("breakpoint"), 1, out)

    def test_real_leftovers_are_still_found(self):
        write(self.root, {"a.ts": "const a = 1; debugger;\n/* note */ console.log(a)\n", "b.py": "def f():\n    breakpoint()\n", "c.rs": "let x = dbg!('a', 1);\n",
                          "d.ts": "console.log(1)\n" * 40, "bin/x.py": "import pdb; pdb.set_trace()\n"})
        out = self.scan().stdout
        for place in ("a.ts:1", "a.ts:2", "b.py:2", "c.rs:1", "bin/x.py:1", "d.ts:3", "d.ts:4  more console.log"):
            self.assertIn(place, out)
        self.assertNotIn("d.ts:5", out)

    def test_notes(self):
        write(self.root, {"a.ts": f"// {TODO}: later\nconst s = '{TODO}: text'\n// see the {TODO} list\n/*\n * FIX" + f"ME(ana): broken\n */\n// {TODO} #12 tracked\nconst {TODO} = 1\n",
                          "b.py": f'"""Prints {TODO}: lines."""\n# {TODO} remove\n'})
        out = self.scan().stdout
        self.assertEqual([line.split()[0] for line in out.splitlines() if line.startswith("  ")], ["a.ts:1", "a.ts:5", "b.py:2"])

    def test_key_header_needs_a_body(self):
        header = "-----BEGIN RSA " + "PRIVATE KEY-----"
        write(self.root, {"template.yaml": f"key: |\n  {header}\n  ...\n  -----END\n", "real.txt": f"{header}\n" + "Zq8Rt5Lm2Xv9Bn4Kp7Ws1Yc6Hd3Jf0Gg5Tr8Qe2Wa" * 2 + "\n"})
        out = self.scan().stdout
        self.assertIn("real.txt:1  private key", out)
        self.assertNotIn("template.yaml", out)

    def test_firebase_app_files_hold_a_public_key(self):
        key = "AI" + "za" + "Zq8Rt5Lm2Xv9Bn4Kp7Ws1Yc6Hd3Jf0Gg5Tr"
        write(self.root, {"android/google-services.json": f'{{\n"current_key": "{key}"\n}}\n', "ios/GoogleService-Info.plist": f"<string>{key}</string>\n", "server.py": f"KEY = '{key}'\n"})
        out = self.scan().stdout
        self.assertIn("server.py:1", out)
        self.assertNotIn("google", out.lower().replace("google api key", ""))

    def test_allow_comment(self):
        write(self.root, {"a.ts": f"const t = '{KEY}' // apei-allow: fixture for the parser\n", "b.py": f"# apei-allow: shown in the docs\nT = '{KEY}'\n"})
        out = self.scan()
        self.assertEqual(out.returncode, 0)
        self.assertIn("2 allowed by an apei-allow comment", out.stdout)
        write(self.root, {"a.ts": f"const t = '{KEY}' // apei-allow:\n"})
        self.assertEqual(self.scan().returncode, 1, "a reason is required")

    def test_formats(self):
        write(self.root, {"a, b%.ts": f"const t = '{KEY}'\nconsole.log(\"x\")\n"})
        data = json.loads(self.scan("--format", "json").stdout)
        self.assertEqual([(f["severity"], f["line"]) for f in data["findings"]], [("LOW", 2), ("HIGH", 1)])
        self.assertEqual({f["path"] for f in data["findings"]}, {"a, b%.ts"})
        sarif = json.loads(self.scan("--format=sarif", ".").stdout)
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["runs"][0]["results"][1]["locations"][0]["physicalLocation"]["region"]["startLine"], 1)
        github = self.scan("--format", "github").stdout
        self.assertIn("::error file=a%2C b%25.ts,line=1::possible credentials: GitHub token", github)
        self.assertEqual(self.scan("--format", "xml").returncode, 2)
        write(self.root, {"a, b%.ts": "export {}\n"})
        self.assertEqual(json.loads(self.scan("--format", "json").stdout)["findings"], [])
        self.assertEqual(json.loads(self.scan("--format", "sarif").stdout)["runs"][0]["results"], [])

    def test_a_credential_is_never_printed(self):
        write(self.root, {"a.ts": f"console.log('{KEY}') // {TODO}: remove {KEY}\n"})
        for name in ("text", "json", "github", "sarif"):
            self.assertNotIn(KEY, self.scan("--format", name).stdout)

    def test_files_as_arguments(self):
        write(self.root, {"src/a.ts": f"const t = '{KEY}'\n", "src/b.ts": f"const t = '{KEY}'\n", "ok.py": "x = 1\n", "with space.ts": f"const t = '{KEY}'\n",
                          ".env": "PAYMENT_API_KEY=live-9f8e7d6c5b\n", ".gitignore": ".env\n", "-odd.ts": f"const t = '{KEY}'\n", "a=b.ts": f"const t = '{KEY}'\n"})
        self.git("init", "-q")
        outside = self.root.parent / (self.root.name + "-outside.ts")
        outside.write_text(f"const t = '{KEY}'\n", encoding="utf-8")
        self.addCleanup(outside.unlink)
        for arguments, code, places in (
            (["src/a.ts"], 1, ["src/a.ts:1"]), (["./src/a.ts", "ok.py"], 1, ["src/a.ts:1"]), (["ok.py"], 0, []), (["with space.ts"], 1, ["with space.ts:1"]),
            (["src", "with space.ts"], 1, ["src/a.ts:1", "src/b.ts:1", "with space.ts:1"]), ([(self.root / "src/a.ts").as_posix()], 1, ["src/a.ts:1"]),
            ([outside.as_posix()], 1, [outside.as_posix() + ":1"]), (["--", "-odd.ts"], 1, ["-odd.ts:1"]), (["a=b.ts"], 1, ["a=b.ts:1"]),
            ([".env"], 0, []),                                                    # git ignores it, so it is private already
        ):
            for env in ({}, {"SCAN_NO_GIT": "1"}):
                with self.subTest(arguments=arguments, env=env):
                    out = self.scan(*arguments, **env)
                    self.assertEqual(out.returncode, code, out.stdout + out.stderr)
                    self.assertEqual([line[2:].split("  ")[0] for line in out.stdout.splitlines() if line.startswith("  ")], places)
        out = self.scan("src/a.ts", "missing.ts")
        self.assertEqual((out.returncode, out.stdout), (2, ""))
        self.assertIn("no such file or folder: 'missing.ts'", out.stderr)
        self.assertEqual(self.scan("src/a.ts", SCAN_EXCLUDE="^src/").returncode, 0)

    def test_named_picture_is_checked_for_its_size(self):
        (self.root / "logo.png").write_bytes(b"\x89PNG" + bytes(100))
        self.assertEqual(self.scan("logo.png").returncode, 0)
        self.assertEqual(self.scan(".").returncode, 2, "a folder with nothing to read is not clean")
        (self.root / "logo.png").write_bytes(bytes(5 * 1024 * 1024 + 1))
        self.assertIn("LARGE FILE", self.scan("logo.png").stdout)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_a_pipe_never_blocks_the_scan(self):
        write(self.root, {"ok.py": "x = 1\n"})
        os.mkfifo(self.root / "pipe.py")
        (self.root / "link.py").symlink_to("pipe.py")
        self.assertEqual(self.scan(SCAN_NO_GIT="1").returncode, 0)
        self.git("init", "-q")
        self.assertEqual(self.scan().returncode, 0)
        out = self.scan("pipe.py")
        self.assertEqual(out.returncode, 2)
        self.assertIn("not a regular file", out.stderr)

    @unittest.skipIf(os.name == "nt", "links need rights on Windows")
    def test_a_link_out_of_the_repository_is_not_read(self):
        outside = self.root.parent / (self.root.name + "-secret.ts")
        outside.write_text(f"// {TODO}: private text\n", encoding="utf-8")
        self.addCleanup(outside.unlink)
        write(self.root, {"ok.ts": "export {}\n"})
        (self.root / "link.ts").symlink_to(outside)
        self.git("init", "-q")
        out = self.scan()
        self.assertEqual((out.returncode, "private text" in out.stdout), (0, False))

    @unittest.skipIf(os.name == "nt", "such names do not exist on Windows")
    def test_names_and_lines_are_never_commands(self):
        escape, rtl, c1 = "\x1b[2K\x1b[1A", "\u202e", "\u009b"
        write(self.root, {"::stop-commands::zz ::x.ts": f"// {TODO}: a\n", f"es{escape}c.ts": f"// {TODO}: b\n",
                          "c.ts": f"// {TODO}: {escape}{rtl}{c1} ##[error]x ::error::y ğü\n", "##[group]d.ts": f"// {TODO}: e\n"})
        for extra in ([], ["--format", "github"], ["--format", "json"], ["--format", "sarif"]):
            out = self.scan(*extra, GITHUB_ACTIONS="true").stdout
            with self.subTest(arguments=extra):
                for bad in ("\x1b", rtl, c1):
                    self.assertNotIn(bad, out)
                self.assertNotIn("##[", out if extra[1:] != ["github"] else "")
                self.assertFalse([line for line in out.splitlines() if line.lstrip().startswith("::stop-commands")])
        self.assertIn("ğü", self.scan().stdout)
        paths = {finding["path"] for finding in json.loads(self.scan("--format", "json").stdout)["findings"]}
        self.assertIn("##[group]d.ts", paths, "the JSON text is escaped, the value is not changed")
        self.assertIn("./::stop-commands::zz ::x.ts:1", self.scan().stdout)

    def test_stop_hook_sample(self):
        """The sample in SKILL.md used to send Claude back with an empty message when nothing was scanned."""
        text = (SCAN.parent.parent / "SKILL.md").read_text(encoding="utf-8")
        sample = text[text.index("#!/usr/bin/env bash", text.index("## As a Stop hook")):]
        sample = sample[:sample.index("```")]
        self.assertIn("SCAN=", sample)

        def stop(scan, active=False):
            script = "\n".join(f'SCAN="{scan}"' if line.startswith("SCAN=") else line for line in sample.splitlines())
            return subprocess.run([BASH, "-c", script], input=json.dumps({"stop_hook_active": active}), capture_output=True, text=True, encoding="utf-8",
                                  env={**os.environ, "CLAUDE_PROJECT_DIR": (self.root / "p").as_posix()}, timeout=60)

        (self.root / "p").mkdir()
        self.assertEqual(stop(SCAN.as_posix()).returncode, 0, "an empty folder")
        write(self.root, {"p/a.ts": "debugger;\n"})
        out = stop(SCAN.as_posix())
        self.assertEqual(out.returncode, 2)
        self.assertIn("a.ts:1", out.stderr)
        self.assertEqual(stop(SCAN.as_posix(), active=True).returncode, 0)
        self.assertEqual(stop("/no/such/scan.sh").returncode, 0, "a missing script is not Claude's problem")
        write(self.root, {"p/a.ts": "export {}\n"})
        self.assertEqual(stop(SCAN.as_posix()).returncode, 0)

    def test_nothing_checked_is_not_clean(self):
        self.assertEqual(self.scan("no-such-folder").returncode, 2)
        self.assertEqual(self.scan(".").returncode, 2)


if __name__ == "__main__":
    unittest.main()
