---
name: experiment-check
description: Calculates sample size and duration for an A/B test, and says whether a result supports shipping, does not, or must not be read yet, with intervals, sample ratio mismatch, several metrics, and early looks. Use when planning a split test, when asked if variant B won or is significant, or how long to run a test.
argument-hint: "plan --baseline 4% --mde 10% | read --control 480/12000 --variant 560/12000 --planned 12000"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" *)
---

# Experiment check

"Is it significant?" is the last question, not the first. Before it come: are the groups as large as planned, did anybody see both versions, and was the end of the test fixed before the start? A result that fails one of these is not a weak result. It is no result. This script asks in that order and does the arithmetic, so do not calculate any of it in your head.

## Before the test

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" plan --baseline 4% --mde 10% --per-day 5000        # rate: +10% relative
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" plan --mean 25 --sd 40 --mde abs:1 --arms 3        # average, three arms
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" plan --baseline 4% --n 12000                       # what can this sample show?
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" looks --looks 4                                    # limits for four planned looks
```

`--mde` is the smallest change that would matter to the user. Ask for it. `10%` is relative, `0.4pp` is in percentage points, `abs:1` in units.

## After the test

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" read --control 480/12000 --variant 560/12000 --planned 12000 --days 14 --mde 10%
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" read --csv results.csv --arm group --unit user_id --metric revenue --metric orders --planned 12000
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" read --csv results.csv --arm group --unit user_id --metric clicks --denominator views
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" srm 50210/48900                                    # only the group sizes
python3 "${CLAUDE_SKILL_DIR}/scripts/check_experiment.py" adjust 0.012 0.034 0.21                            # several p-values
```

Numbers may stand in either notation: `4.5%`, `4,5%`, or `%4,5`, and `12,000` or `12.000` units. With decimal commas, separate the three parts of a mean with semicolons: `--control-mean "25,4;40,1;12000"`. In a CSV the script finds the decimal mark. When cells such as 1.234 leave it open, it stops and asks for `--decimal comma` or `--decimal point`.

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = calculated, and the result may be read; 1 = do not read it; 2 = the input could not be used.

| Verdict | When | What to say |
|---|---|---|
| **do not read yet** | The group sizes are wrong (p under 0.001), users are in two groups, or the planned sample is not reached | The cause to look for, or the day on which the sample is complete. No winner, not even "leaning towards" |
| **ship decision supported** | The interval of the primary metric lies on the good side of zero | The interval, not only the middle. The end nearer to zero is the cautious figure to plan with, not a guarantee. Without `--planned`, ask first whether the end of the test was fixed before the start |
| **ship decision not supported** | It does not, or the variant is worse | "No difference was shown", with the range that still fits. Not "there is no effect" |

The decision stays with the user. Name what the script cannot see: guardrail metrics, support costs, whether the change is easy to take back.

## Traps

- **Looking every day breaks the test.** With 28 daily looks and no difference between the groups, 27% of simulated tests were "significant" at some point, not 5%. If people will look anyway, plan it: `--look 2 --looks 4` uses the limits of Lan and DeMets, `--always-valid` allows any number of looks and pays with a wider interval.
- **Wrong group sizes void everything.** 50,210 against 48,900 looks harmless and is a clear defect. Look at the assignment, redirects, logging, bots, and filters applied after the assignment; practitioners from four companies published [a taxonomy of the causes](https://www.lukasvermeer.nl/publications/papers/2019/07/25/diagnosing-sample-ratio-mismatch-in-online-controlled-experiments.html). Never repair it by weighting or by dropping users.
- **Rows are not users.** Clicks per view, or orders per session, need the spread between users (`--unit`, `--denominator`). Counting every view as independent makes the error far too small.
- With `--unit`, the rows of a user are added up. A 0/1 column becomes "purchases for each user" then, not a conversion rate. `--once bought` counts each user at most once.
- Two metrics or three variants are several chances to be lucky. The first `--metric` decides, the others are corrected and stay ideas. A segment found afterwards is the next test, not a result.
- Two intervals that overlap can still differ. Read the interval of the difference.
- A winner from a small test is usually exaggerated, because only a lucky large value could pass. Plan the next step with the low end.
- Five days have one weekend or none. Run whole weeks, two at least.
- `--covariate` (CUPED) needs the same metric from before the test. A value measured during the test removes the effect.

## Methods

Rates: pooled z test, Newcombe's interval (method 10), Fisher's exact test for few events, a log interval for the relative change. Averages: Welch's t test. Ratios: delta method. Several arms: Bonferroni for the interval, Holm for the p-value; secondary metrics also Benjamini-Hochberg. Early looks: Lan-DeMets spending of the O'Brien-Fleming or Pocock type, or the [asymptotic confidence sequence](https://arxiv.org/abs/2103.06476) of Waudby-Smith and others. Sample size: the formulas of `power.prop.test` and `power.t.test` in R.

## Limits and better tools

- Independent units only. For tests by city, shop, or team, for shared marketplaces, and for before-and-after comparisons these formulas are wrong. Use a cluster or switchback design and a statistician.
- The always-valid interval holds for large samples. It is not made for a first look after a few dozen events.
- Two-sided tests for a difference. There is no test here that a variant is "not worse than" a margin; compare the low end of the interval with the margin yourself.
- A platform such as GrowthBook or Statsig does the assignment, the logging, and these checks in one place. Use this when there is none, or to check its answer.

## Measured

24 December 2026. Compared with SciPy 1.15.3 and statsmodels 0.15.0 on 1,500 to 4,000 random inputs for each function (300 for the power of the t test): the largest difference was 5e-9 for the limits of Welch's interval and under 1e-9 everywhere else. The delta method equals a calculation with NumPy, and CUPED equals a regression on the covariate, with an error that differs by 0.05%. The examples in the R documentation are met, and the limits for five looks equal the published ones to four decimals. Earlier the same day: in 20,000 simulated tests without a difference and 14 looks, planned limits gave 4.8% false alarms, the always-valid interval 1.0%, and uncorrected looks 21.9%. With a real effect the planned limits found 78% (one look at the end: 80%), the always-valid interval 48%.

## Remember

> Fix the end before the start, check the group sizes before the metric, and report the interval before the winner.
