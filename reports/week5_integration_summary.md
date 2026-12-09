# Week 5 Integration Summary

Date: 2026-12-09

## Deliverables

- **Person 1 - citations:** Connected citation enforcement to generated RAG
  answers. The pipeline removes citations that do not match retrieved or graph
  sources, appends available source names when the model omits citations, and
  exposes the verification report in the execution trace and UI. Citation
  matching verifies source identity; it does not prove that a source
  semantically supports every claim, so cited passages still require review.
- **Person 2 - version/conflict handling:** Source priority, conflict
  detection, deterministic precedence guidance, and dated manual-review
  handling are present. Unresolved conflicts remain marked for review rather
  than being silently overwritten. Provenance records collection dates but do
  not consistently provide verified publication/version dates; collection
  dates are not treated as source versions, so ambiguous cases require review.
- **Person 3 - execution trace:** The app displays retrieved documents,
  graph findings/triples, pipeline steps, tool calls, and citation status.
- **Person 4 - real tool:** The dose unit checker is available in the UI and
  RAG conversion path, with structured input/output/status logging and
  fallback handling.
- **Person 5 - integration:** Added deterministic end-to-end coverage for
  sample questions Q01 (direct retrieval), Q09 (graph interaction), and Q16
  (out-of-scope refusal), plus empty-source and dose-conversion cases.

## Verification

Focused integration and regression command:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_week5_integration tests.test_citation_guard tests.test_rag_pipeline tests.test_conflicts tests.test_dose_checker
```

Result: 40 tests passed.

Full test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

Result: 101 tests passed. Integration tests stub model generation and retrieval
to remain deterministic; no live LLM/API answer-quality evaluation was run.

## Demo

Run the app locally:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app\app.py
```

Try a documented medicine question and inspect **Execution trace** for source
citations and retrieval steps. Ask an interaction question to inspect graph
findings/triples. Use the dose unit checker to confirm its input, converted
value, and status are logged. An answer with an omitted or removed citation is
flagged for review in the citation verification panel.
