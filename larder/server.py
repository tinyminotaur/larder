"""HTTP API + static UI. `python -m larder.server` (run via systemd: `systemctl --user restart larder`)."""
import json
import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

from . import categorize, checktask, config, db, kind, pantry, paprika, relate, shoplist, snap, todoist

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("larder")
UI = config.ROOT / "ui"
app = FastAPI(title="Larder")
_sync_lock = threading.Lock()


@contextmanager
def conn():
    c = db.connect()
    try:
        yield c
    finally:
        c.close()


def _record(c, name: str, fn):
    """Run one sync; keep its last error in kv so the UI can say what is broken instead of showing stale cards."""
    try:
        res = fn()
        db.kv_set(c, f"{name}_error", "")
        c.commit()
        return res
    except Exception as e:
        log.exception("%s sync failed", name)
        c.rollback()
        db.kv_set(c, f"{name}_error", f"{type(e).__name__}: {str(e)[:300]}")
        db.kv_set(c, f"{name}_error_at", str(time.time()))
        c.commit()
        return None


def ready_uids(c) -> set[str]:
    return {x["uid"] for x in pantry.recipe_cards(c) if x["state"] == "ready"}


def note_unlocks(c, before: set[str], bought: list[str], source: str) -> None:
    """A shopping trip that turned recipes Ready earns a one-time celebration in the UI."""
    unlocked = sorted(ready_uids(c) - before)
    if unlocked:
        db.kv_set(c, "unlocked", json.dumps({"at": time.time(), "recipes": unlocked, "items": bought, "source": source}))
        db.kv_set(c, "unlocked_seen", "0")
        db.log_event(c, "unlocked", json.dumps({"n": len(unlocked), "source": source}))
        c.commit()


def sync_todoist(c):
    if not config.env("TODOIST_API_TOKEN"):
        db.kv_set(c, "todoist_error", "TODOIST_API_TOKEN not set")
        return None
    with _sync_lock:
        before = ready_uids(c)
        t0 = time.time()
        res = _record(c, "todoist", lambda: todoist.reconcile(c))
        if res and res.get("bought"):
            bought = [r[0] for r in c.execute("SELECT i.name FROM list_items l JOIN ingredients i ON i.id=l.ingredient_id WHERE l.state='done' AND l.closed_at>=?", (t0,))]
            note_unlocks(c, before, bought, "todoist")
        return res


def sync_paprika(c):
    client = paprika.Paprika(c)
    if not client.configured:
        db.kv_set(c, "paprika_error", "not_configured")
        c.commit()
        return None
    with _sync_lock:
        res = _record(c, "paprika", lambda: paprika.sync(c, client))
    if res:
        _record(c, "categorize", lambda: categorize.run(c))   # file new ingredients into store sections
        _record(c, "kind", lambda: kind.run(c))               # bake vs cook for new recipes
        _record(c, "relate", lambda: relate.run(c))           # find what can stand in for what
        sync_todoist(c)   # new ingredients may match tasks already on the list
    return res


def _loop():
    last_p = last_r = 0.0
    while True:
        try:
            with conn() as c:
                _record(c, "decay", lambda: pantry.decay(c))        # local only, so it runs in demo mode too
                if config.DEMO:                                       # demo/test mode: nothing leaves this machine
                    time.sleep(config.TODOIST_POLL_S); continue
                if time.time() - last_p > config.PAPRIKA_POLL_S:
                    last_p = time.time()
                    sync_paprika(c)
                sync_todoist(c)
                if time.time() - last_r > 600 and c.execute("SELECT 1 FROM ingredients WHERE rel_checked=0 AND basic=0 LIMIT 1").fetchone():
                    last_r = time.time()
                    _record(c, "relate", lambda: (categorize.run(c), relate.run(c)))
        except Exception:
            log.exception("sync loop")
        time.sleep(config.TODOIST_POLL_S)


# ── pages & files ────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse((UI / "index.html").read_text(), headers={"Cache-Control": "no-cache"})


@app.get("/assets/{name}")
def asset(name: str):
    p = (UI / name).resolve()
    if p.parent != UI.resolve() or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/icons/{name}")
def icon(name: str):
    p = (UI / "icons" / name).resolve()
    if p.parent != (UI / "icons").resolve() or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/svg+xml" if name.endswith(".svg") else None, headers={"Cache-Control": "max-age=604800"})


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(UI / "manifest.webmanifest", media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker():
    return FileResponse(UI / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/app-icon-{size}.png")
def app_icon(size: str):
    p = UI / f"app-icon-{size}.png"
    if size not in ("180", "192", "512", "maskable-512") or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "max-age=604800"})


