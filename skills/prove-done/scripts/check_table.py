"""Finds the checks that a project defines. Used by run_checks.py; it only reads files.

TABLE holds one row per ecosystem: which file marks it, and which commands check it. JavaScript, Python,
.NET, and Go need more than a row and have their own functions below. Standard library only.
"""

import json
import os
import re
import shutil
from collections import namedtuple
from fnmatch import fnmatch

import apei_yaml
from apei_report import read_text, walk

try:
    import tomllib
except ImportError:
    tomllib = None

# `hold` is the reason why a check is listed but not run unless its label is named.
Check = namedtuple("Check", "label command source note bodies hold", defaults=("", (), ""))
NOT_PROJECTS = {"node_modules", "vendor", "third_party", "examples", "example", "samples", "sample", "demo", "demos", "fixtures", "__fixtures__",
                "testdata", "test-fixtures", "templates", "template", "dist", "build", "target", "out", "deps", "_build", "site-packages",
                "playground", "benchmarks", ".venv", "venv", "lib", "libs", "addons", "test", "tests"}
NESTED_DEPTH, NESTED_LIMIT = 3, 12


# --- One row per ecosystem --------------------------------------------------------
# (family, marker files, condition or None, ((label, command), ...), reason to hold back or "")
# A condition gets the Folder. {marker} is the first matching file, {python} the Python command.

