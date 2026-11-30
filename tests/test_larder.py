import json

import pytest

from larder import db, pantry, paprika, todoist
from larder.normalize import normalize_lines
from larder.parse import key, parse_line, todoist_key


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr("larder.config.PHOTOS", tmp_path / "photos")
    return db.connect(tmp_path / "t.sqlite3")


# ── parsing ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("line,name", [
    ("2 cloves garlic, minced", "garlic"),
    ("1 (15-oz) can black beans, drained and rinsed", "black beans"),
    ("2 tbsp hot sauce", "hot sauce"),
    ("3 large eggs", "eggs"),
    ("1½ lbs boneless skinless chicken thighs", "chicken thighs"),
    ("juice of 1 lime", "lime"),
    ("2 cups chicken stock or broth", "chicken stock"),
    ("1 (28-ounce) can crushed tomatoes", "crushed tomatoes"),
])
def test_parse_line(line, name):
    assert parse_line(line).name == name


def test_parse_flags():
    assert parse_line("For the sauce:").header
    assert parse_line("Chopped cilantro, for garnish").optional
    assert parse_line("Salt, to taste").basic
    assert parse_line("Kosher salt and freshly ground black pepper").basic
    assert not parse_line("1 red bell pepper").basic


def test_keys_match_plural_and_case():
    assert key("Roma Tomatoes") == key("roma tomato")
    assert todoist_key("2x Limes (for tacos)") == key("lime")
    assert todoist_key("Cilantro - big bunch") == "cilantro"


def test_normalize_uses_llm_and_snaps_to_pantry_spelling():
    def fake(prompt):
        return json.dumps([{"i": 0, "name": "Scallions", "optional": False, "header": False, "basic": False},
                           {"i": 1, "name": None, "header": True}])
    out = normalize_lines(["3 green onions, sliced", "For the dressing:", "1 lemon"], ["scallion"], llm=fake)
    assert out[0].name == "scallion"          # snapped to existing pantry name
    assert out[1].header and out[1].name is None
    assert out[2].name == "lemon"             # line the model skipped falls back to heuristics


def test_normalize_survives_dead_llm():
    def boom(prompt):
        raise RuntimeError("proxy down")
    assert normalize_lines(["2 cloves garlic"], [], llm=boom)[0].name == "garlic"


# ── cards ────────────────────────────────────────────────────────────────────
def _recipe(con, uid="r1", lines=("2 cloves garlic", "1 lime", "1 cup rice", "salt"), name="Tacos"):
    no_llm = lambda p: (_ for _ in ()).throw(RuntimeError())
    paprika.store_recipe(con, {"uid": uid, "hash": "h", "name": name, "ingredients": "\n".join(lines)}, {}, None, llm=no_llm)
    con.commit()


def _ing(con, name):
    return pantry.find_ingredient(con, name)["id"]


def test_card_states(con):
    assert pantry.card_state(0, 0) == "ready"
    assert pantry.card_state(2, 2) == "shopping"
    assert pantry.card_state(2, 1) == "almost"
    assert pantry.card_state(3, 0) == "far"
    _recipe(con)
    c = pantry.recipe_cards(con)[0]
    assert c["required"] == 3                  # salt is basic, not counted
    assert {m["name"] for m in c["missing"]} == {"garlic", "lime", "rice"}   # unknown counts as missing
    for n in ("garlic", "lime", "rice"):
        con.execute("UPDATE ingredients SET status='have' WHERE id=?", (_ing(con, n),))
    con.execute("UPDATE ingredients SET status='low' WHERE id=?", (_ing(con, "rice"),))
    c = pantry.recipe_cards(con)[0]
    assert c["state"] == "ready" and [l["name"] for l in c["low"]] == ["rice"]


