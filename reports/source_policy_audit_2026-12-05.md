# Source policy check (2026-12-05)

This is a dated desk check of public source pages, not legal advice, a
per-document collection log, or proof that this project's collection or reuse
is authorized. URLs and findings are recorded here, but the pages and
`robots.txt` responses have not been archived as snapshots. Crawler rules and
privacy notices are not reuse licenses.

## Findings

| Source | Public page checked | Finding on 2026-12-05 | Project status |
|---|---|---|---|
| ANPP | [RCP portal](https://rcp.anpp.dz/) and [robots.txt](https://rcp.anpp.dz/robots.txt) | The portal displays “© 2025 RCP. All Rights Reserved.” The wildcard crawler rule did not disallow paths. No content-reuse license was located in this check. | Reuse permission remains unverified; request written clarification before redistribution. |
| DzairPharma | [Privacy policy](https://www.dzair-pharma.net/privacy), [robots.txt](https://www.dzair-pharma.net/robots.txt) | The privacy policy concerns personal data, not reuse of medicine content. The crawler file allows `/`, disallows `/admin`, `/api/`, and `/diff`, and blocks several named AI crawlers. Previously tested `/terms` and `/mentions-legales` paths returned 404. | Reuse permission remains unverified; do not treat robots permission as a content license. |
| DailyMed | [Terms page](https://dailymed.nlm.nih.gov/legal/terms-of-use), [robots.txt](https://dailymed.nlm.nih.gov/robots.txt) | The terms URL redirected to the DailyMed index during retrieval; the robots URL also did not return a robots document. DailyMed describes its public labeling database, but the applicable reuse terms for the collected label documents were not established here. | Terms and document-level rights remain unverified. |
| ANSM | [Legal notice](https://ansm.sante.fr/page/impression/1), [robots.txt](https://ansm.sante.fr/robots.txt) | The official notice states that reproduction, translation, or other use of ANSM website information for purposes other than personal, educational, or non-commercial use requires prior written formal authorization. The notice also refers to public-information reuse rules and source/date attribution. The wildcard crawler rule was `Allow: /`. | The project may be educational, but the exact scope and redistribution of the thesaurus need confirmation against the notice; do not claim blanket permission. |
| Public medicines database (BDPM) | [Download and license terms](https://base-donnees-publique.medicaments.gouv.fr/telechargement), [robots.txt](https://base-donnees-publique.medicaments.gouv.fr/robots.txt) | The official download page offers a free open-license reuse: reproduce, distribute, redistribute, and exploit the data, provided they are not altered or misrepresented, the source and its update date are stated, and reuse does not imply official endorsement. The page links to the full Licence Ouverte. The wildcard crawler rule was `Allow: /`. | Explicit reuse terms found for BDPM downloadable data. Verify that every reused extract cites the source and the actual BDPM update date; this does not establish rights for other source documents. |
| MIPH / national nomenclature | [MIPH legal texts](https://www.miph.gov.dz/fr/textes-juridiques/lois-et-ordonnances-0/), [robots.txt](https://www.miph.gov.dz/robots.txt) | The checked page lists legal texts and notes personal-data protection for forms; no content-reuse license was identified. The wildcard crawler rule did not disallow paths. | Reuse permission remains unverified; public accessibility is not a license. |

## Limits and actions still needed

- The source-policy cases `1`, `2`, and `3` remain unclassified because their
  definitions were not provided.
- `terms_checked` remains blank in the 119 provenance rows. This page-level
  review must not be mistaken for a check attached to every collected
  document.
- The owner-reported manual collection method is still a retrospective,
  source-level statement, not a per-document log. It does not repair missing
  URLs, dates, hashes, or reviewer records.
- Preserve the BDPM source and update date wherever its data are redistributed.
  Confirm that the actual downloaded version date is present before claiming
  compliance.
- For ANPP, DzairPharma, DailyMed, ANSM, and MIPH, obtain or archive applicable
  terms and clarify reuse/redistribution rights with the publisher or the
  project's legal/supervising contact before external release.
- Archive dated copies of the applicable terms and crawler rules, and record
  the reviewer and per-document method in provenance. Do not assign missing
  source-policy case labels until the professor defines them.

## Graph comparison scope

This source check does not change the production graph or the comparison
dataset. The existing benchmark has three questions and no multi-hop paths.
Although the ANSM thesaurus lists five potassium-sparing diuretics in one
class-level interaction passage, using that single rule to manufacture five
“independent” multi-hop cases would overstate the evidence. A valid ten-question
evaluation still needs a defined protocol, additional independent
source-backed cases, and domain review; the current three-question report
remains an explicitly limited pilot.
