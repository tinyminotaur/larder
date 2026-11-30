# Decisions

## 2026-11-29 — Larder MVP shape
**Context:** The user wants recipe cards that show only missing ingredients, a pantry, and a loop with their Todoist grocery list. Recipes live in Paprika.
**Considered:** quantity tracking vs Have/Low/Out; writing back to Paprika (its own pantry/grocery list) vs read-only; a page inside an existing dashboard vs a standalone app.
**Chose:** Have/Low/Out (+unknown) — quantities go stale. Paprika read-only — no official API; a bad write could corrupt the library on every device. Standalone FastAPI + plain JS app like fit-map, embedded into a dashboard later via a reverse proxy + iframe. Todoist completion (not deletion) is the "bought" signal, checked via the completed-tasks endpoint then a per-task GET; when unsure, wait for the next poll rather than guess.
**Side effects:** new user unit larder.service on :8899; a Paprika credentials file expected (LARDER_PAPRIKA_ENV).

## 2026-11-29 — Ingredient parsing calls OpenRouter directly, not LiteLLM
**Context:** The local LiteLLM proxy's key had drifted out of sync (400 "No connected db.") and fixing it needed root. Other local apps already bypass the proxy.
**Considered:** fix the LiteLLM key (root, and Larder would keep depending on the proxy); call OpenRouter directly.
**Chose:** direct OpenRouter, google/gemini-2.5-flash-lite, key from OPENROUTER_API_KEY or a key file (LARDER_KEY_FILE). One fewer moving part. The heuristic parser stays as the fallback, with a 15-min circuit breaker so a dead provider doesn't slow syncs.
**Side effects:** none outside the larder repo.

## 2026-11-29 — Pantry never reorders on tap; no bulk "mark all"; every status change has Undo
**Context:** The user clicked a per-section "All N in stock" button to see what it did. It marked 58 items with no way back, and they said it should not be a feature. He also said rows must not disappear or move to another group when clicked.
**Considered:** keeping bulk-mark with an undo; sorting by status so attention items float up.
**Chose:** removed bulk-mark entirely (endpoint too). Default order is store section then A–Z, fixed. A row you touch keeps its position and its group/filter membership until you change the view (`ui.frozen`), and every status/tier change shows an Undo toast. The 53 rows the click had set were reverted from the events log (backup `data/larder.before-undo-*.sqlite3`).
**Side effects:** group-by-status and sort-by-recent exist but freeze touched rows the same way.

## 2026-11-29 — Shopping list is staged in Larder; Todoist is a deliberate send
**Context:** The user doesn't always want things in Todoist yet. Previously every "add" (recipe, restock, ★ auto) created a Todoist task immediately.
**Chose:** `shop_items` drafts. Every add path lands as a draft; "Send to Todoist" (confirmed, lists the items) creates tasks and tracks them in `list_items`, so completing in Todoist still restocks. Setting `send_mode=auto` restores send-immediately. Plain-text items allowed. Drafts count as "on your list" for card state. Larder still never completes or deletes Todoist tasks.

## 2026-11-29 — Swaps are links, not merges
**Context:** onion vs yellow onion (same thing), ground turkey vs ground beef (a swap, only sometimes ok).
**Chose:** `ingredient_links(a=what recipe asks for, b=what can stand in, quality same|good|ok|pinch, state suggested|confirmed|rejected)`. The LLM suggests (relate.py); the user confirms, re-grades, or rejects, and a rejection is permanent. A link counts toward "have it" up to a strictness setting (default same+good). Recipes keep saying what they say; cards show the swap relied on. Merging stays available for true duplicates (confirm dialog, aliases kept).
**Side effects:** tiers: ◆ always keep (shows in Restock) below ★ auto-restock; a stand-in you own satisfies an always-keep item.

## 2026-11-29 — Icons: Fluent Emoji Flat (MIT)
**Considered:** Iconito Food (realistic), Noto (busier), Streamline Emojis, the "Kawaii"/"Anime" sets on Iconify (generic UI packs, almost no food).
**Chose:** Fluent Emoji Flat for consistent chunky flat style; 79 icons extracted to ui/icons by scripts/build_icons.py from the names in larder/icons.py. Gaps (celery, kale, zucchini, cauliflower) map to the nearest relative; unmatched items show their store-section icon.

