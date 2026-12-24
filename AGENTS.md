# AGENTS.md

Project memory for every coding agent. `CLAUDE.md` imports this file, so edit only this one.

## What this repository is

A marketplace of Claude Code plugins (MIT, English only). The core plugin `apei` is the repository root and has two parts:

1. **Evidence tools**: scripts bundled as skills (`skills/`), hooks (`hooks/`), review agents (`agents/`), and a GitHub Action (`action.yml`).
2. **Prompt library**: Markdown under `prompts/english/`, built on the APEI cycle (Analyze, Plan, Execute, Iterate).

Nine packs for single fields live in `plugins/apei-*`, each with its own manifest, skills, evals, and README. `apei-all` only lists them as dependencies.

`REPOSITORY-MAP.md` maps every directory. `skills/find-prompt/SKILL.md` holds the only routing table.

## Commands

```bash
python3 -m unittest discover -s tests                                    # all scripts, hooks, and catalog consistency
python3 tools/sync_shared.py                                             # after editing shared/: refresh the copies in the skills
python3 skills/doc-link-audit/scripts/check_links.py . --orphans --strict   # links, anchors, orphan pages
python3 .claude/skills/prompt-audit/scripts/audit.py .                   # prompt structure and retired models
python3 skills/skill-audit/scripts/audit.py --strict skills plugins/*/skills .claude/skills   # skill frontmatter and descriptions
python3 skills/setup-audit/scripts/audit_setup.py .              # this repository's own setup
python3 tools/build_manifests.py --check                                 # manifests of other tools, versions, names
python3 tools/context_cost.py --check                                    # what each plugin adds to a session, with a budget
python3 tools/evidence_status.py --check                                 # table of measurements
python3 evals/run_routing_eval.py                                        # routing table, files, and cases agree; no model calls
bash skills/deterministic-checks/scripts/scan.sh .               # credentials and leftovers
npx markdownlint-cli2 '**/*.md'
claude plugin validate . --strict --profile directory                    # and the same for each folder in plugins/
```

On Windows, use `python` instead of `python3`. `claude plugin eval . --no-publish`, `evals/run_routing_eval.py --claude`, and `evals/run_review_benchmark.py` make real model calls. Run them only when asked, with an explicit cost limit where the command has one.

## Rules for scripts and hooks

- Bash 3.2, POSIX awk, git, and the Python standard library only (Python 3.10 or newer). No `jq`, no gawk extensions, no `{n}` intervals in awk.
- "Could not check" is never "clean". Exit 0 = clean, 1 = finding, 2 = something was not checked, even if it is one unreadable file of many.
- Never print a credential. Build fake ones at run time in tests.
- A new rule needs a test for what it catches and a test for ordinary code it must leave alone.
- Hooks run on every tool call: no process per rule, and exit early when nothing applies.
- Every awk file that a hook passes with `-f` must exist, or the guard blocks each call.
- Reading a file format belongs in `shared/`. Scripts import it by name, and `tools/sync_shared.py` puts a copy next to them, so that a skill folder works alone. Never edit a copy.
- Every check prints `HIGH`, `MEDIUM`, or `LOW` with path, line, and rule through `shared/apei_report.py`. HIGH is for what is demonstrably wrong.
- A script ends with `apei_report.run(main)`: a crash is then "not checked" (2) and never a finding (1).
- Before a check is published, run it on real projects it was not tuned on, read the findings, and write the numbers into the "Measured" section of its `SKILL.md`, with the date and the misses.
- `hooks/scripts/lib/secrets.awk` and the copy in `deterministic-checks/scripts/` must be identical.
- A script ships inside a skill whose `SKILL.md` documents it, with its limits. The exceptions are `hooks/scripts/`, `tests/`, `evals/`, `shared/`, and `tools/`.

## File Naming Conventions

| Type | Format | Example |
|------|--------|---------|
| Prompts | `kebab-case-prompt.md` | `code-review-prompt.md` |
| Guides | `kebab-case-guide.md` | `iterative-development-guide.md` |
| Index files | `INDEX.md` | `INDEX.md` |

## Prompt Structure Standards

Every prompt follows this template:

```markdown
# Prompt Title

> **Key Feature 1** | **Key Feature 2** | **Key Feature 3**

## Role
[Define what this prompt does]

## Protocol / Core Loop
[Main workflow — often uses a protocol acronym]

## Phases
[Phase details with templates and checklists]

## Remember
[Key takeaways — always the final section]
```