TABLE = (
    ("web3", ("foundry.toml",), None, (("build", "forge build"), ("test", "forge test")), ""),
    ("web3", ("hardhat.config.*",), lambda f: not f.script("test"), (("test", "npx --no -- hardhat test"),), ""),
    ("web3", ("Anchor.toml",), None, (("build", "anchor build"), ("test", "anchor test")), ""),
    ("rust", ("Cargo.toml",), lambda f: not f.has("Anchor.toml"),
     (("lint", "cargo clippy --all-targets{workspace} -- -D warnings"), ("test", "cargo test{workspace}")), ""),
    ("jvm", ("gradlew", "gradlew.bat"), None, (("test", "{gradlew} check"),), ""),
    ("jvm", ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"), lambda f: not f.has("gradlew", "gradlew.bat"), (("test", "gradle check"),), ""),
    ("jvm", ("pom.xml",), lambda f: not f.has("gradlew", "gradlew.bat"), (("test", "{mvn} -q verify"),), ""),
    ("jvm", ("build.sbt",), None, (("test", "sbt test"),), ""),
    ("ruby", ("bin/rails",), lambda f: f.has("test") and not f.has("spec"), (("test", "{ruby}bin/rails test"),), ""),
    ("ruby", ("Gemfile",), lambda f: f.has("spec"), (("test", "bundle exec rspec"),), ""),
    ("ruby", ("Rakefile",), lambda f: f.has("test") and not f.has("bin/rails", "spec"), (("test", "bundle exec rake test"),), ""),
    ("ruby", (".rubocop.yml",), None, (("lint", "bundle exec rubocop"),), ""),
    ("elixir", ("mix.exs",), None, (("test", "mix test"),), ""),
    ("elixir", (".formatter.exs",), None, (("format", "mix format --check-formatted"),), ""),
    ("dart", ("pubspec.yaml",), None, (("lint", "{dart} analyze"), ("test", "{dart} test")), ""),
    ("swift", ("Package.swift",), None, (("test", "swift test"),), ""),
    ("swift", ("*.xcworkspace", "*.xcodeproj"), lambda f: not f.has("Package.swift"), (("test", "xcodebuild test {xcode}"),), "needs a Mac with Xcode, and a scheme and destination that you choose"),
    ("php", ("artisan",), lambda f: not f.composer("test"), (("test", "php artisan test"),), ""),
    ("php", ("phpunit.xml", "phpunit.xml.dist", "phpunit.dist.xml"), lambda f: not f.composer("test") and not f.has("artisan"), (("test", "php vendor/bin/phpunit"),), ""),
    ("php", ("phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon"), lambda f: not f.composer("lint"), (("typecheck", "php vendor/bin/phpstan analyse"),), ""),
    ("cpp", ("platformio.ini",), None, (("build", "pio run"),), ""),
    ("cpp", ("platformio.ini",), lambda f: f.has("test") and f.says("platformio.ini", r"^\s*\[env:native\]|^\s*platform\s*=\s*native"), (("test", "pio test -e native"),), ""),
    ("cpp", ("platformio.ini",), lambda f: f.has("test") and not f.says("platformio.ini", r"^\s*\[env:native\]|^\s*platform\s*=\s*native"), (("test", "pio test"),), "needs a connected board, because platformio.ini has no native environment"),
    ("cpp", ("CMakeLists.txt",), lambda f: f.zephyr() and f.anywhere("testcase.yaml", "sample.yaml"), (("test", "west twister -T ."),), ""),
    ("cpp", ("CMakeLists.txt",), lambda f: f.zephyr(), (("build", "west build"),), "needs the board name: west build -b <board>"),
    ("cpp", ("CMakePresets.json",), lambda f: f.says("CMakePresets.json", r'"testPresets"') and not f.zephyr(), (("test", "ctest --preset {preset}"),), ""),
    ("cpp", ("CMakeLists.txt",), lambda f: not f.zephyr() and not f.has("platformio.ini"), (("build", "cmake -S . -B {cmake} && cmake --build {cmake}"),), ""),
    ("cpp", ("CMakeLists.txt",), lambda f: not f.zephyr() and not f.says("CMakePresets.json", r'"testPresets"') and f.cmake_tests(), (("test", "ctest --test-dir {cmake} --output-on-failure"),), ""),
    ("cpp", ("meson.build",), None, (("test", "{meson}meson test -C build"),), ""),
    ("zig", ("build.zig",), None, (("build", "zig build"),), ""),
    ("zig", ("build.zig",), lambda f: f.says("build.zig", r'step\(\s*"test"'), (("test", "zig build test"),), ""),
    ("r", ("DESCRIPTION",), lambda f: f.says("DESCRIPTION", r"^Package:") and f.has("tests/testthat"), (("test", 'Rscript -e "devtools::test(stop_on_failure = TRUE)"'),), ""),
    ("r", ("DESCRIPTION",), lambda f: f.says("DESCRIPTION", r"^Package:") and not f.has("tests/testthat"), (("check", 'Rscript -e "devtools::check(error_on = \'warning\')"'),), ""),
    ("julia", ("Project.toml",), lambda f: f.has("test/runtests.jl"), (("test", 'julia --project -e "using Pkg; Pkg.test()"'),), ""),
    ("haskell", ("stack.yaml",), None, (("test", "stack test"),), ""),
    ("haskell", ("*.cabal", "cabal.project"), lambda f: not f.has("stack.yaml"), (("test", "cabal test all"),), ""),
    ("ocaml", ("dune-project",), None, (("test", "dune test"),), ""),
    ("bazel", ("MODULE.bazel", "WORKSPACE", "WORKSPACE.bazel"), None, (("test", "bazel test //..."),), ""),
    ("terraform", ("*.tf", "*.tofu"), None, (("format", "{terraform} fmt -check -recursive"), ("check", "{init}{terraform} validate")), ""),
    ("terraform", ("*.tftest.hcl", "tests/*.tftest.hcl"), None, (("test", "{terraform} test"),), "can create real infrastructure"),
    ("helm", ("Chart.yaml",), None, (("lint", "helm lint ."),), ""),
    ("dbt", ("dbt_project.yml",), None, (("check", "dbt parse"),), ""),
    ("dbt", ("dbt_project.yml",), None, (("test", "dbt test"),), "queries the warehouse of your default dbt target"),
    ("godot", ("project.godot",), lambda f: f.has("addons/gut/gut_cmdln.gd"), (("test", "godot --headless -s addons/gut/gut_cmdln.gd -gexit"),), ""),
    ("godot", ("project.godot",), lambda f: f.has("addons/gdUnit4"), (("test", "bash addons/gdUnit4/runtest.sh -a res://test"),), "needs the variable GODOT_BIN and a display"),
    ("unity", ("ProjectSettings/ProjectVersion.txt",), None, (("test", "Unity -batchmode -projectPath . -runTests -testPlatform EditMode -testResults results.xml -logFile -"),), "needs the Unity editor and a license, and the project closed in the editor"),
    ("hooks", (".pre-commit-config.yaml",), None, (("check", "pre-commit run --all-files"),), "its hooks can rewrite files"),
)
FAMILY_MARKERS = {"node": ("package.json",), "deno": ("deno.json", "deno.jsonc"), "go": ("go.mod", "go.work"),
                  "python": ("pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "noxfile.py", "manage.py"), "dotnet": ("*.sln", "*.slnx", "*.csproj", "*.fsproj", "*.vbproj"),
                  "php": ("composer.json",)}
for _family, _markers, *_ in TABLE:
    FAMILY_MARKERS[_family] = tuple(dict.fromkeys((*FAMILY_MARKERS.get(_family, ()), *_markers)))
OTHER_MANIFESTS = ("requirements*.txt", "Makefile", "makefile", "GNUmakefile", "justfile", "Taskfile.yml", "Dockerfile", "Gemfile", "Podfile", "conanfile.*", "vcpkg.json", "flake.nix")

SCRIPT_LABELS = [
    ("typecheck", ("typecheck", "type-check", "check-types", "check:types", "types", "tsc")),
    ("lint", ("lint", "lint:check", "eslint")),
    ("format", ("format:check", "fmt:check", "prettier:check", "check:format")),
    ("test", ("test", "test:unit", "unit", "test:ci")),
    ("build", ("build",)),
    ("check", ("check", "verify", "validate")),
]
WATCHERS = re.compile(r"--watch(?!=false)|\bwatch\b|\bnext dev\b|\bvite\s*$|\bvitest\s*$")

# A command that changes files is no evidence: it repairs what it should report.
WRITES = re.compile(
    r"\s--(fix|write|apply|apply-unsafe|unsafe-fixes|autocorrect|autocorrect-all|update-?[sS]napshots?|updateSnapshot|snapshot-update)\b(?!-)"
    r"|\b(jest|vitest)\b[^&|;]*\s-u\b|\brubocop\b[^&|;]*\s-[aA]\b|\bgofmt\b[^&|;]*\s-w\b|\bprettier\b[^&|;]*\s-w\b|\bgo (mod tidy|generate)\b"
    r"|\b(cargo fmt|rustfmt|ruff format|black|dart format|mix format|terraform fmt|tofu fmt|forge fmt|biome format|deno fmt|dotnet format|isort|gofumpt|zig fmt)\b"
    r"(?![^&|;]*(--check|-check|--diff|--verify-no-changes|--set-exit-if-changed|--ci|\s-c\b|-d\b|-l\b|-q\b))"
)


class Folder:
    """One folder that may be a project. Everything is looked up on disk; nothing is run."""

    def __init__(self, path, files, problems, prefix=""):
        self.path, self.files, self.problems, self.prefix = path, files, problems, prefix
        self.names = sorted(os.listdir(path))

    def has(self, *names):
        return any(os.path.exists(os.path.join(self.path, name)) for name in names)

    def find(self, pattern):
        folder, _, name = pattern.rpartition("/")
        try:
            names = sorted(os.listdir(os.path.join(self.path, folder))) if folder else self.names
        except OSError:
            return []
        return [f"{folder}/{found}" if folder else found for found in names if fnmatch(found, name)] if "*" in name or name in names else []

    def anywhere(self, *names):
        return any(path.rsplit("/", 1)[-1] in names for path in self.files)

    def read(self, name):
        return read_text(os.path.join(self.path, name)) or ""

    def says(self, name, pattern):
        return bool(re.search(pattern, self.read(name), re.M))

    def problem(self, name, error):
        self.problems.append(f"{self.prefix}{name}: {error}")

    def json(self, name):
        if not self.has(name):
            return {}
        try:
            text = self.read(name)
            if name.endswith(("jsonc", "deno.json", "turbo.json", "nx.json")):  # comments and trailing commas are allowed there
                text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*[\s\S]*?\*/|,(?=\s*[}\]])', lambda m: m.group(1) or "", text)
            data = json.loads(text)
        except ValueError as error:
            self.problem(name, error)
            return {}
        return data if isinstance(data, dict) else {}

    def toml(self, name):
        text = self.read(name)
        if not text or tomllib is None:
            return {}
        try:
            return tomllib.loads(text)
        except ValueError as error:
            self.problem(name, error)
            return {}

    def yaml(self, name):
        try:
            data = apei_yaml.load(self.read(name))
        except apei_yaml.YamlError as error:
            self.problem(name, error)
            return {}
        return data if isinstance(data, dict) else {}

    def script(self, name):
        scripts = self.json("package.json").get("scripts")
        body = scripts.get(name) if isinstance(scripts, dict) else None
        return body if isinstance(body, str) and "no test specified" not in body else ""

    def composer(self, name):
        scripts = self.json("composer.json").get("scripts")
        return isinstance(scripts, dict) and name in scripts

    def zephyr(self):
        return self.says("CMakeLists.txt", r"find_package\(\s*Zephyr") or self.has("west.yml", ".west")

    def cmake_tests(self):
        return any(re.search(r"^\s*(enable_testing|add_test|include\s*\(\s*CTest|gtest_discover_tests|catch_discover_tests)\b", read_text(os.path.join(self.path, name)) or "", re.M | re.I)
                   for name in self.files if name.endswith(("CMakeLists.txt", ".cmake")) and name.count("/") <= 3)

    def values(self, marker):
        """What fills the braces in a command of TABLE."""
        windows = os.name == "nt"
        presets = [p.get("name") for p in self.json("CMakePresets.json").get("testPresets", []) if isinstance(p, dict)] if self.has("CMakePresets.json") else []
        terraform = "tofu" if self.find("*.tofu") or self.has(".opentofu-version") else "terraform"
        kind = "-workspace" if marker.endswith(".xcworkspace") else "-project"
        return {
            "marker": marker, "workspace": " --workspace" if self.says("Cargo.toml", r"^\[workspace\]") else "",
            "gradlew": "gradlew.bat" if windows else "./gradlew" if os.access(os.path.join(self.path, "gradlew"), os.X_OK) else "sh ./gradlew",
            "mvn": ("mvnw.cmd" if windows else "./mvnw") if self.has("mvnw") else "mvn", "ruby": "ruby " if windows else "",
            "dart": "flutter" if "sdk: flutter" in self.read("pubspec.yaml") else "dart", "xcode": f'{kind} "{marker}" -scheme <scheme> -destination <destination>',
            "preset": presets[0] if presets else "default", "cmake": next((n for n in ("build", "out", "cmake-build-debug") if self.has(n + "/CMakeCache.txt")), "build"),
            "meson": "" if self.has("build/build.ninja") else "meson setup build && ", "terraform": terraform,
            "init": "" if self.has(".terraform") else f"{terraform} init -backend=false && ",
        }

    def table_checks(self, families):
        found = []
        for family, markers, condition, checks, hold in TABLE:
            marker = next((hit for pattern in markers for hit in self.find(pattern)), None) if family in families else None
            if marker and (condition is None or condition(self)):
                values = self.values(marker)
                found += [Check(label, command.format(**values), marker, "", (), hold) for label, command in checks]
        return found


