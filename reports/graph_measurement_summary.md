# Knowledge Graph Measurement Summary

## Core Metrics
- **Nodes:** 128
- **Directed edges:** 142
- **Merged triples CSV rows:** 142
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
| interacts_with:AD | 1 |

## Review & Retrieval Comparison Status
- **30-triple sample (`reports/graph_triples_manual_review_sample.csv`):** 30 sampled rows; human clinical review completed on 0/30 rows.
- **Graph vs. BM25 retrieval (`reports/graph_vs_retrieval_3_questions.md`):** Evaluated on 3 product-specific contraindication cases (`G1`–`G3`); multi-hop interaction coverage remains limited by the 4 interaction triples in the merged graph.
