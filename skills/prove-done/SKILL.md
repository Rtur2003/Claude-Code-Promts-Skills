---
name: prove-done
description: Finds the project's own tests, linters, type checks, and builds, runs them, and reports real exit codes with a fingerprint of the code they ran on. Use when asked "is it finished?" or "does it really work?", before a merge, commit, or PR, and before saying that work is done, fixed, or passing.
argument-hint: "[test | lint | typecheck | build]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/run_checks.py") Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/run_checks.py")
---

# Prove done

"All tests pass" is a claim. The command, its exit code, and the code it ran against are the proof. This skill produces the second so you can make the first.

## Steps

1. **See what the project checks.** This only lists; it runs nothing:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/run_checks.py"
   ```

   On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. `CLAUDE.md` or the CI workflow may name other checks; add those with `--cmd`. When nothing is found, the script prints the manifests it saw and the likely commands from the CI configuration.

2. **Run them** on the final version of the code:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/run_checks.py" --run
   python3 "${CLAUDE_SKILL_DIR}/scripts/run_checks.py" --run test --cmd "npm run test:e2e"
   ```

   In an unfamiliar repository read the commands first. Running them executes the project's code.

3. **Fix failures at their cause.** Do not skip the test, loosen the assertion, or lower the threshold. If you edited tests or configuration, run the `diff-integrity` skill as well.

4. **Check what the checks do not cover.** For each thing the user asked for, name the check that would fail if it were broken. If there is none, exercise it directly: call the endpoint, run the command, open the page.

5. **Report.** Paste the script's table, then the gaps:

   ```markdown
   | Check | Command | Exit code | Time |
   |---|---|---|---|
   | test | `npm run test` | 0 | 12.4s |

   working tree fingerprint: 3f9c1a0b22de

   Not verified: the webhook retry path; no test covers it and I have no sandbox key.
   ```

The fingerprint identifies the exact working tree. If you edit anything afterwards, the table describes older code, so run it again.

## What it finds

- JavaScript: scripts in `package.json`, npm, pnpm, Yarn, and Bun workspaces, Turborepo, Nx, Deno tasks.
- Python: pytest, unittest, Django, mypy, pyright, ty, ruff, and tox, nox, Hatch, PDM, or Poe when no test runner is configured.
- Rust and Go with their workspaces, .NET solutions, Gradle, Maven, sbt, Ruby and Rails, PHP, Elixir, Dart and Flutter, Swift, Haskell, OCaml, Julia, R, Zig, Bazel.
- CMake, CTest, Meson, PlatformIO, Zephyr, Foundry, Hardhat, Anchor, Godot, Terraform, OpenTofu, Helm, dbt.
- Targets in a Makefile, justfile, or Taskfile for whatever is still missing.

A folder with another ecosystem, such as `src-tauri/`, is listed with its own `cd`. The full table is in `scripts/check_table.py`.

Some checks are listed but not run unless you name their label: those that change files (`--fix`, `--write`, a formatter without `--check`), and those that need more than this machine, such as the Unity editor, a connected board, Xcode, or a data warehouse.

## When a 0 is not a pass

Exit code 1 means that a check failed. Exit code 2 means "not verified", never "no problems":

- **Nothing ran.** No check was found, each one needs its label, or a label you named does not exist. The script then lists the real ones.
- **No tests ran, or every test was skipped.** `jest`, `node --test`, `go test`, `cargo test`, and `ctest` can all exit with 0 without a single test, for example after a typo in a filter. The row says `(no tests ran)` or `(every test was skipped)`. When several suites print a summary, one that ran something is enough.
- **The exit code is hidden.** `npm test | tail`, `npm test || true`, `npm test; ls`, and `npm test &` return the code of something else. The row says `(hidden)`. Run the underlying command directly.
- **A manifest could not be read**, for example a `package.json` with a syntax error.

A check that failed before your change is still a failure. Say that it was already failing, and how you know.

## Limits

- It sees a hidden exit code in the command and in the `package.json` scripts behind it, not inside Makefile recipes or scripts that call other scripts.
- "No tests ran" is read from the output of more than 40 runners. One that stays silent looks like a pass: `go test` without `-v` prints `ok` when every test was skipped, and `mvn -q` and Gradle print no numbers at all.
- A command that prints more than 200 MB is stopped and counts as failed. For a failure the script shows the lines that name an error, not all of the output.
- Tools must be installed. The script installs nothing, but `cargo`, `gradle`, `terraform init`, and others download what the project declares.
- Servers that a check leaves running are stopped when it ends (not on Windows), and the check itself when the script is stopped. Only `kill -9` leaves it behind.
- Credentials in a command line are printed as `***`. Tokens that a test prints in an unusual form are not recognized.

Measured on 24 December 2026: of 3,396 distinct `package.json` scripts in 150 open-source projects, 25 were marked as hiding an exit code. All 25 do; three of them on purpose, such as `is-ci || husky`. The recognition of empty and skipped test runs was checked against the real output of 26 runners, from pytest and Jest to Gradle and CTest. For .NET, Swift, Elixir, Dart, GoogleTest, Catch2, and Karma it follows their source code; those were not run.

## Remember

> Report what ran, what it returned, and what nobody checked. An honest gap is more useful than a confident guess.
