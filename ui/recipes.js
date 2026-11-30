"use strict";
// Larder UI, part 3: the recipes pane (cards, filters, detail). When linked, ingredients selected in the pantry filter and rank
// these cards ("use up my spinach and feta"), and the open recipe scopes the pantry to its ingredients.

const timeMins = (t) => { const s = String(t || ""); const h = /(\d+)\s*h/i.exec(s), m = /(\d+)\s*m/i.exec(s); return h || m ? (h ? +h[1] * 60 : 0) + (m ? +m[1] : 0) : 9999; };

function matchesFor(card) {                                  // which selected ingredients this recipe uses
  return [...ui.sel].filter((id) => usesIng(card, id));
}
const KIND_LABEL = { bake: "Bake", cook: "Cook" };
const KIND_TIP = { all: "Every recipe", bake: "Baked goods: bread, buns, muffins, cakes, cookies, pies, pastries", cook: "Everything else: meals, soups, sauces, and oven dinners that aren't a baked good" };
function baseCards() {                                       // every filter except bake/cook and the ready/almost state
  const q = ui.rq.trim().toLowerCase(), useSel = ui.linked && ui.sel.size, anyFav = S.cards.some((c) => c.favorite);
  let list = S.cards.filter((c) => (!ui.rfav || !anyFav || c.favorite) && (!ui.rkid || c.kid) && (!ui.rplan || inPlan(c.uid))
    && (!ui.rcats.size || c.categories.some((x) => ui.rcats.has(x)))
    && (!q || c.name.toLowerCase().includes(q) || c.categories.some((x) => x.toLowerCase().includes(q)) || c.missing.some((m) => m.name.includes(q))
        || c.ing_ids.some((id) => P.get(id)?.name.includes(q))));
  if (useSel) {
    list = list.map((c) => ({ ...c, _m: matchesFor(c) })).filter((c) => (ui.selMode === "all" ? c._m.length === ui.sel.size : c._m.length > 0));
  }
  return list;
}
const visibleCards = () => (ui.rkind === "all" ? baseCards() : baseCards().filter((c) => c.kind === ui.rkind));
function sortCards(list) {
  const useSel = ui.linked && ui.sel.size, byState = (a, b) => STATE_RANK[a.state] - STATE_RANK[b.state] || a.missing.length - b.missing.length;
  const az = (a, b) => a.name.localeCompare(b.name);
  const s = ui.rsort;
  const fn = s === "az" ? az : s === "rating" ? (a, b) => b.rating - a.rating || az(a, b) : s === "time" ? (a, b) => timeMins(a.time) - timeMins(b.time) || az(a, b)
    : s === "missing" ? (a, b) => a.missing.length - b.missing.length || az(a, b)
    : (a, b) => (useSel ? b._m.length - a._m.length : 0) || byState(a, b) || b.rating - a.rating || az(a, b);
  return list.sort(fn);
}

// Missing ingredients, labelled so they can't be mistaken for "featured" ingredients: each group has a heading and its own look.
function missingBlock(c) {
  if (!c.missing.length) return "";
  const groups = [
    ["out", "Missing", c.missing.filter((m) => !m.on_list && m.status !== "unknown" && m.status !== "check")],
    ["unk", "Haven't checked", c.missing.filter((m) => !m.on_list && (m.status === "unknown" || m.status === "check"))],
    ["listed", "On your list", c.missing.filter((m) => m.on_list)],
  ].filter(([, , l]) => l.length);
  let budget = 5;                                            // chips shown per card; the rest collapse into "+n more"
  const out = groups.map(([k, label, list]) => {
    const shown = list.slice(0, Math.max(0, budget)); budget -= shown.length;
    const hidden = list.length - shown.length;
    if (!shown.length) return "";
    const chip = (m) => {
      const kind = m.draft ? "draft" : k === "listed" ? "todoist" : k;
      const mark = kind === "out" ? '<i class="mk">✕</i>' : kind === "unk" ? '<i class="mk">?</i>' : `<i class="mk cartmk">${ICON_CART_DONE}</i>`;
      const tip = { out: "You're out of this", unk: "Not confirmed: set Have / Low / Out in the pantry", draft: "On your Larder list, not sent to Todoist yet", todoist: "In Todoist" }[kind];
      return `<span class="m ${kind}" title="${tip}">${mark}${ico(m.icon, "ico xs")}${esc(m.name)}</span>`;
    };
    return `<div class="mg ${k}"><b class="ml">${label}</b>${shown.map(chip).join("")}${hidden ? `<span class="more">+${hidden}</span>` : ""}</div>`;
  }).join("");
  return `<div class="missblock">${out}</div>`;
}

