---
name: spec-check
description: "Finds requirements that nobody can test as written: vague words, missing acceptance criteria, contradicting numbers, duplicate ids, open TBDs (English and Turkish). Use when writing or reviewing a PRD, spec, or user stories, or to see which requirements lack a test."
argument-hint: "[spec files] [--tests tests/]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_spec.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_spec.py" *)
---

# Spec check

"The page must load quickly" passes every review and starts an argument after the release. The script finds sentences like this one and the contradictions between pages. What the product should do, only a conversation can settle; the second half of this page is about that.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_spec.py" docs/prd.md
python3 "${CLAUDE_SKILL_DIR}/scripts/check_spec.py" specs/ --tests tests/     # which ids no test names, and the reverse
python3 "${CLAUDE_SKILL_DIR}/scripts/check_spec.py" docs/prd.md --base main   # only the lines of this branch
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. It reads Markdown, text, Word, HTML, and CSV with one story in each row, such as a Jira export. No network.

Exit code 0 = no HIGH finding, 1 = HIGH finding, 2 = a file could not be read or holds no requirement.

| Finding | Severity | Means |
|---|---|---|
| `in-and-out` | HIGH if the words are the same | One item stands under scope and under non-goals |
| `duplicate-id` | HIGH | One id, two different requirements |
| `conflicting-values` | MEDIUM | "Session timeout" is 15 minutes here and 30 there, or "save up to 20 searches" and "save up to 50 searches" |
| `vague` | MEDIUM or LOW | No number and no rule behind "fast", "easy", "appropriate", "hızlı", "uygun". The message says what to write instead |
| `no-criteria` | MEDIUM | A user story without acceptance criteria |
| `open-point` | MEDIUM or LOW | TBD, an empty placeholder, "belirlenecek" |
| `unknown-id`, `no-test`, `test-for-unknown-id` | MEDIUM | An id that nothing defines, that no test names, or that only a test knows |
| `measure-without-number` | MEDIUM | Success measures without a number |
| `no-non-goals`, `no-measure`, `measure-without-baseline`, `unexplained-abbreviation` | LOW | Gaps that cost a discussion later |

## Act on the findings

Do not repair a requirement with a number that you made up. "Fast" becomes "within 800 ms" only when somebody who may decide has said so. Collect the findings into questions, most expensive first, and ask at most five at a time with a suggestion each: "Search: is 800 ms for 95 of 100 requests enough, or do you need less?"

If nobody can answer, write the open point with a name and a date. That is a better spec than a precise guess.

## Write the spec

**Before the first line**, find out four things. Ask for examples, not for opinions:

- Who has the problem, and what do they do today? "Tell me about the last time" brings facts. "Would you use" brings politeness.
- What happens if nothing is built? If the answer is "not much", say so.
- Which number should move, what is it today, and who looks at it when?
- What did others already decide or promise: dates, laws, contracts, older systems?

**Then one page**, in this order: the problem with one real example; the number that should move, from today's value to the target by a date; what people will be able to do; what stays out, chosen from the things somebody will expect; the rules with their limits and refusals; open questions with a name and a date. Leave out every heading that you have nothing to say about. A second page is for details that a developer asks for.

**For each rule** write the case that goes wrong as well: what happens at the limit, without permission, twice in a row, with no network. Most missing requirements are there.

**Keep the decisions.** One line for each: date, decision, who, the option that lost, and what would make you reopen it. Without the last part the same discussion returns every quarter.

## Traps

- A template that is filled in completely looks finished. Empty phrases in twelve sections hide the one question that matters.
- "Users want X" is a guess until you can point to a person, a ticket, or a number. Mark it as an assumption.
- An outcome is not a feature. "Launch the dashboard" is done on launch day; "support answers fall from 40 to 25 a day" is not.
- Acceptance criteria that only repeat the story test nothing. Each one needs a result that somebody can see.
- Word lists find smells, not defects. In one study an automatic check of this kind was right in 59% of its findings and saw 82% of the problems ([Femmer and others](https://ar5iv.labs.arxiv.org/html/1611.08847)). So read each finding, and do not make zero findings a goal.

## Measured

24 December 2026, on 346 public specifications from 40 repositories. The first unseen set (73 files) gave 6 HIGH findings and the second (90 files) 2. All 8 were wrong, with three causes: table rows, ids with a letter at the end, and ticket numbers. After those fixes a third unseen set (112 files, 1,961 requirements) gave one HIGH finding, also wrong and also fixed. Now all 346 files give no HIGH finding. So planted errors are found in the tests, but I have not yet seen the HIGH rules find a real error in a public file. `vague` gives about one finding for every three files.

After the rules for limits were added: 2,944 other Markdown files of 61 projects whose path says spec, PRD, requirement, or story gave no HIGH finding and three `conflicting-values`, none of them from the new rule. So it is quiet, and it has not yet found a real case.

## Limits

- It cannot see what is missing, except for a few sections. It does not know whether a requirement is wise.
- Vague words are searched in requirements, stories, and criteria, not in the background text, and never in a sentence that has a number.
- `--tests` finds an id in the test files. It does not know whether the test checks the right thing.
- To plan the work after the spec, use `plan-work`.

## Remember

> A requirement is finished when two people who disagree would still accept the same test.
