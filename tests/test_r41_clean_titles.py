"""Offline r41 checks."""
import ast
import csv
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.clean_titles import run, write_batches
from tools.clean_titles_rollback import rollback
from tools.name_normalize import clean_dish_title, normalize_dish_name


class Titles(unittest.TestCase):
    def test_save_titles(self):
        # Extract only the SQL builders and writers so module startup cannot load .env.
        path = Path(__file__).resolve().parents[1] / "rewr-transl.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {"build_adapt_insert_sql", "save_adapted_recipe",
                 "build_translate_insert_sql", "save_rewritten_recipe"}
        tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        ns = dict(hashlib=hashlib, normalize_dish_name=normalize_dish_name,
                  clean_dish_title=clean_dish_title, APP_MODE="translate",
                  TARGET_MARKET="US", TRANSLATE_STATUS="draft", TARGET_CURRENCY="USD")
        exec(compile(tree, str(path), "exec"), ns)
        db = Mock()
        data = SimpleNamespace(dish_name="Keto SOUP Recipe", cooking_instructions="Heat",
                               ingredients_list="Water", servings=2)
        ns["save_adapted_recipe"](db, dict(recipe_id=1, dish_name=data.dish_name),
                                  data, "mock", "US", "en_US", "draft")
        self.assertEqual(db.cursor().execute.call_args.args[1][4], "Soup")
        for locale, expected in [("en_US", "Soup"), ("de_DE", data.dish_name)]:
            ns["TARGET_LOCALE"] = locale
            ns["save_rewritten_recipe"](db, 1, data, "mock")
            self.assertEqual(db.cursor().execute.call_args.args[1][3], expected)

    def test_cleanup(self):
        for raw, expected in {
            "Easy Garlic Bread Recipe": "Easy Garlic Bread",
            "Garlic Bread, RECIPE": "Garlic Bread",
            "Fish AND Chips — recipe": "Fish AND Chips",
            "Keto Chicken Alfredo": "Chicken Alfredo",
            "Chocolate Keto Brownies": "Chocolate Brownies",
            "Keto-Friendly  BBQ Wings": "BBQ Wings",
            "kEtO friendly: Fish WITH Herbs": "Fish WITH Herbs",
            "Keto & Low-Carb Bread": "Low-Carb Bread",
            "Keto and Soup with Keto": "Soup",
            "Soup Recipe - Recipe": "Soup",
            "Ketchup Ketone Ketogenic": "Ketchup Ketone Ketogenic",
            "Recipe for Soup": "Soup",
            "Easy Egyptian Dukkah (Keto & Low-Carb)": "Easy Egyptian Dukkah (Low-Carb)",
            "Almond Flour Muffins (Keto, Gluten-Free)": "Almond Flour Muffins (Gluten-Free)",
            "Sugar-Free Chocolate Syrup (Keto, Low-Carb)": "Sugar-Free Chocolate Syrup (Low-Carb)",
            "Reuben Casserole {keto, Low-Carb}": "Reuben Casserole {Low-Carb}",
            "Pork Curry Slow Cooker Recipe (Keto, Paleo)": "Pork Curry Slow Cooker (Paleo)",
            "Gluten Free & Keto Bagels": "Gluten Free Bagels",
            "Low-Carb & Keto Naan Bread": "Low-Carb Naan Bread",
            "Paleo & Keto Ramen (With shirataki noodles!)": "Paleo Ramen (With shirataki noodles!)",
            "Low-Carb Pizza Casserole - Gluten Free & Keto!": "Low-Carb Pizza Casserole - Gluten Free!",
            "Chicken Parmesan Meatballs - Keto and Gluten Free": "Chicken Parmesan Meatballs - Gluten Free",
            "Chile Con Queso Dip | Keto": "Chile Con Queso Dip",
            "Healthy Chicken Tortilla Soup (Keto & GF)": "Healthy Chicken Tortilla Soup (GF)",
            "Caveman's Balls (keto energy balls recipe)": "Caveman's Balls (energy balls)",
            "Keto big breakfast recipe (keto fry up)": "big breakfast (fry up)",
            "Taco Salad Recipe (Low-Carb, Atkins)": "Taco Salad (Low-Carb, Atkins)",
            "Carrot Cake Recipe (Low-Carb, Sugar-Free)": "Carrot Cake (Low-Carb, Sugar-Free)",
            "Chili Recipe (Low-Carb Chili)": "Chili (Low-Carb Chili)",
            "Fudge Recipe With Cream Cheese": "Fudge With Cream Cheese",
            "Bacon Cheeseburger Soup - Instant Pot Recipe": "Bacon Cheeseburger Soup",
            "Keto GF AIP BLT DIY PB&J ABCD": "GF AIP BLT DIY PB&J ABCD",
            "KETO CHICKEN AND BBQ WINGS": "Chicken and BBQ Wings",
            "KETO GF AND AIP CHICKEN": "GF and AIP Chicken",
            "Soup (GF, , Keto, AIP) - and Rice": "Soup (GF, AIP) - Rice",
            "Recipe With Cream Cheese": "Cream Cheese",
            "Ketchup Ketone myKeto Recipes Recipe": "Ketchup Ketone myKeto Recipes",
            "Beat Keto-Flu with Homemade Electrolyte Drink": "Beat Flu with Homemade Electrolyte Drink",
            "Soup [GF, Keto, AIP] (Keto) {&, Keto-Friendly}": "Soup [GF, AIP]",
            "Soup " + "[{(Keto)}] / Recipe | " * 40 + "for Keto": "Soup",
        }.items():
            with self.subTest(raw=raw):
                self.assertEqual(clean_dish_title(raw), expected)
                self.assertEqual(clean_dish_title(expected), expected)

    def test_protection(self):
        for word in ("Box", "Book", "Card", "Collection", "Index"):
            name = f"Keto Recipe {word} for Kids"
            self.assertEqual(clean_dish_title(name), name)
        for word in ("", "X1", "Easy", "Best", "Quick", "Simple", "The", "Recipe"):
            name = f"Keto {word} Recipe"
            self.assertEqual(clean_dish_title(name), name)
        for locale in ("de_DE", "fr_FR"):
            self.assertEqual(clean_dish_title(" Keto  Recipe ", locale), " Keto  Recipe ")


