// Larder service worker. Network first, always: a deploy is visible on the next load, never hidden behind a cache.
// The cache is only a fallback for when the network is gone (a store with no signal), so you still see your last pantry.
const CACHE = "larder-v1";
self.addEventListener("install", (e) => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET" || new URL(req.url).origin !== location.origin) return;
  e.respondWith((async () => {
    try {
      const res = await fetch(req);
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req, copy)); }
      return res;
    } catch (err) {
      const hit = await caches.match(req, { ignoreSearch: true }) || (req.mode === "navigate" ? await caches.match(new URL("./", self.registration.scope).href) : null);
      if (!hit) throw err;
      const h = new Headers(hit.headers); h.set("X-Larder-Offline", "1");
      return new Response(await hit.blob(), { status: hit.status, headers: h });
    }
  })());
});
