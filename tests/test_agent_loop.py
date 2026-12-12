import unittest
from unittest.mock import patch

from src.agent import (
    AgentResponseError,
    extract_json_object,
    format_trace,
    run_agent,
)
from src.search.rag_pipeline import SourceDocument


DOCUMENT = SourceDocument(
    "dailymed_paracetamol.txt",
    "Les effets indésirables du paracétamol comprennent des nausées.",
    "data/text_clean/dailyMed/dailymed_paracetamol.txt",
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
    @patch("src.agent.retrieve_passages", return_value=[DOCUMENT])
    @patch(
        "src.agent.ask",
        side_effect=[
            '```json\n{"tool":"search_documents",'
            '"arguments":{"query":"paracetamol effets indesirables"}}\n```',
            '{"tool":"get_source_metadata",'
            '"arguments":{"title":"dailymed_paracetamol.txt"}}',
            '{"tool":"final_answer","arguments":{"answer":'
            '"Des nausées sont mentionnées [dailymed_paracetamol.txt]."}}',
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
        self.assertEqual(result.documents, [DOCUMENT])
        self.assertIn("nausées", result.answer)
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

        self.assertEqual(result.answer, "Réponse valide.")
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
        self.assertIn("limite de 2 tours", result.answer)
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
        self.assertIn("Final answer: ok", text)


if __name__ == "__main__":
    unittest.main()
