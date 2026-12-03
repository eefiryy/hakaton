"""Векторные хранилища: ChromaDB (по умолчанию), FAISS и NumPy-фолбэк.

У всех реализаций один интерфейс, поэтому RAG-слой не зависит от конкретной
базы. ChromaDB выбрана по умолчанию: она сама хранит тексты, метаданные и
индекс на диске. FAISS — быстрее, но метаданные приходится хранить рядом.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .chunking import Chunk

logger = logging.getLogger(__name__)


@dataclass
class SearchHit:
    id: str
    text: str
    metadata: dict
    score: float

    @property
    def source(self) -> str:
        return str(self.metadata.get("source", ""))

    @property
    def section(self) -> str:
        return str(self.metadata.get("section", ""))


def _clean_metadata(metadata: dict) -> dict:
    """Chroma принимает только str/int/float/bool."""
    cleaned: dict = {}
    for key, value in metadata.items():
        if value is None:
            cleaned[key] = ""
        elif isinstance(value, (str, int, float, bool)):
            cleaned[key] = value
        else:
            cleaned[key] = str(value)
    return cleaned


def _where(filters: dict | None) -> dict | None:
    if not filters:
        return None
    if len(filters) == 1:
        key, value = next(iter(filters.items()))
        return {key: value}
    return {"$and": [{key: value} for key, value in filters.items()]}


class VectorStore(ABC):
    backend: str = "base"

    @abstractmethod
    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        ...

    @abstractmethod
    def search(
        self, vector: np.ndarray, k: int = 6, filters: dict | None = None
    ) -> list[SearchHit]:
        ...

    @abstractmethod
    def all_chunks(self) -> list[SearchHit]:
        ...

    @abstractmethod
    def count(self) -> int:
        ...

    @abstractmethod
    def delete_doc(self, doc_id: str) -> int:
        ...

    @abstractmethod
    def reset(self) -> None:
        ...

    def close(self) -> None:
        return None


class ChromaStore(VectorStore):
    backend = "chroma"

    def __init__(self, path: Path, collection: str):
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        try:
            client = chromadb.PersistentClient(
                path=str(self.path),
                settings=ChromaSettings(anonymized_telemetry=False),
            )
        except Exception:  # старые версии Chroma
            client = chromadb.PersistentClient(path=str(self.path))
        self.collection_name = collection
        self.client = client
        self.collection = self._get_collection()

    def _get_collection(self):
        try:
            return self.client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception:
            return self.client.get_or_create_collection(name=self.collection_name)

    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        if not chunks:
            return
        vectors = np.asarray(vectors, dtype=np.float32)
        batch = 100
        for start in range(0, len(chunks), batch):
            part = chunks[start : start + batch]
            self.collection.upsert(
                ids=[chunk.id for chunk in part],
                embeddings=vectors[start : start + batch].tolist(),
                documents=[chunk.text for chunk in part],
                metadatas=[_clean_metadata(chunk.metadata) for chunk in part],
            )

    def search(
        self, vector: np.ndarray, k: int = 6, filters: dict | None = None
    ) -> list[SearchHit]:
        if self.count() == 0:
            return []
        result = self.collection.query(
            query_embeddings=[np.asarray(vector, dtype=np.float32).tolist()],
            n_results=max(1, k),
            where=_where(filters),
            include=["documents", "metadatas", "distances"],
        )
        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        hits = []
        for idx, doc_id in enumerate(ids):
            distance = float(distances[idx]) if idx < len(distances) else 1.0
            hits.append(
                SearchHit(
                    id=doc_id,
                    text=documents[idx] if idx < len(documents) else "",
                    metadata=dict(metadatas[idx] or {}) if idx < len(metadatas) else {},
                    score=max(-1.0, 1.0 - distance),
                )
            )
        return hits

    def all_chunks(self) -> list[SearchHit]:
        if self.count() == 0:
            return []
        result = self.collection.get(include=["documents", "metadatas"])
        ids = result.get("ids") or []
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        return [
            SearchHit(
                id=doc_id,
                text=documents[idx] if idx < len(documents) else "",
                metadata=dict(metadatas[idx] or {}) if idx < len(metadatas) else {},
                score=0.0,
            )
            for idx, doc_id in enumerate(ids)
        ]

    def count(self) -> int:
        return int(self.collection.count())

    def delete_doc(self, doc_id: str) -> int:
        if self.count() == 0:
            return 0
        result = self.collection.get(where={"doc_id": doc_id}, include=[])
        ids = result.get("ids") or []
        if ids:
            self.collection.delete(ids=ids)
        return len(ids)

    def reset(self) -> None:
        try:
            self.client.delete_collection(self.collection_name)
        except Exception:
            pass
        self.collection = self._get_collection()


class _FileStore(VectorStore):
    """Общая логика файловых хранилищ (FAISS / NumPy)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.records: list[dict] = []
        self.vectors: np.ndarray = np.zeros((0, 0), dtype=np.float32)
        self._load()

    @property
    def records_path(self) -> Path:
        return self.path / "chunks.jsonl"

    @property
    def vectors_path(self) -> Path:
        return self.path / "vectors.npy"

    def _load(self) -> None:
        if self.records_path.exists():
            with self.records_path.open("r", encoding="utf-8") as handle:
                self.records = [json.loads(line) for line in handle if line.strip()]
        if self.vectors_path.exists():
            self.vectors = np.load(self.vectors_path)
        if len(self.records) != len(self.vectors):
            logger.warning("Файловый индекс повреждён: пересоздаю пустой")
            self.records, self.vectors = [], np.zeros((0, 0), dtype=np.float32)

    def _persist(self) -> None:
        with self.records_path.open("w", encoding="utf-8") as handle:
            for record in self.records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        np.save(self.vectors_path, self.vectors.astype(np.float32))

    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        if not chunks:
            return
        vectors = np.asarray(vectors, dtype=np.float32)
        existing = {record["id"]: idx for idx, record in enumerate(self.records)}
        for chunk, vector in zip(chunks, vectors):
            record = {"id": chunk.id, "text": chunk.text, "metadata": chunk.metadata}
            if chunk.id in existing:
                self.records[existing[chunk.id]] = record
                self.vectors[existing[chunk.id]] = vector
            else:
                existing[chunk.id] = len(self.records)
                self.records.append(record)
                self.vectors = (
                    vector.reshape(1, -1)
                    if self.vectors.size == 0
                    else np.vstack([self.vectors, vector.reshape(1, -1)])
                )
        self._persist()
        self._rebuild()

    def _filtered_indices(self, filters: dict | None) -> np.ndarray:
        if not filters:
            return np.arange(len(self.records))
        keep = []
        for idx, record in enumerate(self.records):
            meta = record.get("metadata", {})
            if all(str(meta.get(key, "")) == str(value) for key, value in filters.items()):
                keep.append(idx)
        return np.asarray(keep, dtype=np.int64)

    def _hits_from_indices(self, indices: np.ndarray, scores: np.ndarray) -> list[SearchHit]:
        hits = []
        for idx, score in zip(indices, scores):
            record = self.records[int(idx)]
            hits.append(
                SearchHit(
                    id=record["id"],
                    text=record["text"],
                    metadata=dict(record.get("metadata", {})),
                    score=float(score),
                )
            )
        return hits

    def all_chunks(self) -> list[SearchHit]:
        return [
            SearchHit(
                id=record["id"],
                text=record["text"],
                metadata=dict(record.get("metadata", {})),
                score=0.0,
            )
            for record in self.records
        ]

    def count(self) -> int:
        return len(self.records)

    def delete_doc(self, doc_id: str) -> int:
        keep = [
            idx
            for idx, record in enumerate(self.records)
            if str(record.get("metadata", {}).get("doc_id", "")) != str(doc_id)
        ]
        removed = len(self.records) - len(keep)
        if removed:
            self.records = [self.records[idx] for idx in keep]
            self.vectors = self.vectors[keep] if len(keep) else np.zeros((0, 0), np.float32)
            self._persist()
            self._rebuild()
        return removed

    def reset(self) -> None:
        self.records = []
        self.vectors = np.zeros((0, 0), dtype=np.float32)
        self._persist()
        self._rebuild()

    @abstractmethod
    def _rebuild(self) -> None:
        import faiss

        self.path.mkdir(parents=True, exist_ok=True)

        if self.vectors.size == 0:
            self.index = None
            if self.index_path.exists():
                self.index_path.unlink()
            return

        self.index = faiss.IndexFlatIP(int(self.vectors.shape[1]))
        self.index.add(np.ascontiguousarray(self.vectors, dtype=np.float32))

        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.index, str(self.index_path))


