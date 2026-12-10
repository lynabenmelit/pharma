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

## Provenance reconciliation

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

### DailyMed publication/version checks

Five DailyMed records were matched to official SPL records by label title,
labeler, and the local PDF's creation date. The official DailyMed SPL history
service endpoint `/dailymed/services/v2/spls/{SETID}/history.json` reports the
publication date and SPL version below. The local PDF creation date was used
only as corroborating match evidence, not as `collected_on`.

| Provenance record | Official DailyMed record | Published date | Source version |
|---|---|---|---|
| `dailymed_azithromycin_table` | [Precision Dose, setid `3962bc34-8236-4ac1-8ffd-2edbd430c3eb`](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=3962bc34-8236-4ac1-8ffd-2edbd430c3eb) | 2026-04-13 | SPL version 4 |
| `dailymed_cefixime__table` | [Rising Pharma, setid `b5a3c547-3bc7-4856-af9c-1bead294f5d9`](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=b5a3c547-3bc7-4856-af9c-1bead294f5d9) | 2026-04-13 | SPL version 3 |
| `dailymed_céfixime` | [Lupin, setid `6d68dbd9-7d75-4ff1-91db-79ff8ae879ec`](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=6d68dbd9-7d75-4ff1-91db-79ff8ae879ec) | 2025-11-17 | SPL version 14 |
| `dailymed_hydrochlrothiazide25mg` | [Aurobindo, setid `01f1f478-5493-439f-9b99-f4f82023781c`](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=01f1f478-5493-439f-9b99-f4f82023781c) | 2024-06-27 | SPL version 13 |
| `dailymed_meloxicam15mg` | [Aiping, setid `f93806e1-88b8-4bcd-ac29-7642ab4d6cbd`](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=f93806e1-88b8-4bcd-ac29-7642ab4d6cbd) | 2024-06-17 | SPL version 2 |

All 132 `terms_checked` fields carry a 2026-12-10 source-level case label.
This records the source-policy check date; it is not a per-document license
review. The five DailyMed rows above now have verified `published_on` and
`source_version` values; the other 127 rows remain blank because their official
date/version has not been verified. No collection date, local hash, filename,
or file modification time was used as a substitute.

### Redistribution gate

The dataset is **not cleared for external redistribution as a whole**. The
three BDPM records may be covered by the open license only if each extract is
within scope and the required source/update-date attribution is preserved.
ANSM reuse is scope-limited and may require prior written authorization. For
the other 127 provenance records, reuse permission was not established in this
audit. A populated `terms_checked` value documents review status; it is not a
license or permission grant. Do not mark the repository cleared until
applicable terms or written permissions are recorded.

## Remaining actions

1. Confirm the supplied ANPP Biofenac 25/50 mg tablet PDF contents and source
   version, and resolve the current DzairPharma ceftriaxone redirect mismatch.
2. Locate the three missing source files or mark them out of scope with an
   explicit review decision.
3. Resolve the duplicate DailyMed paracetamol collection-date conflict using
   original collection evidence; do not choose a date from the cleaning
   metadata.
4. Verify `published_on` and `source_version` for the remaining 127 rows from
   each official document or source page. Keep them blank until that evidence
   is available.
5. Confirm reuse scope with the project supervisor/legal contact before
   redistribution, especially for Case 2 and Case 3 sources.
