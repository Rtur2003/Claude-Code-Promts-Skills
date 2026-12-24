"""Tests for dependency-check: manifests of each ecosystem, private registries, --base, and the registry answers.
No network: every answer is a stub."""

import io
import json
import os
import re
import sys
import unittest
import urllib.error
from unittest import mock

from test_scripts import TempCase, call_main, load, write

TOML = sys.version_info >= (3, 11)
tool = load("dependency-check", "check_deps.py")
import dep_manifests as manifests  # noqa: E402  (check_deps.py puts its folder on the path)
import dep_registries as registries  # noqa: E402

OLD, NEW = "2015-01-01T00:00:00.000Z", "2099-01-01T00:00:00Z"
SETTINGS = ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX", "UV_INDEX", "npm_config_registry",
            "NPM_CONFIG_REGISTRY", "YARN_NPM_REGISTRY_SERVER", "GOPRIVATE", "GONOPROXY", "GOPROXY", "GOENV", "PUB_HOSTED_URL", "HEX_MIRROR", "HEX_MIRROR_URL")


def pairs(deps):
    return [(d.name, d.spec) for d in deps]


class DependencyCase(TempCase):
    def setUp(self):
        super().setUp()
        home = self.root / "home folder"
        home.mkdir()
        self.project = self.root / "prøject one"
        self.project.mkdir()
        clean = {key: value for key, value in os.environ.items() if key not in SETTINGS}
        patch = mock.patch.dict(os.environ, {**clean, "HOME": str(home), "USERPROFILE": str(home)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def files(self, files):
        write(self.project, files)

    def run_tool(self, *args, answers=None):
        """`answers` maps a name to registry facts, None for not found, or an exception. Records what was asked."""
        self.asked = []

        def lookup(dep):
            self.asked.append(str(dep))
            answer = (answers or {}).get(dep.name, {"created": OLD, "releases": 90})
            if isinstance(answer, Exception):
                raise answer
            return answer
        with mock.patch.dict(tool.LOOKUP, {key: lookup for key in tool.LOOKUP}), mock.patch.object(registries, "request", side_effect=AssertionError("network")):
            return call_main(tool, *args) if "npm:" in str(args) or "pypi:" in str(args) else call_main(tool, "--root", self.project, *args)

    def commit(self, message):
        import subprocess
        for args in (("add", "-A"), ("commit", "-qm", message)):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                           cwd=self.project, check=True, capture_output=True)

    def git_in(self, *args):
        import subprocess
        subprocess.run(["git", *args], cwd=self.project, check=True, capture_output=True)


class Manifests(unittest.TestCase):
    def test_go(self):
        text = """module acme.example/app

go 1.23

require github.com/spf13/cobra v1.8.0
require (
\tgithub.com/Azure/azure-sdk-for-go v68.0.0+incompatible
\tgolang.org/x/net v0.17.0 // indirect
\tgithub.com/old/lib v1.0.0 // used by the importer
\texample.com/here v1.0.0
)
replace github.com/old/lib => github.com/new/lib v1.2.3
replace example.com/here => ../here
"""
        self.assertEqual(pairs(manifests.parse_go_mod(text, "go.mod")),
                         [("github.com/spf13/cobra", "v1.8.0"), ("github.com/Azure/azure-sdk-for-go", "v68.0.0+incompatible"), ("github.com/new/lib", "v1.2.3")])

    def test_ruby(self):
        text = """source "https://rubygems.org"
git_source(:acme) { |name| "https://git.acme.example/#{name}" }
gem "rails", "~> 8.0", ">= 8.0.1"   # gem "comment"
gem 'puma', require: false
gem("nokogiri",
    "1.18.0")
gem "fork", github: "a/b"
gem "ours", acme: "ours"
gem "here", path: "../here"
group :test do
  gem "rspec"
end
source "https://gems.acme.example" do
  gem "secret_gem"
end
path "engines" do
  gem "engine"
end
gem "after"
"""
        deps = manifests.parse_gemfile(text, "Gemfile")
        self.assertEqual(pairs(deps), [("rails", "~> 8.0, >= 8.0.1"), ("puma", ""), ("nokogiri", "1.18.0"), ("rspec", ""), ("secret_gem", ""), ("after", "")])
        self.assertEqual([d.name for d in deps if d.private], ["secret_gem"])
        spec = 'Gem::Specification.new do |s|\n  s.name = "mine"\n  s.add_dependency "rack", ">= 3"\n  s.add_development_dependency("rake")\nend\n'
        self.assertEqual(pairs(manifests.parse_gemfile(spec, "mine.gemspec")), [("rack", ">= 3"), ("rake", "")])

    def test_php(self):
        text = json.dumps({"require": {"php": ">=8.2", "ext-json": "*", "monolog/monolog": "^3.0", "acme/fork": "dev-main"}, "require-dev": {"acme/inline": "1.0"},
                           "repositories": [{"type": "vcs", "url": "git@github.com:acme/fork.git"}, {"type": "package", "package": {"name": "acme/inline"}}]})
        deps = manifests.parse_composer(text, "composer.json")
        self.assertEqual([d.name for d in deps if not d.private], ["monolog/monolog"])

    def test_dotnet(self):
        text = """<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><LogVersion>4.0.0</LogVersion></PropertyGroup><ItemGroup>
<PackageReference Include="Serilog" Version="$(LogVersion)" /><!-- <PackageReference Include="Old" /> -->
<PackageReference Include="Dapper"><Version>2.1.0</Version></PackageReference>
<PackageReference Include="@(Extra)" /><PackageReference Update="NotNew" Version="1" /><ProjectReference Include="../a.csproj" />
</ItemGroup></Project>"""
        self.assertEqual(pairs(manifests.parse_msbuild(text, "a.csproj")), [("Serilog", "4.0.0"), ("Dapper", "2.1.0")])
        with self.assertRaises(ValueError):
            manifests.parse_msbuild('<!DOCTYPE x [<!ENTITY a "b">]><Project/>', "a.csproj")

    def test_dart_and_elixir(self):
        text = "name: app\ndependencies:\n  flutter:\n    sdk: flutter\n  http: ^1.2.0\n  ours:\n    hosted: https://pub.acme.example\n    version: ^1.0.0\n  local:\n    path: ../local\ndev_dependencies:\n  test: any\n"
        deps = manifests.parse_pubspec(text, "pubspec.yaml")
        self.assertEqual([(d.name, d.spec, bool(d.private)) for d in deps], [("http", "^1.2.0", False), ("ours", "^1.0.0", True), ("test", "", False)])
        text = """defmodule A.MixProject do
  def project, do: [app: :a, deps: deps(), extra: {:ok, "not a package"}]
  defp deps do
    [
      {:phoenix, "~> 1.7"}, # {:commented, "~> 1.0"}
      {:credo, "~> 1.7", only: [:dev, :test], runtime: false},
      {:renamed, "1.0.0", hex: :real_name},
      {:fork, git: "https://example.com/x.git"},
      {:inner, in_umbrella: true},
      {:ours, "~> 1.0", organization: "acme"}
    ]
  end
end
"""
        deps = manifests.parse_mix(text, "mix.exs")
        self.assertEqual([d.name for d in deps if not d.private], ["phoenix", "credo", "real_name"])

    def test_jvm(self):
        pom = """<project xmlns="http://maven.apache.org/POM/4.0.0"><groupId>com.acme</groupId><artifactId>app</artifactId><version>2</version>
<properties><guava.version>33.0.0-jre</guava.version></properties><dependencies>
<dependency><groupId>com.google.guava</groupId><artifactId>guava</artifactId><version>${guava.version}</version></dependency>
<dependency><groupId>${project.groupId}</groupId><artifactId>core</artifactId><version>${project.version}</version></dependency>
<dependency><groupId>a.b</groupId><artifactId>jar</artifactId><scope>system</scope></dependency></dependencies></project>"""
        self.assertEqual(pairs(manifests.parse_pom(pom, "pom.xml")), [("com.google.guava:guava", "33.0.0-jre"), ("com.acme:core", "2")])
        gradle = """dependencies {
    implementation 'com.squareup.okhttp3:okhttp:4.12.0'
    testImplementation(platform("org.junit:junit-bom:5.10.0"))
    api project(':core') // implementation 'a.b:c:1'
    compileOnly group: 'org.projectlombok', name: 'lombok', version: '1.18.30'
    kapt("com.google.dagger:dagger-compiler:$dagger")
}
def format = "HH:mm:ss"
"""
        self.assertEqual(pairs(manifests.parse_gradle(gradle, "build.gradle")), [("com.squareup.okhttp3:okhttp", "4.12.0"), ("org.junit:junit-bom", "5.10.0"),
                                                                                ("com.google.dagger:dagger-compiler", ""), ("org.projectlombok:lombok", "1.18.30")])

    @unittest.skipUnless(TOML, "tomllib needs Python 3.11")
    def test_version_catalog_and_pipfile(self):
        text = '[versions]\nokhttp = "4.12.0"\n[libraries]\nokhttp = { module = "com.squareup.okhttp3:okhttp", version.ref = "okhttp" }\ngson = "com.google.code.gson:gson:2.11.0"\nbom = { group = "a.b", name = "c" }\n'
        self.assertEqual(pairs(manifests.parse_version_catalog(text, "libs.versions.toml")), [("com.squareup.okhttp3:okhttp", "4.12.0"), ("com.google.code.gson:gson", "2.11.0"), ("a.b:c", "")])
        text = '[[source]]\nurl = "https://pypi.org/simple"\nname = "pypi"\n[packages]\nrequests = "*"\nours = {path = "."}\n[dev-packages]\npytest = "==8.0.0"\n'
        self.assertEqual(pairs(manifests.parse_pipfile(text, "Pipfile")), [("requests", ""), ("pytest", "==8.0.0")])

    def test_npm_catalogs_and_forced_versions(self):
        text = json.dumps({"dependencies": {"react": "catalog:", "vite": "npm:rolldown-vite@7.0.0"}, "overrides": {"foo@^1": "1.2.3", "bar": {".": "2.0.0", "baz": "$react"}},
                           "resolutions": {"**/@scope/deep": "3.0.0", "a/b": "npm:^4.0.0"}, "pnpm": {"overrides": {"x>y@1": "5.0.0", "gone": "-"}}})
        self.assertEqual(pairs(manifests.parse_package_json(text, "package.json")),
                         [("rolldown-vite", "7.0.0"), ("foo", "1.2.3"), ("bar", "2.0.0"), ("@scope/deep", "3.0.0"), ("b", "^4.0.0"), ("y", "5.0.0")])
        text = "packages: ['packages/*']\ncatalog:\n  react: ^19.0.0\ncatalogs:\n  old:\n    vue: 2.7.0\noverrides:\n  semver@<7: 7.6.0\n"
        self.assertEqual(pairs(manifests.parse_npm_yaml(text, "pnpm-workspace.yaml")), [("react", "^19.0.0"), ("vue", "2.7.0"), ("semver", "7.6.0")])
        text = '{ // comment\n "imports": {"zod": "npm:zod@^3.23", "@std/fs": "jsr:@std/fs@1", "x": "https://deno.land/x/a.ts"}, }'
        self.assertEqual(pairs(manifests.parse_deno(text, "deno.jsonc")), [("zod", "^3.23")])

    def test_setup_files(self):
        text = "from setuptools import setup\nDEPS = ['requests>=2']\nsetup(name='a', install_requires=DEPS, extras_require={'x': ['rich==13.0.0']})\n"
        self.assertEqual(pairs(manifests.parse_setup_py(text, "setup.py")), [("requests", ">=2"), ("rich", "==13.0.0")])
        with self.assertRaises(ValueError):
            manifests.parse_setup_py("setup(install_requires=open('r.txt').read().split())", "setup.py")
        text = "[metadata]\nname = a\n[options]\ninstall_requires =\n    requests>=2\n    rich; python_version > '3.8'\n"
        self.assertEqual(pairs(manifests.parse_setup_cfg(text, "setup.cfg")), [("requests", ">=2"), ("rich", "")])


class PrivateRegistries(DependencyCase):
    def listed(self, *args):
        code, out = call_main(tool, "--root", self.project, "--list", *args)
        sent = [line.split("  ")[0] for line in out.splitlines() if " -> " in line]
        return code, sent, out

    def check(self, files, secret, public=""):
        """The secret name is not sent; an ordinary project with the same names sends both."""
        self.files(files)
        code, sent, out = self.listed()
        self.assertFalse([name for name in sent if secret in name], out)
        if public:
            self.assertTrue([name for name in sent if public in name], out)
        else:
            self.assertEqual(code, 2, out)
            self.assertIn("not sent", out)
        self.assertNotIn("hunter2", out, "a registry address can carry a password")

    def test_requirements_index(self):
        self.check({"requirements.txt": "--index-url https://user:hunter2@pypi.acme.example/simple\nacme-secret\n"}, "acme-secret")
        self.files({"requirements.txt": "-i https://pypi.org/simple\n--extra-index-url https://download.pytorch.org/whl/cpu\ntorch==2.0\n"})
        self.assertEqual(self.listed()[:2], (0, ["pypi:torch@==2.0"]))

    def test_index_in_an_included_file(self):
        self.check({"requirements.txt": "-r deps/base.list\nacme-secret\n", "deps/base.list": "--extra-index-url https://pypi.acme.example/\nacme-other\n"}, "acme")

    @unittest.skipUnless(TOML, "tomllib needs Python 3.11")
    def test_uv_and_poetry(self):
        project = '[project]\nname="a"\ndependencies=["acme-secret","rich"]\n'
        self.check({"pyproject.toml": project + '[[tool.uv.index]]\nname="acme"\nurl="https://pypi.acme.example"\n'}, "acme-secret")
        explicit = '[[tool.uv.index]]\nname="acme"\nurl="https://pypi.acme.example"\nexplicit=true\n[tool.uv.sources]\nacme-secret={index="acme"}\n'
        self.check({"pyproject.toml": project + explicit}, "acme-secret", "rich")
        poetry = '[tool.poetry.dependencies]\npython="^3.12"\nrich="^13"\nacme-secret={version="1",source="acme"}\n[[tool.poetry.source]]\nname="acme"\nurl="https://pypi.acme.example"\n'
        self.check({"pyproject.toml": poetry}, "acme-secret")
        self.check({"pyproject.toml": poetry + 'priority="explicit"\n'}, "acme-secret", "rich")
        self.files({"pyproject.toml": project})
        self.assertEqual(self.listed()[1], ["pypi:acme-secret", "pypi:rich"])

    def test_environment_and_user_settings(self):
        self.files({"requirements.txt": "acme-secret\n"})
        with mock.patch.dict(os.environ, {"PIP_INDEX_URL": "https://pypi.acme.example/simple"}):
            self.assertEqual(self.listed()[1], [])
        write(self.root / "home folder", {".config/pip/pip.conf": "[global]\nindex-url = https://pypi.acme.example/simple\n"})
        self.assertEqual(self.listed()[1], [])

    def test_npm(self):
        package = {"package.json": '{"dependencies":{"@acme/ui":"1.0.0","zod":"4.0.0"}}'}
        self.check({**package, ".npmrc": "@acme:registry=https://npm.acme.example/\n"}, "@acme/ui", "zod")
        self.check({**package, ".npmrc": "registry=https://npm.acme.example/\n"}, "zod")
        self.check({**package, ".npmrc": "", ".yarnrc.yml": 'npmScopes:\n  acme:\n    npmRegistryServer: "https://npm.acme.example"\n'}, "@acme/ui", "zod")
        self.files({".npmrc": "registry=https://registry.npmjs.org/\nsave-exact=true\n", ".yarnrc.yml": "nodeLinker: node-modules\n"})
        self.assertEqual(self.listed()[1], ["npm:@acme/ui@1.0.0", "npm:zod@4.0.0"])

    def test_other_ecosystems(self):
        self.files({"go.mod": "module acme.example/a\nrequire acme.example/secret/lib v1.0.0\nrequire github.com/spf13/cobra v1.8.0\n"})
        with mock.patch.dict(os.environ, {"GOPRIVATE": "*.corp.example,acme.example/secret"}):
            self.assertEqual(self.listed()[1], ["go:github.com/spf13/cobra@v1.8.0"])
        with mock.patch.dict(os.environ, {"GOPROXY": "https://athens.acme.example,direct"}):
            self.assertEqual(self.listed()[:2], (2, []))
        with mock.patch.dict(os.environ, {"GOPROXY": "https://proxy.golang.org,direct"}):
            self.assertEqual(len(self.listed()[1]), 2)

    def test_ruby_php_dotnet_jvm(self):
        self.check({"Gemfile": 'source "https://gems.acme.example"\ngem "acme_secret"\n'}, "acme_secret")
        (self.project / "Gemfile").unlink()
        self.check({"composer.json": json.dumps({"require": {"acme/secret": "1"}, "repositories": [{"type": "composer", "url": "https://satis.acme.example"}]})}, "acme/secret")
        (self.project / "composer.json").unlink()
        project = '<Project><ItemGroup><PackageReference Include="Acme.Secret" Version="1.0.0"/><PackageReference Include="Serilog" Version="4.0.0"/></ItemGroup></Project>'
        feed = '<configuration><packageSources><add key="nuget.org" value="https://api.nuget.org/v3/index.json"/><add key="acme" value="https://nuget.acme.example/v3"/></packageSources>%s</configuration>'
        self.check({"src/App.csproj": project, "nuget.config": feed % ""}, "Acme.Secret")
        mapping = '<packageSourceMapping><packageSource key="nuget.org"><package pattern="*"/></packageSource><packageSource key="acme"><package pattern="Acme.*"/></packageSource></packageSourceMapping>'
        self.check({"nuget.config": feed % mapping}, "Acme.Secret", "Serilog")
        for name in ("src/App.csproj", "nuget.config"):
            (self.project / name).unlink()
        self.check({"settings.gradle": 'dependencyResolutionManagement { repositories { mavenCentral()\n maven { url = uri("https://maven.acme.example/repo") } } }',
                    "app/build.gradle": "dependencies { implementation 'com.acme:secret:1.0' }"}, "com.acme:secret")

    @unittest.skipUnless(TOML, "tomllib needs Python 3.11")
    def test_cargo(self):
        manifest = '[package]\nname="a"\n[dependencies]\nserde="1"\nacme-secret={version="1",registry="acme"}\n'
        self.check({"Cargo.toml": manifest}, "acme-secret", "serde")
        self.check({"Cargo.toml": manifest, ".cargo/config.toml": '[source.crates-io]\nreplace-with = "acme"\n[source.acme]\nregistry = "sparse+https://cargo.acme.example/index/"\n'}, "serde")

    def test_a_typed_name_follows_the_project(self):
        self.files({"requirements.txt": "--index-url https://pypi.acme.example/simple\nx\n"})
        code, out = self.run_tool("--root", self.project, "pypi:acme-secret")
        self.assertEqual((code, self.asked), (2, []), out)
        code, out = self.run_tool("--root", self.project, "pypi:rich", "--public", "rich")
        self.assertEqual((code, self.asked), (0, ["pypi:rich"]), out)


class Runs(DependencyCase):
    def test_nothing_checked_is_not_clean(self):
        self.assertEqual(call_main(tool, "--root", self.root / "nope")[0], 2)
        self.assertEqual(self.run_tool()[0], 2)
        self.files({"environment.yml": "dependencies: [numpy]\n"})
        code, out = self.run_tool()
        self.assertEqual(code, 2)
        self.assertIn("environment.yml", out)
        self.files({"package.json": '{"name":"x"}'})
        code, out = self.run_tool()
        self.assertEqual(code, 0, "a readable manifest without dependencies has nothing to look up")
        self.assertIn("NOT READ", out)
        self.files({"package.json": "[]"})
        self.assertEqual(self.run_tool()[0], 2)

    def test_a_missing_include_is_not_silent(self):
        self.files({"requirements.txt": "-r gone.txt\nrich\n"})
        code, out = self.run_tool()
        self.assertEqual(code, 2)
        self.assertIn("gone.txt", out)

    def branch(self):
        self.files({"package.json": '{"dependencies":{"left-pad":"1.3.0","zod":"4.0.0"}}', "go.mod": "module a.example/x\nrequire github.com/spf13/cobra v1.8.0\n", "environment.yml": "dependencies: []\n"})
        self.git_in("init", "-q", "-b", "trunk")
        self.commit("one")
        self.git_in("switch", "-qc", "feature")

    def test_base_compares_with_the_merge_base(self):
        self.branch()
        self.git_in("switch", "-q", "trunk")
        self.files({"package.json": '{"dependencies":{"zod":"4.0.0"}}'})
        self.commit("trunk drops left-pad")
        self.git_in("switch", "-q", "feature")
        self.files({"src.js": "x\n"})
        code, out = self.run_tool("--base", "trunk")
        self.assertEqual((code, self.asked), (0, []), out)
        self.assertIn("adds 0 direct dependencies", out)

    def test_base_reads_go_and_counts(self):
        self.branch()
        self.files({"go.mod": "module a.example/x\nrequire github.com/spf13/cobra v1.9.0\nrequire github.com/nope/none v1.0.0\n", "moved/package.json": '{"dependencies":{"zod":"4.0.0"}}'})
        (self.project / "package.json").unlink()
        self.commit("two")
        code, out = self.run_tool("--base", "trunk", answers={"github.com/nope/none": None})
        self.assertEqual(code, 1, out)
        self.assertEqual(sorted(self.asked), ["go:github.com/nope/none@v1.0.0", "go:github.com/spf13/cobra@v1.9.0"], "a moved manifest adds nothing")
        self.assertIn("adds 1 direct dependency and changes the version of 1", out)
        self.assertIn("go.mod:3", out)
        self.assertEqual(self.run_tool("--base", "no-such-ref")[0], 2)

    def test_a_changed_manifest_that_cannot_be_read(self):
        self.branch()
        self.assertEqual(self.run_tool("--base", "trunk")[0], 0, "it did not change")
        self.files({"environment.yml": "dependencies: [evil]\n"})
        code, out = self.run_tool("--base", "trunk")
        self.assertEqual(code, 2, out)
        self.assertIn("environment.yml", out)

    def test_exclude(self):
        self.branch()
        self.files({"test/fixtures/x/package.json": '{"dependencies":{"made-up":"1.0.0"}}'})
        self.commit("fixture")
        answers = {"made-up": None}
        self.assertEqual(self.run_tool("--base", "trunk", answers=answers)[0], 1)
        self.assertEqual(self.run_tool("--base", "trunk", "--exclude", "^test/fixtures/", answers=answers)[0], 0)
        with self.assertRaises(SystemExit) as stop:
            self.run_tool("--exclude", "(")
        self.assertEqual(stop.exception.code, 2)

    def test_formats(self):
        self.files({"requirements.txt": "rich\nmade-up==1.0\n"})
        answers = {"made-up": None}
        _, out = self.run_tool("--format", "json", answers=answers)
        self.assertEqual([(f["rule"], f["path"], f["line"]) for f in json.loads(out)["findings"]], [("not-found", "requirements.txt", 2)])
        _, out = self.run_tool("--format", "github", answers=answers)
        self.assertIn("::error file=requirements.txt,line=2", out)
        _, out = self.run_tool("--format", "sarif", answers=answers)
        self.assertEqual(json.loads(out)["runs"][0]["results"][0]["ruleId"], "not-found")
        code, out = self.run_tool("--json", answers=answers)
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertLessEqual({"checked", "findings", "unchecked", "private_skipped", "errors", "not_read"}, set(data))
        self.assertEqual(data["findings"][0]["package"], "pypi:made-up@==1.0")
        self.files({"requirements.txt": "made-up==1.0  # apei-allow: internal stub on purpose\n"})
        self.assertEqual(self.run_tool(answers=answers)[0], 0)

    def test_another_public_registry_makes_it_unknown(self):
        self.files({"build.gradle": "repositories { google(); mavenCentral() }\ndependencies { implementation 'androidx.core:core:1.0.0' }"})
        code, out = self.run_tool(answers={"androidx.core:core": None})
        self.assertEqual(code, 2, out)
        self.assertNotIn("not-found]", out)

    def test_own_modules_are_not_sent(self):
        self.files({"go.mod": "module acme.example/app\nrequire acme.example/lib v1.0.0\n", "lib/go.mod": "module acme.example/lib\n",
                    "pom.xml": "<project><groupId>com.acme</groupId><artifactId>a</artifactId><dependencies><dependency><groupId>com.acme</groupId><artifactId>b</artifactId></dependency></dependencies></project>"})
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.asked, [])


