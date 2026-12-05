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
For answer questions, `tests/run_eval.py` normalizes each expected value and
checks whether that string occurs in the generated answer; it labels an answer
`partial` when at least one, but not all, expected strings occur. Refusal
questions use a separate phrase-marker check. Thus a partial can indicate
missing content, a strict wording mismatch, or an incomplete expected-value
rubric. The count alone cannot distinguish those causes or prove retrieval
failed.

### Automatic missing-fact indicators

The following checks reuse the same normalized expected-value matching as the
grader and count how many required values each partial answer omitted. The
source column is a filename-level signal from the saved evaluation rows; it
does not prove that the retrieved passages contained the needed fact.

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

The sheet is a review instrument, not evidence that a human review has already
occurred. No manual verdicts or agreement rates are reported until a reviewer
fills it in.
