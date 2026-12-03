"""Подключение к LLM.

Поддерживаются:
* extractive — без внешней модели, ответ собирается из найденных фрагментов
  (режим по умолчанию, полностью офлайн и без галлюцинаций);
* openai — любой OpenAI-совместимый endpoint (OpenAI, OpenRouter, Ollama,
  vLLM, LM Studio и т. п.);
* gigachat — GigaChat API (Сбер);
* yandex — YandexGPT API.

HTTP-клиент написан на стандартной библиотеке, чтобы не тащить лишние зависимости.
"""

from __future__ import annotations

import json
import logging
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from urllib.parse import urlparse

from .config import Settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    usage: dict | None = None


def _ssl_context(verify: bool) -> ssl.SSLContext:
    if verify:
        return ssl.create_default_context()
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _post_json(
    url: str,
    payload: dict,
    headers: dict,
    timeout: int = 90,
    verify: bool = True,
    retries: int = 2,
) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "urfu-ai-mentor/1.0",
        **headers,
    }
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, data=data, headers=request_headers, method="POST")
        try:
            with urllib.request.urlopen(
                request, timeout=timeout, context=_ssl_context(verify)
            ) as response:
                body = response.read().decode("utf-8", errors="replace")
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:1000]
            except Exception:
                pass
            if exc.code in {429, 500, 502, 503, 504} and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                last_error = exc
                continue
            raise LLMError(f"HTTP {exc.code} от LLM: {body or exc.reason}") from exc
        except urllib.error.URLError as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise LLMError(f"Не удалось подключиться к LLM: {exc.reason}") from exc
        except TimeoutError as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise LLMError("LLM не ответила за отведённое время") from exc
    raise LLMError(f"Ошибка запроса к LLM: {last_error}")


class BaseLLM(ABC):
    provider = "base"
    model = ""

    @abstractmethod
    def chat(self, messages: list[dict], temperature: float = 0.1, max_tokens: int = 1600) -> LLMResponse:
        ...


class OpenAICompatibleLLM(BaseLLM):
    provider = "openai"

    def __init__(self, settings: Settings):
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model
        self.timeout = settings.llm_timeout
        self.verify = settings.verify_ssl
        host = (urlparse(self.base_url).hostname or "").lower()
        self._local = host in {"localhost", "127.0.0.1", "0.0.0.0", "host.docker.internal"}
        if not self.api_key and not self._local:
            raise LLMError(
                "Не задан API-ключ. Укажите MENTOR_LLM_API_KEY (или OPENAI_API_KEY) "
                "в .env, либо выберите MENTOR_LLM_PROVIDER=extractive."
            )

    def chat(self, messages: list[dict], temperature: float = 0.1, max_tokens: int = 1600) -> LLMResponse:
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        data = _post_json(
            f"{self.base_url}/chat/completions",
            payload,
            headers,
            timeout=self.timeout,
            verify=self.verify,
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Неожиданный ответ LLM: {str(data)[:500]}") from exc
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part) for part in content
            )
        return LLMResponse(
            text=str(content).strip(),
            provider=self.provider,
            model=self.model,
            usage=data.get("usage"),
        )


class GigaChatLLM(BaseLLM):
    provider = "gigachat"

    def __init__(self, settings: Settings):
        self.credentials = settings.gigachat_credentials
        if not self.credentials:
            raise LLMError(
                "Не задан GIGACHAT_CREDENTIALS. Получите ключ в личном кабинете "
                "GigaChat API или выберите другой провайдер."
            )
        self.scope = settings.gigachat_scope
        self.model = settings.gigachat_model
        self.base_url = settings.gigachat_base_url.rstrip("/")
        self.oauth_url = settings.gigachat_oauth_url
        self.timeout = settings.llm_timeout
        self.verify = settings.verify_ssl
        self._token: str | None = None
        self._expires_at = 0.0

    def _get_token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        body = urllib.parse.urlencode({"scope": self.scope}).encode("utf-8")
        request = urllib.request.Request(
            self.oauth_url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "RqUID": str(uuid.uuid4()),
                "Authorization": f"Basic {self.credentials}",
                "User-Agent": "urfu-ai-mentor/1.0",
            },
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout, context=_ssl_context(self.verify)
            ) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise LLMError(f"GigaChat OAuth: HTTP {exc.code}: {detail}") from exc
        except Exception as exc:
            raise LLMError(f"GigaChat OAuth: {exc}") from exc
        self._token = data.get("access_token")
        if not self._token:
            raise LLMError("GigaChat не вернул access_token")
        expires_at = data.get("expires_at")
        self._expires_at = float(expires_at) / 1000 if expires_at else time.time() + 1500
        return self._token

    def chat(self, messages: list[dict], temperature: float = 0.1, max_tokens: int = 1600) -> LLMResponse:
        token = self._get_token()
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        data = _post_json(
            f"{self.base_url}/chat/completions",
            payload,
            {"Authorization": f"Bearer {token}"},
            timeout=self.timeout,
            verify=self.verify,
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Неожиданный ответ GigaChat: {str(data)[:500]}") from exc
        return LLMResponse(
            text=str(content).strip(),
            provider=self.provider,
            model=self.model,
            usage=data.get("usage"),
        )


class YandexLLM(BaseLLM):
    provider = "yandex"

    def __init__(self, settings: Settings):
        if not settings.yandex_api_key or not settings.yandex_folder_id:
            raise LLMError(
                "Для YandexGPT нужны YANDEX_API_KEY и YANDEX_FOLDER_ID в .env."
            )
        self.api_key = settings.yandex_api_key
        self.folder_id = settings.yandex_folder_id
        self.model = settings.yandex_model
        self.base_url = settings.yandex_base_url.rstrip("/")
        self.timeout = settings.llm_timeout
        self.verify = settings.verify_ssl

    def chat(self, messages: list[dict], temperature: float = 0.1, max_tokens: int = 1600) -> LLMResponse:
        yandex_messages = [
            {"role": message["role"], "text": message["content"]} for message in messages
        ]
        payload = {
            "modelUri": f"gpt://{self.folder_id}/{self.model}",
            "completionOptions": {
                "stream": False,
                "temperature": temperature,
                "maxTokens": str(max_tokens),
            },
            "messages": yandex_messages,
        }
        data = _post_json(
            f"{self.base_url}/completion",
            payload,
            {"Authorization": f"Api-Key {self.api_key}"},
            timeout=self.timeout,
            verify=self.verify,
        )
        try:
            content = data["result"]["alternatives"][0]["message"]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Неожиданный ответ YandexGPT: {str(data)[:500]}") from exc
        return LLMResponse(
            text=str(content).strip(),
            provider=self.provider,
            model=self.model,
            usage=data.get("result", {}).get("usage"),
        )


def build_llm(settings: Settings) -> BaseLLM | None:
    provider = (settings.llm_provider or "extractive").lower()
    if provider in {"extractive", "offline", "none", ""}:
        return None
    if provider in {"openai", "openrouter", "ollama", "vllm", "lmstudio", "custom"}:
        return OpenAICompatibleLLM(settings)
    if provider in {"gigachat", "giga"}:
        return GigaChatLLM(settings)
    if provider in {"yandex", "yandexgpt", "yandex-gpt"}:
        return YandexLLM(settings)
    raise LLMError(
        f"Неизвестный LLM-провайдер: {settings.llm_provider}. "
        "Доступно: extractive, openai, gigachat, yandex."
    )
