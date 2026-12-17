"""Разбор и единый формат проверочных работ.

GigaChat и экстрактивный режим пишут вопросы по-разному: с блоком
«Ответы и пояснения», с «**Ответ:**» рядом с вопросом или вообще без
нумерации. Модуль приводит всё к одному виду: список пар «вопрос — ответ».
"""

from __future__ import annotations

import re

_ANSWER_HEADING = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?\s*"
    r"(?:(?:блок\s*)?[\"«]?\s*)?"
    r"(?:ответы(?:\s+и\s+пояснения)?|ответы\s+на\s+вопросы|ключи|правильные\s+ответы)"
    r"\s*[\"»]?\s*[*:]*\s*$",
    re.IGNORECASE | re.MULTILINE,
)

_NUMBERED = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?\s*(?:вопрос\s*)?(\d{1,2})"
    r"\s*(?:[.)\]:]|\s)\s*(?:\*\*)?\s*(.*)$",
    re.IGNORECASE,
)

_INLINE_ANSWER = re.compile(
    r"(?:\*\*)?\s*(?:ответ|решение|пояснение)\s*:?\s*(?:\*\*)?\s*",
    re.IGNORECASE,
)

_LEADING_LABEL = re.compile(
    r"^\s*(?:\*\*)?\s*(?:вопрос|задание)\s*\d*\s*[.):]?\s*(?:\*\*)?\s*",
    re.IGNORECASE,
)

_LEADING_ANSWER_LABEL = re.compile(
    r"^\s*(?:\*\*)?\s*(?:ответ|решение|пояснение)\s*[.:]?\s*(?:\*\*)?\s*",
    re.IGNORECASE,
)

_QUESTION_HEADING = re.compile(
    r"^\s*#{1,4}\s*вопрос\s*(\d{1,2})\s*[.:]?\s*(.*)$",
    re.IGNORECASE,
)

_LABELS = re.compile(
    r"^\s*(?:"
    r"(?:фактологический|сложный|простой|практический|комплексный)\s+вопрос(?:\s+на\s+[^:]+)?"
    r"|(?:понимание|применение|знание)(?:\s+(?:материала|знаний|теории|практики))?"
    r"|вопрос\s+на\s+(?:знание|понимание|применение)"
    r")\s*[:\-—]?\s*",
    re.IGNORECASE,
)

_PAREN_LABEL = re.compile(
    r"^\s*\((?:знание|понимание|применение)[^)]*\)\s*[:\-—]?\s*",
    re.IGNORECASE,
)

_BAD_QUESTION = re.compile(
    r"^(?:по\s+теме|в\s+документах\s+не\s+нашлось|ответ\s+не\s+найден|"
    r"база\s+знаний\s+пуста|проверочная\s+работа)",
    re.IGNORECASE,
)

_TRAILING_ANSWERS_HEADING = re.compile(
    r"\s*#{1,4}\s*(?:блок\s*)?(?:\*\*)?\s*[\"«]?\s*ответы(?:\s+и\s+пояснения)?"
    r"\s*[\"»]?\s*[*:]*\s*$",
    re.IGNORECASE,
)

_TOP_HEADING = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?\s*(?:вопросы|проверочная\s+работа[^\n]*)\s*(?:\*\*)?\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def _clean_question(value: str) -> str:
    text = (value or "").strip()
    text = re.sub(r"\s*\n\s*", " ", text)
    text = _LEADING_LABEL.sub("", text)
    text = _PAREN_LABEL.sub("", text)
    text = _LABELS.sub("", text)
    text = re.sub(r"^(?:[-–—•]\s*)+", "", text)
    text = _TRAILING_ANSWERS_HEADING.sub("", text)
    text = re.sub(r"\s*(?:\*\*|__)\s*[-–—]*\s*$", "", text)
    text = re.sub(r"\s*[-–—]{2,}\s*$", "", text)
    text = text.strip().strip("*").strip()
    return text


def _clean_answer(value: str) -> str:
    text = (value or "").strip()
    text = _LEADING_ANSWER_LABEL.sub("", text)
    text = _TRAILING_ANSWERS_HEADING.sub("", text)
    text = re.sub(r"\s*[-–—]{2,}\s*$", "", text)
    text = text.strip().strip("*").strip()

    # В блоке ответов GigaChat иногда повторяет вопрос, а ответ пишет
    # следующей строкой с маркером списка. Убираем эхо вопроса.
    lines = [line for line in text.split("\n") if line.strip()]
    if len(lines) >= 2:
        first = lines[0].strip()
        if first.endswith("?") or first.endswith("?**") or first.endswith("?*"):
            lines = lines[1:]
            text = "\n".join(lines).strip()
            text = re.sub(r"^[-–—•]\s*", "", text)

    text = text.strip().strip("*").strip()
    return text


