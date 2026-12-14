# Open questions — decisions requiring a human

These items block or qualify claims in `docs/audit.md` and
`reports/final_summary.md`. Nothing below was silently decided by the audit.

## Pharmacist validation (clinical)

1. **14 curated conflicts are AI-annotated, `pending_pharmacist_review`.**
   `data/conflicts_curated.csv` C01–C14: a pharmacist must confirm each
   resolution (retained vs flagged source), especially the ANPP-vs-DailyMed
   dose ceilings (amlodipine, bisoprolol, diclofenac, metronidazole) and the
   Rynza internal inconsistency (C06: "4 gélules par jour" vs the explicit
   "3 g par jour" limit in the same RCP — conservative 3 g retained).
2. **Paracetamol+codeine has three ATC values in the corpus**: BDPM
   `N02AJ06` (retained, C09), DzairPharma `N02BE01`, and the nomenclature
   workbook `N02AA59`. Which does the project present as authoritative?
3. **Cotrimoxazole ATC**: nomenclature `J01EE01` vs DzairPharma `J01EC01`
   (already noted in the workbook itself: "à vérifier OMS"). Confirm.

## Legal / source terms

4. Reuse/redistribution permission is **not established** for ANPP,
   DailyMed, DzairPharma or MIPH content in this repository; ANSM requires
   prior written authorization beyond personal/educational use. BDPM has an
   open licence with attribution conditions. A human must confirm the
   project's basis for committing these snapshots before any public release.
   (See `reports/source_policy_audit_2026-12-10.md`.)

## Reproducibility

5. **`data/vector_db/` is gitignored.** Commit the built artifacts
   (3,643 × 384 FAISS index) or accept rebuild-on-clone
   (`python src/search/build_faiss_index.py`, ~7 min)? Until decided, a
   fresh clone cannot run semantic/hybrid tests.
6. **Live Groq: linkage verified, valid key is the owner's step.** Tested
   2026-12-14 with an invalid key: Groq answered `401 invalid_api_key`
   and the app surfaced it cleanly; the agent planner behaves the same
   and falls back to standard retrieval offline. **To enable live
   generation:** create `.env` in the project root containing
   `GROQ_API_KEY=<your key>` (never commit it), restart the app. No code
   change needed. Generation quality/API counts remain unverifiable
   until then; the 561-entry cache is not provider evidence.

## Behaviour gaps found by the new tests

7. **Personal-advice refusals (N23, N25) — CLOSED 2026-12-14:**
   prescription requests and possessive pediatric weight→dose questions
   are now explicitly refused; general leaflet questions about children
   remain informational. Regression tests added.
8. **Bisoprolol adverse-effects extraction (N32) — CLOSED 2026-12-14:**
   page-footer pollution of the §4.8 structured rows was the root cause;
   rows now skip page footers/headings and verify. Corpus note: a stray
   duplicate Exforge file at the `text_clean` root was indexed under the
   bisoprolol filename — now excluded at index time (S12); the data
   owner may delete the 8 stray root duplicates listed in the audit.
9. **English posology & adverse effects (N31) — CLOSED 2026-12-14:**
   DailyMed-style dosage and adverse-reaction sections are now extracted
   offline in English with conflicts flagged; no generic-fallback-only
   paths remain for these question types.
10. **Combination-vs-single dose specificity (N06) — CLOSED 2026-12-14:**
    asked-ingredient guards (document head must contain every asked
    combination ingredient) in both the posology ranker and the relevance
    fallback; codéine questions now answer from the codéine document.
