# apei-data

Five checks for data work. They look for mistakes that raise no error: the code runs, a number comes out, and it is wrong. All five are Python scripts that read your files. They install nothing, open no connection, run none of your code, and never print a value that could be a secret or personal data.

```text
/plugin install apei-data --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | Use it for |
|---|---|
| [`notebook-check`](skills/notebook-check/SKILL.md) | Notebooks whose outputs do not belong to the code, whose definitions were deleted, or that show keys and personal data |
| [`split-check`](skills/split-check/SKILL.md) | The same rows, people, or days in training and test data, features that hold the answer, and code that fits before the split |
| [`experiment-check`](skills/experiment-check/SKILL.md) | Sample size and duration of an A/B test, and whether its result may be read yet |
| [`table-check`](skills/table-check/SKILL.md) | CSV, TSV, and JSONL files with swapped dates, decimal commas, lost zeros, mixed units, and repeated keys |
| [`pipeline-check`](skills/pipeline-check/SKILL.md) | Airflow, Dagster, Prefect, and dbt: rows that double on a rerun, joins that lose or multiply rows, dates that move |

Claude loads the skill that fits when you ask, for example, "why is my model 99% accurate?" or "can we ship variant B?".

## What a result looks like

From small sample files, shortened:

```text
HIGH   churn.ipynb:42  [lost-definition] Cell 4 (In [7]): `clean` is set nowhere in this notebook, but the cell ran, so it came
       from a cell that is gone or from a startup file on that computer. ...

HIGH   test.csv:602  [same-rows] 45 of 645 test rows (7.0%) also stand in the training data, ignoring case, spaces, and row ids. ...
MEDIUM train.csv  [filled-for-one-label] `cancel_reason` is filled almost only when `churned` has one certain value (100.0% of the
       filled rows). Whether it is empty gives the answer away. ...

HIGH   orders.csv:3  [dates-swapped] `ordered_on`: all 266 ISO dates have a day up to 12, and all 134 other dates a day after 12. ...

HIGH   models/marts/fct_revenue.sql:3  [sum-counts-twice] `SUM(o.amount)` is taken after the join with `stg_items`, which has
       several rows for one `stg_orders` (its tests say so). ...
```

And one from `experiment-check`:

```text
HIGH   [too-early] 12,000 of 20,000 planned units are in (60%). ...
metric, variant: 4.00% -> 4.52%, difference +0.52 points (+0.01 to +1.02), +12.9% relative (+0.2% to +27.2%); p = 0.0460. ...
VERDICT  do not read yet: the planned sample is not reached
```

Exit code 0 means nothing blocking was found, 1 means a HIGH finding or a result that may not be read, and 2 means that something could not be checked, which is never a pass. For CI, `--format github` writes annotations and `--format sarif` a report. `notebook-check`, `split-check`, and `pipeline-check` take `--base main` to report only what a branch changed.

## What it does not do

It does not see your warehouse, your model, or your business. It cannot know when a column is filled in real life, how many people may be in two groups on purpose, or which metric matters. Each skill names the questions that stay with you, the limits of its rules, the numbers measured on public projects, and the larger tools that do more.

Requires Python 3.10 or newer, and git for `--base`. License: [MIT](LICENSE).
