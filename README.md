# Larder 🥕

**A regenerative pantry.** Recipe cards that show only what you're missing, a pantry that stays honest without nagging,
and a shopping list that flows into Todoist when *you* say so.

![Larder: pantry and recipes side by side](docs/screenshots/split-dark.png)

Most recipe apps show you every ingredient. Larder flips it: each card shows the handful you **don't** have, glows when you
can cook it tonight, and dims when you can't. Tap an ingredient and the recipes that use it light up next to it. Mark
something out, and it's one tap from your shopping list. Check it off in Todoist at the store, and it's back in the pantry.

> Built in public with [Claude Code](https://claude.com/claude-code). The decision log is in [`DECISIONS.md`](DECISIONS.md),
> including the things that were tried and thrown out.

## What it does

**Recipes**
- Recipe cards from your [Paprika](https://www.paprikaapp.com/) library, graded **Ready / Almost / On your list / Not close**.
- Missing ingredients are labelled and drawn as empty slots, so they can't be mistaken for "featured" ones.
- **Tonight picks:** three suggestions with reasons ("uses your spinach before it turns", "just need lemon"), plus the single
  ingredient that unlocks the most recipes ("one lemon away"), with an add-to-list button.
- **Made it** keeps a cooking history ("made 2w ago") and a 🔥 weekly count. 🎲 **Surprise me** picks something you can make right now.
- **Shopping-trip payoff:** when items you bought turn recipes Ready, Larder celebrates once, with a rain of what you bought.
- **Bake vs Cook** and **kid-approved** filters, star ratings, categories, favorites, and sorting by best match, fewest missing, or quickest.
- **Substitutes:** Larder knows ground turkey can stand in for ground beef (an LLM suggests, you confirm or reject), and you choose
  how generous it should be.

- **This week:** plan a few recipes, then add everything they're missing to your list in one go (it's labelled with which recipe needs it).
- **Cook mode:** big type, one step at a time, the screen stays awake, timers straight from the steps, and ×½ to ×3 scaling.

**Pantry**
- **Have / Low / Out / Check**, grouped by store section with friendly icons. Rows never jump around when you tap them, and
  every change has Undo.
- **Staples** (cupboard icon) surface in a Restock panel when they run low. **Bookmarks** (ribbon) are a free "remember this" flag.
- **Freshness check:** things you marked Have quietly come back to Check after a shelf life that fits their store section
  (produce in about a week, pantry goods never), so the pantry stays honest without counting anything.
- **Walk the pantry:** one item at a time, big buttons, keyboard (H L O C) and swipe. Back undoes. Keyboard shortcuts work in the list too (`?`).
- **📷 Snap:** photograph a receipt or your fridge, review what Larder read, and apply it.
- **Check list** → one tap creates a "check pantry for items" Todoist task with each item as a subtask, for your walk to the cupboards.
- Duplicates ("scallions" vs "green onions") are spotted and merged with your OK, and every merge can be undone.
- **Review substitutes** one at a time: keep, regrade, or "not a swap".

**Side by side, linked**
- On a wide screen the pantry and recipes sit next to each other. Select ingredients on the left and the right shows what
  uses them, ranked by overlap ("what can I make with this spinach and feta?"). Open a recipe and the pantry narrows to its
  ingredients. Unlink them any time.

**Shopping list**
- Everything you add lands as a **draft in Larder**. Nothing goes to Todoist until you press Send, and the confirmation lists
  exactly what will be created.
- Unsent drafts get louder over time: a red badge, then a bar that turns amber after a day and red after two.
- Tasks completed in Todoist restock the pantry automatically. Larder never completes or deletes your Todoist tasks.

| Linked selection | Recipe | Shopping list |
|---|---|---|
| ![](docs/screenshots/linked-selection.png) | ![](docs/screenshots/recipe-detail.png) | ![](docs/screenshots/shopping-list.png) |

<p><img src="docs/screenshots/phone-recipes.png" width="260"> <img src="docs/screenshots/phone-pantry.png" width="260"></p>

**Installable:** add it to your phone's home screen. If the store has no signal, it still shows your last pantry.

## Try it with demo data (no accounts needed)

```bash
uv sync
.venv/bin/python scripts/demo_seed.py /tmp/larder-demo
LARDER_DEMO=1 LARDER_ENV=/dev/null LARDER_DATA=/tmp/larder-demo .venv/bin/python -m larder.server
# open http://127.0.0.1:8899
```

`LARDER_DEMO=1` turns off every sync. Nothing leaves your machine.

## Run it for real

Everything is configured through environment variables, or a `~/.config/larder/larder.env` file that Larder reads at start:

| Variable | What it is |
|---|---|
| `TODOIST_API_TOKEN` | Your Todoist API token |
| `LARDER_TODOIST_PROJECT` | The id of the Todoist project you shop from (required for Todoist sync) |
| `LARDER_CHECK_PROJECT` | Where the "check pantry" task goes (default: Inbox) |
| `OPENROUTER_API_KEY` | For ingredient matching, store sections, substitutes, bake/cook and photo reading (or `LARDER_KEY_FILE`) |
| `LARDER_VISION_MODEL` | Model for 📷 Snap (default: the same small Gemini model) |
| `LARDER_PAPRIKA_ENV` | Where Paprika credentials are kept. Easiest: use the **Connect Paprika** form in the app |
| `LARDER_DATA`, `LARDER_PORT` | Data directory (default `./data`) and port (default `8899`) |

A user-level systemd unit is in [`systemd/`](systemd/). Nightly database backups: `scripts/backup.sh` plus the timer.

> **Security:** Larder is a single-user app with **no login of its own**. It binds to `127.0.0.1`. Put it behind something
> that authenticates (a reverse proxy with SSO, Tailscale, Cloudflare Access…) before exposing it anywhere.

## How it works

```
Paprika (unofficial sync API) ──▶ recipes ──▶ ingredient lines ──▶ pantry items
                                                   │ LLM + rules           │ Have / Low / Out / Check
                                                   ▼                       ▼
                                             recipe cards ◀── substitutes (LLM suggests, you decide)
                                                   │
                         drafts in Larder ──(you press Send)──▶ Todoist ──(checked off)──▶ back to Have
```

- **Backend:** FastAPI + SQLite (`larder/`). **Frontend:** plain HTML/CSS/JS, no build step (`ui/`).
- **LLM steps** (ingredient matching, store sections, substitutes, bake/cook) each have a rule-based fallback, so Larder keeps
  working if the model is down. Anything you set by hand is never overwritten.
- **Paprika** has no official API. Larder uses the same cloud sync its apps use, **read-only**.
- **Tests:** `uv run pytest` (no network).

## Credits

- Icons: [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) by Microsoft (MIT), see [`ui/icons/LICENSE.md`](ui/icons/LICENSE.md).
- Not affiliated with Paprika or Todoist.

## License

[MIT](LICENSE)
