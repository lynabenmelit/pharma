import csv
import unittest
from pathlib import Path

import pandas as pd

from src.normalize.normalizer import MedicineResolver


class NameNormalizationEvaluationTests(unittest.TestCase):
    def test_evaluates_at_least_40_realistic_name_inputs(self):
        root = Path(__file__).resolve().parents[1]
        frame = pd.read_csv(root / "data" / "medicaments_clean.csv")
        resolver = MedicineResolver.from_dataframe(frame, ambiguity_margin=2)

        cases = [
            ("paracetamol", "matched", "paracetamol"),
            ("Doliprane", "unknown", ""),
            ("paracetmol", "matched", "paracetamol"),
            ("ibuprofene", "matched", "ibuprofene"),
            ("Advil", "unknown", ""),
            ("ibuprofène", "matched", "ibuprofene"),
            ("diclofenac", "matched", "diclofenac"),
            ("Clofenal", "matched", "diclofenac"),
            ("clofenal", "matched", "diclofenac"),
            ("M01AB05", "matched", "diclofenac"),
            ("amoxicilline", "matched", "amoxicilline"),
            ("BIOPAMOX", "matched", "amoxicilline"),
            ("Amoxypen", "matched", "amoxicilline"),
            ("J01CA04", "matched", "amoxicilline"),
            ("amoxycilline", "matched", "amoxicilline"),
            ("amlodipine", "matched", "amlodipine"),
            ("AMLIBON", "matched", "amlodipine"),
            ("amlodipin", "matched", "amlodipine"),
            ("C08CA01", "matched", "amlodipine"),
            ("losartan", "matched", "losartan"),
            ("Cozzar", "matched", "losartan"),
            ("COZZAR", "matched", "losartan"),
            ("C09CA01", "matched", "losartan"),
            ("bisoprolol", "matched", "bisoprolol"),
            ("BIPROTENS", "matched", "bisoprolol"),
            ("bisoprolol 5 mg", "unknown", ""),
            ("C07AB07", "matched", "bisoprolol"),
            ("célécoxib", "matched", "celecoxib"),
            ("CELEBREX", "matched", "celecoxib"),
            ("M01AH01", "matched", "celecoxib"),
            ("metronidazole", "matched", "metronidazole"),
            ("MetroZex", "matched", "metronidazole"),
            ("metronidazol", "matched", "metronidazole"),
            ("tramadol", "matched", "tramadol"),
            ("DOLEX", "matched", "tramadol"),
            ("N02AX02", "matched", "tramadol"),
            ("ramipril", "matched", "ramipril"),
            ("RAMITRIM", "matched", "ramipril"),
            ("C09AA05", "matched", "ramipril"),
            ("unknown-z7", "unknown", ""),
        ]

        output = root / "reports" / "name_normalization_evaluation.csv"
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=("input", "expected_status", "expected_dci", "actual_status", "actual_dci", "score", "passed"))
            writer.writeheader()
            passed = 0
            for query, expected_status, expected_dci in cases:
                result = resolver.resolve(query)
                actual_dci = result.record.dci if result.record else ""
                actual_dci_norm = "".join(
                    character for character in actual_dci.lower().replace("é", "e").replace("è", "e").replace("ë", "e")
                    if character.isalnum() or character == " "
                ).strip()
                row_passed = result.status == expected_status
                if expected_status == "matched":
                    row_passed = row_passed and actual_dci_norm == expected_dci
                passed += int(row_passed)
                writer.writerow({
                    "input": query,
                    "expected_status": expected_status,
                    "expected_dci": expected_dci,
                    "actual_status": result.status,
                    "actual_dci": actual_dci,
                    "score": result.score if result.score is not None else "",
                    "passed": "yes" if row_passed else "no",
                })

        self.assertGreaterEqual(len(cases), 40)
        self.assertGreaterEqual(passed / len(cases), 0.90)


if __name__ == "__main__":
    unittest.main()
