"use strict";
// Larder UI, part 2: the pantry pane. Order is always store section then A–Z by default, and a row you just touched never
// moves or disappears until you change the view (ui.frozen holds the status a touched row had when you touched it).

const STATUS_ORDER = ["out", "low", "check", "unknown", "have"];
const STATUS_LABEL = { out: "Out", low: "Running low", check: "To check", unknown: "Not set yet", have: "Have" };
const CHIP_LABEL = { have: "Have", low: "Low", out: "Out", check: "To check", unknown: "Not set" };
const SEG = [["have", "Have"], ["low", "Low"], ["out", "Out"], ["check", "Check"]];
const BM_TIP = ["Bookmark it: a free flag to remember this for now", "Bookmarked. Tap to remove"];
const STAPLE_TIP = ["Make it a staple: something you always want in the pantry. Shows in Restock when low or out", "A staple. Tap to stop treating it as one"];

const statusOf = (p) => ui.frozen[p.id] ?? p.status;
const updatedOf = (p) => ui.frozenU[p.id] ?? p.updated;
ui.frozenU = {};
function resetFrozen() { ui.frozen = {}; ui.frozenU = {}; }
function touch(id) { const p = P.get(+id); if (p && !(p.id in ui.frozen)) { ui.frozen[p.id] = p.status; ui.frozenU[p.id] = p.updated; } }

// the recipe whose ingredients the pantry is scoped to (only while linked)
const scopeCard = () => (ui.linked && ui.openUid ? C.get(ui.openUid) : null);
function scopeIds(card) {
  const s = new Set([...card.ing_ids, ...card.opt_ids]);
  card.swaps.forEach((x) => s.add(x.using_id));
  return s;
}

function baseItems() {                                       // search + recipe scope + sections (everything except status/tier/flags)
  const q = ui.pq.trim().toLowerCase(), card = scopeCard(), scope = card ? scopeIds(card) : null;
  return S.pantry.filter((p) => (!p.basic || ui.pflags.has("basic") || p.id in ui.frozen)
    && (!scope || scope.has(p.id))
    && (!q || p.name.includes(q) || p.aliases.some((a) => a.includes(q)) || (p.category || "").toLowerCase().includes(q))
    && (!ui.psections.size || ui.psections.has(p.category)));
}
const FLAGS = {
  staple: ["Staples", (p) => p.staple], bookmark: ["Bookmarked", (p) => p.bookmark],
  basic: ["Basics", (p) => p.basic], onlist: ["On list", (p) => p.on_list], unused: ["Not in a recipe", (p) => p.recipes === 0], common: ["In 2+ recipes", (p) => p.recipes >= 2],
};
function filtered(base) {
  return base.filter((p) => (!ui.pstatus.size || ui.pstatus.has(p.status) || ui.pstatus.has(statusOf(p)))      // new matches appear at once; a row you touched stays until the view changes
    && [...ui.pflags].every((f) => !FLAGS[f] || FLAGS[f][1](p)));
}

function groupsFor(items) {
  const m = ui.pgroup, buckets = new Map(), put = (k, p) => { if (!buckets.has(k)) buckets.set(k, []); buckets.get(k).push(p); };
  let order;
  if (m === "section") { order = [...S.categories]; items.forEach((p) => put(p.category || "Other", p)); }
  else if (m === "status") { order = STATUS_ORDER.map((s) => STATUS_LABEL[s]); items.forEach((p) => put(STATUS_LABEL[statusOf(p)], p)); }
  else if (m === "staple") { order = ["Staples", "Everything else"]; items.forEach((p) => put(order[p.staple ? 0 : 1], p)); }
  else if (m === "usage") { order = ["In 5+ recipes", "In 2–4 recipes", "In 1 recipe", "In no recipes"]; items.forEach((p) => put(order[p.recipes >= 5 ? 0 : p.recipes >= 2 ? 1 : p.recipes === 1 ? 2 : 3], p)); }
  else { order = ["All ingredients"]; items.forEach((p) => put(order[0], p)); }
  const az = (a, b) => a.name.localeCompare(b.name);
  const sorter = ui.psort === "used" ? (a, b) => b.recipes - a.recipes || az(a, b) : ui.psort === "recent" ? (a, b) => updatedOf(b) - updatedOf(a) || az(a, b) : az;
  return [...order, ...[...buckets.keys()].filter((k) => !order.includes(k))].filter((k) => buckets.has(k)).map((k) => [k, buckets.get(k).sort(sorter)]);
}

