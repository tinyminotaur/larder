"""SQLite schema. One file, WAL, row factory = dict-ish Row."""
import sqlite3
import time
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS ingredients (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- canonical, lowercase singular ("garlic", "yellow onion")
  aliases     TEXT NOT NULL DEFAULT '[]',            -- JSON list of other spellings seen in Todoist / recipes
  status      TEXT NOT NULL DEFAULT 'unknown',       -- unknown | have | low | out
  staple      INTEGER NOT NULL DEFAULT 0,            -- ✓ always want it in stock; shows in Restock when low/out (never adds to any list by itself)
  bookmark    INTEGER NOT NULL DEFAULT 0,
  decayed     REAL,                                  -- when freshness decay moved it to Check (cleared by any status the user sets)
  decayed_from TEXT,                                 -- what it was before (have / low)            -- free-form "remember this for now" flag; independent of staple; does nothing else
  keep        INTEGER NOT NULL DEFAULT 0,            -- LEGACY (old middle tier), folded into staple by migration; unused
  basic       INTEGER NOT NULL DEFAULT 0,            -- salt, water, pepper: assumed present, never counted missing
  section_id  TEXT,                                  -- Todoist section it was last seen in (learned)
  category    TEXT,                                  -- store section (categorize.CATEGORIES)
  cat_src     TEXT,                                  -- rule | llm | manual
  rel_checked INTEGER NOT NULL DEFAULT 0,            -- 1 once relate.py has looked for swaps for it
  updated_at  REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS recipes (
  uid          TEXT PRIMARY KEY,                     -- Paprika uid
  hash         TEXT,
  name         TEXT NOT NULL,
  description  TEXT DEFAULT '',
  directions   TEXT DEFAULT '',
  notes        TEXT DEFAULT '',
  servings     TEXT DEFAULT '',
  prep_time    TEXT DEFAULT '',
  cook_time    TEXT DEFAULT '',
  total_time   TEXT DEFAULT '',
  source       TEXT DEFAULT '',
  source_url   TEXT DEFAULT '',
  rating       INTEGER DEFAULT 0,
  on_favorites INTEGER DEFAULT 0,
  categories   TEXT DEFAULT '[]',                    -- JSON list of category names
  photo        TEXT,                                 -- local filename under data/photos
  hidden       INTEGER NOT NULL DEFAULT 0,
  kind         TEXT,                                 -- bake | cook (see kind.py)
  kind_src     TEXT,                                 -- rule | llm | manual
  kid          INTEGER NOT NULL DEFAULT 0,           -- "kid approved" tag (Larder-only, not in Paprika)
  synced_at    REAL
);

CREATE TABLE IF NOT EXISTS recipe_lines (
  recipe_uid    TEXT NOT NULL REFERENCES recipes(uid) ON DELETE CASCADE,
  pos           INTEGER NOT NULL,
  line          TEXT NOT NULL,
  ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,
  optional      INTEGER NOT NULL DEFAULT 0,
  header        INTEGER NOT NULL DEFAULT 0,          -- "For the sauce:" style section labels
  manual        INTEGER NOT NULL DEFAULT 0,          -- mapping fixed by hand; re-sync keeps it
  PRIMARY KEY (recipe_uid, pos)
);

-- Todoist tasks Larder knows about: ones it created, and open ones that matched an ingredient.
CREATE TABLE IF NOT EXISTS list_items (
  task_id       TEXT PRIMARY KEY,
  ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE CASCADE,
  content       TEXT NOT NULL,
  recipe_uid    TEXT,
  state         TEXT NOT NULL DEFAULT 'open',        -- open | done | gone
  created_by_us INTEGER NOT NULL DEFAULT 0,
  seen_at       REAL,
  closed_at     REAL
);

-- Larder's own list, in front of Todoist. draft = not sent yet; sent = became a Todoist task; removed = dropped by the user.
CREATE TABLE IF NOT EXISTS shop_items (
  id            INTEGER PRIMARY KEY,
  ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,   -- NULL = plain text item ("paper towels")
  name          TEXT NOT NULL,
  note          TEXT NOT NULL DEFAULT '',
  recipe_uid    TEXT,
  source        TEXT NOT NULL DEFAULT 'manual',                          -- manual | recipe | restock
  state         TEXT NOT NULL DEFAULT 'draft',
  task_id       TEXT,
  added_at      REAL
);

CREATE TABLE IF NOT EXISTS events (                  -- usage log (what gets used, what breaks)
  id    INTEGER PRIMARY KEY,
  ts    REAL NOT NULL,
  kind  TEXT NOT NULL,
  data  TEXT
);

-- "a recipe that asks for ingredient_id can use sub_id instead". Directional; 'same' is stored both ways.
CREATE TABLE IF NOT EXISTS ingredient_links (
  ingredient_id INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
  sub_id        INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
  quality       TEXT NOT NULL,                       -- same | good | ok | pinch
  note          TEXT NOT NULL DEFAULT '',            -- "leaner: add a little oil"
  src           TEXT NOT NULL DEFAULT 'llm',         -- llm | manual
  state         TEXT NOT NULL DEFAULT 'suggested',   -- suggested | confirmed | rejected (rejected is remembered, never re-suggested)
  created_at    REAL,
  PRIMARY KEY (ingredient_id, sub_id)
);

-- every merge, with enough to reverse it (recipe lines, list items, links, and the survivor's fields before)
CREATE TABLE IF NOT EXISTS merges (
  id         INTEGER PRIMARY KEY,
  from_id    INTEGER, into_id INTEGER, from_name TEXT, into_name TEXT,
  data       TEXT NOT NULL,
  created_at REAL,
  undone     INTEGER NOT NULL DEFAULT 0
);

-- "Made it": one row per time a recipe was cooked
CREATE TABLE IF NOT EXISTS cooks (
  id         INTEGER PRIMARY KEY,
  recipe_uid TEXT NOT NULL,
  cooked_at  REAL NOT NULL
);

-- "This week": recipes planned for the week
CREATE TABLE IF NOT EXISTS plan (
  recipe_uid TEXT PRIMARY KEY,
  added_at   REAL
);

CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(ingredients)")}
    for col, ddl in (("category", "TEXT"), ("cat_src", "TEXT"), ("rel_checked", "INTEGER NOT NULL DEFAULT 0"), ("staple", "INTEGER NOT NULL DEFAULT 0"), ("keep", "INTEGER NOT NULL DEFAULT 0"), ("bookmark", "INTEGER NOT NULL DEFAULT 0"), ("decayed", "REAL"), ("decayed_from", "TEXT")):   # added after the first release
        if col not in cols:
            con.execute(f"ALTER TABLE ingredients ADD COLUMN {col} {ddl}")
    rcols = {r[1] for r in con.execute("PRAGMA table_info(recipes)")}
    for col, ddl in (("kind", "TEXT"), ("kind_src", "TEXT"), ("kid", "INTEGER NOT NULL DEFAULT 0")):   # added after the first release
        if col not in rcols:
            con.execute(f"ALTER TABLE recipes ADD COLUMN {col} {ddl}")
    if kv_get(con, "tiers_to_flags_v1") is None:               # ★ auto-restock and ✓ keep were removed: both become plain staples
        con.execute("UPDATE ingredients SET staple=1 WHERE staple=1 OR keep=1")
        con.execute("UPDATE ingredients SET keep=0")
        kv_set(con, "tiers_to_flags_v1", "done")
        con.commit()
    return con


def kv_get(con, k, default=None):
    r = con.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


def kv_set(con, k, v):
    con.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))


def log_event(con, kind: str, data: str = "") -> None:
    con.execute("INSERT INTO events(ts,kind,data) VALUES(?,?,?)", (time.time(), kind, data))