@app.get("/photos/{name}")
def photo(name: str):
    p = (config.PHOTOS / name).resolve()
    if p.parent != config.PHOTOS.resolve() or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "max-age=86400"})


@app.get("/health")
def health():
    with conn() as c:
        n = c.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]
    return {"ok": True, "recipes": n}


# ── state ────────────────────────────────────────────────────────────────────
def _status(c):
    k = lambda n: db.kv_get(c, n) or ""
    return {
        "paprika_configured": config.DEMO or paprika.Paprika(c).configured,
        "paprika_synced_at": float(k("paprika_synced_at") or 0), "paprika_error": k("paprika_error"),
        "todoist_synced_at": float(k("todoist_synced_at") or 0), "todoist_error": k("todoist_error"),
    }


@app.get("/api/state")
def state():
    with conn() as c:
        return {"cards": pantry.recipe_cards(c), "pantry": pantry.pantry_list(c), "status": _status(c),
                "categories": categorize.CATEGORIES, "restock": pantry.restock(c),
                "links": [{"a": r["ingredient_id"], "b": r["sub_id"], "q": r["quality"], "note": r["note"], "state": r["state"]}
                          for r in c.execute("SELECT * FROM ingredient_links WHERE state!='rejected'")],
                "settings": {"swaps_min": pantry.swaps_min(c), "decay": pantry.decay_enabled(c), "shelf_days": pantry.SHELF_DAYS},
                "merges": pantry.recent_merges(c), "cooking": pantry.cooking_stats(c),
                "plan": [r[0] for r in c.execute("SELECT recipe_uid FROM plan ORDER BY added_at")],
                "unlocked": None if db.kv_get(c, "unlocked_seen") == "1" else json.loads(db.kv_get(c, "unlocked") or "null"),
                "shop": shoplist.listing(c), "check_task": checktask.today_status(c)}


@app.get("/api/recipe/{uid}")
def recipe(uid: str):
    with conn() as c:
        d = pantry.recipe_detail(c, uid)
        if not d:
            raise HTTPException(404)
        db.log_event(c, "open_recipe", uid)
        c.commit()
        return d


# ── pantry edits ─────────────────────────────────────────────────────────────
class IngredientPatch(BaseModel):
    status: str | None = None
    staple: bool | None = None
    basic: bool | None = None
    name: str | None = None
    category: str | None = None
    bookmark: bool | None = None       # free-form "remember this" flag, independent of staple


@app.post("/api/ingredient/{ing_id}")
def patch_ingredient(ing_id: int, body: IngredientPatch):
    with conn() as c:
        if not c.execute("SELECT 1 FROM ingredients WHERE id=?", (ing_id,)).fetchone():
            raise HTTPException(404)
        if body.staple is not None:
            c.execute("UPDATE ingredients SET staple=? WHERE id=?", (int(body.staple), ing_id))
        if body.category:
            if body.category not in categorize.CATEGORIES:
                raise HTTPException(400, "unknown category")
            c.execute("UPDATE ingredients SET category=?, cat_src='manual' WHERE id=?", (body.category, ing_id))
        if body.bookmark is not None:
            pantry.set_flags(c, ing_id, bookmark=body.bookmark)
        if body.basic is not None:
            c.execute("UPDATE ingredients SET basic=? WHERE id=?", (int(body.basic), ing_id))
        if body.name:
            other = pantry.find_ingredient(c, body.name.strip().lower())
            if other and other["id"] != ing_id:   # renaming onto an existing ingredient = merge
                mid = pantry.merge(c, ing_id, other["id"])
                c.commit()
                return {"merged_into": other["id"], "merge_id": mid}
            c.execute("UPDATE ingredients SET name=? WHERE id=?", (body.name.strip().lower(), ing_id))
        c.commit()
        if body.status:
            if body.status not in pantry.STATUSES:
                raise HTTPException(400, "bad status")
            todoist.set_status(c, ing_id, body.status)
        return {"ok": True}


@app.post("/api/categorize")
def recategorize():
    with conn() as c:
        return {"answered": categorize.run(c)}


class LinkBody(BaseModel):
    ingredient_id: int                 # what the recipe asks for
    sub_id: int                        # what can stand in
    quality: str                       # same | good | ok | pinch | never (reject) | confirm (keep as suggested quality)
    note: str = ""


