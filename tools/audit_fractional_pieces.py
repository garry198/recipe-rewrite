#!/usr/bin/env python3
"""Read-only аудит дробных штучных позиций в recipe_rewrite (US/en_US, active и draft) (r22.2).

Ищет строки ингредиентов со штучными продуктами (яйца, дольки чеснока, авокадо,
лимоны, луковицы и т.п.) и нецелым количеством, не оправданным контекстом.

Выход:
  logs/audit_fractional_pieces_<ts>.csv (id, ingredient_line, quantity, product)
  и сводка в консоль: число затронутых рецептов, топ-10 продуктов.

Запуск:
  python tools/audit_fractional_pieces.py
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from collections import Counter
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LOGS_DIR = BASE_DIR / "logs"

_NON_COUNT_UNIT_RE = re.compile(
    r"^(?:fl\.?\s*oz|fluid\s+ounces?|tsps?|teaspoons?|tbsps?|tablespoons?|cups?|c\.|"
    r"oz|ounces?|lbs?|pounds?|quarts?|qt|pints?|pt|gallons?|gal|sticks?|"
    r"g|grams?|kg|kilograms?|ml|milliliters?|l|liters?|litres?|inch(?:es)?|"
    r"cans?|jars?|bags?|boxes?|packages?|pkgs?|packets?|bottles?|containers?|tubs?|cartons?|"
    r"pinch(?:es)?|dash(?:es)?|drops?|handfuls?|scoops?|splash(?:es)?|slices?|sprigs?|bunch(?:es)?|"
    r"heads?|stalks?|ribs?|sheets?|blocks?|pieces?|pcs?)\b",
    re.IGNORECASE,
)

# Штучные продукты (яйца, дольки чеснока, овощи/фрукты, куски мяса и т.п.)
_PIECE_PRODUCT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("egg yolk", re.compile(r"\begg\s+yolks?\b", re.I)),
    ("egg white", re.compile(r"\begg\s+whites?\b", re.I)),
    ("egg", re.compile(r"\beggs?\b", re.I)),
    ("garlic clove", re.compile(r"\bcloves?\b(?:\s+of)?\s+garlic\b|\bgarlic\s+cloves?\b", re.I)),
    ("clove", re.compile(r"\bcloves?\b", re.I)),
    ("avocado", re.compile(r"\bavocados?\b", re.I)),
    ("lemon", re.compile(r"\blemons?\b(?!\s+(?:juice|zest|extract|peel|oil|pepper))", re.I)),
    ("lime", re.compile(r"\blimes?\b(?!\s+(?:juice|zest|extract|peel|oil))", re.I)),
    ("orange", re.compile(r"\boranges?\b(?!\s+(?:juice|zest|extract|peel|oil))", re.I)),
    ("onion", re.compile(r"\bonions?\b(?!\s+(?:powder|flakes|salt|granules))", re.I)),
    ("shallot", re.compile(r"\bshallots?\b", re.I)),
    ("tomato", re.compile(r"\btomatoes?\b(?!\s+(?:paste|sauce|puree|juice|soup))", re.I)),
    ("zucchini", re.compile(r"\bzucchinis?\b", re.I)),
    ("eggplant", re.compile(r"\beggplants?\b", re.I)),
    ("bell pepper", re.compile(r"\b(?:bell\s+)?peppers?\b(?!\s+(?:flakes|corn|corns|sauce|powder))", re.I)),
    ("jalapeno", re.compile(r"\bjalape[ñn]os?\b", re.I)),
    ("cucumber", re.compile(r"\bcucumbers?\b", re.I)),
    ("apple", re.compile(r"\bapples?\b(?!\s+(?:cider|vinegar|sauce))", re.I)),
    ("banana", re.compile(r"\bbananas?\b", re.I)),
    ("peach", re.compile(r"\bpeach(?:es)?\b", re.I)),
    ("pear", re.compile(r"\bpears?\b", re.I)),
    ("plum", re.compile(r"\bplums?\b", re.I)),
    ("mushroom", re.compile(r"\bmushrooms?\b", re.I)),
    ("tortilla", re.compile(r"\btortillas?\b", re.I)),
    ("chicken breast", re.compile(r"\bchicken\s+breasts?\b", re.I)),
    ("chicken thigh", re.compile(r"\bchicken\s+thighs?\b", re.I)),
    ("sausage", re.compile(r"\bsausages?\b", re.I)),
    ("bay leaf", re.compile(r"\bbay\s+leav(?:es|f)\b", re.I)),
]

# Контекст, оправдывающий дробность (например, гарнир/опция или взбитое яйцо)
_JUSTIFIED_CTX_RE = re.compile(
    r"\b(?:for\s+(?:serving|garnish(?:ing)?|topping)|to\s+taste|beaten|whisked)\b",
    re.IGNORECASE,
)

_LEAD_QTY_RE = re.compile(
    r"^\s*(?:optional:\s*)?(?:[-*•▢☐□■·]\s*)?"
    r"(?P<q>\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
    r"(?:\s*(?:-|–|to)\s*(?P<q2>\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?))?"
    r"(?![\d%/])\s*(?P<rest>.+)$",
    re.IGNORECASE,
)


def _load_uni_frac() -> dict[str, str]:
    path = BASE_DIR / "locales" / "units.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in data["unicode_fractions"].items()}


def _norm_line(line: str, uni_frac: dict[str, str]) -> str:
    s = re.sub(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]", " ", line).strip()
    s = re.sub(r"(\d)([½¼¾⅓⅔⅛])", lambda m: f"{m.group(1)} {uni_frac[m.group(2)]}", s)
    return re.sub(r"[½¼¾⅓⅔⅛]", lambda m: uni_frac[m.group(0)], s)


def _parse_qty(q: str) -> Fraction | None:
    q = q.strip()
    try:
        if " " in q:
            w, f = q.split(None, 1)
            return Fraction(w) + Fraction(f)
        return Fraction(q)
    except (ValueError, ZeroDivisionError):
        return None


def _detect_piece_product(rest: str) -> str | None:
    for name, pat in _PIECE_PRODUCT_PATTERNS:
        if pat.search(rest):
            return name
    return None


def scan_ingredients(
    rows: list[dict[str, Any]],
    uni_frac: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Находит строки с нецелым количеством штучных ингредиентов без оправдывающего контекста."""
    uf = uni_frac if uni_frac is not None else _load_uni_frac()
    hits: list[dict[str, Any]] = []
    for row in rows:
        rid = row["id"]
        for raw_line in (row.get("ingredients_list_variant") or "").splitlines():
            norm = _norm_line(raw_line, uf)
            if not norm or norm.endswith(":"):
                continue
            m = _LEAD_QTY_RE.match(norm)
            if not m:
                continue
            q_str = m.group("q")
            val = _parse_qty(q_str)
            if val is None or val.denominator == 1:
                continue
            rest = m.group("rest").strip()
            if _NON_COUNT_UNIT_RE.match(rest):
                continue
            if _JUSTIFIED_CTX_RE.search(rest):
                continue
            product = _detect_piece_product(rest)
            if not product:
                continue
            hits.append({
                "id": rid,
                "ingredient_line": raw_line.strip(),
                "quantity": q_str,
                "product": product,
            })
    return hits


