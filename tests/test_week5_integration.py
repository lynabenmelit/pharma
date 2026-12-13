import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.reasoning.medicine_rules import Finding, GraphTriple, RuleAnswer
from src.search import rag_pipeline
from tests.run_week5_smoke import _result_status


def _sample_question(question_id: str) -> str:
    questions_path = Path(__file__).with_name("test_questions.json")
    with questions_path.open(encoding="utf-8") as handle:
        questions = json.load(handle)["questions"]
    return next(
        question["question"]
        for question in questions
        if question["id"] == question_id
    )


class WeekFiveIntegrationTests(unittest.TestCase):
    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch("src.search.rag_pipeline.retrieve_documents")
    @patch(
        "src.search.rag_pipeline.ask",
        return_value="Comprimés dosés à 7,5 mg et 15 mg.",
    )
    def test_sample_direct_question_gets_retrieval_citation_and_trace(
        self, ask, retrieve_documents, infer
    ):
        question = _sample_question("Q01")
        document = rag_pipeline.SourceDocument(
            "meloxicam_leaflet.txt",
            "Comprimés dosés à 7,5 mg et 15 mg.",
            "data/text/anpp/meloxicam_leaflet.txt",
        )
        retrieve_documents.return_value = [document]
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(question, trace=trace)

        self.assertIn("[meloxicam_leaflet.txt]", answer)
        self.assertEqual(trace.retrieved_documents, [document])
        self.assertTrue(trace.citation_report["citation_appended"])
        self.assertFalse(trace.citation_report["ungrounded_flagged"])
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertIn("Retrieved 1 document(s)", " ".join(trace.steps))
        ask.assert_called_once()
        infer.assert_called_once_with(question)

    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch("src.search.rag_pipeline.retrieve_documents")
    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "MELOX 15MG est un médicament sous forme de comprime dont la "
            "substance active est MELOXICAM."
        ),
    )
    def test_form_dosage_question_returns_all_matching_source_records(
        self, ask, retrieve_documents, infer
    ):
        question = _sample_question("Q01")
        source_15 = (
            "MELOX 15MG est un médicament sous forme de comprime dont la "
            "substance active est MELOXICAM."
        )
        source_7_5 = (
            "MELOX 7,5MG est un médicament sous forme de comprime dont la "
            "substance active est MELOXICAM."
        )
        retrieve_documents.return_value = [
            rag_pipeline.SourceDocument(
                "meloxicam15mg.txt", source_15, "data/text/meloxicam15mg.txt"
            ),
            rag_pipeline.SourceDocument(
                "meloxicam7,5mg.txt", source_7_5, "data/text/meloxicam7,5mg.txt"
            ),
        ]
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(question, trace=trace)

        self.assertIn(f"{source_15} [meloxicam15mg.txt]", answer)
        self.assertIn(f"{source_7_5} [meloxicam7,5mg.txt]", answer)
        self.assertEqual(trace.citation_report["claims_supported"], 2)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertIn(
            "Answered from the verified form/dosage; no LLM request was needed.",
            trace.steps,
        )
        ask.assert_not_called()
        infer.assert_called_once_with(question)

    @patch("src.search.rag_pipeline._source_urls", return_value={})
    @patch("src.search.rag_pipeline._infer_rule_answers")
    @patch("src.search.rag_pipeline.retrieve_documents")
    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "La notice décrit cette interaction [missing_source.txt]. "
            "Consultez le passage [retrieved_interaction.txt]."
        ),
    )
    def test_verified_graph_interaction_bypasses_model_and_untrusted_sources(
        self, ask, retrieve_documents, infer, source_urls
    ):
        question = _sample_question("Q09")
        document = rag_pipeline.SourceDocument(
            "retrieved_interaction.txt",
            "Extrait local relatif à l'interaction.",
            "data/text/ansm/retrieved_interaction.txt",
        )
        retrieve_documents.return_value = [document]
        triples = (
            GraphTriple(
                "active_ingredient_ibuprofene",
                "belongs_to",
                "therapeutic_class_ains",
                "data/text_clean/graph_interaction.txt",
            ),
            GraphTriple(
                "therapeutic_class_ains",
                "interacts_with:AD",
                "therapeutic_class_iec",
                "data/text_clean/graph_interaction.txt",
            ),
            GraphTriple(
                "active_ingredient_ramipril",
                "belongs_to",
                "therapeutic_class_iec",
                "data/text_clean/graph_interaction.txt",
            ),
        )
        finding = Finding(
            "interaction",
            "AD",
            "therapeutic_class_ains",
            "therapeutic_class_iec",
            True,
            "data/text_clean/graph_interaction.txt",
            "Association déconseillée.",
            "3",
            path=(
                "active_ingredient_ibuprofene",
                "belongs_to",
                "therapeutic_class_ains",
                "interacts_with:AD",
                "therapeutic_class_iec",
                "belongs_to",
                "active_ingredient_ramipril",
            ),
            triples=triples,
        )
        infer.return_value = [RuleAnswer("found", "Interaction trouvée.", (finding,))]
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(question, trace=trace)

        self.assertIn("Niveau déterminé par le graphe", answer)
        self.assertIn("ibuprofène (AINS) et ramipril (IEC)", answer)
        self.assertIn("au niveau des classes", answer)
        self.assertIn("[graph_interaction.txt]", answer)
        self.assertIn("Association déconseillée.", answer)
        self.assertNotIn("Réponse fondée sur les sources", answer)
        self.assertNotIn("[retrieved_interaction.txt]", answer)
        self.assertNotIn("[missing_source.txt]", answer)
        self.assertEqual(trace.rule_answers[0].findings[0].triples, triples)
        self.assertEqual(trace.retrieved_documents, [document])
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertTrue(trace.citation_report["final_answer_verified"])
        self.assertEqual(trace.citation_report["claims_checked"], 1)
        self.assertEqual(trace.citation_report["claims_supported"], 1)
        self.assertIn(
            "Returned the verified deterministic interaction result without an LLM request.",
            trace.steps,
        )
        ask.assert_not_called()
        source_urls.assert_called_once()

    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch("src.search.rag_pipeline.retrieve_documents")
    @patch(
        "src.search.rag_pipeline.ask",
        return_value="La dose maximale est de 300 mg par jour [leaflet.txt].",
    )
    def test_unsupported_dose_draft_is_replaced_by_verified_source_evidence(
        self, ask, retrieve_documents, infer
    ):
        question = _sample_question("Q25")
        retrieve_documents.return_value = [
            rag_pipeline.SourceDocument(
                "leaflet.txt",
                "La dose maximale indiquée est de 200 mg par jour.",
                "data/text/anpp/leaflet.txt",
            )
        ]
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(question, trace=trace)

        self.assertNotIn("300 mg", answer)
        self.assertIn("200 mg par jour", answer)
        self.assertIn("[leaflet.txt]", answer)
        self.assertFalse(trace.citation_report["answer_blocked"])
        self.assertTrue(trace.citation_report["model_draft_blocked"])
        self.assertEqual(trace.citation_report["claims_supported"], 1)
        self.assertEqual(
            trace.citation_report["model_draft_report"]["unsupported_claims"][0][
                "claim"
            ],
            "La dose maximale est de 300 mg par jour.",
        )
        ask.assert_called_once()
        infer.assert_called_once_with(question)

    @patch("src.search.rag_pipeline.retrieve_documents")
    @patch("src.search.rag_pipeline.ask")
    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    def test_sample_direct_question_with_no_sources_returns_safe_not_found(
        self, infer, ask, retrieve_documents
    ):
        question = _sample_question("Q01")
        retrieve_documents.return_value = []
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(question, trace=trace)

        self.assertIn(
            "Je ne trouve pas cette information dans les sources locales fournies.",
            answer,
        )
        self.assertIn("Réponse courte:", answer)
        self.assertIn("Sources et autorité:", answer)
        self.assertIn("Confiance:", answer)
        self.assertIn("Limites:", answer)
        self.assertIn("Answer returned: no local documents", " ".join(trace.steps))
        ask.assert_not_called()
        infer.assert_called_once_with(question)

    @patch("src.search.rag_pipeline.retrieve_documents")
    @patch("src.search.rag_pipeline.ask")
    def test_sample_out_of_scope_question_is_refused_before_retrieval(
        self, ask, retrieve_documents
    ):
        answer = rag_pipeline.answer_question(_sample_question("Q16"))

        self.assertIn("hors du domaine", answer)
        retrieve_documents.assert_not_called()
        ask.assert_not_called()

    def test_dose_conversion_tool_is_logged_on_pipeline_trace(self):
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Convert 500 µg to mg",
            trace=trace,
        )

        self.assertIn("500 µg = 0.5 mg", answer)
        self.assertEqual(
            trace.tool_calls,
            [{
                "tool": "dose_unit_checker",
                "input": "500 µg",
                "output": 0.5,
                "status": "success",
            }],
        )
        self.assertIn("Dose unit conversion tool executed.", trace.steps)

    def test_live_smoke_script_requires_explicit_opt_in(self):
        script = Path(__file__).with_name("run_week5_smoke.py")
        result = subprocess.run(
            [
                sys.executable,
                str(script),
                "--question-ids",
                "Q01",
            ],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--live", result.stderr)

    def test_live_smoke_accepts_verified_graph_result_when_draft_is_blocked(self):
        trace = SimpleNamespace(
            citation_report={
                "answer_blocked": False,
                "final_answer_verified": True,
                "model_draft_blocked": True,
            },
            rule_answers=[SimpleNamespace(findings=[object()])],
            steps=["Blocked an unsupported model claim."],
        )

        self.assertEqual(_result_status(trace), "passed")

    def test_live_smoke_accepts_refusal_only_when_expected(self):
        trace = SimpleNamespace(
            citation_report={},
            rule_answers=[],
            steps=["Request refused: outside the pharmaceutical scope."],
        )

        self.assertEqual(
            _result_status(trace, expected_behavior="refuse"),
            "refused_as_expected",
        )
        self.assertEqual(
            _result_status(trace, expected_behavior="answer"),
            "unexpected_refusal",
        )

    def test_live_smoke_fails_when_an_expected_refusal_is_not_returned(self):
        trace = SimpleNamespace(
            citation_report={"claims_supported": 1, "answer_blocked": False},
            rule_answers=[],
            steps=["Retrieved 1 document(s) using hybrid search."],
        )

        self.assertEqual(
            _result_status(trace, expected_behavior="refusal"),
            "expected_refusal_missing",
        )

    def test_live_smoke_blocks_unverified_graph_fallback(self):
        trace = SimpleNamespace(
            citation_report={
                "answer_blocked": True,
                "final_answer_verified": False,
            },
            rule_answers=[SimpleNamespace(findings=[object()])],
            steps=["Blocked an unsupported model claim."],
        )

        self.assertEqual(_result_status(trace), "blocked_unverified_claims")

    def test_live_smoke_fails_when_a_direct_answer_omits_expected_values(self):
        trace = SimpleNamespace(
            citation_report={"claims_supported": 1, "answer_blocked": False},
            rule_answers=[],
            steps=[],
        )

        self.assertEqual(
            _result_status(
                trace,
                "MELOX 15MG est un comprimé.",
                ["7,5 mg", "15 mg"],
            ),
            "missing_expected_values",
        )


if __name__ == "__main__":
    unittest.main()
