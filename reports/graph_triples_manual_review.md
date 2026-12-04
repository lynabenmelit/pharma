# Manual Review of 30 Graph Triples

## Status

**Prepared for human review; no medical-relation judgments have been entered.**

The CSV sample was drawn without replacement from the 142 rows in
`data/graph/triples_merged.csv`, using Python's `random.Random` with seed
`20261204`. It records the original graph CSV line, relation, source file, and
passage. `passage_present_in_source` uses the validator's whitespace-normalized
source check; it does not establish that the passage supports the relation or
that the medical claim is correct.

## Reviewer fields

For each row, a reviewer should enter `yes`, `no`, or `unclear` in:

- `quote_supports_relation`: does the cited passage support this subject-
  relation-object claim?
- `relation_clinically_correct`: is the extracted medical relation accurate
  and correctly scoped?

Also complete `reviewer`, `reviewed_on`, and `review_notes`. Report the
number of rows reviewed and the number judged supported/correct only after a
human reviewer has completed the sheet.

Generate the reproducible sample with:

```powershell
.\.venv\Scripts\python.exe tests\prepare_graph_review_sample.py
```

The sheet is `reports/graph_triples_manual_review_sample.csv`. The generator
refuses to overwrite an existing sheet so reviewer entries are not lost.
