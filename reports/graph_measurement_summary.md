# Knowledge Graph Measurement Summary

## Core Metrics
- **Nodes:** 128
- **Directed edges:** 143
- **Merged triples CSV rows:** 143
- **Isolated (orphan) nodes:** 0
- **Edges missing `source_file`:** 0

## Nodes by `entity_type`

| Entity Type | Count |
|---|---:|
| contraindication | 38 |
| medicament | 36 |
| literal | 23 |
| active_ingredient | 11 |
| atc_code | 10 |
| therapeutic_class | 10 |

## Edges by `relation`

| Relation | Count |
|---|---:|
| contraindicated_in | 49 |
| brand_of | 26 |
| belongs_to | 18 |
| has_strength | 18 |
| has_form | 17 |
| has_atc | 10 |
| interacts_with:CI | 3 |
| interacts_with:PE | 1 |
| interacts_with:AD | 1 |

## Review & Retrieval Comparison Status
- **30-triple sample (`reports/graph_triples_manual_review_sample.csv`):** 30 rows; source passage present on 30/30 and quote support recorded `yes` on 30/30.
- **Recorded clinical-correctness values:** 29 yes, 0 no, 1 unclear, 0 blank; reviewer/date fields are present on 30/30 rows. Reviewer qualifications are not established by the CSV, so qualified clinical validation is unverified.
- **Graph vs. BM25 retrieval:** The original report remains a three-case
  contraindication pilot. A ten-case preflight now validates 5 direct cases
  and 5 three-triple multi-hop cases, and the paired LLM comparison is complete;
  see `reports/graph_vs_retrieval_10_questions.md`. In one run, the strict
  citation guard blocked 9/10 retrieval-only answers and 0/10
  graph-augmented answers. This is not a clinical-quality score. The five
  multi-hop cases all reuse the same ANSM interaction relation.
- **Interaction coverage:** 5 merged interaction triples across 1 source file(s); these do not constitute five independently sourced multi-hop cases.
