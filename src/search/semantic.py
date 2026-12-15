"""P4 -- Semantic retrieval over the FAISS index built by P3.

Usage (from the repository root):

    python src\\search\\semantic.py "Quelle est la posologie du bisoprolol ?"
    python src\\search\\semantic.py "..." --top-k 3
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_faiss_index import (  # noqa: E402
    DEFAULT_CHUNKS as CHUNKS_FILE,
    DEFAULT_MODEL,
    build_index,
    load_chunks,
    sha256_file,
)
from embedder import ModelSpec, encode_queries, load_model  # noqa: E402
from vector_store import VectorStore  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
VECTOR_DIR = ROOT / "data" / "vector_db"
META_NAME = "chunk_metadata.json"
INFO_NAME = "index_info.json"
_INDEX_BUILD_LOCK = threading.RLock()


def _validate_index_alignment(
    info: dict[str, Any],
    metadata: list[dict[str, Any]],
    chunks_path: Path = CHUNKS_FILE,
) -> None:
    if not isinstance(info, dict) or not isinstance(metadata, list) or any(
        not isinstance(chunk, dict) for chunk in metadata
    ):
        raise RuntimeError("Semantic index metadata has an invalid structure.")
    chunks = load_chunks(chunks_path)
    chunk_hash = sha256_file(chunks_path)
    metadata_ids = [str(chunk.get("chunk_id", "")) for chunk in metadata]
    corpus_ids = [str(chunk.get("chunk_id", "")) for chunk in chunks]
    metadata_positions = [
        chunk.get("faiss_id") for chunk in metadata
    ]
    if (
        info.get("chunks_sha256") != chunk_hash
        or info.get("n_chunks") != len(chunks)
        or metadata_ids != corpus_ids
        or metadata_positions != list(range(len(chunks)))
    ):
        raise RuntimeError(
            "The semantic index is stale or its metadata no longer matches "
            "the chunk corpus. Rebuild it with: "
            "python src\\search\\build_faiss_index.py"
        )


class SemanticRetriever:
    def __init__(
        self,
        vector_dir: Path = VECTOR_DIR,
        device: str | None = None,
        chunks_path: Path = CHUNKS_FILE,
    ) -> None:
        self.vector_dir = vector_dir
        self.chunks_path = chunks_path
        self.device = device
        self._load_index()

    def _load_index(self) -> None:
        with _INDEX_BUILD_LOCK:
            info: dict[str, Any] | None = None
            needs_rebuild = False
            try:
                info = json.loads(
                    (self.vector_dir / INFO_NAME).read_text(encoding="utf-8")
                )
                metadata: list[dict[str, Any]] = json.loads(
                    (self.vector_dir / META_NAME).read_text(encoding="utf-8")
                )
                if not isinstance(info, dict) or not isinstance(
                    info.get("model_key"), str
                ) or not isinstance(info.get("model"), str):
                    raise RuntimeError(
                        "Semantic index model metadata is incomplete."
                    )
                _validate_index_alignment(info, metadata, self.chunks_path)
                store = VectorStore.load(self.vector_dir)
                if store.ntotal != len(metadata):
                    raise RuntimeError(
                        f"Index has {store.ntotal} vectors but metadata has "
                        f"{len(metadata)} chunks."
                    )
            except (OSError, json.JSONDecodeError, RuntimeError, ValueError):
                needs_rebuild = True

            if needs_rebuild:
                model_key = (
                    info.get("model_key", DEFAULT_MODEL)
                    if isinstance(info, dict)
                    else DEFAULT_MODEL
                )
                print(
                    "Semantic index is missing, damaged, or outdated; "
                    "rebuilding it from the current chunk corpus.",
                    flush=True,
                )
                build_index(
                    self.chunks_path,
                    self.vector_dir,
                    model_key=model_key,
                    device=self.device,
                )
                info = json.loads(
                    (self.vector_dir / INFO_NAME).read_text(encoding="utf-8")
                )
                metadata = json.loads(
                    (self.vector_dir / META_NAME).read_text(encoding="utf-8")
                )
                _validate_index_alignment(info, metadata, self.chunks_path)
                store = VectorStore.load(self.vector_dir)
                if store.ntotal != len(metadata):
                    raise RuntimeError(
                        "The rebuilt semantic index does not match its metadata."
                    )

            self.info = info
            self.metadata = metadata
            self.store = store
            self.model, _ = load_model(info["model_key"], device=self.device)
            self.spec = ModelSpec(
                info["model"],
                info.get("query_prefix", ""),
                info.get("passage_prefix", ""),
            )

    def _ensure_current_index(self) -> None:
        if sha256_file(self.chunks_path) != self.info.get("chunks_sha256"):
            self._load_index()

    def retrieve(self, question: str, top_k: int = 4) -> list[dict[str, Any]]:
        if not question.strip():
            raise ValueError("Question must not be empty.")
        if top_k <= 0:
            return []
        self._ensure_current_index()
        query = encode_queries(self.model, self.spec, [question])
        scores, ids = self.store.search(query, top_k)
        results: list[dict[str, Any]] = []
        for score, idx in zip(scores[0], ids[0]):
            if idx < 0:
                continue
            chunk = self.metadata[int(idx)]
            results.append(
                {
                    "id": chunk["chunk_id"],
                    "text": chunk["text"],
                    "score": float(score),
                    "source": chunk.get("document_path") or chunk.get("source", ""),
                    "drug_norm": str(chunk.get("drug_norm", "")),
                    "chunk_index": int(chunk.get("chunk_index", 0)),
                }
            )
        return results


_RETRIEVER: SemanticRetriever | None = None


def retrieve_semantic(question: str, top_k: int = 4) -> list[dict[str, Any]]:
    """Retrieve ``top_k`` chunks as ``id``, ``text``, ``score``, and ``source``."""
    global _RETRIEVER
    if _RETRIEVER is None:
        _RETRIEVER = SemanticRetriever()
    return _RETRIEVER.retrieve(question, top_k=top_k)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("question")
    parser.add_argument("--top-k", type=int, default=4)
    args = parser.parse_args()
    for rank, hit in enumerate(retrieve_semantic(args.question, args.top_k), 1):
        print(f"{rank}. [{hit['score']:.3f}] {hit['id']} | {hit['source']}")
        print(f"   {hit['text'][:160].replace(chr(10), ' ')}...")
