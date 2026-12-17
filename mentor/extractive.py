"""Экстрактивный режим: ответ собирается из найденных фрагментов.

Это не «игрушечная заглушка», а важный режим проекта:
* работает полностью офлайн, без API-ключей и без галлюцинаций;
* служит эталоном для проверки LLM-ответов;
* позволяет демонстрировать RAG на защите проекта даже без интернета.
"""

from __future__ import annotations

import re
from collections import Counter

from .prompts import REFUSAL
from .retriever import tokenize
from .vectorstore import SearchHit

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[«\"(]?[А-ЯЁA-Z0-9])")
_INITIALS = re.compile(r"\b([А-ЯЁA-Z])\.(?=\s|,|;|$)")
# «Неделя 10–11. Кучи и приоритетные очереди» — это одна смысловая единица,
# точку после номера недели/темы нельзя считать концом предложения.
_LABEL_DOT = re.compile(
    r"\b((?:Неделя|Тема|Модуль|Раздел|Лекция|Практика|Лабораторная\s+работа)"
    r"\s+[0-9]{1,2}(?:\s*[–\-]\s*[0-9]{1,2})?)\.(?=\s+[А-ЯЁA-Z])",
    re.I,
)
_WEEK_RE = re.compile(
    r"Неделя\s+([0-9]{1,2}(?:\s*[–\-]\s*[0-9]{1,2})?)\s*[.:)]\s*(.+?)(?=\s+Неделя\s+[0-9]|\s*$)",
    re.I | re.S,
)
_TOPIC_RE = re.compile(r"(?:Тема|Модуль)\s*\d*[.:)]\s*(.+?)(?=\s+(?:Тема|Модуль)\s*\d|\s*$)", re.I | re.S)


def split_sentences(text: str) -> list[str]:
    # Инициалы («Кормен Т., Лейзерсон Ч.») не должны разрывать предложение.
    protected = _INITIALS.sub(lambda match: match.group(1) + "<DOT>", text or "")
    protected = _LABEL_DOT.sub(lambda match: match.group(1) + "<DOT>", protected)
    parts = _SENTENCE_SPLIT.split(protected)
    return [
        part.replace("<DOT>", ".").strip()
        for part in parts
        if part.strip()
    ]


def _token_match(left: str, right: str) -> bool:
    if left == right:
        return True
    return len(left) >= 4 and len(right) >= 4 and left[:5] == right[:5]


# Общие глаголы-предикаты: они есть почти в каждом предложении и не помогают
# выбрать именно тот факт, который спрашивает студент.
_SCORING_STOP = {
    "проход", "изуча", "изучают", "стоит", "разреш",
    "получ", "произойд", "предусмотр", "идет", "идут", "будет",
    "может", "нужн", "должн", "явля", "выполн", "провод", "состав", "включ",
    "происход", "случа", "требу", "дава", "даст", "счита", "отнош", "каса",
}


def _is_generic(token: str) -> bool:
    if token in _SCORING_STOP:
        return True
    if len(token) < 4:
        return False
    return any(
        token.startswith(stop) or stop.startswith(token)
        for stop in _SCORING_STOP
        if len(stop) >= 4
    )


_DAY_WORDS = (
    "понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскрес",
)
_FOCUS_WORDS = ("зачет", "экзамен", "контроль", "аттестац")


def _sentence_score(sentence: str, query_tokens: set[str], question: str = "") -> float:
    tokens = set(tokenize(sentence))
    if not tokens:
        return 0.0
    useful_query = {token for token in query_tokens if not _is_generic(token)}
    if not useful_query:
        useful_query = query_tokens
    overlap = sum(
        1 for query_token in useful_query if any(_token_match(query_token, token) for token in tokens)
    )
    score = overlap / max(1, len(useful_query))
    low_question = (question or "").lower().replace("ё", "е")
    query_numbers = {token for token in query_tokens if token.isdigit()}
    sentence_numbers = {token for token in tokens if token.isdigit()}
    matched_numbers = query_numbers & sentence_numbers
    score += 0.45 * len(matched_numbers)
    if "скольк" in query_tokens and sentence_numbers:
        score += 0.15
        # «Сколько лабораторных работ?» — предложение с числом и именно
        # этим существительным должно идти первым, а не общие сведения.
        counted = re.search(r"сколько\s+([а-яёa-z\-]+)", low_question)
        if counted:
            noun_tokens = set(tokenize(counted.group(1)))
            if noun_tokens and any(
                _token_match(noun, token) for noun in noun_tokens for token in tokens
            ):
                score += 0.6
    # Вопросы «когда/где» требуют не просто тематического совпадения,
    # а конкретного времени, дня недели или аудитории.
    low_sentence = sentence.lower().replace("ё", "е")
    if "когда" in low_question:
        if re.search(r"\d{1,2}:\d{2}", low_sentence):
            score += 0.4
        if any(day in low_sentence for day in _DAY_WORDS):
            score += 0.3
    if "где" in low_question and re.search(r"аудитор|кабинет|корпус", low_sentence):
        score += 0.3
    # Вопрос про форму контроля должен выводить вперёд предложение именно
    # о зачёте/экзамене, а не любое упоминание дисциплины.
    if any(word in low_question for word in _FOCUS_WORDS) and any(
        word in low_sentence for word in _FOCUS_WORDS
    ):
        score += 0.6
    if (
        "недел" in low_question
        and not query_numbers
        and re.search(r"\d{1,2}\s*(?:[–-]\s*\d{1,2})?\s*недел", low_sentence)
    ):
        score += 0.3
    return score