# --- JavaScript --------------------------------------------------------------------

def expanded(body, scripts, depth=4):
    """The script body with the bodies of the scripts that it calls, so that a hidden `--fix` or `|| true` is seen."""
    calls = re.findall(r"\b(?:npm|pnpm|yarn|bun)\s+(?:run(?:-script)?\s+)?([\w:.-]+)", body) if depth else []
    return [body, *(inner for name in calls if isinstance(scripts.get(name), str) and scripts[name] != body for inner in expanded(scripts[name], scripts, depth - 1))]


def member_scripts(folder, patterns):
    """{script name: [bodies]} over the workspace packages."""
    found = {}
    for path in folder.files:
        if not path.endswith("/package.json") or "node_modules/" in path:
            continue
        parent = path.rsplit("/", 1)[0]
        listed = [p.strip("./").rstrip("/") for p in patterns if isinstance(p, str) and not p.startswith("!")]
        if not any(fnmatch(parent, p) and ("**" in p or parent.count("/") == p.count("/")) for p in listed):
            continue
        try:
            scripts = json.loads(read_text(os.path.join(folder.path, path)) or "{}").get("scripts") or {}
        except (ValueError, AttributeError) as error:
            folder.problem(path, error)
            continue
        for name, body in scripts.items() if isinstance(scripts, dict) else ():
            if isinstance(body, str) and "no test specified" not in body:
                found.setdefault(name, []).append((parent, body))
    return found


