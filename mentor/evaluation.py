"""Оценка качества RAG: поиск, ответы, цитаты и отказы.

Метрики намеренно прозрачные и воспроизводимые без «судьи-LLM»:
* retrieval hit / MRR / source recall — попал ли нужный документ в контекст;
* keyword recall — есть ли в ответе ожидаемые факты;
* citation presence / validity / source accuracy — подкреплён ли ответ ссылками;
* refusal accuracy — не выдумывает ли система ответ там, где его нет;
* hallucination flags — ответы без цитат, с несуществующими ссылками или
  ответы на вопросы вне базы знаний.
"""

from __future__ import annotations

import json
import re
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .prompts import REFUSAL
from .rag import Answer, RAGService, _CITATION_RE

DEFAULT_QUESTIONS = Path(__file__).resolve().parent.parent / "eval" / "questions.jsonl"


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower().replace("ё", "е")).strip()


def keyword_found(answer: str, keyword: str) -> bool:
    answer_norm = normalize(answer)
    keyword_norm = normalize(keyword)
    if not keyword_norm:
        return True
    if keyword_norm.isdigit():
        return re.search(rf"(?<!\d){re.escape(keyword_norm)}(?!\d)", answer_norm) is not None
    return keyword_norm in answer_norm


@dataclass
class Case:
    id: str
    question: str
    type: str = "fact"
    expected_sources: list[str] | None = None
    expected_keywords: list[str] | None = None
    should_refuse: bool = False

    def __post_init__(self) -> None:
        self.expected_sources = self.expected_sources or []
        self.expected_keywords = self.expected_keywords or []


def load_cases(path: str | Path = DEFAULT_QUESTIONS) -> list[Case]:
    cases = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            cases.append(
                Case(
                    id=data.get("id", f"q{len(cases) + 1}"),
                    question=data["question"],
                    type=data.get("type", "fact"),
                    expected_sources=data.get("expected_sources", []),
                    expected_keywords=data.get("expected_keywords", []),
                    should_refuse=bool(data.get("should_refuse", False)),
                )
            )
    return cases


def _citation_numbers(text: str) -> list[int]:
    return [int(number) for number in _CITATION_RE.findall(text or "")]


def score_case(case: Case, answer: Answer) -> dict:
    sources = answer.sources
    source_names = [source.source for source in sources]
    expected = case.expected_sources

    matched_expected = [name for name in expected if name in source_names]
    retrieval_hit = bool(matched_expected)
    source_recall = len(matched_expected) / len(expected) if expected else 0.0
    mrr = 0.0
    if expected:
        for rank, source in enumerate(sources, start=1):
            if source.source in expected:
                mrr = 1.0 / rank
                break

    keyword_matches = [
        keyword for keyword in case.expected_keywords if keyword_found(answer.text, keyword)
    ]
    keyword_recall = (
        len(keyword_matches) / len(case.expected_keywords)
        if case.expected_keywords
        else 1.0
    )
    keyword_all = keyword_recall >= 1.0

    citations = _citation_numbers(answer.text)
    valid_citations = [number for number in citations if 1 <= number <= len(sources)]
    invalid_citations = [number for number in citations if not (1 <= number <= len(sources))]
    citation_presence = bool(valid_citations)
    citation_validity = len(valid_citations) / len(citations) if citations else None
    citation_source_ok = None
    if valid_citations and expected:
        ok = sum(
            1
            for number in valid_citations
            if number - 1 < len(sources) and sources[number - 1].source in expected
        )
        citation_source_ok = ok / len(valid_citations)

    refused = answer.refused
    refusal_ok = refused == case.should_refuse

    hallucination = False
    if case.should_refuse:
        hallucination = not refused
    else:
        hallucination = bool(invalid_citations) or (not refused and not citation_presence)

    if case.should_refuse:
        score = 1.0 if refusal_ok else 0.0
    else:
        score = (
            0.30 * keyword_recall
            + 0.20 * source_recall
            + 0.20 * (1.0 if citation_presence else 0.0)
            + 0.15 * (1.0 if refusal_ok else 0.0)
            + 0.15 * (citation_source_ok if citation_source_ok is not None else 0.0)
        )

    return {
        "id": case.id,
        "type": case.type,
        "question": case.question,
        "should_refuse": case.should_refuse,
        "answer": answer.text,
        "refused": refused,
        "provider": answer.provider,
        "model": answer.model,
        "elapsed_ms": answer.elapsed_ms,
        "retrieved_sources": source_names,
        "expected_sources": expected,
        "retrieval_hit": retrieval_hit,
        "source_recall": source_recall,
        "mrr": mrr,
        "expected_keywords": case.expected_keywords,
        "matched_keywords": keyword_matches,
        "keyword_recall": keyword_recall,
        "keyword_all": keyword_all,
        "citations": citations,
        "valid_citations": valid_citations,
        "invalid_citations": invalid_citations,
        "citation_presence": citation_presence,
        "citation_validity": citation_validity,
        "citation_source_ok": citation_source_ok,
        "refusal_ok": refusal_ok,
        "hallucination_flag": hallucination,
        "score": score,
        "confident": answer.confident,
        "top_dense": answer.diagnostics.get("top_dense"),
        "coverage": answer.diagnostics.get("coverage"),
    }