def test_manual_line_fix_survives_resync(con):
    _recipe(con)
    con.execute("UPDATE recipe_lines SET ingredient_id=?, manual=1 WHERE recipe_uid='r1' AND pos=1",
                (pantry.ensure_ingredient(con, "key lime"),))
    _recipe(con)   # re-sync same recipe
    row = con.execute("SELECT i.name FROM recipe_lines l JOIN ingredients i ON i.id=l.ingredient_id "
                      "WHERE recipe_uid='r1' AND pos=1").fetchone()
    assert row["name"] == "key lime"


from larder import shoplist


def _list_and_send(con, ing_ids, client, recipe_uid=None):
    shoplist.add(con, ing_ids, recipe_uid=recipe_uid, source="recipe")
    return shoplist.send(con, client=client)


# ── Todoist loop ─────────────────────────────────────────────────────────────
class FakeTodoist:
    def __init__(self):
        self.open, self.completed, self.deleted, self.created, self.n = {}, set(), set(), [], 100

    def open_tasks(self):
        return list(self.open.values())

    def sections(self):
        return [{"id": "s-err", "name": "Errands"}, {"id": "s-shop", "name": "Shopping"}]

    def completed_ids(self, since):
        return set(self.completed)

    def task(self, tid):
        if tid in self.deleted:
            return None
        return {"id": tid, "checked": tid in self.completed}

    def create(self, content, section_id, description=""):
        self.n += 1
        t = {"id": str(self.n), "content": content, "section_id": section_id}
        self.open[t["id"]] = t
        self.created.append(t)
        return t

    def complete(self, tid):
        self.open.pop(tid)
        self.completed.add(tid)

    def delete(self, tid):
        self.open.pop(tid)
        self.deleted.add(tid)


def test_add_missing_then_buying_restocks(con):
    _recipe(con)
    t = FakeTodoist()
    added = _list_and_send(con, [m["id"] for m in pantry.recipe_cards(con)[0]["missing"]], t, recipe_uid="r1")
    assert sorted(added) == ["garlic", "lime", "rice"]
    assert {x["section_id"] for x in t.created} == {"s-shop"}          # unlearned items land in Shopping
    assert pantry.recipe_cards(con)[0]["state"] == "shopping"
    assert shoplist.add(con, [_ing(con, "garlic")])["added"] == []     # no duplicates
    lime_task = next(x["id"] for x in t.created if x["content"] == "Lime")
    t.complete(lime_task)
    res = todoist.reconcile(con, client=t)
    assert res["bought"] == 1
    assert con.execute("SELECT status FROM ingredients WHERE name='lime'").fetchone()[0] == "have"


def test_deleted_task_does_not_restock(con):
    _recipe(con)
    t = FakeTodoist()
    _list_and_send(con, [_ing(con, "rice")], t)
    t.delete(t.created[0]["id"])
    assert todoist.reconcile(con, client=t)["removed"] == 1
    assert con.execute("SELECT status FROM ingredients WHERE name='rice'").fetchone()[0] == "unknown"


def test_task_added_by_someone_else_is_matched_and_learns_section(con):
    _recipe(con)
    t = FakeTodoist()
    t.open["9"] = {"id": "9", "content": "Limes", "section_id": "produce"}
    t.open["10"] = {"id": "10", "content": "Drop off returns", "section_id": None}
    assert todoist.reconcile(con, client=t)["matched_new"] == 1
    lime = pantry.find_ingredient(con, "lime")
    assert lime["section_id"] == "produce"
    assert lime["id"] in pantry.on_list_ids(con)
    assert pantry.find_ingredient(con, "drop off returns") is None      # errands never become ingredients


def test_nothing_is_ever_added_to_a_list_automatically(con):
    iid = pantry.ensure_ingredient(con, "eggs")
    pantry.set_flags(con, iid, staple=True, bookmark=True)
    t = FakeTodoist()
    for st in ("low", "out"):
        assert todoist.set_status(con, iid, st) == {"added": []}
    assert shoplist.listing(con)["drafts"] == [] and t.created == []
    assert not hasattr(shoplist, "send_mode")                          # no automatic sending mode exists


