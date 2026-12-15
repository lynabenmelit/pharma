import unittest
from unittest.mock import patch

from src.agent import (
    AgentResponseError,
    extract_json_object,
    format_trace,
    retrieve_passages,
    run_agent,
)
from src.llm import LLMUnavailableError
from src.search.rag_pipeline import SourceDocument


DOCUMENT = SourceDocument(
    "dailymed_paracetamol.txt",
    "Les effets indésirables du paracétamol comprennent des nausées.",
    "data/text_clean/dailyMed/dailymed_paracetamol.txt",
)
VERIFIABLE_DOCUMENT = SourceDocument(
    DOCUMENT.title,
    DOCUMENT.content,
    "",
)


class AgentJsonTests(unittest.TestCase):
    def test_extracts_json_from_prose_and_code_fence(self):
        response = (
            "Voici mon choix.\n"
            "```json\n"
            '{"tool":"final_answer","arguments":{"answer":"ok"}}\n'
            "```\n"
            "Bonne journée."
        )

        self.assertEqual(
            extract_json_object(response),
            {"tool": "final_answer", "arguments": {"answer": "ok"}},
        )

    def test_extracts_first_balanced_object_with_braces_in_strings(self):
        response = (
            'Je choisis {"tool":"final_answer","arguments":'
            '{"answer":"La dose est {petite}."}} maintenant.'
        )

        self.assertEqual(
            extract_json_object(response)["arguments"]["answer"],
            "La dose est {petite}.",
        )

    def test_malformed_json_is_rejected(self):
        with self.assertRaises(ValueError):
            extract_json_object("not json")


