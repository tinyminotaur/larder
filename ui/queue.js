"use strict";
// Larder UI: one-at-a-time screens. "Walk the pantry" (set statuses fast) and "Review substitutes".
// Keys: the letter on each button, ← back (undoes the last answer), → skip, Esc close. On phones: swipe right / left.

const Q = { cfg: null, i: 0, hist: [], tally: {}, x0: null };
const qOpenNow = () => !!Q.cfg;

function qOpen(cfg) {
  Q.cfg = cfg; Q.i = 0; Q.hist = []; Q.tally = {};
  $("#queue").hidden = false; document.body.classList.add("noscroll");
  qRender(); track("queue_open", `${cfg.kind}:${cfg.items.length}`);
}
function qClose() {
  if (!Q.cfg) return;
  track("queue_close", `${Q.cfg.kind}:${Q.i}`);
  Q.cfg = null; $("#queue").hidden = true; document.body.classList.remove("noscroll");
  load();
}
function qRender() {
  const c = Q.cfg, n = c.items.length, el = $("#queue");
  if (Q.i >= n) {
    const t = Object.entries(Q.tally).filter(([, v]) => v > 0).map(([k, v]) => `<b>${v}</b> ${esc(k)}`).join(" · ");
    el.innerHTML = `<div class="qwrap"><div class="qcard done"><div class="qbig">🎉</div><h2>${esc(c.doneTitle)}</h2><p class="qsub">${t || "Nothing changed."}</p>
      <div class="qbtns"><button class="btn primary" data-q="close">Done</button>${Q.hist.length ? '<button class="btn" data-q="back">← Back</button>' : ""}</div></div></div>`;
    return;
  }
  const it = c.items[Q.i];
  el.innerHTML = `<div class="qwrap">
    <div class="qtop"><b>${esc(c.title)}</b><span class="qprog">${Q.i + 1} of ${n}</span><button class="x" data-q="close" title="Close (Esc)">✕</button></div>
    <div class="qbar"><i style="width:${Math.round((Q.i / n) * 100)}%"></i></div>
    <div class="qcard" id="qcard">${c.render(it)}</div>
    <div class="qbtns">${c.actions.map((a) => `<button class="qb ${a.cls || ""}" data-q="${a.id}" title="${esc(a.tip || "")}"><b>${esc(a.label)}</b><kbd>${a.key}</kbd></button>`).join("")}</div>
    <div class="qnav"><button class="link" data-q="back" ${Q.hist.length ? "" : "disabled"}>← Back</button><span class="qhint">${esc(c.hint || "")}</span><button class="link" data-q="skip">Skip →</button></div>
  </div>`;
}
async function qAct(id) {
  const c = Q.cfg; if (!c) return;
  if (id === "close") return qClose();
  if (id === "back") {
    const h = Q.hist.pop(); if (!h) return;
    Q.i = h.i;
    if (h.undo) { try { await h.undo(); } catch (e) { toast("Couldn't undo: " + e.message); } }
    if (h.tally) Q.tally[h.tally]--;
    return qRender();
  }
  if (id === "skip") { Q.hist.push({ i: Q.i }); Q.i++; return qRender(); }
  const a = c.actions.find((x) => x.id === id); if (!a) return;
  try {
    const undo = await a.run(c.items[Q.i]);
    Q.hist.push({ i: Q.i, undo, tally: a.tally });
    if (a.tally) Q.tally[a.tally] = (Q.tally[a.tally] || 0) + 1;
  } catch (e) { return toast("Couldn't save: " + e.message, 5000); }
  Q.i++; qRender();
}
function qKey(e) {
  const c = Q.cfg; if (!c) return false;
  if (e.key === "Escape") { qClose(); return true; }
  if (e.key === "ArrowLeft" || e.key === "Backspace") { qAct("back"); return true; }
  if (e.key === "ArrowRight") { qAct(Q.i >= c.items.length ? "close" : "skip"); return true; }
  if (e.key === "Enter" && Q.i >= c.items.length) { qClose(); return true; }
  const a = c.actions.find((x) => x.key.toLowerCase() === e.key.toLowerCase());
  if (a && Q.i < c.items.length) { qAct(a.id); return true; }
  return false;
}
document.addEventListener("touchstart", (e) => { if (Q.cfg && e.target.closest("#qcard")) Q.x0 = e.touches[0].clientX; }, { passive: true });
document.addEventListener("touchend", (e) => {
  if (!Q.cfg || Q.x0 == null) return;
  const dx = e.changedTouches[0].clientX - Q.x0; Q.x0 = null;
  if (Math.abs(dx) < 70) return;
  qAct(dx > 0 ? Q.cfg.swipeRight : Q.cfg.swipeLeft);
});

