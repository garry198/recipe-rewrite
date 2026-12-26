"""Offline checks for r45 ledger snapshots and DeepSeek estimates."""
import json
import logging
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from test_hub_ledger import _load_tracker_and_retries
from tools import hub_usage_ledger as hub


class LedgerBudget(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.path = root / "usage.jsonl"
        self.quota = root / "quota.json"
        self.now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        self.quota.write_text(json.dumps(dict(monthly_limit_usd=20, billing_floor_usd=5,
                                             billing_floor_at="2026-12-01T00:00:00Z")))
        self.enterContext(patch.dict(os.environ, HUB_USAGE_LEDGER=str(self.path),
                                     HUB_QUOTA_STATE=str(self.quota)))
        dedupe = hub.ledger_dedupe.dedupe_events
        self.enterContext(patch.object(hub.ledger_dedupe, "dedupe_events",
                                       side_effect=lambda rows: dedupe(rows, now=self.now)))
        self.ns = _load_tracker_and_retries(logging.getLogger("r45"))
        self.tracker = self.ns["SessionCostTracker"]()
        self.tracker.run_ts = "wave"
        self.event = dict(timestamp=self.now.isoformat(), consumer="rewrite", run_id="wave",
                          provider="gemini", status="attempt", attempt_id="a", estimated_cost_usd=2)

    def write(self, *rows):
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def test_duplicate_and_latest_final(self):
        legacy = dict(timestamp=self.now.isoformat(), estimated_cost_usd=1)
        final = dict(self.event, status="ok", estimated_cost_usd=3)
        older = dict(final, timestamp=(self.now - timedelta(minutes=1)).isoformat(), estimated_cost_usd=9)
        self.write(legacy, legacy, final, older, self.event)
        self.assertEqual(hub.calculate_remaining_quota_usd(), 11)
        self.assertEqual(self.tracker.cost_with_reserves_usd(), 0)

    def test_open_reserve_limit_and_close(self):
        self.tracker.total_cost_usd = 3
        self.write(self.event, self.event, dict(self.event, attempt_id="b", run_id="other"),
                   dict(self.event, attempt_id="c", provider="deepseek"),
                   dict(self.event, attempt_id="d", consumer="cost"))
        self.assertEqual(hub.calculate_remaining_quota_usd(), 9)
        self.assertEqual(self.tracker.cost_with_reserves_usd(), 5)
        self.assertTrue(self.ns["check_cost_limit"](self.tracker.cost_with_reserves_usd(), 5))
        self.assertEqual(self.tracker.total_cost_usd, 3)
        self.write(self.event, dict(self.event, status="error", estimated_cost_usd=None))
        self.assertEqual(self.tracker.cost_with_reserves_usd(), 3)
        self.assertEqual(hub.calculate_remaining_quota_usd(), 15)

    def test_ttl_boundary(self):
        cutoff = self.now - timedelta(days=1)
        for seconds, reserve in [(0, 0), (1, 2)]:
            self.write(dict(self.event, timestamp=(cutoff + timedelta(seconds=seconds)).isoformat()))
            self.assertEqual(hub.calculate_remaining_quota_usd(), 15 - reserve)
            self.assertEqual(self.tracker.cost_with_reserves_usd(), reserve)

    def test_disabled_ledger(self):
        os.environ["HUB_USAGE_LEDGER"] = ""
        with patch.object(hub.ledger_dedupe, "read_jsonl_events") as read:
            self.assertEqual(hub.calculate_remaining_quota_usd(), 15)
            self.assertEqual(self.tracker.cost_with_reserves_usd(), 0)
            read.assert_not_called()

    def test_deepseek_utc_blocks(self):
        pricing = self.path.with_name("pricing.json")
        shutil.copyfile(hub.DEFAULT_HUB_PRICING_PATH, pricing)
        os.environ["HUB_PRICING_PATH"] = str(pricing)
        self.addCleanup(hub.clear_pricing_cache)
        cfg = json.loads(pricing.read_text(encoding="utf-8"))
        model = "deepseek-flash"
        self.tracker.provider = "deepseek"
        self.ns["get_pricing_period"] = hub.get_pricing_period
        for hour, peak in [(0, False), (1, True), (2, True), (4, False), (5, False),
                           (6, True), (8, True), (10, False)]:
            ts = self.now.replace(hour=hour)
            with self.subTest(hour=hour), patch.object(hub, "datetime", wraps=datetime) as clock:
                clock.now.return_value = ts
                self.ns["datetime"] = clock
                wave, known = hub.pricing_rates.price_event(cfg, model, ts, 15000, 0, 4000)
                self.assertTrue(known)
                self.assertEqual(hub.estimate_wave_cost_usd(10, model), round(wave, 6))
                # A second clock read may cross a tariff boundary.
                clock.now.side_effect = [ts, ts.replace(hour=0 if peak else 2)]
                self.tracker.record_attempt(model, "x" * 8000)
                row = json.loads(self.path.read_text().splitlines()[-1])
                amount, known = hub.pricing_rates.price_event(cfg, model, row["timestamp"], 2000, 0, 1000)
                self.assertTrue(known)
                self.assertEqual(datetime.fromisoformat(row["timestamp"]), ts)
                self.assertEqual(row["pricing_period"], "peak" if peak else "off_peak")
                self.assertEqual(row["estimated_cost_usd"], round(amount, 6))
                self.assertEqual(row["estimated_cost_usd"], 0.0018 if peak else 0.0009)


if __name__ == "__main__":
    unittest.main()
