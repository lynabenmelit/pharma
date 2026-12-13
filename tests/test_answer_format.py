import json
import unittest
from pathlib import Path

from src.answer_format import format_final_answer, source_metadata_for


ROOT = Path(__file__).resolve().parents[1]


class AnswerFormatTests(unittest.TestCase):
    def test_formats_source_authority_and_catalog_dates(self):
        source = "ansm_thesaurus_interactions_2023-09.txt"
        answer = format_final_answer(
            "Réponse courte : Association déconseillée. ["
            "ansm_thesaurus_interactions_2023-09.txt]\n"
            "Explication : Surveiller la kaliémie et la fonction rénale.",
            "Quelle est l'interaction ?",
            [source],
        )

        self.assertIn("Réponse courte:", answer)
        self.assertIn("Explication:", answer)
        self.assertIn("Sources et autorité:", answer)
        self.assertIn("autorité: ANSM", answer)
        self.assertIn("version: Thesaurus September 2023", answer)
        self.assertIn("publication: 2023-09-15", answer)
        self.assertIn("collecte: 11/12/2026", answer)
        self.assertIn("Confiance:", answer)
        self.assertIn("Limites:", answer)

    def test_missing_metadata_is_reported_without_inventing_dates(self):
        self.assertEqual(source_metadata_for("unlisted_source.txt"), {})
        answer = format_final_answer(
            "Aucune donnée vérifiée.",
            "What is the answer?",
            ["unlisted_source.txt"],
        )

        self.assertIn("authority: not provided in local catalog", answer)
        self.assertIn("published: not provided in local catalog", answer)
        self.assertIn("collected: not provided in local catalog", answer)

    def test_q11_collection_date_field_remains_blank(self):
        with (ROOT / "tests" / "test_questions.json").open(
            encoding="utf-8"
        ) as handle:
            questions = json.load(handle)["questions"]

        q11 = next(question for question in questions if question["id"] == "Q11")
        self.assertEqual(q11["collection_date"], "")


if __name__ == "__main__":
    unittest.main()
