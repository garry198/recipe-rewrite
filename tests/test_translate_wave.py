"""Тесты бэкапа, отката и SQL-контракта режима translate (r19.2, без БД и API).
Запуск: python tests/test_translate_wave.py
"""
import json
import sys
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
import rollback_translate as rt  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("OK   " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        fails.append(name)


class FakeCursor:
    def __init__(self, rows: list[dict[str, Any]] | None = None):
        self.rows = rows or []
        self.executed: list[tuple[str, Any]] = []
        self.closed = False

    def execute(self, sql: str, params: Any = ()) -> None:
        self.executed.append((sql, params))

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows

    def close(self) -> None:
        self.closed = True


class FakeConnection:
    def __init__(self, rows: list[dict[str, Any]] | None = None):
        self.cursor_obj = FakeCursor(rows)
        self.committed = False
        self.rolled_back = False

    def cursor(self, dictionary: bool = False) -> FakeCursor:
        return self.cursor_obj

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        pass


# 1. Загрузка функций бэкапа и SQL из rewr-transl.py без подключения к БД
src = (HERE / "rewr-transl.py").read_text(encoding="utf-8")
ns: dict[str, Any] = {
    "Any": Any,
    "Sequence": __import__("typing").Sequence,
    "Path": Path,
    "datetime": datetime,
    "date": date,
    "Decimal": Decimal,
    "json": json,
    "mariadb": type("M", (), {"Connection": Any, "Error": Exception}),
}
exec(src[src.index("def _json_default"): src.index("def write_force_report")], ns)
exec(src[src.index("def build_translate_insert_sql"): src.index("def save_rewritten_recipe")], ns)

tr_sql = ns["build_translate_insert_sql"]()
check("build_translate_insert_sql includes status in INSERT and ON DUPLICATE KEY UPDATE",
      "status" in tr_sql and "status = VALUES(status)" in tr_sql and "id = LAST_INSERT_ID(id)" in tr_sql)

# 2. create_translate_backup создаёт backups/translate_<locale>_<ts>.jsonl и rollback_translate восстанавливает/удаляет
with tempfile.TemporaryDirectory() as tmp:
    tmp_path = Path(tmp)
    existing_rows = [
        {
            "id": 501,
            "recipe_id": 100,
            "market": "fr",
            "locale": "fr_FR",
            "variant_type": "rewrite",
            "status": "active",
            "dish_name_variant": "Ancien nom",
            "ingredients_list_variant": "100 g farine",
            "cooking_instructions_variant": "Cuire.",
        }
    ]
    conn_bkp = FakeConnection(existing_rows)
    bkp_path, bkp_rows = ns["create_translate_backup"](
        conn_bkp, [10, 20], "fr", "fr_FR", tmp_path / "backups", "20261201_120000",
    )
    check("create_translate_backup writes translate_<locale>_<ts>.jsonl",
          bkp_path.name == "translate_fr_FR_20261201_120000.jsonl"
          and bkp_path.is_file()
          and len(bkp_rows) == 1)

    # ids-файл волны: 501 (перезаписана, есть в бэкапе) и 502 (создана волной, нет в бэкапе)
    ids_file = tmp_path / "rewrite_ids_translate_fr_FR_20261201_120000.txt"
    ids_file.write_text("501\n502\n", encoding="utf-8")

    # dry-run rollback: ничего не меняет
    conn_dry = FakeConnection()
    res_dry = rt.run_rollback(backup_jsonl=bkp_path, ids_file=ids_file, connection=conn_dry, apply=False)
    check("rollback_translate dry-run does not execute SQL or commit",
          res_dry["applied"] is False
          and res_dry["restored"] == 1
          and res_dry["deleted"] == 1
          and len(conn_dry.cursor_obj.executed) == 0
          and conn_dry.committed is False)

    # apply rollback: восстанавливает 501 (UPDATE) и удаляет 502 (DELETE)
    conn_apply = FakeConnection()
    res_apply = rt.run_rollback(backup_jsonl=bkp_path, ids_file=ids_file, connection=conn_apply, apply=True)
    executed_sqls = [sql for sql, _ in conn_apply.cursor_obj.executed]
    executed_params = [params for _, params in conn_apply.cursor_obj.executed]
    check("rollback_translate --apply updates backed up row 501, deletes created row 502, commits",
          res_apply["applied"] is True
          and res_apply["restored"] == 1
          and res_apply["deleted"] == 1
          and conn_apply.committed is True
          and any(s.startswith("UPDATE recipe_rewrite SET") and "WHERE id = ?" in s for s in executed_sqls)
          and any(s == "DELETE FROM recipe_rewrite WHERE id IN (?)" for s in executed_sqls)
          and (502,) in executed_params)

# 3. Проверка в rewr-transl.py: ids_out_file с локалью и бэкап только при not DRY_RUN
check("rewr-transl.py formats ids_out_file with TARGET_LOCALE for translate",
      'rewrite_ids_translate_{TARGET_LOCALE}_{run_ts}.txt' in src)
check("rewr-transl.py guards create_translate_backup with not DRY_RUN",
      'if APP_MODE == "translate" and not DRY_RUN and rewrite_ids:' in src)

print(f"\nИТОГО translate_wave: {'все тесты пройдены' if not fails else f'упало {len(fails)}: {fails}'}")
sys.exit(1 if fails else 0)
