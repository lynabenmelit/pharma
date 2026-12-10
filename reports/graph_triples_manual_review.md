# Review of 30 Graph Triples

## Status

**Review CSV entries reconciled; qualified clinical validation remains unverified.**

The CSV sample was drawn without replacement from the 143 rows in
`data/graph/triples_merged.csv`, using Python's `random.Random` with seed
`20261204`. It records the original graph CSV line, relation, source file, and
passage. Its current recorded values are:

| Check | Result | Meaning |
|---|---:|---|
| Passage present in cited source | 30 / 30 yes | Source-presence check |
| Quote supports the extracted relation | 30 / 30 yes | Value recorded in the review CSV |
| Relation clinically correct | 29 / 30 yes; 1 / 30 unclear | Values recorded in the review CSV; one still requires resolution |

All rows contain the same reviewer identity and review date, and the notes
describe a human annotator. The CSV does not include credentials or other
evidence that establishes the reviewer's clinical qualifications. Therefore,
the recorded decisions must not be presented as qualified clinical validation.

## Qualified review still required

Before reporting clinical validation, verify the reviewer's qualifications.
A qualified reviewer must resolve the one `unclear` clinical-correctness value
and confirm whether the 29 recorded `yes` decisions are within their scope.
Also retain the reviewer identity, review date, and rationale for any changes.

The CSV currently records:

- `quote_supports_relation`: `yes` in all 30 rows.
- `relation_clinically_correct`: `yes` in 29 rows and `unclear` in one row.

Do not overwrite existing entries until the reviewer qualification and any
requested corrections are confirmed.

Generate the reproducible sample with:

```powershell
.\.venv\Scripts\python.exe tests\prepare_graph_review_sample.py
```

The sheet is `reports/graph_triples_manual_review_sample.csv`. The generator
refuses to overwrite an existing sheet so reviewer entries are not lost.
