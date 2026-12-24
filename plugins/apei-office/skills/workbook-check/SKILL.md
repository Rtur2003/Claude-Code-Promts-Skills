---
name: workbook-check
description: Finds mistakes in Excel files that the numbers do not show, such as typed values over formulas, totals that miss a row or count twice, numbers stored as text, errors, and hidden sheets. Use when someone asks to check a spreadsheet, budget, or financial model, or says a total looks wrong.
argument-hint: "[file.xlsx ...] [--sheet NAME]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_workbook.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_workbook.py" *)
---

# Workbook check

A wrong spreadsheet looks exactly like a right one. A number typed over a formula shows no error, it just stops following its inputs. This script compares every formula with its neighbours and shows which cells do not fit. It only reads the file: macros are not run, links are not opened.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_workbook.py" "Budget 2026.xlsx"                 # one workbook
python3 "${CLAUDE_SKILL_DIR}/scripts/check_workbook.py" "Budget 2026.xlsx" --sheet Costs   # one sheet
python3 "${CLAUDE_SKILL_DIR}/scripts/check_workbook.py" reports/                           # a folder
python3 "${CLAUDE_SKILL_DIR}/scripts/check_workbook.py" "Budget 2026.xlsx" --all           # do not shorten lists
python3 "${CLAUDE_SKILL_DIR}/scripts/check_workbook.py" --demo                             # a made-up budget with five typical mistakes
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = nothing that must be fixed, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, which is not a pass.

It reads `.xlsx` and `.xlsm`. For `.xls`, `.xlsb`, `.ods`, Numbers, or Google Sheets, ask for a copy saved or downloaded as `.xlsx`.

## How to talk about it

The person probably does not program. Run the script yourself, then say what you found in their words:

1. Start with the answer: which figure is wrong, on which sheet, in which cell, and by how much. "Travel in Q3 is stored as text, so the total is 900 too low."
2. Name the cell the way Excel does (sheet `Costs`, cell `E8`), so that they can click on it.
3. Follow the wrong cell to the result people read. An error in a cell that feeds the grand total matters more than ten in a corner.
4. Ask before you call an odd cell a mistake. Someone may have typed it on purpose.

## What the findings mean

| Finding | Meaning |
|---|---|
| `typed-over-formula` | A typed number sits where the neighbours calculate. MEDIUM when the result is still the same today, or when the cell is the first or last of its block or stands between only two or three formulas |
| `broken-pattern` | One formula differs from all its neighbours: another cell, sign, function, or length. LOW when both give the same result today |
| `range-stops-short` | A total leaves out numbers that lie right next to its range, or ends earlier than the other totals over the same line |
| `counted-twice` | A total adds a subtotal and the lines behind it, or one cell twice, as in `=SUM(B1:B2)+B2`. Along a row too: a year total over months and quarters, also in the total row, where the quarter adds up its own column |
| `sliding-range` | `VLOOKUP(A2,F2:G20,...)` copied down without `$`: the table moves away. HIGH when a value was missed because of it |
| `number-as-text` | Looks like a number, but totals skip it. HIGH when a total covers it, also one on another sheet |
| `error-value`, `dead-reference`, `dead-name` | `#REF!`, `#VALUE!`, and names that point to deleted cells |
| `old-result` | The stored result is not what the formula gives with today's inputs |
| `circular` | A formula depends on its own result |
| `mixed-units`, `value-under-merge` | A percentage or currency that does not fit its block; a number hidden under a merged cell |
| `hidden-sheet`, `hidden-cells-in-total`, `external-link`, `manual-calculation`, `never-calculated` | Things the reader of the file cannot see. A hidden sheet that nothing uses is LOW, but read it before the file goes out: salaries and price lists leave the house that way |
| `typed-rate`, `volatile`, `merged-data` | LOW: a rate typed into many formulas, results that change by themselves, merged cells in data |

## What to do with them

