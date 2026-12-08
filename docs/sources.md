# Source Collection and Terms Audit

## Compliance Case Definitions

- **Case 1 (Explicit open / reusable terms):** Reuse terms are explicitly published and permit project/educational reuse under stated conditions (such as attribution and update date).
- **Case 2 (Scoped / educational or non-commercial reuse):** Official or institutional notice indicates personal, educational, or non-commercial use / specific conditions, requiring scope check and attribution.
- **Case 3 (Unverified / missing reuse terms or snapshot):** Reuse permission is not explicitly documented, terms/crawler files were not archived locally or returned 404/empty, or document provenance is incomplete.

> Note: `robots.txt` governs crawler access and is not a reuse license. Local snapshot copies of `robots.txt` and source terms pages have not yet been archived in the repository (online desk check performed on `2026-12-05`; see `reports/source_policy_audit_2026-12-05.md`). Collection was performed manually by browsing/searching each medication, saving the raw PDF/document as obtained, and extracting/cleaning text into `.txt`.

## One-Line Summary per Source

- **DzairPharma (52 docs):** Manual (search drug -> save raw PDF -> extract/clean `.txt`); online check `2026-12-05` (`robots.txt` allows `/` with path/bot rules; `/terms` and `/mentions-legales` returned 404; no local snapshot archived yet); **Case 3** (reuse permission unverified; 52/53 provenance rows).
- **ANPP:** Manual (search drug -> save raw RCP PDF -> extract/clean `.txt`); online check `2026-12-05` (portal copyright notice, wildcard rule allows paths, no explicit reuse license found; no local snapshot archived yet); **Case 3** (reuse permission unverified; 18/18 provenance rows, with `FILE NOT FOUND` on certain older entries).
- **DailyMed:** Manual (search drug -> save raw PDF -> extract/clean `.txt`); online check `2026-12-05` (terms URL and `robots.txt` yielded no content during check; no local snapshot archived yet); **Case 3** (terms/reuse rights unverified; 35/39 provenance rows; duplicate date `2026-11-15` vs `2026-11-17` on shared text path to reconcile).
- **ANSM:** Manual (download reference PDFs -> extract/clean `.txt`); online check `2026-12-05` (notice sets prior written authorization outside personal/educational/non-commercial use + attribution/update date; no local snapshot archived yet); **Case 2** (educational/non-commercial scope to confirm with attribution/date; 2/2 provenance rows).
- **Base de données publique (BDPM):** Manual (download source file -> extract/clean `.txt`); online check `2026-12-05` (open-license reuse terms with source/update-date attribution and no alteration/endorsement; no local snapshot archived yet); **Case 1** (explicit open terms with attribution/version date; 3/3 provenance rows).
- **MIPH (nomenclature):** Manual (extract nomenclature subset -> convert/clean `.txt`); online check `2026-12-05` (legal-text page checked, no explicit reuse license located, wildcard rule did not disallow paths; no local snapshot archived yet); **Case 3** (reuse permission unverified; 9/12 provenance rows).

## Remaining Provenance Reconciliation

- Complete `data/provenance.csv` for all **14 files without matching provenance rows** (12 accepted documents listed in `reports/provenance_reconciliation.json` under `accepted_without_provenance`, plus the 2 unregistered cleaned text files `anpp_diclofénac.txt` and `dzairpharma_ceftriaxone.txt`), marking unknown dates or URLs as `unknown` rather than guessing.
- Audit the 3 `FILE NOT FOUND` rows and select a single authoritative `collected_on` date for the duplicate DailyMed entry (`2026-11-15` vs `2026-11-17`).
- Archive dated local copies of `robots.txt` and source terms pages (e.g., under `docs/sources_snapshots/2026-12-05/`) and populate `terms_checked` per row in `data/provenance.csv`.
