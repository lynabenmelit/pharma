# Graph-Augmented Retrieval Comparison

## Method

Three product-specific contraindication questions were answered twice: once
with BM25-retrieved excerpts only, and once with the same excerpts plus
deterministic findings from the merged graph. The retrieval mode, retrieved
documents, model (`openai/gpt-oss-120b`), and temperature (`0.3`) were held
constant within each pair. The runner is `tests/run_graph_comparison.py`; all
six answers and the structured graph findings are in
`reports/graph_vs_retrieval_3_questions.csv`.

## Results

| Case | Question | Retrieval-only answer | Graph findings added | Graph source |
|---|---|---|---:|---|
| G1 | Contraindications of Aspirine Cardio 100 mg capsules | Did not enumerate contraindications; reported that the retrieved excerpts did not provide them. | 11 | `anpp_ACIDE_ACETYLSALICYLIQUE.txt` |
| G2 | Contraindications of Mibral 5 mg capsule | Did not enumerate contraindications; reported that the retrieved excerpts did not provide them. | 5 | `anpp_amlodipine.txt` |
| G3 | Contraindications of Cebrex 200 mg capsule | Did not enumerate contraindications; reported that the retrieved excerpts did not provide them. | 5 | `anpp_célécoxib.txt` |

For all three cases, the graph-augmented answer included product-specific
findings and citations, while the paired runs used identical retrieved
documents. The answer pipeline checked citations against the retrieved and
graph-backed source files.

This is a three-case demonstration of product-specific contraindication
integration, not a manual clinical audit or an evaluation of interaction
traversal. The extracted graph findings should still be reviewed by a domain
expert before being treated as clinically validated.
