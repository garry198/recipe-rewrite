"""Check the rewrite prompt without importing the application or loading .env."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "prompts/desserts_rewrite_prompt_v3_6.txt"
NEW = ROOT / "prompts/desserts_rewrite_prompt_v3_7.txt"


class RewritePromptTests(unittest.TestCase):
    def test_only_fidelity_and_final_check_changed(self):
        self.assertTrue(OLD.is_file())
        self.assertTrue(NEW.is_file())
        old = OLD.read_text(encoding="utf-8").splitlines()
        new = NEW.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(old), len(new))
        changed = [(a, b) for a, b in zip(old, new) if a != b]
        self.assertEqual(len(changed), 2)
        for (before, after), prefix in zip(changed, ("5. Fidelity:", "FINAL CHECK:")):
            self.assertTrue(before.startswith(prefix))
            self.assertTrue(after.startswith(prefix))
        self.assertIn("no brand names", changed[1][1])

    def test_generic_names(self):
        rule = next(line for line in NEW.read_text(encoding="utf-8").splitlines()
                    if line.startswith("5. Fidelity:"))
        for term in ("Old Bay", "Sriracha", "prosciutto", "goat cheese",
                     "Worcestershire sauce -> Worcestershire sauce"):
            with self.subTest(term=term):
                self.assertIn(term, rule)

    def test_default_prompt(self):
        expected = "prompts/desserts_rewrite_prompt_v3_8.txt"
        source = (ROOT / "rewr-transl.py").read_text(encoding="utf-8-sig")
        defaults = re.findall(
            r"""os\.getenv\(\s*["']PROMPT_FILE["']\s*,\s*["']([^"']+)["']""", source
        )
        self.assertEqual(defaults, [expected])
        example = (ROOT / ".env.example").read_text(encoding="utf-8-sig")
        self.assertIn(f"PROMPT_FILE={expected}", example.splitlines())


if __name__ == "__main__":
    unittest.main(verbosity=2)
