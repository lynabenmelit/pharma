import unittest

from src.tools.dose_checker import check_dose


class DoseCheckerTests(unittest.TestCase):
    def test_converts_g_to_mg(self):
        result = check_dose(1.5, "g")
        self.assertEqual(result.status, "success")
        self.assertEqual(result.normalized_value_mg, 1500.0)

    def test_converts_micrograms_to_mg(self):
        result = check_dose(500, "\u00b5g")
        self.assertEqual(result.status, "success")
        self.assertEqual(result.normalized_value_mg, 0.5)

    def test_rejects_non_positive_dose(self):
        result = check_dose(0, "mg")
        self.assertEqual(result.status, "fallback")

    def test_reports_unsupported_unit(self):
        result = check_dose(10, "ml")
        self.assertEqual(result.status, "fallback")
        self.assertIn("indisponible", result.message)


if __name__ == "__main__":
    unittest.main()
