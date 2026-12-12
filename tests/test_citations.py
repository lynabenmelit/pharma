import unittest

from src.search.rag_pipeline import SourceDocument
from src.verify.citations import enforce_answer_citations, verify_citations


class CitationTests(unittest.TestCase):
    def test_accepts_only_retrieved_source_titles(self):
        documents = [
            SourceDocument("a.txt", "A", "data/text_clean/a.txt"),
            SourceDocument("b.txt", "B", "data/text_clean/b.txt"),
        ]

        result = verify_citations("Selon [a.txt] puis [fake.txt].", documents)

        self.assertEqual(result["verified"], ["a.txt"])
        self.assertEqual(result["unsupported"], ["fake.txt"])

    def test_counts_repeated_citations_as_separate_occurrences(self):
        document = SourceDocument("a.txt", "A", "data/text_clean/a.txt")

        result = verify_citations("[a.txt] and [a.txt] and [missing.txt].", [document])

        self.assertEqual(result["cited"], ["a.txt", "a.txt", "missing.txt"])
        self.assertEqual(result["verified"], ["a.txt", "a.txt"])
        self.assertEqual(result["unsupported"], ["missing.txt"])

    def test_extracts_full_width_citation_brackets(self):
        document = SourceDocument("a.txt", "A", "data/text_clean/a.txt")

        result = verify_citations("According to 【a.txt】 and 【fake.txt】.", [document])

        self.assertEqual(result["cited"], ["a.txt", "fake.txt"])
        self.assertEqual(result["verified"], ["a.txt"])
        self.assertEqual(result["unsupported"], ["fake.txt"])

    def test_verifies_bullets_and_does_not_split_par_ex_abbreviation(self):
        source = (
            "• Infections urinaires\n"
            "- Cystite aiguë non compliquée. Dans la cystite aiguë non compliquée\n"
            "CIPROFLOXACINE doit être utilisée uniquement lorsque les autres "
            "antibiotiques sont inappropriés.\n"
            "• Infections gastro-intestinales (par ex. diarrhée du voyageur)\n"
        )
        document = SourceDocument("cipro.txt", source, "")
        answer = (
            "- Cystite aiguë non compliquée. [cipro.txt]\n"
            "- Infections gastro-intestinales "
            "(par ex. diarrhée du voyageur) [cipro.txt]"
        )

        verified, report = enforce_answer_citations(answer, [document])

        self.assertFalse(report["answer_blocked"], report)
        self.assertIn("Cystite aiguë non compliquée.", verified)
        self.assertIn(
            "Infections gastro-intestinales (par ex. diarrhée du voyageur)",
            verified,
        )

    def test_keeps_medicine_form_abbreviations_together(self):
        source = (
            "FORME / DOSAGE\n"
            "PDRE. ET SOLV. SOL. INJ. - 500MG/100MG"
        )
        document = SourceDocument(
            "tabuklav.txt",
            source,
            "",
        )
        answer = "PDRE. ET SOLV. SOL. INJ. - 500MG/100MG [tabuklav.txt]"

        verified, report = enforce_answer_citations(answer, [document])

        self.assertEqual(verified, answer)
        self.assertFalse(report["answer_blocked"], report)


if __name__ == "__main__":
    unittest.main()
