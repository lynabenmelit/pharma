import unittest
from dataclasses import dataclass

from src.verify.citations import enforce_answer_citations, verify_citations


@dataclass(frozen=True)
class DummyDoc:
    title: str
    content: str = ""


class CitationGuardTests(unittest.TestCase):
    def test_keeps_verified_citations_intact(self):
        docs = [DummyDoc("anpp_paracetamol.txt")]
        out, report = enforce_answer_citations(
            "Le paracétamol est contre-indiqué en cas d'hépatite aiguë [anpp_paracetamol.txt].",
            docs,
        )
        self.assertIn("[anpp_paracetamol.txt]", out)
        self.assertEqual(report["verified"], ["anpp_paracetamol.txt"])
        self.assertEqual(report["unsupported"], [])
        self.assertFalse(report["citation_appended"])
        self.assertFalse(report["ungrounded_flagged"])

    def test_appends_available_source_when_citation_missing(self):
        docs = [DummyDoc("ansm_interactions.txt")]
        out, report = enforce_answer_citations(
            "Interaction signalée dans le thésaurus.",
            docs,
        )
        self.assertIn("[ansm_interactions.txt]", out)
        self.assertTrue(report["citation_appended"])
        self.assertEqual(report["verified"], ["ansm_interactions.txt"])
        self.assertTrue(report["ungrounded_flagged"])

    def test_flags_ungrounded_answer_when_no_sources_exist(self):
        out, report = enforce_answer_citations(
            "Affirmation sans source.",
            [],
        )
        self.assertTrue(report["ungrounded_flagged"])
        self.assertIn("Non sourcé", out)

    def test_strict_mode_blocks_unsupported_citation(self):
        docs = [DummyDoc("real_source.txt")]
        with self.assertRaises(ValueError):
            enforce_answer_citations(
                "Claim citing [fake_source.txt].",
                docs,
                strict_ungrounded=True,
            )

    def test_verify_citations_reports_unsupported(self):
        docs = [DummyDoc("known.txt")]
        res = verify_citations("A [known.txt] and B [unknown.txt].", docs)
        self.assertEqual(res["verified"], ["known.txt"])
        self.assertEqual(res["unsupported"], ["unknown.txt"])


if __name__ == "__main__":
    unittest.main()