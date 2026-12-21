"""Тесты записи вызовов Gemini в общий реестр _hub\\api_usage\\usage.jsonl (без БД и API).

Запуск: python tests/test_hub_ledger.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import sys
import tempfile
import time
import unittest
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.hub_usage_ledger import (  # noqa: E402
    DEFAULT_HUB_PRICING_PATH,
    DEFAULT_HUB_USAGE_LEDGER,
    SCHEMA_VERSION,
    append_usage_event,
    build_usage_event,
    calculate_remaining_quota_usd,
    clear_pricing_cache,
    estimate_prompt_cost_usd,
    estimate_wave_cost_usd,
    extract_error_info,
    get_model_pricing,
    resolve_hub_ledger_path,
    resolve_hub_pricing_path,
)
from tools import wave_helper as wh  # noqa: E402

SCRIPT = ROOT / "rewr-transl.py"
SRC = SCRIPT.read_text(encoding="utf-8")

REQUIRED_FIELDS = {
    "schema_version",
    "event_id",
    "attempt_id",
    "status",
    "timestamp",
    "run_id",
    "consumer",
    "provider",
    "stage",
    "batch_no",
    "model",
    "thinking_level",
    "input_tokens",
    "billable_input_tokens",
    "cached_content_tokens",
    "tool_use_prompt_tokens",
    "answer_tokens",
    "thinking_tokens",
    "billable_output_tokens",
    "total_tokens",
    "estimated_cost_usd",
    "cost_usd_tokens",
    "cost_usd_grounding",
    "pricing_known",
    "pricing_source",
    "pricing_valid_until",
    "pricing_period",
    "recipe_ids",
    "elapsed_seconds",
    "prompts",
    "grounding_queries",
    "webSearchQueries",
    "http_status",
    "error_code",
    "response_received",
    "account",
    "key_fp",
}


class _ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _load_tracker_and_retries(logger: logging.Logger) -> dict[str, Any]:
    ns: dict[str, Any] = {
        "Any": Any,
        "Sequence": Sequence,
        "csv": csv,
        "hashlib": hashlib,
        "logging": logging,
        "Path": Path,
        "datetime": datetime,
        "time": time,
        "BASE_DIR": ROOT,
        "GEMINI_MODEL": "gemini-3.8-flash",
        "GEMINI_ACCOUNT_LABEL": "main",
        "THINKING_LEVEL": "low",
        "APP_MODE": "translate",
        "DRY_RUN": False,
        "LOGGER": logger,
        "get_model_pricing": get_model_pricing,
        "append_usage_event": append_usage_event,
        "build_usage_event": build_usage_event,
        "calculate_remaining_quota_usd": calculate_remaining_quota_usd,
        "estimate_prompt_cost_usd": estimate_prompt_cost_usd,
        "estimate_wave_cost_usd": estimate_wave_cost_usd,
        "extract_error_info": extract_error_info,
    }
    exec(SRC[SRC.index("def api_key_fingerprint"): SRC.index("SESSION_TRACKER =")], ns)
    exec(SRC[SRC.index("def check_cost_limit"): SRC.index("def main()")], ns)
    return ns


class _FakeApiError(Exception):
    def __init__(self, code: int, status: str, message: str) -> None:
        super().__init__(f"{code} {status}: {message}")
        self.code = code
        self.status = status


class TestHubUsageLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.logger = logging.getLogger(f"test_hub_ledger.{self._testMethodName}")
        self.logger.handlers.clear()
        self.logger.setLevel(logging.DEBUG)
        self.logger.propagate = False
        self.handler = _ListHandler()
        self.logger.addHandler(self.handler)
        self.ns = _load_tracker_and_retries(self.logger)
        self._old_env = os.environ.get("HUB_USAGE_LEDGER")
        self._old_pricing_env = os.environ.get("HUB_PRICING_PATH")
        self._pricing_tmpdir = tempfile.TemporaryDirectory()
        self._fixture_pricing_path = Path(self._pricing_tmpdir.name) / "pricing.json"
        self._fixture_pricing_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "models": {
                        "gemini-3.8-flash": {
                            "input_usd_per_1m": 0.75,
                            "output_usd_per_1m": 3.75,
                            "cached_input_usd_per_1m": 0.075,
                        },
                        "gemini-3.6-flash": {
                            "input_usd_per_1m": 0.75,
                            "output_usd_per_1m": 3.75,
                            "cached_input_usd_per_1m": 0.075,
                        },
                        "default": {
                            "input_usd_per_1m": 0.75,
                            "output_usd_per_1m": 3.75,
                            "cached_input_usd_per_1m": 0.075,
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        os.environ["HUB_PRICING_PATH"] = str(self._fixture_pricing_path)
        clear_pricing_cache()

    def tearDown(self) -> None:
        if self._old_env is None:
            os.environ.pop("HUB_USAGE_LEDGER", None)
        else:
            os.environ["HUB_USAGE_LEDGER"] = self._old_env
        if self._old_pricing_env is None:
            os.environ.pop("HUB_PRICING_PATH", None)
        else:
            os.environ["HUB_PRICING_PATH"] = self._old_pricing_env
        clear_pricing_cache()
        self._pricing_tmpdir.cleanup()

    def test_env_path_resolution(self) -> None:
        os.environ.pop("HUB_USAGE_LEDGER", None)
        self.assertEqual(resolve_hub_ledger_path(), Path(DEFAULT_HUB_USAGE_LEDGER))
        os.environ["HUB_USAGE_LEDGER"] = r"C:\Temp\custom_usage.jsonl"
        self.assertEqual(resolve_hub_ledger_path(), Path(r"C:\Temp\custom_usage.jsonl"))
        os.environ["HUB_USAGE_LEDGER"] = ""
        self.assertIsNone(resolve_hub_ledger_path())

    def test_success_event_schema_types_and_no_secret(self) -> None:
        fake_key = "AIzaSySecretHubLedgerUnitTestKey987654"
        expected_fp = self.ns["api_key_fingerprint"](fake_key)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger_path = tmp_path / "usage.jsonl"
            csv_path = tmp_path / "api_usage.csv"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = csv_path
            tracker.set_run_context(
                "main",
                expected_fp,
                "abcd1234",
                "translate",
                False,
                "20261206_120000",
                thinking_level="low",
            )

            usage_meta = SimpleNamespace(
                prompt_token_count=2000,
                cached_content_token_count=200,
                candidates_token_count=400,
                thoughts_token_count=150,
                tool_use_prompt_token_count=0,
                total_token_count=2550,
            )
            cost = tracker.add_usage(
                usage_meta,
                "gemini-3.8-flash",
                recipe_ids=[1239, 1240],
                batch_no=3,
                elapsed_seconds=1.2346,
            )
            self.assertGreater(cost, 0.0)
            self.assertTrue(csv_path.is_file())
            self.assertTrue(ledger_path.is_file())

            raw_bytes = ledger_path.read_bytes()
            self.assertNotIn(b"\r\n", raw_bytes)
            self.assertTrue(raw_bytes.endswith(b"\n"))

            raw_text = raw_bytes.decode("utf-8")
            self.assertNotIn(fake_key, raw_text)
            self.assertNotIn(fake_key, csv_path.read_text(encoding="utf-8-sig"))

            lines = raw_text.splitlines()
            self.assertEqual(len(lines), 1)
            ev = json.loads(lines[0])

            self.assertEqual(set(ev.keys()), REQUIRED_FIELDS)
            self.assertEqual(ev["schema_version"], SCHEMA_VERSION)
            self.assertEqual(uuid.UUID(ev["event_id"]).version, 4)
            ts = datetime.fromisoformat(ev["timestamp"])
            self.assertIsNotNone(ts.tzinfo)
            self.assertEqual(ts.utcoffset().total_seconds(), 0)
            self.assertEqual(ev["run_id"], "20261206_120000")
            self.assertEqual(ev["consumer"], "rewrite")
            self.assertIsInstance(ev["provider"], str)
            self.assertEqual(ev["provider"], "gemini")
            self.assertEqual(ev["stage"], "rewrite/translate")
            self.assertEqual(ev["batch_no"], 3)
            self.assertEqual(ev["model"], "gemini-3.8-flash")
            self.assertEqual(ev["thinking_level"], "low")
            self.assertEqual(ev["input_tokens"], 2000)
            self.assertEqual(ev["cached_content_tokens"], 200)
            self.assertEqual(ev["billable_input_tokens"], 1800)
            self.assertEqual(ev["tool_use_prompt_tokens"], 0)
            self.assertEqual(ev["answer_tokens"], 400)
            self.assertEqual(ev["thinking_tokens"], 150)
            self.assertEqual(ev["billable_output_tokens"], 550)
            self.assertEqual(ev["total_tokens"], 2550)
            self.assertIsInstance(ev["estimated_cost_usd"], float)
            self.assertEqual(ev["cost_usd_tokens"], ev["estimated_cost_usd"])
            self.assertIsNone(ev["cost_usd_grounding"])
            self.assertIs(ev["pricing_known"], True)
            self.assertEqual(ev["pricing_source"], "pricing.json")
            self.assertIsNone(ev["pricing_valid_until"])
            self.assertAlmostEqual(ev["estimated_cost_usd"], 0.003427, places=6)
            self.assertEqual(ev["pricing_period"], "standard")
            self.assertEqual(ev["recipe_ids"], [1239, 1240])
            self.assertTrue(all(isinstance(x, int) for x in ev["recipe_ids"]))
            self.assertEqual(ev["elapsed_seconds"], 1.235)
            self.assertEqual(ev["prompts"], 1)
            self.assertEqual(ev["grounding_queries"], 0)
            self.assertEqual(ev["http_status"], 200)
            self.assertIsNone(ev["error_code"])
            self.assertIs(ev["response_received"], True)
            self.assertEqual(ev["status"], "ok")
            self.assertEqual(uuid.UUID(ev["attempt_id"]).version, 4)
            self.assertEqual(ev["webSearchQueries"], [])
            self.assertEqual(ev["account"], "main")
            self.assertEqual(ev["key_fp"], expected_fp)

    def test_unknown_model_marks_pricing_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger_path = tmp_path / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "12345678", "hash0001", "adapt", True, "20261206_120100")

            usage_meta = SimpleNamespace(
                prompt_token_count=100,
                cached_content_token_count=0,
                candidates_token_count=50,
                thoughts_token_count=0,
                tool_use_prompt_token_count=0,
                total_token_count=150,
            )
            tracker.add_usage(usage_meta, "gemini-unknown-x", recipe_ids=[42], batch_no=1)

            ev = json.loads(ledger_path.read_text(encoding="utf-8").strip())
            self.assertIs(ev["pricing_known"], False)
            self.assertIsNone(ev["estimated_cost_usd"])
            self.assertIsNone(ev["cost_usd_tokens"])
            self.assertIsNone(ev["pricing_source"])
            self.assertEqual(ev["stage"], "rewrite/adapt")

    def test_failed_429_and_503_recorded_with_zero_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger_path = tmp_path / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "33f602dc", "hash0002", "translate", False, "20261206_120500")

            rows = [{"rewrite_row_id": 8625, "recipe_id": 100}, {"rewrite_row_id": 8674, "recipe_id": 101}]

            def fail_429(_pt: str) -> Any:
                raise _FakeApiError(429, "RESOURCE_EXHAUSTED", "Your project has reached its monthly spending cap.")

            with self.assertRaises(self.ns["SpendingCapExhaustedError"]):
                self.ns["call_api_with_retries"](
                    fail_429,
                    rows,
                    lambda rs: "SECRET_PROMPT_TEXT_DO_NOT_LOG",
                    retries=2,
                    backoff=[0.0],
                    split_on_fail=True,
                    tracker=tracker,
                    sleep_fn=lambda _: None,
                    logger=self.logger,
                    batch_no=4,
                    model_name="gemini-3.8-flash",
                )

            # Also verify 402 and 503 directly
            tracker.record_failed_call(
                "gemini-3.8-flash",
                RuntimeError("402 PAYMENT_REQUIRED: billing disabled"),
                recipe_ids=[9001],
                batch_no=5,
                elapsed_seconds=0.45,
            )
            tracker.record_failed_call(
                "gemini-3.8-flash",
                RuntimeError("503 UNAVAILABLE: backend overloaded"),
                recipe_ids=[9002],
                batch_no=6,
                elapsed_seconds=0.91,
            )

            raw = ledger_path.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_PROMPT_TEXT_DO_NOT_LOG", raw)
            events = [json.loads(line) for line in raw.splitlines() if line.strip()]
            self.assertEqual(len(events), 4)

            ev_attempt, ev429, ev402, ev503 = events
            self.assertEqual(ev_attempt["status"], "attempt")
            self.assertEqual(ev_attempt["attempt_id"], ev429["attempt_id"])
            self.assertEqual(ev429["status"], "spend_cap_reached")
            self.assertEqual(ev429["http_status"], 429)
            self.assertEqual(ev429["error_code"], "RESOURCE_EXHAUSTED")
            self.assertIs(ev429["response_received"], False)
            self.assertEqual(ev429["batch_no"], 4)
            self.assertEqual(ev429["recipe_ids"], [8625, 8674])
            self.assertIsInstance(ev429["elapsed_seconds"], float)
            for tok_field in (
                "input_tokens",
                "billable_input_tokens",
                "cached_content_tokens",
                "tool_use_prompt_tokens",
                "answer_tokens",
                "thinking_tokens",
                "billable_output_tokens",
                "total_tokens",
            ):
                self.assertEqual(ev429[tok_field], 0, f"{tok_field} must be 0 on failed call")

            self.assertEqual(ev402["status"], "error")
            self.assertEqual(ev402["http_status"], 402)
            self.assertEqual(ev402["error_code"], "PAYMENT_REQUIRED")
            self.assertIs(ev402["response_received"], False)

            self.assertEqual(ev503["status"], "error")
            self.assertEqual(ev503["http_status"], 503)
            self.assertEqual(ev503["error_code"], "UNAVAILABLE")
            self.assertIs(ev503["response_received"], False)

    def test_unavailable_path_logs_warning_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            blocker_file = tmp_path / "not_a_directory"
            blocker_file.write_text("x", encoding="utf-8")
            bad_ledger = blocker_file / "nested" / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(bad_ledger)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "33f602dc", "hash0003", "adapt", True, "20261206_121000")

            usage_meta = SimpleNamespace(
                prompt_token_count=500,
                cached_content_token_count=0,
                candidates_token_count=100,
                thoughts_token_count=0,
                tool_use_prompt_token_count=0,
                total_token_count=600,
            )
            cost = tracker.add_usage(usage_meta, "gemini-3.8-flash", recipe_ids=[101], batch_no=1)
            self.assertGreater(cost, 0.0)
            self.assertTrue(tracker.USAGE_LOG.is_file())

            warnings = [r for r in self.handler.records if r.levelno == logging.WARNING]
            self.assertTrue(
                any("общий реестр" in r.getMessage() for r in warnings),
                f"Ожидался WARNING о недоступности реестра, получено: {[r.getMessage() for r in warnings]}",
            )

    def test_attempt_and_ok_on_successful_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger_path = tmp_path / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "33f602dc", "hash_ok", "adapt", True, "20261208_080000")

            rows = [{"rewrite_row_id": 101, "recipe_id": 101}]
            resp_obj = SimpleNamespace(
                usage_metadata=SimpleNamespace(
                    prompt_token_count=1200,
                    cached_content_token_count=0,
                    candidates_token_count=300,
                    thoughts_token_count=50,
                    tool_use_prompt_token_count=0,
                    total_token_count=1550,
                )
            )

            responses = self.ns["call_api_with_retries"](
                lambda _pt: resp_obj,
                rows,
                lambda _rs: "A" * 800,
                retries=1,
                backoff=[0.0],
                split_on_fail=False,
                tracker=tracker,
                sleep_fn=lambda _: None,
                logger=self.logger,
                batch_no=1,
                model_name="gemini-3.8-flash",
            )
            self.assertEqual(len(responses), 1)
            req_ids, got_resp = responses[0]
            tracker.add_usage(
                got_resp.usage_metadata,
                "gemini-3.8-flash",
                recipe_ids=req_ids,
                batch_no=1,
                attempt_id=tracker.pop_response_attempt(got_resp),
            )

            events = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(events), 2)
            ev_att, ev_ok = events
            self.assertEqual(ev_att["status"], "attempt")
            self.assertEqual(ev_ok["status"], "ok")
            self.assertEqual(ev_att["attempt_id"], ev_ok["attempt_id"])
            self.assertEqual(uuid.UUID(ev_att["attempt_id"]).version, 4)
            self.assertEqual(ev_att["total_tokens"], 0)
            self.assertGreater(ev_att["estimated_cost_usd"], 0.0)
            self.assertEqual(ev_ok["total_tokens"], 1550)
            self.assertEqual(ev_ok["webSearchQueries"], [])

    def test_attempt_and_error_with_retry_new_attempt_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger_path = tmp_path / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "33f602dc", "hash_err", "translate", False, "20261208_080100")

            rows = [{"rewrite_row_id": 201, "recipe_id": 201}]
            calls = {"n": 0}

            def fail_rate_limit(_pt: str) -> Any:
                calls["n"] += 1
                raise _FakeApiError(429, "RESOURCE_EXHAUSTED", "Rate limit exceeded (RPM), try again")

            with self.assertRaises(_FakeApiError):
                self.ns["call_api_with_retries"](
                    fail_rate_limit,
                    rows,
                    lambda _rs: "Prompt text " * 40,
                    retries=1,
                    backoff=[0.0],
                    split_on_fail=False,
                    tracker=tracker,
                    sleep_fn=lambda _: None,
                    logger=self.logger,
                    batch_no=2,
                    model_name="gemini-3.8-flash",
                )

            self.assertEqual(calls["n"], 2)
            events = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(events), 4)
            att1, err1, att2, err2 = events
            self.assertEqual(att1["status"], "attempt")
            self.assertEqual(err1["status"], "error")
            self.assertEqual(att1["attempt_id"], err1["attempt_id"])
            self.assertEqual(att2["status"], "attempt")
            self.assertEqual(err2["status"], "error")
            self.assertEqual(att2["attempt_id"], err2["attempt_id"])
            self.assertNotEqual(att1["attempt_id"], att2["attempt_id"])

    def test_spend_cap_reached_stops_without_retries_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger_path = tmp_path / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "33f602dc", "hash_cap", "adapt", False, "20261208_080200")

            rows = [{"rewrite_row_id": 301, "recipe_id": 301}, {"rewrite_row_id": 302, "recipe_id": 302}]
            calls = {"n": 0}

            def fail_spend_cap(_pt: str) -> Any:
                calls["n"] += 1
                raise _FakeApiError(429, "SPEND_CAP_REACHED", "Monthly spending cap reached")

            with self.assertRaises(self.ns["SpendingCapExhaustedError"]):
                self.ns["call_api_with_retries"](
                    fail_spend_cap,
                    rows,
                    lambda _rs: "Prompt " * 50,
                    retries=3,
                    backoff=[0.0],
                    split_on_fail=True,
                    tracker=tracker,
                    sleep_fn=lambda _: None,
                    logger=self.logger,
                    batch_no=1,
                    model_name="gemini-3.8-flash",
                )

            self.assertEqual(calls["n"], 1)
            events = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(events), 2)
            att, cap = events
            self.assertEqual(att["status"], "attempt")
            self.assertEqual(cap["status"], "spend_cap_reached")
            self.assertEqual(att["attempt_id"], cap["attempt_id"])
            self.assertEqual(cap["http_status"], 429)
            self.assertEqual(cap["error_code"], "SPEND_CAP_REACHED")

            run_log = tmp_path / "run.log"
            run_log.write_text(
                "2026-12-08 08:02:01 | ERROR | Достигнут месячный лимит Gemini, запуск остановлен.\n"
                "2026-12-08 08:02:01 | ERROR | Остановка волны: причина=Достигнут месячный лимит Gemini, запуск остановлен | обработано=0 | осталось=2\n",
                encoding="utf-8",
            )
            summary_path = tmp_path / "summary.md"
            wh.write_wave_summary(summary_path, run_log, {"APP_MODE": "adapt", "DRY_RUN": "0"}, 2, "20261208_080200")
            summary_text = summary_path.read_text(encoding="utf-8")
            self.assertIn("Достигнут месячный лимит Gemini, запуск остановлен", summary_text)

    def test_quota_balance_calculation_from_fixtures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            quota_path = tmp_path / "quota_state.json"
            ledger_path = tmp_path / "usage.jsonl"

            quota_path.write_text(
                json.dumps(
                    {
                        "monthly_limit_usd": 11.0,
                        "billing_floor_usd": 9.47,
                        "billing_floor_at": "2026-12-07T08:00:00+00:00",
                    }
                ),
                encoding="utf-8",
            )
            events = [
                # До billing_floor_at — не учитывается
                {"timestamp": "2026-12-07T07:59:59+00:00", "status": "ok", "attempt_id": "old", "estimated_cost_usd": 0.5},
                # Пара attempt + ok после floor — учитывается только ok (0.015), без двойного счёта
                {"timestamp": "2026-12-07T08:05:00+00:00", "status": "attempt", "attempt_id": "a1", "estimated_cost_usd": 0.01},
                {"timestamp": "2026-12-07T08:05:05+00:00", "status": "ok", "attempt_id": "a1", "estimated_cost_usd": 0.015},
                # Висячий attempt без итога — учитывается по оценке (0.005)
                {"timestamp": "2026-12-07T08:10:00+00:00", "status": "attempt", "attempt_id": "a2", "estimated_cost_usd": 0.005},
                # Старая запись без attempt_id после floor — учитывается (0.01)
                {"timestamp": "2026-12-07T08:15:00+00:00", "status": "ok", "estimated_cost_usd": 0.01},
            ]
            ledger_path.write_text(
                "\n".join(json.dumps(e) for e in events) + "\n",
                encoding="utf-8",
            )

            rem = calculate_remaining_quota_usd(quota_path, ledger_path, logger=self.logger)
            self.assertAlmostEqual(rem, 11.0 - 9.47 - 0.03, places=6)

            tracker = self.ns["SessionCostTracker"]()
            tracker.hub_quota_path = quota_path
            tracker.hub_ledger_path = ledger_path
            # 1000 рецептов -> оценка ~$2.625 > остаток $1.50
            self.assertFalse(
                self.ns["check_wave_quota"](
                    1000, "gemini-3.8-flash", ignore_quota=False, tracker=tracker, logger=self.logger
                )
            )
            err_msgs = [r.getMessage() for r in self.handler.records if r.levelno == logging.ERROR]
            self.assertTrue(
                any("передайте -IgnoreQuota для принудительного запуска" in m for m in err_msgs),
                f"Ожидалось сообщение с -IgnoreQuota, получено: {err_msgs}",
            )
            self.assertTrue(
                self.ns["check_wave_quota"](
                    1000, "gemini-3.8-flash", ignore_quota=True, tracker=tracker, logger=self.logger
                )
            )
            info_msgs = [r.getMessage() for r in self.handler.records if r.levelno == logging.INFO]
            self.assertTrue(any("Остаток лимита Gemini:" in m and "оценка волны:" in m for m in info_msgs))
            warn_msgs = [r.getMessage() for r in self.handler.records if r.levelno == logging.WARNING]
            self.assertTrue(any("WAVE_IGNORE_QUOTA=1" in m for m in warn_msgs))

    def test_adapt_force_does_not_bypass_quota_while_ignore_quota_does(self) -> None:
        env_force = wh.build_wave_env(ids=[101], force=True)
        self.assertEqual(env_force["ADAPT_FORCE"], "1")
        self.assertNotIn("WAVE_FORCE", env_force)
        self.assertNotIn("WAVE_IGNORE_QUOTA", env_force)

        env_ignore = wh.build_wave_env(ids=[101], ignore_quota=True)
        self.assertEqual(env_ignore["WAVE_IGNORE_QUOTA"], "1")

        # Проверяем, что в main() ADAPT_FORCE=1 без WAVE_IGNORE_QUOTA не отменяет стоп по квоте (код 2)
        self.assertNotIn("WAVE_FORCE", SRC)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            quota_path = tmp_path / "quota_state.json"
            ledger_path = tmp_path / "usage.jsonl"
            quota_path.write_text(
                json.dumps(
                    {
                        "monthly_limit_usd": 10.0,
                        "billing_floor_usd": 9.99,
                        "billing_floor_at": "2026-12-07T08:00:00+00:00",
                    }
                ),
                encoding="utf-8",
            )
            ledger_path.write_text("", encoding="utf-8")

            tracker = self.ns["SessionCostTracker"]()
            tracker.hub_quota_path = quota_path
            tracker.hub_ledger_path = ledger_path

            old_ignore = os.environ.pop("WAVE_IGNORE_QUOTA", None)
            try:
                # Имитация логики main(): ADAPT_FORCE=1, но WAVE_IGNORE_QUOTA не задан -> код 2
                ignore_flag = os.getenv("WAVE_IGNORE_QUOTA", "0").strip().lower() in ("1", "true", "yes")
                allowed = self.ns["check_wave_quota"](
                    100, "gemini-3.8-flash", ignore_quota=ignore_flag, tracker=tracker, logger=self.logger
                )
                exit_code = 0 if allowed else 2
                self.assertEqual(exit_code, 2)

                # С WAVE_IGNORE_QUOTA=1 -> проходит с WARNING в логе
                os.environ["WAVE_IGNORE_QUOTA"] = "1"
                ignore_flag_on = os.getenv("WAVE_IGNORE_QUOTA", "0").strip().lower() in ("1", "true", "yes")
                allowed_on = self.ns["check_wave_quota"](
                    100, "gemini-3.8-flash", ignore_quota=ignore_flag_on, tracker=tracker, logger=self.logger
                )
                self.assertTrue(allowed_on)
                warn_msgs = [r.getMessage() for r in self.handler.records if r.levelno == logging.WARNING]
                self.assertTrue(any("WAVE_IGNORE_QUOTA=1" in m for m in warn_msgs))
            finally:
                if old_ignore is None:
                    os.environ.pop("WAVE_IGNORE_QUOTA", None)
                else:
                    os.environ["WAVE_IGNORE_QUOTA"] = old_ignore

    def test_unavailable_quota_state_logs_warning_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_quota = Path(tmp) / "missing_quota_state.json"
            rem = calculate_remaining_quota_usd(missing_quota, Path(tmp) / "usage.jsonl", logger=self.logger)
            self.assertIsNone(rem)

            tracker = self.ns["SessionCostTracker"]()
            tracker.hub_quota_path = missing_quota
            tracker.hub_ledger_path = Path(tmp) / "usage.jsonl"
            self.assertTrue(
                self.ns["check_wave_quota"](
                    10, "gemini-3.8-flash", ignore_quota=False, tracker=tracker, logger=self.logger
                )
            )
            warnings = [r for r in self.handler.records if r.levelno == logging.WARNING]
            self.assertTrue(any("quota_state.json" in r.getMessage() for r in warnings))

    def test_pricing_json_env_custom_rates_cached_and_unknown_default(self) -> None:
        os.environ.pop("HUB_PRICING_PATH", None)
        self.assertEqual(resolve_hub_pricing_path(), Path(DEFAULT_HUB_PRICING_PATH))
        os.environ["HUB_PRICING_PATH"] = ""
        self.assertIsNone(resolve_hub_pricing_path())

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            custom_pricing = tmp_path / "custom_pricing.json"
            custom_pricing.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "models": {
                            "gemini-custom-test": {
                                "input_usd_per_1m": 2.0,
                                "output_usd_per_1m": 10.0,
                                "cached_input_usd_per_1m": 0.2,
                            },
                            "default": {
                                "input_usd_per_1m": 0.75,
                                "output_usd_per_1m": 3.75,
                                "cached_input_usd_per_1m": 0.075,
                            },
                        },
                    }
                ),
                encoding="utf-8",
            )
            os.environ["HUB_PRICING_PATH"] = str(custom_pricing)
            clear_pricing_cache()
            self.assertEqual(resolve_hub_pricing_path(), custom_pricing)

            ledger_path = tmp_path / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)
            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "33f602dc", "hash_pr", "translate", False, "20261208_191500")

            # Известная модель с кастомными ценами + cached + thinking
            usage_known = SimpleNamespace(
                prompt_token_count=1000,
                cached_content_token_count=400,
                candidates_token_count=200,
                thoughts_token_count=100,
                tool_use_prompt_token_count=0,
                total_token_count=1300,
            )
            cost_known = tracker.add_usage(usage_known, "gemini-custom-test", recipe_ids=[11], batch_no=1)
            # billable_input=600 * 2.0 + cached=400 * 0.2 + billed_output=300 * 10.0 = 4280 / 1e6 = 0.00428
            self.assertAlmostEqual(cost_known, 0.00428, places=6)

            # Кэширование файла на время запуска: после удаления файла данные всё ещё берутся из кэша
            custom_pricing.unlink()
            est_prompt, is_known = estimate_prompt_cost_usd("A" * 400, "gemini-custom-test", logger=self.logger)
            self.assertTrue(is_known)
            # est_in=100 * 2.0 + est_out=50 * 10.0 = 700 / 1e6 = 0.0007
            self.assertAlmostEqual(est_prompt, 0.0007, places=6)
            est_wave = estimate_wave_cost_usd(10, "gemini-custom-test", logger=self.logger)
            # est_in=15000 * 2.0 + est_out=4000 * 10.0 = 70000 / 1e6 = 0.07
            self.assertAlmostEqual(est_wave, 0.07, places=6)

            # Неизвестная модель -> блок default, pricing_known=False
            usage_unk = SimpleNamespace(
                prompt_token_count=1000,
                cached_content_token_count=0,
                candidates_token_count=200,
                thoughts_token_count=0,
                tool_use_prompt_token_count=0,
                total_token_count=1200,
            )
            tracker.add_usage(usage_unk, "gemini-unknown-model", recipe_ids=[12], batch_no=2)

            events = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(events), 2)
            ev_known, ev_unk = events
            self.assertIs(ev_known["pricing_known"], True)
            self.assertEqual(ev_known["pricing_source"], "pricing.json")
            self.assertIsNone(ev_known["pricing_valid_until"])
            self.assertAlmostEqual(ev_known["estimated_cost_usd"], 0.00428, places=6)
            self.assertEqual(ev_known["cost_usd_tokens"], ev_known["estimated_cost_usd"])
            self.assertEqual(ev_known["billable_input_tokens"], 600)
            self.assertEqual(ev_known["billable_output_tokens"], 300)

            self.assertIs(ev_unk["pricing_known"], False)
            self.assertIsNone(ev_unk["pricing_source"])
            self.assertIsNone(ev_unk["pricing_valid_until"])
            self.assertIsNone(ev_unk["estimated_cost_usd"])
            self.assertIsNone(ev_unk["cost_usd_tokens"])

    def test_pricing_json_missing_or_broken_falls_back_with_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            missing_pricing = tmp_path / "missing_pricing.json"
            os.environ["HUB_PRICING_PATH"] = str(missing_pricing)
            clear_pricing_cache()

            p_missing = get_model_pricing("gemini-3.8-flash", logger=self.logger)
            self.assertIs(p_missing["pricing_known"], False)
            self.assertEqual(p_missing["input_usd_per_1m"], 0.75)
            self.assertEqual(p_missing["output_usd_per_1m"], 3.75)
            self.assertEqual(p_missing["cached_input_usd_per_1m"], 0.075)
            warnings = [r.getMessage() for r in self.handler.records if r.levelno == logging.WARNING]
            self.assertTrue(any("pricing.json" in m for m in warnings))

            broken_pricing = tmp_path / "broken_pricing.json"
            broken_pricing.write_text("{not valid json", encoding="utf-8")
            os.environ["HUB_PRICING_PATH"] = str(broken_pricing)
            clear_pricing_cache()
            self.handler.records.clear()

            ledger_path = tmp_path / "usage.jsonl"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)
            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = tmp_path / "api_usage.csv"
            tracker.set_run_context("main", "33f602dc", "hash_brk", "adapt", True, "20261208_192000")

            usage_meta = SimpleNamespace(
                prompt_token_count=2000,
                cached_content_token_count=200,
                candidates_token_count=400,
                thoughts_token_count=100,
                tool_use_prompt_token_count=0,
                total_token_count=2500,
            )
            cost = tracker.add_usage(usage_meta, "gemini-3.8-flash", recipe_ids=[55], batch_no=1)
            # (1800 * 0.75 + 200 * 0.075 + 500 * 3.75) / 1e6 = 0.00324
            self.assertAlmostEqual(cost, 0.00324, places=6)
            warnings2 = [r.getMessage() for r in self.handler.records if r.levelno == logging.WARNING]
            self.assertTrue(any("pricing.json" in m for m in warnings2))

    def test_dec05_fixture_cost_recalculates_to_068(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger_path = tmp_path / "usage.jsonl"
            csv_path = tmp_path / "api_usage.csv"
            os.environ["HUB_USAGE_LEDGER"] = str(ledger_path)

            tracker = self.ns["SessionCostTracker"]()
            tracker.USAGE_LOG = csv_path
            tracker.set_run_context("main", "33f602dc", "5625008e", "translate", False, "20261205_180659")

            # Фикстурные строки по профилю 05.12 (gemini-3.8-flash, cached=0), сумма $0.68
            dec05_samples = [
                (2223, 1623, "0.007753"),
                (2445, 1887, "0.008910"),
                (2698, 2177, "0.010187"),
                (200000, 133686, "0.651323"),
            ]
            for idx, (prompt_t, out_t, expected_cost_str) in enumerate(dec05_samples, start=1):
                usage_meta = SimpleNamespace(
                    prompt_token_count=prompt_t,
                    cached_content_token_count=0,
                    candidates_token_count=out_t,
                    thoughts_token_count=0,
                    tool_use_prompt_token_count=0,
                    total_token_count=prompt_t + out_t,
                )
                tracker.add_usage(usage_meta, "gemini-3.8-flash", recipe_ids=[idx], batch_no=idx)

            rows = list(csv.DictReader(csv_path.open("r", encoding="utf-8-sig"), delimiter=";"))
            self.assertEqual(len(rows), len(dec05_samples))
            for row, (_, _, expected_cost_str) in zip(rows, dec05_samples):
                self.assertEqual(row["cost_usd"], expected_cost_str)
            total_usd = sum(float(r["cost_usd"]) for r in rows)
            self.assertEqual(round(total_usd, 2), 0.68)


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
