"""Tests for the release-check skill of the quality pack."""

import importlib.util
import io
import json
import sys
import tarfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write

FOLDER = Path(__file__).resolve().parent.parent / "plugins" / "apei-quality" / "skills" / "release-check" / "scripts"


def load():
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("quality_check_release", FOLDER / "check_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))


tool = load()
TOKEN = "gh" + "p_" + "aB3dE5fG7hJ9kL2mN4pQ6rS8tU1vW3xY5zA7"  # shaped like a token, never one
GOOD = {"README.md": "x", "LICENSE": "x", "index.js": "module.exports = 1\n", "index.d.ts": "export {}\n"}


def tar(path, files, top="package/"):
    with tarfile.open(path, "w:gz") as archive:
        for name, text in files.items():
            data = text if isinstance(text, bytes) else text.encode()
            info = tarfile.TarInfo(top + name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


def wheel(path, files, version="1.0", requires=""):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("pay-1.0.dist-info/METADATA", f"Metadata-Version: 2.1\nName: pay\nVersion: {version}\n{requires}\nLong text")
        archive.writestr("pay-1.0.dist-info/licenses/LICENSE", "x")
        for name, text in files.items():
            archive.writestr(name, text)
    return path


class Archives(TempCase):
    def npm(self, manifest=None, **files):
        data = {"name": "pay", "version": "1.0.0", "license": "MIT", "main": "index.js", **(manifest or {})}
        named = {k.replace("__", "/").replace("_dot_", "."): v for k, v in files.items()}
        return call_main(tool, tar(self.root / "pay 1.ü.tgz", {**GOOD, "package.json": json.dumps(data), **named}))

    def test_clean_package(self):
        status, output = self.npm({"types": "index.d.ts", "exports": {".": {"types": "./index.d.ts", "default": "./index.js"}, "./package.json": "./package.json", "./x": None}})
        self.assertEqual(status, 0, output)
        self.assertIn("0 high, 0 medium; 1 item checked", output)

    def test_files_that_should_not_be_public(self):
        path = tar(self.root / "a.tgz", {**GOOD, "package.json": '{"name":"a"}', ".env": "PASSWORD=hunter2\n", ".env.example": "PASSWORD=x\n", ".claude/settings.local.json": "{}",
                                         ".claude/CLAUDE.md": "x", "lib/a.js": f"const t = '{TOKEN}'\n", "test/b.js": f"const t = '{TOKEN}'\n", "data/users.sqlite": "x", ".DS_Store": "x"})
        status, output = call_main(tool, path)
        self.assertEqual(status, 1, output)
        for expected in ("HIGH   a.tgz: .env  [env-file]", "[agent-settings]", "[agent-files]", "HIGH   a.tgz: lib/a.js:1  [secret]", "GitHub token", "[data-file]", "[leftovers]", "[sample-secret] 1 files"):
            self.assertIn(expected, output)
        self.assertNotIn(TOKEN, output)
        self.assertNotIn("hunter2", output)
        self.assertNotIn(".env.example", output.replace("rename it to .env.example", ""))

    def test_secret_look_alikes(self):
        fake = {"a.js": "'gh" + "p_" + "x" * 36 + "'", "b.js": "header.startsWith('-----BEGIN PRIVATE " + "KEY-----')", ".npmrc.js": "//registry.npmjs.org/:_authToken=${NPM_TOKEN}",
                "c.js": "postgres://user:" + "password@localhost/db", "d.js": "postgres://admin:" + "s3cretpass@example.com/db"}
        status, output = call_main(tool, tar(self.root / "a.tgz", {**GOOD, "package.json": '{"name":"a"}', **fake}))
        self.assertEqual(status, 0, output)
        self.assertNotIn("secret", output)

    def test_entry_points(self):
        for manifest, severity, text in (
            ({"main": "dist/index.js"}, "MEDIUM", "`main` points at dist/index.js"),
            ({"types": "dist/a.d.ts"}, "MEDIUM", "`types` points at"),
            ({"bin": {"pay": "cli.js"}}, "HIGH", "The command `pay` points at cli.js"),
            ({"bin": "index.js"}, "MEDIUM", "does not start with"),
            ({"exports": {"import": "./dist/a.mjs", "default": "./index.js"}}, "HIGH", ". -> ./dist/a.mjs"),
            ({"exports": {"./icons/*": "./icons/*.svg"}}, "MEDIUM", "match no file"),
            ({"exports": {".": {"types": "./a.d.ts", "default": "./index.js"}}}, "MEDIUM", "names type files"),
            ({"exports": {"development": "./src/a.ts", "default": "./index.js"}}, "LOW", "special conditions"),
            ({"scripts": {"postinstall": "node scripts/setup.js"}}, "HIGH", "`postinstall` runs scripts/setup.js"),
            ({"dependencies": {"core": "workspace:*", "ok": "^1.0.0"}}, "HIGH", "core: workspace:*"),
            ({"peerDependencies": {"core": "file:../core"}}, "HIGH", "Use a published version"),
        ):
            with self.subTest(text):
                status, output = self.npm(manifest)
                line = next((row for row in output.split("\n") if text in row), output)
                self.assertTrue(line.startswith(severity), output)
                self.assertEqual(status, int(severity == "HIGH"), output)

    def test_entry_look_alikes(self):
        status, output = self.npm({"main": "./lib", "browser": {"./a.js": "./b.js"}, "bin": "bin/run", "exports": {".": ["./gone.js", "./index.js"], "./lib/": "./lib/", "./f/*": "./lib/*.js"},
                                   "scripts": {"postinstall": "node -e 1", "prepare": "node build.js"}, "devDependencies": {"x": "file:../x"}}, lib__index_dot_js="1", bin__run="#!/usr/bin/env node\n")
        self.assertEqual(status, 0, output)
        self.assertNotIn("missing-", output)

    def test_source_maps(self):
        full = json.dumps({"version": 3, "sources": ["../src/a.ts"], "sourcesContent": ["let a"]})
        self.assertNotIn("source-maps", self.npm(a_dot_js_dot_map=full)[1])
        large = json.dumps({"version": 3, "sources": ["../src/a.ts"], "sourcesContent": ["let a" * 30_000]})
        self.assertIn("LOW    pay 1.ü.tgz  [source-maps]", self.npm(a_dot_js_dot_map=large)[1])
        self.assertIn("MEDIUM", next(row for row in self.npm({"license": "UNLICENSED"}, a_dot_js_dot_map=full)[1].split("\n") if "source-maps" in row))
        empty = json.dumps({"version": 3, "sources": ["../src/a.ts"]})
        self.assertIn("dead-source-maps", self.npm(dist__a_dot_js_dot_map=empty)[1])
        self.assertNotIn("dead-source-maps", self.npm(dist__a_dot_js_dot_map=empty, src__a_dot_ts="let a")[1])

    def test_wheel_and_sdist(self):
        status, output = call_main(tool, wheel(self.root / "pay-1.0-py3-none-any.whl", {"pay/__init__.py": "", "pay/cli.py": "", "pay-1.0.dist-info/entry_points.txt": "[console_scripts]\npay = pay.cli:main\n"}))
        self.assertEqual((status, output.count("\n")), (0, 2), output)
        status, output = call_main(tool, wheel(self.root / "pay-1.0-py3-none-any.whl", {"pay/__init__.py": "", "tests/__init__.py": "", "pay-1.0.dist-info/entry_points.txt": "[console_scripts]\npay = pay.run:main\n"},
                                               "1.1", "Requires-Dist: core @ file:///build/core\n"))
        self.assertEqual(status, 1, output)
        for rule in ("version-mismatch", "local-dependency", "generic-top-level", "missing-entry"):
            self.assertIn(rule, output)
        status, output = call_main(tool, wheel(self.root / "pay-1.0-py3-none-any.whl", {}))
        self.assertIn("empty-package", output)
        sdist = {"PKG-INFO": "Name: pay\nVersion: 1.0\n", "README.md": "x", "LICENSE": "x", "tests/test_a.py": "x" * 30_000, "tests/test_b.py": "", "tests/test_c.py": ""}
        status, output = call_main(tool, tar(self.root / "pay-1.0.tar.gz", sdist, "pay-1.0/"))
        self.assertEqual(status, 0, output)
        self.assertNotIn("tests-included", output)

    def test_crate_gem_and_folder(self):
        status, output = call_main(tool, tar(self.root / "pay-1.0.0.crate", {"Cargo.toml": "", "Cargo.toml.orig": "", "README.md": "", "LICENSE-MIT": "", ".cursor/rules": "x"}, "pay-1.0.0/"))
        self.assertIn("agent-files", output)
        self.assertNotIn("leftovers", output)
        inner = tar(self.root / "data.tar.gz", {"lib/pay.rb": "", ".env.production": "KEY=1", "README": "", "LICENSE.txt": ""}, "")
        with tarfile.open(self.root / "pay-1.0.gem", "w") as outer:
            outer.add(inner, "data.tar.gz")
        self.assertIn("env-file", call_main(tool, self.root / "pay-1.0.gem")[1])
        write(self.root, {"public/index.html": "x", "public/.git/HEAD": "x"})
        status, output = call_main(tool, "--as-package", self.root / "public")
        self.assertEqual(status, 1, output)
        self.assertIn("git-folder", output)

    def test_test_folders_and_licences(self):
        path = tar(self.root / "a.tgz", {"index.js": "", "README": "", "package.json": '{"name":"a"}', "t/unit/a.js": f"'{TOKEN}'", "test/fixtures/node_modules/x.js": "", "node_modules/y.js": ""})
        status, output = call_main(tool, path)
        self.assertEqual(status, 0, output)
        self.assertIn("[no-licence]", output)
        self.assertIn("1 files from node_modules", output)
        self.assertNotIn("no-licence", call_main(tool, tar(path, {"index.js": "", "package.json": '{"license":"MIT"}'}))[1])

    def test_could_not_check(self):
        write(self.root, {"broken.tgz": "x", "a.txt": "x", "empty/x/readme": "x", "list.json": "[]"})
        for args in (["broken.tgz"], ["a.txt"], ["gone.tgz"], ["empty"], ["list.json"], ["--as-package", "gone"]):
            with self.subTest(args):
                self.assertEqual(call_main(tool, *args[:-1], self.root / args[-1])[0], 2)
        with mock.patch.object(tool, "FILE_LIMIT", 2):
            self.assertIn("more than this script reads", call_main(tool, tar(self.root / "a.tgz", GOOD))[1])


class SourceFolder(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "my projekt ü"

    def check(self, *args):
        return call_main(tool, *args, self.root)

    def manifest(self, **more):
        return json.dumps({"name": "pay", "version": "1.2.0", "license": "MIT", "files": ["lib", "extra.txt"], "main": "index.js", **more})

    def test_exact_prediction(self):
        write(self.root, {"package.json": self.manifest(), "index.js": "", "lib/a.js": "", "lib/.DS_Store": "", "lib/x.orig": "", "extra.txt": "", "README.md": "", "LICENSE": "", "secret.txt": "", ".env": "A=1"})
        names, reason = tool.predict_npm(self.root, json.loads(self.manifest()))
        self.assertIsNone(reason)
        self.assertEqual(names, ["LICENSE", "README.md", "extra.txt", "index.js", "lib/a.js", "package.json"])  # as `npm pack --dry-run` 10.9 lists them
        status, output = self.check()
        self.assertEqual(status, 0, output)

    def test_no_guess(self):
        for change, reason in (({"files": None}, "without a `files` list"), ({"files": ["lib/**"]}, "has the pattern"), ({"scripts": {"prepack": "tsc"}}, "creates files first")):
            with self.subTest(reason):
                write(self.root, {"package.json": self.manifest(**change), "index.js": "", "lib/a.js": "", "extra.txt": ""})
                status, output = self.check()
                self.assertEqual(status, 2, output)
                self.assertIn(reason, output)
                self.assertIn("npm pack --dry-run --json --ignore-scripts", output)

    def test_npm_list_from_stdin(self):
        write(self.root, {"package.json": self.manifest(), "index.js": f"'{TOKEN}'", "LICENSE": "", "README": ""})
        listed = [{"name": "pay", "version": "1.2.0", "files": [{"path": p, "size": 1} for p in ("package.json", "index.js", "LICENSE", "README")]}]
        with mock.patch.object(sys, "stdin", io.StringIO("> pay@1.2.0 build\n" + json.dumps(listed))):
            status, output = call_main(tool, "-", "--root", self.root)
        self.assertEqual(status, 1, output)
        self.assertIn("index.js:1  [secret]", output)
        write(self.root, {"list.json": json.dumps({"other": {**listed[0], "name": "other"}})})
        self.assertEqual(call_main(tool, self.root / "list.json", "--root", self.root)[0], 2)

    def test_versions(self):
        write(self.root, {"package.json": self.manifest(), "index.js": "", "lib/a.js": "", "extra.txt": "", "README": "", "LICENSE": "", "CHANGELOG.md": "# Changelog\n\n## Unreleased\n\n## 1.1.0\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        output = self.check()[1]
        self.assertIn("MEDIUM CHANGELOG.md  [changelog-gap] The changelog has no entry for 1.2.0; its newest version is 1.1.0. Rename", output)
        self.git("tag", "v1.1.0")
        status, output = self.check()
        self.assertEqual(status, 1)
        self.assertIn("[tag-mismatch] This commit is tagged v1.1.0, but the manifest says 1.2.0", output)
        write(self.root, {"CHANGELOG.md": "## [1.2.0] - 2026-12-23\n", "Cargo.toml": '[package]\nname = "pay"\nversion = "1.1.0"\n'})
        output = self.check()[1]
        self.assertNotIn("changelog-gap", output)
        if sys.version_info >= (3, 11):
            self.assertIn("MEDIUM package.json  [version-mismatch] The manifests in this folder have different versions: package.json 1.2.0, Cargo.toml 1.1.0", output)

    def test_versions_that_agree(self):
        write(self.root, {"pyproject.toml": '[project]\nname = "pay"\nversion = "1.2.0rc1"\n', "src/pay/__init__.py": '__version__ = "1.2.0-rc.1"\n', "HISTORY.rst": "1.2.0rc1\n---\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("tag", "v1.2.0-rc.1")
        status, output = self.check()
        self.assertEqual(status, 2, output)  # the contents of a wheel are not guessed
        self.assertIn("0 high, 0 medium", output)
        self.git("commit", "-q", "--allow-empty", "-m", "next")
        if sys.version_info >= (3, 11):
            self.git("tag", "v1.2.0rc1", "HEAD~1")
            self.assertIn("already-tagged", self.check()[1])

    def test_private_and_missing_files_entry(self):
        write(self.root, {"package.json": self.manifest(private=True)})
        self.assertIn("refuses to publish", self.check()[1])
        write(self.root, {"package.json": self.manifest(files=["dist"]), "index.js": "", "LICENSE": "", "README": ""})
        status, output = self.check()
        self.assertEqual(status, 2, output)
        self.assertIn("`files` lists dist, which does not exist", output)
        self.assertIn("not built yet", output)
        write(self.root, {"package.json": self.manifest(), "lib/node_modules/a/i.js": "", "extra.txt": ""})
        self.assertIn("npm packs it", self.check()[1])

    def test_a_lock_file_is_the_same_package(self):
        write(self.root, {"package.json": self.manifest(private=True), "package-lock.json": '{"version": "1.1.0"}'})
        self.assertIn("HIGH   package.json  [version-mismatch]", self.check()[1])


class FromTheRepository(TempCase):
    """Actions and Claude Code plugins have no archive. People install a tag of the repository."""

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.excludesFile", "")  # a personal ignore list must not decide what the tests commit
        self.git("remote", "add", "origin", "https://github.com/acme/pay-tools.git")

    def commit(self, **files):
        write(self.root, {k.replace("__", "/").replace("_dot_", "."): v for k, v in files.items()})
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def check(self, *args):
        return call_main(tool, "--root", self.root, *args) if "--root" in args else call_main(tool, self.root, *args)

    def plugin(self, readme, version="4.0.0"):
        write(self.root, {".claude-plugin/plugin.json": json.dumps({"name": "pay-tools", "version": version}), "README.md": readme, "LICENSE": "x"})
        self.commit()

    def test_tag_that_the_readme_promises(self):
        self.plugin("Use it:\n\n    - uses: acme/pay-tools@v4.0.0\n")
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertIn("MEDIUM README.md:3  [tag-to-create]", output)
        self.assertIn("`git tag v4.0.0 && git push origin v4.0.0`", output)
        self.assertIn("that makes <plugin name>--v<version>", output)
        self.git("tag", "pay-tools--v4.0.0")  # what `claude plugin tag` creates does not serve that line
        self.assertIn("The tag pay-tools--v4.0.0 does not serve this line.", self.check()[1])
        self.git("tag", "v4.0.0")
        status, output = self.check()
        self.assertEqual((status, "0 high, 0 medium" in output), (0, True), output)

    def test_tag_that_never_existed(self):
        self.plugin("`acme/pay-tools@v9.1.0` and `acme/pay-tools/sub@v3`\n")
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertEqual(output.count("[missing-tag]"), 2, output)
        self.assertIn("no tags at all", output)
        self.git("tag", "v3.2.0")
        self.assertIn("a tag that moves with each v3.x release", self.check()[1])

    def test_tag_look_alikes(self):
        self.git("commit", "-q", "--allow-empty", "-m", "first")
        self.git("branch", "v3")
        self.plugin("acme/pay-tools#2339 fixed it, see acme/pay-tools#12.\nhttps://github.com/acme/pay-tools/blob/v3.35.0/docs/a.md and mail pay@v1.example\nother/pay-tools@v9.9.9\n"
                    "acme/pay-tools@v3, acme/pay-tools@main, acme/pay-tools@2-pay, acme/pay-tools-extra@v7\n")
        write(self.root, {"CHANGELOG.md": "## 4.0.0\nacme/pay-tools@v1.0.0 was the first\n"})
        self.commit()
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertNotIn("-tag]", output)
        self.assertNotIn("tag-to-create", output)

    def test_shallow_clone_is_not_judged(self):
        self.plugin("acme/pay-tools@v4\n")
        self.git("tag", "v4")
        self.commit(more="x")
        clone = self.root / "clone"
        self.git("clone", "-q", "--depth", "1", "--no-tags", self.root.as_uri(), str(clone))
        self.git("-C", str(clone), "remote", "set-url", "origin", "https://github.com/acme/pay-tools")
        status, output = call_main(tool, clone)
        self.assertEqual(status, 2, output)
        self.assertIn("git fetch --tags", output)
        self.assertNotIn("missing-tag", output)

    def test_other_spellings_of_a_tag_count_as_released(self):
        for tag in ("pay-tools--v1.2.0", "pay-tools-v1.2.0", "pay-tools@1.2.0", "1.2.0"):
            with self.subTest(tag):
                self.plugin(f"read me {tag}", "1.2.0")
                self.git("tag", tag)
                self.assertNotIn("already-tagged", self.check()[1])
                self.commit(more=tag)
                self.assertIn(f"already tagged as {tag}", self.check()[1])
                self.git("tag", "-d", tag)

    def test_files_of_a_plugin(self):
        write(self.root, {"src/a.py": f"T = '{TOKEN}'\n", ".claude/settings.local.json": "{}", "evals/templates/.env": "PASSWORD=hunter2\n", "b.py": "T = 'sk-ant-api03-" + "FAKE" * 6 + "99'\n"})
        self.plugin("x")
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("HIGH   the repository: src/a.py:1  [secret]", output)
        self.assertIn("`git rm --cached`", output)
        self.assertNotIn(TOKEN, output)
        self.assertNotIn("b.py", output)
        self.assertIn("LOW    the repository: evals/templates/.env  [env-file]", output)
        write(self.root, {"src/a.py": "T = 1\n", ".gitignore": ".claude/\n.env\n", ".env": "PASSWORD=hunter2\n"})
        self.git("rm", "-q", "--cached", ".claude/settings.local.json")
        self.commit()
        status, output = self.check()
        self.assertEqual(status, 0, output)

    def test_files_that_an_action_needs(self):
        action = "name: a\nruns:\n  using: node24\n  main: dist/index.js\n"
        write(self.root, {"action.yml": action, ".gitignore": "dist/\n", "LICENSE": "x", "README.md": "x"})
        self.commit()
        self.assertIn("`main` needs dist/index.js, which does not exist here", self.check()[1])
        write(self.root, {"dist/index.js": "1\n"})
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("which is not in git (ignored or new)", output)
        self.git("add", "-f", "dist/index.js")
        self.git("commit", "-qm", "build")
        self.assertEqual(self.check()[0], 0)
        self.git("tag", "v1.0.0")  # some projects commit the build only to the release tag
        self.git("rm", "-q", "--cached", "dist/index.js")
        self.git("commit", "-qm", "main holds no build")
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertIn("is in v1.0.0", output)
        write(self.root, {"action.yml": "name: a\nruns:\n  using: composite\n  steps:\n    - run: bash ${{ github.action_path }}/run.sh\n      shell: bash\n    - run: echo hi\n      shell: bash\n"})
        self.assertIn("`run` needs run.sh", self.check()[1])
        write(self.root, {"action.yml": "name: a\nruns:\n  using: docker\n  image: docker://alpine:3\n"})
        self.assertNotIn("missing-entry", self.check()[1])
        write(self.root, {"action.yml": "name: a\n"})
        self.assertIn("There is no `runs:` block", self.check()[1])


if __name__ == "__main__":
    unittest.main()
