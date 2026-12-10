# Source Collection and Terms Audit

The current source-policy review is in
[`reports/source_policy_audit_2026-12-10.md`](../reports/source_policy_audit_2026-12-10.md).
The older
[`reports/source_policy_audit_2026-12-05.md`](../reports/source_policy_audit_2026-12-05.md)
is retained as a historical check.

## Compliance case definitions

- **Case 1 (explicit open/reusable terms):** Terms explicitly permit reuse under stated conditions, such as attribution and update-date attribution.
- **Case 2 (scoped terms):** An official notice describes personal, educational, or non-commercial use or other scope-specific conditions; the project's scope must be confirmed.
- **Case 3 (unverified):** Reuse permission is not established, or source-level provenance/terms remain incomplete.

`robots.txt` describes crawler access, not content-reuse permission. Case labels
are evidence summaries, not legal conclusions.

## Collection-method evidence

The dataset owner reported that the existing collection was manual. There are
no per-document capture logs, so this is a retrospective, source-level report,
not independently verified history. `src/collect/scraper.py` is an optional
downloader and does not prove that it was used for these files. Dates in
`data/clean_docs.csv` may fall back to source-file modification time; do not use
them as verified collection dates or publication/version dates.

## Current source summary

| Source | Provenance rows | Current evidence and status |
|---|---:|---|
| DzairPharma | 57 | Case 3. The dated crawler snapshot allows `/` but disallows `/admin`, `/api/`, and `/diff`, and blocks several named bots. The privacy notice is not a reuse license; `/terms` and `/mentions-legales` were unavailable. Reuse permission remains unverified. |
| ANPP | 18 | Case 3. The crawler rule allows paths, and the portal displays a copyright notice; no explicit content-reuse license was located. Reuse permission remains unverified. |
| DailyMed | 40 | Case 3. The robots and terms URLs redirect to the DailyMed index. DailyMed says labeling is submitted by companies and is typically reformatted; applicable reuse terms for the collected labels were not established. |
| ANSM | 2 | Case 2. The legal notice requires attribution and prior written formal authorization for uses outside personal, educational, or non-commercial purposes. Confirm project scope and redistribution before claiming permission. |
| Base de données publique (BDPM) | 3 | Case 1 for the published terms covering downloadable database data: attribution of source and update date, no alteration/misrepresentation, and no implied endorsement. Confirm that each local extract falls within that license scope and identify its actual source-data version. |
| MIPH nomenclature | 12 | Case 3. The checked legal-text/nomenclature pages did not establish a content-reuse license. Public access and permissive crawler rules are not reuse permission. |

The row counts total 132. `terms_checked` is populated on all 132 provenance
rows with the current source-level case and check date; it is not evidence that
each individual document was separately reviewed or authorized.

## Provenance reconciliation and unresolved work

- `reports/provenance_reconciliation.json` now shows **0 accepted documents
  without provenance**. Four provenance rows do not correspond to accepted
  clean documents: three source files are missing (`biprotens`, `ariclare`, and
  `claridar`), and the ceftriaxone text is outside the accepted clean-document
  set. The unaccepted ANPP diclofenac text is a duplicate alias of the
  canonical Biofenac snapshot; its duplicate provenance row was removed.
- All retained rows have a source label. All 40 DailyMed provenance rows now
  have publication dates and SPL versions verified against official history.
  The verification sheet records 35 unique-date/title matches and five
  SETID/title/local-revision-date matches. The ANPP Biofenac 25/50 mg tablet
  row now uses the URL supplied by the dataset owner; the URL returns HTTP 200
  with a PDF content type, while its source version remains unverified. All
  `collected_on` values are now populated; dates supplied by the dataset owner
  were recorded in the given `MM/DD/YYYY` format.
- The DzairPharma URL recorded for the ceftriaxone text currently redirects to
  a Zynax/cefuroxime listing. The original source-to-document association needs
  confirmation; the URL was not treated as a verified current match.
- Two provenance rows share the normalized DailyMed paracetamol text path and
  raw-file hash, but record `collected_on` as `2026-11-15` and `2026-11-17`.
  This conflict remains unresolved.
- Across all 132 provenance rows, 47 have both `published_on` and
  `source_version` populated: the 40 verified DailyMed rows and seven
  non-DailyMed rows whose values are not verified in the DailyMed sheet. The
  remaining 85 rows have one or both fields blank. Do not treat populated
  non-DailyMed values as verified; collection dates, local hashes, filenames,
  and modification times were not used as substitutes.
- The 127 rows with unresolved reuse permission are a separate count from
  metadata coverage. They are the DzairPharma, ANPP, DailyMed, and MIPH rows;
  their rights status does not mean their publication/version fields are all
  blank.
- Dated `robots.txt` copies and response evidence are under
  [`docs/sources_snapshots/2026-12-10/`](sources_snapshots/2026-12-10/).
  Full terms pages are not copied into the repository; the audit records their
  URLs, retrieval results, hashes where a policy page was retrieved, and
  concise findings instead.

Before external redistribution, obtain human/legal guidance for the unresolved
reuse permissions and verify source-specific publication dates and version
labels.
