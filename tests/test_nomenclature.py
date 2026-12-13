import unittest
from pathlib import Path

import pandas as pd

from src.normalize.nomenclature import clean_nomenclature
from src.normalize.normalizer import MedicineResolver
from src.normalize.units import norm_name


ROOT = Path(__file__).resolve().parents[1]


class NomenclatureCleaningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = pd.read_excel(ROOT / "data" / "medicaments_40.xlsx")
        cls.frame, cls.report = clean_nomenclature(source)

    def test_keeps_the_required_forty_medicines(self):
        self.assertEqual(len(self.frame), 40)
        self.assertEqual(self.report["rows_out"], 40)

    def test_extracts_brands_instead_of_reusing_the_dci_column(self):
        row = self.frame[
            self.frame["dci_nom_de_la_substance_norm"] == "paracetamol"
        ].iloc[0]
        self.assertEqual(row["brand"], "DOLI-BIEN")
        self.assertIn("DOLYC", row["brands"])
        self.assertIn("EFFERALGAN", row["brands"])
        self.assertNotEqual(
            norm_name(row["brand"]),
            norm_name(row["dci_nom_de_la_substance"]),
        )

    def test_extracts_forms_and_all_listed_strengths(self):
        row = self.frame[
            self.frame["dci_nom_de_la_substance_norm"] == "paracetamol"
        ].iloc[0]
        self.assertIn("comprime", row["form_norm"])
        self.assertIn("sachet", row["form_norm"])
        self.assertIn("500 mg", row["dosages"])
        self.assertIn("1 g", row["dosages"])
        self.assertIn("100 mg", row["dosages"])

    def test_does_not_pick_one_strength_when_several_are_listed(self):
        row = self.frame[
            self.frame["dci_nom_de_la_substance_norm"] == "paracetamol"
        ].iloc[0]
        self.assertTrue(pd.isna(row["dosage_mg"]))

    def test_single_listed_strength_is_converted_but_form_is_kept_in_key(self):
        row = self.frame[
            self.frame["dci_nom_de_la_substance_norm"] == "methyldopa"
        ].iloc[0]
        self.assertEqual(row["dosage_mg"], 250.0)
        self.assertIn("comprime", row["canonical_key"])

    def test_every_row_has_a_non_empty_dci(self):
        self.assertTrue(
            self.frame["dci_nom_de_la_substance_norm"].notna().all()
        )
        self.assertTrue(
            (self.frame["dci_nom_de_la_substance_norm"].str.len() > 0).all()
        )


class MultiBrandResolverTests(unittest.TestCase):
    def test_resolver_accepts_a_comma_separated_brand_column(self):
        resolver = MedicineResolver.from_dataframe(
            pd.DataFrame(
                [
                    {
                        "dci": "paracetamol",
                        "brands": "DOLI-BIEN, DOLYC, EFFERALGAN",
                    }
                ]
            )
        )
        for name in ("DOLI-BIEN", "DOLYC", "EFFERALGAN"):
            self.assertEqual(resolver.resolve(name).status, "matched", name)
            self.assertEqual(resolver.resolve(name).record.dci, "paracetamol")


if __name__ == "__main__":
    unittest.main()
