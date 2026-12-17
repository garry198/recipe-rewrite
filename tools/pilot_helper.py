"""Помощник режима пилота (-Pilot): формирование и запись JSON/CSV результатов без записи в БД."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Sequence

PILOT_COMPARE_FIELDS: list[str] = [
    "id",
    "provider",
    "model",
    "status",
    "reject_reason",
    "input_tokens",
    "cached_tokens",
    "output_tokens",
    "total_tokens",
    "cost_usd",
    "from_cache",
    "ingredients_count",
    "steps_count",
    "dish_name_len",
    "dish_name",
    "db_calories",
    "db_proteins",
    "db_fats",
    "db_carbs",
    "db_netcarbs",
    "resp_calories",
    "resp_proteins",
    "resp_fats",
    "resp_carbs",
    "resp_netcarbs",
]


def count_ingredients_and_steps(ingredients_list: str, cooking_instructions: str) -> tuple[int, int]:
    """Считает число непустых строк ингредиентов и число шагов (абзацев) инструкций."""
    ing_lines = [ln.strip() for ln in (ingredients_list or "").splitlines() if ln.strip()]
    raw_inst = (cooking_instructions or "").strip()
    if not raw_inst:
        steps: list[str] = []
    else:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw_inst) if p.strip()]
        steps = paragraphs if paragraphs else [ln.strip() for ln in raw_inst.splitlines() if ln.strip()]
    return len(ing_lines), len(steps)


def _num_or_none(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def build_pilot_record(
    *,
    recipe_id: int,
    provider: str,
    model: str,
    accepted: bool,
    reject_reason: str = "",
    input_tokens: int = 0,
    cached_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int = 0,
    cost_usd: float = 0.0,
    from_cache: bool = False,
    dish_name: str = "",
    ingredients_list: str = "",
    cooking_instructions: str = "",
    servings: int | None = None,
    db_row: dict[str, Any] | None = None,
    resp_kbju: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Формирует единую запись результата пилота для JSON и compare.csv."""
    ing_cnt, steps_cnt = count_ingredients_and_steps(ingredients_list, cooking_instructions)
    db = db_row or {}
    rk = resp_kbju or {}
    clean_name = (dish_name or "").strip()
    return {
        "id": int(recipe_id),
        "provider": (provider or "gemini").strip().lower(),
        "model": str(model or ""),
        "status": "accepted" if accepted else "rejected",
        "reject_reason": str(reject_reason or ""),
        "input_tokens": int(input_tokens or 0),
        "cached_tokens": int(cached_tokens or 0),
        "output_tokens": int(output_tokens or 0),
        "total_tokens": int(total_tokens or 0),
        "cost_usd": round(float(cost_usd or 0.0), 6),
        "from_cache": bool(from_cache),
        "servings": servings,
        "ingredients_count": ing_cnt,
        "steps_count": steps_cnt,
        "dish_name_len": len(clean_name),
        "dish_name": clean_name,
        "ingredients_list": ingredients_list or "",
        "cooking_instructions": cooking_instructions or "",
        "db_calories": _num_or_none(db.get("calories_per_person")),
        "db_proteins": _num_or_none(db.get("proteins_per_person")),
        "db_fats": _num_or_none(db.get("fats_per_person")),
        "db_carbs": _num_or_none(db.get("carbohydrates_per_person")),
        "db_netcarbs": _num_or_none(db.get("netcarbs_per_person")),
        "resp_calories": _num_or_none(rk.get("calories_per_person")),
        "resp_proteins": _num_or_none(rk.get("proteins_per_person")),
        "resp_fats": _num_or_none(rk.get("fats_per_person")),
        "resp_carbs": _num_or_none(rk.get("carbohydrates_per_person")),
        "resp_netcarbs": _num_or_none(rk.get("netcarbs_per_person")),
    }


def write_pilot_outputs(
    pilot_dir: Path,
    provider: str,
    records: Sequence[dict[str, Any]],
) -> tuple[Path, Path]:
    """Пишет <pilot_dir>/<provider>/<id>.json и <pilot_dir>/compare.csv."""
    prov = (provider or "gemini").strip().lower()
    prov_dir = pilot_dir / prov
    prov_dir.mkdir(parents=True, exist_ok=True)
    for rec in records:
        rid = int(rec["id"])
        (prov_dir / f"{rid}.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    csv_path = pilot_dir / "compare.csv"
    write_header = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=PILOT_COMPARE_FIELDS, extrasaction="ignore")
        if write_header:
            writer.writeheader()
        for rec in records:
            row = dict(rec)
            row["from_cache"] = int(bool(rec.get("from_cache")))
            writer.writerow(row)

    return prov_dir, csv_path
