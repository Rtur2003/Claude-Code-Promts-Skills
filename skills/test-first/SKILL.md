---
name: test-first
description: Has a test written before the code and then runs it against the old code, to show that the test fails without the change it protects. Use when adding behavior or fixing a bug in code that has tests, when someone asks for TDD or "write a test for this", or when a new test passed on its first run.
argument-hint: "[behavior to add or bug to fix]"
---

# Test first

A test that has never failed might not be able to. This skill has you write the test before the code, and a script checks afterwards that the test really depends on it.

## 1. Choose what to test

Write down the behaviors as sentences: "a second charge with the same key returns the first receipt". Test each one at the outermost interface that is fast and repeatable, such as the exported function, the HTTP handler, or the command. Tests tied to private helpers break on every refactor and miss the bugs between the parts.

Take expected values from the requirement, a worked example, or a known-good source. A test that calculates its answer the way the code does agrees with the code even when both are wrong.

## 2. One behavior at a time

1. **Write one test and run it.** It must fail, and for the reason you expect. "Module not found" is not yet that reason: add an empty function and run again until the assertion itself fails.
2. **Write the least code that passes it.** Run the test, then the tests around it.
3. **Clean up while everything passes.** Change names and structure, not behavior.
4. Take the next behavior. Include the ones that go wrong: empty, duplicate, too large, not allowed, and the dependency that times out.

Mock what you do not control, such as the network, the clock, and payment providers. Use the real thing for your own code.

## 3. Prove it

When the change is finished, run the narrowest command that covers the new tests:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/prove_test.py" --cmd "npm test -- pay"
python3 "${CLAUDE_SKILL_DIR}/scripts/prove_test.py" --cmd "pytest tests/test_pay.py" --base main
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. The script runs your tests twice: in your working tree, and in a temporary git worktree that has your new tests but the old code. Installed dependencies are linked into the copy, not duplicated, so pass only the test command: one that installs packages is refused, and so is one that hides its exit code, such as `npm test | tail`.

| Exit | Meaning | Do |
|---|---|---|
| 0 | The tests pass with the change and fail without it | Read the failure it prints. If it says "weakly", the old code lacked a name, a parameter, or a file, and a test without any assertion fails in the same way; break the new behavior by hand once and see the test fail |
| 1 | The tests fail now, or they pass without the change too | In the second case they do not test this change. Fix the test, not the wording of your report |
| 2 | Could not tell, also when no test ran or every one was skipped | Say so. Do not report the tests as proven |

This works after the fact too: use it on a pull request or on tests another agent wrote.

## When not to

For a throwaway spike, a pure layout change, or generated code, tests written first cost more than they return. If the project has no tests at all, ask before you add a framework.

For code that exists and has no tests, first write tests that record what it does today. They pass at once, so the script cannot help. Break the code by hand to see each one fail.

## Limits

- It decides by path which changed files are tests: `tests/`, `spec/`, `androidTest/`, `integration_test/`, `MyApp.Tests/`, `*.spec.ts`, `*.cy.ts`, `*_test.go`, `test_*.py`, `*.feature`, `*.t.sol`, and similar. Name others with `--tests`.
- It judges the changed tests together. If one of five new tests fails without the change, the result is "proven". Narrow `--cmd` to one test to judge one.
- A flaky test, or one that needs a file git ignores such as `.env`, can fail in the copy for its own reasons. That is why you read the output.
- What the test command writes into `node_modules` or `.venv`, such as a cache, lands in your real folder. A `pretest` script that installs packages is not detected; do not use the script there.
- Repositories with submodules are not supported. If `node_modules` or an editable install links back to your working tree, a pass in the copy is reported as "could not tell".
- The run takes about twice as long as the command. If it is killed before it can clean up, `git worktree list` shows the leftover copy; unlink its dependency folders before you delete it.
- Code and tests in the same file, as in Rust unit tests, cannot be separated.

## Remember

> Passing shows that the test and the code agree. Failing without the change shows that the test was looking.
