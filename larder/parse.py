"""Deterministic ingredient-line parsing and name matching.

`parse_line` turns "2 cloves garlic, minced" into ParsedLine(name="garlic"). It is the fallback when the LLM
pass is unavailable and the reference the LLM is checked against. `key()` is the matching key used everywhere
a free-text name (recipe line, Todoist task) has to find a pantry ingredient.
"""
import re
from dataclasses import dataclass

FRACTIONS = "½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞"
UNITS = {
    "cup", "cups", "c", "tbsp", "tbsps", "tablespoon", "tablespoons", "tbs", "tsp", "tsps", "teaspoon", "teaspoons",
    "oz", "ounce", "ounces", "lb", "lbs", "pound", "pounds", "g", "gram", "grams", "kg", "ml", "l", "liter", "liters",
    "litre", "litres", "qt", "quart", "quarts", "pint", "pints", "gallon", "pinch", "pinches", "dash", "dashes",
    "can", "cans", "jar", "jars", "package", "packages", "pkg", "packet", "packets", "bag", "bags", "box", "boxes",
    "bunch", "bunches", "handful", "handfuls", "sprig", "sprigs", "slice", "slices", "stick", "sticks", "head", "heads",
    "clove", "cloves", "piece", "pieces", "fillet", "fillets", "stalk", "stalks", "knob", "inch", "inches", "splash",
    "container", "containers", "bottle", "bottles", "drop", "drops", "sheet", "sheets", "ear", "ears",
}
SIZE = {"large", "medium", "small", "big", "extra-large", "heaping", "level", "scant", "generous", "whole", "about"}
PREP = {
    "chopped", "minced", "diced", "sliced", "grated", "shredded", "finely", "roughly", "coarsely", "thinly",
    "freshly", "fresh", "packed", "softened", "melted", "peeled", "divided", "cubed", "halved", "quartered", "trimmed",
    "rinsed", "drained", "beaten", "lightly", "room-temperature", "torn", "ripe", "overripe", "julienned", "zested",
    "juiced", "pitted", "seeded", "deveined", "boneless", "skinless", "uncooked", "cooked", "to", "taste",
}
BASICS = {"salt", "kosher salt", "sea salt", "black pepper", "pepper", "water", "ice", "salt and pepper",
          "kosher salt and black pepper", "salt and black pepper", "ice water", "cooking spray"}
SALT_PEPPER_WORDS = {"kosher", "sea", "fine", "flaky", "table", "salt", "and", "freshly", "fresh", "ground", "cracked",
                     "black", "pepper", "white", "to", "taste", "&"}
OPTIONAL_RE = re.compile(r"\(?\boptional\b\)?|\bfor (garnish|serving)\b|\bto serve\b|\bif desired\b", re.I)

_qty = re.compile(rf"^\s*(?:about\s+|approx\.?\s+)?(?:[\d{FRACTIONS}][\d{FRACTIONS}./\s-]*|a\s+|an\s+|one\s+|two\s+|three\s+|few\s+|several\s+)", re.I)


@dataclass
class ParsedLine:
    line: str
    name: str | None          # None for headers / unparseable
    optional: bool = False
    header: bool = False
    basic: bool = False


def is_header(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    if s.endswith(":") and len(s) < 60:
        return True
    letters = [c for c in s if c.isalpha()]
    return len(s) < 40 and letters and all(c.isupper() for c in letters) and not re.search(r"\d", s)


def clean_name(text: str) -> str:
    s = text.strip().lower()
    s = re.sub(r"\([^)]*\)", " ", s)                 # (14-ounce), (optional)
    s = s.split(",")[0]                              # prep after the comma
    s = re.split(r"\s+(?:for|to|plus|or|such as)\s+", s)[0]
    s = OPTIONAL_RE.sub(" ", s)
    s = re.sub(r"^\s*(?:the\s+)?(?:juice|zest)\s+(?:and\s+zest\s+|and\s+juice\s+)?of\s+", "", s)
    for _ in range(3):                               # "1 (15 oz) can" leaves "can" after the qty strip
        s = _qty.sub("", s).strip()
        words = s.split()
        while words and (words[0].strip(".") in UNITS or words[0] in SIZE or words[0] in PREP or words[0] == "of"
                         or re.fullmatch(rf"[\d{FRACTIONS}./x-]+", words[0])):
            words.pop(0)
        s = " ".join(words)
    words = s.split()
    while words and words[-1] in PREP:               # trailing "to taste", "divided"
        words.pop()
    s = " ".join(words)
    s = re.sub(r"[^a-z0-9&' -]", "", s).strip(" -'")
    return re.sub(r"\s+", " ", s)


def parse_line(line: str) -> ParsedLine:
    if is_header(line):
        return ParsedLine(line, None, header=True)
    optional = bool(OPTIONAL_RE.search(line))
    name = clean_name(line) or None
    basic = bool(name) and (name in BASICS or key(name) in {key(b) for b in BASICS}
                            or (set(name.split()) <= SALT_PEPPER_WORDS and ("salt" in name or "pepper" in name)
                                and "bell" not in name))
    return ParsedLine(line, name, optional=optional, basic=basic)


def singular(w: str) -> str:
    if len(w) <= 3 or w.endswith(("ss", "us", "is")):
        return w
    if w.endswith("ies"):
        return w[:-3] + "y"
    if w.endswith(("oes", "ches", "shes", "xes")):
        return w[:-2]
    if w.endswith("ves") and w not in {"olives", "chives", "cloves"}:
        return w[:-3] + "f"
    if w.endswith("s"):
        return w[:-1]
    return w


def key(name: str) -> str:
    """Matching key: lowercase, punctuation-free, every word singular. 'Roma Tomatoes' == 'roma tomato'."""
    s = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    return " ".join(singular(w) for w in s.split())


def todoist_key(content: str) -> str:
    """A grocery task like '2x Limes (for tacos)' or 'cilantro - big bunch' → matching key."""
    s = re.sub(r"\([^)]*\)", " ", content or "")
    s = re.split(r"\s[-–—]\s|:", s)[0]
    s = re.sub(r"^\s*\d+\s*x\s*", "", s, flags=re.I)
    return key(clean_name(s) or s)
