import csv
from collections import Counter
from pathlib import Path
import networkx as nx

GRAPH_PATH = Path("data/graph/pharma_knowledge_graph.graphml")
TRIPLES_CSV = Path("data/graph/triples_merged.csv")
SAMPLE_CSV = Path("reports/graph_triples_manual_review_sample.csv")
OUT_MD = Path("reports/graph_measurement_summary.md")

g = nx.read_graphml(GRAPH_PATH)
node_types = Counter(d.get("entity_type", "unknown") for _, d in g.nodes(data=True))
edge_rels = Counter(d.get("relation", "unknown") for _, _, d in g.edges(data=True))
isolated_count = len(list(nx.isolates(g)))
missing_source_edges = sum(
    1 for _, _, d in g.edges(data=True) if not (d.get("source_file") or "").strip()
)

triples_rows = list(csv.DictReader(TRIPLES_CSV.open("r", encoding="utf-8-sig"))) if TRIPLES_CSV.exists() else []
sample_rows = list(csv.DictReader(SAMPLE_CSV.open("r", encoding="utf-8-sig"))) if SAMPLE_CSV.exists() else []
clinical_status = Counter(
    (r.get("relation_clinically_correct") or "").strip().lower()
    for r in sample_rows
)
passage_present = sum(
    1 for r in sample_rows
    if (r.get("passage_present_in_source") or "").strip().lower() == "yes"
)
quote_support = sum(
    1 for r in sample_rows
    if (r.get("quote_supports_relation") or "").strip().lower() == "yes"
)
review_metadata = sum(
    1 for r in sample_rows
    if (r.get("reviewer") or "").strip() and (r.get("reviewed_on") or "").strip()
)
interaction_rows = [
    r for r in triples_rows
    if (r.get("relation") or "").strip().startswith("interacts_with")
]
interaction_sources = {
    Path((r.get("source_file") or "").strip()).name
    for r in interaction_rows
    if (r.get("source_file") or "").strip()
}

lines = [
    "# Knowledge Graph Measurement Summary",
    "",
    "## Core Metrics",
    f"- **Nodes:** {g.number_of_nodes()}",
    f"- **Directed edges:** {g.number_of_edges()}",
    f"- **Merged triples CSV rows:** {len(triples_rows)}",
    f"- **Isolated (orphan) nodes:** {isolated_count}",
    f"- **Edges missing `source_file`:** {missing_source_edges}",
    "",
    "## Nodes by `entity_type`",
    "",
    "| Entity Type | Count |",
    "|---|---:|",
]
for k, v in node_types.most_common():
    lines.append(f"| {k} | {v} |")

lines += [
    "",
    "## Edges by `relation`",
    "",
    "| Relation | Count |",
    "|---|---:|",
]
for k, v in edge_rels.most_common():
    lines.append(f"| {k} | {v} |")

lines += [
    "",
    "## Review & Retrieval Comparison Status",
    f"- **30-triple sample (`reports/graph_triples_manual_review_sample.csv`):** {len(sample_rows)} rows; source passage present on {passage_present}/{len(sample_rows)} and quote support recorded `yes` on {quote_support}/{len(sample_rows)}.",
    f"- **Recorded clinical-correctness values:** {clinical_status.get('yes', 0)} yes, {clinical_status.get('no', 0)} no, {clinical_status.get('unclear', 0)} unclear, {clinical_status.get('', 0)} blank; reviewer/date fields are present on {review_metadata}/{len(sample_rows)} rows. Reviewer qualifications are not established by the CSV, so qualified clinical validation is unverified.",
    f"- **Graph vs. BM25 retrieval (`reports/graph_vs_retrieval_3_questions.md`):** Evaluated on 3 product-specific contraindication cases (`G1`–`G3`), not the ten-question/multi-hop evaluation.",
    f"- **Interaction coverage:** {len(interaction_rows)} merged interaction triples across {len(interaction_sources)} source file(s); these do not constitute five independently sourced multi-hop cases.",
]

OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("Wrote", OUT_MD)