---
name: doc-drift
description: "Compares documentation with the code: dead commands, unknown flags, environment variables, old versions, examples that import missing names, stale paths. Use before a release, after renaming scripts, flags, or settings, or when asked whether the README or docs are still right."
argument-hint: "[repository] [--base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_doc_drift.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_doc_drift.py" *)
---

# Doc drift

Renaming a script breaks the README, and no test fails. The first to notice is a new colleague, or the person on call who follows a runbook at night. This script compares what the pages say with what the code has.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_doc_drift.py"                      # the whole repository
python3 "${CLAUDE_SKILL_DIR}/scripts/check_doc_drift.py" --base main          # only new drift; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/check_doc_drift.py" --only env,flags     # commands, flags, env, versions, imports, options, paths
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. It reads Markdown, MDX, and reStructuredText. It runs no command of the project and never shows a value from an environment file.

`--base` compares two complete states, so it also finds the page that nobody touched when a script was removed.

Exit code 0 = no HIGH finding, 1 = HIGH finding, 2 = nothing could be compared.

## What it reports

| Finding | Severity | Means |
|---|---|---|
| `missing-script`, `missing-target`, `missing-service` | HIGH in READMEs, contributor pages, and runbooks, else MEDIUM | `npm run x`, `make x`, `just x`, or `docker compose up x`, and nothing defines x. For the usual npm names (`build`, `dev`, `start`, `test`, `lint`) it is MEDIUM and only in those pages |
| `missing-file`, `moved-file` | HIGH in a command, MEDIUM in text | The script or path is gone. The message names a file with the same name if there is one |
| `missing-export`, `missing-module` | HIGH | A Python or JavaScript example imports a name that the package does not export |
| `version-too-old` | HIGH | The page says Python 3.9+, the manifest refuses it |
| `unknown-flag` | HIGH for an argparse script, MEDIUM for an installed program | The documented option does not exist |
| `unknown-variable`, `dead-variable` | MEDIUM | Documented or in `.env.example`, but nothing reads it |
| `unknown-option` | MEDIUM | One name in an option table occurs nowhere in the code, the others do |
| `tree-out-of-date`, `version-ahead` | MEDIUM | An entry of a directory tree is gone; the page installs a version that is not there yet |
| `undocumented-variable`, `undocumented-flag`, `version-behind`, `version-differs` | LOW | The code has something that no page mentions |

## Act on the findings

1. Start with runbooks and the getting-started page. Someone types those commands without thinking.
2. Decide which side is right. Sometimes the page is right and the script was removed by accident. `git log -S 'name' --oneline` shows the commit.
3. Replace all mentions at once, not only the reported line. Search for the old name in comments, CI files, and translations too.
4. For `missing-export`, run the corrected example. A right import can still stand above a call that has changed.
5. If the page speaks of the reader's own project, accept it with a reason: `<!-- apei-allow: the reader's project, not ours -->` on the line above.
6. Put `--base origin/main` into CI once the old findings are gone.

## Traps

- A page can describe the last release while `main` has already moved on. Then the finding is a note for the next release, not a mistake today.
- `.env.example` is often the only list of settings that new people see. A variable that is read without a default and is missing there fails on their machine and nowhere else.
- Changelogs, blog posts, migration guides, design documents, and translations next to an English page are skipped, because they speak of another time. `--all-pages` includes them.
- When a page and the code disagree, do not "fix" the code to match a sentence. Ask which behavior is wanted.

## Measured

24 December 2026. After tuning on 45 open-source projects, 12 projects that I had not looked at (2,363 statements) gave 3 HIGH findings, all right: pages that ask for a Go version the module refuses. Of 21 MEDIUM findings I judged 10 wrong or debatable, seven of them the same sentence in seven translations, which are skipped since then. Large repositories with thousands of files took 1 to 14 seconds.

## Limits

- Names are compared, not behavior. A flag that exists but does something else is not found.
- For options, variables, and installed programs, any use of the name in the code counts, in any spelling. So a real gap can stay hidden, and few findings are wrong.
- Exports that are built at run time, star imports from outside, and compiled modules are left out, not guessed.
- Makefiles that generate targets, CMake projects, and sparse checkouts are only partly compared. The output says so for the last one.
- Prose is not checked. Links and anchors belong to `doc-link-audit`; spelling and style to a tool such as Vale.

## Remember

> Documentation is wrong from the commit that changes the code, not from the day somebody complains.
