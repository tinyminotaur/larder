"""Pantry ingredients and recipe-card readiness. Pure DB logic, no network."""
import json
import time

from .icons import icon_for

from . import db

from .parse import key

STATUSES = ("unknown", "have", "low", "out", "check")   # check = the user wants to look in the cupboard; counts as unsure, like unknown


def find_ingredient(con, name: str):
    """Exact name, then matching key against names and aliases. Pantry is small (hundreds), so a scan is fine."""
    if not name:
        return None
    r = con.execute("SELECT * FROM ingredients WHERE name=?", (name,)).fetchone()
    if r:
        return r
    k = key(name)
    if not k:
        return None
    for r in con.execute("SELECT * FROM ingredients"):
        if key(r["name"]) == k or k in {key(a) for a in json.loads(r["aliases"] or "[]")}:
            return r
    return None


def ensure_ingredient(con, name: str, basic: bool = False) -> int:
    r = find_ingredient(con, name)
    if r:
        if basic and not r["basic"]:
            con.execute("UPDATE ingredients SET basic=1 WHERE id=?", (r["id"],))
        return r["id"]
    from .categorize import rule_category
    cur = con.execute("INSERT INTO ingredients(name,basic,status,category,cat_src,updated_at) VALUES(?,?,?,?,'rule',?)",
                      (name.strip().lower(), int(basic), "have" if basic else "unknown", rule_category(name), time.time()))
    return cur.lastrowid


def add_alias(con, ing_id: int, alias: str) -> None:
    r = con.execute("SELECT name, aliases FROM ingredients WHERE id=?", (ing_id,)).fetchone()
    if not r or key(alias) == key(r["name"]):
        return
    al = json.loads(r["aliases"] or "[]")
    if key(alias) not in {key(a) for a in al}:
        al.append(alias.strip().lower())
        con.execute("UPDATE ingredients SET aliases=? WHERE id=?", (json.dumps(al), ing_id))


def on_list_ids(con) -> set[int]:
    """Ingredients already headed to the store: open Todoist tasks plus Larder drafts."""
    return {r[0] for r in con.execute(
        "SELECT ingredient_id FROM list_items WHERE state='open' AND ingredient_id IS NOT NULL "
        "UNION SELECT ingredient_id FROM shop_items WHERE state='draft' AND ingredient_id IS NOT NULL")}


def list_states(con) -> dict[int, str]:
    """ingredient id -> 'todoist' (an open task exists) or 'draft' (only on Larder's own list, not sent). Todoist wins."""
    out = {r[0]: "draft" for r in con.execute("SELECT ingredient_id FROM shop_items WHERE state='draft' AND ingredient_id IS NOT NULL")}
    out.update({r[0]: "todoist" for r in con.execute("SELECT ingredient_id FROM list_items WHERE state='open' AND ingredient_id IS NOT NULL")})
    return out


def card_state(missing: int, missing_on_list: int) -> str:
    """ready: have it all · shopping: everything missing is already on the list · almost: 1-2 short · far: 3+."""
    if missing == 0:
        return "ready"
    if missing_on_list == missing:
        return "shopping"
    if missing <= 2:
        return "almost"
    return "far"


# ── swaps ────────────────────────────────────────────────────────────────────
RANK = {"same": 3, "good": 2, "ok": 1, "pinch": 0}
SWAP_LEVELS = ("same", "good", "ok", "pinch")     # settings value = the weakest quality that still counts as "have it"
QUALITIES = tuple(RANK)


def swaps_min(con) -> str:
    v = db.kv_get(con, "swaps_min") or "good"
    return v if v in RANK else "good"


def load_links(con) -> dict[int, list[dict]]:
    """ingredient_id -> every non-rejected way to stand in for it, best first."""
    out: dict[int, list[dict]] = {}
    for r in con.execute("SELECT * FROM ingredient_links WHERE state!='rejected'"):
        out.setdefault(r["ingredient_id"], []).append(
            {"sub_id": r["sub_id"], "quality": r["quality"], "note": r["note"], "state": r["state"], "src": r["src"]})
    for v in out.values():
        v.sort(key=lambda x: -RANK[x["quality"]])
    return out


def covering_swap(con, ing_id: int, links=None) -> dict | None:
    """An owned stand-in good enough under the current strictness, or None. Powers 'I keep onion stocked and have yellow onion'."""
    links = links if links is not None else load_links(con)
    floor = RANK[swaps_min(con)]
    for l in links.get(ing_id, []):
        sub = con.execute("SELECT status, basic FROM ingredients WHERE id=?", (l["sub_id"],)).fetchone()
        if sub and sub["status"] in ("have", "low") and not sub["basic"] and RANK[l["quality"]] >= floor:
            return l
    return None


