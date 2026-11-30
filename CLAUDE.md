# larder

A regenerative pantry: recipe cards that show only what you're missing, a pantry that stays honest, and a shopping list that
syncs with Todoist. Recipes come from **Paprika** (its unofficial cloud sync). FastAPI + SQLite + a plain-JS UI on `:8899`.

- Loop: adding to the list (cart button, "add missing", Restock) makes a **draft** in Larder; only the confirmed "Send to Todoist"
  creates tasks. A task completed in Todoist restocks its ingredient (`have`); a deleted one just drops off. Larder never completes or
  deletes Todoist tasks. There is no automatic sending and no auto-restock: staples only *show* in Restock.
- Card state (`pantry.card_state`): ready (0 missing) · shopping (all missing already on a list) · almost (1–2) · far (3+). `unknown`/`check`
  count as missing; `basic` (salt, water…) never does. Swaps (`ingredient_links`) count up to the "Allow substitutes" setting.
- Ingredient lines → pantry names: LLM (`normalize.py`, OpenRouter) with `parse.py` heuristics as fallback; hand fixes (`manual=1`) survive re-sync.
  Store sections (`categorize.py`), swaps (`relate.py`), bake/cook (`kind.py`) follow the same pattern: instant rule guess, LLM refinement,
  and anything the user set by hand is never overwritten. Every LLM step degrades to its rules if the provider is down.
- Config: everything comes from the environment (see the docstring in `larder/config.py`). Server-specific values live in
  `~/.config/larder/larder.env`, **never in the repo: this repo is public.**
- Data: `data/larder.sqlite3` + `data/photos/` (gitignored). Usage + feedback in the `events` table (`scripts/usage.py`).
- Test: `uv run pytest` (no network). Run: `systemctl --user restart larder` (the UI is served from disk, but the API needs the restart; they
  must match). UI is `ui/`: index.html + app.css + core/pantry/recipes/shop/main.js (plain scripts, shared scope, no build).
- Pantry flags: staple (cupboard icon), bookmark (ribbon), basic. Independent. "check pantry for items" task: `checktask.py`, Inbox, on demand.
- Icons: `larder/icons.py` is the source of truth; `scripts/build_icons.py` extracts them (Fluent Emoji Flat, MIT).
- **UI rules from the owner** (non-negotiable): rows never move or vanish on tap (store section then A–Z; touched rows stay put until the view
  changes); no bulk state changes; every status change has Undo; anything irreversible outside Larder (sending to Todoist, merging) asks
  first and lists exactly what will happen; controls sit next to the thing they act on.
- Test UI changes against a **copy** of the data (`LARDER_DATA=<copy> LARDER_PORT=8919 …`), never by clicking around the live app.
- Machine-specific notes (deployment, tracking): `CLAUDE.local.md` (gitignored).
