"use strict";
// Encore TV service worker (its own site: encore-tv). Adapted from Encore's web/sw.js:
//  - keeps today's page's files (cached copy first, refreshed in the background); since the switch to the new look
//    (docs/new-look-switch-plan.md §B3) it no longer answers a page load: before it, every load of the site got today's
//    page from here, so a browser would have kept showing it at / (and at /classic/ too)
//  - keeps thumbnails it has shown
// Videos are never cached here: they stream through the server.
const VERSION = "0.2.453";   // must match APP_VERSION in app.js / server/app.py
const SHELL = `tv-shell-${VERSION}`;
const DATA = "tv-data";
const SHELL_FILES = ["/app.js", "/style.css", "/shared/theme.js", "/shared/passkey.js", "/shared/cast.js", "/shared/screens.js", "/shared/links.js", "/shared/core.js", "/shared/account.js", "/shared/admin.js", "/shared/textlock.js", "/shared/pinlock.js", "/shared/admin.css", "/logo.svg", "/manifest.webmanifest",
  "/icon-192.png", "/icon-512.png", "/icon-maskable.png", "/vendor/shaka-player.compiled.js"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(SHELL_FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith("tv-shell-") && k !== SHELL) await caches.delete(k);
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  const p = url.pathname;
  if (p === "/api/img") return e.respondWith(cacheFirst(req, DATA));
  if (p.startsWith("/api/") || p === "/healthz") return;   // live only (videos, pages, sign-in)
  if (p === "/next" || p.startsWith("/next/")) return;   // the new look (web-tv/next): its own files, hashed, not this page's shell
  if (req.mode === "navigate") return;   // (a page: always the server's, the new look at /, today's at /classic/)
  return e.respondWith(staleWhileRevalidate(req, SHELL, e));
});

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
