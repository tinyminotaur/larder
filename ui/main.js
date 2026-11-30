"use strict";
// Larder UI, part 5: load, layout, events.

async function load() {
  try {
    const r = await fetch("api/state");
    if (!r.ok) throw new Error(`${r.status}`);
    $("#offline").hidden = r.headers.get("X-Larder-Offline") !== "1";
    S = await r.json();
  } catch (e) { toast("Couldn't load: " + e.message); return; }
  reindex();
  for (const id of [...ui.sel]) if (!P.has(id)) ui.sel.delete(id);
  if (ui.openUid && !C.has(ui.openUid)) { closeRecipe(); }
  render();
  if (ui.openUid) await refreshOpen();
  maybeCelebrate();
}

function renderStatusBar() {
  const st = S.status, btn = $("#syncBtn");
  const err = st.todoist_error || (st.paprika_error && st.paprika_error !== "not_configured" ? st.paprika_error : "");
  btn.classList.toggle("err", !!err);
  $("#syncLabel").textContent = `Todoist ${ago(st.todoist_synced_at)}`;
  btn.title = `Todoist synced ${ago(st.todoist_synced_at)} · Paprika synced ${ago(st.paprika_synced_at)}${err ? "\n" + err : ""}\nClick to sync now`;
  const b = $("#banner");
  if (!st.paprika_configured) {
    b.innerHTML = `<b>Connect Paprika</b> to load your recipes. <form id="paprikaForm" class="pform"><input name="email" type="email" placeholder="Paprika email" autocomplete="username" required><input name="password" type="password" placeholder="Password" autocomplete="current-password" required><button class="btn primary">Connect</button></form><small>Saved on your server only (owner-readable file), used read-only to fetch recipes.</small>`;
    b.hidden = false;
  } else if (err) { b.innerHTML = `<b>Sync problem:</b> ${esc(err)}`; b.hidden = false; }
  else b.hidden = true;
}

function applyLayout() {
  const lay = effLayout();
  $("#app").className = "layout-" + lay;
  $$("#layoutTabs button").forEach((b) => b.classList.toggle("on", b.dataset.layout === lay));
  const lb = $("#linkBtn");
  lb.hidden = lay !== "split";
  lb.classList.toggle("on", ui.linked);
  lb.innerHTML = ui.linked ? "🔗 Linked" : "⛓️‍💥 Unlinked";
  lb.title = ui.linked ? "Pantry and recipes filter each other. Click to make them independent." : "Pantry and recipes are independent. Click to link them.";
}
function measure() {                                         // sticky group headers sit just under the pantry toolbar, whatever its height
  const t = $("#pantryPane .tools"); if (t) $("#pantryPane").style.setProperty("--ptools", t.offsetHeight + "px");
}
function render() {
  renderStatusBar(); applyLayout(); renderPantry(); renderRecipes(); renderShop(); measure();
}
window.addEventListener("resize", measure);
if (window.ResizeObserver) new ResizeObserver(measure).observe($("#pantryPane .tools"));
function changeLayout(l) { ui.layout = l; persist.layout(); closeRecipe(); render(); }

const CYCLE = { unknown: "have", check: "have", have: "low", low: "out", out: "have" };
const resetPantryFilters = () => { ui.pstatus.clear(); ui.pflags.clear(); ui.psections.clear(); ui.pq = ""; $("#pq").value = ""; persist.pview(); resetFrozen(); };

