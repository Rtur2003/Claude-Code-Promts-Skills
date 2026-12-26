---
name: split-check
description: Finds leaks between training and test data, in the files (same rows, near copies, shared people, future dates, features that hold the answer) and in the code (fitting before the split or on the test set). Use when a score looks too good, before training on a split, or when a model fails in production after good tests.
argument-hint: "train.csv test.csv --target y [--group id] [--time date] | [path to code]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_split.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_split.py" *)
---

# Split check

A leak makes a model look better, so nobody goes looking for it. To find one you have to compare every row of two files and follow each variable through the code, which reading does not do. This script does both, and it streams the files, so size is not a problem.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_split.py" train.csv valid.csv test.csv --target churned --group customer_id --time signed_up
python3 "${CLAUDE_SKILL_DIR}/scripts/check_split.py" data.csv --split-column split --target label     # one file with a split column
python3 "${CLAUDE_SKILL_DIR}/scripts/check_split.py" train.py analysis.ipynb                          # code only
python3 "${CLAUDE_SKILL_DIR}/scripts/check_split.py" data/images                                      # train/ and test/ folders: the same picture or recording in both
python3 "${CLAUDE_SKILL_DIR}/scripts/check_split.py"                                                  # project: code, and train/test files found by name
```

Tables may be CSV, TSV, or JSONL, also with `.gz`. Name `--target` always. Without it, and without a column called `target`, `label`, `y`, `class`, or `outcome`, nine rules cannot run. The report names them under its first line and ends with exit code 2: the checks on rows, groups, and dates are complete, but the leaks that lift a score most sit in the target. If the tables have none, say `--no-target`. Missing `--group` and `--time` are named there too, without exit code 2, because columns that look like them are tried anyway. `--ignore a,b` leaves columns out, `--no-near` skips the search for near copies, `--base main` reports only code that this branch changed. In the project mode, tables that git ignores are named but not read; name the file or its folder.

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something was not checked.

## In the data

| Rule | Severity | Meaning |
|---|---|---|
| `same-rows`, `same-ids` | HIGH from 1% of the test rows, else MEDIUM | Test rows that the model has seen. LOW when rows hold so few values that they repeat by chance |
| `same-files` | HIGH from 1% of the test files, else MEDIUM | Images, sound, video, or arrays in the folders of two splits that are equal byte for byte |
| `shared-group` | HIGH | With `--group`: one customer, patient, or speaker in both files |
| `future-in-training` | HIGH | With `--time`: training rows are later than the first test row |
| `target-copy`, `label-written-differently` | HIGH | A feature is the target under another name; or the test labels are spelled differently, so every prediction counts as wrong |
| `almost-the-target`, `filled-for-one-label`, `id-tells-the-target` | MEDIUM | One column nearly gives the answer: by its value, by being filled at all, or because the rows were sorted by outcome |
| `near-duplicates` | MEDIUM from 1%, else LOW | Texts that share at least 80% of their word runs |
| `same-row-other-label`, `label-drift`, `label-missing-in-test`, `different-columns`, `maybe-shared-group` | MEDIUM or LOW | Needs a decision |

## In the code

| Rule | Severity | Meaning |
|---|---|---|
| `fit-before-split`, `fit-before-cross-validation` | HIGH for feature selection and target encoding, MEDIUM for scaling, imputing, PCA, vectorizers | It has seen the test rows |
| `resampling-before-split`, `target-encoding-before-split` | HIGH | Copies of test rows, or their answers, are in the training data |
| `fit-on-test` | HIGH | `fit` or `fit_transform` on the test set |
| `tuned-on-test` | HIGH for early stopping on the test set (scikit-learn style, XGBoost, LightGBM, CatBoost, Keras); MEDIUM for a loop over settings, a PyTorch loop that saves the model with the best test score, and `load_best_model_at_end` in Transformers | The reported score is the best of many tries |
| `split-changes-each-epoch` | HIGH | TensorFlow: `take` and `skip` after `shuffle`. Every pass over the data cuts at another place |
| `test-is-training-data` | HIGH | The test set is loaded with `train=True` |
| `target-in-features` | HIGH; MEDIUM after `select_dtypes` | The target was not dropped before `fit` |
| `random-split-of-time-series` | MEDIUM | Lag or rolling features or sliding windows, and a random split |
| `augmentation-before-split` | MEDIUM | Changed copies of one picture or text in both parts |
| `split-without-seed` | LOW | Every run tests on other rows |

## Act on it

1. **Fix the split first, then the code, then train again.** Old scores are void. Say so, and name where they were used: a slide, a model card, a decision.
2. Expect a lower score after the repair. It is the real one. Do not tune until the old number is back.
3. `filled-for-one-label` and `almost-the-target` are questions about time: when is this value written down in real life? Ask the person who knows the source. If it comes after the outcome, drop the column.
4. Shared groups are right when the model always meets known customers (recommendations), and wrong when it has to work for new ones (medicine, speakers, new shops). Ask which it is.
5. Put every step that learns something into a `Pipeline` and give that to the split and the search. Then the order cannot be wrong.

## Traps

- **How much it matters differs a lot.** Selecting features before the split gives [0.76 accuracy on pure noise](https://scikit-learn.org/stable/common_pitfalls.html) in the scikit-learn documentation, where 0.5 is right. A scaler on a large table changes almost nothing. Report the first as an error and the second as a habit to change.
- `SMOTE` and `RandomOverSampler` need the `Pipeline` of imbalanced-learn. The one of scikit-learn has no step that changes the number of rows.
- **`shuffle` in `tf.data` gives a new order on each pass**, so a split with `take` and `skip` after it mixes training and test rows. The [documentation of `shuffle`](https://github.com/tensorflow/tensorflow/blob/master/tensorflow/python/data/ops/dataset_ops.py) warns of exactly that; many tutorials do it. Pass `reshuffle_each_iteration=False`. An `IterableDataset` of Hugging Face keeps its order.
- `cross_val_score(model, X_scaled, y)` leaks even when the final test set is clean.
- One scan, one recording, or one document cut into pieces is a group, also when no column says so. Look at file names.
- A validation set that chose the model, the features, or the stopping point is used up. The final number needs rows that chose nothing.
- The well-known "adult" income data set has a dot after each label in its test file. `label-written-differently` was written for it, and two public repositories still ship that file.
- A model fitted on all rows at the very end is right. The rule is about scores, not about the last fit.

## When not to use it

For drift of a model in production use a monitoring tool such as Evidently. Images and sound are only compared byte for byte; for resized or cut copies use a perceptual hash. For dirty tables use `table-check` first: a leak check on broken rows says little.

## Limits

- The code check follows variables inside one file and one function. A leak across functions or modules is not seen. Names such as `X_test` or `test_df` are how it knows a test set.
- scikit-learn, imbalanced-learn, XGBoost, LightGBM, Keras, and common pandas steps are known. Of PyTorch, Transformers, and Spark only the patterns in the table are, together with scaling by hand (`(x - mean) / std`), scalers, and, for Spark, averages of the label by group before `randomSplit`. A `Dataset` class with its own `__getitem__` is not followed.
- Rows are equal after ignoring case, spaces, Unicode forms, and `1.0` against `1`. A changed decimal is another row. Above 1.5 million rows, counts are estimated from a sample that keeps the same rows in every file.
- Near copies are searched in text only, against at most 100,000 test texts.

## Measured

24 December 2026, second round. Code: 14 public projects not looked at before (734 scripts and notebooks) gave 38 HIGH and 225 MEDIUM, most of them in one collection of student work. I read the code behind 26 of the 38; the others are translated copies of the same notebooks. All 26 are right. On the projects used for tuning, 9 HIGH had been wrong, all for early stopping: the callback did not stop anything, or it watched the training loss. That was repaired before this run. The folder comparison was tried on one public set only (12,000 pictures, no copy). Data, first round: 285 public tables with at least 300 rows, split at random and with the last column as the target, gave 18 HIGH: 10 for equal rows, 8 for columns that repeat the target. Checked against each source table: the rows do repeat there, and the columns do give the target value for value. The label here was only the last column, so the second kind says nothing about real projects.

## Remember

> A score is worth as much as the test rows are new to everything that learned.
