"""Клиент DeepSeek (OpenAI-совместимый /chat/completions) для recipe-rewrite.

Модель по умолчанию: deepseek-flash, режим размышления выключен, JSON-ответ.
Ключ DEEPSEEK_API_KEY берётся из окружения / .env и нигде не логируется.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import requests

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-flash"
DEFAULT_TIMEOUT_SEC = 90.0
MAX_OUTPUT_TOKENS = 8192

_JSON_SCHEMA_SUFFIX = (
    "\n\nOUTPUT FORMAT (STRICT JSON):\n"
    'Return strictly a single JSON object: {"results": [{"rewrite_row_id": <int>, '
    '"dish_name": <str>, "servings": <int>, "ingredients_list": <str>, '
    '"cooking_instructions": <str>}]}. No markdown, no extra text outside JSON.'
)


class DeepSeekAPIError(RuntimeError):
    """Ошибка HTTP/сети/ответа DeepSeek."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        retriable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.retriable = retriable


@dataclass(frozen=True)
class DeepSeekUsage:
    prompt_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    reasoning_tokens: int = 0


@dataclass
class DeepSeekResponse:
    text: str
    deepseek_usage: DeepSeekUsage
    http_status: int = 200
    parsed: Any = None


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def strip_code_fence(text: str) -> str:
    """Убирает обёртку ```json ... ``` если модель вернула её вокруг JSON."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if len(lines) >= 2:
            body = lines[1:]
            if body and body[-1].strip().startswith("```"):
                body = body[:-1]
            return "\n".join(body).strip()
    return raw


def usage_from_payload(payload: dict[str, Any] | None) -> DeepSeekUsage:
    """Разбирает блок usage из ответа /chat/completions DeepSeek."""
    raw = payload or {}
    prompt = _as_int(raw.get("prompt_tokens"))
    hit = _as_int(raw.get("prompt_cache_hit_tokens"))
    miss = _as_int(raw.get("prompt_cache_miss_tokens"))
    completion = _as_int(raw.get("completion_tokens"))
    total = _as_int(raw.get("total_tokens")) or (prompt + completion)
    details = raw.get("completion_tokens_details") or {}
    reasoning = _as_int(details.get("reasoning_tokens")) if isinstance(details, dict) else 0
    if miss <= 0:
        miss = max(0, prompt - hit)
    return DeepSeekUsage(
        prompt_tokens=prompt or (hit + miss),
        prompt_cache_hit_tokens=hit,
        prompt_cache_miss_tokens=miss,
        completion_tokens=completion,
        total_tokens=total,
        reasoning_tokens=reasoning,
    )


def parse_chat_completion(payload: dict[str, Any]) -> tuple[str, DeepSeekUsage]:
    """Извлекает текст ответа и usage из JSON /chat/completions."""
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise DeepSeekAPIError("DeepSeek вернул ответ без choices", error_code="empty_choices")
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    content = message.get("content")
    text = strip_code_fence(content if isinstance(content, str) else "")
    usage = usage_from_payload(payload.get("usage") if isinstance(payload.get("usage"), dict) else {})
    return text, usage


def resolve_deepseek_api_key() -> str:
    """Возвращает DEEPSEEK_API_KEY из окружения без вывода значения."""
    key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "DEEPSEEK_API_KEY не задан ни в переменных окружения, ни в .env. "
            "Установите DEEPSEEK_API_KEY перед запуском DeepSeek."
        )
    return key


class DeepSeekClient:
    """OpenAI-совместимый клиент DeepSeek (non-thinking, JSON-ответ)."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEEPSEEK_MODEL,
        base_url: str = DEEPSEEK_BASE_URL,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        session: Any | None = None,
        max_tokens: int = MAX_OUTPUT_TOKENS,
    ) -> None:
        if not (api_key or "").strip():
            raise RuntimeError("DEEPSEEK_API_KEY пустой.")
        self._api_key = api_key.strip()
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = float(timeout_sec)
        self.max_tokens = int(max_tokens)
        self._session = session or requests.Session()

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/chat/completions"

    def build_request_body(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        model: str | None = None,
        batch_schema: bool = True,
    ) -> dict[str, Any]:
        sys_text = (system_prompt or "").rstrip()
        if batch_schema and "rewrite_row_id" not in sys_text:
            sys_text += _JSON_SCHEMA_SUFFIX
        return {
            "model": model or self.model,
            "messages": [
                {"role": "system", "content": sys_text},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "stream": False,
            "max_tokens": self.max_tokens,
        }

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        model: str | None = None,
        batch_schema: bool = True,
    ) -> DeepSeekResponse:
        body = self.build_request_body(system_prompt, user_prompt, model=model, batch_schema=batch_schema)
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            resp = self._session.post(
                self.endpoint,
                json=body,
                headers=headers,
                timeout=self.timeout_sec,
            )
        except Exception as exc:
            raise DeepSeekAPIError(
                f"DeepSeek network error: {type(exc).__name__}",
                error_code=type(exc).__name__,
                retriable=True,
            ) from exc

        status_code = int(getattr(resp, "status_code", 0) or 0)
        if status_code >= 400:
            retriable = status_code == 429 or status_code >= 500
            text_body = str(getattr(resp, "text", "") or "")[:300]
            raise DeepSeekAPIError(
                f"DeepSeek HTTP {status_code}: {text_body}",
                status_code=status_code,
                error_code=str(status_code),
                retriable=retriable,
            )

        try:
            payload = resp.json()
        except ValueError as exc:
            raise DeepSeekAPIError(
                "DeepSeek вернул не JSON",
                status_code=status_code,
                error_code="bad_json",
                retriable=False,
            ) from exc

        text, usage = parse_chat_completion(payload)
        return DeepSeekResponse(text=text, deepseek_usage=usage, http_status=status_code)
