"""Offline regression checks for r39."""
import ast
import csv
import io
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from checks import brand_check, safety_temp_check
from tools.wave_helper import format_console_summary, parse_run_log


def offline_functions():
    # Extract only pure validation and CSV code. Module startup reads .env.
    path = ROOT / "rewr-transl.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    names = {"validate_and_fix_rewrite", "init_csv_log", "append_csv_batch"}
    tree.body = [n for n in tree.body if
                 (isinstance(n, ast.FunctionDef) and n.name in names) or
                 (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "EXPECTED_CSV_HEADER")]
    ns = dict(globals(), LOGGER=Mock(), RewrittenRecipe=SimpleNamespace)
    exec(compile(tree, str(path), "exec"), ns)
    return SimpleNamespace(**ns)


class WarningTests(unittest.TestCase):
    def test_temperatures(self):
        for food, minimum in [("shrimp", 145), ("cod", 145), ("chicken breast", 165),
                              ("ground beef", 160), ("sausage", 160)]:
            with self.subTest(food=food):
                self.assertEqual([w.partition(":")[0] for w in safety_temp_check(food, "Cook.")],
                                 ["SAFETY_TEMP"])
                self.assertFalse(safety_temp_check(food, f"Cook to {minimum}°F."))
        self.assertTrue(safety_temp_check("shrimp", "Cook to 144°F."))
        for food in ["canned tuna", "smoked salmon", "raw tuna"]:
            self.assertFalse(safety_temp_check(food, "Heat the dressing."))
        self.assertFalse(safety_temp_check("salmon", "Slice and serve."))

    def test_yolks(self):
        for temp in (160, 165):
            self.assertTrue(safety_temp_check("egg", f"Cook to {temp}°F for a runny yolk."))
        self.assertFalse(safety_temp_check("egg", "Cook to 159°F for a runny yolk."))
        for phrase in ("liquid yolk", "soft-yolk", "jammy eggs", "yolks are still runny"):
            self.assertTrue(safety_temp_check("eggs", f"Cook to 160°F for {phrase}."))

    def test_unrelated_descriptions(self):
        for phrase in ("reduce the liquid", "avoid a runny sauce", "add jammy onions"):
            with self.subTest(phrase=phrase):
                self.assertFalse(safety_temp_check("stock", f"Heat to 160°F and {phrase}."))

    def test_brands(self):
        for term in ("Old Bay", "Sriracha", "Worcestershire", "ranch seasoning",
                     "prosciutto di Parma", "goats cheese"):
            for field in range(3):
                fields = ["", "", ""]
                fields[field] = term.swapcase()
                with self.subTest(term=term, field=field):
                    self.assertEqual([w.partition(":")[0] for w in brand_check(*fields)], ["BRAND"])
        self.assertFalse(brand_check("Bay leaves, Parmesan", ""))

    def test_validation_and_wave(self):
        validate = offline_functions().validate_and_fix_rewrite
        # Isolate the new warnings from unrelated automatic corrections.
        ns = validate.__globals__
        for name in ("normalize_servings", "strip_recipe_refs", "merge_broken_lines",
                     "strip_nutrition_block", "build_sent_ingredients"):
            ns[name] = lambda x: x
        for name in ("normalize_vague_units", "neutralize_brands", "fix_metric_leftovers",
                     "fix_decimal_measures", "fix_poultry_word"):
            ns[name] = lambda *args: (args[-1], [])
        for name in ("fidelity_check", "prep_check", "recipe_ref_check", "form_check",
                     "style_check", "vague_units_check"):
            ns[name] = lambda *args: []
        ns["choose_target_servings"] = lambda servings, *a, **kw: servings
        ns["fix_safety_temps"] = lambda food, method: (method, [])
        src = dict(ingredients_list="shrimp", cooking_instructions="Cook.", dish_name="Old Bay", serves=2)
        item = SimpleNamespace(**src, servings=2)
        before = vars(item).copy()
        warnings = validate(item, src)
        self.assertEqual(vars(item), before)
        self.assertCountEqual([w.partition(":")[0] for w in warnings], ["BRAND", "SAFETY_TEMP"])
        for mode in ("CACHE", "API"):
            log = f"[{mode}] ID 7 | Порции: 2 -> 2\n"
            base = parse_run_log(log)
            parsed = parse_run_log(log + "".join(f"t | WARNING | ID 7 ({mode}): {w}\n" for w in warnings))
            self.assertEqual(len(parsed["warnings"]), 2)
            self.assertEqual(parsed["processed_ids"], [7])
            self.assertEqual(parsed["skipped"], [])
            for code in (0, 2):
                self.assertEqual(format_console_summary(parsed, ROOT, code),
                                 format_console_summary(base, ROOT, code))

    def test_csv_rotation(self):
        app = offline_functions()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.csv"
            old = ";".join(k for k in app.EXPECTED_CSV_HEADER if k != "Warnings") + "\n"
            path.write_bytes(old.encode("utf-8-sig"))
            app.init_csv_log(path)
            self.assertEqual([p.read_bytes() for p in path.parent.glob("log.csv.bak_*")],
                             [old.encode("utf-8-sig")])
            app.append_csv_batch(path, [({"recipe_id": 7, "_csv_warnings": "a;b"}, None, 8, "ok")])
            app.init_csv_log(path)
            with path.open(encoding="utf-8-sig", newline="") as f:
                row, = csv.DictReader(f, delimiter=";")
            self.assertEqual([row[k] for k in ("Warnings", "recipe_id", "recipe_rewrite_id", "Status")],
                             ["a;b", "7", "8", "ok"])

    def test_scan(self):
        result = subprocess.run([sys.executable, ROOT / "tools/scan_safety_brand.py",
                                 ROOT / "tests/fixtures/r42.csv"], capture_output=True,
                                encoding="utf-8", check=True)
        rows = list(csv.reader(io.StringIO(result.stdout), delimiter=";"))
        self.assertCountEqual([(rid, label) for rid, label, reason in rows],
                              [("1", "SAFETY_TEMP"), ("1", "BRAND"), ("6", "SAFETY_TEMP"),
                               ("8", "SAFETY_TEMP"), ("10", "SAFETY_TEMP"), ("14", "BRAND")])
        self.assertTrue(all(reason.strip() for _, _, reason in rows))


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
