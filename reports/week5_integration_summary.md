# Week 5 Integration Summary

Date: 2026-12-09

## Deliverables

- **Person 1 - citations:** Generated claim sentences must match a complete
  cited source sentence after case/punctuation normalization. The pipeline
  corrects missing or mismatched citations only when an exact matching excerpt
  exists; otherwise it blocks the draft and exposes the claims in the execution
  trace/UI. This conservative policy can block valid paraphrases and is not a
  general semantic entailment model.
- **Person 2 - version/conflict handling:** Source priority, conflict
  detection, deterministic precedence guidance, and dated manual-review
  handling are present. Provenance now has `published_on` and `source_version`
  fields; conflict ordering uses verified publication dates and never
  `collected_on`. The refreshed report shows 134 registered sources and zero
  verified `published_on` dates or official `source_version` labels. None were
  guessed; those metadata values still require source-by-source review.
- **Person 3 - execution trace:** The app displays retrieved documents,
  graph findings/triples, pipeline steps, tool calls, and citation status.
- **Person 4 - real tool:** The dose unit checker is available in the UI and
  RAG conversion path, with structured input/output/status logging and
  fallback handling.
- **Person 5 - integration:** Added deterministic end-to-end coverage for
  sample questions Q01 (direct retrieval), Q09 (graph interaction), and Q16
  (out-of-scope refusal), plus empty-source, unsupported-claim, and
  dose-conversion cases. Added an opt-in live smoke script; it was not run here.

## Verification

Focused integration and regression command:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_week5_integration tests.test_citation_guard tests.test_rag_pipeline tests.test_conflicts tests.test_dose_checker
```

Result: 48 tests passed.

Full test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

Result: 109 tests passed. Local integration tests stub model generation and
retrieval; live LLM/API evaluation is only available through the opt-in smoke
script and was not run here.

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
