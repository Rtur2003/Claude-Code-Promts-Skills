---
name: agent-eval
description: Designs and scores evaluations for prompts, skills, and agents. Checks the case file, compares two variants case by case, and says when the data is too thin to decide. Use when asked "is the new prompt better?", when choosing a model, or when a judge model grades answers.
argument-hint: "[compare cases.jsonl old.jsonl new.jsonl | check | score | plan | judge]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/score_runs.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/score_runs.py" *)
---

# Agent eval

"It passed 8 of 10, the old one 6 of 10" is what chance does all the time: with ten cases, 8 passes fit any true rate from 49% to 94%. This skill helps to write cases that measure something, and its script says what the results prove. It reads result files and calls no model. Running the cases costs money and is a separate step that you agree on first.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/score_runs.py" compare cases.jsonl old.jsonl new.jsonl   # is the new one better?
python3 "${CLAUDE_SKILL_DIR}/scripts/score_runs.py" check cases.jsonl
python3 "${CLAUDE_SKILL_DIR}/scripts/score_runs.py" plan --base 0.70 --effect 0.10
python3 "${CLAUDE_SKILL_DIR}/scripts/score_runs.py" score results.jsonl --baseline old --cases cases.jsonl
python3 "${CLAUDE_SKILL_DIR}/scripts/score_runs.py" judge labels.jsonl --observed 0.86
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = scored and nothing is worse, 1 = a variant is worse, a limit is missed, or a case file has a HIGH finding, 2 = not enough data to tell, or a file could not be read. `compare` pairs the two files by case, names cases without a result, and gives the verdict. Every command also reads the `benchmark.json` of skill-creator and the JSON of `claude plugin eval`. Read [references/case-format.md](references/case-format.md) before you write the first case or a runner.

## Design

1. **Collect 20 to 50 cases from real failures** ([Anthropic's advice](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)): tickets, corrections, transcripts. Invented cases test your imagination.
2. **Test both directions.** For every "should do it" add a "should leave it alone". A skill that always fires passes a one-sided set.
3. **Take the cheapest grader that can tell**, in this order: code (exit code, file content, database row), then a model with a rubric, then a person. Grade the result, not the path to it.
4. **Give a model judge a way out** ("unknown"), one question per call, and labels from people to be measured against (`judge`).
5. **Keep a part aside.** Cases you looked at while improving the prompt no longer measure it.
6. **Ask `plan` how many cases you need.** To show a step from 70% to 80%, about 90 to 300 paired cases are needed, depending on how often the two variants disagree.

A pass rate of 0% usually means a broken case or grader, and 100% means that the set can only show regressions. Read a few transcripts in both situations before you change the prompt.

## Reading the score

| Output | Meaning |
|---|---|
| pass rate with interval | Wilson interval over cases. Runs of one case are not independent, so repeating them does not make it narrower |
| pass@3 | at least one of three runs works: fits a tool with a person who picks |
| pass^3 | all three work: fits something that runs alone |
| cost/pass | money divided by successes. A cheap model that needs three attempts is not cheap |
| p | exact sign test on the cases where the variants differ, with Holm's correction for several variants |
| VERDICT | better, worse, or not enough data, with the number of cases that would be enough |

"Not enough data" is a result. Do not add runs until the p value falls below 0.05: that finds a difference in noise. Decide the number first, then look once.

## Traps

- **Comparing two pass rates from different case sets**, or from two days on which the model alias pointed to different versions.
- **Changing two things at once**, for example the model and the prompt.
- **The grader looks for a phrase that stands in the input.** `check` finds that.
- **The judge prefers long answers, or its own.** Measure it on answers that people rejected, not only on good ones: 50 of each.
- **Leftovers between runs**: files, caches, or git history from the run before give the answer away.

## Limits and better tools

- It does not run anything. For skills and plugins, [`claude plugin eval`](https://code.claude.com/docs/en/plugin-evals) runs cases in Claude Code, and `score <file> --baseline without` adds the interval and the verdict that its report lacks. For `/code-review`, [`/eval-builder`](https://code.claude.com/docs/en/eval-builder) builds the set and has its own test. For prompts, tools such as promptfoo or Inspect run whole sets: export their results as JSONL.
- The sign test ignores by how much a case improved. The interval of the difference does take that into account.
- Statistics do not repair cases that measure the wrong thing.

## Measured

On 24 December 2026, the formulas were compared with SciPy 1.16.3: 4,896 Wilson intervals and 2,159 sign tests agree to 14 digits. Holm's correction agrees with statsmodels, and kappa with scikit-learn. The interval from several runs per case differs from SciPy's bootstrap by at most 1.1 points, which is the noise of drawing. The interval of the difference holds the true value in at least 94.6% of simulated comparisons, for a target of 95%, and the real power of `plan` is between 0.79 and 0.88 for a target of 0.80. These are made-up numbers and published formulas: the skill has not been measured on somebody's real evaluation.

## Remember

> Write the cases before the prompt, and the number of cases before the first run.
