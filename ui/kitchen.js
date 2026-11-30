"use strict";
// Larder UI: cook mode (steps, timers, scaling, screen kept awake), this week's plan, and snap to update.

// ── quantities: parse and scale the leading amount of an ingredient line ────
const VULGAR = { "½": 0.5, "⅓": 1 / 3, "⅔": 2 / 3, "¼": 0.25, "¾": 0.75, "⅛": 0.125, "⅜": 0.375, "⅝": 0.625, "⅞": 0.875, "⅕": 0.2 };
const NUM = String.raw`(?:\d+\s+\d+\/\d+|\d+\/\d+|\d+\s*[½⅓⅔¼¾⅛⅜⅝⅞⅕]|\d*\.\d+|\d+|[½⅓⅔¼¾⅛⅜⅝⅞⅕])`;
const QTY_RE = new RegExp(String.raw`^(\s*)(${NUM})(\s*(?:-|–|to)\s*(${NUM}))?`);
function qval(s) {
  s = s.trim();
  let m;
  if ((m = /^(\d+)\s+(\d+)\/(\d+)$/.exec(s))) return +m[1] + m[2] / m[3];
  if ((m = /^(\d+)\/(\d+)$/.exec(s))) return m[1] / m[2];
  if ((m = /^(\d+)\s*([½⅓⅔¼¾⅛⅜⅝⅞⅕])$/.exec(s))) return +m[1] + VULGAR[m[2]];
  if (VULGAR[s] != null) return VULGAR[s];
  return parseFloat(s);
}
function qfmt(x) {
  if (x >= 10) return String(Math.round(x));
  const whole = Math.floor(x + 1e-9), frac = x - whole;
  const opts = [[0, ""], [1 / 8, "⅛"], [1 / 4, "¼"], [1 / 3, "⅓"], [3 / 8, "⅜"], [1 / 2, "½"], [5 / 8, "⅝"], [2 / 3, "⅔"], [3 / 4, "¾"], [7 / 8, "⅞"], [1, ""]];
  let best = opts[0];
  for (const o of opts) if (Math.abs(o[0] - frac) < Math.abs(best[0] - frac)) best = o;
  const w = best[0] === 1 ? whole + 1 : whole;
  return (w ? String(w) : "") + best[1] || "0";
}
function scaleLine(line, f) {
  if (f === 1) return esc(line);
  const m = QTY_RE.exec(line);
  if (!m) return esc(line);
  const a = qfmt(qval(m[2]) * f), b = m[4] ? qfmt(qval(m[4]) * f) : null;
  const rest = esc(line.slice(m[0].length)).replace(/\((\d+(?:\.\d+)?)\s*(g|kg|ml|l|oz|lb|grams?|ounces?)\b/gi,
    (_, n, u) => `(<b class="scaled">${Math.round(parseFloat(n) * f * 10) / 10}${u.length > 2 ? " " : ""}${u}</b>`);
  return `${esc(m[1])}<b class="scaled">${a}${b ? "–" + b : ""}</b>${rest}`;
}

// ── timers parsed from a step ("bake 20 minutes", "simmer 10-15 min", "1 hour") ──
const TIMER_RE = /(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?)\b/gi;
function timersIn(text) {
  const out = [];
  for (const m of String(text).matchAll(TIMER_RE)) {
    const n = parseFloat(m[2] || m[1]), u = m[3].toLowerCase();       // ranges use the upper bound; Larder rings, you check
    const secs = Math.round(n * (u.startsWith("h") ? 3600 : u.startsWith("m") ? 60 : 1));
    if (secs > 0 && secs <= 6 * 3600) out.push({ secs, label: m[0] });
  }
  return out;
}
const timers = [];                                                     // running: {id, label, ends, step}
function startTimer(secs, label, step) {
  const t = { id: Date.now() + Math.random(), label, ends: Date.now() + secs * 1000, step };
  timers.push(t); renderTimers(); track("timer", label);
}
function fmtLeft(ms) { const s = Math.max(0, Math.round(ms / 1000)), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(r).padStart(2, "0"); }
function renderTimers() {
  const el = $("#timers"); if (!el) return;
  el.hidden = !timers.length;
  el.innerHTML = timers.map((t) => { const left = t.ends - Date.now(); return `<button class="timer ${left <= 0 ? "done" : ""}" data-timer="${t.id}" title="Tap to dismiss">⏱ ${esc(t.label)} · <b>${left <= 0 ? "done!" : fmtLeft(left)}</b></button>`; }).join("");
}
function ding() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.35, 0.7].forEach((d) => { const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = 880; o.connect(g); g.connect(ctx.destination); g.gain.setValueAtTime(0.25, ctx.currentTime + d); g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + d + 0.3); o.start(ctx.currentTime + d); o.stop(ctx.currentTime + d + 0.3); });
  } catch {}
  try { navigator.vibrate?.([300, 150, 300]); } catch {}
}
setInterval(() => {
  for (const t of timers) if (!t.rang && t.ends <= Date.now()) { t.rang = true; ding(); toast(`⏱ Timer done: ${t.label}${t.step ? ` (step ${t.step})` : ""}`, 8000); }
  if (timers.length) renderTimers();
}, 1000);

