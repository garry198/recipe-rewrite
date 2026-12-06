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
    DEFAULT_HUB_USAGE_LEDGER,
    SCHEMA_VERSION,
    append_usage_event,
    build_usage_event,
    extract_error_info,
    resolve_hub_ledger_path,
)

SCRIPT = ROOT / "rewr-transl.py"
SRC = SCRIPT.read_text(encoding="utf-8")

REQUIRED_FIELDS = {
    "schema_version",
    "event_id",
    "timestamp",
    "run_id",
    "consumer",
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
    "pricing_period",
    "recipe_ids",
    "elapsed_seconds",
    "prompts",
    "grounding_queries",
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
        "MODEL_PRICING_USD_PER_MILLION": {
            "gemini-3.8-flash": (0.75, 3.75),
            "gemini-3.6-flash": (0.75, 3.75),
        },
        "append_usage_event": append_usage_event,
        "build_usage_event": build_usage_event,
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

    def tearDown(self) -> None:
        if self._old_env is None:
            os.environ.pop("HUB_USAGE_LEDGER", None)
        else:
            os.environ["HUB_USAGE_LEDGER"] = self._old_env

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
            self.assertEqual(ev["pricing_source"], "rewrite.MODEL_PRICING_USD_PER_MILLION")
            self.assertEqual(ev["pricing_period"], "standard")
            self.assertEqual(ev["recipe_ids"], [1239, 1240])
            self.assertTrue(all(isinstance(x, int) for x in ev["recipe_ids"]))
            self.assertEqual(ev["elapsed_seconds"], 1.235)
            self.assertEqual(ev["prompts"], 1)
            self.assertEqual(ev["grounding_queries"], 0)
            self.assertEqual(ev["http_status"], 200)
            self.assertIsNone(ev["error_code"])
            self.assertIs(ev["response_received"], True)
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
            self.assertEqual(len(events), 3)

            ev429, ev402, ev503 = events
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

            self.assertEqual(ev402["http_status"], 402)
            self.assertEqual(ev402["error_code"], "PAYMENT_REQUIRED")
            self.assertIs(ev402["response_received"], False)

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


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
