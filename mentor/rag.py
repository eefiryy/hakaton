"""RAG-сервис: индексация документов, поиск, ответы, планы и квизы."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import numpy as np

from .chunking import Chunk, build_chunks
from .config import Settings
from .dialog import handle_social
from .embeddings import Embedder, get_embedder
from .extractive import (
    answer_is_missing,
    answer_matches_question,
    extractive_answer,
    extractive_explain,
    extractive_plan,
    extractive_quiz,
    extractive_quiz_answer,
)
from .llm import BaseLLM, LLMError, build_llm
from .parsers import ParsedDocument, iter_documents, parse_document
from .prompts import (
    REFUSAL,
    SYSTEM_ANSWER,
    SYSTEM_PLAN,
    SYSTEM_QUIZ,
    USER_ANSWER,
    USER_PLAN,
    USER_QUIZ,
    build_context,
)
from .quizparse import format_quiz, merge_quiz_items, parse_quiz_items
from .retriever import HybridRetriever, RetrievalResult
from .vectorstore import SearchHit, VectorStore, create_store

logger = logging.getLogger(__name__)

_CITATION_RE = re.compile(r"\[(\d{1,2})\]")
_REFUSAL_MARKERS = (
    "нет ответа",
    "не содержит",
    "не указано",
    "не указан",
    "нет информации",
    "не удалось найти",
    "отсутствует в документ",
    "в документах нет",
)


@dataclass
class Source:
    n: int
    id: str
    title: str
    source: str
    discipline: str
    section: str
    page: int
    page_end: int
    score: float
    snippet: str
    cited: bool = False

    def to_dict(self) -> dict:
        return {
            "n": self.n,
            "id": self.id,
            "title": self.title,
            "source": self.source,
            "discipline": self.discipline,
            "section": self.section,
            "page": self.page or None,
            "page_end": self.page_end or None,
            "score": round(self.score, 4),
            "snippet": self.snippet,
            "cited": self.cited,
        }


@dataclass
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)
    confident: bool = False
    refused: bool = False
    provider: str = "extractive"
    model: str = ""
    elapsed_ms: int = 0
    diagnostics: dict = field(default_factory=dict)
    quiz: dict | None = None

    def to_dict(self) -> dict:
        return {
            "answer": self.text,
            "sources": [source.to_dict() for source in self.sources],
            "confident": self.confident,
            "refused": self.refused,
            "provider": self.provider,
            "model": self.model,
            "elapsed_ms": self.elapsed_ms,
            "diagnostics": self.diagnostics,
            "quiz": self.quiz,
        }


@dataclass
class IngestReport:
    documents: int = 0
    chunks: int = 0
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    embedder: str = ""
    backend: str = ""
    elapsed_ms: int = 0

    def to_dict(self) -> dict:
        return {
            "documents": self.documents,
            "chunks": self.chunks,
            "skipped": self.skipped,
            "errors": self.errors,
            "warnings": self.warnings,
            "embedder": self.embedder,
            "backend": self.backend,
            "elapsed_ms": self.elapsed_ms,
        }


def _refused(text: str) -> bool:
    low = (text or "").lower().replace("ё", "е")
    return any(marker in low for marker in _REFUSAL_MARKERS)


def sanitize_citations(text: str, source_count: int) -> tuple[str, list[int]]:
    """Убрать ссылки на несуществующие источники (защита от галлюцинаций)."""
    invalid: list[int] = []

    def replace(match: re.Match) -> str:
        number = int(match.group(1))
        if 1 <= number <= source_count:
            return match.group(0)
        invalid.append(number)
        return ""

    cleaned = _CITATION_RE.sub(replace, text or "")
    cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, sorted(set(invalid))


def _snippet(text: str, limit: int = 260) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


class RAGService:
    def __init__(self, settings: Settings, embedder: Embedder | None = None):
        self.settings = settings
        settings.ensure_dirs()
        self.embedder = embedder or get_embedder(
            settings.embedding_backend, settings.embedding_model
        )
        self.store: VectorStore = create_store(
            settings.vector_backend, settings.index_dir, settings.collection
        )
        self.retriever = HybridRetriever(
            self.store,
            self.embedder,
            top_k=settings.top_k,
            min_score=settings.min_score,
            bm25_weight=settings.bm25_weight,
        )
        self.llm: BaseLLM | None = build_llm(settings)
        self.manifest_path = settings.index_dir / "manifest.json"
        self._lock = threading.Lock()
        self.embedder_mismatch: str = ""
        try:
            self._check_manifest()
        except ValueError as exc:
            # Не блокируем запуск: пользователь должен иметь возможность
            # переиндексировать базу командой ingest --reset.
            self.embedder_mismatch = str(exc)
            logger.warning(self.embedder_mismatch)

    # ------------------------------------------------------------------ manifest
    def _read_manifest(self) -> dict:
        if not self.manifest_path.exists():
            return {}
        try:
            return json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _write_manifest(self, data: dict) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _check_manifest(self) -> None:
        if self.store.count() == 0:
            return
        manifest = self._read_manifest()
        stored = manifest.get("embedder")
        if stored and stored != self.embedder.name:
            raise ValueError(
                f"Индекс построен эмбеддером «{stored}», а сейчас выбран "
                f"«{self.embedder.name}». Переиндексируйте базу: "
                "python -m mentor.cli ingest data/raw --reset"
            )

    def _update_manifest(self, documents: dict[str, dict] | None = None) -> None:
        manifest = self._read_manifest()
        manifest.update(
            {
                "embedder": self.embedder.name,
                "dim": int(self.embedder.dim),
                "vector_backend": self.store.backend,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        if documents is not None:
            manifest["documents"] = documents
        manifest.setdefault("documents", {})
        self._write_manifest(manifest)

    # ------------------------------------------------------------------ ingest
    def ingest_paths(
        self,
        paths: Iterable[str | Path],
        reset: bool = False,
        replace: bool = True,
    ) -> IngestReport:
        started = time.perf_counter()
        report = IngestReport(embedder=self.embedder.name, backend=self.store.backend)
        files: list[Path] = []
        for path in paths:
            path = Path(path)
            if path.is_dir():
                files.extend(iter_documents(path))
            elif path.is_file():
                files.append(path)
            else:
                report.errors.append(f"Не найдено: {path}")

        with self._lock:
            if reset:
                self.store.reset()
                if self.manifest_path.exists():
                    self.manifest_path.unlink()
            self._check_manifest()
            manifest = self._read_manifest()
            documents: dict[str, dict] = dict(manifest.get("documents", {}))

            for path in files:
                if path.suffix.lower() not in {".pdf", ".docx", ".txt", ".md"}:
                    report.skipped.append(path.name)
                    continue
                try:
                    document = parse_document(path)
                except Exception as exc:
                    report.errors.append(f"{path.name}: {exc}")
                    continue
                chunks = build_chunks(
                    document,
                    chunk_size=self.settings.chunk_size,
                    chunk_overlap=self.settings.chunk_overlap,
                )
                report.warnings.extend(f"{path.name}: {w}" for w in document.warnings)
                if not chunks:
                    report.errors.append(
                        f"{path.name}: не удалось выделить текст. "
                        "Возможно, это скан без текстового слоя — загрузите DOCX "
                        "или PDF с текстом."
                    )
                    continue
                if replace:
                    self.store.delete_doc(document.doc_id)
                try:
                    vectors = self._embed_chunks(chunks)
                    self.store.add(chunks, vectors)
                except Exception as exc:
                    report.errors.append(f"{path.name}: ошибка индексации: {exc}")
                    continue
                report.documents += 1
                report.chunks += len(chunks)
                documents[document.doc_id] = {
                    **document.summary(),
                    "chunks": len(chunks),
                    "ingested_at": datetime.now(timezone.utc).isoformat(),
                }
                logger.info("Индексирован %s: %s чанков", path.name, len(chunks))

            self._update_manifest(documents)
            self.embedder_mismatch = ""
            self.retriever.refresh()
        report.elapsed_ms = int((time.perf_counter() - started) * 1000)
        return report

    def _embed_chunks(self, chunks: list[Chunk]) -> np.ndarray:
        vectors = []
        batch = 32
        for start in range(0, len(chunks), batch):
            part = chunks[start : start + batch]
            vectors.append(self.embedder.embed_documents([c.embed_text for c in part]))
        return np.vstack(vectors) if vectors else np.zeros((0, self.embedder.dim), np.float32)

    # ------------------------------------------------------------------ helpers
    def _filters(self, discipline: str | None = None) -> dict | None:
        return {"discipline": discipline} if discipline else None

    def _sources(
        self, hits: list[SearchHit], answer_text: str, cited_only: bool = False
    ) -> list[Source]:
        cited_numbers = {int(m) for m in _CITATION_RE.findall(answer_text or "")}
        sources = []
        for number, hit in enumerate(hits, start=1):
            meta = hit.metadata
            sources.append(
                Source(
                    n=number,
                    id=hit.id,
                    title=str(meta.get("title", "")),
                    source=str(meta.get("source", "")),
                    discipline=str(meta.get("discipline", "")),
                    section=str(meta.get("section", "")),
                    page=int(meta.get("page") or 0),
                    page_end=int(meta.get("page_end") or 0),
                    score=float(hit.score),
                    snippet=_snippet(hit.text),
                    cited=number in cited_numbers,
                )
            )
        if cited_only and cited_numbers:
            cited_sources = [source for source in sources if source.cited]
            if cited_sources:
                return cited_sources
        return sources

    def _retrieve(
        self, query: str, k: int | None = None, discipline: str | None = None
    ) -> RetrievalResult:
        return self.retriever.search(query, k=k, filters=self._filters(discipline))

    def _confidence_label(self, result: RetrievalResult) -> str:
        if not result.confident:
            return "low"
        if result.top_dense >= 0.5 or result.coverage >= 0.7:
            return "high"
        return "medium"

    def _call_llm(self, messages: list[dict], max_tokens: int = 1600) -> tuple[str, str, dict]:
        if self.llm is None:
            raise LLMError("LLM не настроена")
        response = self.llm.chat(
            messages,
            temperature=self.settings.llm_temperature,
            max_tokens=max_tokens,
        )
        return response.text, response.model, {"usage": response.usage, "provider": response.provider}

    # ------------------------------------------------------------------ ask
    def ask(
        self,
        question: str,
        k: int | None = None,
        discipline: str | None = None,
        student_context: str | None = None,
    ) -> Answer:
        started = time.perf_counter()
        question = (question or "").strip()
        if not question:
            raise ValueError("Пустой вопрос")
        social, cleaned = handle_social(question)
        if social:
            elapsed = int((time.perf_counter() - started) * 1000)
            return Answer(
                text=social,
                provider="dialog",
                confident=True,
                elapsed_ms=elapsed,
                diagnostics={"intent": "social"},
            )
        if cleaned:
            question = cleaned
        if self.embedder_mismatch:
            return Answer(
                text=self.embedder_mismatch,
                provider="extractive",
                diagnostics={"embedder_mismatch": True},
            )
        if self.store.count() == 0:
            return Answer(
                text="База знаний пуста. Загрузите учебные планы или рабочие программы "
                "(PDF/DOCX), затем повторите вопрос.",
                provider="extractive",
                diagnostics={"empty_index": True},
            )

        result = self._retrieve(question, k=k, discipline=discipline)
        context = build_context(result.hits, self.settings.max_context_chars)
        provider = self.llm.provider if self.llm else "extractive"
        model = self.llm.model if self.llm else ""
        llm_error = ""
        invalid: list[int] = []

        if self.llm is not None:
            messages = [
                {"role": "system", "content": SYSTEM_ANSWER},
                {
                    "role": "user",
                    "content": (
                        USER_ANSWER.format(question=question, context=context)
                        + (
                            f"\n\nПерсональный контекст студента:\n{student_context}"
                            if student_context
                            else ""
                        )
                    ),
                },
            ]
            try:
                text, model, _ = self._call_llm(messages, max_tokens=1400)
                text = text.strip()
                if not text:
                    raise LLMError("Пустой ответ модели")
                text, invalid = sanitize_citations(text, len(result.hits))
                # Дополнительный предохранитель: слабый контекст + нет ссылок = отказ.
                if not result.confident and not _CITATION_RE.search(text):
                    text = REFUSAL
            except Exception as exc:
                logger.warning("LLM недоступна, экстрактивный фолбэк: %s", exc)
                llm_error = str(exc)
                text = extractive_answer(question, result.hits, result.confident)
                provider = "extractive"
                model = "fallback"
        else:
            text = extractive_answer(question, result.hits, result.confident)

        sources = self._sources(result.hits, text)
        refused = _refused(text) or text.strip() == REFUSAL
        elapsed = int((time.perf_counter() - started) * 1000)
        return Answer(
            text=text,
            sources=sources,
            confident=result.confident,
            refused=refused,
            provider=provider,
            model=model,
            elapsed_ms=elapsed,
            diagnostics={
                "confidence": self._confidence_label(result),
                "top_dense": result.top_dense,
                "top_bm25": result.top_bm25,
                "coverage": result.coverage,
                "retrieval": result.diagnostics,
                "invalid_citations": invalid,
                "llm_error": llm_error,
                "embedder": self.embedder.name,
                "vector_backend": self.store.backend,
            },
        )

    # ------------------------------------------------------------------ plan
    def plan(self, days: int = 7, discipline: str | None = None) -> Answer:
        started = time.perf_counter()
        days = max(1, min(int(days or 7), 30))
        if self.store.count() == 0:
            return Answer(
                text="База знаний пуста. Загрузите рабочие программы, чтобы построить план.",
                provider="extractive",
            )
        query = (
            "тематический план содержание дисциплины темы недели лабораторные "
            "дедлайны формы контроля"
        )
        if discipline:
            query += f" {discipline}"
        result = self._retrieve(query, k=12, discipline=discipline)
        context = build_context(result.hits, self.settings.max_context_chars)
        hint = f"Дисциплина: {discipline}." if discipline else "Дисциплина не указана — выбери подходящую из контекста."
        provider = self.llm.provider if self.llm else "extractive"
        model = self.llm.model if self.llm else ""
        llm_error = ""
        invalid: list[int] = []

        if self.llm is not None:
            messages = [
                {"role": "system", "content": SYSTEM_PLAN},
                {
                    "role": "user",
                    "content": USER_PLAN.format(days=days, discipline_hint=hint, context=context),
                },
            ]
            try:
                text, model, _ = self._call_llm(messages, max_tokens=2000)
                text, invalid = sanitize_citations(text, len(result.hits))
                if not text:
                    raise LLMError("Пустой ответ модели")
            except Exception as exc:
                logger.warning("LLM недоступна для плана, экстрактивный фолбэк: %s", exc)
                llm_error = str(exc)
                text = extractive_plan(result.hits, days)
                provider = "extractive"
                model = "fallback"
        else:
            text = extractive_plan(result.hits, days)

        sources = self._sources(result.hits, text, cited_only=True)
        return Answer(
            text=text,
            sources=sources,
            confident=result.confident,
            provider=provider,
            model=model,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            diagnostics={
                "days": days,
                "discipline": discipline,
                "top_dense": result.top_dense,
                "invalid_citations": invalid,
                "llm_error": llm_error,
            },
        )

    # ------------------------------------------------------------------ quiz
    def quiz(
        self,
        topic: str = "",
        count: int = 5,
        discipline: str | None = None,
    ) -> Answer:
        started = time.perf_counter()
        count = max(3, min(int(count or 5), 10))
        if self.store.count() == 0:
            return Answer(
                text="База знаний пуста. Загрузите учебные материалы, чтобы собрать проверочную работу.",
                provider="extractive",
            )
        query = topic.strip() or "ключевые понятия определения термины"
        if discipline:
            query += f" {discipline}"
        result = self._retrieve(query, k=10, discipline=discipline)
        context = build_context(result.hits, self.settings.max_context_chars)
        hint = f"Дисциплина: {discipline}." if discipline else ""
        provider = self.llm.provider if self.llm else "extractive"
        model = self.llm.model if self.llm else ""
        llm_error = ""
        invalid: list[int] = []

        if self.llm is not None:
            system = SYSTEM_QUIZ.format(
                count=count,
                mix="2 вопроса на знание фактов, 2 на понимание, 1 на применение",
            )
            messages = [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": USER_QUIZ.format(
                        topic=topic or "ключевые темы", discipline_hint=hint, context=context
                    ),
                },
            ]
            try:
                raw, model, _ = self._call_llm(messages, max_tokens=2000)
                raw, invalid = sanitize_citations(raw, len(result.hits))
                if not raw:
                    raise LLMError("Пустой ответ модели")
                text = raw
            except Exception as exc:
                logger.warning("LLM недоступна для квиза, экстрактивный фолбэк: %s", exc)
                llm_error = str(exc)
                text = extractive_quiz(result.hits, topic, count)
                provider = "extractive"
                model = "fallback"
        else:
            text = extractive_quiz(result.hits, topic, count)

        # Приводим ответ к единому виду: список пар «вопрос — ответ».
        # GigaChat может вернуть меньше вопросов или написать ответ сразу
        # под вопросом — парсер вытаскивает ответы, чтобы фронтенд не
        # показывал их студенту до самопроверки.
        items = parse_quiz_items(text)
        if len(items) < count:
            extra = parse_quiz_items(extractive_quiz(result.hits, topic, count))
            items = merge_quiz_items(items, extra, limit=count)
        if len(items) < count and topic:
            # Если по узкой теме документов мало, добираем вопросы из тех же
            # найденных фрагментов, но без фильтра по теме.
            extra = parse_quiz_items(extractive_quiz(result.hits, "", count))
            items = merge_quiz_items(items, extra, limit=count)
        if len(items) > count:
            items = items[:count]

        # Проверяем ответы: модель может написать заглушку «Ответ не найден
        # в документах» или дать ответ не к тому вопросу. В этом случае
        # подбираем ответ из тех же фрагментов по ключевым словам вопроса.
        for item in items:
            answer = item.get("answer", "")
            needs_fix = answer_is_missing(answer) or not answer_matches_question(
                item.get("question", ""), answer
            )
            if not needs_fix:
                continue
            replacement = extractive_quiz_answer(item.get("question", ""), result.hits)
            if replacement:
                item["answer"] = replacement

        broken = [
            item for item in items
            if answer_is_missing(item.get("answer", ""))
            or not answer_matches_question(item.get("question", ""), item.get("answer", ""))
        ]
        if broken:
            kept = [item for item in items if item not in broken]
            extra = parse_quiz_items(extractive_quiz(result.hits, topic, count))
            items = merge_quiz_items(kept, extra, limit=count)

        note = ""
        if items and len(items) < count:
            note = f"По документам удалось собрать {len(items)} из {count} вопросов."
        if items:
            full_text, questions_text, answers_text = format_quiz(items, topic, note)
        else:
            full_text = text
            questions_text = text
            answers_text = ""

        sources = self._sources(result.hits, full_text, cited_only=True)
        return Answer(
            text=full_text,
            sources=sources,
            confident=result.confident,
            provider=provider,
            model=model,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            diagnostics={
                "topic": topic,
                "requested": count,
                "count": len(items),
                "invalid_citations": invalid,
                "llm_error": llm_error,
            },
            quiz={
                "items": items,
                "questions": questions_text,
                "answers": answers_text,
                "count": len(items),
                "requested": count,
                "note": note,
            },
        )

    def explain(self, topic: str, discipline: str | None = None) -> Answer:
        result = self._retrieve(topic, discipline=discipline)
        text = extractive_explain(topic, result.hits, result.confident)
        return Answer(
            text=text,
            sources=self._sources(result.hits, text),
            confident=result.confident,
            refused=_refused(text),
            provider="extractive",
        )

    # ------------------------------------------------------------------ info
    def stats(self) -> dict:
        manifest = self._read_manifest()
        documents = manifest.get("documents", {})
        return {
            "ready": self.store.count() > 0,
            "chunks": self.store.count(),
            "documents": len(documents),
            "embedder": self.embedder.name,
            "vector_backend": self.store.backend,
            "llm_provider": self.llm.provider if self.llm else "extractive",
            "llm_model": self.llm.model if self.llm else "",
            "settings": self.settings.public_dict(),
        }

    def documents(self) -> list[dict]:
        manifest = self._read_manifest()
        return sorted(
            manifest.get("documents", {}).values(),
            key=lambda item: str(item.get("source", "")).lower(),
        )

    def disciplines(self) -> list[dict]:
        groups: dict[str, dict] = {}
        for hit in self.store.all_chunks():
            meta = hit.metadata
            name = str(meta.get("discipline", "")).strip() or "Без названия"
            group = groups.setdefault(
                name,
                {"name": name, "chunks": 0, "sources": set(), "sections": set()},
            )
            group["chunks"] += 1
            group["sources"].add(str(meta.get("source", "")))
            group["sections"].add(str(meta.get("section", "")))
        result = []
        for group in groups.values():
            result.append(
                {
                    "name": group["name"],
                    "chunks": group["chunks"],
                    "sources": sorted(group["sources"]),
                    "sections": sorted(group["sections"]),
                }
            )
        return sorted(result, key=lambda item: item["name"].lower())

    def reset(self) -> None:
        with self._lock:
            self.store.reset()
            if self.manifest_path.exists():
                self.manifest_path.unlink()
            self.retriever.refresh()