// ── walk the pantry ──────────────────────────────────────────────────────────
function walkIds() { return groupsFor(filtered(baseItems())).flatMap(([, l]) => l).map((p) => p.id); }   // same order as on screen
function startWalk(ids) {
  ids = ids || walkIds();
  if (!ids.length) return toast("Nothing to walk through with these filters");
  const ST = [["have", "Have", "H"], ["low", "Low", "L"], ["out", "Out", "O"], ["check", "Check", "C"]];
  qOpen({
    kind: "walk", title: "Walk the pantry", doneTitle: "Pantry walk done", items: ids, swipeRight: "have", swipeLeft: "out",
    hint: "Swipe right for Have, left for Out",
    render: (id) => {
      const p = P.get(id); if (!p) return "<p>Gone</p>";
      const r = readiness(p.id);
      const facts = [p.category, p.recipes ? `in ${plural(p.recipes, "recipe")}` : "", r.ready ? `${r.ready} ready` : ""].filter(Boolean).join(" · ");
      return `${ico(p.icon, "ico xl")}<h2>${esc(p.name)}</h2><p class="qsub">${esc(facts)}</p>
        <p class="qnow">Now: <b class="st ${p.status}">${STATUS_LABEL[p.status] || p.status}</b>${p.decayed ? ` <span class="stale">back for a freshness check (was ${esc(p.decayed_from || "have")})</span>` : ""}${p.staple ? ' <span class="qtag">staple</span>' : ""}</p>`;
    },
    actions: ST.map(([s, label, key]) => ({
      id: s, label, key, cls: "st-" + s, tally: label.toLowerCase(),
      run: async (id) => {
        const p = P.get(id), prev = p.status; touch(id); p.status = s;
        await api("ingredient/" + id, { status: s });
        return async () => { p.status = prev; await api("ingredient/" + id, { status: prev }); };
      },
    })),
  });
}

