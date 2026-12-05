import csv
import tempfile
import unittest
from pathlib import Path

from tests.prepare_answer_review_sample import (
    MODES,
    _select_sample,
    _summarize,
)


def sample_questions():
    return [
        {
            "id": f"Q{index:02}",
            "category": f"category_{index}" if index < 9 else "category_0",
            "question": f"Question {index}",
            "expected_values": ["value"],
            "expected_answer": "Expected answer",
        }
        for index in range(11)
    ]


def sample_results(questions):
    results = []
    for question in questions:
        for mode in MODES:
            for run in range(1, 4):
                results.append({
                    "question_id": question["id"],
                    "retrieval_mode": mode,
                    "run": str(run),
                    "retrieved_sources": "source.txt",
                    "llm_answer": "answer",
                    "matched_values": "value",
                    "missing_values": "",
                    "fact_coverage_percent": "100.0",
                    "verdict": "correct",
                })
    return results


class AnswerReviewSampleTests(unittest.TestCase):
    def test_selects_thirty_matched_rows_and_covers_every_category(self):
        questions = sample_questions()
        results = sample_results(questions)

        sample = _select_sample(results, questions)

        self.assertEqual(len(sample), 30)
        question_ids = {row["question_id"] for row in sample}
        self.assertEqual(len(question_ids), 10)
        self.assertEqual(
            {row["category"] for row in sample},
            {question["category"] for question in questions},
        )
        self.assertEqual(
            {mode: sum(row["retrieval_mode"] == mode for row in sample)
             for mode in MODES},
            {mode: 10 for mode in MODES},
        )
        self.assertEqual(
            len({
                row["question_id"]
                for row in sample
                if row["retrieval_mode"] == "bm25"
            }),
            10,
        )
        self.assertTrue(all(not row["human_verdict"] for row in sample))

    def test_selection_is_reproducible_and_requires_three_saved_runs(self):
        questions = sample_questions()
        results = sample_results(questions)

        self.assertEqual(
            _select_sample(results, questions),
            _select_sample(results, questions),
        )
        incomplete = [
            row for row in results
            if not (
                row["question_id"] == "Q01"
                and row["retrieval_mode"] == "hybrid"
            )
        ]
        with self.assertRaisesRegex(ValueError, "Expected 3 saved runs"):
            _select_sample(incomplete, questions)

    def test_summary_reports_agreement_only_for_reviewed_rows(self):
        rows = [
            {
                "retrieval_mode": "bm25",
                "human_verdict": "correct",
                "auto_verdict": "correct",
            },
            {
                "retrieval_mode": "hybrid",
                "human_verdict": "wrong",
                "auto_verdict": "partial",
            },
            {
                "retrieval_mode": "semantic",
                "human_verdict": "",
                "auto_verdict": "partial",
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)

            summary = _summarize(path)

        self.assertEqual(summary["reviewed_rows"], 2)
        self.assertEqual(summary["unreviewed_rows"], 1)
        self.assertEqual(summary["agreement"]["bm25"]["rate_percent"], 100.0)
        self.assertEqual(summary["agreement"]["hybrid"]["rate_percent"], 0.0)
        self.assertIsNone(summary["agreement"]["semantic"]["rate_percent"])


if __name__ == "__main__":
    unittest.main()
