import subprocess
import sys
import unittest
from pathlib import Path


class AppStartupTests(unittest.TestCase):
    def test_project_modules_import_when_started_from_app_directory(self):
        app_directory = Path(__file__).resolve().parents[1] / "app"
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import runpy; runpy.run_path('app.py'); "
                    "from src.tools.dose_checker import check_dose"
                ),
            ],
            cwd=app_directory,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_model_alone_citation_check_separates_real_and_invented_files(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import app as dawacheck_app

        check = dawacheck_app._model_alone_citation_check(
            "La dose est de 5 mg [dailymed_amlodipine.txt] "
            "selon [fake_source_2024.txt]."
        )
        self.assertIn("dailymed_amlodipine.txt", check["existing"])
        self.assertIn("fake_source_2024.txt", check["unknown"])


if __name__ == "__main__":
    unittest.main()
