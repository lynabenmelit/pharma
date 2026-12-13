import unittest

from src.search.rag_pipeline import (
    SourceDocument,
    _form_indication_source_document,
    _form_relevant_source_answer,
    answer_question,
)


DAILYMED_VALSARTAN = """\
FULL PRESCRIBING INFORMATION
1 INDICATIONS AND USAGE
1.1 Hypertension
1.2 Heart Failure
2 DOSAGE AND ADMINISTRATION
Some contents list.
1 INDICATIONS AND USAGE
1.1 Hypertension
Diovan is indicated for the treatment of hypertension, to lower blood pressure in adults
and pediatric patients one year of age and older.
There is no evidence that Diovan provides added benefits when it is used with an adequate dose of an angiotensin converting enzyme
(ACE) inhibitor [see Clinical Studies (14.2)].
1.2 Heart Failure
Diovan is indicated to reduce the risk of hospitalization for heart failure in adult patients
with heart failure (NYHA class II-IV).
2 DOSAGE AND ADMINISTRATION
Take once daily.
"""


class OfflineFallbackTests(unittest.TestCase):
    def test_dailymed_indication_section_is_extracted_and_verified(self):
        doc = SourceDocument(
            title="dailymed_valsartan.txt",
            content=DAILYMED_VALSARTAN,
            source="",
            drug_norm="valsartan",
        )
        extracted = _form_indication_source_document(
            "Dans quelle indication le valsartan est-il utilisé ?", [doc]
        )
        self.assertIsNotNone(extracted)
        self.assertIn("treatment of hypertension", extracted.content)
        # The cross-reference sentence that cannot verify token-exactly
        # must have been dropped instead of blocking the whole section.
        self.assertNotIn("see Clinical Studies", extracted.content)

    def test_indication_question_answers_offline_without_groq(self):
        doc = SourceDocument(
            title="dailymed_valsartan.txt",
            content=DAILYMED_VALSARTAN,
            source="",
            drug_norm="valsartan",
        )
        answer = answer_question(
            "Dans quelle indication le valsartan est-il utilisé ?",
            documents=[doc],
            mode="bm25",
        )
        self.assertIn("hypertension", answer.casefold())
        self.assertIn("[dailymed_valsartan.txt]", answer)
        self.assertNotIn("Groq est indisponible", answer)

    def test_english_posology_from_dailymed_dosage_section(self):
        from src.search.rag_pipeline import _form_posology_source_answer

        doc = SourceDocument(
            title="dailymed_amlodipine.txt",
            content=(
                "2 DOSAGE AND ADMINISTRATION\n"
                "Adults\n"
                "The usual initial antihypertensive oral dose of amlodipine is 5 mg once daily with a maximum dose of\n"
                "10 mg once daily.\n"
                "3 DOSAGE FORMS AND STRENGTHS\n"
                "Tablets 2.5 mg.\n"
            ),
            source="",
            drug_norm="amlodipine",
        )
        answer = _form_posology_source_answer(
            "What is the maximum daily dose of amlodipine?", [doc]
        )
        self.assertIsNotNone(answer)
        self.assertIn("maximum dose of 10 mg once daily", answer)
        self.assertIn("[dailymed_amlodipine.txt]", answer)

    def test_relevant_excerpt_matches_plural_and_synonyms(self):
        doc = SourceDocument(
            title="dzairPharma_valsartan.txt",
            content=(
                "La substance active de ARBITAN 80MG est VALSARTAN (DCI), "
                "selon la nomenclature nationale."
            ),
            source="",
            drug_norm="valsartan",
        )
        answer = _form_relevant_source_answer(
            "Quelle est la composition du valsartan ?", [doc]
        )
        self.assertIsNotNone(answer)
        self.assertIn("VALSARTAN", answer)


if __name__ == "__main__":
    unittest.main()