class AgentLoopTests(unittest.TestCase):
    @patch(
        "src.agent.ask",
        side_effect=[
            LLMUnavailableError(
                "Groq returned HTTP 400: json_validate_failed",
                status_code=400,
            ),
            '{"tool":"final_answer","arguments":{"answer":"No verified claim."}}',
        ],
    )
    def test_retries_provider_json_validation_failure(self, ask):
        result = run_agent("question", max_turns=1)

        self.assertEqual(result.stopped_reason, "final_answer")
        self.assertEqual(ask.call_count, 2)
        self.assertIn("failed JSON validation", ask.call_args_list[1].args[0])

    def test_standalone_search_respects_explicit_anpp_source(self):
        documents = retrieve_passages(
            "According to the ANPP ciprofloxacin leaflet, what is the serum "
            "elimination half-life in people with normal kidney function?",
            mode="bm25",
        )

        self.assertTrue(documents)
        self.assertEqual(
            {document.title for document in documents},
            {"anpp_ciprofloxacine.txt"},
        )

    @patch("src.agent.retrieve_passages", return_value=[VERIFIABLE_DOCUMENT])
    @patch(
        "src.agent.ask",
        side_effect=[
            '{"tool":"search_documents","arguments":{"query":"paracetamol"}}',
            '{"tool":"final_answer","arguments":{"answer":'
            '"Les effets indésirables du paracétamol comprennent des nausées."}}',
        ],
    )
    def test_final_answer_is_verified_and_cited(
        self, ask, retrieve_passages
    ):
        result = run_agent("Quels effets indésirables du paracétamol ?")

        self.assertIn(
            "Les effets indésirables du paracétamol comprennent des nausées.",
            result.answer,
        )
        self.assertIn(f"[{DOCUMENT.title}]", result.answer)
        self.assertFalse(result.citation_report["answer_blocked"])
        self.assertTrue(result.citation_report["citation_appended"])
        self.assertEqual(
            result.citation_report["verified"],
            [DOCUMENT.title],
        )
        self.assertEqual(
            result.to_dict()["citation_report"],
            result.citation_report,
        )
        self.assertIn(
            "Use only source passages returned by the tools",
            ask.call_args_list[0].kwargs["system"],
        )
        self.assertEqual(ask.call_args_list[0].kwargs["temperature"], 0.1)
        self.assertEqual(
            ask.call_args_list[0].kwargs["response_format"],
            {"type": "json_object"},
        )
        self.assertEqual(
            ask.call_args_list[0].kwargs["completion_token_limits"],
            (512, 1024),
        )
        retrieve_passages.assert_called_once()

    @patch("src.agent.retrieve_passages", return_value=[VERIFIABLE_DOCUMENT])
    @patch(
        "src.agent.ask",
        side_effect=[
            '{"tool":"search_documents","arguments":{"query":"paracetamol"}}',
            '{"tool":"final_answer","arguments":{"answer":'
            '"Le paracétamol provoque toujours une insuffisance rénale."}}',
        ],
    )
    def test_unsupported_final_answer_is_blocked(
        self, ask, retrieve_passages
    ):
        result = run_agent("Quels effets indésirables du paracétamol ?")

        self.assertTrue(result.citation_report["answer_blocked"])
        self.assertIn("ne peux pas fournir", result.answer)
        self.assertNotIn("insuffisance rénale", result.answer)
        self.assertTrue(result.citation_report["unsupported_claims"])
        retrieve_passages.assert_called_once()

    @patch("src.agent.retrieve_passages", return_value=[VERIFIABLE_DOCUMENT])
    @patch(
        "src.agent.ask",
        side_effect=[
            '```json\n{"tool":"search_documents",'
            '"arguments":{"query":"paracetamol effets indesirables"}}\n```',
            '{"tool":"get_source_metadata",'
            '"arguments":{"title":"dailymed_paracetamol.txt"}}',
            '{"tool":"final_answer","arguments":{"answer":'
            '"Les effets indésirables du paracétamol comprennent des nausées."}}',
        ],
    )
    def test_multi_step_loop_executes_search_metadata_then_final(
        self, ask, retrieve_passages
    ):
        result = run_agent("Quels effets indésirables du paracétamol ?")

        self.assertEqual(result.stopped_reason, "final_answer")
        self.assertEqual(len(result.turns), 3)
        self.assertEqual(
            [turn.llm_decision.split("(")[0] for turn in result.turns],
            ["search_documents", "get_source_metadata", "final_answer"],
        )
        self.assertEqual([call["tool"] for call in result.tool_calls], [
            "search_documents",
            "get_source_metadata",
        ])
        self.assertEqual(result.documents, [VERIFIABLE_DOCUMENT])
        self.assertIn(f"[{DOCUMENT.title}]", result.answer)
        self.assertFalse(result.citation_report["answer_blocked"])
        retrieve_passages.assert_called_once_with(
            "paracetamol effets indesirables", top_k=5, mode="bm25"
        )
        ask.assert_called()

    @patch("src.agent.retrieve_passages", return_value=[DOCUMENT])
    @patch(
        "src.agent.ask",
        side_effect=[
            "not json",
            '{"tool":"final_answer","arguments":{"answer":"Réponse valide."}}',
        ],
    )
    def test_retries_once_when_the_model_returns_prose(self, ask, retrieve_passages):
        result = run_agent("question", max_turns=2)

        self.assertTrue(result.citation_report["answer_blocked"])
        self.assertIn("ne peux pas fournir", result.answer)
        self.assertEqual(len(result.turns), 1)
        self.assertEqual(ask.call_count, 2)
        retrieve_passages.assert_not_called()

    @patch("src.agent.retrieve_passages", return_value=[DOCUMENT])
    @patch(
        "src.agent.ask",
        return_value=(
            '{"tool":"search_documents","arguments":{"query":"paracetamol"}}'
        ),
    )
    def test_stops_at_max_turns_with_a_safe_fallback(self, ask, retrieve_passages):
        result = run_agent("question", max_turns=2)

        self.assertEqual(result.stopped_reason, "max_turns")
        self.assertEqual(len(result.turns), 2)
        self.assertEqual(result.tool_calls[0]["tool"], "search_documents")
        self.assertRegex(result.answer, r"within 2 turns|limite de 2 tours")
        self.assertEqual(len(result.documents), 1)
        self.assertEqual(ask.call_count, 2)
        retrieve_passages.assert_called()

    @patch("src.agent.retrieve_passages")
    @patch(
        "src.agent.ask",
        return_value='{"tool":"delete_files","arguments":{"query":"x"}}',
    )
    def test_unknown_tool_is_recorded_as_an_error_not_executed(
        self, ask, retrieve_passages
    ):
        result = run_agent("question", max_turns=1)

        self.assertEqual(result.stopped_reason, "max_turns")
        self.assertEqual(result.tool_calls[0]["status"], "error")
        self.assertIn("unsupported tool", result.tool_calls[0]["output"])
        retrieve_passages.assert_not_called()

    @patch("src.agent.ask", return_value="still not json")
    def test_invalid_json_fails_after_retries(self, ask):
        with self.assertRaisesRegex(AgentResponseError, "invalid JSON"):
            run_agent("question", max_turns=1)
        self.assertEqual(ask.call_count, 3)

    @patch("src.agent.retrieve_passages", return_value=[DOCUMENT])
    @patch(
        "src.agent.ask",
        side_effect=[
            '{"tool":"search_documents","arguments":{"query":"paracetamol"}}',
            '{"tool":"final_answer","arguments":{"answer":"ok"}}',
        ],
    )
    def test_format_trace_shows_the_required_three_labels(
        self, ask, retrieve_passages
    ):
        text = format_trace(run_agent("question", max_turns=2))

        self.assertIn("Turn 1", text)
        self.assertIn("LLM decides:", text)
        self.assertIn("Your code does:", text)
        self.assertIn("Observation:", text)
        self.assertIn("Citation verification: blocked", text)
        self.assertRegex(text, r"Final answer: (Short answer|Réponse courte):")
        self.assertIn("Je ne peux pas fournir", text)


if __name__ == "__main__":
    unittest.main()
