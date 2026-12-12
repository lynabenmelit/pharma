# Source policy and provenance audit (2026-12-10)

This is a dated review of publicly accessible source pages, not legal advice,
proof of historical collection method, or authorization to reuse or
redistribute the documents. Source terms and crawler rules can change. Full
terms pages are not reproduced here; the report records URLs, retrieval
results, response hashes where available, and concise findings.

## Case definitions

- **Case 1 — Explicit open/reusable terms:** Published terms explicitly allow
  reuse under stated conditions.
- **Case 2 — Scoped terms:** An official notice describes personal,
  educational, or non-commercial use or other scope-specific conditions;
  project scope must be confirmed.
- **Case 3 — Unverified:** Reuse permission is not established, or relevant
  terms/provenance remain incomplete.

`robots.txt` controls crawler access, not content-reuse permission.

## Collection method

The dataset owner reported that historical collection was manual. There are no
per-document capture logs, so this is a retrospective, source-level statement,
not independent proof of how each file was collected. `src/collect/scraper.py`
is an optional downloader; its presence does not establish that it was used.
`data/clean_docs.csv` may use a source file's modification time when source
metadata has no date, so that value is not a verified collection or
publication/version date.

## Source findings

| Source | Provenance rows | Current source-policy finding | Case |
|---|---:|---|---|
| DzairPharma | 57 | The [crawler file](https://www.dzair-pharma.net/robots.txt) allows `/`, disallows `/admin`, `/api/`, and `/diff`, and blocks several named bots. [`/terms`](https://www.dzair-pharma.net/terms) and [`/mentions-legales`](https://www.dzair-pharma.net/mentions-legales) returned 404 in browser retrieval; direct curl requests were denied with 403. The [privacy notice](https://www.dzair-pharma.net/privacy) concerns personal data, not reuse of medicine content. No reuse permission established. | 3 |
| ANPP | 18 | The [wildcard crawler rule](https://rcp.anpp.dz/robots.txt) has an empty `Disallow`. The [portal](https://rcp.anpp.dz/) displays a copyright notice; no explicit content-reuse license was located. No reuse permission established. | 3 |
| DailyMed | 40 | The [robots URL](https://dailymed.nlm.nih.gov/robots.txt) and [terms URL 1](https://dailymed.nlm.nih.gov/legal/terms-of-use) and [terms URL 2](https://dailymed.nlm.nih.gov/termsofservice.html) redirect to the DailyMed index; no robots directives or applicable label-reuse terms were retrieved from those URLs. [DailyMed's About page](https://dailymed.nlm.nih.gov/dailymed/about-dailymed.cfm) says labels are submitted by companies and are typically reformatted. Applicable reuse rights for the collected labels remain unverified. | 3 |
| ANSM | 2 | The [official legal notice](https://ansm.sante.fr/page/impression/1) and current [data-site notice](https://data.ansm.sante.fr/mentions-legales) require ANSM attribution and prior written formal authorization for use outside personal, educational, or non-commercial purposes. Confirm project scope and redistribution; do not treat this as blanket permission. | 2 |
| Base de données publique (BDPM) | 3 | The [download and license page](https://base-donnees-publique.medicaments.gouv.fr/telechargement) allows reuse of downloadable database data with source and update-date attribution, no alteration/misrepresentation, and no implied endorsement. The [crawler file](https://base-donnees-publique.medicaments.gouv.fr/robots.txt) allows `/`. Confirm that each local extract is covered and verify its actual source-data version. | 1, limited to stated scope |
| MIPH nomenclature | 12 | The [legal-text listing](https://www.miph.gov.dz/fr/textes-juridiques/lois-et-ordonnances-0/) and [nomenclature page](https://www.miph.gov.dz/fr/nomenclature-nationale-des-produits-pharmaceutiques/) did not establish a content-reuse license. The [crawler file](https://miph.gov.dz/robots.txt) is permissive, but that is not reuse permission. | 3 |

### Retrieval evidence

The dated crawler files are under `docs/sources_snapshots/2026-12-10/`.
ANPP, ANSM, and BDPM `robots.txt` responses were downloaded with HTTP 200.
The checked-in DzairPharma and MIPH robots text was captured from the browser
fetch results because direct curl requests returned 403 and 500 respectively;
the failed-request headers are retained separately. The hashes below identify
the checked-in snapshot files, not necessarily the original wire bytes.

| Evidence | Retrieval result | SHA-256 |
|---|---|---|
| `anpp-robots.txt` | HTTP 200 | `e5c4b84484ee4216e9373be99380320c25dd94805f99f0a805846f087636553f` |
| `ansm-robots.txt` | HTTP 200 | `16ceb5ee3e0dc13aa9adf31a3ebbe45a1d965b8c2b9f72eaf84e5911e140ed95` |
| `bdpm-robots.txt` | HTTP 200 | `16ceb5ee3e0dc13aa9adf31a3ebbe45a1d965b8c2b9f72eaf84e5911e140ed95` |
| `dzairpharma-robots.txt` | Browser fetch returned directives; direct curl returned HTTP 403 | `3e11a32972d12951d06cb6457b01f5a3855ffcebde383f57bd5c28cff17b0a99` |
| `miph-robots.txt` | Browser fetch followed redirect to `miph.gov.dz`; direct curl to `www.miph.gov.dz` returned HTTP 500 | `e9701d8e4eaab7854ccb0e61bc426060bb6d0a99a8a8e099d69f5b362fe42ed2` |
| `dailymed-robots-response-headers.txt` | HTTP 302 to `/dailymed/index.cfm`, then HTTP 200 HTML; no robots file retrieved | `551c4f2513d9106ffd83fd3da6a2bfe1258229b9e90799b0e748f3d574fbf0b8` |

Policy-page checks, also made on 2026-12-10:

- **ANPP:** `https://rcp.anpp.dz/` returned HTTP 200. Response-body SHA-256:
  `a376bf5cf1ada4612ab67d3fbd750e7e8016875f678e476428858db61d8f1ed2`.
  The page displayed “© 2025 RCP. All Rights Reserved”; no reuse license was
  identified.
- **DzairPharma:** `https://www.dzair-pharma.net/terms` and
  `/mentions-legales` returned 404 in browser retrieval. Direct curl got 403;
  those hashes identify only the access-denied response, not terms content.
- **DailyMed:** `/legal/terms-of-use` and `/termsofservice.html` redirected to
  `/dailymed/index.cfm`. The final index response had SHA-256
  `de870bc64b1190d5f4219d834dc686e9e71c0d6ae2b6851ebac5f0fdee0d6547`; this
  is not a hash of terms content.
- **ANSM:** `https://data.ansm.sante.fr/mentions-legales` returned HTTP 200;
  response-body SHA-256:
  `536b7375af78fab68f1f81998c84ff26ac2da3b00d9bdf01ec2bd4c9b9b87ebb`.
  The notice states source/date attribution conditions and requires prior
  written formal authorization outside personal, educational, or
  non-commercial use.
- **BDPM:** `https://base-donnees-publique.medicaments.gouv.fr/telechargement`
  returned HTTP 200; response-body SHA-256:
  `ae4247e21f09cbcce7bd44fb71815a3e56855403087f7efae00e2bc16d0bb905`.
  The page showed a database update date of 2026-11-30; some individual
  download files displayed 2026-12-10. These dates do not establish which
  version is represented by each local PDF.
- **MIPH:** The legal-text listing was retrieved through browser fetch and did
  not establish reuse terms. Direct curl returned HTTP 500, so its response
  hash is not treated as a hash of the page or of terms.

## Provenance reconciliation (2026-12-10, historical)

> The counts and unresolved items in this subsection describe the 2026-12-10
> snapshot. They are superseded by the **2026-12-12 verification update**
> below; this subsection is retained as the historical record.

`data/provenance.csv` contains 132 rows: 57 DzairPharma, 40 DailyMed, 18 ANPP,
12 MIPH, 3 BDPM, and 2 ANSM. Rows formerly labeled `unknown` were mapped using
local paths, source titles, or URLs found in extracted text; one duplicate
ANPP diclofenac alias row was subsequently removed. There are no retained rows
whose source label is `unknown`.

The generated `reports/provenance_reconciliation.json` reports:

- 0 accepted clean documents without provenance;
- 4 provenance rows without an accepted clean document: three missing source
  files (`biprotens`, `ariclare`, and `claridar`) and the DzairPharma
  ceftriaxone text outside the accepted clean-document set;
- 2 clean-text files without accepted clean-document rows; and
- one normalized duplicate DailyMed paracetamol text path. Both rows point to
  the same raw file and SHA-256 but record `collected_on` as `2026-11-15` and
  `2026-11-17`.

The ANPP Biofenac 25/50 mg tablet row now uses the URL supplied by the dataset
owner. It returned HTTP 200 with a PDF content type; the PDF's exact product
contents and source version have not been independently confirmed. The
duplicate alias row was removed rather than kept as a second provenance
record. All `collected_on` values are now populated. Collection dates supplied
for requested rows were recorded in the given `MM/DD/YYYY` format. The
DzairPharma ceftriaxone URL recovered from extracted text now redirects to a
Zynax/cefuroxime page; its historical URL-to-document match needs confirmation.
These limitations are noted in the relevant provenance rows.

### DailyMed publication/version checks (2026-12-10, historical)

The [2026-12-10 DailyMed metadata verification sheet](dailymed_metadata_verification_2026-12-10.csv)
contains 40 DailyMed provenance rows representing 39 unique IDs; the
paracetamol provenance record is duplicated. Thirty-five rows matched by unique
history/title and local PDF creation date. The other five were resolved using
their provenance SETID, the full official title, the latest official SPL
history entry, and the revision date printed in the local label.

All 132 `terms_checked` fields carry a 2026-12-10 source-level case label.
This records the source-policy check date; it is not a per-document license
review. At that time, 47 of 132 rows had both `published_on` and
`source_version` populated. The remaining coverage is reported in the update
below.

## 2026-12-12 verification update

This update supersedes the reconciliation counts above. The authoritative
per-row evidence is
[`source_metadata_verification_2026-12-12.csv`](source_metadata_verification_2026-12-12.csv);
the summary is
[`source_metadata_verification_summary_2026-12-12.md`](source_metadata_verification_summary_2026-12-12.md).

**Coverage.** All 132 provenance rows now have both `published_on` and
`source_version`. The previous coverage was 47 rows with both fields; 85 were
missing `published_on` and 67 were missing `source_version`. Every row was
checked against its live source (HTTP 200, confidence `high`):

| Source | Rows | Published date | Source version |
|---|---:|---|---|
| DzairPharma | 57 | `2026-10-01` (month-level) | `Octobre 2026` |
| ANPP | 18 | Section 8.5 date | Section 8.5 version/text-update label |
| DailyMed | 40 | Latest SPL history date | `SPL version N` |
| MIPH | 12 | `2026-01-05` | `Nomenclature December 2025` |
| BDPM | 3 | `2026-11-30` | `BDPM page update 2026-11-30` |
| ANSM | 2 | `2023-09-15` | `Thesaurus September 2023` / index variant |

**DailyMed recheck.** All 40 DailyMed rows were re-queried through the SPL
history API on 2026-12-12. Thirty-nine matched the recorded values.
`dailymed_céfixime` changed from `2025-11-17` / `SPL version 14` to the live
latest entry, `Dec 03, 2026` / `SPL version 15`. The 2026-12-10 sheet is
therefore historical, not the current verification result.

**URL/document corrections.** 68 URLs changed: 53 DzairPharma product URLs that
had drifted to other products, 12 MIPH rows now pointing at the December 2025
workbook, and 3 ANPP rows (Cardensiel, Aspirine, Biofenac 25/50). The
DzairPharma mapping is in
[`dzair_url_resolution_2026-12-12.csv`](dzair_url_resolution_2026-12-12.csv).

- `anpp_cardensiel_bisoprolol_2-5mg`: the saved PDF/text was an Exforge
  (amlodipine/valsartan) label. The raw PDF, extracted text, hash, and clean
  text were replaced with the live CARDENSIEL 2.5 mg RCP.
- `dzairPharma_cotrimoxazole_cotrimazole_200mg_40mg_5ml`: the saved document
  was the 400/80 mg tablet. It was replaced with the live 200/40/5 ml
  suspension page snapshot; text and hash were regenerated.
- `anpp_acide_acetylsalicylique`: the URL was the ANPP root; it now points at
  the ASPIRINE Cardio 100 mg PDF.
- `anpp_biofenac_cp25-50_v03`: the URL pointed at the 1% gel; it now points at
  the 25/50 mg tablet PDF.
- `anpp_ibuprofen_ibuprane` and `anpp_piroxicam_cycladol` still point at live
  GELFEN and PAINOXAM labels rather than the named brands. The doc IDs are
  retained and the mismatch is recorded in `remarks`.
- Duplicate DzairPharma rows that pointed at missing files (BIPROTENS,
  ARICLARE, CLARIDAR, ceftriaxone) were remapped to the existing saved
  documents. The duplicate rows were kept and annotated rather than deleted.

**Reconciliation.** `reports/provenance_reconciliation.json` now reports:

- 132 provenance rows, 127 unique document names;
- 127 accepted clean documents and 2 rejected duplicate texts;
- 0 accepted documents without provenance;
- 0 provenance rows without an accepted document;
- 0 accepted documents without clean text;
- 0 clean-text files without an accepted row;
- 5 intentionally duplicated provenance paths, documented in `remarks`.

The five duplicate groups are DailyMed paracetamol (one SETID;
`collected_on` normalised to `11/15/2026`), BIPROTENS/bisoprolol,
ARICLARE/clarithromycin 500 mg, CLARIDAR/clarithromycin 250 mg, and the two
ceftriaxone rows. DailyMed raw paths were normalised to
`data/raw/dailymed/` and text paths to `data/text/dailyMed/` so they match the
Git index on case-sensitive filesystems.

**Live smoke.** The authoritative Week 5 run is
[`week5_live_smoke_postfix_2026-12-10_144702.json`](week5_live_smoke_postfix_2026-12-10_144702.json):
Q01 passed, Q09 passed, Q16 refused as expected. The earlier
`week5_live_smoke.json` and the non-timestamped postfix file are historical
intermediate runs, not the final result. See
[`week5_live_smoke_reconciliation_2026-12-12.md`](week5_live_smoke_reconciliation_2026-12-12.md).
Current test counts are 50 focused tests and 143 full-suite tests, all passing
on 2026-12-12.

### Redistribution gate

The dataset is **not cleared for external redistribution as a whole**. The
three BDPM records may be covered by the open license only if each extract is
within scope and the required source/update-date attribution is preserved.
ANSM reuse is scope-limited and may require prior written authorization. For
the 127 records from DzairPharma, ANPP, DailyMed, and MIPH, reuse permission
was not established in this audit. This rights count is independent of the
publication/version metadata counts above. A populated `terms_checked` value
documents review status; it is not a license or permission grant. Do not mark
the repository cleared until applicable terms or written permissions are
recorded.

## Remaining actions

1. Confirm reuse scope with the project supervisor/legal contact before
   redistribution, especially for Case 2 and Case 3 sources. Metadata
   verification does not imply reuse permission.
2. Resolve the two known ANPP brand/document mismatches (`IBUPRANE` → GELFEN,
   `CYCLADOL` → PAINOXAM) with the dataset owner, or keep the mismatch notes
   visible in every downstream answer.
3. Have a qualified human reviewer resolve the outstanding clinical triple
   review item; the metadata pass does not change clinical-review status.
4. Re-run the live smoke only when a Groq key is available; the authoritative
   2026-12-10 run remains the latest live evidence.
5. Re-check these source pages before external redistribution; publication
   dates and version labels can change.