def test_staple_and_bookmark_are_independent_flags(con):
    a = pantry.ensure_ingredient(con, "eggs")
    pantry.set_flags(con, a, bookmark=True)
    r = lambda: dict(con.execute("SELECT staple, bookmark FROM ingredients WHERE id=?", (a,)).fetchone())
    assert r() == {"staple": 0, "bookmark": 1}
    pantry.set_flags(con, a, staple=True)
    assert r() == {"staple": 1, "bookmark": 1}                         # both can be on
    pantry.set_flags(con, a, bookmark=False)
    assert r() == {"staple": 1, "bookmark": 0}
    row = next(x for x in pantry.pantry_list(con) if x["id"] == a)
    assert row["staple"] is True and row["bookmark"] is False and "tier" not in row


def test_restock_lists_only_staples_that_are_out_or_low_not_covered_or_listed(con):
    egg, onion, yo, salt = (pantry.ensure_ingredient(con, n) for n in ("eggs", "onion", "yellow onion", "saffron"))
    for i in (egg, onion, salt):
        pantry.set_flags(con, i, staple=True)
    pantry.set_flags(con, yo, bookmark=True)                           # a bookmark alone never restocks
    for i, st in ((egg, "out"), (onion, "out"), (salt, "have"), (yo, "have")):
        con.execute("UPDATE ingredients SET status=? WHERE id=?", (st, i))
    pantry.add_link(con, onion, yo, "same")                            # onion is covered by the yellow onion you have
    assert [r["name"] for r in pantry.restock(con)] == ["eggs"]
    shoplist.add(con, [egg])
    assert pantry.restock(con) == []                                   # already on the list


def test_old_stars_and_keeps_become_staples(tmp_path):
    import sqlite3
    path = tmp_path / "old.sqlite3"
    c = db.connect(path)
    for n, st, kp in (("a", 1, 0), ("b", 0, 1), ("c", 0, 0)):
        c.execute("INSERT INTO ingredients(name, staple, keep) VALUES(?,?,?)", (n, st, kp))
    c.execute("DELETE FROM kv WHERE k='tiers_to_flags_v1'"); c.commit(); c.close()
    c = db.connect(path)
    assert {r["name"]: r["staple"] for r in c.execute("SELECT name, staple FROM ingredients")} == {"a": 1, "b": 1, "c": 0}
    assert c.execute("SELECT COUNT(*) FROM ingredients WHERE keep=1").fetchone()[0] == 0


def test_cards_and_pantry_tell_drafts_from_todoist(con):
    _recipe(con)
    ids = [m["id"] for m in pantry.recipe_cards(con)[0]["missing"]]
    shoplist.add(con, ids)
    card = pantry.recipe_cards(con)[0]
    assert card["state"] == "shopping" and card["missing_drafts"] == 3 and all(m["draft"] for m in card["missing"])
    t = FakeTodoist()
    shoplist.send(con, [d["id"] for d in shoplist.listing(con)["drafts"] if d["name"] == "lime"], client=t)
    card = pantry.recipe_cards(con)[0]
    assert card["missing_drafts"] == 2
    assert {x["name"]: x["list"] for x in pantry.pantry_list(con) if x["list"]} == {"lime": "todoist", "garlic": "draft", "rice": "draft"}


def test_draft_list_dedupes_counts_as_on_list_and_got_it_restocks(con):
    from larder import shoplist
    _recipe(con)
    ids = [m["id"] for m in pantry.recipe_cards(con)[0]["missing"]]
    r = shoplist.add(con, ids, recipe_uid="r1", source="recipe")
    assert sorted(r["added"]) == ["garlic", "lime", "rice"] and "sent" not in r
    assert shoplist.add(con, ids[:1])["added"] == []                  # no duplicates
    assert pantry.recipe_cards(con)[0]["state"] == "shopping"         # drafts count as "on your list"
    lst = shoplist.listing(con)
    assert len(lst["drafts"]) == 3 and lst["drafts"][0]["note"] == "For: Tacos"
    lime = next(d for d in lst["drafts"] if d["name"] == "lime")
    shoplist.got(con, lime["id"])
    assert con.execute("SELECT status FROM ingredients WHERE name='lime'").fetchone()[0] == "have"
    shoplist.remove(con, next(d["id"] for d in lst["drafts"] if d["name"] == "rice"))
    assert len(shoplist.listing(con)["drafts"]) == 1


