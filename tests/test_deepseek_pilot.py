"""Тесты выбора провайдера, клиента DeepSeek, журнала usage.jsonl, кэша и режима -Pilot (без сети и БД).
Запуск: python tests/test_deepseek_pilot.py
"""

from __future__ import annotations

import csv
import importlib.util
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tools"))

import deepseek_client as dc  # noqa: E402
import hub_usage_ledger as hul  # noqa: E402
import pilot_compare as pc  # noqa: E402
import pilot_helper as ph  # noqa: E402
import wave_helper as wh  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("OK   " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def _load_rewr_transl():
    spec = importlib.util.spec_from_file_location("rewr_transl_mod", HERE / "rewr-transl.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _FakeHttpResp:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _FakeSession:
    def __init__(self, responses: list[_FakeHttpResp | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    def post(self, url: str, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


with tempfile.TemporaryDirectory() as tmp:
    tmp_path = Path(tmp)

    # 1. Выбор провайдера и -Pilot в wave_helper
    env_gem = wh.build_wave_env(ids=[5692, 5824])
    check("wave_helper default provider is gemini", env_gem.get("LLM_PROVIDER") == "gemini")
    check("wave_helper default has no PILOT_MODE", "PILOT_MODE" not in env_gem)

    env_ds = wh.build_wave_env(ids=[5692, 5824], provider="deepseek", pilot=True)
    check("wave_helper deepseek + pilot sets env", env_ds.get("LLM_PROVIDER") == "deepseek" and env_ds.get("PILOT_MODE") == "1")

    bad_prov = False
    try:
        wh.build_wave_env(ids=[5692], provider="openai")
    except ValueError:
        bad_prov = True
    check("wave_helper rejects unknown provider", bad_prov)

    check("wave_signature differs by provider", wh.wave_signature(env_gem) != wh.wave_signature(wh.build_wave_env(ids=[5692, 5824], provider="deepseek")))
    check("wave_signature differs by pilot", wh.wave_signature(env_ds) != wh.wave_signature(wh.build_wave_env(ids=[5692, 5824], provider="deepseek", pilot=False)))

    # 2. Клиент DeepSeek (мок session.post) и сокрытие ключа
    secret_key = "sk-secret-test-key-9999"
    fake_payload = {
        "choices": [
            {
                "message": {
                    "content": '```json\n{"results":[{"rewrite_row_id":5692,"dish_name":"Keto Egg Bake","servings":4,"ingredients_list":"4 large eggs","cooking_instructions":"Bake eggs."}]}\n```'
                }
            }
        ],
        "usage": {
            "prompt_tokens": 1000,
            "prompt_cache_hit_tokens": 400,
            "prompt_cache_miss_tokens": 600,
            "completion_tokens": 200,
            "total_tokens": 1200,
            "completion_tokens_details": {"reasoning_tokens": 0},
        },
    }
    sess_ok = _FakeSession([_FakeHttpResp(200, fake_payload)])
    client_ok = dc.DeepSeekClient(api_key=secret_key, session=sess_ok)
    resp_ok = client_ok.generate("System prompt", "User prompt")
    sent = sess_ok.calls[0]
    check(
        "DeepSeek request uses /chat/completions, non-thinking, json_object, temperature=0",
        sent["url"] == "https://api.deepseek.com/chat/completions"
        and sent["json"]["model"] == "deepseek-flash"
        and sent["json"]["thinking"] == {"type": "disabled"}
        and sent["json"]["response_format"] == {"type": "json_object"}
        and sent["json"]["temperature"] == 0.0,
    )
    check("DeepSeek strips code fence and parses usage", resp_ok.text.startswith("{") and resp_ok.deepseek_usage.prompt_cache_hit_tokens == 400)

    sess_err = _FakeSession([RuntimeError(f"Connection failed with {secret_key}")])
    client_err = dc.DeepSeekClient(api_key=secret_key, session=sess_err)
    err_msg = ""
    try:
        client_err.generate("Sys", "Usr")
    except dc.DeepSeekAPIError as exc:
        err_msg = str(exc)
    check("DeepSeek error message does not leak API key", secret_key not in err_msg and "RuntimeError" in err_msg)

    # 3. Пик/вне пика и журнал usage.jsonl (provider=deepseek, квота Gemini не трогается)
    check("is_peak_utc Mon 02:00 UTC is peak", hul.get_pricing_period(datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)) == "peak")
    check("is_peak_utc Mon 04:00 UTC is off_peak", hul.get_pricing_period(datetime(2026, 12, 14, 4, 0, tzinfo=timezone.utc)) == "off_peak")
    check("is_peak_utc Sat 02:00 UTC is off_peak", hul.get_pricing_period(datetime(2026, 12, 19, 2, 0, tzinfo=timezone.utc)) == "off_peak")

    rt = _load_rewr_transl()
    ledger_path = tmp_path / "usage.jsonl"
    quota_path = tmp_path / "quota_state.json"
    quota_path.write_text(
        json.dumps({
            "monthly_limit_usd": 10.0,
            "billing_floor_usd": 2.0,
            "billing_floor_at": "2026-12-01T00:00:00Z",
        }),
        encoding="utf-8",
    )

    # Кэш разделён по провайдеру и модели
    h_gem = rt.generate_run_hash("prompt", "gemini-3.8-flash", "4/8/3", provider="gemini")
    h_ds = rt.generate_run_hash("prompt", "deepseek-flash", "4/8/3", provider="deepseek")
    cf_gem = rt.build_cache_file(tmp_path, "r3_5692", h_gem, "fp1234", provider="gemini", model="gemini-3.8-flash")
    cf_ds = rt.build_cache_file(tmp_path, "r3_5692", h_ds, "fp1234", provider="deepseek", model="deepseek-flash")
    check(
        "cache files separated by provider and model",
        cf_gem != cf_ds and "deepseek" in cf_ds.name and "deepseek-flash" in cf_ds.name,
    )

    tracker = rt.SessionCostTracker()
    tracker.USAGE_LOG = tmp_path / "api_usage.csv"
    tracker.hub_ledger_path = ledger_path
    tracker.hub_quota_path = quota_path
    tracker.set_run_context(
        "main",
        rt.api_key_fingerprint(secret_key),
        h_ds,
        "adapt",
        True,
        "20261217_120000",
        thinking_level="off",
        provider="deepseek",
    )
    ds_cost = tracker.add_deepseek_usage(
        resp_ok.deepseek_usage,
        "deepseek-flash",
        recipe_ids=[5692],
        batch_no=1,
        elapsed_seconds=1.2,
        now=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),  # Mon 12:00 UTC -> off_peak
    )
    ev = json.loads(ledger_path.read_text(encoding="utf-8").splitlines()[0])
    check(
        "usage.jsonl event has provider=deepseek, model=deepseek-flash, pricing_period=off_peak, consumer=rewrite, stage=rewrite/adapt",
        ev["provider"] == "deepseek"
        and ev["model"] == "deepseek-flash"
        and ev["pricing_period"] == "off_peak"
        and ev["consumer"] == "rewrite"
        and ev["stage"] == "rewrite/adapt"
        and ds_cost > 0,
    )
    check("secret key not in usage.jsonl or api_usage.csv", secret_key not in ledger_path.read_text(encoding="utf-8") and secret_key not in tracker.USAGE_LOG.read_text(encoding="utf-8"))

    rem_after_ds = hul.calculate_remaining_quota_usd(quota_state_path=quota_path, ledger_path=ledger_path)
    check("DeepSeek usage does not reduce Gemini remaining quota", rem_after_ds == 8.0)
    check("check_wave_quota skips quota check for deepseek", rt.check_wave_quota(50, "deepseek-flash", tracker=tracker, provider="deepseek") is True)

    # 4. Отсутствие записи в БД в -Pilot (при DRY_RUN=0) и генерация файлов пилота
    pilot_out_dir = tmp_path / "pilot_run"
    db_writes: list[str] = []

    class _FakeCursor:
        def __init__(self) -> None:
            self._rows: list[dict] = []

        def execute(self, sql: str, params=()) -> None:
            low = sql.strip().lower()
            if not low.startswith("select"):
                db_writes.append(sql)
                raise AssertionError(f"Запрещённый SQL в режиме Pilot: {sql}")
            if "calories_per_person" in low:
                self._rows = [{
                    "id": 5692,
                    "calories_per_person": 320,
                    "proteins_per_person": 22,
                    "fats_per_person": 24,
                    "carbohydrates_per_person": 4,
                    "netcarbs_per_person": 3,
                }]
            else:
                self._rows = [{
                    "recipe_id": 5692,
                    "dish_name": "Keto Egg Bake",
                    "ingredients_list": "4 large eggs\n1 tbsp butter",
                    "cooking_instructions": "Whisk eggs.\n\nBake in buttered dish.",
                    "serves": 4,
                    "prep_time_minutes": 5,
                    "cook_time_minutes": 20,
                    "dish_type": "main_dish",
                }]

        def fetchall(self):
            return self._rows

        def close(self) -> None:
            pass

    class _FakeConn:
        def cursor(self, dictionary: bool = False):
            return _FakeCursor()

        def commit(self) -> None:
            db_writes.append("COMMIT")
            raise AssertionError("commit() запрещён в режиме Pilot")

        def rollback(self) -> None:
            pass

        def close(self) -> None:
            pass

    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_text("Rewrite recipe.", encoding="utf-8")
    pilot_cache = tmp_path / "pilot_cache"
    pilot_cache.mkdir()

    fake_ds_resp = dc.DeepSeekResponse(
        text=json.dumps({
            "results": [{
                "rewrite_row_id": 5692,
                "dish_name": "Savory Keto Egg Bake",
                "servings": 4,
                "ingredients_list": "4 large eggs\n1 tbsp unsalted butter",
                "cooking_instructions": "Whisk the eggs until smooth.\n\nBake in a buttered dish until set.",
            }]
        }),
        deepseek_usage=resp_ok.deepseek_usage,
    )

    with (
        patch.dict(os.environ, {"DEEPSEEK_API_KEY": secret_key}, clear=False),
        patch.object(rt, "APP_MODE", "adapt"),
        patch.object(rt, "DRY_RUN", False),
        patch.object(rt, "PILOT_MODE", True),
        patch.object(rt, "PILOT_DIR_RAW", str(pilot_out_dir)),
        patch.object(rt, "LLM_PROVIDER", "deepseek"),
        patch.object(rt, "ACTIVE_MODEL", "deepseek-flash"),
        patch.object(rt, "ADAPT_IDS_RAW", "5692"),
        patch.object(rt, "ADAPT_EXCLUDE_IDS_RAW", ""),
        patch.object(rt, "ADAPT_LIMIT", 1),
        patch.object(rt, "ADAPT_FORCE", False),
        patch.object(rt, "SYSTEM_INSTRUCTION_FILE", prompt_file),
        patch.object(rt, "CACHE_DIR", pilot_cache),
        patch.object(rt, "CSV_LOG_FILE", tmp_path / "pilot_log.csv"),
        patch.object(rt, "IDS_OUT_DIR", tmp_path),
        patch.object(rt, "get_db_connection", return_value=_FakeConn()),
        patch.object(rt, "DeepSeekClient", return_value=SimpleNamespace(generate=lambda *a, **kw: fake_ds_resp)),
    ):
        rt.SESSION_TRACKER.hub_ledger_path = ledger_path
        rt.SESSION_TRACKER.hub_quota_path = quota_path
        rc = rt.main()

    check("Pilot mode exits 0 without DB writes or commit", rc == 0 and not db_writes)
    check(
        "Pilot writes <provider>/<id>.json and compare.csv",
        (pilot_out_dir / "deepseek" / "5692.json").is_file() and (pilot_out_dir / "compare.csv").is_file(),
    )

    # 5. Скрипт сравнения pilot_compare.py
    gemini_rec = ph.build_pilot_record(
        recipe_id=5692,
        provider="gemini",
        model="gemini-3.8-flash",
        accepted=True,
        input_tokens=900,
        output_tokens=180,
        total_tokens=1080,
        cost_usd=0.00135,
        dish_name="Baked Keto Eggs",
        ingredients_list="4 large eggs\n1 tbsp butter",
        cooking_instructions="Whisk.\n\nBake.",
        db_row={"calories_per_person": 320, "proteins_per_person": 22, "fats_per_person": 24, "carbohydrates_per_person": 4, "netcarbs_per_person": 3},
    )
    ph.write_pilot_outputs(pilot_out_dir, "gemini", [gemini_rec])
    review_md = pc.compare_pilot_files([pilot_out_dir / "compare.csv"])
    md_text = review_md.read_text(encoding="utf-8")
    check(
        "pilot_compare generates review10.md with both providers and cost per accepted",
        review_md.is_file() and "deepseek" in md_text and "gemini" in md_text and "5692" in md_text and "Стоимость / принятый" in md_text,
    )

if fails:
    print(f"\nFAILED ({len(fails)}): {fails}")
    sys.exit(1)
print("\nALL CHECKS PASSED")