def _scored_sentences(
    hit: SearchHit,
    query: str,
    limit: int = 2,
) -> list[tuple[float, int, str]]:
    query_tokens = set(tokenize(query))
    sentences = split_sentences(hit.text)
    if not sentences:
        return [(0.0, 0, hit.text[:500])]
    ranked = sorted(
        (
            (_sentence_score(sentence, query_tokens, query), idx, sentence)
            for idx, sentence in enumerate(sentences)
        ),
        key=lambda item: (-item[0], item[1]),
    )
    return ranked[:limit]


def _best_sentences(
    hit: SearchHit,
    query: str,
    limit: int = 2,
    allow_fallback: bool = True,
) -> list[str]:
    ranked = _scored_sentences(hit, query, limit=max(limit, len(split_sentences(hit.text))))
    chosen = [item for item in ranked if item[0] > 0][:limit]
    if not chosen and allow_fallback:
        sentences = split_sentences(hit.text) or [hit.text[:500]]
        chosen = [(0.0, idx, sentences[idx]) for idx in range(min(limit, len(sentences)))]
    chosen.sort(key=lambda item: item[1])
    return [item[2] for item in chosen]


def extractive_answer(question: str, hits: list[SearchHit], confident: bool = True) -> str:
    if not hits or not confident:
        return REFUSAL

    # Собираем лучшие предложения не только из первых пяти чанков: нужный
    # факт может быть в шестом-восьмом источнике (например, правила пересдачи).
    candidates: list[tuple[float, int, int, str]] = []
    for number, hit in enumerate(hits[:8], start=1):
        for score, idx, sentence in _scored_sentences(hit, question, limit=3):
            if score <= 0:
                continue
            sentence = sentence.strip()
            if len(sentence) < 20:
                continue
            if len(sentence) > 420:
                sentence = sentence[:417].rsplit(" ", 1)[0] + "…"
            candidates.append((score, number, idx, sentence))

    if not candidates:
        # Совсем нет совпадений — показываем первый фрагмент лучшего источника,
        # чтобы ответ не был пустым, но не разбавляем его случайными чанками.
        first = hits[0].text.strip()
        if not first:
            return REFUSAL
        candidates = [(0.0, 1, 0, first[:400])]

    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    selected: list[tuple[float, int, int, str]] = []
    seen: set[str] = set()
    for score, number, idx, sentence in candidates:
        key = sentence.lower()[:120]
        if key in seen:
            continue
        selected.append((score, number, idx, sentence))
        seen.add(key)
        if len(selected) >= 5:
            break

    # Самый точный факт — первым; при равном счёте сохраняем порядок источников.
    selected.sort(key=lambda item: (-item[0], item[1], item[2]))
    bullets = [f"• {sentence} [{number}]" for _, number, _, sentence in selected]

    return (
        "По материалам загруженных документов:\n\n"
        + "\n".join(bullets)
        + "\n\nПодробности и точные формулировки — в источниках под ответом. "
        "Если нужен официальный ответ (перезачёт, справка, индивидуальный график), "
        "уточните его в деканате или у преподавателя."
    )


def _is_plan_section(section: str) -> bool:
    low = section.lower()
    return any(word in low for word in ("содержание", "тематическ", "учебный план", "план"))


