"""Тесты структуры материалов передачи ревьюера (r27)."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from audit_golden_list import scan_secrets, validate_suite  # noqa: E402


class TestReviewerSuccessionDocs(unittest.TestCase):
    def test_auditor_md_limits_and_sections(self) -> None:
        path = ROOT / "docs" / "AUDITOR.md"
        self.assertTrue(path.is_file(), "Отсутствует docs/AUDITOR.md")
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 400, f"docs/AUDITOR.md превышает 400 строк: {len(lines)}")
        sections = re.findall(r"^## \d+\.", text, flags=re.MULTILINE)
        self.assertEqual(len(sections), 10, f"Ожидалось 10 разделов в docs/AUDITOR.md, найдено {len(sections)}")
        self.assertFalse(scan_secrets(text, "docs/AUDITOR.md"))

    def test_history_and_eval_docs_exist_and_clean(self) -> None:
        for rel in ("docs/HISTORY.md", "docs/audit_eval.md"):
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"Отсутствует {rel}")
            text = path.read_text(encoding="utf-8")
            self.assertGreater(len(text.splitlines()), 20)
            self.assertFalse(scan_secrets(text, rel))

    def test_no_holdout_leak_in_auditor_or_eval(self) -> None:
        holdout_dirs = [p.name for p in (ROOT / "tests" / "audit_golden_holdout").iterdir() if p.is_dir()]
        self.assertEqual(len(holdout_dirs), 4)
        for rel in ("docs/AUDITOR.md", "docs/audit_eval.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            for slug in holdout_dirs:
                self.assertNotIn(slug, text, f"Утечка holdout-кейса {slug} в {rel}")

    def test_golden_and_holdout_suites(self) -> None:
        golden_cases, g_err = validate_suite(ROOT / "tests" / "audit_golden", 8)
        holdout_cases, h_err = validate_suite(ROOT / "tests" / "audit_golden_holdout", 4)
        self.assertEqual(g_err, [], f"Ошибки audit_golden: {g_err}")
        self.assertEqual(h_err, [], f"Ошибки audit_golden_holdout: {h_err}")
        self.assertEqual(len(golden_cases), 8)
        self.assertEqual(len(holdout_cases), 4)


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
