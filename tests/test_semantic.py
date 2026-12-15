import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.search import semantic
from src.search.build_faiss_index import load_chunks, sha256_file
from src.search.embedder import ModelSpec
from src.search.semantic import SemanticRetriever, _validate_index_alignment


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

    def _write_index_metadata(self, vector_dir):
        chunks = load_chunks(self.chunks_path)
        metadata = [
            {"faiss_id": index, **chunk}
            for index, chunk in enumerate(chunks)
        ]
        vector_dir.mkdir(parents=True, exist_ok=True)
        (vector_dir / semantic.META_NAME).write_text(
            json.dumps(metadata), encoding="utf-8"
        )
        info = {
            "chunks_sha256": sha256_file(self.chunks_path),
            "n_chunks": len(chunks),
            "model_key": "test-model",
            "model": "test-model",
        }
        (vector_dir / semantic.INFO_NAME).write_text(
            json.dumps(info), encoding="utf-8"
        )
        return info

    def _mock_index_loaders(self, vector_dir):
        class FakeStore:
            def __init__(self, ntotal):
                self.ntotal = ntotal

        return (
            patch.object(
                semantic.VectorStore,
                "load",
                side_effect=lambda path: FakeStore(
                    len(
                        json.loads(
                            (path / semantic.META_NAME).read_text(
                                encoding="utf-8"
                            )
                        )
                    )
                ),
            ),
            patch.object(
                semantic,
                "load_model",
                return_value=(object(), ModelSpec("test-model")),
            ),
        )

    def test_rebuilds_index_when_corpus_has_changed(self):
        vector_dir = Path(self.temp_dir.name) / "vector_db"
        self._write_index_metadata(vector_dir)
        self.chunks_path.write_text(
            "".join(json.dumps(chunk) + "\n" for chunk in self.chunks + [
                {"chunk_id": "chunk-c", "text": "ibuprofen warnings"}
            ]),
            encoding="utf-8",
        )

        def rebuild(chunks_path, out_dir, **_kwargs):
            self._write_index_metadata(out_dir)

        store_patch, model_patch = self._mock_index_loaders(vector_dir)
        with (
            patch.object(semantic, "build_index", side_effect=rebuild) as build,
            store_patch,
            model_patch,
        ):
            retriever = SemanticRetriever(
                vector_dir=vector_dir,
                chunks_path=self.chunks_path,
            )

        build.assert_called_once()
        self.assertEqual(retriever.info["chunks_sha256"], sha256_file(self.chunks_path))
        self.assertEqual(len(retriever.metadata), 3)

    def test_rebuilds_cached_index_after_corpus_changes(self):
        vector_dir = Path(self.temp_dir.name) / "vector_db"
        self._write_index_metadata(vector_dir)

        def rebuild(chunks_path, out_dir, **_kwargs):
            self._write_index_metadata(out_dir)

        store_patch, model_patch = self._mock_index_loaders(vector_dir)
        with (
            patch.object(semantic, "build_index", side_effect=rebuild) as build,
            store_patch,
            model_patch,
        ):
            retriever = SemanticRetriever(
                vector_dir=vector_dir,
                chunks_path=self.chunks_path,
            )
            self.chunks_path.write_text(
                self.chunks_path.read_text(encoding="utf-8")
                + json.dumps({"chunk_id": "chunk-c", "text": "ibuprofen warnings"})
                + "\n",
                encoding="utf-8",
            )
            retriever._ensure_current_index()

        build.assert_called_once()
        self.assertEqual(retriever.info["chunks_sha256"], sha256_file(self.chunks_path))
        self.assertEqual(len(retriever.metadata), 3)


if __name__ == "__main__":
    unittest.main()
