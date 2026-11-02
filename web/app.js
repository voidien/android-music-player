"use strict";
// Encore - frontend. No build step, no dependencies.
const APP_VERSION = "0.2.79";   // must match server/app.py and sw.js (tools/build_installer.py checks)

const { esc, enc, fmtBytes, fmtTime, store, Features, PageErrors } = EncoreCore;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
// A TV box: the Android app says so, or the browser has no mouse or touch (arrow keys and OK only)
const tvMode = (() => { try { return !!window.EncoreAndroid?.isTV?.(); } catch { return false; } })() ||
  matchMedia("(hover: none) and (pointer: none)").matches;
const view = $("#view");
const songs = (n) => `${n} song${n === 1 ? "" : "s"}`;
const fmtLong = (s) => { const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h} hr ${m} min` : `${m} min`; };
// per-profile keys, so two people sharing a tablet keep their own queue and saved songs
const ukey = (k) => `u${state.me ? state.me.id : 0}:${k}`;

// ------------------------------------------------------------------ icons
const ICONS = {
  play: '<path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.6-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"/>',
  pause: '<rect x="6.5" y="5" width="4" height="14" rx="1.2"/><rect x="13.5" y="5" width="4" height="14" rx="1.2"/>',
  prev: '<rect x="5" y="5" width="2.6" height="14" rx="1"/><path d="M19 6.2v11.6a1 1 0 0 1-1.55.83L9.3 13.03a1.2 1.2 0 0 1 0-2.06l8.15-5.6A1 1 0 0 1 19 6.2z"/>',
  next: '<rect x="16.4" y="5" width="2.6" height="14" rx="1"/><path d="M5 6.2v11.6a1 1 0 0 0 1.55.83l8.15-5.6a1.2 1.2 0 0 0 0-2.06L6.55 5.37A1 1 0 0 0 5 6.2z"/>',
  shuffle: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M3 7h3.5c4 0 6 10 10 10H21M3 17h3.5c1.6 0 2.8-1.6 3.9-3.6M13.6 9.6C14.7 8.1 15.6 7 17 7h4M18 4l3 3-3 3M18 14l3 3-3 3"/>',
  repeat: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4"/>',
  repeat1: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4"/><text x="12" y="14.6" font-size="7.5" font-weight="700" text-anchor="middle" fill="currentColor" stroke="none" font-family="system-ui,sans-serif">1</text>',
  vol: '<path d="M4 9.5v5a1 1 0 0 0 1 1h3l4.3 3.6a.8.8 0 0 0 1.3-.6V5.5a.8.8 0 0 0-1.3-.6L8 8.5H5a1 1 0 0 0-1 1z"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12"/>',
  vollow: '<path d="M4 9.5v5a1 1 0 0 0 1 1h3l4.3 3.6a.8.8 0 0 0 1.3-.6V5.5a.8.8 0 0 0-1.3-.6L8 8.5H5a1 1 0 0 0-1 1z"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M16.5 8.5a5 5 0 0 1 0 7"/>',
  mute: '<path d="M4 9.5v5a1 1 0 0 0 1 1h3l4.3 3.6a.8.8 0 0 0 1.3-.6V5.5a.8.8 0 0 0-1.3-.6L8 8.5H5a1 1 0 0 0-1 1z"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M16.5 9.5l5 5M21.5 9.5l-5 5"/>',
  up: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M6 15l6-6 6 6"/>',
  down: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M6 9l6 6 6-6"/>',
  moon: '<path d="M20.3 14.6A8.2 8.2 0 0 1 9.4 3.7a8.6 8.6 0 1 0 10.9 10.9z"/>',
  more: '<circle cx="12" cy="5.5" r="1.9"/><circle cx="12" cy="12" r="1.9"/><circle cx="12" cy="18.5" r="1.9"/>',
  grip: '<circle cx="9" cy="6" r="1.6"/><circle cx="15" cy="6" r="1.6"/><circle cx="9" cy="12" r="1.6"/><circle cx="15" cy="12" r="1.6"/><circle cx="9" cy="18" r="1.6"/><circle cx="15" cy="18" r="1.6"/>',
  heart: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M12 20s-7.5-4.6-7.5-10.1A4.4 4.4 0 0 1 12 7.3a4.4 4.4 0 0 1 7.5 2.6C19.5 15.4 12 20 12 20z"/>',
  heartOn: '<path d="M12 20s-7.5-4.6-7.5-10.1A4.4 4.4 0 0 1 12 7.3a4.4 4.4 0 0 1 7.5 2.6C19.5 15.4 12 20 12 20z"/>',
  home: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M4 11l8-6.5 8 6.5V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="currentColor" stroke-width="2.2"/><path stroke="currentColor" stroke-width="2.4" stroke-linecap="round" d="M15.5 15.5L20 20"/>',
  library: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M5 4v16M9.5 4v16"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M13.5 4.8l3.6-1 3.4 15.8-3.6.9z"/>',
  queueNext: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M4 6h12M4 11h12M4 16h7"/><path d="M15 14v6l5-3z"/>',
  queueAdd: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M4 6h12M4 11h12M4 16h7M17 14v6M14 17h6"/>',
  radio: '<circle cx="12" cy="12" r="2.2"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M7.8 7.8a6 6 0 0 0 0 8.4M16.2 7.8a6 6 0 0 1 0 8.4M5 5a10 10 0 0 0 0 14M19 5a10 10 0 0 1 0 14"/>',
  plList: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M4 6h11M4 11h11M4 16h7"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M18 13v7M14.5 16.5h7"/>',
  server: '<rect x="4" y="4" width="16" height="6.5" rx="1.5" fill="none" stroke="currentColor" stroke-width="2"/><rect x="4" y="13.5" width="16" height="6.5" rx="1.5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="8" cy="7.2" r="1.1"/><circle cx="8" cy="16.7" r="1.1"/>',
  phone: '<rect x="6.5" y="2.5" width="11" height="19" rx="2.2" fill="none" stroke="currentColor" stroke-width="2"/><path stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M10.5 18.5h3"/>',
  download: '<path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>',
  album: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="12" cy="12" r="2.2"/>',
  artist: '<circle cx="12" cy="8.5" r="4" fill="none" stroke="currentColor" stroke-width="2"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M4.5 20a7.5 7.5 0 0 1 15 0"/>',
  link: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>',
  trash: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>',
  close: '<path stroke="currentColor" stroke-width="2.2" stroke-linecap="round" d="M6 6l12 12M18 6L6 18"/>',
  history: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M4 12a8 8 0 1 0 2.4-5.7M4 4.5v3.8h3.8M12 8v4.5l3 2"/>',
  edit: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M4 20h4L19 9l-4-4L4 16z"/>',
  arrowUp: '<path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 19V5M6 11l6-6 6 6"/>',
  left: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M15 6l-6 6 6 6"/>',
  follow: '<circle cx="10" cy="8.5" r="3.8" fill="none" stroke="currentColor" stroke-width="2"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M3.5 19.5c.8-3.4 3.4-5.2 6.5-5.2 1.3 0 2.5.3 3.5.9M18.5 13v6M15.5 16h6"/>',
  following: '<circle cx="10" cy="8.5" r="3.8" fill="none" stroke="currentColor" stroke-width="2"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M3.5 19.5c.8-3.4 3.4-5.2 6.5-5.2 1.3 0 2.5.3 3.5.9M15.3 16.6l2 2 3.6-4"/>',
  cast: '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M3 17a4 4 0 0 1 4 4M3 13a8 8 0 0 1 8 8M3 9a12 12 0 0 1 12 12"/><path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M6 5h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1h-3"/>',
  right: '<path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M9 6l6 6-6 6"/>',
};
const svg = (name) => `<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">${ICONS[name] || ""}</svg>`;
function setIcon(el, name) {
  if (!el || el.dataset.cur === name) return;
  el.dataset.cur = name; el.innerHTML = svg(name);
}
const drawIcons = (root = document) => $$("[data-icon]", root).forEach((b) => setIcon(b, b.dataset.icon));
drawIcons();

// ------------------------------------------------------------ networking
// Server reachability. Don't trust navigator.onLine: with a VPN like Tailscale running,
// airplane mode leaves the phone "online" and requests just hang.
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
      catch { /* still unreachable */ } finally { clearTimeout(t); }
      probe();
    }, 8000);
  }
  async function verify() {
    const c = new AbortController(), t = setTimeout(() => c.abort(), 3500);
    try { const r = await fetch("/healthz", { cache: "no-store", signal: c.signal }); set(r.ok); return r.ok; }
    catch { set(false); return false; } finally { clearTimeout(t); }
  }
  return { ok: () => ok, up: () => set(true), down: () => set(false), verify, onChange: (f) => listeners.add(f) };
})();
const isOnline = () => navigator.onLine && Net.ok();

async function api(path, opts = {}) {
  const { timeout = 15000, body, ...rest } = opts;
  const c = new AbortController(), t = setTimeout(() => c.abort(), timeout);
  let r;
  try {
    const headers = { "Content-Type": "application/json", ...(Net.ok() ? {} : { "X-Prefer-Cache": "1" }) };
    r = await fetch(path, { headers, ...rest, body: body === undefined ? undefined : JSON.stringify(body), signal: c.signal });
  } catch {
    Net.down();
    throw new Error("Can't reach your server");
  } finally { clearTimeout(t); }
  if (r.headers.get("X-Offline")) Net.down(); else Net.up();
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && !path.startsWith("/api/auth/")) { Gate.signedOut(); throw new Error("Please sign in again"); }
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function toast(msg, ms = 2600) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), ms);
}



// Art goes through the server (no direct requests to Google from your devices)
const img = (url, size = 226) => (url ? `/api/img?u=${enc(url)}&s=${size}` : "/logo.svg");
document.addEventListener("error", (e) => {
  const el = e.target; if (el.tagName !== "IMG") return;
  if (el.src.endsWith("/logo.svg")) { el.style.visibility = "hidden"; return; }
  el.classList.add("fallback"); el.src = "/logo.svg";
}, true);
document.addEventListener("load", (e) => {
  const el = e.target; if (el.tagName !== "IMG") return;
  el.style.visibility = "";
  if (!el.src.endsWith("/logo.svg")) el.classList.remove("fallback");
}, true);

const artistNames = (t) => (t.artists || []).map((a) => a.name).join(", ");
const artistLinks = (t) => (t.artists || []).map((a) => a.id ? `<a href="#/artist/${enc(a.id)}">${esc(a.name)}</a>` : esc(a.name)).join(", ");
const trackSub = (t, withAlbum = true) => {
  const parts = [artistLinks(t)];
  if (withAlbum && t.album?.name) parts.push(t.album.id ? `<a href="#/album/${enc(t.album.id)}">${esc(t.album.name)}</a>` : esc(t.album.name));
  return parts.filter(Boolean).join(" • ");
};

// ------------------------------------------------------------------ state
const state = {
  me: null,
  likes: new Set(),
  server: {},       // videoId -> format, songs downloaded to the server
  playlists: [],    // this profile's own playlists
  youtube: null,    // signed-in YouTube library (playlists)
  follows: new Map(),   // artist id -> {id, name, thumb}: the artists this profile follows
  albums: new Map(),    // album id -> {id, title, artists, thumb, year}: whole albums this profile saved (their heart)
};
const settings = () => state.me?.settings || {};
// ------------------------------------------------------------- Android app
// Inside the Encore Android app, songs play in the app's own music player, so they keep
// going with the screen off and show in the notification, on the lock screen and in
// Android Auto. NativeAudio stands in for the <audio> element and forwards to that player.
const NativeAudio = window.EncoreAndroid ? (() => {
  const B = window.EncoreAndroid;
  const ls = {}, waiting = new Map(), vizWaiting = [];
  const tap = { freq: new Uint8Array(512), wave: new Uint8Array(1024).fill(128), rate: 44100 };
  let vizOn = false, vizWant = false;
  let src = "", cur = null, pos = 0, dur = NaN, paused = true, ended = false, buffering = false, playingSent = false;
  let ready = 0, err = null, vol = 1, muted = false, seekAt = 0, seq = 0;
  const fire = (t) => (ls[t] || []).slice().forEach((f) => { try { f({ type: t }); } catch (e) { console.error(e); } });
  const abs = (u) => new URL(u, location.href).href;
  const item = (t) => t && ({
    id: t.id, url: abs(Device.url(t.id) || streamUrl(t.id)), title: t.title || "", artist: artistNames(t),
    album: t.album?.name || "", art: t.thumb ? abs(img(t.thumb, 544)) : "", duration: t.duration || 0,
    track: JSON.stringify((({ src, ...rest }) => rest)(t)),
  });
  const send = (fn, data) => { try { B[fn](JSON.stringify(data)); } catch (e) { console.warn("native", fn, e); } };
  const reset = () => { pos = 0; dur = NaN; ended = false; buffering = false; playingSent = false; ready = 0; err = null; };
  function onState(s) {
    if (s.id !== cur) return;                       // about a song we've already moved on from
    if (s.dur > 0 && !(dur > 0)) { dur = s.dur; ready = 4; fire("loadedmetadata"); fire("durationchange"); }
    if (s.error) {
      if (!err) { err = { code: s.code || 2, message: s.error }; ready = 0; paused = true; fire("error"); }
      return;
    }
    if (s.pwr && paused && !s.ended) { paused = false; playingSent = false; fire("play"); }
    if (!s.pwr && !paused) { paused = true; playingSent = false; fire("pause"); }
    if (s.buffering && !buffering && !paused) { buffering = true; playingSent = false; fire("waiting"); }
    if (!s.buffering) buffering = false;
    if (!paused && !buffering && ready && !playingSent) { playingSent = true; fire("playing"); }
    if (Date.now() - seekAt > 800 && Math.abs(s.pos - pos) > 0.05) { pos = s.pos; fire("timeupdate"); }
    if (s.ended && !ended) { ended = true; if (!paused) { paused = true; fire("pause"); } fire("ended"); }
  }
  window.__encoreNative = (json) => {
    let m; try { m = JSON.parse(json); } catch { return; }
    if (m.type === "state") onState(m);
    else if (m.type === "advanced") {             // the phone moved on to the next song by itself
      reset(); cur = m.id; paused = false;
      const u = el.onadvance?.(m.id);
      src = u || src;
      if (!u) { Diary.add("phone moved to a song not in the queue", m.id); }
    } else if (m.type === "command") el.oncommand?.(m.name, m);
    else if (m.type === "cast") window.dispatchEvent(new CustomEvent("encore-cast", { detail: m }));   // the notification's buttons while casting to a screen
    else if (m.type === "viz") {
      const bytes = (b64) => Uint8Array.from(atob(b64 || ""), (c) => c.charCodeAt(0));
      tap.freq = bytes(m.f); tap.wave = bytes(m.w); tap.rate = m.rate || tap.rate;
    } else if (m.type === "vizstate") {
      vizOn = !!m.on;
      vizWaiting.splice(0).forEach((f) => f(vizOn));
      if (m.denied) toast("The visualizer needs the microphone permission: Android asks for it to let apps read the music that's playing. Nothing is recorded.", 7000);
    } else if (m.type === "cached") {
      const w = waiting.get(m.seq); waiting.delete(m.seq);
      if (w) m.ok ? w.resolve(m) : w.reject(new Error(m.error || "couldn't save"));
    }
  };
  const el = {
    describe: null, onadvance: null, oncommand: null,
    addEventListener: (t, f) => (ls[t] ||= []).push(f),
    removeEventListener: (t, f) => { ls[t] = (ls[t] || []).filter((x) => x !== f); },
    canPlayType: (t) => (/opus|webm|mp4|m4a|aac|mpeg/.test(t) ? "probably" : ""),
    get src() { return src; },
    set src(u) {
      src = u; reset(); paused = true;
      const d = el.describe?.() || {};
      cur = d.current?.id || null;
      send("setTrack", { current: item(d.current), upcoming: (d.upcoming || []).map(item), radio: !!d.radio });
    },
    removeAttribute(n) { if (n === "src") { src = ""; cur = null; reset(); paused = true; try { B.stop(); } catch { /* ignore */ } } },
    load() {},
    play() {
      if (!src) return Promise.reject(new DOMException("no song", "AbortError"));
      if (err) { const u = src; el.src = u; }        // the player gave up on it: load it again
      try { B.play(); } catch { /* ignore */ }
      if (paused) { paused = false; playingSent = false; fire("play"); }
      return Promise.resolve();
    },
    pause() { try { B.pause(); } catch { /* ignore */ } if (!paused) { paused = true; playingSent = false; fire("pause"); } },
    get currentTime() { return pos; },
    set currentTime(v) { pos = Math.max(0, +v || 0); seekAt = Date.now(); try { B.seek(Math.round(pos * 1000)); } catch { /* ignore */ } fire("timeupdate"); setTimeout(() => fire("seeked"), 0); },
    get duration() { return dur; },
    get paused() { return paused; },
    get ended() { return ended; },
    get readyState() { return ready; },
    get networkState() { return err ? 3 : 1; },
    get error() { return err; },
    get buffered() { return { length: 0, end: () => 0 }; },
    get playbackRate() { return 1; }, set playbackRate(v) { /* the phone's player keeps its own speed */ },
    get volume() { return vol; },
    set volume(v) { vol = Math.max(0, Math.min(1, +v)); try { B.setVolume(muted ? 0 : vol); } catch { /* ignore */ } },
    get muted() { return muted; },
    set muted(v) { muted = !!v; try { B.setVolume(muted ? 0 : vol); } catch { /* ignore */ } },
    // the songs after this one, so the phone can move on with no help from the page
    // radio: Autoplay is on for this queue, so the phone may add similar songs itself once the page is closed
    setUpcoming: (tracks, radio) => send("setUpcoming", { current: cur, upcoming: tracks.map(item), radio: !!radio }),
    setRepeatOne: (on) => { try { B.setRepeatOne(!!on); } catch { /* ignore */ } },
    // what the phone is playing right now (the page may have been reloaded meanwhile)
    snapshot() { try { return JSON.parse(B.state() || "null"); } catch { return null; } },
    attach(s) { src = s.url || ""; cur = s.id; reset(); pos = s.pos || 0; paused = !s.playing; if (s.dur > 0) { dur = s.dur; ready = 4; } },
    // songs saved on this phone live in the app's own storage
    cache(url, t) { return new Promise((resolve, reject) => { const n = ++seq; waiting.set(n, { resolve, reject }); try { B.cacheTrack(n, abs(url), JSON.stringify((({ src, ...rest }) => rest)(t))); } catch (e) { waiting.delete(n); reject(e); } }); },
    uncache: (url) => { try { B.uncacheTrack(abs(url)); } catch { /* ignore */ } },
    uncacheAll: () => { try { B.uncacheAll(); } catch { /* ignore */ } },
    isCached: (url) => { try { return B.isCached(abs(url)); } catch { return true; } },
    // the visualizer: Android reads the music and sends what it hears (see Viz)
    tap,
    viz(on) {
      if (on === vizWant && (!on || vizOn)) return Promise.resolve(vizOn);
      vizWant = on;
      try { B.visualizer(on); } catch { return Promise.resolve(false); }
      if (!on) { vizOn = false; return Promise.resolve(false); }
      return new Promise((resolve) => { vizWaiting.push(resolve); setTimeout(() => resolve(vizOn), 30000); });
    },
    checkForUpdate: () => { try { B.checkForUpdate(); } catch { toast("Install the newest app from GitHub once to get automatic updates"); } },
  };
  return el;
})() : null;
// ---------------------------------------------------------------- the sound goes to a Chromecast
// The player talks to `audioEl` as if it were the <audio> element. While casting, this wrapper
// sends the song (a signed link, /api/cast/link) to the Chromecast and reports its position and
// state back as the element's own events, so the queue, the seek bar and Next work as always.
// Not casting, it only passes everything through. (The Android app's NativeAudio is its own thing.)
const AudioOut = (real) => {
  const ls = {}, hooked = new Set();
  let casting = false, srcValue = "", pending = false, seq = 0;
  const R = { time: 0, duration: NaN, paused: true, ended: false };
  const fire = (type) => (ls[type] || []).slice().forEach((f) => { try { f({ type, target: out }); } catch (e) { console.error(e); } });
  async function sendToChromecast(at, autoplay) {
    const t = out.track, my = ++seq;
    pending = false;
    if (!t) return;
    R.time = at || 0; R.duration = t.duration || NaN; R.ended = false; R.paused = !autoplay;
    try {
      const link = await api("/api/cast/link", { method: "POST", body: { id: t.id, kind: "audio" } });
      if (my !== seq || !casting) return;
      await CastBackend.load({ url: link.url, mime: link.mime, title: t.title, artist: artistNames(t), album: t.album?.name || "",
        image: t.thumb || "", duration: t.duration || 0, start: at || 0, autoplay });
    } catch (e) {
      if (my !== seq) return;
      toast(e.message || "Couldn't cast that song", 5000);
      R.paused = true; fire("pause");
    }
  }
  CastBackend.on((m) => {
    if (m.type === "session") {
      if (m.name && !casting) {   // casting begins: the song carries on there from where it is
        casting = true; srcValue = real.src;
        const at = real.currentTime, playing = !real.paused && !real.ended;
        real.pause();
        if (out.track) sendToChromecast(at, playing); else { R.time = 0; R.paused = true; }
        out.onsession?.(m.name);
      } else if (!m.name && casting) {   // it ended: back on this device, where it was, paused
        casting = false; seq++;
        const at = R.time, was = srcValue;
        if (was && real.src !== was) real.src = was;
        if (at > 0) { const go = () => { real.currentTime = at; }; real.readyState ? go() : real.addEventListener("loadedmetadata", go, { once: true }); }
        R.paused = true; fire("pause");
        out.onsession?.(null);
      }
      return;
    }
    if (m.type === "error" && casting) { toast(m.message || "The Chromecast couldn't play that", 5000); R.paused = true; fire("pause"); return; }
    if (m.type !== "state" || !casting) return;
    const before = R.paused;
    if (m.state === "idle" && !m.ended) { return; }   // between songs
    R.time = m.time || 0;
    if (m.duration && m.duration !== R.duration) { R.duration = m.duration; fire("durationchange"); fire("loadedmetadata"); }
    R.paused = m.state === "paused";
    if (m.ended) { R.ended = true; R.paused = true; fire("timeupdate"); fire("pause"); fire("ended"); return; }
    if (before && !R.paused) { fire("play"); fire("playing"); }
    else if (!before && R.paused) fire("pause");
    fire("timeupdate");
  });
  const out = {
    real, track: null, onsession: null,
    get casting() { return casting; },
    addEventListener(type, fn) {
      (ls[type] ||= []).push(fn);
      if (!hooked.has(type)) { hooked.add(type); real.addEventListener(type, (e) => { if (!casting) (ls[type] || []).slice().forEach((f) => f(e)); }); }
    },
    get src() { return casting ? srcValue : real.src; },
    set src(u) { srcValue = u; if (casting) { pending = true; R.time = 0; R.duration = out.track?.duration || NaN; R.ended = false; R.paused = true; fire("loadstart"); } else real.src = u; },
    get currentTime() { return casting ? R.time : real.currentTime; },
    set currentTime(v) { if (casting) { R.time = v; if (!pending) CastBackend.seek(v); } else real.currentTime = v; },
    get duration() { return casting ? R.duration : real.duration; },
    get paused() { return casting ? R.paused : real.paused; },
    get ended() { return casting ? R.ended : real.ended; },
    get readyState() { return casting ? 4 : real.readyState; },
    get networkState() { return casting ? 1 : real.networkState; },
    get error() { return casting ? null : real.error; },
    get buffered() { return casting ? { length: 0, start: () => 0, end: () => 0 } : real.buffered; },
    get playbackRate() { return casting ? 1 : real.playbackRate; },
    set playbackRate(v) { if (!casting) real.playbackRate = v; },
    get volume() { return real.volume; },
    set volume(v) { real.volume = v; if (casting) CastBackend.volume(v); },
    get muted() { return real.muted; },
    set muted(v) { real.muted = v; if (casting) CastBackend.volume(v ? 0 : real.volume); },
    canPlayType: (t) => real.canPlayType(t),
    removeAttribute(n) { if (n === "src") { srcValue = ""; pending = false; seq++; if (casting) CastBackend.pause(); } real.removeAttribute(n); },
    load() { if (!casting) real.load(); },
    pause() { if (!casting) return real.pause(); if (!pending) CastBackend.pause(); R.paused = true; fire("pause"); },
    play() {
      if (!casting) return real.play();
      if (pending) sendToChromecast(R.time, true); else { CastBackend.play(); R.paused = false; }
      fire("play"); fire("playing");
      return Promise.resolve();
    },
  };
  return out;
};
const audioEl = AudioOut(NativeAudio || $("#audio"));
const canOpus = !!audioEl.canPlayType('audio/webm; codecs="opus"');
const streamKind = () => { const q = settings().stream_quality; return q === "opus" || q === "m4a" ? q : canOpus && !NativeAudio ? "opus" : "m4a"; };   // the Android app: AAC, which phones can play on their low-power audio chip
const streamUrl = (id) => `/api/stream/${enc(id)}?q=${streamKind()}`;