def test_plain_text_item_and_free_text_matching_an_ingredient(con):
    from larder import shoplist
    pantry.ensure_ingredient(con, "lime")
    r = shoplist.add(con, names=["Limes", "paper towels"])
    lst = shoplist.listing(con)["drafts"]
    assert sorted(d["name"] for d in lst) == ["lime", "paper towels"]
    assert next(d for d in lst if d["name"] == "lime")["ingredient_id"] is not None
    assert next(d for d in lst if d["name"] == "paper towels")["ingredient_id"] is None
    assert shoplist.add(con, names=["paper towels"])["added"] == []


def test_sending_drafts_creates_tracked_tasks_that_restock_when_completed(con):
    from larder import shoplist
    iid = pantry.ensure_ingredient(con, "lime")
    shoplist.add(con, [iid])
    t = FakeTodoist()
    shoplist.send(con, client=t)
    assert shoplist.listing(con)["drafts"] == [] and len(shoplist.listing(con)["todoist"]) == 1
    t.complete(t.created[0]["id"])
    assert todoist.reconcile(con, client=t)["bought"] == 1
    assert con.execute("SELECT status FROM ingredients WHERE id=?", (iid,)).fetchone()[0] == "have"


def test_check_status_counts_as_unsure_for_recipes(con):
    _recipe(con)
    gid = _ing(con, "garlic")
    todoist.set_status(con, gid, "check")
    names = {m["name"] for m in pantry.recipe_cards(con)[0]["missing"]}
    assert "garlic" in names and "check" in pantry.STATUSES


# ── Paprika sync ─────────────────────────────────────────────────────────────
class FakePaprika:
    configured = True

    def __init__(self, recipes):
        self.recipes = recipes
        self.fetched = []

    def get(self, path):
        if path == "/v2/sync/recipes/":
            return [{"uid": u, "hash": r["hash"]} for u, r in self.recipes.items()]
        if path == "/v2/sync/categories/":
            return [{"uid": "c1", "name": "Weeknight"}]
        uid = path.split("/")[-2]
        self.fetched.append(uid)
        return dict(self.recipes[uid], uid=uid)

    def download(self, url):
        return b"jpg"


def test_paprika_sync_incremental(con):
    no_llm = lambda p: (_ for _ in ()).throw(RuntimeError())
    recs = {"a": {"hash": "1", "name": "Pasta", "ingredients": "1 lb spaghetti\n2 cloves garlic", "categories": ["c1"],
                  "photo_url": "http://x/a.jpg", "on_favorites": True},
            "b": {"hash": "1", "name": "Old", "ingredients": "1 egg"}}
    fp = FakePaprika(recs)
    assert paprika.sync(con, fp, llm=no_llm)["added"] == 2
    card = next(c for c in pantry.recipe_cards(con) if c["uid"] == "a")
    assert card["photo"] == "a.jpg" and card["favorite"] and card["categories"] == ["Weeknight"]
    fp.fetched.clear()
    del recs["b"]
    recs["a"]["hash"] = "2"
    res = paprika.sync(con, fp, llm=no_llm)
    assert fp.fetched == ["a"] and res == {"total": 1, "added": 0, "updated": 1, "removed": 1}


