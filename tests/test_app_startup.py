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


if __name__ == "__main__":
    unittest.main()
