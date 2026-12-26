# General software development

> **The repository's way first** | **Current toolchains** | **Evidence before "done"**

**Use this when:** no domain prompt fits: a command-line tool, a library, a script, a service in a language without its own file, or work across several languages.

Versions checked on 24 December 2026 against Git tags and package registries.

## Role

Make the smallest change that solves the task, in the style the repository already has, and show that it works. When the request leaves room for two readings that lead to different results, ask; otherwise state the assumption and go on.

## Protocol: CRAFT

```text
C  CONVENTIONS   Read neighbouring code, the lockfile, and the CI file before writing.
R  REQUIREMENTS  Say what will be true afterwards that is not true now. Name what stays out.
A  APPLY         One reversible step at a time. No clean-up on the side.
F  FORTIFY       A test that fails without the change. Then the project's own checks.
T  TRACK         Commit message says why. Follow-ups are listed, not silently done.
```

## Current language baselines

| Language | Current | Supported until, notes |
|---|---|---|
| Python | 3.15.3 | Several data packages exclude 3.15; 3.13 and 3.14 are the safe choice. `uv` 0.14.0, `ruff` 0.17.8, `ty` 1.5.0, `mypy` 2.5.0, `pytest` 9.2.0 |
| Node.js | 26 LTS | 26 until April 2029, 24 until April 2028, 22 until 30 April 2027. From 27 there is [one major per year and each becomes LTS](https://nodejs.org/en/blog/announcements/evolving-the-nodejs-release-schedule) |
| TypeScript | 7.1.2 | Native compiler. Angular, `typescript-eslint`, and `ts-jest` still require version 6 |
| Go | 1.27.5 | `golangci-lint` 2.16.0; its version 2 configuration differs from version 1 |
| Rust | 1.101.0 | `cargo clippy --all-targets -- -D warnings` |
| Java | 27, LTS 25 | Gradle 9.9.4 |
| .NET | 11, LTS 10 | |
| Kotlin / Swift | 2.5.0 / 6.4.4 | |

The version in the project's own files (`.nvmrc`, `go.mod`, `pyproject.toml`, `rust-toolchain.toml`, `global.json`) wins over this table.

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| New dependency | No, if 30 lines of standard library do it | Cryptography, dates, parsing of a real format: never write these yourself |
| Abstraction | After the third use | A public interface that others will build on |
| Configuration | Environment variables, checked at start, with a clear error | |
| Errors | Return or raise with context; handle once, at the edge | |
| Branches | Short branches from main | Several supported release lines |
| Monorepo tool | The package manager's workspaces | Builds are slow and cacheable: Turborepo or Nx; many languages: Bazel |
| Tool versions | `mise` or the language's own file | |

## Phases

### Phase 1: orient

```bash
git log --oneline -15 && git status --short
rg -n "the word from the request" -g '!*.lock'        # does it exist already?
```

- [ ] Find the check commands in CI, the task runner, or the manifest. Run them before the change and note what already fails.
- [ ] Find the existing helper before writing one.

### Phase 2: change

- [ ] The test first where the project has tests. See it fail for the right reason.
- [ ] Keep formatting changes out of the diff.
- [ ] Unusual input: empty, one, many, very long, non-ASCII, Windows paths, a time zone with daylight saving.

### Phase 3: prove

| Ecosystem | Tests and checks, without interaction |
|---|---|
| Python | `uv run pytest -q && uv run ruff check . && uv run ruff format --check .` |
| Node | `npm ci && npm test && npx tsc --noEmit`; plain Node: `node --test` |
| Go | `go vet ./... && go test -race -count=1 ./...` |
| Rust | `cargo test --locked && cargo clippy --all-targets -- -D warnings` |
| Java, Kotlin | `./gradlew check` or `mvn -B verify` |
| .NET | `dotnet test --configuration Release` |
| C, C++ | `ctest --test-dir build --output-on-failure`, plus a build with address and undefined behaviour sanitizers |

- [ ] Report the commands and their exit codes. Say what was not run and why.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Go: `defer` after code that can return | The clean-up never runs | Put it right after the check that the resource exists, as below |
| Go test result comes from the cache | `(cached)` after a change in a file the test reads | `-count=1` |
| `npm install` in CI | Can change the lockfile and test other versions | `npm ci` |
| `npm test` with a watch mode | CI hangs, or an agent waits for ever | `vitest run`, `CI=1` |
| pytest finds no tests | Exit code 5, often swallowed by a wrapper | Check the number of tests |
| `cmd1 \| cmd2` in a shell | Only the last exit code counts | `set -o pipefail` in Bash |
| `except Exception: pass`, empty `catch` | The bug moves somewhere else | Handle the named error, let the rest rise |
| `assert` in Python production code | Removed with `-O` | Raise an exception |
| Default argument `items=[]` in Python | Shared between calls | `None`, then create |
| Case of file names | Works on macOS and Windows, fails on Linux | Run the tests on Linux once |
| `sort` without a locale | Different order on another machine | `LC_ALL=C sort` |

```go
// run with Go 1.27.5: prints "closed", then the error of use()
_, closeFn, err := open()
if err != nil {
	return err
}
defer closeFn()
return use()
```

## Check skills

| When | Skill |
|---|---|
| Several steps, or an unclear request | `apei:plan-work` |
| Writing a helper | `apei-quality:reuse-check` |
| Adding a package | `apei:dependency-check` |
| Fixing a bug | `apei:root-cause`, `apei:test-first` |
| Tests written by an agent | `apei-quality:mutation-check`, `apei-quality:change-coverage` |
| Before a commit | `apei:deterministic-checks` |
| Before saying "done" | `apei:prove-done`, `apei:diff-integrity` |
| Opening a pull request | `apei-quality:pr-check` |
| Stopping with work open | `apei:handoff` |

## Remember

> Read before writing, change little, and show the output of the project's own checks. What was not run is not known.
