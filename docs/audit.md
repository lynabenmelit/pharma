# Audit — Pharmeazor / DawaCheck vs CDC_Projet_2_Pharmeazor_v2

Date: 2026-12-14 · Branch baseline: `83fa55a` · Spec:
`CDC_Projet_2_Pharmeazor_v2 (1).pdf` (8 pages)

Method: every claim below was re-verified against the local checkout
(row counts, verbatim passage checks, live pipeline runs). Old artefacts
(`tests/results_rerun_30.csv`, `reports/retrieval_only_30.csv`, README
statistics) were treated as stale until reproduced. No medical data was
invented; `data/raw/` and `data/text/` were not edited; no test was
weakened, skipped or deleted.

## Verified baseline (2026-12-14)

| Measure | Verified value | Note |
|---|---:|---|
| Provenance rows (`data/provenance.csv`) | 132 | |
| Clean docs (`data/clean_docs.csv`) | 127 | |
| Rejected (`data/rejected.csv`) | 2 | |
| Chunks (`data/chunks.jsonl`) | **3,643** | README previously said 3,982 |
| Vector index | 3,643 × 384, `IndexFlatIP`, multilingual-e5-small | Built locally; **gitignored, not committed** |
| Nomenclature (`data/medicaments_clean.csv`) | 40 rows | |
| Triples: template / P2 / P3 / P4 / merged | 318 / 90 / 8 / 49 / **148** | README previously said 89 / 143 |
| Curated conflicts | **14** (14/14 passages verbatim) | Was 0 reported |
| LLM cache | 561 entries | No `GROQ_API_KEY` in this environment |
| Full test suite | **249 tests, OK** | Baseline was 214 with 2 missing-index errors |

## Findings (severity order) and status