function cardHTML(c) {
  const shown = c.missing.slice(0, 4), more = c.missing.length - shown.length;
  const sw = c.swaps.filter((s) => s.quality !== "same");
  const unsent = c.state === "shopping" && c.missing_drafts > 0;
  const badge = c.state === "ready" ? (sw.length ? "Ready · with swap" : "Ready to cook") : c.state === "shopping" ? `${c.missing.length} on your list${unsent ? " · not sent" : ""}` : `Missing ${c.missing.length}`;
  const meta = [c.kind === "bake" ? "Bake" : "", plural(c.required, "ingredient"), c.total_time, madeText(c)].filter(Boolean).join(" · ");
  const open = ui.openUid === c.uid;
  return `<button class="card ${c.state} ${unsent ? "unsent" : ""} ${open ? "open" : ""}" data-uid="${esc(c.uid)}">
    <div class="ph">${c.photo ? `<img loading="lazy" src="photos/${esc(c.photo)}" alt="">` : `${placeholderHTML(c)}`}
      <span class="badge">${badge}</span>${c.favorite ? '<span class="fav">★</span>' : ""}${c.kid ? '<span class="kidb" title="Kid approved">👧</span>' : ""}${inPlan(c.uid) ? '<span class="planb" title="In this week\'s plan">📅</span>' : ""}</div>
    <div class="body"><h3>${esc(c.name)}</h3><div class="meta">${starsHTML(c.rating)}${starsHTML(c.rating) ? " " : ""}${esc(meta)}</div>
      ${c._m?.length ? `<div class="uses">uses ${c._m.map((id) => esc(P.get(id)?.name)).join(", ")}</div>` : ""}
      ${sw.length ? `<div class="swapline"><b>Using a swap:</b> ${sw.slice(0, 2).map((s) => `${esc(s.using)} for ${esc(s.name)}`).join("; ")}</div>` : ""}
      ${missingBlock(c)}
      ${c.missing.some((m) => m.maybe?.length) ? `<div class="maybe"><b>Swap idea:</b> ${c.missing.filter((m) => m.maybe?.length).slice(0, 2).map((m) => `${esc(m.maybe[0].name)} for ${esc(m.name)}`).join(", ")}</div>` : ""}
      ${c.low.length ? `<div class="low">Running low: ${c.low.map((l) => esc(l.name)).join(", ")}</div>` : ""}
    </div></button>`;
}

function renderSelScope() {
  const el = $("#rScope"), sel = [...ui.sel].map((id) => P.get(id)).filter(Boolean);
  if (!ui.linked || !sel.length) { el.hidden = true; el.innerHTML = ""; return; }
  el.hidden = false;
  el.innerHTML = `<span class="scope-chip">Using ${sel.map((p) => `<b>${ico(p.icon, "ico xs")}${esc(p.name)}<button data-unsel="${p.id}" title="Remove">✕</button></b>`).join(" ")}</span>
    ${sel.length > 1 ? `<span class="seg tiny"><button data-selmode="any" class="${ui.selMode === "any" ? "on" : ""}" title="Recipes using any of these, best overlap first">Any</button><button data-selmode="all" class="${ui.selMode === "all" ? "on" : ""}" title="Only recipes using all of these">All</button></span>` : ""}
    <button class="link" data-clear-sel>Clear</button>`;
}

