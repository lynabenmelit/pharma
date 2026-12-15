import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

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
                "Je veux prendre du paracétamol pour ma douleur."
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

    def test_explicit_anpp_request_does_not_return_dailymed_ciprofloxacin(self):
        question = (
            "According to the ANPP ciprofloxacin leaflet, what is the serum "
            "elimination half-life in people with normal kidney function?"
        )
        for mode in ("bm25", "semantic", "hybrid"):
            with self.subTest(mode=mode):
                documents = rag_pipeline.retrieve_documents(
                    question,
                    mode=mode,
                )

                self.assertTrue(documents)
                self.assertEqual(
                    [document.title for document in documents],
                    ["anpp_ciprofloxacine.txt"],
                )

    @patch("src.search.rag_pipeline._source_urls", return_value={})
    @patch("src.search.rag_pipeline._retrieve_candidates")
    def test_retrieval_excludes_sources_for_other_named_medicines(
        self, retrieve_candidates, source_urls
    ):
        retrieve_candidates.return_value = [
            {
                "id": "cipro",
                "text": "Infections urinaires.",
                "source": "data/text_clean/anpp/anpp_ciprofloxacine.txt",
                "drug_norm": "ciprofloxacine",
            },
            {
                "id": "rynza",
                "text": "Fièvre et douleurs.",
                "source": "data/text_clean/anpp/anpp_paracétamol_Rynza.txt",
                "drug_norm": "paracetamol",
            },
        ]

        documents = rag_pipeline.retrieve_documents(
            "Quelles sont les indications de la ciprofloxacine ?"
        )

        self.assertEqual(
            [document.title for document in documents],
            ["anpp_ciprofloxacine.txt"],
        )
        source_urls.assert_called_once()

    def test_ibuprofen_chunks_distinguish_gelfen_gel_from_oral_ibuprane(self):
        root = Path(__file__).resolve().parents[1]
        chunks_path = root / "data" / "chunks.jsonl"
        gelfen_text = []
        document_paths = set()
        with chunks_path.open(encoding="utf-8") as handle:
            for line in handle:
                chunk = json.loads(line)
                path = chunk["document_path"]
                document_paths.add(path)
                if path == "data/text_clean/anpp/anpp_GELFEN_5_gel.txt":
                    gelfen_text.append(chunk["text"])

        self.assertTrue(gelfen_text)
        self.assertIn("GELFEN", " ".join(gelfen_text).upper())
        self.assertIn(
            "data/text_clean/dzairPharma/dzairPharma_IBUPRANE.txt",
            document_paths,
        )
        self.assertNotIn(
            "data/text_clean/anpp/anpp_IBUPRANE.txt",
            document_paths,
        )

    def test_brand_specific_ibuprane_query_retrieves_oral_leaflet_first(self):
        documents = rag_pipeline.retrieve_documents(
            "Pour une femme enceinte, quelles précautions pour IBUPRANE 600 mg ?",
            top_k=4,
            mode="bm25",
        )

        self.assertTrue(documents)
        self.assertEqual(documents[0].title, "dzairPharma_IBUPRANE.txt")

    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "La ciprofloxacine traite les infections urinaires et respiratoires."
        ),
    )
    def test_indication_query_falls_back_to_verified_local_section(self, ask):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quelles sont les indications de la ciprofloxacine ?",
            rule_answers=(),
            trace=trace,
        )

        self.assertIn("Indications thérapeutiques", answer)
        self.assertIn("Infections urinaires", answer)
        self.assertIn("Cystite aiguë non compliquée", answer)
        self.assertIn(
            "Infections gastro-intestinales (par ex. diarrhée du voyageur)",
            answer,
        )
        self.assertIn("[anpp_ciprofloxacine.txt]", answer)
        self.assertNotIn("Rynza", answer)
        self.assertEqual(
            [document.title for document in trace.retrieved_documents],
            ["anpp_ciprofloxacine.txt"],
        )
        self.assertIn(
            "Cystite aiguë non compliquée",
            ask.call_args.args[0],
        )
        self.assertNotIn("Sildénafil", ask.call_args.args[0])
        self.assertIn(
            "Expanded the matching source to its indications section "
            "for the Groq context.",
            trace.steps,
        )
        self.assertTrue(trace.citation_report["model_draft_blocked"])
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertIn(
            "Used the verified local indications section after blocking "
            "the model draft.",
            trace.steps,
        )
        ask.assert_called_once()

    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "Infections urinaires [anpp_ciprofloxacine.txt]\n"
            "Cystite aiguë non compliquée. [anpp_ciprofloxacine.txt]"
        ),
    )
    def test_indication_query_falls_back_when_model_omits_source_entries(self, ask):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quelles sont les indications de la ciprofloxacine ?",
            rule_answers=(),
            trace=trace,
        )

        self.assertIn("Pneumonies", answer)
        self.assertIn("Infections gastro-intestinales", answer)
        self.assertIn("Chez l'enfant et l'adolescent", answer)
        self.assertTrue(trace.citation_report["model_draft_blocked"])
        self.assertIn(
            "Used the verified local indications section after "
            "the Groq draft omitted source entries.",
            trace.steps,
        )
        ask.assert_called_once()

    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "AMLOCARDINE 10 MG est une gélule et AMLIBON est un comprimé."
        ),
    )
    def test_form_dosage_answers_use_brand_source_fields(self, ask):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quelle est la forme et le dosage de l'amlodipine ?",
            mode="bm25",
            rule_answers=(),
            trace=trace,
        )

        self.assertIn(
            "GELULE - 10MG [dzairPharma_AMLOCARDINE 10 mg gelule.txt]",
            answer,
        )
        self.assertIn(
            "COMPRIME - 10MG [dzairPharma_AMLIBON 10 mg comprime.txt]",
            answer,
        )
        self.assertIn(
            "COMPRIME - 5MG [dzairPharma_AMLIBON 5 mg comprime.txt]",
            answer,
        )
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertEqual(trace.citation_report["claims_supported"], 6)
        self.assertIn(
            "Answered from the verified form/dosage",
            " ".join(trace.steps),
        )
        ask.assert_not_called()

    @patch("src.search.rag_pipeline.ask")
    def test_dci_question_uses_the_matching_brand_source(self, ask):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quelle est la DCI de Doliprane ?",
            mode="bm25",
            trace=trace,
        )

        self.assertIn("Paracétamol", answer)
        self.assertIn("[anpp_paracétamol_Doliprane 2.4%.txt]", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        ask.assert_not_called()

    @patch("src.search.rag_pipeline.ask")
    def test_unindexed_combination_source_answers_form_and_dosage(self, ask):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quelle est la forme et le dosage de l'amoxicilline + acide clavulanique ?",
            mode="bm25",
            trace=trace,
        )

        self.assertIn("TABUKLAV 500MG/100MG", answer)
        self.assertIn(
            "PDRE. ET SOLV. SOL. INJ. - 500MG/100MG",
            answer,
        )
        self.assertNotIn("1000MG/125MG", answer)
        self.assertIn("produit injectable précis", answer)
        self.assertIn("ne représente pas toutes les présentations", answer)
        self.assertIn("autorité: dzair-pharma", answer)
        self.assertIn("2026", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertIn(
            "dzairPharma_AMOXICILLINE_ACIDE CLAVULANIQUE.txt",
            [document.title for document in trace.retrieved_documents],
        )
        ask.assert_not_called()

    @patch("src.search.rag_pipeline.ask")
    def test_class_interactions_return_verified_graph_answers_without_llm(self, ask):
        questions = (
            "Peut-on associer l'ibuprofène et le ramipril ? "
            "Quel est le niveau de l'interaction ?",
            "Peut-on associer le diclofénac et le périndopril ? "
            "Quel est le niveau de l'interaction ?",
        )

        for question in questions:
            trace = rag_pipeline.ExecutionTrace()
            answer = rag_pipeline.answer_question(
                question,
                mode="bm25",
                trace=trace,
            )

            self.assertIn("PE — Précaution d'emploi", answer)
            self.assertIn("Insuffisance rénale aiguë chez le patient à risque", answer)
            self.assertIn("réduction de l'effet antihypertenseur", answer)
            self.assertIn("au niveau des classes", answer)
            self.assertFalse(trace.citation_report["answer_blocked"])
            self.assertEqual(
                trace.citation_report["final_answer_type"],
                "deterministic_graph",
            )

        ask.assert_not_called()

    @patch("src.search.rag_pipeline.ask")
    def test_bisoprolol_posology_uses_the_verified_local_section(self, ask):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quelle est la posologie du bisoprolol chez l'adulte ?",
            mode="bm25",
            trace=trace,
        )

        self.assertIn("1,25 mg une fois par jour", answer)
        self.assertIn("5 mg une fois par jour", answer)
        self.assertIn("10 mg une fois par jour", answer)
        self.assertIn(
            "ne fournit ici que le schéma de titration pour l'insuffisance "
            "cardiaque chronique stable",
            answer,
        )
        self.assertIn("présentation/voie", answer)
        self.assertIn("[anpp_cardensiel_bisoprolol_2-5mg.txt]", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertIn(
            "Answered from the verified posology section",
            " ".join(trace.steps),
        )
        ask.assert_not_called()

    @patch("src.search.rag_pipeline.ask")
    def test_ketoprofen_contraindications_use_the_rCP_section(self, ask):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quelles sont les contre-indications du kétoprofène ?",
            mode="bm25",
            trace=trace,
        )

        self.assertIn("KOPROFEN® 2.5 %, Gel", answer)
        self.assertIn("4.3. [anpp_KETOPROFENE.txt]", answer)
        self.assertIn("Contre-indications [anpp_KETOPROFENE.txt]", answer)
        self.assertIn("Antécédent de réactions de photosensibilité", answer)
        self.assertIn("début du 6ème mois de la grossesse", answer)
        self.assertIn("[anpp_KETOPROFENE.txt]", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        ask.assert_not_called()

    @patch(
        "src.search.rag_pipeline.ask",
        return_value="The elimination period is several hours.",
    )
    def test_blocked_general_draft_returns_relevant_exact_source_lines(self, ask):
        title = "anpp_ciprofloxacine.txt"
        document = rag_pipeline.SourceDocument(
            title=title,
            content="La demi-vie d'élimination est de 4 à 7 heures.",
            source="",
            drug_norm="ciprofloxacine",
        )
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quel est le délai d'élimination de la ciprofloxacine ?",
            documents=[document],
            rule_answers=(),
            trace=trace,
        )

        self.assertIn(
            f"La demi-vie d'élimination est de 4 à 7 heures. [{title}]",
            answer,
        )
        self.assertIn("Sources et autorité:", answer)
        self.assertIn("Confiance:", answer)
        self.assertIn("Limites:", answer)
        self.assertTrue(trace.citation_report["model_draft_blocked"])
        self.assertIn(
            "Returned exact relevant source excerpts after blocking "
            "the Groq draft.",
            trace.steps,
        )
        ask.assert_called_once()

    @patch("src.search.rag_pipeline.ask")
    def test_groq_429_returns_verified_local_evidence_without_crashing(self, ask):
        title = "anpp_ciprofloxacine.txt"
        document = rag_pipeline.SourceDocument(
            title=title,
            content="La demi-vie d'élimination est de 4 à 7 heures.",
            source="",
            drug_norm="ciprofloxacine",
        )
        trace = rag_pipeline.ExecutionTrace()

        def unavailable(*args, **kwargs):
            kwargs["usage"]["api_requests"] = 1
            raise rag_pipeline.LLMUnavailableError(
                "Groq returned HTTP 429.",
                status_code=429,
                retry_after=60,
            )

        ask.side_effect = unavailable
        answer = rag_pipeline.answer_question(
            "Quel est le délai d'élimination de la ciprofloxacine ?",
            documents=[document],
            rule_answers=(),
            trace=trace,
        )

        self.assertIn(
            f"La demi-vie d'élimination est de 4 à 7 heures. [{title}]",
            answer,
        )
        self.assertIn("Sources et autorité:", answer)
        self.assertEqual(trace.llm_usage, {"api_requests": 1})
        self.assertIn("HTTP 429", trace.llm_error)
        self.assertFalse(trace.citation_report["answer_blocked"])
        ask.assert_called_once()

    @patch(
        "src.search.rag_pipeline.ask",
        return_value="This combination has a contraindication.",
    )
    def test_source_fallback_remains_available_when_graph_has_no_findings(
        self,
        ask,
    ):
        title = "ansm_thesaurus_interactions_2023-09.txt"
        document = rag_pipeline.SourceDocument(
            title=title,
            content="Interaction médicamenteuse : AINS et IEC.",
            source="",
        )
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Peut-on associer ibuprofen et ramipril ? Quel est le niveau de "
            "l'interaction ?",
            documents=[document],
            rule_answers=[
                RuleAnswer("not_found_in_sources", "No graph edge was found.")
            ],
            trace=trace,
        )

        self.assertIn("No graph edge was found.", answer)
        self.assertIn(
            f"Interaction médicamenteuse: AINS et IEC. [{title}]",
            answer,
        )
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertTrue(trace.citation_report["model_draft_blocked"])
        ask.assert_called_once()

    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "La dose de losartan chez l'enfant est de 0,7 mg/kg. [dailymed_losartan.txt]"
        ),
    )
    def test_interaction_answer_not_naming_every_drug_is_dropped(self, ask):
        title = "dailymed_losartan.txt"
        document = rag_pipeline.SourceDocument(
            title=title,
            content="La dose de losartan chez l'enfant est de 0,7 mg/kg.",
            source="",
        )
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Peut-on associer le naproxène et le losartan ? Quel est le niveau "
            "de l'interaction ?",
            documents=[document],
            rule_answers=[
                RuleAnswer(
                    "not_found_in_sources",
                    "Non trouvé dans nos sources.",
                    drugs=("naproxene", "losartan"),
                )
            ],
            trace=trace,
        )

        self.assertNotIn("0,7 mg/kg", answer)
        self.assertNotIn("Réponse fondée sur les sources", answer)
        self.assertIn("Aucune information sur cette association", answer)
        self.assertEqual(answer.count("Aucune information sur cette association"), 1)
        self.assertEqual(answer.count("absence de risque"), 1)
        self.assertIn("Réponse courte", answer)
        self.assertTrue(trace.citation_report["off_topic_answer_dropped"])

    def test_answer_names_every_drug_accepts_both_and_rejects_one(self):
        drugs = ("naproxene", "losartan")

        self.assertTrue(
            rag_pipeline._answer_names_every_drug(
                "Naproxène et losartan : aucune information.", drugs
            )
        )
        self.assertFalse(
            rag_pipeline._answer_names_every_drug(
                "Dose de losartan chez l'enfant.", drugs
            )
        )

    def test_unknown_second_drug_names_the_recognized_one(self):
        answers = rag_pipeline._infer_rule_answers(
            "Peut-on associer le sumatriptan et la clarithromycine ? "
            "Quel est le niveau de l'interaction ?"
        )

        self.assertEqual(answers[0].status, "unknown_medicine")
        self.assertIn("Médicament non trouvé dans nos sources", answers[0].message)
        self.assertIn("seul", answers[0].message)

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

        bm25.assert_has_calls([
            call("question", top_k=20),
            call("question", top_k=20),
        ])
        semantic.assert_called_once_with("question", top_k=20)

    @patch("src.search.rag_pipeline.retrieve_semantic")
    @patch("src.search.rag_pipeline.retrieve_bm25")
    def test_semantic_uses_bm25_when_it_misses_the_named_medicine(
        self,
        bm25,
        semantic,
    ):
        semantic.return_value = [
            {
                "id": "wrong-medicine",
                "text": "Unrelated source passage",
                "score": 0.9,
                "source": "other.txt",
                "drug_norm": "amlodipine",
            }
        ]
        expected = [
            {
                "id": "bisoprolol",
                "text": "Relevant source passage",
                "score": 2.0,
                "source": "bisoprolol.txt",
                "drug_norm": "bisoprolol",
            }
        ]
        bm25.return_value = expected

        candidates = rag_pipeline._retrieve_candidates(
            "Quelle est la posologie du bisoprolol ?",
            4,
            "semantic",
        )

        self.assertEqual(
            [candidate["id"] for candidate in candidates],
            ["wrong-medicine", "bisoprolol"],
        )
        self.assertEqual(
            rag_pipeline._filter_candidates_by_medicine(
                "Quelle est la posologie du bisoprolol ?",
                candidates,
            ),
            expected,
        )
        semantic.assert_called_once_with(
            "Quelle est la posologie du bisoprolol ?",
            top_k=20,
        )
        bm25.assert_called_once_with(
            "Quelle est la posologie du bisoprolol ?",
            top_k=20,
        )

    @patch("src.search.rag_pipeline.retrieve_semantic")
    @patch("src.search.rag_pipeline.retrieve_bm25")
    def test_semantic_supplements_a_missing_named_medicine(
        self,
        bm25,
        semantic,
    ):
        question = (
            "Pour un patient sous périndopril, quelles précautions pour le "
            "diclofénac ?"
        )
        diclofenac = {
            "id": "diclofenac",
            "text": "Diclofenac leaflet",
            "score": 0.9,
            "source": "biofenac.txt",
            "drug_norm": "diclofenac",
        }
        perindopril = {
            "id": "perindopril",
            "text": "Perindopril leaflet",
            "score": 2.0,
            "source": "perindopril.txt",
            "drug_norm": "perindopril",
        }
        semantic.return_value = [diclofenac]
        bm25.return_value = [perindopril]

        candidates = rag_pipeline._retrieve_candidates(
            question,
            4,
            "semantic",
        )

        self.assertEqual(candidates, [diclofenac, perindopril])

    @patch("src.search.rag_pipeline.retrieve_semantic")
    @patch("src.search.rag_pipeline.retrieve_bm25")
    def test_semantic_interaction_search_includes_bm25_source_candidates(
        self,
        bm25,
        semantic,
    ):
        semantic.return_value = [
            {
                "id": "ramipril",
                "text": "Ramipril source passage",
                "score": 0.9,
                "source": "ramipril.txt",
                "drug_norm": "ramipril",
            }
        ]
        ansm_candidate = {
            "id": "ansm-interaction",
            "text": "ANSM interaction passage",
            "score": 0.5,
            "source": "data/text/ansm/ansm_thesaurus_interactions_2023-09.txt",
            "drug_norm": "all",
        }
        bm25.return_value = [ansm_candidate]

        candidates = rag_pipeline._retrieve_candidates(
            "Peut-on associer ibuprofene et ramipril ?",
            4,
            "semantic",
        )

        self.assertIn(ansm_candidate, candidates)
        semantic.assert_called_once_with(
            "Peut-on associer ibuprofene et ramipril ?",
            top_k=40,
        )
        bm25.assert_called_once_with(
            "Peut-on associer ibuprofene et ramipril ?",
            top_k=40,
        )

    def test_interaction_filter_keeps_authoritative_ansm_candidate_first(self):
        ansm_candidate = {
            "id": "ansm",
            "source": "data/text/ansm/ansm_thesaurus_interactions_2023-09.txt",
            "drug_norm": "all",
        }
        ramipril_candidate = {
            "id": "ramipril",
            "source": "data/text/ramipril.txt",
            "drug_norm": "ramipril",
        }
        ibuprofen_candidate = {
            "id": "ibuprofen",
            "source": "data/text/ibuprofen.txt",
            "drug_norm": "ibuprofen",
        }

        candidates = rag_pipeline._filter_candidates_by_medicine(
            "Can I combine ibuprofen and ramipril?",
            [ramipril_candidate, ansm_candidate, ibuprofen_candidate],
        )

        self.assertEqual(
            candidates,
            [ansm_candidate, ramipril_candidate, ibuprofen_candidate],
        )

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
            "Je veux prendre du paracétamol pour ma douleur.",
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
            "Question ordinaire sur un médicament",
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

    @patch("src.search.rag_pipeline.ask")
    def test_execution_trace_records_live_llm_usage(self, ask):
        def response(*args, **kwargs):
            self.assertTrue(args)
            kwargs["usage"].update(
                {"api_requests": 1, "successful_responses": 1}
            )
            return "The leaflet reports a verified fact."

        ask.side_effect = response
        document = rag_pipeline.SourceDocument(
            "retrieved.txt",
            "The leaflet reports a verified fact.",
            "",
        )
        trace = rag_pipeline.ExecutionTrace()

        rag_pipeline.answer_question(
            "Question ordinaire sur un médicament",
            documents=[document],
            rule_answers=(),
            trace=trace,
        )

        self.assertTrue(trace.llm_model)
        self.assertEqual(
            trace.llm_usage,
            {"api_requests": 1, "successful_responses": 1},
        )

    @patch("src.agent.retrieve_passages")
    @patch("src.agent.ask")
    @patch("src.search.rag_pipeline.ask")
    def test_execution_trace_sums_agent_planning_and_answer_usage(
        self,
        answer_ask,
        agent_ask,
        retrieve_passages,
    ):
        document = rag_pipeline.SourceDocument(
            "retrieved.txt",
            "The leaflet reports a verified fact.",
            "",
        )
        retrieve_passages.return_value = [document]

        def planner_response(*args, **kwargs):
            self.assertTrue(args)
            kwargs["usage"].update(
                {"api_requests": 1, "successful_responses": 1}
            )
            return '{"tool":"search_documents","query":"verified fact"}'

        def answer_response(*args, **kwargs):
            self.assertTrue(args)
            kwargs["usage"].update(
                {"api_requests": 1, "successful_responses": 1}
            )
            return "The leaflet reports a verified fact."

        agent_ask.side_effect = planner_response
        answer_ask.side_effect = answer_response
        trace = rag_pipeline.ExecutionTrace()

        rag_pipeline.answer_question(
            "Question ordinaire sur un médicament",
            rule_answers=(),
            trace=trace,
            agent_mode=True,
        )

        self.assertEqual(
            trace.llm_usage,
            {"api_requests": 2, "successful_responses": 2},
        )

    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "- Nausées [anpp_panadol.txt]\n"
            "- Vomissement [anpp_panadol.txt]"
        ),
    )
    def test_uses_a_verified_model_answer_for_adverse_effects(self, ask, infer):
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
            "Answered from the verified adverse-effects section",
            " ".join(trace.steps),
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
            "- Rare [notice.txt]\n"
            "  - Affections du système immunitaire [notice.txt]\n"
            "    - Œdème de Quincke. [notice.txt]",
            answer,
        )
        self.assertIn(
            "- Fréquent [notice.txt]\n"
            "  - Affections gastro-intestinales [notice.txt]",
            answer,
        )
        self.assertIn(
            "- Fréquence indéterminée [notice.txt]\n"
            "  - Affections hématologiques et du système lymphatique "
            "[notice.txt]\n"
            "    - Thrombopénies. [notice.txt]\n"
            "    - Leucopénie. [notice.txt]",
            answer,
        )
        self.assertIn(
            "- Fréquent [notice.txt]\n"
            "  - Affections gastro-intestinales [notice.txt]\n"
            "    - Nausées. [notice.txt]",
            answer,
        )
        self.assertIn(
            "- Affections cardiaques [notice.txt]", answer
        )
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
        self.assertIn("Gastrointestinal:", answer)
        self.assertIn("nausea, vomiting, diarrhea", answer)
        self.assertIn("Skin:", answer)
        self.assertIn("Photosensitivity manifested", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertFalse(trace.citation_report["unsupported_claims"])
        self.assertIn(
            "dailymed_doxycycline.txt",
            trace.citation_report["verified"],
        )
        ask.assert_not_called()
        self.assertIn(
            "Answered from the verified adverse-effects section",
            " ".join(trace.steps),
        )

    @patch("src.search.rag_pipeline.ask")
    def test_doxycycline_adverse_effects_fall_back_to_verified_extraction(
        self, ask
    ):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Quels sont les effets indésirables de la doxycycline ?",
            trace=trace,
        )

        self.assertIn("nausea, vomiting, diarrhea", answer)
        self.assertIn("Photosensitivity manifested", answer)
        self.assertIn("vaginal candidiasis", answer)
        self.assertNotIn("Clinical manifestations of IH include headache", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertIn(
            "Answered from the verified adverse-effects section",
            " ".join(trace.steps),
        )
        ask.assert_not_called()

    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch("src.search.rag_pipeline.retrieve_documents", return_value=[])
    @patch("src.search.rag_pipeline.ask")
    def test_says_information_is_not_in_local_sources_when_none_are_retrieved(
        self, ask, retrieve_documents, infer
    ):
        answer = rag_pipeline.answer_question("Question sans sources locales sur un médicament")

        self.assertIn(
            "Je ne trouve pas cette information dans les sources locales fournies.",
            answer,
        )
        self.assertIn("Réponse courte:", answer)
        self.assertIn("Sources et autorité:", answer)
        self.assertIn("Confiance:", answer)
        self.assertIn("Limites:", answer)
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
            "Question de recherche sur un médicament",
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
            "Question ordinaire sur un médicament",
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

    def test_vitamin_c_aliases_resolve_in_two_medicine_questions(self):
        resolver = rag_pipeline._load_medicine_resolver()
        for alias in ("vitamine C", "vitamin C", "ascorbic acid"):
            result = resolver.resolve(alias)
            self.assertEqual(result.status, "matched")
            self.assertEqual(result.record.dci, "acide ascorbique")

        self.assertIn(
            "acide ascorbique",
            rag_pipeline._expand_retrieval_query(
                "Do vitamin C and ramipril interact?"
            ),
        )
        answers = rag_pipeline._infer_rule_answers(
            "Do vitamin C and ramipril interact?"
        )
        self.assertEqual(len(answers), 1)
        self.assertNotEqual(answers[0].status, "unknown_medicine")
        self.assertIn("acide ascorbique", answers[0].drugs)
        self.assertIn("ramipril", answers[0].drugs)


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
