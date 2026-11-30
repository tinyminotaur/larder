"""Finds which ingredients can stand in for which, so "I have ground turkey" can make a ground-beef recipe cookable.

One LLM pass over ingredients not yet looked at (rel_checked=0). For each new ingredient it asks both directions against the
whole pantry: what could replace it, and what it could replace. Results are stored as `ingredient_links` rows in state
'suggested' (they count toward "can I cook this" immediately, subject to the strictness setting); the user can confirm, change
the quality, or reject, and a rejected pair is never suggested again.

Qualities:  same   — the same thing under another name, or generic vs specific (onion / yellow onion, scallion / green onion)
            good   — most cooks swap 1:1 without comment
            ok     — works but you'd notice (ground turkey for ground beef, greek yogurt for sour cream)
            pinch  — emergency only
"""
import json
import logging
import time

from . import normalize, pantry
from .parse import key

log = logging.getLogger("larder.relate")

SYSTEM = """You are an experienced home cook deciding which pantry ingredients can stand in for each other.
Reply with ONLY a JSON array, one object per TARGET, in order:
{"n": <exact target name>, "replaced_by": [{"s": <name from POOL>, "q": <quality>, "note": <short tip or "">}], "replaces": [{"s": <name from POOL>, "q": <quality>, "note": <short tip or "">}]}

- "replaced_by": POOL items you could use when a recipe calls for the target and you have none of it.
- "replaces": POOL items the target could be used in place of when a recipe calls for that POOL item.
- Only use names that appear in POOL, exactly. Never invent names. Never list the target itself. At most 6 per list. Empty lists are fine and common.

Qualities (be conservative; when torn pick the lower one):
- same: ONLY the identical product under another name, true in BOTH directions. Examples: scallions / green onions, cilantro / coriander,
  powdered sugar / confectioners sugar, chicken stock / chicken broth, onion / yellow onion (yellow is the default onion), thyme / fresh thyme.
  NEVER same: different foods (black beans vs chickpeas), different oils (olive vs vegetable), different sauces (sriracha vs chili garlic sauce),
  different sugars, starches or flours, different cheeses, different pasta shapes, different cuts of meat.
- good: swap 1:1 and most cooks would not mention it. Includes a specific kind standing in for a generic one (red onion for onion, farfalle for pasta,
  whole milk for milk), shallot for yellow onion, parmesan for pecorino, lemon juice for lime juice in marinades.
- ok: works but changes the dish noticeably (ground turkey for ground beef, greek yogurt for sour cream, spinach for kale, plain pasta for a specific shape).
- pinch: emergency only.
- Different animal protein is at most ok; protein for a vegetable, or sweet for savory, is never a substitute.
- note: a tip of at most 12 words, e.g. "leaner, add a little oil". Empty if nothing to say."""


def _call(targets: list[str], pool: list[str], llm) -> list[dict]:
    prompt = ("POOL: " + json.dumps(pool) + "\n\nTARGETS:\n" + "\n".join(f"{i}: {n}" for i, n in enumerate(targets)))
    return normalize._extract_json(llm(prompt, system=SYSTEM)) or []


def _store(con, data: list[dict], chunk, pool_by_key) -> tuple[int, int]:
    chunk_by_key = {key(r["name"]): r["id"] for r in chunk}
    checked = links = 0
    for d in data:
        tid = chunk_by_key.get(key(str(d.get("n", ""))))
        if tid is None:
            continue
        for field, flip in (("replaced_by", False), ("replaces", True)):
            for s in (d.get(field) or [])[:6]:
                sid = pool_by_key.get(key(str(s.get("s", ""))))
                q = s.get("q")
                if sid is None or sid == tid or q not in pantry.QUALITIES:
                    continue
                a, b = (sid, tid) if flip else (tid, sid)      # a = what the recipe asks for, b = what stands in
                pantry.add_link(con, a, b, q, str(s.get("note") or ""), src="llm", state="suggested")
                links += 1
        con.execute("UPDATE ingredients SET rel_checked=1 WHERE id=?", (tid,))
        checked += 1
    con.commit()
    return checked, links


def _do(con, chunk, pool, pool_by_key, llm) -> tuple[int, int]:
    """One batch; if the model's JSON comes back broken (usually truncated), retry as two half-size batches."""
    try:
        data = _call([r["name"] for r in chunk], pool, llm)
    except json.JSONDecodeError:
        if len(chunk) == 1:
            return 0, 0
        h = len(chunk) // 2
        a = _do(con, chunk[:h], pool, pool_by_key, llm)
        b = _do(con, chunk[h:], pool, pool_by_key, llm)
        return a[0] + b[0], a[1] + b[1]
    return _store(con, data, chunk, pool_by_key)


def run(con, llm=normalize._llm, batch: int = 12) -> dict:
    """Look for swaps for every unchecked ingredient. Safe to call repeatedly; a dead LLM just leaves them unchecked."""
    todo = con.execute("SELECT id, name FROM ingredients WHERE rel_checked=0 AND basic=0 ORDER BY name").fetchall()
    if not todo:
        return {"checked": 0, "links": 0}
    pool_rows = con.execute("SELECT id, name FROM ingredients WHERE basic=0").fetchall()
    pool = [r["name"] for r in pool_rows][:700]
    by_key = {key(r["name"]): r["id"] for r in pool_rows}
    checked = links = 0
    for i in range(0, len(todo), batch):
        for attempt in (0, 1):
            try:
                c, l = _do(con, todo[i:i + batch], pool, by_key, llm)
                break
            except Exception as e:
                if attempt == 0 and "429" in str(e):             # rate limited: wait it out once
                    time.sleep(25)
                    continue
                log.warning("relate: LLM failed (%s); will retry later", str(e)[:200])
                c = l = None
                break
        if c is None:                                            # provider down: stop, leave the rest unchecked
            break
        time.sleep(0.8)                                          # be polite between batches
        checked += c
        links += l
    return {"checked": checked, "links": links}
