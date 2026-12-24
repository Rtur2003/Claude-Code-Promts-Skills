---
name: deck-check
description: Checks a PowerPoint deck (.pptx) for figures that contradict each other, table totals and shares that do not add up, dead slide numbers and links, template text, comments, notes, and hidden slides. Use before a presentation is shown or sent, or when someone asks whether the numbers on the slides are right.
argument-hint: "<deck.pptx> [...]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_deck.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_deck.py" *)
---

# Deck check

Decks are put together by several people at the last minute. Slide 3 says revenue was 4.2 million, slide 17 says 4.5, and the client sees it first. This script reads every slide, table, and chart, compares what can be compared exactly, and lists what would leave the house with the file.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deck.py" "Q3 review.pptx"
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deck.py" "Q3 review.pptx" --limit 0   # list everything
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deck.py" decks/                       # a folder
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, which is not a pass.

It reads `.pptx`, `.pptm`, and `.ppsx`, also when they come from Google Slides or LibreOffice. For `.ppt`, `.odp`, or Keynote, ask for a copy saved as `.pptx`. Slide numbers in the output count from the first slide, hidden ones included.

## What the findings mean

| Finding | Meaning |
|---|---|
| `two-values` | One label, period, and unit with two values. HIGH when the label is clear, MEDIUM when the slides may mean different things, or when only the title of a slide names the period ("Revenue: $4.2M" under "Q3 2026") |
| `wrong-total`, `wrong-share` | A total, or shares of one whole, that do not add up beyond rounding |
| `label-against-chart` | A number typed over a chart label differs from the data of the chart |
| `dead-slide-reference` | "See slide 12" in a deck with 10, or a reference to a hidden slide |
| `leftover` | "Click to add text", lorem ipsum, TBD, `[Client name]` |
| `comment`, `hidden-slide`, `off-slide`, `speaker-notes` | Not visible in the show, but in the file |
| `linked-file`, `link-elsewhere` | A file that only exists on the author's computer; a link whose text names another website |
| `old-date` | A footer from an earlier year than the last change of the file |
| `no-title`, `same-title`, `no-description`, `small-text`, `cut-off`, `empty-box` | LOW: harder to follow, or invisible to a screen reader |

## How to act on it

1. Start with the figures. Name both slides and both values, and ask which one is right. Do not choose: the newer number is often the wrong one, because somebody updated only one slide.
2. When a figure is corrected, look for what hangs on it: growth rates, totals, the headline, the summary, and the speaker notes. The script does not connect "up 12%" with the two values it came from.
3. Then ask where the file goes. For a deck that is only shown, comments and notes can stay. For one that is sent, propose a copy without comments, notes, and hidden slides, and keep the original.
4. Give the LOW findings in one sentence. Offer to write the picture descriptions; look at each picture first.
5. Change nothing in the deck without a word from the person. Work on a copy.

Look at the slides too, as pictures if you can make them. The script does not see whether something overlaps, reads badly, or tells no story.

## Traps

- A pie chart always looks like 100%. It draws the parts in proportion, so values that add up to 90% give a full circle. Only the labels tell.
- Charts carry their own copy of the data. A pasted chart keeps the old numbers after the workbook has changed, and a linked one shows the last stored state until somebody updates it.
- Cropped pictures keep the hidden part, and an embedded workbook holds all its sheets, not only the one on the slide. This script does not open either. PowerPoint's Document Inspector and "Delete cropped areas" do part of that work; run them on a copy.
- "Revenue" and "net revenue", or 2025 and fiscal year 2025, can both be right with different values. The label has to say so.
- Shares above 100% are correct when people could give several answers. Then the chart type is wrong, not the number.

## When not to use it

- To build or design slides. This only checks them.
- Whether a number is true. The script compares the deck with itself. For the source of a number, use `workbook-check` on the workbook or go to the report it came from.

## Limits

- Figures are compared when they stand next to a label ("Churn: 5%"), in a table, in a chart with named series, in a card with a big number, or in a plain sentence such as "revenue reached $4.2M in 2025". Other sentences, and numbers in pictures, are not read.
- A label without a period gets one from the title of its slide or of the first slide, but only under general titles such as "Results" or "Q3 2026 at a glance". Under "Germany", or when no title names a period, "Revenue: $4.2M" is not compared with "revenue in Q3 2026": it can be the year.
- A difference that rounding can explain is accepted. "About", "over", and ranges are left out.
- Tables are added up only when a row or the last column is called total, sum, or the like in English, Turkish, or German.
- Links to websites are not opened, so a dead website is not found.
- The script sends nothing anywhere, but what it prints becomes part of this conversation.

## Measured

On 24 December 2026, on 403 public decks from 274 repositories (6,076 slides): no HIGH finding, 42 MEDIUM, among them one profit figure with two values, which nobody outside can judge. 144 of the decks, from 135 repositories, had not been looked at before. Their first run gave 3 HIGH, all wrong: charts of two products, and slides without a title box. Both are fixed. The comparison by title period gave no finding in the 403.

Because public decks are mostly clean, single mistakes were planted in 259 of them. Found: all 251 dead slide numbers, 31 of 33 wrong table totals (26 as HIGH), and 53 of 57 changed copies of a figure (7 as HIGH, because two slides with different headings are only a question). The same figure repeated correctly (57), right totals (33), and valid slide numbers (199) stayed silent. The copies were written as "label: value"; in free sentences expect to find less. Only 6 of the 403 decks had two general titles with the same period. A planted pair that differs was found in 5 of them, and an equal pair in none.

## Remember

> Every number appears once in the source and many times in the deck. Change it in all places or in none.