def node_checks(folder):
    data = folder.json("package.json")
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    manager = str(data.get("packageManager", "")).split("@")[0]
    if not manager:
        locks = (("pnpm-lock.yaml", "pnpm"), ("pnpm-workspace.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"), ("bun.lockb", "bun"))
        manager = next((tool for lock, tool in locks if folder.has(lock)), "npm")
    found = []
    for label, names in SCRIPT_LABELS:
        for name in names:
            body = scripts.get(name, "")
            if not isinstance(body, str) or not body or "no test specified" in body:
                continue
            # A bare `vitest` watches for changes and would never exit.
            found.append(Check(label, f"{manager} run {name}", f"package.json: {body}", "CI" if WATCHERS.search(body) else "", tuple(expanded(body, scripts))))
            break
    have = {check.label for check in found}
    workspaces = data.get("workspaces")
    patterns = workspaces.get("packages", []) if isinstance(workspaces, dict) else workspaces if isinstance(workspaces, list) else []
    if folder.has("pnpm-workspace.yaml"):
        patterns = folder.yaml("pnpm-workspace.yaml").get("packages") or []
    members = member_scripts(folder, patterns) if patterns else {}
    if folder.has("turbo.json"):
        settings = folder.json("turbo.json")
        tasks, runner, where = settings.get("tasks") or settings.get("pipeline") or {}, "turbo run {}", "turbo.json"
    elif folder.has("nx.json"):
        tasks, runner, where = {**(folder.json("nx.json").get("targetDefaults") or {}), **members}, "nx run-many -t {}", "nx.json"
    else:
        tasks, runner, where = members, "", "workspace packages"
    for label, names in SCRIPT_LABELS:
        name = next((n for n in names if n in tasks and (n in members or where != "workspace packages")), None)
        if label in have or not name:
            continue
        group = members.get(name, [])
        bodies = tuple(body for _, body in group)
        note = "CI" if any(WATCHERS.search(body) for body in bodies) else ""
        source = f"{where}: {name} in {len(group)} package(s)" if group else f"{where}: {name}"
        if runner:
            command = {"pnpm": "pnpm exec ", "yarn": "yarn ", "bun": "bunx --no-install "}.get(manager, "npx --no -- ") + runner.format(name)
            found.append(Check(label, command, source, note, bodies))
        elif manager == "yarn":
            found += [Check(label, f'cd "{parent}" && yarn run {name}', f"{parent}/package.json: {body}", "CI" if WATCHERS.search(body) else "", (body,)) for parent, body in group[:NESTED_LIMIT]]
        else:
            command = {"pnpm": f"pnpm -r --if-present run {name}", "bun": f"bun run --filter '*' {name}"}.get(manager, f"npm run {name} --workspaces --if-present")
            found.append(Check(label, command, source, note, bodies))
    if manager == "bun" and not any(check.label == "test" for check in found) and any(re.search(r"[._](test|spec)\.[jt]sx?$", name) for name in folder.files):
        found.append(Check("test", "bun test", "test files", ""))
    return found


