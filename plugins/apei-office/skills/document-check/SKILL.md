---
name: document-check
description: Checks a contract, policy, or terms document (.docx, .md, .txt, .pdf, in English, Turkish, or German) for dead clause references, undefined terms, blanks, leftover comments and tracked changes, impossible dates, and amounts where words and figures differ. Use before a document is signed or sent, or to list who must do what.
argument-hint: "[file.docx ...] [--final] [--obligations]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_document.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_document.py" *)
---

# Document check

Contracts are made from older contracts. Clauses get deleted, numbers move, and "see section 7.2" stays behind. This script checks how a document holds together: references, definitions, leftovers, dates, and amounts. It says nothing about what the clauses should say, and neither should you present it as a legal review.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_document.py" "Services agreement.docx"
python3 "${CLAUDE_SKILL_DIR}/scripts/check_document.py" "Services agreement.docx" --final         # it goes out for signature
python3 "${CLAUDE_SKILL_DIR}/scripts/check_document.py" "Services agreement.docx" --obligations   # who must, may, must not
python3 "${CLAUDE_SKILL_DIR}/scripts/check_document.py" contracts/                                # a folder
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = nothing that must be fixed, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, which is not a pass.

It reads `.docx`, Markdown, and plain text. For `.doc`, `.odt`, or a Google document, ask for a copy saved as `.docx`.

For a PDF, ask for the Word file behind it: comments, tracked changes, and highlights are only there. If there is none, the script reads the PDF through `pdftotext` when that program is installed, and says so in the output. Without it, the script stops with exit code 2. Then read the PDF yourself, save its text word for word as `.txt` with the clause numbers, and run the script on that file. Correct nothing while you copy, since the mistakes are what you are looking for. A scan has no text; read it as a picture and compare each amount with the page.

## Which mode

- A template or a draft in progress has blanks and comments on purpose. Use the plain call; leftovers are MEDIUM there.
- Before signature or before it leaves the house, use `--final`. Every blank, comment, highlight, and tracked change is then HIGH.

Ask which of the two it is if the person did not say.

## What the findings mean

| Finding | Meaning |
|---|---|
| `dead-reference` | Points to a clause that does not exist, or Word's "reference not found" text |
| `missing-attachment` | Schedule or exhibit named in the text and not in the file |
| `words-against-figures` | "ten thousand (1,000)" |
| `impossible-date`, `weekday-mismatch` | 31 June, or a Monday that was a Tuesday |
| `leftover` | Blanks, `[brackets]`, TBD, placeholder text |
| `comment`, `tracked-change`, `highlight` | Traces of the discussion that travel with the file |
| `undefined-term`, `unused-term`, `defined-twice` | Capitalized terms without a definition, or with two |
| `party-name` | The same company as "Ltd" and "GmbH", or spelled two ways |
| `numbering` | A gap, or a number used twice |

## How to talk about it

The person probably does not program. Run the script yourself and answer like a careful colleague:

1. Say first whether the document can go out as it is.
2. Go through the findings by clause number, quote the few words that matter, and propose the correction where it is plain: "Clause 2.2 refers to 7.2, but the agreement ends at 4. Payment is in clause 2. Is late payment meant to be 2.3?"
3. Do not guess a target clause, an amount, or a date. Where words and figures differ, only the parties know which one was agreed.
4. Leave out LOW findings that are proper names or a schedule that is sent as its own file.

For `--obligations`, turn the list into a table with who, what, and by when. The script finds the sentences and names the party when the sentence does; a `?` stands for a sentence that leaves it open, often a passive one. Read the clause before you name who has to act. Turkish contracts state duties in the present tense ("öder", "teslim eder"); these are listed by the ending of the verb, so a plain statement can be among them. Sentences with `will` are listed under their own word, because "the customer will be charged" can be a duty or a plain statement. A duty in other words ("is responsible for", "is payable") is not listed, so never call the list complete.

## Traps

- Automatic numbers are not in the text of a Word file. If you read the document as plain text, clause 5.2(a) is invisible. The script computes the numbers from the list settings.
- Accepting all changes does not remove comments or hidden text. Word's [Document Inspector](https://support.microsoft.com/en-us/office/collab-files/remove-hidden-data-and-personal-information-by-inspecting-documents-presentations-or-workbooks) finds both, and author names too. Run it on a copy.
- Which one wins, words or figures, depends on the law that applies. For cheques and notes in the US [the words do](https://www.law.cornell.edu/ucc/3/3-114). Do not state it as a rule for contracts elsewhere; get the document corrected.
- "Net 30" counts from something. When a period has no starting point ("within 30 days"), say so, even though the script does not.
- References inside pasted standard terms often point into the document they came from. If the text names another agreement nearby, the reference may be fine.

## When not to use it

- Is the clause fair, valid, or usual? That is legal advice. Say so, and offer to collect the questions for a lawyer.
- To compare two versions, use `document-diff`.
- For letters, articles, and slides there is nothing here to check beyond dates and amounts.

## Limits

- English and Turkish. In German contracts it reads dates, weekdays, amounts in words and figures, and duties, but not references such as "§ 5 Abs. 2" or defined terms. In other languages only marks in the file and some dates are found; say so.
- Text in pictures and embedded files is not checked. Scans have no text.
- Terms are found by how they are written (capitals, quotes, "means"). Documents without that habit give few findings, and that is no proof of quality.
- The script sends nothing anywhere, but what it prints becomes part of this conversation. For confidential contracts, ask whether that is allowed first.

## Measured

On 24 December 2026, on 151 public contracts and policies not used while writing the rules: 9 HIGH findings, 6 of them judged false, mostly references that meant another document. The patterns were then fixed; the 3 that remain are true. On all 391 documents together (13 in Turkish) 13 HIGH remain, one judged false. Among the true ones: an agreement dated 31 June, and a published licence that refers to clause 14.15 but has 13 clauses. Later that day, on 787 public documents, the version with German, PDF, and Turkish duties gave the same 31 HIGH findings as the one before. A reference to a letter in a clause without lettered parts, such as "Section 2(c)", is MEDIUM since then. On 425 further files from 181 repositories, a mix of contracts, policies, and other texts, it gave no finding after three wrong ones were fixed, all in licence texts whose letters had become numbers.

## Remember

> Check that every reference arrives somewhere and every blank is filled. What the clause should say is the lawyer's part.