def test_connect_stores_private_file_and_rejects_bad_login(con, tmp_path):
    import httpx
    class Resp:
        def __init__(s, code, j=None): s.status_code, s._j = code, j or {}
        def json(s): return s._j
    class Http:
        def __init__(s, code): s.code = code
        def post(s, url, data=None): return Resp(s.code, {"result": {"token": "tok"}})
    env = tmp_path / "paprika.env"
    with pytest.raises(paprika.PaprikaError):
        paprika.connect(con, "a@b.c", "wrong", http=Http(401), path=env)
    assert not env.exists()
    paprika.connect(con, " a@b.c ", "pw", http=Http(200), path=env)
    assert env.read_text() == "PAPRIKA_EMAIL=a@b.c\nPAPRIKA_PASSWORD=pw\n"
    assert oct(env.stat().st_mode)[-3:] == "600"
    assert db.kv_get(con, "paprika_token") == "tok"


# ── categories & bulk ────────────────────────────────────────────────────────
def test_rule_categories():
    from larder.categorize import rule_category as rc
    assert rc("garlic powder") == "Spices & Seasonings"      # not Produce
    assert rc("peanut butter") == "Canned & Jarred"          # not Dairy
    assert rc("chicken broth") == "Canned & Jarred"          # not Meat
    assert rc("olive oil") == "Oils & Vinegars"
    assert rc("yellow onion") == "Produce" and rc("feta") == "Dairy & Eggs" and rc("mystery thing") == "Other"


def test_llm_recategorizes_rule_guesses_but_never_manual(con):
    from larder import categorize
    a, b = pantry.ensure_ingredient(con, "tempeh"), pantry.ensure_ingredient(con, "tofu")
    con.execute("UPDATE ingredients SET category='Frozen', cat_src='manual' WHERE id=?", (b,))
    fake = lambda prompt, system=None: json.dumps([{"n": "tempeh", "c": "Dairy & Eggs"}, {"n": "tofu", "c": "Produce"}, {"n": "bogus", "c": "Nope"}])
    assert categorize.run(con, llm=fake) == 1
    cat = lambda i: con.execute("SELECT category, cat_src FROM ingredients WHERE id=?", (i,)).fetchone()
    assert tuple(cat(a)) == ("Dairy & Eggs", "llm") and tuple(cat(b)) == ("Frozen", "manual")


def test_llm_down_keeps_rule_guess(con):
    from larder import categorize
    i = pantry.ensure_ingredient(con, "feta")
    def boom(prompt, system=None): raise RuntimeError("down")
    assert categorize.run(con, llm=boom) == 0
    assert con.execute("SELECT category FROM ingredients WHERE id=?", (i,)).fetchone()[0] == "Dairy & Eggs"


def test_old_database_gets_category_columns(tmp_path):
    import sqlite3
    p = tmp_path / "old.sqlite3"
    c = sqlite3.connect(p); c.execute("CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name TEXT, status TEXT)"); c.commit(); c.close()
    cols = {r[1] for r in db.connect(p).execute("PRAGMA table_info(ingredients)")}
    assert {"category", "cat_src"} <= cols


# ── "check pantry for items" Todoist task ────────────────────────────────────
class FakeTodoist2(FakeTodoist):
    def __init__(self):
        super().__init__()
        self.tasks = {}

    def create_task(self, content, project_id=None, parent_id=None, due_string=None, description=""):
        self.n += 1
        t = {"id": str(self.n), "content": content, "project_id": project_id, "parent_id": parent_id, "due_string": due_string, "checked": False}
        self.tasks[t["id"]] = t
        return t

    def task(self, tid):
        return self.tasks.get(tid) or super().task(tid)


def _check(con, *names):
    for n in names:
        i = pantry.ensure_ingredient(con, n)
        con.execute("UPDATE ingredients SET status='check' WHERE id=?", (i,))
    con.commit()


def test_check_task_has_todays_due_date_and_every_check_item_as_a_subtask(con):
    from larder import checktask
    _check(con, "garlic", "feta", "paprika")
    pantry.ensure_ingredient(con, "rice")                                  # not marked Check: must not appear
    t = FakeTodoist2()
    r = checktask.create(con, client=t)
    parent = next(x for x in t.tasks.values() if x["parent_id"] is None)
    assert parent["content"] == "check pantry for items" and parent["due_string"] == "today"
    assert parent["project_id"] is None                                    # Inbox, never the shared grocery project
    subs = [x for x in t.tasks.values() if x["parent_id"] == parent["id"]]
    assert sorted(x["content"] for x in subs) == ["Feta", "Garlic", "Paprika"]
    assert r["created"] and sorted(r["added"]) == ["feta", "garlic", "paprika"]
    assert all(x["project_id"] is None and x["due_string"] is None for x in subs)


