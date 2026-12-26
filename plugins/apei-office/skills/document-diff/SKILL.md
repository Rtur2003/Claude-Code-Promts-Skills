---
name: document-diff
description: Compares two versions of a contract, policy, or terms document and reports only changes with consequences, such as amounts, dates, shall that became may, added or removed clauses, and edits made without a tracked change. Use when someone asks what changed between two versions or got a redline back.
argument-hint: "<old.docx> <new.docx> [--all]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/diff_documents.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/diff_documents.py" *)
---

# Document diff

A normal comparison marks two hundred changes, and the one that matters is a "not" on page 14. Reading two versions side by side has the same problem, for people and for models. This script compares clause by clause and sorts: what changes an amount, a date, a duty, or a reference comes first, and pure wording is only counted.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/diff_documents.py" "Agreement v3.docx" "Agreement v4.docx"
python3 "${CLAUDE_SKILL_DIR}/scripts/diff_documents.py" "Agreement v3.docx" "Agreement v4.docx" --all   # wording too
python3 "${CLAUDE_SKILL_DIR}/scripts/diff_documents.py" terms-2025.md terms-2026.md
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. The older version comes first. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, which is not a pass.

It reads `.docx`, Markdown, and plain text, also mixed. English and Turkish are read in full. In German it reads dates, amounts, periods, duty words, and parties, but not references such as "§ 5 Abs. 2". In other languages only figures and dates are of use; say so. For `.doc`, `.odt`, or a Google document, ask for a copy saved as `.docx`.

### PDF files

Ask for the Word files first: a PDF has no tracked changes, no comments, and no paragraphs. If there are only PDFs:

- When `pdftotext` (Poppler) is installed, the script uses it and says so in the output. It then compares sentence by sentence and does not check moved clauses or references.
- Otherwise it stops with exit code 2. Read both PDFs yourself, save the text of each word for word as `.txt`, one clause per paragraph with its number, and run the script on the two text files. Do not shorten or correct anything while you copy, and tell the person that the text was copied by you.
- A scan has no text. Read it as a picture, and say that single letters and digits can be misread; check each amount against the page.

If you do not know which version is older, ask. The wrong order turns every "added" into "removed".

## What the findings mean

| Finding | Meaning |
|---|---|
| `changed` | An amount, number, date, period, duty, limiting word (not, only, except, unless), or the party that has the duty or the right changed. MEDIUM "wording in a sentence about liability ..." means: other words in a sentence where every word counts |
| `renamed` | A party or term has another name in the whole new version. Reported once, and treated as one name after that |
| `untracked-edit` | The new file tracks changes, but this edit was made without a trace |
| `clause-added`, `clause-removed` | HIGH when it concerns liability, payment, termination, renewal, courts, penalties, or holds an amount or date |
| `stale-reference` | The reference still has the old number, but that clause moved or is gone |
| `reference` | A reference now points to another clause |
| `rewritten` | Changed so much that both versions have to be read |
| `moved` | LOW: same text in another place |
| `wording` | LOW, only with `--all` |

In the lines below a finding, `[-old words-]` were taken out and `{+new words+}` were put in.

## How to talk about it

The person probably does not program. Run the script yourself, then:

1. Give the three to five changes that cost or bind the most, each with its clause number, before and after. "Clause 2: you now have 14 days to pay, it was 30."
2. Say which side each one helps. That follows from the text; whether to accept it is the person's decision.
3. Put changes that belong together into one point. A renewal clause plus a longer notice period is one story.
4. List the rest in a line or two, and say how many wording changes you left out. The script does not know what they mean, so never report "nothing else changed". Read them with `--all` when the contract matters.
5. Report `untracked-edit` as a fact, not as an accusation. People switch tracking off by accident. The right next step is to ask the other side.

Read the clause itself before you explain it. The script knows that "shall" became "may", but not what follows from it.

## Traps

- A redline shows only what was tracked. Compare the clean text of your last version with the new file, as this script does, and do not rely on the marked changes.
- The defined terms do quiet work. A new meaning of "Fees" or "Affiliate" changes every clause that uses it, and only one paragraph shows up here. When a definition changed, search where the term is used.
- A deleted clause renumbers all that follow. Word updates only references that were inserted as fields; typed ones stay behind.
- "Within 30 days of receipt" and "within 30 days of the invoice date" have the same number and another deadline. Read the wording changes near dates and payments with `--all`.
- Schedules and price lists are often separate files. An unchanged contract with a new schedule is a changed deal.

## When not to use it

- For the marked-up copy itself, use Word (Review, Compare). It keeps the layout and lets people accept or reject.
- For source code, use `git diff`.
- Whether a change is acceptable or valid is legal advice. Offer to prepare the list for a lawyer.

## Limits

- Tables are compared as text, paragraph by paragraph. A changed picture, layout, or font is not reported.
- A clause that was moved and rewritten at once can show up as one removed and one added clause.
- It compares words, not meaning. A change without any of the watched words (for example "delivery" to "dispatch") counts as wording. `--all` lists it.
- Parties are known by their definition (`the "Supplier"`, `"Yüklenici" olarak anılacaktır`), by common role names, or because they "shall" do something. A party named only by an unusual word can be missed.
- The script sends nothing anywhere, but what it prints becomes part of this conversation. For confidential contracts, ask whether that is allowed first.

## Measured

On 24 December 2026:

- 121 invented pairs of clauses in English, Turkish, and German, each in both directions, are part of the tests. The second half was written before it was run: 116 of 124 comparisons were right at once, against 71 for the version before. All are right now, which says little about clauses nobody thought of.
- Single changes were planted in 70 public Word contracts. Of 177 harmful ones (a number, "shall" to "may", a removed "not", "either party" to one party, another governing law) 169 were HIGH, 8 MEDIUM, none was silent. Of 154 harmless rewordings none was HIGH, 19 were MEDIUM.
- 117 pairs of versions from the public history of four policy collections: 38 HIGH findings about changed text. On reading, 6 of them were only a rewording, a heading, or a new brand name.

## Remember

> Do not ask how much changed. Ask which change someone will have to pay for.
