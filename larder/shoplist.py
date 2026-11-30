"""Larder's own shopping list: a staging area in front of Todoist.

Everything that wants to go on the list (a pantry item's cart button, "add missing" from a recipe, a restock) lands here as a
*draft*. Nothing reaches Todoist until the user presses Send; there is deliberately no automatic mode. Drafts that sit unsent get
louder in the UI (badge, banner) so they cannot be forgotten. Sent items become Todoist tasks tracked in list_items, so checking
one off in Todoist still restocks the ingredient.
"""
import json
import time

from . import db, pantry
from .pantry import find_ingredient, on_list_ids

def _title(name: str) -> str:
    return name[:1].upper() + name[1:]


def add(con, ing_ids=None, names=None, recipe_uid: str | None = None, source: str = "manual", note: str = "") -> dict:
    """Draft items onto the list. Skips anything already drafted or already open in Todoist. Never sends."""
    listed = on_list_ids(con)
    recipe = con.execute("SELECT name FROM recipes WHERE uid=?", (recipe_uid,)).fetchone() if recipe_uid else None
    note = note or (f"For: {recipe['name']}" if recipe else "")
    added = []
    wanted = [(i, None) for i in dict.fromkeys(ing_ids or [])] + [(None, n.strip()) for n in (names or []) if n and n.strip()]
    for iid, free in wanted:
        if iid is None:                                    # typed text: reuse a matching ingredient, else keep it as a plain item
            ing = find_ingredient(con, free.lower())
            iid = ing["id"] if ing else None
        if iid is not None:
            if iid in listed:
                continue
            ing = con.execute("SELECT name FROM ingredients WHERE id=?", (iid,)).fetchone()
            if not ing:
                continue
            name = ing["name"]
        else:
            name = free.lower()
            if con.execute("SELECT 1 FROM shop_items WHERE state='draft' AND ingredient_id IS NULL AND name=?", (name,)).fetchone():
                continue
        con.execute("INSERT INTO shop_items(ingredient_id,name,note,recipe_uid,source,state,added_at) VALUES(?,?,?,?,?,'draft',?)",
                          (iid, name, note, recipe_uid, source, time.time()))
        added.append(name)
        if iid is not None:
            listed.add(iid)
    if added:
        db.log_event(con, "shop_add", json.dumps({"items": added, "source": source}))
    con.commit()
    return {"added": added}


def send(con, item_ids=None, client=None) -> list[str]:
    """Create Todoist tasks for drafts (all of them, or just these ids). Returns the names sent."""
    from . import todoist
    q = "SELECT * FROM shop_items WHERE state='draft'"
    rows = con.execute(q).fetchall()
    if item_ids is not None:
        want = set(item_ids)
        rows = [r for r in rows if r["id"] in want]
    if not rows:
        return []
    client = client or todoist.Todoist()
    fallback = None
    sent = []
    for r in rows:
        section = None
        if r["ingredient_id"] is not None:
            section = (con.execute("SELECT section_id FROM ingredients WHERE id=?", (r["ingredient_id"],)).fetchone() or {"section_id": None})["section_id"]
        if not section:
            fallback = fallback or todoist.default_section(con, client)
            section = fallback
        desc = (r["note"] + " " if r["note"] else "") + "(added by Larder)"
        t = client.create(_title(r["name"]), section, desc)
        con.execute("INSERT OR REPLACE INTO list_items(task_id,ingredient_id,content,recipe_uid,created_by_us,seen_at) VALUES(?,?,?,?,1,?)",
                    (str(t["id"]), r["ingredient_id"], _title(r["name"]), r["recipe_uid"], time.time()))
        con.execute("UPDATE shop_items SET state='sent', task_id=? WHERE id=?", (str(t["id"]), r["id"]))
        sent.append(r["name"])
        con.commit()                                       # one at a time: a failure midway never loses what already went
    db.log_event(con, "shop_send", json.dumps({"items": sent}))
    con.commit()
    return sent


def remove(con, item_id: int) -> dict | None:
    r = con.execute("SELECT * FROM shop_items WHERE id=? AND state='draft'", (item_id,)).fetchone()
    if not r:
        return None
    con.execute("UPDATE shop_items SET state='removed' WHERE id=?", (item_id,))
    con.commit()
    return dict(r)


def got(con, item_id: int) -> dict | None:
    """'I bought it' for a draft that never went to Todoist: restock the ingredient and drop the line."""
    r = remove(con, item_id)
    if r and r["ingredient_id"] is not None:
        con.execute("UPDATE ingredients SET status='have', updated_at=? WHERE id=?", (time.time(), r["ingredient_id"]))
        con.commit()
    return r


def listing(con) -> dict:
    """Drafts (store-section order) and the open Todoist items, for the shopping-list drawer."""
    from .icons import icon_for
    order = {c: i for i, c in enumerate(__import__("larder.categorize", fromlist=["CATEGORIES"]).CATEGORIES)}
    drafts = []
    for r in con.execute("""SELECT s.*, i.category AS cat, rc.name AS recipe_name FROM shop_items s
                            LEFT JOIN ingredients i ON i.id=s.ingredient_id LEFT JOIN recipes rc ON rc.uid=s.recipe_uid
                            WHERE s.state='draft'"""):
        cat = r["cat"] or "Other"
        drafts.append({"id": r["id"], "ingredient_id": r["ingredient_id"], "name": r["name"], "note": r["note"], "source": r["source"],
                       "recipe_uid": r["recipe_uid"], "recipe_name": r["recipe_name"], "category": cat, "icon": icon_for(r["name"], cat),
                       "added_at": r["added_at"]})
    drafts.sort(key=lambda d: (order.get(d["category"], 99), d["name"]))
    todo = []
    for r in con.execute("""SELECT l.task_id, l.content, l.ingredient_id, l.recipe_uid, l.created_by_us, i.name AS ing, i.category AS cat
                            FROM list_items l LEFT JOIN ingredients i ON i.id=l.ingredient_id WHERE l.state='open'"""):
        cat = r["cat"] or "Other"
        nm = r["ing"] or r["content"]
        todo.append({"task_id": r["task_id"], "ingredient_id": r["ingredient_id"], "name": nm.lower(), "ours": bool(r["created_by_us"]),
                     "category": cat, "icon": icon_for(nm, cat)})
    todo.sort(key=lambda d: (order.get(d["category"], 99), d["name"]))
    return {"drafts": drafts, "todoist": todo}
