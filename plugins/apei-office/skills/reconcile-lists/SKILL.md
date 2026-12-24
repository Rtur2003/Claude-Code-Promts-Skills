---
name: reconcile-lists
description: Matches two lists of amounts (bank and ledger, orders and payouts, supplier statement and books), shows what is missing, different, or paid twice, and proves the result to the cent. Also checks an invoice's arithmetic. Use when someone wants to reconcile, match payments, or asks why two totals differ.
argument-hint: "<list A> <list B> [--out result.csv] | --invoice FILE"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" *)
---

# Reconcile lists

Never match rows by reading them. Over a long list a model can skip a line, use another one twice, or add up wrongly, and the summary still sounds right. This script does it with exact decimals and ends with a proof: every row and every cent of both lists is either matched or named as open.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" bank.csv ledger.xlsx --out matched.csv
python3 "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" bank.csv ledger.xlsx --key-b "Invoice no" --amount-b Total
python3 "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" bank.csv ledger.csv --days 5 --tolerance 0.02
python3 "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" bank.csv journal.csv --where-b "Account=1020"    # one account of a journal
python3 "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" bank.csv ledger.csv --type-a "D/C"               # this column says debit or credit
python3 "${CLAUDE_SKILL_DIR}/scripts/reconcile.py" --invoice invoice.csv --tax-total 44.48 --gross-total 266.90
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = everything matches, 1 = open items or a wrong total, 2 = something could not be read or decided. With 2, ask the person or set the option that the message names, and run it again. Do not report a result from that run.

It reads CSV, TSV, and `.xlsx`. For a PDF statement, ask for the CSV or Excel export of the bank first. Numbers copied out of a PDF need a check of their own: opening balance plus all rows must give the closing balance.

## Before you trust the result

Read the lines that start with `A =` and `B =`. They name the columns that were used. Then look at the notes: a debit/credit column that set the signs, opposite signs that were turned around, a missing reference column, total lines that were left out, dates that could not be read. If a column is wrong, name the right one with `--amount-a`, `--key-b`, and so on.

## How rows are matched

1. The same reference. `INV-0104`, `inv 0104`, and `INV/0104` count as the same.
2. References of one list named inside the text of the other, as in a bank line. One payment that names five invoices is matched with all five when the sum is right.
3. The same amount within `--days` days (3 unless you say otherwise). Where a list has a booking date and a value date, either may fit. When most rows match by reference, two different references are not paired this way; the hint names the other row.
4. The same amount less the fee, when one list has a fee column.
5. One amount against a sum of up to four rows, only when a single combination fits.

What stays unclear is left open. Never match it by hand to make the difference disappear.

## What the findings mean

| Finding | What to do |
|---|---|
| `open-item` | On one side only. Usually timing (still in transit), a bank charge, or a missing entry. A hint names swapped digits, a lost decimal mark, a near date, a likely fee, or the same reference in another currency with the rate it implies |
| `amount-differs` | Same reference, other amount. A partial payment, a fee, a discount, or a typing error. A note says when many pairs differ by the same amount or percentage |
| `fee-taken-off` | LOW: these pairs differ by exactly the fee that one list states. Book the fees as a cost |
| `possible-duplicate` | The same entry twice. Check before anyone pays or posts |
| `group-match` | Several rows add up to one amount. Likely, not proven: have it confirmed |
| `reference-differs` | Matched by amount and date although the references differ. Read these pairs |
| `total-line` | The file's own total does not equal its rows. Something is missing from the export |

For the person, sort the open items by reason and not by row: "Three payments arrived after the end of the month, one bank charge of 12.40 is not booked, and INV-1043 was paid twice." Give the difference first, then how it is made up. The last line of the proof has all the parts. Offer the `--out` file: it holds every row with its match, in the separator and decimal mark of list A, so that the same Excel opens it. The script replaces only files that it wrote itself; ask before you add `--force`.

## Invoices

`--invoice` checks quantity times price, tax per line or per rate, and the totals. A row below the subtotal without quantity and price (shipping, a deposit, a tax held back) counts as an addition or a deduction, and the output names it: check that it belongs there. When the tax fits, it names the rounding that was used. That matters, because [one VAT amount per rate on the summed net](https://docs.peppol.eu/tdd/sk/tdd-sk/trn-tdd/businessrule/BR-CO-17/) and tax rounded on every line can differ by cents. European e-invoices demand the first. When both sides round differently, neither is a mistake; agree on one rule.

Who must send or receive e-invoices from when (Germany, France, Poland, Belgium, Turkey, EU): [references/e-invoicing.md](references/e-invoicing.md). Read it when somebody asks whether a PDF is still enough.

The script checks arithmetic. Whether the tax rate is right, or the bank account on the invoice belongs to the supplier, it cannot know. Tell the person to confirm a changed bank account by phone, with a number they already had.

## Traps

- `1.234` is one thousand in Istanbul and one point two in London. The script decides from the whole column, and stops when the column does not show it. Ask then, and pass `--decimal-a ,` or `--decimal-a .`.
- `03/04/2026` is a day in March or in April. The same rule applies: `--date-order dmy` or `mdy`.
- A bank shows money that comes in as credit, your books show the same money as debit. The script turns the signs around when they clearly are opposite, and says so. `--sign` forces it. Single rows are printed as the file has them, with the column behind the amount: `780.00 (Alacak)`. Only sums carry a sign, and a note says which column is minus. Tell the person "money received", not "minus".
- Many bank exports print every amount without a sign and say debit or credit in a column of its own (`D/C`, `B/A`, `S/H`). The script reads such a column. When all differences are exactly twice the amount, one was missed: name it with `--type-a`.
- Payout providers send one sum for many orders, less their fee. Use their settlement report as the second list. The bank line alone cannot show which orders it covers.
- Opening a CSV in Excel and saving it can drop leading zeros and turn long ids into `1.23E+15`. Use the original export.
- A tolerance hides small errors in every row. Set it only for a reason you can name, such as currency conversion.
- Equal totals prove nothing on their own. Two mistakes can cancel out.

## Limits

- It does not convert currencies. Amounts match only within the same currency; the same reference in two currencies stays open, with the implied rate as a hint.
- A fee is only certain where a list states it. A difference of up to 5% between two lone rows is a hint, never a match.
- A sum of more than four rows (`--group-size`) that no text names, or one of several possible combinations, stays open.
- Fuzzy names ("Kaya Ltd" against "KAYA LIMITED STI") are not used for matching.
- The script sends nothing anywhere, but what it prints becomes part of this conversation. Statements hold personal data: ask whether that is allowed first.
- It supports the person who signs the reconciliation. It does not replace the approval.

## Measured

On 24 December 2026, on public lists that came with their answers:

- 10,500 payments against 10,452 bank settlements, less a fee per payment. All 180 wrong amounts were reported, and nothing else as a wrong amount. 140 double settlements were planted, 141 reported. Of 220 payments without a settlement, 212 stayed open; the other 8 were paired with a settlement of the same amount and day whose reference had been damaged. That set was also used to improve the fee and reference rules, so expect a little less on yours.
- Seven bank statements with 156 rows: no pair contradicted the answer key. Seven rows that belong to a settlement stayed open.
- 120 random pairs of lists with planted gaps and split payments: no wrong match, no lost row or cent. The totals of 10 official Peppol example invoices were all reproduced. Two lists of about 48,000 rows took 10 seconds.

## Remember

> A reconciliation is finished when every row is matched or explained, not when the difference is small.
