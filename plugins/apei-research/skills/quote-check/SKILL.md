---
name: quote-check
description: Compares every quotation and figure in a draft with its sources, word by word. Use before an article, report, or interview summary goes out, when a text quotes transcripts or cites numbers, or when asked "are these quotes right?" or "where does this number come from?".
argument-hint: "[draft] --sources [files or folder]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_quotes.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_quotes.py" *)
---

# Quote check

Whoever wrote the draft, person or model, checks it with the same memory that made the mistake. "Would never" for "would not", April for March, 84 for 48: all of it reads well. This script compares the draft with the source text and shows each difference.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_quotes.py" report.md --sources interviews/ survey.csv
python3 "${CLAUDE_SKILL_DIR}/scripts/check_quotes.py" article.docx --sources sources/ --quotes    # quotations only
python3 "${CLAUDE_SKILL_DIR}/scripts/check_quotes.py" article.docx --sources sources/ --figures   # figures only
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. It reads Markdown, text, Word, HTML, LaTeX, CSV, JSON, WebVTT, and SubRip. For a PDF, run `pdftotext -layout file.pdf file.txt` first; for a web page, save the text. No network.

Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = no source or not every source could be read, or nothing to check.

## What it reports

Typographic quotes, line breaks, hyphenation, punctuation, capitals, and marked `[insertions]` never count as a difference.

| Finding | Severity | Means |
|---|---|---|
| `altered-quote` | HIGH | Words were changed. The evidence line shows `[source: not -> draft: never]` |
| `silent-cut` | HIGH | Words are missing without an ellipsis |
| `quote-not-found` | HIGH, MEDIUM if nobody is named as the speaker | The words are in no source |
| `wrong-source`, `wrong-speaker`, `two-speakers` | HIGH | The words are real, but from another file or another person |
| `figure-differs` | HIGH | Same digits, other scale or currency: 1.2 billion for 1.2 million |
| `cut-changes-meaning`, `negation-before-quote` | MEDIUM | "Not", "but", or "never" stands in the part that was cut |
| `source-missing` | MEDIUM | The sentence cites a page that you did not pass to the script |
| `other-row`, `other-column` | MEDIUM | The figure is in a table, but in another row or column than the sentence names |
| `unsupported-figure`, `unsupported-date`, `rounding` | MEDIUM, LOW for small numbers | No source has it, and it does not follow from two source figures |
| `quote-spelling` | MEDIUM | One word is spelled or inflected differently |
| `ambiguous-quote`, `cleaned-quote`, `title-not-found` | LOW | Two sources have the words; filler words were dropped; it looks like a title |

Three lists come below the findings. `DERIVED` shows figures that the script could calculate, such as "30% = 48 of 160". `ROUNDED` shows what was rounded. `FROM A TABLE` names the row and column of each figure that only a table has: a right number from the wrong row is the hardest mistake to see. Confirm that each calculation is the one the author meant: two numbers can match by chance.

## Act on the findings

1. Open the source at the line that is named. Decide from the source, never from the draft and never from memory.
2. **Changed words**: restore the source text. If the exact words do not fit, take the quotation marks away and paraphrase. Do not correct the speaker.
3. **Not found**: ask for the source. If there is none, the quotation goes, however good it is. Never replace it with a similar one that you made up.
4. **A cut near a "not"**: read the whole passage. Quote more, or say in your own words what was left out.
5. **An unsupported figure**: name where it comes from, or remove it. For a derived figure, write the base into the text: "48 of 160 stores (30%)".
6. Run it again. Corrections introduce errors too.

## Traps

- A correct quotation can still carry a wrong claim. In medical journals about 17% of the checked references did not say what the text claimed, half of them badly wrong ([46 studies, 32,074 quotations](https://peerreviewcongress.org/abstract/quotation-inaccuracy-in-medicine-a-systematic-review-and-meta-analysis/)). Read the sentence around the quotation.
- An automatic transcript is itself a source with errors. For names, numbers, and "can" or "can't", listen to the recording.
- "Percent" and "percentage points" are different. From 10% to 12% is 2 points and 20 percent.
- A summary of an interview is not the interview. Pass the transcript.
- A translated quotation never matches. Say that it is your translation and keep the original beside it.

## Measured

24 December 2026, the check of who said it, with the present rules: 581 public text files from 165 repositories were searched for transcripts, and 141 files from 53 of them have lines such as `Name: text`. Up to six sentences of each were put into a draft in seven forms, from `said Ann` to `"..." (Ann)`. 828 with the right name gave no HIGH finding. Of 640 with the name of somebody else in the same transcript, 625 were reported as `wrong-speaker`. The first run had 27 false ones among 858 right names: one person stood in the transcript as both `CARROLL` and `DAVID CARROLL`. That is fixed. The drafts were built by a script. People who write drafts name speakers in more ways than these seven. Real drafts could not be measured: in 260 repositories about interviews, only four files quoted a transcript that lies next to them.

Older than the present speaker rule, and not repeated since: 800 sentences from open-source documentation were turned into quotations: 400 with new line breaks, curly quotes, and ellipses gave no HIGH finding, and of 400 with one word changed, removed, or added, 382 were found. The other 18 had lost their first or last word, so they were still exact. 17 interview summaries with their transcripts (586 quotations) gave 13 HIGH findings, all for words that the transcript does not have. 22 newsroom repositories with data and text gave one HIGH finding, which was right.

The check of table rows ran on 2,689 Markdown pages of 124 projects, compared with the other files of the same project (about 26,000 figures, 876 of them found only in tables). Its first version gave 8 findings, all wrong: labels such as "+8 points", names inside longer names, and sentences about something else. The current version gives none there. Real drafts with a wrong row were only built for the tests.

## Limits

- It checks words, not truth, and it cannot judge whether a quotation is fair.
- Phrases of fewer than five words are only counted, unless the draft names the speaker.
- Numbers written as words are read in the sources, but not in the draft.
- In raw data of more than 1,000 rows only totals, means, row counts, and years count as support, because nearly every small number occurs somewhere.
- Speakers are compared only when the transcript has lines such as `Name: text` and the draft names the person in a usual form: `said Ann`, `Ann: "..."`, `"..." (Ann)`, or a dash and the name at the end. Otherwise the output says for how many quotations the speaker was not checked.
- `other-row` needs a sentence that names the wrong row. "The best accuracy was 91.4%" is only listed.

## Remember

> A quotation is a promise that somebody said exactly this. Check it against the source, not against how it sounds.