def _mean(values: list[float | None]) -> float | None:
    clean = [value for value in values if value is not None]
    return statistics.fmean(clean) if clean else None


def summarize(rows: list[dict]) -> dict:
    answerable = [row for row in rows if not row["should_refuse"]]
    refusals = [row for row in rows if row["should_refuse"]]
    citation_counts = sum(len(row["citations"]) for row in rows)
    valid_counts = sum(len(row["valid_citations"]) for row in rows)
    return {
        "cases": len(rows),
        "answerable_cases": len(answerable),
        "refusal_cases": len(refusals),
        "retrieval_hit_rate": _mean([1.0 if row["retrieval_hit"] else 0.0 for row in rows if row["expected_sources"]]),
        "mrr": _mean([row["mrr"] for row in rows if row["expected_sources"]]),
        "source_recall": _mean([row["source_recall"] for row in rows if row["expected_sources"]]),
        "keyword_recall": _mean([row["keyword_recall"] for row in answerable]),
        "keyword_all_rate": _mean([1.0 if row["keyword_all"] else 0.0 for row in answerable]),
        "citation_presence_rate": _mean(
            [1.0 if row["citation_presence"] else 0.0 for row in answerable]
        ),
        "citation_validity": (valid_counts / citation_counts) if citation_counts else None,
        "citation_source_accuracy": _mean([row["citation_source_ok"] for row in answerable]),
        "refusal_accuracy": _mean([1.0 if row["refusal_ok"] else 0.0 for row in rows]),
        "answer_score": _mean([row["score"] for row in rows]),
        "hallucination_flags": sum(1 for row in rows if row["hallucination_flag"]),
        "avg_elapsed_ms": _mean([row["elapsed_ms"] for row in rows]),
    }


