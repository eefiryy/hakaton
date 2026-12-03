"""Парсеры учебных документов: PDF, DOCX, TXT/MD.

Задача парсера — не просто вытащить текст, а сохранить структуру:
дисциплину, раздел (цели, компетенции, тематический план, литература...),
номер страницы и служебные метаданные. Именно эти метаданные потом
используются в RAG-ответах и в ссылках на источники.
"""

from __future__ import annotations

import hashlib
import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

SECTION_RULES: list[tuple[str, str]] = [
    (r"цел[ьи]\s*(и\s*задачи)?", "Цели и задачи"),
    (r"задачи\s*(дисциплины|курса)?", "Задачи"),
    (r"компетенц", "Компетенции"),
    (r"результаты\s*обучения", "Результаты обучения"),
    (r"содержание|тематическ\w*\s*план|учебно-тематическ\w*\s*план|разделы\s*дисциплины|темы\s*дисциплины", "Содержание и тематический план"),
    (r"лабораторн", "Лабораторные работы"),
    (r"практическ\w*\s*(занятия|работы)", "Практические занятия"),
    (r"оценочн|фонд\s*оценочных|формы\s*контроля|аттестац|критерии\s*оценивания", "Оценка и контроль"),
    (r"литератур|учебно-методическ\w*\s*(обеспечение|материалы)|список\s*источников", "Литература"),
    (r"объем|трудо[её]мкость|общие\s*сведения", "Общие сведения"),
    (r"политика|академическ\w*\s*честност", "Политика курса"),
    (r"консультац", "Консультации"),
    (r"материально-техническ|ресурсы", "Ресурсы"),
    (r"методическ\w*\s*указания", "Методические указания"),
    (r"проектн\w*\s*работ", "Проектная работа"),
]

_HEADING_STOP = re.compile(r"[.;!?=]$")
_BULLET = re.compile(r"^[•\-–—*]\s*")
_MINISTRY = re.compile(r"министерств|федеральн\w*\s*агентств|уральский\s+федеральный", re.I)
_DISCIPLINE_RE = re.compile(
    r"(?:наименование\s+дисциплины|дисциплина)\s*[:\-–]\s*(.+)", re.I
)
_CODE_RE = re.compile(r"\b[БB]\d(?:\.[А-ЯЁA-Z0-9]+){1,3}\b")
_DIRECTION_RE = re.compile(r"\b\d{2}\.\d{2}\.\d{2}\b")
_YEAR_RE = re.compile(r"\b(20\d{2})\s*[/\-–]\s*(20\d{2})\b")


@dataclass
class Block:
    """Абзац или строка таблицы с привязкой к странице и разделу."""

    text: str
    page: int | None = None
    section: str = "Общее"
    is_heading: bool = False


@dataclass
class ParsedDocument:
    doc_id: str
    path: Path
    title: str
    doc_type: str
    blocks: list[Block] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(block.text for block in self.blocks)

    @property
    def source(self) -> str:
        return self.path.name

    @property
    def pages(self) -> int:
        pages = [b.page for b in self.blocks if b.page is not None]
        return max(pages) if pages else 1

    def summary(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "source": self.source,
            "title": self.title,
            "doc_type": self.doc_type,
            "pages": self.pages,
            "blocks": len(self.blocks),
            "chars": len(self.text),
            "warnings": self.warnings,
            **{k: v for k, v in self.meta.items() if v},
        }


