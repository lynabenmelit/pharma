# Ten-Question Graph Evaluation

## Method and status

The ten-case set and local preflight were validated on 2026-12-10. All ten
questions resolve to graph findings and BM25 retrieval results; five cases
have direct one-triple findings and five have three-triple interaction paths.
The paired LLM answer comparison was run after explicit opt-in. It used the
same BM25 documents for each retrieval-only and graph-augmented pair. The
preflight and full answer rows are recorded in
`reports/graph_vs_retrieval_10_questions_preflight.json` and
`reports/graph_vs_retrieval_10_questions.csv`.

The reproducible runner requires `--live` because it sends retrieved local
excerpts to the configured LLM provider:

```powershell
.\.venv\Scripts\python.exe tests\run_graph_comparison.py --live
```

Without `--live`, it only refreshes the local preflight.

## Observed outputs

| Condition | Cases | Citation-guard blocked | Deterministic graph finding shown |
|---|---:|---:|---:|
| Retrieval only | 10 | 9 | 0 |
| Retrieval plus graph | 10 | 0 | 10 |

These are output-pipeline counts for one run, not a human quality score or
clinical validation. The graph-augmented answer exposed deterministic graph
evidence in every case, while retrieval-only was blocked by the strict
citation guard in nine cases. No claim is made that the graph findings are
clinically complete or that the generated answers are medically correct.
Groq returned HTTP 429 during the run, but retries completed all 20 answers.

## Cases

| ID | Type | Question | BM25 documents | Graph findings | Triples per finding |
|---|---|---|---:|---:|---:|
| G01 | Direct | Contraindications of Aspirine Cardio 100 mg capsules | 4 | 11 | 1 |
| G02 | Direct | Contraindications of Mibral 5 mg capsule | 4 | 5 | 1 |
| G03 | Direct | Contraindications of Cebrex 200 mg capsule | 4 | 5 | 1 |
| G04 | Direct | Contraindications of Flagyl 250mg tablet | 4 | 3 | 1 |
| G05 | Direct | Contraindications of Panadol 1g | 4 | 1 | 1 |
| G06 | Multi-hop | Interaction between Adfen and Enalapril Mylan | 3 | 1 | 3 |
| G07 | Multi-hop | Interaction between Adfen and Everyl | 4 | 1 | 3 |
| G08 | Multi-hop | Interaction between Adfen and Ramipril Beker | 4 | 1 | 3 |
| G09 | Multi-hop | Interaction between Clofenal and Enalapril Mylan | 4 | 1 | 3 |
| G10 | Multi-hop | Interaction between Naprolgic and Ramipril Beker | 4 | 1 | 3 |

The five multi-hop cases traverse ingredient-to-therapeutic-class edges,
one class interaction edge, and the second class-to-ingredient edge. All five
use the same ANSM precaution-of-use relation and source passage. They are
distinct medicine-pair queries, **not five independent interaction rules or
sources**; the result must not be presented as evidence of broader independent
interaction coverage.

## Review limitations

The preflight verifies question resolution, retrieved-document availability,
and graph path shape. The live comparison records generated outputs but does
not assess their clinical correctness. The existing 30-triple manual sample
remains unchanged: one clinical-correctness value is `unclear`, and the
reviewer's clinical qualifications have not been verified. That item requires
qualified human review and cannot be resolved by this automated evaluation.
