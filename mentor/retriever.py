"""Гибридный поиск: плотные эмбеддинги + BM25.

Плотный поиск хорошо ловит смысл («сколько длится дисциплина» → «трудоёмкость»),
BM25 — точные номера, даты, фамилии и аббревиатуры. Результаты объединяются
через Reciprocal Rank Fusion (RRF).
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .embeddings import Embedder
from .vectorstore import SearchHit, VectorStore

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.I)

STOPWORDS = {
    "и", "в", "во", "не", "что", "он", "на", "я", "с", "со", "как", "а", "то",
    "все", "она", "так", "его", "но", "да", "ты", "к", "у", "же", "вы", "за",
    "бы", "по", "только", "ее", "мне", "было", "вот", "от", "меня", "еще",
    "нет", "о", "из", "ему", "теперь", "когда", "даже", "ну", "вдруг", "ли",
    "если", "уже", "или", "ни", "быть", "был", "него", "до", "вас", "нибудь",
    "опять", "уж", "вам", "ведь", "там", "потом", "себя", "ничего", "ей",
    "может", "они", "тут", "где", "есть", "надо", "ней", "для", "мы", "тебя",
    "их", "чем", "была", "сам", "чтоб", "без", "будто", "чего", "раз", "тоже",
    "себе", "под", "будет", "ж", "тогда", "кто", "этот", "того", "потому",
    "этого", "какой", "совсем", "ним", "здесь", "этом", "один", "почти",
    "мой", "тем", "чтобы", "нее", "сейчас", "были", "куда", "зачем", "всех",
    "никогда", "можно", "при", "наконец", "два", "об", "другой", "хоть",
    "после", "над", "больше", "тот", "через", "эти", "нас", "про", "всего",
    "них", "какая", "много", "разве", "три", "эту", "моя", "впрочем", "хорошо",
    "свою", "этой", "перед", "иногда", "лучше", "чуть", "том", "нельзя",
    "такой", "им", "более", "всегда", "конечно", "всю", "между", "скажите",
    "пожалуйста", "расскажи", "расскажите", "объясни", "объясните", "нужно",
    "ли", "является", "который", "которая", "которые", "которых", "это",
}

_SUFFIXES = sorted(
    {
        "иями", "ями", "ами", "ов", "ев", "ий", "ый", "ая", "ое", "ые", "ых",
        "ому", "ему", "ой", "ей", "ии", "ия", "ию", "ть", "ся", "ам", "ям",
        "ах", "ях", "ом", "ем", "ую", "юю", "ешь", "ет", "ут", "ют", "ил",
        "ила", "или", "а", "я", "ы", "и", "о", "е", "у", "ю",
    },
    key=len,
    reverse=True,
)


def stem(word: str) -> str:
    if len(word) <= 5:
        return word
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def tokenize(text: str, use_stem: bool = True) -> list[str]:
    words = _WORD_RE.findall((text or "").lower().replace("ё", "е"))
    result = []
    for word in words:
        if word in STOPWORDS:
            continue
        if len(word) < 2 and not word.isdigit():
            continue
        result.append(stem(word) if use_stem else word)
    return result


# Служебные слова вопроса: их отсутствие в документах не означает, что ответа нет.
QUESTION_STOP = set(
    tokenize(
        "сколько кто когда какой какая какие каких где зачем почему что чем будет "
        "можно нужно обязательно автор проходит проходят изучается изучаются получить "
        "сдавать разрешено расскажи объясни произойдет случится двух трех одного всего "
        "какова назови назовите перечисли перечислите опиши опишите сформулируй "
        "сформулируйте пожалуйста подскажи подскажите"
    )
)


# Вопросы вне учебного контекста. Для них недостаточно «похожего» фрагмента:
# в найденном тексте должен быть сам предмет вопроса. Это защищает наставника
# от ответов про стоимость обучения, декана, погоду и т. п.
_SCOPE_GUARDS: list[tuple[re.Pattern[str], set[str]]] = [
    (
        re.compile(r"\bсколько\s+стоит\b|\bстоимост|\bцен[аыу]|\bоплат|\bплатн"),
        {"стоимост", "цен", "плат", "руб", "бюджет", "оплат"},
    ),
    (
        re.compile(r"\bдекан\b|\bректор\b|\bзаведующ"),
        {"декан", "ректор", "заведующ"},
    ),
    (
        re.compile(r"\bпогод|\bтемператур|\bдожд|\bснег"),
        {"погод", "температур", "дожд", "снег"},
    ),
    (
        re.compile(r"\bобщежит|\bстипенд|\bстолов"),
        {"общежит", "стипенд", "столов"},
    ),
]


def _scope_violation(query: str, hits: list[SearchHit]) -> str:
    low = (query or "").lower().replace("ё", "е")
    context_tokens: set[str] = set()
    for hit in hits[:3]:
        context_tokens.update(tokenize(hit.text))
    for pattern, required in _SCOPE_GUARDS:
        if pattern.search(low) and not (context_tokens & required):
            return pattern.pattern
    return ""


class BM25Index:
    def __init__(self, hits: list[SearchHit], k1: float = 1.5, b: float = 0.75):
        self.hits = hits
        self.k1 = k1
        self.b = b
        # Индексируем не только текст, но и дисциплину/раздел: запрос
        # «темы на 10 неделе курса алгоритмов» должен находить нужный чанк,
        # даже если слово «алгоритмы» есть только в метаданных.
        self.doc_tokens = [tokenize(self._index_text(hit)) for hit in hits]
        self.doc_len = np.asarray([len(tokens) for tokens in self.doc_tokens], dtype=np.float32)
        self.avgdl = float(self.doc_len.mean()) if len(self.doc_len) else 0.0
        self.df: Counter[str] = Counter()
        self.tf: list[Counter[str]] = []
        for tokens in self.doc_tokens:
            counts = Counter(tokens)
            self.tf.append(counts)
            self.df.update(counts.keys())
        self.n = len(hits)
        self.idf = {
            term: math.log(1 + (self.n - freq + 0.5) / (freq + 0.5))
            for term, freq in self.df.items()
        }

    def search(self, query: str, k: int = 10, filters: dict | None = None) -> list[tuple[int, float]]:
        query_tokens = tokenize(query)
        if not query_tokens or not self.n:
            return []
        scores = np.zeros(self.n, dtype=np.float32)
        for term in set(query_tokens):
            if term not in self.idf:
                continue
            idf = self.idf[term]
            for idx, counts in enumerate(self.tf):
                freq = counts.get(term, 0)
                if not freq:
                    continue
                dl = self.doc_len[idx] or 1.0
                denom = freq + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1.0))
                scores[idx] += idf * (freq * (self.k1 + 1)) / denom
        if filters:
            for idx, hit in enumerate(self.hits):
                meta = hit.metadata
                if not all(str(meta.get(key, "")) == str(value) for key, value in filters.items()):
                    scores[idx] = 0.0
        order = np.argsort(-scores)[:k]
        return [(int(idx), float(scores[idx])) for idx in order if scores[idx] > 0]

    def has_term(self, token: str) -> bool:
        """Есть ли термин в корпусе (с учётом грубого стемминга)."""
        if token in self.df:
            return True
        prefix = token[:5]
        if len(prefix) < 4:
            return False
        return any(term.startswith(prefix) for term in self.df)

    @staticmethod
    def _index_text(hit: SearchHit) -> str:
        meta = hit.metadata
        return " ".join(
            part
            for part in (
                hit.text,
                str(meta.get("discipline", "")),
                str(meta.get("section", "")),
                str(meta.get("title", "")),
            )
            if part
        )


@dataclass
class RetrievalResult:
    query: str
    hits: list[SearchHit] = field(default_factory=list)
    confident: bool = False
    top_dense: float = 0.0
    top_bm25: float = 0.0
    coverage: float = 0.0
    diagnostics: dict = field(default_factory=dict)


class HybridRetriever:
    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        top_k: int = 6,
        min_score: float = 0.22,
        bm25_weight: float = 0.35,
    ):
        self.store = store
        self.embedder = embedder
        self.top_k = top_k
        self.min_score = min_score
        self.bm25_weight = bm25_weight
        self._bm25: BM25Index | None = None
        self._bm25_count = -1

    def refresh(self) -> None:
        self._bm25 = None
        self._bm25_count = -1

    def _get_bm25(self) -> BM25Index:
        count = self.store.count()
        if self._bm25 is None or self._bm25_count != count:
            self._bm25 = BM25Index(self.store.all_chunks())
            self._bm25_count = count
        return self._bm25

    def search(
        self,
        query: str,
        k: int | None = None,
        filters: dict | None = None,
    ) -> RetrievalResult:
        k = k or self.top_k
        if self.store.count() == 0:
            return RetrievalResult(query=query)

        vector = self.embedder.embed_query(query)
        dense_hits = self.store.search(vector, k=max(k * 3, 12), filters=filters)
        bm25 = self._get_bm25()
        bm25_hits = bm25.search(query, k=max(k * 3, 12), filters=filters)

        dense_rank = {hit.id: rank for rank, hit in enumerate(dense_hits)}
        bm25_rank = {bm25.hits[idx].id: rank for rank, (idx, _) in enumerate(bm25_hits)}
        by_id = {hit.id: hit for hit in dense_hits}
        for idx, _ in bm25_hits:
            hit = bm25.hits[idx]
            by_id.setdefault(hit.id, hit)

        rrf: dict[str, float] = {}
        for doc_id in by_id:
            score = 0.0
            if doc_id in dense_rank:
                score += 1.0 / (60 + dense_rank[doc_id])
            if doc_id in bm25_rank:
                score += self.bm25_weight / (60 + bm25_rank[doc_id])
            rrf[doc_id] = score

        ordered = sorted(rrf.items(), key=lambda item: item[1], reverse=True)[:k]
        hits = []
        for doc_id, fused in ordered:
            hit = by_id[doc_id]
            hit.metadata = dict(hit.metadata)
            hit.metadata["_fused_score"] = round(fused, 6)
            hits.append(hit)

        top_dense = max((hit.score for hit in dense_hits), default=0.0)
        top_bm25 = bm25_hits[0][1] if bm25_hits else 0.0
        query_tokens = set(tokenize(query))
        top_tokens = set(tokenize(hits[0].text)) if hits else set()
        coverage = (
            len(query_tokens & top_tokens) / len(query_tokens) if query_tokens else 0.0
        )
        unknown_terms = [
            term
            for term in query_tokens
            if len(term) >= 3
            and not term.isdigit()
            and term not in QUESTION_STOP
            and not bm25.has_term(term)
        ]
        unknown_ratio = len(unknown_terms) / max(1, len(query_tokens))
        scope_violation = _scope_violation(query, hits)
        dense_floor = 0.62 if self.embedder.semantic else 0.35
        confident = bool(
            hits
            and (
                top_dense >= self.min_score
                or coverage >= 0.5
                or top_bm25 >= 2.0
            )
        )
        # Если запрос почти целиком состоит из сущностей, которых нет во всём
        # корпусе («декан», «погода», «стоимость обучения»), не отвечаем без
        # сильного семантического совпадения. Это главный предохранитель от
        # галлюцинаций в экстрактивном режиме. Одиночное незнакомое слово
        # (например, глагол-синоним «изучаются») отказ не вызывает.
        if unknown_ratio >= 0.45 and top_dense < dense_floor:
            confident = False
        if scope_violation:
            confident = False
        return RetrievalResult(
            query=query,
            hits=hits,
            confident=confident,
            top_dense=round(top_dense, 4),
            top_bm25=round(top_bm25, 4),
            coverage=round(coverage, 3),
            diagnostics={
                "dense_hits": len(dense_hits),
                "bm25_hits": len(bm25_hits),
                "k": k,
                "filters": filters or {},
                "unknown_terms": unknown_terms,
                "unknown_ratio": round(unknown_ratio, 3),
                "scope_violation": scope_violation,
                "dense_floor": dense_floor,
            },
        )