class RegistryAnswers(unittest.TestCase):
    """The lookups, with the network replaced by recorded shapes."""

    def look(self, text, pages):
        dep = tool.parse_argument(text)

        def request(url, *args, **kwargs):
            answer = pages.get(url)
            if isinstance(answer, Exception):
                raise answer
            return None if answer is None else ((answer if isinstance(answer, str) else json.dumps(answer)).encode(), kwargs.get("headers", {}))
        import datetime
        with mock.patch.object(registries, "request", request):
            info = registries.LOOKUP[dep.ecosystem](dep)
        return [rule for _, rule, _ in tool.judge(dep, info, 30, datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc))], info

    def test_npm_removed_version(self):
        page = {"https://registry.npmjs.org/chalk": {"versions": {"5.6.0": {}, "5.6.2": {}}, "dist-tags": {"latest": "5.6.2"},
                                                      "time": {"created": OLD, "5.6.0": OLD, "5.6.1": "2025-09-08T13:13:05.239Z", "5.6.2": OLD}}}
        rules, _ = self.look("npm:chalk@5.6.1", page)
        self.assertEqual(rules, ["removed-version"])
        self.assertEqual(self.look("npm:chalk@5.6.0", page)[0], [])
        self.assertEqual(self.look("npm:chalk@9.9.9", page)[0], ["version-not-found"])
        dep = tool.parse_argument("npm:chalk@5.6.1")
        with mock.patch.object(registries, "fetch", return_value=page["https://registry.npmjs.org/chalk"]):
            message = tool.judge(dep, registries.lookup_npm(dep), 30, tool.parse_date("2026-12-01T00:00:00Z"))[0][2]
        self.assertIn("2025-09-08", message)
        self.assertNotIn("never published", message)

    def test_npm_placeholders(self):
        held = {"versions": {"0.0.1-security": {}, "0.0.0": {}, "0.0.2": {}}, "dist-tags": {"latest": "0.0.1-security"}, "time": {"created": OLD}}
        name = {**held, "description": "This package name is not currently in use, but was formerly occupied by another package."}
        self.assertEqual(self.look("npm:fs", {"https://registry.npmjs.org/fs": name})[0], ["placeholder"])
        self.assertEqual(self.look("npm:evil", {"https://registry.npmjs.org/evil": {**held, "description": "security holding package"}})[0], ["removed-malware"])
        self.assertEqual(self.look("npm:gone", {"https://registry.npmjs.org/gone": {"time": {"unpublished": {"time": OLD}}}})[0], ["unpublished"])

    def test_pypi(self):
        page = {"versions": ["1.0", "2.0"], "project-status": {"status": "active"}, "files": [
            {"filename": "pkg_x-1.0-py3-none-any.whl", "upload-time": OLD, "yanked": "broken"}, {"filename": "pkg-x-2.0.tar.gz", "upload-time": OLD, "yanked": False}]}
        pages = {"https://pypi.org/simple/pkg-x/": page}
        self.assertEqual(self.look("pypi:Pkg_X==1.0.0", pages)[0], ["deprecated"])
        self.assertEqual(self.look("pypi:pkg-x==2.0", pages)[0], [])
        self.assertEqual(self.look("pypi:pkg-x==3", pages)[0], ["version-not-found"])
        self.assertEqual(self.look("pypi:pkg-x", {"https://pypi.org/simple/pkg-x/": {"versions": [], "files": [], "project-status": {"status": "quarantined"}}})[0], ["quarantined"])
        self.assertEqual(self.look("pypi:sklearn", {"https://pypi.org/simple/sklearn/": page})[0], ["import-name"])

    def test_crates_go_and_gems(self):
        rows = "\n".join(json.dumps({"name": "serde", "vers": v, "yanked": y, "pubtime": "2015-01-01T00:00:00Z"}) for v, y in (("1.0.0", False), ("1.0.1", True)))
        pages = {"https://index.crates.io/se/rd/serde": rows}
        self.assertEqual([self.look(f"crates:serde@{v}", pages)[0] for v in ("1.0.0", "1.0.1", "2.0.0")], [[], ["deprecated"], ["version-not-found"]])
        base = "https://proxy.golang.org/github.com/!azure/x/"
        pages = {base + "@v/list": "v1.0.0\nv1.1.0\n", base + "@v/v1.0.0.info": {"Time": OLD}, base + "@v/v0.0.0-20200101000000-abcdefabcdef.info": {"Time": OLD}}
        self.assertEqual([self.look(f"go:github.com/Azure/x@{v}", pages)[0] for v in ("v1.0.0", "v0.0.0-20200101000000-abcdefabcdef", "v9.0.0")], [[], [], ["version-not-found"]])
        self.assertEqual(self.look("go:github.com/nope/x@v1.0.0", {})[0], ["not-found"])
        pages = {"https://rubygems.org/api/v1/versions/rack.json": [{"number": "3.1.0", "created_at": OLD}]}
        self.assertEqual([self.look(f"gem:rack@{v}", pages)[0] for v in ("3.1", "1.6.13")], [[], ["version-not-found"]])

    def test_composer_nuget_pub_hex_maven(self):
        pages = {"https://repo.packagist.org/p2/a/b.json": {"packages": {"a/b": [{"version": "v1.2.0", "time": OLD, "abandoned": "c/d"}]}}}
        self.assertEqual([self.look(f"composer:a/b@{v}", pages)[0] for v in ("1.2.0", "1.3.0")], [["deprecated"], ["version-not-found", "deprecated"]])
        flat, detail = "https://api.nuget.org/v3-flatcontainer/dapper/index.json", "https://api.nuget.org/v3/registration5-gz-semver2/dapper/index.json"
        entries = [{"catalogEntry": {"version": "2.1.0", "published": OLD, "listed": True, "deprecation": {"reasons": ["Legacy"]}}}, {"catalogEntry": {"version": "2.2.0", "published": "1900-01-01T00:00:00Z", "listed": False}}]
        pages = {flat: {"versions": ["2.1.0", "2.2.0"]}, detail: {"items": [{"items": entries}]}}
        self.assertEqual([self.look(f"nuget:Dapper@{v}", pages)[0] for v in ("2.1", "2.2.0", "3.0.0")], [["deprecated"], [], ["version-not-found"]])
        pages = {"https://pub.dev/api/packages/http": {"versions": [{"version": "1.0.0", "published": OLD, "retracted": True}, {"version": "1.1.0", "published": OLD}]}}
        self.assertEqual([self.look(f"pub:http@{v}", pages)[0] for v in ("1.0.0", "1.1.0")], [["deprecated"], []])
        pages = {"https://hex.pm/api/packages/ecto": {"inserted_at": OLD, "releases": [{"version": "3.0.0"}], "retirements": {"3.0.0": {"reason": "security", "message": "x"}}}}
        self.assertEqual(self.look("hex:ecto@3.0.0", pages)[0], ["deprecated"])
        base = "https://repo1.maven.org/maven2/com/x/y/"
        pages = {base + "maven-metadata.xml": "<metadata><versioning><versions>" + "".join(f"<version>{n}.0</version>" for n in range(1, 8)) + "</versions></versioning></metadata>", base + "0.1/y-0.1.pom": "x"}
        self.assertEqual([self.look(f"maven:com.x:y:{v}", pages)[0] for v in ("1.0", "0.1", "9.0")], [[], [], ["version-not-found"]])

    def test_only_a_definite_answer_counts_as_not_found(self):
        for code, expected in ((404, None), (410, None), (403, urllib.error.HTTPError), (500, urllib.error.HTTPError)):
            error = urllib.error.HTTPError("https://x.example", code, "x", {}, io.BytesIO())
            with mock.patch.object(registries.urllib.request, "urlopen", side_effect=error):
                if expected:
                    with self.assertRaises(expected):
                        registries.request("https://x.example")
                else:
                    self.assertIsNone(registries.request("https://x.example"))
            error.close()

    def test_young_neighbours(self):
        import datetime
        now = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
        rule = lambda text, info: [(s, r) for s, r, _ in tool.judge(tool.parse_argument(text), info, 30, now)]
        young = {"created": "2026-06-01T00:00:00Z", "releases": 1}
        self.assertEqual(rule("gem:railz", young), [("HIGH", "lookalike")])
        self.assertEqual(rule("pypi:httpz", {**young, "releases": 29}), [("MEDIUM", "lookalike")], "a project that keeps releasing is no hit-and-run squat")
        self.assertEqual(rule("go:github.com/gofiber/fiber/v3", young), [], "another major version")

    def rules(self, package, **info):
        import datetime
        now = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
        return [(s, r) for s, r, _ in tool.judge(tool.parse_argument(package), {"created": "2026-06-01T00:00:00Z", "releases": 1, **info}, 30, now)]

    def test_a_name_that_somebody_registered_later(self):
        for text in ("Benign slopsquatting research package", "Placeholder for an upcoming package; not ready for use.", "Dependency confusion test", "This package name is reserved", "Package placeholder"):
            self.assertEqual(self.rules("pypi:made-up", text=text, address=False), [("HIGH", "placeholder")], text)
        self.assertEqual(self.rules("pypi:ours", text="Reserved for the Acme project. Code arrives with 0.1.0.", address=True), [("MEDIUM", "placeholder")], "an honest reservation")
        self.assertEqual(self.rules("npm:thing", text="Fast things", address=False), [("MEDIUM", "thin-package")])
        self.assertEqual(self.rules("npm:gun1", text="", address=False, created=OLD), [("MEDIUM", "thin-package")], "old, but with nothing to go by")
        for info in ({"text": "Fast things", "address": True}, {"text": "Fast things", "address": None}, {"text": "Fast things", "address": False, "releases": 2},
                     {"text": "Fast things", "address": False, "created": OLD}, {"text": "Smart placeholder for missing images", "address": True},
                     {"text": "Detects slopsquatting in your lockfile", "address": True}, {"text": "Research tools for chemistry", "address": True},
                     {"text": "Placeholder for an upcoming package", "address": True, "releases": 40}):
            self.assertEqual(self.rules("npm:thing", **info), [], info)

    def test_scope_one_letter_away(self):
        self.assertEqual(self.rules("npm:@hestjs/core", releases=12, text="x", address=True), [("MEDIUM", "lookalike")])
        self.assertEqual(self.rules("npm:@hestjs/core", text="x", address=True), [("HIGH", "lookalike")])
        for name in ("@nestjs/core", "@acme/core", "@vitest/ui", "@vitejs/plugin-vue", "@expo/cli"):
            self.assertEqual(self.rules(f"npm:{name}", text="x", address=True), [], name)

    def test_details_come_from_the_registry(self):
        page = {"versions": {"1.0.0": {"license": "MIT"}}, "dist-tags": {"latest": "1.0.0"}, "time": {"created": "2026-06-01T00:00:00Z"}, "description": "Fast things"}
        self.assertEqual(self.look("npm:thing", {"https://registry.npmjs.org/thing": page})[0], ["thin-package"])
        rules, info = self.look("npm:thing", {"https://registry.npmjs.org/thing": {**page, "repository": {"url": "x"}}})
        self.assertEqual((rules, info["licenses"], info["latest"]), ([], ["MIT"], "1.0.0"))
        simple = {"versions": ["1.0"], "files": [{"filename": "x-1.0.tar.gz", "upload-time": "2026-06-01T00:00:00Z"}]}
        pages = {"https://pypi.org/simple/x/": simple, "https://pypi.org/pypi/x/json": {"info": {"summary": "Benign slopsquatting research package", "project_urls": None, "home_page": ""}}}
        self.assertEqual(self.look("pypi:x", pages)[0], ["placeholder"])
        self.assertEqual(self.look("pypi:x", {"https://pypi.org/simple/x/": {**simple, "versions": ["1", "2", "3"]}})[0], [], "no second request for a package with more releases")

    def test_build_metadata_and_old_commits(self):
        rows = json.dumps({"name": "toml", "vers": "1.2.3+spec-1.1.0", "yanked": False, "pubtime": OLD})
        self.assertEqual(self.look("crates:toml@1.2.3+spec-1.1.0", {"https://index.crates.io/to/ml/toml": rows})[0], [])
        base = "https://proxy.golang.org/github.com/a/b/"
        pages = {base + "@v/list": "v0.1.0\n", base + "@v/v0.1.0.info": {"Time": "2026-11-20T00:00:00Z"}, base + "@v/v0.0.0-20211028175153-1c139d1cc84b.info": {"Time": OLD}}
        self.assertEqual(self.look("go:github.com/a/b@v0.0.0-20211028175153-1c139d1cc84b", pages)[0], [], "the commit is years older than the first tag")
        self.assertEqual(self.look("go:github.com/a/b@v0.1.0", pages)[0], ["new-package"])

    def test_licenses(self):
        import dep_licenses
        rule = lambda *names: (dep_licenses.judge_license(list(names)) or [None])[0]
        for names in (("MIT",), ("(MIT OR GPL-3.0)",), ("GPL-2.0-or-later", "MIT"), ("LGPL-3.0-only",), ("GNU Lesser General Public License v3 (LGPLv3)",), ("GPL-2.0 WITH Classpath-exception-2.0",), ("Apache-2.0", "BSD-3-Clause"), ("CECILL-B",)):
            self.assertIsNone(rule(*names), names)
        for names in (("GPL-3.0",), ("GNU General Public License v2 or later (GPLv2+)",), ("AGPL-3.0-only",), ("SSPL-1.0",), ("MIT AND GPL-3.0",)):
            self.assertEqual(rule(*names), "license-copyleft", names)
        self.assertEqual([rule(), rule("UNLICENSED"), rule("BUSL-1.1"), rule("SEE LICENSE IN LICENSE.md")], ["license-missing", "license-limited", "license-limited", "license-unclear"])


