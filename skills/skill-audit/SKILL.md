---
name: skill-audit
description: "Checks skills for what keeps them from loading or being chosen: broken frontmatter, misspelled fields, missing files, name clashes, descriptions that are cut off or nearly alike, and listing cost. Use when a skill never triggers, when the wrong skill loads, or before adding or publishing skills."
argument-hint: "[skills folder ...] [--portable]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/audit.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" *)
---

# Skill audit

A skill fails in silence. With broken frontmatter it loads without a description, a misspelled field is ignored, and a skill one folder too deep does not exist. This script finds the faults that need no model to see, adds up what the descriptions cost in every session, and names the pairs that Claude could confuse.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py"                              # .claude/skills and your personal skills
python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" path/to/plugin/skills        # or a single skill, a plugin, a repository
python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" --portable skills            # also for claude.ai, the Skills API, other agents
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. The script is read-only and offline. Your personal skills are in `~/.claude/skills`, or in `$CLAUDE_CONFIG_DIR/skills` when that variable is set.

Exit code 0 = no HIGH finding, 1 = HIGH finding (with `--strict` also MEDIUM), 2 = no skill was found or a file could not be read.

## What it finds

| Severity | Rules | Meaning |
|---|---|---|
| HIGH | `invalid-yaml`, `no-frontmatter`, `missing-description`, `not-utf8`, `refused-name`, `reserved-name` | Claude cannot match the skill to a request, or it does not load |
| HIGH | `missing-file`, `shadowed-skill` | A link leads nowhere; a personal skill of the same name wins over the project's |
| MEDIUM | `misspelled-field`, `listing-cut`, `description-length`, `overlapping-description` | It loads, but Claude lacks the words to choose it, or never sees them |
| MEDIUM | `nested-skill`, `duplicate-name`, `builtin-name`, `listing-budget` | Wrong depth, two owners of one name, or more description text than the listing holds |
| LOW | `missing-when`, `missing-what`, `lists-steps`, `first-person`, `long-body`, `name-mismatch`, `name-format`, `angle-brackets` | Advice from the docs; decide case by case |

With `--portable`, fields and names outside the Agent Skills format become HIGH, because uploads refuse the file.

## How to act on it

1. **The skill never fires.** Fix HIGH first. Then read the description as a user would type: purpose first, then "Use when ..." with their words, not yours. The docs ask for both halves, in the third person.
2. **The wrong skill fires.** Look at "Closest descriptions" at the end of the output. Say in each of the two when to take the other, or merge them.
3. **Too many skills.** The listing holds about 1% of the context window for all skills together, and descriptions of the least-used skills are dropped first. Names stay. Shorten the most expensive entries, or set `disable-model-invocation: true` on skills that only people start.
4. **Keep a finding you disagree with** by writing `# apei-allow: reason` on the line above it in the frontmatter.

Do not rewrite a description that already works because of a LOW finding.

## Facts that are easy to get wrong

Read on 24 December 2026 in the [skills reference](https://code.claude.com/docs/en/skills).

- `when_to_use` has underscores; every other field has hyphens. Subagents write `disallowedTools`, skills write `disallowed-tools`. `tools:` does nothing in a skill.
- `name` in the frontmatter now sets the command. The folder name works as well.
- A personal skill beats a project skill of the same name. Plugin skills never collide, because the plugin name comes first.
- The validator of Claude Code 2.1.357 accepts an unquoted colon followed by a space in a description, but claude.ai uploads and other agents may not. Quote the value.
- Skills that you add on claude.ai are synced to `~/.claude/skills/synced/` and get the prefix `anthropic-skills:`, so they never collide with yours. They cost listing space too. The script counts them and does not judge them, because you change them on claude.ai.
- Limits: name 64, description 1,024 (Agent Skills format), description plus `when_to_use` 1,536 (cut in the listing), body under 500 lines.

## Related tools

`/doctor` estimates the listing cost of a running session and `/skill-doctor` shows which skills are used; neither runs in CI. `claude plugin validate <folder>` also parses the frontmatter, but does not report misspelled fields, missing files, or missing halves of a description.

## Limits

- It cannot tell whether Claude picks the skill. Write an eval with the requests users type and run `claude plugin eval`.
- Word overlap is not meaning. Two skills with different words for the same job are not reported. The 0.85 limit reported 12 pairs among 6,964 skills in 76 public collections; about half were true doubles, the rest template siblings such as one skill per file format.
- Descriptions that are not in English are not judged for their halves.
- Skills in managed settings are not read.
- `missing-when` looks for words such as "Use when". Of 11,819 different public descriptions, 4,562 have none, and many of those are clear without it. That is why it is only LOW.

Measured on 23 December 2026 on 97 public repositories with 20,765 skill files, many of them copies: 357 HIGH findings (344 links to missing files, 10 files without frontmatter, 3 without a description). Of 36 broken links read by hand, 2 were false: files that the skill writes itself. On 6 repositories that were not used for tuning (300 skills): 0 HIGH, 8 MEDIUM.

## Remember

> A clean result means that the skill can work. Whether it fires on the right requests is a test you still have to run.
