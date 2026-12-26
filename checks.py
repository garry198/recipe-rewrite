import re
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Any
import yaml

# Версия самих проверок — участвует в run_hash скрипта, чтобы при изменении
# логики кэш инвалидировался. Поднимайте при любой правке этого файла.
CHECKS_VERSION = "c15"


# ---------- 1. Проверка количеств в ингредиентах (рерайт) ----------
_QN = r"\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?"
_QU = r"tsps?|tbsps?|teaspoons?|tablespoons?|cups?|c\.|oz|ounces?|lbs?|pounds?|fl\s*oz|sticks?|pints?|pt|quarts?|qt"

STOCK_PHRASES = (
    "preheat the oven to", "preheat the oven", "season with salt and pepper",
    "bring to a boil", "let cool", "serve warm", "store leftovers",
    "in an airtight container", "in the refrigerator", "for up to",
    "reaches an internal temperature of", "reaches an internal temperature",
    "internal temperature of", "until cooked through",
    "rest for <number> minutes before slicing", "rest for <number> minutes before serving",
)
_STOCK_RE = re.compile(r"\b(?:" + "|".join(map(re.escape, STOCK_PHRASES)) + r")\b")
_FOOD_WORDS = set("""
salt kosher sea black pepper red white ground freshly sugar brown flour all purpose
butter unsalted milk cream heavy cheese parmesan mozzarella egg eggs water oil olive
extra virgin vegetable garlic onion onions powder cloves clove minced chopped fresh
lemon juice zest rind lime vinegar honey vanilla extract baking soda cinnamon paprika
chicken breast pork beef stock broth tomatoes tomato basil parsley cilantro ginger
carrots potatoes rice sesame seeds flakes nuts chocolate chips yogurt coconut sauce
soy dried oregano thyme cayenne cumin spinach asparagus zucchini cauliflower
""".split())
_MEASURE = re.compile(
    rf"(?:{_QU}|g|kg|ml|l|grams?|inches|inch|degrees?|fahrenheit|celsius|[fc]|"
    r"seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)", re.I
)
_WORD = re.compile(r"\d+(?:[./]\d+)?|[^\W\d_]+|[¼½¾⅓⅔⅛⅜⅝⅞]")


def _overlap_tokens(text):
    for match in _WORD.finditer(text or ""):
        word = match.group().casefold()
        if word[0].isnumeric():
            word = "<number>"
        elif _MEASURE.fullmatch(word):
            word = "<unit>"
        yield word, match.start(), match.end()


def instruction_sentences(text):
    """Half-open character ranges, excluding whitespace between sentences."""
    return [m.span() for m in re.finditer(r"\S.*?(?:(?<=[.!?])(?=\s)|(?=\s*(?:\n|\Z)))", text)]


def find_overlap_spans(source_instructions, rewrite_instructions, min_words=8):
    """Distinct maximal matches per alignment, including cross-sentence matches."""
    sentences = instruction_sentences(rewrite_instructions or "")
    positions = {}
    for i, (word, _, _) in enumerate(_overlap_tokens(source_instructions)):
        positions.setdefault(word, set()).add(i)
    tokens = list(_overlap_tokens(rewrite_instructions))
    labels = ["minutes" if rewrite_instructions[a:b].casefold() in {"minute", "minutes"}
              else word for word, a, b in tokens]
    previous = {}
    spans = {}
    for j, (word, _, end) in enumerate(tokens):
        current = {}
        for i in positions.get(word, ()):
            size = current[i] = previous.get(i - 1, 0) + 1
            if size < min_words or (j + 1 < len(tokens) and i + 1 in positions.get(tokens[j + 1][0], ())):
                continue
            start = j + 1 - size
            words = " ".join(labels[start:j + 1])
            rest = [w for w in _STOCK_RE.sub(" ", words).split()
                    if w not in {"<number>", "<unit>", "minutes"}]
            if len(rest) >= min_words and set(rest) - _FOOD_WORDS - {"and", "of", "for", "to"}:
                begin = tokens[start][1]
                spans[begin, end] = dict(start=begin, end=end, words=len(rest), raw_words=size,
                    sentences=[k for k, (a, b) in enumerate(sentences) if a < end and begin < b])
        previous = current
    return list(spans.values())


def _best_overlap(source_instructions, rewrite_instructions):
    spans = find_overlap_spans(source_instructions, rewrite_instructions, 1)
    if not spans:
        return 0, 0, ""
    best = max(spans, key=lambda s: s["words"])
    fragment = rewrite_instructions[best["start"]:best["end"]]
    return best["words"], best["raw_words"], " ".join(fragment.split())[:120]


