from __future__ import annotations

import unittest
from pathlib import Path

from mentor.chunking import build_chunks, chunk_text, split_sentences
from mentor.parsers import Block, ParsedDocument


class ChunkingTests(unittest.TestCase):
    def test_split_sentences_keeps_abbreviations(self) -> None:
        sentences = split_sentences("Это т. е. пример. Второе предложение! Третье?")
        self.assertEqual(len(sentences), 3)
        self.assertIn("т. е.", sentences[0])

    def test_chunk_text_respects_size_and_overlap(self) -> None:
        text = " ".join(f"Предложение номер {i} про алгоритмы и структуры данных." for i in range(40))
        chunks = chunk_text(text, size=300, overlap=60)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk) <= 360 for chunk in chunks))
        # Перекрытие должно давать общие слова между соседними чанками.
        self.assertTrue(set(chunks[0].split()) & set(chunks[1].split()))

    def test_build_chunks_metadata_and_stability(self) -> None:
        doc = ParsedDocument(
            doc_id="abc123",
            path=Path("demo.docx"),
            title="Демо дисциплина",
            doc_type="docx",
            meta={"discipline": "Демо дисциплина", "code": "Б1.О.1", "direction": "09.03.01"},
            blocks=[
                Block("Цели и задачи", section="Цели и задачи", is_heading=True),
                Block("Цель — проверить сборку чанков. " * 20, page=1, section="Цели и задачи"),
                Block("Содержание", section="Содержание и тематический план", is_heading=True),
                Block("Неделя 1. Введение в курс. Неделя 2. Структуры данных.", page=2, section="Содержание и тематический план"),
            ],
        )
        chunks = build_chunks(doc, chunk_size=500, chunk_overlap=100)
        self.assertGreaterEqual(len(chunks), 2)
        first = chunks[0]
        self.assertEqual(first.metadata["doc_id"], "abc123")
        self.assertEqual(first.metadata["discipline"], "Демо дисциплина")
        self.assertEqual(first.metadata["section"], "Цели и задачи")
        self.assertIn("Дисциплина «Демо дисциплина»", first.embed_text)
        self.assertEqual(first.metadata["page"], 1)
        again = build_chunks(doc, chunk_size=500, chunk_overlap=100)
        self.assertEqual([c.id for c in chunks], [c.id for c in again])
        self.assertEqual(len({c.id for c in chunks}), len(chunks))

    def test_headings_are_not_chunks(self) -> None:
        doc = ParsedDocument(
            doc_id="x",
            path=Path("x.txt"),
            title="X",
            doc_type="txt",
            meta={},
            blocks=[
                Block("Литература", section="Литература", is_heading=True),
                Block("Кормен Т. Алгоритмы: построение и анализ.", section="Литература"),
            ],
        )
        chunks = build_chunks(doc)
        self.assertEqual(len(chunks), 1)
        self.assertNotEqual(chunks[0].text, "Литература")
        self.assertIn("Кормен", chunks[0].text)


if __name__ == "__main__":
    unittest.main()
