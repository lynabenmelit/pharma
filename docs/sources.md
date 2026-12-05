# Source collection and terms audit

This is an inventory of evidence currently present in the repository, not a
legal assessment or a claim that collection or reuse is authorized. A
`robots.txt` file describes crawler access rules; it is not a reuse license.

No dated copies of source terms, licenses, or `robots.txt` files are currently
checked in. A dated online desk check was completed on 2026-12-05 and recorded
in `reports/source_policy_audit_2026-12-05.md`; it is not a snapshot archive or
a per-document review. The `terms_checked` field is blank in all 119 rows of
`data/provenance.csv`.

The dataset owner reported on 2026-12-05 that collection was manual across the
source set. This is a retrospective, source-level attestation; the method is
not recorded per document in `data/provenance.csv`, and no reviewer or
collection log is attached. It does not resolve the 14 files without
provenance rows described below.

The requested source-policy cases 1, 2, and 3 have not been assigned: their
definitions were not available, so no case label is inferred.

| Source | Provenance rows / accepted documents | Collection method reported | Online terms/crawler check | Case | Status |
|---|---:|---|---|---|---|
| ANPP | 18 / 18 | Manual; owner-reported 2026-12-05, not recorded per document | Portal copyright notice; wildcard crawler rule allows paths; no reuse license located | Unclassified | Reuse permission unverified |
| DzairPharma | 52 / 53 | Manual; owner-reported 2026-12-05, not recorded per document | Privacy policy is not a reuse license; crawler file allows `/` but restricts some paths and named bots; tested `/terms` and `/mentions-legales` returned 404 | Unclassified | Reuse permission unverified |
| DailyMed | 35 / 39 | Manual; owner-reported 2026-12-05, not recorded per document | Terms URL and `robots.txt` did not yield their contents during retrieval | Unclassified | Terms and document-level rights unverified |
| ANSM | 2 / 2 | Manual; owner-reported 2026-12-05, not recorded per document | Official notice sets prior written authorization for uses outside personal, educational, or non-commercial purposes; attribution/update-date rules also referenced | Unclassified | Confirm educational scope and redistribution; no blanket permission claimed |
| Public medicines database | 3 / 3 | Manual; owner-reported 2026-12-05, not recorded per document | Download page publishes open-license reuse terms requiring source/update-date attribution, no alteration or misrepresentation, and no implied endorsement | Unclassified | Explicit terms found for BDPM downloadable data; verify the version date in reused outputs |
| MIPH / nomenclature | 9 / 12 | Manual; owner-reported 2026-12-05, not recorded per document | Legal-text page checked; no reuse license located; wildcard crawler rule did not disallow paths | Unclassified | Reuse permission unverified |

The dated source-by-source URLs, findings, and limitations are in
`reports/source_policy_audit_2026-12-05.md`. Public crawler rules describe
access for bots and do not establish content-reuse rights. The online desk
check is not archived source evidence, and it does not fill the blank
per-document `terms_checked` fields.

The per-document URL, raw path, date, and SHA-256 fields that do exist remain
in `data/provenance.csv`. Missing details have not been inferred from file
names or file modification times. In particular, the preparation pipeline can
fall back to an input file's modification time when source-date metadata is
absent, so `data/clean_docs.csv` dates are not by themselves proof of
collection dates.

## Reconciliation still required

The current reconciliation in `reports/provenance_reconciliation.json` lists
12 accepted documents without matching provenance rows, 2 cleaned text files
without accepted-document rows, and 3 provenance entries without accepted
documents. The latter point to missing source files. The first two gaps are 14
corpus files without a matching provenance row, but only 12 of those are
accepted documents; the other 2 are unregistered cleaned text files:
`anpp_diclofénac.txt` and `dzairpharma_ceftriaxone.txt`.
One DailyMed text path is shared by two provenance rows with the same URL,
raw path, and hash but different recorded dates (2026-11-15 and 2026-11-17);
neither date has been selected as authoritative. The two path issues were
addressed from existing records and files: one missing path was filled and one
mismatched path was corrected. These corrections do not fill the remaining
provenance gaps. The 12 accepted documents missing provenance are listed in
`reports/provenance_reconciliation.json` under `accepted_without_provenance`.
The owner's manual-collection statement does not supply their source URLs,
dates, or a per-document audit trail.

Before marking a source reviewed, record the collection method and reviewer,
archive dated copies of applicable terms and crawler rules, and assess reuse
permission separately. Keep the source URL and retrieval date for each
document; leave unknown values explicitly unresolved rather than estimating
them.
