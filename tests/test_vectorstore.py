from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from mentor.chunking import Chunk
from mentor.embeddings import HashEmbedder
from mentor.retriever import BM25Index, HybridRetriever, tokenize
from mentor.vectorstore import NumpyStore, SearchHit, create_store


def make_chunk(idx: int, text: str, doc_id: str = "d1") -> Chunk:
    return Chunk(
        id=f"c{idx}",
        text=text,
        embed_text=text,
        metadata={
            "doc_id": doc_id,
            "source": "test.docx",
            "title": "Тест",
            "discipline": "Алгоритмы",
            "section": "Содержание",
            "page": 1,
            "page_end": 1,
            "chunk_index": idx,
        },
    )


class VectorStoreTests(unittest.TestCase):
    def test_numpy_store_add_search_delete_persist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = NumpyStore(Path(tmp) / "numpy")
            embedder = HashEmbedder(dim=512)
            chunks = [
                make_chunk(0, "В курсе 8 лабораторных работ по алгоритмам."),
                make_chunk(1, "Консультации проходят по средам в 16:00."),
                make_chunk(2, "Литература: Кормен, Алгоритмы."),
            ]
            store.add(chunks, embedder.embed_documents([c.text for c in chunks]))
            self.assertEqual(store.count(), 3)
            hits = store.search(embedder.embed_query("сколько лабораторных работ"), k=2)
            self.assertEqual(hits[0].id, "c0")
            self.assertGreater(hits[0].score, 0)

            reloaded = NumpyStore(Path(tmp) / "numpy")
            self.assertEqual(reloaded.count(), 3)
            self.assertEqual(reloaded.search(embedder.embed_query("Кормен"), k=1)[0].id, "c2")

            removed = reloaded.delete_doc("d1")
            self.assertEqual(removed, 3)
            self.assertEqual(reloaded.count(), 0)

    def test_factory_falls_back_to_numpy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = create_store("numpy", Path(tmp), "test_collection")
            self.assertEqual(store.backend, "numpy")

    def test_bm25(self) -> None:
        hits = [
            SearchHit("1", "В курсе 8 лабораторных работ по алгоритмам.", {"source": "a"}, 0),
            SearchHit("2", "Консультации по средам в 16:00.", {"source": "a"}, 0),
            SearchHit("3", "Кормен. Алгоритмы: построение и анализ.", {"source": "b"}, 0),
        ]
        bm25 = BM25Index(hits)
        result = bm25.search("Кормен", k=2)
        self.assertEqual(result[0][0], 2)
        filtered = bm25.search("алгоритмы", k=3, filters={"source": "b"})
        self.assertTrue(all(hits[idx].metadata["source"] == "b" for idx, _ in filtered))

    def test_tokenize_and_stem(self) -> None:
        tokens = tokenize("Лабораторные работы по алгоритмам")
        self.assertIn("лабораторн", tokens)
        self.assertNotIn("по", tokens)

    def test_hybrid_retriever(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = NumpyStore(Path(tmp) / "numpy")
            embedder = HashEmbedder(dim=512)
            chunks = [
                make_chunk(0, "В курсе 8 лабораторных работ по алгоритмам."),
                make_chunk(1, "Консультации проходят по средам в 16:00."),
                make_chunk(2, "Литература: Кормен, Алгоритмы."),
            ]
            store.add(chunks, embedder.embed_documents([c.text for c in chunks]))
            retriever = HybridRetriever(store, embedder, top_k=2, min_score=0.05)
            result = retriever.search("Сколько лабораторных работ?")
            self.assertTrue(result.hits)
            self.assertEqual(result.hits[0].id, "c0")
            self.assertTrue(result.confident)


if __name__ == "__main__":
    unittest.main()