// ── rows ─────────────────────────────────────────────────────────────────────
function subline(p) {
  const r = readiness(p.id), bits = [];
  if (p.recipes || r.total) bits.push(`${plural(r.total || p.recipes, "recipe")}`);
  if (p.decayed && p.status === "check") bits.unshift(`<span class="stale" title="You marked it ${esc(p.decayed_from || "have")} a while ago, so it's back for a freshness check">freshness check</span>`);
  if (r.ready) bits.push(`<span class="ok">${r.ready} ready</span>`);
  else if (r.almost) bits.push(`<span class="warn">${r.almost} almost</span>`);
  const eq = (linkIdx.get(p.id) || []).filter((e) => e.state !== "rejected").length;
  if (eq) bits.push(`<span title="${plural(eq, "equivalent or swap")} (open to see them)">≈${eq}</span>`);
  return bits.join(" · ");
}
function segHTML(p) {
  const cur = p.status;                                      // live. statusOf() is the frozen value used only for grouping and filters
  return `<span class="seg" data-id="${p.id}">${SEG.map(([s, l]) => `<button data-s="${s}" class="${cur === s ? "on" : ""}">${l}</button>`).join("")}</span>`;
}
function rowHTML(p, card) {
  const open = ui.openRow === p.id, sel = ui.sel.has(p.id);
  const need = card && card.missing.some((m) => m.id === p.id);
  const sw = card && card.swaps.find((x) => x.id === p.id || x.using_id === p.id);
  return `<div class="item ${sel ? "sel" : ""} ${need ? "need" : ""} ${open ? "open" : ""} ${ui.kfocus === p.id ? "kfocus" : ""}" data-pid="${p.id}">
    <button class="ribbon ${p.bookmark ? "on" : ""}" data-bookmark="${p.id}" aria-pressed="${p.bookmark}" title="${BM_TIP[p.bookmark ? 1 : 0]}">${ICON_RIBBON}</button>
    <div class="r1">
      <button class="tg cupboard ${p.staple ? "on" : ""}" data-staple="${p.id}" aria-pressed="${p.staple}" title="${STAPLE_TIP[p.staple ? 1 : 0]}">${p.staple ? ICON_CUPBOARD_DONE : ICON_CUPBOARD_ADD}</button>
      ${ico(p.icon, "ico lg")}
      <button class="nm" data-name="${p.id}" title="${ui.linked ? "Select to filter recipes by this ingredient" : "Open details"}"><b>${esc(p.name)}</b><small>${subline(p) || "&nbsp;"}</small></button>
      <button class="cart ${p.list || ""}" data-cart="${p.id}" title="${p.list === "draft" ? "On your Larder list, NOT sent to Todoist yet. Tap to take it off" : p.list === "todoist" ? "Already in Todoist" : "Add to shopping list (stays here until you send it to Todoist)"}">${p.list ? ICON_CART_DONE : ICON_CART_ADD}</button>
      <button class="exp" data-expand="${p.id}" aria-expanded="${open}" title="Details">${open ? "⌃" : "⌄"}</button>
    </div>
    ${need ? `<div class="needtag">${sw ? `swap: ${esc(sw.using)}` : "needed for this recipe"}</div>` : ""}
    <div class="r2">${segHTML(p)}</div>
    ${open ? detailHTML(p) : ""}</div>`;
}

