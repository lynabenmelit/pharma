import csv
import re
import unittest
from pathlib import Path


class SectionExtractionEvaluationTests(unittest.TestCase):
    def test_measure_section_extraction_on_20_leaflets(self):
        root = Path(__file__).resolve().parents[1]
        leaflets = sorted((root / "data" / "text" / "anpp").glob("*.txt"))[:20]
        sections = ("4.1", "4.2", "4.3", "4.8")

        output = root / "reports" / "section_extraction_evaluation.csv"
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=("leaflet", "section", "found", "method"),
            )
            writer.writeheader()
            found_count = 0
            total = 0
            for leaflet in leaflets:
                text = leaflet.read_text(encoding="utf-8", errors="replace")
                for section in sections:
                    escaped = re.escape(section)
                    found = bool(re.search(rf"\b{escaped}(?:[.\s]|$)", text))
                    found_count += int(found)
                    total += 1
                    writer.writerow({
                        "leaflet": leaflet.name,
                        "section": section,
                        "found": "yes" if found else "no",
                        "method": "regex_heading",
                    })

        self.assertGreaterEqual(len(leaflets), 19)
        rate = found_count / total
        self.assertGreaterEqual(rate, 0.75)


if __name__ == "__main__":
    unittest.main()