def set_flags(con, ing_id: int, staple: bool | None = None, bookmark: bool | None = None) -> None:
    """Two independent flags. Neither ever puts anything on a list by itself."""
    if staple is not None:
        con.execute("UPDATE ingredients SET staple=? WHERE id=?", (int(staple), ing_id))
    if bookmark is not None:
        con.execute("UPDATE ingredients SET bookmark=? WHERE id=?", (int(bookmark), ing_id))


def restock(con) -> list[dict]:
    """Staples that are out or low, minus ones already on a list or covered by a stand-in. The user adds them on purpose."""
    listed, links = on_list_ids(con), load_links(con)
    out = []
    for r in con.execute("SELECT * FROM ingredients WHERE staple=1 AND basic=0 AND status IN ('out','low') ORDER BY name"):
        if r["id"] in listed:
            continue
        cover = covering_swap(con, r["id"], links)
        if cover:
            continue
        out.append({"id": r["id"], "name": r["name"], "status": r["status"], "category": r["category"] or "Other"})
    out.sort(key=lambda x: (x["status"] != "out", x["name"]))
    return out


def add_link(con, a: int, b: int, quality: str, note: str = "", src: str = "llm", state: str = "suggested") -> None:
    """a = what the recipe asks for, b = what can stand in. LLM suggestions never overwrite something the user has decided."""
    if a == b or quality not in RANK:
        return
    pairs = [(a, b)] + ([(b, a)] if quality == "same" else [])
    for x, y in pairs:
        old = con.execute("SELECT src, state FROM ingredient_links WHERE ingredient_id=? AND sub_id=?", (x, y)).fetchone()
        if old and src == "llm" and (old["src"] == "manual" or old["state"] != "suggested"):
            continue
        con.execute("""INSERT INTO ingredient_links(ingredient_id,sub_id,quality,note,src,state,created_at) VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(ingredient_id,sub_id) DO UPDATE SET quality=excluded.quality, note=excluded.note,
                       src=excluded.src, state=excluded.state""", (x, y, quality, note[:120], src, state, time.time()))


def set_link(con, a: int, b: int, quality: str, note: str = "") -> None:
    """The user's decision about a pair. quality 'never' = reject (remembered, so it is not suggested again)."""
    if quality == "never":
        for x, y in ((a, b), (b, a)):
            was = con.execute("SELECT quality FROM ingredient_links WHERE ingredient_id=? AND sub_id=?", (x, y)).fetchone()
            if (x, y) == (a, b) or (was and was["quality"] == "same"):
                con.execute("""INSERT INTO ingredient_links(ingredient_id,sub_id,quality,note,src,state,created_at)
                               VALUES(?,?,?,?,'manual','rejected',?)
                               ON CONFLICT(ingredient_id,sub_id) DO UPDATE SET state='rejected', src='manual'""",
                            (x, y, was["quality"] if was else "pinch", "", time.time()))
        return
    add_link(con, a, b, quality, note, src="manual", state="confirmed")


def confirm_pair(con, a: int, b: int) -> None:
    con.execute("UPDATE ingredient_links SET state='confirmed' WHERE (ingredient_id=? AND sub_id=?) OR (ingredient_id=? AND sub_id=?)",
                (a, b, b, a))