function equivHTML(p) {
  const L = (linkIdx.get(p.id) || []).filter((e) => e.state !== "rejected");
  const qsel = (e, a, b) => `<select data-qsel data-a="${a}" data-b="${b}" title="How good a swap">${["same", "good", "ok", "pinch"].map((q) => `<option value="${q}" ${q === e.q ? "selected" : ""}>${QLABEL[q]}</option>`).join("")}</select>`;
  const li = (e, a, b) => `<li>${ico(P.get(e.other)?.icon)}<span>${esc(P.get(e.other)?.name || "?")}${e.state === "suggested" ? '<i class="sug" title="Suggested by Larder. Change or remove it">suggested</i>' : ""}</span>${qsel(e, a, b)}<button class="x" data-unlink data-a="${a}" data-b="${b}" title="Not a real swap">✕</button></li>`;
  const same = L.filter((e) => e.q === "same" && e.dir === "use"), use = L.filter((e) => e.q !== "same" && e.dir === "use"), forr = L.filter((e) => e.q !== "same" && e.dir === "for");
  const block = (title, arr, fn) => (arr.length ? `<h4>${title}</h4><ul class="eq">${arr.map(fn).join("")}</ul>` : "");
  return `${block("Same as", same, (e) => li(e, p.id, e.other))}${block("Recipes asking for this can use", use, (e) => li(e, p.id, e.other))}${block("This can stand in for", forr, (e) => li(e, e.other, p.id))}
    <form class="eqadd" data-eqform="${p.id}"><select name="dir"><option value="for">can stand in for</option><option value="use">can be replaced by</option></select>
      <input name="name" list="ingNames" placeholder="another ingredient" autocomplete="off"><select name="q"><option value="good">Good swap</option><option value="ok">OK swap</option><option value="same">Same</option><option value="pinch">Pinch</option></select><button class="btn">Add</button></form>`;
}
function detailHTML(p) {
  const rs = recipesFor(p.id).sort((a, b) => STATE_RANK[a.card.state] - STATE_RANK[b.card.state] || a.card.missing.length - b.card.missing.length || a.card.name.localeCompare(b.card.name));
  const cats = S.categories.map((c) => `<option ${c === p.category ? "selected" : ""}>${esc(c)}</option>`).join("");
  return `<div class="detail">
    <div class="dsec">
      <h4>Flags</h4>
      <button class="flagbtn ${p.staple ? "on" : ""}" data-staple="${p.id}" aria-pressed="${p.staple}"><span class="fi cupboard">${p.staple ? ICON_CUPBOARD_DONE : ICON_CUPBOARD_ADD}</span><span><b>Staple</b><small>Always want it in the pantry. Shows in Restock when it is low or out. Never adds anything to a list by itself.</small></span></button>
      <button class="flagbtn basicbtn ${p.basic ? "on" : ""}" data-basic="${p.id}" aria-pressed="${p.basic}"><span class="fi">B</span><span><b>Basic</b><small>Assume you always have it (salt, water). Never counts as missing for a recipe, and it is hidden from this list. Find it again with the Basics filter.</small></span></button>
      <button class="flagbtn bm ${p.bookmark ? "on" : ""}" data-bookmark="${p.id}" aria-pressed="${p.bookmark}"><span class="fi">${ICON_RIBBON}</span><span><b>Bookmark</b><small>Just a flag so you can find it again. Does nothing else. Independent of staple.</small></span></button>
      <label class="inl">Section <select data-cat-for="${p.id}">${cats}</select></label>
      <h4>Same thing under two names?</h4>
      <form class="merge" data-merge="${p.id}"><input placeholder="Merge into… (e.g. scallions)" list="ingNames" autocomplete="off"><button class="btn">Merge</button></form>
    </div>
    <div class="dsec">
      <h4>What you can make with this${rs.length ? ` <span class="gn">${rs.length}</span>` : ""}</h4>
      ${rs.length ? `<ul class="mini">${rs.slice(0, 7).map((x) => `<li><button data-open="${esc(x.uid)}"><i class="dot" style="background:${STATE_COLOR[x.card.state]}"></i><span class="rn">${esc(x.card.name)}</span><small>${x.card.state === "ready" ? "ready" : x.card.missing.length ? "missing " + x.card.missing.slice(0, 2).map((m) => esc(m.name)).join(", ") : ""}${x.via === "swap" ? " · via swap" : ""}</small></button></li>`).join("")}</ul>
        <button class="btn" data-showrecipes="${p.id}">Show ${rs.length > 7 ? `all ${rs.length}` : "these"} in Recipes</button>` : '<p class="hint">Not used in any of your recipes yet.</p>'}
    </div>
    <div class="dsec"><h4>Equivalents & swaps</h4>${equivHTML(p)}</div>
  </div>`;
}

