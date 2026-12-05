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
integration, not the requested ten-question comparison, a manual clinical
audit, or an evaluation of interaction traversal. The current merged graph has
four interaction triples: three class-to-oxybate relations and one
potassium-sparing-diuretic class self-relation. The local medicine graph maps
spironolactone into that class, but has no local medicine members for the
opiate, barbiturate, or sedative classes. Consequently, the current evidence
does not support five distinct, independently grounded multi-hop interaction
questions. Adding such questions requires additional source-backed graph
facts and domain review; repeating the same class path under different brand
names would not be an independent evaluation.

Per the selected scope, the current graph was retained and no unreviewed
triples were added. The existing three-question comparison contains no
multi-hop paths; it cannot be presented as the requested ten-question
evaluation with five multi-hop cases.

The 30-row random triple sample is prepared in
`reports/graph_triples_manual_review_sample.csv`. An AI evidence pre-review
found that the cited passages support the sampled relations in 30/30 rows;
clinical correctness is marked `unclear` in all 30 pending a human domain
review. Passage presence and textual support do not establish clinical
correctness.
