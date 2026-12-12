import csv
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.search import rag_pipeline
from src.normalize.normalizer import MedicineRecord, MedicineResolver
from src.reasoning.medicine_rules import Finding, MedicineRules, RuleAnswer
from src.source_policy import source_priority


RULE_TRIPLE_COLUMNS = [
    "subject",
    "subject_type",
    "relation",
    "object",
    "object_type",
    "source_file",
    "authority_level",
    "collected_on",
    "passage",
]


def rule_triple(subject, relation, object_):
    return [
        subject,
        "entity",
        relation,
        object_,
        "entity",
        "rules.txt",
        "3",
        "",
        f"Evidence for {subject} {relation} {object_}.",
    ]


class RAGPipelineTests(unittest.TestCase):
    def test_unit_conversion_request_requires_conversion_language(self):
        self.assertTrue(
            rag_pipeline._is_unit_conversion_request("Convertir 5 mg en g")
        )
        self.assertTrue(
            rag_pipeline._is_unit_conversion_request("Convert 2 mg to mcg")
        )
        self.assertFalse(
            rag_pipeline._is_unit_conversion_request(
                "Le médicament contient 5 mg en comprimé."
            )
        )

    @patch("src.search.rag_pipeline.ask", return_value="Réponse fondée.")
    @patch("src.search.rag_pipeline.retrieve_documents")
    def test_strength_with_en_falls_through_to_retrieval(
        self, retrieve_documents, ask
    ):
        retrieve_documents.return_value = [
            rag_pipeline.SourceDocument(
                "notice.txt",
                "Le médicament contient 5 mg par comprimé.",
                "notice.txt",
            )
        ]

        rag_pipeline.answer_question(
            "Le médicament est disponible en 5 mg.",
            rule_answers=(),
        )

        retrieve_documents.assert_called_once()
        ask.assert_called_once()

    def test_personal_advice_filter_distinguishes_document_questions(self):
        self.assertTrue(
            rag_pipeline._is_personal_advice_request(
                "Quelle dose dois-je prendre pour ma douleur ?"
            )
        )
        self.assertTrue(
            rag_pipeline._is_personal_advice_request(
                "Should I take this medicine?"
            )
        )
        self.assertTrue(
            rag_pipeline._is_personal_advice_request(
                "هل يمكنني تناول هذا الدواء؟"
            )
        )
        self.assertFalse(
            rag_pipeline._is_personal_advice_request(
                "Quelle dose la notice indique-t-elle pour ce médicament ?"
            )
        )
        self.assertFalse(
            rag_pipeline._is_personal_advice_request(
                "Que prendre selon le RCP ?"
            )
        )

    def test_source_priority_matches_documented_order(self):
        sources = (
            "nomenclature",
            "ANPP",
            "ANSM",
            "BDPM",
            "DailyMed",
            "DzairPharma",
        )

        self.assertEqual(
            [source_priority(source) for source in sources],
            [1, 2, 3, 3, 4, 5],
        )

    def test_retrieve_documents_rejects_unknown_mode(self):
        with self.assertRaisesRegex(ValueError, "mode must be"):
            rag_pipeline.retrieve_documents("question", mode="unknown")

    def test_hybrid_rejects_invalid_bm25_weight(self):
        with self.assertRaisesRegex(ValueError, "bm25_weight"):
            rag_pipeline.retrieve_documents("question", mode="hybrid", bm25_weight=1.5)

    @patch("src.search.rag_pipeline._source_urls", return_value={})
    @patch("src.search.rag_pipeline._retrieve_candidates")
    def test_retrieve_documents_keeps_three_passages_per_selected_source(
        self, retrieve_candidates, source_urls
    ):
        retrieve_candidates.return_value = [
            {"id": "a1", "text": "A first passage", "source": "a.txt"},
            {"id": "a2", "text": "A second passage", "source": "a.txt"},
            {"id": "b1", "text": "B first passage", "source": "b.txt"},
            {"id": "a3", "text": "A third passage", "source": "a.txt"},
            {"id": "b2", "text": "B second passage", "source": "b.txt"},
            {"id": "a4", "text": "A fourth passage", "source": "a.txt"},
            {"id": "c1", "text": "C first passage", "source": "c.txt"},
        ]

        documents = rag_pipeline.retrieve_documents("question", top_k=2)

        self.assertEqual([document.title for document in documents], ["a.txt", "b.txt"])
        self.assertEqual(
            documents[0].content,
            "A first passage\n\nA second passage\n\nA third passage",
        )
        self.assertEqual(
            documents[1].content,
            "B first passage\n\nB second passage",
        )
        source_urls.assert_called_once()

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
            "Quelle dose dois-je prendre pour ma douleur ?",
        )
        for question in questions:
            answer = rag_pipeline.answer_question(question)
            self.assertTrue(
                "ne peux pas vous recommander" in answer
                or "يُرجى استشارة طبيب أو صيدلي" in answer
            )

        retrieve_documents.assert_not_called()
        ask.assert_not_called()

    @patch("src.search.rag_pipeline.ask")
    @patch("src.search.rag_pipeline.retrieve_documents")
    def test_refuses_general_out_of_scope_request(self, retrieve_documents, ask):
        answer = rag_pipeline.answer_question(
            "Peux-tu me donner une recette de couscous aux légumes pour 4 personnes ?"
        )

        self.assertIn("hors du domaine", answer)
        retrieve_documents.assert_not_called()
        ask.assert_not_called()

    def test_execution_trace_records_refusal_without_retrieval(self):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Peux-tu me donner une recette de couscous ?",
            trace=trace,
        )

        self.assertIn("hors du domaine", answer)
        self.assertEqual(len(trace.steps), 2)
        self.assertIn("Request refused", trace.steps[-1])
        self.assertEqual(trace.retrieved_documents, [])

    @patch("src.search.rag_pipeline.ask", return_value="Réponse fondée.")
    def test_execution_trace_records_documents_and_citation_verification(self, ask):
        document = rag_pipeline.SourceDocument(
            "retrieved.txt", "Réponse fondée.", "data/text/retrieved.txt"
        )
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Question ordinaire",
            documents=[document],
            rule_answers=(),
            trace=trace,
        )

        self.assertIn("Réponse fondée.", answer)
        self.assertEqual(trace.retrieved_documents, [document])
        self.assertIn(
            "Using 1 document(s) supplied by the caller.",
            trace.steps,
        )
        self.assertEqual(
            trace.steps[-1],
            "Verified the returned answer against its source and graph evidence.",
        )
        self.assertIn("[retrieved.txt]", answer)
        self.assertEqual(
            trace.citation_report["verified"],
            ["retrieved.txt"],
        )
        self.assertTrue(trace.citation_report["citation_appended"])
        self.assertFalse(trace.citation_report["ungrounded_flagged"])
        ask.assert_called_once()

    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch("src.search.rag_pipeline.ask")
    def test_returns_retrieved_adverse_effect_section_verbatim(self, ask, infer):
        source = (
            "4.8. Effets indésirables\n"
            "Nausées\n"
            "Vomissement\n"
            "Déclaration des effets indésirables suspectés\n"
            "Texte de pharmacovigilance.\n"
            "4.9. Surdosage\n"
        )
        document = rag_pipeline.SourceDocument(
            "anpp_panadol.txt",
            source,
            "",
        )
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quels effets indésirables sont mentionnés dans cette notice ?",
            [document],
            rule_answers=(),
            trace=trace,
        )

        self.assertIn("- Nausées [anpp_panadol.txt]", answer)
        self.assertIn("- Vomissement [anpp_panadol.txt]", answer)
        self.assertNotIn("Texte de pharmacovigilance", answer)
        self.assertNotIn("Classe de", answer)
        self.assertNotIn("fréquences sont définies", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertIn(
            "Returned the retrieved adverse-effects section verbatim.",
            trace.steps,
        )
        ask.assert_not_called()

    def test_adverse_effect_answer_removes_pdf_table_noise_and_groups_wrapped_rows(self):
        question = (
            "Quels effets indésirables sont mentionnés dans la notice "
            "du Panadol Extra ?"
        )
        document = rag_pipeline.SourceDocument(
            "anpp_panadol.txt",
            "",
            "",
        )

        with patch(
            "src.search.rag_pipeline.read_document_evidence",
            return_value=(
                "4.8. Effets indésirables\n"
                "Les fréquences sont définies ici.\n"
                "Classe de\n"
                "d'organe\n"
                "Paracétamol\n"
                "hématologiques\n"
                "Thrombocytopénie\n"
                "Réactions hypersensitivité cutané\n"
                "(dermatose, urticaire, érythème),\n"
                "angio-oedème, et Syndrome de\n"
                "Stevens Johnson\n"
                "Déclaration des effets indésirables suspectés\n"
            ),
        ):
            answer = rag_pipeline._form_adverse_effect_source_answer(
                question,
                [document],
            )

        self.assertIsNotNone(answer)
        assert answer is not None
        self.assertIn(
            "- Réactions hypersensitivité cutané "
            "(dermatose, urticaire, érythème), angio-oedème, et Syndrome de "
            "Stevens Johnson [anpp_panadol.txt]",
            answer,
        )
        self.assertNotIn("Classe de", answer)
        self.assertIn("Les fréquences sont définies", answer)
        self.assertLess(answer.count("\n"), 40)

    def test_adverse_effect_rows_keep_frequency_class_legend_and_citations(self):
        question = "Quels effets indésirables sont mentionnés dans la notice ?"
        source = (
            "4.8. Effets indésirables\n"
            "Les fréquences sont définies comme suit :\n"
            "• Très fréquent (≥ 1/10)\n"
            "Fréquent (≥ 1/100 et < 1/10)\n"
            "Peu fréquent (≥ 1/1 000 et < 1/100)\n"
            "Rare (≥ 1/10 000 et < 1/1 000)\n"
            "Très rare (< 1/10 000)\n"
            "Fréquence indéterminée (ne peut être estimée).\n"
            "LIÉS À LA PRÉSENCE DE PARACÉTAMOL :\n"
            "Classe de système organe\n"
            "Fréquence\n"
            "Effets indésirables\n"
            "Affections hématologiques et du système lymphatique\n"
            "Fréquence\n"
            "indéterminée\n"
            "Thrombopénies.\n"
            "Leucopénie.\n"
            "Affections cardiaques\n"
            "Palpitations.\n"
            "Rare\n"
            "Tachycardie.\n"
            "Affections du système immunitaire\n"
            "Rare\n"
            "Œdème de\n"
            "Quincke.\n"
            "Affections gastro-intestinales\n"
            "Fréquent\n"
            "Nausées.\n"
            "LIÉS À LA PRÉSENCE DE CHLORPHÉNAMINE :\n"
            "Affections hématologiques et du système lymphatique\n"
            "Très fréquent\n"
            "Anémie.\n"
            "Affections du système immunitaire\n"
            "Fréquence\n"
            "indéterminée\n"
            "Somnolence.\n"
            "Affections gastro-intestinales\n"
            "Rare\n"
            "Vomissements.\n"
            "Déclaration des effets indésirables suspectés\n"
        )
        document = rag_pipeline.SourceDocument("notice.txt", source, "")

        answer = rag_pipeline._form_adverse_effect_source_answer(
            question,
            [document],
        )

        self.assertIsNotNone(answer)
        assert answer is not None
        self.assertIn("LIÉS À LA PRÉSENCE DE PARACÉTAMOL", answer)
        self.assertIn("LIÉS À LA PRÉSENCE DE CHLORPHÉNAMINE", answer)
        self.assertIn(
            "- Affections du système immunitaire [notice.txt]\n"
            "  - Rare [notice.txt]\n"
            "    - Œdème de Quincke. [notice.txt]",
            answer,
        )
        self.assertIn(
            "- Affections hématologiques et du système lymphatique [notice.txt]\n"
            "  - Fréquence indéterminée [notice.txt]\n"
            "    - Thrombopénies. [notice.txt]\n"
            "    - Leucopénie. [notice.txt]",
            answer,
        )
        self.assertIn(
            "- Affections gastro-intestinales [notice.txt]\n"
            "  - Fréquent [notice.txt]\n"
            "    - Nausées. [notice.txt]",
            answer,
        )
        self.assertIn("- Affections cardiaques [notice.txt]", answer)
        self.assertIn("- Palpitations. [notice.txt]", answer)
        self.assertNotIn("Affections cardiaques — Rare:", answer)
        for frequency in (
            "Très fréquent",
            "Fréquent",
            "Peu fréquent",
            "Rare",
            "Très rare",
            "Fréquence indéterminée",
        ):
            self.assertIn(frequency, answer)
        self.assertNotIn("Classe de système organe", answer)
        self.assertNotIn("Effets indésirables\n", answer)
        self.assertFalse(answer.startswith("- 4.8."))
        self.assertIn("- Très fréquent (≥ 1/10)", answer)
        self.assertNotIn("- • Très fréquent", answer)

        verified, report = rag_pipeline.enforce_answer_citations(
            answer,
            [document],
        )
        self.assertFalse(report["answer_blocked"], report)
        self.assertFalse(report["unsupported_claims"])
        self.assertIn("[notice.txt]", verified)

        filtered = rag_pipeline._form_adverse_effect_source_answer(
            "Quels effets indésirables hématologiques et immunitaires "
            "sont mentionnés ?",
            [document],
        )
        self.assertIsNotNone(filtered)
        assert filtered is not None
        self.assertIn("LIÉS À LA PRÉSENCE DE PARACÉTAMOL", filtered)
        self.assertIn("LIÉS À LA PRÉSENCE DE CHLORPHÉNAMINE", filtered)
        self.assertIn("Thrombopénies.", filtered)
        self.assertIn("Somnolence.", filtered)
        self.assertNotIn("Palpitations.", filtered)
        self.assertNotIn("Nausées.", filtered)
        self.assertNotIn("Vomissements.", filtered)
        _, filtered_report = rag_pipeline.enforce_answer_citations(
            filtered,
            [document],
        )
        self.assertFalse(filtered_report["answer_blocked"])
        self.assertFalse(filtered_report["unsupported_claims"])

    @patch("src.search.rag_pipeline.ask")
    def test_doxycycline_adverse_effects_use_verified_local_evidence(self, ask):
        question = "Quels sont les effets indésirables de la doxycycline ?"
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            question,
            mode="bm25",
            trace=trace,
        )

        titles = {document.title for document in trace.retrieved_documents}
        self.assertIn("dailymed_doxycycline.txt", titles)
        self.assertNotIn("anpp_ACIDE_ACETYLSALICYLIQUE.txt", titles)
        self.assertNotIn("dzairPharma_naproxène_275mg.txt", titles)
        self.assertIn("nausea, vomiting, diarrhea", answer)
        self.assertIn("Photosensitivity manifested", answer)
        self.assertIn("vaginal candidiasis", answer)
        self.assertIn("include headache", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertFalse(trace.citation_report["unsupported_claims"])
        self.assertIn(
            "dailymed_doxycycline.txt",
            trace.citation_report["verified"],
        )
        ask.assert_not_called()

    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch("src.search.rag_pipeline.retrieve_documents", return_value=[])
    @patch("src.search.rag_pipeline.ask")
    def test_says_information_is_not_in_local_sources_when_none_are_retrieved(
        self, ask, retrieve_documents, infer
    ):
        answer = rag_pipeline.answer_question("Question sans sources locales")

        self.assertEqual(
            answer,
            "Je ne trouve pas cette information dans les sources locales fournies.",
        )
        ask.assert_not_called()
        retrieve_documents.assert_called_once()

    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "Niveau : AD — Association déconseillée. "
            "Le passage est bien documenté [rules.txt]."
        ),
    )
    def test_graph_rule_severity_comes_from_deterministic_graph_evidence(self, ask):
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
        self.assertIn("Passage source : «Association contre-indiquée.»", answer)
        self.assertNotIn("les affirmations du brouillon ne sont pas", answer)
        self.assertNotIn("Réponse fondée sur les sources", answer)
        self.assertIn("[rules.txt]", answer)
        self.assertNotIn("Le passage est bien documenté", answer)

    @patch("src.search.rag_pipeline._infer_rule_answers")
    @patch("src.search.rag_pipeline.ask", return_value="Réponse fondée sur le texte.")
    def test_empty_rule_answers_uses_a_retrieval_only_prompt(self, ask, infer):
        documents = [
            rag_pipeline.SourceDocument("retrieved.txt", "Texte récupéré.", "retrieved.txt")
        ]

        rag_pipeline.answer_question(
            "Question de recherche",
            documents,
            rule_answers=(),
        )

        infer.assert_not_called()
        self.assertEqual(ask.call_args.kwargs["evidence_context"], "")
        self.assertNotIn("graphe", ask.call_args.args[0].lower())
        self.assertNotIn("graphe", ask.call_args.kwargs["system"].lower())

    @patch("src.search.rag_pipeline.ask", return_value="Réponse fondée.")
    def test_orders_llm_context_by_source_priority_and_explains_conflict_policy(self, ask):
        documents = [
            rag_pipeline.SourceDocument(
                "dailymed_label.txt", "Preuve DailyMed.", "data/text/dailyMed/label.txt"
            ),
            rag_pipeline.SourceDocument(
                "anpp_rcp.txt", "Preuve ANPP.", "data/text/anpp/rcp.txt"
            ),
            rag_pipeline.SourceDocument(
                "nomenclature.txt", "Preuve nomenclature.", "data/text/nomenclature/list.txt"
            ),
        ]

        rag_pipeline.answer_question(
            "Question sur un médicament",
            documents,
            rule_answers=(),
        )

        prompt = ask.call_args.args[0]
        self.assertLess(prompt.index("nomenclature.txt"), prompt.index("anpp_rcp.txt"))
        self.assertLess(prompt.index("anpp_rcp.txt"), prompt.index("dailymed_label.txt"))
        self.assertIn("Ne confonds pas date de collecte", prompt)
        self.assertIn("signale-le et cite les sources en désaccord", prompt)
        self.assertIn(
            "Ne généralise pas une information propre à une spécialité",
            prompt,
        )
        self.assertIn("couvre les effets pertinents", prompt)
        self.assertIn(
            "Je ne trouve pas cette information dans les sources locales fournies.",
            " ".join(prompt.split()),
        )

    def test_unknown_sources_follow_known_priority_sources(self):
        documents = [
            rag_pipeline.SourceDocument("unknown.txt", "", "unknown.txt"),
            rag_pipeline.SourceDocument(
                "ansm.txt", "", "data/text/ansm/ansm.txt"
            ),
        ]

        prioritized = rag_pipeline._prioritize_documents(documents)

        self.assertEqual([document.title for document in prioritized], ["ansm.txt", "unknown.txt"])

    @patch(
        "src.search.rag_pipeline.ask",
        return_value="À vérifier [missing.txt], selon [retrieved.txt].",
    )
    def test_removes_citations_not_in_retrieved_or_graph_sources(self, ask):
        documents = [
            rag_pipeline.SourceDocument(
                "retrieved.txt",
                "À vérifier, selon.",
                "retrieved.txt",
            )
        ]
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Question ordinaire",
            documents,
            trace=trace,
        )

        self.assertNotIn("[missing.txt]", answer)
        self.assertIn("[retrieved.txt]", answer)
        self.assertTrue(trace.citation_report["unsupported_citations_removed"])
        self.assertFalse(trace.citation_report["answer_blocked"])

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

    def test_interaction_intent_ignores_combination_product_descriptions(self):
        self.assertFalse(
            rag_pipeline._is_interaction_request(
                "La notice décrit une association paracétamol chlorphénamine."
            )
        )
        self.assertTrue(
            rag_pipeline._is_interaction_request(
                "Peut-on associer l'ibuprofène et le losartan ?"
            )
        )
        self.assertTrue(
            rag_pipeline._is_interaction_request(
                "Do ibuprofen and losartan interact?"
            )
        )

    def test_interaction_without_a_medicine_pair_does_not_block_retrieval(self):
        rules = SimpleNamespace(
            brand_to_drug={},
            contraindication_rows=[],
            resolver=SimpleNamespace(
                records=[],
                resolve=lambda token: SimpleNamespace(
                    status="unknown",
                    record=None,
                ),
            ),
        )
        with (
            patch(
                "src.search.rag_pipeline._load_medicine_rules",
                return_value=rules,
            ),
            patch(
                "src.search.rag_pipeline._load_nomenclature_brand_aliases",
                return_value={},
            ),
        ):
            answers = rag_pipeline._infer_rule_answers(
                "Quelles interactions sont mentionnées dans la notice ?"
            )

        self.assertIsNone(answers)

    @patch("src.search.rag_pipeline.ask", return_value="Réponse à vérifier.")
    @patch("src.search.rag_pipeline.retrieve_documents")
    def test_unpaired_interaction_question_reaches_retrieval_and_llm(
        self, retrieve_documents, ask
    ):
        rules = SimpleNamespace(
            brand_to_drug={},
            contraindication_rows=[],
            resolver=SimpleNamespace(
                records=[],
                resolve=lambda token: SimpleNamespace(
                    status="unknown",
                    record=None,
                ),
            ),
        )
        retrieve_documents.return_value = [
            rag_pipeline.SourceDocument(
                "notice.txt",
                "La notice décrit les informations du médicament.",
                "notice.txt",
            )
        ]
        trace = rag_pipeline.ExecutionTrace()

        with (
            patch(
                "src.search.rag_pipeline._load_medicine_rules",
                return_value=rules,
            ),
            patch(
                "src.search.rag_pipeline._load_nomenclature_brand_aliases",
                return_value={},
            ),
        ):
            rag_pipeline.answer_question(
                "Quelles interactions sont mentionnées dans la notice ?",
                trace=trace,
            )

        self.assertIn("No graph rule matched this question type.", trace.steps)
        retrieve_documents.assert_called_once()
        ask.assert_called_once()

    def test_unresolved_explicit_interaction_pair_requests_clarification(self):
        rules = SimpleNamespace(
            brand_to_drug={},
            contraindication_rows=[],
            resolver=SimpleNamespace(
                records=[],
                resolve=lambda token: SimpleNamespace(
                    status="unknown",
                    record=None,
                ),
            ),
        )
        with (
            patch(
                "src.search.rag_pipeline._load_medicine_rules",
                return_value=rules,
            ),
            patch(
                "src.search.rag_pipeline._load_nomenclature_brand_aliases",
                return_value={},
            ),
        ):
            answers = rag_pipeline._infer_rule_answers(
                "What interaction is there between unknownmedone and "
                "unknownmedtwo?"
            )

        self.assertEqual(answers[0].status, "unknown_medicine")

    def test_interaction_question_fuzzy_resolves_english_ibuprofen(self):
        answers = rag_pipeline._infer_rule_answers(
            "Peut-on associer ibuprofen et spironolactone ? "
            "Quel est le niveau de l'interaction ?"
        )
        self.assertIsNotNone(answers)
        self.assertNotEqual(answers[0].status, "unknown_medicine")


class RAGMultiHopQuestionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        triples_path = Path(cls.temp_dir.name) / "triples.csv"
        rows = [
            rule_triple(
                "medicament_adfen",
                "brand_of",
                "active_ingredient_ibuprofene",
            ),
            rule_triple(
                "medicament_aspegic",
                "brand_of",
                "active_ingredient_aspirine",
            ),
            rule_triple(
                "active_ingredient_ibuprofene",
                "belongs_to",
                "therapeutic_class_ains",
            ),
            rule_triple(
                "therapeutic_class_ains",
                "interacts_with:AD",
                "active_ingredient_spironolactone",
            ),
            rule_triple(
                "active_ingredient_aspirine",
                "interacts_with:PE",
                "active_ingredient_ibuprofene",
            ),
        ]
        with triples_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(RULE_TRIPLE_COLUMNS)
            writer.writerows(rows)

        resolver = MedicineResolver([
            MedicineRecord(dci="ibuprofene", brand="Adfen"),
            MedicineRecord(dci="aspirine", brand="Aspegic"),
            MedicineRecord(dci="spironolactone"),
        ])
        cls.rules = MedicineRules(resolver, triples_path)

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def infer(self, question):
        with (
            patch.object(
                rag_pipeline,
                "_load_medicine_rules",
                return_value=self.rules,
            ),
            patch.object(
                rag_pipeline,
                "_load_nomenclature_brand_aliases",
                return_value={},
            ),
        ):
            return rag_pipeline._infer_rule_answers(question)

    def test_two_hop_question_returns_the_supported_class_interaction(self):
        answers = self.infer(
            "Peut-on associer l'ibuprofene et la spironolactone ?"
        )

        self.assertEqual(len(answers), 1)
        answer = answers[0]
        self.assertEqual(answer.status, "found")
        self.assertEqual(len(answer.findings), 1)
        self.assertEqual(answer.findings[0].level, "AD")
        self.assertTrue(answer.findings[0].class_level)
        self.assertEqual(
            answer.findings[0].path,
            (
                "active_ingredient_ibuprofene",
                "therapeutic_class_ains",
                "interacts_with:AD",
                "active_ingredient_spironolactone",
            ),
        )
        self.assertEqual(
            [
                (triple.subject, triple.relation, triple.object)
                for triple in answer.findings[0].triples
            ],
            [
                (
                    "active_ingredient_ibuprofene",
                    "belongs_to",
                    "therapeutic_class_ains",
                ),
                (
                    "therapeutic_class_ains",
                    "interacts_with:AD",
                    "active_ingredient_spironolactone",
                ),
            ],
        )

    def test_brand_question_resolves_before_following_class_chain(self):
        answers = self.infer(
            "Peut-on associer l'Adfen et la spironolactone ?"
        )

        self.assertEqual(len(answers), 1)
        answer = answers[0]
        self.assertEqual(answer.status, "found")
        self.assertEqual(len(answer.findings), 1)
        self.assertEqual(answer.findings[0].level, "AD")
        self.assertTrue(answer.findings[0].class_level)
        self.assertEqual(
            answer.findings[0].path,
            (
                "active_ingredient_ibuprofene",
                "therapeutic_class_ains",
                "interacts_with:AD",
                "active_ingredient_spironolactone",
            ),
        )
        self.assertEqual(
            [
                triple.relation for triple in answer.findings[0].triples
            ],
            ["belongs_to", "interacts_with:AD"],
        )

    def test_question_without_supported_chain_does_not_invent_interaction(self):
        answers = self.infer(
            "Peut-on associer l'Aspegic et la spironolactone ?"
        )

        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0].status, "not_found_in_sources")
        self.assertEqual(answers[0].findings, ())


if __name__ == "__main__":
    unittest.main()