def test_check_task_is_ordered_like_a_walk_through_the_store_sections(con):
    from larder import checktask
    _check(con, "paprika", "feta", "garlic")
    assert [i["name"] for i in checktask.items(con)] == ["garlic", "feta", "paprika"]   # produce, dairy, spices


def test_pressing_again_same_day_only_adds_new_items_to_the_same_task(con):
    from larder import checktask
    _check(con, "garlic")
    t = FakeTodoist2()
    checktask.create(con, client=t)
    n_parents = lambda: len([x for x in t.tasks.values() if x["parent_id"] is None])
    assert checktask.create(con, client=t)["added"] == [] and n_parents() == 1      # nothing new: nothing created
    _check(con, "feta")
    r = checktask.create(con, client=t)
    assert not r["created"] and r["added"] == ["feta"] and n_parents() == 1
    assert checktask.today_status(con)["n"] == 2


def test_a_finished_check_task_is_recreated_instead_of_adding_to_a_closed_one(con):
    from larder import checktask
    _check(con, "garlic")
    t = FakeTodoist2()
    checktask.create(con, client=t)
    first = next(x for x in t.tasks.values() if x["parent_id"] is None)
    first["checked"] = True
    r = checktask.create(con, client=t)
    assert r["created"] and len([x for x in t.tasks.values() if x["parent_id"] is None]) == 2


def test_nothing_marked_check_creates_nothing(con):
    from larder import checktask
    t = FakeTodoist2()
    assert checktask.create(con, client=t) == {"created": False, "added": [], "empty": True} and t.tasks == {}


def test_completing_a_check_subtask_in_todoist_does_not_mark_the_item_in_stock(con):
    """Completing a subtask means 'I looked', not 'I have it'. Larder must not restock from it."""
    from larder import checktask
    _check(con, "garlic")
    t = FakeTodoist2()
    checktask.create(con, client=t)
    todoist.reconcile(con, client=t)
    assert con.execute("SELECT status FROM ingredients WHERE name='garlic'").fetchone()[0] == "check"


# ── bake vs cook ─────────────────────────────────────────────────────────────
def test_rule_kind_baked_goods_vs_meals():
    from larder.kind import rule_kind as rk
    assert rk("Best Fudgiest Brownies") == "bake" and rk("Beautiful Burger Buns") == "bake" and rk("One Bowl Vegan Banana Bread") == "bake"
    assert rk("Baked Salmon with Lemon Sauce") == "cook"                      # oven meal, not a baked good
    assert rk("Hot Cross Pancakes") == "cook" and rk("Key Lime Pie Popsicles") == "cook" and rk("Egg Roll in a Bowl") == "cook"
    assert rk("Mystery Treat", "2 cups flour; 2 tsp baking powder", "Preheat the oven and bake 20 minutes") == "bake"
    assert rk("Waffles", "2 cups flour; 2 tsp baking powder", "Preheat the waffle iron") == "cook"


def test_kind_llm_refines_rule_guesses_accepts_either_field_name_and_never_overrides_manual(con):
    from larder import kind
    _recipe(con, uid="a", name="Popsicle Pie")                               # rule says cook (excluded word)
    _recipe(con, uid="b", name="Plain Pasta")
    _recipe(con, uid="c", name="Mystery Loaf")
    con.execute("UPDATE recipes SET kind='cook', kind_src='manual' WHERE uid='c'"); con.commit()
    fake = lambda prompt, system=None: json.dumps([{"uid": "a", "k": "bake"}, {"u": "b", "k": "cook"}, {"uid": "c", "k": "bake"}, {"uid": "zzz", "k": "bake"}])
    assert kind.run(con, llm=fake) == 2                                      # c is manual: not even asked
    got = {r["uid"]: (r["kind"], r["kind_src"]) for r in con.execute("SELECT uid, kind, kind_src FROM recipes")}
    assert got == {"a": ("bake", "llm"), "b": ("cook", "llm"), "c": ("cook", "manual")}


