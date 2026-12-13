import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.reasoning.medicine_rules import MedicineRules
from src.search import rag_pipeline

GRAPH = Path(__file__).resolve().parents[1] / \
    "data" / "graph" / "triples_merged.csv"
ING = "active_ingredient_"
CLS = "therapeutic_class_"


class StubResolver:
    records = []

    def resolve(self, name):
        return SimpleNamespace(status="unknown", record=None)


@unittest.skipUnless(GRAPH.is_file(), "triples_merged.csv not generated")
class TestRealGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = MedicineRules(StubResolver(), GRAPH)

    def test_interaction_rows_were_loaded(self):
        self.assertTrue(self.rules.interaction_rows,
                        "no interacts_with:<LEVEL> rows loaded: check the relation format")

    def test_direct_interactions_are_found_with_their_level(self):
        for row in self.rules.interaction_rows:
            s, o = row["subject"], row["object"]
            if s.startswith(ING) and o.startswith(ING):
                a = self.rules.check_interaction(
                    s.removeprefix(ING), o.removeprefix(ING))
                self.assertEqual(a.status, "found", (s, o))
                self.assertIn(row["relation"].split(":", 1)[
                              1], {f.level for f in a.findings})

    def test_class_level_interactions_are_found(self):
        members = {}
        for ing, classes in self.rules.drug_to_classes.items():
            for c in classes:
                members.setdefault(c, []).append(ing)
        for row in self.rules.interaction_rows:
            s, o = row["subject"], row["object"]
            for cls_id, ing_id in ((s, o), (o, s)):
                if cls_id.startswith(CLS) and ing_id.startswith(ING) and cls_id in members:
                    member = members[cls_id][0]
                    a = self.rules.check_interaction(
                        member.removeprefix(ING), ing_id.removeprefix(ING))
                    self.assertEqual(a.status, "found",
                                     (member, ing_id, cls_id))

    def test_q09_ibuprofen_ramipril_precaution_is_in_source_graph(self):
        answer = self.rules.check_interaction("ibuprofene", "ramipril")

        self.assertEqual(answer.status, "found")
        self.assertEqual(answer.findings[0].level, "PE")
        self.assertTrue(answer.findings[0].class_level)
        self.assertIn(
            "ansm_thesaurus_interactions_2023-09.txt",
            answer.findings[0].source_file,
        )

    def test_diclofenac_valsartan_precaution_is_in_source_graph(self):
        answer = self.rules.check_interaction("diclofenac", "valsartan")

        self.assertEqual(answer.status, "found")
        self.assertEqual(answer.findings[0].level, "PE")
        self.assertTrue(answer.findings[0].class_level)
        self.assertIn(
            "ansm_thesaurus_interactions_2023-09.txt",
            answer.findings[0].source_file,
        )

    def test_q11_spironolactone_enalapril_uses_class_level_ansm_interaction(self):
        questions_path = Path(__file__).with_name("test_questions.json")
        with questions_path.open(encoding="utf-8") as questions_file:
            question = next(
                item
                for item in json.load(questions_file)["questions"]
                if item["id"] == "Q11"
            )
        self.assertEqual(question["collection_date"], "")
        self.assertNotIn(
            "insuffisance cardiaque sévère",
            question["expected_answer"].casefold(),
        )

        trace = rag_pipeline.ExecutionTrace()
        with patch("src.search.rag_pipeline._source_urls", return_value={}):
            answer_text = rag_pipeline.answer_question(
                question["question"],
                documents=[],
                trace=trace,
            )

        self.assertEqual(len(trace.rule_answers), 1)
        answer = trace.rule_answers[0]
        self.assertEqual(answer.status, "found")
        self.assertEqual(answer.findings[0].level, "AD")
        self.assertEqual(
            {finding.level for finding in answer.findings},
            {"AD", "PE"},
        )
        self.assertTrue(all(finding.class_level for finding in answer.findings))
        self.assertTrue(
            all(
                "ansm_thesaurus_interactions_2023-09.txt" in finding.source_file
                for finding in answer.findings
            )
        )
        findings_by_level = {
            finding.level: finding for finding in answer.findings
        }
        self.assertIn("si l'association est justifiée", findings_by_level["AD"].passage)
        self.assertIn("kaliémie", findings_by_level["AD"].passage)
        self.assertIn("12,5 mg", findings_by_level["PE"].passage)
        self.assertIn("hypokaliémie", findings_by_level["PE"].passage)
        self.assertIn("Association déconseillée", answer_text)
        self.assertIn("Précaution d'emploi", answer_text)
        self.assertIn("Sources et autorité:", answer_text)
        self.assertIn("autorité: ANSM", answer_text)
        self.assertIn("version: Thesaurus September 2023", answer_text)
        self.assertIn("collecte: 11/12/2026", answer_text)
        self.assertIn("fonction rénale", answer_text)
        self.assertNotIn("Non trouvé", answer_text)

    def test_missing_path_is_not_found_never_safe(self):
        ings = sorted(
            i for i in self.rules.known_ids if i.startswith(ING))[:40]
        for i, x in enumerate(ings):
            for y in ings[i + 1:]:
                a = self.rules.check_interaction(
                    x.removeprefix(ING), y.removeprefix(ING))
                if a.status == "not_found_in_sources":
                    self.assertIn("Non trouvé", a.message)
                    self.assertNotIn("sûr", a.message.lower())
                    return
        self.skipTest("every sampled pair has an interaction")

    def test_unknown_medicine(self):
        self.assertEqual(self.rules.check_interaction("zzz_inconnu", "paracetamol").status,
                         "unknown_medicine")


if __name__ == "__main__":
    unittest.main()
