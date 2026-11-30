"""Grocery categories for pantry ingredients.

Two layers: `rule_category` (instant keyword rules, used when an ingredient is created) and `run` (one LLM pass that
re-files everything the rules guessed, in batches). Hand-set categories (cat_src='manual') are never touched.
If the LLM is down the rule guess stays, so the pantry is always grouped.
"""
import json
import logging
import re

from . import normalize
from .parse import key

log = logging.getLogger("larder.categorize")

# Roughly the order you'd walk a store.
CATEGORIES = [
    "Produce", "Meat & Seafood", "Dairy & Eggs", "Bakery & Bread", "Frozen", "Canned & Jarred",
    "Grains, Pasta & Beans", "Baking", "Spices & Seasonings", "Oils & Vinegars", "Sauces & Condiments",
    "Snacks & Drinks", "Other",
]

_RULES: list[tuple[str, str]] = [
    # specific phrases first, so a general word later in the list ("butter", "chicken", "bean") can't claim them
    ("Canned & Jarred", r"\b(peanut butter|almond butter|nut butter|sunflower butter|coconut milk|coconut cream|broth|stock|bouillon|tomato paste|tomato sauce|crushed tomato|crushed tomatoes|diced tomato|diced tomatoes|canned [a-z ]+|[a-z ]+ in adobo)\b"),
    ("Sauces & Condiments", r"\b(fish sauce|oyster sauce|soy sauce|hot sauce|chili garlic sauce|chili sauce|worcestershire|[a-z]+ sauce|[a-z]+ paste|chili crisp|chile crisp)\b"),
    ("Produce", r"\b(butter lettuce|butter leaf|green beans|string beans|snap peas|sweet corn|corn on the cob|baby spinach|lemon juice|lime juice|coconut water)\b"),
    ("Grains, Pasta & Beans", r"\b(egg noodles|rice noodles|rice paper|black beans|kidney beans|pinto beans|cannellini beans|white beans|chickpeas|lentils)\b"),
    ("Spices & Seasonings", r"\b(cumin|paprika|cayenne|oregano|thyme|rosemary|bay leaf|bay leaves|nutmeg|cinnamon|turmeric|coriander|chili powder|chile powder|garlic powder|onion powder|red pepper flakes|pepper flakes|curry powder|garam masala|za'?atar|seasoning|peppercorn|cardamom|clove|allspice|saffron|fennel seed|sesame seed|poppy seed|mustard seed|dried [a-z]+|italian seasoning|old bay|everything bagel|sumac|msg|bouillon)\b"),
    ("Oils & Vinegars", r"\b(olive oil|vegetable oil|canola oil|avocado oil|sesame oil|coconut oil|neutral oil|cooking oil|light-tasting oil|oil|vinegar|cooking spray)\b"),
    ("Baking", r"\b(flour|baking powder|baking soda|yeast|cornstarch|corn starch|vanilla|cocoa|chocolate chip|chocolate|sugar|powdered sugar|brown sugar|molasses|cream of tartar|food coloring|sprinkles|masa harina|cornmeal|shortening|extract)\b"),
    ("Dairy & Eggs", r"\b(milk|butter|cream|cheese|yogurt|yoghurt|egg|eggs|sour cream|ghee|parmesan|mozzarella|cheddar|feta|ricotta|gruy[eè]re|half and half|half-and-half|buttermilk|cottage|halloumi|mascarpone|creme fraiche|queso)\b"),
    ("Meat & Seafood", r"\b(chicken|beef|pork|bacon|sausage|turkey|lamb|steak|sirloin|ground meat|shrimp|salmon|tuna|cod|fish|prosciutto|ham|chorizo|duck|crab|scallop|tilapia|anchov|brisket|ribs|thigh|thighs|breast|wings|meatball)\b"),
    ("Bakery & Bread", r"\b(bread|bun|buns|tortilla|tortillas|pita|naan|bagel|baguette|roll|rolls|brioche|breadcrumb|breadcrumbs|panko|croissant|english muffin|flatbread|wrap)\b"),
    ("Frozen", r"\b(frozen|ice cream|puff pastry|phyllo|pie crust|edamame)\b"),
    ("Grains, Pasta & Beans", r"\b(rice|pasta|spaghetti|penne|noodle|noodles|oats|oatmeal|quinoa|couscous|lentil|lentils|beans|chickpea|chickpeas|barley|farro|orzo|macaroni|lasagna|polenta|bulgur|ramen|udon|soba|dried)\b"),
    ("Canned & Jarred", r"\b(canned|can of|tomato paste|crushed tomato|crushed tomatoes|diced tomato|diced tomatoes|tomato sauce|passata|broth|stock|coconut milk|pickle|pickles|olives|capers|artichoke|roasted red pepper|salsa|jam|jelly|preserves|peanut butter|almond butter|tahini|nut butter)\b"),
    ("Sauces & Condiments", r"\b(sauce|soy sauce|tamari|ketchup|mustard|mayo|mayonnaise|hot sauce|sriracha|worcestershire|miso|hoisin|paste|dressing|syrup|maple|honey|relish|harissa|gochujang|chutney|teriyaki|bbq|barbecue|salsa|adobo|pesto|fish sauce|oyster sauce)\b"),
    ("Snacks & Drinks", r"\b(chips|crackers|pretzel|popcorn|nuts|almonds|walnuts|pecans|cashews|peanuts|pine nuts|pistachio|seeds|granola|wine|beer|juice|coffee|tea|soda|sparkling|seltzer|kombucha|raisins|dates|dried fruit|cereal)\b"),
    ("Produce", r"\b(onion|onions|garlic|shallot|lemon|lime|orange|apple|banana|berries|blueberry|blueberries|raspberries|strawberry|strawberries|tomato|tomatoes|potato|potatoes|carrot|carrots|celery|spinach|kale|lettuce|arugula|cabbage|broccoli|cauliflower|zucchini|squash|eggplant|cucumber|pepper|peppers|bell pepper|jalape[nñ]o|chile|chili|chilis|mushroom|mushrooms|avocado|cilantro|parsley|basil|mint|dill|chives|scallion|scallions|green onion|green onions|ginger|corn|peas|green beans|asparagus|beet|radish|leek|fennel|sprouts|herb|herbs|thyme|rosemary|sage|coconut|mango|pineapple|pear|peach|grape|grapes|melon|watermelon|cherry|cherries|fig|figs|pomegranate|sweet potato|yam|bok choy|turnip|parsnip|artichoke)\b"),
]
_COMPILED = [(c, re.compile(p, re.I)) for c, p in _RULES]


