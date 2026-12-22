---
name: prove-done
description: Use when asked "is it finished?" or "does it really work?", before a merge, commit, or PR, and before saying that work is done, fixed, or passing — when a claim about code needs the project's own checks behind it, with real exit codes instead of a summary from memory.
argument-hint: "[test | lint | typecheck | build]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/run_checks.py") Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/run_checks.py")
---

# Prove Done

"All tests pass" is a claim. The command, its exit code, and the code it ran against are the proof. This skill produces the second so you can make the first.

## Steps

1. **See what the project checks.** This only lists; it runs nothing:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/run_checks.py"
   ```

   On Windows, run `python` instead of `python3`. The script reads `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, .NET, Gradle, Maven, Ruby, Elixir, Dart, Swift, and Composer files, and Make or just targets. `CLAUDE.md` or the CI workflow may name others; add those with `--cmd`.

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

## Rules

- Exit code 2 means nothing ran, or a check that hides its exit code returned 0. That is "not verified", never "no problems".
- A check that failed before your change is still a failure. Say that it was already failing, and how you know.
- Do not pipe a check into `tail` or `grep`, or add `|| true`. Either one replaces the check's exit code with its own. The script marks such commands, including ones inside `package.json` scripts, and does not count their 0 as a pass. It does not look inside Makefile recipes or scripts that call other scripts.

## Remember

> Report what ran, what it returned, and what nobody checked. An honest gap is more useful than a confident guess.