class Hostile(DependencyCase):
    def test_blank_lines_and_open_comments_stay_linear(self):
        import time
        blank, start = "\n" * 100_000, time.process_time()
        for name, parser in manifests.PARSERS.items():
            for text in (blank, "/*" * 50_000, "<!--" * 50_000, "-r\n" * 30_000):
                try:
                    parser(text, name)
                    manifests.defined_names(name, text)
                except manifests.PARSE_ERRORS:
                    pass
        self.files({"requirements.txt": "x\n" + blank, "go.mod": "module a.example/x\n" + blank, ".npmrc": "registry" + blank})
        call_main(tool, "--root", self.project, "--list")
        self.assertLess(time.process_time() - start, 20)

    def test_no_python_warning_leaks(self):
        import warnings
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            manifests.parse_setup_py("import re\nre.compile('a\\.b')\nsetup(name='x')\n", "setup.py")
        self.assertEqual(seen, [])


class Vulnerabilities(DependencyCase):
    def malware(self, spec, versions=None, latest="1.13.2", **extra):
        """The shape of a record in github.com/ossf/malicious-packages, which OSV serves."""
        self.files({"package.json": json.dumps({"dependencies": {"evil": spec}})})
        affected = {"package": {"ecosystem": "npm", "name": "evil"}, **({"versions": versions} if versions else {"ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}]}]})}

        def answer(url, *args, data=None, **kwargs):
            if url.endswith("querybatch"):
                self.queries = json.loads(data)["queries"]
                return {"results": [{"vulns": [{"id": "GHSA-old", "modified": OLD}, {"id": "MAL-2026-1", "modified": OLD}]}]}
            self.assertTrue(url.endswith("/MAL-2026-1"), "an ordinary record cannot be judged without a version")
            return {"id": "MAL-2026-1", "affected": [affected], **extra}
        with mock.patch.object(registries, "fetch", answer):
            code, out = self.run_tool("--osv", answers={"evil": {"created": OLD, "releases": 90, "latest": latest}})
        return code, out

    def test_malware_is_looked_up_without_a_version(self):
        code, out = self.malware("^1.0.0")
        self.assertEqual(code, 1, out)
        self.assertIn("MAL-2026-1 lists this package as malicious", out)
        self.assertEqual(self.queries, [{"package": {"name": "evil", "ecosystem": "npm"}}])
        self.assertIn("its newest version 1.13.2", self.malware("^1.0.0", ["1.13.2"])[1])
        code, out = self.malware("^1.0.0", ["1.13.1"])
        self.assertEqual(code, 0, "one old version was compromised, as with chalk 5.6.1; the range does not say that it is installed")
        self.assertIn("[past-malware]", out)
        self.assertEqual(self.malware("^1.0.0", withdrawn="2026-10-01T00:00:00Z")[0], 0)

    def answers(self, url, *args, data=None, **kwargs):
        self.urls.append(url)
        if url.endswith("querybatch"):
            self.queries = json.loads(data)["queries"]
            self.pages = getattr(self, "pages", 0) + 1
            if self.pages == 1:
                return {"results": [{"vulns": [{"id": "GHSA-a"}, {"id": "PYSEC-b"}], "next_page_token": "t"} if q["package"]["name"] == "lodash" else {} for q in self.queries]}
            return {"results": [{"vulns": [{"id": "GHSA-c"}]} for _ in self.queries]}
        span = lambda fixed: [{"package": {"name": "lodash", "ecosystem": "npm"}, "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "3.0.0"}, {"introduced": "4.0.0"}, {"fixed": fixed}]}]}]
        return {"GHSA-a": {"id": "GHSA-a", "aliases": ["CVE-1"], "summary": "Command injection", "database_specific": {"severity": "HIGH"}, "affected": span("4.17.21")},
                "PYSEC-b": {"id": "PYSEC-b", "aliases": ["CVE-1"], "affected": []},
                "GHSA-c": {"id": "GHSA-c", "summary": "ReDoS", "database_specific": {"severity": "MODERATE"}, "affected": span("4.17.19-rc.1")}}[url.rsplit("/", 1)[1]]

    def test_known_vulnerabilities(self):
        self.files({"package.json": '{"dependencies":{"lodash":"4.17.18","zod":"4.0.0","open":"^1.0.0"}}'})
        self.urls = []
        with mock.patch.object(registries, "fetch", self.answers):
            code, out = self.run_tool("--osv")
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("[known-vulnerability]"), 1)
        self.assertIn("2 known vulnerabilities: GHSA-a (Command injection); GHSA-c (ReDoS)", out)
        self.assertIn("fixes all of them is 4.17.21", out)
        self.assertIn("1 name(s) have no exact version", out)
        self.assertNotIn("open", " ".join(re.findall(r"known-vulnerability.*", out)))

    def test_off_by_default_and_unknown_when_it_fails(self):
        self.files({"package.json": '{"dependencies":{"lodash":"4.17.18"}}'})
        with mock.patch.object(registries, "fetch", side_effect=OSError("no route")) as fetch:
            self.assertEqual(self.run_tool()[0], 0)
            fetch.assert_not_called()
            code, out = self.run_tool("--osv")
        self.assertEqual(code, 2, out)
        self.assertIn("api.osv.dev", out)

    def test_version_order(self):
        key = registries.version_key
        ordered = ["1.0.0-alpha.1", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.0.10", "1.2"]
        self.assertEqual(sorted(ordered, key=key), ordered)
        self.assertEqual(key("1.0"), key("1.0.0"))
        self.assertLess(key("2.0rc1"), key("2.0"))
        self.assertLess(key("2.0"), key("2.0.post1"))


if __name__ == "__main__":
    unittest.main()
