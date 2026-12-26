"""Offline examples from book's hp_fiber_plan10 audit."""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_r39_safety_brand_checks import offline_functions
from checks import CHECKS_VERSION, source_overlap_check
from tools.wave_helper import format_console_summary, parse_run_log


STEAK = "Heat a large skillet over medium high heat. Once hot, add 1 tablespoon of the sesame oil."
PORK = "Pour half of the seasoning mixture over the vegetables and toss to coat evenly."
ONIONS = "Add the spring onions and sauté gently for "
PAIRS = [
    (10499, STEAK, STEAK.replace("medium high", "medium-high").replace("tablespoon", "tbsp")),
    (12623, PORK, PORK),
    (11071, ONIONS + "3–4 minutes until softened", ONIONS + "about 2 minutes, until tender"),
]


class SourceOverlapTests(unittest.TestCase):
    def test_10499_normalization(self):
        self.assertEqual(CHECKS_VERSION, "c15")
        label = source_overlap_check(STEAK.upper(), PAIRS[0][2])
        self.assertTrue(label.startswith("SOURCE_OVERLAP: 17 words (без стандартных фраз 15): "))
        long = source_overlap_check(STEAK * 4, STEAK * 4)
        self.assertLessEqual(len(long.split("): ")[1]), 120)

    def test_12623_structure(self):
        self.assertFalse(source_overlap_check(PORK, "Toss the vegetables with half the seasoning mixture."))
        self.assertFalse(source_overlap_check(PORK, " ".join(reversed(PORK.split()))))
        self.assertTrue(source_overlap_check(PORK, PORK, 14))
        self.assertFalse(source_overlap_check(PORK, PORK, 15))

    def test_exemptions(self):
        for text in ("Preheat the oven to 400°F. Season with salt and pepper.",
                     "Bring to a boil. Let cool. Serve warm. Store leftovers.",
                     "1 cup flour, 2 tbsp olive oil, 3 tsp salt and pepper",
                     "1/2 cup 8 oz 2 lb 3 minutes 350°F"):
            self.assertFalse(source_overlap_check(text, text), text)
        stock = "Season with salt and pepper. Let cool. Serve warm. Store leftovers."
        self.assertIn("8 words", source_overlap_check(stock + " Stop. " + ONIONS, stock + " Now " + ONIONS))

    def test_12623_warning_only(self):
        validate = offline_functions().validate_and_fix_rewrite
        ns = validate.__globals__
        for name in ("normalize_servings", "strip_recipe_refs", "merge_broken_lines",
                     "strip_nutrition_block", "build_sent_ingredients"):
            ns[name] = lambda x: x
        for name in ("normalize_vague_units", "neutralize_brands", "fix_metric_leftovers",
                     "fix_decimal_measures", "fix_poultry_word", "fix_safety_temps"):
            ns[name] = lambda *args: (args[-1], [])
        for name in ("fidelity_check", "prep_check", "recipe_ref_check", "form_check",
                     "style_check", "vague_units_check"):
            ns[name] = lambda *args: []
        ns["choose_target_servings"] = lambda servings, *a, **kw: servings
        src = dict(ingredients_list="oil", cooking_instructions=PORK, dish_name="Vegetables", serves=2)
        item = SimpleNamespace(**src, servings=2)
        before = vars(item).copy()
        warnings = validate(item, src)
        self.assertEqual(vars(item), before)
        self.assertIn(source_overlap_check(PORK, PORK), warnings)
        for mode in ("API", "CACHE"):
            log = f"[{mode}] ID 12623 | Порции: 2 -> 2\n"
            parsed = parse_run_log(log + f"t | WARNING | ID 12623 ({mode}): {warnings[0]}\n")
            self.assertEqual(parsed["processed_ids"], [12623])
            self.assertFalse(parsed["skipped"])
            for code in (0, 2):
                self.assertEqual(format_console_summary(parsed, ROOT, code),
                                 format_console_summary(parse_run_log(log), ROOT, code))

    def test_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pairs.csv"
            for sep in ",;":
                with path.open("w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.writer(stream, delimiter=sep)
                    writer.writerow(["id", "source_instructions", "rewrite_instructions"])
                    writer.writerows(PAIRS)
                proc = subprocess.run([sys.executable, ROOT / "tools/scan_source_overlap.py", path],
                                      check=True, capture_output=True, encoding="utf-8")
                rows = list(csv.reader(proc.stdout.splitlines(), delimiter=";"))
                self.assertEqual(rows[0], ["id", "слов", "фрагмент"])
                self.assertEqual([r[1] for r in rows[1:]], ["15", "14", "8"])
                for threshold, count in [(8, 3), (12, 2), (15, 1)]:
                    self.assertIn(f"≥{threshold}: {count}/3", proc.stderr)

    def test_prompt_v3_8(self):
        def lines(version):
            path = ROOT / f"prompts/desserts_rewrite_prompt_{version}.txt"
            return path.read_text(encoding="utf-8-sig").splitlines()
        new = lines("v3_8")
        rule = next(line for line in new if "Independence from source wording" in line)
        new.remove(rule)
        self.assertIn("six", new.pop())
        self.assertTrue(new[-1].startswith("FINAL CHECK"))
        self.assertEqual(new, lines("v3_7"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