def test_kind_llm_down_keeps_rule_guess_and_cards_carry_kind(con):
    from larder import kind
    _recipe(con, uid="a", name="Chocolate Chip Cookies")
    def boom(prompt, system=None): raise RuntimeError("down")
    assert kind.run(con, llm=boom) == 0
    assert pantry.recipe_cards(con)[0]["kind"] == "bake"


def test_manual_kind_survives_resync(con):
    _recipe(con, uid="a", name="Chocolate Chip Cookies")
    con.execute("UPDATE recipes SET kind='cook', kind_src='manual' WHERE uid='a'"); con.commit()
    _recipe(con, uid="a", name="Chocolate Chip Cookies")                     # same recipe arrives again from Paprika
    assert con.execute("SELECT kind, kind_src FROM recipes WHERE uid='a'").fetchone()[:] == ("cook", "manual")


# ── round 2: freshness decay, reversible merges ──────────────────────────────
def test_decay_moves_stale_perishables_to_check_and_leaves_shelf_stable_alone(con):
    import time as _t
    now = _t.time()
    items = {n: pantry.ensure_ingredient(con, n) for n in ("spinach", "chicken thighs", "olive oil", "rice")}
    for n, i in items.items():
        con.execute("UPDATE ingredients SET status='have', updated_at=? WHERE id=?", (now - 20 * 86400, i))
    con.execute("UPDATE ingredients SET status='low', updated_at=? WHERE id=?", (now - 1 * 86400, items["spinach"]))   # fresh: stays
    con.commit()
    moved = pantry.decay(con, now)
    assert moved == ["chicken thighs"]                                       # produce 6d (spinach is only 1d old), meat 4d; oil & rice never
    row = con.execute("SELECT status, decayed_from FROM ingredients WHERE id=?", (items["chicken thighs"],)).fetchone()
    assert tuple(row) == ("check", "have")
    todoist.set_status(con, items["chicken thighs"], "have")                # the user's answer clears the decay marker
    assert con.execute("SELECT decayed FROM ingredients WHERE id=?", (items["chicken thighs"],)).fetchone()[0] is None


def test_decay_can_be_turned_off(con):
    import time as _t
    i = pantry.ensure_ingredient(con, "milk")
    con.execute("UPDATE ingredients SET status='have', updated_at=? WHERE id=?", (_t.time() - 99 * 86400, i))
    db.kv_set(con, "decay_enabled", "0")
    assert pantry.decay(con) == []


def test_merge_then_undo_restores_everything(con):
    _recipe(con, lines=("3 green onions", "2 scallions", "1 lime"))
    green, scal = pantry.find_ingredient(con, "green onions")["id"], pantry.find_ingredient(con, "scallions")["id"]
    lime = _ing(con, "lime")
    pantry.set_flags(con, green, bookmark=True)
    con.execute("UPDATE ingredients SET status='out' WHERE id=?", (green,))
    pantry.add_link(con, green, lime, "pinch", "", "manual", "confirmed")
    shoplist.add(con, [green])
    con.commit()
    before_lines = con.execute("SELECT pos, ingredient_id FROM recipe_lines ORDER BY pos").fetchall()
    mid = pantry.merge(con, green, scal); con.commit()
    assert pantry.find_ingredient(con, "green onions")["id"] == scal          # alias now resolves to scallions
    pantry.unmerge(con, mid); con.commit()
    g = pantry.find_ingredient(con, "green onions")
    assert g["id"] == green and g["status"] == "out" and g["bookmark"] == 1
    assert con.execute("SELECT pos, ingredient_id FROM recipe_lines ORDER BY pos").fetchall() == before_lines
    assert con.execute("SELECT COUNT(*) FROM ingredient_links WHERE ingredient_id=? AND sub_id=?", (green, lime)).fetchone()[0] == 1
    assert shoplist.listing(con)["drafts"][0]["ingredient_id"] == green
    assert "green onions" not in json.loads(con.execute("SELECT aliases FROM ingredients WHERE id=?", (scal,)).fetchone()[0])
    import pytest as _p
    with _p.raises(pantry.UndoError):
        pantry.unmerge(con, mid)                                              # can't undo twice