- Say what the figure becomes after the fix. The finding shows it as "the formula would give".
- Do not restore a formula over a typed number without asking. Actuals over forecasts, agreed prices, and manual corrections look the same. The better end state is a separate, labelled cell for the adjustment.
- To accept a cell for good, put a comment on it: `apei-allow: price agreed by phone on 3 March`. The next run then stays quiet and lists the reason.
- Change a copy, not the original, and keep the old total next to the new one so that the person can explain the difference.
- After any change, open and save the file in Excel once. A file written by a script often holds no results until a spreadsheet program calculates it.

## Traps

- Excel's own green triangles show [some of this](https://support.microsoft.com/en-us/excel/detect-formula-errors-in-excel), but anyone can switch them off or press "Ignore error", and they do not travel in a printout.
- `SUM` ignores text without a word. `A1+A2` converts the same text to a number, so two totals of the same cells can differ.
- `SUBTOTAL` [skips other SUBTOTALs](https://support.microsoft.com/en-us/excel/subtotal-function) in its range, `SUM` does not. Function numbers 1 to 11 count rows hidden by hand, 101 to 111 do not, and neither counts filtered rows.
- Excel keeps [15 significant digits](https://learn.microsoft.com/en-us/troubleshoot/microsoft-365-apps/excel/floating-point-arithmetic-inaccurate-result). A check cell `=A1=B1` can say FALSE for equal amounts. Compare with `ROUND(...; 2)`.
- Rounding for display changes nothing: a column of rounded figures may not add up to its rounded total, and that is no mistake.
- Hiding a sheet protects nothing. "Very hidden" sheets do not even appear in the Unhide menu, yet anyone with the file can read them.

## When not to use it

- To build or restyle a workbook, use a spreadsheet skill or Excel itself. Run this check on the result.
- Whether an assumption is sensible (8% growth, a discount rate) is a question for a person. A workbook can be clean here and still be wrong.
- For data with one row per record and no formulas, look for duplicates and gaps instead.

## Limits

- It finds what breaks a pattern. A mistake copied through the whole row looks like a pattern and stays unseen, and so does one in a formula that stands alone.
- A file that a program wrote (openpyxl, XlsxWriter) holds no results. Simple formulas are then calculated for the check. Where that is not possible, the sheet is listed under NOT CHECKED, and the exit code is 2.
- `old-result` uses a small calculator (the four operations, comparisons, SUM, AVERAGE, MIN, MAX, COUNT, PRODUCT, ABS, ROUND, IF). Formulas with other functions are not recalculated.
- Macros, Power Query, pivot caches, charts, and conditional formats are not read. Workbooks with more than 3 million cells or a sheet over 300 MB are reported as not checked.
- The script sends nothing anywhere, but what it prints becomes part of this conversation. For salaries or customer data, ask whether that is allowed first.

## Measured

On 24 December 2026.

- **How much it finds.** One mistake at a random formula in each of 710 copies of 238 real workbooks (public repositories and the [SpreadsheetBench](https://github.com/RUCKBReasoning/SpreadsheetBench) forum files), recalculated with LibreOffice: 474 found at the cell, 67%, and 57% before this version. Best were text numbers (20 of 21) and a cell added twice (22 of 26), weakest a changed function (28 of 56) and a formula replaced by its own value (54 of 99). Beside a cell with the same formula it found 80% of the changed formulas (445 of 557), without one almost none (9 of 132). These mistakes were not used to tune the rules.
- **How often it is wrong.** 410 workbooks from 410 repositories: 54 HIGH findings, 2 judged false on reading. 150 of these workbooks had not been looked at before. Their first run gave 24 HIGH findings, 10 of them false for one reason: stock data types, which Excel stores as `#VALUE!`. They are read correctly now. 279 of the 410 had no HIGH or MEDIUM finding.
- Quarter subtotals in a year total are seen in more layouts since the last change. On 338 other workbooks from 217 repositories that rule added no finding, so it raised no false alarm there, and it found nothing either.
- MEDIUM findings need your eye. A typed first or last value is often a real figure.

## Remember

> A spreadsheet never says that it is wrong. Ask each cell whether it does what its neighbours do.
