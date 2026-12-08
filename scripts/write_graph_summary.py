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
human_reviewed = sum(
    1 for r in sample_rows if (r.get("relation_clinically_correct") or "").strip().lower() not in ("", "unclear")
)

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
    f"- **30-triple sample (`reports/graph_triples_manual_review_sample.csv`):** {len(sample_rows)} sampled rows; human clinical review completed on {human_reviewed}/{len(sample_rows)} rows.",
    "- **Graph vs. BM25 retrieval (`reports/graph_vs_retrieval_3_questions.md`):** Evaluated on 3 product-specific contraindication cases (`G1`–`G3`); multi-hop interaction coverage remains limited by the 4 interaction triples in the merged graph.",
]

OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("Wrote", OUT_MD)