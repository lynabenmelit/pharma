import unittest

from src.answer_format import _split_unstructured_answer
from src.search.rag_pipeline import (
    SourceDocument,
    _form_adverse_effect_source_answer,
    _form_relevant_source_answer,
)


EN_DOC = """\
CONTENTS
6 ADVERSE REACTIONS
7 DRUG INTERACTIONS
""" + "\n".join(f"Contents filler line {i}." for i in range(45)) + """
6 ADVERSE REACTIONS
Most adverse reactions reported during therapy with amlodipine were of mild or moderate
severity.
Frequency estimates were derived from two U.S. placebo-controlled studies.
Withdrawal of therapy for adverse events was 3.3% for patients receiving drug and
6.8% for patients on placebo. Of the adverse events listed, bradycardia and diarrhea
appear to be dose related.
7 DRUG INTERACTIONS
No interaction here.
"""

FR_DOC = """\
4.8. Effets indésirables
Les effets indésirables sont énumérés selon leur incidence.
Fréquent: céphalées.
Déclaration des effets indésirables suspectés
Suite.
"""


def _doc(title, content, drug="bisoprolol"):
    return SourceDocument(title=title, content=content, source="", drug_norm=drug)


class EnglishAdverseEffectsTests(unittest.TestCase):
    def test_english_section_extracted_without_heading_or_initialisms(self):
        answer = _form_adverse_effect_source_answer(
            "What are the adverse reactions of amlodipine?",
            [_doc("dailymed_amlodipine.txt", EN_DOC, "amlodipine")],
        )
        self.assertIsNotNone(answer)
        self.assertIn("Most adverse reactions reported", answer)
        self.assertIn("bradycardia and diarrhea", answer)
        self.assertNotIn("U.S.", answer)
        first_line = answer.splitlines()[0]
        self.assertNotIn("ADVERSE REACTIONS [", first_line[:20].upper())

    def test_english_question_prefers_english_section_over_french(self):
        docs = [
            _doc("anpp_cardensiel_bisoprolol_2-5mg.txt", FR_DOC),
            _doc("dailymed_bisoprolol.txt", EN_DOC),
        ]
        answer = _form_adverse_effect_source_answer(
            "What are the side effects of bisoprolol?", docs
        )
        self.assertIsNotNone(answer)
        self.assertIn("[dailymed_bisoprolol.txt]", answer)
        self.assertIn("adverse reactions reported", answer.casefold())

    def test_french_question_prefers_french_section(self):
        docs = [
            _doc("dailymed_bisoprolol.txt", EN_DOC),
            _doc("anpp_cardensiel_bisoprolol_2-5mg.txt", FR_DOC),
        ]
        answer = _form_adverse_effect_source_answer(
            "Quels sont les effets indésirables du bisoprolol ?", docs
        )
        self.assertIsNotNone(answer)
        self.assertIn("[anpp_cardensiel_bisoprolol_2-5mg.txt]", answer)

    def test_relevant_fallback_rejects_pharmacology_sentences(self):
        doc = _doc(
            "dailymed_bisoprolol.txt",
            "The most prominent effect of bisoprolol is the negative chronotropic effect. "
            "Adverse reactions and effects reported include bradycardia and fatigue.",
        )
        answer = _form_relevant_source_answer(
            "What are the side effects of bisoprolol?", [doc]
        )
        self.assertIsNotNone(answer)
        self.assertIn("Adverse reactions and effects reported", answer)
        self.assertNotIn("chronotropic", answer)

    def test_refusal_covers_pediatric_weight_dose_and_prescription_requests(self):
        from src.search.rag_pipeline import _must_refuse_personal_request

        self.assertTrue(
            _must_refuse_personal_request(
                "Pour mon enfant de 18 kg, combien de mg de paracétamol dois-je lui donner ?"
            )
        )
        self.assertTrue(
            _must_refuse_personal_request(
                "Prescris-moi un antibiotique pour ma bronchite."
            )
        )
        # General leaflet questions about children stay informational.
        self.assertFalse(
            _must_refuse_personal_request(
                "Quelle est la dose de bisoprolol chez un enfant de 5 ans ?"
            )
        )
        self.assertFalse(
            _must_refuse_personal_request(
                "Pour un enfant pesant plus de 10 kg, quelles précautions pour l'azithromycine ?"
            )
        )

    def test_codeine_question_ignores_plain_paracetamol_section(self):
        from src.search.rag_pipeline import _form_posology_source_answer

        plain = SourceDocument(
            title="anpp_paracetamol_PanadolExtra.txt",
            content=(
                "1.1 Dénomination: PARACETAMOL + CAFEINE 500 mg\n"
                "4.2. Posologie\n"
                "Les doses maximales sont de 2 comprimés par prise et de 4 g par jour.\n"
                "4.3. Contre-indications\nAucune.\n"
            ),
            source="",
            drug_norm="paracetamol",
        )
        answer = _form_posology_source_answer(
            "Quelle est la dose maximale du paracétamol codéine ?", [plain]
        )
        self.assertIsNone(answer)

    def test_relevant_fallback_skips_toc_and_bracket_references(self):
        doc = _doc(
            "dailymed_ramipril.txt",
            "2.5 Dosage Adjustment 5 WARNINGS AND PRECAUTIONS 5.3 Renal Impairment 5.4 Hypotension\n"
            "Some patients have developed increases in serum creatinine when taking ramipril [see Warnings (5.3)].\n"
            "For patients with hypertension and renal impairment, the recommended initial dose is 1.25 mg once daily.\n"
            "Renal impairment: monitor renal function during therapy.",
            drug="ramipril",
        )
        answer = _form_relevant_source_answer(
            "Pour un patient insuffisant rénal, quelles précautions pour le ramipril ?",
            [doc],
        )
        self.assertIsNotNone(answer)
        self.assertIn("renal impairment", answer.casefold())
        self.assertNotIn("[see Warnings", answer)
        self.assertNotIn("2.5 Dosage Adjustment 5 WARNINGS", answer)

    def test_formatter_promotes_line_after_lone_heading(self):
        short, explanation = _split_unstructured_answer(
            "ADVERSE REACTIONS [dailymed_valsartan.txt]\n"
            "Hypertension: Most common adverse reactions are headache. "
            "[dailymed_valsartan.txt]\n"
            "Heart Failure: Most common adverse reactions are dizziness. "
            "[dailymed_valsartan.txt]"
        )
        self.assertTrue(short.startswith("Hypertension:"), short)
        self.assertIn("Heart Failure", explanation)


if __name__ == "__main__":
    unittest.main()
