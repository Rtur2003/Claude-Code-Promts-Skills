# Contributing

## Scope

This repository is **English-only**. Prompts are pure Markdown. Scripts live inside a skill or in `hooks/scripts/`, use only bash, awk, git, and the Python standard library, and come with tests.

## How to Contribute

| Type | Description |
|------|-------------|
| New prompts | Agent, project-type, or workflow prompts |
| False positives and missed cases | The exact command or diff, and what the script or hook said |
| Improvements | Better structure, clarity, outcome quality |
| Examples | Real-world APEI walkthroughs |
| Maintenance | Link fixes, catalog cleanup, retiring prompts |

## Prompt Quality Standard

Every prompt must contain:
- `## Role` (one or two sentences)
- A protocol section — `## Protocol: <ACRONYM>` or `## <Name> Protocol`
- Phase sections (`## Phase 1: …`, or a single `## Phases`) with `- [ ]` checklists or ordered steps
- `## Remember` (final section)

**Agent prompts** (`prompts/english/agents/`) also need, right under the `> **subtitle**` line:
- A `**Use this when:**` line — the concrete situation this prompt is for
- A `**Skip to:**` list of 3–5 anchor links that resolve to real headings in the file

Project-type prompts (`prompts/english/project-types/`) may keep their `## Overview` opener; the `## Role` and protocol sections are still required.

The routing table in `skills/find-prompt/SKILL.md` must have a row for every prompt.

### No Vague Advice Rule

Every recommendation should end with a concrete:
- decision, or
- tool, or
- validation step.

### Currency Rule

- Verify Claude Code features, commands, and model IDs against `code.claude.com/docs` and `platform.claude.com/docs` — never from memory.
- Do not present retired models as current. `prompt-audit` checks this against the list at the top of its script.
- State framework versions only after checking the current stable release.

Use this measurable checklist for prompt reviews:
- [Prompt Review Checklist](prompts/english/workflows/prompt-review-checklist.md)

## Script Standard

- Exit 0 = clean, 1 = finding, 2 = something was not checked, also when it is one file of many. A script that could not do its whole job must not look like a pass.
- Every rule has a test for what it catches and a test for ordinary code it must leave alone.
- Document the limits in `SKILL.md`. Never print a credential.
- After editing a file in `shared/`, run `python3 tools/sync_shared.py`.
- A new check needs a run on real projects that were not used to tune it. Publish the numbers, also the bad ones, in the skill's "Measured" section.
- A new skill belongs in a pack under `plugins/` unless almost every user needs it. `python3 tools/context_cost.py --check` enforces a budget.

The full rules are in [AGENTS.md](AGENTS.md).

## Retiring a Prompt

If a prompt is low-value or overlapping:
1. Classify as keep / merge / retire
2. Move what is worth keeping into the prompt or skill that replaces it, and delete the file
3. Add a row with the replacement to `prompts/english/agents/archive/INDEX.md`
4. Update the active indexes, the routing table, `llms.txt`, and the README

## Required PR Checklist

Complete the items that apply:

- [ ] Markdown renders correctly
- [ ] No spelling or grammar errors
- [ ] Internal relative links resolve
- [ ] Hypothetical example paths are plain code literals (not Markdown links)
- [ ] Catalog/index entries are updated (both INDEX files, `prompts/english/workflows/INDEX.md`, `project-types/INDEX.md`)
- [ ] `llms.txt` and `REPOSITORY-MAP.md` updated when adding/removing/renaming a prompt
- [ ] New prompts have the `Use this when` / `Skip to` header and a `~token` estimate in the agent catalog
- [ ] No vague advice language; no model/version claims stated from memory
- [ ] Prompt changes pass `Role / Protocol / Phases / Remember` review checklist
- [ ] Navigation consistency checked across `README.md`, `prompts/english/INDEX.md`, `prompts/english/agents/INDEX.md`, `prompts/english/workflows/INDEX.md`, and `llms.txt`
- [ ] Markdown lint passed: `npx markdownlint-cli2 '**/*.md'`

Run the checks before opening the PR:

```bash
python3 -m unittest discover -s tests
python3 skills/doc-link-audit/scripts/check_links.py . --orphans --strict
python3 .claude/skills/prompt-audit/scripts/audit.py .
npx markdownlint-cli2 '**/*.md'
```

## Commit Message Style

```text
feat: add new prompt
fix: correct catalog link
docs: improve usage guidance
update: retire overlapping prompt
```
