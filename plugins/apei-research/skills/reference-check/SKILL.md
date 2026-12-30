---
name: reference-check
description: Asks the public registries whether cited works exist, match their title, author, and year, or were retracted, and finds citations without an entry. Use before submitting a paper, thesis, or report, after an AI wrote the reference list, or when asked "are these references real?".
argument-hint: "[files or folder] [--list] [--base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_references.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_references.py" *)
---

# Reference check

An invented reference has a real journal, a plausible author, and a DOI that leads to a paper about fish. Nobody sees that by reading. The registries know, so this script asks them.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_references.py" paper.tex refs.bib
python3 "${CLAUDE_SKILL_DIR}/scripts/check_references.py"                 # every reference file and document below this folder
python3 "${CLAUDE_SKILL_DIR}/scripts/check_references.py" --list          # what would be sent, plus the checks without a network
python3 "${CLAUDE_SKILL_DIR}/scripts/check_references.py" --base main     # only references that this branch added or changed
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. It reads BibTeX, RIS, CSL-JSON (Zotero), LaTeX, Markdown, Word, HTML, and text.

Exit code 0 = no HIGH finding, 1 = HIGH finding, 2 = a registry did not answer, an entry could not be looked up, or there was no reference. Exit 2 is not a pass. For a registry, run it again later. Entries that no registry holds (web pages, software, theses, reports) are named with their lines: open each one, then write `apei-allow: seen on 3 May 2026` on its line or the line above.

## What it reports

| Finding | Severity | Means |
|---|---|---|
| `not-found` | HIGH | No registry knows this DOI, arXiv id, PubMed id, or RFC |
| `wrong-work` | HIGH, MEDIUM if the author fits | The identifier belongs to another work. The message shows both titles |
| `retracted` | HIGH, LOW if the reference says so | Retracted, withdrawn, or removed, with date and notice |
| `cited-not-listed` | HIGH | The text cites a key or number without an entry |
| `same-doi` | HIGH | Two different works have one DOI. One of the two DOIs is wrong; no entry is superfluous |
| `isbn-checksum`, `bad-doi`, `impossible-id` | HIGH | Cannot be a real identifier; found without a network |
| `duplicate-key`, `broken-entry` | HIGH | BibTeX stops or drops an entry |
| `no-match` | MEDIUM | Reference without an identifier, and Crossref has no such title and author |
| `author-mismatch`, `year-mismatch`, `expression-of-concern`, `withdrawn`, `duplicate-entry` | MEDIUM | Open the record and compare |
| `add-doi`, `title-differs`, `year-differs`, `isbn-unknown`, `rfc-obsolete`, `handle-not-doi`, `issn-not-isbn`, `listed-not-cited` | LOW | Small repairs |

## Act on the findings

1. **`not-found`**: search the title in quotation marks, first at the publisher. If the work exists, correct the identifier. If it does not, the reference was invented. Then every sentence that rests on it has to go or needs a new source that you have read.
2. **Never repair an invented reference by finding a similar real paper.** The claim came first and the paper was added to it. Read a paper before you cite it for something.
3. **`wrong-work`**: find out which half is right. After an AI edit, title and DOI are often each real, and do not belong together.
4. **`retracted`**: read the notice. If the claim falls with the paper, remove both. If you cite the paper as an example of bad research, say so in the text.
5. **`no-match`** for a book, thesis, or report proves nothing. Look in a library catalog or on the publisher's site, and tell the user which ones you could not confirm.

## Privacy

Identifiers go to doi.org, Crossref, DataCite, arXiv, NCBI, Open Library, and the RFC Editor. A reference without an identifier is searched at Crossref: author, title, and year of a structured one, the entry itself from a list in a document. So is a chapter whose DOI or ISBN turns out to be that of the whole book. `--no-search` turns both off. The text of your document is never sent, and no name or address of yours. If the list itself is confidential, look at `--list` first.

## Traps

- A 404 at Crossref does not mean that a DOI is invented: datasets and preprints are registered at DataCite and other agencies. The script asks doi.org first.
- A DOI from LaTeX with `\_` in it is unknown everywhere. The script removes the backslash; a browser does not.
- The same title can have several Crossref records, for example a reprint or a copy that someone else registered. Take the DOI from the publisher's page.
- A record exists as soon as someone registers it. It says nothing about the quality of the work.
- Details for each registry, with limits and speed: [references/registries.md](references/registries.md). Read it before you check hundreds of references.

## Measured

30 December 2026, live, on the bibliographies of 40 software papers in public repositories. 28 of them served to correct the rules. The first run on the other 12 (130 references) gave **one HIGH finding, which is right**: a brace too many, where BibTeX stops. Of its 12 MEDIUM findings, 8 were `no-match` for works that Crossref does not hold, such as papers of the Journal of Machine Learning Research. So `no-match` is a reason to look, no more.

None of these papers had an invented reference. A list of ten wrong entries that we wrote ourselves (invented, retracted, another work's DOI, unknown numbers) was reported completely, the invented one without an identifier as MEDIUM. How many it misses in real texts is not known.

On 24 December, the checks without a network ran on 30 public repositories (about 2,700 references): 2 HIGH findings, both right. After the last changes, 120 bibliographies and pages from 120 other projects (about 1,800 references) gave none.

## Limits

- It does not check whether the work supports the sentence. Use [quote-check](../quote-check/SKILL.md) with the text of the work for that.
- **Court decisions are not checked.** An invented case with a real-looking citation passes without a word. For US case law, CourtListener looks up volume, reporter, and page among about 25 million citations ([citation lookup](https://wiki.free.law/c/courtlistener/help/api/rest/v4/citation-lookup)) and has a [connector for Claude](https://free.law/2026/05/12/courtlistener-is-now-available-inside-claude/). It does not hold statutes, and a case that it lacks can still be real. Read each decision at the court or in your legal database.
- For links, use `skills/doc-link-audit/scripts/request_links.py` of the core plugin. It sends one request to each address.
- In free text only identifiers and entries under a heading such as "References" are read. Author-year citations such as (Lopez 2019) are not matched with the list.

## Remember

> A reference is real when you have opened it. The registry only tells you which ones cannot be opened at all.
