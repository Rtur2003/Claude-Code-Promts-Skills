---
name: prompt-audit
description: Checks this library's prompts for missing sections, missing index entries, retired model IDs, and wording that makes current models worse, such as all-caps orders or "think step by step". Use when adding, editing, or reviewing a prompt or guide in this repository, or after a new Claude model came out.
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/audit.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" *)
---

# Prompt audit

The script checks what can be counted. Whether a prompt is right and worth its tokens is your part.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" .                                    # the whole library
python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" prompts/english/agents/NAME.md       # one file
python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" . --json                             # findings and warnings apart
```

Exit code 0 = no findings, 1 = findings (with `--strict` also warnings), 2 = nothing was audited, or a file could not be read.

## Findings: fix them

| Check | Fails when |
|---|---|
| Sections | `## Role`, a protocol heading, phases, or `## Remember` is missing, or Remember is not last. Guides in `workflows/` are exempt |
| Navigation | An agent prompt has no `**Use this when:**`, or fewer than three links after `**Skip to:**` |
| Index | The file is named in neither `agents/INDEX.md` nor `prompts/english/INDEX.md` |
| Retired models | A retired ID appears outside a line or section that calls it retired |
| Filler | "Use best practices" and similar phrases from the list at the top of the script |

## Warnings: look at them

Code and template fences don't count, and neither does a sentence that argues against the pattern.

| Warning | Why |
|---|---|
| All-caps orders | Emphasis everywhere makes a model over-apply the rule |
| "Think step by step", "double-check", word limits, "always use a subagent" | Written for older models. Name the check to run, the reader, or the work that pays for a second agent |
| Reasoning in the answer | Current Claude models can refuse it |
| Rules without a reason | The reason is what covers the case you didn't list |
| Mostly code or templates, many checkboxes, a long Remember | Tokens for things the reader can write alone |
| Deprecated models | They still answer, with a date when they stop |

A warning can be wrong for your text. Keep the wording if you can say why.

## What it can't see

Wrong facts, old versions, dead links, and code that doesn't run. Check facts against the official page and write the date into the file, run `doc-link-audit` for links, and run the samples. Then compare the same task with and without the prompt; if nothing changes, it isn't worth loading.

Update `RETIRED_IDS` and `DEPRECATED_IDS` in the script from the [deprecations page](https://platform.claude.com/docs/en/about-claude/model-deprecations) when a model retires. Rules for the text itself are in [CONTRIBUTING.md](../../../CONTRIBUTING.md) and the [review checklist](../../../prompts/english/workflows/prompt-review-checklist.md).
