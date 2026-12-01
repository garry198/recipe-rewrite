#!/usr/bin/env python3
"""Откат волны translate в recipe_rewrite по бэкапу и/или списку ID (r19.2).

По умолчанию (без --apply) работает в режиме dry-run и ничего не меняет в БД.
- Перезаписанные строки восстанавливаются из JSONL-бэкапа (backups/translate_<locale>_<ts>.jsonl).
- Строки, созданные волной (есть в --ids-file, но отсутствуют в бэкапе), удаляются.

Использование:
  python tools/rollback_translate.py --backup backups/translate_fr_FR_20261201_120000.jsonl --ids-file logs/rewrite_ids_translate_fr_FR_20261201_120000.txt [--apply]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent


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


def load_backup_rows(jsonl_path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def load_wave_ids(ids_file: Path) -> list[int]:
    result: list[int] = []
    seen: set[int] = set()
    for raw in ids_file.read_text(encoding="utf-8-sig").splitlines():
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


def build_rollback_update_sql(columns: list[str]) -> str:
    set_clause = ", ".join(f"{col} = ?" for col in columns)
    return f"UPDATE recipe_rewrite SET {set_clause} WHERE id = ?"


def run_rollback(
    backup_jsonl: Path | None = None,
    ids_file: Path | None = None,
    connection: Any = None,
    apply: bool = False,
) -> dict[str, Any]:
    if backup_jsonl is None and ids_file is None:
        raise ValueError("Необходимо указать --backup и/или --ids-file.")

    backup_rows = load_backup_rows(backup_jsonl) if backup_jsonl is not None else []
    backup_ids = {int(r["id"]) for r in backup_rows}
    wave_ids = load_wave_ids(ids_file) if ids_file is not None else []
    delete_ids = [x for x in wave_ids if x not in backup_ids]
    restore_ids = [int(r["id"]) for r in backup_rows]

    if not apply:
        print(f"[DRY-RUN] Бэкап: {backup_jsonl or '-'}")
        print(f"[DRY-RUN] Файл ID: {ids_file or '-'}")
        print(f"[DRY-RUN] Будет восстановлено перезаписанных строк: {len(restore_ids)} -> {restore_ids}")
        print(f"[DRY-RUN] Будет удалено созданных волной строк: {len(delete_ids)} -> {delete_ids}")
        return {"restored": len(restore_ids), "deleted": len(delete_ids), "applied": False}

    if connection is None:
        connection = get_db_connection()
        owns_conn = True
    else:
        owns_conn = False

    cursor = connection.cursor()
    try:
        for row in backup_rows:
            cols = [k for k in row.keys() if k != "id"]
            sql = build_rollback_update_sql(cols)
            params = tuple(row[c] for c in cols) + (int(row["id"]),)
            cursor.execute(sql, params)

        if delete_ids:
            placeholders = ", ".join("?" for _ in delete_ids)
            del_sql = f"DELETE FROM recipe_rewrite WHERE id IN ({placeholders})"
            cursor.execute(del_sql, tuple(delete_ids))

        connection.commit()
        print(f"[APPLIED] Восстановлено строк: {len(restore_ids)}; удалено созданных строк: {len(delete_ids)}")
        return {"restored": len(restore_ids), "deleted": len(delete_ids), "applied": True}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        if owns_conn:
            connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Откат волны translate в recipe_rewrite.")
    parser.add_argument("--backup", type=Path, default=None, help="Путь к JSONL-бэкапу (backups/translate_<locale>_<ts>.jsonl)")
    parser.add_argument("--ids-file", type=Path, default=None, help="Путь к файлу ID волны (logs/rewrite_ids_translate_<locale>_<ts>.txt)")
    parser.add_argument("--apply", action="store_true", help="Применить изменения в БД (по умолчанию dry-run)")
    args = parser.parse_args()

    if args.backup is None and args.ids_file is None:
        print("Ошибка: укажите --backup и/или --ids-file.", file=sys.stderr)
        return 1
    if args.backup is not None and not args.backup.is_file():
        print(f"Ошибка: файл бэкапа не найден: {args.backup}", file=sys.stderr)
        return 1
    if args.ids_file is not None and not args.ids_file.is_file():
        print(f"Ошибка: файл ID не найден: {args.ids_file}", file=sys.stderr)
        return 1

    run_rollback(backup_jsonl=args.backup, ids_file=args.ids_file, apply=args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
