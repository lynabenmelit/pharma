import csv
import tempfile
import unittest
from pathlib import Path

from src.search.chunk_documents import chunk_text, iter_chunks


class ChunkDocumentsTests(unittest.TestCase):
    def test_creates_bounded_chunks(self):
        text = ("Premiere section. " * 100) + "\n\n" + ("Deuxieme section. " * 100)
        chunks = chunk_text(text, max_chars=500, overlap_chars=100)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 500 for chunk in chunks))

    def test_empty_text_returns_no_chunks(self):
        self.assertEqual(chunk_text("  \n\n "), [])

    def test_rejects_invalid_overlap(self):
        with self.assertRaises(ValueError):
            chunk_text("texte", max_chars=100, overlap_chars=100)

    def test_iter_chunks_indexes_only_accepted_documents(self):
        # Regression: a stray duplicate at the text_clean root sharing the
        # accepted file's name must not inherit its metadata or be indexed.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text_dir = root / "text_clean"
            accepted_dir = text_dir / "anpp"
            accepted_dir.mkdir(parents=True)
            (accepted_dir / "doc.txt").write_text(
                "CARDENSIEL bisoprolol accepted text.", encoding="utf-8"
            )
            (text_dir / "doc.txt").write_text(
                "Exforge amlodipine valsartan stray text.", encoding="utf-8"
            )
            clean_docs = root / "clean_docs.csv"
            with clean_docs.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["file", "source", "drug", "drug_norm"])
                writer.writerow(["anpp\\doc.txt", "anpp", "bisoprolol", "bisoprolol"])

            rows = list(
                iter_chunks(
                    text_dir=text_dir,
                    clean_docs_file=clean_docs,
                )
            )
            self.assertTrue(rows)
            self.assertTrue(
                all(row["document_path"].endswith("anpp/doc.txt") for row in rows)
            )
            self.assertTrue(
                all(row["drug_norm"] == "bisoprolol" for row in rows)
            )
            self.assertIn("CARDENSIEL", rows[0]["text"])



if __name__ == "__main__":
    unittest.main()
