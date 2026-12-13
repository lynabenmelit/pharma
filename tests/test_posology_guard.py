import unittest

from src.search.rag_pipeline import (
    SourceDocument,
    _form_dci_source_answer,
    _form_posology_source_answer,
)


def _doc(title, section):
    content = "4.1. Indications\nQuelque indication.\n" + section + "\n4.3. Contre-indications\nAucune.\n"
    return SourceDocument(title=title, content=content, source="")


class PosologyWrongDrugGuardTests(unittest.TestCase):
    def test_misspelled_drug_does_not_return_another_drugs_dose(self):
        docs = [
            _doc(
                "anpp_cardensiel_bisoprolol_2-5mg.txt",
                "4.2. Posologie\nLa posologie maximale recommandée est de 10 mg une fois par jour.",
            )
        ]
        answer = _form_posology_source_answer(
            "Quelle est la dose maximale de l'amllodipine ?", docs
        )
        self.assertIsNone(answer)

    def test_correct_drug_returns_its_own_dose(self):
        docs = [
            _doc(
                "anpp_amlodipine.txt",
                "4.2. Posologie et mode d'administration\n"
                "Pour l'hypertension, la posologie maximale de 5 mg une fois par jour.",
            )
        ]
        answer = _form_posology_source_answer(
            "Quelle est la dose maximale de l'amlodipine ?", docs
        )
        self.assertIsNotNone(answer)
        self.assertIn("5 mg", answer)
        self.assertIn("[anpp_amlodipine.txt]", answer)

    def test_principe_actif_question_resolves_brand_in_document_body(self):
        doc = SourceDocument(
            title="anpp_amlodipine.txt",
            content=(
                "1.1. Dénomination commerciale\nMIBRAL 5 mg, gélule\n"
                "1.2. Dénomination commune internationale (DCI)\nAmlodipine\n"
            ),
            source="",
        )
        answer = _form_dci_source_answer(
            "Quel est le principe actif de MIBRAL ?", [doc]
        )
        self.assertIsNotNone(answer)
        self.assertTrue(answer.startswith("Amlodipine"))


if __name__ == "__main__":
    unittest.main()
