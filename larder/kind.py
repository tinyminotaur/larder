"""Bake vs cook for recipes. Paprika has no such field, so Larder works it out.

  bake = a baked good: bread, buns, muffins, cakes, cookies, brownies, pies, tarts, pastries, doughnuts.
  cook = everything else, including meals that happen to use the oven (baked salmon, a sheet-pan dinner).

Two layers, like store sections: `rule_kind` is instant and used when a recipe arrives; `run` asks the LLM to re-file every
recipe still on a rule guess (it catches things like a no-bake pie popsicle). A kind the user sets by hand is never overwritten.
"""
import json
import logging
import re
import time

from . import normalize

log = logging.getLogger("larder.kind")

_NAME = re.compile(r"\b(muffins?|cakes?|cupcakes?|cookies?|brownies?|blondies|bread|loaf|buns?|scones?|biscuits?|pies?|tarts?|pastry|pastries"
                   r"|doughnuts?|donuts?|croissants?|bagels?|pretzels?|focaccia|shortbread|cobbler|danish|babka|challah|sticky buns?|tea cakes?)\b", re.I)
_NOT_BAKE_NAME = re.compile(r"\b(popsicles?|ice cream|egg rolls?|rice paper|spring rolls?|pancakes?|waffles?|french toast|salad|soup)\b", re.I)
_FLOUR = re.compile(r"\b(flour)\b", re.I)
_LEAVEN = re.compile(r"\b(baking powder|baking soda|yeast)\b", re.I)
_OVEN = re.compile(r"\b(oven|bake|baking)\b", re.I)


def rule_kind(name: str, ingredients: str = "", directions: str = "") -> str:
    if _NAME.search(name or "") and not _NOT_BAKE_NAME.search(name or ""):
        return "bake"
    if _FLOUR.search(ingredients or "") and _LEAVEN.search(ingredients or "") and _OVEN.search(directions or "") \
            and not _NOT_BAKE_NAME.search(name or ""):
        return "bake"
    return "cook"


SYSTEM = """You sort recipes into two kinds.
Reply with ONLY a JSON array, one object per input recipe, in order: {"uid": <the exact uid>, "k": "bake" or "cook"}

- bake: the recipe is about making a BAKED GOOD from dough or batter: bread, buns, rolls, muffins, cakes, cupcakes, cookies, brownies,
  pies, tarts, pastries, doughnuts, scones, biscuits, pizza dough, coffee cake, sticky buns. Savory muffins and savory pastries count.
- cook: everything else. Meals, soups, salads, sauces, condiments, stovetop breakfasts (pancakes, waffles, french toast, omelets),
  no-bake or frozen desserts (popsicles, ice cream), and oven meals that are not a baked good (baked salmon, roasted vegetables,
  casseroles, sheet-pan dinners, baked pasta, meatballs).
- Decide from what is being made, not from whether an oven is used. The word "baked" in a title does not make it bake:
  "Baked Chicken Meatballs", "Baked Salmon", "Baked Tortellini" are all cook. "Burger Buns" and "Banana Bread" are bake."""


def classify(rows: list[dict], llm=normalize._llm) -> dict[str, str]:
    out: dict[str, str] = {}
    for i in range(0, len(rows), 15):
        batch = rows[i:i + 15]
        prompt = "RECIPES:\n" + "\n\n".join(
            f"uid: {r['uid']}\nname: {r['name']}\ncategories: {r['categories']}\ningredients: {r['ingredients']}\ndirections: {r['directions']}" for r in batch)
        data = None
        for attempt in (0, 1):
            try:
                data = normalize._extract_json(llm(prompt, system=SYSTEM)) or []
                break
            except Exception as e:
                if attempt == 0 and "429" in str(e):             # rate limited: wait it out once
                    time.sleep(25)
                    continue
                log.warning("kind: LLM batch failed (%s); keeping rule guesses", str(e)[:200])
                break
        if data is None:
            continue
        time.sleep(0.8)
        uids = {r["uid"] for r in batch}
        for d in data:
            u, k = d.get("uid") or d.get("u"), d.get("k") or d.get("kind")      # models echo either field name
            if u in uids and k in ("bake", "cook"):
                out[u] = k
    return out


def run(con, llm=normalize._llm) -> int:
    """Re-file every recipe still on a rule guess. Returns how many the LLM answered."""
    recs = con.execute("SELECT uid, name, categories, ingredients_text, directions FROM (SELECT r.*, "
                       "(SELECT group_concat(line, '; ') FROM (SELECT line FROM recipe_lines WHERE recipe_uid=r.uid AND header=0 ORDER BY pos LIMIT 14)) AS ingredients_text "
                       "FROM recipes r WHERE kind_src IS NULL OR kind_src='rule')").fetchall()
    if not recs:
        return 0
    rows = [{"uid": r["uid"], "name": r["name"], "categories": ", ".join(json.loads(r["categories"] or "[]")),
             "ingredients": (r["ingredients_text"] or "")[:600], "directions": (r["directions"] or "")[:400].replace("\n", " ")} for r in recs]
    answers = classify(rows, llm=llm)
    n = 0
    for r in rows:
        k = answers.get(r["uid"])
        if k:
            con.execute("UPDATE recipes SET kind=?, kind_src='llm' WHERE uid=?", (k, r["uid"]))
            n += 1
        else:
            con.execute("UPDATE recipes SET kind=COALESCE(kind, ?), kind_src=COALESCE(kind_src, 'rule') WHERE uid=?",
                        (rule_kind(r["name"], r["ingredients"], r["directions"]), r["uid"]))
    con.commit()
    return n