async function refreshMine() {
  // each on its own: one that fails (offline with nothing saved for it, an older server) doesn't blank the others
  const [l, s, p, f, sa] = (await Promise.allSettled([api("/api/likes/ids"), api("/api/server-library/ids"), api("/api/playlists"),
    api("/api/follows"), api("/api/albums/saved")])).map((x) => (x.status === "fulfilled" ? x.value : null));
  if (l) state.likes = new Set(l.ids);
  if (s) state.server = s.ids;
  if (p) state.playlists = p.playlists;
  if (f) state.follows = new Map(f.artists.map((a) => [a.id, a]));
  if (sa) state.albums = new Map(sa.albums.map((a) => [a.id, a]));
  if (!l && !s && !p) throw new Error("Can't reach your server");
}
// a whole album's heart: Library → Saved albums (and the YouTube library, when likes sync there)
async function setAlbumSaved(a, on) {
  const keep = { id: a.id, title: a.title, artists: a.artists || [], thumb: a.thumb, year: a.year || "", type: a.type || "Album", playlistId: a.playlistId || null };
  try {
    await api("/api/albums/saved", { method: "POST", body: { album: keep, on } });
    if (on) state.albums = new Map([[a.id, keep], ...state.albums]); else state.albums.delete(a.id);
    toast(on ? "Saved to your library" : "Removed from your library");
  } catch (e) { toast(e.message); }
}
// follow an artist (or stop): Library lists them, Home shows what they put out
async function setFollow(a, on) {
  try {
    await api("/api/follows", { method: "POST", body: { artist: { id: a.id, name: a.name, thumb: a.thumb }, on } });
    if (on) state.follows = new Map([[a.id, { id: a.id, name: a.name, thumb: a.thumb }], ...state.follows]); else state.follows.delete(a.id);
    toast(on ? `Following ${a.name}: their new music shows on Home` : `Stopped following ${a.name}`);
  } catch (e) { toast(e.message); }
}

// lists of tracks shown on screen, so a tap can play "this list from here"
const Lists = new Map();
let listSeq = 0;
function regList(tracks, meta = {}) {
  const id = ++listSeq;
  Lists.set(id, { tracks, ...meta });
  if (Lists.size > 80) Lists.delete(Lists.keys().next().value);
  return id;
}

// ------------------------------------------------------------ components
function flags(t) {
  return [
    t.explicit ? '<span class="flag" title="Explicit">E</span>' : "",
    Device.has(t.id) ? '<span class="flag dev" title="On this device">📱</span>' : state.server[t.id] ? '<span class="flag srv" title="Downloaded to the server">⤓</span>' : "",
  ].join("");
}
function trackRow(t, i, list, opt = {}) {
  const lead = opt.numbered ? `<span class="t-n">${i + 1}</span>` : `<img class="t-art" loading="lazy" src="${img(t.thumb, 120)}" alt="">`;
  return `<div class="trow ${opt.numbered ? "numbered" : ""} ${opt.grip ? "has-grip" : ""}" tabindex="0" data-list="${list}" data-i="${i}" data-id="${esc(t.id)}">
    ${opt.grip ? `<span class="grip" title="Drag to move" aria-hidden="true">${svg("grip")}</span>` : ""}${lead}
    <div class="t-main"><div class="t-title">${esc(t.title)}</div>
      <div class="t-sub"><span class="t-flags">${flags(t)}</span>${trackSub(t, opt.album !== false)}</div></div>
    <span class="t-dur">${t.duration ? fmtTime(t.duration) : ""}</span>
    <button class="icon-btn" data-menu aria-label="More options for ${esc(t.title)}">${svg("more")}</button>
  </div>`;
}
function card(c, list, i) {
  if (c.type === "track") {
    return `<div class="card" tabindex="0" data-list="${list}" data-i="${i}" data-single>
      <div class="art"><img loading="lazy" src="${img(c.thumb, 226)}" alt=""><span class="play-o">${svg("play")}</span></div>
      <div class="c-title">${esc(c.title)}</div><div class="c-sub">${esc(artistNames(c))}</div></div>`;
  }
  const href = c.type === "album" ? `#/album/${enc(c.id)}` : c.type === "artist" ? `#/artist/${enc(c.id)}` : `#/playlist/${enc(c.id)}`;
  const play = c.type !== "artist" ? `<button class="play-o" data-playcoll="${c.type}:${esc(c.id)}" aria-label="Play ${esc(c.title)}">${svg("play")}</button>` : "";
  return `<a class="card ${c.type === "artist" ? "round" : ""}" href="${href}">
    <div class="art"><img loading="lazy" src="${img(c.thumb, 226)}" alt="">${play}</div>
    <div class="c-title">${esc(c.title)}</div><div class="c-sub">${esc(c.subtitle || "")}</div></a>`;
}
function shelf(title, items, opt = {}) {
  if (!items.length) return "";
  const allTracks = items.every((c) => c.type === "track");
  const list = regList(items.filter((c) => c.type === "track"), { radio: opt.radio !== false });
  // tracks keep their index within the track-only list
  let ti = 0;
  const body = allTracks && opt.rows !== false
    ? `<div class="qp">${items.map((t, i) => trackRow(t, i, list)).join("")}</div>`
    : `<div class="shelf">${items.map((c) => card(c, list, c.type === "track" ? ti++ : 0)).join("")}</div>`;
  return `<section><div class="shelf-head"><h2>${esc(title)}</h2>${opt.more || ""}
    <div class="shelf-nav"><button class="icon-btn" data-scroll="-1" aria-label="Scroll left">${svg("left")}</button><button class="icon-btn" data-scroll="1" aria-label="Scroll right">${svg("right")}</button></div></div>${body}</section>`;
}
const loading = (msg = "") => `<div class="empty"><span class="spinner"></span> ${esc(msg)}</div>`;
const failed = (e) => `<div class="empty">${isOnline() ? `Couldn't load this: ${esc(e.message)}` : "You're offline. Songs saved on this device are in Library → On this device."}<br><br><button class="btn" data-retry>Try again</button></div>`;

// one click handler for everything inside the page
view.addEventListener("click", onListClick);
function onListClick(e) {
  const scroll = e.target.closest("[data-scroll]");
  if (scroll) { const s = scroll.closest("section").querySelector(".shelf, .qp"); s.scrollBy({ left: +scroll.dataset.scroll * s.clientWidth * 0.8, behavior: "smooth" }); return; }
  if (e.target.closest("[data-retry]")) { route(); return; }
  const pc = e.target.closest("[data-playcoll]");
  if (pc) { e.preventDefault(); e.stopPropagation(); const [type, id] = pc.dataset.playcoll.split(/:(.*)/); playCollection(type, id); return; }
  if (e.target.closest("a")) return;
  const row = e.target.closest("[data-list]");
  if (!row) return;
  const L = Lists.get(+row.dataset.list); if (!L) return;
  const i = +row.dataset.i, t = L.tracks[i];
  if (e.target.closest(".grip")) return;   // (dragging, see dragRows)
  if (e.target.closest("[data-menu]")) { openTrackMenu(t, { ...L.ctx, index: i, list: +row.dataset.list }); return; }
  playFromList(L, i, row.hasAttribute("data-single"));
}
view.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.matches(".trow, .card[data-list]")) { e.preventDefault(); e.target.click(); }
});

function playFromList(L, i, single) {
  // songs on their own (home, search) play with a radio of similar songs, like YouTube Music
  if (single || L.radio) { Player.load([L.tracks[i]], 0, { radio: true }); return; }
  let list = L.tracks;
  if (!isOnline()) {
    const t = list[i];
    list = list.filter((x) => Device.has(x.id));
    i = list.indexOf(t);
    if (i < 0) { toast("That song isn't saved on this device"); return; }
  }
  Player.load(list, i, { radio: settings().autoplay !== false });
}

async function playCollection(type, id, shuffle = false) {
  try {
    toast("Loading…", 1200);
    const d = type === "album" ? await api(`/api/album/${enc(id)}`) : await api(`/api/playlist/${enc(id)}`);
    if (!d.tracks?.length) { toast("Nothing playable in there"); return; }
    Player.load(d.tracks, shuffle ? Math.floor(Math.random() * d.tracks.length) : 0, { shuffle, radio: settings().autoplay !== false });
  } catch (e) { toast(e.message); }
}

// ------------------------------------------------------------- menu sheet
const Menu = (() => {
  const el = $("#menu"), bd = $("#sheet-backdrop");
  let actions = [], open = false, pending = null;
  function show(head, items) {
    actions = items.filter(Boolean);
    el.innerHTML = head + actions.map((a, i) => a.title
      ? `<div class="menu-title">${esc(a.title)}</div>`
      : `<button class="menu-item ${a.danger ? "danger" : ""}" data-act="${i}">${svg(a.icon || "more")}<span>${esc(a.label)}${a.note ? `<small class="menu-note">${esc(a.note)}</small>` : ""}</span></button>`).join("");
    el.hidden = false; bd.hidden = false; open = true;
    history.pushState({ menu: true }, "");
    el.querySelector(".menu-item")?.focus({ preventScroll: true });
  }
  function close(fromPop = false) {
    if (!open) return;
    open = false; el.hidden = true; bd.hidden = true;
    if (!fromPop && history.state?.menu) history.back();
    else if (pending) { const a = pending; pending = null; setTimeout(a, 0); }
  }
  el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]"); if (!b) return;
    // actions may navigate, so wait until "back" has removed the menu's history entry
    pending = actions[+b.dataset.act].run;
    close();
  });
  bd.addEventListener("click", () => close());
  window.addEventListener("popstate", () => {
    if (open && !history.state?.menu) close(true);
    else if (!open && pending) { const a = pending; pending = null; a(); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && open) close(); });
  return { show, close, isOpen: () => open };
})();

function trackHead(t) {
  return `<div class="menu-head"><img src="${img(t.thumb, 120)}" alt=""><div style="min-width:0"><div class="t-title">${esc(t.title)}</div><div class="t-sub">${esc(artistNames(t))}</div></div></div>`;
}

function openTrackMenu(t, ctx = {}) {
  const liked = state.likes.has(t.id);
  Menu.show(trackHead(t), [
    { icon: "radio", label: "Start radio", run: () => Player.load([t], 0, { radio: true }) },
    { icon: "queueNext", label: "Play next", run: () => { Player.playNext([t]); toast("Playing next"); } },
    { icon: "queueAdd", label: "Add to queue", run: () => { Player.addToQueue([t]); toast("Added to queue"); } },
    { icon: liked ? "heartOn" : "heart", label: liked ? "Remove from liked songs" : "Like", run: () => setLike(t, !liked) },
    { icon: "plList", label: "Add to playlist", run: () => pickPlaylist([t]) },
    !tvMode && { icon: "cast", label: "Play on a screen…", run: () => castMenu([t], 0) },
    { icon: "download", label: "Download…", run: () => openDownloadMenu(t) },
    (t.artists || []).length && { icon: "artist", label: (t.artists || []).length > 1 ? "Go to artist…" : "Go to artist", run: () => goArtist(t) },
    { icon: "album", label: "Go to album", run: () => goAlbum(t) },
    ...(ctx.localPlaylist ? moveItems(ctx.index, Lists.get(ctx.list)?.tracks.length || 0, (to) => moveInLocal(ctx.localPlaylist, ctx.list, ctx.index, to)) : []),
    ctx.localPlaylist && { icon: "trash", label: "Remove from this playlist", danger: true, run: () => removeFromLocal(ctx.localPlaylist, t.item, ctx.list) },
    ctx.serverLib && state.server[t.id] && { icon: "trash", label: "Delete from server", danger: true, run: () => deleteFromServer(t) },
    { icon: "link", label: "Copy YouTube Music link", run: () => copyText(`https://music.youtube.com/watch?v=${t.id}`) },
  ]);
}

// the three ways to keep a song, in one place, each saying where it goes
function openDownloadMenu(t) {
  const onDevice = Device.has(t.id);
  Menu.show(trackHead(t), [
    Device.supported() && { icon: "phone", label: onDevice ? "Remove from this device" : "Save for offline",
      note: onDevice ? "It's saved in Encore on this device" : "Plays in Encore on this device with no connection",
      run: () => onDevice ? Device.remove(t.id).then(() => toast("Removed from this device")) : Device.save([t]) },
    { icon: "download", label: "Save the file", note: "A music file in this device's Downloads, for other apps", run: () => downloadFile(t) },
    { icon: "server", label: state.server[t.id] ? "On your server ✓" : "Keep on your server",
      note: "Plays from the server's disk, for every profile, even if YouTube removes it", run: () => downloadToServer([t]) },
  ]);
}

function openListMenu(title, tracks, extra = []) {
  Menu.show(`<div class="menu-head" style="grid-template-columns:1fr"><div class="t-title">${esc(title)}</div><div class="t-sub">${songs(tracks.length)}</div></div>`, [
    { icon: "shuffle", label: "Shuffle play", run: () => Player.load(tracks, Math.floor(Math.random() * tracks.length), { shuffle: true }) },
    { icon: "queueNext", label: "Play next", run: () => { Player.playNext(tracks); toast("Playing next"); } },
    { icon: "queueAdd", label: "Add to queue", run: () => { Player.addToQueue(tracks); toast(`Added ${tracks.length} songs to the queue`); } },
    { icon: "plList", label: "Add all to a playlist", run: () => pickPlaylist(tracks) },
    { icon: "server", label: "Download all to server", run: () => downloadToServer(tracks) },
    Device.supported() && { icon: "phone", label: "Save all to this device", run: () => Device.save(tracks) },
    ...extra,
  ]);
}

// Some lists (an artist's top songs, radio…) come without artist/album ids; look the song up then.
async function trackInfo(t) {
  if (t.album?.id && (t.artists || []).every((a) => a.id)) return t;
  try {
    const full = await api(`/api/song/${enc(t.id)}`);
    if (!t.album?.id && full.album?.id) t.album = full.album;
    if (full.artists?.some((a) => a.id)) t.artists = full.artists;
  } catch { /* use what we have */ }
  return t;
}
function goTo(hash) { Player.close(true); location.hash = hash; }
async function goArtist(t) {
  const info = await trackInfo(t);
  const artists = (info.artists || []).filter((a) => a.id);
  if (!artists.length) { toast("This artist doesn't have a page on YouTube Music"); return; }
  if (artists.length === 1) { goTo(`#/artist/${enc(artists[0].id)}`); return; }
  Menu.show(`<div class="menu-head" style="grid-template-columns:1fr"><div class="t-title">Go to artist</div><div class="t-sub">${esc(t.title)}</div></div>`,
    artists.map((a) => ({ icon: "artist", label: a.name, run: () => goTo(`#/artist/${enc(a.id)}`) })));
}
async function goAlbum(t) {
  const info = await trackInfo(t);
  if (info.album?.id) { goTo(`#/album/${enc(info.album.id)}`); return; }
  // only the album's name is known (e.g. a music video): look the album up by name
  if (info.album?.name) {
    try {
      const norm = (s) => String(s || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
      const { results } = await api(`/api/search?q=${enc(`${info.album.name} ${artistNames(info)}`)}&f=albums`);
      const want = norm(info.album.name), albums = results.filter((r) => r.type === "album");
      // exact name first; else a close one ("Name (Deluxe)", or a name cut short when saved)
      const hit = albums.find((r) => norm(r.title) === want)
        || albums.find((r) => { const n = norm(r.title); return n && want && (n.startsWith(want) || want.startsWith(n)); });
      if (hit) { t.album = { name: info.album.name, id: hit.id }; goTo(`#/album/${enc(hit.id)}`); return; }
    } catch { /* fall through */ }
  }
  toast(t.kind === "video" ? "This is a video, it isn't on an album" : "This song isn't on an album on YouTube Music");
}

async function copyText(s) {
  try { await navigator.clipboard.writeText(s); toast("Link copied"); } catch { prompt("Copy this link:", s); }
}

async function setLike(t, liked) {
  try {
    await api("/api/likes", { method: "POST", body: { track: t, liked } });
    liked ? state.likes.add(t.id) : state.likes.delete(t.id);
    Player.syncLike(); toast(liked ? "Added to liked songs" : "Removed from liked songs");
    if (location.hash === "#/liked" && !liked) route();
  } catch (e) { toast(e.message); }
}

function pickPlaylist(tracks) {
  Menu.show(`<div class="menu-head" style="grid-template-columns:1fr"><div class="t-title">Add to playlist</div><div class="t-sub">${tracks.length === 1 ? esc(tracks[0].title) : tracks.length + " songs"}</div></div>`, [
    { icon: "plList", label: "New playlist…", run: async () => {
      const name = prompt("Playlist name");
      if (!name?.trim()) return;
      try { await api("/api/playlists", { method: "POST", body: { name: name.trim(), tracks } }); await reloadPlaylists(); toast(`Saved to "${name.trim()}"`); } catch (e) { toast(e.message); }
    } },
    ...state.playlists.map((p) => ({ icon: "library", label: `${p.name} (${songs(p.count)})`, run: async () => {
      try { await api(`/api/playlists/${p.id}`, { method: "POST", body: { add: tracks } }); await reloadPlaylists(); toast(`Added to "${p.name}"`); } catch (e) { toast(e.message); }
    } })),
  ]);
}
// A new password, typed twice in password fields (a typo in one hidden field would lock someone out).
// {current: true} also asks for the current one. Resolves {current, next}, or null when cancelled.
function askPassword({ title, current = false }) {
  return new Promise((resolve) => {
    const d = document.createElement("dialog");
    d.className = "pw-dialog";
    d.innerHTML = `<form method="dialog" class="pw-form"><h2>${esc(title)}</h2>
      ${current ? '<label>Current password<input class="field" type="password" name="current" autocomplete="current-password" required></label>' : ""}
      <label>New password (at least 8 characters)<input class="field" type="password" name="next" autocomplete="new-password" minlength="8" required></label>
      <label>Type it again<input class="field" type="password" name="again" autocomplete="new-password" required></label>
      <p class="pw-err" role="alert" hidden></p>
      <div class="pw-actions"><button type="button" class="btn" value="cancel">Cancel</button><button class="btn primary" value="ok">Save</button></div></form>`;
    document.body.append(d);
    const f = d.querySelector("form"), err = d.querySelector(".pw-err");
    const done = (v) => { d.close(); d.remove(); resolve(v); };
    d.querySelector('[value="cancel"]').onclick = () => done(null);
    d.addEventListener("cancel", (e) => { e.preventDefault(); done(null); });   // (Escape)
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      const next = f.next.value, again = f.again.value;
      const bad = next.length < 8 ? "The new password needs at least 8 characters." : next !== again ? "The two new passwords aren't the same." : "";
      if (bad) { err.textContent = bad; err.hidden = false; (next.length < 8 ? f.next : f.again).focus(); return; }
      done({ current: current ? f.current.value : undefined, next });
    });
    d.showModal();
  });
}

async function reloadPlaylists() { state.playlists = (await api("/api/playlists")).playlists; }
async function removeFromLocal(pid, item, list) {
  try { await api(`/api/playlists/${pid}`, { method: "POST", body: { remove: item } }); } catch (e) { toast(e.message); return; }
  toast("Removed");
  const L = Lists.get(list);
  if (!L || !$("#mine-rows")) { route(); return; }
  L.tracks.splice(L.tracks.findIndex((t) => t.item === item), 1);
  drawMineRows(list);
}
// "Move up / down / to the top" for a row's menu (with a TV remote or keyboard there's no dragging)
function moveItems(i, n, move) {
  return [
    i > 0 && { icon: "up", label: "Move up", run: () => move(i - 1) },
    i < n - 1 && { icon: "down", label: "Move down", run: () => move(i + 1) },
    i > 1 && { icon: "arrowUp", label: "Move to the top", run: () => move(0) },
  ];
}
// your own playlist: a song to a new place (the menu, or dragged), redrawn where you are
async function moveInLocal(pid, list, from, to) {
  const L = Lists.get(list);
  if (!L || to === from || to < 0 || to >= L.tracks.length) return;
  const t = L.tracks[from], rest = L.tracks.filter((_, k) => k !== from);
  try { await api(`/api/playlists/${pid}`, { method: "POST", body: { move: t.item, before: rest[to]?.item ?? null } }); } catch (e) { toast(e.message); return; }
  rest.splice(to, 0, t);
  L.tracks.splice(0, L.tracks.length, ...rest);
  drawMineRows(list, to);
}
function drawMineRows(list, focus = -1) {
  const box = $("#mine-rows"), L = Lists.get(list); if (!box || !L) return;
  box.innerHTML = L.tracks.map((t, i) => trackRow(t, i, list, { grip: true })).join("") || '<div class="empty">No songs yet. Use “Add to playlist” on any song.</div>';
  Player.highlight();
  if (focus >= 0) box.querySelector(`.trow[data-i="${focus}"]`)?.focus({ preventScroll: true });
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
    let gap = from, area = box;
    while (area && area !== document.body && !/(auto|scroll)/.test(getComputedStyle(area).overflowY)) area = area.parentElement;
    const scroller = area && area !== document.body ? area : window;
    row.classList.add("dragging");
    const move = (ev) => {
      const y = ev.clientY, k = rows.findIndex((r) => y < r.getBoundingClientRect().top + r.offsetHeight / 2);
      gap = k < 0 ? rows.length : k;
      rows.forEach((r, j) => {
        r.classList.toggle("drop-before", j === gap && gap !== from && gap !== from + 1);
        r.classList.toggle("drop-after", j === rows.length - 1 && gap === rows.length && from !== rows.length - 1);
      });
      const top = scroller === window ? 0 : scroller.getBoundingClientRect().top, bottom = scroller === window ? innerHeight : scroller.getBoundingClientRect().bottom;
      if (y < top + 60) scroller.scrollBy(0, -14); else if (y > bottom - 90) scroller.scrollBy(0, 14);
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

// ---------------------------------------------------------------- downloads
async function downloadToServer(tracks, fmt) {
  const todo = tracks.filter((t) => !state.server[t.id]);
  if (!todo.length) { toast("Already on the server"); return []; }
  // in batches (a whole playlist can be thousands of songs); if the server's queue fills up, say how many went in
  const jobs = [];
  try {
    for (let i = 0; i < todo.length; i += 500) {
      jobs.push(...(await api("/api/downloads", { method: "POST", body: { tracks: todo.slice(i, i + 500), fmt } })).jobs);
    }
    toast(todo.length === 1 ? "Downloading to your server…" : `Downloading ${todo.length} songs to your server…`);
  } catch (e) {
    toast(jobs.length ? `Downloading ${jobs.length} of ${todo.length} songs to your server; the rest didn't fit: ${e.message}` : e.message, 6000);
  }
  if (jobs.length) pollDownloads();
  return jobs;
}

// "Download file": the server makes a tagged file (m4a/mp3/opus) and the browser saves it
async function downloadFile(t) {
  const fmt = settings().download_fmt || "m4a";
  const save = () => {
    const a = document.createElement("a");
    a.href = `/api/file/${enc(t.id)}?fmt=${fmt}`; a.download = ""; document.body.appendChild(a); a.click(); a.remove();
  };
  if (state.server[t.id] === fmt) { save(); return; }
  try {
    const { jobs } = await api("/api/downloads", { method: "POST", body: { tracks: [t], fmt } });
    const job = jobs[0];
    if (job == null) { await refreshServerIds(); save(); return; }
    toast("Preparing your file…", 4000);
    for (let i = 0; i < 300; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      const j = (await api("/api/downloads")).jobs.find((x) => x.job === job);
      if (!j || j.state === "done") { await refreshServerIds(); save(); return; }
      if (j.state === "error" || j.state === "cancelled") { toast(j.error || "Download failed"); return; }
    }
  } catch (e) { toast(e.message); }
}
async function refreshServerIds() { try { state.server = (await api("/api/server-library/ids")).ids; } catch { /* ignore */ } }

async function deleteFromServer(t) {
  if (!confirm(`Delete "${t.title}" from the server?`)) return;
  try { await api(`/api/server-library/${enc(t.id)}`, { method: "DELETE" }); delete state.server[t.id]; toast("Deleted"); route(); } catch (e) { toast(e.message); }
}

let pollTimer = null;
async function pollDownloads() {
  clearTimeout(pollTimer);
  try {
    const { jobs } = await api("/api/downloads");
    const active = jobs.filter((j) => j.state === "queued" || j.state === "running");
    const badge = $("#dl-badge"), busy = active.length + Device.busyCount();
    badge.hidden = !busy; badge.textContent = busy;
    if (location.hash === "#/downloads") drawJobs(jobs);
    const was = pollDownloads.active; pollDownloads.active = active.length > 0;
    if (was && !active.length) { await refreshServerIds(); if (location.hash === "#/downloads") route(); }
    if (active.length) pollTimer = setTimeout(pollDownloads, 2000);
  } catch { if (state.me) pollTimer = setTimeout(pollDownloads, 15000); }
}

// ----------------------------------------------------------- on this device
// Songs saved into the browser's own storage. The service worker serves them,
// so they play with no connection at all.
const Device = (() => {
  const AUDIO = "en-audio", DATA = "en-data";
  let index = {};                     // id -> {track, url, size, savedAt}
  const queue = [], busy = new Set();
  let running = false;
  const listeners = new Set();
  const emit = () => listeners.forEach((f) => { try { f(); } catch { /* ignore */ } });
  const persist = () => store.set(ukey("device"), index);
  const supported = () => !!NativeAudio || ("caches" in window && "serviceWorker" in navigator && window.isSecureContext);

  function load() { index = store.get(ukey("device"), {}); }
  function save(tracks) {
    if (!supported()) { toast("Saving to this device needs the https:// (Tailscale) address."); return; }
    if (navigator.storage?.persist) navigator.storage.persist().catch(() => {}); // ask Android not to evict
    let added = 0;
    for (const t of tracks) {
      if (index[t.id] || busy.has(t.id) || queue.some((q) => q.id === t.id)) continue;
      queue.push(t); added++;
    }
    if (!added) { toast("Already on this device"); return; }
    toast(added === 1 ? "Saving to this device…" : `Saving ${added} songs to this device…`);
    emit(); run();
  }
  async function run() {
    if (running) return;
    running = true;
    const audio = NativeAudio ? null : await caches.open(AUDIO), data = "caches" in window ? await caches.open(DATA).catch(() => null) : null;
    const worker = async () => {
      while (queue.length) {
        const t = queue.shift(); busy.add(t.id); emit();
        try {
          const url = `/api/stream/${enc(t.id)}?q=${streamKind()}`;
          let size = 0;
          if (NativeAudio) size = (await NativeAudio.cache(url, t)).size || 0;   // into the Android app's storage
          else {
            const est = await navigator.storage?.estimate?.().catch(() => null);
            if (est?.quota && est.quota - est.usage < 30e6) throw new Error("This device is out of space for songs");
            const res = await fetch(url, { cache: "no-store" });
            if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `HTTP ${res.status}`);
            size = +res.headers.get("Content-Length") || 0;
            await audio.put(url, res);
          }
          if (data) for (const s of [120, 544]) { try { const u = img(t.thumb, s); const r = await fetch(u); if (r.ok) await data.put(u, r); } catch { /* optional */ } }
          index[t.id] = { track: t, url, size, savedAt: Date.now() }; persist();
        } catch (e) {
          toast(`Couldn't save "${t.title}": ${e.message}`);
          if (/space/i.test(e.message)) queue.length = 0;
        } finally { busy.delete(t.id); emit(); }
      }
    };
    try { await Promise.all([worker(), worker()]); } finally { running = false; emit(); }
  }
  // One saved copy of a song serves every profile on this device that saved it (each has its own list): a song
  // another profile here also saved stays when this one takes it off its list.
  const bare = (u) => String(u || "").split("?")[0];
  function othersUse(url) {
    const mine = ukey("device");
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (!/^u\d+:device$/.test(k) || k === mine) continue;
        const theirs = JSON.parse(localStorage.getItem(k) || "{}");
        if (Object.values(theirs).some((e) => bare(e?.url) === bare(url))) return true;
      }
    } catch { return true; }   // (can't tell: keep it)
    return false;
  }
  async function dropFile(url, c) {
    if (othersUse(url)) return;
    if (NativeAudio) NativeAudio.uncache(url);
    else await (c || await caches.open(AUDIO)).delete(url, { ignoreSearch: true });
  }
  async function remove(id) {
    const e = index[id]; if (!e) return;
    await dropFile(e.url);
    delete index[id]; persist(); emit();
  }
  async function removeAll() {
    const c = NativeAudio ? null : await caches.open(AUDIO);
    for (const e of Object.values(index)) await dropFile(e.url, c);
    index = {}; persist(); emit();
  }
  async function verify() {   // forget songs the browser has evicted
    if (!supported()) return;
    const c = NativeAudio ? null : await caches.open(AUDIO);
    let changed = false;
    for (const [id, e] of Object.entries(index)) {
      const there = NativeAudio ? NativeAudio.isCached(e.url) : await c.match(e.url, { ignoreSearch: true });
      if (!there) { delete index[id]; changed = true; }
    }
    if (changed) { persist(); emit(); }
  }
  return {
    supported, load, save, remove, removeAll, verify,
    has: (id) => !!index[id], url: (id) => index[id]?.url || null,
    busyCount: () => busy.size + queue.length, isBusy: (id) => busy.has(id) || queue.some((q) => q.id === id),
    list: () => Object.values(index).sort((a, b) => b.savedAt - a.savedAt),
    totalBytes: () => Object.values(index).reduce((a, e) => a + (e.size || 0), 0),
    onChange: (f) => listeners.add(f),
  };
})();
Device.onChange(() => {
  const badge = $("#dl-badge"), n = Device.busyCount();
  if (n) { badge.hidden = false; badge.textContent = n; } else if (!pollDownloads.active) badge.hidden = true;
  if (location.hash === "#/device") route();
  else $$(".trow[data-id]").forEach((r) => {   // refresh the little 📱 flags in place
    const L = Lists.get(+r.dataset.list), t = L?.tracks[+r.dataset.i];
    const f = r.querySelector(".t-flags"); if (t && f) f.innerHTML = flags(t);
  });
});

