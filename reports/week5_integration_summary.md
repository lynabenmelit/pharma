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
  existing text path/hash corrected. Of 133 records, 130 local snapshots have
  verified hashes; 3 have no local text or raw snapshot. No official
  `published_on` dates or `source_version` labels are verified yet, so those
  fields remain blank pending source-by-source verification.
- **Person 3 - execution trace:** The app displays retrieved documents,
  graph findings/triples, pipeline steps, tool calls, and citation status.
- **Person 4 - real tool:** The dose unit checker is available in the UI and
  RAG conversion path, with structured input/output/status logging and
  fallback handling.
- **Person 5 - integration:** Added deterministic end-to-end coverage for
  sample questions Q01 (direct retrieval), Q09 (graph interaction), and Q16
  (out-of-scope refusal), plus empty-source, unsupported-claim, and
  dose-conversion cases. The ANSM class-level NSAID/ACE-inhibitor precaution
  is now in the graph, and the smoke classifies a deterministic graph finding
  as a pass even when an unsupported model draft is blocked. Exact claims are
  checked against the complete local text of retrieved sources, including
  line-wrapped sentences.

## Verification

Focused integration and regression command:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_week5_integration tests.test_citation_guard tests.test_rag_pipeline tests.test_conflicts tests.test_dose_checker
```

Result: 52 tests passed.

Full test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

Result: 116 tests passed. Local integration tests stub model generation and
retrieval. `reports/week5_live_smoke.json` is retained as the historical
pre-fix run. A post-fix live run on 2026-12-10 is recorded in
`reports/week5_live_smoke_postfix_2026-12-10.json`:

- Q01 remained blocked: 0 of 6 generated claims matched cited source text.
- Q09's smoke status was `passed` because the graph produced a deterministic
  finding. Its model draft was still blocked as unsupported (0 of 1 claims
  supported), so this is not a fully verified natural-language answer.
- Q16 was refused as expected.

The live command exited with status 1 because Q01 remained blocked. The run
confirms that unsupported model claims are still stopped; it is not an
all-green smoke result.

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
