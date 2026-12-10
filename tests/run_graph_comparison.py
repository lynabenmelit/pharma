"""Compare retrieval-only answers with graph-augmented answers on ten cases."""

import argparse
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

PREFLIGHT_OUTPUT = ROOT / "reports" / "graph_vs_retrieval_10_questions_preflight.json"
OUTPUT = ROOT / "reports" / "graph_vs_retrieval_10_questions.csv"
QUESTIONS = (
    (
        "G01",
        "Quelles sont les contre-indications de Aspirine Cardio 100 mg en gelules ?",
        "direct",
    ),
    (
        "G02",
        "Quelles sont les contre-indications de Mibral 5 mg gelule ?",
        "direct",
    ),
    (
        "G03",
        "Quelles sont les contre-indications de Cebrex 200 mg gelule ?",
        "direct",
    ),
    (
        "G04",
        "Quelles sont les contre-indications de Flagyl 250mg comprime pellicule ?",
        "direct",
    ),
    (
        "G05",
        "Quelles sont les contre-indications de Panadol 1g ?",
        "direct",
    ),
    (
        "G06",
        "Y a-t-il une interaction entre Adfen et Enalapril Mylan ?",
        "multi_hop",
    ),
    (
        "G07",
        "Y a-t-il une interaction entre Adfen et Everyl ?",
        "multi_hop",
    ),
    (
        "G08",
        "Y a-t-il une interaction entre Adfen et Ramipril Beker ?",
        "multi_hop",
    ),
    (
        "G09",
        "Y a-t-il une interaction entre Clofenal et Enalapril Mylan ?",
        "multi_hop",
    ),
    (
        "G10",
        "Y a-t-il une interaction entre Naprolgic et Ramipril Beker ?",
        "multi_hop",
    ),
)
FIELDS = (
    "question_id",
    "question",
    "case_type",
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
            "triples": [
                {
                    "subject": triple.subject,
                    "relation": triple.relation,
                    "object": triple.object,
                    "source_file": triple.source_file,
                }
                for triple in finding.triples
            ],
        }
        for answer in rule_answers
        for finding in answer.findings
    ]


def _prepare_cases():
    cases = []
    for question_id, question, case_type in QUESTIONS:
        documents = retrieve_documents(question, mode="bm25")
        rule_answers = _infer_rule_answers(question)
        if not rule_answers or any(
            answer.status != "found" or not answer.findings
            for answer in rule_answers
        ):
            raise RuntimeError(
                f"{question_id} did not resolve to graph findings: "
                f"{rule_answers}"
            )

        finding_rows = _finding_rows(rule_answers)
        triple_counts = [
            len(finding["triples"]) for finding in finding_rows
        ]
        if case_type == "multi_hop" and not any(
            count >= 3 for count in triple_counts
        ):
            raise RuntimeError(
                f"{question_id} was marked multi-hop but has no three-triple "
                f"path: {triple_counts}"
            )
        if case_type == "direct" and not all(
            count == 1 for count in triple_counts
        ):
            raise RuntimeError(
                f"{question_id} was marked direct but has a non-direct path: "
                f"{triple_counts}"
            )

        cases.append({
            "question_id": question_id,
            "question": question,
            "case_type": case_type,
            "documents": documents,
            "rule_answers": rule_answers,
            "retrieved_sources": [document.title for document in documents],
            "graph_findings": finding_rows,
        })
    return cases


def _write_preflight(cases):
    PREFLIGHT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "status": "preflight_passed_answer_comparison_not_run",
        "answer_generation": "not_run_requires_explicit_live_opt_in",
        "question_count": len(cases),
        "direct_question_count": sum(
            case["case_type"] == "direct" for case in cases
        ),
        "multi_hop_question_count": sum(
            case["case_type"] == "multi_hop" for case in cases
        ),
        "cases": [
            {
                "question_id": case["question_id"],
                "question": case["question"],
                "case_type": case["case_type"],
                "retrieved_sources": case["retrieved_sources"],
                "graph_status": ";".join(
                    answer.status for answer in case["rule_answers"]
                ),
                "graph_findings": case["graph_findings"],
            }
            for case in cases
        ],
    }
    PREFLIGHT_OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return payload


def _run_live_comparison(cases):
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

        for case in cases:
            graph_answers = case["rule_answers"]
            for condition, supplied_rules in (
                ("retrieval_only", []),
                ("retrieval_plus_graph", graph_answers),
            ):
                key = (case["question_id"], condition)
                if key in completed:
                    continue
                answer = answer_question(
                    case["question"],
                    documents=case["documents"],
                    run=0,
                    mode="bm25",
                    rule_answers=supplied_rules,
                )
                writer.writerow({
                    "question_id": case["question_id"],
                    "question": case["question"],
                    "case_type": case["case_type"],
                    "condition": condition,
                    "retrieval_mode": "bm25",
                    "retrieved_sources": json.dumps(
                        case["retrieved_sources"],
                        ensure_ascii=False,
                    ),
                    "graph_status": (
                        ";".join(answer.status for answer in graph_answers)
                        if condition == "retrieval_plus_graph"
                        else ""
                    ),
                    "graph_findings": (
                        json.dumps(
                            case["graph_findings"],
                            ensure_ascii=False,
                        )
                        if condition == "retrieval_plus_graph"
                        else ""
                    ),
                    "answer": answer,
                })
                handle.flush()
                completed.add(key)
                print(f"Saved {case['question_id']} / {condition}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help=(
            "Generate answers with the configured LLM. This sends retrieved "
            "local excerpts to that provider."
        ),
    )
    args = parser.parse_args()

    cases = _prepare_cases()
    preflight = _write_preflight(cases)
    print(
        "Validated "
        f"{preflight['question_count']} cases "
        f"({preflight['direct_question_count']} direct, "
        f"{preflight['multi_hop_question_count']} multi-hop)."
    )
    print(f"Preflight evidence: {PREFLIGHT_OUTPUT}")
    if not args.live:
        print("No LLM answers generated; pass --live only with explicit opt-in.")
        return

    print(
        "Live mode will send retrieved local excerpts to the configured LLM "
        "provider."
    )
    _run_live_comparison(cases)
    print(f"Live comparison results: {OUTPUT}")


if __name__ == "__main__":
    main()
