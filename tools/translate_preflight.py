#!/usr/bin/env python3
"""Предпроверка перевода ингредиентов без вызовов Gemini API и записи в БД (r19.3).

Читает строки recipe_rewrite (только SELECT), прогоняет конвертацию единиц целевой локали
(fr_FR или de_DE) кодом из rewr-transl.py и выгружает проблемные/запасные случаи в CSV:
  logs/preflight_<locale>_<ts>.csv (колонки: id, строка, исходная мера, результат, причина)

Использование:
  python tools/translate_preflight.py --ids-file book_ids.txt --locale fr_FR
  python tools/translate_preflight.py --ids-file book_ids.txt --locale de_DE
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LOGS_DIR = BASE_DIR / "logs"
VALID_LOCALES = ("fr_FR", "de_DE")

_SPECIAL_UNIT_RE = re.compile(r"\b(?P<tok>sticks?|packages?|pkgs?|pinch(?:es)?)\b", re.IGNORECASE)
_UNKNOWN_UNIT_RE = re.compile(
    r"(?:^|\s)(?:\d+(?:\s+\d+/\d+|/\d+|\.\d+)?)\s*(?:-\s*(?:\d+(?:\s+\d+/\d+|/\d+|\.\d+)?)\s*)?"
    r"(?P<u>pints?|pt|gallons?|gal|dash(?:es)?|drops?|cloves?|slices?|cans?|jars?|bunch(?:es)?|"
    r"sprigs?|bags?|boxes?|cartons?|packets?|sachets?|heads?|stalks?|ribs?|fillets?|sheets?|"
    r"blocks?|tubs?|bottles?|handfuls?|scoops?|splash(?:es)?|pieces?|pcs?|grams?|kilograms?|"
    r"milliliters?|liters?|litres?|g|kg|ml|l)\b",
    re.IGNORECASE,
)
_ANY_NUM_RE = re.compile(r"\d|[½¼¾⅓⅔⅛]")

_STOP_WORDS = frozenset({
    "of", "or", "and", "the", "a", "an", "to", "for", "with", "in", "on", "at",
    "fresh", "dried", "chopped", "minced", "sliced", "diced", "grated", "shredded",
    "melted", "softened", "chilled", "warm", "cold", "hot", "room", "temperature",
    "finely", "roughly", "thinly", "lightly", "packed", "sifted", "divided", "plus",
    "more", "optional", "taste", "large", "medium", "small", "whole", "raw", "cooked",
    "unsweetened", "sweetened", "unsalted", "salted", "plain", "organic", "extra",
})

_CONVERTER_CACHE: dict[str, dict[str, Any]] = {}


def load_locale_converter(locale: str, script_path: Path | None = None) -> dict[str, Any]:
    """Загружает блок конвертации единиц из rewr-transl.py для указанной локали (без БД/API/.env)."""
    if locale not in VALID_LOCALES:
        raise ValueError(f"Недопустимая локаль {locale!r}. Допустимо: {', '.join(VALID_LOCALES)}")
    cached = _CONVERTER_CACHE.get(locale)
    if cached is not None:
        return cached

    path = script_path if script_path is not None else BASE_DIR / "rewr-transl.py"
    src = path.read_text(encoding="utf-8")
    ns: dict[str, Any] = {
        "re": re,
        "math": math,
        "Path": Path,
        "BASE_DIR": BASE_DIR,
        "TARGET_LOCALE": locale,
        "yaml": yaml,
        "BaseModel": BaseModel,
        "ConfigDict": ConfigDict,
        "Field": Field,
        "ValidationError": ValidationError,
    }
    block = src[src.index("# ================= UNITS_FR"): src.index("# ================= СХЕМЫ ДАННЫХ")]
    exec(compile(block, str(path), "exec", dont_inherit=True), ns)
    _CONVERTER_CACHE[locale] = ns
    return ns


def get_db_connection() -> Any:
    import mariadb
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
    return mariadb.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_DATABASE", "seohelp_recipes"),
        port=int(os.getenv("DB_PORT", "3306")),
        autocommit=False,
    )


def load_ids_file(path: Path) -> list[int]:
    result: list[int] = []
    seen: set[int] = set()
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        clean = raw.split("#", 1)[0].strip()
        if not clean:
            continue
        for tok in re.split(r"[\s,;]+", clean):
            tok = tok.strip()
            if tok.isdigit():
                val = int(tok)
                if val > 0 and val not in seen:
                    seen.add(val)
                    result.append(val)
    return result


def fetch_ingredients_rows(connection: Any, ids: Sequence[int]) -> list[dict[str, Any]]:
    """Только SELECT: читает id и ingredients_list_variant из recipe_rewrite."""
    if not ids:
        return []
    placeholders = ", ".join("?" for _ in ids)
    sql = (
        "SELECT id, recipe_id, locale, ingredients_list_variant "
        f"FROM recipe_rewrite WHERE id IN ({placeholders}) ORDER BY id"
    )
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(sql, tuple(ids))
        return cursor.fetchall()
    finally:
        cursor.close()


def _extract_cup_tail_words(tail: str) -> list[str]:
    words = re.findall(r"[a-z]+", tail.lower())
    return [w for w in words if len(w) >= 3 and w not in _STOP_WORDS]


def analyze_ingredient_line(line: str, ns: dict[str, Any]) -> dict[str, Any]:
    """Прогоняет одну строку ингредиентов через конвертер и возвращает разбор запасных вариантов."""
    mapping: dict[str, str] = {}
    prot = ns["protect_units"](line, mapping)
    result = ns["restore_units"](prot, mapping)

    norm_line = line
    for k, v in ns["_UNI_FRAC"].items():
        norm_line = norm_line.replace(k, f" {v}")

    token_matches = list(ns["TOKEN_RE"].finditer(norm_line))
    raw_measures = [m.group(0).strip() for m in token_matches]
    reasons: list[str] = []
    missing_cup_words: list[str] = []

    for m in token_matches:
        unit = re.sub(r"\s+", " ", m.group("unit").lower().replace(".", ""))
        n1, n2 = m.group("n1"), m.group("n2")
        if n2 and "диапазон" not in reasons:
            reasons.append("диапазон")
        if (("/" in (n1 or "")) or ("/" in (n2 or ""))) and "дробь" not in reasons:
            reasons.append("дробь")
        if unit.startswith("cup"):
            next_m = ns["TOKEN_RE"].search(norm_line, m.end())
            after = norm_line[m.end(): next_m.start()] if next_m else norm_line[m.end():]
            tail = re.split(r"[,;(]", after[:40])[0].lower()
            rest = re.sub(r"\([^)]*\)", " ", after)[:80].lower()
            grams = ns["_find_cup_grams"](tail, rest)
            if grams is None:
                if "чашка неизвестного продукта -> мл" not in reasons:
                    reasons.append("чашка неизвестного продукта -> мл")
                missing_cup_words.extend(_extract_cup_tail_words(tail))

    for sm in _SPECIAL_UNIT_RE.finditer(norm_line):
        tok = sm.group("tok").lower()
        if tok.startswith("stick"):
            tag = "особая мера: stick"
        elif tok.startswith(("package", "pkg")):
            tag = "особая мера: package"
        else:
            tag = "особая мера: pinch"
        if tag not in reasons:
            reasons.append(tag)
        if not raw_measures:
            raw_measures.append(sm.group("tok"))

    if not token_matches:
        um = _UNKNOWN_UNIT_RE.search(norm_line)
        if um:
            reasons.append(f"неизвестная единица: {um.group('u')}")
            if not raw_measures:
                raw_measures.append(um.group(0).strip())
        elif not _ANY_NUM_RE.search(line):
            reasons.append("пропущенная мера")

    return {
        "line": line,
        "raw_measure": " | ".join(raw_measures),
        "result": result,
        "reasons": reasons,
        "missing_cup_words": missing_cup_words,
    }


def run_preflight(
    rows: Sequence[dict[str, Any]],
    locale: str,
    out_csv: Path,
    script_path: Path | None = None,
) -> dict[str, Any]:
    ns = load_locale_converter(locale, script_path=script_path)
    total_lines = 0
    flagged_rows: list[list[Any]] = []
    reason_counts: Counter[str] = Counter()
    cup_word_counts: Counter[str] = Counter()

    for row in rows:
        rid = int(row["id"])
        ingr = row.get("ingredients_list_variant") or ""
        for raw_line in ingr.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            total_lines += 1
            info = analyze_ingredient_line(line, ns)
            if info["reasons"]:
                for r in info["reasons"]:
                    reason_counts[r] += 1
                for w in info["missing_cup_words"]:
                    cup_word_counts[w] += 1
                flagged_rows.append([
                    rid,
                    line,
                    info["raw_measure"],
                    info["result"],
                    "; ".join(info["reasons"]),
                ])

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "строка", "исходная мера", "результат", "причина"])
        writer.writerows(flagged_rows)

    return {
        "recipes": len(rows),
        "total_lines": total_lines,
        "flagged_count": len(flagged_rows),
        "reason_counts": dict(reason_counts),
        "top_cup_words": cup_word_counts.most_common(20),
        "csv_path": out_csv,
    }


def print_summary(stats: dict[str, Any], locale: str) -> None:
    print(f"Preflight ({locale}): рецептов={stats['recipes']}, строк ингредиентов={stats['total_lines']}, "
          f"срабатываний={stats['flagged_count']}")
    print(f"CSV: {stats['csv_path']}")
    if stats["reason_counts"]:
        print("Причины:")
        for reason, cnt in sorted(stats["reason_counts"].items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  - {reason}: {cnt}")
    if stats["top_cup_words"]:
        print("Топ-20 слов без записи cup_grams:")
        for word, cnt in stats["top_cup_words"]:
            print(f"  - {word}: {cnt}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Предпроверка перевода ингредиентов без API и записи в БД.")
    parser.add_argument("--ids-file", type=Path, required=True, help="Файл со списком recipe_rewrite.id (en_US)")
    parser.add_argument("--locale", required=True, choices=VALID_LOCALES, help="Целевая локаль (fr_FR или de_DE)")
    parser.add_argument("--out", type=Path, default=None, help="Путь к выходному CSV (по умолчанию logs/preflight_<locale>_<ts>.csv)")
    args = parser.parse_args()

    if not args.ids_file.is_file():
        print(f"Ошибка: файл ID не найден: {args.ids_file}", file=sys.stderr)
        return 1

    ids = load_ids_file(args.ids_file)
    if not ids:
        print(f"Ошибка: в файле {args.ids_file} нет ни одного ID.", file=sys.stderr)
        return 1

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_csv = args.out if args.out is not None else DEFAULT_LOGS_DIR / f"preflight_{args.locale}_{ts}.csv"

    conn = get_db_connection()
    try:
        rows = fetch_ingredients_rows(conn, ids)
    finally:
        conn.close()

    stats = run_preflight(rows, args.locale, out_csv)
    print_summary(stats, args.locale)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
