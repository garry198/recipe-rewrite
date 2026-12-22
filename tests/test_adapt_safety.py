"""Тесты r36: защита adapt (draft/US/en_US, запрет active) и -MaxCostUsd (без сети, БД и .env).
Запуск: python tests/test_adapt_safety.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
import wave_helper as wh  # noqa: E402


class TestAdaptSafety(unittest.TestCase):
    def test_adapt_env_overrides_inherited_active_and_force(self) -> None:
        inherited = {
            "ADAPT_STATUS": "active",
            "ADAPT_MARKET": "FR",
            "ADAPT_LOCALE": "fr_FR",
            "ADAPT_FORCE": "1",
        }
        with mock.patch.dict(os.environ, inherited, clear=False):
            env = wh.build_wave_env(ids=[10, 20], mode="adapt")
        self.assertEqual(env["ADAPT_STATUS"], "draft")
        self.assertEqual(env["ADAPT_MARKET"], "US")
        self.assertEqual(env["ADAPT_LOCALE"], "en_US")
        self.assertEqual(env["ADAPT_FORCE"], "0")
        self.assertNotIn("MAX_RUN_COST_USD", env)

    def test_adapt_cli_ignores_inherited_active(self) -> None:
        proc_env = dict(os.environ)
        proc_env["ADAPT_STATUS"] = "active"
        proc_env["ADAPT_MARKET"] = "DE"
        proc_env["ADAPT_LOCALE"] = "de_DE"
        proc_env["ADAPT_FORCE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                str(HERE / "tools" / "wave_helper.py"),
                "prepare",
                "--mode",
                "adapt",
                "--ids",
                "101,102",
                "--exclude-file",
                "",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=proc_env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["env"]["ADAPT_STATUS"], "draft")
        self.assertEqual(data["env"]["ADAPT_MARKET"], "US")
        self.assertEqual(data["env"]["ADAPT_LOCALE"], "en_US")
        self.assertEqual(data["env"]["ADAPT_FORCE"], "0")
        self.assertNotIn("MAX_RUN_COST_USD", data["env"])

    def test_adapt_rejects_active_and_other_non_draft_status(self) -> None:
        for bad in ("active", "archived", "ACTIVE"):
            with self.assertRaises(ValueError) as ctx:
                wh.build_wave_env(ids=[10], mode="adapt", status=bad)
            self.assertIn("draft", str(ctx.exception))

        env_empty = wh.build_wave_env(ids=[10], mode="adapt", status="")
        env_draft = wh.build_wave_env(ids=[10], mode="adapt", status="draft")
        self.assertEqual(env_empty["ADAPT_STATUS"], "draft")
        self.assertEqual(env_draft["ADAPT_STATUS"], "draft")

    def test_run_wave_ps1_adapt_status_active_fails(self) -> None:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(HERE / "tools" / "run_wave.ps1"),
                "-Mode",
                "adapt",
                "-Status",
                "active",
                "-Ids",
                "10",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertNotEqual(proc.returncode, 0)
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        self.assertTrue("draft" in combined or "adapt" in combined, combined)

    def test_translate_status_unchanged(self) -> None:
        env_def = wh.build_wave_env(ids=[10], mode="translate", locale="fr_FR")
        env_dr = wh.build_wave_env(ids=[10], mode="translate", locale="fr_FR", status="draft")
        env_ac = wh.build_wave_env(ids=[10], mode="translate", locale="de_DE", status="active")
        self.assertEqual(env_def["TRANSLATE_STATUS"], "draft")
        self.assertEqual(env_dr["TRANSLATE_STATUS"], "draft")
        self.assertEqual(env_ac["TRANSLATE_STATUS"], "active")
        self.assertNotIn("ADAPT_STATUS", env_ac)

    def test_max_cost_usd_passed_and_omitted(self) -> None:
        env_no = wh.build_wave_env(ids=[10], mode="adapt")
        self.assertNotIn("MAX_RUN_COST_USD", env_no)

        env_half = wh.build_wave_env(ids=[10], mode="adapt", max_cost_usd=0.5)
        self.assertEqual(env_half["MAX_RUN_COST_USD"], "0.5")

        env_zero = wh.build_wave_env(ids=[10], mode="adapt", max_cost_usd="0")
        self.assertEqual(env_zero["MAX_RUN_COST_USD"], "0")

        proc = subprocess.run(
            [
                sys.executable,
                str(HERE / "tools" / "wave_helper.py"),
                "prepare",
                "--mode",
                "adapt",
                "--ids",
                "10",
                "--exclude-file",
                "",
                "--max-cost-usd",
                "0.5",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["env"]["MAX_RUN_COST_USD"], "0.5")

    def test_max_cost_usd_rejects_invalid_values(self) -> None:
        for bad in ("-0.1", "abc", "nan", "inf"):
            with self.assertRaises(ValueError):
                wh.build_wave_env(ids=[10], mode="adapt", max_cost_usd=bad)

    def test_engine_default_and_env_example_and_ps1_param(self) -> None:
        src = (HERE / "rewr-transl.py").read_text(encoding="utf-8")
        self.assertIn('ADAPT_STATUS = os.getenv("ADAPT_STATUS", "draft").lower()', src)
        self.assertIn('LOGGER.info(f"ADAPT_STATUS={ADAPT_STATUS}")', src)

        env_example = (HERE / ".env.example").read_text(encoding="utf-8")
        self.assertIn("ADAPT_STATUS=draft", env_example)
        self.assertNotIn("ADAPT_STATUS=active", env_example)

        ps1_text = (HERE / "tools" / "run_wave.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("[string]$MaxCostUsd", ps1_text)
        self.assertIn("--max-cost-usd", ps1_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
