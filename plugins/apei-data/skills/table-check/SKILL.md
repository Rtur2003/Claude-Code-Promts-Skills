---
name: table-check
description: Checks CSV, TSV, and JSONL files for damage that raises no error, such as swapped dates, decimal commas, lost zeros, mixed units, repeated keys, broken letters, and values that mean "missing". Use before loading or analyzing a file, after an Excel export, or when totals or joins look wrong.
argument-hint: "<file> [--key id] [--ref col=other.csv:id] [--baseline old.csv]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_table.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_table.py" *)
---

# Table check

`read_csv` succeeds on almost anything. It takes 1.234 for one and a bit when the sender meant twelve hundred, reads 03/04 as a day in March or in April, and drops the zero of a postal code. The first rows look fine, and those are what you see. This script reads all rows and reports what a type and a mean hide.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_table.py" orders.csv --key order_id
python3 "${CLAUDE_SKILL_DIR}/scripts/check_table.py" orders.csv --ref customer_id=customers.csv:id       # every value has to exist there
python3 "${CLAUDE_SKILL_DIR}/scripts/check_table.py" export.csv --baseline last_month.csv                # what changed since then
python3 "${CLAUDE_SKILL_DIR}/scripts/check_table.py" data/                                               # every table in a folder
```

Give `--key` when you know what makes a row unique, with commas for several columns. The script finds the delimiter and the encoding; `--delimiter` and `--encoding` overrule it.

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something was not checked. It prints column names, counts, and line numbers, never a cell.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `ragged-rows`, `swallowed-rows`, `broken-line`, `same-column-name` | HIGH | Values stand in the wrong column, or a reader drops them, for example behind a quotation mark that is closed far below |
| `lines-above-header`, `no-header`, `header-too-short`, `total-row` | MEDIUM | A title, a missing header, or a sum among the rows |
| `mixed-date-order`, `dates-swapped`, `impossible-date`, `excel-day-number` | HIGH | Day and month cannot be told apart, or were swapped already |
| `unclear-date-order`, `mixed-date-formats` | MEDIUM | Every reader guesses |
| `mixed-decimal-marks`, `mixed-units` | HIGH | 12,5 and 12.5, or kg and lb, in one column |
| `decimal-comma` | MEDIUM with cells such as 1.234, else LOW | A European or Turkish number format |
| `unclear-point`, `unclear-comma` | MEDIUM, LOW | Every number looks like 1.234 in a file with `;`, or like 1,234. It can be a thousand or one and a bit |
| `digits-lost`, `spreadsheet-error`, `lost-characters`, `broken-encoding` | HIGH | A program destroyed the values. The source has to be exported again |
| `zeros-lost`, `turned-into-date`, `codes-with-zeros`, `long-numbers` | MEDIUM or LOW | Codes treated as numbers, also when only a part of the rows lost its zeros |
| `number-as-missing`, `date-as-missing`, `missing-word`, `na-is-a-code` | MEDIUM | -999 in one row, 98 or 99 on a scale from 1 to 5, 1970-01-01, `-`; and `NA`, which is also Namibia. LOW for 8 and 9 on a short scale |
| `key-not-unique`, `key-empty`, `missing-reference` | HIGH | Joins multiply or lose rows |
| `same-rows`, `almost-unique`, `spelling-variants`, `invisible-characters`, `text-among-numbers` | MEDIUM | Groups and joins split without a message |
| `column-gone`, `type-changed`, `row-count`, `more-gaps`, `other-scale`, `other-shares` | HIGH or MEDIUM | With `--baseline` |
| `far-values`, `one-value`, `empty-column`, `outer-spaces` | LOW | Hints. An outlier is not an error |

## Act on it

1. **Never repair the file by hand or in place.** Keep the original, and write the cleaning as code with one line for each decision, so that it runs again next month.
2. **Lost is lost.** For `digits-lost`, `lost-characters`, `dates-swapped`, and `spreadsheet-error`, ask for a new export: as text, in UTF-8, with ISO dates. Do not reconstruct values.
3. For everything unclear, ask the person who sent the file one question with the line number: "Is line 214 the 3rd of April or the 4th of March?"
4. Do not delete repeated rows until somebody says whether two equal sales are one sale.
5. Say what you changed and how many rows it touched. Compare the sum before and after.

## Traps

- **`read_csv` in pandas reads `NA`, `None`, `null`, and `N/A` as gaps.** The country code `NA`, or the surname NULL in capitals, disappears. Use `keep_default_na=False` with your own list.
- **Excel changes a CSV when you open and save it.** It [keeps 15 digits](https://support.microsoft.com/en-US/Excel/set-automatic-data-conversions), removes leading zeros, turns 123E5 into a number and JAN1 into a date. Newer versions can switch this off for each user, so you cannot rely on it.
- `parse_dates=True` without a format guesses. When some dates have a day after 12 and others do not, one column can end up with two orders.
- Turkish has four letters i: `I`/`ı` and `İ`/`i`. `"İZMİR".lower()` in Python is not `"izmir"`, and `"ISPARTA".lower()` is not `"ısparta"`. Compare with a Turkish mapping, not with `lower()`.
- A comma export from a computer with Turkish, German, or French settings uses `;`, because the comma is taken.
- `cp1254` (Turkish) and `cp1252` differ in six Turkish letters, so the wrong one shows `ý` for `ı` and `þ` for `ş`, and no error.
- -999 in a yes/no question may mean "refused" and -998 "not asked". Do not merge codes before you have seen the codebook.

## When not to use it

For a database use dbt tests, Great Expectations, or Soda. For a data frame inside a program use pandera. For `.xlsx` export each sheet to CSV first. To compare training and test files use `split-check`.

## Limits

- A code for "no value" is found when it lies outside the other values. 99 in a column of ages, or 9 on a scale from 1 to 10, looks like an answer.
- It judges form, not truth: a wrong price in the right format passes.
- Different values are remembered up to 20,000 for each column, so spelling variants are not searched in columns with more. Repeated rows and keys are counted for the first 3 million rows.
- Speed is about 400,000 cells per second on one core (measured on an 18 MB file).
- Units are found when they stand in the cell. A column that changes from grams to kilograms halfway shows only as `far-values` or, with `--baseline`, as `other-scale`.

## Measured

24 December 2026, second round. 1,713 public tables, one half of a collection whose other half was used for tuning, gave 6 HIGH, 56 MEDIUM, and 159 LOW. 620 tables of a news site gave 22 HIGH, 292 MEDIUM, and 280 LOW. I compared 3 of the 28 HIGH with the data and read the messages of the other 25; none looked wrong (lost or broken letters, error texts of a spreadsheet, column names that stand twice, shortened ids, two decimal marks, and one table with notes above it). The new rules for survey codes found -1 for "refused" in 16 questions of one file, and 98 and 99 in a column with the number of children. Two rounds of tuning removed visit days such as -7 and -1, which are ordinary numbers. The first round had 4 wrong ones among 21 HIGH in 1,510 tables; those rules were changed. `swallowed-rows` and `unclear-point` came later; on 700 CSV files of public projects and installed software they reported nothing.

## Remember

> Look at the rows that the first screen does not show, and ask the sender before you guess.
