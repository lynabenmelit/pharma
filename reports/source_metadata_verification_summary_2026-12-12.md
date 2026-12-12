# Source metadata verification summary (2026-12-12)

Companion to:

- `reports/source_metadata_verification_2026-12-12.csv` (132 rows, one per provenance row)
- `reports/source_metadata_verification_2026-12-12.json` (same records)
- `reports/dzair_url_resolution_2026-12-12.csv` (57 resolved DzairPharma URLs)
- `reports/provenance_reconciliation.json` (provenance ↔ clean-document reconciliation)

## Result

All 132 provenance rows now have a live-verified `published_on` value and a
live-verified `source_version` value. Before this pass, 85 rows were missing
`published_on` and 67 were missing `source_version` (47 rows had both fields).

| Source | Rows | `published_on` | `source_version` | Evidence |
|---|---:|---|---|---|
| DzairPharma | 57 | `2026-10-01` | `Octobre 2026` | Live product page field `Version source`. Month-only value, so the date is the first day of the month. |
| ANPP | 18 | Section 8.5 date | Section 8.5 version / text-update label | Live RCP PDFs; month-only values use the first day of the month. |
| DailyMed | 40 | Latest SPL history date | `SPL version N` | `https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{setid}/history.json` |
| MIPH | 12 | `2026-01-05` | `Nomenclature December 2025` | December 2025 workbook; HTTP `Last-Modified` and workbook modified timestamp both 2026-01-05. |
| BDPM | 3 | `2026-11-30` | `BDPM page update 2026-11-30` | Live page text `Dernière mise à jour le 30/11/2026`. |
| ANSM | 2 | `2023-09-15` | `Thesaurus September 2023` / `Thesaurus index September 2023` | Live page text `version publiée le 15 septembre 2023`. |

The evidence CSV records the final URL, HTTP status, the exact evidence
snippet, the extracted date/version, a confidence label, and notes. All 132
rows returned HTTP 200 and are marked `high` confidence.

## URL and document corrections

- **68 URLs changed**: 53 DzairPharma, 3 ANPP, 12 MIPH.
  - The old DzairPharma URLs mostly redirected to different products. Every
    row was re-resolved through the live search/product pages; the mapping and
    old/new URLs are in `reports/dzair_url_resolution_2026-12-12.csv`.
  - The MIPH rows now point at the December 2025 workbook rather than the
    generic nomenclature landing page.
  - ANPP Cardensiel and Aspirine pointed at the ANPP root, and Biofenac 25/50
    pointed at the 1% gel. They now point at the matching RCP PDFs.
- **CARDENSIEL document replaced**: the saved PDF/text was an Exforge
  (amlodipine/valsartan) label. The raw PDF, extracted text, hash, and clean
  text were replaced with the live CARDENSIEL 2.5 mg RCP.
- **COTRIMOXAZOLE document replaced**: the row is for the 200/40/5 ml
  suspension, but the saved document was the 400/80 mg tablet. The raw source
  is now the live suspension HTML snapshot and the text/hash were regenerated.
- **Missing duplicate files remapped**: the duplicate provenance rows for
  BIPROTENS, ARICLARE, CLARIDAR, and ceftriaxone pointed at files that do not
  exist. They now point at the existing saved documents for the same products.
  The duplicate rows are retained for traceability and are annotated in
  `remarks`.
- **DailyMed path casing normalised**: raw paths use `data/raw/dailymed/`;
  text paths use `data/text/dailyMed/`, matching the Git index exactly.

## Reconciliation

`reports/provenance_reconciliation.json` now reports:

- 132 provenance rows, 127 unique document names;
- 127 accepted clean documents and 2 rejected duplicate text files;
- 0 accepted documents without provenance;
- 0 provenance rows without an accepted document;
- 0 accepted documents without clean text;
- 0 clean-text files without an accepted row;
- 5 intentionally duplicated provenance paths (documented duplicates).

The five duplicate groups are:

1. `dailymed_paracetamol` (two rows, one SETID; `collected_on` normalised to
   `11/15/2026`)
2. `dzairpharma_bisoprolol` / `dzair_biprotens_10mg`
3. `dzairpharma_clarithromycine_500mg` / `dzairPharma_clarithromycine_ariclare_500mg`
4. `dzairpharma_clarithromycine_250mg` / `dzairPharma_clarithromycine_claridar_250mg`
5. `dzairPharma_ceftriaxone_cetrial_1g` / `dzairPharma_ceftriaxone`

## Known source/document identity notes

- The ANPP file previously labeled `anpp_IBUPRANE` was confirmed as GELFEN 5%
  topical gel and reclassified as `anpp_GELFEN_5_gel`; oral IBUPRANE is a
  separate DzairPharma source. Q17/Q18 now expect that oral product source.
- `anpp_piroxicam_cycladol` points at a live PAINOXAM 20 mg suppository RCP,
  not CYCLADOL.
- Remaining mismatched catalog labels, such as `anpp_piroxicam_cycladol`, are
  documented in `remarks`; their metadata reflects the live PDF.
- MIPH publication date is the workbook/file publication date (2026-01-05),
  not a statement inside the nomenclature that the edition was published on
  that day. The edition itself is December 2025.
- DzairPharma exposes only a month (`Octobre 2026`), so `2026-10-01` is a
  month-level placeholder, not a verified day.