def merge(con, from_id: int, into_id: int) -> int | None:
    """Fold one ingredient into another: recipes, list items, aliases and status follow. Links to/from it are dropped.
    Everything needed to reverse it is recorded in `merges`; returns that row's id (for Undo)."""
    if from_id == into_id:
        return None
    f = con.execute("SELECT * FROM ingredients WHERE id=?", (from_id,)).fetchone()
    t = con.execute("SELECT * FROM ingredients WHERE id=?", (into_id,)).fetchone()
    if not f or not t:
        return None
    hist = {
        "from": dict(f),
        "into_before": {k: t[k] for k in ("status", "staple", "bookmark", "section_id", "aliases", "updated_at", "decayed", "decayed_from")},
        "lines": [[r[0], r[1]] for r in con.execute("SELECT recipe_uid, pos FROM recipe_lines WHERE ingredient_id=?", (from_id,))],
        "list_items": [r[0] for r in con.execute("SELECT task_id FROM list_items WHERE ingredient_id=?", (from_id,))],
        "shop_items": [r[0] for r in con.execute("SELECT id FROM shop_items WHERE ingredient_id=?", (from_id,))],
        "links": [dict(r) for r in con.execute("SELECT * FROM ingredient_links WHERE ingredient_id=? OR sub_id=?", (from_id, from_id))],
    }
    cur = con.execute("INSERT INTO merges(from_id,into_id,from_name,into_name,data,created_at) VALUES(?,?,?,?,?,?)",
                      (from_id, into_id, f["name"], t["name"], json.dumps(hist), time.time()))
    con.execute("UPDATE recipe_lines SET ingredient_id=? WHERE ingredient_id=?", (into_id, from_id))
    con.execute("UPDATE list_items SET ingredient_id=? WHERE ingredient_id=?", (into_id, from_id))
    con.execute("UPDATE shop_items SET ingredient_id=? WHERE ingredient_id=?", (into_id, from_id))
    if t["status"] == "unknown" and f["status"] != "unknown":
        con.execute("UPDATE ingredients SET status=?, updated_at=? WHERE id=?", (f["status"], time.time(), into_id))
    for flag in ("staple", "bookmark"):
        if f[flag] and not t[flag]:
            con.execute(f"UPDATE ingredients SET {flag}=1 WHERE id=?", (into_id,))
    if f["section_id"] and not t["section_id"]:
        con.execute("UPDATE ingredients SET section_id=? WHERE id=?", (f["section_id"], into_id))
    con.execute("DELETE FROM ingredients WHERE id=?", (from_id,))        # links cascade
    add_alias(con, into_id, f["name"])
    for a in json.loads(f["aliases"] or "[]"):
        add_alias(con, into_id, a)
    return cur.lastrowid


class UndoError(RuntimeError):
    pass


def unmerge(con, merge_id: int) -> str:
    """Reverse a merge: the folded-in ingredient comes back with its recipes, list items, links and flags."""
    m = con.execute("SELECT * FROM merges WHERE id=?", (merge_id,)).fetchone()
    if not m:
        raise UndoError("No such merge")
    if m["undone"]:
        raise UndoError("Already undone")
    if not con.execute("SELECT 1 FROM ingredients WHERE id=?", (m["into_id"],)).fetchone():
        raise UndoError(f"Can't undo: {m['into_name']} has since been merged or removed")
    d = json.loads(m["data"])
    f = d["from"]
    cols = [r[1] for r in con.execute("PRAGMA table_info(ingredients)")]
    keep = {k: v for k, v in f.items() if k in cols}
    if con.execute("SELECT 1 FROM ingredients WHERE id=?", (f["id"],)).fetchone():
        keep.pop("id")                                       # its old id got reused: come back under a new one
    if con.execute("SELECT 1 FROM ingredients WHERE name=? COLLATE NOCASE", (f["name"],)).fetchone():
        raise UndoError(f"Can't undo: there is already an item called {f['name']}")
    cur = con.execute(f"INSERT INTO ingredients({','.join(keep)}) VALUES({','.join('?' * len(keep))})", list(keep.values()))
    new_id = keep.get("id", cur.lastrowid)
    for uid, pos in d["lines"]:
        con.execute("UPDATE recipe_lines SET ingredient_id=? WHERE recipe_uid=? AND pos=? AND ingredient_id=?", (new_id, uid, pos, m["into_id"]))
    for tid in d["list_items"]:
        con.execute("UPDATE list_items SET ingredient_id=? WHERE task_id=?", (new_id, tid))
    for sid in d["shop_items"]:
        con.execute("UPDATE shop_items SET ingredient_id=? WHERE id=?", (new_id, sid))
    for l in d["links"]:
        a = new_id if l["ingredient_id"] == f["id"] else l["ingredient_id"]
        b = new_id if l["sub_id"] == f["id"] else l["sub_id"]
        if con.execute("SELECT 1 FROM ingredients WHERE id=?", (a,)).fetchone() and con.execute("SELECT 1 FROM ingredients WHERE id=?", (b,)).fetchone():
            con.execute("INSERT OR IGNORE INTO ingredient_links(ingredient_id,sub_id,quality,note,src,state,created_at) VALUES(?,?,?,?,?,?,?)",
                        (a, b, l["quality"], l["note"], l["src"], l["state"], l["created_at"]))
    ib = d["into_before"]
    con.execute("UPDATE ingredients SET status=?, staple=?, bookmark=?, section_id=?, aliases=?, updated_at=?, decayed=?, decayed_from=? WHERE id=?",
                (ib["status"], ib["staple"], ib["bookmark"], ib["section_id"], ib["aliases"], ib["updated_at"], ib.get("decayed"), ib.get("decayed_from"), m["into_id"]))
    con.execute("UPDATE merges SET undone=1 WHERE id=?", (merge_id,))
    return f["name"]