function renderRecipes() {
  const cats = [...new Set(S.cards.flatMap((c) => c.categories))].sort();
  $("#catList").innerHTML = cats.map((c) => `<label><input type="checkbox" data-rcat="${esc(c)}" ${ui.rcats.has(c) ? "checked" : ""}> ${esc(c)}</label>`).join("") || '<span class="hint">No categories in Paprika</span>';
  $("#catMenu").hidden = !cats.length;
  $("#catMenu summary").textContent = ui.rcats.size ? `Categories · ${ui.rcats.size}` : "Categories";
  const nq = swapQueue().length;
  $("#swapReviewBtn").hidden = !nq; $("#swapReviewBtn").textContent = `Review ${nq} suggested substitute${nq === 1 ? "" : "s"}`;
  $("#rsort").value = ui.rsort; $("#swapSel").value = S.settings.swaps_min || "good";
  $("#favToggle").setAttribute("aria-pressed", ui.rfav); $("#favToggle").hidden = !S.cards.some((c) => c.favorite);
  const base = baseCards(), kn = { all: base.length, bake: 0, cook: 0 };
  base.forEach((c) => kn[c.kind]++);
  const nKid = S.cards.filter((c) => c.kid).length;
  $("#kindChips").innerHTML = ["all", "bake", "cook"].map((k) => `<button class="chip ${ui.rkind === k ? "on" : ""}" data-rkind="${k}" title="${esc(KIND_TIP[k])}">${k === "all" ? "Any kind" : KIND_LABEL[k]}<span class="n">${kn[k]}</span></button>`).join("")
    + `<button class="chip toggle" data-rplan aria-pressed="${ui.rplan}" title="Recipes you planned for this week">📅 This week<span class="n">${(S.plan || []).length}</span></button>`
    + (nKid || ui.rkid ? `<button class="chip toggle" data-rkid aria-pressed="${ui.rkid}" title="Recipes you tagged as kid approved">👧 Kid approved<span class="n">${nKid}</span></button>` : "");
  $("#streak").innerHTML = streakHTML();
  $("#picks").innerHTML = ui.rplan ? "" : picksHTML();
  $("#planBar").innerHTML = planBarHTML();
  const pool = visibleCards(), n = { all: pool.length, ready: 0, almost: 0, shopping: 0, far: 0 };
  pool.forEach((c) => n[c.state]++);
  $("#stateChips").innerHTML = ["all", "ready", "almost", "shopping"].map((k) =>
    `<button class="chip ${ui.rstate === k ? "on" : ""}" data-rstate="${k}">${k === "all" ? "" : `<i style="background:${STATE_COLOR[k]}"></i>`}${k === "all" ? "All" : STATE_LABEL[k]}<span class="n">${n[k]}</span></button>`).join("");
  const shown = sortCards(ui.rstate === "all" ? pool : pool.filter((c) => c.state === ui.rstate));
  $("#cards").innerHTML = shown.map(cardHTML).join("");
  const e = $("#emptyRecipes"); e.hidden = shown.length > 0;
  const away = oneAway()[0];
  e.textContent = !S.cards.length ? (S.status.paprika_configured ? "No recipes synced yet. Tap sync to pull from Paprika." : "Connect Paprika to see your recipes.")
    : ui.linked && ui.sel.size ? "No recipes use that combination. Try Any instead of All, or clear the selection."
    : ui.rstate === "ready" ? (away ? `Nothing's ready… but you're one ${away.m.name} away from ${plural(away.recipes.length, "recipe")}.` : "Nothing you can make right now without shopping. Try “Almost”.")
    : ui.rkid ? "No kid-approved recipes match. Tag one from its recipe page." : "Nothing matches. Try clearing a filter.";
  renderSelScope();
}