def _topic_chunks(hits: list[SearchHit]) -> list[SearchHit]:
    """Оставить фрагменты тематического плана одной (самой релевантной) дисциплины."""
    for number, hit in enumerate(hits, start=1):
        hit.metadata["_n"] = number
    if not hits:
        return []
    discipline = str(hits[0].metadata.get("discipline", ""))
    same_discipline = [
        hit
        for hit in hits
        if not discipline or str(hit.metadata.get("discipline", "")) == discipline
    ]
    plan_hits = [hit for hit in same_discipline if _is_plan_section(str(hit.metadata.get("section", "")))]
    return plan_hits or same_discipline


def _week_key(week: str) -> tuple[int, int]:
    numbers = [int(n) for n in re.findall(r"\d+", week)]
    if not numbers:
        return (10**6, 10**6)
    return (numbers[0], numbers[-1])


def extract_topics(hits: list[SearchHit]) -> list[tuple[str, str, int]]:
    """Вытащить темы/недели из фрагментов тематического плана."""
    topics: list[tuple[str, str, int]] = []
    seen: set[tuple[str, str]] = set()
    for hit in _topic_chunks(hits):
        source_number = int(hit.metadata.get("_n", 0))
        text = hit.text.replace("\n", " ")
        for match in _WEEK_RE.finditer(text):
            week = re.sub(r"\s+", "", match.group(1))
            topic = re.sub(r"\s+", " ", match.group(2)).strip(" .;")
            key = (week, topic.lower())
            if 8 <= len(topic) <= 300 and key not in seen:
                topics.append((week, topic, source_number))
                seen.add(key)
    if topics:
        return sorted(topics, key=lambda item: _week_key(item[0]))

    for hit in _topic_chunks(hits):
        source_number = int(hit.metadata.get("_n", 0))
        for match in _TOPIC_RE.finditer(hit.text.replace("\n", " ")):
            topic = re.sub(r"\s+", " ", match.group(1)).strip(" .;")
            key = ("", topic.lower())
            if 8 <= len(topic) <= 300 and key not in seen:
                topics.append((str(len(topics) + 1), topic, source_number))
                seen.add(key)
    return topics


