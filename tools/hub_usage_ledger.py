"""Запись событий вызовов Gemini в общий реестр _hub\\api_usage\\usage.jsonl (schema_version 1)."""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

DEFAULT_HUB_USAGE_LEDGER = r"C:\Мои документы\Py\_hub\api_usage\usage.jsonl"
SCHEMA_VERSION = 1

_HTTP_STATUS_RE = re.compile(r"\b([45]\d{2})\b")
_ERROR_CODE_RE = re.compile(
    r"\b("
    r"RESOURCE_EXHAUSTED|UNAVAILABLE|DEADLINE_EXCEEDED|INTERNAL|"
    r"INVALID_ARGUMENT|PERMISSION_DENIED|UNAUTHENTICATED|FAILED_PRECONDITION|"
    r"PAYMENT_REQUIRED|TOO_MANY_REQUESTS|SERVICE_UNAVAILABLE|BAD_GATEWAY|GATEWAY_TIMEOUT"
    r")\b"
)


def resolve_hub_ledger_path(explicit_path: str | Path | None = None) -> Path | None:
    """Возвращает путь к usage.jsonl (env HUB_USAGE_LEDGER или дефолт). Пустая строка в env отключает запись."""
    if explicit_path is not None:
        raw = str(explicit_path).strip()
        return Path(raw) if raw else None
    env_val = os.getenv("HUB_USAGE_LEDGER")
    if env_val is None:
        return Path(DEFAULT_HUB_USAGE_LEDGER)
    raw = env_val.strip()
    return Path(raw) if raw else None


def extract_error_info(exc: BaseException) -> tuple[int | None, str]:
    """Извлекает (http_status, error_code) из исключения API без сохранения полного текста ошибки."""
    http_status: int | None = None
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and 100 <= val <= 599:
            http_status = val
            break
    if http_status is None:
        resp = getattr(exc, "response", None)
        resp_code = getattr(resp, "status_code", None) if resp is not None else None
        if isinstance(resp_code, int) and 100 <= resp_code <= 599:
            http_status = resp_code

    msg = str(exc)
    if http_status is None:
        m_status = _HTTP_STATUS_RE.search(msg)
        if m_status:
            http_status = int(m_status.group(1))

    error_code: str | None = None
    status_attr = getattr(exc, "status", None)
    if isinstance(status_attr, str) and status_attr.strip():
        cand = status_attr.strip().upper()
        if re.fullmatch(r"[A-Z0-9_]{2,64}", cand):
            error_code = cand
    if error_code is None:
        m_code = _ERROR_CODE_RE.search(msg.upper())
        if m_code:
            error_code = m_code.group(1)
    if error_code is None:
        error_code = type(exc).__name__

    return http_status, error_code


def build_usage_event(
    *,
    run_id: str,
    app_mode: str,
    model: str,
    thinking_level: str | None,
    input_tokens: int,
    cached_content_tokens: int,
    tool_use_prompt_tokens: int,
    answer_tokens: int,
    thinking_tokens: int,
    billable_output_tokens: int,
    total_tokens: int,
    cost_usd: float | None,
    pricing_known: bool,
    pricing_source: str | None,
    recipe_ids: Sequence[int],
    account: str,
    key_fp: str,
    batch_no: int | None = None,
    elapsed_seconds: float | None = None,
    prompts: int = 1,
    http_status: int | None = 200,
    error_code: str | None = None,
    response_received: bool = True,
) -> dict[str, Any]:
    """Формирует событие реестра usage.jsonl формата schema_version 1."""
    in_tok = int(input_tokens or 0)
    cached_tok = int(cached_content_tokens or 0)
    billable_in = max(0, in_tok - cached_tok)
    cost_val = round(float(cost_usd), 6) if (pricing_known and cost_usd is not None) else None
    elapsed_val = round(float(elapsed_seconds), 3) if elapsed_seconds is not None else None
    mode_clean = (app_mode or "unknown").strip().lower()
    tl_clean = (thinking_level or "").strip().lower() or None

    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": str(run_id or ""),
        "consumer": "rewrite",
        "stage": f"rewrite/{mode_clean}",
        "batch_no": int(batch_no) if batch_no is not None else None,
        "model": str(model or ""),
        "thinking_level": tl_clean,
        "input_tokens": in_tok,
        "billable_input_tokens": billable_in,
        "cached_content_tokens": cached_tok,
        "tool_use_prompt_tokens": int(tool_use_prompt_tokens or 0),
        "answer_tokens": int(answer_tokens or 0),
        "thinking_tokens": int(thinking_tokens or 0),
        "billable_output_tokens": int(billable_output_tokens or 0),
        "total_tokens": int(total_tokens or 0),
        "estimated_cost_usd": cost_val,
        "cost_usd_tokens": cost_val,
        "cost_usd_grounding": None,
        "pricing_known": bool(pricing_known),
        "pricing_source": pricing_source if pricing_known else None,
        "pricing_period": "standard",
        "recipe_ids": [int(rid) for rid in recipe_ids],
        "elapsed_seconds": elapsed_val,
        "prompts": int(prompts),
        "grounding_queries": 0,
        "http_status": int(http_status) if http_status is not None else None,
        "error_code": error_code,
        "response_received": bool(response_received),
        "account": str(account or "main"),
        "key_fp": str(key_fp or ""),
    }


def append_usage_event(
    event: dict[str, Any],
    ledger_path: str | Path | None = None,
    logger: logging.Logger | None = None,
) -> bool:
    """Атомарно дописывает одну JSON-строку (UTF-8, LF) в usage.jsonl. При ошибке пишет WARNING, не падает."""
    log = logger or logging.getLogger(__name__)
    target = resolve_hub_ledger_path(ledger_path)
    if target is None:
        return False

    payload = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    fd: int | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        fd = os.open(str(target), flags, 0o666)
        written = os.write(fd, payload)
        if written != len(payload):
            log.warning(f"Неполная запись в общий реестр {target}: записано {written} из {len(payload)} байт")
            return False
        return True
    except OSError as exc:
        log.warning(f"Не удалось записать событие в общий реестр {target}: {exc}")
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
