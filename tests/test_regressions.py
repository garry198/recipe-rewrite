"""Регрессионные тесты на реальных случаях из логов. Запуск:  python tests/test_regressions.py [путь_к_скрипту]
Не требует БД, Gemini и .env: функции вырезаются из скрипта по маркерам."""
import os, re, sys
from fractions import Fraction

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # корень репозитория
SCRIPT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "rewr-transl.py")
src = open(SCRIPT, encoding="utf-8").read()
import math
import hashlib
from collections import Counter
from pathlib import Path
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
ns = {
    "re": re, "Fraction": Fraction, "os": os, "Counter": Counter, "math": math,
    "hashlib": hashlib, "Path": Path, "BASE_DIR": Path(HERE), "yaml": yaml,
    "BaseModel": BaseModel, "ConfigDict": ConfigDict, "Field": Field, "ValidationError": ValidationError,
    "APP_MODE": "translate", "TARGET_LOCALE": "fr_FR", "THINKING_LEVEL": "low",
    "UNITS_VERSION": "u2", "SCALE_VERSION": "s20", "CHECKS_VERSION": "c9",
}
exec(src[src.index("_METRIC_LEAD_RE"): src.index("# ================= UNITS_FR")], ns)           # math + merge
exec(src[src.index("_BRAND_RE ="): src.index("def build_sent_ingredients")], ns)                   # multi-variant, no-qty
exec("RESCALE_TARGET_SERVINGS=4\nRESCALE_ONLY_IF_MORE_THAN=8\nRESCALE_MAX_DIVISOR=2.5\n"
     + src[src.index("def target_servings_for"): src.index("def build_sent_ingredients")], ns)
exec(src[src.index('AUTO_FIX_PREP ='): src.index("def validate_and_fix_rewrite")], ns)                       # авто-подготовка
exec(src[src.index("# ================= UNITS_FR"): src.index("# ================= СХЕМЫ ДАННЫХ")], ns)      # units (перевод)
exec(src[src.index("def generate_run_hash"): src.index("def row_fingerprint")], ns)                         # run_hash
sys.path.insert(0, HERE)
import checks as C

sc, mb = ns["scale_recipe"], ns["merge_broken_lines"]
fails = []

