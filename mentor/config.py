"""Конфигурация проекта «ИИ-наставник».

Все настройки читаются из переменных окружения (или файла .env в корне проекта).
Значения по умолчанию рассчитаны на полностью локальный запуск без API-ключей.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path | None = None) -> None:
    """Минимальный загрузчик .env без внешних зависимостей.

    Уже установленные переменные окружения имеют приоритет.
    """
    env_path = path or (BASE_DIR / ".env")
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    value = _env(name, str(default)).lower()
    return value in {"1", "true", "yes", "on", "да"}


def _path(name: str, default: Path, base: Path) -> Path:
    raw = _env(name)
    if not raw:
        return default
    p = Path(raw).expanduser()
    return p if p.is_absolute() else (base / p)


@dataclass(frozen=True)
class Settings:
    base_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    raw_dir: Path = BASE_DIR / "data" / "raw"
    index_dir: Path = BASE_DIR / "data" / "index"
    reports_dir: Path = BASE_DIR / "reports"
    web_dir: Path = BASE_DIR / "web"

    # Поиск и разбиение
    embedding_backend: str = "auto"  # auto | sentence-transformers | hash
    embedding_model: str = "cointegrated/rubert-tiny2"
    vector_backend: str = "chroma"  # chroma | faiss | numpy
    collection: str = "urfu_curriculum"
    chunk_size: int = 900
    chunk_overlap: int = 160
    top_k: int = 6
    min_score: float = 0.22
    max_context_chars: int = 9000
    bm25_weight: float = 0.35

    # Генерация
    llm_provider: str = "extractive"  # extractive | openai | gigachat | yandex
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_temperature: float = 0.1
    llm_timeout: int = 90
    verify_ssl: bool = True

    gigachat_credentials: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat"
    gigachat_base_url: str = "https://gigachat.devices.sberbank.ru/api/v1"
    gigachat_oauth_url: str = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"

    yandex_api_key: str = ""
    yandex_folder_id: str = ""
    yandex_model: str = "yandexgpt-lite"
    yandex_base_url: str = "https://llm.api.cloud.yandex.net/foundationModels/v1"

    extra: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "Settings":
        load_dotenv(env_file)
        base = BASE_DIR
        data_dir = _path("MENTOR_DATA_DIR", base / "data", base)
        raw_dir = _path("MENTOR_RAW_DIR", data_dir / "raw", base)
        index_dir = _path("MENTOR_INDEX_DIR", data_dir / "index", base)
        reports_dir = _path("MENTOR_REPORTS_DIR", base / "reports", base)
        web_dir = _path("MENTOR_WEB_DIR", base / "web", base)

        provider = _env("MENTOR_LLM_PROVIDER", "extractive").lower()
        return cls(
            base_dir=base,
            data_dir=data_dir,
            raw_dir=raw_dir,
            index_dir=index_dir,
            reports_dir=reports_dir,
            web_dir=web_dir,
            embedding_backend=_env("MENTOR_EMBEDDING_BACKEND", "auto").lower(),
            embedding_model=_env("MENTOR_EMBEDDING_MODEL", "cointegrated/rubert-tiny2"),
            vector_backend=_env("MENTOR_VECTOR_BACKEND", "chroma").lower(),
            collection=_env("MENTOR_COLLECTION", "urfu_curriculum"),
            chunk_size=_env_int("MENTOR_CHUNK_SIZE", 900),
            chunk_overlap=_env_int("MENTOR_CHUNK_OVERLAP", 160),
            top_k=_env_int("MENTOR_TOP_K", 6),
            min_score=_env_float("MENTOR_MIN_SCORE", 0.22),
            max_context_chars=_env_int("MENTOR_MAX_CONTEXT_CHARS", 9000),
            bm25_weight=_env_float("MENTOR_BM25_WEIGHT", 0.35),
            llm_provider=provider,
            llm_model=_env("MENTOR_LLM_MODEL", "gpt-4o-mini"),
            llm_base_url=_env("MENTOR_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            llm_api_key=_env("MENTOR_LLM_API_KEY") or _env("OPENAI_API_KEY"),
            llm_temperature=_env_float("MENTOR_LLM_TEMPERATURE", 0.1),
            llm_timeout=_env_int("MENTOR_LLM_TIMEOUT", 90),
            verify_ssl=_env_bool("MENTOR_VERIFY_SSL", True),
            gigachat_credentials=_env("GIGACHAT_CREDENTIALS"),
            gigachat_scope=_env("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
            gigachat_model=_env("GIGACHAT_MODEL", "GigaChat"),
            gigachat_base_url=_env(
                "GIGACHAT_BASE_URL", "https://gigachat.devices.sberbank.ru/api/v1"
            ).rstrip("/"),
            gigachat_oauth_url=_env(
                "GIGACHAT_OAUTH_URL", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
            ),
            yandex_api_key=_env("YANDEX_API_KEY"),
            yandex_folder_id=_env("YANDEX_FOLDER_ID"),
            yandex_model=_env("YANDEX_MODEL", "yandexgpt-lite"),
            yandex_base_url=_env(
                "YANDEX_BASE_URL", "https://llm.api.cloud.yandex.net/foundationModels/v1"
            ).rstrip("/"),
        )

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.raw_dir, self.index_dir, self.reports_dir):
            path.mkdir(parents=True, exist_ok=True)

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider != "extractive"

    def public_dict(self) -> dict:
        """Безопасное представление настроек для UI (без секретов)."""
        return {
            "embedding_backend": self.embedding_backend,
            "embedding_model": self.embedding_model,
            "vector_backend": self.vector_backend,
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "top_k": self.top_k,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
        }


def get_settings(env_file: Path | None = None) -> Settings:
    return Settings.from_env(env_file)
