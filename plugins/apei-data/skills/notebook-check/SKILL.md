---
name: notebook-check
description: Checks Jupyter notebooks for results that a fresh run would not give, names whose cell was deleted, errors, keys and personal data in outputs, and paths of one computer. Use before sharing or committing a .ipynb, when a notebook works only on one machine, or when results changed after a restart.
argument-hint: "[path] [--base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_notebooks.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_notebooks.py" *)
---

# Notebook check

A notebook shows code and results side by side, and nothing says that they belong together. The proof is in the JSON around the code: the run numbers, the saved outputs, the metadata. This script reads both. It can show that a cell used a variable which exists nowhere in the file, or that a number was made from a value that a later cell had left.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_notebooks.py"                      # every notebook in the project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_notebooks.py" analysis.ipynb       # one notebook
python3 "${CLAUDE_SKILL_DIR}/scripts/check_notebooks.py" --base main          # only cells that this branch changed; the mode for CI
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something was not checked.

It reads `.ipynb` (formats 3 and 4), Databricks source files, and Jupytext `.py` files with `# %%` marks. Magics, shell lines, and `%%sql` or `%%bash` cells are understood. For notebooks in R, Julia, or Scala it checks order, outputs, and metadata, not the code.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `lost-definition` | HIGH | The cell ran, and a name in it is set nowhere: its cell was deleted, or a startup file set it |
| `used-before-defined` | HIGH when the cell ran, else MEDIUM | Run all stops here, because the name is set further down |
| `output-from-other-order` | HIGH; MEDIUM when the later cell only changed the object in place | The run numbers prove that the cell used a value from a cell further down. From top to bottom the result is another one |
| `secret-in-output`, `secret-in-code` | HIGH | A live-looking key, also in Markdown, comments, and `%%bash` cells. The value is not printed |
| `not-json`, `conflict-in-notebook` | HIGH | Jupyter cannot open the file |
| `older-than-its-input` | MEDIUM | The input was set again after this output was made, directly or through a cell in between |
| `out-of-order`, `never-ran` | MEDIUM | The run numbers go down, or a cell was skipped or changed |
| `error-in-output`, `does-not-parse`, `python-2`, `undefined-name` | MEDIUM | Run all stops here |
| `environment-in-output` | MEDIUM | All environment variables stand in an output, passwords included |
| `personal-data-in-output` | MEDIUM, LOW for one or two addresses | Counts of e-mail addresses, phone numbers, IBANs, card numbers |
| `path-of-one-machine`, `kernel-mismatch`, `broken-widget-state` | MEDIUM | Works for the author only, or GitHub cannot show it |
| `no-seed`, `install-without-version`, `large-output`, `home-path-in-output`, `private-kernel`, `not-a-fresh-run` | LOW | Hints |

"Cell 7" counts all cells from the top, Markdown included. `In [7]` is the run number that Jupyter shows.

## Act on it

1. **A key comes first.** Replace it at the provider, then clear the output, then look at the git history. Clearing alone does not help once it was pushed.
2. **Do not press "run all" to make findings go away before you know what they cost.** With `lost-definition` or `output-from-other-order`, the old numbers may be in a report already. Write down the old results, run in a fresh kernel, and compare. Tell the user what changed.
3. Bring back a lost definition from `git log -p`, or ask the author. Do not invent the missing step: a guess that runs hides the problem.
4. The proof of a repair is a run in a new process: `jupyter nbconvert --to notebook --execute --stdout analysis.ipynb > fresh.ipynb` (or `papermill`). It runs the code with its costs and side effects, so ask first when the notebook writes data or trains for hours.
5. An error that is the point of the lesson gets the cell tag `raises-exception`. Another accepted finding keeps its reason in the cell: `# apei-allow: reason`.

## Traps

- **Clear outputs, or keep them, but decide.** Outputs in git are a second copy of the data that no deletion request reaches. `nbstripout` removes them on commit. A report that people read on GitHub needs them; then run all before each commit.
- Run numbers restart with the kernel. Two cells with the same number come from two sessions.
- `!pip install` can install into another Python than the one of the kernel. `%pip` uses the right one.
- Notebooks from Colab often have `metadata.widgets` without `state`, and GitHub then answers ["the 'state' key is missing from 'metadata.widgets'"](https://github.com/googlecolab/colabtools/issues/5288). Delete that part of the metadata.
- `np.random.seed` in one cell does not make a notebook repeatable when cells run twice. scikit-learn advises [one generator that is passed on](https://scikit-learn.org/stable/common_pitfalls.html).
- A cell with `df["x"] = df["x"] * 2` that ran twice changed the data twice, and only a gap in the run numbers hints at it (`not-a-fresh-run`).

## When not to use it

For a merge conflict use nbdime. For style use `ruff`, which reads notebooks. To test that outputs stay the same use `nbval`. For leaks between training and test data use `split-check`.

## Limits

- It proves order from the last run number of each cell. A cell that ran three times shows only the third.
- After `from x import *`, `%run`, or `exec` it cannot say which names exist, so it stays silent about names from there on.
- Personal data is found by form (addresses, numbers with a check digit). Names of people are not.

## Measured

24 December 2026, second round. 13 public projects not used while changing the rules (920 notebooks) gave 6 HIGH, 344 MEDIUM, and 384 LOW. One was wrong because `%memit total = ...` sets a name; that is repaired. I read one of the other 5 in full and searched for the names in the other 4: nothing sets them. In the first round, 250 notebooks gave 71 HIGH, all in one project. I searched for each of the 86 names reported as lost there and in three other projects: none is set anywhere. Many are `pd` or `np`, which a startup file of the author can explain; the notebook still fails for everyone else.

## Remember

> The output is evidence only if a new kernel gives it again.