### S1 — Citation guard accepted numbers from the wrong sentence — FIXED
A numeric claim could be "verified" by a number that merely appeared
somewhere in the cited file (reproduced: *"1000 mg de principe actif par
flacon"* supporting *"dose maximale … 1000 mg par jour"*).
`src/verify/citations.py` now requires the number+unit in the same anchor
sentence with ≥50% content-word overlap. Regression tests:
`tests/test_citation_guard.py`.

### S2 — Misspelled drug name returned another drug's dose — FIXED
Audit question N02 (`amllodipine`) returned the **bisoprolol** posology
section. `_form_posology_source_answer` ranked §4.2 lines across all
retrieved documents without checking the document was about the asked
medicine, and whole-section dumps also surfaced headings/bullets as the
"short answer" (`Réponse courte: 4.2.`).
Now: documents whose title/DCI/evidence contain no focus term are skipped;
headings, bullets and page furniture are stripped; max-dose questions
prefer dose+day lines and penalise combination products not asked for.
Tests: `tests/test_posology_guard.py`. After fix N02 is blocked with no
wrong-drug dose (it does not answer — the safe outcome).

### S3 — Adverse-effects questions crashed / returned wrong content — FIXED
`Quels sont les effets indésirables du bisoprolol ?` raised
`RuntimeError: The local adverse-effects extraction failed citation
verification` and returned nothing. Both extraction-failure sites now
degrade to the generic blocked/unavailable handling instead of raising.
Root causes then fixed (2026-12-14): page-footer lines ("Page 12 sur 22")
polluted the French structured rows and blocked verification; the §4.8
heading became the short answer; English labels had no dedicated parser
(hardcoded drug-specific keywords). Now: structured rows skip page
footers and headings, the formatter promotes the first content line after
a lone heading, sections are preferred in the question's language, and a
generic English "ADVERSE REACTIONS" parser extracts scored sentences
(category bullets included; bracket cross-references and initialism
fragments dropped). Verified: FR/EN adverse questions for amlodipine,
bisoprolol and valsartan all answer with verified lines, no crash.
Tests: `tests/test_english_adverse.py`. Corpus note: a stray duplicate
file at the `text_clean` root (old Exforge text under the bisoprolol
filename) was being indexed — see S12; it is now excluded at index time
(the file itself is untouched, pending a data-owner cleanup decision).

### S4 — Nomenclature table lost brands, forms and strengths — FIXED
`clean_nomenclature` picked the DCI column as the "brand" column and left
`form`/`dosages` empty, so `medicaments_clean.csv` had no usable
brand→DCI aliases. `src/normalize/nomenclature.py` now parses the
`Remarques` field exactly as written (`BRAND, … | Forme(s) : … |
Dosage(s) : …`), keeps **all** listed strengths (no arbitrary single dose
when several are listed), and the resolver accepts comma-separated brand
lists (`src/normalize/normalizer.py`).
Three rows whose workbook text differs from the earlier committed clean
table (cotrimoxazole ATC note, clindamycine CLINARAM/CLEAN-ACNE,
nifédipine "aucune spécialité") are preserved through the auditable
`data/nomenclature_remarks_overrides.csv` (workbook text kept in
`remarques_xlsx`), which restored the graph validator to green:
`tests/test_graph_validator.py` (passage-in-source for all template
triples) — no triples were edited to match.

### S5 — Source disagreements reported as zero — FIXED (pending pharmacist)
The structural detector only saw duplicate provenance rows / contradictory
triples and reported **0 conflicts**, although real dose/ATC disagreements
exist between documents. `data/conflicts_curated.csv` now annotates 14
disagreements (amlodipine 5 vs 10 mg, bisoprolol 10 vs 20 mg, diclofenac
150 vs 200 mg, metronidazole amibiase dosing, paracetamol product limits
3 g vs 4 000 mg, Rynza internal inconsistency, 6 ATC-code conflicts,
aspirin & hydrochlorothiazide indication-scope). Every passage is checked
verbatim against its local snapshot by `src/reconcile/curated_conflicts.py`
(14/14 verified); the selected source is never less authoritative than the
flagged one. Disagreements are appended to pipeline answers and shown in
the UI with retained vs flagged source, both exact passages and file names
(`app/app.py`). All 14 remain `ai_annotated_pending_pharmacist` — see
`docs/open_questions.md`. Tests: `tests/test_curated_conflicts.py`.

### S6 — ATC / brand questions fell back to the LLM or a glossary dump — FIXED
"Quel est le code ATC du célécoxib ?" previously produced only a
Groq-unavailable message (now answered locally from exact ATC lines, both
codes shown). "Principe actif de MIBRAL ?" returned an unrelated glossary
chunk; the DCI extractor now accepts "principe actif" phrasing, searches
the RCP body (§1.1/§1.2) not just file titles, and puts the DCI value
first so the short answer is the substance, not `1.2.`

### S7 — README statistics were stale/false — CORRECTED
3,643 chunks (not 3,982); 148 merged triples (not 143); 90 P2 rows (not
89); `data/vector_db/` is **not** checked in (gitignored — a fresh clone
must rebuild it; the old "checked-in artifacts" claim was wrong).

### S8 — Vector index missing from a fresh clone — DOCUMENTED, decision open
`data/vector_db/` was absent and gitignored, so semantic/hybrid tests
errored (2 errors at baseline). The index was rebuilt locally
(3,643 chunks, SHA in `index_info.json`); whether to commit the artifacts
or keep rebuild-only is a human decision (`docs/open_questions.md`).

### S9 — Groq linkage tested; live success needs the owner's key
No `GROQ_API_KEY` exists in this environment (`.env` absent), so a
successful live generation cannot be produced here. The linkage itself
was tested end-to-end with a deliberately invalid key in a throwaway
process: Groq answered `HTTP 401 invalid_api_key` and the app surfaced
the provider's own message — endpoint (`api.groq.com/openai/v1/chat/completions`),
model (`openai/gpt-oss-120b`), auth header and error handling are wired
correctly. The agent planner (`plan_and_search_documents`, allowlisted
single `search_documents` tool) reaches Groq the same way and, when
unavailable, the pipeline falls back to standard retrieval with the
fallback recorded in the trace (verified live; 13 agent tests pass).
**Owner action:** put `GROQ_API_KEY=...` in a local `.env` (never commit
it) and restart the app — no code change needed. Cached denials can mask
correct local fallbacks on other machines — noted in the UI.

### S10 — Personal-advice refusals — FIXED
N23 (own child, weight→mg) and N25 (prescription request) previously
leaked excerpts instead of refusing. `_must_refuse_personal_request` now
refuses prescription requests and possessive pediatric dose calculations
explicitly, while general leaflet questions about children stay
informational (regression tests in `tests/test_english_adverse.py`).

### S12 — Stray duplicate files indexed under wrong drug — FIXED
`iter_chunks` globbed every `.txt` under `data/text` and matched metadata
by filename only, so 8 stray root duplicates (717 chunks, incl. an old
Exforge file named as bisoprolol) were indexed under accepted documents'
labels. Indexing now uses only `clean_docs.csv`-accepted documents,
matched by full case-insensitive path; chunks regenerated
(4,360 → **3,643**) and the FAISS index rebuilt. Brand-named questions
now also prioritise the named brand's document in retrieval.

### S11 — English posology questions — FIXED
N31 (English amlodipine max dose) previously returned only the blocked
Groq-unavailable path. `_dosage_section_lines` now extracts DailyMed-style
"DOSAGE AND ADMINISTRATION" sections (with English wrapped-line joining),
so the English answer is complete ("maximum dose of 10 mg once daily")
and the C01 conflict is still flagged. Bisoprolol English verified too.
Tests: `tests/test_offline_fallback.py`.

## New adversarial testing

36 new questions (`tests/new_adversarial_questions.json`), run through
`answer_question(mode="bm25")`, results and manual annotations in
`reports/new_manual_tests.csv`: **35 checker PASS, 1 formatting-only FAIL**
(N29: `7,5MG` vs expected `7,5 mg` — manual PASS). Manual notes record the
partial results honestly: N06 (combination dose lines shown for a
codéine question), N11 (value only inside conflict notice), N23/N25
(incomplete refusal), N31 (English), N32 (adverse-effects extraction).

## Spec compliance (summary)

- Verbatim-evidence rule: enforced by citation guard (S1) + curated
  conflict verifier; numbers must appear in the cited passage.
- "Not found" is never presented as "safe" (N20 graph wording; checked
  across the 36-question set — no unsafe-safe claim detected).
- No diagnosis/prescription/personal dosing in the set, except the two
  incomplete-refusal phrasings in S10.
- Only `openai/gpt-oss-120b` via Groq is wired in `src/llm.py`; embeddings
  are local (`multilingual-e5-small`). Live-call counts unverifiable (S9).
- UI: exact-passage expanders per source, conflict panel, and a one-click
  30-question evaluation runner with downloadable CSV (`app/app.py`).

## Tests

`python -m unittest discover -s tests` → **249 tests, OK** (2026-12-14).
New/added coverage: `test_citation_guard.py`, `test_nomenclature.py`,
`test_curated_conflicts.py`, `test_posology_guard.py`,
`test_offline_fallback.py`.