def _fmt(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _by_type(rows: list[dict]) -> list[dict]:
    result = []
    for type_name in sorted({row["type"] for row in rows}):
        subset = [row for row in rows if row["type"] == type_name]
        result.append(
            {
                "type": type_name,
                "cases": len(subset),
                "score": _mean([row["score"] for row in subset]),
                "retrieval_hit_rate": _mean(
                    [1.0 if row["retrieval_hit"] else 0.0 for row in subset if row["expected_sources"]]
                ),
                "refusal_accuracy": _mean([1.0 if row["refusal_ok"] else 0.0 for row in subset]),
            }
        )
    return result


def build_markdown(report: dict) -> str:
    summary = report["summary"]
    lines = [
        "# Оценка качества ИИ-наставника (RAG)",
        "",
        f"Дата запуска: {report['created_at']}  ",
        f"Вопросов: {summary['cases']}  ",
        f"Эмбеддер: `{report['config']['embedder']}`  ",
        f"Векторное хранилище: `{report['config']['vector_backend']}`  ",
        f"Генерация: `{report['config']['provider']}` / `{report['config']['model']}`  ",
        f"Top-K: {report['config']['k']}",
        "",
        "## Сводка",
        "",
        "| Метрика | Значение |",
        "|---|---|",
        f"| Попадание нужного источника в Top-K | {_fmt(summary['retrieval_hit_rate'])} |",
        f"| MRR (средний обратный ранг) | {_fmt(summary['mrr'])} |",
        f"| Полнота ожидаемых источников | {_fmt(summary['source_recall'])} |",
        f"| Полнота ключевых фактов | {_fmt(summary['keyword_recall'])} |",
        f"| Доля ответов со всеми фактами | {_fmt(summary['keyword_all_rate'])} |",
        f"| Доля ответов с цитатами | {_fmt(summary['citation_presence_rate'])} |",
        f"| Валидность цитат | {_fmt(summary['citation_validity'])} |",
        f"| Точность цитат по источнику | {_fmt(summary['citation_source_accuracy'])} |",
        f"| Точность отказов | {_fmt(summary['refusal_accuracy'])} |",
        f"| Итоговый балл | {_fmt(summary['answer_score'])} |",
        f"| Флаги возможных галлюцинаций | {summary['hallucination_flags']} |",
        f"| Среднее время ответа, мс | {_fmt(summary['avg_elapsed_ms'], 0)} |",
        "",
        "## По типам вопросов",
        "",
        "| Тип | Вопросов | Балл | Поиск | Отказы |",
        "|---|---|---|---|---|",
    ]
    for item in report["by_type"]:
        lines.append(
            f"| {item['type']} | {item['cases']} | {_fmt(item['score'])} | "
            f"{_fmt(item['retrieval_hit_rate'])} | {_fmt(item['refusal_accuracy'])} |"
        )
    lines += [
        "",
        "## Результаты по вопросам",
        "",
        "| № | Вопрос | Тип | Поиск | Факты | Отказ | Цитаты | Балл |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in report["rows"]:
        question = row["question"].replace("|", "\\|")
        if len(question) > 70:
            question = question[:69] + "…"
        facts = (
            f"{len(row['matched_keywords'])}/{len(row['expected_keywords'])}"
            if row["expected_keywords"]
            else "—"
        )
        citations = (
            f"{len(row['valid_citations'])}/{len(row['citations'])}"
            if row["citations"]
            else "0"
        )
        lines.append(
            f"| {row['id']} | {question} | {row['type']} | "
            f"{'✓' if row['retrieval_hit'] else '—'} | {facts} | "
            f"{'✓' if row['refusal_ok'] else '✗'} | {citations} | {_fmt(row['score'])} |"
        )

    failures = [
        row
        for row in report["rows"]
        if row["score"] < 0.75 or row["hallucination_flag"]
    ]
    if failures:
        lines += ["", "## Что требует внимания", ""]
        for row in failures:
            lines += [
                f"### {row['id']} — {row['question']}",
                "",
                f"- Поиск: `{row['retrieved_sources']}`; ожидалось `{row['expected_sources']}`",
                f"- Факты: `{row['matched_keywords']}` из `{row['expected_keywords']}`",
                f"- Отказ: `{row['refused']}` (ожидался `{row['should_refuse']}`)",
                f"- Цитаты: `{row['citations']}`; невалидные: `{row['invalid_citations']}`",
                f"- Ответ: {row['answer'][:700]}",
                "",
            ]
    lines += [
        "",
        "## Ограничения методики",
        "",
        "- Проверка фактов идёт по ключевым словам, а не по смыслу: это быстрый и",
        "  воспроизводимый прокси, но он не заменяет экспертную оценку преподавателя.",
        "- Набор вопросов небольшой (демонстрационный). Для реального внедрения его",
        "  нужно расширить вопросами по всем дисциплинам и провести слепую оценку.",
        "- Ответы LLM проверяются на валидность ссылок, но не на каждое утверждение;",
        "  для строгой проверки нужен NLI/LLM-as-judge или ручная разметка.",
        "",
    ]
    return "\n".join(lines)


def run_evaluation(
    service: RAGService,
    questions_path: str | Path = DEFAULT_QUESTIONS,
    k: int | None = None,
    report_path: str | Path | None = None,
) -> dict:
    cases = load_cases(questions_path)
    rows = []
    for case in cases:
        try:
            answer = service.ask(case.question, k=k)
        except Exception as exc:  # ошибка одного вопроса не должна ронять отчёт
            answer = Answer(
                text=f"Ошибка выполнения: {exc}",
                refused=False,
                provider="error",
                diagnostics={"error": str(exc)},
            )
        rows.append(score_case(case, answer))

    summary = summarize(rows)
    report = {
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "config": {
            "embedder": service.embedder.name,
            "vector_backend": service.store.backend,
            "provider": service.llm.provider if service.llm else "extractive",
            "model": service.llm.model if service.llm else "extractive",
            "k": k or service.settings.top_k,
            "questions": str(questions_path),
        },
        "summary": summary,
        "by_type": _by_type(rows),
        "rows": rows,
    }

    if report_path is None:
        report_path = service.settings.reports_dir / "eval_report.md"
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(build_markdown(report), encoding="utf-8")
    report_path.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report["report_path"] = str(report_path)
    return report
