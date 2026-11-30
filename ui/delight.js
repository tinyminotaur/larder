"use strict";
// Larder UI: the delightful bits. Icon-collage placeholders, Tonight picks, "one ingredient away", fridge roulette,
// the shopping-trip celebration, section health rings, streaks. All computed from data already in the page.

const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const hash = (s) => [...String(s)].reduce((h, ch) => (h * 31 + ch.charCodeAt(0)) >>> 0, 7);

// ── placeholders: a little collage of the recipe's own ingredients ──────────
function collageIcons(card, n = 4) {
  const out = [];
  for (const id of card.ing_ids) {
    const p = P.get(id);
    if (p && p.icon && p.icon !== "package" && !out.includes(p.icon)) out.push(p.icon);
    if (out.length >= n) break;
  }
  return out;
}
function placeholderHTML(card, big) {
  const icons = collageIcons(card, big ? 4 : 4), hue = hash(card.name) % 360;
  if (!icons.length) return `<div class="noimg">${esc(card.name[0] || "?")}</div>`;
  return `<div class="collage n${icons.length}" style="--h:${hue}">${icons.map((i, k) => `<img class="ci c${k}" src="icons/${esc(i)}.svg" alt="" loading="lazy">`).join("")}</div>`;
}

// ── star ratings from Paprika ────────────────────────────────────────────────
const starsHTML = (r) => (r > 0 ? `<span class="stars" title="Your Paprika rating: ${r} of 5">${"★".repeat(r)}<span class="dim">${"★".repeat(5 - r)}</span></span>` : "");
const madeText = (c) => (c.last_made ? `made ${ago(c.last_made)}` : "");

// ── health ring for a group of pantry items ─────────────────────────────────
function ringHTML(list) {
  const known = list.filter((p) => p.status !== "unknown");
  if (!known.length) return "";
  const ok = known.filter((p) => p.status === "have" || p.status === "low").length, pct = Math.round((ok / known.length) * 100);
  const C = 2 * Math.PI * 7, col = pct >= 70 ? "var(--ready)" : pct >= 40 ? "var(--almost)" : "var(--out)";
  return `<svg class="ring" viewBox="0 0 18 18" role="img" aria-label="${pct}% in stock"><title>${pct}% in stock</title><circle cx="9" cy="9" r="7" class="rbg"/><circle cx="9" cy="9" r="7" class="rfg" style="stroke:${col}" stroke-dasharray="${(C * pct) / 100} ${C}"/></svg>`;
}

// ── one ingredient away ─────────────────────────────────────────────────────
function oneAway() {
  const by = new Map();
  for (const c of S.cards) {
    if (c.missing.length !== 1 || c.missing[0].on_list) continue;
    const m = c.missing[0];
    if (!by.has(m.id)) by.set(m.id, { m, recipes: [] });
    by.get(m.id).recipes.push(c);
  }
  return [...by.values()].filter((x) => x.recipes.length >= 2).sort((a, b) => b.recipes.length - a.recipes.length);
}

// ── tonight picks ───────────────────────────────────────────────────────────
function tonightPicks() {
  const now = Date.now() / 1000, hour = new Date().getHours(), shelf = S.settings.shelf_days || {};
  const scored = [];
  for (const c of S.cards) {
    if (c.state === "far" || c.categories.some((x) => /condiment|sauce|seasoning|spice/i.test(x))) continue;   // a seasoning mix is not dinner
    let score = { ready: 100, almost: 60 - 10 * c.missing.length, shopping: 30 }[c.state] ?? 0;
    const why = [];
    // use it up: ingredients you have that are closest to their freshness check
    let urgent = null, urg = 0;
    for (const id of c.ing_ids) {
      const p = P.get(id), days = p && shelf[p.category];
      if (!p || !days || !(p.status === "have" || p.status === "low") || !p.updated) continue;
      const f = (now - p.updated) / (days * 86400);
      if (f > urg) { urg = f; urgent = p; }
    }
    if (urgent && urg > 0.5) { score += 30 * Math.min(1, urg); why.push(`uses your ${urgent.name} before it turns`); }
    if (c.last_made) {
      const d = (now - c.last_made) / 86400;
      if (d < 5) score -= 40;
      else if (d > 21) { score += 10; why.push(`haven't made it in ${Math.round(d / 7)} weeks`); }
    } else score += 4;
    score += 3 * (c.rating || 0) + (c.favorite ? 5 : 0);
    const cats = c.categories.map((x) => x.toLowerCase());
    if (hour < 11 && cats.includes("breakfast")) { score += 15; why.push("good for breakfast"); }
    if (hour >= 15 && cats.includes("dinner")) score += 10;
    if (hour >= 15) score += c.kind === "cook" ? 20 : -15;               // evenings: meals over baking
    if ((c.rating || 0) >= 4) why.push(`rated ${c.rating}★`);
    const lead = c.state === "ready" ? (c.swaps.some((s) => s.quality !== "same") ? "Ready with a swap" : "Ready now")
      : c.state === "almost" ? `Just need ${c.missing.map((m) => m.name).join(" + ")}` : "Everything's on your list";
    scored.push({ c, score, reason: [lead, ...why].slice(0, 2).join(" · ") });
  }
  scored.sort((a, b) => b.score - a.score);
  const out = [];
  for (const s of scored) {                                             // variety: at most one baked good
    if (s.c.kind === "bake" && out.some((o) => o.c.kind === "bake")) continue;
    out.push(s); if (out.length === 3) break;
  }
  return out;
}
function picksHTML() {
  if (ui.picksHidden || ui.rq || (ui.linked && ui.sel.size) || ui.rstate !== "all" || !S.cards.length) return "";
  const picks = tonightPicks(), away = oneAway()[0];
  if (!picks.length && !away) return "";
  const hour = new Date().getHours(), when = hour < 11 ? "This morning" : hour < 16 ? "Today" : "Tonight";
  const tile = ({ c, reason }) => `<button class="pick ${c.state}" data-uid="${esc(c.uid)}"><span class="pth">${c.photo ? `<img src="photos/${esc(c.photo)}" alt="" loading="lazy">` : placeholderHTML(c)}</span>
    <span class="ptx"><b>${esc(c.name)}</b><small>${esc(reason)}</small></span></button>`;
  const awayTile = away ? `<div class="pick away"><span class="pth">${ico(away.m.icon, "ico lg")}</span><span class="ptx"><b>One ${esc(away.m.name)} away</b>
    <small>from ${away.recipes.length} more recipes: ${away.recipes.slice(0, 2).map((r) => esc(r.name)).join(", ")}${away.recipes.length > 2 ? "…" : ""}</small>
    <button class="btn mini primary" data-add-ing="${away.m.id}">Add ${esc(away.m.name)} to list</button></span></div>` : "";
  return `<section class="picks"><div class="phead"><h3>${when}</h3><button class="link" data-hide-picks>Hide</button></div><div class="prow">${picks.map(tile).join("")}${awayTile}</div></section>`;
}
function streakHTML() {
  const k = S.cooking || {};
  if (k.this_week) return `<span class="streak" title="Recipes you marked Made it this week (best week: ${k.best_week})">🔥 ${k.this_week} cooked this week</span>`;
  if (k.total) return `<span class="streak quiet" title="Use Made it on a recipe to start this week's streak">🍳 ${k.total} cooked so far</span>`;
  return "";
}

