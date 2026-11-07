"use strict";
// Encore service worker.
//  - Keeps the app itself available offline (cached copy first, refreshed in the background).
//  - Serves songs saved to this device from Cache Storage, including the byte-range
//    requests audio players make when seeking.
//  - Remembers album/artist/playlist pages, your own lists (playlists, likes, history) and cover art so browsing works offline.
const VERSION = "0.2.192";   // must match APP_VERSION in app.js / server/app.py
const SHELL = `en-shell-${VERSION}`;
const AUDIO = "en-audio";   // device-saved songs (never expired automatically)
const DATA = "en-data";     // last-seen pages + cover art (cleared on sign-out)
const SHELL_FILES = ["/", "/app.js", "/style.css", "/shared/theme.js", "/shared/passkey.js", "/shared/cast.js", "/shared/screens.js", "/shared/links.js", "/shared/core.js", "/shared/account.js", "/shared/admin.js", "/shared/textlock.js", "/shared/pinlock.js", "/shared/admin.css", "/logo.svg",
  "/manifest.webmanifest", "/icon-192.png", "/icon-512.png", "/icon-maskable.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(SHELL_FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith("en-shell-") && k !== SHELL) await caches.delete(k);
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  const p = url.pathname;
  if (p.startsWith("/api/stream/")) return e.respondWith(audio(req));
  if (p === "/api/img") return e.respondWith(cacheFirst(req, DATA));
  if (/^\/api\/(album|artist|playlist)\//.test(p)) return e.respondWith(networkFirst(req, DATA, 4000));
  // your own lists, so they open offline too (as this device last saw them)
  if (/^\/api\/(playlists(\/\d+)?|likes|likes\/ids|history|server-library\/ids|follows|albums\/saved)$/.test(p)) return e.respondWith(networkFirst(req, DATA, 4000));
  if (p.startsWith("/api/") || p === "/healthz") return; // live-only endpoints
  if (req.mode === "navigate") return e.respondWith(staleWhileRevalidate(new Request("/"), SHELL, e));
  return e.respondWith(staleWhileRevalidate(req, SHELL, e));
});

// Ask the server, but if it hasn't answered within `wait` ms and we have a saved copy,
// use that. (Behind a VPN, airplane mode makes requests hang rather than fail.)
async function networkFirst(req, cacheName, wait) {
  const cache = await caches.open(cacheName);
  const net = fetch(req).then((res) => {
    if (res.ok) cache.put(req, res.clone()).catch(() => {});
    return res;
  });
  net.catch(() => {});
  const hit = await cache.match(req);
  const preferCache = !!req.headers.get("X-Prefer-Cache");
  if (!hit) {
    if (!preferCache) return net;
    const res = await Promise.race([net.catch(() => null), new Promise((r) => setTimeout(() => r(null), 2500))]);
    return res || new Response(JSON.stringify({ error: "Not saved on this device" }),
      { status: 504, headers: { "Content-Type": "application/json", "X-Offline": "1" } });
  }
  if (preferCache) wait = 150;
  const timer = new Promise((resolve) => setTimeout(() => resolve(null), wait));
  try {
    const res = await Promise.race([net, timer]);
    if (res) return res;
  } catch { /* network error: fall through to the saved copy */ }
  const h = new Headers(hit.headers);
  h.set("X-Offline", "1");
  return new Response(hit.body, { status: hit.status, statusText: hit.statusText, headers: h });
}

async function staleWhileRevalidate(req, cacheName, event) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(req, { ignoreSearch: true });
  const update = fetch(req).then((res) => { if (res.ok) cache.put(req, res.clone()).catch(() => {}); return res; });
  if (hit) { event.waitUntil(update.catch(() => {})); return hit; }
  return update;
}

async function cacheFirst(req, cacheName) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok) cache.put(req, res.clone()).catch(() => {});
  return res;
}

async function audio(req) {
  const cache = await caches.open(AUDIO);
  const hit = await cache.match(req.url, { ignoreSearch: true, ignoreVary: true });
  if (!hit) return fetch(req);
  return rangeFrom(hit, req.headers.get("Range"));
}

// Build a 206 Partial Content response from a fully cached file.
async function rangeFrom(res, range) {
  const blob = await res.blob();
  const type = res.headers.get("Content-Type") || "audio/webm";
  const size = blob.size;
  const m = range && /^bytes=(\d*)-(\d*)$/.exec(range.trim());
  if (!m || (!m[1] && !m[2])) {
    return new Response(blob, { status: 200, headers: { "Content-Type": type, "Content-Length": String(size), "Accept-Ranges": "bytes" } });
  }
  let start, end;
  if (m[1]) { start = +m[1]; end = m[2] ? Math.min(+m[2], size - 1) : size - 1; }
  else { start = Math.max(0, size - +m[2]); end = size - 1; }
  if (start >= size || start > end) {
    return new Response(null, { status: 416, headers: { "Content-Range": `bytes */${size}` } });
  }
  return new Response(blob.slice(start, end + 1, type), {
    status: 206,
    headers: { "Content-Type": type, "Content-Length": String(end - start + 1),
      "Content-Range": `bytes ${start}-${end}/${size}`, "Accept-Ranges": "bytes" },
  });
}