// ── banners: restock + possible duplicates ───────────────────────────────────
function bannersHTML() {
  let out = "";
  const chk = S.pantry.filter((p) => p.status === "check");
  if (chk.length) {                                           // the walk-through list, and the one-tap Todoist task for it
    const done = new Set(S.check_task?.ids || []), fresh = chk.filter((p) => !done.has(p.id));
    const label = S.check_task?.n ? (fresh.length ? `Add ${fresh.length} new to today's task` : "In today's Todoist task ✓") : "Create Todoist task…";
    const nDec = chk.filter((p) => p.decayed).length;
    out += `<div class="note check"><div class="nhead"><button class="gtoggle" data-pchip="s:check" title="Show just these"><span class="caret">▸</span><b>To check</b><span class="gn">${plural(chk.length, "item")} to look at${nDec ? `, ${nDec} back for a freshness check` : ""}</span></button>
      <span class="nbtns"><button class="btn mini" data-walk-check title="Go through them one at a time">▶ Walk them</button>
      <button class="btn mini ${fresh.length ? "primary" : ""}" data-check-task ${fresh.length ? "" : "disabled"} title="A task “check pantry for items”, due today, with these as subtasks">${label}</button></span></div></div>`;
  }
  if (S.restock.length) {
    out += `<div class="note restock"><div class="nhead"><button class="gtoggle" data-toggle="restock"><span class="caret">${ui.restockOpen ? "▾" : "▸"}</span><b>Restock</b><span class="gn">${S.restock.length} staple${S.restock.length === 1 ? "" : "s"} running out</span></button>
      <button class="btn mini primary" data-restock-add>Add ${S.restock.length} to list</button></div>
      ${ui.restockOpen ? `<div class="chipset">${S.restock.map((r) => `<span class="rchip" data-pid2="${r.id}">${ico(P.get(r.id)?.icon)}${esc(r.name)}<em class="${r.status}">${r.status}</em></span>`).join("")}</div>` : ""}</div>`;
  }
  const pairs = [], seen = new Set();
  for (const l of S.links) if (l.q === "same" && l.state === "suggested" && P.has(l.a) && P.has(l.b)) {
    const k = [Math.min(l.a, l.b), Math.max(l.a, l.b)].join(":"); if (seen.has(k)) continue; seen.add(k); pairs.push([P.get(l.a), P.get(l.b)]);
  }
  if (pairs.length) {
    out += `<div class="note dupes"><div class="nhead"><button class="gtoggle" data-toggle="dupes"><span class="caret">${ui.dupesOpen ? "▾" : "▸"}</span><b>Possible duplicates</b><span class="gn">${pairs.length} look like the same thing</span></button></div>
      ${ui.dupesOpen ? `<ul class="pairs">${pairs.map(([a, b]) => {
        const keep = a.recipes > b.recipes || (a.recipes === b.recipes && a.name.length <= b.name.length) ? a : b, drop = keep === a ? b : a;
        return `<li>${ico(a.icon)}<b>${esc(a.name)}</b> <span>=</span> ${ico(b.icon)}<b>${esc(b.name)}</b>
          <button class="btn mini" data-merge-pair="${drop.id}:${keep.id}" title="Fold ${esc(drop.name)} into ${esc(keep.name)}">Merge into ${esc(keep.name)}</button>
          <button class="btn mini" data-keep-pair="${a.id}:${b.id}" title="They stay separate, but count as interchangeable">Keep both</button></li>`; }).join("")}</ul>` : ""}</div>`;
  }
  if (S.merges?.length) {
    out += `<div class="note merges"><div class="nhead"><button class="gtoggle" data-toggle="merges"><span class="caret">${ui.mergesOpen ? "▾" : "▸"}</span><b>Recent merges</b><span class="gn">${S.merges.length} you can undo</span></button></div>
      ${ui.mergesOpen ? `<ul class="pairs">${S.merges.map((m) => `<li><b>${esc(m.from)}</b> <span>→</span> <b>${esc(m.into)}</b> <small class="gn">${ago(m.at)}</small><button class="btn mini" data-unmerge="${m.id}">Undo</button></li>`).join("")}</ul>` : ""}</div>`;
  }
  return out;
}

