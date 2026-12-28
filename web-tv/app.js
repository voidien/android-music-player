"use strict";
// Encore TV - the video app's page. No build step; shaka-player (vendor/) plays DASH in browsers,
// and inside the Android app the phone's own player plays (NativeEngine below).
// Helpers marked "from web/app.js" are copied from Encore's music page so both behave the same.
const APP_VERSION = "0.3.13";   // must match server/app.py, web/, and sw.js (tools/build_installer.py checks)

// ---------------------------------------------------------------- helpers (from web/app.js)
let popDoc = null;   // the pop-out window's page while the player is in it (Pop): $ looks there too
const { esc, enc, fmtBytes, fmtTime, store, Features, PageErrors } = EncoreCore;
// a link into the new look (the TV home screen's Play Next row while the new look plays in the app's own player): there
if (/^#\/next\//.test(location.hash)) location.replace("/next/#/" + location.hash.slice(7));
const $ = (s, el = document) => el.querySelector(s) || (el === document && popDoc ? popDoc.querySelector(s) : null);
const $$ = (s, el = document) => [...el.querySelectorAll(s), ...(el === document && popDoc ? popDoc.querySelectorAll(s) : [])];

// ------------------------------------------------------------ the pop-out window (computers)
// Chrome and Edge (Document Picture-in-Picture): the whole player, the video with its captions and
// controls, goes into a small window that stays on top of everything; closing it brings it back.
// Other browsers get their own picture-in-picture (only the video, without the page's captions).
const Pop = (() => {
  let win = null;
  const can = () => !!window.documentPictureInPicture && !Player.engine.native;
  const active = () => !!popDoc;
  // the page's look, copied over (again when the captions' style changes)
  function styles() {
    if (!popDoc) return;
    popDoc.head.querySelectorAll("[data-copied]").forEach((n) => n.remove());
    for (const sh of document.styleSheets) {   // the rules themselves: they apply at once, nothing to load
      const c = popDoc.createElement("style"); c.dataset.copied = "1";
      try { c.textContent = [...sh.cssRules].map((r) => r.cssText).join("\n"); } catch { continue; }
      popDoc.head.append(c);
    }
  }
  function back() {   // its sheets and messages go back into the page
    for (const id of ["#sheet-backdrop", "#menu", "#toast"]) { const el = popDoc?.querySelector(id); if (el) document.body.append(el); }
  }
  async function open() {
    const stage = $("#stage"), w0 = stage.getBoundingClientRect().width || 480;
    const width = Math.round(Math.max(320, Math.min(560, w0)));
    const w = await window.documentPictureInPicture.requestWindow({ width, height: Math.round(width * 9 / 16) });
    win = w;
    const d = w.document;
    for (const a of document.documentElement.attributes) d.documentElement.setAttribute(a.name, a.value);
    d.title = Player.current?.title || "Encore TV";
    d.body.className = "pop-body";
    if (document.body.dataset.layout) d.body.dataset.layout = document.body.dataset.layout;
    popDoc = d;
    styles();
    const playing = !Player.engine.paused;
    d.body.append(stage);
    if (playing) Player.engine.play();
    // the keyboard works in the little window too (space, arrows, j/l, Escape...)
    d.addEventListener("keydown", (e) => {
      const ev = new KeyboardEvent("keydown", { key: e.key, code: e.code, shiftKey: e.shiftKey, ctrlKey: e.ctrlKey, metaKey: e.metaKey, altKey: e.altKey, cancelable: true });
      if (e.target.closest?.("input, textarea, select")) return;
      document.dispatchEvent(ev);
      if (ev.defaultPrevented) e.preventDefault();
    });
    w.addEventListener("resize", () => CC.draw());
    w.addEventListener("pagehide", () => {
      const was = !Player.engine.paused;
      back();
      popDoc = null; win = null;
      Player.place();
      if (was) Player.engine.play();
      Controls.tick(); CC.draw();
    });
    Player.place();
    Controls.show();
  }
  function close() { if (win) win.close(); else if (popDoc) { popDoc = null; Player.place(); } }
  const toggle = () => (win ? Promise.resolve(close()) : open());
  return { can, styles, open, close, toggle, host: () => (popDoc && popDoc.body.contains($("#stage")) ? popDoc.body : null), get active() { return active(); } };
})();
const view = $("#view");
// per-profile keys ("tv." so they never mix with the music page's on the same origin)
const ukey = (k) => `tv.u${state.me ? state.me.id : 0}:${k}`;

const ICONS = {
  film: '<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5zm2 .5v2h2V6zm0 4v4h2v-4zm0 6v2h2v-2zm10-10v2h2V6zm0 4v4h2v-4zm0 6v2h2v-2zM10 6v12h4V6z"/>',
  check: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M5 12.5l4.5 4.5L19 7.5"/>',
  blank: "",
  play: '<path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.6-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"/>',
  pause: '<rect x="6.5" y="5" width="4" height="14" rx="1.2"/><rect x="13.5" y="5" width="4" height="14" rx="1.2"/>',
  next: '<rect x="16.4" y="5" width="2.6" height="14" rx="1"/><path d="M5 6.2v11.6a1 1 0 0 0 1.55.83l8.15-5.6a1.2 1.2 0 0 0 0-2.06L6.55 5.37A1 1 0 0 0 5 6.2z"/>',
  home: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M4 11l8-6.5 8 6.5V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="currentColor" stroke-width="2.2"/><path stroke="currentColor" stroke-width="2.4" stroke-linecap="round" d="M15.5 15.5L20 20"/>',
  library: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M5 4v16M9.5 4v16"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M13.5 4.8l3.6-1 3.4 15.8-3.6.9z"/>',
  volume: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
  muted: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M16 9.5l5 5M21 9.5l-5 5"/>',
  full: '<path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  unfull: '<path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
  pip: '<rect x="3" y="5" width="18" height="14" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><rect x="12" y="11" width="7" height="6" rx="1"/>',
  prevch: '<rect x="5" y="5" width="2.6" height="14" rx="1"/><path d="M19 6.2v11.6a1 1 0 0 1-1.55.83l-8.15-5.6a1.2 1.2 0 0 1 0-2.06l8.15-5.6A1 1 0 0 1 19 6.2z"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path fill="none" stroke="currentColor" stroke-width="2" d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
  clock: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="2"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M12 7.5V12l3 2"/>',
  user: '<circle cx="12" cy="8.5" r="4" fill="none" stroke="currentColor" stroke-width="2"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M4.5 20a7.5 7.5 0 0 1 15 0"/>',
  up: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M6 15l6-6 6 6"/>',
  rec: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="12" cy="12" r="4.2"/>',
  cast: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M3 17a4 4 0 0 1 4 4M3 13a8 8 0 0 1 8 8M3 9a12 12 0 0 1 12 12"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M6 5h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1h-3"/>',
  gear: '<path d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.49.49 0 0 0-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54a.48.48 0 0 0-.48-.41h-3.84a.47.47 0 0 0-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96a.48.48 0 0 0-.59.22L2.74 8.87a.47.47 0 0 0 .12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32a.48.48 0 0 0-.12-.61zM12 15.6a3.6 3.6 0 1 1 0-7.2 3.6 3.6 0 0 1 0 7.2z"/>',  // Material Design "settings" (Apache-2.0)
  theater: '<rect x="2.5" y="6.5" width="19" height="11" rx="1.5" fill="none" stroke="currentColor" stroke-width="2"/>',
  theaterOff: '<rect x="5.5" y="7.5" width="13" height="9" rx="1.5" fill="none" stroke="currentColor" stroke-width="2"/>',
  close: '<path stroke="currentColor" stroke-width="2.2" stroke-linecap="round" d="M6 6l12 12M18 6L6 18"/>',
  shuffle: '<path d="M10.59 9.17L5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41l-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z"/>',
  repeat: '<path d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4z"/>',
  repeatOne: '<path d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4zm-4-2V9h-1l-2 1v1h1.5v4H13z"/>',
  headphones: '<path d="M12 3a9 9 0 0 0-9 9v7c0 1.1.9 2 2 2h4v-8H5v-1a7 7 0 0 1 14 0v1h-4v8h4c1.1 0 2-.9 2-2v-7a9 9 0 0 0-9-9z"/>',
  chapters: '<path d="M3 13h2v-2H3v2zm0 4h2v-2H3v2zm0-8h2V7H3v2zm4 4h14v-2H7v2zm0 4h14v-2H7v2zM7 7v2h14V7H7z"/>',
  info: '<path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z"/>',
  comments: '<path d="M20 2H4c-1.1 0-1.99.9-1.99 2L2 22l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zM6 9h12v2H6V9zm8 5H6v-2h8v2zm4-6H6V6h12v2z"/>',
  queue: '<path d="M4 6H2v14c0 1.1.9 2 2 2h14v-2H4V6zm16-4H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-8 12.5v-9l6 4.5-6 4.5z"/>',
  cc: '<path d="M19 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h14c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm-8 7H9.5v-.5h-2v3h2V13H11v1c0 .55-.45 1-1 1H7c-.55 0-1-.45-1-1v-4c0-.55.45-1 1-1h3c.55 0 1 .45 1 1v1zm7 0h-1.5v-.5h-2v3h2V13H18v1c0 .55-.45 1-1 1h-3c-.55 0-1-.45-1-1v-4c0-.55.45-1 1-1h3c.55 0 1 .45 1 1v1z"/>',
  share: '<circle cx="18" cy="5" r="2.6"/><circle cx="6" cy="12" r="2.6"/><circle cx="18" cy="19" r="2.6"/><path fill="none" stroke="currentColor" stroke-width="2" d="M8.3 10.8l7.4-4.3M8.3 13.2l7.4 4.3"/>',
  more: '<circle cx="12" cy="5.5" r="1.9"/><circle cx="12" cy="12" r="1.9"/><circle cx="12" cy="18.5" r="1.9"/>',
  grip: '<circle cx="9" cy="6" r="1.6"/><circle cx="15" cy="6" r="1.6"/><circle cx="9" cy="12" r="1.6"/><circle cx="15" cy="12" r="1.6"/><circle cx="9" cy="18" r="1.6"/><circle cx="15" cy="18" r="1.6"/>',
  down: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M6 9l6 6 6-6"/>',
  toTop: '<path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 20V8M6 14l6-6 6 6M5 4h14"/>',
  left: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M15 6l-6 6 6 6"/>',
  right: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M9 6l6 6-6 6"/>',
  heart: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M12 20s-7.5-4.6-7.5-10.1A4.4 4.4 0 0 1 12 7.3a4.4 4.4 0 0 1 7.5 2.6C19.5 15.4 12 20 12 20z"/>',
  heartOn: '<path d="M12 20s-7.5-4.6-7.5-10.1A4.4 4.4 0 0 1 12 7.3a4.4 4.4 0 0 1 7.5 2.6C19.5 15.4 12 20 12 20z"/>',
  plList: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M4 6h11M4 11h11M4 16h7"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M18 13v7M14.5 16.5h7"/>',
  chart: '<path d="M5 9.2h3V19H5zM10.6 5h2.8v14h-2.8zm5.6 8H19v6h-2.8z"/>',
  history: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M4 12a8 8 0 1 0 2.4-5.7M4 4.5v3.8h3.8M12 8v4.5l3 2"/>',
  trash: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>',
  bell: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5a2 2 0 0 0 4 0"/>',
  star: '<path d="M12 3.2l2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 17l-5.4 2.9 1.1-6.1-4.5-4.2 6.1-.8z"/>',
  plus: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" d="M12 5v14M5 12h14"/>',
  aspect: '<path d="M19 12h-2v3h-3v2h5v-5zM7 9h3V7H5v5h2V9zm14-6H3c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h18c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 16.01H3V4.99h18v14.02z"/>',
  eq: '<path d="M7 18h2V6H7v12zm4 4h2V2h-2v20zm-8-8h2v-4H3v4zm12 4h2V6h-2v12zm4-8v4h2v-4h-2z"/>',
  calendar: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M4.5 6.5h15v13h-15zM4.5 10.5h15M8.5 4v4M15.5 4v4"/>',
  anime: '<circle cx="12" cy="6.4" r="3.1"/><circle cx="17.4" cy="10.3" r="3.1"/><circle cx="15.3" cy="16.6" r="3.1"/><circle cx="8.7" cy="16.6" r="3.1"/><circle cx="6.6" cy="10.3" r="3.1"/><circle cx="12" cy="12" r="2.2" fill="var(--bg, #000)"/>',
  spark: '<path d="M12 2.5l1.9 5.6 5.6 1.9-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.9z"/><path d="M18.5 15l.9 2.6 2.6.9-2.6.9-.9 2.6-.9-2.6-2.6-.9 2.6-.9z"/>',
  hide: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="2"/><path stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M6 18L18 6"/>',
  refresh: '<path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M20 12a8 8 0 1 1-2.3-5.6M20 4v4.5h-4.5"/>',
  download: '<path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>',
  server: '<rect x="4" y="4" width="16" height="6.5" rx="1.5" fill="none" stroke="currentColor" stroke-width="2"/><rect x="4" y="13.5" width="16" height="6.5" rx="1.5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="8" cy="7.2" r="1.1"/><circle cx="8" cy="16.7" r="1.1"/>',
  phone: '<rect x="6.5" y="2.5" width="11" height="19" rx="2.2" fill="none" stroke="currentColor" stroke-width="2"/><path stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M10.5 18.5h3"/>',
  audio: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="5" height="7" rx="1.5"/><rect x="16" y="14" width="5" height="7" rx="1.5"/>',
};
const svg = (name) => `<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">${ICONS[name] || ""}</svg>`;
function setIcon(el, name) {
  if (!el || el.dataset.cur === name) return;
  el.dataset.cur = name; el.innerHTML = svg(name);
}
const drawIcons = (root = document) => $$("[data-icon]", root).forEach((b) => setIcon(b, b.dataset.icon));
drawIcons();

// Server reachability (as web/app.js's): down when a request can't reach it, then /healthz asked every 8 s until it
// answers (Offline: the strip at the top meanwhile). With a VPN, airplane mode leaves the phone "online".
const Net = (() => {
  let ok = true, probeTimer = null;
  const listeners = new Set();
  function set(v) {
    if (v === ok) return;
    ok = v;
    listeners.forEach((f) => { try { f(ok); } catch { /* ignore */ } });
    if (!ok) probe();
  }
  function probe() {
    clearTimeout(probeTimer);
    probeTimer = setTimeout(async () => {
      const c = new AbortController(), t = setTimeout(() => c.abort(), 4000);
      try { const r = await fetch("/healthz", { cache: "no-store", signal: c.signal }); if (r.ok) { set(true); return; } }
      catch { /* still out of reach */ } finally { clearTimeout(t); }
      if (!ok) probe();
    }, 8000);
  }
  async function verify() {
    const c = new AbortController(), t = setTimeout(() => c.abort(), 3500);
    try { const r = await fetch("/healthz", { cache: "no-store", signal: c.signal }); set(r.ok); return r.ok; }
    catch { set(false); return false; } finally { clearTimeout(t); }
  }
  return { ok: () => ok, up: () => set(true), down: () => set(false), verify, onChange: (f) => listeners.add(f) };
})();

// How long things take on this device (Server stats → Speed): each request there and back, and Play to the
// picture; sent to the server a minute at a time (and when the page goes away)
const Speed = (() => {
  const buf = [];
  const name = (method, path) => `${method} ${path.split("?")[0].split("/").map((x, i) => i < 3 ? x : /\d|%|:/.test(x) || x.length > 24 ? "*" : x).join("/")}`.slice(0, 90);
  const skip = /^\/api\/(tv\/timings|tv\/screens|screens|img|stream|tv\/media|tv\/addon\/media|tv\/file|speedtest|tv\/positions$)/;
  function add(n, ms, ok = true) { if (buf.length < 300) buf.push({ name: n, ms: Math.round(ms), ok }); }
  function req(method, path, ms, ok) { if (path.startsWith("/api/") && !skip.test(path)) add(name(method, path), ms, ok); }
  function flush() {   // (all of it, 200 to a request)
    while (buf.length) {
      const items = buf.splice(0, 200);
      try { fetch("/api/tv/timings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items }), keepalive: true }).catch(() => {}); } catch { /* next time */ }
    }
  }
  setInterval(flush, 60000);
  addEventListener("pagehide", flush);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flush(); });
  return { add, req, flush };
})();

async function api(path, opts = {}) {
  const { timeout = 20000, body, ...rest } = opts;
  const c = new AbortController(), t = setTimeout(() => c.abort(), timeout);
  const t0 = performance.now();
  const get = !rest.method || rest.method === "GET";
  let r;
  try {
    const go = () => fetch(path, { headers: { "Content-Type": "application/json" }, ...rest, body: body === undefined ? undefined : JSON.stringify(body), signal: c.signal });
    try { r = await go(); } catch (e) {
      // (a read that didn't get through: once more a second later before saying so; the network between here and the
      // server blinks now and then and the next one gets through: the owner, 2026-11-13, "cannot connect to your server"
      // several times, "but continues to work")
      if (!get || c.signal.aborted) throw e;
      await new Promise((ok) => setTimeout(ok, 1000));
      r = await go();
    }
    Speed.req(rest.method || "GET", path, performance.now() - t0, r.ok);
  } catch (e) {
    Speed.req(rest.method || "GET", path, performance.now() - t0, false);
    // gave up waiting: the server is there but slow (YouTube taking its time), not unreachable
    // (any request: a movie's versions, Live TV, stats… not only YouTube's, as it said: the UI audit, 2026-11-06)
    if (c.signal.aborted && e?.name === "AbortError") throw new Error("Your server took too long to answer (it may still be waiting on YouTube or your addon). Try again in a moment.");
    Net.down();
    throw new Error("Can't reach your server");
  } finally { clearTimeout(t); }
  Net.up();
  const data = await r.json().catch(() => ({}));
  if (r.status === 423) { window.PinLock?.show(); throw new Error("Locked: enter your PIN"); }   // (the PIN lock: shared/pinlock.js)
  if (r.status === 403 && /^It's bedtime/.test(data.error || "") && kidMode()) Kids.bedtime(data.error);   // (a kids profile)
  if (r.status === 401 && !path.startsWith("/api/auth/")) { Gate.signedOut(); throw new Error("Please sign in again"); }
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function toast(msg, ms = 2600, action = null, overVideo = false) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  // the TV app hides the page while a video fills the screen: a note about playback is shown over the video then
  // (VideoNote.kt; its text). Only those (the owner's pick, 2026-11-07): playNote()
  if (overVideo) try { window.EncoreTVAndroid?.note?.(String(msg), Math.round(ms)); } catch { /* (an app from before) */ }
  const host = document.fullscreenElement || Pop.host() || document.body; if (t.parentNode !== host) host.append(t);
  let back = null;
  if (action) {
    const b = document.createElement("button");
    b.className = "toast-act"; b.textContent = action.label;
    b.onclick = () => { t.hidden = true; action.run(); back?.focus?.({ preventScroll: true }); };
    t.append(" ", b);
    // a TV remote can't reach the corner of the screen in time: the button gets the focus (OK = Undo), a while longer
    let remote = false; try { remote = SpatialNav.on; } catch { /* (a toast while the page is still starting) */ }
    if (remote) { back = document.activeElement; b.focus({ preventScroll: true }); ms = Math.max(ms, 8000); }
  }
  clearTimeout(toast.t);
  toast.t = setTimeout(() => {
    t.hidden = true;
    if (back && t.contains(document.activeElement) && back.isConnected) back.focus({ preventScroll: true });
  }, ms);
}
// a note about playback ("That version wouldn't play: trying …", "Nothing plays after this one", the sleep timer…): also
// over the video in the TV app, which hides the page while a video fills the screen
const playNote = (msg, ms = 2600) => toast(msg, ms, null, true);

// thumbnails go through the server (no requests to Google from your devices)


// Text-only layout: no thumbnails, avatars or art are fetched at all (img() gives nothing to load)
const textOnly = () => document.body.dataset.layout === "text";
const img = (url, size = 544) => (textOnly() ? "data:," : url?.startsWith("/api/") ? url : url ? `/api/img?u=${enc(url)}&s=${size}` : "/logo.svg");   // (this server's own: a channel's logo)
document.addEventListener("error", (e) => {
  const el = e.target; if (el.tagName !== "IMG" || el.src.endsWith("/logo.svg") || textOnly()) return;
  if (el.dataset.drop != null) { el.remove(); return; }   // (a channel's logo: its name is there already)
  if (el.dataset.name != null) {   // a title's logo (the Spotlight): its name instead of an empty box
    const h = document.createElement("h2"); h.className = "sp-name"; h.textContent = el.dataset.name; el.replaceWith(h); return;
  }
  el.classList.add("fallback"); el.src = "/logo.svg";
}, true);

const n0 = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(n >= 1e10 ? 0 : 1)}B` : n >= 1e6 ? `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}K` : String(n));
const views = (n) => (n == null ? "" : `${n0(n)} view${n === 1 ? "" : "s"}`);
function ago(ts) {
  if (!ts) return "";
  const s = Date.now() / 1000 - ts;
  const u = [[31536000, "year"], [2592000, "month"], [604800, "week"], [86400, "day"], [3600, "hour"], [60, "minute"]];
  for (const [n, w] of u) if (s >= n) { const k = Math.floor(s / n); return `${k} ${w}${k === 1 ? "" : "s"} ago`; }
  return "just now";
}
const meta = (v) => [views(v.views), ago(v.published)].filter(Boolean).join(" • ");

// ------------------------------------------------------------------ state
const state = { me: null, likes: new Set(), subs: new Map(), playlists: [], server: {}, later: new Set() };
async function refreshMine() {
  // the profile too: a YouTube sign-in made on the music site meanwhile shows up here. Each on its own: one slow or
  // failed answer leaves the rest in place (it doesn't blank likes, subscriptions and the rest)
  const [me, l, s, p, d, wl] = (await Promise.allSettled([api("/api/me"), api("/api/tv/likes/ids"), api("/api/tv/subscriptions"), api("/api/tv/playlists"),
    api("/api/tv/server-library/ids"), api("/api/tv/later?mine=1"), Positions.load(), Queue.load(), Seen.load()]))
    .map((x) => (x.status === "fulfilled" ? x.value : null));
  if (me) { state.me = me; drawAvatar(); }
  if (wl) state.later = new Set(wl.items.map((v) => v.id));
  if (l) state.likes = new Set(l.ids);
  if (s) { state.subs = new Map(s.channels.map((c) => [c.id, c])); state.subsError = s.youtube_error || null; }
  if (p) state.playlists = p.playlists;
  if (d) state.server = d.ids;
  if (!me && !l && !s) throw new Error("Can't reach your server");
}
// "How was it?" after a movie or a show's last episode, when Trakt is connected (the owner's roadmap, item 5): 1 to 10,
// to Trakt, or Skip. It waits until nothing plays (never over the credits or the next video), and goes after 30 minutes
const Rate = (() => {
  let pending = null, timer = 0;
  function ask(r) {
    if (!r?.imdb) return;
    pending = { ...r, at: Date.now() };
    clearInterval(timer);
    timer = setInterval(tryShow, 2000);
    tryShow();
  }
  function tryShow() {
    if (!pending || Date.now() - pending.at > 30 * 60000) { pending = null; clearInterval(timer); return; }
    if (Menu.isOpen() || UpNext.showing || (Player.current && !Player.engine.paused)) return;
    const r = pending; pending = null; clearInterval(timer);
    const head = `<div class="menu-head"><div><div class="t-title">How was ${esc(r.name || "it")}?</div><div class="t-sub">Rate it out of 10, on Trakt</div></div></div>`;
    Menu.show(head, [10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map((n) => ({ label: `${n}`, icon: "star", run: async () => {
      try { await api("/api/tv/trakt/rate", { method: "POST", body: { kind: r.kind, imdb: r.imdb, rating: n } }); toast(`Rated ${n} on Trakt`); }
      catch (e) { toast(e.message); }
    } })).concat([{ label: "Skip", icon: "close", run: () => {} }]));
  }
  return { ask };
})();

// Where you stopped in each video: this device's copy (instant, works offline) and the server's
// (every device: stop on the phone, carry on on the TV). The newer one wins.
const Positions = (() => {
  let server = {};   // id -> {pos, dur, updated (s)}
  const key = () => ukey("pos");
  const local = () => store.get(key(), {});   // id -> {t, at (ms)}; t 0 = finished; older pages kept plain seconds
  const entry = (x) => (typeof x === "number" ? { t: x, at: 0 } : x);
  function get(id) {
    const l = entry(local()[id]), s = server[id];
    if (s && (!l || s.updated * 1000 > l.at)) return s.pos;
    return l ? l.t : 0;
  }
  function all() {
    const out = {};
    for (const [k, v] of Object.entries(server)) out[k] = v.pos;
    for (const [k, v] of Object.entries(local())) {
      const e = entry(v), sv = server[k];
      if (!sv || e.at > sv.updated * 1000) { if (e.t) out[k] = e.t; else delete out[k]; }
    }
    return out;
  }
  const keep = (t, d) => t > 30 && d && t < d - 20;
  // this device: every call; the server: when asked (sync), which the player does sparingly
  function save(video, t, d, sync) {
    const m = local();
    m[video.id] = { t: keep(t, d) ? Math.floor(t) : 0, at: Date.now() };
    const ids = Object.keys(m);
    if (ids.length > 300) delete m[ids[0]];
    store.set(key(), m);
    if (!sync) return;
    if (keep(t, d)) server[video.id] = { pos: Math.floor(t), dur: d, updated: Date.now() / 1000 }; else delete server[video.id];
    api("/api/tv/positions", { method: "POST", body: { video, pos: Math.floor(t), dur: Math.floor(d || 0) }, keepalive: true })
      .then((r) => { if (r?.anime) Anime.moved(r.anime); if (r?.rate) Rate.ask(r.rate); }).catch(() => {});   // (an anime's list entry moved by itself; How was it?)
  }
  async function forget(id) {
    delete server[id];
    const m = local(); m[id] = { t: 0, at: Date.now() }; store.set(key(), m);
    await api(`/api/tv/positions/${enc(id)}`, { method: "DELETE" });
  }
  // newer places from the server (Continue watching carries them): a page left open for days, on a TV box, stays in step
  function merge(items) {
    for (const v of items || []) if (v.id && v.pos != null && v.updated && !(server[v.id]?.updated >= v.updated)) server[v.id] = { pos: v.pos, dur: v.dur, updated: v.updated };
  }
  let loadedAt = 0;
  async function load() { server = (await api("/api/tv/positions")).positions || {}; loadedAt = Date.now(); }
  document.addEventListener("visibilitychange", () => { if (!document.hidden && state.me && Date.now() - loadedAt > 30000) load().catch(() => {}); });
  return { get, all, save, forget, merge, load };
})();
const savedPositions = () => Positions.all();

// What this profile has seen (watched to 85%+, or finished): Up next leaves those out, in whatever list it comes from.
// The server keeps the rule (/api/tv/seen); this is asked again when a watch page or the TV panel opens.
const Seen = (() => {
  let ids = new Set();
  return { has: (id) => ids.has(id), add: (id) => ids.add(id), load: async () => { try { ids = new Set((await api("/api/tv/seen")).ids); } catch { /* keep what we had */ } } };
})();

// The queue (Play next / Add to queue), kept on the server so it survives reloads and devices.
// Each change goes to the server as what it is ("add this", "remove that"), not as this page's copy of the list
// (which can be hours old on a TV): the server applies it to its own copy and answers the whole queue.
const Queue = (() => {
  const MAX = 200;   // (store.QUEUE_MAX)
  let items = [], chain = Promise.resolve(), loadedAt = 0;
  const shown = () => document.dispatchEvent(new Event("tv-queue"));
  function send(change) {
    shown();   // (this page shows the change at once; the server's answer follows)
    chain = chain.then(() => api("/api/tv/queue", { method: "POST", body: change }))
      .then((r) => { if (r?.items) { items = r.items; shown(); } })
      .catch((e) => toast(e.message));
  }
  async function load() { items = (await api("/api/tv/queue")).items || []; loadedAt = Date.now(); }
  // back to this page (a TV that slept, a phone in a pocket): what other devices did meanwhile
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && state.me && Date.now() - loadedAt > 30000) load().then(shown).catch(() => {});
  });
  const full = () => { if (items.length < MAX) return false; toast(`The queue holds up to ${MAX} videos`); return true; };
  return {
    get items() { return items; },
    load,
    next(v) { if (!items.some((x) => x.id === v.id) && full()) return; items = [v, ...items.filter((x) => x.id !== v.id)]; send({ op: "next", video: v }); toast("Plays next"); },
    add(v) { if (items.some((x) => x.id === v.id)) return toast("Already in the queue"); if (full()) return; items = [...items, v]; send({ op: "add", video: v }); toast("Added to the queue"); },
    remove(id) { if (!items.some((x) => x.id === id)) return; items = items.filter((x) => x.id !== id); send({ op: "remove", id }); },
    up(id) { const i = items.findIndex((x) => x.id === id); if (i > 0) { [items[i - 1], items[i]] = [items[i], items[i - 1]]; send({ op: "up", id }); } },
    clear() { items = []; send({ op: "clear" }); },
    shift() { const v = items[0]; if (v) { items = items.slice(1); send({ op: "remove", id: v.id }); } return v; },
  };
})();

// ------------------------------------------------------------ components
// lists of videos shown on screen, so the watch page knows what comes next
const Lists = new Map();
let listSeq = 0;
function regList(items, meta = {}) {
  const id = ++listSeq;
  Lists.set(id, { items: items.filter((x) => x.type === "video"), ...meta });
  if (Lists.size > 80) Lists.delete(Lists.keys().next().value);
  return id;
}

// a list you chose (a playlist or an album, your own playlists, Watch later, Liked): it plays whole, in order, watched or
// not; Hide watched thins out only what Up next suggests and the feeds (Home's rows, search, a channel) (the owner, 2026-11-04)
const WHOLE = Object.freeze({ whole: true });

// under an Up next list that left watched videos out: how many, and a button to bring them back
const hiddenNote = (n, attr = "data-showw") => n ? `<p class="muted small up-hidden">${n} watched video${n === 1 ? "" : "s"} hidden <button class="chip small" ${attr}>Show</button></p>` : "";

// The focus pane (10-foot layout; Account → Layout): the top of the screen shows the card you're on (its picture, name,
// what it is, its description, how far you got), like a TV's home screen, changing a moment after you land on one
// (fast scrolling stays smooth). Each card says what to show (FocusPane.note); browsing pages only, not the player
const FocusPane = (() => {
  const KEY = "tv.focusPane", data = new Map();
  let el = null, timer = 0, shown = null;
  const enabled = () => store.get(KEY, true) !== false;
  const active = () => document.body.classList.contains("fp-on");
  function note(key, d) {
    data.set(key, d);
    if (data.size > 4000) data.delete(data.keys().next().value);
    return ` data-fp="${esc(key)}"`;
  }
  function pane() {
    if (el) return el;
    el = document.createElement("div");
    el.id = "focus-pane"; el.className = "focus-pane"; el.setAttribute("aria-hidden", "true");
    el.innerHTML = '<div class="fp-art"></div><div class="fp-text"><img class="fp-logo" alt="" hidden><h2 class="fp-title"></h2><div class="fp-meta"></div><p class="fp-about"></p><div class="fp-prog" hidden><span></span></div></div>';
    document.body.append(el);
    return el;
  }
  function draw(d) {
    const p = pane();
    if (shown === d) return;
    shown = d;
    p.querySelector(".fp-art").style.backgroundImage = d.art ? `url("${img(d.art, 1080)}")` : "";
    const logo = p.querySelector(".fp-logo");
    logo.hidden = !d.logo; if (d.logo) logo.src = img(d.logo, 544);
    p.querySelector(".fp-title").textContent = d.logo ? "" : d.title || "";
    p.querySelector(".fp-title").hidden = !!d.logo;
    p.querySelector(".fp-meta").textContent = d.meta || "";
    p.querySelector(".fp-about").textContent = d.about || "";
    const prog = p.querySelector(".fp-prog");
    prog.hidden = !(d.pos && d.dur);
    if (d.pos && d.dur) prog.firstElementChild.style.width = `${Math.min(100, Math.round(100 * d.pos / d.dur))}%`;
  }
  // off the cards (a page's buttons, its chips): the page's own name, so the last card's details don't hang there (the
  // owner's photo, 2026-11-04: Library, on Movies & shows, still showed the video before it)
  let plainD = null;
  function plain() {
    const title = $("#view h1")?.textContent?.trim() || "";
    return plainD?.title === title ? plainD : (plainD = { title });
  }
  // which pages have it: those of cards (browsing), on the 10-foot layout
  const PAGES = /^\/($|foryou$|watch$|movies($|\/(library|follows|foryou|search))|shows$|anime($|\/list|\/search)|search$|library$|later$|subscriptions$|liked$|history$|alerts$|twitch$|channel\/|playlist\/)/;
  function route(path) {
    const on = enabled() && document.body.dataset.layout === "tv" && PAGES.test(path);
    document.body.classList.toggle("fp-on", on);
    if (!on) return;
    pane(); shown = null;
    clearTimeout(timer);   // (a new page: its name until the remote lands on a card, not the last page's card)
    timer = setTimeout(() => { if (!document.activeElement?.closest?.("[data-fp]")) draw(plain()); }, 250);
  }
  document.addEventListener("focusin", (e) => {
    if (!active()) return;
    const card = e.target.closest?.("[data-fp]");
    const d = card && data.get(card.dataset.fp);
    if (!d && !e.target.closest?.("#view")) return;   // (the side menu, the corner player: it stays as it was)
    clearTimeout(timer);
    timer = setTimeout(() => draw(d || plain()), 90);
  });
  return { note, route, enabled, set: (on) => store.set(KEY, !!on), get: (key) => data.get(key) };
})();

function vcard(v, list) {
  const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
  const badge = v.live ? '<span class="badge live">LIVE</span>' : v.upcoming ? `<span class="badge">${v.starts ? esc(when(v.starts)) : "Upcoming"}</span>`
    : v.short ? '<span class="badge">Short</span>' : v.duration ? `<span class="badge">${fmtTime(v.duration)}</span>` : "";
  const q = list ? `?l=${list}` : "";
  const at = savedPositions()[v.id], dur = v.duration;
  const bar = at && dur ? `<span class="watched" style="width:${Math.min(100, Math.round(100 * at / dur))}%"></span>` : "";
  const fp = FocusPane.note(`v:${v.id}`, { art: v.thumb, title: v.title, meta: [v.channel?.name, meta(v), v.live ? "Live now" : v.duration ? fmtTime(v.duration) : ""].filter(Boolean).join(" · "),
    about: v.description || "", pos: at, dur });
  return `<a class="vcard" href="#/watch/${enc(v.id)}${q}"${fp}>
    <div class="thumb"><img loading="lazy" src="${img(v.thumb, 544)}" alt="">${badge}${bar}</div>
    <div class="v-title">${esc(v.title)}</div>
    <div class="v-sub">${esc(v.channel?.name || "")}</div>
    <div class="v-sub">${esc(v.why || meta(v))}</div></a>`;   // (why: Your stats' time on it)
}
// a Live TV recording in Continue watching (the owner's pick, 2026-11-07): where you stopped, its channel's name
function rcard(r) {
  const at = savedPositions()[r.id], dur = r.dur || r.duration;
  const bar = at && dur ? `<span class="watched" style="width:${Math.min(100, Math.round(100 * at / dur))}%"></span>` : "";
  const fp = FocusPane.note(`r:${r.id}`, { title: r.title, meta: ["Recording", r.name].filter(Boolean).join(" · "), pos: at, dur });
  return `<a class="vcard rcard" href="#/play/${enc(r.id)}"${fp}>
    <div class="thumb rec-thumb"><span class="rec-icon">${svg("rec")}</span><span class="badge">Recording</span>${bar}</div>
    <div class="v-title">${esc(r.title)}</div><div class="v-sub">${esc(r.name || "")}</div></a>`;
}
function ccard(c) {
  const fp = FocusPane.note(`c:${c.id}`, { title: c.title, meta: c.subtitle || "" });   // (no picture: a channel's is a small round one)
  return `<a class="ccard" href="#/channel/${enc(c.id)}"${fp}><img loading="lazy" src="${img(c.thumb, 226)}" alt="">
    <div class="v-title">${esc(c.title)}</div><div class="v-sub">${esc(c.subtitle || "")}</div></a>`;
}
function pcard(p) {
  const fp = FocusPane.note(`p:${p.id}`, { art: p.thumb, title: p.title, meta: [p.subtitle, p.count != null ? `${p.count} videos` : "Playlist"].filter(Boolean).join(" · ") });
  return `<a class="vcard" href="#/playlist/${enc(p.id)}"${fp}>
    <div class="thumb"><img loading="lazy" src="${img(p.thumb, 544)}" alt=""><span class="badge">${p.count != null ? esc(p.count) + " videos" : "Playlist"}</span></div>
    <div class="v-title">${esc(p.title)}</div><div class="v-sub">${esc(p.subtitle || "")}</div></a>`;
}
// A list's More button. It never switches itself off while the next page loads: on a TV that drops the focus to the top
// left of the page (the owner's report). It says "Loading…" and ignores presses meanwhile; then, if the focus was on it,
// the focus goes to the first new result in [box] (or the last one, when the button went because nothing's left)
// With auto (all but comments: the owner's choice), the next page loads by itself as you near the end of the list and
// the button stays out of sight; it comes back only when loading fails, to try again
function moreButton(btn, load, box, { auto = true } = {}) {
  if (!btn) return;
  let busy = false;
  const row = btn.closest(".more-row") || btn.parentElement;
  const picks = () => (box?.isConnected ? [...box.querySelectorAll("a[href], button:not([disabled])")] : []);
  async function go() {
    if (busy) return null;
    busy = true; row?.classList.add("loading");
    const label = btn.textContent, had = document.activeElement === btn, before = picks().length;
    btn.setAttribute("aria-busy", "true"); btn.textContent = "Loading…";
    let ok = true;
    try { await load(); } catch (er) { ok = false; toast(er.message); }
    finally { busy = false; row?.classList.remove("loading"); btn.removeAttribute("aria-busy"); btn.textContent = label; }
    if (had) {
      const shown = btn.isConnected && btn.offsetParent !== null;
      const all = picks(), to = all[before] || (shown ? null : all[all.length - 1]);
      if (to) { to.focus({ preventScroll: true }); to.scrollIntoView({ block: "nearest", inline: "nearest" }); }
      else if (!shown) SpatialNav.settle();
    }
    return ok;
  }
  btn.addEventListener("click", async () => { if (await go() && auto) row?.classList.add("auto"); });
  if (!auto || !row || typeof IntersectionObserver !== "function") return;
  row.classList.add("auto");
  const near = () => { const r = row.getBoundingClientRect(); return r.height > 0 && r.top < innerHeight + 800; };
  let runs = 0;
  async function step() {
    if (busy || !row.isConnected || row.hidden || !row.classList.contains("auto")) return;
    const ok = await go();
    if (ok === false) { row.classList.remove("auto"); return; }   // (failed: the button's back)
    if (++runs < 5 && near()) step();   // (still near the end after a short page: one more, a few at most)
  }
  const io = new IntersectionObserver((es) => {
    if (!row.isConnected) { io.disconnect(); return; }
    if (es.some((e) => e.isIntersecting)) { runs = 0; step(); }
  }, { rootMargin: "0px 0px 800px 0px" });
  io.observe(row);
}
function grid(items, opt = {}) {
  if (!items.length) return opt.empty ? `<div class="empty">${esc(opt.empty)}</div>` : "";
  const list = regList(items, opt.meta);
  return `<div class="grid ${opt.cls || ""}${opt.shelf ? " shelf" : ""}">${items.map((c) => c.type === "video" ? vcard(c, list) : c.type === "channel" ? ccard(c)
    : c.type === "title" ? tcard(c) : c.type === "addon" ? acard(c) : c.type === "recording" ? rcard(c) : pcard(c)).join("")}</div>`;
}
const loading = (msg = "") => `<div class="empty"><span class="spinner"></span> ${esc(msg)}</div>`;
const failed = (e) => `<div class="empty">Couldn't load this: ${esc(e.message)}<br><br><button class="btn" data-retry>Try again</button></div>`;
view.addEventListener("click", (e) => { if (e.target.closest("[data-retry]")) route(); });
// "Can't reach your server": a strip at the top while the server doesn't answer (the owner's yes on the UI audit, as music
// has; before, nothing said so until something failed). Pages already open stay as they are; once it answers again,
// the strip goes, and a page that couldn't load loads again by itself
const Offline = (() => {
  const text = (t) => { const x = $("#offline span"); if (x) x.textContent = t; };
  function draw() {
    let b = $("#offline");
    if (Net.ok()) {
      if (b) { b.remove(); if (view.querySelector(".empty [data-retry]")) route(); }
      return;
    }
    if (b || view.hidden) return;   // (not over the sign-in screens: they say it themselves)
    b = document.createElement("div"); b.id = "offline"; b.className = "offline-banner"; b.setAttribute("role", "status");
    b.innerHTML = '<span>Can\'t reach your server. Trying again…</span><button class="btn small" type="button">Try again</button>';
    b.querySelector("button").onclick = async () => {
      text("Trying…");
      if (!(await Net.verify())) text("Still can't reach your server. Check it's running, and that this device is connected (Tailscale).");
    };
    document.body.append(b);
  }
  Net.onChange(draw);
  addEventListener("online", () => Net.verify());
  addEventListener("offline", () => Net.down());
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !Net.ok()) Net.verify(); });
  return { draw };
})();

// the keyboard's menu key (or Shift+F10): what holding OK does on a TV
const menuKey = (e) => e.key === "ContextMenu" || (e.shiftKey && e.key === "F10");

// A computer (the owner's picks, 2026-11-05: "change the UI away from the card menus when browsing on a web browser that
// is on a PC, and keep those for all the phone based browsing"): a mouse or a trackpad (it hovers, it points finely), not
// a TV; Account → Layout on this device → Menus and clicks says otherwise. There a menu pops up where you clicked,
// Versions… is a wide window, a click on Continue watching or an episode plays it, and a card shows a ⋮ when pointed at.
// On a computer (the UI audit's Q3, the owner's pick 2026-11-06: a choice in Account): the tabs at the top and the video
// in a corner card while you browse (as it was), or the tabs down a sidebar and the video in a bar along the bottom
// (body.desk-side: style.css; a window under 900 px wide keeps the top).
const Desk = (() => {
  const KEY = "tv.desk", STYLE = "tv.deskStyle";
  const NAMES = { auto: "Automatic", on: "Computer: pop-up menus, a click plays", off: "Phone: menus from the bottom" };
  const STYLES = { top: "Tabs at the top, the video in a corner", side: "A sidebar, the video in a bar along the bottom" };
  const mq = matchMedia("(hover: hover) and (pointer: fine)");
  const chosen = () => { const v = store.get(KEY, "auto"); return NAMES[v] ? v : "auto"; };
  const style = () => { const v = store.get(STYLE, "top"); return STYLES[v] ? v : "top"; };
  let on = false;
  function apply() {
    const c = chosen();
    on = !tvMode && document.body.dataset.layout !== "tv" && (c === "on" || (c === "auto" && mq.matches));
    document.body.classList.toggle("desk", on);
    // (a wide screen's width, for the layouts of cards: not App, Compact or Text, which keep their own)
    const wide = on && !/^(app|compact|text)$/.test(document.body.dataset.layout || "");
    document.body.classList.toggle("desk-wide", wide);
    document.body.classList.toggle("desk-side", wide && style() === "side");
  }
  try { mq.addEventListener("change", apply); } catch { /* an older browser: as it started */ }
  return { NAMES, STYLES, chosen, style, apply, set(v) { store.set(KEY, v); apply(); }, setStyle(v) { store.set(STYLE, STYLES[v] ? v : "top"); apply(); },
    get on() { return on; }, get mouse() { return mq.matches; } };
})();

// ------------------------------------------------------------- menu sheet (from web/app.js)
// A phone and the TV: a sheet from the bottom (the TV's down the right). A computer (Desk): a pop-up by what you clicked
// (above it when there's more room there: the player's buttons), at the pointer for a right-click; opts.wide: a wide
// window in the middle (Versions…: its chips on the left, the list on the right); and a version's extras (its ⋮, or a
// right-click on it) in a second pop-up beside it, the window staying behind it.
// What on the page wants the app's Back now (an open menu, search suggestions, Who's watching?, an Account sheet): the
// app is told while any of them does, so its Back comes to the page, which closes that, instead of going Home from a
// tab or leaving the app from Home (the UI audit, 2026-11-06: a menu never asked, so Back left the app)
const BackWant = (() => {
  const on = new Set();
  const tell = () => { try { window.EncoreTVAndroid?.backWanted?.(on.size > 0); } catch { /* an older app */ } };
  return {
    set(key, yes) { if (yes ? on.has(key) : !on.has(key)) return; if (yes) on.add(key); else on.delete(key); tell(); },
    clear() { on.clear(); tell(); },
  };
})();
const Menu = (() => {
  const el = $("#menu"), bd = $("#sheet-backdrop");
  const sub = document.createElement("div");
  sub.id = "menu-sub"; sub.className = "menu-sheet pop menu-subpop"; sub.hidden = true; sub.setAttribute("role", "menu");
  let actions = [], open = false, pending = null, back = null, closed = null, backTo = null;
  let mode = "sheet", anchor = null, overVideo = false;
  let subActions = [], subOpen = false, subId = 0, subSeq = 0, subWant = null, subBack = null, subAt = null;
  // the last click or right-click: a computer's pop-up opens there
  let ptr = null;
  document.addEventListener("pointerdown", (e) => { ptr = { x: e.clientX, y: e.clientY, el: e.target, t: Date.now(), ctx: e.button === 2 }; }, true);
  document.addEventListener("contextmenu", (e) => { ptr = { x: e.clientX, y: e.clientY, el: e.target, t: Date.now(), ctx: true }; }, true);
  // where a pop-up goes: by the button clicked (its box), at the pointer (a right-click, or something big), or by what has
  // the keyboard's focus; null: the middle
  function anchorNow() {
    const recent = ptr && Date.now() - ptr.t < 1500 && ptr.el?.isConnected;
    if (recent && !ptr.ctx) {
      const b = ptr.el.closest?.("button, a, [role=button], select");
      const r = b?.getBoundingClientRect();
      if (r && r.width && r.width < innerWidth * 0.5 && r.height < innerHeight * 0.5) return r;
    }
    if (recent) return { x: ptr.x, y: ptr.y };
    const f = document.activeElement;
    return f && f !== document.body && !el.contains(f) ? f.getBoundingClientRect() : null;
  }
  function place(box, a, right = false, up0 = false) {
    const st = box.style;
    st.left = st.top = st.maxHeight = "";
    if (!box.classList.contains("pop")) return;
    const W = innerWidth, H = innerHeight, M = 8, w = box.offsetWidth;
    let h = box.scrollHeight, x, y;
    if (!a) { h = Math.min(h, H - 2 * M); x = (W - w) / 2; y = (H - h) / 2; }
    else {
      const el2 = a.width != null, top = el2 ? a.top - 4 : a.y, bottom = el2 ? a.bottom + 4 : a.y;
      const below = H - bottom - M, above = top - M, up = up0 ? h <= above || above > below : h > below && above > below;
      h = Math.min(h, up ? above : below);
      y = up ? top - h : bottom;
      x = el2 ? (right || a.left + w > W - M ? a.right - w : a.left) : a.x + w > W - M ? a.x - w : a.x;
    }
    x = Math.max(M, Math.min(x, W - M - w));
    st.maxHeight = `${Math.max(140, Math.round(h))}px`; st.left = `${Math.round(x)}px`; st.top = `${Math.round(Math.max(M, y))}px`;
  }
  const itemHtml = (a, i, more) => {
    if (a.title) return `<div class="menu-title">${esc(a.title)}</div>`;
    const item = `<button class="menu-item ${a.danger ? "danger" : ""}" data-act="${i}"${a.hold ? " data-hold" : ""}>${svg(a.icon || "more")}<span>${esc(a.label)}${a.sub ? `<small class="menu-sub">${esc(a.sub)}</small>` : ""}</span></button>`;
    // (a TV holds OK on it; a computer or a phone has this button too: right-click and long-press can't be seen)
    return more && a.hold && !tvMode ? `<div class="menu-row">${item}<button class="menu-more" data-more="${i}" aria-label="More for this one" title="More (or right-click)">${svg("more")}</button></div>` : item;
  };
  function draw(head, items) {
    actions = items.filter(Boolean);
    el.innerHTML = head + `<div class="menu-list">${actions.map((a, i) => itemHtml(a, i, true)).join("")}</div>`;
  }
  let shown = 0;   // which menu is open (show() says, so a late update() doesn't land on another one)
  // opts.onClose: after it closes, once its history entry is gone (whichever way: an item, Back, the backdrop)
  // opts.back: Back (or the backdrop) goes there instead of out (a version's hidden menu: back to Versions…)
  // opts.wide: on a computer, the wide window
  function show(head, items, opts = {}) {
    if (subWant && open && Date.now() - subWant.t < 5000) return showSub(head, items);
    subWant = null;
    closeSub(false);
    const host = document.fullscreenElement || Pop.host() || document.body;   // (in full screen, or the pop-out, only that shows)
    // (a computer: by what was clicked; the pop-out window is small, and its clicks aren't this page's: the sheet there)
    mode = !Desk.on || host !== (document.fullscreenElement || document.body) ? "sheet" : opts.wide ? "wide" : "pop";
    anchor = mode === "pop" ? anchorNow() : null;
    overVideo = mode === "pop" && !!(ptr && Date.now() - ptr.t < 1500 && ptr.el?.closest?.("#ctl"));   // (the player's buttons: above them)
    back = document.activeElement;   // the focus goes back there when the menu closes (TV remote)
    closed = opts.onClose || null;
    backTo = opts.back || null;
    shown++;
    draw(head, items);
    if (bd.parentNode !== host) host.append(bd, el);
    el.classList.toggle("pop", mode === "pop"); el.classList.toggle("wide", mode === "wide"); bd.classList.toggle("clear", mode === "pop");
    el.hidden = false; bd.hidden = false; open = true;
    place(el, anchor, false, overVideo);
    history.pushState({ menu: true }, "");
    BackWant.set("menu", true);
    el.querySelector(".menu-item")?.focus({ preventScroll: true });
    return shown;
  }
  // a version's extras, beside it (the window stays): its id is its own, so the window's update()s still land
  function showSub(head, items) {
    const w = subWant; subWant = null;
    subActions = items.filter(Boolean);
    subId = -(++subSeq);
    if (!subOpen) subBack = document.activeElement;
    subAt = w;
    sub.innerHTML = head + `<div class="menu-list">${subActions.map((a, i) => itemHtml(a, i, false)).join("")}</div>`;
    if (sub.parentNode !== el.parentNode) el.parentNode.append(sub);
    sub.hidden = false; subOpen = true;
    place(sub, w.anchor, w.right);
    sub.querySelector(".menu-item")?.focus({ preventScroll: true });
    return subId;
  }
  function closeSub(refocus = true) {
    if (!subOpen) return;
    subOpen = false; sub.hidden = true; subActions = []; subAt = null;
    const was = subBack; subBack = null;
    if (refocus && was?.isConnected) was.focus({ preventScroll: true });
    if (!tvMode && sub.contains(document.activeElement)) document.activeElement.blur();   // (not left on a hidden item: the keys would go to it)
  }
  // (Menu.beside(anchor, right): the next menu shown, if this one is still open, pops up there instead)
  const beside = (a, right = false) => { subWant = { anchor: a, right, t: Date.now() }; };
  function close(fromPop = false) {
    if (!open) return;
    closeSub(false);
    open = false; el.hidden = true; bd.hidden = true;
    BackWant.set("menu", false);
    const was = back; back = null;
    const refocus = () => {
      const f = document.activeElement;
      if (f && f !== document.body && !el.contains(f) && !sub.contains(f)) return;   // (it moved on by itself)
      if (was?.isConnected) was.focus({ preventScroll: true });
      // nothing to go back to (or it's hidden now): a computer's or a phone's keyboard isn't left on a hidden menu item,
      // where Space and the arrows would go to it and not the page or the player (the TV's remote: as it was)
      const g = document.activeElement;
      if (!tvMode && g && (el.contains(g) || sub.contains(g))) g.blur();
    };
    // (a computer or a phone: at once, so a key pressed right after Esc goes to the player or the page, not the closed
    // menu: a moment later, the browser can take the key first; the TV's remote: a moment later, as it was)
    if (tvMode) setTimeout(refocus, 0); else refocus();
    const c = closed; closed = null;
    const bt = backTo; backTo = null;
    if (!pending && bt) pending = bt;   // (left by Back, not by one of its items: a step back)
    if (c) { const a = pending; pending = a ? () => { c(); a(); } : c; }
    if (!fromPop && history.state?.menu) history.back();
    else if (pending) { const a = pending; pending = null; setTimeout(a, 0); }
  }
  el.addEventListener("click", (e) => {
    if (subOpen) closeSub(false);   // (a click anywhere else in the window: the extras go)
    const m = e.target.closest("[data-more]"), ma = m && actions[+m.dataset.more];
    if (ma?.hold) {
      if (mode !== "sheet") { beside(m.getBoundingClientRect(), true); ma.hold(); return; }   // (a computer: beside it)
      pending = ma.hold; close(); return;
    }
    const b = e.target.closest("[data-act]"); if (!b) return;
    pending = actions[+b.dataset.act].run;   // actions may navigate: run them once the menu's history entry is gone
    close();
  });
  sub.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]"); if (!b) return;
    const a = subActions[+b.dataset.act];
    pending = a.run;   // (as from the window: it closes too, then this runs)
    close();
  });
  sub.addEventListener("contextmenu", (e) => e.preventDefault());
  bd.addEventListener("click", () => close());
  bd.addEventListener("contextmenu", (e) => { e.preventDefault(); close(); });
  bd.addEventListener("wheel", () => { if (mode === "pop") close(); }, { passive: true });   // (the page moving under a pop-up)
  addEventListener("resize", () => { if (open && mode === "pop") close(); });
  // an item with a hidden menu of its own (a version's Real-Debrid details): hold OK on it, long-press it, or right-click
  const held = (e) => {
    const b = e.target.closest("[data-act]"), a = b && actions[+b.dataset.act];
    if (!a?.hold) return;
    e.preventDefault();
    if (mode !== "sheet") {   // (a computer: beside it, at the pointer for a right-click)
      beside(e.type === "contextmenu" && e.clientX ? { x: e.clientX, y: e.clientY } : b.getBoundingClientRect(), e.type !== "contextmenu");
      a.hold();
      return;
    }
    pending = a.hold;
    close();
  };
  el.addEventListener("hold", held);
  el.addEventListener("contextmenu", held);
  el.addEventListener("keydown", (e) => { if (menuKey(e)) held(e); });
  window.addEventListener("popstate", () => {
    if (open && !history.state?.menu) close(true);
    else if (!open && pending) { const a = pending; pending = null; a(); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (subOpen) { closeSub(); return; }   // (Esc: the extras first, then the window)
    if (open) close();
  });
  // the open menu's contents, replaced (a menu that opened at once, while what it lists was on its way); false when it was closed
  function update(id, head, items, opts = null) {
    if (subOpen && id === subId) {
      subActions = items.filter(Boolean);
      sub.innerHTML = head + `<div class="menu-list">${subActions.map((a, i) => itemHtml(a, i, false)).join("")}</div>`;
      place(sub, subAt?.anchor, subAt?.right);
      sub.querySelector(".menu-item")?.focus({ preventScroll: true });
      return true;
    }
    if (!open || id !== shown) return false;
    if (opts) backTo = opts.back || null;
    const keepSub = subOpen;
    draw(head, items);
    if (!keepSub) { el.scrollTop = 0; el.querySelector(".menu-list")?.scrollTo?.(0, 0); }
    place(el, anchor, false, overVideo);
    if (!keepSub) el.querySelector(".menu-item")?.focus({ preventScroll: true });
    return true;
  }
  const isOpen = (id) => (id != null && id < 0 ? subOpen && id === subId : open && (id == null || id === shown));
  return { show, update, close, isOpen, beside, get mode() { return open ? mode : null; } };
})();

// ------------------------------------------------------------ a video's menu
// Right-click, long-press, or hold OK on the TV remote on any video; the watch page's More button.
async function setLater(v, on) {
  try {
    await api("/api/tv/later", { method: "POST", body: { video: v, on } });
    on ? state.later.add(v.id) : state.later.delete(v.id);
    toast(on ? "Saved to Watch later" : "Removed from Watch later");
  } catch (e) { toast(e.message); }
  Player.tellApp();
}
function videoMenu(v) {
  const head = `<div class="menu-head"><img src="${img(v.thumb, 120)}" alt=""><div><div class="t-title">${esc(v.title)}</div><div class="t-sub">${esc(v.channel?.name || "")}</div></div></div>`;
  Menu.show(head, [
    { label: "Play next", icon: "next", run: () => Queue.next(v) },
    { label: "Add to queue", icon: "plList", run: () => Queue.add(v) },
    state.later.has(v.id) ? { label: "Remove from Watch later", icon: "clock", run: () => setLater(v, false) }
      : { label: "Save to Watch later", icon: "clock", run: () => setLater(v, true) },
    { label: "Save to playlist", icon: "plList", run: () => pickPlaylist([v]) },
    tvMode ? null : { label: "Share…", icon: "share", run: () => shareMenu(v) },
    tvMode ? null : { label: "Play on your TV", icon: "cast", run: () => castMenu(v) },
    state.server[v.id] && state.me?.is_admin ? { label: "Remove from the server", icon: "trash", danger: true, run: () => removeFromServer(v) } : null,
    Positions.get(v.id) > 0 ? { label: "Remove from Continue watching", icon: "close", run: async () => { await Positions.forget(v.id).catch((e) => toast(e.message)); route(); } } : null,
    { label: "Go to channel", icon: "user", run: async () => { const ch = await channelOf(v); if (ch) location.hash = `#/channel/${enc(ch.id)}`; } },
    { label: "Not interested", icon: "hide", run: () => hideThings({ video: v }, (x) => x.id === v.id, "We won't suggest that video again") },
    { label: `Don't recommend ${v.channel?.name || "this channel"}`, icon: "hide", run: async () => {
      const ch = await channelOf(v); if (!ch) return;
      hideThings({ channel: { id: ch.id, title: ch.name || ch.id } }, (x) => x.channel?.id === ch.id, `No more suggestions from ${ch.name || "that channel"}`);
    } },
  ]);
}
// ---- Share: the YouTube link, or a link to this Encore TV site (for someone with an account on it), with where you are if you like
const shareUrl = (v, kind, t) => (kind === "yt" ? `https://youtu.be/${v.id}` : `${location.origin}/#/watch/${enc(v.id)}`) + (t ? "?t=" + t : "");
async function doShare(v, kind, t) {
  const url = shareUrl(v, kind, t), title = v.title || "Video", text = `${title}\n${url}`;
  try {
    if (window.EncoreTVAndroid?.share) { window.EncoreTVAndroid.share(JSON.stringify({ title, text })); return; }   // the app: Android's share sheet
    if (navigator.share) { await navigator.share({ title, text }); return; }
  } catch (e) { if (e?.name === "AbortError") return; }   // (closed without choosing)
  try { await navigator.clipboard.writeText(url); toast("Link copied"); } catch { toast(url, 9000); }
}
function shareMenu(v) {
  const now = Player.current?.id === v.id && !v.live ? Math.floor(Player.engine.time || 0) : 0, at = now >= 5 ? now : 0, when = at ? fmtTime(at) : "";
  const head = `<div class="menu-head"><img src="${img(v.thumb, 120)}" alt=""><div><div class="t-title">${esc(v.title)}</div><div class="t-sub">Share</div></div></div>`;
  Menu.show(head, [
    { label: "YouTube link", icon: "share", run: () => doShare(v, "yt", 0) },
    { label: "Encore TV link", icon: "share", run: () => doShare(v, "encore", 0) },
    at ? { label: `YouTube link at ${when}`, icon: "clock", run: () => doShare(v, "yt", at) } : null,
    at ? { label: `Encore TV link at ${when}`, icon: "clock", run: () => doShare(v, "encore", at) } : null,
  ]);
}
// a video's channel: from the list it came in, or (some of YouTube's Up next items leave it out)
// looked up from the video itself
async function channelOf(v) {
  if (v.channel?.id) return v.channel;
  try {
    const d = await api(`/api/tv/watch/${enc(v.id)}`);
    if (d.channel?.id) { v.channel = { ...(v.channel || {}), ...d.channel }; return v.channel; }
  } catch (e) { toast(e.message); return null; }
  toast("YouTube didn't say which channel this is");
  return null;
}
// "Not interested": out of For you, Up next and what picks are made from (the server keeps it);
// its cards on screen go at once, with Undo
async function hideThings(body, match, msg) {
  try { await api("/api/tv/hidden", { method: "POST", body }); } catch (e) { toast(e.message); return; }
  const gone = [...document.querySelectorAll("a.vcard")].filter((a) => { const x = cardVideo(a); return x && match(x); })
    .map((a) => a.closest(".rec") || a);
  gone.forEach((el) => { el.hidden = true; });
  Player.forget(match);
  toast(msg, 6000, { label: "Undo", run: async () => {
    try { await api("/api/tv/hidden", { method: "POST", body: { ...body, on: false } }); gone.forEach((el) => { el.hidden = false; }); }
    catch (e) { toast(e.message); }
  } });
}
// which video a card is (cards carry the list they came from: ?l=)
function cardVideo(a) {
  const m = (a.getAttribute("href") || "").match(/^#\/watch\/([^?]+)(?:\?l=(\d+))?/);
  if (!m) return null;
  const id = decodeURIComponent(m[1]), list = Lists.get(+m[2]);
  return list?.items.find((x) => x.id === id) || (Player.current?.id === id ? Player.current : null);
}
document.addEventListener("contextmenu", (e) => {
  const a = e.target.closest?.("a.vcard"); const v = a && cardVideo(a);
  if (v) { e.preventDefault(); videoMenu(v); }
});
document.addEventListener("keydown", (e) => {   // the menu key on a video (holding OK: SpatialNav)
  if (menuKey(e)) {
    const a = document.activeElement?.closest?.("a.vcard"); const v = a && cardVideo(a);
    if (v) { e.preventDefault(); if (!Menu.isOpen()) videoMenu(v); }
  }
});

// A computer: pointing at a card that has a menu (a video, Continue watching) or at an episode shows a ⋮ on its picture;
// it opens that menu by it, as a right-click does where you clicked (the owner's pick, 2026-11-05)
const CardMore = (() => {
  const b = document.createElement("button");
  b.className = "card-more"; b.hidden = true; b.tabIndex = -1; b.type = "button";
  b.setAttribute("aria-label", "More"); b.title = "More (or right-click)";
  let card = null;
  const SEL = "#view a.vcard, #view .episodes [data-ep]";
  const has = (a) => (a.matches("a.vcard[data-cw]") ? !!cwCard(a) : a.matches("a.vcard") ? !!cardVideo(a) : !a.disabled);
  function at(a) {
    card = a;
    if (!b.isConnected) { b.innerHTML = svg("more"); document.body.append(b); }
    const r = (a.querySelector(".thumb, img") || a).getBoundingClientRect();
    b.style.left = `${Math.round(r.right - 38)}px`; b.style.top = `${Math.round(r.top + 6)}px`;
    b.hidden = false;
  }
  function hide() { b.hidden = true; card = null; }
  // (the bigger card over it, HoverCard: the ⋮ goes on its picture)
  function over(a, r) {
    if (!a || card !== a || b.hidden) return;
    if (!r) { at(a); return; }   // (it went: back on the card)
    b.style.left = `${Math.round(r.right - 40)}px`; b.style.top = `${Math.round(r.top + 8)}px`;
  }
  document.addEventListener("pointerover", (e) => {
    if (!Desk.on || e.pointerType !== "mouse" || e.target === b || b.contains(e.target) || e.target.closest?.(".hover-card")) return;
    const a = e.target.closest?.(SEL);
    if (a && a === card) return;
    if (a && !Menu.isOpen() && has(a)) at(a); else hide();
  });
  document.addEventListener("scroll", hide, true);
  addEventListener("hashchange", hide);
  b.addEventListener("click", (e) => {
    e.preventDefault(); e.stopPropagation();
    const a = card, r = b.getBoundingClientRect();   // (where it is, before it hides)
    hide(); HoverCard.hide();
    if (!a?.isConnected) return;
    a.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: r.right, clientY: r.bottom + 2 }));
  });
  return { hide, over };
})();
// A computer: point at a card for a second and a bigger one comes up over it, as a streaming site's does: its picture
// (the title's logo on it), its name, what it is, its description and how far you got (what the 10-foot layout's focus
// pane shows: FocusPane's notes). A click on it opens the card, a right-click (or its ⋮) the card's menu; the pointer
// moving off it, the wheel or a key puts it away (the owner's pick, 2026-11-05)
const HoverCard = (() => {
  const SEL = "#view a.vcard[data-fp], #view a.tcard[data-fp]", WAIT = 1000;
  const el = document.createElement("div");
  el.className = "hover-card"; el.hidden = true; el.setAttribute("aria-hidden", "true");   // (the card under it is the link that's read out)
  el.innerHTML = `<div class="hc-art"><img class="hc-img" alt=""><img class="hc-logo" alt="" hidden><div class="hc-prog" hidden><span></span></div></div>
    <div class="hc-text"><div class="hc-title"></div><div class="hc-meta"></div><p class="hc-about"></p></div>`;
  let card = null, timer = 0, shownFor = null;
  const wanted = (a) => { const d = a && FocusPane.get(a.dataset.fp); return d?.art ? d : null; };
  function show(a) {
    const d = wanted(a);
    if (!d || !a.isConnected || Menu.isOpen() || !Desk.on) return;
    const pic = el.querySelector(".hc-img");
    pic.src = img(d.art, 544); pic.srcset = `${img(d.art, 1080)} 2x`;
    const logo = el.querySelector(".hc-logo");
    logo.hidden = !d.logo; if (d.logo) logo.src = img(d.logo, 544); else logo.removeAttribute("src");
    el.querySelector(".hc-title").textContent = d.title || "";
    el.querySelector(".hc-meta").textContent = d.meta || "";
    const ab = el.querySelector(".hc-about");
    ab.textContent = d.about || ""; ab.hidden = !d.about;
    const prog = el.querySelector(".hc-prog");
    prog.hidden = !(d.pos && d.dur);
    if (d.pos && d.dur) prog.firstElementChild.style.width = `${Math.min(100, Math.round(100 * d.pos / d.dur))}%`;
    if (!el.isConnected) document.body.append(el);
    // as wide as one and a half cards (a poster's: a picture's width), over the card's middle, inside the window
    const r = a.getBoundingClientRect(), pr = (a.querySelector(".thumb, .poster, .backdrop") || a).getBoundingClientRect();
    const w = Math.round(Math.min(440, innerWidth - 16, Math.max(300, r.width * 1.5)));
    el.style.width = `${w}px`; el.hidden = false;
    const h = el.offsetHeight, M = 8;
    const x = Math.max(M, Math.min(innerWidth - M - w, r.left + r.width / 2 - w / 2));
    const y = Math.max(M, Math.min(innerHeight - M - h, pr.top + pr.height / 2 - (w * 9 / 16) / 2));
    el.style.left = `${Math.round(x)}px`; el.style.top = `${Math.round(y)}px`;
    el.style.transformOrigin = `${Math.round(r.left + r.width / 2 - x)}px ${Math.round(pr.top + pr.height / 2 - y)}px`;
    el.classList.remove("in"); void el.offsetWidth; el.classList.add("in");
    shownFor = a;
    CardMore.over(a, el.querySelector(".hc-art").getBoundingClientRect());
  }
  function hide() {
    clearTimeout(timer); timer = 0; card = null;
    if (el.hidden) return;
    el.hidden = true;
    const a = shownFor; shownFor = null;
    if (a?.isConnected && a.matches(":hover")) CardMore.over(a, null);
  }
  document.addEventListener("pointerover", (e) => {
    if (!Desk.on || e.pointerType !== "mouse") return;
    if (el.contains(e.target) || e.target.closest?.(".card-more")) return;   // (on it, or on its ⋮: it stays)
    const a = e.target.closest?.(SEL);
    if (a && a === card) return;
    hide();
    if (a && wanted(a)) { card = a; timer = setTimeout(() => { timer = 0; if (card === a && a.matches(":hover")) show(a); }, WAIT); }
  });
  // (off the page: it goes)
  document.addEventListener("pointerout", (e) => { if (!e.relatedTarget && (card || shownFor)) hide(); });
  el.addEventListener("click", (e) => {
    const a = shownFor; hide();
    if (!a?.isConnected) return;
    if (e.ctrlKey || e.metaKey || e.shiftKey) { window.open(a.href, "_blank", "noopener"); return; }
    a.click();
  });
  el.addEventListener("auxclick", (e) => { if (e.button !== 1) return; const a = shownFor; hide(); if (a?.isConnected) window.open(a.href, "_blank", "noopener"); });
  el.addEventListener("mousedown", (e) => { if (e.button === 1) e.preventDefault(); });   // (no autoscroll)
  el.addEventListener("contextmenu", (e) => {
    const a = shownFor; hide();
    if (!a?.isConnected) return;
    const ev = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: e.clientX, clientY: e.clientY });
    a.dispatchEvent(ev);
    if (ev.defaultPrevented) e.preventDefault();   // (a card with a menu: that; else the browser's own)
  });
  document.addEventListener("pointerdown", (e) => { if (!el.contains(e.target) && !e.target.closest?.(".card-more")) hide(); }, true);
  document.addEventListener("wheel", hide, { capture: true, passive: true });
  document.addEventListener("scroll", hide, true);
  document.addEventListener("keydown", (e) => { if (!/^(Shift|Control|Meta|Alt)$/.test(e.key)) hide(); }, true);   // (Ctrl or ⌘ held for a new tab: it stays)
  addEventListener("hashchange", hide);
  addEventListener("resize", hide);
  addEventListener("blur", hide);
  return { hide, get card() { return shownFor; } };
})();
// an episode in a new tab: Ctrl or ⌘-click, or the middle button (a computer; an episode's a button, not a link)
const epKey = (b) => { const id = b.dataset.epid || (String(b.dataset.ep || "").includes(":") ? b.dataset.ep : ""); return id ? Titles.key("series", id) : null; };
function epNewTab(e) {
  const b = e.target.closest?.("#view .episodes [data-ep]"); const k = b && !b.disabled && epKey(b);
  if (!k) return;
  e.preventDefault(); e.stopPropagation();
  window.open(`${location.pathname}${location.search}#/play/${enc(k)}`, "_blank", "noopener");
}
document.addEventListener("click", (e) => { if (e.button === 0 && (e.ctrlKey || e.metaKey)) epNewTab(e); }, true);
document.addEventListener("auxclick", (e) => { if (e.button === 1) epNewTab(e); }, true);
document.addEventListener("mousedown", (e) => { if (e.button === 1 && e.target.closest?.("#view .episodes [data-ep]")) e.preventDefault(); }, true);   // (no autoscroll)

// ------------------------------------------------------------ library actions
async function setLike(v, liked) {
  try {
    await api("/api/tv/likes", { method: "POST", body: { video: v, liked } });
    liked ? state.likes.add(v.id) : state.likes.delete(v.id);
    toast(liked ? "Added to liked videos" : "Removed from liked videos");
  } catch (e) { toast(e.message); }
  Player.tellApp();
}
// subscriptions: Encore's own list (encore: true) and, when signed in, YouTube's (youtube: true)
async function setSub(c, on) {
  try {
    await api("/api/tv/subscriptions", { method: "POST", body: { channel: c, on } });
    const prev = state.subs.get(c.id);
    if (on) state.subs.set(c.id, { ...c, ...prev, encore: true, youtube: !!prev?.youtube });
    else if (prev?.youtube) state.subs.set(c.id, { ...prev, encore: false });
    else state.subs.delete(c.id);
    toast(on ? `Subscribed to ${c.title}` : `Unsubscribed from ${c.title}`);
  } catch (e) { toast(e.message); }
}
const ytOnly = (id) => { const s = state.subs.get(id); return !!s && s.youtube && !s.encore; };
function subButton(c) {
  const s = state.subs.get(c.id), on = !!s && (s.encore || s.youtube);
  const label = ytOnly(c.id) ? "Subscribed on YouTube" : on ? "Subscribed" : "Subscribe";
  return `<button class="btn ${on ? "" : "accent"} sub-btn" data-sub="${esc(c.id)}" aria-pressed="${on}">${label}</button>`;
}
function wireSub(root, c) {
  root.querySelector(`[data-sub="${CSS.escape(c.id)}"]`)?.addEventListener("click", async (e) => {
    const b = e.currentTarget;
    if (ytOnly(c.id)) { toast("You follow this channel on YouTube. Unsubscribe on YouTube to remove it.", 4500); return; }
    await setSub(c, !state.subs.get(c.id)?.encore);
    const had = document.activeElement === b;
    b.outerHTML = subButton(c); wireSub(root, c);
    if (had) root.querySelector(`[data-sub="${CSS.escape(c.id)}"]`)?.focus({ preventScroll: true });
  });
}
function pickPlaylist(videos) {
  const head = `<div class="menu-title">Save to playlist</div>`;
  Menu.show(head, [
    { label: "New playlist…", icon: "plList", run: async () => {
      const name = prompt("Name for the new playlist");
      if (!name?.trim()) return;
      try { await api("/api/tv/playlists", { method: "POST", body: { name: name.trim(), videos } }); toast(`Saved to ${name.trim()}`); await reloadPlaylists(); }
      catch (e) { toast(e.message); }
    } },
    ...state.playlists.map((p) => ({ label: p.name, icon: "plList", run: async () => {
      try { await api(`/api/tv/playlists/${p.id}`, { method: "POST", body: { add: videos } }); toast(`Saved to ${p.name}`); await reloadPlaylists(); }
      catch (e) { toast(e.message); }
    } })),
  ]);
}
// downloads: to this device as a file (the server makes it for you and forgets it: everyone), or kept on the server (admins)
function downloadMenu(v) {
  const on = state.server[v.id], admin = !!state.me?.is_admin;
  Menu.show(`<div class="menu-title">${esc(v.title)}</div>`, [
    ...(on ? [
      { label: "Save the server's copy to this device", icon: "phone", run: () => { location.href = `/api/tv/file/${enc(v.id)}?dl=1`; } },
      admin ? { label: `Remove from the server (${on}p)`, icon: "trash", danger: true, run: () => removeFromServer(v) } : null,
    ] : []),
    { title: on ? "Save a new copy to this device, in" : "Save to this device, in" },
    ...["1080", "720", "480", "360"].map((q) => ({ label: `${q}p`, icon: "phone", run: () => saveToDevice(v, q) })),
    ...(admin ? [
      { title: on ? "Download to the server again, in" : "Keep on the server (admins), in" },
      ...["1080", "720", "480", "360"].map((q) => ({ label: `${q}p`, icon: "server", run: () => downloadToServer([v], q) })),
    ] : []),
  ]);
}
async function removeFromServer(v) {
  // (with v.fmt only that copy: a live recording's part 2, or a download of the same video, stays)
  try {
    await api(`/api/tv/server-library/${enc(v.id)}${v.fmt ? `?fmt=${enc(v.fmt)}` : ""}`, { method: "DELETE" });
    if (v.fmt) { const { ids } = await api("/api/tv/server-library/ids").catch(() => ({ ids: {} })); if (ids[v.id]) state.server[v.id] = ids[v.id]; else delete state.server[v.id]; }
    else delete state.server[v.id];
    toast("Removed from the server"); return true;
  }
  catch (e) { toast(e.message); return false; }
}
// Save to this device, without it being kept on the server: the server fetches it into a temporary file,
// this device saves that as a file (Downloads), and the server deletes its copy.
const exportWatch = new Set();
async function saveToDevice(v, quality) {
  try {
    const { jobs } = await api("/api/tv/downloads", { method: "POST", body: { videos: [v], quality, to: "device" } });
    if (!jobs[0]) { toast("Couldn't start that"); return; }
    toast(state.me?.is_admin ? "Getting it ready on the server: it saves to this device when it's done (progress: Library → Downloads)"
      : "Getting it ready: it saves to this device when it's done. Keep Encore TV open until then.", 6000);
    watchExport(jobs[0]);
  } catch (e) { toast(e.message); }
}
// while the page is open, save the file the moment it's ready (otherwise it waits on Library → Downloads)
async function watchExport(id) {
  if (exportWatch.has(id)) return;
  exportWatch.add(id);
  // as long as the server keeps it (2 hours); a dropped connection meanwhile is waited out, not the end of it
  const until = Date.now() + 2 * 3600 * 1000;
  let misses = 0;
  try {
    while (Date.now() < until) {
      await new Promise((r) => setTimeout(r, 3000));
      let jobs;
      try { jobs = (await api("/api/tv/downloads")).jobs; misses = 0; } catch { if (++misses > 100) break; continue; }
      const j = jobs.find((x) => x.device && x.job === id);
      if (!j || j.state === "cancelled") return;
      if (j.state === "error") { toast(`Couldn't get “${j.track.title}”: ${j.error || "failed"}`, 6000); return; }
      if (j.ready) { saveExport(j); return; }
    }
    toast(state.me?.is_admin ? "Still not ready: it's on Library → Downloads when it is" : "That took too long to get ready. Try saving it again.", 6000);
  } finally { exportWatch.delete(id); }
}
function saveExport(j) {
  toast(`Saving “${j.track.title}” to this device…`, 4000);
  location.href = `/api/tv/export/${j.job}`;
}
async function downloadToServer(videos, quality) {
  try {
    const { jobs } = await api("/api/tv/downloads", { method: "POST", body: { videos, quality } });
    toast(jobs.some(Boolean) ? "Downloading to the server… (Library → Downloads)" : "Already on the server");
  } catch (e) { toast(e.message); }
}

async function reloadPlaylists() { state.playlists = (await api("/api/tv/playlists")).playlists; }

// ------------------------------------------------------------- sign in (from web/app.js)
// sign-in code, "Sign in a TV", app & updates, app lock, passkeys (web-shared/account.js)
const { TvCode, linkPanel, wireLink, Updates, registerAppCert, appLockPanel, wireAppLock, passkeyPanel, wirePasskeys } = AccountKit({
  $, esc, api, toast, store, state, get tvMode() { return tvMode; }, version: APP_VERSION, app: "tv", bridge: () => window.EncoreTVAndroid,
  menu: (head, items) => Menu.show(head, items),   // (the server's What's new, once after it updates)
  apkUrl: "/api/tv/android/apk", apkFor: "for phones, tablets and TV boxes", reload: () => location.reload(), start: (user) => start(user),
});

const Gate = (() => {
  const gate = $("#gate");
  const logo = $(".brand .logo").outerHTML;
  function app(on) {
    gate.hidden = on;
    for (const id of ["#topbar", "#view", "#bottom-nav"]) $(id).hidden = !on;
    document.body.classList.toggle("has-nav", on);
  }
  function form(kind, setupCode) {
    app(false);
    const setup = kind === "setup";
    // a TV has no keyboard: the code to enter on a phone comes first there (elsewhere: when asked for)
    const tvCodeBox = setup ? "" : `<div class="gate-code${tvMode ? " first" : ""}" id="gate-code"${tvMode ? "" : " hidden"}>
        <h2>Sign in with your phone</h2>
        <p class="muted small">On a phone or computer signed in to Encore TV, open Account → <b>Sign in a TV</b>, and enter:</p>
        <div class="code-big" id="gate-code-n">…</div>${tvMode ? '<p class="muted small">Or type your profile name and password below.</p>' : ""}</div>`;
    gate.innerHTML = `<form class="gate-box" id="gate-form" autocomplete="on">
      ${logo}<h1>${setup ? "Welcome to Encore TV" : "Who's watching?"}</h1>
      <p class="muted">${setup ? "Create the first profile. It becomes the admin, and can add profiles for everyone else." : "Sign in with your Encore profile (the same one as for music)."}</p>
      ${tvCodeBox}
      ${setup && setupCode ? '<label>Setup code (run: docker compose logs encore)<input class="field" name="code" required autocomplete="one-time-code"></label>' : ""}
      <label>Profile name<input class="field" name="username" required maxlength="32" autocomplete="username" autocapitalize="none"></label>
      <label>Password<input class="field" type="password" name="password" required minlength="${setup ? 8 : 1}" autocomplete="${setup ? "new-password" : "current-password"}"></label>
      ${setup ? '<label>Password again<input class="field" type="password" name="password2" required minlength="8" autocomplete="new-password"></label>' : ""}
      <button class="btn accent" type="submit">${setup ? "Create admin profile" : "Sign in"}</button>
      ${!setup && !tvMode && window.Passkey?.supported() ? `<button class="btn" type="button" id="gate-pk">Sign in with a passkey</button>` : ""}
      <div class="err" id="gate-err" role="alert"></div>
      ${setup ? "" : '<p class="muted small">No profile yet? Ask whoever runs this server to make you one.</p>'}
      ${setup || tvMode ? "" : '<button type="button" class="btn ghost small" id="gate-code-show">Sign in with a code from your phone</button>'}
      ${!setup && Who.known() ? '<button type="button" class="btn" id="gate-who">Pick a profile on this device</button>' : ""}
    </form>`;
    const f = $("#gate-form");
    $("#gate-who")?.addEventListener("click", () => Who.open());
    $("#gate-pk")?.addEventListener("click", async () => {
      $("#gate-err").textContent = "";
      try { const r = await Passkey.signIn(api); TvCode.stop(); start(r.user); } catch (er) { $("#gate-err").textContent = er.message; }
    });
    if (!setup) TvCode.begin();
    $("#gate-code-show")?.addEventListener("click", (e) => {
      e.target.hidden = true; const box = $("#gate-code"); box.hidden = false; f.append(box); TvCode.begin(true);
    });
    // the first box has the focus, so a remote has somewhere to start (on a TV nothing had it: the audit's change 33). On a
    // TV it's read-only until OK (TextLock), so no keyboard pops up by itself; a moment later, once TextLock has seen it,
    // and not over Who's watching? or anything else that took the focus meanwhile
    const first = f.querySelector("input");
    if (!tvMode) first.focus();
    else setTimeout(() => { const a = document.activeElement; if (first.isConnected && (!a || a === document.body)) first.focus({ preventScroll: true }); }, 0);
    f.onsubmit = async (e) => {
      e.preventDefault();
      const d = Object.fromEntries(new FormData(f));
      if (setup && d.password !== d.password2) { $("#gate-err").textContent = "The passwords don't match"; return; }
      f.querySelector("button").disabled = true;
      try {
        const r = await api(setup ? "/api/auth/setup" : "/api/auth/login", { method: "POST", body: d });
        TvCode.stop();
        start(r.user);
      } catch (er) { $("#gate-err").textContent = er.message; f.querySelector("button").disabled = false; }
    };
  }
  async function check() {
    let st;
    try { st = await api("/api/auth/state", { timeout: 8000 }); Features.set(st?.features); }
    catch {
      app(false); gate.innerHTML = `<div class="gate-box">${logo}<h1>Can't reach your server</h1><p class="muted">Check your connection, then try again.</p><button class="btn" id="gate-retry">Try again</button></div>`;
      $("#gate-retry").onclick = () => location.reload();
      $("#gate-retry").focus();   // (OK on a remote tries again: nothing had the focus, the audit's change 33)
      return;
    }
    state.musicUrl = st.music_url || null;
    if (st.version && st.version !== APP_VERSION) navigator.serviceWorker?.getRegistration("/").then((r) => r?.update()).catch(() => {});
    if (await Who.boot(st)) return;   // (a TV locked to a kids profile: back into it, and the page again)
    if (st.user && await NewLook.open(false, Who.asking())) return;   // (0.2.278: the app opens at the new look on this device; 0.2.279: Who's watching? there, when it asks)
    if (st.user) { window.SiteLock?.arm(api); start(st.user); }
    else form(st.setup_needed ? "setup" : "login", st.setup_code);
    Who.after();   // (Who's watching?, on a TV box with more than one profile, as the app starts)
  }
  function signedOut() {
    if (!state.me) return;
    state.me = null; Player.stop(); Screen.stop(); form("login");
  }
  return { check, app, signedOut, form };
})();

// ------------------------------------------------------------ this device's settings, kept on the server
// In the app, what's kept on the device (the app's Player controls, darken, frame rate, audio delay, pause when the TV
// is off; the page's card layout, focus pane, captions, HDR, and the profile's quality, speed, Autoplay, Hide watched,
// Sound for YouTube, version picks…) is saved on the server too, under the device: the app's key for it, which a
// reinstall keeps. A reinstall gets it all back; a new box takes the profile's newest other TV's, all but the audio
// delay (that's the other TV's receiver). (The owner, 2026-11-04: a reinstall had reset the box's player controls.)
const DeviceSettings = (() => {
  const DEVICE = ["tv.cc", "tv.cards", "tv.focusPane", "tv.hdr"];
  const MINE = ["quality", "speed", "autoplay", "hideWatched", "verFilter", "sound:yt", "searchSrc", "tv.subshift"];
  const MINE_PREFIX = ["ver:", "like:"];
  const B = () => window.EncoreTVAndroid;
  let dev = "", last = "", timer = 0, started = false;   // (dev: set once this install has been checked; nothing is saved before)
  const key = () => { try { const k = B()?.deviceKey?.() || ""; return /^[0-9a-f]{32}$/.test(k) ? k : ""; } catch { return ""; } };
  const mine = (sub) => MINE.includes(sub) || MINE_PREFIX.some((p) => sub.startsWith(p));
  const has = (k) => store.get(k, undefined) !== undefined;
  // the new look's own device settings (its names in "encore.next.kept"), kept as "tv.nl.<name>": both pages save this
  const nlKeys = () => { const l = store.get("encore.next.kept", []); return Array.isArray(l) ? l.filter((k) => typeof k === "string") : []; };
  const nlAs = (k) => { const n = k.startsWith("aiostreams-web-") ? k.slice(15) : ""; return /^[A-Za-z0-9_.-]{1,37}$/.test(n) ? `tv.nl.${n}` : null; };
  const nlFrom = (k) => { const n = k.startsWith("tv.nl.") ? k.slice(6) : ""; return /^[A-Za-z0-9_.-]{1,37}$/.test(n) ? `aiostreams-web-${n}` : null; };
  // and the new look's switch on this device, with its player's (a reinstall opens the new look again)
  const SWITCH = { "tv.encore.newLook": "encore.newLook", "tv.encore.next.appPlayer": "encore.next.appPlayer" };
  function snapshot() {
    const page = {}, pre = ukey("");
    for (const k of DEVICE) if (has(k)) page[k] = store.get(k);
    for (const k of nlKeys()) { const as = nlAs(k); if (as && has(k)) page[as] = store.get(k); }
    for (const [as, k] of Object.entries(SWITCH)) if (has(k)) page[as] = store.get(k);
    let keys = [];
    try { keys = Object.keys(localStorage); } catch { /* none to read */ }
    for (const k of keys) {   // (only keys the server keeps: an odd one would cost the rest)
      const sub = k.startsWith(pre) ? k.slice(pre.length) : "";
      if (sub && mine(sub) && /^[A-Za-z0-9_.:@-]{1,160}$/.test(sub) && has(k)) page[`u:${sub}`] = store.get(k);
    }
    let app = {};
    try { app = JSON.parse(B()?.deviceSettings?.() || "{}") || {}; } catch { app = {}; }
    return { page, app };
  }
  async function save() {
    clearTimeout(timer); timer = 0;
    if (!dev || !state.me) return;
    let name = "TV";
    try { name = B()?.deviceName?.() || "TV"; } catch { /* older app */ }
    const body = { device: dev, name, ...snapshot() };
    // (64 KB at most: the version picks go first)
    if (JSON.stringify(body).length > 60000) body.page = Object.fromEntries(Object.entries(body.page).filter(([k]) => !/^u:(ver|like):/.test(k)));
    const j = JSON.stringify(body);
    if (j === last) return;
    try { await api("/api/tv/device-settings", { method: "POST", body }); last = j; } catch { /* next time */ }
  }
  const soon = () => { if (dev && !timer) timer = setTimeout(save, 3000); };
  const watched = (k) => !!dev && (DEVICE.includes(k) || (k.startsWith(ukey("")) && mine(k.slice(ukey("").length))));
  // what was kept goes back where this install has nothing of its own; the app's own only on a fresh install
  function restore(s, fresh) {
    let n = 0;
    const pre = ukey("");
    for (const [k, v] of Object.entries(s.page || {})) {
      const to = k.startsWith("u:") ? (mine(k.slice(2)) ? pre + k.slice(2) : null)
        : !fresh ? null : DEVICE.includes(k) ? k : SWITCH[k] || nlFrom(k);
      if (!to || has(to)) continue;
      store.set(to, v);
      n++;
    }
    const own = { ...(s.app || {}) };
    if (s.other) delete own.audio_delay_ms;   // (another TV's: its receiver's delay, not this one's)
    if (fresh && Object.keys(own).length) {
      try { B()?.setDeviceSettings?.(JSON.stringify(own)); n++; } catch { /* older app */ }
    }
    return n;
  }
  async function start() {
    if (started) return;
    const k = key();
    if (!k || !state.me) return;
    started = true;
    // (a fresh install saves nothing until it's been asked: its empty settings must never go over the kept ones)
    const fresh = store.get("tv.device", "") !== k, mineFresh = store.get(ukey("device"), "") !== k;
    if (fresh || mineFresh) {
      let s;
      try { s = (await api(`/api/tv/device-settings?device=${k}`)).settings; } catch { started = false; return; }   // (asked again next time)
      store.set("tv.device", k);
      store.set(ukey("device"), k);
      if (s && store.get("tv.device", "") === k && restore(s, fresh)) {   // (storage that keeps nothing: no reload, ever)
        store.set("tv.deviceBack", s.other ? "other" : "this");
        location.reload();   // (every page and the player start again with them)
        return;
      }
    }
    dev = k;
    const back = store.get("tv.deviceBack", "");
    if (back) {
      store.del("tv.deviceBack");
      setTimeout(() => toast(back === "other" ? "Settings from your other TV are on this one" : "This TV's settings are back"), 1200);
    }
    save();
    setInterval(save, 10 * 60 * 1000);   // (the app's own, like the audio delay set in the player, come along with this)
    document.addEventListener("visibilitychange", () => { if (document.hidden) save(); });
  }
  return { start, soon, watched, save, snapshot };
})();
{   // every change to one of them is saved a few seconds later
  const set = store.set;
  store.set = (k, v) => { set(k, v); if (DeviceSettings.watched(k)) DeviceSettings.soon(); };
}

async function start(user) {
  state.me = user;
  if (user.features) Features.set(user.features);   // (signing in: what's switched on for this profile)
  Gate.app(true);
  $$('[data-nav="watch"]').forEach((a) => { a.hidden = !Features.has("tv_addons") && !Features.has("tv_anime"); });
  drawAvatar();
  try { await refreshMine(); } catch { /* the pages say what's wrong */ }
  route();
  Screen.start();   // a TV box (or a device switched on in Account) listens for its profile's phones
  document.body.classList.toggle("kid", !!user.kid);   // (a kids profile: what it can't use is hidden; the server refuses it anyway)
  if (!user.kid) Alerts.start();   // new episodes and videos: the badge on New (top bar)
  LiveRemind.start();   // a Live TV programme reminded of: a note with Watch now at its start
  Titles.syncPicks();   // a show's audio and subtitles, as picked on the profile's other devices
  document.addEventListener("visibilitychange", () => { if (!document.hidden) Titles.syncPicks(); });
  // (playing counts as use; so does controlling a TV: the notification's and lock screen's Play / Pause go through this page)
  PinLock.start({ playing: () => (!!Player.current && !Player.engine.paused) || !!Cast.screen, tv: tvMode, onUnlock: () => route(), signedOut: () => location.reload() });
  Cast.resume().then(() => TypeNote.pending());    // this phone was playing on a TV (and a reply typed meanwhile in the typing notification)
  $("#top-cast").hidden = tvMode;   // phones and computers: pick a TV before the video
  $("#top-cast").onclick = () => castFirst();
  Updates.load().then(() => Updates.afterUpdate());   // a dot on the avatar when a new app (or, for admins, server) is ready; What's new after the server updated
  if (!user.kid) registerAppCert(user);
  Kids.phoneAsks();   // (the phone app: their kids' asks as notifications, with Yes and No)
  DeviceSettings.start();   // (the app: this device's settings back after a reinstall, and kept on the server)
}
async function signOut() {
  try { await api("/api/auth/logout", { method: "POST" }); } catch { /* ignore */ }
  if (Who.locked() && (await Who.again())) return;   // (a TV locked to a kids profile: back into it)
  Player.stop();
  Screen.stop();
  Cast.end();
  state.me = null;
  Gate.form("login");
}
function drawAvatar() {
  const a = $("#avatar"), yt = state.me?.youtube;
  a.innerHTML = yt?.thumb && !textOnly() ? `<img src="${img(yt.thumb, 60)}" alt="">` : esc((state.me?.username || "?").slice(0, 1).toUpperCase());
  a.title = state.me ? state.me.username : "";
  Updates.badge();
}

// --------------------------------------------------------- search box (from web/app.js)
const Search = (() => {
  // the suggestion lists that are open: the app is told, so its Back button comes to the page (to close
  // the list) instead of leaving the app
  const open = new Set();
  const tell = () => BackWant.set("search", open.size > 0);
  function attach(input, list, formEl, src = null) {
    let t = null, seq = 0;
    const yt = () => (src || SearchSrc.now()) === "yt";   // (suggestions are YouTube's: only for a YouTube search)
    const hide = () => { list.hidden = true; };
    new MutationObserver(() => {
      if (list.hidden) open.delete(list); else open.add(list);
      tell();
    }).observe(list, { attributes: true, attributeFilter: ["hidden"] });
    input.addEventListener("input", () => {
      clearTimeout(t);
      const q = input.value.trim();
      if (!q || !yt()) { hide(); return; }
      t = setTimeout(async () => {
        const my = ++seq;
        try {
          const { suggestions } = await api(`/api/tv/suggest?q=${enc(q)}`);
          if (my !== seq || input.value.trim() !== q) return;
          list.innerHTML = suggestions.map((s) => `<li><button type="button" data-s="${esc(s)}">${svg("search")}<span>${esc(s)}</span></button></li>`).join("");
          list.hidden = !suggestions.length || document.activeElement !== input;
        } catch { hide(); }
      }, 180);
    });
    list.addEventListener("mousedown", (e) => e.preventDefault());
    list.addEventListener("click", (e) => { const b = e.target.closest("[data-s]"); if (b) go(b.dataset.s); });
    // it goes when the focus leaves both the box and the list (not when it moves onto a suggestion)
    const away = () => setTimeout(() => { if (document.activeElement !== input && !list.contains(document.activeElement)) hide(); }, 150);
    input.addEventListener("blur", away);
    list.addEventListener("focusout", away);
    // the TV remote (and the keyboard): Down into the suggestions, Up/Down along them, Up from the
    // first back to the box (kept here: the page's own arrow moves would jump past the list)
    const items = () => [...list.querySelectorAll("[data-s]")];
    const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape") hide();
      else if (e.key === "ArrowDown" && !list.hidden && items().length) { stop(e); items()[0].focus({ preventScroll: true }); }
    });
    list.addEventListener("keydown", (e) => {
      const all = items(), i = all.indexOf(document.activeElement);
      if (i < 0) return;
      if (e.key === "ArrowDown") { stop(e); all[i + 1]?.focus({ preventScroll: true }); }
      else if (e.key === "ArrowUp") { stop(e); (all[i - 1] || input).focus({ preventScroll: true }); }
      else if (e.key === "ArrowLeft" || e.key === "ArrowRight") stop(e);
      else if (e.key === "Escape") { stop(e); input.focus({ preventScroll: true }); hide(); }
    });
    formEl.addEventListener("submit", (e) => { e.preventDefault(); go(input.value); });
    function go(q) {
      q = q.trim(); if (!q) return;
      hide(); input.blur();
      const s = src || SearchSrc.now();
      location.hash = `#/search?q=${enc(q)}${s ? `&s=${s}` : ""}`;
    }
  }
  // Back (the remote): close the open suggestions and move out of the search; true if there were some
  function back() {
    if (!open.size) return false;
    for (const l of [...open]) l.hidden = true;
    if (document.activeElement?.closest?.(".sugg, .top-search, form")) document.activeElement.blur();
    const first = $$("#view a.vcard, #view .chip, #view a").find((x) => x.getBoundingClientRect().width > 0);
    (first || document.body).focus?.({ preventScroll: true });
    return true;
  }
  return { attach, back };
})();
Search.attach($("#top-q"), $("#top-sugg"), $("#top-search"));

// ---------------------------------------------------------------- what this device decodes
// Sent with every play request (?caps=), so the server builds a manifest of one codec this device
// decodes in hardware ("powerEfficient"), no bigger than its screen. Asked once, remembered.
// Nothing in hardware at all (some desktop Linux browsers): what it plays smoothly, up to 1080p30.
// Inside the Android app the app answers (EncoreTVAndroid.decoders) once it knows how.
const Caps = (() => {
  const KEY = "tv.caps.v1";
  const TIERS = [144, 240, 360, 480, 720, 1080, 1440, 2160];
  const PROBE = {
    av1: ["video/mp4", (h) => `av01.0.${h > 1440 ? "12" : h > 1080 ? "09" : "08"}M.08`],
    vp9: ["video/webm", (h) => `vp09.00.${h > 1440 ? "51" : h > 1080 ? "50" : "41"}.08`],
    h264: ["video/mp4", (h) => (h > 1080 ? "avc1.640033" : "avc1.64002A")],
  };
  const RATE = { 2160: 20e6, 1440: 10e6, 1080: 5e6, 720: 2.5e6 };
  // the biggest picture worth fetching: the screen's real pixels, for a 16:9 video
  function screenCap() {
    const w = Math.max(screen.width, screen.height) * (devicePixelRatio || 1), h = Math.min(screen.width, screen.height) * (devicePixelRatio || 1);
    const need = Math.min(h, (w * 9) / 16);
    const t = TIERS.find((x) => x >= need - 8) || 2160;
    // phones: 1440p too, to pick in Quality (Auto still plays the player's size)
    return matchMedia("(pointer: coarse)").matches && !tvMode ? Math.max(t, 1440) : t;
  }
  async function info(type, codecs, h, fps) {
    try {
      return await navigator.mediaCapabilities.decodingInfo({ type: "media-source",
        video: { contentType: `${type}; codecs="${codecs}"`, width: Math.round((h * 16) / 9), height: h, framerate: fps, bitrate: RATE[h] } });
    } catch { return { supported: false }; }
  }
  async function probe() {
    const cap = screenCap(), hw = [], soft = [];
    for (const [fam, [type, codec]] of Object.entries(PROBE)) {
      let best = null, bestSoft = null;
      for (const h of [2160, 1440, 1080, 720].filter((x) => x <= Math.max(cap, 720))) {
        for (const fps of [60, 30]) {
          const r = await info(type, codec(h), h, fps);
          if (r.supported && r.smooth && r.powerEfficient && !best) best = [Math.min(h, cap), fps];
          if (r.supported && !bestSoft && h <= 1080 && fps === 30) bestSoft = [Math.min(h, cap), 30];
        }
        if (best) break;
      }
      if (best) hw.push(`${fam}:${best[0]}p${best[1]}`);
      else if (bestSoft) soft.push(`${fam}:${bestSoft[0]}p${bestSoft[1]}`);
    }
    let opus = false;
    try { opus = (await navigator.mediaCapabilities.decodingInfo({ type: "media-source",
      audio: { contentType: 'audio/webm; codecs="opus"', channels: 2, bitrate: 128000, samplerate: 48000 } })).supported; } catch { /* no */ }
    const list = hw.length ? hw : soft;
    return { caps: list.concat(opus && list.length ? ["opus"] : []).join(","), hardware: hw.length > 0, screen: cap };
  }
  let ready = null;
  // HDR (the app says when the screen and decoder take HDR10): on unless turned off on this device
  const HDR_KEY = "tv.hdr";
  const native = () => { try { return typeof window.EncoreTVAndroid?.decoders === "function" ? window.EncoreTVAndroid.decoders() || "" : ""; } catch { return ""; } };
  const hdrCapable = () => /hdr:/.test(native());
  const hdrOn = () => store.get(HDR_KEY, true) !== false;
  function get() {
    const B = window.EncoreTVAndroid;
    if (B) {   // the app knows its decoders; older apps don't say (H.264, as before)
      const caps = native().split(",").filter((c) => c && (hdrOn() || !/hdr:/.test(c))).join(",");
      return Promise.resolve({ caps, hardware: true });
    }
    if (!navigator.mediaCapabilities) return Promise.resolve({ caps: "" });
    const saved = store.get(KEY, null);
    if (saved && saved.ua === navigator.userAgent && saved.screen === screenCap()) return Promise.resolve(saved);
    return (ready ||= probe().then((r) => { store.set(KEY, { ...r, ua: navigator.userAgent }); return r; }).catch(() => ({ caps: "" })));
  }
  return { get, forget: () => { store.del(KEY); ready = null; }, hdrCapable, hdrOn, setHdr: (on) => store.set(HDR_KEY, !!on) };
})();

// ------------------------------------------------------- getting videos ready early
// A video you rest on (a tile focused on a TV for a moment, or pointed at with a mouse), and the
// next one near the end of a video, are looked up ahead, so they start at once. The server does
// at most one at a time and 10 every 10 minutes (YouTube isn't asked about everything you pass).
const Prefetch = (() => {
  const done = new Set();
  let timer = null;
  async function go(id) {
    if (!id || done.has(id) || Player.current?.id === id || textOnly()) return;
    done.add(id);
    if (done.size > 300) done.clear();
    try {
      const { caps } = await Caps.get();
      await api(`/api/tv/prefetch/${enc(id)}${caps ? `?caps=${enc(caps)}` : ""}`, { method: "POST", body: {} });
    } catch { /* only a head start */ }
  }
  const idOf = (el) => { const m = (el?.getAttribute?.("href") || "").match(/^#\/watch\/([^?]+)/); return m ? decodeURIComponent(m[1]) : null; };
  function soon(id, ms) { clearTimeout(timer); if (id) timer = setTimeout(() => go(id), ms); }
  document.addEventListener("focusin", (e) => { if (tvMode) soon(idOf(e.target.closest?.("a.vcard")), 900); });
  document.addEventListener("pointerover", (e) => { if (e.pointerType === "mouse") soon(idOf(e.target.closest?.("a.vcard")), 450); });
  return { go };
})();

// ---------------------------------------------------------------- playback
// Two engines with the same few methods: the browser (shaka-player + <video>, and an
// <audio> for listening with the screen off), and the Android app's own player.
const WebEngine = (() => {
  const video = $("#video"), audio = $("#audio");
  let sp = null, plan = null, audioOnly = false;
  let loads = 0, heldQ = null;   // (a video loading in shaka: its number; a quality picked meanwhile)
  const cb = {};
  const media = () => (audioOnly ? audio : video);
  for (const el of [video, audio]) {
    el.addEventListener("ended", () => { if (el === media()) cb.ended?.(); });
    el.addEventListener("timeupdate", () => { if (el === media()) cb.time?.(); });
    for (const t of ["play", "pause", "playing", "waiting"]) el.addEventListener(t, () => { if (el === media()) cb.state?.(); });
    el.addEventListener("waiting", () => { if (el === media()) cb.buffering?.(true); });
    el.addEventListener("playing", () => { if (el === media()) cb.buffering?.(false); });
    // a file played as it is (a movie's or an episode's version): its errors (shaka reports its own)
    el.addEventListener("error", () => {
      if (el !== media() || !plan || plan.type === "dash" || plan.type === "hls" || !el.getAttribute("src")) return;
      cb.error?.(el.error?.code === 4 ? "This version wouldn't play here" : `couldn't play this version (${el.error?.message || "error " + (el.error?.code || "")})`);
    });
  }
  // a quality: h (none: Auto). fresh: the person just picked it (show it now, dropping what's buffered); otherwise (a
  // page drawn again, the video back from the corner) only if it isn't what's playing already
  function setQuality(h, fresh = false) {
    if (!sp) return;
    if (loads) { heldQ = [h, fresh || !!heldQ?.[1]]; return; }   // (a video still loading: once it's in)
    if (!h) { if (!sp.getConfiguration().abr.enabled) sp.configure({ abr: { enabled: true } }); return; }
    try {
      const tracks = sp.getVariantTracks(), active = tracks.find((x) => x.active);
      if (!fresh && active?.height === h && !sp.getConfiguration().abr.enabled) return;
      const t = tracks.filter((x) => x.height === h).sort((a, b) => b.bandwidth - a.bandwidth)[0];
      if (t) { sp.configure({ abr: { enabled: false } }); sp.selectVariantTrack(t, fresh); }
    } catch (e) { console.warn("quality", e); }   // (the video went meanwhile: the next one gets it as it loads)
  }
  async function shakaPlayer() {
    if (sp) return sp;
    if (!window.shaka) throw new Error("The video player didn't load");
    shaka.polyfill.installAll();
    if (!shaka.Player.isBrowserSupported()) return null;
    sp = new shaka.Player();
    await sp.attach(video);
    // abr.restrictToElementSize: "Auto" never fetches a bigger picture than the player shows (less data, less power)
    sp.configure({ streaming: { bufferingGoal: 40, rebufferingGoal: 2, retryParameters: { maxAttempts: 4, timeout: 30000 } },
      abr: { restrictToElementSize: true } });
    sp.addEventListener("error", (e) => cb.error?.(e.detail?.message || `video error ${e.detail?.code || ""}`));
    return sp;
  }
  return {
    on: (name, f) => { cb[name] = f; },
    async load(p, startAt) {
      plan = p; audioOnly = false;
      audio.pause(); audio.removeAttribute("src");
      const player = p.type === "dash" || p.type === "hls" ? await shakaPlayer() : null;
      // live: start at the live edge (null); HLS by its type, the address doesn't say. A quality picked meanwhile waits for
      // it (switching while shaka changes videos threw inside it: "Cannot read properties of null")
      if (player) {
        const mine = ++loads;
        try { await player.load(p.url, p.live ? null : startAt || 0, p.type === "hls" ? "application/x-mpegurl" : undefined); }
        finally { if (mine === loads) { loads = 0; const q = heldQ; heldQ = null; if (q && plan === p) setQuality(...q); } }
      } else {
        if (sp) await sp.unload();
        video.src = p.type === "dash" ? p.audio : p.url;   // old browser without MSE: at least the sound (Safari plays HLS itself)
        if (!p.live) video.currentTime = startAt || 0;
      }
      // (autoplay refused: fine, it waits for Play; a file that won't load at all: the player hears it, as a failed start)
      return video.play().catch(() => {
        const err = !player && video.error;
        if (err) throw new Error(err.code === 4 ? "This version wouldn't play here" : `couldn't play this version (${err.message || "error " + err.code})`);
      });
    },
    // (a movie's or an episode's sound alone while a phone's screen is off: WebSound.background)
    play: () => (WebSound.away ? WebSound.awayPlay(true) : media().play().catch(() => {})),
    pause: () => (WebSound.away ? WebSound.awayPlay(false) : media().pause()),
    get paused() { return (WebSound.away ? WebSound.el : media()).paused; },
    get buffering() { const m = WebSound.away ? WebSound.el : media(); return m.readyState < 3 && !m.paused; },
    get time() { return WebSound.away ? WebSound.awayTime : media().currentTime || 0; },
    set time(v) { if (WebSound.away) WebSound.awayTo(v); else media().currentTime = v; },
    relay: (name, ...a) => cb[name]?.(...a),   // (WebSound's events while it plays alone)
    get duration() { return plan?.live ? 0 : media().duration || 0; },
    get live() { return !!plan?.live; },
    // what can be seeked to: the whole video, or for a live stream the part YouTube keeps (DVR)
    seekRange() {
      if (sp && plan?.live) { const r = sp.seekRange(); return { a: r.start, b: r.end }; }
      const v = media(); return { a: 0, b: plan?.live && v.seekable.length ? v.seekable.end(v.seekable.length - 1) : v.duration || 0 };
    },
    qualities: () => (sp && plan?.type === "dash" ? plan.heights.slice().reverse() : []),
    fps: (h) => (plan?.qualities || []).filter((q) => q.height === h).reduce((m, q) => Math.max(m, q.fps), 30),
    get codec() { return plan?.codec || ""; },
    playingHeight: () => { try { return sp?.getVariantTracks().find((t) => t.active)?.height || 0; } catch { return 0; } },
    setQuality: (h, fresh) => setQuality(h, fresh),
    // captions (from the manifest; off until picked)
    // (shaka 5: the selected text track is the one shown; none selected = off)
    captions: () => { try { return sp ? sp.getTextTracks().map((t) => ({ id: t.id, label: t.label || t.language, active: !!t.active })) : []; } catch { return []; } },
    setCaptions(id) {
      if (!sp) return;
      const t = sp.getTextTracks().find((x) => x.id === id);
      try { sp.selectTextTrack(t || null); } catch (e) { console.warn("captions", e); }
    },
    // phone screen off / app in the background: carry on with just the sound
    // (a movie's or an episode's version has no sound-only stream: its sound from the server instead, WebSound.background)
    setAudioOnly(on) {
      if (!plan?.audio) { if (plan && !plan.live) WebSound.background(!!on); return; }
      if (on === audioOnly) return;
      const t = media().currentTime, playing = !media().paused;
      if (on) { audio.src = plan.audio; audio.currentTime = t; video.pause(); if (playing) audio.play().catch(() => {}); }
      else { video.currentTime = audio.currentTime || t; audio.pause(); if (playing) video.play().catch(() => {}); }
      audioOnly = on;
    },
    get audioOnly() { return audioOnly || WebSound.away; },
    get hasAudio() { return !!plan?.audio; },   // (a sound-only stream to switch to)
    // what's really playing (Stats), as the app's (QualityMenu.stats)
    stats() {
      const el = media(), out = [];
      let t = null, est = 0;
      try { t = sp && plan && plan.type !== "progressive" ? sp.getVariantTracks().find((x) => x.active) : null; est = sp && t ? sp.getStats().estimatedBandwidth || 0 : 0; } catch { /* (between videos) */ }
      out.push(`Picture: ${audioOnly ? "off (sound only)" : video.videoWidth ? `${video.videoWidth} × ${video.videoHeight}` : "not yet"}${t?.frameRate ? ` at ${Math.round(t.frameRate)} fps` : ""}`);
      if (t) {
        const kbps = Math.round((t.videoBandwidth || t.bandwidth || 0) / 1000);
        out.push(`Stream: ${t.width} × ${t.height}, ${t.videoCodec || "?"}${kbps ? `, ${kbps.toLocaleString()} kbps` : ""}`);
        if (t.audioCodec) out.push(`Sound: ${t.audioCodec}${t.channelsCount ? `, ${t.channelsCount} channels` : ""}`);
      }
      const p = plan?.version;   // (a movie's or an episode's version: its own file, as it is)
      if (p) {
        out.push(`Version: ${[p.height ? (p.height >= 2160 ? "4K" : `${p.height}p`) : "", (p.codec || "").toUpperCase(), (p.container || "").toUpperCase(), p.size ? fmtBytes(p.size) : ""].filter(Boolean).join(" · ") || "its file, as it is"}`);
        out.push(`Sound: ${[(p.audio || "").toUpperCase(), p.channels].filter(Boolean).join(" ") || "as the file has it"}${plan.borrowed ? " (the English one plays in the Encore TV app)" : ""}`);
      }
      out.push(`Colours: ${plan?.hdr ? "HDR" : "SDR"}${plan?.hdr ? `; this screen ${matchMedia("(dynamic-range: high)").matches ? "shows HDR" : "doesn't show HDR"}` : ""}`);
      const b = el.buffered, now = el.currentTime || 0;
      let ahead = 0;
      for (let i = 0; i < b.length; i++) if (b.start(i) <= now + 0.5 && b.end(i) > now) ahead = b.end(i) - now;
      out.push(`Loaded ahead: ${Math.round(ahead)} s`);
      try { const q = video.getVideoPlaybackQuality?.(); if (q?.totalVideoFrames) out.push(`Frames dropped: ${q.droppedVideoFrames.toLocaleString()} of ${q.totalVideoFrames.toLocaleString()}`); } catch { /* (an older browser) */ }
      if (est) out.push(`Connection speed (the player's estimate): ${(est / 1e6).toFixed(1)} Mbps`);
      return out;
    },
    async stop() { WebSound.detach(); video.pause(); audio.pause(); audio.removeAttribute("src"); if (sp) await sp.unload().catch(() => {}); else video.removeAttribute("src"); plan = null; },
    showVideo() { /* the <video> is part of the page */ },
  };
})();

// Inside the Encore TV Android app the phone's player plays (screen off, notification, TV boxes).
const NativeEngine = window.EncoreTVAndroid ? (() => {
  const B = window.EncoreTVAndroid;
  const cb = {};
  let s = { pos: 0, dur: 0, playing: false, heights: [] }, cur = null, seekAt = 0;
  const abs = (u) => new URL(u, location.href).href;
  window.__encoreTVNative = (json) => {
    let m; try { m = JSON.parse(json); } catch { return; }
    if (m.type === "state" && m.id === cur) {
      if (!!m.buffering !== !!s.buffering) cb.buffering?.(!!m.buffering);
      const keepPos = Date.now() - seekAt < 800;
      s = { ...s, ...m, pos: keepPos ? s.pos : m.pos };
      cb.state?.(); cb.time?.();
    } else if (m.type === "ended" && m.id === cur) cb.ended?.();
    else if (m.type === "advanced" && m.from === cur) cb.advanced?.(m.from, m.to);   // out of sight, the app started the next one itself
    else if (m.type === "error" && m.id === cur) cb.error?.(m.message || "couldn't play this video");
    else if (m.type === "borrow" && m.id === cur) cb.borrow?.();   // (the app's Audio menu: English from another version)
    else if (m.type === "command" && m.name === "leave") Player.leaving(m);   // (Back on Home, twice: the app is left)
    else if (m.type === "command") cb.command?.(m.name, m);
    else if (m.type === "quality" && Number.isInteger(m.height)) store.set(ukey("quality"), m.height);   // picked on the app's player
    else if (m.type === "tracks" && m.id === cur) Titles.remember(Player.current, m);   // audio or subtitles picked on the app's player
    else if (m.type === "tracklist") appTracks = m;   // its sound tracks and subtitles, for a phone controlling this TV (the screen's state)
    else if (m.type === "picture" && m.id === cur) Titles.remember(Player.current, { picture: m.mode });   // picture size, likewise
    else if (m.type === "stillwatching") Still.answer(m);   // the app's "Still watching?": Keep watching or Stop
    else if (m.type === "subshift" && m.id === cur) SubShift.set(Player.castable()?.version, m.ms);   // Subtitle timing on the app's player
    else if (m.type === "upnext") UpNext.answer(m);   // the app's Up next card: Play now, Cancel, or its countdown ran out
    else if (m.type === "sleep") Sleep.fromApp(m);   // the app's Sleep timer list, or its fade finished
    else if (m.type === "sound" && m.id === cur && m.sound) { Sound.remember(Player.current, m.sound); Controls.tick?.(); }   // Sound, on the app's player
    else if (m.type === "hdr") cb.command?.("hdr", m);   // the HDR switch on the app's player
    else if (m.type === "stall" && m.id === cur) cb.stall?.(m.why);   // stuck loading: the app started it again
    else if (m.type === "cast") window.dispatchEvent(new CustomEvent("encore-cast", { detail: m }));   // the notification, while casting
    else if (m.type === "typereply" || m.type === "typeopen") TypeNote.fromApp(m);   // the typing notification: its reply, or its tap
    else if (m.type === "ccpos" && typeof m.x === "number" && typeof m.y === "number") CC.fromApp(m.x, m.y);   // moved on the app's player
  };
  const call = (fn, ...a) => { try { return B[fn](...a); } catch (e) { console.warn("native", fn, e); return null; } };
  // what the app's play() takes
  const playJson = (p, startAt, d) => ({ id: d.id, kind: p.type, live: !!p.live, url: abs(p.url), audio: p.audio ? abs(p.audio) : "", mime: p.mime || "",
    title: d.title, channel: d.channel?.name || "", art: d.thumb ? abs(img(d.thumb, 1080)) : "",
    duration: d.duration || 0, startMs: p.live ? -1 : Math.round((startAt || 0) * 1000),
    sound: Sound.forItem(d),   // (Sound: what this show / movie / YouTube plays with; older apps leave it)
    // a movie or an episode: its subtitles (through the server, WebVTT), and which audio and subtitles to start with
    ...(p.addon ? { subtitles: (p.subtitles || []).map((x) => ({ id: x.id, lang: x.lang, label: Titles.subLabel(x), url: abs(x.url) })),
      borrowed: p.borrowed ? { audio: abs(p.borrowed.audio), label: p.borrowed.label } : null,   // (English sound from another version: borrow.py)
      lend: p.lend ? { label: /^(queued|waiting|reading|aligning)$/.test(p.lend.state) ? `English from ${p.lend.from}: getting it ready…` : `English from ${p.lend.from}…` } : null,
      tracks: { audio: p.tracks?.audio || ["en"], subs: p.tracks?.subs || "smart",
        remember: (({ sound, ...r }) => (p.borrowed && r.audio && !/^en/.test(r.audio) ? (({ audio, ...x }) => x)(r) : r))(p.remember || {}) },   // eslint-disable-line no-unused-vars
      picture: p.remember?.picture || "fit", subShift: SubShift.get(p.version?.v) } : {}) });
  const took = (p, startAt, d) => {   // (this page's idea of what plays, and the app's time bar's chapters and pictures)
    cur = d.id; s = { pos: startAt || 0, dur: d.duration || 0, playing: true, heights: p.heights || [], qualities: p.qualities || [], codec: p.codec || "", live: !!p.live };
    if (typeof B.setVideoInfo === "function") {   // newer apps: chapters and preview pictures on their time bar
      call("setVideoInfo", JSON.stringify({ id: d.id, chapters: d.chapters || [], storyboards: d.storyboards || [],
        hdr: { available: !!p.hdr_available, on: !!p.hdr } }));   // (the player's gear: an HDR switch)
    }
  };
  return {
    native: true,
    on: (name, f) => { cb[name] = f; },
    async load(p, startAt, d) {
      const j = playJson(p, startAt, d);
      cur = d.id;
      call("play", JSON.stringify(j));
      took(p, startAt, d);
    },
    // the next one of a list or your queue, ahead of time (after: the video now; null: none): out of sight, the app
    // starts it itself when this one ends (PlayerLink.setNext; the QA report's B1). False: an older app.
    setNext(after, p, startAt, d) {
      if (typeof B.setNext !== "function") return false;
      call("setNext", after ? JSON.stringify({ after, item: playJson(p, startAt, d) }) : "null");
      return true;
    },
    // ...and the app did: the page takes it over as it plays (nothing loaded again)
    adopt: (p, startAt, d) => took(p, startAt, d),
    play: () => call("resume"),
    pause: () => call("pause"),
    get paused() { return !s.playing; },
    get buffering() { return !!s.buffering; },
    get time() { return s.pos || 0; },
    set time(v) { s.pos = Math.max(0, v); seekAt = Date.now(); call("seek", Math.round(s.pos * 1000)); },
    get duration() { return s.live ? 0 : s.dur || 0; },
    get live() { return !!s.live; },
    seekRange: () => ({ a: 0, b: s.dur || 0 }),
    qualities: () => (s.heights || []).slice().reverse(),
    fps: (h) => (s.qualities || []).filter((q) => q.height === h).reduce((m, q) => Math.max(m, q.fps), 30),
    get codec() { return s.codec || ""; },
    setQuality: (h) => call("setQuality", h || 0),
    setAudioOnly: (on) => call("setAudioOnly", !!on),
    get audioOnly() { return !!s.audioOnly; },
    stop: () => { cur = null; call("stop"); },
    showVideo: (on) => call("showVideo", !!on),
    snapshot() { try { return JSON.parse(call("state") || "null"); } catch { return null; } },
  };
})() : null;

const Player = (() => {
  const E = NativeEngine || WebEngine;
  const dock = $("#dock"), stage = $("#stage"), msg = $("#stage-msg");
  let cur = null, queue = [], whole = false, qi = -1, related = [], played = new Set(), loadSeq = 0;
  // the video the player has really loaded: while the next one is looked up, `cur` is already the
  // new video but the old one is still playing, and its time mustn't be saved as the new one's
  let shown = null, pending = null;
  const at = () => (shown === cur?.id && E.time) || (lastGood.id === cur?.id ? lastGood.t : 0) || savedPos(cur?.id);
  const autoplay = () => store.get(ukey("autoplay"), true);

  // where you are: on this device every 10 s; to the server on pause, when leaving the video and
  // once a minute while playing (no more: fewer writes)
  let lastSync = 0;
  // the debrid service's "not cached yet, try again soon" clip, played by a version it doesn't have yet (the owner, 2026-11-04:
  // its end counted the episode as watched and the next one started): a version that says it isn't Ready ("❌ Not Ready
  // (RD)") whose file is under 3 minutes. Never counted; the next best version plays, a Ready one first.
  let clipFor = "", clipStart = 0, debridAheadFor = null, englishAheadFor = null, aheadPick = null, probeAheadFor = null;
  // (or, when its text doesn't say Ready or Not Ready, one that gives its length, "⏱️ 23m:40s", playing a file under
  // 3 minutes and a fifth of that)
  const isClip = (v, dur) => dur > 0 && dur < 180 && !v?.rd?.ready && (v?.cached === false || (v?.cached == null && v?.length > 300 && dur < v.length * 0.2));
  const clipNow = () => cur?.type === "addon" && !!addonPlan?.version && clipFor === `${cur.id}|${addonPlan.version.v}`;
  function savePos(sync = true) {
    if (!cur || cur.type === "twitch" || shown !== cur.id || cur.live || E.live || (!E.time && !sync) || clipNow()) return;   // (a recording's too: the owner's pick, 2026-11-07)
    if (sync) lastSync = Date.now();
    // an episode left at its credits (Up next moves on there; the owner, 2026-12-10: "it's not tracking episodes
    // properly"): watched, not left "in progress" at its credits in Continue watching and the show's Resume
    const d = E.duration || cur.duration;
    const done = cur.type === "addon" && cur.season != null && d > 60 && E.time >= UpNext.watchedAt(cur, d);
    Positions.save(cur, done ? d : E.time, d, sync);
  }
  const savedPos = (id) => Positions.get(id);

  // a playback error (links YouTube replaced, a stream it stopped sending): look it up again once
  // and carry on from the same spot; only a second failure is shown
  let retried = { id: null, at: 0 }, loading = false;
  let lastGood = { id: null, t: 0 };   // where the video last was while playing (a failed player may forget)
  // while a video or an episode loads: its thumbnail, blurred and dimmed, its title and what's happening, instead of
  // black (or the last one still on); the one before fades out under it. The app draws its own over its video
  // (LoadingCover.kt: older apps, nothing), and takes it away at the first picture
  const Cover = (() => {
    const B = window.EncoreTVAndroid, el = $("#stage-cover");
    const app = () => E.native && typeof B?.loading === "function";
    let forId = null, what = {};
    function tell(step) {
      try { B.loading(JSON.stringify({ id: forId, title: what.title, step, art: what.thumb ? new URL(img(what.thumb, 720), location.href).href : "" })); } catch { /* older app */ }
    }
    function show(id, d, step) {
      forId = id; what = { title: d?.title || "", thumb: d?.thumb || "" };
      if (app()) return tell(step);
      if (!el) return;
      el.querySelector(".sc-img").style.backgroundImage = what.thumb && !textOnly() ? `url("${img(what.thumb, 544)}")` : "";
      el.querySelector(".sc-title").textContent = what.title;
      el.querySelector(".sc-step").textContent = step || "";
      el.hidden = false;
    }
    function step(id, text, d) {
      if (id !== forId) return;
      if (d) what = { title: d.title || what.title, thumb: what.thumb || d.thumb || "" };
      if (app()) return tell(text);
      if (!el) return;
      el.querySelector(".sc-title").textContent = what.title;
      el.querySelector(".sc-step").textContent = text;
    }
    function hide(id) {
      if (forId == null || (id != null && id !== forId)) return;
      forId = null;
      if (app()) { try { B.loading("null"); } catch { /* older app */ } }
      if (el) el.hidden = true;
    }
    return { show, step, hide, get id() { return forId; } };
  })();
  // the video before, while the next one loads: its sound fades out, then it pauses (its place was saved)
  function fadeOld(was) {
    if (E.paused || !was) return;
    const B = window.EncoreTVAndroid;
    if (E.native) { if (typeof B?.fadeOut === "function") { try { B.fadeOut(900); } catch { E.pause(); } } else E.pause(); return; }
    const v = $("#video"), v0 = v.volume, t0 = performance.now(), src = v.currentSrc;
    const tick = () => {
      if (loading || v.currentSrc !== src) { v.volume = v0; return; }   // (the next one is starting: its sound as it was)
      const k = Math.min(1, (performance.now() - t0) / 900);
      v.volume = v0 * (1 - k);
      if (k < 1) return requestAnimationFrame(tick);
      v.pause(); v.volume = v0;
    };
    requestAnimationFrame(tick);
  }
  // what a list showed for a video (its title and thumbnail, before YouTube's details come)
  function listed(id) {
    for (const l of Lists.values()) { const x = l.items.find((v) => v.id === id); if (x) return x; }
    return null;
  }
  // a movie's or an episode's version that won't play: the next best one by itself (the most like it, of those that
  // play here), from where it was, saying so; up to 3 versions in a row, then the error and Versions…. One that played
  // and then failed is first tried once more as it is (a dropped connection), one that never started isn't
  const triedVs = new Map();   // id -> the versions tried since one last played
  function otherVersion(m, o = {}) {
    if (cur?.type !== "addon" || !addonPlan?.version) return false;
    const id = cur.id, now = addonPlan.version, p = Titles.parse(id), a = addonArgs.get(id);
    if (!p || !a) return false;
    const tried = triedVs.get(id) || new Set([now.v]); triedVs.set(id, tried);
    if (tried.size >= 3) { triedVs.delete(id); return false; }
    const start = o.start ?? at();
    (async () => {
      let vs = [];
      try { vs = (await api(`/api/tv/addon/streams/${p.kind}/${enc(p.item)}`, { timeout: 60000 })).versions || []; } catch { /* the error below */ }
      if (cur?.id !== id) return;
      const next = Titles.best(vs.filter((v) => !tried.has(v.v) && Titles.webOk(v)), now);   // (only ones that play on this device)
      if (!next) { triedVs.delete(id); message(`${String(m || "This version wouldn't play")}${tried.size > 1 ? ` (${tried.size} versions tried)` : ""}. Pick another version: Versions… on its page.`); return; }
      tried.add(next.v);
      api("/api/tv/report", { method: "POST", body: { video: { id, title: cur.title }, message: `This version wouldn't play (${String(m || "").slice(0, 200)}); trying another`,
        engine: E.native ? "app" : "web", recovered: true } }).catch(() => {});
      playNote(`${o.why || "That version wouldn't play"}: trying ${Titles.label(next)}`, 6000);
      openAddon(id, { ...a, v: next.v, light: false }, { force: true, start })
        .then((plan) => { const el = $("#w-ver"); if (el && cur?.id === id && plan?.version) el.innerHTML = versionLine(plan.version); })
        .catch((e) => failed(e.message));
    })();
    return true;
  }
  function failed(m) {
    const again = cur && !(retried.id === cur.id && Date.now() - retried.at < 60000);
    // a version that never started, or failed again: another version (no reporting it twice: otherVersion says)
    if (cur?.type === "addon" && (lastGood.id !== cur.id || !again) && Net.ok() && !/Can't reach your server|HTTP 50[234]/i.test(String(m)) && otherVersion(m)) return;
    // the admin's Server stats lists these (and whether they came right by themselves)
    if (cur) api("/api/tv/report", { method: "POST", body: { video: { id: cur.id, title: cur.title }, message: String(m || "").slice(0, 300),
      engine: E.native ? "app" : "web", recovered: !!again } }).catch(() => {});
    if (again) {
      retried = { id: cur.id, at: Date.now() };
      open(cur.id, { force: true, start: at() }).catch((e) => failed(e.message));   // (the lookup itself failing: e.g. the server's away)
    } else if (/Can't reach your server|HTTP 50[234]|timed? ?out|aborted/i.test(String(m)) || !Net.ok()) reconnect();
    else {
      message(m);
      // a player error can mean the server went away (its streams stopped): if it doesn't answer, keep trying
      const id = cur?.id;
      fetch("/healthz", { cache: "no-store" }).then((h) => { if (!h.ok) throw new Error("down"); }).catch(() => { if (cur?.id === id) reconnect(); });
    }
  }
  // the server went away (restarting for an update, the network dropped): keep trying, then carry
  // on from the same spot, instead of leaving the video stopped (on a TV nobody may be watching)
  let reconnecting = null;
  function reconnect() {
    if (reconnecting || !cur) return;
    const id = cur.id, start = at(), t0 = Date.now();
    message("Lost the connection to your server. Trying again…");
    E.showVideo?.(false);   // (the app: the page, with the message, instead of a stopped picture)
    const step = async (wait) => {
      if (!cur || cur.id !== id) { reconnecting = null; return; }
      try {
        const h = await fetch("/healthz", { cache: "no-store" });
        if (!h.ok) throw new Error("not yet");
        reconnecting = null;
        retried = { id: null, at: 0 };
        await open(id, { force: true, start });
        if ($("#stage-slot")) E.showVideo?.(true);
        return;
      } catch { /* still away */ }
      if (Date.now() - t0 > 30 * 60 * 1000) { reconnecting = null; message("Couldn't reach your server. Check it's running, then try again."); return; }
      reconnecting = setTimeout(() => step(Math.min(wait * 2, 30000)), wait);
    };
    reconnecting = setTimeout(() => step(5000), 3000);
  }
  async function open(id, opts = {}) {
    if (String(id).startsWith("a:")) return openAddon(id, opts.addon, opts);   // a movie or an episode (Titles)
    if (String(id).startsWith("lt:")) return openChannel(id, Live.known(id), opts);   // a Live TV channel
    if (/^rec:\d+$/.test(String(id))) return openRecording(id, opts);   // a recording of one
    if (String(id).startsWith("tw:")) return openTwitch(id, opts);   // a stream Ganymede archived
    AddonSubs.clear(); Picture.set("fit");   // (a movie's subtitles and picture size don't stay on for a YouTube video)
    if (cur?.id === id && !opts.force) {
      if (pending !== id) { loadSeq++; pending = id; }   // back to it before another video loaded: that one mustn't take over
      place(); return cur;
    }
    savePos();
    const my = ++loadSeq;
    const was = shown, adopted = !!opts.adopted && !!E.adopt;   // (adopted: the app already plays it, out of sight)
    if (!adopted) startClock(id, "a video");
    pending = id; shown = null;
    if (Queue.items.some((x) => x.id === id)) Queue.remove(id);   // (picked from the queue, wherever: it's playing now)
    if (opts.queue) { queue = opts.queue; whole = !!opts.whole; queueOrder = null; qi = Math.max(0, queue.findIndex((v) => v.id === id)); if (shuffled) shuffleAhead(); }
    else if (!queue.some((v) => v.id === id)) { queue = []; whole = false; queueOrder = null; qi = -1; }
    else qi = queue.findIndex((v) => v.id === id);
    played.add(id);
    message(null);
    place();
    const li = listed(id);
    if (!adopted) {
      Cover.show(id, { title: li?.title, thumb: li?.thumb || `https://i.ytimg.com/vi/${id}/hqdefault.jpg` }, "Looking it up…");
      if (was !== id) fadeOld(was);
    }
    // the details and the play plan at the same time (both wait on the same YouTube lookup)
    const planP = Caps.get().then(({ caps }) => api(`/api/tv/play/${enc(id)}${caps ? `?caps=${enc(caps)}` : ""}`, { timeout: 45000 }));
    planP.catch(() => {});   // (its error is shown below, or the details' error is)
    // where you stopped, maybe on another device since this page loaded (asked while YouTube is)
    const posP = opts.start == null ? Positions.load().catch(() => {}) : null;
    let d;
    try { d = await api(`/api/tv/watch/${enc(id)}`, { timeout: 45000 }); } catch (e) {
      // this one can't be opened (private, removed, YouTube slow): the one before stops rather than playing on under the message
      if (my === loadSeq) { shown = was; Cover.hide(id); if (cur && cur.id !== id && !E.paused) E.pause(); }
      throw e;
    }
    if (my !== loadSeq) return d;
    cur = d; related = [];
    Cover.step(id, "Getting the video…", d);
    // lists that didn't name the channel (a channel's own page): now it's known
    if (d.channel?.name) for (const l of Lists.values()) for (const x of l.items) if (x.id === id && !x.channel?.name) x.channel = d.channel;
    place();
    drawDock();
    tellApp();
    mediaSession();
    try {
      const plan = await planP;
      if (my !== loadSeq) return d;
      Sponsor.clear();
      Controls.reset();
      await posP;
      if (my !== loadSeq) return d;
      loading = true;
      // where you stopped; a place in the last seconds (or past the end: a different copy of the video) starts it over
      let start = opts.start ?? savedPos(id);
      if (opts.start == null && d.duration > 0 && start > d.duration - 10) start = 0;
      Cover.step(id, "Starting…");
      Sound.start(d);
      try { if (adopted) E.adopt(plan, start, d); else await E.load(plan, start, d); } finally { if (my === loadSeq) loading = false; }
      if (my === loadSeq) { shown = id; if (advanced === id) advanced = null; }
      place();
      Quality.draw();
      Sponsor.load(d);
      api("/api/tv/history", { method: "POST", body: { video: d } }).catch(() => {});
    } catch (e) {
      if (my !== loadSeq) return d;
      Cover.hide(id);
      if (shown !== id && !E.paused) E.pause();   // the video before mustn't play on under this one's message
      if (d.upcoming) message(`This stream hasn't started yet${d.starts ? ` (it's set for ${new Date(d.starts * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })})` : ""}.`);
      else failed(e.message);
    }
    return d;
  }
  // a movie or an episode from the profile's addon (Titles): its plan from /api/tv/addon/play; no YouTube details,
  // suggestions, SponsorBlock or history. a: {kind, item, v (version, or the addon's best), show (what it is)}
  const addonArgs = new Map();
  let addonPlan = null;
  // Play → picture (Server stats → Speed): from asking to play to the time first moving
  let firstFrame = null;
  const startClock = (id, what) => { firstFrame = { id, what, t0: performance.now() }; };
  const clockTick = () => {   // (from the engine's "time", below: it keeps one listener)
    if (!firstFrame || cur?.id !== firstFrame.id || E.paused || E.buffering || !(E.time > 0)) return;
    Speed.add(`play: ${firstFrame.what}${E.native ? " (app)" : ""}`, performance.now() - firstFrame.t0);
    firstFrame = null;
  };
  async function openAddon(id, a, opts = {}) {
    a = a || addonArgs.get(id);
    if (!a) throw new Error("Open it from its page");
    addonArgs.set(id, a);
    if (cur?.id === id && !opts.force && addonPlan && (!a.v || a.v === addonPlan.version?.v) && !!a.light === (addonPlan.realdebrid === "light")) { pending = id; place(); return addonPlan; }
    savePos();
    const my = ++loadSeq, was = shown;
    startClock(id, a.kind === "series" ? "an episode" : "a movie");
    pending = id; shown = null;
    queue = []; whole = false; queueOrder = null; qi = -1; related = [];
    played.add(id);
    message(null);
    place();
    Cover.show(id, { title: a.show?.title, thumb: a.show?.thumb || a.show?.poster }, a.v ? "Asking your addon for this version…" : "Asking your addon…");
    if (was !== id) fadeOld(was);
    const posP = opts.start == null ? Positions.load().catch(() => {}) : null;
    const picksP = Titles.syncPicks(2000);   // (the show's audio and subtitles, picked on another device)
    let plan;
    try { plan = await api(`/api/tv/addon/play/${a.kind}/${enc(a.item)}${a.v ? `?v=${enc(a.v)}${a.light ? "&light=1" : ""}` : ""}`, { timeout: 60000 }); }
    catch (e) {
      if (my === loadSeq) { shown = was; Cover.hide(id); if (cur && cur.id !== id && !E.paused) E.pause(); }
      throw e;
    }
    if (my !== loadSeq) return plan;
    const s = a.show;
    addonPlan = plan;
    if (plan.version) plan.version.realdebrid = plan.realdebrid || null;   // (the playing page: straight from Real-Debrid, or its lighter copy)
    if (plan.borrowing && plan.version) Borrow.watch(a.kind, a.item, plan.version.v);   // (an anime set to Dub: its English being got ready)
    Titles.noteVersion(a.kind, a.item, plan.version);   // (the next episodes start in the version most like it)
    cur = { type: "addon", id, title: s.title, name: s.name, show: s.show, season: s.season, episode: s.episode, episode_name: s.episode_name,
      poster: s.poster, thumb: s.thumb, duration: 0, channel: { name: s.season != null ? s.name : "" }, chapters: [], storyboards: [] };
    place();
    drawDock();
    tellApp();
    mediaSession();
    Sponsor.clear();
    Controls.reset();
    await posP;
    await picksP;
    if (my !== loadSeq) return plan;
    loading = true;
    // the app fetches it itself when the profile chose so (a browser always through the server: its page only plays from there)
    const p = { ...plan, remember: Titles.picks(cur) };   // (always the server's relay: never a link of the addon's or Real-Debrid's)
    Cover.step(id, "Starting…");
    Sound.start(cur);
    clipStart = opts.start ?? savedPos(id);   // (where it was: a version that turns out to be the debrid service's clip goes on from there)
    try { await E.load(p, clipStart, cur); if (!E.native && my === loadSeq) { AddonSubs.attach(p); Picture.set(p.remember?.picture); WebSound.attach(p, cur); } }
    catch (e) { if (my === loadSeq) failed(e.message); }
    finally { if (my === loadSeq) loading = false; }
    if (my === loadSeq) { shown = id; if (advanced === id) advanced = null; }
    place();
    Quality.draw();
    return plan;
  }
  // a Live TV channel (livetv.py): its plan is this server's HLS of it (a tuner shared by everyone watching); no place
  // to come back to, no versions or subtitles: Up and Down (Page Up/Down, the phone's next/previous) change channel
  async function openChannel(id, ch = {}, opts = {}) {
    if (cur?.id === id && !opts.force && shown === id) { pending = id; place(); return cur.plan; }
    AddonSubs.clear(); Picture.set("fit");
    savePos();
    const my = ++loadSeq, was = shown;
    startClock(id, "a channel");
    pending = id; shown = null;
    queue = []; whole = false; queueOrder = null; qi = -1; related = [];
    message(null);
    place();
    Cover.show(id, { title: ch.name, thumb: "" }, `Tuning in to ${ch.name || "the channel"}…`);
    if (was !== id) fadeOld(was);
    let plan;
    try { plan = await api(`/api/tv/livetv/play/${enc(id)}`, { timeout: 45000 }); }
    catch (e) {
      if (my === loadSeq) { shown = was; Cover.hide(id); if (cur && cur.id !== id && !E.paused) E.pause(); }
      throw e;
    }
    if (my !== loadSeq) return plan;
    const c = plan.channel || ch;
    Live.tuned(id);
    cur = { type: "livetv", id, live: true, title: c.now ? `${c.name} · ${c.now.title}` : c.name, name: c.name, thumb: "", duration: 0,
      channel: { name: c.name }, chapters: [], storyboards: [], now: c.now, next: c.next, plan };
    place();
    drawDock();
    tellApp();
    mediaSession();
    Sponsor.clear();
    Controls.reset();
    loading = true;
    Cover.step(id, "Starting…");
    Sound.start(cur);
    try { await E.load(plan, 0, cur); } catch (e) { if (my === loadSeq) failed(e.message); }
    finally { if (my === loadSeq) loading = false; }
    if (my === loadSeq) shown = id;
    place();
    Quality.draw();
    return plan;
  }
  // a Live TV recording (Live.renderRecording): its HLS from the server (growing while it records), from where you
  // stopped (kept like a movie's: in Continue watching, the owner's pick 2026-11-07); nothing plays after it
  async function openRecording(id, opts = {}) {
    if (cur?.id === id && !opts.force && shown === id) { pending = id; place(); return cur.rec; }
    AddonSubs.clear(); Picture.set("fit");
    savePos();
    const my = ++loadSeq, was = shown, rid = +String(id).slice(4);
    startClock(id, "a recording");
    pending = id; shown = null;
    queue = []; whole = false; queueOrder = null; qi = -1; related = [];
    message(null);
    place();
    Cover.show(id, { title: "", thumb: "" }, "Opening the recording…");
    let r;
    try {
      r = (await Live.recordings(true)).find((x) => x.id === rid);
      if (!r) throw new Error("That recording isn't here now: deleted, or gone after its days");
      if (!r.url) throw new Error(r.state === "planned" ? "It hasn't started recording yet" : "Nothing of it was recorded");
    } catch (e) {
      if (my === loadSeq) { shown = was; Cover.hide(id); if (cur && cur.id !== id && !E.paused) E.pause(); }
      throw e;
    }
    if (my !== loadSeq) return r;
    if (was !== id) fadeOld(was);
    const plan = { type: "hls", url: r.url, live: false, audio: null, heights: [] };
    cur = { type: "recording", id, live: false, title: r.title || r.name, name: r.name, thumb: "", duration: r.secs || 0,
      channel: { name: r.name }, chapters: [], storyboards: [], plan, rec: r };
    place();
    drawDock();
    tellApp();
    mediaSession();
    Sponsor.clear();
    Controls.reset();
    loading = true;
    Cover.step(id, "Starting…");
    Sound.start(cur);
    try { await E.load(plan, opts.start ?? (savedPos(id) || 0), cur); } catch (e) { if (my === loadSeq) failed(e.message); }
    finally { if (my === loadSeq) loading = false; }
    if (my === loadSeq) shown = id;
    place();
    Quality.draw();
    return r;
  }
  // a Twitch stream from the Twitch tab (server/ganymede.py): its MP4 or HLS through Encore. No place is kept and nothing
  // plays after it
  async function openTwitch(id, opts = {}) {
    if (cur?.id === id && !opts.force && shown === id) { pending = id; place(); return cur.video; }
    AddonSubs.clear(); Picture.set("fit");
    savePos();
    const my = ++loadSeq, was = shown;
    startClock(id, "a Twitch stream");
    pending = id; shown = null;
    queue = []; whole = false; queueOrder = null; qi = -1; related = [];
    message(null);
    place();
    Cover.show(id, { title: "", thumb: "" }, "Opening the stream…");
    let r;
    try {
      r = await api(`/api/tv/twitch/video/${enc(String(id).slice(3))}`, { timeout: 30000 });
    } catch (e) {
      if (my === loadSeq) { shown = was; Cover.hide(id); if (cur && cur.id !== id && !E.paused) E.pause(); }
      throw e;
    }
    if (my !== loadSeq) return r;
    if (was !== id) fadeOld(was);
    const plan = { type: r.type === "hls" ? "hls" : "progressive", url: r.url, live: false, audio: null, heights: [] };
    cur = { type: "twitch", id, live: false, title: r.title, name: r.channel?.name || "", thumb: r.thumb || "", duration: r.secs || 0,
      channel: { name: r.channel?.name || "" }, chapters: r.chapters || [], storyboards: [], plan, video: r };
    place();
    drawDock();
    tellApp();
    mediaSession();
    Sponsor.clear();
    Controls.reset();
    loading = true;
    Cover.step(id, "Starting…");
    Sound.start(cur);
    try { await E.load(plan, opts.start ?? 0, cur); } catch (e) { if (my === loadSeq) failed(e.message); }
    finally { if (my === loadSeq) loading = false; }
    if (my === loadSeq) shown = id;
    place();
    Quality.draw();
    if (tvMode) ChatOver.start();
    return r;
  }
  function message(text) {
    msg.hidden = !text;
    if (text) Cover.hide();
    if (text) msg.innerHTML = `<div>${esc(text)}</div><button class="btn" id="stage-retry">Try again</button>`;
    $("#stage-retry")?.addEventListener("click", () => cur && open(cur.id, { force: true, start: E.time }));
    // the app: its video view covers the watch page while the video fills the screen, and the page's own slot for the
    // video is hidden, so the message and Try again never showed (the UI audit, 2026-11-06): the page instead, its slot
    // shown while there's a message (style.css), the remote on Try again. (Playing again shows the video again: open()
    // clears this, then place() tells the app.)
    document.body.classList.toggle("stage-said", !!text);
    if (text && E.native && $("#stage-slot")) {
      E.showVideo?.(false);
      if (tvMode) $("#stage-retry")?.focus({ preventScroll: true });
    }
  }
  // the video sits in the watch page's slot, or in the corner while you browse elsewhere
  function place() {
    const slot = $("#stage-slot"), popped = Pop.active, inDock = dock.contains(document.activeElement);
    if (popped && !cur) return Pop.close();   // stopped: the pop-out closes (and calls this again)
    // (a click on the empty slot brings it back; not the click that popped it out, which Chrome 159 still carries up to
    // the slot: its pop-out window is ready before that click has finished, so it closed at once)
    if (slot) { slot.classList.toggle("popped", popped); slot.onclick = popped ? (e) => { if (!e.target.closest?.("#stage")) Pop.close(); } : null; }
    if (popped) { /* the player stays in the pop-out window */ }
    else if (slot) { if (stage.parentNode !== slot) slot.appendChild(stage); }
    else if (stage.parentNode !== dock) dock.prepend(stage);
    dock.hidden = !!slot || !cur || popped;
    nowItem(!cur);   // side menu: back to what's playing (its place kept: dimmed when nothing plays)
    E.showVideo?.(!!slot);
    Controls.placed((!!slot || popped) && !!cur);
    const had = document.body.classList.contains("has-dock");
    document.body.classList.toggle("has-dock", !dock.hidden);
    if (had && dock.hidden) dockGone(inDock);
    corner();
  }
  // the corner player gone (its ✕, Stop): the remote back where it was on the page before it went up to the corner (the
  // QA report; the box test of 2026-11-05: the ✕ hid it without this, and the WebView put the focus on the logo, which
  // then counted as a move to the side menu)
  function dockGone(inDock) {
    if (!SpatialNav.on) return;
    const a = document.activeElement;
    if (inDock && a && a !== document.body) a.blur();
    if (inDock || !a || a === document.body) setTimeout(() => SpatialNav.settle(), 0);
  }
  // the app (TV): its video keeps playing in the corner while you browse, drawn by the app where the page shows the
  // corner player's picture. The page says where (in its own pixels and size) or "null" (no corner: a menu is open,
  // nothing plays, the watch page). Some WebViews measure a zoomed page (the 10-foot layout) in unzoomed units: f.
  let cornerSent = "";
  const cornerApp = () => (E.native && typeof window.EncoreTVAndroid?.videoCorner === "function" ? window.EncoreTVAndroid : null);
  // the side menu's Playing: always there (the rail keeps its length, the owner's pick), dimmed and passed over when nothing plays
  function nowItem(idle) {
    const a = $("#nav-now");
    if (!a) return;
    a.hidden = false;
    a.classList.toggle("idle", idle);
    a.setAttribute("aria-disabled", String(idle));
    a.tabIndex = idle ? -1 : 0;
  }
  function corner() {
    const B = cornerApp();
    if (!B) return;
    document.body.classList.add("corner-live");
    const th = $("#dock-thumb");
    let msg = "null";
    // (on a TV the mini-player is a chip at the top, no video drawn over the page: the owner's pick, 2026-11-04; the QA
    // report's B5 and m1: it covered the grid, and Down got pulled into it)
    if (cur && !dock.hidden && th && !Menu.isOpen() && !document.hidden && !document.body.classList.contains("typing-now") && document.body.dataset.layout !== "tv") {
      const r = th.getBoundingClientRect(), hw = document.documentElement.getBoundingClientRect().width;
      const f = hw > 0 ? innerWidth / hw : 1;
      if (r.width > 0 && r.height > 0) msg = JSON.stringify({ x: r.left * f, y: r.top * f, w: r.width * f, h: r.height * f, vw: innerWidth, vh: innerHeight });
    }
    if (msg === cornerSent) return;
    cornerSent = msg;
    try { B.videoCorner(msg); } catch { /* an older app */ }
  }
  addEventListener("resize", () => corner());
  document.addEventListener("visibilitychange", () => corner());
  // typing in a box (OK on it, a TV's keyboard up): the corner player steps aside (it covered the box's end)
  new MutationObserver(() => {
    const on = !!document.querySelector("[data-typing]");
    if (document.body.classList.contains("typing-now") === on) return;
    document.body.classList.toggle("typing-now", on);
    corner();
  }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["data-typing"] });
  if ($("#menu")) new MutationObserver(() => corner()).observe($("#menu"), { attributes: true, attributeFilter: ["hidden"] });
  // the remote: holding Play/Pause (or Right at the end of a row) goes to the corner player: back to the video, pause, next, stop
  function focusDock() {
    if (dock.hidden || !cur) return false;
    const b = $("#dock-open");
    b.focus({ preventScroll: true });
    return true;
  }
  // before a page is redrawn: take the video out of it first, in the same step, or the browser
  // sees it leave the page and pauses it
  function park(watching) {
    if (stage.parentNode !== dock && !Pop.active) dock.prepend(stage);
    if (!watching) E.showVideo?.(false);   // leaving the watch page: the app's video view goes at once
  }
  // a show's next episode (Next, and the end of one while Autoplay is on), in the version most like this one's; its audio
  // and subtitles are the show's (Titles.picks)
  let nextSeq = 0;
  async function nextEpisode(ended, before = false) {
    const from = cur, my = ++nextSeq;
    if (from?.season == null) { if (before) E.time = 0; else if (!ended) playNote("A movie: nothing plays after it"); return; }
    if (!ended) playNote(before ? "Finding the episode before…" : "Finding the next episode…");
    let n, v;
    try {
      n = await Titles.after(from, before);
      // (the version picked ahead, whose English is being got ready: the same one; else the one most like this one's)
      if (n && !before && aheadPick?.from === from.id && aheadPick.item === n.item) v = aheadPick.v;
      else if (n) v = await Titles.similar("series", n.item).catch(() => null);
    } catch (e) { if (my === nextSeq) playNote(e.message); return; }
    if (my !== nextSeq || cur?.id !== from.id) return;   // (something else started meanwhile)
    if (!n) { if (before) E.time = 0; playNote(before ? "That's the first episode: back to its start" : "That was the last episode out"); return; }
    const k = Titles.key("series", n.item);
    Titles.pending.set(k, n.show);
    const url = `#/play/${enc(k)}${v ? `?v=${v}` : ""}`;
    if ($("#stage-slot")) location.replace(url);   // (the watch page: the next episode takes this one's place, Back goes to the show)
    else openAddon(k, { kind: "series", item: n.item, v: v || undefined, show: n.show }, { force: true }).catch((e) => playNote(e.message));
  }
  // the remote's Previous: back to the start, or within its first 5 s the one before (the episode before, the video
  // before in the list you started from, the channel below)
  function previous() {
    if (cur?.type === "livetv") return Live.step(-1);
    if (!cur || (E.time || 0) > 5) { E.time = 0; return; }
    if (cur.type === "addon") return nextEpisode(false, true);
    if (qi > 0) return go(queue[qi - 1].id);
    E.time = 0;
  }
  function next(ended) {
    if (cur?.type === "livetv") return ended ? undefined : Live.step(1);   // (a channel: the next one up; one that stops: stays)
    if (cur?.type === "recording" || cur?.type === "twitch") return;   // (a recording, a Twitch stream: nothing after it)
    savePos();
    if (cur?.type === "addon") return nextEpisode(ended);
    let q = Queue.shift();   // your queue first, then the list you started from, then "Up next"
    while (q && q.id === cur?.id) q = Queue.shift();   // (the one playing, picked from the queue: not again)
    if (q) return go(q.id);
    const a = ahead()[0];
    if (qi >= 0 && a) return go(a.id);
    const r = related.find((v) => v.type === "video" && !played.has(v.id) && !v.live && !seenHidden(v));
    if (r) return go(r.id);
    playNote(hiddenCount() ? "Everything suggested has been watched (Up next has a switch to show those)" : "That's the end of the list");
  }
  // does something play on by itself after this one? Autoplay, the list you started from, or your queue. After a Short only
  // your queue: the Short ends and the player waits (the owner, 2026-11-04: one went on into a 13-minute video)
  const isShort = (v) => !!v && v.type !== "addon" && !!(v.short || listed(v.id)?.short);
  const playsOn = () => Queue.items.length > 0 || (!isShort(cur) && (autoplay() || qi < queue.length - 1));
  // The next one of a list you started from (an album, a playlist) or your queue, handed to the app ahead of time: out of
  // sight, the page can't be counted on to start it (the QA report's B1: an album behind the TV's home screen stopped after
  // one track), so the app does, and tells the page ("advanced"). Not Autoplay's picks (the owner, 2026-11-04); nothing
  // after a Short but your queue; not when the sleep timer ends with this one or Up next was cancelled.
  let handed = "", handing = false, handFailed = 0;
  async function handNext() {
    if (handing || !cur || shown !== cur.id || cur.type === "addon" || Date.now() - handFailed < 60000) return;
    const n = Queue.items.find((x) => x.id !== cur.id) || (qi >= 0 && !isShort(cur) ? ahead()[0] : null);
    const ok = n && n.type === "video" && !n.live && !Sleep.ending(cur) && !UpNext.held(cur.id);
    const key = ok ? `${cur.id}>${n.id}` : "";
    if (key === handed) return;
    const from = cur;
    if (!key) { handed = ""; E.setNext?.(null); return; }
    handing = true;
    try {
      const { caps } = await Caps.get();
      const q = caps ? `?caps=${enc(caps)}&ahead=1` : "?ahead=1";
      const [d, plan] = await Promise.all([api(`/api/tv/watch/${enc(n.id)}`, { timeout: 45000 }), api(`/api/tv/play/${enc(n.id)}${q}`, { timeout: 45000 })]);
      if (cur?.id !== from.id || shown !== from.id) return;
      let start = savedPos(n.id);
      if (d.duration > 0 && start > d.duration - 10) start = 0;
      if (E.setNext?.(from.id, plan, start, d)) handed = key;
      else handFailed = Date.now();   // (an older app: not again for a while)
    } catch { handFailed = Date.now(); } finally { handing = false; }
  }
  // moving on by itself at the end (the ending, Up next's countdown or Play now): once per video. Both can come at the same
  // moment; the second used to pick again after the first had begun, and the one after the card's played (the QA report:
  // the card named one video, another played). Cleared once the video is shown again (watched a second time).
  let advanced = null;
  function advance(from, ended) {
    if (!from || advanced === from.id) return;
    advanced = from.id;
    next(ended);
  }
  // follow the video: if the watch page is open, show the next one there too
  function go(id) {
    if (document.hidden) {   // (the app out of sight: play it now; the watch page shows it when you're back)
      if ($("#stage-slot")) history.replaceState(history.state, "", `#/watch/${enc(id)}`);
      open(id).catch((e) => report(`Out of sight: the next one didn't start (${e.message})`, false));
      setTimeout(() => { if (document.hidden && cur?.id === id && shown !== id) report("Out of sight: the next one still hadn't started after 20 s", false); }, 20000);
      return;
    }
    if ($("#stage-slot")) toWatch(id);
    else open(id);
  }
  // Shuffle (Up next): the list you started from (after this video) and the suggestions in a random order until it's turned
  // off, then as they were
  let shuffled = false, unshuffled = null, queueOrder = null;   // queueOrder: the list as it was, while it's mixed
  const mix = (a) => { a = [...a]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  function setRelated(items) {
    if (unshuffled && items.length === unshuffled.length && items.every((x, i) => x.id === unshuffled[i].id)) {   // (the same list: keep its order, take what's new about each: watched...)
      const fresh = new Map(items.map((x) => [x.id, x]));
      unshuffled = items; related = related.map((x) => fresh.get(x.id) || x);
      return;
    }
    unshuffled = items; related = shuffled ? mix(items) : items;
  }
  function shuffleAhead() { if (qi >= 0 && queue.length - qi > 2) { queueOrder = queue; queue = [...queue.slice(0, qi + 1), ...mix(queue.slice(qi + 1))]; } }
  function unshuffleAhead() {
    if (!queueOrder) return;
    const at = queueOrder.findIndex((v) => v.id === cur?.id);
    queue = queueOrder; queueOrder = null; if (at >= 0) qi = at;
  }
  function shuffle(on) {
    shuffled = on;
    related = on ? mix(unshuffled || related) : (unshuffled || related);
    if (on) shuffleAhead(); else unshuffleAhead();
    playNote(on ? "Shuffle on: Up next plays in a random order" : "Shuffle off");
    tellApp();
    if ($("#w-related") && related.length) drawRelatedHere();
  }
  function drawRelatedHere() {
    const box = $("#w-related");
    const up = ahead(), n = hiddenCount();
    const sw = $("#w-hidew"); if (sw) sw.setAttribute("aria-pressed", hideWatched());
    if (box) box.innerHTML = grid([...up, ...visibleRelated().filter((x) => x.type === "video" && !up.some((q) => q.id === x.id))],
        { cls: "list", empty: n ? "Everything suggested has been watched." : "No related videos.", meta: {} }) + hiddenNote(n);
  }
  // the app's big controls show the title, channel and the Like / Watch later buttons' state
  function tellApp() {
    const B = window.EncoreTVAndroid;
    if (!E.native || !cur || typeof B?.setVideoMeta !== "function") return;
    try {
      B.setVideoMeta(JSON.stringify({ id: cur.id, title: cur.title || "", sub: [cur.channel?.name, meta(cur)].filter(Boolean).join(" • "),
        liked: state.likes.has(cur.id), later: state.later.has(cur.id), channel: !!cur.channel?.id, shuffle: shuffled, live: !!cur.live,
        addon: cur.type === "addon" || cur.type === "livetv" || cur.type === "recording" || cur.type === "twitch",   // (a movie, an episode, a channel, a recording or a Twitch stream: no YouTube buttons)
        wrongep: cur.type === "addon" && cur.season != null && !kidMode() }));   // (an episode: Wrong episode? in More)
    } catch { /* older app */ }
  }
  function forget(match) { related = related.filter((x) => !match(x)); }   // hidden: not played next either
  // Up next leaves out what you've seen (the switch is per profile on this device): the server marks the ones watched to 85% or
  // more (or finished); this device may know better (a video just watched here), and so does this session's own list
  const hideWatched = () => store.get(ukey("hideWatched"), true);
  const seen = (v) => !!v.watched || played.has(v.id) || Seen.has(v.id) || (v.duration > 0 && Positions.get(v.id) >= 0.85 * v.duration);
  const seenHidden = (v) => hideWatched() && v.type === "video" && !v.live && seen(v);
  const visibleRelated = () => related.filter((x) => !seenHidden(x));
  // the list you started from, after this video, without what you've seen (what you queued yourself is never left out: that's
  // Queue; nor is anything in a list you chose: WHOLE)
  const ahead = () => whole ? queue.slice(qi + 1) : queue.slice(qi + 1).filter((x) => !seenHidden(x));
  const hiddenCount = () => { const all = [...(whole ? [] : queue.slice(qi + 1)), ...related]; return all.filter((x, i) => seenHidden(x) && all.findIndex((y) => y.id === x.id) === i).length; };
  function setHideWatched(on) { store.set(ukey("hideWatched"), on); if ($("#w-related")) drawRelatedHere(); }
  // what next() would play (for looking it up before this one ends)
  function upNext() {
    if (Queue.items[0]) return Queue.items[0];
    if (qi >= 0 && ahead()[0]) return ahead()[0];
    return related.find((v) => v.type === "video" && !played.has(v.id) && !v.live && !seenHidden(v)) || null;
  }
  function drawDock() {
    const th = $("#dock-thumb");   // the app plays the video itself: a picture of it in the corner
    // (only in the app, the page's own player shows the video itself; never in Text only)
    if (th) { const want = E.native && cur?.thumb && document.body.dataset.layout !== "text" ? img(cur.thumb, 544) : ""; if (th.getAttribute("src") !== want) th.setAttribute("src", want); }
    $("#dock-title").textContent = cur?.title || "";
    $("#dock-sub").textContent = cur?.channel?.name || "";
    setIcon($("#dock-play"), E.paused ? "play" : "pause");
    corner();
  }
  function mediaSession() {
    if (!("mediaSession" in navigator) || !cur) return;
    navigator.mediaSession.metadata = new MediaMetadata({
      title: cur.title, artist: cur.channel?.name || "", album: "Encore TV",
      artwork: cur.thumb ? [{ src: img(cur.thumb, 544), sizes: "544x544" }] : [],
    });
    const h = { play: () => E.play(), pause: () => E.pause(), nexttrack: () => next(), seekto: (d) => { E.time = d.seekTime; } };
    for (const [k, f] of Object.entries(h)) { try { navigator.mediaSession.setActionHandler(k, f); } catch { /* not supported */ } }
  }
  async function stop() {
    savePos();
    Cover.hide();
    Sponsor.clear();
    UpNext.clear();
    loadSeq++;
    shown = null;   // (unloading it can sound like the video ended: that mustn't start the next one)
    await E.stop();
    cur = null; queue = []; whole = false; queueOrder = null; qi = -1;
    beat(true);
    const inDock = dock.contains(document.activeElement), had = !dock.hidden;
    dock.hidden = true; document.body.classList.remove("has-dock");
    if (had) dockGone(inDock);
    nowItem(true);
    corner();
  }
  E.on("ended", () => {
    if (cur && shown !== cur.id && document.hidden) report("Out of sight: an ending was heard before its video counted as loaded", false);
    if (!cur || shown !== cur.id) return;   // the video before, ending while the next one is looked up
    if (clipNow()) return;   // (the debrid service's "not cached yet" clip ended: not the episode, see isClip)
    if (cur.type === "twitch") return;   // (it stays at its end; no place is kept for it)
    if (cur) Positions.save(cur, E.duration || cur.duration, E.duration || cur.duration, true);   // watched: out of Continue watching
    if (cur.type === "recording") return;   // (a recording: it stays at its end)
    const it = cur;
    if (Sleep.atEnd(it)) return;   // (the sleep timer: at the end of this one)
    if (UpNext.held(it.id)) return;   // (Up next was cancelled: nothing plays after it)
    // (an episode: Up next's countdown gets its full time, and Wait for me waits for Play now)
    if (cur.type === "addon") { if (autoplay() && !UpNext.decides(it.id) && UpNext.episodeWait() > 0) Still.gate(it, () => advance(it, true)); return; }
    // (out of sight: only a list you started from or your queue goes on, never Autoplay's picks: the owner, 2026-11-04)
    if (document.hidden && !Queue.items.length && !(qi >= 0 && !isShort(it) && ahead().length)) return;
    if (playsOn()) Still.gate(it, () => advance(it));
  });
  // out of sight, the app started the next one of the list itself (handNext): the page follows, nothing loaded again
  E.on("advanced", (from, to) => {
    if (!cur || cur.id !== from) return;
    Positions.save(cur, E.duration || cur.duration, E.duration || cur.duration, true);   // (the one before: watched)
    advanced = from; handed = "";
    if ($("#stage-slot")) history.replaceState(history.state, "", `#/watch/${enc(to)}`);
    open(to, { adopted: true }).catch((e) => report(`Out of sight: the app played the next one, the page didn't follow (${e.message})`, false));
  });
  let wasPlaying = false;
  E.on("state", () => {
    healthTick();
    drawDock(); Controls.tick(); beat();
    if (wasPlaying && E.paused) savePos(true);   // paused: tell the server where
    wasPlaying = !E.paused;
  });
  // a playback error (links YouTube replaced, a stream it stopped sending): look it up again once
  // and carry on from the same spot; only a second failure is shown
  E.on("error", (m) => { Cover.hide(); if (!loading) failed(m); });   // while loading, open() hears it
  // the app's Audio menu: English from another version of the one playing (borrow.py); Switch when it's ready
  E.on("borrow", async () => {
    const p = cur?.type === "addon" && Titles.parse(cur.id), v = addonPlan?.version?.v;
    if (!p || !v) return;
    try {
      const r = await api("/api/tv/addon/borrow", { method: "POST", body: { kind: p.kind, item: p.item, v }, timeout: 45000 });
      if (r.borrow.state === "ready") { playNote("Switching to English…"); return openAddon(cur.id, null, { force: true, start: E.time }).catch((e) => playNote(e.message)); }
      playNote(`Getting English audio ready from ${r.borrow.from}: Encore offers to switch when it's done`, 7000);
      Borrow.watch(p.kind, p.item, v);
    } catch (e) { playNote(e.message, 8000); }
  });
  const report = (message, recovered) => cur && api("/api/tv/report", { method: "POST", body: { video: { id: cur.id, title: cur.title },
    message, engine: E.native ? "app" : "web", recovered } }).catch(() => {});
  E.on("stall", (why) => report(`Stalled (${why}); loading started again`, true));
  let stuck = null;   // the page's own player: loading for 15 s while it should be playing
  E.on("buffering", (on) => {
    healthTick();
    clearTimeout(stuck);
    if (on) stuck = setTimeout(() => { if (E.buffering && !E.paused) report("Stalled: loading for 15 s", false); }, 15000);
  });
  E.on("command", (name, cmd) => {
    if (name === "next") next();
    // (CH− and the app's ⏮ on a channel: the one before, as CH+ is the next; it went back to the start of what's kept:
    // the audit's change 9)
    else if (name === "previous") { if (cur?.type === "livetv") Live.step(-1); else if (qi > 0) go(queue[qi - 1].id); else E.time = 0; }
    else if (name === "back") {   // TV remote's Back while the video fills the screen (or its panel shows)
      if (Search.back()) return;   // (suggestions open: just close them)
      if (Who.back()) return;   // (over everything)
      if (Menu.isOpen() && !Overlay.isOpen()) { Menu.close(); return; }   // (a menu: closed, the page stays)
      if (!Overlay.isOpen()) BackWant.clear();
      if (Overlay.isOpen()) { if (Menu.isOpen()) Menu.close(); else Overlay.hide(true); }
      else history.back();
    }
    else if (name === "overlay") { if (!cmd?.on) Overlay.hide(false); else if (!ChatOver.down()) Overlay.show(); }   // TV: Down while watching
    else if (name === "hold") SpatialNav.held(true);
    else if (name === "dock") { if (!focusDock()) toast("Nothing is playing"); }   // TV: Play/Pause held while browsing
    else if (name === "dockOpen") $("#dock-open")?.click();   // a tap on the app's video in the corner
    else if (name === "action" && cur) {   // the buttons on the app's big controls
      const w = cmd?.what;
      if (w === "like") setLike(cur, !state.likes.has(cur.id));
      else if (w === "later") setLater(cur, !state.later.has(cur.id));
      else if (w === "channel" && cur.channel?.id) location.hash = `#/channel/${enc(cur.channel.id)}`;
      else if (w === "search") location.hash = "#/search";
      else if (w === "more") { if (cur.type !== "twitch") setTimeout(() => videoMenu(cur), 150); }   // (over the panel the app just opened)
      else if (w === "playlist") setTimeout(() => pickPlaylist([cur]), 150);
      else if (w === "ccstyle") setTimeout(() => CC.styleSheet(), 200);   // the app's CC → Caption style…
      else if (w === "comments" && kidMode()) toast("No comments in the kids profile");
      else if ((w === "queue" || w === "info" || w === "comments") && tvMode) setTimeout(() => Overlay.show(w), 50);
      else if (w === "queue" || w === "info" || w === "comments") {   // a phone: the watch page's own parts, below the video
        const el = $(w === "queue" ? "#w-queue:not(:empty), .w-side" : w === "info" ? ".w-desc" : "#w-comments");
        if (el && "open" in el) el.open = true;
        el?.scrollIntoView({ block: "start", behavior: "smooth" });
      }
      else if (w === "shuffle") { shuffle(!shuffled); Overlay.redrawUpNext(); }
      else if (w === "wrongep" && cur.type === "addon" && cur.season != null && !kidMode()) {   // the app's More → Wrong episode? (over the panel it just opened)
        const it = cur; setTimeout(() => wrongEpisode(it.id, Titles.parse(it.id), Titles.pending.get(it.id) || it), 150);
      }
    }   // TV: OK held down (told by the app)
    else if (name === "hdr") {   // the switch on the app's player: this device's setting, and this video again from here
      Caps.setHdr(!!cmd?.on);
      playNote(cmd?.on ? "HDR on" : "HDR off");
      if (cur) open(cur.id, { force: true, start: E.time });
    }
    else if (name === "search" && cmd?.text) location.hash = `#/search?s=yt&q=${enc(cmd.text)}`;   // voice search (the mic: on YouTube's boxes)
  });
  // what this device plays, for Server stats and (screens) the phones' list: every 30 s while a
  // video is open, and at once when it changes (another video, playing / paused)
  let beatAt = 0, beatKey = "";
  // Playback health (Server stats): for the video playing, how long it played, how long it waited to load once it had
  // started (not at its start, nor just after a seek: a jump in its time counts as one), and how many times it stopped to
  // load. Each stretch counts as what the player was doing at its start.
  let hp = { id: null };
  function healthTick() {
    const now = performance.now();
    if (!cur || shown !== cur.id) { hp.at = now; hp.was = null; return; }
    if (hp.id !== cur.id) hp = { id: cur.id, play: 0, wait: 0, stalls: 0, at: now, was: null, started: false, counting: false, seekAt: 0, t: null };
    const dt = Math.min(30, (now - hp.at) / 1000), t = E.time || 0;
    hp.at = now;
    if (hp.t != null && Math.abs(t - (hp.t + (hp.was === "play" ? dt : 0))) > 3) hp.seekAt = now;   // (a seek)
    hp.t = t;
    if (hp.was === "play") hp.play += dt;
    else if (hp.was === "wait" && hp.counting) hp.wait += dt;
    const st = E.paused ? "paused" : E.buffering ? "wait" : "play";
    if (st === "wait" && hp.was !== "wait") {
      hp.counting = hp.started && now - hp.seekAt > 2000;
      if (hp.counting && hp.was === "play") hp.stalls++;
    }
    if (st === "play") hp.started = true;
    hp.was = st;
  }
  const healthNow = () => hp.id && hp.id === cur?.id ? { play: Math.round(hp.play), wait: Math.round(hp.wait * 10) / 10, stalls: hp.stalls } : undefined;
  function beat(stopped = false) {
    healthTick();
    const key = stopped ? "stop" : `${cur?.id}|${E.paused}`;
    if (!stopped && (!cur || (key === beatKey && Date.now() - beatAt < 30000))) return;
    if (stopped && beatKey === "stop") return;
    beatAt = Date.now(); beatKey = key;
    api("/api/tv/playing", { method: "POST", keepalive: true, body: stopped ? { device: Screen.id(), stopped: true }
      : { device: Screen.id(), video: castable(), pos: Math.floor(E.time || 0), dur: Math.floor(E.duration || 0) || undefined, playing: !E.paused,
        health: healthNow() } }).catch(() => {});
  }
  // what's playing, as a phone sees it (the heartbeat, this screen's state): a movie or an episode with its version, so a
  // phone can take it over and carry it on
  function castable() {
    if (!cur) return null;
    if (cur.type === "twitch") return { type: "twitch", id: cur.id, title: cur.title, name: cur.name, channel: { name: cur.name }, thumb: cur.thumb || "", duration: cur.duration || 0 };
    if (cur.type !== "addon") return { id: cur.id, title: cur.title, channel: { name: cur.channel?.name || "", id: cur.channel?.id }, thumb: cur.thumb || "",
      duration: cur.duration || 0, live: !!cur.live };
    const { chapters, storyboards, channel, ...it } = cur;   // eslint-disable-line no-unused-vars
    return { ...it, version: addonPlan?.version?.v || undefined };
  }
  setInterval(() => beat(), 30000);
  let lastSave = 0;
  E.on("time", () => {
    // (moved on from already, and playing again from earlier on: replayed, or nothing came after it; it may move on again)
    if (advanced && cur?.id === advanced && shown === cur.id && !E.paused && E.duration > 0 && E.time < E.duration - 5) advanced = null;
    beat(); clockTick();
    // the page's own player: the cover goes once it plays. The app takes its own away at the first picture: its first
    // reports ("playing" at the start, before any picture) came too soon, and the cover went before the video showed
    if (!E.native && Cover.id && cur?.id === Cover.id && shown === cur.id && E.time > 0 && !E.paused && !E.buffering) Cover.hide();
    if (cur && shown === cur.id && E.time > 0) { lastGood = { id: cur.id, t: E.time }; if (E.time > 5 && triedVs.has(cur.id)) triedVs.delete(cur.id); }
    // a movie or an episode, once its length is known: an anime's skips (intro, recap, credits)
    if (cur?.type === "addon" && shown === cur.id && E.duration > 0 && skipsFor !== cur.id) {
      skipsFor = cur.id;
      const it = cur, dur = E.duration;
      (Features.has("tv_anime") ? Sponsor.loadAnime(it, dur) : Promise.resolve(0)).then((n) => { if (!n && it.season != null && Player.current?.id === it.id) Sponsor.loadShow(it, dur); });
    }
    if (cur?.type === "addon" && shown === cur.id) Sponsor.watchHand();
    // the next episode ahead on Real-Debrid (the owner's idea, 2026-11-04): a minute into an episode, once, the server asks
    // Real-Debrid for its best Not Ready version when it has no Ready one (with a key; nothing otherwise)
    if (cur?.type === "addon" && cur.season != null && shown === cur.id && E.time > 60 && !E.paused && debridAheadFor !== cur.id && !clipNow()) {
      debridAheadFor = cur.id;
      const it = cur;
      Titles.after(it).then((n) => n && api("/api/tv/debrid/ahead", { method: "POST", timeout: 60000,
        body: { item: n.item, title: n.show.title, link: `#/play/${enc(Titles.key("series", n.item))}`, current: Titles.parse(it.id)?.item, show: it.show || n.show.show } }))
        .catch(() => {});
    }
    // the next episode's English ahead (borrow.ahead): an episode playing with English from another version (or getting
    // it), half a minute in, once: the version the next one will open in (Titles.similar, kept for nextEpisode: the
    // server guessing on its own got another one ready, the box test of 2026-11-05), named to the server
    if (cur?.type === "addon" && cur.season != null && shown === cur.id && E.time > 30 && !E.paused && englishAheadFor !== cur.id
        && (addonPlan?.borrowed || addonPlan?.borrowing) && !clipNow()) {
      englishAheadFor = cur.id;
      const it = cur;
      Titles.after(it).then(async (n) => {
        if (!n || cur?.id !== it.id) return;
        const v = await Titles.similar("series", n.item);
        if (!v) return;
        aheadPick = { from: it.id, item: n.item, v };
        await api("/api/tv/addon/borrow", { method: "POST", timeout: 60000, body: { kind: "series", item: n.item, v, ahead: true } });
      }).catch(() => {});
    }
    // what's really in the next episode's version (probe.py: its sound's languages, its picture), read on the server ahead:
    // 40 s in, once; the version it will open in (Titles.similar), else the one picked for you (the owner's pick, 2026-11-06)
    if (cur?.type === "addon" && cur.season != null && shown === cur.id && E.time > 40 && !E.paused && probeAheadFor !== cur.id && !clipNow()) {
      probeAheadFor = cur.id;
      const it = cur;
      Titles.after(it).then(async (n) => {
        if (!n || cur?.id !== it.id) return;
        const v = await Titles.similar("series", n.item)
          || Titles.best((await api(`/api/tv/addon/streams/series/${enc(n.item)}`, { timeout: 90000 })).versions, null)?.v;
        if (v) await api("/api/tv/addon/probe", { method: "POST", timeout: 20000, body: { kind: "series", item: n.item, v } });
      }).catch(() => {});
    }
    if (cur?.type === "addon" && shown === cur.id && addonPlan?.version && !clipNow() && isClip(addonPlan.version, E.duration)) {
      clipFor = `${cur.id}|${addonPlan.version.v}`;
      E.pause();
      const why = "That version isn't on your debrid service yet (it's been asked for, so it's on its way)";
      if (!otherVersion(why, { why: "Not on your debrid service yet", start: clipStart })) {
        message(`${why}. Try it again in a few minutes, or pick another version: Versions… on its page.`);
      }
    }
    Sponsor.tick(); Controls.tick(); UpNext.tick();
    if (Date.now() - lastSave > 10000) { lastSave = Date.now(); savePos(Date.now() - lastSync > 60000); }
    // 30 s before the end: get the next video ready, so autoplay starts it at once
    const left = (E.duration || 0) - (E.time || 0);
    if (autoplay() && !E.live && E.duration > 60 && left > 0 && left < 30) { const n = upNext(); if (n) Prefetch.go(n.id); }
    // ...and 15 s into it (a list, an album): the next one ready for Next too (it took 4.5 to 8 s: the QA report)
    else if (!E.live && E.time > 15 && (qi >= 0 || Queue.items.length)) { const n = upNext(); if (n) Prefetch.go(n.id); }
    if (E.native && !E.live && E.time > 20) handNext();
    // an episode, 3 minutes before its end: the next one's versions looked up (Next and its end start it at once)
    if (cur?.type === "addon" && cur.season != null && E.duration > 600 && left > 0 && left < 180 && aheadFor !== cur.id) {
      aheadFor = cur.id;
      Titles.after(cur).then((n) => n && Titles.prefetch([{ kind: "series", item: n.item }])).catch(() => {});
    }
  });
  let aheadFor = null, skipsFor = null;
  $("#dock-play").onclick = () => (E.paused ? E.play() : E.pause());
  $("#dock-next").onclick = next;
  $("#dock-close").onclick = stop;
  // what's playing, on its own page: a movie's, an episode's or a channel's is #/play (in the version playing: the page then
  // takes it over, nothing loaded again); #/watch is a YouTube video's (the UI audit, 2026-11-06: the corner player, the
  // side menu's Playing and a tap on the app's corner video opened a YouTube page that couldn't find the movie)
  $("#dock-open").onclick = () => {
    if (!cur) return;
    if (!/^(a|lt):/.test(cur.id)) { location.hash = `#/watch/${enc(cur.id)}`; return; }
    const ver = cur.type === "addon" ? addonPlan?.version : null;
    location.hash = `#/play/${enc(cur.id)}${ver?.v ? `?v=${enc(ver.v)}${ver.realdebrid === "light" ? "&light=1" : ""}` : ""}`;
  };
  $("#dock-thumb").onclick = () => $("#dock-open").click();
  $("#nav-now").onclick = (e) => { e.preventDefault(); if (!cur) return toast("Nothing is playing"); if ($("#stage-slot")) return; $("#dock-open").click(); };
  window.addEventListener("pagehide", () => savePos(true));
  document.addEventListener("visibilitychange", () => { if (document.hidden) savePos(true); });
  // phones and tablets pause videos in the background: switch to sound only, and back
  document.addEventListener("visibilitychange", () => {
    if (E.native || !cur || document.pictureInPictureElement) return;
    if (document.hidden && !E.paused && matchMedia("(pointer: coarse)").matches) E.setAudioOnly(true);
    else if (!document.hidden && E.audioOnly) E.setAudioOnly(false);
  });
  // the app is being left (Back on Home): a video stops (nothing on screen to watch); music and Sound only go on
  function leaving(m = {}) {
    if (!cur) return;
    const music = !!m.soundOnly || E.audioOnly || /\s-\sTopic$/.test(cur.channel?.name || "");
    if (!music) stop();
  }
  return { open, openAddon, openChannel, openRecording, openTwitch, next, previous, advance, stop, leaving, castable, place, park, focusDock, corner, setRelated, forget, tellApp, shuffle, related: visibleRelated, ahead, hiddenCount, get hideWatched() { return hideWatched(); }, setHideWatched, drawRelatedHere, get shuffled() { return shuffled; }, get current() { return cur; }, health: () => healthNow(), get version() { return cur?.type === "addon" ? addonPlan?.version?.v || null : null; }, engine: E, autoplay, queueInfo: () => ({ queue, qi }),
    upNext, playsOn };
})();

// Quality: the player's settings (gear) menu. Older Android apps without their own quality button
// still get the drop-down on the watch page.
const Quality = (() => {
  const label = (h) => { const E = Player.engine; return `${h >= 2160 ? "4K" : h >= 1440 ? "1440p" : `${h}p`}${E.fps?.(h) > 30 ? E.fps(h) : ""}${h >= 1440 && h < 2160 ? " (2K)" : ""}`; };
  const want = () => store.get(ukey("quality"), 0);
  function set(h) { store.set(ukey("quality"), h); Player.engine.setQuality(h, true); draw(); }
  // playback speed (flag tv_speed): the browser's player only, not the Android app's or a live stream
  const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2];
  const speedOk = () => Features.has("tv_speed") && !Player.engine.native && !Player.engine.live;
  const speed = () => (speedOk() ? store.get(ukey("speed"), 1) : 1);
  function applySpeed() {
    const r = speed();
    for (const el of [$("#video"), $("#audio")]) if (el) { el.defaultPlaybackRate = r; el.playbackRate = r; }
  }
  function setSpeed(r) { store.set(ukey("speed"), r); applySpeed(); }

  const STATS = '<button class="ctl-menu-item" role="menuitem" data-stats><span class="ctl-check"></span>Stats</button>';
  const speedItems = () => (speedOk() ? `<div class="ctl-menu-h">Speed</div>` + SPEEDS.map((r) => `<button class="ctl-menu-item" role="menuitemradio" aria-checked="${r === speed()}" data-speed="${r}">
        <span class="ctl-check">${r === speed() ? "✓" : ""}</span>${r === 1 ? "Normal" : `${r}×`}</button>`).join("") : "");
  function draw() {
    const E = Player.engine, qs = E.qualities(), w = want();
    applySpeed();
    if (w && qs.includes(w)) E.setQuality(w);
    else if (!w && textOnly() && qs.some((h) => h <= 480)) E.setQuality(qs.filter((h) => h <= 480)[0]);   // low data
    const btn = $("#ctl-settings");
    btn.hidden = Player.current?.type === "addon";   // always there (it says why when there's nothing to pick), but a movie's one file has no qualities
    const menu = $("#ctl-menu");
    if (!menu.hidden) menu.innerHTML = items(qs, w) + speedItems() + STATS;
    // the watch page's drop-down: only for older Android apps (newer ones have a quality button on their player)
    const el = $("#quality"); if (!el) return;
    el.hidden = !qs.length || !E.native || typeof window.EncoreTVAndroid?.qualityButton === "function";
    el.innerHTML = `<option value="0">Auto</option>` + qs.map((h) => `<option value="${h}" ${h === w ? "selected" : ""}>${label(h)}</option>`).join("");
  }
  function items(qs, w) {
    const E = Player.engine, now = E.playingHeight?.();
    if (!qs.length) {
      const why = E.live ? "Live: picked automatically" : Player.current && state.server[Player.current.id] ? "Playing the copy saved on your server" : "This video comes in one quality";
      return `<div class="ctl-menu-h">Quality</div><div class="ctl-menu-note">${esc(why)}</div>`;
    }
    return `<div class="ctl-menu-h">Quality${E.codec ? ` <span class="muted">· ${esc(E.codec.toUpperCase())}</span>` : ""}</div>` +
      [0, ...qs].map((h) => `<button class="ctl-menu-item" role="menuitemradio" aria-checked="${h === w}" data-q="${h}">
        <span class="ctl-check">${h === w ? "✓" : ""}</span>${h ? label(h) : `Auto${!w && now ? ` <span class="muted">(${label(now)})</span>` : ""}`}</button>`).join("");
  }
  function toggle(open = $("#ctl-menu").hidden) {
    const menu = $("#ctl-menu");
    menu.hidden = !open;
    $("#ctl-settings").setAttribute("aria-expanded", String(open));
    if (open) { menu.innerHTML = items(Player.engine.qualities(), want()) + speedItems() + STATS; menu.querySelector('[aria-checked="true"]')?.focus(); }
  }
  $("#ctl-menu").addEventListener("click", (e) => {
    if (e.target.closest("[data-stats]")) { toggle(false); PlayStats.show(); return; }
    const sp = e.target.closest("[data-speed]");
    if (sp) { setSpeed(+sp.dataset.speed); toggle(false); return; }
    const b = e.target.closest("[data-q]"); if (!b) return;
    set(+b.dataset.q); toggle(false);
  });
  document.addEventListener("click", (e) => { if (!$("#ctl-menu").hidden && !e.target.closest("#ctl-menu, #ctl-settings")) toggle(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#ctl-menu").hidden) toggle(false); });
  document.addEventListener("change", (e) => { if (e.target.id === "quality") set(+e.target.value); });
  // < and > (the keyboard): a step slower or faster; the new speed, or null where there's no speed to pick
  function speedBy(dir) {
    if (!speedOk()) return null;
    const i = SPEEDS.indexOf(speed()), r = SPEEDS[Math.max(0, Math.min(SPEEDS.length - 1, (i < 0 ? 1 : i) + dir))];
    setSpeed(r); draw();
    return r;
  }
  return { draw, toggle, set, setSpeed, speedBy, speedOk, isOpen: () => !$("#ctl-menu").hidden };
})();

// ------------------------------------------------------------ Stats (a browser's player)
// What's really playing here, every second while it's open: the picture's size, the stream or the version's file, the
// colours, how much is loaded ahead, dropped frames, and which way this device reaches the server (as Test connection says)
const PlayStats = (() => {
  let path = null;
  const host = location.hostname;
  const head = () => {
    const E = Player.engine, v = Player.current;
    const lines = [...(E.stats?.() || ["Nothing playing"]),
      `Stopped to load: ${Player.health?.()?.stalls ?? 0} time${Player.health?.()?.stalls === 1 ? "" : "s"} (not counting the start or seeks)`,
      `Connected by: ${path ? `${SpeedTest.PATH[path] || path} (${host})` : host}`];
    return `<div class="menu-head"><div><div class="t-title">Stats</div><div class="t-sub">${esc(v?.title || "")}</div></div></div>
      <div class="menu-stats" tabindex="0">${lines.map(esc).join("\n")}</div>`;
  };
  function show() {
    if (Player.engine.native) return;   // (the app's own: the gear → Stats)
    const items = [{ label: "OK", icon: "check", run: () => {} }];
    const id = Menu.show(head(), items);
    const t = setInterval(() => { if (!Menu.update(id, head(), items)) clearInterval(t); }, 1000);
    if (!path) api("/api/connection").then((r) => { path = r.path; Menu.update(id, head(), items); }).catch(() => {});
  }
  return { show };
})();

// ------------------------------------------------------------ a movie's or an episode's sound tracks, in a browser
// A browser plays a file's first sound track only (Chrome and Firefox can't pick another one, nor decode DTS, TrueHD or
// Dolby Digital). So the server lists the version's tracks and sends the one picked as AAC from where you are
// (webaudio.py: Opus, or AAC), and it plays here in step with the picture, the video's own sound off; a borrowed English track too.
// It starts in the show's remembered language, else the profile's (English; an anime set to Sub: Japanese), else the
// file's own. The owner, 2026-11-05: "Make sure on a PC there is an option to change the audio language". (The app's
// player picks among a file's tracks itself.)
const WebSound = (() => {
  const video = $("#video"), el = new Audio();
  el.preload = "auto";
  // Opus where the browser plays it (Chrome, Firefox, Edge: better for its size), else AAC (Safari)
  const FMT = (() => { try { return el.canPlayType('audio/ogg; codecs="opus"') ? "opus" : "aac"; } catch { return "aac"; } })();
  let tracks = null, cur = null, active = false, base = 0, seq = 0, timer = 0, holding = false, restartAt = 0, seekT = 0, vid = null;
  let away = false, want = false, heard = 0, breaks = 0, awayX = null;   // (the sound alone: background())
  let carry = 0;   // (when the sound alone played on to its end: the next episode, if Autoplay starts one, carries on as sound)
  const name = (x) => x.label.split(" · ")[0];
  const src = (x, t) => `${FMT === "opus" && x.opus ? x.opus : x.url}&t=${t.toFixed(2)}`;
  function stop() {
    clearInterval(timer); timer = 0; holding = false;
    el.pause(); el.removeAttribute("src"); try { el.load(); } catch { /* nothing loaded */ }
  }
  // its sound from t on; the picture waits until the sound comes (so they start together)
  function start(t) {
    stop();
    base = t; restartAt = Date.now();
    const playing = !video.paused;
    if (playing) { holding = true; video.pause(); }
    el.src = src(cur, t);
    el.volume = video.volume; el.playbackRate = video.playbackRate;
    if (playing) el.play().catch(() => {});   // (paused: it waits for Play, loading meanwhile)
    timer = setInterval(sync, 400);
  }
  el.addEventListener("playing", () => {
    if (!active || !holding || away) return;
    holding = false; base = video.currentTime - el.currentTime;
    video.play().catch(() => {});
  });
  el.addEventListener("error", () => {
    if (!el.getAttribute("src")) return;
    if (away) { if (breaks++ < 3) setTimeout(() => { if (away) awayTo(heard); }, 2000); return; }   // (again, a few times)
    if (!active) return;
    playNote(`Couldn't play ${name(cur)} here: the file's own sound instead`, 6000);
    use(tracks?.find((x) => x.browser) || null, { remember: false });
  });
  // A phone's screen off (or its browser left) during a movie or an episode (Q15): the browser stops the picture, so its
  // sound goes on alone from the server (the track playing, else the file's own) and the picture takes over from there
  // when it's back. Meanwhile the player's play, pause, place and seeks are the sound's (WebEngine), its events the player's.
  function awayTo(t) {
    clearInterval(timer); timer = 0; holding = false; clearTimeout(seekT);
    base = heard = Math.max(0, t);
    el.src = src(awayX, base);
    el.playbackRate = video.playbackRate;   // (a new source sets the rate back)
    if (want) el.play().catch(() => {});
  }
  const awayTime = () => (el.getAttribute("src") && !el.error ? base + (el.currentTime || 0) : heard);
  function background(on, go = false) {
    if (!on === !away) return away;
    if (on) {
      const x = cur || tracks?.find((y) => y.browser) || tracks?.[0];
      if (!x) return false;   // (its tracks not known yet: the browser stops it, as before)
      awayX = x; want = go || !video.paused; breaks = 0;
      if (!active) el.muted = video.muted;
      el.volume = video.volume;
      away = true;
      const t = video.currentTime;
      video.pause();
      awayTo(t);
      return true;
    }
    const t = awayTime(), play = want;
    away = false; want = false; awayX = null;
    video.currentTime = t;
    if (!active) { stop(); video.muted = el.muted; }
    if (play) video.play().catch(() => {});
    if (active) start(t);   // (the picture waits for the sound again)
    return false;
  }
  for (const [ev, what] of [["timeupdate", "time"], ["play", "state"], ["pause", "state"], ["playing", "state"], ["waiting", "state"]])
    el.addEventListener(ev, () => { if (away) WebEngine.relay(what); });
  el.addEventListener("timeupdate", () => { if (away && el.currentTime > 0) heard = base + el.currentTime; });
  el.addEventListener("waiting", () => { if (away) WebEngine.relay("buffering", true); });
  el.addEventListener("playing", () => { if (away) { breaks = 0; WebEngine.relay("buffering", false); } });
  el.addEventListener("ended", () => {
    if (!away) return;
    if (video.duration && heard < video.duration - 30 && breaks++ < 3) return awayTo(heard);   // (it broke off: from there)
    want = false; carry = Date.now();
    WebEngine.relay("ended");
  });
  // the sound follows the picture: a little faster or slower for a small drift, from the right place again for a big one
  function sync() {
    if (!active || holding || away) return;
    if (video.paused || video.ended) { if (!el.paused) el.pause(); return; }
    if (el.paused) el.play().catch(() => {});
    if (el.readyState < 3) return;
    const want = video.currentTime - base, d = el.currentTime - want;
    if (Math.abs(d) > 1.0 && Date.now() - restartAt > 3000) return start(video.currentTime);
    el.playbackRate = video.playbackRate * (Math.abs(d) < 0.03 ? 1 : 1 - Math.max(-0.05, Math.min(0.05, d * 0.5)));
  }
  video.addEventListener("pause", () => { if (active && !holding && !away) el.pause(); });
  video.addEventListener("play", () => {   // (the sound not loaded yet: the picture waits for it)
    if (!active || holding || away) return;
    if (el.readyState < 3) { holding = true; video.pause(); }
    el.play().catch(() => {});
  });
  video.addEventListener("waiting", () => { if (active && !holding && !away) el.pause(); });
  video.addEventListener("ratechange", () => { if (active && !holding && !away) el.playbackRate = video.playbackRate; });
  video.addEventListener("volumechange", () => { if (!active || away) return; el.volume = video.volume; if (!video.muted) { el.muted = false; video.muted = true; } });
  video.addEventListener("seeked", () => {   // (the place moved: the sound from there; a run of seeks, once)
    if (!active || holding || away) return;
    clearTimeout(seekT); seekT = setTimeout(() => { if (active && !away) start(video.currentTime); }, 250);
  });
  video.addEventListener("emptied", () => detach());   // (another video; stopping says so itself: WebEngine.stop)
  function detach() {
    if (away) { away = false; want = false; awayX = null; if (!active) video.muted = el.muted; }
    if (active) { video.muted = el.muted; active = false; }
    stop(); tracks = null; cur = null; vid = null; seq++;
  }
  // x: one of the version's tracks; null or the file's own first one: the video's own sound
  function use(x, { remember = true } = {}) {
    if (remember && x && Player.current) Titles.remember(Player.current, { audio: x.n === "lent" ? "en" : x.lang });
    cur = x;
    if (away) {   // (the sound alone: it goes on in the one picked, and the picture follows it when it's back)
      active = !!x && !x.browser;
      if (active) video.muted = true;
      awayX = x || tracks?.find((y) => y.browser) || tracks?.[0];
      if (awayX) awayTo(awayTime());
      Controls.tick?.();
      return;
    }
    if (!x || x.browser) {
      if (active) { video.muted = el.muted; active = false; }
      stop();
      Controls.tick?.();
      return;
    }
    if (!active) { el.muted = video.muted; video.muted = true; active = true; }
    start(video.currentTime);
    Controls.tick?.();
  }
  // what to start in: the show's remembered language, else the profile's, else the file's own (the server's copy when a
  // browser can't decode it)
  function first(plan) {
    const want = [Titles.picks(Player.current)?.audio, ...(plan.tracks?.audio || [])].filter(Boolean).map((l) => Titles.lang2(l));
    const own = tracks.filter((x) => x.n !== "lent"), lent = tracks.find((x) => x.n === "lent");
    for (const l of want) {
      const hit = own.find((x) => Titles.lang2(x.lang) === l && x.browser) || own.find((x) => Titles.lang2(x.lang) === l);
      if (hit) return hit;
      if (l === "en" && lent) return lent;
    }
    return own.find((x) => x.default) || own[0] || null;
  }
  async function attach(plan, it) {
    detach();
    if (!plan?.sound || Player.engine.native) return;
    const my = seq;
    vid = it?.id;
    let r;
    try { r = await api(plan.sound, { timeout: 60000 }); } catch { return; }
    if (my !== seq || Player.current?.id !== vid) return;
    tracks = r.tracks || [];
    if (!tracks.length) return;
    const x = first(plan);
    if (x && !x.browser) use(x, { remember: false });
    else cur = x;
    // the screen still off when Autoplay starts the next episode (the last one's sound played on to its end): this one
    // goes on as sound too, episode after episode (the owner's pick, 2026-11-07; it waited for the screen)
    if (carry && Date.now() - carry < 120000 && document.hidden && matchMedia("(pointer: coarse)").matches) { carry = 0; background(true, true); }
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) carry = 0; });
  function menu() {
    if (!tracks?.length) return toast("This version's sound tracks aren't known yet");
    Menu.show('<div class="menu-title">Audio</div>', tracks.map((x) => ({
      label: x.label, icon: (cur ? cur === x : x.browser) ? "check" : "blank",
      sub: x.n === "lent" ? "Lined up with this version by your server" : x.browser ? "" : "From your server, as it plays",
      run: () => { if (x !== cur) { use(x); toast(`Audio: ${name(x)}`); } },
    })));
  }
  return {
    attach, menu, use, el, detach, background, awayTo,
    get tracks() { return tracks; }, get active() { return active; }, get base() { return base; },
    get away() { return away; }, get awayTime() { return awayTime(); },
    awayPlay(on) { want = !!on; if (on) return el.play().catch(() => {}); el.pause(); },
    get label() { return cur ? name(cur) : tracks?.length ? name(tracks.find((x) => x.browser) || tracks[0]) : ""; },
    get choices() { return tracks?.length ? tracks.length > 1 || !tracks[0].browser : false; },
    toggleMute() { if (active || away) el.muted = !el.muted; else video.muted = !video.muted; },
    get muted() { return active || away ? el.muted : video.muted; },
  };
})();

// ------------------------------------------------------------ captions: how they look
// Per device (Account → Captions): where they sit, size, font, colours, outline, background.
// YouTube's caption files place each line (often at the left edge): by default they're put at
// the bottom, in the middle. The page's player styles them with ::cue and moves each cue as it
// shows; the app's player is handed the same choice (CaptionLook.kt).
const CC = (() => {
  const KEY = "tv.cc";
  const DEF = { pos: "bottom", size: 1, font: "default", color: "#FFFFFF", edge: "none", edgeColor: "#000000", bg: "#000000", bgOpacity: 0.6 };
  const COLORS = [["#FFFFFF", "White"], ["#FFFF00", "Yellow"], ["#00FF00", "Green"], ["#00FFFF", "Cyan"], ["#0000FF", "Blue"], ["#FF00FF", "Magenta"], ["#FF0000", "Red"], ["#000000", "Black"]];
  const FONTS = [["default", "Default"], ["sans", "Sans serif"], ["serif", "Serif"], ["mono", "Monospace"], ["casual", "Casual"], ["cursive", "Cursive"], ["smallcaps", "Small capitals"], ["condensed", "Condensed"], ["bold", "Bold"]];
  const CSSFONT = { default: "inherit", sans: "Roboto, Arial, sans-serif", serif: "Georgia, 'Times New Roman', serif", mono: "'Roboto Mono', 'Courier New', monospace",
    casual: "'Comic Sans MS', 'Comic Neue', casual, cursive", cursive: "'Brush Script MT', cursive", smallcaps: "Roboto, Arial, sans-serif", condensed: "'Roboto Condensed', 'Arial Narrow', sans-serif", bold: "Roboto, Arial, sans-serif" };
  const get = () => ({ ...DEF, ...(store.get(KEY, {}) || {}) });
  const rgba = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16 & 255}, ${n >> 8 & 255}, ${n & 255}, ${a})`; };
  function shadow(c) {
    const e = c.edgeColor;
    return { outline: `-1px -1px 0 ${e}, 1px -1px 0 ${e}, -1px 1px 0 ${e}, 1px 1px 0 ${e}, 0 0 2px ${e}`, shadow: `2px 2px 3px ${e}`,
      raised: `-1px -1px 0 rgba(255,255,255,.35), 1px 1px 0 ${e}`, depressed: `1px 1px 0 rgba(255,255,255,.35), -1px -1px 0 ${e}` }[c.edge] || "none";
  }
  function css(c = get()) {
    return `color: ${c.color}; background-color: ${rgba(c.bg, c.bgOpacity)}; font-family: ${CSSFONT[c.font] || "inherit"};
      font-size: ${Math.round(c.size * 100)}%; text-shadow: ${shadow(c)}; ${c.font === "smallcaps" ? "font-variant: small-caps;" : ""} ${c.font === "bold" ? "font-weight: 700;" : ""}`;
  }
  // The captions are drawn by the page (#cc-layer over the video), not by the browser: the look
  // then works in every browser and in the pop-out window, and they move up over the controls.
  // (The browser's own drawing is hidden in style.css; the text tracks still say what to show.)
  function apply() {
    const c = get();
    let st = $("#cc-style");
    if (!st) { st = document.createElement("style"); st.id = "cc-style"; document.head.append(st); }
    st.textContent = `.cc-layer .cc-line { ${css(c)} font-size: calc(var(--cc-px, 18px) * ${c.size}); }`;
    Pop.styles();
    try { window.EncoreTVAndroid?.setCaptionStyle?.(JSON.stringify(c)); } catch { /* older app */ }
    draw();
  }
  const video = $("#video"), layer = $("#cc-layer");
  // what to show now: the cues of the track that's on (the player shows one at a time)
  function draw() {
    if (!layer) return;
    sizer();
    const c = get(), cues = [];
    for (const t of video.textTracks) if (t.mode === "showing") for (const q of t.activeCues || []) cues.push(q);
    layer.className = `cc-layer pos-${c.pos}`;
    layer.style.left = layer.style.top = "";
    if (c.pos === "custom") { layer.style.left = `${c.x * 100}%`; layer.style.top = `${c.y * 100}%`; }
    layer.replaceChildren(...cues.map((q) => {
      const line = document.createElement("div");
      line.className = "cc-line";
      try { line.append(q.getCueAsHTML()); } catch { line.textContent = q.text || ""; }   // (VTT's own tags: italics, words as they're said)
      if (c.pos === "video") {   // where the caption file says, as near as the page can
        const start = q.align === "start" || q.align === "left", end = q.align === "end" || q.align === "right";
        line.style.alignSelf = start ? "flex-start" : end ? "flex-end" : "center";
        line.style.textAlign = start ? "left" : end ? "right" : "center";
        if (start && typeof q.position === "number") line.style.marginLeft = `${q.position}%`;
      }
      return line;
    }));
    layer.hidden = !cues.length;
  }
  // the size follows the picture: about YouTube's at size Normal
  function sizer() { const h = layer?.parentNode?.clientHeight || 0; if (h) layer.style.setProperty("--cc-px", `${Math.max(12, Math.round(h * 0.045))}px`); }
  if (layer && window.ResizeObserver) new ResizeObserver(sizer).observe(layer.parentNode);   // (and on each caption: the pop-out is another window)
  const replace = () => draw();
  // the CC button (both players): which captions, their look, and moving them
  function menu() {
    const E = Player.engine, list = E.captions?.() || [], on = list.find((c) => c.active);
    if (E.native) return;   // (the app's own CC button does this: CaptionLook.kt)
    Menu.show('<div class="menu-title">Captions</div>', [
      { label: "Off", icon: on ? "blank" : "check", run: () => { E.setCaptions(-1); setTimeout(() => Controls.tick(), 50); } },
      ...list.map((c) => ({ label: c.label, icon: c.active ? "check" : "blank", run: () => { E.setCaptions(c.id); setTimeout(() => Controls.tick(), 50); } })),
      { title: " " },
      { label: "Caption style…", icon: "gear", run: () => styleSheet() },
      { label: "Move captions…", icon: "chapters", run: () => move() },
    ]);
  }
  // the style, right there in the player (the same as Account → Captions)
  function styleSheet() {
    Menu.show(`<div class="menu-title">Caption style</div><div class="cc-sheet">${panel(true)}</div>`, [{ label: "Done", icon: "check", run: () => {} }]);
    wire();
  }
  // Move captions: a sample caption over the picture, dragged (or moved with the arrows), kept with OK
  function move() {
    const stage = $("#stage");
    if (!stage || !$("#stage-slot")?.contains(stage) && !document.fullscreenElement && !Pop.active) { toast("Open the video first"); return; }
    const c = get(), box = document.createElement("div");
    box.className = "cc-move"; box.tabIndex = 0;
    box.innerHTML = `<span class="cc-move-cap" style="${css(c)}">Drag the captions where you want them</span>
      <div class="cc-move-bar"><button class="btn small" data-m="center">Middle</button><button class="btn small" data-m="cancel">Cancel</button><button class="btn small accent" data-m="ok">OK</button></div>`;
    stage.append(box);
    const cap = box.querySelector(".cc-move-cap");
    let x = c.pos === "custom" ? c.x : 0.5, y = c.pos === "custom" ? c.y : (c.pos === "top" ? 0.1 : 0.85);
    const draw = () => { cap.style.left = `${x * 100}%`; cap.style.top = `${y * 100}%`; };
    draw();
    const clamp = (v) => Math.max(0.04, Math.min(0.96, v));
    const done = (keep) => {
      box.remove(); document.removeEventListener("keydown", keys, true);
      if (keep) { store.set(KEY, { ...get(), pos: "custom", x: +x.toFixed(3), y: +y.toFixed(3) }); apply(); replace(); toast("Captions: kept there (Account → Captions to change)"); }
    };
    let drag = null;
    cap.addEventListener("pointerdown", (e) => { drag = { id: e.pointerId }; cap.setPointerCapture(e.pointerId); e.preventDefault(); });
    cap.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const r = stage.getBoundingClientRect();
      x = clamp((e.clientX - r.left) / r.width); y = clamp((e.clientY - r.top) / r.height); draw();
    });
    cap.addEventListener("pointerup", () => { drag = null; });
    box.addEventListener("click", (e) => { const b = e.target.closest("[data-m]"); if (!b) return;
      if (b.dataset.m === "center") { x = 0.5; draw(); } else done(b.dataset.m === "ok"); });
    // the remote and the keyboard: arrows move it, OK keeps it, Back / Escape leaves it as it was
    function keys(e) {
      const step = e.shiftKey ? 0.1 : 0.03, k = e.key;
      if (k === "ArrowLeft") x = clamp(x - step); else if (k === "ArrowRight") x = clamp(x + step);
      else if (k === "ArrowUp") y = clamp(y - step); else if (k === "ArrowDown") y = clamp(y + step);
      else if (k === "Enter" && !e.target.closest?.(".cc-move-bar")) done(true);
      else if (k === "Escape" || k === "Backspace") done(false);
      else return;
      draw(); e.preventDefault(); e.stopPropagation();
    }
    document.addEventListener("keydown", keys, true);
    box.focus({ preventScroll: true });
  }
  // the app moved them (its own Move captions): keep it here too, so Account shows it
  function fromApp(x, y) { store.set(KEY, { ...get(), pos: "custom", x, y }); apply(); }
  const watch = (t) => { if (t.__ccWatched) return; t.__ccWatched = true; t.addEventListener("cuechange", draw); };
  video.textTracks.addEventListener("addtrack", (e) => watch(e.track));
  video.textTracks.addEventListener("change", draw);   // turned on or off
  for (const t of video.textTracks) watch(t);
  // Account → Captions
  const sel = (k, opts, v) => `<select data-cc="${k}" aria-label="${k}">${opts.map(([val, n]) => `<option value="${val}" ${String(v) === String(val) ? "selected" : ""}>${n}</option>`).join("")}</select>`;
  function panel(inPlayer = false) {
    const c = get();
    const row = (label, html) => `<label class="sb-row"><span>${label}</span>${html}</label>`;
    return `<div class="panel" id="acc-cc"><h2 class="panel-h">Captions</h2>
      ${inPlayer ? "" : '<p class="muted small" style="margin-top:0">On this device. Turn captions on, or move them by dragging, from the player\'s CC button.</p>'}
      <div class="cc-preview"><span id="cc-sample" style="${css(c)}">This is how captions look</span></div>
      ${row("Where", sel("pos", [["bottom", "Bottom, in the middle"], ["top", "Top, in the middle"], ...(c.pos === "custom" ? [["custom", "Where you moved them"]] : []), ["video", "Where the video puts them"]], c.pos))}
      ${row("Size", sel("size", [[0.75, "Small"], [1, "Normal"], [1.25, "Large"], [1.5, "Larger"], [2, "Huge"]], c.size))}
      ${row("Font", sel("font", FONTS, c.font))}
      ${row("Text colour", sel("color", COLORS, c.color))}
      ${row("Outline", sel("edge", [["none", "None"], ["outline", "Outline"], ["shadow", "Drop shadow"], ["raised", "Raised"], ["depressed", "Depressed"]], c.edge))}
      ${row("Outline colour", sel("edgeColor", COLORS, c.edgeColor))}
      ${row("Background", sel("bg", COLORS, c.bg))}
      ${row("Background opacity", sel("bgOpacity", [[0, "None"], [0.25, "25%"], [0.5, "50%"], [0.6, "60%"], [0.75, "75%"], [1, "Solid"]], c.bgOpacity))}
      <div class="actions"><button class="btn small" id="cc-reset">Back to the defaults</button></div></div>`;
  }
  function wire() {
    const box = $("#acc-cc"); if (!box) return;
    box.addEventListener("change", (e) => {
      const k = e.target.dataset.cc; if (!k) return;
      const c = get();
      c[k] = k === "size" || k === "bgOpacity" ? +e.target.value : e.target.value;
      store.set(KEY, c); apply(); replace();
      $("#cc-sample").setAttribute("style", css(c));
    });
    $("#cc-reset").onclick = () => {
      store.set(KEY, {}); apply(); replace(); toast("Captions: the defaults again");
      if (box.closest("#menu")) Menu.close(); else route();
    };
  }
  // the C key (a browser's player): captions off, or back on (the ones on before, else English, else the first)
  let lastCc = null;
  function toggle() {
    const E = Player.engine, list = E.captions?.() || [], on = list.find((c) => c.active);
    if (E.native || !list.length) return null;
    if (on) { lastCc = on.label; E.setCaptions(-1); return ""; }
    const c = list.find((x) => x.label === lastCc) || list.find((x) => /^en\b|english/i.test(x.label || "")) || list[0];
    E.setCaptions(c.id);
    return c.label || "on";
  }
  return { apply, panel, wire, get, menu, toggle, styleSheet, move, fromApp, draw };
})();

// ------------------------------------------------------------ SponsorBlock
// Sponsors, intros, reminders... from SponsorBlock (asked by the server). Each kind is skipped by
// itself (with an Undo), gets a Skip button, or is left alone: the profile's choice (Account page).
// In the Android app the app's player does it (also with the screen off); older apps: done here.
const SB = {
  sponsor: ["Sponsor", "#00d400"], selfpromo: ["Self-promotion", "#ffff00"], interaction: ["Reminder", "#cc00ff"],
  intro: ["Intro", "#00ffff"], outro: ["Outro", "#0202ed"], preview: ["Preview", "#008fd6"],
  filler: ["Filler", "#7300ff"], music_offtopic: ["Non-music part", "#ff9900"], poi_highlight: ["Highlight", "#ff1684"],
};
const SB_DEFAULTS = { markers: true, sponsor: "auto", selfpromo: "auto", interaction: "auto", intro: "button", outro: "button",
  preview: "button", filler: "button", music_offtopic: "button", poi_highlight: "button" };
const Sponsor = (() => {
  const E = () => Player.engine;
  const btn = $("#sb-skip"), bar = $("#ctl-marks");
  let segs = [], id = null, undone = new Set(), started = 0, seq = 0, native = false, warmed = new Set(), credits = null;
  const prefs = () => ({ ...SB_DEFAULTS, ...(state.me?.settings?.sponsorblock || {}) });
  function clear() {
    seq++; segs = []; id = null; credits = null; showFor = null; undone = new Set(); warmed = new Set(); btn.hidden = true; bar.hidden = true; bar.innerHTML = "";
    if (native) { native = false; try { window.EncoreTVAndroid.setSegments("null"); } catch { /* older app */ } }
  }
  async function load(d) {
    const my = ++seq, p = prefs();
    let items = [];
    try { items = (await api(`/api/tv/segments/${enc(d.id)}`)).items || []; } catch { return; }
    if (my !== seq) return;
    id = d.id; started = Date.now();
    segs = items.map((x) => ({ ...x, action: p[x.category] || "off", label: SB[x.category]?.[0] || x.category }))
      .filter((x) => x.action !== "off");
    const B = window.EncoreTVAndroid;
    native = !!(E().native && typeof B?.setSegments === "function");
    if (native) {
      try { B.setSegments(JSON.stringify({ id, markers: p.markers, items: segs.map((x) => ({ ...x, color: SB[x.category]?.[1] || "#fff" })) })); }
      catch { native = false; }
    }
    if (!native) drawBar(p.markers ? segs : [], d.duration);
  }
  // an anime episode (or film): its intro, recap and credits, from AniSkip (by the episode and the file's length), with
  // the profile's choices (Account → Anime); then the same Skip button / skipping as SponsorBlock's
  const ANIME = { intro: ["Intro", SB.intro[1]], recap: ["Recap", SB.preview[1]], outro: ["Credits", SB.outro[1]] };
  async function loadAnime(it, dur) {
    const p = parsedKind(it.id); if (!p) return;
    const my = ++seq, choice = { intro: "button", recap: "button", outro: "button", ...(state.me?.settings?.anime_skip || {}) };
    let items = [];
    try { items = (await api(`/api/tv/anime/skips/${p.kind}/${enc(p.item)}?len=${Math.round(dur)}`)).items || []; } catch { return; }
    if (my !== seq || Player.current?.id !== it.id) return;
    id = it.id; started = Date.now();
    const ed = items.find((x) => x.category === "outro" && x.start > dur * 0.5);   // (where the credits start: Up next's moment, whatever's skipped)
    credits = ed ? { id: it.id, at: ed.start } : null;
    segs = items.map((x) => ({ ...x, action: choice[x.category] || "off", label: ANIME[x.category]?.[0] || x.category })).filter((x) => x.action !== "off");
    if (!items.length) return 0;
    if (segs.length) hand(segs, dur);
    return items.length;
  }
  // the segments to the players: the app's own Skip button (setSegments), or this page's, and the bar's marks
  function hand(list, dur) {
    const B = window.EncoreTVAndroid;
    native = !!(E().native && typeof B?.setSegments === "function");
    if (native) {
      try { B.setSegments(JSON.stringify({ id, markers: true, items: list.map((x) => ({ ...x, color: ANIME[x.category]?.[1] || "#fff" })) })); }
      catch { native = false; }
    }
    if (!native) drawBar(list.map((x) => ({ ...x, category: x.category === "recap" ? "preview" : x.category })), dur);
  }
  // a regular show's episode (not anime): its intro, recap and credits from TheIntroDB, then IntroDB (asked from this
  // device: their terms), else the intro this server learned from hand skips; the profile's choices (Account → Shows)
  let showFor = null;   // {id, item, community, contribute, dur}: the episode the hand skips below are for
  async function loadShow(it, dur) {
    const p = parsedKind(it.id); if (p?.kind !== "series") return 0;
    const my = ++seq, choice = { intro: "button", recap: "button", outro: "button", ...(state.me?.settings?.show_skip || {}) };
    let info;
    try { info = await api(`/api/tv/shows/skips/series/${enc(p.item)}?len=${Math.round(dur)}`); } catch { return 0; }
    let items = [], from = "";
    for (const src of info.sources || []) {
      try {
        const r = await fetch(src.url, { credentials: "omit", referrerPolicy: "no-referrer", signal: AbortSignal.timeout?.(8000) });
        if (r.ok) items = community(src.kind, await r.json(), dur);
      } catch { /* not there, or slow: the next one */ }
      if (my !== seq || Player.current?.id !== it.id) return 0;
      if (items.length) { from = src.name; break; }
    }
    const learned = !items.length && (info.learned || []).length;
    if (learned) items = info.learned.filter((x) => x.end > x.start).map((x) => ({ id: `learned-${x.category}`, category: x.category, start: x.start, end: x.end }));
    showFor = { id: it.id, item: p.item, community: !!from, contribute: !!info.contribute, dur };
    if (!items.length) return 0;
    id = it.id; started = Date.now();
    const ed = items.find((x) => x.category === "outro" && x.start > dur * 0.5);
    credits = ed ? { id: it.id, at: ed.start } : null;
    segs = items.map((x) => ({ ...x, action: choice[x.category] || "off", label: ANIME[x.category]?.[0] || x.category, from: from || "learned" })).filter((x) => x.action !== "off");
    if (segs.length) hand(segs, dur);
    return items.length;
  }
  // TheIntroDB's ({intro: [{start_ms, end_ms}], recap, credits, preview}; a null start: from the beginning, a null end:
  // to the end) or IntroDB's ({intro: {start_sec, end_sec}, recap, outro}) -> [{id, category, start, end}]
  function community(kind, d, dur) {
    const out = [], ok = (a, b) => Number.isFinite(a) && Number.isFinite(b) && a >= 0 && b - a >= 1 && (!dur || a < dur);
    const add = (cat, a, b) => { if (ok(a, b)) out.push({ id: `${kind}-${cat}-${Math.round(a)}`, category: cat, start: Math.round(a * 10) / 10, end: Math.round(Math.min(b, dur || b) * 10) / 10 }); };
    if (!d || typeof d !== "object") return out;
    if (kind === "theintrodb") {
      for (const [k, cat] of [["intro", "intro"], ["recap", "recap"], ["credits", "outro"]]) {
        const x = (Array.isArray(d[k]) ? d[k] : [])[0];
        if (x) add(cat, x.start_ms == null ? 0 : x.start_ms / 1000, x.end_ms == null ? dur : x.end_ms / 1000);
      }
    } else {
      for (const [k, cat] of [["intro", "intro"], ["recap", "recap"], ["outro", "outro"]]) {
        const x = d[k];
        if (x && typeof x === "object") add(cat, x.start_sec ?? 0, x.end_sec ?? dur);
      }
    }
    return out.sort((a, b) => a.start - b.start);
  }
  // a skip forward by hand early in an episode (one jump, or presses close together): learned for the show on this
  // server; with the profile's TheIntroDB key and nothing there for it yet, an offer to send it (they confirm). Not the
  // Skip button's own jumps (they land at a segment's end)
  let lastT = null, lastW = 0, acc = null;
  function watchHand() {
    const cur = Player.current, t = E().time, w = Date.now();
    if (!showFor || cur?.id !== showFor.id || E().live || E().paused) { lastT = null; acc = null; return; }
    if (lastT != null) {
      const dt = t - lastT, dw = (w - lastW) / 1000;
      const ours = segs.some((x) => Math.abs(t - x.end) < 2);
      if (dt > dw + 4 && !ours) acc = acc && w - acc.at < 4000 ? { ...acc, to: t, at: w } : { from: lastT, to: t, at: w };
      else if (dt < -2) acc = null;
    }
    lastT = t; lastW = w;
    if (acc && w - acc.at > 4000) { const a = acc; acc = null; learn(a.from, a.to); }
  }
  async function learn(from, to) {
    const f = showFor, len = to - from;
    if (!f || len < 20 || len > 180 || from > Math.min(600, (f.dur || 1800) / 3)) return;
    try { await api("/api/tv/shows/skips/learn", { method: "POST", body: { item: f.item, start: from, end: to, len: Math.round(f.dur || 0) } }); } catch { return; }
    if (f.contribute && !f.community) {
      toast(`Send this intro (${fmtTime(from)}–${fmtTime(to)}) to TheIntroDB?`, 12000, { label: "Send", run: async () => {
        try { const r = await api("/api/tv/shows/skips/contribute", { method: "POST", body: { item: f.item, start: from, end: to, len: Math.round(f.dur || 0) } });
          toast(r.already ? "TheIntroDB has it already" : "Sent to TheIntroDB: it's reviewed before it shows for everyone"); } catch (e) { toast(e.message); }
      } });
    }
  }
  const parsedKind = (k) => { const m = /^a:([a-z]{1,12}):(.+)$/.exec(k || ""); return m ? { kind: m[1], item: m[2] } : null; };
  function drawBar(list, dur) {
    bar.hidden = !list.length || !dur;
    bar.innerHTML = bar.hidden ? "" : list.map((x) => {
      const w = x.start === x.end ? 0.6 : ((x.end - x.start) / dur) * 100;
      return `<i style="left:${(x.start / dur) * 100}%;width:${w}%;background:${SB[x.category]?.[1] || "#fff"}" title="${esc(x.label)}"></i>`;
    }).join("");
  }
  // twice a second or so: what the time is now, and what to do about it
  // ~25 s before a skip: the server fetches what comes right after it, so the jump doesn't stall
  function warm(t) {
    for (const x of segs) {
      if (x.category === "poi_highlight" || undone.has(x.id) || warmed.has(x.id) || String(id).startsWith("a:")) continue;   // (YouTube's pieces only)
      if (t < x.start - 25 || t >= x.start) continue;
      warmed.add(x.id);
      api(`/api/tv/warm/${enc(id)}`, { method: "POST", body: { t: x.end } }).catch(() => {});
    }
  }
  function tick() {
    if (!segs.length || Player.current?.id !== id || E().live) return;
    warm(E().time);
    if (native) return;   // the app skips by itself (Sponsor.kt)
    const t = E().time;
    let show = null;
    for (const x of segs) {
      if (undone.has(x.id)) continue;
      if (x.category === "poi_highlight") {
        if (t < x.start - 1 && Date.now() - started < 10000) show = { text: "Jump to highlight", to: x.start, seg: x };
        continue;
      }
      if (t < x.start || t >= x.end - 0.3) continue;
      if (x.action === "auto") {
        E().time = x.end;
        toast(`Skipped ${x.label.toLowerCase()}`, 4000, { label: "Undo", run: () => { undone.add(x.id); E().time = x.start; } });
        return;
      }
      show = { text: `Skip ${x.label.toLowerCase()}`, to: x.end, seg: x };
    }
    btn.hidden = !show;
    if (show) {
      btn.textContent = `${show.text} ›`;
      btn.onclick = () => { undone.add(show.seg.id); btn.hidden = true; E().time = show.to; };
    }
  }
  // the segments this profile skips by itself, for a video on a Chromecast (ChromeRun does the skipping)
  async function castSegments(vid) {
    const p = prefs();
    try { return ((await api(`/api/tv/segments/${enc(vid)}`)).items || []).filter((x) => p[x.category] === "auto" && x.category !== "poi_highlight" && x.end > x.start)
      .map((x) => ({ ...x, label: SB[x.category]?.[0] || x.category })); } catch { return []; }
  }
  return { load, loadAnime, loadShow, community, watchHand, tick, clear, castSegments, creditsAt: (vid) => (credits && credits.id === vid ? credits.at : null) };
})();

// --------------------------------------------------- the page's own player controls
// (the browser's built-in ones can't show chapters, preview pictures or SponsorBlock marks).
// Seek bar cut into chapters; preview pictures while you hover or drag (one small sheet, fetched
// only then); keyboard: space/k, j/l ±10 s, ←/→ ±5 s, 0-9 = 0-90 %, f, m, Shift+N/P chapters.
// Hidden after 3 s without input while playing; no timers run while they're hidden.
const Controls = (() => {
  const stage = $("#stage"), video = $("#video"), ctl = $("#ctl"), bar = $("#ctl-bar"), pieces = $("#ctl-pieces");
  const knob = $("#ctl-knob"), prev = $("#ctl-preview"), thumb = $("#ctl-thumb");
  const E = () => Player.engine;
  let chapters = [], hideT = null, dragging = false, drawnFor = null, dur = 0;
  const on = () => !Player.engine.native && (!!$("#stage-slot") || Pop.active) && !!Player.current;
  setIcon($("#ctl-prevch"), "prevch"); setIcon($("#ctl-nextch"), "next"); setIcon($("#ctl-pip"), "pip"); setIcon($("#ctl-settings"), "gear");
  // theater mode: the video across the whole width, Up next below (remembered on this device)
  const theater = (on = !document.body.classList.contains("theater")) => {
    document.body.classList.toggle("theater", on); store.set("tv.theater", on);
    setIcon($("#ctl-theater"), on ? "theaterOff" : "theater");
    $("#ctl-theater").setAttribute("aria-label", on ? "Default view" : "Theater mode");
  };
  theater(store.get("tv.theater", false));
  const vol = $("#ctl-vol");
  video.volume = store.get("tv.volume", 1); vol.value = video.volume;

  // the part of the bar: 0..duration, or for live the part YouTube keeps (shown relative to its start)
  const win = () => (E().live ? E().seekRange() : { a: 0, b: dur });
  function chaptersOf(d) {
    if (E().live) { const w = E().seekRange(); dur = Math.max(1, w.b - w.a); return [{ start: 0, end: dur, title: "" }]; }
    dur = E().duration || d?.duration || 0;
    const c = (d?.chapters || []).filter((x) => x.start < dur).sort((a, b) => a.start - b.start);
    if (c.length < 2) return [{ start: 0, end: dur, title: "" }];
    return c.map((x, i) => ({ start: i ? x.start : 0, end: c[i + 1] ? c[i + 1].start : dur, title: x.title }));
  }
  function build() {
    const d = Player.current;
    chapters = chaptersOf(d);
    drawnFor = d?.id + ":" + dur;
    pieces.innerHTML = chapters.map((c) => `<div class="ctl-piece" style="left:${(c.start / dur) * 100}%;width:calc(${((c.end - c.start) / dur) * 100}% - ${chapters.length > 1 ? 3 : 0}px)"><i class="ctl-buf"></i><i class="ctl-fill"></i></div>`).join("");
    $("#ctl-prevch").hidden = $("#ctl-nextch").hidden = chapters.length < 2;
  }
  const chapterAt = (t) => chapters.findLast?.((c) => t >= c.start) || chapters.filter((c) => t >= c.start).pop() || chapters[0];
  function update() {
    if (ctl.hidden) return;
    const live = E().live;
    if (live) build();   // a live window moves: redraw its one piece each time (cheap)
    else if (!dur || drawnFor !== Player.current?.id + ":" + (E().duration || Player.current?.duration || 0)) build();
    if (!dur) return;
    const { a } = win(), abs = dragging ? +bar.dataset.t : E().time, t = abs - a;   // t: on the bar
    let bufEnd = 0;
    try { const b = video.buffered; for (let i = 0; i < b.length; i++) if (b.start(i) <= abs + 1) bufEnd = Math.max(bufEnd, b.end(i) - a); } catch { /* none */ }
    pieces.querySelectorAll(".ctl-piece").forEach((el, i) => {
      const c = chapters[i], len = c.end - c.start || 1;
      el.firstChild.style.width = `${Math.max(0, Math.min(1, (bufEnd - c.start) / len)) * 100}%`;
      el.lastChild.style.width = `${Math.max(0, Math.min(1, (t - c.start) / len)) * 100}%`;
    });
    knob.style.left = `${(t / dur) * 100}%`;
    bar.setAttribute("aria-valuemax", Math.round(dur)); bar.setAttribute("aria-valuenow", Math.round(t)); bar.setAttribute("aria-valuetext", fmtTime(t));
    const behind = dur - t, tm = $("#ctl-time");
    tm.textContent = live ? (behind < 12 ? "● LIVE" : `−${fmtTime(behind)} · Go live`) : `${fmtTime(t)} / ${fmtTime(dur)}`;
    tm.classList.toggle("live", live); tm.classList.toggle("behind", live && behind >= 12);
    $("#ctl-chapter").textContent = chapters.length > 1 ? `• ${chapterAt(t).title}` : "";
    setIcon($("#ctl-play"), E().paused ? "play" : "pause");
    $("#ctl-play").setAttribute("aria-label", E().paused ? "Play" : "Pause");
    setIcon($("#ctl-mute"), WebSound.muted || !video.volume ? "muted" : "volume");
    setIcon($("#ctl-full"), document.fullscreenElement ? "unfull" : "full");
    const addon = Player.current?.type === "addon", cc = E().captions?.() || [];
    $("#ctl-cc").hidden = addon ? !AddonSubs.count : !cc.length;
    $("#ctl-cc").classList.toggle("on", addon ? AddonSubs.on : cc.some((c) => c.active));
    $("#ctl-settings").hidden = addon;   // (one file: no qualities to pick; the versions are in More)
    $("#ctl-aspect").hidden = !addon;
    $("#ctl-fx").hidden = !!E().live;
    $("#ctl-fx").classList.toggle("on", Sound.now.mode !== "off");
    $("#ctl-fx").setAttribute("aria-label", `Sound: ${Sound.label(Sound.now)}`);
    $("#ctl-aspect").classList.toggle("on", addon && Picture.mode !== "fit");
  }
  function show() {
    if (!on()) return;
    const was = ctl.hidden;
    ctl.hidden = false; stage.classList.add("ctl-on");
    if (was) { update(); drawBig(); }
    clearTimeout(hideT);
    hideT = setTimeout(() => { if (!E().paused && !dragging && !Quality.isOpen() && !ctl.matches(":focus-within, :hover")) hide(); else show(); }, 3000);
  }
  function hide() { clearTimeout(hideT); ctl.hidden = true; stage.classList.remove("ctl-on", "big-ctl"); prev.hidden = true; if (Quality.isOpen()) Quality.toggle(false); }

  // preview picture + chapter title for a time on the bar
  function level() {
    const lv = Player.current?.storyboards || [];
    if (!lv.length || document.body.dataset.layout === "text") return null;
    return (tvMode || document.fullscreenElement) ? lv[lv.length - 1] : lv[0];
  }
  function preview(t, x) {
    const lv = level(), c = chapters.length > 1 ? chapterAt(t) : null;
    prev.hidden = false;
    thumb.hidden = !lv;
    if (lv) {
      const per = lv.cols * lv.rows, i = Math.floor(t / lv.interval), sheet = Math.min(Math.floor(i / per), lv.count - 1), k = i - sheet * per;
      const col = k % lv.cols, row = Math.min(Math.floor(k / lv.cols), lv.rows - 1);
      thumb.style.width = `${lv.width}px`; thumb.style.height = `${lv.height}px`;
      thumb.style.backgroundImage = `url("/api/tv/storyboard/${enc(Player.current.id)}/${lv.level}/${sheet}")`;
      thumb.style.backgroundSize = `${lv.cols * lv.width}px ${lv.rows * lv.height}px`;
      thumb.style.backgroundPosition = `-${col * lv.width}px -${row * lv.height}px`;
    }
    $("#ctl-ptitle").textContent = c?.title || "";
    $("#ctl-ptime").textContent = E().live ? `−${fmtTime(Math.max(0, win().b - t))}` : fmtTime(t);
    const z = Pop.active ? 1 : Layout.zoom, w = prev.offsetWidth, sr = stage.getBoundingClientRect();   // client px -> CSS px under zoom
    prev.style.left = `${Math.max(4, Math.min(sr.width / z - w - 4, (x - sr.left) / z - w / 2))}px`;
  }
  const timeAt = (clientX) => { const r = bar.getBoundingClientRect(); return win().a + Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * dur; };
  bar.addEventListener("pointermove", (e) => {
    if (!dur) return;
    const t = timeAt(e.clientX);
    if (dragging) { bar.dataset.t = t; update(); }
    preview(t, e.clientX); show();
  });
  bar.addEventListener("pointerleave", () => { if (!dragging) prev.hidden = true; });
  bar.addEventListener("pointerdown", (e) => {
    if (!dur) return;
    dragging = true; bar.setPointerCapture(e.pointerId);
    bar.dataset.t = timeAt(e.clientX); preview(+bar.dataset.t, e.clientX); update();
  });
  const endDrag = (e) => {
    if (!dragging) return;
    dragging = false; prev.hidden = true;
    E().time = timeAt(e.clientX);   // one seek when you let go, so the stream isn't refetched for every step
    update(); show();
  };
  bar.addEventListener("pointerup", endDrag);
  bar.addEventListener("pointercancel", () => { dragging = false; prev.hidden = true; });

  function seekBy(s) { const w = win(), t = Math.max(w.a, Math.min(E().live ? w.b - 2 : (dur || E().duration), E().time + s)); E().time = t; flash(t); }
  function flash(t) { show(); if (level() || chapters.length > 1) { const r = bar.getBoundingClientRect(); preview(t, r.left + (t / (dur || 1)) * r.width); clearTimeout(flash.t); flash.t = setTimeout(() => { if (!dragging) prev.hidden = true; }, 900); } update(); }
  function chapter(dir) {
    const t = E().time, i = chapters.indexOf(chapterAt(t));
    const to = dir > 0 ? chapters[i + 1]?.start : (t - chapters[i].start > 3 ? chapters[i].start : chapters[Math.max(0, i - 1)].start);
    if (to != null) { E().time = to; flash(to); }
  }
  const toggle = () => (E().paused ? E().play() : E().pause());
  // ---- every option, for the More list (standard controls) and the big controls' buttons
  const ctlStyle = () => store.get("tv.ctlStyle", "standard");
  const isBig = () => ctlStyle() === "big" && document.fullscreenElement === stage;
  function chaptersMenu() {
    if (chapters.length < 2) return;
    Menu.show('<div class="menu-title">Chapters</div>', chapters.map((c) => ({ label: `${fmtTime(c.start)}  ${c.title}`, icon: "chapters", run: () => { E().time = c.start; flash(c.start); } })));
  }
  // parts of the watch page: out of full screen first
  async function toPart(sel, open) {
    if (document.fullscreenElement) await document.exitFullscreen().catch(() => {});
    const el = $(sel); if (!el) return;
    if (open && "open" in el) el.open = true;
    el.scrollIntoView({ block: "start", behavior: "smooth" });
  }
  function options() {
    const v = Player.current; if (!v) return [];
    const vid = $("#video"), loop = vid.loop, live = E().live, ch = v.channel || {};
    if (v.type === "twitch") {   // a Twitch stream: the player's own, nothing YouTube's
      return [
        { k: "play", top: true, icon: E().paused ? "play" : "pause", label: E().paused ? "Play" : "Pause", run: toggle, only: "big" },
        Pop.can() || document.pictureInPictureEnabled ? { k: "pip", top: true, icon: "pip", label: Pop.active ? "Back into the page" : "Pop out the player", run: () => $("#ctl-pip").click() } : null,
        { k: "fx", top: true, icon: "eq", on: Sound.now.mode !== "off", label: `Sound: ${Sound.label(Sound.now)}`, run: () => Sound.menu() },
        { k: "sleep", icon: "clock", on: Sleep.on, label: Sleep.label(), run: () => Sleep.menu() },
        { k: "stats", icon: "chart", label: "Stats", run: () => PlayStats.show() },
        chapters.length > 1 ? { k: "chapters", top: true, icon: "chapters", label: "Chapters", run: chaptersMenu } : null,
        { k: "full", icon: "unfull", label: "Exit full screen", run: () => fullscreen(), only: "big" },
      ].filter(Boolean);
    }
    if (v.type === "addon") {   // a movie or an episode: its versions and subtitles, nothing YouTube's (comments, Up next, likes…)
      const p = Titles.parse(v.id);
      return [
        { k: "play", top: true, icon: E().paused ? "play" : "pause", label: E().paused ? "Play" : "Pause", run: toggle, only: "big" },
        v.season != null ? { k: "next", top: true, icon: "next", label: "Next episode", run: () => Player.next(), only: "big" } : null,
        Pop.can() || document.pictureInPictureEnabled ? { k: "pip", top: true, icon: "pip", label: Pop.active ? "Back into the page" : "Pop out the player", run: () => $("#ctl-pip").click() } : null,
        { k: "versions", icon: "film", label: "Other versions…", run: () => Titles.pick(p.kind, p.item, Titles.pending.get(v.id) || { title: v.title, name: v.name }) },
        v.season != null && !kidMode() ? { k: "wrongep", icon: "refresh", label: "Wrong episode?", run: () => wrongEpisode(v.id, p, Titles.pending.get(v.id) || v) } : null,
        WebSound.choices ? { k: "audio", icon: "audio", label: `Audio: ${WebSound.label}`, run: () => WebSound.menu() } : null,
        AddonSubs.count ? { k: "cc", icon: "cc", on: AddonSubs.on, label: "Subtitles", run: () => AddonSubs.menu() } : null,
        { k: "picture", top: true, icon: "aspect", on: Picture.mode !== "fit", label: `Picture size: ${Picture.name}`, run: () => Picture.menu() },
        { k: "fx", top: true, icon: "eq", on: Sound.now.mode !== "off", label: `Sound: ${Sound.label(Sound.now)}`, run: () => Sound.menu() },
        { k: "sleep", icon: "clock", on: Sleep.on, label: Sleep.label(), run: () => Sleep.menu() },
        { k: "stats", icon: "chart", label: "Stats", run: () => PlayStats.show() },
        { k: "full", icon: "unfull", label: "Exit full screen", run: () => fullscreen(), only: "big" },
      ].filter(Boolean);
    }
    return [
      { k: "play", top: true, icon: E().paused ? "play" : "pause", label: E().paused ? "Play" : "Pause", run: toggle, only: "big" },
      { k: "next", top: true, icon: "next", label: "Next video", run: () => Player.next(), only: "big" },
      chapters.length > 1 ? { k: "chapters", top: true, icon: "chapters", label: "Chapters", run: chaptersMenu } : null,
      live ? null : { k: "repeat", top: true, icon: loop ? "repeatOne" : "repeat", on: loop, label: loop ? "Repeat: on (turn off)" : "Repeat this video",
        run: () => { vid.loop = !vid.loop; toast(vid.loop ? "Repeating this video" : "Repeat off"); update(); } },
      { k: "shuffle", top: true, icon: "shuffle", on: Player.shuffled, label: Player.shuffled ? "Shuffle Up next: on (turn off)" : "Shuffle Up next", run: () => Player.shuffle(!Player.shuffled) },
      Pop.can() || document.pictureInPictureEnabled ? { k: "pip", top: true, icon: "pip", label: Pop.active ? "Back into the page" : "Pop out the player", run: () => $("#ctl-pip").click() } : null,
      live || !E().hasAudio ? null : { k: "sound", top: true, icon: "headphones", on: E().audioOnly, label: E().audioOnly ? "Sound only: on (picture back)" : "Sound only",
        run: () => { E().setAudioOnly(!E().audioOnly); toast(E().audioOnly ? "Sound only" : "Picture back on"); update(); } },
      { k: "search", top: true, icon: "search", label: "Search", run: async () => { if (document.fullscreenElement) await document.exitFullscreen().catch(() => {}); location.hash = "#/search"; } },
      live ? null : { k: "fx", top: true, icon: "eq", on: Sound.now.mode !== "off", label: `Sound: ${Sound.label(Sound.now)}`, run: () => Sound.menu() },
      { k: "sleep", icon: "clock", on: Sleep.on, label: Sleep.label(), run: () => Sleep.menu() },
      ch.id ? { k: "channel", icon: "user", label: "Go to the channel", run: async () => { if (document.fullscreenElement) await document.exitFullscreen().catch(() => {}); location.hash = `#/channel/${enc(ch.id)}`; } } : null,
      { k: "like", icon: state.likes.has(v.id) ? "heartOn" : "heart", on: state.likes.has(v.id), label: state.likes.has(v.id) ? "Liked (unlike)" : "Like", run: async () => { await setLike(v, !state.likes.has(v.id)); update(); } },
      { k: "later", icon: "clock", on: state.later.has(v.id), label: state.later.has(v.id) ? "In Watch later (remove)" : "Save to Watch later", run: async () => { await setLater(v, !state.later.has(v.id)); update(); } },
      { k: "playlist", icon: "plList", label: "Save to playlist", run: () => pickPlaylist([v]) },
      { k: "queue", icon: "queue", label: "Queue and Up next", run: () => toPart("#w-queue:not(:empty), .w-side") },
      { k: "info", icon: "info", label: "About this video", run: () => toPart(".w-desc", true) },
      kidMode() ? null : { k: "comments", icon: "comments", label: "Comments", run: () => toPart("#w-comments", true) },
      (E().captions?.() || []).length ? { k: "cc", icon: "cc", on: (E().captions?.() || []).some((c) => c.active), label: "Captions", run: () => CC.menu() } : null,
      { k: "stats", icon: "chart", label: "Stats", run: () => PlayStats.show() },
      { k: "settings", icon: "gear", label: "Quality and settings", run: () => Quality.toggle(), only: "big" },
      { k: "full", icon: "unfull", label: "Exit full screen", run: () => fullscreen(), only: "big" },
    ].filter(Boolean);
  }
  function moreMenu() {
    const v = Player.current; if (!v) return;
    Menu.show(`<div class="menu-title">${esc(v.title)}</div>`, options().filter((o) => o.only !== "big").map((o) => ({ label: o.label, icon: o.icon, run: o.run })));
  }
  // Big controls (Account → Player controls, in full screen): the title and channel, a row of
  // buttons, the bar, then a row with the rest, the time on the right and a clock, like SmartTube
  const binfo = $("#ctl-binfo"), btop = $("#ctl-btop"), bbot = $("#ctl-bbot");
  let bigActs = [];
  function drawBig() {
    const big = isBig();
    ctl.classList.toggle("big", big);
    stage.classList.toggle("big-ctl", big && !ctl.hidden);
    if (!big) return;
    const v = Player.current || {};
    binfo.querySelector(".t").textContent = v.title || "";
    binfo.querySelector(".s").textContent = [v.channel?.name, meta(v)].filter(Boolean).join(" • ");
    $("#ctl-clock").textContent = new Date().toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    bigActs = options();
    const btn = (o, i) => `<button class="ctl-btn${o.on ? " on" : ""}" data-big="${i}" aria-label="${esc(o.label)}" title="${esc(o.label)}">${svg(o.icon)}</button>`;
    const focused = document.activeElement?.dataset?.big;
    const corner = (o) => o.k === "settings" || o.k === "full" || o.k === "cc";   // bottom right, like other players
    btop.innerHTML = bigActs.map((o, i) => (o.top ? btn(o, i) : "")).join("");
    bbot.innerHTML = bigActs.map((o, i) => (o.top || corner(o) ? "" : btn(o, i))).join("") +
      `<span class="ctl-gap"></span><span class="ctl-btime">${esc($("#ctl-time").textContent)}</span>` +
      bigActs.map((o, i) => (corner(o) ? btn(o, i) : "")).join("");
    if (focused != null) ctl.querySelector(`[data-big="${focused}"]`)?.focus({ preventScroll: true });
  }
  ctl.addEventListener("click", (e) => {
    const b = e.target.closest("[data-big]"); if (!b) return;
    bigActs[+b.dataset.big]?.run(); setTimeout(drawBig, 300);
  });
  setInterval(() => { if (!ctl.hidden && isBig()) drawBig(); }, 1000);
  function fullscreen() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else stage.requestFullscreen?.().catch(() => {});
  }
  $("#ctl-play").onclick = toggle;
  $("#ctl-time").onclick = () => { if (E().live) { E().time = win().b - 2; E().play(); update(); } };   // "Go live"
  $("#ctl-prevch").onclick = () => chapter(-1);
  $("#ctl-nextch").onclick = () => chapter(1);
  $("#ctl-full").onclick = fullscreen;
  $("#ctl-more").onclick = moreMenu;
  $("#ctl-cc").onclick = () => (Player.current?.type === "addon" ? AddonSubs.menu() : CC.menu());
  $("#ctl-aspect").onclick = () => Picture.menu();   // (each size with what it does)
  $("#ctl-fx").onclick = () => Sound.menu();
  $("#ctl-theater").onclick = () => theater();
  $("#ctl-settings").onclick = () => Quality.toggle();
  // pop out: the whole player (Chrome, Edge), or the browser's own picture-in-picture (just the video)
  $("#ctl-pip").onclick = () => (Pop.can() ? Pop.toggle() : (document.pictureInPictureElement ? document.exitPictureInPicture() : video.requestPictureInPicture?.()))?.catch?.((e) => toast(e.message || "Couldn't pop it out"));
  $("#ctl-pip").hidden = !Pop.can() && !document.pictureInPictureEnabled;
  $("#ctl-mute").onclick = () => { WebSound.toggleMute(); update(); };
  const setVol = (x) => { video.volume = x; vol.value = x; if (WebSound.active) WebSound.el.muted = false; else video.muted = false; store.set("tv.volume", video.volume); update(); };
  vol.oninput = () => setVol(+vol.value);
  // (the last click: on the player, or on the page; a new page starts on the player)
  let onPlayer = true;
  document.addEventListener("pointerdown", (e) => { onPlayer = !!e.target.closest?.("#stage"); }, true);
  addEventListener("hashchange", () => { onPlayer = true; });
  // a moment's word over the picture for a key pressed (the volume, the speed, the subtitles), as YouTube shows it
  const bez = document.createElement("div");
  bez.className = "ctl-bezel"; bez.hidden = true; bez.setAttribute("role", "status");
  stage.append(bez);
  function bezel(text) { bez.textContent = text; bez.hidden = false; clearTimeout(bezel.t); bezel.t = setTimeout(() => { bez.hidden = true; }, 900); }
  function volBy(d) { setVol(Math.max(0, Math.min(1, Math.round((video.volume + d) * 20) / 20))); show(); bezel(`Volume ${Math.round(video.volume * 100)}%`); }
  // C: subtitles (captions) on or off, in the language picked before
  function ccKey() {
    const addon = Player.current?.type === "addon", r = addon ? AddonSubs.toggle() : CC.toggle(), word = addon ? "Subtitles" : "Captions";
    bezel(r == null ? `No ${word.toLowerCase()} for this one` : r ? `${word}: ${r}` : `${word} off`);
    setTimeout(update, 50);
  }
  function speedKey(dir) {
    const r = Quality.speedBy(dir);
    if (r) bezel(r === 1 ? "Speed: normal" : `Speed: ${r}×`);
  }
  // ?: the keys (a computer's, or a phone's keyboard)
  function keysMenu() {
    const addon = Player.current?.type === "addon";
    const rows = [["Space or K", "Play or pause"], ["J / L", "Back or ahead 10 seconds"], ["← / →", "Back or ahead 5 seconds"],
      ["↑ / ↓", "Volume up or down"], ["M", "Sound off or on"], ["C", addon ? "Subtitles on or off" : "Captions on or off"],
      ["F", "Full screen"], innerWidth >= 900 && !document.body.classList.contains("native") ? ["T", "Theater mode"] : null,
      Pop.can() || document.pictureInPictureEnabled ? ["I", "Pop out the player"] : null,
      Quality.speedOk() ? ["< / >", "Slower or faster"] : null, chapters.length > 1 ? ["Shift+P / Shift+N", "The chapter before or the next"] : null,
      E().live ? null : ["0 to 9", "Jump to 0% to 90% of the way"], E().live ? null : ["Home / End", "The start, or the end"], ["?", "These keys"]].filter(Boolean);
    Menu.show(`<div class="menu-head"><div><div class="t-title">Keyboard keys</div><div class="t-sub">While a video or a movie plays</div></div></div>
      <dl class="menu-keys">${rows.map(([k, w]) => `<dt><kbd>${esc(k)}</kbd></dt><dd>${esc(w)}</dd>`).join("")}</dl>`, [{ label: "OK", icon: "check", run: () => {} }]);
  }
  video.addEventListener("click", () => {
    if (!on()) { if (stage.closest("#dock")) $("#dock-open").click(); return; }   // the corner player: back to the video
    if (matchMedia("(pointer: coarse)").matches && ctl.hidden) show(); else toggle();
  });
  video.addEventListener("dblclick", fullscreen);
  stage.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse") show(); });
  stage.addEventListener("touchstart", () => { if (ctl.hidden) show(); }, { passive: true });
  document.addEventListener("fullscreenchange", () => {
    stage.classList.toggle("is-full", document.fullscreenElement === stage); update(); drawBig();
    if (!document.fullscreenElement) for (const id of ["#sheet-backdrop", "#menu", "#toast"]) { const el = $(id); if (el && el.parentNode !== document.body) document.body.append(el); }
  });
  bar.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") { seekBy(e.key === "ArrowLeft" ? -5 : 5); e.preventDefault(); e.stopPropagation(); }
  });
  document.addEventListener("keydown", (e) => {
    if (!on() || e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select, [contenteditable]")) return;
    const k = e.key;
    if (k === " " && e.target.closest?.("button, a, summary")) return;
    const arrows = !tvMode || stage.contains(document.activeElement) || document.fullscreenElement;
    const acts = {
      " ": toggle, k: toggle, j: () => seekBy(-10), l: () => seekBy(10), f: fullscreen, t: () => theater(),
      m: () => { WebSound.toggleMute(); update(); }, N: () => chapter(1), P: () => chapter(-1),
    };
    if (arrows) { acts.ArrowLeft = () => seekBy(-5); acts.ArrowRight = () => seekBy(5); }
    if (!tvMode && !Menu.isOpen()) {   // (a TV's remote: OK, the arrows and Back move about; these are a keyboard's, YouTube's; a menu open: its own)
      Object.assign(acts, { c: ccKey, C: ccKey, "?": keysMenu, "<": () => speedKey(-1), ">": () => speedKey(1), i: () => $("#ctl-pip").hidden || $("#ctl-pip").click() });
      if (dur && !E().live) { acts.Home = () => { E().time = 0; flash(0); }; acts.End = () => { E().time = Math.max(0, dur - 1); flash(E().time); }; }
      // ↑ and ↓: the volume while you're on the player (as on arriving, or after clicking it); after a click on the page
      // below it, or with a list or a button there in hand, they scroll the page as before
      const f = document.activeElement;
      if (document.fullscreenElement || stage.contains(f) || ((!f || f === document.body) && onPlayer)) { acts.ArrowUp = () => volBy(0.05); acts.ArrowDown = () => volBy(-0.05); }
    }
    if (/^[0-9]$/.test(k) && dur && Player.current?.type !== "livetv") acts[k] = () => { E().time = (dur * +k) / 10; flash(E().time); };   // (a channel: its number, Live)
    if (acts[k]) { acts[k](); e.preventDefault(); }
  });
  return {
    tick: update,
    drawBig,
    reset() { drawnFor = null; dur = 0; hide(); },
    placed(onStage) { if (onStage) show(); else hide(); },
    show, marks: $("#ctl-marks"),
  };
})();

// TV and the Android app: a video opened from another video's page takes that page's place in the
// history, so Back goes home (or wherever you came from), not back through every video watched.
// (Browsers on computers and phones keep the usual history: Back, the video before.)
const replaceWatch = () => tvMode || !!window.EncoreTVAndroid;
function toWatch(id) {
  const h = `#/watch/${enc(id)}`;
  if (replaceWatch() && location.hash.startsWith("#/watch/")) location.replace(h); else location.hash = h;
}
document.addEventListener("click", (e) => {
  const a = e.target.closest?.('a[href^="#/watch/"]');
  if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || !replaceWatch() || !location.hash.startsWith("#/watch/")) return;
  e.preventDefault();
  location.replace(a.getAttribute("href"));
});
// a channel picked while one plays (the panel's Channels, More in its group) takes its place, as CH+ and Last channel
// do: Back leaves Live TV, not back through every channel tried (the audit's change 10). Everywhere, browsers too
document.addEventListener("click", (e) => {
  const a = e.target.closest?.('a[href^="#/play/lt"]');
  if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || !location.hash.startsWith("#/play/lt")) return;
  e.preventDefault();
  location.replace(a.getAttribute("href"));
});

// ----------------------------------------------------------------- router
let routeTok = 0;
function route() {
  if (!state.me) return;
  const h = location.hash.replace(/^#/, "") || "/";
  const [path, query] = h.split("?");
  const qs = new URLSearchParams(query || "");
  const tok = ++routeTok;
  TvCards.stop();   // (the settings pages' cards: only while one of them is on screen)
  TvCards.before(path);
  if (path !== "/recap") Recap.leave();
  if (!path.startsWith("/remote/")) leaveRemote();   // the cast bar keeps listening while casting
  if (!path.startsWith("/remote/") && Cast.text) TypeNote.tell();   // (off the remote with a box open on the TV: the app's notification)
  const watching = path.startsWith("/watch/") || path.startsWith("/play/");
  FocusPane.route(path);
  // the app's Back: from a tab, Home; on Home, "Press Back again to leave"; elsewhere back a page (it went through every
  // tab ever opened: the QA report)
  try { window.EncoreTVAndroid?.setBack?.(path === "/" || path === "" ? "home" : TOP_TABS.test(path) ? "tab" : ""); } catch { /* an older app */ }
  Player.park(watching);
  const nav = /^\/(watch|movies|shows|title|play|anime|live)\b/.test(path) ? "watch" : path.startsWith("/search") ? "search" : path === "/" ? "home" : /^\/(foryou|hidden)/.test(path) ? "foryou" : /^\/(library|liked|history|subscriptions|mine|downloads|later|stats|twitch)/.test(path) ? "library" : "";
  $$("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === nav));
  document.body.classList.toggle("watching", watching);
  let r;
  view.classList.remove("busy");
  const done = (p) => Promise.resolve(p).finally(() => { if (!stale(tok)) { view.classList.remove("busy"); Player.place(); if (SpatialNav.on) SpatialNav.settle(); } });
  if (path === "/") return done(renderHome(tok));
  if (path === "/who") { Who.open(); return done(renderHome(tok)); }
  if (path === "/from-phone") { view.innerHTML = loading(); return done(fromPhone()); }   // (0.2.347: a phone's Play the new look handed over)   // (the new look's Switch profile, 0.2.278)
  if (path === "/watch") return openWatch();
  if (path === "/movies") return done(renderMovies(tok, "movie"));
  if (path === "/shows") return done(renderMovies(tok, "series"));
  if (path === "/anime") return done(renderAnime(tok));
  if (path === "/live") return done(Live.render(tok));
  if (path === "/live/guide") return done(Live.guide(tok, qs));
  if (path === "/live/discover") return done(Live.discover(tok, qs));
  if (path === "/live/recordings") return done(Live.renderRecordings(tok));
  if (path === "/anime/search") return done(renderAnimeSearch(tok, qs.get("q") || ""));
  if (path === "/anime/list") return done(renderAnimeList(tok, qs.get("status") || "", qs.get("sort") || "updated"));
  if (path === "/anime/season") return done(renderAnimeSeason(tok, qs));
  if ((r = path.match(/^\/anime\/(\d{1,8})$/))) return done(renderAnimeShow(tok, r[1]));
  if (path === "/movies/search") return done(renderMoviesSearch(tok, qs.get("q") || "", qs.get("cast") === "1"));
  if (path === "/person") return done(renderPerson(tok, null, qs.get("name") || ""));
  if ((r = path.match(/^\/person\/(\d{1,9})$/))) return done(renderPerson(tok, r[1], ""));
  if (path === "/movies/discover") return done(renderDiscover(tok, qs));
  if (path === "/movies/foryou") return done(renderTitlesForYou(tok, qs.get("fresh") === "1"));
  if (path === "/movies/follows") return done(renderFollows(tok));
  if (path === "/movies/library") return done(renderTitleLibrary(tok, qs));
  if ((r = path.match(/^\/movies\/catalog\/([^/]+)\/([^/]+)$/))) return done(renderAddonCatalog(tok, decodeURIComponent(r[1]), decodeURIComponent(r[2]), qs.get("genre") || ""));
  if ((r = path.match(/^\/movies\/like\/(movie|series)\/([^/]+)$/))) return done(renderLike(tok, r[1], decodeURIComponent(r[2]), qs.get("name") || "", qs.get("year") || ""));
  if ((r = path.match(/^\/title\/([^/]+)\/([^/]+)$/))) return done(renderTitle(tok, decodeURIComponent(r[1]), decodeURIComponent(r[2]), qs.has("s") ? +qs.get("s") : null));
  if ((r = path.match(/^\/play\/([^/]+)$/))) return done(renderPlay(tok, decodeURIComponent(r[1]), qs));
  if (path === "/search") return done(renderSearch(tok, qs.get("q") || "", qs.get("f") || "", qs.get("s") || ""));
  if (path === "/open") return done(openLink(qs.get("u") || ""));
  if ((r = path.match(/^\/watch\/([^/]+)$/))) return renderWatch(tok, decodeURIComponent(r[1]), qs);
  if ((r = path.match(/^\/channel\/([^/]+)$/))) return done(renderChannel(tok, decodeURIComponent(r[1]), qs.get("tab") || "videos", qs.get("sort") || "newest", qs.get("q") || ""));
  if ((r = path.match(/^\/playlist\/([^/]+)$/))) return done(renderPlaylist(tok, decodeURIComponent(r[1])));
  if (path === "/library") return done(renderLibrary(tok));
  if (path === "/twitch" && Features.has("twitch")) return done(renderTwitch(tok, qs.get("c") || ""));
  if (path === "/stats") return done(renderStats(tok, qs.get("range") || "year"));
  if (path === "/recap") return done(Recap.show(tok));
  if (path === "/stats/household") return done(renderHousehold(tok));
  if (path === "/later") return done(renderLater(tok));
  if (path === "/debrid") return done(renderDebrid(tok));
  if (path === "/alerts") return done(renderAlerts(tok));
  if (path === "/admin") return done(Admin.renderAdmin(tok)).then(() => TvCards.start(tok));   // Profiles & server: the same page as Encore's (web-shared/admin.js)
  if (path === "/admin/live") return done(renderAdminLive(tok));
  if (path === "/admin/stats") return done(renderAdminStats(tok)).then(() => TvCards.start(tok));
  if ((r = path.match(/^\/remote\/([^/]+)$/))) return done(renderRemote(tok, decodeURIComponent(r[1])));
  if ((r = path.match(/^\/pair(?:\/(\d{0,9}))?$/))) return done(renderPair(tok, r[1] || ""));
  if (path === "/foryou") return done(renderForYou(tok, qs.get("fresh") === "1"));
  if (path === "/hidden") return done(renderHidden(tok));
  if (path === "/liked") return done(renderSimple(tok, "Liked videos", "/api/tv/likes", "Videos you like show here."));
  if (path === "/history") return done(renderSimple(tok, "History", "/api/tv/history", "Videos you watch show here.", true));
  if (path === "/subscriptions") return done(renderSubscriptions(tok));
  if (path === "/downloads") {   // (what's on the server, and its download queue: admins only)
    if (!state.me?.is_admin) { view.innerHTML = '<div class="empty">Downloads are for admins.</div>'; return; }
    return done(renderDownloads(tok));
  }
  if ((r = path.match(/^\/mine\/(\d+)$/))) return done(renderMine(tok, +r[1]));
  if (path === "/account") return done(renderAccount(tok)).then(() => TvCards.start(tok));
  view.innerHTML = `<div class="empty">Page not found. <a href="#/">Go home</a></div>`;
  Player.place();
}
let keepScroll = false;   // a tab within a page (an anime's seasons): stay where you are
document.addEventListener("click", (e) => { if (e.target.closest?.("[data-keep-scroll]")) keepScroll = true; }, true);
window.addEventListener("hashchange", () => { route(); if (!keepScroll) { window.scrollTo(0, 0); view.scrollTop = 0; } keepScroll = false; });   // (10-foot: the content scrolls, not the page)
// a page that's only drawn once its data is here: the one before stays (dimmed, a bar running along the top) instead of a blank spinner
function holdView() {
  // (never a page holding the player's slot: the video would be put back in it, then thrown out with the page)
  if (!view.children.length || view.querySelector(":scope > .empty, #stage-slot")) { view.innerHTML = loading(); return; }
  view.classList.add("busy");
}
// A YouTube link handed over by another app (the Android app: a link opened from a browser or Discord, or Share): where it goes
function openLink(u) {
  const l = window.YtLink?.parse(u);
  const to = !l ? null : l.kind === "video" ? `#/watch/${enc(l.id)}${l.t ? `?t=${l.t}` : ""}` : l.kind === "playlist" ? `#/playlist/${enc(l.id)}`
    : l.kind === "channel" ? `#/channel/${enc(l.id)}` : l.kind === "search" ? `#/search?s=yt&q=${enc(l.q)}` : null;
  if (!to) toast("That isn't a link Encore TV can open");
  location.replace(to || "#/");
}
const stale = (tok) => tok !== routeTok;
// Profiles & server (#/admin): shared with Encore, the music site (web-shared/admin.js)
const Admin = AdminKit({ $, $$, esc, api, toast, state, Features, fmtBytes, view, route: () => route(), stale, loading, failed, statsUrl: () => "#/admin/stats",
  version: APP_VERSION, newVersion: () => navigator.serviceWorker?.getRegistration("/").then((r) => r?.update()).catch(() => {}) });

// ------------------------------------------------------------ movies and shows (flag tv_addons)
// what a version is, for the versions list's chips (from what the server read of it, and the addon's words for it)
const VF = (() => {
  const GB = 1e9;
  const groups = [
    { k: "res", name: "Resolution", chips: [{ v: "4k", name: "4K" }, { v: "1080", name: "1080p" }, { v: "720", name: "720p" }, { v: "sd", name: "SD" }] },
    { k: "hdr", name: "HDR", chips: [{ v: "dv", name: "Dolby Vision" }, { v: "hdr", name: "HDR10" }, { v: "sdr", name: "SDR" }] },
    { k: "src", name: "Source", chips: [{ v: "remux", name: "Remux" }, { v: "bluray", name: "BluRay" }, { v: "web", name: "WEB" }] },
    { k: "size", name: "Size", chips: [{ v: "s", name: "Under 10 GB" }, { v: "m", name: "10–30 GB" }, { v: "l", name: "Over 30 GB" }] }];
  function of(v) {
    const h = v.height || 0, text = [v.name, ...(v.lines || []), v.filename].join(" ").toLowerCase();
    return {
      res: !h ? [] : [h >= 2000 ? "4k" : h >= 1000 ? "1080" : h >= 700 ? "720" : "sd"],
      hdr: v.dv || v.hdr ? [v.dv ? "dv" : "", v.hdr ? "hdr" : ""].filter(Boolean) : ["sdr"],
      src: /remux/.test(text) ? ["remux"] : /blu-?ray|bdrip|brrip|bd-?rip/.test(text) ? ["bluray"] : /web-?dl|webrip|web-?rip|\bweb\b/.test(text) ? ["web"] : [],
      size: !v.size ? [] : [v.size < 10 * GB ? "s" : v.size <= 30 * GB ? "m" : "l"] };
  }
  return { groups, of };
})();

// From each profile's own Stremio addon (its AIOStreams): rows, title pages, versions (server/addons.py). An item
// plays under the id "a:<type>:<addon id>" (an episode: "a:series:tt…:1:2"), kept like a video's for Continue watching.
const Titles = (() => {
  const key = (kind, item) => `a:${kind}:${item}`;
  const parse = (k) => { const m = /^a:([a-z]{1,12}):(.+)$/.exec(k || ""); return m ? { kind: m[1], item: m[2] } : null; };
  const pending = new Map();   // key -> what the player shows for it (from the title page)
  const known = new Map();     // key -> a Continue watching / New episodes item shown (it says which show it's of)
  // a show's id from one of its episodes' ids (as the server's tv.show_of): tt…:1:2 -> tt…, tmdb:1:1:2 -> tmdb:1, kitsu:1:5 -> kitsu:1
  function showOf(item) {
    const p = item.split(":");
    if (p[0].startsWith("tt")) return p[0];
    return (p.length >= 4 ? p.slice(0, -2) : p.length === 3 ? p.slice(0, -1) : p).join(":");
  }
  // the version picked last for a movie or an episode, on this device (another episode of the show: the version most like
  // it, below; a version's id is its file's, so it's only ever the same episode's)
  const verKey = (kind, item) => ukey(`ver:${kind}:${kind === "series" ? showOf(item) : item}`);
  function lastVersion(kind, item) {
    const x = store.get(verKey(kind, item), null);
    if (x && typeof x === "object") return x.item === item ? x.v : null;
    return kind === "series" ? null : x;   // (one kept before: a show's could be another episode's)
  }
  // the version an episode played in, for the next ones (the same quality, HDR, sound, release, dub or sub)
  const likeKey = (item) => ukey(`like:${showOf(item)}`);
  const LIKE = ["v", "binge", "height", "dv", "hdr", "codec", "audio", "lang", "container", "size", "name", "filename", "lines"];
  function noteVersion(kind, item, ver) {
    if (kind !== "series" || !ver?.v) return;
    store.set(verKey(kind, item), { item, v: ver.v });
    store.set(likeKey(item), { item, ...Object.fromEntries(LIKE.map((k) => [k, k === "lines" ? (ver.lines || []).slice(0, 4) : ver[k] ?? null])) });
  }
  // a release's group: "...-NTb.mkv", "[SubsPlease] ..."
  function group(v) {
    const f = String(v.filename || "");
    const m = /^\[([^\]]{2,30})\]/.exec(f) || /-([A-Za-z0-9]{2,20})(?:\[[^\]]*\])?(?:\.[A-Za-z0-9]{2,4})?$/.exec(f);
    return m ? m[1].toLowerCase() : "";
  }
  // how alike two versions are: the addon's "binge group" (the same release across a show's episodes) first, then the same
  // release group, picture (resolution, Dolby Vision / HDR), sound, dub or sub, source, codec and size
  function alike(v, like) {
    let n = 0;
    if (like.binge && v.binge === like.binge) n += 100;
    const g = group(like);
    if (g && group(v) === g) n += 40;
    if (like.height && v.height) n += v.height === like.height ? 40 : -18 * Math.abs(Math.log2(v.height / like.height));
    else if (!like.height !== !v.height) n -= 6;
    n += (!!v.dv === !!like.dv ? 14 : -14) + (!!v.hdr === !!like.hdr ? 10 : -10);
    if (like.lang && v.lang) n += v.lang === like.lang || v.lang === "dual" ? 30 : -30;
    if (like.audio && v.audio) n += v.audio === like.audio ? 10 : -3;
    if (like.codec && v.codec) n += v.codec === like.codec ? 8 : -3;
    const a = VF.of(v).src[0], b = VF.of(like).src[0];
    if (a && b) n += a === b ? 12 : -6;
    if (like.size && v.size) { const r = Math.abs(Math.log2(v.size / like.size)); n += r < 0.4 ? 6 : -4 * r; }
    if (like.container && v.container) n += v.container === like.container ? 2 : 0;
    return n;
  }
  // the best match among an episode's versions: ones that play here before ones that may not, then the most alike, then
  // the addon's own order
  function best(vs, like) {
    if (!vs?.length) return null;
    // (the addon's first, a Ready one before one that isn't, one this device keeps up with before one it doesn't: v.fits, the
    // server's measure of how fast video reaches it; the owner's pick, 2026-11-06)
    const ready = (v) => !v.other && !v.cut_short && !v.removed && (v.cached !== false || v.rd?.ready);   // (short: clearly shorter than its episode, probe.short_marks)
    // (and in the app, one with colours this device shows right before Dolby Vision only, without a Dolby Vision decoder
    // here: the owner's Pixel, 2026-12-13; the app plays its picture, DvFallback.kt, but its colours are wrong)
    const right = (v) => ready(v) && !dvOnlyHere(v) && webOk(v);   // (and one this device decodes: not VC-1 on a phone, 0.2.332)
    if (!like) return vs.find((v) => v.pinned && ready(v)) || vs.find((v) => right(v) && v.fits !== false) || vs.find(right)
      || vs.find((v) => ready(v) && webOk(v)) || vs.find(ready) || vs[0];
    const exact = vs.find((v) => v.v === like.v && !v.other);   // (not one marked since: another episode's, Wrong episode?)
    if (exact) return exact;
    let top = null, score = -Infinity;
    vs.forEach((v, i) => {   // (one the debrid service doesn't have yet plays its "not cached" clip: a Ready one first)
      const n = (webOk(v) ? 1000 : 0) - (dvOnlyHere(v) ? 500 : 0) - (v.cached === false && !v.rd?.ready ? 300 : 0) - (v.other ? 2000 : 0) - (v.cut_short ? 1500 : 0) - (v.removed ? 1500 : 0) - (v.remembered && v.cached === false && !v.rd?.ready ? 1500 : 0) - (v.unsure_season ? 300 : 0)
        - (v.fits === false ? 400 : 0) + alike(v, like) - i * 0.5;   // (too big for this connection: one that fits first)
      if (n > score) { score = n; top = v; }
    });
    return top;
  }
  // which version an episode opens in when you didn't pick one: the one you picked for it, else the one most like the last
  // episode's (null: your addon's first)
  async function similar(kind, item) {
    const mine = lastVersion(kind, item);
    if (mine) return mine;
    if (kind !== "series") return firstHere(kind, item);
    const like = store.get(likeKey(item), null);
    if (!like) return firstHere(kind, item);
    if (like.item === item) return like.v;
    const vs = (await api(`/api/tv/addon/streams/${kind}/${enc(item)}`, { timeout: 90000 })).versions;
    return best(vs, like)?.v || null;
  }
  // with nothing picked the server plays the addon's first Ready version, knowing nothing of this device: when that one
  // wouldn't play right here (a VC-1 picture on a phone or in a browser, Dolby Vision only without a decoder for it; the
  // owner's Pixel and ThinkPad, 13 Dec), this device's best instead; else null, the server's pick as before (0.2.332)
  async function firstHere(kind, item) {
    let vs = [];
    try { vs = (await api(`/api/tv/addon/streams/${kind}/${enc(item)}`, { timeout: 90000 })).versions || []; } catch { return null; }
    const ready = (v) => !v.other && !v.cut_short && !v.removed && (v.cached !== false || v.rd?.ready);
    const first = vs.find(ready);
    if (!first || vs.some((v) => v.pinned && ready(v)) || (webOk(first) && !dvOnlyHere(first))) return null;
    return best(vs, null)?.v || null;
  }
  // the episode after this one (Next, and the end of one), with what the player shows for it; null after the last one out
  async function after(it, before = false) {   // (before: the episode before it, for the remote's Previous)
    const p = parse(it?.id);
    if (p?.kind !== "series") return null;
    const showId = it.show || known.get(it.id)?.show || showOf(p.item);
    const t = await api(`/api/tv/addon/meta/series/${enc(showId)}`, { timeout: 60000 });
    const eps = t.episodes || [], i = eps.findIndex((x) => x.id === p.item);
    if (i < 0) return null;
    const e = (before ? eps.slice(0, i).reverse() : eps.slice(i + 1)).find((x) => eps[i].season === 0 || x.season !== 0);   // (specials come last: not after the last episode)
    if (!e || (!before && e.released && Date.parse(e.released) > Date.now())) return null;
    const back = pending.get(it.id)?.back || `#/title/series/${enc(t.id)}`;
    return { item: e.id, show: { title: `${t.name} · S${e.season} E${e.episode}${e.name ? ` · ${e.name}` : ""}`, name: t.name, show: t.id, season: e.season,
      episode: e.episode, episode_name: e.name, poster: t.poster, thumb: e.thumb || t.background || t.poster, back } };
  }
  // VC-1 and MPEG-2, old Blu-rays' pictures (their REMUXes): phones and browsers have no decoder for them, some TV boxes
  // do (the owner's Pixel, 2026-12-13: a Fringe REMUX played with no picture). The app's list says them since 1.0.198.
  const OLD_PICTURE = { vc1: "VC-1", mpeg2: "MPEG-2" };
  const appSaysOld = () => { try { return +(String(window.EncoreTVAndroid.appVersion?.() || "").split(".")[2] || 0) >= 198; } catch { return false; } };
  // can this browser play it? (the Android app plays MKV, HEVC, HDR and surround sound itself)
  function webOk(v) {
    if (window.EncoreTVAndroid) {   // the app: what this device's decoders take (Decoders.kt); older apps don't say
      let caps = ""; try { caps = window.EncoreTVAndroid.decoders?.() || ""; } catch { /* older app */ }
      if (!/\b(hevc|ac3)\b/.test(caps)) return true;
      const has = (x) => new RegExp(`(^|,)${x}(hdr)?(:|,|$)`).test(caps);
      if (OLD_PICTURE[v.codec] && appSaysOld() && !has(v.codec)) return false;
      return !(v.codec === "hevc" && !has("hevc")) && !((v.audio === "dts" || v.audio === "dts-hd") && !has("dts")) && !(v.audio === "truehd" && !has("truehd"));
    }
    const t = (type) => { try { return !!document.createElement("video").canPlayType(type); } catch { return false; } };
    if (OLD_PICTURE[v.codec]) return false;   // (no browser decodes them)
    if (["mkv", "avi", "ts", "m2ts"].includes(v.container) && !t("video/x-matroska")) return false;
    if (v.codec === "hevc" && !t('video/mp4; codecs="hvc1.1.6.L120.90"')) return false;
    return true;   // (its sound a browser can't decode, DTS, TrueHD or Dolby Digital: the server sends it as AAC: WebSound)
  }
  // why a version may not play right here, in words (null: it should)
  function whyNot(v) {
    if (webOk(v)) return dvOnlyHere(v) ? "This version is Dolby Vision only and this device has no Dolby Vision decoder: its colours will be wrong (pick another version)." : null;
    if (!window.EncoreTVAndroid && OLD_PICTURE[v.codec]) return `This version's picture is ${OLD_PICTURE[v.codec]} (an old Blu-ray's): browsers and phones can't decode it, some TV boxes can. Pick another version.`;
    if (!window.EncoreTVAndroid) return "This version may not play in a browser: the Encore TV app plays it (or pick another version).";
    let caps = ""; try { caps = window.EncoreTVAndroid.decoders?.() || ""; } catch { /* older app */ }
    const has = (x) => new RegExp(`(^|,)${x}(hdr)?(:|,|$)`).test(caps);
    const sound = v.audio === "truehd" && !has("truehd") ? "TrueHD" : (v.audio === "dts" || v.audio === "dts-hd") && !has("dts") ? "DTS" : "";
    const picture = v.codec === "hevc" && !has("hevc") ? "HEVC" : OLD_PICTURE[v.codec] && !has(v.codec) ? OLD_PICTURE[v.codec] : "";
    return [picture ? `This device may not decode this version's ${picture} picture (pick another version).` : "",
      sound ? `This device doesn't decode ${sound} sound: if there's none, pick another audio track (the gear → Audio & subtitles) or another version.` : ""]
      .filter(Boolean).join(" ") || null;
  }
  const size = (n) => (n ? fmtBytes(n) : "");
  // a version as the addon formats it (AIOStreams: its name, "🔥4K UHD", and its description's lines); what Encore
  // reads from it only when the addon says nothing
  function tags(v) {
    return [v.height ? (v.height >= 2160 ? "4K" : `${v.height}p`) : "", v.dv ? "Dolby Vision" : v.hdr ? "HDR" : "",
      v.codec ? OLD_PICTURE[v.codec] || v.codec.toUpperCase() : "", v.audio ? v.audio.toUpperCase() : "", size(v.size)].filter(Boolean).join(" · ");
  }
  function label(v) {
    return v.name.split("\n").map((x) => x.trim()).filter(Boolean).join(" ") || tags(v) || "Version";
  }
  function sub(v) {
    let lines = v.lines.length ? v.lines : [v.name.trim() ? tags(v) : "", v.filename].filter(Boolean);
    if (v.rd?.ready) lines = lines.filter((x) => !/\bnot ready\b/i.test(x));   // (on Real-Debrid now: the addon's "Not Ready" is old news)
    const rd = [v.pinned ? "📌 Pinned" : "", v.rd?.ready ? "⚡ On RD" : v.rd && !v.rd.failed && !v.rd.dead ? `⏳ RD ${v.rd.progress}%` : "",
      v.borrow?.state === "ready" ? "＋ English audio" : /^(queued|waiting|reading|aligning)$/.test(v.borrow?.state || "") ? `⏳ English audio ${v.borrow.progress}%`
        : v.borrow?.state === "can" ? (tvMode ? "English audio: hold OK" : "English audio: ⋮") : ""]
      .filter(Boolean).join(" · ");
    // (a release that numbers the season another way, epshift.py: its right file for this episode, and its file of this number)
    const lower = (n) => (n < 0 ? `${-n === 1 ? "one" : -n} lower` : `${n === 1 ? "one" : n} higher`);
    const shiftNote = v.remapped ? `✓ its file says E${v.remapped}: this release numbers the season ${lower(v.shift)}, so it's this episode` : "";
    const warn = v.shifted ? `⚠ this release numbers the season ${lower(v.shifted)}: this file is episode ${v.episode_said}`
      : v.other ? (v.episode_said ? `⚠ its file says ${v.title_said ? `"${v.title_said}"` : "another title"}: episode ${v.episode_said}, not this one`   // (addons.other_episodes)
      : v.wrong_release ? "⚠ plays another episode: its release numbers this season another way (Wrong episode?)"
      : v.season_said ? `⚠ says season ${v.season_said}: maybe another season` : "⚠ maybe another title")   // (addons.other_titles: another year, or a show's episodes; other_seasons: another season)
      : v.removed ? "⚠ Real-Debrid removed this one (a copyright claim): it plays a short notice instead"   // (tv.removed_marks: never picked by itself)
      : v.cut_short ? `⚠ ${v.cut_short.min} min, the episode is ${v.cut_short.of} min: maybe cut short`   // (probe.short_marks: never picked by itself)
      : webOk(v) ? (dvOnlyHere(v) ? "⚠ Dolby Vision only: wrong colours here" : v.fits === false ? `⚠ may stall on this connection (${Math.round(v.kbps / 1000)} Mbps)` : "")
      : window.EncoreTVAndroid ? "⚠ may not play on this device" : OLD_PICTURE[v.codec] ? `⚠ ${OLD_PICTURE[v.codec]} picture: not in a browser` : "⚠ plays in the Encore TV app";
    return [...lines.map((x) => x.trim()), inside(v.probe), v.from ? `From ${v.from}` : "", rd, shiftNote, warn].filter(Boolean).join("\n");   // (from: an added addon's)   // (the RD mark next to a warning, not instead of it)
  }
  // what's really in it, once read (probe.py): "✓ Japanese 2.0, English 5.1 · Subtitles: English"
  function inside(p) {
    if (!p) return "";
    const ch = (n) => ({ 1: " mono", 2: " 2.0", 6: " 5.1", 8: " 7.1" })[n] || "";
    const sound = p.audio.map((a) => `${(a.lang && langName(a.lang)) || "Unknown"}${ch(a.channels)}`).join(", ");
    const subs = [...new Set(p.subs.map((x) => x.lang && langName(x.lang)).filter(Boolean))].join(", ");
    return [sound ? `✓ ${sound}` : "", subs ? `Subtitles: ${subs}` : ""].filter(Boolean).join(" · ");
  }
  // Dolby Vision without an HDR10 layer (most WEB-DL "DV" files): only boxes with a Dolby Vision decoder show its colours right;
  // and only browsers that say they decode it (Safari on Apple devices; not Chrome on the owner's ThinkPad: their d3, 13 Dec)
  function dvOnlyHere(v) {
    if (!v.dv || v.hdr) return false;
    if (!window.EncoreTVAndroid) {
      try { return !document.createElement("video").canPlayType('video/mp4; codecs="dvh1.05.06"'); } catch { return true; }
    }
    let caps = ""; try { caps = window.EncoreTVAndroid.decoders?.() || ""; } catch { /* older app */ }
    return !!caps && !/(^|,)dv(:|,|$)/.test(caps);
  }
  // the audio and subtitles picked for a show (or a movie): they start that way next time, on every device of the profile
  // (kept on the server: /api/tv/tracks; the UI audit's Q14, the owner's pick 2026-11-06), and on this one for at once
  const pickId = (it) => { const p = parse(it?.id); return p?.kind === "series" ? it.show || showOf(p.item) : p?.item; };   // (a show's episodes share one)
  const pickKey = (it) => ukey(`tracks:${pickId(it)}`);
  const PICK = ["audio", "text", "picture", "sound"];
  const pickOnly = (v) => Object.fromEntries(PICK.filter((f) => v?.[f] != null).map((f) => [f, v[f]]));
  const picks = (it) => (it ? pickOnly(store.get(pickKey(it), {})) : {});
  function remember(it, m) {
    if (!it || it.type !== "addon") return;
    const was = picks(it), now = pickOnly(m);
    if (!Object.keys(now).length) return;
    store.set(pickKey(it), { ...was, ...now, dirty: true });   // (dirty: not on the server yet; a failed send goes at the next look)
    const id = pickId(it), k = pickKey(it);
    api("/api/tv/tracks", { method: "POST", body: { items: { [id]: now } } })
      .then(() => { const v = store.get(k, null); if (v) { delete v.dirty; store.set(k, v); } }).catch(() => {});
  }
  // the profile's picks from the server (at start, back on the page, before a title plays; at most once a minute): the
  // server's win, but not over one picked here that hasn't reached it; ones only here (picked before 0.2.171) go up
  let pickSynced = 0, pickSync = null;
  function syncPicks(wait = 0) {
    if (!state.me || !Features.has("tv_addons")) return Promise.resolve();
    if (!pickSync && Date.now() - pickSynced > 60000) pickSync = (async () => {
      try {
        const d = await api("/api/tv/tracks"), pre = ukey("tracks:"), up = {};
        let keys = [];
        try { keys = Object.keys(localStorage).filter((k) => k.startsWith(pre)); } catch { /* nothing kept here */ }
        for (const k of keys) {
          const v = store.get(k, null), id = k.slice(pre.length);
          if (v && (v.dirty || !d.items[id]) && /^[A-Za-z0-9_.:@-]{1,160}$/.test(id) && Object.keys(pickOnly(v)).length) up[id] = pickOnly(v);
        }
        for (const [id, v] of Object.entries(d.items || {})) if (!up[id]) store.set(pre + id, v);
        const ids = Object.keys(up).slice(0, 200);
        if (ids.length) {
          await api("/api/tv/tracks", { method: "POST", body: { items: Object.fromEntries(ids.map((id) => [id, up[id]])) } });
          for (const id of ids) store.set(pre + id, up[id]);
        }
        pickSynced = Date.now();
      } catch { /* the next look */ } finally { pickSync = null; }
    })();
    const p = pickSync || Promise.resolve();
    return wait ? Promise.race([p, new Promise((ok) => setTimeout(ok, wait))]) : p;
  }
  const LANG3 = { eng: "en", spa: "es", fre: "fr", fra: "fr", ger: "de", deu: "de", ita: "it", por: "pt", jpn: "ja", rus: "ru", chi: "zh", zho: "zh",
    kor: "ko", dut: "nl", nld: "nl", swe: "sv", nor: "no", dan: "da", fin: "fi", pol: "pl", tur: "tr", ara: "ar", hin: "hi", gre: "el", ell: "el", heb: "he" };
  const lang2 = (c) => { const x = String(c || "").toLowerCase().split(/[-_]/)[0]; return LANG3[x] || x; };
  // a subtitle's name in a menu: its language, but the server's own words when they say where it's from (English from
  // another version, OpenSubtitles' checked against this one: "English (OpenSubtitles, fits)", subsync.py)
  const subLabel = (x) => (/\((from |OpenSubtitles)/.test(x.label || "") ? x.label : langName(x.lang) || x.label);
  function langName(c) {
    if (!c) return "";
    try { return new Intl.DisplayNames(["en"], { type: "language" }).of(lang2(c)) || c; } catch { return c; }
  }
  // the versions of a movie or an episode: pick one (the first is your addon's best)
  // (the menu opens at once, saying it's looking: addons ask all their sources, which can take a while)
  let pickSeq = 0;
  async function pick(kind, item, show) {
    const my = ++pickSeq;
    const head = (sub, busy) => `<div class="menu-head${busy ? " busy" : ""}">${busy ? '<span class="spinner"></span>' : ""}<div><div class="t-title">${esc(show.title)}</div>
      <div class="t-sub">${esc(sub)}</div></div></div>`;
    const menu = Menu.show(head("Finding versions… your addon is asking its sources", true), [{ label: "Cancel", icon: "close", run: () => { pickSeq++; } }], { wide: true });
    const mine = () => my === pickSeq && Menu.isOpen(menu);
    let vs, debrid = false, lastV = null;
    try { const r = await api(`/api/tv/addon/streams/${kind}/${enc(item)}`, { timeout: 90000 }); vs = r.versions; debrid = !!r.debrid; lastV = r.last_v || null; }
    catch (e) { if (mine()) { Menu.close(); toast(e.message); } return; }
    if (!mine()) return;   // closed meanwhile (Back, Cancel), or another menu is open now
    if (!vs.length) {   // nothing from your addon: where else it streams
      Menu.update(menu, head("Your addon found nothing to play. Looking where else it streams…", true), []);
      const anime = (show.back || "").match(/^#\/anime\/(\d+)/)?.[1];
      let w = null;
      try { w = await Where.sites({ kind, id: kind === "series" ? show.show || showOf(item) : item, name: show.name || show.title, anime }); } catch { /* none */ }
      if (!mine()) return;
      const items = Where.menuItems(w);
      if (!items.filter(Boolean).length) { Menu.close(); return toast("Your addon found nothing to play for this"); }
      return Menu.update(menu, head("Your addon found nothing to play. Watch it on:"), items);
    }
    // chips at the top: resolution, HDR, source, size (several in a row: any of them; rows together: all), remembered on this device
    const groups = VF.groups.map((g) => ({ ...g, chips: g.chips.map((c) => ({ ...c, n: vs.filter((v) => VF.of(v)[g.k].includes(c.v)).length })).filter((c) => c.n) }))
      .filter((g) => g.chips.length > 1 || (g.chips.length === 1 && g.chips[0].n < vs.length));
    let on = store.get(ukey("verFilter"), {});
    const draw = (focus) => {
      const want = Object.fromEntries(groups.map((g) => [g.k, (on[g.k] || []).filter((v) => g.chips.some((c) => c.v === v))]));
      const any = Object.values(want).some((x) => x.length);
      // (a chip's number: those it adds to what the other rows' chips leave, not all of them: the box test, 2026-11-05)
      const tagged = vs.map((v) => VF.of(v));
      const count = (g, c) => tagged.filter((t) => t[g.k].includes(c.v) && groups.every((o) => o.k === g.k || !want[o.k].length || want[o.k].some((x) => t[o.k].includes(x)))).length;
      const hit = vs.filter((v) => { const t = VF.of(v); return groups.every((g) => !want[g.k].length || want[g.k].some((x) => t[g.k].includes(x))); });
      // (one with English audio got for it: pinned at the top, whatever the chips say; the owner, 2026-11-07)
      const list = [...vs.filter((v) => v.pinned), ...(hit.length ? hit : vs).filter((v) => !v.pinned)];
      const n = `${vs.length} version${vs.length === 1 ? "" : "s"}`;
      const line = !any ? n : hit.length ? `${hit.length} of ${n}` : `${n} · none match your chips, so here are all of them`;
      const chips = groups.length ? `<div class="vf" id="vf">${groups.map((g) => `<div class="chips wrap vf-row"><span class="muted small vf-lab">${g.name}</span>${g.chips.map((c) =>
        `<button class="chip small ${want[g.k].includes(c.v) ? "active" : ""}" data-vf="${g.k}" data-vv="${c.v}" aria-pressed="${want[g.k].includes(c.v)}">${esc(c.name)} <span class="vf-n">${count(g, c)}</span></button>`).join("")}</div>`).join("")}
        ${any ? '<div class="chips vf-row"><button class="chip small" data-vf="clear">Clear</button></div>' : ""}</div>` : "";
      // (Real-Debrid: a short mark on the version, the rest behind holding it: the owner, "too much explanation for people
      // just wanting to watch tv")
      // (an episode: Wrong episode? first, and in each version's own menu: on the TV, hold OK on an episode opens this list,
      // so it's where the owner looks: 2026-12-10, "When I hold for the menu on an episode it takes me to pick its version";
      // 2026-12-11: "move the wrong episode button to the top of that menu")
      const wrong = canWrong(kind, show);
      Menu.update(menu, head(line).replace(/<\/div><\/div>$/, `${chips}</div></div>`),
        [wrong ? { label: "Wrong episode?", icon: "refresh", sub: "A version played another episode: say which episode it was, and Encore plays the right one",
           run: () => wrongWhich(kind, item, show, vs, lastV) } : null,
         ...list.map((v) => ({ label: label(v), sub: verSub(v), icon: webOk(v) ? "play" : "phone", run: () => play(kind, item, show, v.v),
          hold: debrid || v.borrow || wrong ? () => rdMenu(kind, item, show, v, list, debrid) : null }))].filter(Boolean));
      const vf = $("#vf");
      if (vf) vf.onclick = (e) => {
        const b = e.target.closest("[data-vf]"); if (!b) return;
        if (b.dataset.vf === "clear") on = {};
        else { const k = b.dataset.vf, v = b.dataset.vv, cur = on[k] || []; on = { ...on, [k]: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v] }; }
        store.set(ukey("verFilter"), on);
        draw(b.dataset.vf === "clear" ? '[data-vf]' : `[data-vf="${b.dataset.vf}"][data-vv="${b.dataset.vv}"]`);
      };
      if (focus) $(`#vf ${focus}`)?.focus({ preventScroll: true });
    };
    draw();
  }
  const canWrong = (kind, show) => kind === "series" && show?.season != null && !kidMode();
  // a version's lines as Versions… shows them (the addon's description, its file's name, size…): on one line in a wide menu
  const verSub = (v) => (Menu.mode === "wide" ? sub(v).split("\n").join("  ·  ") : sub(v));
  // Versions… → Wrong episode?: which version played another episode (the one played last first: this device's, else
  // the server's, played on any device). Each with its lines, so they can be told apart (the owner, 2026-12-11: a list
  // of "FHD", "FHD", "HD"… on the phone)
  function wrongWhich(kind, item, show, vs, lastV = null) {
    const last = lastVersion(kind, item) || lastV, back = () => pick(kind, item, show);
    const mine = vs.filter((v) => !v.other || v.wrong_release);
    const order = [...mine.filter((v) => v.v === last), ...mine.filter((v) => v.v !== last)];
    if (!order.length) return toast("No version to mark");
    // (the one played last is the one that was wrong: straight to what happens, no second list that looks like Versions…;
    // the owner, 2026-12-10: "the menu messes up, it goes back to choosing")
    if (last && order[0].v === last) return wrongEpisode(key(kind, item), { kind, item }, show, last, back, label(order[0]));
    Menu.show(`<div class="menu-head"><div><div class="t-title">Wrong episode: which version played it?</div><div class="t-sub">Pick the version that played another episode (its name, file and size are under each). Encore then asks which episode it was and plays the right one.</div></div></div>`,
      order.map((v) => ({ label: `${v.v === last ? "▶ " : ""}${label(v)}`,
        sub: [v.v === last ? "The one you played last" : "", v.wrong_release ? "Marked already" : "", verSub(v)].filter(Boolean).join("\n"), icon: "refresh",
        run: () => wrongEpisode(key(kind, item), { kind, item }, show, v.v, back, label(v)) })), { back, wide: true });
  }
  // holding a version in Versions… (with a Real-Debrid key): what Real-Debrid thinks of it, and what can be done there
  function rdMenu(kind, item, show, v, all, debrid = true) {
    const lend = [...borrowItems(kind, item, show, v), canWrong(kind, show) ? { label: "Wrong episode?", icon: "refresh",
      sub: "This version plays another episode", run: () => wrongEpisode(key(kind, item), { kind, item }, show, v.v, () => pick(kind, item, show), label(v)) } : null].filter(Boolean);
    if (debrid && v.rd?.ready) return rdFile(kind, item, show, v, lend);
    const it = debrid ? readyItem(kind, item, show, v, all) : null;
    const head = `<div class="menu-head"><div><div class="t-title">${esc(label(v))}</div><div class="t-sub">${esc(!debrid ? "This version"
      : v.cached === false ? (v.hashed ? "Not on Real-Debrid yet" : "Not on Real-Debrid yet, and your addon doesn't say which torrent it is") : "Real-Debrid has it")}</div></div></div>`;
    Menu.show(head, [...lend, it, { label: "Play this version", icon: "play", run: () => play(kind, item, show, v.v) }].filter(Boolean),
      { back: () => pick(kind, item, show) });   // (Back: Versions… again, not the episodes: the owner, 2026-11-04)
  }
  // a borrowed track's sound in words: "FLAC 2.0 · 1,411 kbps · −24 LUFS, normal" (the owner: "some sound better than others")
  const CODECS = { flac: "FLAC", aac: "AAC", eac3: "Dolby Digital Plus", ac3: "Dolby Digital", truehd: "TrueHD", "dts-hd": "DTS-HD", dts: "DTS",
    opus: "Opus", atmos: "Dolby Atmos", pcm: "PCM", alac: "ALAC", mp3: "MP3", vorbis: "Vorbis" };
  const codecName = (c) => (c ? CODECS[c] || (/^pcm/.test(c) ? "PCM" : String(c).toUpperCase()) : "");
  const chName = (n) => (typeof n === "number" ? ({ 1: "mono", 2: "2.0", 6: "5.1", 8: "7.1" }[n] || `${n} ch`) : n || "");
  const loudWords = (l) => (l == null ? "" : `${String(Math.round(l)).replace("-", "−")} LUFS, ${l > -16 ? "loud" : l > -20 ? "fairly loud" : l > -27 ? "normal" : "quiet"}`);
  const soundLine = (x) => [codecName(x.codec || x.audio), chName(x.channels), x.kbps ? `${x.kbps.toLocaleString()} kbps` : "", loudWords(x.lufs)].filter(Boolean).join(" · ");
  // English audio (and subtitles) from another version, for one that has none (borrow.py; the owner's picks, 2026-11-04)
  function borrowItems(kind, item, show, v) {
    const b = v.borrow;
    if (!b) return [];
    const body = { kind, item, v: v.v };
    const pickOne = { label: b.state === "ready" ? "Use English from another version…" : "Pick which version's English…", icon: "plList",
      sub: "Each one as its file says: its sound (FLAC, Dolby Digital…), channels and where it's from", run: () => donorMenu(kind, item, show, v) };
    const ask = async () => {
      try {
        const r = await api("/api/tv/addon/borrow", { method: "POST", body, timeout: 45000 });
        toast(r.borrow.state === "ready" ? "English audio is ready: it plays with this version" : `Getting English audio ready from ${r.borrow.from}: Encore tells you when it's done`, 6000);
        Borrow.watch(kind, item, v.v);
      } catch (e) { toast(e.message, 8000); }
      pick(kind, item, show);   // (back to Versions…, its mark saying how far it is)
    };
    if (b.state === "can" || b.state === "maybe") return [{ label: `Add English audio from ${b.from}`, icon: "audio",
      sub: b.state === "maybe" ? "Its text doesn't say its languages: Encore checks it has no English, then lines the other's up with it (a few minutes)"
        : "Encore takes its English sound and subtitles, lines them up with this version (a few minutes), then this one plays with them", run: ask }, pickOne].map((x, i) =>
      (i || window.EncoreTVAndroid ? x : { ...x, sub: `${x.sub}. In a browser only the English subtitles: the sound plays in the Encore TV app` }));
    if (b.state === "ready") return [{ label: `English audio added (from ${b.from})`, icon: "check",
      sub: [b.sound ? soundLine(b.sound) : "", b.matched === false ? "may not line up exactly: Audio & subtitles → Audio delay" : "in the Audio menu"].filter(Boolean).join(" · "),
      run: () => play(kind, item, show, v.v) }, pickOne,
      { label: "Remove the English audio", icon: "trash", run: async () => {
        try { await api("/api/tv/addon/borrow", { method: "DELETE", body }); toast("Removed"); } catch (e) { toast(e.message); }
        pick(kind, item, show); } }];
    if (b.state === "failed") return [{ label: "Couldn't add English audio", icon: "info", sub: `${b.error || "It went wrong"}. Try again?`, run: ask }, pickOne];
    return [{ label: `Getting English audio ready: ${b.progress}%`, icon: "clock",
      sub: b.state === "waiting" ? `Waiting for Real-Debrid to get ${b.from} ready` : `From ${b.from}`, run: () => { Borrow.watch(kind, item, v.v); pick(kind, item, show); } }];
  }
  // the hidden menu's line for a Not Ready version: get it ready, or how far Real-Debrid is (the owner's picks, 2026-11-04)
  const mins = (s) => s < 90 ? "under 2 min" : s < 5400 ? `about ${Math.round(s / 60)} min` : `about ${Math.round(s / 3600)} h`;
  const rdNow = (j) => [`${j.progress}%`, j.speed ? `${fmtBytes(j.speed)}/s` : "", j.seeders != null ? `${j.seeders} sharing` : "", j.left ? `${mins(j.left)} left` : ""]
    .filter(Boolean).join(" · ");
  function readyItem(kind, item, show, v, all) {
    if (v.rd?.ready || v.cached !== false || !v.hashed) return null;
    const what = v.pack ? (v.pack === "the whole season" ? "the whole season" : v.pack) : "it";
    if (v.rd?.dead) {   // (nobody sharing it: the next Not Ready one that says its torrent, not asked for yet)
      const other = all.filter((x) => x !== v && x.cached === false && x.hashed && !x.rd)   // (the one most people share, as its text says)
        .sort((a, b) => (b.seeders ?? 0.5) - (a.seeders ?? 0.5))[0];
      return { label: "Nobody is sharing this one", icon: "info", sub: other ? `Get the next one ready instead: ${label(other)}` : "Pick another version",
        run: () => other && askReady(kind, item, show, other) };
    }
    if (v.rd?.waiting) {
      return { label: `Waiting for room on Real-Debrid to get ${what} ready`, icon: "clock",
        sub: "Your account is fetching as many as it can: Encore asks again by itself, and tells you when it's done", run: () => {} };
    }
    if (v.rd && !v.rd.failed) {
      return { label: `Getting ${what} ready on Real-Debrid: ${rdNow(v.rd)}`, icon: "clock",
        sub: v.rd.checking ? "Encore looks every 10 minutes for an hour, and tells you when it's done" : "Still not done after an hour: open Versions… again to look",
        run: async () => { try { const r = await api("/api/tv/debrid/check", { method: "POST", body: {} }); const j = r.jobs.find((x) => x.hash === v.rd.hash); toast(j?.ready ? "Ready on Real-Debrid" : `Real-Debrid: ${j ? rdNow(j) : rdNow(v.rd)}`); } catch (e) { toast(e.message); } } };
    }
    return { label: `Get ${what} ready on Real-Debrid`, icon: "download",
      sub: v.rd?.failed ? "Real-Debrid gave up on it last time: ask again" : "Real-Debrid fetches it (nothing plays); Encore tells you when it's done",
      run: () => askReady(kind, item, show, v) };
  }
  // which version's English to borrow: each as its text says (sound, channels, source, size), the one in use marked
  async function donorMenu(kind, item, show, v) {
    const head = (t) => `<div class="menu-head"><div><div class="t-title">English audio for ${esc(label(v))}</div><div class="t-sub">${esc(t)}</div></div></div>`;
    const menu = Menu.show(head("Finding the versions with English sound…"), [{ label: "Cancel", icon: "close", run: () => pick(kind, item, show) }],
      { back: () => pick(kind, item, show), wide: true });
    let r;
    try { r = await api(`/api/tv/addon/borrow/donors?kind=${enc(kind)}&item=${enc(item)}&v=${enc(v.v)}`, { timeout: 45000 }); }
    catch (e) { if (Menu.isOpen(menu)) { Menu.close(); toast(e.message); } return; }
    if (!Menu.isOpen(menu)) return;
    if (!r.donors.length) { Menu.close(); return toast("No other version of this one has English sound"); }
    Menu.update(menu, head("A better source (a BluRay remux, FLAC or Dolby) usually sounds better; Encore measures how loud it is once it's ready"),
      r.donors.map((d) => ({ label: `${d.v === r.using ? "✓ " : ""}${d.height ? `${d.height}p` : "Another version"}${d.source ? ` · ${d.source}` : ""}`,
        sub: [soundLine(d), d.size ? fmtBytes(d.size) : "", d.cached === true ? "⚡ Ready" : d.cached === false ? "not ready on Real-Debrid" : "", d.v === r.using ? "in use now" : ""].filter(Boolean).join(" · "),
        icon: "audio", run: async () => {
          if (d.v === r.using) return pick(kind, item, show);
          try {
            const x = await api("/api/tv/addon/borrow", { method: "POST", body: { kind, item, v: v.v, donor: d.v }, timeout: 45000 });
            toast(`Getting English audio ready from ${x.borrow.from}: Encore tells you when it's done`, 6000);
            Borrow.watch(kind, item, v.v);
          } catch (e) { toast(e.message, 8000); }
          pick(kind, item, show);
        } })), { back: () => pick(kind, item, show) });
  }
  async function askReady(kind, item, show, v) {
    const what = v.pack ? (v.pack === "the whole season" ? "the whole season" : v.pack) : "it";
    try {
      const r = await api("/api/tv/debrid/ready", { method: "POST", timeout: 45000,
        body: { kind, item, v: v.v, title: show.title || show.name || "", link: `#/play/${enc(key(kind, item))}?v=${enc(v.v)}` } });
      toast(r.job.ready ? "Already ready on Real-Debrid: it plays now" : r.job.waiting ? "Your Real-Debrid is full right now: Encore asks again by itself when there's room"
        : `Asked Real-Debrid for ${what}: Encore tells you when it's ready`, 6000);
    } catch (e) { toast(e.message, 8000); }
  }
  // a version on the account: what Real-Debrid read from its file, then Play, or Play its lighter copy (where it has one)
  async function rdFile(kind, item, show, v, lend = []) {
    const head = (t) => `<div class="menu-head"><div><div class="t-title">${esc(label(v))}</div><div class="t-sub">${esc(t)}</div></div></div>`;
    const menu = Menu.show(head("Asking Real-Debrid about the file…"), [{ label: "Cancel", icon: "close", run: () => pick(kind, item, show) }],
      { back: () => pick(kind, item, show) });
    let r;
    try { r = await api(`/api/tv/debrid/details?kind=${enc(kind)}&item=${enc(item)}&v=${enc(v.v)}`, { timeout: 45000 }); }
    catch (e) { if (Menu.isOpen(menu)) { Menu.close(); toast(e.message); } return; }
    if (!Menu.isOpen(menu)) return;
    const d = r.details;
    const line = d ? [d.length ? fmtTime(d.length) : "", d.height ? `${d.height}p` : "", d.codec ? d.codec.toUpperCase() : "", d.hdr ? "HDR" : "",
      d.audio.length ? `Sound: ${d.audio.join(", ")}` : "", `${d.subtitles} subtitle${d.subtitles === 1 ? "" : "s"} in the file`].filter(Boolean).join(" · ")
      : "Real-Debrid didn't say more about this file";
    Menu.update(menu, head(line), [
      { label: "Play", icon: "play", run: () => play(kind, item, show, v.v) },
      r.light ? { label: "Play the lighter copy", icon: "play", sub: "For a slow connection: smaller, and it may not seek", run: () => play(kind, item, show, v.v, true) } : null,
      ...lend,
    ].filter(Boolean), { back: () => pick(kind, item, show) });
  }
  function play(kind, item, show, v, light = false) {
    const k = key(kind, item);
    pending.set(k, show);
    if (v) store.set(verKey(kind, item), kind === "series" ? { item, v } : v);
    location.hash = `#/play/${enc(k)}${v ? `?v=${v}${light ? "&light=1" : ""}` : ""}`;
  }
  // a movie or an episode as a phone casts it (or the remote's Continue here): its page's details, the same version, from where it was
  function showFor(v) {
    return { title: v.title || v.name, name: v.name, show: v.show, season: v.season, episode: v.episode, episode_name: v.episode_name, poster: v.poster, thumb: v.thumb,
      back: v.anilist && Features.has("tv_anime") ? `#/anime/${v.anilist}` : v.kind === "series" && v.show ? `#/title/series/${enc(v.show)}` : `#/title/${enc(v.kind)}/${enc(v.item)}` };
  }
  async function cast(v, at) {
    const show = showFor(v);
    pending.set(v.id, show);
    await Player.openAddon(v.id, { kind: v.kind, item: v.item, v: v.version || undefined, show }, { start: at, force: true });
    location.hash = `#/play/${enc(v.id)}?${v.version ? `v=${v.version}&` : ""}here=1`;   // (here: not sent back to a TV being cast to)
  }
  // versions got ready in the background (a movie's page, a show's next episode, Continue watching): Play and Versions…
  // don't wait on your addon then. Each one asked for once in 10 minutes from this page
  const asked = new Map();
  function prefetch(list) {
    const now = Date.now();
    const items = list.filter((x) => x && x.item && !(now - (asked.get(`${x.kind}:${x.item}`) || 0) < 600000)).slice(0, 3);
    if (!items.length) return;
    for (const x of items) asked.set(`${x.kind}:${x.item}`, now);
    api("/api/tv/addon/prefetch", { method: "POST", body: { items: items.map((x) => ({ kind: x.kind, item: x.item })) } }).catch(() => {});
  }
  return { key, parse, pending, known, showOf, showFor, lastVersion, similar, best, after, noteVersion, pick, play, webOk, whyNot, label, tags, cast, picks, remember,
    syncPicks, langName, lang2, prefetch, subLabel };
})();

// Borrowed tracks being got ready (borrow.py): asked about every 20 s for up to 2 hours; when the English is ready and
// that movie or episode is playing, Switch starts it again from the same place with it
const Borrow = (() => {
  const watching = new Map();
  function watch(kind, item, v) {
    const k = `${kind}:${item}:${v}`;
    if (watching.has(k)) return;
    const until = Date.now() + 2 * 3600 * 1000;
    const tick = async () => {
      let b = null;
      try { b = (await api(`/api/tv/addon/borrow?kind=${enc(kind)}&item=${enc(item)}`)).versions[v]; } catch { /* next time */ }
      if (b?.state === "ready" || b?.state === "failed" || !b && Date.now() > until - 2 * 3600 * 1000 + 60000 || Date.now() > until) {
        watching.delete(k);
        if (b?.state !== "ready") return;
        const id = Titles.key(kind, item);
        // playing it: switched at once (it was asked for, or the show wants English). An offer with a Switch button sat
        // behind the app's player, out of sight and out of the remote's reach (the box test of 2026-11-05)
        if (Player.current?.id === id && Player.version === v) {
          playNote("English audio is ready: switching to it", 5000);
          Player.openAddon(id, null, { force: true, start: Player.engine.time }).catch((e) => playNote(e.message));
        } else playNote(`English audio is ready (from ${b.from})`, 6000);
        return;
      }
      watching.set(k, setTimeout(tick, 20000));
    };
    watching.set(k, setTimeout(tick, 15000));
  }
  return { watch };
})();

// a catalog's name, saying movies or shows when it doesn't (AIOStreams has "Trending", "Year"… for both)
function catalogName(c) {
  const n = c.name || c.id, t = { movie: "Movies", series: "Shows", anime: "Anime" }[c.type];
  const name = !t || /movie|film|show|series|\btv\b|anime/i.test(n) ? n : `${n} · ${t}`;
  return c.from ? `${name} · ${c.from}` : name;   // (an added addon's: which one)
}
// How movies and shows look in rows, on this device (Account → Layout): posters, or wide backdrops with the title's own
// logo over them (where the addon has a logo; else its name), like a streaming app's
const CardStyle = (() => {
  const KEY = "tv.cards", NAMES = { posters: "Posters", backdrops: "Backdrops with the title's logo" };
  const get = () => (NAMES[store.get(KEY, "posters")] ? store.get(KEY, "posters") : "posters");
  return { NAMES, get, set: (v) => store.set(KEY, NAMES[v] ? v : "posters"), get wide() { return get() === "backdrops"; } };
})();
const titleFp = (t) => FocusPane.note(`t:${t.kind}:${t.id}`, { art: t.background || t.poster, logo: t.logo, title: t.name,
  meta: [t.next ? `Next: ${t.next}` : "", t.year, t.kind === "series" ? "Show" : "Movie", (t.genres || []).slice(0, 3).join(", "), t.rating ? `★ ${t.rating}` : ""].filter(Boolean).join(" · "), about: t.description || t.why || "" });
// a show you're partway through (a search says): the episode you'd watch next, on its card (the owner's pick, 2026-11-04)
const nextBadge = (t) => (t.next ? `<span class="ep-badge">Next: ${esc(t.next)}</span>` : "");
function bcard(t) {
  const href = t.anilist && Features.has("tv_anime") ? `#/anime/${t.anilist}` : `#/title/${enc(t.kind)}/${enc(t.id)}`;
  const art = t.background || t.poster;
  return `<a class="tcard bcard" href="${href}" aria-label="${esc(t.name)}"${titleFp(t)}>
    <div class="backdrop"><img loading="lazy" src="${img(art, 544)}" alt="">${t.logo ? `<img class="b-logo" loading="lazy" src="${img(t.logo, 544)}" alt="">` : `<span class="b-name">${esc(t.name)}</span>`}
      ${t.rating ? `<span class="badge">★ ${esc(t.rating)}</span>` : ""}${nextBadge(t)}</div>
    <div class="v-title">${esc(t.name)}</div><div class="v-sub">${esc(t.year || "")}${t.kind === "series" ? " · Show" : ""}${t.anime ? " · Anime" : ""}</div></a>`;
}
function tcard(t) {
  if (t.type === "locked") return Kids.lockedCard(t);
  if (CardStyle.wide) return bcard(t);
  return `<a class="tcard" href="${t.anilist && Features.has("tv_anime") ? `#/anime/${t.anilist}` : `#/title/${enc(t.kind)}/${enc(t.id)}`}"${titleFp(t)}>
    <div class="poster"><img loading="lazy" src="${img(t.poster, 544)}" alt="">${t.rating ? `<span class="badge">★ ${esc(t.rating)}</span>` : ""}${nextBadge(t)}</div>
    <div class="v-title">${esc(t.name)}</div><div class="v-sub">${esc(t.year || "")}${t.kind === "series" ? " · Show" : ""}${t.anime ? " · Anime" : ""}</div>
    ${t.why ? `<div class="v-sub why">${esc(t.why)}</div>` : ""}</a>`;
}
// Continue watching: a movie or an episode where you stopped
// "18 min left", "1 h 12 min left" (a movie or an episode part-way)
function timeLeft(pos, dur) {
  const m = Math.max(1, Math.round((dur - pos) / 60));
  return m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""} left` : `${m} min left`;
}
// Continue watching, Next up, new episodes: the still, "S2 E3" on it, the episode's name and how long is left
function acard(a) {
  Titles.known.set(a.id, a);
  const part = a.pos && a.dur && a.pos < a.dur;
  const bar = part ? `<span class="watched" style="width:${Math.min(100, Math.round(100 * a.pos / a.dur))}%"></span>` : "";
  const se = a.season != null ? `<span class="ep-badge">S${a.season} E${a.episode}</span>` : "";
  const sub = [a.season != null ? a.episode_name || `Episode ${a.episode}` : "", part ? timeLeft(a.pos, a.dur) : "", a.why || ""].filter(Boolean).join(" · ");
  const badge = a.next ? '<span class="badge">Next up</span>' : a.released && !a.pos ? `<span class="badge">${esc(a.released)}</span>` : "";
  const fp = FocusPane.note(`a:${a.id}`, { art: a.thumb || a.poster, title: a.name, about: a.overview || "",
    meta: [a.season != null ? `S${a.season} E${a.episode}${a.episode_name ? ` · ${a.episode_name}` : ""}` : "Movie", a.next ? "Next up" : part ? timeLeft(a.pos, a.dur) : ""].filter(Boolean).join(" · "),
    pos: part ? a.pos : 0, dur: a.dur });
  return `<a class="vcard" data-cw="${esc(a.id)}" href="#/play/${enc(a.id)}"${fp}><div class="thumb"><img loading="lazy" src="${img(a.thumb || a.poster, 544)}" alt="">${se}${badge}${bar}</div>
    <div class="v-title">${esc(a.name)}</div><div class="v-sub">${esc(sub)}</div></a>`;
}
const posterRow = (items) => `<div class="grid ${CardStyle.wide ? "backdrops" : "posters"} row">${items.map(tcard).join("")}</div>`;
// when something comes out, short: "Today 9:00 PM", "Tomorrow", "Thu 8:00 AM" (a day only: the show's own day, not moved
// by time zones). x: {at (s), timed, day: "YYYY-MM-DD"}
function comingWhen(x) {
  const now = new Date(), midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  if (x.timed && x.at) {
    const d = new Date(x.at * 1000), days = Math.round((midnight(d) - midnight(now)) / 86400000);
    return `${days <= 0 ? "Today" : days === 1 ? "Tomorrow" : d.toLocaleDateString([], { weekday: "short" })} ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
  }
  if (!x.day) return "";
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  const days = Math.round((Date.parse(`${x.day}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86400000);
  return days <= 0 ? "Today" : days === 1 ? "Tomorrow" : new Date(`${x.day}T12:00:00Z`).toLocaleDateString([], { weekday: "short", timeZone: "UTC" });
}
// Home's Coming this week: the episode's still (an anime's banner), when it's out on it, the show, which episode; opens
// the show's page (Remind me is there)
function comingCard(x) {
  const when = comingWhen(x), sub = x.sub + (x.more ? ` · +${x.more} more` : "");
  const fp = FocusPane.note(`c:${x.key}`, { art: x.thumb, title: x.title, meta: [when, sub, x.reminder ? "Reminder set" : ""].filter(Boolean).join(" · ") });
  return `<a class="vcard coming" href="${esc(x.link)}"${fp}><div class="thumb"><img loading="lazy" src="${img(x.thumb, 544)}" alt="">
    <span class="ep-badge when">${esc(when)}</span>${x.reminder ? `<span class="badge" aria-label="Reminder set">${svg("bell")}</span>` : ""}</div>
    <div class="v-title">${esc(x.title)}</div><div class="v-sub">${esc(sub)}</div></a>`;
}
// Remind me, on a show's or an anime's page: its next episode, told when it's out (alerts: the bell, and the phone app),
// following it or not
const Remind = {
  button: (id) => `<button class="btn" id="${id}" aria-pressed="false">${svg("bell")} Remind me</button>`,
  async wire(btn, body, key, what) {
    if (!btn) return;
    const draw = (on) => { btn.setAttribute("aria-pressed", String(on)); btn.innerHTML = `${svg(on ? "check" : "bell")} ${esc(on ? `Reminder set: ${what}` : `Remind me: ${what}`)}`; };
    draw(false);
    try { draw(((await api("/api/tv/reminders")).items || []).some((r) => r.key === key)); } catch { /* as it is */ }
    btn.onclick = async () => {
      const on = btn.getAttribute("aria-pressed") !== "true";
      try {
        await api("/api/tv/reminders", { method: "POST", body: { ...body, ...(on ? {} : { remove: true }) } });
        draw(on);
        toast(on ? `You'll be told when ${what} is out` : "Reminder off");
      } catch (e) { toast(e.message); }
    };
  },
};
// Live TV Remind me (the Guide: hold OK on a later programme): set or taken off here; at its start an open page shows a
// note with Watch now, and the phone app notifies (Alerts.kt: told by the bridge when one is set, so it knows when to look)
const LiveRemind = (() => {
  let timer = 0;
  const told = new Set();
  const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  async function set(c, p, on) {
    try {
      await api("/api/tv/reminders", { method: "POST", body: { kind: "programme", channel: c.id, start: p.start, ...(on ? {} : { remove: true }) } });
    } catch (e) { toast(e.message); return false; }
    toast(on ? `You'll be told when ${p.title} starts, at ${clock(p.start)}` : "Reminder off");
    try { window.EncoreTVAndroid?.remindersChanged?.(); } catch { /* an older app: its hourly look */ }
    start();
    return true;
  }
  // what's next, from the server's clock: a note for one that has just started; a look again at the next one's start
  async function start() {
    clearTimeout(timer);
    if (!Features.has("tv_addons")) return;
    let d;
    try { d = await api("/api/tv/reminders"); } catch { timer = setTimeout(start, 15 * 60000); return; }
    const now = d.now || Date.now() / 1000;
    const progs = (d.items || []).filter((r) => r.key.startsWith("prog:") && r.channel && !told.has(r.key)).sort((x, y) => x.at - y.at);
    for (const r of progs.filter((x) => x.at <= now && x.at > now - 180)) fire(r);
    const next = progs.find((x) => x.at > now);
    timer = setTimeout(start, next ? Math.min(6 * 3600e3, Math.max(1000, (next.at - now) * 1000 + 1500)) : 6 * 3600e3);
  }
  function fire(r) {
    told.add(r.key);
    toast(`${r.title || "Your programme"} is starting on ${r.name || "Live TV"}`, 60000, { label: "Watch now", run: () => { location.hash = `#/play/${enc(r.channel)}`; } });
  }
  return { set, start };
})();
// OK on a Continue watching card (or a new episode, or Next up): resume it (the same version), go to its page, another
// version, or take it off Continue watching
document.addEventListener("click", (e) => {
  const el = e.target.closest?.("a.vcard[data-cw]");
  if (!el || e.button || e.metaKey || e.ctrlKey || e.shiftKey) return;
  const a = Titles.known.get(el.dataset.cw);
  if (!a) return;   // (not known here: it just plays)
  e.preventDefault();
  if (Desk.on) return continueRun(a);   // (a computer: it plays at once; the rest on its ⋮ and right-click: the owner, 2026-11-05)
  continueMenu(a);
});
// what OK's menu does first: resume it (the same version), or play the next one
function continueRun(a) {
  const p = Titles.parse(a.id); if (!p) return;
  Titles.play(p.kind, p.item, Titles.showFor({ ...a, kind: p.kind, item: p.item }), Titles.lastVersion(p.kind, p.item) || a.version || undefined);
}
// holding it (long-press, right-click, or holding OK on the remote): the same, and Remove from Continue watching
const cwCard = (el) => { const c = el?.closest?.("a.vcard[data-cw]"); return c && Titles.known.get(c.dataset.cw); };
document.addEventListener("contextmenu", (e) => { const a = cwCard(e.target); if (a) { e.preventDefault(); continueMenu(a, true); } });
document.addEventListener("keydown", (e) => {
  if (!menuKey(e)) return;
  const a = cwCard(document.activeElement);
  if (a) { e.preventDefault(); if (!Menu.isOpen()) continueMenu(a, true); }
});
function continueMenu(a, held = false) {
  const p = Titles.parse(a.id); if (!p) return;
  const show = Titles.showFor({ ...a, kind: p.kind, item: p.item });
  const at = Positions.get(a.id) || a.pos || 0;
  const ep = a.season != null ? `S${a.season} E${a.episode}` : "";
  const v = Titles.lastVersion(p.kind, p.item) || a.version || undefined;
  const page = a.anilist && Features.has("tv_anime") ? `#/anime/${a.anilist}` : show.back, pageName = a.name || "it";
  const head = `<div class="menu-head"><img src="${img(a.thumb || a.poster, 120)}" alt=""><div><div class="t-title">${esc(show.title)}</div>
    <div class="t-sub">${esc(at ? `Stopped at ${fmtTime(at)}${a.dur ? ` of ${fmtTime(a.dur)}` : ""}` : a.next ? "Next up" : a.released ? `Out ${a.released}` : "")}</div></div></div>`;
  Menu.show(head, [
    { label: at ? `Resume from ${fmtTime(at)}${v ? " (the same version)" : ""}` : `Play${ep ? ` ${ep}` : ""}`, icon: "play", run: () => Titles.play(p.kind, p.item, show, v) },
    { label: p.kind === "series" ? `Go to ${pageName}` : `Go to ${pageName}'s page`, icon: "film", run: () => { location.hash = page; } },
    { label: "Other versions…", icon: "plList", run: () => Titles.pick(p.kind, p.item, show) },
    (held || !tvMode) && at && !a.next && !a.pickup ? { label: "Remove from Continue watching", icon: "close", danger: true, run: async () => {
      try { await Positions.forget(a.id); toast("Removed from Continue watching"); } catch (er) { toast(er.message); }
      route();
    } } : null,
    // Pick back up?: Not now takes it off that row until it's played again (the owner's pick, 2026-11-04)
    a.pickup ? { label: "Not now", icon: "close", sub: "Off Pick back up? until you play it again", run: async () => {
      try { await api("/api/tv/addon/pickup/hide", { method: "POST", body: { id: a.id } }); toast("Off Pick back up?"); } catch (er) { toast(er.message); }
      route();
    } } : null,
  ]);
}
const addonMissing = () => `<div class="empty">Movies and shows come from your own addon, such as your AIOStreams.<br><br>
  <a class="btn accent" href="#/account">Add it on the Account page</a></div>`;

// A movie's or an episode's subtitles in a browser (the app shows them itself): the addon's (WebVTT through the server) as
// <track>s. They start as remembered for the show, else as the plan says (an anime set to Sub: English on; otherwise off,
// since a browser can't tell which language the sound is)
// Subtitle timing per version (a movie's or an episode's file: versions are timed differently), ms (positive: earlier).
// On this device (localStorage: the last 300); the app gets it with each video and says when it's changed there
const SubShift = (() => {
  const KEY = "tv.subshift";
  const all = () => store.get(ukey(KEY), {}) || {};
  const get = (v) => (v && Number.isFinite(all()[v]) ? all()[v] : 0);
  function set(v, ms) {
    if (!v || !Number.isFinite(ms)) return;
    const m = all(); delete m[v];
    if (ms) m[v] = Math.round(ms);
    const keys = Object.keys(m); for (const k of keys.slice(0, Math.max(0, keys.length - 300))) delete m[k];
    store.set(ukey(KEY), m);
  }
  const trim = (x) => String(Math.round(x * 100) / 100);
  const label = (ms) => (!ms ? "as it is" : `${trim(Math.abs(ms) / 1000)} s ${ms > 0 ? "earlier" : "later"}`);
  return { get, set, label };
})();

const AddonSubs = (() => {
  const video = $("#video");
  let list = [];
  const els = () => [...video.querySelectorAll("track[data-addon]")];
  function clear() { els().forEach((t) => t.remove()); list = []; }
  function select(i) {
    els().forEach((t, j) => { try { t.track.mode = j === i ? "showing" : "disabled"; } catch { /* old browser */ } });
  }
  // Subtitle timing (this version's, SubShift): every cue moved by it (their own times kept, so it can change again)
  let shiftMs = 0;
  const orig = new WeakMap();
  function shiftAll() {
    for (const t of els()) {
      for (const c of [...(t.track?.cues || [])]) {
        if (!orig.has(c)) orig.set(c, [c.startTime, c.endTime]);
        const [a, b] = orig.get(c);
        c.startTime = Math.max(0, a - shiftMs / 1000); c.endTime = Math.max(0, b - shiftMs / 1000);
      }
    }
  }
  function attach(plan) {
    clear();
    shiftMs = SubShift.get(plan.version?.v);
    list = plan.subtitles || [];
    list.forEach((x, i) => {
      const t = document.createElement("track");
      t.kind = "subtitles"; t.src = x.url; t.srclang = Titles.lang2(x.lang) || "und"; t.label = Titles.subLabel(x) || `Subtitles ${i + 1}`;
      t.dataset.addon = String(i);
      t.addEventListener("load", () => { if (shiftMs) shiftAll(); });
      video.append(t);
    });
    const want = plan.remember?.text || (plan.tracks?.subs && plan.tracks.subs !== "smart" ? plan.tracks.subs : "off");
    setTimeout(() => select(want === "off" ? -1 : list.findIndex((x) => Titles.lang2(x.lang) === Titles.lang2(want))), 0);
  }
  const current = () => els().findIndex((t) => t.track?.mode === "showing");
  function menu() {
    const now = current();
    Menu.show('<div class="menu-title">Subtitles</div>', [{ label: "Off", icon: now < 0 ? "check" : "blank", run: () => { select(-1); Titles.remember(Player.current, { text: "off" }); } },
      ...list.map((x, i) => ({ label: Titles.subLabel(x) || `Subtitles ${i + 1}`, icon: now === i ? "check" : "blank",
        run: () => { select(i); Titles.remember(Player.current, { text: Titles.lang2(x.lang) || "und" }); } })),
      { label: `Subtitle timing: ${SubShift.label(shiftMs)}…`, icon: "clock", run: () => setTimeout(timing, 0) }]);
  }
  // − and + (a remote can't drag a slider): 0.25 s a press, seen at once, remembered for this version
  function timing() {
    const head = () => `<div class="menu-head"><div><div class="t-title">Subtitle timing</div><div class="t-sub">Remembered for this version</div>
      <div class="fx-custom"><div class="sb-row"><span>Subtitles</span><span class="fx-step"><button class="btn small" data-ts="-1" aria-label="Later">−</button>
      <b id="ts-v">${esc(SubShift.label(shiftMs))}</b><button class="btn small" data-ts="1" aria-label="Earlier">+</button></span></div>
      <div class="muted small">−: later · +: earlier</div></div></div></div>`;
    const items = [{ label: "Done", icon: "check", run: () => {} }, { label: "As it is", icon: "close", run: () => set(0) }];
    function set(ms) {
      shiftMs = Math.max(-10000, Math.min(10000, ms));
      shiftAll();
      SubShift.set(Player.castable()?.version, shiftMs);
      const v = $("#ts-v"); if (v) v.textContent = SubShift.label(shiftMs);
    }
    Menu.show(head(), items);
    $("#menu").querySelectorAll("[data-ts]").forEach((b) => { b.onclick = () => set(shiftMs + Number(b.dataset.ts) * 250); });
    $("#menu [data-ts='1']")?.focus({ preventScroll: true });
  }
  // the C key: off, or back on in the language picked before (else English, else the first); the language's name, "" for
  // off, null when there are none
  let lastOn = null;
  function toggle() {
    if (!list.length) return null;
    const now = current();
    if (now >= 0) { lastOn = Titles.lang2(list[now].lang) || "und"; select(-1); Titles.remember(Player.current, { text: "off" }); return ""; }
    const by = (l) => list.findIndex((x) => Titles.lang2(x.lang) === l);
    let i = [lastOn, "en"].map((l) => (l ? by(l) : -1)).find((x) => x >= 0);
    if (i == null) i = 0;
    select(i); Titles.remember(Player.current, { text: Titles.lang2(list[i].lang) || "und" });
    return Titles.subLabel(list[i]) || `Subtitles ${i + 1}`;
  }
  return { attach, clear, menu, timing, toggle, get count() { return list.length; }, get on() { return current() >= 0; }, get shiftMs() { return shiftMs; } };
})();

// A movie's picture size in a browser (the app does it itself, PictureSize.kt): fit, fill (crop to fill), bars (also zoom
// past black bars inside the file: a 2.39:1 film in a 16:9 frame), stretch. Remembered per title (Titles.picks)
const Picture = (() => {
  const video = $("#video");
  const MODES = ["fit", "fill", "bars", "stretch"], NAMES = { fit: "Fit", fill: "Fill screen", bars: "Remove black bars", stretch: "Stretch" };
  let mode = "fit";
  function apply() {
    video.style.objectFit = mode === "fill" ? "cover" : mode === "stretch" ? "fill" : "";
    let s = 1;
    const W = video.clientWidth, H = video.clientHeight, vw = video.videoWidth, vh = video.videoHeight;
    if (mode === "bars" && W && H && vw && vh) {
      const fa = vw / vh, film = fa >= 2.3 ? fa : 2.39;
      const [dw, dh] = W / H > fa ? [H * fa, H] : [W, W / fa];   // the whole frame, fitted
      s = Math.min(3, Math.max(1, W / dw, H / (dh * fa / film)));
    }
    video.style.transform = s > 1 ? `scale(${s.toFixed(3)})` : "";
  }
  function set(m) { mode = MODES.includes(m) ? m : "fit"; apply(); }
  function pick(m) { set(m); Titles.remember(Player.current, { picture: mode }); toast(NAMES[mode]); }
  // what each one does (the list says it under the name)
  const WHAT = { fit: "The whole picture. Black bars where its shape isn't the screen's", fill: "No black bars: zoomed in until the screen is full, the edges cut off",
    bars: "For wide films with black bars in the file itself: zooms past them", stretch: "Fills the screen by stretching the picture out of shape" };
  function menu() {
    Menu.show('<div class="menu-title">Picture size: how the picture fits the screen</div>',
      MODES.map((m) => ({ label: NAMES[m], sub: WHAT[m], icon: m === mode ? "check" : "blank", run: () => pick(m) })));
  }
  video.addEventListener("loadedmetadata", apply);
  window.addEventListener("resize", apply);
  document.addEventListener("fullscreenchange", () => setTimeout(apply, 50));
  return { set, menu, get mode() { return mode; }, get name() { return NAMES[mode]; } };
})();

// Sound (the player's Sound button; docs/encore-tv-plan.md §H): Even volume, Clear dialogue, Night, Custom, for dubs and
// oddly mixed films. Remembered per show or movie (Titles.picks(...).sound), YouTube one for all videos (ukey "sound:yt"),
// else the profile's default (Account → Sound, settings tv_sound). The app does it in its player (SoundDsp.kt, with
// the same presets); a browser with Web Audio (WebFx, below)
const Sound = (() => {
  const MODES = ["off", "even", "dialogue", "night", "custom"];
  const NAMES = { off: "Off", even: "Even volume", dialogue: "Clear dialogue", night: "Night", custom: "Custom" };
  const SHORT = { off: "Off", even: "Even", dialogue: "Dialogue", night: "Night", custom: "Custom" };
  const WHAT = { off: "The sound as it was mixed",
    even: "Loud moments come down gently and quiet dubs come up; quiet scenes stay quiet. About the same volume from one title to the next",
    dialogue: "Voices brought forward: the centre channel up on surround sound, the voice range lifted on stereo, less rumble",
    night: "Loud moments squashed and quiet ones lifted, voices kept clear: nothing makes you reach for the remote",
    custom: "Your own: voices, bass and treble, and how much to even out the volume" };
  const EVEN = ["off", "little", "lot"], EVEN_NAMES = { off: "Off", little: "A little", lot: "A lot" };
  const clamp = (n) => Math.max(-6, Math.min(6, Math.round(+n || 0)));
  function clean(s) {
    const mode = MODES.includes(s?.mode) ? s.mode : "off";
    return mode !== "custom" ? { mode } : { mode, voice: clamp(s.voice), bass: clamp(s.bass), treble: clamp(s.treble), even: EVEN.includes(s.even) ? s.even : "off" };
  }
  const def = () => clean({ mode: state.me?.settings?.tv_sound || "off" });
  const forItem = (it) => clean(it?.type === "addon" ? Titles.picks(it).sound || def() : store.get(ukey("sound:yt"), null) || def());
  // the numbers each choice means (the app has the same table)
  function params(s) {
    s = clean(s);
    const agc = (t, up, down, upR, downR, more) => ({ target: t, up, down, upRate: upR, downRate: downR, gate: -45, window: 3, relGate: 0, settle: 4, ...more });
    // Even volume, gentle (the owner: the first one bounced): the usual level sets the gain slowly, big jumps over it are
    // tamed, pauses and quiet scenes don't count (relGate)
    if (s.mode === "even") return { centre: 0, surr: 0, lfe: 0, hpf: 0, peak: 0, low: 0, high: 0, agc: agc(-18, 8, -10, 0.75, 2, { gate: -50, relGate: 10 }), comp: null,
      tame: { thr: -12, ratio: 3, att: 0.08, rel: 0.8 }, ceil: -1 };
    if (s.mode === "dialogue") return { centre: 6, surr: -2, lfe: -3, hpf: 90, peak: 4, low: -2, high: 0, agc: null, comp: null, ceil: -1 };
    if (s.mode === "night") return { centre: 6, surr: -3, lfe: -6, hpf: 90, peak: 3, low: -3, high: 0, agc: agc(-18, 12, -15, 4, 20), comp: { thr: -26, ratio: 3, att: 0.005, rel: 0.15 }, ceil: -2 };
    if (s.mode === "custom") return { centre: Math.min(9, s.voice * 1.5), surr: 0, lfe: 0, hpf: s.voice > 0 ? 80 : 0, peak: s.voice, low: s.bass, high: s.treble,
      agc: s.even === "little" ? agc(-16, 6, -6, 2, 6) : s.even === "lot" ? agc(-18, 12, -15, 4, 20) : null,
      comp: s.even === "lot" ? { thr: -26, ratio: 3, att: 0.005, rel: 0.15 } : null, ceil: -1 };
    return null;
  }
  const label = (s) => s.mode === "custom" ? `Custom (voices ${s.voice >= 0 ? "+" : ""}${s.voice}, bass ${s.bass >= 0 ? "+" : ""}${s.bass}, treble ${s.treble >= 0 ? "+" : ""}${s.treble})` : NAMES[s.mode];
  let now = { mode: "off" };   // what's on for what plays now
  function apply(it, s) {
    now = clean(s);
    const E = Player.engine, B = window.EncoreTVAndroid;
    if (E.native) { if (typeof B?.setSound === "function" && it) { try { B.setSound(JSON.stringify({ id: it.id, sound: now })); } catch { /* older app */ } } }
    else WebFx.set(params(now));
    Controls.tick?.();
  }
  function remember(it, s) {
    s = clean(s);
    if (!it) return;
    if (it.type === "addon") Titles.remember(it, { sound: s });
    else store.set(ukey("sound:yt"), s);
    if (Player.current?.id === it.id) now = s;
  }
  function choose(s) {
    const it = Player.current;
    remember(it, s); apply(it, s);
    toast(`Sound: ${label(clean(s))}${it ? ` (${it.type === "addon" ? (it.season != null ? "this show" : "this movie") : "YouTube videos"})` : ""}`);
  }
  function menu() {
    const it = Player.current, cur = it ? forItem(it) : now;
    const whose = !it ? "" : it.type === "addon" ? (it.season != null ? "for this show" : "for this movie") : "for YouTube videos";
    Menu.show(`<div class="menu-title">Sound ${whose}${E().audioOnly ? " · off while it's sound only" : ""}</div>`,
      MODES.map((m) => ({ label: NAMES[m], sub: WHAT[m], icon: m === cur.mode ? "check" : "blank",
        run: () => (m === "custom" ? customMenu(cur.mode === "custom" ? cur : { mode: "custom", voice: 0, bass: 0, treble: 0, even: "off" }) : choose({ mode: m })) })));
  }
  const E = () => Player.engine;
  // Custom: − and + for each (a remote can't drag a slider), heard at once; Done keeps it, Flat sets all back to 0
  function customMenu(s) {
    s = clean(s);
    const row = (k, name) => `<div class="sb-row fx-row"><span>${name}</span><span class="fx-step"><button class="btn small" data-fx="${k}" data-by="-1" aria-label="${name} down">−</button>
      <b data-fxv="${k}">${k === "even" ? EVEN_NAMES[s.even] : `${s[k] > 0 ? "+" : ""}${s[k]} dB`}</b><button class="btn small" data-fx="${k}" data-by="1" aria-label="${name} up">+</button></span></div>`;
    Menu.show(`<div class="menu-head"><div><div class="t-title">Custom sound</div><div class="t-sub">Changes are heard at once</div>
      <div class="fx-custom" id="fx-custom">${row("voice", "Voices")}${row("bass", "Bass")}${row("treble", "Treble")}${row("even", "Even out the volume")}</div></div></div>`,
      [{ label: "Done", icon: "check", run: () => choose(s) }, { label: "Flat (all back to 0)", icon: "close", run: () => choose({ mode: "custom", voice: 0, bass: 0, treble: 0, even: "off" }) }]);
    const box = $("#fx-custom");
    box.onclick = (e) => {
      const b = e.target.closest("[data-fx]"); if (!b) return;
      const k = b.dataset.fx, by = +b.dataset.by;
      if (k === "even") s.even = EVEN[Math.max(0, Math.min(2, EVEN.indexOf(s.even) + by))];
      else s[k] = clamp(s[k] + by);
      box.querySelector(`[data-fxv="${k}"]`).textContent = k === "even" ? EVEN_NAMES[s.even] : `${s[k] > 0 ? "+" : ""}${s[k]} dB`;
      remember(Player.current, s); apply(Player.current, s);
    };
    box.querySelector("button")?.focus({ preventScroll: true });
  }
  // what a video starts with (the page's own player; the app gets it with the video)
  function start(it) { now = forItem(it); if (!Player.engine.native) WebFx.set(params(now)); }
  return { MODES, NAMES, SHORT, WHAT, clean, forItem, params, remember, apply, choose, menu, start, label, get now() { return now; } };
})();

// "Still watching?": episodes that play on by themselves (Autoplay), 3 in a row with nothing pressed (or 3 hours), ask
// before the next one starts; YouTube's Up next only after 3 hours. Never while you're only listening (the app's Screen
// off, or Sound only). Presses count on the page and on the app's own player (B.idleMs); a phone's commands too. The app
// asks with its own dialog over the video (B.askStillWatching); a browser with the Menu. Stop, or no answer: it stays
// stopped. Older apps (no idleMs: their presses can't be seen) never ask
const Still = (() => {
  const B = () => window.EncoreTVAndroid;
  const HOURS = 3 * 3600 * 1000;
  let pageInputAt = Date.now(), lastAuto = 0, streak = 0, waiting = null, menuFor = null;
  const mark = () => { pageInputAt = Date.now(); };
  for (const ev of ["keydown", "pointerdown", "touchstart", "wheel"]) addEventListener(ev, mark, { capture: true, passive: true });
  function lastInput() {
    let t = pageInputAt;
    if (Player.engine.native && typeof B()?.idleMs === "function") { try { t = Math.max(t, Date.now() - Number(B().idleMs())); } catch { /* older app */ } }
    return t;
  }
  const can = () => !Player.engine.native || typeof B()?.idleMs === "function";
  function listening() {
    if (Player.engine.audioOnly) return true;
    try { return !!B()?.screenIsOff?.(); } catch { return false; }
  }
  // an automatic next: go() now, or once "Keep watching" is picked
  function gate(it, go) {
    // (asked already for this one: Up next's countdown asked, then the episode ended under the question. Asking again
    // closed the app's first question, which counts as Stop, and left Keep watching on the second with nothing to answer:
    // the owner pressed it, nothing played, and Play started the same episode again)
    if (it?.id && ((waiting && waiting.id === it.id) || (menuFor === it.id && Menu.isOpen()))) return;
    menuFor = null;
    const now = Date.now(), input = lastInput();
    streak = input > lastAuto ? 1 : streak + 1;
    lastAuto = now;
    const episode = it?.type === "addon" && it.season != null;
    const due = can() && !listening() && ((episode && streak >= 3) || now - input >= HOURS);
    if (!due) return go();
    const keep = () => { mark(); streak = 0; go(); };
    if (Player.engine.native && typeof B()?.askStillWatching === "function") {
      waiting = { id: it.id, keep };
      try { B().askStillWatching(JSON.stringify({ id: it.id, title: it.title || "" })); } catch { waiting = null; }
      return;
    }
    menuFor = it?.id || null;
    Menu.show(`<div class="menu-head"><div><div class="t-title">Still watching?</div><div class="t-sub">${esc(it?.title || "")} has finished</div></div></div>`,
      [{ label: "Keep watching", icon: "play", run: () => { menuFor = null; keep(); } }, { label: "Stop here", icon: "close", run: () => { menuFor = null; } }]);
  }
  function answer(m) {   // the app's dialog: {id, go}
    if (!waiting || m.id !== waiting.id) return;
    const w = waiting; waiting = null;
    if (m.go) w.keep();
  }
  return { gate, answer, mark, lastInput, get streak() { return streak; } };
})();

// Up next (roadmap §I.2): a card with the next one's picture and title, Play now and Cancel. Episodes: at the credits
// (where the anime's credits start, else 30 s before the end), with the profile's countdown when Autoplay's on (Account →
// Next episode after: 10 s, 30 s (the default), 1 minute, or none: Wait for me; none either when Autoplay's off: nothing
// starts unless you press Play now). The countdown has its full time: the episode ending under it waits for it (the owner,
// 2026-12-10: "add extra time while watching TV shows before it auto plays the next"). YouTube: the last 10 s, only when
// something plays on by itself. The app draws it over its own player (UpNextCard.kt); a browser, here. Cancel: nothing
// plays after this one
const UpNext = (() => {
  const B = () => window.EncoreTVAndroid;
  const COUNT = 10;
  const WAITS = [0, 10, 30, 60];
  const episodeWait = () => { const w = state.me?.settings?.tv_next_wait; return WAITS.includes(w) ? w : 30; };
  // an episode's credits (past halfway), else 30 s before the end: where Up next comes, and from where it counts as
  // watched (the player's savePos: Up next moves on there, so the end is never reached)
  function watchedAt(cur, dur) { const cr = Sponsor.creditsAt(cur.id); return cr != null && cr > dur * 0.5 ? cr : dur - 30; }
  let forId = null, held = null, next = null, left = 0, timer = 0, seq = 0, native = false;
  const card = () => $("#upnext");
  function clear() {
    seq++; clearInterval(timer); timer = 0;
    if (native) { try { B().upNext("null"); } catch { /* older app */ } }
    native = false;
    const c = card(); if (c) c.hidden = true;
    forId = null; next = null;
  }
  // from the player's clock (time updates)
  function tick() {
    const E = Player.engine, cur = Player.current;
    if (forId && cur?.id !== forId) { clear(); held = null; }
    if (!cur || E.live || !(E.duration > 60) || Sleep.ending(cur)) return;
    const episode = cur.type === "addon";
    if (episode && cur.season == null) return;   // (a movie: nothing after it)
    const at = episode ? watchedAt(cur, E.duration) : E.duration - COUNT;
    if (E.time < at - 5 && (forId === cur.id || held === cur.id)) { clear(); held = null; return; }   // (rewound, or started again: it comes again at the credits)
    // showing: what plays next can change meanwhile (a video found to be watched, with Hide watched on): the card
    // follows, so it names the one that plays (the QA report: it named one, another played)
    if (forId === cur.id && !episode && next?.id && Player.upNext()?.id !== next.id && E.time < E.duration - 1.5) { show(cur, false); return; }
    if (forId === cur.id || held === cur.id) return;
    if (E.time < at || E.time > E.duration - 1.5) return;
    forId = cur.id;
    show(cur, episode);
  }
  async function show(cur, episode) {
    const my = ++seq, auto = Player.autoplay();
    let n = null;
    if (episode) {
      try { n = await Titles.after(cur); } catch { return; }
      if (n) {
        // the episode first, the show under it (the owner: "sometimes I think it is just a different show")
        const s = n.show;
        n = { label: "Next episode", title: `S${s.season} E${s.episode}${s.episode_name ? " · " + s.episode_name : ""}`, sub: s.name, thumb: s.thumb };
      } else if (cur.show) {
        // the last episode out: More like this instead, nothing counting down (the owner's pick, 2026-11-04)
        n = { end: true, label: "The last episode out", title: cur.name || "", sub: "Find something like it", thumb: cur.thumb || cur.poster,
          button: "More like this", dismiss: "Close" };
      } else return;
    } else {
      const v = Player.upNext();
      if (!v || !Player.playsOn()) return;   // (YouTube: only when something would play on by itself)
      n = { label: "Up next", id: v.id, title: v.title, sub: v.channel?.name || "", thumb: v.thumb };
    }
    if (my !== seq || Player.current?.id !== cur.id) return;
    next = n;
    const E = Player.engine;
    left = n.end ? 0 : episode ? (auto ? episodeWait() : 0) : Math.max(1, Math.min(COUNT, Math.round(E.duration - E.time)));
    native = !!(E.native && typeof B()?.upNext === "function");
    if (native) {
      try { B().upNext(JSON.stringify({ id: cur.id, label: n.label, title: n.title, sub: n.sub, art: n.thumb ? new URL(img(n.thumb, 544), location.href).href : "", seconds: left,
        button: n.button || "", dismiss: n.dismiss || "" })); return; }
      catch { native = false; }
    }
    draw();
    const c = card(); c.hidden = false;
    if (SpatialNav.on) c.querySelector("[data-un=now]")?.focus({ preventScroll: true });
    if (left > 0) timer = setInterval(() => { left--; if (left <= 0) answer({ id: cur.id, go: "auto" }); else draw(); }, 1000);
  }
  function draw() {
    let c = card();
    if (!c) { c = document.createElement("div"); c.id = "upnext"; c.className = "upnext"; c.hidden = true; $("#stage").append(c);
      c.addEventListener("click", (e) => { const b = e.target.closest("[data-un]"); if (b && forId) answer({ id: forId, go: b.dataset.un }); }); }
    c.innerHTML = `<img alt="" src="${next.thumb ? img(next.thumb, 544) : "/logo.svg"}"><div><div class="muted small">${esc(left > 0 ? `${next.label} in ${left}` : next.label)}</div>
      <b>${esc(next.title)}</b>${next.sub ? `<div class="muted small">${esc(next.sub)}</div>` : ""}
      <div class="upnext-btns"><button class="btn accent small" data-un="now">${next.button ? esc(next.button) : `${svg("play")} Play now`}</button><button class="btn small" data-un="cancel">${esc(next.dismiss || "Cancel")}</button></div></div>`;
  }
  // Play now (a press: someone's there), the countdown (automatic, so "Still watching?" may ask first), or Cancel
  function answer(m) {
    const cur = Player.current;
    if (!cur || m.id !== cur.id || forId !== cur.id) return;
    const go = m.go;
    native = false;   // (the app's card has gone by itself)
    clearInterval(timer); timer = 0;
    const c = card(); if (c) c.hidden = true;
    if (go === "cancel") { held = cur.id; if (!next?.end) playNote("Nothing plays after this one"); return; }
    if (next?.end) {   // (after a show's last episode: its More like this page; the credits play on in the corner)
      held = cur.id;
      if (go === "now") { Still.mark(); location.hash = likeHref("series", cur.show, cur.name); }
      return;
    }
    if (go === "now") { Still.mark(); Player.advance(cur, true); }
    else if (go === "auto") Still.gate(cur, () => Player.advance(cur, true));
  }
  // the web card: Back is Cancel
  addEventListener("keydown", (e) => {
    const c = card();
    if (c && !c.hidden && (e.key === "Escape" || e.key === "Backspace" || e.key === "GoBack") && forId) { e.preventDefault(); e.stopPropagation(); answer({ id: forId, go: "cancel" }); }
  }, true);
  // an episode's end: does Up next say what happens (its countdown still running, or Wait for me), not the ending?
  const decides = (vid) => forId === vid && !!next && !next.end && (left > 0 || episodeWait() === 0);
  return { tick, clear, answer, held: (vid) => held === vid, decides, episodeWait, watchedAt, WAITS, get showing() { return !!forId && !!next; } };
})();

// The sleep timer (roadmap §I.2): at the end of this episode or video, or after 15 / 30 / 60 / 90 minutes. Over its
// last 30 s the sound fades; then it pauses and the screen goes black (the TV's backlight off), and any button brings
// it back, paused where it was. A press during the fade keeps you watching (the timer goes off). Set from the player
// (here, or the app's own Sleep timer list) or from a phone; the TV keeps the time
const Sleep = (() => {
  const B = () => window.EncoreTVAndroid;
  const FADE = 30;
  const CHOICES = [["off", "Off"], ["end", "At the end of this episode or video"], ["15", "15 minutes"], ["30", "30 minutes"], ["60", "1 hour"], ["90", "1 hour 30 minutes"]];
  let mode = null, until = 0, timer = 0, fadeAt = 0, fading = false, webVol = null;
  const left = () => {
    if (mode === "time") return Math.max(0, (until - Date.now()) / 1000);
    if (mode === "end") { const E = Player.engine; return Player.current && E.duration > 0 && !E.live ? Math.max(0, E.duration - E.time) : null; }
    return null;
  };
  function label() {
    if (!mode) return "Sleep timer";
    if (mode === "end") return "Sleep timer: at the end of this one";
    return `Sleep timer: ${Math.ceil(left() / 60)} min left`;
  }
  const state = () => (mode ? { mode, left: Math.round(left() ?? 0) } : null);
  function tellApp() {
    try { B()?.setSleep?.(mode ? JSON.stringify({ mode, until: mode === "time" ? until : 0 }) : "null"); } catch { /* older app */ }
  }
  function set(v, quiet = false) {
    cancelFade();
    clearInterval(timer); timer = 0;
    if (v === "end") { mode = "end"; until = 0; }
    else if (+v > 0) { mode = "time"; until = Date.now() + +v * 60000; }
    else { mode = null; until = 0; }
    if (mode) timer = setInterval(tick, 1000);
    tellApp(); Controls.tick?.();
    if (!quiet) playNote(mode ? label() : "Sleep timer off");
  }
  function tick() {
    const l = left();
    if (l == null) return;
    const E = Player.engine;
    if (fading && Still.lastInput() > fadeAt + 500) { set("off", true); playNote("Still awake: sleep timer off"); return; }
    if (!fading && l <= FADE && Player.current && !E.paused) startFade(l);
    if (mode === "time" && l <= 0 && !fading) asleep();   // (nothing playing at the time: just dark)
  }
  function startFade(l) {
    fading = true; fadeAt = Date.now();
    const E = Player.engine;
    if (E.native && typeof B()?.sleepNow === "function") { try { B().sleepNow(Math.round(l * 1000)); return; } catch { /* older app: as a browser */ } }
    const v = $("#video"); webVol = v.volume;
    const t0 = Date.now(), ms = l * 1000;
    const step = () => {
      if (!fading) return;
      const k = Math.min(1, (Date.now() - t0) / Math.max(1, ms));
      v.volume = webVol * (1 - k) * (1 - k);
      if (k < 1) setTimeout(step, 100); else asleep();
    };
    step();
  }
  function cancelFade() {
    if (!fading) return;
    fading = false;
    if (Player.engine.native) { try { B()?.sleepCancel?.(); } catch { /* older app */ } }
    if (webVol != null) { $("#video").volume = webVol; webVol = null; }
  }
  // the end: paused, the sound back as it was (for a press on Play later), and black
  function asleep() {
    const E = Player.engine;
    if (!E.native || typeof B()?.sleepNow !== "function") {
      E.pause();
      if (webVol != null) { $("#video").volume = webVol; webVol = null; }
      dark(true);
    }
    fading = false; mode = null; until = 0; clearInterval(timer); timer = 0; tellApp(); Controls.tick?.();
  }
  function dark(on) {
    let d = $("#sleep-dark");
    if (!on) { d?.remove(); return; }
    if (d) return;
    d = document.createElement("div"); d.id = "sleep-dark"; d.className = "sleep-dark";
    d.innerHTML = '<span>Sleep timer · press any button to turn the screen back on</span>';
    (document.fullscreenElement || Pop.host() || document.body).append(d);
    const wake = (e) => { e.preventDefault(); e.stopPropagation(); dark(false); removeEventListener("keydown", wake, true); removeEventListener("pointerdown", wake, true); };
    addEventListener("keydown", wake, true); addEventListener("pointerdown", wake, true);
  }
  // the episode or video ended: with "at the end of this one", it sleeps instead of playing on
  function atEnd(it) {
    if (mode !== "end") return false;
    cancelFade();
    const E = Player.engine;
    if (E.native && typeof B()?.sleepNow === "function") { try { B().sleepNow(0); } catch { dark(true); } }
    else dark(true);
    mode = null; clearInterval(timer); timer = 0; tellApp(); Controls.tick?.();
    return true;
  }
  function fromApp(m) {
    if (m.done) { fading = false; mode = null; until = 0; clearInterval(timer); timer = 0; return; }
    if (m.value) set(m.value);
  }
  function menu() {
    const cur = mode === "end" ? "end" : mode ? null : "off";
    Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(label())}</div><div class="t-sub">The sound fades out, the video pauses and the screen goes black. Any button brings it back.</div></div></div>`,
      CHOICES.map(([k, name]) => ({ label: name, icon: k === cur ? "check" : "blank", run: () => set(k) })));
  }
  return { set, menu, label, state, atEnd, fromApp, get on() { return !!mode; },
    // (the last minutes of "at the end of this one": no Up next card)
    ending: (it) => mode === "end" && !!it };
})();

// Sound in a browser: Web Audio on the page's own <video> (only once a tool is on: never touched otherwise). Centre /
// surround / LFE gains (6 channels; stereo fills the first two), a high-pass, the voice peak, bass and treble shelves,
// the slow "even out" gain (measured 4 times a second, moved a few dB a second), a compressor (Night) and a limiter.
// Routed only into a running AudioContext (a suspended one would be silence); Off after that is a bypass. Not in
// sound-only (#audio): browsers stop audio graphs in the background
const WebFx = (() => {
  let ctx = null, src = null, src2 = null, nodes = null, want = null, timer = null, gain = 0;
  const db = (x) => Math.pow(10, x / 20);
  const ok = () => typeof window.AudioContext === "function" || typeof window.webkitAudioContext === "function";
  function build() {
    const C = window.AudioContext || window.webkitAudioContext;
    ctx = ctx || new C();
    if (ctx.state !== "running") { ctx.resume?.().catch(() => {}); return false; }
    if (!src) src = ctx.createMediaElementSource($("#video"));
    if (!src2) src2 = ctx.createMediaElementSource(WebSound.el);   // (a sound track from the server: WebSound)
    if (!nodes) {
      const split = ctx.createChannelSplitter(6), merge = ctx.createChannelMerger(6);
      const g = [...Array(6)].map(() => ctx.createGain());
      g.forEach((x, i) => { split.connect(x, i); x.connect(merge, 0, i); });
      const f = (type, freq, q) => { const b = ctx.createBiquadFilter(); b.type = type; b.frequency.value = freq; if (q) b.Q.value = q; return b; };
      const hpf = f("highpass", 20, 0.707), peak = f("peaking", 2500, 0.9), low = f("lowshelf", 150), high = f("highshelf", 6000);
      const meter = ctx.createAnalyser(); meter.fftSize = 2048;
      const agc = ctx.createGain(), comp = ctx.createDynamicsCompressor(), lim = ctx.createDynamicsCompressor();
      lim.ratio.value = 20; lim.knee.value = 0; lim.attack.value = 0.001; lim.release.value = 0.1;
      merge.connect(hpf); hpf.connect(peak); peak.connect(low); low.connect(high); high.connect(meter); high.connect(agc); agc.connect(comp); comp.connect(lim); lim.connect(ctx.destination);
      nodes = { split, g, hpf, peak, low, high, meter, agc, comp, lim };
    }
    return true;
  }
  function route(on) {
    for (const x of [src, src2]) {
      if (!x) continue;
      try { x.disconnect(); } catch { /* not yet */ }
      x.connect(on ? nodes.split : ctx.destination);
    }
  }
  function setParams(p) {
    const t = ctx.currentTime, n = nodes, to = (param, v) => param.setTargetAtTime(v, t, 0.05);
    [0, 0, p.centre, p.lfe, p.surr, p.surr].forEach((x, i) => to(n.g[i].gain, db(x)));
    n.hpf.frequency.setTargetAtTime(p.hpf || 20, t, 0.05);
    to(n.peak.gain, p.peak); to(n.low.gain, p.low); to(n.high.gain, p.high);
    const boost = Math.max(0, p.peak, p.low, p.high, p.centre);
    if (!p.agc) { gain = boost ? -Math.min(6, boost) / 2 : 0; to(n.agc.gain, db(gain)); }   // (room for the boosts: the limiter isn't busy)
    const c = p.comp || p.tame;   // (Even's tamer: the same node, gentler and slower)
    if (c) { n.comp.threshold.value = c.thr; n.comp.ratio.value = c.ratio; n.comp.attack.value = c.att; n.comp.release.value = c.rel; n.comp.knee.value = 6; }
    else { n.comp.threshold.value = 0; n.comp.ratio.value = 1; }
    n.lim.threshold.value = p.ceil;
    clearInterval(timer); timer = null;
    if (p.agc) {
      const buf = new Float32Array(n.meter.fftSize), a = p.agc, dt = 0.25, k = 1 - Math.exp(-dt / 0.4);
      const dbOf = (ms) => 10 * Math.log10(ms + 1e-12) + 3;   // (+3: a sine's RMS vs its peak, roughly LUFS-ish)
      let ms = null, usual = null, overFor = 0, holdFor = 0;
      // the slow gain: toward the target, a few dB a second at most; held in near silence. The level: about the last 0.4 s
      // (as the app's). With relGate, the usual level instead, learned only from steady sound near it (SoundDsp.kt)
      timer = setInterval(() => {
        n.meter.getFloatTimeDomainData(buf);
        let sum = 0; for (const x of buf) sum += x * x;
        ms = ms == null ? sum / buf.length : ms + (sum / buf.length - ms) * k;
        const level = dbOf(ms);
        if (level < a.gate) return;
        let ref = level, counts = true;
        if (a.relGate > 0) {
          if (usual == null) usual = ms;
          const off = level - dbOf(usual);
          if (off < -a.relGate) { counts = false; overFor = 0; holdFor = 1; }   // (a pause, a quiet scene: held)
          else if (off > a.relGate) { overFor += dt; counts = overFor >= a.settle; if (!counts) holdFor = 1; }   // (a loud moment: the tamer's)
          else if (holdFor > 0) { holdFor -= dt; counts = false; overFor = 0; }
          else overFor = 0;
          if (counts) usual += (ms - usual) * Math.min(1, dt / a.window);
          ref = dbOf(usual);
        }
        if (!counts) return;
        const goal = Math.max(a.down, Math.min(a.up, a.target - ref));
        const step = (goal > gain ? a.upRate : a.downRate) * dt;
        gain += Math.max(-step, Math.min(step, goal - gain));
        n.agc.gain.setTargetAtTime(db(gain), ctx.currentTime, 0.1);
      }, 250);
    }
  }
  // p: Sound.params(...) or null (off)
  function set(p) {
    want = p;
    if (!ok() || (!p && !src)) return;   // (off and never routed: nothing touched)
    if (!build()) { waitForGesture(); return; }
    route(!!p);
    if (p) setParams(p); else { clearInterval(timer); timer = null; }
  }
  let waiting = false;
  function waitForGesture() {   // a browser starts audio only after a key or a tap on the page
    if (waiting) return;
    waiting = true;
    const go = () => { waiting = false; removeEventListener("pointerdown", go, true); removeEventListener("keydown", go, true);
      ctx?.resume?.().then(() => set(want)).catch(() => {}); };
    addEventListener("pointerdown", go, true); addEventListener("keydown", go, true);
  }
  const debug = () => ({ routed: !!src && !!nodes, ctx: ctx?.state || null, on: !!want, centre: nodes ? Math.round(20 * Math.log10(nodes.g[2].gain.value || 1e-9) * 10) / 10 : null,
    peak: nodes?.peak.gain.value ?? null, hpf: nodes?.hpf.frequency.value ?? null, threshold: nodes?.comp.threshold.value ?? null, limiter: nodes?.lim.threshold.value ?? null, agc: !!timer });
  return { set, debug };
})();

// Watch (one item in the menu): Movies | Shows | Anime, each its own page; the last one used opens next time
const WATCH_TABS = [["movies", "Movies", "tv_addons"], ["shows", "Shows", "tv_addons"], ["anime", "Anime", "tv_anime"], ["live", "Live", "tv_addons"]];
const watchTabsOn = () => WATCH_TABS.filter(([id, , f]) => Features.has(f) && (id !== "live" || Live.on()));   // (Live: once this profile has a Live TV addon on)
function watchTabs(active) {
  const tabs = watchTabsOn();
  store.set(ukey("watchTab"), active);
  return tabs.length > 1 ? `<nav class="chips watch-tabs" aria-label="Watch">${tabs.map(([id, name]) =>
    `<a class="chip ${id === active ? "active" : ""}" href="#/${id}" ${id === active ? 'aria-current="page"' : ""}>${name}</a>`).join("")}</nav>` : "";
}
function openWatch() {
  const tabs = watchTabsOn().map(([id]) => id);
  const last = store.get(ukey("watchTab"), null);
  location.replace(`#/${tabs.includes(last) ? last : tabs[0] || "movies"}`);
}

// Live TV (the IPTV addon an admin adds and a profile switches on; server/livetv.py; the owner's picks, 2026-11-06): the
// Live tab (favourites, a row per group), the Guide, and a channel's own playing page. Channels change with Page Up/Down
// or a number on a keyboard, next/previous on a phone's remote, and the Channels panel (Down while watching on a TV).
const Live = (() => {
  let list = null, at = 0, recent = [];   // the channels as last asked; the ones played lately (Last channel)
  const flag = () => ukey("liveOn");
  const on = () => !!store.get(flag(), false);
  const note = (v) => { if (v != null) store.set(flag(), !!v); };
  const hm = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const pct = (p) => (p ? Math.max(0, Math.min(100, Math.round((100 * (Date.now() / 1000 - p.start)) / (p.stop - p.start)))) : 0);
  async function load(fresh) {
    if (!fresh && list && Date.now() - at < 60000) return list;
    list = await api("/api/tv/livetv", { timeout: 60000 }); at = Date.now();
    note(list.channels.length > 0);
    return list;
  }
  const known = (id) => list?.channels.find((c) => c.id === id) || {};
  const isFav = (id) => !!list?.favourites.includes(id);
  async function setFav(id, v) {
    const r = await api("/api/tv/livetv/fav", { method: "POST", body: { id, on: v } });
    if (list) list.favourites = r.favourites;
    toast(v ? "Added to favourites" : "Not a favourite now");
  }
  // the order channels change in: your favourites when you're on one of two or more, else every channel by its number
  function order(id) {
    if (!list) return [];
    const favs = list.favourites.map((f) => list.channels.find((c) => c.id === f)).filter(Boolean);
    return favs.length > 1 && favs.some((c) => c.id === id) ? favs : list.channels;
  }
  const playing = () => (Player.current?.type === "livetv" ? Player.current.id : null);
  function go(c) {
    if (!c) return;
    const h = `#/play/${enc(c.id)}`;
    if (location.hash.startsWith("#/play/lt")) location.replace(h); else location.hash = h;
  }
  async function step(dir) {
    const id = playing();
    if (!id) return;
    await load().catch(() => null);
    const o = order(id), i = o.findIndex((c) => c.id === id);
    if (!o.length) return;
    go(o[(i + dir + o.length) % o.length]);
  }
  function tuned(id) { recent = [id, ...recent.filter((x) => x !== id)].slice(0, 2); }
  const last = (id) => { const x = recent.find((r) => r !== id); return x ? { id: x, name: known(x).name || "Last channel" } : null; };
  const back = () => { const l = last(playing()); if (l) go(l); };
  // digits on a keyboard: a channel's number (1.5 s after the last one, or Enter)
  let typed = "", typedT = null;
  function digit(k) {
    typed = (typed + k).slice(-4);
    let box = $("#live-num");
    if (!box) { box = document.createElement("div"); box.id = "live-num"; box.className = "live-num"; box.setAttribute("role", "status"); document.body.append(box); }
    box.textContent = typed;
    clearTimeout(typedT);
    typedT = setTimeout(jump, 1500);
  }
  function jump() {
    clearTimeout(typedT);
    $("#live-num")?.remove();
    const n = +typed; typed = "";
    const c = list?.channels.find((x) => x.number === n);
    if (c) go(c); else if (n) playNote(`No channel ${n}`);
  }
  const typing = () => !!typed;
  function card(c) {
    return `<a class="vcard lcard" href="#/play/${enc(c.id)}" data-live="${esc(c.id)}">
      <div class="thumb live-thumb">${c.logo && !textOnly() ? `<img loading="lazy" src="${esc(c.logo)}" alt="" data-drop>` : ""}<span class="live-name">${esc(c.name)}</span>
        ${c.number != null ? `<span class="ep-badge">${c.number}</span>` : ""}${c.now ? `<span class="watched" style="width:${pct(c.now)}%"></span>` : ""}
        ${c.ok === false ? '<span class="badge">Not for this profile</span>' : ""}</div>
      <div class="v-title">${esc(c.name)}</div><div class="v-sub">${c.now ? `${esc(c.now.title)} · until ${hm(c.now.stop)}` : esc(c.group || "")}</div></a>`;
  }
  const row = (items, cls = "") => `<div class="grid row live-row ${cls}">${items.map(card).join("")}</div>`;
  const empty = () => `<div class="empty">Live TV comes from an IPTV list ${state.me?.is_admin
    ? 'you add on <a href="#/admin">Profiles &amp; server</a> → Addons for movies &amp; shows (Live TV), then switch on in Account → Movies &amp; shows'
    : "your admin adds; switch it on in Account → Movies &amp; shows"}.</div>`;
  async function render(tok) {
    view.innerHTML = `${watchTabs("live")}<div id="l-rows">${loading()}</div>`;
    let d;
    try { d = await load(true); } catch (e) { if (!stale(tok)) $("#l-rows").innerHTML = failed(e); return; }
    if (stale(tok)) return;
    if (d.channels.length && !view.querySelector('.watch-tabs a[href="#/live"]')) {   // (Live switched on since the tabs were last drawn)
      const nav = view.querySelector(".watch-tabs");
      if (nav) nav.outerHTML = watchTabs("live"); else view.insertAdjacentHTML("afterbegin", watchTabs("live"));
    }
    if (!d.channels.length) { $("#l-rows").innerHTML = empty(); return; }
    // (the owner's picks on the Live TV Discover page, 2026-11-07: Guide · Discover · Recordings and a search box, then
    // Favourites, then the groups as one row of chips, each opening its channels in Discover, instead of a row per group)
    const favs = d.favourites.map((id) => d.channels.find((c) => c.id === id)).filter(Boolean);
    const count = new Map(d.groups.map((g) => [g, 0]));
    for (const c of d.channels) count.set(c.group, (count.get(c.group) || 0) + 1);
    const hold = tvMode ? "hold OK on it" : Desk.on ? "right-click it" : "long-press it";
    $("#l-rows").innerHTML = `<div class="actions"><a class="btn" href="#/live/guide">${svg("calendar")} Guide</a><a class="btn" href="#/live/discover">${svg("spark")} Discover</a>
        <a class="btn" href="#/live/recordings">${svg("rec")} Recordings</a></div>
      <form class="ld-search" role="search"><input type="search" name="q" placeholder="Search programmes and channels" aria-label="Search Live TV" maxlength="80" enterkeyhint="search"></form>` +
      (favs.length ? `<h2>Favourites</h2>${row(favs)}` : `<p class="muted small ld-hint">Star channels to keep them here: ${hold} → Add to favourites.</p>`) +
      `<h2>Groups</h2><div class="chips wrap ld-groups">${d.groups.filter((g) => count.get(g)).map((g) => `<a class="chip" href="#/live/discover?${new URLSearchParams({ show: "channels", group: g })}">${esc(g || "Channels")} <span class="muted">${count.get(g)}</span></a>`).join("")}</div>`;
    $("#l-rows .ld-search").addEventListener("submit", (e) => {
      e.preventDefault();
      const q = e.target.q.value.trim();
      if (q) location.hash = `#/live/discover?${new URLSearchParams({ when: "any", q })}`;
    });
  }
  // Recordings (§I item 10, the owner's picks 2026-11-06: every profile, kept 30 days unless kept, from 2 minutes before to
  // 5 after, through the shared tuner; server/record.py): asked for in the Guide, kept or deleted on #/live/recordings
  // (Library → Recordings, and the Live tab), watched as #/play/rec:<id> (from its start, while it records too)
  let recs = null, sers = [];   // (this profile's, as last asked; and its series)
  async function recordings(fresh) {
    if (fresh || !recs) { const d = await api("/api/tv/livetv/recordings"); recs = d.items || []; sers = d.series || []; }
    return recs;
  }
  // Record a series (§I item 10): every airing of a programme on its channel by its name (spaces and case don't count,
  // as on the server: record.py tidy_title); one taken off isn't planned again; stopping it keeps what it recorded
  const tidyTitle = (t) => String(t || "").split(/\s+/).filter(Boolean).join(" ").toLowerCase();
  const seriesOf = (cid, title) => sers.find((x) => x.channel === cid && x.key === tidyTitle(title)) || null;
  async function recordSeries(c, p) {
    try {
      const r = await api("/api/tv/livetv/record", { method: "POST", body: { channel: c.id, start: p.start, series: true } });
      recs = null;
      toast(`Recording every ${p.title} on ${c.name}: ${r.series.planned === 1 ? "1 is planned" : `${r.series.planned} are planned`} so far, the rest as the Guide has them`);
      return r.series;
    } catch (e) { toast(e.message); return null; }
  }
  async function stopSeries(x) {
    try {
      await api(`/api/tv/livetv/series/${x.id}`, { method: "POST", body: { remove: true } });
      recs = null;
      toast(`Not recording every ${x.title} any more: what's recorded stays`);
      return true;
    } catch (e) { toast(e.message); return false; }
  }
  async function record(c, p, on) {
    try {
      const r = await api("/api/tv/livetv/record", { method: "POST", body: { channel: c.id, start: p.start, ...(on ? {} : { remove: true }) } });
      recs = null;
      toast(!on ? `Not recording ${p.title}` : p.start <= Date.now() / 1000 ? `Recording ${p.title} now: it's in Library → Recordings`
        : `${p.title} will be recorded: it's in Library → Recordings`);
      return r.item || true;
    } catch (e) { toast(e.message); return null; }
  }
  const day = (t) => new Date(t * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
  const mins = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`);
  function recState(r) {
    if (r.state === "planned") return `Records ${day(r.start)}, ${hm(r.start)}–${hm(r.stop)}`;
    if (r.state === "recording") return `Recording now · ${mins(r.secs)} so far`;
    if (r.state === "missed") return `Not recorded${r.error ? `: ${r.error}` : ""}`;
    if (r.state === "failed") return `Didn't record${r.error ? `: ${r.error}` : ""}`;
    return `${day(r.start)}, ${hm(r.start)} · ${mins(r.secs)}${r.state === "partial" ? " · parts of it are missing" : ""}`;
  }
  async function renderRecordings(tok) {
    view.innerHTML = `<h1>Recordings</h1><div id="rec-list">${loading()}</div>`;
    let items, keep;
    try { const d = await api("/api/tv/livetv/recordings"); items = recs = d.items || []; sers = d.series || []; keep = d.keep_days; }
    catch (e) { if (!stale(tok)) $("#rec-list").innerHTML = failed(e); return; }
    if (stale(tok)) return;
    const box = $("#rec-list");
    const one = (r) => `<div class="rec-item" data-rec="${r.id}">
        <span class="rec-logo">${r.logo ? `<img loading="lazy" src="${esc(r.logo)}" alt="">` : svg("rec")}</span>
        <div class="rec-text"><div class="v-title">${esc(r.title || r.name)}</div>
          <div class="v-sub">${esc([r.name, r.sub, r.series ? "Every airing" : ""].filter(Boolean).join(" · "))}</div>
          <div class="muted small rec-state">${esc(recState(r))}${r.state === "planned" ? "" : r.kept ? " · Kept" : r.expires ? ` · Goes ${esc(day(r.expires))}` : ""}</div></div>
        <div class="rec-acts">${r.url ? `<a class="btn" href="#/play/rec:${r.id}">${svg("play")} Watch</a>` : ""}
          ${r.state === "planned" ? "" : `<button class="btn" data-keep aria-pressed="${r.kept}">${svg(r.kept ? "check" : "star")} ${r.kept ? "Kept" : "Keep"}</button>`}
          <button class="btn danger" data-del>${svg("trash")} ${r.state === "planned" ? "Don't record it" : r.state === "recording" ? "Stop and delete" : "Delete"}</button></div></div>`;
    const serOne = (x) => `<div class="rec-item rec-series" data-series="${x.id}">
        <span class="rec-logo">${x.logo ? `<img loading="lazy" src="${esc(x.logo)}" alt="">` : svg("repeat")}</span>
        <div class="rec-text"><div class="v-title">${esc(x.title)}</div>
          <div class="v-sub">${esc(`Every airing on ${x.name}`)}</div>
          <div class="muted small rec-state">${esc(x.next ? `Next ${day(x.next)}, ${hm(x.next)}${x.planned > 1 ? ` · ${x.planned - 1} more planned` : ""}`
            : "None in the Guide now: each is recorded when the Guide has it")}</div></div>
        <div class="rec-acts"><button class="btn danger" data-unseries>${svg("close")} Stop the series</button></div></div>`;
    const draw = () => {
      const next = {};   // (each series' next planned one: the rest are in its line above)
      for (const r of items) if (r.state === "planned" && r.series && (!next[r.series] || r.start < next[r.series].start)) next[r.series] = r;
      const list = items.filter((r) => !(r.state === "planned" && r.series && next[r.series] !== r));
      box.innerHTML = items.length || sers.length ? `<p class="muted small">Recordings go ${keep} days after they end, unless you keep them.</p>
        ${sers.length ? `<h2>Series</h2><div class="rec-list">${sers.map(serOne).join("")}</div><h2>Recordings</h2>` : ""}
        ${list.length ? `<div class="rec-list">${list.map(one).join("")}</div>` : `<div class="empty">Nothing recorded yet.</div>`}`
        : `<div class="empty">Nothing recorded yet. In the <a href="#/live/guide">Guide</a>, ${tvMode ? "hold OK on" : Desk.on ? "right-click" : "long-press"} a programme and pick Record it, or Record every airing.</div>`;
    };
    draw();
    let sure = null;   // (Delete: pressed twice, as nothing brings a recording back)
    box.addEventListener("click", async (e) => {
      const un = e.target.closest("[data-unseries]"), x = un && sers.find((y) => y.id === +un.closest("[data-series]").dataset.series);
      if (x) {
        if (!await stopSeries(x)) return;
        try { await recordings(true); items = recs; } catch (err) { toast(err.message); }
        draw();
        box.querySelector("[data-unseries], a, button")?.focus({ preventScroll: true });
        return;
      }
      const b = e.target.closest("[data-keep], [data-del]"), row = b?.closest("[data-rec]");
      const id = row ? +row.dataset.rec : null, r = items.find((x) => x.id === id);
      if (!r) return;
      const at = $$("#rec-list [data-rec]").indexOf(row), del = b.matches("[data-del]");
      if (del && sure?.id !== id) {
        clearTimeout(sure?.t);
        sure = { id, t: setTimeout(() => { sure = null; draw(); }, 5000) };
        b.innerHTML = `${svg("trash")} Sure? Press again`;
        return;
      }
      clearTimeout(sure?.t); sure = null;
      try {
        if (del) {
          await api(`/api/tv/livetv/recordings/${id}`, { method: "POST", body: { remove: true } });
          items = items.filter((x) => x.id !== id);
          if (r.series) { try { await recordings(true); items = recs; } catch {} }   // (a series' next one shows now)
          toast(`Deleted ${r.title || "the recording"}`);
        } else {
          const d = await api(`/api/tv/livetv/recordings/${id}`, { method: "POST", body: { keep: !r.kept } });
          items = items.map((x) => (x.id === id ? d.item : x));
          toast(d.item.kept ? "Kept: it won't go by itself" : `It goes ${day(d.item.expires)}`);
        }
        recs = null;
        draw();
        // (the focus stays about where it was: on a TV the button pressed has just been drawn again)
        const rows = $$("#rec-list [data-rec]"), near = rows[Math.min(Math.max(at, 0), rows.length - 1)];
        (near?.querySelector(del ? ".btn" : "[data-keep]") || box.querySelector("a, button"))?.focus({ preventScroll: true });
      } catch (err) { toast(err.message); }
    });
  }
  async function renderRecording(tok, id, qs = new URLSearchParams()) {
    view.innerHTML = `<div class="watch addon-watch alone"><div class="w-main"><div id="stage-slot" class="stage-slot"></div><div id="w-info">${loading()}</div></div></div>`;
    // casting: it plays on the screen (from its own profile's recordings), as a channel does; a Chromecast can't, so here
    // (the owner's pick, 2026-11-07)
    if (Cast.screen && !tvMode && qs.get("here") !== "1") {
      if (Cast.screen.chromecast) playNote("A Chromecast can't play recordings: playing it here");
      else {
        $("#w-info").innerHTML = loading(`Sending to ${Cast.screen.name}…`);
        try {
          const r = (await recordings(true)).find((x) => `rec:${x.id}` === id);
          if (!r) throw new Error("That recording isn't here now: deleted, or gone after its days");
          await castTo(Cast.screen, { type: "recording", id, name: r.name || "", title: r.title || r.name || "", duration: r.secs || 0 }, Positions.get(id));
          if (!stale(tok)) location.replace(`#/remote/${enc(Cast.screen.id)}`);
        } catch (e) { if (!stale(tok)) $("#w-info").innerHTML = failed(e); }
        return;
      }
    }
    Player.place();
    let r;
    try { r = await Player.openRecording(id); }
    catch (e) { if (!stale(tok)) $("#w-info").innerHTML = failed(e); return; }
    if (stale(tok) || !r) return;
    $("#w-info").innerHTML = `<h1 class="w-title">${esc(r.title || r.name)}</h1>
      <p class="muted">${esc([r.name, r.sub, recState(r)].filter(Boolean).join(" · "))}</p>
      <div class="actions"><a class="btn" href="#/live/recordings">${svg("rec")} Recordings</a>
        <a class="btn" href="#/play/${enc(r.channel)}">${svg("play")} Watch ${esc(r.name)} now</a></div>`;
  }
  // Pick its guide… (§I item 17's idea; .claude/solo-questions.md Q14): a channel the guides didn't find, or found wrong:
  // the guide channels most like it in the guides read (or like a name typed), No guide for it, or back to the one found
  // by itself. Kept for everyone using the list (an admin sees who picked what on Admin → Live TV, and can undo it); the
  // guide picked is read for it at once, in the background.
  async function pickGuide(c, q = "") {
    let d;
    try { d = await api(`/api/tv/livetv/guidepick/${enc(c.id)}${q ? `?q=${enc(q)}` : ""}`, { timeout: 60000 }); } catch (e) { toast(e.message); return; }
    const now = d.now || {}, same = (x) => now.id === x.id && now.g === x.g;
    const send = async (body, said) => {
      try { await api(`/api/tv/livetv/guidepick/${enc(c.id)}`, { method: "POST", body }); } catch (e) { toast(e.message); return; }
      toast(said);
      if (location.hash.startsWith("#/live/guide")) route();
    };
    const head = now.by === "none" ? "No guide for it (picked by hand)" : now.name
      ? `Its guide: ${now.name}${now.guide ? ` · ${now.guide}` : ""}${now.by === "hand" ? " (picked by hand)" : ""}` : "No guide found for it";
    const intro = d.items.length ? (q ? `Like “${q}” in the guides read` : "Most like it in the guides read")
      : d.reading ? "Its country's guide is being read: look again in a minute" : q ? `Nothing like “${q}” in the guides read` : "Nothing like it in the guides read";
    Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(c.name)}</div><div class="t-sub">${esc(head)}</div></div></div>`, [
      { title: intro },
      ...d.items.map((x) => ({ label: x.name, sub: `${x.guide}${same(x) ? " · its guide now" : ""}`, icon: same(x) ? "check" : "calendar",
        run: () => (same(x) && now.by === "hand" ? null : send({ g: x.g, id: x.id }, `${c.name}: its guide is ${x.name} now (reading it…)`)) })),
      { label: "Look for another name…", icon: "search", run: () => { const v = prompt(`A name to look for in the guides (${c.name}'s guide)`, q || c.name); if (v?.trim()) pickGuide(c, v.trim()); } },
      now.by === "none" ? null : { label: "No guide for it", sub: "When the one found is wrong and none of these fits", icon: "close", run: () => send({ none: true }, `${c.name}: no guide for it`) },
      now.by === "hand" || now.by === "none" ? { label: "Back to the one found by itself", icon: "repeat", run: () => send({ auto: true }, `${c.name}: its guide is found by itself again (reading the guides…)`) } : null]);
  }
  // the Guide: channels down, time across, three hours at a time (OK on a programme plays its channel)
  // the Guide's chip or ← Earlier / Now / Later → just pressed: the remote stays on it on the new page, so a second
  // Later → is one press (the audit's change 11; else it lands on what's on now: SpatialNav's landing)
  let guideKey = null;
  document.addEventListener("click", (e) => {
    const a = e.target.closest?.("#l-guide .chips a, #l-guide .actions a");
    guideKey = !a ? null : a.matches(".chip") ? "#l-guide .chips .chip.active" : `#l-guide .actions a:nth-child(${[...a.parentNode.children].indexOf(a) + 1})`;
  }, true);
  const guideLand = () => { const k = guideKey; guideKey = null; return k; };
  async function guide(tok, qs) {
    const now = Date.now() / 1000, half = 1800;
    const start = +qs.get("start") || Math.floor(now / half) * half, hours = 3, end = start + hours * 3600;
    const only = qs.get("g") || "", kind = qs.get("kind") || "", cc = qs.get("country") || "";
    view.innerHTML = `${watchTabs("live")}<div id="l-guide">${loading()}</div>`;
    let d, g, shown = [], inGroup = [];
    // (the channels' ids go in the body: 200 of them are longer than a URL may be, "URL too long" on a big list)
    const guideOf = (chs) => api("/api/tv/livetv/guide", { method: "POST", body: { start, hours, ids: chs.map((c) => c.id) }, timeout: 60000 });
    const rem = new Set();   // (this profile's Live TV reminders: "prog:<channel>:<start>")
    const recd = new Set();   // (and its recordings: "<channel>:<start>")
    try {
      const remP = api("/api/tv/reminders").then((r) => (r.items || []).forEach((x) => rem.add(x.key))).catch(() => {});
      const recP = recordings(true).then((l) => l.forEach((x) => recd.add(`${x.channel}:${Math.trunc(x.start)}`))).catch(() => {});
      d = await load();
      const favs = new Set(d.favourites);
      // (the same Kind and Country as Discover, the owner's pick: a channel's kind is what's on it now, else its group's)
      inGroup = only === "fav" ? d.channels.filter((c) => favs.has(c.id)) : only ? d.channels.filter((c) => c.group === only) : d.channels;
      shown = inGroup.filter((c) => (!kind || c.kind === kind) && (!cc || c.country === cc)).slice(0, 200);
      // (only the channels shown: a list can have thousands)
      g = shown.length ? await guideOf(shown) : { programmes: {} };
      await remP; await recP;
    } catch (e) { if (!stale(tok)) $("#l-guide").innerHTML = failed(e); return; }
    if (stale(tok)) return;
    if (!d.channels.length) { $("#l-guide").innerHTML = empty(); return; }
    // (a guide still being read: a big one takes a minute or two, and one for the countries shown here is read now)
    let reading = g.reading ?? d.sources.some((x) => x.reading);
    const x = (t) => `${(100 * (Math.max(start, Math.min(end, t)) - start)) / (end - start)}%`;
    const keep = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v));
    const link = (q) => `#/live/guide?${new URLSearchParams(keep({ g: only, kind, country: cc, ...q }))}`;
    const tally = (key) => { const m = new Map(); for (const c of inGroup) if (c[key]) m.set(c[key], (m.get(c[key]) || 0) + 1); return [...m].sort((a, b) => b[1] - a[1]); };
    const kindName = new Map(d.kinds || []);
    const kinds = tally("kind").sort((a, b) => [...kindName.keys()].indexOf(a[0]) - [...kindName.keys()].indexOf(b[0])), ccs = tally("country");
    const fchip = (key, val, label, n, cur) => `<a class="chip ${cur === val ? "active" : ""}" href="${link({ [key]: val, start })}">${esc(label)}${n != null ? ` <span class="muted">${n}</span>` : ""}</a>`;
    const filters = (kinds.length > 1 || kind ? `<div class="chips g-kinds" aria-label="Kind">${fchip("kind", "", "Any kind", null, kind)}${kinds.map(([k, n]) => fchip("kind", k, kindName.get(k) || k, n, kind)).join("")}</div>` : "")
      + (ccs.length > 1 || cc ? `<div class="chips g-countries" aria-label="Country">${fchip("country", "", "Any country", null, cc)}${ccs.map(([k, n]) => fchip("country", k, k.toUpperCase(), n, cc)).join("")}</div>` : "");
    const ticks = Array.from({ length: hours * 2 }, (_, i) => start + i * half);
    const marks = (set, rec) => (rec ? svg("rec") : "") + (set ? svg("bell") : "");
    const line = (c) => {
      const ps = (g.programmes[c.id] || []).filter((p) => p.stop > start && p.start < end);
      const cells = ps.map((p) => {   // (on now or later: hold OK, right-click or long-press for Record it; a later one, Remind me)
        const set = rem.has(`prog:${c.id}:${Math.trunc(p.start)}`), rec = recd.has(`${c.id}:${Math.trunc(p.start)}`);
        const t = Date.now() / 1000, later = p.start > t && p.ok !== false, holds = p.stop > t && p.ok !== false;
        return `<a class="g-prog${p.start <= now && now < p.stop ? " on" : ""}${p.ok === false ? " not" : ""}${set ? " rem" : ""}${rec ? " recd" : ""}" href="#/play/${enc(c.id)}"${holds ? ` data-hold data-start="${p.start}"` : ""}${later ? " data-later" : ""}
          style="left:${x(p.start)};width:calc(${x(p.stop)} - ${x(p.start)})" title="${esc(`${p.title} · ${hm(p.start)}–${hm(p.stop)}${set ? " · Reminder set" : ""}${rec ? " · Recording" : ""}`)}">
          <b>${marks(set, rec)}${esc(p.title)}</b><span>${hm(p.start)}–${hm(p.stop)}${p.episode ? ` · ${esc(p.episode)}` : ""}</span></a>`;
      }).join("");
      return cells || `<a class="g-prog none" href="#/play/${enc(c.id)}" data-hold style="left:0;width:100%"><span>${reading ? "The guide is still being read…" : "No guide for this channel"}</span></a>`;
    };
    const rowOf = (c) => `<div class="g-row" data-ch="${esc(c.id)}"><a class="g-ch" href="#/play/${enc(c.id)}" data-hold>${c.number != null ? `<span class="g-num">${c.number}</span>` : ""}${esc(c.name)}</a>
        <div class="g-line">${line(c)}</div></div>`;
    const FIRST = 30;   // (drawn at once; the rest just after, so a long list shows quickly on a TV box)
    const rows = shown.slice(0, FIRST).map(rowOf).join("");
    $("#l-guide").innerHTML = `<h1>Guide</h1>
      <div class="chips"><a class="chip ${!only ? "active" : ""}" href="${link({ g: "", start })}">All</a>${d.favourites.length ? `<a class="chip ${only === "fav" ? "active" : ""}" href="${link({ g: "fav", start })}">Favourites</a>` : ""}
        ${d.groups.map((n) => `<a class="chip ${only === n ? "active" : ""}" href="${link({ g: n, start })}">${esc(n || "Channels")}</a>`).join("")}</div>${filters}
      <div class="actions"><a class="btn" href="${link({ start: start - hours * 3600 })}">← Earlier</a><a class="btn" href="${link({})}">Now</a><a class="btn" href="${link({ start: end })}">Later →</a></div>
      <p class="muted small g-tip">${tvMode ? "OK plays a channel; hold OK on a programme to record it, or on a later programme to be reminded when it starts." : Desk.on
        ? "Click a programme to play its channel; right-click one to record it, or right-click a later one to be reminded when it starts."
        : "Tap a programme to play its channel; long-press one to record it, or long-press a later one to be reminded when it starts."}${kidMode() ? ""
        : ` A channel with no guide, or the wrong one: ${tvMode ? "hold OK on" : Desk.on ? "right-click" : "long-press"} its name to pick its guide.`}</p>
      <div class="guide"><div class="g-row g-head"><span class="g-ch"></span><div class="g-line">${ticks.map((t) => `<span class="g-tick" style="left:${x(t)}">${hm(t)}</span>`).join("")}
        ${now >= start && now < end ? `<i class="g-now" style="left:${x(now)}"></i>` : ""}</div></div>${rows}</div>`;
    // Remind me (the owner's pick, 2026-11-06): hold OK on a later programme, right-click it, long-press it or the menu key;
    // Record it the same way, on one on now too (§I item 10)
    const progAt = (e) => {
      const a = e.target.closest?.(".g-prog[data-start]"), c = a && shown.find((y) => y.id === a.closest(".g-row")?.dataset.ch);
      const p = c && (g.programmes[c.id] || []).find((y) => String(y.start) === a.dataset.start);
      return p ? { a, c, p } : null;
    };
    // a channel's name, or its row with no guide: its menu (Pick its guide…)
    const chanAt = (e) => {
      const a = e.target.closest?.(".g-ch, .g-prog.none");
      return a && shown.find((y) => y.id === a.closest(".g-row")?.dataset.ch);
    };
    const chanMenu = (c) => Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(c.name)}</div>${c.now ? `<div class="t-sub">${esc(c.now.title)} · until ${hm(c.now.stop)}</div>` : ""}</div></div>`, [
      { label: `Watch ${c.name} now`, icon: "play", run: () => { location.hash = `#/play/${enc(c.id)}`; } },
      { label: isFav(c.id) ? "Take it out of favourites" : "Add to favourites", icon: "star", run: () => setFav(c.id, !isFav(c.id)).catch((er) => toast(er.message)) },
      kidMode() ? null : { label: "Pick its guide…", icon: "calendar", run: () => pickGuide(c) }]);
    const progMenu = (e) => {
      const t = progAt(e);
      if (!t) { const c = chanAt(e); if (c) { e.preventDefault(); chanMenu(c); } return; }
      e.preventDefault();
      const { a, c, p } = t, key = `prog:${c.id}:${Math.trunc(p.start)}`, rkey = `${c.id}:${Math.trunc(p.start)}`, on = rem.has(key), recOn = recd.has(rkey);
      const later = p.start > Date.now() / 1000, ser = seriesOf(c.id, p.title);
      const redraw = () => {
        a.classList.toggle("rem", rem.has(key)); a.classList.toggle("recd", recd.has(rkey));
        a.querySelector("b").innerHTML = marks(rem.has(key), recd.has(rkey)) + esc(p.title);
      };
      const markAll = async () => {   // (a series marks, or unmarks, every airing of it shown)
        try { recd.clear(); (await recordings(true)).forEach((y) => recd.add(`${y.channel}:${Math.trunc(y.start)}`)); } catch { return; }
        $$("#l-guide .g-prog[data-start]").forEach((el) => {
          const cid = el.closest(".g-row")?.dataset.ch, q = (g.programmes[cid] || []).find((y) => String(y.start) === el.dataset.start);
          if (!q) return;
          const k = `${cid}:${Math.trunc(q.start)}`;
          el.classList.toggle("recd", recd.has(k));
          el.querySelector("b").innerHTML = marks(rem.has(`prog:${k}`), recd.has(k)) + esc(q.title);
        });
      };
      Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(p.title)}</div><div class="t-sub">${esc(c.name)} · ${hm(p.start)}–${hm(p.stop)}</div></div></div>`, [
        later ? { label: on ? "Reminder set: take it off" : "Remind me when it starts", icon: "bell", run: async () => {
          if (!await LiveRemind.set(c, p, !on)) return;
          if (on) rem.delete(key); else rem.add(key);
          redraw();
        } } : null,
        { label: recOn ? (later ? "Recording it: take it off" : "Recording: stop it and delete it") : later ? "Record it" : "Record it from now", icon: "rec", run: async () => {
          if (!await record(c, p, !recOn)) return;
          if (recOn) recd.delete(rkey); else recd.add(rkey);
          redraw();
        } },
        p.title && p.title !== "—" ? { label: ser ? "Recording every airing: stop the series" : "Record every airing", icon: "repeat", run: async () => {
          if (!await (ser ? stopSeries(ser) : recordSeries(c, p))) return;
          await markAll();
        } } : null,
        { label: `Watch ${c.name} now`, icon: "play", run: () => { location.hash = `#/play/${enc(c.id)}`; } },
        kidMode() ? null : { label: "Not its programmes? Pick its guide…", icon: "calendar", run: () => pickGuide(c) }]);
    };
    const box = $("#l-guide");
    box.addEventListener("hold", progMenu);
    box.addEventListener("contextmenu", progMenu);
    box.addEventListener("keydown", (e) => { if (menuKey(e)) progMenu(e); });
    for (let i = FIRST; i < shown.length; i += 40) {
      await new Promise((ok) => setTimeout(ok, 0));
      if (stale(tok)) return;
      $("#l-guide .guide")?.insertAdjacentHTML("beforeend", shown.slice(i, i + 40).map(rowOf).join(""));
    }
    if (reading) fill();   // (not waited for: the page is drawn and focused now)
    // while a guide is being read: asked again now and then, and the rows that were waiting filled in where they are
    async function fill() {
      for (let n = 0; reading && n < 15; n++) {
        await new Promise((ok) => setTimeout(ok, 8000));
        if (stale(tok)) return;
        const waiting = shown.filter((c) => !(g.programmes[c.id] || []).length);
        if (!waiting.length) return;
        let more;
        try {
          more = await guideOf(waiting);
        } catch { return; }
        if (stale(tok)) return;
        g = { ...g, programmes: { ...g.programmes, ...more.programmes } };
        reading = !!more.reading;
        for (const c of waiting) {
          const el = $(`#l-guide .g-row[data-ch="${CSS.escape(c.id)}"] .g-line`);
          if (!el || (!(g.programmes[c.id] || []).length && reading)) continue;
          const had = el.contains(document.activeElement);
          el.innerHTML = line(c);
          if (had) el.querySelector(".g-prog")?.focus({ preventScroll: true });
        }
      }
    }
  }
  // Discover (the owner's picks on the Live TV Discover page, 2026-11-07; server: api_tv_livetv_discover): programmes
  // across every list by When, Kind, Country and Language, with the channel on each card, or (Show: Channels) the channels;
  // your favourites first, then the channels you watch most, then the rest, each on now and then starting soonest.
  // A chip changes the address in place (history.replaceState) and asks again for the results only, so focus stays put.
  const WHEN = [["now", "On now"], ["soon", "Starting soon"], ["tonight", "Tonight"], ["tomorrow", "Tomorrow"]];
  function dayOf(when) {   // (this device's own evening and tomorrow: 6 pm to 3 am, and midnight to midnight)
    const t = (x) => Math.floor(x.getTime() / 1000), a = new Date(), b = new Date();
    if (when === "tonight") {
      if (a.getHours() < 3) a.setDate(a.getDate() - 1); else b.setDate(b.getDate() + 1);
      a.setHours(18, 0, 0, 0); b.setHours(3, 0, 0, 0);
      return { from: t(a), to: t(b) };
    }
    if (when === "tomorrow") { a.setDate(a.getDate() + 1); a.setHours(0, 0, 0, 0); b.setDate(b.getDate() + 2); b.setHours(0, 0, 0, 0); return { from: t(a), to: t(b) }; }
    return {};
  }
  function startsAt(t) {
    const s = t - Date.now() / 1000;
    if (s < 3600) return `in ${Math.max(1, Math.round(s / 60))} min`;
    const d = new Date(t * 1000), n = new Date();
    if (d.toDateString() === n.toDateString()) return hm(t);
    n.setDate(n.getDate() + 1);
    return d.toDateString() === n.toDateString() ? `tomorrow ${hm(t)}` : `${day(t)} ${hm(t)}`;
  }
  async function discover(tok, qs) {
    const st = {
      q: (qs.get("q") || "").trim().slice(0, 80), show: qs.get("show") === "channels" ? "channels" : "programmes",
      kind: qs.get("kind") || "", country: qs.get("country") || "", lang: qs.get("lang") || "", group: qs.get("group") || "",
    };
    st.when = qs.get("when") || (st.q ? "any" : "now");
    if (st.when === "any" && !st.q) st.when = "now";
    view.innerHTML = `${watchTabs("live")}<div id="l-disc"><h1>Discover${st.group ? `: ${esc(st.group)}` : ""}</h1>
      <div class="actions"><a class="btn" href="#/live">${svg("play")} Live</a><a class="btn ld-guide" href="#/live/guide">${svg("calendar")} See in the Guide</a></div>
      <form class="ld-search" role="search"><input type="search" name="q" placeholder="Search programmes and channels" aria-label="Search Live TV" maxlength="80" enterkeyhint="search" value="${esc(st.q)}"></form>
      <div id="ld-top"></div><div id="ld-res">${loading()}</div></div>`;
    const rem = new Set(), recd = new Set();
    api("/api/tv/reminders").then((r) => (r.items || []).forEach((x) => rem.add(x.key))).catch(() => {});
    recordings(true).then((l) => l.forEach((x) => recd.add(`${x.channel}:${Math.trunc(x.start)}`))).catch(() => {});
    let items = [], d = null, ask = 0;
    const params = (extra = {}) => {
      const o = { when: st.when, show: st.show, ...(st.q ? { q: st.q } : {}), ...(st.group ? { group: st.group } : {}) };
      for (const k of ["kind", "country", "lang"]) if (st[k]) o[k] = st[k];
      return new URLSearchParams({ ...o, ...extra });
    };
    const chip = (key, val, label, n) => `<button type="button" class="chip${st[key] === val ? " active" : ""}" data-k="${key}" data-v="${esc(val)}" aria-pressed="${st[key] === val}">${esc(label)}${n != null ? ` <span class="muted">${n}</span>` : ""}</button>`;
    const chipRow = (label, html) => `<div class="chips wrap ld-chips" role="group" aria-label="${esc(label)}">${html}</div>`;
    function top() {
      const f = d?.facets || { kinds: [], countries: [], languages: [] };
      const facet = (key, all, list) => (list.length > 1 || st[key] ? chipRow(all, chip(key, "", all) + list.map((x) => chip(key, x.id, x.name, x.n)).join("")) : "");
      $("#ld-top").innerHTML = chipRow("Show", chip("show", "programmes", "Programmes") + chip("show", "channels", "Channels"))
        + (st.show === "programmes" ? chipRow("When", (st.q ? chip("when", "any", "Any time") : "") + WHEN.map(([k, n]) => chip("when", k, n)).join("")) : "")
        + facet("kind", "Any kind", f.kinds) + facet("country", "Any country", f.countries) + facet("lang", "Any language", f.languages);
    }
    const card = (x, i) => {
      const c = x.channel, p = x.p, later = p && !x.now;
      const sub = st.show === "channels" ? (p ? `${esc(p.title)} · until ${hm(p.stop)}` : esc(c.group || ""))
        : x.now ? `${esc(c.name)} · ${Math.max(1, Math.round((p.stop - Date.now() / 1000) / 60))} min left` : `${esc(c.name)} · ${startsAt(p.start)}`;
      const marks = later ? (recd.has(`${c.id}:${Math.trunc(p.start)}`) ? svg("rec") : "") + (rem.has(`prog:${c.id}:${Math.trunc(p.start)}`) ? svg("bell") : "") : "";
      return `<a class="vcard lcard${later ? " later" : ""}" href="#/play/${enc(c.id)}" data-live="${esc(c.id)}" data-i="${i}" data-hold>
        <div class="thumb live-thumb">${c.logo && !textOnly() ? `<img loading="lazy" src="${esc(c.logo)}" alt="" data-drop>` : ""}<span class="live-name">${esc(c.name)}</span>
          ${c.number != null ? `<span class="ep-badge">${c.number}</span>` : ""}${x.now && p ? `<span class="watched" style="width:${pct(p)}%"></span>` : ""}</div>
        <div class="v-title">${marks}${esc(st.show === "channels" ? c.name : p.title)}${st.show !== "channels" && p.episode ? ` · ${esc(p.episode)}` : ""}</div><div class="v-sub">${sub}</div></a>`;
    };
    const none = () => {
      const what = st.show === "channels" ? "No channels" : st.q ? `Nothing called “${esc(st.q)}”` : `Nothing ${(WHEN.find(([k]) => k === st.when)?.[1] || "").toLowerCase()}`;
      return `<div class="empty">${what}${st.kind || st.country || st.lang ? " with these choices" : ""}${d?.reading ? ": the guide is still being read, so more may come" : ""}.</div>`;
    };
    async function results(more) {
      const n = ++ask;
      if (!more) { items = []; $("#ld-res").innerHTML = loading(); }
      let r;
      try { r = await api(`/api/tv/livetv/discover?${params({ ...dayOf(st.when), offset: items.length, limit: 60 })}`, { timeout: 60000 }); }
      catch (e) { if (!stale(tok) && n === ask) $("#ld-res").innerHTML = failed(e); return; }
      if (stale(tok) || n !== ask) return;
      d = r;
      const from = items.length;
      items = items.concat(r.items);
      if (!more) {
        top();
        const chans = r.channels?.length ? `<h2>Channels</h2>${row(r.channels)}` : "";
        $("#ld-res").innerHTML = chans + (items.length ? `${chans ? `<h2>Programmes</h2>` : ""}<div class="grid ld-grid">${items.map(card).join("")}</div>` : none());
      } else {
        $("#ld-res .ld-grid")?.insertAdjacentHTML("beforeend", items.slice(from).map((x, i) => card(x, from + i)).join(""));
      }
      $("#ld-res .ld-more")?.remove();
      if (items.length < r.total) $("#ld-res").insertAdjacentHTML("beforeend", `<div class="actions ld-more"><button type="button" class="btn">Show more <span class="muted">${r.total - items.length}</span></button></div>`);
    }
    const box = $("#l-disc");
    box.addEventListener("click", (e) => {
      const b = e.target.closest?.("#ld-top .chip[data-k]");
      if (b) {
        st[b.dataset.k] = b.dataset.v;
        if (b.dataset.k === "show") st.kind = "";   // (a channel's kind is what's on it now: a different count)
        history.replaceState(history.state, "", `#/live/discover?${params()}`);
        const k = b.dataset.k, v = b.dataset.v;
        top();   // (drawn again at once, the new one pressed and focused; the counts follow with the results)
        $(`#ld-top .chip[data-k="${k}"][data-v="${CSS.escape(v)}"]`)?.focus({ preventScroll: true });
        results(false).then(() => $(`#ld-top .chip[data-k="${k}"][data-v="${CSS.escape(v)}"]`)?.focus({ preventScroll: true }));
        return;
      }
      if (e.target.closest?.(".ld-more button")) { results(true); return; }
      const a = e.target.closest?.(".ld-grid .lcard.later");
      if (a) { e.preventDefault(); progMenu(a); }
    });
    box.querySelector(".ld-search").addEventListener("submit", (e) => {
      e.preventDefault();
      st.q = e.target.q.value.trim().slice(0, 80);
      st.when = st.q ? "any" : "now";
      history.replaceState(history.state, "", `#/live/discover?${params()}`);
      results(false);
    });
    // See in the Guide: the same group, kind and country there
    const toGuide = () => { const o = { g: st.group, kind: st.kind, country: st.country }; return `#/live/guide?${new URLSearchParams(Object.fromEntries(Object.entries(o).filter(([, v]) => v)))}`; };
    box.querySelector(".ld-guide").addEventListener("click", (e) => { e.preventDefault(); location.hash = toGuide(); });
    // a programme's menu (hold OK, right-click, long-press, the menu key; a later one's OK too): Remind me, Record it,
    // Watch the channel now, and the favourite
    function progMenu(a) {
      const x = items[+a.dataset.i];
      if (!x) return;
      const c = x.channel, p = x.p;
      if (!p) {
        Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(c.name)}</div></div></div>`, [
          { label: `Watch ${c.name} now`, icon: "play", run: () => { location.hash = `#/play/${enc(c.id)}`; } },
          { label: isFav(c.id) ? "Take it out of favourites" : "Add to favourites", icon: "star", run: () => setFav(c.id, !isFav(c.id)).catch((er) => toast(er.message)) }]);
        return;
      }
      const key = `prog:${c.id}:${Math.trunc(p.start)}`, rkey = `${c.id}:${Math.trunc(p.start)}`, on = rem.has(key), recOn = recd.has(rkey);
      const later = p.start > Date.now() / 1000;
      const redraw = () => { const el = $(`#ld-res .lcard[data-i="${a.dataset.i}"]`); if (el) el.outerHTML = card(x, +a.dataset.i); };
      Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(p.title)}</div><div class="t-sub">${esc(c.name)} · ${later ? startsAt(p.start) : `until ${hm(p.stop)}`}</div></div></div>`, [
        later ? { label: on ? "Reminder set: take it off" : "Remind me when it starts", icon: "bell", run: async () => {
          if (!await LiveRemind.set(c, p, !on)) return;
          if (on) rem.delete(key); else rem.add(key);
          redraw();
        } } : null,
        { label: recOn ? (later ? "Recording it: take it off" : "Recording: stop it and delete it") : later ? "Record it" : "Record it from now", icon: "rec", run: async () => {
          if (!await record(c, p, !recOn)) return;
          if (recOn) recd.delete(rkey); else recd.add(rkey);
          redraw();
        } },
        { label: `Watch ${c.name} now`, icon: "play", run: () => { location.hash = `#/play/${enc(c.id)}`; } },
        { label: isFav(c.id) ? "Take it out of favourites" : "Add to favourites", icon: "star", run: () => setFav(c.id, !isFav(c.id)).catch((er) => toast(er.message)) }]);
    }
    const held = (e) => { const a = e.target.closest?.(".ld-grid .lcard[data-i]"); if (a) { e.preventDefault(); progMenu(a); } };
    box.addEventListener("hold", held);
    box.addEventListener("contextmenu", held);
    box.addEventListener("keydown", (e) => { if (menuKey(e)) held(e); });
    load().catch(() => null);   // (the favourites, for the menu)
    await results(false);
  }
  // a channel's playing page: what's on now and next, favourite, the Guide, the last channel, the others in its group
  async function renderPlay(tok, id, qs = new URLSearchParams()) {
    view.innerHTML = `<div class="watch addon-watch alone"><div class="w-main"><div id="stage-slot" class="stage-slot"></div><div id="w-info">${loading()}</div></div></div>`;
    Player.place();
    await load().catch(() => null);
    if (stale(tok)) return;
    const c = known(id);
    // casting: it plays on the screen; a Chromecast can't, so here, as a film does (it was an error page with no way to
    // play it: the audit's change 12)
    if (Cast.screen && !tvMode && qs.get("here") !== "1") {
      if (Cast.screen.chromecast) playNote("A Chromecast can't play Live TV: playing it here");
      else {
        $("#w-info").innerHTML = loading(`Sending to ${Cast.screen.name}…`);
        try { await castTo(Cast.screen, { type: "livetv", id, name: c.name || "", title: c.name || "" }, 0); if (!stale(tok)) location.replace(`#/remote/${enc(Cast.screen.id)}`); }
        catch (e) { if (!stale(tok)) $("#w-info").innerHTML = failed(e); }
        return;
      }
    }
    try { await Player.openChannel(id, c); }
    catch (e) { if (!stale(tok)) $("#w-info").innerHTML = failed(e); return; }
    if (stale(tok)) return;
    draw(id);
  }
  function draw(id) {
    const box = $("#w-info"); if (!box) return;
    const v = Player.current?.id === id ? Player.current : null, c = { ...known(id), ...(v ? { now: v.now, next: v.next } : {}) };
    const fav = isFav(id), l = last(id);
    const same = (list?.channels || []).filter((x) => x.group === c.group && x.id !== id).slice(0, 30);
    box.innerHTML = `<h1 class="w-title">${c.number != null ? `<span class="muted">${c.number}</span> ` : ""}${esc(c.name || "")}</h1>
      <div class="live-now">${onNow(c)}</div>
      <div class="actions"><button class="btn" id="l-fav" aria-pressed="${fav}">${svg("star")} ${fav ? "A favourite" : "Favourite"}</button>
        <a class="btn" href="#/live/guide">${svg("calendar")} Guide</a>
        ${l ? `<button class="btn" id="l-last">${svg("prevch")} ${esc(l.name)}</button>` : ""}
        <button class="btn" id="l-down" aria-label="Channel down">▼</button><button class="btn" id="l-up" aria-label="Channel up">▲</button></div>
      ${same.length ? `<h2>More in ${esc(c.group || "this list")}</h2>${row(same)}` : ""}`;
    $("#l-fav").onclick = async () => { try { await setFav(id, !isFav(id)); draw(id); } catch (e) { toast(e.message); } };
    $("#l-last")?.addEventListener("click", back);
    $("#l-up").onclick = () => step(1);
    $("#l-down").onclick = () => step(-1);
  }
  function onNow(c) {
    const p = (x, word) => x ? `<p><b>${word}</b> ${esc(x.title)}${x.sub ? ` · ${esc(x.sub)}` : ""}${x.episode ? ` · ${esc(x.episode)}` : ""}
      <span class="muted small">${hm(x.start)}–${hm(x.stop)}${x.rating ? ` · ${esc(x.rating)}` : ""}</span></p>` : "";
    return p(c.now, "Now") + p(c.next, "Next") || '<p class="muted">No guide for this channel.</p>';
  }
  async function around(id) {
    const d = await load();
    const me = d.channels.find((c) => c.id === id);
    const favs = d.favourites.map((f) => d.channels.find((c) => c.id === f)).filter(Boolean);
    const same = d.channels.filter((c) => me && c.group === me.group);
    return [...favs, ...same, ...d.channels].filter((c, i, a) => a.findIndex((y) => y.id === c.id) === i).slice(0, 60);
  }
  // a keyboard (and a remote's Channel keys where the browser sees them) while a channel plays
  document.addEventListener("keydown", (e) => {
    if (!playing() || e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select, [contenteditable]") || Menu.isOpen()) return;
    const k = e.key;
    if (k === "PageUp" || k === "ChannelUp") step(1);
    else if (k === "PageDown" || k === "ChannelDown") step(-1);
    else if (/^[0-9]$/.test(k)) digit(k);
    else if (k === "Enter" && typing()) jump();
    else return;
    e.preventDefault();
  });
  return { on, note, render, guide, discover, guideLand, renderPlay, known, tuned, step, last, back, isFav, setFav, around, row, onNow, hm, digit, jump, typing,
    recordings, record, renderRecordings, renderRecording };
})();

// Movies or Shows (kind "movie" | "series"): this profile's own addon's rows of that kind, where you stopped, suggestions,
// and (shows) new episodes of the shows you follow
async function renderMovies(tok, kind = "movie") {
  const shows = kind === "series", word = shows ? "shows" : "movies";
  view.innerHTML = `${watchTabs(shows ? "shows" : "movies")}
    <form class="search-box" id="m-search" role="search"><span class="ts-icon">${svg("search")}</span><input name="q" placeholder="Search movies and shows" autocomplete="off"></form>
    <div id="m-rows">${loading()}</div>`;
  $("#m-search").onsubmit = (e) => { e.preventDefault(); const q = new FormData(e.target).get("q").trim(); if (q) location.hash = `#/movies/search?q=${enc(q)}`; };
  let st;
  try { st = await api("/api/tv/addon"); } catch (e) { if (!stale(tok)) $("#m-rows").innerHTML = failed(e); return; }
  if (stale(tok)) return;
  Live.note(st.live);
  if (!(st.any ?? st.configured)) {   // (any: its own addon, or an added one it has on; Live TV alone: the Live tab)
    if (st.live) { location.replace("#/live"); return; }
    $("#m-rows").innerHTML = addonMissing(); return;
  }
  try {
    const fyP = api("/api/tv/addon/foryou", { timeout: 60000 }).catch(() => null);
    const neP = shows ? api("/api/tv/addon/new-episodes", { timeout: 60000 }).catch(() => null) : Promise.resolve(null);
    const libP = api("/api/tv/addon/library").catch(() => null);
    const h = await api("/api/tv/addon/home", { timeout: 60000 });
    if (stale(tok)) return;
    const [fy, ne, lib] = await Promise.all([fyP, neP, libP]);
    if (stale(tok)) return;
    Positions.merge(h.continue);
    const mine = (x) => (x.kind === "series") === shows;
    const cont = h.continue.filter(mine), picks = (fy?.items || []).filter(mine);
    Titles.prefetch(cont.slice(0, 3).map((x) => Titles.parse(x.id)));   // (Continue watching: the first ones ready to play)
    const libRow = (lib?.items || []).filter((x) => x.kind === kind && x.status !== "watched").sort((x, y) => ((y.status === "watching") - (x.status === "watching")) || y.updated - x.updated);   // (watching first)
    const rows = arrangeRows(h.rows.filter((r) => shows ? ["series", "anime"].includes(r.catalog.type) : !["series", "anime"].includes(r.catalog.type)));
    $("#m-search").insertAdjacentHTML("afterend", `<div class="actions">${h.discover ? `<a class="btn" href="#/movies/discover?type=${kind}">${svg("search")} Discover ${word}</a>` : ""}
      ${picks.length ? `<a class="btn" href="#/movies/foryou">${svg("spark")} For you</a>` : ""}
      ${shows ? `<a class="btn" href="#/movies/follows">${svg("bell")} Shows you follow</a>` : ""}</div>
      ${h.discover ? "" : `<p class="muted small d-nokey">Discover (by genre, streaming service, age rating, language and more) needs a free TMDB key on the server:
        ${state.me?.is_admin ? `<a href="#/admin">Profiles &amp; server</a> → Server settings → Discover and For you: TMDB (from themoviedb.org → Settings → API)` : "ask whoever runs this Encore to add one"}.
        The rows below come from your addon.</p>`}`);
    const soon = ne?.soon?.length ? `<h2>Coming soon</h2><div class="soon">${ne.soon.slice(0, 12).map((e) =>
      `<div class="soon-row"><b>${esc(e.released)}</b> <span>${esc(e.name)} · S${e.season} E${e.episode}${e.episode_name ? ` · ${esc(e.episode_name)}` : ""}</span></div>`).join("")}</div>` : "";
    $("#m-rows").innerHTML = (cont.length ? `<h2>Continue watching</h2>${grid(cont, { shelf: true })}` : "") +
      (ne?.new?.length ? `<div class="shelf-head"><h2>New episodes</h2><a class="chip small" href="#/movies/follows">Shows you follow</a></div>${grid(ne.new, { shelf: true })}` : "") +
      (libRow.length ? `<div class="shelf-head"><h2>Your list</h2><a class="chip small" href="#/movies/library?kind=${kind}">See all</a></div><div class="grid posters row">${libRow.slice(0, 20).map(Library.card).join("")}</div>` : "") +
      (picks.length ? `<div class="shelf-head"><h2>For you</h2><a class="chip small" href="#/movies/foryou">See all</a></div>${posterRow(picks.slice(0, 20))}` : "") +
      (shows && fy?.anime?.length ? `<h2>Anime for you</h2>${posterRow(fy.anime)}` : "") + soon +
      (rows.map((r) => `<div class="shelf-head"><h2>${esc(r.catalog.name || r.catalog.id)}${r.catalog.from ? ` <span class="muted small">· ${esc(r.catalog.from)}</span>` : ""}</h2><a class="chip small" href="#/movies/catalog/${enc(r.catalog.type)}/${enc(r.catalog.id)}">See all</a></div>${posterRow(r.items)}`).join("")
       || `<div class="empty">Your addon has no ${word} catalogs to show. Add catalogs to it (in AIOStreams: Addons → Catalogs), or search.</div>`);
  } catch (e) { if (!stale(tok)) $("#m-rows").innerHTML = failed(e); }
}

async function renderMoviesSearch(tok, q, cast) {
  view.innerHTML = `<h1>Movies &amp; shows</h1>
    <form class="search-box" id="m-search" role="search"><span class="ts-icon">${svg("search")}</span><input name="q" value="${esc(q)}" placeholder="Search movies and shows" autocomplete="off"></form>
    ${cast ? `<p class="muted small d-nokey">What your addon finds for ${esc(q)} (some of its catalogs know people, some don't). A TMDB key on the server gives each cast member a page with
      their photo, who they are and everything they're in${state.me?.is_admin ? ': <a href="#/admin">Profiles &amp; server</a> → Server settings' : ""}.</p>` : ""}
    <div id="m-rows">${loading()}</div>`;
  $("#m-search").onsubmit = (e) => { e.preventDefault(); const v = new FormData(e.target).get("q").trim(); if (v) location.hash = `#/movies/search?q=${enc(v)}`; };
  return titleResults(tok, q, $("#m-rows"));
}
// a movies & shows search's results (the Watch tab's, and the Search page's)
async function titleResults(tok, q, box) {
  try {
    const r = await api(`/api/tv/addon/search?q=${enc(q)}`, { timeout: 60000 });
    if (stale(tok)) return;
    // (some of the addon's searches didn't answer, or not in time: say so, with Try again, rather than "nothing found")
    const late = r.missed ? `<div class="note">${r.missed === r.catalogs ? "Your addon didn't answer in time" : `${r.missed} of your addon's ${r.catalogs} searches didn't answer in time`}.
      <button class="btn small" data-retry>Try again</button></div>` : "";
    box.innerHTML = r.rows.length ? late + r.rows.map((x) => `<h2>${esc(catalogName(x.catalog))}</h2>${posterRow(x.items)}`).join("")
      : late || `<div class="empty">Nothing found for “${esc(q)}”.</div>`;
  } catch (e) { if (!stale(tok)) box.innerHTML = failed(e); }
}

async function renderAddonCatalog(tok, type, id, genre) {
  view.innerHTML = loading();
  let skip = 0, items = [];
  const more = async () => {
    const r = await api(`/api/tv/addon/catalog/${enc(type)}/${enc(id)}?skip=${skip}${genre ? `&genre=${enc(genre)}` : ""}`, { timeout: 60000 });
    items = items.concat(r.items); skip += r.items.length;
    return r;
  };
  try {
    const r = await more();
    if (stale(tok)) return;
    const genres = r.catalog.genres || [];
    view.innerHTML = `<h1>${esc(catalogName(r.catalog))}</h1>
      ${genres.length ? `<div class="chips">${["", ...genres].map((g) => `<a class="chip ${g === (r.genre || "") ? "active" : ""}" href="#/movies/catalog/${enc(type)}/${enc(id)}${g ? `?genre=${enc(g)}` : ""}">${esc(g || "All")}</a>`).join("")}</div>` : ""}
      <div id="c-grid">${items.length ? `<div class="grid posters">${items.map(tcard).join("")}</div>` : '<div class="empty">Nothing here.</div>'}</div>
      <div class="more-row" id="c-more" ${r.more ? "" : "hidden"}><button class="btn">More</button></div>`;
    moreButton($("#c-more button"), async () => {
      const x = await more();
      if (stale(tok)) return;
      $("#c-grid").innerHTML = `<div class="grid posters">${items.map(tcard).join("")}</div>`; $("#c-more").hidden = !x.more;
    }, $("#c-grid"));
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// a movie's or a show's page: details, Play (your addon's best version) or pick one, and a show's episodes by season
async function renderTitle(tok, kind, id, season) {
  holdView();
  let t;
  try { t = await api(`/api/tv/addon/meta/${enc(kind)}/${enc(id)}`, { timeout: 60000 }); } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); return; }
  if (stale(tok)) return;
  // an anime (known by its AniList id): one page for it, the Anime tab's (its list status, Sub/Dub, airing), never two
  if (t.anilist && Features.has("tv_anime")) { location.replace(`#/anime/${t.anilist}`); return; }
  await Positions.load().catch(() => {});
  if (stale(tok)) return;
  const seasons = [...new Set(t.episodes.map((e) => e.season))];
  const pos = (k) => Positions.get(k);
  // a show: the episode its Resume / Play starts (the server's: the one left partway most lately, else the one after the last
  // you finished; else one left partway on this device; else the first), and the season you're in: that episode's
  const lastEp = t.episodes.find((e) => pos(Titles.key(kind, e.id)) > 0);
  const nextEp = t.episodes.find((e) => e.id === t.resume?.id) || lastEp || t.episodes.find((e) => e.season > 0) || t.episodes[0];
  const nextAt = nextEp ? pos(Titles.key(kind, nextEp.id)) || (t.resume?.id === nextEp.id ? t.resume.pos : 0) : 0;
  const here = t.resume ? nextEp : lastEp;
  const sn = season != null && seasons.includes(season) ? season : here ? here.season : seasons.find((x) => x > 0) ?? seasons[0];
  const show = (e) => e ? { title: `${t.name} · S${e.season} E${e.episode}${e.name ? ` · ${e.name}` : ""}`, name: t.name, show: t.id, season: e.season,
    episode: e.episode, episode_name: e.name, poster: t.poster, thumb: e.thumb || t.background || t.poster, back: `#/title/${enc(kind)}/${enc(t.id)}` }
    : { title: t.name, name: t.name, poster: t.poster, thumb: t.background || t.poster, back: `#/title/${enc(kind)}/${enc(t.id)}` };
  const movie = !t.episodes.length;
  const resumeAt = movie ? pos(Titles.key(kind, t.id)) : 0;
  // Remind me: its next episode coming out (a show you don't follow: following tells you anyway)
  const nowIso = new Date().toISOString();
  const soonEp = movie || t.following ? null : t.episodes.filter((e) => e.season > 0 && e.released && e.released > nowIso).sort((x, y) => (x.released < y.released ? -1 : 1))[0];
  const episodesOf = (n) => t.episodes.filter((e) => e.season === n).map((e) => {
    const at = pos(Titles.key(kind, e.id));
    return `<button class="episode" data-ep="${esc(e.id)}" data-hold><img loading="lazy" src="${img(e.thumb || t.background || t.poster, 544)}" alt="">
      <span class="ep-text"><b>${e.episode}. ${esc(e.name || `Episode ${e.episode}`)}</b><span class="muted small">${esc(e.released ? e.released.slice(0, 10) : "")}${at ? ` · stopped at ${fmtTime(at)}` : ""}</span>
      <span class="small">${esc(e.overview)}</span></span></button>`;
  }).join("");
  view.innerHTML = `<div class="title-page">
    ${t.background ? `<div class="t-backdrop" style="background-image:url('${esc(img(t.background, 1080))}')"></div>` : ""}
    <div class="t-top"><img class="t-poster" src="${img(t.poster, 544)}" alt="">
      <div class="t-info"><h1>${esc(t.name)}</h1>
        <div class="muted">${esc([t.year, t.runtime, t.genres.join(", "), t.rating ? `★ ${t.rating}` : ""].filter(Boolean).join(" · "))}</div>
        <p>${esc(t.description)}</p>
        ${t.cast.length ? `<p class="muted small" id="t-names">${esc(t.cast.join(", "))}</p>` : ""}
        <div class="actions">
          ${movie ? `<button class="btn accent" id="t-play">${svg("play")} ${resumeAt ? `Resume from ${fmtTime(resumeAt)}` : "Play"}</button>
            <button class="btn" id="t-versions">Versions…</button>`
            : nextEp ? `<button class="btn accent" id="t-play" data-hold>${svg("play")} ${nextAt ? "Resume" : "Play"} S${nextEp.season} E${nextEp.episode}</button>` : ""}
          <button class="btn" id="t-lib" aria-haspopup="menu">${Library.button(t.library)}</button>
          ${Kids.allowButton()}
          ${movie ? "" : `<button class="btn" id="t-follow" aria-pressed="${!!t.following}">${svg(t.following ? "check" : "bell")} ${t.following ? "Following" : "Follow"}</button>`}
          ${soonEp ? Remind.button("t-remind") : ""}
          ${t.trailer ? `<a class="btn" href="#/watch/${enc(t.trailer)}">Trailer</a>` : ""}
        </div>
        <div id="t-cast" class="t-cast"></div></div></div>
    ${movie ? '<div id="t-collection"></div>' : ""}
    ${movie ? "" : `<div class="chips" id="t-seasons">${seasons.map((x) => `<a class="chip ${x === sn ? "active" : ""}" data-season="${x}" href="#/title/${enc(kind)}/${enc(t.id)}?s=${x}">${x === 0 ? "Specials" : `Season ${x}`}</a>`).join("")}</div>
      <p class="muted small ep-tip">${tvMode ? "OK plays an episode; hold OK for its versions." : Desk.on ? "Click an episode to play it; right-click it (or its ⋮) for other versions."
        : "Tap an episode to play it; long-press it for other versions."}</p>
      <div class="episodes">${episodesOf(sn)}</div>`}
    <div id="t-similar"></div>
  </div>`;
  // another season: just its episodes, here (no reload); the address keeps it for Back and a reload
  $("#t-seasons")?.addEventListener("click", (e) => {
    const a = e.target.closest("[data-season]"); if (!a) return;
    e.preventDefault();
    $$("#t-seasons .chip").forEach((c) => c.classList.toggle("active", c === a));
    view.querySelector(".episodes").innerHTML = episodesOf(+a.dataset.season);
    history.replaceState(history.state, "", a.getAttribute("href"));
  });
  castRow(tok, kind, t);
  if (movie) collectionRow(tok, kind, t);
  similarRow(tok, kind, t);
  // its versions, got ready while you look: the movie, or the episode you'd play next
  Titles.prefetch([movie ? { kind, item: t.id } : nextEp && { kind, item: nextEp.id }]);
  Kids.wireAllow(`${kind}:${t.id}`, t.name);
  $("#t-lib").onclick = () => Library.menu({ kind, id: t.id, name: t.name, poster: t.poster, year: t.year }, t.library, (st) => {
    t.library = st; $("#t-lib").innerHTML = Library.button(st);
  });
  if (movie) {
    $("#t-play").onclick = () => Titles.play(kind, t.id, show(null), Titles.lastVersion(kind, t.id));
    $("#t-versions").onclick = () => Titles.pick(kind, t.id, show(null));
  }
  // a show: OK (a click, a tap) plays an episode, in the version picked for it last or the one most like the last episode's,
  // else the best; hold OK (long-press, right-click, its ⋮) for its versions (the UI audit's Q7, the owner's pick 2026-11-06)
  const playEp = (ep) => Titles.play(kind, ep.id, show(ep), Titles.lastVersion(kind, ep.id) || undefined);
  const epMenu = (ep) => Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(t.name)}</div><div class="t-sub">S${ep.season} E${ep.episode}${ep.name ? ` · ${esc(ep.name)}` : ""}</div></div></div>`, [
    { label: "Play", icon: "play", run: () => playEp(ep) },
    { label: "Other versions…", icon: "plList", run: () => Titles.pick(kind, ep.id, show(ep)) }]);
  if (!movie && nextEp) {
    const b = $("#t-play");
    b.onclick = () => playEp(nextEp);
    b.addEventListener("hold", () => Titles.pick(kind, nextEp.id, show(nextEp)));
    b.addEventListener("contextmenu", (e) => { e.preventDefault(); epMenu(nextEp); });
    b.addEventListener("keydown", (e) => { if (menuKey(e)) { e.preventDefault(); epMenu(nextEp); } });
  }
  if (soonEp) {
    const r = soonEp.released, timed = !/T00:00:00(\.0+)?Z$/.test(r) && r.length > 10;
    Remind.wire($("#t-remind"), { kind: "series", show: t.id, season: soonEp.season, episode: soonEp.episode }, `series:${t.id}:${soonEp.season}:${soonEp.episode}`,
      `S${soonEp.season} E${soonEp.episode} · ${comingWhen({ at: Date.parse(r) / 1000, timed, day: r.slice(0, 10) })}`);
  }
  $("#t-follow")?.addEventListener("click", async (e) => {
    const b = e.currentTarget, on = b.getAttribute("aria-pressed") !== "true";
    try {
      await api("/api/tv/addon/follow", { method: "POST", body: { id: t.id, name: t.name, poster: t.poster, on } });
      b.setAttribute("aria-pressed", String(on)); b.innerHTML = `${svg(on ? "check" : "bell")} ${on ? "Following" : "Follow"}`;
      toast(on ? "New episodes will show under Watch → Shows" : "Not following it any more");
    } catch (er) { toast(er.message); }
  });
  const epOf = (e) => { const b = e.target.closest?.("[data-ep]"); return b && t.episodes.find((x) => x.id === b.dataset.ep); };
  const eps = view.querySelector(".episodes");
  eps?.addEventListener("click", (e) => { const ep = epOf(e); if (ep) playEp(ep); });
  eps?.addEventListener("hold", (e) => { const ep = epOf(e); if (ep) Titles.pick(kind, ep.id, show(ep)); });   // (hold OK: straight to its versions)
  eps?.addEventListener("contextmenu", (e) => { const ep = epOf(e); if (ep) { e.preventDefault(); epMenu(ep); } });   // (right-click, its ⋮, a long-press)
  eps?.addEventListener("keydown", (e) => { const ep = menuKey(e) && epOf(e); if (ep) { e.preventDefault(); epMenu(ep); } });
}

// Discover (TMDB): movies, shows or anime by genres (with, without; all or any), years, rating, age rating, language, length,
// the streaming services they're on, and for shows whether they're still running and where they first aired; leaving out what
// this profile watched. Each filter is a row of chips, toggled with OK; a line says what's on, Clear takes them all off. The
// filters live in the address (#/movies/discover?type=series&genres=18,35&services=8…), so Back and a reload keep them; a change
// rewrites the address in place (no new page: the remote's place stays) and the results follow a moment later
async function renderDiscover(tok, qs) {
  const list = (k) => (qs.get(k) || "").split(",").filter(Boolean);
  const f = { type: qs.get("type") || "movie", sort: qs.get("sort") || "popular", genres: [...new Set([...list("genres"), ...list("genre")])],
    without: list("without"), match: qs.get("match") === "any" ? "any" : "all", from: qs.get("from") || "", to: qs.get("to") || "",
    rating: qs.get("rating") || "", cert: qs.get("cert") || "", lang: qs.get("lang") || "", runtime: qs.get("runtime") || "",
    status: qs.get("status") || "", network: qs.get("network") || "", services: list("services"), unseen: qs.get("unseen") === "1" };
  view.innerHTML = `<h1>Discover</h1><div id="d-filters">${loading()}</div><div id="d-grid"></div><div class="more-row" id="d-more" hidden><button class="btn">More</button></div>`;
  let o;
  try { o = await api(`/api/tv/addon/discover/options?type=${enc(f.type)}`); } catch (e) { if (!stale(tok)) $("#d-filters").innerHTML = failed(e); return; }
  if (stale(tok)) return;
  const query = (n, extra = {}) => {
    const q = new URLSearchParams({ type: n.type });
    for (const k of ["sort", "from", "to", "rating", "cert", "lang", "runtime", "status", "network"]) if (n[k] && !(k === "sort" && n[k] === "popular")) q.set(k, n[k]);
    for (const k of ["genres", "without", "services"]) if (n[k].length) q.set(k, n[k].join(","));
    if (n.match === "any" && n.genres.length > 1) q.set("match", "any");
    if (n.unseen) q.set("unseen", "1");
    for (const [k, v] of Object.entries(extra)) q.set(k, v);
    return q;
  };
  const year = new Date().getFullYear();
  const decades = [2020, 2010, 2000, 1990, 1980, 1970, 1960, 1950];
  const names = (all) => Object.fromEntries((all || []).map((x) => [String(x.id), x.name]));
  const G = names(o.genres), S = names(o.services), N = names(o.networks), L = names(o.languages), R = names(o.runtimes);
  const sortName = names(o.sorts), typeName = names(o.types), statusName = names(o.statuses);
  const mine = (o.my_services || []).map(String);
  const chip = (fk, v, label, extra = "") => `<button class="chip${extra}" data-f="${fk}" data-v="${esc(String(v))}">${label}</button>`;
  const row = (id, label, body, note = "") => `<div class="d-f" id="${id}"><span class="d-lab">${label}</span><div class="chips wrap">${body}</div>${note}</div>`;
  const radio = (fk, opts) => chip(fk, "", "Any") + opts.map(([v, n]) => chip(fk, v, esc(n))).join("");
  let open = true;
  try { open = localStorage.getItem("tv.discover.open") !== "0"; } catch {}
  // a TV: one row of cards, one per filter, saying what's set (OK: that filter's choices, big); the results right under
  // it. The rows below stay (hidden) and do the work: a card's choices are a copy of its row in the Menu
  const tv = document.body.dataset.layout === "tv";
  if (tv) open = false;
  $("#d-filters").innerHTML = `<div class="chips" id="d-types">${o.types.map((t) => `<button class="chip ${t.id === f.type ? "active" : ""}" data-type="${t.id}">${esc(t.name)}</button>`).join("")}</div>
    ${tv ? '<div class="chips d-cards" id="d-cards"></div>' : ""}
    <div class="d-sum"><span id="d-summary"></span><span class="d-sum-btns" ${tv ? "hidden" : ""}><button class="btn small" id="d-toggle" aria-expanded="${open}"></button>
      <button class="btn small" id="d-clear">Clear</button></span></div>
    <div id="d-panel" ${open ? "" : "hidden"}>
      ${row("d-sorts", "Sort", o.sorts.map((x) => chip("sort", x.id, esc(x.name))).join(""))}
      ${row("d-genres", "Genres", o.genres.map((g) => chip("genre", g.id, `<span class="d-mark" aria-hidden="true"></span>${esc(g.name)}`)).join(""),
        `<div class="chips d-match">${o.match.length > 1 ? `<span class="muted small d-has">Has</span>${chip("match", "all", "All of them")}${chip("match", "any", "Any of them")}` : ""}
          <span class="muted small">OK once: with it · twice: without it · again: off</span></div>`)}
      ${row("d-years", "Years", chip("decade", "", "Any") + decades.map((d) => chip("decade", d, `${d}s`)).join(""))}
      ${row("d-ratings", "Rating", o.ratings.map((r) => chip("rating", r || "", r ? `${r}+` : "Any")).join(""))}
      ${o.certs.length ? row("d-certs", `Age rating (${esc(o.region)})`, chip("cert", "", "Any") + o.certs.map((c) => chip("cert", c, `Up to ${esc(c)}`)).join("")) : ""}
      ${o.languages.length ? row("d-langs", "Language", radio("lang", o.languages.map((x) => [x.id, x.name]))) : ""}
      ${row("d-runtimes", tmdbTv(f.type) ? "Episode length" : "Length", radio("runtime", o.runtimes.map((x) => [x.id, x.name])))}
      ${o.statuses.length ? row("d-statuses", "Status", radio("status", o.statuses.map((x) => [x.id, x.name]))) : ""}
      ${o.networks.length ? row("d-networks", "First aired on", radio("network", o.networks.map((x) => [x.id, x.name]))) : ""}
      <div class="d-f" id="d-svcs"><span class="d-lab">On (${esc(o.region)})</span><div class="chips wrap">
        ${mine.length ? `<button class="chip" data-mine>My services</button>` : ""}
        ${o.services.slice(0, 24).map((x) => `<button class="chip svc" data-svc="${x.id}">${x.logo ? `<img src="${img(x.logo, 60)}" alt="">` : ""}${esc(x.name)}</button>`).join("")}</div></div>
      ${row("d-more-f", "Also", chip("unseen", "1", "Hide what I've watched"))}
    </div>`;
  const genreState = (id) => f.genres.includes(id) ? "on" : f.without.includes(id) ? "not" : "";
  const inYears = (d) => (!f.from || d + 9 >= +f.from) && (!f.to || d <= +f.to) && (f.from || f.to);
  const yearsText = () => f.from && f.to ? (f.from === f.to ? f.from : `${f.from}–${f.to}`) : f.from ? `since ${f.from}` : f.to ? `up to ${f.to}` : "";
  const andOr = (arr, word) => arr.length < 2 ? arr.join("") : `${arr.slice(0, -1).join(", ")} ${word} ${arr[arr.length - 1]}`;
  const count = () => [f.genres.length || f.without.length, f.from || f.to, f.rating, f.cert, f.lang, f.runtime, f.status, f.network, f.services.length, f.unseen]
    .filter(Boolean).length;
  const summary = () => {
    const what = `${sortName[f.sort] || "Popular"} · ${(typeName[f.type] || "").toLowerCase()}`;
    const parts = [];
    if (f.genres.length) parts.push(andOr(f.genres.map((x) => G[x] || x), f.match === "any" ? "or" : "and"));
    if (f.without.length) parts.push(`not ${andOr(f.without.map((x) => G[x] || x), "or")}`);
    if (yearsText()) parts.push(yearsText());
    if (f.rating) parts.push(`${f.rating}+ rating`);
    if (f.cert) parts.push(`up to ${f.cert}`);
    if (f.lang) parts.push(`in ${L[f.lang] || f.lang}`);
    if (f.runtime) parts.push((R[f.runtime] || "").toLowerCase());
    if (f.status) parts.push((statusName[f.status] || "").toLowerCase());
    if (f.network) parts.push(`first aired on ${N[f.network] || f.network}`);
    if (f.services.length) parts.push(`on ${andOr(f.services.map((x) => S[x] || x), "or")}`);
    if (f.unseen) parts.push("not ones you've watched");
    return parts.length ? `${what}: ${parts.join(" · ")}` : `${what}, everything`;
  };
  const paint = () => {
    for (const b of $$("#d-panel [data-f], #d-pick [data-f]")) {
      const k = b.dataset.f, v = b.dataset.v;
      let on;
      if (k === "genre") {
        const st = genreState(v);
        b.classList.toggle("active", st === "on"); b.classList.toggle("not", st === "not");
        b.setAttribute("aria-pressed", st === "on" ? "true" : st === "not" ? "mixed" : "false");
        b.setAttribute("aria-label", `${G[v]}${st === "on" ? ", with it" : st === "not" ? ", without it" : ""}`);
        b.querySelector(".d-mark").textContent = st === "on" ? "✓ " : st === "not" ? "✕ " : "";
        continue;
      }
      if (k === "decade") on = v ? !!inYears(+v) : !f.from && !f.to;
      else if (k === "unseen") on = f.unseen;
      else on = String(f[k] || "") === v || (k === "sort" && !f[k] && v === "popular");
      b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on));
    }
    for (const b of $$("#d-svcs [data-svc], #d-pick [data-svc]")) { const on = f.services.includes(b.dataset.svc); b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on)); }
    for (const m of $$("#d-svcs [data-mine], #d-pick [data-mine]")) {
      const on = f.services.length === mine.length && mine.every((x) => f.services.includes(x)); m.classList.toggle("active", on); m.setAttribute("aria-pressed", String(on));
    }
    $$(":is(#d-genres, #d-pick) .d-match :is([data-f=match], .d-has)").forEach((b) => { b.hidden = f.genres.length < 2; });
    if (tv) drawCards();
    $("#d-summary").textContent = summary();
    const n = count();
    $("#d-toggle").textContent = `${$("#d-panel").hidden ? "Show filters" : "Hide filters"}${n ? ` (${n} on)` : ""}`;
    $("#d-toggle").setAttribute("aria-expanded", String(!$("#d-panel").hidden));
    $("#d-clear").disabled = !n && f.sort === "popular";
  };
  const change = (patch) => {
    Object.assign(f, patch);
    // (while a card's choices are open, the Menu's own history entry is on top: the address changes once it's gone,
    // or Back would go to the address before, with the filters as they were)
    if (!(Menu.isOpen() && $("#d-pick"))) history.replaceState(history.state, "", `#/movies/discover?${query(f)}`);
    paint();
    clearTimeout(timer); timer = setTimeout(() => { if (!stale(tok)) reload(); }, 350);
  };
  $("#d-types").onclick = (e) => {
    const b = e.target.closest("[data-type]"); if (!b || b.dataset.type === f.type) return;
    const n = { ...f, type: b.dataset.type, genres: [], without: [], match: "all", network: "", status: "" };
    if (tmdbTv(n.type) || n.type === "animemovie") n.cert = "";   // (age ratings: films; anime: always Japanese)
    if (n.type.startsWith("anime")) n.lang = "";
    if (tmdbTv(n.type) !== tmdbTv(f.type)) n.runtime = "";     // (a film's length, or an episode's)
    location.hash = `#/movies/discover?${query(n)}`;
  };
  const onPick = (e) => {
    if (e.target.closest("[data-mine]")) return change({ services: mine.slice() });
    const s = e.target.closest("[data-svc]");
    if (s) { const id = s.dataset.svc; return change({ services: f.services.includes(id) ? f.services.filter((x) => x !== id) : [...f.services, id] }); }
    const b = e.target.closest("[data-f]"); if (!b) return;
    const k = b.dataset.f, v = b.dataset.v;
    if (k === "genre") {   // off → with it → without it → off
      const st = genreState(v), gs = f.genres.filter((x) => x !== v), ws = f.without.filter((x) => x !== v);
      return change(st === "" ? { genres: [...gs, v], without: ws } : st === "on" ? { genres: gs, without: [...ws, v] } : { genres: gs, without: ws });
    }
    if (k === "decade") {
      if (!v) return change({ from: "", to: "" });
      const d = +v, end = (x) => (x + 9 >= year ? "" : String(x + 9));
      const lo = f.from ? +f.from : null, hi = f.to ? +f.to : (f.from ? year : null);
      if (lo === null && hi === null) return change({ from: String(d), to: end(d) });
      if (lo !== null && Math.floor(lo / 10) * 10 === d && (hi === null || hi <= d + 9)) return change({ from: "", to: "" });   // that decade alone: off
      if (lo !== null && d < lo) return change({ from: String(d) });                                                          // earlier: the years reach back to it
      if (hi !== null && d > hi) return change({ to: end(d) });                                                               // later: forward
      return change({ from: String(d), to: end(d) });                                                                         // inside: just that decade
    }
    if (k === "unseen") return change({ unseen: !f.unseen });
    if (k === "sort") return change({ sort: v || "popular" });
    if (k === "match") return change({ match: v });
    change({ [k]: String(f[k] || "") === v ? "" : v });   // (OK on the one that's on: Any again)
  };
  $("#d-panel").onclick = onPick;
  // the TV's cards: [row id, name, what's set now]
  const cardList = () => [
    ["d-sorts", "Sort", sortName[f.sort] || "Popular"],
    ["d-genres", "Genres", [f.genres.length ? andOr(f.genres.map((x) => G[x] || x), f.match === "any" ? "or" : "and") : "",
      f.without.length ? `not ${andOr(f.without.map((x) => G[x] || x), "or")}` : ""].filter(Boolean).join(", ") || "Any"],
    ["d-years", "Years", yearsText() || "Any"],
    ["d-ratings", "Rating", f.rating ? `${f.rating}+` : "Any"],
    ["d-certs", "Age rating", f.cert ? `Up to ${f.cert}` : "Any"],
    ["d-langs", "Language", f.lang ? L[f.lang] || f.lang : "Any"],
    ["d-runtimes", tmdbTv(f.type) ? "Episode length" : "Length", f.runtime ? R[f.runtime] || f.runtime : "Any"],
    ["d-statuses", "Status", f.status ? statusName[f.status] || f.status : "Any"],
    ["d-networks", "First aired on", f.network ? N[f.network] || f.network : "Any"],
    ["d-svcs", `On (${o.region})`, f.services.length ? andOr(f.services.map((x) => S[x] || x), "or") : "Anywhere"],
  ].filter(([id]) => $(`#${id}`));
  function drawCards() {
    const box = $("#d-cards"); if (!box) return;
    const n = count();
    const html = cardList().map(([id, name, now]) => `<button class="d-card ${now === "Any" || now === "Anywhere" || (id === "d-sorts" && f.sort === "popular") ? "" : "on"}" data-card="${id}">
        <span class="d-card-k">${esc(name)}</span><span class="d-card-v">${esc(now)}</span></button>`).join("") +
      `<button class="d-card ${f.unseen ? "on" : ""}" data-card="unseen" aria-pressed="${f.unseen}"><span class="d-card-k">Watched</span><span class="d-card-v">${f.unseen ? "Hidden" : "Shown"}</span></button>` +
      (n || f.sort !== "popular" ? '<button class="d-card d-card-clear" data-card="clear"><span class="d-card-k">Filters</span><span class="d-card-v">Clear all</span></button>' : "");
    if (box.dataset.html === html) return;
    const was = document.activeElement?.closest?.("#d-cards") ? document.activeElement.dataset.card : null;
    box.innerHTML = html; box.dataset.html = html;
    if (was) (box.querySelector(`[data-card="${was}"]`) || box.querySelector(".d-card"))?.focus({ preventScroll: true });
  }
  $("#d-cards")?.addEventListener("click", (e) => {
    const c = e.target.closest("[data-card]"); if (!c) return;
    const id = c.dataset.card;
    if (id === "unseen") return change({ unseen: !f.unseen });
    if (id === "clear") return $("#d-clear").click();
    const row = $(`#${id}`); if (!row) return;
    const name = cardList().find((x) => x[0] === id)?.[1] || "";
    const copy = row.cloneNode(true);
    copy.removeAttribute("id"); copy.querySelector(".d-lab")?.remove();
    for (const x of copy.querySelectorAll("[id]")) x.removeAttribute("id");
    const hint = id === "d-genres" ? "OK once: with it · twice: without it · again: off" : id === "d-svcs" || id === "d-years" ? "Pick one or more" : "Pick one";
    Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(name)}</div><div class="t-sub">${esc(hint)}</div>
        <div id="d-pick" class="d-pick">${copy.innerHTML}</div></div></div>`,
      [{ label: "Done", icon: "check", run: () => {} }],
      { onClose: () => {
        if (stale(tok)) return;
        history.replaceState(history.state, "", `#/movies/discover?${query(f)}`);
        $(`#d-cards [data-card="${id}"]`)?.focus({ preventScroll: true });   // (the cards were drawn again meanwhile)
      } });
    $("#d-pick").onclick = onPick;
    $("#d-pick .d-match .muted.small:not(.d-has)")?.remove();   // (the hint is in the heading)
    paint();
    const shown = $$("#d-pick button").filter((b) => !b.hidden && b.offsetParent);   // (the picked one, else the first; not a hidden "All of them")
    (shown.find((b) => b.classList.contains("active")) || shown[0])?.focus({ preventScroll: true });
  });
  $("#d-toggle").onclick = () => {
    const p = $("#d-panel"); p.hidden = !p.hidden;
    try { localStorage.setItem("tv.discover.open", p.hidden ? "0" : "1"); } catch {}
    paint();
  };
  $("#d-clear").onclick = () => change({ sort: "popular", genres: [], without: [], match: "all", from: "", to: "", rating: "", cert: "", lang: "", runtime: "",
    status: "", network: "", services: [], unseen: false });
  let timer, seq = 0, page = 0, items = [], hidden = 0;
  const draw = (more) => {
    $("#d-grid").innerHTML = items.length ? `${hidden ? `<p class="muted small">${hidden} you've watched left out.</p>` : ""}<div class="grid posters">${items.map(tcard).join("")}</div>`
      : '<div class="empty">Nothing matches these filters.</div>';
    $("#d-more").hidden = !more;
  };
  const fetchPage = async (n) => {
    const r = await api(`/api/tv/addon/discover?${query(f, { page: String(page + 1) })}`, { timeout: 45000 });
    if (n !== seq || stale(tok)) return null;
    const had = new Set(items.map((x) => x.id));   // (TMDB's pages can overlap when the order shifts between them: no card twice)
    page = r.page; items = items.concat(r.items.filter((x) => !had.has(x.id))); hidden += r.hidden || 0;
    return r;
  };
  const more = async () => {   // (hiding what you've watched can leave a page nearly empty: a couple more then)
    const n = seq;
    let r = await fetchPage(n);
    for (let i = 0; r && f.unseen && r.more && items.length < 12 && i < 2; i++) r = await fetchPage(n);
    if (r) draw(r.more);
  };
  const reload = async () => {
    const n = ++seq;
    page = 0; items = []; hidden = 0;
    $("#d-grid").innerHTML = loading(); $("#d-more").hidden = true;
    try { await more(); } catch (e) { if (n === seq && !stale(tok)) $("#d-grid").innerHTML = failed(e); }
  };
  moreButton($("#d-more button"), more, $("#d-grid"));
  paint();
  reload();
}
function tmdbTv(type) { return type === "series" || type === "anime"; }   // (Discover's types that are TMDB's shows)

// a title's cast (TMDB: photos, their parts, in billing order; directors, writers or a show's creators too), each opening
// their page; without TMDB (no key, or it doesn't know the title) the addon's names, as links: their page found by name,
// or (no key) a search of your addon
async function castRow(tok, kind, t) {
  let c = null;
  try { c = await api(`/api/tv/addon/credits/${enc(kind)}/${enc(t.id)}?name=${enc(t.name)}&year=${enc(t.year || "")}`, { timeout: 30000 }); } catch { /* the names stay */ }
  if (stale(tok)) return;
  const people = c ? [...c.crew, ...c.cast] : [];
  if (people.length) {
    $("#t-names")?.remove();
    $("#t-cast").innerHTML = `<h2>Cast &amp; crew</h2><div class="people row">${people.map((p) => `<a class="person" href="#/person/${p.id}">
      <span class="p-photo">${p.photo ? `<img loading="lazy" src="${img(p.photo, 185)}" alt="">` : `<span class="p-initial">${esc((p.name || "?")[0])}</span>`}</span>
      <b>${esc(p.name)}</b><span class="muted small">${esc(p.role || "")}</span></a>`).join("")}</div>`;
    return;
  }
  const names = $("#t-names");
  if (!names || !t.cast.length) return;
  const to = (n) => c?.available ? `#/person?name=${enc(n)}` : `#/movies/search?q=${enc(n)}&cast=1`;
  names.innerHTML = t.cast.map((n) => `<a class="cast-link" href="${to(n)}">${esc(n)}</a>`).join(", ");
}

// A movie's collection (TMDB's: Star Wars, Toy Story…), under its details: in release order, or the story's when the titles
// give one (Episode I, Part 2: a switch), the ones you've seen ticked and the first you haven't marked to watch next
// (the owner's pick, 2026-11-04)
async function collectionRow(tok, kind, t) {
  let r = null;
  try { r = await api(`/api/tv/addon/collection/${enc(kind)}/${enc(t.id)}?name=${enc(t.name || "")}&year=${enc(t.year || "")}`, { timeout: 30000 }); } catch { return; }
  const c = r?.collection, box = $("#t-collection");
  if (stale(tok) || !c || !box) return;
  const orderKey = ukey(`collectionOrder:${c.id}`);
  const draw = () => {
    const story = c.story && store.get(orderKey, "release") === "story";
    const items = [...c.items].sort((a, b) => story ? a.story - b.story : a.released < b.released ? -1 : 1)
      .map((x) => ({ ...x, why: x.this ? "This one" : x.seen ? "✓ Seen" : x.id === c.next ? "Watch next" : String(x.year || "") }));
    box.innerHTML = `<div class="shelf-head"><h2>${esc(c.name)}</h2>${c.story ? `<div class="chips" id="t-coll-order">
      <button class="chip small ${story ? "" : "active"}" data-order="release" aria-pressed="${!story}">Release order</button>
      <button class="chip small ${story ? "active" : ""}" data-order="story" aria-pressed="${story}">Story order</button></div>` : ""}</div>${posterRow(items)}`;
    $("#t-coll-order")?.addEventListener("click", (e) => {
      const b = e.target.closest("[data-order]"); if (!b) return;
      store.set(orderKey, b.dataset.order); draw(); $(`#t-coll-order [data-order="${b.dataset.order}"]`)?.focus({ preventScroll: true });
    });
  };
  draw();
}

// More like this, under a title's page (the owner's pick, 2026-11-04): TMDB's recommendations, then Trakt's related
// titles; nothing shown when neither has any (no TMDB key, or a title it doesn't know)
async function similarRow(tok, kind, t) {
  let r = null;
  try { r = await api(similarUrl(kind, t.id, t.name, t.year), { timeout: 30000 }); } catch { return; }
  if (stale(tok) || !r.items?.length || !$("#t-similar")) return;
  $("#t-similar").innerHTML = `<div class="shelf-head"><h2>More like this</h2><a class="btn small" href="${likeHref(kind, t.id, t.name, t.year)}">See all</a></div>${posterRow(r.items.slice(0, 12))}`;
}
const similarUrl = (kind, id, name, year) => `/api/tv/addon/similar/${enc(kind)}/${enc(id)}?name=${enc(name || "")}&year=${enc(year || "")}`;
const likeHref = (kind, id, name, year) => `#/movies/like/${enc(kind)}/${enc(id)}?${new URLSearchParams({ name: name || "", ...(year ? { year } : {}) })}`;
// More like a title: a page of them (See all, and the Up next card after a show's last episode)
async function renderLike(tok, kind, id, name, year) {
  view.innerHTML = `<h1>More like ${esc(name || "this")}</h1>${loading()}`;
  let r;
  try { r = await api(similarUrl(kind, id, name, year), { timeout: 45000 }); } catch (e) { if (!stale(tok)) view.innerHTML = `<h1>More like ${esc(name || "this")}</h1>${failed(e)}`; return; }
  if (stale(tok)) return;
  view.innerHTML = `<div class="shelf-head"><h1>More like ${esc(name || "this")}</h1><a class="btn small" href="#/title/${enc(kind)}/${enc(id)}">${esc(name || "Its page")}</a></div>
    ${r.items.length ? `<div class="grid ${CardStyle.wide ? "backdrops" : "posters"}">${r.items.map(tcard).join("")}</div>` : '<div class="empty">Nothing like it found. Discover has more to pick from.</div>'}`;
}

// a cast member's page (#/person/<TMDB id>, or ?name=): photo, who they are, what they're known for, then all their movies
// and shows newest first (Movies / Shows chips), each card saying their part; cards open the title like Discover's
async function renderPerson(tok, id, name) {
  view.innerHTML = `<h1>${esc(name || "")}</h1>${loading()}`;
  let p;
  try { p = await api(id ? `/api/tv/addon/person/${id}` : `/api/tv/addon/person?name=${enc(name)}`, { timeout: 45000 }); }
  catch (e) {
    if (stale(tok)) return;
    view.innerHTML = `<h1>${esc(name || "")}</h1>${failed(e)}${name ? `<div class="actions"><a class="btn" href="#/movies/search?q=${enc(name)}&cast=1">${svg("search")} Search your addon for ${esc(name)}</a></div>` : ""}`;
    return;
  }
  if (stale(tok)) return;
  if (!id) history.replaceState(history.state, "", `#/person/${p.id}`);
  const age = (from, to) => { const a = new Date(from), b = to ? new Date(to) : new Date(); let y = b.getFullYear() - a.getFullYear(); if (b < new Date(b.getFullYear(), a.getMonth(), a.getDate())) y--; return y; };
  const life = [p.born ? `Born ${p.born}${p.died ? "" : ` (${age(p.born)})`}` : "", p.died ? `died ${p.died}${p.born ? ` (${age(p.born, p.died)})` : ""}` : "", p.place].filter(Boolean).join(" · ");
  const kinds = { all: p.titles, movie: p.titles.filter((x) => x.kind === "movie"), series: p.titles.filter((x) => x.kind === "series") };
  const paras = (p.bio || "").split(/\n\s*\n/).map((x) => x.trim()).filter(Boolean);
  view.innerHTML = `<div class="person-page">
    <div class="pp-top">${p.photo ? `<img class="pp-photo" src="${img(p.photo, 544)}" alt="">` : ""}
      <div class="pp-info"><h1>${esc(p.name)}</h1>
        <div class="muted">${esc([p.department, life].filter(Boolean).join(" · "))}</div>
        ${paras.length ? `<div class="pp-bio ${paras.join(" ").length > 500 ? "clamp" : ""}" id="pp-bio">${paras.map((x) => `<p>${esc(x)}</p>`).join("")}</div>
          ${paras.join(" ").length > 500 ? '<button class="btn small" id="pp-more" aria-expanded="false">More</button>' : ""}` : ""}</div></div>
    ${p.known_for.length ? `<h2>Known for</h2>${posterRow(p.known_for)}` : ""}
    <div class="shelf-head"><h2>${p.as === "acting" ? "Movies and shows" : "Their work"}</h2>
      <div class="chips" id="pp-kinds">${[["all", "All"], ["movie", "Movies"], ["series", "Shows"]].filter(([k]) => kinds[k].length || k === "all")
        .map(([k, n]) => `<button class="chip ${k === "all" ? "active" : ""}" data-k="${k}" aria-pressed="${k === "all"}">${n} <span class="vf-n">${kinds[k].length}</span></button>`).join("")}</div></div>
    <div id="pp-grid"></div></div>`;
  const grid = (k) => { $("#pp-grid").innerHTML = kinds[k].length ? `<div class="grid posters">${kinds[k].map(tcard).join("")}</div>` : '<div class="empty">Nothing here.</div>'; };
  grid("all");
  $("#pp-kinds").onclick = (e) => {
    const b = e.target.closest("[data-k]"); if (!b) return;
    $$("#pp-kinds .chip").forEach((x) => { x.classList.toggle("active", x === b); x.setAttribute("aria-pressed", String(x === b)); });
    grid(b.dataset.k);
  };
  $("#pp-more")?.addEventListener("click", (e) => {
    const open = $("#pp-bio").classList.toggle("open");
    e.currentTarget.textContent = open ? "Less" : "More"; e.currentTarget.setAttribute("aria-expanded", String(open));
  });
}

// Where else it streams (Crunchyroll, HIDIVE, Netflix…): an anime's streaming pages (AniList's), or for a movie or show the
// services TMDB says have it, each opening a search on that site; your own services first ("My streaming services").
// Encore doesn't play these: the TV app hands the link to Android, which opens the service's app when it's there
const Where = (() => {
  // YouTube is Encore: "Watch on YouTube" (a search for the title there, or a video) opens here, not YouTube's own app
  function here(u) {
    let l = null; try { l = window.YtLink?.parse(u); } catch { /* not a link */ }
    return !l ? null : l.kind === "search" ? `#/search?s=yt&q=${enc(l.q)}` : l.kind === "video" ? `#/watch/${enc(l.id)}` : l.kind === "playlist" ? `#/playlist/${enc(l.id)}`
      : l.kind === "channel" ? `#/channel/${enc(l.id)}` : null;
  }
  const out = (u) => {
    const h = here(u);
    if (h) { location.hash = h; return; }
    const a = document.createElement("a"); a.href = u; a.target = "_blank"; a.rel = "noopener noreferrer"; document.body.append(a); a.click(); a.remove();
  };
  async function sites({ kind, id, name, year, anime }) {
    if (anime) {
      try { const p = await api(`/api/tv/anime/${anime}`, { timeout: 30000 }); if (p.sites?.length) return { sites: p.sites, anywhere: null }; } catch { /* below */ }
    }
    return api(`/api/tv/addon/where/${enc(kind)}/${enc(id)}?name=${enc(name || "")}&year=${enc(year || "")}`, { timeout: 30000 });
  }
  // a row of buttons: yours ("Watch on HIDIVE"), then the others smaller; nothing known: a search on JustWatch
  function row(w, opt = {}) {
    const list = w?.sites || [];
    const mine = list.filter((x) => x.mine), rest = mine.length ? list.filter((x) => !x.mine) : list.slice(4), first = mine.length ? mine : list.slice(0, 4);
    const btn = (x, cls) => { const h = here(x.url);
      return `<a class="${cls}" href="${esc(h || x.url)}" ${h ? "" : 'target="_blank" rel="noopener noreferrer"'}>${x.logo ? `<img src="${img(x.logo, 60)}" alt="">` : ""}${cls === "btn" ? "Watch on " : ""}${esc(x.name)}</a>`; };
    if (!list.length) return w?.anywhere && opt.anywhere !== false ? `<div class="actions where"><a class="btn" href="${esc(w.anywhere)}" target="_blank" rel="noopener noreferrer">${svg("search")} Find where to watch it</a></div>` : "";
    return `<div class="actions where">${first.map((x) => btn(x, "btn")).join("")}</div>
      ${rest.length ? `<div class="chips wrap where-more"><span class="muted small">Also on</span>${rest.map((x) => btn(x, "chip svc")).join("")}</div>` : ""}`;
  }
  // the menu for when your addon has nothing to play
  function menuItems(w) {
    const list = w?.sites || [];
    return [...list.map((x) => ({ label: `Watch on ${x.name}${x.mine ? " (yours)" : ""}`, icon: "play", run: () => out(x.url) })),
      w?.anywhere ? { label: list.length ? "Somewhere else? Search JustWatch" : "Find where to watch it (JustWatch)", icon: "search", run: () => out(w.anywhere) } : null];
  }
  return { sites, row, menuItems, out };
})();

// The Library (movies and shows): what a profile keeps, each want to watch, watching or watched (watching moves it along by
// itself: started -> watching; a movie finished -> watched); with Trakt connected, its watchlist comes in and what you want
// to watch goes to it
const Library = (() => {
  const NAMES = { want: "Want to watch", watching: "Watching", watched: "Watched" };
  const button = (st) => st ? `${svg("check")} ${NAMES[st]}` : `${svg("plus")} Your list`;
  function menu(t, cur, done) {
    const head = `<div class="menu-head">${t.poster ? `<img src="${img(t.poster, 120)}" alt="">` : ""}<div><div class="t-title">${esc(t.name)}</div>
      <div class="t-sub">${cur ? `On your list: ${NAMES[cur]}` : "Add to your list"}</div></div></div>`;
    const set = async (body, msg) => {
      try { const r = await api("/api/tv/addon/library", { method: "POST", body: { kind: t.kind, id: t.id, ...body } }); done?.(r.status); toast(msg); }
      catch (e) { toast(e.message); }
    };
    Menu.show(head, [...Object.entries(NAMES).map(([k, n]) => ({ label: `${k === cur ? "✓ " : ""}${n}`, icon: k === "want" ? "clock" : k === "watching" ? "play" : "check",
      run: () => set({ status: k, name: t.name, poster: t.poster, year: typeof t.year === "number" ? t.year : parseInt(t.year) || undefined },
        cur ? `Now: ${n}` : `On your list: ${n}`) })),
      cur ? { label: "Remove from your list", icon: "trash", danger: true, run: () => set({ remove: true }, "Removed from your list") } : null]);
  }
  const card = (x) => tcard({ ...x, why: NAMES[x.status] + (x.source === "trakt" ? " · from Trakt" : "") });
  return { NAMES, button, menu, card };
})();

// #/movies/library?status=want&kind=series: the Library, by status and movies or shows (chips; the address keeps them)
async function renderTitleLibrary(tok, qs) {
  const f = { status: qs.get("status") || "", kind: qs.get("kind") || "" };
  view.innerHTML = `<h1>Your list</h1>${loading()}`;
  let r;
  try { r = await api("/api/tv/addon/library"); } catch (e) { if (!stale(tok)) view.innerHTML = `<h1>Your list</h1>${failed(e)}`; return; }
  if (stale(tok)) return;
  view.innerHTML = `<h1>Your list</h1>
    <p class="muted small">Add a movie or show with Your list on its page. Watching moves it along by itself${r.trakt ? "; your Trakt watchlist comes in as Want to watch, and what you want to watch goes to it" : ""}.</p>
    ${Features.has("tv_anime") ? `<div class="actions"><a class="btn small" id="lib-anime" href="#/anime/list">${svg("library")} Anime on your list</a></div>` : ""}
    <div class="chips" id="lib-status">${[["", "All"], ...Object.entries(Library.NAMES)].map(([k, nm]) => `<button class="chip" data-status="${k}">${nm} <span class="vf-n" data-n="${k}"></span></button>`).join("")}</div>
    <div class="chips" id="lib-kind">${[["", "Movies and shows"], ["movie", "Movies"], ["series", "Shows"]].map(([k, nm]) => `<button class="chip" data-kind="${k}">${nm}</button>`).join("")}</div>
    <div id="lib-grid"></div>`;
  const draw = () => {
    const inKind = r.items.filter((x) => !f.kind || x.kind === f.kind);
    for (const b of $$("#lib-status [data-status]")) { const on = b.dataset.status === f.status; b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on)); }
    for (const b of $$("#lib-kind [data-kind]")) { const on = b.dataset.kind === f.kind; b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on)); }
    for (const el of $$("#lib-status [data-n]")) el.textContent = String(inKind.filter((x) => !el.dataset.n || x.status === el.dataset.n).length);
    const list = inKind.filter((x) => !f.status || x.status === f.status);
    $("#lib-grid").innerHTML = list.length ? `<div class="grid posters">${list.map(Library.card).join("")}</div>`
      : `<div class="empty">${r.items.length ? "Nothing here." : "Nothing on your list yet: add a movie or show with Your list on its page."}</div>`;
    const q = new URLSearchParams(); if (f.status) q.set("status", f.status); if (f.kind) q.set("kind", f.kind);
    history.replaceState(history.state, "", `#/movies/library${q.toString() ? `?${q}` : ""}`);
  };
  $("#lib-status").onclick = (e) => { const b = e.target.closest("[data-status]"); if (b) { f.status = b.dataset.status; draw(); } };
  $("#lib-kind").onclick = (e) => { const b = e.target.closest("[data-kind]"); if (b) { f.kind = b.dataset.kind; draw(); } };
  draw();
}

// For you (movies and shows): what's like what this profile watched (here, and on Trakt), saying why
async function renderTitlesForYou(tok, fresh) {
  view.innerHTML = `<div class="shelf-head"><h1>For you</h1><a class="btn small" href="#/movies/foryou?fresh=1">${svg("refresh")} Refresh</a></div>${loading()}`;
  try {
    const r = await api(`/api/tv/addon/foryou${fresh ? "?fresh=1" : ""}`, { timeout: 60000 });
    if (stale(tok)) return;
    view.querySelector(".empty")?.remove();
    view.insertAdjacentHTML("beforeend", r.items.length ? `<p class="muted small">From ${r.seeds} title${r.seeds === 1 ? "" : "s"} you watched${r.trakt ? ", and Trakt" : ""}.</p>
      <div class="grid posters">${r.items.map(tcard).join("")}</div>`
      : `<div class="empty">Watch a few movies or shows (or connect Trakt on the Account page) and suggestions show here.</div>`);
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// the shows this profile follows: their new episodes on Watch → Shows
async function renderFollows(tok) {
  view.innerHTML = `<h1>Shows you follow</h1>${loading()}`;
  try {
    const r = await api("/api/tv/addon/follows");
    if (stale(tok)) return;
    view.querySelector(".empty")?.remove();
    view.insertAdjacentHTML("beforeend", r.items.length ? posterRow(r.items).replace("posters row", "posters")
      : '<div class="empty">Follow a show on its page (Follow) and its new episodes show under Watch → Shows.</div>');
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// playing a movie or an episode (#/play/<key>?v=<version>): the player, and the way back to its page
async function renderPlay(tok, k, qs) {
  if (k.startsWith("lt:")) return Live.renderPlay(tok, k, qs);   // a Live TV channel
  if (/^rec:\d+$/.test(k)) return Live.renderRecording(tok, k, qs);   // a recording of one
  if (k.startsWith("tw:")) return renderTwitchPlay(tok, k);   // a Twitch stream
  const p = Titles.parse(k);
  if (!p) { view.innerHTML = '<div class="empty">That isn\'t a movie or an episode.</div>'; return; }
  let show = Titles.pending.get(k);
  // (a computer: the rest of the season beside the video, as Up next is beside a YouTube video; a movie: the video alone)
  const side = Desk.on && p.kind === "series";
  view.innerHTML = `<div class="watch addon-watch ${side ? "with-side" : "alone"}"><div class="w-main"><div id="stage-slot" class="stage-slot"></div><div id="w-info">${loading()}</div></div>${side ? '<aside class="w-side" id="w-season"></aside>' : ""}</div>`;
  Player.place();
  if (!show) {   // opened from Continue watching, or reloaded: what it is, from its page
    const knownItem = Titles.known.get(k);
    const showId = p.kind === "series" ? knownItem?.show || Titles.showOf(p.item) : p.item;
    try {
      const t = await api(`/api/tv/addon/meta/${enc(p.kind)}/${enc(showId)}`, { timeout: 60000 });
      const ep = t.episodes.find((x) => x.id === p.item);
      show = ep ? { title: `${t.name} · S${ep.season} E${ep.episode}${ep.name ? ` · ${ep.name}` : ""}`, name: t.name, show: t.id, season: ep.season, episode: ep.episode, episode_name: ep.name,
        poster: t.poster, thumb: ep.thumb || t.background || t.poster, back: `#/title/${enc(p.kind)}/${enc(t.id)}` }
        : { title: t.name, name: t.name, poster: t.poster, thumb: t.background || t.poster, back: `#/title/${enc(p.kind)}/${enc(t.id)}` };
    } catch (er) { if (!stale(tok)) $("#w-info").innerHTML = failed(er); return; }
    if (stale(tok)) return;
    Titles.pending.set(k, show);
  }
  const v = qs.get("v") || await Titles.similar(p.kind, p.item).catch(() => null);
  if (stale(tok)) return;
  if (Cast.screen && !tvMode && qs.get("here") !== "1") {   // casting to a TV: it plays there (as a video does), in this version
    if (Cast.screen.chromecast) toast("A Chromecast can't play movies or shows from your addon: playing it here");
    else {
      $("#w-info").innerHTML = loading(`Sending to ${Cast.screen.name}…`);
      try {
        await castTo(Cast.screen, { type: "addon", id: k, kind: p.kind, item: p.item, ...show, version: v || undefined }, Positions.get(k));
        if (!stale(tok)) location.replace(`#/remote/${enc(Cast.screen.id)}`);
      } catch (e) { if (!stale(tok)) $("#w-info").innerHTML = failed(e); }
      return;
    }
  }
  let plan;
  try { plan = await Player.openAddon(k, { kind: p.kind, item: p.item, v, show, light: qs.get("light") === "1" }); }
  catch (e) {
    if (stale(tok)) return;
    $("#w-info").innerHTML = failed(e);
    if (/found nothing/i.test(e.message)) {   // nothing from your addon: where else it streams
      const anime = (show.back || "").match(/^#\/anime\/(\d+)/)?.[1];
      const w = await Where.sites({ kind: p.kind, id: p.kind === "series" ? show.show || Titles.showOf(p.item) : p.item, name: show.name, anime }).catch(() => null);
      if (!stale(tok) && w) $("#w-info").insertAdjacentHTML("beforeend", `<h2>Watch it elsewhere</h2>${Where.row(w)}`);
    }
    return;
  }
  if (stale(tok)) return;
  const ver = plan?.version;
  $("#w-info").innerHTML = `<h1 class="w-title">${esc(show.title)}</h1>
    <div id="w-about"></div>
    <div id="w-ver">${versionLine(ver)}</div>
    <div class="actions"><a class="btn" href="${show.back}">Back to ${esc(show.name)}</a><button class="btn" id="w-versions">Other versions…</button>
      ${p.kind === "series" && show.season && !kidMode() ? '<button class="btn" id="w-wrongep">Wrong episode?</button>' : ""}
      ${tvMode ? "" : `<button class="btn" id="w-cast" aria-label="Play on your TV">${svg("cast")} Play on your TV</button>`}</div>
    ${$("aside#w-season") ? "" : '<div id="w-season"></div>'}`;
  aboutPlay(tok, k, p, show);
  $("#w-versions").onclick = () => Titles.pick(p.kind, p.item, show);
  $("#w-wrongep")?.addEventListener("click", () => wrongEpisode(k, p, show));
  $("#w-cast")?.addEventListener("click", () => castMenu({ type: "addon", id: k, kind: p.kind, item: p.item, title: show.title, name: show.name, show: show.show,
    season: show.season, episode: show.episode, episode_name: show.episode_name, poster: show.poster, thumb: show.thumb, version: ver?.v }));
}

// "Wrong episode?" (the owner, 2026-12-10: The Middle's S3 E8 played "The Play", E9: a release that makes the season's
// two-part premiere one file, so its every number after it is one less than the list's): this version's release is
// marked as numbered another way for the season, for everyone (addons.other_episodes: never picked for it again), and
// the episode plays from the start in the best other version. Undo, on the note, takes the mark back
function wrongEpisode(k, p, show, which = null, back = null, name = "") {
  const was = which || Titles.lastVersion(p.kind, p.item);   // (the version playing: noted when it opened; or the one picked in Versions…)
  const said = `S${show.season} E${show.episode}${show.episode_name ? ` · ${show.episode_name}` : ""}`;
  const here = Player.current?.id === k && was === Titles.lastVersion(p.kind, p.item);   // (it's playing now: the next one takes its place)
  const mark = (on, wasEp) => api("/api/tv/addon/wrong-episode", { method: "POST", body: { item: p.item, v: was, on, ...(wasEp ? { was: wasEp } : {}) }, timeout: 90000 });
  const play = async (v, note) => {
    if (here) {
      const plan = await Player.openAddon(k, { kind: p.kind, item: p.item, v, show }, { force: true, start: 0 });
      const el = $("#w-ver"); if (el && Player.current?.id === k && plan?.version) el.innerHTML = versionLine(plan.version);
    } else Titles.play(p.kind, p.item, show, v);   // (from Versions…: its page, playing in that version)
    if (note) toast(note[0], 12000, note[1]);
  };
  if (!was) { toast(`Play ${said} first: then Wrong episode? knows which version it was`, 8000); return; }
  const undo = { label: "Undo", run: () => mark(false).then(() => toast("Taken back")).catch((er) => toast(er.message)) };
  // (not sure which: that version isn't used for the season again, and the episode plays in the best other one)
  const another = async () => {
    try {
      await mark(true);
      toast("Marked. Finding another version…", 30000);
      const vs = (await api(`/api/tv/addon/streams/${p.kind}/${enc(p.item)}`, { timeout: 60000 })).versions || [];
      const next = Titles.best(vs.filter((v) => v.v !== was && !v.other && !v.cut_short && !v.removed && !(v.remembered && v.cached === false && !v.rd?.ready) && Titles.webOk(v)), vs.find((v) => v.v === was) || null);
      if (!next) { toast(`Marked. No other version of ${said} plays here: pick one in Versions…`, 10000, undo); if (back) back(); return; }
      await play(next.v, [`Marked: playing ${Titles.label(next)} from the start`, undo]);
    } catch (er) { toast(er.message, 8000); }
  };
  // (which one it was: Encore learns how this release numbers the season and plays its right file for each episode,
  // for everyone: the owner, 2026-12-10, "I need a better fix other than just choosing a different version"; epshift.py)
  const itWas = async (e) => {
    try {
      toast("Putting this release's numbering right…", 60000);
      const r = await mark(true, e.episode);
      if (!r.play) { await another(); return; }
      const by = r.shift < 0 ? `${-r.shift === 1 ? "one" : -r.shift} lower` : `${r.shift === 1 ? "one" : r.shift} higher`;
      await play(r.play, [`Fixed: this release numbers season ${show.season} ${by}. Playing its right file for ${said}, from the start`, undo]);
    } catch (er) { toast(er.message, 8000); }
  };
  const who = name ? `"${esc(name)}"` : "The version playing";
  const head = (sub) => `<div class="menu-head"><div><div class="t-title">Wrong episode?</div><div class="t-sub">${sub}</div></div></div>`;
  const opts = back ? { back } : {};
  if (!/^(tt\d+|tmdb:\d+):\d+:\d+$/.test(p.item)) {   // (an anime's own numbering: only marked)
    Menu.show(head(`${who} played another episode instead of ${esc(said)}? Encore stops using it for season ${show.season}, then plays ${esc(said)} from the start in another version.`), [
      { label: "Yes: play it in another version", icon: "check", run: another },
      { label: "No, go back", icon: "left", run: () => { if (back) back(); } }], opts);
    return;
  }
  const menu = Menu.show(head("Finding the season's episodes…"), [{ label: "Cancel", icon: "close", run: () => { if (back) back(); } }], opts);
  api(`/api/tv/addon/meta/series/${enc(show.show || Titles.showOf(p.item))}`, { timeout: 60000 }).then((t) => {
    if (!Menu.isOpen(menu)) return;
    const eps = (t.episodes || []).filter((e) => e.season === show.season && e.episode !== show.episode);
    const near = [show.episode + 1, show.episode - 1].map((n) => eps.find((e) => e.episode === n)).filter(Boolean);
    const row = (e) => ({ label: `It was E${e.episode}${e.name ? ` · ${e.name}` : ""}`, icon: "refresh", run: () => itWas(e) });
    Menu.update(menu, head(`Which episode did ${name ? who : "it"} play instead of ${esc(said)}? Encore then knows how this release numbers season ${show.season} and plays its right file for each episode (for everyone here).`), [
      ...near.map(row),
      eps.length > near.length ? { label: "Another episode…", icon: "plList", run: () => Menu.show(head(`Which episode was it? (season ${show.season})`),
        eps.map(row), { back: () => wrongEpisode(k, p, show, which, back, name) }) } : null,
      { label: "Not sure: just stop using this version", icon: "close", sub: `It isn't used for season ${show.season} again, and ${said} plays in another version`, run: another },
      { label: "No, go back", icon: "left", run: () => { if (back) back(); } },
    ].filter(Boolean));
  }).catch((er) => { if (Menu.isOpen(menu)) Menu.update(menu, head(esc(er.message)), [{ label: "Not sure: just stop using this version", icon: "close", run: another }]); });
}

// the play page's version, in one line ("Version: FHD · 1080p · HEVC · 430 MB"), its addon's own lines when opened (drawn
// again when another version takes over: Player's otherVersion)
function versionLine(ver) {
  if (!ver) return "";
  const label = Titles.label(ver), tags = Titles.tags(ver);
  const rd = ver.realdebrid === "light" ? " · RD, lighter copy" : ver.realdebrid === "direct" ? " · RD" : "";
  return `<details class="w-version muted small"><summary>Version: <b>${esc(label)}</b>${tags && !label.includes(tags) ? ` · ${esc(tags)}` : ""}${esc(rd)}</summary>
      ${ver.lines.length ? `<div class="w-version-lines">${esc(ver.lines.map((x) => x.trim()).join("\n"))}</div>` : ""}${ver.filename ? `<div class="w-version-lines">${esc(ver.filename)}</div>` : ""}</details>
    ${Titles.whyNot(ver) ? `<div class="note">${esc(Titles.whyNot(ver))}</div>` : ""}`;
}

// Under the player, for a movie or an episode: its description, when it aired and how long it is, a line about the show
// (or movie: year, genres, rating), and for an episode the rest of its season (a tap plays one, in the version most like
// this one). From the title's page (the server keeps it); nothing shows if it can't be had
async function aboutPlay(tok, k, p, show) {
  let t;
  try { t = await api(`/api/tv/addon/meta/${enc(p.kind)}/${enc(p.kind === "series" ? show.show || Titles.showOf(p.item) : p.item)}`, { timeout: 60000 }); }
  catch { return; }
  if (stale(tok) || !$("#w-about")) return;
  const ep = p.kind === "series" ? t.episodes.find((x) => x.id === p.item) : null;
  const day = (d) => { const x = d && new Date(d); return x && !isNaN(x) ? x.toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" }) : ""; };
  // (an episode's: not the show's runtime, which the addon may have wrong, "2 min" for Fringe; the time bar says its length)
  const facts = ep ? [ep.released ? `Aired ${day(ep.released)}` : ""].filter(Boolean)
    : [t.year, t.runtime, t.genres.join(", "), t.rating ? `★ ${t.rating}` : ""].filter(Boolean);
  const about = ep ? ep.overview : t.description;
  const showLine = ep ? [t.year, t.genres.join(", "), t.rating ? `★ ${t.rating}` : ""].filter(Boolean).join(" · ") : "";
  $("#w-about").innerHTML = `${facts.length ? `<div class="muted">${esc(facts.join(" · "))}</div>` : ""}
    ${about ? `<p class="w-about">${esc(about)}</p>` : ""}
    ${ep ? `<div class="w-show"><a href="${esc(t.anilist && Features.has("tv_anime") ? `#/anime/${t.anilist}` : show.back || `#/title/series/${enc(t.id)}`)}"><b>${esc(t.name)}</b></a>${showLine ? ` <span class="muted">· ${esc(showLine)}</span>` : ""}
      ${t.romaji ? `<div class="muted small">${esc(t.romaji)}</div>` : ""}
      ${t.description ? `<p class="muted small w-show-about">${esc(t.description)}</p>` : ""}</div>` : ""}`;
  $("#w-about .w-show-about")?.addEventListener("click", (e) => e.currentTarget.classList.toggle("open"));
  if (!ep) return;
  // the rest of the season: what's out after this one (watched ones marked)
  const rest = t.episodes.filter((e) => e.season === ep.season && e.episode > ep.episode && !(e.released && Date.parse(e.released) > Date.now())).slice(0, 40);
  if (!rest.length) {   // (beside the video on a computer: say so, and the way to the rest)
    const box = $("aside#w-season");
    if (box) box.innerHTML = `<h2>${ep.season === 0 ? "Specials" : `Season ${ep.season}`}</h2><p class="muted">That's the last episode out in this season.</p>
      <a class="btn" href="${esc(show.back || `#/title/series/${enc(t.id)}`)}">All of ${esc(t.name)}</a>`;
    return;
  }
  const showOf = (e) => ({ title: `${t.name} · S${e.season} E${e.episode}${e.name ? ` · ${e.name}` : ""}`, name: t.name, show: t.id, season: e.season,
    episode: e.episode, episode_name: e.name, poster: t.poster, thumb: e.thumb || t.background || t.poster, back: show.back || `#/title/series/${enc(t.id)}` });
  $("#w-season").innerHTML = `<h2>${ep.season === 0 ? "More specials" : `More in season ${ep.season}`}</h2><div class="episodes">${rest.map((e) => {
    const key = Titles.key("series", e.id), at = Positions.get(key), seen = Seen.has(key);
    return `<button class="episode ${seen ? "seen" : ""}" data-ep="${esc(e.id)}"><img loading="lazy" src="${img(e.thumb || t.background || t.poster, 544)}" alt="">
      <span class="ep-text"><b>${e.episode}. ${esc(e.name || `Episode ${e.episode}`)}</b><span class="muted small">${esc([e.released ? day(e.released) : "", seen ? "Watched" : at ? `stopped at ${fmtTime(at)}` : ""].filter(Boolean).join(" · "))}</span>
      <span class="small">${esc(e.overview)}</span></span></button>`;
  }).join("")}</div>`;
  $("#w-season").oncontextmenu = (e) => {
    const b = Desk.on && e.target.closest("[data-ep]"); if (!b) return;
    const n = rest.find((x) => x.id === b.dataset.ep); if (!n) return;
    e.preventDefault();
    Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(t.name)}</div><div class="t-sub">S${n.season} E${n.episode}</div></div></div>`, [
      { label: "Play", icon: "play", run: () => b.click() },
      { label: "Other versions…", icon: "plList", run: () => Titles.pick("series", n.id, showOf(n)) }]);
  };
  $("#w-season").onclick = (e) => {
    const b = e.target.closest("[data-ep]"); if (!b) return;
    const n = rest.find((x) => x.id === b.dataset.ep); if (!n) return;
    const key = Titles.key("series", n.id);
    Titles.pending.set(key, showOf(n));
    location.hash = `#/play/${enc(key)}`;   // (in the version most like this one: Titles.similar)
  };
}

// ------------------------------------------------------------ Anime (flag tv_anime): AniList's charts, this profile's anime list
// (the AniList way: one entry per season or part, a status, progress, a 1-10 score, sub or dub), played through the profile's addon
const Anime = (() => {
  const STATUS = { CURRENT: "Watching", PLANNING: "Plan to watch", COMPLETED: "Completed", PAUSED: "On hold", DROPPED: "Dropped", REPEATING: "Rewatching" };
  const ORDER = ["CURRENT", "PLANNING", "COMPLETED", "REPEATING", "PAUSED", "DROPPED"];
  // when the next episode comes out: "today 18:00", "Thu 18:00", "in 9 days"
  function airs(at) {
    const d = new Date(at * 1000), now = new Date(), days = Math.round((d - now) / 86400000);
    const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === now.toDateString()) return `today ${hm}`;
    if (days < 7) return `${d.toLocaleDateString([], { weekday: "short" })} ${hm}`;
    return `in ${days} days`;
  }
  function sub(c) {
    const e = c.entry, part = c.part ? `${c.part} · ` : "";
    const eps = c.episodes ? ` / ${c.episodes}` : "";
    if (e && (e.status === "CURRENT" || e.status === "REPEATING")) return `${part}Ep ${e.progress}${eps}`;
    if (e) return `${part}${STATUS[e.status]}${e.score ? ` · ★ ${e.score}` : ""}`;
    return [c.year, c.format === "MOVIE" ? "Film" : c.format, c.episodes ? `${c.episodes} eps` : ""].filter(Boolean).join(" · ");
  }
  function card(c) {
    if (c.type === "locked") return Kids.lockedCard(c);
    const badge = c.next?.at ? `<span class="badge">Ep ${c.next.episode} ${esc(airs(c.next.at))}</span>` : c.score ? `<span class="badge">★ ${esc(c.score)}</span>` : "";
    const fp = FocusPane.note(`an:${c.id}`, { art: c.banner || c.poster, title: c.show_name || c.name,
      meta: [sub(c), (c.genres || []).slice(0, 3).join(", "), c.score ? `★ ${c.score}` : ""].filter(Boolean).join(" · "), about: c.description || "" });
    return `<a class="tcard acard-anime" href="#/anime/${c.id}" data-anime="${c.id}"${fp}>
      <div class="poster"><img loading="lazy" src="${img(c.poster, 544)}" alt="">${badge}</div>
      <div class="v-title">${esc(c.show_name || c.name)}</div><div class="v-sub">${esc(sub(c))}${c.relation ? ` · ${esc(c.relation)}` : ""}</div></a>`;
  }
  const row = (items) => `<div class="grid posters row">${items.map(card).join("")}</div>`;
  const gridOf = (items) => `<div class="grid posters">${items.map(card).join("")}</div>`;
  async function save(id, change) {
    const r = await api("/api/tv/anime/list", { method: "POST", body: { id, ...change } });
    return r.entry;
  }
  // after the last episode: how was it?
  function askScore(a) {
    const head = `<div class="menu-head"><div><div class="t-title">How was ${esc(a.name)}?</div><div class="t-sub">Completed · score it out of 10</div></div></div>`;
    Menu.show(head, [10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map((n) => ({ label: `${n}`, icon: "star", run: async () => {
      try { await save(a.id, { score: n }); toast(`Scored ${n}`); } catch (e) { toast(e.message); }
    } })).concat([{ label: "Skip", icon: "close", run: () => {} }]));
  }
  // the server moved the list (an episode finished): say so; ask for a score once it's completed
  function moved(a) {
    if (a.ask_score) return askScore(a);
    toast(a.completed ? `${a.name}: completed` : `${a.name}: ${a.progress} watched`);
  }
  return { STATUS, ORDER, airs, card, row, gridOf, save, askScore, moved };
})();

async function renderAnime(tok) {
  view.innerHTML = `${watchTabs("anime") || "<h1>Anime</h1>"}
    <form class="search-box" id="an-search" role="search"><span class="ts-icon">${svg("search")}</span><input name="q" placeholder="Search anime" autocomplete="off"></form>
    <div class="actions"><a class="btn" href="#/anime/list">${svg("library")} Your list</a><a class="btn" href="#/anime/season">${svg("calendar")} Seasons</a></div>
    <div id="an-rows">${loading()}</div>`;
  $("#an-search").onsubmit = (e) => { e.preventDefault(); const q = new FormData(e.target).get("q").trim(); if (q) location.hash = `#/anime/search?q=${enc(q)}`; };
  let h;
  try { h = await api("/api/tv/anime/home", { timeout: 60000 }); } catch (e) { if (!stale(tok)) $("#an-rows").innerHTML = failed(e); return; }
  if (stale(tok)) return;
  const airing = h.airing.length ? `<h2>Airing this week</h2><div class="soon">${h.airing.map((c) =>
    `<a class="soon-row" href="#/anime/${c.id}"><b>${esc(Anime.airs(c.next.at))}</b> <span>${esc(c.name)} · Ep ${c.next.episode}</span></a>`).join("")}</div>` : "";
  $("#an-rows").innerHTML = (h.playable ? "" : `<div class="note">To play anime, add your addon (AIOStreams) link on the <a href="#/account">Account</a> page. The lists work without it.</div>`) +
    (h.error ? `<div class="note">${esc(h.error)}</div>` : "") +
    (h.continue.length ? `<div class="shelf-head"><h2>Continue watching</h2><a class="chip small" href="#/anime/list?status=CURRENT">See all</a></div>${Anime.row(h.continue)}` : "") +
    airing +
    (h.planning.length ? `<div class="shelf-head"><h2>Plan to watch</h2><a class="chip small" href="#/anime/list?status=PLANNING">See all</a></div>${Anime.row(h.planning)}` : "") +
    (h.season.length ? `<div class="shelf-head"><h2>${esc(h.season_name)}</h2><a class="chip small" href="#/anime/season">See all</a></div>${Anime.row(h.season)}` : "") +
    (h.trending.length ? `<h2>Trending</h2>${Anime.row(h.trending)}` : "") ||
    '<div class="empty">Nothing to show yet.</div>';
}

async function renderAnimeSearch(tok, q) {
  view.innerHTML = `<h1>Anime</h1>
    <form class="search-box" id="an-search" role="search"><span class="ts-icon">${svg("search")}</span><input name="q" value="${esc(q)}" placeholder="Search anime" autocomplete="off"></form>
    <div id="an-rows">${loading()}</div>`;
  $("#an-search").onsubmit = (e) => { e.preventDefault(); const v = new FormData(e.target).get("q").trim(); if (v) location.hash = `#/anime/search?q=${enc(v)}`; };
  return animeResults(tok, q, $("#an-rows"));
}
// an anime search's results (the Anime tab's, and the Search page's)
async function animeResults(tok, q, box) {
  try {
    const r = await api(`/api/tv/anime/search?q=${enc(q)}`, { timeout: 45000 });
    if (stale(tok)) return;
    box.innerHTML = r.items.length ? Anime.gridOf(r.items) : `<div class="empty">Nothing found for “${esc(q)}”.</div>`;
  } catch (e) { if (!stale(tok)) box.innerHTML = failed(e); }
}

// Your anime list (AniList's "My list"): a tab per status, sorted by last changed, score or title (#/anime/list?status=COMPLETED&sort=score)
async function renderAnimeList(tok, status, sort) {
  view.innerHTML = `<h1>Your anime list</h1><div id="al-tabs"></div><div id="al-grid">${loading()}</div>`;
  let r;
  try { r = await api(`/api/tv/anime/list?${new URLSearchParams({ ...(status ? { status } : {}), sort })}`); } catch (e) { if (!stale(tok)) $("#al-grid").innerHTML = failed(e); return; }
  if (stale(tok)) return;
  const all = Object.values(r.counts).reduce((a, b) => a + b, 0);
  const href = (s, o = sort) => `#/anime/list?${new URLSearchParams({ ...(s ? { status: s } : {}), ...(o !== "updated" ? { sort: o } : {}) })}`;
  $("#al-tabs").innerHTML = `<div class="chips wrap" id="al-status"><a class="chip ${status ? "" : "active"}" href="${href("")}">All (${all})</a>${Anime.ORDER.map((s) =>
    `<a class="chip ${status === s ? "active" : ""}" data-status="${s}" href="${href(s)}">${Anime.STATUS[s]} (${r.counts[s] || 0})</a>`).join("")}</div>
    <div class="d-row"><label class="d-sel"><span class="muted small">Sort</span><select id="al-sort" class="field select" aria-label="Sort">${[["updated", "Last changed"], ["score", "Score"], ["title", "Title"]].map(([v, n]) =>
      `<option value="${v}" ${v === sort ? "selected" : ""}>${n}</option>`).join("")}</select></label></div>`;
  $("#al-sort").onchange = (e) => { location.hash = href(status, e.target.value); };
  $("#al-grid").innerHTML = r.items.length ? Anime.gridOf(r.items)
    : '<div class="empty">Nothing here yet. Add anime from its page (Status), or watch an episode: it goes on your list by itself.</div>';
}

// the season charts (#/anime/season?year=2026&season=FALL&format=TV&genre=Action&sort=popular)
async function renderAnimeSeason(tok, qs) {
  view.innerHTML = `<h1>Seasons</h1><div id="as-filters">${loading()}</div><div id="as-grid"></div><div class="more-row" id="as-more" hidden><button class="btn">More</button></div>`;
  const f = { year: qs.get("year") || "", season: qs.get("season") || "", format: qs.get("format") || "", genre: qs.get("genre") || "", sort: qs.get("sort") || "popular" };
  let page = 1, r;
  const url = () => `/api/tv/anime/season?${new URLSearchParams(Object.fromEntries(Object.entries({ ...f, page: String(page) }).filter(([, v]) => v)))}`;
  try { r = await api(url(), { timeout: 45000 }); } catch (e) { if (!stale(tok)) $("#as-filters").innerHTML = failed(e); return; }
  if (stale(tok)) return;
  const go = (patch) => {
    const n = { ...f, year: String(r.year), season: r.season, ...patch };
    location.hash = `#/anime/season?${new URLSearchParams(Object.fromEntries(Object.entries(n).filter(([k, v]) => v && !(k === "sort" && v === "popular"))))}`;
  };
  const si = r.seasons.indexOf(r.season);
  const step = (d) => { let i = si + d, y = r.year; if (i < 0) { i = 3; y -= 1; } if (i > 3) { i = 0; y += 1; } return { year: String(y), season: r.seasons[i] }; };
  const sel = (id, label, opts, val) => `<label class="d-sel"><span class="muted small">${label}</span><select id="${id}" class="field select" aria-label="${label}">${opts.map(([v, n]) =>
    `<option value="${esc(v)}" ${v === val ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>`;
  $("#as-filters").innerHTML = `<div class="actions"><button class="btn" id="as-prev">‹ Previous</button><b id="as-name">${esc(r.season[0] + r.season.slice(1).toLowerCase())} ${r.year}</b><button class="btn" id="as-next">Next ›</button></div>
    <div class="d-row">${sel("as-format", "Format", [["", "Any"], ...r.formats.map((x) => [x, x === "TV_SHORT" ? "TV short" : x === "MOVIE" ? "Film" : x])], f.format)}
      ${sel("as-genre", "Genre", [["", "Any"], ...r.genres.map((g) => [g, g])], f.genre)}
      ${sel("as-sort", "Sort", r.sorts.map((x) => [x.id, x.name]), f.sort)}</div>`;
  $("#as-prev").onclick = () => go(step(-1));
  $("#as-next").onclick = () => go(step(1));
  for (const [id, k] of [["as-format", "format"], ["as-genre", "genre"], ["as-sort", "sort"]]) $(`#${id}`).onchange = (e) => go({ [k]: e.target.value });
  let items = r.items;
  const draw = (more) => { $("#as-grid").innerHTML = items.length ? Anime.gridOf(items) : '<div class="empty">Nothing matches these filters.</div>'; $("#as-more").hidden = !more; };
  draw(r.more);
  moreButton($("#as-more button"), async () => {
    page += 1;
    let n;
    try { n = await api(url(), { timeout: 45000 }); } catch (er) { page -= 1; throw er; }   // (a failed page is asked for again next time)
    if (stale(tok)) return;
    items = items.concat(n.items); draw(n.more);
  }, $("#as-grid"));
}

// an anime's page: what it is, your list entry (status, progress, score, sub or dub), its episodes, its other seasons
async function renderAnimeShow(tok, id) {
  holdView();
  let p;
  try { p = await api(`/api/tv/anime/${id}`, { timeout: 60000 }); } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); return; }
  if (stale(tok)) return;
  const a = p.anime, movie = p.kind === "movie";
  let e = p.entry;
  const epShow = (x) => ({ title: `${a.name} · Ep ${x.n}${x.name ? ` · ${x.name}` : ""}`, name: a.name, show: p.item, season: 1, episode: x.n, episode_name: x.name,
    poster: a.poster, thumb: x.thumb || a.banner || a.poster, back: `#/anime/${a.id}` });
  const movieShow = () => ({ title: a.name, name: a.name, poster: a.poster, thumb: a.banner || a.poster, back: `#/anime/${a.id}` });
  // a long list (the owner's picks on the Long episode lists page, 2026-11-13: One Piece's 1,100+ episodes): over LONG,
  // blocks of BLOCK under headings that fold open and shut, one open at a time (the one with your next episode first),
  // each saying how far you are; jump to an episode by its number; Hide watched and Newest first. Only the open block
  // is drawn. (Story arcs from TMDB, where it has them, come next.)
  const LONG = 50, BLOCK = 50, long = !movie && p.episodes.length > LONG;
  // filler marks (Anime Filler List, from the server; the owner's pick): a mark on each, and Skip filler leaves them out of
  // the list and out of Play's next episode
  const hasFiller = long && p.episodes.some((x) => x.filler === "filler");
  let openAt = null;   // (the open block's first episode; null: the one with your next episode; -1: none)
  const optOn = (k) => !!store.get(ukey(`anEps.${k}`), false);
  // the blocks: the story arcs where the server has them from TMDB (One Piece's "East Blue", "Alabasta"…; the owner's pick),
  // and what no arc holds (an arc TMDB hasn't named yet, the newest episodes) in blocks of BLOCK
  const blocksOf = () => {
    const out = [], eps = p.episodes, arcs = p.arcs || [];
    let loose = [];
    const flush = () => {
      for (let i = 0; i < loose.length; i += BLOCK) { const part = loose.slice(i, i + BLOCK); out.push({ from: part[0].n, to: part.at(-1).n, eps: part }); }
      loose = [];
    };
    for (let i = 0; i < eps.length;) {
      const arc = arcs.find((x) => x.from <= eps[i].n && eps[i].n <= x.to);
      if (!arc) { loose.push(eps[i++]); continue; }
      flush();
      const part = [];
      while (i < eps.length && eps[i].n <= arc.to) part.push(eps[i++]);
      out.push({ from: part[0].n, to: part.at(-1).n, eps: part, name: arc.name });
    }
    flush();
    return out;
  };
  const epButton = (x, prog) => `<button class="episode ${x.n <= prog ? "seen" : ""}" data-ep="${x.n}" data-epid="${esc(x.id || "")}" data-hold ${p.playable && x.id ? "" : "disabled"}>
          <img loading="lazy" src="${img(x.thumb || a.banner || a.poster, 544)}" alt="">
          <span class="ep-text"><b>${x.n}. ${esc(x.name || `Episode ${x.n}`)}</b>${x.filler ? ` <span class="badge ep-filler">${x.filler === "filler" ? "Filler" : "Mixed: some filler"}</span>` : ""}<span class="muted small">${x.n <= prog ? "✓ watched" : esc(x.released || "")}</span>
          <span class="small">${esc(x.overview || "")}</span></span></button>`;
  // the list itself, into #an-eps (keep: an episode that must show even when watched ones are hidden: a jump to it)
  function drawEps(focus, keep) {
    const box = $("#an-eps");
    if (!box) return;
    const prog = e?.progress || 0;
    if (!long) { box.innerHTML = `<div class="episodes">${p.episodes.map((x) => epButton(x, prog)).join("")}</div>`; return; }
    const hide = optOn("hide"), newest = optOn("newest"), skipFill = hasFiller && optOn("skipfill");
    let blocks = blocksOf();
    const next = blocks.find((b) => b.to > prog) || blocks.at(-1);
    const open = openAt === -1 ? null : blocks.find((b) => b.from === openAt) || (openAt == null ? next : null);
    if (hide) blocks = blocks.filter((b) => b === open || b.to > prog);   // (a block you've finished: out of the way)
    if (newest) blocks = [...blocks].reverse();
    box.innerHTML = blocks.map((b) => {
      const seen = b.eps.filter((x) => x.n <= prog).length, isOpen = b === open;
      let eps = hide ? b.eps.filter((x) => x.n > prog || x.n === keep) : b.eps;
      if (skipFill) eps = eps.filter((x) => x.filler !== "filler" || x.n === keep);
      if (newest) eps = [...eps].reverse();
      return `<button class="ep-block${isOpen ? " open" : ""}" data-block="${b.from}" aria-expanded="${isOpen}">${svg(isOpen ? "down" : "right")}
          <b>${b.name ? esc(b.name) : `Episodes ${b.from}–${b.to}`}</b><span class="muted small">${b.name ? `${b.from}–${b.to} · ` : ""}${seen === b.eps.length ? "✓ All watched" : seen ? `${seen} of ${b.eps.length} watched` : `${b.eps.length} episodes`}</span></button>
        ${isOpen ? `<div class="episodes">${eps.map((x) => epButton(x, prog)).join("") || '<p class="muted small">All watched.</p>'}</div>` : ""}`;
    }).join("");
    if (focus) $(`#an-eps ${focus}`)?.focus({ preventScroll: false });
  }
  function jumpTo(n) {
    const x = p.episodes.find((y) => y.n === n);
    if (!x) { toast(`There's no episode ${n}`); return; }
    openAt = blocksOf().find((b) => b.from <= n && n <= b.to).from;
    drawEps(`[data-ep="${n}"]`, n);
    $(`#an-eps [data-ep="${n}"]`)?.scrollIntoView({ block: "center" });
  }
  // the number keys (a remote's digits, or a keyboard): an episode's number, 1.5 s after the last one, or Enter
  let typed = "", typedT = null;
  const onDigit = (ev) => {
    if (stale(tok) || !location.hash.startsWith(`#/anime/${a.id}`)) { document.removeEventListener("keydown", onDigit); return; }
    if (!long || ev.target.closest?.("input, textarea, select") || $("#menu:not([hidden])")) return;
    if (/^[0-9]$/.test(ev.key)) {
      typed = (typed + ev.key).slice(-5);
      let tag = $("#an-num");
      if (!tag) { tag = document.createElement("div"); tag.id = "an-num"; tag.className = "live-num"; tag.setAttribute("role", "status"); document.body.append(tag); }
      tag.textContent = `Episode ${typed}`;
      clearTimeout(typedT);
      typedT = setTimeout(go, 1500);
      ev.preventDefault();
    } else if (ev.key === "Enter" && typed) { ev.preventDefault(); go(); }
    function go() { clearTimeout(typedT); $("#an-num")?.remove(); const n = +typed; typed = ""; if (n) jumpTo(n); }
  };
  document.addEventListener("keydown", onDigit);   // (anywhere on the page: with nothing focused yet too, as a TV can be)
  // Remind me: its next episode's airing time (AniList's), when it's not on your Watching list (that tells you anyway)
  const remindable = () => a.next?.at && a.next.at * 1000 > Date.now() && !["CURRENT", "REPEATING"].includes(e?.status);
  const draw = () => {
    const prog = e?.progress || 0;
    const skipping = hasFiller && optOn("skipfill");   // (Skip filler: the next one that isn't)
    const nextEp = movie ? null : (skipping ? p.episodes.find((x) => x.n > prog && x.filler !== "filler") : p.episodes.find((x) => x.n === prog + 1))
      || (!e ? p.episodes[0] : null);
    const audio = e?.audio || p.audio;
    view.innerHTML = `<div class="title-page anime-page">
      ${a.banner ? `<div class="t-backdrop" style="background-image:url('${esc(img(a.banner, 1080))}')"></div>` : ""}
      <div class="t-top"><img class="t-poster" src="${img(a.poster, 544)}" alt="">
        <div class="t-info"><h1>${esc(p.show.name)}</h1>
          <div class="muted small">${esc([a.name !== p.show.name ? a.name : "", a.romaji && a.romaji !== a.name ? a.romaji : ""].filter(Boolean).join(" · "))}</div>
          <div class="muted">${esc([a.year, a.format === "MOVIE" ? "Film" : a.format, a.episodes ? `${a.episodes} episodes` : "", a.studio, a.genres.join(", "), a.score ? `★ ${a.score}` : ""].filter(Boolean).join(" · "))}</div>
          ${a.next?.at ? `<div class="note">Episode ${a.next.episode} comes out ${esc(Anime.airs(a.next.at))}</div>` : ""}
          <p>${esc(a.description)}</p>
          <div class="actions" id="an-actions">
            ${p.playable && (movie || nextEp) ? `<button class="btn accent" id="an-play">${svg("play")} ${movie ? "Play" : prog ? `Play episode ${nextEp.n}` : "Play episode 1"}</button>` : ""}
            <button class="btn" id="an-status">${svg(e ? "check" : "plus")} ${e ? esc(Anime.STATUS[e.status]) : "Add to your list"}</button>
            ${e && !movie ? `<span class="an-prog"><button class="btn small" id="an-minus" aria-label="One episode less">−</button>
              <b id="an-progress">Ep ${prog}${a.episodes ? ` / ${a.episodes}` : ""}</b><button class="btn small" id="an-plus" aria-label="One episode more">+</button></span>` : ""}
            <button class="btn" id="an-score">★ ${e?.score ? `${e.score}` : "Score"}</button>
            <button class="btn" id="an-audio" aria-pressed="${audio === "dub"}">${audio === "dub" ? "Dub" : "Sub"}</button>
            ${Kids.allowButton()}
            ${remindable() ? Remind.button("an-remind") : ""}
          </div>
          ${p.sites?.length ? Where.row({ sites: p.sites }) : ""}
          ${p.playable ? "" : `<p class="muted small">${p.kitsu ? 'To play it, add your addon (AIOStreams) link on the <a href="#/account">Account</a> page.' : "Encore can't find this one in anime addons yet."}</p>`}
        </div></div>
      ${p.show.seasons.length + p.show.extras.length > 1 ? `<div class="chips an-seasons" id="an-seasons">${[...p.show.seasons, ...p.show.extras].map((x) =>
        `<a class="chip an-tab ${x.id === a.id ? "active" : ""}" href="#/anime/${x.id}" data-keep-scroll aria-current="${x.id === a.id}"><b>${esc(x.label)}</b>
          <small>${esc(x.name)}${x.entry ? ` · ${esc(x.entry.status === "CURRENT" || x.entry.status === "REPEATING" ? `Ep ${x.entry.progress}` : Anime.STATUS[x.entry.status])}` : ""}</small></a>`).join("")}</div>` : ""}
      ${movie || !p.episodes.length ? "" : `<h2>Episodes</h2>${tvMode ? "" : `<p class="muted small ep-tip">${Desk.on ? "Click an episode to play it; right-click it (or its ⋮) for other versions, or to mark how far you are." : "Tap an episode to play it; long-press it (right-click with a mouse) for other versions, or to mark how far you are."}</p>`}
        ${long ? `<div class="chips ep-opts">${[["hide", "Hide watched"], ["newest", "Newest first"], ...(hasFiller ? [["skipfill", "Skip filler"]] : [])].map(([k, n]) => `<button class="chip" data-opt="${k}" aria-pressed="${optOn(k)}">${n}</button>`).join("")}
          ${tvMode ? "" : `<form class="ep-jump" role="search"><input type="number" id="an-jump" min="1" max="${p.episodes.at(-1).n}" placeholder="Go to episode" aria-label="Go to episode" enterkeyhint="go"></form>`}</div>
          ${tvMode ? `<p class="muted small ep-tip">Type an episode's number with the remote to go to it.</p>` : ""}` : ""}
        <div id="an-eps"></div>`}
      ${a.recommendations.length ? `<h2>More like this</h2>${Anime.row(a.recommendations)}` : ""}
    </div>`;
    drawEps();
    if (p.playable) Titles.prefetch([movie ? { kind: "movie", item: p.item } : nextEp?.id && { kind: "series", item: nextEp.id }]);   // (ready to play)
    const set = async (change, say) => {
      try { e = await Anime.save(a.id, change); if (say) toast(say); draw(); }
      catch (er) { toast(er.message); }
    };
    // Play (OK) plays at once, in the version most like the last one; hold OK, right-click or the menu key: its versions
    // (the UI audit's Q7, the owner's pick 2026-11-06; a computer did this already)
    const versions = () => (movie ? Titles.pick("movie", p.item, movieShow()) : Titles.pick("series", nextEp.id, epShow(nextEp)));
    $("#an-play")?.addEventListener("click", () => movie ? Titles.play("movie", p.item, movieShow(), Titles.lastVersion("movie", p.item) || undefined)
      : Titles.play("series", nextEp.id, epShow(nextEp), Titles.lastVersion("series", nextEp.id) || undefined));
    $("#an-play")?.addEventListener("hold", versions);
    $("#an-play")?.addEventListener("contextmenu", (ev) => { ev.preventDefault(); versions(); });
    $("#an-play")?.addEventListener("keydown", (ev) => { if (menuKey(ev)) { ev.preventDefault(); versions(); } });
    $("#an-status").onclick = () => Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(a.name)}</div><div class="t-sub">On your list as…</div></div></div>`,
      Anime.ORDER.map((s) => ({ label: Anime.STATUS[s], icon: e?.status === s ? "check" : "plus", run: () => set({ status: s }, Anime.STATUS[s]) }))
        .concat(e && !movie && prog > 0 ? [{ label: "Start over from episode 1", icon: "refresh", run: () => set({ status: "CURRENT", progress: 0, reset: true }, "Starting over from episode 1") }] : [])
        .concat(e ? [{ label: "Remove from your list", icon: "trash", danger: true, run: () => set({ remove: true }, "Removed from your list") }] : []));
    // set by hand (going back, Start over, an episode's menu): Trakt's older watches don't move it forward again
    $("#an-minus")?.addEventListener("click", () => prog > 0 && set({ progress: prog - 1, reset: true }));
    $("#an-plus")?.addEventListener("click", () => (!a.episodes || prog < a.episodes) && set({ progress: prog + 1 }));
    $("#an-score").onclick = () => Menu.show(`<div class="menu-head"><div><div class="t-title">Score ${esc(a.name)}</div><div class="t-sub">Out of 10</div></div></div>`,
      [10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map((n) => ({ label: `${n}`, icon: e?.score === n ? "check" : "star", run: () => set({ score: n }, `Scored ${n}`) }))
        .concat(e?.score ? [{ label: "Clear the score", icon: "close", run: () => set({ score: 0 }) }] : []));
    $("#an-audio").onclick = () => set({ audio: audio === "dub" ? "sub" : "dub" }, audio === "dub" ? "Subtitled versions first" : "Dubbed versions first");
    Kids.wireAllow(`anime:${a.id}`, p.show.name || a.name);
    if (remindable()) Remind.wire($("#an-remind"), { kind: "anime", id: a.id, episode: a.next.episode }, `anime:${a.id}:${a.next.episode}`,
      `Episode ${a.next.episode} · ${comingWhen({ at: a.next.at, timed: true })}`);
    $$(".ep-opts [data-opt]").forEach((c) => c.addEventListener("click", () => {
      const k = c.dataset.opt, on = !optOn(k);
      store.set(ukey(`anEps.${k}`), on);
      c.setAttribute("aria-pressed", String(on));
      if (k === "skipfill") { draw(); $(`.ep-opts [data-opt="${k}"]`)?.focus(); return; }   // (Play's next episode changes too)
      drawEps();
    }));
    $("#an-jump")?.closest("form").addEventListener("submit", (ev) => { ev.preventDefault(); const n = +$("#an-jump").value; if (n) jumpTo(n); });
    $("#an-eps")?.addEventListener("click", (ev) => {
      const h = ev.target.closest(".ep-block");
      if (h) {   // (a heading: its block opens, the one open closes; open: it closes)
        openAt = h.getAttribute("aria-expanded") === "true" ? -1 : +h.dataset.block;
        drawEps(`.ep-block[data-block="${h.dataset.block}"]`);
        return;
      }
      const b = ev.target.closest("[data-ep]"); if (!b) return;
      const x = p.episodes.find((y) => y.n === +b.dataset.ep);
      if (x?.id) Titles.play("series", x.id, epShow(x), Titles.lastVersion("series", x.id) || undefined);   // (OK plays; its versions are in its menu)
    });
    // an episode's menu (hold OK on the remote, long-press, right-click): where you are, set by hand
    const epMenu = (n) => Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(a.name)}</div><div class="t-sub">Episode ${n}</div></div></div>`, [
      ((x) => (x?.id ? { label: "Other versions…", icon: "plList", run: () => Titles.pick("series", x.id, epShow(x)) } : null))(p.episodes.find((y) => y.n === n)),
      { label: `Watched up to episode ${n}`, icon: "check", run: () => set({ progress: n, reset: true }, `Watched up to episode ${n}`) },
      ...(n <= prog ? [{ label: `Not watched from episode ${n}`, icon: "close", run: () => set({ progress: n - 1, reset: true }, `Episode ${n} is next`) }] : []),
    ]);
    const epAt = (ev) => +ev.target.closest?.("[data-ep]")?.dataset.ep || 0;
    $("#an-eps")?.addEventListener("hold", (ev) => { const n = epAt(ev); if (n) epMenu(n); });
    $("#an-eps")?.addEventListener("contextmenu", (ev) => { const n = epAt(ev); if (n) { ev.preventDefault(); epMenu(n); } });
    $("#an-eps")?.addEventListener("keydown", (ev) => { const n = menuKey(ev) && epAt(ev); if (n) { ev.preventDefault(); epMenu(n); } });
  };
  draw();
}

// Account → Shows: what gets a Skip button (intro, recap, credits: TheIntroDB's and IntroDB's times, else what was
// learned here from hand skips), and the profile's own TheIntroDB key for sending intros there (kept on the server)
async function showsPanel(el) {
  let k;
  try { k = await api("/api/tv/introdb"); } catch { el.innerHTML = ""; return; }
  if (!el.isConnected) return;
  el.innerHTML = `<h2 class="panel-h">Shows</h2>
    ${[["intro", "Intros", "The opening titles"], ["recap", "Recaps", "\u201cPreviously on\u2026\u201d"], ["outro", "Credits", "The end credits (also when Up next comes)"]].map(([c, name, what]) => {
      const v = (state.me.settings?.show_skip || {})[c] || "button";
      return `<label class="sb-row"><span>${name}<br><span class="muted small">${what}: TheIntroDB's and IntroDB's times, else what was learned here</span></span>
        <select class="field select" data-sskip="${c}" aria-label="${name}" style="max-width:240px">${[["button", "Show a Skip button"], ["auto", "Skip automatically"], ["off", "Do nothing"]]
          .map(([o, n]) => `<option value="${o}" ${o === v ? "selected" : ""}>${n}</option>`).join("")}</select></label>`;
    }).join("")}
    <p class="muted small">When you skip an intro by hand, Encore learns it for that show, for everyone on this server.</p>
    <div id="tidb">${k.connected
      ? `<div class="sb-row"><span>TheIntroDB: your key is set<br><span class="muted small">After you skip an intro by hand that TheIntroDB doesn't have, Encore offers to send it (you say yes each time)</span></span>
          <button class="btn small" id="tidb-off">Remove key</button></div>`
      : `<form class="row-form" id="tidb-form" autocomplete="off"><input class="field" name="key" type="password" placeholder="Your TheIntroDB API key (theintrodb.org → Account)" aria-label="TheIntroDB API key">
          <button class="btn small" type="submit">Save</button></form><p class="muted small">Optional: to send intros you skip to TheIntroDB. The key stays on your server.</p>`}</div>`;
  el.querySelectorAll("[data-sskip]").forEach((sel) => { sel.onchange = async () => {
    const show_skip = Object.fromEntries([...el.querySelectorAll("[data-sskip]")].map((x) => [x.dataset.sskip, x.value]));
    try { state.me = await api("/api/me/settings", { method: "POST", body: { show_skip } }); toast("Saved (from the next episode)"); } catch (er) { toast(er.message); }
  }; });
  el.querySelector("#tidb-off")?.addEventListener("click", async () => { try { await api("/api/tv/introdb", { method: "DELETE" }); toast("Key removed"); showsPanel(el); } catch (e) { toast(e.message); } });
  el.querySelector("#tidb-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/tv/introdb", { method: "POST", body: { key: e.target.key.value } }); toast("Key saved"); showsPanel(el); } catch (er) { toast(er.message); }
  });
}

// Account → Anime: sub or dub first, and AniList (connect from a phone: a QR code and a short link)
async function animePanel(el) {
  let t;
  try { t = await api("/api/tv/anilist"); } catch { el.innerHTML = ""; return; }
  if (!el.isConnected) return;
  const pref = state.me.settings?.anime_audio || "sub";
  el.innerHTML = `<h2 class="panel-h">Anime</h2>
    <label class="sb-row"><span>Play first<br><span class="muted small">Unless an anime's page says otherwise</span></span>
      <select id="an-pref" class="field select" style="max-width:200px"><option value="sub" ${pref === "sub" ? "selected" : ""}>Subtitled (sub)</option>
      <option value="dub" ${pref === "dub" ? "selected" : ""}>Dubbed (dub)</option></select></label>
    ${[["intro", "Intros", "The opening song"], ["recap", "Recaps", "What happened last time"], ["outro", "Credits", "The ending song and credits"]].map(([k, name, what]) => {
      const v = (state.me.settings?.anime_skip || {})[k] || "button";
      return `<label class="sb-row"><span>${name}<br><span class="muted small">${what} (AniSkip's timestamps, where people have added them)</span></span>
        <select class="field select" data-askip="${k}" aria-label="${name}" style="max-width:240px">${[["button", "Show a Skip button"], ["auto", "Skip automatically"], ["off", "Do nothing"]]
          .map(([o, n]) => `<option value="${o}" ${o === v ? "selected" : ""}>${n}</option>`).join("")}</select></label>`;
    }).join("")}
    <div id="an-anilist"></div>`;
  el.querySelectorAll("[data-askip]").forEach((sel) => { sel.onchange = async () => {
    const anime_skip = Object.fromEntries([...el.querySelectorAll("[data-askip]")].map((x) => [x.dataset.askip, x.value]));
    try { state.me = await api("/api/me/settings", { method: "POST", body: { anime_skip } }); toast("Saved"); } catch (er) { toast(er.message); }
  }; });
  el.querySelector("#an-pref").onchange = async (e) => {
    try { state.me = await api("/api/me/settings", { method: "POST", body: { anime_audio: e.target.value } }); toast("Saved"); } catch (er) { toast(er.message); }
  };
  const box = el.querySelector("#an-anilist");
  if (!t.available && !t.connected) { box.innerHTML = '<p class="muted small">AniList sync isn\'t set up on this server (ANILIST_CLIENT_ID, ANILIST_CLIENT_SECRET, ANILIST_REDIRECT_URL).</p>'; return; }
  if (t.connected) {
    box.innerHTML = `<div class="sb-row"><span>AniList<br><span class="muted small">${t.expired ? "The sign-in ran out: connect again."
      : `Connected as ${esc(t.username)}: your list is kept in step with AniList.${t.imported ? "" : " Importing…"}`}</span></span>
      <span class="actions"><button class="btn small" id="al-pull">Read again</button><button class="btn small" id="al-off">Disconnect</button></span></div>`;
    box.querySelector("#al-pull").onclick = async () => { try { await api("/api/tv/anilist", { method: "POST", body: { pull: true } }); toast("Reading your AniList list"); } catch (e) { toast(e.message); } };
    box.querySelector("#al-off").onclick = async () => { try { await api("/api/tv/anilist", { method: "DELETE" }); toast("AniList disconnected (your list stays here)"); animePanel(el); } catch (e) { toast(e.message); } };
    if (t.expired) box.insertAdjacentHTML("beforeend", '<button class="btn small" id="al-on">Connect again</button><div id="al-code"></div>');
  } else {
    box.innerHTML = `<div class="sb-row"><span>AniList<br><span class="muted small">Optional: your anime list on AniList and here, kept in step.</span></span>
      <button class="btn small" id="al-on">Connect AniList</button></div><div id="al-code"></div>`;
  }
  box.querySelector("#al-on")?.addEventListener("click", async (ev) => {
    ev.target.disabled = true;
    let s;
    try { s = await api("/api/tv/anilist", { method: "POST", body: { start: true } }); } catch (er) { toast(er.message); ev.target.disabled = false; return; }
    if (!el.isConnected) return;
    const code = box.querySelector("#al-code");
    code.innerHTML = `<div class="qr-row"><div class="qr" id="al-qr"></div><div><p>On your phone, scan the code or open</p><div class="code-big small-code">${esc(s.url.replace(/^https?:\/\//, ""))}</div>
      <p class="muted small">Then approve Encore on AniList. Your phone needs to reach this server (e.g. on Tailscale). The link lasts ${Math.round(s.expires_in / 60)} minutes.</p></div></div>`;
    try {
      await loadScript("/vendor/qrcode.js");
      const q = window.qrcode(0, "M"); q.addData(s.url); q.make();
      code.querySelector("#al-qr").innerHTML = q.createSvgTag({ cellSize: 5, margin: 2, scalable: true });
    } catch { /* the link is there to type */ }
    const until = Date.now() + s.expires_in * 1000;
    const poll = async () => {
      if (!el.isConnected) return;
      if (Date.now() > until) { code.innerHTML = '<p class="muted small">The link ran out. Connect again for a new one.</p>'; ev.target.disabled = false; return; }
      try { const n = await api("/api/tv/anilist"); if (n.connected && !n.expired) { toast(`AniList connected (${n.username})`); return animePanel(el); } } catch { /* try again */ }
      setTimeout(poll, 3000);
    };
    setTimeout(poll, 3000);
  });
}
// Pairing by a code or QR (the UI audit's Q5): this TV shows a code; a phone signed in to another profile that scans
// it or types its numbers controls this TV for 12 hours, until the TV unpairs everyone, or until another profile is
// on the TV (server: Screens.pair in server/tv.py). Not for kids profiles. The phone's side: renderPair.
function pairPanel(el) {
  if (!Screen.enabled()) { el.innerHTML = ""; el._html = ""; return; }
  const path = `/api/tv/screens/${Screen.id()}/pair`, where = tvMode ? "this TV" : "this screen";
  let paired = [];
  function row() {   // (drawn again only when it changed: the remote's card and a browser's focus stay on its button)
    const html = `<div class="sb-row"><span>Pair a phone<br><span class="muted small">A phone signed in to another profile can control ${where} for 12 hours: it scans a code, or types its numbers.</span></span>
      <button class="btn small" id="pair-show">Show a code</button></div>
      ${paired.length ? `<div class="sb-row" id="pair-who"><span>Paired now<br><span class="muted small">${esc(paired.join(", "))}</span></span>
        <button class="btn small" id="pair-off">Unpair everyone</button></div>` : ""}`;
    if (el._html === html && el.firstChild) return;
    el.innerHTML = html; el._html = html;
  }
  async function refresh() {
    try { paired = (await api(path)).paired; } catch { /* the screen may still be starting */ }
    if (el.isConnected) row();
  }
  // the code and its QR in a sheet (on a TV the page is cards: this shows there too); who pairs while it's open
  async function showCode() {
    let r;
    try { r = await api(path, { method: "POST", body: {} }); } catch (e) { toast(e.message); return; }
    const until = Date.now() + r.expires_in * 1000;
    let seen = r.paired.slice(), open = true;
    const who = () => (seen.length ? `Paired now: ${seen.join(", ")}` : "Nobody's paired yet");
    const left = () => Math.max(1, Math.ceil((until - Date.now()) / 60000));
    Menu.show(`<div class="menu-head pair-sheet"><div><div class="t-title">Pair a phone with ${esc(where)}</div>
      <div class="qr-row"><div class="qr" id="pair-qr"></div><div><p class="small">On the phone: scan this, or Cast → Pair with a TV's code, and type</p>
        <div class="code-big" id="pair-code">${esc(r.code.slice(0, 3))} ${esc(r.code.slice(3))}</div>
        <p class="muted small" id="pair-now">${esc(who())} · the code works for ${left()} minutes</p></div></div></div></div>`,
    [{ label: "Done", icon: "check", run: () => {} }], { onClose: () => { open = false; refresh(); } });
    try {
      await loadScript("/vendor/qrcode.js");
      const q = window.qrcode(0, "M"); q.addData(`${location.origin}/#/pair/${r.code}`); q.make();
      const box = $("#menu #pair-qr");
      if (box && open) box.innerHTML = q.createSvgTag({ cellSize: 5, margin: 2, scalable: true });
    } catch { /* the numbers are there to type */ }
    async function poll() {
      if (!open) return;
      try {
        const n = await api(path);
        if (!open) return;
        const added = n.paired.filter((x) => !seen.includes(x));
        if (added.length) toast(`${added.join(", ")} can control ${where} now`);
        seen = n.paired;
        const now = $("#menu #pair-now");
        if (!n.code || Date.now() > until) {
          if (now) now.textContent = `${who()} · the code ran out: Show a code for a new one`;
          $("#menu #pair-code")?.style.setProperty("opacity", ".35");
          return;
        }
        if (now) now.textContent = `${who()} · the code works for ${left()} more minutes`;
      } catch { /* try again */ }
      setTimeout(poll, 3000);
    }
    setTimeout(poll, 3000);
  }
  el.onclick = async (e) => {
    if (e.target.closest("#pair-show")) showCode();
    if (e.target.closest("#pair-off")) {
      try { paired = (await api(path, { method: "POST", body: { unpair: true } })).paired; row(); toast(`Nobody else controls ${where} now`); } catch (er) { toast(er.message); }
    }
  };
  row();
  refresh();
}
// A phone pairs with another profile's TV by its code (the TV's Account → Pair a phone; its QR opens #/pair/<code>)
async function renderPair(tok, code) {
  const h = "<h1>Pair with a TV</h1>";
  if (kidMode()) { view.innerHTML = `${h}<p class="muted">A kids profile can't control another profile's TV.</p>`; return; }
  view.innerHTML = `${h}<p class="muted small">On the TV: Account → Play from your phone → Pair a phone shows a code. This phone then controls that TV for 12 hours, whichever profile it's on.</p>
    <div class="panel"><form class="sb-row" id="pair-form"><input id="pair-in" class="field" style="max-width:220px;font-size:1.3rem;letter-spacing:.12em" inputmode="numeric"
      autocomplete="one-time-code" maxlength="7" placeholder="123 456" aria-label="The TV's code" value="${esc(code)}">
      <button class="btn" id="pair-go" type="submit">Pair</button></form><p class="muted small" id="pair-msg" role="status"></p></div>`;
  const msg = $("#pair-msg"), go = $("#pair-go");
  async function pair() {
    const c = $("#pair-in").value.replace(/\D/g, "");
    if (c.length !== 6) { msg.textContent = "The code is the 6 numbers on the TV"; return; }
    go.disabled = true; msg.textContent = "Pairing…";
    try {
      const r = await api("/api/tv/pair", { method: "POST", body: { code: c } });
      if (stale(tok)) return;
      const sc = (await api("/api/tv/screens")).screens.find((x) => x.id === r.screen.id) || r.screen;
      if (stale(tok)) return;
      history.replaceState(null, "", "#/pair");   // (Back from the remote: this page, without pairing again)
      toast(`Paired: this phone controls ${r.screen.name}`);
      await takeOver(sc);
    } catch (e) { if (!stale(tok)) { msg.textContent = e.message; go.disabled = false; } }
  }
  $("#pair-form").onsubmit = (e) => { e.preventDefault(); pair(); };
  if (code) pair(); else $("#pair-in").focus();
}
const loadScript = (src) => new Promise((ok, no) => {
  if (document.querySelector(`script[src="${src}"]`)) return ok();
  const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = no; document.head.append(s);
});

// ------------------------------------------------------------------ pages
async function renderHome(tok) {
  if (kidMode()) return Kids.home(tok);   // (a kids profile: its own, simpler Home)
  const recent = store.get(ukey("recentSearches"), []);
  view.innerHTML = `<h1>Hi, ${esc(state.me.username)}</h1>${Recap.banner("home")}
    <form class="search-box big" id="home-search" role="search" autocomplete="off">
      <span class="ts-icon">${svg("search")}</span>
      <input id="home-q" type="search" placeholder="Search YouTube" aria-label="Search" enterkeyhint="search">
    ${window.EncoreTVAndroid?.voiceSearch ? `<button type="button" class="icon-btn mic" data-voice aria-label="Search by voice">${svg("mic")}</button>` : ""}</form><ul id="home-sugg" class="sugg static" hidden></ul>
    ${recent.length ? `<h2>Recent searches</h2><div class="chips wrap">${recent.map((r) => `<a class="chip" href="#/search?s=yt&q=${enc(r)}">${esc(r)}</a>`).join("")}</div>` : ""}
    <div id="home-more">${loading()}</div>`;
  Search.attach($("#home-q"), $("#home-sugg"), $("#home-search"), "yt");   // (Home's box: YouTube)
  // Home's rows: the profile's own choice and order (Edit Home, at the bottom; settings tv_home), each loaded by
  // itself (a slow or failing one doesn't hold up the rest)
  const rows = HomeRows.list().filter((r) => r.on && HomeRows.allowed(r) && HomeRows.here(r));
  $("#home-more").innerHTML = rows.map((r) => `<div class="home-row" data-row="${r.id}"></div>`).join("") + `<div class="actions home-edit" hidden>
    <button class="btn" id="home-edit">${svg("gear")} Edit Home</button></div>`;
  $("#home-edit").onclick = () => HomeRows.edit();
  setTimeout(() => { if (!stale(tok)) $("#home-more .home-edit").hidden = false; }, 8000);   // (a row that's very slow doesn't hide it)
  const shared = {};   // (rows that share one answer: the anime home)
  let landed = false, broke = 0, why = null;
  await Promise.all(rows.map(async (r) => {
    let html = "";
    try { html = await HomeRows.load(r.id, shared); } catch (e) { broke++; why = e; html = r.id === "subs" ? failed(e) : ""; }
    if (stale(tok)) return;
    const box = $(`#home-more [data-row="${r.id}"]`);
    if (box) box.innerHTML = html;
    // the remote lands as soon as a YouTube row has something (an empty row isn't: it went to a recent search; the
    // banner isn't: OK there started a movie); with none, once all are in
    if (SpatialNav.on && html && !landed && YT_ROWS.has(r.id)) { landed = true; SpatialNav.settle(); }
  }));
  if (stale(tok)) return;
  // every row failed (the server can't be reached, or is down): one "Couldn't load this" and Try again, not a blank
  // Home; once the server answers, the Offline strip loads it again (the audit's change 7)
  if (rows.length && broke === rows.length) {
    $$("#home-more .home-row").forEach((b) => { b.innerHTML = ""; });
    $("#home-more").insertAdjacentHTML("afterbegin", `<div class="home-row" data-row="failed">${failed(why)}</div>`);
  }
  // (once the rows are in: while they load it was the only thing to land on, and the remote came back to it)
  $("#home-more .home-edit").hidden = false;
  if (SpatialNav.on) SpatialNav.settle();
}

// Home's Spotlight: a big banner (the title's backdrop, its logo or name, what it is, its description, Play or Resume and
// More info) for what you're watching and new episodes, moving on every 9 s, never while you're on it (the remote's
// focus, the mouse) or the page is out of sight; its dots pick one. On a phone or a tablet, swipe it left or right
// (the owner, 2026-11-04: "I expect I could swipe them"); the page still scrolls up and down over it
const Spotlight = (() => {
  let items = [], i = 0, timer = 0, swiped = 0;
  function slide(x) {
    Titles.known.set(x.id, x);
    const show = Titles.showFor(x), page = show.back;
    Titles.pending.set(x.id, show);
    const part = x.pos && x.dur && x.pos < x.dur;
    const label = part ? `Resume${x.season != null ? ` S${x.season} E${x.episode}` : ""}` : x.season != null ? `Play S${x.season} E${x.episode}` : "Play";
    const meta = [x.new ? "New episode" : x.next ? "Next up" : part ? timeLeft(x.pos, x.dur) : "",
      x.season != null ? `S${x.season} E${x.episode}${x.episode_name ? ` · ${x.episode_name}` : ""}` : "", x.year, (x.genres || []).join(", "), x.rating ? `★ ${x.rating}` : ""].filter(Boolean).join(" · ");
    // (a backdrop that won't load: the picture under it shows, the episode's or the poster; the owner's anime, 2026-11-05)
    const under = [x.thumb, x.poster].find((u) => u && u !== x.background);
    return `<div class="sp-art" style="background-image:url('${esc(img(x.background, 1080))}')${under ? `, url('${esc(img(under, 1080))}')` : ""}"></div>
      <div class="sp-text">${x.logo ? `<img class="sp-logo" src="${img(x.logo, 544)}" alt="${esc(x.name)}" data-name="${esc(x.name)}">` : `<h2 class="sp-name">${esc(x.name)}</h2>`}
        <div class="sp-meta">${esc(meta)}</div>${x.about ? `<p class="sp-about">${esc(x.about)}</p>` : ""}
        ${part ? `<div class="sp-prog"><span style="width:${Math.min(100, Math.round(100 * x.pos / x.dur))}%"></span></div>` : ""}
        <div class="actions"><a class="btn accent" href="#/play/${enc(x.id)}">${svg("play")} ${esc(label)}</a><a class="btn" href="${esc(page)}">More info</a></div></div>`;
  }
  function draw(box, from = 0) {
    const host = box.querySelector(".sp-slide"); if (!host || !items[i]) return;
    const had = host.contains(document.activeElement);   // (on its buttons: the new slide's Play; on a dot: stays there)
    host.innerHTML = slide(items[i]);
    box.querySelectorAll("[data-sp]").forEach((d) => d.setAttribute("aria-pressed", String(+d.dataset.sp === i)));
    if (had) host.querySelector(".btn.accent")?.focus({ preventScroll: true });
    host.classList.remove("sp-in-next", "sp-in-prev");
    if (from) { void host.offsetWidth; host.classList.add(from > 0 ? "sp-in-next" : "sp-in-prev"); }   // (slides in from the side it came from)
  }
  function go(box, step) {
    i = (i + step + items.length) % items.length;
    draw(box, step);
    tick();   // (a full 9 s on the one you swiped to)
  }
  function tick() {
    clearInterval(timer);
    timer = setInterval(() => {
      const b = $("#view .spotlight");
      if (!b) { clearInterval(timer); return; }
      if (document.hidden || b.matches(":hover") || b.contains(document.activeElement) || items.length < 2) return;
      i = (i + 1) % items.length; draw(b, 1);
    }, 9000);
  }
  // a finger (or a pen) sideways: the slide follows it, and past a fifth of the banner (or a quick flick) the next or the
  // one before comes in. Up and down is the page's (touch-action: pan-y), so scrolling over it still works
  function swipe(box) {
    let id = null, x0 = 0, y0 = 0, dx = 0, t0 = 0, sideways = false;
    const host = () => box.querySelector(".sp-slide");
    box.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse" || items.length < 2 || e.target.closest(".sp-dots")) return;
      id = e.pointerId; x0 = e.clientX; y0 = e.clientY; dx = 0; t0 = performance.now(); sideways = false;
    });
    box.addEventListener("pointermove", (e) => {
      if (e.pointerId !== id) return;
      dx = e.clientX - x0;
      if (!sideways && Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(e.clientY - y0)) { sideways = true; box.classList.add("sp-drag"); }
      if (sideways) host().style.transform = `translateX(${dx}px)`;
    });
    const end = (e) => {
      if (e.pointerId !== id) return;
      id = null;
      box.classList.remove("sp-drag");
      host().style.transform = "";
      if (!sideways) return;
      swiped = performance.now();   // (the tap that ends a swipe doesn't press Play)
      const flick = Math.abs(dx) > 30 && performance.now() - t0 < 250;
      if (e.type === "pointerup" && (Math.abs(dx) > box.clientWidth / 5 || flick)) go(box, dx < 0 ? 1 : -1);
    };
    box.addEventListener("pointerup", end);
    box.addEventListener("pointercancel", end);
    box.addEventListener("click", (e) => { if (performance.now() - swiped < 400) { e.preventDefault(); e.stopPropagation(); } }, true);
  }
  function html(list) {
    items = list; i = 0;
    clearInterval(timer);
    if (!items.length) return "";
    setTimeout(start, 0);
    return `<section class="spotlight" aria-roledescription="carousel" aria-label="Spotlight"><div class="sp-slide">${slide(items[0])}</div>
      ${items.length > 1 ? `<div class="sp-dots">${items.map((x, n) => `<button type="button" class="sp-dot" data-sp="${n}" aria-label="${esc(x.name)}" aria-pressed="${n === 0}"></button>`).join("")}</div>` : ""}</section>`;
  }
  function start() {
    const box = $("#view .spotlight"); if (!box) return;
    box.addEventListener("click", (e) => { const d = e.target.closest("[data-sp]"); if (d) { const was = i; i = +d.dataset.sp; draw(box, Math.sign(i - was)); tick(); } });
    swipe(box);
    tick();
  }
  return { html, get count() { return items.length; } };
})();

// the TV home screen's Play Next row (the app's WatchNext.kt; the owner's idea, 2026-11-04): Home's Continue watching,
// each card opening Encore TV on it (a public picture: the box's home screen has no sign-in)
function playNextRow(items) {
  const B = window.EncoreTVAndroid;
  if (typeof B?.setWatchNext !== "function") return;
  const pic = (u) => (typeof u === "string" && u.startsWith("https://") ? u : "");
  const list = items.slice(0, 12).map((x) => x.type === "addon" || String(x.id).startsWith("a:")
    ? { id: x.id, kind: x.season != null ? "episode" : "movie", title: x.name || x.title || "", episodeTitle: x.episode_name || "",
      sub: x.season != null ? `S${x.season} E${x.episode}${x.episode_name ? ` · ${x.episode_name}` : ""}` : "", art: pic(x.thumb || x.poster),
      pos: Positions.get(x.id) || x.pos || 0, dur: x.dur || 0, at: x.updated || 0, season: x.season ?? null, episode: x.episode ?? null, link: `#/play/${enc(x.id)}` }
    : { id: x.id, kind: "video", title: x.title || "", sub: x.channel?.name || "", art: pic(x.thumb), pos: Positions.get(x.id) || 0,
      dur: x.duration || 0, at: x.updated || 0, link: `#/watch/${enc(x.id)}` });
  try { B.setWatchNext(JSON.stringify(list)); } catch { /* an older app */ }
}

// Home's rows (HomeRows.list: in the profile's order, settings tv_home [{id, on}]; rows it doesn't know yet come at
// the end, shown). YouTube's first by default (the owner's choice), then movies, shows and anime
// the side menu's pages (and the Watch tabs, Live with them: the owner's pick on the UI audit): Back goes Home from them
const TOP_TABS = /^\/(foryou|watch|movies|shows|anime|live|search|library|alerts|account)$/;
// Home's YouTube rows: the remote lands on the first of these that has something (the owner's pick)
const YT_ROWS = new Set(["live", "subs", "foryou", "later"]);
// The addon's rows in the order the profile set in the new look's Edit Home (tv_rows: [{id: "<type>:<catalog id>", on}]),
// hidden ones left out; a row it hasn't placed keeps the addon's order, after the placed ones (0.2.286, the owner's c1)
function arrangeRows(rows) {
  const saved = state.me?.settings?.tv_rows || [];
  if (!saved.length) return rows;
  const at = new Map(saved.map((x, n) => [x.id, x]));
  const key = (r) => `${r.catalog.type}:${r.catalog.id}`;
  const pos = (r) => { const n = saved.findIndex((x) => x.id === key(r)); return n < 0 ? saved.length : n; };
  return rows.filter((r) => at.get(key(r))?.on !== false).map((r, n) => [r, n]).sort((a, b) => pos(a[0]) - pos(b[0]) || a[1] - b[1]).map(([r]) => r);
}
const HomeRows = (() => {
  const ROWS = [
    { id: "spotlight", name: "Spotlight", what: "A big banner: what to continue, and new episodes (not with the TV's focus pane)", need: "tv_addons" },
    { id: "continue", name: "Continue watching", what: "YouTube, movies, shows and anime, newest first" },
    { id: "live", name: "Live now", what: "Channels you follow that are live, and what's coming up" },
    { id: "subs", name: "New from your subscriptions", what: "YouTube" },
    { id: "foryou", name: "For you", what: "YouTube's picks and what you watch here" },
    { id: "later", name: "Watch later", what: "YouTube" },
    { id: "alerts", name: "New for you", what: "New episodes, anime and videos from channels with a bell" },
    { id: "newEpisodes", name: "New episodes", what: "Shows you follow", need: "tv_addons" },
    { id: "coming", name: "Coming this week", what: "New episodes of shows you follow, anime you're watching and reminders, the next 7 days", need: ["tv_addons", "tv_anime"] },
    { id: "pickup", name: "Pick back up?", what: "Shows and movies you stopped partway, over 3 weeks ago", need: "tv_addons" },
    { id: "library", name: "Your list", what: "Movies and shows you want to watch or are watching", need: "tv_addons" },
    { id: "titlesForYou", name: "For you: movies and shows", what: "What's like what you watched here, and on Trakt", need: "tv_addons" },
    { id: "animePlan", name: "Anime: plan to watch", what: "From your anime list", need: "tv_anime" },
  ];
  const byId = Object.fromEntries(ROWS.map((r) => [r.id, r]));
  function list() {
    const saved = (state.me?.settings?.tv_home || []).filter((x) => byId[x.id]);
    const out = saved.map((x) => ({ ...byId[x.id], on: x.on !== false }));
    // (a row it saved without, a new one say: shown, in its usual place, right after the row it usually follows)
    ROWS.forEach((r, n) => {
      if (out.some((x) => x.id === r.id)) return;
      out.splice(n ? out.findIndex((x) => x.id === ROWS[n - 1].id) + 1 : 0, 0, { ...r, on: true });
    });
    return out;
  }
  const allowed = (r) => !r.need || [].concat(r.need).some((f) => Features.has(f));
  const here = (r) => r.id !== "spotlight" || !document.body.classList.contains("fp-on");   // (the TV's focus pane does the Spotlight's job)
  const sh = { shelf: true };
  const head = (title, link, label = "See all") => link ? `<div class="shelf-head"><h2>${title}</h2><a class="chip small" href="${link}">${label}</a></div>` : `<h2>${title}</h2>`;
  const animeHome = (shared) => (shared.anime = shared.anime || api("/api/tv/anime/home", { timeout: 60000 }));
  async function load(id, shared) {
    if (id === "continue") {
      const [yt, ti] = await Promise.all([api("/api/tv/continue"),
        Features.has("tv_addons") ? api("/api/tv/addon/continue", { timeout: 60000 }).catch(() => ({ items: [] })) : { items: [] }]);
      Positions.merge(yt.items); Positions.merge(ti.items);
      const vids = yt.items.filter((v) => Positions.get(v.id) > 0);   // (this device may know it's finished since)
      const items = [...vids, ...ti.items].sort((a, b) => (b.updated || 0) - (a.updated || 0)).slice(0, 16);
      if (ti.items.length) Titles.prefetch(ti.items.slice(0, 2).map((x) => Titles.parse(x.id)));
      playNextRow(items);
      return items.length ? `<h2>Continue watching</h2>${grid(items, { ...sh, meta: { single: true } })}` : "";
    }
    if (id === "spotlight") {
      const r = await api("/api/tv/addon/spotlight", { timeout: 60000 });
      return Spotlight.html(r.items || []);
    }
    if (id === "alerts") {
      const r = await Alerts.load();
      return r.items.length ? head("New for you", "#/alerts") + Alerts.list(r.items.slice(0, 6), r.seen) : "";
    }
    if (id === "live") {
      const ln = await api("/api/tv/live-now");
      return (ln.live.length ? `<h2><span class="badge live">LIVE</span> Live now</h2>${grid(ln.live, sh)}` : "") +
        (ln.upcoming.length ? `<h2>Coming up live</h2>${grid(ln.upcoming.slice(0, 8), sh)}` : "");
    }
    if (id === "subs") {
      if (!state.subs.size && !state.me.youtube) return '<div class="empty">Subscribe to channels to see their new videos here.</div>';
      const f = await api("/api/tv/feed", { timeout: 45000 });
      return f.items.length ? `<h2>New from your subscriptions</h2>${grid(f.items.slice(0, 48), sh)}` : "";
    }
    if (id === "foryou") {
      const r = await api("/api/tv/recommended", { timeout: 60000 });
      return r.items.length ? head("For you", "#/foryou") + grid(r.items.slice(0, 30), sh) : "";
    }
    if (id === "later") {
      const r = await api("/api/tv/later", { timeout: 45000 });
      return r.items.length ? head("Watch later", "#/later") + grid(r.items.slice(0, 30), sh) : "";
    }
    if (id === "newEpisodes") {
      const ne = await api("/api/tv/addon/new-episodes", { timeout: 60000 });
      return ne.new?.length ? head("New episodes", "#/movies/follows", "Shows you follow") + grid(ne.new, sh) : "";
    }
    if (id === "coming") {
      const r = await api("/api/tv/coming", { timeout: 60000 });
      return r.items?.length ? `<h2>Coming this week</h2><div class="grid shelf">${r.items.map(comingCard).join("")}</div>` : "";
    }
    if (id === "pickup") {
      const r = await api("/api/tv/addon/pickup", { timeout: 60000 });
      Positions.merge((r.items || []).filter((x) => x.pos));
      return r.items?.length ? `<h2>Pick back up?</h2>${grid(r.items, sh)}` : "";
    }
    if (id === "library") {
      const lib = await api("/api/tv/addon/library");
      const items = (lib.items || []).filter((x) => x.status !== "watched").sort((x, y) => ((y.status === "watching") - (x.status === "watching")) || y.updated - x.updated);
      return items.length ? head("Your list", "#/movies/library") + `<div class="grid posters row">${items.slice(0, 20).map(Library.card).join("")}</div>` : "";
    }
    if (id === "titlesForYou") {   // (the owner's s3: For you for movies and shows, as a row; YouTube's For you is the foryou row)
      const r = await api("/api/tv/addon/foryou", { timeout: 60000 });
      return r.items?.length ? head("For you: movies and shows", "#/movies/foryou") + `<div class="grid posters row">${r.items.slice(0, 20).map(tcard).join("")}</div>` : "";
    }
    if (id === "animePlan") {
      const h = await animeHome(shared);
      return h.planning?.length ? head("Anime: plan to watch", "#/anime/list?status=PLANNING") + Anime.row(h.planning) : "";
    }
    return "";
  }
  // Edit Home: each row with Up, Down and Shown / Hidden (big, for the remote); Done saves it for this profile
  function edit() {
    let rows = list().filter(allowed);
    const draw = () => `<div class="menu-head"><div><div class="t-title">Edit Home</div><div class="t-sub">Your rows and their order, for this profile on every device</div>
      <div class="home-ed" id="home-ed">${rows.map((r, i) => `<div class="sb-row home-ed-row ${r.on ? "" : "off"}"><span>${esc(r.name)}<br><span class="muted small">${esc(r.what)}</span></span>
        <span class="fx-step"><button class="btn small" data-ed="up" data-i="${i}" aria-label="Move ${esc(r.name)} up" ${i ? "" : "disabled"}>↑</button>
        <button class="btn small" data-ed="down" data-i="${i}" aria-label="Move ${esc(r.name)} down" ${i < rows.length - 1 ? "" : "disabled"}>↓</button>
        <button class="btn small" data-ed="on" data-i="${i}" aria-pressed="${r.on}">${r.on ? "Shown" : "Hidden"}</button></span></div>`).join("")}</div></div></div>`;
    const items = [{ label: "Done", icon: "check", run: async () => {
      try { state.me = await api("/api/me/settings", { method: "POST", body: { tv_home: rows.map((r) => ({ id: r.id, on: r.on })) } }); toast("Home saved"); route(); }
      catch (e) { toast(e.message); }
    } }, { label: "Back to the usual rows", icon: "close", run: async () => {
      try { state.me = await api("/api/me/settings", { method: "POST", body: { tv_home: [] } }); toast("Home: the usual rows"); route(); } catch (e) { toast(e.message); }
    } }];
    const id = Menu.show(draw(), items);
    const wire = (focus) => {
      const box = $("#home-ed"); if (!box) return;
      box.onclick = (e) => {
        const b = e.target.closest("[data-ed]"); if (!b) return;
        const i = +b.dataset.i, what = b.dataset.ed;
        let to = i;
        if (what === "on") rows[i] = { ...rows[i], on: !rows[i].on };
        else { to = what === "up" ? i - 1 : i + 1; [rows[i], rows[to]] = [rows[to], rows[i]]; }
        Menu.update(id, draw(), items);
        wire(`[data-ed="${what}"][data-i="${to}"]`);
      };
      const f = focus && box.querySelector(focus);
      (f && !f.disabled ? f : box.querySelector("button:not([disabled])"))?.focus();   // (scrolled into view: the list can be taller than the sheet)
    };
    wire();
  }
  return { ROWS, list, allowed, here, load, edit };
})();

const FILTERS = [["", "All"], ["videos", "Videos"], ["channels", "Channels"], ["playlists", "Playlists"]];
// What the Search page (and the top bar's box) searches: YouTube, Movies & shows, or Anime (the owner: "don't assume one
// or the other"). It asks the first time (nothing picked), then starts on the last pick (per profile on this device)
const SearchSrc = (() => {
  const NAMES = { yt: "YouTube", titles: "Movies & shows", anime: "Anime" };
  const HINT = { yt: "Search YouTube", titles: "Search movies and shows", anime: "Search anime" };
  const EMPTY = { yt: "Find any video, channel or playlist on YouTube.", titles: "Find a movie or a show in your addon.", anime: "Find an anime on AniList." };
  const all = () => ["yt", ...(Features.has("tv_addons") ? ["titles"] : []), ...(Features.has("tv_anime") ? ["anime"] : [])];
  const saved = () => { const v = store.get(ukey("searchSrc"), ""); return all().includes(v) ? v : ""; };
  // the one to use now: the only one there is, or the last pick ("" = not picked yet: ask)
  const now = () => (all().length === 1 ? "yt" : saved());
  const pick = (v) => { if (all().includes(v)) store.set(ukey("searchSrc"), v); };
  return { NAMES, HINT, EMPTY, all, now, pick };
})();

async function renderSearch(tok, q, f, s) {
  const srcs = SearchSrc.all();
  if (s && srcs.includes(s)) SearchSrc.pick(s); else s = SearchSrc.now();
  const recent = store.get(ukey("recentSearches"), []);
  const sw = srcs.length > 1 ? `<div class="chips search-src" role="tablist" aria-label="What to search">${srcs.map((v) =>
    `<a class="chip ${v === s ? "active" : ""}" role="tab" aria-selected="${v === s}" href="#/search?s=${v}${q ? `&q=${enc(q)}` : ""}">${esc(SearchSrc.NAMES[v])}</a>`).join("")}</div>` : "";
  view.innerHTML = `${sw}
    <form class="search-box" id="page-search" autocomplete="off" role="search">
      <span class="ts-icon">${svg("search")}</span>
      <input id="page-q" type="search" placeholder="${s ? SearchSrc.HINT[s] : "Pick what to search first"}" value="${esc(q)}" aria-label="Search" enterkeyhint="search">
    ${window.EncoreTVAndroid?.voiceSearch && s === "yt" ? `<button type="button" class="icon-btn mic" data-voice aria-label="Search by voice">${svg("mic")}</button>` : ""}</form><ul id="page-sugg" class="sugg static" hidden></ul>
    ${q && s === "yt" ? `<div class="chips">${FILTERS.map(([v, l]) => `<a class="chip ${f === v ? "active" : ""}" href="#/search?s=yt&q=${enc(q)}${v ? "&f=" + v : ""}">${l}</a>`).join("")}</div>` : ""}
    <div id="results">${!s ? '<div class="empty">What would you like to search? Pick YouTube, Movies &amp; shows or Anime above.</div>'
      : q ? loading() : `<div class="empty">${esc(SearchSrc.EMPTY[s])}</div>`}</div>`;
  Search.attach($("#page-q"), $("#page-sugg"), $("#page-search"), s || "");
  // (a tap anywhere on the box, its icon or its edge, is a tap in it: the owner, 0.2.286)
  $("#page-search").addEventListener("click", (e) => { if (!e.target.closest("button, input")) $("#page-q").focus(); });
  // (up from the box: the section it searches, not whichever chip is nearest: the QA report landed on Anime)
  $("#page-q").addEventListener("keydown", (e) => {
    if (e.key !== "ArrowUp" || !tvMode) return;
    const c = $(".search-src .chip.active") || $(".search-src .chip");
    if (c) { e.preventDefault(); e.stopPropagation(); c.focus({ preventScroll: true }); }
  });
  $("#top-q").value = q;
  if (!q || !s) { if (window.innerWidth < 900 && s) $("#page-q").focus(); else if (!s) $(".search-src .chip")?.focus({ preventScroll: true }); return; }
  if (s === "titles") return titleResults(tok, q, $("#results"));
  if (s === "anime") return animeResults(tok, q, $("#results"));
  store.set(ukey("recentSearches"), [q, ...recent.filter((r) => r.toLowerCase() !== q.toLowerCase())].slice(0, 12));
  // (still this search's page: its spinner is up for these words; a redraw meanwhile left it spinning for good)
  const mine = () => !stale(tok) || (location.hash.startsWith("#/search") && $("#page-q")?.value === q && !!$("#results .spinner"));
  // the first page at once (one request to YouTube), the rest asked for meanwhile and shown as you near the end (the QA
  // report's B7: searches took 5 to 10 s)
  const base = `/api/tv/search?q=${enc(q)}${f ? "&f=" + enc(f) : ""}`;
  const all = api(base, { timeout: 30000 });
  all.catch(() => {});
  try {
    const { results } = await api(base + "&first=1", { timeout: 25000 });
    if (!mine()) return;
    const chans = results.filter((c) => c.type === "channel");
    const rest = results.filter((c) => c.type !== "channel");
    $("#results").innerHTML = (chans.length ? grid(chans, { cls: "channels" }) : "") + grid(rest, { empty: "Nothing found." })
      + (rest.length >= 15 ? '<div class="more-row" id="sr-more"><button class="btn">More results</button></div>' : "");
    const shown = new Set(results.map((x) => x.id));
    moreButton($("#sr-more button"), async () => {
      const more = (await all).results.filter((x) => x.type !== "channel" && !shown.has(x.id));
      const box = $("#results .grid:not(.channels)");
      if (more.length && box) box.insertAdjacentHTML("beforeend", more.map((v) => v.type === "video" ? vcard(v, regList(more)) : pcard(v)).join(""));
      more.forEach((x) => shown.add(x.id));
      $("#sr-more")?.remove();   // (one more page: YouTube's second)
    }, $("#results .grid:not(.channels)"));
  } catch (e) { if (mine()) $("#results").innerHTML = failed(e.name === "AbortError" ? new Error("YouTube took too long to answer") : e); }
}

async function renderWatch(tok, id, qs) {
  const found = Lists.get(+qs.get("l")), fromList = found?.single ? null : found;   // (Continue watching: one video, then suggestions)
  if (Cast.screen && !tvMode && qs.get("here") !== "1") {   // casting: it plays on the screen
    view.innerHTML = loading(`Sending to ${Cast.screen.name}…`);
    try {
      const v = fromList?.items.find((x) => x.id === id) || await api(`/api/tv/watch/${enc(id)}`);
      if (stale(tok)) return;
      const rest = fromList ? fromList.items.slice(fromList.items.findIndex((x) => x.id === id) + 1) : [];
      await castTo(Cast.screen, v, Positions.get(id), [...Queue.items, ...rest].slice(0, 50));
      location.replace(`#/remote/${enc(Cast.screen.id)}`);
    } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
    return;
  }
  view.innerHTML = `<div class="watch">
    <div class="w-main"><div id="stage-slot" class="stage-slot"></div><div id="w-info">${loading()}</div></div>
    <aside class="w-side"><div id="w-queue"></div><h2 class="w-side-h">Up next <button class="chip small" id="w-shuffle" aria-pressed="${Player.shuffled}">${svg("shuffle")} Shuffle</button> <button class="chip small" id="w-hidew" aria-pressed="${Player.hideWatched}" title="Leave videos you've watched out of Up next">Hide watched</button></h2><div id="w-related">${loading()}</div></aside></div>`;
  drawQueue();
  Player.place();
  let d;
  const start = Math.max(0, +qs.get("t") || 0);   // (a link with a time: youtu.be/…?t=90)
  try { d = await Player.open(id, { ...(fromList ? { queue: fromList.items, whole: !!fromList.whole } : {}), ...(start ? { start } : {}) }); }
  catch (e) { if (!stale(tok)) { $("#w-info").innerHTML = failed(e); $("#w-related").innerHTML = ""; } return; }
  if (stale(tok)) return;
  const ch = d.channel || {};
  $("#w-info").innerHTML = `
    ${d.offline ? '<div class="note">YouTube can\'t be reached right now: playing the copy on your server.</div>' : ""}
    <h1 class="w-title">${esc(d.title)}</h1>
    <div class="w-row">
      ${ch.id ? `<a class="w-channel" href="#/channel/${enc(ch.id)}">${esc(ch.name)}</a>` : `<span class="w-channel">${esc(ch.name || "")}</span>`}
      ${d.subscribers != null ? `<span class="muted small">${n0(d.subscribers)} subscribers</span>` : ""}
      ${ch.id ? subButton({ id: ch.id, title: ch.name }) : ""}
      <span class="w-actions">
        <button class="btn" id="w-like" aria-pressed="${state.likes.has(d.id)}">${svg(state.likes.has(d.id) ? "heartOn" : "heart")} Like</button>
        <button class="btn" id="w-save">${svg("plList")} Save</button>
        ${tvMode ? "" : `<button class="btn" id="w-share" aria-label="Share">${svg("share")} Share</button>`}
        <button class="btn" id="w-dl" aria-label="Download">${svg("download")}${state.server[d.id] && state.me?.is_admin ? " On server" : ""}</button>
        ${tvMode ? "" : `<button class="btn" id="w-cast" aria-label="Play on your TV">${svg("cast")}</button>`}
        <button class="btn" id="w-more" aria-label="More: queue, Watch later">${svg("more")}</button>
        <select id="quality" class="field select" aria-label="Quality" hidden></select>
        <label class="toggle small"><input type="checkbox" id="w-autoplay" ${Player.autoplay() ? "checked" : ""}> Autoplay</label>
      </span>
    </div>
    <details class="w-desc"><summary>${esc(meta(d))}${d.likes != null ? ` • ${n0(d.likes)} likes` : ""}</summary>
      ${d.chapters?.length > 1 ? `<div class="chapters">${d.chapters.map((c) => `<button class="chip" data-seek="${c.start}">${fmtTime(c.start)} ${esc(c.title)}</button>`).join("")}</div>` : ""}
      <p>${linkify(d.description || "")}</p></details>
    <details class="w-comments" id="w-comments"><summary>Comments${d.comments != null ? ` · ${n0(d.comments)}` : ""}</summary>
      <div class="chips" id="cm-sort"><button class="chip active" data-sort="top">Top</button><button class="chip" data-sort="new">Newest</button></div>
      <div id="cm-list"></div><div class="more-row" id="cm-more" hidden><button class="btn">Load more</button></div></details>`;
  Comments.attach(d.id);
  Quality.draw();
  if (ch.id) wireSub($("#w-info"), { id: ch.id, title: ch.name });
  $("#w-like").onclick = async (e) => {
    const b = e.currentTarget, on = !state.likes.has(d.id);
    await setLike(d, on);
    b.setAttribute("aria-pressed", state.likes.has(d.id)); b.innerHTML = `${svg(state.likes.has(d.id) ? "heartOn" : "heart")} Like`;
  };
  $("#w-save").onclick = () => pickPlaylist([d]);
  $("#w-dl").onclick = () => downloadMenu(d);
  $("#w-more").onclick = () => videoMenu(d);
  $("#w-cast")?.addEventListener("click", () => castMenu(d));
  $("#w-share")?.addEventListener("click", () => shareMenu(d));
  $("#w-shuffle").onclick = (e) => { Player.shuffle(!Player.shuffled); e.currentTarget.setAttribute("aria-pressed", Player.shuffled); };
  $("#w-hidew").onclick = () => Player.setHideWatched(!Player.hideWatched);
  $("#w-related").addEventListener("click", (e) => { if (e.target.closest("[data-showw]")) Player.setHideWatched(false); });
  $("#w-autoplay").onchange = (e) => store.set(ukey("autoplay"), e.target.checked);
  $("#w-info").addEventListener("click", (e) => {
    const b = e.target.closest("[data-seek]");
    if (b) { Player.engine.time = +b.dataset.seek; Player.engine.play(); }
  });
  const { queue, qi } = Player.queueInfo();
  const upQueue = queue.slice(qi + 1);
  try {
    const [r] = await Promise.all([api(`/api/tv/related/${enc(id)}`), Seen.load()]);
    if (stale(tok)) return;
    Player.setRelated(r.items);
    Player.drawRelatedHere();
  } catch (e) { if (!stale(tok)) $("#w-related").innerHTML = upQueue.length ? grid(upQueue, { cls: "list" }) : ""; }
}

// the queue, on the watch page above "Up next"
function drawQueue() {
  const el = $("#w-queue"); if (!el) return;
  const q = Queue.items;
  el.innerHTML = q.length ? `<div class="shelf-head"><h2 class="w-side-h">Queue · ${q.length}</h2><button class="btn small" id="q-clear">Clear</button></div>
    <div class="queue">${q.map((v, i) => `<div class="q-row"><a class="q-item" href="#/watch/${enc(v.id)}"><img loading="lazy" src="${img(v.thumb, 226)}" alt="">
      <span><span class="v-title">${esc(v.title)}</span><span class="v-sub">${esc(v.channel?.name || "")}</span></span></a>
      ${i ? `<button class="icon-btn" data-qup="${esc(v.id)}" aria-label="Move up">${svg("up")}</button>` : ""}
      <button class="icon-btn" data-qrm="${esc(v.id)}" aria-label="Remove ${esc(v.title)} from the queue">${svg("close")}</button></div>`).join("")}</div>` : "";
  $("#q-clear")?.addEventListener("click", () => Queue.clear());
  el.querySelectorAll("[data-qrm]").forEach((b) => b.addEventListener("click", () => Queue.remove(b.dataset.qrm)));
  el.querySelectorAll("[data-qup]").forEach((b) => b.addEventListener("click", () => Queue.up(b.dataset.qup)));
  el.querySelectorAll(".q-item").forEach((a) => a.addEventListener("click", () => Queue.remove(decodeURIComponent(a.getAttribute("href").split("/").pop()))));
}
document.addEventListener("tv-queue", drawQueue);

// read-only comments: fetched only when you open them, so videos start just as fast
const Comments = (() => {
  let vid = null, sort = "top", page = 0, busy = false;
  const one = (c, tv) => `<div class="comment"${tv ? ` tabindex="0" data-ov="reply" data-cid="${esc(c.id)}"` : ""}>
      ${c.thumb ? `<img class="cm-avatar" loading="lazy" src="${img(c.thumb, 60)}" alt="">` : `<span class="cm-avatar">${esc((c.author || "?").replace("@", "").slice(0, 1).toUpperCase())}</span>`}
      <div class="cm-body"><div class="cm-head">
        ${c.author_id ? `<a href="#/channel/${enc(c.author_id)}" class="${c.uploader ? "cm-up" : ""}">${esc(c.author)}</a>` : `<span class="${c.uploader ? "cm-up" : ""}">${esc(c.author)}</span>`}
        <span class="muted small">${esc(c.when || ago(c.published))}</span>
        ${c.pinned ? '<span class="cm-tag">Pinned</span>' : ""}${c.hearted ? '<span class="cm-tag heart">♥ by the creator</span>' : ""}</div>
        <div class="cm-text">${linkify(c.text || "")}</div>
        ${c.likes ? `<div class="muted small">${svg("heart")} ${n0(c.likes)}</div>` : ""}</div></div>`;
  async function load(more) {
    if (busy || !vid) return;
    busy = true;
    const my = vid, list = $("#cm-list"), btn = $("#cm-more");
    if (!more) { page = 0; list.innerHTML = loading("Getting comments from YouTube…"); btn.hidden = true; }   // (Load more stays put while it loads: hiding it would drop a TV's focus)
    try {
      const r = await api(`/api/tv/comments/${enc(vid)}?sort=${sort}&page=${page + 1}`, { timeout: 60000 });
      if (my !== vid || !list.isConnected) return;
      page = r.page;
      const html = r.items.map(one).join("");
      if (more) list.insertAdjacentHTML("beforeend", html);
      else list.innerHTML = html || `<div class="empty small">${esc(r.error || "No comments (or they're turned off for this video).")}</div>`;
      btn.hidden = !r.more;
    } catch (e) { if (list.isConnected) list.innerHTML = failed(e); }
    finally { busy = false; }
  }
  function attach(id) {
    vid = id; sort = "top"; page = 0;
    const box = $("#w-comments"); if (!box) return;
    box.addEventListener("toggle", () => { if (box.open && !page) load(false); });
    $("#cm-sort").addEventListener("click", (e) => {
      const b = e.target.closest("[data-sort]"); if (!b || b.dataset.sort === sort) return;
      sort = b.dataset.sort;
      $$("#cm-sort .chip").forEach((x) => x.classList.toggle("active", x === b));
      load(false);
    });
    moreButton($("#cm-more button"), () => load(true), $("#cm-list"), { auto: false });   // (comments: by hand, the owner's choice)
  }
  return { attach, one };
})();

// links and timestamps in descriptions (text is escaped first; only http(s) links)
function linkify(text, seek = true) {
  const out = esc(text)
    .replace(/https?:\/\/[^\s<]+/g, (u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`)
    .replace(/\n/g, "<br>\n");
  return seek ? out.replace(/(^|\s)((?:\d{1,2}:)?\d{1,2}:\d{2})(?=\s|<br>|$)/gm, (m, sp, t) => `${sp}<button class="ts" data-seek="${t.split(":").reduce((a, b) => a * 60 + +b, 0)}">${t}</button>`) : out;
}

async function renderChannel(tok, id, tab, sort = "newest", q = "") {
  view.innerHTML = loading();
  const url = (page) => `/api/tv/channel/${enc(id)}?tab=${enc(tab)}&sort=${enc(sort)}${q ? "&q=" + enc(q) : ""}&page=${page}`;
  const link = (o) => `#/channel/${enc(id)}?` + new URLSearchParams({ tab, sort, ...(q ? { q } : {}), ...o }).toString();
  try {
    const c = await api(url(1), { timeout: 60000 });
    if (stale(tok)) return;
    const tabs = [["videos", "Videos"], ["shorts", "Shorts"], ["streams", "Live"], ["playlists", "Playlists"], ...(kidMode() ? [] : [["related", "Related"]])];   // (not for kids: they could be any channel)
    const rel = tab === "related" && !q;   // (channels like it: what YouTube suggests next to its videos, its featured ones, and the other profiles here)
    const sorts = [["newest", "Newest"], ["popular", "Popular"], ["oldest", "Oldest"]];
    view.innerHTML = `
      ${c.banner ? `<div class="banner"><img src="${img(c.banner, 1080)}" alt=""></div>` : ""}
      <div class="ch-head"><img class="ch-avatar" src="${img(c.thumb, 226)}" alt="">
        <div><h1>${esc(c.name)}</h1>${subButton({ id: c.id, title: c.name, thumb: c.thumb, subtitle: c.subscribers != null ? n0(c.subscribers) + " subscribers" : "" })}
        ${/^UC/.test(c.id) ? Alerts.bellButton({ id: c.id, title: c.name }) : ""}
        ${state.me.is_admin && /^UC/.test(c.id) ? `<button class="btn small" id="ch-record">${svg("rec")} Record live streams</button>` : ""}<div class="muted small">${[c.handle, c.subscribers != null ? n0(c.subscribers) + " subscribers" : ""].filter(Boolean).map(esc).join(" • ")}</div>
        ${c.description ? `<details class="w-desc small"><summary>About</summary><p>${linkify(c.description, false)}</p></details>` : ""}</div></div>
      <div class="chips">${tabs.map(([v, l]) => `<a class="chip ${tab === v && !q ? "active" : ""}" href="#/channel/${enc(id)}?tab=${v}">${l}</a>`).join("")}</div>
      <div class="ch-tools">
        ${tab === "videos" && !q ? `<div class="chips">${sorts.map(([v, l]) => `<a class="chip ${sort === v ? "active" : ""}" href="${link({ sort: v })}">${l}</a>`).join("")}</div>` : ""}
        <form class="search-box ch-search" id="ch-search" role="search" autocomplete="off">
          <span class="ts-icon">${svg("search")}</span>
          <input id="ch-q" type="search" placeholder="Search this channel" value="${esc(q)}" aria-label="Search this channel" enterkeyhint="search">
        </form>
      </div>
      ${q ? `<p class="muted small">Videos on this channel matching “${esc(q)}” · <a href="#/channel/${enc(id)}?tab=${enc(tab)}">clear</a></p>` : ""}
      ${c.partial ? '<p class="muted small">YouTube didn\'t give the full popular list: these are this page\'s videos, most viewed first.</p>' : ""}
      <div id="ch-items">${rel ? loading() : grid(c.items, { empty: q ? "No videos match." : "Nothing here." })}</div>
      ${c.more && !rel ? '<div class="more-row"><button class="btn" id="ch-more">Load more</button></div>' : ""}`;
    if (rel) relatedChannels(tok, id);
    wireSub(view, { id: c.id, title: c.name, thumb: c.thumb, subtitle: c.subscribers != null ? n0(c.subscribers) + " subscribers" : "" });
    Alerts.wireBell(view, { id: c.id, title: c.name });
    $("#ch-record")?.addEventListener("click", async () => {
      try {
        await api("/api/tv/admin/live", { method: "POST", body: { channel: { id: c.id, title: c.name, thumb: c.thumb }, height: "1080", keep: 5 } });
        toast("Its live streams will be recorded (Account → Live recording)", 4000, { label: "Open", run: () => { location.hash = "#/admin/live"; } });
      } catch (e) { toast(e.message); }
    });
    $("#ch-search").addEventListener("submit", (e) => {
      e.preventDefault();
      const v = $("#ch-q").value.trim();
      location.hash = v ? link({ q: v }) : `#/channel/${enc(id)}?tab=${enc(tab)}`;
    });
    let page = 1;
    moreButton($("#ch-more"), async () => {
      const next = await api(url(page + 1), { timeout: 60000 });
      if (stale(tok)) return;
      page += 1;
      $("#ch-items").insertAdjacentHTML("beforeend", grid(next.items));
      if (!next.more) $("#ch-more").parentNode.hidden = true;
    }, $("#ch-items"));
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// a channel's Related tab: channel cards, "Subscribed" on the ones this profile has
async function relatedChannels(tok, id) {
  let r;
  try { r = await api(`/api/tv/channel/${enc(id)}/related`, { timeout: 60000 }); } catch (e) { if (!stale(tok) && $("#ch-items")) $("#ch-items").innerHTML = failed(e); return; }
  if (stale(tok) || !$("#ch-items")) return;
  $("#ch-items").innerHTML = grid(r.items.map((c) => ({ ...c, subtitle: c.mine ? "Subscribed" : "" })), { cls: "channels", empty: "No related channels found." });
}

async function renderPlaylist(tok, id) {
  view.innerHTML = loading();
  try {
    const p = await api(`/api/tv/playlist/${enc(id)}`);
    if (stale(tok)) return;
    const playable = p.items.filter((v) => v.duration || v.live);
    view.innerHTML = `
      <div class="pl-head"><img src="${img(p.thumb, 544)}" alt="">
        <div><h1>${esc(p.title)}</h1>
          <div class="muted small">${[p.channel?.name, `${p.count} videos`].filter(Boolean).map(esc).join(" • ")}</div>
          ${p.description ? `<p class="small">${linkify(p.description, false)}</p>` : ""}
          ${playable.length ? `<a class="btn accent" href="#/watch/${enc(playable[0].id)}?l=${regList(playable, WHOLE)}">${svg("play")} Play all</a>` : ""}</div></div>
      ${grid(p.items, { cls: "list", empty: "This playlist is empty.", meta: WHOLE })}`;
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// Does a live recording have its stream's start? (the server measures it: its length against when the stream went live)
function startSaid(d) {
  const span = (s) => { const m = Math.max(1, Math.round(s / 60)); return m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`; };
  if (d.missed === 0) return " · From the start";
  if (d.missed > 0) return ` · Missed the first ${span(d.missed)}${d.how === "hls" ? " (YouTube wouldn't give it from the start)" : ""}`;
  return "";
}
// Admins: channels recorded whenever they go live (the server checks; recordings are admins-only)
async function renderAdminLive(tok) {
  if (!state.me.is_admin) { view.innerHTML = '<div class="empty">Live recording is for admins.</div>'; return; }
  view.innerHTML = `<h1>Live recording</h1>${loading()}`;
  const draw = (a) => {
    const ago2 = (t) => (t ? ago(t) : "not yet");
    view.innerHTML = `<div class="shelf-head"><h1>Live recording</h1><button class="btn small" id="lr-check">Check now</button></div>
      <p class="muted small">Channels below are checked every ${Math.round(a.every_min * 10) / 10} minutes. When one goes live, it's recorded from its start (as far as 120 hours back), up to ${a.max_hours} hours, to the server; each recording says whether it has the start. Recordings are only shown to admins. Add channels with "Record live streams" on a channel's page.</p>
      ${a.active.length ? `<h2>Recording now</h2>${a.active.map((r) => `<div class="job"><span class="badge live">REC</span><span class="v-title">${esc(r.video.title)}</span>
        <span class="muted small">${fmtBytes(r.bytes)} · since ${new Date(r.started * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</span>
        <button class="btn small" data-stop="${esc(r.video.id)}">Stop</button></div>`).join("")}` : ""}
      <h2>Channels</h2>
      ${a.channels.length ? a.channels.map((c) => `<div class="job lr-ch">
        <a class="v-title" href="#/channel/${enc(c.id)}">${esc(c.title || c.id)}</a>
        ${c.live.length ? '<span class="badge live">LIVE</span>' : ""}
        <span class="muted small">checked ${esc(ago2(c.checked))}${c.error ? " · " + esc(c.error) : ""}</span>
        <select data-ch="${esc(c.id)}" data-k="height" aria-label="Quality">${["360", "480", "720", "1080"].map((h) => `<option ${+h === c.height ? "selected" : ""}>${h}</option>`).join("")}</select>
        <label class="small">Keep <input type="number" min="1" max="100" value="${c.keep}" data-ch="${esc(c.id)}" data-k="keep" class="field lr-keep" aria-label="Recordings to keep"></label>
        <label class="toggle small"><input type="checkbox" ${c.enabled ? "checked" : ""} data-ch="${esc(c.id)}" data-k="on"> On</label>
        <button class="icon-btn" data-rm="${esc(c.id)}" aria-label="Stop recording ${esc(c.title || "")}">${svg("close")}</button></div>`).join("")
        : '<div class="empty">No channels yet.</div>'}
      <h2>Recordings</h2>${a.recordings.length ? `<p class="muted small">${a.recordings.length} recording${a.recordings.length === 1 ? "" : "s"}, ${fmtBytes(a.recordings.reduce((n, d) => n + (d.size || 0), 0))}. Each channel keeps its newest ones (Keep, above); Delete one to free its space now.</p>
        <div id="lr-recs">${a.recordings.map((d) => `<div class="job lr-rec" data-vid="${esc(d.id)}" data-fmt="${esc(d.fmt)}">
          <a class="v-title" href="#/watch/${enc(d.id)}">${esc(d.title)}</a>
          <span class="muted small">${esc([d.channel?.name, d.recorded ? new Date(d.recorded * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "", fmtBytes(d.size)].filter(Boolean).join(" · "))}${d.cut ? " · Cut short by a restart" : ""}${startSaid(d)}</span>
          <button class="btn small danger" data-del>${svg("trash")} Delete</button></div>`).join("")}</div>` : '<div class="empty">None yet.</div>'}
      ${a.recent.filter((r) => r.state === "error").map((r) => `<p class="note">${esc(r.video.title)}: ${esc(r.error || "failed")}</p>`).join("")}`;
    const chOf = (id) => a.channels.find((c) => c.id === id);
    const save = async (c, patch) => {
      try { draw(await api("/api/tv/admin/live", { method: "POST", body: { channel: { id: c.id, title: c.title, thumb: c.thumb }, height: String(c.height), keep: c.keep, on: c.enabled, ...patch } })); }
      catch (e) { toast(e.message); }
    };
    view.querySelectorAll("[data-k]").forEach((el) => el.addEventListener("change", () => {
      const c = chOf(el.dataset.ch), k = el.dataset.k;
      save(c, k === "height" ? { height: el.value } : k === "keep" ? { keep: Math.max(1, Math.min(100, +el.value || 1)) } : { on: el.checked });
    }));
    view.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", () => save(chOf(b.dataset.rm), { remove: true })));
    // Delete: pressed twice (nothing brings a recording back), as Live TV's recordings are
    let sure = null;
    view.querySelectorAll(".lr-rec [data-del]").forEach((b) => b.addEventListener("click", async () => {
      const row = b.closest(".lr-rec"), at = [...view.querySelectorAll("#lr-recs .lr-rec")].indexOf(row), d = a.recordings[at];
      if (sure?.row !== row) {
        clearTimeout(sure?.t);
        if (sure) sure.b.innerHTML = `${svg("trash")} Delete`;
        sure = { row, b, t: setTimeout(() => { b.innerHTML = `${svg("trash")} Delete`; sure = null; }, 5000) };
        b.innerHTML = `${svg("trash")} Sure? Press again`;
        return;
      }
      clearTimeout(sure.t); sure = null;
      b.disabled = true;
      try {
        await api(`/api/tv/server-library/${enc(row.dataset.vid)}?fmt=${enc(row.dataset.fmt)}`, { method: "DELETE" });
        toast(`Deleted ${d?.title || "the recording"}`);
        draw(await api("/api/tv/admin/live"));
        // (the remote stays about where it was: the next recording's Delete, else the page's first button)
        const rows = [...view.querySelectorAll("#lr-recs .lr-rec")], near = rows[Math.min(at, rows.length - 1)];
        (near?.querySelector("[data-del]") || view.querySelector("#lr-check"))?.focus({ preventScroll: true });
      } catch (e) { b.disabled = false; toast(e.message); }
    }));
    view.querySelectorAll("[data-stop]").forEach((b) => b.addEventListener("click", async () => {
      try { await api("/api/tv/admin/live/stop", { method: "POST", body: { video: b.dataset.stop } }); toast("Stopping: the recording is kept"); setTimeout(() => route(), 1500); }
      catch (e) { toast(e.message); }
    }));
    $("#lr-check").onclick = async (e) => {
      e.currentTarget.disabled = true;
      try { draw(await api("/api/tv/admin/live/check", { method: "POST", body: {}, timeout: 120000 })); } catch (err) { toast(err.message); }
    };
  };
  try { const a = await api("/api/tv/admin/live"); if (!stale(tok)) draw(a); } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// Alerts (server alerts.py): new episodes of shows you follow, anime you're Watching, and new videos from channels with a
// bell. The top bar's bell shows how many came since you last looked; the Encore TV app on phones notifies (about hourly,
// not 22:00–08:00: Android/Alerts.kt)
const Alerts = (() => {
  let last = null, timer = 0;
  const bells = () => state.me?.settings?.tv_bells || [];
  function badge() {
    const n = last?.unread || 0, b = $("#alert-n");
    $("#top-alerts").hidden = false;
    if (!b) return;
    b.textContent = n > 9 ? "9+" : String(n); b.hidden = !n;
    $("#top-alerts").setAttribute("aria-label", n ? `New for you: ${n}` : "New for you");
  }
  async function load() { last = await api("/api/tv/alerts", { timeout: 60000 }); badge(); return last; }
  function start() {
    clearInterval(timer);
    load().catch(() => { $("#top-alerts").hidden = false; });
    timer = setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 30 * 60000);
  }
  async function markSeen() {
    if (!last || !last.unread) return;
    try { await api("/api/tv/alerts/seen", { method: "POST", body: { at: last.now } }); last = { ...last, seen: last.now, unread: 0 }; badge(); } catch { /* next time */ }
  }
  const KIND = { episode: "New episode", anime: "Anime", video: "New video", programme: "On now (your reminder)", wrong: "Your server" };
  function when(a) {
    const t = a.at || (a.item?.published) || (a.released ? Date.parse(a.released) / 1000 : 0);
    return t ? ago(t) : "";
  }
  function row(a, seen) {
    const fresh = a.at > seen;
    return `<a class="alert-row ${fresh ? "fresh" : ""}" href="${esc(a.link)}">
      <span class="alert-pic">${a.thumb ? `<img src="${img(a.thumb, 320)}" alt="" loading="lazy">` : svg("bell")}</span>
      <span class="alert-txt"><span class="muted small">${fresh ? '<b class="alert-dot">New</b> ' : ""}${esc(KIND[a.kind] || "")}${when(a) ? " · " + esc(when(a)) : ""}</span>
        <b>${esc(a.title)}</b><span class="alert-sub">${esc(a.sub)}</span></span></a>`;
  }
  const list = (items, seen = last?.seen || 0) => `<div class="alert-list">${items.map((a) => row(a, seen)).join("")}</div>`;
  // a channel's bell (its page, next to Subscribe): its new videos are alerts
  const bellButton = (c) => { const on = bells().includes(c.id);
    return `<button class="btn small bell-btn" data-bell="${esc(c.id)}" aria-pressed="${on}" aria-label="${on ? "Alerts on for this channel" : "Alert me to new videos"}">${svg("bell")} ${on ? "Bell on" : "Bell"}</button>`; };
  function wireBell(root, c) {
    const b = root.querySelector(`[data-bell="${CSS.escape(c.id)}"]`); if (!b) return;
    b.onclick = async () => {
      const on = !bells().includes(c.id);
      const next = on ? [...bells(), c.id] : bells().filter((x) => x !== c.id);
      try {
        state.me = await api("/api/me/settings", { method: "POST", body: { tv_bells: next } });
        toast(on ? `You'll be told about ${c.title}'s new videos` : `No more alerts for ${c.title}`);
        const had = document.activeElement === b;
        b.outerHTML = bellButton(c); wireBell(root, c);
        if (had) root.querySelector(`[data-bell="${CSS.escape(c.id)}"]`)?.focus({ preventScroll: true });
      } catch (e) { toast(e.message); }
    };
  }
  return { start, load, badge, markSeen, list, bellButton, wireBell, get last() { return last; } };
})();

async function renderAlerts(tok) {
  const head = `<h1>New for you</h1><p class="muted small">New episodes of shows you follow, anime you're watching, and new videos from
    channels you put a bell on (on a channel's page), and Live TV programmes you asked to be reminded of (in the Guide), as they start. The Encore TV app on
    your phone tells you about them too: new things about once an hour, never between 10 pm and 8 am; a programme at its start, whatever the time.</p>`;
  view.innerHTML = head + loading();
  try {
    const r = await Alerts.load();
    if (stale(tok)) return;
    view.innerHTML = head + (r.items.length ? Alerts.list(r.items, r.seen) : '<div class="empty">Nothing new this week.</div>');
    Alerts.markSeen();
  } catch (e) { if (!stale(tok)) view.innerHTML = head + failed(e); }
}

// Your Real-Debrid (Account → Movies & shows → Real-Debrid): the account's torrents, newest first, to remove by hand;
// what Encore added says so (it goes by itself two weeks after it last played)
async function renderDebrid(tok) {
  view.innerHTML = `<h1>Your Real-Debrid</h1>${loading()}`;
  let r;
  try { r = await api("/api/tv/debrid/torrents", { timeout: 45000 }); } catch (e) { if (!stale(tok)) view.innerHTML = `<h1>Your Real-Debrid</h1>${failed(e)}`; return; }
  if (stale(tok)) return;
  const row = (t) => `<div class="sb-row" data-rdt="${esc(t.id)}"><span>${esc(t.name || t.id)}<br><span class="muted small">${[t.size ? fmtBytes(t.size) : "",
    t.status === "downloaded" ? "ready" : `${esc(t.status.replace(/_/g, " "))} ${Math.round(t.progress || 0)}%`, t.ours ? "added by Encore (goes two weeks after it last played)" : ""].filter(Boolean).join(" · ")}</span></span>
    <button class="btn small danger" data-rdrm="${esc(t.id)}">Remove</button></div>`;
  view.innerHTML = `<h1>Your Real-Debrid</h1><p class="muted small">What's on your Real-Debrid account, newest first (up to 100). Remove takes it off the account.</p>
    <div class="panel" id="rd-list">${r.torrents.length ? r.torrents.map(row).join("") : '<p class="muted small">Nothing on your account.</p>'}</div>`;
  $("#rd-list").onclick = async (e) => {
    const b = e.target.closest("[data-rdrm]"); if (!b) return;
    b.disabled = true;
    try { await api(`/api/tv/debrid/torrents/${enc(b.dataset.rdrm)}`, { method: "DELETE" }); b.closest("[data-rdt]").remove(); toast("Removed from Real-Debrid"); }
    catch (er) { b.disabled = false; toast(er.message); }
  };
}

async function renderLater(tok) {
  view.innerHTML = `<h1>Watch later</h1>${loading()}`;
  try {
    const r = await api("/api/tv/later", { timeout: 45000 });
    if (stale(tok)) return;
    state.later = new Set(r.items.map((v) => v.id));
    view.innerHTML = `<h1>Watch later</h1>
      ${grid(r.items, { empty: "Nothing saved yet. Use a video's menu (right-click, long-press, or hold OK) → Save to Watch later.", meta: WHOLE })}
      ${r.youtube.length ? `<h2>On YouTube</h2><p class="muted small">Your YouTube Watch later list (change it on YouTube).</p>${grid(r.youtube, { meta: WHOLE })}` : ""}
      ${r.youtube_error ? `<p class="muted small">YouTube's list couldn't be loaded: ${esc(r.youtube_error)}</p>` : ""}`;
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

async function renderLibrary(tok) {
  view.innerHTML = `<h1>Library</h1>
    <div class="lib-links">
      <a class="btn" href="#/stats">${svg("chart")} Your stats</a>
      <a class="btn" href="#/subscriptions">${svg("bell")} Subscriptions <span class="muted">${state.subs.size}</span></a>
      <a class="btn" href="#/later">${svg("clock")} Watch later <span class="muted">${state.later.size}</span></a>
      <a class="btn" href="#/liked">${svg("heart")} Liked videos</a>
      <a class="btn" href="#/history">${svg("history")} History</a>
      ${Features.has("tv_addons") ? `<a class="btn" href="#/movies/library">${svg("film")} Your list</a><a class="btn" href="#/movies/follows">${svg("bell")} Shows you follow</a>` : ""}
      ${Features.has("tv_anime") ? `<a class="btn" href="#/anime/list">${svg("library")} Your anime list</a>` : ""}
      ${Features.has("tv_addons") && Live.on() ? `<a class="btn" href="#/live/recordings">${svg("rec")} Recordings</a>` : ""}
      ${Features.has("twitch") ? `<a class="btn" href="#/twitch">${svg("film")} Twitch</a>` : ""}
      ${state.me?.is_admin ? `<a class="btn" href="#/downloads">${svg("download")} Downloads</a>` : ""}
    </div>
    <div class="shelf-head"><h2>Your playlists</h2><button class="btn small" id="lib-new">New playlist</button></div>
    <div id="lib-pl">${loading()}</div>`;
  $("#lib-new").onclick = async () => {
    const name = prompt("Name for the new playlist");
    if (!name?.trim()) return;
    try { await api("/api/tv/playlists", { method: "POST", body: { name: name.trim() } }); route(); } catch (e) { toast(e.message); }
  };
  try {
    await reloadPlaylists();
    if (stale(tok)) return;
    $("#lib-pl").innerHTML = state.playlists.length
      ? `<div class="grid">${state.playlists.map((p) => `<a class="vcard" href="#/mine/${p.id}">
          <div class="thumb"><img loading="lazy" src="${img(p.thumb, 544)}" alt=""><span class="badge">${p.count} video${p.count === 1 ? "" : "s"}</span></div>
          <div class="v-title">${esc(p.name)}</div></a>`).join("")}</div>`
      : '<div class="empty">No playlists yet. Use “Save to playlist” in a video’s menu, or New playlist.</div>';
  } catch (e) { if (!stale(tok)) $("#lib-pl").innerHTML = failed(e); }
}

// Twitch (admins, when the server has a Ganymede: server/ganymede.py): its channels, their archived streams newest first
// (#/twitch, ?c=<channel>), and one playing (#/play/tw:<id>). Everything comes through Encore
function twcard(v) {
  const meta = [v.channel?.name, v.date ? new Date(v.date * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : ""].filter(Boolean).join(" · ");
  const fp = FocusPane.note(`tw:${v.id}`, { art: v.thumb || "", title: v.title, meta: [meta, v.secs ? fmtTime(v.secs) : ""].filter(Boolean).join(" · ") });
  return `<a class="vcard" href="#/play/tw:${esc(v.id)}"${fp}>
    <div class="thumb">${v.thumb ? `<img loading="lazy" src="${esc(v.thumb)}" alt="">` : ""}${v.secs ? `<span class="badge">${fmtTime(v.secs)}</span>` : ""}</div>
    <div class="v-title">${esc(v.title)}</div><div class="v-sub">${esc(meta)}</div></a>`;
}
const twDown = (e) => `<div class="empty">${esc(e.message)}<br><br><button class="btn" data-retry>Try again</button></div>`;
async function renderTwitch(tok, channel) {
  view.innerHTML = `<h1>Twitch</h1>${loading()}`;
  const path = (page) => `/api/tv/twitch/videos?${new URLSearchParams({ page, ...(channel ? { channel } : {}) })}`;
  let channels, first;
  try { [{ channels }, first] = await Promise.all([api("/api/tv/twitch/channels", { timeout: 30000 }), api(path(1), { timeout: 30000 })]); }
  catch (e) { if (!stale(tok)) view.innerHTML = `<h1>Twitch</h1>${twDown(e)}`; return; }
  if (stale(tok)) return;
  const chip = (id, name) => `<a class="chip ${channel === id ? "active" : ""}" href="#/twitch${id ? `?c=${enc(id)}` : ""}"${channel === id ? ' aria-current="page"' : ""}>${esc(name)}</a>`;
  view.innerHTML = `<h1>Twitch</h1>
    ${channels.length ? `<nav class="chips wrap" aria-label="Channels">${chip("", "All")}${channels.map((c) => chip(c.id, c.name)).join("")}</nav>` : ""}
    ${first.items.length || first.more ? `<div class="grid" id="tw-grid">${first.items.map(twcard).join("")}</div>`
      : `<div class="empty">No archived streams yet. They show here once Ganymede has finished saving one.</div>`}
    <div class="more-row" ${first.more ? "" : "hidden"}><button class="btn" id="tw-more">More</button></div>`;
  let page = 1;
  moreButton(first.more ? $("#tw-more") : null, async () => {
    const got = await api(path(page + 1), { timeout: 30000 });
    if (stale(tok)) return;
    page = got.page;
    $("#tw-grid").insertAdjacentHTML("beforeend", got.items.map(twcard).join(""));
    if (!got.more) $("#tw-more").closest(".more-row").hidden = true;
  }, $("#tw-grid"));
}
async function renderTwitchPlay(tok, k) {
  if (Cast.screen && !Cast.screen.chromecast && !tvMode) {   // casting to a TV: it plays there
    view.innerHTML = loading(`Sending to ${Cast.screen.name}…`);
    try {
      const r = await api(`/api/tv/twitch/video/${enc(k.slice(3))}`, { timeout: 30000 });
      await castTo(Cast.screen, twitchItem(k, r), 0);
      if (!stale(tok)) location.replace(`#/remote/${enc(Cast.screen.id)}`);
    } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
    return;
  }
  view.innerHTML = `<div class="watch addon-watch alone"><div class="w-main"><div id="stage-slot" class="stage-slot"></div><div id="w-info">${loading()}</div></div><aside class="w-side tw-chat" hidden><h3 class="w-side-h">Chat</h3><div class="tw-chat-list" tabindex="0" aria-label="Chat"></div></aside></div>`;
  Player.place();
  let v;
  try { v = await Player.openTwitch(k); }
  catch (e) { if (!stale(tok)) $("#w-info").innerHTML = twDown(e); return; }
  if (stale(tok) || !v) return;
  $("#w-info").innerHTML = `<h1 class="w-title">${esc(v.title)}</h1>
    <p class="muted">${esc([v.channel?.name, v.date ? new Date(v.date * 1000).toLocaleDateString() : "", v.secs ? fmtTime(v.secs) : ""].filter(Boolean).join(" · "))}</p>
    <div class="actions"><a class="btn" href="#/twitch">${svg("film")} Twitch</a>${tvMode ? "" : ` <button class="btn" id="tw-cast">${svg("cast")} Play on your TV</button>`}</div>`;
  if ($("#tw-cast")) $("#tw-cast").onclick = () => castMenu(twitchItem(k, v));
  if (v.chat) {
    const side = $(".tw-chat", view);
    side.hidden = false;
    side.closest(".watch").classList.remove("alone");
    Player.place();
    twitchChat($(".tw-chat-list", side), k.slice(3), () => (Player.current?.id === k ? Player.engine.time || 0 : null));
  }
}
// TV app: a stream's chat drawn see-through over the video. Down switches it on or off (kept), and the remote stays
// the player's (the app's chatOver; an older app has none, so Down does what it did)
const ChatOver = (() => {
  const KEY = "encore.twitch.over";
  let box = null, id = null, timer = 0;
  const wanted = () => localStorage.getItem(KEY) === "1";
  const playing = () => { const v = Player.current; return v?.type === "twitch" && v.video?.chat ? v.id : null; };
  function sync() {
    const now = wanted() && !document.body.classList.contains("stage-said") ? playing() : null;
    if (box && now !== id) { box.remove(); box = id = null; }
    if (!box && now) {
      id = now;
      box = document.createElement("div");
      box.className = "tw-over";
      box.innerHTML = `<div class="tw-chat-list" aria-label="Chat"></div>`;
      document.body.appendChild(box);
      twitchChat(box.firstElementChild, now.slice(3), () => (Player.current?.id === now ? Player.engine.time || 0 : null));
    }
    document.documentElement.classList.toggle("tv-chat-over", !!box);
    window.EncoreTVAndroid?.chatOver?.(!!box);
    if (!wanted() && timer) { clearInterval(timer); timer = 0; }
  }
  function start() { if (!timer && wanted()) timer = setInterval(sync, 1000); sync(); }
  // on or off (kept): the app's Down on a stream with chat, or the phone remote's Chat on TV
  function toggle() {
    const app = window.EncoreTVAndroid;
    if (!app?.chatOver || !playing()) return false;
    localStorage.setItem(KEY, wanted() ? "0" : "1");
    app.closeOverlay?.();
    start();
    return true;
  }
  return { start, toggle, down: toggle };
})();
// a stream as a screen is sent it (server/tv.py clean_item)
const twitchItem = (k, v) => ({ type: "twitch", id: k, title: v.title || "", name: v.channel?.name || "", channel: { name: v.channel?.name || "" }, thumb: v.thumb || "", duration: v.secs || 0 });
// its chat, as it was said: in step with the picture (also after a jump), 120 s at a time (server/ganymede.py)
function twitchChat(list, vid, at) {
  const SPAN = 120, KEEP = 150, got = new Map();   // (a stretch's start -> its messages; null: being read)
  let shownAt = -1, seen = new Set();
  const read = (from) => {
    if (from < 0 || got.has(from)) return;
    got.set(from, null);
    api(`/api/tv/twitch/chat/${enc(vid)}?from=${from}`, { timeout: 90000 }).then((r) => { got.set(from, r.messages); shownAt = -1; },
      () => setTimeout(() => got.delete(from), 15000));
  };
  const line = (m) => `<div class="tw-msg">${m.badges.map((n) => `<img class="tw-badge" src="/api/tv/twitch/badge/${enc(vid)}/${n}" alt="">`).join("")}<b${m.color ? ` style="color:${esc(m.color)}"` : ""}>${esc(m.name)}</b>: ${m.parts.map((p) => typeof p === "string" ? esc(p)
    : `<img class="tw-emote" src="/api/tv/twitch/emote/${enc(vid)}/${enc(p.e)}" alt="${esc(p.n)}" title="${esc(p.n)}">`).join("")}</div>`;
  const tick = () => {
    if (!list.isConnected) return clearInterval(timer);
    const t = at();
    if (t == null) return;
    const from = Math.floor(t / SPAN) * SPAN;
    read(from); read(from - SPAN);
    if (t - from > SPAN - 30) read(from + SPAN);
    const end = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
    if (shownAt < 0 || t < shownAt || t - shownAt > 10) { list.textContent = ""; seen = new Set(); }   // (a jump, or more read: drawn again)
    const due = [from - SPAN, from, from + SPAN].flatMap((f) => got.get(f) || []).filter((m) => m.t <= t).slice(-KEEP);
    const fresh = due.filter((m) => !seen.has(m));
    fresh.forEach((m) => seen.add(m));
    shownAt = t;
    if (!fresh.length) return;
    list.insertAdjacentHTML("beforeend", fresh.map(line).join(""));
    while (list.children.length > KEEP) list.firstElementChild.remove();
    if (end) list.scrollTop = list.scrollHeight;
  };
  const timer = setInterval(tick, 500);
  tick();
}

// Your stats (the owner's picks, 2026-11-04): time really playing, from when Encore started counting (and about how long
// before, from the history); today, this week, month and year; the last 30 days; the streak (a day counts at 15 minutes);
// what you watched most (shows and movies, channels, videos, genres) this week, month, year or ever; the Sunday "Your
// week" alert (off until turned on); the history as a file (not on a TV); admins: everyone's (#/stats/household)
const hm = (sec) => { const m = Math.round((sec || 0) / 60), h = Math.floor(m / 60); return h ? `${h} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`; };
async function renderStats(tok, range) {
  const ranges = [["week", "This week"], ["month", "This month"], ["year", "This year"], ["all", "All time"]];
  if (!ranges.some(([k]) => k === range)) range = "year";
  view.innerHTML = `<h1>Your stats</h1>${loading()}`;
  let r;
  try { r = await api(`/api/tv/stats?range=${enc(range)}`, { timeout: 45000 }); } catch (e) { if (!stale(tok)) view.innerHTML = `<h1>Your stats</h1>${failed(e)}`; return; }
  if (stale(tok)) return;
  const t = r.totals, top = Math.max(...r.days.map((d) => d.seconds), r.streak.goal);
  const since = r.counted_from ? new Date(`${r.counted_from}T12:00:00`).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" }) : "";
  const weekOn = state.me?.settings?.tv_week_alert === true;
  const titles = r.titles.map((x) => ({ type: "title", kind: x.kind, id: x.key.split(":").slice(1).join(":"), name: x.title, poster: x.poster || x.thumb, why: hm(x.seconds) }));
  const videos = r.videos.slice(0, 8).map((v) => ({ type: "video", id: v.id, title: v.title, thumb: v.thumb, channel: { name: v.channel }, why: hm(v.seconds) }));
  view.innerHTML = `<div class="stats-page">
    <div class="shelf-head"><h1>Your stats</h1>${state.me?.is_admin ? `<a class="btn small" href="#/stats/household">${svg("user")} Everyone's</a>` : ""}</div>
    ${Recap.banner("stats")}
    <div class="st-tiles">${[["Today", t.today], ["This week", t.week], ["This month", t.month], ["This year", t.year]].map(([n, v]) =>
      `<div class="st-tile"><span class="muted small">${n}</span><b>${hm(v)}</b></div>`).join("")}
      <div class="st-tile"><span class="muted small">Streak</span><b>${r.streak.current} day${r.streak.current === 1 ? "" : "s"}</b>
        <span class="muted small">best ${r.streak.best} · 15 min a day counts</span></div></div>
    <h2>The last 30 days</h2>
    <div class="st-chart" role="img" aria-label="${esc(`The last 30 days: ${hm(r.days.reduce((a, d) => a + d.seconds, 0))} in all`)}">${r.days.map((d) =>
      `<span class="st-bar${d.seconds >= r.streak.goal ? " goal" : ""}" style="height:${Math.max(2, Math.round(100 * d.seconds / top))}%" title="${esc(`${d.day}: ${hm(d.seconds)}`)}"></span>`).join("")}</div>
    <div class="st-axis muted small"><span>30 days ago</span><span>Today</span></div>
    <p class="muted small">${since ? `Counted since ${esc(since)}: ${hm(t.all)} in all.` : "Nothing counted yet: it starts the next time something plays."}${r.before.seconds >= 600 ? ` Before that, about ${hm(r.before.seconds)} more, from your history.` : ""}</p>
    <div class="chips" id="st-range">${ranges.map(([k, n]) => `<a class="chip ${k === range ? "active" : ""}" href="#/stats?range=${k}">${n}</a>`).join("")}</div>
    ${titles.length ? `<h2>Shows and movies</h2>${posterRow(titles)}` : ""}
    ${r.channels.length ? `<h2>Channels</h2><div class="chips st-channels">${r.channels.map((c) => c.id
      ? `<a class="chip" href="#/channel/${enc(c.id)}">${esc(c.name || c.id)} <span class="muted">${hm(c.seconds)}</span></a>`
      : `<span class="chip">${esc(c.name || "?")} <span class="muted">${hm(c.seconds)}</span></span>`).join("")}</div>` : ""}
    ${videos.length ? `<h2>Videos</h2>${grid(videos, { shelf: true })}` : ""}
    ${r.genres.length ? `<h2>Genres</h2><div class="st-genres">${r.genres.map((g) => `<span class="st-genre">${esc(g.name)} <span class="muted">${hm(g.seconds)}</span></span>`).join("")}</div>` : ""}
    ${!titles.length && !videos.length ? '<div class="empty">Nothing watched in this time yet.</div>' : ""}
    <div class="actions st-actions">
      ${kidMode() ? "" : `<button class="btn" id="st-week" aria-pressed="${weekOn}">${svg("bell")} Your week, on Sundays: ${weekOn ? "on" : "off"}</button>`}
      ${tvMode || kidMode() ? "" : `<a class="btn" href="/api/tv/stats/export" download>${svg("download")} Download your history</a>`}
    </div></div>`;
  $("#st-week")?.addEventListener("click", async (e) => {
    const b = e.currentTarget, on = b.getAttribute("aria-pressed") !== "true";
    try {
      state.me = await api("/api/me/settings", { method: "POST", body: { tv_week_alert: on } });
      b.setAttribute("aria-pressed", String(on)); b.innerHTML = `${svg("bell")} Your week, on Sundays: ${on ? "on" : "off"}`;
      toast(on ? "On Sundays, an alert with your week" : "No Sunday alert");
    } catch (er) { toast(er.message); }
  });
}
// The yearly recap (the owner's picks, 2026-11-04): out from 1 December to the end of January (state.me.recap: its year,
// and whether this profile watched it); a banner on Home until it's watched, then on Your stats. The year in about ten
// cards (time, days, streak, top show, movie, channel, video, genres, biggest day, the music year), OK for the next
// one; the top song of the year plays quietly under it (from the server: a signed link) with Stop music. Kids profiles
// have their own (no music). Reaching the last card counts as watched.
const Recap = (() => {
  let data = null, cards = [], at = 0, audio = null;
  const out = () => state.me?.recap || null;
  function banner(where) {
    const r = out();
    if (!r || (where === "home" && r.seen)) return "";
    return `<div class="recap-banner${where === "home" ? " big" : ""}"><div><b>${where === "home" ? `Your ${esc(r.year)} is ready` : `Your ${esc(r.year)}`}</b>
      <span class="muted small">${where === "home" ? "Your year on Encore TV, in a few cards" : "Your year again, until the end of January"}</span></div>
      <a class="btn ${where === "home" ? "accent" : ""}" href="#/recap" id="recap-open">${svg("play")} ${where === "home" ? "Watch it" : "Watch again"}</a></div>`;
  }
  const date = (d) => new Date(`${d}T12:00:00`).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
  const month = (m) => new Date(`${m}-15T12:00:00`).toLocaleDateString([], { month: "long" });
  const pic = (u, round = false) => (u ? `<img class="rc-pic${round ? " round" : ""}" src="${img(u, 544)}" alt="">` : "");
  function build(d) {
    const t = d.tv || {}, m = d.music, c = [];
    const all = (t.seconds || 0) + (t.before || 0);
    c.push({ big: `Your ${d.year}`, line: d.kid ? `${d.name}, here's your year` : `${d.name}, here's your year on Encore TV`, tone: 0 });
    if (all >= 60) c.push({ lead: "You watched", big: hm(all), line: `on ${t.days} day${t.days === 1 ? "" : "s"}${t.before ? " (the months before Encore counted: estimated from your history)" : ""}`, tone: 1 });
    if (t.streak >= 2) c.push({ lead: "Your longest streak", big: `${t.streak} days in a row`, line: "15 minutes or more each day", tone: 2 });
    if (t.top_show) c.push({ lead: "Your show of the year", big: t.top_show.title, line: hm(t.top_show.seconds), art: pic(t.top_show.poster || t.top_show.thumb), tone: 3 });
    if (t.top_movie) c.push({ lead: "Your most watched movie", big: t.top_movie.title, line: hm(t.top_movie.seconds), art: pic(t.top_movie.poster || t.top_movie.thumb), tone: 4 });
    if (t.top_channel) c.push({ lead: "Your channel of the year", big: t.top_channel.name || "?", line: `${hm(t.top_channel.seconds)} · ${t.top_channel.videos} video${t.top_channel.videos === 1 ? "" : "s"}`, tone: 5 });
    if (t.top_video) c.push({ lead: "Your most watched video", big: t.top_video.title, line: [t.top_video.channel, hm(t.top_video.seconds)].filter(Boolean).join(" · "), art: pic(t.top_video.thumb), tone: 1 });
    if (t.genres?.length) c.push({ lead: "What you watched most", big: t.genres.map((g) => g.name).join(", "), line: hm(t.genres[0].seconds) + " of " + t.genres[0].name, tone: 2 });
    if (t.best_day) c.push({ lead: "Your biggest day", big: date(t.best_day.day), line: `${hm(t.best_day.seconds)}${t.best_month ? ` · your biggest month: ${month(t.best_month.month)}` : ""}`, tone: 3 });
    if (m) c.push({ lead: "Your music year", big: `${m.minutes.toLocaleString()} minute${m.minutes === 1 ? "" : "s"}`, line: [m.top_song && `Your song: ${m.top_song.title}${m.top_song.artist ? " by " + m.top_song.artist : ""}`,
      m.top_artists?.[0] && `your artist: ${m.top_artists[0].name}`].filter(Boolean).join(" · "), art: pic(m.top_song?.thumb), tone: 4 });
    c.push({ big: `That was ${d.year}`, line: "Your stats are under Library, all year", end: true, tone: 0 });
    return c;
  }
  function draw() {
    const box = $("#recap"); if (!box) return;
    const k = cards[at];
    box.className = `recap tone${k.tone}`;
    box.innerHTML = `<div class="rc-card" aria-live="polite">${k.art || ""}<div class="rc-text">${k.lead ? `<div class="rc-lead">${esc(k.lead)}</div>` : ""}
        <div class="rc-big">${esc(k.big)}</div>${k.line ? `<div class="rc-line">${esc(k.line)}</div>` : ""}</div></div>
      <div class="rc-dots" aria-hidden="true">${cards.map((_, i) => `<span class="${i === at ? "on" : ""}"></span>`).join("")}</div>
      <div class="actions rc-btns">
        ${at ? `<button class="btn" data-rc="back">${svg("left")} Back</button>` : ""}
        ${k.end ? `<a class="btn accent" href="#/stats" data-rc="stats">${svg("chart")} Your stats</a>` : `<button class="btn accent" data-rc="next">Next ${svg("right")}</button>`}
        ${audio ? `<button class="btn" data-rc="music" aria-pressed="${!audio.paused}">${audio.paused ? `${svg("play")} Play music` : `${svg("muted")} Stop music`}</button>` : ""}
        <a class="btn" href="#/" data-rc="close">${svg("close")} Close</a></div>`;
    (box.querySelector('[data-rc="next"]') || box.querySelector('[data-rc="stats"]'))?.focus({ preventScroll: true });
    if (k.end && out() && !out().seen) {   // (the last card: watched)
      state.me.recap = { ...out(), seen: true };
      api("/api/tv/recap/seen", { method: "POST", body: {} }).catch(() => {});
    }
  }
  async function show(tok) {
    view.innerHTML = `<div class="recap tone0" id="recap">${loading()}</div>`;
    try { data = await api("/api/tv/recap", { timeout: 45000 }); } catch (e) { if (!stale(tok)) view.innerHTML = `<h1>Your year</h1>${failed(e)}`; return; }
    if (stale(tok)) return;
    cards = build(data); at = 0;
    leave();
    const song = data.music?.top_song?.audio;
    if (song) {   // (quietly, under the cards; the video playing, if any, waits)
      if (Player.current && !Player.engine.paused) Player.engine.pause();
      audio = new Audio(song); audio.volume = 0.25; audio.loop = true;
      audio.addEventListener("play", draw); audio.addEventListener("pause", draw);
      audio.play().catch(() => draw());   // (not allowed without a press: Play music)
    }
    $("#recap").addEventListener("click", (e) => {
      const b = e.target.closest("[data-rc]"); if (!b) return;
      const w = b.dataset.rc;
      if (w === "next" && at < cards.length - 1) { at++; draw(); }
      else if (w === "back" && at > 0) { at--; draw(); }
      else if (w === "music" && audio) { if (audio.paused) audio.play().catch(() => {}); else audio.pause(); }
    });
    draw();
  }
  function leave() { if (audio) { audio.pause(); audio.src = ""; audio = null; } }
  return { banner, show, leave, build };
})();

// Everyone's time (admins): each profile's week, month and year, its streak and what it watched most this year
async function renderHousehold(tok) {
  view.innerHTML = `<h1>Everyone's stats</h1>${loading()}`;
  let r;
  try { r = await api("/api/tv/stats/household", { timeout: 45000 }); } catch (e) { if (!stale(tok)) view.innerHTML = `<h1>Everyone's stats</h1>${failed(e)}`; return; }
  if (stale(tok)) return;
  view.innerHTML = `<h1>Everyone's stats</h1><p class="muted small">Time really playing, since Encore started counting. Kids profiles too.</p>
    <div class="st-people">${r.profiles.map((p) => `<div class="job st-person" tabindex="0">
      <span class="v-title">${esc(p.name)}${p.kid ? ' <span class="badge">Kids</span>' : ""}</span>
      <span class="small">This week ${hm(p.week)} · this month ${hm(p.month)} · this year ${hm(p.year)}${p.streak >= 2 ? ` · ${p.streak} days in a row` : ""}</span>
      <span class="muted small">${p.top.length ? esc(p.top.map((x) => `${x.title} (${hm(x.seconds)})`).join(", ")) : "Nothing this year yet"}</span></div>`).join("")}</div>`;
}

async function renderSimple(tok, title, url, empty, isHistory = false) {
  view.innerHTML = `<div class="shelf-head"><h1>${esc(title)}</h1>${isHistory ? '<button class="btn small" id="h-clear">Clear history</button>' : ""}</div>${loading()}`;
  $("#h-clear")?.addEventListener("click", async () => {
    if (!confirm("Clear your Encore TV history?")) return;
    try { await api("/api/tv/history", { method: "DELETE" }); store.del(ukey("pos")); await Positions.load(); route(); } catch (e) { toast(e.message); }
  });
  try {
    const { items } = await api(url);
    if (stale(tok)) return;
    view.lastElementChild.outerHTML = grid(items, { cls: "list", empty, meta: isHistory ? undefined : WHOLE });   // (Liked: a list you chose)
  } catch (e) { if (!stale(tok)) view.lastElementChild.outerHTML = failed(e); }
}

// A subscriptions CSV (Google Takeout's "Channel Id,Channel Url,Channel Title", or an Encore TV export) -> channels
function subscriptionsCsv(text) {
  const rows = [];
  let row = [], f = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) { if (ch === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += ch; }
    else if (ch === '"') q = true;
    else if (ch === ",") { row.push(f); f = ""; }
    else if (ch === "\n" || ch === "\r") { if (ch === "\r" && text[i + 1] === "\n") i++; row.push(f); rows.push(row); row = []; f = ""; }
    else f += ch;
  }
  if (f || row.length) { row.push(f); rows.push(row); }
  const seen = new Set(), out = [];
  for (const r of rows) {
    const id = r.map((x) => x.trim()).find((x) => /^UC[A-Za-z0-9_-]{22}$/.test(x));
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const title = (r[2] ?? "").trim().replace(/^'(?=[=+\-@])/, "");
    out.push({ id, title: title || id });
  }
  return out.slice(0, 2000);
}

async function renderSubscriptions(tok) {
  view.innerHTML = `<h1>Subscriptions</h1><div id="s-list">${loading()}</div>`;
  try {
    await refreshMine();
    if (stale(tok)) return;
    const all = [...state.subs.values()];
    const yt = all.filter((c) => c.youtube), mine = all.filter((c) => c.encore && !c.youtube);
    const note = state.me.youtube
      ? (state.subsError ? `<p class="note">Couldn't get your YouTube subscriptions: ${esc(state.subsError)}</p>` : "")
      : '<p class="muted small">Sign in to YouTube on the music site (Account page) to see your YouTube subscriptions here too.</p>';
    const ln = await api("/api/tv/live-now").catch(() => ({ live: [] }));
    if (stale(tok)) return;
    const io = Features.has("tv_subs_import") ? `<div class="actions"><button class="btn" id="s-import-btn">Import subscriptions…</button><input type="file" id="s-import" accept=".csv,text/csv" hidden>
      <a class="btn" href="/api/tv/subscriptions/export" download>${svg("download")} Export</a></div>
      <p class="muted small">Import takes <b>subscriptions.csv</b> from Google Takeout (takeout.google.com → YouTube → subscriptions) or an Encore TV export; the channels are followed here, on your server.</p>` : "";
    $("#s-list").innerHTML = note + io + (ln.live.length ? `<h2><span class="badge live">LIVE</span> Live now</h2>${grid(ln.live)}` : "") +
      (yt.length ? `<h2>On YouTube <span class="muted small">${yt.length}</span></h2>${grid(yt, { cls: "channels", shelf: true })}` : "") +
      (mine.length || !yt.length ? `<h2>Only in Encore TV <span class="muted small">${mine.length}</span></h2>${grid(mine, { cls: "channels", empty: "Use Subscribe on a channel or video to follow it here." })}` : "");
    $("#s-import-btn")?.addEventListener("click", () => $("#s-import").click());
    $("#s-import")?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0]; if (!file) return;
      try {
        const channels = subscriptionsCsv(await file.text());
        if (!channels.length) return toast("No channels found in that file (it needs a Channel Id column)");
        const r = await api("/api/tv/subscriptions/import", { method: "POST", body: { channels } });
        toast(`Following ${r.added} more channel${r.added === 1 ? "" : "s"}${r.already ? ` (${r.already} already followed)` : ""}`, 5000);
        route();
      } catch (er) { toast(er.message); }
    });
  } catch (e) { if (!stale(tok)) $("#s-list").innerHTML = failed(e); }
}

async function renderDownloads(tok) {
  view.innerHTML = `<h1>Downloads</h1><div id="d-jobs"></div><div id="d-ready"></div><div id="d-lib">${loading()}</div>`;
  async function draw() {
    const [{ jobs }, lib] = await Promise.all([api("/api/tv/downloads"), api("/api/tv/server-library")]);
    if (stale(tok)) return false;
    const busy = jobs.filter((j) => !j.ready && (j.state === "queued" || j.state === "running" || j.state === "error"));
    const ready = jobs.filter((j) => j.device && j.ready);
    $("#d-jobs").innerHTML = busy.length ? `<h2>In progress</h2>${busy.map((j) => `<div class="job"><span class="v-title">${esc(j.track.title)}${j.device ? ' <span class="muted small">(for this device)</span>' : ""}</span>
        <span class="muted small">${j.state === "error" ? esc(j.error || "failed") : j.state === "queued" ? "waiting" : `${fmtBytes(j.done_bytes)}${j.total_bytes ? " of " + fmtBytes(j.total_bytes) : ""}`}</span>
        ${j.state === "error" ? "" : `<button class="btn small" data-cancel="${j.job}">Cancel</button>`}</div>`).join("")}` : "";
    $("#d-ready").innerHTML = ready.length ? `<h2>Ready to save to this device</h2><p class="muted small">Made for you on the server and not kept there: save it now (it's deleted from the server soon after).</p>
      ${ready.map((j) => `<div class="job"><span class="v-title">${esc(j.track.title)}</span><span class="muted small">${esc(j.fmt)}p · ${fmtBytes(j.size)}</span>
        <button class="btn small primary" data-save="${j.job}">${svg("phone")} Save</button> <button class="btn small" data-discard="${j.job}">Discard</button></div>`).join("")}` : "";
    const admin = !!state.me?.is_admin;
    $("#d-lib").innerHTML = `<h2>On the server</h2><p class="muted small">${lib.items.length} video${lib.items.length === 1 ? "" : "s"}, ${fmtBytes(lib.size)} (${fmtBytes(lib.disk.free)} free). They play from the server, even when YouTube can't be reached.${admin ? "" : " Only an admin keeps videos here; Save puts a copy on this device."}</p>
      ${lib.items.length ? (admin ? `<div class="job"><span class="v-title muted small">Free up space</span><button class="btn small danger" data-rmall>${svg("trash")} Remove all ${lib.items.length}</button></div>` : "") : `<div class="empty">Nothing is kept on the server.${admin ? " Use the download button on a video." : ""}</div>`}
      ${lib.items.map((v) => `<div class="job"><a class="v-title" href="#/watch/${enc(v.id)}">${esc(v.title)}</a>
        <span class="muted small">${esc(v.channel?.name || "")} · ${esc(v.fmt)}${/^\d+$/.test(v.fmt) ? "p" : ""} · ${fmtBytes(v.size)}</span>
        <a class="btn small" href="/api/tv/file/${enc(v.id)}?dl=1" download>${svg("phone")} Save</a>
        ${admin ? `<button class="btn small danger" data-rm="${esc(v.id)}" data-fmt="${esc(v.fmt)}">${svg("trash")} Remove</button>` : ""}</div>`).join("")}`;
    state.server = Object.fromEntries(lib.items.map((v) => [v.id, v.fmt]));
    view._dl = lib.items;
    return jobs.some((j) => j.state === "queued" || j.state === "running");
  }
  view._dlOff?.();
  const onClick = async (e) => {
    const c = e.target.closest("[data-cancel]"), sv = e.target.closest("[data-save]"), dc = e.target.closest("[data-discard]"),
      rm = e.target.closest("[data-rm]"), all = e.target.closest("[data-rmall]");
    if (!(c || sv || dc || rm || all)) return;
    try {
      if (c) await api(`/api/tv/downloads/${c.dataset.cancel}`, { method: "DELETE" });
      else if (sv) { saveExport({ job: sv.dataset.save, track: { title: sv.closest(".job").querySelector(".v-title").textContent } }); return; }
      else if (dc) await api(`/api/tv/downloads/${dc.dataset.discard}`, { method: "DELETE" });
      else if (rm) { if (!(await removeFromServer({ id: rm.dataset.rm, fmt: rm.dataset.fmt }))) return; }
      else if (all) {
        const n = (view._dl || []).length;
        if (!confirm(`Remove all ${n} video${n === 1 ? "" : "s"} from the server? They can be downloaded again.`)) return;
        let failed = 0;
        for (const v of view._dl || []) { try { await api(`/api/tv/server-library/${enc(v.id)}`, { method: "DELETE" }); } catch { failed++; } }
        toast(failed ? `Removed what it could (${failed} not yours to remove)` : "Removed from the server");
      }
      draw();
    } catch (er) { toast(er.message); }
  };
  view.addEventListener("click", onClick);
  view._dlOff = () => { view.removeEventListener("click", onClick); view._dlOff = null; };
  try {
    while (await draw()) { await new Promise((r) => setTimeout(r, 2000)); if (stale(tok)) return; }
  } catch (e) { if (!stale(tok)) $("#d-lib").innerHTML = failed(e); }
}

// --- For you: YouTube's picks (signed in) mixed with picks from what you watch here
function recCard(v, list) {
  // (Not interested / Don't recommend are in the card's own menu: long-press OK, the menu key, or right-click)
  return `<div class="rec" data-rec="${esc(v.id)}">${vcard(v, list)}
    <div class="rec-why muted small">${esc(v.why || "")}</div></div>`;
}
async function renderForYou(tok, fresh = false) {
  view.innerHTML = `<div class="shelf-head"><h1>For you</h1>
      <span><a class="btn small" href="#/hidden">${svg("hide")} Hidden</a> <button class="btn small" id="fy-refresh">${svg("refresh")} Refresh</button></span></div>
    <div id="fy-list">${loading("Finding things you might like…")}</div>`;
  $("#fy-refresh").onclick = () => { location.hash = "#/foryou?fresh=1"; if (fresh) route(); };
  let r;
  try { r = await api(`/api/tv/recommended${fresh ? "?fresh=1" : ""}`, { timeout: 90000 }); }
  catch (e) { if (!stale(tok)) $("#fy-list").innerHTML = failed(e); return; }
  if (stale(tok)) return;
  if (fresh) history.replaceState(null, "", "#/foryou");
  const note = !state.me.youtube ? '<p class="muted small">Sign in to YouTube on the music site (Account page) to mix in YouTube\'s own picks for you.</p>'
    : r.youtube_error ? `<p class="note">YouTube's picks didn't load this time: ${esc(r.youtube_error)}</p>` : "";
  if (!r.items.length) {
    $("#fy-list").innerHTML = note + `<div class="empty">${r.seeds ? "Nothing new to suggest right now. Try Refresh later." : "Watch or like a few videos and suggestions show up here."}</div>`;
    return;
  }
  const items = r.items, list = regList(items);
  let shown = 0;
  const more = () => {
    const next = items.slice(shown, shown + 48); shown += next.length;
    $("#fy-grid").insertAdjacentHTML("beforeend", next.map((v) => recCard(v, list)).join(""));
    $("#fy-more").hidden = shown >= items.length;
  };
  $("#fy-list").innerHTML = note + `<div class="grid" id="fy-grid"></div><div class="more-row" id="fy-more"><button class="btn">Show more</button></div>`;
  $("#fy-more button").onclick = more;
  more();
}

async function renderHidden(tok) {
  view.innerHTML = `<h1>Hidden from For you</h1><div id="hid-list">${loading()}</div>`;
  try {
    const h = await api("/api/tv/hidden");
    if (stale(tok)) return;
    const row = (kind, x) => `<div class="hid-row"><span>${esc(x.label || x.id)}</span>
      <button class="btn small" data-unhide="${kind}:${esc(x.id)}">Show again</button></div>`;
    $("#hid-list").innerHTML =
      `<h2>Channels <span class="muted small">${h.channel.length}</span></h2>${h.channel.map((x) => row("channel", x)).join("") || '<p class="muted small">None.</p>'}
       <h2>Videos <span class="muted small">${h.video.length}</span></h2>${h.video.map((x) => row("video", x)).join("") || '<p class="muted small">None.</p>'}`;
    $("#hid-list").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-unhide]"); if (!b) return;
      const [kind, id] = b.dataset.unhide.split(/:(.*)/);
      try {
        await api("/api/tv/hidden", { method: "POST", body: { [kind]: kind === "video" ? { id } : { id, title: id }, on: false } });
        b.closest(".hid-row").remove();
      } catch (er) { toast(er.message); }
    });
  } catch (e) { if (!stale(tok)) $("#hid-list").innerHTML = failed(e); }
}

// Dragging rows into a new order by their handle (.grip), with a finger or a mouse: the box hears
// "rowmove" {from, to} (indexes among `sel`). The page scrolls when you drag near its edge.
function dragRows(box, sel) {
  box.addEventListener("pointerdown", (e) => {
    const g = e.target.closest(".grip"); if (!g || e.button > 0) return;
    const rows = [...box.querySelectorAll(sel)], row = g.closest(sel), from = rows.indexOf(row);
    if (from < 0) return;
    e.preventDefault();
    try { g.setPointerCapture(e.pointerId); } catch { /* ignore */ }
    let gap = from;
    row.classList.add("dragging");
    const move = (ev) => {
      const y = ev.clientY, k = rows.findIndex((r) => y < r.getBoundingClientRect().top + r.offsetHeight / 2);
      gap = k < 0 ? rows.length : k;
      rows.forEach((r, j) => {
        r.classList.toggle("drop-before", j === gap && gap !== from && gap !== from + 1);
        r.classList.toggle("drop-after", j === rows.length - 1 && gap === rows.length && from !== rows.length - 1);
      });
      if (y < 60) scrollBy(0, -14); else if (y > innerHeight - 90) scrollBy(0, 14);
    };
    const end = (ev) => {
      g.removeEventListener("pointermove", move); g.removeEventListener("pointerup", end); g.removeEventListener("pointercancel", end);
      rows.forEach((r) => r.classList.remove("drop-before", "drop-after", "dragging"));
      const to = gap > from ? gap - 1 : gap;
      if (ev.type === "pointerup" && to !== from) {
        // the browser may follow the drag with a click on whatever is under the finger now (a song, a video link): not that one
        const eat = (c) => { c.preventDefault(); c.stopPropagation(); };
        window.addEventListener("click", eat, { capture: true, once: true });
        setTimeout(() => window.removeEventListener("click", eat, { capture: true }), 0);
        box.dispatchEvent(new CustomEvent("rowmove", { detail: { from, to } }));
      }
    };
    g.addEventListener("pointermove", move); g.addEventListener("pointerup", end); g.addEventListener("pointercancel", end);
  });
}

async function renderMine(tok, id) {
  view.innerHTML = loading();
  try {
    const p = await api(`/api/tv/playlists/${id}`);
    if (stale(tok)) return;
    const items = p.items;
    view.innerHTML = `<div class="shelf-head"><h1>${esc(p.name)}</h1>
        <span><span id="m-playall"></span>
        <button class="btn" id="m-rename">Rename</button> <button class="btn danger" id="m-del">${svg("trash")} Delete</button></span></div>
      <div class="grid list mine" id="mine-rows"></div>`;
    // drawn again in place after a change (no jump to the top); `focus`: the row to put the focus on
    const draw = (focus = -1) => {
      const list = regList(items, WHOLE);
      $("#m-playall").innerHTML = items.length ? `<a class="btn accent" href="#/watch/${enc(items[0].id)}?l=${list}">${svg("play")} Play all</a>` : "";
      $("#mine-rows").innerHTML = items.map((v, i) => `<div class="mine-row" data-i="${i}"><span class="grip" title="Drag to move" aria-hidden="true">${svg("grip")}</span>${vcard(v, list)}
        <button class="icon-btn" data-mmenu="${i}" aria-label="Move ${esc(v.title)}">${svg("more")}</button><button class="icon-btn" data-rm="${v.item}" aria-label="Remove ${esc(v.title)}">${svg("close")}</button></div>`).join("")
        || '<div class="empty">Nothing saved here yet.</div>';
      if (focus >= 0) $(`#mine-rows .mine-row[data-i="${focus}"] .vcard`)?.focus({ preventScroll: true });
    };
    const move = async (from, to) => {
      if (to === from || to < 0 || to >= items.length) return;
      const v = items[from], rest = items.filter((_, k) => k !== from);
      try { await api(`/api/tv/playlists/${id}`, { method: "POST", body: { move: v.item, before: rest[to]?.item ?? null } }); } catch (e) { toast(e.message); return; }
      rest.splice(to, 0, v); items.splice(0, items.length, ...rest);
      draw(to);
    };
    draw();
    dragRows($("#mine-rows"), ".mine-row");
    $("#mine-rows").addEventListener("rowmove", (e) => move(e.detail.from, e.detail.to));
    $("#mine-rows").addEventListener("click", async (e) => {
      const g = e.target.closest(".grip"); if (g) { e.preventDefault(); return; }
      const mm = e.target.closest("[data-mmenu]");
      if (mm) {
        const i = +mm.dataset.mmenu;
        Menu.show(`<div class="menu-head" style="grid-template-columns:1fr"><div class="t-title">${esc(items[i].title)}</div></div>`, [
          i > 0 && { icon: "up", label: "Move up", run: () => move(i, i - 1) },
          i < items.length - 1 && { icon: "down", label: "Move down", run: () => move(i, i + 1) },
          i > 1 && { icon: "toTop", label: "Move to the top", run: () => move(i, 0) },
          { icon: "close", label: "Remove from this playlist", danger: true, run: () => mm.closest(".mine-row").querySelector("[data-rm]").click() },
        ]);
        return;
      }
      const b = e.target.closest("[data-rm]"); if (!b) return;
      try { await api(`/api/tv/playlists/${id}`, { method: "POST", body: { remove: +b.dataset.rm } }); } catch (er) { toast(er.message); return; }
      items.splice(items.findIndex((v) => v.item === +b.dataset.rm), 1);
      draw();
    });
    $("#m-rename").onclick = async () => {
      const name = prompt("New name", p.name);
      if (!name?.trim()) return;
      try { await api(`/api/tv/playlists/${id}`, { method: "POST", body: { name: name.trim() } }); route(); } catch (e) { toast(e.message); }
    };
    $("#m-del").onclick = async () => {
      if (!confirm(`Delete "${p.name}"?`)) return;
      try { await api(`/api/tv/playlists/${id}`, { method: "DELETE" }); location.hash = "#/library"; } catch (e) { toast(e.message); }
    };
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

function sponsorPanel() {
  const sb = { ...SB_DEFAULTS, ...(state.me.settings?.sponsorblock || {}) };
  const opts = (k) => (k === "poi_highlight" ? [["button", "Show “Jump to highlight”"], ["off", "Do nothing"]]
    : [["auto", "Skip automatically"], ["button", "Show a Skip button"], ["off", "Do nothing"]])
    .map(([v, t]) => `<option value="${v}" ${sb[k] === v ? "selected" : ""}>${t}</option>`).join("");
  return `<div class="panel sb-panel"><h2>SponsorBlock</h2>
    <p class="muted small">Sponsors, intros, reminders and more, marked by other viewers on <a href="https://sponsor.ajay.app" target="_blank" rel="noopener">SponsorBlock</a>. Your server asks for them, not your devices.</p>
    ${Object.entries(SB).map(([k, [label, color]]) => `<label class="sb-row"><span><i class="sb-dot" style="background:${color}"></i>${esc(label)}</span>
      <select data-sb="${k}" aria-label="${esc(label)}">${opts(k)}</select></label>`).join("")}
    <label class="sb-row"><span>Show them on the progress bar</span><input type="checkbox" data-sb="markers" ${sb.markers ? "checked" : ""}></label></div>`;
}

// ------------------------------------------------------- signing a TV in with your phone
// The sign-in page asks the server for a code and shows it; someone signed in enters it on their
// phone (Account → Sign in a TV). The page asks every 3 s, only while it's on screen.

// "Sign in a TV" (Account): the code the TV shows -> what's asking -> confirm

// ------------------------------------------------------- Server stats (admins)
// Who uses Encore TV now and on what, what's playing, how long videos take to start, and
// problems (from the server and from players). Refreshed every 10 s while it's open.
let statsTimer = null;
async function renderAdminStats(tok) {
  clearInterval(statsTimer);
  if (!state.me?.is_admin) { view.innerHTML = '<div class="empty">Admins only.</div>'; return; }
  const ago = (t, now) => { const s = Math.max(0, Math.round(now - t)); return s < 60 ? `${s} s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`; };
  const dur = (s) => (s < 3600 ? `${Math.round(s / 60)} min` : s < 86400 ? `${(s / 3600).toFixed(1)} h` : `${(s / 86400).toFixed(1)} days`);
  const KIND = { start: "Wouldn't start", stream: "Stream broke", player: "Player error" };
  const WAYS = { home: "home network", tailscale: "Tailscale", funnel: "Funnel", internet: "internet", proxy: "your proxy", local: "this machine" };
  async function draw() {
    let st;
    try { st = await api("/api/tv/admin/stats"); } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); return; }
    if (stale(tok) || location.hash !== "#/admin/stats") return clearInterval(statsTimer);
    const n = st.now, sv = st.server, med = st.start_median;
    const live = $("#st-live");
    if (!live) return clearInterval(statsTimer);
    const at = live.contains(document.activeElement) ? $$("#st-live [tabindex='0']").indexOf(document.activeElement) : -1;   // (kept over the refresh)
    live.innerHTML = `
      <div class="stats-tiles">
        <div class="panel stat"><div class="stat-n">${st.online.length}</div><div class="muted small">online now</div></div>
        <div class="panel stat"><div class="stat-n">${st.watching}</div><div class="muted small">watching now${st.paused ? ` <span class="muted">(+${st.paused} paused)</span>` : ""}</div></div>
        <div class="panel stat"><div class="stat-n">${st.streams_open}</div><div class="muted small">video streams open</div></div>
        <div class="panel stat"><div class="stat-n">${st.problems_24h}</div><div class="muted small">problems, last 24 h</div></div>
      </div>
      <div class="panel"><h2 class="panel-h">Now</h2>
        ${st.online.length ? st.online.map((o) => `<div class="sb-row"><span><b>${esc(o.user)}</b> <span class="muted small">${esc(o.devices.join(", ") || "")}</span><br>
          ${(o.players || []).map((x) => `<span class="small">${x.playing ? "▶" : "⏸"} ${esc(x.video.title || x.video.id)}${x.video.channel ? ` <span class="muted">· ${esc(x.video.channel)}</span>` : ""}${x.pos != null ? ` <span class="muted">· at ${fmtTime(x.pos)}</span>` : ""} <span class="muted">· ${esc(x.device)}</span></span><br>`).join("")}
          <span class="small">${(o.players || []).length ? "" : o.watching ? `▶ ${esc(o.watching.title || o.watching.id)}${o.watching.channel ? ` <span class="muted">· ${esc(o.watching.channel)}</span>` : ""}${o.pos != null ? ` <span class="muted">· at ${fmtTime(o.pos)}</span>` : ""}${o.quality ? ` <span class="muted">· ${esc(o.quality)}</span>` : ""}` : '<span class="muted">browsing</span>'}</span></span>
          <span class="muted small">${ago(o.seen, n)}</span></div>`).join("") : '<p class="muted small">Nobody right now.</p>'}</div>
      <div class="panel"><h2 class="panel-h">Playback health</h2>
        <p class="muted small" style="margin-top:0">Each play: how much of its time went on loading once it had started (not its start or a seek), how many times it stopped to load, its quality and the way the device reaches the server. More than 2% is worth a look.</p>
        ${(st.health || []).length ? st.health.slice(0, 12).map((h) => {
          const all = h.play + h.wait, pct = all > 0 ? Math.round((h.wait / all) * 1000) / 10 : 0;
          return `<div class="sb-row"><span><b>${esc(h.user)}</b> <span class="muted small">· ${esc(h.device || "")}${h.path ? ` · ${esc(WAYS[h.path] || h.path)}` : ""}${h.quality ? ` · ${esc(h.quality)}` : ""}</span><br>
            <span class="small"><a href="${h.video.id.startsWith("a:") ? "#/play/" : "#/watch/"}${enc(h.video.id)}">${esc(h.video.title || h.video.id)}</a></span></span>
            <span class="small ${pct >= 2 ? "warn" : "muted"}">${pct}% loading${h.stalls ? ` · ${h.stalls} stop${h.stalls === 1 ? "" : "s"}` : ""} · ${fmtTime(Math.round(all))} · ${ago(h.at, n)}</span></div>`;
        }).join("") : '<p class="muted small">No plays yet since the server started.</p>'}</div>
      <div class="panel"><h2 class="panel-h">Problems</h2>
        ${st.problems.length ? st.problems.map((p) => `<div class="sb-row"><span><b>${esc(KIND[p.kind] || p.kind)}</b>${p.recovered ? ' <span class="pill">came right by itself</span>' : ""}
          <span class="muted small">· ${esc(p.user)}${p.device ? ` · ${esc(p.device)}` : ""}${p.engine ? ` · ${p.engine === "app" ? "app player" : "page player"}` : ""}</span><br>
          <span class="small">${p.video ? `<a href="${p.video.startsWith("a:") ? "#/play/" : "#/watch/"}${enc(p.video)}">${esc(p.title || p.video)}</a>: ` : ""}${esc(p.message || "")}</span></span>
          <span class="muted small">${ago(p.at, n)}</span></div>`).join("") : '<p class="muted small">None since the server started.</p>'}</div>
      <div class="panel"><h2 class="panel-h">Video starts</h2>
        <p class="muted small" style="margin-top:0">${med.count ? `Last 24 h: ${med.count} new starts, typically ${med.lookup}s asking YouTube + ${med.manifest}s for the stream.` : "None yet."} Replays and resumed videos start from memory and aren't listed.</p>
        ${st.starts.slice(0, 10).map((x) => `<div class="sb-row"><span class="small"><a href="#/watch/${enc(x.video)}">${esc(x.title || x.video)}</a>
          <span class="muted">· ${x.height ? `${x.height}p ` : ""}${esc(x.codec || "")}</span></span>
          <span class="small ${x.lookup + x.manifest > 6 ? "warn" : "muted"}">${x.lookup}s + ${x.manifest}s · ${ago(x.at, n)}</span></div>`).join("")}</div>
      <div class="panel"><h2 class="panel-h">Server</h2>
        <div class="sb-row"><span>Encore ${esc(sv.version)}${sv.ytdlp ? ` · yt-dlp ${esc(sv.ytdlp)}` : ""}</span><span class="muted small">up ${dur(sv.uptime)}</span></div>
        <div class="sb-row"><span>Memory ${sv.memory_mb ?? "?"} MB · CPU ${sv.cpu_percent}% · ${sv.threads} threads</span><span class="muted small">${sv.disk_free_gb} GB free</span></div>
        <div class="sb-row"><span>Streams relayed now (music and TV): ${sv.streams_all}</span><span class="muted small">${sv.live_checked} channels checked for live · ${sv.recording} recording</span></div>
        <p class="muted small">Since the server started: ${st.totals.plays || 0} video${st.totals.plays === 1 ? "" : "s"} played, ${st.totals.problems || 0} problem${st.totals.problems === 1 ? "" : "s"}. Kept in memory only.</p></div>`;
    // nothing here to press: each tile and row can be reached with the remote, to scroll through them
    live.querySelectorAll(".stat, .sb-row, .panel > p").forEach((e) => { if (!e.querySelector("a")) e.tabIndex = 0; });   // (a row with a link: the link is the stop)
    if (at >= 0) $$("#st-live [tabindex='0']")[at]?.focus({ preventScroll: true });
  }
  // the live part (who's on, problems, video starts, the server) every 10 s; Health, Bandwidth, Speed (with Export) and the
  // server's errors below it, each refreshing itself (web-shared/admin.js)
  view.innerHTML = `<h1>Server stats</h1><div id="st-live">${loading()}</div><div id="st-rd"></div><div id="st-server"></div>`;
  // your Real-Debrid account (with a key): how many it's fetching of how many (Get it ready waits when it's full)
  api("/api/tv/debrid?active=1").then((d) => {
    const el = $("#st-rd");
    if (!el || !d.connected) return;
    el.innerHTML = `<div class="panel"><h2 class="panel-h">Your Real-Debrid</h2><div class="sb-row" tabindex="0"><span>${d.active
      ? `${d.active.nb} of ${d.active.limit} downloading at once${d.active.limit && d.active.nb >= d.active.limit ? " · full: Get it ready waits for room" : ""}`
      : esc(d.active_error || "Real-Debrid didn't say")}</span><span class="muted small">${esc(d.username)}${d.premium_days != null ? ` · premium ${d.premium_days} days` : ""}</span></div></div>`;
  }).catch(() => {});
  await draw();
  if (stale(tok)) return;
  Admin.serverStats($("#st-server"));
  statsTimer = setInterval(draw, 10000);
}

// ------------------------------------------------------- Account → Connection to your server (speed test)
// Downloads test data from Encore for up to 10 s (/api/speedtest, made up on the server: nothing else is fetched)
// and says how fast it came, which way this device connects (/api/connection) and what that's enough for.
const SpeedTest = (() => {
  const PATH = { home: "your home network", tailscale: "Tailscale", funnel: "Tailscale Funnel", internet: "the internet", local: "this server itself", proxy: "your own proxy (VPS)" };
  const NEEDS = [["720p", 5], ["1080p", 10], ["4K (web)", 25], ["1080p remux", 40], ["4K remux", 80]];
  const ADVICE = {
    funnel: `This device isn't on your tailnet, so it comes in through Funnel: Tailscale's public relay, which has a speed limit Tailscale doesn't publish (often well under what a 4K movie needs).
      At home with the server? ${window.EncoreTVAndroid ? "Use <b>Change server</b> (App &amp; updates, above) and pick the address found on your home network" : "Open Encore TV at your server's home-network address (port 8082)"}, or install the Tailscale app on this device. Away from home: install Tailscale.`,
    tailscale: "Straight to your server over Tailscale. Slower than your internet? Tailscale may be going through one of its relays instead of connecting directly (on the server: tailscale status says \"relay\").",
    home: "Straight to your server on your home network: the fastest way. A slow result here is the Wi-Fi or the device itself.",
    internet: "Straight to your server over the internet (a port forward or a reverse proxy): your home upload speed is the limit.",
    local: "",
    proxy: "Through your own server in front of Encore (a VPS): the slower of its connection to you and its connection to Encore over Tailscale is the limit. Server stats → Bandwidth shows whether that one goes direct.",
  };
  const fmt = (n) => (n >= 100 ? Math.round(n) : n.toFixed(1));
  const panel = () => `<div class="panel" id="speed"><h2 class="panel-h">Connection to your server</h2>
    <p class="muted small" style="margin-top:0">How fast this device gets video from Encore, and which way it connects.</p>
    <div class="sb-row"><span id="speed-out" aria-live="polite">Not tested yet.</span><button class="btn" id="speed-go">Test connection</button></div>
    <div id="speed-more" class="small"></div></div>`;
  async function run(el) {
    const out = el.querySelector("#speed-out"), more = el.querySelector("#speed-more"), btn = el.querySelector("#speed-go");
    btn.disabled = true;
    more.innerHTML = "";
    out.textContent = "Testing…";
    let path = null;
    try { path = (await api("/api/connection")).path; } catch { /* (still test) */ }
    const ctl = new AbortController();
    const t0 = performance.now();
    let bytes = 0, mark = null, markBytes = 0, err = null;
    try {
      const r = await fetch("/api/speedtest?mb=200", { signal: ctl.signal, cache: "no-store", credentials: "same-origin" });
      if (!r.ok) throw new Error(r.status === 503 ? "Another speed test is running; try again in a moment." : `The server said ${r.status}`);
      const rd = r.body.getReader();
      for (;;) {
        const { done, value } = await rd.read();
        if (done) break;
        bytes += value.length;
        const now = performance.now();
        if (mark === null && now - t0 > 1000) { mark = now; markBytes = bytes; }   // (the first second: getting going)
        if (mark !== null && now - mark > 300) out.textContent = `Testing… ${fmt((bytes - markBytes) * 8 / (now - mark) / 1000)} Mbps`;
        if (now - t0 > 10000 || !el.isConnected) { ctl.abort(); break; }
      }
    } catch (e) { if (e.name !== "AbortError") err = e; }
    btn.disabled = false;
    if (!el.isConnected) return;
    if (err && bytes < 1 << 20) { out.textContent = `Couldn't test: ${err.message}`; return; }
    const end = performance.now();
    const rate = mark !== null && end - mark > 500 ? (bytes - markBytes) * 8 / (end - mark) / 1000 : bytes * 8 / (end - t0) / 1000;
    out.innerHTML = `<b>${fmt(rate)} Mbps</b>${path && PATH[path] ? `, through ${esc(PATH[path])}` : ""}`;
    api("/api/speedtest/result", { method: "POST", body: { mbps: Math.round(rate * 10) / 10 } }).catch(() => {});   // (for Bandwidth: what really arrived)
    more.innerHTML = `<p style="margin:.4em 0">Enough for: ${NEEDS.map(([n, need]) => `<span class="${rate >= need * 1.2 ? "" : "warn"}">${rate >= need * 1.2 ? "✓" : "✗"} ${n} <span class="muted">(about ${need} Mbps)</span></span>`).join(" · ")}</p>
      ${ADVICE[path] ? `<p class="muted" style="margin:.4em 0">${ADVICE[path]}</p>` : ""}
      <p class="muted" style="margin:.4em 0">This is Encore to this device. A movie also has to come from your debrid service to Encore${state.me?.is_admin ? ": Server stats → Bandwidth shows that side too" : ""}.</p>`;
  }
  const wire = () => { const el = $("#speed"); el?.querySelector("#speed-go").addEventListener("click", () => run(el)); };
  return { panel, wire, run, PATH };
})();

// ------------------------------------------------------- app & server updates
// Account's "App & updates" box (the same in the music app): this app's version and the newest one
// the server has (with what's new), the page's own version, and for admins the server's update
// service. A dot on the avatar says something's ready. Asked on start and when Account opens.

// The Android apps: an admin signing in tells the server the app's certificate, so Android lets the
// app use this server's passkeys (the server publishes it at /.well-known/assetlinks.json)
// Account → App lock (the Android apps): fingerprint, face or screen lock when the app opens

// Account → Passkeys: sign in with a fingerprint, face or PIN (passkey.js)

// ------------------------------------------------------------ kids profiles (docs/kids-profile-plan.md; the owner, 2026-11-04)
// The server holds every rule (what a kids profile reaches, titles under its level, YouTube's Restricted Mode). The page
// gives a kids profile its simpler Home and Account (Leave: its adult's PIN), and its adult the Kids profiles panel
// (Account) and Allow for kids (a title's page).
const kidMode = () => !!state.me?.kid;
const Kids = (() => {
  // its Home: where it stopped, its adult's channels' newest videos, then movies and shows for its level
  async function home(tok) {
    view.innerHTML = `<h1>Hi, ${esc(state.me.username)}</h1>${Recap.banner("home")}<div id="kid-rows">${loading()}</div>`;
    const get = (p) => api(p, { timeout: 60000 }).catch(() => null);
    const [yt, ti, feed, kh] = await Promise.all([get("/api/tv/continue"), Features.has("tv_addons") ? get("/api/tv/addon/continue") : null,
      get("/api/tv/feed"), get("/api/kids/home")]);
    if (stale(tok)) return;
    const box = $("#kid-rows"); if (!box) return;
    if (yt) Positions.merge(yt.items); if (ti) Positions.merge(ti.items);
    const sh = { shelf: true }, out = [];
    const cont = [...(yt?.items || []).filter((v) => Positions.get(v.id) > 0), ...(ti?.items || [])].sort((a, b) => (b.updated || 0) - (a.updated || 0)).slice(0, 16);
    if (cont.length) out.push(`<h2>Continue watching</h2>${grid(cont, { ...sh, meta: { single: true } })}`);
    if (feed?.items?.length) out.push(`<h2>Your channels</h2>${grid(feed.items.slice(0, 48), sh)}`);
    else if (!kh?.channels?.length) out.push(`<div class="empty">${esc(state.me.kid.parent)} can pick channels for you (Account → Kids profiles).</div>`);
    for (const r of kh?.rows || []) if (r.items.length) out.push(`<h2>${esc(r.name)}</h2><div class="grid posters row">${r.items.slice(0, 20).map(tcard).join("")}</div>`);
    box.innerHTML = out.map((x) => `<section class="home-row kid-row">${x}</section>`).join("") || '<div class="empty">Nothing here yet.</div>';
  }
  // a PIN pad the remote can use (digits, ⌫, OK; a keyboard's or a remote's number keys too): onPin(pin) -> error text or ""
  function pad(el, onPin) {
    el.innerHTML = `<div class="kid-dots" aria-live="polite"> </div>
      <div class="kid-pad">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => `<button type="button" class="btn" data-k="${n}">${n}</button>`).join("")}
        <button type="button" class="btn" data-k="back" aria-label="Delete">⌫</button><button type="button" class="btn" data-k="0">0</button>
        <button type="button" class="btn accent" data-k="ok">OK</button></div>
      <div class="kid-msg small"></div>`;
    const dots = el.querySelector(".kid-dots"), msg = el.querySelector(".kid-msg");
    let pin = "", busy = false;
    const draw = () => { dots.textContent = "•".repeat(pin.length) || " "; };
    async function go() {
      if (busy) return;
      if (pin.length < 4) { msg.textContent = "4 to 8 digits"; return; }
      busy = true;
      try { const err = await onPin(pin); if (err) { pin = ""; draw(); msg.textContent = err; } }
      finally { busy = false; }
    }
    function key(x) {
      msg.textContent = "";
      if (x === "back") pin = pin.slice(0, -1);
      else if (x === "ok") return go();
      else if (/^\d$/.test(x) && pin.length < 8) pin += x;
      draw();
    }
    el.addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (b) key(b.dataset.k); });
    el.addEventListener("keydown", (e) => { if (/^\d$/.test(e.key)) { key(e.key); e.preventDefault(); } else if (e.key === "Backspace") { key("back"); e.preventDefault(); } });
  }
  const wrong = (e) => (e.message === "wrong PIN" ? "Wrong PIN" : e.message);
  // asking its adult: more time, or a title it can't see; or the adult types their PIN here (yes at once)
  async function ask(body, said) {
    try { await api("/api/kids/ask", { method: "POST", body }); toast(said || `Asked ${state.me.kid.parent}`); watch(); }
    catch (e) { toast(e.message); }
  }
  let watching = 0;
  function watch() {   // (an answer comes: the status, every 10 s, while it waits)
    clearInterval(watching);
    let n = 0;
    watching = setInterval(async () => {
      if (++n > 180) return clearInterval(watching);
      let st;
      try { st = await api("/api/kids/status"); } catch { return; }
      const done = st.asks.find((x) => x.status !== "waiting" && !told.has(x.id));
      if (done) { told.add(done.id); toast(done.status === "yes" ? `${state.me.kid.parent} said yes` : `${state.me.kid.parent} said no`); }
      if (bedOpen && !st.bedtime.now) bedDone();
      if (!st.asks.some((x) => x.status === "waiting") && !bedOpen) clearInterval(watching);
    }, 10000);
  }
  const told = new Set();
  // bedtime: what was playing finished; nothing new starts. More time: ask, or the adult's PIN here
  let bedOpen = false;
  function bedtime(msg) {
    if (bedOpen) return;
    bedOpen = true;
    try { Player.stop(); } catch { /* (nothing playing) */ }
    const p = state.me.kid.parent;
    // (a cover over the page, not the page itself: whatever was opening it carries on underneath)
    document.body.insertAdjacentHTML("beforeend", `<div class="kid-bed-cover nav-trap" id="kid-bed"><div class="kid-bed"><h1>${esc(msg)}</h1><p class="muted">See you tomorrow!</p>
      <div class="actions">${[15, 30, 60].map((m) => `<button type="button" class="btn" data-more="${m}">Ask ${esc(p)} for ${m} more minutes</button>`).join("")}</div>
      <p class="small">Or ${esc(p)} types their PIN here for 30 more minutes:</p><div id="kid-bed-pad"></div></div></div>`);
    $("#kid-bed").addEventListener("click", (e) => { const b = e.target.closest("[data-more]"); if (b) ask({ kind: "time", minutes: +b.dataset.more }); });
    pad($("#kid-bed-pad"), async (pin) => {
      try { await api("/api/kids/ask", { method: "POST", body: { kind: "time", minutes: 30, pin } }); bedDone(); toast("30 more minutes"); return ""; }
      catch (e) { return wrong(e); }
    });
    watch();
    $("#kid-bed [data-more]")?.focus({ preventScroll: true });
  }
  function bedDone() { bedOpen = false; $("#kid-bed")?.remove(); route(); }
  // a search's title it can't see: only its name, and Ask to watch
  const lockedCard = (t) => `<button type="button" class="tcard locked" data-lock="${esc(JSON.stringify({ kind: t.kind, id: t.id, name: t.name }))}">
      <div class="poster locked-poster"><span>${svg("user")}</span></div><div class="v-title">${esc(t.name)}</div><div class="v-sub">Ask to watch</div></button>`;
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-lock]"); if (!b || !kidMode()) return;
    const t = JSON.parse(b.dataset.lock), p = state.me.kid.parent;
    Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(t.name)}</div><div class="t-sub">Ask ${esc(p)} to watch it</div></div></div>`, [
      { label: `Ask ${p} on their phone`, icon: "user", run: () => ask({ kind: "watch", title: t }, `Asked ${p}`) },
      { label: `${p} is here (their PIN)`, icon: "check", run: () => {
        view.insertAdjacentHTML("afterbegin", `<div class="panel" id="kid-ask-pad"><h2 class="panel-h">${esc(p)}'s PIN for ${esc(t.name)}</h2><div></div></div>`);
        $("#kid-ask-pad").scrollIntoView({ block: "start" });
        pad($("#kid-ask-pad > div"), async (pin) => {
          try { await api("/api/kids/ask", { method: "POST", body: { kind: "watch", title: t, pin } }); $("#kid-ask-pad")?.remove(); toast("Allowed for today"); route(); return ""; }
          catch (er) { return wrong(er); }
        });
        $("#kid-ask-pad [data-k]")?.focus({ preventScroll: true });
      } },
    ]);
  });
  // the adult: their kids' asks, as a bar at the bottom while any page is open (every 20 s), and on Account
  let shownAsk = 0;
  async function asksBar() {
    if (kidMode() || !state.me?.kids?.length || document.hidden) return;
    let r;
    try { r = await api("/api/kids/asks"); } catch { return; }
    const a = r.asks.find((x) => x.status === "waiting");
    $("#kid-asks")?.remove();
    if (!a) return;
    if (a.id !== shownAsk) { shownAsk = a.id; }
    document.body.insertAdjacentHTML("beforeend", `<div class="kid-asks" id="kid-asks" role="status"><span>${esc(a.words)}</span>
      <button type="button" class="btn small accent" data-answer="yes">Yes</button>${a.kind === "watch" ? '<button type="button" class="btn small" data-answer="always">Always</button>' : ""}
      <button type="button" class="btn small" data-answer="no">No</button></div>`);
    $("#kid-asks").onclick = async (e) => {
      const b = e.target.closest("[data-answer]"); if (!b) return;
      try { await api(`/api/kids/asks/${a.id}`, { method: "POST", body: { answer: b.dataset.answer } }); $("#kid-asks")?.remove(); toast(b.dataset.answer === "no" ? "Said no" : "Said yes"); asksBar(); }
      catch (er) { toast(er.message); }
    };
  }
  setInterval(asksBar, 20000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) asksBar(); });
  // its Account: what it is, and Leave (its adult's PIN, on a pad the remote can use)
  function account() {
    const k = state.me.kid, locked = Who.locked()?.id === state.me.id;
    view.innerHTML = `<h1>Account</h1>
      <div class="panel"><h2 class="panel-h">${esc(state.me.username)}</h2><p class="muted">A kids profile (${esc(k.level_name)}), set up by ${esc(k.parent)}.</p>
        ${locked ? `<p class="small">This TV is locked to ${esc(state.me.username)}'s profile: it always starts here.</p>` : ""}</div>
      <div class="panel" id="kid-leave"><h2 class="panel-h">Leave the kids profile</h2>
        <p class="muted small">${esc(k.parent)}'s PIN takes this TV back to ${esc(k.parent)}${locked ? " for now (it comes back here when the app starts again, or after 30 minutes unused)" : ""}.</p><div id="kid-leave-pad"></div>
        ${Who.known() ? `<div class="actions"><button type="button" class="btn small" id="kid-who">${svg("user")} Switch profile</button></div>` : ""}</div>
      <p class="muted small">Encore TV ${APP_VERSION}</p>`;
    $("#kid-who")?.addEventListener("click", () => Who.open());
    pad($("#kid-leave-pad"), async (pin) => {
      try {
        const r = await api("/api/kids/leave", { method: "POST", body: { pin } });
        if (r.locked) Who.say(`Out of ${state.me.username}'s profile for now: this TV is locked to it (Account → Kids profiles to unlock it)`);
        location.hash = "#/"; location.reload(); return "";
      } catch (e) { return wrong(e); }
    });
  }
  // the adult's panel (Account): their kids profiles, each one's level, channels, allowed titles and what it did
  async function panel(el) {
    let r;
    try { r = await api("/api/kids"); } catch { el.hidden = true; return; }
    if (state.me) state.me.kids = r.kids.map((k) => ({ id: k.id, name: k.name }));   // (Allow for kids on title pages, at once)
    phoneAsks();
    const card = (k) => `<div class="kid-card" data-kid="${k.id}">
        <div class="kid-head"><b>${esc(k.name)}</b><span class="muted small">${k.today ? `${Math.round(k.today / 60)} min today` : "nothing watched today"}</span></div>
        <label class="sb-row"><span>Age level</span><select data-act="level" aria-label="Age level for ${esc(k.name)}">${r.levels.map((l) =>
          `<option value="${l.id}" ${l.id === k.level ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select></label>
        ${[["bed_school", "Bedtime on school nights (Sun–Thu)"], ["bed_weekend", "Bedtime on Friday and Saturday"]].map(([key, label]) =>
          `<label class="sb-row"><span>${label}<br><span class="muted small">What's playing finishes; nothing new starts until 6 in the morning</span></span>
            <select data-act="${key}" aria-label="${label} for ${esc(k.name)}"><option value="">None</option>${BED_TIMES.map((t) =>
              `<option value="${t}" ${k[key] === t ? "selected" : ""}>${esc(bedLabel(t))}</option>`).join("")}</select></label>`).join("")}
        <div class="small"><b>Channels</b> <span class="muted">(YouTube: these first, the rest through Restricted Mode)</span></div>
        <div class="chips">${k.channels.map((c) => `<button type="button" class="chip" data-act="unchannel" data-id="${esc(c.id)}" aria-label="Take ${esc(c.name)} off">${esc(c.name || c.id)} ✕</button>`).join("") || '<span class="muted small">None yet</span>'}</div>
        <div class="actions"><button type="button" class="btn small" data-act="suggest">${svg("plus")} Add channels</button>
          <form class="kid-find" data-act="find"><input class="field" name="q" placeholder="Find a channel" aria-label="Find a channel for ${esc(k.name)}"></form></div>
        <div class="kid-found"></div>
        ${k.allowed.length ? `<div class="small"><b>Allowed for ${esc(k.name)}</b> <span class="muted">(unrated, or over the level)</span></div><div class="chips">${k.allowed.map((a) =>
          `<button type="button" class="chip" data-act="unallow" data-key="${esc(a.key)}" aria-label="Not allowed any more: ${esc(a.name)}">${esc(a.name)} ✕</button>`).join("")}</div>` : ""}
        ${k.locked.length ? `<div class="small"><b>Locked to ${esc(k.name)}'s profile</b> <span class="muted">(they always start in it; your PIN takes one out for now)</span></div>
          <div class="chips">${k.locked.map((d) => `<button type="button" class="chip" data-act="unlock" data-device="${d.id}" aria-label="Unlock ${esc(d.name)}">${esc(d.name)}${d.here ? " (this one)" : ""} · Unlock</button>`).join("")}</div>` : ""}
        <div class="actions"><button type="button" class="btn small" data-act="activity">What ${esc(k.name)} watched</button>
          <button type="button" class="btn small accent" data-act="enter">Put this ${tvMode ? "TV" : "device"} in ${esc(k.name)}'s profile</button>
          ${k.locked.some((d) => d.here) ? "" : `<button type="button" class="btn small" data-act="lock">${svg("lock")} Lock this ${tvMode ? "TV" : "device"} to it</button>`}
          <button type="button" class="btn small" data-act="remove">Remove</button></div>
        <div class="kid-activity"></div></div>`;
    let asks = [];
    try { asks = r.kids.length ? (await api("/api/kids/asks")).asks : []; } catch { /* (not now) */ }
    const askRow = (a) => `<div class="kid-ask" data-ask="${a.id}"><span>${esc(a.words)}</span>${a.status === "waiting"
      ? `<button type="button" class="btn small accent" data-answer="yes">Yes</button>${a.kind === "watch" ? '<button type="button" class="btn small" data-answer="always">Always</button>' : ""}<button type="button" class="btn small" data-answer="no">No</button>`
      : `<span class="muted small">${a.status === "yes" ? "said yes" : "said no"}</span>`}</div>`;
    el.innerHTML = `<h2 class="panel-h">Kids profiles</h2>
      ${asks.length ? `<div class="kid-asklist">${asks.map(askRow).join("")}</div>` : ""}
      <p class="muted small">A profile for a kid, attached to you: movies, shows and anime up to its age level (unrated ones only when you allow them on their page), YouTube through Restricted Mode and the channels you pick, no comments, downloads or casting. Your PIN takes a TV out of it. Your phone's remote can take over their TV (Cast), and their rules still apply there.</p>
      ${phoneNote()}
      ${r.pin ? "" : '<p class="note">Set a PIN first (PIN lock, on this page): it\'s what takes a TV out of the kids profile.</p>'}
      ${r.kids.map(card).join("")}
      ${r.pin && r.kids.length < 10 ? `<form class="actions" id="kid-add"><input class="field" name="name" maxlength="32" placeholder="Their name" aria-label="The kid's name">
        <select name="level" aria-label="Age level">${r.levels.map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join("")}</select>
        <button class="btn">${svg("plus")} Add a kids profile</button></form>` : ""}`;
    const again = () => panel(el);
    el.querySelectorAll("[data-ask]").forEach((row) => row.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-answer]"); if (!b) return;
      try { await api(`/api/kids/asks/${row.dataset.ask}`, { method: "POST", body: { answer: b.dataset.answer } }); toast(b.dataset.answer === "no" ? "Said no" : "Said yes"); again(); }
      catch (er) { toast(er.message); }
    }));
    const set = async (id, body, say) => { try { await api(`/api/kids/${id}`, { method: "POST", body }); if (say) toast(say); again(); } catch (e) { toast(e.message); } };
    $("#kid-add", el)?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      try { await api("/api/kids", { method: "POST", body: { name: String(f.get("name") || "").trim(), level: f.get("level") } }); toast("Kids profile made"); again(); }
      catch (er) { toast(er.message); }
    });
    el.querySelectorAll("[data-kid]").forEach((c) => {
      const id = +c.dataset.kid, k = r.kids.find((x) => x.id === id);
      const channelChoices = (list, where) => {
        const have = new Set(k.channels.map((x) => x.id));
        where.innerHTML = list.length ? `<div class="chips">${list.map((x) => `<button type="button" class="chip" data-add="${esc(x.id)}" ${have.has(x.id) ? "disabled" : ""}>${have.has(x.id) ? "✓ " : "+ "}${esc(x.name)}</button>`).join("")}</div>`
          : '<p class="muted small">No channels found.</p>';
        where.onclick = (ev) => { const b = ev.target.closest("[data-add]"); const x = b && list.find((y) => y.id === b.dataset.add); if (x) set(id, { channel: { ...x, on: true } }, `${x.name}: added`); };
      };
      c.addEventListener("change", (e) => {
        const act = e.target.dataset.act;
        if (act === "level") set(id, { level: e.target.value }, "Saved");
        else if (act === "bed_school" || act === "bed_weekend") set(id, { [act]: e.target.value || null }, "Saved");
      });
      c.querySelector('[data-act="find"]').addEventListener("submit", async (e) => {
        e.preventDefault();
        const q = new FormData(e.target).get("q").trim(); if (!q) return;
        try {
          const res = await api(`/api/tv/search?q=${enc(q)}&f=channels`);
          channelChoices(res.results.filter((x) => x.type === "channel" && /^UC/.test(x.id)).map((x) => ({ id: x.id, name: x.title, thumb: x.thumb })), c.querySelector(".kid-found"));
        } catch (er) { toast(er.message); }
      });
      c.addEventListener("click", async (e) => {
        const b = e.target.closest("[data-act]"); if (!b || b.tagName === "FORM" || b.tagName === "SELECT") return;
        const act = b.dataset.act;
        if (act === "unchannel") set(id, { channel: { id: b.dataset.id, on: false } }, "Taken off");
        else if (act === "unlock") {
          try { await api(`/api/kids/${id}/lock`, { method: "POST", body: { on: false, device: +b.dataset.device } }); toast("Unlocked"); Who.refresh(); again(); }
          catch (er) { toast(er.message); }
        } else if (act === "lock") {
          Menu.show(`<div class="menu-head"><div><div class="t-title">Lock this ${tvMode ? "TV" : "device"} to ${esc(k.name)}'s profile?</div><div class="t-sub">It goes into it now, and always starts in it. Your PIN takes it out for now; unlock it here, from any of your devices.</div></div></div>`,
            [{ label: `Yes, lock it to ${k.name}`, icon: "lock", run: async () => { try { await api(`/api/kids/${id}/lock`, { method: "POST", body: { on: true, name: Who.deviceName() } }); location.hash = "#/"; location.reload(); } catch (er) { toast(er.message); } } },
              { label: "Not now", icon: "close", run: () => {} }]);
        }
        else if (act === "unallow") set(id, { allow: { key: b.dataset.key, on: false } }, "Not allowed any more");
        else if (act === "suggest") {
          const where = c.querySelector(".kid-found"); where.innerHTML = loading();
          try { channelChoices((await api("/api/kids/channels/suggested", { timeout: 60000 })).channels, where); } catch (er) { where.innerHTML = failed(er); }
        } else if (act === "activity") {
          const where = c.querySelector(".kid-activity"); where.innerHTML = loading();
          try {
            const a = await api(`/api/kids/${id}/activity`);
            const day = (d) => new Date(`${d.day}T12:00:00`).toLocaleDateString([], { weekday: "short" });
            where.innerHTML = `<p class="small">This week: ${a.days.map((d) => `${day(d)} ${Math.round(d.seconds / 60)} min`).join(" · ")}</p>
              <p class="small"><b>Searched</b> ${a.searches.slice(0, 15).map((x) => esc(x.text)).join(" · ") || '<span class="muted">nothing</span>'}</p>
              <p class="small"><b>Watched</b> ${[...a.titles.map((x) => x.name), ...a.videos.map((x) => x.title)].slice(0, 20).map(esc).join(" · ") || '<span class="muted">nothing yet</span>'}</p>`;
          } catch (er) { where.innerHTML = failed(er); }
        } else if (act === "enter") {
          Menu.show(`<div class="menu-head"><div><div class="t-title">Put this ${tvMode ? "TV" : "device"} in ${esc(k.name)}'s profile?</div><div class="t-sub">Your PIN takes it out again (Account).</div></div></div>`,
            [{ label: `Yes, ${k.name}'s profile`, icon: "check", run: async () => { try { await api(`/api/kids/${id}/enter`, { method: "POST" }); location.hash = "#/"; location.reload(); } catch (er) { toast(er.message); } } },
              { label: "Not now", icon: "close", run: () => {} }]);
        } else if (act === "remove") {
          Menu.show(`<div class="menu-head"><div><div class="t-title">Remove ${esc(k.name)}'s profile?</div><div class="t-sub">What it watched and its settings go too.</div></div></div>`,
            [{ label: "Remove", icon: "trash", danger: true, run: async () => { try { await api(`/api/kids/${id}`, { method: "DELETE" }); toast("Removed"); again(); } catch (er) { toast(er.message); } } },
              { label: "Keep it", icon: "close", run: () => {} }]);
        }
      });
    });
  }
  // a title's page (the adult's): allow it for one of their kids, when it's unrated or over the level
  const allowButton = () => (state.me?.kids?.length ? `<button class="btn" id="t-kids">${svg("user")} Allow for kids</button>` : "");
  function wireAllow(key, name) {
    $("#t-kids")?.addEventListener("click", () => Menu.show(`<div class="menu-head"><div><div class="t-title">Allow ${esc(name)} for…</div><div class="t-sub">Even if it's unrated or over their age level</div></div></div>`,
      state.me.kids.map((k) => ({ label: k.name, icon: "user", run: async () => {
        try { await api(`/api/kids/${k.id}`, { method: "POST", body: { allow: { key, on: true, name } } }); toast(`${k.name} can watch it now`); } catch (e) { toast(e.message); }
      } }))));
  }
  // the phone app: its kids' asks come as notifications (a check every 15 minutes or so while it's closed; Yes / No there)
  const phoneBridge = () => (!tvMode && window.EncoreTVAndroid?.setKidAsks ? window.EncoreTVAndroid : null);
  function phoneAsks() {
    try { phoneBridge()?.setKidAsks(!kidMode() && !!state.me?.kids?.length); } catch { /* older app */ }
  }
  const phoneNote = () => (phoneBridge() ? '<p class="muted small">Their asks come to this phone as notifications, with Yes and No: at once while Encore is open, else within about 15 minutes.</p>' : "");
  return { home, account, panel, allowButton, wireAllow, bedtime, lockedCard, asksBar, pad, phoneAsks };
})();

// a cover over the page (Who's watching?, bedtime) keeps the remote in it, even when the page underneath focuses
// something as it finishes loading
{
  let lastIn = null;
  document.addEventListener("focusin", (e) => {
    const trap = document.querySelector(".nav-trap");
    if (!trap) return;
    if (trap.contains(e.target)) { lastIn = e.target; return; }
    const to = (lastIn && trap.contains(lastIn) ? lastIn : null) || trap.querySelector(".who-tile.current, button:not([disabled]), [tabindex='0']");
    to?.focus({ preventScroll: true });
  });
}

// ------------------------------------------------------------ the new look on this device (0.2.278, the owner's N48)
// In the Encore TV app, Account → App & updates turns it on for this device (web-shared/account.js, both keys), and the
// app then opens at the new look (/next/) in place of today's Home, after Who's watching? when that's asked. Today's
// player, a link, a remote, the admin's pages and the rest still open here (the new look sends them here, and Back
// returns there); a locked session stays for its PIN pad (TV boxes don't lock). Its Settings → Account turn it off.
// Who's watching?, when the app asks it as it starts, is the new look's own since 0.2.279 (the owner's N46: its
// features/who, opened by /next/?who=1); today's still answers #/who.
const NewLook = (() => {
  const KEY = "encore.newLook", PLAYER = "encore.next.appPlayer", TRIES = "encore.newLook.tries";   // (the new look's lib/encore/new-look.ts)
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* none here */ } return null; };
  // (0.2.334, the owner's i1: a browser too, from the same Account row; the new look's menu's Today's page stays here
  // for that tab, the switch left on: its lib/encore/new-look.ts `todaysPage`)
  const on = () => store(KEY) === "1";
  const stayHere = () => { try { return sessionStorage.getItem("encore.today") === "1"; } catch { return false; } };
  // (at today's Home as the app opens; or, from Who's watching?, at #/who: the new look's Switch profile)
  // (or at a YouTube link another app handed the app, #/open?u=…: the new look opens it, its app/open/page.tsx)
  // (0.2.413, the audit's b1: or at a phone notification's link, which the app opens at today's page, Alerts.kt: the new
  // look opens its own page for it, its `todaysLinkPath`. Not when the new look itself sent this tab here, e.g. to
  // today's player: it says so first, `encore.fromNext` (the server sends no referrer to tell by). Not on a TV: it has
  // no notifications, and its Play Next row plays here.)
  // (kept as "stay" for this tab once read, so a reload of today's page stays too; the new look clears it as it opens)
  const sent = (() => { try { const v = sessionStorage.getItem("encore.fromNext"); const yes = v === "stay" || (!!v && Date.now() - Number(v) < 30000);
    if (yes) sessionStorage.setItem("encore.fromNext", "stay"); else if (v) sessionStorage.removeItem("encore.fromNext"); return yes; } catch { return true; } })();
  const NOTE = /^#\/(alerts|account|stats|admin\/stats|watch\/[\w-]{11}|title\/(movie|series)\/[^?]+|anime\/\d+|play\/[^?]+)$/;
  const note = () => !!window.EncoreTVAndroid && !tvMode && !sent && NOTE.test(location.hash);
  // (0.2.421, the audit's c3: or at a TV's pairing QR, #/pair/<code>: the new look pairs there, its features/screens/pair-tv)
  const pairing = () => !tvMode && !sent && /^#\/pair\/\d{6}$/.test(location.hash);
  const link = () => (/^#\/open\?u=/.test(location.hash) ? location.hash : note() || pairing() ? "#/open?l=" + encodeURIComponent(location.hash) : "");
  const home = (who) => (who ? /^#?\/?(who)?$/ : /^#?\/?$/).test(location.hash) || !!link();
  async function open(who = false, ask = false) {   // -> true when it's on its way there (ask: with Who's watching? open)
    if (!on() || stayHere() || !home(who)) return false;
    const lock = await api("/api/lock/state", { timeout: 4000 }).catch(() => null);
    if (lock?.locked || !home(who)) return false;
    // (a start that never reached its pages counts: after two, this device is back on today's page, its WebView
    // perhaps too old for it, rather than the app opening at a page that doesn't work, with no way back)
    const tries = Number(store(TRIES) || 0);
    if (tries >= 2) {
      for (const k of [KEY, PLAYER, TRIES]) store(k, null);
      setTimeout(() => toast(window.EncoreTVAndroid ? "The new look didn't open on this device, so the app is back on today's page. Account → App & updates → Try it to try again"
        : "The new look didn't open in this browser, so it's back on today's page. Account → App & updates → Open it first here to try again", 9000), 1500);
      return false;
    }
    store(TRIES, String(tries + 1));
    location.replace((ask ? "/next/?who=1" : "/next/") + link());
    return true;
  }
  return { on, open };
})();

// ------------------------------------------------------------ Who's watching? (server/devices.py)
// The profiles signed in on this device and their kids profiles; on a TV box, as the app starts, when there's more than
// one (the owner: "Don't show a profile screen unless there are more than 1 profile"). A TV locked to a kids profile
// starts in it instead, and goes back into it after 15 minutes away or 30 unused (nothing playing).
const Who = (() => {
  let dev = null, openAtStart = false, hiddenAt = 0, lastUse = Date.now();
  const B = () => window.EncoreTVAndroid;
  const deviceName = () => { try { return B()?.deviceName?.() || ""; } catch { return ""; } };
  const ss = (k, v) => { try { if (v === undefined) return sessionStorage.getItem(k); if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v); } catch { /* none here */ } return null; };
  const reload = () => { location.hash = "#/"; location.reload(); };
  async function startUp() {   // (the app starts, or is back after a while): -> true when it's reloading
    let r;
    try { r = await api("/api/tv/profiles/start", { method: "POST", body: { name: deviceName() }, timeout: 8000 }); } catch { return false; }
    if (r.switched) { reload(); return true; }
    dev = { profiles: r.profiles, locked: r.locked };
    return false;
  }
  async function boot(st) {
    dev = st.device || null;
    if (st.setup_needed) return false;
    const first = !ss("tv.run");
    ss("tv.run", "1");
    const said = ss("tv.say");
    if (said) { ss("tv.say", null); setTimeout(() => toast(said, 6000), 1500); }
    if (!first) return false;
    if (await startUp()) return true;
    openAtStart = tvMode && !dev?.locked && (dev?.profiles || 0) > 1;
    return false;
  }
  function after() { if (openAtStart) { openAtStart = false; open(); } }
  const asking = () => openAtStart;
  // (closed without switching, at the start: on to the new look when this device has it on)
  function settle() { close(); if (state.me) NewLook.open(true); }
  function close() { $("#who")?.remove(); BackWant.set("who", false); }
  // the app's Back on it (it asked for Back while open): from a PIN, back to the profiles; else Not now, when someone's
  // signed in (the UI audit: it asked, then did nothing with it)
  function back() {
    const root = $("#who");
    if (!root) return false;
    if (!root.querySelector(".who-pin")?.hidden) root.querySelector('[data-who="back"]')?.click();
    else if (state.me) settle();
    return true;
  }
  async function open() {
    let r;
    try { r = await api("/api/tv/profiles"); } catch (e) { toast(e.message); return; }
    dev = { ...(dev || {}), profiles: r.profiles.length, locked: r.locked };
    close();
    const tile = (p) => `<button type="button" class="who-tile${p.current ? " current" : ""}" data-who="${p.id}">
        <span class="who-face${p.kid ? " kid" : ""}">${esc(p.name.slice(0, 1).toUpperCase())}</span><span class="who-name">${esc(p.name)}</span>
        <span class="small muted">${[p.kid ? "Kids" : "", p.pin ? "PIN" : "", p.current ? "Now" : ""].filter(Boolean).join(" · ") || "&nbsp;"}</span></button>`;
    document.body.insertAdjacentHTML("beforeend", `<div class="who-cover nav-trap" id="who" role="dialog" aria-modal="true" aria-labelledby="who-h"><div class="who">
      <h1 id="who-h">Who's watching?</h1>
      <div class="who-list">${r.profiles.map(tile).join("")}${r.add ? `<button type="button" class="who-tile" data-who="add"><span class="who-face add">${svg("plus")}</span>
        <span class="who-name">Add a profile</span><span class="small muted">Sign in here</span></button>` : ""}</div>
      <div class="who-pin" hidden><h2 class="panel-h" id="who-pin-h"></h2><div id="who-pad"></div><div class="actions"><button type="button" class="btn ghost" data-who="back">Back</button></div></div>
      ${state.me ? '<div class="actions"><button type="button" class="btn ghost small" data-who="close">Not now</button></div>' : ""}</div></div>`);
    const root = $("#who");
    BackWant.set("who", true);
    const go = async (p, pin) => {
      try { await api("/api/tv/profiles/switch", { method: "POST", body: pin ? { id: p.id, pin } : { id: p.id } }); }
      catch (e) { return e.message === "wrong PIN" ? "Wrong PIN" : e.message; }
      close(); reload(); return "";
    };
    root.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-who]"); if (!b) return;
      const w = b.dataset.who;
      if (w === "close") return settle();
      if (w === "back") { root.querySelector(".who-pin").hidden = true; root.querySelector(".who-list").hidden = false; root.querySelector(".who-tile")?.focus(); return; }
      if (w === "add") {
        try { await api("/api/auth/logout", { method: "POST", body: { switch: true } }); } catch (er) { toast(er.message); return; }
        close(); location.reload(); return;
      }
      const p = r.profiles.find((x) => String(x.id) === w); if (!p) return;
      if (p.current) return settle();
      if (!p.pin) { const err = await go(p); if (err) toast(err); return; }
      root.querySelector(".who-list").hidden = true;
      const box = root.querySelector(".who-pin"); box.hidden = false;
      $("#who-pin-h").textContent = p.whose.length ? `${p.whose.join(" or ")}'s PIN for ${p.name}` : `A PIN for ${p.name}`;
      Kids.pad($("#who-pad"), (pin) => go(p, pin));
      $("#who-pad [data-k]")?.focus({ preventScroll: true });
    });
    root.addEventListener("keydown", (e) => {
      if ((e.key === "Escape" || e.key === "GoBack" || e.key === "BrowserBack") && state.me) { e.preventDefault(); e.stopPropagation(); settle(); }
    });
    (root.querySelector(".who-tile.current") || root.querySelector(".who-tile"))?.focus({ preventScroll: true });
  }
  // a TV locked to a kids profile, out of it for now (its adult's PIN): back into it after a while
  for (const ev of ["keydown", "pointerdown", "wheel"]) document.addEventListener(ev, () => { lastUse = Date.now(); }, { passive: true, capture: true });
  const idle = () => { let ms = Date.now() - lastUse; try { const n = B()?.idleMs?.(); if (typeof n === "number" && n >= 0) ms = Math.min(ms, n); } catch { /* older app */ } return ms; };
  const playing = () => { try { return !!Player.current && !Player.engine.paused; } catch { return false; } };
  const outOfLock = () => !!dev?.locked && state.me?.id !== dev.locked.id;
  document.addEventListener("visibilitychange", async () => {
    if (document.hidden) { hiddenAt = Date.now(); return; }
    const away = hiddenAt ? Date.now() - hiddenAt : 0;
    hiddenAt = 0;
    if (outOfLock() && away > 15 * 60e3) startUp();
    else if (away > 4 * 3600e3 && !(await startUp()) && tvMode && state.me && !dev?.locked && dev?.profiles > 1 && !playing()) open();
  });
  setInterval(() => { if (outOfLock() && idle() > 30 * 60e3 && !playing()) startUp(); }, 60e3);
  return {
    boot, after, asking, open, close, back, deviceName, again: startUp,
    known: () => (dev?.profiles || 0) > 0,
    locked: () => dev?.locked || null,
    say: (t) => ss("tv.say", t),   // (a toast after the reload)
    refresh: async () => { try { const r = await api("/api/tv/profiles"); dev = { ...(dev || {}), profiles: r.profiles.length, locked: r.locked }; } catch { /* next time */ } },
  };
})();
const BED_TIMES = ["18:30", "19:00", "19:30", "20:00", "20:30", "21:00", "21:30", "22:00", "22:30", "23:00"];
const bedLabel = (t) => { const [h, m] = t.split(":").map(Number); return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };

async function renderAccount(tok) {
  const me = state.me;
  if (kidMode()) return Kids.account();
  await Updates.load(true);
  if (stale(tok)) return;
  view.innerHTML = `<h1>Account</h1>
    ${Updates.panel()}
    <div class="panel"><h2 class="panel-h">Profile</h2><div><b>${esc(me.username)}</b>${me.is_admin ? ' <span class="muted small">(admin)</span>' : ""}</div>
      <div class="muted small">${me.youtube ? `Signed in to YouTube as ${esc(me.youtube.name || "")}` : "Not signed in to YouTube (optional: fewer \"are you a bot\" checks, age-restricted videos)."}</div>
      <p class="small">YouTube sign-in, password, profiles and server settings are shared with Encore's music app${tvMode ? " (its Account page, on your phone or computer)" : state.musicUrl ? `: <a href="${esc(state.musicUrl)}/#/account" target="_blank" rel="noopener">open them there</a>` : " (its Account page)"}.</p>
      <div class="actions">${me.is_admin ? `<a class="btn" href="#/admin">${svg("user")} Manage profiles &amp; server</a><a class="btn" href="#/admin/stats">${svg("server")} Server stats</a><a class="btn" href="#/admin/live">${svg("rec")} Live recording</a>` : ""}
      <button class="btn" id="acc-who">${svg("user")} Switch profile</button><button class="btn" id="acc-out">Sign out</button></div></div>
    ${SpeedTest.panel()}
    ${tvMode ? "" : linkPanel()}
    ${tvMode ? "" : passkeyPanel()}
    ${appLockPanel()}
    <div class="panel"><h2 class="panel-h">Layout on this device</h2>
      <label class="sb-row"><span>Layout</span><select id="acc-layout" aria-label="Layout">${Object.entries(Layout.NAMES).map(([k, n]) =>
        `<option value="${k}" ${Layout.chosen() === k ? "selected" : ""}>${esc(n)}${k === "auto" ? ` (now: ${esc(Layout.NAMES[Layout.current()] || "")})` : ""}</option>`).join("")}</select></label>
      ${document.body.dataset.layout === "tv" ? `<label class="sb-row"><span>Size<br><span class="muted small">Everything on the screen smaller or bigger (100%: as it's drawn). ← and → on the remote.</span></span>
        <span class="sb-range"><input type="range" class="sb-slider" id="acc-size" min="${Math.round(Layout.SIZE_MIN * 100)}" max="${Math.round(Layout.SIZE_MAX * 100)}" step="5" value="${Math.round(Layout.size() * 100)}" aria-label="Size">
        <output id="acc-size-v">${Math.round(Layout.size() * 100)}%</output></span></label>` : ""}
      ${tvMode ? "" : `<label class="sb-row"><span>Menus and clicks<br><span class="muted small">Computer: menus pop up where you click, Versions… opens wide, a click on Continue watching or an episode plays it, and a card you point at shows its ⋮. Phone: menus come up from the bottom. Automatic: a computer when there's a mouse or a trackpad.</span></span>
        <select id="acc-desk" aria-label="Menus and clicks">${Object.entries(Desk.NAMES).map(([k, n]) =>
          `<option value="${k}" ${Desk.chosen() === k ? "selected" : ""}>${esc(n)}${k === "auto" ? ` (now: ${Desk.mouse && document.body.dataset.layout !== "tv" ? "computer" : "phone"})` : ""}</option>`).join("")}</select></label>
        <label class="sb-row"><span>On a computer<br><span class="muted small">Where the tabs and the video you're browsing with go, when menus and clicks are a computer's and the window is wide (the Automatic, Desktop or Rows layout).</span></span>
        <select id="acc-deskstyle" aria-label="On a computer">${Object.entries(Desk.STYLES).map(([k, n]) =>
          `<option value="${k}" ${Desk.style() === k ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>`}
      ${document.body.dataset.layout === "tv" ? `<label class="sb-row"><span>Big preview at the top<br><span class="muted small">The card you're on, shown big at the top of the screen (its picture, name, description and how far you got), like a TV's home screen. The page scrolls below it.</span></span>
        <input type="checkbox" id="acc-fp" ${FocusPane.enabled() ? "checked" : ""}></label>` : ""}
      <label class="sb-row"><span>Movies &amp; shows in rows</span><select id="acc-cards" aria-label="Movies and shows in rows">${Object.entries(CardStyle.NAMES).map(([k, n]) =>
        `<option value="${k}" ${CardStyle.get() === k ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label></div>
    <div class="panel"><h2 class="panel-h">Appearance</h2><p class="muted small" style="margin-top:0">Encore's themes, on this device.</p><div id="appearance"></div></div>
    ${Caps.hdrCapable() ? `<div class="panel"><h2 class="panel-h">Picture</h2>
      <label class="sb-row"><span>HDR<br><span class="muted small">HDR10 versions of videos that have one: this screen and the app's decoder take them. Turn off if HDR looks dim or washed out. From the next video.</span></span>
      <input type="checkbox" id="acc-hdr" ${Caps.hdrOn() ? "checked" : ""}></label></div>` : ""}
    ${!window.EncoreTVAndroid ? `<div class="panel"><h2 class="panel-h">Player</h2><label class="sb-row"><span>Player controls<br><span class="muted small">Big: the title, buttons and time next to the bar (like SmartTube), in full screen. Standard: the usual bar; More (⋮) has every option.</span></span>
      <select id="acc-ctl-web" aria-label="Player controls">${[["standard", "Standard"], ["big", "Big, near the bar"]].map(([k, n]) =>
        `<option value="${k}" ${store.get("tv.ctlStyle", "standard") === k ? "selected" : ""}>${n}</option>`).join("")}</select></label></div>` : ""}
    ${window.EncoreTVAndroid?.setControlsStyle ? `<div class="panel"><h2 class="panel-h">Player</h2><label class="sb-row"><span>Player controls<br><span class="muted small">Big: the title, buttons and time next to the bar at the bottom (like SmartTube), while the video fills the screen.</span></span>
      <select id="acc-ctl" aria-label="Player controls">${[["standard", "Standard"], ["big", "Big, near the bar"]].map(([k, n]) =>
        `<option value="${k}" ${window.EncoreTVAndroid.controlsStyle() === k ? "selected" : ""}>${n}</option>`).join("")}</select></label></div>` : ""}
    ${window.EncoreTVAndroid?.setControlsDim ? `<div class="panel"><label class="sb-row"><span>Darken the video under the player's controls</span>
      <select id="acc-dim" aria-label="Darken the video under the player's controls">${[["off", "Not at all"], ["light", "A little"], ["normal", "More (easier to read)"]].map(([k, n]) =>
        `<option value="${k}" ${window.EncoreTVAndroid.controlsDim() === k ? "selected" : ""}>${n}</option>`).join("")}</select></label></div>` : ""}
    ${window.EncoreTVAndroid?.frameRate?.() ? `<div class="panel"><label class="sb-row"><span>Match the TV's frame rate<br><span class="muted small">A film at 24 frames a second
      plays at 24 Hz instead of juddering at 60 (the TV may go black for a second or two as it switches; playback waits)</span></span>
      <select id="acc-fps" aria-label="Match the TV's frame rate">${[["all", "Everything (YouTube too)"], ["movies", "Movies & shows only"], ["off", "Off"]].map(([k, n]) =>
        `<option value="${k}" ${window.EncoreTVAndroid.frameRate() === k ? "selected" : ""}>${n}</option>`).join("")}</select></label></div>` : ""}
    ${window.EncoreTVAndroid?.pauseWhenTvOff && tvMode ? `<div class="panel"><label class="sb-row"><span>Pause when the TV is switched off</span>
      <input type="checkbox" id="acc-tvoff" ${window.EncoreTVAndroid.pauseWhenTvOff() ? "checked" : ""}></label></div>` : ""}
    <div class="panel"><h2 class="panel-h">Sound</h2><label class="sb-row"><span>Sound for videos, movies and shows<br><span class="muted small">Where you haven't picked one for a show or movie (the player's Sound button): even volume, clearer voices, or quiet at night. In the app, a Sound choice decodes Dolby and DTS sound on this device (no passthrough to a receiver while it's on).</span></span>
      <select id="acc-sound" aria-label="Sound for videos, movies and shows">${["off", "even", "dialogue", "night"].map((k) =>
        `<option value="${k}" ${(state.me.settings?.tv_sound || "off") === k ? "selected" : ""}>${Sound.NAMES[k]}</option>`).join("")}</select></label></div>
    <div class="panel"><h2 class="panel-h">Shows</h2><label class="sb-row"><span>Next episode after<br><span class="muted small">How long Up next counts down at the credits before the next episode plays by itself (it waits for the countdown even when the episode ends first). Wait for me: only when you press Play now.</span></span>
      <select id="acc-nextwait" aria-label="Next episode after">${UpNext.WAITS.map((w) =>
        `<option value="${w}" ${UpNext.episodeWait() === w ? "selected" : ""}>${w === 0 ? "Wait for me" : w === 60 ? "1 minute" : `${w} seconds`}</option>`).join("")}</select></label></div>
    <div class="panel"><h2 class="panel-h">Play from your phone</h2>
      <p class="muted small">Phones signed in to this profile can send videos to this device while Encore TV is open on it (Cast button on a video).</p>
      <label class="sb-row"><span>Use this device as a screen</span><input type="checkbox" id="acc-screen" ${Screen.enabled() ? "checked" : ""}></label>
      <label class="sb-row"><span>Its name</span><input id="acc-screen-name" class="field" style="max-width:240px" value="${esc(Screen.name())}" maxlength="60"></label>
      ${!kidMode() ? `<div id="pair-panel"></div>${!tvMode ? `<p><a class="btn small" href="#/pair" id="acc-pair-tv">${svg("phone")} Pair with another profile's TV</a></p>` : ""}` : ""}</div>
    ${window.EncoreTVAndroid?.typeNotifyOn && !tvMode ? `<div class="panel"><h2 class="panel-h">Type on your TV</h2>
      <p class="muted small">While this phone controls your TV, the remote has a box that types onto the TV, letter by letter. When the TV opens a text box (a search, say) and the remote isn't in front, a notification lets you type into it.</p>
      <label class="sb-row"><span>Be a keyboard for the TV (the notification)</span><input type="checkbox" id="acc-typing" ${window.EncoreTVAndroid.typeNotifyOn() ? "checked" : ""}></label></div>` : ""}
    <div class="panel"><h2 class="panel-h">Alerts</h2>
      <p class="muted small">New episodes of shows you follow, anime you're watching, and new videos from channels you put a bell on (on a
        channel's page) show under the bell at the top, and so do Live TV programmes you asked to be reminded of, as they start. ${window.EncoreTVAndroid?.alertsOn && !tvMode ? "This phone tells you about them too" : "The Encore TV app on your phone tells you about them too"}: new things about once an hour, never between 10 pm and 8 am; a programme at its start.</p>
      ${window.EncoreTVAndroid?.alertsOn && !tvMode ? `<label class="sb-row"><span>Tell me on this phone</span><input type="checkbox" id="acc-alerts" ${window.EncoreTVAndroid.alertsOn() ? "checked" : ""}></label>` : ""}
      <p><a class="btn small" href="#/alerts">${svg("bell")} New for you</a></p></div>
    ${CC.panel()}
    ${sponsorPanel()}
    ${Features.has("tv_addons") ? '<div class="panel" id="addon-panel"></div>' : ""}
    <div class="panel" id="pin-panel"></div>
    <div class="panel" id="kids-panel"></div>
    ${Features.has("tv_addons") ? '<div class="panel" id="shows-panel"></div>' : ""}
    ${Features.has("tv_anime") ? '<div class="panel" id="anime-panel"></div>' : ""}
    <p class="muted small">Encore TV ${APP_VERSION}</p>`;
  Updates.wire(() => route());
  if ($("#addon-panel")) addonPanel($("#addon-panel"));
  if ($("#anime-panel")) animePanel($("#anime-panel"));
  if ($("#shows-panel")) showsPanel($("#shows-panel"));
  if ($("#pin-panel")) PinLock.panel($("#pin-panel"), toast);
  if ($("#kids-panel")) Kids.panel($("#kids-panel"));
  wireLink();
  CC.wire();
  renderAppearance($("#appearance"));
  wirePasskeys();
  wireAppLock();
  $("#acc-out").onclick = signOut;
  $("#acc-who").onclick = () => Who.open();
  SpeedTest.wire();
  $("#acc-layout").onchange = (e) => { Layout.set(e.target.value); drawAvatar(); route(); };
  $("#acc-size")?.addEventListener("input", (e) => {   // (at once, as it moves: the slider stays where the remote is)
    Layout.setSize(+e.target.value / 100);
    $("#acc-size-v").textContent = `${Math.round(Layout.size() * 100)}%`;
    if (document.activeElement === e.target) e.target.scrollIntoView({ block: "nearest" });
  });
  $("#acc-desk")?.addEventListener("change", (e) => { Desk.set(e.target.value); toast(Desk.on ? "Menus and clicks: as on a computer" : "Menus and clicks: as on a phone"); });
  $("#acc-deskstyle")?.addEventListener("change", (e) => { Desk.setStyle(e.target.value); toast(e.target.value === "side" ? "A sidebar, and the video along the bottom" : "Tabs at the top, and the video in a corner"); });
  $("#acc-cards").onchange = (e) => { CardStyle.set(e.target.value); toast("Saved on this device"); };
  $("#acc-fp")?.addEventListener("change", (e) => { FocusPane.set(e.target.checked); toast(e.target.checked ? "Big preview at the top: on" : "Big preview at the top: off"); });
  $("#acc-typing")?.addEventListener("change", (e) => { try { window.EncoreTVAndroid.setTypeNotify(e.target.checked); } catch { /* older app */ } toast(e.target.checked ? "This phone offers to type when your TV opens a text box" : "No typing notifications on this phone"); });
  $("#acc-alerts")?.addEventListener("change", (e) => { window.EncoreTVAndroid.setAlerts(e.target.checked); toast(e.target.checked ? "This phone will tell you about new episodes and videos" : "No alerts on this phone"); });
  $("#acc-screen").onchange = (e) => { Screen.setEnabled(e.target.checked); toast(e.target.checked ? "Phones can play on this device now" : "Phones can't play on this device"); if ($("#pair-panel")) pairPanel($("#pair-panel")); };
  if ($("#pair-panel")) pairPanel($("#pair-panel"));
  $("#acc-screen-name").onchange = (e) => { if (e.target.value.trim()) { Screen.setName(e.target.value.trim()); toast("Renamed"); } };
  $("#acc-ctl-web")?.addEventListener("change", (e) => { store.set("tv.ctlStyle", e.target.value); Controls.drawBig(); toast("Saved on this device"); });
  $("#acc-ctl")?.addEventListener("change", (e) => { window.EncoreTVAndroid.setControlsStyle(e.target.value); DeviceSettings.soon(); toast("Saved"); });
  $("#acc-dim")?.addEventListener("change", (e) => { window.EncoreTVAndroid.setControlsDim(e.target.value); DeviceSettings.soon(); toast("Saved"); });
  $("#acc-fps")?.addEventListener("change", (e) => { window.EncoreTVAndroid.setFrameRate(e.target.value); DeviceSettings.soon(); toast("Saved on this TV"); });
  $("#acc-nextwait").addEventListener("change", async (e) => {
    try { state.me = await api("/api/me/settings", { method: "POST", body: { tv_next_wait: Number(e.target.value) } }); toast("Saved"); }
    catch (er) { toast(er.message); }
  });
  $("#acc-sound").addEventListener("change", async (e) => {
    try {
      state.me = await api("/api/me/settings", { method: "POST", body: { tv_sound: e.target.value } }); toast("Saved");
      const it = Player.current;   // (playing something with no Sound of its own: it changes now)
      if (it && !(it.type === "addon" ? Titles.picks(it).sound : store.get(ukey("sound:yt"), null))) Sound.apply(it, Sound.forItem(it));
    } catch (er) { toast(er.message); }
  });
  $("#acc-tvoff")?.addEventListener("change", (e) => { window.EncoreTVAndroid.setPauseWhenTvOff(e.target.checked); DeviceSettings.soon(); });
  $("#acc-hdr")?.addEventListener("change", (e) => { Caps.setHdr(e.target.checked); toast(e.target.checked ? "HDR on (from the next video)" : "HDR off (from the next video)"); });
  view.querySelectorAll("[data-sb]").forEach((el) => el.addEventListener("change", async () => {
    const sb = { ...SB_DEFAULTS, ...(state.me.settings?.sponsorblock || {}) };
    sb[el.dataset.sb] = el.type === "checkbox" ? el.checked : el.value;
    try { state.me = await api("/api/me/settings", { method: "POST", body: { sponsorblock: sb } }); toast("Saved (from the next video)"); }
    catch (e) { toast(e.message); }
  }));
  if (stale(tok)) return;
}

// Account → Movies & shows: this profile's own addon (its AIOStreams install link) and how its versions play
async function addonPanel(el) {
  let st;
  try { st = await api("/api/tv/addon"); } catch (e) { el.innerHTML = `<h2 class="panel-h">Movies &amp; shows</h2><p class="muted small">${esc(e.message)}</p>`; return; }
  const links = st.links || [];   // (several own links, the owner's call 2026-12-11: in the profile's order)
  el.innerHTML = `<h2 class="panel-h">Movies &amp; shows</h2>
    <p class="muted small" style="margin-top:0">From your own Stremio addons, such as your AIOStreams: paste an install link (Save &amp; Install → Direct Manifest URL, ending in /manifest.json). Each profile has its own. A link holds your configuration's password: it stays on your server and isn't shown again.</p>
    ${links.length ? `<div id="addon-links">${links.map((x, i) => `<div class="sb-row addon-link" data-link="${x.id}"><span><b>${esc(x.name)}</b> <span class="muted small">${esc(x.host)}${x.version ? ` · ${esc(x.version)}` : ""} · ${x.catalogs} catalog${x.catalogs === 1 ? "" : "s"}</span></span>
      ${st.locked ? "" : `<span class="link-acts">${links.length > 1 ? `<button class="btn small" data-lact="up" ${i ? "" : "disabled"} aria-label="Move ${esc(x.name)} up">↑</button><button class="btn small" data-lact="down" ${i < links.length - 1 ? "" : "disabled"} aria-label="Move ${esc(x.name)} down">↓</button>` : ""}<button class="btn small" data-lact="remove"${i ? "" : ' id="addon-remove"'}>Remove</button></span>`}</div>`).join("")}</div>
      <p class="muted small" id="addon-reload-row">Changed your addon's settings? <button class="btn small" id="addon-reload">Reload</button> reads ${links.length > 1 ? "them" : "it"} again: new rows and versions, no need to paste the link.</p>
      ${links.length > 1 ? '<p class="muted small" id="addon-order">Home shows all their rows, in this order, and Versions… lists every one\'s versions (the same file once).</p>' : ""}` : ""}
    ${st.locked ? `<p class="note" id="addon-locked">Your admin manages this profile's addons${st.configured ? "" : ": ask them to add one"}.</p>` : `<form class="row-form" id="addon-form" autocomplete="off">
      <input class="field" name="url" type="url" inputmode="url" placeholder="${st.configured ? "Paste another addon's link to add it" : "https://…/manifest.json"}" required>
      <button class="btn accent">Add</button></form>`}
    <div class="err" id="addon-err" role="alert"></div>
    ${st.configured ? '<p class="muted small" id="addon-playback">Versions play through your server: your debrid service and your addon only see its address.</p>' : ""}
    ${st.extras?.length ? `<div id="addon-extras"><h3>More addons</h3>
      <p class="muted small">Added on this server for everyone. ${st.kid ? "An adult switches them on for this profile." : st.locked ? "Your admin switches them on for this profile." : "Switch on the ones you want: their rows, versions and subtitles join your own addon's."}</p>
      ${st.extras.map((x) => `<label class="sb-row"><span><b>${esc(x.name)}</b>${x.brings ? ` <span class="muted small">· ${esc(x.brings)}</span>` : ""}</span>
        <input type="checkbox" data-extra="${x.id}" aria-label="${esc(x.name)}" ${x.on ? "checked" : ""} ${st.locked || st.kid ? "disabled" : ""}></label>`).join("")}</div>` : ""}
    <div id="addon-services"></div><div id="addon-trakt"></div><div id="addon-debrid"></div>`;
  myServicesPanel($("#addon-services"));
  traktPanel($("#addon-trakt"));
  if (st.configured) debridPanel($("#addon-debrid"));
  if ($("#addon-form")) $("#addon-form").onsubmit = async (e) => {
    e.preventDefault();
    const url = new FormData(e.target).get("url").trim();
    if (!url) return;
    $("#addon-err").textContent = "";
    e.target.querySelector("button").disabled = true;
    try { const r = await api("/api/tv/addon", { method: "POST", body: { url, add: true }, timeout: 45000 }); toast(`Added ${r.links?.at(-1)?.name || r.name}`); addonPanel(el); }
    catch (er) { $("#addon-err").textContent = er.message; e.target.querySelector("button").disabled = false; }
  };
  const reload = $("#addon-reload");
  if (reload) reload.onclick = async () => {   // (every own link's manifest read again, and its kept answers dropped: tv.api_tv_addon_reload)
    reload.disabled = true; reload.textContent = "Reloading…";
    try {
      const r = await api("/api/tv/addon/reload", { method: "POST", timeout: 60000 });
      const bad = (r.reloaded || []).filter((x) => x.error);
      toast(bad.length ? `Couldn't reload ${bad.map((x) => `${x.name}: ${x.error}`).join("; ")}` : `Reloaded ${(r.reloaded || []).map((x) => x.name).join(", ")}`);
      addonPanel(el);
    } catch (er) { toast(er.message); reload.disabled = false; reload.textContent = "Reload"; }
  };
  el.querySelectorAll("[data-extra]").forEach((box) => box.addEventListener("change", async () => {
    box.disabled = true;
    try { await api(`/api/tv/addon/extra/${box.dataset.extra}`, { method: "POST", body: { on: box.checked } }); toast(box.checked ? "On" : "Off"); }
    catch (er) { box.checked = !box.checked; toast(er.message); }
    box.disabled = false;
  }));
  el.querySelectorAll("[data-lact]").forEach((b) => b.addEventListener("click", async () => {
    const row = b.closest("[data-link]"), id = row.dataset.link, name = row.querySelector("b").textContent, act = b.dataset.lact;
    if (act === "remove" && !confirm(`Remove ${name} from your profile? Where you stopped in its movies and shows is kept.`)) return;
    try {
      await api(`/api/tv/addon/links/${id}`, act === "remove" ? { method: "DELETE" } : { method: "POST", body: { move: act === "up" ? -1 : 1 } });
      toast(act === "remove" ? "Removed" : "Moved"); addonPanel(el);
    } catch (er) { toast(er.message); }
  }));
}

// Account → Movies & shows → Real-Debrid: this profile's own API key, so a version Real-Debrid doesn't have yet is got
// ready from Versions… (server/debrid.py; the owner's pick, 2026-11-04: straight on Real-Debrid, not through the addon's
// link). The key stays on the server: this page never sees it again.
async function debridPanel(el) {
  if (!el) return;
  let d;
  try { d = await api("/api/tv/debrid"); } catch { if (el.isConnected) el.innerHTML = ""; return; }
  if (!el.isConnected) return;
  const ready = d.jobs.filter((j) => j.ready).length;
  el.innerHTML = d.connected
    ? `<div class="sb-row"><span>Real-Debrid<br><span class="muted small">Connected as ${esc(d.username)}${d.premium_days != null ? ` · premium for ${d.premium_days} more day${d.premium_days === 1 ? "" : "s"}` : ""}:
        a Not Ready version in Versions… can be got ready (a season pack: the whole season), what's on your account plays straight from there, and
        Encore tells you when something's done.${d.jobs.length ? ` ${ready} of ${d.jobs.length} asked for lately ${ready === 1 ? "is" : "are"} ready.` : ""}</span></span>
        <span><a class="btn small" href="#/debrid">Your Real-Debrid…</a> <button class="btn small" id="rd-off">Remove</button></span></div>`
    : `<div class="sb-row"><span>Real-Debrid<br><span class="muted small">Optional: with your API key (real-debrid.com/apitoken), Encore gets a Not Ready version
        ready on Real-Debrid without its "not cached yet" clip, and tells you when it's done. Your addon's format has to say each
        version's torrent: in AIOStreams, add {stream.infoHash} to its description.</span></span></div>
      <form class="row-form" id="rd-form" autocomplete="off"><input class="field" name="key" type="password" placeholder="Your Real-Debrid API key"
        autocomplete="off" required><button class="btn">Add</button></form><div class="err" id="rd-err" role="alert"></div>`;
  el.querySelector("#rd-off")?.addEventListener("click", async () => {
    if (!confirm("Remove your Real-Debrid key from this profile?")) return;
    try { await api("/api/tv/debrid", { method: "DELETE" }); toast("Real-Debrid key removed"); debridPanel(el); } catch (e) { toast(e.message); }
  });
  const f = el.querySelector("#rd-form");
  if (f) f.onsubmit = async (e) => {
    e.preventDefault();
    const key = new FormData(f).get("key").trim();
    if (!key) return;
    $("#rd-err").textContent = "";
    f.querySelector("button").disabled = true;
    try { const r = await api("/api/tv/debrid", { method: "POST", body: { key }, timeout: 30000 }); toast(`Real-Debrid connected (${r.username})`); debridPanel(el); }
    catch (er) { $("#rd-err").textContent = er.message; f.querySelector("button").disabled = false; }
  };
}

// Account → Movies & shows → My streaming services: Discover's "My services" (and nothing else: no account needed)
async function myServicesPanel(el) {
  if (!el) return;   // (the Account page was left before its panels were drawn)
  let o;
  try { o = await api("/api/tv/addon/services"); } catch { if (el.isConnected) el.innerHTML = ""; return; }
  if (!el.isConnected) return;
  const mine = new Set(state.me.settings?.tv_services || []);
  el.innerHTML = `<div class="sb-row"><span>My streaming services<br><span class="muted small">They come first under "Watch on" (an anime's page, and when your addon finds nothing)${o.tmdb ? `, and Discover's "My services" picks them (${esc(o.region)})` : ""}.</span></span></div>
    <div class="chips wrap" id="svc-mine">${o.services.slice(0, 30).map((x) => `<button class="chip svc ${mine.has(x.id) ? "active" : ""}" data-svc="${x.id}" aria-pressed="${mine.has(x.id)}">
      ${x.logo ? `<img src="${img(x.logo, 60)}" alt="">` : ""}${esc(x.name)}</button>`).join("")}</div>`;
  el.querySelector("#svc-mine").onclick = async (e) => {
    const b = e.target.closest("[data-svc]"); if (!b) return;
    const id = +b.dataset.svc;
    mine.has(id) ? mine.delete(id) : mine.add(id);
    b.classList.toggle("active", mine.has(id)); b.setAttribute("aria-pressed", String(mine.has(id)));
    try { state.me = await api("/api/me/settings", { method: "POST", body: { tv_services: [...mine] } }); } catch (er) { toast(er.message); }
  };
}

// Account → Movies & shows → Trakt: connect with a code (enter it on a phone at trakt.tv/activate), so For you uses your Trakt
// history and picks, and what you finish here goes to Trakt
async function traktPanel(el) {
  if (!el) return;   // (likewise)
  let t;
  try { t = await api("/api/tv/trakt"); } catch { if (el.isConnected) el.innerHTML = ""; return; }
  if (!el.isConnected) return;
  if (!t.available) { el.innerHTML = ""; return; }
  el.innerHTML = t.connected
    ? `<div class="sb-row"><span>Trakt<br><span class="muted small">Connected${t.username ? ` as ${esc(t.username)}` : ""}: everything you watched there counts here (and its anime move your Anime list), Trakt sees what's playing and keeps your place for any app, what you finish here goes to it, and after a movie or a show's last episode you can rate it.</span></span>
        <button class="btn small" id="trakt-off">Disconnect</button></div>`
    : `<div class="sb-row"><span>Trakt<br><span class="muted small">Optional: For you also uses what you watched elsewhere, and Trakt keeps track of what you finish here.</span></span>
        <button class="btn small" id="trakt-on">Connect</button></div><div id="trakt-code"></div>`;
  el.querySelector("#trakt-off")?.addEventListener("click", async () => { try { await api("/api/tv/trakt", { method: "DELETE" }); toast("Trakt disconnected"); traktPanel(el); } catch (e) { toast(e.message); } });
  el.querySelector("#trakt-on")?.addEventListener("click", async (e) => {
    e.target.disabled = true;
    let d;
    try { d = await api("/api/tv/trakt", { method: "POST", body: { start: true } }); } catch (er) { toast(er.message); e.target.disabled = false; return; }
    if (!el.isConnected) return;
    el.querySelector("#trakt-code").innerHTML = `<p>On a phone or computer, open <b>${esc(d.verification_url.replace("https://", ""))}</b> and enter:</p><div class="code-big">${esc(d.user_code)}</div>`;
    const until = Date.now() + d.expires_in * 1000;
    // asks every few seconds until it's approved. A phone that went off to trakt.tv (the same phone) can lose an ask
    // while this page is in the background: that's not the end, it asks again (and at once, when the page is back)
    let timer = null, busy = false, over = false;
    const stop = () => { over = true; clearTimeout(timer); document.removeEventListener("visibilitychange", back); };
    const poll = async () => {
      clearTimeout(timer);
      if (over || busy) return;
      if (!el.isConnected) return stop();
      if (Date.now() > until) { stop(); el.querySelector("#trakt-code").innerHTML = '<p class="muted small">The code ran out. Connect again for a new one.</p>'; e.target.disabled = false; return; }
      busy = true;
      try {
        const r = await api("/api/tv/trakt", { method: "POST", body: { poll: true } });
        if (r.connected) { stop(); toast(`Trakt connected${r.username ? ` (${r.username})` : ""}`); return traktPanel(el); }
        el.querySelector("#trakt-wait")?.remove();
      } catch (er) {
        if (Net.ok()) { stop(); el.querySelector("#trakt-code").innerHTML = `<p class="err">${esc(er.message)}</p>`; e.target.disabled = false; return; }
        if (!el.querySelector("#trakt-wait")) el.querySelector("#trakt-code").insertAdjacentHTML("beforeend", '<p class="muted small" id="trakt-wait">Waiting to reach your server again…</p>');
      } finally { busy = false; }
      if (!over) timer = setTimeout(poll, d.interval * 1000);
    };
    const back = () => { if (document.visibilityState === "visible") poll(); };
    document.addEventListener("visibilitychange", back);
    timer = setTimeout(poll, d.interval * 1000);
  });
}

// Account → Appearance: Encore's themes (web-shared/theme.js), or three colours of your own.
// (Like web/app.js's. On a TV remote only the themes: colour pickers need a pointer.)
function renderAppearance(el) {
  if (!el || !window.Theme) return;
  const cur = Theme.load();
  const swatch = (t) => `<span class="swatch"><i style="background:${esc(t.bg)}"></i><i style="background:${esc(t.accent)}"></i><i style="background:${esc(t.accent2)}"></i></span>`;
  const isPreset = (t) => Theme.PRESETS.find((p) => p.bg === t.bg && p.accent === t.accent && p.accent2 === t.accent2);
  const active = isPreset(cur)?.id || "custom";
  el.innerHTML = `
    <div class="theme-grid">
      ${Theme.PRESETS.map((t) => `<button class="theme-opt ${active === t.id ? "active" : ""}" data-theme="${esc(t.id)}" aria-pressed="${active === t.id}">${swatch(t)}<span>${esc(t.name)}</span></button>`).join("")}
      ${tvMode && active !== "custom" ? "" : `<button class="theme-opt ${active === "custom" ? "active" : ""}" data-theme="custom" aria-pressed="${active === "custom"}">${swatch(cur)}<span>Custom</span></button>`}
    </div>
    ${tvMode ? "" : `<div class="color-row">
      <label>Background <input type="color" id="c-bg" value="${esc(cur.bg)}"></label>
      <label>Accent <input type="color" id="c-accent" value="${esc(cur.accent)}"></label>
      <label>Secondary <input type="color" id="c-accent2" value="${esc(cur.accent2)}"></label>
      <button class="btn small" id="c-reset">Reset</button>
    </div>`}`;
  el.querySelector(".theme-grid").onclick = (e) => {
    const b = e.target.closest("[data-theme]"); if (!b) return;
    if (b.dataset.theme === "custom") { $("#c-bg")?.click(); return; }
    Theme.save({ ...Theme.PRESETS.find((p) => p.id === b.dataset.theme) });
    renderAppearance(el);
    el.querySelector(`[data-theme="${CSS.escape(b.dataset.theme)}"]`)?.focus({ preventScroll: true });   // (the remote stays where it was)
  };
  if (tvMode) return;
  const live = () => {
    const t = { id: "custom", name: "Custom", bg: $("#c-bg").value, accent: $("#c-accent").value, accent2: $("#c-accent2").value };
    Theme.save(t);
    el.querySelectorAll(".theme-opt").forEach((o) => o.classList.toggle("active", o.dataset.theme === (isPreset(t)?.id || "custom")));
  };
  for (const id of ["c-bg", "c-accent", "c-accent2"]) $("#" + id).addEventListener("input", live);
  $("#c-reset").onclick = () => { Theme.save({ ...Theme.PRESETS[0] }); renderAppearance(el); };
}

// ------------------------------------------------------- TV remote (D-pad)
// On TV boxes there's no pointer: the arrow keys move between things on screen, picking the
// nearest one in that direction, and OK (Enter) opens it.
// ------------------------------------------------------------ the 10-foot layout: settings as rows of cards
// Account, Profiles & server and Server stats show, on a TV, rows of big cards (one row per topic, one card per setting)
// instead of their forms. The cards are made from the page's own controls, which stay underneath (unseen) and do the
// work: OK on a card with choices opens them as big buttons (the page's list gets the choice); on a switch flips it; on
// a text box asks for the text; on a button presses it. A topic with nothing to change (Bandwidth, problems…) is a card
// that opens it full screen (Back closes it). The cards are made again whenever the page changes underneath.
// 10-foot: the page never scrolls sideways (focus can scroll a box that hides its overflow; a row of cards wider than
// the screen would slide the whole page, and its left would be cut off)
view.addEventListener("scroll", () => { if (view.scrollLeft && document.body.dataset.layout === "tv") view.scrollLeft = 0; }, { passive: true });
const TvCards = (() => {
  const CTRL = "select, input:not([type=hidden]), textarea, button, a.btn, a.chip, a[data-season]";
  const ROW = ".user-row, .sb-row, .set-row, .setting, .bw-row, .problem, .soon-row";
  const SRC = ".panel, .stats-tiles, .stat-row";
  const PAGES = ["/account", "/admin", "/admin/stats"];
  const ICONS = [[/profile|sign|passkey|lock|account/i, "user"], [/appear|theme|layout|picture|colour/i, "spark"], [/player|play|video/i, "play"],
    [/caption|subtitle/i, "cc"], [/movie|show|addon|trakt|discover|tmdb/i, "film"], [/anime|anilist/i, "spark"], [/phone|screen|cast/i, "cast"],
    [/connection|speed|bandwidth|health|server|stats|proxy/i, "server"], [/update|app/i, "download"], [/problem|error/i, "close"], [/now|watching/i, "play"],
    [/sponsor/i, "next"], [/feature/i, "spark"]];
  // a button that says only what it does ("Check now", "Save"): the card's title is what it's for (its row), the word is its action
  const VERB = /^(check( now)?|update( now| server)?|save|test|clear|reload|connect|disconnect|start again|refresh|export|read again|add|remove|sign out|change( server)?|show|open|reset|get the app|set up addon…|rename|reset password|delete|make admin|remove admin)$/i;
  let root = null, src = null, obs = null, timer = null, sheet = null, sheetHome = null, busy = false, opener = null;
  const on = () => document.body.dataset.layout === "tv" && !kidMode();   // (a kids profile's Account: its PIN pad as it is)
  const clean = (t) => String(t || "").replace(/\s+/g, " ").trim();
  // a row's own words, without its help line (what's after a <br> or a muted part) or its controls
  function lead(el) {
    if (!el) return "";
    const box = el.matches("label, .sb-row, .set-row, .setting") ? (el.querySelector(":scope > span") || el) : el;
    let out = "";
    for (const n of box.childNodes) {
      if (n.nodeType === 3) { out += n.textContent; continue; }
      if (n.nodeType !== 1) continue;
      if (n.nodeName === "BR" || n.classList.contains("muted") || n.classList.contains("small")) { if (clean(out)) break; continue; }
      if (n.matches(CTRL) || n.querySelector?.(CTRL)) continue;
      out += ` ${n.textContent} `;
    }
    return clean(out);
  }
  const help = (ctl) => clean(ctl.closest(ROW)?.querySelector(".muted.small, .muted, .set-msg")?.textContent).slice(0, 220);
  // a part's words, each bit apart ("Encore's name (music) · Its numbers…", not run together)
  function words(el) {
    const out = [], w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) { const t = clean(w.currentNode.textContent); if (t) out.push(t); }
    return out.join(" · ");
  }
  const shown = (el) => el.getClientRects().length > 0 && !el.closest("[hidden]");
  const icon = (t) => (ICONS.find(([re]) => re.test(t)) || [0, "more"])[1];
  // what a card shows: a small line above (whose: a profile's name), its title, what's set now, one line about it,
  // and for a button what pressing it does
  function describe(c) {
    const user = c.closest(".user-row"), eye = user ? clean(user.querySelector("b")?.textContent) : "";
    const kd = c.matches("select") ? "choice" : c.type === "checkbox" || c.type === "radio" ? "switch" : c.type === "range" ? "slider" : c.matches("input, textarea") ? "text" : "action";
    const row = c.closest(ROW);
    const d = { eye, kind: kd, title: "", value: "", faint: false, sub: "", act: "", swatch: "" };
    if (kd === "action") {
      const own = clean(c.getAttribute("aria-label") || c.textContent) || clean(c.title);
      const sw = c.querySelector(".swatch");
      if (sw) {   // a theme: its colours
        d.swatch = [...sw.children].map((i) => i.style.background).filter(Boolean);
        d.title = own; d.value = c.getAttribute("aria-pressed") === "true" || c.classList.contains("active") ? "In use" : ""; d.act = d.value ? "" : "Use";
        return d;
      }
      const ctx = row && !user ? lead(row) : "";
      if (VERB.test(own) && ctx && !ctx.includes(own)) { d.title = ctx; d.act = own; d.sub = help(c); }
      else if (VERB.test(own) && !user) {   // a form's own button (Save, Test): the form's message says how it went
        d.title = { save: "Save changes", test: "Test it", clear: "Clear it" }[own.toLowerCase()] || own;
        d.act = own; d.sub = clean(c.closest("form, .panel")?.querySelector(".set-msg")?.textContent);
      } else { d.title = own; d.act = c.matches("a[href]") ? "Open" : ""; }
      const pressed = c.getAttribute("aria-pressed");
      if (pressed === "true" || (c.classList.contains("active") && c.matches(".chip"))) d.value = "✓ On";
      return d;
    }
    const lab = (c.id && document.querySelector(`label[for="${CSS.escape(c.id)}"]`)) || c.closest("label") || row;
    d.title = lead(lab) || clean(c.getAttribute("aria-label")) || clean(c.placeholder) || clean(c.name) || "Setting";
    // its help line (in a profile's row: its own label's, not the row's "(you)")
    d.sub = user ? clean(c.closest("label")?.querySelector(".muted")?.textContent) : help(c);
    const ph = clean(c.placeholder);
    if (kd === "choice") {
      d.value = clean(c.selectedOptions[0]?.textContent) || "–";
      const others = [...c.options].filter((o) => !o.selected && !o.disabled).map((o) => clean(o.textContent));
      if (!d.sub && others.length) d.sub = `Also: ${others.slice(0, 4).join(", ")}${others.length > 4 ? "…" : ""}`;   // (what else it can be)
    } else if (kd === "switch") d.value = c.checked ? "On" : "Off";
    else if (kd === "slider") d.value = clean(c.closest(".sb-range")?.querySelector("output")?.textContent) || clean(c.value);   // (what it says it's at: "85%")
    else if (c.type === "password") { d.value = c.value ? "••••••" : ph && ph !== d.title ? ph : "Not set"; d.faint = !c.value; }
    else { d.value = clean(c.value) || (ph && ph !== d.title ? ph : "Not set"); d.faint = !clean(c.value); }
    if (d.sub === d.title) d.sub = "";
    return d;
  }
  const badge = (d, c) => d.kind === "switch" ? `<span class="tvc-sw ${c.checked ? "on" : ""}" aria-hidden="true"></span>`
    : d.kind === "choice" ? svg("more") : d.kind === "text" ? `<span class="tvc-pen">Edit</span>` : d.kind === "slider" ? `<span class="tvc-pen">Change</span>` : "";
  function cardHtml(d, c) {
    return `${d.swatch.length ? `<span class="tvc-swatch">${d.swatch.map((x) => `<i style="background:${esc(x)}"></i>`).join("")}</span>` : ""}
      <span class="tvc-top"><span class="tvc-eye">${esc(d.eye)}</span>${badge(d, c)}</span>
      <span class="tvc-t">${esc(d.title)}</span>
      ${d.value ? `<span class="tvc-v${d.faint ? " faint" : ""}">${esc(d.value)}</span>` : ""}
      ${d.sub ? `<span class="tvc-sub">${esc(d.sub)}</span>` : ""}
      ${d.act ? `<span class="tvc-act">${esc(d.act)} ›</span>` : ""}`;
  }
  // the page's topics, in order: each panel (the innermost), and the loose controls under a heading
  function topics() {
    const out = [], byKey = new Map();
    let heading = clean(src.querySelector("h1")?.textContent) || "Settings", fresh = true;
    const own = (box) => clean(box.querySelector("h2, h3, .panel-h")?.textContent);
    const add = (key, title, box) => {
      let t = byKey.get(key);
      if (t) return t;
      // a panel without a heading of its own, right after another panel, goes with it (Player's other settings)
      if (box && !own(box) && out.length && !fresh) { byKey.set(key, out[out.length - 1]); return out[out.length - 1]; }
      t = { key, title, box, ctls: [], intro: box ? clean(box.querySelector(":scope > p.muted, :scope > .muted.small")?.textContent).slice(0, 160) : "" };
      byKey.set(key, t); out.push(t); fresh = false;
      return t;
    };
    for (const el of $$(`h1, h2, h3, ${SRC}, ${CTRL}`, src)) {
      if (el.closest(".tvc-root")) continue;
      if (el.matches("h1, h2")) { if (!el.closest(SRC)) { heading = clean(el.textContent); fresh = true; } continue; }
      if (el.matches("h3")) continue;
      if (el.matches(SRC)) {
        if (el.querySelector(SRC) || !clean(el.textContent) && !el.querySelector(CTRL)) continue;   // (its own panels are the topics; one still loading)
        add(el, own(el) || heading, el);
        continue;
      }
      if (!shown(el) || el.disabled && !el.matches("button")) continue;
      const box = [...$$(SRC, src)].filter((p) => p.contains(el) && !p.querySelector(SRC))[0];
      add(box || `h:${heading}`, box ? own(box) || heading : heading, box || null).ctls.push(el);
    }
    return out;
  }
  // the rows, as plain data: what to draw and what each card does
  function plan() {
    const seen = new Map(), rows = [];
    for (const t of topics()) {
      const cards = [];
      const stats = t.box?.matches(".stats-tiles, .stat-row") ? $$(".stat", t.box) : [];
      for (const st of stats) {   // a number to look at
        const n = clean(st.querySelector(".stat-n, b")?.textContent), what = clean(st.querySelector(".muted")?.textContent);
        cards.push({ k: `${t.title}|${what}`, cls: "tvc-stat", html: `<span class="tvc-eye">${esc(what)}</span><span class="tvc-v big">${esc(n)}</span>`, label: `${what}: ${n}` });
      }
      for (const c of t.ctls) {
        const d = describe(c);
        let k = `${t.title}|${d.eye}|${d.title}|${d.act}`;
        seen.set(k, (seen.get(k) || 0) + 1);
        if (seen.get(k) > 1) k += `#${seen.get(k)}`;
        const dd = [...c.attributes].find((x) => x.name.startsWith("data-") && !["data-k", "data-tvlock"].includes(x.name));
        cards.push({ k, cls: `tvc-${d.kind}${d.swatch.length ? " tvc-theme" : ""}`, html: cardHtml(d, c), label: [d.eye, d.title, d.value && !d.faint ? d.value : "", d.act].filter(Boolean).join(" · "),
          ctl: c.id || c.name || (dd ? `${dd.name.slice(5)}:${dd.value}` : ""), act: () => act(c, d) });
      }
      // the whole topic, full screen: what isn't a setting (lists, numbers, notes); for a few settings and nothing else, not needed
      const extra = t.box ? clean(t.box.textContent).length - t.ctls.reduce((n, c) => { const d = describe(c); return n + d.title.length + d.sub.length + d.value.length + d.act.length; }, 0) - t.title.length : 0;
      if (t.box && !stats.length && (!t.ctls.length || extra > 160)) {
        const bits = words(t.box).split(" · ").filter((x) => x && x !== t.title);
        const n = t.ctls.length ? 0 : bits[0] && bits[0].length < 26 && bits[1] ? 2 : bits.length ? 1 : 0;
        const head = t.ctls.length ? `All of ${t.title}` : bits.slice(0, n).join(" · ") || t.title, rest = bits.slice(n).join(" · ").slice(0, 150);
        cards.push({ k: `${t.title}|(open)`, cls: "tvc-open", label: `${t.title}: open`, act: () => open(t.box, `${t.title}|(open)`),
          html: `<span class="tvc-top"><span class="tvc-eye">${t.ctls.length ? "Everything here" : ""}</span><span class="tvc-pen">Full screen</span></span>
            <span class="tvc-t">${esc(head)}</span>${rest ? `<span class="tvc-sub more">${esc(rest)}</span>` : ""}<span class="tvc-act">Open ›</span>` });
      }
      if (cards.length) rows.push({ title: t.title, intro: t.ctls.length ? t.intro : "", cards });
    }
    return rows;
  }
  // drawn once, then changed in place: the cards (and the one the remote is on) stay put while the page changes underneath
  function build() {
    if (!src?.isConnected || !root) return;
    const rows = plan();
    const was = document.activeElement?.closest?.(".tvc-card")?.dataset.k;
    const same = root.dataset.shape === rows.map((r) => `${r.title}:${r.cards.map((c) => c.k).join(",")}`).join("|");
    busy = true;
    if (same) {
      const els = $$(".tvc-card", root);
      rows.flatMap((r) => r.cards).forEach((c, i) => {
        const b = els[i];
        if (b._html !== c.html) { b.innerHTML = c.html; b._html = c.html; b.className = `tvc-card ${c.cls}`; }
        b.setAttribute("aria-label", c.label); b.onclick = c.act || null; if (c.ctl != null) b.dataset.ctl = c.ctl;
      });
      $$(".tvc-row", root).forEach((r, i) => { const p = r.querySelector(".tvc-intro"); if (p && p.textContent !== rows[i].intro) p.textContent = rows[i].intro; });
    } else {
      const box = document.createElement("div");
      box.className = "tvc-rows";
      for (const r of rows) {
        const row = document.createElement("section");
        row.className = "tvc-row";
        row.innerHTML = `<div class="tvc-head"><h2 class="tvc-h">${svg(icon(r.title))}<span>${esc(r.title)}</span></h2>${r.intro ? `<p class="tvc-intro">${esc(r.intro)}</p>` : ""}</div><div class="tvc-cards"></div>`;
        const list = row.querySelector(".tvc-cards");
        for (const c of r.cards) {
          const b = document.createElement("button");
          b.className = `tvc-card ${c.cls}`; b.dataset.k = c.k; b.innerHTML = c.html; b._html = c.html;
          b.setAttribute("aria-label", c.label); if (c.ctl != null) b.dataset.ctl = c.ctl;
          b.onclick = c.act || null;
          if (!c.act) b.tabIndex = 0;
          list.append(b);
        }
        box.append(row);
      }
      root.replaceChildren(box);
      root.dataset.shape = rows.map((r) => `${r.title}:${r.cards.map((c) => c.k).join(",")}`).join("|");
      const back = was && $$(".tvc-card", root).find((b) => b.dataset.k === was);
      if (back) back.focus({ preventScroll: true });
    }
    busy = false;
  }
  const soon = () => { clearTimeout(timer); timer = setTimeout(build, 120); };
  // the page may have drawn a control again since the cards were (a panel's refresh: Pair a phone's Show a code): OK goes to
  // the one there now, found the way its card names it, not to the one that's gone
  function live(c) {
    if (c.isConnected || !src) return c;
    const dd = [...c.attributes].find((x) => x.name.startsWith("data-") && !["data-k", "data-tvlock"].includes(x.name));
    const sel = c.id ? `#${CSS.escape(c.id)}` : c.name ? `${c.localName}[name="${CSS.escape(c.name)}"]` : dd ? `${c.localName}[${dd.name}="${CSS.escape(dd.value)}"]` : "";
    return (sel && (src.querySelector(sel) || sheet?.querySelector(sel))) || c;
  }
  // OK on a card: what it does to the page's own control
  function act(c, d) {
    c = live(c);
    if (d.kind === "choice") return pick(c, d.title);
    if (d.kind === "slider") return slide(c, d.title);
    if (d.kind === "switch" || d.kind === "action") { c.click(); return soon(); }
    const v = prompt(d.title, c.type === "password" ? "" : c.value);
    if (v === null) return;
    c.value = v;
    c.dispatchEvent(new Event("input", { bubbles: true }));
    c.dispatchEvent(new Event("change", { bubbles: true }));
    soon();
  }
  // a list's choices as big buttons (the current one ticked)
  function pick(sel, name) {
    const h = help(sel);
    Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(name || lead(sel.closest("label") || sel.closest(ROW)) || "Choose")}</div>${h ? `<div class="t-sub tvc-help">${esc(h)}</div>` : ""}</div></div>`,
      [...sel.options].filter((o) => !o.disabled).map((o) => ({ label: clean(o.textContent), icon: o.selected ? "check" : "blank", run: () => {
        sel.value = o.value;
        sel.dispatchEvent(new Event("input", { bubbles: true }));
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        soon();
      } })));
  }
  // a slider (Account → Size): itself in a small window, ← and → changing it as you go (the page behind it too); Done or
  // Back closes it, the card saying where it's at
  function slide(input, name) {
    const h = help(input), at = () => clean(input.closest(".sb-range")?.querySelector("output")?.textContent) || clean(input.value);
    Menu.show(`<div class="menu-head"><div><div class="t-title">${esc(name)}</div>${h ? `<div class="t-sub tvc-help">${esc(h)}</div>` : ""}</div></div>
      <div class="sb-range tvc-slide"><input type="range" class="sb-slider" min="${esc(input.min)}" max="${esc(input.max)}" step="${esc(input.step)}" value="${esc(input.value)}" aria-label="${esc(name)}"><output>${esc(at())}</output></div>`,
      [{ label: "Done", icon: "check", run: () => {} }], { onClose: soon });
    const r = $("#menu .tvc-slide input"), o = $("#menu .tvc-slide output");
    if (!r) return;
    r.addEventListener("input", () => { input.value = r.value; input.dispatchEvent(new Event("input", { bubbles: true })); o.textContent = at(); });
    r.focus({ preventScroll: true });
  }
  // a topic full screen: the page's own part, moved into a sheet over the cards (Back puts it back)
  function open(box, from) {
    close(true);
    opener = from;
    sheet = sheet || Object.assign(document.createElement("div"), { id: "tvc-sheet", className: "tvc-sheet" });
    if (!sheet.isConnected) document.body.append(sheet);
    sheetHome = document.createComment("tvc");
    box.before(sheetHome);
    sheet.replaceChildren(box);
    sheet.hidden = false;
    document.body.classList.add("tvc-sheet-open");
    history.pushState({ tvcSheet: true }, "");
    // (the app's Back to the page, which goes back a step and so closes this: on a tab such as Account the app went Home,
    // the box test of 2026-11-05)
    BackWant.set("sheet", true);
    const first = $$("a[href], button:not([disabled]), input:not([type=hidden]), select, [tabindex='0']", sheet).find((e) => e.getClientRects().length);
    box.tabIndex = -1;
    (first || box).focus({ preventScroll: true });
    sheet.scrollTop = 0;
  }
  function close(quiet) {
    if (!sheet || sheet.hidden) return false;
    BackWant.set("sheet", false);
    const box = sheet.firstElementChild;
    if (box && sheetHome?.isConnected) sheetHome.replaceWith(box); else box?.remove();
    sheetHome = null;
    // the cards back under the sheet first, the remote on its card, then the sheet goes (it covers them till then: no flash)
    document.body.classList.remove("tvc-sheet-open");
    if (!quiet && root && opener) $$(".tvc-card", root).find((b) => b.dataset.k === opener)?.focus({ preventScroll: true });
    sheet.hidden = true;
    if (!quiet) soon();
    return true;
  }
  window.addEventListener("popstate", () => { if (sheet && !sheet.hidden && !history.state?.tvcSheet) close(false); });
  document.addEventListener("keydown", (e) => {
    if (on() && e.key === "Escape" && sheet && !sheet.hidden && !Menu.isOpen()) { e.preventDefault(); history.back(); }
  }, true);   // (a list's own OK on a remote: SpatialNav's pickFrom)
  // a settings page about to be drawn: hidden from the start (its cards come instead), so it never shows for a moment
  function before(path) { if (on() && PAGES.includes(path)) view.classList.add("tvc-on"); }
  function start(t) {
    if (!on() || t !== routeTok) return;
    obs?.disconnect(); clearTimeout(timer);
    src = view;
    root?.remove();
    root = document.createElement("div");
    root.className = "tvc-root";
    view.prepend(root);
    view.classList.add("tvc-on");
    build();
    if (!root.contains(document.activeElement)) root.querySelector(".tvc-card")?.focus({ preventScroll: true });
    obs = new MutationObserver((ms) => { if (!busy && ms.some((m) => !root?.contains(m.target))) soon(); });
    obs.observe(view, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["class", "aria-pressed", "hidden", "disabled", "checked", "value"] });
  }
  function stop() {
    obs?.disconnect(); obs = null;
    clearTimeout(timer);
    if (sheet && !sheet.hidden) close(true);
    root?.remove(); root = null;
    view.classList.remove("tvc-on");
  }
  return { start, stop, before, pick, build: () => root && build() };
})();

const tvMode = (() => { try { return !!window.EncoreTVAndroid?.isTV?.(); } catch { return false; } })() ||
  matchMedia("(hover: none) and (pointer: none)").matches;
const SpatialNav = (() => {
  const SEL = "a[href], button:not([disabled]), input:not([type=hidden]), select, summary, [tabindex='0']";
  const DIRS = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  // the best target: in the right direction, close along it, and lined up across it
  function pick(from, [dx, dy], anywhere = false, loose = false) {
    const a = from.getBoundingClientRect(), ax = a.left + a.width / 2, ay = a.top + a.height / 2;
    // on a page, left and right stay on the row you're on (not a control far above or below that
    // happens to be to the side); with nothing there, left goes on to the side menu
    const band = dx && !anywhere && !loose && !!from.closest("#view");
    let best = null;
    // up/down stay on the page while it has something that way (left/right reach the side menu)
    // (and on the 10-foot layout's side rail: down from the menu reaches Account, at the rail's foot)
    const area = from.closest(".nav-trap") || (anywhere ? null : from.closest("#menu, #tv-overlay") ||
      (dy ? from.closest("#view") || (document.body.dataset.layout === "tv" ? from.closest("#topbar") : null) : null));
    const pool = area ? $$(SEL, area) : $$(SEL);
    // (fast on a big page: positions only, which are cheap; whether it's really shown, which isn't, only for the
    // nearest few, best first)
    const found = [];
    for (const el of pool) {
      if (el === from || el.getAttribute("tabindex") === "-1") continue;   // (passed over: the side menu's Playing with nothing playing)
      const b = el.getBoundingClientRect();
      if (!b.width || !b.height) continue;
      if (band && (!(b.top < a.bottom && b.bottom > a.top) || !el.closest("#view"))) continue;
      const bx = b.left + b.width / 2, by = b.top + b.height / 2;
      const along = dx ? (bx - ax) * dx : (by - ay) * dy;
      const edge = dx ? (dx > 0 ? b.left - a.right : a.left - b.right) : (dy > 0 ? b.top - a.bottom : a.top - b.bottom);
      if (along <= 0 || edge < -Math.min(a.width, a.height) / 2) continue;
      const across = dx ? Math.abs(by - ay) : Math.abs(bx - ax);
      // Android's own rule for remotes (FocusFinder): the nearest step counts most, being in line less
      const near = Math.max(edge, 0);
      found.push([13 * near * near + across * across, el]);
    }
    found.sort((x, y) => x[0] - y[0]);
    for (const [, el] of found) if (getComputedStyle(el).visibility !== "hidden" && !el.closest("[hidden]")) { best = el; break; }
    if (!best && band && dx < 0) {   // the side menu: this page's own item (the QA report's m7), else the one nearest this row
      const here = $(".side-nav a.active");
      if (here && visible(here)) return here;
      let d = Infinity;
      for (const el of $$(SEL, $(".side-nav") || document.body)) {
        if (!el.closest(".side-nav") || !visible(el) || el.getAttribute("tabindex") === "-1") continue;
        const r = el.getBoundingClientRect(), gap = Math.abs(r.top + r.height / 2 - ay);
        if (gap < d) { d = gap; best = el; }
      }
      if (!best) return pick(from, [dx, dy], anywhere, true);
    }
    return best;
  }
  // at the top of the page, up goes on to the top bar
  const pickOutside = (from, dir) => pick(from, dir, true);
  // where to land on a page: where you were, else its first video (Live now, Continue watching...);
  // the search box first only on the Search page; a title's page: its Play (an anime's: its buttons), at the top (its
  // first row of posters is "More like this", under the episodes)
  function landing() {
    let again = null;
    const picked = fresh === location.hash; fresh = null;   // (picked from a list: its top; Back: where you were)
    try { const k = !picked && places.get(location.hash); again = k && $(`#view ${k}`); } catch { /* an odd address */ }
    if (again && visible(again) && (!again.matches("input") || location.hash.startsWith("#/search"))) return again;
    if (/^#?\/?$/.test(location.hash.replace(/^#/, ""))) {   // Home: the first card of its first YouTube row (in the profile's order)
      for (const row of $$("#home-more [data-row]")) {
        if (!YT_ROWS.has(row.dataset.row)) continue;
        const el = $$(".grid a", row).find(visible); if (el) return el;
      }
    }
    // (the Guide: what's on now on its first channel, not the Watch tabs' Movies chip three presses away: the audit's
    // change 11; a chip or Earlier / Later just pressed there: that one)
    const guideAt = location.hash.startsWith("#/live/guide") && Live.guideLand();
    const firsts = location.hash.startsWith("#/search") ? ["#view input[type=search]", "#view .grid a"]
      : location.hash.startsWith("#/live/guide") ? [guideAt && `#view ${guideAt}`, "#view .guide .g-row:not(.g-head) .g-prog.on", "#view .guide .g-row:not(.g-head) .g-prog",
        "#view .guide a.g-ch", "#view #l-guide .actions a"].filter(Boolean)
      : ["#view .title-page .actions .btn.accent", "#view .title-page .actions .btn", "#view .anime-page .actions .btn", "#view #st-range .chip.active",
        "#view .d-cards .d-card", "#view .grid a", "#view .spotlight .btn", "#view .chip", "#view input[type=search]"];   // (a show's page: its buttons, not More like this under its episodes; Your stats: its range, the numbers above in view)
    for (const q of firsts) { const el = $$(q).find(visible); if (el) return el; }
    return $$(SEL, $("#view")).find((el) => visible(el) && !el.closest("[hidden]")) || null;   // else the first thing on it
  }
  // presses close together (a held arrow): the page jumps along with the focus; a smooth scroll for each one fell
  // further and further behind
  let lastMove = 0;
  // where the card you land on goes: the middle of the screen; with the big preview at the top, its row right under
  // the preview with its heading in view, so no half row shows above it (a card too tall for that: the middle)
  // (a row's heading: the h2, or the heading line with its See all, just before the row)
  const headingOf = (el) => {
    const box = el.closest(".grid, .soon, .chips, .d-cards, .an-row, .cast-row");
    const h = box?.previousElementSibling;
    return h?.matches("h2, .shelf-head") ? h : null;
  };
  function reveal(el, behavior = "auto") {
    const m = $("main");
    // (within the page's first screen: the page at its very top, its header in view: the QA report's m8 had the Watch
    // page's header half off the screen)
    const sc = m && m.scrollHeight > m.clientHeight + 4 && m.contains(el) ? m : document.scrollingElement;
    const er = el.getBoundingClientRect(), base = sc === m ? m.getBoundingClientRect().top : 0;
    if (er.bottom - base + sc.scrollTop < (sc === m ? m.clientHeight : innerHeight) * 0.8 && sc.scrollTop > 0) {
      sc.scrollTo({ top: 0, behavior });
      el.scrollIntoView({ block: "nearest", inline: "nearest" });
      return;
    }
    if (!document.body.classList.contains("fp-on") || !m?.contains(el)) return el.scrollIntoView({ block: "center", inline: "nearest", behavior });
    const mr = m.getBoundingClientRect(), h = headingOf(el);
    const top = (h || el).getBoundingClientRect().top - (h ? 6 : 12), bottom = el.getBoundingClientRect().bottom + 12;
    if (bottom - top > mr.height) return el.scrollIntoView({ block: "center", inline: "nearest", behavior });
    el.scrollIntoView({ block: "nearest", inline: "nearest" });   // (along its row first)
    const by = (h || el).getBoundingClientRect().top - (h ? 6 : 12) - mr.top;
    if (Math.abs(by) > 1) m.scrollBy({ top: by, behavior });
  }
  const glide = () => { const now = performance.now(), slow = now - lastMove > 280; lastMove = now; return slow ? "smooth" : "auto"; };
  function move(key, held = false) {
    const cur = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    const behavior = held ? (lastMove = performance.now(), "auto") : glide();
    // from the side menu, right goes into the page (not the search box at the top)
    if (cur?.closest(".side-nav, .brand") && key === "ArrowRight") {
      const el = landing();
      if (el) { el.focus({ preventScroll: true }); reveal(el, behavior); return true; }
    }
    // past the top or the bottom of the page: on to the top bar, or the corner player
    let next = cur ? pick(cur, DIRS[key]) ?? (cur.closest("#view") && DIRS[key][1] ? pickOutside(cur, DIRS[key]) : null) : $$(SEL).find(visible);
    // (the mini-player is a chip at the top now: Up from the page's top row reaches it; Right at a row's end, Down past
    // the page and Left from the side menu don't fall into it any more: the QA report's B5)
    // Down from the page never leaves it for the side menu (it went to Account, at the menu's foot, and the page stopped)
    if (key === "ArrowDown" && next && cur?.closest("#view") && !next.closest("#view")) next = null;
    // Up past the page's top, while something plays: the mini-player's chip, up there (the owner's pick)
    if (key === "ArrowUp" && cur?.closest("#view") && (!next || !next.closest("#view")) && !$("#dock").hidden && visible($("#dock-open"))) next = $("#dock-open");
    if (!next) {
      if (key === "ArrowUp" && Overlay.isOpen() && !Menu.isOpen()) { Overlay.hide(true); return true; }   // above its top: back to the video
      return false;
    }
    next.focus({ preventScroll: true });
    reveal(next, behavior);
    return true;
  }
  const locked = (el) => TextLock.locked(el);   // (text boxes: web-shared/textlock.js)
  // a drop-down on a remote: arrows move on (they'd change its value), OK opens a list to pick from
  function pickFrom(sel) {
    const row = sel.closest("label, .sb-row");
    const title = sel.getAttribute("aria-label") || row?.querySelector("span")?.textContent.trim() || "Choose";
    Menu.show(`<div class="menu-title">${esc(title)}</div>`, [...sel.options].map((o) => ({
      label: o.textContent, icon: o.selected ? "check" : "blank",
      run: () => {
        if (sel.value !== o.value) { sel.value = o.value; sel.dispatchEvent(new Event("change", { bubbles: true })); }
        if (sel.isConnected) sel.focus({ preventScroll: true });
      },
    })));
  }
  // OK on a video: a press opens it, holding it opens its menu (like YouTube's TV app). A link
  // opens on keydown, so the press is held back until OK comes up.
  let press = null;
  function okDown(e, a) {
    e.preventDefault();
    if (press) return;   // the key repeating while it's held
    press = { a, held: false, timer: setTimeout(held, 550) };
  }
  // held long enough: timed here, or the app saw OK held (some WebViews hold back its keydown).
  // Once: the app's word and the timer can both come.
  function held(fromApp = false) {
    const a = press?.a || document.activeElement?.closest?.("a.vcard, [data-hold]");
    const was = press?.held;
    if (press) { clearTimeout(press.timer); press.held = true; }
    if (fromApp) press = null;   // the app keeps the rest of the press (its keyup) to itself
    if (was) return;
    if (a?.matches?.("[data-hold]")) { if (!Menu.isOpen() || a.closest("#menu")) a.dispatchEvent(new CustomEvent("hold", { bubbles: true })); return; }   // (its own menu)
    const v = a && cardVideo(a);
    if (v && !Menu.isOpen()) videoMenu(v);
  }
  document.addEventListener("keyup", (e) => {
    if (e.key !== "Enter" || !press) return;
    const p = press; press = null; clearTimeout(p.timer);
    if (!p.held && p.a.isConnected) p.a.click();
  });
  let lastKey = 0;
  function onKey(e) {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    lastKey = Date.now();
    const t = e.target;
    if (e.key === "Enter" && t.matches?.("a.vcard, [data-hold]") && (!Menu.isOpen() || t.closest("#menu"))) return okDown(e, t);
    if (e.key === "Enter" && !e.repeat && !Menu.isOpen()) {
      if (t.matches?.("select")) { e.preventDefault(); pickFrom(t); return; }
      // the remote's OK is Enter, which doesn't tick a checkbox by itself
      if (t.matches?.("input[type=checkbox], input[type=radio]")) { e.preventDefault(); t.click(); return; }
    }
    if (!DIRS[e.key]) return;
    // a settings slider (Account → Size): left and right move it, up and down move on
    if (t.matches?.("input[type=range].sb-slider") && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      e.preventDefault();
      if (e.key === "ArrowLeft") t.stepDown(); else t.stepUp();
      t.dispatchEvent(new Event("input", { bubbles: true }));
      t.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
    // in a text box, left/right move the cursor (and leave it at either end); up/down leave it
    if (t.matches?.("input:not([type=checkbox]):not([type=radio]), textarea") && !locked(t) && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      let atEnd = true;
      try { atEnd = t.selectionStart === t.selectionEnd && (e.key === "ArrowLeft" ? t.selectionStart === 0 : t.selectionEnd === t.value.length); } catch { /* no caret */ }
      if (!atEnd) return;
    }
    // (in the app, left and right with nowhere to go stay here: Android moved the focus to one of its own views, an
    // unlabelled stop with no highlight: the QA report's m12)
    if (move(e.key, e.repeat) || t.matches?.("select") || (window.EncoreTVAndroid && (e.key === "ArrowLeft" || e.key === "ArrowRight"))) e.preventDefault();
  }
  // where the focus was on each page, so coming back (Back from a video) or a page that redraws
  // itself (a setting changed) puts you where you were. Videos are found by their id: the list
  // number in their address changes each time a page draws.
  const keyOf = (el) => {
    if (el.id) return `#${CSS.escape(el.id)}`;
    if (el.dataset?.sb) return `[data-sb="${CSS.escape(el.dataset.sb)}"]`;
    if (el.dataset?.ep) return `[data-ep="${CSS.escape(el.dataset.ep)}"]`;   // (a show's episode: Back from it lands on it, not the season tabs)
    const href = el.getAttribute?.("href");
    return href ? `[href^=${JSON.stringify(href.replace(/[?&]l=\d+.*$/, ""))}]` : null;
  };
  const places = new Map();   // page address -> where the focus was
  // a page opened by picking it (a card, a link: not Back): it opens at its top, not where the focus was on it last time
  let fresh = null;
  document.addEventListener("click", (e) => {
    const a = e.target.closest?.('a[href^="#/"]');
    if (a && !a.hasAttribute("data-keep-scroll")) fresh = a.getAttribute("href");
  }, true);
  let intoPage = false;       // a side-menu item was picked: go into its page
  function settle() {
    const into = intoPage; intoPage = false;
    const a = document.activeElement;
    // (rows that come in late don't pull the focus back from the side menu you just moved to)
    const justMoved = Date.now() - lastKey < 3000 && a?.closest?.(".side-nav, .topbar, #dock");
    if (!into && a && a !== document.body && a.isConnected && visible(a) && (a.closest("#view") || justMoved || !places.has(location.hash))) {
      if (a.closest("#view")) a.scrollIntoView({ block: "nearest", inline: "nearest" });
      return;
    }
    const el = landing() || (into ? null : $("#top-q"));
    if (!el) return;
    el.focus({ preventScroll: true });
    reveal(el);
  }
  if (tvMode) {
    document.body.classList.add("tvmode");
    document.addEventListener("keydown", onKey);
    document.addEventListener("focusin", (e) => {
      const k = e.target.closest?.("#view") && keyOf(e.target);
      if (k) { places.set(location.hash, k); if (places.size > 60) places.delete(places.keys().next().value); }
    });
    document.addEventListener("click", (e) => { if (e.target.closest?.(".side-nav a, .brand")) intoPage = true; }, true);
    TextLock.start(window.EncoreTVAndroid);   // text boxes: the keyboard only after OK on one
  }
  return { on: tvMode, settle, move, held };
})();

// ----------------------------------------------- TV: the panel over a playing video
// Down while a video fills the TV slides this up (the app shows the video through the page):
// what's playing, buttons (like, subscribe, Watch later, channel, more) and Up next, like the
// YouTube and SmartTube TV apps. Back, or Up above its top, goes back to the video.
const Overlay = (() => {
  const el = document.createElement("div");
  el.id = "tv-overlay"; el.className = "tv-ov"; el.hidden = true;
  el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "About this video");
  document.body.append(el);
  let open = false, seq = 0, items = null, moved = false, mode = "upnext", cm = null, epInfo = null;
  const MODES = [["upnext", "Up next"], ["queue", "Queue"], ["info", "About"], ["comments", "Comments"]];
  // a movie or an episode: nothing YouTube's (likes, comments, a queue); an episode's Up next is the show's next ones
  // (the box test of 2026-11-05: "Nothing up next" during episode 9, under Like and Watch later)
  const ADDON_MODES = [["upnext", "Up next"], ["info", "About"]];
  const LIVE_MODES = [["channels", "Channels"], ["info", "On now"]];   // (a Live TV channel: the others, and what's on)
  const modes = (v) => (v?.type === "livetv" ? LIVE_MODES : v?.type !== "addon" ? MODES : v.season != null ? ADDON_MODES : ADDON_MODES.slice(1));
  function addonSection(v) {
    if (mode === "info") {
      const about = epInfo?.overview || "";
      return `<div class="tv-ov-scroll"><p class="tv-ov-p" tabindex="0">${about ? esc(about) : "No description."}</p></div>`;
    }
    if (items == null) return loading();
    return items.length ? grid(items, { cls: "tv-ov-row" }) : '<p class="tv-ov-note">That was the last episode out.</p>';
  }
  // the show's episodes after this one (released ones; specials only after a special), as Continue watching's cards
  async function nextEpisodes(v) {
    const p = Titles.parse(v.id);
    const showId = v.show || Titles.showOf(p.item);
    const t = await api(`/api/tv/addon/meta/series/${enc(showId)}`, { timeout: 60000 });
    const eps = t.episodes || [], i = eps.findIndex((x) => x.id === p.item);
    epInfo = i >= 0 ? eps[i] : null;
    if (i < 0) return [];
    return eps.slice(i + 1).filter((e) => (eps[i].season === 0 || e.season !== 0) && !(e.released && Date.parse(e.released) > Date.now())).slice(0, 12)
      .map((e) => ({ type: "addon", id: Titles.key("series", e.id), name: t.name, show: t.id, season: e.season, episode: e.episode, episode_name: e.name,
        thumb: e.thumb || t.background || t.poster, poster: t.poster, overview: e.overview || "" }));
  }
  function section(v) {
    if (v.type === "addon") return addonSection(v);
    if (v.type === "livetv") {
      if (mode === "info") return `<div class="tv-ov-scroll"><p class="tv-ov-p" tabindex="0">${Live.onNow(v)}</p></div>`;
      if (items == null) return loading();
      return items.length ? Live.row(items, "tv-ov-row") : '<p class="tv-ov-note">No other channels.</p>';
    }
    if (mode === "queue") {
      const { queue, qi } = Player.queueInfo();
      const q = [...Queue.items, ...queue.slice(qi + 1)].filter((x, i, a) => x.id !== v.id && a.findIndex((y) => y.id === x.id) === i);
      return q.length ? grid(q.slice(0, 40), { cls: "tv-ov-row" }) : '<p class="tv-ov-note">Nothing queued. Hold OK on a video, then Add to queue or Play next.</p>';
    }
    if (mode === "info") {
      const stats = [v.views != null ? `${n0(v.views)} views` : "", v.published ? new Date(v.published * 1000).toLocaleDateString() : "",
        v.likes != null ? `${n0(v.likes)} likes` : "", v.subscribers != null ? `${n0(v.subscribers)} subscribers` : ""].filter(Boolean).join(" • ");
      const paras = (v.description || "").split(/\n\s*\n/).map((x) => x.trim()).filter(Boolean).slice(0, 60);
      return `<div class="tv-ov-scroll">${stats ? `<p class="tv-ov-stats" tabindex="0">${esc(stats)}</p>` : ""}
        ${paras.map((x) => `<p class="tv-ov-p" tabindex="0">${linkify(x).replace(/\n/g, "<br>")}</p>`).join("") || '<p class="tv-ov-note" tabindex="0">No description.</p>'}</div>`;
    }
    if (mode === "comments") {
      if (v.live) return '<div class="tv-ov-scroll"><p class="tv-ov-note" tabindex="0">Live chat isn\'t shown in Encore TV yet.</p></div>';
      if (!cm) return loading("Getting comments from YouTube…");
      if (cm.error) return `<div class="tv-ov-scroll"><p class="tv-ov-note" tabindex="0">Comments didn't load: ${esc(cm.error)}</p></div>`;
      return `<div class="tv-ov-scroll">${cm.items.map((c) => Comments.one(c, true)).join("") ||
        '<p class="tv-ov-note" tabindex="0">No comments (or they\'re turned off).</p>'}
        ${cm.more ? '<button class="btn small" data-ov="cm-more">More comments</button>' : ""}</div>`;
    }
    const n = Player.hiddenCount();
    return items == null ? loading() : (items.length ? grid(items.slice(0, 20), { cls: "tv-ov-row" }) : `<p class="tv-ov-note">${n ? "Everything suggested has been watched." : "Nothing up next."}</p>`) +
      hiddenNote(n, 'data-ov="showw"');
  }
  async function loadComments(v, more) {
    const my = seq;
    try {
      const r = await api(`/api/tv/comments/${enc(v.id)}?page=${more ? cm.page + 1 : 1}`, { timeout: 60000 });
      if (my !== seq) return;
      cm = more ? { ...r, items: [...cm.items, ...r.items] } : r;
      if (!r.items.length && r.error) cm.error = r.error;
    } catch (e) { if (my !== seq) return; cm = { items: [], error: e.message }; }
    if (open && mode === "comments") draw(v);
  }
  // Comments sit to the right of the video (the app shrinks the video to the rest, its shape kept)
  function side() {
    const on = open && mode === "comments";
    el.classList.toggle("side", on);
    if (side.was !== on) { side.was = on; try { window.EncoreTVAndroid?.overlaySide?.(on); } catch { /* old app */ } }
  }
  function draw(v) {
    side();
    const keep = moved && document.activeElement && el.contains(document.activeElement)
      ? document.activeElement.dataset.ov || (document.activeElement.dataset.sub ? "sub" : null) : null;
    const liked = state.likes.has(v.id), later = state.later.has(v.id), ch = v.channel || {};
    if (v.type === "livetv") {   // a channel: favourite it, the Guide, the last one; the others, and what's on
      const fav = Live.isFav(v.id), last = Live.last(v.id);
      el.innerHTML = `<div class="tv-ov-title">${esc(v.name)}</div>
        <div class="tv-ov-sub">${esc(v.now ? `${v.now.title} · until ${Live.hm(v.now.stop)}` : "")}</div>
        <div class="tv-ov-actions"><button class="btn" data-ov="livefav" aria-pressed="${fav}">${svg("star")} ${fav ? "A favourite" : "Favourite"}</button>
          <button class="btn" data-ov="liveguide">${svg("calendar")} Guide</button>
          ${last ? `<button class="btn" data-ov="livelast">${svg("prevch")} ${esc(last.name)}</button>` : ""}</div>
        <div class="chips tv-ov-modes">${LIVE_MODES.map(([k, n]) => `<button class="chip ${k === mode ? "active" : ""}" data-ov="mode:${k}">${n}</button>`).join("")}</div>
        <div class="tv-ov-sec">${section(v)}</div>`;
      const back = keep && el.querySelector(`[data-ov="${keep}"]`);
      const first = mode === "channels" ? el.querySelector(`.tv-ov-row a.vcard[data-live="${CSS.escape(v.id)}"]`) || el.querySelector(".tv-ov-row a.vcard") : el.querySelector(".tv-ov-scroll [tabindex]");
      (back || (moved ? null : first) || el.querySelector('[data-ov^="mode:"]'))?.focus({ preventScroll: true });
      return;
    }
    if (v.type === "addon") {
      el.innerHTML = `<div class="tv-ov-title">${esc(v.title)}</div>
        <div class="tv-ov-sub">${esc(meta(v))}</div>
        <div class="tv-ov-actions"><button class="btn" data-ov="versions">${svg("film")} Other versions…</button>
          <button class="btn" data-ov="more">${svg("more")} More</button></div>
        <div class="chips tv-ov-modes">${modes(v).map(([k, n]) => `<button class="chip ${k === mode ? "active" : ""}" data-ov="mode:${k}">${n}</button>`).join("")}</div>
        <div class="tv-ov-sec">${section(v)}</div>`;
      const back = keep && el.querySelector(`[data-ov="${keep}"]`);
      const first = mode === "upnext" ? el.querySelector(".tv-ov-row a.vcard") : el.querySelector(".tv-ov-scroll [tabindex]");
      (back || (moved ? null : first) || el.querySelector('[data-ov^="mode:"]'))?.focus({ preventScroll: true });
      return;
    }
    el.innerHTML = `<div class="tv-ov-title">${esc(v.title)}</div>
      <div class="tv-ov-sub">${esc([ch.name, meta(v)].filter(Boolean).join(" • "))}</div>
      <div class="tv-ov-actions">
        <button class="btn" data-ov="like" aria-pressed="${liked}">${svg(liked ? "heartOn" : "heart")} ${liked ? "Liked" : "Like"}</button>
        ${ch.id ? subButton({ id: ch.id }) : ""}
        <button class="btn" data-ov="later" aria-pressed="${later}">${svg("clock")} ${later ? "In Watch later" : "Watch later"}</button>
        ${ch.id ? `<button class="btn" data-ov="channel">${svg("user")} Channel</button>` : ""}
        <button class="btn" data-ov="more">${svg("more")} More</button>
      </div>
      <div class="chips tv-ov-modes">${MODES.map(([k, n]) => `<button class="chip ${k === mode ? "active" : ""}" data-ov="mode:${k}">${n}${k === "upnext" && Player.shuffled ? " (shuffled)" : ""}</button>`).join("")}
        ${mode === "upnext" ? `<button class="chip" data-ov="shuffle" aria-pressed="${Player.shuffled}">${svg("shuffle")} Shuffle</button>
        <button class="chip" data-ov="hidew" aria-pressed="${Player.hideWatched}">Hide watched</button>` : ""}</div>
      <div class="tv-ov-sec">${section(v)}</div>`;
    if (ch.id) wireSub(el, { id: ch.id, title: ch.name });
    const back = keep && (keep === "sub" ? el.querySelector("[data-sub]") : el.querySelector(`[data-ov="${keep}"]`));
    const first = mode === "upnext" || mode === "queue" ? el.querySelector(".tv-ov-row a.vcard") : el.querySelector(".tv-ov-scroll [tabindex], .tv-ov-scroll button");
    (back || (moved ? null : first) || el.querySelector('[data-ov^="mode:"]') || el.querySelector("[data-ov]"))?.focus({ preventScroll: true });   // (never Subscribe first: one stray OK would subscribe)
  }
  // switch what the panel shows (the app's buttons: Queue, About, Comments)
  function setMode(m) {
    const v = Player.current;
    if (!modes(v).some(([k]) => k === m)) return;
    mode = m; moved = false;
    if (!open || !v) return;
    if (m === "comments" && !cm && !v.live) loadComments(v, false);
    draw(v);
  }
  async function show(m = "upnext") {
    const v = Player.current;
    if (!v) { try { window.EncoreTVAndroid?.closeOverlay?.(); } catch { /* old app */ } return; }
    if (open) return setMode(m);
    open = true; moved = false; cm = null; epInfo = null;
    mode = modes(v).some(([k]) => k === m) ? m : modes(v)[0][0];
    if (v.type === "livetv") {
      const my = ++seq;
      document.documentElement.classList.add("tv-overlay-on");
      document.body.classList.add("tv-overlay");
      items = null;
      el.hidden = false;
      draw(v);
      try { items = await Live.around(v.id); } catch { items = []; }
      if (my === seq && open && !moved) draw(v);
      return;
    }
    if (v.type === "addon") {
      const my = ++seq;
      document.documentElement.classList.add("tv-overlay-on");
      document.body.classList.add("tv-overlay");
      items = v.season != null ? null : [];
      el.hidden = false;
      draw(v);
      try { items = v.season != null ? await nextEpisodes(v) : []; } catch { items = []; }
      if (my === seq && open && !moved) draw(v);
      return;
    }
    if (mode === "comments" && !v.live) loadComments(v, false);
    const my = ++seq;
    document.documentElement.classList.add("tv-overlay-on");
    document.body.classList.add("tv-overlay");
    // Up next: your queue first, then what the video's page suggests. What the watch page already
    // has is shown at once (one drawing: the row doesn't come up twice); it's asked again only
    // when there's nothing yet, or quietly, redrawn only if it changed and you haven't moved
    const first = [...Queue.items, ...Player.ahead()].filter((x, i, a) => x.id !== v.id && a.findIndex((y) => y.id === x.id) === i);
    const upNext = () => { const rel = Player.related().filter((x) => x.type === "video" && x.id !== v.id); return [...first, ...rel.filter((x) => !first.some((q) => q.id === x.id))]; };
    const known = upNext();
    items = Player.related().length ? known : null;
    el.hidden = false;
    draw(v);
    try {
      const [r] = await Promise.all([api(`/api/tv/related/${enc(v.id)}`), Seen.load()]);
      if (my !== seq) return;
      Player.setRelated(r.items);
    } catch { if (my !== seq) return; }
    const now = upNext(), same = items && now.map((x) => x.id).join() === items.map((x) => x.id).join();
    if (same || (items && moved)) return;
    items = now;
    if (mode === "upnext" || mode === "queue") draw(v);
  }
  function hide(tellApp = true) {
    if (!open) return;
    open = false; seq++; side();
    el.hidden = true; el.innerHTML = "";
    document.documentElement.classList.remove("tv-overlay-on");
    document.body.classList.remove("tv-overlay");
    if (tellApp) { try { window.EncoreTVAndroid?.closeOverlay?.(); } catch { /* old app */ } }
  }
  el.addEventListener("keydown", () => { moved = true; });
  // Comments on the right of the video: Left goes back to it
  el.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft" && el.classList.contains("side") && !e.target.closest?.("input, textarea")) { hide(); e.preventDefault(); e.stopPropagation(); }
  }, true);
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-ov]"), v = Player.current;
    if (!b || !v) return;
    const what = b.dataset.ov;
    if (what === "like") { await setLike(v, !state.likes.has(v.id)); if (open) draw(v); }
    else if (what === "later") { await setLater(v, !state.later.has(v.id)); if (open) draw(v); }
    else if (what === "channel") { hide(); location.hash = `#/channel/${enc(v.channel.id)}`; }
    else if (what === "livefav") { await Live.setFav(v.id, !Live.isFav(v.id)); if (open) draw(v); }
    else if (what === "liveguide") { hide(); location.hash = "#/live/guide"; }
    else if (what === "livelast") { hide(); Live.back(); }
    else if (what === "more") videoMenu(v);
    else if (what === "versions") {   // (a movie or an episode)
      // over the panel, as More is: closing the panel first hid the page in the app while the video fills the screen, so
      // the list never showed (the UI audit, 2026-11-06). Back or Cancel: the panel again; a version picked: it plays,
      // and the new address closes the panel
      const p = Titles.parse(v.id);
      Titles.pick(p.kind, p.item, Titles.pending.get(v.id) || { title: v.title, name: v.name });
    } else if (what.startsWith("mode:")) setMode(what.slice(5));
    else if (what === "shuffle") { Player.shuffle(!Player.shuffled); redrawUpNext(); }
    else if (what === "hidew") { Player.setHideWatched(!Player.hideWatched); redrawUpNext(); }
    else if (what === "showw") { Player.setHideWatched(false); redrawUpNext(); }
    else if (what === "cm-more") loadComments(v, true);
    else if (what === "reply") toggleReplies(b, v);
  });
  // OK on a comment: its replies open under it (again: they close)
  async function toggleReplies(b, v) {
    const next = b.nextElementSibling;
    if (next?.classList.contains("cm-replies")) { next.remove(); return; }
    const box = document.createElement("div");
    box.className = "cm-replies";
    box.innerHTML = '<p class="tv-ov-note" tabindex="0">Getting replies…</p>';
    b.after(box);
    const idx = cm ? cm.items.findIndex((c) => c.id === b.dataset.cid) : 0, my = seq;
    try {
      const r = await api(`/api/tv/replies/${enc(v.id)}?parent=${enc(b.dataset.cid)}&page=${Math.floor(Math.max(0, idx) / 40) + 1}`, { timeout: 90000 });
      if (my !== seq || !box.isConnected) return;
      box.innerHTML = r.items.length ? r.items.map((c) => Comments.one(c, false).replace('<div class="comment">', '<div class="comment" tabindex="0">')).join("")
        : `<p class="tv-ov-note" tabindex="0">${esc(r.error || "No replies.")}</p>`;
    } catch (e) { if (my === seq && box.isConnected) box.innerHTML = `<p class="tv-ov-note" tabindex="0">Replies didn't load: ${esc(e.message)}</p>`; }
  }
  function redrawUpNext() {
    const v = Player.current;
    if (!open || !v) return;
    const first = [...Queue.items, ...Player.ahead()].filter((x, i, a) => x.id !== v.id && a.findIndex((y) => y.id === x.id) === i);
    items = [...first, ...Player.related().filter((x) => x.type === "video" && !first.some((q) => q.id === x.id))];
    draw(v);
  }
  // a video picked from Up next (or anything else that leaves): back to the video
  window.addEventListener("hashchange", () => hide());
  return { show, hide, setMode, redrawUpNext, isOpen: () => open };
})();

// the search boxes' mic button (in the Android app): Android's own speech prompt
document.addEventListener("click", (e) => { if (e.target.closest?.("[data-voice]")) { try { window.EncoreTVAndroid.voiceSearch(); } catch { /* old app */ } } });

// ---------------------------------------------------------------- casting
// This device as a screen (TV boxes by default; others if switched on in Account): while Encore TV is open it listens for
// its profile's phones on one event stream, and reports what it plays only while a phone is driving it. The phone side
// picks a screen (each says what it's playing), sends the video (where you are, and your queue), then the remote; or picks
// the screen first (the cast button at the top): then the next video you open plays there.
// The logic is the same as Encore's (music): one implementation in web-shared/screens.js; what's specific to videos is here.
let before = null;   // what it was doing when a phone cast to it
// (only for a while: after "Leave it playing" the TV is used on its own, and a cast days later mustn't bring back an old video)
const BEFORE_KEEP = 3 * 3600 * 1000;
const screenVolume = () => { try { if (window.EncoreTVAndroid?.volume) return window.EncoreTVAndroid.volume(); } catch { /* old app */ } return Math.round(($("#video").volume || 0) * 100); };
function setScreenVolume(level) {
  level = Math.max(0, Math.min(100, Math.round(level)));
  try { if (window.EncoreTVAndroid?.setVolume) return window.EncoreTVAndroid.setVolume(level); } catch { /* old app */ }
  $("#video").volume = level / 100;
}
// Type with your phone, the screen's side: a text box opened here (OK on it, with a TV remote; focused, in a browser)
// is told to the phones controlling this screen, which then type into it, letter by letter ("type" commands, the
// whole text each time). With no box open, a phone's typing opens Search here, with its words, as it types.
// The phone remote's arrows, OK and Back, and its Audio and Subtitles (the UI audit's Q8, the owner's pick 2026-11-06). In
// the app, Android gets them as this TV's own remote's presses (Bridge.remoteKey), so the page, the app's player and its
// menus all take them; in a browser, the page's keys (SpatialNav): OK clicks what has the focus, Back closes a menu or
// goes back. Audio and Subtitles open this screen's own menu (the app's for its player), to pick in with the arrows.
const RemoteKeys = (() => {
  const KEY = { up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft", right: "ArrowRight", ok: "Enter", back: "Escape" };
  const B = () => window.EncoreTVAndroid;
  function fire(t, key) {
    const down = new KeyboardEvent("keydown", { key, code: key, bubbles: true, cancelable: true });
    t.dispatchEvent(down);
    t.dispatchEvent(new KeyboardEvent("keyup", { key, code: key, bubbles: true, cancelable: true }));
    return down.defaultPrevented;
  }
  function press(k) {
    if (!KEY[k]) return;
    if (typeof B()?.remoteKey === "function") { try { B().remoteKey(k); return; } catch { /* an older app: the page's own */ } }
    const a = document.activeElement, t = a && a !== document.body && a.isConnected ? a : document.body;
    if (k === "back") {
      const menu = Menu.isOpen();
      if (fire(t, "Escape") || menu) return;
      if (location.hash && location.hash !== "#/") history.back();
      return;
    }
    if (!fire(t, KEY[k]) && k === "ok" && t !== document.body) t.click();
  }
  function tracks(kind) {
    if (Player.current?.type !== "addon") return toast("Audio and Subtitles are for a movie or an episode");
    if (NativeEngine && typeof B()?.openTracks === "function") { try { B().openTracks(kind); return; } catch { /* an older app */ } }
    if (kind === "audio") { if (WebSound.choices) WebSound.menu(); else toast("This version has one sound track"); }
    else if (AddonSubs.count) AddonSubs.menu(); else toast("No subtitles for this one");
  }
  return { press, tracks };
})();

const TypeIn = (() => {
  const TEXT = "input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=color]):not([type=button]):not([type=submit]):not([type=reset]):not([type=hidden]):not([type=file]), textarea";
  const KINDS = ["search", "password", "email", "url", "number", "tel"];
  let cur = null, seq = 0, sent = null, timer = 0, want = null;
  const label = (el) => (el.getAttribute("aria-label") || el.placeholder || "Text").slice(0, 80);
  const kind = (el) => (el.tagName === "INPUT" && KINDS.includes(el.type) ? el.type : "text");
  function tell() {
    clearTimeout(timer);
    timer = setTimeout(() => {   // (a moment later: moving between boxes, or a page drawn again, isn't a close and an open)
      if (!Screen.listening) return;
      const el = cur?.isConnected ? cur : null;
      const body = el ? { open: true, field: el.dataset.tt, label: label(el), kind: kind(el), value: el.type === "password" ? "" : el.value } : { open: false };
      const key = el ? `${body.field}|${body.label}|${body.kind}` : "";
      if (key === sent) return;
      sent = key;
      api(`/api/tv/screens/${Screen.id()}/text`, { method: "POST", body }).catch(() => { sent = null; });
    }, 150);
  }
  function opened(el) { if (!el.matches?.(TEXT) || el.disabled) return; if (!el.dataset.tt) el.dataset.tt = `t${++seq}`; cur = el; tell(); }
  function closed(el) { if (cur === el) { cur = null; tell(); } }
  // a TV remote: a box is open while TextLock lets you type in it (OK on it); a browser: while it has the focus
  new MutationObserver((ms) => {
    for (const m of ms) {
      if (m.type === "attributes") { if (m.target.dataset.typing) opened(m.target); else closed(m.target); }
      else if (cur && !cur.isConnected) { cur = null; tell(); }   // (the page moved on)
    }
  }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-typing"] });
  document.addEventListener("focusin", (e) => { if (!tvMode) opened(e.target); });
  document.addEventListener("focusout", (e) => { if (!tvMode) closed(e.target); });
  // where a phone's typing goes: the open box (the one it names); else this screen's Search page, opened for it
  async function box(field) {
    const named = field && document.querySelector(`[data-tt="${CSS.escape(field)}"]`);
    if (named?.isConnected) return named;
    if (cur?.isConnected) return cur;
    if (!location.hash.startsWith("#/search")) location.hash = "#/search";
    for (let i = 0; i < 60; i++) { const q = $("#page-q"); if (q) return q; await new Promise((r) => setTimeout(r, 50)); }
    return null;
  }
  async function type(c) {
    want = c;   // (letters come quickly: the last one wins)
    const el = await box(c.field);
    if (!el || want !== c) return;
    if (el.value !== c.text) { el.value = c.text; el.dispatchEvent(new Event("input", { bubbles: true })); }   // (its suggestions follow)
    if (document.activeElement !== el) el.focus({ preventScroll: true });   // (no keyboard: that's OK on it, here)
    if (c.enter) { if (el.form) el.form.requestSubmit(); else el.dispatchEvent(new Event("change", { bubbles: true })); }
  }
  return { type, get open() { return cur; } };
})();

// Type with your phone, the phone's side in the app: while this phone controls a TV and the TV opens a text box, a
// notification to type into (its reply field) when the remote page isn't in front. A password box, or the PIN lock
// on: no reply field, tapping it opens the remote. Account turns it off on this phone (and so does the notification).
const TypeNote = (() => {
  const B = () => window.EncoreTVAndroid;
  let shown = false;
  function tell(sc = Cast.screen, t = Cast.text) {
    const b = B();
    if (typeof b?.typeRequest !== "function") return;
    const front = !document.hidden && location.hash.startsWith("#/remote/");
    const on = t && sc && !front && (typeof b.typeNotifyOn !== "function" || b.typeNotifyOn());
    try {
      if (on) { b.typeRequest(JSON.stringify({ screen: sc.name, label: t.label, kind: t.kind, field: t.field, locked: !!PinLock.locked })); shown = true; }
      else if (shown) { b.typeRequest("null"); shown = false; }
    } catch { /* an older app */ }
  }
  function fromApp(m) {
    if (m.type === "typereply" && Cast.screen && typeof m.text === "string") {   // typed in the notification: to the TV, and Enter
      Cast.cmd({ cmd: "type", text: m.text.slice(0, 300), ...(m.field ? { field: m.field } : {}), enter: true });
    } else if (m.type === "typeopen" && Cast.screen) location.hash = `#/remote/${enc(Cast.screen.id)}`;   // its tap: the remote, ready to type
  }
  // a reply (or a tap) that came while the page wasn't open: once it's back, and casting again
  function pending() {
    try { const j = B()?.takeTypeReply?.(); if (j) fromApp(JSON.parse(j)); } catch { /* an older app */ }
  }
  document.addEventListener("visibilitychange", () => tell());
  return { tell, fromApp, pending };
})();

let appTracks = null;   // (the TV app's last "tracklist": its sound tracks and subtitles, for the screen's state)
const { Screen, Cast, screenCmd, chooseOne: choose, pickScreen, takeOver, castFirst, wireRemote, leaveRemote } = ScreenKit({
  deps: { api, store, toast, enc, esc, $, setIcon, Menu, tvMode },
  prefix: "/api/tv/screens", keys: { id: "tv.screenId", name: "tv.screenName", on: "tv.screen", cast: "tv.cast" }, item: "video",
  screen: {
    defName: () => { try { return window.EncoreTVAndroid?.deviceName?.() || (tvMode ? "TV" : "Encore TV"); } catch { return "Encore TV"; } },
    state: () => {
      const E = Player.engine, v = Player.current;
      // (the TV app's sound tracks and subtitles for this video: the phone remote lists them, the owner's pick 2026-11-07)
      const tracks = appTracks && v && appTracks.id === v.id ? { audio: appTracks.audio || [], text: appTracks.text || [], textOff: !!appTracks.textOff } : undefined;
      return { video: (v && Player.castable()) || undefined, pos: Math.max(0, E.time || 0), dur: E.duration || v?.duration || 0, playing: !E.paused, volume: screenVolume(), live: !!E.live,
        sleep: Sleep.state() || undefined, tracks };
    },
    async handle(c, { stopDriving }) {
      const E = Player.engine;
      if (c.cmd !== "hello") Still.mark();   // (a phone's command: someone's there)
      if (c.cmd === "play") {
        if (!before || Date.now() - before.at > BEFORE_KEEP) before = { ...(Player.current ? { id: Player.current.id, t: Math.floor(E.time || 0), playing: !E.paused } : {}), hash: location.hash, at: Date.now() };
        if (c.video.type === "addon") await Titles.cast(c.video, c.at || 0);   // a movie or an episode: the version picked on the phone
        else if (c.video.type === "livetv") { await Player.openChannel(c.video.id, c.video, { force: true }); location.hash = `#/play/${enc(c.video.id)}`; }
        else if (c.video.type === "twitch") { await Player.openTwitch(c.video.id, { start: c.at || 0, force: true }); location.hash = `#/play/${enc(c.video.id)}`; }
        else if (c.video.type === "recording") { await Player.openRecording(c.video.id, { force: true, start: c.at || 0 }); location.hash = `#/play/${enc(c.video.id)}`; }
        else {
          await Player.open(c.video.id, { start: c.at || 0, queue: [c.video, ...(c.queue || [])], force: Player.current?.id === c.video.id });
          toWatch(c.video.id);
        }
        toast("Playing from your phone");
      } else if (c.cmd === "hold") {   // a phone's about to put something else on: remember this, pause it
        if (!before || Date.now() - before.at > BEFORE_KEEP) before = { ...(Player.current ? { id: Player.current.id, t: Math.floor(E.time || 0), playing: !E.paused } : {}), hash: location.hash, at: Date.now() };
        E.pause();
      } else if (c.cmd === "hello") { /* a phone took over the controls: it now hears where this is (driving) */ }
      else if (c.cmd === "pause") E.pause();
      else if (c.cmd === "resume") E.play();
      else if (c.cmd === "seek") E.time = c.at != null ? c.at : Math.max(0, E.time + (c.by || 0));
      else if (c.cmd === "next") Player.next();
      else if (c.cmd === "previous") Player.previous();
      else if (c.cmd === "key") RemoteKeys.press(c.key);   // the remote's arrows, OK and Back
      else if (c.cmd === "tracks" && Number.isInteger(c.pick) && typeof window.EncoreTVAndroid?.pickTrack === "function") window.EncoreTVAndroid.pickTrack(c.kind, c.pick);   // one picked from the phone's list
      else if (c.cmd === "tracks") RemoteKeys.tracks(c.kind);   // its Audio or Subtitles: this screen's own menu
      else if (c.cmd === "stop") {
        await Player.stop(); stopDriving();
        const b = before && Date.now() - before.at <= BEFORE_KEEP ? before : null; before = null;   // casting's over: back to what it was doing
        if (b?.id) {
          await Player.open(b.id, { start: b.t, force: true });
          location.hash = /^(a|lt|tw):/.test(b.id) ? `#/play/${enc(b.id)}` : `#/watch/${enc(b.id)}`;   // (a movie, an episode or a channel: its own page)
          if (!b.playing) setTimeout(() => Player.engine.pause(), 300);
          toast("Casting ended: back to what was on");
        } else if (b) location.hash = b.hash && !/^#\/(watch|play)\//.test(b.hash) ? b.hash : "#/";
      }
      else if (c.cmd === "volume") setScreenVolume(c.level != null ? c.level : screenVolume() + (c.by || 0));
      else if (c.cmd === "sleep") Sleep.set(c.value);   // the sleep timer, from a phone
      else if (c.cmd === "chat") ChatOver.toggle();   // a stream's chat over the picture, from a phone
      else if (c.cmd === "type") await TypeIn.type(c);   // typing from a phone (letter by letter)
    },
  },
  cast: {
    noun: "video", emptySub: "Pick a video to play there",
    // (a TV is a screen by itself; a phone or a computer only once it's turned on: the UI audit's change 14)
    none: "No screen found. Open Encore TV on your TV (same profile), then try again. A phone or computer shows up here once Account → Use this device as a screen is on there.",
    armedText: (sc) => `Casting to ${sc.name}: the videos you open now play there`,
    what: (sc) => sc.now?.video ? `${sc.now.playing ? "Playing" : "Paused"}: ${sc.now.video.title}` : "Nothing playing",
    stopLocal: async () => { if (Player.current) await Player.stop(); },
    bridge: () => window.EncoreTVAndroid,
    onText: (sc, t) => TypeNote.tell(sc, t),   // (Type with your phone: the app's notification)
    pair: () => { if (!kidMode()) location.hash = "#/pair"; else toast("A kids profile can't control another profile's TV"); },
    appState: (sc, st) => ({ screen: sc.name, title: st.video.title || "", channel: castSub(st.video),
      art: st.video.thumb ? new URL(img(st.video.thumb, 544), location.href).href : "", playing: !!st.playing,
      pos: Math.round((st.pos || 0) * 1000), dur: Math.round((st.dur || 0) * 1000), live: !!st.live }),
  },
  // a Chromecast as a screen (the Android app on a phone: Google's Cast framework); the page runs its list (ChromeRun)
  chrome: {
    available: () => CastBackend.available(), screen: () => ChromeRun.screen(),
    first: async (sc) => {   // armed: the next video you open plays there
      try { await ChromeRun.connect(); } catch (e) { toast(e.message); return; }
      Cast.start(sc, {}, true);
      toast(`Casting to ${sc.name}: the videos you open now play there`, 4500);
    },
    cmd: (body) => ChromeRun.cmd(body), leave: () => ChromeRun.leave(), stop: () => ChromeRun.stop(),
  },
});

// (0.2.347) a phone's Play that reached this TV while it showed the new look (its lib/encore/screen.ts): in the app the new
// look plays everything through this page's player, so it hands the command here (sessionStorage encore.fromPhone, at
// #/from-phone) and it plays as on this page's own screen, in the version and from the time the phone sent. Anything
// else (stale, or Back to here once it's over): back to the new look.
async function fromPhone() {
  let c = null;
  try { c = JSON.parse(sessionStorage.getItem("encore.fromPhone") || "null"); sessionStorage.removeItem("encore.fromPhone"); } catch { /* none */ }
  if (!c || c.type !== "command" || c.cmd !== "play" || !c.video || !(Date.now() - (c.handed || 0) < 60000)) { location.replace("/next/"); return; }
  await Screen.run(c);
}
// a cast item's second line: its channel, or for an episode its show and which one
function castSub(v) {
  if (!v) return "";
  if (v.type === "addon") return v.season != null ? `${v.name || ""} · S${v.season} E${v.episode}` : v.name && v.name !== v.title ? v.name : "";
  return typeof v.channel === "string" ? v.channel : v.channel?.name || "";
}
async function castTo(sc, v, at, queue = v.type === "addon" || v.type === "livetv" || v.type === "twitch" ? [] : Queue.items) {
  if (sc.chromecast && v.type === "twitch") throw new Error("Twitch streams play on TVs running Encore TV (not a Chromecast)");
  if (sc.chromecast && v.type === "livetv") throw new Error("Live TV plays on TVs running Encore TV (not a Chromecast)");
  if (sc.chromecast) {   // the page runs the list itself
    await ChromeRun.connect();
    Cast.start(sc);   // (first: it shows what the Chromecast says as it starts)
    await ChromeRun.play([v, ...queue.filter((x) => x.id !== v.id)], 0, at || 0);
    if (Player.current) await Player.stop();
    return;
  }
  await api(`/api/tv/screens/${sc.id}/command`, { method: "POST", body: { cmd: "play", video: v, at: at || 0, queue } });
  if (Player.current) await Player.stop();   // playing on the TV now ("Continue here" brings it back)
  Cast.start(sc);
}
async function castMenu(v) {
  const sc = await pickScreen();
  if (!sc) return;
  if (v.type === "addon" && sc.chromecast) return toast("Movies and shows play on TVs running Encore TV (not a Chromecast)");
  if (v.type === "twitch" && sc.chromecast) return toast("Twitch streams play on TVs running Encore TV (not a Chromecast)");
  try {
    if (!sc.chromecast && sc.now?.video && sc.now.video.id !== v.id) {
      const how = await choose(`${sc.name} is playing “${sc.now.video.title}”`, [
        { label: `Play “${v.title}” there instead`, icon: "cast", value: "play" },
        { label: "Keep it, and control it from here", icon: "play", value: "control" }]);
      if (!how) return;
      if (how === "control") return takeOver(sc);
    }
    await castTo(sc, v, Player.current?.id === v.id ? Math.floor(Player.engine.time || 0) : Positions.get(v.id));
    location.hash = `#/remote/${enc(sc.id)}`;
  } catch (e) { toast(e.message); }
}
// A Chromecast as a "screen" (the Android app on a phone): the page runs the list. It sends each
// video as a signed link (/api/cast/link), hears where the Chromecast is, and moves on to the next
// video when one ends, so the remote page, the bar and the queue work as for a TV running Encore TV.
// (The page has to stay open for that: the Chromecast finishes the current video without it.)
const ChromeRun = (() => {
  // list: what's being played, i: where in it. The Chromecast gets the next few as its own queue (when the
  // app can: it then moves on with the app closed); queued: [{idx, url}] in the order it has them.
  let list = [], i = 0, name = null, waiting = null, captions = [], queued = [], segs = [], undone = new Set(), capOn = 0;
  const AHEAD = 3;
  const screen = () => ({ id: "chromecast", name: name || "Chromecast", chromecast: true, state: {} });
  const st = (m, v = list[i]) => ({ video: v, pos: m.time || 0, dur: m.duration || v?.duration || 0, playing: m.state === "playing" || m.state === "buffering",
    volume: Math.round((m.volume ?? 1) * 100), live: false });
  const item = (v, link, start) => ({ url: link.url, mime: link.mime, title: v.title, artist: v.channel?.name || "", image: v.thumb || "",
    duration: link.duration || v.duration || 0, start, autoplay: true, video: true, captions: link.captions || [] });
  const linkOf = (v) => api("/api/cast/link", { method: "POST", body: { id: v.id, kind: "video" } });
  // a new video is on (started here, or the Chromecast moved on by itself): subtitles, SponsorBlock, history
  async function started(v, link) {
    captions = link?.captions || []; capOn = 0; undone = new Set(); segs = [];
    api("/api/tv/history", { method: "POST", body: { video: v } }).catch(() => {});
    const mine = v.id;
    const s = await Sponsor.castSegments(mine);
    if (list[i]?.id === mine) segs = s;
  }
  // keep a few videos queued on the Chromecast after the one that's on (videos that can't be cast, live ones, are passed over)
  async function topUp() {
    if (!CastBackend.queueable()) return;
    let last = queued.length ? queued[queued.length - 1].idx : i;
    while (queued.length - 1 < AHEAD && last + 1 < list.length) {
      const idx = ++last, v = list[idx];
      if (v.live || v.upcoming) continue;
      try { const link = await linkOf(v); queued.push({ idx, url: link.url, captions: link.captions || [] }); CastBackend.queueAdd(item(v, link, 0)); } catch { /* passed over */ }
    }
  }
  async function loadCurrent(at = 0) {
    const v = list[i];
    if (!v) return;
    try {
      const link = await linkOf(v);
      queued = [{ idx: i, url: link.url, captions: link.captions || [] }];
      const next = [];
      if (CastBackend.queueable()) {
        let idx = i;
        while (next.length < AHEAD && idx + 1 < list.length) {
          const w = list[++idx];
          if (w.live || w.upcoming) continue;
          try { const l = await linkOf(w); next.push(item(w, l, 0)); queued.push({ idx, url: l.url, captions: l.captions || [] }); } catch { /* passed over */ }
        }
      }
      await CastBackend.load({ ...item(v, link, at), ...(next.length ? { next } : {}) });
      Cast.push({ video: v, pos: at, dur: link.duration || v.duration || 0, playing: true, volume: Cast.state.volume ?? 100, live: false });
      started(v, link);
    } catch (e) { toast(e.message, 5000); }
  }
  // SponsorBlock: a segment this profile skips by itself is jumped over (Undo goes back)
  function skip(t) {
    for (const x of segs) {
      if (undone.has(x.id) || t < x.start || t >= x.end - 0.3) continue;
      CastBackend.seek(x.end);
      toast(`Skipped ${x.label.toLowerCase()}`, 4000, { label: "Undo", run: () => { undone.add(x.id); CastBackend.seek(x.start); } });
      return;
    }
  }
  CastBackend.on((m) => {
    if (m.type === "session") {
      const had = name;   // (none when this page ended it itself: nothing more to do)
      name = m.name;
      if (m.name) { waiting?.(m.name); waiting = null; }
      else if (had && Cast.screen?.chromecast) { Cast.end(); toast("Stopped casting"); }
    } else if (m.type === "error") toast(m.message || "The Chromecast couldn't play that", 5000);
    else if (m.type === "state" && Cast.screen?.chromecast) {
      // the Chromecast moved on to the next queued video by itself
      const at = m.url ? queued.find((q) => q.url === m.url) : null;
      if (at && at.idx !== i) {
        i = at.idx;
        Cast.push({ video: list[i], pos: 0, dur: m.duration || list[i].duration || 0, playing: true, volume: Cast.state.volume ?? 100, live: false });
        queued = queued.filter((q) => q.idx >= i);
        started(list[i], { captions: at.captions });
        topUp();
        return;
      }
      if (m.ended) {
        if (i + 1 < list.length) { i++; loadCurrent(0); } else { Cast.push({ ...Cast.state, playing: false }); toast("That's the end of the list"); }
      } else if (m.state !== "idle") { Cast.push(st(m)); if (m.state === "playing") skip(m.time || 0); }
    }
  });
  return {
    screen,
    // the chooser, then the session (resolves when the Chromecast is connected)
    connect() {
      if (name) return Promise.resolve(name);
      return new Promise((resolve, reject) => {
        waiting = resolve;
        CastBackend.start().catch(reject);
        setTimeout(() => { if (waiting === resolve) { waiting = null; reject(new Error("No Chromecast chosen")); } }, 90000);
      });
    },
    async play(videos, index, at) { list = videos; i = index; await loadCurrent(at); },
    // the subtitles on offer for what's on, and the one showing (0: none)
    captions: () => captions, get captionsOn() { return capOn; },
    setCaptions(id) { capOn = id; CastBackend.captions(id); },
    async cmd(c) {
      if (c.cmd === "pause") CastBackend.pause();
      else if (c.cmd === "resume") CastBackend.play();
      else if (c.cmd === "seek") CastBackend.seek(c.at != null ? c.at : Math.max(0, (Cast.state.pos || 0) + (c.by || 0)));
      else if (c.cmd === "next") { if (i + 1 < list.length) { i++; await loadCurrent(0); } else toast("That's the end of the list"); }
      else if (c.cmd === "previous") { if ((Cast.state.pos || 0) < 5 && i > 0) i--; await loadCurrent(0); }
      else if (c.cmd === "volume") CastBackend.volume(Math.max(0, Math.min(100, c.level != null ? c.level : (Cast.state.volume ?? 100) + (c.by || 0))) / 100);
      else if (c.cmd === "stop") { name = null; CastBackend.end(); }
    },
    stop() { const had = name; name = null; list = []; queued = []; segs = []; if (had) CastBackend.end(); },
    leave() { const had = name; name = null; list = []; queued = []; segs = []; if (had) CastBackend.leave(); },
  };
})();

async function renderRemote(tok, sid) {
  let sc;
  try { sc = sid === "chromecast" ? (Cast.screen?.chromecast ? Cast.screen : null) : (await api("/api/tv/screens")).screens.find((x) => x.id === sid); } catch (e) { view.innerHTML = failed(e); return; }
  if (stale(tok)) return;
  if (!sc) { view.innerHTML = '<div class="empty">That screen isn\'t open any more. Open Encore TV on it, then cast again.</div>'; return; }
  Cast.start(sc, sc.state);
  let st = Cast.state, rm = null;
  const cmd = Cast.cmd;
  view.innerHTML = `<div class="remote">
    <p class="muted small">${svg("cast")} Playing on <b>${esc(sc.name)}</b></p>
    <div class="remote-art"><img id="r-art" alt=""></div>
    <h1 id="r-title" class="w-title"></h1><div id="r-sub" class="muted"></div><div id="r-now" class="remote-now" hidden></div>
    <div class="remote-bar"><input id="r-seek" type="range" min="0" max="100" value="0" aria-label="Seek" class="remote-seek"><div id="r-marks" class="remote-marks"></div></div>
    <div class="remote-time"><span id="r-pos">0:00</span><span id="r-dur">0:00</span></div>
    <div class="remote-row remote-transport">
      <button class="ctl-btn big" id="r-prev" aria-label="Previous">${svg("prevch")}</button>
      <button class="ctl-btn big" id="r-back" aria-label="Back 10 seconds">−10</button>
      <button class="ctl-btn big" id="r-play" aria-label="Play or pause"></button>
      <button class="ctl-btn big" id="r-fwd" aria-label="Forward 10 seconds">+10</button>
      <button class="ctl-btn big" id="r-next" aria-label="Next video">${svg("next")}</button>
    </div>
    <div class="remote-jumps" id="r-jumps" hidden>${[[-300, "−5 min"], [-60, "−1 min"], [60, "+1 min"], [300, "+5 min"]].map(([by, t]) => `<button class="btn" data-jump="${by}">${t}</button>`).join("")}</div>
    <div class="remote-tabs" id="r-tabs" role="tablist" hidden><button class="btn" role="tab" data-tab="chat">Chat</button><button class="btn" role="tab" data-tab="chapters"></button></div>
    <div class="tw-chat" id="r-chat" hidden>
      <div class="remote-chat-btns"><button class="btn" id="r-chat-tv">Chat on TV</button><button class="btn" id="r-chat-full" aria-pressed="false">Full screen</button><button class="btn" id="r-chat-pop" hidden>Pop out</button></div>
      <div class="tw-chat-list" tabindex="0" aria-label="Chat"></div></div>
    <div class="remote-chapters" id="r-chapters" hidden></div>
    <button class="btn remote-keys" id="r-keys" hidden>TV buttons</button>
    <div class="remote-row">
      <button class="btn" id="r-voldn" aria-label="Volume down">${svg("volume")} −</button>
      <span id="r-vol" class="muted small"></span>
      <button class="btn" id="r-volup" aria-label="Volume up">${svg("volume")} +</button>
      ${sc.chromecast && CastBackend.queueable() ? `<button class="btn" id="r-cc" aria-label="Subtitles">${svg("cc")} Subtitles</button>` : ""}
    </div>
    ${sc.chromecast ? "" : `<div class="remote-pad" role="group" aria-label="${esc(sc.name)}'s arrows">
      <button class="ctl-btn big" data-key="up" aria-label="Up">${svg("up")}</button><button class="ctl-btn big" data-key="left" aria-label="Left">${svg("left")}</button>
      <button class="ctl-btn big r-ok" data-key="ok" aria-label="OK">OK</button><button class="ctl-btn big" data-key="right" aria-label="Right">${svg("right")}</button>
      <button class="ctl-btn big" data-key="down" aria-label="Down">${svg("down")}</button></div>
    <div class="remote-row"><button class="btn" data-key="back" aria-label="Back on ${esc(sc.name)}">${svg("left")} Back</button>
      <button class="btn" id="r-audio" data-tracks="audio" hidden>${svg("audio")} Audio</button><button class="btn" id="r-subs" data-tracks="text" hidden>${svg("cc")} Subtitles</button></div>`}
    ${sc.chromecast ? "" : `<form class="remote-type" id="r-type" autocomplete="off" role="search"><label class="muted small" id="r-type-l" for="r-text"></label>
      <input class="field" id="r-text" type="text" enterkeyhint="search" autocomplete="off" autocapitalize="off" spellcheck="false"></form>`}
    ${sc.chromecast ? "" : `<div class="remote-row"><button class="btn" id="r-sleep">${svg("clock")} <span id="r-sleep-t">Sleep timer</span></button></div>`}
    <div class="remote-row"><button class="btn" id="r-sync" aria-label="Reconnect to the screen">${svg("cast")} Reconnect</button><button class="btn" id="r-here">Continue here</button></div>
    <div class="remote-row"><button class="btn" id="r-leave" aria-label="Disconnect this phone; the video keeps playing on the screen">Leave it playing</button><button class="btn danger" id="r-stop">Stop casting</button></div>
    <p id="r-lost" class="muted small" hidden></p></div>`;
  let marksFor = null, marks = [], chatFor = null, heard = { pos: null, at: 0 };
  let chapters = [], tab = "chat", keys = false, stream = false, nowChapter = -2;   // (a Twitch stream's)
  // a stream's jump just asked for: a report the TV sent before it got there doesn't take the place back (5 s at most)
  let sought = null;
  const settle = () => {
    if (!sought) return;
    const gone = (Date.now() - sought.at) / 1000;
    if (gone > 5 || (st.pos !== sought.to && st.pos >= sought.to - 3 && st.pos <= sought.to + gone + 3)) sought = null;
    else st.pos = sought.to;
  };
  // where the TV is now: moved on from its last report while it plays
  const nowAt = () => {
    settle();
    if (st.pos !== heard.pos) heard = { pos: st.pos, at: Date.now() };
    return (st.pos || 0) + (st.playing ? (Date.now() - heard.at) / 1000 : 0);
  };
  function drawChat(v) {
    const box = $("#r-chat"), id = v.type === "twitch" ? v.id : null;
    if (!box || id === chatFor) return;
    chatFor = id; chapters = []; nowChapter = -2; keys = false;
    $("#r-chapters").innerHTML = "";
    if (id) loadChapters(id);
    const list = document.createElement("div");   // (a new list: the old one's reading stops with it)
    list.className = "tw-chat-list"; list.tabIndex = 0; list.setAttribute("aria-label", "Chat");
    box.querySelector(".tw-chat-list").replaceWith(list);
    if (id) twitchChat(list, id.slice(3), () => (chatFor === id ? nowAt() : null));
  }
  // a stream's chapters: the one playing, marks on the bar, and a list to jump from, beside the chat
  async function loadChapters(id) {
    let got = [];
    try { got = (await api(`/api/tv/twitch/video/${enc(id.slice(3))}`)).chapters || []; } catch { return; }
    if (chatFor !== id || !$("#r-chapters")) return;
    chapters = got; nowChapter = -2;
    $("#r-chapters").innerHTML = chapters.map((c, i) => `<button data-chapter="${i}"><span>${fmtTime(c.start)}</span><b>${esc(c.title)}</b></button>`).join("");
    for (const b of $("#r-chapters").children) b.onclick = () => seekTo(chapters[+b.dataset.chapter].start);
    draw();
  }
  const chapterAt = (at) => chapters.reduce((found, c, i) => (at >= c.start ? i : found), -1);
  function seekTo(at) {
    st.pos = Math.max(0, Math.min(Math.floor(at), Math.floor(st.dur || at)));
    heard = { pos: st.pos, at: Date.now() };
    sought = { to: st.pos, at: Date.now() };
    cmd({ cmd: "seek", at: st.pos });
    draw();
  }
  // back to this chapter's start; within its first 5 s, to the one before
  function stepChapter(by) {
    const at = nowAt(), i = chapterAt(at);
    if (by > 0) { if (chapters[i + 1]) seekTo(chapters[i + 1].start); return; }
    seekTo(i < 0 ? 0 : at - chapters[i].start > 5 || !i ? chapters[i].start : chapters[i - 1].start);
  }
  function drawStream(at) {
    const i = chapterAt(at), list = chapters.length > 0, shown = list ? tab : "chat";
    $("#r-now").hidden = i < 0; $("#r-now").textContent = chapters[i]?.title || "";
    $("#r-jumps").hidden = !stream;
    $("#r-tabs").hidden = !stream || !list;
    $("#r-chat").hidden = !stream || shown !== "chat";
    $("#r-chapters").hidden = !stream || shown !== "chapters";
    for (const b of $("#r-tabs").children) b.setAttribute("aria-selected", String(b.dataset.tab === shown));
    $('#r-tabs [data-tab="chapters"]').textContent = `Chapters (${chapters.length})`;
    if (i !== nowChapter) { nowChapter = i; [...$("#r-chapters").children].forEach((b, n) => b.toggleAttribute("aria-current", n === i)); }
    const byChapter = stream && chapters.length > 1;
    $("#r-prev").hidden = $("#r-next").hidden = stream && !byChapter;
    $("#r-prev").setAttribute("aria-label", byChapter ? "Previous chapter" : "Previous");
    $("#r-next").setAttribute("aria-label", byChapter ? "Next chapter" : "Next video");
    // the TV's arrows and typing: tucked away while a stream plays, unless asked for or the TV opens a text box
    const tucked = stream && !keys && !Cast.text;
    $("#r-keys").hidden = !stream; $("#r-keys").setAttribute("aria-expanded", String(!tucked));
    for (const el of view.querySelectorAll(".remote-pad, .remote-pad + .remote-row, .remote-type")) el.hidden = tucked;
  }
  // SponsorBlock on the remote's bar, in its colours (the kinds this profile skips or offers)
  async function loadMarks(id) {
    marksFor = id; marks = [];
    if (!/^[\w-]{11}$/.test(String(id))) return drawMarks();   // (only a YouTube video has SponsorBlock: not a movie,
    // an episode, a Live TV channel or a recording)
    try {
      const p = { ...SB_DEFAULTS, ...(state.me?.settings?.sponsorblock || {}) };
      const items = (await api(`/api/tv/segments/${enc(id)}`)).items || [];
      if (marksFor !== id) return;
      marks = p.markers === false ? [] : items.filter((x) => (p[x.category] || "off") !== "off");
    } catch { /* none */ }
    drawMarks();
  }
  function drawMarks() {
    const box = $("#r-marks"); if (!box) return;
    const d = st.dur || 0;
    if (stream) { box.innerHTML = d ? chapters.slice(1).map((c) => `<i class="ch" style="left:${(c.start / d) * 100}%" title="${esc(c.title)}"></i>`).join("") : ""; return; }
    box.innerHTML = d && !st.live ? marks.map((x) => `<i style="left:${(x.start / d) * 100}%;width:${x.start === x.end ? 0.8 : ((x.end - x.start) / d) * 100}%;background:${SB[x.category]?.[1] || "#fff"}" title="${esc(SB[x.category]?.[0] || x.category)}"></i>`).join("") : "";
  }
  const draw = () => {
    settle();
    const v = st.video || {};
    stream = v.type === "twitch";
    view.querySelector(".remote").classList.toggle("stream", stream);
    drawChat(v);
    if (v.id && v.id !== marksFor) loadMarks(v.id); else drawMarks();
    $("#r-title").textContent = v.title || "Nothing playing yet";
    $("#r-sub").textContent = castSub(v);
    const art = $("#r-art"); if (v.thumb && art.dataset.src !== v.thumb) { art.dataset.src = v.thumb; art.src = img(v.thumb, 544); }
    if (!rm?.dragging) { $("#r-seek").max = String(Math.max(1, Math.floor(st.dur || 0))); $("#r-seek").value = String(Math.floor(st.pos || 0)); }
    $("#r-pos").textContent = st.live ? "LIVE" : fmtTime(st.pos || 0); $("#r-dur").textContent = st.live ? "" : fmtTime(st.dur || 0);
    $("#r-seek").hidden = !!st.live;
    drawStream(rm?.dragging ? +$("#r-seek").value : nowAt());
    $("#r-play").innerHTML = svg(st.playing ? "pause" : "play");
    for (const b of view.querySelectorAll("[data-tracks]")) b.hidden = v.type !== "addon";   // (a movie's or an episode's: the TV's own menu)
    $("#r-vol").textContent = st.volume != null ? `Volume ${Math.round(st.volume)}` : "";
    const sl = $("#r-sleep-t"); if (sl) sl.textContent = !st.sleep ? "Sleep timer" : st.sleep.mode === "end" ? "Sleep: at the end of this one" : `Sleep: ${Math.ceil((st.sleep.left || 0) / 60)} min left`;
    const lost = $("#r-lost"); lost.hidden = !Cast.lost; lost.textContent = Cast.lost ? `Reconnecting to ${sc.name}… (what's on keeps playing)` : "";
  };
  draw();
  // a stream's time and chapter move on by themselves between the TV's reports
  const ticking = setInterval(() => {
    if (!$("#r-chapters")?.isConnected) return clearInterval(ticking);
    if (!stream || !st.playing || rm?.dragging) return;
    const at = Math.min(nowAt(), st.dur || Infinity);
    $("#r-pos").textContent = fmtTime(at); $("#r-seek").value = String(Math.floor(at)); drawStream(at);
  }, 1000);
  // Type with your phone: always here; when the TV opens a text box it says which, has what's in it, and gets the keyboard
  // (letters go as you type; Enter is Enter there). Nothing open on the TV: what you type opens its Search, as you type
  const tbox = $("#r-text");
  if (tbox) {
    let field = null, tt = 0;
    const drawText = (t) => {
      if (!$("#r-text")) return offText();
      const was = field;
      field = t?.field || null;
      $("#r-type-l").textContent = t ? `Typing on ${sc.name}: ${t.label}` : `Type on ${sc.name}`;
      tbox.placeholder = t ? t.label : "Type to search there";
      tbox.type = t?.kind === "password" ? "password" : "text";
      if (field && field !== was) {
        tbox.value = t.value || "";
        tbox.focus({ preventScroll: true });
        try { window.EncoreTVAndroid?.showKeyboard?.(); } catch { /* an older app */ }
      } else if (!field && was) tbox.value = "";
    };
    const offText = Cast.onText(drawText);
    drawText(Cast.text);
    const send = (enter = false) => cmd({ cmd: "type", text: tbox.value.slice(0, 300), ...(field ? { field } : {}), ...(enter ? { enter: true } : {}) });
    tbox.oninput = () => { clearTimeout(tt); tt = setTimeout(send, 120); };
    $("#r-type").onsubmit = (e) => { e.preventDefault(); clearTimeout(tt); send(true); if (!field) tbox.value = ""; tbox.blur(); };
  }
  TypeNote.tell();   // (in front now: no notification)
  // play/pause, next, volume, seek, Reconnect, Leave it playing, Stop casting, Continue here: shared (web-shared/screens.js)
  rm = wireRemote({ sc, get st() { return st; }, set st(v) { st = v; }, draw, fmtTime,
    here: async (v, at) => {
      if (!v) return;
      if (v.type === "addon") return Titles.cast(v, at);   // a movie or an episode: here, from where the TV was
      if (v.type === "twitch") { await Player.openTwitch(v.id, { start: at, force: true }); location.hash = `#/play/${enc(v.id)}`; return; }
      if (v.type === "livetv" || /^lt:/.test(v.id)) { location.hash = `#/play/${enc(v.id)}`; return; }   // a channel: its page tunes in (casting's ended)
      await Player.open(v.id, { start: at, force: true }); location.hash = `#/watch/${enc(v.id)}?here=1`;
    } });
  $("#r-back").onclick = () => (stream ? seekTo(nowAt() - 10) : cmd({ cmd: "seek", by: -10 }));
  $("#r-prev").onclick = () => (stream ? stepChapter(-1) : cmd({ cmd: "previous" }));   // (back to the start; at its start, the one before)
  $("#r-next").onclick = () => (stream ? stepChapter(1) : cmd({ cmd: "next" }));
  for (const b of view.querySelectorAll("#r-jumps [data-jump]")) b.onclick = () => seekTo(nowAt() + Number(b.dataset.jump));
  for (const b of view.querySelectorAll("#r-tabs [data-tab]")) b.onclick = () => { tab = b.dataset.tab; drawStream(nowAt()); };
  $("#r-keys").onclick = () => { keys = !keys; drawStream(nowAt()); };
  $("#r-chat-tv").onclick = () => { cmd({ cmd: "chat" }); toast(`Chat on ${sc.name}: switched`); };
  const fullChat = (on) => {
    view.querySelector(".remote").classList.toggle("chat-full", on);
    $("#r-chat-full").textContent = on ? "Close" : "Full screen";
    $("#r-chat-full").setAttribute("aria-pressed", String(on));
    const list = $("#r-chat .tw-chat-list"); list.scrollTop = list.scrollHeight;
  };
  $("#r-chat-full").onclick = () => fullChat($("#r-chat-full").getAttribute("aria-pressed") !== "true");
  // (the app on a phone: the chat in a small window over other apps)
  $("#r-chat-pop").hidden = typeof window.EncoreTVAndroid?.popChat !== "function" || !!window.EncoreTVAndroid.isTV?.();
  $("#r-chat-pop").onclick = () => { fullChat(true); window.EncoreTVAndroid.popChat(); };
  // dragging: the chapter at the thumb
  $("#r-seek").addEventListener("input", () => { if (stream) drawStream(+$("#r-seek").value); });
  // the TV's arrows, OK and Back, as its own remote (the UI audit's Q8); Audio and Subtitles open its menu, to pick in with them
  for (const b of view.querySelectorAll(".remote [data-key]")) b.onclick = () => cmd({ cmd: "key", key: b.dataset.key });
  // a TV app that lists them (its screen's state): picked here, on the phone (the owner's pick, 2026-11-07); else its own menu
  for (const b of view.querySelectorAll(".remote [data-tracks]")) b.onclick = () => {
    const kind = b.dataset.tracks, name = kind === "audio" ? "Audio" : "Subtitles", tr = st?.tracks, list = tr?.[kind];
    if (Array.isArray(list) && (list.length || kind === "text")) {
      const pick = (i, label) => { cmd({ cmd: "tracks", kind, pick: i }); toast(`${name} on ${sc.name}: ${label}`); };
      const off = kind === "text" ? [{ label: list.length ? "Off" : "Off (this version has none)", icon: tr.textOff ? "check" : "blank", run: () => pick(-1, "Off") }] : [];
      Menu.show(`<div class="menu-title">${name} on ${esc(sc.name)}</div>`,
        [...off, ...list.map((t, i) => ({ label: t.label, icon: t.on && !(kind === "text" && tr.textOff) ? "check" : "blank", run: () => pick(i, t.label) }))]);
      return;
    }
    cmd({ cmd: "tracks", kind });
    toast(`${name} is open on ${sc.name}: pick with the arrows and OK`);
  };
  $("#r-fwd").onclick = () => (stream ? seekTo(nowAt() + 10) : cmd({ cmd: "seek", by: 10 }));
  // (the bar let go of: wireRemote sends the seek)
  $("#r-seek").addEventListener("change", () => { if (stream) { sought = { to: +$("#r-seek").value, at: Date.now() }; st.pos = sought.to; draw(); } });
  if ($("#r-sleep")) $("#r-sleep").onclick = () => Menu.show(`<div class="menu-head"><div><div class="t-title">Sleep timer on ${esc(sc.name)}</div>
    <div class="t-sub">The sound fades out, the video pauses and the screen goes black. Any button on the TV's remote brings it back.</div></div></div>`,
    [["off", "Off"], ["end", "At the end of this episode or video"], ["15", "15 minutes"], ["30", "30 minutes"], ["60", "1 hour"], ["90", "1 hour 30 minutes"]]
      .map(([k, name]) => ({ label: name, icon: "clock", run: () => { cmd({ cmd: "sleep", value: k }); toast(k === "off" ? "Sleep timer off" : `Sleep timer: ${name.toLowerCase()}`); } })));
  if ($("#r-cc")) $("#r-cc").onclick = () => {
    const list = ChromeRun.captions();
    if (!list.length) return toast("This video has no subtitles");
    Menu.show('<div class="menu-title">Subtitles on the Chromecast</div>', [
      { label: "Off", icon: ChromeRun.captionsOn ? "blank" : "check", run: () => ChromeRun.setCaptions(0) },
      ...list.map((c) => ({ label: c.name || c.lang, icon: ChromeRun.captionsOn === c.id ? "check" : "blank", run: () => ChromeRun.setCaptions(c.id) }))]);
  };
}

// ---------------------------------------------------------------- layouts
// Per device (a TV and a phone on one profile differ), so in localStorage, not the profile.
// "auto": 10-foot on TV boxes, otherwise desktop or app by screen width (the CSS decides).
const Layout = (() => {
  const KEY = "tv.layout";
  const NAMES = { auto: "Automatic", desktop: "Desktop", app: "App (phone and tablet)", tv: "10-foot (TV)",
    compact: "Compact list", rows: "Rows (streaming-app style)", text: "Text only (low data)" };
  let zoom = 1;
  const chosen = () => { const v = store.get(KEY, "auto"); return NAMES[v] ? v : "auto"; };
  const resolve = (v = chosen()) => (v === "auto" ? (tvMode ? "tv" : "") : v);
  // Size (Account, under Layout; the owner, 2026-11-05: "the items look too big"): 70% to 130% of 10-foot's own, on this device
  const SIZE = "tv.uiSize", SIZE_MIN = 0.7, SIZE_MAX = 1.3;
  const size = () => { const v = Number(store.get(SIZE, 1)); return v >= SIZE_MIN && v <= SIZE_MAX ? Math.round(v * 20) / 20 : 1; };
  function apply() {
    const l = resolve();
    if (l) document.body.dataset.layout = l; else delete document.body.dataset.layout;
    document.documentElement.classList.toggle("tv-layout", l === "tv");
    // 10-foot is drawn for 960 × 540 and scaled to the screen, so it looks the same on any TV; then the size picked
    zoom = l === "tv" ? Math.max(1, Math.min(4, innerHeight / 540)) * size() : 1;
    document.documentElement.style.zoom = zoom === 1 ? "" : String(zoom);
    Desk.apply();
  }
  addEventListener("resize", () => { if (resolve() === "tv") apply(); });
  return {
    apply, NAMES, chosen, get zoom() { return zoom; }, size, SIZE_MIN, SIZE_MAX,
    set(v) { store.set(KEY, v); apply(); },
    setSize(v) { store.set(SIZE, Math.round(Math.max(SIZE_MIN, Math.min(SIZE_MAX, v)) * 20) / 20); apply(); },
    current: () => resolve() || (matchMedia("(max-width: 899px)").matches ? "app" : "desktop"),
  };
})();

// ------------------------------------------------------------------- boot
Layout.apply();
CC.apply();
document.body.classList.toggle("native", !!NativeEngine);
if ("serviceWorker" in navigator && !window.EncoreTVAndroid) {
  const had = !!navigator.serviceWorker.controller;
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
  // a new version of the page was installed: use it now (at once if nothing's playing), not on the next visit
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!had) return;
    if (!Player.current || Player.engine.paused) location.reload();
    else toast("Encore TV was updated", 10000, { label: "Reload", run: () => location.reload() });
  });
}
Gate.check();