// ── recipe detail (sheet on phones, in-pane next to the pantry on desktop) ───
function stepsHTML(text) {
  const steps = String(text || "").split(/\n+/).map((s) => s.trim()).filter(Boolean);
  return steps.length ? `<ol class="steps">${steps.map((s) => `<li>${esc(s.replace(/^\d+[.)]\s*/, ""))}</li>`).join("")}</ol>` : `<p class="meta">No directions in Paprika.</p>`;
}
function summary(d) {
  const sw = d.swaps.filter((s) => s.quality !== "same");
  const swTxt = sw.length ? ` Using ${sw.map((s) => `${esc(s.using)} for ${esc(s.name)}`).join(", ")}.` : "";
  if (d.state === "ready") return `You have everything. 🎉${swTxt}`;
  const names = d.missing.map((m) => m.name).join(", ");
  if (d.state === "shopping") return d.missing_drafts
    ? `Everything missing is on your Larder list: ${esc(names)}. <b>${d.missing_drafts === d.missing.length ? "None of it" : plural(d.missing_drafts, "item") + " of it"} has been sent to Todoist yet.</b>${swTxt}`
    : `Everything missing is already in Todoist: ${esc(names)}.${swTxt}`;
  const unsure = d.missing.filter((m) => m.status === "unknown" || m.status === "check").length;
  return `Missing ${d.missing.length}: ${esc(names)}.${swTxt}${unsure ? ` (${unsure} not confirmed: tap <b>?</b> to set.)` : ""}`;
}
function lineHTML(l) {
  if (l.header) return `<li class="hdr">${esc(l.line)}</li>`;
  const pill = l.ingredient_id == null ? `<span class="pill basic">—</span>` : l.basic ? `<span class="pill basic">basic</span>`
    : l.swap ? `<button class="pill swap" data-cycle="${l.ingredient_id}" data-status="${l.status}" title="Covered by a swap. Tap to change this ingredient's status">swap</button>`
    : `<button class="pill ${l.status}" data-cycle="${l.ingredient_id}" data-status="${l.status}" title="Tap to change">${l.status === "unknown" || l.status === "check" ? "?" : l.status}</button>`;
  const owned = (l.options || []).filter((o) => o.status === "have" || o.status === "low");
  const opts = !l.swap && owned.length ? `<div class="opts">You have: ${owned.slice(0, 3).map((o) => `<button class="opt" data-use data-a="${l.ingredient_id}" data-b="${o.id}" title="Count ${esc(o.name)} as ${esc(l.ingredient)}">${esc(o.name)} <em>${QLABEL[o.quality]}</em> · use it</button>`).join("")}</div>` : "";
  return `<li>${pill}${ico(l.icon, "ico md")}<div class="txt">${esc(l.line)}${l.optional ? '<span class="opt-tag">optional</span>' : ""}${l.draft ? ' <span class="cart-ind draft" title="On your Larder list, not sent to Todoist yet">draft</span>' : l.on_list ? ' <span class="cart-ind" title="In Todoist">🛒</span>' : ""}
    ${l.swap ? `<div class="swapnote">↔ using <b>${esc(l.swap.using)}</b> <em>${QLABEL[l.swap.quality]}</em>${l.swap.note ? ` · ${esc(l.swap.note)}` : ""}</div>` : ""}
    <button class="map" data-pos="${l.pos}" data-cur="${esc(l.ingredient || "")}" data-opt="${l.optional ? 1 : 0}">${l.ingredient_id == null ? "not tracked · fix" : "→ " + esc(l.ingredient)}</button>${opts}</div></li>`;
}
function recipeHTML(d, inPane) {
  const toAdd = d.missing.filter((m) => !m.on_list);
  const meta = [d.servings && `Serves ${d.servings}`, d.prep_time && `Prep ${d.prep_time}`, d.cook_time && `Cook ${d.cook_time}`, d.total_time && `Total ${d.total_time}`].filter(Boolean).map(esc).join(" · ");
  return `${inPane ? `<div class="pane-back"><button class="btn" data-close>← All recipes</button></div>` : ""}
  ${d.photo ? `<div class="hero"><img src="photos/${esc(d.photo)}" alt="">${inPane ? "" : '<button class="x" data-close>✕</button>'}</div>`
    : `<div class="hero collagehero">${placeholderHTML(d, true)}${inPane ? "" : '<button class="x" data-close>✕</button>'}</div>`}
  <div class="inner">
    <h2>${d.favorite ? "★ " : ""}${esc(d.name)}</h2>
    <div class="meta kindline">Filed as <b>${d.kind === "bake" ? "Bake" : "Cook"}</b> <button class="link" data-setkind="${d.kind === "bake" ? "cook" : "bake"}" title="Fix it if Larder got it wrong. Your choice sticks.">change to ${d.kind === "bake" ? "Cook" : "Bake"}</button></div>
    ${d.times_made ? `<div class="meta">${starsHTML(d.rating)} Made ${plural(d.times_made, "time")}, last ${ago(d.last_made)}</div>` : d.rating ? `<div class="meta">${starsHTML(d.rating)}</div>` : ""}
    <div class="meta">${meta}${d.source_url ? `${meta ? " · " : ""}<span class="src"><a href="${esc(d.source_url)}" target="_blank" rel="noopener">${esc(d.source || "source")}</a></span>` : ""}</div>
    <div class="sum ${d.state}">${summary(d)}</div>
    <div class="actions">
      <button class="btn primary" data-act="add" ${toAdd.length ? "" : "disabled"}>${toAdd.length ? `Add ${toAdd.length} missing to shopping list` : d.missing.length ? "Missing items are already on your list" : "Nothing to buy"}</button>
      <button class="btn" data-act="cookmode" title="Full screen, one step at a time, with timers. The screen stays awake">👩‍🍳 Cook mode</button>
      <button class="btn ${inPlan(d.uid) ? "on" : ""}" data-act="plan" aria-pressed="${inPlan(d.uid)}">📅 ${inPlan(d.uid) ? "In this week" : "Add to this week"}</button>
      <button class="btn" data-act="made" title="Log that you cooked this. Then tell Larder if anything ran out">✓ Made it</button>
      <button class="btn ${d.kid ? "on" : ""}" data-act="kid" aria-pressed="${d.kid}" title="Tag it as a recipe the kids like">👧 ${d.kid ? "Kid approved" : "Kid approved?"}</button>
      ${d.missing_drafts ? `<button class="btn" data-open-list>Review &amp; send to Todoist…</button>` : ""}
    </div>
    <div id="cookBox"></div>
    <h3>Ingredients</h3><ul class="ing">${d.lines.map(lineHTML).join("")}</ul>
    <h3>Directions</h3>${stepsHTML(d.directions)}
    ${d.notes ? `<h3>Notes</h3><div class="notes">${esc(d.notes)}</div>` : ""}
    <p style="margin-top:24px"><button class="link" data-act="hide">Hide this recipe from Larder</button></p>
  </div>`;
}
function cookBoxHTML(d) {
  const req = d.lines.filter((l) => l.ingredient_id != null && !l.basic && !l.header && l.status !== "out");
  const uniq = [...new Map(req.map((l) => [l.ingredient_id, l])).values()];
  return `<div class="cook"><p><b>Nice. Did anything run out?</b> Staples that run out show up in Restock.</p>
    ${uniq.map((l) => `<div class="crow"><div class="nm2">${ico(l.icon, "ico md")}<b>${esc(l.ingredient)}</b>${l.staple ? "<small>★</small>" : ""}</div>
      <span class="seg" data-cook="${l.ingredient_id}"><button data-s="none" class="on">Fine</button><button data-s="low">Low</button><button data-s="out">Out</button></span></div>`).join("")}
    <div class="actions" style="margin:12px 0 0"><button class="btn primary" data-act="cooked-save">Save</button><button class="btn" data-act="cooked-cancel">Cancel</button></div></div>`;
}