// ── render ───────────────────────────────────────────────────────────────────
function renderPantry() {
  const base = baseItems(), card = scopeCard();
  // chips: counts are over the base set so each chip shows what you would get
  const count = (fn) => base.filter(fn).length;
  const chips = [
    ...["have", "low", "out", "check", "unknown"].map((s) => [`s:${s}`, CHIP_LABEL[s], count((p) => p.status === s), ui.pstatus.has(s)]),
    ...Object.entries(FLAGS).map(([k, [l, fn]]) => [`f:${k}`, l, k === "basic" ? S.pantry.filter((p) => p.basic).length : count(fn), ui.pflags.has(k)]),
  ];
  $("#pChips").innerHTML = chips.filter(([, , n, on]) => n || on).map(([k, l, n, on]) => `<button class="chip ${on ? "on" : ""}" data-pchip="${k}">${l}<span class="n">${n}</span></button>`).join("");
  $("#pgroup").value = ui.pgroup; $("#psort").value = ui.psort;
  $("#secList").innerHTML = S.categories.map((c) => `<label><input type="checkbox" data-psec="${esc(c)}" ${ui.psections.has(c) ? "checked" : ""}> ${ico(CAT_ICON[c], "ico sm")}${esc(c)}</label>`).join("");
  $("#secMenu summary").textContent = ui.psections.size ? `Sections · ${ui.psections.size}` : "Sections";
  const active = ui.pstatus.size + ui.pflags.size + ui.psections.size + (ui.pq ? 1 : 0);
  $("#pReset").hidden = !active;
  $("#decayBtn").textContent = `Freshness check: ${S.settings.decay ? "on" : "off"}`;
  $("#walkBtn").textContent = `▶ Walk ${filtered(base).length}`;
  // scope chips
  const sc = [];
  if (ui.linked && effLayout() === "split" && !card && !ui.sel.size && !store.get("tipSel", false)) sc.push(`<span class="tip">Tip: tap an ingredient's name to see, on the right, the recipes that use it.</span>`);
  if (card) sc.push(`<span class="scope-chip recipe">For <b>${esc(card.name)}</b> <button data-clear-scope title="Show the whole pantry">✕</button></span>`);
  $("#pScope").innerHTML = sc.join(""); $("#pScope").hidden = !sc.length;
  $("#pBanners").innerHTML = card ? "" : bannersHTML();
  $("#ingNames").innerHTML = S.pantry.filter((p) => !p.basic).map((p) => `<option value="${esc(p.name)}">`).join("");

  const items = filtered(base), groups = groupsFor(items);
  $("#pantry").innerHTML = groups.map(([label, list]) => {
    const k = `${ui.pgroup}:${label}`, closed = ui.collapsed[k] ?? false;
    const bad = ui.pgroup === "status" ? "" : ["out", "low", "check"].map((s) => { const n = list.filter((p) => statusOf(p) === s).length; return n ? `<span class="bd ${s}">${n} ${s === "check" ? "to check" : s}</span>` : ""; }).join("");
    return `<div class="group ${closed ? "closed" : ""}"><div class="ghead"><button class="gtoggle" data-togglegroup="${esc(k)}" aria-expanded="${!closed}"><span class="caret">▸</span>${ui.pgroup === "section" ? ico(CAT_ICON[label], "ico sm") : ""}<h2>${esc(label)}</h2>${ringHTML(list)}<span class="gn">${list.length}</span>${bad}</button></div>
      ${closed ? "" : `<div class="rows">${list.map((p) => rowHTML(p, card)).join("")}</div>`}</div>`;
  }).join("") || `<p class="empty">${base.length ? "Nothing matches these filters." : card ? "This recipe has no tracked ingredients." : "Your pantry fills in from your recipes once Paprika syncs. You can also add items above."}</p>`;
  const nCheck = S.pantry.filter((p) => p.status === "check").length;
  $("#needsCheck").hidden = !nCheck; $("#needsCheck").textContent = nCheck;
  renderSelScope();
}
const CAT_ICON = { Produce: "leafy-green", "Meat & Seafood": "cut-of-meat", "Dairy & Eggs": "glass-of-milk", "Bakery & Bread": "bread", Frozen: "ice", "Canned & Jarred": "canned-food", "Grains, Pasta & Beans": "sheaf-of-rice", Baking: "cupcake", "Spices & Seasonings": "salt", "Oils & Vinegars": "olive", "Sauces & Condiments": "jar", "Snacks & Drinks": "popcorn", Other: "package" };