@app.post("/api/link")
def link(body: LinkBody):
    with conn() as c:
        for i in (body.ingredient_id, body.sub_id):
            if not c.execute("SELECT 1 FROM ingredients WHERE id=?", (i,)).fetchone():
                raise HTTPException(404, "unknown ingredient")
        if body.quality == "confirm":
            pantry.confirm_pair(c, body.ingredient_id, body.sub_id)
        elif body.quality in pantry.QUALITIES or body.quality == "never":
            pantry.set_link(c, body.ingredient_id, body.sub_id, body.quality, body.note)
        else:
            raise HTTPException(400, "bad quality")
        db.log_event(c, "link", json.dumps({"a": body.ingredient_id, "b": body.sub_id, "q": body.quality}))
        c.commit()
        return {"ok": True}


class MergeBody(BaseModel):
    from_id: int
    into_id: int


@app.post("/api/merge")
def merge(body: MergeBody):
    with conn() as c:
        mid = pantry.merge(c, body.from_id, body.into_id)
        db.log_event(c, "merge", json.dumps({"from": body.from_id, "into": body.into_id}))
        c.commit()
        return {"ok": True, "merge_id": mid}


@app.post("/api/merges/{merge_id}/undo")
def merge_undo(merge_id: int):
    with conn() as c:
        try:
            name = pantry.unmerge(c, merge_id)
        except pantry.UndoError as e:
            raise HTTPException(409, str(e))
        db.log_event(c, "unmerge", str(merge_id))
        c.commit()
        return {"ok": True, "restored": name}


class Settings(BaseModel):
    swaps_min: str | None = None
    decay: bool | None = None


@app.post("/api/settings")
def settings(body: Settings):
    with conn() as c:
        if body.swaps_min is not None:
            if body.swaps_min not in pantry.RANK:
                raise HTTPException(400, "bad value")
            db.kv_set(c, "swaps_min", body.swaps_min)
            db.log_event(c, "swaps_min", body.swaps_min)
        if body.decay is not None:
            db.kv_set(c, "decay_enabled", "1" if body.decay else "0")
            db.log_event(c, "decay_enabled", str(body.decay))
        c.commit()
    return {"ok": True}


@app.post("/api/check-task")
def check_task():
    """Create (or top up) today's "check pantry for items" Todoist task with every Check item as a subtask. Explicit action only."""
    with conn() as c:
        try:
            return checktask.create(c)
        except Exception as e:
            raise HTTPException(502, f"Couldn't create the Todoist task: {str(e)[:150]}")


class ShopAdd(BaseModel):
    ingredient_id: int | None = None
    name: str | None = None
    note: str = ""


@app.post("/api/shop/add")
def shop_add(body: ShopAdd):
    with conn() as c:
        if body.ingredient_id is None and not (body.name or "").strip():
            raise HTTPException(400, "nothing to add")
        return shoplist.add(c, [body.ingredient_id] if body.ingredient_id is not None else None,
                            [body.name] if body.name else None, source="manual", note=body.note)


class ShopIds(BaseModel):
    ids: list[int] | None = None


@app.post("/api/shop/send")
def shop_send(body: ShopIds):
    """The deliberate step: draft items become Todoist tasks."""
    with conn() as c:
        try:
            return {"sent": shoplist.send(c, body.ids)}
        except Exception as e:
            raise HTTPException(502, f"Couldn't send to Todoist: {str(e)[:150]}")


class ShopId(BaseModel):
    id: int


@app.post("/api/shop/remove")
def shop_remove(body: ShopId):
    with conn() as c:
        r = shoplist.remove(c, body.id)
        if not r:
            raise HTTPException(404)
        return {"ok": True, "ingredient_id": r["ingredient_id"], "name": r["name"]}


@app.post("/api/shop/got")
def shop_got(body: ShopId):
    with conn() as c:
        before = ready_uids(c)
        r = shoplist.got(c, body.id)
        if r:
            note_unlocks(c, before, [r["name"]], "got_it")
        if not r:
            raise HTTPException(404)
        return {"ok": True}


@app.post("/api/links/refresh")
def links_refresh():
    with conn() as c:
        categorize.run(c)
        return relate.run(c)


class RestockBody(BaseModel):
    ids: list[int] = []


@app.post("/api/restock/add")
def restock_add(body: RestockBody):
    """Put staples that are out/low on the shopping list (a draft; sending to Todoist is a separate step)."""
    with conn() as c:
        want = {r["id"] for r in pantry.restock(c)}
        ids = [i for i in (body.ids or want) if i in want]
        return shoplist.add(c, ids, source="restock")