def longest_source_overlap(source_instructions: str, rewrite_instructions: str) -> tuple[int, str]:
    size, _, fragment = _best_overlap(source_instructions, rewrite_instructions)
    return size, fragment


def source_overlap_check(source_instructions: str, rewrite_instructions: str, min_words: int = 8) -> str:
    size, raw, fragment = _best_overlap(source_instructions, rewrite_instructions)
    if not size or size < min_words:
        return ""
    return f"SOURCE_OVERLAP: {raw} words (без стандартных фраз {size}): {fragment}"

_LEAD = re.compile(
    rf"^\s*(?P<n>{_QN})(?:\s*(?:-|to)\s*(?P<n2>{_QN}))?(?![\d%/])\s*(?P<u>{_QU})?(?:\b|(?<=\.))",
    re.I,
)

_UNITS_DATA_CACHE: dict[str, Any] | None = None


def load_units_data(base_dir: Path | None = None) -> dict[str, Any]:
    """Загружает справочник данных единиц измерения из locales/units.yaml."""
    global _UNITS_DATA_CACHE
    if _UNITS_DATA_CACHE is not None and base_dir is None:
        return _UNITS_DATA_CACHE
    root = base_dir if base_dir is not None else Path(__file__).resolve().parent
    path = root / "locales" / "units.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Файл справочника единиц не найден: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Некорректный формат YAML в {path}: ожидается словарь верхнего уровня.")
    if base_dir is None:
        _UNITS_DATA_CACHE = raw
    return raw


_UNITS_DATA = load_units_data()

_BASE: dict[str, tuple[str, int]] = {
    k: (str(v[0]), int(v[1])) for k, v in _UNITS_DATA["checks_base_units"].items()
}


_UNIT_ALIAS: dict[str, str] = {
    str(k): str(v) for k, v in _UNITS_DATA["checks_unit_aliases"].items()
}


