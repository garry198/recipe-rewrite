#!/usr/bin/env python3
"""Сравнение результатов пилота (Gemini vs DeepSeek) по compare.csv -> review10.md."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Sequence


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int:
    if val is None or val == "":
        return 0
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return 0


def load_compare_csv(paths: Sequence[Path]) -> list[dict[str, Any]]:
    """Загружает строки из одного или нескольких compare.csv."""
    rows: list[dict[str, Any]] = []
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Файл compare.csv не найден: {path}")
        with path.open("r", newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            for raw in reader:
                row = dict(raw)
                row["_source_dir"] = str(path.parent)
                rows.append(row)
    return rows


def summarize_by_provider(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Считает метрики по каждому провайдеру: доля принятых, причины отклонений, стоимость."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        prov = (r.get("provider") or "unknown").strip().lower()
        grouped[prov].append(r)

    summary: dict[str, dict[str, Any]] = {}
    for prov, items in sorted(grouped.items()):
        total = len(items)
        accepted = sum(1 for r in items if (r.get("status") or "").strip().lower() == "accepted")
        rejected = total - accepted
        accept_rate = (accepted / total) if total > 0 else 0.0
        reasons: Counter[str] = Counter()
        total_cost = 0.0
        total_tokens = 0
        for r in items:
            if (r.get("status") or "").strip().lower() != "accepted":
                reason = (r.get("reject_reason") or "unknown").strip() or "unknown"
                reasons[reason] += 1
            total_cost += _to_float(r.get("cost_usd")) or 0.0
            total_tokens += _to_int(r.get("total_tokens"))
        cost_per_accepted = (total_cost / accepted) if accepted > 0 else None
        summary[prov] = {
            "total": total,
            "accepted": accepted,
            "rejected": rejected,
            "accept_rate": accept_rate,
            "reject_reasons": dict(reasons.most_common()),
            "total_cost_usd": round(total_cost, 6),
            "cost_per_accepted_usd": round(cost_per_accepted, 6) if cost_per_accepted is not None else None,
            "total_tokens": total_tokens,
        }
    return summary


def select_review_pairs(rows: Sequence[dict[str, Any]], limit: int = 10) -> list[dict[str, Any]]:
    """Отбирает до `limit` рецептов (пар по провайдерам) для ручного просмотра."""
    by_id: dict[int, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        rid = _to_int(r.get("id"))
        if rid <= 0:
            continue
        prov = (r.get("provider") or "unknown").strip().lower()
        by_id[rid][prov] = r

    def _priority(item: tuple[int, dict[str, dict[str, Any]]]) -> tuple[int, int, int]:
        rid, provs = item
        statuses = {(v.get("status") or "").strip().lower() for v in provs.values()}
        ing_counts = {_to_int(v.get("ingredients_count")) for v in provs.values()}
        status_diff = 0 if len(statuses) > 1 else 1
        ing_diff = 0 if len(ing_counts) > 1 else 1
        return (status_diff, ing_diff, rid)

    ordered = sorted(by_id.items(), key=_priority)[:limit]
    return [{"id": rid, "providers": provs} for rid, provs in ordered]


def _load_recipe_json(source_dir: str, provider: str, rid: int) -> dict[str, Any] | None:
    if not source_dir:
        return None
    p = Path(source_dir) / provider / f"{rid}.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _fmt_kbju(row: dict[str, Any], prefix: str) -> str:
    vals = [
        _to_float(row.get(f"{prefix}calories")),
        _to_float(row.get(f"{prefix}proteins")),
        _to_float(row.get(f"{prefix}fats")),
        _to_float(row.get(f"{prefix}carbs")),
        _to_float(row.get(f"{prefix}netcarbs")),
    ]
    if all(v is None for v in vals):
        return "нет данных"
    labels = ["kcal", "P", "F", "C", "NC"]
    parts = [f"{lbl}={v:g}" if v is not None else f"{lbl}=-" for lbl, v in zip(labels, vals)]
    return ", ".join(parts)


def _kbju_diff_note(row: dict[str, Any]) -> str:
    db_cal = _to_float(row.get("db_calories"))
    resp_cal = _to_float(row.get("resp_calories"))
    if resp_cal is None:
        return "модель КБЖУ не возвращает (считает cost-nutrients)"
    if db_cal is None or db_cal == 0:
        return f"ответ kcal={resp_cal:g}, в БД нет"
    pct = ((resp_cal - db_cal) / db_cal) * 100.0
    return f"kcal delta {pct:+.1f}% (БД {db_cal:g} vs ответ {resp_cal:g})"


def render_review_markdown(
    summary: dict[str, dict[str, Any]],
    pairs: Sequence[dict[str, Any]],
) -> str:
    """Формирует markdown-отчёт review10.md."""
    lines: list[str] = [
        "# Сравнение пилота (Gemini vs DeepSeek)",
        "",
        "## Сводка по провайдерам",
        "| Провайдер | Всего | Принято | Отклонено | Доля принятых | Токены | Стоимость ($) | Стоимость / принятый ($) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for prov, st in summary.items():
        cpa = f"${st['cost_per_accepted_usd']:.6f}" if st["cost_per_accepted_usd"] is not None else "n/a"
        lines.append(
            f"| {prov} | {st['total']} | {st['accepted']} | {st['rejected']} | "
            f"{st['accept_rate']:.1%} | {st['total_tokens']} | ${st['total_cost_usd']:.6f} | {cpa} |"
        )

    lines.extend(["", "## Причины отклонений"])
    for prov, st in summary.items():
        reasons = st["reject_reasons"]
        if reasons:
            formatted = ", ".join(f"`{k}`: {v}" for k, v in reasons.items())
        else:
            formatted = "нет"
        lines.append(f"- **{prov}**: {formatted}")

    lines.extend(["", f"## {len(pairs)} пар для ручного просмотра"])
    for idx, pair in enumerate(pairs, start=1):
        rid = pair["id"]
        provs: dict[str, dict[str, Any]] = pair["providers"]
        lines.extend(["", f"### {idx}. ID {rid}"])
        first_row = next(iter(provs.values()))
        lines.append(f"- КБЖУ в БД (`recipes3`): {_fmt_kbju(first_row, 'db_')}")

        ing_counts = {p: _to_int(r.get("ingredients_count")) for p, r in provs.items()}
        step_counts = {p: _to_int(r.get("steps_count")) for p, r in provs.items()}
        if len(set(ing_counts.values())) > 1 or len(set(step_counts.values())) > 1:
            lines.append(
                f"- Расхождение в составе/шагах: ингредиенты={ing_counts}, шаги={step_counts}"
            )

        for prov, row in sorted(provs.items()):
            st_lbl = row.get("status", "")
            reason = row.get("reject_reason", "")
            reason_txt = f" ({reason})" if reason else ""
            name = row.get("dish_name", "")
            name_len = _to_int(row.get("dish_name_len"))
            cost = _to_float(row.get("cost_usd")) or 0.0
            lines.append(
                f"- **{prov}**: `{st_lbl}`{reason_txt} | Название ({name_len}): {name or '-'} | "
                f"Ингредиентов: {_to_int(row.get('ingredients_count'))}, шагов: {_to_int(row.get('steps_count'))} | "
                f"КБЖУ ответа: {_fmt_kbju(row, 'resp_')} ({_kbju_diff_note(row)}) | ${cost:.6f}"
            )
            detail = _load_recipe_json(row.get("_source_dir", ""), prov, rid)
            if detail and detail.get("ingredients_list"):
                ing_preview = " ; ".join(
                    ln.strip() for ln in str(detail["ingredients_list"]).splitlines() if ln.strip()
                )[:220]
                lines.append(f"  - Состав: `{ing_preview}`")

    return "\n".join(lines) + "\n"


def compare_pilot_files(csv_paths: Sequence[Path], out_path: Path | None = None, limit: int = 10) -> Path:
    """Читает compare.csv, считает метрики и записывает review10.md."""
    rows = load_compare_csv(csv_paths)
    summary = summarize_by_provider(rows)
    pairs = select_review_pairs(rows, limit=limit)
    md = render_review_markdown(summary, pairs)
    target = out_path or (csv_paths[0].parent / "review10.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(md, encoding="utf-8")
    return target


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сравнение результатов пилота (compare.csv -> review10.md)")
    parser.add_argument("--csv", type=Path, nargs="+", required=True, help="Путь(и) к compare.csv")
    parser.add_argument("--out", type=Path, default=None, help="Куда записать review10.md")
    parser.add_argument("--limit", type=int, default=10, help="Сколько пар выводить в review10.md")
    args = parser.parse_args(argv)

    out_path = compare_pilot_files(args.csv, out_path=args.out, limit=args.limit)
    rows = load_compare_csv(args.csv)
    summary = summarize_by_provider(rows)
    for prov, st in summary.items():
        cpa = f"${st['cost_per_accepted_usd']:.6f}" if st["cost_per_accepted_usd"] is not None else "n/a"
        print(
            f"{prov}: {st['accepted']}/{st['total']} ({st['accept_rate']:.1%}) | "
            f"cost=${st['total_cost_usd']:.6f} | per_accepted={cpa}"
        )
    print(f"Отчёт: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