def recent_merges(con, n: int = 10) -> list[dict]:
    return [{"id": r["id"], "from": r["from_name"], "into": r["into_name"], "at": r["created_at"]}
            for r in con.execute("SELECT * FROM merges WHERE undone=0 ORDER BY id DESC LIMIT ?", (n,))]


# ── freshness ────────────────────────────────────────────────────────────────
# Days an item marked Have/Low stays trusted before it comes back to Check. Sections not listed are shelf-stable and never decay.
SHELF_DAYS = {"Produce": 6, "Meat & Seafood": 4, "Dairy & Eggs": 12, "Bakery & Bread": 6, "Snacks & Drinks": 45, "Sauces & Condiments": 120}


def decay_enabled(con) -> bool:
    return (db.kv_get(con, "decay_enabled") or "1") == "1"


def decay(con, now: float | None = None) -> list[str]:
    """Move stale Have/Low items to Check. Returns the names moved. Off when the user turns it off."""
    if not decay_enabled(con):
        return []
    now = now or time.time()
    moved = []
    for r in con.execute("SELECT id, name, status, category, updated_at FROM ingredients WHERE basic=0 AND status IN ('have','low')").fetchall():
        days = SHELF_DAYS.get(r["category"] or "Other")
        if days and r["updated_at"] and now - r["updated_at"] > days * 86400:
            con.execute("UPDATE ingredients SET status='check', decayed=?, decayed_from=?, updated_at=? WHERE id=?", (now, r["status"], now, r["id"]))
            moved.append(r["name"])
    if moved:
        db.log_event(con, "decay", json.dumps(moved))
        con.commit()
    return moved


STATE_ORDER = {"ready": 0, "almost": 1, "shopping": 2, "far": 3}


def cooking_stats(con, now: float | None = None) -> dict:
    """For the streak chip: cooked this week (Mon-Sun, local time) and in the last 7 days, and the best week so far."""
    import datetime as _dt
    now = now or time.time()
    today = _dt.date.fromtimestamp(now)
    week_start = _dt.datetime.combine(today - _dt.timedelta(days=today.weekday()), _dt.time()).timestamp()
    rows = [r[0] for r in con.execute("SELECT cooked_at FROM cooks")]
    weeks: dict[str, int] = {}
    for t in rows:
        d = _dt.date.fromtimestamp(t)
        k = (d - _dt.timedelta(days=d.weekday())).isoformat()
        weeks[k] = weeks.get(k, 0) + 1
    return {"this_week": sum(1 for t in rows if t >= week_start), "last7": sum(1 for t in rows if t >= now - 7 * 86400),
            "best_week": max(weeks.values(), default=0), "total": len(rows)}


def recipe_cards(con, uid: str | None = None) -> list[dict]:
    lstate = list_states(con)
    made = {r[0]: (r[1], r[2]) for r in con.execute("SELECT recipe_uid, MAX(cooked_at), COUNT(*) FROM cooks GROUP BY recipe_uid")}
    listed = set(lstate)
    ings = {r["id"]: dict(r) for r in con.execute("SELECT * FROM ingredients")}
    q = "SELECT * FROM recipes WHERE hidden=0" + (" AND uid=?" if uid else "")
    recipes = con.execute(q, (uid,) if uid else ()).fetchall()
    lines_by = {}
    for r in con.execute("SELECT * FROM recipe_lines ORDER BY recipe_uid, pos"):
        lines_by.setdefault(r["recipe_uid"], []).append(r)
    links = load_links(con)
    min_rank = RANK[swaps_min(con)]
    cards = []
    for rec in recipes:
        required, missing, low, seen, swaps, opt_ids = [], [], [], set(), [], []
        for ln in lines_by.get(rec["uid"], []):
            iid = ln["ingredient_id"]
            if ln["optional"] and iid is not None and not ln["header"] and not ings[iid]["basic"] and iid not in opt_ids:
                opt_ids.append(iid)
            if ln["header"] or ln["optional"] or iid is None or iid in seen:
                continue
            seen.add(iid)
            ing = ings[iid]
            if ing["basic"]:
                continue
            required.append(iid)
            item = {"id": iid, "name": ing["name"], "status": ing["status"], "on_list": iid in listed, "draft": lstate.get(iid) == "draft", "icon": icon_for(ing["name"], ing["category"])}
            if ing["status"] in ("out", "unknown", "check"):
                owned = [l for l in links.get(iid, []) if ings[l["sub_id"]]["status"] in ("have", "low") and not ings[l["sub_id"]]["basic"]]
                counted = [l for l in owned if RANK[l["quality"]] >= min_rank]
                if counted:                                   # best counted swap covers it
                    l = counted[0]
                    swaps.append({"id": iid, "name": ing["name"], "using_id": l["sub_id"], "using": ings[l["sub_id"]]["name"],
                                  "quality": l["quality"], "note": l["note"]})
                else:
                    item["maybe"] = [{"id": l["sub_id"], "name": ings[l["sub_id"]]["name"], "quality": l["quality"]} for l in owned[:3]]
                    missing.append(item)
            elif ing["status"] == "low":
                low.append(item)
        on_list = sum(m["on_list"] for m in missing)
        n_draft = sum(m["draft"] for m in missing)
        cards.append({
            "uid": rec["uid"], "name": rec["name"], "photo": rec["photo"], "rating": rec["rating"],
            "favorite": bool(rec["on_favorites"]), "categories": json.loads(rec["categories"] or "[]"),
            "total_time": rec["total_time"], "required": len(required), "missing": missing, "low": low,
            "missing_on_list": on_list, "missing_drafts": n_draft, "state": card_state(len(missing), on_list), "swaps": swaps,
            "kind": rec["kind"] or "cook", "kid": bool(rec["kid"]),
            "last_made": made.get(rec["uid"], (None, 0))[0], "times_made": made.get(rec["uid"], (None, 0))[1], "ing_ids": required, "opt_ids": opt_ids, "rating_n": rec["rating"], "time": rec["total_time"] or rec["cook_time"] or "",
        })
    cards.sort(key=lambda c: (STATE_ORDER[c["state"]], len(c["missing"]), -c["rating"], c["name"].lower()))
    return cards