// ── review substitutes ───────────────────────────────────────────────────────
function swapQueue() {
  const seen = new Set(), out = [];
  for (const l of S.links) {
    if (l.state !== "suggested" || !P.has(l.a) || !P.has(l.b) || P.get(l.a).basic || P.get(l.b).basic) continue;
    const k = l.q === "same" ? [Math.min(l.a, l.b), Math.max(l.a, l.b)].join(":") : `${l.a}>${l.b}`;
    if (seen.has(k)) continue; seen.add(k); out.push(l);
  }
  return out.sort((x, y) => P.get(y.a).recipes - P.get(x.a).recipes || P.get(x.a).name.localeCompare(P.get(y.a).name));   // most-used first
}
function startSwapReview() {
  const items = swapQueue();
  if (!items.length) return toast("No suggested substitutes left to review 🎉");
  const grade = (q, key) => ({
    id: q, label: QLABEL[q], key, cls: "grade", tally: "regraded", tip: "Keep it, as this kind of swap",
    run: async (l) => { await api("link", { ingredient_id: l.a, sub_id: l.b, quality: q }); return null; },
  });
  qOpen({
    kind: "swaps", title: "Review substitutes", doneTitle: "Substitutes reviewed", items, swipeRight: "keep", swipeLeft: "reject",
    hint: "Swipe right to keep, left for not a swap",
    render: (l) => {
      const a = P.get(l.a), b = P.get(l.b);
      return l.q === "same"
        ? `<div class="qpair">${ico(a.icon, "ico xl")}<span class="qeq">=</span>${ico(b.icon, "ico xl")}</div><h2>${esc(a.name)} = ${esc(b.name)}?</h2><p class="qsub">Larder thinks these are the same thing under two names.</p>`
        : `<div class="qpair">${ico(b.icon, "ico xl")}<span class="qeq">for</span>${ico(a.icon, "ico xl")}</div><h2>Use ${esc(b.name)} when a recipe wants ${esc(a.name)}?</h2>
           <p class="qsub">Suggested as <b>${QLABEL[l.q]}</b>${l.note ? ` · ${esc(l.note)}` : ""}${a.recipes ? ` · ${esc(a.name)} is in ${plural(a.recipes, "recipe")}` : ""}</p>`;
    },
    actions: [
      { id: "keep", label: "Keep", key: "Y", cls: "st-have", tally: "kept", run: async (l) => { await api("link", { ingredient_id: l.a, sub_id: l.b, quality: "confirm" }); return null; } },
      grade("same", "1"), grade("good", "2"), grade("ok", "3"), grade("pinch", "4"),
      { id: "reject", label: "Not a swap", key: "N", cls: "st-out", tally: "rejected",
        run: async (l) => { await api("link", { ingredient_id: l.a, sub_id: l.b, quality: "never" }); return async () => api("link", { ingredient_id: l.a, sub_id: l.b, quality: l.q }); } },
    ],
  });
}

// ── keyboard shortcuts in the pantry list ────────────────────────────────────
function setKFocus(pid) {
  ui.kfocus = pid;
  $$("#pantry .item.kfocus").forEach((e) => e.classList.remove("kfocus"));
  const el = $(`#pantry .item[data-pid="${pid}"]`);
  if (el) { el.classList.add("kfocus"); el.scrollIntoView({ block: "nearest" }); }
}
function listKey(e) {
  if (effLayout() === "recipes") return false;
  const rows = $$("#pantry .item").map((r) => +r.dataset.pid);
  if (!rows.length) return false;
  const k = e.key, idx = rows.indexOf(ui.kfocus);
  if (k === "j" || k === "ArrowDown") { setKFocus(rows[Math.min(rows.length - 1, idx + 1)]); return true; }
  if (k === "k" || k === "ArrowUp") { setKFocus(rows[Math.max(0, idx < 0 ? 0 : idx - 1)]); return true; }
  if (k === "w") { startWalk(); return true; }
  if (k === "?") { showShortcuts(); return true; }
  const p = P.get(ui.kfocus); if (!p || idx < 0) return false;
  const st = { h: "have", l: "low", o: "out", c: "check" }[k];
  if (st) { setStatus(p.id, statusOf(p) === st ? "unknown" : st); return true; }
  if (k === "s") { setFlag(p.id, "staple", !p.staple); return true; }
  if (k === "b") { setFlag(p.id, "bookmark", !p.bookmark); return true; }
  if (k === "a") { toggleCart(p.id); return true; }
  if (k === "Enter") { ui.openRow = ui.openRow === p.id ? null : p.id; renderPantry(); return true; }
  return false;
}
function showShortcuts() {
  const row = (k, d) => `<tr><td><kbd>${k}</kbd></td><td>${d}</td></tr>`;
  confirmDialog("Keyboard shortcuts", `<table class="keys">
    ${row("j / ↓", "next item")}${row("k / ↑", "previous item")}
    ${row("h  l  o  c", "Have · Low · Out · Check (again clears it)")}
    ${row("s", "toggle staple")}${row("b", "toggle bookmark")}${row("a", "add to / take off the shopping list")}
    ${row("Enter", "open the item's details")}${row("w", "walk through the list one at a time")}
    ${row("/", "search")}${row("Esc", "close / clear")}</table>`, "Got it");
}
