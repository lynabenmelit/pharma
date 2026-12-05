# Review of 30 Graph Triples

## Status

**AI evidence pre-review completed; human and clinical review remain pending.**

The CSV sample was drawn without replacement from the 142 rows in
`data/graph/triples_merged.csv`, using Python's `random.Random` with seed
`20261204`. It records the original graph CSV line, relation, source file, and
passage. The review found:

| Check | Result | Meaning |
|---|---:|---|
| Passage present in cited source | 30 / 30 | Whitespace-normalized source check |
| Quote supports the extracted relation | 30 / 30 yes | AI evidence pre-review of the quoted context |
| Relation clinically correct | 30 / 30 unclear | Requires qualified human review |

These are AI pre-review annotations, not human verdicts or clinical validation.
The reviewer column explicitly identifies the annotator as an AI assistant.
The source-support check considered each quoted passage together with its
cited document or CSV-row context; it was not a clinical judgment based on
string presence alone.

## Human review still required

For each row, a human reviewer should confirm or replace `yes` in:

- `quote_supports_relation`: does the cited passage support this subject-
  relation-object claim?
- `relation_clinically_correct`: is the extracted medical relation accurate
  and correctly scoped?

The `relation_clinically_correct` field remains `unclear` in all rows. A
pharmacist or other qualified domain reviewer must enter `yes`, `no`, or
`unclear`, and complete `reviewer`, `reviewed_on`, and `review_notes` before
reporting human clinical-validation rates.

Generate the reproducible sample with:

```powershell
.\.venv\Scripts\python.exe tests\prepare_graph_review_sample.py
```

The sheet is `reports/graph_triples_manual_review_sample.csv`. The generator
refuses to overwrite an existing sheet so reviewer entries are not lost.