document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("button, #scrim, #drawerScrim");
  if (!t) return;
  const D = t.dataset;
  if (D.q) return qAct(D.q);
  if ("cclose" in D) return closeCook();
  if (D.cnav) return cookNav(+D.cnav);
  if (D.cscale) { CM.scale = +D.cscale; return renderCook(); }
  if (D.cgot) { const k = +D.cgot; CM.got.has(k) ? CM.got.delete(k) : CM.got.add(k); return renderCook(); }
  if (D.ctimer) return startTimer(+D.ctimer, D.clabel, CM.page);
  if (D.timer) { const i = timers.findIndex((x) => String(x.id) === D.timer); if (i >= 0) timers.splice(i, 1); return renderTimers(); }
  if ("rplan" in D) { ui.rplan = !ui.rplan; persist.rview(); return renderRecipes(); }
  if ("planShop" in D) return planShop();
  if ("planClear" in D) {
    const r = await api("plan/clear", {});
    toast(`Cleared ${plural(r.cleared.length, "recipe")} from this week`, 7000, async () => { for (const u of r.cleared) await api("plan/" + encodeURIComponent(u), { on: true }); load(); });
    return load();
  }
  if (D.snapc) { SNAP.choice[t.closest("[data-snapi]").dataset.snapi] = D.snapc; return renderSnap(); }
  if ("snapApply" in D) return snapApply();
  if ("snapCancel" in D) { $("#snapReview").hidden = true; return; }
  if ("closeCelebrate" in D) { $("#celebrate").hidden = true; $("#celebrate").innerHTML = ""; if (D.uid) return openRecipe(D.uid); return; }
  if (t.classList.contains("pick") && D.uid) return openRecipe(D.uid);
  if (t.id === "rouletteBtn") { if (ui.picksHidden) { ui.picksHidden = false; persist.rview(); renderRecipes(); } return roulette(); }
  if ("hidePicks" in D) { ui.picksHidden = true; persist.rview(); toast("Picks hidden. Bring them back from the 🎲 menu any time", 4000, () => { ui.picksHidden = false; persist.rview(); renderRecipes(); }); return renderRecipes(); }
  if ("rkid" in D) { ui.rkid = !ui.rkid; persist.rview(); return renderRecipes(); }
  if (D.addIng) {
    const p = P.get(+D.addIng);
    try { const r = await api("shop/add", { ingredient_id: +D.addIng }); toast(r.added.length ? `${p?.name} added to your list (not sent to Todoist yet)` : "Already on your list", 4000); } catch (e) { toast(e.message); }
    return load();
  }
  if (t.id === "walkBtn") return startWalk();
  if ("walkCheck" in D) return startWalk(S.pantry.filter((p) => p.status === "check" && !p.basic).sort((a, b) => S.categories.indexOf(a.category) - S.categories.indexOf(b.category) || a.name.localeCompare(b.name)).map((p) => p.id));
  if (t.id === "swapReviewBtn") return startSwapReview();
  if (t.id === "keysBtn") return showShortcuts();
  if (t.id === "decayBtn") {
    const on = !S.settings.decay;
    await api("settings", { decay: on });
    toast(on ? "Freshness check on: perishables come back to Check after their shelf life" : "Freshness check off", 4500);
    return load();
  }
  if (D.unmerge) {
    try { const r = await api(`merges/${D.unmerge}/undo`, {}); toast(`Restored ${r.restored}`, 4000); } catch (e) { toast(e.message, 5000); }
    return load();
  }
  if (D.toggle === "merges") { ui.mergesOpen = !ui.mergesOpen; return renderPantry(); }
  // layout / header
  if (D.layout) return changeLayout(D.layout);
  if (t.id === "linkBtn") { ui.linked = !ui.linked; if (!ui.linked) ui.sel.clear(); persist.linked(); render(); return; }
  if (t.id === "listBtn") return $("#drawer").hidden ? openDrawer() : closeDrawer();
  if (t.id === "drawerScrim" || "closeDrawer" in D) return closeDrawer();
  if (t.id === "scrim" || "close" in D) return closeRecipe();
  if (t.id === "syncBtn") {
    t.classList.add("busy");
    try { if (S.status.paprika_configured) await api("sync/paprika", {}); await api("sync/todoist", {}); } catch (e) { toast("Sync failed: " + e.message); }
    t.classList.remove("busy"); return load();
  }
  if (t.id === "feedbackBtn") { const f = prompt("What's working, what's annoying, what's missing?"); if (f?.trim()) { track("feedback", f.trim()); toast("Thanks, logged."); } return; }
  // pantry: filters & groups
  if (D.pchip) {
    const [k, v] = D.pchip.split(":"); toggle(k === "s" ? ui.pstatus : ui.pflags, v);
    persist.pview(); resetFrozen(); return renderPantry();
  }
  if (t.id === "pReset") { resetPantryFilters(); return renderPantry(); }
  if (D.togglegroup) { const k = D.togglegroup; ui.collapsed[k] = !(ui.collapsed[k] ?? false); store.set("collapsed", ui.collapsed); return renderPantry(); }
  if (D.toggle === "restock") { ui.restockOpen = !ui.restockOpen; store.set("restockOpen", ui.restockOpen); return renderPantry(); }
  if (D.toggle === "dupes") { ui.dupesOpen = !ui.dupesOpen; return renderPantry(); }
  if (t.id === "addToggle") { const f = $("#addForm"); f.hidden = !f.hidden; if (!f.hidden) $("#addName").focus(); return; }
  if ("clearScope" in D) return closeRecipe();
  // pantry: rows
  if (D.basic) { const p = P.get(+D.basic); return setFlag(p.id, "basic", !p.basic); }
  if (D.bookmark) { const p = P.get(+D.bookmark); return setFlag(p.id, "bookmark", !p.bookmark); }
  if (D.staple) { const p = P.get(+D.staple); return setFlag(p.id, "staple", !p.staple); }
  if (D.cart) return toggleCart(D.cart);
  if (D.name) {
    const id = +D.name;
    if (ui.linked && effLayout() === "split") { store.set("tipSel", true); toggle(ui.sel, id); track("select", P.get(id)?.name); renderPantry(); return renderRecipes(); }
    ui.openRow = ui.openRow === id ? null : id; return renderPantry();
  }
  if (D.expand) { const id = +D.expand; ui.openRow = ui.openRow === id ? null : id; return renderPantry(); }
  const seg = t.closest(".seg[data-id]");
  if (seg && D.s) { const p = P.get(+seg.dataset.id); return setStatus(seg.dataset.id, statusOf(p) === D.s ? "unknown" : D.s); }
  if ("restockAdd" in D) {
    try { const r = await api("restock/add", {}); toast(r.added.length ? `Added to your list (not sent to Todoist yet): ${r.added.join(", ")}` : "Nothing new to add", 4500); } catch (e) { toast(e.message); }
    return load();
  }
  if (D.mergePair) {
    const [drop, keep] = D.mergePair.split(":").map(Number);
    const ok = await confirmDialog("Merge these?", `<p>Fold <b>${esc(P.get(drop)?.name)}</b> into <b>${esc(P.get(keep)?.name)}</b>. Recipes using the first will use the second, and its name is remembered as an alias. This can't be undone from here.</p>`, "Merge");
    if (ok) {
      try { const r = await api("merge", { from_id: drop, into_id: keep }); toast(`Merged ${P.get(drop)?.name} into ${P.get(keep)?.name}`, 7000, async () => { await api(`merges/${r.merge_id}/undo`, {}); load(); }); } catch (e) { toast(e.message); }
      load();
    }
    return;
  }
  if (D.keepPair) { const [a, b] = D.keepPair.split(":").map(Number); await api("link", { ingredient_id: a, sub_id: b, quality: "confirm" }); toast("Kept both, treated as interchangeable"); return load(); }
  if ("unlink" in D) { await api("link", { ingredient_id: +D.a, sub_id: +D.b, quality: "never" }); toast("Removed. Larder won't suggest that swap again"); return load(); }
  if (D.showrecipes) {
    ui.sel = new Set([+D.showrecipes]); ui.linked = true; persist.linked();
    if (effLayout() !== "split") ui.layout = "recipes"; closeRecipe(); render();
    return toast(`Showing recipes that use ${P.get(+D.showrecipes)?.name}`, 3000);
  }
  if (D.open) return openRecipe(D.open);
  // recipes
  if (t.classList.contains("card")) return openRecipe(D.uid);
  if (D.rkind) { ui.rkind = D.rkind; persist.rview(); track("kind_filter", D.rkind); return renderRecipes(); }
  if (D.setkind) {
    try { await api(`recipe/${encodeURIComponent(ui.openUid)}/kind`, { kind: D.setkind }); toast(`Filed as ${D.setkind === "bake" ? "Bake" : "Cook"}`, 3500); } catch (e) { toast(e.message); }
    return load();
  }
  if (D.rstate) { ui.rstate = D.rstate; persist.rview(); return renderRecipes(); }
  if (t.id === "swapHelp") { const h = $("#swapHint"); h.hidden = !h.hidden; t.textContent = h.hidden ? "What's this?" : "Hide"; return; }
  if (t.id === "favToggle") { ui.rfav = !ui.rfav; persist.rview(); return renderRecipes(); }
  if (D.unsel) { ui.sel.delete(+D.unsel); renderPantry(); return renderRecipes(); }
  if ("clearSel" in D) { ui.sel.clear(); renderPantry(); return renderRecipes(); }
  if (D.selmode) { ui.selMode = D.selmode; persist.rview(); return renderRecipes(); }
  if (D.cycle) return setStatus(D.cycle, CYCLE[D.status] || "have");
  if (t.classList.contains("map")) {
    const v = prompt("What pantry item is this line? (leave blank if it isn't something you buy)", D.cur);
    if (v === null) return;
    const opt = confirm("Is it optional? (OK = optional, Cancel = required)");
    try { await api(`recipe/${encodeURIComponent(ui.openUid)}/line/${D.pos}`, { ingredient: v.trim() || null, optional: opt }); } catch (e) { toast(e.message); }
    return load();
  }
  if ("use" in D) { await api("link", { ingredient_id: +D.a, sub_id: +D.b, quality: "good" }); toast("Counting that swap from now on"); return load(); }
  const cseg = t.closest(".seg[data-cook]");
  if (cseg) { cseg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === t)); return; }
  const d = ui.detail;
  if (D.act && d) {
    if (D.act === "add") {
      t.disabled = true;
      try { const r = await api(`recipe/${encodeURIComponent(d.uid)}/add-missing`, {}); toast(r.added.length ? `Added to your list (not sent to Todoist yet): ${r.added.join(", ")}` : "Already on your list", 5000); }
      catch (e) { toast("Couldn't add: " + e.message, 5000); }
      return load();
    }
    if (D.act === "made") {
      try {
        const r = await api(`recipe/${encodeURIComponent(d.uid)}/made`, {});
        toast(`Logged! 🔥 ${r.cooking.this_week} cooked this week`, 7000, async () => { await api(`cooks/${r.cook_id}/undo`, {}); load(); });
      } catch (e) { return toast(e.message); }
      await load();                                                     // refresh first, then open the box so the redraw can't wipe it
      $("#cookBox").innerHTML = cookBoxHTML(ui.detail || d); $("#cookBox").scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    if (D.act === "cookmode") return openCook(d);
    if (D.act === "plan") {
      const on = !inPlan(d.uid);
      await api("plan/" + encodeURIComponent(d.uid), { on });
      toast(on ? "Added to this week 📅" : "Removed from this week", 4000, async () => { await api("plan/" + encodeURIComponent(d.uid), { on: !on }); load(); });
      return load();
    }
    if (D.act === "kid") { await api(`recipe/${encodeURIComponent(d.uid)}/kid`, { kid: !d.kid }); toast(d.kid ? "Kid-approved tag removed" : "Tagged kid approved 👧"); return load(); }
    if (D.act === "cooked-cancel") { $("#cookBox").innerHTML = ""; return; }
    if (D.act === "cooked-save") {
      const out = [], low = [];
      $$("#cookBox .seg[data-cook]").forEach((s) => { const v = $("button.on", s)?.dataset.s, id = +s.dataset.cook; if (v === "out") out.push(id); else if (v === "low") low.push(id); });
      try { const r = await api(`recipe/${encodeURIComponent(d.uid)}/cooked`, { out, low }); toast(r.added.length ? `Logged. Added to your list: ${r.added.join(", ")}` : "Logged."); } catch (e) { toast(e.message); }
      return load();
    }
    if (D.act === "hide") {
      if (!confirm("Hide this recipe from Larder? (It stays in Paprika.)")) return;
      await api(`recipe/${encodeURIComponent(d.uid)}/hide`, {}); closeRecipe(); return load();
    }
  }
  // shopping list
  if ("shopSend" in D) return sendDrafts();
  if (D.shopGot) return gotDraft(+D.shopGot);
  if (D.shopRemove) return removeDraft(+D.shopRemove);
  if ("openList" in D) return openDrawer();
  if ("checkTask" in D) return createCheckTask();
});

