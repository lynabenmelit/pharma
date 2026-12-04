"""Prepare a reproducible 30-row manual review sample from the active graph."""

import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.graph.check_triples import passage_in_source


GRAPH = ROOT / "data" / "graph" / "triples_merged.csv"
OUTPUT = ROOT / "reports" / "graph_triples_manual_review_sample.csv"
SAMPLE_SIZE = 30
SAMPLE_SEED = 20261204
FIELDS = (
    "sample_order",
    "graph_csv_line",
    "sample_seed",
    "subject",
    "subject_type",
    "relation",
    "object",
    "object_type",
    "source_file",
    "authority_level",
    "collected_on",
    "passage",
    "passage_present_in_source",
    "quote_supports_relation",
    "relation_clinically_correct",
    "reviewer",
    "reviewed_on",
    "review_notes",
)


def main() -> None:
    if OUTPUT.exists():
        raise FileExistsError(
            f"Review sheet already exists; refusing to overwrite reviewer work: {OUTPUT}"
        )

    with GRAPH.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) < SAMPLE_SIZE:
        raise ValueError(f"Need {SAMPLE_SIZE} graph rows, found {len(rows)}")

    numbered_rows = list(enumerate(rows, start=2))
    selected = random.Random(SAMPLE_SEED).sample(numbered_rows, SAMPLE_SIZE)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for sample_order, (line_number, row) in enumerate(selected, start=1):
            source_path = ROOT / row["source_file"]
            if not source_path.is_file():
                raise FileNotFoundError(
                    f"Graph row {line_number} source not found: {source_path}"
                )
            writer.writerow(
                {
                    "sample_order": sample_order,
                    "graph_csv_line": line_number,
                    "sample_seed": SAMPLE_SEED,
                    **{field: row[field] for field in FIELDS[3:12]},
                    "passage_present_in_source": (
                        "yes" if passage_in_source(source_path, row["passage"]) else "no"
                    ),
                    "quote_supports_relation": "",
                    "relation_clinically_correct": "",
                    "reviewer": "",
                    "reviewed_on": "",
                    "review_notes": "",
                }
            )

    print(f"Prepared {SAMPLE_SIZE} rows from {len(rows)} graph triples.")
    print(f"Review sheet: {OUTPUT}")


if __name__ == "__main__":
    main()