// ── actions ──────────────────────────────────────────────────────────────────
async function setStatus(id, status, quiet) {
  id = +id; const p = P.get(id), prev = p ? p.status : "unknown", name = p ? p.name : "item";
  touch(id);
  if (p) { p.status = status; p.updated = Date.now() / 1000; renderPantry(); renderSelScope(); }       // show it immediately
  try {
    const r = await api("ingredient/" + id, { status });
    const undo = quiet ? null : () => setStatus(id, prev, true);
    if (r.added?.length) toast(`${name} → ${status}. Added to your list: ${r.added.join(", ")}`, 7000, undo);
    else if (r.list_error) toast("Saved, but couldn't add to the list: " + r.list_error, 5000);
    else if (!quiet) toast(`${name} → ${status === "unknown" ? "not set" : status}`, 4000, undo);
  } catch (e) {
    if (p) { p.status = prev; renderPantry(); }              // server said no: put it back
    toast("Couldn't save: " + e.message, 5000); return;
  }
  load();                                                    // refresh recipe cards and counts in the background
}
async function setFlag(id, key, value) {
  id = +id; const p = P.get(id), prev = p[key]; touch(id);
  p[key] = value; renderPantry();                            // instant
  try {
    await api("ingredient/" + id, { [key]: value });
    const label = key === "staple" ? (value ? "marked as a staple" : "no longer a staple") : key === "basic" ? (value ? "now a basic: assumed always in stock" : "no longer a basic") : (value ? "bookmarked" : "bookmark removed");
    toast(`${p.name}: ${label}`, 3500, () => setFlag(id, key, prev));
  } catch (e) { p[key] = prev; renderPantry(); toast(e.message); }
  load();
}
async function toggleCart(id) {
  id = +id; const p = P.get(id);
  const draft = S.shop.drafts.find((d) => d.ingredient_id === id);
  if (draft) {                                              // a draft: tap again to take it off
    p.on_list = false; p.list = null; renderPantry();
    try { await api("shop/remove", { id: draft.id }); } catch (e) { p.on_list = true; p.list = "draft"; renderPantry(); return toast(e.message); }
    toast(`Removed ${p.name} from your list`, 5000, async () => { await api("shop/add", { ingredient_id: id }); load(); });
  } else if (p.list === "todoist") {
    return toast(`${p.name} is already in Todoist. Check it off there when you buy it.`, 4000);
  } else {
    p.on_list = true; p.list = "draft"; renderPantry();
    try { await api("shop/add", { ingredient_id: id }); } catch (e) { p.on_list = false; p.list = null; renderPantry(); return toast(e.message, 5000); }
    await load();
    const d = S.shop.drafts.find((x) => x.ingredient_id === id);
    toast(`${p.name} added to your list (not sent to Todoist yet)`, 5000, d ? async () => { await api("shop/remove", { id: d.id }); load(); } : null);
  }
  load();
}