# ── round 3: cooking log, kid tag, trip unlocks ──────────────────────────────
def test_made_it_feeds_cards_and_weekly_stats(con):
    import time as _t
    _recipe(con)
    now = _t.time()
    for t in (now - 2 * 3600, now - 30 * 86400):
        con.execute("INSERT INTO cooks(recipe_uid, cooked_at) VALUES('r1', ?)", (t,))
    con.commit()
    c = pantry.recipe_cards(con)[0]
    assert c["times_made"] == 2 and abs(c["last_made"] - (now - 2 * 3600)) < 1
    s = pantry.cooking_stats(con, now)
    assert s["last7"] == 1 and s["total"] == 2 and s["best_week"] >= 1


def test_shopping_trip_unlock_is_recorded_once_per_trip(con):
    from larder import server
    _recipe(con)
    for n in ("garlic", "rice"):
        con.execute("UPDATE ingredients SET status='have' WHERE id=?", (_ing(con, n),))
    con.commit()
    before = server.ready_uids(con)
    assert "r1" not in before                                   # lime still missing
    con.execute("UPDATE ingredients SET status='have' WHERE id=?", (_ing(con, "lime"),)); con.commit()
    server.note_unlocks(con, before, ["lime"], "todoist")
    u = json.loads(db.kv_get(con, "unlocked"))
    assert u["recipes"] == ["r1"] and u["items"] == ["lime"]


# ── round 4: weekly plan, snap ───────────────────────────────────────────────
def test_plan_shop_merges_the_weeks_missing_items_into_drafts(con, monkeypatch):
    from larder import server
    _recipe(con, uid="a", lines=("1 lime", "1 cup rice"), name="Rice Bowl")
    _recipe(con, uid="b", lines=("1 lime", "2 cloves garlic"), name="Garlic Lime")
    _recipe(con, uid="c", lines=("1 egg",), name="Not planned")
    con.execute("UPDATE ingredients SET status='have' WHERE name='rice'")
    for u in ("a", "b"):
        con.execute("INSERT INTO plan(recipe_uid, added_at) VALUES(?, 0)", (u,))
    con.commit()
    monkeypatch.setattr(server, "conn", lambda: __import__("contextlib").nullcontext(con))
    r = server.plan_shop()
    assert sorted(r["added"]) == ["garlic", "lime"]                         # lime once, egg not at all
    lime = next(d for d in shoplist.listing(con)["drafts"] if d["name"] == "lime")
    assert lime["note"] == "This week: Rice Bowl, Garlic Lime" and lime["source"] == "plan"


def test_snap_matches_pantry_names_aliases_and_new_items(con):
    from larder import snap
    pantry.ensure_ingredient(con, "milk"); pantry.ensure_ingredient(con, "scallions")
    pantry.add_alias(con, pantry.find_ingredient(con, "scallions")["id"], "green onions"); con.commit()
    fake = lambda img, mime, names: 'Here you go: {"kind": "receipt", "items": [{"name": "whole milk", "match": "milk"}, {"name": "green onions", "match": null}, {"name": "kimchi", "match": null}, {"name": "milk", "match": "milk"}]}'
    r = snap.analyze(con, "AAAA", llm=fake)
    assert r["kind"] == "receipt"
    got = {(i["name"], i["pantry_name"]) for i in r["items"]}
    assert got == {("whole milk", "milk"), ("green onions", "scallions"), ("kimchi", None)}   # duplicate milk collapsed