const paneMode = () => effLayout() === "split";
async function openRecipe(uid, keep) {
  let d;
  try { d = await api("recipe/" + encodeURIComponent(uid)); } catch (e) { toast("Couldn't open: " + e.message); return; }
  ui.openUid = uid; ui.detail = d;
  if (paneMode()) {
    const el = $("#detailPane"), top = el.scrollTop;
    el.innerHTML = recipeHTML(d, true); el.hidden = false; $("#recipeList").hidden = true; el.scrollTop = keep ? top : 0;
  } else {
    const sh = $("#sheet"), top = sh.scrollTop;
    sh.innerHTML = recipeHTML(d, false); sh.hidden = false; $("#scrim").hidden = false; document.body.classList.add("noscroll"); sh.scrollTop = keep ? top : 0;
    if (!keep) history.pushState({ sheet: uid }, "");
  }
  renderPantry();
  if (!keep) track("open_recipe", uid);
}
function closeRecipe(fromPop) {
  if (!ui.openUid) return;
  ui.openUid = null; ui.detail = null;
  $("#detailPane").hidden = true; $("#recipeList").hidden = false;
  if (!$("#sheet").hidden) { $("#sheet").hidden = true; $("#scrim").hidden = true; document.body.classList.remove("noscroll"); if (!fromPop && history.state?.sheet) history.back(); }
  renderPantry(); renderRecipes();
}
async function refreshOpen() { if (ui.openUid) await openRecipe(ui.openUid, true); }
