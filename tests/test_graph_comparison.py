import unittest

from src.search.rag_pipeline import _infer_rule_answers
from tests.run_graph_comparison import QUESTIONS


class GraphComparisonTests(unittest.TestCase):
    def test_case_set_has_ten_questions_and_five_multi_hop_cases(self):
        question_ids = [question_id for question_id, _, _ in QUESTIONS]
        case_types = [case_type for _, _, case_type in QUESTIONS]

        self.assertEqual(len(question_ids), 10)
        self.assertEqual(len(set(question_ids)), 10)
        self.assertEqual(case_types.count("direct"), 5)
        self.assertEqual(case_types.count("multi_hop"), 5)

    def test_every_case_resolves_to_the_expected_graph_path_depth(self):
        for question_id, question, case_type in QUESTIONS:
            with self.subTest(question_id=question_id):
                rule_answers = _infer_rule_answers(question)
                self.assertTrue(rule_answers)
                self.assertTrue(all(
                    answer.status == "found" and answer.findings
                    for answer in rule_answers
                ))
                triple_counts = [
                    len(finding.triples)
                    for answer in rule_answers
                    for finding in answer.findings
                ]

                if case_type == "multi_hop":
                    self.assertTrue(any(count >= 3 for count in triple_counts))
                else:
                    self.assertTrue(all(count == 1 for count in triple_counts))


if __name__ == "__main__":
    unittest.main()
