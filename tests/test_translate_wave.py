"""Тесты бэкапа, отката и SQL-контракта режима translate (r19.2, без БД и API).
Запуск: python tests/test_translate_wave.py
"""
import hashlib
import json
import re
import sys
import tempfile
from dataclasses import dataclass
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
exec(src[src.index("def build_translate_insert_sql"): src.index("def target_servings_for")], ns)

tr_sql = ns["build_translate_insert_sql"]()
update_part = tr_sql.split("ON DUPLICATE KEY UPDATE", 1)[1] if "ON DUPLICATE KEY UPDATE" in tr_sql else ""
rhs_tokens = [line.split("=", 1)[1] for line in update_part.splitlines() if "=" in line]
has_unqualified_id_rhs = any(re.search(r"(?<!\.)\bid\b", rhs) for rhs in rhs_tokens)
check("build_translate_insert_sql includes status and qualified recipe_rewrite.id in ON DUPLICATE KEY UPDATE",
      "status" in tr_sql
      and "status = VALUES(status)" in tr_sql
      and "id = LAST_INSERT_ID(recipe_rewrite.id)" in update_part
      and not has_unqualified_id_rhs)

# 1b. Порядок плейсхолдеров в build_translate_insert_sql совпадает с кортежем параметров в save_rewritten_recipe
@dataclass
class _StubRecipe:
    dish_name: str
    ingredients_list: str
    cooking_instructions: str
    servings: int = 4


ns.update({
    "hashlib": hashlib,
    "RewrittenRecipe": _StubRecipe,
    "APP_MODE": "translate",
    "TARGET_MARKET": "de",
    "TARGET_LOCALE": "de_DE",
    "TRANSLATE_STATUS": "draft",
    "TARGET_CURRENCY": "EUR",
})
conn_save = FakeConnection()
stub_data = _StubRecipe(
    dish_name="Gerösteter Blumenkohl",
    ingredients_list="500 g Blumenkohl",
    cooking_instructions="Backen.",
)
ns["save_rewritten_recipe"](conn_save, 777, stub_data, "gemini-test")
saved_sql, saved_params = conn_save.cursor_obj.executed[0]
insert_cols_m = re.search(r"INSERT INTO recipe_rewrite\s*\((.*?)\)\s*SELECT\s+(.*?)\s+FROM\s+recipe_rewrite\s+AS\s+src\s+WHERE\s+src\.id\s*=\s*\?", saved_sql, re.S)
check("build_translate_insert_sql aliases source table as src and qualifies WHERE src.id = ?",
      insert_cols_m is not None)
if insert_cols_m:
    insert_cols = [c.strip() for c in insert_cols_m.group(1).split(",")]
    select_exprs = [e.strip() for e in insert_cols_m.group(2).split(",")]
    # NOW() has no commas, so split by comma gives exact 1-to-1 column/expr correspondence
    param_cols = [col for col, expr in zip(insert_cols, select_exprs) if expr == "?"] + ["WHERE src.id"]
    expected_hash = hashlib.sha256(stub_data.cooking_instructions.encode("utf-8")).hexdigest()
    expected_param_order = [
        ("market", "de"),
        ("locale", "de_DE"),
        ("status", "draft"),
        ("dish_name_variant", "Gerösteter Blumenkohl"),
        ("ingredients_list_variant", "500 g Blumenkohl"),
        ("cooking_instructions_variant", "Backen."),
        ("instructions_hash", expected_hash),
        ("currency", "EUR"),
        ("ai_model", "gemini-test"),
        ("WHERE src.id", 777),
    ]
    check("build_translate_insert_sql placeholder order matches save_rewritten_recipe params",
          len(insert_cols) == len(select_exprs)
          and saved_sql.count("?") == len(saved_params)
          and list(zip(param_cols, saved_params)) == expected_param_order,
          f"got {list(zip(param_cols, saved_params))}")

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

# 4. r25.3: наличие и подключение новых промптов DE v1_1 / FR v5 и присутствие трёх правил
import yaml

de_prompt_path = HERE / "prompts" / "desserts_translate_prompt_de_v1_1.txt"
fr_prompt_path = HERE / "prompts" / "desserts_translate_prompt_fr_v5.txt"
check("r25: new prompt files de_v1_1 and fr_v5 exist (and old v1/v4 preserved)",
      de_prompt_path.is_file()
      and fr_prompt_path.is_file()
      and (HERE / "prompts" / "desserts_translate_prompt_de_v1.txt").is_file()
      and (HERE / "prompts" / "desserts_translate_prompt_fr_v4.txt").is_file())

de_meta = yaml.safe_load((HERE / "locales" / "de_DE.yaml").read_text(encoding="utf-8"))["meta"]
fr_meta = yaml.safe_load((HERE / "locales" / "fr_FR.yaml").read_text(encoding="utf-8"))["meta"]
check("r25: locales/de_DE.yaml and fr_FR.yaml point to de_v1_1 and fr_v5",
      de_meta["prompt_file"] == "prompts/desserts_translate_prompt_de_v1_1.txt"
      and fr_meta["prompt_file"] == "prompts/desserts_translate_prompt_fr_v5.txt")
check("r25: rewr-transl.py default PROMPT_FILE_TRANSLATE points to fr_v5",
      'os.getenv("PROMPT_FILE_TRANSLATE", "prompts/desserts_translate_prompt_fr_v5.txt")' in src)

de_txt = de_prompt_path.read_text(encoding="utf-8")
fr_txt = fr_prompt_path.read_text(encoding="utf-8")
for label, txt, pinch_word, lowcarb_bad in (
    ("de_v1_1", de_txt, "eine Prise", "kohlenhydratarm"),
    ("fr_v5", fr_txt, "une pincée", "faible en glucides"),
):
    has_vague = all(k in txt for k in ("a pinch", "a dash", "a splash", "a handful")) and pinch_word in txt
    has_lowcarb = "Low-Carb" in txt and "Keto" in txt and lowcarb_bad in txt
    has_recipe = "Recipe" in txt and "Keto-Nutella" in txt
    check(f"r25: {label} contains rules (a) vague-no-1, (b) Low-Carb/Keto, (c) drop Recipe",
          has_vague and has_lowcarb and has_recipe)

print(f"\nИТОГО translate_wave: {'все тесты пройдены' if not fails else f'упало {len(fails)}: {fails}'}")
sys.exit(1 if fails else 0)