def extractive_plan(hits: list[SearchHit], days: int = 7) -> str:
    topics = extract_topics(_topic_chunks(hits))
    if not topics:
        return (
            "В загруженных документах не удалось найти тематический план. "
            "Добавьте рабочую программу с разделом «Содержание и тематический план» "
            "или уточните план у преподавателя."
        )

    # Равномерно распределяем темы по дням.
    days = max(1, min(days, 30))
    lines = [f"## План на {days} дн.", "", "| День | Тема | Что сделать | Источник |", "|---|---|---|---|"]
    for day in range(1, days + 1):
        week, topic, number = topics[min(len(topics) - 1, (day - 1) * len(topics) // days)]
        task = "прочитать конспект и составить 5 вопросов по теме"
        if day % 3 == 0:
            task = "решить 2–3 задачи и проверить себя по вопросам"
        elif day % 5 == 0:
            task = "повторить темы недели и разобрать ошибки"
        lines.append(f"| {day} | {topic} (Неделя {week}) | {task} | [{number}] |")

    lines += [
        "",
        "### Как проверить себя",
        "1. Объясните тему вслух за 2 минуты, не подглядывая в конспект.",
        "2. Решите одну задачу без подсказок и сверьте ход решения.",
        "3. Запишите 1–2 вопроса преподавателю, если что-то осталось непонятным.",
        "",
        "> План построен по темам из документов. Точные дедлайны и формы контроля "
        "уточняйте в рабочей программе и у преподавателя.",
    ]
    return "\n".join(lines)


_ORG_RE = re.compile(
    r"недел|балл|зачёт|зачет|экзамен|аттестац|семестр|\bкурс|трудоёмк|трудоемк|"
    r"зачётн|зачетн|\bчас(?:ов|а|ы)?\b|кредит|консультац|аудитор|лабораторн|"
    r"лекц|практическ|литератур|учебник|пособи|издательств|isbn|"
    r"направление подготовки|код дисциплины|рабочая программа|тематический план|"
    r"демонстрационн|преподавател|кафедр|урфу",
    re.I,
)

_BAD_SECTIONS = (
    "общие сведения",
    "цели и задачи",
    "компетенции",
    "содержание и тематический план",
    "тематический план",
    "учебный план",
    "лабораторные работы",
    "проектная работа",
    "оценка и контроль",
    "политика курса",
    "литература",
)

_DEFINITION_RES = (
    re.compile(r"^(?P<term>[^:;.!?]{3,120}?)\s+[—–-]\s+это\s+(?P<body>.+)$", re.I),
    re.compile(r"^(?P<term>[^:;.!?]{3,120}?)\s+называ(?:ется|ются)\s+(?P<body>.+)$", re.I),
    re.compile(r"^(?P<term>[^:;.!?]{3,120}?)\s+означает\s+(?P<body>.+)$", re.I),
)
_PURPOSE_RE = re.compile(
    r"^(?P<term>[^:;.!?]{3,120}?)\s+(?:используется|применяется|позволяет|"
    r"предназначен[аоы]?)\b(?P<body>.+)$",
    re.I,
)
_COMPOSE_RE = re.compile(
    r"^(?P<term>[^:;.!?]{3,120}?)\s+(?:включает|состоит из|делится на|содержит)\b(?P<body>.+)$",
    re.I,
)

_BAD_TERM_RE = re.compile(
    r"^(?:цель|задачи|дисциплина|курс|семестр|максимум|минимум|общая|итог|"
    r"форма|баллы|неделя|тема|раздел|модуль)\b",
    re.I,
)


def _topic_score(sentence: str, topic: str) -> float:
    if not topic:
        return 0.0
    topic_tokens = set(tokenize(topic))
    if not topic_tokens:
        return 0.0
    sentence_tokens = set(tokenize(sentence))
    matched = sum(
        1
        for token in topic_tokens
        if any(_token_match(token, other) for other in sentence_tokens)
    )
    return matched / len(topic_tokens)


def _clean_term(term: str) -> str:
    term = term.strip(" \t«»\"'")
    return re.sub(r"\s+", " ", term)


def _definition_question(term: str, variant: int) -> str:
    variants = (
        f"Что такое «{term}»?",
        f"Дайте определение понятию «{term}».",
        f"Объясните, что понимается под «{term}».",
    )
    return variants[variant % len(variants)]


def _quiz_candidate(sentence: str, variant: int) -> str | None:
    """Превратить учебное предложение в вопрос по содержанию темы.

    Организационные факты (недели, баллы, лабораторные, литература) сюда
    не попадают: проверка знаний должна проверять понятия, а не календарь.
    """
    text = sentence.strip()
    if _ORG_RE.search(text):
        return None

    for pattern in _DEFINITION_RES:
        match = pattern.match(text)
        if match:
            term = _clean_term(match.group("term"))
            if 3 <= len(term) <= 120 and not _BAD_TERM_RE.match(term):
                return _definition_question(term, variant)
            return None

    match = _PURPOSE_RE.match(text)
    if match:
        term = _clean_term(match.group("term"))
        if 3 <= len(term) <= 120 and not _BAD_TERM_RE.match(term):
            return f"Для чего используется «{term}»?"
        return None

    match = _COMPOSE_RE.match(text)
    if match:
        term = _clean_term(match.group("term"))
        if 3 <= len(term) <= 120 and not _BAD_TERM_RE.match(term):
            return f"Что включает в себя «{term}»?"
        return None

    return None


def _section_allowed(hit: SearchHit) -> bool:
    section = str(hit.metadata.get("section", "")).lower().replace("ё", "е")
    return not any(bad in section for bad in _BAD_SECTIONS)


def extractive_quiz(hits: list[SearchHit], topic: str = "", count: int = 5) -> str:
    if not hits:
        return REFUSAL
    candidates: list[tuple[float, int, int, str, str]] = []
    seen_terms: set[str] = set()
    seen_answers: set[str] = set()

    for number, hit in enumerate(hits, start=1):
        if not _section_allowed(hit):
            continue
        hit_score = _topic_score(hit.text, topic)
        for idx, sentence in enumerate(split_sentences(hit.text)):
            if len(sentence) < 25 or len(sentence) > 420:
                continue
            answer_key = sentence.lower()[:120]
            if answer_key in seen_answers:
                continue
            question = _quiz_candidate(sentence, len(candidates))
            if not question:
                continue
            term_key = question.lower()[:120]
            if term_key in seen_terms:
                continue
            sentence_score = _topic_score(sentence, topic)
            if topic:
                # Для проверки по теме берём только предложения, где тема реально
                # упоминается. Иначе квиз уходит в соседние понятия курса.
                if sentence_score <= 0:
                    continue
                score = sentence_score
            else:
                score = 0.0
            seen_terms.add(term_key)
            seen_answers.add(answer_key)
            candidates.append((score, number, idx, question, sentence))

    if not candidates:
        if topic:
            return (
                f"По теме «{topic}» в документах не нашлось учебных определений и понятий "
                "для проверки знаний. Загрузите более подробный конспект или учебное пособие."
            )
        return (
            "В документах не нашлось учебных понятий для проверки знаний. "
            "Добавьте конспекты, учебные пособия или разделы с определениями."
        )

    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    selected = candidates[:count]
    lines = [f"## Проверочная работа{f' по теме «{topic}»' if topic else ''}", "", "### Вопросы"]
    for idx, (_, _, _, question, _) in enumerate(selected, start=1):
        lines.append(f"{idx}. {question}")
    lines += ["", "### Ответы и пояснения"]
    for idx, (_, number, _, _, answer) in enumerate(selected, start=1):
        lines.append(f"{idx}. {answer} [{number}]")
    lines += [
        "",
        "> Проверочная работа собрана из определений и понятий документов. "
        "Сверьте ответы с источником.",
    ]
    return "\n".join(lines)


_MISSING_ANSWER_RE = re.compile(
    r"(?:ответ\s+не\s+найден|ответ\s+отсутствует|ответ\s+не\s+указан|"
    r"нет\s+ответа|не\s+найден\s+в\s+документ|не\s+указан\s+в\s+документ|"
    r"невозможно\s+определить|недостаточно\s+данных|нет\s+информации)",
    re.IGNORECASE,
)


def answer_is_missing(text: str) -> bool:
    """True, если модель не дала ответ, а написала заглушку."""
    value = (text or "").strip()
    if len(value) < 12:
        return True
    return bool(_MISSING_ANSWER_RE.search(value))


def answer_matches_question(question: str, answer: str) -> bool:
    """Грубая проверка: ответ вообще про то же, что и вопрос."""
    clean_question = re.sub(r"\[\d{1,2}\]", " ", question or "")
    question_tokens = {
        token for token in tokenize(clean_question)
        if len(token) >= 4 and not _is_generic(token)
    }
    if not question_tokens:
        return True
    answer_tokens = set(tokenize(answer or ""))
    if not answer_tokens:
        return False
    return any(
        _token_match(question_token, answer_token)
        for question_token in question_tokens
        for answer_token in answer_tokens
    )


def extractive_quiz_answer(
    question: str,
    hits: list[SearchHit],
    limit: int = 1,
) -> str:
    """Подбирает ответ на вопрос квиза из уже найденных фрагментов."""
    clean_question = re.sub(r"\[\d{1,2}\]", " ", question or "")
    cited = [int(n) for n in re.findall(r"\[(\d{1,2})\]", question or "")]
    ordered: list[tuple[int, SearchHit]] = []
    for number in cited:
        if 1 <= number <= len(hits) and all(number != existing for existing, _ in ordered):
            ordered.append((number, hits[number - 1]))
    for number, hit in enumerate(hits[:8], start=1):
        if all(number != existing for existing, _ in ordered):
            ordered.append((number, hit))

    candidates: list[tuple[float, int, int, str]] = []
    for number, hit in ordered[:8]:
        for score, idx, sentence in _scored_sentences(hit, clean_question, limit=3):
            if score <= 0:
                continue
            sentence = sentence.strip()
            if len(sentence) < 20:
                continue
            if len(sentence) > 420:
                sentence = sentence[:417].rsplit(" ", 1)[0] + "…"
            candidates.append((score, number, idx, sentence))

    if not candidates:
        return ""

    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    picked: list[tuple[float, int, int, str]] = []
    seen: set[str] = set()
    for item in candidates:
        key = item[3].lower()[:100]
        if key in seen:
            continue
        seen.add(key)
        picked.append(item)
        if len(picked) >= max(1, limit):
            break

    if not picked:
        return ""
    return " ".join(f"{sentence} [{number}]" for _, number, _, sentence in picked)


def extractive_explain(topic: str, hits: list[SearchHit], confident: bool = True) -> str:
    if not hits or not confident:
        return REFUSAL
    bullets = []
    for number, hit in enumerate(hits[:3], start=1):
        for sentence in _best_sentences(hit, topic, limit=2):
            bullets.append(f"• {sentence} [{number}]")
    if not bullets:
        return REFUSAL
    return "Коротко по документам:\n\n" + "\n".join(bullets[:5])


def most_common_terms(hits: list[SearchHit], limit: int = 8) -> list[str]:
    counter: Counter[str] = Counter()
    for hit in hits:
        counter.update(tokenize(hit.text))
    return [term for term, _ in counter.most_common(limit)]