// selects / inputs / forms
document.addEventListener("change", async (e) => {
  const el = e.target;
  if (el.id === "pgroup") { ui.pgroup = el.value; persist.pview(); resetFrozen(); return renderPantry(); }
  if (el.id === "psort") { ui.psort = el.value; persist.pview(); resetFrozen(); return renderPantry(); }
  if (el.id === "rsort") { ui.rsort = el.value; persist.rview(); return renderRecipes(); }
  if (el.id === "swapSel") { await api("settings", { swaps_min: el.value }); toast("Updated: recipes re-checked with the new setting"); return load(); }
  if (el.dataset.psec) { toggle(ui.psections, el.dataset.psec); persist.pview(); resetFrozen(); return renderPantry(); }
  if (el.dataset.rcat) { toggle(ui.rcats, el.dataset.rcat); persist.rview(); return renderRecipes(); }
  if (el.dataset.catFor) { try { await api("ingredient/" + el.dataset.catFor, { category: el.value }); toast(`Moved to ${el.value}`); } catch (err) { toast(err.message); } return load(); }
  if ("qsel" in el.dataset) { await api("link", { ingredient_id: +el.dataset.a, sub_id: +el.dataset.b, quality: el.value }); toast("Swap updated"); return load(); }
});
$("#pq").addEventListener("input", (e) => { ui.pq = e.target.value; resetFrozen(); renderPantry(); });
$("#q").addEventListener("input", (e) => { ui.rq = e.target.value; renderRecipes(); });