def deno_checks(folder):
    name = next(n for n in ("deno.json", "deno.jsonc") if folder.has(n))
    tasks = folder.json(name).get("tasks") or {}
    body = lambda task: task.get("command", "") if isinstance(task, dict) else str(task)
    found = [Check(label, f"deno task {task}", f"{name}: {body(tasks[task])}", "", (body(tasks[task]),)) for label, names in SCRIPT_LABELS for task in [next((n for n in names if n in tasks), None)] if task]
    have = {check.label for check in found}
    if "lint" not in have:
        found.append(Check("lint", "deno lint", name))
    if "test" not in have and any(re.search(r"(^|/)test\.[jt]sx?$|[._]test\.[jt]sx?$", path) for path in folder.files):
        found.append(Check("test", "deno test", "test files"))
    return found


# --- Python ------------------------------------------------------------------------

PYTHON_TEST = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")


def python_tests(folder):
    """("pytest" or "unittest", the folder that holds them), or (None, "")."""
    files = [name for name in folder.files if PYTHON_TEST.search(name) and not NOT_PROJECTS.difference({"tests", "test", "lib"}).intersection(name.split("/")[:-1])]
    if any(name.startswith("tests/") for name in files):
        files = [name for name in files if name.startswith("tests/")]
    if not files:
        return None, ""
    style = "pytest" if any(not re.search(r"^\s*(?:import|from) unittest\b(?!\.mock)", folder.read(name), re.M) for name in files) else "unittest"
    top = {name.split("/")[0] if "/" in name else "" for name in files}
    return style, ("tests" if top == {"tests"} else os.path.commonpath([os.path.dirname(name) for name in files]).replace(os.sep, "/") if "" not in top else "")


