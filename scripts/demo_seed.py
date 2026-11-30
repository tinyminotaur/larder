"""Build a self-contained demo data directory: a handful of original recipes and a believable pantry.

    .venv/bin/python scripts/demo_seed.py /tmp/larder-demo
    LARDER_DATA=/tmp/larder-demo LARDER_PORT=8919 .venv/bin/python -m larder.server

No network, no LLM, no Paprika or Todoist account needed. Used for screenshots and the browser tests.
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RECIPES = [
    ("demo-tacos", "Weeknight Black Bean Tacos", "cook", "Dinner", 4, "25 min",
     "1 tbsp olive oil\n1 yellow onion, diced\n2 cloves garlic, minced\n1 (15 oz) can black beans, drained\n1 tsp cumin\n8 corn tortillas\n1 avocado\n1 lime\nCilantro, for garnish\nSalt",
     "Soften the onion in the oil.\nAdd garlic and cumin for a minute, then the beans and a splash of water.\nMash a little and season.\nWarm the tortillas, fill, and top with avocado, lime and cilantro."),
    ("demo-pasta", "Lemony Spinach Pasta", "cook", "Dinner", 5, "20 min",
     "12 oz pasta\n2 tbsp butter\n3 cloves garlic\n4 cups spinach\n1 lemon\n1/2 cup parmesan\nBlack pepper\nSalt",
     "Boil the pasta in salted water.\nMelt butter with garlic, wilt the spinach.\nToss with pasta, lemon zest and juice, and parmesan.\nLoosen with pasta water and pepper."),
    ("demo-muffins", "Brown Butter Banana Muffins", "bake", "Breakfast", 4, "40 min",
     "3 ripe bananas\n1/2 cup butter\n2 eggs\n3/4 cup brown sugar\n1 tsp vanilla extract\n1 1/2 cups all purpose flour\n1 tsp baking soda\n1/2 tsp cinnamon\nSalt",
     "Preheat the oven to 350°F.\nBrown the butter and let it cool.\nMash bananas; whisk in butter, eggs, sugar and vanilla.\nFold in flour, soda, cinnamon and salt.\nBake 20 minutes."),
    ("demo-curry", "Coconut Chickpea Curry", "cook", "Dinner", 4, "30 min",
     "1 tbsp coconut oil\n1 yellow onion\n2 cloves garlic\n1 tbsp ginger\n2 tbsp curry paste\n1 (15 oz) can chickpeas\n1 (13.5 oz) can coconut milk\n2 cups spinach\n1 lime\nJasmine rice",
     "Cook onion, garlic and ginger in the oil.\nStir in the curry paste for a minute.\nAdd chickpeas and coconut milk; simmer 15 minutes.\nWilt in spinach, finish with lime, serve over rice."),
    ("demo-eggs", "Green Shakshuka", "cook", "Breakfast", 3, "25 min",
     "2 tbsp olive oil\n1 leek\n2 cloves garlic\n4 cups spinach\n1 cup kale\n6 eggs\n1/2 cup feta\nRed pepper flakes",
     "Soften the leek and garlic.\nAdd the greens and cook down.\nMake six wells and crack in the eggs.\nCover until the whites set; finish with feta and pepper flakes."),
    ("demo-cookies", "Salted Oat Cookies", "bake", "Dessert", 5, "30 min",
     "1/2 cup butter\n1/2 cup brown sugar\n1 egg\n1 tsp vanilla extract\n1 cup all purpose flour\n1 cup rolled oats\n1/2 tsp baking soda\n1/2 cup chocolate chips\nFlaky salt",
     "Preheat the oven to 350°F.\nCream butter and sugar, beat in egg and vanilla.\nStir in flour, oats and soda, then the chips.\nScoop, sprinkle with salt, bake 11 minutes."),
    ("demo-soup", "Smoky Red Lentil Soup", "cook", "Dinner", 4, "35 min",
     "2 tbsp olive oil\n1 yellow onion\n2 carrots\n2 cloves garlic\n1 tsp smoked paprika\n1 cup red lentils\n4 cups vegetable broth\n1 lemon\nSalt",
     "Cook onion and carrot until soft.\nAdd garlic and paprika, then lentils and broth.\nSimmer 20 minutes and blend half.\nFinish with lemon."),
    ("demo-salad", "Crunchy Kale Salad", "cook", "Lunch", 3, "15 min",
     "1 bunch kale\n1 lemon\n2 tbsp olive oil\n1/3 cup parmesan\n1/2 cup breadcrumbs\n1 apple",
     "Massage the kale with lemon, oil and salt.\nToast the breadcrumbs.\nToss with parmesan and sliced apple."),
]

HAVE = ["olive oil", "yellow onion", "garlic", "black beans", "cumin", "corn tortillas", "pasta", "butter", "spinach", "parmesan",
        "eggs", "brown sugar", "vanilla extract", "all purpose flour", "baking soda", "cinnamon", "chickpeas", "coconut milk",
        "red pepper flakes", "rolled oats", "smoked paprika", "red lentils", "vegetable broth", "apple", "jasmine rice"]
LOW = ["chocolate chips", "carrots"]
OUT = ["avocado", "lime", "bananas", "curry paste", "feta", "leek", "kale", "breadcrumbs"]
CHECK = ["ginger", "coconut oil"]
STAPLES = ["olive oil", "garlic", "butter", "eggs", "yellow onion", "all purpose flour", "spinach", "lime"]


def seed(path: Path) -> None:
    import os
    path.mkdir(parents=True, exist_ok=True)
    os.environ["LARDER_DATA"] = str(path)
    for k in ("TODOIST_API_TOKEN", "PAPRIKA_EMAIL", "PAPRIKA_PASSWORD", "OPENROUTER_API_KEY", "LARDER_KEY_FILE"):
        os.environ[k] = ""                                      # demo never talks to a real account
    from larder import config, db, pantry, paprika, shoplist
    config.DATA, config.PHOTOS, config.DB_PATH = path, path / "photos", path / "larder.sqlite3"
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    con = db.connect(config.DB_PATH)
    no_llm = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("demo: no LLM"))
    for uid, name, kind, cat, rating, total, ingredients, directions in RECIPES:
        paprika.store_recipe(con, {"uid": uid, "hash": "demo", "name": name, "ingredients": ingredients, "directions": directions,
                                   "rating": rating, "total_time": total, "categories": ["c"]}, {"c": cat}, None, llm=no_llm)
        con.execute("UPDATE recipes SET kind=?, kind_src='llm' WHERE uid=?", (kind, uid))
    for group, status in ((HAVE, "have"), (LOW, "low"), (OUT, "out"), (CHECK, "check")):
        for n in group:
            ing = pantry.find_ingredient(con, n)
            iid = ing["id"] if ing else pantry.ensure_ingredient(con, n)
            con.execute("UPDATE ingredients SET status=?, updated_at=? WHERE id=?", (status, time.time(), iid))
    for n in STAPLES:
        pantry.set_flags(con, pantry.find_ingredient(con, n)["id"], staple=True)
    pantry.add_link(con, pantry.find_ingredient(con, "kale")["id"], pantry.find_ingredient(con, "spinach")["id"], "ok", "milder", "manual", "confirmed")
    pantry.add_link(con, pantry.find_ingredient(con, "lime")["id"], pantry.find_ingredient(con, "lemon")["id"] if pantry.find_ingredient(con, "lemon") else pantry.ensure_ingredient(con, "lemon"), "good", "", "manual", "confirmed")
    con.execute("UPDATE ingredients SET rel_checked=1, cat_src=COALESCE(cat_src,'rule')")
    con.commit()
    shoplist.add(con, [pantry.find_ingredient(con, "avocado")["id"]], recipe_uid="demo-tacos", source="recipe")
    db.kv_set(con, "swaps_min", "good")
    db.kv_set(con, "paprika_synced_at", str(time.time()))
    db.kv_set(con, "todoist_synced_at", str(time.time()))
    con.commit()
    print(f"demo data written to {path}")


if __name__ == "__main__":
    seed(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/larder-demo"))
