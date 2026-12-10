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
    def test_sample_interaction_traces_graph_and_flags_removed_citation(
        self, ask, retrieve_documents, infer, source_urls
    ):
        question = _sample_question("Q09")
        document = rag_pipeline.SourceDocument(
            "retrieved_interaction.txt",
            "Extrait local relatif à l'interaction.",
            "data/text/ansm/retrieved_interaction.txt",
        )
        retrieve_documents.return_value = [document]
        triple = GraphTriple(
            "ibuprofene",
            "interacts_with:AD",
            "ramipril",
            "graph_interaction.txt",
        )
        finding = Finding(
            "interaction",
            "AD",
            "ibuprofene",
            "ramipril",
            False,
            "data/text_clean/graph_interaction.txt",
            "Association déconseillée.",
            "3",
            path=("ibuprofene", "interacts_with:AD", "ramipril"),
            triples=(triple,),
        )
        infer.return_value = [RuleAnswer("found", "Interaction trouvée.", (finding,))]
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(question, trace=trace)

        self.assertIn("Niveau déterminé par le graphe", answer)
        self.assertIn("[graph_interaction.txt]", answer)
        self.assertIn("[retrieved_interaction.txt]", answer)
        self.assertNotIn("[missing_source.txt]", answer)
        self.assertEqual(trace.rule_answers[0].findings[0].triples, (triple,))
        self.assertEqual(trace.retrieved_documents, [document])
        self.assertTrue(trace.citation_report["unsupported_citations_removed"])
        self.assertTrue(trace.citation_report["ungrounded_flagged"])
        self.assertIn("Removed unsupported citations.", trace.steps)
        ask.assert_called_once()
        source_urls.assert_called_once()

    @patch("src.search.rag_pipeline._infer_rule_answers", return_value=[])
    @patch("src.search.rag_pipeline.retrieve_documents")
    @patch(
        "src.search.rag_pipeline.ask",
        return_value="La dose maximale est de 300 mg par jour [leaflet.txt].",
    )
    def test_blocks_a_cited_claim_that_is_not_verbatim_source_evidence(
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
        self.assertTrue(trace.citation_report["answer_blocked"])
        self.assertTrue(trace.citation_report["ungrounded_flagged"])
        self.assertEqual(
            trace.citation_report["unsupported_claims"][0]["claim"],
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

        self.assertEqual(
            answer,
            "Je ne trouve pas cette information dans les sources locales fournies.",
        )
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
            citation_report={"answer_blocked": True},
            rule_answers=[SimpleNamespace(findings=[object()])],
            steps=["Blocked an unsupported model claim."],
        )

        self.assertEqual(_result_status(trace), "passed")


if __name__ == "__main__":
    unittest.main()
