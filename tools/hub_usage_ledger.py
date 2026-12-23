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

DEFAULT_HUB_USAGE_LEDGER = r"C:\kdp\_hub\api_usage\usage.jsonl"
DEFAULT_HUB_QUOTA_STATE = r"C:\kdp\_hub\api_usage\quota_state.json"
DEFAULT_HUB_PRICING_PATH = r"C:\kdp\_hub\api_usage\pricing.json"
SCHEMA_VERSION = 1
VALID_EVENT_STATUSES = ("attempt", "ok", "error", "spend_cap_reached")
FALLBACK_PRICING_USD_PER_MILLION: tuple[float, float, float] = (0.75, 3.75, 0.075)
PRICING_SOURCE_NAME = "pricing.json"
_PRICING_CACHE: dict[str, dict[str, Any]] = {}

_HTTP_STATUS_RE = re.compile(r"\b([45]\d{2})\b")
_ERROR_CODE_RE = re.compile(
    r"\b("
    r"SPEND_CAP_REACHED|RESOURCE_EXHAUSTED|UNAVAILABLE|DEADLINE_EXCEEDED|INTERNAL|"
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


def resolve_hub_quota_path(explicit_path: str | Path | None = None) -> Path | None:
    """Возвращает путь к quota_state.json (env HUB_QUOTA_STATE или дефолт). Пустая строка в env отключает чтение."""
    if explicit_path is not None:
        raw = str(explicit_path).strip()
        return Path(raw) if raw else None
    env_val = os.getenv("HUB_QUOTA_STATE")
    if env_val is None:
        return Path(DEFAULT_HUB_QUOTA_STATE)
    raw = env_val.strip()
    return Path(raw) if raw else None


def resolve_hub_pricing_path(explicit_path: str | Path | None = None) -> Path | None:
    """Возвращает путь к pricing.json (env HUB_PRICING_PATH или дефолт). Пустая строка в env отключает чтение."""
    if explicit_path is not None:
        raw = str(explicit_path).strip()
        return Path(raw) if raw else None
    env_val = os.getenv("HUB_PRICING_PATH")
    if env_val is None:
        return Path(DEFAULT_HUB_PRICING_PATH)
    raw = env_val.strip()
    return Path(raw) if raw else None


def clear_pricing_cache() -> None:
    """Сбрасывает кэш тарифов pricing.json."""
    _PRICING_CACHE.clear()


def load_pricing_config(
    pricing_path: str | Path | None = None,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    """Читает и кэширует тарифы из pricing.json; при ошибке логирует WARNING и откатывается на 0.75/3.75."""
    log = logger or logging.getLogger(__name__)
    p_path = resolve_hub_pricing_path(pricing_path)
    cache_key = str(p_path) if p_path is not None else "__DISABLED__"
    cached = _PRICING_CACHE.get(cache_key)
    if cached is not None:
        return cached

    fallback = {
        "models": {},
        "default": FALLBACK_PRICING_USD_PER_MILLION,
        "from_file": False,
        "source": None,
    }
    if p_path is None:
        log.warning("Путь к pricing.json отключён — использую тарифы по умолчанию (0.75/3.75, cached=10%).")
        _PRICING_CACHE[cache_key] = fallback
        return fallback

    try:
        raw = json.loads(p_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("ожидался JSON-объект")
        raw_models = raw.get("models")
        if not isinstance(raw_models, dict) or not raw_models:
            raise ValueError("отсутствует или пуст блок 'models'")
        models: dict[str, tuple[float, float, float]] = {}
        raw_entries: dict[str, dict[str, Any]] = {}
        for m_name, entry in raw_models.items():
            if not isinstance(entry, dict):
                raise ValueError(f"некорректная запись модели {m_name!r}")
            in_p = float(entry["input_usd_per_1m"])
            out_p = float(entry["output_usd_per_1m"])
            raw_cached = entry.get("cached_input_usd_per_1m")
            cached_p = float(raw_cached) if raw_cached is not None else round(in_p * 0.1, 6)
            models[str(m_name)] = (in_p, out_p, cached_p)
            raw_entries[str(m_name)] = entry
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning(
            f"Не удалось загрузить pricing.json ({p_path}): {exc} — "
            "использую тарифы по умолчанию (0.75/3.75, cached=10%)."
        )
        _PRICING_CACHE[cache_key] = fallback
        return fallback

    cfg = {
        "models": models,
        "raw_entries": raw_entries,
        "default": models.get("default", FALLBACK_PRICING_USD_PER_MILLION),
        "from_file": True,
        "source": PRICING_SOURCE_NAME,
    }
    _PRICING_CACHE[cache_key] = cfg
    return cfg


def get_model_pricing(
    model_name: str,
    pricing_path: str | Path | None = None,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    """Возвращает тарифы модели из pricing.json (или default/откат) и метаданные pricing_known/source/valid_until."""
    cfg = load_pricing_config(pricing_path=pricing_path, logger=logger)
    models = cfg["models"]
    if cfg["from_file"] and model_name in models and model_name != "default":
        in_p, out_p, cached_p = models[model_name]
        known = True
        source = cfg["source"]
    else:
        in_p, out_p, cached_p = cfg["default"]
        known = False
        source = None
    return {
        "input_usd_per_1m": in_p,
        "output_usd_per_1m": out_p,
        "cached_input_usd_per_1m": cached_p,
        "pricing_known": known,
        "pricing_source": source,
        "pricing_valid_until": None,
    }


def is_peak_utc(now: datetime | None = None) -> bool:
    """Пик DeepSeek: пн-пт 01:00-04:00 и 06:00-10:00 UTC (граница 04:00/10:00 — вне пика)."""
    if now is None:
        dt = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        dt = now.replace(tzinfo=timezone.utc)
    else:
        dt = now.astimezone(timezone.utc)
    if dt.weekday() >= 5:
        return False
    hour = dt.hour + dt.minute / 60.0 + dt.second / 3600.0
    return (1.0 <= hour < 4.0) or (6.0 <= hour < 10.0)


def get_pricing_period(now: datetime | None = None) -> str:
    """Возвращает 'peak' или 'off_peak' для DeepSeek по UTC-времени."""
    return "peak" if is_peak_utc(now) else "off_peak"


def get_deepseek_pricing(
    model_name: str = "deepseek-flash",
    now: datetime | None = None,
    pricing_path: str | Path | None = None,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    """Возвращает тарифы DeepSeek (peak / off_peak) из pricing.json."""
    period = get_pricing_period(now)
    cfg = load_pricing_config(pricing_path=pricing_path, logger=logger)
    base = get_model_pricing(model_name, pricing_path=pricing_path, logger=logger)
    raw_entries = cfg.get("raw_entries") or {}
    entry = raw_entries.get(model_name) if cfg.get("from_file") else None
    section = entry.get(period) if isinstance(entry, dict) else None
    if isinstance(section, dict):
        in_p = float(section.get("input_usd_per_1m", base["input_usd_per_1m"]))
        out_p = float(section.get("output_usd_per_1m", base["output_usd_per_1m"]))
        cached_p = float(section.get("cached_input_usd_per_1m", base["cached_input_usd_per_1m"]))
    else:
        in_p = float(base["input_usd_per_1m"])
        out_p = float(base["output_usd_per_1m"])
        cached_p = float(base["cached_input_usd_per_1m"])
    return {
        "input_usd_per_1m": in_p,
        "output_usd_per_1m": out_p,
        "cached_input_usd_per_1m": cached_p,
        "pricing_period": period,
        "pricing_known": bool(base["pricing_known"]),
        "pricing_source": base["pricing_source"],
        "pricing_valid_until": base["pricing_valid_until"],
    }


def estimate_prompt_cost_usd(
    prompt_text: str,
    model_name: str,
    pricing_table: dict[str, tuple[float, float]] | None = None,
    *,
    pricing_path: str | Path | None = None,
    logger: logging.Logger | None = None,
) -> tuple[float | None, bool]:
    """Оценивает стоимость запроса по длине промпта (~4 символа на токен, выход ~0.5 входа)."""
    if pricing_table is not None:
        if model_name not in pricing_table:
            return None, False
        in_price, out_price = pricing_table[model_name]
    else:
        pricing = get_model_pricing(model_name, pricing_path=pricing_path, logger=logger)
        if not pricing["pricing_known"]:
            return None, False
        in_price = float(pricing["input_usd_per_1m"])
        out_price = float(pricing["output_usd_per_1m"])
    if not prompt_text:
        return 0.0, True
    est_in = max(1, len(prompt_text) // 4)
    est_out = max(1, est_in // 2)
    cost = (est_in * in_price + est_out * out_price) / 1_000_000
    return round(cost, 6), True


def estimate_wave_cost_usd(
    recipe_count: int,
    model_name: str,
    pricing_table: dict[str, tuple[float, float]] | None = None,
    *,
    pricing_path: str | Path | None = None,
    logger: logging.Logger | None = None,
) -> float:
    """Оценивает стоимость волны по числу рецептов и тарифам модели."""
    if recipe_count <= 0:
        return 0.0
    if pricing_table is not None:
        in_price, out_price = pricing_table.get(
            model_name,
            (FALLBACK_PRICING_USD_PER_MILLION[0], FALLBACK_PRICING_USD_PER_MILLION[1]),
        )
    else:
        pricing = get_model_pricing(model_name, pricing_path=pricing_path, logger=logger)
        in_price = float(pricing["input_usd_per_1m"])
        out_price = float(pricing["output_usd_per_1m"])
    est_in = 1500 * int(recipe_count)
    est_out = 400 * int(recipe_count)
    return round((est_in * in_price + est_out * out_price) / 1_000_000, 6)


def _parse_utc_iso(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def calculate_remaining_quota_usd(
    quota_state_path: str | Path | None = None,
    ledger_path: str | Path | None = None,
    logger: logging.Logger | None = None,
) -> float | None:
    """Считает остаток месячного лимита Gemini по quota_state.json и usage.jsonl.

    При недоступности или ошибке чтения quota_state.json пишет WARNING и возвращает None.
    """
    log = logger or logging.getLogger(__name__)
    q_path = resolve_hub_quota_path(quota_state_path)
    if q_path is None:
        log.warning("Путь к quota_state.json отключён — проверка остатка пропущена.")
        return None
    try:
        raw_quota = json.loads(q_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning(f"Не удалось прочитать quota_state.json ({q_path}): {exc}")
        return None

    if not isinstance(raw_quota, dict):
        log.warning(f"Некорректный формат quota_state.json ({q_path}): ожидался JSON-объект")
        return None

    try:
        monthly_limit = float(raw_quota["monthly_limit_usd"])
        billing_floor = float(raw_quota["billing_floor_usd"])
    except (KeyError, TypeError, ValueError) as exc:
        log.warning(f"В quota_state.json ({q_path}) отсутствуют лимиты: {exc}")
        return None

    floor_dt = _parse_utc_iso(raw_quota.get("billing_floor_at"))
    if floor_dt is None:
        log.warning(f"В quota_state.json ({q_path}) некорректный billing_floor_at")
        return None

    spent_after_floor = 0.0
    l_path = resolve_hub_ledger_path(ledger_path)
    if l_path is not None and l_path.is_file():
        by_attempt: dict[str, tuple[str, float]] = {}
        try:
            lines = l_path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            log.warning(f"Не удалось прочитать usage.jsonl ({l_path}): {exc}")
            lines = []
        for idx, line in enumerate(lines, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                ev = json.loads(text)
            except ValueError:
                log.warning(f"Пропущена битая строка {idx} в {l_path}")
                continue
            if not isinstance(ev, dict):
                continue
            if str(ev.get("provider") or "gemini").strip().lower() != "gemini":
                continue
            ev_dt = _parse_utc_iso(ev.get("timestamp"))
            if ev_dt is None or ev_dt <= floor_dt:
                continue
            raw_cost = ev.get("estimated_cost_usd")
            try:
                ev_cost = float(raw_cost) if raw_cost is not None else 0.0
            except (TypeError, ValueError):
                ev_cost = 0.0
            ev_status = str(ev.get("status") or "ok").strip().lower()
            aid = ev.get("attempt_id")
            if isinstance(aid, str) and aid.strip():
                aid_key = aid.strip()
                prev = by_attempt.get(aid_key)
                if prev is None or prev[0] == "attempt" or ev_status != "attempt":
                    by_attempt[aid_key] = (ev_status, ev_cost)
            else:
                spent_after_floor += ev_cost
        spent_after_floor += sum(c for _, c in by_attempt.values())

    return round(monthly_limit - billing_floor - spent_after_floor, 6)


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
    pricing_valid_until: str | None = None,
    recipe_ids: Sequence[int],
    account: str,
    key_fp: str,
    batch_no: int | None = None,
    elapsed_seconds: float | None = None,
    prompts: int = 1,
    http_status: int | None = 200,
    error_code: str | None = None,
    response_received: bool = True,
    status: str = "ok",
    attempt_id: str | None = None,
    web_search_queries: Sequence[str] | None = None,
    provider: str = "gemini",
    pricing_period: str = "standard",
    prompt_cache_hit_tokens: int | None = None,
    prompt_cache_miss_tokens: int | None = None,
) -> dict[str, Any]:
    """Формирует событие реестра usage.jsonl формата schema_version 1."""
    status_clean = (status or "ok").strip().lower()
    if status_clean not in VALID_EVENT_STATUSES:
        raise ValueError(f"Недопустимый status события: {status!r}")
    in_tok = int(input_tokens or 0)
    cached_tok = int(cached_content_tokens or 0)
    billable_in = max(0, in_tok - cached_tok)
    cost_val = round(float(cost_usd), 6) if (pricing_known and cost_usd is not None) else None
    elapsed_val = round(float(elapsed_seconds), 3) if elapsed_seconds is not None else None
    mode_clean = (app_mode or "unknown").strip().lower()
    tl_clean = (thinking_level or "").strip().lower() or None
    aid_val = str(attempt_id).strip() if attempt_id else str(uuid.uuid4())
    queries_val = [str(q) for q in web_search_queries] if web_search_queries is not None else []

    provider_clean = (provider or "gemini").strip().lower()
    period_clean = (pricing_period or "standard").strip() or "standard"

    event: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(uuid.uuid4()),
        "attempt_id": aid_val,
        "status": status_clean,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": str(run_id or ""),
        "consumer": "rewrite",
        "provider": provider_clean,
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
        "pricing_valid_until": pricing_valid_until,
        "pricing_period": period_clean,
        "recipe_ids": [int(rid) for rid in recipe_ids],
        "elapsed_seconds": elapsed_val,
        "prompts": int(prompts),
        "grounding_queries": 0,
        "webSearchQueries": queries_val,
        "http_status": int(http_status) if http_status is not None else None,
        "error_code": error_code,
        "response_received": bool(response_received),
        "account": str(account or "main"),
        "key_fp": str(key_fp or ""),
    }
    wave_name = (os.environ.get("WAVE_NAME") or "").strip()[:64]
    if wave_name:
        event["wave_name"] = wave_name
    if prompt_cache_hit_tokens is not None:
        event["prompt_cache_hit_tokens"] = int(prompt_cache_hit_tokens)
    if prompt_cache_miss_tokens is not None:
        event["prompt_cache_miss_tokens"] = int(prompt_cache_miss_tokens)
    return event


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
