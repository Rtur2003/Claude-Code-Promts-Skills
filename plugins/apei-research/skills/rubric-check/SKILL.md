---
name: rubric-check
description: Checks marks against their rubric for wrong totals, missing marks, and wrong grades, and compares markers. Use after grading essays or exams, scoring interviews, or reviewing proposals, before results go out, or when asked whether the grading is fair.
argument-hint: "[scores.csv] --rubric [rubric.csv]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_grades.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_grades.py" *)
---

# Rubric check

A total that was added up wrongly, a mark in the wrong column, a marker who is two points stricter than the colleague: people on the receiving end notice, usually after the results are out. This script finds them before. A person decides about every mark; the script and you only point.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_grades.py" scores.csv --rubric rubric.csv --bands "A=90,B=80,C=70"
python3 "${CLAUDE_SKILL_DIR}/scripts/check_grades.py" interviews.csv --rubric rubric.csv --id candidate --grader interviewer
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

`scores.csv` has one row for each paper and marker with a column for each criterion, or one row for each single mark. `rubric.csv` has `criterion,max` and where needed `min,step,weight`; a Markdown table or JSON works too. Export a spreadsheet as CSV first. Comma, semicolon, and decimal comma are understood. The names in the rubric come first: with a criterion "Final", the column Final is an exam and not the total. Columns such as Total, Average, or Ortalama are each checked against the formula that most rows follow.

Exit code 0 = no HIGH finding, 1 = HIGH finding, 2 = nothing or not everything could be checked.

## Privacy

Findings name the row, never the person. No name, id, or comment is printed, and markers appear as "marker A". No network. Do not open the file yourself to look names up: the row number is enough for the person who asked. If you need to read a paper, ask for a copy without the name.

## What it reports

| Finding | Severity | Means |
|---|---|---|
| `wrong-total`, `out-of-range`, `not-a-number` | HIGH | The arithmetic or the entry is wrong. The formula of the total (sum, weighted, percent, mean) is taken from the majority of rows |
| `wrong-grade`, `tie-with-two-grades` | HIGH, MEDIUM if only rounding differs | The grade does not follow from the points, or equal points got two grades |
| `marked-twice`, `criterion-missing`, `unknown-criterion` | HIGH | Rows or columns that do not fit the rubric |
| `missing-mark`, `off-step` | MEDIUM | A blank, or 7.3 where the rubric has half points |
| `marker-severity` | MEDIUM | On the same papers one marker gives clearly fewer points |
| `far-apart` | MEDIUM | Two marks for one paper differ by 20% of the scale or more (`--apart`) |
| `low-agreement` | MEDIUM or LOW | Two markers read one criterion differently (weighted kappa under 0.6) |
| `near-border`, `flat-criterion`, `same-mark-everywhere`, `comment-and-mark` | LOW | Rows to read again |

## Act on the findings

1. Correct the HIGH entries from the original marks. They are clerical errors, not judgments.
2. **Far apart**: a third person marks the paper without seeing either mark. Do not take the average of 40 and 80; one of the two saw something.
3. **A strict marker**: let both explain two shared papers to each other, then let each look at their own marks again. Do not add points to a whole pile: the difference is an average and does not hold for each paper.
4. **Low agreement on one criterion**: read its wording. "Good use of sources" needs an example for each level.
5. **Near the border**: read the ones just below and the ones just above. Reading only those below moves results in one direction.
6. Say in the report how many papers were marked twice. Without shared papers the script cannot compare markers, and neither can you.

Never suggest a mark from the text of a comment, and never rank people by the output of this script.

## Traps for the people who mark

- **What you know about the person changes the mark.** In 20 studies with 1,935 graders, the same work got lower marks when the graders had been told of a different ethnic background, a learning difficulty, or poor earlier work ([g = 0.36](https://rune.une.edu.au/web/handle/1959.11/19701)). Hide names.
- **Order counts.** In 30 million records of one university, surnames from A to E got about 0.3 points of 100 more than in random order and late ones 0.3 less, and it was reversed where grading ran from Z to A ([University of Michigan](https://record.umich.edu/articles/study-alphabetical-order-of-surnames-may-affect-grading)). Shuffle the pile, and mark one question for everybody before the next.
- **The first impression spreads.** Marking criterion by criterion across all papers breaks it better than good intentions.
- **Kappa depends on the spread.** Where nearly everybody gets 8 of 10, kappa is low although the markers agree. Look at the share within 5% of the scale too.
- **High agreement is not correctness.** Two markers can share the same mistake.
- An AI that marks is one more marker. Give it papers that people have marked, compare it like the others, and check whether a law forbids or limits its use for grades or hiring.

## Measured

24 December 2026, synthetic data only, because public grade tables with rubrics are rare for good reason. In 300 random sets with two equally strict markers there was no HIGH finding, and 5 sets (1.7%) got a wrong `marker-severity`. The kappa agrees with the published test values of two other libraries. Not yet tried on real grade books.

## Limits

- It compares marks with marks. Whether 7 of 10 is right, only a reader of the paper can say.
- `comment-and-mark` looks for single words such as "excellent" or "missing", in English and Turkish.
- For many markers with few shared papers, a many-facet Rasch model does more than pairs. Use a statistics package.
- Different means of two groups are not reported, because the file does not say why they differ.

## Remember

> The script finds marks that contradict each other. Which of them is right, a person decides, with the paper in hand and the name covered.