// ── cook mode ───────────────────────────────────────────────────────────────
const CM = { d: null, page: 0, scale: 1, got: new Set(), lock: null };
async function wake(on) {
  try {
    if (on && "wakeLock" in navigator) CM.lock = await navigator.wakeLock.request("screen");
    else if (!on && CM.lock) { await CM.lock.release(); CM.lock = null; }
  } catch {}
}
document.addEventListener("visibilitychange", () => { if (CM.d && !document.hidden) wake(true); });
function cookSteps(d) { return String(d.directions || "").split(/\n+/).map((s) => s.trim().replace(/^\d+[.)]\s*/, "")).filter(Boolean); }
function openCook(d) {
  CM.d = d; CM.page = 0; CM.scale = 1; CM.got = new Set();
  $("#cookmode").hidden = false; document.body.classList.add("noscroll"); wake(true); renderCook(); track("cook_mode", d.uid);
}
function closeCook() { CM.d = null; $("#cookmode").hidden = true; document.body.classList.remove("noscroll"); wake(false); }
function renderCook() {
  const d = CM.d, steps = cookSteps(d), n = steps.length, el = $("#cookmode");
  const serv = parseFloat(d.servings);
  const dots = `<div class="cdots">${[0, ...steps.map((_, i) => i + 1)].map((i) => `<i class="${i === CM.page ? "on" : i < CM.page ? "past" : ""}"></i>`).join("")}</div>`;
  let body;
  if (CM.page === 0) {
    body = `<h3>Ingredients ${serv ? `<span class="cserv">serves ${qfmt(serv * CM.scale)}</span>` : ""}</h3>
      <div class="seg cscale">${[0.5, 1, 1.5, 2, 3].map((f) => `<button data-cscale="${f}" class="${CM.scale === f ? "on" : ""}">×${qfmt(f)}</button>`).join("")}</div>
      <ul class="cing">${d.lines.map((l) => l.header ? `<li class="hdr">${esc(l.line)}</li>`
        : `<li class="${CM.got.has(l.pos) ? "got" : ""}"><button data-cgot="${l.pos}" title="Tap when it's out on the counter">${ico(l.icon, "ico md")}<span>${scaleLine(l.line, CM.scale)}</span>${l.status === "out" || l.status === "unknown" || l.status === "check" ? `<em class="cmiss">${l.swap ? "swap: " + esc(l.swap.using) : "missing?"}</em>` : ""}</button></li>`).join("")}</ul>`;
  } else {
    const s = steps[CM.page - 1];
    const tms = timersIn(s);
    body = `<div class="cstepn">Step ${CM.page} of ${n}</div><p class="cstep">${esc(s)}</p>
      ${tms.length ? `<div class="ctimers">${tms.map((t) => `<button class="btn primary" data-ctimer="${t.secs}" data-clabel="${esc(t.label)}">⏱ Start ${esc(t.label)}</button>`).join("")}</div>` : ""}`;
  }
  el.innerHTML = `<div class="cwrap"><div class="ctop"><b>${esc(d.name)}</b><button class="x" data-cclose title="Close (Esc)">✕</button></div>${dots}
    <div class="cbody" id="cbody">${body}</div>
    <div class="cnav"><button class="btn" data-cnav="-1" ${CM.page ? "" : "disabled"}>← Back</button>
      <button class="btn primary" data-cnav="1">${CM.page === 0 ? "Start cooking →" : CM.page < n ? "Next step →" : "Done 🎉"}</button></div>
    <div id="timers" class="timers" hidden></div></div>`;
  renderTimers();
}
function cookNav(dir) {
  const n = cookSteps(CM.d).length;
  if (dir > 0 && CM.page >= n) { const d = CM.d; closeCook(); toast("Enjoy! Log it with “Made it” when you're done.", 5000); return openRecipe(d.uid, true); }
  CM.page = Math.max(0, Math.min(n, CM.page + dir)); renderCook();
}
function cookKey(e) {
  if (!CM.d) return false;
  if (e.key === "Escape") { closeCook(); return true; }
  if (e.key === "ArrowRight" || e.key === " ") { cookNav(1); return true; }
  if (e.key === "ArrowLeft") { cookNav(-1); return true; }
  if (e.key === "t") { const b = $("[data-ctimer]"); if (b) b.click(); return true; }
  return false;
}
let cx0 = null;
document.addEventListener("touchstart", (e) => { if (CM.d && e.target.closest("#cbody")) cx0 = e.touches[0].clientX; }, { passive: true });
document.addEventListener("touchend", (e) => { if (!CM.d || cx0 == null) return; const dx = e.changedTouches[0].clientX - cx0; cx0 = null; if (Math.abs(dx) > 70) cookNav(dx < 0 ? 1 : -1); });

