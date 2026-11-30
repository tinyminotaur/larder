"use strict";
// Larder UI, part 1: helpers, persisted view state, data indexes. Plain scripts, shared scope, no build step.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (path, body) => {
  const r = await fetch("api/" + path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let m = await r.text();
    try { const d = JSON.parse(m).detail; m = Array.isArray(d) ? d.map((x) => x.msg).join("; ") : d || m; } catch {}
    throw new Error(m);
  }
  return r.status === 204 ? null : r.json();
};
const track = (kind, data = "") => { try { navigator.sendBeacon?.("api/event", new Blob([JSON.stringify({ kind, data: String(data) })], { type: "application/json" })); } catch {} };
const store = {
  get(k, d) { try { const v = JSON.parse(localStorage.getItem("larder:" + k)); return v ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("larder:" + k, JSON.stringify(v)); } catch {} },
};
const ico = (n, cls = "ico") => (n ? `<img class="${cls}" src="icons/${esc(n)}.svg" alt="" loading="lazy" decoding="async">` : "");
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const wide = () => window.matchMedia("(min-width: 1000px)").matches;

function ago(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  return s < 90 ? "just now" : s < 3600 ? `${Math.round(s / 60)}m ago` : s < 86400 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`;
}

function toast(msg, ms = 2600, undo = null) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  if (undo) { const b = document.createElement("button"); b.textContent = "Undo"; b.className = "undo"; b.onclick = () => { t.hidden = true; undo(); }; t.append(" ", b); }
  clearTimeout(toast.h);
  toast.h = setTimeout(() => (t.hidden = true), undo ? Math.max(ms, 7000) : ms);
}

// One small modal for "are you sure". Resolves true/false.
function confirmDialog(title, bodyHTML, okLabel = "OK") {
  return new Promise((res) => {
    const d = $("#confirm");
    d.innerHTML = `<form method="dialog"><h3>${esc(title)}</h3><div class="cbody">${bodyHTML}</div><div class="actions"><button class="btn" value="no">Cancel</button><button class="btn primary" value="yes">${esc(okLabel)}</button></div></form>`;
    d.onclose = () => res(d.returnValue === "yes");
    d.returnValue = ""; d.showModal();
  });
}

// ── data ─────────────────────────────────────────────────────────────────────
let S = { cards: [], pantry: [], links: [], restock: [], categories: [], settings: {}, status: {} };
let P = new Map(), C = new Map(), usedBy = new Map(), linkIdx = new Map(), byName = new Map();

const STATE_LABEL = { ready: "Ready", almost: "Almost", shopping: "On your list", far: "Not close" };
const STATE_COLOR = { ready: "var(--ready)", almost: "var(--almost)", shopping: "var(--shop)", far: "var(--unk)" };
const STATE_RANK = { ready: 0, almost: 1, shopping: 2, far: 3 };
const QLABEL = { same: "Same", good: "Good swap", ok: "OK swap", pinch: "Pinch" };

function reindex() {
  P = new Map(S.pantry.map((p) => [p.id, p]));
  C = new Map(S.cards.map((c) => [c.uid, c]));
  byName = new Map();
  for (const p of S.pantry) { byName.set(p.name.toLowerCase(), p.id); for (const a of p.aliases) if (!byName.has(a.toLowerCase())) byName.set(a.toLowerCase(), p.id); }
  usedBy = new Map();                                       // ingredient id -> [{uid, via}]
  const add = (id, uid, via) => { if (!usedBy.has(id)) usedBy.set(id, []); const l = usedBy.get(id); if (!l.some((x) => x.uid === uid)) l.push({ uid, via }); };
  for (const c of S.cards) { c.ing_ids.forEach((id) => add(id, c.uid, "direct")); c.swaps.forEach((s) => add(s.using_id, c.uid, "swap")); }
  linkIdx = new Map();                                      // id -> [{other, q, note, state, dir}] dir: "use" (recipes asking for id can use other) | "for" (id can stand in for other)
  const push = (id, e) => { if (!linkIdx.has(id)) linkIdx.set(id, []); linkIdx.get(id).push(e); };
  for (const l of S.links) { push(l.a, { other: l.b, q: l.q, note: l.note, state: l.state, dir: "use" }); push(l.b, { other: l.a, q: l.q, note: l.note, state: l.state, dir: "for" }); }
}

const usesIng = (card, id) => card.ing_ids.includes(id) || card.swaps.some((s) => s.using_id === id);
const recipesFor = (id) => (usedBy.get(id) || []).map((x) => ({ ...x, card: C.get(x.uid) })).filter((x) => x.card);
function readiness(id) {
  const r = recipesFor(id), n = { total: r.length, ready: 0, almost: 0 };
  r.forEach((x) => { if (x.card.state === "ready") n.ready++; else if (x.card.state === "almost") n.almost++; });
  return n;
}

// ── persisted view state ─────────────────────────────────────────────────────
const setOf = (k) => new Set(store.get(k, []));
const ui = {
  layout: store.get("layout", "split"), linked: store.get("linked", true),
  // pantry view
  pgroup: ["section","status","staple","usage","none"].includes(store.get("pgroup")) ? store.get("pgroup") : "section", psort: store.get("psort", "az"), pq: "",
  pstatus: setOf("pstatus"), pflags: setOf("pflags"), psections: setOf("psections"),
  collapsed: store.get("collapsed", {}), openRow: null, frozen: {}, restockOpen: store.get("restockOpen", true), dupesOpen: false,
  // recipes view
  rsort: store.get("rsort", "best"), rkind: ["all", "bake", "cook"].includes(store.get("rkind")) ? store.get("rkind") : "all", rkid: store.get("rkid", false), rplan: store.get("rplan", false), picksHidden: store.get("picksHidden", false), rstate: store.get("rstate", "all"), rfav: store.get("rfav", false), rcats: setOf("rcats"), rq: "",
  // links between the two sides
  sel: new Set(), selMode: store.get("selmode", "any"), openUid: null,
};
const persist = {
  layout: () => store.set("layout", ui.layout), linked: () => store.set("linked", ui.linked),
  pview: () => { store.set("pgroup", ui.pgroup); store.set("psort", ui.psort); store.set("pstatus", [...ui.pstatus]); store.set("pflags", [...ui.pflags]); store.set("psections", [...ui.psections]); },
  rview: () => { store.set("rsort", ui.rsort); store.set("rkind", ui.rkind); store.set("rkid", ui.rkid); store.set("rplan", ui.rplan); store.set("picksHidden", ui.picksHidden); store.set("rstate", ui.rstate); store.set("rfav", ui.rfav); store.set("rcats", [...ui.rcats]); store.set("selmode", ui.selMode); },
};
const toggle = (set, v) => (set.has(v) ? set.delete(v) : set.add(v));
const effLayout = () => (ui.layout === "split" && !wide() ? "recipes" : ui.layout);

// Small inline icons (currentColor, so they follow the theme).
const ICON_RIBBON = '<svg class="svg-ribbon" viewBox="0 0 14 20" aria-hidden="true"><path d="M1.5 0.75h11v17.5L7 13.6 1.5 18.25z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
const _CUP = '<rect x="3.5" y="4.5" width="14.5" height="14.5" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M10.75 4.5V19M3.5 8.4h14.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><circle cx="8.8" cy="13.4" r="1" fill="currentColor"/><circle cx="12.7" cy="13.4" r="1" fill="currentColor"/><path d="M6 19v2.2M15.5 19v2.2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>';
const ICON_CUPBOARD_ADD = '<svg class="svg-cupboard" viewBox="0 0 24 24" aria-hidden="true">' + _CUP + '<circle class="bfill" cx="18.6" cy="5.4" r="4.8" stroke="currentColor" stroke-width="1.5"/><path d="M18.6 3.1v4.6M16.3 5.4h4.6" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';
const ICON_CUPBOARD_DONE = '<svg class="svg-cupboard" viewBox="0 0 24 24" aria-hidden="true">' + _CUP + '<circle class="bfill" cx="18.6" cy="5.4" r="4.8" stroke="currentColor" stroke-width="1.5"/><path d="M16.2 5.5l1.7 1.7 3.1-3.7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const _CART = '<path d="M2.5 3.5h3l2.2 11h10.6l2-8H6.3" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="9.5" cy="19.5" r="1.7" fill="currentColor"/><circle cx="17" cy="19.5" r="1.7" fill="currentColor"/>';
const ICON_CART = '<svg class="svg-cart" viewBox="0 0 24 24" aria-hidden="true">' + _CART + '</svg>';
const ICON_CART_ADD = '<svg class="svg-cart" viewBox="0 0 24 24" aria-hidden="true">' + _CART + '<path d="M13.4 7.7v5.6M10.6 10.5h5.6" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>';
const ICON_CART_DONE = '<svg class="svg-cart" viewBox="0 0 24 24" aria-hidden="true">' + _CART + '<path d="M10.5 10.6l2.2 2.2 3.9-4.5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>';
