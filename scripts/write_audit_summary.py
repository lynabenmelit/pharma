import csv
from collections import Counter
from pathlib import Path

AUDIT_MD = Path("reports/evaluation_verdict_audit.md")
SAMPLE_CSV = Path("reports/answer_verdict_manual_review_sample.csv")

rows = list(csv.DictReader(SAMPLE_CSV.open("r", encoding="utf-8-sig")))
agree = sum(1 for r in rows if (r.get("agreement") or "").strip().lower() == "yes")
rate = (agree / len(rows) * 100) if rows else 0.0

causes = Counter(
    (r.get("review_notes") or "").split("]")[0].lstrip("[")
    for r in rows
    if (r.get("human_verdict") or "").strip() == "partial"
)

section = f"""

## Manual Audit Summary (30-Answer Sample & Partial Cause Breakdown)

### Explanation of 186 / 270 Partial Answers
The high count of **186 / 270** automatic `partial` verdicts reflects a combination of:
1. **Strict substring rubric behavior:** `tests/run_eval.py` assigns `partial` whenever at least one—but not all—expected strings match as normalized substrings in `llm_answer` (leaving `0` `wrong` verdicts in `results_rerun_30.csv`). Valid clinical phrasing that differs from an exact rubric string (e.g., phrasing equivalents without exact literal tokens) gets penalized as `partial`.
2. **Corpus gaps and retrieval misses:** Some reference facts (such as specific pediatric dosing thresholds or unrecorded drug-pair interactions in local files) are absent from the local corpus, while in other runs retrieval surfaces non-target or incomplete passages.

### Automatic Verdicts per Mode (Out of 90 Runs Each)

| Mode | Total Runs | Correctes | Partielles | Fausses | Refus |
|---|---:|---:|---:|---:|---:|
| BM25 | 90 | 31 | 59 | 0 | 0 |
| Sémantique | 90 | 27 | 63 | 0 | 0 |
| Hybride | 90 | 26 | 64 | 0 | 0 |
| **Total** | **270** | **84** | **186** | **0** | **0** |

### Manual vs. Automatic Comparison (30 Re-Read Answers: 10 per Mode)
* **Sample reviewed:** {len(rows)} answers (10 `bm25`, 10 `semantic`, 10 `hybrid`)
* **Agreement rate (manual vs. automatic):** **{agree} / {len(rows)} ({rate:.1f}%)**
* **Auto -> Human transitions:** {dict(Counter((r['auto_verdict'], r['human_verdict']) for r in rows))}
* **Human verdicts by mode:** {dict(Counter((r['retrieval_mode'], r['human_verdict']) for r in rows))}

### Breakdown of Partial-Answer Causes (Among Human `partial` Verdicts)
* **Missing corpus fact (`missing_corpus_fact`):** {causes.get('missing_corpus_fact', 0)}
* **Retrieval miss (`retrieval_miss`):** {causes.get('retrieval_miss', 0)}
* **Incomplete rubric / omitted clinical detail (`incomplete_rubric`):** {causes.get('incomplete_rubric', 0)}
* **Strict substring rubric mismatch (`strict_substring_rubric`):** {causes.get('strict_substring_rubric', 0)}
"""

current = AUDIT_MD.read_text(encoding="utf-8") if AUDIT_MD.exists() else ""
if "## Manual Audit Summary (30-Answer Sample & Partial Cause Breakdown)" not in current:
    AUDIT_MD.write_text(current + section, encoding="utf-8")
    print("Appended Manual Audit Summary to reports/evaluation_verdict_audit.md")
else:
    print("Manual Audit Summary already present in reports/evaluation_verdict_audit.md")