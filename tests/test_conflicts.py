import csv
import tempfile
import unittest
from pathlib import Path

from src.reconcile.conflicts import (
    _conflict_id,
    apply_reviews,
    detect_provenance_conflicts,
    detect_triple_conflicts,
)


class ConflictResolutionTests(unittest.TestCase):
    def test_detects_duplicate_source_snapshots_with_different_dates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "provenance.csv"
            path.write_text(
                "source,text_path,sha256,collected_on\n"
                "DailyMed,data/text/medicine.txt,aaa,2026-11-15\n"
                "DailyMed,data/text/medicine.txt,bbb,2026-11-17\n",
                encoding="utf-8",
            )

            conflicts = detect_provenance_conflicts(path)

            self.assertEqual(len(conflicts), 1)
            self.assertEqual(conflicts[0]["text_path"], "data/text/medicine.txt")
            self.assertIn("2026-11-15", conflicts[0]["collected_on"])
            self.assertIn("2026-11-17", conflicts[0]["collected_on"])

    def test_detects_contradictory_single_value_triples(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "triples.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow((
                    "subject", "subject_type", "relation", "object",
                    "object_type", "source_file", "authority_level",
                    "collected_on", "passage",
                ))
                writer.writerow((
                    "medicine", "medicament", "has_atc", "atc_a",
                    "atc_code", "nomenclature.csv", "1", "", "a",
                ))
                writer.writerow((
                    "medicine", "medicament", "has_atc", "atc_b",
                    "atc_code", "anpp.txt", "2", "", "b",
                ))

            conflicts = detect_triple_conflicts(path)

            self.assertEqual(len(conflicts), 1)
            self.assertEqual(conflicts[0]["subject"], "medicine")
            self.assertEqual(conflicts[0]["objects"], ["atc_a", "atc_b"])

    def test_allows_multiple_strength_or_form_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "triples.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow((
                    "subject", "subject_type", "relation", "object",
                    "object_type", "source_file", "authority_level",
                    "collected_on", "passage",
                ))
                writer.writerow((
                    "medicine", "active_ingredient", "has_strength", "500 mg",
                    "literal", "nomenclature.csv", "1", "", "500 mg",
                ))
                writer.writerow((
                    "medicine", "active_ingredient", "has_strength", "1 g",
                    "literal", "nomenclature.csv", "1", "", "1 g",
                ))

            self.assertEqual(detect_triple_conflicts(path), [])

    def test_detects_conflicting_interaction_levels(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "triples.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow((
                    "subject", "subject_type", "relation", "object",
                    "object_type", "source_file", "authority_level",
                    "collected_on", "passage",
                ))
                writer.writerow((
                    "drug_a", "therapeutic_class", "interacts_with:CI",
                    "drug_b", "active_ingredient", "ansm.txt", "3",
                    "2026-11-12", "Contre-indiqué",
                ))
                writer.writerow((
                    "drug_a", "therapeutic_class", "interacts_with:AD",
                    "drug_b", "active_ingredient", "ansm.txt", "3",
                    "2026-11-12", "Association déconseillée",
                ))

            conflicts = detect_triple_conflicts(path)

            self.assertTrue(any(
                conflict["kind"] == "interaction_level_contradiction"
                for conflict in conflicts
            ))

    def test_detects_changed_source_evidence_for_the_same_fact(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "triples.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow((
                    "subject", "subject_type", "relation", "object",
                    "object_type", "source_file", "authority_level",
                    "collected_on", "passage",
                ))
                writer.writerow((
                    "drug_a", "medicament", "contraindicated_in",
                    "hepatitis", "contraindication", "old.txt", "1",
                    "2026-11-12", "Old contraindication text",
                ))
                writer.writerow((
                    "drug_a", "medicament", "contraindicated_in",
                    "hepatitis", "contraindication", "new.txt", "1",
                    "2026-12-01", "Updated contraindication text",
                ))

            conflicts = detect_triple_conflicts(path)

            self.assertTrue(any(
                conflict["kind"] == "source_evidence_version_conflict"
                for conflict in conflicts
            ))

    def test_complete_dated_review_marks_conflict_resolved(self):
        conflict = {
            "kind": "interaction_level_contradiction",
            "subject": "drug_a",
            "object": "drug_b",
        }
        reviews = {
            _conflict_id(conflict): {
                "conflict_id": _conflict_id(conflict),
                "reviewer": "reviewer",
                "reviewed_on": "2026-12-09",
                "decision": "accepted_source",
                "selected_evidence": "ansm.txt",
                "rationale": "Official updated classification",
            }
        }

        reviewed = apply_reviews([conflict], reviews)

        self.assertEqual(reviewed[0]["status"], "resolved")


if __name__ == "__main__":
    unittest.main()
