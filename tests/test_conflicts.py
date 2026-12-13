import csv
import hashlib
import tempfile
import unittest
from pathlib import Path

from src.reconcile.conflicts import (
    _conflict_id,
    _read_version_index,
    _version_for_source,
    apply_reviews,
    detect_documented_evidence_conflicts,
    detect_provenance_conflicts,
    detect_triple_conflicts,
    reconcile,
)


class ConflictResolutionTests(unittest.TestCase):
    def test_detects_duplicate_source_snapshots_with_different_dates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "provenance.csv"
            path.write_text(
                "source,text_path,sha256,collected_on,published_on,source_version\n"
                "DailyMed,data/text/medicine.txt,aaa,2026-11-15,2025-01-01,v1\n"
                "DailyMed,data/text/medicine.txt,bbb,2026-11-17,2025-06-01,v2\n",
                encoding="utf-8",
            )

            conflicts = detect_provenance_conflicts(path)

            self.assertEqual(len(conflicts), 1)
            self.assertEqual(conflicts[0]["text_path"], "data/text/medicine.txt")
            self.assertIn("2026-11-15", conflicts[0]["collected_on"])
            self.assertIn("2026-11-17", conflicts[0]["collected_on"])
            self.assertEqual(conflicts[0]["published_on"], ["2025-01-01", "2025-06-01"])
            self.assertEqual(conflicts[0]["source_version"], ["v1", "v2"])
            self.assertEqual(len(conflicts[0]["evidence"]), 2)

    def test_orders_conflicting_facts_by_published_date_not_collection_date(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            provenance = root / "provenance.csv"
            provenance.write_text(
                "doc_id,source,text_path,raw_path,collected_on,published_on,source_version\n"
                "old,ANSM,data/text/old.txt,,2026-12-10,2024-01-01,v1\n"
                "new,ANSM,data/text/new.txt,,2025-01-01,2025-01-01,v2\n",
                encoding="utf-8",
            )
            triples = root / "triples.csv"
            with triples.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow((
                    "subject", "subject_type", "relation", "object",
                    "object_type", "source_file", "authority_level",
                    "collected_on", "passage",
                ))
                writer.writerow((
                    "medicine", "medicament", "has_atc", "atc_old",
                    "atc_code", "data/text/old.txt", "3", "2026-12-10", "old",
                ))
                writer.writerow((
                    "medicine", "medicament", "has_atc", "atc_new",
                    "atc_code", "data/text/new.txt", "3", "2025-01-01", "new",
                ))

            conflicts = detect_triple_conflicts(triples, provenance)

            evidence = conflicts[0]["evidence"]
            self.assertEqual(evidence[0]["object"], "atc_new")
            self.assertEqual(evidence[0]["published_on"], "2025-01-01")
            self.assertEqual(evidence[0]["source_version"], "v2")
            self.assertEqual(evidence[1]["object"], "atc_old")

    def test_rejects_invalid_published_date_in_version_registry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            provenance = root / "provenance.csv"
            provenance.write_text(
                "doc_id,source,text_path,published_on\n"
                "doc,ANSM,data/text/doc.txt,2026-02-30\n",
                encoding="utf-8",
            )
            triples = root / "triples.csv"
            triples.write_text(
                "subject,subject_type,relation,object,object_type,source_file,"
                "authority_level,collected_on,passage\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "Invalid published_on"):
                detect_triple_conflicts(triples, provenance)

    def test_conflict_report_exposes_unversioned_registry_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            provenance = root / "provenance.csv"
            provenance.write_text(
                "doc_id,source,text_path,published_on,source_version\n"
                "unversioned,DailyMed,data/text/doc.txt,,\n",
                encoding="utf-8",
            )
            triples = root / "triples.csv"
            triples.write_text(
                "subject,subject_type,relation,object,object_type,source_file,"
                "authority_level,collected_on,passage\n",
                encoding="utf-8",
            )
            reviews = root / "reviews.csv"

            result = reconcile(provenance, triples, reviews)

            self.assertEqual(
                result["version_metadata"]["unversioned_sources"],
                1,
            )

    def test_snapshot_hash_does_not_claim_official_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text = root / "data" / "text" / "doc.txt"
            text.parent.mkdir(parents=True)
            text.write_text("Exact local source snapshot.", encoding="utf-8")
            digest = hashlib.sha256(text.read_bytes()).hexdigest()
            provenance = root / "data" / "provenance.csv"
            provenance.write_text(
                "doc_id,source,text_path,sha256,published_on,source_version\n"
                f"doc,ANSM,data/text/doc.txt,{digest},,\n",
                encoding="utf-8",
            )
            triples = root / "triples.csv"
            triples.write_text(
                "subject,subject_type,relation,object,object_type,source_file,"
                "authority_level,collected_on,passage\n",
                encoding="utf-8",
            )

            version = _version_for_source(
                {"source_file": "data/text/doc.txt"},
                _read_version_index(provenance),
            )
            result = reconcile(
                provenance,
                triples,
                root / "reviews.csv",
            )

            self.assertEqual(version["version_status"], "snapshot_only")
            self.assertEqual(version["snapshot_sha256"], digest)
            self.assertEqual(
                result["version_metadata"][
                    "sources_with_verified_snapshot_sha256"
                ],
                1,
            )
            self.assertEqual(
                result["version_metadata"]["sources_with_source_version"],
                0,
            )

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

    def test_detects_at_least_10_documented_cross_source_candidates(self):
        conflicts = detect_documented_evidence_conflicts()

        self.assertGreaterEqual(len(conflicts), 10)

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
