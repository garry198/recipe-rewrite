"""Тесты предпроверки перевода tools/translate_preflight.py (r19.3, без БД и API).
Запуск: python tests/test_translate_preflight.py
"""
import csv
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
import translate_preflight as tp  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("OK   " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        fails.append(name)


sample_rows = [
    {
        "id": 101,
        "recipe_id": 10,
        "locale": "en_US",
        "ingredients_list_variant": "\n".join([
            "1 cup dragonfruit puree",
            "2 sticks unsalted butter",
            "1 package cream cheese",
            "1 pinch sea salt",
            "2 cloves garlic",
            "salt to taste",
            "1-2 tsp cinnamon",
            "1/2 cup almond flour",
            "100 g walnuts",
        ]),
    }
]

with tempfile.TemporaryDirectory() as tmp:
    out_csv = Path(tmp) / "preflight_fr_FR_test.csv"
    stats = tp.run_preflight(sample_rows, "fr_FR", out_csv)

    check("preflight counts all 9 ingredient lines", stats["total_lines"] == 9, repr(stats))
    check("preflight writes CSV file", out_csv.is_file())

    with out_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))

    check("CSV header matches contract", rows[0] == ["id", "строка", "исходная мера", "результат", "причина"])
    by_line = {r[1]: r for r in rows[1:]}

    check("cup unknown product flagged and converted to ml/cl",
          "1 cup dragonfruit puree" in by_line
          and "чашка неизвестного продукта -> мл" in by_line["1 cup dragonfruit puree"][4]
          and "24 cl" in by_line["1 cup dragonfruit puree"][3])
    check("top_cup_words includes dragonfruit/puree",
          dict(stats["top_cup_words"]).get("dragonfruit") == 1)
    check("stick flagged",
          "2 sticks unsalted butter" in by_line and "stick" in by_line["2 sticks unsalted butter"][4])
    check("package flagged",
          "1 package cream cheese" in by_line and "package" in by_line["1 package cream cheese"][4])
    check("pinch flagged",
          "1 pinch sea salt" in by_line and "pinch" in by_line["1 pinch sea salt"][4])
    check("unknown unit cloves flagged",
          "2 cloves garlic" in by_line and "неизвестная единица" in by_line["2 cloves garlic"][4])
    check("missing measure flagged",
          "salt to taste" in by_line and "пропущенная мера" in by_line["salt to taste"][4])
    check("range flagged",
          "1-2 tsp cinnamon" in by_line and "диапазон" in by_line["1-2 tsp cinnamon"][4])
    check("fraction flagged",
          "1/2 cup almond flour" in by_line and "дробь" in by_line["1/2 cup almond flour"][4])

    # Проверка de_DE (без cl: 1 cup -> 240 ml)
    out_de = Path(tmp) / "preflight_de_DE_test.csv"
    tp.run_preflight(sample_rows, "de_DE", out_de)
    with out_de.open("r", encoding="utf-8-sig", newline="") as fh:
        de_rows = {r[1]: r for r in list(csv.reader(fh))[1:]}
    check("de_DE cup unknown converts to 240 ml (no cl)",
          "240 ml" in de_rows["1 cup dragonfruit puree"][3])

    # r20.3: проверка preflight на реальных строках из отчёта (477, 274, 950, 1356)
    report_rows = [
        {"id": 274, "recipe_id": 274, "locale": "en_US", "ingredients_list_variant": "1 cup crushed BBQ-flavored pork rinds"},
        {"id": 477, "recipe_id": 477, "locale": "en_US", "ingredients_list_variant": "3 1/4 cups peeled, seeded, and diced zucchini\n1/4 cup lemon juice"},
        {"id": 950, "recipe_id": 950, "locale": "en_US", "ingredients_list_variant": "1 cup cherry tomatoes, halved"},
        {"id": 1356, "recipe_id": 1356, "locale": "en_US", "ingredients_list_variant": "1 1/3 cups raw walnut halves"},
    ]
    for loc, liq_exp in (("de_DE", "60 ml"), ("fr_FR", "60 ml")):
        out_r20 = Path(tmp) / f"preflight_{loc}_r20.csv"
        tp.run_preflight(report_rows, loc, out_r20)
        with out_r20.open("r", encoding="utf-8-sig", newline="") as fh:
            r20_by_line = {r[1]: r for r in list(csv.reader(fh))[1:]}
        ns_loc = tp.load_locale_converter(loc)
        check(f"r20 preflight {loc}: 477 zucchini -> 390 g and not unknown cup",
              "3 1/4 cups peeled, seeded, and diced zucchini" in r20_by_line
              and r20_by_line["3 1/4 cups peeled, seeded, and diced zucchini"][3] == "390 g peeled, seeded, and diced zucchini"
              and "чашка неизвестного продукта" not in r20_by_line["3 1/4 cups peeled, seeded, and diced zucchini"][4])
        a274 = tp.analyze_ingredient_line("1 cup crushed BBQ-flavored pork rinds", ns_loc)
        check(f"r20 preflight {loc}: 274 pork rinds -> 50 g and not flagged",
              "1 cup crushed BBQ-flavored pork rinds" not in r20_by_line
              and a274["result"] == "50 g crushed BBQ-flavored pork rinds"
              and a274["reasons"] == [])
        a950 = tp.analyze_ingredient_line("1 cup cherry tomatoes, halved", ns_loc)
        check(f"r20 preflight {loc}: 950 cherry tomatoes -> 150 g and not flagged",
              "1 cup cherry tomatoes, halved" not in r20_by_line
              and a950["result"] == "150 g cherry tomatoes, halved"
              and a950["reasons"] == [])
        check(f"r20 preflight {loc}: 1356 walnut halves -> 145 g and not unknown cup",
              "1 1/3 cups raw walnut halves" in r20_by_line
              and r20_by_line["1 1/3 cups raw walnut halves"][3] == "145 g raw walnut halves"
              and "чашка неизвестного продукта" not in r20_by_line["1 1/3 cups raw walnut halves"][4])
        check(f"r20 preflight {loc}: 477 lemon juice stays {liq_exp}",
              liq_exp in r20_by_line["1/4 cup lemon juice"][3]
              and "чашка неизвестного продукта" in r20_by_line["1/4 cup lemon juice"][4])

# Проверка что translate_preflight.py не содержит записи в БД или вызовов API
src_tp = (HERE / "tools" / "translate_preflight.py").read_text(encoding="utf-8")
check("translate_preflight.py is SELECT-only without Gemini API calls",
      "SELECT " in src_tp
      and "INSERT " not in src_tp
      and "UPDATE " not in src_tp
      and "DELETE " not in src_tp
      and "genai" not in src_tp)

print(f"\nИТОГО translate_preflight: {'все тесты пройдены' if not fails else f'упало {len(fails)}: {fails}'}")
sys.exit(1 if fails else 0)
