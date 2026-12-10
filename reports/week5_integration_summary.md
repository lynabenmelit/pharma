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
  `collected_on`. The duplicate ANSM index entry was consolidated and its
  existing text path/hash corrected. The current provenance reconciliation
  reports 132 provenance rows and 127 accepted clean documents; four
  provenance rows have no accepted clean-document match, two clean-text files
  have no accepted provenance row, and one normalized DailyMed text path is
  duplicated. The previous 133-record/hash-coverage tally is stale and is not
  repeated because the current reconciliation report does not recalculate
  hash coverage.

  Metadata status is documented in
  `reports/dailymed_metadata_verification_2026-12-10.csv`: all 40 DailyMed
  provenance rows now have verified publication dates and SPL versions; these
  represent 39 unique IDs because the paracetamol row is duplicated. In the
  current provenance CSV, 47 of 132 rows have both metadata fields populated;
  seven non-DailyMed rows among these are not covered by the DailyMed
  verification sheet. Populated fields alone do not establish verification.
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
.\.venv\Scripts\python.exe -m unittest tests.test_week5_integration tests.test_rag_pipeline tests.test_citation_guard
```

Result: 44 tests passed.

Full test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

Result: 122 tests passed. Local integration tests stub model generation and
retrieval. `reports/week5_live_smoke.json` is retained as the historical
pre-fix run. A post-fix live run on 2026-12-10 is recorded in
`reports/week5_live_smoke_postfix_2026-12-10_144702.json`:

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
.\.venv\Scripts\python.exe -m streamlit run app\app.py
```

For an explicitly opted-in live run of the sample questions:

```powershell
.\.venv\Scripts\python.exe tests\run_week5_smoke.py --live --question-ids Q01 Q09 Q16
```

This sends the selected questions and retrieved local excerpts to Groq. It
keeps response caching in a temporary directory and never records API keys.

Try a documented medicine question and inspect **Execution trace** for source
citations and retrieval steps. Ask an interaction question to inspect graph
findings/triples. Use the dose unit checker to confirm its input, converted
value, and status are logged. An answer with an omitted or removed citation is
flagged for review in the citation verification panel.