// ── fridge roulette ─────────────────────────────────────────────────────────
async function roulette() {
  const pool = S.cards.filter((c) => c.state === "ready").length ? S.cards.filter((c) => c.state === "ready") : S.cards.filter((c) => c.state === "almost");
  if (!pool.length) return toast("Nothing's close enough to cook. Try “one ingredient away” above.", 4000);
  const pick = pool[Math.floor(Math.random() * pool.length)];
  track("roulette", pick.uid);
  if (reduceMotion()) return openRecipe(pick.uid);
  const el = $("#spin"); el.hidden = false;
  let i = 0;
  await new Promise((res) => {
    const tick = () => {
      const c = i < 12 ? pool[(hash(i + pick.uid) + i) % pool.length] : pick;
      el.innerHTML = `<div class="spincard"><div class="sph">${c.photo ? `<img src="photos/${esc(c.photo)}" alt="">` : placeholderHTML(c, true)}</div><b>${esc(c.name)}</b>${i >= 12 ? '<small>Tonight it is.</small>' : ""}</div>`;
      i++;
      if (i <= 12) setTimeout(tick, 40 + i * 12); else setTimeout(res, 700);
    };
    tick();
  });
  el.hidden = true;
  openRecipe(pick.uid);
}

// ── shopping-trip celebration ───────────────────────────────────────────────
function maybeCelebrate() {
  const u = S.unlocked;
  if (!u || !u.at) return;
  const cards = u.recipes.map((id) => C.get(id)).filter(Boolean);
  S.unlocked = null;
  api("unlocked/seen", {}).catch(() => {});
  if (!cards.length) return;
  const el = $("#celebrate");
  el.innerHTML = `<div class="cbox"><div class="cbig">🎉</div><h2>${u.source === "got_it" ? "That unlocked" : "Your shopping trip unlocked"} ${plural(cards.length, "recipe")}</h2>
    ${u.items?.length ? `<p class="qsub">Thanks to ${u.items.slice(0, 5).map(esc).join(", ")}${u.items.length > 5 ? "…" : ""}</p>` : ""}
    <div class="crow2">${cards.slice(0, 6).map((c) => `<button class="pick ready" data-uid="${esc(c.uid)}" data-close-celebrate><span class="pth">${c.photo ? `<img src="photos/${esc(c.photo)}" alt="">` : placeholderHTML(c)}</span><span class="ptx"><b>${esc(c.name)}</b><small>Ready now</small></span></button>`).join("")}</div>
    <button class="btn primary" data-close-celebrate>Nice</button></div>`;
  el.hidden = false;
  if (!reduceMotion()) {
    const icons = (u.items || []).map((n) => P.get(byName.get(n.toLowerCase()))?.icon).filter(Boolean);
    const rain = icons.length ? icons : ["red-apple", "carrot", "lemon", "bread"];
    for (let k = 0; k < 26; k++) {
      const img = document.createElement("img");
      img.src = `icons/${rain[k % rain.length]}.svg`; img.className = "confetti";
      img.style.left = Math.random() * 100 + "vw"; img.style.animationDelay = Math.random() * 0.8 + "s"; img.style.setProperty("--r", (Math.random() * 720 - 360) + "deg");
      el.append(img);
    }
  }
  track("celebrate", cards.length);
}
