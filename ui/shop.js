"use strict";
// Larder UI, part 4: the shopping-list drawer. Drafts live in Larder until you send them; Todoist items are shown read-only.

function shopGroups(list) {
  const m = new Map();
  list.forEach((d) => { if (!m.has(d.category)) m.set(d.category, []); m.get(d.category).push(d); });
  return [...S.categories, ...[...m.keys()].filter((k) => !S.categories.includes(k))].filter((k) => m.has(k)).map((k) => [k, m.get(k)]);
}
// How long drafts have been waiting decides how loud Larder gets about them.
const AGING_H = 4, STALE_H = 24, URGENT_H = 48;
function hoursSince(ts) { return (Date.now() / 1000 - ts) / 3600; }
function ageText(h) { return h < 1 ? `${Math.max(1, Math.round(h * 60))}m` : h < 24 ? `${Math.round(h)}h` : `${Math.round(h / 24)}d`; }
function listHealth() {
  const d = S.shop.drafts;
  if (!d.length) return { n: 0, level: "none", oldestH: 0 };
  const oldestH = Math.max(...d.map((x) => hoursSince(x.added_at)));
  return { n: d.length, oldestH, level: oldestH >= URGENT_H ? "urgent" : oldestH >= STALE_H ? "stale" : oldestH >= AGING_H ? "aging" : "fresh" };
}
function renderShop() {
  const { drafts, todoist } = S.shop, h = listHealth();
  const nD = drafts.length, nT = todoist.length;
  const btn = $("#listBtn"), badge = $("#listCount");
  if (!$("#headCart").firstChild) $("#headCart").innerHTML = ICON_CART;
  badge.hidden = !nD; badge.textContent = nD;                // red number on the cart: unsent items
  btn.className = `listbtn ${nD ? "has lvl-" + h.level : ""}`;
  btn.title = nD ? `${plural(nD, "item")} on your list NOT sent to Todoist yet (oldest ${ageText(h.oldestH)})` : nT ? `${plural(nT, "item")} in Todoist` : "Shopping list";
  btn.setAttribute("aria-label", btn.title);
  document.title = nD ? `(${nD}) Larder` : "Larder";
  // the persistent bar appears once drafts are stale, and gets angrier. It cannot be dismissed, only resolved.
  const bar = $("#sendBar");
  bar.hidden = !(h.level === "stale" || h.level === "urgent");
  if (!bar.hidden) {
    bar.className = `sendbar ${h.level}`;
    bar.innerHTML = `<span><b>${plural(nD, "item")}</b> on your list ${nD === 1 ? "hasn't" : "haven't"} been sent to Todoist. The oldest has been waiting ${ageText(h.oldestH)}.</span><button class="btn mini primary" data-open-list>Review &amp; send</button>`;
  }
  const d = $("#drawer");
  if (d.hidden) return;
  const group = (list, row) => shopGroups(list).map(([c, items]) => `<h4>${ico(CAT_ICON[c], "ico sm")}${esc(c)}</h4><ul class="shoplist">${items.map(row).join("")}</ul>`).join("");
  d.innerHTML = `<div class="dhead"><h2>Shopping list</h2><button class="x" data-close-drawer title="Close">✕</button></div>
    <form id="shopAdd" class="add"><input name="name" list="ingNames" placeholder="Add an item…" autocomplete="off"><button class="btn primary">Add</button></form>
    <p class="hint">Items wait here until you send them. Nothing goes to Todoist by itself.</p>
    <section><div class="shead"><h3>Not sent yet <span class="gn">${nD}</span></h3>${nD ? `<button class="btn primary mini" data-shop-send>Send ${nD} to Todoist…</button>` : ""}</div>
      ${nD ? group(drafts, (x) => { const ah = hoursSince(x.added_at); return `<li>${ico(x.icon, "ico md")}<div class="t"><b>${esc(x.name)}</b><small>${x.note ? esc(x.note) + " · " : ""}<span class="age ${ah >= URGENT_H ? "urgent" : ah >= STALE_H ? "stale" : ""}">waiting ${ageText(ah)}</span></small></div>
        ${x.ingredient_id != null ? `<button class="got" data-shop-got="${x.id}" title="I bought it: mark in stock and remove">✓ Got it</button>` : ""}<button class="x" data-shop-remove="${x.id}" title="Remove">✕</button></li>`; })
        : `<p class="hint">Nothing waiting. Use the 🛒 on a pantry item, or “Add missing” on a recipe.</p>`}</section>
    <section><div class="shead"><h3>In Todoist <span class="gn">${nT}</span></h3></div>
      ${nT ? group(todoist, (x) => `<li class="ro">${ico(x.icon, "ico md")}<div class="t"><b>${esc(x.name)}</b></div></li>`) + `<p class="hint">Check items off in Todoist when you buy them and they restock here.</p>` : `<p class="hint">Nothing from Larder is waiting in Todoist.</p>`}</section>`;
}
function openDrawer() { const d = $("#drawer"); d.hidden = false; $("#drawerScrim").hidden = false; renderShop(); track("open_list"); }
function closeDrawer() { $("#drawer").hidden = true; $("#drawerScrim").hidden = true; }