_UNICODE_SPACES_RE = re.compile(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")


def _norm_spaces(text: str | None) -> str:
    if not text:
        return text or ""
    return _UNICODE_SPACES_RE.sub(" ", text)


def _fr(s: str) -> Fraction | None:
    s = _norm_spaces(s).strip()
    try:
        if " " in s:
            w, f = s.split(None, 1)
            return Fraction(w) + Fraction(f)
        return Fraction(s)
    except (ZeroDivisionError, ValueError):
        return None


def _lead_qty(line: str) -> str | None:
    """'1 1/2 cups x' и '1.5 cup x' дают одинаковый ключ; 32 oz == 2 lb."""
    m = _LEAD.match(_norm_spaces(line))
    if not m:
        return None
    u = re.sub(r"\s+", "", (m.group("u") or "").lower())
    u = _UNIT_ALIAS.get(u, u)
    base = _BASE.get(u)
    if base is None:
        return None
    kind, k = base
    vals: list[str] = []
    for x in (m.group("n"), m.group("n2")):
        if not x:
            continue
        fv = _fr(re.sub(r"\s+", " ", x))
        if fv is None:
            return None
        vals.append(str(fv * k))
    return f"{kind}:" + "-".join(vals)


_UF: dict[str, str] = {
    str(k): str(v) for k, v in _UNITS_DATA["unicode_fractions"].items()
}


def _nf(text: str) -> str:
    text = _norm_spaces(text)
    text = re.sub(r"(\d)([½¼¾⅓⅔⅛])", lambda m: f"{m.group(1)} {_UF[m.group(2)]}", text)
    return re.sub(r"[½¼¾⅓⅔⅛]", lambda m: _UF[m.group(0)], text)


def _explain_merges(missing: list[str], added: list[str]) -> tuple[list[str], list[str]]:
    """Склейка одинаковых ингредиентов: два-четыре пропавших количества одного вида суммируются в одно появившееся."""
    from itertools import combinations
    miss, add = list(missing), list(added)

    def val(k: str):
        kind, _, v = k.partition(":")
        if "-" in v:
            return None
        return kind, Fraction(v)

    changed = True
    while changed:
        changed = False
        for a in list(add):
            va = val(a)
            if va is None:
                continue
            cand = [m for m in miss if val(m) and val(m)[0] == va[0]]
            for n in (2, 3, 4):
                hit = next((combo for combo in combinations(cand, n)
                            if sum(val(m)[1] for m in combo) == va[1]), None)
                if hit:
                    for m in hit:
                        miss.remove(m)
                    add.remove(a)
                    changed = True
                    break
            if changed:
                break
    return miss, add


def fidelity_check(src_ing: str, out_ing: str) -> list[str]:
    """Сравнивает ведущие количества строк ингредиентов до/после; законные склейки строк (сумма) не считаются."""
    _opt = lambda t: re.sub(r"(?im)^\s*optional:\s*", "", t)  # 'Optional: 4 tbsp butter' = обычная строка
    a = Counter(q for q in map(_lead_qty, _opt(_nf(src_ing)).splitlines()) if q)
    b = Counter(q for q in map(_lead_qty, _opt(_nf(out_ing)).splitlines()) if q)
    missing, added = _explain_merges(sorted((a - b).elements()), sorted((b - a).elements()))
    probs = []
    if missing:
        probs.append(f"пропали/изменились (база): {missing}")
    if added:
        probs.append(f"появились/изменились (база): {added}")
    return probs


# ---------- 2. Безопасные температуры ----------
_POULTRY = re.compile(
    r"\b(?:ground\s+(?:chicken|turkey)|"
    r"(?:chicken|turkey|duck)\s+(?:breasts?|thighs?|wings?|drumsticks?|tenders?|legs?|pieces|cutlets)|"
    r"whole\s+(?:chicken|turkey)|poultry)\b",
    re.I,
)
_GROUND = re.compile(r"\bground\s+(?:beef|pork|lamb|veal)\b|\bsausage\b|\bmeatballs?\b", re.I)
# Расширенный контекст: ловим °F, ° F, degrees F, degree Fahrenheit, Fahrenheit, и «F» после числа.
_TEMP_CTX = re.compile(
    r"((?:internal\s+temperature|registers?|reaches?|reading|hits|thermometer)[^.\n]{0,60}?)"
    r"(\d{3})"
    r"(\s*(?:°\s*F(?:ahrenheit)?|degrees?\s*F(?:ahrenheit)?|Fahrenheit))",
    re.I,
)


def fix_safety_temps(ingredients: str, instructions: str) -> tuple[str, list[str]]:
    """Поднимает температуру готовности до безопасного минимума: птица 165°F, фарш/колбаса 160°F."""
    minimum = 165 if _POULTRY.search(ingredients) else (160 if _GROUND.search(ingredients) else 0)
    notes = []
    if not minimum:
        return instructions, notes

    def sub(m: re.Match) -> str:
        t = int(m.group(2))
        if 100 <= t < minimum:
            notes.append(f"{t}°F -> {minimum}°F")
            return f"{m.group(1)}{minimum}{m.group(3)}"
        return m.group(0)

    return _TEMP_CTX.sub(sub, instructions), notes


_SEAFOOD = re.compile(
    r"\b(?:shrimps?|prawns?|salmon|cod|tilapia|halibut|scallops?|crabs?|lobsters?|"
    r"tuna(?:\s+steaks?)?|trout|haddock|snapper|swordfish|sea bass|mussels?|clams?|"
    r"oysters?|squid|fish(?!\s+(?:sauce|stock|oil)))\b", re.I,
)
_READY_SEAFOOD = re.compile(r"\b(?:cans?|canned|tinned|smoked|raw|sushi|sashimi|cooked|precooked)\b", re.I)
_COOK_METHOD = re.compile(
    r"\b(?:cook|boil|simmer|poach|steam|grill|broil|roast|sear|fry|bake|saut[eé]|"
    r"blanch|microwave|heat|brown|opaque|pink|flak(?:e|es))\b", re.I,
)
_FAHRENHEIT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*(?:°\s*|degrees?\s*)?F(?:ahrenheit)?\b", re.I)
_SOFT_YOLK = re.compile(
    r"\b(?:(?:runny|liquid|jammy|soft)[-\s]+(?:egg\s+)?yolks?|"
    r"yolks?\s+(?:(?:is|are|remains?|stays?)\s+)?(?:still\s+)?(?:runny|liquid|jammy|soft)|"
    r"(?:runny|jammy)\s+eggs?)\b", re.I,
)


def safety_temp_check(ingredients: str, instructions: str) -> list[str]:
    """Предупреждения по тексту метода, без исправления температур."""
    temps = [float(t) for t in _FAHRENHEIT.findall(instructions)]
    highest = max(temps, default=0)
    warnings = []
    if highest < 145 and _COOK_METHOD.search(instructions):
        for part in re.split(r"[\n;,]", ingredients):
            if _SEAFOOD.search(part) and not _READY_SEAFOOD.search(part):
                warnings.append("SAFETY_TEMP: морепродукты без указания ≥145°F")
                break
    if not temps:
        if _POULTRY.search(ingredients) or re.search(r"\b(?:chicken|turkey|duck)\b(?!\s+(?:stock|broth|fat))", ingredients, re.I):
            warnings.append("SAFETY_TEMP: птица без указания 165°F")
        if _GROUND.search(ingredients) or re.search(r"\bsausages\b", ingredients, re.I):
            warnings.append("SAFETY_TEMP: фарш или колбаса без указания 160°F")
    if highest >= 160 and _SOFT_YOLK.search(instructions):
        warnings.append("SAFETY_TEMP: жидкий желток противоречит температуре ≥160°F")
    return warnings


BRAND_TERMS = {
    "Old Bay": "seafood seasoning",
    "Sriracha": "chili garlic sauce",
    "Worcestershire": "savory fermented sauce",
    "ranch seasoning": "herb and garlic seasoning",
    "prosciutto di Parma": "dry-cured ham",
    "goats cheese": "goat cheese",
    "Tabasco": "hot pepper sauce",
    "Kikkoman": "soy sauce",
    "Hellmann": "mayonnaise",
    "Frank's": "hot sauce",
    "Heinz": "ketchup",
}


def brand_check(ingredients: str, instructions: str, dish_name: str = "") -> list[str]:
    """Одна подсказка на термин независимо от числа упоминаний."""
    fields = [s.replace("’", "'") for s in (ingredients, instructions, dish_name)]
    warnings = []
    for term, replacement in BRAND_TERMS.items():
        pattern = r"\b" + r"\s+".join(map(re.escape, term.split())) + r"\b"
        if any(re.search(pattern, field, re.I) for field in fields):
            warnings.append(f"BRAND: {term} → {replacement}")
    return warnings


# ---------- 3. Шаги подготовки из ингредиентов должны быть в методе ----------
# Каждый ключ — «ярлык» для лога, значение — регулярка форм подготовки.
# Важно: ищем осмысленные формы, а не просто первое слово (иначе 'pat dry'
# ловится на 'chicken patties' и т.п.).
_PREP_STEMS: dict[str, str] = {
    "drain":  r"\bdrain",
    "squeez": r"\bsqueez",
    "peel":   r"\bpeel",
    "soften": r"\bsoft",
    "thaw":   r"\bthaw",
    "rinse":  r"\brins",
    # 'seeded', 'seeds removed', 'remove the seeds', 'Peel, seed, and chop', но НЕ просто 'seeds' / 'chia seed'
    # (иначе 'sesame seeds' / 'chia seed' даст ложное срабатывание).
    "seed": (
        r"\bseeded\b|\bseeds? removed\b|\bremov(?:e|ing) (?:the )?seeds?\b|\bde-?seed"
        r"|\bseed(?:ing)?\s+(?:the|and|each|it|them)\b"
        r"|(?:^|[.;,]\s*|\band\s+)seed(?:ing)?\s*[,;]"
    ),
    "husk":   r"\bhusk",
    "trim":   r"\btrim",
    # 'pat dry', 'patted dry', 'pat the X dry', 'blot dry', 'dry the X' и т.д.
    # \bpat(?:ted|ting)?\b не ловит 'patties' (после 'pat' нет границы слова).
    "pat dry": (
        r"\bpat(?:ted|ting)?\b[^.\n]{0,40}\bdry"
        r"|\bblot(?:ted|ting)?\b[^.\n]{0,40}\bdry"
        r"|\bdry\s+(?:the|them|it|each|both)\b"
    ),
    "zest":   r"\bzest",
    "devein": r"\bdevein",
}


def prep_check(ingredients: str, instructions: str) -> list[str]:
    """Слова-подготовки из строк ингредиентов, которых нет в методе (по реальным формам)."""
    ing, ins = ingredients.lower(), instructions.lower()
    missing = []
    for label, pattern in _PREP_STEMS.items():
        if re.search(pattern, ing) and not re.search(pattern, ins):
            missing.append(label)
    return missing


# ---------- 4. Ссылки на чужой рецепт в тексте ----------
_RECIPE_REF = re.compile(
    r"\b(?:\d+(?:\s+\d+/\d+|/\d+)?|half|one|a)\s+(?:of\s+)?(?:the\s+)?recipe\b"
    r"|\bsee\s+(?:my|the)\s+(?:post|blog|recipe|page)\b"
    r"|\b(?:recipe|post)\s+(?:here|below|above)\b"
    r"|\blink(?:ed)?\s+(?:to|below|above|here)\b"
    r"|\baccording\s+to\s+the\s+(?:instructions?|recipe)\b",
    re.I,
)


def recipe_ref_check(ingredients: str, instructions: str) -> list[str]:
    hits = {m.group(0).lower() for m in _RECIPE_REF.finditer(ingredients + "\n" + instructions)}
    return sorted(hits)


# ---------- 5. Ссылка на чужой рецепт в строке ингредиента -> обычный ингредиент ----------
_RECIPE_LINE = re.compile(
    r"^\s*(?:\d+(?:\s+\d+/\d+|/\d+)?|half(?:\s+of)?(?:\s+a)?|one)\s+(?:of\s+)?(?:the\s+)?recipe\s+(?:of\s+)?(?P<name>.+?)\s*$",
    re.I,
)


def strip_recipe_refs(ingredients: str) -> str:
    """'1/2 recipe fresh salsa' -> 'prepared fresh salsa, for serving'. Вызывать ДО отправки в ИИ
    (и в build_sent_ingredients, чтобы fidelity_check видел ту же строку)."""
    out = []
    for line in ingredients.splitlines():
        m = _RECIPE_LINE.match(line)
        out.append(f"prepared {m.group('name')}, for serving" if m else line)
    return "\n".join(out)


# ---------- 6. Форма нарезки из ингредиента должна быть в методе (мягкая проверка) ----------
_FORM_STEMS = {"mince": r"\bminc", "dice": r"\bdic", "shred": r"\bshred",
               "grate": r"\bgrat", "chop": r"\bchop", "crumble": r"\bcrumb"}


def form_check(ingredients: str, instructions: str) -> list[str]:
    """Предупреждение: в списке 'minced garlic', а в методе 'garlic' без формы. Шумит слегка, только в лог."""
    ing, ins = ingredients.lower(), instructions.lower()
    return [lab for lab, p in _FORM_STEMS.items() if re.search(p, ing) and not re.search(p, ins)]


# ---------- 7. Стиль (только предупреждения в лог) ----------
_TOTAL_RE = re.compile(r"\busing\s+[\d/ ]+\s*\w+\s+(?:\w+\s+)?total\b|\bacross all (?:the )?(?:four|three|two|\d+)\b", re.I)


def style_check(ingredients: str, instructions: str, src_instructions: str = "") -> list[str]:
    """Стилевые дефекты результата: 'poultry' вместо конкретной птицы, хвосты 'using X total',
    выдуманный microwave (его нет ни в исходной инструкции, ни в ингредиентах)."""
    out: list[str] = []
    if re.search(r"\bpoultry\b", instructions, re.I) and not re.search(r"\bpoultry\b", ingredients, re.I):
        out.append("слово 'poultry' в методе")
    if _TOTAL_RE.search(instructions) and not _TOTAL_RE.search(src_instructions or ""):
        out.append("хвост 'using X total' / 'across all N'")
    if re.search(r"microwave", instructions, re.I) and not re.search(
            r"microwave", (src_instructions or "") + "\n" + ingredients, re.I):
        out.append("microwave нет в источнике")
    return out


# ---------- 8. Расплывчатые единицы без веса ----------
_VAGUE_UNIT_CHECK_RE = re.compile(
    r"^\s*(?:(?:\d+(?:\s+\d+/\d+|/\d+|\.\d+)?|[½¼¾⅓⅔⅛]|large|small|big)\s+)?"
    r"(?:handfuls?|packs?|packets?|scoops?|bunch(?:es)?|bottles?)\b"
    r"|^\s*(?:\d+(?:\s+\d+/\d+|/\d+|\.\d+)?|[½¼¾⅓⅔⅛])\s+cans?\b(?!\s*\(?\s*\d)"
    r"|^\s*(?:[2-9]|\d{2,})\s+pinch(?:es)?\b"
    r"|^\s*a\s+few\b",
    re.IGNORECASE,
)


def vague_units_check(ingredients: str) -> list[str]:
    """Строки ингредиентов, в которых остались расплывчатые единицы без веса/объёма."""
    hits: list[str] = []
    for raw in (ingredients or "").splitlines():
        line = raw.strip()
        if line and _VAGUE_UNIT_CHECK_RE.search(line):
            hits.append(line)
    return hits
