"""Local embedding + FAISS vector store."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

from app.config import get_settings

logger = logging.getLogger(__name__)

_model = None
_faiss = None


def _lazy_faiss():
    global _faiss
    if _faiss is None:
        import faiss  # type: ignore

        _faiss = faiss
    return _faiss


def get_embedding_model():
    """Load sentence-transformers model once (lazy)."""
    global _model
    if _model is None:
        settings = get_settings()
        if settings.embedding_model in {"hash", "hash-fallback", "test"}:
            logger.info("Using deterministic hash embeddings (%s)", settings.embedding_model)
            _model = "hash"
            return _model
        try:
            from sentence_transformers import SentenceTransformer

            logger.info("Loading embedding model: %s", settings.embedding_model)
            _model = SentenceTransformer(settings.embedding_model)
        except Exception as exc:  # noqa: BLE001
            logger.warning("sentence-transformers unavailable (%s); using hash embeddings", exc)
            _model = "hash"
    return _model


def embed_texts(texts: list[str]) -> np.ndarray:
    """Return L2-normalized embeddings as float32 array (n, d)."""
    model = get_embedding_model()
    if model == "hash":
        return _hash_embed(texts)
    vectors = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return np.asarray(vectors, dtype=np.float32)


def _hash_embed(texts: list[str], dim: int = 384) -> np.ndarray:
    """Deterministic lexical embeddings for tests / offline fallback.

    Pure random vectors do not retrieve well. This uses hashed n-grams so
    overlapping vocabulary yields measurable cosine similarity.
    """
    out = np.zeros((len(texts), dim), dtype=np.float32)
    for i, text in enumerate(texts):
        vec = np.zeros(dim, dtype=np.float32)
        tokens = [t for t in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split() if t]
        for token in tokens:
            vec[abs(hash(token)) % dim] += 1.0
            if len(token) > 3:
                vec[abs(hash(token[:4])) % dim] += 0.5
        for a, b in zip(tokens, tokens[1:], strict=False):
            vec[abs(hash(f"{a}_{b}")) % dim] += 0.75
        norm = np.linalg.norm(vec) + 1e-9
        out[i] = vec / norm
    return out


class VectorStore:
    """FAISS index with JSON metadata sidecar."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.index = None
        self.meta: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        faiss = _lazy_faiss()
        index_path = self.settings.faiss_index_file
        meta_path = self.settings.faiss_meta_file
        if index_path.exists() and meta_path.exists():
            self.index = faiss.read_index(str(index_path))
            self.meta = json.loads(meta_path.read_text(encoding="utf-8"))
            logger.info("Loaded FAISS index with %s vectors", self.index.ntotal)
        else:
            self.index = None
            self.meta = []

    def save(self) -> None:
        if self.index is None:
            return
        faiss = _lazy_faiss()
        faiss.write_index(self.index, str(self.settings.faiss_index_file))
        self.settings.faiss_meta_file.write_text(
            json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def add(self, texts: list[str], metadatas: list[dict[str, Any]]) -> list[int]:
        if not texts:
            return []
        vectors = embed_texts(texts)
        faiss = _lazy_faiss()
        if self.index is None:
            self.index = faiss.IndexFlatIP(vectors.shape[1])
        start = len(self.meta)
        self.index.add(vectors)
        ids: list[int] = []
        for i, meta in enumerate(metadatas):
            entry = dict(meta)
            entry["embedding_id"] = start + i
            entry["preview"] = texts[i][:240]
            self.meta.append(entry)
            ids.append(start + i)
        self.save()
        return ids

    def search(
        self,
        query: str,
        top_k: int | None = None,
        min_score: float | None = None,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        if self.index is None or self.index.ntotal == 0:
            return []
        settings = self.settings
        k = top_k or settings.retrieval_top_k
        threshold = settings.retrieval_min_score if min_score is None else min_score
        vector = embed_texts([query])
        # Over-fetch then filter
        fetch = min(max(k * 5, k), self.index.ntotal)
        scores, indices = self.index.search(vector, fetch)
        results: list[dict[str, Any]] = []
        # Soft floor so weak local/hash embeddings can still surface candidates;
        # RAG layer applies lexical grounding checks afterwards.
        soft_threshold = min(threshold, 0.12)
        for score, idx in zip(scores[0], indices[0], strict=False):
            if idx < 0 or idx >= len(self.meta):
                continue
            if float(score) < soft_threshold:
                continue
            item = dict(self.meta[idx])
            if filters:
                skip = False
                for key, value in filters.items():
                    if value is None:
                        continue
                    if item.get(key) != value:
                        skip = True
                        break
                if skip:
                    continue
            item["score"] = float(score)
            results.append(item)
            if len(results) >= k:
                break
        return results

    def clear(self) -> None:
        self.index = None
        self.meta = []
        for path in (self.settings.faiss_index_file, self.settings.faiss_meta_file):
            p = Path(path)
            if p.exists():
                p.unlink()


_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    global _store
    if _store is None:
        _store = VectorStore()
    return _store