class NewIngredient(BaseModel):
    name: str
    status: str = "have"
    staple: bool = False


@app.post("/api/ingredient")
def new_ingredient(body: NewIngredient):
    with conn() as c:
        iid = pantry.ensure_ingredient(c, body.name.strip().lower())
        c.execute("UPDATE ingredients SET staple=? WHERE id=?", (int(body.staple), iid))
        c.commit()
        todoist.set_status(c, iid, body.status if body.status in pantry.STATUSES else "have")
        return {"id": iid}


# ── recipe actions ───────────────────────────────────────────────────────────
class IdList(BaseModel):
    ids: list[int] = []


@app.post("/api/recipe/{uid}/add-missing")
def add_missing(uid: str, body: IdList):
    with conn() as c:
        d = pantry.recipe_detail(c, uid)
        if not d:
            raise HTTPException(404)
        ids = body.ids or [m["id"] for m in d["missing"]]
        return shoplist.add(c, ids, recipe_uid=uid, source="recipe")


class Cooked(BaseModel):
    out: list[int] = []
    low: list[int] = []


@app.post("/api/recipe/{uid}/cooked")
def cooked(uid: str, body: Cooked):
    added = []
    with conn() as c:
        for iid in body.out:
            todoist.set_status(c, iid, "out")
        for iid in body.low:
            todoist.set_status(c, iid, "low")
        db.log_event(c, "cooked", json.dumps({"uid": uid, "out": body.out, "low": body.low}))
        c.commit()
    return {"added": added}


class LineFix(BaseModel):
    ingredient: str | None = None    # empty/None = "not an ingredient"
    optional: bool = False


@app.post("/api/recipe/{uid}/line/{pos}")
def fix_line(uid: str, pos: int, body: LineFix):
    with conn() as c:
        iid = pantry.ensure_ingredient(c, body.ingredient.strip().lower()) if body.ingredient and body.ingredient.strip() else None
        n = c.execute("UPDATE recipe_lines SET ingredient_id=?, optional=?, manual=1 WHERE recipe_uid=? AND pos=?",
                      (iid, int(body.optional), uid, pos)).rowcount
        if not n:
            raise HTTPException(404)
        db.log_event(c, "fix_line", json.dumps({"uid": uid, "pos": pos, "ingredient": body.ingredient}))
        c.commit()
        # an orphaned ingredient (nothing uses it, never set) is just noise in the pantry list
        c.execute("""DELETE FROM ingredients WHERE status='unknown' AND staple=0 AND bookmark=0 AND id NOT IN
                     (SELECT ingredient_id FROM recipe_lines WHERE ingredient_id IS NOT NULL)
                     AND id NOT IN (SELECT ingredient_id FROM list_items WHERE ingredient_id IS NOT NULL)""")
        c.commit()
        return pantry.recipe_detail(c, uid)


class KindBody(BaseModel):
    kind: str


@app.post("/api/recipe/{uid}/kind")
def set_kind(uid: str, body: KindBody):
    """The user's correction; survives re-syncs."""
    if body.kind not in ("bake", "cook"):
        raise HTTPException(400, "bad kind")
    with conn() as c:
        if not c.execute("UPDATE recipes SET kind=?, kind_src='manual' WHERE uid=?", (body.kind, uid)).rowcount:
            raise HTTPException(404)
        db.log_event(c, "kind", json.dumps({"uid": uid, "kind": body.kind}))
        c.commit()
        return {"ok": True}


class PlanBody(BaseModel):
    on: bool


@app.post("/api/plan/clear")
def plan_clear():
    with conn() as c:
        uids = [r[0] for r in c.execute("SELECT recipe_uid FROM plan")]
        c.execute("DELETE FROM plan")
        c.commit()
        return {"ok": True, "cleared": uids}


@app.post("/api/plan/shop")
def plan_shop():
    """Everything the week's recipes are missing, as drafts. Each draft notes which recipes need it."""
    with conn() as c:
        uids = [r[0] for r in c.execute("SELECT recipe_uid FROM plan")]
        need: dict[int, list[str]] = {}
        for card in pantry.recipe_cards(c):
            if card["uid"] in uids:
                for m in card["missing"]:
                    if not m["on_list"]:
                        need.setdefault(m["id"], []).append(card["name"])
        added = []
        for iid, names in need.items():
            added += shoplist.add(c, [iid], source="plan", note="This week: " + ", ".join(names[:3]) + ("…" if len(names) > 3 else ""))["added"]
        return {"added": added}


