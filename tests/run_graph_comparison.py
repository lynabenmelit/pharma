"""Compare retrieval-only answers with graph-augmented answers on three cases."""

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.search.rag_pipeline import (
    _infer_rule_answers,
    answer_question,
    retrieve_documents,
)

OUTPUT = ROOT / "reports" / "graph_vs_retrieval_3_questions.csv"
QUESTIONS = (
    (
        "G1",
        "Quelles sont les contre-indications de Aspirine Cardio 100 mg en gelules ?",
    ),
    (
        "G2",
        "Quelles sont les contre-indications de Mibral 5 mg gelule ?",
    ),
    (
        "G3",
        "Quelles sont les contre-indications de Cebrex 200 mg gelule ?",
    ),
)
FIELDS = (
    "question_id",
    "question",
    "condition",
    "retrieval_mode",
    "retrieved_sources",
    "graph_status",
    "graph_findings",
    "answer",
)


def _finding_rows(rule_answers):
    return [
        {
            "kind": finding.kind,
            "level": finding.level,
            "subject": finding.subject,
            "object": finding.object,
            "source_file": finding.source_file,
            "passage": finding.passage,
            "path": list(finding.path),
        }
        for answer in rule_answers
        for finding in answer.findings
    ]


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    completed = set()
    if OUTPUT.exists():
        with OUTPUT.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != FIELDS:
                raise ValueError(f"Unexpected columns in {OUTPUT}")
            completed = {
                (row["question_id"], row["condition"])
                for row in reader
            }

    write_header = not OUTPUT.exists()
    with OUTPUT.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if write_header:
            writer.writeheader()
            handle.flush()

        for question_id, question in QUESTIONS:
            documents = retrieve_documents(question, mode="bm25")
            rule_answers = _infer_rule_answers(question)
            if not rule_answers or any(
                answer.status != "found" for answer in rule_answers
            ):
                raise RuntimeError(
                    f"{question_id} did not resolve to graph findings: "
                    f"{rule_answers}"
                )

            conditions = (
                ("retrieval_only", ()),
                ("retrieval_plus_graph", rule_answers),
            )
            for condition, supplied_rules in conditions:
                key = (question_id, condition)
                if key in completed:
                    continue
                answer = answer_question(
                    question,
                    documents=documents,
                    run=0,
                    mode="bm25",
                    rule_answers=supplied_rules,
                )
                writer.writerow(
                    {
                        "question_id": question_id,
                        "question": question,
                        "condition": condition,
                        "retrieval_mode": "bm25",
                        "retrieved_sources": json.dumps(
                            [document.title for document in documents],
                            ensure_ascii=False,
                        ),
                        "graph_status": (
                            ";".join(item.status for item in rule_answers)
                            if condition == "retrieval_plus_graph"
                            else ""
                        ),
                        "graph_findings": (
                            json.dumps(
                                _finding_rows(rule_answers),
                                ensure_ascii=False,
                            )
                            if condition == "retrieval_plus_graph"
                            else ""
                        ),
                        "answer": answer,
                    }
                )
                handle.flush()
                completed.add(key)
                print(f"Saved {question_id} / {condition}", flush=True)

    print(f"Results: {OUTPUT}")


if __name__ == "__main__":
    main()
