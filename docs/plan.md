# Audit and remediation plan — DawaCheck / Pharmeazor

Reference specification: `C:\Users\UnDeRpiPse\Downloads\CDC_Projet_2_Pharmeazor_v2 (1).pdf`
(8 pages, version November 2026). Repository: `C:\Users\UnDeRpiPse\Documents\LYNA\pharma`
(branch `main`, commit `83fa55a` at the start of the audit).

The specification is the grading reference. README, `reports/` and `docs/` claims are
treated as unverified until independently reproduced.

## Phase 0 — Baseline (no functional changes)

1. Read the specification, README, docs, source code and tests.
2. Record the environment (Python, installed/missing dependencies, API key presence).
3. Run the full unit-test suite and save the exact output.
4. Run the offline retrieval evaluation (BM25 / semantic / hybrid) and the
   provenance / conflict reconciliation scripts.
5. Launch the Streamlit application and check startup, then stop it.
6. Record every observation with file/line/command evidence in `docs/audit.md`.

## Phase 1 — Independent verification

Re-derive, from files rather than reports:

- provenance vs raw/text files (missing files, duplicates, hashes, dates, terms);
- clean-document and rejected-document counts;
- chunk corpus count, size and metadata consistency;
- graph coverage, quote support and relation validity against the sources;
- 30-question set completeness and whether the README numbers are true;
- normalizer behaviour on the 40-name table required by the specification;
- citation and number-verification behaviour, including negative cases;
- source reconciliation (≥10 real disagreements required);
- UI conformance to the imposed answer format and refusal rules;
- portability (absolute paths, OS assumptions, ignored required artifacts,
  README instructions vs actual behaviour).

## Phase 2 — Adversarial testing

Write at least 30 new questions outside `tests/test_questions.json`, covering:

- direct fact questions (form, strength, DCI, indication, contraindication);
- multi-source and interaction questions;
- patient-context questions (age, weight, pregnancy, renal);
- equivalents and stock-out;
- brand names, typos, ambiguous/look-alike names;
- unknown medicines, out-of-scope and personal-advice requests in FR/AR/EN;
- source-disagreement cases.

Check each answer by hand against the cited source passage. Classify every problem
as safety-critical / wrong / incomplete / cosmetic. Save to
`reports/new_manual_tests.csv`.

## Phase 3 — Fix in severity order

1. Safety-critical: unsourced or fabricated facts, number checks, refusal gaps,
   missing "not found" wording, wrong interaction levels.
2. Missing required features: rubric extraction measurement, ≥10 annotated
   source disagreements, 40-name normalization table, 30-question UI runner.
3. Missing measurements required by the specification.
4. Reliability and repository hygiene.

For each fix: failing test first when feasible, implement, run the whole suite,
record before/after numbers, and make one small commit with a clear message.
Never edit `data/raw/` or `data/text/`, never commit secrets, never rewrite
history, never weaken tests, never invent medical data.

## Phase 4 — Final verification

Re-run all tests, the retrieval evaluation, the 30-question evaluation (cache
where possible), and the new manual set. Fix regressions. Update README so every
statement is true. Write `reports/final_summary.md` with before/after metrics,
commit list, API-call count, residual risks and unverifiable claims.

## Blockers

Anything that needs a human decision (missing source, ambiguous medical meaning,
licence question, missing API key) is recorded in `docs/open_questions.md` — never
guessed.
