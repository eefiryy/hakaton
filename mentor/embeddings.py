"""Векторизация текста.

Два взаимозаменяемых бэкенда:
* sentence-transformers — настоящие семантические эмбеддинги (по умолчанию
  маленькая русскоязычная модель cointegrated/rubert-tiny2);
* hash — офлайн-фолбэк на хеширование слов и символьных n-грамм. Он не требует
  интернета и модели, но ищет хуже; нужен для тестов и демо без сети.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from abc import ABC, abstractmethod

import numpy as np

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.I)


class Embedder(ABC):
    name: str = "base"
    dim: int = 0
    semantic: bool = False

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> np.ndarray:
        ...

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([text])[0]

    @staticmethod
    def _normalize(matrix: np.ndarray) -> np.ndarray:
        matrix = np.asarray(matrix, dtype=np.float32)
        if matrix.ndim == 1:
            matrix = matrix.reshape(1, -1)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return matrix / norms


class HashEmbedder(Embedder):
    """Детерминированные разреженно-хешированные признаки.

    Слова + биграммы + символьные 3-4-граммы. Для русского языка такая схема
    заметно лучше мешка слов, потому что ловит морфологию («лабораторная» —
    «лабораторные»).
    """

    semantic = False

    def __init__(self, dim: int = 4096):
        self.dim = dim
        self.name = f"hash:{dim}"

    @staticmethod
    def _index(feature: str, dim: int) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "little")
        return value % dim, 1.0 if (value >> 63) & 1 else -1.0

    def _embed_one(self, text: str) -> np.ndarray:
        vector = np.zeros(self.dim, dtype=np.float32)
        words = _WORD_RE.findall(text.lower().replace("ё", "е"))
        for word in words:
            idx, sign = self._index("w:" + word, self.dim)
            vector[idx] += sign
            if len(word) >= 4:
                padded = f" {word} "
                for n in (3, 4):
                    for i in range(len(padded) - n + 1):
                        gram = padded[i : i + n]
                        idx, sign = self._index(f"c{n}:{gram}", self.dim)
                        vector[idx] += sign * 0.35
        for left, right in zip(words, words[1:]):
            idx, sign = self._index(f"b:{left}_{right}", self.dim)
            vector[idx] += sign * 0.5
        return vector

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        matrix = np.vstack([self._embed_one(text) for text in texts])
        return self._normalize(matrix)


class SentenceTransformerEmbedder(Embedder):
    semantic = True

    def __init__(self, model_name: str, device: str = "cpu"):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.name = f"st:{model_name}"
        self.model = SentenceTransformer(model_name, device=device)
        dimension = getattr(self.model, "get_embedding_dimension", None)
        if dimension is None:
            dimension = self.model.get_sentence_embedding_dimension
        self.dim = int(dimension())
        self._lock = threading.Lock()
        self._e5 = "e5" in model_name.lower()

    def _prepare(self, text: str, query: bool) -> str:
        if self._e5:
            return ("query: " if query else "passage: ") + text
        return text

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        prepared = [self._prepare(text, query=False) for text in texts]
        with self._lock:
            vectors = self.model.encode(
                prepared,
                batch_size=32,
                show_progress_bar=False,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        return np.asarray(vectors, dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        with self._lock:
            vector = self.model.encode(
                [self._prepare(text, query=True)],
                show_progress_bar=False,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        return np.asarray(vector, dtype=np.float32)[0]


def get_embedder(backend: str = "auto", model_name: str = "cointegrated/rubert-tiny2") -> Embedder:
    """Создать эмбеддер. В режиме auto при любой ошибке — офлайн-фолбэк."""
    backend = (backend or "auto").lower()
    if backend in {"hash", "offline", "lexical"}:
        return HashEmbedder()
    if backend in {"st", "sentence-transformers", "sentence_transformers", "auto"}:
        try:
            embedder = SentenceTransformerEmbedder(model_name)
            logger.info("Эмбеддер: %s (dim=%s)", embedder.name, embedder.dim)
            return embedder
        except Exception as exc:
            if backend != "auto":
                raise
            logger.warning(
                "Не удалось загрузить sentence-transformers (%s). "
                "Переключаюсь на офлайн-эмбеддер hash:4096.",
                exc,
            )
            return HashEmbedder()
    raise ValueError(f"Неизвестный бэкенд эмбеддингов: {backend}")