def fetch_us_recipes() -> list[dict[str, Any]]:
    import mariadb
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
    conn = mariadb.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_DATABASE", "seohelp_recipes"),
        port=int(os.getenv("DB_PORT", "3306")),
    )
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT id, ingredients_list_variant "
            "FROM recipe_rewrite "
            "WHERE market = 'US' AND locale = 'en_US' AND status IN ('active', 'draft') "
            "ORDER BY id"
        )
        return list(cur.fetchall())
    finally:
        conn.close()


def write_audit_csv(hits: list[dict[str, Any]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "ingredient_line", "quantity", "product"])
        w.writeheader()
        w.writerows(hits)


def main() -> int:
    ap = argparse.ArgumentParser(description="Аудит дробных штучных позиций в recipe_rewrite (read-only).")
    ap.add_argument("--out", type=Path, default=None, help="Путь к выходному CSV")
    args = ap.parse_args()

    rows = fetch_us_recipes()
    hits = scan_ingredients(rows)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = args.out if args.out is not None else DEFAULT_LOGS_DIR / f"audit_fractional_pieces_{ts}.csv"
    write_audit_csv(hits, out_path)

    affected_ids = {h["id"] for h in hits}
    top10 = Counter(h["product"] for h in hits).most_common(10)

    print(f"Проверено строк recipe_rewrite (US/en_US, active/draft): {len(rows)}")
    print(f"Найдено дробных штучных позиций: {len(hits)}")
    print(f"Затронуто рецептов: {len(affected_ids)}")
    print("Топ-10 продуктов:")
    for prod, cnt in top10:
        print(f"  {prod}: {cnt}")
    print(f"CSV: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