def check(name, got, want):
    ok = (want in got) if isinstance(want, str) else want(got)
    print(("OK   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name); print("     got:", repr(got))

# --- масштабирование: единицы и составные меры (4947, 4964, 4983)
check("tsps -> 3/4 tsp (4947)", sc("1 1/2 tsps ground cumin", "", 0.5)[0], "3/4 tsp ground cumin")
check("C. -> cup", sc("1 C. chicken broth", "", 0.5)[0], "1/2 cup chicken broth")
check("cup plus tbsp (4964)", sc("3/4 cup plus 2 tbsp low carb sugar substitute", "", 0.5714)[0], "1/2 cup low carb")
check("grams + US в скобке (4983)", mb("7-9 grams grass-fed gelatin (about 2 tsp or a bit more)"), "2 tsp grass-fed gelatin")
# --- юникод-дроби (5009, 5014, 4781)
check("¼ cup", sc("¼ cup sliced almonds", "", 0.5)[0], "2 tbsp sliced almonds")
check("1½ tsp", sc("1½ tsp vanilla", "", 0.5)[0], "3/4 tsp vanilla")
# --- яйца и скобки (4640)
egg = sc("1 large Egg (or ~2 tbsp additional butter, ghee, or coconut oil)", "", 0.5)[0]
check("яйцо в ложки, скобка цела", egg, lambda t: t.startswith("1 1/2 tbsp beaten egg (or") and t.count("(") == t.count(")"))
# --- масло для фритюра (4507) и не-фритюр (4485)
check("масло фритюра не масштабируется", sc("1 1/2 cups avocado oil", "Heat oil to 1 1/2 inches deep.", 0.4)[0], "1 1/2 cups avocado oil")
check("fry the bacon не замораживает масло", sc("1/4 cup olive oil", "Fry the bacon.", 0.5)[0], "2 tbsp olive oil")
# --- граммы без US-эквивалента (5382), щепотка не делится (5396)
check("60 grams -> 2 oz (5382)", mb("60 grams macadamia nuts"), "2 oz macadamia nuts")
check("500 grams -> 1 lb", mb("500 grams ground beef"), "1 lb ground beef")
check("4 grams не трогаем", mb("4 grams gelatin"), "4 grams gelatin")
check("1 pinch salt не делится", sc("1 pinch salt", "", 0.5)[0], "1 pinch salt")
# --- нормы на штуку не масштабируются
check("per-portion в методе", sc("2 cups beef", "Top each taco with 2 tbsp salsa.", 0.5)[1], "2 tbsp salsa")
check("общее количество в методе", sc("2 cups beef", "Stir in 1 cup beef.", 0.5)[1], "1/2 cup beef")
# --- склейка строк (4482 / 4497)
check("склейка обрыва скобки", mb("3 lb chuck roast (or beef brisket\ntrimmed and cut)\n1 tbsp oil"), "(or beef brisket trimmed and cut)\n1 tbsp oil")
check("не склеивать со строкой-количеством (4497)", mb("1.5 lb Pork ( (tenderloin\n1/3 cup olive oil\n3 tbsp lemon juice").count("\n"), lambda n: n == 2)
# --- авто-добавление шага подготовки вместо повторного запроса (8044)
_ing = "1 medium cucumber, peeled and seeded\n2 cloves garlic, minced\n1 can artichoke hearts, drained"
_new, _ = ns["auto_fix_prep"](_ing, "Mix well.", ["drain", "peel", "seed", "mince"])
check("auto_fix_prep закрывает проверки", (C.prep_check(_ing, _new), C.form_check(_ing, _new)), lambda x: x[0] == [] and "mince" not in x[1])
check("зубчик чеснока не делится (8045)", sc("1 clove garlic, minced", "", 0.5)[0], "1 clove garlic, minced")
check("3.5 oz -> 3 1/2 oz", mb("100 g ricotta cheese (3.5 oz)"), "3 1/2 oz ricotta cheese")
# --- мл/кг/десятичные в источнике и в результате (8515, 8552, 8584, 8658)
check("500 ml -> 2 cups (8515)", mb("500 ml heavy cream"), "2 cups heavy cream")
check("1 kg -> 2 1/4 lb (8653)", mb("1 kg raw pork belly"), "2 1/4 lb raw pork belly")
check("250 g each -> 9 oz each (8658)", ns["fix_metric_leftovers"]("4 salmon fillets, 250 g each")[0], "9 oz each")
check("2.2 lb -> 2 1/4 lb (8552)", ns["fix_decimal_measures"]("2.2 lb chicken")[0], "2 1/4 lb chicken")
check("13.5 oz -> 13 1/2 oz (8584)", ns["fix_decimal_measures"]("1 can milk, 13.5 oz")[0], "13 1/2 oz")
check("'Optional:' не даёт ложного fidelity", C.fidelity_check("Optional: 4 tbsp butter", "4 tbsp butter, optional"), lambda x: x == [])
# --- v21: упаковки canned, «+», бренды, ссылки (8824, 8902, 8809, 8930, 8948)
check("canned не считается упаковкой (8824)", sc("1 cup canned diced green chiles", "", 0.5)[0], "1/2 cup canned diced green chiles")
check("1/4 cup + 2 tbsp (8902)", sc("1/4 cup + 2 tbsp olive oil", "", 0.5)[0], "3 tbsp olive oil")
check("2 tbsp + 1 tsp не превращается в 1 tbsp", sc("2 tbsp + 1 tsp cacao butter", "", 0.5)[0], "3 1/2 tsp cacao butter")
_b = mb("1/2 cup granulated Swerve (100 g)\n1 tbsp Sukrin Gold, Swerve or erythritol (10 g)\n1/4 cup oil [https://amzn.to/1ikukTk] (75 ml)")
check("бренды и ссылки убраны", _b, lambda x: "Swerve" not in x and "Sukrin" not in x and "amzn" not in x)
check("fidelity понимает сумму строк (8787)", C.fidelity_check("1/2 cup coconut butter\n1/2 cup coconut butter", "1 cup coconut butter"), lambda x: x == [])
check("fidelity понимает stick -> cup", C.fidelity_check("1 stick butter", "1/2 cup butter"), lambda x: x == [])
# --- v22: устойчивая проверка количеств и варианты рецепта (8911, 8973, 4563, 9034)
nq = ns["no_quantity_ratio"]
check("HTML <li> считается с количеством", nq("<li>1 cup flour</li>\n<li><span>2</span> eggs</li>")[0], lambda r: r == 0)
check("чекбоксы ▢ ☐ • не мешают", nq("▢ 1 cup flour\n☐ 2 eggs\n• 1/2 tsp salt")[0], lambda r: r == 0)
check("about/(8 oz)/словесные числа", nq("about 1 cup flour\n(8 oz) cream cheese\ntwo eggs\na pinch of salt")[0], lambda r: r == 0)
check("список без количеств", nq("flour\neggs\nsalt\nbutter")[0], lambda r: r == 1.0)
d = ns["multi_variant_dups"]
check("слои (8911) не варианты", len(d("1/2 cup butter\n1 cup flour\n1/4 cup sweetener\n1 tsp cinnamon\n2 tbsp butter\n2 tbsp sweetener\n1/2 tsp cinnamon")), lambda n: n < 2)
check("чизкейк (8973) не варианты", len(d("16 oz cream cheese\n1/2 cup allulose\n1 tsp vanilla\n8 oz cream cheese\n1/4 cup allulose\n1/2 tsp vanilla")), lambda n: n < 2)
check("бейглы (4563) — варианты", len(d("1 1/2 cups almond flour\n2 large eggs\n2 1/2 cups mozzarella cheese (must be\n2 oz cream cheese\n1/2 cup coconut flour\n3 large eggs\n2 1/2 cups shredded mozzarella cheese\n2 oz cream cheese")), lambda n: n >= 2)
# --- порции
t = ns["target_servings_for"]
check("порции 12->8, 8->8, 9->4, 6->6, 20->8", (t(12), t(8), t(9), t(6), t(20)), lambda x: x == (8, 8, 4, 6, 8))

def test_target_servings_threshold8():
    _saved = (ns["RESCALE_TARGET_SERVINGS"], ns["RESCALE_ONLY_IF_MORE_THAN"], ns["RESCALE_MAX_DIVISOR"])
    try:
        ns["RESCALE_TARGET_SERVINGS"] = 4
        ns["RESCALE_ONLY_IF_MORE_THAN"] = 8
        ns["RESCALE_MAX_DIVISOR"] = 2.5
        got = {n: t(n) for n in (6, 7, 8, 9, 10, 11, 16, 20, 24, 32)}
        want = {6: 6, 7: 7, 8: 8, 9: 4, 10: 4, 11: 8, 16: 8, 20: 8, 24: 16, 32: 16}
        check("test_target_servings_threshold8", got, lambda g: g == want)
    finally:
        ns["RESCALE_TARGET_SERVINGS"], ns["RESCALE_ONLY_IF_MORE_THAN"], ns["RESCALE_MAX_DIVISOR"] = _saved

test_target_servings_threshold8()
# --- источник без количеств / варианты
check("источник без количеств", ns["no_quantity_ratio"]("olive oil\nground beef\nsalt\nonion\nbroth")[0], lambda r: r >= 0.7)
check("варианты в одном списке (4563)", len(ns["multi_variant_dups"]("1 cup almond flour\n2 eggs\n2 cups mozzarella\n2 oz cream cheese\n1 tbsp baking powder\n1/2 cup coconut flour\n3 eggs\n2 cups mozzarella cheese\n2 oz cream cheese\n1 tbsp baking powder")), lambda n: n >= 3)
# --- перевод (units)
def tr(x):
    m = {}; return ns["restore_units"](ns["protect_units"](x, m), m)
check("350°F -> 180°C", tr("Bake at 350°F."), "180°C")
check("8 oz -> 225 g", tr("8 oz cream cheese"), "225 g")
check("1/2 inch -> 1 cm", tr("1/2 inch thick"), "1 cm")
check("5- to 6-quart", tr("a 5- to 6-quart pot"), "l pot")
# --- checks.py
check("fidelity понимает tsps/¼", C.fidelity_check("1 1/2 tsps cumin\n¼ cup nuts", "1 1/2 tsp cumin\n1/4 cup nuts"), lambda x: x == [])
check("безопасная температура курицы", C.fix_safety_temps("1 lb ground chicken", "Cook until the internal temperature reaches 160°F.")[0], "165°F")
check("ссылка на рецепт в списке", C.strip_recipe_refs("1/2 recipe fresh salsa"), "prepared fresh salsa, for serving")
check("style_check poultry", C.style_check("1 lb chicken", "Cook the poultry.", ""), lambda x: len(x) == 1)
check("run_hash unchanged (r04.3)", ns["generate_run_hash"]("TEST_PROMPT", "gemini-3.8-flash", "4/8/2.5"), lambda h: h == "c31fc268")
# --- r16.4: эталонные хэши при дефолтных настройках .env и смена при изменении политики масштабирования
_h_ref = [
    ns["generate_run_hash"]("PROMPT_A", "gemini-3.8-flash", 4),
    ns["generate_run_hash"]("PROMPT_B", "gemini-3.8-flash", 6),
    ns["generate_run_hash"]("PROMPT_C", "gemini-3.8-flash", 8),
]
check("r16.4: run_hash default matches baseline for 3 configs", _h_ref, lambda hs: hs == ["a916a1d9", "ccb87706", "63061b23"])
_saved_pol = (
    ns.get("RESCALE_SKIP_BAKEWARE", True),
    ns.get("RESCALE_SKIP_PAREN_QTY", True),
    ns.get("RESCALE_MAX_DIVISOR", 2.5),
    ns.get("RESCALE_ONLY_IF_MORE_THAN", 8),
)
try:
    ns["RESCALE_SKIP_BAKEWARE"] = False
    check("r16.4: changing RESCALE_SKIP_BAKEWARE changes run_hash",
          ns["generate_run_hash"]("PROMPT_A", "gemini-3.8-flash", 4), lambda h: h != _h_ref[0])
    ns["RESCALE_SKIP_BAKEWARE"] = True
    ns["RESCALE_SKIP_PAREN_QTY"] = False
    check("r16.4: changing RESCALE_SKIP_PAREN_QTY changes run_hash",
          ns["generate_run_hash"]("PROMPT_A", "gemini-3.8-flash", 4), lambda h: h != _h_ref[0])
    ns["RESCALE_SKIP_PAREN_QTY"] = True
    ns["RESCALE_MAX_DIVISOR"] = 3.0
    check("r16.4: changing RESCALE_MAX_DIVISOR changes run_hash",
          ns["generate_run_hash"]("PROMPT_A", "gemini-3.8-flash", 4), lambda h: h != _h_ref[0])
    ns["RESCALE_MAX_DIVISOR"] = 2.5
    ns["RESCALE_ONLY_IF_MORE_THAN"] = 10
    check("r16.4: changing RESCALE_ONLY_IF_MORE_THAN changes run_hash",
          ns["generate_run_hash"]("PROMPT_A", "gemini-3.8-flash", 4), lambda h: h != _h_ref[0])
finally:
    (ns["RESCALE_SKIP_BAKEWARE"], ns["RESCALE_SKIP_PAREN_QTY"],
     ns["RESCALE_MAX_DIVISOR"], ns["RESCALE_ONLY_IF_MORE_THAN"]) = _saved_pol

# --- r16.2: NBSP и узкие пробелы + защита от ZeroDivisionError и KeyError на fl oz
check("r16.2: NBSP 1\\u00a01/2 cups scales identically",
      sc("1\u00a01/2 cups almond flour", "", 0.5)[0], lambda x: x == sc("1 1/2 cups almond flour", "", 0.5)[0])
check("r16.2: narrow space 1\\u202f1/2 cups scales identically",
      sc("1\u202f1/2 cups almond flour", "", 0.5)[0], lambda x: x == sc("1 1/2 cups almond flour", "", 0.5)[0])
check("r16.2: 1/0 cup does not crash scale_recipe",
      sc("1/0 cup water", "", 0.5)[0], "1/0 cup water")
check("r16.2: 1/0 cup does not crash fidelity_check",
      C.fidelity_check("1/0 cup water", "1/0 cup water"), lambda x: x == [])
check("r16.2: 2 fl\\u00a0oz with NBSP does not raise KeyError in fidelity_check",
      C.fidelity_check("2 fl\u00a0oz heavy cream", "2 fl oz heavy cream"), lambda x: x == [])

# --- r16.7: конфликт ведущей метрики и US-меры >15% (4944)
_m4944 = mb("500 g ground pork, I used 20% fat (1.1 oz)")
check("r16.7 (4944): metric conflict 500 g vs 1.1 oz -> 1.1 lb",
      _m4944, lambda x: x.startswith("1.1 lb ground pork"))
check("r16.7 (4944): fidelity_check accepts 1.1 lb",
      C.fidelity_check(_m4944, _m4944), lambda x: x == [])
# --- r06.12: prep_check 'seed' в перечислении (1053)
check("prep_check seed с запятой (1053)", C.prep_check("1/4 cup roasted red pepper, peeled, seeded, and chopped", "Peel, seed, and chop 1/4 cup roasted red pepper."), lambda x: x == [])
check("prep_check seed отсутствует", C.prep_check("1/4 cup roasted red pepper, peeled, seeded, and chopped", "Peel and chop 1/4 cup roasted red pepper."), lambda x: "seed" in x)
check("prep_check sesame seeds не ложное", C.prep_check("1 tbsp sesame seeds", "Sprinkle on top."), lambda x: x == [])
check("prep_check seed без запятой", C.prep_check("1/4 cup roasted red pepper, peeled, seeded, and chopped", "Peel, seed and chop 1/4 cup roasted red pepper."), lambda x: x == [])

# --- r20: поиск cup_grams после запятой/скобок + новые граммовки для книги (de_DE и fr_FR)
_LOCALE_NS = {}
for _loc in ("fr_FR", "de_DE"):
    _lns = {
        "re": re, "math": math, "Path": Path, "BASE_DIR": Path(HERE), "TARGET_LOCALE": _loc,
        "yaml": yaml, "BaseModel": BaseModel, "ConfigDict": ConfigDict, "Field": Field, "ValidationError": ValidationError,
    }
    exec(src[src.index("# ================= UNITS_FR"): src.index("# ================= СХЕМЫ ДАННЫХ")], _lns)
    _LOCALE_NS[_loc] = _lns


def _tr_loc(loc: str, text: str) -> str:
    m = {}
    prot = _LOCALE_NS[loc]["protect_units"](text, m)
    return _LOCALE_NS[loc]["restore_units"](prot, m)


# r20.1: кейс с запятой (477), скобки, граница следующей меры
for _loc in ("de_DE", "fr_FR"):
    check(f"r20.1 (477) {_loc}: zucchini after comma -> 390 g",
          _tr_loc(_loc, "3 1/4 cups peeled, seeded, and diced zucchini"),
          lambda x: x == "390 g peeled, seeded, and diced zucchini")
    check(f"r20.1 {_loc}: parens ignored in second pass",
          _tr_loc(_loc, "1 cup (packed) spinach"),
          lambda x: x == "30 g (packed) spinach")
    check(f"r20.1 {_loc}: water (or almond milk) stays ml/cl",
          _tr_loc(_loc, "1 cup water (or butter)"),
          lambda x: x.startswith(("240 ml ", "24 cl ")))
    check(f"r20.1 {_loc}: water before second cup measure does not leak allulose",
          _tr_loc(_loc, "1 cup of water with 1 and 3/4 cups of granular allulose."),
          lambda x: x.startswith(("1 cup", "240 ml of water", "24 cl of water")))

# r20.2: все 23 новые записи cup_grams для de_DE и fr_FR
_R20_CUP_CASES = [
    ("1 cup cherry tomatoes, halved", "150 g cherry tomatoes, halved"),
    ("1 cup grape tomatoes, halved lengthwise", "150 g grape tomatoes, halved lengthwise"),
    ("1 cup finely chopped Roma tomatoes", "180 g finely chopped Roma tomatoes"),
    ("1 cup diced tomatoes", "160 g diced tomatoes"),
    ("1 cup crushed BBQ-flavored pork rinds", "50 g crushed BBQ-flavored pork rinds"),
    ("1 cup dill pickle slices", "140 g dill pickle slices"),
    ("1 cup lupini beans", "165 g lupini beans"),
    ("1 cup diced jicama", "130 g diced jicama"),
    ("1 cup cooked chickpeas", "165 g cooked chickpeas"),
    ("1 cup raw walnut halves", "110 g raw walnut halves"),
    ("1 cup fresh tarragon leaves, chopped", "16 g fresh tarragon leaves, chopped"),
    ("1 cup chopped chives", "50 g chopped chives"),
    ("1 cup fresh cranberries", "100 g fresh cranberries"),
    ("1 cup black currants", "110 g black currants"),
    ("1 cup sliced olives", "135 g sliced olives"),
    ("1 cup roasted pepitas", "130 g roasted pepitas"),
    ("1 cup mixed seeds", "140 g mixed seeds"),
    ("1 cup plain Greek yogurt", "245 g plain Greek yogurt"),
    ("1 cup sour cream", "240 g sour cream"),
    ("1 cup cooked chicken, shredded", "140 g cooked chicken, shredded"),
    ("1 cup diced mango", "165 g diced mango"),
    ("1 cup chopped artichoke hearts", "170 g chopped artichoke hearts"),
    ("1 cup mayonnaise", "225 g mayonnaise"),
]
for _loc in ("de_DE", "fr_FR"):
    for _inp, _exp in _R20_CUP_CASES:
        check(f"r20.2 {_loc}: {_inp}", _tr_loc(_loc, _inp), lambda x, want=_exp: x == want)

# r20.2: порядок специфичных записей против общих и сохранение жидкостей в мл/cl
for _loc in ("de_DE", "fr_FR"):
    check(f"r20.2 order {_loc}: walnuts 115 before walnut 110",
          _tr_loc(_loc, "1 cup chopped walnuts"), lambda x: x == "115 g chopped walnuts")
    check(f"r20.2 order {_loc}: sesame seeds 145 before seeds 140",
          _tr_loc(_loc, "1 cup sesame seeds"), lambda x: x == "145 g sesame seeds")
    check(f"r20.2 order {_loc}: chia seeds 170 before seeds 140",
          _tr_loc(_loc, "1 cup chia seeds"), lambda x: x == "170 g chia seeds")
    check(f"r20.2 order {_loc}: pumpkin seeds 130 before seeds 140",
          _tr_loc(_loc, "1 cup pumpkin seeds"), lambda x: x == "130 g pumpkin seeds")
    check(f"r20.2 liquids {_loc}: lemon juice stays ml/cl",
          _tr_loc(_loc, "1/4 cup lemon juice"), lambda x: x in ("60 ml lemon juice", "6 cl lemon juice"))
    check(f"r20.2 liquids {_loc}: balsamic vinegar stays ml/cl",
          _tr_loc(_loc, "1/2 cup balsamic vinegar"), lambda x: x in ("120 ml balsamic vinegar", "12 cl balsamic vinegar"))

# r22.1: идентичность таблиц из locales/units.yaml и неизменность версий и run_hash
_EXP_UF = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}
_EXP_BASE = {
    "tsp": ("v", 1), "tbsp": ("v", 3), "cup": ("v", 48), "cups": ("v", 48),
    "oz": ("w", 1), "lb": ("w", 16), "lbs": ("w", 16), "floz": ("v", 6), "": ("n", 1),
    "stick": ("v", 24), "pint": ("v", 96), "quart": ("v", 192),
}
_EXP_ALIAS = {
    "tsps": "tsp", "teaspoon": "tsp", "teaspoons": "tsp", "tbsps": "tbsp", "tablespoon": "tbsp",
    "tablespoons": "tbsp", "c.": "cup", "ounce": "oz", "ounces": "oz", "pound": "lb", "pounds": "lb",
    "sticks": "stick", "pints": "pint", "pt": "pint", "quarts": "quart", "qt": "quart",
}
_EXP_TSP_PER = {"tsp": Fraction(1), "tbsp": Fraction(3), "cup": Fraction(48)}
_EXP_CUP_GRID = [Fraction(0), Fraction(1, 4), Fraction(1, 3), Fraction(1, 2), Fraction(2, 3), Fraction(3, 4), Fraction(1)]
_EXP_QUARTERS = [Fraction(i, 4) for i in range(5)]
_EXP_HALVES = [Fraction(0), Fraction(1, 2), Fraction(1)]
_EXP_TSP_OPTS = [Fraction(1, 8), Fraction(1, 4), Fraction(1, 2), Fraction(3, 4)] + [Fraction(i, 4) for i in range(4, 25)]
_EXP_CUP_TBSP = [Fraction(4), Fraction(16, 3), Fraction(8), Fraction(32, 3), Fraction(12), Fraction(16)]

check("r22.1 checks._UF == _EXP_UF", C._UF, lambda d: d == _EXP_UF)
check("r22.1 checks._BASE == _EXP_BASE", C._BASE, lambda d: d == _EXP_BASE)
check("r22.1 checks._UNIT_ALIAS == _EXP_ALIAS", C._UNIT_ALIAS, lambda d: d == _EXP_ALIAS)
check("r22.1 rewr._UNI_FRAC == _EXP_UF", ns["_UNI_FRAC"], lambda d: d == _EXP_UF)
check("r22.1 rewr._TSP_PER == _EXP_TSP_PER", ns["_TSP_PER"], lambda d: d == _EXP_TSP_PER)
check("r22.1 rewr._CUP_GRID", ns["_CUP_GRID"], lambda d: d == _EXP_CUP_GRID)
check("r22.1 rewr._QUARTERS", ns["_QUARTERS"], lambda d: d == _EXP_QUARTERS)
check("r22.1 rewr._HALVES", ns["_HALVES"], lambda d: d == _EXP_HALVES)
check("r22.1 rewr._TSP_OPTS", ns["_TSP_OPTS"], lambda d: d == _EXP_TSP_OPTS)
check("r22.1 rewr._CUP_TBSP", ns["_CUP_TBSP"], lambda d: d == _EXP_CUP_TBSP)
check("r22.1 metric_us_conflict", ns["_UNITS_DATA"]["metric_us_conflict"], lambda d: (
    d["vol_ml"] == {"tsp": 4.929, "tsps": 4.929, "tbsp": 14.787, "tbsps": 14.787,
                    "fl oz": 29.574, "cup": 236.588, "cups": 236.588}
    and d["weight_g"] == {"oz": 28.3495, "lb": 453.592, "lbs": 453.592}
    and d["threshold"] == 0.15
))
check("r22.1 render_unit_names", ns["_UNITS_DATA"]["render_unit_names"],
      lambda d: d == {"tsp": "tsp", "tbsp": "tbsp", "oz": "oz", "floz": "fl oz", "lb": "lb"})
check("r22.1 egg_to_tbsp", ns["_UNITS_DATA"]["egg_to_tbsp"],
      lambda d: d == {"yolk": 1, "white": 2, "whole": 3})

_uv = re.search(r'^UNITS_VERSION\s*=\s*"([^"]+)"', src, re.M).group(1)
_sv = re.search(r'^SCALE_VERSION\s*=\s*"([^"]+)"', src, re.M).group(1)
check("r22.1 versions unchanged (u3/s23)", (_uv, _sv),
      lambda v: v == ("u3", "s23"))
_rh_ns = dict(ns, UNITS_VERSION=_uv, SCALE_VERSION=_sv, CHECKS_VERSION=C.CHECKS_VERSION)
exec(src[src.index("def generate_run_hash"): src.index("def row_fingerprint")], _rh_ns)
_got_rh = _rh_ns["generate_run_hash"]("prompt", "gemini-3.8-flash", 4)
_exp_rh = hashlib.md5(f"prompt|gemini-3.8-flash|4|translate|fr_FR|low|u3|s23|{C.CHECKS_VERSION}".encode()).hexdigest()[:8]
check("r22.1 run_hash current checks", _got_rh, lambda h: h == _exp_rh)
_rh_ns["CHECKS_VERSION"] += "-changed"
check("r22.1 run_hash depends on checks", _rh_ns["generate_run_hash"]("prompt", "gemini-3.8-flash", 4),
      lambda h: h != _got_rh)

print("\nИТОГО:", "все тесты пройдены" if not fails else f"упало {len(fails)}: {fails}")
sys.exit(1 if fails else 0)
