from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from mentor.config import get_settings
from mentor.dialog import handle_social
from mentor.rag import RAGService, sanitize_citations
from mentor.sample_data import demo_files, ensure_sample_documents


def temp_settings(tmp: str):
    base = get_settings()
    return replace(
        base,
        data_dir=Path(tmp),
        raw_dir=Path(tmp) / "raw",
        index_dir=Path(tmp) / "index",
        reports_dir=Path(tmp) / "reports",
        embedding_backend="hash",
        vector_backend="numpy",
        llm_provider="extractive",
        chunk_size=700,
        chunk_overlap=120,
        top_k=6,
        min_score=0.12,
    )


class RAGTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        settings = temp_settings(cls.tmp.name)
        ensure_sample_documents(settings.raw_dir)
        cls.service = RAGService(settings)
        cls.report = cls.service.ingest_paths(demo_files(settings.raw_dir), reset=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_ingest(self) -> None:
        self.assertEqual(self.report.documents, 2)
        self.assertGreater(self.report.chunks, 5)
        self.assertFalse(self.report.errors)
        stats = self.service.stats()
        self.assertTrue(stats["ready"])
        self.assertGreaterEqual(stats["documents"], 2)

    def test_answer_with_citations(self) -> None:
        answer = self.service.ask("Сколько лабораторных работ по алгоритмам?")
        self.assertTrue(answer.confident)
        self.assertFalse(answer.refused)
        self.assertIn("8", answer.text)
        self.assertIn("[1]", answer.text)
        self.assertTrue(any(source.cited for source in answer.sources))
        self.assertIn("algorithms.docx", [source.source for source in answer.sources])

    def test_answer_ai_course(self) -> None:
        answer = self.service.ask("Сколько баллов дают за проект по искусственному интеллекту?")
        self.assertFalse(answer.refused)
        self.assertIn("30", answer.text)
        self.assertIn("ai_intro.pdf", [source.source for source in answer.sources])

    def test_refuses_out_of_domain(self) -> None:
        answer = self.service.ask("Сколько стоит обучение в УрФУ?")
        self.assertTrue(answer.refused)
        self.assertIn("нет ответа", answer.text.lower())

    def test_plan_uses_topics(self) -> None:
        answer = self.service.plan(days=7)
        self.assertIn("План на 7", answer.text)
        self.assertIn("Неделя", answer.text)
        self.assertTrue(answer.sources)

    def test_quiz(self) -> None:
        answer = self.service.quiz(topic="хеш-таблицы", count=3)
        self.assertIn("Проверочная работа", answer.text)
        self.assertIn("Ответы", answer.text)

    def test_disciplines(self) -> None:
        names = [item["name"] for item in self.service.disciplines()]
        self.assertTrue(any("Алгоритмы" in name for name in names))
        self.assertTrue(any("искусственный" in name.lower() for name in names))

    def test_discipline_filter(self) -> None:
        answer = self.service.ask(
            "Какая форма промежуточной аттестации?", discipline="Введение в искусственный интеллект"
        )
        self.assertFalse(answer.refused)
        self.assertTrue(all("ai_intro.pdf" in s.source for s in answer.sources))

    def test_sanitize_citations(self) -> None:
        text, invalid = sanitize_citations("Факт [1], ошибка [9], ещё [2].", 2)
        self.assertIn("[1]", text)
        self.assertIn("[2]", text)
        self.assertNotIn("[9]", text)
        self.assertEqual(invalid, [9])

    def test_greeting(self) -> None:
        answer = self.service.ask("привет")
        self.assertFalse(answer.refused)
        self.assertEqual(answer.provider, "dialog")
        self.assertIn("ИИ-наставник", answer.text)

    def test_greeting_with_question(self) -> None:
        answer = self.service.ask("привет, сколько лабораторных по алгоритмам?")
        self.assertFalse(answer.refused)
        self.assertNotEqual(answer.provider, "dialog")
        self.assertIn("8", answer.text)

    def test_smalltalk_and_capabilities(self) -> None:
        for question in ["как дела?", "кто ты", "что ты умеешь", "спасибо", "пока"]:
            answer = self.service.ask(question)
            self.assertFalse(answer.refused, question)
            self.assertEqual(answer.provider, "dialog", question)

    def test_quiz_is_topic_knowledge_only(self) -> None:
        answer = self.service.quiz(topic="хеш-таблицы", count=4)
        self.assertIn("Проверочная работа", answer.text)
        low = answer.text.lower()
        self.assertNotIn("на какой неделе", low)
        self.assertNotIn("сколько лабораторных", low)
        self.assertNotIn("заполните пропуск: тема", low)
        self.assertTrue(
            any(word in low for word in ["хеш", "коллиз", "адресац"]),
            answer.text,
        )

    def test_scan_pdf_gives_clear_error(self) -> None:
        try:
            import pypdf  # noqa: F401
        except Exception:
            self.skipTest("pypdf is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            from pypdf import PdfWriter

            settings = temp_settings(tmp)
            path = Path(tmp) / "scan.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=300, height=300)
            with path.open("wb") as handle:
                writer.write(handle)
            service = RAGService(settings)
            report = service.ingest_paths([path], reset=True)
            self.assertEqual(report.documents, 0)
            self.assertTrue(any("текстового слоя" in err.lower() or "скан" in err.lower() for err in report.errors))


class DialogTests(unittest.TestCase):
    def test_handle_social(self) -> None:
        reply, rest = handle_social("привет")
        self.assertTrue(reply)
        self.assertEqual(rest, "")

        reply, rest = handle_social("привет, сколько лабораторных?")
        self.assertIsNone(reply)
        self.assertIn("лабораторных", rest.lower())


if __name__ == "__main__":
    unittest.main()