def rule_category(name: str) -> str:
    """First matching rule wins; order above is deliberate ('peanut butter' is Canned, not Snacks; 'garlic powder' is Spices)."""
    n = (name or "").lower()
    for cat, rx in _COMPILED:
        if rx.search(n):
            return cat
    return "Other"


SYSTEM = f"""You file grocery ingredients into store sections.
Reply with ONLY a JSON array, one object per input name, in the same order: {{"n": <the exact input name>, "c": <section>}}

Sections (use these exact strings): {json.dumps(CATEGORIES)}

Guidance:
- Produce: fresh fruit, vegetables, fresh herbs, fresh ginger/garlic. Dried herbs and ground spices are Spices & Seasonings.
- Canned & Jarred: canned tomatoes, broth/stock, coconut milk, pickles, olives, jams, nut butters, tahini.
- Grains, Pasta & Beans: rice, pasta, oats, dried beans and lentils, noodles.
- Baking: flour, sugar, leaveners, extracts, cocoa, chocolate chips.
- Sauces & Condiments: soy sauce, hot sauce, vinegar-based sauces, mustard, mayo, honey, maple syrup, curry/chili pastes.
- Oils & Vinegars: all cooking oils and vinegars.
- Snacks & Drinks: nuts, seeds for snacking, chips, crackers, drinks, dried fruit.
- If truly unclear, use Other."""


def classify(names: list[str], llm=normalize._llm) -> dict[str, str]:
    """Names -> category via the LLM, in batches. Missing/invalid answers are simply left out (caller keeps its guess)."""
    out: dict[str, str] = {}
    for i in range(0, len(names), 80):
        batch = names[i:i + 80]
        try:
            data = normalize._extract_json(llm("NAMES:\n" + "\n".join(f"{j}: {n}" for j, n in enumerate(batch)), system=SYSTEM)) or []
        except Exception as e:
            log.warning("categorize: LLM batch failed (%s); keeping rule guesses", str(e)[:200])
            continue
        by_key = {key(n): n for n in batch}
        for d in data:
            n, c = d.get("n"), d.get("c")
            if isinstance(n, str) and c in CATEGORIES and key(n) in by_key:
                out[by_key[key(n)]] = c
    return out


def run(con, llm=normalize._llm) -> int:
    """Re-file every ingredient still on a rule guess (or uncategorized). Returns how many the LLM answered."""
    rows = con.execute("SELECT id, name FROM ingredients WHERE category IS NULL OR cat_src IS NULL OR cat_src='rule'").fetchall()
    if not rows:
        return 0
    answers = classify([r["name"] for r in rows], llm=llm)
    n = 0
    for r in rows:
        c = answers.get(r["name"])
        if c:
            con.execute("UPDATE ingredients SET category=?, cat_src='llm' WHERE id=?", (c, r["id"]))
            n += 1
        elif not con.execute("SELECT category FROM ingredients WHERE id=?", (r["id"],)).fetchone()["category"]:
            con.execute("UPDATE ingredients SET category=?, cat_src='rule' WHERE id=?", (rule_category(r["name"]), r["id"]))
    con.commit()
    return n
