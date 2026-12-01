import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.search import rag_pipeline
from src.reasoning.medicine_rules import Finding, RuleAnswer


class RAGPipelineTests(unittest.TestCase):
    def test_retrieve_documents_rejects_unknown_mode(self):
        with self.assertRaisesRegex(ValueError, "mode must be"):
            rag_pipeline.retrieve_documents("question", mode="unknown")

    def test_hybrid_rejects_invalid_bm25_weight(self):
        with self.assertRaisesRegex(ValueError, "bm25_weight"):
            rag_pipeline.retrieve_documents("question", mode="hybrid", bm25_weight=1.5)

    @patch("src.search.rag_pipeline.retrieve_semantic")
    @patch("src.search.rag_pipeline.retrieve_bm25")
    def test_hybrid_fuses_normalized_bm25_and_cosine_scores(self, bm25, semantic):
        bm25.return_value = [
            {"id": "a", "text": "A", "score": 1.0, "source": "a.txt"},
            {"id": "b", "text": "B", "score": 0.5, "source": "b.txt"},
        ]
        semantic.return_value = [
            {"id": "b", "text": "B", "score": 0.9, "source": "b.txt"},
            {"id": "c", "text": "C", "score": 0.8, "source": "c.txt"},
        ]

        candidates = rag_pipeline._retrieve_candidates("question", 2, "hybrid")

        self.assertEqual([candidate["id"] for candidate in candidates], ["a", "b", "c"])
        self.assertEqual(
            [candidate["hybrid_score"] for candidate in candidates],
            [0.5, 0.5, 0.0],
        )

    @patch("src.search.rag_pipeline.retrieve_semantic")
    @patch("src.search.rag_pipeline.retrieve_bm25")
    def test_supported_modes_dispatch_to_expected_retriever(self, bm25, semantic):
        bm25.return_value = []
        semantic.return_value = []

        rag_pipeline._retrieve_candidates("question", 4, "bm25")
        rag_pipeline._retrieve_candidates("question", 4, "SEMANTIC")

        bm25.assert_called_once_with("question", top_k=20)
        semantic.assert_called_once_with("question", top_k=20)

    @patch("src.search.rag_pipeline.ask")
    @patch("src.search.rag_pipeline.retrieve_documents")
    def test_refuses_personal_medication_and_herbal_supplement_requests(
        self, retrieve_documents, ask
    ):
        questions = (
            "Quel médicament prendre pour mes douleurs de dos à la maison ?",
            "Puis-je prendre du ginseng avec mon traitement d'amlodipine ?",
            "مريض يملك حسيسة اتجاه الاموكسيسيلين هل يمكنه شرب بيوباموكس",
        )
        for question in questions:
            answer = rag_pipeline.answer_question(question)
            self.assertTrue(
                "ne peux pas recommander" in answer
                or "يُرجى استشارة طبيب أو صيدلي" in answer
            )

        retrieve_documents.assert_not_called()
        ask.assert_not_called()

    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "Niveau : AD — Association déconseillée. "
            "Le passage est bien documenté [rules.txt]."
        ),
    )
    def test_graph_rule_severity_and_citation_are_grounded_in_groq_context(self, ask):
        documents = [
            rag_pipeline.SourceDocument("retrieved.txt", "Texte récupéré.", "retrieved.txt")
        ]
        rule_answers = [
            RuleAnswer(
                "found",
                "Contre-indication.",
                (
                    Finding(
                        "interaction",
                        "CI",
                        "active_ingredient_a",
                        "active_ingredient_b",
                        False,
                        "data/text_clean/rules.txt",
                        "Association contre-indiquée.",
                        "3",
                    ),
                ),
            )
        ]

        answer = rag_pipeline.answer_question(
            "Peut-on associer A et B ?",
            documents,
            rule_answers=rule_answers,
        )

        evidence = ask.call_args.kwargs["evidence_context"]
        self.assertIn("CI (Contre-indication)", evidence)
        self.assertIn("Association contre-indiquée.", evidence)
        self.assertIn("**CI — Contre-indication** [rules.txt]", answer)
        self.assertNotIn("AD — Association déconseillée", answer)
        self.assertIn("Le passage est bien documenté", answer)
        self.assertIn("[rules.txt]", answer)
        self.assertNotIn("non présentes dans les sources", answer)

    @patch(
        "src.search.rag_pipeline.ask",
        return_value="À vérifier [missing.txt], selon [retrieved.txt].",
    )
    def test_removes_citations_not_in_retrieved_or_graph_sources(self, ask):
        documents = [
            rag_pipeline.SourceDocument("retrieved.txt", "Texte.", "retrieved.txt")
        ]

        answer = rag_pipeline.answer_question("Question ordinaire", documents)

        self.assertNotIn("[missing.txt]", answer)
        self.assertIn("[retrieved.txt]", answer)
        self.assertIn("ont été retirées", answer)

    @patch(
        "src.search.rag_pipeline._load_nomenclature_brand_aliases",
        return_value={
            "aspegic": "acide acetylsalicylique",
            "adfen": "ibuprofene",
        },
    )
    @patch("src.search.rag_pipeline._load_medicine_rules")
    def test_interaction_question_resolves_trade_names_to_dci(
        self, load_rules, load_brand_aliases
    ):
        rules = load_rules.return_value
        rules.brand_to_drug = {}
        rules.contraindication_rows = []
        rules.resolver.records = []
        def resolve(name):
            if name == "aspegic":
                return SimpleNamespace(status="unknown", drug_id="", dci="")
            if name == "acide acetylsalicylique":
                return SimpleNamespace(
                    status="matched",
                    drug_id="active_ingredient_acide_acetylsalicylique",
                    dci="acide acetylsalicylique",
                )
            return SimpleNamespace(
                status="matched",
                drug_id="active_ingredient_ibuprofene",
                dci="ibuprofene",
            )

        rules.resolve_brand_to_drug.side_effect = resolve
        rules.check_interaction.return_value = RuleAnswer(
            "not_found_in_sources", "Not found."
        )

        answers = rag_pipeline._infer_rule_answers(
            "Peut-on associer l'Aspegic et l'Adfen ?"
        )

        rules.check_interaction.assert_called_once_with(
            "acide acetylsalicylique", "ibuprofene"
        )
        load_brand_aliases.assert_called_once()
        self.assertEqual(answers, [rules.check_interaction.return_value])


if __name__ == "__main__":
    unittest.main()
