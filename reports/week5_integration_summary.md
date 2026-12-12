# Week 5 Integration Summary

Date: 2026-12-10

## Deliverables

- **Person 1 - citations:** Generated claim sentences must match a complete
  cited source sentence after case/punctuation normalization. Verification
  checks the retrieved excerpt and, when available, the full local text file
  for that retrieved source. Unmatched claims remain blocked and visible in the
  execution trace/UI; this is not a semantic entailment model.
- **Person 2 - version/conflict handling:** Source priority, conflict
  detection, deterministic precedence guidance, and dated manual-review
  handling are present. Provenance now has `published_on` and `source_version`
  fields; conflict ordering uses verified publication dates and never
  `collected_on`.

  The 2026-12-12 verification pass filled **all 132 rows**: 0 missing
  `published_on` and 0 missing `source_version` (previously 85 and 67
  respectively; only 47 rows had both). Every row was checked against its live
  source; the per-row evidence is in
  `reports/source_metadata_verification_2026-12-12.csv`, with the summary in
  `reports/source_metadata_verification_summary_2026-12-12.md`. All 40
  DailyMed rows were rechecked through the SPL history API; 39 matched and
  `dailymed_céfixime` was updated to the live `Dec 03, 2026` / `SPL version
  15` entry. The older 2026-12-10 DailyMed sheet is historical.

  `reports/provenance_reconciliation.json` now reports 132 provenance rows,
  127 unique document names, 127 accepted clean documents, and 2 rejected
  duplicate texts. There are 0 accepted documents without provenance, 0
  provenance rows without an accepted document, 0 accepted documents without
  clean text, and 0 clean-text files without an accepted row. Five
  intentionally duplicated provenance paths remain and are documented in
  `remarks`: DailyMed paracetamol (one SETID), BIPROTENS/bisoprolol,
  ARICLARE/clarithromycin 500 mg, CLARIDAR/clarithromycin 250 mg, and the two
  ceftriaxone rows. The previous 133-record/hash-coverage tally and the
  four-missing-document count are stale and are not repeated.

  68 URLs were corrected: 53 DzairPharma product URLs that had drifted to
  other products, 12 MIPH rows now pointing at the December 2025 workbook,
  and 3 ANPP rows. The saved CARDENSIEL label (previously Exforge) and the
  cotrimoxazole tablet (previously 400/80 mg instead of the named 200/40/5 ml
  suspension) were replaced with the correct live documents, and their text
  and hashes were regenerated. The DzairPharma mapping is recorded in
  `reports/dzair_url_resolution_2026-12-12.csv`.
- **Person 3 - execution trace:** The app displays retrieved documents,
  graph findings/triples, pipeline steps, tool calls, and citation status.
- **Person 4 - real tool:** The dose unit checker is available in the UI and
  RAG conversion path, with structured input/output/status logging and
  fallback handling.
- **Person 5 - integration:** Added deterministic end-to-end coverage for
  sample questions Q01 (direct retrieval), Q09 (graph interaction), and Q16
  (out-of-scope refusal), plus empty-source, unsupported-claim, and
  dose-conversion cases. The ANSM class-level NSAID/ACE-inhibitor precaution
  is in the graph. A deterministic graph fallback is marked as passed only
  after its interaction relation, source passage, and citations are verified;
  a blocked model draft is retained separately in the trace. Exact claims are
  checked against the complete local text of retrieved sources, including
  line-wrapped sentences. Form-and-dosage questions return every matching
  exact product sentence from retrieved sources, and the live smoke checks
  that direct answers contain all listed expected values.

## Verification

Focused integration and regression command:

```powershell
python -m unittest tests.test_week5_integration tests.test_rag_pipeline tests.test_citation_guard
```

Result: 50 tests passed (re-run 2026-12-12).

Full test suite:

```powershell
python -m unittest discover -s tests -p "test_*.py"
```

Result: 143 tests passed (re-run 2026-12-12). Local integration tests stub model
generation and retrieval. `reports/week5_live_smoke.json` is retained as the
historical pre-fix run, and the non-timestamped
`reports/week5_live_smoke_postfix_2026-12-10.json` is an intermediate run in
which Q01 was still blocked. The authoritative post-fix run is
`reports/week5_live_smoke_postfix_2026-12-10_144702.json` (Q01, Q09, Q16 all
as expected); the sequence is documented in
`reports/week5_live_smoke_reconciliation_2026-12-12.md`:

- Q01 passed with both 7.5 mg and 15 mg tablet products; both emitted source
  sentences were verified against their citations. The corpus does not support
  the additional suspension and suppository forms named in the test question's
  broader expected answer, so the run does not claim those forms.
- Q09 passed with a verified deterministic graph answer for the class-level
  ibuprofen + ramipril (AINS + IEC) precaution. The exact ANSM passage and
  graph path were verified; the rejected model draft remains recorded
  separately. The answer limits its claim to the class-level precaution and
  renal-function monitoring stated in that passage; it does not assert the
  benchmark's additional acute renal-failure risk claim, which this matched
  passage does not support.
- Q16 was refused as expected.

The live command exited with status 0. Direct-question smoke results now fail
when any listed expected value is missing; a green result still does not imply
that claims absent from the local corpus have been verified.

## Demo

Run the app locally:

```powershell
python -m streamlit run app\app.py
```

For an explicitly opted-in live run of the sample questions:

```powershell
python tests\run_week5_smoke.py --live --question-ids Q01 Q09 Q16
```

This sends the selected questions and retrieved local excerpts to Groq. It
keeps response caching in a temporary directory and never records API keys.

Try a documented medicine question and inspect **Execution trace** for source
citations and retrieval steps. Ask an interaction question to inspect graph
findings/triples. Use the dose unit checker to confirm its input, converted
value, and status are logged. An answer with an omitted or removed citation is
flagged for review in the citation verification panel.
