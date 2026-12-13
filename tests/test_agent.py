import unittest
from unittest.mock import patch

from src.agent import plan_and_search_documents
from src.search import rag_pipeline
from src.search.rag_pipeline import SourceDocument


class AgentSearchTests(unittest.TestCase):
    def test_expands_side_effect_terms_between_english_and_french(self):
        english_query = rag_pipeline._expand_retrieval_query(
            "paracetamol leaflet side effects"
        )
        french_query = rag_pipeline._expand_retrieval_query(
            "effets indésirables du paracétamol"
        )

        self.assertIn("effets secondaires", english_query)
        self.assertIn("effets indesirables", english_query)
        self.assertIn("side effects", french_query)
        self.assertIn("adverse reactions", french_query)

    @patch("src.search.rag_pipeline._source_urls", return_value={})
    @patch("src.search.rag_pipeline._retrieve_candidates")
    def test_explicit_medicine_query_filters_other_drug_passages(
        self, retrieve_candidates, source_urls
    ):
        retrieve_candidates.return_value = [
            {
                "source": "data/text_clean/dailyMed/dailymed_azithromycin.txt",
                "text": "Possible side effects of azithromycin.",
                "drug_norm": "azithromycin",
            },
            {
                "source": "data/text_clean/dailyMed/dailymed_losartan.txt",
                "text": "Possible side effects of losartan.",
                "drug_norm": "losartan",
            },
            {
                "source": "data/text_clean/dailyMed/paracetamol_codien.txt",
                "text": "Possible side effects of paracetamol and codeine.",
                "drug_norm": "paracetamol codeine",
            },
            {
                "source": "data/text_clean/dailyMed/dailymed_paracetamol.txt",
                "text": "Possible side effects of paracetamol.",
                "drug_norm": "paracetamol",
            },
        ]

        passages = rag_pipeline.retrieve_passages(
            "paracetamol side effects",
            top_k=5,
        )

        self.assertEqual(
            [passage.title for passage in passages],
            ["dailymed_paracetamol.txt"],
        )
        retrieve_candidates.assert_called_once_with(
            "paracetamol side effects effets secondaires effets indesirables",
            40,
            "bm25",
            0.5,
        )

    @patch("src.search.rag_pipeline._source_urls", return_value={})
    @patch("src.search.rag_pipeline._retrieve_candidates")
    def test_product_name_query_keeps_only_matching_brand_sources(
        self, retrieve_candidates, source_urls
    ):
        retrieve_candidates.return_value = [
            {
                "source": "data/text_clean/dailyMed/dailymed_azithromycin.txt",
                "text": "Possible side effects.",
                "drug_norm": "azithromycin",
            },
            {
                "source": "data/text_clean/anpp/anpp_paracetamol_PanadolExtra.txt",
                "text": "Effets indésirables de Panadol Extra.",
                "drug_norm": "paracetamol",
            },
            {
                "source": "data/text_clean/dailyMed/dailymed_paracetamol.txt",
                "text": "Possible side effects of paracetamol.",
                "drug_norm": "paracetamol",
            },
        ]

        passages = rag_pipeline.retrieve_passages(
            "Quels effets indésirables la notice du Panadol Extra mentionne-t-elle ?",
            top_k=5,
        )

        self.assertEqual(
            [passage.title for passage in passages],
            ["anpp_paracetamol_PanadolExtra.txt"],
        )

    @patch("src.search.rag_pipeline._source_urls", return_value={})
    @patch("src.search.rag_pipeline._retrieve_candidates")
    def test_adverse_effect_query_prioritizes_matching_leaflet_section(
        self, retrieve_candidates, source_urls
    ):
        source = "data/text_clean/anpp/anpp_paracetamol_PanadolExtra.txt"
        retrieve_candidates.return_value = [
            {
                "source": source,
                "text": "Panadol Extra est un analgésique.",
                "drug_norm": "paracetamol",
                "chunk_index": 1,
            },
            {
                "source": source,
                "text": "4.8. Effets indésirables. Fréquence des réactions.",
                "drug_norm": "paracetamol",
                "chunk_index": 9,
            },
            {
                "source": source,
                "text": "Douleur abdominale. Nausées. Vomissement.",
                "drug_norm": "paracetamol",
                "chunk_index": 10,
            },
            {
                "source": source,
                "text": "Effets liés à la caféine. 4.9. Surdosage.",
                "drug_norm": "paracetamol",
                "chunk_index": 11,
            },
        ]

        passages = rag_pipeline.retrieve_passages(
            "Quels effets indésirables la notice du Panadol Extra mentionne-t-elle ?",
            top_k=3,
        )

        self.assertEqual(
            [passage.content for passage in passages],
            [
                "4.8. Effets indésirables. Fréquence des réactions.",
                "Douleur abdominale. Nausées. Vomissement.",
                "Effets liés à la caféine. 4.9. Surdosage.",
            ],
        )

    @patch("src.search.rag_pipeline._retrieve_candidates")
    @patch("src.search.rag_pipeline._source_urls", return_value={})
    def test_passage_retrieval_returns_no_more_than_the_requested_limit(
        self, source_urls, retrieve_candidates
    ):
        candidates = [
            {"source": f"data/text/source{index}.txt", "text": f"Passage {index}"}
            for index in range(6)
        ]
        retrieve_candidates.return_value = candidates

        passages = rag_pipeline.retrieve_passages("question", top_k=5)

        self.assertEqual(len(passages), 5)
        self.assertEqual(
            [passage.content for passage in passages],
            [f"Passage {index}" for index in range(5)],
        )
        retrieve_candidates.assert_called_once_with("question", 40, "bm25", 0.5)

    @patch("src.agent.retrieve_passages")
    @patch("src.agent.ask", return_value='{"tool":"search_documents","query":"ibuprofene"}')
    def test_executes_only_the_selected_search_with_five_passages(
        self, ask, retrieve_passages
    ):
        documents = [
            SourceDocument(
                "notice.txt",
                f"Passage {index}",
                f"data/text/notice{index}.txt",
            )
            for index in range(5)
        ]
        retrieve_passages.return_value = documents

        query, results = plan_and_search_documents(
            "Que dit la notice sur l'ibuprofène ?", mode="hybrid"
        )

        self.assertEqual(
            query,
            "ibuprofene Que dit la notice sur l'ibuprofène ?",
        )
        self.assertEqual(results, documents)
        retrieve_passages.assert_called_once_with(
            "ibuprofene Que dit la notice sur l'ibuprofène ?",
            top_k=5,
            mode="hybrid",
        )
        ask.assert_called_once()

    @patch("src.agent.retrieve_passages")
    @patch(
        "src.agent.ask",
        return_value=(
            '{"tool":"search_documents","query":'
            '"Quels effets indésirables la notice du Panadol Extra mentionne-t-elle ?"}'
        ),
    )
    def test_does_not_repeat_question_when_agent_query_is_identical(
        self, ask, retrieve_passages
    ):
        question = "Quels effets indésirables la notice du Panadol Extra mentionne-t-elle ?"

        query, _ = plan_and_search_documents(question)

        self.assertEqual(query, question)
        retrieve_passages.assert_called_once_with(
            question,
            top_k=5,
            mode="bm25",
        )

    @patch("src.agent.retrieve_passages")
    @patch("src.agent.ask", return_value='{"tool":"delete_files","query":"x"}')
    def test_rejects_tools_not_on_the_allowlist(self, ask, retrieve_passages):
        with self.assertRaisesRegex(RuntimeError, "unsupported tool"):
            plan_and_search_documents("question")
        retrieve_passages.assert_not_called()

    @patch("src.agent.retrieve_passages")
    @patch("src.agent.ask", return_value="not json")
    def test_rejects_malformed_tool_calls(self, ask, retrieve_passages):
        with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
            plan_and_search_documents("question")
        retrieve_passages.assert_not_called()

    @patch("src.agent.retrieve_passages")
    @patch(
        "src.agent.ask",
        return_value='{"tool":"search_documents","query":"  "}',
    )
    def test_rejects_empty_search_queries(self, ask, retrieve_passages):
        with self.assertRaisesRegex(RuntimeError, "non-empty string"):
            plan_and_search_documents("question")
        retrieve_passages.assert_not_called()

    def test_agent_search_is_followed_by_the_existing_citation_checks(self):
        document = SourceDocument(
            "notice.txt",
            "La notice décrit cette information.",
            "data/text/notice.txt",
        )
        trace = rag_pipeline.ExecutionTrace()

        with (
            patch("src.search.rag_pipeline._infer_rule_answers", return_value=[]),
            patch(
                "src.agent.ask",
                return_value=(
                    '{"tool":"search_documents","query":"notice information"}'
                ),
            ),
            patch("src.agent.retrieve_passages", return_value=[document]),
            patch(
                "src.search.rag_pipeline.ask",
                return_value="La notice décrit cette information.",
            ),
        ):
            answer = rag_pipeline.answer_question(
                "Que dit la notice ?",
                trace=trace,
                agent_mode=True,
            )

        self.assertIn(
            "La notice décrit cette information. [notice.txt]",
            answer,
        )
        self.assertIn("Réponse courte:", answer)
        self.assertIn("Sources et autorité:", answer)
        self.assertIn("Confiance:", answer)
        self.assertIn("Limites:", answer)
        self.assertEqual(trace.retrieved_documents, [document])
        self.assertEqual(
            trace.tool_calls,
            [{
                "tool": "search_documents",
                "input": "notice information Que dit la notice ?",
                "output": "1 passage(s) returned",
                "status": "success",
            }],
        )
        self.assertFalse(trace.citation_report["answer_blocked"])

    def test_refusals_happen_before_the_agent_can_search(self):
        with (
            patch("src.agent.ask") as plan,
            patch("src.agent.retrieve_passages") as retrieve,
        ):
            answer = rag_pipeline.answer_question(
                "Écris-moi un poème.",
                agent_mode=True,
            )

        self.assertIn("hors du domaine", answer)
        plan.assert_not_called()
        retrieve.assert_not_called()

    def test_medicine_selection_request_is_refused_before_agent_search(self):
        questions = (
            "I want to buy a medicine.",
            "Quel médicament dois-je acheter pour une personne malade ?",
            "Une personne est malade, quel médicament me proposes-tu ?",
        )
        with (
            patch("src.agent.ask") as plan,
            patch("src.agent.retrieve_passages") as agent_search,
            patch("src.search.rag_pipeline.retrieve_documents") as regular_search,
        ):
            for question in questions:
                for agent_mode in (False, True):
                    with self.subTest(question=question, agent_mode=agent_mode):
                        answer = rag_pipeline.answer_question(
                            question,
                            agent_mode=agent_mode,
                        )
                        self.assertEqual(
                            answer,
                            "Je ne peux pas vous recommander un médicament : "
                            "cela relève d'un avis médical personnalisé. Je vous "
                            "conseille de consulter un médecin ou un pharmacien.",
                        )
        plan.assert_not_called()
        agent_search.assert_not_called()
        regular_search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
