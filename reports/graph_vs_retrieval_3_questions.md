# Graph-Augmented Retrieval Comparison

> Historical three-question pilot. The ten-case preflight and paired live
> answer comparison are documented in
> `reports/graph_vs_retrieval_10_questions.md`.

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
five interaction triples: three class-to-oxybate relations, one
potassium-sparing-diuretic class self-relation, and one NSAID-to-ACE-inhibitor
precaution relation. All five
come from the same ANSM thesaurus source. The local graph maps three NSAIDs
and three ACE inhibitors to their classes, and maps spironolactone to the
potassium-sparing-diuretic class; it has no local medicine members for the
opiate, barbiturate, or sedative classes. The available edges therefore do not
provide five independently sourced interaction rules. Reusing the same class
rule under multiple medicine or brand pairs would overstate independent
evidence.

Per the selected scope, the current graph was retained and no unreviewed
triples were added. The existing three-question comparison contains no
multi-hop paths; it cannot be presented as the requested ten-question
evaluation with five multi-hop cases.

The 30-row random triple sample is in
`reports/graph_triples_manual_review_sample.csv`. The CSV records source
passage presence and quote support as `yes` in all 30 rows, and clinical
correctness as `yes` in 29 rows and `unclear` in one. The CSV names a reviewer
and date, but does not establish clinical qualifications; qualified clinical
validation remains unverified. See
`reports/graph_triples_manual_review.md` for the reconciled status.