def recipe_detail(con, uid: str) -> dict | None:
    cards = recipe_cards(con, uid)
    rec = con.execute("SELECT * FROM recipes WHERE uid=?", (uid,)).fetchone()
    if not rec or not cards:
        return None
    lstate = list_states(con)
    listed = set(lstate)
    links, ings = load_links(con), {r["id"]: r for r in con.execute("SELECT id, name, status, basic FROM ingredients")}
    swapped = {s["id"]: s for s in cards[0]["swaps"]}
    lines = []
    for ln in con.execute("""SELECT l.*, i.name AS ing_name, i.status, i.basic, i.staple, i.category FROM recipe_lines l
                             LEFT JOIN ingredients i ON i.id=l.ingredient_id WHERE recipe_uid=? ORDER BY pos""", (uid,)):
        lines.append({"pos": ln["pos"], "line": ln["line"], "header": bool(ln["header"]),
                      "optional": bool(ln["optional"]), "ingredient_id": ln["ingredient_id"],
                      "ingredient": ln["ing_name"], "icon": icon_for(ln["ing_name"], ln["category"]) if ln["ing_name"] else None, "status": ln["status"], "basic": bool(ln["basic"]),
                      "staple": bool(ln["staple"]), "on_list": ln["ingredient_id"] in listed, "draft": lstate.get(ln["ingredient_id"]) == "draft",
                      "swap": swapped.get(ln["ingredient_id"]),
                      "options": [{"id": l["sub_id"], "name": ings[l["sub_id"]]["name"], "status": ings[l["sub_id"]]["status"],
                                   "quality": l["quality"], "note": l["note"], "state": l["state"]}
                                  for l in links.get(ln["ingredient_id"], [])[:6]]
                                 if ln["status"] in ("out", "unknown", "check") and not ln["basic"] else []})
    d = dict(rec)
    d["categories"] = json.loads(d["categories"] or "[]")
    return {**d, **cards[0], "lines": lines}


def pantry_list(con) -> list[dict]:
    lstate = list_states(con)
    listed = set(lstate)
    used = {r[0]: r[1] for r in con.execute(
        "SELECT ingredient_id, COUNT(DISTINCT recipe_uid) FROM recipe_lines l JOIN recipes r ON r.uid=l.recipe_uid "
        "WHERE ingredient_id IS NOT NULL AND r.hidden=0 GROUP BY ingredient_id")}
    out = []
    for r in con.execute("SELECT * FROM ingredients ORDER BY name"):
        out.append({"id": r["id"], "name": r["name"], "status": r["status"], "staple": bool(r["staple"]), "bookmark": bool(r["bookmark"]),
                    "basic": bool(r["basic"]), "on_list": r["id"] in listed, "list": lstate.get(r["id"]), "recipes": used.get(r["id"], 0),
                    "aliases": json.loads(r["aliases"] or "[]"), "section_id": r["section_id"],
                    "category": r["category"] or "Other", "icon": icon_for(r["name"], r["category"]),
                    "updated": r["updated_at"] or 0, "decayed": r["decayed"], "decayed_from": r["decayed_from"]})
    return out