class NumpyStore(_FileStore):
    backend = "numpy"

    def _rebuild(self) -> None:
        return None

    def search(
        self, vector: np.ndarray, k: int = 6, filters: dict | None = None
    ) -> list[SearchHit]:
        if not self.records or self.vectors.size == 0:
            return []
        query = np.asarray(vector, dtype=np.float32).ravel()
        scores = self.vectors @ query
        indices = self._filtered_indices(filters)
        if len(indices) == 0:
            return []
        candidate_scores = scores[indices]
        order = np.argsort(-candidate_scores)[:k]
        return self._hits_from_indices(indices[order], candidate_scores[order])


class FaissStore(_FileStore):
    backend = "faiss"

    def __init__(self, path: Path):
        self.index = None
        super().__init__(path)
        self.index_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def index_path(self) -> Path:
        return self.path / "index.faiss"

    def _rebuild(self) -> None:
        import faiss

        if self.vectors.size == 0:
            self.index = None
            if self.index_path.exists():
                self.index_path.unlink()
            return
        self.index = faiss.IndexFlatIP(int(self.vectors.shape[1]))
        self.index.add(np.ascontiguousarray(self.vectors, dtype=np.float32))
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.index, str(self.index_path))

    def search(
        self, vector: np.ndarray, k: int = 6, filters: dict | None = None
    ) -> list[SearchHit]:
        if self.index is None or self.index.ntotal == 0:
            return []
        query = np.asarray(vector, dtype=np.float32).reshape(1, -1)
        distances, indices = self.index.search(query, min(max(k * 5, k), self.index.ntotal))
        flat_indices = indices[0]
        flat_scores = distances[0]
        allowed = set(self._filtered_indices(filters).tolist())
        hits: list[SearchHit] = []
        for idx, score in zip(flat_indices, flat_scores):
            if int(idx) < 0 or int(idx) not in allowed:
                continue
            record = self.records[int(idx)]
            hits.append(
                SearchHit(
                    id=record["id"],
                    text=record["text"],
                    metadata=dict(record.get("metadata", {})),
                    score=float(score),
                )
            )
            if len(hits) >= k:
                break
        return hits


def create_store(
    backend: str, index_dir: Path, collection: str = "urfu_curriculum"
) -> VectorStore:
    backend = (backend or "chroma").lower()
    index_dir = Path(index_dir)
    if backend == "chroma":
        try:
            return ChromaStore(index_dir / "chroma", collection)
        except Exception as exc:
            logger.warning("ChromaDB недоступна (%s), пробую FAISS", exc)
            backend = "faiss"
    if backend == "faiss":
        try:
            return FaissStore(index_dir / "faiss")
        except Exception as exc:
            logger.warning("FAISS недоступен (%s), использую NumPy-индекс", exc)
            backend = "numpy"
    if backend == "numpy":
        return NumpyStore(index_dir / "numpy")
    raise ValueError(f"Неизвестный бэкенд векторного хранилища: {backend}")