def _numbered_items(block: str) -> list[str]:
    """Собирает пункты, начиная новый на строке вида «1. …»."""
    items: list[str] = []
    current: list[str] | None = None

    for raw_line in block.split("\n"):
        line = raw_line.strip()
        heading = _QUESTION_HEADING.match(line)
        if heading:
            if current is not None:
                items.append("\n".join(current).strip())
            current = [heading.group(2).strip()]
            continue

        match = _NUMBERED.match(line)
        if match:
            if current is not None:
                items.append("\n".join(current).strip())
            current = [match.group(2).strip()]
            continue

        if current is not None:
            if line:
                current.append(line)
            elif current and current[-1] != "":
                current.append("")

    if current is not None:
        items.append("\n".join(current).strip())

    return [item for item in items if item]


def _paragraph_items(block: str) -> list[str]:
    chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", block) if chunk.strip()]
    cleaned = []
    for chunk in chunks:
        chunk = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", chunk)
        if chunk:
            cleaned.append(chunk)
    return cleaned


def _dedupe_key(value: str) -> str:
    return re.sub(r"[^a-zа-яё0-9]+", "", value.lower())[:120]


def parse_quiz_items(text: str) -> list[dict[str, str]]:
    """Возвращает список пар «вопрос — ответ» из текста проверочной."""
    source = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not source:
        return []

    heading = _ANSWER_HEADING.search(source)
    if heading:
        questions_part = source[: heading.start()]
        answers_part = source[heading.end():]
    else:
        questions_part = source
        answers_part = ""

    questions_part = _TOP_HEADING.sub("", questions_part, count=1)
    question_items = _numbered_items(questions_part) or _paragraph_items(questions_part)

    answer_items: list[str] = []
    if answers_part:
        answer_items = _numbered_items(answers_part) or _paragraph_items(answers_part)

    items: list[dict[str, str]] = []
    for index, raw_question in enumerate(question_items):
        inline = _INLINE_ANSWER.search(raw_question)
        answer = ""
        question_text = raw_question
        if inline:
            answer = _clean_answer(raw_question[inline.end():])
            question_text = raw_question[: inline.start()]
        if not answer:
            block_answer = answer_items[index] if index < len(answer_items) else ""
            answer = _clean_answer(block_answer)
        items.append({
            "question": _clean_question(question_text),
            "answer": answer,
        })

    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        question = item["question"]
        if not question or len(question) < 6 or _BAD_QUESTION.search(question):
            continue
        key = _dedupe_key(question)
        if key and key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def merge_quiz_items(
    base: list[dict[str, str]],
    extra: list[dict[str, str]],
    limit: int | None = None,
) -> list[dict[str, str]]:
    """Добавляет новые вопросы, не повторяя уже заданные."""
    merged = list(base)
    seen = {_dedupe_key(item["question"]) for item in merged}
    seen_answers = {
        _dedupe_key(item.get("answer", ""))
        for item in merged
        if item.get("answer")
    }

    def answer_seen(key: str) -> bool:
        if not key:
            return False
        if key in seen_answers:
            return True
        for other in seen_answers:
            if len(key) >= 40 and len(other) >= 40 and (key in other or other in key):
                return True
        return False

    for item in extra:
        key = _dedupe_key(item["question"])
        if not key or key in seen:
            continue
        answer_key = _dedupe_key(item.get("answer", ""))
        if answer_seen(answer_key):
            continue
        seen.add(key)
        if answer_key:
            seen_answers.add(answer_key)
        merged.append(item)
        if limit and len(merged) >= limit:
            break
    if limit:
        merged = merged[:limit]
    return merged


def format_quiz(
    items: list[dict[str, str]],
    topic: str = "",
    note: str = "",
) -> tuple[str, str, str]:
    """Собирает вопросы и ответы в стабильном формате.

    Возвращает (полный текст, текст вопросов, текст ответов).
    """
    title = f"## Проверочная работа{f' по теме «{topic}»' if topic else ''}"

    question_lines = [title, "", "### Вопросы", ""]
    if note:
        question_lines += [f"> {note}", ""]
    for index, item in enumerate(items, start=1):
        question_lines.append(f"{index}. {item['question']}")
        question_lines.append("")

    answer_lines = ["### Ответы и пояснения", ""]
    for index, item in enumerate(items, start=1):
        answer = item.get("answer") or "Ответ не найден в документах."
        answer_lines.append(f"{index}. {answer}")
        answer_lines.append("")

    questions_text = "\n".join(question_lines).rstrip()
    answers_text = "\n".join(answer_lines).rstrip()
    full_text = f"{questions_text}\n\n{answers_text}"
    return full_text, questions_text, answers_text


def split_quiz_text(text: str) -> tuple[str, str]:
    """Делит готовый текст на вопросы и ответы (для старых ответов API)."""
    items = parse_quiz_items(text)
    if not items:
        return (text or "").strip(), ""
    _, questions_text, answers_text = format_quiz(items)
    return questions_text, answers_text
