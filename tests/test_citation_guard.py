import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from src.verify.citations import enforce_answer_citations, verify_citations


@dataclass(frozen=True)
class DummyDoc:
    title: str
    content: str = ""
    source: str = ""


class CitationGuardTests(unittest.TestCase):
    def test_keeps_verified_citations_intact(self):
        docs = [
            DummyDoc(
                "anpp_paracetamol.txt",
                "Le paracétamol est contre-indiqué en cas d'hépatite aiguë.",
            )
        ]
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
        docs = [
            DummyDoc(
                "ansm_interactions.txt",
                "Interaction signalée dans le thésaurus.",
            )
        ]
        out, report = enforce_answer_citations(
            "Interaction signalée dans le thésaurus.",
            docs,
        )
        self.assertIn("[ansm_interactions.txt]", out)
        self.assertTrue(report["citation_appended"])
        self.assertEqual(report["verified"], ["ansm_interactions.txt"])
        self.assertFalse(report["ungrounded_flagged"])
        self.assertFalse(report["answer_blocked"])

    def test_flags_ungrounded_answer_when_no_sources_exist(self):
        out, report = enforce_answer_citations(
            "Affirmation sans source.",
            [],
        )
        self.assertTrue(report["ungrounded_flagged"])
        self.assertIn("Non sourcé", out)

    def test_strict_mode_blocks_unsupported_citation(self):
        docs = [DummyDoc("real_source.txt", "Supported wording from the source.")]
        with self.assertRaises(ValueError):
            enforce_answer_citations(
                "Unsupported wording citing [fake_source.txt].",
                docs,
                strict_ungrounded=True,
            )

    def test_blocks_paraphrase_even_when_it_cites_a_real_source(self):
        docs = [
            DummyDoc(
                "leaflet.txt",
                "La dose maximale indiquée est de 200 mg par jour.",
            )
        ]

        out, report = enforce_answer_citations(
            "La dose maximale est de 300 mg par jour [leaflet.txt].",
            docs,
        )

        self.assertNotIn("300 mg", out)
        self.assertTrue(report["answer_blocked"])
        self.assertTrue(report["ungrounded_flagged"])
        self.assertEqual(report["claims_checked"], 1)

    def test_does_not_accept_a_claim_that_is_only_a_substring_of_evidence(self):
        docs = [
            DummyDoc(
                "leaflet.txt",
                "Non-oral administration is required.",
            )
        ]

        out, report = enforce_answer_citations(
            "Oral administration is required [leaflet.txt].",
            docs,
        )

        self.assertNotIn("Oral administration is required", out)
        self.assertTrue(report["answer_blocked"])

    def test_auto_cites_only_an_exact_source_sentence(self):
        docs = [
            DummyDoc(
                "meloxicam.txt",
                "Comprimés dosés à 7,5 mg et 15 mg.",
            )
        ]

        out, report = enforce_answer_citations(
            "Comprimés dosés à 7,5 mg et 15 mg.",
            docs,
        )

        self.assertEqual(out, "Comprimés dosés à 7,5 mg et 15 mg. [meloxicam.txt]")
        self.assertTrue(report["citation_appended"])
        self.assertEqual(report["claims_supported"], 1)

    def test_recovers_full_sentences_from_live_q01_claims(self):
        source_15 = (
            "MELOX 15MG est un médicament sous forme de comprime dont la "
            "substance active est MELOXICAM, produit par le\n"
            "laboratoire MEDOCHEMIE LTD (CHYPRE)."
        )
        source_7_5 = (
            "MELOX 7,5MG est un médicament sous forme de comprime dont la "
            "substance active est MELOXICAM, produit par le\n"
            "laboratoire MEDOCHEMIE LTD (CHYPRE)."
        )
        docs = [
            DummyDoc("meloxicam15.txt", source_15),
            DummyDoc("meloxicam7,5.txt", source_7_5),
        ]
        answer, report = enforce_answer_citations(
            "MELOX\u202f15\u202fMG est un médicament sous forme de comprime "
            "dont la substance active est MELOXICAM\u202f… "
            "[meloxicam15.txt]\n"
            "FORME\u202f/\u202fDOSAGE:\u202fCOMPRIME\u202f‑\u202f15\u202fMG "
            "[meloxicam15.txt]\n"
            "MELOX\u202f7,5\u202fMG est un médicament sous forme de comprime "
            "dont la substance active est MELOXICAM\u202f… "
            "[meloxicam7,5.txt]\n"
            "FORME\u202f/\u202fDOSAGE:\u202fCOMPRIME\u202f‑\u202f7,5\u202fMG "
            "[meloxicam7,5.txt]",
            docs,
        )

        self.assertEqual(
            answer,
            " ".join(source_15.split()) + " [meloxicam15.txt]\n"
            + " ".join(source_7_5.split()) + " [meloxicam7,5.txt]",
        )
        self.assertFalse(report["answer_blocked"])
        self.assertEqual(report["source_sentences_recovered"], 2)

    def test_does_not_recover_a_fabricated_quoted_fragment(self):
        docs = [
            DummyDoc(
                "meloxicam.txt",
                "MELOX 15MG est un médicament sous forme de comprime.",
            )
        ]

        answer, report = enforce_answer_citations(
            "La notice indique : «MELOX 15MG ne présente aucun risque» "
            "[meloxicam.txt]",
            docs,
        )

        self.assertTrue(report["answer_blocked"])
        self.assertIn("ne peux pas fournir", answer)

    def test_verifies_exact_claims_against_full_retrieved_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "data" / "text" / "leaflet.txt"
            source.parent.mkdir(parents=True)
            source.write_text(
                "Section\nLa dose est indiquée dans cette notice\nofficielle.",
                encoding="utf-8",
            )
            document = DummyDoc(
                "leaflet.txt",
                "Un extrait différent de la notice.",
                "data/text/leaflet.txt",
            )

            with patch("src.verify.citations.PROJECT_ROOT", root):
                out, report = enforce_answer_citations(
                    "La dose est indiquée dans cette notice officielle. "
                    "[leaflet.txt]",
                    [document],
                )

        self.assertIn("La dose est indiquée", out)
        self.assertFalse(report["answer_blocked"])
        self.assertEqual(report["claims_supported"], 1)

    def test_does_not_read_source_files_outside_local_text_roots(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "private.txt"
            source.write_text("Unsupported claim from outside the corpus.", encoding="utf-8")
            document = DummyDoc(
                "leaflet.txt",
                "",
                "private.txt",
            )

            with patch("src.verify.citations.PROJECT_ROOT", root):
                out, report = enforce_answer_citations(
                    "Unsupported claim from outside the corpus. [leaflet.txt]",
                    [document],
                )

        self.assertNotIn("Unsupported claim from outside", out)
        self.assertTrue(report["answer_blocked"])

    def test_verify_citations_reports_unsupported(self):
        docs = [DummyDoc("known.txt")]
        res = verify_citations("A [known.txt] and B [unknown.txt].", docs)
        self.assertEqual(res["verified"], ["known.txt"])
        self.assertEqual(res["unsupported"], ["unknown.txt"])


if __name__ == "__main__":
    unittest.main()