## 2026-11-29 — No auto-restock, no auto-send; two flags (staple, bookmark); friction for unsent lists; pantry-check task
**Context:** The user: "auto-restock is not a feature i want. i will always manually do the todoist restock", but they want natural friction if things sit unsent. Bookmark is "whatever i want, just to remember a thing for the moment", separate from staple.
**Chose:** removed ★ auto-restock and the "send to Todoist right away" mode entirely (code, API, tests). Two independent flags on each pantry row: ✓ staple (shows in Restock when low/out; adding is a deliberate click) and a bookmark (does nothing else; has a filter chip). Old ★/✓ marks migrated to staple once. Friction, all in the UI and all keyed to how long drafts have waited: red numbered badge on the cart and "(n) Larder" in the tab title from the first draft; a non-dismissible bar at 24h (amber) and 48h (red); per-item "waiting 2d" in the drawer; and cards/pantry rows/recipe lines mark an item as "draft" (amber) vs in Todoist (blue) so "on your list" can't give false comfort. Thresholds are constants in ui/shop.js (AGING 4h, STALE 24h, URGENT 48h).
**Also:** "check pantry for items" Todoist task (checktask.py): on demand, due today, every Check item as a subtask in store-section order, in the Inbox (LARDER_CHECK_PROJECT to change). Deliberately NOT in the grocery project: reconcile would read a "Garlic" subtask as a shopping item and completing it would mark garlic in stock. Same-day repeat tops up the same task; a finished task is recreated. Completing a subtask is not read back (it means "I looked").
**Not built:** a push/Slack reminder for stale drafts (needs a channel to post to).

## 2026-11-30 — Round 2: freshness decay, walk mode, shortcuts, reversible merges, substitute review
**Context:** Usage showed most actions are status taps (278 of 426), 616 suggested substitutes sat unreviewed, and merges (the second most common action) could not be undone.
**Chose:**
- **Freshness decay** instead of quantities. An item marked Have or Low moves to Check after a shelf life for its store section (produce 6 days, meat 4, dairy 12, bread 6, snacks 45, condiments 120; shelf-stable sections never). It is marked `decayed`, shown as "freshness check", cleared by any answer the user gives, and can be switched off. This keeps the pantry honest without asking for counts.
- **Walk mode:** one item at a time with keyboard and swipe, for the same list as on screen. Back really undoes the last answer.
- **Merges are reversible:** each merge stores the folded item, its recipe lines, list items, drafts, links, and the survivor's fields before the merge. Undo puts all of it back, under the original id when that id is still free. Merges made before this change were not recorded and cannot be undone.
- **Substitute review** uses the same one-at-a-time screen, most-used ingredients first: keep, regrade, or "not a swap" (remembered).
**Rejected:** auto-decaying shelf-stable sections (they would generate noise for oil and flour), and a bulk "mark all as fine" in walk mode (no bulk state changes).

## 2026-11-30 — Round 3: cooking log, Tonight picks, trip payoff, and small delights
**Context:** "Cooked it" was never used, 55 of 65 recipes had never been opened, and nothing rewarded the shopping loop.
**Chose:**
- **Made it** logs a cook (undoable) and then asks what ran out. Cards show "made 2w ago", and a 🔥 chip counts this week.
- **Tonight picks:** three tiles scored client-side. Ready beats almost; ingredients close to their freshness check score a bonus ("uses your spinach before it turns"); recent cooks are penalised; ratings and favourites count; evenings prefer meals; at most one baked good; seasonings never appear. A fourth tile shows the single ingredient that unlocks the most recipes ("one lemon away"), with an add-to-list button.
- **Shopping-trip payoff:** when a Todoist sync or "got it" turns recipes Ready, the server records the unlock. The UI celebrates once per trip (seen is stored server-side, so it shows on the first device only), with a rain of the bought items' icons. It respects reduced motion.
- **Small touches:** icon-collage placeholders built from the recipe's own ingredients, Paprika star ratings on cards, a health ring per store section, 🎲 Surprise me, and a Larder-only kid-approved tag and filter.
**Rejected:** shake-to-roulette on phones (iOS motion permission prompts for a toy feature), and per-browser "seen" for celebrations (you'd get each one twice).

## 2026-11-30 — Round 4: this week's plan, cook mode, snap to update, installable app
**Chose:**
- **Plan inside Larder, not Paprika's planner.** Paprika's planner can be read (`/v2/sync/meals/`), but its last entry is from June 2024, so importing from it would add nothing. A plan is just a set of recipes. "Add N to list" turns everything they're missing into drafts, each noting which recipes need it, behind a confirm that lists every item. Clearing the week can be undone.
- **Cook mode:** step by step at a large size, the screen kept awake (Wake Lock, re-taken when the tab comes back), and timers parsed from the step text. A range rings at its upper bound, and a finished timer beeps, vibrates and toasts. The ingredient page scales the leading amount and any bracketed metric or imperial amount (×½ to ×3) and can be ticked off as you gather things.
- **Snap to update:** the browser downscales the photo, a vision model on OpenRouter lists the grocery items once (the photo is not stored), and Larder matches them to pantry names and aliases. The user reviews every match (Have / Low / Skip; new items default to Skip) and nothing changes until they press Apply. Status changes can be undone.
- **Installable app:** manifest, icons (jar plus produce, rendered from the Fluent set by `scripts/build_app_icons.py`), and a **network-first** service worker. A deploy always shows on the next load. The cache is only used when the network is gone, and the page then says it is offline.
**Rejected:** a cache-first service worker (stale UI after deploys) and importing from Paprika's meal planner (unused since 2024).
