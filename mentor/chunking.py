"""Разбиение документов на смысловые чанки с метаданными."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from .parsers import Block, ParsedDocument

_ABBREV = re.compile(
    r"\b(т\.\s*е|т\.\s*к|т\.\s*д|и\.\s*т\.\s*д|др|рис|см|стр|напр|им|проф|доц|ауд|№)\.", re.I
)
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[«\"(]?[А-ЯЁA-Z0-9])")


def split_sentences(text: str) -> list[str]:
    """Разбиение на предложения с защитой от частых сокращений."""
    if not text:
        return []
    protected = _ABBREV.sub(lambda m: m.group(0).replace(".", "<DOT>"), text)
    parts = _SENTENCE_BOUNDARY.split(protected)
    restored = [part.replace("<DOT>", ".").strip() for part in parts]
    return [part for part in restored if part]


def _hard_split(text: str, size: int) -> list[str]:
    """Аварийное разбиение очень длинного предложения по словам."""
    words = text.split()
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for word in words:
        if current and length + len(word) + 1 > size:
            chunks.append(" ".join(current))
            current, length = [], 0
        current.append(word)
        length += len(word) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


def chunk_text(text: str, size: int = 900, overlap: int = 160) -> list[str]:
    """Собрать чанки из предложений с перекрытием."""
    size = max(200, size)
    overlap = max(0, min(overlap, size // 2))
    sentences: list[str] = []
    for sentence in split_sentences(text):
        if len(sentence) > size:
            sentences.extend(_hard_split(sentence, size))
        else:
            sentences.append(sentence)

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    def flush() -> None:
        nonlocal current, current_len
        if current:
            chunk = " ".join(current).strip()
            if len(chunk) >= 30:
                chunks.append(chunk)
        if overlap and current:
            tail: list[str] = []
            tail_len = 0
            for sentence in reversed(current):
                if tail_len + len(sentence) > overlap and tail:
                    break
                tail.insert(0, sentence)
                tail_len += len(sentence) + 1
            current = tail
            current_len = tail_len
        else:
            current = []
            current_len = 0

    for sentence in sentences:
        if current_len + len(sentence) + 1 > size and current:
            flush()
        current.append(sentence)
        current_len += len(sentence) + 1
    if current:
        chunk = " ".join(current).strip()
        if len(chunk) >= 30 and (not chunks or chunk != chunks[-1]):
            chunks.append(chunk)
    return chunks


@dataclass
class Chunk:
    id: str
    text: str
    embed_text: str
    metadata: dict = field(default_factory=dict)

    def to_record(self) -> dict:
        return {"id": self.id, "text": self.text, "metadata": self.metadata}


def _sections(blocks: list[Block]) -> list[tuple[str, list[Block]]]:
    """Сгруппировать блоки по разделам, сохраняя порядок."""
    groups: list[tuple[str, list[Block]]] = []
    for block in blocks:
        if block.is_heading:
            continue
        if not groups or groups[-1][0] != block.section:
            groups.append((block.section, []))
        groups[-1][1].append(block)
    return groups


def build_chunks(
    doc: ParsedDocument,
    chunk_size: int = 900,
    chunk_overlap: int = 160,
) -> list[Chunk]:
    """Построить чанки документа. ID стабильны между запусками."""
    chunks: list[Chunk] = []
    index = 0
    discipline = doc.meta.get("discipline") or doc.title
    for section, blocks in _sections(doc.blocks):
        if not blocks:
            continue
        # Каждый блок режем на предложения и храним страницу первого предложения.
        sentences: list[tuple[str, int | None]] = []
        for block in blocks:
            for sentence in split_sentences(block.text):
                if len(sentence) > chunk_size:
                    for part in _hard_split(sentence, chunk_size):
                        sentences.append((part, block.page))
                else:
                    sentences.append((sentence, block.page))
        if not sentences:
            continue

        size = max(200, chunk_size)
        overlap = max(0, min(chunk_overlap, size // 2))
        current: list[tuple[str, int | None]] = []
        current_len = 0

        def emit() -> None:
            nonlocal current, current_len, index
            if not current:
                return
            text = " ".join(item[0] for item in current).strip()
            pages = [item[1] for item in current if item[1] is not None]
            if len(text) >= 40:
                page = min(pages) if pages else None
                page_end = max(pages) if pages else None
                digest = hashlib.sha1(
                    f"{doc.doc_id}|{section}|{index}|{text}".encode("utf-8")
                ).hexdigest()[:20]
                metadata = {
                    "doc_id": doc.doc_id,
                    "source": doc.source,
                    "title": doc.title,
                    "discipline": discipline,
                    "section": section,
                    "doc_type": doc.doc_type,
                    "page": page if page is not None else 0,
                    "page_end": page_end if page_end is not None else 0,
                    "chunk_index": index,
                    "code": doc.meta.get("code", ""),
                    "direction": doc.meta.get("direction", ""),
                }
                embed_text = f"Дисциплина «{discipline}». Раздел «{section}». {text}"
                chunks.append(
                    Chunk(id=digest, text=text, embed_text=embed_text, metadata=metadata)
                )
                index += 1
            # Перекрытие: хвост предыдущего чанка.
            tail: list[tuple[str, int | None]] = []
            tail_len = 0
            if overlap:
                for item in reversed(current):
                    if tail and tail_len + len(item[0]) > overlap:
                        break
                    tail.insert(0, item)
                    tail_len += len(item[0]) + 1
            current = tail
            current_len = tail_len

        for sentence, page in sentences:
            if current_len + len(sentence) + 1 > size and current:
                emit()
            current.append((sentence, page))
            current_len += len(sentence) + 1
        if current:
            text = " ".join(item[0] for item in current).strip()
            if text and (not chunks or text != chunks[-1].text):
                emit()
    return chunks
