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

## Provenance reconciliation and verification status (2026-12-12)

`reports/provenance_reconciliation.json` now reports 132 provenance rows,
127 unique document names, 127 accepted clean documents, and 2 rejected
duplicate texts. There are **0** accepted documents without provenance,
**0** provenance rows without an accepted document, **0** accepted documents
without clean text, and **0** clean-text files without an accepted row.

- All 132 provenance rows now have a live-verified `published_on` and
  `source_version`. The per-row evidence is in
  [`reports/source_metadata_verification_2026-12-12.csv`](../reports/source_metadata_verification_2026-12-12.csv);
  the human-readable summary is in
  [`reports/source_metadata_verification_summary_2026-12-12.md`](../reports/source_metadata_verification_summary_2026-12-12.md).
- Five provenance paths are intentionally duplicated and documented in
  `remarks`: DailyMed paracetamol (one SETID), and the DzairPharma duplicate
  rows for BIPROTENS/bisoprolol, ARICLARE/clarithromycin 500 mg,
  CLARIDAR/clarithromycin 250 mg, and the two ceftriaxone rows. The duplicate
  rows point at the existing saved documents; the missing-file references were
  remapped rather than silently deleted.
- The DailyMed paracetamol `collected_on` conflict was normalised to
  `11/15/2026`; both rows now share the same raw/text paths and hash.
- All 40 DailyMed rows were rechecked through the official SPL history API.
  Thirty-nine matched their previous values. `dailymed_céfixime` changed from
  `2025-11-17` / `SPL version 14` to the live latest entry, `Dec 03, 2026` /
  `SPL version 15`.
- 68 URLs were corrected: 53 DzairPharma product URLs that had drifted to
  other products, 12 MIPH rows now pointing at the December 2025 workbook, and
  3 ANPP rows (Cardensiel, Aspirine, Biofenac 25/50). The DzairPharma mapping
  is recorded in
  [`reports/dzair_url_resolution_2026-12-12.csv`](../reports/dzair_url_resolution_2026-12-12.csv).
- The saved CARDENSIEL document was an Exforge label; the raw PDF, text, hash,
  and clean text were replaced with the live CARDENSIEL RCP. The saved
  cotrimoxazole document was the 400/80 mg tablet; it was replaced with the
  live 200/40/5 ml suspension page snapshot and its text/hash were regenerated.
- `anpp_ibuprofen_ibuprane` and `anpp_piroxicam_cycladol` point at live GELFEN
  and PAINOXAM labels rather than the named brands. The doc IDs are retained
  and the mismatch is recorded in `remarks`.
- DzairPharma exposes only a month (`Octobre 2026`), so `published_on` is
  `2026-10-01` as a month-level placeholder. MIPH uses the workbook/file
  publication date `2026-01-05` and the edition label `Nomenclature December
  2025`. These precision limits are recorded in `remarks`.
- The 127 rows with unresolved reuse permission are a separate count from
  metadata coverage. They are the DzairPharma, ANPP, DailyMed, and MIPH rows;
  their rights status does not mean their publication/version fields are
  blank.
- Dated `robots.txt` copies and response evidence are under
  [`docs/sources_snapshots/2026-12-10/`](sources_snapshots/2026-12-10/).
  Full terms pages are not copied into the repository; the audit records their
  URLs, retrieval results, hashes where a policy page was retrieved, and
  concise findings instead.

Before external redistribution, obtain human/legal guidance for the unresolved
reuse permissions. The reuse-permission cases above are unchanged by the
metadata verification: filling `published_on`/`source_version` does not grant
redistribution rights.