def names_pytest(folder):
    """True when the project lists pytest as a dependency or configures it outside pyproject.toml."""
    if "[pytest]" in folder.read("tox.ini"):
        return True
    files = [n for n in folder.names if re.fullmatch(r".*requirements.*\.(txt|in)|pyproject\.toml|setup\.(py|cfg)|Pipfile", n)]
    return any(folder.says(n, r"(?:^|[\s\"'\[])pytest\s*(?:$|[\"'=<>~!,;\[\]])") for n in files)


def python_checks(folder):
    tool = folder.toml("pyproject.toml").get("tool", {}) if folder.has("pyproject.toml") else {}
    tool = tool if isinstance(tool, dict) else {}
    setup_cfg = folder.read("setup.cfg")
    runner = "uv run " if folder.has("uv.lock") else "poetry run " if folder.has("poetry.lock") else "pdm run " if folder.has("pdm.lock") else ""
    found = []
    if "mypy" in tool or folder.has("mypy.ini", ".mypy.ini") or "[mypy]" in setup_cfg:
        found.append(Check("typecheck", f"{runner}mypy .", "mypy configuration"))
    elif "pyright" in tool or "basedpyright" in tool or folder.has("pyrightconfig.json"):
        found.append(Check("typecheck", f"{runner}{'basedpyright' if 'basedpyright' in tool else 'pyright'}", "pyright configuration"))
    elif "ty" in tool or folder.has("ty.toml"):
        found.append(Check("typecheck", f"{runner}ty check", "ty configuration"))
    if "ruff" in tool or folder.has("ruff.toml", ".ruff.toml"):
        found.append(Check("lint", f"{runner}ruff check .", "ruff configuration"))
    python = "python" if runner or shutil.which("python") else "python3"
    style, where = python_tests(folder)
    named = lambda table: next((name for name in ("test", "tests", "test:unit") if isinstance(table, dict) and name in table), None)
    environments = table_of(tool, "hatch", "envs")
    hatch = next((f"hatch run {'' if env == 'default' else env + ':'}{task}" for env, settings in environments.items() if (task := named(table_of(settings, "scripts")))), None)
    if "pytest" in tool or folder.has("pytest.ini", "conftest.py", "tests/conftest.py") or "[tool:pytest]" in setup_cfg:
        found.append(Check("test", f"{runner}pytest -q", "pytest configuration"))
    elif style and (style == "pytest" or names_pytest(folder)):
        found.append(Check("test", f"{runner}pytest -q", f"{where or 'test'}{'/ directory' if where else ' files'}"))
    elif folder.has("manage.py"):
        found.append(Check("test", f"{runner}{python} manage.py test", "manage.py"))
    elif style:
        found.append(Check("test", f"{runner}{python} -m unittest discover" + (f" -s {where}" if where else ""), f"{where or 'test'}{'/ directory' if where else ' files'}"))
    elif hatch:
        found.append(Check("test", hatch, "hatch script"))
    elif task := named(table_of(tool, "pdm", "scripts")):
        found.append(Check("test", f"pdm run {task}", "PDM script"))
    elif task := named(table_of(tool, "poe", "tasks")):
        found.append(Check("test", f"{runner}poe {task}", "Poe task"))
    elif folder.has("tox.ini", "tox.toml") or "tox" in tool or "[tox:tox]" in setup_cfg:
        found.append(Check("test", "tox", "tox configuration"))
    elif folder.has("noxfile.py"):
        found.append(Check("test", "nox", "noxfile.py"))
    elif "hatch" in tool and folder.has("tests"):
        found.append(Check("test", "hatch test", "hatch configuration"))
    return found


def table_of(value, *keys):
    for key in keys:
        value = value.get(key, {}) if isinstance(value, dict) else {}
    return value if isinstance(value, dict) else {}


# --- Go, .NET, PHP scripts ------------------------------------------------------------

