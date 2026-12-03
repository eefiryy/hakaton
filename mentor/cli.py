"""CLI проекта «ИИ-наставник»."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from .config import BASE_DIR, Settings, get_settings
from .rag import Answer, RAGService
from .sample_data import demo_files, ensure_sample_documents

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

console = Console(highlight=False)
app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="ИИ-наставник по обучению: RAG поверх учебных планов и рабочих программ.",
)


def _settings(
    embedding: Optional[str] = None,
    vector: Optional[str] = None,
    llm: Optional[str] = None,
) -> Settings:
    settings = get_settings()
    updates = {}
    if embedding:
        updates["embedding_backend"] = embedding
    if vector:
        updates["vector_backend"] = vector
    if llm:
        updates["llm_provider"] = llm
    return replace(settings, **updates) if updates else settings


def _service(**kwargs) -> RAGService:
    return RAGService(_settings(**kwargs))


def _print_answer(answer: Answer, show_diagnostics: bool = True) -> None:
    console.print()
    console.print(Markdown(answer.text or "_(пустой ответ)_"))
    if answer.sources:
        table = Table(title="Источники", show_lines=False, header_style="bold cyan")
        table.add_column("№", justify="right", width=3)
        table.add_column("Файл", overflow="fold")
        table.add_column("Раздел", overflow="fold")
        table.add_column("Стр.", justify="center", width=6)
        table.add_column("Цитата", justify="center", width=7)
        table.add_column("Фрагмент", overflow="fold", max_width=60)
        for source in answer.sources:
            page = str(source.page) if source.page else "—"
            if source.page_end and source.page_end != source.page:
                page = f"{source.page}–{source.page_end}"
            table.add_row(
                str(source.n),
                source.source,
                source.section,
                page,
                "да" if source.cited else "—",
                source.snippet,
            )
        console.print(table)
    if show_diagnostics:
        diag = answer.diagnostics or {}
        parts = [
            f"провайдер: [bold]{answer.provider}[/bold]"
            + (f" ({answer.model})" if answer.model else ""),
            f"уверенность: {diag.get('confidence', '—')}",
            f"top-dense: {diag.get('top_dense', '—')}",
            f"покрытие запроса: {diag.get('coverage', '—')}",
            f"время: {answer.elapsed_ms} мс",
        ]
        if diag.get("invalid_citations"):
            parts.append(f"[yellow]невалидные ссылки: {diag['invalid_citations']}[/yellow]")
        if diag.get("llm_error"):
            parts.append(f"[yellow]LLM-фолбэк: {diag['llm_error']}[/yellow]")
        console.print(Panel(" · ".join(parts), title="Диагностика", border_style="dim"))


@app.command()
def init() -> None:
    """Создать каталоги данных и показать дальнейшие шаги."""
    settings = get_settings()
    settings.ensure_dirs()
    console.print("[green]Каталоги созданы.[/green]")
    console.print(f"Данные: {settings.data_dir}")
    console.print(f"Индекс: {settings.index_dir}")
    console.print(f"Отчёты: {settings.reports_dir}")
    console.print(
        "\nДальше:\n"
        "  1. Скопируйте .env.example в .env и при необходимости укажите LLM.\n"
        "  2. Положите PDF/DOCX в data/raw.\n"
        "  3. Запустите: python -m mentor.cli ingest data/raw\n"
        "  4. Задайте вопрос: python -m mentor.cli ask \"...\"\n"
        "  5. Откройте веб-интерфейс: python -m mentor.cli serve"
    )


@app.command()
def demo(
    reset: bool = typer.Option(True, help="Пересоздать индекс перед демо"),
    embedding: Optional[str] = typer.Option(None, help="auto | hash | sentence-transformers"),
    llm: Optional[str] = typer.Option(None, help="extractive | openai | gigachat | yandex"),
) -> None:
    """Сгенерировать демо-документы, проиндексировать и показать примеры."""
    settings = _settings(embedding=embedding, llm=llm)
    created = ensure_sample_documents(settings.raw_dir)
    if created:
        console.print("Созданы демо-документы:")
        for path in created:
            console.print(f"  • {path.name}")
    service = RAGService(settings)
    report = service.ingest_paths(demo_files(settings.raw_dir), reset=reset)
    console.print(
        f"\n[green]Индекс готов:[/green] документов {report.documents}, "
        f"чанков {report.chunks}, эмбеддер {report.embedder}, хранилище {report.backend}"
    )
    if report.errors:
        for error in report.errors:
            console.print(f"[red]Ошибка: {error}[/red]")

    examples = [
        "Сколько лабораторных работ по алгоритмам и структурам данных?",
        "Разрешено ли использовать генеративные ИИ-инструменты в курсе по ИИ?",
        "Сколько стоит обучение в УрФУ?",
    ]
    for question in examples:
        console.rule(f"Вопрос: {question}")
        answer = service.ask(question)
        _print_answer(answer)

    console.rule("План на 7 дней")
    plan = service.plan(7)
    _print_answer(plan, show_diagnostics=False)
    console.print(
        "\n[dim]Веб-интерфейс: python -m mentor.cli serve → http://127.0.0.1:8000[/dim]"
    )


@app.command()
def ingest(
    paths: list[str] = typer.Argument(..., help="Файлы или каталоги с PDF/DOCX/TXT/MD"),
    reset: bool = typer.Option(False, help="Очистить индекс перед загрузкой"),
    embedding: Optional[str] = typer.Option(None, help="auto | hash | sentence-transformers"),
    vector: Optional[str] = typer.Option(None, help="chroma | faiss | numpy"),
    llm: Optional[str] = typer.Option(None, help="extractive | openai | gigachat | yandex"),
) -> None:
    """Разобрать документы и построить векторный индекс."""
    service = _service(embedding=embedding, vector=vector, llm=llm)
    try:
        report = service.ingest_paths(paths, reset=reset)
    except ValueError as exc:
        console.print(f"[red]Ошибка:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    console.print(
        f"[green]Готово:[/green] документов {report.documents}, чанков {report.chunks}, "
        f"эмбеддер {report.embedder}, хранилище {report.backend}, "
        f"время {report.elapsed_ms} мс"
    )
    if report.skipped:
        console.print(f"[yellow]Пропущено:[/yellow] {', '.join(report.skipped)}")
    for warning in report.warnings:
        console.print(f"[yellow]Предупреждение:[/yellow] {warning}")
    for error in report.errors:
        console.print(f"[red]Ошибка:[/red] {error}")
    if report.errors and not report.documents:
        raise typer.Exit(code=1)


@app.command()
def ask(
    question: str = typer.Argument(..., help="Вопрос студента"),
    k: Optional[int] = typer.Option(None, help="Сколько фрагментов использовать"),
    discipline: Optional[str] = typer.Option(None, help="Ограничить одной дисциплиной"),
    embedding: Optional[str] = typer.Option(None),
    llm: Optional[str] = typer.Option(None),
) -> None:
    """Задать вопрос по загруженным документам."""
    service = _service(embedding=embedding, llm=llm)
    answer = service.ask(question, k=k, discipline=discipline)
    _print_answer(answer)


@app.command()
def plan(
    days: int = typer.Option(7, min=1, max=30, help="Горизонт планирования, дней"),
    discipline: Optional[str] = typer.Option(None),
    llm: Optional[str] = typer.Option(None),
) -> None:
    """Построить учебный план по тематическому плану дисциплины."""
    service = _service(llm=llm)
    answer = service.plan(days=days, discipline=discipline)
    _print_answer(answer, show_diagnostics=False)


@app.command()
def quiz(
    topic: str = typer.Option("", help="Тема проверочной работы"),
    count: int = typer.Option(5, min=3, max=10),
    discipline: Optional[str] = typer.Option(None),
    llm: Optional[str] = typer.Option(None),
) -> None:
    """Собрать проверочную работу по материалам."""
    service = _service(llm=llm)
    answer = service.quiz(topic=topic, count=count, discipline=discipline)
    _print_answer(answer, show_diagnostics=False)


@app.command("eval")
def evaluate(
    k: Optional[int] = typer.Option(None, help="Top-K для оценки"),
    questions: Path = typer.Option(
        BASE_DIR / "eval" / "questions.jsonl", help="JSONL с тестовыми вопросами"
    ),
    report: Optional[Path] = typer.Option(None, help="Путь к Markdown-отчёту"),
    embedding: Optional[str] = typer.Option(None, help="auto | hash | sentence-transformers"),
    llm: Optional[str] = typer.Option(None, help="extractive | openai | gigachat | yandex"),
) -> None:
    """Прогнать тестовый набор и сохранить отчёт о качестве."""
    from .evaluation import run_evaluation

    service = _service(embedding=embedding, llm=llm)
    if service.embedder_mismatch:
        console.print(
            "[yellow]Индекс построен другим эмбеддером — перестраиваю его "
            "под текущие настройки, чтобы оценка была корректной.[/yellow]"
        )
        from .parsers import iter_documents

        rebuild = service.ingest_paths(iter_documents(service.settings.raw_dir), reset=True)
        if rebuild.errors and not rebuild.documents:
            for error in rebuild.errors:
                console.print(f"[red]Ошибка:[/red] {error}")
            raise typer.Exit(code=1)
        console.print(
            f"[green]Индекс перестроен:[/green] документов {rebuild.documents}, "
            f"чанков {rebuild.chunks}, эмбеддер {rebuild.embedder}"
        )
    result = run_evaluation(service, questions_path=questions, k=k, report_path=report)
    summary = result["summary"]
    table = Table(title="Качество RAG", header_style="bold cyan")
    table.add_column("Метрика")
    table.add_column("Значение", justify="right")
    metrics = [
        ("Вопросов", summary["cases"]),
        ("Попадание источника в Top-K", summary["retrieval_hit_rate"]),
        ("MRR", summary["mrr"]),
        ("Полнота фактов", summary["keyword_recall"]),
        ("Ответов с цитатами", summary["citation_presence_rate"]),
        ("Валидность цитат", summary["citation_validity"]),
        ("Точность отказов", summary["refusal_accuracy"]),
        ("Итоговый балл", summary["answer_score"]),
        ("Флаги галлюцинаций", summary["hallucination_flags"]),
    ]
    for name, value in metrics:
        if isinstance(value, float):
            value = f"{value:.3f}"
        table.add_row(str(name), str(value))
    console.print(table)
    console.print(f"Отчёт: [bold]{result['report_path']}[/bold]")


@app.command()
def stats() -> None:
    """Показать состояние базы знаний."""
    service = _service()
    data = service.stats()
    table = Table(title="Состояние базы знаний", header_style="bold cyan")
    table.add_column("Параметр")
    table.add_column("Значение")
    for key, value in data.items():
        if key == "settings":
            continue
        table.add_row(key, str(value))
    console.print(table)
    docs = service.documents()
    if docs:
        docs_table = Table(title="Документы", header_style="bold cyan")
        docs_table.add_column("Файл")
        docs_table.add_column("Дисциплина")
        docs_table.add_column("Чанков", justify="right")
        docs_table.add_column("Страниц", justify="right")
        for doc in docs:
            docs_table.add_row(
                str(doc.get("source", "")),
                str(doc.get("discipline", "")),
                str(doc.get("chunks", "")),
                str(doc.get("pages", "")),
            )
        console.print(docs_table)


@app.command()
def reset() -> None:
    """Удалить индекс и метаданные (исходные документы не трогаются)."""
    service = _service()
    service.reset()
    console.print("[green]Индекс очищен.[/green]")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Адрес"),
    port: int = typer.Option(8000, help="Порт"),
    reload: bool = typer.Option(False, help="Автоперезагрузка для разработки"),
) -> None:
    """Запустить веб-интерфейс и API."""
    import uvicorn

    console.print(f"Откройте [bold]http://{host}:{port}[/bold]")
    uvicorn.run("mentor.api:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    app()
