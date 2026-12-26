# APEI research

For people who write, research, teach, plan, and answer customers. Eight skills that check what a careful colleague would check if there were time: every quotation, every number, every reference, every requirement, every mark, every subtitle.

The scripts read your files and compare. They change nothing. Only `reference-check` uses the network, and `--list` shows beforehand what it would send.

```text
/plugin install apei-research --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | What it does |
|---|---|
| [quote-check](skills/quote-check/SKILL.md) | Finds changed words, cuts that turn the meaning, wrong speakers, and figures without a source in a draft |
| [reference-check](skills/reference-check/SKILL.md) | Asks Crossref, DataCite, arXiv, PubMed, Open Library, and the RFC Editor whether cited works exist, match, and still stand |
| [stats-check](skills/stats-check/SKILL.md) | Recomputes p-values, intervals, percentages, and means in a paper, and asks about what does not fit |
| [doc-drift](skills/doc-drift/SKILL.md) | Compares commands, flags, variables, versions, examples, and paths in the documentation with the code |
| [spec-check](skills/spec-check/SKILL.md) | Finds requirements that nobody can test, contradictions, and open points in a PRD or user stories (English and Turkish) |
| [rubric-check](skills/rubric-check/SKILL.md) | Checks marks against the rubric and compares markers, without printing a name |
| [caption-check](skills/caption-check/SKILL.md) | Checks subtitle files, and a translation against its original: missing parts, shifted times, changed numbers |
| [research-brief](skills/research-brief/SKILL.md) | Guides a research task from the decision behind it to a one-page answer, also for interviews and tickets |

## What it looks like

This is real output for a small sample article and one interview transcript, shortened:

```text
quote-check: 5 high, 3 medium; 13 items checked
HIGH   draft.md:5  [altered-quote] Not the words of interview-3.md:6. ...
         would [source: not -> draft: never] ship it again without a second test
HIGH   draft.md:7  [wrong-speaker] The draft gives these words to Jan Novak, but in interview-3.md:11 the speaker is Maria Lopez.
HIGH   draft.md:3  [figure-differs] The draft says €1.2 billion, interview-3.md:5 says 1.2 million euros in a sentence about the same thing.
Quotations: 7 (4 verbatim, 2 altered, 1 not found)
DERIVED (confirm that the calculation is the one you mean):
  draft.md:9: 30% = 48 of 160 (interview-3.md:5)
```

## Use it

Ask in your own words ("did I misquote anyone?", "do these papers exist?", "do the numbers in my results add up?", "are the Turkish subtitles complete?") or run the scripts yourself. Exit code 0 means no HIGH finding, 1 means at least one, 2 means that something could not be checked, which is never a pass. `--format json`, `sarif`, and `github` are for automation. A finding you accept can stay in a text file with its reason: `apei-allow: reason`.

Word files are read directly. For a PDF, run `pdftotext` first. Needs Python 3.10 or newer, and git for `--base`.

## What it does not do

`reference-check` has not yet asked the live registries from our side, only recorded answers and stand-ins ([details](skills/reference-check/SKILL.md#measured)). Treat its first run as a trial, and look up by hand what it calls missing.

None of the skills can tell whether a claim is true, a quotation is fair, a requirement is wise, or a mark is deserved. They find what contradicts itself or its source, and leave the decision to you. Every skill has a "Limits" section and a "Measured" section with the results on real texts.

## License

MIT, see [LICENSE](LICENSE).