def go_checks(folder):
    if folder.has("go.work"):  # `./...` at the top of a workspace fails when the top is no module
        text = re.sub(r"//.*", "", folder.read("go.work"))
        used = re.findall(r"^\s*use\s+([^\s(]+)", text, re.M) + [name for block in re.findall(r"^\s*use\s*\(([^)]*)\)", text, re.M) for name in block.split()]
        targets = " ".join("./..." if name.strip('"') in (".", "./") else f"{name.strip(chr(34)).rstrip('/')}/..." for name in used)
        return [Check("lint", f"go vet {targets}", "go.work"), Check("test", f"go test {targets}", "go.work")] if targets else []
    return [Check("lint", "go vet ./...", "go.mod"), Check("test", "go test ./...", "go.mod")]


def dotnet_checks(folder):
    if folder.has("ProjectSettings/ProjectVersion.txt"):
        return []  # Unity writes these files; they do not build on their own
    here = folder.find("*.sln") + folder.find("*.slnx")
    if len(here) == 1 or not here and len(folder.find("*.*proj")) == 1:
        return [Check("test", "dotnet test", "solution or project file")]
    solutions = here or [name for name in folder.files if name.endswith((".sln", ".slnx")) and name.count("/") <= 2]
    if solutions:
        return [Check("test", f'dotnet test "{name}"', name) for name in solutions[:3]]
    projects = [name for name in folder.files if name.endswith((".csproj", ".fsproj", ".vbproj"))]
    tests = [name for name in projects if folder.says(name, r"Microsoft\.NET\.Test\.Sdk|<IsTestProject>\s*true|MSTest\.Sdk")]
    return [Check("test", f'dotnet test "{name}"', name) for name in tests[:NESTED_LIMIT]] or [Check("build", f'dotnet build "{name}"', name) for name in projects[:NESTED_LIMIT]]


def composer_checks(folder):
    return [Check(name, f"composer run {name}", "composer.json") for name in ("lint", "test") if folder.composer(name)]


# --- Task runners -----------------------------------------------------------------------

def runner_checks(folder, have):
    """Targets of make, just, and task for labels that nothing else covers."""
    found = []
    targets = []
    for name in ("GNUmakefile", "makefile", "Makefile"):
        if name in folder.names:
            listed = {word for line in re.findall(r"^([A-Za-z][\w \t.-]*):(?!=)", folder.read(name), re.M) for word in line.split()}
            targets.append((name, "make", listed))
            break
    for name in ("justfile", "Justfile", ".justfile"):
        if name in folder.names:
            targets.append((name, "just", set(re.findall(r"^@?([A-Za-z][\w-]*)[^:=\n]*:(?!=)", folder.read(name), re.M))))
            break
    for name in ("Taskfile.yml", "Taskfile.yaml", "taskfile.yml", "Taskfile.dist.yml"):
        if name in folder.names:
            targets.append((name, "task", set(folder.yaml(name).get("tasks") or {})))
            break
    for source, tool, listed in targets:
        for name in ("typecheck", "lint", "test", "check", "build"):
            if name in listed and name not in have:
                found.append(Check(name, f"{tool} {name}", source))
                have.add(name)
    return found


# --- Everything together -------------------------------------------------------------------

SPECIAL = {"node": (("package.json",), node_checks), "deno": (("deno.json", "deno.jsonc"), deno_checks), "go": (("go.mod", "go.work"), go_checks), "php": (("composer.json",), composer_checks)}


def folder_checks(folder, families, top):
    found = []
    if "node" in families and folder.has("package.json"):
        found += node_checks(folder)
    if "deno" in families and folder.has("deno.json", "deno.jsonc"):
        found += deno_checks(folder)
    if "python" in families and (top or any(folder.find(pattern) for pattern in FAMILY_MARKERS["python"])):
        found += python_checks(folder)
    if "go" in families and folder.has("go.mod", "go.work"):
        found += go_checks(folder)
    if "dotnet" in families and (top and any(name.endswith((".sln", ".slnx", ".csproj", ".fsproj", ".vbproj")) for name in folder.files) or any(folder.find(p) for p in FAMILY_MARKERS["dotnet"])):
        found += dotnet_checks(folder)
    if "php" in families:
        found += composer_checks(folder)
    return found + folder.table_checks(families)


