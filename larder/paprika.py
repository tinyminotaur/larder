"""Read-only Paprika 3 cloud sync client + recipe sync into SQLite.

Paprika has no official API. These are the endpoints its apps use (community reverse-engineered, stable for years):
  POST /api/v1/account/login/        form email,password  -> {"result": {"token": ...}}
  GET  /api/v2/sync/recipes/         -> {"result": [{"uid", "hash"}, ...]}   (cheap change detection)
  GET  /api/v2/sync/recipe/<uid>/    -> {"result": {...full recipe...}}
  GET  /api/v2/sync/categories/      -> {"result": [{"uid", "name", ...}]}
We never write to Paprika: a broken write could corrupt the recipe library on every device.
"""
import json
import logging
import time

import httpx

from . import config, db
from .normalize import normalize_lines
from .pantry import ensure_ingredient

log = logging.getLogger("larder.paprika")
BASE = "https://www.paprikaapp.com/api"
UA = "Larder/0.1 (personal recipe reader)"


class PaprikaError(RuntimeError):
    pass


class Paprika:
    def __init__(self, con, email: str | None = None, password: str | None = None, http: httpx.Client | None = None):
        self.con = con
        self.email = email or config.env("PAPRIKA_EMAIL")
        self.password = password or config.env("PAPRIKA_PASSWORD")
        self.http = http or httpx.Client(timeout=30, headers={"User-Agent": UA})

    @property
    def configured(self) -> bool:
        return bool(self.email and self.password)

    def _token(self, fresh=False) -> str:
        tok = None if fresh else db.kv_get(self.con, "paprika_token")
        if tok:
            return tok
        if not self.configured:
            raise PaprikaError("Paprika credentials missing: use the Connect form, or set PAPRIKA_EMAIL / PAPRIKA_PASSWORD (see LARDER_PAPRIKA_ENV)")
        r = self.http.post(f"{BASE}/v1/account/login/", data={"email": self.email, "password": self.password})
        if r.status_code != 200:
            raise PaprikaError(f"Paprika login failed: HTTP {r.status_code}")
        tok = (r.json().get("result") or {}).get("token")
        if not tok:
            raise PaprikaError("Paprika login returned no token")
        db.kv_set(self.con, "paprika_token", tok)
        self.con.commit()
        return tok

    def get(self, path: str):
        for attempt in (0, 1):
            r = self.http.get(f"{BASE}{path}", headers={"Authorization": f"Bearer {self._token(fresh=attempt == 1)}"})
            if r.status_code == 401 and attempt == 0:
                continue
            if r.status_code != 200:
                raise PaprikaError(f"GET {path}: HTTP {r.status_code}")
            return r.json().get("result")
        raise PaprikaError(f"GET {path}: unauthorized after re-login")

    def download(self, url: str) -> bytes | None:
        try:
            r = self.http.get(url, follow_redirects=True)
            return r.content if r.status_code == 200 and r.content else None
        except httpx.HTTPError:
            return None


def connect(con, email: str, password: str, http: httpx.Client | None = None, path=None) -> None:
    """Verify a Paprika login, then store it (0600) and make it live. Raises PaprikaError without echoing either value."""
    import os
    email, password = (email or "").strip(), password or ""
    if not email or not password:
        raise PaprikaError("Email and password are both required")
    c = Paprika(con, email, password, http=http)
    db.kv_set(con, "paprika_token", "")
    c._token(fresh=True)                       # raises PaprikaError if Paprika rejects the login
    path = path or config.PAPRIKA_ENV
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"PAPRIKA_EMAIL={email}\nPAPRIKA_PASSWORD={password}\n")
    os.replace(tmp, path)
    os.environ["PAPRIKA_EMAIL"], os.environ["PAPRIKA_PASSWORD"] = email, password
    db.kv_set(con, "paprika_error", "")
    con.commit()


def _split_lines(text: str) -> list[str]:
    return [l.strip() for l in (text or "").splitlines() if l.strip()]


