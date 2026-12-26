"""Offline pilot excerpts from the book audit and the 20261226_203914 run."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from checks import find_overlap_spans
from tools.deepseek_client import DeepSeekClient
from tools.wave_helper import write_wave_summary

spec = importlib.util.spec_from_file_location("offline_rw", ROOT / "rewr-transl.py")
rw = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = rw
with patch("dotenv.load_dotenv"), patch.dict(os.environ, {"APP_MODE": "adapt",
        "LLM_PROVIDER": "deepseek", "DRY_RUN": "true"}, clear=True):
    spec.loader.exec_module(rw)

PORK = "Pour half of the seasoning mixture over the vegetables and toss to coat evenly."
FIX = "Toss the vegetables with half the seasoning mixture for an even coating."
CHOPS = "In a small bowl, mix the kosher salt, black pepper, paprika, and garlic powder."
SOURCE = CHOPS + " Rub the mixture on both sides of the chops."
PILOT = CHOPS + " Rub the mixture over both sides of the chops."
RISOTTO = "season with the salt and pepper. Cook for a further 2-3"
RICE = "Season with the salt and black pepper. Cook for a further 2-3 minutes, until the cheese has melted."


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.stats = Counter()
        self.ask = Mock(return_value=FIX)
        self.row = dict(recipe_id=9374, ingredients_list="1 cup vegetables", serves=4,
                        cooking_instructions=PORK)
        self.item = rw.RewrittenRecipe(rewrite_row_id=9374, ingredients_list="1 cup vegetables",
            servings=4, cooking_instructions="Wash all the vegetables.\n\n" + PORK + " Serve warm.")
        self.old = self.item.cooking_instructions

    def repair(self):
        return rw.repair_overlap(self.item, self.row, self.stats, self.ask)

    def check_reason(self, reason, outcome="rejected"):
        old = self.item.cooking_instructions
        with self.assertLogs(rw.LOGGER, level="INFO") as log:
            self.repair()
        events = [r.getMessage() for r in log.records if "overlap_repair ID" in r.getMessage()]
        self.assertEqual(len(events), 1)
        self.assertIn(f"ID 9374: результат={outcome} причина={reason} ", events[0])
        if outcome != "fixed":
            self.assertEqual(self.item.cooking_instructions, old)
        return events[0]

    def measure_change(self, replacement, reason):
        tail = " Roast the pork for 15 minutes to 145°F."
        self.item.cooking_instructions = self.row["cooking_instructions"] = PORK + tail
        self.ask.return_value = FIX + " Roast the pork for " + replacement + "."
        self.check_reason(reason)

    def test_9374_numbers_changed(self):
        self.measure_change("10 minutes to 145°F", "numbers_changed")

    def test_9374_units_changed(self):
        self.measure_change("15 hours to 145°F", "units_changed")

    def test_9374_temperature_changed(self):
        self.measure_change("15 minutes to 140°F", "temperature_changed")

    def test_9374_order_changed(self):
        self.item.cooking_instructions = self.row["cooking_instructions"] = PORK + " Roast. Rest."
        self.ask.return_value = FIX + " Rest. Roast."
        self.check_reason("order_changed")

    def test_9374_prep_check_reason(self):
        with patch.object(rw, "prep_check", return_value=["dice"]):
            self.check_reason("prep_check")

    def test_9374_ingredient_missing(self):
        self.ask.return_value = FIX.replace("vegetables", "contents")
        self.check_reason("ingredient_missing")

    def test_9374_sentence_count_mismatch(self):
        self.ask.return_value = FIX + "\nExtra."
        self.check_reason("sentence_count_mismatch")

    def test_9374_no_improvement(self):
        self.ask.return_value = PORK
        line = self.check_reason("no_improvement", "no_gain")
        self.assertIn("было=14 стало=14", line)

    def test_9374_parse_error(self):
        self.ask.side_effect = rw.RepairParseError("{")
        self.check_reason("parse_error")

    def test_9374_api_error(self):
        self.ask.side_effect = TimeoutError("secret")
        self.assertNotIn("secret", self.check_reason("other:TimeoutError", "api_error"))

    def test_9374_cache_and_summary(self):
        def cached(*args):
            self.stats["cache_hits"] += 1
            return PORK
        self.ask.side_effect = cached
        line = self.check_reason("no_improvement", "cache_hit")
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "run.log"
            log.write_text(line + "\n" + line.replace("9374", "9086"), encoding="utf-8")
            out = write_wave_summary(Path(tmp) / "summary.md", log, {}, 0, "offline")
            self.assertIn("no_improvement: 2", out.read_text(encoding="utf-8"))

    def test_9374_debug(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(rw, "BASE_DIR", Path(tmp)), \
                patch.object(rw.SESSION_TRACKER, "run_ts", "20261226_212222"):
            self.assertFalse(rw.OVERLAP_REPAIR_DEBUG)
            self.ask.return_value = PORK
            self.repair()
            self.assertFalse(list(Path(tmp).iterdir()))
            with patch.object(rw, "OVERLAP_REPAIR_DEBUG", True):
                self.ask.return_value = FIX
                self.check_reason("other:improved", "fixed")
            data = json.loads((Path(tmp) / "logs/overlap_repair/20261226_212222/9374.json")
                              .read_text(encoding="utf-8"))
            self.assertEqual((data["original"], data["response"]), (self.old, FIX))
            self.assertEqual(data["reason"], "other:improved")
            self.assertEqual(data["spans"][0]["words"], data["before"])
            self.assertTrue(0 < data["after"] < 8)

    def test_9086_pork_chops_permutation(self):
        old = "Roast the pork chops on the middle rack in the oven."
        new = "The pork chops roast in the oven on the middle rack."
        self.item.cooking_instructions = self.row["cooking_instructions"] = old
        self.ask.return_value = new
        with patch.object(rw, "validate_and_fix_rewrite", return_value=[]):
            self.repair()
        self.assertEqual(self.item.cooking_instructions, new)
        self.assertEqual(rw.repair_difference("Sear then roast the pork chops.",
                         "The pork chops roast then sear.", "pork chops"), "order_changed")

    def test_9374_9086_pilot_pairs(self):
        # Excerpts in order from 20261226_203914 and 20261226_212222.
        pork = ("15 minutes, until the vegetables are browned and fork-tender and the pork "
                "reaches an internal temperature of 145°F.")
        chops = "If the chops are about 1 inch thick, preheat the oven to 400°F. "
        pairs = [
            ("Continue roasting for an additional " + pork, "Continue roasting for another " + pork, 11),
            (chops + "Thin 1/2-inch chops can simply be seared.",
             chops + "Thin chops, about 1/2 inch thick, can be cooked entirely on the stovetop.", 7),
        ]
        for a, b, count in pairs:
            spans = find_overlap_spans(a, b, 1)
            self.assertEqual(max(s["words"] for s in spans), count)
            self.assertEqual(bool(find_overlap_spans(a, b)), count >= 8)

    def test_9374_stock_phrases(self):
        for phrase in ("internal temperature of 145°F", "reaches an internal temperature",
                       "rest for 5 minutes before slicing", "rest for 3 minutes before serving",
                       "until cooked through", "preheat the oven to 400°F"):
            text = "Spread the mixture across the entire surface " + phrase
            self.assertFalse(find_overlap_spans(text, text), phrase)
            self.assertEqual(max(s["words"] for s in find_overlap_spans(text, text, 1)), 7)

    def test_9086_all_positions(self):
        spans = find_overlap_spans(SOURCE + " Then " + PORK, PILOT + " Next " + PORK, 8)
        self.assertEqual([s["sentences"] for s in spans], [[0, 1], [2]])
        self.assertEqual(spans[-1]["start"], len(PILOT + " Next "))
        self.assertFalse(find_overlap_spans("salt and pepper", "salt and pepper", 2))

    def test_5671_threshold(self):
        self.row["cooking_instructions"] = RISOTTO
        self.item.cooking_instructions = RICE
        self.repair()
        self.ask.assert_not_called()
        with patch.object(rw, "OVERLAP_REPAIR_MIN_WORDS", 5):
            self.repair()
        self.ask.assert_called_once()

    def test_9374_splice(self):
        self.assertEqual(self.repair(), "")
        self.ask.assert_called_once_with(self.old, [PORK])
        self.assertEqual(self.item.cooking_instructions, self.old.replace(PORK, FIX))
        self.assertEqual(self.stats["fixed"], 1)

    def test_9374_disabled(self):
        for option, value in [("OVERLAP_REPAIR", False), ("APP_MODE", "translate"),
                              ("APP_MODE", "rewrite"), ("LLM_PROVIDER", "unknown")]:
            with patch.object(rw, option, value):
                self.repair()
        self.ask.assert_not_called()

    def test_9374_residual(self):
        self.ask.return_value = PORK.replace("Pour", "Drizzle")
        self.assertIn("SOURCE_OVERLAP", self.repair())
        self.ask.assert_called_once()
        self.assertIn("Drizzle", self.item.cooking_instructions)
        self.assertEqual(self.stats["remaining"], 1)

    def test_9374_tie_keeps_original(self):
        self.ask.return_value = PORK.upper()
        self.assertTrue(self.repair())
        self.ask.assert_called_once()
        self.assertEqual(self.item.cooking_instructions, self.old)

    def test_9374_unsafe(self):
        original = PORK + " Roast the pork for 15 minutes to 145°F."
        for change in ["15 seconds to 145°F", "15 minutes to 140°F", "10 minutes to 145°F"]:
            self.item.cooking_instructions = self.row["cooking_instructions"] = original
            self.ask.return_value = FIX + " Roast the pork for " + change + "."
            self.repair()
            self.assertEqual(self.item.cooking_instructions, original)

    def test_9374_prep_failure(self):
        with patch.object(rw, "prep_check", return_value=["dice"]) as prep:
            self.repair()
            prep.assert_called_once()
        self.assertEqual(self.item.cooking_instructions, self.old)

    def test_9086_stage_order_and_atomic_rejection(self):
        roast = "Roast the chops to 145°F. Rest for 5 minutes."
        text = PORK + "\n" + roast
        blocks = [(0, len(PORK)), (len(PORK) + 1, len(text))]
        unsafe = "Rest the chops to 145°F. Roast for 5 minutes."
        self.assertEqual(rw.splice_repair(text, blocks, FIX + "\n" + unsafe, "chops"), text)
        safe = "To 145°F, roast the chops. Rest for 5 minutes."
        self.assertEqual(rw.splice_repair(text, blocks, "Mix.\n" + safe, "chops"), text)
        self.assertEqual(rw.splice_repair(text, blocks, FIX + "\n" + safe, "chops"), FIX + "\n" + safe)

    def test_9374_no_retry_on_failure(self):
        self.ask.side_effect = ValueError()
        self.assertTrue(self.repair())
        self.ask.assert_called_once()
        self.assertEqual(self.item.cooking_instructions, self.old)

    def test_9374_ledger_cache_limit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(rw, "CACHE_DIR", Path(tmp)), \
                patch.dict(os.environ, WAVE_NAME="offline"), patch.object(rw, "PILOT_MODE", True):
            for provider in ("deepseek", "gemini"):
                with self.subTest(provider=provider), patch.object(rw, "LLM_PROVIDER", provider), \
                        patch.object(rw, "ACTIVE_MODEL", getattr(rw, provider.upper() + "_MODEL")), \
                        patch.object(rw, "SESSION_TRACKER", rw.SessionCostTracker()) as tracker:
                    tracker.USAGE_LOG = Path(tmp) / (provider + ".csv")
                    tracker.hub_ledger_path = Path(tmp) / (provider + ".jsonl")
                    tracker.run_ts = "offline"
                    client = Mock()
                    answer = json.dumps({"cooking_instructions": FIX})
                    session = Mock()
                    session.post.return_value.status_code = 200
                    session.post.return_value.json.return_value = dict(
                        choices=[dict(message=dict(content=answer))],
                        usage=dict(prompt_tokens=1000, completion_tokens=50, total_tokens=1050))
                    ds_client = DeepSeekClient("offline", session=session)
                    client.models.generate_content.return_value = SimpleNamespace(text=answer,
                        usage_metadata=SimpleNamespace(prompt_token_count=1000, candidates_token_count=50,
                                                       total_token_count=1050))
                    pilot = {}
                    def request(text):
                        return rw.request_repair(9374, text, [PORK], self.stats, 1, client, ds_client, pilot)
                    self.assertEqual(request(self.old), FIX)
                    self.assertEqual(request(self.old), FIX)
                    with patch.object(rw, "MAX_RUN_COST_USD", tracker.total_cost_usd):
                        self.assertIsNone(request(self.old + " Extra."))
                    self.assertEqual(tracker.requests, 1)
                    if provider == "deepseek":
                        session.post.assert_called_once()
                        body = session.post.call_args.kwargs["json"]
                        self.assertNotIn("rewrite_row_id", body["messages"][0]["content"])
                        self.assertEqual(body["model"], rw.ACTIVE_MODEL)
                    else:
                        client.models.generate_content.assert_called_once()
                    self.assertGreater(pilot["cost_usd"], 0)
                    self.assertEqual(len(tracker.USAGE_LOG.read_text().splitlines()), 2)
                    events = [json.loads(line) for line in tracker.hub_ledger_path.read_text(
                        encoding="utf-8-sig").splitlines()]
                    self.assertEqual([e["status"] for e in events], ["attempt", "ok"])
                    self.assertEqual(events[-1]["wave_name"], "offline")
                    self.assertEqual(events[-1]["provider"], provider)

    def test_9374_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "run.log"
            line = "overlap_repair: вызовов 1, исправлено 0, остаток 1"
            log.write_text("INFO | " + line, encoding="utf-8")
            out = write_wave_summary(Path(tmp) / "summary.md", log, {}, 0, "offline")
            self.assertEqual(out.read_text(encoding="utf-8").count(line), 1)


if __name__ == "__main__":
    unittest.main()