// ── this week's plan ────────────────────────────────────────────────────────
const inPlan = (uid) => (S.plan || []).includes(uid);
function planNeeds() {
  const need = new Map();
  for (const uid of S.plan || []) {
    const c = C.get(uid); if (!c) continue;
    for (const m of c.missing) if (!m.on_list) { if (!need.has(m.id)) need.set(m.id, { m, recipes: [] }); need.get(m.id).recipes.push(c.name); }
  }
  return [...need.values()];
}
function planBarHTML() {
  if (!ui.rplan) return "";
  const n = (S.plan || []).length;
  if (!n) return `<div class="planbar"><b>📅 This week</b><span>Nothing planned yet. Open a recipe and tap “Add to this week”.</span></div>`;
  const needs = planNeeds(), listed = (S.plan || []).flatMap((u) => C.get(u)?.missing.filter((m) => m.on_list).map((m) => m.name) || []);
  return `<div class="planbar"><b>📅 This week · ${plural(n, "recipe")}</b>
    <span>${needs.length ? `Missing ${plural(needs.length, "thing")}: ${needs.slice(0, 6).map((x) => esc(x.m.name) + (x.recipes.length > 1 ? ` ×${x.recipes.length}` : "")).join(", ")}${needs.length > 6 ? "…" : ""}` : "Everything for the week is in stock or on your list."}${listed.length ? ` · ${listed.length} already on your list` : ""}</span>
    <span class="nbtns">${needs.length ? `<button class="btn mini primary" data-plan-shop>Add ${needs.length} to list…</button>` : ""}<button class="btn mini" data-plan-clear>Clear week</button></span></div>`;
}
async function planShop() {
  const needs = planNeeds(); if (!needs.length) return;
  const ok = await confirmDialog(`Add ${plural(needs.length, "item")} to your list?`,
    `<p>Everything this week's recipes are missing goes onto your Larder list as drafts. Nothing goes to Todoist until you send it.</p>
     <ul class="cl">${needs.map((x) => `<li>${esc(x.m.name)} <small class="gn">(${x.recipes.map(esc).join(", ")})</small></li>`).join("")}</ul>`, `Add ${needs.length}`);
  if (!ok) return;
  try { const r = await api("plan/shop", {}); toast(`Added ${plural(r.added.length, "item")} to your list (not sent to Todoist yet)`, 5000); } catch (e) { toast(e.message); }
  load();
}