def store_recipe(con, rec: dict, categories: dict[str, str], photo_bytes: bytes | None, llm=None) -> None:
    """Upsert one recipe and its parsed ingredient lines. Hand-fixed mappings (manual=1) survive re-sync."""
    uid = rec["uid"]
    photo = None
    if photo_bytes:
        config.PHOTOS.mkdir(parents=True, exist_ok=True)
        photo = f"{uid}.jpg"
        (config.PHOTOS / photo).write_bytes(photo_bytes)
    else:
        old = con.execute("SELECT photo FROM recipes WHERE uid=?", (uid,)).fetchone()
        photo = old["photo"] if old else None
    cats = [categories.get(c, "") for c in rec.get("categories") or []]
    con.execute(
        """INSERT INTO recipes(uid,hash,name,description,directions,notes,servings,prep_time,cook_time,total_time,
                               source,source_url,rating,on_favorites,categories,photo,synced_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(uid) DO UPDATE SET hash=excluded.hash,name=excluded.name,description=excluded.description,
             directions=excluded.directions,notes=excluded.notes,servings=excluded.servings,prep_time=excluded.prep_time,
             cook_time=excluded.cook_time,total_time=excluded.total_time,source=excluded.source,
             source_url=excluded.source_url,rating=excluded.rating,on_favorites=excluded.on_favorites,
             categories=excluded.categories,photo=excluded.photo,synced_at=excluded.synced_at""",
        (uid, rec.get("hash"), rec.get("name") or "Untitled", rec.get("description") or "", rec.get("directions") or "",
         rec.get("notes") or "", rec.get("servings") or "", rec.get("prep_time") or "", rec.get("cook_time") or "",
         rec.get("total_time") or "", rec.get("source") or "", rec.get("source_url") or "", int(rec.get("rating") or 0),
         int(bool(rec.get("on_favorites"))), json.dumps([c for c in cats if c]), photo, time.time()),
    )
    from .kind import rule_kind
    cur = con.execute("SELECT kind_src FROM recipes WHERE uid=?", (uid,)).fetchone()
    if not cur or cur["kind_src"] != "manual":                 # a hand-set kind survives re-sync; anything else is re-guessed, then the LLM refines it
        con.execute("UPDATE recipes SET kind=?, kind_src='rule' WHERE uid=?",
                    (rule_kind(rec.get("name") or "", rec.get("ingredients") or "", rec.get("directions") or ""), uid))
    lines = _split_lines(rec.get("ingredients"))
    manual = {r["line"]: dict(r) for r in con.execute(
        "SELECT line, ingredient_id, optional FROM recipe_lines WHERE recipe_uid=? AND manual=1", (uid,))}
    pantry = [r["name"] for r in con.execute("SELECT name FROM ingredients")]
    parsed = normalize_lines(lines, pantry, **({"llm": llm} if llm else {}))
    con.execute("DELETE FROM recipe_lines WHERE recipe_uid=?", (uid,))
    for pos, p in enumerate(parsed):
        if p.line in manual:
            m = manual[p.line]
            con.execute("INSERT INTO recipe_lines(recipe_uid,pos,line,ingredient_id,optional,header,manual) "
                        "VALUES(?,?,?,?,?,0,1)", (uid, pos, p.line, m["ingredient_id"], m["optional"]))
            continue
        ing_id = ensure_ingredient(con, p.name, basic=p.basic) if p.name and not p.header else None
        con.execute("INSERT INTO recipe_lines(recipe_uid,pos,line,ingredient_id,optional,header) VALUES(?,?,?,?,?,?)",
                    (uid, pos, p.line, ing_id, int(p.optional), int(p.header)))


def sync(con, client: Paprika | None = None, llm=None) -> dict:
    """Pull changed recipes. Returns counts. Trashed recipes are dropped; unchanged hashes are skipped."""
    client = client or Paprika(con)
    index = client.get("/v2/sync/recipes/") or []
    cats = {c["uid"]: c.get("name", "") for c in (client.get("/v2/sync/categories/") or []) if not c.get("deleted")}
    known = {r["uid"]: r["hash"] for r in con.execute("SELECT uid, hash FROM recipes")}
    seen, added, updated, removed = set(), 0, 0, 0
    for item in index:
        uid, h = item["uid"], item.get("hash")
        if known.get(uid) == h:
            seen.add(uid)
            continue
        rec = client.get(f"/v2/sync/recipe/{uid}/")
        if not rec or rec.get("in_trash"):
            continue
        seen.add(uid)
        photo_url = rec.get("photo_url") or rec.get("image_url")
        photo_bytes = client.download(photo_url) if photo_url else None
        store_recipe(con, rec, cats, photo_bytes, llm=llm)
        added += uid not in known
        updated += uid in known
        con.commit()
    for uid in set(known) - seen:
        con.execute("DELETE FROM recipes WHERE uid=?", (uid,))
        removed += 1
    db.kv_set(con, "paprika_synced_at", str(time.time()))
    db.log_event(con, "paprika_sync", json.dumps({"added": added, "updated": updated, "removed": removed}))
    con.commit()
    return {"total": len(seen), "added": added, "updated": updated, "removed": removed}
