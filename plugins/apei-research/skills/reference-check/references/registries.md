# What each registry can answer

Read this when a finding looks wrong, when a registry does not answer, or before you check many references at once. Request and answer formats compared with the linked documentation on 24 December 2026, and with live answers on 30 December 2026. What each service sends for an unknown id is not documented everywhere (doi.org names the states "Invalid DOI", "DOI does not exist", and "Unknown" without an example; Open Library and DataCite say nothing). On 30 December, doi.org, arXiv, PubMed, and the RFC Editor answered for made-up ids as this table says.

| Identifier | Asked | What a missing answer means |
|---|---|---|
| DOI | [doi.org "Which RA"](https://www.doi.org/the-identifier/resources/factsheets/doi-resolution-documentation), then Crossref or DataCite for title, authors, year, and notices | "DOI does not exist" at doi.org is final for all agencies. A 404 at Crossref only means that the DOI is not registered there |
| arXiv | [arXiv API](https://info.arxiv.org/help/api/user-manual.html) | An unknown id is left out of the answer, without an error. A malformed one turns the whole answer into one entry "Error", so the script then asks for each id alone |
| PubMed | [NCBI E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25499/), `esummary` | The record holds an `error` text |
| ISBN | [Open Library](https://openlibrary.org/dev/docs/api/books) | Little: the catalog is not complete. The check digit is tested without a network |
| RFC | `rfc-editor.org/rfc/rfcN.json` | The number was never published |
| No identifier | Crossref, search by the text of the reference | A reason to look, no proof. Books, reports, theses, and regional journals are often missing |

## Speed

The script sends one request at a time to each host and waits in between: 3 seconds for arXiv ([terms](https://info.arxiv.org/help/api/tou.html): one request every three seconds, one connection), about 1 second for Crossref ([limits](https://crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/)) and [Open Library](https://openlibrary.org/developers/api), less for the others. DOIs are asked in groups of 20, arXiv ids in groups of 50, PubMed ids in groups of 100. A reference without an identifier costs one search, so 100 of them take about two minutes.

Crossref offers a faster pool to callers who give a contact address. `--mailto you@example.org` sends the address you type, to Crossref only. Without it, nothing about you is sent.

## Retractions

Crossref holds the notices of publishers and those of [Retraction Watch](https://crossref.org/documentation/retrieve-metadata/retraction-watch/). The retracted work carries `updated-by`, the notice carries `update-to`. PubMed marks the type "Retracted Publication". DataCite and Open Library have no such field, so for them "no finding" says nothing about a retraction.

A notice can be younger than the draft. Check again right before publication.

## Preprints

A preprint and the journal article are two records with two identifiers, and the title or the authors may have changed in between. The script accepts a later year in the reference for an arXiv id. If the reference names the journal, cite the journal's DOI.
