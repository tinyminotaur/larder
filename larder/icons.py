"""Ingredient name -> icon, from the Fluent Emoji Flat set (Microsoft, MIT). Files live in ui/icons/<name>.svg and are built
by scripts/build_icons.py from exactly the names used here, so this table is the single source of truth.

Rules are checked in order, first match wins: specific phrases come before general words ("sweet potato" before "potato",
"coconut milk" before "milk", "peanut butter" before "butter"). Where the set has no honest icon (celery, kale, zucchini,
cauliflower) the nearest relative is used; anything else falls back to its store section's icon so every row has one.
"""
import re

_R = [
    # --- produce
    (r"\b(sweet potato|yam)s?\b", "roasted-sweet-potato"),
    (r"\bpotato(es)?\b", "potato"),
    (r"\b(tomato(es)?|tomatillos?)\b", "tomato"),
    (r"\b(green onions?|scallions?|chives?)\b", "herb"),
    (r"\b(onions?|shallots?|leeks?)\b", "onion"),
    (r"\bgarlic\b", "garlic"),
    (r"\bcarrots?\b", "carrot"),
    (r"\b(broccoli|broccolini|cauliflower|romanesco)\b", "broccoli"),
    (r"\b(cucumbers?|zucchini|courgette|pickles?|gherkins?)\b", "cucumber"),
    (r"\bavocados?\b", "avocado"),
    (r"\b(eggplants?|aubergines?)\b", "eggplant"),
    (r"\b(mushrooms?|shiitake|cremini|portobello|porcini|chanterelle)\b", "mushroom"),
    (r"\bbell peppers?\b|\b(red|yellow|green|orange) peppers?\b", "bell-pepper"),
    (r"\b(jalape[nñ]os?|chil(i|e|li)(e?s)?|habaneros?|serranos?|cayenne|pepper flakes|red pepper|poblanos?)\b", "hot-pepper"),
    (r"^(?!.*(starch|meal|tortilla|syrup|chips?|bread|flour)).*\bcorn\b", "ear-of-corn"),
    (r"\b(peas?|snow peas|snap peas|edamame)\b", "pea-pod"),
    (r"\b(beans?|chickpeas?|lentils?|legumes?|tofu|tempeh|soy|miso)\b", "beans"),
    (r"\bfalafel\b", "falafel"),
    (r"\b(brussels sprouts?|lettuce|spinach|kale|arugula|chard|cabbage|bok choy|collards?|celery|coleslaw|salad|greens|microgreens|romaine|radicchio|endive)\b", "leafy-green"),
    (r"\b(sprouts?|seedlings?)\b", "seedling"),
    (r"\b(basil|cilantro|parsley|mint|thyme|rosemary|sage|dill|oregano|tarragon|coriander|herbs?)\b", "herb"),
    (r"\bginger\b", "ginger-root"),
    (r"\b(chipotles?|gochugaru|paprika|sriracha|hot sauce|tabasco|harissa|gochujang|sambal)\b", "hot-pepper"),
    (r"\blemons?\b", "lemon"),
    (r"\blimes?\b", "lime"),
    (r"\b(oranges?|tangerines?|mandarins?|clementines?|grapefruit)\b", "tangerine"),
    (r"\bcoconut\b", "coconut"),
    (r"\bapples?\b", "red-apple"),
    (r"\bbananas?\b", "banana"),
    (r"\bblueberr(y|ies)\b", "blueberries"),
    (r"\b(strawberr(y|ies)|raspberr(y|ies)|cranberr(y|ies)|berr(y|ies)|blackberr(y|ies))\b", "strawberry"),
    (r"\bcherr(y|ies)\b", "cherries"),
    (r"\b(peach(es)?|nectarines?|apricots?|plums?)\b", "peach"),
    (r"\bpears?\b", "pear"),
    (r"\bmangos?\b", "mango"),
    (r"\bpineapples?\b", "pineapple"),
    (r"\bkiwis?\b", "kiwi-fruit"),
    (r"\b(grapes?|raisins?|currants?)\b", "grapes"),
    (r"\bwatermelon\b", "watermelon"),
    (r"\b(melon|cantaloupe|honeydew)\b", "melon"),
    (r"\bolives?\b", "olive"),
    # --- meat & seafood
    (r"\bbacon\b", "bacon"),
    (r"\b(chicken|turkey|duck|poultry|wings?|drumsticks?)\b", "poultry-leg"),
    (r"\b(shrimp|prawns?)\b", "shrimp"),
    (r"\b(fish|salmon|tuna|cod|tilapia|halibut|trout|anchov(y|ies)|sardines?|mackerel)\b", "fish"),
    (r"\bcrab\b", "crab"), (r"\blobster\b", "lobster"), (r"\b(squid|calamari)\b", "squid"), (r"\b(oysters?|clams?|mussels?|scallops?)\b", "oyster"),
    (r"\b(beef|steak|pork|lamb|ribs?|sirloin|brisket|ham|meat|sausages?|chorizo|prosciutto|veal|venison|ground)\b", "cut-of-meat"),
    # --- dairy & eggs (specific before general)
    (r"\bcoconut (milk|cream)\b", "coconut"),
    (r"\bpeanut butter\b|\b(peanuts?)\b", "peanuts"),
    (r"\b(sesame|flax(seed)?|chia|sunflower|hemp) ?(seeds?)?\b", "peanuts"),
    (r"\b(almonds?|walnuts?|pecans?|cashews?|pistachios?|hazelnuts?|pine nuts?|nuts?|chestnuts?)\b", "peanuts"),
    (r"\b(cream cheese|cheese|feta|parmesan|mozzarella|cheddar|ricotta|gruy[eè]re|halloumi|paneer|gouda|brie|queso|pecorino|mascarpone)\b", "cheese-wedge"),
    (r"\b(milk|buttermilk|cream|half and half|yogh?urt|kefir)\b", "glass-of-milk"),
    (r"\b(butter|ghee|margarine)\b", "butter"),
    (r"\beggs?\b", "egg"),
    # --- bakery, grains, baking
    (r"\bbaguette\b", "baguette-bread"), (r"\bbagels?\b", "bagel"), (r"\bcroissants?\b", "croissant"),
    (r"\b(tortillas?|pita|naan|flatbread|wraps?)\b", "flatbread"),
    (r"\b(bread|toast|buns?|rolls?|brioche|breadcrumbs?|panko)\b", "bread"),
    (r"\b(pretzels?)\b", "pretzel"),
    (r"\brice\b", "cooked-rice"),
    (r"\b(pasta|spaghetti|noodles?|ramen|penne|linguine|macaroni|farfalle|orzo|fettuccine|lasagna|udon|soba|rigatoni)\b", "spaghetti"),
    (r"\b(oats?|oatmeal|quinoa|couscous|barley|farro|flour|cornmeal|polenta|grains?|bulgur)\b", "sheaf-of-rice"),
    (r"\b(honey|maple|syrup|molasses|sugar|agave)\b", "honey-pot"),
    (r"\b(chocolate|cocoa)\b", "chocolate-bar"),
    (r"\b(cookies?|biscuits?|crackers?)\b", "cookie"),
    (r"\b(vanilla|baking powder|baking soda|yeast|extract|cornstarch|cream of tartar|sprinkles)\b", "cupcake"),
    (r"\b(popcorn|chips)\b", "popcorn"),
    # --- drinks & pantry
    (r"\b(vodka|whisk(e)?y|bourbon|rum|tequila|liqueur|brandy|gin|mezcal|sake)\b", "cocktail-glass"),
    (r"\bwine\b", "wine-glass"), (r"\bbeer\b", "beer-mug"), (r"\b(coffee|espresso)\b", "hot-beverage"), (r"\btea\b", "teapot"),
    (r"\bjuice\b", "beverage-box"),
    (r"\b(broth|stock|bouillon|soup)\b", "pot-of-food"),
    (r"\b(salt|seasoning)\b", "salt"),
]
RULES = [(re.compile(p, re.I), icon) for p, icon in _R]

# Every row gets one: the store section's icon when no ingredient rule matches.
CATEGORY_ICON = {
    "Produce": "leafy-green", "Meat & Seafood": "cut-of-meat", "Dairy & Eggs": "glass-of-milk", "Bakery & Bread": "bread",
    "Frozen": "ice", "Canned & Jarred": "canned-food", "Grains, Pasta & Beans": "sheaf-of-rice", "Baking": "cupcake",
    "Spices & Seasonings": "salt", "Oils & Vinegars": "olive", "Sauces & Condiments": "jar", "Snacks & Drinks": "popcorn",
    "Other": "package",
}


def icon_for(name: str, category: str | None = None) -> str:
    n = (name or "").lower()
    for rx, icon in RULES:
        if rx.search(n):
            return icon
    return CATEGORY_ICON.get(category or "Other", "package")


def all_names() -> set[str]:
    return {i for _, i in _R} | set(CATEGORY_ICON.values())
