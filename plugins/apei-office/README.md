# apei-office

Checks for the files that offices run on: spreadsheets, bank and ledger exports, contracts, slide decks, and project plans. It is made for people who do not program. You ask in plain words, Claude runs the check on your computer and tells you which cell, row, or clause to look at.

```text
/plugin install apei-office --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | Use it for |
|---|---|
| [`workbook-check`](skills/workbook-check/SKILL.md) | Excel files: numbers typed over formulas, totals that miss a row or count twice, text that looks like a number, hidden sheets |
| [`reconcile-lists`](skills/reconcile-lists/SKILL.md) | Bank against ledger, orders against payouts, statement against books, matched to the cent. Also the arithmetic of an invoice |
| [`document-check`](skills/document-check/SKILL.md) | Contracts and policies before they are signed: dead references, blanks, leftover comments, impossible dates, words against figures |
| [`document-diff`](skills/document-diff/SKILL.md) | What changed between two versions of a contract, and what was changed without marking it |
| [`deck-check`](skills/deck-check/SKILL.md) | PowerPoint decks before they are shown: figures that contradict each other, wrong totals, leftovers, hidden slides, notes |
| [`schedule-check`](skills/schedule-check/SKILL.md) | Project plans: critical path, room for delay, impossible dates, overbooked people |

Things to ask: "The total in this budget looks wrong, can you find out why?", "Which payments in the bank export are missing in our books?", "We sign tomorrow, is anything left open in this contract?", "I present this deck in an hour, do the numbers agree?", "Can we make the 10 April date?".

## What a result looks like

From five small sample files, shortened. Claude reads this and explains it to you:

```text
HIGH   budget 2026.xlsx#Costs!F4  [typed-over-formula] A typed number sits where 5 neighbours in the same column calculate. ...
         4,800 typed; the neighbours use =SUM(B4:E4); the formula would give 5,100
HIGH   budget 2026.xlsx#Costs!E8  [range-stops-short] SUM leaves out E7, which holds numbers ... left out: 600

HIGH   bank.csv:5  [possible-duplicate] The same amount and text as row 4, which already has its counterpart. ...
  A minus B = 1,964.10 = 81.00 differences in matches + 2,298.10 only in A - 415.00 only in B

HIGH   services agreement.docx#clause 2.2  [dead-reference] There is no clause 7.2; the clauses go from 1 to 4. ...

HIGH   v2.md:4  [changed] Changed: number 30 days -> 14 days.
HIGH   v2.md:5  [changed] Changed: duty or right: shall -> may (it requires -> it allows).

Decided by: 1 Agree the scope (5) -> 2 Design (8) -> 4 Build (12) -> 6 Test (5)
Deadline 2026-04-10: 0 working days to spare.
```

HIGH means that something is wrong or changed and someone has to act. MEDIUM needs a decision, LOW is a hint. When a file or a part of it could not be read, the result says so, and that is never a pass.

## What it does not do

- It changes nothing in your files. Corrections are made when you ask for them, best on a copy.
- It gives no legal, tax, or investment advice. It finds a clause that points nowhere, not a clause that is bad for you.
- The scripts use no network and send nothing. What they print is read by Claude, like everything in your conversation. Check your company's rules before you use salaries, customer data, or confidential contracts.
- It reads `.xlsx`, `.xlsm`, `.docx`, `.pptx`, `.csv`, `.md`, and `.txt`. Save older formats as one of these first. Only the two contract checks can read a PDF, and only when the program `pdftotext` is installed; the Word file shows more.

Contracts are checked in English and Turkish; in German ones only dates, amounts, and duties are read. Amounts and dates are read in the usual European, Turkish, and American forms, and the script asks when a form is unclear.

To see a result without a file of your own, ask for the workbook check's demo, or run `python3 plugins/apei-office/skills/workbook-check/scripts/check_workbook.py --demo` in a copy of this repository.

Requires Python 3.10 or newer. License: [MIT](LICENSE).
