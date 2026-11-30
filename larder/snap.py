"""Snap to update: read a photo of a receipt, a fridge, or a shelf, and match what's in it to the pantry.

The photo goes to a vision model once and is not stored. Nothing changes until the user reviews the matches in the UI.
Uses OpenRouter like the rest of Larder (LARDER_VISION_MODEL, default the same small Gemini model, which reads images).
"""
import json
import logging

import httpx

from . import config, normalize
from .parse import key

log = logging.getLogger("larder.snap")

SYSTEM = """You read a photo for a home pantry app. It may be a grocery RECEIPT, a FRIDGE or cupboard, or a shopping bag.
List the distinct grocery items you can identify. Reply with ONLY JSON:
{"kind": "receipt" | "fridge" | "other", "items": [{"name": <short grocery name, lowercase>, "match": <exact name from PANTRY or null>, "confidence": "high" | "medium" | "low"}]}

- name: what the item is, without brand, size or price ("whole milk", not "ORG WHL MLK 1GAL 5.99").
- match: if the item is the same thing as one in PANTRY, give that pantry name exactly; otherwise null.
- Skip non-food (bags, tax, totals, discounts, paper towels unless clearly groceries the user tracks).
- Do not guess at things you can't see. At most 40 items."""


def _call(image_b64: str, mime: str, pantry: list[str]) -> str:
    k = config.llm_key()
    if not k:
        raise RuntimeError("No OPENROUTER_API_KEY configured")
    r = httpx.post(config.LLM_URL, headers={"Authorization": f"Bearer {k}"}, timeout=90, json={
        "model": config.env("LARDER_VISION_MODEL", config.LLM_MODEL), "max_tokens": 3000, "temperature": 0,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": [
            {"type": "text", "text": "PANTRY: " + json.dumps(sorted(pantry)[:700])},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}}]}]})
    r.raise_for_status()
    return r.json()["choices"][0]["message"].get("content") or ""


def analyze(con, image_b64: str, mime: str = "image/jpeg", llm=None) -> dict:
    rows = con.execute("SELECT id, name, status, aliases FROM ingredients WHERE basic=0").fetchall()
    by_name = {r["name"]: r for r in rows}
    by_key = {key(r["name"]): r for r in rows}
    for r in rows:
        for a in json.loads(r["aliases"] or "[]"):
            by_key.setdefault(key(a), r)
    raw = (llm or _call)(image_b64, mime, list(by_name))
    try:
        data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
    except ValueError:
        raise RuntimeError("Couldn't read that photo. Try a closer, brighter shot")
    items, seen = [], set()
    for it in (data.get("items") or [])[:40]:
        name = str(it.get("name") or "").strip().lower()[:60]
        if not name:
            continue
        hit = by_name.get(str(it.get("match") or "")) or by_key.get(key(name))
        k2 = hit["id"] if hit else "new:" + key(name)
        if k2 in seen:
            continue
        seen.add(k2)
        items.append({"name": name, "ingredient_id": hit["id"] if hit else None, "pantry_name": hit["name"] if hit else None,
                      "status": hit["status"] if hit else None, "confidence": it.get("confidence") or "medium"})
    return {"kind": data.get("kind") or "other", "items": items}