@app.post("/api/plan/{uid}")
def plan_set(uid: str, body: PlanBody):
    with conn() as c:
        if body.on:
            c.execute("INSERT OR IGNORE INTO plan(recipe_uid, added_at) VALUES(?,?)", (uid, time.time()))
        else:
            c.execute("DELETE FROM plan WHERE recipe_uid=?", (uid,))
        db.log_event(c, "plan", json.dumps({"uid": uid, "on": body.on}))
        c.commit()
        return {"ok": True}


class SnapBody(BaseModel):
    image: str                         # base64, already downscaled by the browser
    mime: str = "image/jpeg"


@app.post("/api/snap")
def snap_photo(body: SnapBody):
    """Read a receipt or fridge photo. Returns proposed matches only; the UI applies what the user keeps."""
    if config.DEMO:
        raise HTTPException(400, "Snap is off in demo mode (it needs the AI model)")
    if len(body.image) > 6_000_000:
        raise HTTPException(413, "Photo too large")
    with conn() as c:
        try:
            res = snap.analyze(c, body.image, body.mime)
        except Exception as e:
            raise HTTPException(502, str(e)[:200])
        db.log_event(c, "snap", json.dumps({"kind": res["kind"], "n": len(res["items"])}))
        c.commit()
        return res


@app.post("/api/unlocked/seen")
def unlocked_seen():
    """The celebration is shown once per trip, on whichever device opens Larder first."""
    with conn() as c:
        db.kv_set(c, "unlocked_seen", "1")
        c.commit()
    return {"ok": True}


@app.post("/api/recipe/{uid}/made")
def made_it(uid: str):
    with conn() as c:
        if not c.execute("SELECT 1 FROM recipes WHERE uid=?", (uid,)).fetchone():
            raise HTTPException(404)
        cid = c.execute("INSERT INTO cooks(recipe_uid, cooked_at) VALUES(?,?)", (uid, time.time())).lastrowid
        db.log_event(c, "made_it", uid)
        c.commit()
        return {"ok": True, "cook_id": cid, "cooking": pantry.cooking_stats(c)}


@app.post("/api/cooks/{cook_id}/undo")
def made_it_undo(cook_id: int):
    with conn() as c:
        c.execute("DELETE FROM cooks WHERE id=?", (cook_id,))
        c.commit()
        return {"ok": True}


class KidBody(BaseModel):
    kid: bool


@app.post("/api/recipe/{uid}/kid")
def set_kid(uid: str, body: KidBody):
    with conn() as c:
        if not c.execute("UPDATE recipes SET kid=? WHERE uid=?", (int(body.kid), uid)).rowcount:
            raise HTTPException(404)
        db.log_event(c, "kid", json.dumps({"uid": uid, "kid": body.kid}))
        c.commit()
        return {"ok": True}


@app.post("/api/recipe/{uid}/hide")
def hide(uid: str, hidden: bool = True):
    with conn() as c:
        c.execute("UPDATE recipes SET hidden=? WHERE uid=?", (int(hidden), uid))
        c.commit()
        return {"ok": True}


@app.post("/api/sync/{what}")
def sync_now(what: str):
    with conn() as c:
        if config.DEMO:
            return {"result": None, "status": _status(c)}
        if what == "todoist":
            res = sync_todoist(c)
        elif what == "paprika":
            res = sync_paprika(c)
        else:
            raise HTTPException(404)
        c.commit()
        return {"result": res, "status": _status(c)}


class PaprikaLogin(BaseModel):
    email: str
    password: str


@app.post("/api/paprika/connect")
def paprika_connect(body: PaprikaLogin):
    """Phone-friendly way to give Larder the Paprika login. The password goes to a 0600 file, never back to the browser."""
    with conn() as c:
        try:
            paprika.connect(c, body.email, body.password)
        except paprika.PaprikaError as e:
            raise HTTPException(400, str(e))
        except Exception as e:
            raise HTTPException(502, f"Couldn't reach Paprika: {type(e).__name__}")
    threading.Thread(target=lambda: sync_paprika(db.connect()), daemon=True, name="first-sync").start()
    return {"ok": True}


class Event(BaseModel):
    kind: str
    data: str = ""


@app.post("/api/event")
def event(body: Event):
    """UI usage + the feedback button. Review with scripts/usage.py."""
    with conn() as c:
        db.log_event(c, "ui:" + body.kind[:40], body.data[:2000])
        c.commit()
    return Response(status_code=204)


def main():
    import uvicorn
    threading.Thread(target=_loop, daemon=True, name="sync").start()
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
