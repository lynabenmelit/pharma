# Source collection and terms audit

This is an inventory of evidence currently present in the repository, not a
legal assessment or a claim that collection or reuse is authorized. A
`robots.txt` file describes crawler access rules; it is not a reuse license.

No dated copies of source terms, licenses, or `robots.txt` files are currently
checked in. The `terms_checked` field is blank in all 119 rows of
`data/provenance.csv`.

| Source | Provenance rows / accepted documents | Collection method recorded | Terms evidence in repository | Status |
|---|---:|---|---|---|
| ANPP | 18 / 18 | README says manual download; not recorded per provenance row | No dated terms copy; `terms_checked` is blank | Method reported, terms and reuse permission unverified |
| DzairPharma | 52 / 53 | Unknown; repository does not establish manual versus scripted collection | README records checking `robots.txt` and the privacy page on 2026-11-25, but no dated copies are archived. Tested `/terms` and `/mentions-legales` paths returned 404; no explicit reuse license was found | Method, terms snapshots, and reuse permission unverified |
| DailyMed | 35 / 39 | Not recorded | No dated terms copy; `terms_checked` is blank | Method, terms, and reuse permission unverified |
| ANSM | 2 / 2 | Not recorded | No dated terms copy; `terms_checked` is blank | Method, terms, and reuse permission unverified |
| Public medicines database | 3 / 3 | Not recorded | No dated terms copy; `terms_checked` is blank | Method, terms, and reuse permission unverified |
| MIPH / nomenclature | 9 / 12 | Not recorded | No dated terms copy; `terms_checked` is blank | Method, terms, and reuse permission unverified |

The per-document URL, raw path, date, and SHA-256 fields that do exist remain
in `data/provenance.csv`. Missing details have not been inferred from file
names or file modification times. In particular, the preparation pipeline can
fall back to an input file's modification time when source-date metadata is
absent, so `data/clean_docs.csv` dates are not by themselves proof of
collection dates.

## Reconciliation still required

The current reconciliation in `reports/provenance_reconciliation.json` lists
12 accepted documents without matching provenance rows and 3 provenance
entries without accepted documents. The latter point to missing source files.
One DailyMed text path is shared by two provenance rows with the same URL,
raw path, and hash but different recorded dates (2026-11-15 and 2026-11-17);
neither date has been selected as authoritative. The two path issues were
addressed from existing records and files: one missing path was filled and one
mismatched path was corrected. These corrections do not fill the remaining
provenance gaps.

Before marking a source reviewed, record the collection method and reviewer,
archive dated copies of applicable terms and crawler rules, and assess reuse
permission separately. Keep the source URL and retrieval date for each
document; leave unknown values explicitly unresolved rather than estimating
them.