Key elements:
- **Protocol acronym**: Each prompt defines a memorable acronym for its core loop
- **Phases**: Detailed steps with Markdown templates and `- [ ]` checklists
- **Tables**: Used for options, comparisons, and structured data
- **Code blocks**: Used for command examples, templates, and diagrams
- **Remember section**: Closing callout with priority rules (always last)

## Markdown Style Guide

- Use `#` for title, `##` for major sections, `###` for subsections
- Tables for structured data (catalogs, options, comparisons)
- `> **bold text**` for callout/subtitle lines under the title
- Fenced code blocks with language tags where applicable
- `- [ ]` checklists inside phases
- `---` horizontal rules to separate major sections
- Keep prompts concise — include token count in catalog tables
- Use `⭐` emoji only for recommended/primary prompts in catalogs

## Common Tasks

### Add a new skill or agent
1. Create `skills/<name>/SKILL.md` for the core, or `plugins/<pack>/skills/<name>/SKILL.md` for a field. Most new skills belong in a pack: the core has a small context budget. An agent goes to `agents/<name>.md`
2. The description says what the skill does, then "Use when ..." with the words a user really says, in at most 330 characters. The name must carry the meaning alone, because some tools show only names
3. Add tests in `tests/`, and a case that should load the skill in `plugin-evals/` (core, listed in its README) or `plugins/<pack>/evals/`
4. List it in the README of its plugin and in `llms.txt`. Core skills and agents also go into `README.md` and `REPOSITORY-MAP.md`; packs only by name. The tests check this
5. Add it to the pack table in `skills/find-prompt/SKILL.md`
6. Run the three scripts in `tools/` without `--check` to refresh the generated files

### Add a new agent prompt
1. Create `prompts/english/agents/your-topic-prompt.md` using the template above; open with a "Use this when" line and a "Skip to" anchor list
2. Update `prompts/english/agents/INDEX.md` (task router and catalog table with a token estimate) and `prompts/english/INDEX.md`
3. Add a row to `skills/find-prompt/SKILL.md` and a case to `evals/cases/find-prompt-routing.jsonl`
4. Add it to `llms.txt`, and update the number of agent prompts in `README.md`. The README holds no table of prompts

### Add a new project-type prompt
1. Create `prompts/english/project-types/your-domain-prompt.md`
2. Update `prompts/english/INDEX.md` and `prompts/english/project-types/INDEX.md`
3. Add a row to `skills/find-prompt/SKILL.md` and a case to `evals/cases/find-prompt-routing.jsonl`
4. Add it to `llms.txt`. `README.md` names the project types in one sentence

### Add a usage example
1. Create a new file in `prompts/english/examples/`
2. Show real-world prompt usage with context and expected output

### Update documentation
1. Edit the relevant `.md` file
2. Ensure all relative links still resolve
3. Keep `CHANGELOG.md` updated for notable changes

### Retire a prompt
1. Classify prompt as keep / merge / retire
2. Move what is worth keeping into the prompt or skill that replaces it, then delete the file. No retired text ships with the plugin
3. Add a row with the replacement to `prompts/english/agents/archive/INDEX.md`
4. Update the active catalogs (`prompts/english/agents/INDEX.md`, `prompts/english/INDEX.md`) and the number in `README.md`

## Quality Checklist

Before submitting changes:
- [ ] Content is accurate and follows best practices
- [ ] Markdown renders correctly (check headers, tables, code blocks)
- [ ] No spelling or grammar errors
- [ ] INDEX files updated if adding/removing prompts
- [ ] All relative links resolve to existing files
- [ ] Follows existing naming conventions (`kebab-case-prompt.md`)
- [ ] New prompts include Role, Protocol, Phases, and Remember sections
- [ ] Number of prompts in `README.md` still right if adding or removing one
- [ ] Recommendations are concrete (no vague advice)

## Commit Messages

```
feat: add security audit prompt       # New features
fix: correct typo in API prompt        # Fixes
docs: improve README examples          # Documentation
update: enhance code review checklist  # Updates
```

## Things to Avoid

- Don't add non-English content
- Don't cite Claude Code features, commands, or model IDs from memory; verify them against `code.claude.com/docs` and `platform.claude.com/docs`
- Don't present retired or deprecated models as current; `prompt-audit` holds the list
- Don't publish a number (accuracy, speed, savings) that was not measured here. An invented result in an example counts too
- Don't deviate from the APEI methodology in prompt design, or remove the Remember section
- Don't use absolute URLs for internal links
- Don't add filler or AI-cliché phrasing; every sentence carries information