def clean_text(text: str) -> str:
    """Нормализация текста без потери структуры абзацев."""
    if not text:
        return ""
    text = (
        text.replace("\u00ad", "")
        .replace("\u00a0", " ")
        .replace("\u200b", "")
        .replace("\ufeff", "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    # Переносы слов через дефис в конце строки.
    text = re.sub(r"(?<=[а-яА-ЯёЁa-zA-Z])-\s*\n\s*(?=[а-яА-ЯёЁa-zA-Z])", "", text)
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        lines.append(line)
    # Убираем длинные серии пустых строк.
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _norm_for_match(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip(" :.\t")


def detect_section(line: str) -> str | None:
    """Вернуть канонический раздел, если строка похожа на заголовок."""
    raw = line.strip()
    if not raw or len(raw) > 140:
        return None
    cleaned = re.sub(r"^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?", "", raw)
    cleaned = _norm_for_match(cleaned)
    if not cleaned:
        return None
    low = cleaned.lower().replace("ё", "е")

    for pattern, canonical in SECTION_RULES:
        if re.fullmatch(pattern, low) or re.match(pattern + r"\b", low):
            # Не считаем заголовком длинную строку с продолжением текста.
            if len(cleaned.split()) <= 12 and not _HEADING_STOP.search(cleaned):
                return canonical

    if _looks_like_heading(raw):
        return cleaned[:80]
    return None


def _looks_like_heading(line: str) -> bool:
    raw = line.strip()
    if not raw or len(raw) > 90 or _BULLET.match(raw) or _HEADING_STOP.search(raw):
        return False
    letters = [c for c in raw if c.isalpha()]
    if len(letters) < 3:
        return False
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    words = raw.split()
    return upper_ratio >= 0.72 and 1 <= len(words) <= 10


def _file_doc_id(path: Path) -> str:
    key = str(path.resolve()).lower().encode("utf-8", "ignore")
    return hashlib.sha1(key).hexdigest()[:16]


def _guess_title(lines: list[str], fallback: str) -> str:
    meaningful = [ln.strip() for ln in lines[:60] if ln.strip()]
    for line in meaningful:
        match = _DISCIPLINE_RE.search(line)
        if match:
            candidate = match.group(1).strip(" «»\"'")
            if 3 <= len(candidate) <= 160:
                return candidate
    for idx, line in enumerate(meaningful):
        if re.search(r"рабочая\s+программа", line, re.I):
            tail = re.sub(r".*рабочая\s+программа\s*(дисциплины)?\s*[:\-–]?\s*", "", line, flags=re.I)
            if 5 <= len(tail) <= 160:
                return tail.strip(" «»\"'")
            if idx + 1 < len(meaningful) and len(meaningful[idx + 1]) <= 160:
                return meaningful[idx + 1].strip(" «»\"'")
    for line in meaningful:
        if (
            8 <= len(line) <= 160
            and not _MINISTRY.search(line)
            and not line.lower().startswith(("удк", "ббк", "isbn", "утвержд"))
        ):
            return line.strip(" «»\"'")
    return fallback


def extract_meta(lines: list[str], title: str) -> dict:
    joined = "\n".join(lines[:250])
    code = _CODE_RE.search(joined)
    direction = _DIRECTION_RE.search(joined)
    years = _YEAR_RE.search(joined)
    meta = {
        "discipline": title,
        "code": code.group(0) if code else "",
        "direction": direction.group(0) if direction else "",
        "academic_year": f"{years.group(1)}/{years.group(2)}" if years else "",
    }
    return meta


def _dedupe_repeated_lines(pages: list[list[str]]) -> list[list[str]]:
    """Убрать колонтитулы, повторяющиеся на большинстве страниц PDF."""
    if len(pages) < 3:
        return pages
    counts: dict[str, int] = {}
    for lines in pages:
        for line in {_norm_for_match(ln).lower() for ln in lines if 3 <= len(ln.strip()) <= 120}:
            counts[line] = counts.get(line, 0) + 1
    threshold = max(3, int(len(pages) * 0.6))
    repeated = {line for line, count in counts.items() if count >= threshold}
    if not repeated:
        return pages
    cleaned_pages = []
    for lines in pages:
        cleaned_pages.append([ln for ln in lines if _norm_for_match(ln).lower() not in repeated])
    return cleaned_pages


def _blocks_from_pages(pages: list[list[str]]) -> list[Block]:
    blocks: list[Block] = []
    section = "Общее"
    buffer: list[str] = []
    buffer_page: int | None = None

    def flush() -> None:
        nonlocal buffer, buffer_page
        if not buffer:
            return
        text = clean_text(" ".join(buffer))
        if text:
            blocks.append(Block(text=text, page=buffer_page, section=section))
        buffer = []
        buffer_page = None

    for page_no, lines in enumerate(pages, start=1):
        for line in lines:
            stripped = line.strip()
            if not stripped:
                flush()
                continue
            new_section = detect_section(stripped)
            if new_section:
                flush()
                section = new_section
                blocks.append(
                    Block(text=stripped, page=page_no, section=section, is_heading=True)
                )
                continue
            if not buffer:
                buffer_page = page_no
            buffer.append(stripped)
            joined_len = sum(len(part) + 1 for part in buffer)
            if joined_len > 1100 or stripped.endswith((".", "!", "?")):
                # Строка закончилась — закрываем абзац, чтобы не склеивать
                # далеко отстоящие друг от друга пункты плана.
                if joined_len > 240:
                    flush()
    flush()
    return blocks


def parse_pdf(path: Path) -> ParsedDocument:
    from pypdf import PdfReader  # локальный импорт: нужен только для PDF

    warnings: list[str] = []
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:  # pragma: no cover - зависит от PDF
                raise ValueError("PDF защищён паролем")
        raw_pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        raise ValueError(f"Не удалось прочитать PDF: {exc}") from exc

    if sum(len(t.strip()) for t in raw_pages) < 100:
        warnings.append(
            "PDF не содержит текстового слоя — вероятно, это скан. "
            "OCR не включён: загрузите DOCX или PDF с текстом."
        )

    pages = [[ln for ln in clean_text(text).split("\n")] for text in raw_pages]
    pages = _dedupe_repeated_lines(pages)
    blocks = _blocks_from_pages(pages)
    first_lines = [ln for page in pages[:2] for ln in page if ln.strip()]
    title = _guess_title(first_lines, path.stem)
    meta = extract_meta(first_lines, title)
    return ParsedDocument(
        doc_id=_file_doc_id(path),
        path=path,
        title=title,
        doc_type="pdf",
        blocks=blocks,
        meta=meta,
        warnings=warnings,
    )


def _docx_via_python_docx(path: Path) -> list[Block]:
    import docx  # type: ignore
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(str(path))
    blocks: list[Block] = []
    section = "Общее"
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            text = clean_text(paragraph.text)
            if not text:
                continue
            style = (paragraph.style.name if paragraph.style is not None else "").lower()
            heading = detect_section(text)
            if heading or "heading" in style or "заголов" in style:
                section = heading or text[:80]
                blocks.append(Block(text=text, page=None, section=section, is_heading=True))
            else:
                blocks.append(Block(text=text, page=None, section=section))
        elif tag == "tbl":
            table = Table(child, document)
            for row in table.rows:
                cells = [clean_text(cell.text) for cell in row.cells]
                line = " | ".join(cell for cell in cells if cell)
                if line and len(line) > 2:
                    blocks.append(Block(text=line, page=None, section=section))
    return blocks


def _docx_via_xml(path: Path) -> list[Block]:
    """Резервный парсер DOCX без python-docx (zip + XML)."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    root = ET.fromstring(xml)
    body = root.find("w:body", ns)
    blocks: list[Block] = []
    section = "Общее"
    if body is None:
        return blocks
    for child in body:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = "".join(node.text or "" for node in child.findall(".//w:t", ns))
            text = clean_text(text)
            if not text:
                continue
            heading = detect_section(text)
            if heading:
                section = heading
                blocks.append(Block(text=text, section=section, is_heading=True))
            else:
                blocks.append(Block(text=text, section=section))
        elif tag == "tbl":
            for row in child.findall(".//w:tr", ns):
                cells = []
                for cell in row.findall("./w:tc", ns):
                    cells.append(
                        clean_text("".join(n.text or "" for n in cell.findall(".//w:t", ns)))
                    )
                line = " | ".join(c for c in cells if c)
                if line:
                    blocks.append(Block(text=line, section=section))
    return blocks


def parse_docx(path: Path) -> ParsedDocument:
    try:
        blocks = _docx_via_python_docx(path)
    except Exception as exc:  # fallback, если библиотека недоступна/сломана
        logger.warning("python-docx не сработал (%s), использую XML-парсер", exc)
        try:
            blocks = _docx_via_xml(path)
        except Exception as xml_exc:
            raise ValueError(f"Не удалось прочитать DOCX: {xml_exc}") from xml_exc
    if not blocks:
        raise ValueError("DOCX не содержит текста")
    first_lines = [b.text for b in blocks[:30] if b.text]
    title = _guess_title(first_lines, path.stem)
    meta = extract_meta(first_lines, title)
    return ParsedDocument(
        doc_id=_file_doc_id(path),
        path=path,
        title=title,
        doc_type="docx",
        blocks=blocks,
        meta=meta,
    )


def _read_text_file(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1251", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def parse_text(path: Path) -> ParsedDocument:
    text = clean_text(_read_text_file(path))
    if not text:
        raise ValueError("Файл пуст")
    blocks: list[Block] = []
    section = "Общее"
    for raw in re.split(r"\n\s*\n", text):
        chunk = raw.strip()
        if not chunk:
            continue
        lines = chunk.splitlines()
        if len(lines) == 1 and lines[0].lstrip().startswith("#"):
            heading = lines[0].lstrip("#").strip()
            section = heading[:80] or section
            blocks.append(Block(text=heading, section=section, is_heading=True))
            continue
        heading = detect_section(lines[0]) if len(lines) <= 3 else None
        if heading:
            section = heading
            blocks.append(Block(text=lines[0].strip(), section=section, is_heading=True))
            lines = lines[1:]
        body = clean_text("\n".join(lines))
        if body:
            blocks.append(Block(text=body, section=section))
    first_lines = [b.text for b in blocks[:30] if b.text]
    title = _guess_title(first_lines, path.stem.replace("_", " "))
    meta = extract_meta(first_lines, title)
    return ParsedDocument(
        doc_id=_file_doc_id(path),
        path=path,
        title=title,
        doc_type=path.suffix.lstrip(".").lower(),
        blocks=blocks,
        meta=meta,
    )


def parse_document(path: str | Path) -> ParsedDocument:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Формат {suffix or '<без расширения>'} не поддерживается. "
            f"Доступно: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
    if suffix == ".pdf":
        return parse_pdf(path)
    if suffix == ".docx":
        return parse_docx(path)
    return parse_text(path)


def iter_documents(directory: str | Path) -> list[Path]:
    directory = Path(directory)
    if not directory.exists():
        return []
    return sorted(
        p
        for p in directory.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