async function sendDrafts() {
  const n = S.shop.drafts.length; if (!n) return;
  const ok = await confirmDialog(`Send ${plural(n, "item")} to Todoist?`,
    `<p>These will be added as tasks to your grocery list in Todoist. Larder can't take them back out once they're there.</p><ul class="cl">${S.shop.drafts.map((x) => `<li>${esc(x.name)}</li>`).join("")}</ul>`, `Send ${n}`);
  if (!ok) return;
  try { const r = await api("shop/send", {}); toast(`Sent ${plural(r.sent.length, "item")} to Todoist`, 4000); } catch (e) { toast(e.message, 6000); }
  await load();
}
async function addShopText(name) {
  name = name.trim(); if (!name) return;
  const id = byName.get(name.toLowerCase());
  try { const r = await api("shop/add", id ? { ingredient_id: id } : { name }); toast(r.added.length ? `Added (not sent to Todoist yet): ${r.added.join(", ")}` : "Already on your list", 3500); }
  catch (e) { toast(e.message, 6000); }
  await load();
}
async function removeDraft(id) {
  const x = S.shop.drafts.find((d) => d.id === id); if (!x) return;
  await api("shop/remove", { id });
  toast(`Removed ${x.name}`, 5000, async () => { await api("shop/add", x.ingredient_id != null ? { ingredient_id: x.ingredient_id } : { name: x.name }); load(); });
  await load();
}
async function gotDraft(id) {
  const x = S.shop.drafts.find((d) => d.id === id); if (!x) return;
  const prev = x.ingredient_id != null ? P.get(x.ingredient_id)?.status : null;
  await api("shop/got", { id });
  toast(`${x.name} marked in stock`, 5000, async () => { if (x.ingredient_id != null) { await api("shop/add", { ingredient_id: x.ingredient_id }); if (prev) await api("ingredient/" + x.ingredient_id, { status: prev }); load(); } });
  await load();
}

async function createCheckTask() {
  const chk = S.pantry.filter((p) => p.status === "check"), done = new Set(S.check_task?.ids || []);
  const fresh = chk.filter((p) => !done.has(p.id)).sort((a, b) => S.categories.indexOf(a.category) - S.categories.indexOf(b.category) || a.name.localeCompare(b.name));
  if (!chk.length) return toast("Nothing is marked Check right now");
  if (!fresh.length) return toast("Today's Todoist task already has all of these");
  const existing = (S.check_task?.n || 0) > 0;
  const ok = await confirmDialog(existing ? "Add to today's check task?" : "Create a Todoist task?",
    `<p>${existing ? `Adds ${plural(fresh.length, "new subtask")} to today's task` : `Creates the task <b>check pantry for items</b>, due <b>today</b>, in your Todoist Inbox, with ${plural(fresh.length, "subtask")}`}. Larder can't take them back out once they're there.</p>
     <ul class="cl">${fresh.map((p) => `<li>${esc(p.name)}</li>`).join("")}</ul>`, existing ? `Add ${fresh.length}` : "Create task");
  if (!ok) return;
  try {
    const r = await api("check-task", {});
    toast(r.created ? `Created “check pantry for items” with ${plural(r.added.length, "subtask")}` : `Added ${plural(r.added.length, "item")} to today's task`, 5000);
  } catch (e) { toast(e.message, 6000); }
  await load();
}