class Bulk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("""CREATE TABLE recipe_rewrite
            (id INTEGER PRIMARY KEY, recipe_id, dish_name_variant, updated_at, market, locale, status)""")
        self.db.executemany("INSERT INTO recipe_rewrite VALUES (?, 99, ?, '2026-01-01', ?, ?, ?)", [
            (1, "Keto Soup", "US", "en_US", "active"),
            (2, "Soup", "US", "en_US", "active"),
            (3, "Fish Recipe", "US", "en_US", "active"),
            (4, "Keto Best", "US", "en_US", "active"),
            (5, "Keto Beef", "US", "en_US", "draft"),
            (6, "Keto Beef", "CA", "en_US", "active"),
            (7, "Keto Beef", "US", "fr_FR", "active"),
            (8, "Keto Beef", "US", "en_US", "archived"),
        ])
        self.db.commit()
        self.before = self.titles()

    def titles(self):
        return dict(self.db.execute("SELECT id, dish_name_variant FROM recipe_rewrite"))

    def test_preview(self):
        writes = self.db.total_changes
        self.assertEqual(run(self.db, root=self.root), dict(changed=2, duplicate_titles=1, protected=1))
        self.assertEqual(self.db.total_changes, writes)
        self.assertFalse((self.root / "backups").exists())
        with next(self.root.glob("logs/*[0-9].csv")).open(encoding="utf-8-sig") as stream:
            self.assertEqual([row["id"] for row in csv.DictReader(stream, delimiter=";")], ["1", "3", "4"])

    def test_duplicate_members_include_unselected_rows(self):
        self.db.execute("UPDATE recipe_rewrite SET dish_name_variant='soup' WHERE id=5")
        writes = self.db.total_changes
        result = run(self.db, root=self.root, ids={1}, include_draft=True)
        self.assertEqual(result["duplicate_titles"], 1)
        self.assertEqual(self.db.total_changes, writes)
        with next(self.root.glob("logs/*_dups.csv")).open(encoding="utf-8-sig") as stream:
            self.assertEqual(list(csv.reader(stream, delimiter=";")), [
                ["стало", "id", "recipe_id", "status"],
                ["Soup", "1", "99", "active"], ["Soup", "2", "99", "active"],
                ["soup", "5", "99", "draft"],
            ])

    def test_apply_and_restore(self):
        result = run(self.db, ids={1, 4, 5, 6, 7, 8}, root=self.root, apply=True)
        self.assertEqual(result["duplicate_titles"], 1)
        self.assertEqual(self.titles(), self.before | {1: "Soup"})
        path, = self.root.glob("backups/*.jsonl")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         dict(id=1, dish_name_variant="Keto Soup", updated_at="2026-01-01"))
        self.assertEqual(rollback(self.db, path)["restore"], 1)
        self.assertEqual(self.titles()[1], "Soup")
        rollback(self.db, path, apply=True)
        self.assertEqual(self.titles(), self.before)
        self.assertEqual(rollback(self.db, path)["restore"], 0)

    def test_draft_and_conflict(self):
        run(self.db, ids={5, 6, 7, 8}, root=self.root, apply=True, include_draft=True)
        self.assertEqual(self.titles(), self.before | {5: "Beef"})
        self.db.execute("UPDATE recipe_rewrite SET dish_name_variant='Steak' WHERE id=5")
        self.db.commit()
        result = rollback(self.db, next(self.root.glob("backups/*.jsonl")), apply=True, include_draft=True)
        self.assertEqual(result["skipped_ids"], [5])
        self.assertEqual(self.titles()[5], "Steak")

    def test_batch_conflict(self):
        with self.assertRaises(RuntimeError):
            write_batches(self.db, [(1, "Keto Soup", "Soup"), (3, "stale", "Fish")], False)
        self.assertEqual(self.titles(), self.before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
