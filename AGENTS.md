# AGENTS.md

Project memory for every coding agent. `CLAUDE.md` imports this file, so edit only this one.

## What this repository is

A Claude Code plugin named `apei` (MIT, English only) with two parts:

1. **Evidence tools**: scripts bundled as skills (`.claude/skills/`), hooks (`hooks/`), review agents (`.claude/agents/`), and a GitHub Action (`action.yml`).
2. **Prompt library**: Markdown under `prompts/english/`, built on the APEI cycle (Analyze, Plan, Execute, Iterate).

`REPOSITORY-MAP.md` maps every directory. `.claude/skills/find-prompt/SKILL.md` holds the only routing table.

## Commands

```bash
python3 -m unittest discover -s tests                                    # all scripts, hooks, and catalog consistency
python3 .agents/skills/sync.py                                           # after editing a skill: refresh the copies
python3 .claude/skills/doc-link-audit/scripts/check_links.py .           # links, anchors, orphan pages
python3 .claude/skills/prompt-audit/scripts/audit.py .                   # prompt structure and retired models
python3 .claude/skills/skill-audit/scripts/audit.py .claude/skills       # skill frontmatter and descriptions
python3 .claude/skills/setup-audit/scripts/audit_setup.py .              # this repository's own setup
python3 evals/run_routing_eval.py                                        # routing table, files, and cases agree; no model calls
bash .claude/skills/deterministic-checks/scripts/scan.sh .               # credentials and leftovers
npx markdownlint-cli2 '**/*.md'
claude plugin validate .
```

On Windows, use `python` instead of `python3`. `claude plugin eval . --no-publish`, `evals/run_routing_eval.py --claude`, and `evals/run_review_benchmark.py` make real model calls. Run them only when asked, with an explicit cost limit where the command has one.

## Rules for scripts and hooks

- Bash 3.2, POSIX awk, git, and the Python standard library only (Python 3.10 or newer). No `jq`, no gawk extensions, no `{n}` intervals in awk.
- "Could not check" is never "clean". Exit 0 = clean, 1 = finding, 2 = nothing was checked.
- Never print a credential. Build fake ones at run time in tests.
- A new rule needs a test for what it catches and a test for ordinary code it must leave alone.
- Hooks run on every tool call: no process per rule, and exit early when nothing applies.
- Every awk file that a hook passes with `-f` must exist, or the guard blocks each call.
- `hooks/scripts/lib/secrets.awk` and the copy in `deterministic-checks/scripts/` must be identical.
- A script ships inside a skill whose `SKILL.md` documents it, with its limits. The exceptions are `hooks/scripts/`, `tests/`, `evals/`, and `.agents/skills/sync.py`.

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
1. Create `.claude/skills/<name>/SKILL.md`, or `.claude/agents/<name>.md` and its path in `.claude-plugin/plugin.json`
2. Add tests in `tests/test_scripts.py` if it has a script, and for a skill a case in `plugin-evals/` that should load it, listed in `plugin-evals/README.md`
3. If it works outside Claude Code, add it to `SKILLS` in `.agents/skills/sync.py` and to `.agents/skills/README.md`, then run the script
4. List it in `README.md`, `REPOSITORY-MAP.md`, and `llms.txt`; the tests check this

### Add a new agent prompt
1. Create `prompts/english/agents/your-topic-prompt.md` using the template above; open with a "Use this when" line and a "Skip to" anchor list
2. Update `prompts/english/agents/INDEX.md` (task router and catalog table with a token estimate) and `prompts/english/INDEX.md`
3. Add a row to `.claude/skills/find-prompt/SKILL.md` and a case to `evals/cases/find-prompt-routing.jsonl`
4. Add it to the portfolio table in `README.md`, and to `llms.txt`

### Add a new project-type prompt
1. Create `prompts/english/project-types/your-domain-prompt.md`
2. Update `prompts/english/INDEX.md`
3. Add entry to the Foundation & Project Prompts table in `README.md`
4. Add relevant combinations to the Common Combinations table in `README.md`

### Add a usage example
1. Create a new file in `prompts/english/examples/`
2. Show real-world prompt usage with context and expected output

### Update documentation
1. Edit the relevant `.md` file
2. Ensure all relative links still resolve
3. Keep `CHANGELOG.md` updated for notable changes

### Archive overlapping prompts
1. Classify prompt as keep / merge / archive
2. Move archived prompt to `prompts/english/agents/archive/`
3. Add archive rationale in `prompts/english/agents/archive/INDEX.md`
4. Update active catalogs (`README.md`, `prompts/english/agents/INDEX.md`, `prompts/english/INDEX.md`)

## Quality Checklist

Before submitting changes:
- [ ] Content is accurate and follows best practices
- [ ] Markdown renders correctly (check headers, tables, code blocks)
- [ ] No spelling or grammar errors
- [ ] INDEX files updated if adding/removing prompts
- [ ] All relative links resolve to existing files
- [ ] Follows existing naming conventions (`kebab-case-prompt.md`)
- [ ] New prompts include Role, Protocol, Phases, and Remember sections
- [ ] README.md catalog tables updated if adding new prompts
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
- Don't publish a number (accuracy, speed, savings) that was not measured here
- Don't deviate from the APEI methodology in prompt design, or remove the Remember section
- Don't use absolute URLs for internal links
- Don't add filler or AI-cliché phrasing; every sentence carries information
