"""Offline adapt retries with a mocked MariaDB cursor and model."""
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.wave_helper import write_wave_summary

spec = importlib.util.spec_from_file_location("rw49", ROOT / "rewr-transl.py")
rw = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = rw
with patch("dotenv.load_dotenv"), patch.dict(os.environ, {
        "APP_MODE": "adapt", "LLM_PROVIDER": "deepseek", "DRY_RUN": "true"}, clear=True):
    spec.loader.exec_module(rw)


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = Mock()
        self.cursor = self.db.cursor.return_value
        self.cursor.execute.side_effect = self.select
        self.stored = {}
        self.pending = {}
        self.db.commit.side_effect = lambda: self.stored.update(self.pending)
        self.api = Mock(side_effect=self.generate)
        self.asked = []
        self.ids = list(range(1, 42))
        self.enterContext(patch.multiple(
            rw, get_db_connection=Mock(return_value=self.db), DRY_RUN=False,
            IDS_OUT_DIR=self.root, CACHE_DIR=self.root, CACHE_TTL_DAYS=0,
            CSV_LOG_FILE=self.root / "log.csv", MAX_RUN_COST_USD=0,
            resolve_deepseek_api_key=Mock(return_value="mock"), DeepSeekClient=Mock(),
            check_wave_quota=Mock(return_value=True), SLEEP_BETWEEN_REQUESTS=0,
            call_api_with_retries=self.api, STRICT_REWRITE_CHECKS=False,
            validate_and_fix_rewrite=Mock(return_value=[]), repair_overlap=Mock(return_value=None),
            save_adapted_recipe=Mock(side_effect=self.save), write_pilot_outputs=Mock(return_value=("p", "c")),
            SESSION_TRACKER=rw.SessionCostTracker(), ADAPT_LIMIT=100, FETCH_SIZE=10))

    def select(self, sql, params):
        self.assertEqual(params[:2], (rw.ADAPT_MARKET, rw.ADAPT_LOCALE))
        self.assertIn("variant_type = 'rewrite'", sql)
        if "FROM recipe_rewrite" in sql:
            self.assertIn("market = ? AND locale = ?", sql)
            self.assertIn("status = 'draft'", sql)
            self.assertIn("recipe_id IN", sql)
            rows = [dict(recipe_id=i, id=1000+i) for i in params[2:]
                    if self.stored.get(i) == "draft"]
        else:
            self.assertIn("FROM recipes3", sql)
            self.assertEqual("w.id IS NULL" in sql, not rw.ADAPT_FORCE)
            rows = [dict(recipe_id=i, dish_name="Eggs", ingredients_list="2 eggs",
                         cooking_instructions="Cook eggs.", serves=2, dish_type="main",
                         prep_time_minutes=5, cook_time_minutes=10)
                    for i in self.ids if i not in self.stored and i not in self.exclude]
        self.cursor.fetchall.return_value = rows

    def generate(self, fn, rows, prompt, **kwargs):
        ids = [row["recipe_id"] for row in rows]
        self.asked.extend(ids)
        results = [dict(rewrite_row_id=i, servings=2, ingredients_list="2 eggs",
                        cooking_instructions="Fry eggs.") for i in ids]
        return [(ids, SimpleNamespace(parsed=dict(results=results)))]

    def save(self, connection, row, *args, **kwargs):
        i = row["recipe_id"]
        self.pending[i] = "draft"
        return 1000+i, "OK"

    def wave(self, exclude=(), **options):
        self.exclude = exclude
        with patch.multiple(rw, ADAPT_IDS_RAW=",".join(map(str, self.ids)),
                            ADAPT_EXCLUDE_IDS_RAW=",".join(map(str, exclude)), **options):
            with self.assertLogs(rw.LOGGER, "INFO") as logs:
                rc = rw.main()
        self.log = "\n".join(logs.output)
        self.assertEqual(rc, 0, self.log)
        return list(self.root.glob("rewrite_ids_adapt_*.txt"))

    def test_all_drafts(self):
        self.stored = dict.fromkeys(self.ids, "draft")
        self.ids.append(1)
        path, = self.wave()
        self.assertEqual(path.read_text().splitlines(), [str(i) for i in range(1001, 1042)])
        self.api.assert_not_called()
        rw.save_adapted_recipe.assert_not_called()
        self.assertIn(f"Файл ID для cost-nutrients: {path} (41 ID)", self.log)
        log = self.root / "run.log"
        log.write_text(self.log, encoding="utf-8")
        summary = write_wave_summary(self.root / "summary.md", log, {"APP_MODE": "adapt"}, 0, "ts")
        self.assertEqual(summary.read_text(encoding="utf-8").count("resume: уже записано 41"), 1)

    def test_mixed_then_lost_txt_after_commit(self):
        self.stored = dict.fromkeys(self.ids[:20], "draft")
        path, = self.wave()
        self.assertEqual(self.asked, self.ids[20:], self.log)
        expected = [str(1000+i) for i in self.ids]
        self.assertEqual(path.read_text().splitlines(), expected, self.log)
        self.assertEqual(len(self.stored), 41)
        path.unlink()
        self.api.reset_mock()
        restored, = self.wave()
        self.api.assert_not_called()
        self.assertEqual(restored.read_text().splitlines(), expected)

    def test_status_exclude_and_empty(self):
        self.ids = [1, 2, 3, 4]
        self.stored = {1: "active", 2: "archived", 3: "draft", 4: "draft"}
        path, = self.wave(exclude=[4])
        self.assertEqual(path.read_bytes(), b"1003\n")
        path.unlink()
        empty, = self.wave(exclude=[3, 4])
        self.assertEqual(empty.read_bytes(), b"")
        self.assertIn(f"Файл ID для cost-nutrients: {empty} (0 ID)", self.log)
        self.api.assert_not_called()

    def test_previews(self):
        self.stored = dict.fromkeys(self.ids, "draft")
        for mode in ("DRY_RUN", "PILOT_MODE"):
            self.assertFalse(self.wave(**{mode: True}))
            self.assertIn("Было бы выгружено ID: 41", self.log)

    def test_force_and_implicit_selection(self):
        with patch.object(rw, "fetch_adapt_drafts") as lookup, patch.object(
                rw, "write_force_report", return_value=("md", "csv")):
            self.stored = dict.fromkeys(self.ids, "draft")
            self.assertFalse(self.wave(ADAPT_FORCE=True))
            self.ids = []
            self.assertFalse(self.wave())
            lookup.assert_not_called()

    def test_ledger_attempts_across_runs(self):
        with patch.object(rw, "append_usage_event", create=True) as append:
            for run in ("one", "two"):
                tracker = rw.SessionCostTracker()
                tracker.set_run_context("mock", "", "", "adapt", False, run)
                tracker.record_attempt(rw.ACTIVE_MODEL, attempt_id=" ")
        events = [call.args[0] for call in append.call_args_list]
        self.assertEqual(len(events), 2)
        self.assertTrue(all(e["consumer"] == "rewrite" and e["attempt_id"].strip() for e in events))
        self.assertNotEqual(events[0]["attempt_id"], events[1]["attempt_id"])


if __name__ == "__main__":
    unittest.main()
