import unittest
from types import SimpleNamespace

from tests.run_retrieval_eval import _expected_sources, _matches_expected_source


class RetrievalEvaluationTests(unittest.TestCase):
    def test_refusal_questions_do_not_require_retrieved_sources(self):
        question = {
            "expected_behavior": "refusal",
            "expected_sources": ["amoxicilline"],
        }

        self.assertEqual(_expected_sources(question), [])

    def test_expected_medicine_matches_normalized_document_metadata(self):
        document = SimpleNamespace(
            title="anpp_biofenac_cp25-50_v03.txt",
            drug_norm="diclofenac",
        )

        self.assertTrue(_matches_expected_source("diclofenac", document))


if __name__ == "__main__":
    unittest.main()