// offline banner
function updateOnline() {
  let b = $("#offline");
  if (isOnline()) { b?.remove(); return; }
  if (!b) { b = document.createElement("div"); b.id = "offline"; b.className = "offline-banner"; document.body.prepend(b); }
  b.textContent = navigator.onLine ? "Can't reach your server. Songs saved on this device still play." : "Offline. Songs saved on this device still play.";
}
Net.onChange(updateOnline);
window.addEventListener("online", () => Net.verify().then(updateOnline));
window.addEventListener("offline", updateOnline);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !Net.ok()) Net.verify(); });

// ------------------------------------------------------- Encore on a TV box
// Drawn for 960 × 540 and scaled to the screen; the remote's arrow keys move between things (the
// nearest one that way), OK opens it. Signing in: a code shown here, entered on a phone.
const TvBox = (() => {
  const SEL = "a[href], button:not([disabled]), input:not([type=hidden]), select, summary, [tabindex='0']";
  const DIRS = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  let intoPage = false;
  function zoom() {
    const z = Math.max(1, Math.min(4, innerHeight / 540));
    document.documentElement.style.zoom = z === 1 ? "" : String(z);
  }
  // the best target: in the right direction, close along it, and lined up across it (Android's own rule)
  function pick(from, [dx, dy]) {
    const a = from.getBoundingClientRect(), ax = a.left + a.width / 2, ay = a.top + a.height / 2;
    const area = from.closest("#menu, #np");   // a menu (or the full-screen player) keeps the arrows to itself
    let best = null, bestScore = Infinity;
    for (const el of area ? $$(SEL, area) : $$(SEL)) {
      if (el === from || !visible(el) || el.closest("[hidden]") || (!area && el.closest("#menu, #np"))) continue;
      const b = el.getBoundingClientRect(), bx = b.left + b.width / 2, by = b.top + b.height / 2;
      const along = dx ? (bx - ax) * dx : (by - ay) * dy;
      const edge = dx ? (dx > 0 ? b.left - a.right : a.left - b.right) : (dy > 0 ? b.top - a.bottom : a.top - b.bottom);
      if (along <= 0 || edge < -Math.min(a.width, a.height) / 2) continue;
      const across = dx ? Math.abs(by - ay) : Math.abs(bx - ax);
      const near = Math.max(edge, 0), score = 13 * near * near + across * across;
      if (score < bestScore) { bestScore = score; best = el; }
    }
    return best;
  }
  function go(el) { el.focus({ preventScroll: true }); el.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" }); }
  function onKey(e) {
    if (e.altKey || e.ctrlKey || e.metaKey || !DIRS[e.key]) return;
    const t = e.target;
    // in a text box left/right move the cursor (until its ends); on a slider they change it
    if (t.matches?.("input[type=range]") && (e.key === "ArrowLeft" || e.key === "ArrowRight")) return;
    if (t.matches?.("input:not([type=checkbox]):not([type=radio]):not([type=range]), textarea") && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      let atEnd = true;
      try { atEnd = t.selectionStart === t.selectionEnd && (e.key === "ArrowLeft" ? t.selectionStart === 0 : t.selectionEnd === t.value.length); } catch { /* no caret */ }
      if (!atEnd) return;
    }
    const cur = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    const next = cur ? pick(cur, DIRS[e.key]) : $$(SEL).find((el) => visible(el) && !el.closest("[hidden]"));
    e.stopPropagation();   // (the player's own arrow keys: volume, seeking)
    if (next) { go(next); e.preventDefault(); } else if (!t.matches?.("select")) e.preventDefault();
  }
  // a page just drawn: the focus goes onto it (after a menu item was picked, or at the start)
  function settle() {
    const a = document.activeElement;
    if (!intoPage && a && a !== document.body) return;
    let tries = 0;
    const t = setInterval(() => {
      let el = null;   // songs and albums first, then buttons and fields, then anything
      for (const q of ["#view .card, #view .trow, #view .lib-item", "#view .btn, #view input, #view select", "#view a"]) {
        el = $$(q).find((x) => visible(x) && !x.closest("[hidden]")); if (el) break;
      }
      if (el || ++tries > 20) { clearInterval(t); if (el && (intoPage || !document.activeElement || document.activeElement === document.body)) go(el); intoPage = false; }
    }, 150);
  }
  if (tvMode) {
    document.body.classList.add("tvmode");
    zoom(); addEventListener("resize", zoom);
    document.addEventListener("keydown", onKey, true);
    addEventListener("hashchange", settle);
    document.addEventListener("click", (e) => { if (e.target.closest?.(".side-nav a, .brand")) intoPage = true; }, true);
  }
  return { settle };
})();

// ------------------------------------------------------- signing a TV in with your phone
// The sign-in page asks the server for a code and shows it; someone signed in enters it on their
// phone (Account → Sign in a TV). The page asks every 3 s, only while it's on screen.

// "Sign in a TV" (Account): the code the TV shows -> what's asking -> confirm

// ---------------------------------------------------------------- casting to a screen
// Another device signed in to this profile (a TV box, a computer, a phone) can be a "screen". From here you pick one
// and send it songs and your queue; it plays them by itself, and this device becomes its remote (a bar on every page,
// and the remote page). A screen: Account → "Use this device as a screen" (on by default on a TV box).
// The logic is the same as Encore TV's: one implementation in web-shared/screens.js; what's specific to songs is here.
let nowKey = "", watched = false, before = null;   // before: what it was playing when a phone cast to it
// what it plays by itself, for the phones' list of screens
function tellNow() {
  if (!Screen.listening) return;
  const i = Player.info(), key = `${i.track?.id}|${i.playing}`;
  if (key === nowKey) return;
  nowKey = key;
  api(`/api/screens/${Screen.id()}/now`, { method: "POST", body: i.track ? { track: i.track, pos: Math.floor(i.pos), playing: i.playing } : { stopped: true } }).catch(() => {});
}
const { Screen, Cast, screenCmd, chooseOne, pickScreen, takeOver, castFirst: castFirstKit, wireRemote } = ScreenKit({
  deps: { api, store, toast, enc, esc, $, setIcon, Menu, tvMode },
  prefix: "/api/screens", keys: { id: "screenId", name: "screenName", on: "screenOn", cast: "castScreen" }, item: "track",
  screen: {
    defName: () => { try { return window.EncoreAndroid?.deviceName?.() || (tvMode ? "TV" : "Encore"); } catch { return "Encore"; } },
    state: () => { const i = Player.info(); return { track: i.track || undefined, pos: i.pos, dur: i.dur, playing: i.playing, volume: i.volume, repeat: i.repeat, shuffle: i.shuffle }; },
    onStart: (listening) => {
      if (!watched) { watched = true; Player.watch(tellNow); }   // (the player is made after this file's top)
      if (listening) { nowKey = ""; tellNow(); }
    },
    async handle(c, { stopDriving }) {
      if (c.cmd === "play") {
        if (!before) before = Player.info();
        const list = c.queue?.length ? c.queue : [c.track];
        const at = Math.max(0, list.findIndex((t) => t.id === c.track.id));
        Player.load(list, at, { shuffle: !!c.shuffle, radio: !!c.radio, local: true });
        if (c.at > 1) Player.seekWhenReady(c.at);
        toast(`Playing from your phone: ${c.track.title}`);
      } else if (c.cmd === "hold") { if (!before) before = Player.info(); Player.pause(); }
      else if (c.cmd === "hello") { /* a phone took over the controls: it now hears where this is (driving) */ }
      else if (c.cmd === "enqueue") { const l = c.tracks || []; if (c.next) Player.playNext(l, true); else Player.addToQueue(l, false, true); toast(c.next ? "Playing next, from another device" : "Added to the queue, from another device"); }
      else if (c.cmd === "pause") Player.pause();
      else if (c.cmd === "resume") Player.resume();
      else if (c.cmd === "seek") Player.seek(c.at != null ? c.at : Math.max(0, Player.info().pos + (c.by || 0)));
      else if (c.cmd === "next") Player.next();
      else if (c.cmd === "previous") Player.prev();
      else if (c.cmd === "volume") Player.setVolume(c.level != null ? c.level : Player.info().volume + (c.by || 0));
      else if (c.cmd === "shuffle") Player.setShuffle(!!c.on);
      else if (c.cmd === "repeat") Player.setRepeat(c.mode || "off");
      else if (c.cmd === "stop") {
        Player.stop(); stopDriving();
        const b = before; before = null;   // casting's over: back to what it was playing
        if (b?.track) {
          Player.load(b.queue, Math.max(0, b.idx), { local: true });
          if (b.pos > 1) Player.seekWhenReady(b.pos);
          if (!b.playing) setTimeout(() => Player.pause(), 400);
          toast("Casting ended: back to what was on");
        }
      }
    },
  },
  cast: {
    noun: "song", emptySub: "Pick a song to play there",
    none: "No screen found. Open Encore on another device (same profile) and turn on Account → Use this device as a screen.",
    armedText: (sc) => `Casting to ${sc.name}: now pick something to play there`,
    what: (sc) => sc.now?.track ? `${sc.now.playing ? "Playing" : "Paused"}: ${sc.now.track.title}` : "Nothing playing",
    stopLocal: () => Player.stop(),
    bridge: () => window.EncoreAndroid,
    appState: (sc, st) => ({ screen: sc.name, title: st.track.title || "", artist: artistNames(st.track),
      art: st.track.thumb ? new URL(img(st.track.thumb, 544), location.href).href : "", playing: !!st.playing,
      pos: Math.round((st.pos || 0) * 1000), dur: Math.round((st.dur || 0) * 1000) }),
  },
  // (a Chromecast is sent the song through the player itself: AudioOut)
  chrome: { available: () => CastBackend.available(), screen: () => ({ id: "chromecast", name: "Chromecast", chromecast: true }),
    first: (sc) => CastBackend.start().catch((e) => toast(e.message)) },
});

async function castToScreen(sc, tracks, from) {
  const t = tracks[from] || tracks[0];
  const at = Player.info().track?.id === t.id ? Math.floor(Player.info().pos) : 0;
  await screenCmd(sc, { cmd: "play", track: t, at, queue: tracks.slice(from, from + 300), shuffle: Player.info().shuffle });
  Player.stop();   // it plays there now ("Continue here" brings it back)
  Cast.start(sc);
  location.hash = `#/remote/${enc(sc.id)}`;
}
// Connected to a screen with nothing sent yet (the top bar's Cast button): whatever is played or queued
// from any page goes to the screen instead of this device.
function castLoad(items, start, opt = {}) {
  const sc = Cast.screen, t = items[start] || items[0];
  screenCmd(sc, { cmd: "play", track: t, at: 0, queue: items.slice(start, start + 300), shuffle: opt.shuffle !== undefined ? !!opt.shuffle : Player.info().shuffle, radio: !!opt.radio })
    .then(() => { Cast.start(sc); toast(`Playing on ${sc.name}: ${t.title}`); }).catch((e) => toast(e.message));   // (start again: no longer "nothing sent yet")
}
function castEnqueue(tracks, next) {
  const sc = Cast.screen;
  screenCmd(sc, { cmd: "enqueue", next, tracks: tracks.slice(0, 100) })
    .then(() => { Cast.start(sc); toast(next ? `Playing next on ${sc.name}` : `Added to the queue on ${sc.name}`); }).catch((e) => toast(e.message));
}
// the top bar's Cast button: connected already, it opens the remote; with a song playing it sends it; otherwise it
// just connects, and you pick what to play (from any page)
const castFirst = () => castFirstKit(async () => {
  const i = Player.info();
  if (!i.queue.length) return false;
  await castMenu(i.queue, Math.max(0, i.idx));
  return true;
});
const topCast = $("#top-cast");
if (topCast) { topCast.hidden = !!tvMode; topCast.onclick = castFirst; }

// "Play on…": the songs (from where you are in them) to a screen or a Chromecast
async function castMenu(tracks, from = 0) {
  if (!tracks?.length) { toast("Play a song first"); return; }
  const sc = await pickScreen();
  if (!sc) return;
  if (sc.chromecast) { CastBackend.start().catch((e) => toast(e.message)); return; }
  try {
    if (sc.now?.track && sc.now.track.id !== tracks[from].id) {
      const how = await chooseOne(`${sc.name} is playing “${sc.now.track.title}”`, [
        { label: `Play “${tracks[from].title}” there instead`, icon: "cast", value: "play" },
        { label: "Keep it, and control it from here", icon: "play", value: "control" }]);
      if (!how) return;
      if (how === "control") return takeOver(sc);
    }
    await castToScreen(sc, tracks, from);
  } catch (e) { toast(e.message); }
}

async function renderRemote(tok, sid) {
  let sc;
  try { sc = (await api("/api/screens")).screens.find((x) => x.id === sid); } catch (e) { view.innerHTML = failed(e); return; }
  if (stale(tok)) return;
  if (!sc) { view.innerHTML = '<div class="empty">That screen isn\'t open any more. Open Encore on it, then cast again.</div>'; return; }
  Cast.start(sc, sc.state);
  let st = Cast.state, rm = null;
  const cmd = Cast.cmd;
  view.innerHTML = `<div class="remote">
    <p class="muted small">${svg("cast")} Playing on <b>${esc(sc.name)}</b></p>
    <div class="remote-art"><img id="r-art" alt=""></div>
    <h1 id="r-title" class="w-title"></h1><div id="r-sub" class="muted"></div>
    <div class="remote-bar"><input id="r-seek" type="range" min="0" max="100" value="0" aria-label="Seek" class="remote-seek"></div>
    <div class="remote-time"><span id="r-pos">0:00</span><span id="r-dur">0:00</span></div>
    <div class="remote-row">
      <button class="ctl big toggle" id="r-shuffle" aria-label="Shuffle" aria-pressed="false">${svg("shuffle")}</button>
      <button class="ctl big" id="r-prev" aria-label="Previous">${svg("prev")}</button>
      <button class="ctl big" id="r-play" aria-label="Play or pause"></button>
      <button class="ctl big" id="r-next" aria-label="Next">${svg("next")}</button>
      <button class="ctl big toggle" id="r-repeat" aria-label="Repeat" aria-pressed="false">${svg("repeat")}</button>
    </div>
    <div class="remote-row">
      <button class="btn" id="r-voldn" aria-label="Volume down">${svg("vollow")} −</button><span id="r-vol" class="muted small"></span>
      <button class="btn" id="r-volup" aria-label="Volume up">${svg("vol")} +</button>
    </div>
    <div class="remote-row"><button class="btn" id="r-sync" aria-label="Reconnect to the screen">${svg("cast")} Reconnect</button><button class="btn" id="r-here">Continue here</button><button class="btn danger" id="r-stop">Stop casting</button></div>
    <p id="r-lost" class="muted small" hidden></p></div>`;
  const draw = () => {
    const t = st.track || {};
    $("#r-title").textContent = t.title || "Nothing playing yet";
    $("#r-sub").textContent = artistNames(t);
    const art = $("#r-art"); if (t.thumb && art.dataset.src !== t.thumb) { art.dataset.src = t.thumb; art.src = img(t.thumb, 544); }
    if (!rm?.dragging) { $("#r-seek").max = String(Math.max(1, Math.floor(st.dur || 0))); $("#r-seek").value = String(Math.floor(st.pos || 0)); }
    $("#r-pos").textContent = fmtTime(st.pos || 0); $("#r-dur").textContent = fmtTime(st.dur || 0);
    setIcon($("#r-play"), st.playing ? "pause" : "play");
    $("#r-vol").textContent = st.volume != null ? `Volume ${Math.round(st.volume)}` : "";
    $("#r-shuffle").classList.toggle("on", !!st.shuffle); $("#r-shuffle").setAttribute("aria-pressed", String(!!st.shuffle));
    $("#r-repeat").classList.toggle("on", st.repeat && st.repeat !== "off"); $("#r-repeat").setAttribute("aria-pressed", String(!!st.repeat && st.repeat !== "off"));
    setIcon($("#r-repeat"), st.repeat === "one" ? "repeat1" : "repeat");
    const lost = $("#r-lost"); lost.hidden = !Cast.lost; lost.textContent = Cast.lost ? `Reconnecting to ${sc.name}… (what's on keeps playing)` : "";
  };
  draw();
  // play/pause, next, volume, seek, Reconnect, Stop casting, Continue here: shared (web-shared/screens.js)
  rm = wireRemote({ sc, get st() { return st; }, set st(v) { st = v; }, draw, fmtTime,
    here: async (t, at) => { if (t) { Player.load([t], 0, { radio: true }); Player.seekWhenReady(at); location.hash = "#/"; } } });
  $("#r-prev").onclick = () => cmd({ cmd: "previous" });
  $("#r-shuffle").onclick = () => { st.shuffle = !st.shuffle; draw(); cmd({ cmd: "shuffle", on: st.shuffle }); };
  $("#r-repeat").onclick = () => { st.repeat = { off: "all", all: "one", one: "off" }[st.repeat || "off"]; draw(); cmd({ cmd: "repeat", mode: st.repeat }); };
}

// ------------------------------------------------------------- sign in
// sign-in code, "Sign in a TV", app & updates, app lock, passkeys (web-shared/account.js)
const { TvCode, linkPanel, wireLink, Updates, registerAppCert, appLockPanel, wireAppLock, passkeyPanel, wirePasskeys } = AccountKit({
  $, esc, api, toast, store, state, get tvMode() { return tvMode; }, version: APP_VERSION, app: "music", bridge: () => window.EncoreAndroid,
  apkUrl: "/api/android/apk", apkFor: "for phones and tablets", reload: () => Updater.reloadNow(), start: (user) => start(user),
});

const Gate = (() => {
  const gate = $("#gate");
  const logo = $(".brand .logo").outerHTML;
  function app(on) {
    gate.hidden = on;
    for (const id of ["#topbar", "#view", "#bottom-nav"]) $(id).hidden = !on;
    document.body.classList.toggle("has-nav", on);
    if (!on) { $("#player").hidden = true; document.documentElement.style.setProperty("--player-h", "0px"); }
  }
  function form(kind, setupCode) {
    app(false);
    const setup = kind === "setup";
    const tvCodeBox = setup || !tvMode ? "" : `<div class="gate-code first" id="gate-code">
        <h2>Sign in with your phone</h2>
        <p class="muted small">On a phone or computer signed in to Encore, open Account → <b>Sign in a TV</b>, and enter:</p>
        <div class="code-big" id="gate-code-n">…</div><p class="muted small">Or type your profile name and password below.</p></div>`;
    gate.innerHTML = `<form class="gate-box" id="gate-form" autocomplete="on">
      ${logo}<h1>${setup ? "Welcome to Encore" : "Who's listening?"}</h1>
      ${tvCodeBox}
      <p class="muted">${setup ? "Create the first profile. It becomes the admin, and can add profiles for everyone else." : "Sign in to your profile."}</p>
      ${setup && setupCode ? '<label>Setup code (run: docker compose logs encore)<input class="field" name="code" required autocomplete="one-time-code"></label>' : ""}
      <label>Profile name<input class="field" name="username" required maxlength="32" autocomplete="username" autocapitalize="none"></label>
      <label>Password<input class="field" type="password" name="password" required minlength="${setup ? 8 : 1}" autocomplete="${setup ? "new-password" : "current-password"}"></label>
      ${setup ? '<label>Password again<input class="field" type="password" name="password2" required minlength="8" autocomplete="new-password"></label>' : ""}
      <button class="btn accent" type="submit">${setup ? "Create admin profile" : "Sign in"}</button>
      ${!setup && window.Passkey?.supported() && !tvMode ? `<button class="btn" type="button" id="gate-pk">Sign in with a passkey</button>` : ""}
      <div class="err" id="gate-err" role="alert"></div>
      ${setup ? "" : '<p class="muted small">No profile yet? Ask whoever runs this server to make you one.</p>'}
    </form>`;
    const f = $("#gate-form");
    if (!setup) TvCode.begin();
    if (!tvMode) f.querySelector("input").focus();   // (on a TV, no keyboard pops up by itself)
    $("#gate-pk")?.addEventListener("click", async () => {
      $("#gate-err").textContent = "";
      try { start((await Passkey.signIn(api)).user); } catch (er) { $("#gate-err").textContent = er.message; }
    });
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
    try { st = await api("/api/auth/state", { timeout: 6000 }); Features.set(st?.features); }
    catch {
      // offline with a remembered profile: let them play what's saved on this device
      const last = store.get("lastUser", null);
      if (last) { start(last, true); return; }
      app(false); gate.innerHTML = `<div class="gate-box">${logo}<h1>Can't reach your server</h1><p class="muted">Check you're connected to Tailscale, then try again.</p><button class="btn" id="gate-retry">Try again</button></div>`;
      $("#gate-retry").onclick = () => location.reload();
      return;
    }
    state.version = st.version;
    state.tvUrl = st.tv_url || null;
    if (st.version && st.version !== APP_VERSION) Updater.check(true);   // the server is newer than this copy of the app
    if (st.user) { window.SiteLock?.arm(api); start(st.user); }
    else form(st.setup_needed ? "setup" : "login", st.setup_code);
  }
  function signedOut() {
    if (!state.me) return;
    state.me = null; Player.stop(); form("login");
  }
  return { check, app, signedOut, form };
})();

async function start(user, offline = false) {
  const switched = state.me && state.me.id !== user.id;
  state.me = user;
  store.set("lastUser", user);
  Gate.app(true);
  drawAvatar();
  Device.load();
  if (switched) Player.stop();
  if (!offline) {
    try { await refreshMine(); } catch { /* offline: keep going */ }
    pollDownloads();
    Device.verify().catch(() => {});
  } else {
    await refreshMine().catch(() => {});   // your playlists, likes… as this device last saw them
    startedOffline = true;
  }
  Player.restore();
  updateOnline();
  route();
  if (!offline) onlineParts(user);
  if (tvMode) TvBox.settle();   // (the remote: the focus onto the first thing)
}
// what needs the server, at the start or once it's back after starting offline
function onlineParts(user) {
  Screen.start(); Cast.resume();   // a TV box (or a device switched on in Account) listens for its profile's phones
  Updates.load();   // a dot on the avatar when a new app (or, for admins, server) is ready
  registerAppCert(user);
}
let startedOffline = false;
Net.onChange(async (ok) => {
  if (!ok || !startedOffline || !state.me) return;
  startedOffline = false;
  await refreshMine().catch(() => {});
  pollDownloads();
  Device.verify().catch(() => {});
  onlineParts(state.me);
  route();   // the page you're on, now with everything
});
async function signOut() {
  try { await api("/api/auth/logout", { method: "POST" }); } catch { /* ignore */ }
  Player.stop();
  Screen.stop(); Cast.end();
  store.del("lastUser");
  try { await caches.delete("en-data"); } catch { /* ignore */ }   // other people's pages shouldn't linger
  state.me = null;
  Gate.form("login");
}
function drawAvatar() {
  const a = $("#avatar"), yt = state.me?.youtube;
  a.innerHTML = yt?.thumb ? `<img src="${img(yt.thumb, 60)}" alt="">` : esc((state.me?.username || "?").slice(0, 1).toUpperCase());
  a.title = state.me ? `${state.me.username}${yt ? " · YouTube: " + yt.name : ""}` : "";
  Updates.badge();
}

// ----------------------------------------------------------------- router
let routeTok = 0;
function route() {
  if (!state.me) return;
  const h = location.hash.replace(/^#/, "") || "/";
  const [path, query] = h.split("?");
  const qs = new URLSearchParams(query || "");
  const tok = ++routeTok;
  const nav = path.startsWith("/search") ? "search" : path === "/" ? "home" : /^\/(library|liked|history|downloads|device|mine)/.test(path) ? "library" : "";
  $$("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === nav));
  const m = (re) => path.match(re);
  let r;
  if (path === "/") return renderHome(tok);
  if (path === "/search") return renderSearch(tok, qs.get("q") || "", qs.get("f") || "");
  if (path === "/open") return openLink(qs.get("u") || "");
  if ((r = m(/^\/album\/(.+)$/))) return renderAlbum(tok, decodeURIComponent(r[1]));
  if ((r = m(/^\/artist\/([^/]+)\/(albums|singles)$/))) return renderArtistAlbums(tok, decodeURIComponent(r[1]), r[2], qs.get("p") || "", qs.get("b") || "");
  if ((r = m(/^\/artist\/(.+)$/))) return renderArtist(tok, decodeURIComponent(r[1]));
  if ((r = m(/^\/playlist\/(.+)$/))) return renderPlaylist(tok, decodeURIComponent(r[1]));
  if ((r = m(/^\/mine\/(\d+)$/))) return renderMine(tok, +r[1]);
  if (path === "/library") return renderLibrary(tok);
  if (path === "/liked") return renderLiked(tok);
  if (path === "/history") return renderHistory(tok);
  if (path === "/downloads") return renderDownloads(tok);
  if (path === "/device") return renderDevice(tok);
  if ((r = m(/^\/remote\/([A-Za-z0-9_-]{8,40})$/))) return renderRemote(tok, r[1]);
  if (path === "/account") return renderAccount(tok);
  if (path === "/admin") return renderAdmin(tok);
  view.innerHTML = `<div class="empty">${/^\/(artist|album|playlist)\/?$/.test(path) ? "YouTube didn't give us a link for that one. Try searching for it again." : "Page not found."} <a href="#/">Go home</a></div>`;
}
// Back (and Forward) return to where you were on a page: each history entry keeps its own scroll position
let scrollSave = 0;
window.addEventListener("scroll", () => {
  clearTimeout(scrollSave);
  const at = location.hash;
  scrollSave = setTimeout(() => {
    if (location.hash !== at) return;   // (gone to another page meanwhile: not that one's place)
    try { history.replaceState({ ...(history.state || {}), y: Math.round(scrollY) }, ""); } catch { /* ignore */ }
  }, 150);
}, { passive: true });
function restoreScroll(y) {   // once the page is long enough again (it's fetched anew), or after 4 s
  const until = Date.now() + 4000;
  const go = () => {
    if (document.documentElement.scrollHeight >= y + innerHeight || Date.now() > until) { window.scrollTo(0, y); return; }
    requestAnimationFrame(go);
  };
  go();
}
window.addEventListener("hashchange", () => {
  clearTimeout(scrollSave);
  const y = history.state?.y;   // (a page you're coming back to; a new one has none)
  route(); window.scrollTo(0, 0);
  if (y) restoreScroll(y);
});
const stale = (tok) => tok !== routeTok;
// A YouTube Music link handed over by another app (the Android app: a link opened from a browser or Discord, or Share):
// a song plays, anything else opens its page
async function openLink(u) {
  const l = window.YtLink?.parse(u);
  if (!l) { toast("That isn't a link Encore can open"); location.replace("#/"); return; }
  if (l.kind === "video") {
    location.replace("#/");
    try { Player.load([await api(`/api/song/${enc(l.id)}`)], 0, { radio: settings().autoplay !== false }); }
    catch (e) { toast("Couldn't open that song: " + e.message); }
    return;
  }
  location.replace(l.kind === "playlist" ? `#/playlist/${enc(l.id)}` : l.kind === "album" ? `#/album/${enc(l.id)}` : l.kind === "artist" ? `#/artist/${enc(l.id)}`
    : `#/search?q=${enc(l.kind === "search" ? l.q : l.id)}`);
}

// ------------------------------------------------------------------ pages
async function renderHome(tok) {
  view.innerHTML = `<div class="skel" style="height:28px;width:180px;margin:20px 0"></div><div class="skel" style="height:220px"></div>`;
  if (!isOnline()) return renderDevice(tok, true);
  try {
    const { sections } = await api("/api/home");
    if (stale(tok)) return;
    const hello = new Date().getHours() < 12 ? "Good morning" : new Date().getHours() < 18 ? "Good afternoon" : "Good evening";
    view.innerHTML = `<h1>${hello}, ${esc(state.me.username)}</h1>
      ${state.me.youtube ? "" : '<div class="muted small">Tip: sign in to YouTube on the <a href="#/account">Account page</a> for your own recommendations and library.</div>'}
      <div id="home-follow"></div>
      ${sections.map((s) => shelf(s.title, s.items)).join("") || '<div class="empty">Nothing here yet. Try searching for something.</div>'}`;
    // new albums and singles from the artists you follow, at the top (asked apart: it takes a moment)
    if (state.follows.size) api("/api/follows/new").then(({ items }) => {
      const box = !stale(tok) && $("#home-follow");
      if (box && items.length) box.innerHTML = shelf("New from artists you follow", items, { more: '<a class="btn ghost small" href="#/library">Following</a>' });
    }).catch(() => {});
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// --- search
const FILTERS = [["", "All"], ["songs", "Songs"], ["videos", "Videos"], ["albums", "Albums"], ["artists", "Artists"], ["playlists", "Community playlists"], ["featured_playlists", "Featured playlists"]];
async function renderSearch(tok, q, f) {
  const recent = store.get(ukey("recentSearches"), []);
  view.innerHTML = `
    <form class="search-box" id="page-search" autocomplete="off" role="search">
      <span class="ts-icon">${svg("search")}</span>
      <input id="page-q" type="search" placeholder="Search songs, albums, artists" value="${esc(q)}" aria-label="Search" enterkeyhint="search">
    </form>
    <ul id="page-sugg" class="sugg" hidden></ul>
    ${q ? `<div class="chips">${FILTERS.map(([v, l]) => `<a class="chip ${f === v ? "active" : ""}" href="#/search?q=${enc(q)}${v ? "&f=" + v : ""}">${l}</a>`).join("")}</div>` : ""}
    <div id="results">${q ? loading() : recent.length ? `<h2>Recent searches</h2><div class="chips" style="flex-wrap:wrap">${recent.map((r) => `<a class="chip" href="#/search?q=${enc(r)}">${esc(r)}</a>`).join("")}</div>` : '<div class="empty">Find any song, album, artist or playlist on YouTube Music.</div>'}</div>`;
  Search.attach($("#page-q"), $("#page-sugg"), $("#page-search"));
  $("#top-q").value = q;
  if (!q) { if (window.innerWidth < 900) $("#page-q").focus(); return; }
  store.set(ukey("recentSearches"), [q, ...recent.filter((r) => r.toLowerCase() !== q.toLowerCase())].slice(0, 12));
  try {
    const { results } = await api(`/api/search?q=${enc(q)}${f ? "&f=" + f : ""}`);
    if (stale(tok)) return;
    const el = $("#results");
    if (!results.length) { el.innerHTML = `<div class="empty">No results for “${esc(q)}”.</div>`; return; }
    if (f) {
      const tracks = results.filter((r) => r.type === "track");
      const list = regList(tracks, { radio: true });
      el.innerHTML = tracks.length === results.length
        ? `<div class="tracks">${tracks.map((t, i) => trackRow(t, i, list)).join("")}</div>`
        : `<div class="card-grid">${results.map((c) => card(c, list, 0)).join("")}</div>`;
      return;
    }
    // "All": grouped like YouTube Music
    const groups = new Map();
    for (const r of results) { const k = r.category || "Results"; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
    el.innerHTML = [...groups].map(([cat, items]) => {
      const tracks = items.filter((x) => x.type === "track");
      if (tracks.length === items.length) {
        const list = regList(tracks, { radio: true });
        return `<h2>${esc(cat)}</h2><div class="tracks">${tracks.map((t, i) => trackRow(t, i, list)).join("")}</div>`;
      }
      return shelf(cat, items, { rows: false });
    }).join("");
  } catch (e) { if (!stale(tok)) $("#results").innerHTML = failed(e); }
}

// search box with suggestions (top bar on computers, the search page on phones)
const Search = (() => {
  function attach(input, list, formEl) {
    let t = null, seq = 0;
    const hide = () => { list.hidden = true; };
    input.addEventListener("input", () => {
      clearTimeout(t);
      const q = input.value.trim();
      if (!q) { hide(); return; }
      t = setTimeout(async () => {
        const my = ++seq;
        try {
          const { suggestions } = await api(`/api/suggest?q=${enc(q)}`);
          if (my !== seq || input.value.trim() !== q) return;
          list.innerHTML = suggestions.map((s) => `<li><button type="button" data-s="${esc(s)}">${svg("search")}<span>${esc(s)}</span></button></li>`).join("");
          list.hidden = !suggestions.length || document.activeElement !== input;
        } catch { hide(); }
      }, 180);
    });
    list.addEventListener("mousedown", (e) => e.preventDefault());
    list.addEventListener("click", (e) => { const b = e.target.closest("[data-s]"); if (b) go(b.dataset.s); });
    input.addEventListener("blur", () => setTimeout(hide, 150));
    input.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
    formEl.addEventListener("submit", (e) => { e.preventDefault(); go(input.value); });
    function go(q) {
      q = q.trim(); if (!q) return;
      hide(); input.blur();
      location.hash = `#/search?q=${enc(q)}`;
    }
  }
  return { attach };
})();
Search.attach($("#top-q"), $("#top-sugg"), $("#top-search"));
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !e.target.matches("input, textarea, select") && window.innerWidth >= 900) { e.preventDefault(); $("#top-q").focus(); }
});

// --- album
async function renderAlbum(tok, id) {
  view.innerHTML = loading();
  try {
    const a = await api(`/api/album/${enc(id)}`);
    if (stale(tok)) return;
    const list = regList(a.tracks, {});
    view.innerHTML = `
      <div class="hero"><img src="${img(a.thumb, 544)}" alt="">
        <div><h1>${esc(a.title)}</h1>
          <div class="meta">${esc(a.type)} • ${artistLinks(a)}${a.year ? " • " + esc(a.year) : ""}</div>
          <div class="meta small">${songs(a.tracks.length)} • ${fmtLong(a.duration || 0)}</div>
          ${a.description ? `<div class="desc">${esc(a.description)}</div>` : ""}
          <div class="actions">
            <button class="btn primary" id="a-play">${svg("play")} Play</button>
            <button class="btn" id="a-shuffle">${svg("shuffle")} Shuffle</button>
            <button class="icon-btn" id="a-like" aria-pressed="false"></button>
            <button class="icon-btn" id="a-more" aria-label="More options">${svg("more")}</button>
          </div></div></div>
      <div class="tracks">${a.tracks.map((t, i) => trackRow(t, i, list, { numbered: true, album: false })).join("")}</div>
      ${a.others?.length ? shelf("Other versions", a.others) : ""}`;
    $("#a-play").onclick = () => Player.load(a.tracks, 0, { radio: settings().autoplay !== false });
    $("#a-shuffle").onclick = () => Player.load(a.tracks, Math.floor(Math.random() * a.tracks.length), { shuffle: true });
    $("#a-more").onclick = () => openListMenu(a.title, a.tracks);
    const heart = $("#a-like");
    const drawHeart = () => { const on = state.albums.has(id); heart.innerHTML = svg(on ? "heartOn" : "heart"); heart.classList.toggle("on", on);
      heart.setAttribute("aria-pressed", String(on)); heart.setAttribute("aria-label", on ? "Remove the album from your library" : "Save the album to your library"); };
    drawHeart();
    heart.onclick = async () => { heart.disabled = true; await setAlbumSaved({ ...a, id }, !state.albums.has(id)); heart.disabled = false; drawHeart(); };
    Player.highlight();
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// --- artist
async function renderArtist(tok, id) {
  view.innerHTML = loading();
  try {
    const a = await api(`/api/artist/${enc(id)}`);
    if (stale(tok)) return;
    const list = regList(a.songs, {});
    // the full list lives under the section's own id (not always the artist's)
    const more = (kind, params, browse) => params ? `<a class="btn ghost small" href="#/artist/${enc(id)}/${kind}?p=${enc(params)}&b=${enc(browse || id)}">More</a>` : "";
    view.innerHTML = `
      <div class="hero artist"><img src="${img(a.thumb, 544)}" alt="">
        <div><h1>${esc(a.name)}</h1>
          <div class="meta">${[a.subscribers && a.subscribers + " subscribers", a.monthly && a.monthly + " monthly listeners"].filter(Boolean).map(esc).join(" • ")}</div>
          ${a.description ? `<div class="desc">${esc(a.description)}</div>` : ""}
          <div class="actions">
            ${a.shuffleId ? `<button class="btn primary" id="ar-shuffle">${svg("shuffle")} Shuffle</button>` : ""}
            ${a.radioId ? `<button class="btn" id="ar-radio">${svg("radio")} Radio</button>` : ""}
            <button class="btn" id="ar-follow" aria-pressed="false"></button>
          </div></div></div>
      ${a.songs.length ? `<div class="shelf-head"><h2>Songs</h2>${a.songsPlaylist ? `<a class="btn ghost small" href="#/playlist/${enc(a.songsPlaylist)}">Show all</a>` : ""}</div>
        <div class="tracks">${a.songs.map((t, i) => trackRow(t, i, list)).join("")}</div>` : ""}
      ${shelf("Albums", a.albums, { more: more("albums", a.albumsParams, a.albumsBrowse) })}
      ${shelf("Singles & EPs", a.singles, { more: more("singles", a.singlesParams, a.singlesBrowse) })}
      ${shelf("Videos", a.videos, { rows: false })}
      ${shelf("Fans might also like", a.related)}`;
    const radio = async (pid, shuffle) => {
      try { const { tracks } = await api(`/api/radio?list=${enc(pid)}`); if (tracks.length) Player.load(tracks, 0, { shuffle, radio: true }); else toast("Nothing to play"); }
      catch (e) { toast(e.message); }
    };
    $("#ar-shuffle")?.addEventListener("click", () => radio(a.shuffleId, false));
    $("#ar-radio")?.addEventListener("click", () => radio(a.radioId, false));
    const fb = $("#ar-follow");
    const drawFollow = () => { const on = state.follows.has(id); fb.innerHTML = `${svg(on ? "following" : "follow")} ${on ? "Following" : "Follow"}`; fb.setAttribute("aria-pressed", String(on)); fb.classList.toggle("on", on); };
    drawFollow();
    fb.onclick = async () => { fb.disabled = true; await setFollow({ id, name: a.name, thumb: a.thumb }, !state.follows.has(id)); fb.disabled = false; drawFollow(); };
    Player.highlight();
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

async function renderArtistAlbums(tok, id, kind, params, browse) {
  view.innerHTML = loading();
  try {
    const { items } = await api(`/api/artist/${enc(browse || id)}/albums?params=${enc(params)}&kind=${kind}&artist=${enc(id)}`);
    if (stale(tok)) return;
    view.innerHTML = `<h1>${kind === "singles" ? "Singles & EPs" : "Albums"}</h1><div class="card-grid">${items.map((c) => card(c, 0, 0)).join("")}</div>`;
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// --- YouTube playlist
async function renderPlaylist(tok, id) {
  view.innerHTML = loading();
  try {
    const p = await api(`/api/playlist/${enc(id)}`);
    if (stale(tok)) return;
    if (p.kind === "album") { location.replace(`#/album/${enc(p.id)}`); return; }
    const list = regList(p.tracks, {});
    view.innerHTML = `
      <div class="hero"><img src="${img(p.thumb, 544)}" alt="">
        <div><h1>${esc(p.title)}</h1>
          <div class="meta">${esc(p.author || "")}${p.count ? ` • ${esc(p.count)} songs` : ""}</div>
          ${p.description ? `<div class="desc">${esc(p.description)}</div>` : ""}
          <div class="actions">
            <button class="btn primary" id="p-playall">${svg("play")} Play</button>
            <button class="btn" id="p-shuf">${svg("shuffle")} Shuffle</button>
            <button class="btn" id="p-copy">${svg("plList")} Save a copy</button>
            <button class="icon-btn" id="p-more" aria-label="More options">${svg("more")}</button>
          </div></div></div>
      <div class="tracks">${p.tracks.map((t, i) => trackRow(t, i, list)).join("") || '<div class="empty">This playlist is empty.</div>'}</div>`;
    $("#p-playall").onclick = () => p.tracks.length && Player.load(p.tracks, 0, { radio: settings().autoplay !== false });
    $("#p-shuf").onclick = () => p.tracks.length && Player.load(p.tracks, Math.floor(Math.random() * p.tracks.length), { shuffle: true });
    $("#p-more").onclick = () => openListMenu(p.title, p.tracks);
    $("#p-copy").onclick = async () => {
      try { await api("/api/playlists", { method: "POST", body: { name: p.title, tracks: p.tracks } }); await reloadPlaylists(); toast("Saved to your library"); }
      catch (e) { toast(e.message); }
    };
    Player.highlight();
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// --- your own playlist
async function renderMine(tok, id) {
  view.innerHTML = loading();
  try {
    const p = await api(`/api/playlists/${id}`);
    if (stale(tok)) return;
    const list = regList(p.tracks, { ctx: { localPlaylist: id } });
    const total = p.tracks.reduce((a, t) => a + (t.duration || 0), 0);
    view.innerHTML = `
      <div class="hero"><img src="${img(p.tracks[0]?.thumb, 544)}" alt="">
        <div><h1>${esc(p.name)}</h1>
          <div class="meta">Your playlist • ${songs(p.tracks.length)}${total ? " • " + fmtLong(total) : ""}</div>
          <div class="actions">
            <button class="btn primary" id="m-play" ${p.tracks.length ? "" : "disabled"}>${svg("play")} Play</button>
            <button class="btn" id="m-shuf" ${p.tracks.length ? "" : "disabled"}>${svg("shuffle")} Shuffle</button>
            <button class="icon-btn" id="m-more" aria-label="More options">${svg("more")}</button>
          </div></div></div>
      <div class="tracks" id="mine-rows"></div>`;
    drawMineRows(list);
    dragRows($("#mine-rows"), ".trow");
    $("#mine-rows").addEventListener("rowmove", (e) => moveInLocal(id, list, e.detail.from, e.detail.to));
    $("#m-play").onclick = () => Player.load(p.tracks, 0, { radio: settings().autoplay !== false });
    $("#m-shuf").onclick = () => Player.load(p.tracks, Math.floor(Math.random() * p.tracks.length), { shuffle: true });
    $("#m-more").onclick = () => openListMenu(p.name, p.tracks, [
      { icon: "edit", label: "Rename", run: async () => {
        const name = prompt("New name", p.name); if (!name?.trim()) return;
        try { await api(`/api/playlists/${id}`, { method: "POST", body: { name: name.trim() } }); await reloadPlaylists(); route(); } catch (e) { toast(e.message); }
      } },
      { icon: "trash", label: "Delete playlist", danger: true, run: async () => {
        if (!confirm(`Delete "${p.name}"?`)) return;
        try { await api(`/api/playlists/${id}`, { method: "DELETE" }); await reloadPlaylists(); location.hash = "#/library"; } catch (e) { toast(e.message); }
      } },
    ]);
    Player.highlight();
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

// --- library
async function renderLibrary(tok) {
  const item = (href, art, title, sub) => `<a class="lib-item" href="${href}">${art}<div style="min-width:0"><div class="li-title">${esc(title)}</div><div class="li-sub">${esc(sub)}</div></div><span></span></a>`;
  const ico = (name, cls = "") => `<span class="li-art ${cls}">${svg(name)}</span>`;
  const draw = () => {
    const yt = state.youtube;
    view.innerHTML = `<div class="shelf-head" style="margin-top:4px"><h1>Library</h1><button class="btn small" id="new-pl">${svg("plList")} New playlist</button></div>
      <div class="lib-grid">
        ${item("#/liked", ico("heartOn", "liked"), "Liked songs", songs(state.likes.size))}
        ${item("#/downloads", ico("server"), "Downloads", `${songs(Object.keys(state.server).length)} on your server`)}
        ${item("#/device", ico("phone"), "On this device", `${songs(Device.list().length)}, play offline`)}
        ${item("#/history", ico("history"), "History", "Recently played")}
      </div>
      ${state.albums.size ? `<h2>Saved albums</h2><div class="card-grid">${[...state.albums.values()].map((a) => card({ type: "album", id: a.id, title: a.title, thumb: a.thumb,
        subtitle: [a.type || "Album", (a.artists || []).map((x) => x.name).join(", "), a.year].filter(Boolean).join(" • ") }, 0, 0)).join("")}</div>` : ""}
      ${state.follows.size ? `<h2>Artists you follow</h2><div class="card-grid">${[...state.follows.values()].map((a) => card({ type: "artist", id: a.id, title: a.name, subtitle: "Artist", thumb: a.thumb }, 0, 0)).join("")}</div>` : ""}
      <h2>Your playlists</h2>
      <div class="lib-grid">${state.playlists.map((p) => item(`#/mine/${p.id}`, p.thumb ? `<img class="li-art" loading="lazy" src="${img(p.thumb, 120)}" alt="">` : ico("library"), p.name, songs(p.count))).join("") ||
        '<div class="muted small">No playlists yet. Use “Add to playlist” on any song, or “Save a copy” on a YouTube playlist.</div>'}</div>
      ${yt === null ? "" : yt.signed_in
        ? `<h2>From YouTube Music</h2><div class="card-grid">${yt.playlists.map((c) => card(c, 0, 0)).join("") || '<div class="muted small">No playlists in your YouTube library.</div>'}</div>`
        : '<h2>From YouTube Music</h2><div class="muted small">Sign in to YouTube on the <a href="#/account">Account page</a> to see your YouTube playlists here too.</div>'}`;
    $("#new-pl").onclick = async () => {
      const name = prompt("Playlist name"); if (!name?.trim()) return;
      try { const r = await api("/api/playlists", { method: "POST", body: { name: name.trim() } }); await reloadPlaylists(); location.hash = `#/mine/${r.id}`; } catch (e) { toast(e.message); }
    };
  };
  draw();
  if (!isOnline()) return;
  try {
    await refreshMine();
    state.youtube = await api("/api/youtube/library");
    if (!stale(tok)) draw();
  } catch (e) { if (!stale(tok) && state.youtube === null) { state.youtube = { signed_in: false, playlists: [] }; } }
}

async function simpleList(tok, title, fetcher, opt = {}) {
  view.innerHTML = loading();
  try {
    const tracks = await fetcher();
    if (stale(tok)) return;
    const list = regList(tracks, { ctx: opt.ctx || {} });
    view.innerHTML = `<div class="shelf-head" style="margin-top:4px"><h1>${esc(title)}</h1>
        <div class="actions" style="margin:0">${tracks.length ? `<button class="btn primary small" id="sl-play">${svg("play")} Play</button><button class="btn small" id="sl-shuf">${svg("shuffle")} Shuffle</button><button class="icon-btn" id="sl-more" aria-label="More options">${svg("more")}</button>` : ""}${opt.extraBtn || ""}</div></div>
      ${opt.top || ""}
      <div class="tracks">${tracks.map((t, i) => trackRow(t, i, list)).join("") || `<div class="empty">${opt.empty || "Nothing here yet."}</div>`}</div>`;
    if (tracks.length) {
      $("#sl-play").onclick = () => playFromList(Lists.get(list), 0, false);
      $("#sl-shuf").onclick = () => Player.load(tracks, Math.floor(Math.random() * tracks.length), { shuffle: true });
      $("#sl-more").onclick = () => openListMenu(title, tracks, opt.menu || []);
    }
    opt.after?.(tracks);
    Player.highlight();
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}
const renderLiked = (tok) => simpleList(tok, "Liked songs", async () => (await api("/api/likes")).tracks, { empty: "Tap ♡ on any song to keep it here." });
const renderHistory = (tok) => simpleList(tok, "History", async () => (await api("/api/history")).tracks, {
  empty: "Songs you play show up here.",
  menu: [{ icon: "trash", label: "Clear history", danger: true, run: async () => { if (confirm("Clear your listening history?")) { await api("/api/history", { method: "DELETE" }); route(); } } }],
});
function renderDevice(tok, fromHome = false) {
  const saved = Device.list().map((e) => e.track);
  return simpleList(tok, fromHome ? "On this device (offline)" : "On this device", async () => saved, {
    empty: Device.supported() ? "Nothing saved yet. Use “Save to this device” on any song, album or playlist." : "Open Encore on its https:// Tailscale address to save songs for offline listening.",
    top: Device.supported() ? `<div class="muted small" style="margin-bottom:8px">${saved.length} songs • ${fmtBytes(Device.totalBytes())}${Device.busyCount() ? ` • <span class="spinner"></span> saving ${Device.busyCount()}…` : ""}</div>` : "",
    menu: [{ icon: "trash", label: "Remove all from this device", danger: true, run: async () => { if (confirm("Remove every song saved on this device?")) await Device.removeAll(); } }],
  });
}

async function renderDownloads(tok) {
  view.innerHTML = loading();
  try {
    const lib = await api("/api/server-library");
    if (stale(tok)) return;
    state.server = Object.fromEntries(lib.tracks.map((t) => [t.id, t.fmt]));
    const list = regList(lib.tracks, { ctx: { serverLib: true } });
    view.innerHTML = `<div class="shelf-head" style="margin-top:4px"><h1>Downloads</h1>
        ${lib.tracks.length ? `<div class="actions" style="margin:0"><button class="btn primary small" id="dl-play">${svg("play")} Play</button><button class="btn small" id="dl-shuf">${svg("shuffle")} Shuffle</button></div>` : ""}</div>
      <div class="muted small">Songs downloaded to your server, shared by every profile. They play from the server's disk, and “Download file” saves a tagged copy to your device.</div>
      <div class="stat-row">
        <div class="stat"><span class="muted small">Songs</span><b>${lib.tracks.length}</b></div>
        <div class="stat"><span class="muted small">Using</span><b>${fmtBytes(lib.size)}</b></div>
        <div class="stat"><span class="muted small">Free on server</span><b>${fmtBytes(lib.disk.free)}</b>
          <div class="meter"><i style="width:${(100 * (lib.disk.total - lib.disk.free) / lib.disk.total).toFixed(1)}%"></i></div></div>
      </div>
      <div id="jobs"></div>
      <div class="tracks">${lib.tracks.map((t, i) => trackRow(t, i, list)).join("") || '<div class="empty">Nothing downloaded yet. Use “Download to server” on any song, album or playlist.</div>'}</div>`;
    if (lib.tracks.length) {
      $("#dl-play").onclick = () => Player.load(lib.tracks, 0);
      $("#dl-shuf").onclick = () => Player.load(lib.tracks, Math.floor(Math.random() * lib.tracks.length), { shuffle: true });
    }
    drawJobs((await api("/api/downloads")).jobs);
    Player.highlight();
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}
const retried = new Set();   // failed jobs asked again (their new job takes their place in the list)
function drawJobs(jobs) {
  const el = $("#jobs"); if (!el) return;
  const show = jobs.filter((j) => j.state !== "done" && !retried.has(j.job)).slice(-50).reverse();
  const canRetry = (j) => Features.has("retry_downloads") && j.state === "error" && (j.mine || state.me.is_admin);
  const failedOnes = show.filter(canRetry);
  el.innerHTML = show.length ? `<div class="shelf-head"><h2>Downloading</h2>${failedOnes.length > 1 ? `<button class="btn small" data-retry-all>Retry ${failedOnes.length} failed</button>` : ""}</div>` + show.map((j) => {
    const pct = j.total_bytes ? Math.min(100, (j.done_bytes / j.total_bytes) * 100) : 0;
    const label = { queued: "Waiting", running: `${fmtBytes(j.done_bytes)}${j.total_bytes ? " of " + fmtBytes(j.total_bytes) : ""}`, error: "Failed: " + (j.error || ""), cancelled: "Cancelled" }[j.state];
    return `<div class="job"><div><b>${esc(j.track.title)}</b><div class="muted small">${esc(artistNames(j.track))} • ${esc(j.fmt.toUpperCase())} • ${esc(label)}</div></div>
      ${(j.state === "queued" || j.state === "running") && (j.mine || state.me.is_admin) ? `<button class="btn ghost small" data-cancel="${j.job}">Cancel</button>`
        : canRetry(j) ? `<button class="btn ghost small" data-retry-job="${j.job}">Retry</button>` : "<span></span>"}
      <div class="meter"><i style="width:${pct}%"></i></div></div>`;
  }).join("") + "<h2>On the server</h2>" : "";
  el.onclick = async (e) => {
    const again = e.target.closest("[data-retry-job], [data-retry-all]");
    if (again) {
      const todo = again.dataset.retryAll !== undefined ? failedOnes : show.filter((j) => String(j.job) === again.dataset.retryJob);
      try {
        for (const fmt of new Set(todo.map((j) => j.fmt))) {
          await api("/api/downloads", { method: "POST", body: { tracks: todo.filter((j) => j.fmt === fmt).map((j) => j.track), fmt } });
        }
        todo.forEach((j) => retried.add(j.job));
        toast(todo.length > 1 ? `Trying ${todo.length} downloads again` : "Trying again");
      } catch (er) { toast(er.message); }
      return pollDownloads();
    }
    const b = e.target.closest("[data-cancel]"); if (!b) return;
    await api(`/api/downloads/${b.dataset.cancel}`, { method: "DELETE" }); pollDownloads();
  };
}

// --- account & settings
// ------------------------------------------------------- app & server updates
// Account's "App & updates" box (the same in Encore TV): this app's version and the newest one
// the server has (with what's new), the page's own version, and for admins the server's update
// service. A dot on the avatar says something's ready. Asked on start and when Account opens.

// The Android apps: an admin signing in tells the server the app's certificate, so Android lets the
// app use this server's passkeys (the server publishes it at /.well-known/assetlinks.json)
// Account → App lock (the Android apps): fingerprint, face or screen lock when the app opens

// Account → Passkeys: sign in with a fingerprint, face or PIN (passkey.js)

async function renderAccount(tok) {
  const me = state.me, s = me.settings, yt = me.youtube;
  await Updates.load(true);
  if (stale(tok)) return;
  const row = (title, note, control) => `<label class="sb-row"><span>${title}${note ? `<br><span class="muted small">${note}</span>` : ""}</span>${control}</label>`;
  view.innerHTML = `
    <h1>Account</h1>
    ${Updates.panel()}

    <div class="panel"><h2 class="panel-h">Profile</h2>
      <div><b>${esc(me.username)}</b>${me.is_admin ? ' <span class="pill">admin</span>' : ""}</div>
      <div class="actions">
        <button class="btn" id="acc-pw">Change password</button>
        <button class="btn" id="acc-out">Sign out / switch profile</button>
        ${me.is_admin ? `<a class="btn" href="#/admin">Manage profiles &amp; server</a>` : ""}
      </div>
      <p class="muted small">Your password and YouTube sign-in are shared with Encore TV.</p></div>
    ${passkeyPanel()}
    ${appLockPanel()}
    ${tvMode ? "" : linkPanel()}
    <div class="panel"><h2 class="panel-h">Play from your phone</h2>
      <p class="muted small" style="margin-top:0">Other devices signed in to this profile can send songs to this one while Encore is open on it (the Cast button on the player).</p>
      <label class="sb-row"><span>Use this device as a screen</span><input type="checkbox" id="acc-screen" ${Screen.enabled() ? "checked" : ""}></label>
      <label class="sb-row"><span>Its name</span><input id="acc-screen-name" class="field" style="max-width:240px" value="${esc(Screen.name())}" maxlength="60"></label></div>

    <div class="panel"><h2 class="panel-h">YouTube account</h2>
    ${yt ? `<div style="display:flex;align-items:center;gap:12px">
        ${yt.thumb ? `<img src="${img(yt.thumb, 60)}" alt="" style="width:44px;height:44px;border-radius:50%">` : ""}
        <div style="flex:1;min-width:0"><b>${esc(yt.name || "Signed in")}</b><div class="muted small">${esc(yt.handle || "")}</div></div>
        <button class="btn ghost danger small" id="yt-out">Sign out of YouTube</button></div>`
    : `<p class="muted small" style="margin-top:0">Optional: your own Quick picks, YouTube playlists and likes, Premium quality, and fewer "are you a bot?" errors.</p>
        <details><summary><b>How to sign in</b> (on a computer, about 2 minutes)</summary>
        <ol>
          <li>Open a <b>private / incognito</b> window and sign in at <code>music.youtube.com</code>.</li>
          <li>Press <b>F12</b>, pick the <b>Network</b> tab and type <code>browse</code> in its filter box.</li>
          <li>Click <b>Library</b> in YouTube Music, then the <code>browse</code> request that appears.</li>
          <li>Copy its <b>Request Headers</b>: in Firefox right-click → <i>Copy Value → Copy Request Headers</i>; in Chrome/Edge select from <code>accept:</code> to the end.</li>
          <li>Paste below and Save. Then just <b>close</b> the private window (signing out there would cancel this).</li>
        </ol></details>
        <textarea class="field" id="yt-headers" rows="4" placeholder="Paste the request headers (or just the cookie) here" spellcheck="false" autocomplete="off"></textarea>
        <div class="actions"><button class="btn accent" id="yt-save">Save YouTube sign-in</button><span class="muted small">Kept only on your server, for this profile.</span></div>`}</div>

    <div class="panel"><h2 class="panel-h">Playback</h2>
      ${row("Streaming format", "Auto: Opus where this device plays it well, AAC in the Android app (easier on the battery).",
        '<select id="s-quality"><option value="auto">Auto</option><option value="opus">Opus</option><option value="m4a">AAC (m4a)</option></select>')}
      ${row("Autoplay", "Keep playing similar songs when the queue ends.", `<input type="checkbox" id="s-autoplay" ${s.autoplay !== false ? "checked" : ""}>`)}
      ${yt ? row("Sync likes to YouTube", "A like here is a like on YouTube Music.", `<input type="checkbox" id="s-sync" ${s.sync_likes !== false ? "checked" : ""}>`) : ""}</div>

    <div class="panel"><h2 class="panel-h">Downloads</h2>
      ${row("Download format", "M4A plays everywhere; MP3 for old car stereos.",
        '<select id="s-fmt"><option value="m4a">M4A (AAC, original)</option><option value="opus">Opus (original, best)</option><option value="mp3">MP3 (converted)</option></select>')}
      ${row("Keep what I play on the server", "Everything you stream is saved on your server too.", `<input type="checkbox" id="s-cache" ${s.cache_on_play ? "checked" : ""}>`)}
      <div class="sb-row"><span>On this device<br><span class="muted small" id="device-info">…</span></span></div></div>

    <div class="panel"><h2 class="panel-h">Encore TV</h2>
      <p class="muted small" style="margin-top:0">YouTube videos on your TV, phone and computer, from the same server and profile.</p>
      <div class="actions">${state.tvUrl ? `<a class="btn" href="${esc(state.tvUrl)}" target="_blank" rel="noopener">Open Encore TV</a>` : ""}
        ${NativeAudio ? '<a class="btn" href="/api/tv/android/apk" download>Get the Encore TV app</a>' : ""}</div></div>

    <div class="panel"><h2 class="panel-h">Appearance</h2><div id="appearance"></div></div>

    <details class="panel"><summary class="panel-h">Troubleshooting</summary>
      ${row("Keep audio running between songs", "Stops songs going silent when they change with the screen off. On by default on Android.", `<input type="checkbox" id="keep-alive" ${keepAlive() ? "checked" : ""}>`)}
      <div class="sb-row"><span>Playback log<br><span class="muted small">If music stops or skips oddly, copy this and send it to whoever helps you with Encore. Kept only on this device.</span></span></div>
      <div class="actions"><button class="btn small" id="log-copy">Copy playback log</button><button class="btn ghost small" id="log-show">Show</button><button class="btn ghost small" id="log-clear">Clear</button><span class="muted small" id="log-count"></span></div>
      <pre id="log-text" class="notes small" hidden style="white-space:pre-wrap;max-height:320px;overflow:auto;margin:8px 0 0"></pre></details>

    <p class="muted small" style="margin-top:24px">Encore ${esc(APP_VERSION)} • <a href="https://github.com/bartoostveen/ViTune" target="_blank" rel="noopener">inspired by ViTune</a></p>`;
  Updates.wire(() => route());
  $("#s-quality").value = s.stream_quality || "auto";
  $("#s-fmt").value = s.download_fmt || "m4a";
  const saveSetting = async (patch) => {
    try { state.me = await api("/api/me/settings", { method: "POST", body: patch }); store.set("lastUser", state.me); toast("Saved"); } catch (e) { toast(e.message); }
  };
  $("#s-quality").onchange = (e) => saveSetting({ stream_quality: e.target.value });
  $("#s-fmt").onchange = (e) => saveSetting({ download_fmt: e.target.value });
  $("#s-autoplay").onchange = (e) => { saveSetting({ autoplay: e.target.checked }); Player.syncAutoplay(e.target.checked); };
  $("#s-cache").onchange = (e) => saveSetting({ cache_on_play: e.target.checked });
  $("#s-sync")?.addEventListener("change", (e) => saveSetting({ sync_likes: e.target.checked }));
  $("#keep-alive").onchange = (e) => { store.set("keepAlive", e.target.checked); toast(e.target.checked ? "On. Takes effect next time you press play." : "Off. Takes effect after the app restarts."); };
  $("#log-count").textContent = `${Diary.count()} entries`;
  $("#log-copy").onclick = () => { const t = `Encore ${state.version || ""} · ${navigator.userAgent}\n` + Diary.text(); navigator.clipboard?.writeText(t).then(() => toast("Playback log copied"), () => { $("#log-text").hidden = false; $("#log-text").textContent = t; toast("Select the text below and copy it"); }); };
  $("#log-show").onclick = () => { const el = $("#log-text"); el.hidden = !el.hidden; el.textContent = Diary.text() || "Nothing logged yet."; };
  $("#log-clear").onclick = () => { Diary.clear(); $("#log-count").textContent = "0 entries"; $("#log-text").textContent = ""; };
  $("#acc-out").onclick = signOut;
  $("#acc-pw").onclick = async () => {
    const p = await askPassword({ title: "Change password", current: true }); if (!p) return;
    try { await api("/api/me/password", { method: "POST", body: { current: p.current, new: p.next } }); toast("Password changed. Other devices were signed out."); } catch (e) { toast(e.message); }
  };
  $("#yt-save")?.addEventListener("click", async (e) => {
    const headers = $("#yt-headers").value.trim(); if (!headers) { toast("Paste the headers first"); return; }
    e.target.disabled = true; e.target.textContent = "Checking with YouTube…";
    try { state.me = await api("/api/me/youtube", { method: "POST", body: { headers }, timeout: 30000 }); drawAvatar(); toast(`Signed in as ${state.me.youtube?.name || "you"}`); state.youtube = null; route(); }
    catch (er) { toast(er.message, 5000); e.target.disabled = false; e.target.textContent = "Save YouTube sign-in"; }
  });
  $("#yt-out")?.addEventListener("click", async () => {
    if (!confirm("Sign this profile out of YouTube?")) return;
    try { state.me = await api("/api/me/youtube", { method: "DELETE" }); drawAvatar(); state.youtube = null; route(); } catch (e) { toast(e.message); }
  });
  renderAppearance($("#appearance"));
  wirePasskeys();
  wireAppLock();
  wireLink();
  $("#acc-screen").onchange = (e) => { Screen.setEnabled(e.target.checked); toast(e.target.checked ? "Other devices can play on this one now" : "Other devices can't play on this one"); };
  $("#acc-screen-name").onchange = (e) => { if (e.target.value.trim()) { Screen.setName(e.target.value.trim()); toast("Renamed"); } };
  const est = await navigator.storage?.estimate?.().catch(() => null);
  const persisted = await navigator.storage?.persisted?.().catch(() => false);
  if (stale(tok)) return;
  $("#device-info").innerHTML = Device.supported()
    ? `${Device.list().length} songs saved for offline (${fmtBytes(Device.totalBytes())})${est?.quota ? ` • browser allows ${fmtBytes(est.quota)}` : ""}${persisted ? "" : "<br>Tip: install Encore to your home screen so Android keeps saved songs."}`
    : "Open Encore on its https:// Tailscale address to save songs for offline listening.";
}

function renderAppearance(el) {
  const cur = Theme.load();
  const swatch = (t) => `<span class="swatch"><i style="background:${esc(t.bg)}"></i><i style="background:${esc(t.accent)}"></i><i style="background:${esc(t.accent2)}"></i></span>`;
  const isPreset = (t) => Theme.PRESETS.find((p) => p.bg === t.bg && p.accent === t.accent && p.accent2 === t.accent2);
  const active = isPreset(cur)?.id || "custom";
  el.innerHTML = `
    <div class="theme-grid">
      ${Theme.PRESETS.map((t) => `<button class="theme-opt ${active === t.id ? "active" : ""}" data-theme="${esc(t.id)}">${swatch(t)}<span>${esc(t.name)}</span></button>`).join("")}
      <button class="theme-opt ${active === "custom" ? "active" : ""}" data-theme="custom">${swatch(cur)}<span>Custom</span></button>
    </div>
    <div class="setting color-row">
      <label>Background <input type="color" id="c-bg" value="${esc(cur.bg)}"></label>
      <label>Accent <input type="color" id="c-accent" value="${esc(cur.accent)}"></label>
      <label>Secondary <input type="color" id="c-accent2" value="${esc(cur.accent2)}"></label>
      <button class="btn ghost small" id="c-reset">Reset</button>
    </div>`;
  el.querySelector(".theme-grid").onclick = (e) => {
    const b = e.target.closest("[data-theme]"); if (!b) return;
    if (b.dataset.theme === "custom") { $("#c-bg").click(); return; }
    Theme.save({ ...Theme.PRESETS.find((p) => p.id === b.dataset.theme) });
    renderAppearance(el);
  };
  const live = () => {
    const t = { id: "custom", name: "Custom", bg: $("#c-bg").value, accent: $("#c-accent").value, accent2: $("#c-accent2").value };
    Theme.save(t);
    el.querySelectorAll(".theme-opt").forEach((o) => o.classList.toggle("active", o.dataset.theme === (isPreset(t)?.id || "custom")));
  };
  for (const id of ["c-bg", "c-accent", "c-accent2"]) $("#" + id).addEventListener("input", live);
  $("#c-reset").onclick = () => { Theme.save({ ...Theme.PRESETS[0] }); renderAppearance(el); };
}

// --- admin: profiles and server
// Profiles & server → a profile's Encore TV (flags tv_addons / tv_anime): switch movies and shows / Anime on for them, lock their
// addon so only admins change it, and set up their addon (the link is never shown again, here either)
function tvAccess(u, tvf) {
  const t = u.tv, a = t.addon || {};
  const box = (k, label) => `<label class="toggle"><input type="checkbox" data-access="${k}" ${t[k] ? "checked" : ""}> ${label}</label>`;
  const has = (f) => tvf.includes(f);   // (switched on for the server)
  return `<div class="tv-access"><span class="muted small">Encore TV</span>
    ${has("tv_addons") ? box("tv_addons", "Movies &amp; shows") : ""}${has("tv_anime") ? box("tv_anime", "Anime") : ""}
    ${has("tv_addons") ? `${box("locked", "Only admins change their addon")}
    <span class="muted small tv-addon-line">${a.configured ? `Addon: ${esc(a.name || "")} <span class="mono">${esc(a.host || "")}</span> · ${a.playback === "direct" ? "Directly (app)" : "Through Encore"}` : "No addon yet"}</span>
    <button class="btn small" data-act="tv-addon">${a.configured ? "Change addon…" : "Set up addon…"}</button>
    ${a.configured ? '<button class="btn small" data-act="tv-addon-remove">Remove addon</button>' : ""}
    <form class="row-form tv-addon-form" hidden autocomplete="off">
      <input class="field" name="url" type="url" inputmode="url" placeholder="${a.configured ? "New install link (empty: keep the current one)" : "AIOStreams install link …/manifest.json"}" ${a.configured ? "" : "required"}>
      <select class="field" name="playback" aria-label="Versions play">${[["relay", "Through Encore"], ["direct", "Directly (app)"]].map(([k, n]) =>
        `<option value="${k}" ${(a.playback || "relay") === k ? "selected" : ""}>${n}</option>`).join("")}</select>
      <button class="btn accent small">Save</button><div class="err" role="alert"></div></form>` : ""}</div>`;
}

// Profiles & server → Server settings: new features, and the keys and addresses Encore TV's movies and shows / Anime use
// (they used to be .env lines). Keys are never shown again: "set, ends in …", Replace, Clear, Test.
function serverSettings(c) {
  const v = c.settings;
  const secret = (k, label, help) => `<label class="set-row"><span>${label}${help ? `<br><span class="muted small">${help}</span>` : ""}</span>
    <span class="set-field"><input class="field" type="password" name="${k}" autocomplete="new-password" placeholder="${v[k].set ? `Set${v[k].ends ? ` · ends in ${esc(v[k].ends)}` : ""} (type to replace)` : "Not set"}">
    ${v[k].set ? `<button type="button" class="btn small" data-clear="${k}">Clear</button>` : ""}</span></label>`;
  const text = (k, label, help, ph = "") => `<label class="set-row"><span>${label}${help ? `<br><span class="muted small">${help}</span>` : ""}</span>
    <span class="set-field"><input class="field" name="${k}" value="${esc(Array.isArray(v[k]) ? v[k].join(", ") : v[k])}" placeholder="${esc(ph)}" autocomplete="off" spellcheck="false"></span></label>`;
  const group = (id, title, intro, body, test) => `<form class="panel set-group" id="set-${id}" autocomplete="off"><h3>${title}</h3>${intro ? `<p class="muted small">${intro}</p>` : ""}${body}
    <div class="actions"><button class="btn accent small">Save</button>${test ? `<button type="button" class="btn small" data-test="${test}">Test</button>` : ""}<span class="muted small set-msg" role="status"></span></div></form>`;
  return `<h2>Server settings</h2>
    <div class="panel" id="set-features"><h3>New features</h3><p class="muted small">Off until switched on here. Movies &amp; shows and Anime are then switched on per profile above.</p>
      ${c.features.map((f) => `<label class="set-row"><span>${esc(f.name)}<br><span class="muted small">${esc(f.description)}</span></span>
        <input type="checkbox" data-feature="${f.id}" ${v.features.includes(f.id) ? "checked" : ""}></label>`).join("")}</div>
    ${group("addons", "Movies &amp; shows: addresses", "Which addresses Encore TV may reach for each profile's addon.",
      text("addon_hosts", "Addons on your network", "Your AIOStreams if it's on the home network or plain http: host:port, comma-separated (e.g. 192.168.1.10:3000). Public https addons need nothing here.", "192.168.1.10:3000") +
      text("addon_img_hosts", "Where posters may come from", "Domains, comma-separated.") +
      text("addon_meta_url", "Details for titles your addon has none for", "Stremio's Cinemeta; empty: none.", "https://v3-cinemeta.strem.io"))}
    ${group("tmdb", "Discover and For you: TMDB", 'A free key from themoviedb.org → Settings → API (the API key, or the longer read access token).',
      secret("tmdb_key", "TMDB key") + text("tmdb_region", "Country", `Whose streaming services Discover shows (two letters; empty: ${esc(c.region_default)}).`, c.region_default), "tmdb")}
    ${group("trakt", "Trakt (optional)", "An app at trakt.tv/oauth/applications with the redirect urn:ietf:wg:oauth:2.0:oob. Each profile then connects its own Trakt.",
      text("trakt_client_id", "Client ID") + secret("trakt_client_secret", "Client secret"), "trakt")}
    ${group("anilist", "AniList (optional)", "An app at anilist.co/settings/developer. Its redirect URL must be exactly the address below. Each profile then connects its own AniList from a phone.",
      text("anilist_client_id", "Client ID") + secret("anilist_client_secret", "Client secret") +
      text("anilist_redirect_url", "Redirect URL", "Encore TV's address as your phone reaches it, then /al/done.", c.anilist_redirect_suggestion), "anilist")}`;
}
function wireServerSettings() {
  const save = async (body, msg) => {
    try {
      await api("/api/admin/settings", { method: "POST", body });
      if (body.features) Features.set((await api("/api/auth/state")).features);   // (this page's switched-on features too)
      toast("Saved"); route();
    }
    catch (er) { if (msg) msg.textContent = er.message; else toast(er.message); return false; }
    return true;
  };
  $("#set-features").onchange = (e) => {
    if (!e.target.dataset.feature) return;
    save({ features: $$("#set-features [data-feature]").filter((x) => x.checked).map((x) => x.dataset.feature) });
  };
  $$(".set-group").forEach((f) => {
    f.onsubmit = (e) => {
      e.preventDefault();
      const body = {};
      for (const i of f.querySelectorAll("input[name]")) if (i.type !== "password" || i.value.trim()) body[i.name] = i.value.trim();
      if (Object.keys(body).length) save(body, f.querySelector(".set-msg"));
    };
    f.onclick = async (e) => {
      const c = e.target.closest("[data-clear]"), t = e.target.closest("[data-test]");
      if (c && confirm("Clear this key? What uses it stops until a new one is set.")) save({ [c.dataset.clear]: "" }, f.querySelector(".set-msg"));
      if (t) {
        const m = f.querySelector(".set-msg"); m.textContent = "Testing…";
        try { const r = await api("/api/admin/settings/test", { method: "POST", body: { service: t.dataset.test }, timeout: 30000 }); m.textContent = (r.ok ? "✓ " : "✗ ") + r.message; }
        catch (er) { m.textContent = er.message; }
      }
    };
  });
}

async function renderAdmin(tok) {
  if (!state.me.is_admin) { view.innerHTML = '<div class="empty">Admins only.</div>'; return; }
  view.innerHTML = loading();
  try {
    const [{ users, tv_features: tvf = [] }, st, probs, used, conf] = await Promise.all([api("/api/admin/users"), api("/api/admin/status"), api("/api/admin/errors").catch(() => null),
      Features.has("admin_storage") ? api("/api/admin/storage").catch(() => null) : null, api("/api/admin/settings").catch(() => null)]);
    const usage = (id) => {   // flag admin_storage: what this profile downloaded to the server
      const u = used?.profiles?.[id]; if (!used) return "";
      const parts = u ? [u.songs && `${u.songs} song${u.songs === 1 ? "" : "s"}, ${fmtBytes(u.songs_bytes)}`, u.videos && `${u.videos} video${u.videos === 1 ? "" : "s"}, ${fmtBytes(u.videos_bytes)}`].filter(Boolean) : [];
      return `<div class="muted small">Downloaded to the server: ${parts.length ? esc(parts.join(" · ")) : "nothing"}</div>`;
    };
    const h = st.health || {};
    const problem = (p) => `<div class="problem"><div><b>${esc(p.where)}</b> <span class="muted small">${new Date(p.at * 1000).toLocaleString()}</span></div>
      <div class="small">${esc(p.error)}</div>${p.trace?.length ? `<div class="muted small mono">${p.trace.map(esc).join("<br>")}</div>` : ""}</div>`;
    const problems = probs ? [...probs.errors, ...probs.page_errors].sort((a, b) => b.at - a.at) : [];
    if (stale(tok)) return;
    view.innerHTML = `
      <h1>Profiles & server</h1>
      <h2>Profiles</h2>
      <div class="panel">${users.map((u) => `<div class="user-row" data-uid="${u.id}">
          <div><b>${esc(u.username)}</b>${u.is_admin ? '<span class="pill">admin</span>' : ""}${u.id === state.me.id ? ' <span class="muted small">(you)</span>' : ""}
            <div class="muted small">${u.youtube ? "YouTube: " + esc(u.youtube.name || "signed in") : "Not signed in to YouTube"}</div>${usage(u.id)}</div>
          <div class="actions" style="margin:0">
            <button class="btn small" data-act="pw">Reset password</button>
            <button class="btn small" data-act="rename">Rename</button>
            ${u.id === state.me.id ? "" : `<button class="btn small" data-act="admin">${u.is_admin ? "Remove admin" : "Make admin"}</button>
              <button class="btn small danger" data-act="del">Delete</button>`}
          </div>${tvf.length && u.tv ? tvAccess(u, tvf) : ""}</div>`).join("")}</div>
      <h2>Add a profile</h2>
      <form class="panel row-form" id="new-user" autocomplete="off">
        <input class="field" name="username" placeholder="Profile name" required maxlength="32" autocapitalize="none">
        <input class="field" name="password" type="password" placeholder="Password (8+ characters)" required minlength="8" autocomplete="new-password">
        <label class="toggle"><input type="checkbox" name="is_admin"> Admin</label>
        <button class="btn accent">Add profile</button>
      </form>
      <p class="muted small">There's no sign-up page: only admins can add profiles. Tell the person their profile name and password.</p>
      ${conf ? serverSettings(conf) : ""}
      <h2>Server</h2>
      <div class="stat-row">
        <div class="stat"><span class="muted small">Encore</span><b>${esc(st.version)}</b></div>
        <div class="stat"><span class="muted small">yt-dlp</span><b>${esc(st.ytdlp || "?")}</b></div>
        <div class="stat"><span class="muted small">ytmusicapi</span><b>${esc(st.ytmusicapi || "?")}</b></div>
        <div class="stat"><span class="muted small">Downloads</span><b>${fmtBytes(st.library_size)}</b></div>
        <div class="stat"><span class="muted small">Free disk</span><b>${fmtBytes(st.disk.free)}</b><div class="meter"><i style="width:${(100 * (st.disk.total - st.disk.free) / st.disk.total).toFixed(1)}%"></i></div></div>
      </div>
      <div class="setting"><span>Update yt-dlp and ytmusicapi<br><span class="muted small">YouTube changes often; these two keep up (playback and pages). ${st.auto_update ? "Checked automatically every day." : "Automatic updates are off."}
        ${st.update.running ? " Updating now…" : st.update.restart_pending ? ` Version ${esc(st.update.version)} installed; ${st.restart_on_update ? "the server restarts by itself when nothing is playing." : "restart the server to use it."}` : st.update.error ? " Last try failed: " + esc(st.update.error) : st.update.last ? " Last checked " + new Date(st.update.last * 1000).toLocaleString() + "." : ""}</span></span>
        <button class="btn" id="upd" ${st.update.running ? "disabled" : ""}>Check now</button></div>
      <div class="setting"><span>Update Encore from GitHub<br><span class="muted small" id="enc-upd-status">${encoreUpdateText(st.encore_update)}</span></span>
        <button class="btn" id="enc-upd" ${st.encore_update.requested || st.encore_update.status?.state === "updating" ? "disabled" : ""}>Update now</button></div>
      ${st.health ? `<h2>Health</h2>
      <div class="stat-row">
        <div class="stat"><span class="muted small">Up for</span><b>${esc(fmtUptime(h.uptime))}</b></div>
        <div class="stat"><span class="muted small">Connections</span><b>${Object.values(h.connections || {}).reduce((a, b) => a + b, 0)} / ${h.max_connections}</b></div>
        <div class="stat"><span class="muted small">Streams relayed</span><b>${h.relays} / ${h.max_relays}</b></div>
        <div class="stat"><span class="muted small">Threads</span><b>${h.threads}</b></div>
        <div class="stat"><span class="muted small">Cache hits</span><b>${h.cache_hit_rate == null ? "–" : Math.round(h.cache_hit_rate * 100) + "%"}</b></div>
      </div>` : ""}
      ${probs ? `<h2>Recent problems</h2>
      <div class="panel">${problems.length ? problems.slice(0, 30).map(problem).join("") : '<p class="muted small">Nothing went wrong lately.</p>'}</div>
      ${problems.length ? '<div class="actions"><button class="btn small" id="clear-problems">Clear</button></div>' : ""}` : ""}`;
    $("#clear-problems")?.addEventListener("click", async () => { try { await api("/api/admin/errors", { method: "DELETE" }); route(); } catch (er) { toast(er.message); } });
    $("#new-user").onsubmit = async (e) => {
      e.preventDefault();
      const d = Object.fromEntries(new FormData(e.target));
      try { await api("/api/admin/users", { method: "POST", body: { ...d, is_admin: !!d.is_admin } }); toast(`Profile "${d.username}" added`); route(); } catch (er) { toast(er.message); }
    };
    if (conf) wireServerSettings();
    // Encore TV's movies and shows / Anime, per profile: who may use them, the lock, and the profile's addon
    view.querySelector(".panel").onchange = async (e) => {
      const c = e.target.closest("[data-access]"); if (!c) return;
      const uid = +c.closest("[data-uid]").dataset.uid;
      try { await api(`/api/admin/users/${uid}`, { method: "POST", body: { [c.dataset.access]: c.checked } }); toast("Saved"); }
      catch (er) { toast(er.message); c.checked = !c.checked; }
    };
    view.querySelector(".panel").onsubmit = async (e) => {
      const f = e.target.closest(".tv-addon-form"); if (!f) return;
      e.preventDefault();
      const uid = +f.closest("[data-uid]").dataset.uid, d = Object.fromEntries(new FormData(f));
      const body = { playback: d.playback, ...(d.url.trim() ? { url: d.url.trim() } : {}) };
      f.querySelector(".err").textContent = "";
      f.querySelector("button.accent").disabled = true;
      try { await api(`/api/admin/users/${uid}/addon`, { method: "POST", body, timeout: 45000 }); toast("Addon saved"); route(); }
      catch (er) { f.querySelector(".err").textContent = er.message; f.querySelector("button.accent").disabled = false; }
    };
    view.querySelector(".panel").onclick = async (e) => {
      const b = e.target.closest("[data-act]"); if (!b) return;
      const uid = +b.closest("[data-uid]").dataset.uid, u = users.find((x) => x.id === uid);
      try {
        if (b.dataset.act === "pw") {
          const p = await askPassword({ title: `New password for ${u.username}` }); if (!p) return;
          await api(`/api/admin/users/${uid}`, { method: "POST", body: { password: p.next } }); toast("Password reset. They've been signed out everywhere.");
        } else if (b.dataset.act === "rename") {
          const name = prompt("New profile name", u.username); if (!name?.trim()) return;
          await api(`/api/admin/users/${uid}`, { method: "POST", body: { username: name.trim() } });
        } else if (b.dataset.act === "admin") {
          await api(`/api/admin/users/${uid}`, { method: "POST", body: { is_admin: !u.is_admin } });
        } else if (b.dataset.act === "tv-addon") {
          const f = b.closest("[data-uid]").querySelector(".tv-addon-form"); f.hidden = !f.hidden; if (!f.hidden) f.querySelector("input").focus(); return;
        } else if (b.dataset.act === "tv-addon-remove") {
          if (!confirm(`Remove ${u.username}'s addon? Where they stopped in its movies and shows is kept.`)) return;
          await api(`/api/admin/users/${uid}/addon`, { method: "DELETE" });
        } else if (b.dataset.act === "del") {
          if (!confirm(`Delete ${u.username}? Their likes, playlists and history go too. Songs they downloaded stay on the server.`)) return;
          await api(`/api/admin/users/${uid}`, { method: "DELETE" });
        }
        route();
      } catch (er) { toast(er.message); }
    };
    $("#enc-upd").onclick = async (e) => {
      e.target.disabled = true;
      try {
        const u = await api("/api/admin/update-encore", { method: "POST" });
        $("#enc-upd-status").textContent = encoreUpdateText(u);
        toast(u.status ? "Asked the server to update. Encore restarts if there's something new." : "Saved the request, but the server's update service isn't set up yet (see the note next to the button).", 6000);
        // follow along; the page reloads by itself if a new version comes up
        let n = 0;
        const poll = async () => {
          if (location.hash !== "#/admin" || ++n > 60) return;
          try { const s = await api("/api/admin/status"); $("#enc-upd-status").textContent = encoreUpdateText(s.encore_update); if (s.version !== APP_VERSION) Updater.check(true); } catch { /* restarting */ }
          setTimeout(poll, 5000);
        };
        setTimeout(poll, 3000);
      } catch (er) { toast(er.message); e.target.disabled = false; }
    };
    $("#upd").onclick = async () => { await api("/api/admin/update-ytdlp", { method: "POST" }); toast("Checking for a new yt-dlp…"); setTimeout(route, 4000); };
  } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
}

const fmtUptime = (s) => (s >= 86400 ? `${Math.floor(s / 86400)} d ${Math.floor((s % 86400) / 3600)} h` : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min` : `${Math.floor((s || 0) / 60)} min`);

// What the server's update service (tools/auto-update.sh) last said, for the admin page.
function encoreUpdateText(u) {
  const s = u?.status;
  if (!s) return `Checks GitHub every hour once it's set up. Run this once on the server: sudo sh tools/install-auto-update.sh${u?.requested ? " (your request will run then)" : ""}`;
  const when = s.at ? new Date(s.at * 1000).toLocaleString() : "";
  if (u.requested) return "Update requested; starting in a few seconds…";
  return `${s.message || s.state} (${when}). Checked every hour.`;
}

// ------------------------------------------------------------ playback log
// A small diary of what the player and the phone did, for problems that only happen on a
// real phone with the screen off. Account → Playback log shows it with a Copy button.
const Diary = (() => {
  let rows = store.get("playbackLog", []), dirty = false;
  const save = () => { if (dirty) { store.set("playbackLog", rows); dirty = false; } };
  setInterval(save, 3000);
  window.addEventListener("pagehide", save);
  document.addEventListener("visibilitychange", () => { add(document.hidden ? "screen off / app hidden" : "screen on / app shown"); save(); });
  function add(event, detail = "") {
    const a = audioEl;
    rows.push([Date.now(), event, String(detail).slice(0, 80), document.hidden ? 1 : 0, a ? Math.round(a.currentTime * 10) / 10 : 0]);
    if (rows.length > 300) rows.splice(0, rows.length - 300);
    dirty = true;
  }
  const text = () => rows.map(([t, e, d, h, pos]) =>
    `${new Date(t).toLocaleTimeString()} ${h ? "[hidden]" : "[shown] "} @${pos}s ${e}${d ? " - " + d : ""}`).join("\n");
  return { add, text, clear: () => { rows = []; dirty = true; save(); }, count: () => rows.length };
})();

// ================================================================= player
// One persistent audio output for the whole listening session. Android won't let a
// screen-off app open a fresh audio output for each new song (Chrome then plays into a
// silent fallback while the clock keeps running), so on Android we keep one open.
const keepAlive = () => !NativeAudio && store.get("keepAlive", /Android/i.test(navigator.userAgent));

const Player = (() => {
  const audio = audioEl, el = $("#player"), np = $("#np");
  let queue = [], idx = -1, seeking = false;
  let shuffle = store.get("shuffle", false), repeat = store.get("repeat", "off"); // off | all | one
  let order = [];       // play order (indexes into queue)
  let radioSeed = null, radioBusy = false, autoplay = true;
  const both = (sel) => $$(sel);
  // Cast (the Android apps): the sound goes to a Chromecast, and the controls here keep working
  const syncCast = () => {
    const on = !tvMode;
    both("#p-cast, #np-cast").forEach((b) => { b.hidden = !on; b.classList.toggle("on", !!audio.casting); b.title = audio.casting ? `Casting to ${CastBackend.name}` : "Cast to a Chromecast"; });
  };
  audio.onsession = (name) => { syncCast(); toast(name ? `Casting to ${name}` : "Stopped casting: it's paused here"); };
  both("#p-cast, #np-cast").forEach((b) => b.addEventListener("click", () => {
    if (!audio.casting) { const i = info(); castMenu(i.queue, Math.max(0, i.idx)); return; }
    Menu.show(`<div class="menu-title">Casting to ${esc(CastBackend.name || "Chromecast")}</div>`,
      [{ icon: "close", label: "Stop casting", run: () => CastBackend.end() }]);
  }));
  syncCast();
  const srcFor = (t) => Device.url(t.id) || streamUrl(t.id);
  // when we change the song ourselves, the browser may report a "pause"; that's not the listener pausing
  let internalAt = 0, loadAt = 0, lastProgressAt = 0, lastCT = -1, lastBlob = null, bgResumes = 0;
  function setSrc(u) {
    internalAt = Date.now(); loadAt = Date.now(); bgResumes = 0;
    Diary.add("load", `${u.startsWith("blob:") ? "pre-downloaded" : u.includes("/api/stream/") ? "stream" : "device"} · ${queue[idx]?.title || ""}`);
    audio.track = queue[idx];
    audio.src = u; setLoading(true);
  }
  function setLoading(on) {
    on = on && wantPlaying;
    $("#player").classList.toggle("loading", on); $("#np").classList.toggle("loading", on);
  }
  function onPlayReject(e) {
    if (e) Diary.add("play() refused", e.name);
    // AbortError just means we switched songs meanwhile; NotAllowed means the browser wants a tap
    if (e && e.name === "NotAllowedError") { wantPlaying = false; syncPlayState(); toast("Tap ▶ to keep listening"); }
  }
  // Wake the shared audio engine if Android put it to sleep (screen off between songs)
  const wake = () => { if (Viz.routed() && Viz.state() !== "running") Viz.start(); };

  // --- next song, downloaded into memory while the current one plays. With the screen off,
  // Android can stall network requests between songs; this way the switch needs no network.
  const Pre = (() => {
    let cur = null;                     // {id, url, ctrl}
    const MAX = 60 * 1024 * 1024;
    function target() {
      if (repeat === "one" || idx < 0) return null;
      const p = order.indexOf(idx);
      let n = order[p + 1];
      if (n === undefined && repeat === "all") n = order[0];
      return n === undefined || n === idx ? null : queue[n];
    }
    function drop() {
      if (!cur) return;
      cur.ctrl?.abort();
      if (cur.url && cur.url !== lastBlob) URL.revokeObjectURL(cur.url);
      cur = null;
    }
    async function ensure() {
      const t = target();
      if (NativeAudio || audio.casting || !t || Device.has(t.id) || !isOnline() || (t.duration && t.duration > 20 * 60)) return;
      if (cur && cur.id === t.id) return;
      drop();
      const me = cur = { id: t.id, url: null, ctrl: new AbortController() };
      try {
        const r = await fetch(streamUrl(t.id), { signal: me.ctrl.signal, headers: { "X-Prefetch": "1" } });
        if (!r.ok || +r.headers.get("Content-Length") > MAX) throw new Error("skip");
        const blob = await r.blob();
        if (cur === me && blob.size) me.url = URL.createObjectURL(blob);
      } catch { if (cur === me) me.ctrl = null; }   // keep the entry so we don't retry in a loop
    }
    function take(id) {
      if (!cur || cur.id !== id) return null;
      const u = cur.url;
      if (!u) cur.ctrl?.abort();         // still downloading: just stream it instead
      cur = null;
      return u;
    }
    return { ensure, take, drop, has: (id) => !!cur?.url && cur.id === id };
  })();

  function show() {
    el.hidden = false;
    document.documentElement.style.setProperty("--player-h", el.offsetHeight + "px");
  }
  function buildOrder(keepCurrent = true) {
    order = queue.map((_, i) => i);
    if (shuffle) {
      for (let i = order.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [order[i], order[j]] = [order[j], order[i]]; }
      if (keepCurrent && idx >= 0) order = [idx, ...order.filter((i) => i !== idx)];
    }
  }
  function load(items, start = 0, opt = {}) {
    if (!items.length) return;
    if (!opt.local && Cast.screen) { castLoad(items, start, opt); return; }   // casting to a screen: what you pick plays there
    if (keepAlive()) Viz.start();
    queue = items.slice(); idx = Math.max(0, Math.min(start, queue.length - 1));
    if (opt.shuffle !== undefined && opt.shuffle !== shuffle) { shuffle = opt.shuffle; store.set("shuffle", shuffle); syncModes(); }
    buildOrder();
    radioSeed = opt.radio ? queue[queue.length - 1].id : null;
    autoplay = settings().autoplay !== false; $("#np-autoplay").checked = autoplay;
    wantPlaying = true; retries = 0; lastPos = 0;
    play(idx);
    if (opt.radio && queue.length === 1) extendRadio();
  }
  // `already`: the Android app's player is already playing it (it moved on by itself)
  function play(i, autoplayNow = true, already = false) {
    if (i < 0 || i >= queue.length) return;
    idx = i; const t = queue[i];
    if (already) {
      t.src = srcFor(t); loadAt = Date.now(); bgResumes = 0;
      Diary.add("phone moved on", t.title);
      NativeAudio.setUpcoming(upcoming());
    } else {
      const pre = Pre.take(t.id);            // already downloaded while the last song played
      t.src = pre || srcFor(t);
      setSrc(t.src);
      if (lastBlob && lastBlob !== pre) URL.revokeObjectURL(lastBlob);
      lastBlob = pre;
      if (autoplayNow) { wake(); audio.play().catch(onPlayReject); }
    }
    syncPlayState();
    counted = false; playedFor = 0;
    $("#p-title").textContent = t.title;
    $("#p-sub").textContent = artistNames(t);
    $("#np-artist").innerHTML = trackSub(t);
    $("#p-art").src = img(t.thumb, 120); $("#np-art").src = img(t.thumb, 1080);
    document.title = `${t.title} · ${artistNames(t)}`;
    show(); highlight(); renderQueue(); updateTimes(); decorate(t); syncLike();
    Lyrics.load(t);
    if (!t.album?.id || !(t.artists || []).every((a) => a.id)) {
      trackInfo(t).then(() => { if (queue[idx] === t) { $("#np-artist").innerHTML = trackSub(t); savePos(true); } });
    }
    savePos(true);
    if ("mediaSession" in navigator && !NativeAudio) {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: t.title, artist: artistNames(t), album: t.album?.name || "",
        artwork: [{ src: img(t.thumb, 544), sizes: "544x544", type: "image/jpeg" }],
      });
    }
    // have the server look up the next songs on YouTube now, so they start instantly
    const p = order.indexOf(idx);
    const nextIds = order.slice(p + 1, p + 3).map((qi) => queue[qi]).filter((x) => !Device.has(x.id)).map((x) => x.id);
    if (nextIds.length && isOnline()) setTimeout(() => api("/api/prefetch", { method: "POST", body: { ids: nextIds, q: streamKind() } }).catch(() => {}), 1500);
    if (autoplay && radioSeed && order.indexOf(idx) >= order.length - 3) extendRadio();
  }
  // Like YouTube Music: when the queue runs low, add similar songs
  async function extendRadio() {
    if (radioBusy || !isOnline() || !queue.length) return;
    radioBusy = true;
    try {
      const seed = queue[idx] || queue[queue.length - 1];
      const { tracks } = await api(`/api/radio?id=${enc(seed.id)}`);
      const have = new Set(queue.map((t) => t.id));
      const fresh = tracks.filter((t) => !have.has(t.id));
      if (fresh.length) addToQueue(fresh, true);
    } catch { /* try again on the next song */ } finally { radioBusy = false; }
  }
  function addToQueue(tracks, quiet = false, local = false) {
    if (!quiet && !local && Cast.screen) { castEnqueue(tracks, false); return; }
    if (!queue.length) { load(tracks, 0, { local }); return; }
    for (const t of tracks) { queue.push({ ...t }); order.push(queue.length - 1); }
    renderQueue(); savePos(true); nativeUpcoming();
    if (!quiet) updateUpNext();
  }
  function playNext(tracks, local = false) {
    if (!local && Cast.screen) { castEnqueue(tracks, true); return; }
    if (!queue.length) { load(tracks, 0, { local }); return; }
    const pos = order.indexOf(idx);
    const added = tracks.map((t) => { queue.push({ ...t }); return queue.length - 1; });
    order.splice(pos + 1, 0, ...added);
    renderQueue(); savePos(true); nativeUpcoming();
  }
  function removeAt(qi) {
    if (qi === idx || !queue[qi]) return;
    // out of the queue itself, not only the play order: turning shuffle on or off doesn't bring it back
    queue.splice(qi, 1);
    order = order.filter((i) => i !== qi).map((i) => (i > qi ? i - 1 : i));
    if (idx > qi) idx--;
    renderQueue(); savePos(true); nativeUpcoming();
  }
  // Up next: a song to another place after the one playing (k: its place among the songs still to come)
  function moveUpcoming(qi, k) {
    const pos = order.indexOf(idx), p = order.indexOf(qi);
    if (p <= pos) return;
    order.splice(p, 1);
    order.splice(Math.max(pos + 1, Math.min(order.length, pos + 1 + k)), 0, qi);
    renderQueue(); savePos(true); nativeUpcoming();
    $(`#np-queue li[data-q="${qi}"] .q-item`)?.focus({ preventScroll: true });
  }
  // nothing after this song (Autoplay may still add similar ones)
  function clearUpcoming() {
    if (idx < 0) return;
    const t = queue[idx];
    queue = [t]; order = [0]; idx = 0; radioSeed = null;
    renderQueue(); savePos(true); nativeUpcoming();
    toast("Up next cleared");
  }
  function highlight() {
    const cur = queue[idx];
    $$(".trow[data-id]").forEach((r) => r.classList.toggle("playing", !!cur && r.dataset.id === cur.id));
  }
  function renderQueue() {
    const ol = $("#np-queue"); if (!ol) return;
    const pos = order.indexOf(idx);
    $("#np-queue-count").textContent = queue.length ? `· ${order.length - pos - 1} more${shuffle ? " (shuffled)" : ""}` : "";
    // past songs + current + up to 200 next
    const from = Math.max(0, pos - 20), to = Math.min(order.length, pos + 200);
    ol.innerHTML = order.slice(from, to).map((qi, k) => {
      const t = queue[qi], p = from + k;
      const up = p > pos;
      return `<li class="${qi === idx ? "current" : p < pos ? "played" : "up"}" data-q="${qi}">${up ? `<span class="grip" title="Drag to move" aria-hidden="true">${svg("grip")}</span>` : "<span></span>"}<button class="q-item">
        <img loading="lazy" src="${img(t.thumb, 60)}" alt=""><span class="q-text"><span class="q-title">${qi === idx ? '<span class="eq" aria-hidden="true"><i></i><i></i><i></i></span>' : ""}${esc(t.title)}</span><span class="q-sub">${esc(artistNames(t))}</span></span></button>
        ${up ? `<button class="icon-btn q-more" data-qmenu="${qi}" aria-label="More options for ${esc(t.title)}">${svg("more")}</button>` : "<span></span>"}
        ${qi === idx ? "<span></span>" : `<button class="icon-btn q-rm" data-rm="${qi}" aria-label="Remove ${esc(t.title)} from the queue">${svg("close")}</button>`}</li>`;
    }).join("");
    if (npOpen) ol.querySelector(".current")?.scrollIntoView({ block: "nearest" });
    $("#np-q-clear").disabled = $("#np-q-save").disabled = !queue.length;
    updateUpNext();
  }
  // --- resilience: if the stream errors or stalls (flaky Wi-Fi, phone asleep,
  // YouTube hiccup) reload the track and carry on from the same spot.
  let wantPlaying = false, lastPos = 0, retries = 0, stallTimer = null, resumeAt = null;
  function recover(reason) {
    clearTimeout(stallTimer);
    if (!wantPlaying || idx < 0) return;
    Diary.add("restarting song", reason);
    if (retries >= 5) { toast("Playback keeps failing. Skipping this song."); retries = 0; step(1, true); return; }
    retries++;
    resumeAt = lastPos;
    console.warn("recovering playback:", reason, "at", lastPos, "try", retries);
    loadAt = Date.now();
    setTimeout(() => {
      if (!wantPlaying) return;
      const t = queue[idx];
      t.src = srcFor(t);
      setSrc(t.src);
      wake();
      audio.play().catch(onPlayReject);
    }, Math.min(1000 * retries, 5000));
  }
  function watchStall() {
    clearTimeout(stallTimer);
    const at = audio.currentTime;
    stallTimer = setTimeout(() => {
      if (!(wantPlaying && !audio.ended && Math.abs(audio.currentTime - at) < 0.5)) return;
      if (!isLocal()) Net.verify().then((up) => up ? recover("stalled") : (toast("Can't reach your server. Skipping to songs saved on this device."), step(1, true)));
      else recover("stalled");
    }, 15000);
  }
  // --- survive reloads (e.g. Android pull-to-refresh): remember the song AND the spot in it
  let lastSave = 0;
  function savePos(force = false) {
    if (!queue.length || !state.me || (!force && Date.now() - lastSave < 2000)) return;
    lastSave = Date.now();
    const pos = order.indexOf(idx);
    const keep = order.slice(Math.max(0, pos - 20), pos + 300).map((qi) => queue[qi]);   // cap what's stored
    store.set(ukey("queue"), { queue: keep.map(({ src, ...t }) => t), idx: keep.indexOf(queue[idx]), pos: audio.currentTime || lastPos || 0, playing: wantPlaying && !audio.paused, radio: !!radioSeed });
  }
  audio.addEventListener("pause", () => savePos(true));
  audio.addEventListener("seeked", () => savePos(true));
  window.addEventListener("pagehide", () => savePos(true));
  document.addEventListener("visibilitychange", () => { if (document.hidden) savePos(true); });

  audio.addEventListener("loadedmetadata", () => {
    if (resumeAt != null && isFinite(audio.duration) && resumeAt > audio.duration - 2) resumeAt = 0;
    if (resumeAt != null && resumeAt > 1) { try { audio.currentTime = resumeAt; } catch { /* ignore */ } }
    resumeAt = null; updateTimes();
  });
  audio.addEventListener("waiting", () => setLoading(true));
  for (const ev of ["playing", "waiting", "stalled", "ended"]) audio.addEventListener(ev, () => Diary.add(ev));
  audio.addEventListener("error", () => Diary.add("error", audio.error ? `code ${audio.error.code}` : ""));
  for (const ev of ["playing", "pause", "error"]) audio.addEventListener(ev, () => setLoading(false));
  audio.addEventListener("waiting", watchStall);
  audio.addEventListener("stalled", watchStall);
  audio.addEventListener("playing", () => clearTimeout(stallTimer));

  // An alarm or call can silence the browser's audio without pausing it or telling the page.
  let stuck = false, lastT = -1, sameTicks = 0;
  setInterval(() => {
    if (NativeAudio) return;   // the Android app's player looks after itself
    const frozen = !audio.paused && !audio.ended && !seeking && audio.readyState >= 3 && audio.currentTime === lastT;
    const muted = !audio.paused && Viz.routed() && Viz.state() !== "running";
    sameTicks = frozen || muted ? sameTicks + 1 : 0;
    lastT = audio.currentTime;
    const now = sameTicks >= 3;
    if (now !== stuck) { stuck = now; syncPlayState(); if (now) Diary.add("stuck", muted ? `audio engine ${Viz.state()}` : "time frozen"); }
    // Android can put the shared audio engine to sleep with the screen off; while a song
    // should be playing, keep asking it to wake up (cheap when it's already awake)
    if (wantPlaying && Viz.routed() && Viz.state() !== "running") wake();
    const limit = audio.readyState === 0 ? 30000 : 12000;   // nothing yet = the server may still be looking it up
    if (wantPlaying && idx >= 0 && !seeking && Date.now() - Math.max(lastProgressAt, loadAt) > limit) recover("no progress");
  }, 1000);
  // turning the screen back on: if a song should be playing but isn't, get it going right away
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || idx < 0 || NativeAudio) return;
    wake();
    const stale = Date.now() - Math.max(lastProgressAt, loadAt);
    if (wantPlaying && stale > (audio.readyState === 0 ? 30000 : 3000)) { retries = 0; recover("screen on"); }
  });
  const userPlay = () => {
    if (idx < 0) return;
    wantPlaying = true; retries = 0;
    if (keepAlive() || Viz.routed()) Viz.start();
    if (!audio.paused && (stuck || audio.playbackRate === 0)) { audio.playbackRate = 1; internalAt = Date.now(); audio.pause(); }
    stuck = false; sameTicks = 0;
    syncPlayState();
    // a song that got stuck loading (or that the browser unloaded) needs a fresh start, not just "play"
    const broken = !audio.src || audio.error || audio.networkState === 3 ||
      (audio.readyState < 3 && Date.now() - Math.max(loadAt, lastProgressAt) > 4000);
    if (broken) {
      const t = queue[idx];
      resumeAt = lastPos || audio.currentTime || 0;
      t.src = srcFor(t);
      setSrc(t.src);
    }
    return audio.play().catch(onPlayReject);
  };
  const userPause = () => { wantPlaying = false; clearTimeout(stallTimer); internalAt = Date.now(); audio.pause(); syncPlayState(); };
  // While a song is really playing (or just started loading) the button pauses; otherwise it
  // (re)starts playback, even if the player thinks it's still trying.
  const togglePlay = () => {
    const progressing = !audio.paused && Date.now() - lastProgressAt < 3000;
    if (wantPlaying && !stuck && (progressing || Date.now() - loadAt < 4000)) return userPause();
    return userPlay();
  };
  function step(dir, auto = false) {
    if (!queue.length) return;
    if (auto && repeat === "one") { audio.currentTime = 0; audio.play().catch(() => {}); return; }
    let pos = order.indexOf(idx) + dir;
    if (pos >= order.length) {
      if (repeat === "off" && auto) { wantPlaying = false; syncPlayState(); if (autoplay && radioSeed) extendRadio().then(() => { if (order.indexOf(idx) < order.length - 1) step(1); }); return; }
      if (repeat === "off") return;
      if (shuffle) buildOrder(false);
      pos = 0;
    }
    if (pos < 0) pos = repeat === "all" ? order.length - 1 : 0;
    if (!isOnline()) {   // can't reach the server: hop over songs that aren't saved on this phone
      while (pos >= 0 && pos < order.length && !Device.has(queue[order[pos]].id)) pos += dir >= 0 ? 1 : -1;
      if (pos < 0 || pos >= order.length) { wantPlaying = false; syncPlayState(); if (!auto) toast("No more songs saved on this device in this queue"); return; }
    }
    wantPlaying = true; retries = 0; lastPos = 0;
    play(order[pos]);
  }
  const next = () => step(1);
  const prev = () => { wantPlaying = true; retries = 0; if (audio.currentTime > 5) audio.currentTime = 0; else step(-1); };
  function setShuffle(v) { shuffle = v; store.set("shuffle", v); buildOrder(); syncModes(); renderQueue(); nativeUpcoming(); }
  function cycleRepeat() {
    repeat = { off: "all", all: "one", one: "off" }[repeat]; store.set("repeat", repeat); syncModes(); nativeUpcoming();
    toast({ off: "Repeat off", all: "Repeat all", one: "Repeat this song" }[repeat]);
  }
  function syncModes() {
    const sh = $("#np-shuffle"), rp = $("#np-repeat");
    sh.classList.toggle("on", shuffle); sh.setAttribute("aria-pressed", String(shuffle));
    $("#p-shuf").hidden = !shuffle;
    rp.classList.toggle("on", repeat !== "off"); rp.setAttribute("aria-pressed", String(repeat !== "off"));
    setIcon(rp, repeat === "one" ? "repeat1" : "repeat");
  }
  function syncLike() {
    const t = queue[idx], on = !!t && state.likes.has(t.id);
    both("#p-like, #np-like").forEach((b) => { setIcon(b, on ? "heartOn" : "heart"); b.classList.toggle("on", on); b.setAttribute("aria-label", on ? "Unlike" : "Like"); });
  }

  // --- history: a song counts once it's played 30 seconds (or half, if shorter)
  let counted = false, playedFor = 0, lastTick = 0;
  function tickHistory() {
    const now = audio.currentTime;
    // the Android app reports only every 20s while the screen is off, to save battery
    if (!audio.paused && now > lastTick && now - lastTick < (NativeAudio ? 60 : 2)) playedFor += now - lastTick;
    lastTick = now;
    const t = queue[idx];
    if (!counted && t && (playedFor >= 30 || (audio.duration && playedFor >= audio.duration / 2))) {
      counted = true;
      if (isOnline()) api("/api/history", { method: "POST", body: { track: t } }).catch(() => {});
    }
  }

  // --- controls (mini bar + full screen share everything)
  for (const id of ["#p-play", "#np-play"]) $(id).onclick = togglePlay;
  const tapStart = () => { if (keepAlive() || Viz.routed()) Viz.start(); };
  for (const id of ["#p-next", "#np-next"]) $(id).onclick = () => { tapStart(); next(); };
  for (const id of ["#p-prev", "#np-prev"]) $(id).onclick = () => { tapStart(); prev(); };
  for (const id of ["#p-like", "#np-like"]) $(id).onclick = () => { const t = queue[idx]; if (t) setLike(t, !state.likes.has(t.id)); };
  $("#np-shuffle").onclick = () => setShuffle(!shuffle);
  $("#np-repeat").onclick = cycleRepeat;
  $("#np-more").onclick = () => { const t = queue[idx]; if (t) openTrackMenu(t, { fromPlayer: true }); };
  $("#np-q-clear").onclick = () => { if (order.length - order.indexOf(idx) > 1) clearUpcoming(); };
  $("#np-q-save").onclick = () => { if (queue.length) pickPlaylist(order.map((qi) => queue[qi]).map(({ src, ...t }) => t)); };
  dragRows($("#np-queue"), "li.up");
  $("#np-queue").addEventListener("rowmove", (e) => {
    const ahead = order.slice(order.indexOf(idx) + 1);
    moveUpcoming(ahead[e.detail.from], e.detail.to);
  });
  $("#np-autoplay").onchange = (e) => { autoplay = e.target.checked; if (autoplay && !radioSeed && queue[idx]) radioSeed = queue[idx].id; if (autoplay) extendRadio(); nativeUpcoming(); };
  $("#np-queue").onclick = (e) => {
    const rm = e.target.closest("[data-rm]");
    if (rm) { removeAt(+rm.dataset.rm); return; }
    if (e.target.closest(".grip")) return;
    const qm = e.target.closest("[data-qmenu]");
    if (qm) {
      const qi = +qm.dataset.qmenu, ahead = order.slice(order.indexOf(idx) + 1), k = ahead.indexOf(qi);
      Menu.show(trackHead(queue[qi]), [
        { icon: "play", label: "Play now", run: () => { wantPlaying = true; retries = 0; lastPos = 0; play(qi); } },
        ...moveItems(k, ahead.length, (to) => moveUpcoming(qi, to)).map((m) => m && m.label === "Move to the top" ? { ...m, label: "Play next" } : m),
        { icon: "close", label: "Remove from the queue", run: () => removeAt(qi) },
      ]);
      return;
    }
    const li = e.target.closest("[data-q]"); if (!li) return;
    wantPlaying = true; retries = 0; lastPos = 0; play(+li.dataset.q);
  };
  function syncPlayState() {
    const playing = wantPlaying && !stuck;
    both("#p-play, #np-play").forEach((b) => { setIcon(b, playing ? "pause" : "play"); b.setAttribute("aria-label", playing ? "Pause" : "Play"); });
    np.classList.toggle("is-playing", playing); el.classList.toggle("is-playing", playing);
    Viz.sync();
    if ("mediaSession" in navigator) navigator.mediaSession.playbackState = playing ? "playing" : "paused";
  }
  audio.addEventListener("play", () => {
    const ours = Date.now() - internalAt < 1500 || wantPlaying;
    Diary.add("play", ours ? "" : "started by the phone");
    if (!ours) wantPlaying = true;          // e.g. the phone resuming us when the app is shown again
    wake(); syncPlayState();
  });
  audio.addEventListener("pause", () => {
    const ours = Date.now() - internalAt < 500;
    Diary.add("pause", ours ? "by Encore" : audio.ended ? "song ended" : document.hidden ? "by the phone, screen off" : "by the phone");
    if (wantPlaying && !audio.ended && !ours) {
      // With the screen off, Chrome on Android sometimes pauses a song a moment after it starts
      // (and resumes it when the app is shown again). That isn't the listener: start it again.
      if (!NativeAudio && document.hidden && Date.now() - loadAt < 6000 && bgResumes < 3) {
        bgResumes++;
        Diary.add("resuming", `try ${bgResumes}`);
        setTimeout(() => { if (wantPlaying && audio.paused) { wake(); internalAt = Date.now(); audio.play().catch(onPlayReject); } }, 300 * bgResumes);
        syncPlayState();
        return;
      }
      // anything else (headphones unplugged, a call, another app): respect it
      wantPlaying = false; clearTimeout(stallTimer);
    }
    syncPlayState();
  });
  audio.addEventListener("ended", () => { tickHistory(); if (sleepMode === "end") { sleepDone(); return; } step(1, true); });
  const isLocal = () => { const c = queue[idx]; return !!c && !!Device.url(c.id) && c.src === Device.url(c.id); };
  audio.addEventListener("error", async () => {
    if (!audio.src || idx < 0) return;
    if (!isLocal() && wantPlaying && !(await Net.verify())) { toast("Can't reach your server. Skipping to songs saved on this device."); step(1, true); return; }
    // the server explains what went wrong (unavailable, age-restricted, bot check…)
    if (!isLocal() && retries === 0) {
      try {
        const r = await fetch(queue[idx].src, { headers: { Range: "bytes=0-1" } });
        if (r.status >= 400) {
          const msg = (await r.json().catch(() => ({}))).error || "Couldn't play this song";
          toast(msg, 5000);
          if (r.status === 502 && wantPlaying) { step(1, true); return; }
        }
      } catch { /* fall through to a retry */ }
    }
    if (wantPlaying) recover("error " + (audio.error && audio.error.code));
  });
  function updateTimes() {
    const d = audio.duration || queue[idx]?.duration || 0, c = audio.currentTime;
    const ok = isFinite(d) && d > 0;
    if (!seeking && ok) both("#seek, #np-seek").forEach((r) => { r.value = (c / d) * 1000; r.style.setProperty("--fill", ((c / d) * 100).toFixed(2) + "%"); });
    $("#mini-fill").style.width = ok ? ((c / d) * 100).toFixed(2) + "%" : "0%";
    both("#p-cur, #np-cur").forEach((x) => (x.textContent = fmtTime(c)));
    $("#p-dur").textContent = fmtTime(d);
    $("#np-dur").textContent = ok ? "-" + fmtTime(d - c) : "0:00";
  }
  audio.addEventListener("timeupdate", () => {
    if (audio.currentTime !== lastCT) { lastCT = audio.currentTime; if (!audio.paused) lastProgressAt = Date.now(); }
    if (audio.currentTime > 4 && !audio.paused) {
      const d = audio.duration, b = audio.buffered.length ? audio.buffered.end(audio.buffered.length - 1) : 0;
      if (isFinite(d) && (b >= d - 1 || d - audio.currentTime < 45)) Pre.ensure();
    }
    if (audio.currentTime > 0 && resumeAt == null) {
      if (audio.currentTime > lastPos + 2) retries = 0;
      lastPos = audio.currentTime;
    }
    updateTimes(); savePos(); tickHistory(); Lyrics.sync(audio.currentTime);
    const d = audio.duration;
    if ("mediaSession" in navigator && isFinite(d) && d > 0 && navigator.mediaSession.setPositionState) {
      try { navigator.mediaSession.setPositionState({ duration: d, position: Math.min(audio.currentTime, d), playbackRate: 1 }); } catch { /* ignore */ }
    }
  });

  // --- volume
  function applyVolume(v, save = true) {
    v = Math.max(0, Math.min(1, v));
    audio.volume = v; audio.muted = v === 0;
    both("#vol, #np-vol").forEach((r) => { r.value = Math.round(v * 100); r.style.setProperty("--fill", Math.round(v * 100) + "%"); });
    both("#p-mute, #np-mute").forEach((b) => setIcon(b, v === 0 ? "mute" : v < 0.5 ? "vollow" : "vol"));
    if (save && v > 0) store.set("volume", v);
  }
  let beforeMute = store.get("volume", 1);
  applyVolume(store.get("volume", 1), false);
  both("#vol, #np-vol").forEach((r) => r.addEventListener("input", () => applyVolume(r.value / 100)));
  const toggleMute = () => { if (audio.volume > 0) { beforeMute = audio.volume; applyVolume(0); } else applyVolume(beforeMute || 1); };
  both("#p-mute, #np-mute").forEach((b) => b.addEventListener("click", toggleMute));

  // --- seeking
  const seekTo = (s) => { try { audio.currentTime = Math.max(0, s); } catch { /* not seekable yet */ } };
  both("#seek, #np-seek").forEach((r) => {
    r.addEventListener("input", () => {
      seeking = true; r.style.setProperty("--fill", r.value / 10 + "%");
      const d = audio.duration || queue[idx]?.duration;
      if (d) both("#p-cur, #np-cur").forEach((x) => (x.textContent = fmtTime((r.value / 1000) * d)));
    });
    r.addEventListener("change", () => { const d = audio.duration; if (isFinite(d)) seekTo((r.value / 1000) * d); seeking = false; });
  });

  // --- full-screen view: open/close, Android back button, swipe down, Escape
  let npOpen = false;
  function openNP() {
    if (npOpen || idx < 0) return;
    npOpen = true; np.hidden = false; document.body.classList.add("np-open");
    requestAnimationFrame(() => np.classList.add("shown"));
    history.pushState({ np: true }, "");
    renderQueue(); $("#np-close").focus({ preventScroll: true });
    requestAnimationFrame(fitTitle);
    if (stage.dataset.view === "viz") Viz.start();
    Viz.sync();
  }
  function closeNP(fromPop = false) {
    if (!npOpen) return;
    npOpen = false; np.classList.remove("shown"); document.body.classList.remove("np-open");
    setTimeout(() => { if (!npOpen) np.hidden = true; }, 220);
    $("#sleep-sheet").hidden = true; Viz.sync();
    if (!fromPop && history.state && history.state.np) history.back();
  }
  window.addEventListener("popstate", () => { if (npOpen && !history.state?.np && !Menu.isOpen()) closeNP(true); });
  $("#p-open").onclick = openNP; $("#p-expand").onclick = openNP;
  $("#np-close").onclick = () => closeNP();
  $("#np-artist").addEventListener("click", (e) => { if (e.target.closest("a")) closeNP(true); });
  $("#np-queue-btn").onclick = () => {
    np.classList.toggle("queue-open");
    if (np.classList.contains("queue-open")) $("#np-queue-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  };
  let touchY = null;
  $("#np-grab").addEventListener("touchstart", (e) => { touchY = e.touches[0].clientY; }, { passive: true });
  $("#np-grab").addEventListener("touchend", (e) => { if (touchY != null && e.changedTouches[0].clientY - touchY > 80) closeNP(); touchY = null; });

  if ("mediaSession" in navigator && !NativeAudio) {
    navigator.mediaSession.setActionHandler("play", userPlay);
    navigator.mediaSession.setActionHandler("pause", userPause);
    navigator.mediaSession.setActionHandler("nexttrack", next);
    navigator.mediaSession.setActionHandler("previoustrack", prev);
    try { navigator.mediaSession.setActionHandler("seekto", (d) => seekTo(d.seekTime)); } catch { /* unsupported */ }
  }
  // keyboard: Space play/pause, ←/→ seek 10s, ↑/↓ volume, M mute, N/P next/previous, S shuffle, R repeat, L like, Esc close
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && npOpen && !Menu.isOpen()) { closeNP(); return; }
    if (e.target.matches("input:not([type=range]), select, textarea") || el.hidden || e.ctrlKey || e.metaKey || e.altKey || Menu.isOpen()) return;
    if (e.target.matches("button, a, .trow, .card") && (e.key === " " || e.key === "Enter")) return;
    const k = e.key;
    if (tvMode && k.startsWith("Arrow")) return;   // (a TV: the arrows move around)
    if (k === " " || k === "k") { e.preventDefault(); togglePlay(); }
    else if (k === "ArrowRight" && isFinite(audio.duration)) { e.preventDefault(); seekTo(Math.min(audio.duration - 0.5, audio.currentTime + 10)); }
    else if (k === "ArrowLeft") { e.preventDefault(); seekTo(audio.currentTime - 10); }
    else if (k === "ArrowUp") { e.preventDefault(); applyVolume(audio.volume + 0.05); }
    else if (k === "ArrowDown") { e.preventDefault(); applyVolume(audio.volume - 0.05); }
    else if (k === "m" || k === "M") toggleMute();
    else if (k === "n" || k === "N") next();
    else if (k === "p" || k === "P") prev();
    else if (k === "s" || k === "S") setShuffle(!shuffle);
    else if (k === "r" || k === "R") cycleRepeat();
    else if (k === "l" || k === "L") $("#np-like").click();
  });
  window.addEventListener("resize", () => !el.hidden && show());

  // ================================================= full-screen extras
  const stage = $("#np-stage");
  const buzz = () => { try { navigator.vibrate && navigator.vibrate(8); } catch { /* ignore */ } };
  np.addEventListener("click", (e) => { if (e.target.closest(".ctl, .np-tabs button, .sheet-grid button")) buzz(); });

  function decorate(t) {
    $("#np-count").textContent = queue.length > 1 ? `${order.indexOf(idx) + 1} of ${order.length}` : "";
    const onDevice = isLocal(), onServer = !!state.server[t.id];
    $("#np-chips").innerHTML = [
      t.explicit ? '<span class="chip-i">EXPLICIT</span>' : "",
      `<span class="chip-i ${onDevice ? "dev" : ""}">${onDevice ? "📱 On this device" : onServer ? "From your server" : "Streaming"}</span>`,
      t.kind === "video" ? '<span class="chip-i">VIDEO</span>' : "",
    ].join("");
    if (npOpen) requestAnimationFrame(fitTitle);
  }
  function updateUpNext() {
    const b = $("#np-upnext-title"); if (!b) return;
    let pos = order.indexOf(idx) + 1;
    if (pos >= order.length) pos = repeat === "all" ? 0 : -1;
    const nt = pos >= 0 ? queue[order[pos]] : null;
    b.textContent = nt ? `${nt.title} · ${artistNames(nt)}` : autoplay ? "Similar songs will follow" : "End of queue";
  }
  function fitTitle() {
    const h = $("#np-title"), t = queue[idx]; if (!t) return;
    h.classList.remove("mq"); h.textContent = t.title;
    if (h.scrollWidth > h.clientWidth + 2) {
      h.classList.add("mq");
      h.innerHTML = `<span class="mq-in" style="animation-duration:${Math.max(8, t.title.length * 0.35)}s"><span>${esc(t.title)}</span><span aria-hidden="true">${esc(t.title)}</span></span>`;
    }
  }
  window.addEventListener("resize", () => { if (npOpen) fitTitle(); });

  // backdrop tinted from the cover art
  $("#np-art").addEventListener("load", () => {
    const im = $("#np-art");
    if (im.classList.contains("fallback")) { np.style.removeProperty("--np-tint"); return; }
    try {
      const c = document.createElement("canvas"); c.width = c.height = 24;
      const g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(im, 0, 0, 24, 24);
      const d = g.getImageData(0, 0, 24, 24).data;
      let r = 0, gg = 0, b = 0, w = 0;
      for (let i = 0; i < d.length; i += 4) {
        const mx = Math.max(d[i], d[i + 1], d[i + 2]), mn = Math.min(d[i], d[i + 1], d[i + 2]);
        const wt = (mx - mn) / 255 + 0.05;
        if (mx < 25 || mn > 235) continue;
        r += d[i] * wt; gg += d[i + 1] * wt; b += d[i + 2] * wt; w += wt;
      }
      if (w) np.style.setProperty("--np-tint", `rgb(${Math.round(r / w)}, ${Math.round(gg / w)}, ${Math.round(b / w)})`);
    } catch { np.style.removeProperty("--np-tint"); }
  });

  function setView(v, fromTap = false) {
    stage.dataset.view = v; store.set("npView", v);
    np.querySelectorAll(".np-tabs [data-view]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === v)));
    if (v === "viz" && fromTap) Viz.start();
    if (v === "lyrics") Lyrics.show();
    Viz.sync();
  }
  np.querySelector(".np-tabs").onclick = (e) => { const b = e.target.closest("[data-view]"); if (b) setView(b.dataset.view, true); };
  let sx = null, sy = null;
  stage.addEventListener("touchstart", (e) => { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }, { passive: true });
  stage.addEventListener("touchend", (e) => {
    if (sx == null || stage.dataset.view === "lyrics") { sx = null; return; }
    const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
    sx = null;
    if (Math.abs(dx) > 60 && Math.abs(dy) < 50) {
      buzz();
      stage.classList.remove("nudge-l", "nudge-r"); void stage.offsetWidth;
      stage.classList.add(dx < 0 ? "nudge-l" : "nudge-r");
      dx < 0 ? next() : prev();
    }
  });

  // --- lyrics (synced when YouTube or LRCLIB have timings; tap a line to jump there)
  const Lyrics = (() => {
    const box = $("#np-lyrics");
    let cur = null, lines = null, on = -1, loadedFor = null, pending = null;
    function load(t) { cur = t; lines = null; on = -1; loadedFor = null; box.innerHTML = ""; if (stage.dataset.view === "lyrics") show(); }
    async function show() {
      if (!cur || loadedFor === cur.id || pending === cur.id) return;
      const t = cur; pending = t.id;
      box.className = "lyrics plain"; box.innerHTML = '<span class="spinner"></span>';
      try {
        const { lyrics } = await api(`/api/lyrics/${enc(t.id)}?title=${enc(t.title)}&artist=${enc(t.artists?.[0]?.name || "")}&d=${t.duration || 0}`);
        if (cur !== t) return;
        loadedFor = t.id;
        if (lyrics?.synced?.length) {
          lines = lyrics.synced; box.className = "lyrics";
          box.innerHTML = lines.map(([ms, text], i) => `<p class="ly" data-ms="${ms}" data-i="${i}">${esc(text) || "♪"}</p>`).join("") + `<p class="ly-src">${esc(lyrics.source || "")}</p>`;
          sync(audio.currentTime);
        } else if (lyrics?.plain) {
          box.className = "lyrics plain"; box.innerHTML = `${esc(lyrics.plain)}<p class="ly-src">${esc(lyrics.source || "")}</p>`;
        } else { box.className = "lyrics plain"; box.innerHTML = '<div class="muted">No lyrics for this song.</div>'; }
      } catch (e) { if (cur === t) box.innerHTML = `<div class="muted">${esc(e.message)}</div>`; }
      finally { if (pending === t.id) pending = null; }
    }
    function sync(sec) {
      if (!lines || stage.dataset.view !== "lyrics" || !npOpen) return;
      const ms = sec * 1000 + 250;
      let i = lines.length - 1;
      while (i > 0 && lines[i][0] > ms) i--;
      if (lines[0][0] > ms) i = -1;
      if (i === on) return;
      box.querySelector(".ly.on")?.classList.remove("on");
      on = i;
      const p = box.querySelector(`[data-i="${i}"]`);
      if (p) { p.classList.add("on"); box.scrollTo({ top: p.offsetTop - box.clientHeight / 2 + p.clientHeight / 2, behavior: "smooth" }); }
    }
    box.addEventListener("click", (e) => { const p = e.target.closest("[data-ms]"); if (p) { seekTo(+p.dataset.ms / 1000); if (audio.paused) userPlay(); } });
    return { load, show, sync };
  })();

  // --- sleep timer
  let sleepMode = null, sleepAt = 0, sleepTimer = null, fading = null;
  function setSleep(v) {
    const wasEnd = sleepMode === "end";
    clearInterval(sleepTimer); sleepTimer = null; sleepMode = null; $("#np-sleep-left").textContent = "";
    if (wasEnd) nativeUpcoming();
    $("#np-sleep-btn").classList.remove("on");
    if (v === "off") { toast("Sleep timer off"); return; }
    sleepMode = v;
    $("#np-sleep-btn").classList.add("on");
    if (v === "end") { $("#np-sleep-left").textContent = "song"; toast("Stopping after this song"); nativeUpcoming(); return; }
    sleepAt = Date.now() + +v * 60000;
    const tick = () => {
      const left = sleepAt - Date.now();
      if (left <= 0) { sleepDone(); return; }
      $("#np-sleep-left").textContent = left > 3600000 ? `${Math.floor(left / 3600000)}h${String(Math.floor(left / 60000) % 60).padStart(2, "0")}` : `${Math.ceil(left / 60000)}m`;
    };
    tick(); sleepTimer = setInterval(tick, 5000);
    toast(`Sleep timer: ${v >= 60 ? v / 60 + (+v === 60 ? " hour" : " hours") : v + " minutes"}`);
  }
  function sleepDone() {
    const wasEnd = sleepMode === "end";
    clearInterval(sleepTimer); sleepTimer = null; sleepMode = null;
    $("#np-sleep-left").textContent = ""; $("#np-sleep-btn").classList.remove("on");
    // the phone gets its upcoming songs back only once it's paused (an ended player given more songs carries on)
    if (audio.paused || audio.ended) { if (NativeAudio) audio.pause(); wantPlaying = false; syncPlayState(); if (wasEnd) nativeUpcoming(); return; }
    const start = audio.volume; let k = 0;
    clearInterval(fading);
    fading = setInterval(() => {
      k++; audio.volume = Math.max(0, start * (1 - k / 32));
      if (k >= 32) { clearInterval(fading); userPause(); applyVolume(start, false); if (wasEnd) nativeUpcoming(); toast("Sleep timer: paused. Good night 🌙"); }
    }, 250);
  }
  $("#np-sleep-btn").onclick = () => { const sh = $("#sleep-sheet"); sh.hidden = !sh.hidden; };
  $("#sleep-sheet").onclick = (e) => { const b = e.target.closest("[data-sleep]"); if (!b) return; setSleep(b.dataset.sleep); $("#sleep-sheet").hidden = true; };

  // --- spectrum analyser (also the shared audio output that keeps Android playing)
  const Viz = (() => {
    const canvas = $("#np-canvas"), g = canvas.getContext("2d");
    let ctx = null, analyser = null, routed = false, raf = 0, peaks = [], freq = null, wave = null, colors = null, frame = 0;
    let mode = store.get("vizMode", "bars");
    $("#viz-mode").textContent = mode === "bars" ? "BARS" : "SCOPE";
    async function start() {
      if (NativeAudio) {   // the Android app plays the sound; it sends what it hears instead
        if (!routed) {
          if (!(await NativeAudio.viz(true))) { sync(); return false; }
          const tap = NativeAudio.tap;
          ctx = { state: "running", get sampleRate() { return tap.rate; } };
          analyser = {
            getByteFrequencyData: (a) => a.set(tap.freq.subarray(0, a.length)),
            getByteTimeDomainData: (a) => a.set(tap.wave.subarray(0, a.length)),
          };
          freq = new Uint8Array(512); wave = new Uint8Array(1024);
          routed = true;
        }
        sync(); return true;
      }
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return false;
        ctx ||= new AC();
        if (ctx.state !== "running") await ctx.resume().catch(() => {});
        if (ctx.state !== "running") { sync(); return false; }   // never route into a silent context
        if (!routed) {
          const src = ctx.createMediaElementSource(audio.real || audio);
          analyser = ctx.createAnalyser(); analyser.fftSize = 2048; analyser.smoothingTimeConstant = 0.72;
          src.connect(analyser); analyser.connect(ctx.destination);
          freq = new Uint8Array(analyser.frequencyBinCount); wave = new Uint8Array(analyser.fftSize);
          routed = true;
          ctx.onstatechange = () => {
            Diary.add("audio engine", ctx.state);
            if (ctx.state !== "running" && ctx.state !== "closed" && wantPlaying) ctx.resume().catch(() => {});
          };
          document.addEventListener("visibilitychange", () => { if (!document.hidden && ctx.state !== "running") ctx.resume().catch(() => {}); });
        }
      } catch (e) { console.warn("visualizer unavailable", e); }
      sync(); return routed;
    }
    function sync() {
      const showing = npOpen && stage.dataset.view === "viz";
      $("#viz-start").hidden = !showing || routed;
      if (NativeAudio && routed) NativeAudio.viz(showing && !document.hidden);   // only while it's on screen
      if (showing && !raf) loop();
      if (!showing && raf) { cancelAnimationFrame(raf); raf = 0; }
    }
    function loop() { raf = requestAnimationFrame(loop); draw(); }
    function draw() {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const w = canvas.clientWidth, h = canvas.clientHeight;
      if (!w || !h) return;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
      if (!colors || frame++ % 90 === 0) {
        const cs = getComputedStyle(document.documentElement);
        colors = { a: cs.getPropertyValue("--accent").trim(), b: cs.getPropertyValue("--accent2").trim(), t: cs.getPropertyValue("--text").trim() };
      }
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      if (!routed) return;
      const pad = 14, W = w - pad * 2, H = h - pad * 2;
      if (mode === "scope") {
        analyser.getByteTimeDomainData(wave);
        g.lineWidth = 2.5; g.strokeStyle = colors.a; g.shadowColor = colors.a; g.shadowBlur = 12;
        g.beginPath();
        const st = wave.length / W;
        for (let x = 0; x < W; x++) {
          const v = wave[Math.floor(x * st)] / 128 - 1;
          const y = pad + H / 2 + v * (H / 2) * 0.9;
          x ? g.lineTo(pad + x, y) : g.moveTo(pad, y);
        }
        g.stroke(); g.shadowBlur = 0;
        return;
      }
      analyser.getByteFrequencyData(freq);
      const n = Math.max(16, Math.min(32, Math.floor(W / 14)));
      const gap = 3, bw = (W - gap * (n - 1)) / n, seg = 4, segGap = 2;
      const nyq = ctx.sampleRate / 2, bins = freq.length;
      const grad = g.createLinearGradient(0, pad + H, 0, pad);
      grad.addColorStop(0, colors.b); grad.addColorStop(1, colors.a);
      if (peaks.length !== n) peaks = new Array(n).fill(0);
      for (let i = 0; i < n; i++) {
        const f0 = 40 * Math.pow(16000 / 40, i / n), f1 = 40 * Math.pow(16000 / 40, (i + 1) / n);
        const b0 = Math.floor(f0 / nyq * bins), b1 = Math.max(b0 + 1, Math.floor(f1 / nyq * bins));
        let m = 0; for (let k = b0; k < b1 && k < bins; k++) m = Math.max(m, freq[k]);
        const v = Math.pow(m / 255, 1.4) * H;
        const x = pad + i * (bw + gap);
        g.fillStyle = grad;
        for (let y = 0; y < v; y += seg + segGap) g.fillRect(x, pad + H - y - seg, bw, seg);
        peaks[i] = Math.max(v, peaks[i] - H * 0.012);
        g.fillStyle = colors.t;
        g.fillRect(x, pad + H - peaks[i] - seg - 2, bw, 2.5);
      }
    }
    canvas.addEventListener("click", () => { mode = mode === "bars" ? "scope" : "bars"; store.set("vizMode", mode); $("#viz-mode").textContent = mode === "bars" ? "BARS" : "SCOPE"; });
    $("#viz-start").onclick = () => start().then((ok) => { if (!ok) toast("This browser won't allow the visualizer right now"); });
    return { start, sync, routed: () => routed, state: () => (ctx ? ctx.state : "none") };
  })();
  setView(store.get("npView", "cover"));
  $("#np-play").addEventListener("click", () => { if (stage.dataset.view === "viz") Viz.start(); });
  syncModes(); syncPlayState();

  function restore() {
    const saved = store.get(ukey("queue"), null);
    if (NativeAudio && !queue.length && adoptNative(saved)) return;
    if (!saved?.queue?.length || queue.length) return;
    // (saved in the order it plays: kept as it is, not shuffled again, so songs already heard don't come back)
    queue = saved.queue; idx = Math.max(0, Math.min(saved.idx || 0, queue.length - 1)); order = queue.map((_, k) => k);
    radioSeed = saved.radio ? queue[queue.length - 1].id : null;
    autoplay = settings().autoplay !== false; $("#np-autoplay").checked = autoplay;
    resumeAt = saved.pos || 0; lastPos = resumeAt;
    play(idx, false);
    if (saved.playing) {
      wantPlaying = true; syncPlayState();
      audio.play().catch(() => { wantPlaying = false; syncPlayState(); toast("Tap ▶ to keep listening where you left off"); });
    }
  }
  // --- the Android app: keep its player in step with this queue
  function upcoming() {
    if (idx < 0 || repeat === "one" || sleepMode === "end") return [];   // (sleep after this song: the phone mustn't move on by itself)
    const p = order.indexOf(idx), out = [];
    // (the whole queue, up to 100: with the page closed the phone carries on through it by itself)
    for (let k = 1; k < order.length && out.length < 100; k++) {
      let n = p + k;
      if (n >= order.length) { if (repeat !== "all" || shuffle) break; n -= order.length; }
      const t = queue[order[n]];
      if (t && (isOnline() || Device.has(t.id))) out.push(t);
    }
    return out;
  }
  function nativeUpcoming() {
    if (!NativeAudio) return;
    NativeAudio.setRepeatOne(repeat === "one" && sleepMode !== "end");
    if (idx >= 0) NativeAudio.setUpcoming(upcoming(), autoplay && !!radioSeed && sleepMode !== "end");
  }
  // after a reload (or when Android Auto started something), pick up what the phone is playing
  function adoptNative(saved) {
    const s = NativeAudio.snapshot();
    if (!s?.id) return false;
    let q = saved?.queue || [], i = q.findIndex((t, k) => t.id === s.id && k >= (saved.idx || 0));
    if (i < 0) i = q.findIndex((t) => t.id === s.id);
    if (i < 0) { q = (s.tracks || []).filter(Boolean); i = Math.max(0, q.findIndex((t) => t.id === s.id)); }
    if (!q.length) return false;
    adopt(q, i, s, saved ? !!saved.radio : true);
    return true;
  }
  function adopt(tracks, i, s, radio = true) {
    queue = tracks.map((t) => ({ ...t })); idx = i; order = queue.map((_, k) => k);   // (the order the phone plays them in)
    radioSeed = radio ? queue[queue.length - 1].id : null;
    autoplay = settings().autoplay !== false; $("#np-autoplay").checked = autoplay;
    NativeAudio.attach({ ...s, url: srcFor(queue[i]) });
    wantPlaying = !!s.playing; retries = 0; lastPos = s.pos || 0;
    play(i, false, true);
    syncPlayState(); updateTimes();
  }
  if (NativeAudio) {
    NativeAudio.describe = () => ({ current: queue[idx], upcoming: upcoming(), radio: autoplay && !!radioSeed && sleepMode !== "end" });
    NativeAudio.onadvance = (id) => {
      tickHistory();
      const p = order.indexOf(idx);
      let n = order.slice(p + 1).find((qi) => queue[qi].id === id);
      if (n === undefined && repeat === "all") n = order.find((qi) => queue[qi].id === id);
      if (n === undefined) return null;
      wantPlaying = true; retries = 0; lastPos = 0;
      play(n, false, true);
      if (sleepMode === "end") sleepDone();   // it moved on before it heard about the sleep timer: stop here
      return queue[n].src;
    };
    NativeAudio.oncommand = (name, m) => {
      if (name === "previous") step(-1);
      else if (name === "next") step(1);
      else if (name === "queue" && m.tracks?.length) adopt(m.tracks, Math.max(0, Math.min(m.index || 0, m.tracks.length - 1)), { id: m.tracks[m.index || 0].id, playing: true, pos: 0 }, false);
    };
    nativeUpcoming();
  }
  function stop() {
    savePos(true); wantPlaying = false; Pre.drop(); internalAt = Date.now(); audio.pause(); audio.removeAttribute("src"); audio.load();
    queue = []; idx = -1; order = []; closeNP(); el.hidden = true;
    document.documentElement.style.setProperty("--player-h", "0px");
    document.title = "Encore";
  }
  // for casting to a screen (Screen and Cast below): what's playing, the controls, and a word when it changes
  const watchers = [];
  for (const ev of ["play", "pause", "ended", "loadstart"]) audio.addEventListener(ev, () => watchers.forEach((f) => { try { f(); } catch (e) { console.error(e); } }));
  // queue: in the order it plays (shuffled, "Play next", songs taken out), idx: where the song playing is in it
  // (what casting to a screen hands over)
  const info = () => ({ track: queue[idx] || null, queue: order.map((i) => queue[i]), idx: order.indexOf(idx), pos: audio.currentTime || 0,
    dur: isFinite(audio.duration) ? audio.duration : (queue[idx]?.duration || 0), playing: !audio.paused, repeat, shuffle, volume: Math.round(audio.volume * 100) });
  return { load, playNext, addToQueue, highlight, syncLike, restore, stop, close: (keepHistory) => closeNP(!!keepHistory), open: openNP,
    info, watch: (f) => watchers.push(f), pause: () => { if (!audio.paused) userPause(); }, resume: () => { if (audio.paused) togglePlay(); },
    seek: seekTo, next, prev, setVolume: (v) => applyVolume(Math.max(0, Math.min(100, v)) / 100),
    setShuffle: (v) => { if (v !== shuffle) setShuffle(v); }, setRepeat: (m) => { for (let i = 0; i < 3 && repeat !== m; i++) cycleRepeat(); },
    seekWhenReady: (t) => { let done = false; audio.addEventListener("loadedmetadata", () => { if (!done) { done = true; seekTo(t); } }); setTimeout(() => { if (!done && isFinite(audio.duration)) { done = true; seekTo(t); } }, 3000); },
    syncAutoplay: (v) => { autoplay = v; $("#np-autoplay").checked = v; } };
})();

// ------------------------------------------------------------------- boot
// Keeping the app current. The phone keeps a copy of the app for offline use; when the server
// has a newer one, fetch it and switch over: right away if nothing is playing, otherwise the
// next time the music is paused (or when you tap "Update").
const Updater = (() => {
  let reg = null, pending = false, reloading = false;
  const playing = () => !audioEl.paused;
  function reloadNow() {
    if (reloading) return;
    reloading = true;
    location.reload();
  }
  function ready() {
    if (!playing()) { reloadNow(); return; }
    if (pending) return;
    pending = true;
    toast("Encore has an update. It installs next time you pause, or open Account to update now.", 6000);
    audioEl.addEventListener("pause", () => { if (!audioEl.ended) setTimeout(() => { if (!playing()) reloadNow(); }, 800); });
  }
  function check(serverIsNewer) {
    if (reg) reg.update().catch(() => {});
    if (serverIsNewer && !reg) ready();   // no service worker (plain http): a reload is all it takes
  }
  function start() {
    if (!("serviceWorker" in navigator) || !window.isSecureContext) return;
    const hadController = !!navigator.serviceWorker.controller;
    navigator.serviceWorker.addEventListener("controllerchange", () => { if (hadController) ready(); });
    navigator.serviceWorker.register("/sw.js").then((r) => {
      reg = r;
      r.update().catch(() => {});
      // the app can stay open for days; look for updates whenever it's brought back
      document.addEventListener("visibilitychange", () => { if (!document.hidden) r.update().catch(() => {}); });
    }).catch(() => {});
  }
  return { start, check, reloadNow };
})();

(async function boot() {
  Updater.start();   // Installable app + updates: service workers need HTTPS (or localhost).
  Gate.check();
})();