document.addEventListener("change", (e) => { if (e.target.id === "snapFile") { snapFile(e.target.files[0]); e.target.value = ""; } });
document.addEventListener("submit", async (e) => {
  const f = e.target;
  if (f.id === "paprikaForm") {
    e.preventDefault();
    const btn = f.querySelector("button"); btn.disabled = true; btn.textContent = "Checking…";
    try {
      await api("paprika/connect", { email: f.email.value, password: f.password.value });
      f.password.value = ""; toast("Connected. Importing your recipes…", 5000);
      for (let i = 0; i < 40; i++) { await new Promise((r) => setTimeout(r, 3000)); await load(); if (S.cards.length) break; }
    } catch (err) { toast(String(err.message) || "Failed", 6000); btn.disabled = false; btn.textContent = "Connect"; }
    return;
  }
  if (f.id === "addForm") {
    e.preventDefault(); const name = $("#addName").value.trim(); if (!name) return;
    try { await api("ingredient", { name, status: "have" }); $("#addName").value = ""; toast(`Added ${name} to your pantry`); } catch (err) { toast(err.message); }
    return load();
  }
  if (f.id === "shopAdd") { e.preventDefault(); const v = f.name.value; f.name.value = ""; return addShopText(v); }
  if (f.dataset.merge) {
    e.preventDefault(); const name = f.querySelector("input").value.trim(); if (!name) return;
    const other = byName.get(name.toLowerCase());
    if (!other) return toast("No pantry item with that name");
    if (other === +f.dataset.merge) return toast("That's the same item");
    const ok = await confirmDialog("Merge these?", `<p>Fold <b>${esc(P.get(+f.dataset.merge)?.name)}</b> into <b>${esc(P.get(other)?.name)}</b>. This can't be undone from here.</p>`, "Merge");
    if (ok) {
      try { const r = await api("merge", { from_id: +f.dataset.merge, into_id: other }); toast("Merged", 7000, async () => { await api(`merges/${r.merge_id}/undo`, {}); load(); }); ui.openRow = null; } catch (err) { toast(err.message); }
      load();
    }
    return;
  }
  if (f.dataset.eqform) {
    e.preventDefault();
    const me = +f.dataset.eqform, other = byName.get(f.name.value.trim().toLowerCase());
    if (!other) return toast("Add that ingredient to your pantry first");
    if (other === me) return toast("That's the same item");
    const [a, b] = f.dir.value === "for" ? [other, me] : [me, other];
    try { await api("link", { ingredient_id: a, sub_id: b, quality: f.q.value }); toast("Swap saved"); } catch (err) { toast(err.message); }
    return load();
  }
});

document.addEventListener("keydown", (e) => {
  if (qOpenNow()) { if (qKey(e)) e.preventDefault(); return; }
  if (CM.d) { if (cookKey(e)) e.preventDefault(); return; }
  const typing = /INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName);
  if (!typing && !e.metaKey && !e.ctrlKey && !e.altKey && $("#confirm").open !== true && listKey(e)) { e.preventDefault(); return; }
  if (e.key === "/" && !typing) { e.preventDefault(); (effLayout() === "recipes" ? $("#q") : $("#pq")).focus(); return; }
  if (e.key === "Escape") {
    if (!$("#celebrate").hidden) { $("#celebrate").hidden = true; return; }
    if (!$("#drawer").hidden) return closeDrawer();
    if (ui.openUid) return closeRecipe();
    if (ui.sel.size) { ui.sel.clear(); renderPantry(); renderRecipes(); }
  }
});
window.addEventListener("popstate", () => closeRecipe(true));
window.matchMedia("(min-width: 1000px)").addEventListener("change", () => { closeRecipe(); render(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
setInterval(() => { if (!document.hidden && !ui.openUid && !document.activeElement?.matches("input,select")) load(); }, 60000);

load();
track("open");
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
