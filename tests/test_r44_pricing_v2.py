"""Offline tariff and ledger integration."""
import json
import logging
import os
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_hub_ledger import _load_tracker_and_retries
from tools import hub_usage_ledger as hub

MODEL = "gemini-3.8-flash"


class PricingV2(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        path = self.root / "pricing.json"
        shutil.copyfile(hub.DEFAULT_HUB_PRICING_PATH, path)
        self.log = self.root / "usage.jsonl"
        self.enterContext(patch.dict(os.environ, HUB_PRICING_PATH=str(path),
                                     HUB_USAGE_LEDGER=str(self.log), HUB_QUOTA_STATE=""))
        self.ns = _load_tracker_and_retries(logging.getLogger("r44"))
        self.tracker = self.ns["SessionCostTracker"]()
        self.tracker.USAGE_LOG = self.root / "usage.csv"
        self.addCleanup(hub.clear_pricing_cache)

    def test_boundary_and_budget(self):
        usage = SimpleNamespace(prompt_token_count=1000000, total_token_count=1000000)
        for ts, expected in [("2027-01-01T07:59:59Z", 0.75), ("2027-01-01T08:00:00Z", 1.5)]:
            with patch.object(hub, "datetime", wraps=datetime) as clock:
                clock.now.return_value = datetime.fromisoformat(ts)
                tracker = self.ns["SessionCostTracker"]()
                tracker.USAGE_LOG = self.tracker.USAGE_LOG
                tracker.add_usage(usage, MODEL, recipe_ids=[1], batch_no=1)
                self.assertEqual(tracker.total_cost_usd, expected)
                self.assertEqual(self.ns["check_cost_limit"](tracker.total_cost_usd, 1), expected > 1)
                self.assertAlmostEqual(hub.estimate_wave_cost_usd(1000, MODEL), expected * 3.5)
        events = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual([e["estimated_cost_usd"] for e in events], [0.75, 1.5])

    def test_event_reprices_supplied_amount(self):
        for ts, expected in [("2027-01-01T09:59:59+02:00", 0.75),
                             ("2027-01-01T10:00:00+02:00", 1.5)]:
            event = hub.build_usage_event(
                timestamp=ts, model=MODEL, run_id="test", app_mode="adapt",
                thinking_level=None, input_tokens=1000000, cached_content_tokens=0,
                tool_use_prompt_tokens=0, answer_tokens=0, thinking_tokens=0,
                billable_output_tokens=0, total_tokens=1000000, cost_usd=99,
                pricing_known=False, pricing_source=None, recipe_ids=[1], account="", key_fp="",
            )
            self.assertEqual(event["timestamp"], ts)
            self.assertEqual(event["estimated_cost_usd"], expected)

    def test_unknown(self):
        for name in ("unknown", "default"):
            self.assertIsNone(hub.estimate_wave_cost_usd(1, name))
            self.assertEqual(hub.estimate_prompt_cost_usd("abcd", name), (None, False))
            for dry in (False, True):
                self.ns["DRY_RUN"] = dry
                self.assertEqual(self.ns["check_wave_quota"](1, name, ignore_quota=True,
                                                            tracker=self.tracker), dry)

    def test_locked_append(self):
        with patch.object(hub.ledger_lock, "append_jsonl_locked",
                          wraps=hub.ledger_lock.append_jsonl_locked) as append:
            with ThreadPoolExecutor(2) as pool:
                self.assertTrue(all(pool.map(hub.append_usage_event, [{"i": i} for i in range(30)])))
            os.environ["HUB_USAGE_LEDGER"] = ""
            self.assertFalse(hub.append_usage_event({}))
            self.assertEqual(append.call_count, 30)
        self.assertEqual(sorted(json.loads(s)["i"] for s in self.log.read_text().splitlines()), list(range(30)))


if __name__ == "__main__":
    unittest.main()
