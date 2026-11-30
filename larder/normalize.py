"""LLM pass that maps a recipe's ingredient lines to pantry names, reusing names already in the pantry.

One call per recipe, only when a recipe is new or its Paprika hash changed. Any line the model gets wrong
(missing, malformed) falls back to parse.parse_line, so a dead proxy degrades to heuristics, never to a failed sync.
Model: a small non-thinking model via OpenRouter (thinking models burn max_tokens on reasoning and return empty content).
"""
import json
import logging
import re
import time

import httpx

from . import config
from .parse import ParsedLine, key, parse_line

log = logging.getLogger("larder.normalize")
_down_until = 0.0     # circuit breaker: after a failure, skip the LLM for a while instead of failing every recipe

SYSTEM = """You map recipe ingredient lines to the name of the thing you would buy at a grocery store.
Reply with ONLY a JSON array, one object per input line, in order:
{"i": <line index>, "name": <string or null>, "optional": <bool>, "header": <bool>, "basic": <bool>}

Rules:
- name: lowercase, short, singular-or-natural grocery name with no quantity, unit, size or prep.
  "2 cloves garlic, minced" -> "garlic"; "juice of 1 lime" -> "lime"; "1 (15 oz) can black beans, rinsed" -> "black beans";
  "1/2 cup fresh cilantro leaves" -> "cilantro"; "2 cups chicken stock or broth" -> "chicken stock".
- If one of the EXISTING PANTRY NAMES is the same product, use that exact name instead of inventing a new spelling.
- header: true for section labels like "For the sauce:" (name null).
- optional: true if the line says optional / for garnish / to serve.
- basic: true only for things always assumed on hand: salt, black pepper, water, ice.
- If a line names two alternatives, pick the first."""


def _llm(prompt: str, system: str | None = None) -> str:
    keyv = config.llm_key()
    if not keyv:
        raise RuntimeError("OPENROUTER_API_KEY not found")
    r = httpx.post(
        config.LLM_URL,
        headers={"Authorization": f"Bearer {keyv}"},
        json={"model": config.LLM_MODEL, "max_tokens": 6000, "temperature": 0,
              "messages": [{"role": "system", "content": system or SYSTEM}, {"role": "user", "content": prompt}]},
        timeout=90,
    )
    r.raise_for_status()
    return (r.json()["choices"][0]["message"].get("content") or "").strip()


def _extract_json(text: str):
    m = re.search(r"\[.*\]", text, re.S)
    return json.loads(m.group(0)) if m else None


def normalize_lines(lines: list[str], pantry_names: list[str], llm=_llm) -> list[ParsedLine]:
    fallback = [parse_line(l) for l in lines]
    if not lines:
        return []
    global _down_until
    if llm is _llm and time.time() < _down_until:
        return fallback
    names = sorted(set(pantry_names))[:600]
    prompt = ("EXISTING PANTRY NAMES: " + json.dumps(names) + "\n\nLINES:\n"
              + "\n".join(f"{i}: {l}" for i, l in enumerate(lines)))
    try:
        data = _extract_json(llm(prompt)) or []
    except Exception as e:  # proxy down, bad JSON: heuristics only
        log.warning("normalize: LLM unavailable (%s); heuristic parse for 15 min", str(e)[:200])
        if llm is _llm:
            _down_until = time.time() + 900
        return fallback
    by_key = {key(n): n for n in names}
    out = list(fallback)
    for d in data:
        try:
            i = int(d["i"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= i < len(lines):
            continue
        name = d.get("name")
        if isinstance(name, str):
            name = name.strip().lower()[:60] or None
            if name:
                name = by_key.get(key(name), name)    # snap to an existing spelling
        else:
            name = None
        header = bool(d.get("header"))
        out[i] = ParsedLine(lines[i], None if header else name, optional=bool(d.get("optional")),
                            header=header, basic=bool(d.get("basic")) or fallback[i].basic)
    return out
