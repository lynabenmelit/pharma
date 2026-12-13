import json
import re
import unittest
from pathlib import Path

from src.reconcile.curated_conflicts import (
    ATC_PATTERN,
    ROOT,
    build_report,
    find_conflicts_for_question,
    validate_curated,
)
from src.source_policy import source_priority


REPORT = ROOT / "reports" / "source_conflicts_curated.json"


class CuratedConflictTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conflicts, cls.errors = validate_curated()
        cls.report = build_report()

    def test_at_least_ten_disagreements_are_annotated_and_verbatim(self):
        self.assertGreaterEqual(len(self.conflicts), 10)
        self.assertEqual(self.errors, [])

    def test_every_conflict_is_reviewed_and_scope_is_stated(self):
        for conflict in self.conflicts:
            self.assertTrue(conflict["reviewer"], conflict["conflict_id"])
            self.assertIn(
                conflict["reviewed_on"],
                {"2026-12-13"},
                conflict["conflict_id"],
            )
            self.assertIn(
                conflict["same_scope"], {"yes", "no", "partial"}
            )
            self.assertTrue(conflict["resolution"], conflict["conflict_id"])
            self.assertTrue(conflict["notes"], conflict["conflict_id"])

    def test_selected_source_is_never_less_authoritative(self):
        for conflict in self.conflicts:
            if conflict["selected_source"] not in {"a", "b"}:
                self.assertEqual(conflict["selected_source"], "both")
                continue
            selected = conflict[f"source_{conflict['selected_source']}"]
            other = conflict[
                "source_b" if conflict["selected_source"] == "a" else "source_a"
            ]
            self.assertLessEqual(
                source_priority(selected),
                source_priority(other),
                conflict["conflict_id"],
            )

    def test_dose_values_keep_every_number_verbatim(self):
        for conflict in self.conflicts:
            if conflict["kind"] == "atc_code":
                continue
            for side in ("a", "b"):
                value = conflict[f"source_{side}_value"]
                passage = conflict[f"source_{side}_passage"]
                for number in re.findall(r"\d+(?:[.,]\d+)?", value):
                    self.assertIn(
                        number,
                        passage,
                        f"{conflict['conflict_id']} source_{side}: {number}",
                    )

    def test_atc_conflicts_show_two_different_codes(self):
        atc_conflicts = [
            conflict
            for conflict in self.conflicts
            if conflict["kind"] == "atc_code"
        ]
        self.assertGreaterEqual(len(atc_conflicts), 3)
        for conflict in atc_conflicts:
            a = ATC_PATTERN.findall(conflict["source_a_value"])
            b = ATC_PATTERN.findall(conflict["source_b_value"])
            self.assertEqual(len(a), 1, conflict["conflict_id"])
            self.assertEqual(len(b), 1, conflict["conflict_id"])
            self.assertNotEqual(a, b, conflict["conflict_id"])

    def test_question_lookup_matches_the_medicine_not_a_longer_combination(self):
        self.assertEqual(
            [item["conflict_id"] for item in find_conflicts_for_question(
                "Quelle est la dose maximale de l'amlodipine ?"
            )],
            ["C01"],
        )
        codine = find_conflicts_for_question(
            "Quelle est la dose de paracétamol codéine ?"
        )
        self.assertEqual([item["conflict_id"] for item in codine], ["C09"])
        self.assertEqual(
            [
                item["conflict_id"]
                for item in find_conflicts_for_question(
                    "Quel est le code ATC du cotrimoxazole ?"
                )
            ],
            ["C11"],
        )
        plain = find_conflicts_for_question(
            "Quelle est la dose maximale du paracétamol ?"
        )
        self.assertEqual(
            [item["conflict_id"] for item in plain], ["C05", "C06"]
        )

    def test_report_counts_and_json_are_consistent(self):
        self.assertTrue(REPORT.is_file())
        saved = json.loads(REPORT.read_text(encoding="utf-8"))
        self.assertEqual(saved["counts"], self.report["counts"])
        self.assertEqual(saved["verification_errors"], [])
        self.assertGreaterEqual(saved["counts"]["total"], 10)

    def test_local_atc_extractor_returns_exact_lines(self):
        from src.search.rag_pipeline import SourceDocument, _form_atc_source_answer

        docs = [
            SourceDocument(
                title="anpp_celex.txt",
                content="code ATC : M01AH01.",
                source="",
            ),
            SourceDocument(
                title="dzair_celex.txt",
                content="Le code ATC associé à CELECOXIB est L01XX33 (célécoxib).",
                source="",
            ),
        ]
        answer = _form_atc_source_answer("Quel est le code ATC du célécoxib ?", docs)
        self.assertIsNotNone(answer)
        self.assertIn("M01AH01", answer)
        self.assertIn("L01XX33", answer)
        self.assertIsNone(_form_atc_source_answer("Quelle est la posologie ?", docs))

    def test_conflict_notice_keeps_both_passages_and_files(self):
        from src.reconcile.curated_conflicts import format_conflict_notice

        notice = format_conflict_notice(
            [c for c in self.conflicts if c["conflict_id"] == "C07"]
        )
        self.assertIn("M01AH01", notice)
        self.assertIn("L01XX33", notice)
        self.assertIn("[anpp_célécoxib.txt]", notice)
        self.assertIn("[dzairPharma_célécoxib.txt]", notice)

    def test_evidence_paths_exist(self):
        for conflict in self.conflicts:
            for side in ("a", "b"):
                path = Path(conflict[f"source_{side}_file"])
                self.assertTrue(
                    (ROOT / path).is_file(),
                    f"{conflict['conflict_id']}: {path}",
                )


if __name__ == "__main__":
    unittest.main()
