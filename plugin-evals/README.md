# Native Plugin Evals

Behavioral trigger cases for Claude Code's native `claude plugin eval` runner. The plugin manifest selects this directory through `experimental.evals` because `evals/` already contains the library's zero-cost static/live routing harness.

## Cases

Every skill has at least one request that should load it. The `ignore-` cases check that ordinary requests load none.

| Case | What happens | Graders |
|---|---|---|
| [audit-small-plugin](audit-small-plugin/prompt.md) | Activates the capability audit for a low-adoption Claude Code plugin candidate. | [capability-audit-fired](audit-small-plugin/graders/capability-audit-fired.md) |
| [broken-docs-links](broken-docs-links/prompt.md) | A docs folder about to be published. | [doc-link-audit-fired](broken-docs-links/graders/doc-link-audit-fired.md) |
| [check-suggested-package](check-suggested-package/prompt.md) | Checks an AI-suggested package before installing it. | [dependency-check-fired](check-suggested-package/graders/dependency-check-fired.md) |
| [find-evidence-research](find-evidence-research/prompt.md) | Routes a consequential comparison request to the evidence-driven research prompt. | [find-prompt-fired](find-evidence-research/graders/find-prompt-fired.md), [research-route](find-evidence-research/graders/research-route.md) |
| [hook-has-no-effect](hook-has-no-effect/prompt.md) | A hook in the project setup never fires. | [setup-audit-fired](hook-has-no-effect/graders/setup-audit-fired.md) |
| [ignore-one-line-fix](ignore-one-line-fix/prompt.md) | A one-line typo fix that needs no skill. | [no-skill-loaded](ignore-one-line-fix/graders/no-skill-loaded.md) |
| [ignore-simple-question](ignore-simple-question/prompt.md) | A language question that needs no skill. | [no-skill-loaded](ignore-simple-question/graders/no-skill-loaded.md) |
| [ignore-unrelated-copy-edit](ignore-unrelated-copy-edit/prompt.md) | Ensures capability-audit does not trigger for an unrelated local copy edit. | [no-skill-loaded](ignore-unrelated-copy-edit/graders/no-skill-loaded.md) |
| [is-it-really-done](is-it-really-done/prompt.md) | Asks for proof behind a "done" claim. | [prove-done-fired](is-it-really-done/graders/prove-done-fired.md) |
| [permission-rule-ignored](permission-rule-ignored/prompt.md) | A deny rule that has no effect. | [setup-audit-fired](permission-rule-ignored/graders/setup-audit-fired.md) |
| [plan-before-editing](plan-before-editing/prompt.md) | A change across several files with open questions. | [plan-work-fired](plan-before-editing/graders/plan-work-fired.md) |
| [question-a-green-build](question-a-green-build/prompt.md) | Questions a build that turned green after an AI change. | [diff-integrity-fired](question-a-green-build/graders/diff-integrity-fired.md) |
| [ready-to-commit](ready-to-commit/prompt.md) | A last check before a commit. | [deterministic-checks-fired](ready-to-commit/graders/deterministic-checks-fired.md) |
| [second-fix-failed](second-fix-failed/prompt.md) | A bug survived one fix. | [root-cause-fired](second-fix-failed/graders/root-cause-fired.md) |
| [ship-it-today](ship-it-today/prompt.md) | A release decision that rests on a claim. | [prove-done-fired](ship-it-today/graders/prove-done-fired.md) |
| [skill-never-triggers](skill-never-triggers/prompt.md) | A skill that the model does not pick up. | [skill-audit-fired](skill-never-triggers/graders/skill-audit-fired.md) |
| [stop-for-today](stop-for-today/prompt.md) | Ends a session with work unfinished. | [handoff-fired](stop-for-today/graders/handoff-fired.md) |
| [test-that-never-failed](test-that-never-failed/prompt.md) | A new test that passed at once. | [test-first-fired](test-that-never-failed/graders/test-first-fired.md) |
| [write-release-notes](write-release-notes/prompt.md) | Release notes from commit history. | [changelog-from-commits-fired](write-release-notes/graders/changelog-from-commits-fired.md) |
| [write-the-test-before](write-the-test-before/prompt.md) | New behavior, test first. | [test-first-fired](write-the-test-before/graders/test-first-fired.md) |

## Result

**These numbers belong to version 3.0.0.** In 4.0.0 most descriptions were reworded to say what a skill does and when to use it. The cases have not been run again, because each run costs money. The packs have their own cases in `plugins/<pack>/evals/`, which have not been run at all.

A cheaper test of the new wording, with 150 messages by somebody who had not seen the skills, is in [evals/README.md](../evals/README.md#blind-requests).

22 December 2026, Claude Code 2.1.354, Sonnet 5.6, with the final wording of every description:

| Cases | Runs each | Loaded the right skill |
|---|---|---|
| 14 requests for the other 13 skills | 3 | 42 of 42 |
| 4 requests for `setup-audit` and `prove-done` | 5 | 20 of 20 |
| 3 ordinary requests (`ignore-`) | 3 | 9 of 9 loaded none |

The first runs were worse, and we changed four skill descriptions because of them: `skill-audit`, `test-first`, `setup-audit`, and `prove-done`. The last wording of `setup-audit` replaced one that loaded in 6 of 10 runs. So these numbers show that the descriptions now fit these requests, not how often a skill loads for requests we did not write. The runs had no files and no other plugins, and only the `Skill` tool.

A case that passes once can still fail: `hook-has-no-effect` passed its only run and then failed three of three. Use several runs before you trust a result.

## Run

```bash
claude plugin eval . --runs 3 --ablation none --max-cost-usd 6 --no-publish --trust-plugin
```

Each case is a real model session. All cases three times cost about $5 at list price. Without `--ablation none` the runner adds a baseline without the plugin, which doubles the runs and cannot score a case that only asks whether a skill loaded. Use `--tag <skill>` to run the cases of one skill. Native Windows cannot run shell-granted eval cases because it has no Claude Code sandbox backend; these trigger cases request only the read-only `Skill` tool.
