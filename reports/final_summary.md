# Final summary — audit & fixes (2026-12-14)

Baseline: commit `83fa55a` · Spec: `CDC_Projet_2_Pharmeazor_v2 (1).pdf`
Full evidence: `docs/audit.md` · Blockers: `docs/open_questions.md`

## Result

- **Tests: 246 passed, OK** (`python -m unittest discover -s tests`).
  Baseline was 214 tests with 2 missing-index errors.
- **36 new adversarial questions** run and manually annotated
  (`reports/new_manual_tests.csv`): 35 checker PASS; the single FAIL is a
  formatting artefact (`7,5MG` vs `7,5 mg`, manual PASS). Six partial
  results are recorded honestly (N06, N11, N19, N23, N25, N31, N32).
- **14 source conflicts** annotated and verbatim-verified
  (`data/conflicts_curated.csv`, `reports/source_conflicts_curated.json`),
  flagged in pipeline answers and in the UI. Previously reported: 0.

## What was fixed (before → after)

1. **Citation guard (safety-critical):** a number anywhere in a file could
   "verify" a dose claim → number+unit must now occur in the same anchor
   sentence with ≥50% content overlap. (`src/verify/citations.py`)
2. **Wrong-drug dose on misspelling:** `amllodipine` returned bisoprolol's
   posology → posology extractor now skips documents not about the asked
   medicine, strips headings/bullets (no more `Réponse courte: 4.2.`),
   prefers max-dose+per-day lines, penalises unasked combinations.
3. **Crash:** bisoprolol adverse-effects question raised `RuntimeError` →
   degrades gracefully to the blocked/unavailable path (extraction root
   cause still open, no fabricated effects).
4. **Nomenclature:** brands/forms/dosages were silently lost (DCI column
   reused as brand) → `Remarques` parsed exactly as written; all listed
   strengths kept; 3 divergent rows preserved via auditable overrides;
   graph validator green again without editing triples.
5. **Conflicts:** 0 reported → 14 curated (5 dose ceilings, paracetamol
   product/internal inconsistencies, 6 ATC codes, 2 indication-scope),
   every passage verified verbatim, selected source never less
   authoritative than flagged; shown in UI + appended to answers.
6. **ATC/brand questions:** local deterministic extractors added
   (ATC lines; brand→DCI via RCP §1.2, value-first), so they no longer
   depend on Groq availability or return glossary dumps.
7. **Vector index:** rebuilt locally (3,643 chunks × 384d, FAISS
   `IndexFlatIP`); README corrected — it is gitignored, not checked in.
8. **README:** stale counts corrected (3,643 chunks not 3,982; 148 merged
   triples not 143; 90 P2 rows not 89).
9. **UI (`app/app.py`):** exact-passage expanders per source, source-
   disagreement panel (retained vs flagged, priority order shown),
   one-click 30-question evaluation runner with progress and CSV download.

## Verified counts

132 provenance rows · 127 clean docs · 2 rejected · 3,643 chunks ·
40 nomenclature rows · triples 318/90/8/49/148 (template/P2/P3/P4/merged) ·
14 curated conflicts (14/14 verified) · 561 cached LLM responses.

## Not verified / still open

- Live Groq generation: linkage verified with an invalid key (Groq
  answered `401 invalid_api_key`, surfaced cleanly; agent planner tested
  the same way with offline fallback). A valid key is the owner's step:
  `GROQ_API_KEY=...` in a local `.env`, restart app — no code change.
- All 14 conflict resolutions await pharmacist validation; source reuse
  rights (ANPP/DailyMed/DzairPharma/ANSM) unconfirmed.
- `data/vector_db/` commit-vs-rebuild decision; optional cleanup of the
  8 stray duplicate files at the `text_clean` root (now excluded from
  the index). Details: `docs/open_questions.md`.

No existing test was weakened, skipped or deleted. `data/raw/` and
`data/text/` untouched. No secrets committed; no history rewritten.
