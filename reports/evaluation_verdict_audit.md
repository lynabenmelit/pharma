# Automatic verdict audit

## Existing 30-question rerun

`tests/results_rerun_30.csv` contains 270 answers: 30 questions, 3 retrieval
modes, and 3 runs per question and mode. Its automatic verdicts are:

| Mode | Answers | Correct | Partial | Wrong |
|---|---:|---:|---:|---:|
| BM25 | 90 | 31 | 59 | 0 |
| Semantic | 90 | 27 | 63 | 0 |
| Hybrid | 90 | 26 | 64 | 0 |
| **Total** | **270** | **84** | **186** | **0** |

These are rubric-matching results, not a human assessment of answer quality.
These saved verdicts were generated with the earlier normalized-substring
matcher. The current grader uses normalized phrase boundaries, protects
numeric values from decimal/number substring matches, and checks expected safety
values for refusal questions in addition to the refusal marker. Existing CSV
verdicts have not been recalculated, so these historical totals should not be
compared directly with results from the updated grader.

### Automatic missing-fact indicators

The following checks count the expected-value strings omitted from historical
partial rows using the earlier substring-matching rubric. The source column is
a filename-level signal from the saved evaluation rows; it does not prove that
the retrieved passages contained the needed fact.

| Mode | Partial answers | Omitted expected-value instances | Mean omitted per partial | All expected source titles retrieved | At least one expected source title missing |
|---|---:|---:|---:|---:|---:|
| BM25 | 59 | 93 | 1.58 | 50 | 9 |
| Semantic | 63 | 109 | 1.73 | 24 | 39 |
| Hybrid | 64 | 97 | 1.52 | 46 | 18 |

Most frequent omitted expected values (counts are answer rows, including
repeated runs):

| Mode | Most frequent omissions |
|---|---|
| BM25 | `précautions d'emploi` (9); `insuffisance rénale` (6); `contre-indication` (6) |
| Semantic | `insuffisance rénale` (10); `précautions d'emploi` (9); `contre-indication` (6) |
| Hybrid | `précautions d'emploi` (9); `insuffisance rénale` (9); `5 mg` (6); `contre-indication` (6) |

These are measurable missing-string/source indicators, not verified root
causes. Synonyms can be counted as missing, and a retrieved source title does
not guarantee the relevant passage was in the model context. Human review is
still needed to distinguish rubric strictness, answer omissions, and retrieval
failures.

The separate refusal regression in
`tests/results_refusal_regression_20261201.csv` records 36/36 expected
refusals. It does not explain the 186 partial answer verdicts.

## Manual review sample

`tests/prepare_answer_review_sample.py` selects 10 questions with coverage of
all 9 question categories, then selects one saved run per question in each
mode. This gives 30 answers, 10 per mode, with the same questions represented
across modes. The sample is reproducible with seed `20261205`; existing review
work is never overwritten.

Generate the sheet:

```powershell
.\.venv\Scripts\python.exe tests\prepare_answer_review_sample.py
```

For each row, a reviewer should enter `correct`, `partial`, or `wrong` in
`human_verdict`, then fill in the reviewer, date, and notes. Record missing
facts in `human_missing_values`; do not infer them from the automatic verdict.
After review, calculate agreement with:

```powershell
.\.venv\Scripts\python.exe tests\prepare_answer_review_sample.py --summarize
```

These are the instructions for completing a newly generated sample. The
current checked-in `reports/answer_verdict_manual_review_sample.csv` has all
30 rows completed with a human verdict, reviewer, review date, and notes. It
records 14 `correct` and 16 `partial` verdicts, with no `wrong` verdicts. The
automatic and human verdicts agree on 25/30 rows (83.3%); the five
disagreements are all automatic `partial` to human `correct`. This is a
completed review of the 30-answer sample, not a review of all 270 answers.


## Manual Audit Summary (30-Answer Sample & Partial Cause Breakdown)

### Explanation of 186 / 270 Partial Answers
The historical count of **186 / 270** automatic `partial` verdicts reflects a combination of:
1. **Strict substring rubric behavior:** the earlier `tests/run_eval.py` scorer assigned `partial` whenever at least one—but not all—expected strings matched as normalized substrings in `llm_answer` (leaving `0` `wrong` verdicts in `results_rerun_30.csv`). Valid clinical phrasing that differed from an exact rubric string (e.g., phrasing equivalents without exact literal tokens) could be penalized as `partial`, while numeric substrings could also be credited incorrectly.
2. **Corpus gaps and retrieval misses:** Some reference facts (such as specific pediatric dosing thresholds or unrecorded drug-pair interactions in local files) are absent from the local corpus, while in other runs retrieval surfaces non-target or incomplete passages.

### Automatic Verdicts per Mode (Out of 90 Runs Each)

| Mode | Total Runs | Correctes | Partielles | Fausses | Refus |
|---|---:|---:|---:|---:|---:|
| BM25 | 90 | 31 | 59 | 0 | 0 |
| Sémantique | 90 | 27 | 63 | 0 | 0 |
| Hybride | 90 | 26 | 64 | 0 | 0 |
| **Total** | **270** | **84** | **186** | **0** | **0** |

### Manual vs. Automatic Comparison (30 Re-Read Answers: 10 per Mode)
* **Sample reviewed:** 30 answers (10 `bm25`, 10 `semantic`, 10 `hybrid`)
* **Agreement rate (manual vs. automatic):** **25 / 30 (83.3%)**
* **Auto -> Human transitions:** {('partial', 'correct'): 5, ('partial', 'partial'): 16, ('correct', 'correct'): 9}
* **Human verdicts by mode:** {('bm25', 'correct'): 6, ('semantic', 'partial'): 7, ('hybrid', 'correct'): 5, ('bm25', 'partial'): 4, ('hybrid', 'partial'): 5, ('semantic', 'correct'): 3}

### Breakdown of Partial-Answer Causes (Among Human `partial` Verdicts)
* **Missing corpus fact (`missing_corpus_fact`):** 9
* **Retrieval miss (`retrieval_miss`):** 4
* **Incomplete rubric / omitted clinical detail (`incomplete_rubric`):** 2
* **Strict substring rubric mismatch (`strict_substring_rubric`):** 1
