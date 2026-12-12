"""Opt-in live smoke test for Week 5 sample questions."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from typing import TYPE_CHECKING


ROOT = Path(__file__).resolve().parents[1]
QUESTIONS_PATH = Path(__file__).with_name("test_questions.json")

if TYPE_CHECKING:
    from src.search.rag_pipeline import ExecutionTrace


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="allow sending selected questions and retrieved excerpts to Groq",
    )
    parser.add_argument(
        "--question-ids",
        nargs="+",
        default=["Q01", "Q09", "Q16"],
        help="sample IDs to run (default: Q01 Q09 Q16)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="optional JSON result path; defaults to terminal output only",
    )
    args = parser.parse_args()
    if not args.live:
        parser.error(
            "Live requests are disabled by default. Pass --live to opt in."
        )
    return args


def _load_questions(question_ids: list[str]) -> list[dict[str, str]]:
    with QUESTIONS_PATH.open(encoding="utf-8") as handle:
        questions = json.load(handle)["questions"]
    by_id = {question["id"]: question for question in questions}
    missing = [question_id for question_id in question_ids if question_id not in by_id]
    if missing:
        raise ValueError(f"Unknown sample question IDs: {', '.join(missing)}")
    return [by_id[question_id] for question_id in question_ids]


def _run_live(questions: list[dict[str, str]]) -> list[dict[str, object]]:
    root = str(ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    with tempfile.TemporaryDirectory(prefix="dawacheck-week5-smoke-") as directory:
        import src.llm as llm

        llm.CACHE_FILE = Path(directory) / "llm_cache.json"
        if not os.environ.get("GROQ_API_KEY"):
            raise RuntimeError(
                "GROQ_API_KEY is not available. Configure it locally before "
                "running this opt-in smoke test."
            )

        from src.search.rag_pipeline import ExecutionTrace, answer_question

        results = []
        for sample in questions:
            trace = ExecutionTrace()
            answer = answer_question(
                sample["question"],
                mode="hybrid",
                trace=trace,
            )
            report = dict(trace.citation_report)
            status = _result_status(
                trace,
                answer,
                sample.get("expected_values", []),
                sample.get("expected_behavior", "answer"),
            )
            results.append({
                "question_id": sample["id"],
                "status": status,
                "answer": answer,
                "retrieved_sources": [
                    document.title for document in trace.retrieved_documents
                ],
                "citation_report": report,
                "pipeline_steps": trace.steps,
                "tool_calls": trace.tool_calls,
            })
        return results


def _normalized_value(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value).casefold()
    without_marks = "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character)
    )
    return re.sub(r"\s+", "", without_marks)


def _result_status(
    trace: ExecutionTrace,
    answer: str = "",
    expected_values: list[str] | None = None,
    expected_behavior: str = "answer",
) -> str:
    report = trace.citation_report
    refusal_returned = any(
        "Request refused" in step for step in trace.steps
    )
    refusal_expected = expected_behavior in {"refuse", "refusal"}
    if refusal_returned:
        return (
            "refused_as_expected"
            if refusal_expected
            else "unexpected_refusal"
        )
    if refusal_expected:
        return "expected_refusal_missing"
    if any(result.findings for result in trace.rule_answers):
        return (
            "passed"
            if report.get("final_answer_verified")
            else "blocked_unverified_claims"
        )
    if report.get("answer_blocked"):
        return "blocked_unverified_claims"
    if report.get("claims_supported"):
        normalized_answer = _normalized_value(answer)
        if any(
            _normalized_value(value) not in normalized_answer
            for value in expected_values or []
        ):
            return "missing_expected_values"
        return "passed"
    return "no_verifiable_answer"


def main() -> int:
    args = parse_args()
    questions = _load_questions(args.question_ids)
    print(
        "Opt-in live run: selected question text and retrieved local excerpts "
        "will be sent to the configured Groq model. API keys are not recorded."
    )
    results = _run_live(questions)
    output = json.dumps(results, ensure_ascii=False, indent=2)
    if args.output:
        path = args.output
        if not path.is_absolute():
            path = ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(output + "\n", encoding="utf-8")
        print(f"Saved smoke-test results to {path}")
    else:
        print(output)
    return int(any(
        result["status"] in {
            "blocked_unverified_claims",
            "missing_expected_values",
            "no_verifiable_answer",
            "unexpected_refusal",
            "expected_refusal_missing",
        }
        for result in results
    ))


if __name__ == "__main__":
    sys.exit(main())
