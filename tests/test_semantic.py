import json
import tempfile
import unittest
from pathlib import Path

from src.search.build_faiss_index import sha256_file
from src.search.semantic import _validate_index_alignment


class SemanticIndexAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.chunks_path = Path(self.temp_dir.name) / "chunks.jsonl"
        self.chunks = [
            {"chunk_id": "chunk-a", "text": "amoxicillin dosage"},
            {"chunk_id": "chunk-b", "text": "ciprofloxacin indications"},
        ]
        self.chunks_path.write_text(
            "".join(json.dumps(chunk) + "\n" for chunk in self.chunks),
            encoding="utf-8",
        )
        self.info = {
            "chunks_sha256": sha256_file(self.chunks_path),
            "n_chunks": len(self.chunks),
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_accepts_index_metadata_aligned_to_current_chunks(self):
        metadata = [
            {"faiss_id": index, **chunk}
            for index, chunk in enumerate(self.chunks)
        ]

        _validate_index_alignment(self.info, metadata, self.chunks_path)

    def test_rejects_metadata_mismatch_even_when_chunk_hash_matches(self):
        metadata = [
            {"faiss_id": index, **chunk}
            for index, chunk in enumerate(reversed(self.chunks))
        ]

        with self.assertRaisesRegex(RuntimeError, "semantic index is stale"):
            _validate_index_alignment(self.info, metadata, self.chunks_path)

    def test_rejects_chunk_hash_mismatch(self):
        metadata = [
            {"faiss_id": index, **chunk}
            for index, chunk in enumerate(self.chunks)
        ]
        self.info["chunks_sha256"] = "stale"

        with self.assertRaisesRegex(RuntimeError, "semantic index is stale"):
            _validate_index_alignment(self.info, metadata, self.chunks_path)


if __name__ == "__main__":
    unittest.main()
