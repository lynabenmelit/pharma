"""Prepare a reproducible, category-stratified manual answer review sample."""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "tests" / "results_rerun_30.csv"
QUESTIONS = ROOT / "tests" / "test_questions.json"
OUTPUT = ROOT / "reports" / "answer_verdict_manual_review_sample.csv"
MODES = ("bm25", "semantic", "hybrid")
QUESTION_SAMPLE_SIZE = 10
SAMPLE_SEED = 20261205
REVIEW_VERDICTS = {"correct", "partial", "wrong"}
FIELDS = (
    "question_id",
    "category",
    "retrieval_mode",
    "run",
    "question",
    "expected_values",
    "expected_answer",
    "retrieved_sources",
    "llm_answer",
    "auto_matched_values",
    "auto_missing_values",
    "auto_fact_coverage_percent",
    "auto_verdict",
    "human_verdict",
    "human_missing_values",
    "agreement",
    "reviewer",
    "reviewed_on",
    "review_notes",
)


def _read_csv(path: Path, delimiter: str = ";") -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=delimiter))


def _select_sample(
    results: list[dict[str, str]],
    questions: list[dict],
    seed: int = SAMPLE_SEED,
) -> list[dict[str, str]]:
    questions_by_id = {question["id"]: question for question in questions}
    rows_by_key: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in results:
        key = (row["question_id"], row["retrieval_mode"])
        rows_by_key[key].append(row)

    categories: dict[str, list[str]] = defaultdict(list)
    for question in questions:
        categories[question["category"]].append(question["id"])
    if len(categories) > QUESTION_SAMPLE_SIZE:
        raise ValueError(
            "The sample size must cover every question category."
        )

    rng = random.Random(seed)
    selected_ids = [
        rng.choice(categories[category])
        for category in sorted(categories)
    ]
    remaining_ids = sorted(set(questions_by_id) - set(selected_ids))
    selected_ids.extend(
        rng.sample(remaining_ids, QUESTION_SAMPLE_SIZE - len(selected_ids))
    )

    sample: list[dict[str, str]] = []
    for question_id in selected_ids:
        question = questions_by_id[question_id]
        for mode in MODES:
            candidates = rows_by_key[(question_id, mode)]
            if len(candidates) != 3:
                raise ValueError(
                    f"Expected 3 saved runs for {question_id}/{mode}; "
                    f"found {len(candidates)}."
                )
            result = rng.choice(candidates)
            sample.append({
                "question_id": question_id,
                "category": question["category"],
                "retrieval_mode": mode,
                "run": result["run"],
                "question": question["question"],
                "expected_values": json.dumps(
                    question.get("expected_values", []),
                    ensure_ascii=False,
                ),
                "expected_answer": question["expected_answer"],
                "retrieved_sources": result["retrieved_sources"],
                "llm_answer": result["llm_answer"],
                "auto_matched_values": result["matched_values"],
                "auto_missing_values": result["missing_values"],
                "auto_fact_coverage_percent": result[
                    "fact_coverage_percent"
                ],
                "auto_verdict": result["verdict"],
                "human_verdict": "",
                "human_missing_values": "",
                "agreement": "",
                "reviewer": "",
                "reviewed_on": "",
                "review_notes": "",
            })
    return sample


def _summarize(path: Path) -> dict:
    rows = _read_csv(path, delimiter=",")
    invalid = sorted({
        row["human_verdict"]
        for row in rows
        if row["human_verdict"] and row["human_verdict"] not in REVIEW_VERDICTS
    })
    if invalid:
        raise ValueError(f"Invalid human verdict(s): {', '.join(invalid)}")

    reviewed = [row for row in rows if row["human_verdict"]]
    return {
        "sample_rows": len(rows),
        "reviewed_rows": len(reviewed),
        "unreviewed_rows": len(rows) - len(reviewed),
        "agreement": {
            mode: {
                "reviewed": sum(
                    row["retrieval_mode"] == mode for row in reviewed
                ),
                "agreements": sum(
                    row["retrieval_mode"] == mode
                    and row["human_verdict"] == row["auto_verdict"]
                    for row in reviewed
                ),
                "rate_percent": (
                    round(
                        sum(
                            row["retrieval_mode"] == mode
                            and row["human_verdict"] == row["auto_verdict"]
                            for row in reviewed
                        )
                        / sum(
                            row["retrieval_mode"] == mode
                            for row in reviewed
                        )
                        * 100,
                        1,
                    )
                    if any(
                        row["retrieval_mode"] == mode for row in reviewed
                    )
                    else None
                ),
            }
            for mode in MODES
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--summarize",
        action="store_true",
        help="calculate human/automatic verdict agreement from the review sheet",
    )
    args = parser.parse_args()

    if args.summarize:
        print(json.dumps(_summarize(OUTPUT), ensure_ascii=False, indent=2))
        return
    if OUTPUT.exists():
        raise FileExistsError(
            f"Review sheet already exists; refusing to overwrite it: {OUTPUT}"
        )

    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
    sample = _select_sample(_read_csv(RESULTS), questions)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(sample)

    print(
        f"Prepared {len(sample)} answers: "
        f"{QUESTION_SAMPLE_SIZE} questions x {len(MODES)} modes."
    )
    print(f"Review sheet: {OUTPUT}")


if __name__ == "__main__":
    main()