// ── snap to update ──────────────────────────────────────────────────────────
function downscale(file, max = 1600) {
  return new Promise((res, rej) => {
    const img = new Image(), url = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, max / Math.max(img.width, img.height)), cv = document.createElement("canvas");
      cv.width = Math.round(img.width * k); cv.height = Math.round(img.height * k);
      cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height); URL.revokeObjectURL(url);
      res(cv.toDataURL("image/jpeg", 0.82).split(",")[1]);
    };
    img.onerror = () => rej(new Error("Couldn't open that image"));
    img.src = url;
  });
}
const SNAP = { items: [], choice: {}, kind: "" };
async function snapFile(file) {
  if (!file) return;
  toast("Reading your photo…", 30000);
  try {
    const b64 = await downscale(file);
    const r = await api("snap", { image: b64, mime: "image/jpeg" });
    SNAP.items = r.items; SNAP.kind = r.kind;
    SNAP.choice = Object.fromEntries(r.items.map((it, i) => [i, it.ingredient_id && it.confidence !== "low" ? "have" : "skip"]));
    $("#toast").hidden = true;
    if (!r.items.length) return toast("Didn't spot any groceries in that photo. Try a closer, brighter shot.", 5000);
    renderSnap(); $("#snapReview").hidden = false; track("snap", `${r.kind}:${r.items.length}`);
  } catch (e) { toast("Couldn't read the photo: " + e.message, 6000); }
}
function renderSnap() {
  const n = Object.values(SNAP.choice).filter((v) => v !== "skip").length;
  $("#snapReview").innerHTML = `<div class="cbox snapbox"><h2>${SNAP.kind === "receipt" ? "From your receipt" : SNAP.kind === "fridge" ? "In your fridge" : "In your photo"}</h2>
    <p class="qsub">Pick what to update. Nothing changes until you press Apply. The photo was read once and not saved.</p>
    <ul class="snaplist">${SNAP.items.map((it, i) => { const p = it.ingredient_id ? P.get(it.ingredient_id) : null; return `<li>
      ${ico(p?.icon || "package", "ico md")}<div class="t"><b>${esc(it.pantry_name || it.name)}</b><small>${it.pantry_name ? (it.name !== it.pantry_name ? `read as “${esc(it.name)}” · ` : "") + `now ${esc(STATUS_LABEL[it.status] || it.status)}` : "new to your pantry"}${it.confidence === "low" ? " · not sure" : ""}</small></div>
      <span class="seg" data-snapi="${i}">${["have", "low", "skip"].map((s) => `<button data-snapc="${s}" class="${SNAP.choice[i] === s ? "on" : ""}" ${s !== "skip" ? `data-s="${s}"` : ""}>${s === "skip" ? "Skip" : s === "have" ? (it.ingredient_id ? "Have" : "Add") : "Low"}</button>`).join("")}</span></li>`; }).join("")}</ul>
    <div class="qbtns"><button class="btn" data-snap-cancel>Cancel</button><button class="btn primary" data-snap-apply ${n ? "" : "disabled"}>Apply ${n}</button></div></div>`;
}
async function snapApply() {
  const undo = [];
  let n = 0;
  for (const [i, ch] of Object.entries(SNAP.choice)) {
    if (ch === "skip") continue;
    const it = SNAP.items[i];
    try {
      if (it.ingredient_id) { undo.push([it.ingredient_id, P.get(it.ingredient_id)?.status || "unknown"]); await api("ingredient/" + it.ingredient_id, { status: ch }); }
      else await api("ingredient", { name: it.name, status: ch });
      n++;
    } catch {}
  }
  $("#snapReview").hidden = true;
  toast(`Updated ${plural(n, "item")} from your photo`, 8000, undo.length ? async () => { for (const [id, st] of undo) await api("ingredient/" + id, { status: st }); load(); } : null);
  load();
}
