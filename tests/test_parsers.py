from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mentor.parsers import (
    detect_section,
    iter_documents,
    parse_document,
    parse_text,
)
from mentor.sample_data import AI_INTRO, ALGORITHMS, ensure_sample_documents


class ParserTests(unittest.TestCase):
    def test_detect_sections(self) -> None:
        self.assertEqual(detect_section("Цели и задачи"), "Цели и задачи")
        self.assertEqual(
            detect_section("Содержание и тематический план"),
            "Содержание и тематический план",
        )
        self.assertEqual(detect_section("ЛИТЕРАТУРА"), "Литература")
        self.assertIsNone(detect_section("Неделя 1–2. Введение в анализ алгоритмов."))

    def test_parse_text_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.txt"
            path.write_text(
                "Рабочая программа дисциплины\n"
                "Дисциплина: Тестовая дисциплина\n\n"
                "Цели и задачи\n"
                "Цель — проверить парсер.\n\n"
                "Содержание и тематический план\n"
                "Неделя 1. Введение.\n",
                encoding="utf-8",
            )
            doc = parse_document(path)
            self.assertIn("Тестовая дисциплина", doc.title)
            sections = {block.section for block in doc.blocks}
            self.assertIn("Цели и задачи", sections)
            self.assertIn("Содержание и тематический план", sections)
            self.assertIn("Введение", doc.text)

    def test_parse_docx_with_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            created = ensure_sample_documents(tmp)
            self.assertTrue(created)
            path = Path(tmp) / ALGORITHMS.filename
            doc = parse_document(path)
            self.assertEqual(doc.doc_type, "docx")
            self.assertIn("Алгоритмы", doc.title)
            self.assertIn("8 лабораторных работ", doc.text)
            self.assertIn("Форма контроля", doc.text)
            self.assertIn("Б1.О.12", doc.meta.get("code", ""))
            self.assertIn("09.03.01", doc.meta.get("direction", ""))

    def test_parse_pdf_if_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ensure_sample_documents(tmp)
            path = Path(tmp) / AI_INTRO.filename
            if not path.exists():
                self.skipTest("PDF-шрифт с кириллицей недоступен")
            doc = parse_document(path)
            self.assertEqual(doc.doc_type, "pdf")
            self.assertIn("искусственный интеллект", doc.title.lower())
            self.assertIn("6 лабораторных работ", doc.text)
            self.assertGreaterEqual(doc.pages, 1)

    def test_iter_documents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ensure_sample_documents(tmp)
            (Path(tmp) / "ignore.xyz").write_text("x", encoding="utf-8")
            files = iter_documents(tmp)
            self.assertEqual({p.suffix for p in files}, {".docx", ".pdf"})

    def test_parse_text_cp1251(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.txt"
            path.write_bytes("Дисциплина: Кодировка\nЦель — проверить cp1251.".encode("cp1251"))
            doc = parse_text(path)
            self.assertIn("Кодировка", doc.text)


if __name__ == "__main__":
    unittest.main()