def discover(root, notes=None, problems=None):
    """The checks of the project, those of its workspaces, and those of folders with another ecosystem."""
    notes, problems = notes if notes is not None else [], problems if problems is not None else []
    files = [name for name in walk(root) if "node_modules/" not in name]
    top = Folder(root, files, problems)
    everything = set(FAMILY_MARKERS)
    found = folder_checks(top, everything, True)
    present = {family for family, markers in FAMILY_MARKERS.items() if any(top.find(pattern) for pattern in markers)}
    if any(check.command.startswith("dotnet") for check in found):
        present.add("dotnet")
    folders, extra, claimed = {}, [], []
    for name in files:
        parts = name.split("/")
        if 1 < len(parts) <= NESTED_DEPTH + 1 and not NOT_PROJECTS.intersection(parts[:-1]) and not any(p.startswith(".") for p in parts[:-1]):
            for family, markers in FAMILY_MARKERS.items():
                if any(fnmatch(parts[-1], pattern) for pattern in markers if "/" not in pattern):
                    folders.setdefault("/".join(parts[:-1]), set()).add(family)
    for parent, families in sorted(folders.items(), key=lambda item: (item[0].count("/"), item[0])):
        inside = {family for path, group in claimed if parent.startswith(path + "/") for family in group}
        wanted = families - present - inside
        same = families & present - {"node", "rust", "go", "jvm", "dotnet", "hooks", "terraform", "cpp"}
        if same - inside and not wanted:
            extra.append(parent)
        if not wanted or "hooks" in wanted and len(wanted) == 1:
            continue
        claimed.append((parent, wanted))
        if len(claimed) > NESTED_LIMIT:
            continue
        folder = Folder(os.path.join(root, parent), [n[len(parent) + 1:] for n in files if n.startswith(parent + "/")], problems, parent + "/")
        nested = [check for check in folder_checks(folder, wanted, False)]
        found += [check._replace(command=f'cd "{parent}" && {check.command}', source=f"{parent}/{check.source}") for check in nested]
    if len(claimed) > NESTED_LIMIT:
        notes.append(f"{len(claimed) - NESTED_LIMIT} more nested project(s), such as {claimed[NESTED_LIMIT][0]}; use --root for one of them")
    if extra:
        notes.append(f"not listed, because the top folder has checks of the same kind: {', '.join(extra[:6])}{' and more' if len(extra) > 6 else ''}. Use --root for one of them")
    found += runner_checks(top, {check.label for check in found if not check.command.startswith('cd "')})
    checks, seen = [], set()
    for check in found:
        if check.command in seen:
            continue
        seen.add(check.command)
        writes = next((body for body in (*check.bodies, check.command) if WRITES.search(body)), None)
        checks.append(check._replace(hold=check.hold or (f"it changes files: {writes[:80]}" if writes else "")))
    return checks


def manifests(root):
    """Files that show which tools a project uses, for the message when no check was found."""
    patterns = {pattern for markers in FAMILY_MARKERS.values() for pattern in markers if "/" not in pattern} | set(OTHER_MANIFESTS)
    found = [name for name in walk(root) if "node_modules/" not in name and any(fnmatch(name.rsplit("/", 1)[-1], pattern) for pattern in patterns)]
    return sorted(found, key=lambda name: (name.endswith("Dockerfile"), name.count("/"), name))


def ci_commands(root):
    """[(file, command)] from the `run:` and `script:` lines of GitHub Actions and GitLab CI."""
    found = []

    def lines(value, name):
        for text in value if isinstance(value, list) else [value]:
            if isinstance(text, str):
                joined = re.sub(r"\\\n\s*", " ", text)
                found.extend((name, line.strip()) for line in joined.splitlines() if line.strip() and not line.strip().startswith("#"))

    for name in walk(root):
        workflow = re.match(r"\.github/workflows/[^/]+\.ya?ml$", name)
        if not workflow and name != ".gitlab-ci.yml":
            continue
        try:
            data = apei_yaml.load(read_text(os.path.join(root, name)) or "")
        except apei_yaml.YamlError:
            continue
        jobs = (data.get("jobs") if workflow else data) if isinstance(data, dict) else None
        for job in jobs.values() if isinstance(jobs, dict) else ():
            if isinstance(job, dict) and workflow:
                for step in job.get("steps") or []:
                    lines(step.get("run") if isinstance(step, dict) else None, name)
            elif isinstance(job, dict):
                lines(job.get("script"), name)
    return list(dict.fromkeys(found))
