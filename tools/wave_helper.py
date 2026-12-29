#!/usr/bin/env python3
"""Вспомогательный модуль для tools/run_wave.ps1:
- разбор файлов ID (UTF-8 с BOM и без, комментарии #, пустые строки, запятые);
- объединение исключений (wave_exclude.txt + -Exclude);
- формирование env-переменных и сигнатуры запуска (dry-run по умолчанию);
- генерация logs/waves/<ts>/summary.md по run.log.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Sequence

import yaml

VALID_MODES = ("adapt", "translate")
VALID_TRANSLATE_LOCALES = ("fr_FR", "de_DE")
VALID_TRANSLATE_STATUSES = ("draft", "active")
VALID_PROVIDERS = ("gemini", "deepseek")
_DEFAULT_REPO_ROOT = Path(__file__).resolve().parent.parent


def parse_ids_text(text: str) -> list[int]:
    """Извлекает уникальные положительные int ID из текста (комментарии #, пустые строки, запятые/пробелы)."""
    result: list[int] = []
    seen: set[int] = set()
    for raw_line in (text or "").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        for tok in re.split(r"[\s,;]+", line):
            tok = tok.strip()
            if tok.isdigit():
                val = int(tok)
                if val > 0 and val not in seen:
                    seen.add(val)
                    result.append(val)
    return result


def load_ids_file(path: Path) -> list[int]:
    """Читает файл ID в UTF-8 (с BOM и без)."""
    if not path.is_file():
        return []
    return parse_ids_text(path.read_text(encoding="utf-8-sig"))


def merge_excludes(exclude_file: Path | None, extra_exclude: str = "") -> list[int]:
    base = load_ids_file(exclude_file) if exclude_file is not None else []
    extra = parse_ids_text(extra_exclude)
    return sorted(set(base) | set(extra))


def load_translate_locale_meta(locale: str, repo_root: Path | None = None) -> dict[str, str]:
    """Читает meta-параметры локали из locales/<locale>.yaml."""
    if locale not in VALID_TRANSLATE_LOCALES:
        raise ValueError(
            f"Недопустимая локаль {locale!r} для translate. Допустимо: {', '.join(VALID_TRANSLATE_LOCALES)}"
        )
    root = repo_root if repo_root is not None else _DEFAULT_REPO_ROOT
    yaml_path = root / "locales" / f"{locale}.yaml"
    if not yaml_path.is_file():
        raise ValueError(f"Файл локали не найден: {yaml_path}")
    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    meta = raw.get("meta") or {}
    return {
        "locale": str(meta.get("locale") or locale),
        "lang": str(meta.get("lang") or ""),
        "market": str(meta.get("market") or ""),
        "currency": str(meta.get("currency") or ""),
        "prompt_file": str(meta.get("prompt_file") or ""),
    }


def build_wave_env(
    ids: Sequence[int] = (),
    limit: int = 0,
    force: bool = False,
    live: bool = False,
    exclude_ids: Sequence[int] = (),
    scale: int = 0,
    mode: str = "adapt",
    locale: str = "",
    status: str = "",
    repo_root: Path | None = None,
    ignore_quota: bool = False,
    provider: str = "gemini",
    pilot: bool = False,
    max_cost_usd: float | str | None = None,
) -> dict[str, str]:
    mode_norm = (mode or "adapt").strip().lower()
    if mode_norm not in VALID_MODES:
        raise ValueError(f"Недопустимый режим {mode!r}. Допустимо: {', '.join(VALID_MODES)}")
    provider_norm = (provider or "gemini").strip().lower()
    if provider_norm not in VALID_PROVIDERS:
        raise ValueError(f"Недопустимый провайдер {provider!r}. Допустимо: {', '.join(VALID_PROVIDERS)}")

    max_cost_env: str | None = None
    if max_cost_usd is not None and str(max_cost_usd).strip() != "":
        raw_cost = str(max_cost_usd).strip()
        try:
            cost_val = float(raw_cost)
        except ValueError as exc:
            raise ValueError(f"Некорректное значение -MaxCostUsd={raw_cost!r}. Ожидалось число >= 0.") from exc
        if cost_val < 0 or cost_val != cost_val or cost_val == float("inf"):
            raise ValueError(f"Некорректное значение -MaxCostUsd={raw_cost!r}. Ожидалось конечное число >= 0.")
        max_cost_env = raw_cost

    if mode_norm == "translate":
        if not locale:
            raise ValueError("Для режима translate обязателен параметр -Locale (fr_FR или de_DE).")
        meta = load_translate_locale_meta(locale, repo_root=repo_root)
        st = (status or "draft").strip().lower()
        if st not in VALID_TRANSLATE_STATUSES:
            raise ValueError(
                f"Недопустимый статус {st!r} для translate. Допустимо: {', '.join(VALID_TRANSLATE_STATUSES)}"
            )
        excl_set = set(exclude_ids)
        filtered_ids = [int(x) for x in ids if int(x) not in excl_set]
        if not filtered_ids:
            raise ValueError("Для режима translate необходимо указать -Ids или -IdsFile (непустой список после -Exclude).")
        env_tr = {
            "APP_MODE": "translate",
            "DRY_RUN": "0" if live else "1",
            "LLM_PROVIDER": provider_norm,
            "TRANSLATE_IDS": ",".join(str(x) for x in filtered_ids),
            "TARGET_LOCALE": meta["locale"],
            "TARGET_LANG": meta["lang"].lower(),
            "TARGET_MARKET": meta["market"],
            "TARGET_CURRENCY": meta["currency"],
            "PROMPT_FILE_TRANSLATE": meta["prompt_file"],
            "TRANSLATE_STATUS": st,
            "TRANSLATE_EXCLUDE_IDS": ",".join(str(x) for x in exclude_ids),
        }
        if ignore_quota:
            env_tr["WAVE_IGNORE_QUOTA"] = "1"
        if pilot:
            env_tr["PILOT_MODE"] = "1"
        if max_cost_env is not None:
            env_tr["MAX_RUN_COST_USD"] = max_cost_env
        return env_tr

    if status and status.strip():
        st_adapt = status.strip().lower()
        if st_adapt != "draft":
            raise ValueError(
                f"Недопустимый статус {st_adapt!r} для adapt. В волне adapt допустим только 'draft'."
            )

    env: dict[str, str] = {
        "APP_MODE": "adapt",
        "DRY_RUN": "0" if live else "1",
        "LLM_PROVIDER": provider_norm,
        "ADAPT_STATUS": "draft",
        "ADAPT_MARKET": "US",
        "ADAPT_LOCALE": "en_US",
        "ADAPT_FORCE": "1" if force else "0",
        "ADAPT_IDS": ",".join(str(x) for x in ids),
        "ADAPT_EXCLUDE_IDS": ",".join(str(x) for x in exclude_ids),
    }
    if ignore_quota:
        env["WAVE_IGNORE_QUOTA"] = "1"
    if pilot:
        env["PILOT_MODE"] = "1"
    if max_cost_env is not None:
        env["MAX_RUN_COST_USD"] = max_cost_env
    if limit > 0:
        env["ADAPT_LIMIT"] = str(limit)
    elif ids:
        env["ADAPT_LIMIT"] = str(len(ids))
    if scale > 0:
        env["RESCALE_TARGET_SERVINGS"] = str(scale)
    return env


def wave_signature(env: dict[str, str]) -> str:
    prov = env.get("LLM_PROVIDER", "gemini")
    pilot = env.get("PILOT_MODE", "0")
    if env.get("APP_MODE") == "translate":
        raw = (
            f"mode=translate|provider={prov}|pilot={pilot}|locale={env.get('TARGET_LOCALE', '')}|"
            f"status={env.get('TRANSLATE_STATUS', 'draft')}|"
            f"ids={env.get('TRANSLATE_IDS', '')}"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    raw = (
        f"provider={prov}|pilot={pilot}|"
        f"ids={env.get('ADAPT_IDS', '')}|limit={env.get('ADAPT_LIMIT', '')}|"
        f"force={env.get('ADAPT_FORCE', '0')}|scale={env.get('RESCALE_TARGET_SERVINGS', '')}|"
        f"exclude={env.get('ADAPT_EXCLUDE_IDS', '')}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def parse_run_log(log_text: str) -> dict[str, Any]:
    processed: list[int] = []
    servings_changed: list[str] = []
    warnings: list[str] = []
    skipped: list[str] = []
    cost_line = ""
    account_line = ""
    ids_file_line = ""
    stop_reason = ""
    stop_processed: int | None = None
    stop_remaining: int | None = None
    stop_continue_line = ""
    last_progress_line = ""

    for raw in (log_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m_proc = re.search(r"\[(CACHE|API)\]\s+ID\s+(\d+)\s+\|\s+Порции:\s+(\d+)\s*->\s*(\d+)", line)
        if m_proc:
            rid = int(m_proc.group(2))
            s_before, s_after = int(m_proc.group(3)), int(m_proc.group(4))
            processed.append(rid)
            if s_before != s_after:
                servings_changed.append(f"ID {rid}: {s_before} -> {s_after}")
        if "| WARNING |" in line:
            warnings.append(line.split("| WARNING |", 1)[1].strip())
        if any(k in line for k in (
            "пропущен", "Пропущено", "Упали или отклонены ИИ", "Сводка необработанных ADAPT_IDS",
            "exists, skipped", "Источник без количеств", "ссылкой на другой рецепт",
        )):
            msg = line.split("|", 2)[-1].strip() if "|" in line else line
            skipped.append(msg)
        if "ИТОГО потрачено (оценка):" in line or "Потрачено: $0.0000 USD" in line:
            cost_line = line.split("|", 2)[-1].strip() if "|" in line else line
        if "Аккаунт:" in line and "key_fp:" in line:
            account_line = line.split("|", 2)[-1].strip() if "|" in line else line
        if "Файл ID для cost-nutrients:" in line:
            ids_file_line = line.split("Файл ID для cost-nutrients:", 1)[1].strip()
        if "Прогресс:" in line and "рецептов" in line:
            last_progress_line = line.split("|", 2)[-1].strip() if "|" in line else line
        m_stop = re.search(
            r"Остановка волны:\s*причина=([^|]+)\|\s*обработано=(\d+)\s*\|\s*осталось=(\d+)",
            line,
        )
        if m_stop:
            stop_reason = m_stop.group(1).strip()
            stop_processed = int(m_stop.group(2))
            stop_remaining = int(m_stop.group(3))
        if ("Достигнут месячный лимит Gemini" in line or "Исчерпан месячный лимит Google" in line) and not stop_reason:
            stop_reason = "Достигнут месячный лимит Gemini, запуск остановлен"
        if "Необработанные ID для продолжения:" in line:
            stop_continue_line = line.split("Необработанные ID для продолжения:", 1)[1].strip()

    return {
        "processed_ids": sorted(set(processed)),
        "servings_changed": servings_changed,
        "warnings": warnings,
        "skipped": skipped,
        "cost_line": cost_line,
        "account_line": account_line,
        "ids_file_line": ids_file_line,
        "stop_reason": stop_reason,
        "stop_processed": stop_processed,
        "stop_remaining": stop_remaining,
        "stop_continue_line": stop_continue_line,
        "last_progress_line": last_progress_line,
    }


def write_wave_summary(
    summary_path: Path,
    run_log_path: Path,
    env: dict[str, str],
    exit_code: int,
    ts: str,
) -> Path:
    log_text = run_log_path.read_text(encoding="utf-8-sig") if run_log_path.is_file() else ""
    parsed = parse_run_log(log_text)
    mode_label = "LIVE (DRY_RUN=0)" if env.get("DRY_RUN") == "0" else "DRY_RUN (DRY_RUN=1)"

    app_mode = env.get("APP_MODE", "adapt")
    lines = [
        f"# Wave summary — {ts}",
        "",
        "## Параметры запуска",
        f"- Режим: **{mode_label}** (`APP_MODE={app_mode}`)",
        f"- Провайдер: `{env.get('LLM_PROVIDER', 'gemini')}`",
    ]
    if env.get("PILOT_MODE") == "1":
        lines.append("- Пилот (`PILOT_MODE`): `1` (без записи в БД)")
    from collections import Counter
    resume = re.search(r"resume: уже записано \d+", log_text)
    if resume:
        lines.append("- " + resume.group())
    repair = re.search(r"overlap_repair: вызовов \d+, исправлено \d+, остаток \d+", log_text)
    if repair:
        lines.append("- " + repair.group())
    reasons = Counter(re.findall(r"overlap_repair ID \d+: результат=\w+ причина=(\S+)", log_text))
    for reason, count in sorted(reasons.items()):
        lines.append(f"- overlap_repair {reason}: {count}")
    if app_mode == "translate":
        lines.extend([
            f"- Целевая локаль: `{env.get('TARGET_LOCALE', '')}` (`market={env.get('TARGET_MARKET', '')}`, `currency={env.get('TARGET_CURRENCY', '')}`)",
            f"- Статус записи (`TRANSLATE_STATUS`): `{env.get('TRANSLATE_STATUS', 'draft')}`",
            f"- `TRANSLATE_IDS` (`recipe_rewrite.id` исходных `en_US` строк): `{env.get('TRANSLATE_IDS') or '-'}`",
            f"- Исключения (`-Exclude`): `{env.get('TRANSLATE_EXCLUDE_IDS') or '-'}`",
        ])
    else:
        lines.extend([
            f"- `ADAPT_IDS` (`recipes3.id`): `{env.get('ADAPT_IDS') or '(по LIMIT)'}`",
            f"- `ADAPT_LIMIT`: `{env.get('ADAPT_LIMIT') or '(из .env)'}`",
            f"- `ADAPT_FORCE`: `{env.get('ADAPT_FORCE', '0')}`",
            f"- `RESCALE_TARGET_SERVINGS`: `{env.get('RESCALE_TARGET_SERVINGS') or '(из .env)'}`",
            f"- `ADAPT_EXCLUDE_IDS`: `{env.get('ADAPT_EXCLUDE_IDS') or '-'}`",
        ])
    lines.extend([
        f"- Код выхода: `{exit_code}`",
        f"- Лог консоли: `{run_log_path.name}`",
        "",
        "## Итоги и расход",
        f"- Аккаунт: {parsed['account_line'] or 'не указан'}",
        f"- Расход: {parsed['cost_line'] or 'нет данных'}",
        f"- Обработано рецептов: {len(parsed['processed_ids'])}",
        f"- Пропущено / замечания по отбору: {len(parsed['skipped'])}",
        f"- Файл ID для cost-nutrients: {parsed['ids_file_line'] or 'нет (DRY_RUN или 0 записей)'}",
    ])
    if parsed["last_progress_line"]:
        lines.append(f"- Последний прогресс: {parsed['last_progress_line']}")

    if parsed["stop_reason"]:
        done_cnt = parsed["stop_processed"] if parsed["stop_processed"] is not None else len(parsed["processed_ids"])
        rem_cnt = parsed["stop_remaining"] if parsed["stop_remaining"] is not None else 0
        lines.extend([
            "",
            "## Остановка",
            f"- Причина: **{parsed['stop_reason']}**",
            f"- Обработано: {done_cnt}",
            f"- Осталось: {rem_cnt}",
        ])
        if parsed["stop_continue_line"]:
            lines.append(f"- Продолжить: `{parsed['stop_continue_line']}`")

    lines.extend([
        "",
        "## Порции изменились",
    ])
    if parsed["servings_changed"]:
        lines.extend(f"- {s}" for s in parsed["servings_changed"])
    else:
        lines.append("- нет")

    lines.append("")
    lines.append("## Пропущенные / причины")
    if parsed["skipped"]:
        lines.extend(f"- {s}" for s in parsed["skipped"])
    else:
        lines.append("- нет")

    lines.append("")
    lines.append("## Предупреждения (WARNING)")
    if parsed["warnings"]:
        lines.extend(f"- {w}" for w in parsed["warnings"])
    else:
        lines.append("- нет")

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary_path


def load_env_file(path: Path) -> dict[str, str]:
    """Читает JSON-объект env из файла (UTF-8 без BOM или с BOM)."""
    if not path.is_file():
        raise ValueError(f"Файл env не найден: {path}")
    try:
        raw = path.read_text(encoding="utf-8-sig")
        data = json.loads(raw)
    except Exception as exc:
        raise ValueError(f"Некорректный JSON в {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Ожидался JSON-объект в {path}, получено: {type(data).__name__}")
    return {str(k): "" if v is None else str(v) for k, v in data.items()}


def format_console_summary(parsed: dict[str, Any], summary_path: Path, exit_code: int) -> str:
    """Короткая итоговая строка для консоли волны."""
    done_cnt = len(parsed.get("processed_ids", []))
    skip_cnt = len(parsed.get("skipped", []))
    cost_raw = parsed.get("cost_line") or ""
    m_cost = re.search(r"\$[0-9]+(?:\.[0-9]+)?(?:\s*USD)?", cost_raw)
    cost_short = m_cost.group(0) if m_cost else (cost_raw or "$0.00")
    return (
        f"Итог (exit {exit_code}): обработано {done_cnt} | пропущено {skip_cnt} | "
        f"расход {cost_short} | сводка: {summary_path}"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prepare")
    p_prep.add_argument("--mode", default="adapt", choices=VALID_MODES)
    p_prep.add_argument("--locale", default="")
    p_prep.add_argument("--status", default="")
    p_prep.add_argument("--ids", default="")
    p_prep.add_argument("--ids-file", default="")
    p_prep.add_argument("--limit", type=int, default=0)
    p_prep.add_argument("--force", action="store_true")
    p_prep.add_argument("--live", action="store_true")
    p_prep.add_argument("--exclude-file", default="wave_exclude.txt")
    p_prep.add_argument("--exclude", default="")
    p_prep.add_argument("--scale", type=int, default=0)
    p_prep.add_argument("--ignore-quota", action="store_true")
    p_prep.add_argument("--provider", default="gemini", choices=VALID_PROVIDERS)
    p_prep.add_argument("--pilot", action="store_true")
    p_prep.add_argument("--max-cost-usd", default=None)

    p_sum = sub.add_parser("summarize")
    p_sum.add_argument("--summary", type=Path, required=True)
    p_sum.add_argument("--log", type=Path, required=True)
    p_sum.add_argument("--env-file", type=Path, default=None)
    p_sum.add_argument("--env-json", default="")
    p_sum.add_argument("--exit-code", type=int, required=True)
    p_sum.add_argument("--ts", required=True)

    args = parser.parse_args()
    if args.cmd == "prepare":
        ids = parse_ids_text(args.ids)
        if args.ids_file:
            for x in load_ids_file(Path(args.ids_file)):
                if x not in ids:
                    ids.append(x)
        if args.mode == "translate":
            excl = sorted(set(parse_ids_text(args.exclude)))
        else:
            excl = merge_excludes(Path(args.exclude_file) if args.exclude_file else None, args.exclude)
        try:
            env = build_wave_env(
                ids=ids,
                limit=args.limit,
                force=args.force,
                live=args.live,
                exclude_ids=excl,
                scale=args.scale,
                mode=args.mode,
                locale=args.locale,
                status=args.status,
                ignore_quota=args.ignore_quota,
                provider=args.provider,
                pilot=args.pilot,
                max_cost_usd=args.max_cost_usd,
            )
        except ValueError as exc:
            print(f"Ошибка параметров волны: {exc}", file=sys.stderr)
            return 1
        sig = wave_signature(env)
        final_ids = parse_ids_text(env.get("TRANSLATE_IDS", "")) if args.mode == "translate" else ids
        print(json.dumps({"ids": final_ids, "exclude": excl, "env": env, "signature": sig}, ensure_ascii=False))
        return 0

    if args.cmd == "summarize":
        try:
            if args.env_file is not None:
                env = load_env_file(args.env_file)
            elif args.env_json:
                data = json.loads(args.env_json)
                if not isinstance(data, dict):
                    raise ValueError("Ожидался JSON-объект в --env-json")
                env = {str(k): "" if v is None else str(v) for k, v in data.items()}
            else:
                raise ValueError("Не указан --env-file (или --env-json)")
        except Exception as exc:
            print(f"Ошибка чтения env: {exc}", file=sys.stderr)
            return 1
        write_wave_summary(args.summary, args.log, env, args.exit_code, args.ts)
        log_text = args.log.read_text(encoding="utf-8-sig") if args.log.is_file() else ""
        print(format_console_summary(parse_run_log(log_text), args.summary, args.exit_code))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
