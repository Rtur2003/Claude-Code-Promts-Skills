---
name: stats-check
description: Recomputes the statistics in a paper or thesis (p-values, confidence intervals, percentages, means, sample sizes) and asks about what does not fit. Use before submitting or reviewing, after an AI edited the results section, or when asked "do these numbers add up?".
argument-hint: "[paper.docx] [--all] [--whole]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_stats.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_stats.py" *)
---

# Stats check

`t(28) = 1.20, p = .03` cannot be right, because the first two numbers fix the third. Nobody recomputes that while reading. This script does. In 16,695 psychology articles about half had at least one p-value that did not fit, and one in eight had one on the wrong side of .05 ([Nuijten and others, 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC5101263)).

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_stats.py" paper.docx
python3 "${CLAUDE_SKILL_DIR}/scripts/check_stats.py" thesis.tex --all      # every recomputed p-value too
python3 "${CLAUDE_SKILL_DIR}/scripts/check_stats.py" paper.md --whole      # test every mean as an average of whole numbers
python3 "${CLAUDE_SKILL_DIR}/scripts/check_stats.py" - < results.txt       # pasted text
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. It reads Markdown, text, LaTeX, Word, and HTML, with decimal points or commas (`t(28) = 2,20; p = ,036`). For a PDF, run `pdftotext -layout` first. No network.

Exit code 0 = no HIGH finding, 1 = HIGH finding, 2 = a file could not be read or no result was found.

## What it reports

| Finding | Severity | Means |
|---|---|---|
| `p-decision` | HIGH | Statistic and degrees of freedom give a p on the other side of .05 (`--alpha`) than the text |
| `p-differs` | MEDIUM | The p does not fit, even when every number was rounded; the decision stays the same or is open |
| `one-sided-p` | MEDIUM | The text has half of the two-sided p and never says "one-tailed" |
| `corrected-p` | MEDIUM | The text has a larger p and mentions Bonferroni, Greenhouse-Geisser, or the like somewhere |
| `outside-its-interval`, `interval-reversed`, `interval-and-p` | MEDIUM | The estimate lies outside its interval, the limits are exchanged, or a 95% interval and p disagree about zero (or one, for ratios) |
| `share-differs`, `sizes-do-not-add-up` | MEDIUM | "48 of 160 (32%)"; N = 90 with groups of 45 and 44 |
| `impossible-mean`, `impossible-sd` | MEDIUM | No set of n whole numbers has this mean or this SD (GRIM and GRIMMER) |
| `words-and-p` | MEDIUM | "No significant difference (p < .01)", also in Turkish |
| `impossible-value` | MEDIUM | p above 1, a correlation above 1, a negative F |
| `p-is-zero` | LOW | p = .000 |

## Act on the findings

1. A finding is a question to the author, never an accusation. Most are a typing error, an old number after a new analysis, or a correction that the text does not mention. Write it that way in a review: "Could you check t(28) = 1.20, p = .03? I get p = .24."
2. Look at the output of the statistics program. The script knows that three numbers do not fit together, not which one is wrong. **Never change the p-value to the recomputed one** unless the program shows it.
3. `p-decision`: the sentence around it, the abstract, and the discussion may rest on that result. Read all three.
4. `impossible-mean`: ask first whether the data are whole numbers, whether several items were averaged (`--items 3`), and how many people answered this question. A missing answer changes n.
5. Report what was not recomputed too. The last lines of the output count it.

## Traps

- F and chi-square tests are one-tailed by nature, and their p is still "the" p. Do not halve it.
- A 95% interval of each group says little about the difference between the groups. Two intervals can overlap although the difference is significant.
- Degrees of freedom with decimals are normal: Welch's t-test, mixed models, Greenhouse-Geisser.
- For an equivalence test, a small p means "no large difference". The script skips sentences that name such a test.
- In "B = 2.40, SE = 0.37, β = .47, 95% CI [1.67, 3.13]" the interval belongs to B.
- "Not significant" is not "no effect". The script does not check that sentence; you should.

## Measured

24 December 2026. The p-values agree with SciPy 1.18.1 to nine digits in 20,000 random cases. Of 12,000 correct random results, half of them with decimal commas, none was reported; of 4,795 with a wrong decision, all were (4,781 as HIGH). The mean and SD rules match a complete search over small samples and the seven worked examples of the [GRIM paper](https://peerj.com/preprints/2064.pdf).

On files from GitHub (papers, theses, and texts taken from PDFs): after tuning on 473 files, 441 files from other repositories had 1,288 recomputed p-values in 169 files and gave 7 HIGH findings. Four are copies of one error that somebody planted for a test, three are in real papers, and in all seven the numbers contradict each other. Whether the authors had a reason, I cannot know. No impossible mean turned up in these files, so on real papers those two rules are untried.

## Limits

- It reads results with their degrees of freedom next to the p-value, and tables with columns such as t, df, and p. Regression tables, results in pictures, and formulas spread over several cells are not read.
- It checks the arithmetic, not the choice of test, the design, or the data.
- A program that reads more formats, with years of use: [statcheck](https://github.com/MicheleNuijten/statcheck) (R, APA style only). For means and SDs: [scrutiny](https://github.com/lhdjung/scrutiny) (R).
- For the results of your own A/B test, start from the raw counts with `experiment-check` in the pack `apei-data`.

## Remember

> Three numbers that do not fit together show that one is wrong, not which one, and not why.
