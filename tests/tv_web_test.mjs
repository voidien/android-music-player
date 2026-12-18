// Encore TV's web page in Chromium: sign in, search, watch (real DASH through the server's relay,
// played by shaka-player), the corner player while browsing, autoplay, sound-only in the
// background, and the Android app's bridge (a pretend window.EncoreTVAndroid).
//   node tests/tv_web_test.mjs        (needs Playwright and ffmpeg; starts its own server: music site 8296,
//                                      Encore TV's site 8294, media 9296)
// Test clips are AV1 + Opus: Playwright's Chromium had no H.264 until 1.65 (real Chrome has H.264 and AAC).
import { spawn, execFileSync } from "node:child_process";
import { mkdtempSync, copyFileSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require("playwright")); } catch { ({ chromium } = require(path.join(process.env.NODE_PATH || "/opt/node-tools/node_modules", "playwright"))); }

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const MEDIA = 9296, APP = 8296, TV = 8294, MUSIC = `http://127.0.0.1:${APP}`, BASE = `http://127.0.0.1:${TV}`;   // BASE: Encore TV's own address
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Asks the page again until the answer is true. (page.waitForFunction doesn't wait on a Promise, a fetch: a Promise
// counts as true at once, so it went straight on: the "and locks it" flake.) Same arguments as waitForFunction.
async function waitFor(pg, fn, arg, opts = {}) {
  const end = Date.now() + (opts.timeout ?? 30000), every = typeof opts.polling === "number" ? opts.polling : 100;
  for (;;) {
    const v = await pg.evaluate(fn, arg).catch(() => false);   // (a page that's moving on: ask again)
    if (v) return v;
    if (Date.now() > end) throw new Error(`timed out waiting for ${String(fn).slice(0, 160)}`);
    await sleep(every);
  }
}
// TV_SHOTS=<folder>: also save screenshots, to look at the layout
const shot = async (pg, name) => { if (process.env.TV_SHOTS) await pg.screenshot({ path: path.join(process.env.TV_SHOTS, name + ".png") }); };
let lastOk = "";   // (the last check that passed: where a page error happened)
const ok = (cond, msg) => { if (!cond) throw new Error("FAILED: " + msg); console.log("✓ " + msg); lastOk = msg; };

// 6-second clips laid out like YouTube's DASH files (header, index, then media)
const clips = mkdtempSync(path.join(tmpdir(), "encore-tv-clips-"));
const av1 = (() => { try { return execFileSync("ffmpeg", ["-hide_banner", "-encoders"]).toString().includes("libsvtav1") ? "libsvtav1" : "libaom-av1"; } catch { return "libaom-av1"; } })();
const ff = (args, out) => execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", ...args, "-movflags", "dash+global_sidx", "-f", "mp4", path.join(clips, out)]);
const speed = av1 === "libsvtav1" ? ["-preset", "12"] : ["-cpu-used", "8", "-row-mt", "1"];
ff(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-t", "6", "-c:v", av1, ...speed, "-g", "25", "-an"], "134.mp4");
ff(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25", "-t", "6", "-c:v", av1, ...speed, "-g", "25", "-an"], "136.mp4");
ff(["-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:a", "libopus", "-b:a", "64k"], "140.mp4");
// the AV1 and VP9 ladders (the page asks for what this browser decodes) and Opus in WebM
for (const [a, b] of [["134", "394"], ["136", "398"]]) copyFileSync(path.join(clips, `${a}.mp4`), path.join(clips, `${b}.mp4`));
const webm = (args, out) => execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", ...args, "-dash", "1", "-cues_to_front", "1", "-f", "webm", path.join(clips, out)]);
webm(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-t", "6", "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-g", "25", "-an"], "243.webm");
webm(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25", "-t", "6", "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-g", "25", "-an"], "247.webm");
webm(["-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:a", "libopus", "-b:a", "64k"], "251.webm");
// a "live stream": 40 one-second fMP4 segments, served as a moving HLS window by mock_media.py
mkdirSync(path.join(clips, "live"));
execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25", "-t", "40",
  "-c:v", av1, ...speed, "-g", "25", "-an", "-f", "hls", "-hls_time", "1", "-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4",
  "-hls_segment_filename", path.join(clips, "live", "seg%d.m4s"), path.join(clips, "live", "index.m3u8")]);

// a film with two sound tracks, Japanese first (a browser's Audio menu): VP9 and two Opus tracks, served whole by mock_media.py
const files = mkdtempSync(path.join(tmpdir(), "encore-files-"));
execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25", "-f", "lavfi", "-i", "sine=frequency=440:duration=20",
  "-f", "lavfi", "-i", "sine=frequency=880:duration=20", "-map", "0:v", "-map", "1:a", "-map", "2:a", "-t", "20", "-c:v", "libvpx-vp9", "-deadline", "realtime",
  "-cpu-used", "8", "-g", "25", "-ac", "2", "-c:a", "libopus", "-b:a", "48k", "-metadata:s:a:0", "language=jpn", "-metadata:s:a:1", "language=eng",
  "-disposition:a:0", "default", "-disposition:a:1", "0", "-f", "webm", path.join(files, "dual-sound.webm")]);
// a 6-minute episode for a skip by hand (the new look's player learns it): VP9, no sound, played in place of the relay's file
execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=2", "-t", "360", "-c:v", "libvpx-vp9",
  "-deadline", "realtime", "-cpu-used", "8", "-b:v", "40k", "-g", "4", "-an", "-f", "webm", path.join(files, "long-episode.webm")]);
// Live TV's channels (mock_media.py's IPTV list: /files/live.ts): AV1 picture, no sound (this Chromium has no AAC), read as if live
execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25", "-t", "60", "-c:v", av1, ...speed, "-g", "25",
  "-an", "-f", "matroska", path.join(files, "live.ts")]);
const env = { ...process.env, DATA_DIR: mkdtempSync(path.join(tmpdir(), "encore-")), PORT: String(APP), TV_PORT: String(TV), BIND: "127.0.0.1", MOCK_FILES_DIR: files,
  LIVETV_INPUT_ARGS: "-re", LIVETV_BACKGROUND: "0", RECORD_MIN_FREE: "1000000",
  PROVIDER_MODULE: "fake_provider", TV_PROVIDER_MODULE: "fake_tv", FAKE_TV_CODECS: "av1", FAKE_TV_DURATION: "6", TV_MIN_REAL_S: "0",
  REAL_DEBRID_URL: `http://127.0.0.1:${MEDIA}/rd/rest/1.0`, DEBRID_CHECK_EVERY: "1",
  MOCK_MEDIA: `http://127.0.0.1:${MEDIA}`, SPONSORBLOCK_URL: `http://127.0.0.1:${MEDIA}`, MOCK_VIDEO_DIR: clips, MOCK_HLS_DIR: path.join(clips, "live"), TV_LIVE_CHECK: "0", FAKE_TV_RECORD_TICKS: "2", STREAM_HOSTS: "127.0.0.1",
  IMG_HOSTS: "ytimg.com,127.0.0.1", MIN_FREE_GB: "0", YTDLP_AUTO_UPDATE: "0", PUBLIC: "0", ENCORE_FEATURES: "tv_speed,tv_addons,tv_anime,tv_subs_import",
  TV_ADDON_HOSTS: `127.0.0.1:${MEDIA}`, TV_ADDON_IMG_HOSTS: "127.0.0.1", TV_ADDON_META_URL: "", TV_PROBE_ITEMS: "^movie:tt0000047$", TV_OPENSUBTITLES_URL: "",
  TMDB_API_KEY: "testkey", TMDB_URL: `http://127.0.0.1:${MEDIA}/tmdb/3`, TMDB_REGION: "US", AIOSTREAMS_RELEASES_URL: `http://127.0.0.1:${MEDIA}/github/releases`,   // a fake TMDB and Trakt, on the media host
  TRAKT_CLIENT_ID: "tid", TRAKT_CLIENT_SECRET: "tsecret", TRAKT_URL: `http://127.0.0.1:${MEDIA}/trakt`,
  ANILIST_URL: `http://127.0.0.1:${MEDIA}/anilist/graphql`, ANILIST_OAUTH_URL: `http://127.0.0.1:${MEDIA}/anilist/oauth`, ANILIST_RATE: "1000", ANILIST_BURST: "1000", FILLER_URL: `http://127.0.0.1:${MEDIA}/afl`,   // a fake AniList
  ANILIST_CLIENT_ID: "alid", ANILIST_CLIENT_SECRET: "alsecret", ANILIST_REDIRECT_URL: `http://127.0.0.1:${TV}/al/done`,
  ANIME_MAP_URL: `http://127.0.0.1:${MEDIA}/anime-map.json`, KITSU_URL: `http://127.0.0.1:${MEDIA}/kitsu`, ANISKIP_URL: `http://127.0.0.1:${MEDIA}/aniskip`,
  THEINTRODB_URL: `http://127.0.0.1:${MEDIA}/theintrodb`, INTRODB_URL: `http://127.0.0.1:${MEDIA}/introdb`,
  RATE_PER_SEC: "1000", RATE_BURST: "100000", RECAP_ALWAYS: String(new Date().getFullYear()) };   // (the yearly recap any day: it's out 1 Dec - 31 Jan)   // a fast browser test; the rate limit is checked in audit_test.py
for (const k of ["HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"]) delete env[k];
const procs = [spawn("python3", [path.join(ROOT, "tests/mock_media.py"), String(MEDIA)], { env, stdio: "inherit" }),
  spawn("python3", [path.join(ROOT, "server/app.py")], { env, stdio: "inherit" })];

// the pretend Android player: 6-second videos, reports state like the real one
const FAKE = () => {
  const log = [], P = { id: null, pos: 0, playing: false, shown: null };
  const emit = (m) => setTimeout(() => window.__encoreTVNative && window.__encoreTVNative(JSON.stringify(m)), 0);
  const state = () => P.id && emit({ type: "state", id: P.id, pos: P.pos, dur: P.dur || 6, playing: P.playing, buffering: !!P.buffering, heights: [360, 720] });
  setInterval(() => {
    if (!P.playing || !P.id || P.hold) return;   // hold: the test stops the clock while it looks around
    P.pos = Math.round((P.pos + 0.1) * 10) / 10;   // real time: a 6-second video lasts 6 seconds
    if (P.pos >= (P.dur || 6)) { P.playing = false; state(); emit({ type: "ended", id: P.id }); return; }
    state();
  }, 100);
  const sb = [];   // SponsorBlock segments handed to the app (kept apart from the player calls)
  const notes = [];   // the page's notes handed to the app (apart too: checks look at the player calls' last one)
  const metas = [];   // what the app's controls are told (setVideoMeta: title, the line under it), apart too
  window.__fake = { P, log, sb, notes, metas };
  window.EncoreTVAndroid = {
    appVersion: () => "1.0.test",
    share: (j) => log.push(["share", JSON.parse(j)]),
    note: (t, ms) => notes.push([t, ms]),
    showKeyboard: () => log.push(["showKeyboard"]),
    videoCorner: (j) => log.push(["videoCorner", j === "null" ? null : JSON.parse(j)]),
    play: (j) => { const d = JSON.parse(j); log.push(["play", d]); P.id = d.id; P.pos = d.startMs / 1000; P.playing = true; P.dur = null;
      // (failAll: each version still loading, then the app's player fails it, as the onn box's Fringe did, 0.2.406)
      if (P.failAll) { P.buffering = true; P.hold = true; state(); setTimeout(() => emit({ type: "error", id: d.id, message: "Source error" }), 300); return; }
      P.buffering = false; state(); },
    upNext: (j) => log.push(["upNext", j === "null" ? null : JSON.parse(j)]),
    setBack: (k) => log.push(["setBack", k]),
    setSleep: (j) => log.push(["setSleep", j === "null" ? null : JSON.parse(j)]),
    sleepNow: (ms) => { log.push(["sleepNow", ms]); P.playing = false; state(); },
    sleepCancel: () => log.push(["sleepCancel"]),
    frameRate: () => P.fps || "all",
    setFrameRate: (v) => { log.push(["setFrameRate", v]); P.fps = v; },
    resume: () => { log.push(["resume"]); P.playing = true; state(); },
    pause: () => { log.push(["pause"]); P.playing = false; state(); },
    seek: (ms) => { log.push(["seek", ms]); P.pos = ms / 1000; state(); },
    stop: () => { log.push(["stop"]); P.id = null; P.playing = false; },
    showVideo: (on) => { log.push(["showVideo", on]); P.shown = on; },
    loading: (j) => log.push(["loading", j === "null" ? null : JSON.parse(j)]),
    fadeOut: (ms) => { log.push(["fadeOut", ms]); P.playing = false; state(); },
    setSound: (j) => log.push(["setSound", JSON.parse(j)]),
    setQuality: (h) => log.push(["setQuality", h]),
    setAudioOnly: (on) => log.push(["setAudioOnly", on]),
    state: () => JSON.stringify(P.id ? { id: P.id, pos: P.pos, dur: 6, playing: P.playing } : null),
    checkForUpdate: () => log.push(["checkForUpdate"]),
    changeServer: () => log.push(["changeServer"]),
    setSegments: (j) => sb.push(JSON.parse(j)),
    closeOverlay: () => log.push(["closeOverlay"]),
    setVideoMeta: (j) => metas.push(JSON.parse(j)),
    backWanted: (on) => log.push(["backWanted", on]),
    castAvailable: () => true,
    castStart: () => { log.push(["castStart"]); setTimeout(() => window.__castNative(JSON.stringify({ type: "session", name: "Bedroom Chromecast" })), 30); },
    castLeave: () => { log.push(["castLeave"]); window.__castNative(JSON.stringify({ type: "session", name: null })); },
    castEnd: () => { log.push(["castEnd"]); window.__castNative(JSON.stringify({ type: "session", name: null })); },
    castLoad: (j) => { const o = JSON.parse(j); log.push(["castLoad", o]); window.__castState("playing", o.start || 0, o.duration); },
    castQueueAdd: (j) => log.push(["castQueueAdd", JSON.parse(j)]),
    castCaptions: (id) => log.push(["castCaptions", id]),
    castPlay: () => log.push(["castPlay"]),
    castPause: () => log.push(["castPause"]),
    castSeek: (ms) => log.push(["castSeek", ms]),
    castVolume: (v) => log.push(["castVolume", v]),
  };
  window.__castState = (state, time, duration, ended = false, url = undefined) => window.__castNative(JSON.stringify({ type: "state", state, time, duration, ended, volume: 0.5, url }));
};

let browser;
try {
  for (let i = 0; i < 50; i++) { try { if ((await fetch(BASE + "/api/auth/state")).ok) break; } catch { /* starting */ } await sleep(200); }
  browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required", "--enable-features=DocumentPictureInPictureAPI"] });   // (the pop-out: on in Chrome itself)
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 } });
  // (Menus and clicks as on a phone on this page: the checks below were written for the sheet; a computer's have their own)
  await ctx.addInitScript(() => { try { localStorage.setItem("tv.desk", JSON.stringify("off")); } catch { /* no storage */ } });
  const page = await ctx.newPage();
  const playUrls = [];
  page.on("request", (r) => { if (r.url().includes("/api/tv/play/")) playUrls.push(r.url()); });
  const problems = [];
  page.on("pageerror", (e) => problems.push("page error: " + e.message + " @ " + (e.stack || "").split("\n").slice(1, 4).join(" <- ")
    + ` [on ${page.url().split("#")[1] || "/"}, after "${lastOk.slice(0, 80)}"]`));   // (where, for CI)
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) problems.push("console: " + m.text()); });

  // --- first visit: create the admin profile from the TV page
  await page.goto(BASE + "/");
  await page.waitForSelector("#gate-form");
  ok(await page.textContent("#gate h1") === "Welcome to Encore TV", "setup screen on first visit");
  await page.fill("[name=username]", "viewer");
  await page.fill("[name=password]", "long enough pw");
  await page.fill("[name=password2]", "long enough pw");
  await page.click("#gate-form button[type=submit]");
  await page.waitForSelector("#topbar:not([hidden])");
  await page.waitForSelector("text=Hi, viewer").catch((e) => { console.log("PROBLEMS:", problems); throw e; });
  ok(true, "signed in, home page");
  // (the yearly recap is out here, RECAP_ALWAYS: counted as watched, so Home has no banner until its own test below)
  await page.evaluate(() => fetch("/api/tv/recap/seen", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
    .then(() => { state.me.recap = { ...state.me.recap, seen: true }; route(); }));

  // --- search with suggestions (YouTube's: once the Search page's pick is YouTube; nothing's assumed at first)
  await page.fill("#top-q", "ca");
  await sleep(500);
  ok(await page.evaluate(() => document.querySelector("#top-sugg").hidden), "top bar: nothing picked yet, so no YouTube suggestions assumed");
  await page.evaluate(() => store.set(ukey("searchSrc"), "yt"));
  await page.fill("#top-q", "cats");
  await page.waitForSelector("#top-sugg:not([hidden]) [data-s]");
  ok((await page.$$eval("#top-sugg [data-s]", (b) => b.map((x) => x.dataset.s))).join() === "cats one,cats two", "search suggestions");
  await page.press("#top-q", "Enter");
  await page.waitForSelector("#results .vcard");
  ok(await page.$$eval("#results .ccard", (a) => a.length) === 1 && await page.$$eval("#results .vcard", (a) => a.length) === 5, "results: a channel, videos and a playlist");
  ok(await page.isVisible("#results .badge.live"), "live videos are marked");
  await shot(page, "search");

  // --- watch: real DASH through the relay, played by shaka
  await page.click('#results a[href^="#/watch/vvvvvvvvvv1"]');
  await page.waitForSelector("#stage-slot #stage video");
  ok(await page.textContent(".w-title") === "First Video", "watch page");
  await page.waitForFunction(() => document.querySelector("#video").currentTime > 1, null, { timeout: 20000 });
  ok(true, "the video plays (manifest, byte ranges, decode)");
  await page.hover("#stage video"); await page.click("#ctl-settings");
  // (Playwright's Chromium plays H.264 since 1.65's Chromium 159: it's in the list too, after AV1 and VP9)
  ok(/caps=av1%3A720p30%2Cvp9%3A720p30(%2Ch264%3A720p30)?%2Copus/.test(playUrls.at(-1)) && /AV1/.test(await page.textContent("#ctl-menu .ctl-menu-h")),
    "no hardware decoding here: what plays smoothly, capped at the 720p screen (AV1 + Opus)");
  ok(await page.$$eval("#ctl-marks i", (i) => i.length) === 3, "sponsorblock: segments marked along the video");
  await page.waitForFunction(() => /Skipped sponsor/.test(document.querySelector("#toast").textContent) && document.querySelector("#video").currentTime >= 2.7, null, { timeout: 8000 });
  ok(true, "sponsorblock: sponsor skipped by itself, with an Undo");

  // --- the page's own controls: seek bar in chapters, preview pictures only while you point at it
  const sheets = [];
  page.on("request", (r) => { if (r.url().includes("/api/tv/storyboard/")) sheets.push(r.url()); });
  await page.hover("#stage video");
  await page.waitForSelector("#ctl:not([hidden])");
  ok(await page.$$eval("#ctl-pieces .ctl-piece", (p) => p.length) === 2 && await page.isVisible("#ctl-nextch"), "seek bar cut into the 2 chapters, chapter buttons");
  ok(sheets.length === 0, "no preview pictures fetched until you point at the bar");
  const bb = await page.locator("#ctl-bar").boundingBox();
  await page.mouse.move(bb.x + bb.width * 0.75, bb.y + bb.height / 2);
  await page.waitForSelector("#ctl-preview:not([hidden])");
  ok(await page.textContent("#ctl-ptitle") === "Middle" && /\/api\/tv\/storyboard\/vvvvvvvvvv1\/sb1\/\d/.test(await page.$eval("#ctl-thumb", (t) => t.style.backgroundImage)),
    "pointing at the bar: preview picture and chapter title");
  await page.waitForFunction(() => performance.getEntriesByType("resource").some((e) => e.name.includes("/api/tv/storyboard/")));
  ok(sheets.length >= 1 && sheets.every((u) => /\/sb1\/[0-2]$/.test(u)), "one small sheet fetched for it");
  await page.mouse.move(bb.x + 5, bb.y - 120);
  await page.keyboard.press("0");
  await page.waitForFunction(() => document.querySelector("#video").currentTime < 1.5);
  ok(true, "keyboard: 0 jumps to the start");
  await page.keyboard.press("Shift+N");
  await page.waitForFunction(() => document.querySelector("#video").currentTime >= 3);
  ok(true, "keyboard: Shift+N jumps to the next chapter");
  await shot(page, "controls");
  ok((await page.$$eval("#ctl-menu .ctl-menu-item[data-q]", (o) => o.map((x) => x.textContent.replace(/[✓\s]+/g, " ").trim()))).map((t) => t.split(" ")[0]).join() === "Auto,720p,360p",
    "the player's settings button: quality choices from the manifest");
  ok(await page.isHidden("#quality"), "no quality drop-down under the video any more");
  ok(await page.$eval("#ctl-menu", (m) => m.getBoundingClientRect().height > 100), "the menu has room for its choices");
  await shot(page, "quality-menu");
  await page.click("#ctl-menu .ctl-menu-item[data-q='360']");
  ok(await page.isHidden("#ctl-menu"), "picking one closes the menu");
  await page.waitForFunction(() => document.querySelector("#video").videoHeight === 360, null, { timeout: 15000 });
  ok(true, "picking 360p switches the stream");
  // flag tv_speed: Speed in the same menu, kept for the next video
  await page.hover("#stage video"); await page.click("#ctl-settings");
  await page.click("#ctl-menu .ctl-menu-item[data-speed='1.5']");
  ok(await page.evaluate(() => document.querySelector("#video").playbackRate === 1.5 && document.querySelector("#video").defaultPlaybackRate === 1.5),
    "Speed: 1.5× plays faster (flag tv_speed)");
  await page.hover("#stage video"); await page.click("#ctl-settings");
  await page.click("#ctl-menu .ctl-menu-item[data-speed='1']");
  ok(await page.evaluate(() => document.querySelector("#video").playbackRate === 1), "and Normal goes back");
  // captions (YouTube's, from the manifest): the player's own CC button (not the gear any more)
  await page.evaluate(() => { document.querySelector("#video").pause(); document.querySelector("#video").currentTime = 1; });
  await page.hover("#stage video"); await page.click("#ctl-settings");
  ok(!/Captions/.test(await page.textContent("#ctl-menu")), "Captions: no longer in the gear menu");
  await page.click("#ctl-settings");
  await page.hover("#stage video"); await page.click("#ctl-cc");
  await page.waitForSelector("#menu:not([hidden])");
  const ccs = await page.$$eval("#menu .menu-item", (o) => o.map((x) => x.textContent.trim()));
  ok(ccs.join("|") === "Off|English|Spanish (auto-generated)|Caption style…|Move captions…", "CC button: off, the video's captions, Caption style, Move captions (" + ccs.join("|") + ")");
  await page.click('#menu .menu-item:has-text("English")');
  await page.waitForFunction(() => Player.engine.captions().some((c) => c.active));
  await page.waitForFunction(() => document.querySelector("#ctl-cc").classList.contains("on"), null, { timeout: 5000 });
  ok(true, "Captions: picking one turns it on (the CC button lit)");
  await page.waitForFunction(() => { const l = document.querySelector("#cc-layer .cc-line"); return l && /Captions for/.test(l.textContent) && l.closest(".pos-bottom"); }, null, { timeout: 10000 });
  ok(await page.evaluate(() => { const l = document.querySelector("#cc-layer .cc-line"), r = l.getBoundingClientRect(), s = document.querySelector("#stage").getBoundingClientRect();
    return getComputedStyle(l).color === "rgb(255, 255, 255)" && Math.abs((r.left + r.right) / 2 - (s.left + s.right) / 2) < 4 && r.bottom > s.top + s.height * 0.6; }),
    "Captions: placed at the bottom in the middle (not where YouTube's file puts them), in the chosen style");
  // Caption style… right in the player
  await page.hover("#stage video"); await page.click("#ctl-cc");
  await page.click('#menu .menu-item:has-text("Caption style")');
  await page.waitForSelector('#menu [data-cc="color"]');
  await page.selectOption('#menu [data-cc="color"]', "#00FFFF");
  ok(await page.evaluate(() => getComputedStyle(document.querySelector("#cc-layer .cc-line")).color === "rgb(0, 255, 255)"), "CC → Caption style: changed from the player, at once (the captions on screen)");
  await page.click('#menu .menu-item:has-text("Done")');
  // Move captions: drag the sample, OK keeps it there
  await page.hover("#stage video"); await page.click("#ctl-cc");
  await page.click('#menu .menu-item:has-text("Move captions")');
  await page.waitForSelector(".cc-move .cc-move-cap");
  const st = await page.$eval("#stage", (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
  const cap = await page.$eval(".cc-move-cap", (e) => { const r = e.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; });
  await page.mouse.move(cap.x, cap.y); await page.mouse.down();
  await page.mouse.move(st.x + st.w * 0.3, st.y + st.h * 0.2, { steps: 5 }); await page.mouse.up();
  await page.click('.cc-move [data-m="ok"]');
  const placed = await page.evaluate(() => JSON.parse(localStorage.getItem("tv.cc")));
  ok(placed.pos === "custom" && Math.abs(placed.x - 0.3) < 0.05 && Math.abs(placed.y - 0.2) < 0.05, "Move captions: dragged there and kept (" + JSON.stringify(placed) + ")");
  await page.waitForFunction(() => { const l = document.querySelector("#cc-layer.pos-custom .cc-line"); if (!l) return false;
    const r = l.getBoundingClientRect(), s = document.querySelector("#stage").getBoundingClientRect();
    return Math.abs((r.left + r.right) / 2 - (s.left + s.width * 0.3)) < s.width * 0.05 && Math.abs((r.top + r.bottom) / 2 - (s.top + s.height * 0.2)) < s.height * 0.05; }, null, { timeout: 5000 });
  ok(true, "Move captions: the captions show where they were dragged");
  // the arrows (the remote): move it, Escape leaves it as it was
  await page.hover("#stage video"); await page.click("#ctl-cc");
  await page.click('#menu .menu-item:has-text("Move captions")');
  await page.waitForSelector(".cc-move");
  await page.keyboard.press("ArrowDown"); await page.keyboard.press("Escape");
  ok(await page.evaluate(() => !document.querySelector(".cc-move") && JSON.parse(localStorage.getItem("tv.cc")).y === 0.2), "Move captions: Escape leaves them where they were");
  await page.evaluate(() => localStorage.removeItem("tv.cc"));
  await page.evaluate(() => CC.apply());
  // the pop-out window (Chrome, Edge): the whole player, captions and controls with it, and back
  const [pop] = await Promise.all([ctx.waitForEvent("page"), (async () => { await page.hover("#stage video"); await page.click("#ctl-pip"); })()]);
  await page.waitForFunction(() => Pop.active && popDoc.body.contains(document.querySelector("#stage") || popDoc.querySelector("#stage")));
  await pop.waitForFunction(() => /Captions for/.test(document.querySelector("#cc-layer .cc-line")?.textContent || ""), null, { timeout: 5000 });
  ok(await pop.evaluate(() => getComputedStyle(document.body).margin === "0px" && getComputedStyle(document.querySelector("#cc-layer .cc-line")).color === "rgb(255, 255, 255)"
    && !!document.querySelector("#ctl-play")), "Pop out: the player in its own window, with its captions (styled) and controls");
  ok(await page.evaluate(() => document.querySelector("#stage-slot").classList.contains("popped")), "Pop out: the page says where the video went");
  await page.click("#stage-slot");
  await page.waitForFunction(() => !Pop.active && !!document.querySelector("#stage-slot #stage"), null, { timeout: 5000 });
  ok(true, "Pop out: clicking the page brings the player back");
  await page.hover("#stage video"); await page.click("#ctl-cc"); await page.click('#menu .menu-item:has-text("Off")');
  ok(await page.evaluate(() => !Player.engine.captions().some((c) => c.active)), "Captions: and off again");
  // the standard controls' More (⋮): every option the big controls have, in a list
  await page.hover("#stage video"); await page.click("#ctl-more");
  await page.waitForSelector("#menu:not([hidden])");
  const opts = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
  ok(["Repeat this video", "Shuffle Up next", "Like", "Save to playlist", "About this video", "Comments", "Chapters"].every((t) => opts.some((o) => o.startsWith(t))),
    "More on the player: every option (" + opts.join(" / ") + ")");
  await page.click('#menu .menu-item:has-text("Repeat this video")');
  ok(await page.evaluate(() => document.querySelector("#video").loop), "More → Repeat: the video loops");
  await page.evaluate(() => { document.querySelector("#video").loop = false; });
  // Big controls (Account, this device), in full screen
  await page.evaluate(() => localStorage.setItem("tv.ctlStyle", JSON.stringify("big")));
  await page.hover("#stage video"); await page.click("#ctl-full");
  await page.waitForFunction(() => document.fullscreenElement && document.querySelector("#ctl").classList.contains("big"), null, { timeout: 5000 });
  await page.mouse.move(300, 300); await page.mouse.move(320, 310);
  await page.waitForFunction(() => document.querySelectorAll("#ctl-btop [data-big]").length >= 4 && document.querySelectorAll("#ctl-bbot [data-big]").length >= 5);
  ok(await page.evaluate(() => /First Video|Second Video|Flaky|Muxed/.test(document.querySelector("#ctl-binfo .t").textContent) && !!document.querySelector("#ctl-clock").textContent &&
    getComputedStyle(document.querySelector(".ctl-row")).display === "none"), "Big controls in full screen: title, a row of buttons, the bar, the rest, a clock");
  await shot(page, "big-controls-web");
  await page.click('#ctl-bbot [aria-label="Save to playlist"]');
  await page.waitForSelector("#menu:not([hidden])");
  ok(await page.evaluate(() => document.fullscreenElement.contains(document.querySelector("#menu"))), "Big controls: menus show in full screen too");
  await page.keyboard.press("Escape");
  await page.evaluate(() => document.exitFullscreen());
  await page.waitForFunction(() => !document.fullscreenElement && !document.querySelector("#ctl").classList.contains("big") && document.querySelector("#menu").parentNode === document.body);
  await page.evaluate(() => localStorage.removeItem("tv.ctlStyle"));
  ok(true, "out of full screen: the standard controls again");
  // browsing with the corner player, then back: the quality stays and nothing buffered is thrown away
  await page.evaluate(() => { document.querySelector("#video").pause(); const P = shaka.Player.prototype, orig = P.selectVariantTrack;
    window.__clears = 0; P.selectVariantTrack = function (t, clear) { if (clear) window.__clears++; return orig.apply(this, arguments); }; });
  await page.evaluate(() => { location.hash = "#/library"; });
  await page.waitForSelector("#dock:not([hidden])");
  await page.hover("#dock video");
  ok(await page.$eval("#dock #stage", (el) => getComputedStyle(el).cursor) === "pointer", "corner player: the mouse pointer shows over it");
  await page.click("#dock video");
  await page.waitForSelector("#stage-slot #stage video");
  ok(true, "corner player: clicking the video opens it");
  await page.waitForTimeout(600);
  ok(await page.evaluate(() => window.__clears === 0 && document.querySelector("#video").videoHeight === 360),
    "back from the corner player: the picked quality kept, the buffer kept (no freeze and reload)");
  await page.evaluate(() => document.querySelector("#video").play());
  await page.waitForSelector("#w-related .vcard");
  await shot(page, "watch");
  ok(await page.$$eval("#w-related .vcard", (a) => a.length) >= 2, "up next list");
  // --- Up next leaves out what was watched, with a switch and a note
  const upIds = () => page.$$eval("#w-related .vcard", (a) => a.map((x) => x.getAttribute("href").split("/")[2].split("?")[0]));
  ok((await upIds()).includes("mmmmmmmmmm1") && !(await page.$("#w-related .up-hidden")), "Up next: nothing hidden while nothing was watched");
  await page.evaluate(() => { Seen.add("mmmmmmmmmm1"); Player.drawRelatedHere(); });   // (what counts as seen is the server's rule: tv_smoke_test.py)
  ok(!(await upIds()).includes("mmmmmmmmmm1") && /1 watched video hidden/.test(await page.textContent("#w-related .up-hidden")), "Up next: a watched video is left out, and the note says so");
  ok(await page.evaluate(() => Player.related().every((x) => x.id !== "mmmmmmmmmm1")), "Up next: the player's own list leaves it out too (autoplay won't pick it)");
  await page.click("#w-related [data-showw]");
  ok((await upIds()).includes("mmmmmmmmmm1") && !(await page.$("#w-related .up-hidden")) && await page.getAttribute("#w-hidew", "aria-pressed") === "false", "Up next: Show brings them back and turns the switch off");
  await page.click("#w-hidew");
  ok(!(await upIds()).includes("mmmmmmmmmm1") && await page.getAttribute("#w-hidew", "aria-pressed") === "true", "Up next: the Hide watched switch hides them again");
  // --- Share: the YouTube link or this site's link (the browser's share sheet, or copied)
  const pickShare = async (re) => { await page.click("#w-share"); await page.waitForSelector("#menu:not([hidden]) .menu-item"); await page.locator("#menu .menu-item", { hasText: re }).first().click(); };
  await page.evaluate(() => { window.__shared = null; navigator.share = async (d) => { window.__shared = d; }; });
  await pickShare(/^\s*Encore TV link\s*$/);
  await page.waitForFunction(() => window.__shared);
  ok(await page.evaluate((b) => window.__shared.text.endsWith("\n" + b + "/#/watch/vvvvvvvvvv1") && window.__shared.title.length > 0, BASE), "Share: the Encore TV link (this site's address and the video) goes to the browser's share sheet");
  await page.evaluate(() => { navigator.share = undefined; window.__copied = null; Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t) => { window.__copied = t; } }, configurable: true }); });
  await pickShare(/^\s*YouTube link\s*$/);
  await page.waitForFunction(() => window.__copied);
  ok(await page.evaluate(() => window.__copied === "https://youtu.be/vvvvvvvvvv1"), "Share: without a share sheet the YouTube link is copied");
  await page.evaluate(() => { delete navigator.share; });
  ok(await page.isHidden("#dock"), "no corner player on the watch page");
  ok(await page.$$eval("#cm-list .comment", (c) => c.length) === 0, "comments wait until you open them");
  // (the 6-second clip goes round till the corner player has been tried: a busy machine's steps outlasted it, and it moved on)
  await page.evaluate(() => { document.querySelector("#video").loop = true; });
  await page.click("#w-comments summary");
  await page.waitForFunction(() => document.querySelectorAll("#cm-list .comment").length === 40);
  ok(await page.isVisible("#cm-list .cm-tag >> text=Pinned"), "comments: 40 shown, pinned one marked");
  await page.click("#cm-more button");
  await page.waitForFunction(() => document.querySelectorAll("#cm-list .comment").length === 55);
  ok(await page.isHidden("#cm-more"), "comments: load more, then no more");
  await shot(page, "comments");
  await page.click("#cm-sort >> text=Newest");
  await page.waitForFunction(() => document.querySelectorAll("#cm-list .comment").length === 40);
  ok(true, "comments: newest first");

  // --- theater mode: a player button (and T), remembered
  await page.hover("#stage video");
  await page.click("#ctl-theater");
  ok(await page.evaluate(() => document.body.classList.contains("theater") && document.querySelector("#stage-slot").getBoundingClientRect().width > innerWidth - 40),
    "theater mode: the video across the whole width");
  await shot(page, "theater");
  await page.keyboard.press("t");
  ok(await page.evaluate(() => !document.body.classList.contains("theater") && localStorage.getItem("tv.theater") === "false"), "T toggles it back, remembered");

  // --- keep watching while browsing: the corner player
  const t1 = await page.evaluate(() => { const v = document.querySelector("#video"); v.currentTime = 0.5; return 0.5; });
  await page.click(".w-channel");
  await page.waitForSelector(".ch-head");
  ok(await page.isVisible("#dock #stage video"), "corner player while browsing the channel");
  await sleep(700);
  ok(await page.evaluate((t) => !document.querySelector("#video").paused && document.querySelector("#video").currentTime > t, t1), "the video kept playing when it moved");
  ok(await page.textContent("#dock-title") === "First Video", "corner player shows the title");
  await page.evaluate(() => { document.querySelector("#video").loop = false; });
  await shot(page, "channel-dock");
  await page.click("#dock-open");
  await page.waitForSelector("#stage-slot #stage");
  ok(await page.isHidden("#dock"), "back to the watch page");

  // --- autoplay: at the end, the next related video
  await page.waitForFunction(() => location.hash.startsWith("#/watch/vvvvvvvvvv2"), null, { timeout: 20000 });
  await page.waitForFunction(() => document.querySelector(".w-title")?.textContent === "Second Video", null, { timeout: 10000 });
  ok(true, "autoplay moved on to the next video");
  await page.waitForFunction(() => document.querySelector("#video").currentTime > 0.5, null, { timeout: 20000 });
  ok(true, "and it plays");

  // --- a channel: dates on every card, sort, search inside it, load more
  // --- a link another app hands over (the app loads #/open?u=...): to the video (with its start time), a playlist, or a refusal
  const openLink = async (u) => { await page.goto(BASE + "/#/open?u=" + encodeURIComponent(u)); };
  await openLink("https://youtu.be/vvvvvvvvvv1?t=2&si=share");
  await page.waitForFunction(() => location.hash === "#/watch/vvvvvvvvvv1?t=2", null, { timeout: 10000 });
  await page.waitForFunction(() => document.querySelector("#video").currentTime >= 1.5, null, { timeout: 20000 });
  ok(true, "a YouTube link opens the video, starting where the link says");
  await openLink("https://www.youtube.com/playlist?list=PLfakeplaylist01");
  await page.waitForFunction(() => location.hash === "#/playlist/PLfakeplaylist01");
  ok(true, "a playlist link opens the playlist");
  await openLink("https://www.youtube.com/@fake/videos");
  await page.waitForFunction(() => decodeURIComponent(location.hash) === "#/channel/@fake");
  ok(true, "a channel link opens the channel");
  await openLink("https://example.com/watch?v=vvvvvvvvvv1");
  await page.waitForFunction(() => location.hash === "#/" && /isn't a link/.test(document.querySelector("#toast")?.textContent || ""));
  ok(true, "another site's link is refused, with a message");

  await page.goto(BASE + "/#/channel/@fake");
  await page.waitForSelector("#ch-items .vcard");
  ok(await page.$$eval("#ch-items .vcard", (v) => v.length) === 60, "channel: first 60 videos");
  ok(await page.$$eval("#ch-items .vcard", (v) => v.every((x) => /ago/.test(x.textContent))), "channel: every card says when it was uploaded");
  await page.evaluate(() => [...document.querySelectorAll("#ch-items .vcard")].pop().scrollIntoView());
  await page.waitForFunction(() => document.querySelectorAll("#ch-items .vcard").length === 120);
  ok(await page.evaluate(() => document.querySelector("#ch-more").offsetParent === null), "channel: the next 60 load by themselves near the end, no button");
  await page.click(".ch-tools .chip >> text=Oldest");
  await page.waitForFunction(() => document.querySelector("#ch-items .vcard .v-title")?.textContent === "Upload 129");
  ok(true, "channel: oldest first");
  await page.fill("#ch-q", "upload 12");
  await page.press("#ch-q", "Enter");
  await page.waitForFunction(() => { const t = [...document.querySelectorAll("#ch-items .v-title")];
    return location.hash.includes("q=upload") && t.length > 0 && t.every((x) => /upload 12/i.test(x.textContent)); }, null, { timeout: 15000 });
  ok(true, "channel: search inside it");
  await page.goto(BASE + "/#/watch/vvvvvvvvvv2");
  await page.waitForSelector("#w-like");

  // --- library: like, save, subscribe, then see it all on Home and in Library
  const autoDialog = (d) => d.accept(d.type() === "prompt" ? "Watch later" : undefined);
  page.on("dialog", autoDialog);
  await page.click("#w-like");
  await page.waitForFunction(() => document.querySelector("#w-like")?.getAttribute("aria-pressed") === "true");
  ok(true, "like a video");
  await page.click("#w-save");
  await page.click("#menu .menu-item >> text=New playlist…");
  await page.waitForSelector("#toast:not([hidden]) >> text=Saved to Watch later");
  ok(true, "save it to a new playlist");
  await page.click(".w-row .sub-btn");
  await page.waitForFunction(() => document.querySelector(".w-row .sub-btn")?.textContent === "Subscribed");
  ok(true, "subscribe to its channel");
  await page.goto(BASE + "/#/");
  await page.waitForSelector("#home-more h2");
  const heads = await page.$$eval("#home-more h2", (h) => h.map((x) => x.textContent));
  ok(heads.includes("New from your subscriptions"), "home: new videos from subscriptions");
  ok(!heads.includes("Continue watching"), "home: nothing to continue yet (test clips are too short to leave part-way)");
  // Edit Home: the rows, their order and which show, for this profile
  const rowIds = () => page.$$eval("#home-more [data-row]", (r) => r.map((x) => x.dataset.row));
  ok((await rowIds()).slice(0, 6).join() === "spotlight,continue,live,subs,foryou,later", "home: the Spotlight, then YouTube's rows, in the usual order");
  await page.click("#home-edit");
  await page.waitForSelector("#home-ed");
  ok(await page.evaluate(() => document.activeElement?.dataset.ed === "down"), "Edit Home: the remote starts on the first row's buttons");
  await page.click('#home-ed [data-ed="on"][data-i="3"]');   // (subscriptions: hidden)
  await page.waitForSelector('#home-ed [data-ed="on"][data-i="3"][aria-pressed="false"]');
  await page.click('#home-ed [data-ed="up"][data-i="5"]');   // (Watch later: up, twice)
  await page.click('#home-ed [data-ed="up"][data-i="4"]');
  ok(await page.evaluate(() => document.activeElement?.matches('[data-ed="up"][data-i="3"]')), "Edit Home: the focus follows the row you move");
  await page.click('#menu .menu-item:has-text("Done")');
  await page.waitForSelector('#toast:not([hidden]) >> text=Home saved');
  await page.waitForFunction(() => document.querySelector('#home-more [data-row="later"]') && !document.querySelector('#home-more [data-row="subs"]'));
  ok((await rowIds()).slice(0, 5).join() === "spotlight,continue,live,later,foryou", "Edit Home: rows moved and hidden, on Home at once");
  const saved = (await (await page.request.get(BASE + "/api/me")).json()).settings.tv_home;
  ok(saved.find((r) => r.id === "subs").on === false && saved[3].id === "later", "Edit Home: saved to the profile");
  const bad = await page.request.post(BASE + "/api/me/settings", { data: { tv_home: [{ id: "nope" }, { id: "live", on: false }, { id: "live" }, "x"] }, headers: { Origin: BASE } });
  ok(bad.status() === 200 && JSON.stringify((await bad.json()).settings.tv_home) === '[{"id":"live","on":false}]', "Edit Home: the server keeps known rows only, once each");
  ok((await page.request.post(BASE + "/api/me/settings", { data: { tv_home: "live" }, headers: { Origin: BASE } })).status() === 400, "Edit Home: a list only");
  await page.reload();
  await page.waitForSelector("#home-edit");
  ok((await rowIds()).slice(0, 3).join() === "spotlight,continue,subs" && !(await rowIds()).includes("live"), "Edit Home: rows a profile saved without come back in their usual places, shown (live: hidden)");
  await page.click("#home-edit");
  await page.click('#menu .menu-item:has-text("Back to the usual rows")');
  await page.waitForSelector('#toast:not([hidden]) >> text=Home: the usual rows');
  await page.waitForFunction(() => document.querySelector('#home-more [data-row="subs"]') && document.querySelector('#home-more [data-row="live"]'));
  ok((await rowIds()).slice(0, 6).join() === "spotlight,continue,live,subs,foryou,later", "Edit Home: back to the usual rows");
  await page.waitForSelector('#home-more [data-row="subs"] h2');
  // alerts: the top bar's bell counts what's new since you last looked; New for you lists it and clears the count
  const fakeAlerts = { now: 2000, seen: 1000, unread: 1, items: [
    { key: "ep:a:series:tt0000002:2:3", kind: "episode", title: "Test Show", sub: "S2 E3 · Episode 3", thumb: null, link: "#/play/a%3Aseries%3Att0000002%3A2%3A3", at: 1500 },
    { key: "yt:vvvvvvvvvv2", kind: "video", title: "Fake Channel", sub: "Second Video", thumb: null, link: "#/watch/vvvvvvvvvv2", at: 0 }] };
  let seenAt = null;
  await page.route("**/api/tv/alerts", (r) => r.fulfill({ json: fakeAlerts }));
  await page.route("**/api/tv/alerts/seen", (r) => { seenAt = r.request().postDataJSON().at; r.fulfill({ json: { ok: true } }); });
  await page.reload();
  await page.waitForSelector("#alert-n:not([hidden])");
  ok(await page.textContent("#alert-n") === "1" && /New for you: 1/.test(await page.getAttribute("#top-alerts", "aria-label")), "alerts: the bell at the top counts what's new");
  await page.click("#top-alerts");
  await page.waitForFunction(() => location.hash === "#/alerts" && document.querySelector("#view h1")?.textContent === "New for you" && document.querySelector("#view .alert-row"));
  const rows = await page.$$eval("#view .alert-row", (r) => r.map((x) => [x.getAttribute("href"), x.classList.contains("fresh"), x.textContent.replace(/\s+/g, " ").trim()]));
  ok(rows.length === 2 && rows[0][0] === "#/play/a%3Aseries%3Att0000002%3A2%3A3" && rows[0][1] && /New New episode/.test(rows[0][2]) && !rows[1][1],
    "alerts: New for you, newest first, the new ones marked (" + JSON.stringify(rows) + ")");
  await page.waitForSelector("#alert-n[hidden]", { state: "attached" });
  ok(seenAt === 2000, "alerts: looking clears the count (seen up to the server's now)");
  await page.unroute("**/api/tv/alerts/seen"); await page.unroute("**/api/tv/alerts");
  await page.goto(BASE + "/#/");
  // the PIN lock (shared/pinlock.js; the server enforces it): set in Account, the page locks when it's out of sight
  await page.goto(BASE + "/#/account");
  await page.waitForSelector("#pin-panel #pl-form");
  await page.fill('#pin-panel input[name="pin"]', "2468");
  await page.click('#pin-panel #pl-form button[type="submit"]');
  await page.waitForSelector("#pin-panel #pl-idle");
  ok(true, "PIN lock: set in Account");
  await page.evaluate(() => fetch("/api/lock/now", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }));   // (as a hidden tab does)
  await page.goto(BASE + "/#/");
  await page.waitForSelector("#pinlock .pl-pad");
  ok(await page.evaluate(() => document.activeElement?.dataset.k === "1"), "PIN lock: a locked session shows the lock, the number pad ready for a remote or a finger");
  for (const k of ["1", "1", "1", "1"]) await page.click(`#pinlock [data-k="${k}"]`);
  await page.click('#pinlock [data-k="ok"]');
  await page.waitForFunction(() => /Wrong PIN \(4 tries left\)/.test(document.querySelector("#pinlock .pl-msg")?.textContent || ""));
  ok(true, "PIN lock: a wrong PIN says how many tries are left");
  await page.keyboard.type("2468"); await page.keyboard.press("Enter");
  await page.waitForFunction(() => !document.querySelector("#pinlock"));
  await page.waitForSelector("#home-more [data-row] h2");
  ok(true, "PIN lock: typed on a keyboard, the right PIN unlocks, and the page carries on");
  await page.evaluate(() => { Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
  await waitFor(page, async () => (await (await fetch("/api/lock/state")).json()).locked === true, null, { timeout: 5000 });
  ok(true, "PIN lock: the tab out of sight with nothing playing locks it");
  await page.evaluate(() => { delete document.hidden; });
  await page.evaluate(() => fetch("/api/lock/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin: "2468" }) }));
  await page.evaluate(() => fetch("/api/lock/pin/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }));
  await page.goto(BASE + "/#/");
  // stopped half-way on another device (the test clips are too short to leave part-way here)
  await page.evaluate(async () => {
    const v = await (await fetch("/api/tv/watch/vvvvvvvvvv1")).json();
    await fetch("/api/tv/positions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ video: { ...v, duration: 80 }, pos: 40, dur: 80 }) });
  });
  await page.reload();
  await page.waitForFunction(() => [...document.querySelectorAll("#home-more h2")].some((h) => h.textContent === "Continue watching"));
  ok(await page.$eval("#home-more .grid .watched", (b) => b.style.width) === "50%", "home: continue watching from another device, with how far you got");
  await page.click("#home-more .grid .vcard");
  await page.waitForSelector("#stage-slot");
  await page.waitForFunction(() => Player.current?.id === "vvvvvvvvvv1");
  ok(await page.evaluate(() => Player.queueInfo().queue.length) === 0, "a Continue watching video doesn't carry its row as a queue (Up next is what's like it)");
  // (stopped here: left on, the 6-second clip ends and autoplay plays what's next, which For you, further on, then leaves out as watched)
  await page.evaluate(() => Player.stop());
  await sleep(500);
  ok(!(await page.evaluate(() => Player.current)), "closing the player doesn't start the next video");
  // with no playlists, Library names the menu item that makes one, "Save to playlist" (it said "Save": the audit's change 32)
  await page.route("**/api/tv/playlists", (r) => (r.request().method() === "GET"
    ? r.fulfill({ status: 200, contentType: "application/json", body: '{"playlists":[]}' }) : r.continue()));
  await page.goto(BASE + "/#/library");
  const noLists = await page.waitForSelector("#lib-pl .empty:not(:has(.spinner))", { timeout: 8000 }).then((e) => e.textContent()).catch(() => "");
  await page.unroute("**/api/tv/playlists");
  // (the wait is for the list's answer, not the "loading" box: that's an .empty too, with a spinner)
  ok(/“Save to playlist” in a video’s menu/.test(noLists), `Library with no playlists names "Save to playlist" ("${noLists}")`);
  // Home with every row failing (the server gone) says so once, with Try again, not a blank page (the audit's change 7)
  await page.evaluate(() => { window.__hl = HomeRows.load; HomeRows.load = () => Promise.reject(new Error("Can't reach your server")); location.hash = "#/"; });
  const homeSays = await page.waitForSelector('#home-more [data-row="failed"] [data-retry]', { timeout: 8000 })
    .then(() => page.textContent("#home-more")).catch(() => "");
  await page.evaluate(() => { HomeRows.load = window.__hl; });
  ok(/Couldn't load this: Can't reach your server/.test(homeSays) && (homeSays.match(/Couldn't load this/g) || []).length === 1,
    `Home with every row failing says so once, with Try again ("${homeSays.trim().slice(0, 80)}")`);
  await page.goto(BASE + "/#/library");
  await page.waitForSelector("#lib-pl .vcard");
  ok((await page.textContent("#lib-pl")).includes("Watch later"), "library: your playlist");
  await page.click("#lib-pl .vcard");
  await page.waitForSelector(".mine-row");
  ok(await page.$$eval(".mine-row", (r) => r.length) === 1, "playlist page lists the saved video");
  // putting your playlist in order: the row's menu (works with a remote) and dragging the handle
  const pid = (await page.evaluate(() => location.hash)).split("/").pop();
  await page.evaluate(async (pid) => fetch(`/api/tv/playlists/${pid}`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ add: [{ id: "mmmmmmmmmm1", title: "Old Muxed Video", type: "video" }, { id: "oooooooooo1", title: "Other Channel Video", type: "video" }] }) }), pid);
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll(".mine-row").length === 3);
  const mineIds = () => page.$$eval(".mine-row .vcard", (a) => a.map((x) => x.getAttribute("href").split("/").pop().split("?")[0]));
  const plBefore = await mineIds();
  await page.click(".mine-row >> nth=0 >> [data-mmenu]");
  await page.click('#menu .menu-item:has-text("Move down")');
  await page.waitForFunction((id) => document.querySelectorAll(".mine-row .vcard")[1]?.getAttribute("href").includes(id), plBefore[0]);
  const playingBefore = await page.evaluate(() => Player.current?.id || null);
  const grip = await (await page.$(".mine-row >> nth=2 >> .grip")).boundingBox(), first = await (await page.$(".mine-row >> nth=0")).boundingBox();
  await page.mouse.move(grip.x + 5, grip.y + 5); await page.mouse.down(); await page.mouse.move(grip.x + 5, first.y + 6, { steps: 6 }); await page.mouse.up();
  await page.waitForFunction((id) => document.querySelector(".mine-row .vcard")?.getAttribute("href").includes(id), plBefore[2]);
  const kept = await page.evaluate(async (pid) => (await (await fetch(`/api/tv/playlists/${pid}`)).json()).items.map((v) => v.id), pid);
  ok(kept.join() === [plBefore[2], plBefore[1], plBefore[0]].join(), "playlist: Move down from the menu, then dragged to the top, kept on the server");
  await sleep(300);
  ok((await page.evaluate(() => location.hash)).startsWith("#/mine/") && await page.evaluate(() => Player.current?.id || null) === playingBefore, "and letting go of the drag doesn't open a video");
  // (the two videos added here go again: For you, further on, leaves out what's already in your playlists)
  await page.evaluate(async (pid) => {
    const p = await (await fetch(`/api/tv/playlists/${pid}`)).json();
    for (const v of p.items.filter((x) => ["mmmmmmmmmm1", "oooooooooo1"].includes(x.id)))
      await fetch(`/api/tv/playlists/${pid}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ remove: v.item }) });
  }, pid);
  await page.goto(BASE + "/#/liked");
  await page.waitForSelector(".grid .vcard");
  ok((await page.textContent(".grid")).includes("Second Video"), "liked videos page");
  await page.goto(BASE + "/#/history");
  await page.waitForSelector(".grid .vcard");
  ok(await page.$$eval(".grid .vcard", (v) => v.length) >= 2, "history page");
  // Your stats (the owner's picks, 2026-11-04): from Library; the numbers, the last 30 days, the streak, what most
  await page.goto(BASE + "/#/library");
  await page.click('.lib-links a[href="#/stats"]');
  await page.waitForSelector(".stats-page .st-tile");
  ok(await page.$$eval(".st-tile", (t) => t.length) === 5 && await page.$$eval(".st-chart .st-bar", (b) => b.length) === 30
    && /active/.test(await page.getAttribute('#st-range a[href="#/stats?range=year"]', "class")), "Your stats: from Library, the numbers, the last 30 days, this year's");
  ok(!!(await page.$('a[href="/api/tv/stats/export"][download]')) && !!(await page.$('a[href="#/stats/household"]')), "Your stats: Download your history, and Everyone's for an admin");
  await page.click("#st-week");
  await page.waitForSelector('#st-week[aria-pressed="true"]');
  ok((await (await page.request.get(BASE + "/api/me")).json()).settings.tv_week_alert === true, 'Your stats: the Sunday "Your week" alert, turned on');
  await page.click("#st-week");
  await page.waitForSelector('#st-week[aria-pressed="false"]');
  await page.click('a[href="#/stats/household"]');
  await page.waitForSelector(".st-person");
  ok(/viewer/.test(await page.textContent(".st-people")), "Everyone's stats: each profile's time (admins)");
  // the yearly recap (the owner's picks, 2026-11-04; RECAP_ALWAYS here, else 1 Dec - 31 Jan): Home's banner until it's
  // watched, a card at a time, the year's top song quietly under it
  await page.evaluate(() => fetch("/api/history", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ track: { id: "aaaaaaaaaaa", title: "First Song", artists: [{ name: "Fake Band" }], duration: 200 } }) }));
  await page.goto(BASE + "/#/");
  await page.waitForSelector("#home-search");
  await page.evaluate(() => { state.me.recap = { ...state.me.recap, seen: false }; route(); });
  await page.waitForSelector(".recap-banner #recap-open");
  ok(/Your \d{4} is ready/.test(await page.textContent(".recap-banner")), "the yearly recap: a banner on Home until it's watched");
  await page.click("#recap-open");
  await page.waitForSelector("#recap .rc-big");
  ok(/^Your \d{4}$/.test(await page.textContent("#recap .rc-big")) && !!(await page.$('#recap [data-rc="music"]')), "the recap: its first card, the year's top song under it (Stop music)");
  let rcN = 0;
  while (await page.$('#recap [data-rc="next"]') && rcN++ < 15) await page.click('#recap [data-rc="next"]');
  ok(/^That was \d{4}$/.test(await page.textContent("#recap .rc-big")) && rcN >= 2 && !!(await page.$('#recap a[data-rc="stats"]')),
    `the recap: ${rcN + 1} cards, then Your stats`);
  await waitFor(page, () => fetch("/api/me").then((r) => r.json()).then((d) => d.recap.seen === true));
  ok(true, "the recap: watched to the end, counted (Home's banner goes)");
  await page.click('#recap a[data-rc="close"]');
  await page.waitForFunction(() => location.hash === "#/" && !!document.querySelector("#home-search") && !document.querySelector(".recap-banner"));
  ok(true, "the recap: Close, Home without the banner");
  await page.goto(BASE + "/#/stats");
  await page.waitForSelector(".stats-page .recap-banner a[href='#/recap']");
  ok(true, "the recap: on Your stats after it's watched (Watch again)");
  // the server's What's new (the owner's ask, 2026-11-04): once after it updates (here: a profile that last saw an old one)
  await page.evaluate(() => fetch("/api/updates/seen", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: "0.2.130" }) }));
  await page.reload();
  await page.waitForSelector('#menu:not([hidden]) .t-title:has-text("What\'s new on your server")', { timeout: 15000 });
  ok(/Encore 0\.2\.130 → /.test(await page.textContent("#menu .t-sub")) && await page.$$eval("#menu .upd-ver", (x) => x.length) >= 2,
    "What's new on your server: once after it updates, from the version this profile saw (the newest in full, the ones before by name)");
  await page.click('#menu:not([hidden]) .menu-item:has-text("OK")');
  await page.reload();
  await page.waitForSelector("#view h1");
  await sleep(1500);
  ok(await page.evaluate(() => document.querySelector("#menu").hidden), "What's new: only once");
  await page.goto(BASE + "/#/account");
  await page.click("#upd-news");
  await page.waitForSelector('#menu:not([hidden]) .t-title:has-text("What\'s new on your server")', { timeout: 10000 });
  ok(await page.$$eval("#menu .upd-ver", (x) => x.length) >= 2, "Account → App & updates: What's new, any time (a button: a card on a TV)");
  await page.click('#menu:not([hidden]) .menu-item:has-text("OK")');
  // the page's own scripts under its version, and Reload drops the service worker's kept copies first (the owner,
  // 2026-12-11: after a server update, Reload kept the old page)
  const ownVer = await page.evaluate(() => APP_VERSION);
  ok(await page.$$eval("script[src^='/'], link[rel=stylesheet][href^='/']", (els, v) => els.length >= 5
      && els.every((e) => (e.getAttribute("src") || e.getAttribute("href")).endsWith(`?v=${v}`)), ownVer),
    "the page's own scripts and styles are asked for under its version (a new version: new addresses)");
  await page.route(/\/api\/updates\?/, async (r) => { const res = await r.fetch(); const j = await res.json(); r.fulfill({ response: res, json: { ...j, version: "9.9.9" } }); });
  await page.evaluate(() => caches.open("tv-shell-0.0.1-test").then((c) => c.put("/old.js", new Response("old"))));
  await page.reload();
  await page.waitForSelector(".upd-panel #upd-page", { timeout: 15000 });
  ok(/Encore 9\.9\.9 is ready/.test(await page.textContent(".upd-panel")), "Account → This page: a newer page on the server, Reload");
  await Promise.all([page.waitForEvent("load", { timeout: 15000 }), page.click("#upd-page")]);
  await page.unroute(/\/api\/updates\?/);
  ok(!(await page.evaluate(() => caches.keys())).includes("tv-shell-0.0.1-test"), "Reload: the service worker's kept copies are dropped first, then the page loads again");
  // Encore TV's new look (web-tv/next, AIOStreams' app with Encore's changes: docs/ui-overhaul-research.md section 8):
  // Account → Try it opens it signed in as you, in Encore's colours; Back to Encore TV comes back. And the source.
  await page.goto(BASE + "/#/account");
  await page.waitForSelector(".upd-panel #upd-next", { timeout: 15000 });
  ok(await page.$eval(".upd-panel a[href='/api/source']", (a) => a.hasAttribute("download")), "Account → App & updates: Encore's source, a download");
  const nextErrs = [];
  const onNextErr = (e) => nextErrs.push(String(e));
  page.on("pageerror", onNextErr);
  await page.click("#upd-next");
  await page.waitForSelector("[data-ui=home-rows]", { timeout: 20000 });
  ok(await page.evaluate(() => location.pathname) === "/next/" && await page.title() === "Encore TV",
    "the new look at /next/: signed in as you, no sign-in to do");
  ok(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--color-brand-500").trim()) === "255 77 90",
    "the new look: Encore's coral, not AIOStreams' colours");
  ok(await page.$eval("link[rel=icon]", (l) => l.getAttribute("href")) === "/next/logo.svg", "the new look: Encore's logo");
  // (0.2.282, the owner: "make the homepage the way it would look. Move 'back to encore' under 'you'") no message on
  // Home when the addon has no catalogs; Back to Encore TV is in the phone's You menu
  await page.waitForTimeout(1500);
  ok(!/still being built/.test(await page.evaluate(() => document.body.innerText)) && !(await page.$("[data-luffy-error-image]")),
    "the new look's Home: as it will look, no \"still being built\" message");
  const deskSize = page.viewportSize();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator("[data-ui=mobile-nav-item][aria-label=Account]").click({ timeout: 10000 });
  await Promise.all([page.waitForURL(BASE + "/", { timeout: 15000 }), page.locator("[role=menuitem][data-name=todays-page]").click({ timeout: 10000 })]);
  await page.setViewportSize(deskSize);
  page.off("pageerror", onNextErr);
  ok(!nextErrs.length, "the new look: Today's page under You (the owner's i2, 0.2.334), and nothing went wrong on it" + (nextErrs.length ? `: ${nextErrs[0]}` : ""));
  // (0.2.334, the owner's i1 and i2) the new look first in a browser: Account → App & updates → Open it first here; today's
  // Home then opens it; Today's page in its menu stays on today's page in that tab; Turn off
  {
    await page.goto(BASE + "/#/account");
    await page.waitForSelector(".upd-panel #upd-next-app", { timeout: 15000 });
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/", { timeout: 15000 }), page.click(".upd-panel #upd-next-app")]);
    const keys = () => page.evaluate(() => [localStorage.getItem("encore.newLook"), localStorage.getItem("encore.next.appPlayer"), sessionStorage.getItem("encore.today")].join());
    const turnedOn = await keys();
    await page.goto(BASE + "/");
    await page.waitForURL((u) => u.pathname === "/next/", { timeout: 15000 }).catch(() => {});
    const sent = await page.evaluate(() => location.pathname);
    await page.waitForSelector("[data-ui=home-rows]", { timeout: 20000 });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator("[data-ui=mobile-nav-item][aria-label=Account]").click({ timeout: 10000 });
    await Promise.all([page.waitForURL((u) => u.pathname === "/", { timeout: 15000 }), page.locator("[role=menuitem][data-name=todays-page]").click({ timeout: 10000 })]);
    await page.setViewportSize(deskSize);
    await page.waitForSelector("#home-more h2", { timeout: 20000 }).catch(() => {});
    const stayed = await page.evaluate(() => location.pathname);
    ok(turnedOn === "1,," && sent === "/next/" && stayed === "/",
      "the new look first in a browser (i1): Open it first here, today's Home sends you there, its menu's Today's page stays here " + JSON.stringify({ turnedOn, sent, stayed }));
    await page.goto(BASE + "/#/account");
    await page.waitForSelector(".upd-panel #upd-next-app[data-on='1']", { timeout: 15000 });
    await page.click(".upd-panel #upd-next-app");
    await page.waitForSelector(".upd-panel #upd-next-app[data-on='0']", { timeout: 10000 });
    ok((await keys()).startsWith(","), "…and Turn off: today's page opens first again");
    await page.evaluate(() => sessionStorage.removeItem("encore.today"));
  }
  await page.goto(BASE + "/#/subscriptions");
  await page.waitForSelector("#s-list .ccard");
  ok((await page.textContent("#s-list")).includes("Fake Channel"), "subscriptions page");
  // signed in to YouTube (on the music site): its subscriptions show up by themselves, no button to press
  await page.evaluate(() => fetch("/api/me/youtube", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ headers: "cookie: SAPISID=abc; other=1" }) }));
  await page.reload();
  await page.waitForFunction(() => [...document.querySelectorAll("#s-list h2")].some((h) => h.textContent.startsWith("On YouTube")));
  ok((await page.textContent("#s-list")).includes("Other"), "signed in to YouTube: its subscriptions show up by themselves");
  await page.goto(BASE + "/#/");
  await page.waitForFunction(() => document.querySelector("#home-more")?.textContent.includes("From a YouTube subscription"));
  ok(true, "home: new videos from YouTube subscriptions too");
  await page.evaluate(() => fetch("/api/me/youtube", { method: "DELETE" }));

  // --- download to the server, then it plays from there
  await page.goto(BASE + "/#/watch/vvvvvvvvvv2");
  await page.waitForSelector("#w-dl");
  await page.click("#w-dl");
  await page.click("#menu .menu-item >> text=360p >> nth=-1");   // (the last 360p: "keep on the server"; the first saves to this device)
  await page.waitForSelector("#toast:not([hidden]) >> text=Downloading to the server");
  await page.goto(BASE + "/#/downloads");
  await page.waitForFunction(() => document.querySelector("#d-lib")?.textContent.includes("Second Video"), null, { timeout: 20000 });
  ok(true, "downloads page shows the video on the server");
  ok(await page.evaluate(() => fetch("/api/tv/play/vvvvvvvvvv2").then((r) => r.json()).then((p) => p.local === true)), "and it now plays from the server's copy");

  // --- save to this device without keeping it on the server (the server makes a temporary file), and remove from the server
  await page.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await page.waitForSelector("#w-dl");
  await page.click("#w-dl");
  const labels = await page.$$eval("#menu .menu-title, #menu .menu-item", (els) => els.map((e) => e.textContent.trim()));
  ok(labels.some((t) => t.startsWith("Save to this device, in")) && labels.some((t) => t.startsWith("Keep on the server (admins)")), "the download menu offers saving to this device, and (to an admin) keeping it on the server");
  const [dl] = await Promise.all([
    page.waitForEvent("download", { timeout: 30000 }),
    page.click("#menu .menu-item >> text=360p >> nth=0"),
  ]);
  ok(/First Video \(360p\)\.mp4$/.test(dl.suggestedFilename()), `it arrives as a file on this device: ${dl.suggestedFilename()}`);
  ok(await page.evaluate(() => fetch("/api/tv/server-library/ids").then((r) => r.json()).then((j) => j.ids.vvvvvvvvvv1 === undefined)), "and it was not put in the server's library");
  await page.goto(BASE + "/#/downloads");
  await page.waitForSelector('#d-lib [data-rm="vvvvvvvvvv2"]');
  ok(true, "Library → Downloads lists the server's videos, each with Remove");
  await page.click('#d-lib [data-rm="vvvvvvvvvv2"]');
  await page.waitForFunction(() => !document.querySelector('#d-lib [data-rm="vvvvvvvvvv2"]'));
  ok(await page.evaluate(() => fetch("/api/tv/play/vvvvvvvvvv2").then((r) => r.json()).then((p) => p.local !== true)), "Remove deletes it from the server");

  // --- For you: picks from what you watched, with "not interested" and undo
  await page.goto(BASE + "/#/foryou?fresh=1");
  await page.waitForSelector("#fy-grid .rec");
  ok((await page.textContent("#fy-grid")).includes("Old Muxed Video") && (await page.textContent("#fy-grid")).includes("Because you watched"), "For you: a pick, saying why");
  ok(!(await page.textContent("#fy-grid")).includes("Second Video"), "For you: leaves out what you've watched");
  ok(await page.evaluate(() => !document.querySelector("#fy-grid [data-recmenu], #fy-grid .rec-x")), "For you: no menu button on each card (it would be in the remote's way); right-click or long-press opens the menu");
  await shot(page, "foryou");
  await page.click('#fy-grid [data-rec="mmmmmmmmmm1"] a.vcard', { button: "right" });
  await page.click("#menu .menu-item >> text=Not interested");
  await page.waitForSelector('#fy-grid [data-rec="mmmmmmmmmm1"][hidden]', { state: "attached" });
  ok(true, "Not interested hides it");
  await page.click("#toast .toast-act");
  await page.waitForSelector('#fy-grid [data-rec="mmmmmmmmmm1"]:not([hidden])');
  ok(true, "Undo brings it back");
  await page.click('#fy-grid [data-rec="mmmmmmmmmm1"] a.vcard', { button: "right" });
  await page.click("#menu .menu-item >> text=Don't recommend");
  await page.waitForSelector('#fy-grid [data-rec="mmmmmmmmmm1"][hidden]', { state: "attached" });
  await page.goto(BASE + "/#/hidden");
  await page.waitForSelector(".hid-row");
  ok((await page.textContent("#hid-list")).includes("Fake Channel"), "Hidden page lists the channel");
  await page.click(".hid-row button");
  await page.waitForFunction(() => !document.querySelector(".hid-row"));
  ok(true, "and Show again unhides it");
  await shot(page, "hidden");

  // --- a stream YouTube stopped sending: the page asks for a new plan once and carries on
  let broken = true, replans = 0;
  await ctx.route("**/api/tv/media/ffffffffff1/**", (r) => (broken ? r.fulfill({ status: 404, body: "no such stream" }) : r.continue()));
  ctx.on("request", (r) => { if (/\/api\/tv\/play\/ffffffffff1/.test(r.url()) && ++replans === 2) broken = false; });
  await page.goto(BASE + "/#/watch/ffffffffff1");
  for (let t = 0; replans < 2 && t < 150; t++) await page.waitForTimeout(100);
  await page.waitForTimeout(300);
  await page.waitForFunction(() => document.querySelector("#video").currentTime > 0.5, null, { timeout: 30000 });
  ok(replans === 2 && await page.isHidden("#stage-msg"), "a failing stream: looked up again by itself, and it plays");
  await ctx.unroute("**/api/tv/media/ffffffffff1/**");
  // the admin's Server stats: who's on and what plays, and that error (it came right by itself)
  await page.goto(BASE + "/#/admin/stats");
  await page.waitForSelector(".stats-tiles");
  const statsText = await page.textContent("#view");
  ok(/viewer/.test(statsText) && /Player error/.test(statsText) && /came right by itself/.test(statsText) && /Video starts/.test(statsText),
    "Server stats: who's on, the player's error (recovered), video starts");
  await shot(page, "server-stats");

  // --- unavailable and live videos explain themselves
  await page.goto(BASE + "/#/watch/gggggggggg1");
  await page.waitForFunction(() => document.querySelector("#w-info")?.textContent.includes("isn't available"), null, { timeout: 15000 });
  ok(true, "unavailable video explained");
  await page.goto(BASE + "/#/watch/lllllllll01");
  await page.waitForFunction(() => document.querySelector("#video").currentTime > 0.5, null, { timeout: 25000 });
  const t0 = await page.evaluate(() => document.querySelector("#video").currentTime);
  await sleep(1500);
  ok(await page.evaluate((t) => document.querySelector("#video").currentTime > t, t0), "live stream plays (HLS through the server's relay)");
  await page.hover("#stage video");
  await page.waitForSelector("#ctl:not([hidden])");
  ok(/LIVE/.test(await page.textContent("#ctl-time")), "live: the controls say LIVE");
  await page.hover("#stage video"); await page.click("#ctl-settings");
  ok((await page.textContent("#ctl-menu")).includes("picked automatically") && !(await page.textContent("#ctl-menu")).includes("Speed"),
    "live: the gear is there too, saying the quality is automatic (no speed for live)");
  await page.keyboard.press("Escape");
  ok(!(await page.evaluate(() => performance.getEntriesByType("resource").some((e) => /googlevideo|:9296\/hls/.test(e.name)))), "live: the page only talks to the server");
  await shot(page, "live");

  // --- go-live: Live now on Home (after the server has looked); admins record channels
  await page.goto(BASE + "/#/channel/UCfakechannel00000000001");
  await page.waitForSelector("#ch-record");
  // the channel's bell: its new videos are alerts (settings tv_bells)
  await page.click('[data-bell="UCfakechannel00000000001"]');
  await page.waitForSelector('[data-bell="UCfakechannel00000000001"][aria-pressed="true"]');
  ok((await (await page.request.get(BASE + "/api/me")).json()).settings.tv_bells.includes("UCfakechannel00000000001"), "bell: on for the channel, saved to the profile");
  await page.click('[data-bell="UCfakechannel00000000001"]');
  await page.waitForSelector('[data-bell="UCfakechannel00000000001"][aria-pressed="false"]');
  ok((await (await page.request.get(BASE + "/api/me")).json()).settings.tv_bells.length === 0, "bell: and off again");
  await page.click('#view .chip[href$="tab=related"]');
  await page.waitForSelector('#ch-items .ccard[href="#/channel/UCfeatured00000000000001"]');
  ok(/Featured Friend/.test(await page.textContent("#ch-items")) && !(await page.$("#ch-more")) && /active/.test(await page.getAttribute('#view .chip[href$="tab=related"]', "class")),
    "a channel's Related tab: channels like it (the ones it features, here)");
  await page.goto(BASE + "/#/channel/UCfakechannel00000000001");
  await page.waitForSelector("#ch-items .vcard");
  await page.click("#ch-record");
  await page.waitForFunction(() => /will be recorded/.test(document.querySelector("#toast").textContent));
  await page.goto(BASE + "/#/admin/live");
  await page.waitForSelector("#lr-check");
  ok(await page.$$eval(".lr-ch", (r) => r.length) === 1, "admin: the channel is on the Live recording page");
  await page.click("#lr-check");
  await page.waitForFunction(() => /Recording now|REC/.test(document.querySelector("#view").textContent) || document.querySelector("#lr-recs .lr-rec"), null, { timeout: 15000 });
  ok(true, "admin: Check now finds it live and records");
  for (let i = 0; i < 30 && !(await page.$("#lr-recs .lr-rec")); i++) { await sleep(300); await page.reload(); await page.waitForSelector("#lr-check"); }
  if (!(await page.$("#lr-recs .lr-rec"))) console.log("LIVE PAGE:", (await page.textContent("#view")).slice(0, 600));
  await shot(page, "live-recording");
  ok(await page.$('#lr-recs .lr-rec a[href^="#/watch/lllllllll01"]'), "admin: the recording is listed");
  // (the fake stream went live 3 hours before and its recording is as long: it has the start)
  ok(/From the start/.test(await page.textContent("#lr-recs .lr-rec")), "admin: a recording says it has the stream's start");
  // Delete: pressed twice, and only that recording goes (the owner, 2026-12-10: they couldn't be deleted)
  await page.click("#lr-recs .lr-rec [data-del]");
  ok(/Sure\? Press again/.test(await page.textContent("#lr-recs .lr-rec [data-del]")) && await page.$("#lr-recs .lr-rec"), "admin: Delete asks once more first");
  await page.click("#lr-recs .lr-rec [data-del]");
  await page.waitForFunction(() => !document.querySelector("#lr-recs .lr-rec") && /Deleted Live Now/.test(document.querySelector("#toast").textContent));
  ok(!("lllllllll01" in (await page.evaluate(() => fetch("/api/tv/server-library/ids").then((r) => r.json()))).ids), "admin: Delete takes the recording off the server");
  await page.goto(BASE + "/#/");
  await page.waitForFunction(() => [...document.querySelectorAll("#home-more h2")].some((h) => /Live now/.test(h.textContent)));
  ok(await page.$('#home-more a[href^="#/watch/lllllllll01"]') && [...await page.$$eval("#home-more h2", (h) => h.map((x) => x.textContent))].some((t) => /Coming up live/.test(t)),
    "home: Live now and Coming up live, from channels you follow");
  await page.evaluate(() => fetch("/api/tv/admin/live", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ channel: { id: "UCfakechannel00000000001" }, remove: true }) }));

  // --- movies and shows (flag tv_addons): this profile's own addon (a fake AIOStreams on the media host)
  ok(await page.$('[data-nav="watch"]:not([hidden])') && !(await page.$('[data-nav="movies"], [data-nav="anime"]')), "Watch is in the menu (one item for movies, shows and anime)");
  await page.goto(BASE + "/#/watch");
  await page.waitForFunction(() => location.hash === "#/movies");
  await page.waitForSelector('#m-rows a.btn[href="#/account"]');
  ok(true, "Movies & shows: says to add the addon first");
  await page.goto(BASE + "/#/account");
  await page.waitForSelector("#addon-form");
  await page.fill('#addon-form input[name="url"]', "https://example.com/not-an-addon");
  await page.click("#addon-form button");
  await page.waitForFunction(() => /install link/.test(document.querySelector("#addon-err").textContent));
  ok(true, "Account: a link that isn't an addon's says so");
  await page.fill('#addon-form input[name="url"]', `http://127.0.0.1:${MEDIA}/addon/web/manifest.json`);
  await page.click("#addon-form button");
  await page.waitForFunction(() => /AIOStreams web/.test(document.querySelector("#addon-panel").textContent) && document.querySelector("#addon-playback"));
  ok(!(await page.innerHTML("#addon-panel")).includes("/addon/web/") && await page.inputValue('#addon-form input[name="url"]') === "",
    "Account: the addon is added; its link isn't shown again");
  // several own links (the owner, 2026-12-11): a second one, moved first, then taken away (the first is first again)
  await page.fill('#addon-form input[name="url"]', `http://127.0.0.1:${MEDIA}/addon/other/manifest.json`);
  await page.click("#addon-form button");
  await page.waitForFunction(() => document.querySelectorAll("#addon-links .addon-link").length === 2 && document.querySelector("#addon-order"));
  ok((await page.$$eval("#addon-links .addon-link b", (b) => b.map((x) => x.textContent))).join("|") === "AIOStreams web|AIOStreams other"
    && !(await page.innerHTML("#addon-panel")).includes("/addon/other/"), "Account: a second addon of your own joins the first (its link isn't shown)");
  await page.click('#addon-links .addon-link:nth-child(2) [data-lact="up"]');
  await page.waitForFunction(() => document.querySelector("#addon-links .addon-link b")?.textContent === "AIOStreams other");
  ok(true, "Account: your addons in the order you set (moved up)");
  await page.click('#addon-links .addon-link:nth-child(1) [data-lact="remove"]');
  await page.waitForFunction(() => document.querySelectorAll("#addon-links .addon-link").length === 1
    && document.querySelector("#addon-links .addon-link b").textContent === "AIOStreams web" && !document.querySelector("#addon-order"));
  ok(true, "Account: one of them removed; the other stays");
  // Reload (the owner, 2026-12-13: "I don't want to have to find the URL each time to refresh it")
  await page.click("#addon-reload");
  await page.waitForFunction(() => /Reloaded AIOStreams web/.test(document.querySelector("#toast")?.textContent || "") && document.querySelector("#addon-reload:not([disabled])"));
  ok(!(await page.innerHTML("#addon-panel")).includes("/addon/web/"), "Account: Reload reads your addon again from the link kept (no pasting it)");
  await page.goto(BASE + "/#/movies");
  await page.waitForSelector("#m-rows .tcard");
  ok((await page.$$eval(".watch-tabs .chip", (c) => c.map((x) => x.textContent))).join() === "Movies,Shows,Anime"
    && await page.$('.watch-tabs .chip.active[href="#/movies"]'), "Watch: Movies | Shows | Anime tabs");
  ok((await page.$$eval("#m-rows h2", (h) => h.map((x) => x.textContent))).join("|") === "Popular movies|Trending|RealDebrid Downloads",
    "Movies: the addon's movie rows; the debrid library last");
  await shot(page, "addon-rows");
  await page.click('.watch-tabs a[href="#/shows"]');
  await page.waitForFunction(() => [...document.querySelectorAll("#m-rows h2")].map((x) => x.textContent).join("|") === "Popular shows|Trending");
  ok(true, "Shows: the show rows");
  await page.goto(BASE + "/#/watch");
  await page.waitForFunction(() => location.hash === "#/shows");
  ok(true, "Watch opens the tab used last");
  await page.waitForSelector("#m-rows .tcard img");
  ok(await page.$eval("#m-rows .tcard img", (i) => i.complete && i.naturalWidth > 0 || i.src.includes("/api/img")), "posters through the server");
  await page.fill("#m-search input", "show");
  await page.press("#m-search input", "Enter");
  await page.waitForSelector('#m-rows .tcard[href="#/title/series/tt0000002"]');
  ok(true, "Movies & shows: search");
  await page.click('#m-rows .tcard[href="#/title/series/tt0000002"]');
  await page.waitForSelector(".episodes .episode");
  ok((await page.$$eval("#t-seasons .chip", (c) => c.map((x) => x.textContent))).join() === "Season 1,Season 2,Specials", "a show's page: its seasons");
  ok(await page.$$eval(".episodes .episode", (e) => e.length) === 3, "and the season's episodes");
  await page.evaluate(() => { document.querySelector(".t-info").dataset.same = "1"; });
  await page.click("#t-seasons .chip:nth-child(2)");
  await page.waitForFunction(() => /Season 2/.test(document.querySelector("#t-seasons .chip.active")?.textContent || ""));
  ok(await page.$('.t-info[data-same="1"]') && /s=2$/.test(await page.evaluate(() => location.hash)) && /Episode 1/.test(await page.textContent(".episodes")),
    "another season: its episodes, in place (no reload), and the address keeps it");
  ok(/^(Play|Resume) S\d+ E\d+$/.test((await page.textContent("#t-play")).trim()), "a show's page: Play or Resume an episode at the top");
  // (a tap plays an episode: its versions are a long-press, hold OK on a TV)
  await page.$eval(".episodes .episode", (b) => b.dispatchEvent(new CustomEvent("hold", { bubbles: true })));   // (this addon takes a moment to answer, as AIOStreams does)
  await page.waitForSelector("#menu:not([hidden]) .menu-head.busy .spinner");
  await shot(page, "addon-versions-loading");
  ok(/Finding versions/.test(await page.textContent("#menu")) && /Cancel/.test(await page.textContent("#menu .menu-item")),
    "an episode: the versions menu opens at once, saying it's looking (Cancel to stop)");
  await page.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)", { timeout: 15000 });
  ok(/Test Show · S2 E1/.test(await page.textContent("#menu .t-title")) && await page.$eval("#menu .t-title", (t) => t.getBoundingClientRect().width > 200)
    && /3 versions/.test(await page.textContent("#menu .t-sub")), "then its versions, under the show and episode in full");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  {   // the Search page: YouTube · Movies & shows · Anime ("don't assume one or the other"): it asks, then starts on the last pick
    await page.evaluate(() => store.set(ukey("searchSrc"), ""));
    await page.goto(BASE + "/#/search?q=Test");
    await page.waitForSelector(".search-src .chip");
    const first = await page.evaluate(() => ({ chips: [...document.querySelectorAll(".search-src .chip")].map((c) => c.textContent + (c.classList.contains("active") ? "*" : "")),
      ask: document.querySelector("#results").textContent, hint: document.querySelector("#page-q").placeholder }));
    ok(first.chips.join() === "YouTube,Movies & shows,Anime" && /What would you like to search/.test(first.ask) && /Pick what to search/.test(first.hint),
      "Search page: YouTube, Movies & shows or Anime; the first time it asks, nothing assumed " + JSON.stringify(first));
    await page.click('.search-src .chip:has-text("Movies & shows")');
    await page.waitForFunction(() => location.hash.includes("s=titles") && document.querySelector("#results .tcard"), null, { timeout: 30000 });
    ok(await page.evaluate(() => document.querySelector("#page-q").placeholder === "Search movies and shows" && document.querySelector("#page-q").value === "Test"),
      "Search page: Movies & shows searches your addon, with the same words");
    await page.goto(BASE + "/#/search");
    await page.waitForSelector(".search-src .chip.active");
    ok(await page.textContent(".search-src .chip.active") === "Movies & shows", "Search page: starts on the last pick");
    await page.goto(BASE + "/#/search?s=anime&q=Test");
    await page.waitForSelector("#results .tcard, #results a[href^='#/anime/']", { timeout: 30000 });
    ok(true, "Search page: Anime searches AniList");
    await page.goto(BASE + "/#/");
    await page.waitForSelector("#home-q");
    await page.fill("#home-q", "cats"); await page.press("#home-q", "Enter");
    await page.waitForFunction(() => location.hash === "#/search?q=cats&s=yt");
    ok(true, "Home's box: always YouTube, whatever the Search page last did");
    await page.evaluate(() => store.set(ukey("searchSrc"), "yt"));
  }
  {   // episode cards ("S2 E3" on the still, how long is left) and backdrop cards (the title's logo over its backdrop)
    const c = await page.evaluate(() => {
      const ep = acard({ type: "addon", id: "a:series:tt0000002:2:3", name: "Test Show", season: 2, episode: 3, episode_name: "Episode 3", pos: 600, dur: 1680, thumb: "x" });
      const was = CardStyle.get(); CardStyle.set("backdrops");
      const row = posterRow([{ type: "title", kind: "series", id: "tt0000002", name: "Test Show", logo: "http://127.0.0.1:9296/img/logo.png", background: "http://127.0.0.1:9296/img/b.jpg" },
        { type: "title", kind: "movie", id: "tt0000001", name: "No Logo Movie", poster: "http://127.0.0.1:9296/img/a.jpg" }]);
      CardStyle.set(was);
      return { ep, row };
    });
    ok(/class="ep-badge">S2 E3</.test(c.ep) && /Episode 3 · 18 min left/.test(c.ep), "episode cards: S2 E3 on the still, and how long is left");
    ok(/grid backdrops row/.test(c.row) && (c.row.match(/class="tcard bcard"/g) || []).length === 2 && /class="b-logo"/.test(c.row) && /class="b-name">No Logo Movie/.test(c.row),
      "backdrop cards: the title's logo over its backdrop, its name where there's no logo");
  }
  {   // the new themes: OLED Black (true black), Sakura Night, Retro CRT; each readable
    const th = await page.evaluate(() => {
      const was = Theme.load(), out = {};
      for (const id of ["oled", "sakura", "crt"]) {
        Theme.save({ ...Theme.PRESETS.find((p) => p.id === id) });
        const cs = getComputedStyle(document.body);
        out[id] = { bg: cs.backgroundColor, text: cs.color };
      }
      Theme.save(was);
      return out;
    });
    ok(th.oled?.bg === "rgb(0, 0, 0)" && th.sakura && th.crt && Object.values(th).every((x) => x.bg !== x.text),
      "themes: OLED Black is true black; Sakura Night and Retro CRT apply " + JSON.stringify(th));
  }
  {   // every theme (and a mid-grey of your own) readable on its cards too: grey text, both accents and red at 4.5:1 (the owner's
      // yes on the UI audit, 2026-11-06: Daylight's and Paper Mint's grey text was 4.1:1 there; a dark grey page made red 2.7:1; a mid grey can't reach 4.5 with anything but black)
    const low = await page.evaluate(() => {
      const out = [];
      for (const t of [...Theme.PRESETS, { id: "dark grey", bg: "#3a3a3a", accent: "#ff4d5a", accent2: "#5cb8ff" }, { id: "light grey", bg: "#d8d8d8", accent: "#ff4d5a", accent2: "#5cb8ff" }]) {
        const p = Theme.palette(t);
        for (const k of ["--text", "--muted", "--accent", "--accent2", "--danger"]) {
          const c = Math.min(Theme.contrast(p[k], p["--card"]), Theme.contrast(p[k], p["--bg"]));
          if (c < 4.5) out.push(`${t.id} ${k} ${c.toFixed(2)}`);
        }
      }
      return out;
    });
    ok(!low.length, "themes: text, grey text, both accents and red readable on the page and its cards (4.5:1) " + JSON.stringify(low));
    {   // a toast's Undo on the toast (it was the accent on the toast's light bar, 2.88:1) and the Funnel pill (white on red,
        // 3.32:1): 4.5:1 in every theme (the audit's change 37)
      const small = await page.evaluate(() => {
        const out = [];
        for (const t of [...Theme.PRESETS, { id: "dark grey", bg: "#3a3a3a", accent: "#ff4d5a", accent2: "#5cb8ff" }, { id: "light grey", bg: "#d8d8d8", accent: "#ff4d5a", accent2: "#5cb8ff" }]) {
          const p = Theme.palette(t), a = Theme.contrast(p["--toast-act"], p["--text"]), f = Theme.contrast(p["--bg"], p["--danger"]);
          if (a < 4.5 || f < 4.5) out.push(`${t.id} toast ${a.toFixed(2)} funnel ${f.toFixed(2)}`);
        }
        // and the page uses them: a toast's button, and the pill
        const hexOf = (c) => "#" + c.match(/\d+/g).slice(0, 3).map((n) => (+n).toString(16).padStart(2, "0")).join("");
        const p = Theme.palette(Theme.load());
        const b = document.createElement("button"); b.className = "toast-act"; document.body.append(b);
        const pill = document.createElement("span"); pill.className = "pill bw-funnel"; document.body.append(pill);
        const got = { act: hexOf(getComputedStyle(b).color), pill: hexOf(getComputedStyle(pill).color), pillBg: hexOf(getComputedStyle(pill).backgroundColor) };
        b.remove(); pill.remove();
        if (got.act !== p["--toast-act"] || got.pill !== p["--bg"] || got.pillBg !== p["--danger"]) out.push("drawn " + JSON.stringify(got));
        return out;
      });
      ok(!small.length, "a toast's Undo and the Funnel pill readable in every theme (4.5:1) " + JSON.stringify(small));
    }
    // and a ring where the keyboard is, off a TV too: a menu row only changed its background
    const ring = await page.evaluate(() => { const b = document.createElement("button"); b.className = "menu-item"; b.textContent = "x"; document.body.append(b); return true; });
    await page.keyboard.press("Shift");
    const st = await page.evaluate(() => { const b = document.querySelector("body > button.menu-item"); b.focus();
      const cs = getComputedStyle(b), r = { visible: b.matches(":focus-visible"), style: cs.outlineStyle, width: cs.outlineWidth }; b.remove(); return r; });
    ok(ring && st.visible && st.style === "solid" && parseFloat(st.width) >= 2, "a computer or a phone: a ring on what the keyboard is on (a menu row) " + JSON.stringify(st));
  }
  {   // a version that won't play: the next best one by itself (the most like it, of those that play here), saying so
    const mv = (await (await page.request.get(BASE + "/api/tv/addon/streams/movie/tt0000001")).json()).versions;
    const dead = mv.find((v) => v.name === "Elsewhere"), fhd = mv.find((v) => /FHD/.test(v.name));
    await page.goto(BASE + `/#/play/${encodeURIComponent("a:movie:tt0000001")}?v=${dead.v}`);
    await page.waitForFunction(() => /That version wouldn't play: trying/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 30000 });
    await page.waitForFunction((v) => Player.castable()?.version === v && document.querySelector("#video").currentTime > 0.3, fhd.v, { timeout: 30000 });
    ok(/FHD/.test(await page.textContent("#toast")), "a version that won't play: Encore tries the next best one by itself, and says which");
    await page.waitForFunction(() => /Version: .*FHD/.test(document.querySelector("#w-ver")?.textContent || ""), null, { timeout: 10000 });
    ok(true, "the playing page then names the version that plays");
    await page.evaluate(() => { document.querySelector("#video").pause(); Player.stop(); });
  }
  {   // a version the debrid service doesn't have yet ("❌ Not Ready (RD)") plays its "not cached yet" clip: not the film.
    // The next best version plays instead, a Ready one, saying so; the clip isn't counted (the owner, 2026-11-04)
    const nv = (await (await page.request.get(BASE + "/api/tv/addon/streams/movie/tt0000045")).json()).versions;
    const nr = nv.find((v) => v.cached === false), rd = nv.find((v) => v.cached === true);
    ok(nr && rd && nv.indexOf(nr) === 0, "Ready and Not Ready read from a version's text");
    await page.goto(BASE + `/#/play/${encodeURIComponent("a:movie:tt0000045")}?v=${nr.v}`);
    await page.waitForFunction(() => /Not on your debrid service yet: trying/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 30000 });
    await page.waitForFunction((v) => Player.castable()?.version === v && document.querySelector("#video").currentTime > 0.3, rd.v, { timeout: 30000 });
    ok(true, "a Not Ready version's clip: the Ready one plays instead, and Encore says why");
    await page.evaluate(() => { document.querySelector("#video").pause(); Player.stop(); });
    // with a Real-Debrid key (a fake Real-Debrid): Versions… offers to get the Not Ready one ready, and asks for it
    const post = (u, b, m = "POST") => page.evaluate(([x, y, z]) => fetch(x, { method: z, headers: { "Content-Type": "application/json" }, body: y && JSON.stringify(y) }).then((r) => r.status), [u, b, m]);
    ok(await post("/api/tv/debrid", { key: "rdgoodkey0123456789abcdef" }) === 200, "Real-Debrid: a profile's key");
    // (the list itself only marks a version on Real-Debrid; what it thinks is behind holding the version: the owner's ask)
    const nrItem = '#menu:not([hidden]) .menu-item[data-hold]:has-text("4K UHD")';
    await page.evaluate(() => Titles.pick("movie", "tt0000045", { title: "Uncached Film", name: "Uncached Film" }));
    await page.waitForSelector(nrItem, { timeout: 20000 });
    ok(!(await page.$('#menu:not([hidden]) .menu-item:has-text("Get it ready")')), "Versions…: no Real-Debrid explaining in the list itself");
    await page.click(nrItem, { button: "right" });   // (hold OK on a TV, long-press on a phone)
    await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Get it ready on Real-Debrid")', { timeout: 10000 });
    await page.click('#menu:not([hidden]) .menu-item:has-text("Get it ready on Real-Debrid")');
    await page.waitForFunction(() => /Asked Real-Debrid for it/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 15000 });
    ok(true, "Versions…: holding a Not Ready version: Get it ready on Real-Debrid, and it's asked for (nothing plays)");
    await page.evaluate(() => Titles.pick("movie", "tt0000045", { title: "Uncached Film", name: "Uncached Film" }));
    await page.waitForFunction(() => [...document.querySelectorAll("#menu:not([hidden]) .menu-item")].some((b) => /⏳ RD \d+%|⚡ On RD/.test(b.textContent)), null, { timeout: 20000 });
    ok(true, "Versions…: then just a short mark on it (⏳ RD 40%, or ⚡ On RD)");
    await page.keyboard.press("Escape");
    await post("/api/tv/debrid", null, "DELETE");
    await sleep(300);
    // borrowed tracks (borrow.py; the owner's picks, 2026-11-04): holding a subtitled version offers English audio from
    // the dual-audio one, and asks for it (here the made-up files have no English, so it says it couldn't)
    // (the owner's AIOStreams format: the flags after 🗣 are its sound, after 📝 its subtitles: the 4K has English subtitles only)
    const bv = (await (await page.request.get(BASE + "/api/tv/addon/streams/series/kitsu:9:1")).json()).versions;
    const lendee = bv.find((v) => v.borrow?.state === "can");
    ok(lendee && lendee.height === 2160 && lendee.borrow.from === "the 1080p version" && !bv.find((v) => v.height === 1080)?.borrow,
      "borrowed tracks: the Japanese-only 4K (English only in its subtitles) can borrow English audio from the dual-audio remux");
    await page.evaluate(() => Titles.pick("series", "kitsu:9:1", { title: "Format Anime", name: "Format Anime" }));
    const subItem = '#menu:not([hidden]) .menu-item[data-hold]:has-text("4K UHD")';
    const subMore = '#menu:not([hidden]) .menu-row:has(.menu-item[data-hold]:has-text("4K UHD")) .menu-more';
    await page.waitForSelector(subItem, { timeout: 20000 });
    // a computer can't hold OK (the owner, 2026-11-05): the mark points at the ⋮ next to the version, which opens it
    ok(/English audio: ⋮/.test(await page.textContent(subItem)) && !/hold OK/.test(await page.textContent(subItem)) && !!(await page.$(subMore)),
      "a computer: the version's mark says English audio is behind its ⋮, and the ⋮ is there");
    await page.click(subMore);
    await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Add English audio from the 1080p version")', { timeout: 10000 });
    ok(/In a browser only the English subtitles/.test(await page.textContent('#menu:not([hidden]) .menu-item:has-text("Add English audio from the 1080p version")')),
      "a computer: Add English audio says a browser gets only its subtitles (the sound plays in the app)");
    await page.click('#menu:not([hidden]) .menu-item:has-text("Add English audio from the 1080p version")');
    await page.waitForFunction(() => /English audio/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 15000 });
    await page.waitForSelector('#menu:not([hidden]) .menu-item[data-hold]:has-text("4K UHD")', { timeout: 20000 });
    ok(true, "borrowed tracks: then back on Versions… (not the episodes: the owner, 2026-11-04)");
    await page.focus(subItem);
    await page.keyboard.press("Shift+F10");   // (the keyboard's menu key: what holding OK does)
    await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Play this version")', { timeout: 10000 });
    ok(true, "a computer: the menu key (Shift+F10) on a version opens its hidden menu");
    await page.keyboard.press("Escape");
    await page.waitForSelector('#menu:not([hidden]) .menu-item[data-hold]:has-text("4K UHD")', { timeout: 20000 });
    ok(true, "a version's hidden menu: Back goes back to Versions…");
    await waitFor(page, (v) => fetch("/api/tv/addon/borrow?kind=series&item=kitsu:9:1").then((r) => r.json()).then((d) => d.versions[v]?.state === "failed"), lendee.v, { timeout: 30000 });
    ok(true, "borrowed tracks: Add English audio from the 1080p version, asked for (and, with no English in these files, it says it couldn't)");
    // which version's English (the owner: "some sound better than others"): each one as its text says it is
    // (Versions… again: the list on screen may be from while it was still trying, whose menu has only how far it's got)
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("#menu").hidden);
    await page.evaluate(() => Titles.pick("series", "kitsu:9:1", { title: "Format Anime", name: "Format Anime" }));
    await page.waitForSelector(subItem, { timeout: 20000 });
    await page.click(subItem, { button: "right" });
    await page.click('#menu:not([hidden]) .menu-item:has-text("Pick which version\'s English")');
    await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("1080p · BluRay remux")', { timeout: 15000 });
    ok(/FLAC · 2\.0/.test(await page.textContent('#menu:not([hidden]) .menu-item:has-text("1080p · BluRay remux")')),
      "borrowed tracks: Pick which version's English: each with its sound, channels and source");
    await page.keyboard.press("Escape");
    await page.waitForSelector('#menu:not([hidden]) .menu-item[data-hold]:has-text("4K UHD")', { timeout: 20000 });
    await page.keyboard.press("Escape");
    await post("/api/me/settings", { anime_audio: "dub" });
    const dubPlan = await (await page.request.get(BASE + `/api/tv/addon/play/series/kitsu:9:1?v=${lendee.v}`)).json();
    await post("/api/me/settings", { anime_audio: "sub" });
    ok(dubPlan.borrowing === true && !dubPlan.borrowed && dubPlan.lend?.from === "the 1080p version",
      "borrowed tracks: an anime set to Dub, playing a version with no English: it's got ready by itself (and the app's Audio menu offers it)");
  }
  {   // Next on an episode: the episode after it, in the version most like the one playing (each episode has its own files)
    const vers = async (id) => (await (await page.request.get(BASE + `/api/tv/addon/streams/series/${id}`)).json()).versions;
    const [e2, e3, f1] = await Promise.all([vers("tt0000002:1:2"), vers("tt0000002:1:3"), vers("tt0000002:2:1")]);
    const web = (l) => l.find((v) => /FHD/.test(v.name));
    ok(e2[0].v !== e3[1].v && /2160p/.test(e3[0].filename) && web(e3) === e3[1], "(the test show: each episode's own files; S1E3's addon order has the 4K first)");
    await page.goto(BASE + `/#/play/${encodeURIComponent("a:series:tt0000002:1:2")}?v=${web(e2).v}`);
    await page.waitForFunction(() => { const v = document.querySelector("#video"); return v && v.currentTime > 0.3; }, null, { timeout: 30000 });
    // under the player: when it aired and how long, the show (year, rating), the version in one line, the rest of the season
    await page.waitForSelector('#w-season [data-ep="tt0000002:1:3"]', { timeout: 20000 });
    {
      const info = await page.evaluate(() => ({ about: document.querySelector("#w-about").innerText, ver: document.querySelector("#w-ver summary")?.innerText || "",
        open: document.querySelector("#w-ver details")?.open, season: [...document.querySelectorAll("#w-season [data-ep]")].map((b) => b.dataset.ep) }));
      ok(/Aired /.test(info.about) && !/Aired [^\n]*100 min/.test(info.about) && /Test Show/.test(info.about) && /^Version: .*FHD/.test(info.ver) && info.open === false && info.season.join() === "tt0000002:1:3",
        "the playing page: when the episode aired (not the show's runtime: Fringe's addon said 2 min), the show, the version folded into one line, and the rest of the season " + JSON.stringify(info));
      // Stats in a browser's player (the owner, 2026-11-05: none on a movie or an episode): in More (⋮), kept up to date
      // (once the episode is the one playing: the video's time moves before the page has it)
      await page.waitForFunction(() => Player.current?.type === "addon" && document.querySelector("#video").currentTime > 0.3, null, { timeout: 30000 });
      await page.evaluate(() => document.querySelector("#ctl-more").click());
      await page.click('#menu:not([hidden]) .menu-item:has-text("Stats")');
      await page.waitForSelector("#menu:not([hidden]) .menu-stats");
      const st = await page.textContent("#menu .menu-stats");
      ok(/Picture: \d+ × \d+/.test(st) && /Version: /.test(st) && /Loaded ahead: \d+ s/.test(st) && /Connected by: /.test(st),
        "a browser's player: More → Stats on an episode: the picture, the version, loaded ahead, the way in (" + st.split("\n").slice(0, 3).join("; ") + ")");
      await page.keyboard.press("Escape");
      await page.waitForFunction(() => document.querySelector("#menu").hidden);
    }
    {   // Skip intro for a regular show: TheIntroDB's times (asked from this page), on the player's bar and its Skip button
      const n = await page.evaluate(() => Sponsor.loadShow(Player.current, 1400));
      const marks = await page.evaluate(() => document.querySelectorAll("#ctl-marks > *").length);
      ok(n === 2 && marks >= 2, `Skip intro for shows: TheIntroDB's intro and credits for this episode, marked on the bar (${n} found, ${marks} marks)`);
      ok(await page.evaluate(async () => { const before = Sponsor.creditsAt(Player.current.id); await Sponsor.loadShow(Player.current, 8); return before === null && Sponsor.creditsAt(Player.current.id) === 5; }),
        "Skip intro for shows: known credits (past halfway) are where Up next comes");
      const parsed = await page.evaluate(() => [Sponsor.community("theintrodb", { intro: [{ start_ms: null, end_ms: 45000 }], credits: [{ start_ms: 1300000, end_ms: null }], recap: [] }, 1400),
        Sponsor.community("introdb", { intro: { start_sec: 5, end_sec: 60 }, recap: null, outro: { start_sec: 1350, end_sec: 1500 } }, 1400),
        Sponsor.community("introdb", { intro: { start_sec: 60, end_sec: 5 } }, 1400)]);
      ok(JSON.stringify(parsed.map((l) => l.map((x) => [x.category, x.start, x.end]))) === JSON.stringify([[["intro", 0, 45], ["outro", 1300, 1400]], [["intro", 5, 60], ["outro", 1350, 1400]], []]),
        "Skip intro for shows: both databases' answers read (a start from the beginning, credits to the end; nonsense left out) " + JSON.stringify(parsed));
      await page.evaluate(() => Sponsor.clear());
    }
    await page.hover("#stage video"); await page.click("#ctl-more");
    await page.waitForSelector("#menu:not([hidden]) .menu-item");
    ok(!(await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()))).includes("Next episode"), "(Next episode is the big controls' button: not in More)");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("#menu").hidden);
    await sleep(300);
    const hist = await page.evaluate(() => history.length);
    await page.evaluate(() => {   // (what the loading cover shows, as it changes)
      const el = document.querySelector("#stage-cover"); window.__cov = [];
      new MutationObserver(() => window.__cov.push({ hidden: el.hidden, title: el.querySelector(".sc-title").textContent, step: el.querySelector(".sc-step").textContent,
        img: el.querySelector(".sc-img").style.backgroundImage })).observe(el, { attributes: true, subtree: true, childList: true, characterData: true });
    });
    await page.evaluate(() => Player.next());   // the player's Next (the app's button and the remote's Next come here too)
    await page.waitForFunction(() => location.hash.startsWith("#/play/a%3Aseries%3Att0000002%3A1%3A3"), null, { timeout: 30000 });
    await page.waitForFunction(() => /S1 E3/.test(document.querySelector("#w-info")?.textContent || ""), null, { timeout: 30000 });
    const got = await page.evaluate(() => ({ id: Player.current?.id, v: new URLSearchParams(location.hash.split("?")[1]).get("v"), h: history.length }));
    ok(got.id === "a:series:tt0000002:1:3" && got.v === web(e3).v && got.h === hist,
      "Next on an episode: the next one, in the same kind of version (1080p WEB, not the addon's first, a 4K), taking its place (Back goes to the show)"
      + (got.id === "a:series:tt0000002:1:3" && got.v === web(e3).v && got.h === hist ? "" : " " + JSON.stringify({ ...got, want: web(e3).v, hist })));
    await page.waitForFunction(() => { const v = document.querySelector("#video"); return v && v.currentTime > 0.3 && v.duration > 1; }, null, { timeout: 30000 });
    await page.waitForFunction(() => document.querySelector("#stage-cover").hidden);
    const cov = await page.evaluate(() => window.__cov);
    ok(cov.some((c) => !c.hidden && /S1 E3/.test(c.title) && /addon/.test(c.step) && /\/api\/img/.test(c.img)) && cov.some((c) => !c.hidden && c.step === "Starting…"),
      "loading: the next episode's picture (blurred) and title, saying what's happening, not black; gone once it plays");
    await page.evaluate(() => { const v = document.querySelector("#video"); v.currentTime = v.duration - 0.05; v.play(); });   // its end, Autoplay on
    await page.waitForFunction(() => location.hash.startsWith("#/play/a%3Aseries%3Att0000002%3A2%3A1"), null, { timeout: 30000 });
    ok(await page.evaluate((v) => new URLSearchParams(location.hash.split("?")[1]).get("v") === v, web(f1).v),
      "an episode's end: the next one starts by itself, the next season's first, in the same kind of version");
    await page.waitForFunction(() => Player.current?.id === "a:series:tt0000002:2:1" && document.querySelector("#video").currentTime > 0.2, null, { timeout: 30000 });
    await page.evaluate(() => { store.set(ukey("autoplay"), false); document.querySelector("#video").pause(); Player.stop(); });   // (its short clip would end, and the next start, while the rest is checked)
    ok(await page.evaluate(async () => (await Titles.after({ id: "a:series:tt0000002:2:3", show: "tt0000002" })) === null
      && (await Titles.after({ id: "a:series:tt0000002:1:3", show: "tt0000002" }))?.item === "tt0000002:2:1"),
      "the episode after: across seasons; none after the last one out (next week's isn't, nor the specials)");
    const d = await vers("tt0000002:2:2");
    ok(await page.evaluate(async (v) => (await Titles.similar("series", "tt0000002:2:2")) === v, web(d).v), "an episode opened without picking: the version most like the last one's");
    ok(await page.evaluate(() => {   // the match: what plays here first, then the same release (binge group, group), resolution, HDR, sound...
      const like = { v: "x", binge: null, height: 2160, dv: true, hdr: true, codec: "h264", audio: "aac", filename: "Show.S01E01.2160p.WEB.DV.mp4-GRP", container: "mp4" };
      const vs = [{ v: "a", height: 1080, codec: "h264", audio: "opus", container: "mp4", filename: "Show.S01E02.1080p.WEB-GRP.mp4", name: "", lines: [] },
        { v: "b", height: 2160, dv: true, hdr: true, codec: "hevc", audio: "truehd", container: "mkv", filename: "Show.S01E02.2160p.DV.REMUX-OTHER.mkv", name: "", lines: [] },
        { v: "c", height: 2160, dv: true, hdr: true, codec: "h264", audio: "aac", container: "mp4", filename: "Show.S01E02.2160p.WEB.DV-GRP.mp4", name: "", lines: [] }];
      return Titles.best(vs, like).v === "c" && Titles.best(vs.slice(0, 2), like).v === "a" && Titles.best(vs, null).v === "a";
    }), "the version match: the most alike that plays here; one that may not play only when nothing else does; the addon's first with nothing to go on");
    ok(await page.evaluate(() => {   // (the owner's pick, 2026-11-06: automatic picks fit the device's measured speed)
      const vs = [{ v: "big", height: 2160, codec: "h264", audio: "aac", container: "mp4", fits: false, name: "", lines: [] },
        { v: "fit", height: 1080, codec: "h264", audio: "aac", container: "mp4", fits: true, name: "", lines: [] }];
      const like = { v: "x", height: 2160, codec: "h264", audio: "aac", container: "mp4" };
      return Titles.best(vs, null).v === "fit" && Titles.best(vs, like).v === "fit" && Titles.best([vs[0]], like).v === "big";
    }), "a version too big for this connection: one that fits comes first, picked by itself or like the last one; alone, it still plays");
    ok(await page.evaluate(() => {   // (0.2.324, the owner's short-copy check: one clearly shorter than its episode is never picked by itself)
      const vs = [{ v: "cut", height: 1080, codec: "h264", audio: "aac", container: "mp4", cut_short: { min: 19, of: 28, by: "copy" }, name: "", lines: [] },
        { v: "full", height: 720, codec: "h264", audio: "aac", container: "mp4", name: "", lines: [] }];
      const like = { v: "x", height: 1080, codec: "h264", audio: "aac", container: "mp4" };
      return Titles.best(vs, null).v === "full" && Titles.best(vs, like).v === "full";
    }), "a version cut short: the full one is picked, by itself or like the last one");
    await page.evaluate(() => store.set(ukey("autoplay"), true));
  }
  {   // a browser's Audio menu (the owner, 2026-11-05: "Make sure on a PC there is an option to change the audio language"): the
      // version's sound tracks; one the browser can't pick comes from the server as AAC, in step with the picture (WebSound)
    await page.goto(BASE + `/#/play/${encodeURIComponent("a:movie:tt0000047")}`);
    await page.waitForFunction(() => Player.current?.id === "a:movie:tt0000047" && WebSound.tracks?.length === 2, null, { timeout: 30000 });
    await page.waitForFunction(() => WebSound.active && /\/1\.(aac|opus)\?s=[^&]+&t=/.test(WebSound.el.src) && WebSound.el.currentTime > 0.3 && !WebSound.el.paused
      && document.querySelector("#video").muted && document.querySelector("#video").currentTime > 0.3, null, { timeout: 30000 });
    ok(await page.evaluate(() => WebSound.label) === "English", "a browser: a film whose file starts in Japanese starts in English (the profile's language), from the server");
    const apart = await page.evaluate(() => Math.abs(WebSound.el.currentTime + WebSound.base - document.querySelector("#video").currentTime));
    ok(apart < 0.6, `…in step with the picture (${apart.toFixed(2)} s apart)`);
    await page.evaluate(() => document.querySelector("#ctl-more").click());
    await page.click('#menu:not([hidden]) .menu-item:has-text("Audio: English")');
    await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Japanese")');
    const names = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
    ok(names.length === 2 && /^Japanese · Opus · 2\.0/.test(names[0]) && /^English · Opus · 2\.0/.test(names[1]),
      "the player's More → Audio: the version's sound tracks (" + names.join(" | ") + ")");
    await page.click('#menu:not([hidden]) .menu-item:has-text("Japanese")');
    await page.waitForFunction(() => !WebSound.active && !document.querySelector("#video").muted && !WebSound.el.getAttribute("src"));
    ok(await page.evaluate(() => Titles.picks(Player.current)?.audio) === "ja", "Audio → Japanese: the file's own sound again, remembered for this title");
    // ...the profile's on every device (the UI audit's Q14): a browser with nothing kept starts this title in Japanese too
    await waitFor(page, () => fetch("/api/tv/tracks").then((r) => r.json()).then((d) => Object.values(d.items).some((v) => v.audio === "ja")));
    const curPick = await page.evaluate(() => ({ id: Player.current.id, show: Player.current.show, type: Player.current.type }));
    const octx = await browser.newContext({ storageState: await ctx.storageState() });
    await octx.addInitScript(() => { try { for (const k of Object.keys(localStorage)) if (/:tracks:/.test(k)) localStorage.removeItem(k); } catch { /* none */ } });
    const other = await octx.newPage();
    await other.goto(BASE + "/#/");
    await other.waitForFunction((c) => typeof Titles !== "undefined" && Titles.picks(c)?.audio === "ja", curPick, { timeout: 15000 });
    ok(true, "…kept for the profile on the server: another device starts this title in Japanese too");
    await octx.close();
    await page.evaluate(() => WebSound.use(WebSound.tracks[1]));
    await page.waitForFunction(() => WebSound.active && WebSound.el.currentTime > 0.2, null, { timeout: 20000 });
    await page.evaluate(() => { document.querySelector("#video").currentTime = 9; });
    await page.waitForFunction(() => /&t=(8|9|10)\.\d+$/.test(WebSound.el.src) && WebSound.el.currentTime > 0.2 && !WebSound.el.paused, null, { timeout: 20000 });
    ok(true, "a seek: the sound comes from the new place");
    await page.click("#ctl-mute", { force: true });
    const mute = await page.evaluate(() => ({ el: WebSound.el.muted, video: document.querySelector("#video").muted }));
    await page.click("#ctl-mute", { force: true });
    ok(mute.el && mute.video && await page.evaluate(() => !WebSound.el.muted && document.querySelector("#video").muted), "Mute mutes the sound you hear (the server's), and unmutes it");
    {   // a phone's screen off during a film (the UI audit's Q15): its sound goes on alone, from the server, and the player
        // follows it; with the screen back on the picture carries on from where the sound got to (as YouTube's Sound only)
      const screen = (off) => page.evaluate((off) => {
        if (off) {
          window.__mm = window.matchMedia;
          window.matchMedia = (q) => (/pointer: coarse/.test(q) ? { matches: true, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} } : window.__mm(q));
          Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
          Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
        } else { window.matchMedia = window.__mm; delete document.hidden; delete document.visibilityState; }
        document.dispatchEvent(new Event("visibilitychange"));
      }, off);
      await screen(true);
      await page.waitForFunction(() => WebSound.away && Player.engine.audioOnly && document.querySelector("#video").paused && !WebSound.el.paused
        && WebSound.el.currentTime > 0.3 && /\/1\.(aac|opus)\?s=[^&]+&t=/.test(WebSound.el.src), null, { timeout: 20000 });
      ok(true, "a phone's screen off during a film: the picture stops and its sound (English, from the server) goes on alone");
      await page.evaluate(() => Player.engine.pause());
      ok(await page.evaluate(() => WebSound.el.paused && Player.engine.paused), "…Pause pauses the sound");
      await page.evaluate(() => { Player.engine.time = 4; Player.engine.play(); });
      await page.waitForFunction(() => /&t=4\.00$/.test(WebSound.el.src) && !WebSound.el.paused && WebSound.el.currentTime > 0.3, null, { timeout: 20000 });
      const at = await page.evaluate(() => Player.engine.time);
      ok(at > 4.2 && at < 7 && await page.evaluate(() => document.querySelector("#video").paused), `…a seek: the sound from there, the player's place is the sound's (${at.toFixed(1)} s)`);
      await screen(false);
      await page.waitForFunction(() => !WebSound.away && !Player.engine.audioOnly && WebSound.active && !document.querySelector("#video").paused
        && document.querySelector("#video").muted && !WebSound.el.paused && WebSound.el.currentTime > 0.2, null, { timeout: 20000 });
      const back = await page.evaluate(() => document.querySelector("#video").currentTime);
      ok(back >= at - 0.5 && back < 12, `…the screen back on: the picture carries on from where the sound got to (${back.toFixed(1)} s), with it again`);
      // the file's own sound (Japanese, which the browser plays itself): from the server too while away, the video's again after
      await page.evaluate(() => WebSound.use(WebSound.tracks[0], { remember: false }));
      await page.waitForFunction(() => !WebSound.active && !document.querySelector("#video").muted && !WebSound.el.getAttribute("src"));
      await screen(true);
      await page.waitForFunction(() => WebSound.away && /\/0\.(aac|opus)\?s=[^&]+&t=/.test(WebSound.el.src) && !WebSound.el.paused && WebSound.el.currentTime > 0.2, null, { timeout: 20000 });
      await screen(false);
      await page.waitForFunction(() => !WebSound.away && !WebSound.active && !WebSound.el.getAttribute("src") && !document.querySelector("#video").paused
        && !document.querySelector("#video").muted, null, { timeout: 20000 });
      ok(true, "…in the file's own sound: from the server while the screen is off, the video's own again after");
      await page.evaluate(() => WebSound.use(WebSound.tracks[1], { remember: false }));
      await page.waitForFunction(() => WebSound.active && WebSound.el.currentTime > 0.2, null, { timeout: 20000 });
      // its sound played on to its end with the screen off: what starts next carries on as sound too (the owner's pick,
      // 2026-11-07: Autoplay's next episode; here this film again, as the test show's episodes have no sound of their own)
      await screen(true);
      await page.waitForFunction(() => WebSound.away && !WebSound.el.paused && WebSound.el.currentTime > 0.2, null, { timeout: 20000 });
      await page.evaluate(() => WebSound.el.dispatchEvent(new Event("ended")));   // (its end, as the sound alone hears it)
      await page.evaluate(() => Player.openAddon(Player.current.id, null, { force: true }));
      const carried = await page.waitForFunction(() => WebSound.away && !WebSound.el.paused && WebSound.el.currentTime > 0.2 && document.querySelector("#video").paused,
        null, { timeout: 30000 }).then(() => true).catch(() => false);
      await screen(false);
      ok(carried, "a phone's screen off: the sound played on to its end, and what starts next (Autoplay's next episode) carries on as sound too");
      await page.waitForFunction(() => !WebSound.away, null, { timeout: 20000 });
    }
    {   // the corner player while you browse: back to the movie's own page, in the version playing, nothing loaded again (the
        // UI audit, 2026-11-06: it, the side menu's Playing and the app's corner video opened a YouTube page for a movie)
      const v0 = await page.evaluate(() => Player.version);
      await page.evaluate(() => { location.hash = "#/"; });
      await page.waitForFunction(() => !document.querySelector("#dock").hidden, null, { timeout: 10000 });
      const t0 = await page.evaluate(() => { window.__cur = Player.current; return document.querySelector("#video").currentTime; });
      await page.click("#dock-open");
      await page.waitForSelector("#stage-slot #stage", { timeout: 10000 });
      await sleep(400);
      ok(await page.evaluate(([v, t]) => location.hash === `#/play/${encodeURIComponent("a:movie:tt0000047")}?v=${encodeURIComponent(v)}`
        && Player.current === window.__cur && Player.version === v && document.querySelector("#video").currentTime >= t, [v0, t0]),
        "the corner player with a movie: its own page again, in the same version, carrying on (not a YouTube page)");
    }
    await page.evaluate(() => { document.querySelector("#video").pause(); Player.stop(); });
    await page.waitForFunction(() => !WebSound.active && !WebSound.el.getAttribute("src"), null, { timeout: 10000 });
    ok(true, "stopping: the server's sound stops with it");
    // what's really in it (probe.py): read on the server once it played; Versions… says so
    await waitFor(page, async () => !!(await (await fetch("/api/tv/addon/streams/movie/tt0000047")).json()).versions[0].probe, null, { timeout: 30000, polling: 500 });
    await page.goto(BASE + "/#/title/movie/tt0000047");
    await page.waitForSelector("#t-versions");
    await page.click("#t-versions");
    await page.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)");
    const inside = await page.$eval("#menu .menu-item .menu-sub", (e) => e.textContent);
    ok(/✓ Japanese 2\.0, English 2\.0/.test(inside), "Versions…: what's really in a version once it's been read: its sound tracks (" + inside.replace(/\n/g, " | ") + ")");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("#menu").hidden);
  }
  await page.goto(BASE + "/#/title/movie/tmdb:777");   // (listed by its TMDB id, as AIOStreams' catalogs do)
  await page.waitForSelector("#t-versions");
  await page.click("#t-versions");
  await page.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)");
  ok(/3 versions/.test(await page.textContent("#menu .t-sub")), "a movie listed by its TMDB id finds its versions (under its IMDb id)");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  await page.goto(BASE + "/#/title/movie/tt0000001");
  await page.waitForFunction(() => /Test Movie \(web\)/.test(document.querySelector(".t-info h1")?.textContent || "") && !document.querySelector("#view.busy"));
  ok(await page.$("#t-versions"), "a movie's page");
  await page.waitForSelector('#t-cast .person[href="#/person/501"]');
  ok(await page.$$eval("#t-cast .person", (x) => x.map((p) => p.innerText.replace(/\s+/g, " ").trim()).join("|")) === "T Test Director Director|Test Actor Hero|N No Photo Sidekick"
    && !(await page.$("#t-names")), "cast & crew: photos (a letter when there's none) and their parts, instead of the addon's names");
  ok(await page.$eval("#t-cast", (e) => !!e.closest(".t-info")), "cast & crew: under the description (the seasons and episodes right after)");
  // More like this (the owner's pick, 2026-11-04): TMDB's recommendations, then Trakt's related titles; See all: a page of them
  await page.waitForSelector('#t-similar .tcard[href="#/title/movie/tmdb%3A102"]');
  ok(await page.$$eval("#t-similar .tcard .v-title", (c) => c.map((x) => x.textContent).join("|")) === "Recommended Film|Fourth Film|Film 105",
    "a movie's page: More like this, from TMDB and Trakt (never itself)");
  // its collection (TMDB's), in release order, then the story's order where the titles give one (Episode I, II, III)
  await page.waitForSelector("#t-collection .tcard");
  const collNames = () => page.$$eval("#t-collection .tcard .v-title", (c) => c.map((x) => x.textContent.replace("Test Saga: ", "")).join("|"));
  ok(await collNames() === "Episode III|Episode II|Episode I" && /This one/.test(await page.textContent("#t-collection")),
    "a movie's collection: in release order, this one marked");
  await page.click('#t-coll-order [data-order="story"]');
  ok(await collNames() === "Episode I|Episode II|Episode III", "a movie's collection: Story order (where the titles give one)");
  await page.click('#t-coll-order [data-order="release"]');
  await page.click('#t-similar a[href^="#/movies/like/movie/tt0000001"]');
  await page.waitForFunction(() => /^More like Test Movie/.test(document.querySelector("#view h1")?.textContent || "") && document.querySelectorAll("#view .grid .tcard").length === 3);
  ok(await page.evaluate(() => document.querySelector(".side-nav a.active")?.dataset.nav === "watch"), "More like this: See all, a page of them (under Watch)");
  await page.goBack();
  await page.waitForFunction(() => /Test Movie \(web\)/.test(document.querySelector(".t-info h1")?.textContent || "") && !!document.querySelector("#t-cast .person"));
  ok(await page.evaluate(() => { const d = document.createElement("div"); d.innerHTML = tcard({ type: "title", kind: "series", id: "tt0000002", name: "Test Show", next: "S1 E3" });
    return d.querySelector(".ep-badge")?.textContent === "Next: S1 E3"; }), 'search: a show you\'re partway through says "Next: S1 E3" on its card');
  {   // a show's page on a TV: the cast under its description, and nothing pushes the page sideways (its left cut off)
    const cctx = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await page.context().storageState() });
    await cctx.addInitScript(FAKE);
    await cctx.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; });
    const cp = await cctx.newPage();
    await cp.goto(BASE + "/#/title/series/tt0000002");
    await cp.waitForSelector("#t-cast .person");
    await cp.waitForSelector("#t-similar .tcard");
    ok(await cp.evaluate(() => !!document.activeElement?.closest(".title-page .actions")),
      "TV: a show's page lands on its buttons (not More like this, under its episodes) " + await cp.evaluate(() => document.activeElement?.id || document.activeElement?.className));
    {   // Resume S2 E5 at the top, OK on an episode plays, hold OK for its versions (the UI audit's Q7)
      const top = await cp.evaluate(() => ({ id: document.activeElement?.id, text: document.querySelector("#t-play")?.textContent.trim(), tip: document.querySelector(".ep-tip")?.textContent }));
      ok(top.id === "t-play" && /^(Play|Resume) S\d+ E\d+$/.test(top.text) && /hold OK/.test(top.tip || ""),
        `TV: a show's page: ${top.text} at the top, the remote on it; a line says OK plays and hold OK is versions (${JSON.stringify(top)})`);
      await cp.evaluate(() => { window.__calls = []; Titles.play = (...a) => window.__calls.push("play " + a[1]); Titles.pick = (...a) => window.__calls.push("pick " + a[1]); });
      await cp.keyboard.press("Enter");
      await cp.waitForFunction(() => window.__calls.length === 1);
      const first = await cp.evaluate(() => document.querySelector(".episodes [data-ep]").dataset.ep);
      await cp.focus(".episodes [data-ep]");
      await cp.keyboard.press("Enter");
      await cp.waitForFunction(() => window.__calls.length === 2);
      await cp.keyboard.down("Enter"); await sleep(800); await cp.keyboard.up("Enter");
      await cp.waitForFunction(() => window.__calls.length === 3);
      const calls = await cp.evaluate(() => window.__calls);
      ok(/^play .+:\d+:\d+$/.test(calls[0]) && calls[1] === "play " + first && calls[2] === "pick " + first,
        "TV: OK on Resume plays that episode, OK on an episode plays it, hold OK opens its versions " + JSON.stringify(calls));
    }
    await cp.evaluate(() => { const p = [...document.querySelectorAll("#t-cast .person")].at(-1); p.focus(); p.scrollIntoView({ inline: "nearest", block: "center" }); });
    await sleep(300);
    ok(await cp.evaluate(() => document.body.dataset.layout === "tv" && document.querySelector("main").scrollLeft === 0
      && document.querySelector(".t-poster").getBoundingClientRect().left >= document.querySelector("main").getBoundingClientRect().left),
      "TV: a show's page never slides sideways (the poster and the cast's start stay in view)");
    await shot(cp, "tv-title-cast");
    await cctx.close();
  }
  {   // --- on a TV, nothing the remote can land on has its focus ring cut off (by a row that scrolls, or a box that clips)
    const fctx = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await page.context().storageState() });
    await fctx.addInitScript(FAKE);
    await fctx.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; });
    const fp = await fctx.newPage();
    fp.on("pageerror", (e) => console.log("PAGEERROR (TV page)", e.message));
    const audit = () => fp.evaluate(() => {
      const SEL = ["a[href]", "button:not([disabled])", "input:not([type=hidden])", "select", "summary", "[tabindex='0']"].map((x) => `#view ${x}`).join(", ");
      const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden" && !el.closest("[hidden]"); };
      const label = (n) => (n.getAttribute("aria-label") || n.textContent || n.id || n.className || n.tagName).trim().replace(/\s+/g, " ").slice(0, 36);
      const out = [];
      for (const el of [...document.querySelectorAll(SEL)].filter(vis).slice(0, 160)) {
        el.focus({ preventScroll: true });
        el.scrollIntoView({ block: "center", inline: "nearest" });
        const cs = getComputedStyle(el);
        let ring = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0 ? parseFloat(cs.outlineWidth) + Math.max(0, parseFloat(cs.outlineOffset) || 0) : 0;
        for (const m of (cs.boxShadow || "").matchAll(/(-?[\d.]+)px (-?[\d.]+)px (-?[\d.]+)px (-?[\d.]+)px/g)) {
          const [x, y, blur, spread] = m.slice(1).map(Number);
          if (!blur && spread > 0) ring = Math.max(ring, spread + Math.max(Math.abs(x), Math.abs(y)));
        }
        if (!ring) continue;
        const r = el.getBoundingClientRect(), box = { l: r.left - ring, r: r.right + ring, t: r.top - ring, b: r.bottom + ring };
        for (let p = el.parentElement; p && p !== document.documentElement; p = p.parentElement) {
          const ps = getComputedStyle(p);
          if (ps.overflowX === "visible" && ps.overflowY === "visible") continue;
          const q = p.getBoundingClientRect(), bl = parseFloat(ps.borderLeftWidth) || 0, bt = parseFloat(ps.borderTopWidth) || 0;
          const v = { l: q.left + bl, r: q.left + bl + p.clientWidth, t: q.top + bt, b: q.top + bt + p.clientHeight };
          if (!(r.left >= v.l - 0.5 && r.right <= v.r + 0.5 && r.top >= v.t - 0.5 && r.bottom <= v.b + 0.5)) break;   // (itself scrolled out of view: not the ring)
          const cut = [box.l < v.l - 0.5 && "left", box.r > v.r + 0.5 && "right", box.t < v.t - 0.5 && "top", box.b > v.b + 0.5 && "bottom"].filter(Boolean);
          if (cut.length) { out.push(`${label(el)} [${cut.join(",")} by ${(p.id ? "#" + p.id : "") || String(p.className).split(" ")[0] || p.tagName}]`); break; }
        }
      }
      document.activeElement?.blur?.();
      return out;
    });
    const pages = ["#/", "#/movies", "#/shows", "#/anime", "#/title/series/tt0000002", "#/title/movie/tt0000001", "#/movies/discover?type=movie",
      "#/movies/library", "#/library", "#/search?s=yt&q=cats", "#/account", "#/admin", "#/admin/stats", "#/anime/1001", "#/person/501", "#/stats"];
    const clipped = [];
    for (const h of pages) {
      await fp.goto(BASE + "/" + h);
      await fp.waitForSelector("#view a[href], #view button", { timeout: 20000 }).catch(() => {});
      await sleep(1500);
      if (/^#\/(movies|shows)$/.test(h)) await shot(fp, "tv-" + h.slice(2));   // (posters and their rating tags at 10 feet)
      const wide = await fp.evaluate(() => { const m = document.querySelector("main"); return m.scrollWidth > m.clientWidth + 1 ? `${m.scrollWidth} > ${m.clientWidth}` : ""; });
      if (wide) clipped.push(`${h}: the page is wider than the screen (${wide})`);
      for (const c of await audit()) clipped.push(`${h}: ${c}`);
    }
    if (clipped.length) console.log("CLIPPED\n" + clipped.join("\n"));
    ok(!clipped.length, `TV: no focus ring is cut off, on ${pages.length} pages (${clipped.length} cut)`);
    // opening an anime's (or a movie's) page: the remote lands on its buttons at the top, not on "More like this" under the episodes
    // (picked from its list, after the audit above went all over both pages: still their top)
    for (const [from, h] of [["#/anime", "#/anime/1001"], ["#/movies", "#/title/movie/tt0000001"]]) {
      await fp.goto(BASE + "/" + from);
      await fp.waitForSelector(`#view a[href="${h}"]`, { timeout: 30000 });
      await fp.click(`#view a[href="${h}"]`);
      await fp.waitForFunction((x) => location.hash === x && document.querySelector("#view .title-page .actions .btn"), h, { timeout: 20000 });
      await sleep(1200);
      const at = await fp.evaluate(() => ({ top: document.querySelector("#view").scrollTop, el: document.activeElement?.id || document.activeElement?.className || "",
        inTop: !!document.activeElement?.closest(".t-info") }));
      ok(at.inTop && at.top < 80, `TV: ${h} opens at the top, on its own buttons (${at.el}, scrolled ${Math.round(at.top)} px)`);
    }
    {   // Discover on a TV: one row of filter cards (what each is set to), the results right under them
      await fp.goto(BASE + "/#/movies/discover?type=movie");
      await fp.waitForSelector("#d-cards .d-card", { timeout: 20000 });
      await fp.waitForSelector("#d-grid .tcard", { timeout: 20000 });
      await sleep(800);
      const lay = await fp.evaluate(() => ({ cards: [...document.querySelectorAll("#d-cards .d-card")].map((c) => c.innerText.replace(/\s+/g, " ").trim()),
        panel: document.querySelector("#d-panel").hidden, first: document.querySelector("#d-grid .tcard").getBoundingClientRect().top, h: innerHeight,
        on: document.activeElement?.closest?.("#d-cards") ? document.activeElement.dataset.card : document.activeElement?.className }));
      ok(lay.panel && lay.cards.length >= 8 && lay.cards[0] === "Sort Popular" && lay.cards.includes("Genres Any") && lay.first < lay.h - 100 && lay.on === "d-sorts",
        `TV Discover: one row of filter cards, the results on the first screen (top at ${Math.round(lay.first)} of ${lay.h}), the remote on the first card: ${lay.cards.join(" | ")}`);
      const hash0 = await fp.evaluate(() => location.hash);
      await fp.click('#d-cards [data-card="d-genres"]');
      await fp.waitForSelector('#menu:not([hidden]) #d-pick [data-f="genre"]');
      const g = await fp.evaluate(() => { const b = document.querySelector('#d-pick [data-f="genre"]'); return { v: b.dataset.v, name: b.textContent.replace(/[✓✕]/g, "").trim(),
        focus: !!document.activeElement?.closest?.("#d-pick") }; });
      await fp.click(`#d-pick [data-f="genre"][data-v="${g.v}"]`);
      await fp.waitForFunction((v) => document.querySelector(`#d-pick [data-f="genre"][data-v="${v}"]`).classList.contains("active"), g.v);
      const mid = await fp.evaluate(() => ({ hash: location.hash, open: !document.querySelector("#menu").hidden }));
      ok(g.focus && mid.hash === hash0 && mid.open,
        "TV Discover: OK on a card: just that filter's choices, big (the remote on them); picking one keeps them open" + (g.focus && mid.hash === hash0 && mid.open ? "" : " " + JSON.stringify({ ...mid, hash0, focus: g.focus })));
      await fp.keyboard.press("Escape");   // Back
      await fp.waitForFunction((v) => document.querySelector("#menu").hidden && new URLSearchParams(location.hash.split("?")[1]).get("genres") === v, g.v);
      await sleep(900);   // (nothing goes back to the filters as they were)
      const after = await fp.evaluate(() => ({ v: document.querySelector('#d-cards [data-card="d-genres"] .d-card-v')?.textContent, on: document.activeElement?.dataset?.card,
        hash: location.hash }));
      ok(after.v === g.name && after.on === "d-genres" && after.hash.includes("genres="),
        `TV Discover: Back: the card says what's picked (${after.v}), the address keeps it, the remote back on the card`);
    }
    {   // moving fast on a big page, on a slow box (the CPU slowed 4×): each press handled quickly, and the page keeps up
      await fp.goto(BASE + "/#/search?s=yt&q=cats");
      await fp.waitForSelector("#results .vcard", { timeout: 20000 });
      await fp.evaluate(() => {   // (about 400 videos on the page, like a long Home)
        const first = document.querySelector("#results a.vcard"), g = first.closest(".grid"), cards = [...g.children];
        for (let i = 0; g.children.length < 400; i++) g.appendChild(cards[i % cards.length].cloneNode(true));
        first.focus();
        window.__mv = [];
        window.addEventListener("keydown", () => { window.__k0 = performance.now(); }, true);
        window.addEventListener("keydown", () => { window.__mv.push(performance.now() - window.__k0); });
      });
      const cdp = await fctx.newCDPSession(fp);
      await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });
      if (process.env.PERF_PROFILE) { await cdp.send("Profiler.enable"); await cdp.send("Profiler.setSamplingInterval", { interval: 100 }); await cdp.send("Profiler.start"); }
      const presses = async () => { for (let i = 0; i < 25; i++) { await fp.keyboard.down("ArrowDown"); await fp.keyboard.up("ArrowDown"); await sleep(35); } };   // (held: about 30 a second)
      const t0 = Date.now();
      await presses();
      if (process.env.PERF_PROFILE) {
        const { profile } = await cdp.send("Profiler.stop");
        const self = new Map(), byId = new Map(profile.nodes.map((n) => [n.id, n])), dt = profile.timeDeltas;
        profile.samples.forEach((id, i) => { const n = byId.get(id), k = `${n.callFrame.functionName || "(anon)"} ${n.callFrame.url.split("/").pop()}:${n.callFrame.lineNumber}`; self.set(k, (self.get(k) || 0) + (dt[i] || 0) / 1000); });
        console.log("PROFILE\n" + [...self].sort((x, y) => y[1] - x[1]).slice(0, 25).map(([k, v]) => `${v.toFixed(1)} ms  ${k}`).join("\n"));
      }
      const pressed = Date.now() - t0;
      // how long after the last press until the page stops moving, with the focused video on screen
      const settled = () => fp.evaluate(() => new Promise((res) => {
        const v = document.querySelector("#view"), t = performance.now(); let last = v.scrollTop, still = 0;
        const tick = () => {
          const r = document.activeElement.getBoundingClientRect(), on = r.top >= 0 && r.bottom <= innerHeight;
          if (v.scrollTop === last && on) still++; else still = 0;
          last = v.scrollTop;
          if (still >= 6 || performance.now() - t > 5000) res(performance.now() - t - 100); else setTimeout(tick, 16);
        };
        tick();
      }));
      let settle = await settled(), first = "";
      if (settle >= 300) {   // (a busy PC, not a slow page: 2 of 89 runs settled at 412 and 454 ms, the rest under 140. Once
        // more, 25 rows further down: a page that's really slow is slow both times)
        first = `, ${Math.max(0, settle).toFixed(0)} ms the first time`;
        await sleep(500); await presses(); settle = await settled();
      }
      await cdp.send("Emulation.setCPUThrottlingRate", { rate: 1 });
      const mv = (await fp.evaluate(() => window.__mv)).sort((x, y) => x - y);
      const med = mv[Math.floor(mv.length / 2)], worst = mv[mv.length - 1];
      console.log(`PERF: ${mv.length} presses in ${pressed} ms; per press median ${med.toFixed(1)} ms, worst ${worst.toFixed(1)} ms; the page settled ${Math.max(0, settle).toFixed(0)} ms after the last press${first}`);
      // (a glide per press trailed by 660 ms here; CI machines are slower: the press time is generous)
      ok(med < 40 && settle < 300, `TV: moving fast on a big page keeps up (each press ${med.toFixed(1)} ms, the page still ${Math.max(0, settle).toFixed(0)} ms after the last${first}, a slow box)`);
    }
    await fctx.close();
    if (process.env.FOCUS_ONLY) throw new Error("FOCUS_ONLY: stopping here");
  }
  await page.click('#t-cast .person[href="#/person/501"]');
  await page.waitForFunction(() => /Test Actor/.test(document.querySelector(".person-page h1")?.textContent || ""));
  ok(/Acting/.test(await page.textContent(".pp-info")) && /Born 1980-02-03/.test(await page.textContent(".pp-info")) && /made for testing/.test(await page.textContent("#pp-bio"))
    && await page.$$eval("#pp-grid .tcard", (c) => c.length) === 3, "a cast member's page: who they are, and what they're in");
  await page.click('#pp-kinds [data-k="series"]');
  ok(await page.$$eval("#pp-grid .tcard", (c) => c.map((x) => x.getAttribute("href")).join()) === "#/title/series/tmdb%3A301"
    && /as Detective/.test(await page.textContent("#pp-grid")), "a cast member's page: just their shows, saying their part");
  await shot(page, "person");
  await page.click('#pp-grid .tcard[href="#/title/series/tmdb%3A301"]');
  await page.waitForFunction(() => /Test Show/.test(document.querySelector(".t-info h1")?.textContent || ""));
  ok(true, "and a card opens that show");
  await page.goto(BASE + "/#/person?name=A.%20Actor");
  await page.waitForFunction(() => location.hash === "#/person/501" && /Test Actor/.test(document.querySelector(".person-page h1")?.textContent || ""));
  ok(true, "a cast member found by name (when TMDB doesn't know the title)");
  // search: one of the addon's searches didn't answer: it says so (with Try again), not "nothing found"
  await page.goto(BASE + "/#/movies/search?q=broken%20search");
  await page.waitForSelector("#m-rows .note [data-retry]", { timeout: 30000 });
  ok(/didn't answer in time/.test(await page.textContent("#m-rows")) && !/Nothing found/.test(await page.textContent("#m-rows")),
    "search: the addon didn't answer: it says so, with Try again");
  // nothing from your addon: where else it streams
  await page.goto(BASE + "/#/title/movie/tt0000044");
  await page.waitForSelector("#t-versions");
  await page.click("#t-versions");
  await page.waitForFunction(() => /Watch it on/.test(document.querySelector("#menu .t-sub")?.textContent || ""), null, { timeout: 30000 });
  ok((await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()))).join() === "Watch on Netflix,Watch on HIDIVE,Watch on Odd Service,Somewhere else? Search JustWatch",
    "versions: nothing from your addon: watch it on the services that have it");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  await page.goto(BASE + "/#/play/a%3Amovie%3Att0000044");
  await page.waitForSelector("#w-info .where a.btn", { timeout: 30000 });
  ok(/found nothing/.test(await page.textContent("#w-info")) && await page.$('#w-info .where a.btn[href="https://www.netflix.com/search?q=Nothing%20Film"]'),
    "playing it: nothing from your addon, so Watch on Netflix (a search there)…");
  ok(await page.evaluate(() => {   // YouTube is Encore: its "Watch on" searches here instead of opening YouTube's app
    const d = document.createElement("div");
    d.innerHTML = Where.row({ sites: [{ name: "YouTube", url: "https://www.youtube.com/results?search_query=Nothing%20Film" }, { name: "Netflix", url: "https://www.netflix.com/search?q=x" }] });
    const [yt, nf] = d.querySelectorAll("a");
    return yt.getAttribute("href") === "#/search?s=yt&q=Nothing%20Film" && !yt.target && nf.target === "_blank";
  }), "Watch on YouTube: a search in Encore (not YouTube's app); other services still open outside");
  await page.goto(BASE + "/#/title/movie/tt0000001");
  await page.waitForFunction(() => /Test Movie \(web\)/.test(document.querySelector(".t-info h1")?.textContent || "") && !document.querySelector("#view.busy"));
  await page.click("#t-versions");
  await page.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)");
  const vers = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.innerText));
  ok(vers.length === 3 && /4K/.test(vers[1]) && /plays in the Encore TV app/.test(vers[1]) && !/plays in the Encore TV app/.test(vers[0]),
    "versions: best first; the 4K MKV is marked for the app");
  ok(await page.evaluate(() => {   // VC-1 and MPEG-2 (old Blu-rays' REMUXes): never in a browser; in the app, by its decoders (1.0.198 on)
    const vc1 = { codec: "vc1", container: "mkv", audio: "ac3" }, avc = { codec: "h264", container: "mp4", audio: "aac" };
    const browser = !Titles.webOk(vc1) && !Titles.webOk({ codec: "mpeg2" }) && Titles.webOk(avc) && /VC-1/.test(Titles.whyNot(vc1) || "") && /VC-1/.test(Titles.tags(vc1));
    const app = (decoders, version) => { window.EncoreTVAndroid = { decoders: () => decoders, appVersion: () => version };
      try { return Titles.webOk(vc1); } finally { delete window.EncoreTVAndroid; } };
    return browser && !app("hevc:1080p60,h264:1080p60,ac3", "1.0.198") && app("hevc:1080p60,h264:1080p60,ac3,vc1", "1.0.198")
      && app("hevc:1080p60,h264:1080p60,ac3", "1.0.197");   // (an older app doesn't say: as before)
  }), "a VC-1 version: never picked in a browser, nor in an app whose device has no VC-1 decoder");
  ok(await page.evaluate(() => {   // (0.2.332) nothing picked yet: this device's best, not the addon's first (VC-1; Dolby Vision only in a
    // browser that doesn't decode it, the owner's d3); a Dolby Vision version with HDR10 under it is fine
    const vc1 = { v: "a", codec: "vc1", container: "mkv" }, avc = { v: "b", codec: "h264", container: "mp4" };
    const dv = { v: "c", codec: "h264", container: "mp4", dv: true }, dvHdr = { ...dv, v: "d", hdr: true };
    return Titles.best([vc1, avc], null)?.v === "b" && Titles.best([dv, avc], null)?.v === "b" && Titles.best([dvHdr, avc], null)?.v === "d"
      && /Dolby Vision only/.test(Titles.whyNot(dv) || "") && Titles.whyNot(dvHdr) === null;
  }), "nothing picked: a browser plays a version it shows right first, not VC-1 or Dolby Vision only");
  ok(/^\u{1F680}FHD\n\u{1F3AC} Test Movie \(2021\)\n\u{1F3A5} WEB-DL \u{1F39E}\uFE0F AVC\n\u{1F4E6} 1\.2 GB\n\u26A1Ready \(RD\) \u{1F50D}Torrentio$/u.test(vers[0].trim()),
    "versions as the addon formats them (AIOStreams' name and lines)");
  await shot(page, "addon-versions");
  // chips at the top: resolution, HDR, source, size; remembered on this device
  ok(await page.$$eval("#vf [data-vf=res]", (b) => b.map((x) => x.textContent.replace(/\s+/g, " ").trim()).join()) === "4K 1,1080p 1,720p 1"
    && await page.$('#vf [data-vf=hdr][data-vv=dv]') && await page.$('#vf [data-vf=src][data-vv=web]') && await page.$('#vf [data-vf=size][data-vv=l]'),
    "versions: chips for resolution, HDR, source and size, with how many each");
  ok(await page.$eval("#menu .menu-head", (h) => getComputedStyle(h).position) !== "sticky", "versions: the chips scroll away with the list (nothing shows behind them)");
  await page.click('#vf [data-vf=res][data-vv="4k"]');
  ok(await page.$$eval("#menu .menu-item", (b) => b.length) === 1 && /1 of 3 versions/.test(await page.textContent("#menu .t-sub"))
    && await page.evaluate(() => document.activeElement?.dataset.vv === "4k"), "versions: 4K only (the remote stays on the chip)");
  ok(await page.$$eval("#vf [data-vf=size] .vf-n", (n) => n.reduce((a, x) => a + Number(x.textContent), 0)) === 1
    && await page.$$eval("#vf [data-vf=res]", (b) => b.map((x) => x.textContent.replace(/\s+/g, " ").trim()).join()) === "4K 1,1080p 1,720p 1",
    "versions: the other rows' numbers count what the 4K chip leaves (its own row's don't change)");
  await page.click('#vf [data-vf=res][data-vv="1080"]');
  ok(await page.$$eval("#menu .menu-item", (b) => b.length) === 2, "versions: two in a row: either of them");
  await page.click('#vf [data-vf=size][data-vv="s"]');
  ok(await page.$$eval("#menu .menu-item", (b) => b.length) === 1 && /FHD/.test(await page.textContent("#menu .menu-item")), "versions: rows together: all of them");
  await page.click('#vf [data-vf=res][data-vv="1080"]');
  ok(await page.$$eval("#menu .menu-item", (b) => b.length) === 3 && /none match/.test(await page.textContent("#menu .t-sub")), "versions: nothing matches: it says so, and lists them all");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  await page.click("#t-versions");
  await page.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy) #vf");
  ok(await page.$eval('#vf [data-vf=res][data-vv="4k"]', (b) => b.classList.contains("active")), "versions: the chips are remembered");
  await page.click('#vf [data-vf=clear]');
  ok(await page.$$eval("#menu .menu-item", (b) => b.length) === 3 && !(await page.$("#vf .chip.active")), "versions: Clear");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  await page.click("#t-versions");
  await page.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)");
  await page.keyboard.press("Enter");   // the first one (focused), like OK on a remote
  await page.waitForFunction(() => location.hash.startsWith("#/play/a%3Amovie%3Att0000001"));
  await page.waitForFunction(() => { const v = document.querySelector("#video"); return v && v.currentTime > 0.5; }, null, { timeout: 20000 });
  ok(/\/api\/tv\/addon\/media\//.test(await page.$eval("#video", (v) => v.currentSrc)), "it plays, through the server");
  await page.waitForSelector("#w-versions", { timeout: 10000 }).catch(() => {});
  ok(/Test Movie/.test(await page.textContent("#w-info")) && await page.$("#w-versions"), "the playing page: what it is, and the other versions " + (await page.textContent("#w-info")).slice(0, 200));
  await page.waitForFunction(() => document.querySelectorAll("#video track[data-addon]").length === 3);
  ok(await page.evaluate(() => [...document.querySelectorAll("#video track[data-addon]")].map((t) => `${t.label}:${t.track.mode}`).join()) === "English:disabled,Spanish:disabled,French:disabled",
    "subtitles: the version's and the addon's, off to start (a browser can't tell the sound's language)");
  await page.hover("#stage video"); await page.click("#ctl-more");
  await page.waitForSelector("#menu:not([hidden]) .menu-item");
  const mo = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
  ok(mo.includes("Other versions…") && mo.includes("Subtitles") && !mo.some((x) => /Comments|Like|Watch later|Up next|channel|playlist/i.test(x)),
    "the player's options: versions and subtitles, nothing of YouTube's (" + mo.join(", ") + ")");
  await page.click('#menu .menu-item:has-text("Subtitles")');
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Spanish")');
  await page.click('#menu .menu-item:has-text("Spanish")');
  await page.waitForFunction(() => document.querySelectorAll("#video track[data-addon]")[1].track.mode === "showing");
  {
    const st = await page.evaluate(() => ({ p: Titles.picks(Player.current), id: Player.current?.id, gear: !document.querySelector("#ctl-settings").hidden }));
    ok(st.p.text === "es" && !st.gear, "Subtitles: Spanish on, remembered for this movie" + (st.p.text === "es" && !st.gear ? "" : " " + JSON.stringify(st)));
  }
  // Subtitle timing: + twice is half a second earlier, every cue moved, remembered for this version; As it is puts it back
  await page.waitForFunction(() => document.querySelectorAll("#video track[data-addon]")[1].track.cues?.length > 0, null, { timeout: 10000 });
  {
    const before = await page.evaluate(() => document.querySelectorAll("#video track[data-addon]")[1].track.cues[0].startTime);
    await page.evaluate(() => AddonSubs.timing());
    await page.waitForSelector('#menu:not([hidden]) [data-ts="1"]');
    await page.click('#menu [data-ts="1"]'); await page.click('#menu [data-ts="1"]');
    const after = await page.evaluate(() => ({ t: document.querySelectorAll("#video track[data-addon]")[1].track.cues[0].startTime, label: document.querySelector("#ts-v").textContent,
      kept: SubShift.get(Player.castable().version) }));
    ok(Math.abs(before - after.t - 0.5) < 0.01 && after.label === "0.5 s earlier" && after.kept === 500, "Subtitle timing: half a second earlier, remembered for this version " + JSON.stringify({ before, ...after }));
    await page.click('#menu .menu-item:has-text("As it is")');
    await page.waitForFunction(() => document.querySelector("#menu").hidden);
    ok(await page.evaluate((b) => Math.abs(document.querySelectorAll("#video track[data-addon]")[1].track.cues[0].startTime - b) < 0.01 && SubShift.get(Player.castable().version) === 0, before),
      "Subtitle timing: As it is puts it back");
  }
  await page.hover("#stage video"); await page.click("#ctl-aspect");
  await page.waitForSelector("#menu:not([hidden]) .menu-item");
  ok(/how the picture fits/.test(await page.textContent("#menu")) && (await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.innerText))).every((t) => t.split("\n").length > 1),
    "Picture size: a list, each size saying what it does");
  await page.click('#menu .menu-item:has-text("Fill screen")');
  ok(await page.evaluate(() => getComputedStyle(document.querySelector("#video")).objectFit) === "cover", "Picture size: Fill screen (crops the edges)");
  await page.hover("#stage video"); await page.click("#ctl-aspect");
  await page.click('#menu .menu-item:has-text("Remove black bars")');
  const zoom = await page.evaluate(() => document.querySelector("#video").style.transform);
  ok(/^scale\(1\.3\d*\)$/.test(zoom) && await page.evaluate(() => Titles.picks(Player.current).picture === "bars"),
    "Remove black bars: a 16:9 file zoomed so a 2.39:1 film inside it fills the screen (" + zoom + "), remembered for this movie");
  {   // Sound: a list saying what each does; Clear dialogue sets the Web Audio chain; Custom by steps; per movie, YouTube apart
    await page.hover("#stage video"); await page.click("#ctl-fx");
    await page.waitForSelector("#menu:not([hidden]) .menu-item");
    const items = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.innerText.split("\n")));
    ok(items.map((x) => x[0]).join() === "Off,Even volume,Clear dialogue,Night,Custom" && items.every((x) => x.length > 1) && /for this movie/.test(await page.textContent("#menu")),
      "Sound: a list, each saying what it does (for this movie)");
    await page.click('#menu .menu-item:has-text("Clear dialogue")');
    await page.waitForFunction(() => { const d = WebFx.debug(); return d.routed && d.ctx === "running" && Math.abs(d.centre - 6) < 0.3 && Math.abs(d.peak - 4) < 0.2 && d.hpf > 85; }, null, { timeout: 5000 });
    ok(await page.evaluate(() => Titles.picks(Player.current).sound?.mode === "dialogue" && document.querySelector("#ctl-fx").classList.contains("on")),
      "Clear dialogue: the centre channel +6 dB, the voice range +4 dB, less rumble (Web Audio), remembered for this movie");
    await page.click("#ctl-fx");
    await page.click('#menu .menu-item:has-text("Custom")');
    await page.waitForSelector('#fx-custom [data-fx="voice"][data-by="1"]');
    await page.click('#fx-custom [data-fx="voice"][data-by="1"]'); await page.click('#fx-custom [data-fx="voice"][data-by="1"]');
    await page.click('#fx-custom [data-fx="bass"][data-by="-1"]'); await page.click('#fx-custom [data-fx="even"][data-by="1"]');
    await page.waitForFunction(() => Math.abs(WebFx.debug().peak - 2) < 0.2 && WebFx.debug().agc, null, { timeout: 5000 });
    ok(/\+2 dB/.test(await page.textContent('#fx-custom [data-fxv="voice"]')) && /A little/.test(await page.textContent('#fx-custom [data-fxv="even"]')),
      "Custom: − and + for voices, bass, treble and evening out, heard at once");
    await page.click('#menu .menu-item:has-text("Done")');
    ok(await page.evaluate(() => JSON.stringify(Titles.picks(Player.current).sound) === JSON.stringify({ mode: "custom", voice: 2, bass: -1, treble: 0, even: "little" })),
      "Custom: kept for this movie");
    ok(await page.evaluate(() => { Sound.remember({ type: "video", id: "vvvvvvvvvv1" }, { mode: "even" });
      return Sound.forItem({ type: "video", id: "zzzzzzzzzz9" }).mode === "even" && Sound.forItem(Player.current).mode === "custom"; }),
      "Sound: YouTube videos have one of their own, apart from this movie's");
    await page.click("#ctl-fx");
    await page.click('#menu .menu-item:has-text("Off")');
    await page.waitForFunction(() => !WebFx.debug().on && !WebFx.debug().agc);
    ok(true, "Sound off: the chain is bypassed");
    await page.evaluate(() => store.set(ukey("sound:yt"), null));
  }
  await page.evaluate(() => { document.querySelector("#video").pause(); Player.stop(); });   // (its own few seconds aren't kept)
  await sleep(500);
  await page.evaluate(() => fetch("/api/tv/positions", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ video: { id: "a:movie:tt0000001", name: "Test Movie (web)", duration: 6000 }, pos: 1500, dur: 6000 }) }));   // (stopped part-way: the clip is too short to)
  await page.goto(BASE + "/#/movies");
  await page.waitForSelector('#m-rows a.vcard[href="#/play/a%3Amovie%3Att0000001"]');
  ok(true, "Continue watching: the movie, where you stopped");
  await page.focus('#m-rows a.vcard[href="#/play/a%3Amovie%3Att0000001"]');
  await page.keyboard.press("Enter");   // OK on it: what to do
  await page.waitForSelector("#menu:not([hidden]) .menu-item");
  const cw = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
  ok(/^Resume from 25:00/.test(cw[0]) && /^Go to Test Movie/.test(cw[1]) && cw[2] === "Other versions…" && cw[3] === "Remove from Continue watching" && cw.length === 4,
    "Continue watching on a computer: a click asks: resume, its page, other versions, or Remove (nothing to hold) (" + cw.join(", ") + ")");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  await page.click('#m-rows a.vcard[href="#/play/a%3Amovie%3Att0000001"]', { button: "right" });   // (holding it: a long-press, or OK held on the remote)
  await page.waitForSelector("#menu:not([hidden]) .menu-item");
  const held = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
  ok(held.length === 4 && /^Resume from 25:00/.test(held[0]) && held[3] === "Remove from Continue watching",
    "Continue watching: holding it: the same, and Remove from Continue watching");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  await page.click('#m-rows a.vcard[href="#/play/a%3Amovie%3Att0000001"]');
  await page.waitForSelector("#menu:not([hidden]) .menu-item");
  await page.click("#menu .menu-item:nth-of-type(2)");
  await page.waitForFunction(() => location.hash === "#/title/movie/tt0000001" && /Test Movie/.test(document.querySelector(".t-info h1")?.textContent || ""));
  ok(true, "Continue watching: Go to its page");
  // Home's Spotlight: a big banner for what you're watching (its backdrop, name, what it is), Resume and More info
  await page.goto(BASE + "/#/");
  await page.waitForSelector("#home-more .spotlight .sp-text .btn.accent");
  const spAt = await page.evaluate(() => [...document.querySelectorAll(".sp-dot")].findIndex((d) => /Test Movie/.test(d.getAttribute("aria-label"))));
  if (spAt > 0) await page.click(`.sp-dot[data-sp="${spAt}"]`);
  await page.waitForFunction(() => /Test Movie/.test(document.querySelector(".spotlight .sp-text")?.textContent || "") || document.querySelector(".spotlight .sp-logo")?.alt?.includes("Test Movie"));
  const spot = await page.evaluate(() => ({ play: document.querySelector(".spotlight .btn.accent").getAttribute("href"), label: document.querySelector(".spotlight .btn.accent").textContent.trim(),
    more: document.querySelector(".spotlight .sp-text .btn:not(.accent)").getAttribute("href"), art: document.querySelector(".spotlight .sp-art").style.backgroundImage,
    meta: document.querySelector(".spotlight .sp-meta").textContent, about: document.querySelector(".spotlight .sp-about")?.textContent || "" }));
  ok(spot.play === "#/play/a%3Amovie%3Att0000001" && spot.label === "Resume" && spot.more === "#/title/movie/tt0000001" && /b\.jpg/.test(spot.art) && /left/.test(spot.meta) && /testing/.test(spot.about),
    "Home: the Spotlight banner: backdrop, time left, description, Resume and More info (" + JSON.stringify(spot) + ")");
  // a logo that won't load (the owner's anime, 2026-11-05: an empty box): the name instead (here a site the server won't fetch from)
  await page.evaluate(() => document.querySelector(".spotlight .sp-text").insertAdjacentHTML("afterbegin",
    '<img class="sp-logo" id="sp-bad" src="/api/img?u=https%3A%2F%2Fnot-allowed.example%2Flogo.png&s=544" data-name="Logo Test">'));
  await page.waitForFunction(() => !document.querySelector("#sp-bad") && [...document.querySelectorAll(".spotlight .sp-name")].some((h) => h.textContent === "Logo Test"), null, { timeout: 15000 });
  ok(true, "Spotlight: a logo that won't load gives way to the title's name, not an empty box");
  ok(/b\.jpg.*, url\(.*p1\.jpg/.test(spot.art), "Spotlight: the backdrop has the poster under it, for when it won't load");
  // swiping it (a phone): sideways, the next one or the one before; up and down is the page's; the tap that ends a swipe
  // doesn't press Play (the owner, 2026-11-04: "I expect I could swipe them")
  const spN = await page.$$eval(".sp-dot", (d) => d.length);
  ok(spN >= 2, `Spotlight: more than one to swipe through (${spN})`);
  const swipeSp = (dx, dy, tap) => page.evaluate(([dx, dy, tap]) => {
    const b = document.querySelector(".spotlight"), r = b.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
    const ev = (type, px, py) => b.querySelector(".sp-text").dispatchEvent(new PointerEvent(type, { pointerId: 7, pointerType: "touch", clientX: px, clientY: py, bubbles: true }));
    ev("pointerdown", x, y);
    for (let k = 1; k <= 5; k++) ev("pointermove", x + dx * k / 5, y + dy * k / 5);
    ev("pointerup", x + dx, y + dy);
    if (tap) b.querySelector(".btn.accent").click();
    return { at: +document.querySelector('.sp-dot[aria-pressed="true"]').dataset.sp, hash: location.hash };
  }, [dx, dy, tap]);
  const sp0 = await page.evaluate(() => +document.querySelector('.sp-dot[aria-pressed="true"]').dataset.sp);
  const sw1 = await swipeSp(-300, 0, true), sw2 = await swipeSp(300, 0, false), sw3 = await swipeSp(20, 200, false);
  ok(sw1.at === (sp0 + 1) % spN && sw1.hash === "#/" && sw2.at === sp0 && sw3.at === sp0,
    `Spotlight: swipe left for the next, right for the one before, not up and down; the swipe doesn't press Play (${JSON.stringify([sp0, sw1, sw2, sw3])})`);
  {   // a computer (the owner's picks, 2026-11-05): menus pop up by what you clicked, Versions… is a wide window with a
      // version's extras beside it, a click on Continue watching or an episode plays it, a card shows its ⋮ when pointed at
    const dctx = await browser.newContext({ viewport: { width: 1280, height: 860 }, storageState: await ctx.storageState() });
    await dctx.addInitScript(() => { try { localStorage.setItem("tv.desk", JSON.stringify("on")); } catch { /* no storage */ } });
    const d = await dctx.newPage();
    d.on("pageerror", (e) => problems.push("computer page error: " + e.message));
    const near = (a, b) => Math.abs(a - b) < 4;
    await d.goto(BASE + "/#/movies");
    const cw = '#m-rows a.vcard[href="#/play/a%3Amovie%3Att0000001"]';
    await d.waitForSelector(cw, { timeout: 30000 });
    ok(await d.evaluate(() => Desk.on && document.body.classList.contains("desk")), "a computer: menus and clicks as on a computer");
    await d.hover(cw);
    await d.waitForSelector(".card-more:not([hidden])", { timeout: 5000 });
    await d.evaluate(() => HoverCard.hide());   // (the bigger card comes after a second: not these checks', below)
    const mb = await d.evaluate(() => document.querySelector(".card-more").getBoundingClientRect().toJSON());
    await d.click(".card-more");
    await d.waitForSelector("#menu.pop:not([hidden]) .menu-item");
    const pm = await d.evaluate(() => ({ r: document.querySelector("#menu").getBoundingClientRect().toJSON(), clear: document.querySelector("#sheet-backdrop").classList.contains("clear"),
      items: [...document.querySelectorAll("#menu .menu-item")].map((b) => b.textContent.trim()) }));
    ok(pm.clear && pm.items.includes("Remove from Continue watching") && (near(pm.r.left, mb.right) || near(pm.r.right, mb.right)) && (near(pm.r.top, mb.bottom + 2) || near(pm.r.bottom, mb.bottom + 2)),
      "a computer: pointing at a Continue watching card shows its ⋮; that opens its menu as a pop-up by it, the page not dimmed (" + JSON.stringify({ mb, r: pm.r }) + ")");
    await d.keyboard.press("Escape");
    await d.waitForFunction(() => document.querySelector("#menu").hidden);
    const cr = await d.evaluate((sel) => document.querySelector(sel).getBoundingClientRect().toJSON(), cw);
    const px = Math.round(cr.left + 30), py = Math.round(cr.top + 30);
    await d.mouse.click(px, py, { button: "right" });
    await d.waitForSelector("#menu.pop:not([hidden]) .menu-item");
    const rr = await d.evaluate(() => document.querySelector("#menu").getBoundingClientRect().toJSON());
    ok((near(rr.left, px) || near(rr.right, px)) && (near(rr.top, py) || near(rr.bottom, py)), "a computer: right-click: the menu pops up at the pointer (" + JSON.stringify([px, py, rr]) + ")");
    await d.mouse.click(5, 5);   // (a click away closes it)
    await d.waitForFunction(() => document.querySelector("#menu").hidden);
    ok(true, "a computer: a click away closes a pop-up");
    // (what would play is noted, not played: the page's checks after these count on where the movie stopped)
    await d.evaluate(() => { window.__played = []; Titles.play = (...a) => { window.__played.push(a.slice(0, 2).join(" ")); }; });
    await d.click(cw);
    await d.waitForFunction(() => window.__played.length === 1, null, { timeout: 15000 });
    ok(await d.evaluate(() => window.__played[0] === "movie tt0000001" && document.querySelector("#menu").hidden), "a computer: a click on Continue watching plays it at once (no menu)");
    // a bigger card after pointing at one for a second (its picture, its name, what it is); off it, it goes; a click opens it
    await d.mouse.move(5, 5);
    const thref = await d.evaluate(() => { const a = [...document.querySelectorAll("#view a.tcard[data-fp]")].find((x) => { const r = x.getBoundingClientRect(); return r.left > 0 && r.right < innerWidth; });
      if (!a) return null; a.scrollIntoView({ block: "center" }); a.dataset.hc = "1"; return a.getAttribute("href"); });
    await sleep(300);
    const tcard = '#view a.tcard[data-hc="1"]';
    await d.hover(tcard);
    await sleep(400);
    const early = await d.evaluate(() => document.querySelector(".hover-card")?.hidden !== false);
    await d.waitForSelector(".hover-card:not([hidden])", { timeout: 5000 });
    const hc = await d.evaluate((sel) => { const h = document.querySelector(".hover-card"), a = document.querySelector(sel), hr = h.getBoundingClientRect(), ar = a.getBoundingClientRect();
      return { title: h.querySelector(".hc-title").textContent, meta: h.querySelector(".hc-meta").textContent, name: a.querySelector(".v-title").textContent, w: Math.round(hr.width), cw: Math.round(ar.width),
        over: hr.left < ar.right && hr.right > ar.left && hr.top < ar.bottom && hr.bottom > ar.top }; }, tcard);
    ok(thref && early && hc.title === hc.name && /Movie|Show/.test(hc.meta) && hc.w > hc.cw && hc.over,
      "a computer: pointing at a card for a second brings up a bigger one over it: its name and what it is (" + JSON.stringify(hc) + ")");
    await d.mouse.move(5, 5);
    await d.waitForFunction(() => document.querySelector(".hover-card").hidden, null, { timeout: 5000 });
    ok(true, "a computer: the bigger card goes when the pointer moves off it");
    await d.hover(tcard);
    await d.waitForSelector(".hover-card:not([hidden])", { timeout: 5000 });
    await d.click(".hover-card");
    await d.waitForFunction((h) => location.hash === h, thref, { timeout: 10000 });
    ok(await d.evaluate(() => document.querySelector(".hover-card").hidden), "a computer: a click on the bigger card opens it (" + thref + ")");
    await d.goto(BASE + "/#/watch/vvvvvvvvvv1");
    await d.waitForFunction(() => Player.current?.id === "vvvvvvvvvv1" && document.querySelector("#video").currentTime > 0.3, null, { timeout: 30000 });
    await d.mouse.move(640, 300);
    await d.click("#ctl-more", { timeout: 10000 });
    await d.waitForSelector("#menu.pop:not([hidden]) .menu-item");
    const om = await d.evaluate(() => ({ m: document.querySelector("#menu").getBoundingClientRect().toJSON(), b: document.querySelector("#ctl-more").getBoundingClientRect().toJSON(),
      stats: [...document.querySelectorAll("#menu .menu-item")].some((x) => x.textContent.trim() === "Stats") }));
    ok(om.m.bottom <= om.b.top && om.stats, "a computer: the player's More: a pop-up above the button, over the video (" + JSON.stringify(om) + ")");
    await d.keyboard.press("Escape");
    await d.waitForFunction(() => document.querySelector("#menu").hidden);
    // the keyboard, as YouTube's: ↑ ↓ the volume, C the captions, > < the speed, ? the keys
    const v0 = await d.evaluate(() => document.querySelector("#video").volume);
    await d.keyboard.press("ArrowDown");
    const k1 = await d.evaluate(() => ({ v: document.querySelector("#video").volume, b: document.querySelector(".ctl-bezel").textContent, shown: !document.querySelector(".ctl-bezel").hidden }));
    await d.keyboard.press("ArrowUp");
    const v2 = await d.evaluate(() => document.querySelector("#video").volume), vdown = Math.round((v0 - 0.05) * 20) / 20;
    ok(Math.abs(k1.v - vdown) < 0.001 && k1.shown && k1.b === `Volume ${Math.round(vdown * 100)}%` && Math.abs(v2 - Math.round(v0 * 20) / 20) < 0.001,
      "keys: ↓ and ↑ turn the volume down and up, saying how loud over the picture (" + JSON.stringify({ v0, k1, v2 }) + ")");
    const ccOn = () => d.evaluate(() => Player.engine.captions().some((c) => c.active));
    const cc0 = await ccOn();
    await d.keyboard.press("c");
    await d.waitForFunction((was) => Player.engine.captions().some((c) => c.active) !== was, cc0, { timeout: 5000 });
    const cb = await d.evaluate(() => document.querySelector(".ctl-bezel").textContent);
    await d.keyboard.press("c");
    await d.waitForFunction((was) => Player.engine.captions().some((c) => c.active) === was, cc0, { timeout: 5000 });
    ok(cb === (cc0 ? "Captions off" : "Captions: English"), "keys: C turns the captions on (English, the language before) and off again (" + cb + ")");
    const r0 = await d.evaluate(() => document.querySelector("#video").playbackRate);
    await d.keyboard.press(">");
    const sp1 = await d.evaluate(() => ({ r: document.querySelector("#video").playbackRate, b: document.querySelector(".ctl-bezel").textContent }));
    await d.keyboard.press("<");
    const sp2 = await d.evaluate(() => document.querySelector("#video").playbackRate);
    ok(sp1.r > r0 && sp1.b === `Speed: ${sp1.r}×` && sp2 === r0, "keys: > a step faster, < back (" + JSON.stringify({ r0, sp1, sp2 }) + ")");
    await d.keyboard.press("?");
    await d.waitForSelector("#menu:not([hidden]) .menu-keys", { timeout: 5000 });
    const keys = await d.$$eval("#menu .menu-keys kbd", (k) => k.map((x) => x.textContent));
    ok(["Space or K", "↑ / ↓", "C", "< / >", "?"].every((k) => keys.includes(k)), "keys: ? lists them (" + keys.join(", ") + ")");
    await d.keyboard.press("Escape");
    await d.waitForFunction(() => document.querySelector("#menu").hidden);
    await d.evaluate(() => { document.querySelector("#video").pause(); Player.stop(); });
    // Versions…: wide, its chips on the left; a version's ⋮: its extras beside it, the window staying
    await d.evaluate(() => Titles.pick("series", "kitsu:9:1", { title: "Format Anime", name: "Format Anime" }));
    const row4k = '#menu.wide:not([hidden]) .menu-row:has(.menu-item[data-hold]:has-text("4K UHD"))';
    await d.waitForSelector(row4k, { timeout: 20000 });
    const wv = await d.evaluate(() => { const m = document.querySelector("#menu"), h = m.querySelector(".menu-head").getBoundingClientRect(), l = m.querySelector(".menu-list").getBoundingClientRect();
      return { w: Math.round(m.getBoundingClientRect().width), side: h.right <= l.left + 1, chips: !!m.querySelector(".menu-head .vf"), oneLine: !/\n/.test(m.querySelector(".menu-item[data-hold] .menu-sub")?.textContent || "\n") }; });
    ok(wv.w > 900 && wv.side && wv.chips && wv.oneLine, "a computer: Versions… is a wide window: the chips on the left, the versions on the right, each on a line or two (" + JSON.stringify(wv) + ")");
    await d.click(`${row4k} .menu-more`);
    await d.waitForSelector("#menu-sub:not([hidden]) .menu-item", { timeout: 10000 });
    const sb = await d.evaluate(() => ({ wide: !document.querySelector("#menu").hidden, items: [...document.querySelectorAll("#menu-sub .menu-item")].map((b) => b.textContent.trim()) }));
    ok(sb.wide && sb.items.some((t) => /English/.test(t)) && sb.items.includes("Play this version"),
      "a computer: a version's ⋮: its extras in a pop-up beside it, Versions… still open (" + sb.items.join(", ") + ")");
    await d.keyboard.press("Escape");
    await d.waitForFunction(() => document.querySelector("#menu-sub").hidden && !document.querySelector("#menu").hidden);
    ok(true, "a computer: Esc closes the extras first, Versions… stays");
    await d.click(`${row4k} .menu-item[data-hold]`, { button: "right" });
    await d.waitForSelector("#menu-sub:not([hidden]) .menu-item", { timeout: 10000 });
    await d.click('#menu-sub:not([hidden]) .menu-item:has-text("Pick which version")');
    await d.waitForSelector('#menu.wide:not([hidden]) .menu-item:has-text("1080p · BluRay remux")', { timeout: 15000 });
    ok(await d.evaluate(() => document.querySelector("#menu-sub").hidden), "a computer: right-click a version: its extras; Pick which version's English then opens in the wide window");
    await d.keyboard.press("Escape");
    await d.waitForSelector(row4k, { timeout: 20000 });
    await d.keyboard.press("Escape");
    await d.waitForFunction(() => document.querySelector("#menu").hidden);
    // a show's episodes: a click plays; right-click: Play, Other versions…; Ctrl-click: a new tab
    await d.goto(BASE + "/#/title/series/tt0000002?s=1");   // (season 1: the page opens on S2, the season of the episode left partway above: Q7)
    const ep = '#view .episodes [data-ep="tt0000002:1:2"]';
    await d.waitForSelector(ep, { timeout: 30000 });
    const [tab] = await Promise.all([dctx.waitForEvent("page"), d.click(ep, { modifiers: ["Control"] })]);
    const tabUrl = tab.url();
    await tab.close();
    ok(/#\/play\/a%3Aseries%3Att0000002%3A1%3A2$/.test(tabUrl) && /#\/title\//.test(d.url()), "a computer: Ctrl-click an episode: it opens in a new tab (" + tabUrl + ")");
    await d.click(ep, { button: "right" });
    await d.waitForSelector('#menu.pop:not([hidden]) .menu-item:has-text("Other versions…")');
    ok(true, "a computer: right-click an episode: Play, Other versions…");
    await d.keyboard.press("Escape");
    await d.waitForFunction(() => document.querySelector("#menu").hidden);
    await d.evaluate(() => { window.__played = []; Titles.play = (...a) => { window.__played.push(a.slice(0, 2).join(" ")); }; });
    await d.click(ep);
    await d.waitForFunction(() => window.__played.length === 1, null, { timeout: 15000 });
    ok(await d.evaluate(() => window.__played[0] === "series tt0000002:1:2" && document.querySelector("#menu").hidden), "a computer: a click on an episode plays it at once (no Versions…)");
    // Account → Menus and clicks
    await d.goto(BASE + "/#/account");
    await d.waitForSelector("#acc-desk");
    const dOpts = await d.$$eval("#acc-desk option", (o) => o.map((x) => x.value));
    await d.selectOption("#acc-desk", "off");
    const offNow = await d.evaluate(() => !Desk.on && !document.body.classList.contains("desk"));
    await d.selectOption("#acc-desk", "on");
    ok(dOpts.join() === "auto,on,off" && offNow && await d.evaluate(() => Desk.on), "Account → Menus and clicks: Automatic, Computer or Phone, at once");
    await dctx.close();
    // a wide screen (1920 across): the page takes its width (more cards in a row); the watch page's video fits the window,
    // its list beside it; a show's next episodes beside its video; a movie's video alone, no empty column
    const wctx = await browser.newContext({ viewport: { width: 1920, height: 1000 }, storageState: await ctx.storageState() });
    await wctx.addInitScript(() => { try { localStorage.setItem("tv.desk", JSON.stringify("on")); } catch { /* no storage */ } });
    const w = await wctx.newPage();
    w.on("pageerror", (e) => problems.push("wide page error: " + e.message));
    await w.goto(BASE + "/#/movies");
    await w.waitForSelector("#view a.tcard", { timeout: 30000 });
    const mw = await w.evaluate(() => { const on = Math.round(document.querySelector("main").getBoundingClientRect().width); Desk.set("off");
      const off = Math.round(document.querySelector("main").getBoundingClientRect().width); Desk.set("on"); return { on, off }; });
    ok(mw.on >= 1900 && mw.off <= 1200, "a wide screen: the page takes its width on a computer (as a phone: as before) (" + JSON.stringify(mw) + ")");
    await w.goto(BASE + "/#/watch/vvvvvvvvvv1");
    await w.waitForSelector("#w-related a.vcard", { timeout: 30000 });
    const ww = await w.evaluate(() => { const s = document.querySelector("#stage-slot").getBoundingClientRect(), a = document.querySelector(".w-side").getBoundingClientRect();
      return { sw: Math.round(s.width), bottom: Math.round(s.bottom), side: Math.round(a.left), right: Math.round(s.right), H: innerHeight }; });
    ok(ww.sw > 1100 && ww.bottom <= ww.H - 100 && ww.side >= ww.right, "a wide screen: a video bigger, inside the window, Up next beside it (" + JSON.stringify(ww) + ")");
    await w.evaluate(() => { Player.stop(); Player.openAddon = async () => ({ version: null }); });   // (laid out, not played: later checks count on where they stopped)
    await w.evaluate(() => { location.hash = "#/play/a%3Aseries%3Att0000002%3A1%3A1?v=x"; });
    await w.waitForSelector("aside#w-season .episode", { timeout: 30000 });
    const we = await w.evaluate(() => { const s = document.querySelector("#stage-slot").getBoundingClientRect(), a = document.querySelector("aside#w-season").getBoundingClientRect();
      return { side: Math.round(a.left), right: Math.round(s.right), top: Math.round(a.top - s.top), eps: document.querySelectorAll("aside#w-season .episode").length, inInfo: !!document.querySelector("#w-info #w-season") }; });
    ok(we.side >= we.right && Math.abs(we.top) < 30 && we.eps >= 1 && !we.inInfo, "a wide screen: an episode's next ones beside the video (" + JSON.stringify(we) + ")");
    await w.evaluate(() => { location.hash = "#/play/a%3Amovie%3Att0000001?v=x"; });
    await w.waitForSelector(".watch.addon-watch.alone #w-info .w-title", { timeout: 30000 });
    const wm = await w.evaluate(() => { const s = document.querySelector("#stage-slot").getBoundingClientRect(), m = document.querySelector(".watch").getBoundingClientRect();
      return { sw: Math.round(s.width), mw: Math.round(m.width), bottom: Math.round(s.bottom), H: innerHeight, side: !!document.querySelector(".watch aside") }; });
    ok(!wm.side && Math.abs(wm.sw - wm.mw) < 2 && wm.bottom <= wm.H - 100, "a wide screen: a movie's video alone, inside the window, no empty column beside it (" + JSON.stringify(wm) + ")");
    // Account → On a computer → A sidebar (the UI audit's Q3): the tabs down the left with the logo above them, the page
    // beside them, and the video you're browsing with a bar along the bottom (its picture at the left); back to the top:
    // the corner card as before
    await w.evaluate(() => { location.hash = "#/account"; });
    await w.waitForSelector("#acc-deskstyle", { timeout: 30000 });
    const sOpts = await w.$$eval("#acc-deskstyle option", (o) => o.map((x) => x.value));
    await w.selectOption("#acc-deskstyle", "side");
    ok(sOpts.join() === "top,side" && await w.evaluate(() => Desk.style() === "side" && document.body.classList.contains("desk-side")),
      "Account → On a computer: tabs at the top or a sidebar, at once");
    await w.goto(BASE + "/#/watch/vvvvvvvvvv1");
    // (its video playing: Up next may be empty by now, every related one seen)
    await w.waitForFunction(() => Player.current?.id === "vvvvvvvvvv1" && document.querySelector("#w-info .w-title"), null, { timeout: 30000 });
    await w.evaluate(() => { location.hash = "#/"; });
    await w.waitForSelector("#dock:not([hidden])", { timeout: 30000 });
    const sd = await w.evaluate(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), n = r(".side-nav"), b = r(".brand"), m = r("main"), d = r("#dock"), st = document.querySelector("#dock .stage");
      const R = Math.round; return { nl: R(n.left), nw: R(n.width), nt: R(n.top), nb: R(n.bottom), bl: R(b.left), bw: R(b.width), ml: R(m.left), dl: R(d.left), dr: R(d.right), db: R(d.bottom), dh: R(d.height),
        pw: st ? R(st.getBoundingClientRect().width) : -1, W: innerWidth, H: innerHeight, sw: document.documentElement.scrollWidth }; });
    ok(sd.nl === 0 && Math.abs(sd.nw - 216) <= 1 && sd.nt >= 50 && sd.nb === sd.H && sd.bl === 0 && Math.abs(sd.bw - 216) <= 1 && sd.ml >= 216
      && Math.abs(sd.dl - 216) <= 1 && sd.dr === sd.W && sd.db === sd.H && sd.dh < 100 && Math.abs(sd.pw - 112) <= 1 && sd.sw <= sd.W,
      "a sidebar: the tabs down the left, the page beside them, the video a bar along the bottom (" + JSON.stringify(sd) + ")");
    // narrower, it folds to its icons (the owner's pick, 2026-11-07): a tab's name on hover, and still read out
    await w.setViewportSize({ width: 1100, height: 800 });
    const fd = await w.evaluate(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), a = document.querySelector('.side-nav a[data-nav="home"]');
      const R = Math.round; return { nw: R(r(".side-nav").width), bw: R(r(".brand").width), lw: R(a.querySelector("span:not(.ni)").getBoundingClientRect().width),
        name: a.textContent.trim(), title: a.title, ml: R(r("main").left), dl: R(r("#dock").left), sw: document.documentElement.scrollWidth, W: innerWidth }; });
    ok(fd.nw === 72 && fd.bw === 72 && fd.lw <= 1 && fd.name === "Home" && fd.title === "Home" && fd.ml >= 72 && fd.dl === 72 && fd.sw <= fd.W,
      "a sidebar on a narrower window: folded to its icons, the names on hover and still read out (" + JSON.stringify(fd) + ")");
    await w.setViewportSize({ width: 1920, height: 1000 });
    await w.evaluate(() => Desk.setStyle("top"));
    const td = await w.evaluate(() => { const d = document.querySelector("#dock").getBoundingClientRect(), n = document.querySelector(".side-nav").getBoundingClientRect();
      return { on: document.body.classList.contains("desk-side"), dw: Math.round(d.width), gap: Math.round(innerWidth - d.right), nh: Math.round(n.height) }; });
    ok(!td.on && td.dw === 360 && td.gap === 16 && td.nh < 60, "a sidebar off: the tabs at the top again, the video the corner card (" + JSON.stringify(td) + ")");
    await w.evaluate(() => Player.stop());
    await wctx.close();
  }
  await sleep(500);
  await page.click(".spotlight .sp-text .btn:not(.accent)");
  await page.waitForFunction(() => location.hash === "#/title/movie/tt0000001");
  ok(true, "Spotlight: More info goes to its page");
  // the Library: add from the page, its row on the Movies tab, the Library page
  await page.waitForSelector("#t-lib");
  ok(/Your list/.test(await page.textContent("#t-lib")), "a movie's page: + Your list");
  await page.click("#t-lib");
  await page.waitForSelector("#menu:not([hidden]) .menu-item");
  ok((await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()).join())) === "Want to watch,Watching,Watched", "Library: pick a status");
  await page.click("#menu .menu-item:nth-of-type(1)");
  await page.waitForFunction(() => /Want to watch/.test(document.querySelector("#t-lib").textContent));
  ok(true, "Library: added, the button says how");
  await page.goto(BASE + "/#/movies");
  await page.waitForFunction(() => [...document.querySelectorAll("#m-rows h2")].some((h) => h.textContent === "Your list"), null, { timeout: 30000 });
  ok(/Want to watch/.test(await page.textContent('#m-rows .tcard[href="#/title/movie/tt0000001"]')), "the Movies tab: Your list, saying how each one stands");
  await page.goto(BASE + "/#/library");
  await page.waitForSelector('a.btn[href="#/movies/library"]');
  ok(/^\s*Your list\s*$/.test(await page.textContent('a.btn[href="#/movies/library"]')), "the Library tab: Your list (one name for it everywhere)");
  await page.click('a.btn[href="#/movies/library"]');
  await page.waitForSelector("#lib-grid .tcard");
  ok(/1/.test(await page.textContent('#lib-status [data-status="want"]')), "the Library page: counts per status");
  await page.click('#lib-status [data-status="watched"]');
  await page.waitForFunction(() => location.hash === "#/movies/library?status=watched" && /Nothing here/.test(document.querySelector("#lib-grid").textContent));
  await page.click('#lib-kind [data-kind="movie"]');
  await page.click('#lib-status [data-status="want"]');
  await page.waitForFunction(() => location.hash === "#/movies/library?status=want&kind=movie" && document.querySelector('#lib-grid .tcard[href="#/title/movie/tt0000001"]'));
  ok(true, "the Library page: by status and movies or shows (in the address)");
  await shot(page, "library");
  await page.evaluate(() => fetch("/api/tv/addon/library", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind: "movie", id: "tt0000001", remove: true }) }));
  await page.goto(BASE + "/#/title/movie/tt0000001");
  await page.waitForSelector("#t-play");
  ok(/Resume from 25:00/.test(await page.textContent("#t-play")), "its page: Resume from where you stopped");
  ok(await page.evaluate(() => document.body.contains(document.getElementById("video")) && !document.querySelector("#view.busy")),
    "from the playing page to the title page: the video player stays in the page (the playing page isn't held while loading)");

  // Discover (a fake TMDB): filters in the address, the streaming-service filter, a card opens its title
  await page.goto(BASE + "/#/movies");
  await page.waitForFunction(() => /Because you watched Test Movie/.test(document.querySelector("#m-rows")?.textContent || ""), null, { timeout: 30000 });
  ok(await page.$('#m-rows .tcard[href="#/title/movie/tmdb%3A102"]') && !(await page.$('#m-rows .shelf-head + .posters .tcard[href="#/title/movie/tmdb%3A101"]')),
    "For you: like what you watched, saying why (not what you watched)");
  await page.click('a.btn[href="#/movies/discover?type=movie"]');
  await page.waitForSelector("#d-grid .tcard");
  ok(await page.$$eval("#d-grid .tcard", (c) => c.length) === 2 && await page.$$eval("#d-svcs [data-svc]", (c) => c.map((x) => x.textContent.trim()).join()) === "Netflix,Disney Plus",
    "Discover: movies, and this country's streaming services (most watched first)");
  await page.click('#d-svcs [data-svc="8"]');
  await page.waitForFunction(() => location.hash.includes("services=8") && document.querySelectorAll("#d-grid .tcard").length === 1);
  ok(await page.$('#d-grid .tcard[href="#/title/movie/tmdb%3A101"]'), "Discover: what's on Netflix (the filter is in the address)");
  await page.click('#d-types [data-type="series"]');
  await page.waitForFunction(() => location.hash.includes("type=series") && document.querySelector('#d-grid .tcard[href="#/title/series/tmdb%3A301"]'));
  const histLen = await page.evaluate(() => history.length);
  await page.focus('#d-genres [data-f="genre"][data-v="18"]');
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => /genres=18/.test(location.hash) && /services=8/.test(location.hash) && document.querySelector("#d-grid .tcard"));
  ok(await page.$eval('#d-genres [data-v="18"]', (b) => b.classList.contains("active") && b.getAttribute("aria-pressed") === "true")
    && await page.evaluate(() => document.activeElement?.dataset.v === "18") && await page.evaluate(() => history.length) === histLen,
    "Discover: shows, a genre chip (OK on it); the other filters stay, the remote stays on it (no new page)");
  ok(/Drama/.test(await page.textContent("#d-summary")) && /Netflix/.test(await page.textContent("#d-summary")) && /2 on/.test(await page.textContent("#d-toggle")),
    "Discover: a line says what's on");
  await page.click('#d-genres [data-f="genre"][data-v="35"]');
  await page.waitForFunction(() => /genres=18%2C35|genres=18,35/.test(location.hash));
  ok(await page.$eval('#d-genres [data-f="match"][data-v="any"]', (b) => !b.hidden), "Discover: two genres, all or any of them");
  await page.click('#d-genres [data-f="match"][data-v="any"]');
  await page.click('#d-genres [data-f="genre"][data-v="35"]');   // twice: without it
  await page.waitForFunction(() => /without=35/.test(location.hash) && /genres=18(&|$)/.test(location.hash.split("?")[1] + "&"));
  ok(await page.$eval('#d-genres [data-v="35"]', (b) => b.classList.contains("not") && b.getAttribute("aria-pressed") === "mixed")
    && /not Comedy/.test(await page.textContent("#d-summary")), "Discover: OK twice on a genre: without it");
  await page.click('#d-statuses [data-f="status"][data-v="ended"]');
  await page.click('#d-networks [data-f="network"][data-v="49"]');
  await page.click('#d-years [data-f="decade"][data-v="2000"]');
  await page.click('#d-years [data-f="decade"][data-v="1990"]');
  await page.waitForFunction(() => /status=ended/.test(location.hash) && /network=49/.test(location.hash) && /from=1990/.test(location.hash) && /to=2009/.test(location.hash));
  ok(/1990–2009/.test(await page.textContent("#d-summary")) && /first aired on HBO/.test(await page.textContent("#d-summary")),
    "Discover shows: ended, first aired on HBO, two decades");
  await page.waitForFunction(() => document.querySelector('#d-grid .tcard[href="#/title/series/tmdb%3A301"]'));
  await page.reload();
  await page.waitForSelector('#d-grid .tcard[href="#/title/series/tmdb%3A301"]');
  ok(await page.$eval('#d-svcs [data-svc="8"]', (b) => b.classList.contains("active")) && await page.$eval('#d-genres [data-v="18"]', (b) => b.classList.contains("active"))
    && await page.$eval('#d-genres [data-v="35"]', (b) => b.classList.contains("not")) && await page.$eval('#d-networks [data-v="49"]', (b) => b.classList.contains("active")),
    "and a reload keeps them");
  await shot(page, "discover");
  const widths = await page.evaluate(() => { const was = document.body.dataset.layout; document.body.dataset.layout = "compact";
    const w = [...document.querySelectorAll("#d-grid .tcard")].map((c) => c.getBoundingClientRect().width); document.body.dataset.layout = was; return w; });
  ok(widths.length && widths.every((w) => w > 60 && w < 260), "Discover on a phone or tablet: posters, not one the width of the screen (" + widths.map(Math.round).join() + ")");
  await page.click("#d-clear");
  await page.waitForFunction(() => location.hash === "#/movies/discover?type=series" && !document.querySelector("#d-panel .chip.active:not([data-v='']):not([data-f=sort]):not([data-f=match])"));
  ok(/everything/.test(await page.textContent("#d-summary")), "Discover: Clear takes every filter off");
  await page.click("#d-toggle");
  ok(await page.$eval("#d-panel", (x) => x.hidden) && /Show filters/.test(await page.textContent("#d-toggle")), "Discover: the filters fold away");
  await page.click("#d-toggle");
  await page.goto(BASE + "/#/movies/discover?type=series&genres=18&services=8");
  await page.waitForSelector('#d-grid .tcard[href="#/title/series/tmdb%3A301"]');
  await page.click('#d-grid .tcard[href="#/title/series/tmdb%3A301"]');
  await page.waitForSelector("#t-follow");
  ok(/Test Show/.test(await page.textContent(".t-info h1")) && await page.$(".episodes .episode"), "a Discover card opens the show (from your addon)");
  // Remind me: a show you don't follow, its next episode
  await page.waitForFunction(() => /^Remind me: S2 E4 · \S/.test(document.querySelector("#t-remind")?.textContent.trim() || ""));
  await page.click("#t-remind");
  await page.waitForFunction(() => document.querySelector("#t-remind").getAttribute("aria-pressed") === "true" && /Reminder set: S2 E4/.test(document.querySelector("#t-remind").textContent));
  ok((await (await page.request.get(BASE + "/api/tv/reminders")).json()).items.length === 1, "Remind me: on a show's page, its next episode, kept for the profile");
  await page.click("#t-remind");
  await page.waitForFunction(() => document.querySelector("#t-remind").getAttribute("aria-pressed") === "false");
  ok((await (await page.request.get(BASE + "/api/tv/reminders")).json()).items.length === 0, "Remind me: and off again");
  await page.click("#t-follow");
  await page.waitForFunction(() => document.querySelector("#t-follow").getAttribute("aria-pressed") === "true");
  await page.goto(BASE + "/#/shows");
  await page.waitForSelector('#m-rows a.vcard[href="#/play/a%3Aseries%3Att0000002%3A2%3A3"]', { timeout: 30000 });
  ok(/Coming soon/.test(await page.textContent("#m-rows")), "Follow: its new episode under Watch → Shows, and what's coming soon");
  await page.goto(BASE + "/#/movies/follows");
  await page.waitForSelector('.tcard[href="#/title/series/tt0000002"]');
  ok(true, "Shows you follow");
  // Home's Coming this week: its episode next week, when it's out on the still, to its page on that season
  await page.goto(BASE + "/#/");
  await page.waitForSelector('#home-more [data-row="coming"] a.vcard.coming', { timeout: 30000 });
  const cwk = await page.$eval('#home-more [data-row="coming"] a.vcard.coming', (a) => ({ when: a.querySelector(".when").textContent, title: a.querySelector(".v-title").textContent,
    sub: a.querySelector(".v-sub").textContent, href: a.getAttribute("href") }));
  // (the test show's season 2 is an anime, AniList 1006: its card opens the Anime tab's page, like everywhere)
  ok(/^S2 E4/.test(cwk.sub) && /^(Today|Tomorrow|Mon|Tue|Wed|Thu|Fri|Sat|Sun)/.test(cwk.when) && ["#/anime/1006", "#/title/series/tt0000002?s=2"].includes(cwk.href),
    "Home: Coming this week, with the day it's out, to its page " + JSON.stringify(cwk));
  ok(!(await page.$('#home-more [data-row="airing"]')), "Home: no separate Anime airing this week row any more");

  // no TMDB key: the Movies tab says what Discover needs, and where to add it
  const setKey = (k) => page.evaluate((k) => fetch("/api/admin/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tmdb_key: k }) }), k);
  await setKey("");
  await page.goto(BASE + "/#/movies");
  await page.waitForSelector(".d-nokey", { timeout: 30000 });
  ok(/TMDB key/.test(await page.textContent(".d-nokey")) && await page.$('.d-nokey a[href="#/admin"]') && !(await page.$('a.btn[href^="#/movies/discover"]')),
    "no TMDB key: the Movies tab says Discover needs one, and where to add it");
  await page.goto(BASE + "/#/title/movie/tt0000001");
  await page.waitForSelector('#t-names a.cast-link[href="#/movies/search?q=A.%20Actor&cast=1"]');
  await page.click("#t-names a.cast-link");
  await page.waitForSelector("#m-rows .tcard, #m-rows .empty", { timeout: 30000 });
  ok(/TMDB key/.test(await page.textContent(".d-nokey")) && await page.$eval('#m-search input', (x) => x.value) === "A. Actor",
    "no TMDB key: a cast name searches your addon, saying a key gives the full profile");
  await setKey("testkey");

  // Account: my streaming services, and Trakt (a fake: approved on the second ask)
  await page.goto(BASE + "/#/account");
  await page.waitForSelector('#svc-mine [data-svc="337"]');
  await page.click('#svc-mine [data-svc="337"]');
  await page.waitForFunction(() => document.querySelector('#svc-mine [data-svc="337"]').classList.contains("active"));
  await sleep(300);
  ok(await page.evaluate(() => fetch("/api/auth/state").then((r) => r.json()).then((s) => JSON.stringify(s.user.settings.tv_services))) === "[337]",
    "Account: my streaming services, saved");
  let dropped = 0;   // the first ask is lost (a phone off at trakt.tv, this page in the background): it keeps asking
  await page.route("**/api/tv/trakt", (r) => r.request().method() === "POST" && /poll/.test(r.request().postData() || "") && !dropped++ ? r.abort() : r.continue());
  await page.click("#trakt-on");
  await page.waitForFunction(() => /ABCD1234/.test(document.querySelector("#trakt-code")?.textContent || "") && /trakt\.tv\/activate/.test(document.querySelector("#trakt-code").textContent));
  ok(true, "Trakt: a code to enter at trakt.tv/activate");
  await page.waitForFunction(() => /Connected as trakt_tester/.test(document.querySelector("#addon-trakt").textContent), null, { timeout: 15000 });
  ok(await page.$("#trakt-off") && dropped >= 2, "Trakt: connected once approved (the page asks again by itself, even after an ask was lost)");
  await page.unroute("**/api/tv/trakt");
  // How was it (after a movie or a show's last episode, Trakt connected): once nothing plays, 1 to 10 or Skip, to Trakt
  await page.evaluate(() => { Player.stop(); Rate.ask({ kind: "movie", imdb: "tt0000045", name: "Rated Film" }); });
  await page.waitForSelector('#menu:not([hidden]) .menu-head:has-text("How was Rated Film?")', { timeout: 5000 });
  ok(await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()).join()) === "10,9,8,7,6,5,4,3,2,1,Skip", "How was it: 1 to 10, or Skip");
  await page.evaluate(() => [...document.querySelectorAll("#menu .menu-item")].find((b) => b.textContent.trim() === "8").click());
  await page.waitForFunction(() => /Rated 8 on Trakt/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 5000 });
  ok(true, "How was it: the rating goes to Trakt");
  await page.click("#trakt-off");
  await page.waitForSelector("#trakt-on");
  ok(true, "Trakt: disconnect");
  await page.goto(BASE + "/#/movies/discover");
  await page.waitForSelector("#d-svcs [data-mine]");
  await page.click("#d-svcs [data-mine]");
  await page.waitForFunction(() => location.hash.includes("services=337"));
  ok(true, "Discover: My services");
  await page.evaluate(() => fetch("/api/tv/addon/follow", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: "tt0000002", on: false }) }));

  // --- the Anime tab (flag tv_anime; a fake AniList): charts, an anime's page, the list, sub or dub, a score, AniList from a phone
  await page.goto(BASE + "/#/movies");
  await page.waitForSelector('.watch-tabs a[href="#/anime"]');
  await page.click('.watch-tabs a[href="#/anime"]');
  await page.waitForSelector('#an-rows .tcard[href="#/anime/1001"]');
  ok((await page.$$eval("#an-rows h2", (h) => h.map((x) => x.textContent))).includes("Trending"), "Anime: this season and trending");
  await shot(page, "anime-home");
  await page.click('#an-rows .tcard[href="#/anime/1001"]');
  await page.waitForSelector("#an-status");
  ok(/Add to your list/.test(await page.textContent("#an-status")) && await page.$$eval(".episodes .episode", (e) => e.length) === 3
    && (await page.$$eval("#an-seasons .an-tab b", (t) => t.map((x) => x.textContent))).join() === "Season 1,Season 2,Film · Side story"
    && /Test Anime/.test(await page.textContent(".t-info h1")), "an anime's page: its episodes (from your addon), and its show's seasons and film as tabs");
  ok(await page.$$eval(".t-info .where a.btn", (a) => a.map((x) => `${x.textContent.trim()}>${x.getAttribute("href")}`).join()) ===
    "Watch on Crunchyroll>https://www.crunchyroll.com/series/test-anime,Watch on HIDIVE>https://www.hidive.com/tv/test-anime"
    && await page.$eval(".t-info .where a.btn", (a) => a.target === "_blank"), "an anime's page: Watch on Crunchyroll, HIDIVE (AniList's pages, opening outside Encore)");
  await page.click('#an-seasons a[href="#/anime/1002"]');
  await page.waitForFunction(() => document.querySelector('#an-seasons a.active')?.getAttribute("href") === "#/anime/1002"
    && /Test Anime Season 2/.test(document.querySelector(".t-info")?.textContent || ""));
  await shot(page, "anime-show-tabs");
  ok(/^Test Anime$/.test((await page.textContent(".t-info h1")).trim()), "Season 2's tab: the same show, that season's episodes and list entry");
  await page.click('#an-seasons a[href="#/anime/1001"]');
  await page.waitForFunction(() => document.querySelector('#an-seasons a.active')?.getAttribute("href") === "#/anime/1001");
  await page.click("#an-status");
  await page.waitForSelector("#menu .menu-item");
  await page.click('#menu .menu-item:has-text("Plan to watch")');
  await page.waitForFunction(() => /Plan to watch/.test(document.querySelector("#an-status")?.textContent || ""));
  ok(true, "Status: Plan to watch");
  { // a long list (the owner's picks, 2026-11-13: One Piece): blocks of 50 under folding headings, the one with your next
  // episode open, how far you are on each, Go to episode, Hide watched, Newest first; a short list as it was
  await page.goto(BASE + "/#/anime/1100");
  await page.waitForSelector("#an-eps .ep-block");
  const heads = () => page.$$eval("#an-eps .ep-block", (h) => h.map((x) => `${x.querySelector("b").textContent}|${x.getAttribute("aria-expanded")}|${x.querySelector(".small").textContent}`));
  let hs = await heads();
  ok(JSON.stringify(hs) === JSON.stringify(["Episodes 1–50|true|50 episodes", "Episodes 51–100|false|50 episodes", "Episodes 101–120|false|20 episodes"])
    && (await page.$$("#an-eps .episodes .episode")).length === 50, "a long anime: blocks of 50 under headings, the first open, only its episodes drawn " + JSON.stringify(hs));
  await page.evaluate(() => fetch("/api/tv/anime/list", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: 1100, status: "CURRENT", progress: 60 }) }));
  await page.goto(BASE + "/#/anime/1100?again");
  await page.waitForSelector('#an-eps .ep-block[aria-expanded="true"][data-block="51"]');
  hs = await heads();
  ok(hs[0].endsWith("|false|✓ All watched") && hs[1].endsWith("|true|10 of 50 watched"), "the block with your next episode open; how far you are on each " + JSON.stringify(hs));
  // filler marks (Anime Filler List, read by the server in the background the first time): a mark on each; Skip filler
  // leaves them out of the list and out of Play's next episode
  await waitFor(page, () => fetch("/api/tv/anime/1100").then((r) => r.json()).then((d) => d.episodes.some((x) => x.filler === "filler")));
  await page.evaluate(() => { document.querySelector("#an-eps").dataset.old = "1"; });
  await page.goto(BASE + "/#/anime/1100?filler");
  await page.waitForSelector('#an-eps:not([data-old]) .episode[data-ep="55"] .ep-filler');
  ok(/Filler/.test(await page.textContent('#an-eps .episode[data-ep="55"] .ep-filler')) && /Mixed/.test(await page.textContent('#an-eps .episode[data-ep="60"] .ep-filler'))
    && /Play episode 61/.test(await page.textContent("#an-play")) && await page.$('.ep-opts [data-opt="skipfill"]'), "filler marks on a long anime's episodes, and a Skip filler switch");
  await page.click('.ep-opts [data-opt="skipfill"]');
  await page.waitForFunction(() => /Play episode 62/.test(document.querySelector("#an-play")?.textContent || ""));
  ok(!(await page.$('#an-eps .episode[data-ep="55"]')) && await page.$('#an-eps .episode[data-ep="60"]') && !(await page.$('#an-eps .episode[data-ep="61"]')),
    "Skip filler: filler out of the list (mixed ones stay) and out of Play's next episode (62, not 61)");
  await page.click('.ep-opts [data-opt="skipfill"]');
  await page.waitForFunction(() => /Play episode 61/.test(document.querySelector("#an-play")?.textContent || ""));
  await page.click('#an-eps .ep-block[data-block="101"]');
  await page.waitForSelector('#an-eps .ep-block[aria-expanded="true"][data-block="101"]');
  ok((await page.$$("#an-eps .episodes")).length === 1 && (await page.$$("#an-eps .episodes .episode")).length === 20
    && await page.evaluate(() => document.activeElement?.dataset?.block === "101"), "a heading opens its block, the open one folds, focus stays on it");
  await page.fill("#an-jump", "77");
  await page.press("#an-jump", "Enter");
  await page.waitForSelector('#an-eps .ep-block[aria-expanded="true"][data-block="51"]');
  ok(await page.evaluate(() => document.activeElement?.dataset?.ep === "77"), "Go to episode: its block opens on it");
  await page.evaluate(() => { document.querySelector("#an-eps").dataset.old = "1"; });   // (the page drawn again, not this one)
  await page.goto(BASE + "/#/anime/1100?keys");
  await page.waitForSelector("#an-eps:not([data-old]) .ep-block");
  await page.evaluate(() => document.activeElement?.blur());   // (nothing focused: the keys work anywhere on the page)
  for (const k of ["1", "1", "5"]) await page.keyboard.press(k);
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.activeElement?.dataset?.ep === "115");
  ok(true, "the number keys go to an episode (115)");
  await page.click('.ep-opts [data-opt="hide"]');
  await page.waitForFunction(() => !document.querySelector('#an-eps .ep-block[data-block="1"]'));
  hs = await heads();
  ok(await page.$('.ep-opts [data-opt="hide"][aria-pressed="true"]') && hs.length === 2 && hs[0].startsWith("Episodes 51–100"),
    "Hide watched: a finished block goes " + JSON.stringify(hs));
  await page.click('.ep-opts [data-opt="hide"]');
  await page.click('.ep-opts [data-opt="newest"]');
  await page.waitForFunction(() => document.querySelector("#an-eps .ep-block")?.dataset.block === "101");
  ok(true, "Newest first: the last block first");
  await page.click('.ep-opts [data-opt="newest"]');
  await page.evaluate(() => { document.querySelector("#an-eps").dataset.old = "1"; });
  await page.goto(BASE + "/#/anime/1001?short");
  await page.waitForSelector("#an-eps:not([data-old]) .episodes .episode");
  ok(!(await page.$("#an-eps .ep-block")) && !(await page.$(".ep-opts")), "a short list stays as it was: no blocks, no switches");
  await page.evaluate(() => fetch("/api/tv/anime/list", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: 1100, remove: true }) }));
  // story arcs (TMDB's episode groups, the owner's pick): the blocks follow them, then blocks of 50 for the rest
  await page.goto(BASE + "/#/anime/1101");
  await page.waitForSelector("#an-eps .ep-block");
  hs = await heads();
  ok(JSON.stringify(hs) === JSON.stringify(["Alpha Arc|true|1–30 · 30 episodes", "Beta Arc|false|31–70 · 40 episodes", "Episodes 71–120|false|50 episodes"]),
    "story arcs from TMDB as the blocks, then blocks of 50 " + JSON.stringify(hs));
  await page.evaluate(() => { document.querySelector("#an-eps").dataset.old = "1"; });   // (back to Test Anime for what follows)
  await page.goto(BASE + "/#/anime/1001?back");
  await page.waitForSelector("#an-eps:not([data-old]) .episodes .episode");
  }
  // an episode's menu (right-click, long-press, hold OK): where you are, set by hand (the owner: "an easy option to reset")
  await page.click('.episodes .episode[data-ep="2"]', { button: "right" });
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Watched up to episode 2")');
  await page.click('#menu .menu-item:has-text("Watched up to episode 2")');
  await page.waitForFunction(() => /Ep 2 \/ 3/.test(document.querySelector("#an-progress")?.textContent || "") && /Watching/.test(document.querySelector("#an-status")?.textContent || ""));
  ok(await page.$$eval(".episodes .episode.seen", (e) => e.length) === 2, "an episode's menu: Watched up to episode 2 (a planned one: watching it now)");
  await page.click('.episodes .episode[data-ep="1"]', { button: "right" });
  await page.click('#menu:not([hidden]) .menu-item:has-text("Not watched from episode 1")');
  await page.waitForFunction(() => /Ep 0 \/ 3/.test(document.querySelector("#an-progress")?.textContent || ""));
  ok(await page.$$eval(".episodes .episode.seen", (e) => e.length) === 0, "an episode's menu: Not watched from episode 1 (back to the start)");
  await page.click("#an-status");
  await page.click('#menu:not([hidden]) .menu-item:has-text("Plan to watch")');
  await page.waitForFunction(() => /Plan to watch/.test(document.querySelector("#an-status")?.textContent || ""));
  await shot(page, "anime-page");
  await page.click("#an-audio");
  await page.waitForFunction(() => document.querySelector("#an-audio")?.getAttribute("aria-pressed") === "true");
  ok(/Dub/.test(await page.textContent("#an-audio")), "Sub / Dub: this anime dubbed");
  await page.$eval("#an-play", (b) => b.dispatchEvent(new CustomEvent("hold", { bubbles: true })));
  await page.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)");
  const animeVers = await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()).filter((t) => !/^Wrong episode\?/.test(t)));   // (Wrong episode? first: 2026-12-11)
  ok(/English Dub/.test(animeVers[0]), "its versions (hold OK on Play): dubbed first");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  {   // Play and an episode play at once (the UI audit's Q7: no Versions… first)
    await page.evaluate(() => { window.__tplay = Titles.play; window.__calls = []; Titles.play = (...a) => window.__calls.push(a[1]); });
    await page.click("#an-play");
    await page.click('.episodes .episode[data-ep="2"]');
    const calls = await page.evaluate(() => window.__calls);
    await page.evaluate(() => { Titles.play = window.__tplay; });
    ok(calls.length === 2 && calls[1] === "kitsu:1:2" && await page.evaluate(() => document.querySelector("#menu").hidden), "an anime: Play and a tap on an episode play it at once " + JSON.stringify(calls));
  }
  {   // an anime episode playing: AniSkip's recap and intro for this file's length, marked on the bar, with a Skip button
    await page.goto(BASE + "/#/play/" + encodeURIComponent("a:series:kitsu:1:1"));
    await page.waitForFunction(() => { const v = document.querySelector("#video"); return v && v.currentTime > 0.2 && v.duration > 1; }, null, { timeout: 30000 });
    await page.evaluate(() => { const v = document.querySelector("#video"); v.pause(); v.currentTime = 2.5; v.play(); });
    await page.waitForFunction(() => /Skip intro/.test(document.querySelector("#sb-skip:not([hidden])")?.textContent || ""), null, { timeout: 10000 });
    ok(await page.$$eval("#ctl-marks i", (x) => x.length) === 2, "anime: Skip intro while it's on (AniSkip, the timestamps for this cut), recap and intro marked on the bar");
    await page.click("#sb-skip");
    ok(await page.evaluate(() => document.querySelector("#video").currentTime >= 3.9), "Skip intro: past it");
    await page.evaluate(() => { document.querySelector("#video").pause(); Player.stop(); });
  }
  await page.evaluate(() => Positions.save({ id: "a:movie:kitsu:3", name: "Anime Film" }, 5000, 5000, true));   // (the film, watched to the end)
  await page.waitForFunction(() => /How was Anime Film/.test(document.querySelector("#menu:not([hidden])")?.textContent || ""));
  ok(true, "the last of an anime: Completed, and it asks for a score");
  await page.click('#menu .menu-item:has-text("9")');
  await page.waitForFunction(() => document.querySelector("#menu").hidden);
  await page.goto(BASE + "/#/anime/list");
  await page.waitForSelector('#al-status [data-status="COMPLETED"]');
  ok(/Completed \(1\)/.test(await page.textContent('#al-status [data-status="COMPLETED"]')) && /Plan to watch \(1\)/.test(await page.textContent('#al-status [data-status="PLANNING"]')),
    "My list: a tab per status, with counts");
  await page.click('#al-status [data-status="COMPLETED"]');
  await page.waitForFunction(() => location.hash.includes("status=COMPLETED") && document.querySelector('#al-grid .tcard[href="#/anime/1003"]'));
  // (the score comes with the list's next read: wait for it rather than reading the first draw)
  ok(await page.waitForFunction(() => /★ 9/.test(document.querySelector("#al-grid .tcard")?.textContent || ""), null, { timeout: 10000 }).then(() => true, () => false),
    "Completed: the film, with its score");
  await page.goto(BASE + "/#/anime/season");
  await page.waitForSelector("#as-grid .tcard");
  await page.selectOption("#as-format", "MOVIE");
  await page.waitForFunction(() => location.hash.includes("format=MOVIE") && document.querySelectorAll("#as-grid .tcard").length === 1);
  const seasonName = await page.textContent("#as-name");
  await page.click("#as-prev");
  await page.waitForFunction((n) => document.querySelector("#as-name") && document.querySelector("#as-name").textContent !== n, seasonName);
  ok(true, "Seasons: a format, and the season before");
  await page.goto(BASE + "/#/account");
  await page.waitForSelector("#an-pref");
  await page.selectOption("#an-pref", "dub");
  await waitFor(page, () => fetch("/api/auth/state").then((r) => r.json()).then((s) => s.user.settings.anime_audio === "dub"));
  ok(true, "Account → Anime: dubbed first");
  await page.click("#al-on");
  await page.waitForSelector("#al-qr svg");
  const alLink = await page.textContent("#al-code .code-big");
  ok(/\/al\/[a-z0-9]+$/.test(alLink), "AniList: a QR code and a short link for the phone");
  await shot(page, "anime-anilist-qr");
  const phoneDone = await (await fetch("http://" + alLink.trim())).text();   // the phone: on to AniList (approves), back to Encore
  ok(/Connected as ani_tester/.test(phoneDone), "the phone: connected");
  await page.waitForFunction(() => /Connected as ani_tester/.test(document.querySelector("#an-anilist")?.textContent || ""), null, { timeout: 15000 });
  ok(true, "the TV sees it by itself");
  await page.click("#al-off");
  await page.waitForSelector("#al-on");
  ok(true, "AniList: disconnect");

  // Encore TV's new look, step 2 (docs/ui-overhaul-research.md section 8): movies and shows from your addon, through
  // Encore's own API (the fork's src/lib/encore/router.ts), and Play hands over to today's player
  {
    const errs = [];
    const onErr = (e) => errs.push(String(e));
    page.on("pageerror", onErr);
    const text = () => page.evaluate(() => document.body?.innerText || "");
    const noError = async (what) => ok(!(await page.$("[data-luffy-error-image]")), `the new look: ${what}, with no error shown`);
    await page.goto(BASE + "/next/#/");
    await page.waitForFunction(() => /Popular movies/.test(document.body?.innerText || "") && /Popular shows/.test(document.body?.innerText || ""), null, { timeout: 20000 });
    ok(true, "the new look's Home: your addon's rows");
    await noError("Home");
    const rail = await page.$$eval("[data-ui=sidebar] nav [data-name]", (els) => els.map((e) => e.dataset.name + "=" + (e.getAttribute("data-vertical-menu-item-button") || "")));
    ok(rail.includes("favourites=Favourites") && rail.includes("activity=Activity") && rail.some((n) => /^calendar=/.test(n)) && !rail.some((n) => /^(playlists|party)=/.test(n)),
      "the new look's rail: Favourites, Activity (0.2.229) and the Calendar (0.2.249), and none of what isn't built yet (Playlists, Watch together)");
    await page.goto(BASE + "/next/#/library/view:movie:top");
    await page.waitForFunction(() => /Test Movie/.test(document.body?.innerText || "") && /Another Film/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    await noError("a row as a library");
    // TMDB's Discover as two more libraries (Discover only: Home's rows stay your addon's)
    await page.goto(BASE + "/next/#/discover/view:movie:tmdb?genre=Comedy");
    await page.waitForFunction(() => /All movies \(TMDB\)/.test(document.body?.innerText || "") && /Test Movie \(TMDB\)/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    await noError("TMDB's films as a library in Discover, by its genres");
    // Your list (the Library) as a library in Discover, its statuses as its genres (0.2.219); not a row on Home
    const listWas = await page.evaluate(() => fetch("/api/tv/addon/library").then((r) => r.json()).then((d) => d.items.find((i) => i.key === "movie:tt0000001")?.status || null));
    const setList = (status) => page.evaluate((status) => fetch("/api/tv/addon/library", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(status ? { kind: "movie", id: "tt0000001", name: "Test Movie", status } : { kind: "movie", id: "tt0000001", remove: true }) }), status);
    await setList("watching");
    await page.goto(BASE + "/next/#/discover/view:list:mine?genre=Watching");
    await page.reload();   // (only the hash changed: the page keeps Your list 15 s, from before setList)
    await page.waitForFunction(() => /Your list/.test(document.body?.innerText || "") && /Test Movie/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    await noError("Your list as a library in Discover");
    await page.goto(BASE + "/next/#/discover/view:list:mine?genre=" + encodeURIComponent("Want to watch"));
    await page.waitForFunction(() => /Want to watch/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    await page.waitForTimeout(1500);
    ok(!/Test Movie/.test(await text()), "the new look: Your list by status (Want to watch leaves out what you're watching)");
    await setList(listWas);
    await page.goto(BASE + "/next/#/");
    await page.waitForFunction(() => /Popular movies/.test(document.body?.innerText || ""), null, { timeout: 20000 });
    ok(!/All (movies|shows) \(TMDB\)/.test(await text()), "the new look's Home: TMDB's libraries aren't rows there");
    ok(!(await page.$("[data-ui=home-rows] [data-row='view:list:mine']")), "the new look's Home: Your list's library isn't a row of the addon's there (its own row is today's, 0.2.282)");
    await page.goto(BASE + "/next/#/item/series:tt0000002");
    await page.waitForFunction(() => /Season 1/.test(document.body?.innerText || "") && /Episode 1/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    // (its main button: "Play S01E01", "Resume S01E02", or "Resume from 0:30" once a show is partway, as after the tests above)
    // (a plain "Play" while Up next is still being asked; then the episode's)
    await page.getByRole("button", { name: /^(Play|Resume) (S\d+E\d+|from \d)/ }).first().waitFor({ timeout: 15000 }).catch(() => {});
    const mains = await page.getByRole("button", { name: /^(Play|Resume) (S\d+E\d+|from \d)/ }).count();
    ok(mains === 1, "the new look: a show's page, its seasons and episodes, and what Play starts"
      + (mains === 1 ? "" : " " + JSON.stringify(await page.$$eval("button", (bs) => bs.map((x) => x.getAttribute("aria-label") || x.innerText.trim()).filter((n) => /play|resume/i.test(n))))));
    await page.goto(BASE + "/next/#/item/movie:tt0000001");
    await page.waitForSelector('button[aria-label="Add favourite"], button[aria-label="Remove favourite"]', { timeout: 15000 });
    // (its cast: TMDB's when the server has a key, else the addon's names)
    ok(await page.waitForFunction(() => /Cast/.test(document.body?.innerText || "") && /A\. Actor|Test Actor/.test(document.body?.innerText || ""), null, { timeout: 15000 }).then(() => true, () => false),
      "the new look: a movie's page, with its cast");
    // the heart: Favourites, its own list (the owner, 2026-12-11), never Your list
    const listOf = (u) => page.evaluate((u) => fetch(u).then((r) => r.json()).then((d) => d.items.map((i) => i.key + ":" + (i.status || ""))), u);
    const library = await listOf("/api/tv/addon/library");
    const onFav = () => page.evaluate(() => fetch("/api/tv/addon/favourites").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "movie:tt0000001")));
    const was = await onFav();
    await page.click('button[aria-label="Add favourite"], button[aria-label="Remove favourite"]');
    await waitFor(page, (w) => fetch("/api/tv/addon/favourites").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "movie:tt0000001") !== w), was);
    ok(JSON.stringify(await listOf("/api/tv/addon/library")) === JSON.stringify(library),
      "the new look: the heart puts a movie on Favourites, or takes it off (Your list isn't touched)");
    // the tick: watched marks on the server (the owner, 2026-12-11)
    const seenMovie = () => page.evaluate(() => fetch("/api/tv/seen").then((r) => r.json()).then((d) => d.ids.includes("a:movie:tt0000001")));
    const seenWas = await seenMovie();
    await page.click('button[aria-label="Mark watched"], button[aria-label="Mark unwatched"]');
    await waitFor(page, (w) => fetch("/api/tv/seen").then((r) => r.json()).then((d) => d.ids.includes("a:movie:tt0000001") !== w), seenWas);
    await page.waitForSelector(`button[aria-label="${seenWas ? "Mark watched" : "Mark unwatched"}"]`, { timeout: 15000 });
    await page.click('button[aria-label="Mark watched"], button[aria-label="Mark unwatched"]');
    await waitFor(page, (w) => fetch("/api/tv/seen").then((r) => r.json()).then((d) => d.ids.includes("a:movie:tt0000001") === w), seenWas);
    ok(true, "the new look: Mark watched / Mark unwatched on a movie, kept on the server");
    if (!was) {
      await page.goto(BASE + "/next/#/favourites");
      await page.waitForFunction(() => /Favourites/.test(document.querySelector("h1")?.textContent || "") && /Test Movie/.test(document.body?.innerText || ""), null, { timeout: 15000 });
      ok(true, "the new look: Favourites shows it");
      await page.evaluate(() => fetch("/api/tv/addon/favourites", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "movie", id: "tt0000001", remove: true }) }));
    }
    // Remind me: an episode not out yet, from its menu (Encore's reminders, as today's page)
    await page.goto(BASE + "/next/#/item/series:tt0000002");
    // (a season is a tab, as their app has it, not a button)
    await page.getByRole("tab", { name: /^Season 2\b/ }).first().click({ timeout: 15000 });
    // (its own menu, by the event: the row slides sideways while a pointer moves, and a right-click there lands on Episode 3)
    const ep4 = page.getByRole("button", { name: /^4\. Episode 4/ }).first();
    await ep4.waitFor({ timeout: 15000 });
    await ep4.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
    await page.click('[data-ui=item-menu] [data-name="remind"]', { timeout: 10000 });
    await waitFor(page, () => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "series:tt0000002:2:4")));
    ok(true, "the new look: Remind me on an episode not out yet (its menu)");
    await page.keyboard.press("Escape");
    await ep4.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
    await page.waitForFunction(() => /turn it off/.test(document.querySelector('[data-ui=item-menu] [data-name="remind"]')?.textContent || ""), null, { timeout: 10000 });
    await page.click('[data-ui=item-menu] [data-name="remind"]');
    await waitFor(page, () => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => !d.items.some((i) => i.key === "series:tt0000002:2:4")));
    ok(true, "the new look: the reminder taken off again");
    await page.goto(BASE + "/next/#/person/" + encodeURIComponent("person:A. Actor"));
    await page.waitForFunction(() => /Test Actor|A\. Actor/.test(document.querySelector("h1")?.textContent || ""), null, { timeout: 15000 });
    await noError("a person's page (from a cast name)");
    await page.goto(BASE + "/next/#/search?in=titles&q=Test");
    await page.waitForFunction(() => /Test Show/.test(document.body?.innerText || "") && /Test Movie/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    ok(true, "the new look: search");
    // YouTube in the new look (0.2.222): a library in Discover, your lists as its filters; a video plays on today's watch page
    const likedWas = await page.evaluate(() => fetch("/api/tv/likes/ids").then((r) => r.json()).then((d) => d.ids.includes("vvvvvvvvvv1")));
    const likeIt = (on) => page.evaluate((on) => fetch("/api/tv/likes", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ video: { type: "video", id: "vvvvvvvvvv1", title: "First Video", channel: { name: "Fake Channel", id: "UCfakechannel00000000001" }, duration: 300 }, liked: on }) }), on);
    await likeIt(true);
    await page.goto(BASE + "/next/#/discover/view:yt:all?genre=" + encodeURIComponent("Liked videos"));
    await page.reload();   // (only the hash changed: the page keeps a list 2 minutes)
    await page.waitForFunction(() => /YouTube/.test(document.querySelector("h1")?.textContent || "") && /First Video/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 15000 });
    await noError("YouTube in Discover, Liked videos");
    // Clear history beside History, as today's History page (found with the side-by-side pictures); not on the other lists
    // (not clicked here: later checks read History)
    const clearOnLiked = await page.$("[data-ui=youtube-clear-history]");
    await page.goto(BASE + "/next/#/discover/view:yt:all?genre=History");
    await page.locator("[data-ui=youtube-clear-history]").waitFor({ timeout: 15000 });
    await page.locator("[data-ui=youtube-clear-history]").click();
    await page.locator("[role=dialog],[role=alertdialog]").getByText("Clear your Encore TV history?").waitFor({ timeout: 10000 });
    await page.keyboard.press("Escape");
    ok(!clearOnLiked, "the new look's YouTube: History has Clear history (asked first), as today's History page; Liked videos hasn't");
    // (0.2.338) For you, as today's #/foryou: a list of YouTube's own, with Refresh (worked out again) and Hidden
    await page.goto(BASE + "/next/#/discover/view:yt:all?genre=" + encodeURIComponent("For you"));
    await page.reload();
    const fyRefresh = page.locator("[data-ui=youtube-foryou-refresh]");
    await fyRefresh.waitFor({ timeout: 20000 });
    const fresh = page.waitForResponse((r) => r.url().includes("/api/tv/recommended?fresh=1"), { timeout: 60000 });
    await fyRefresh.click();
    ok((await fresh).status() === 200, "the new look's YouTube: For you, its Refresh works it out again");
    const why = await page.waitForFunction(() => [...document.querySelectorAll("[data-ui=poster-card-note]")].map((p) => p.textContent.trim())
      .find((x) => /^(Because you watched .+|From what you watch)$/.test(x)), null, { timeout: 20000 }).then((h) => h.jsonValue(), () => null);
    ok(!!why, `the new look's YouTube: For you says why under each pick, as today's (${why})`);
    await noError("YouTube's For you");
    await page.locator("[data-ui=youtube-hidden]").click();
    await page.waitForFunction(() => location.hash.startsWith("#/hidden") && !!document.querySelector("[data-ui=hidden-page]"), null, { timeout: 15000 });
    ok(true, "the new look's YouTube: For you's Hidden opens Hidden from For you");
    // (its place from earlier here forgotten: their player resumes there, and the test clip is 6 s of a "5 min" video)
    await page.evaluate(() => fetch("/api/tv/positions/vvvvvvvvvv1", { method: "DELETE" }));
    await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
    await page.reload();   // (only the hash changed: the page keeps where you stopped 15 s)
    const ytPlay = page.getByRole("button", { name: /^(Play|Resume)/ }).first();
    await ytPlay.waitFor({ timeout: 15000 });
    // (another video last in History first: the server keeps the same one reported twice within a minute once)
    await page.evaluate(() => fetch("/api/tv/history", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ video: { id: "ffffffffff1", title: "Flaky Video", channel: { name: "Fake Channel" } } }) }));
    const ytFrom = Date.now() / 1000 - 2;   // (0.2.275: History's entry comes after this)
    ok(!(await page.$('button[aria-label="Add favourite"], button[aria-label="Mark watched"]')) && /Fake Channel/.test(await text()),
      "the new look: a YouTube video's page, its channel, Play, and no heart or watched mark");
    // (0.2.259) it plays in the new look's own player (today's watch page before): Encore's DASH through shaka-player
    // (0.2.260) with SponsorBlock as today's player has it: the fake answers an intro at 0-1.5 s (a Skip intro button by
    // default) and a sponsor at 2-4 s (skipped by itself by default; their player counts a segment until 1 s before its end, so the fake's 0.8 s was never "in" it, and 2-3.6 s left a slow runner's playhead 0.6 s, which it jumped over twice); what the player showed is noted as it shows
    await page.evaluate(() => {
      window.__sb = { offered: false, skipped: false };
      new MutationObserver(() => {
        const t = document.body.innerText || "";
        if (/Skip intro/.test(t)) window.__sb.offered = true;
        if (/Skipped sponsor/.test(t)) window.__sb.skipped = true;
      }).observe(document.body, { subtree: true, childList: true, characterData: true });
    });
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash.startsWith("#/play/") && decodeURIComponent(u.hash).includes("video:vvvvvvvvvv1"), { timeout: 15000 }), ytPlay.click()]);
    const ytLogs = [];
    const ytLog = (m) => ytLogs.push(m.type() + ": " + m.text());
    page.on("console", ytLog);
    const ytReq = (r) => { if (/api\/tv\/(play|manifest|media|watch)|vendor|PlaybackInfo/.test(r.url())) ytLogs.push("req " + r.url().replace(/k=[^&]+/, "k=…").slice(0, 120)); };
    const ytRes = (r) => { if (/api\/tv\/(play|manifest|media)|vendor/.test(r.url())) ytLogs.push("res " + r.status() + " " + r.url().slice(0, 80)); };
    page.on("request", ytReq); page.on("response", ytRes);
    const ytPlays = await page.waitForFunction(() => { const v = document.querySelector("video"); return !!v && v.currentTime > 1; }, null, { timeout: 45000 }).then(() => true, () => false);
    page.off("console", ytLog); page.off("request", ytReq); page.off("response", ytRes);
    ok(ytPlays, "the new look: a YouTube video plays in its own player (Encore's DASH through shaka-player)" + (ytPlays ? "" : " " + JSON.stringify({
      v: await page.evaluate(() => { const v = document.querySelector("video"); return v && { src: v.currentSrc, rs: v.readyState, t: v.currentTime, err: v.error && v.error.code, shaka: !!window.shaka, n: document.querySelectorAll("video").length, w: v.clientWidth, paused: v.paused }; }),
      logs: ytLogs.slice(-20) })));
    // (0.2.275) and it's in History as it starts, as today's player does (Up next and the watched marks read it)
    ok(await waitFor(page, (from) => fetch("/api/tv/history").then((r) => r.json()).then((d) => (d.items || []).some((v) => v.id === "vvvvvvvvvv1" && v.played >= from)), ytFrom),
      "the new look's player: a YouTube video goes into History as it starts");
    const sb = await page.waitForFunction(() => window.__sb?.skipped && window.__sb?.offered, null, { timeout: 15000 }).then(() => true, () => false);
    ok(sb, "the new look: SponsorBlock in its player, as the profile chose (Skip intro offered, the sponsor skipped by itself)" + (sb ? "" : " " +
      JSON.stringify({ sb: await page.evaluate(() => window.__sb), t: await page.evaluate(() => document.querySelector("video")?.currentTime) })));
    // (0.2.318, the owner's g1) a YouTube video's captions and Quality in their player, as today's player: YouTube's
    // captions listed, off until picked, each through Encore; Auto, then each of its picture sizes, kept on this device
    await page.evaluate(() => document.querySelector("video")?.pause());
    {
      const wake = async () => { await page.mouse.move(400, 300); await page.mouse.move(430, 330); };
      const rows = () => page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]").evaluateAll((r) => r.map((x) => x.textContent.trim() + (x.dataset.selected ? "*" : "")));
      const openMenu = async (name) => {   // (a menu just picked from is still closing: once more then)
        for (let i = 0; i < 4; i++) {
          await wake();
          await page.locator(`button[data-name=${name}]`).click();
          if (await page.waitForFunction((n) => document.querySelector(`button[data-name=${n}]`)?.getAttribute("aria-expanded") === "true", name, { timeout: 2000 }).then(() => true, () => false)) return;
        }
      };
      await wake();
      const cc = await page.waitForSelector("button[data-name=subtitles]", { timeout: 10000 }).then((b) => b, () => null);
      if (cc) await cc.click();
      const ccRows = cc ? await page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]").first().waitFor({ timeout: 5000 }).then(rows, () => []) : [];
      ok(ccRows.includes("Off*") && ccRows.includes("English") && ccRows.some((r) => /^Spanish.*auto-generated/.test(r)),
        "the new look's player: a YouTube video's captions listed, off until picked (" + ccRows.join(", ") + ")");
      if (cc) {
        const vtt = page.waitForResponse((r) => /\/api\/tv\/captions\/vvvvvvvvvv1\/0\.vtt/.test(r.url()), { timeout: 10000 }).then((r) => r.status(), () => 0);
        await page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]", { hasText: /^English$/ }).click();
        ok(await vtt === 200, "the new look's player: English captions picked come through Encore");
        await openMenu("subtitles");
        await page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]", { hasText: /^Off$/ }).click();   // (off again for what follows)
      }
      await wake();
      const q = await page.waitForSelector("button[data-name=yt-quality]", { timeout: 10000 }).then((b) => b, () => null);
      if (q) await q.click();
      const qRows = q ? await page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]").first().waitFor({ timeout: 5000 }).then(rows, () => []) : [];
      const small = qRows.map((r) => /^(\d+)p$/.exec(r)?.[1]).filter(Boolean).map(Number).sort((a, b) => a - b)[0];
      ok(qRows[0] === "Auto*" && qRows.length > 2 && !!small, "the new look's player: a YouTube video's Quality, Auto then its sizes (" + qRows.join(", ") + ")");
      if (small) {
        await page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]", { hasText: new RegExp(`^${small}p$`) }).click();
        await openMenu("yt-quality");
        const again = await page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]").first().waitFor({ timeout: 5000 }).then(rows, () => []);
        ok(again.includes(`${small}p*`) && await page.evaluate(() => localStorage.getItem("encore.ytHeight")) === String(small),
          "the new look's player: a size picked is the one playing, and kept for the next video (" + again.join(", ") + ")");
        await page.locator("[role=menu][data-state=open] [data-ui=player-menu-item]", { hasText: /^Auto$/ }).click();
        ok(await page.evaluate(() => localStorage.getItem("encore.ytHeight")) === null, "the new look's player: Auto again");
      }
      await noError("a YouTube video's captions and Quality");
    }
    // (0.2.261) YouTube's chapters in their player: the fake video has two (Start at 0, Middle at 3 s); paused while looking
    await page.evaluate(() => document.querySelector("video")?.pause());
    await page.mouse.move(400, 300); await page.mouse.move(420, 320);
    const chBtn = await page.waitForSelector("[data-name=chapters]", { timeout: 10000 }).then((b) => b, () => null);
    if (chBtn) await chBtn.click();
    const chapters = !!chBtn && await page.waitForFunction(() => /Middle/.test(document.querySelector("[data-ui=player-chapters-list]")?.textContent || ""), null, { timeout: 10000 }).then(() => true, () => false);
    ok(chapters, "the new look: a YouTube video's chapters listed in its player" + (chapters ? "" : " " + JSON.stringify({ btn: !!chBtn, names: await page.$$eval("[data-name]", (b) => b.map((x) => x.dataset.name).join()) })));
    await page.evaluate(() => document.querySelector("video")?.play());   // (the sheet left open: Back could leave the player)
    await waitFor(page, () => fetch("/api/tv/admin/stats").then((r) => r.json())
      .then((d) => d.online.some((o) => o.players.some((x) => x.video && /^[\w-]{11}$/.test(x.video.id) && x.video.channel === "Fake Channel"))));
    ok(!(await page.$("[data-luffy-error-image]")), "the new look: a YouTube video playing sends the heartbeat as today's player does (its id, its channel), no error shown");
    // (0.2.262) Up next after a YouTube video in their player: the 6 s clip ends and YouTube's next suggestion plays
    // (so the heartbeat above may be the next video's: both are Fake Channel's)
    const upNextTo = await page.waitForFunction(() => { const m = /video:([\w-]{11})/.exec(decodeURIComponent(location.hash)); return m && m[1] !== "vvvvvvvvvv1" ? m[1] : null; }, null, { timeout: 30000 })
      .then((h) => h.jsonValue(), () => null);
    ok(!!upNextTo, "the new look: at a YouTube video's end, Up next plays YouTube's next suggestion in its player" + (upNextTo ? "" : " " + await page.evaluate(() => location.hash)));
    // (its place forgotten once it has stopped: while it plays, its heartbeat keeps it)
    await page.waitForFunction(() => !location.hash.startsWith("#/play/"), null, { timeout: 30000 }).catch(() => {});
    await page.goto(BASE + "/next/#/");
    if (upNextTo) await page.evaluate((v) => fetch(`/api/tv/positions/${v}`, { method: "DELETE" }), upNextTo);
    await page.evaluate(() => fetch("/api/tv/positions/vvvvvvvvvv1", { method: "DELETE" }));
    await page.goto(BASE + "/next/#/");
    if (!likedWas) await likeIt(false);
    // (0.2.263) a YouTube video's comments on its page in the new look: when asked, 40 at a time, then More
    {
      await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      await page.reload();
      const show = page.locator("[data-ui=youtube-comments-show]");
      await show.waitFor({ timeout: 15000 });
      await show.click();
      const first = await page.waitForFunction(() => /Comment number 0\b/.test(document.querySelector("[data-ui=youtube-comments-list]")?.innerText || ""), null, { timeout: 15000 }).then(() => true, () => false);
      await page.locator("[data-ui=youtube-comments-more]").click().catch(() => {});
      const more = first && await page.waitForFunction(() => /Comment number 54\b/.test(document.querySelector("[data-ui=youtube-comments-list]")?.innerText || ""), null, { timeout: 15000 }).then(() => true, () => false);
      ok(first && more, "the new look: a YouTube video's comments on its page, when asked, and More");
      await noError("YouTube comments");
    }
    // (0.2.265) Save to playlist on a YouTube video's page: a new playlist with it
    {
      await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      await page.reload();
      await page.locator("[data-ui=youtube-video-actions] [data-name=save-to-playlist]").click();
      const dlg = page.locator("[role=dialog]");
      await dlg.getByLabel("A new playlist").fill("Saved here");
      await dlg.getByRole("button", { name: "Make it and save" }).click();
      const pl = await waitFor(page, () => fetch("/api/tv/playlists").then((r) => r.json()).then((d) => d.playlists.find((p) => p.name === "Saved here" && p.count === 1)?.id || null));
      ok(!!pl, "the new look: Save to playlist on a YouTube video's page, into a new playlist");
      if (pl) await page.evaluate((id) => fetch(`/api/tv/playlists/${id}`, { method: "DELETE" }), pl);
    }
    // (0.2.319) Download on a YouTube video's page (the owner's g1), as today's watch page: to this device for everyone, kept on the server for admins
    {
      await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      await page.reload();
      await page.locator("[data-ui=youtube-video-actions] [data-name=youtube-download]").click({ timeout: 15000 });
      const dlg = page.locator("[role=dialog]");
      await dlg.locator("[data-name=download-device][data-quality='360']").waitFor({ timeout: 10000 });
      ok(/Save to this device, in/.test(await dlg.innerText()) && /Keep on the server \(admins\), in/.test(await dlg.innerText()),
        "the new look: Download offers saving to this device, and (to an admin) keeping it on the server");
      const dl = await Promise.all([
        page.waitForEvent("download", { timeout: 45000 }),
        dlg.locator("[data-name=download-device][data-quality='360']").click(),
      ]).then(([d]) => d, () => null);
      ok(!!dl && /First Video \(360p\)\.mp4$/.test(dl.suggestedFilename()), `the new look: Download to this device arrives as a file: ${dl?.suggestedFilename()}`);
      ok(await page.evaluate(() => fetch("/api/tv/server-library/ids").then((r) => r.json()).then((j) => j.ids.vvvvvvvvvv1 === undefined)), "…and it was not put in the server's library");
      await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv2");
      await page.reload();
      await page.locator("[data-ui=youtube-video-actions] [data-name=youtube-download]").click({ timeout: 15000 });
      await dlg.locator("[data-name=download-server][data-quality='360']").click({ timeout: 10000 });
      const kept = await waitFor(page, () => fetch("/api/tv/server-library/ids").then((r) => r.json()).then((j) => j.ids.vvvvvvvvvv2 || null), null, { timeout: 30000 }).catch(() => null);
      ok(!!kept, "the new look: an admin's Download keeps it on the server");
      // (0.2.335, b1) the server's Downloads in the new look, from Settings → Account: what's kept, linked, with Save and Remove
      await page.goto(BASE + "/next/#/settings?tab=account");
      await page.reload();
      await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/server-downloads", { timeout: 15000 }),
        page.locator("[data-name=server-downloads]").click({ timeout: 15000 })]);
      const keptRow = page.locator("[data-ui=server-downloads] [data-name=kept-vvvvvvvvvv2]").first();
      await keptRow.waitFor({ timeout: 15000 });
      const keptLine = await page.locator("[data-ui=downloads-kept]").innerText();
      ok(/360p/.test(await keptRow.innerText()) && (await keptRow.locator("a[href*='video:vvvvvvvvvv2']").count()) > 0
        && (await keptRow.locator("[data-name=remove]").count()) > 0 && /\d+ videos?, .*free/.test(keptLine) && !/Nothing is kept/.test(keptLine),
        "the new look: the server's Downloads, from Settings → Account: the video kept, linked, with Save and Remove (" + keptLine.split("\n").slice(0, 2).join(" | ").slice(0, 160) + ")");
      await noError("the server's Downloads");
      await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv2");
      await page.reload();
      await page.locator("[data-ui=youtube-video-actions] [data-name=youtube-download]").click({ timeout: 15000 });
      const rm = dlg.locator("[data-name=download-remove]");
      await rm.waitFor({ timeout: 10000 }).catch(() => {});
      ok(await dlg.locator("[data-name=download-server-copy]").count() > 0 && await rm.count() > 0, "…then Download offers the server's copy, and (to an admin) Remove");
      await rm.click().catch(() => {});
      ok(await waitFor(page, () => fetch("/api/tv/server-library/ids").then((r) => r.json()).then((j) => j.ids.vvvvvvvvvv2 === undefined || null), null, { timeout: 15000 }).catch(() => false), "…and Remove takes it off the server");
      await noError("YouTube Download");
    }
    // (0.2.319, the owner at 12:17) a YouTube video's description even when its lookup is slow, and its Related videos
    {
      const rp = await ctx.newPage();
      const rerrs = []; rp.on("pageerror", (e) => rerrs.push(String(e)));
      // (the lookup takes 6 s: the page goes on after 4 s with what the lists said, and the description comes after)
      await rp.route("**/api/tv/watch/vvvvvvvvvv1", async (r) => { await new Promise((ok) => setTimeout(ok, 6000)); await r.continue(); });
      await rp.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      ok(await rp.waitForFunction(() => [...document.querySelectorAll("main")].some((m) => /About First Video/.test(m.innerText)), null, { timeout: 25000 }).then(() => true, () => false),
        "the new look: a YouTube video's description shows even when its lookup takes longer than the page waits");
      const rel = rp.locator("[data-ui=youtube-related] [data-ui=youtube-related-video][data-id=vvvvvvvvvv2] a");
      await rel.waitFor({ timeout: 15000 }).catch(() => {});
      ok(await rel.count() === 1 && /#\/item\/video:vvvvvvvvvv2$/.test(await rel.getAttribute("href") || "")
        && !(await rp.locator("[data-ui=youtube-related-video][data-id=vvvvvvvvvv1]").count()),
        "the new look: a YouTube video's page lists its Related videos (YouTube's suggestions, not itself), each opening its page");
      const relLine = await rp.locator("[data-ui=youtube-related-video][data-id=vvvvvvvvvv2]").innerText().catch(() => "");
      ok(/Fake Channel · 1\.2K views · .*ago/.test(relLine),
        "the new look: each Related video says its channel, views and age, as today's Up next (" + relLine.replace(/\s+/g, " ") + ")");
      ok(!rerrs.length, "the new look's description and Related: no page errors (" + rerrs.slice(0, 2).join(" | ") + ")");
      await rp.close();
    }
    // Your playlists as the YouTube library's filters (0.2.226), after its lists
    {
      const pid = await page.evaluate(() => fetch("/api/tv/playlists", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "Roadie mix", videos: [{ type: "video", id: "vvvvvvvvvv1", title: "First Video", channel: { name: "Fake Channel", id: "UCfakechannel00000000001" }, duration: 300 }] }) })
        .then((r) => r.json()).then((d) => d.id));
      await page.goto(BASE + "/next/#/discover/view:yt:all?genre=" + encodeURIComponent("Roadie mix"));
      await page.reload();   // (the page keeps the playlists 2 minutes)
      ok(await page.waitForFunction(() => /Roadie mix/.test(document.body?.innerText || "") && /First Video/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 15000 }).then(() => true, () => false),
        "the new look: your playlists as the YouTube library's filters");
      await noError("YouTube in Discover, your playlist");
      // (0.2.317, the owner's g2) your playlist's page: Edit playlist from it there; move, take out, Rename, Delete
      {
        const pl = () => page.evaluate((pid) => fetch(`/api/tv/playlists/${pid}`).then((r) => r.ok ? r.json() : null), pid);
        const order = async () => ((await pl())?.items || []).map((v) => v.id).join();
        await page.evaluate((pid) => fetch(`/api/tv/playlists/${pid}`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ add: ["vvvvvvvvvv2", "vvvvvvvvvv3"].map((id, i) => ({ type: "video", id, title: `Video ${i + 2}`, channel: { name: "Fake Channel", id: "UCfakechannel00000000001" }, duration: 60 })) }) }), pid);
        const edit = page.locator("[data-ui=youtube-playlists][data-name=edit-playlist]");
        await edit.waitFor({ timeout: 15000 });
        await edit.click();
        await page.waitForFunction((pid) => location.hash === `#/playlists/${pid}`, pid, { timeout: 15000 });
        const rows = page.locator(`[data-ui=playlist-page][data-id='${pid}'] [data-ui=playlist-video]`);
        await page.waitForFunction(() => document.querySelectorAll("[data-ui=playlist-page] [data-ui=playlist-video]").length === 3, null, { timeout: 15000 });
        ok(/Roadie mix/.test(await page.locator("[data-ui=playlist-page]").innerText()), "the new look: Edit playlist on your playlist in YouTube's library opens its page, with its videos");
        await rows.nth(0).locator("[data-name=playlist-down]").click();
        let o = ""; for (let i = 0; i < 30 && (o = await order()) !== "vvvvvvvvvv2,vvvvvvvvvv1,vvvvvvvvvv3"; i++) await page.waitForTimeout(300);
        ok(o === "vvvvvvvvvv2,vvvvvvvvvv1,vvvvvvvvvv3", "the new look's playlist: Move down moves a video down one, on the server (" + o + ")");
        await page.waitForFunction(() => document.querySelector("[data-ui=playlist-page] [data-ui=playlist-video]")?.dataset.id === "vvvvvvvvvv2", null, { timeout: 10000 });
        await rows.nth(2).locator("[data-name=playlist-top]").click();
        for (let i = 0; i < 30 && (o = await order()) !== "vvvvvvvvvv3,vvvvvvvvvv2,vvvvvvvvvv1"; i++) await page.waitForTimeout(300);
        ok(o === "vvvvvvvvvv3,vvvvvvvvvv2,vvvvvvvvvv1", "the new look's playlist: Move to the top (" + o + ")");
        await page.waitForFunction(() => document.querySelector("[data-ui=playlist-page] [data-ui=playlist-video]")?.dataset.id === "vvvvvvvvvv3", null, { timeout: 10000 });
        await page.locator("[data-ui=playlist-page] [data-ui=playlist-video][data-id=vvvvvvvvvv2] [data-name=playlist-remove]").click();
        for (let i = 0; i < 30 && (o = await order()) !== "vvvvvvvvvv3,vvvvvvvvvv1"; i++) await page.waitForTimeout(300);
        await page.waitForFunction(() => document.querySelectorAll("[data-ui=playlist-page] [data-ui=playlist-video]").length === 2, null, { timeout: 10000 });
        ok(o === "vvvvvvvvvv3,vvvvvvvvvv1", "the new look's playlist: Remove takes a video out, on the server and the page (" + o + ")");
        await page.locator("[data-ui=playlist-page] [data-name=playlist-rename]").click();
        await page.locator("[data-ui=playlist-page] input[name=playlist-name]").fill("Roadie mix two");
        await page.locator("[data-ui=playlist-page] [data-name=playlist-rename-save]").click();
        await page.waitForFunction(() => /Roadie mix two/.test(document.querySelector("[data-ui=playlist-page]")?.innerText || ""), null, { timeout: 10000 });
        ok((await pl())?.name === "Roadie mix two", "the new look's playlist: Rename, on the server and the page");
        await noError("your playlist's page");
        await page.locator("[data-ui=playlist-page] [data-name=playlist-delete]").click();
        ok(!!(await pl()), "the new look's playlist: Delete asks once more before it deletes");
        await page.locator("[data-ui=playlist-page] [data-name=playlist-delete][data-armed]").click();
        await page.waitForFunction(() => location.hash === "#/playlists", null, { timeout: 10000 });
        ok(!(await pl()), "the new look's playlist: Delete it for good deletes it, and Your playlists opens");
        await page.waitForFunction(() => !!document.querySelector("[data-ui=playlists-page]"), null, { timeout: 10000 });
        ok(!(await page.locator("[data-ui=playlists-page] [data-ui=playlist-link]", { hasText: "Roadie mix" }).count()), "…without it");
      }
      await page.evaluate((pid) => fetch(`/api/tv/playlists/${pid}`, { method: "DELETE" }), pid);
    }
    // YouTube's own search in the new look (0.2.245): Search YouTube in its library, videos alone, never movies or shows (N31)
    {
      await page.goto(BASE + "/next/#/discover/view:yt:all");
      await page.reload();
      await page.locator("[data-ui=search-youtube]").click();
      await page.waitForURL((u) => u.hash.startsWith("#/search") && u.hash.includes("in=youtube"), { timeout: 15000 });
      await page.locator("input[data-ui=search-input], [data-ui=search-input] input").first().fill("Test");
      // (all of it waited for together: the first try once read the page between YouTube's row and the rest)
      const ytAlone = await page.waitForFunction(() => {
        const main = document.querySelector("main")?.innerText || "";
        return /First Video/.test(document.querySelector("[data-row='search:youtube']")?.textContent || "")
          && /Search YouTube/.test([...document.querySelectorAll("h1")].map((h) => h.textContent).join(" ")) && /Second Video/.test(main);
      }, null, { timeout: 20000 }).then(() => true, () => false);
      await page.waitForTimeout(1500);
      const main = await page.$eval("main", (m) => m.innerText).catch(() => "");
      ok(ytAlone && !/Test Movie|Test Show/.test(main) && !(await page.$("[data-row='search:people'], [data-row='search:movies']")),
        "the new look: Search YouTube from its library finds videos alone, never movies or shows");
      await page.waitForURL((u) => /q=Test/.test(u.hash) && u.hash.includes("in=youtube"), { timeout: 10000 });
      await noError("YouTube's own search");
      await page.goto(BASE + "/next/#/search?in=titles&q=Test");
      await page.waitForFunction(() => /Test Movie/.test(document.body?.innerText || ""), null, { timeout: 15000 });
      ok(!/First Video/.test(await page.$eval("main", (m) => m.innerText).catch(() => "")), "…and Movies and shows still finds no YouTube");
    }
    // YouTube channels' and playlists' pages in the new look (0.2.246): their videos, Subscribe, from a video's page and the search
    {
      const CH = "UCfakechannel00000000001";
      const subbed = () => page.evaluate((ch) => fetch("/api/tv/subscriptions").then((r) => r.json()).then((d) => d.channels.some((c) => c.id === ch && c.encore)), CH);
      const was = await subbed();
      await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      const link = page.locator("[data-ui=channel-link]");
      await link.waitFor({ timeout: 20000 });
      ok(/Fake Channel/.test(await link.innerText()), "the new look: a YouTube video's page links its channel");
      await link.click();
      await page.waitForURL((u) => u.hash === "#/item/ytchannel:" + CH, { timeout: 15000 });
      const vids = page.locator("[data-ui=section][data-name=collection]");
      // (any title's h1: from a video's page its player stays on, small, and that page's title comes first)
      await page.waitForFunction(() => [...document.querySelectorAll("h1[data-ui=item-title]")].some((h) => /Fake Channel/.test(h.textContent))
        && /First Video/.test(document.querySelector("[data-ui=section][data-name=collection]")?.textContent || ""), null, { timeout: 20000 });
      ok(/Videos/.test(await vids.innerText()) && !(await page.$("[data-name=collection] [data-ui=pill-tabs]"))
        && !(await page.$('button[aria-label="Add favourite"], button[aria-label="Mark watched"]')),
        "the new look: a YouTube channel's page lists its videos, with no heart, watched mark or kind tabs");
      ok(await page.waitForFunction(() => /@fake · 1\.0K subscribers/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 10000 }).then(() => true, () => false),
        "the new look: a channel's page says its subscribers as today's (1.0K, not 1K)");
      let far = false;
      for (let i = 0; i < 12 && !far; i++) {
        await page.evaluate(() => [...document.querySelectorAll("[data-ui=section][data-name=collection] a")].pop()?.scrollIntoView());
        far = await page.waitForFunction(() => /Upload (8\d|9\d|1[0-2]\d)(?!\d)/.test(document.querySelector("[data-ui=section][data-name=collection]")?.textContent || ""), null, { timeout: 2500 }).then(() => true, () => false);
      }
      ok(far, "…and its next pages from YouTube as you near the end (past Upload 80)");
      const sub = page.locator("[data-ui=youtube-channel] [data-name=subscribe]");
      await sub.click();
      await waitFor(page, ([ch, on]) => fetch("/api/tv/subscriptions").then((r) => r.json()).then((d) => d.channels.some((c) => c.id === ch && c.encore) === on), [CH, !was]);
      ok(true, "the new look's channel page: Subscribe " + (was ? "(off)" : "(on)") + " on Encore's subscriptions");
      await sub.click();
      await waitFor(page, ([ch, on]) => fetch("/api/tv/subscriptions").then((r) => r.json()).then((d) => d.channels.some((c) => c.id === ch && c.encore) === on), [CH, was]);
      const belled = () => page.evaluate((ch) => fetch("/api/me").then((r) => r.json()).then((d) => (d.settings?.tv_bells || []).includes(ch)), CH);
      const bellWas = await belled();
      const bell = page.locator("[data-ui=youtube-channel] [data-name=bell]");
      await bell.click();
      await waitFor(page, ([ch, on]) => fetch("/api/me").then((r) => r.json()).then((d) => (d.settings?.tv_bells || []).includes(ch) === on), [CH, !bellWas]);
      ok(true, "the new look's channel page: its Bell (its new videos as alerts)");
      await page.waitForFunction((on) => document.querySelector("[data-ui=youtube-channel] [data-name=bell]")?.getAttribute("aria-pressed") === String(on), !bellWas, { timeout: 10000 });
      await bell.click();
      await waitFor(page, ([ch, on]) => fetch("/api/me").then((r) => r.json()).then((d) => (d.settings?.tv_bells || []).includes(ch) === on), [CH, bellWas]);
      await noError("a YouTube channel's page");
      // (0.2.271) its playlists as a row on its page, and its Shorts as a page of its own
      const plRow = await page.waitForFunction(() => /Fake Playlist/.test(document.querySelector("[data-row='sub-collections']")?.textContent || ""), null, { timeout: 20000 }).then(() => true, () => false);
      ok(plRow && /Playlists/.test(await page.locator("[data-row='sub-collections']").innerText()), "the new look: a YouTube channel's page has its playlists as a row");
      // (from a fresh page: the video played above stays small, its page's channel link a second one)
      await page.goto("about:blank");
      await page.goto(BASE + `/next/#/item/ytchannel:${CH}`);
      await page.locator("[data-ui=youtube-channel] [data-name=channel-shorts]").waitFor({ timeout: 20000 });
      await Promise.all([page.waitForURL((u) => decodeURIComponent(u.hash) === `#/item/ytchannel:${CH}:shorts`, { timeout: 15000 }),
        page.locator("[data-ui=youtube-channel] [data-name=channel-shorts]").click()]);
      // (the channel's page can linger as it goes: any of the pages' sections)
      const shorts = await page.waitForFunction(() => [...document.querySelectorAll("h1[data-ui=item-title]")].some((h) => /Fake Channel · Shorts/.test(h.textContent))
        && [...document.querySelectorAll("[data-ui=section][data-name=collection]")].some((c) => /First Video/.test(c.textContent)), null, { timeout: 20000 }).then(() => true, () => false);
      ok(shorts && /Fake Channel/.test(await page.locator("[data-ui=channel-link]").innerText().catch(() => "")), "the new look: a YouTube channel's Shorts, a page of its own linking its channel");
      await noError("a YouTube channel's Shorts");
      // (0.2.272) its videos Oldest first: a page of its own (YouTube has no such list: the server reverses its uploads)
      await page.goto("about:blank");
      await page.goto(BASE + `/next/#/item/ytchannel:${CH}:oldest`);
      const oldest = await page.waitForFunction(() => [...document.querySelectorAll("h1[data-ui=item-title]")].some((h) => /Fake Channel · Oldest first/.test(h.textContent))
        && /Upload 129(?!\d)/.test(document.querySelector("[data-ui=section][data-name=collection]")?.innerText || "")
        && !/First Video/.test(document.querySelector("[data-ui=section][data-name=collection]")?.textContent || ""), null, { timeout: 20000 }).then(() => true, () => false);
      ok(oldest, "the new look: a YouTube channel's videos, Oldest first" + (oldest ? "" : " (" + (await page.locator("[data-ui=section][data-name=collection] a").first().innerText().catch(() => "none")) + ")"));
      await noError("a YouTube channel's videos, oldest first");
      // (0.2.315, the owner's g2) Subscriptions, today's Library → Subscriptions: your channels, Import and Export
      {
        const others = ["UCotherchannel0000000001", "UCfeatured00000000000001"];
        const follows = () => fetch("/api/tv/subscriptions").then((r) => r.json()).then((d) => d.channels.filter((c) => c.encore).map((c) => c.id));
        const before = await page.evaluate(follows);
        await page.goto("about:blank");
        await page.goto(BASE + "/next/#/subscriptions");
        await page.locator("[data-ui=subscriptions] [data-name=subs-import]").waitFor({ timeout: 20000 });
        const csv = "Channel Id,Channel Url,Channel Title\r\n" + others.map((id, i) => `${id},http://www.youtube.com/channel/${id},"Imported ${i}"`).join("\r\n") + "\r\n";
        await page.setInputFiles("[data-name=subs-import-file]", { name: "subscriptions.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
        const shown = await page.waitForFunction((others) => others.every((id) => document.querySelector(`[data-ui=subs-channels] [data-ui=subs-channel][data-id='${id}']`)),
          others, { timeout: 15000 }).then(() => true, () => false);
        ok(shown && (await page.evaluate(follows)).filter((id) => others.includes(id)).length === 2,
          "the new look: Subscriptions, Import (a Google Takeout subscriptions.csv) follows its channels, and the page shows them");
        const exp = await page.evaluate(() => fetch(document.querySelector("[data-name=subs-export]").getAttribute("href")).then((r) => r.text()));
        ok(/^Channel Id,Channel Url,Channel Title/.test(exp) && others.every((id) => exp.includes(id)), "the new look: Subscriptions, Export gives them back as a CSV");
        await noError("Subscriptions");
        await page.click(`[data-ui=subs-channel][data-id='${others[0]}']`);
        ok(await page.waitForFunction((id) => decodeURIComponent(location.hash) === `#/item/ytchannel:${id}`, others[0], { timeout: 10000 }).then(() => true, () => false),
          "the new look: Subscriptions, a channel opens its page");
        for (const id of others.filter((id) => !before.includes(id)))
          await page.evaluate((id) => fetch("/api/tv/subscriptions", { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ channel: { id, title: "x" }, on: false }) }), id);
      }
      // (0.2.314, the owner's g2) its search, its Related channels and an admin's Record live streams, as today's
      await page.goto("about:blank");
      await page.goto(BASE + `/next/#/item/ytchannel:${CH}`);
      const chq = page.locator("[data-ui=channel-search] input");
      await chq.waitFor({ timeout: 20000 });
      await chq.fill("Upload 12");
      await chq.press("Enter");
      const found = await page.waitForFunction((CH) => decodeURIComponent(location.hash) === `#/item/ytchannel:${CH}:search:Upload+12`
        && [...document.querySelectorAll("h1[data-ui=item-title]")].some((h) => /Fake Channel · “Upload 12”/.test(h.textContent))
        && /Upload 12(?!\d)/.test(document.querySelector("main")?.innerText || "") && /Upload 129/.test(document.querySelector("main")?.innerText || "")
        && !/Upload 11(?!\d)|First Video/.test(document.querySelector("main")?.innerText || ""), CH, { timeout: 20000 }).then(() => true, () => false);
      ok(found, "the new look: a YouTube channel's search, its matching videos on a page of their own (" + decodeURIComponent(await page.evaluate(() => location.hash)) + ")");
      await noError("a YouTube channel's search");
      await page.goto("about:blank");
      await page.goto(BASE + `/next/#/item/ytchannel:${CH}`);
      await page.locator("[data-ui=youtube-channel] [data-name=channel-related]").click({ timeout: 20000 });
      const rel = await page.waitForFunction((CH) => decodeURIComponent(location.hash) === `#/item/ytchannel:${CH}:related`
        && [...document.querySelectorAll("[data-row='sub-collections']")].some((r) => /Related channels/.test(r.textContent) && /Featured Friend/.test(r.textContent)), CH, { timeout: 20000 }).then(() => true, () => false);
      ok(rel, "the new look: a YouTube channel's Related channels, a page of their own");
      await noError("a YouTube channel's Related channels");
      await page.goto("about:blank");
      await page.goto(BASE + `/next/#/item/ytchannel:${CH}`);
      await page.locator("[data-ui=youtube-channel] [data-name=channel-record]").click({ timeout: 20000 });
      ok(await waitFor(page, (CH) => fetch("/api/tv/admin/live").then((r) => r.json()).then((d) => d.channels.some((c) => c.id === CH)), CH),
        "the new look: an admin's Record live streams on a channel's page, as today's");
      // (0.2.337) Settings → Account → Live recording: the channel's row, and its Stop recording takes it off
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/admin/live");
      const liveRow = page.locator(`[data-ui=live-channels] [data-name=live-${CH}]`);
      ok(await liveRow.waitFor({ timeout: 20000 }).then(() => true, () => false), "the new look: Live recording lists the channel being recorded");
      await liveRow.locator("[data-name=live-remove]").click();
      ok(await waitFor(page, (CH) => fetch("/api/tv/admin/live").then((r) => r.json()).then((d) => !d.channels.some((c) => c.id === CH)), CH),
        "the new look: Live recording's Stop recording takes the channel off, on the server");
      await noError("Live recording");
      // (a fresh page: a new hash alone keeps that video playing small, its page and channel link still there)
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/item/ytlist:PLfakeplaylist01");
      await page.waitForFunction(() => [...document.querySelectorAll("h1[data-ui=item-title]")].some((h) => /Fake Playlist/.test(h.textContent))
        && /Second Video/.test(document.querySelector("[data-ui=section][data-name=collection]")?.textContent || ""), null, { timeout: 20000 });
      ok(/Fake Channel/.test(await page.locator("[data-ui=channel-link]").innerText()), "the new look: a YouTube playlist's page, its videos and its channel");
      // (0.2.346) a YouTube link another app hands the app (#/open?u=…, MainActivity's linkIn): the new look opens it, as
      // today's openLink: a channel by its @handle (its id from the server), a playlist, a video from its time, a search;
      // anything else says so and goes Home. Today's page, opened at one with the new look on, hands it over.
      const opens = async (link, want, name) => {
        await page.goto("about:blank");
        await page.goto(BASE + "/next/#/open?u=" + encodeURIComponent(link));
        const got = await page.waitForFunction((want) => new RegExp(want).test(decodeURIComponent(location.hash)), want, { timeout: 20000 })
          .then(() => true, () => false);
        ok(got, `the new look: a YouTube link handed over opens ${name} (${link} → ${decodeURIComponent(await page.evaluate(() => location.hash))})`);
      };
      await opens("https://www.youtube.com/@fake", `^#/item/ytchannel:${CH}$`, "its channel, by its handle");
      await opens("https://m.youtube.com/playlist?list=PLfakeplaylist01", "^#/item/ytlist:PLfakeplaylist01$", "its playlist");
      await opens("https://youtu.be/vvvvvvvvvv1?t=30", "^#/play/video:vvvvvvvvvv1\\?.*start=30000", "its video, from its time");
      await opens("https://www.youtube.com/results?search_query=Test", "^#/search\\?.*q=Test.*in=youtube", "a YouTube search");
      await opens("https://example.com/watch?v=vvvvvvvvvv1", "^#/$", "Home, for a link it can't open");
      ok(/isn't a link Encore TV can open/.test(await page.locator("[data-sonner-toaster]").innerText().catch(() => "")),
        "…and says it isn't a link Encore TV can open");
      await page.goto("about:blank");
      await page.goto(BASE + "/#/");
      await page.evaluate(() => localStorage.setItem("encore.newLook", "1"));
      await page.goto("about:blank");
      await page.goto(BASE + "/#/open?u=" + encodeURIComponent("https://www.youtube.com/channel/" + CH));
      const handed = await page.waitForURL((u) => u.pathname === "/next/" && decodeURIComponent(u.hash) === "#/item/ytchannel:" + CH, { timeout: 20000 })
        .then(() => true, () => false);
      ok(handed, "today's page, opened at a YouTube link with the new look on, hands it to the new look (" + page.url() + ")");
      await page.evaluate(() => { for (const k of ["encore.newLook", "encore.next.appPlayer", "encore.newLook.tries"]) localStorage.removeItem(k); });
      await noError("a YouTube link handed over");
      // (0.2.347) the new look as a screen your phones play on (lib/encore/screen.ts), as today's page is one: listed
      // for the profile's phones under this device's name; a phone's Play plays in the new look's player in a browser,
      // and in the app goes through today's page (#/from-phone), as the new look's own Play does there; Stop stops it
      for (const inApp of [false, true]) {
        const where = inApp ? "in the app" : "in a browser";
        // (0.2.352: Second Video, put in the queue for the browser pass's Next, out again, as the checks after expect)
        await page.evaluate(() => fetch("/api/tv/queue", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "remove", id: "vvvvvvvvvv2" }) }));
        const sctx = await browser.newContext({ storageState: await ctx.storageState() });
        if (inApp) await sctx.addInitScript(FAKE);
        await sctx.addInitScript(() => { localStorage.setItem("tv.screen", "true"); localStorage.setItem("tv.screenName", JSON.stringify("New look screen")); });
        const np = await sctx.newPage();
        const nerrs = [];
        np.on("pageerror", (e) => nerrs.push(String(e)));
        if (inApp) { await np.goto(BASE + "/#/"); await np.waitForFunction(() => !!window.state?.me || !!document.querySelector("#topbar:not([hidden])"), null, { timeout: 20000 }).catch(() => {}); }
        // (its phones' event stream open before a phone sends anything: sent sooner, a Play went to today's page's stream,
        // gone with it, as GitHub's slower runs showed)
        const listening = np.waitForResponse((r) => r.url().includes("/api/tv/screens/events"), { timeout: 20000 }).catch(() => null);
        await np.goto(BASE + "/next/#/");
        await listening;
        await np.waitForFunction(() => !!localStorage.getItem("tv.screenId"), null, { timeout: 20000 });
        const sid = await np.evaluate(() => JSON.parse(localStorage.getItem("tv.screenId")));
        ok(await waitFor(page, (sid) => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.some((x) => x.id === sid && x.name === "New look screen")), sid, { timeout: 20000 }),
          `the new look ${where}: a screen your phones see, by this device's name`);
        const cmd = (body) => page.evaluate(([sid, body]) => fetch(`/api/tv/screens/${sid}/command`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body) }).then((r) => r.status), [sid, body]);
        if (!inApp) {
          // (0.2.348) Type with your phone: a box open here is open on the phone's remote; what's typed fills it, Enter
          // searches; with none open, Search opens for it
          await np.goto(BASE + "/next/#/search?in=youtube");
          await np.locator("input[data-ui=search-input], [data-ui=search-input] input").first().focus({ timeout: 20000 });
          ok(await waitFor(page, (sid) => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.some((x) => x.id === sid && x.text?.field && x.text.kind === "search")), sid, { timeout: 15000 }),
            "the new look as a screen: a text box open on it is open on the phone's remote (Type with your phone)");
          const field = await np.evaluate(() => document.activeElement?.dataset?.tt);
          await cmd({ cmd: "type", text: "Tes", field });
          await cmd({ cmd: "type", text: "Test", field, enter: true });
          ok(await np.waitForFunction(() => /q=Test/.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false),
            `the new look as a screen: typed on the phone, into its box, and Enter searches (${decodeURIComponent(await np.evaluate(() => location.hash))})`);
          await np.goto(BASE + "/next/#/history");
          await np.waitForTimeout(1500);
          await cmd({ cmd: "type", text: "Fake" });
          ok(await np.waitForFunction(() => location.hash.startsWith("#/search") && [...document.querySelectorAll("input[data-ui=search-input], [data-ui=search-input] input")].some((i) => i.value === "Fake"), null, { timeout: 15000 }).then(() => true, () => false),
            "the new look as a screen: typed on the phone with no box open, Search opens with it");
        }
        const sent = await cmd({ cmd: "play", video: { id: "vvvvvvvvvv1", title: "First Video", type: "video", channel: { name: "Fake Channel", id: CH } }, at: 5 });
        if (!inApp) {
          const playing = await np.waitForFunction(() => /^#\/play\/video:vvvvvvvvvv1\?.*start=5000/.test(decodeURIComponent(location.hash)), null, { timeout: 20000 }).then(() => true, () => false);
          ok(sent === 200 && playing, `the new look ${where}: a phone's Play plays it in the new look's player, from the phone's time (${decodeURIComponent(await np.evaluate(() => location.hash))})`);
          // (0.2.351) …and says what it plays: the phone's remote sees what it put on, where it is and playing; its Pause
          // and a jump work the player's video (a video with no SponsorBlock marks, from the start: the fake ones are 6 s)
          const nowOf = () => page.evaluate((sid) => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.find((x) => x.id === sid)?.state || null), sid);   // (what it reports: the remote's state)
          const seen = async (test, ms = 15000) => { const end = Date.now() + ms; let n = null;
            while (Date.now() < end) { n = await nowOf(); if (n && test(n)) return n; await np.waitForTimeout(200); } return n; };
          const vid = () => np.evaluate(() => [...document.querySelectorAll("video")].filter((v) => v.currentSrc || v.src).map((v) => ({ t: v.currentTime, p: v.paused }))[0] || null);
          await np.waitForFunction(() => !/^#\/play\//.test(location.hash), null, { timeout: 15000 }).catch(() => {});   // (the first one played to its end)
          // (0.2.352) Second Video in your own queue, which a video's Up next takes first, for the phone's Next below: on a
          // whole run every suggestion of Old Muxed Video is watched by then (First and Second Video; Up next skips watched
          // ones), so Next had nowhere to go. After the new look's 15 s copy of the queue, so its Up next reads it afresh
          await np.evaluate(() => fetch("/api/tv/queue", { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ op: "add", video: { type: "video", id: "vvvvvvvvvv2", title: "Second Video" } }) }));
          await np.waitForTimeout(15500);
          await cmd({ cmd: "play", video: { id: "mmmmmmmmmm1", title: "Old Muxed Video", type: "video", channel: { name: "Fake Channel", id: CH } }, at: 0 });
          await np.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && !v.paused && v.currentTime > 0.2), null, { timeout: 20000 }).catch(() => {});
          const told = await seen((n) => n.video?.id === "mmmmmmmmmm1" && n.playing, 3000);
          ok(told?.video?.title === "Old Muxed Video" && told.playing && told.dur > 5,
            `the new look ${where}: the phone sees what it put on playing there (${JSON.stringify(told)?.slice(0, 160)}, ${JSON.stringify(await vid())})`);
          await cmd({ cmd: "pause" });
          const paused = await seen((n) => n.video?.id === "mmmmmmmmmm1" && !n.playing);
          ok(paused && !paused.playing && (await vid())?.p === true,
            `the new look ${where}: the phone's Pause pauses its player, and the phone sees it paused (${JSON.stringify(paused)?.slice(-60)}, ${JSON.stringify(await vid())})`);
          await cmd({ cmd: "seek", at: 3 });
          const moved = await seen((n) => n.video?.id === "mmmmmmmmmm1" && n.pos >= 2.9 && n.pos < 3.5);
          const v3 = await vid();
          ok(moved && moved.pos >= 2.9 && moved.pos < 3.5 && v3 && Math.abs(v3.t - 3) < 0.3, `the new look ${where}: the phone's jump moves its player (${JSON.stringify(moved)?.slice(-60)}, ${JSON.stringify(v3)})`);
          // (0.2.357) a phone's Play of what already plays there starts it again from the phone's time, as today's page
          // (its page's address was the same, so nothing happened and it played on to its end)
          await cmd({ cmd: "play", video: { id: "mmmmmmmmmm1", title: "Old Muxed Video", type: "video", channel: { name: "Fake Channel", id: CH } }, at: 1 });
          const again = await np.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && !v.paused && v.currentTime >= 0.9 && v.currentTime < 2.5),
            null, { timeout: 10000, polling: 50 }).then(() => true, () => false);
          ok(again && /^#\/play\/video:mmmmmmmmmm1\b/.test(decodeURIComponent(await np.evaluate(() => location.hash))),
            `the new look ${where}: a phone's Play of the video playing there plays it again from the phone's time (${JSON.stringify(await vid())})`);
          // (0.2.352) the remote's Next is the player's own: this video's Up next (Second Video: First Video is watched)
          await cmd({ cmd: "next" });
          ok(await np.waitForFunction(() => /^#\/play\/video:vvvvvvvvvv2\b/.test(decodeURIComponent(location.hash)), null, { timeout: 15000 }).then(() => true, () => false),
            `the new look ${where}: the phone's Next plays the player's next (${decodeURIComponent(await np.evaluate(() => location.hash))})`);
          await cmd({ cmd: "stop" });
          ok(await np.waitForFunction(() => !/^#\/play\//.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false),
            `the new look ${where}: a phone's Stop leaves the player (${await np.evaluate(() => location.hash)})`);
          // (0.2.359) a movie there: the phone's remote lists its subtitles (and sound tracks) and picks one there, as with
          // the TV app (the screen's state: tracks)
          await cmd({ cmd: "play", video: { type: "addon", id: "a:movie:tt0000001", item: "tt0000001", kind: "movie", title: "Test Movie" }, at: 0 });
          const listed = await seen((n) => n.video?.id === "a:movie:tt0000001" && n.tracks?.text?.length > 0, 30000);
          ok(listed?.tracks?.text?.length > 0 && Array.isArray(listed.tracks.audio),
            `the new look ${where}: the phone's remote has a movie's subtitles to pick from (${JSON.stringify(listed?.tracks)?.slice(0, 200)})`);
          if (listed?.tracks?.text?.length) {
            const want = listed.tracks.textOff ? 0 : -1;
            await cmd({ cmd: "tracks", kind: "text", pick: want });
            const picked = await seen((n) => want === -1 ? n.tracks?.textOff === true : n.tracks?.text?.[0]?.on === true && !n.tracks.textOff);
            ok(want === -1 ? picked?.tracks?.textOff === true : picked?.tracks?.text?.[0]?.on === true,
              `the new look ${where}: subtitles picked on the phone are on there (${want === -1 ? "off" : listed.tracks.text[0].label}: ${JSON.stringify(picked?.tracks)?.slice(0, 200)})`);
            // (0.2.362) the remote's Subtitles with no pick opens the player's own menu there, as today's page
            await cmd({ cmd: "tracks", kind: "text" });
            ok(await np.waitForFunction(() => [...document.querySelectorAll("[role=menu]")].some((m) => m.offsetParent !== null && /Off/.test(m.textContent)), null, { timeout: 8000 }).then(() => true, () => false),
              `the new look ${where}: the phone's Subtitles opens the player's own Subtitles menu there`);
            await np.keyboard.press("Escape");
          }
          // (0.2.361) the sleep timer there, from the phone (and the player's own Sleep timer menu): 15 minutes is told
          // back; at the end of this one, it pauses on a black screen when the movie ends, and a button brings it back
          await cmd({ cmd: "sleep", value: "15" });
          const sl = await seen((n) => n.sleep?.mode === "time", 8000);
          ok(sl?.sleep?.left > 880 && sl.sleep.left <= 900, `the new look ${where}: the phone's Sleep timer, 15 minutes, told back (${JSON.stringify(sl?.sleep)})`);
          ok(await np.locator("[data-name=sleep]").count() > 0, `the new look ${where}: the player has a Sleep timer menu`);
          await cmd({ cmd: "sleep", value: "end" });
          const dark = await np.waitForSelector("[data-ui=sleep-dark]", { timeout: 30000 }).then(() => true, () => false);
          const vNow = await vid();
          ok(dark && (!vNow || vNow.p), `the new look ${where}: Sleep at the end of this one: it ends paused on a black screen (${JSON.stringify(vNow)}, ${decodeURIComponent(await np.evaluate(() => location.hash))})`);
          await np.keyboard.press("Enter");
          ok(await np.waitForFunction(() => !document.querySelector("[data-ui=sleep-dark]"), null, { timeout: 5000 }).then(() => true, () => false),
            `the new look ${where}: …and a button brings the screen back`);
          await cmd({ cmd: "stop" });
          await np.waitForFunction(() => !/^#\/play\//.test(location.hash), null, { timeout: 15000 }).catch(() => {});
          // (0.2.362) a phone's Hold, then its Play of something else: its Stop puts back what was on, where it was and
          // paused as it was, as today's page ("Casting ended: back to what was on"); a Stop after that leaves the player
          await cmd({ cmd: "play", video: { id: "mmmmmmmmmm1", title: "Old Muxed Video", type: "video", channel: { name: "Fake Channel", id: CH } }, at: 2 });
          await np.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && !v.paused && v.currentTime > 2.2), null, { timeout: 20000 }).catch(() => {});
          await cmd({ cmd: "pause" });
          await np.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && v.paused), null, { timeout: 10000 }).catch(() => {});
          const was = await vid();
          await cmd({ cmd: "hold" });
          await cmd({ cmd: "play", video: { id: "vvvvvvvvvv2", title: "Second Video", type: "video", channel: { name: "Fake Channel", id: CH } }, at: 0 });
          const other = await np.waitForFunction(() => /^#\/play\/video:vvvvvvvvvv2\b/.test(decodeURIComponent(location.hash))
            && [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && !v.paused), null, { timeout: 20000 }).then(() => true, () => false);
          await cmd({ cmd: "stop" });
          const back = await np.waitForFunction(() => /^#\/play\/video:mmmmmmmmmm1\b/.test(decodeURIComponent(location.hash)), null, { timeout: 15000 }).then(() => true, () => false);
          await np.waitForTimeout(2500);
          const vBack = await vid();
          ok(other && back && was && vBack?.p === true && Math.abs(vBack.t - Math.floor(was.t)) < 1.5,
            `the new look ${where}: a phone's Stop puts back what was on before it, where it was, paused (${JSON.stringify(was)} → ${JSON.stringify(vBack)}, ${decodeURIComponent(await np.evaluate(() => location.hash))})`);
          ok(/back to what was on/.test(await np.locator("[data-sonner-toaster]").innerText().catch(() => "")), `the new look ${where}: …and says Casting ended: back to what was on`);
          await cmd({ cmd: "stop" });
          ok(await np.waitForFunction(() => !/^#\/play\//.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false),
            `the new look ${where}: …and a Stop after that leaves the player (${await np.evaluate(() => location.hash)})`);
          // (0.2.362) what plays there though no phone put it on: a phone's remote opened on it (its hello) sees it, as
          // today's page tells it
          await np.goto(BASE + "/next/#/play/video:mmmmmmmmmm1");
          await np.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && !v.paused), null, { timeout: 20000 }).catch(() => {});
          await cmd({ cmd: "hello" });
          const own = await seen((n) => n.video?.id === "mmmmmmmmmm1", 8000);
          ok(own?.video?.title === "Old Muxed Video", `the new look ${where}: a phone's remote sees what plays there though it didn't put it on (${JSON.stringify(own)?.slice(0, 160)})`);
          await cmd({ cmd: "stop" });
          await np.waitForFunction(() => !/^#\/play\//.test(location.hash), null, { timeout: 15000 }).catch(() => {});
          // (0.2.363) the new look casts too: a title's Play on lists the profile's screens, and the one picked plays it
          // (as today's Cast to a screen, then the title); its remote opens
          await page.goto(BASE + "/next/#/item/movie:tt0000001");
          await page.locator("[data-ui=item-action][data-name=play-on]").first().click({ timeout: 20000 });
          await page.locator("[data-ui=dialog][data-name=screens] [data-ui=screen]", { hasText: "New look screen" }).first().click({ timeout: 15000 });
          await page.locator("[data-name=screen-play-mine]").click({ timeout: 1500 }).catch(() => {});   // (0.2.420: it asks if the screen still says it plays the last one)
          ok(await np.waitForFunction(() => /^#\/play\/movie:tt0000001\b/.test(decodeURIComponent(location.hash)), null, { timeout: 20000 }).then(() => true, () => false),
            `the new look ${where}: a title's Play on, from the new look on another device, plays it here (${decodeURIComponent(await np.evaluate(() => location.hash))})`);
          await page.locator("[data-ui=screen-remote] [data-name=remote-leave]").click({ timeout: 10000 }).catch(() => page.keyboard.press("Escape"));   // (0.2.419: closing it alone would go on casting)
          await cmd({ cmd: "stop" });
          await np.waitForFunction(() => !/^#\/play\//.test(location.hash), null, { timeout: 15000 }).catch(() => {});
        } else {
          const handed = await np.waitForFunction(() => location.pathname === "/" && location.hash === "#/watch/vvvvvvvvvv1"
            && window.__fake?.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1" && l[1].startMs === 5000), null, { timeout: 20000 }).then(() => true, () => false);
          ok(sent === 200 && handed, `the new look ${where}: a phone's Play goes to today's page, which plays it in the app's player from the phone's time (${np.url()})`);
          ok(await waitFor(page, (sid) => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.some((x) => x.id === sid && x.now?.video?.id === "vvvvvvvvvv1")), sid, { timeout: 20000 }),
            `the new look ${where}: …and the phone sees it playing there, on the same screen`);
          await cmd({ cmd: "stop" });
          await np.waitForTimeout(1500);
        }
        ok(!nerrs.length, `the new look ${where} as a screen: no page errors (${nerrs.slice(0, 3).join(" | ")})`);
        await sctx.close();
      }
      await page.goto(BASE + "/next/#/search?in=youtube&q=Test");
      await page.waitForFunction(() => { const r = document.querySelector("[data-row='search:youtube-lists']")?.textContent || "";
        return /Fake Channel/.test(r) && /Fake Playlist/.test(r); }, null, { timeout: 20000 });
      ok(true, "the new look: YouTube's search has its channels and playlists too");
      // (0.2.330) a round channel card with no picture: its name centred, not cut by the circle ("ke Channel")
      const roundName = await page.waitForFunction(() => [...document.querySelectorAll("[data-row='search:youtube-lists'] [data-ui=artwork-fallback]")]
        .find((x) => /Fake Channel/.test(x.textContent) && x.closest(".rounded-full"))?.className || false, null, { timeout: 8000 }).then((h) => h.jsonValue(), () => null);
      ok(roundName === null || (/items-center/.test(roundName) && /text-center/.test(roundName)),
        "the new look: a round channel card without its picture shows its name centred (" + (roundName === null ? "its picture loaded" : roundName) + ")");
      // (0.2.322) a YouTube video's card as today's: channel · views · age under its title, its length (or LIVE, or when
      // a stream starts) in its corner; found with the side-by-side pictures
      await page.waitForFunction(() => [...document.querySelectorAll("[data-row='search:youtube'] [data-ui=poster-card]")].some((c) =>
        /First Video/.test(c.textContent) && /Fake Channel · 1.2K views · .*ago/.test(c.querySelector("[data-ui=poster-card-subtitle]")?.textContent || "")
        && /^\d+:\d\d$/.test(c.querySelector("[data-ui=video-corner][data-kind=length]")?.textContent || "")), null, { timeout: 20000 });
      ok(true, "the new look: a YouTube video's card says its channel, views and age, and its length in the corner");
      // (0.2.327) a live stream's card says how long ago it started too, as today's (found with the side-by-side pictures)
      await page.waitForFunction(() => [...document.querySelectorAll("[data-row='search:youtube'] [data-ui=poster-card]")].some((c) =>
        /Live Now/.test(c.textContent) && /Fake Channel · 1.2K views · .*ago/.test(c.querySelector("[data-ui=poster-card-subtitle]")?.textContent || "")),
        null, { timeout: 20000 });
      ok(true, "the new look: a live stream's card says its age too, as today's");
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/");
      const corner = (row, kind) => page.waitForFunction(([row, kind]) =>
        !!document.querySelector(`[data-row='${row}'] [data-ui=video-corner][data-kind=${kind}]`), [row, kind], { timeout: 20000 }).then(() => true, () => false);
      ok(await corner("yt-live", "live") && await corner("yt-upcoming", "starts"),
        "the new look: Home's Live now cards say LIVE, and Coming up live's say when they start, as today's");
      // (0.2.322) search's channels and playlists say their subscribers, and channel and videos, under the card
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/search?in=youtube&q=Test");
      ok(await page.waitForFunction(() => { const r = document.querySelector("[data-row='search:youtube-lists']")?.innerText || "";
        return /1,000 subscribers/.test(r) && /Fake Channel • 2 videos/.test(r); }, null, { timeout: 20000 }).then(() => true, () => false),
        "the new look: YouTube's search says a channel's subscribers and a playlist's videos under their cards, as today's");
      // (0.2.323) a channel's card is round, a playlist's isn't, as today's
      ok(await page.evaluate(() => {
        const card = (kind) => [...document.querySelectorAll("[data-row='search:youtube-lists'] [data-ui=poster-card]")]
          .find((a) => decodeURIComponent(a.getAttribute("href") || "").includes(kind + ":"));
        const ch = card("ytchannel"), pl = card("ytlist");
        return !!ch && ch.hasAttribute("data-round") && (() => { const f = ch.querySelector("[data-ui=poster-card-image]"); return parseFloat(getComputedStyle(f).borderTopLeftRadius) >= f.offsetWidth / 2; })()
          && !!pl && !pl.hasAttribute("data-round");
      }), "the new look: YouTube's search shows a channel's card round, a playlist's not, as today's");
      // (0.2.322) a video's page: channel · views · age under its name (not as a tagline), as today's watch page
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      // (0.2.323) with its channel's subscribers and its likes, as today's watch page
      ok(await page.waitForFunction(() => /Fake Channel · 1\.0K subscribers · 1\.2K views · .*ago · 10 likes/.test(document.querySelector("[data-ui=item-video-line]")?.textContent || "")
        && !document.querySelector("[data-ui=item-tagline]"), null, { timeout: 20000 }).then(() => true, () => false),
        "the new look: a YouTube video's page says its channel and subscribers, views, age and likes under its name: "
        + await page.evaluate(() => document.querySelector("[data-ui=item-video-line]")?.textContent || "(none)"));
      // (0.2.323) a picture that fails to load is hidden (its frame shows), not the browser's broken-picture mark
      ok(await page.waitForFunction(() => {
        const imgs = [...document.querySelectorAll("[data-ui=youtube-related-video] img")];
        return imgs.length > 0 && imgs.every((i) => i.complete && (i.naturalWidth > 0 || getComputedStyle(i).visibility === "hidden"));
      }, null, { timeout: 15000 }).then(() => true, () => false),
        "the new look: Related videos' thumbnails that don't load are hidden, not broken-picture marks");
      // (0.2.322) Recent searches: one list for today's page and the new look
      await page.goto(BASE + "/#/");
      await page.waitForFunction(() => typeof store !== "undefined" && typeof ukey === "function" && !!state.me, null, { timeout: 20000 });
      const recentHad = await page.evaluate(() => { const was = store.get(ukey("recentSearches"), []);
        store.set(ukey("recentSearches"), ["dogs on skateboards", ...was]); return was; });
      await page.goto(BASE + "/next/#/");
      ok(await page.waitForFunction(() => [...document.querySelectorAll("[data-name=home-recent-search]")].some((b) => b.textContent.trim() === "dogs on skateboards"),
        null, { timeout: 20000 }).then(() => true, () => false), "the new look: Home's Recent searches are today's page's too");
      await page.goto(BASE + "/#/");
      await page.waitForFunction(() => typeof store !== "undefined" && !!state.me, null, { timeout: 20000 });
      await page.evaluate((was) => store.set(ukey("recentSearches"), was), recentHad);
      // (0.2.312) YouTube's search: All, Videos, Channels and Playlists, and More results, as today's search page
      const rowText = (r) => document.querySelector(`[data-row='${r}']`)?.textContent || "";
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/search?in=youtube&q=Test");
      const filt = async (f) => {
        await page.locator(`[data-ui=youtube-filters] [data-name=yt-filter-${f}]`).click({ timeout: 20000 });
        return page.waitForFunction(([f, r]) => {
          const t = (n) => document.querySelector(`[data-row='${n}']`)?.textContent || "";
          const lists = document.querySelector("[data-row='search:youtube-lists']");   // (a playlist's card names its channel too, 0.2.322)
          const hrefs = [...(lists?.querySelectorAll("a[href]") || [])].map((a) => decodeURIComponent(a.getAttribute("href")));
          const has = { ch: hrefs.some((h) => h.includes("ytchannel:")), pl: hrefs.some((h) => h.includes("ytlist:")), v: /First Video/.test(t("search:youtube")) };
          return (f === "all" ? !/[?&]f=/.test(location.hash) : location.hash.includes("f=" + f)) && JSON.stringify(has) === JSON.stringify(r);
        }, [f, { channels: { ch: true, pl: false, v: false }, playlists: { ch: false, pl: true, v: false }, videos: { ch: false, pl: false, v: true }, all: { ch: true, pl: true, v: true } }[f]],
        { timeout: 15000 }).then(() => true, () => false);
      };
      ok(await filt("channels"), "the new look: YouTube's search, Channels only (" + await page.evaluate(rowText, "search:youtube-lists") + ")");
      ok(await filt("playlists"), "the new look: YouTube's search, Playlists only");
      ok(await filt("videos"), "the new look: YouTube's search, Videos only");
      ok(await filt("all"), "the new look: YouTube's search, All again");
      await page.goto("about:blank");   // (a new hash alone keeps the words in the box)
      await page.goto(BASE + "/next/#/search?in=youtube&q=many");
      // (0.2.418, the audit's y6: the results are a grid, as today's, and its second page comes as its end nears; a
      // grid draws only the cards near the screen, so its cells are counted)
      const ytVids = () => page.evaluate(() => document.querySelectorAll("[data-row='search:youtube'] [data-ui=card-grid] > *").length);
      await page.locator("[data-row='search:youtube'] [data-ui=card-grid] a[href*='video:']").first().waitFor({ timeout: 20000 });
      const first = await ytVids();
      await page.evaluate(() => document.querySelector("[data-ui=youtube-more]")?.scrollIntoView());
      await page.waitForFunction(() => !document.querySelector("[data-name=yt-more]")
        && document.querySelectorAll("[data-row='search:youtube'] [data-ui=card-grid] > *").length === 40, null, { timeout: 15000 }).catch(() => {});
      const after = await ytVids();
      ok(first === 20 && after === 40, `(0.2.418) the new look: YouTube's search is a grid, and YouTube's second page comes as you reach its end (${first} then ${after})`);
      {   // (0.2.418, the audit's y6) recent searches kept on every search; Home's box suggests; Subscriptions from the library; drag in a playlist
        await page.waitForTimeout(2600);   // (a search is kept once its words have stood a moment)
        await page.goto("about:blank");
        await page.goto(BASE + "/next/#/");
        const y6Recent = await page.locator("[data-ui=home-recent] [data-name=home-recent-search]", { hasText: /^many$/ }).first().waitFor({ timeout: 20000 }).then(() => true, () => false);
        ok(y6Recent, "(0.2.418) the new look: a search is kept in Recent searches without a result being clicked");
        await page.fill("[data-ui=home-search] [data-name=home-search]", "cat");
        const y6Hints = await page.waitForFunction(() => { const h = [...document.querySelectorAll("[data-ui=home-suggestions] [data-name=home-suggestion]")].map((b) => b.innerText.trim()); return h.length ? h.join() : null; }, null, { timeout: 10000 }).then((h) => h.jsonValue(), () => "");
        await page.locator("[data-ui=home-suggestions] [data-name=home-suggestion]").first().click({ timeout: 5000 }).catch(() => {});
        const y6Went = await page.waitForFunction(() => /#\/search\?/.test(location.hash) && /cat(%20|\+| )one/.test(decodeURIComponent(location.hash)) && /in=youtube/.test(location.hash), null, { timeout: 10000 }).then(() => true, () => false);
        ok(y6Hints === "cat one,cat two" && y6Went, `(0.2.418) the new look: Home's search box suggests as you type, and a suggestion searches YouTube for it (${y6Hints}, ${page.url()})`);
        await page.goto("about:blank");
        await page.goto(BASE + "/next/#/discover/view:yt:all");
        await page.locator("[data-ui=youtube-subscriptions][data-name=subscriptions]").click({ timeout: 20000 }).catch(() => {});
        ok(await page.waitForFunction(() => location.hash.startsWith("#/subscriptions"), null, { timeout: 10000 }).then(() => true, () => false),
          "(0.2.418) the new look: the YouTube library has a Subscriptions button (" + page.url() + ")");
        // a playlist's videos: dragged by the grip to another's place, on the server; each has its length
        const V = (id, title) => ({ type: "video", id, title, channel: { name: "Fake Channel", id: "UCfakechannel00000000001" }, duration: 65 });
        const y6List = await page.evaluate((videos) => fetch("/api/tv/playlists", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: "Roadie y6", videos }) }).then((r) => r.json()).then((d) => d.id), [V("vvvvvvvvvv1", "First Video"), V("vvvvvvvvvv2", "Second Video"), V("mmmmmmmmmm1", "Old Muxed Video")]);
        await page.goto("about:blank");
        await page.goto(BASE + "/next/#/playlists/" + y6List);
        const y6Order = () => page.evaluate((id) => fetch(`/api/tv/playlists/${id}`).then((r) => r.json()).then((d) => (d.items || []).map((v) => v.id).join()), y6List);
        const grip = page.locator("[data-ui=playlist-video][data-id=mmmmmmmmmm1] [data-name=playlist-drag]");
        await grip.waitFor({ timeout: 20000 }).catch(() => {});
        const y6Was = await y6Order();
        const y6Len = await page.locator("[data-ui=playlist-video][data-id=vvvvvvvvvv1] [data-ui=video-corner]").innerText().catch(() => "");
        const gb = await grip.boundingBox(), tb = await page.locator("[data-ui=playlist-video][data-id=vvvvvvvvvv1]").boundingBox();
        if (gb && tb) {
          await page.mouse.move(gb.x + gb.width / 2, gb.y + gb.height / 2);
          await page.mouse.down();
          await page.mouse.move(gb.x + gb.width / 2, tb.y + tb.height / 2 + 20, { steps: 6 });
          await page.mouse.move(gb.x + gb.width / 2, tb.y + tb.height / 2, { steps: 4 });
          await page.mouse.up();
        }
        let y6Now = ""; for (let i = 0; i < 30 && (y6Now = await y6Order()) === y6Was; i++) await page.waitForTimeout(300);
        ok(y6Was === "vvvvvvvvvv1,vvvvvvvvvv2,mmmmmmmmmm1" && y6Now === "mmmmmmmmmm1,vvvvvvvvvv1,vvvvvvvvvv2" && y6Len === "1:05",
          `(0.2.418) the new look's playlist: a video dragged by its grip takes the place it's dropped on, on the server, and each video shows its length (${y6Was} → ${y6Now}, "${y6Len}")`);
        await page.evaluate((id) => fetch(`/api/tv/playlists/${id}`, { method: "DELETE" }), y6List);
      }
      // (0.2.311) a playlist's Play all, as today's playlist page: its first video plays, Up next follows the playlist
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/item/ytlist:PLfakeplaylist01");
      await page.locator("[data-ui=youtube-playlist-actions] [data-name=play-all]:not([disabled])").click({ timeout: 20000 });
      await page.waitForFunction(() => /^#\/play\/video:vvvvvvvvvv1(\?|$)/.test(location.hash), null, { timeout: 15000 });
      const queue = await page.evaluate(() => JSON.parse(sessionStorage.getItem("encore.ytQueue") || "[]").map((v) => v.id).join());
      ok(queue === "vvvvvvvvvv1,vvvvvvvvvv2", "the new look: a YouTube playlist's Play all plays its first video, the playlist next in line (" + queue + ")");
      // (0.2.311) a video card's menu: Go to channel, Not interested (kept on the server, with Undo), Don't recommend
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/item/ytlist:PLfakeplaylist01");
      const hiddenVid = (want) => fetch("/api/tv/hidden").then((r) => r.json()).then((d) => d.video.some((v) => v.id === "vvvvvvvvvv2") === want);
      const vcard = page.locator("[data-ui=section][data-name=collection] a[href*='video:vvvvvvvvvv2']").first();
      await vcard.waitFor({ timeout: 20000 });
      await vcard.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
      const vnames = await waitFor(page, () => { const n = [...document.querySelectorAll("[data-ui=item-menu] [data-name]")].map((e) => e.dataset.name);
        return n.includes("not-interested") && n; });
      ok(vnames.includes("go-to-channel") && vnames.includes("dont-recommend"), "the new look: a YouTube video's menu has Go to channel, Not interested, Don't recommend (" + vnames.join() + ")");
      await page.click("[data-ui=item-menu] [data-name=not-interested]");
      ok(await waitFor(page, hiddenVid, true), "the new look: Not interested keeps it out of what's suggested, on the server");
      await page.locator("[data-sonner-toast] button", { hasText: "Undo" }).click({ timeout: 10000 });
      ok(await waitFor(page, hiddenVid, false), "the new look: and Undo takes that back");
      // (0.2.337) Hidden from For you (Settings → Account): what's hidden, each with Show again
      await page.evaluate(() => fetch("/api/tv/hidden", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video: { id: "vvvvvvvvvv2", title: "Second Video" } }) }));
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/hidden");
      const hidRow = page.locator("[data-ui=hidden-list][data-name=video] [data-name=hidden-vvvvvvvvvv2]");
      ok(await hidRow.waitFor({ timeout: 20000 }).then(() => true, () => false), "the new look: Hidden from For you lists the hidden video");
      await hidRow.locator("[data-name=show-again]").click();
      ok(await waitFor(page, hiddenVid, false) && await hidRow.waitFor({ state: "detached", timeout: 10000 }).then(() => true, () => false),
        "the new look: its Show again lets it be suggested again");
      await noError("a YouTube playlist's Play all and a video's menu");
    }
    // New for you in the new look (0.2.247): a bell with a dot while something's new; its page lists them and clears the dot
    {
      const fakeAlerts = { now: 2000, seen: 1000, unread: 1, items: [
        { key: "ep:a:series:tt0000002:2:3", kind: "episode", title: "Test Show", sub: "S2 E3 · Episode 3", thumb: null, link: "#/play/a%3Aseries%3Att0000002%3A2%3A3", at: 1500 },
        { key: "yt:vvvvvvvvvv2", kind: "video", title: "Fake Channel", sub: "Second Video", thumb: null, link: "#/watch/vvvvvvvvvv2", at: 900 },
        { key: "anime:1001:3", kind: "anime", title: "Fake Anime", sub: "Episode 3 is out", thumb: null, link: "#/anime/1001", kitsu: 1, at: 800 },
        { key: "week:1:2026-12-13", kind: "week", title: "Your week", sub: "2 h", thumb: null, link: "#/stats", at: 700 },
        { key: "lt:1:abcdefabcdef:1700000000", kind: "reminder", title: "Fake News at 6", sub: "Starting now", thumb: null, link: "#/play/lt%3A1%3Aabcdefabcdef", at: 600 }] };
      let seenAt = null;
      await page.route("**/api/tv/alerts", (r) => r.fulfill({ json: fakeAlerts }));
      await page.route("**/api/tv/alerts/seen", (r) => { seenAt = r.request().postDataJSON().at; r.fulfill({ json: { ok: true, seen: seenAt } }); });
      await page.goto(BASE + "/next/#/");
      await page.reload();
      await page.locator("[data-ui=alerts-dot]").first().waitFor({ timeout: 20000 });
      ok(true, "the new look: the bell has a dot while something's new");
      await page.locator("[data-name=alerts]:visible").first().click();
      await page.waitForFunction(() => location.hash === "#/alerts" && document.querySelectorAll("[data-ui=alert]").length === 5, null, { timeout: 15000 });
      const rows = await page.$$eval("[data-ui=alert]", (r) => r.map((x) => [x.getAttribute("href"), !!x.dataset.fresh, x.textContent.replace(/\s+/g, " ").trim()]));
      ok(rows[0][0].startsWith("#/item/series:tt0000002?") && rows[0][0].endsWith("&pick=episode:tt0000002:2:3") && rows[0][1] && /New ?New episode/.test(rows[0][2]) && /Test Show/.test(rows[0][2])
        && rows[1][0] === "#/item/video:vvvvvvvvvv2" && !rows[1][1] && rows[2][0] === "#/item/series:kitsu:1" && rows[3][0] === "#/stats"
        && rows[4][0] === "#/item/channel:lt:1:abcdefabcdef",
        "the new look: New for you, newest first, the new ones marked; each opens here (0.2.336): an episode on its versions, a video, an anime, Your week, a Live TV channel (" + JSON.stringify(rows) + ")");
      await page.locator("[data-ui=alerts-dot]").first().waitFor({ state: "detached", timeout: 10000 });
      ok(seenAt === 2000, "the new look's New for you: looking clears the dot (seen up to the server's now)");
      await noError("New for you");
      // (0.2.336) the new episode's alert: its show, on that episode's versions (Test Show S2 E3 in the fake addon)
      await page.locator("[data-ui=alert]").first().click();
      await page.locator("[data-ui=version-name]").first().waitFor({ timeout: 20000 });
      ok(/#\/item\/series:tt0000002\?/.test(page.url()) && (await page.locator("[data-ui=version-name]").count()) > 0,
        "the new look: a new episode's alert opens its versions, one press from playing");
      await page.keyboard.press("Escape");
      await page.unroute("**/api/tv/alerts/seen"); await page.unroute("**/api/tv/alerts");
    }
    // Cast to a screen in the new look (0.2.276, the owner's pick i5): your open screens and what each plays, in the
    // navigation; a screen opens its remote (the new look's own since 0.2.280: tried at the end)
    {
      const fakeScreens = { screens: [
        { id: "scrfake000000001", name: "Living room TV", since: 1, state: {}, now: { playing: true, video: { id: "vvvvvvvvvv1", title: "First Video" } } },
        { id: "scrfake000000002", name: "Bedroom TV (Kiddo)", since: 1, state: {}, now: null }] };
      let screensAnswer = fakeScreens;
      await page.route("**/api/tv/screens", (r) => r.fulfill({ json: screensAnswer }));
      await page.goto(BASE + "/next/#/");
      await page.reload();
      await page.locator("[data-name=screens]:not([data-ui=dialog]):visible").first().click({ timeout: 20000 });
      await page.waitForFunction(() => document.querySelectorAll("[data-ui=screens] [data-ui=screen]").length === 2, null, { timeout: 15000 });
      const castRows = await page.$$eval("[data-ui=screens] [data-ui=screen]", (r) => r.map((a) => [a.tagName, a.innerText.replace(/\s+/g, " ").trim()]));
      ok(castRows[0][0] === "BUTTON" && /Living room TV/.test(castRows[0][1]) && /Playing: First Video/.test(castRows[0][1])
        && /Bedroom TV \(Kiddo\)/.test(castRows[1][1]) && /Nothing playing/.test(castRows[1][1]),
        "the new look: Cast to a screen lists your screens and what each plays, each a button for its remote (" + JSON.stringify(castRows) + ")");
      await page.keyboard.press("Escape");
      await page.locator("[data-ui=screens]").waitFor({ state: "detached", timeout: 10000 });
      screensAnswer = { screens: [] };
      await page.locator("[data-name=screens]:not([data-ui=dialog]):visible").first().click();
      await page.locator("[data-ui=screens-none]").waitFor({ timeout: 15000 });
      ok(/Open Encore TV on your TV/.test(await page.locator("[data-ui=screens-none]").innerText()), "the new look: Cast to a screen with none open says how to add one");
      await page.keyboard.press("Escape");
      await noError("Cast to a screen");
      await page.unroute("**/api/tv/screens");
    }
    // Their Calendar in the new look (0.2.249): the shows you follow, each episode on the day it's out
    {
      const followed = await page.evaluate(() => fetch("/api/tv/addon/follows").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "series:tt0000002")));
      const follow = (on) => page.evaluate((on) => fetch("/api/tv/addon/follow", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: "tt0000002", on }) }), on);
      if (!followed) await follow(true);
      const cal = await page.evaluate(() => { const d = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);
        return fetch(`/api/tv/addon/calendar?from=${d(-3)}&to=${d(10)}`).then((r) => r.json()); });
      const ids = (cal.episodes || []).map((e) => e.id);
      ok(ids.includes("tt0000002:2:3") && ids.includes("tt0000002:2:4") && !ids.includes("tt0000002:1:1"),
        "the Calendar's episodes: a followed show's, out in those days (" + ids.join() + ")");
      ok(await page.evaluate(() => fetch("/api/tv/addon/calendar?from=2026-01-01&to=2026-06-01").then((r) => r.status)) === 400,
        "the Calendar's episodes: at most 62 days at a time");
      await page.goto(BASE + "/next/#/calendar");
      await page.waitForFunction(() => /Test Show/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 20000 });
      ok(await page.locator("[data-name=calendar]:visible").count() > 0, "the new look: the Calendar, in the navigation, has the shows you follow");
      // (an air date is a day, not midnight in London: the episode on its own day, with no time, wherever the browser is)
      const e3 = (cal.episodes || []).find((e) => e.id === "tt0000002:2:3");
      const airs = e3 && new Date(e3.released);
      if (airs && airs.getUTCMonth() === new Date().getMonth()) {
        const calText = await page.$eval("main", (m) => m.innerText.replace(/\s+/g, " "));
        ok(new RegExp("(^| )" + airs.getUTCDate() + " Test Show S02E03(?! ·)").test(calText),
          "the new look's Calendar: an episode on the day it's out, with no time (" + calText.slice(0, 200) + ")");
      }
      await noError("the Calendar");
      // (N34, the owner 2026-12-12) anime you're Watching too, its next episode at AniList's time (as the Kitsu show the
      // new look opens it as), and your Remind me's: a show's episode reminded though the show isn't followed
      await follow(false);
      const was = await page.evaluate(() => fetch("/api/tv/anime/1002").then((r) => r.json()).then((d) => d.anime.entry));
      const post = (url, body) => page.evaluate(([url, body]) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body) }).then((r) => r.status), [url, body]);
      await post("/api/tv/anime/list", { id: 1002, status: "CURRENT" });
      const remindSt = await post("/api/tv/reminders", { kind: "series", show: "tt0000002", season: 2, episode: 4 });
      const cal2 = await page.evaluate(() => { const d = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);
        return fetch(`/api/tv/addon/calendar?from=${d(-3)}&to=${d(10)}`).then((r) => r.json()); });
      const an = (cal2.episodes || []).find((e) => e.id === "kitsu:2:5"), ids2 = (cal2.episodes || []).map((e) => e.id);
      ok(an && an.show === "kitsu:2" && an.episode === 5 && /T\d\d:\d\d/.test(an.released) && Math.abs(Date.parse(an.released) - (Date.now() + 2 * 86400000)) < 3600000,
        "the Calendar: an anime you're Watching, its next episode at AniList's airing time, as its Kitsu show (" + JSON.stringify(an) + ")");
      ok(remindSt === 200 && ids2.includes("tt0000002:2:4") && !ids2.includes("tt0000002:2:3"),
        "the Calendar: a Remind me's episode, of a show not followed (only that one) (" + ids2.join() + ")");
      // (already on the Calendar: going to the same address doesn't load it again, so it showed what it had)
      await page.goto(BASE + "/next/#/calendar");
      await page.reload();
      const anDay = new Date(an ? Date.parse(an.released) : 0);
      if (anDay.getMonth() === new Date().getMonth()) {
        await page.waitForFunction(() => /Test Anime/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 20000 });
        ok(true, "the new look's Calendar: the anime you're Watching on it");
      }
      await noError("the Calendar with anime and Remind me's");
      await post("/api/tv/reminders", { kind: "series", show: "tt0000002", season: 2, episode: 4, remove: true });
      await post("/api/tv/anime/list", was ? { id: 1002, status: was.status } : { id: 1002, remove: true });
      if (followed) await follow(true);
    }
    await page.goto(BASE + "/next/#/");
    await page.waitForFunction(() => /Popular movies/.test(document.body?.innerText || ""), null, { timeout: 20000 });
    ok(!(await page.$("[data-ui=home-rows] [data-row='view:yt:all']")), "the new look's Home: YouTube's library isn't a row of the addon's there (YouTube's own rows are today's, 0.2.282)");
    // Anime in the new look (0.2.223): a library in Discover, your anime list's statuses, This season and Trending as its
    // filters; an anime opens as the addon's Kitsu show (a film as its film), so Play plays it as anime in the rows do
    await page.goto(BASE + "/next/#/discover/view:anime:all?genre=" + encodeURIComponent("This season"));
    await page.waitForFunction(() => /Anime/.test(document.querySelector("h1")?.textContent || "") && /Anime Film/.test(document.querySelector("main")?.innerText || "") && /Test Anime/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 15000 });
    await noError("Anime in Discover, This season");
    const animeLinks = await page.$$eval("main a[href]", (as) => as.map((a) => a.getAttribute("href")));
    ok(animeLinks.some((h) => /series:kitsu:1\b/.test(decodeURIComponent(h))) && animeLinks.some((h) => /movie:kitsu:3\b/.test(decodeURIComponent(h))),
      "the new look: an anime opens as its Kitsu show, an anime film as its film " + JSON.stringify(animeLinks.filter((h) => /kitsu/.test(decodeURIComponent(h)))));
    await page.goto(BASE + "/next/#/discover/view:anime:all");
    await page.waitForFunction(() => /Watching/.test(document.body?.innerText || "") && /Trending/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    ok(true, "the new look: Anime's filters are your list's statuses, This season and Trending");
    // (0.2.326, found with the side-by-side pictures) Anime, All: your list's anime airing this week, as today's tab
    {
      const airing = page.locator("[data-ui=anime-airing]");
      await airing.waitFor({ timeout: 15000 });
      const rows = (await airing.locator("[data-ui=anime-airing-row]").allInnerTexts()).map((x) => x.replace(/\s+/g, " ").trim());
      ok(rows.some((r) => /Trending Anime · Ep 3/.test(r)), "the new look's Anime: Airing this week, its time, name and episode, as today's tab (" + rows.join(" | ") + ")");
      await page.goto(BASE + "/next/#/discover/view:anime:all?genre=Trending");
      await page.waitForFunction(() => /Trending/.test(document.body?.innerText || ""), null, { timeout: 15000 });
      await page.waitForTimeout(500);
      ok(!(await page.locator("[data-ui=anime-airing]").count()), "the new look's Anime: Airing this week only under All");
      // its cards' corner, as today's: the next episode and when while it airs, else ★ its score (AniList's, so on
      // This season's and Trending's cards; your list's cards have neither, on today's page too)
      const corners = page.locator("[data-ui=video-corner][data-kind=anime]");
      await corners.first().waitFor({ timeout: 15000 });
      const said = (await corners.allInnerTexts()).map((x) => x.trim());
      ok(said.some((x) => /^★ \d/.test(x) || /^Ep \d+ /.test(x)), "the new look's Anime: a card's corner says ★ its score or its next episode, as today's (" + said.join(" | ") + ")");
      await page.goto(BASE + "/next/#/discover/view:anime:all");
    }
    // (0.2.338) Anime's Seasons, as today's tab: the season's anime, a format, the season before
    {
      await page.locator("[data-ui=anime-seasons-open]").click({ timeout: 15000 });
      await page.waitForFunction(() => location.hash.startsWith("#/anime/seasons"), null, { timeout: 10000 });
      const seasonCards = () => page.$$eval("[data-ui=anime-seasons] a[href]", (as) => [...new Set(as.map((a) => decodeURIComponent(a.getAttribute("href")))
        .filter((h) => /kitsu:/.test(h)).map((h) => h.replace(/.*\/item\//, "")))]);
      await page.waitForFunction(() => document.querySelectorAll("[data-ui=anime-seasons] a[href*='kitsu']").length > 1, null, { timeout: 20000 });
      const all = await seasonCards();
      ok(all.some((h) => /^series:kitsu:1$/.test(h)) && all.some((h) => /^movie:kitsu:3$/.test(h)), "the new look's Anime: Seasons, this season's anime as their shows and films (" + all.join() + ")");
      await page.locator("[aria-label=anime-format]").click();
      await page.getByRole("option", { name: "Film", exact: true }).click();
      await page.waitForFunction(() => location.hash.includes("format=MOVIE"), null, { timeout: 10000 });
      const films = await waitFor(page, () => { const h = [...new Set([...document.querySelectorAll("[data-ui=anime-seasons] a[href*='kitsu']")].map((a) => decodeURIComponent(a.getAttribute("href"))))];
        return h.length && h.every((x) => /movie:kitsu:/.test(x)) && h; });
      ok(films.length === 1, "the new look's Anime: Seasons by format (Film: " + films.join() + ")");
      const was = (await page.textContent("[data-ui=season-name]")).trim();
      await page.click("[data-name=season-prev]");
      const now = await waitFor(page, (was) => { const n = document.querySelector("[data-ui=season-name]")?.textContent.trim();
        return n && n !== was && location.hash.includes("season=") && location.hash.includes("format=MOVIE") && n; }, was);
      ok(true, `the new look's Anime: Seasons, the season before (${was} → ${now}), the format kept`);
      await noError("Anime's Seasons");
      await page.goto(BASE + "/next/#/discover/view:anime:all");
    }
    // (0.2.339) Anime, your list's Sort, as today's Your list: Last changed, Score, Title (the server's order)
    {
      const post = (b) => page.evaluate((b) => fetch("/api/tv/anime/list", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(b) }).then((r) => r.status), b);
      const had = {};
      for (const id of [1003, 1006]) had[id] = await page.evaluate((id) => fetch("/api/tv/anime/" + id).then((r) => r.json()).then((d) => d.anime.entry), id);
      await post({ id: 1003, status: "COMPLETED", score: 5 });
      await post({ id: 1006, status: "COMPLETED", score: 9 });
      const order = () => page.$$eval("main a[href]", (as) => [...new Set(as.map((a) => decodeURIComponent(a.getAttribute("href")))
        .map((h) => (h.match(/kitsu:(3|6)$/) || [])[1]).filter(Boolean))].join());
      const pick = async (name, hash) => {
        await page.locator("[aria-label=anime-sort]:visible").click();
        await page.getByRole("option", { name, exact: true }).click();
        await page.waitForFunction((h) => location.hash.includes(h), hash, { timeout: 10000 });
      };
      await page.goto(BASE + "/next/#/discover/view:anime:all");
      await page.reload();
      await page.locator("[aria-label=anime-sort]:visible").waitFor({ timeout: 15000 });
      await pick("Title", "asort=title");
      const byTitle = await waitFor(page, () => { const o = [...new Set([...document.querySelectorAll("main a[href]")].map((a) => decodeURIComponent(a.getAttribute("href")))
        .map((h) => (h.match(/kitsu:(3|6)$/) || [])[1]).filter(Boolean))].join(); return o === "3,6" && o; });
      ok(byTitle === "3,6", "the new look's Anime: your list by Title (Anime Film before Test Show (anime))");
      await pick("Score", "asort=score");
      const byScore = await waitFor(page, () => { const o = [...new Set([...document.querySelectorAll("main a[href]")].map((a) => decodeURIComponent(a.getAttribute("href")))
        .map((h) => (h.match(/kitsu:(3|6)$/) || [])[1]).filter(Boolean))].join(); return o === "6,3" && o; });
      ok(byScore === "6,3", "the new look's Anime: your list by Score, best first (" + (await order()) + ")");
      await page.goto(BASE + "/next/#/discover/view:anime:all?genre=Trending");
      await page.waitForFunction(() => /Trending/.test(document.body?.innerText || ""), null, { timeout: 15000 });
      await page.waitForTimeout(500);
      ok(!(await page.locator("[aria-label=anime-sort]:visible").count()), "the new look's Anime: no Sort for Trending (only your list)");
      await noError("Anime's Sort");
      for (const id of [1003, 1006]) await post(had[id] ? { id, status: had[id].status, score: had[id].score || 0 } : { id, remove: true });
      await page.goto(BASE + "/next/#/discover/view:anime:all");
    }
    // (0.2.355, the owner's s2) the new look's settings that follow you (Next episode's countdown, the subtitles' look,
    // ...) are the profile's, on every device: kept on the server (settings tv_web_prefs), not only on the device;
    // (0.2.356) its countdown is today's Next episode after (tv_next_wait)
    {
      const prior = (await page.evaluate(() => fetch("/api/me").then((r) => r.json()))).settings?.tv_web_prefs || {};
      const setPrefs = (p) => page.evaluate((p) => fetch("/api/me/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tv_web_prefs: p }) }).then((r) => r.status), p);
      const setWait = (w) => page.evaluate((w) => fetch("/api/me/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tv_next_wait: w }) }).then((r) => r.status), w);
      ok(await setPrefs({ ...prior, saved: "1", subtitleSize: "large" }) === 200 && await setPrefs("x") === 400 && await setPrefs({ ...prior, saved: "1", subtitleSize: "large" }) === 200,
        "the new look's settings: the profile keeps them (a map of names to texts only)");
      // (0.2.356) Next episode's countdown is today's Next episode after: 60 s set there
      await setWait(60);
      const { cookies } = await page.context().storageState();
      const other = await browser.newContext({ storageState: { cookies, origins: [] } });   // (another device: signed in, nothing kept)
      const op = await other.newPage();
      await op.goto(BASE + "/next/#/settings?tab=playback");
      const seen = await waitFor(op, () => { const k = Object.keys(localStorage).find((x) => x.startsWith("aiostreams-web-prefs:"));
        const d = k && JSON.parse(localStorage.getItem(k) || "null"); return d?.nextCountdown === "60" && d; }, null, { timeout: 20000 });
      ok(seen.subtitleSize === "large", "the new look's settings: another device has the profile's (large subtitles; Countdown 60 s, today's Next episode after)");
      // a change there is the profile's too
      const cdId = await waitFor(op, () => [...document.querySelectorAll("label")].find((l) => l.textContent.trim() === "Countdown")?.htmlFor);
      await op.locator(`[id="${cdId}"]`).click({ timeout: 15000 });
      await op.getByRole("option", { name: "10 seconds" }).click();
      const saved = await waitFor(page, () => fetch("/api/me").then((r) => r.json()).then((d) => d.settings?.tv_web_prefs?.nextCountdown === "10" && d.settings), null, { timeout: 15000 });
      ok(saved.tv_web_prefs.subtitleSize === "large" && saved.tv_next_wait === 10,
        "the new look's settings: changed on that device, kept on the profile, today's Next episode after too (Countdown 10 s)");
      // (0.2.358) …and today's Wait for me (0) is one of its choices too
      await op.locator(`[id="${cdId}"]`).click({ timeout: 15000 });
      await op.getByRole("option", { name: "Wait for me" }).click();
      ok(await waitFor(page, () => fetch("/api/me").then((r) => r.json()).then((d) => d.settings?.tv_next_wait === 0), null, { timeout: 15000 }).then(() => true, () => false),
        "the new look's settings: Countdown's Wait for me is today's Next episode after's");
      await other.close();
      await setPrefs(prior);
      await setWait(30);
    }
    // (0.2.365) the Theme page's colours take effect: a preset's accent and background are the page's, over Encore's own
    // (encore.css, `html:root, html.dark`, which beat the theme's `:root` alone, so a preset changed only the greys);
    // Default is Encore's own coral on near-black, and picking it takes the theme away
    {
      await page.goto(BASE + "/next/#/settings?tab=theme");
      await page.waitForSelector("[data-ui=theme-preset]", { timeout: 30000 });
      const colours = () => page.evaluate(() => { const cs = getComputedStyle(document.documentElement);
        return { brand: cs.getPropertyValue("--color-brand-500").trim(), bg: cs.getPropertyValue("--background").trim(), page: cs.backgroundColor,
          theme: !!document.querySelector("style[data-ui=theme-colors]"),
          picked: [...document.querySelectorAll("[data-ui=theme-preset][aria-pressed=true]")].map((b) => b.textContent.trim()).join() }; });
      const before = await colours();
      ok(before.brand === "255 77 90" && before.bg === "#0f0f10" && before.picked === "Default",
        `the new look's Theme: none picked is Encore's own colours, and Default says so (${JSON.stringify(before)})`);
      await page.locator("[data-ui=theme-preset]", { hasText: "Ocean" }).click();
      const ocean = await waitFor(page, () => { const cs = getComputedStyle(document.documentElement);
        return cs.getPropertyValue("--color-brand-500").trim() === "26 114 168" && { bg: cs.getPropertyValue("--background").trim(), page: cs.backgroundColor }; }, null, { timeout: 10000 })
        .catch(async () => colours());
      ok(ocean.bg === "#050a0d" && ocean.page === "rgb(5, 10, 13)", `the new look's Theme: a preset's accent and background are the page's (Ocean: ${JSON.stringify(ocean)})`);
      await page.locator("[data-ui=theme-preset]", { hasText: "Default" }).click();
      const back = await waitFor(page, () => getComputedStyle(document.documentElement).getPropertyValue("--color-brand-500").trim() === "255 77 90", null, { timeout: 10000 })
        .then(() => colours(), () => colours());
      ok(back.brand === "255 77 90" && back.bg === "#0f0f10" && !back.theme, `the new look's Theme: Default goes back to Encore's own (${JSON.stringify(back)})`);
      await noError("the Theme page's colours");
    }
    {   // (0.2.367, the owner: "The remote works on the player not the UI") the new look as a screen in the TV app: a
      // phone's arrows and OK move it while browsing (the page presses them, as a browser's; the app's made-up press
      // never moved it), and Back is still the app's own
      const kctx = await browser.newContext({ viewport: { width: 1920, height: 1080 }, isMobile: true, storageState: await ctx.storageState() });
      await kctx.addInitScript(FAKE);
      await kctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        window.__rk = []; window.EncoreTVAndroid.remoteKey = (k) => window.__rk.push(k);
        window.__pads = 0; const pads = navigator.getGamepads?.bind(navigator); navigator.getGamepads = () => { window.__pads++; return pads ? pads() : []; };
        localStorage.setItem("encore.newLook", "1"); localStorage.removeItem("encore.next.appPlayer");
        localStorage.setItem("tv.screen", "true"); localStorage.setItem("tv.screenName", JSON.stringify("Keys TV"));
      });
      const kp = await kctx.newPage();
      const listening = kp.waitForResponse((r) => r.url().includes("/api/tv/screens/events"), { timeout: 20000 }).catch(() => null);
      await kp.goto(BASE + "/next/#/");
      await listening;
      await kp.locator("[data-ui=tv-rail]").first().waitFor({ timeout: 20000 });
      await kp.waitForFunction(() => !!localStorage.getItem("tv.screenId"), null, { timeout: 20000 });
      const ksid = await kp.evaluate(() => JSON.parse(localStorage.getItem("tv.screenId")));
      const key = (k) => page.evaluate(([sid, k]) => fetch(`/api/tv/screens/${sid}/command`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cmd: "key", key: k }) }).then((r) => r.status), [ksid, k]);
      const focusOf = () => kp.evaluate(() => { const a = document.activeElement; return !a || a === document.body ? "" : a.outerHTML.slice(0, 120); });
      await kp.waitForTimeout(1500);
      const was = await focusOf();
      await key("down");
      const moved = await kp.waitForFunction((was) => { const a = document.activeElement; return !!a && a !== document.body && a.outerHTML.slice(0, 120) !== was; }, was, { timeout: 10000 })
        .then(() => true, () => false);
      ok(moved && !(await kp.evaluate(() => window.__rk.length)),
        `the new look in the TV app: a phone's Down moves it, pressed by the page, not the app (${JSON.stringify(await kp.evaluate(() => window.__rk))})`);
      await key("back");
      ok(await kp.waitForFunction(() => window.__rk.join() === "back", null, { timeout: 10000 }).then(() => true, () => false),
        "the new look in the TV app: a phone's Back is still the app's own");
      // (0.2.368, the owner: "The onn remote still doesn't work, except in the old view and the player") the new look in
      // the app never asks the web view for gamepads: once asked, the onn's own remote (a joystick to Android) has its
      // presses taken for the Gamepad API, not sent as keys
      ok(await kp.evaluate(() => window.__pads) === 0, `the new look in the TV app: never asks for gamepads, so a remote that says it's one still sends keys (${await kp.evaluate(() => window.__pads)} asks)`);
      await kctx.close();
      await noError("a phone's keys in the new look in the app");
    }
    {   // (0.2.369, the owner: back to a movie, "it chose a different version. Shouldn't encore know which version was
      // played last?") the new look keeps the version played and Play goes to it again, from the start too
      const vctx = await browser.newContext({ storageState: await ctx.storageState() });
      const vp = await vctx.newPage();
      const vs = (await (await vp.request.get(BASE + "/api/tv/addon/streams/movie/tt0000045")).json()).versions || [];
      const second = vs[1]?.v;
      await vp.goto(BASE + `/next/#/play/movie:tt0000045?source=${encodeURIComponent(second || "")}`);
      const played = await vp.waitForFunction(() => { const v = document.querySelector("video"); return !!v && v.currentTime > 0.5; }, null, { timeout: 30000 }).then(() => true, () => false);
      const kept = await vp.waitForFunction(() => /tt0000045/.test(localStorage.getItem("aiostreams-web-last-versions") || ""), null, { timeout: 10000 }).then(() => true, () => false);
      ok(vs.length >= 2 && played && kept, `the new look: the version played is kept (${vs.length} versions, played ${played}, kept ${kept})`);
      await vp.goto(BASE + "/next/#/item/movie:tt0000045");
      const again = vp.getByRole("button", { name: /^(Play|Resume)/ }).first();
      await again.waitFor({ timeout: 15000 });
      await Promise.all([vp.waitForURL((u) => u.hash.startsWith("#/play/movie") && u.hash.includes("tt0000045"), { timeout: 15000 }).catch(() => {}), again.click()]);
      const src = await vp.evaluate(() => new URLSearchParams(location.hash.split("?")[1] || "").get("source"));
      ok(!!second && src === second, `the new look: back to the movie, Play goes to the version played last, not the list's first (${src === second ? "the same" : src === vs[0]?.v ? "the first" : src})`);
      await vctx.close();
      await noError("the version played last");
    }
    {   // (0.2.370, the owner: back to a movie on their onn, the version picked had no working audio) in the TV app, a
      // version whose sound the device can't decode (TrueHD here, no decoder in the app's list) isn't picked by itself;
      // with a TrueHD decoder it is (this episode's first version is the TrueHD one)
      const vs = (await (await page.request.get(BASE + "/api/tv/addon/streams/series/tt0000002:1:3")).json()).versions || [];
      const picked = async (decoders) => {
        const sctx = await browser.newContext({ storageState: await ctx.storageState() });
        await sctx.addInitScript(FAKE);
        await sctx.addInitScript((d) => {
          window.EncoreTVAndroid.decoders = () => d;
          localStorage.setItem("encore.newLook", "1"); localStorage.removeItem("encore.next.appPlayer");
          localStorage.removeItem("aiostreams-web-last-versions");
        }, decoders);
        const sp = await sctx.newPage();
        const asked = sp.waitForRequest((r) => /\/api\/tv\/addon\/play\/series\/tt0000002(:|%3A)1(:|%3A)3\?v=/.test(r.url()), { timeout: 30000 })
          .then((r) => new URL(r.url()).searchParams.get("v"), () => null);
        await sp.goto(BASE + "/next/#/play/episode:tt0000002:1:3");
        const v = await asked;
        await sctx.close();
        return v;
      };
      const without = await picked("hevc:2160p60,h264:1080p60,ac3,eac3");
      const withIt = await picked("hevc:2160p60,h264:1080p60,ac3,eac3,truehd");
      const name = (v) => (v === vs[0]?.v ? "the TrueHD one" : v ? "another" : "none");
      ok(/TrueHD/i.test(vs[0]?.filename || vs[0]?.name || "") && without && without !== vs[0].v && withIt === vs[0].v,
        `the new look in the TV app: a version whose sound the device can't decode isn't picked by itself (no TrueHD decoder: ${name(without)}; with one: ${name(withIt)})`);
      await noError("a version whose sound the device can't decode");
    }
    {   // (0.2.371, the owner's y1: "I'd like some indication I've already seen a video, either based off YouTube itself or
      // encore") YouTube's cards: the bar for how far you got, a ✓ once watched in Encore, and one watched on YouTube itself
      // (what the server says is fixed here; the server's own part is tv_smoke_test's "seen: YouTube's watch history")
      const wctx = await browser.newContext({ storageState: await ctx.storageState() });
      await wctx.route(/\/api\/tv\/positions$/, (r) => r.request().method() === "GET"
        ? r.fulfill({ json: { positions: { vvvvvvvvvv2: { pos: 30, dur: 120 } } } }) : r.continue());
      await wctx.route(/\/api\/tv\/seen\?youtube=1$/, (r) => r.fulfill({ json: { ids: ["vvvvvvvvvv1"], youtube: ["mmmmmmmmmm1"] } }));
      const wp = await wctx.newPage();
      await wp.goto(BASE + "/next/#/search?in=youtube&q=Test");
      const marks = await waitFor(wp, () => {
        const card = (name) => [...document.querySelectorAll("[data-row='search:youtube'] [data-ui=poster-card]")].find((c) => c.textContent.includes(name));
        const of = (c) => !c ? "?" : c.querySelector("[data-ui=progress-bar]") ? "partway"
          : c.querySelector("[data-ui=watched-badge]") ? `watched:${c.querySelector("[data-ui=watched-badge]").dataset.from || ""}` : "none";
        const got = ["Second Video", "First Video", "Old Muxed Video", "Live Now"].map((n) => of(card(n)));
        return got.includes("?") || got[0] === "none" ? false : got;
      }, null, { timeout: 20000 }).catch(() => null);
      ok(marks?.join() === "partway,watched:encore,watched:youtube,none",
        `the new look: YouTube's cards mark how far you got, and videos watched in Encore or on YouTube (${marks?.join() ?? "no cards"})`);
      await wctx.close();
      await noError("YouTube's watched marks");
    }
    {   // (0.2.372, the owner's a3, a4 and a5 on the gaps page) the new look through the TV app's own player tells it what
      // today's page tells it: the profile's audio, picture size and Sound for the show, and this device's subtitle
      // timing; what's picked on the app's player comes back and is kept, and its "English from another version" asks
      const tracks = (b) => page.evaluate((b) => fetch("/api/tv/tracks", b ? { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(b) } : {}).then((r) => r.json()), b);
      const was = (await tracks()).items?.tt0000002 || null;
      await tracks({ items: { tt0000002: { audio: "ja", picture: "bars", sound: { mode: "night" } } } });
      const actx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await actx.addInitScript(FAKE);
      await actx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        localStorage.removeItem("aiostreams-web-last-versions");
      });
      const ap = await actx.newPage();
      const asked = [];
      ap.on("request", (r) => { if (/\/api\/tv\/addon\/borrow$/.test(r.url()) && r.method() === "POST") asked.push(r.postDataJSON()); });
      await ap.goto(BASE + "/next/#/play/episode:tt0000002:1:3");
      const play = await waitFor(ap, () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]).find((p) => /tt0000002/.test(p.id)), null, { timeout: 30000 }).catch(() => null);
      ok(play?.tracks?.remember?.audio === "ja" && play?.picture === "bars" && play?.sound?.mode === "night",
        `the new look through the TV app's player: it's told the show's audio, picture size and Sound picked before (${JSON.stringify({ t: play?.tracks, p: play?.picture, s: play?.sound })})`);
      const send = (m) => ap.evaluate((m) => window.__encoreTVNative(JSON.stringify(m)), { id: play?.id, ...m });
      await send({ type: "tracks", audio: "fr" });
      await send({ type: "picture", mode: "fill" });
      await send({ type: "subshift", ms: 1500 });
      const kept = await waitFor(page, async () => { const t = (await (await fetch("/api/tv/tracks")).json()).items?.tt0000002;
        return t?.audio === "fr" && t?.picture === "fill" ? t : false; }, null, { timeout: 10000 }).catch(() => null);
      const shift = await ap.evaluate(() => Object.entries(localStorage).filter(([k]) => /^tv\.u\d+:tv\.subshift$/.test(k)).map(([, v]) => Object.values(JSON.parse(v))).flat());
      ok(!!kept && shift.includes(1500),
        `the new look through the TV app's player: what's picked there is kept, the show's audio and picture size on the server, the subtitle timing on the device (${JSON.stringify(kept)}, ${JSON.stringify(shift)})`);
      const borrowing = ap.waitForRequest((r) => /\/api\/tv\/addon\/borrow$/.test(r.url()) && r.method() === "POST", { timeout: 10000 }).catch(() => null);
      await send({ type: "borrow" });
      await borrowing;
      ok(asked.some((b) => /tt0000002/.test(b?.item || "") && b.kind === "series" && !!b.v),
        `the new look through the TV app's player: its "English from another version" asks the server for it (${JSON.stringify(asked)})`);
      await actx.close();
      await tracks({ items: { tt0000002: was || { audio: "en", picture: "fit", sound: { mode: "off" } } } });   // (none can be taken away: the neutral ones)
      await noError("the TV app's player told the picks");
    }
    {   // (0.2.373, the owner's a1 and a2 on the gaps page) the new look through the TV app's own player: the app draws Up
      // next over its video (the page's card is under it), Play now there plays the next episode, and the app's ⏮
      // (a TV remote's CH−) goes to the one before
      const uctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await uctx.addInitScript(FAKE);
      await uctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      const up = await uctx.newPage();
      const plays = () => up.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1].id));
      await up.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      const first = await waitFor(up, () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]).find((p) => /tt0000002/.test(p.id))?.id, null, { timeout: 30000 }).catch(() => null);
      // (to near its end: a 5-minute episode, 20 s left)
      await up.evaluate(() => { window.__fake.P.dur = 300; window.__fake.P.pos = 280; });
      const card = await waitFor(up, () => window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).map((l) => l[1]).at(-1), null, { timeout: 15000 }).catch(() => null);
      ok(!!first && card?.id === first && /Next episode/.test(card.label) && !(await up.$("[data-ui=next-episode-card]")),
        `the new look through the TV app's player: the app draws Up next over its video, not the page (${JSON.stringify(card)})`);
      // (the fake's clock held from here: its 6-second episodes would play on by themselves)
      await up.evaluate((id) => { window.__fake.P.hold = true; window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "now" })); }, first);
      const moved = await up.waitForFunction(() => /tt0000002(:|%3A)1(:|%3A)3/.test(location.hash), null, { timeout: 20000 }).then(() => true, () => false);
      ok(moved, `the new look through the TV app's player: its Up next's Play now plays the next episode (${up.url()}; ${JSON.stringify(await plays())})`);
      await waitFor(up, () => window.__fake.log.filter((l) => l[0] === "play").some((l) => /tt0000002:1:3/.test(l[1].id)), null, { timeout: 20000 }).catch(() => null);
      // (pressed before the page knows the episode before, ⏮ starts this one again, as a TV remote's would: a slow run's
      // first press can land there, 0.2.400 and 0.2.403's Checks; pressed again, as a person would, until it goes back)
      let back = false;
      for (let i = 0; i < 5 && !back; i++) {
        await up.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "previous" })));
        back = await up.waitForFunction(() => /tt0000002(:|%3A)1(:|%3A)2/.test(location.hash), null, { timeout: 4000 }).then(() => true, () => false);
      }
      ok(back, `the new look through the TV app's player: its ⏮ (CH−) goes to the episode before (${up.url()})`);
      await uctx.close();
      await noError("the TV app's Up next and ⏮");
    }
    {   // (0.2.404, the owner: "the video never continues when I go back to browse for another video. I want that feature to
      // be default") the new look on a TV through the TV app's player: Back on its video leaves it playing in the corner
      // player; Play/Pause held goes to it, OK opens the player again, ✕ stops. (0.2.405: the app's video plays on out of
      // sight and the card shows its picture, as today's page on a TV: drawn in the corner, the onn box's picture froze)
      const mctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await mctx.addInitScript(FAKE);
      await mctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      const mp = await mctx.newPage();
      const lastOf = (name) => mp.evaluate((n) => window.__fake.log.filter((l) => l[0] === n).at(-1)?.[1], name);
      // (Play pressed on the page: a link typed in, or a hash set from outside, is a "replace" that stops it, 0.2.295)
      await mp.goto(BASE + "/next/#/item/movie:tt0000047");
      const mpPlay = mp.getByRole("button", { name: /^(Play|Resume)/ }).first();
      await mpPlay.waitFor({ timeout: 15000 });
      await mpPlay.click();
      const id = await waitFor(mp, () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]).find((p) => /tt0000047/.test(p.id))?.id, null, { timeout: 30000 }).catch(() => null);
      await mp.evaluate(() => { window.__fake.P.hold = true; });
      await waitFor(mp, () => window.__fake.log.filter((l) => l[0] === "showVideo").at(-1)?.[1] === true, null, { timeout: 10000 }).catch(() => {});
      await mp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
      const cornered = () => !/#\/play\//.test(location.hash) && !window.__fake.log.some((l) => l[0] === "stop")
        && !!document.querySelector("[data-ui=mini-player]")
        && window.__fake.log.filter((l) => l[0] === "showVideo").at(-1)?.[1] === false
        && !window.__fake.log.some((l) => l[0] === "videoCorner" && l[1])
        && !!document.querySelector("[data-ui=mini-player] [data-ui=mini-player-image]");
      ok(!!id && await waitFor(mp, cornered, null, { timeout: 15000 }).catch(() => false),
        `the new look on a TV: Back on the app's video leaves it playing out of sight, the corner card showing its picture (the app draws nothing there) (${mp.url()}; ${JSON.stringify(await mp.evaluate(() => [!!document.querySelector("[data-ui=mini-player]"), document.querySelector("[data-ui=mini-player]")?.getAttribute("style"), window.__fake.log.filter((l) => /^(showVideo|videoCorner|stop|play)$/.test(l[0])).map((l) => [l[0], l[0] === "play" ? l[1].id : l[1]])]))})`);
      await mp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "dock" })));
      ok(await waitFor(mp, () => document.activeElement?.dataset?.ui === "mini-player-title", null, { timeout: 5000 }).catch(() => false),
        "the new look on a TV: Play/Pause held while browsing goes to the corner player");
      await mp.keyboard.press("Enter");
      ok(await waitFor(mp, () => /#\/play\//.test(location.hash) && !document.querySelector("[data-ui=mini-player]")
        && window.__fake.log.filter((l) => l[0] === "showVideo").at(-1)?.[1] === true && !window.__fake.log.some((l) => l[0] === "stop"), null, { timeout: 10000 }).catch(() => false),
        `the new look on a TV: OK on the corner player opens the video again, where it was (${mp.url()}; ${JSON.stringify(await mp.evaluate(() => window.__fake.log.filter((l) => /^(showVideo|videoCorner|stop|play)$/.test(l[0])).map((l) => [l[0], l[0] === "play" ? l[1].id : l[1]])))})`);
      await mp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
      await waitFor(mp, cornered, null, { timeout: 15000 }).catch(() => {});
      await mp.locator("[data-ui=mini-player] [data-name=close]").click({ timeout: 10000 }).catch(() => {});
      ok(await waitFor(mp, () => window.__fake.log.some((l) => l[0] === "stop") && !document.querySelector("[data-ui=mini-player]"), null, { timeout: 10000 }).catch(() => false),
        "the new look on a TV: the corner player's ✕ stops the video");
      await mctx.close();
      await noError("the corner player on a TV");
    }
    {   // (0.2.405, the owner: "The reload button on the top of the app on the TV doesn't work. It just doesn't seem to
      // accept the click") "Your server updated"'s Reload: the remote's Up reached the toast itself, never its button, and
      // OK there did nothing; the toast is passed over for its buttons now (lib/input/focus.ts `ruledOut`)
      const rctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await rctx.addInitScript(FAKE);
      await rctx.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1"); });
      let ver = "0.2.400";
      await rctx.route(/\/api\/updates\?app=tv/, async (r) => {
        const res = await r.fetch(), j = await res.json();
        j.version = ver; j.seen = ver;
        await r.fulfill({ response: res, json: j });
      });
      const rp = await rctx.newPage();
      let loads = 0;
      rp.on("load", () => loads++);
      await rp.clock.install();
      await rp.goto(BASE + "/next/#/");
      await rp.waitForTimeout(4000);
      ver = "0.2.401";
      await rp.clock.fastForward("11:00");   // (it asks every 10 minutes)
      await rp.clock.runFor(2000).catch(() => {});
      const shown = await rp.waitForSelector("[data-sonner-toast] [data-action]", { timeout: 15000 }).then(() => true, () => false);
      const on = () => rp.evaluate(() => document.activeElement?.hasAttribute("data-action") && !!document.activeElement.closest("[data-sonner-toast]"));
      let reached = false;
      for (let i = 0; i < 6 && !reached; i++) {
        await rp.keyboard.press("ArrowUp");
        await rp.clock.runFor(300).catch(() => {});
        reached = await on();
      }
      ok(shown && reached, `the new look on a TV: "Your server updated"'s Reload is reached with the remote's Up (${shown}, ${await rp.evaluate(() => document.activeElement?.outerHTML.slice(0, 120))})`);
      const before = loads;
      await rp.keyboard.press("Enter");
      await rp.clock.runFor(3000).catch(() => {});
      for (let i = 0; i < 30 && loads === before; i++) await rp.waitForTimeout(200);
      ok(loads > before, "the new look on a TV: OK on it reloads the page");
      await rctx.close();
    }
    {   // (0.2.406, the owner: "It cannot seem to find a good episode ... and gets stuck playing and unplaying versions. I have
      // to force quit the app") every version failing in the TV app's player while still loading: the app says "playing"
      // through that first buffering, the page took it as started, and each start began its 3 tries again, round and
      // round. Now it tries at most 3 versions and stops with the failure.
      const fctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await fctx.addInitScript(FAKE);
      await fctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        window.__fake.P.failAll = true;
      });
      const fp = await fctx.newPage();
      await fp.goto(BASE + "/next/#/item/movie:tt0000001");
      const fPlay = fp.getByRole("button", { name: /^(Play|Resume)/ }).first();
      await fPlay.waitFor({ timeout: 15000 });
      await fPlay.click();
      const plays = () => fp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").length);
      await waitFor(fp, () => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 30000 }).catch(() => {});
      await fp.waitForTimeout(12000);
      const n1 = await plays();
      await fp.waitForTimeout(5000);
      const n2 = await plays();
      ok(n1 >= 1 && n1 <= 3 && n2 === n1, `the new look on a TV: every version failing while it loads, it tries at most 3 and stops, never round and round (${n1} then ${n2} plays)`);
      ok(await fp.evaluate(() => !!document.querySelector("[data-ui=player-error]") || /wouldn't play|failed/i.test(document.body.innerText)),
        "…and says it wouldn't play");
      await fctx.close();
    }
    {   // (0.2.408, the owner: "I don't see a spot for an app update with the new look") Settings → Encore TV app in the
      // Encore TV app: its version, a newer build from the server with what's new since, Update asks the app to install it
      const uctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await uctx.addInitScript(FAKE);
      await uctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        window.EncoreTVAndroid.appVersion = () => "1.0.150";
        window.EncoreTVAndroid.installUpdate = () => window.__fake.log.push(["installUpdate"]);
        localStorage.setItem("encore.newLook", "1");
      });
      let newer = true;
      await uctx.route("**/api/updates?app=tv", async (route) => {
        const r = await route.fetch(), d = await r.json();
        d.app = newer ? { versionCode: 152, versionName: "1.0.152", size: 1, changes: [
          { code: 152, name: "1.0.152", changes: ["Damaged files play on"] },
          { code: 151, name: "1.0.151", changes: ["A rebuild's line"] },
          { code: 150, name: "1.0.150", changes: ["What this app has already"] }] }
          : { versionCode: 150, versionName: "1.0.150", size: 1, changes: [] };
        await route.fulfill({ response: r, json: d });
      });
      const up = await uctx.newPage();
      await up.goto(BASE + "/next/#/settings?tab=encore-app");
      await up.getByText("Version 1.0.152 is ready").waitFor({ timeout: 15000 });
      const txt = await up.evaluate(() => document.body.innerText);
      ok(/Encore TV 1\.0\.150/.test(txt) && txt.includes("Damaged files play on") && txt.includes("A rebuild's line") && !txt.includes("What this app has already"),
        "the new look in the app: Settings → Encore TV app shows this app's version, the newer build and what's new since this one");
      await up.getByRole("button", { name: "Update" }).click();
      await waitFor(up, () => window.__fake.log.some((l) => l[0] === "installUpdate"), null, { timeout: 5000 });
      ok(true, "…and Update asks the app to download and install it");
      newer = false;
      await up.reload();
      await up.getByRole("button", { name: "Check for updates" }).waitFor({ timeout: 15000 });
      ok(await up.getByText("Up to date").isVisible(), "…up to date: says so, with Check for updates");
      await up.getByRole("button", { name: "Check for updates" }).click();
      await waitFor(up, () => window.__fake.log.some((l) => l[0] === "checkForUpdate"), null, { timeout: 5000 });
      ok(true, "…which asks the app to look");
      // a browser (no app) has no such section
      const bp = await ctx.newPage();
      await bp.goto(BASE + "/next/#/settings");
      await bp.getByText("About").first().waitFor({ timeout: 15000 });
      ok(!(await bp.evaluate(() => document.body.innerText.includes("Encore TV app"))), "…and a browser has no Encore TV app section");
      await bp.close();
      await uctx.close();
    }
    {   // (0.2.432, the audit's s1, second half) the rest of today's Account in the new look's Settings: the app's own
      // settings under its version (the server, app lock, alerts, the typing notification, the controls, the frame rate,
      // pause when the TV is off), the look of the app's player's subtitles, and the default Sound
      const more = (tv) => [(isTv) => {
        const B = window.EncoreTVAndroid, log = window.__fake.log, S = { lock: false, alerts: true, type: true, style: "standard", dim: "normal", off: true };
        B.isTV = () => isTv;
        B.appLockSupported = () => true;
        B.appLock = () => S.lock;
        B.setAppLock = (on) => { log.push(["setAppLock", on]); S.lock = on; setTimeout(() => window.__appLockDone && window.__appLockDone(on), 30); };
        B.alertsOn = () => S.alerts;
        B.setAlerts = (on) => { log.push(["setAlerts", on]); S.alerts = on; };
        B.typeNotifyOn = () => S.type;
        B.setTypeNotify = (on) => { log.push(["setTypeNotify", on]); S.type = on; };
        B.controlsStyle = () => S.style;
        B.setControlsStyle = (v) => { log.push(["setControlsStyle", v]); S.style = v; };
        B.controlsDim = () => S.dim;
        B.setControlsDim = (v) => { log.push(["setControlsDim", v]); S.dim = v; };
        B.pauseWhenTvOff = () => S.off;
        B.setPauseWhenTvOff = (on) => { log.push(["setPauseWhenTvOff", on]); S.off = on; };
        B.setCaptionStyle = (j) => log.push(["setCaptionStyle", JSON.parse(j)]);
        localStorage.setItem("encore.newLook", "1");
      }, tv];
      const logged = (p, name) => p.evaluate((n) => window.__fake.log.filter((l) => l[0] === n).map((l) => l[1]), name);
      const choose = async (p, name, text) => {
        await p.locator(`[data-name="${name}"] button`).first().click();
        await p.locator(`[role=option]:has-text("${text}")`).first().click();
      };
      const sw = (p, name) => p.locator(`[data-name="${name}"] button[role=switch]`).first();
      // a phone's app
      const pctx = await browser.newContext({ viewport: { width: 420, height: 860 }, storageState: await ctx.storageState() });
      await pctx.addInitScript(FAKE);
      await pctx.addInitScript(...more(false));
      const pp = await pctx.newPage();
      await pp.goto(BASE + "/next/#/settings?tab=encore-app");
      await pp.locator('[data-name="app-own"]').waitFor({ timeout: 15000 });
      const rows = await pp.evaluate(() => ["app-lock", "alerts", "type-notify", "controls-style", "controls-dim", "frame-rate", "pause-tv-off"]
        .filter((n) => document.querySelector(`[data-name="app-own"] [data-name="${n}"]`)).join(" "));
      await pp.locator('[data-name="change-server"]').click();
      const changed = (await logged(pp, "changeServer")).length === 1;
      await sw(pp, "app-lock").click();
      await pp.getByText("App lock is on").first().waitFor({ timeout: 5000 });
      const lockOn = await sw(pp, "app-lock").getAttribute("aria-checked");
      await sw(pp, "alerts").click();
      await sw(pp, "type-notify").click();
      await choose(pp, "controls-style", "Big, near the bar");
      await choose(pp, "controls-dim", "A little");
      await choose(pp, "frame-rate", "Movies & shows only");
      const told = JSON.stringify([await logged(pp, "setAppLock"), await logged(pp, "setAlerts"), await logged(pp, "setTypeNotify"),
        await logged(pp, "setControlsStyle"), await logged(pp, "setControlsDim"), await logged(pp, "setFrameRate")]);
      ok(rows === "app-lock alerts type-notify controls-style controls-dim frame-rate" && changed && lockOn === "true"
        && told === '[[true],[false],[false],["big"],["light"],["movies"]]',
        `(0.2.432) the new look in a phone's app: Settings → Encore TV app has Change server, app lock, alerts, the typing notification, the controls and the frame rate, each told to the app (${rows}; ${changed}, ${lockOn}, ${told})`);
      // the look of the app's player's subtitles
      await pp.goto("about:blank");
      await pp.goto(BASE + "/next/#/settings?tab=subtitles");
      await pp.locator('[data-name="encore-caption-look"]').waitFor({ timeout: 15000 });
      await choose(pp, "size", "Large");
      await choose(pp, "color", "Yellow");
      await waitFor(pp, () => window.__fake.log.filter((l) => l[0] === "setCaptionStyle").length >= 2, null, { timeout: 5000 });
      const cc = (await logged(pp, "setCaptionStyle")).pop();
      const kept = await pp.evaluate(() => JSON.parse(localStorage.getItem("tv.cc") || "{}"));
      const sample = await pp.locator('[data-name="encore-caption-look"] [data-name="sample"]').evaluate((e) => `${e.style.fontSize} ${getComputedStyle(e).color}`);
      await pp.locator('[data-name="encore-caption-look"] [data-name="reset"]').click();
      await waitFor(pp, () => localStorage.getItem("tv.cc") === "{}", null, { timeout: 5000 });
      const back = (await logged(pp, "setCaptionStyle")).pop();
      ok(cc.size === 1.25 && cc.color === "#FFFF00" && cc.pos === "bottom" && kept.size === 1.25 && kept.color === "#FFFF00" && sample === "125% rgb(255, 255, 0)"
        && back.size === 1 && back.color === "#FFFFFF",
        `(0.2.432) the new look in the app: Settings → Subtitles sets the look of the app's player's subtitles (kept on the device, told to the app, shown on a sample), and Back to the defaults (${JSON.stringify(cc)}, ${JSON.stringify(kept)}, ${sample}, ${back.size} ${back.color})`);
      // the default Sound, kept with the profile
      await pp.goto("about:blank");
      await pp.goto(BASE + "/next/#/settings?tab=audio");
      await pp.locator('[data-name="encore-default-sound"]').waitFor({ timeout: 15000 });
      await choose(pp, "encore-default-sound", "Clear dialogue");
      await waitFor(pp, async () => (await (await fetch("/api/me")).json()).settings.tv_sound === "dialogue", null, { timeout: 5000 });
      await choose(pp, "encore-default-sound", "Off");
      await waitFor(pp, async () => (await (await fetch("/api/me")).json()).settings.tv_sound === "off", null, { timeout: 5000 });
      ok(true, "(0.2.432) the new look: Settings → Audio's Sound is the profile's default Sound (Clear dialogue, then Off again)");
      await pctx.close();
      // a TV's app: pause when the TV is off, no phone alerts; a browser has none of the app's
      const tctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await tctx.addInitScript(FAKE);
      await tctx.addInitScript(...more(true));
      const tp = await tctx.newPage();
      await tp.goto(BASE + "/next/#/settings?tab=encore-app");
      await tp.locator('[data-name="app-own"]').waitFor({ timeout: 15000 });
      const tvRows = await tp.evaluate(() => ["alerts", "type-notify", "frame-rate", "pause-tv-off"].filter((n) => document.querySelector(`[data-name="app-own"] [data-name="${n}"]`)).join(" "));
      await sw(tp, "pause-tv-off").click();
      const pauseTold = JSON.stringify(await logged(tp, "setPauseWhenTvOff"));
      await tctx.close();
      const wp = await ctx.newPage();
      await wp.goto(BASE + "/next/#/settings?tab=subtitles");
      await wp.getByText("Subtitles").first().waitFor({ timeout: 15000 });
      await sleep(500);
      const inBrowser = await wp.evaluate(() => !!document.querySelector('[data-name="encore-caption-look"]'));
      await wp.close();
      ok(tvRows === "frame-rate pause-tv-off" && pauseTold === "[false]" && !inBrowser,
        `(0.2.432) the new look on a TV: Pause when the TV is switched off and no phone alerts; a browser has no card for the app's subtitles (${tvRows}, ${pauseTold}, ${inBrowser})`);
    }
    {   // (0.2.435, the audit's s2) settings the new look lacked: a TV's Size, HDR on or off on this device, What's new
      // on demand and What's coming with a dot on your picture, who YouTube is signed in as, your Real-Debrid on Server stats
      const sctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await sctx.addInitScript(FAKE);
      await sctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        window.EncoreTVAndroid.appVersion = () => "1.0.150";
        window.EncoreTVAndroid.decoders = () => "h264,hevc,ac3,vp9:2160p60,hdr:vp9";
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      await sctx.route("**/api/updates?app=tv", async (route) => {
        try {
          const r = await route.fetch(), d = await r.json();
          d.changes = [{ version: d.version, title: "The newest thing", date: "2026-12-18", notes: ["A first note", "A second note"] }, { version: "0.2.1", title: "An older thing" }];
          d.server = { status: { state: "waiting", message: "An update is waiting" }, coming: [{ version: "9.9.8", title: "Coming first" }, { version: "9.9.9", title: "Coming last", notes: ["What it brings"] }] };
          await route.fulfill({ response: r, json: d });
        } catch { /* the page went */ }
      });
      await sctx.route(/\/api\/tv\/debrid\?active=1/, (r) => r.fulfill({ json: { connected: true, username: "rd-me", premium_days: 40, active: { nb: 3, limit: 3 } } }).catch(() => {}));
      const sp = await sctx.newPage();
      const caps = [];
      sp.on("request", (r) => { const m = /\/api\/tv\/play\/[^?]+\?caps=([^&]*)/.exec(r.url()); if (m) caps.push(decodeURIComponent(m[1])); });
      // Size
      await sp.goto(BASE + "/next/#/settings?tab=interface");
      await sp.locator('[data-name="encore-size"]').waitFor({ timeout: 15000 });
      const px = () => sp.evaluate(() => parseFloat(document.documentElement.style.fontSize));
      const full = await px();
      await sp.locator('[data-name="encore-size"] button').first().click();
      await sp.locator('[role=option]:has-text("80%")').first().click();
      await waitFor(sp, () => localStorage.getItem("tv.uiSize") === "0.8", null, { timeout: 5000 });
      const small = await px();
      await sp.locator('[data-name="encore-size"] button').first().click();
      await sp.locator('[role=option]:has-text("100%")').first().click();
      await waitFor(sp, () => localStorage.getItem("tv.uiSize") === "1", null, { timeout: 5000 });
      ok(Math.abs(small / full - 0.8) < 0.01 && Math.abs(await px() - full) < 0.01,
        `(0.2.435) the new look on a TV: Settings → Interface has Size, kept on the device and applied at once (${full}px → ${small}px → back)`);
      // the dot, What's new and What's coming
      const dot = await sp.locator("[data-ui=update-dot]").count();
      await sp.goto("about:blank");
      await sp.goto(BASE + "/next/#/settings?tab=about");
      await sp.locator('[data-name="encore-updates"]').waitFor({ timeout: 15000 });
      await sp.locator('[data-name="whats-new"]').click();
      const notes = sp.locator("[data-ui=dialog][data-name=server-notes]");
      await notes.waitFor({ timeout: 5000 });
      const newText = (await notes.innerText()).replace(/\s+/g, " ");
      await sp.locator("[data-name=server-notes-ok]").click();
      await notes.waitFor({ state: "detached", timeout: 5000 });
      await sp.locator('[data-name="whats-coming"]').click();
      await notes.waitFor({ timeout: 5000 });
      const comingText = (await notes.innerText()).replace(/\s+/g, " ");
      await sp.locator("[data-name=server-notes-ok]").click();
      ok(dot >= 1 && /The newest thing/.test(newText) && /A second note/.test(newText) && /An older thing/.test(newText)
        && /→ 9\.9\.9/.test(comingText) && comingText.indexOf("Coming last") < comingText.indexOf("Coming first") && /What it brings/.test(comingText),
        `(0.2.435) the new look: a dot on your picture when an update is ready; Settings → About has What's new any time and, for an admin, What's coming (${dot}; ${newText.slice(0, 120)}; ${comingText.slice(0, 120)})`);
      // who YouTube is signed in as
      await sp.goto("about:blank");
      await sp.goto(BASE + "/next/#/settings?tab=account");
      await sp.getByText(/Signed in to YouTube as|Not signed in to YouTube/).first().waitFor({ timeout: 15000 });
      const yt = await sp.evaluate(() => /YouTube sign-in and your password are changed in Encore's music app/.test(document.body.innerText) && !document.querySelector('[data-name="open-music-account"]'));
      const wp = await ctx.newPage();
      await wp.goto(BASE + "/next/#/settings?tab=account");
      await wp.getByText(/Signed in to YouTube as|Not signed in to YouTube/).first().waitFor({ timeout: 15000 });
      const ytWeb = await wp.locator('[data-name="open-music-account"]').count();
      // (a browser: no Size, no HDR)
      await wp.goto("about:blank");
      await wp.goto(BASE + "/next/#/settings?tab=playback");
      await wp.getByText("Playback").first().waitFor({ timeout: 15000 });
      await sleep(500);
      const webHdr = await wp.locator('[data-name="encore-hdr"]').count();
      await wp.close();
      ok(yt && ytWeb === 1, `(0.2.435) the new look's Account says who YouTube is signed in as and where that and the password are changed, with Open it there in a browser (${yt}, ${ytWeb})`);
      // HDR
      await sp.goto("about:blank");
      await sp.goto(BASE + "/next/#/settings?tab=playback");
      await sp.locator('[data-name="encore-hdr"]').waitFor({ timeout: 15000 });
      await sp.goto("about:blank");
      await sp.goto(BASE + "/next/#/play/video:vvvvvvvvvv1");
      await waitFor(sp, () => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 20000 });
      const withHdr = caps.slice();
      await sp.goto("about:blank");
      await sp.goto(BASE + "/next/#/settings?tab=playback");
      await sp.locator('[data-name="encore-hdr"] button[role=switch]').click();
      await waitFor(sp, () => localStorage.getItem("tv.hdr") === "false", null, { timeout: 5000 });
      caps.length = 0;
      await sp.goto("about:blank");
      await sp.goto(BASE + "/next/#/play/video:vvvvvvvvvv2");
      await waitFor(sp, () => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 20000 });
      // (the switch on the app's player turns it back on, for the next video)
      await sp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "hdr", on: true })));
      await waitFor(sp, () => localStorage.getItem("tv.hdr") === "true", null, { timeout: 5000 });
      ok(withHdr.length && withHdr.every((c) => /hdr:vp9/.test(c) && /vp9:2160p60/.test(c)) && caps.length && caps.every((c) => !/hdr:/.test(c) && /vp9:2160p60/.test(c)) && !webHdr,
        `(0.2.435) the new look in the app: Settings → Playback has HDR for this device; YouTube is asked by what the app decodes, without HDR when it's off, and the player's own switch turns it back on (${withHdr[0]} → ${caps[0]}; a browser has no switch: ${webHdr})`);
      // your Real-Debrid on Server stats
      await sp.goto("about:blank");
      await sp.goto(BASE + "/next/#/admin/stats");
      await sp.locator('[data-ui=stats-panel][data-name="your-debrid"]').waitFor({ timeout: 15000 });
      const rd = (await sp.locator('[data-name="your-debrid"]').innerText()).replace(/\s+/g, " ");
      ok(/3 of 3 downloading at once · full: Get it ready waits for room/.test(rd) && /rd-me · premium 40 days/.test(rd), `(0.2.435) the new look's Server stats: your Real-Debrid, how many it's downloading of how many (${rd})`);
      await sctx.close();
    }
    {   // (0.2.374, the owner's a4 on the gaps page) the sleep timer through the TV app's own player: the app's Sleep timer
      // list sets it, the page tells the app what's set, and near the end the app fades, pauses and goes black itself
      const sctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await sctx.addInitScript(FAKE);
      await sctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      const sp = await sctx.newPage();
      await sp.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      const id = await waitFor(sp, () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]).find((p) => /tt0000002/.test(p.id))?.id, null, { timeout: 30000 }).catch(() => null);
      await sp.evaluate(() => { window.__fake.P.hold = true; window.__encoreTVNative(JSON.stringify({ type: "sleep", value: "end" })); });
      const told = await waitFor(sp, () => window.__fake.log.filter((l) => l[0] === "setSleep").at(-1)?.[1]?.mode === "end" && window.__fake.notes.some((n) => /Sleep timer/.test(n[0])), null, { timeout: 10000 }).catch(() => false);
      ok(!!id && told, `the new look through the TV app's player: its Sleep timer list sets the timer, the app's told, and says so over the video (${JSON.stringify(await sp.evaluate(() => [window.__fake.log.filter((l) => /sleep/i.test(l[0])), window.__fake.notes]))})`);
      // (near the end: 20 s left of a 5-minute episode)
      await sp.evaluate(() => { const P = window.__fake.P; P.dur = 300; P.pos = 280; P.hold = false; });
      const fade = await waitFor(sp, () => window.__fake.log.find((l) => l[0] === "sleepNow")?.[1], null, { timeout: 10000 }).catch(() => null);
      ok(fade > 10000 && fade <= 21000, `the new look through the TV app's player: at the end of this one, the app fades over what's left, then pauses (${fade} ms)`);
      await sp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "sleep", done: true })));
      ok(await waitFor(sp, () => window.__fake.log.filter((l) => l[0] === "setSleep").at(-1)?.[1] === null, null, { timeout: 10000 }).catch(() => false),
        "the new look through the TV app's player: once the app's faded out, the timer's off (the app told)");
      await sctx.close();
      await noError("the sleep timer through the TV app's player");
    }
    {   // (0.2.375, the owner's a5 on the gaps page, "build both") the new look's Versions list: a version with no English
      // sound has Add English audio (from the one Encore picks) and Pick which version's English… (each as its text
      // says); the server's own part is the borrowed-tracks checks above (what it answers is fixed here)
      const bctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
      let lendee = null;
      await bctx.route(/\/api\/tv\/addon\/streams\/series\/tt0000002(:|%3A)1(:|%3A)3/, async (r) => {
        const res = await r.fetch(), j = await res.json();
        lendee = j.versions?.[0]?.v;
        if (j.versions?.[0]) j.versions[0].borrow = { state: "can", from: "the 1080p version" };
        await r.fulfill({ response: res, json: j });
      });
      await bctx.route(/\/api\/tv\/addon\/borrow\/donors\?/, (r) => r.fulfill({ json: { donors: [
        { v: "d1080", height: 1080, source: "BluRay remux", audio: "flac", channels: 6, size: 21e9, cached: true, from: "the 1080p version" },
        { v: "d720", height: 720, source: "WEB-DL", audio: "aac", channels: 2, size: 1.2e9, cached: false, from: "the 720p version" }], using: null } }));
      const asked = [];
      await bctx.route(/\/api\/tv\/addon\/borrow$/, (r) => {
        if (r.request().method() !== "POST") return r.continue();
        asked.push(r.request().postDataJSON());
        return r.fulfill({ json: { borrow: { state: "queued", progress: 0, from: "the 1080p version" } } });
      });
      const bp = await bctx.newPage();
      await bp.goto(BASE + "/next/#/item/series:tt0000002?pick=episode:tt0000002:1:3");
      const add = bp.locator('[data-ui=version-action][data-name=borrow]').first();
      await add.waitFor({ timeout: 20000 }).catch(() => {});
      const label = await add.getAttribute("aria-label").catch(() => null);
      await add.click().catch(() => {});
      await bp.waitForTimeout(1500);
      ok(label === "Add English audio from the 1080p version" && asked[0]?.item === "tt0000002:1:3" && asked[0]?.kind === "series" && asked[0]?.v === lendee && !asked[0]?.donor,
        `the new look's Versions list: Add English audio from the version Encore picks (${label}; ${JSON.stringify(asked)})`);
      await bp.locator('[data-ui=version-action][data-name=borrow-pick]').first().click({ timeout: 10000 });
      const donors = bp.locator("[data-name=borrow-donors] [data-name=donor]");
      await donors.first().waitFor({ timeout: 10000 });
      const rows = await donors.allInnerTexts();
      ok(rows.length === 2 && /1080p · BluRay remux/.test(rows[0]) && /FLAC · 5\.1/.test(rows[0]) && /⚡ Ready/.test(rows[0]) && /not ready on Real-Debrid/.test(rows[1]),
        `the new look's Versions list: Pick which version's English… lists each with its sound, size and whether it's ready (${JSON.stringify(rows)})`);
      await donors.nth(0).click();
      await bp.locator("[data-name=borrow-donors]").waitFor({ state: "detached", timeout: 10000 }).catch(() => {});
      ok(asked[1]?.donor === "d1080" && asked[1]?.v === lendee, `the new look's Versions list: picking one asks for English from that one (${JSON.stringify(asked[1])})`);
      await bctx.unrouteAll({ behavior: "ignoreErrors" });
      await bctx.close();
      await noError("Add English audio in the Versions list");
    }
    {   // (0.2.399, parity) the new look in the Encore TV app on a phone, as today's "Chromecast…": a YouTube video's Play on
      // lists the Chromecast; picked, the app's chooser opens and the video goes there as Encore's signed link (from where
      // you are), its remote opens and drives it (Pause through the app), and Stop casting ends it. A film can't go there
      const cctx = await browser.newContext({ viewport: { width: 412, height: 860 }, storageState: await ctx.storageState() });
      await cctx.addInitScript(FAKE);
      await cctx.addInitScript(() => {
        const log = window.__fake.log;
        Object.assign(window.EncoreTVAndroid, { isTV: () => false, castState: (j) => log.push(["castState", j === "null" ? null : JSON.parse(j)]) });
        localStorage.setItem("encore.newLook", "1");
      });
      const cp = await cctx.newPage();
      await cp.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      await cp.locator("[data-ui=item-action][data-name=play-on]").first().click({ timeout: 20000 });
      await cp.locator("[data-ui=dialog][data-name=screens] [data-name=chromecast]").first().click({ timeout: 15000 });
      const load = await waitFor(cp, () => window.__fake.log.find((l) => l[0] === "castLoad")?.[1], null, { timeout: 20000 }).catch(() => null);
      ok(await cp.evaluate(() => window.__fake.log.some((l) => l[0] === "castStart")) && /\/api\/cast\//.test(load?.url || "") && load?.video === true && /First Video/.test(load?.title || ""),
        `the new look on a phone: Play on → Chromecast… opens the app's chooser and sends the video there as Encore's link (${JSON.stringify(load && { title: load.title, start: load.start, video: load.video })})`);
      const remote = cp.locator("[data-name=screen-remote]");
      ok(await remote.getByText("First Video").first().isVisible({ timeout: 10000 }).catch(() => false) && (await remote.locator("[data-ui=remote-pad]").count()) === 0,
        "…its remote opens with what plays there (no arrows: a Chromecast has none)");
      await remote.locator("[data-name=remote-play]").click();
      ok(await waitFor(cp, () => window.__fake.log.some((l) => l[0] === "castPause"), null, { timeout: 8000 }).catch(() => false), "…and its Pause pauses the Chromecast");
      // (the app's notification and lock screen while casting: what plays there, and its buttons drive it)
      const note = await waitFor(cp, () => window.__fake.log.filter((l) => l[0] === "castState" && l[1]).at(-1)?.[1], null, { timeout: 8000 }).catch(() => null);
      ok(note?.title === "First Video" && note?.screen === "Bedroom Chromecast", `…the app's notification shows what plays there (${JSON.stringify(note)?.slice(0, 160)})`);
      await cp.evaluate(() => window.dispatchEvent(new CustomEvent("encore-cast", { detail: { cmd: "resume" } })));
      ok(await waitFor(cp, () => window.__fake.log.some((l) => l[0] === "castPlay"), null, { timeout: 8000 }).catch(() => false), "…and its Play plays it there");
      await remote.locator("[data-name=remote-stop]").click();
      ok(await waitFor(cp, () => window.__fake.log.some((l) => l[0] === "castEnd"), null, { timeout: 8000 }).catch(() => false)
        && await cp.locator("[data-name=screen-remote]").waitFor({ state: "detached", timeout: 8000 }).then(() => true, () => false),
        "…and Stop casting ends it, the remote gone");
      ok(await cp.evaluate(() => window.__fake.log.filter((l) => l[0] === "castState").at(-1)?.[1] === null), "…and the app's notification goes with it");
      await cctx.close();
      await noError("a Chromecast from a phone");
    }
    {   // (0.2.398, parity) the new look in the Encore TV app on a phone, as today's `Kids.phoneAsks`: the app is told whether
      // this profile has kids profiles (their asks come as notifications, with Yes and No); a kids profile's own: no
      for (const [as, want] of [[{ kids: [{ id: 990, name: "Little one" }] }, true], [{ kid: { parent: "x", level: "little" } }, false]]) {
        const kctx = await browser.newContext({ viewport: { width: 412, height: 860 }, storageState: await ctx.storageState() });
        await kctx.addInitScript(FAKE);
        await kctx.addInitScript(() => {
          const log = window.__fake.log;
          Object.assign(window.EncoreTVAndroid, { isTV: () => false, setKidAsks: (on) => log.push(["setKidAsks", on]) });
          localStorage.setItem("encore.newLook", "1");
        });
        await kctx.route("**/api/me", async (route) => {
          const r = await route.fetch();
          const { kids, kid, ...me } = await r.json();
          void kids; void kid;
          await route.fulfill({ response: r, json: { ...me, ...as } });
        });
        const kp = await kctx.newPage();
        await kp.goto(BASE + "/next/#/");
        const told = await waitFor(kp, () => window.__fake.log.find((l) => l[0] === "setKidAsks"), null, { timeout: 20000 }).catch(() => null);
        ok(told?.[1] === want, `the new look in the app on a phone: ${want ? "a grown-up's phone watches for their kids' asks" : "a kids profile's phone doesn't"} (${JSON.stringify(told)})`);
        await kctx.close();
      }
      await noError("the kids' asks on a phone");
    }
    {   // (0.2.397, parity) the new look through the TV app's own player, as today's `Sound.forItem`: a YouTube video plays
      // with the Sound last picked for YouTube on this device (today's page's own key), and one picked on the app's player
      // is kept for the next
      const sctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await sctx.addInitScript(FAKE);
      await sctx.addInitScript(() => {
        Object.assign(window.EncoreTVAndroid, { isTV: () => true });
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      const sp = await sctx.newPage();
      await sp.goto(BASE + "/next/#/");
      const me = await sp.evaluate(() => fetch("/api/me").then((r) => r.json()).then((d) => d.id));
      const key = `tv.u${me}:sound:yt`;
      await sp.evaluate((key) => localStorage.setItem(key, JSON.stringify({ mode: "night" })), key);
      await sp.goto(BASE + "/next/#/play/video:vvvvvvvvvv1");
      const played = await waitFor(sp, () => window.__fake.log.find((l) => l[0] === "play")?.[1], null, { timeout: 30000 }).catch(() => null);
      ok(played?.sound?.mode === "night", `the new look through the TV app's player: a YouTube video with the Sound last picked for YouTube (${JSON.stringify(played?.sound)})`);
      await sp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "sound", id: "video:vvvvvvvvvv1", sound: { mode: "dialogue" } })));
      const kept = await waitFor(sp, (key) => JSON.parse(localStorage.getItem(key) || "null")?.mode === "dialogue", key, { timeout: 8000 }).catch(() => false);
      ok(kept, "…and one picked on the app's player is kept for the next");
      await sp.evaluate((key) => localStorage.removeItem(key), key);
      await sctx.close();
      await noError("a YouTube video's Sound on the TV app's player");
    }
    {   // (0.2.396, parity) the new look through the TV app's own player, as today's page: a phone's remote sees what it
      // plays (where, playing or not, its sound tracks and subtitles from the app's "tracklist"), and its Pause, a jump,
      // Audio and Subtitles drive the app's player (pickTrack from the phone's list, openTracks for its own menu)
      const rctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await rctx.addInitScript(FAKE);
      await rctx.addInitScript(() => {
        const log = window.__fake.log;
        Object.assign(window.EncoreTVAndroid, { isTV: () => true, pickTrack: (k, i) => log.push(["pickTrack", k, i]), openTracks: (k) => log.push(["openTracks", k]) });
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        localStorage.setItem("tv.screen", "true"); localStorage.setItem("tv.screenName", JSON.stringify("App player screen"));
      });
      const rp = await rctx.newPage();
      const listening = rp.waitForResponse((r) => r.url().includes("/api/tv/screens/events"), { timeout: 20000 }).catch(() => null);
      await rp.goto(BASE + "/next/#/");
      await listening;
      await rp.waitForFunction(() => !!localStorage.getItem("tv.screenId"), null, { timeout: 20000 });
      const sid = await rp.evaluate(() => JSON.parse(localStorage.getItem("tv.screenId")));
      const cmd = (body) => rp.evaluate(([sid, body]) => fetch(`/api/tv/screens/${sid}/command`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.status), [sid, body]);
      const nowOf = () => rp.evaluate((sid) => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.find((x) => x.id === sid)?.state || null), sid);
      const seen = async (test, ms = 15000) => { const end = Date.now() + ms; let n = null;
        while (Date.now() < end) { n = await nowOf(); if (n && test(n)) return n; await sleep(250); } return n; };
      const logged = (name) => rp.evaluate((name) => window.__fake.log.filter((l) => l[0] === name), name);
      await rp.goto(BASE + "/next/#/play/video:vvvvvvvvvv1");
      await waitFor(rp, () => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 30000 }).catch(() => {});
      await cmd({ cmd: "pause" });
      const paused = await seen((n) => n.video?.id === "vvvvvvvvvv1" && n.playing === false);
      ok(paused?.video?.id === "vvvvvvvvvv1" && !paused.playing && (await logged("pause")).length > 0,
        `the new look through the TV app's player: a phone's remote sees what it plays, and its Pause pauses it (${JSON.stringify(paused)?.slice(0, 160)})`);
      await cmd({ cmd: "seek", at: 3 });
      const jumped = await waitFor(rp, () => window.__fake.log.filter((l) => l[0] === "seek").at(-1)?.[1], null, { timeout: 8000 }).catch(() => null);
      ok(jumped === 3000, `…its jump moves the app's player (${jumped})`);
      await rp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "tracklist", id: "video:vvvvvvvvvv1", audio: [{ label: "English", on: true }], text: [{ label: "English CC", on: false }], textOff: true })));
      await cmd({ cmd: "pause" });
      const listed = await seen((n) => n.tracks?.text?.length === 1);
      ok(listed?.tracks?.text?.[0]?.label === "English CC" && listed.tracks.textOff === true && listed.tracks.audio?.[0]?.on === true,
        `…its sound tracks and subtitles are on the phone's remote (${JSON.stringify(listed?.tracks)})`);
      await cmd({ cmd: "tracks", kind: "text", pick: 0 });
      await cmd({ cmd: "tracks", kind: "audio" });
      await waitFor(rp, () => window.__fake.log.some((l) => l[0] === "openTracks"), null, { timeout: 8000 }).catch(() => {});
      const picks = await logged("pickTrack"), opens = await logged("openTracks");
      ok(JSON.stringify(picks) === JSON.stringify([["pickTrack", "text", 0]]) && JSON.stringify(opens) === JSON.stringify([["openTracks", "audio"]]),
        `…a subtitle picked on the phone is picked there, and its Audio opens the app's own menu (${JSON.stringify(picks)}, ${JSON.stringify(opens)})`);
      await cmd({ cmd: "stop" });
      await sleep(500);
      await rctx.close();
      await noError("the phone's remote on the TV app's player");
    }
    {   // (0.2.395, parity) the new look through the TV app's own player, as today's `handNext`: the next one of a list you
      // started from (Play all) handed to the app ahead (setNext), which starts it itself out of sight and says so
      // ("advanced"): the page follows without starting it again; YouTube's own suggestions are not handed
      const nctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await nctx.addInitScript(FAKE);
      await nctx.addInitScript(() => {
        const log = window.__fake.log;
        Object.assign(window.EncoreTVAndroid, { isTV: () => true, setNext: (j) => log.push(["setNext", JSON.parse(j)]) });
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        if (!sessionStorage.getItem("roadie395")) {
          sessionStorage.setItem("encore.ytQueue", JSON.stringify([{ id: "vvvvvvvvvv1", title: "One" }, { id: "vvvvvvvvvv2", title: "Two" }]));
          sessionStorage.setItem("roadie395", "1");
        }
      });
      const np = await nctx.newPage();
      await np.goto(BASE + "/next/#/play/video:vvvvvvvvvv1");
      const handed = await waitFor(np, () => window.__fake.log.find((l) => l[0] === "setNext" && l[1]?.after === "video:vvvvvvvvvv1")?.[1], null, { timeout: 30000 }).catch(() => null);
      ok(handed?.item?.id === "video:vvvvvvvvvv2" && /^https?:/.test(handed?.item?.url || "") && handed?.item?.kind === "dash",
        `the new look through the TV app's player: the next one of the list handed to the app ahead (${JSON.stringify(handed?.item?.id)}, ${handed?.item?.kind})`);
      // (out of sight, the app started it itself)
      await np.evaluate(() => window.EncoreTVAndroid.pause());
      const plays = await np.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").length);
      await np.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "advanced", from: "video:vvvvvvvvvv1", to: "video:vvvvvvvvvv2" })));
      const followed = await waitFor(np, () => location.hash.includes("vvvvvvvvvv2"), null, { timeout: 20000 }).catch(() => false);
      await sleep(3000);
      const after = await np.evaluate(() => ({ plays: window.__fake.log.filter((l) => l[0] === "play").length, stops: window.__fake.log.filter((l) => l[0] === "stop").length, hash: location.hash }));
      ok(after.hash.includes("vvvvvvvvvv2") && after.plays === plays, `…the page follows the app onto it without starting it again (${after.hash}, plays ${plays}→${after.plays})`);
      // (the last of the list: what comes after is YouTube's suggestion, not handed)
      const more = await np.evaluate(() => window.__fake.log.filter((l) => l[0] === "setNext" && l[1]?.after === "video:vvvvvvvvvv2").length);
      ok(more === 0, `…and YouTube's own suggestion after the list's last isn't handed (${more})`);
      void followed;
      await nctx.close();
      await noError("the TV app's next one");
    }
    {   // (0.2.394, parity) the new look through the TV app's own player, as today's `Quality`: a YouTube video plays in the
      // quality picked last (setQuality), and one picked on the app's player is kept for the next (here and in the new
      // look's own player); with the phone's screen off (screenIsOff) no "Still watching?" (the unit test)
      const qctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await qctx.addInitScript(FAKE);
      await qctx.addInitScript(() => {
        const log = window.__fake.log;
        Object.assign(window.EncoreTVAndroid, { isTV: () => true, setQuality: (h) => log.push(["setQuality", h]), screenIsOff: () => false });
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        if (!sessionStorage.getItem("roadie394")) { localStorage.setItem("encore.ytHeight", "480"); sessionStorage.setItem("roadie394", "1"); }
      });
      const qp = await qctx.newPage();
      await qp.goto(BASE + "/next/#/play/video:vvvvvvvvvv1");
      const told = await waitFor(qp, () => window.__fake.log.find((l) => l[0] === "setQuality")?.[1], null, { timeout: 30000 }).catch(() => null);
      ok(told === 480, `the new look through the TV app's player: a YouTube video in the quality picked last (${told})`);
      const id = await qp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").at(-1)?.[1]?.id);
      await qp.evaluate((id) => window.__encoreTVNative(JSON.stringify({ type: "quality", id, height: 720 })), id);
      ok(await qp.evaluate(() => localStorage.getItem("encore.ytHeight")) === "720", "…and one picked on the app's player is kept for the next");
      await qctx.close();
      await noError("the TV app's quality");
    }
    {   // (0.2.393, parity) the new look through the TV app's own player, as today's: the app's loading screen before it
      // plays (its title and picture), the chapters, preview pictures and HDR switch on its time bar (setVideoInfo), and
      // the one before fading out while the next is looked up (fadeOut)
      const lctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await lctx.addInitScript(FAKE);
      await lctx.addInitScript(() => {
        const log = window.__fake.log;
        Object.assign(window.EncoreTVAndroid, { isTV: () => true,
          loading: (j) => log.push(["loading", j === "null" ? null : JSON.parse(j)]),
          setVideoInfo: (j) => log.push(["setVideoInfo", JSON.parse(j)]),
          fadeOut: (ms) => log.push(["fadeOut", ms]) });
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      const lp = await lctx.newPage();
      await lp.goto(BASE + "/next/#/play/video:vvvvvvvvvv1");
      const info = await waitFor(lp, () => window.__fake.log.find((l) => l[0] === "setVideoInfo" && l[1].id === "video:vvvvvvvvvv1")?.[1], null, { timeout: 30000 }).catch(() => null);
      const order = await lp.evaluate(() => window.__fake.log.map((l) => l[0]).filter((n) => n === "loading" || n === "play"));
      const cover = await lp.evaluate(() => window.__fake.log.find((l) => l[0] === "loading")?.[1]);
      ok(order[0] === "loading" && order[1] === "play" && cover?.id === "video:vvvvvvvvvv1" && /First Video/.test(cover?.title || "") && /\/api\/img\?/.test(cover?.art || ""),
        `the new look through the TV app's player: its loading screen first, with the title and picture (${JSON.stringify({ order, cover })})`);
      ok(info?.chapters?.length === 2 && Array.isArray(info?.storyboards) && typeof info?.hdr?.available === "boolean",
        `…the chapters, preview pictures and HDR switch on its time bar (${JSON.stringify(info).slice(0, 200)})`);
      await lp.evaluate(() => { location.hash = "#/play/video:vvvvvvvvvv2"; });
      const faded = await waitFor(lp, () => window.__fake.log.some((l) => l[0] === "fadeOut" && l[1] === 900), null, { timeout: 15000 }).then(() => true, () => false);
      ok(faded, "…and the one before fades out while the next is looked up");
      await lctx.close();
      await noError("the TV app's loading screen, time bar and fade");
    }
    {   // (0.2.392, parity) as today's Sponsor.warm: ~25 s before a YouTube video's skip, the server is asked to fetch what it
      // lands on (/api/tv/warm/<id> {t: its end}), once a segment
      const wctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const warms = [];
      await wctx.route(/\/api\/tv\/segments\/mmmmmmmmmm1(\?|$)/, (r) => r.fulfill({ json: { items: [{ category: "sponsor", start: 3, end: 4.5 }] } }).catch(() => {}));
      await wctx.route(/\/api\/tv\/warm\/mmmmmmmmmm1$/, (r) => { warms.push(r.request().postDataJSON()); return r.fulfill({ json: { ok: true } }).catch(() => {}); });
      await wctx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const wp = await wctx.newPage();
      await wp.goto(BASE + "/next/#/play/video:mmmmmmmmmm1");
      await waitFor(wp, () => [...document.querySelectorAll("video")].some((v) => !v.paused && v.currentTime > 0.3), null, { timeout: 30000 }).catch(() => {});
      await sleep(1000);
      ok(warms.length === 1 && warms[0].t === 4.5, `the new look: a YouTube video's skip coming up is fetched ahead on the server, once (${JSON.stringify(warms)})`);
      await wctx.unrouteAll({ behavior: "ignoreErrors" });
      await wctx.close();
      await noError("a YouTube skip fetched ahead");
    }
    {   // (0.2.391, parity) Server stats' live part in the new look, as today's: who's on and what they're watching, Playback
      // health, problems, video starts and the server (/api/tv/admin/stats); and on Profiles & server, what each profile
      // downloaded to the server (/api/admin/storage, flag admin_storage)
      const actx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const now = Math.floor(Date.now() / 1000);
      await actx.route(/\/api\/tv\/admin\/stats$/, (r) => r.fulfill({ json: { now, watching: 1, paused: 1, streams_open: 2, problems_24h: 3,
        online: [{ user: "roadie-sofa", devices: ["Den TV"], players: [{ playing: true, video: { id: "a:movie:tt0000001", title: "Test Movie" }, pos: 754, device: "Den TV" }], seen: now - 5 }],
        health: [{ user: "roadie-sofa", device: "Den TV", path: "tailscale", quality: "1080p", video: { id: "a:movie:tt0000001", title: "Test Movie" }, play: 950, wait: 50, stalls: 2, at: now - 60 }],
        problems: [{ kind: "stream", recovered: true, user: "roadie-sofa", engine: "app", video: "a:movie:tt0000001", title: "Test Movie", message: "It stopped", at: now - 90 }],
        start_median: { count: 4, lookup: 1.2, manifest: 0.4 }, starts: [{ video: "vvvvvvvvvv1", title: "A video", height: 1080, codec: "vp9", lookup: 1.1, manifest: 0.3, at: now - 30 }],
        server: { version: "0.2.391", ytdlp: "2026.12.01", uptime: 7200, memory_mb: 210, cpu_percent: 4, threads: 30, disk_free_gb: 120.5, streams_all: 2, live_checked: 0, recording: 0 },
        totals: { plays: 9, problems: 1 } } }).catch(() => {}));
      let me = null;
      await actx.route(/\/api\/admin\/storage$/, async (r) => {
        if (!me) me = (await (await r.fetch({ url: BASE + "/api/me", method: "GET" })).json()).id;
        return r.fulfill({ json: { profiles: { [String(me)]: { songs: 3, songs_bytes: 15e6, videos: 1, videos_bytes: 2.5e9 } } } }).catch(() => {});
      });
      await actx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const ap = await actx.newPage();
      await ap.goto(BASE + "/next/#/admin/stats");
      const nowPart = ap.locator("[data-ui=stats-part][data-name=now]");
      await nowPart.locator("[data-ui=stats-player]").first().waitFor({ timeout: 30000 });
      const said = (await nowPart.innerText()).replace(/\s+/g, " ");
      ok(/roadie-sofa Den TV ▶ Test Movie · at 12:34 · Den TV/.test(said) && /5% loading · 2 stops · 16:40/.test(said) && /Stream broke came right by itself/.test(said)
        && /Encore 0\.2\.391 · yt-dlp 2026\.12\.01/.test(said) && /Since the server started: 9 videos played, 1 problem\. Kept/.test(said),
        `the new look's Server stats: Now, Playback health, problems, video starts and the server (${said.slice(0, 1200)})`);
      await ap.goto(BASE + "/next/#/admin");
      const mine = ap.locator("[data-ui=profile-storage]").first();
      const line = await mine.waitFor({ timeout: 20000 }).then(() => mine.innerText(), () => "");
      ok(/^Downloaded to the server: 3 songs, 15 MB · 1 video, 2\.5 GB$/.test(line.trim()),
        `the new look's Profiles & server: what each profile downloaded to the server (${line})`);
      await actx.unrouteAll({ behavior: "ignoreErrors" });
      await actx.close();
      await noError("Server stats' Now and storage");
    }
    {   // (0.2.390, parity) a version on the Real-Debrid account, as today's hold OK in Versions…: its menu's What's in the
      // file (/api/tv/debrid/details: what Real-Debrid read, never its link), then Play the lighter copy (?light=1)
      const dctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const plans = [];
      await dctx.route(/\/api\/tv\/addon\/streams\/movie\/tt0000001(\?|$)/, async (r) => {
        const res = await r.fetch(), j = await res.json();
        j.debrid = true;
        j.versions = (j.versions || []).map((v, i) => (i === 0 ? { ...v, cached: true, rd: { hash: "a".repeat(40), ready: true } } : v));
        return r.fulfill({ response: res, json: j }).catch(() => {});
      });
      await dctx.route(/\/api\/tv\/debrid\/details\?/, (r) => r.fulfill({ json: { details: { length: 6730, height: 2160, codec: "hevc", hdr: true,
        audio: ["English", "Japanese"], subtitles: 3 }, light: true } }).catch(() => {}));
      await dctx.route(/\/api\/tv\/addon\/play\/movie\/tt0000001\?/, (r) => { plans.push(r.request().url()); return r.fallback(); });
      await dctx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const dp = await dctx.newPage();
      await dp.goto(BASE + "/next/#/item/movie:tt0000001");
      await dp.locator("[data-ui=item-action][data-name=versions]").first().click({ timeout: 30000 });
      const fileBtn = dp.locator("[data-ui=version-action][data-name=rd-file]");
      await fileBtn.first().waitFor({ timeout: 15000 });
      const many = await fileBtn.count();
      await fileBtn.first().click();
      const dlg = dp.locator("[role=dialog][data-name=rd-file]");
      const said = await waitFor(dp, () => { const t = document.querySelector("[role=dialog][data-name=rd-file]")?.innerText || ""; return /subtitles in the file/.test(t) && t; }, null, { timeout: 15000 }).catch(() => "");
      ok(many === 1 && /1:52:10 · 2160p · HEVC · HDR · Sound: English, Japanese · 3 subtitles in the file/.test(said),
        `the new look: a version on the Real-Debrid account: What's in the file, as Real-Debrid read it (${JSON.stringify({ many, said: said.replace(/\s+/g, " ").slice(0, 160) })})`);
      await dlg.locator("[data-name=play-lighter]").click();
      const t0 = Date.now();
      while (Date.now() - t0 < 15000 && !plans.some((u) => /[?&]light=1\b/.test(u))) await sleep(200);
      ok(plans.some((u) => /[?&]light=1\b/.test(u)), `…and Play the lighter copy asks for it (${JSON.stringify(plans.map((u) => u.replace(/^.*\?/, "?")))})`);
      await dctx.unrouteAll({ behavior: "ignoreErrors" });
      await dctx.close();
      await noError("a Real-Debrid version's file");
    }
    {   // (0.2.389, parity) How was it? as today's page: when the server's answer to a position saved at the end says so,
      // once nothing plays: rate it on Trakt (/api/tv/trakt/rate), or an anime's AniList score (/api/tv/anime/list)
      const hctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const answers = [{ ok: true, rate: { kind: "movie", imdb: "tt0000045", name: "Old Movie" } }, { ok: true, anime: { id: 777, name: "Some Anime", completed: true, ask_score: true } }];
      let nth = 0;
      const until = async (fn, ms = 10000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (fn()) return true; await new Promise((r) => setTimeout(r, 200)); } return false; };
      const rated = [], scored = [], posts = [];
      await hctx.route(/\/api\/tv\/positions$/, (r) => r.request().method() === "POST"
        ? (posts.push(nth), r.fulfill({ json: answers[Math.min(nth, 1)] }).catch(() => {})) : r.fallback());
      await hctx.route(/\/api\/tv\/trakt\/rate$/, (r) => { rated.push(r.request().postDataJSON()); return r.fulfill({ json: { ok: true } }).catch(() => {}); });
      await hctx.route(/\/api\/tv\/anime\/list$/, (r) => r.request().method() === "POST"
        ? (scored.push(r.request().postDataJSON()), r.fulfill({ json: { ok: true, entry: {} } }).catch(() => {})) : r.fallback());
      await hctx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const hp = await hctx.newPage();
      const playThenLeave = async () => {
        await hp.goto(BASE + "/next/#/play/video:mmmmmmmmmm1");
        // (a pause saves where you are, as a stop does: the server's answer to it is what asks)
        const had = posts.length;
        await waitFor(hp, () => [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && !v.paused && v.currentTime > 2), null, { timeout: 30000 }).catch(() => {});
        await hp.evaluate(() => document.querySelectorAll("video").forEach((v) => v.pause()));
        await until(() => posts.length > had);
        await hp.goto(BASE + "/next/#/");
      };
      await playThenLeave();
      const dlg = hp.locator("[data-name=how-was-it]");
      const asked = await dlg.waitFor({ timeout: 15000 }).then(async () => await dlg.innerText(), () => "");
      await dlg.locator("[data-score='8']").click().catch(() => {});
      ok(/How was Old Movie\?/.test(asked) && await until(() => rated.some((x) => x.rating === 8 && x.imdb === "tt0000045" && x.kind === "movie")),
        `the new look: How was it? once it's stopped, rated on Trakt (${JSON.stringify({ asked: asked.slice(0, 80), rated, posts })})`);
      nth = 1;
      await dlg.waitFor({ state: "detached", timeout: 10000 }).catch(() => {});
      await playThenLeave();
      const asked2 = await dlg.waitFor({ timeout: 15000 }).then(async () => await dlg.innerText(), () => "");
      await dlg.locator("[data-score='9']").click().catch(() => {});
      ok(/How was Some Anime\?/.test(asked2) && await until(() => scored.some((s) => s.id === 777 && s.score === 9)),
        `the new look: an anime's AniList score asked after its last episode (${JSON.stringify({ asked2: asked2.slice(0, 80), scored, posts, at: await hp.evaluate(() => location.hash + " " + [...document.querySelectorAll("video")].map((v) => v.currentTime).join()) })})`);
      await hctx.unrouteAll({ behavior: "ignoreErrors" });
      await hctx.close();
      await noError("How was it?");
    }
    {   // (0.2.388, parity) as today's page: YouTube's suggestions while you type a YouTube search (/api/tv/suggest),
      // and a comment's replies under it (/api/tv/replies/<id>?parent=)
      const sctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const asked = [], repliesAsked = [];
      await sctx.route(/\/api\/tv\/suggest\?/, (r) => { asked.push(new URL(r.request().url()).searchParams.get("q"));
        return r.fulfill({ json: { suggestions: ["roadie suggests one", "roadie suggests two"] } }).catch(() => {}); });
      await sctx.route(/\/api\/tv\/comments\/vvvvvvvvvv1\?/, (r) => r.fulfill({ json: { items: [
        { id: "UgzRoadie1", text: "A comment with replies", author: "@someone", likes: 3 }], more: false } }).catch(() => {}));
      await sctx.route(/\/api\/tv\/replies\/vvvvvvvvvv1\?/, (r) => { repliesAsked.push(new URL(r.request().url()).searchParams.get("parent"));
        return r.fulfill({ json: { items: [{ id: "UgzRoadie1.r1", text: "A reply to it", author: "@another" }] } }).catch(() => {}); });
      await sctx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const sp = await sctx.newPage();
      await sp.goto(BASE + "/next/#/search?in=youtube");
      const box = sp.locator("[data-ui=search-input]");
      await box.waitFor({ timeout: 30000 });
      await box.pressSequentially("roadie", { delay: 30 });
      const sug = await waitFor(sp, () => [...document.querySelectorAll("[data-ui=search-suggestion]")].map((x) => x.textContent.trim()).join("|"), null, { timeout: 10000 })
        .catch(() => "");
      ok(/roadie suggests one/.test(sug) && asked.some((q) => /^ro/.test(q || "")),
        `the new look: YouTube's suggestions while you type a YouTube search (${JSON.stringify({ sug, asked })})`);
      await sp.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      await sp.locator("[data-ui=youtube-comments-show]").click({ timeout: 30000 });
      await sp.locator("[data-ui=youtube-comment-replies]").first().click({ timeout: 15000 });
      const reply = await waitFor(sp, () => document.querySelector("[data-ui=youtube-reply]")?.innerText || "", null, { timeout: 10000 })
        .catch(() => "");
      ok(/A reply to it/.test(reply) && repliesAsked.includes("UgzRoadie1"), `the new look: a comment's replies open under it (${JSON.stringify({ reply, repliesAsked })})`);
      await sctx.unrouteAll({ behavior: "ignoreErrors" });
      await sctx.close();
      await noError("YouTube suggestions and a comment's replies");
    }
    {   // (0.2.387, parity) the new look tells the server what today's page tells it: its script errors (/api/errors,
      // Server stats → What went wrong) and how long things took here (/api/tv/timings, Server stats → Speed: each
      // request, and Play to the picture)
      const rctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const errs = [], times = [];
      await rctx.route(/\/api\/errors$/, (r) => { errs.push(r.request().postDataJSON()); return r.fulfill({ json: { ok: true } }).catch(() => {}); });
      await rctx.route(/\/api\/tv\/timings$/, (r) => { times.push(...(r.request().postDataJSON().items || [])); return r.fulfill({ json: { ok: true } }).catch(() => {}); });
      await rctx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const rp = await rctx.newPage();
      await rp.goto(BASE + "/next/#/play/video:mmmmmmmmmm1");
      await rp.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => (v.currentSrc || v.src) && !v.paused && v.currentTime > 0), null, { timeout: 30000 }).catch(() => {});
      await rp.waitForTimeout(800);
      await rp.evaluate(() => setTimeout(() => { throw new Error("roadie parity check"); }, 0));
      await rp.waitForTimeout(500);
      await rp.evaluate(() => window.dispatchEvent(new Event("pagehide")));
      const until = async (fn, ms = 10000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (fn()) return true; await new Promise((r) => setTimeout(r, 200)); } return false; };
      ok(await until(() => errs.some((e) => /roadie parity check/.test(e.message))), `the new look: a script error is told to the server (${JSON.stringify(errs).slice(0, 200)})`);
      ok(await until(() => times.some((x) => /^GET \/api\//.test(x.name) && x.ms >= 0) && times.some((x) => x.name === "play: a video")),
        `the new look: its requests' times and Play to the picture are told to the server (${JSON.stringify(times.filter((x) => /^play|^GET \/api\/tv\/v/.test(x.name)).slice(0, 4))})`);
      await rctx.unrouteAll({ behavior: "ignoreErrors" });
      await rctx.close();
      await noError("errors and timings told to the server");
    }
    {   // (0.2.385, the owner's d4 on the gaps page) in the new look, as today's page: Pick back up?'s Not now (off that
      // row till it's played again; not Remove), and Pair a phone from the TV (Show a code, who paired, Unpair everyone)
      const pctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const now = Math.floor(Date.now() / 1000), hid = [];
      await pctx.route(/\/api\/tv\/addon\/pickup(\?|$)/, (r) => r.fulfill({ json: { items: [
        { type: "addon", id: "a:movie:tt0000045", kind: "movie", item: "tt0000045", name: "Old Movie", pos: 600, dur: 6000, updated: now - 30 * 86400, pickup: true },
        { type: "addon", id: "a:series:tt0000002:1:3", kind: "series", item: "tt0000002:1:3", show: "tt0000002", name: "Old Show", season: 1, episode: 3, pos: 100, dur: 1500, updated: now - 40 * 86400, pickup: true }] } }).catch(() => {}));
      await pctx.route(/\/api\/tv\/addon\/pickup\/hide$/, (r) => { hid.push(r.request().postDataJSON()); return r.fulfill({ json: { ok: true } }).catch(() => {}); });
      await pctx.addInitScript(FAKE);
      await pctx.addInitScript(() => { localStorage.setItem("encore.newLook", "1"); localStorage.setItem("tv.screenId", JSON.stringify("nlpairtv0001"));
        Object.assign(window.EncoreTVAndroid, { isTV: () => true, deviceName: () => "Den TV" }); });
      const pp = await pctx.newPage();
      await pp.goto(BASE + "/next/#/");
      const card = pp.locator('[data-row=pickup] [data-ui=wide-card-image]').first();
      await card.waitFor({ timeout: 30000 });
      await card.click({ button: "right" });
      const menu = await pp.$$eval("[data-ui=item-menu] [role=menuitem]", (m) => m.map((x) => x.dataset.name || x.textContent.trim()));
      await pp.click("[data-ui=item-menu] [data-name=not-now]");
      ok(await waitFor(pp, () => document.querySelectorAll("[data-row=pickup] [data-ui=wide-card-image]").length === 1, null, { timeout: 10000 }).then(() => true, () => false)
        && hid.length === 1 && hid[0].id === "a:movie:tt0000045" && !menu.includes("remove-resume"),
        `the new look: Pick back up?'s Not now takes it off the row (not Remove) (${JSON.stringify({ hid, menu })})`);
      // Pair a phone: this TV's code, a phone on another profile pairs by it, and Unpair everyone
      await pp.goto(BASE + "/next/#/settings?tab=account");
      await waitFor(page, () => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.some((x) => x.id === "nlpairtv0001")));
      await pp.click("[data-name=pair-show]", { timeout: 20000 });
      await waitFor(pp, () => /^\d{3} \d{3}$/.test(document.querySelector("[data-ui=pair-code-big]")?.textContent || ""), null, { timeout: 10000 });
      const code = (await pp.textContent("[data-ui=pair-code-big]")).replace(/\D/g, "");
      const qr = await pp.waitForSelector("[data-ui=pair-qr] svg", { timeout: 10000 }).then(() => true, () => false);
      ok(qr && /Nobody's paired yet/.test(await pp.textContent("[data-ui=pair-now]")), "the new look on a TV: Account → Pair a phone shows a code and its QR");
      await page.evaluate(() => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "pal2", password: "password99" }) }));
      const fc = await browser.newContext();
      const f = await fc.newPage();
      await f.goto(BASE + "/");
      const paired = await f.evaluate(async (c) => { await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "pal2", password: "password99" }) });
        return fetch("/api/tv/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: c }) }).then((r) => r.status); }, code);
      ok(paired === 200 && await waitFor(pp, () => /Paired now: pal2/.test(document.querySelector("[data-ui=pair-now]")?.textContent || ""), null, { timeout: 10000 }).then(() => true, () => false),
        `the new look on a TV: the code pairs another profile's phone, and it says who (${paired})`);
      await pp.click("[data-name=pair-done]");
      await pp.click("[data-name=pair-off]", { timeout: 10000 });
      ok(await waitFor(f, () => fetch("/api/tv/screens").then((r) => r.json()).then((d) => !d.screens.some((x) => x.id === "nlpairtv0001")), null, { timeout: 10000 }).then(() => true, () => false),
        "the new look on a TV: Unpair everyone: that phone doesn't list it any more");
      await fc.close();
      await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => fetch(`/api/admin/users/${d.users.find((u) => u.username === "pal2").id}`, { method: "DELETE" })));
      await pctx.unrouteAll({ behavior: "ignoreErrors" });
      await pctx.close();
      await noError("Not now and Pair a phone in the new look");
    }
    {   // (0.2.384, the owner's d3 on the gaps page) Discover's own filters on all of TMDB in the new look, as today's
      // Discover: sort, years, rating, age rating, language, length, status, first aired on, services (My services),
      // genres with or without, Hide what I've watched; kept in the address
      const dctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const asks = [];
      const OPTS = { types: [], genres: [{ id: 18, name: "Drama" }, { id: 27, name: "Horror" }, { id: 35, name: "Comedy" }], match: ["all", "any"],
        services: [{ id: 8, name: "Netflix", logo: null }, { id: 337, name: "Disney Plus", logo: null }], region: "GB", my_services: [8],
        sorts: [{ id: "popular", name: "Popular" }, { id: "rated", name: "Top rated" }, { id: "newest", name: "Newest" }], ratings: [0, 5, 6, 7, 8],
        certs: ["U", "PG", "12A", "15", "18"], languages: [{ id: "ko", name: "Korean" }, { id: "ja", name: "Japanese" }],
        runtimes: [{ id: "short", name: "Under 90 min" }, { id: "mid", name: "90 to 150 min" }, { id: "long", name: "Over 150 min" }], statuses: [], networks: [] };
      await dctx.route(/\/api\/tv\/addon\/discover\/options/, (r) => r.fulfill({ json: OPTS }).catch(() => {}));
      await dctx.route(/\/api\/tv\/addon\/discover\?/, (r) => { const q = new URL(r.request().url()).searchParams; asks.push(q);
        const n = asks.length;
        return r.fulfill({ json: { page: +(q.get("page") || 1), more: false, hidden: q.get("unseen") ? 2 : 0,
          items: [1, 2, 3].map((i) => ({ type: "title", kind: q.get("type") === "series" || q.get("type") === "anime" ? "series" : "movie",
            id: `tt99${String(n).padStart(3, "0")}0${i}`, name: `Found ${n}.${i}`, year: 2001, poster: null })) } }).catch(() => {}); });
      await dctx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const dp = await dctx.newPage();
      const last = () => Object.fromEntries(asks.at(-1) || []);
      const until = async (fn, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (fn()) return true; await new Promise((r) => setTimeout(r, 200)); } return false; };
      await dp.goto(BASE + "/next/#/discover/view:movie:tmdb");
      await dp.waitForSelector("[data-ui=tmdb-discover] [data-name=tmdb-genre]", { timeout: 30000 });
      ok(await until(() => asks.length > 0) && last().type === "movie" && !last().genres,
        `the new look: all of TMDB's movies, nothing set (${JSON.stringify(last())})`);
      await dp.click('[data-name=tmdb-genre][data-value="18"]');
      await dp.click('[data-name=tmdb-genre][data-value="27"]');
      await dp.click('[data-name=tmdb-genre][data-value="27"]');
      ok(await until(() => last().genres === "18" && last().without === "27"),
        `the new look's Discover: a genre with it, and one without it (${JSON.stringify(last())})`);
      await dp.click("[data-ui=tmdb-filter][data-name=years] button");
      await dp.click('[role=option]:has-text("1990s")');
      await dp.click("[data-ui=tmdb-filter][data-name=rating] button");
      await dp.click('[role=option]:has-text("7+")');
      await dp.click("[data-ui=tmdb-filter][data-name=lang] button");
      await dp.click('[role=option]:has-text("Korean")');
      await dp.click("[data-name=tmdb-mine]");
      await dp.click("[data-name=tmdb-unseen]");
      ok(await until(() => last().from === "1990" && last().to === "1999" && last().rating === "7" && last().lang === "ko" && last().services === "8" && last().unseen === "1"),
        `the new look's Discover: years, rating, language, My services, Hide what I've watched (${JSON.stringify(last())})`);
      const said = await dp.evaluate(() => document.querySelector("[data-ui=tmdb-summary]")?.textContent || "");
      ok(/^Popular · movies: Drama · not Horror · 1990–1999 · 7\+ rating · in Korean · on .+ · not ones you've watched$/.test(said),
        `(0.2.426) the new look's Discover: one line says what's shown (${said})`);
      ok(await dp.waitForSelector("[data-ui=tmdb-hidden]", { timeout: 10000 }).then((e) => e.textContent()).then((x) => /2 you've watched/.test(x), () => false),
        "the new look's Discover: says how many you've watched were left out");
      const hash = await dp.evaluate(() => location.hash);
      ok(/tgenres=18/.test(hash) && /twithout=27/.test(hash) && /tfrom=1990/.test(hash) && /tunseen=1/.test(hash), `the new look's Discover: the filters are in the address (${hash})`);
      await dp.reload();
      await dp.waitForSelector("[data-ui=tmdb-discover] [data-name=tmdb-genre]", { timeout: 30000 });
      ok(await until(() => last().genres === "18" && last().lang === "ko") && await dp.$('[data-name=tmdb-genre][data-value="27"][data-state=not]'),
        `the new look's Discover: the filters come back with the page (${JSON.stringify(last())})`);
      await dp.click('[data-name=tmdb-kind][data-value=animemovie]');
      ok(await until(() => last().type === "animemovie" && !last().genres && !last().lang && last().rating === "7"),
        `the new look's Discover: Anime films (genres and language start again) (${JSON.stringify(last())})`);
      await dp.click("[data-name=tmdb-clear]");
      ok(await until(() => last().type === "animemovie" && Object.keys(last()).length <= 2), `the new look's Discover: Clear (${JSON.stringify(last())})`);
      // (0.2.426, the audit's m4) a second decade joins the first into a range, and Any clears the years
      const years = async (name) => { await dp.click("[data-ui=tmdb-filter][data-name=years] button"); await dp.click(`[role=option]:has-text("${name}")`); };
      await years("1990s");
      await until(() => last().from === "1990" && last().to === "1999");
      await years("2000s");
      const joined = await until(() => last().from === "1990" && last().to === "2009");
      await years("1970s");
      const back = await until(() => last().from === "1970" && last().to === "2009");
      const range = await dp.evaluate(() => document.querySelector("[data-ui=tmdb-summary]")?.textContent || "");
      await years("1980s");
      const inside = await until(() => last().from === "1980" && last().to === "1989");
      await years("Any");
      const none = await dp.waitForFunction(() => !/tfrom=|tto=/.test(location.hash), null, { timeout: 10000 }).then(() => true, () => false);   // (that answer is kept: nothing asked again)
      const all = await dp.evaluate(() => document.querySelector("[data-ui=tmdb-summary]")?.textContent || "");
      ok(joined && back && /1970–2009/.test(range) && inside && none && /anime films, everything$/.test(all),
        `(0.2.426) the new look's Discover: a later decade reaches the years forward, an earlier one back, one inside is that decade alone, Any clears them (${joined}, ${back}, ${range}, ${inside}, ${none}, ${all})`);
      await dctx.unrouteAll({ behavior: "ignoreErrors" });
      await dctx.close();
      await noError("Discover's own filters in the new look");
    }
    {   // (0.2.403, the owner: "make the default list on Discover the TMDB one" for Movies and Shows, unless you picked
      // another there on this device; Anime keeps its own lists)
      const octx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await octx.route(/\/api\/tv\/addon\/discover\/options/, (r) => r.fulfill({ json: { types: [], genres: [{ id: 18, name: "Drama" }], match: ["all"],
        services: [], region: "GB", my_services: [], sorts: [{ id: "popular", name: "Popular" }], ratings: [0], certs: [], languages: [],
        runtimes: [], statuses: [], networks: [] } }).catch(() => {}));
      await octx.route(/\/api\/tv\/addon\/discover\?/, (r) => r.fulfill({ json: { page: 1, more: false, items: [] } }).catch(() => {}));
      // (a device that never picked a list: what the page remembers goes, once)
      await octx.addInitScript(() => { localStorage.setItem("encore.newLook", "1");
        if (!sessionStorage.getItem("roadie-fresh")) { localStorage.removeItem("aiostreams-web-catalog"); sessionStorage.setItem("roadie-fresh", "1"); } });
      const op = await octx.newPage();
      const at = (rx) => op.waitForFunction((src) => new RegExp(src).test(decodeURIComponent(location.hash)), rx.source, { timeout: 20000 }).then(() => true, () => false);
      await op.goto(BASE + "/next/#/discover");
      ok(await at(/^#\/discover\/view:movie:tmdb/), "the new look's Discover opens on all of TMDB's movies (" + decodeURIComponent(await op.evaluate(() => location.hash)) + ")");
      const kinds = op.locator("[data-ui=pill-tabs][data-name=kind]");
      await kinds.locator("[data-ui=pill-tab]", { hasText: /^Shows$/ }).click({ timeout: 15000 });
      ok(await at(/^#\/discover\/view:series:tmdb/), "the new look's Discover: Shows opens on all of TMDB's shows (" + decodeURIComponent(await op.evaluate(() => location.hash)) + ")");
      await op.goto(BASE + "/next/#/discover/view:movie:top");
      await op.locator("[data-ui=pill-tabs][data-name=kind]").waitFor({ timeout: 20000 });
      await op.waitForTimeout(800);
      await op.goto(BASE + "/next/#/discover");
      ok(await at(/^#\/discover\/view:movie:top/), "the new look's Discover: a list you picked opens instead (" + decodeURIComponent(await op.evaluate(() => location.hash)) + ")");
      await kinds.locator("[data-ui=pill-tab]", { hasText: /^Anime$/ }).click({ timeout: 15000 });
      ok(await at(/^#\/discover\/view:anime:all/), "the new look's Discover: Anime keeps its own lists");
      await octx.close();
      await noError("Discover opens on all of TMDB");
    }
    {   // (0.2.383, the owner's d1 on the gaps page) nothing found to play in the new look: where else it streams, as
      // today's page (yours first, the others smaller, YouTube opens Encore's own, nothing known: Find where to watch it)
      const wctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const asked = [];
      await wctx.route(/\/api\/tv\/addon\/streams\//, (r) => r.fulfill({ json: { versions: [] } }).catch(() => {}));
      await wctx.route(/\/api\/tv\/addon\/where\//, (r) => { asked.push(new URL(r.request().url()).pathname + new URL(r.request().url()).search);
        return r.fulfill({ json: { region: "GB", link: null, anywhere: "https://www.justwatch.com/uk/search?q=Another",
          sites: [{ id: "nfx", name: "Netflix", url: "https://www.netflix.com/search?q=Another", mine: true },
            { id: "yt", name: "YouTube", url: "https://www.youtube.com/results?search_query=Another" },
            { id: "pv", name: "Prime Video", url: "https://www.primevideo.com/search?phrase=Another" }] } }).catch(() => {}); });
      await wctx.route(/^https:\/\/www\.(netflix|justwatch|primevideo)\.com\//, (r) => r.fulfill({ body: "<p>outside</p>", contentType: "text/html" }));
      await wctx.addInitScript(() => localStorage.setItem("encore.newLook", "1"));
      const wp = await wctx.newPage();
      await wp.goto(BASE + "/next/#/item/movie:tt0000045");
      await wp.click('[data-ui=item-action][data-name=versions]', { timeout: 30000 });
      await wp.waitForSelector("[data-ui=where-else] [data-name=where-site]", { timeout: 30000 }).catch(() => {});
      const got = await wp.$$eval("[data-ui=where-else] [data-name=where-site], [data-ui=where-else] [data-name=where-anywhere]", (b) => b.map((x) => x.textContent.trim()));
      ok(got[0] === "Watch on Netflix" && got.includes("YouTube") && got.includes("Prime Video") && got.some((x) => /JustWatch/.test(x)),
        `the new look: nothing found, where else it streams, yours first (${JSON.stringify(got)} ${JSON.stringify(asked)})`);
      ok(asked.some((u) => /^\/api\/tv\/addon\/where\/movie\/tt0000045\?name=/.test(u)), `the new look: asked for the movie by its id and name (${JSON.stringify(asked)})`);
      const [pop] = await Promise.all([wctx.waitForEvent("page", { timeout: 10000 }).catch(() => null),
        wp.click('[data-ui=where-else] [data-name=where-site]:has-text("Netflix")')]);
      ok(pop && /netflix\.com\/search/.test(pop.url()), `the new look: Watch on Netflix opens its search outside Encore (${pop?.url()})`);
      await pop?.close();
      await wp.click('[data-ui=where-else] [data-name=where-site]:has-text("YouTube")');
      ok(await waitFor(wp, () => /search/.test(location.hash) && /Another/.test(decodeURIComponent(location.hash)), null, { timeout: 10000, polling: 200 }).then(() => true, () => false),
        `the new look: YouTube opens Encore's own search (${await wp.evaluate(() => location.hash)})`);
      await wctx.unrouteAll({ behavior: "ignoreErrors" });
      await wctx.close();
      await noError("where else it streams in the new look");
    }
    {   // (0.2.382, the owner's c3 on the gaps page) a Live TV programme you're reminded of, at its start, in the new look:
      // "X is starting on Y" with Watch now (today's LiveRemind), and Watch now plays the channel
      const lctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await lctx.route(/\/api\/tv\/reminders(\?|$)/, (r) => {
        if (r.request().method() !== "GET") return r.continue();
        const now = Math.floor(Date.now() / 1000);
        return r.fulfill({ json: { now, items: [
          { key: "prog:lt:1:abcdefabcdef:" + (now - 30), at: now - 30, channel: "lt:1:abcdefabcdef", title: "Fake News at 6", name: "Channel One" },
          { key: "prog:lt:1:abcdefabcdef:" + (now + 7200), at: now + 7200, channel: "lt:1:abcdefabcdef", title: "Later show", name: "Channel One" }] } });
      });
      const lp = await lctx.newPage();
      await lp.goto(BASE + "/next/#/");
      const note = lp.locator("[data-sonner-toast]", { hasText: "Fake News at 6 is starting on Channel One" });
      const shown = await note.first().waitFor({ timeout: 20000 }).then(() => true, () => false);
      const later = await lp.locator("[data-sonner-toast]", { hasText: "Later show" }).count();
      ok(shown && later === 0, `the new look: a Live TV programme you're reminded of says so at its start ("X is starting on Y"), not before (${shown}, ${later})`);
      await note.first().getByRole("button", { name: "Watch now" }).click({ timeout: 5000 }).catch(() => {});
      ok(await lp.waitForFunction(() => /^#\/play\/channel(:|%3A)lt(:|%3A)1(:|%3A)abcdefabcdef/.test(location.hash), null, { timeout: 10000 }).then(() => true, () => false),
        `the new look: its Watch now plays the channel (${lp.url()})`);
      await lctx.unrouteAll({ behavior: "ignoreErrors" });
      await lctx.close();
      await noError("a Live TV reminder at its start");
    }
    {   // (0.2.381, the owner's c2 on the gaps page) things got ready early in the new look, as today's page: the first
      // Continue watching cards' versions, a movie's (or a show's next episode's) on its page, and a YouTube video you
      // rest on with the remote
      const rctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      const now = Math.floor(Date.now() / 1000), early = [], looked = [];
      await rctx.route(/\/api\/tv\/addon\/continue(\?|$)/, (r) => r.fulfill({ json: { items: [
        { type: "addon", id: "a:series:tt0000002:1:2", kind: "series", item: "tt0000002:1:2", show: "tt0000002", name: "Test Show", season: 1, episode: 2, pos: 100, dur: 1500, updated: now },
        { type: "addon", id: "a:movie:tt0000001", kind: "movie", item: "tt0000001", name: "Test Movie", pos: 60, dur: 6000, updated: now - 50 },
        { type: "addon", id: "a:movie:tt0000045", kind: "movie", item: "tt0000045", name: "Another", pos: 60, dur: 6000, updated: now - 90 }] } }));
      await rctx.route(/\/api\/tv\/feed(\?|$)/, (r) => r.fulfill({ json: { items: [1, 2, 3].map((n) => ({
        id: "vid0000000" + n, title: "Sub video " + n, channel: { name: "A channel", id: "UCaaaaaaaaaaaaaaaaaaaaaa" }, duration: 300 + n, views: 1000, published: now - 3600 * n })) } }));
      await rctx.route(/\/api\/tv\/addon\/prefetch$/, (r) => { early.push(r.request().postDataJSON()); return r.fulfill({ json: { started: 0 } }); });
      await rctx.route(/\/api\/tv\/prefetch\/[^/?]+/, (r) => { looked.push(new URL(r.request().url()).pathname.split("/").pop()); return r.fulfill({ json: { ok: true } }); });
      await rctx.addInitScript(FAKE);
      await rctx.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; localStorage.setItem("encore.newLook", "1"); });
      const rp = await rctx.newPage();
      const until = async (fn, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (fn()) return true; await new Promise((r) => setTimeout(r, 200)); } return false; };
      await rp.goto(BASE + "/next/#/");
      await until(() => early.some((b) => b.items?.length));
      const first = early.find((b) => b.items?.length)?.items || [];
      ok(first.length === 2 && first[0].kind === "series" && first[0].item === "tt0000002:1:2" && first[1].kind === "movie" && first[1].item === "tt0000001",
        `the new look: Continue watching's first two are got ready to play (${JSON.stringify(early)})`);
      // a YouTube video you rest on: Home's first press lands on it, and a moment later it's looked up ahead
      await rp.waitForSelector('[data-nav-start] [data-row^="yt-"] [data-ui=wide-card-image]', { timeout: 30000 }).catch(() => {});
      await rp.waitForTimeout(600);
      await rp.keyboard.press("ArrowDown");
      // (the card the press rests on: the first YouTube row's, which in the whole run can be another row than the feed's)
      const restOn = await rp.evaluate(() => { const a = document.activeElement;
        const card = /^video:([\w-]{11})$/.exec(a?.closest("[data-item]")?.dataset.item || "")?.[1];
        return card || /\/(?:item|play)\/video:([\w-]{11})/.exec(decodeURIComponent(a?.closest("a[href]")?.getAttribute("href") || ""))?.[1] || ""; });
      ok(!!restOn && await until(() => looked.includes(restOn), 6000), `the new look on a TV: a YouTube video you rest on is looked up ahead (${restOn} ${JSON.stringify(looked)})`);
      // a movie's page: its versions
      await rp.goto(BASE + "/next/#/item/movie:tt0000045");
      ok(await until(() => early.some((b) => b.items?.some((x) => x.kind === "movie" && x.item === "tt0000045"))),
        `the new look: a movie's page gets its versions ready (${JSON.stringify(early.slice(-2))})`);
      // a show's page (a page of its own: what this page asked for in the last 10 minutes isn't asked again)
      const had = early.length;
      const sp2 = await rctx.newPage();
      await sp2.goto(BASE + "/next/#/item/series:tt0000002");
      ok(await until(() => early.slice(had).some((b) => b.items?.some((x) => x.kind === "series" && /^tt0000002:\d+:\d+$/.test(x.item))), 20000),
        `the new look: a show's page gets its next episode's versions ready (${JSON.stringify(early.slice(-2))})`);
      await rctx.unrouteAll({ behavior: "ignoreErrors" });
      await rctx.close();
      await noError("things got ready early in the new look");
    }
    {   // (0.2.380, the owner's c1 on the gaps page) behind the scenes in the new look, as today's page: the TV home
      // screen's Play Next row from Continue watching (its cards open the new look's player when the app's own plays
      // there: "#/next/…", which today's page passes on), and this device's settings kept on the server and back after
      // a reinstall (the new look's own as "tv.nl.<name>", its switch, the profile's picks and the app's own)
      // (its own profile: a device kept for the test profile would be "your other TV" to a later test's new box)
      const KEY = "e".repeat(32);
      await page.evaluate(() => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "nlbox", password: "password99" }) }));
      const xctx = await browser.newContext({ viewport: { width: 1280, height: 720 } });
      const lp = await xctx.newPage();
      await lp.goto(BASE + "/");
      const seeded = await lp.evaluate(async (b) => {
        await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "nlbox", password: "password99" }) });
        return fetch("/api/tv/device-settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status);
      }, { device: KEY, name: "Next box", page: { "tv.nl.controls-time-left": true, "tv.encore.next.appPlayer": 1, "u:autoplay": false },
        app: { audio_delay_ms: 60, frame_rate: "movies" } });
      await lp.close();
      const now = Math.floor(Date.now() / 1000);
      await xctx.route(/\/api\/tv\/continue(\?|$)/, (r) => r.fulfill({ json: { items: [{ id: "vid00000001", title: "A video", channel: { name: "A channel" },
        thumb: "https://i.ytimg.com/vi/vid00000001/hqdefault.jpg", pos: 30, duration: 300, updated: now - 100 }] } }));
      await xctx.route(/\/api\/tv\/addon\/continue(\?|$)/, (r) => r.fulfill({ json: { items: [{ type: "addon", id: "a:series:tt0000002:1:2", kind: "series",
        item: "tt0000002:1:2", show: "tt0000002", name: "Test Show", episode_name: "Episode 2", season: 1, episode: 2,
        thumb: "https://image.tmdb.org/t/p/w780/x.jpg", pos: 100, dur: 1500, updated: now }] } }));
      await xctx.addInitScript(FAKE);
      await xctx.addInitScript((key) => {
        window.__devApp = JSON.parse(sessionStorage.getItem("__devApp") || '{"audio_delay_ms":0,"frame_rate":"all"}');
        window.__devSet = JSON.parse(sessionStorage.getItem("__devSet") || "[]");
        Object.assign(window.EncoreTVAndroid, {
          isTV: () => true, deviceKey: () => key, deviceName: () => "Next box",
          deviceSettings: () => JSON.stringify(window.__devApp),
          setDeviceSettings: (j) => {
            const o = JSON.parse(j);
            window.__devSet.push(o); Object.assign(window.__devApp, o);
            sessionStorage.setItem("__devApp", JSON.stringify(window.__devApp)); sessionStorage.setItem("__devSet", JSON.stringify(window.__devSet));
          },
          setWatchNext: (j) => window.__fake.log.push(["watchNext", JSON.parse(j)]),
        });
        localStorage.setItem("encore.newLook", "1");
      }, KEY);
      const xp = await xctx.newPage();
      await xp.goto(BASE + "/next/#/");
      // a reinstall: what was kept comes back (once), and it says so
      const said = await xp.waitForFunction(() => /This TV's settings are back/.test(document.querySelector("[data-sonner-toaster]")?.textContent || ""), null, { timeout: 30000 }).then(() => true, () => false);
      const back = await xp.evaluate(async () => {
        const me = await fetch("/api/me").then((r) => r.json());
        return { time: localStorage.getItem("aiostreams-web-controls-time-left"), player: localStorage.getItem("encore.next.appPlayer"),
          autoplay: localStorage.getItem(`tv.u${me.id}:autoplay`), set: window.__devSet };
      });
      ok(seeded === 200 && said && back.time === "true" && back.player === "1" && back.autoplay === "false" && back.set.length === 1
        && back.set[0].audio_delay_ms === 60 && back.set[0].frame_rate === "movies",
        `the new look in the app: after a reinstall its own settings, its switch, the profile's picks and the app's own come back, and it says so (${said}, ${JSON.stringify(back)})`);
      // and kept: the new look's own as "tv.nl.<name>", today's page keeps them too
      await xp.evaluate(() => localStorage.setItem("aiostreams-web-controls-clock", "false"));
      const kept = await waitFor(xp, async (k) => { const s = (await fetch(`/api/tv/device-settings?device=${k}`).then((r) => r.json())).settings;
        return s?.page?.["tv.nl.controls-time-left"] === true && s.page["tv.encore.newLook"] === 1 && s.app?.audio_delay_ms === 60 && s; }, KEY, { timeout: 45000, polling: 1000 }).catch(() => null);
      ok(!!kept && (await xp.evaluate(() => JSON.parse(localStorage.getItem("encore.next.kept") || "[]").includes("aiostreams-web-controls-time-left"))),
        `the new look in the app: this device's settings are kept on the server (${JSON.stringify(kept?.page)})`);
      // the TV home screen's Play Next row: Continue watching, newest first, into the new look's player
      const row = await waitFor(xp, () => window.__fake.log.filter((l) => l[0] === "watchNext").at(-1)?.[1]?.length === 2 && window.__fake.log.filter((l) => l[0] === "watchNext").at(-1)[1], null, { timeout: 20000 }).catch(() => null);
      ok(row?.[0]?.id === "a:series:tt0000002:1:2" && row[0].link === "#/next/play/episode:tt0000002:1:2" && row[0].sub === "S1 E2 · Episode 2"
        && /^https:/.test(row[0].art) && row[1]?.kind === "video" && row[1].link === "#/next/play/video:vid00000001?source=yt" && row[1].pos === 30,
        `the new look in the app: the TV home screen's Play Next row is Continue watching, opening the new look's player (${JSON.stringify(row)})`);
      // a card's link: today's page passes it on to the new look
      await xp.goto(BASE + "/#/next/play/episode:tt0000002:1:2");
      ok(await xp.waitForFunction(() => location.pathname === "/next/" && /^#\/play\/episode(:|%3A)tt0000002/.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false),
        `a Play Next card into the new look: today's page passes "#/next/…" on (${xp.url()})`);
      // today's page keeps the new look's own when it saves
      await xp.goto(BASE + "/#/library");
      await xp.waitForSelector("#topbar:not([hidden])", { timeout: 20000 }).catch(() => {});
      const todays = await xp.evaluate(async (k) => { await DeviceSettings.save(); return (await api(`/api/tv/device-settings?device=${k}`)).settings?.page; }, KEY).catch((e) => String(e));
      ok(todays?.["tv.nl.controls-time-left"] === true && todays["tv.encore.newLook"] === 1,
        `device settings: today's page keeps the new look's own when it saves (${JSON.stringify(todays)})`);
      await xctx.close();
      await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => fetch(`/api/admin/users/${d.users.find((u) => u.username === "nlbox").id}`, { method: "DELETE" })));
      await noError("the Play Next row and this device's settings in the new look");
    }
    {   // (0.2.379, the owner's b1-b4 on the gaps page) the remote in the new look on a TV: the app's Back closes an open
      // menu first (the page asks for it), goes Home from a top tab and leaves from Home (setBack); a text box waits for
      // OK before the keyboard; the Search/Assistant key's words search YouTube; Home starts on the first YouTube card
      const kctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      // (videos from your subscriptions, for Home's first YouTube row)
      await kctx.route(/\/api\/tv\/feed(\?|$)/, (r) => r.fulfill({ json: { items: [1, 2, 3].map((n) => ({
        id: "vid0000000" + n, title: "Sub video " + n, channel: { name: "A channel", id: "UCaaaaaaaaaaaaaaaaaaaaaa" }, duration: 300 + n, views: 1000, published: Math.floor(Date.now() / 1000) - 3600 * n })) } }));
      await kctx.addInitScript(FAKE);
      await kctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        window.EncoreTVAndroid.voiceSearch = () => window.__fake.log.push(["voice"]);
        localStorage.setItem("encore.newLook", "1");
      });
      const kp = await kctx.newPage();
      const send = (m) => kp.evaluate((j) => window.__encoreTVNative(j), JSON.stringify(m));
      await kp.goto(BASE + "/next/#/");
      // Home: the first press lands on the first YouTube row's first card
      await kp.waitForSelector('[data-nav-start] [data-row^="yt-"] [data-ui=wide-card-image]', { timeout: 30000 }).catch(() => {});
      await kp.waitForTimeout(800);
      const had = await kp.evaluate(() => { const a = document.activeElement; return a === document.body ? "body" : a?.dataset?.ui || a?.tagName; });
      await kp.keyboard.press("ArrowDown");
      await kp.waitForTimeout(400);
      await kp.evaluate((h) => { window.__had = h; }, had);
      const start = await kp.evaluate(() => {
        const a = document.activeElement, row = a?.closest("[data-row]");
        const rows = [...document.querySelectorAll('[data-nav-start] [data-row^="yt-"]')].filter((r) => r.querySelector("[data-ui=wide-card-image]"));
        return { row: row?.dataset.row, first: !!row && rows[0] === row && !!a.closest("[data-nav-start]"), tag: a?.tagName, on: a?.dataset?.ui || a?.dataset?.name || a?.getAttribute("aria-label") || a?.textContent?.slice(0, 40), marks: document.querySelectorAll("[data-nav-start]").length, yt: [...document.querySelectorAll("[data-row]")].map((r) => r.dataset.row + ":" + r.querySelectorAll("[data-ui=wide-card-image]").length).join(","), hash: location.hash, had: window.__had };
      });
      ok(start.first && /^yt-/.test(start.row || ""), `the new look on a TV: Home's first press lands on the first YouTube row's first card (${JSON.stringify(start)})`);
      ok(await waitFor(kp, () => window.__fake.log.filter((l) => l[0] === "setBack").at(-1)?.[1] === "home", null, { timeout: 5000 }).catch(() => false),
        "the new look on a TV: on Home the app's Back asks, then leaves");
      await kp.evaluate(() => { location.hash = "#/discover"; });
      ok(await waitFor(kp, () => window.__fake.log.filter((l) => l[0] === "setBack").at(-1)?.[1] === "tab", null, { timeout: 5000 }).catch(() => false),
        `the new look on a TV: from a top tab the app's Back goes Home (${JSON.stringify(await kp.evaluate(() => [location.hash, window.__fake.log.filter((l) => l[0] === "setBack")]))})`);
      // an open menu takes Back first
      await kp.evaluate(() => { location.hash = "#/item/series:tt0000002"; });
      ok(await waitFor(kp, () => window.__fake.log.filter((l) => l[0] === "setBack").at(-1)?.[1] === "", null, { timeout: 5000 }).catch(() => false),
        "the new look on a TV: elsewhere the app's Back is the page's own (back a page)");
      const ep = kp.getByRole("button", { name: /^1\. Episode 1/ }).first();
      await ep.waitFor({ timeout: 20000 }).catch(() => {});
      await ep.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 }).catch(() => {});
      const menu = await kp.waitForSelector("[data-ui=item-menu]", { timeout: 10000 }).then(() => true, () => false);
      const asked = await waitFor(kp, () => window.__fake.log.filter((l) => l[0] === "backWanted").at(-1)?.[1] === true, null, { timeout: 5000 }).catch(() => false);
      await send({ type: "command", name: "back" });
      const shut = await kp.waitForSelector("[data-ui=item-menu]", { state: "detached", timeout: 5000 }).then(() => true, () => false);
      const freed = await waitFor(kp, () => window.__fake.log.filter((l) => l[0] === "backWanted").at(-1)?.[1] === false, null, { timeout: 5000 }).catch(() => false);
      ok(menu && asked && shut && freed && /item(\/|%2F)series/.test(kp.url()),
        `the new look on a TV: an open menu asks the app for Back, and Back closes it, not the page (${menu}, ${asked}, ${shut}, ${freed}, ${kp.url()})`);
      await send({ type: "command", name: "back" });
      ok(await kp.waitForFunction(() => /discover/.test(location.hash), null, { timeout: 5000 }).then(() => true, () => false),
        `the new look on a TV: with nothing open the app's Back goes back a page (${kp.url()})`);
      // a text box: read-only until OK, then the keyboard
      await kp.evaluate(() => { location.hash = "#/search"; });
      const box = await waitFor(kp, () => { const b = document.querySelector("input[data-ui=search-input],[data-ui=search-input] input"); return b && { ro: b.readOnly, lock: b.dataset.tvlock }; }, null, { timeout: 15000 }).catch(() => null);
      const before = await kp.evaluate(() => window.__fake.log.filter((l) => l[0] === "showKeyboard").length);
      await kp.focus("input[data-ui=search-input],[data-ui=search-input] input");
      await kp.keyboard.press("Enter");
      const after = await kp.evaluate(() => { const b = document.querySelector("input[data-ui=search-input],[data-ui=search-input] input"); return { ro: b.readOnly, kb: window.__fake.log.filter((l) => l[0] === "showKeyboard").length }; });
      ok(box?.ro === true && box?.lock === "1" && !after.ro && after.kb === before + 1,
        `the new look on a TV: a text box waits for OK before the keyboard comes up (${JSON.stringify([box, before, after])})`);
      // the Search/Assistant key: the app's words search YouTube
      await kp.evaluate(() => { location.hash = "#/"; });
      await kp.waitForTimeout(300);
      await send({ type: "command", name: "search", text: "lofi beats" });
      ok(await kp.waitForFunction(() => /#\/search\?/.test(location.hash) && /q=lofi(\+|%20)beats/.test(location.hash) && /in=youtube/.test(location.hash), null, { timeout: 5000 }).then(() => true, () => false),
        `the new look on a TV: the remote's Search or Assistant key searches YouTube for the words (${kp.url()})`);
      ok(await kp.waitForSelector("[data-ui=search-voice]", { timeout: 5000 }).then(() => true, () => false),
        "the new look on a TV: the Search page has the mic (the app's speech prompt)");
      await kctx.close();
      await noError("the remote in the new look on a TV");
    }
    {   // (0.2.378, the owner's a8 on the gaps page) through the TV app's own player: More → Wrong episode? and CC →
      // Caption style… over the video (the app's Back takes them away, not the video), the app's stalls and playback
      // health for Server stats, an episode stopped in its credits counted as watched, and the Versions list's warnings
      // and what's really in a version
      const wctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await wctx.addInitScript(FAKE);
      await wctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        window.EncoreTVAndroid.setCaptionStyle = (j) => window.__fake.log.push(["cc", JSON.parse(j)]);
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        localStorage.removeItem("tv.cc");
      });
      const reports = [], beats = [], saved = [];
      await wctx.route(/\/api\/tv\/(report|playing|positions)$/, (r) => {
        const what = new URL(r.request().url()).pathname.split("/").pop(), body = r.request().postDataJSON();
        (what === "report" ? reports : what === "playing" ? beats : saved).push(body);
        return r.continue();
      });
      const wp = await wctx.newPage();
      const send = (m) => wp.evaluate((j) => window.__encoreTVNative(j), JSON.stringify(m));
      await wp.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      const id = await waitFor(wp, () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]).find((p) => /tt0000002/.test(p.id))?.id, null, { timeout: 30000 }).catch(() => null);
      await wp.evaluate(() => { window.__fake.P.hold = true; });
      const told = await waitFor(wp, () => window.__fake.metas.some((m) => /tt0000002:1:2/.test(m.id) && m.wrongep), null, { timeout: 10000 }).catch(() => false);
      ok(!!id && told, `the new look through the TV app's player: an episode's More has Wrong episode? (${JSON.stringify(await wp.evaluate(() => window.__fake.metas.slice(-2)))})`);
      await send({ type: "command", name: "overlay", on: true });
      await send({ type: "command", name: "action", what: "wrongep" });
      const wrong = await wp.waitForSelector("[data-name=wrong-episode]", { timeout: 10000 }).then(() => true, () => false);
      await new Promise((r) => setTimeout(r, 900));
      const kept = !(await wp.evaluate(() => window.__fake.log.some((l) => l[0] === "closeOverlay")));
      await send({ type: "command", name: "back" });
      const gone = await wp.waitForSelector("[data-name=wrong-episode]", { state: "detached", timeout: 5000 }).then(() => true, () => false);
      const closed = await wp.evaluate(() => window.__fake.log.at(-1)?.[0] === "closeOverlay" && !window.__fake.log.some((l) => l[0] === "back"));
      ok(wrong && kept && gone && closed && /tt0000002(:|%3A)1(:|%3A)2/.test(wp.url()),
        `the new look through the TV app's player: More → Wrong episode? shows over the video, and the app's Back takes it away, not the video (${wrong}, ${kept}, ${gone}, ${closed})`);
      await send({ type: "command", name: "overlay", on: true });
      await send({ type: "command", name: "action", what: "ccstyle" });
      const cc = await wp.waitForSelector("[data-name=caption-style]", { timeout: 10000 }).then(() => true, () => false);
      await wp.click("[data-name=cc-reset]");
      const look = await waitFor(wp, () => window.__fake.log.filter((l) => l[0] === "cc").at(-1)?.[1], null, { timeout: 5000 }).catch(() => null);
      await wp.click("[data-name=cc-done]");
      ok(cc && look?.size === 1 && look?.color === "#FFFFFF" && (await wp.evaluate(() => localStorage.getItem("tv.cc"))) === "{}",
        `the new look through the TV app's player: CC → Caption style… sets how the app's player draws subtitles, kept on this device (${JSON.stringify(look)})`);
      // the app's stall, and the heartbeat's playback health
      await send({ type: "stall", id, why: "stuck loading" });
      const t0 = Date.now();
      while (Date.now() - t0 < 10000 && !reports.some((x) => /Stalled \(stuck loading\)/.test(x.message))) await new Promise((r) => setTimeout(r, 200));
      const stall = reports.find((x) => /Stalled/.test(x?.message));
      ok(stall?.engine === "app" && stall?.recovered === true && /tt0000002/.test(stall?.video?.id || ""),
        `the new look through the TV app's player: the app's stalls go to Server stats' What went wrong (${JSON.stringify(stall)})`);
      // (stopped 15 s from the end of a 5-minute episode: in its last 30 s, with no credits known)
      await send({ type: "state", id, pos: 285, dur: 300, playing: false });
      const t1 = Date.now();
      while (Date.now() - t1 < 10000 && !saved.some((x) => x?.dur === 300)) await new Promise((r) => setTimeout(r, 200));
      const last = saved.filter((x) => x?.dur === 300).at(-1);
      ok(last?.pos === 300, `the new look: an episode stopped at its credits (its last 30 s) is saved as watched (${JSON.stringify(last && { pos: last.pos, dur: last.dur })})`);
      const health = beats.filter((x) => x?.health).at(-1)?.health;
      ok(health && typeof health.play === "number" && typeof health.wait === "number" && typeof health.stalls === "number",
        `the new look: the heartbeat carries playback health for Server stats (${JSON.stringify(health)})`);
      await wctx.close();
      // the Versions list: what's really in a version, an added addon's, and a warning
      const vctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
      await vctx.route(/\/api\/tv\/addon\/streams\/series\/tt0000002(:|%3A)1(:|%3A)3/, async (r) => {
        const res = await r.fetch(), j = await res.json(), vs = j.versions || [];
        if (vs[0]) Object.assign(vs[0], { probe: { audio: [{ lang: "jpn", channels: 2 }, { lang: "eng", channels: 6 }], subs: [{ lang: "eng" }] }, from: "Another addon" });
        if (vs[1]) Object.assign(vs[1], { fits: false, kbps: 25000 });
        await r.fulfill({ response: res, json: j });
      });
      const vp = await vctx.newPage();
      await vp.goto(BASE + "/next/#/item/series:tt0000002?pick=episode:tt0000002:1:3");
      const text = await waitFor(vp, () => { const t = document.body.innerText; return /From Another addon/.test(t) && t; }, null, { timeout: 30000 }).catch(() => "");
      ok(/✓ Japanese 2\.0, English 5\.1 · Subtitles: English/.test(text) && /From Another addon/.test(text) && /may stall on this connection \(25 Mbps\)/.test(text),
        `the new look's Versions list: what's really in a version, an added addon's name, and its warnings (${(text.match(/✓[^\n]*|From [^\n]*|⚠[^\n]*/g) || []).join(" | ")})`);
      await vctx.unrouteAll({ behavior: "ignoreErrors" });
      await vctx.close();
      await noError("the TV app's More and CC, stalls and health, the credits, and the Versions list's lines");
    }
    {   // (0.2.422, the audit's m1) while a movie or an episode plays in the app: a TV's Down opens the page's panel
      // (Up next: the season's next episodes; About, with the version playing; Other versions… over it), and a phone's
      // page under the video has the show's name as a link, the version playing with why it may not play well, and
      // More in season N
      const mctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await mctx.addInitScript(FAKE);
      await mctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      const mp = await mctx.newPage();
      const mErrs = []; mp.on("pageerror", (e) => mErrs.push(String(e)));
      const send = (m) => mp.evaluate((j) => window.__encoreTVNative(j), JSON.stringify(m));
      const plays = (pg, re) => waitFor(pg, (src) => window.__fake.log.some((l) => l[0] === "play" && new RegExp(src).test(l[1].id)), re, { timeout: 30000 }).catch(() => false);
      await mp.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      await plays(mp, "tt0000002:1:2");
      await mp.evaluate(() => { window.__fake.P.hold = true; });
      await waitFor(mp, () => window.__fake.metas.some((m) => /tt0000002:1:2/.test(m.id) && m.wrongep), null, { timeout: 10000 }).catch(() => false);
      await send({ type: "command", name: "overlay", on: true });
      const panel = await mp.waitForSelector("[data-ui=tv-panel][data-kind=title]", { timeout: 10000 }).then(() => true, () => false);
      const rows = await waitFor(mp, () => document.querySelectorAll("[data-ui=tv-panel] [data-ui=player-episode]").length, null, { timeout: 15000 }).catch(() => 0);
      const inIt = await mp.evaluate(() => !!document.activeElement?.closest("[data-ui=tv-panel]") && document.documentElement.hasAttribute("data-tv-panel"));
      await new Promise((r) => setTimeout(r, 900));
      const stays = !(await mp.evaluate(() => window.__fake.log.some((l) => l[0] === "closeOverlay")));
      ok(panel && rows > 0 && inIt && stays,
        `(0.2.422) the new look through the TV app's player: Down on an episode opens the panel, Up next has the season's next episodes (${panel}, ${rows}, ${inIt}, ${stays})`);
      await mp.locator("[data-ui=tv-panel-tab][data-name=about]").click();
      const about = await waitFor(mp, () => {
        const p = document.querySelector("[data-ui=tv-panel]");
        return p?.querySelector("[data-ui=tv-panel-body]")?.dataset.tab === "about" && !!p.querySelector("[data-ui=tv-panel-title]")?.innerText
          && !!p.querySelector("[data-ui=playing-version-name]")?.innerText && !!p.querySelector("[data-name=panel-show]");
      }, null, { timeout: 10000 }).catch(() => false);
      await mp.locator("[data-ui=tv-panel] [data-name=panel-versions]").click();
      const vers = await waitFor(mp, () => [...document.querySelectorAll("[data-ui=version-name]")].some((e) => getComputedStyle(e).visibility === "visible")
        && !!document.querySelector("[data-ui=tv-panel]"), null, { timeout: 20000 }).catch(() => false);
      ok(!!about && !!vers, `(0.2.422) the new look's panel for an episode: About names it and the version playing, and Other versions… opens over the panel (${!!about}, ${!!vers}, ${mp.url()})`);
      await mp.keyboard.press("Escape");
      await waitFor(mp, () => !document.querySelector("[data-ui=version-name]"), null, { timeout: 10000 }).catch(() => false);
      if (!(await mp.locator("[data-ui=tv-panel]").count())) await send({ type: "command", name: "overlay", on: true });
      await mp.locator("[data-ui=tv-panel]").waitFor({ timeout: 10000 }).catch(() => {});
      await send({ type: "command", name: "back" });
      const shut = await waitFor(mp, () => !document.querySelector("[data-ui=tv-panel]") && !document.documentElement.hasAttribute("data-tv-panel")
        && window.__fake.log.at(-1)?.[0] === "closeOverlay" && /tt0000002(:|%3A)1(:|%3A)2/.test(location.hash), null, { timeout: 10000 }).catch(() => false);
      ok(!!shut, `(0.2.422) the new look's panel for an episode: the app's Back closes it, the episode playing on (${mp.url()})`);
      await send({ type: "command", name: "overlay", on: true });
      await mp.locator("[data-ui=tv-panel] [data-ui=player-episode]").first().click({ timeout: 15000 }).catch(() => {});
      const nextOne = await plays(mp, "tt0000002:1:3");
      const gone = await waitFor(mp, () => !document.querySelector("[data-ui=tv-panel]"), null, { timeout: 10000 }).catch(() => false);
      ok(!!nextOne && !!gone && !mErrs.length, `(0.2.422) the new look's panel for an episode: an episode in Up next plays it, the panel closed (${!!nextOne}, ${!!gone}, ${mErrs.join(" | ")})`);
      await mctx.close();
      // a phone: the page under the app's video
      const hctx = await browser.newContext({ viewport: { width: 412, height: 900 }, storageState: await ctx.storageState() });
      await hctx.addInitScript(FAKE);
      await hctx.addInitScript(() => { localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1"); });
      await hctx.route(/\/api\/tv\/addon\/streams\/series\/tt0000002(:|%3A)1(:|%3A)2(\?|$)/, async (r) => {
        const res = await r.fetch().catch(() => null);
        if (!res) return;
        const j = await res.json();
        for (const v of j.versions || []) Object.assign(v, { fits: false, kbps: 25000 });
        await r.fulfill({ response: res, json: j });
      });
      const hp = await hctx.newPage();
      const hErrs = []; hp.on("pageerror", (e) => hErrs.push(String(e)));
      await hp.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      await hp.locator("[data-ui=app-watch]").waitFor({ timeout: 30000 }).catch(() => {});
      const show = await waitFor(hp, () => document.querySelector("[data-ui=app-watch] [data-name=app-watch-show]")?.getAttribute("href") || "", null, { timeout: 15000 }).catch(() => "");
      const ver = await waitFor(hp, () => document.querySelector("[data-ui=app-watch] [data-ui=playing-version-name]")?.innerText || "", null, { timeout: 15000 }).catch(() => "");
      const warn = await hp.evaluate(() => document.querySelector("[data-ui=app-watch] [data-ui=playing-version-warning]")?.innerText || "");
      ok(/series(:|%3A)tt0000002/.test(show) && !!ver && /may stall on this connection \(25 Mbps\)/.test(warn),
        `(0.2.422) the new look in the app (a phone), an episode playing: the show's name is a link, and the version playing is named with why it may not play well (${show}, ${ver}, ${warn})`);
      const more = await waitFor(hp, () => document.querySelectorAll("[data-ui=app-watch-season] [data-ui=player-episode]").length, null, { timeout: 15000 }).catch(() => 0);
      const head = await hp.evaluate(() => document.querySelector("[data-ui=app-watch-season] h2")?.innerText || "");
      await hp.locator("[data-ui=app-watch-season] [data-ui=player-episode]").first().click({ timeout: 15000 }).catch(() => {});
      const third = await plays(hp, "tt0000002:1:3");
      ok(more > 0 && /More in season 1/.test(head) && !!third && !hErrs.length,
        `(0.2.422) the new look in the app (a phone), an episode playing: More in season 1 lists what's after it, and a tap plays one (${more}, ${head}, ${!!third}, ${hErrs.join(" | ")})`);
      await hctx.unrouteAll({ behavior: "ignoreErrors" });
      await hctx.close();
    }
    {   // (0.2.424, the audit's m4) the Versions list: today's chips (Resolution, HDR, Source, Size, with counts,
      // remembered on this device; a pinned version stays whatever they say) and each row's marks
      const cctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
      let total = 0;
      await cctx.route(/\/api\/tv\/addon\/streams\/series\/tt0000002(:|%3A)1(:|%3A)3(\?|$)/, async (r) => {
        const res = await r.fetch().catch(() => null);
        if (!res) return;
        const j = await res.json(), vs = j.versions || [];
        total = vs.length;
        vs.forEach((v, i) => Object.assign(v, i % 2
          ? { height: 2160, hdr: true, dv: false, size: 40e9, filename: `Show.S01E03.2160p.REMUX.${i}.mkv`, pinned: false, rd: null, borrow: null }
          : { height: 1080, hdr: false, dv: false, size: 4e9, filename: `Show.S01E03.1080p.WEB-DL.${i}.mkv`, pinned: false, rd: null, borrow: null }));
        if (vs[0]) Object.assign(vs[0], { pinned: true, borrow: { state: "ready", from: "another" } });
        if (vs[1]) vs[1].rd = { ready: true };
        if (vs[2]) vs[2].rd = { progress: 42 };
        await r.fulfill({ response: res, json: j });
      });
      const cp = await cctx.newPage();
      const cErrs = []; cp.on("pageerror", (e) => cErrs.push(String(e)));
      const open = async () => { await cp.goto("about:blank"); await cp.goto(BASE + "/next/#/item/series:tt0000002?pick=episode:tt0000002:1:3"); await cp.locator("[data-ui=version-name]").first().waitFor({ timeout: 30000 }).catch(() => {}); };
      const look = () => cp.evaluate(() => ({
        chips: [...document.querySelectorAll("[data-ui=versions-chip][data-group]")].map((c) => `${c.dataset.group}:${c.dataset.value}=${c.dataset.count}${c.getAttribute("aria-pressed") === "true" ? "*" : ""}`).join(" "),
        rows: document.querySelectorAll("[data-ui=version]").length,
        marks: [...document.querySelectorAll("[data-ui=version-marks]")].map((m) => m.textContent).join(" | "),
        count: document.querySelector("[data-ui=versions-count]")?.textContent || "" }));
      await open();
      const first = await look();
      const big = Math.floor(total / 2), small = total - big;
      ok(total >= 2 && first.rows === total && first.chips.includes(`res:4k=${big}`) && first.chips.includes(`res:1080=${small}`) && /hdr:hdr=/.test(first.chips) && /src:remux=/.test(first.chips) && /size:l=/.test(first.chips),
        `(0.2.424) the new look's Versions list: chips for Resolution, HDR, Source and Size, each with its count (${JSON.stringify(first)})`);
      ok(/Pinned/.test(first.marks) && /English audio added/.test(first.marks) && /On Real-Debrid/.test(first.marks) && (total < 3 || /Real-Debrid 42%/.test(first.marks)),
        `(0.2.424) the new look's Versions list: a row's marks (Pinned, English audio added, On Real-Debrid, how far it is) (${first.marks})`);
      await cp.locator("[data-ui=versions-chip][data-group=res][data-value='4k']").click({ timeout: 10000 }).catch(() => {});
      await waitFor(cp, (n) => document.querySelectorAll("[data-ui=version]").length === n, big + 1, { timeout: 10000 }).catch(() => {});
      const picked = await look();
      await open();
      await waitFor(cp, (n) => document.querySelectorAll("[data-ui=version]").length === n, big + 1, { timeout: 10000 }).catch(() => {});
      const again = await look();
      ok(picked.rows === big + 1 && new RegExp(`^${big} of ${total} versions`).test(picked.count) && again.rows === big + 1 && /res:4k=\d+\*/.test(again.chips),
        `(0.2.424) the new look's Versions list: 4K leaves its versions and the pinned one, says how many, and is remembered (${JSON.stringify(picked)}, ${JSON.stringify(again)})`);
      await cp.locator("[data-ui=versions-chip][data-name=clear]").click({ timeout: 10000 }).catch(() => {});
      await waitFor(cp, (n) => document.querySelectorAll("[data-ui=version]").length === n, total, { timeout: 10000 }).catch(() => {});
      const cleared = await look();
      ok(cleared.rows === total && !/\*/.test(cleared.chips) && !cErrs.length, `(0.2.424) the new look's Versions list: Clear shows them all again (${JSON.stringify(cleared)}, ${cErrs.join(" | ")})`);
      await cctx.unrouteAll({ behavior: "ignoreErrors" });
      await cctx.close();
    }
    {   // (0.2.425, the rest of the audit's m4) card notes (Next: S2 E3 on a search's card, from Trakt on Your list), a
      // search that says when some of your addon's searches didn't answer (with Try again), a person's department and
      // Known for, and More like this after a show's last episode out
      const nctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
      let searches = 0;
      await nctx.route(/\/api\/tv\/addon\/search\?/, async (r) => {
        const res = await r.fetch().catch(() => null);
        if (!res) return;
        const j = await res.json();
        searches += 1;
        if (searches === 1) Object.assign(j, { missed: 1, catalogs: 3 });
        else Object.assign(j, { missed: 0 });
        for (const row of j.rows || []) for (const it of row.items || []) if (it && it.kind === "series" && it.id === "tt0000002") it.next = "S2 E3";
        await r.fulfill({ response: res, json: j });
      });
      await nctx.route(/\/api\/tv\/addon\/library(\?|$)/, async (r) => {
        if (r.request().method() !== "GET") return r.continue();
        const res = await r.fetch().catch(() => null);
        if (!res) return;
        const j = await res.json();
        j.items = [{ key: "movie:tt0000001", kind: "movie", id: "tt0000001", name: "Test Movie", status: "want", updated: Date.now() / 1000, source: "trakt" },
          ...(j.items || []).filter((i) => i.key !== "movie:tt0000001")];
        await r.fulfill({ response: res, json: j });
      });
      const np = await nctx.newPage();
      const nErrs = []; np.on("pageerror", (e) => nErrs.push(String(e)));
      await np.goto(BASE + "/next/#/search?in=titles&q=Test");
      const missed = await waitFor(np, () => document.querySelector("[data-ui=search-missed]")?.innerText || "", null, { timeout: 30000 }).catch(() => "");
      const nextNote = await waitFor(np, () => [...document.querySelectorAll("[data-ui=poster-card-note]")].map((n) => n.textContent).find((x) => /Next: S2 E3/.test(x)) || "", null, { timeout: 15000 }).catch(() => "");
      ok(/1 of your addon's 3 searches didn't answer in time/.test(missed) && /Next: S2 E3/.test(nextNote),
        `(0.2.425) the new look's search: says when some of your addon's searches didn't answer, and a show you're partway through says its next episode (${missed.replace(/\s+/g, " ")}, ${nextNote})`);
      await np.locator("[data-ui=search-missed] [data-name=search-again]").click({ timeout: 10000 }).catch(() => {});
      const againGone = await np.waitForSelector("[data-ui=search-missed]", { state: "detached", timeout: 15000 }).then(() => true, () => false);
      const still = await np.evaluate(() => /Test Show/.test(document.body.innerText));
      ok(againGone && searches >= 2 && still, `(0.2.425) the new look's search: Try again asks afresh, and the note goes once they all answer (${againGone}, ${searches}, ${still})`);
      await np.goto(BASE + "/next/#/person/" + encodeURIComponent("person:A. Actor"));
      const dept = await waitFor(np, () => document.querySelector("[data-ui=person-department]")?.innerText || "", null, { timeout: 20000 }).catch(() => "");
      const known = await waitFor(np, () => { const r = document.querySelector("[data-row=person-known-for]"); const n = r ? r.querySelectorAll("a[href]").length : 0; return n && `${n}: ${r.innerText.replace(/\s+/g, " ").slice(0, 160)}`; }, null, { timeout: 20000 }).catch(() => "");
      ok(/Acting/.test(dept) && /Known for/.test(known) && /Test (Movie|Show)/.test(known), `(0.2.425) the new look, a person's page: their department and a Known for row (${dept}, ${known})`);
      await np.goto("about:blank");
      await np.goto(BASE + "/next/#/");
      const trakt = await waitFor(np, () => [...document.querySelectorAll("[data-row=library] [data-ui=poster-card-note]")].map((n) => n.textContent).join(" | "), null, { timeout: 30000 }).catch(() => "");
      ok(/from Trakt/.test(trakt) && !nErrs.length, `(0.2.425) the new look's Home: one on Your list from your Trakt watchlist says so (${trakt}, ${nErrs.join(" | ")})`);
      // a browser's player near the end of the show's last episode out (season 2's third: its fourth is next week's)
      const longEp = readFileSync(path.join(files, "long-episode.webm"));
      await nctx.route(/\/api\/tv\/addon\/media\/series\/tt0000002:2:3\//, (r) => {
        const m = /bytes=(\d+)-(\d*)/.exec(r.request().headers().range || "");
        const a = m ? +m[1] : 0, b = m && m[2] ? +m[2] : longEp.length - 1;
        return r.fulfill({ status: m ? 206 : 200, body: longEp.subarray(a, b + 1), contentType: "video/webm",
          headers: { "Accept-Ranges": "bytes", ...(m && { "Content-Range": `bytes ${a}-${b}/${longEp.length}` }) } });
      });
      await np.goto(BASE + "/next/#/play/episode:tt0000002:2:3");
      await np.waitForFunction(() => { const v = document.querySelector("video"); return !!v && v.duration > 300 && !v.paused; }, null, { timeout: 30000 }).catch(() => {});
      await np.evaluate(() => { const v = document.querySelector("video"); if (v) v.currentTime = v.duration - 8; });
      const endCard = await waitFor(np, () => document.querySelector("[data-ui=last-episode-card]")?.innerText || "", null, { timeout: 20000 }).catch(() => "");
      const noNext = !(await np.locator("[data-ui=next-episode-card]").count());
      await np.locator("[data-ui=last-episode-action][data-name=more-like]").click({ timeout: 10000 }).catch(() => {});
      const onShow = await np.waitForFunction(() => /#\/item\/series(:|%3A)tt0000002/.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false);
      ok(/The last episode out/i.test(endCard) && /More like this/.test(endCard) && noNext && onShow,
        `(0.2.425) the new look's player: near the end of a show's last episode out, a More like this card, which opens the show's page (${endCard.replace(/\s+/g, " ")}, ${noNext}, ${np.url()})`);
      await nctx.unrouteAll({ behavior: "ignoreErrors" });
      await nctx.close();
      // the TV app's own player: the app draws that card (told its buttons), and its first button opens the show's page
      const ectx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await ectx.addInitScript(FAKE);
      await ectx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
      });
      const ep = await ectx.newPage();
      await ep.goto(BASE + "/next/#/play/episode:tt0000002:2:3");
      const playing = await waitFor(ep, () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]).find((p) => /tt0000002:2:3/.test(p.id))?.id, null, { timeout: 30000 }).catch(() => null);
      await ep.evaluate(() => { window.__fake.P.dur = 300; window.__fake.P.pos = 280; });   // (to near its end; the clock held once the card is up)
      const appCard = await waitFor(ep, () => window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).map((l) => l[1]).at(-1), null, { timeout: 15000 }).catch(() => null);
      await ep.evaluate((id) => { window.__fake.P.hold = true; window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "now" })); }, playing);
      const appShow = await ep.waitForFunction(() => /#\/item\/series(:|%3A)tt0000002/.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false);
      ok(!!playing && appCard?.button === "More like this" && appCard?.dismiss === "Close" && !appCard?.seconds && appShow,
        `(0.2.425) the new look through the TV app's player: after a show's last episode out the app's card is More like this, nothing counting down, and it opens the show's page (${JSON.stringify(appCard)}, ${ep.url()})`);
      await ectx.close();
    }
    {   // (0.2.426, the audit's m4) on a computer: a ⋮ on the card under the mouse opens its menu, and Ctrl-click or a
      // middle click on an episode plays it in a new tab
      const kctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
      const kp = await kctx.newPage();
      const kErrs = []; kp.on("pageerror", (e) => kErrs.push(String(e)));
      await kp.goto(BASE + "/next/#/search?in=titles&q=Test");
      const card = kp.locator("main [data-item-menu] [data-ui=poster-card]").first();
      await card.waitFor({ timeout: 30000 }).catch(() => {});
      await card.hover({ timeout: 10000 }).catch(() => {});
      const dots = await kp.waitForSelector("[data-ui=card-more]", { timeout: 10000 }).then(() => true, () => false);
      await kp.locator("[data-ui=card-more]").click({ timeout: 10000 }).catch(() => {});
      const menu = await kp.waitForSelector("[data-ui=item-menu]", { timeout: 10000 }).then(() => true, () => false);
      ok(dots && menu, `(0.2.426) the new look on a computer: a ⋮ on the card under the mouse opens its menu (${dots}, ${menu})`);
      await kp.keyboard.press("Escape");
      await kp.goto(BASE + "/next/#/item/series:tt0000002");
      const epSel = "[data-ui=episode-card] [data-ui=episode-title], [data-ui=episode-list-item] [data-ui=episode-title]";
      await kp.locator(epSel).first().waitFor({ timeout: 30000 }).catch(() => {});
      const was = await kp.evaluate(() => location.hash);
      const opened = async (how) => {
        const tab = kctx.waitForEvent("page", { timeout: 10000 }).catch(() => null);
        await kp.locator(epSel).first().click({ timeout: 10000, ...how }).catch(() => {});
        const t = await tab;
        const url = t ? t.url() : "";
        if (t) await t.close().catch(() => {});
        return url;
      };
      const ctrl = await opened({ modifiers: ["Control"] });
      const middle = await opened({ button: "middle" });
      const stays = await kp.evaluate(() => location.hash) === was && !(await kp.locator("video").count());
      ok(/\/next\/#\/play\/episode:tt0000002:\d+:\d+/.test(ctrl) && /\/next\/#\/play\/episode:tt0000002:\d+:\d+/.test(middle) && stays && !kErrs.length,
        `(0.2.426) the new look on a computer: Ctrl-click or a middle click on an episode plays it in a new tab, this page staying (${ctrl}, ${middle}, ${stays}, ${kErrs.join(" | ")})`);
      await kctx.close();
    }
    {   // (0.2.377, the owner's a7 on the gaps page) the next episode opens in the version most like this one's (the same
      // binge group, release group, picture and sound: today's Titles.similar), and while one plays the next one's
      // version is read ahead (probe.py) and asked of the debrid service (debrid.ahead), as today's page does
      const lctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await lctx.addInitScript(FAKE);
      await lctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        localStorage.removeItem("aiostreams-web-last-versions");
        for (const k of Object.keys(localStorage)) if (/:like:tt0000002$/.test(k)) localStorage.removeItem(k);
      });
      // (episode 2's versions all one release; episode 3's alike in all but that, and only its last one of the same release)
      let wantV = null, firstV = null;
      await lctx.route(/\/api\/tv\/addon\/streams\/series\/tt0000002(:|%3A)1(:|%3A)(2|3)(\?|$)/, async (r) => {
        // (one still on its way as the context closes: nothing to answer)
        const res = await r.fetch().catch(() => null);
        if (!res) return;
        const j = await res.json(), vs = j.versions || [];
        const three = /1(:|%3A)3(\?|$)/.test(r.request().url());
        const base = { ...vs[0] };
        vs.forEach((v, i) => {
          const same = !three || i === vs.length - 1;
          if (three) Object.assign(v, { codec: base.codec, height: base.height, hdr: base.hdr, dv: base.dv, audio: base.audio, lang: base.lang,
            container: base.container, size: base.size, cached: true, other: false, cut_short: null, removed: null, fits: true });
          v.binge = same ? "fake-binge" : `other-${i}`;
          v.filename = `Fake.Show.S01E0${three ? 3 : 2}.1080p.WEB-DL-${same ? "GRPX" : `GRP${i}`}.mkv`;
        });
        if (three) { wantV = vs.at(-1)?.v; firstV = vs[0]?.v; }
        await r.fulfill({ response: res, json: j }).catch(() => {});
      });
      const ahead = [];
      await lctx.route(/\/api\/tv\/(addon\/probe|debrid\/ahead)$/, (r) => {
        ahead.push([new URL(r.request().url()).pathname, r.request().postDataJSON()]);
        return r.fulfill({ json: { state: "started" } });
      });
      const lp = await lctx.newPage();
      await lp.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      const first = await waitFor(lp, () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]).find((p) => /tt0000002/.test(p.id))?.id, null, { timeout: 30000 }).catch(() => null);
      // (a minute in: what's ahead asked for)
      await lp.evaluate(() => { window.__fake.P.dur = 300; window.__fake.P.pos = 65; });
      const t0 = Date.now();
      while (Date.now() - t0 < 20000 && ahead.length < 2) await new Promise((r) => setTimeout(r, 300));
      const probe = ahead.find((a) => a[0] === "/api/tv/addon/probe")?.[1], rd = ahead.find((a) => a[0] === "/api/tv/debrid/ahead")?.[1];
      ok(!!first && !!wantV && wantV !== firstV && probe?.item === "tt0000002:1:3" && probe?.kind === "series" && probe?.v === wantV,
        `the new look: while an episode plays, the next one's version is read ahead, the one most like this one's (${JSON.stringify(ahead)}; want ${wantV})`);
      ok(rd?.item === "tt0000002:1:3" && rd?.current === "tt0000002:1:2" && rd?.show === "tt0000002" && /S1 E3/.test(rd?.title || ""),
        `the new look: a minute into an episode, the debrid service is asked for the next one (${JSON.stringify(rd)})`);
      // (near its end, the app's Up next: Play now)
      await lp.evaluate(() => { window.__fake.P.pos = 280; });
      await waitFor(lp, () => window.__fake.log.some((l) => l[0] === "upNext" && l[1]), null, { timeout: 15000 }).catch(() => null);
      await lp.evaluate((id) => { window.__fake.P.hold = true; window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "now" })); }, first);
      const opened = await waitFor(lp, () => /tt0000002(:|%3A)1(:|%3A)3/.test(location.hash) && new URLSearchParams(location.hash.split("?")[1] || "").get("source"), null, { timeout: 20000 }).catch(() => null);
      ok(opened === wantV, `the new look: the next episode opens in the version most like this one's, not the first (${opened}; want ${wantV}, first ${firstV})`);
      await lctx.unrouteAll({ behavior: "ignoreErrors" });
      await lctx.close();
      await noError("the next episode in the version most like this one, and what's ahead");
    }
    {   // (0.2.376, the owner's a6 on the gaps page) through the TV app's own player: a version not ready on the debrid
      // service plays its short "not ready yet" clip, which is caught (stopped, the next version tried); and with the
      // server away, a failing version isn't failed over: it waits for the server, then carries on in the same one
      const cctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await ctx.storageState() });
      await cctx.addInitScript(FAKE);
      await cctx.addInitScript(() => {
        window.EncoreTVAndroid.isTV = () => true;
        localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1");
        localStorage.removeItem("aiostreams-web-last-versions");
        window.__fake.P.hold = true;   // (the fake's 6-second episodes would play on by themselves)
      });
      // (every version not ready on the debrid service: each plays the fake's 6-second "clip")
      let notReady = true;   // (switched off, not unrouted: unrouting while a request is under way fails it)
      await cctx.route(/\/api\/tv\/addon\/streams\/series\/tt0000002(:|%3A)1(:|%3A)2/, async (r) => {
        if (!notReady) return r.fallback();
        const res = await r.fetch(), j = await res.json();
        for (const v of j.versions || []) { v.cached = false; delete v.rd; }
        await r.fulfill({ response: res, json: j });
      });
      let cp = await cctx.newPage();
      const plays = () => cp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1].url));
      await cp.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      const tried = await waitFor(cp, () => { const p = window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1].url); return new Set(p).size >= 2 && p; }, null, { timeout: 30000 }).catch(() => null);
      const said = await waitFor(cp, () => window.__fake.notes.some((n) => /isn't on your debrid service yet/.test(n[0])), null, { timeout: 10000 }).catch(() => false);
      ok(!!tried && said && (await cp.evaluate(() => window.__fake.log.some((l) => l[0] === "pause"))),
        `the new look through the TV app's player: a version's "not ready yet" clip is stopped and the next version plays (${tried?.length} played; ${JSON.stringify(await cp.evaluate(() => window.__fake.notes))})`);
      // the server away (a new page, the versions as they are): two failures of the version playing (the first opens it
      // again), and it waits
      notReady = false;
      await cp.close();
      cp = await cctx.newPage();
      await cp.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
      await waitFor(cp, () => window.__fake.log.some((l) => l[0] === "play") && new URLSearchParams(location.hash.split("?")[1] || "").get("source"), null, { timeout: 30000 }).catch(() => null);
      const source = await cp.evaluate(() => new URLSearchParams(location.hash.split("?")[1] || "").get("source"));
      let away = true;
      await cctx.route(/\/healthz$/, (r) => away ? r.fulfill({ status: 503, body: "away" }) : r.continue());
      const fail = () => cp.evaluate(() => { const id = window.__fake.P.id; window.__encoreTVNative(JSON.stringify({ type: "error", id, message: "Source error" })); });
      const before = (await plays()).length;
      await fail();
      await waitFor(cp, (n) => window.__fake.log.filter((l) => l[0] === "play").length > n, before, { timeout: 10000 }).catch(() => null);
      await cp.evaluate(() => { window.__fake.P.hold = true; });
      await fail();
      const waiting = await waitFor(cp, () => window.__fake.notes.some((n) => /Lost the connection to your server/.test(n[0])), null, { timeout: 15000 }).catch(() => false);
      const stayed = await cp.evaluate(() => new URLSearchParams(location.hash.split("?")[1] || "").get("source"));
      ok(waiting && stayed === source, `the new look through the TV app's player: the server away, it says so and waits in the same version (${stayed === source ? "the same" : stayed})`);
      const n = (await plays()).length;
      away = false;
      const back = await waitFor(cp, (n) => window.__fake.log.filter((l) => l[0] === "play").length > n, n, { timeout: 20000 }).then(() => true, () => false);
      const same = await cp.evaluate(() => new URLSearchParams(location.hash.split("?")[1] || "").get("source"));
      ok(back && same === source, `the new look through the TV app's player: the server back, it carries on in the same version (${back}, ${same === source ? "the same" : same})`);
      await cctx.unrouteAll({ behavior: "ignoreErrors" });
      await cctx.close();
      await noError("the not-ready clip and the server away");
    }
    // (0.2.340) For you for movies and shows, as today's Watch → For you: Your list's filter, what it's from, Refresh,
    // why each was picked under its card
    {
      const j = (u, o) => page.evaluate(([u, o]) => fetch(u, o).then((r) => r.json()), [u, o || {}]);
      let fy = await j("/api/tv/addon/foryou?fresh=1"), seeded = false;
      if (!fy.items.length) {   // (nothing watched yet: a movie watched to the end, taken away after)
        await j("/api/tv/positions", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ video: { id: "a:movie:tt0000001", name: "Test Movie", duration: 6000 }, pos: 5900, dur: 6000 }) });
        seeded = true;
      }
      await page.goto(BASE + "/next/#/discover/view:list:mine?genre=" + encodeURIComponent("For you"));
      await page.reload();
      await page.locator("[data-ui=titles-foryou-refresh]:visible").click({ timeout: 15000 });
      fy = await j("/api/tv/addon/foryou");
      // (any pick with a reason: picks from Trakt can have none, and a card without one has no note; the full run
      // has many picks, not all on the first screen)
      const why = Object.fromEntries(fy.items.filter((x) => (x.kind === "movie" || x.kind === "series") && x.why)
        .map((x) => [`${x.kind}:${x.id}`, x]));
      const from = await waitFor(page, () => [...document.querySelectorAll("[data-ui=titles-foryou-from]")].map((e) => e.textContent.trim()).find((x) => /^From \d+ titles? you watched/.test(x)));
      const cards = (keys) => [...document.querySelectorAll("main [data-ui=poster-card]")].map((c) =>
        [decodeURIComponent(c.closest("a")?.getAttribute("href") || c.querySelector("a")?.getAttribute("href") || ""), c.querySelector("[data-ui=poster-card-note]")?.textContent.trim() || ""])
        .map(([h, note]) => [keys.find((k) => h.endsWith(k)), note, h]);
      const shown = await waitFor(page, (keys) => [...document.querySelectorAll("main [data-ui=poster-card]")].map((c) =>
        [decodeURIComponent(c.closest("a")?.getAttribute("href") || c.querySelector("a")?.getAttribute("href") || ""), c.querySelector("[data-ui=poster-card-note]")?.textContent.trim() || ""])
        .map(([h, note]) => [keys.find((k) => h.endsWith(k)), note]).find(([k, note]) => k && note), Object.keys(why), { timeout: 20000 })
        .catch(async (e) => { console.log("For you's picks:", JSON.stringify(fy.items.slice(0, 6).map((x) => [x.kind, x.id, x.why || ""])),
          "cards:", JSON.stringify((await page.evaluate(`(${cards})(${JSON.stringify(Object.keys(why))})`).catch(() => [])).slice(0, 6))); throw e; });
      ok(shown[1] === why[shown[0]].why, `the new look's For you (movies and shows): ${from}, ${why[shown[0]].name} saying why (${shown[1]})`);
      await noError("For you for movies and shows");
      // (0.2.353, the owner's s3) For you for movies and shows as a Home row in both looks, right after Your list (the
      // usual rows; YouTube's For you stays its own row)
      {
        // (the list's first movie or show, on Home's row from the start: this block's own, as the block above has no `first`)
        const first = fy.items.find((x) => x.kind === "movie" || x.kind === "series");
        const key = `${first.kind}:${first.id}`;
        await page.evaluate(() => fetch("/api/me/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tv_home: [] }) }));
        await page.goto(BASE + "/next/#/");
        await page.reload();
        const nlRow = page.locator('[data-ui=home-rows] [data-row="titles-foryou"]');
        await nlRow.waitFor({ state: "attached", timeout: 30000 });
        await nlRow.scrollIntoViewIfNeeded();
        const nl = await waitFor(page, (key) => { const r = document.querySelector('[data-ui=home-rows] [data-row="titles-foryou"]');
          const ids = [...document.querySelectorAll("[data-ui=home-rows] [data-row]")].map((x) => x.dataset.row);
          const card = [...(r?.querySelectorAll("a") || [])].some((a) => decodeURIComponent(a.getAttribute("href") || "").endsWith(key));
          return card && { title: r.querySelector("[data-ui=media-row-title]")?.textContent.trim(), ids }; }, key, { timeout: 30000 });
        ok(nl.title === "For you: movies and shows"
          && (!nl.ids.includes("library") || nl.ids.indexOf("library") < nl.ids.indexOf("titles-foryou")),
          `the new look's Home: For you for movies and shows is a row, ${first.name} in it, after Your list (${nl.ids.join(",")})`);
        await noError("Home's For you for movies and shows");
        await page.goto(BASE + "/#/");
        const td = await waitFor(page, (key) => { const r = document.querySelector('#home-more [data-row="titlesForYou"]');
          const card = [...(r?.querySelectorAll("a") || [])].some((a) => decodeURIComponent(a.getAttribute("href") || "").endsWith(key.replace(":", "/")));
          const ids = [...document.querySelectorAll("#home-more [data-row]")].map((x) => x.dataset.row);
          return card && { head: r.querySelector("h2")?.textContent, ids }; }, key, { timeout: 60000 });
        ok(td.head === "For you: movies and shows" && td.ids.indexOf("titlesForYou") === td.ids.indexOf("library") + 1 && td.ids.includes("foryou"),
          `today's Home: For you for movies and shows is a row, ${first.name} in it, right after Your list, YouTube's For you kept (${td.ids.join(",")})`);
      }
      if (seeded) {
        await page.evaluate(() => fetch("/api/tv/positions/" + encodeURIComponent("a:movie:tt0000001"), { method: "DELETE" }));
        await j("/api/tv/addon/foryou?fresh=1");
      }
      await page.goto(BASE + "/next/#/discover/view:anime:all");
    }
    // (0.2.343) a movie's collection under its page, as today's: release order, this one marked, Story order (kept)
    {
      const names = () => page.$$eval("[data-ui=movie-collection] [data-ui=poster-card]", (cs) => cs.map((c) =>
        (c.querySelector("[data-ui=poster-card-title]")?.textContent || "").replace("Test Saga: ", "") + "/" + (c.querySelector("[data-ui=poster-card-note]")?.textContent || "")).join("|"));
      const shown = async (want) => { await waitFor(page, async () => {
        window.scrollTo(0, document.body.scrollHeight); document.querySelector("main")?.scrollTo?.(0, 1e6);
        return true; }); return waitFor(page, (w) => { const n = [...document.querySelectorAll("[data-ui=movie-collection] [data-ui=poster-card-title]")]
          .map((e) => e.textContent.replace("Test Saga: ", "")).join("|"); if (n !== w) { window.scrollTo(0, document.body.scrollHeight); document.querySelector("main")?.scrollTo?.(0, 1e6); } return n === w && n; }, want, { timeout: 20000 })
        .catch(async (e) => { console.log("collection shown:", await names().catch(() => "?")); throw e; }); };
      await page.goto(BASE + "/next/#/item/movie:tt0000001");
      await page.reload();
      await shown("Episode III|Episode II|Episode I");
      ok(/Test Saga Collection/.test(await page.locator("[data-ui=movie-collection]").innerText()) && (await names()).includes("Episode II/This one"),
        "the new look: a movie's collection, in release order, this one marked (" + (await names()) + ")");
      await page.locator("[data-ui=collection-order] [data-order=story]").click();
      await shown("Episode I|Episode II|Episode III");
      await page.reload();
      await shown("Episode I|Episode II|Episode III");
      ok(await page.locator("[data-ui=collection-order] [data-order=story][aria-pressed=true]").count() === 1,
        "the new look: a movie's collection in Story order (where the titles give one), kept after a reload");
      await page.locator("[data-ui=collection-order] [data-order=release]").click();
      await shown("Episode III|Episode II|Episode I");
      await noError("a movie's collection");
      await page.goto(BASE + "/next/#/discover/view:anime:all");
    }
    // (0.2.324) an anime you're watching says the episode you're on under its card, as today's Anime tab (Ep 3 / 4)
    {
      const subs = await page.waitForFunction(() => {
        const s = [...document.querySelectorAll("main [data-ui=poster-card-subtitle]")].map((p) => p.textContent.trim());
        return s.some((x) => /^Ep \d+ \/ \d+$/.test(x)) && s;
      }, null, { timeout: 15000 }).then((h) => h.jsonValue(), () => null);
      ok(!!subs, "the new look: an anime you're watching says Ep N / M under its card, as today's" + (subs ? "" : " (" +
        (await page.$$eval("main [data-ui=poster-card-subtitle]", (ps) => ps.map((p) => p.textContent.trim()).join(", "))) + ")"));
    }
    // (0.2.316, the owner: "the list is not how it should search": Movies | Shows | Anime is one row of pills, and Anime
    // isn't one of the catalogs in the list)
    {
      const kindRow = page.locator("[data-ui=pill-tabs][data-name=kind]");
      await kindRow.waitFor({ timeout: 15000 });
      const kinds = (await kindRow.locator("[data-ui=pill-tab]").allInnerTexts()).map((x) => x.trim());
      const picked = (await kindRow.locator("[data-ui=pill-tab][data-selected]").allInnerTexts()).map((x) => x.trim());
      ok(kinds.includes("Movies") && kinds.includes("Shows") && kinds.filter((k) => k !== "Live").at(-1) === "Anime" && picked.join() === "Anime",
        "the new look's Discover: Movies, Shows and Anime are its kinds, Anime picked on Anime (" + kinds.join(",") + "; " + picked.join() + ")");
      ok(!(await page.locator("[data-ui=catalog-picker]").count()), "the new look's Discover on Anime: no list of catalogs");
      await kindRow.locator("[data-ui=pill-tab]", { hasText: /^Shows$/ }).click();
      await page.waitForFunction(() => /^#\/discover\//.test(location.hash) && !decodeURIComponent(location.hash).includes("view:anime:"), null, { timeout: 15000 });
      await page.waitForFunction(() => [...document.querySelectorAll("[data-ui=pill-tabs][data-name=kind] [data-selected]")].some((b) => b.textContent.trim() === "Shows"), null, { timeout: 15000 });
      ok(true, "the new look's Discover: Shows from Anime opens a catalog of shows (" + decodeURIComponent(await page.evaluate(() => location.hash)) + ")");
      if (await page.locator("[data-ui=catalog-picker]").count()) {
        await page.locator("[data-ui=catalog-picker]").first().click();
        await page.waitForTimeout(500);
        ok(!(await page.getByRole("option", { name: /^Anime/ }).count()), "the new look's Discover: Anime isn't in the list of catalogs");
        await page.keyboard.press("Escape");
      }
      await page.locator("[data-ui=pill-tabs][data-name=kind] [data-ui=pill-tab]:not([data-selected])", { hasText: /^Anime$/ }).last().click();
      await page.waitForFunction(() => decodeURIComponent(location.hash).includes("view:anime:all"), null, { timeout: 15000 });
      await noError("Discover's Movies | Shows | Anime");
    }
    // (0.2.316) a title whose addon fails (Encore's own 502, `{"error"}`) says so, and the server isn't taken for away:
    // no "Reconnecting…" over it (the owner's "Could not load this title" with Reconnecting, 2026-12-13)
    {
      const st = await page.evaluate(() => fetch("/api/tv/addon/meta/series/tt0999991").then((r) => r.status));
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/item/series:tt0999991");
      await page.waitForFunction(() => /Could not load this title/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 30000 });
      await page.waitForTimeout(1500);
      ok(st === 502 && !(await page.locator("[data-ui=connection-note]").count()),
        "the new look: a title its addon can't give says Could not load this title, and nothing says the server is away (" + st + ")");
    }
    // (0.2.245) an anime's page in the new look: your anime list's entry for it (the Anime tab's page's), editable
    {
      const animeEntry = () => page.evaluate(() => fetch("/api/tv/anime/1001").then((r) => r.json()).then((d) => d.entry));
      const before = await animeEntry();
      await page.goto(BASE + "/next/#/item/series:kitsu:1");
      const panel = page.locator("[data-ui=section][data-name=encore-anime]");
      await panel.locator("[data-ui=anime-progress]").waitFor({ timeout: 20000 });
      ok(/Your anime list/.test(await panel.innerText()) && await panel.locator("[data-name=anime-status]").count() === 1
        && await panel.locator("[data-name=anime-score]").count() === 1 && await panel.locator("[data-name=anime-audio]").count() === 1,
        "the new look: an anime's page has your anime list's entry (status, episodes watched, score, sub or dub)");
      await panel.locator("[data-name=anime-more]").click();
      await waitFor(page, (n) => fetch("/api/tv/anime/1001").then((r) => r.json()).then((d) => d.entry?.progress === n), (before?.progress ?? 0) + 1);
      await page.waitForFunction((n) => (document.querySelector("[data-ui=anime-progress]")?.textContent || "").startsWith(String(n)), (before?.progress ?? 0) + 1, { timeout: 10000 });
      ok(true, "the new look's anime entry: One more episode watched, on Encore's list and on the page");
      // (0.2.335, b1: the Anime page) its seasons, films and extras, each opening here as its Kitsu show or film
      {
        const seasons = page.locator("[data-ui=section][data-name=encore-anime-seasons]");
        await seasons.locator("[data-name=anime-1002]").waitFor({ timeout: 20000 }).catch(() => {});
        const links = await seasons.locator("a").evaluateAll((as) => as.map((a) => [a.closest("[data-name]").dataset.name, decodeURIComponent(a.getAttribute("href") || ""), a.getAttribute("aria-current") || ""]));
        const at = (n) => links.find((l) => l[0] === n) || [];
        ok(at("anime-1001")[2] === "page" && /series:kitsu:2$/.test(at("anime-1002")[1] || "") && /movie:kitsu:3$/.test(at("anime-1003")[1] || "")
          && /Season 2/.test(await seasons.innerText()) && !(await page.getByRole("button", { name: "Seasons and more" }).count()),
          "the new look's anime page: Seasons and more, this one marked, Season 2 and the film opening here (not today's page) " + JSON.stringify(links));
        await seasons.locator("[data-name=anime-1002] a").click();
        const went = await page.waitForURL((u) => decodeURIComponent(u.hash).includes("series:kitsu:2"), { timeout: 15000 }).then(() => true, () => false);
        ok(went && page.url().includes("/next/"), "…and Season 2 opens in the new look");
        await page.goto(BASE + "/next/#/item/series:kitsu:1");
      }
      await page.evaluate((b) => fetch("/api/tv/anime/list", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(b ? { id: 1001, status: b.status, progress: b.progress, score: b.score || 0, audio: b.audio } : { id: 1001, remove: true }) }), before);
      const series = await page.evaluate(() => fetch("/api/tv/addon/meta/series/tt0000002").then((r) => r.json()));
      await page.goto(BASE + "/next/#/item/series:tt0000002");
      await page.locator('[data-ui=item-page] h1, [data-ui=item-page] img[alt]:not([alt=""])').first().waitFor({ timeout: 20000 });   // (not the backdrop, alt="": hidden until it loads, 0.2.323)
      ok(!series.anilist === !(await page.locator("[data-name=encore-anime]").count()), "…and only an anime's page has it");
    }
    await page.goto(BASE + "/next/#/");
    await page.waitForFunction(() => /Popular movies/.test(document.body?.innerText || ""), null, { timeout: 20000 });
    ok(!(await page.$$eval("main a[href], main h2, main h3", (es) => es.some((e) => !e.closest("[data-row='anime-plan']") && (/anime(:|%3A)all/.test(e.getAttribute("href") || "") || e.textContent.trim() === "Anime")))),
      "the new look's Home: the Anime library isn't a row there (only today's Anime: plan to watch, 0.2.282)");
    // Your list from a title's menu (0.2.224): Add to Your list (Want to watch), move it along, take it off
    {
      const listNow = () => page.evaluate(() => fetch("/api/tv/addon/library").then((r) => r.json()).then((d) => d.items.find((i) => i.key === "movie:tt0000001")?.status || null));
      const was = await listNow();
      if (was) await page.evaluate(() => fetch("/api/tv/addon/library", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind: "movie", id: "tt0000001", remove: true }) }));
      await page.goto(BASE + "/next/#/library/view:movie:top");
      await page.reload();   // (only the hash changed: the page keeps Your list 15 s)
      // (the menu opens with the list it had, then asks again: wait for what it should say)
      const listMenu = async (want) => {
        await page.keyboard.press("Escape");
        const card = page.locator("main a[href*='movie:tt0000001']").first();
        await card.waitFor({ timeout: 15000 });
        await card.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
        return page.waitForFunction((want) => [...document.querySelectorAll("[data-ui=item-menu] [data-name^=list-]")].map((e) => e.dataset.name).join() === want,
          want, { timeout: 10000 }).then(() => true, () => false);
      };
      ok(await listMenu("list-add"), "the new look: a title's menu, Add to Your list");
      await page.click("[data-ui=item-menu] [data-name=list-add]");
      await waitFor(page, () => fetch("/api/tv/addon/library").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "movie:tt0000001" && i.status === "want")));
      ok(await listMenu("list-watching,list-watched,list-remove"), "the new look: on Your list as Want to watch; the menu moves it along or takes it off");
      await page.click("[data-ui=item-menu] [data-name=list-watched]");
      await waitFor(page, () => fetch("/api/tv/addon/library").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "movie:tt0000001" && i.status === "watched")));
      await listMenu("list-want,list-watching,list-remove");
      await page.click("[data-ui=item-menu] [data-name=list-remove]");
      await waitFor(page, () => fetch("/api/tv/addon/library").then((r) => r.json()).then((d) => !d.items.some((i) => i.key === "movie:tt0000001")));
      ok(true, "the new look: moved to Watched, then taken off Your list, on Encore");
      await page.keyboard.press("Escape");
      if (was) await page.evaluate((status) => fetch("/api/tv/addon/library", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "movie", id: "tt0000001", name: "Test Movie", status }) }), was);
    }
    // Shows you follow from a show's menu (0.2.225): Follow its new episodes, then Stop following; Your list's filter
    {
      const following = () => page.evaluate(() => fetch("/api/tv/addon/follows").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "series:tt0000002")));
      const setFollow = (on) => page.evaluate((on) => fetch("/api/tv/addon/follow", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: "tt0000002", name: "Test Show", on }) }), on);
      const was = await following();
      if (was) await setFollow(false);
      await page.goto(BASE + "/next/#/library/view:series:shows");
      await page.reload();   // (only the hash changed: the page keeps the shows you follow 15 s)
      // (the menu opens with what it had, then asks again: wait for what it should say)
      const followMenu = async (want) => {
        await page.keyboard.press("Escape");
        const card = page.locator("main a[href*='series:tt0000002']").first();
        await card.waitFor({ timeout: 15000 });
        await card.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
        return page.waitForFunction((want) => [...document.querySelectorAll("[data-ui=item-menu] [data-name$=follow]")].map((e) => e.dataset.name).join() === want,
          want, { timeout: 10000 }).then(() => true, () => false);
      };
      ok(await followMenu("follow"), "the new look: a show's menu, Follow its new episodes");
      await page.click("[data-ui=item-menu] [data-name=follow]");
      await waitFor(page, () => fetch("/api/tv/addon/follows").then((r) => r.json()).then((d) => d.items.some((i) => i.key === "series:tt0000002")));
      ok(await followMenu("unfollow"), "the new look: a show you follow; its menu has Stop following");
      await page.keyboard.press("Escape");
      await page.goto(BASE + "/next/#/discover/view:list:mine?kind=Series&genre=" + encodeURIComponent("Shows you follow"));   // (Discover's Shows tab)
      await page.reload();
      ok(await page.waitForFunction(() => /Shows you follow/.test(document.body?.innerText || "") && /Test Show/.test(document.body?.innerText || ""), null, { timeout: 15000 }).then(() => true, () => false),
        "the new look: Your list's Shows you follow, in Discover");
      await noError("Your list's Shows you follow");
      await page.goto(BASE + "/next/#/library/view:series:shows");
      await page.reload();
      await followMenu("unfollow");
      await page.click("[data-ui=item-menu] [data-name=unfollow]");
      await waitFor(page, () => fetch("/api/tv/addon/follows").then((r) => r.json()).then((d) => !d.items.some((i) => i.key === "series:tt0000002")));
      ok(true, "the new look: Stop following, on Encore");
      await page.keyboard.press("Escape");
      if (was) await setFollow(true);
    }
    {   // (0.2.423, the audit's m2) Your list, Follow and Remind me on a show's own page: buttons in its row, and in a
      // phone's More
      const api = (pg, path) => pg.evaluate((p) => fetch(p).then((r) => r.json()), path);
      const listed = (pg) => api(pg, "/api/tv/addon/library").then((d) => d.items.find((i) => i.key === "series:tt0000002")?.status || null);
      const follows = (pg) => api(pg, "/api/tv/addon/follows").then((d) => d.items.some((i) => i.key === "series:tt0000002"));
      const reminded = (pg) => api(pg, "/api/tv/reminders").then((d) => d.items.some((i) => i.key === "series:tt0000002:2:4"));
      const until = async (fn, want) => { const t0 = Date.now(); let got; while (Date.now() - t0 < 10000) { got = await fn(); if (got === want) break; await new Promise((r) => setTimeout(r, 200)); } return got; };
      const post = (pg, path, body) => pg.evaluate(([p, b]) => fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), [path, body]);
      const tctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
      const tp = await tctx.newPage();
      const tErrs = []; tp.on("pageerror", (e) => tErrs.push(String(e)));
      await tp.goto(BASE + "/next/#/item/series:tt0000002");
      const wasList = await listed(tp), wasFollow = await follows(tp);
      if (wasList) await post(tp, "/api/tv/addon/library", { kind: "series", id: "tt0000002", remove: true });
      if (wasFollow) await post(tp, "/api/tv/addon/follow", { id: "tt0000002", name: "Test Show", on: false });
      if (wasList || wasFollow) await tp.reload();
      const act = (name) => tp.locator(`main [data-ui=item-action][data-name=${name}]`).first();
      // (the page asks for the title again after a change, and an open menu closes with that: open it again)
      const pick = async (name) => {
        for (let i = 0; i < 4; i++) {
          if (!(await tp.locator(`[data-name=${name}]`).count())) await act("your-list").click({ timeout: 10000 }).catch(() => {});
          if (await tp.locator(`[data-name=${name}]`).first().click({ timeout: 3000 }).then(() => true, () => false)) return;
        }
      };
      await act("your-list").click({ timeout: 20000 }).catch(() => {});
      const added = await until(() => listed(tp), "want");
      await tp.waitForSelector("main [data-ui=item-action][data-name=your-list][data-status=want]", { timeout: 10000 }).catch(() => {});
      await pick("list-watching");
      const moved = await until(() => listed(tp), "watching");
      await tp.waitForSelector("main [data-ui=item-action][data-name=your-list][data-status=watching]", { timeout: 10000 }).catch(() => {});
      await pick("list-remove");
      const off = await until(() => listed(tp), null);
      ok(added === "want" && moved === "watching" && off === null,
        `(0.2.423) the new look, a show's page: Your list adds it as Want to watch, and its menu moves it along or takes it off (${added}, ${moved}, ${off})`);
      await act("remind").click({ timeout: 15000 }).catch(() => {});
      const set = await until(() => reminded(tp), true);
      await tp.waitForSelector("main [data-ui=item-action][data-name=remind][data-active]", { timeout: 10000 }).catch(() => {});
      await act("remind").click({ timeout: 10000 }).catch(() => {});
      const unset = await until(() => reminded(tp), false);
      ok(set === true && unset === false, `(0.2.423) the new look, a show's page: Remind me sets a reminder for its next episode not out yet, and takes it off (${set}, ${unset})`);
      await act("follow").click({ timeout: 15000 }).catch(() => {});
      const on = await until(() => follows(tp), true);
      const noRemind = await tp.waitForSelector("main [data-ui=item-action][data-name=remind]", { state: "detached", timeout: 10000 }).then(() => true, () => false);
      await tp.waitForSelector("main [data-ui=item-action][data-name=follow][data-active]", { timeout: 10000 }).catch(() => {});
      await act("follow").click({ timeout: 10000 }).catch(() => {});
      const offAgain = await until(() => follows(tp), false);
      ok(on === true && noRemind && offAgain === false && !tErrs.length,
        `(0.2.423) the new look, a show's page: Follow follows it (no Remind me then: following tells you), and Stop following (${on}, ${noRemind}, ${offAgain}, ${tErrs.join(" | ")})`);
      if (wasList) await post(tp, "/api/tv/addon/library", { kind: "series", id: "tt0000002", name: "Test Show", status: wasList });
      if (wasFollow) await post(tp, "/api/tv/addon/follow", { id: "tt0000002", name: "Test Show", on: true });
      await tctx.close();
      // a phone: they are in the page's More
      const fctx = await browser.newContext({ viewport: { width: 412, height: 900 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
      const fp = await fctx.newPage();
      await fp.goto(BASE + "/next/#/item/series:tt0000002");
      await fp.locator("[data-ui=item-action][data-name=more]").first().click({ timeout: 20000 }).catch(() => {});
      const inMore = await waitFor(fp, () => { const m = document.querySelector("[data-name=item-more]");
        const got = ["your-list", "follow", "remind"].filter((n) => m?.querySelector(`[data-ui=item-action][data-name=${n}]`)); return got.length === 3 && got.join(); }, null, { timeout: 15000 }).catch(() => "");
      ok(inMore === "your-list,follow,remind", `(0.2.423) the new look, a show's page on a phone: More has Your list, Follow and Remind me (${inMore})`);
      await fctx.close();
    }
    // Activity in the new look (0.2.229): the rail's Activity is what you watched each day, from Your stats
    await page.evaluate(async () => {
      const beat = (playing) => fetch("/api/tv/playing", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device: "activitytv0001", pos: 10, playing, video: { id: "a:movie:tt0000001", name: "Activity Film" } }) });
      await beat(true);
      await new Promise((r) => setTimeout(r, 1500));
      await beat(true);
      await fetch("/api/tv/playing", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ device: "activitytv0001", stopped: true }) });
    });
    await page.goto(BASE + "/next/#/");
    await page.reload();
    await page.locator("[data-ui=sidebar] nav [data-name=activity]").first().click();
    const actTile = page.locator("[data-ui=history-tile]", { hasText: "Activity Film" }).first();
    await actTile.waitFor({ timeout: 15000 });
    ok(/Under a minute|watched/.test(await actTile.innerText()) && !!(await actTile.locator("a[href*='movie:tt0000001']").count()),
      "the new look: Activity lists today's movie with its time watched, linked to its page");
    const totalsText = await page.locator("[data-ui=encore-totals]").innerText();
    ok(/Today/.test(totalsText) && /This week/.test(totalsText) && /Streak/.test(totalsText), "the new look: Your stats' totals atop Activity");
    // (0.2.277, the owner's pick i6) the last 30 days as a chart (today last) and what you watched most, atop Activity
    await page.locator("[data-ui=encore-days-chart]").waitFor({ timeout: 10000 });
    const chartDays = await page.$$eval("[data-ui=encore-day]", (d) => d.map((x) => Number(x.dataset.seconds)));
    const topTitles = await page.locator("[data-ui=encore-top][data-name=titles]").innerText().catch(() => "");
    ok(chartDays.length === 30 && chartDays[29] > 0 && /Activity Film/.test(topTitles)
      && (await page.locator("[data-ui=encore-top][data-name=titles] a[href*='movie:tt0000001']").count()) > 0,
      "the new look: Activity has your last 30 days as a chart and what you watched most, linked (" + chartDays.slice(-3).join() + " | " + topTitles.replace(/\s+/g, " ").slice(0, 120) + ")");
    // (0.2.333, b1) Your stats in the new look (its own chart: Activity's is still in the page, behind it): Activity's Your stats opens its own page (this year's, by default)
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/stats", { timeout: 15000 }),
      page.getByRole("button", { name: "Your stats", exact: true }).click()]);
    const tiles = page.locator("[data-ui=encore-stat-tiles]");
    await tiles.waitFor({ timeout: 15000 });
    const tileText = await tiles.innerText();
    const statTitles = page.locator("[data-ui=encore-stat-pictures][data-name=titles]");
    await statTitles.waitFor({ timeout: 15000 });
    ok(/This year/.test(tileText) && /Streak/.test(tileText) && /best \d+/.test(tileText) && (await page.locator("[data-ui=encore-stats-page] [data-ui=encore-day]").count()) === 30
      && /Activity Film/.test(await statTitles.innerText()) && (await statTitles.locator("a[href*='movie:tt0000001']").count()) > 0
      && /Counted since/.test(await page.locator("[data-ui=encore-stat-since]").innerText()),
      "the new look's Your stats: the totals with this year and the best streak, the last 30 days, counted since, and this year's shows and movies, linked");
    await page.locator("[data-ui=pill-tabs][data-name=stats-range] [data-ui=pill-tab]", { hasText: /^This week$/ }).click();
    await page.waitForFunction(() => [...document.querySelectorAll("[data-ui=pill-tabs][data-name=stats-range] [data-selected]")].some((b) => b.textContent.trim() === "This week"), null, { timeout: 15000 });
    await statTitles.getByText("Activity Film").waitFor({ timeout: 15000 });
    ok(!!(await page.locator("[data-name=encore-week-alert]").count()), "the new look's Your stats: This week's, and the Sunday alert");
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/stats/everyone", { timeout: 15000 }),
      page.getByRole("button", { name: "Everyone's", exact: true }).click()]);
    await page.locator("[data-ui=encore-person]").first().waitFor({ timeout: 15000 });
    ok(true, "the new look's Everyone's stats, for an admin: each profile's time");
    await noError("Your stats in the new look");
    await page.goto(BASE + "/next/#/history");
    await page.locator("[data-name=encore-recap]").waitFor({ timeout: 15000 });
    // (0.2.233) the year's recap from Activity while it's out (RECAP_ALWAYS here)
    const recapBtn = page.locator("[data-name=encore-recap]");
    ok((await recapBtn.innerText()).trim() === `Your ${new Date().getFullYear()}`, "the new look: Activity has Your <year>, the year's recap");
    // (0.2.336) the recap in the new look: its cards, Next to the last, then Your stats
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/recap", { timeout: 15000 }), recapBtn.click()]);
    const recapBox = page.locator("[data-ui=recap]");
    await recapBox.waitFor({ timeout: 20000 });
    const yearNow = String(new Date().getFullYear());
    ok(await recapBox.getAttribute("data-card") === "hello" && (await page.locator("[data-ui=recap-big]").innerText()).trim() === `Your ${yearNow}`
      && /viewer, here's your year/.test(await recapBox.innerText()), "the new look's Your <year>: the recap's first card");
    const seenCards = [];
    for (let i = 0; i < 15 && (await recapBox.getAttribute("data-card")) !== "end"; i++) {
      seenCards.push(await recapBox.getAttribute("data-card"));
      await page.locator("[data-name=recap-next]").click();
    }
    ok(await recapBox.getAttribute("data-card") === "end" && seenCards.length >= 3 && seenCards.includes("movie") && seenCards.includes("music")
      && (await page.locator("[data-name=recap-music]").count()) === 1
      && (await page.locator("[data-ui=recap-big]").innerText()).trim() === `That was ${yearNow}`,
      "the new look's recap: Next through its cards (" + seenCards.join() + ") to That was <year>");
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/stats", { timeout: 15000 }),
      page.locator("[data-name=recap-stats]").click()]);
    await noError("the recap");
    await page.goto(BASE + "/next/#/");
    await page.locator("[data-ui=home-top]").waitFor({ timeout: 15000 });
    await sleep(500);
    ok(!(await page.locator("[data-ui=recap-banner]").count()), "the new look's Home: no recap banner once it's been watched");
    // an admin's pages from the new look's Account (0.2.230): today's Profiles & server and Server stats
    await page.goto(BASE + "/next/#/settings?tab=account");
    const adminCard = page.locator("[data-ui=settings-card][data-name=encore-admin]");
    await adminCard.waitFor({ timeout: 15000 });
    ok(/Profiles & server/.test(await adminCard.innerText()) && /Server stats/.test(await adminCard.innerText()),
      "the new look's Account: an admin's Profiles & server and Server stats");
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/admin/stats", { timeout: 15000 }),
      adminCard.getByRole("button", { name: "Open" }).nth(1).click()]);
    // Server stats in the new look (0.2.248): Health, What went wrong, Put right by itself, Bandwidth, Speed, the server's errors
    await page.waitForFunction(() => document.querySelectorAll("[data-ui=stats-part][data-name=health] [data-ui=stat]").length === 5
      && document.querySelectorAll("[data-ui=stats-part][data-name=bandwidth] [data-ui=stat]").length === 4
      && !document.querySelector("[data-ui=server-stats] [data-ui=stats-part] .animate-pulse"), null, { timeout: 20000 });
    const statParts = await page.$$eval("[data-ui=stats-part]", (p) => p.map((x) => x.dataset.name).join());
    ok(statParts === "now,health,wrong,catalogs,aiostreams,zilean,fixes,bandwidth,speed,errors" && /Up for/.test(await page.locator("[data-ui=stats-part][data-name=health]").innerText())
      && /Last 7 days/.test(await page.locator("[data-ui=stats-part][data-name=bandwidth]").innerText()),
      "the new look's Server stats: Now (0.2.391), Health, What went wrong, Addon rows, AIOStreams, Zilean, Put right by itself, Bandwidth, Speed and the server's errors (" + statParts + ")");
    // (0.2.298, the owner's a2/a9) its AIOStreams part: Check now reads mock_media.py's pretend GitHub
    const aioPart = page.locator("[data-ui=stats-part][data-name=aiostreams]");
    await aioPart.locator("[data-name=aio-check]").click();
    await aioPart.locator('[data-aio-tag="v99.1.0"]').waitFor({ timeout: 20000 });
    const aioNew = (await aioPart.innerText()).replace(/\s+/g, " ");
    ok(/Security/.test(aioNew) && /debrid: close a security hole/.test(aioNew) && /on v2\.\d+\.\d+/.test(aioNew) && !/nightly|smart-tv/.test(aioNew)
      && !(await aioPart.locator('[data-aio-tag="v1.0.0"]').count()),
      "the new look's Server stats: AIOStreams, their releases since our copies, a security fix marked, no nightlies, their apps' or older ones (" + aioNew.slice(0, 200) + ")");
    // (0.2.354, the owner's i3) its Zilean part: yours beside the public one (mock_media.py's two fake Zileans, set on
    // today's Server stats test below... or here first: whichever runs first sets them)
    {
      const setZ = (body) => page.evaluate((b) => fetch("/api/admin/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), body);
      ok(await setZ({ zilean_url: `http://127.0.0.1:${MEDIA}/zilean/ours`, zilean_public_url: `http://127.0.0.1:${MEDIA}/zilean/public` }) === 200, "Server settings: Zilean's addresses saved");
      await page.reload();
      const zPart = page.locator("[data-ui=stats-part][data-name=zilean]");
      await zPart.locator("[data-name=zilean-check]").click({ timeout: 20000 });
      await zPart.locator('[data-zl="Frieren"]').waitFor({ timeout: 30000 });
      const zSays = (await zPart.innerText()).replace(/\s+/g, " ");
      ok(/matches the public one on 3 of 4 searches: not yet/.test(zSays) && /Frieren 0 21 21 fewer/.test(zSays) && /Breaking Bad 100 100 ✓/.test(zSays),
        "the new look's Server stats: Zilean, yours beside the public one, search by search, not yet (" + zSays.slice(0, 220) + ")");
    }
    ok(await page.locator("[data-ui=stats-part][data-name=speed] [data-ui=speed-row]").count() > 0,
      "the new look's Server stats: Speed, how long things took");
    await noError("Server stats");
    {   // (0.2.431, the audit's s1) what today's Account still held, in the new look's Settings → Account: the speed
      // test, signing a TV in with the code it shows, and connecting AniList (passkeys: tests/passkey_test.mjs)
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/settings?tab=account");
      const speed = page.locator("[data-name=encore-speed-test]");
      await speed.locator("[data-name=test]").click({ timeout: 20000 }).catch(() => {});
      const tested = await speed.locator("[data-name=result][data-state=done]").waitFor({ timeout: 30000 }).then(() => true, () => false);
      const speedSaid = (await speed.innerText().catch(() => "")).replace(/\s+/g, " ");
      ok(tested && /[\d.]+ Mbps, through this server itself/.test(speedSaid) && /Enough for:.*4K remux/.test(speedSaid),
        `(0.2.431) the new look's Account: Test connection says the speed, which way it connects and what that's enough for (${speedSaid.slice(0, 200)})`);
      // a TV at its sign-in screen (another browser, signed out) asks for a code; typed here, confirmed, it's signed in
      const tvctx = await browser.newContext();
      const asked = await (await tvctx.request.post(BASE + "/api/auth/tv-code", { data: {} })).json();
      const tvCard = page.locator("[data-name=encore-sign-in-tv]");
      await tvCard.locator("input").fill(String(asked.code).toLowerCase(), { timeout: 10000 }).catch(() => {});
      await tvCard.locator("[data-name=look]").click({ timeout: 10000 }).catch(() => {});
      const confirmBtn = tvCard.locator("[data-name=confirm]");
      const askedWho = await confirmBtn.waitFor({ timeout: 10000 }).then(() => tvCard.innerText(), () => "");
      await confirmBtn.click({ timeout: 10000 }).catch(() => {});
      let tvUser = null;
      for (let i = 0; i < 20 && !tvUser; i++) { tvUser = (await (await tvctx.request.post(BASE + "/api/auth/tv-code/check", { data: { poll: asked.poll } })).json().catch(() => ({}))).user || null; if (!tvUser) await sleep(500); }
      const boxBack = await tvCard.locator("input").waitFor({ timeout: 10000 }).then(() => true, () => false);
      await tvctx.close();
      ok(/Sign in ".+" as /.test(askedWho) && !!tvUser && boxBack, `(0.2.431) the new look's Account: Sign in a TV takes the code it shows, says what's asking, and signs it in (${askedWho.replace(/\s+/g, " ").slice(0, 120)}, ${tvUser?.username})`);
      const al = page.locator("[data-name=encore-anilist]");
      await al.locator("[data-name=connect]").click({ timeout: 15000 }).catch(() => {});
      const qr = await al.locator("[data-name=link] [data-ui=pair-qr] svg").waitFor({ timeout: 15000 }).then(() => true, () => false);
      const alUrl = (await al.locator("[data-name=link] [data-name=url]").innerText({ timeout: 10000 }).catch(() => "")).trim();
      const phone = /\/al\/[a-z0-9]+$/.test(alUrl) ? await (await fetch("http://" + alUrl)).text() : "";
      const seen = await al.locator("[data-name=state][data-connected]").waitFor({ timeout: 20000 }).then(() => true, () => false);
      const alSaid = (await al.locator("[data-name=state]").innerText().catch(() => "")).trim();
      await al.locator("[data-name=disconnect]").click({ timeout: 10000 }).catch(() => {});
      const off = await al.locator("[data-name=connect]").waitFor({ timeout: 15000 }).then(() => true, () => false);
      ok(qr && /Connected as ani_tester/.test(phone) && seen && /Connected as ani_tester/.test(alSaid) && off,
        `(0.2.431) the new look's Account: Connect AniList shows a QR and a short link for the phone, sees it connect by itself, and disconnects (${qr}, ${alUrl}, ${seen}, ${alSaid}, ${off})`);
      {   // passkeys (WebAuthn wants a name, not an address: localhost, with a pretend fingerprint reader)
        const pctx = await browser.newContext();
        const pp = await pctx.newPage();
        const cdp = await pctx.newCDPSession(pp);
        await cdp.send("WebAuthn.enable");
        const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", { options: {
          protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } });
        const local = BASE.replace("127.0.0.1", "localhost");
        await pp.goto(local + "/");
        await pp.evaluate(() => fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "viewer", password: "long enough pw" }) }));
        await pp.goto(local + "/next/#/settings?tab=account");
        const pk = pp.locator("[data-name=encore-passkeys]");
        const none = await pk.getByText("No passkeys yet.").waitFor({ timeout: 30000 }).then(() => true, () => false);
        await pk.locator("[data-name=add]").click({ timeout: 10000 }).catch(() => {});
        const listed = await pk.locator("[data-name=remove]").waitFor({ timeout: 15000 }).then(() => true, () => false);
        const held = (await cdp.send("WebAuthn.getCredentials", { authenticatorId })).credentials.length;
        const pkSaid = (await pk.innerText().catch(() => "")).replace(/\s+/g, " ");
        await pk.locator("[data-name=remove]").click({ timeout: 10000 }).catch(() => {});
        const gone = await pk.getByText("No passkeys yet.").waitFor({ timeout: 15000 }).then(() => true, () => false);
        await pctx.close();
        ok(none && listed && held === 1 && /added/.test(pkSaid) && gone, `(0.2.431) the new look's Account: Passkeys adds one on this device, lists it, and removes it (${none}, ${listed}, ${held}, ${pkSaid.slice(0, 160)}, ${gone})`);
      }
    }
    // Profiles & server in the new look (0.2.250): the profiles (add, rename, delete), the server
    await page.goto(BASE + "/next/#/settings?tab=account");
    await adminCard.waitFor({ timeout: 15000 });
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/admin", { timeout: 15000 }),
      adminCard.getByRole("button", { name: "Open" }).nth(0).click()]);
    await page.locator("[data-ui=profiles-page] [data-ui=profile]").first().waitFor({ timeout: 20000 });
    const adminParts = await page.$$eval("[data-ui=admin-part]", (p) => p.map((x) => x.dataset.name).join());
    ok(adminParts.replace(",several-addon", "").replace(",everyone-addons", "") === "server,profiles,add-profile,server-settings" && /\(you\)/.test(await page.locator("[data-ui=admin-part][data-name=profiles]").innerText()),
      "the new look's Profiles & server: the server first (0.2.400), then the profiles and Add a profile (" + adminParts + ")");
    const addForm = page.locator("form[data-ui=add-profile]");
    await addForm.getByLabel("Profile name").fill("look250");
    await addForm.getByLabel("Password (8+ characters)").fill("long enough pw");
    await addForm.getByRole("button", { name: "Add profile" }).click();
    const look250 = page.locator("[data-ui=profile]", { hasText: "look250" });
    await look250.waitFor({ timeout: 15000 });
    const profileNames = () => page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.map((u) => u.username)));
    ok((await profileNames()).includes("look250"), "the new look's Profiles & server: Add a profile");
    await look250.locator("[data-name=rename]").click();
    const renameBox = page.locator("[role=dialog]").getByLabel("Profile name");
    await renameBox.waitFor({ timeout: 10000 });
    await renameBox.fill("look250b");
    await page.locator("[role=dialog]").getByRole("button", { name: "Save" }).click();
    const look250b = page.locator("[data-ui=profile]", { hasText: "look250b" });
    await look250b.waitFor({ timeout: 15000 });
    ok((await profileNames()).includes("look250b"), "the new look's Profiles & server: Rename");
    await look250b.locator("[data-name=delete]").click();
    await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Delete", exact: true }).click();
    await look250b.waitFor({ state: "detached", timeout: 15000 });
    ok(!(await profileNames()).some((n) => n.startsWith("look250")), "the new look's Profiles & server: Delete, after asking");
    await page.locator("[data-ui=admin-part][data-name=server] [data-ui=stat]").first().waitFor({ timeout: 15000 });
    ok(await page.locator("[data-ui=admin-part][data-name=server] [data-name=update-ytdlp]").count() === 1,
      "the new look's Profiles & server: the server's versions, disk and Check now");
    // (0.2.302, the owner: Update now said "expected application/json") a POST with nothing to send goes as JSON,
    // as today's page sends it (the server refuses any other POST); caught here, so nothing really updates
    {
      let sentAs = null;
      await page.route("**/api/admin/update-ytdlp", (r) => { sentAs = r.request().headers()["content-type"] || ""; return r.fulfill({ json: { ok: true } }); });
      await page.locator("[data-ui=admin-part][data-name=server] [data-name=update-ytdlp]").click();
      await page.waitForFunction(() => /Checking for a new yt-dlp/.test(document.body.innerText), null, { timeout: 10000 }).catch(() => {});
      await page.unroute("**/api/admin/update-ytdlp");
      ok(/^application\/json/.test(sentAs || "") && /Checking for a new yt-dlp/.test(await page.evaluate(() => document.body.innerText)),
        "the new look's Profiles & server: Check now (and Update now) sent as the server takes them, as JSON (" + sentAs + ")");
    }
    await noError("Profiles & server");
    // (0.2.266) Addons for everyone in the new look's Profiles & server (N36): add one by its link, on for everyone, remove
    {
      const ev = page.locator("[data-ui=admin-part][data-name=everyone-addons]");
      const before = await page.evaluate(() => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => d.addons.map((a) => a.id)));
      await ev.getByLabel("A Stremio addon's link").fill(`http://127.0.0.1:${MEDIA}/addon/other/manifest.json`);
      await ev.getByRole("button", { name: "Add it", exact: true }).click();
      const added = await waitFor(page, (was) => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => d.addons.find((a) => !was.includes(a.id) && a.kind === "stremio" && !a.on.length)?.id || null), before).catch(() => null);
      if (added) await ev.locator(`[data-name=addon-${added}] [data-name=everyone-on]`).click();
      const onAll = added && await waitFor(page, (id) => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => (d.addons.find((a) => a.id === id)?.on || []).length > 0), added).catch(() => false);
      if (added) {
        await ev.locator(`[data-name=addon-${added}] [data-name=remove]`).click();
        await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Remove", exact: true }).click();
      }
      const gone = added && await waitFor(page, (id) => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => !d.addons.some((a) => a.id === id)), added).catch(() => false);
      ok(!!(added && onAll && gone), "the new look's Profiles & server: Addons for everyone (add by link, on for everyone, remove after asking)" + (added && onAll && gone ? "" : " " + JSON.stringify({ added, onAll, gone })));
      await noError("Addons for everyone");
    }
    // (0.2.334) Encore's own addons in the new look's Profiles & server: Live TV's form shows the fields for what it
    // reads; a pasted M3U list added from it; its channels said under it; Read again; removed
    {
      const ev = page.locator("[data-ui=admin-part][data-name=everyone-addons]");
      const before = await page.evaluate(() => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => d.addons.map((a) => a.id)));
      const pick = async (name, option) => {
        await ev.locator(`button[aria-label="${name}"]`).click();
        await page.getByRole("option", { name: option, exact: true }).click();
      };
      await pick("everyone-addon-kind", "Live TV (IPTV)");
      const fields = () => ev.locator("form").evaluate((f) => [...f.querySelectorAll("[name^=everyone-addon-],button[aria-label^=everyone-addon-]")]
        .map((e) => (e.getAttribute("name") || e.getAttribute("aria-label")).replace("everyone-addon-", "")).filter((n, i, a) => a.indexOf(n) === i).join(","));
      const forM3u = await fields();
      await pick("everyone-addon-source", "An M3U playlist (pasted)");
      const forPaste = await fields();
      const m3u = await (await fetch(`http://127.0.0.1:${MEDIA}/iptv/list.m3u`)).text();
      await ev.locator("textarea[name=everyone-addon-text]").fill(m3u);
      await ev.locator("input[name=everyone-addon-name]").fill("Look 334");
      await ev.getByRole("button", { name: "Add it", exact: true }).click();
      const added = await waitFor(page, (was) => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => d.addons.find((a) => !was.includes(a.id) && a.kind === "iptv" && a.name === "Look 334")?.id || null), before).catch(() => null);
      const row = ev.locator(`[data-name=addon-${added}]`);
      let said = "";
      if (added) {
        await row.locator("[data-name=reread]").click();
        said = await page.waitForFunction((id) => {
          const t = document.querySelector(`[data-name=addon-${id}] [data-ui=live-status]`)?.textContent || "";
          return /[1-9]\d* channels?/.test(t) && t;
        }, added, { timeout: 30000 }).then((h) => h.jsonValue()).catch(() => "");
        await page.evaluate((id) => fetch(`/api/admin/tv/addons/${id}`, { method: "DELETE" }), added);
      }
      ok(/\bsource\b/.test(forM3u) && /url/.test(forM3u) && !/text|username/.test(forM3u) && /text/.test(forPaste) && !/url|username/.test(forPaste) && !!added && /kids profiles see/.test(said),
        "the new look's Profiles & server: Live TV added from its own form (the fields for what it reads, a pasted list), its channels said, Read again "
        + JSON.stringify({ forM3u, forPaste, added: !!added, said }));
      await noError("Encore's own addons");
    }
    // Profiles & server's second piece (0.2.251): each profile's Encore TV switches, Server settings (save, Test)
    {
      await page.evaluate(() => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: "look251", password: "long enough pw" }) }));
      await page.reload();
      const row = page.locator("[data-ui=profile]", { hasText: "look251" });
      await row.locator("[data-ui=profile-tv]").waitFor({ timeout: 20000 });
      const tvOf = () => page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.username === "look251").tv));
      const animeWas = !!(await tvOf()).tv_anime;
      await row.getByRole("switch", { name: "Anime" }).click();
      await waitFor(page, (on) => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.username === "look251").tv.tv_anime === on), !animeWas);
      ok(/Movies & shows/.test(await row.locator("[data-ui=profile-tv]").innerText()), "the new look's Profiles & server: a profile's Encore TV, Anime switched for them");
      const tmdb = page.locator("[data-ui=settings-group][data-name=tmdb]");
      ok(/^Set/.test(await tmdb.locator("input[name=tmdb_key]").getAttribute("placeholder")) && !(await tmdb.locator("input[name=tmdb_key]").inputValue()),
        "the new look's Server settings: a key is never shown, only that it's set");
      const regionWas = await page.evaluate(() => fetch("/api/admin/settings").then((r) => r.json()).then((d) => d.settings.tmdb_region || ""));
      await tmdb.locator("input[name=tmdb_region]").fill("GB");
      await tmdb.getByRole("button", { name: "Save" }).click();
      await waitFor(page, () => fetch("/api/admin/settings").then((r) => r.json()).then((d) => d.settings.tmdb_region === "GB"));
      await tmdb.getByRole("button", { name: "Test" }).click();
      await page.waitForFunction(() => /TMDB accepted the key/.test(document.querySelector("[data-ui=settings-group][data-name=tmdb] [data-ui=settings-said]")?.textContent || ""), null, { timeout: 20000 });
      ok(true, "the new look's Server settings: TMDB's country saved, and Test asks TMDB");
      await page.evaluate((r) => fetch("/api/admin/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tmdb_region: r }) }), regionWas);
      ok(await page.locator("[data-ui=settings-group][data-name=features] [data-ui=feature]").count() > 0, "the new look's Server settings: the new features");
      await noError("Profiles & server's Encore TV and Server settings");
      const uid = await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.username === "look251").id));
      await page.evaluate((id) => fetch(`/api/admin/users/${id}`, { method: "DELETE" }), uid);
    }
    // a profile's own addons and One addon for several profiles, in the new look (0.2.252)
    {
      const mk = (n) => page.evaluate((n) => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: n, password: "long enough pw" }) }), n);
      await mk("look252"); await mk("look252b");
      const tvOf = (n) => page.evaluate((n) => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.username === n)), n);
      await page.reload();
      const row = page.locator("[data-ui=profile]", { hasText: /look252(?!b)/ });
      await row.locator("[data-name=set-addon]").click();
      const dlg = page.locator("[role=dialog]");
      await dlg.getByLabel("AIOStreams install link").fill(`http://127.0.0.1:${MEDIA}/addon/web/manifest.json`);
      await dlg.locator("[data-name=save]").click();
      await waitFor(page, () => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.username === "look252").tv.addon.configured));
      await page.waitForFunction(() => /AIOStreams web/.test([...document.querySelectorAll("[data-ui=profile]")].find((r) => /look252(?!b)/.test(r.textContent))?.textContent || ""), null, { timeout: 15000 });
      await dlg.waitFor({ state: "detached", timeout: 10000 });   // (it closes just after the list shows it, and fades out)
      ok(!(await page.content()).includes("/addon/web/"), "the new look's Profiles & server: an admin sets up a profile's addon (its link not shown)");
      await row.locator("[data-name=set-addon]").click();
      await dlg.getByLabel("Another addon's install link").fill(`http://127.0.0.1:${MEDIA}/addon/other/manifest.json`);
      await dlg.locator("[data-name=add-beside]").click();
      await waitFor(page, () => fetch("/api/admin/users").then((r) => r.json()).then((d) => (d.users.find((u) => u.username === "look252").tv.addon.links || []).length === 2));
      await dlg.waitFor({ state: "detached", timeout: 10000 });
      ok(true, "the new look's Profiles & server: another addon beside theirs");
      await row.locator("[data-name=remove-addon]").click();
      await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Remove", exact: true }).click();
      await waitFor(page, () => fetch("/api/admin/users").then((r) => r.json()).then((d) => !d.users.find((u) => u.username === "look252").tv.addon.configured));
      ok(true, "the new look's Profiles & server: Remove all addons, after asking");
      const ownerLinks = JSON.stringify((await tvOf("viewer")).tv?.addon?.links || []);
      const several = page.locator("[data-ui=admin-part][data-name=several-addon]");
      await several.getByRole("checkbox", { name: /^look252 ·/ }).click();
      await several.getByRole("checkbox", { name: /^look252b ·/ }).click();
      await several.getByRole("radio", { name: "Add this one beside theirs" }).click();
      await several.getByLabel("AIOStreams install link").fill(`http://127.0.0.1:${MEDIA}/addon/web/manifest.json`);
      await several.getByRole("button", { name: "Set for the ticked profiles" }).click();
      await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Add", exact: true }).click();
      await waitFor(page, () => fetch("/api/admin/users").then((r) => r.json()).then((d) => ["look252", "look252b"].every((n) => d.users.find((u) => u.username === n).tv.addon.configured)));
      ok(JSON.stringify((await tvOf("viewer")).tv?.addon?.links || []) === ownerLinks, "the new look's Profiles & server: One addon for several profiles, the ticked ones only");
      await noError("Profiles & server's addons");
      for (const n of ["look252", "look252b"]) { const u = await tvOf(n); await page.evaluate((id) => fetch(`/api/admin/users/${id}`, { method: "DELETE" }), u.id); }
    }
    // (0.2.236) an admin's Downloads from the same card (0.2.335: the new look's own, /server-downloads)
    await page.goto(BASE + "/next/#/settings?tab=account");
    await adminCard.waitFor({ timeout: 15000 });
    ok(/Downloads/.test(await adminCard.innerText()), "the new look's Account: an admin's Downloads");
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/server-downloads", { timeout: 15000 }),
      adminCard.locator("[data-name=server-downloads]").click()]);
    await page.waitForSelector("[data-ui=server-downloads]", { timeout: 15000 });
    ok(true, "the new look's Downloads: its own page");
    // (0.2.232) More of Encore TV in the new look's Account: today's New for you and pairing
    await page.goto(BASE + "/next/#/settings?tab=account");
    const moreCard = page.locator("[data-ui=settings-card][data-name=encore-more]");
    await moreCard.waitFor({ timeout: 15000 });
    // (0.2.338) no stock Configuration row (AIOStreams' configure page): Encore's addons are Settings → Movies & shows
    ok(!(await page.getByText("Addons, catalogs and profiles are set up on the configuration page.").count()), "the new look's Account: no Configuration row (addons are in Movies & shows)");
    ok(/New for you/.test(await moreCard.innerText()) && /Pair with another profile's TV/.test(await moreCard.innerText()),
      "the new look's Account: More of Encore TV, with New for you and Pair with another profile's TV");
    // (0.2.237) Your other settings first: today's Account
    ok(/^Your other settings/.test((await moreCard.innerText()).replace(/^More of Encore TV\s*/, "")), "the new look's Account: Your other settings, first in More of Encore TV");
    await Promise.all([page.waitForURL((u) => u.pathname === "/" && u.hash === "#/account", { timeout: 15000 }),
      moreCard.getByRole("button", { name: "Open" }).first().click()]);
    await page.waitForSelector("#acc-sound", { timeout: 15000 });
    ok(true, "the new look's Your other settings: today's Account");
    // (0.2.333, b1) Encore's own settings in the new look: what's skipped (shows, anime, SponsorBlock), the profile's on the
    // server as today's Account has them; and the PIN lock in Account
    {
      const meSet = () => page.evaluate(() => fetch("/api/me").then((r) => r.json()).then((d) => d.settings || {}));
      const pick = async (card, n, name) => {
        await card.getByRole("combobox").nth(n).click();
        await page.getByRole("option", { name, exact: true }).click();
      };
      await page.goto(BASE + "/next/#/settings?tab=playback");
      const showSkip = page.locator("[data-ui=settings-card][data-name=encore-show-skip]");
      await showSkip.waitFor({ timeout: 15000 });
      ok(!(await page.locator("[data-ui=settings-card][data-name=skipping]").count()), "the new look's Playback: no Skipping card of its own beside Encore's (a browser)");
      await pick(showSkip, 0, "Skip automatically");
      await waitFor(page, () => fetch("/api/me").then((r) => r.json()).then((d) => d.settings?.show_skip?.intro === "auto"));
      ok((await meSet()).show_skip?.outro === "button", "the new look's Playback: Skipping in shows saves the profile's show_skip (Intros: Skip automatically)");
      const sbCard = page.locator("[data-ui=settings-card][data-name=encore-sponsorblock]");
      await sbCard.waitFor({ timeout: 15000 });
      await pick(sbCard, 0, "Do nothing");
      await waitFor(page, () => fetch("/api/me").then((r) => r.json()).then((d) => d.settings?.sponsorblock?.sponsor === "off"));
      ok((await meSet()).sponsorblock?.selfpromo === "auto", "the new look's Playback: SponsorBlock saves the profile's kinds (Sponsor: Do nothing)");
      await page.evaluate(() => fetch("/api/me/settings", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ show_skip: { intro: "button", recap: "button", outro: "button" }, sponsorblock: { sponsor: "auto" } }) }));
      await page.goto(BASE + "/next/#/settings?tab=account");
      const pinCard = page.locator("[data-ui=settings-card][data-name=encore-pin-lock]");
      await pinCard.waitFor({ timeout: 15000 });
      await pinCard.getByLabel("A PIN: 4 to 8 digits").fill("8642");
      await pinCard.getByRole("button", { name: "Set PIN" }).click();
      await waitFor(page, () => fetch("/api/lock/state").then((r) => r.json()).then((d) => d.pin === true));
      ok(true, "the new look's Account: PIN lock sets the profile's PIN");
      // (0.2.360) a locked session in the new look: today's number pad there (it went to today's page before), and the
      // right PIN carries on in the new look
      await page.evaluate(() => fetch("/api/lock/now", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }));
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/settings?tab=account");
      const padHere = await page.waitForSelector("#pinlock .pl-pad", { timeout: 20000 }).then(() => true, () => false);
      ok(padHere && new URL(page.url()).pathname.startsWith("/next/"), `the new look, locked: the PIN lock's number pad, in the new look (${page.url()})`);
      await page.keyboard.press("ArrowRight");   // (a remote's arrows move on its pad)
      ok(await page.evaluate(() => document.activeElement?.dataset?.k === "2"), "the new look, locked: a remote's arrows move on the number pad");
      await page.keyboard.type("8642"); await page.click('#pinlock [data-k="ok"]');
      await page.waitForFunction(() => !document.querySelector("#pinlock"), null, { timeout: 15000 });
      await pinCard.waitFor({ timeout: 20000 });
      ok(new URL(page.url()).pathname.startsWith("/next/") && !(await page.evaluate(() => fetch("/api/lock/state").then((r) => r.json()))).locked,
        "the new look, locked: the right PIN unlocks, and the new look carries on");
      await page.evaluate(() => { Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
      ok(await waitFor(page, async () => (await (await fetch("/api/lock/state")).json()).locked === true, null, { timeout: 5000 }).then(() => true, () => false),
        "the new look: out of sight with nothing playing, it locks, as today's page");
      await page.evaluate(() => { delete document.hidden; });
      await page.evaluate(() => fetch("/api/lock/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin: "8642" }) }));   // (no page left while it has a PIN: that locks it)
      await pinCard.getByRole("button", { name: "Remove" }).waitFor({ timeout: 15000 });
      if (await pinCard.getByLabel("Current PIN").count()) await pinCard.getByLabel("Current PIN").fill("8642");
      await pinCard.getByRole("button", { name: "Remove" }).click();
      await waitFor(page, () => fetch("/api/lock/state").then((r) => r.json()).then((d) => d.pin === false));
      ok(true, "the new look's Account: PIN lock removes it");
      await noError("Encore's settings in the new look");
    }
    // (0.2.334, b1) Settings → Movies & shows: today's Account → Movies & shows in the new look (your addons, Reload,
    // services, Real-Debrid's key)
    {
      const st = await page.evaluate(() => fetch("/api/tv/addon").then((r) => r.json()));
      await page.goto(BASE + "/next/#/settings?tab=movies-shows");
      const addons = page.locator("[data-ui=settings-card][data-name=encore-addons]");
      await addons.waitFor({ timeout: 15000 });
      const text = await addons.innerText();
      ok((st.links || []).every((x) => text.includes(x.name)) && (!st.links?.length || /catalog/.test(text)),
        "the new look's Movies & shows: your addons, by name, with their catalogs (" + (st.links || []).map((x) => x.name).join(", ") + ")");
      ok(st.locked ? !(await addons.locator("[data-ui=encore-addon-add]").count()) : (await addons.locator("[data-ui=encore-addon-add]").count()) === 1,
        "the new look's Movies & shows: a box for another addon's link (not when an admin manages them)");
      if (st.links?.length) {
        await addons.getByRole("button", { name: "Reload", exact: true }).click();
        await page.locator("[data-sonner-toast]", { hasText: /^Reloaded|Couldn't reload/ }).first().waitFor({ timeout: 30000 });
        ok(true, "the new look's Movies & shows: Reload reads your addons again");
      }
      const svc = page.locator("[data-ui=encore-services] button").first();
      if (await svc.count()) {
        const before = JSON.stringify((await page.evaluate(() => fetch("/api/me").then((r) => r.json()))).settings?.tv_services || []);
        await svc.click();
        await waitFor(page, (b) => fetch("/api/me").then((r) => r.json()).then((d) => JSON.stringify(d.settings?.tv_services || []) !== b), before);
        await svc.click();
        await waitFor(page, (b) => fetch("/api/me").then((r) => r.json()).then((d) => JSON.stringify(d.settings?.tv_services || []) === b), before);
        ok(true, "the new look's Movies & shows: a streaming service on and off again (tv_services)");
      }
      if (st.configured) {
        const rd = page.locator("[data-ui=settings-card][data-name=encore-debrid]");
        await rd.waitFor({ timeout: 15000 });
        await rd.getByLabel("Your Real-Debrid API key").fill("rdgoodkey0123456789abcdef");
        await rd.getByRole("button", { name: "Add", exact: true }).click();
        await rd.getByText(/^Connected as/).waitFor({ timeout: 15000 });
        ok(true, "the new look's Movies & shows: a Real-Debrid key connects (a fake Real-Debrid)");
        await rd.getByRole("button", { name: "Remove", exact: true }).click();
        await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Remove", exact: true }).click();
        await rd.getByLabel("Your Real-Debrid API key").waitFor({ timeout: 15000 });
        ok(await page.evaluate(() => fetch("/api/tv/debrid").then((r) => r.json()).then((d) => !d.connected)), "the new look's Movies & shows: Remove takes the key away");
      }
      await noError("Movies & shows in the new look");
    }
    await page.goto(BASE + "/next/#/settings?tab=account");
    await moreCard.waitFor({ timeout: 15000 });
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/alerts", { timeout: 15000 }),
      moreCard.getByRole("button", { name: "Open" }).nth(1).click()]);
    ok(true, "the new look's New for you: its own page (0.2.247)");
    // (0.2.234) Your Real-Debrid in More of Encore TV, only with a key (a fake Real-Debrid): today's page
    const rdPost = (m, b) => page.evaluate(([m, b]) => fetch("/api/tv/debrid", { method: m, headers: { "Content-Type": "application/json" },
      body: b && JSON.stringify(b) }).then((r) => r.status), [m, b]);
    await page.goto(BASE + "/next/#/settings?tab=account");
    await moreCard.waitFor({ timeout: 15000 });
    await sleep(1500);
    ok(!/Your Real-Debrid/.test(await moreCard.innerText()), "the new look's Account: no Your Real-Debrid without a key");
    ok(await rdPost("POST", { key: "rdgoodkey0123456789abcdef" }) === 200, "the new look's Account: a Real-Debrid key, for Your Real-Debrid");
    await page.reload();
    await moreCard.getByText("Your Real-Debrid").waitFor({ timeout: 15000 });
    // (0.2.335, b1) its own page in the new look: who's connected, what was asked for lately, what's on the account
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/debrid", { timeout: 15000 }),
      moreCard.locator("[data-name=your-debrid]").click()]);
    await page.locator("[data-ui=your-debrid] [data-ui=debrid-torrents] ul, [data-ui=your-debrid] [data-ui=debrid-torrents] p:has-text('Nothing on your account')").first().waitFor({ timeout: 20000 });
    ok(/Connected as /.test(await page.locator("[data-ui=debrid-who]").innerText()) && (await page.locator("[data-ui=debrid-asked]").count()) === 1,
      "the new look's Account: Your Real-Debrid, with a key: its own page (who, asked for lately, on the account)");
    await noError("Your Real-Debrid");
    await rdPost("DELETE");
    // (0.2.235) a screen open on this profile: More of Encore TV has it, with Remote (0.2.335: the new look's own remote)
    const scrPage = await page.context().newPage();
    await scrPage.goto(BASE + "/api/tv/screens");
    await scrPage.evaluate(() => { window.__es = new EventSource("/api/tv/screens/events?id=nextremotetv01&name=Den%20TV"); });
    await waitFor(page, () => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.some((x) => x.id === "nextremotetv01")));
    await page.goto(BASE + "/next/#/settings?tab=account");
    await page.reload();
    await moreCard.getByText("Den TV").waitFor({ timeout: 15000 });
    await moreCard.getByRole("button", { name: "Remote" }).first().click();
    ok(await page.waitForFunction(() => /Den TV/.test(document.querySelector("[data-ui=screen-remote]")?.closest("[role=dialog]")?.textContent
      || document.querySelector("[data-ui=screen-remote]")?.textContent || ""), null, { timeout: 15000 }).then(() => true, () => false) && page.url().includes("/next/"),
      "the new look's Account: a screen open on this profile, with Remote: the new look's own remote");
    await page.locator("[data-ui=screen-remote] [data-name=remote-leave]").click({ timeout: 10000 }).catch(() => page.keyboard.press("Escape"));   // (0.2.419: closing it alone would go on casting)
    await scrPage.close();
    await page.evaluate(() => localStorage.removeItem("tv.cast"));   // (no cast to pick up again on the next load)
    // (0.2.238, step 3) in a browser a movie plays in the new look's own player, through Encore's relay (its one version)
    // (the profile's pick for it: Japanese, the file's own first track; 0.2.240 below starts in it)
    await page.evaluate(() => fetch("/api/tv/tracks", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: { tt0000047: { audio: "ja" } } }) }));
    await page.goto(BASE + "/next/#/item/movie:tt0000047");
    const playBtn = page.getByRole("button", { name: /^(Play|Resume)/ }).first();
    await playBtn.waitFor({ timeout: 15000 });
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash.startsWith("#/play/movie") && u.hash.includes("tt0000047"), { timeout: 15000 }), playBtn.click()]);
    await page.waitForFunction(() => { const v = document.querySelector("video");
      return !!v && /^https?:\/\/[^/]+\/api\/tv\/addon\/media\/movie\/tt0000047\/[0-9a-f]+\?s=/.test(v.currentSrc) && v.currentTime > 1; }, null, { timeout: 30000 });
    ok(true, "the new look's player: a movie plays through Encore's relay");
    await waitFor(page, () => fetch("/api/tv/admin/stats").then((r) => r.json())
      .then((d) => d.online.some((o) => o.players.some((x) => x.video && x.video.id === "a:movie:tt0000047"))));
    ok(true, "the new look's player: its heartbeat (Server stats: watching now)");
    // (0.2.240) its Audio menu: the version's sound tracks from the server (lib/encore/sound.ts). It starts in the profile's
    // pick for the movie (Japanese, set above: the file's own sound), and English comes from the server beside the muted video
    await page.mouse.move(300, 200);
    await page.mouse.move(320, 220);
    const audioBtn = page.getByRole("button", { name: "Audio" });
    await audioBtn.waitFor({ timeout: 30000 });
    await audioBtn.click();
    const aItems = page.locator("[data-ui=player-menu-item]");
    await aItems.nth(1).waitFor({ timeout: 15000 });
    const aNames = (await aItems.allInnerTexts()).map((x) => x.replace(/\s+/g, " ").trim());
    const aOn = (await page.locator("[data-ui=player-menu-item][data-selected]").innerText()).trim();
    ok(aNames.length === 2 && /^Japanese/.test(aNames[0]) && /^English/.test(aNames[1]) && /^Japanese/.test(aOn)
      && !(await page.evaluate(() => document.querySelector("video").muted)),
      "the new look's player: Audio lists the version's sound tracks, the profile's pick on (" + aNames.join(" | ") + "; on: " + aOn + ")");
    const fromServer = page.waitForRequest(/\/api\/tv\/addon\/sound\/movie\/tt0000047\/[^/?]+\/1\.(opus|aac)\?s=[^&]+&t=/, { timeout: 30000 });
    await aItems.filter({ hasText: "English" }).click();
    await fromServer;
    await page.waitForFunction(() => { const v = document.querySelector("video"); return v.muted && !v.paused && v.currentTime > 1; }, null, { timeout: 30000 });
    ok(true, "the new look's player: Audio → English: from the server, the video muted beside it");
    await waitFor(page, () => fetch("/api/tv/tracks").then((r) => r.json()).then((d) => d.items.tt0000047?.audio === "en"));
    ok(true, "the new look's player: the audio picked is the profile's for the movie");
    // (0.2.239) Skip intro in the new look's player: an episode's times from Encore's sources (TheIntroDB, asked from the page)
    await page.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
    await page.locator("[data-ui=skip-segment]", { hasText: "Skip intro" }).waitFor({ timeout: 30000 });
    ok(true, "the new look's player: Skip intro, from Encore's sources (TheIntroDB)");
    // (0.2.241) a skip forward by hand early in an episode: learned for the show's season (season 2: nothing else asks it)
    const longEp = readFileSync(path.join(files, "long-episode.webm"));   // (answered in parts, as the relay does: seeking needs it)
    await page.route(/\/api\/tv\/addon\/media\/series\/tt0000002:2:1\//, (r) => {
      const m = /bytes=(\d+)-(\d*)/.exec(r.request().headers().range || "");
      const a = m ? +m[1] : 0, b = m && m[2] ? +m[2] : longEp.length - 1;
      return r.fulfill({ status: m ? 206 : 200, body: longEp.subarray(a, b + 1), contentType: "video/webm",
        headers: { "Accept-Ranges": "bytes", ...(m && { "Content-Range": `bytes ${a}-${b}/${longEp.length}` }) } });
    });
    await page.goto(BASE + "/next/#/play/episode:tt0000002:2:1");
    await page.waitForFunction(() => { const v = document.querySelector("video"); return !!v && v.duration > 300 && !v.paused && v.currentTime > 4; }, null, { timeout: 30000 });
    await page.evaluate(() => { document.querySelector("video").currentTime = 50; });
    await waitFor(page, () => fetch("/api/tv/shows/skips/series/tt0000002:2:2?len=360").then((r) => r.json())
      .then((d) => d.learned.some((x) => x.category === "intro" && x.start >= 3 && x.start < 8 && Math.abs(x.end - 50) < 2)), null, { timeout: 20000 });
    ok(true, "the new look's player: a skip by hand early in an episode, learned for the show (its next episodes' Skip intro)");
    await page.mouse.move(400, 300);
    await page.locator("[data-ui=player-button][data-name=exit]").first().click({ timeout: 10000 });
    await page.locator("[data-ui=mini-player]").waitFor({ timeout: 15000 });
    ok(!/#\/play\//.test(await page.evaluate(() => location.hash))
      && await page.evaluate(() => [...document.querySelectorAll("video")].some((v) => !v.paused)),
      "the new look's player in a browser: Back keeps it playing in the mini player (Settings → Player → Back: Stop, as before)");
    // (0.2.309, the owner's p2) the browser's own Back from the player, as its Back button: the page you came from, the
    // video playing on in the mini player (0.2.295: Settings → Player → Back at mini, the default)
    await page.goto(BASE + "/next/#/");
    await page.reload();
    await page.locator("[data-ui=home-rows]").waitFor({ timeout: 20000 });
    ok(!(await page.locator("[data-ui=mini-player]").count()), "the new look's player in a browser: no mini player before (the browser's Back check)");
    // (opened as a person does, by an in-app link through the router's history: a hash set from outside counts as
    // "replace", which stops it, as layout.tsx says)
    await page.evaluate(() => { const a = document.createElement("a"); a.href = "#/play/episode:tt0000002:2:1"; a.textContent = "play";
      document.querySelector("main")?.append(a); a.click(); a.remove(); });
    await page.waitForFunction(() => { const v = document.querySelector("video"); return !!v && !v.paused && v.currentTime > 2; }, null, { timeout: 30000 });
    await page.goBack();
    await page.locator("[data-ui=mini-player]").waitFor({ timeout: 15000 });
    await page.waitForTimeout(1500);
    const backed = await page.evaluate(() => ({ hash: location.hash, playing: [...document.querySelectorAll("video")].some((v) => !v.paused && v.currentTime > 2) }));
    ok(!/#\/play\//.test(backed.hash) && backed.playing,
      "the new look's player in a browser: the browser's Back too keeps it playing in the mini player (" + JSON.stringify(backed) + ")");
    await page.unroute(/\/api\/tv\/addon\/media\/series\/tt0000002:2:1\//);
    // several versions: their Versions list, with Encore's
    await page.goto(BASE + "/next/#/item/movie:tt0000001");
    // (0.2.286: Play takes the best version by itself; Pick a version, beside it, lists them)
    const playMany = page.locator("[data-ui=item-action][data-name=versions]").first();
    await playMany.waitFor({ timeout: 15000 });
    await playMany.click();
    await page.locator("[data-ui=version-name]").first().waitFor({ timeout: 15000 });
    // (their names filled in and drawn: a busy machine once read the three rows still empty, and GitHub's once read
    // them with their text there but not yet shown, so the wait asks for the drawn text, as the check reads it)
    await page.waitForFunction(() => [...document.querySelectorAll("[data-ui=version-name]")].filter((n) => n.innerText.trim()).length >= 3, null, { timeout: 20000 }).catch(() => {});
    const vNames = await page.locator("[data-ui=version-name]").allInnerTexts();
    ok(vNames.length === 3 && vNames.some((n) => /Elsewhere/.test(n)), "the new look's player: Versions lists Encore's versions: " + vNames.join(" | ").replace(/\s+/g, " "));
    ok(!(await page.locator("[data-name=copy-link]").count()), "the new look's Versions: no Copy stream link (no stream links on devices)");
    // (0.2.242) a version that won't play (Elsewhere: the relay refuses it): their failover plays the next one that plays in
    // this browser, as today's player does, and the failure goes to Server stats' What went wrong
    const fhdV = (await (await page.request.get(BASE + "/api/tv/addon/streams/movie/tt0000001")).json()).versions.find((v) => /FHD/.test(v.name)).v;
    await page.locator("[data-ui=version]", { hasText: "Elsewhere" }).locator("[data-ui=version-play]").click();
    await page.waitForFunction((v) => { const e = document.querySelector("video"); return !!e && e.currentSrc.includes(v) && e.currentTime > 0.3; }, fhdV, { timeout: 30000 });
    ok(!(await page.locator("[data-ui=player-error]").count()), "the new look's player: a version that won't play: the next one plays instead");
    ok(await page.evaluate(() => fetch("/api/tv/admin/stats").then((r) => r.json()).then((d) => d.problems.some((x) => x.video === "a:movie:tt0000001"
      && x.engine === "web" && /^This version wouldn't play; trying another$/.test(x.message)))), "…and the failure is in Server stats' What went wrong");
    // (0.2.243) Get it ready on Real-Debrid from their Versions list, with the profile's key (a fake Real-Debrid): a Not
    // Ready version offers it and asks for it (nothing plays); listed again, it says how far Real-Debrid has got
    const rdAsk = (u, b, m = "POST") => page.evaluate(([x, y, z]) => fetch(x, { method: z, headers: { "Content-Type": "application/json" }, body: y && JSON.stringify(y) }).then((r) => r.status), [u, b, m]);
    ok(await rdAsk("/api/tv/debrid", { key: "rdgoodkey0123456789abcdef" }) === 200, "the new look's Get it ready: a profile's Real-Debrid key");
    await page.evaluate(async () => {   // (today's Get it ready asked for it earlier: off the account, so it's Not Ready again)
      for (const t of (await (await fetch("/api/tv/debrid/torrents")).json()).torrents) await fetch(`/api/tv/debrid/torrents/${t.id}`, { method: "DELETE" });
    });
    await page.goto(BASE + "/next/#/item/movie:tt0000045");
    const playNr = page.locator("[data-ui=item-action][data-name=versions]").first();
    await playNr.waitFor({ timeout: 15000 });
    await playNr.click();
    const readyBtn = page.locator("[data-ui=version-action][data-name=ready]").first();
    await readyBtn.waitFor({ timeout: 15000 });
    ok(/^(Get it ready on Real-Debrid|Getting it ready on Real-Debrid: \d+%)/.test(await readyBtn.getAttribute("aria-label")),
      "the new look's Versions: a Not Ready version offers Get it ready on Real-Debrid: " + await readyBtn.getAttribute("aria-label"));
    ok(await page.locator("[data-ui=version-action][data-name=ready]").count() === 1, "…only on the Not Ready one");
    await readyBtn.click();
    await page.locator("[data-sonner-toast]", { hasText: /Asked Real-Debrid for it|Real-Debrid: \d+%|Ready on Real-Debrid/ }).first().waitFor({ timeout: 15000 });
    ok(!(await page.$("video")), "…asked for, and nothing plays");
    await page.waitForFunction(() => /^Getting it ready on Real-Debrid: \d+%/.test(document.querySelector("[data-ui=version-action][data-name=ready]")?.getAttribute("aria-label") || ""), null, { timeout: 15000 });
    ok(true, "the new look's Versions: then how far Real-Debrid has got");
    await page.keyboard.press("Escape");
    // (0.2.335, b1) Your Real-Debrid in the new look: the one just asked for, how far it's got, and on the account (Remove)
    await page.goto(BASE + "/next/#/debrid");
    await page.reload();
    const asked = page.locator("[data-ui=debrid-asked] li").first();
    await asked.waitFor({ timeout: 20000 });
    const rdRow = page.locator("[data-ui=debrid-torrents] li").first();
    await rdRow.waitFor({ timeout: 20000 });
    ok(/\d+%|Ready on Real-Debrid|Waiting for room/.test(await asked.innerText()) && /added by Encore/.test(await rdRow.innerText()),
      "the new look's Your Real-Debrid: what was asked for and how far it's got, and on the account, added by Encore (" + (await asked.innerText()).replace(/\s+/g, " ").slice(0, 100) + ")");
    const rdCount = await page.locator("[data-ui=debrid-torrents] li").count();
    await rdRow.locator("[data-name=remove]").click();
    await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Remove", exact: true }).click();
    await page.waitForFunction((n) => document.querySelectorAll("[data-ui=debrid-torrents] li").length === n - 1, rdCount, { timeout: 15000 });
    ok(await page.evaluate((n) => fetch("/api/tv/debrid/torrents").then((r) => r.json()).then((d) => d.torrents.length === n - 1), rdCount),
      "the new look's Your Real-Debrid: Remove (once you say so) takes it off the account");
    await rdAsk("/api/tv/debrid", null, "DELETE");
    // (0.2.244) Wrong episode? in their Versions list, from the player (S1 E2's FHD file is E3 in the fake addon's release):
    // which episode it was, the next and the one before first; Encore puts the release's numbering right and plays its
    // right file (the E1 file) from the start; Undo takes it back
    const wrongE1 = (await (await page.request.get(BASE + "/api/tv/addon/streams/series/tt0000002:1:1")).json()).versions.find((v) => /FHD/.test(v.name)).v;
    await page.goto(BASE + "/next/#/play/episode:tt0000002:1:2");
    await page.waitForFunction(() => { const e = document.querySelector("video"); return !!e && e.currentTime > 0.3; }, null, { timeout: 30000 });
    await page.mouse.move(400, 300);
    await page.locator("[data-name=versions]:not([data-ui=item-action])").first().click();
    await page.locator("[data-ui=version]", { hasText: "FHD" }).getByRole("button", { name: "More" }).click();
    await page.locator("[role=menuitem][data-name=wrong-episode]").click();
    const wrongDlg = page.locator("[role=dialog][data-name=wrong-episode]");
    await wrongDlg.locator("[data-name=it-was]").first().waitFor({ timeout: 15000 });
    const wrongRows = await wrongDlg.locator("button[data-name]").allInnerTexts();
    ok(/^It was E3/.test(wrongRows[0]) && /^It was E1/.test(wrongRows[1]) && wrongRows.some((r) => /^Not sure: just stop using this version/.test(r))
      && /instead of S1 E2/.test(await wrongDlg.innerText()), "the new look's Wrong episode?: which episode it was, the next and the one before first, and Not sure " + JSON.stringify(wrongRows));
    await wrongDlg.locator("[data-name=it-was][data-episode='3']").click();
    await page.waitForFunction((v) => { const e = document.querySelector("video"); return !!e && e.currentSrc.includes(v) && e.currentTime > 0.3; }, wrongE1, { timeout: 30000 });
    const fixedToast = page.locator("[data-sonner-toast]", { hasText: "Fixed: this release numbers season 1 one lower" });
    await fixedToast.waitFor({ timeout: 10000 });
    ok((await (await page.request.get(BASE + "/api/tv/addon/streams/series/tt0000002:1:2")).json()).versions.find((v) => v.v === wrongE1)?.remapped === 1,
      "the new look's Wrong episode?: the release's numbering put right, and its right file plays from the start");
    await fixedToast.getByRole("button", { name: "Undo" }).click();
    await waitFor(page, async () => !(await (await fetch("/api/tv/addon/streams/series/tt0000002:1:2")).json()).versions.some((v) => v.other || v.remapped));
    ok(true, "the new look's Wrong episode?: Undo takes it back");
    await page.goto(BASE + "/next/#/");
    await page.evaluate(() => fetch("/api/tv/positions/" + encodeURIComponent("a:series:tt0000002:1:2"), { method: "DELETE" }));
    await page.goto(BASE + "/next/#/item/movie:tt0000001");
    await page.getByRole("button", { name: /^(Play|Resume)/ }).first().waitFor({ timeout: 15000 });
    await page.keyboard.press("Escape");
    await page.goto(BASE + "/#/");
    page.off("pageerror", onErr);
    ok(!errs.length, "the new look: nothing went wrong on its pages" + (errs.length ? `: ${errs[0]}` : ""));
  }

  await page.evaluate(() => fetch("/api/tv/addon", { method: "DELETE" }));
  await page.goto(BASE + "/#/");

  // --- the music site is a separate site, with the same profiles
  const music = await ctx.newPage();
  await music.goto(MUSIC + "/");
  await music.waitForSelector("#topbar:not([hidden]), #gate-form");
  ok(await music.title() === "Encore", "the music site is its own site");
  ok(await page.evaluate(() => fetch("/api/auth/state").then((r) => r.json()).then((s) => s.music_url === "http://127.0.0.1:8081")), "Encore TV knows the music site's address");

  // --- Profiles & server (on the music site): an admin gives a profile Encore TV's movies and shows / Anime, and sets up its addon
  await page.evaluate(() => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "kid", password: "password99" }) }));
  const kidId = await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.username === "kid").id));
  await music.goto(MUSIC + "/#/admin");
  const kidRow = `.user-row[data-uid="${kidId}"]`;
  await music.waitForSelector(`${kidRow} .tv-access`);
  ok(!(await music.isChecked(`${kidRow} [data-access="tv_addons"]`)) && !(await music.isChecked(`${kidRow} [data-access="tv_anime"]`))
    && await music.isChecked('.user-row:has(.pill) [data-access="tv_addons"]'), "Profiles & server: Movies & shows and Anime are off for a new profile (on for admins)");
  await music.check(`${kidRow} [data-access="tv_addons"]`);
  await waitFor(music, (id) => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.id === id).tv.tv_addons), kidId);
  await music.click(`${kidRow} [data-act="tv-addon"]`);
  await music.fill(`${kidRow} .tv-addon-form input[name="url"]`, `http://127.0.0.1:${MEDIA}/addon/kid/manifest.json`);
  await music.click(`${kidRow} .tv-addon-form button.accent`);
  await music.waitForFunction((r) => /Addon: AIOStreams kid/.test(document.querySelector(`${r} .tv-addon-line`)?.textContent || ""), kidRow, { timeout: 20000 });
  ok(!(await music.innerHTML(kidRow)).includes("/addon/kid/"), "an admin switches it on for them and sets up their addon (the link isn't shown)");
  await music.check(`${kidRow} [data-access="locked"]`);
  await waitFor(music, (id) => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.id === id).tv.locked), kidId);
  const kid = await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => d.users.find((u) => u.username === "kid")));
  ok(kid.tv.tv_addons && !kid.tv.tv_anime && kid.tv.locked && kid.tv.addon?.name === "AIOStreams kid", "and locks it: only admins change it"
    + (kid.tv.tv_addons && !kid.tv.tv_anime && kid.tv.locked && kid.tv.addon?.name === "AIOStreams kid" ? "" : " " + JSON.stringify({ ...kid.tv, addon: kid.tv.addon && { name: kid.tv.addon.name } })));
  // One addon for several profiles: tick them, paste one link (here only the kid, so the admin's own stays as it is)
  await music.check(`#addon-several input[name="who"][value="${kidId}"]`);
  await music.fill('#addon-several input[name="url"]', `http://127.0.0.1:${MEDIA}/addon/kid2/manifest.json`);
  await music.click("#addon-several button.accent");
  await music.waitForFunction(() => /replaces their addons or joins/.test(document.querySelector("#addon-several .err").textContent));
  ok(true, "Profiles & server: one addon for several profiles asks: replace their addons, or add this one");
  await music.check('#addon-several input[name="how"][value="replace"]');
  music.once("dialog", (d) => d.accept());
  await music.click("#addon-several button.accent");
  await music.waitForFunction((r) => /Addon: AIOStreams kid2/.test(document.querySelector(`${r} .tv-addon-line`)?.textContent || ""), kidRow, { timeout: 20000 });
  ok(!(await music.content()).includes("/addon/kid2/"), "Profiles & server: one addon for several profiles at once (the link isn't shown)");
  await music.reload(); await music.waitForSelector(`${kidRow} .tv-access`); await shot(music, "admin-tv-access");
  await page.evaluate((id) => fetch(`/api/admin/users/${id}`, { method: "DELETE" }), kid.id);

  // --- Profiles & server → Addons for movies & shows (addonset.py; the owner's picks, 2026-11-06): an admin adds a Stremio
  // addon for everyone; a profile switches it on on its Account page, and its row joins Movies
  await music.goto(MUSIC + "/#/admin");
  await music.waitForSelector("#addon-add");
  await music.fill('#addon-add input[name="s_url"]', `http://127.0.0.1:${MEDIA}/free/manifest.json`);
  await music.click("#addon-add button.accent");
  await music.waitForFunction(() => /Free Films/.test(document.querySelector("#addons-panel")?.textContent || "")
    && /Off for everyone/.test(document.querySelector("#addons-panel").textContent), null, { timeout: 20000 });
  ok(!(await music.innerHTML("#addons-panel")).includes("/free/") && await music.$('.user-row:has(.pill) [data-extra]'),
    "Profiles & server: an admin adds a Stremio addon for everyone, off until switched on (its link isn't shown; a switch on each profile)");
  await shot(music, "admin-addons");
  // Live TV's form: only the fields for what it reads (a free list needs none of the others)
  await music.selectOption('#addon-add select[name="kind"]', "iptv");
  const shownFields = () => music.$$eval('#addon-add .addon-kind[data-kind="iptv"] .set-row:not([hidden]) [name]', (els) => els.map((e) => e.name.slice(2)).join(","));
  const forM3u = await shownFields();
  await music.selectOption('#addon-add select[name="s_source"]', "free:freetv");
  const forFree = await shownFields();
  await music.selectOption('#addon-add select[name="s_source"]', "xtream");
  const forXtream = await shownFields();
  ok(forM3u === "source,url,kids_groups" && forFree === "source,kids_groups" && forXtream === "source,server,username,password,kids_groups",
    `Live TV's form: only the fields for the source picked (${forM3u} | ${forFree} | ${forXtream})`);
  await music.selectOption('#addon-add select[name="kind"]', "stremio");
  await page.goto(BASE + "/#/account");
  await page.waitForSelector("#addon-extras [data-extra]");
  await page.check("#addon-extras [data-extra]");
  await waitFor(page, () => fetch("/api/tv/addon").then((r) => r.json()).then((d) => d.extras.some((x) => x.name === "Free Films" && x.on)));
  await page.goto(BASE + "/#/movies");
  await page.waitForFunction(() => [...document.querySelectorAll("#m-rows h2")].some((h) => /Free classics.*Free Films/.test(h.textContent)), null, { timeout: 20000 });
  ok(true, "Account: switched on; its row joins Movies, saying which addon it's from");
  {   // the server out of reach while you browse (the owner's yes on the UI audit): a strip at the top, with Try again; the page
      // stays; once it answers, the strip goes
    await page.evaluate(() => { window.__realFetch2 = window.fetch;
      window.fetch = (u, o) => (/\/api\/|\/healthz/.test(String(u)) ? Promise.reject(new TypeError("Failed to fetch")) : window.__realFetch2(u, o));
      api("/api/tv/addon").catch(() => {}); });
    await page.waitForSelector("#offline", { timeout: 5000 });
    ok(/Can't reach your server/.test(await page.textContent("#offline")) && await page.$("#m-rows .tcard"),
      "the server out of reach: a strip at the top says so, the page stays as it was");
    await page.click("#offline button");
    await page.waitForFunction(() => /Still can't reach/.test(document.querySelector("#offline")?.textContent || ""), null, { timeout: 10000 });
    await page.evaluate(() => { window.fetch = window.__realFetch2; });
    await page.click("#offline button");
    await page.waitForFunction(() => !document.querySelector("#offline"), null, { timeout: 10000 });
    ok(true, "its Try again: still out of reach, it says so; back, the strip goes");
  }
  await page.evaluate(() => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => Promise.all(d.addons.map((x) => fetch(`/api/admin/tv/addons/${x.id}`, { method: "DELETE" })))));

  // --- Live TV (livetv.py; the owner's picks, 2026-11-06): an admin adds an IPTV list; the Live tab, its Guide, a channel
  // playing through the server's tuner, channel up, a favourite
  await page.evaluate((m) => fetch("/api/admin/tv/addons", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: "iptv", name: "Home IPTV", everyone: true, settings: { source: "m3u", url: `http://127.0.0.1:${m}/iptv/list.m3u` } }) }), MEDIA);
  await page.goto(BASE + "/#/movies");
  await waitFor(page, () => fetch("/api/tv/addon").then((r) => r.json()).then((d) => d.live));
  await page.waitForSelector("#m-rows .tcard");
  await page.goto(BASE + "/#/live");
  await page.waitForSelector("#l-rows .ld-groups .chip");
  const groupChips = await page.$$eval("#l-rows .ld-groups .chip", (h) => h.map((x) => x.firstChild.textContent.trim()));
  ok(await page.$('.watch-tabs a.active[href="#/live"]') && groupChips.join("|") === "News|Kids|Movies" && await page.$('#l-rows a[href="#/live/discover"]')
    && await page.$("#l-rows .ld-search input") && /Star channels to keep them here/.test(await page.textContent("#l-rows")),
    "Live: Guide, Discover and Recordings, a search box, a hint to star channels, the groups as one row of chips (Watch's Live tab) " + JSON.stringify(groupChips));
  await shot(page, "live-tab");
  await page.click('#l-rows a[href="#/live/guide"]');
  await page.waitForSelector(".guide .g-prog");
  ok(/Morning News/.test(await page.textContent(".guide")) && /Cartoons/.test(await page.textContent(".guide")) && await page.$(".guide .g-now"),
    "the Guide: channels down, time across, now marked");
  await shot(page, "live-guide");
  // Discover (the owner's picks on the Live TV Discover page, 2026-11-07): what's on across the lists, a Kind chip, a
  // search from the Live tab, a later programme's menu, a group's channels
  await page.goto(BASE + "/#/live/discover");
  await page.waitForSelector("#ld-res .ld-grid .lcard");
  const dSays = await page.textContent("#ld-res");
  ok(/Morning News/.test(dSays) && /Cartoons/.test(dSays) && /Test News · \d+ min left/.test(dSays) && await page.$('#ld-top .chip[data-k="kind"][data-v="films"]')
    && await page.$('#ld-top .chip[data-k="when"][data-v="now"].active'), "Discover: what's on now across the lists, the channel on each card, a chip for each kind");
  await page.click('#ld-top .chip[data-k="kind"][data-v="films"]');
  await page.waitForFunction(() => { const t = document.querySelector("#ld-res")?.textContent || ""; return /Scary Movie/.test(t) && !/Morning News/.test(t); });
  ok(/kind=films/.test(await page.evaluate(() => location.hash)) && await page.evaluate(() => document.activeElement?.dataset?.v) === "films",
    "Discover: a Kind chip shows only those, changes the address in place, and keeps focus on the chip");
  await shot(page, "live-discover");
  await page.goto(BASE + "/#/live");
  await page.waitForSelector("#l-rows .ld-search input");
  await page.fill("#l-rows .ld-search input", "weather");
  await page.press("#l-rows .ld-search input", "Enter");
  await page.waitForSelector("#ld-res .ld-grid .lcard");
  const wTitles = await page.$$eval("#ld-res .ld-grid .lcard .v-title", (h) => h.map((x) => x.textContent.trim()));
  ok(/when=any/.test(await page.evaluate(() => location.hash)) && wTitles.length >= 4 && wTitles.every((t) => /weather/i.test(t))
    && await page.$('#ld-top .chip[data-k="when"][data-v="any"].active'), "a search from the Live tab: the airings in the next day and a half " + JSON.stringify(wTitles));
  await page.click("#ld-res .lcard.later >> nth=0");
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Remind me when it starts")');
  ok(await page.$('#menu .menu-item:has-text("Record it")') && await page.$('#menu .menu-item:has-text("Watch Test News now")'),
    "Discover: a later programme opens its menu (Remind me, Record it, Watch the channel now)");
  await page.keyboard.press("Escape");
  await page.waitForSelector("#menu", { state: "hidden" }).catch(() => {});
  await page.goto(BASE + "/#/live");
  await page.waitForSelector("#l-rows .ld-groups .chip");
  await page.click('#l-rows .ld-groups .chip:has-text("Kids")');
  await page.waitForSelector("#ld-res .ld-grid .lcard");
  const kChans = await page.$$eval("#ld-res .ld-grid .lcard .v-title", (h) => h.map((x) => x.textContent.trim()));
  ok(kChans.join("|") === "Kids Fun|Teen Zone" && /Discover: Kids/.test(await page.textContent("#l-disc h1")), "a group chip: its channels, with what's on " + JSON.stringify(kChans));
  // the same filters on the Guide (the owner's pick): See in the Guide keeps the group; Kind and Country chips there
  await page.click("#l-disc .ld-guide");
  await page.waitForSelector(".guide .g-row[data-ch]");
  const gRows = await page.$$eval(".guide .g-row[data-ch] .g-ch", (h) => h.map((x) => x.textContent.replace(/^\d+/, "").trim()));
  ok(/g=Kids/.test(await page.evaluate(() => location.hash)) && gRows.join("|") === "Kids Fun|Teen Zone", "See in the Guide: the same group there " + JSON.stringify(gRows));
  await page.goto(BASE + "/#/live/guide");
  await page.waitForSelector(".guide .g-row[data-ch]");
  await page.click('.g-kinds .chip:has-text("Films")');
  await page.waitForFunction(() => /kind=films/.test(location.hash) && document.querySelectorAll(".guide .g-row[data-ch]").length === 1);
  ok(/Late Movies/.test(await page.textContent(".guide")) && await page.$('.g-kinds .chip.active:has-text("Films")'), "the Guide's Kind chips: only the films channel");
  // Admin → Live TV: the list's guide coverage (how many have programmes, each guide read, the channels with none)
  await page.goto(BASE + "/#/admin");
  await page.waitForSelector("#addons-panel .lt-cover summary", { timeout: 30000 });
  await page.click("#addons-panel .lt-cover summary");
  const covSays = await page.textContent("#addons-panel .lt-cover");
  ok(/Guide coverage: \d+ of \d+ channels have programmes \(\d+%\)/.test(covSays) && /Guides, read /.test(covSays) && /127\.0\.0\.1 /.test(covSays) && !covSays.includes("?"),
    "Admin → Live TV: a list's guide coverage, each guide by its site and file (" + covSays.replace(/\s+/g, " ").slice(0, 200) + ")");
  // The new look's Live TV (step 4, 0.2.220): the rail's Live TV, the channels by group with what's on, a favourite
  // channel (Encore's), and Watch plays the channel in the new look's own player (0.2.257; today's player before)
  {
    const errs = [];
    const onErr = (e) => errs.push(String(e));
    page.on("pageerror", onErr);
    await page.goto(BASE + "/next/#/live?view=list");
    await page.waitForFunction(() => /Test News/.test(document.body?.innerText || "") && /Kids Fun/.test(document.body?.innerText || ""), null, { timeout: 20000 });
    const rail = await page.$$eval("[data-ui=sidebar] nav [data-name]", (els) => els.map((e) => e.dataset.name));
    const pills = await page.$$eval("button", (bs) => bs.map((b) => b.textContent.trim()).filter((t) => /^(All channels|News|Kids|Movies)$/.test(t)));
    ok(rail.includes("live") && pills.join("|") === "All channels|News|Kids|Movies" && !(await page.$("[data-luffy-error-image]")),
      "the new look: Live TV in the rail, the channels with what's on, their groups" + (pills.length === 4 ? "" : ` (${pills.join("|")})`));
    await page.goto(BASE + "/next/#/live?view=list&group=" + encodeURIComponent("genre:Kids"));
    await page.waitForFunction(() => /Kids Fun/.test(document.body?.innerText || "") && !/Late Movies/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    ok(true, "the new look: a group's channels only");
    // (0.2.344, the owner: "Show a live tv tab in the discover menu on android in the new look": Live is Discover's
    // last tab, as today's Watch → Live, and opens Live TV; at a phone's width, where the bar has no room for Live TV)
    {
      const size = page.viewportSize();
      await page.setViewportSize({ width: 412, height: 900 });
      await page.goto(BASE + "/next/#/discover");
      const kindRow = page.locator("[data-ui=pill-tabs][data-name=kind]");
      await kindRow.waitFor({ timeout: 20000 });
      await page.waitForFunction(() => [...document.querySelectorAll("[data-ui=pill-tabs][data-name=kind] [data-ui=pill-tab]")].some((b) => b.textContent.trim() === "Live"), null, { timeout: 15000 }).catch(() => {});
      const kinds = (await kindRow.locator("[data-ui=pill-tab]").allInnerTexts()).map((x) => x.trim());
      ok(kinds.at(-1) === "Live" && kinds.includes("Movies") && kinds.includes("Shows"),
        "the new look's Discover on a phone: Live is its last tab when there's Live TV (" + kinds.join(",") + ")");
      const liveTab = kindRow.locator("[data-ui=pill-tab]", { hasText: /^Live$/ });
      ok(await liveTab.isVisible() && (await liveTab.boundingBox()).x + (await liveTab.boundingBox()).width <= 412,
        "the new look's Discover on a phone: its Live tab is on the screen");
      await liveTab.click();
      await page.waitForFunction(() => /^#\/live/.test(location.hash) && /Test News/.test(document.body?.innerText || ""), null, { timeout: 20000 });
      ok(true, "the new look's Discover: Live opens Live TV's channels (" + (await page.evaluate(() => location.hash)) + ")");
      if (size) await page.setViewportSize(size);
      // (back to the Kids group's channels, where the heart below is)
      await page.goto(BASE + "/next/#/live?view=list&group=" + encodeURIComponent("genre:Kids"));
      await page.waitForFunction(() => /Kids Fun/.test(document.body?.innerText || "") && !/Late Movies/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    }
    const shown = () => page.evaluate(() => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.favourites.length));
    const favs = await shown();
    await page.click('button[aria-label="Add favourite"]', { timeout: 10000 });
    await waitFor(page, (n) => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.favourites.length === n + 1), favs);
    await page.click('button[aria-label="Remove favourite"]', { timeout: 10000 });
    await waitFor(page, (n) => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.favourites.length === n), favs);
    ok(true, "the new look: a channel's heart is Encore's favourite channels (on, then off again)");
    const watchBtn = page.getByRole("button", { name: /^Watch$/ }).last();
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash.startsWith("#/play/") && /lt:\d+:[0-9a-f]{12}/.test(decodeURIComponent(u.hash)), { timeout: 15000 }), watchBtn.click()]);
    await page.waitForFunction(() => { const v = document.querySelector("video"); return !!v && v.currentTime > 1; }, null, { timeout: 45000 });
    ok(true, "the new look: Watch plays the channel in its own player (Encore's HLS from the shared tuner)");
    // (0.2.294) through hls.js (a blob: from Media Source), as today's page plays Live TV: it picks a stalled channel up again
    ok(await page.evaluate(() => (document.querySelector("video")?.src || "").startsWith("blob:")),
      "the new look: a channel plays through hls.js (Media Source), as today's player, so a stall is picked up again");
    await waitFor(page, () => fetch("/api/tv/admin/stats").then((r) => r.json())
      .then((d) => d.online.some((o) => o.players.some((x) => x.video && /^lt:/.test(x.video.id) && x.video.type === "livetv"))));
    ok(!(await page.$("[data-luffy-error-image]")), "the new look: a channel playing sends the heartbeat as today's player does (lt:…, a Live TV channel), no error shown");
    // (0.2.231) Activity lists a Live TV channel watched today, linked to its page
    const actCh = await page.evaluate(async () => {
      const c = (await (await fetch("/api/tv/livetv")).json()).channels[0];
      const beat = (playing) => fetch("/api/tv/playing", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device: "activitytv0002", pos: 0, playing, video: { id: c.id, name: c.name } }) });
      await beat(true);
      await new Promise((r) => setTimeout(r, 1500));
      await beat(true);
      await fetch("/api/tv/playing", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ device: "activitytv0002", stopped: true }) });
      return c;
    });
    await page.goto(BASE + "/next/#/history");
    await page.reload();
    const chTile = page.locator("[data-ui=history-tile]", { hasText: actCh.name }).first();
    await chTile.waitFor({ timeout: 15000 });
    ok(!!(await chTile.locator(`a[href*="${encodeURIComponent("channel:" + actCh.id)}"], a[href*="channel:${actCh.id}"]`).count()),
      "the new look: Activity lists a Live TV channel watched today, linked to its page");
    // (0.2.323) Most watched on YouTube: a channel kept without its name says its id (or ?), as today's, not a blank line
    await page.waitForSelector("[data-ui=encore-top][data-name=channels] li", { timeout: 5000 }).catch(() => {});
    const ytTop = await page.evaluate(() => [...document.querySelectorAll("[data-ui=encore-top][data-name=channels] li")]
      .map((li) => (li.children[1]?.textContent || "").trim()));
    ok(ytTop.every(Boolean), `the new look: Activity's Most watched on YouTube has no blank line (${ytTop.length} rows: ${ytTop.join(", ")})`);
    // Live TV's Discover in the new look (0.2.221): what's on by when and kind; one starting soon sets Remind me, Encore's
    // (the guide read again first: the mock's Weather then always starts within the hour)
    await page.evaluate(() => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.channels[0].id.split(":")[1])
      .then((n) => fetch(`/api/admin/livetv/${n}/check?wait=1`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })));
    await page.goto(BASE + "/next/#/live?view=discover");
    await page.waitForSelector("[data-ui=live-discover-card][data-now]", { timeout: 15000 });
    const kindsShown = await page.locator("[data-name=live-discover-kind]").innerText().catch(() => "");
    ok(/News/.test(kindsShown) && /Kids/.test(kindsShown), "the new look: Live TV's Discover, what's on now by kind" + (/News/.test(kindsShown) ? "" : ` (${kindsShown})`));
    const progs = () => page.evaluate(() => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.filter((i) => i.key.startsWith("prog:")).map((i) => i.key)));
    const progsWere = await progs();
    await page.click('[data-name=live-discover-when] >> text=Starting soon');
    const soon = page.locator("[data-ui=live-discover-card]:not([data-now])").filter({ hasText: "Weather" }).first();
    await soon.waitFor({ timeout: 15000 });
    // (0.2.427, the audit's l3: a later programme's card opens its menu, with Remind me, Record and the channel's heart)
    await soon.locator("a, button, [role=button]").first().click();
    const sheetRemind = page.locator("[data-name=live-programme] [data-ui=live-remind]");
    await sheetRemind.waitFor({ timeout: 10000 });
    const sheetHas = await page.evaluate(() => ["live-remind", "live-record", "live-record-series", "live-favourite"].filter((n) => document.querySelector(`[data-name=live-programme] [data-ui=${n}]`)).join());
    ok(sheetHas === "live-remind,live-record,live-record-series,live-favourite", `(0.2.427) the new look's Discover: a later programme's card opens its menu, Remind me, Record, Record the series and the channel's heart (${sheetHas})`);
    await sheetRemind.click();
    await waitFor(page, (n) => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.filter((i) => i.key.startsWith("prog:")).length === n + 1), progsWere.length);
    await page.waitForFunction(() => /Reminder set/.test(document.querySelector("[data-ui=live-discover-card]:not([data-now])")?.innerText || ""), null, { timeout: 10000 });
    await page.locator("[data-name=live-programme] [data-ui=live-remind][data-active]").click();
    await waitFor(page, (n) => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.filter((i) => i.key.startsWith("prog:")).length === n), progsWere.length);
    await page.keyboard.press("Escape");
    await page.waitForSelector("[data-name=live-programme]", { state: "detached", timeout: 10000 }).catch(() => {});
    ok(true, "the new look: Discover's Starting soon sets Remind me on a programme, and takes it off again");
    // (0.2.269) Record in the new look's Guide, as today's Guide: the programme on now, then stopped (after asking)
    {
      await page.goto(BASE + "/next/#/live?view=guide");
      const recBtn = page.locator("[data-ui=programme-details] [data-ui=live-record]");
      const shownRec = await recBtn.waitFor({ timeout: 15000 }).then(() => true, () => false);
      const recsWere = await page.evaluate(() => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items.map((x) => x.id)));
      if (shownRec) await recBtn.click();
      const started = shownRec && await waitFor(page, (was) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items.find((x) => !was.includes(x.id))?.id || null), recsWere).catch(() => null);
      if (started) {
        await page.locator("[data-ui=programme-details] [data-ui=live-record][data-active]").click();
        // (asked only once something of it is recorded; a planned one goes straight away)
        await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Stop recording", exact: true }).click({ timeout: 5000 }).catch(() => {});
      }
      const stopped = started && await waitFor(page, (id) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => !d.items.some((x) => x.id === id)), started).catch(() => false);
      ok(!!(started && stopped), "the new look's Guide: Record the programme on now, and take it off again" + (started && stopped ? "" : " " + JSON.stringify({ shownRec, started, stopped, view: await page.evaluate(() => document.querySelector("[data-ui=live-tv]")?.dataset.view) })));
    }
    // (0.2.270) Record the series in the new look's Guide: every airing by its name on the channel, then stopped
    {
      const recs = () => page.evaluate(() => fetch("/api/tv/livetv/recordings").then((r) => r.json()));
      const was = await recs();
      const seriesBtn = page.locator("[data-ui=programme-details] [data-ui=live-record-series]");
      const shownSeries = await seriesBtn.waitFor({ timeout: 15000 }).then(() => true, () => false);
      if (shownSeries) await seriesBtn.click();
      const sid = shownSeries && await waitFor(page, (ids) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.series.find((x) => !ids.includes(x.id))?.id || null), was.series.map((x) => x.id)).catch(() => null);
      if (sid) {
        await page.locator("[data-ui=programme-details] [data-ui=live-record-series][data-active]").click();
        await page.locator("[role=dialog],[role=alertdialog]").getByRole("button", { name: "Stop the series", exact: true }).click();
      }
      const stoppedSeries = sid && await waitFor(page, (id) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => !d.series.some((x) => x.id === id)), sid).catch(() => false);
      // (what it recorded stays: taken off here, so the recordings further on start from none)
      const left = (await recs()).items.filter((x) => !was.items.some((y) => y.id === x.id)).map((x) => x.id);
      for (const id of left) await page.evaluate((i) => fetch(`/api/tv/livetv/recordings/${i}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ remove: true }) }), id);
      ok(!!(sid && stoppedSeries), "the new look's Guide: Record the series, and stop it again (after asking)" + (sid && stoppedSeries ? "" : " " + JSON.stringify({ shownSeries, sid, stoppedSeries })));
    }
    {   // (0.2.427, the audit's l1) the Guide on a phone: each channel's programmes in a row from what's on now, a tap on
      // one opens its menu (Remind me, Record, Record the series), the channel's name plays it; and (l3) in the wide
      // Guide a hold on a programme opens the programme's menu, on a channel's name the channel's
      const gctx = await browser.newContext({ viewport: { width: 412, height: 900 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
      const gp = await gctx.newPage();
      const gErrs = []; gp.on("pageerror", (e) => gErrs.push(String(e)));
      await gp.goto(BASE + "/next/#/live?view=list");
      const pill = await gp.locator("[data-name=live-view] >> text=Guide").first().waitFor({ timeout: 30000 }).then(() => true, () => false);
      await gp.locator("[data-name=live-view] >> text=Guide").first().click({ timeout: 10000 }).catch(() => {});
      const rows = await waitFor(gp, () => document.querySelectorAll("[data-ui=phone-guide] [data-ui=phone-guide-row]").length, null, { timeout: 20000 }).catch(() => 0);
      const onNow = await waitFor(gp, () => document.querySelectorAll("[data-ui=phone-guide-programme][data-airing]").length, null, { timeout: 20000 }).catch(() => 0);
      const later = gp.locator("[data-ui=phone-guide-programme]:not([data-airing])").first();
      const laterName = await later.innerText({ timeout: 10000 }).catch(() => "");
      ok(pill && rows > 0 && onNow > 0 && !!laterName, `(0.2.427) the new look on a phone: Live TV has a Guide, each channel's programmes in a row from what's on now (${pill}, ${rows} rows, ${onNow} on now, later: ${laterName.replace(/\s+/g, " ")})`);
      const reminders = () => gp.evaluate(() => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.filter((i) => i.key.startsWith("prog:")).length));
      const had = await reminders();
      await later.click({ timeout: 10000 }).catch(() => {});
      const menu = await waitFor(gp, () => { const m = document.querySelector("[data-name=live-programme]");
        return m && ["live-remind", "live-record", "live-record-series", "live-favourite"].filter((n) => m.querySelector(`[data-ui=${n}]`)).join(); }, null, { timeout: 10000 }).catch(() => "");
      await gp.locator("[data-name=live-programme] [data-ui=live-remind]").click({ timeout: 10000 }).catch(() => {});
      const set = await waitFor(gp, (n) => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.filter((i) => i.key.startsWith("prog:")).length === n + 1), had, { timeout: 10000 }).catch(() => false);
      const belled = await waitFor(gp, () => document.querySelectorAll("[data-ui=phone-guide-programme][data-reminded]").length, null, { timeout: 10000 }).catch(() => 0);
      await gp.locator("[data-name=live-programme] [data-ui=live-remind][data-active]").click({ timeout: 10000 }).catch(() => {});
      const unset = await waitFor(gp, (n) => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.filter((i) => i.key.startsWith("prog:")).length === n), had, { timeout: 10000 }).catch(() => false);
      await gp.keyboard.press("Escape");
      await gp.waitForSelector("[data-name=live-programme]", { state: "detached", timeout: 10000 }).catch(() => {});
      ok(menu === "live-remind,live-record,live-record-series,live-favourite" && !!set && belled > 0 && !!unset,
        `(0.2.427) the new look's phone Guide: a tap on a later programme opens its menu, and Remind me there sets a reminder (a bell on it) and takes it off (${menu}, ${!!set}, ${belled}, ${!!unset})`);
      await gp.locator("[data-ui=phone-guide-programme][data-airing]").first().click({ timeout: 10000 }).catch(() => {});
      const nowMenu = await waitFor(gp, () => { const m = document.querySelector("[data-name=live-programme]");
        return m && ["live-watch", "live-record"].filter((n) => m.querySelector(`[data-ui=${n}]`)).join(); }, null, { timeout: 10000 }).catch(() => "");
      ok(nowMenu === "live-watch,live-record" && !gErrs.length, `(0.2.427) the new look's phone Guide: one on now offers Watch and Record (${nowMenu}, ${gErrs.join(" | ")})`);
      await gctx.close();
      await page.goto(BASE + "/next/#/live?view=guide");
      const cell = page.locator("[data-ui=guide] [data-row][data-at]").first();
      await cell.waitFor({ timeout: 20000 }).catch(() => {});
      await cell.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 }).catch(() => {});
      const held = await page.waitForSelector("[data-name=live-programme] [data-ui=programme-details]", { timeout: 10000 }).then(() => true, () => false);
      const noChannelMenu = !(await page.locator("[data-ui=item-menu]").count());
      await page.keyboard.press("Escape");
      await page.waitForSelector("[data-name=live-programme]", { state: "detached", timeout: 10000 }).catch(() => {});
      ok(held && noChannelMenu, `(0.2.427) the new look's Guide: a hold (right-click) on a programme opens the programme's menu (${held}, ${noChannelMenu})`);
    }
    {   // (0.2.428, the audit's l2) Recordings on the Live page: what's recording and planned (Stop, Cancel), a mark in the
      // Guide on a programme being recorded, and a recording's page has Watch that channel now and All recordings
      const recs = () => page.evaluate(() => fetch("/api/tv/livetv/recordings").then((r) => r.json()));
      const before = (await recs()).items.map((x) => x.id);
      // (a fresh page: the one before may still hold the recordings list of the checks above, whose leftovers were taken
      // off behind its back, and Record on a programme it thinks is recorded takes it off instead: GitHub's run, 0.2.430)
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/live?view=guide");
      await page.locator("[data-ui=guide] [data-ui=guide-cell][data-airing]").first().waitFor({ timeout: 20000 }).catch(() => {});
      // (through each programme's own menu: the one on now on the first channel, and one later on it)
      const hold = (later) => page.evaluate((later) => {
        const cells = [...document.querySelectorAll("[data-ui=guide] [data-ui=guide-cell][data-row='0']")];
        const c = later ? cells.find((x) => !x.hasAttribute("data-airing") && +x.dataset.at > Date.now()) : cells.find((x) => x.hasAttribute("data-airing"));
        if (c) c.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 }));
        return !!c;
      }, later);
      const record = async (later) => {
        const found = await hold(later);
        await page.locator("[data-name=live-programme] [data-ui=live-record]").click({ timeout: 10000 }).catch(() => {});
        const on = await page.waitForSelector("[data-name=live-programme] [data-ui=live-record][data-active]", { timeout: 15000 }).then(() => true, () => false);
        await page.keyboard.press("Escape");
        await page.waitForSelector("[data-name=live-programme]", { state: "detached", timeout: 10000 }).catch(() => {});
        return found && on;
      };
      const nowOn = await record(false);
      // (the later one asked of Encore itself: near midnight today's Guide has nothing later to hold)
      const laterOn = await page.evaluate(async () => {
        const ch = (await (await fetch("/api/tv/livetv")).json()).channels[0].id, now = Date.now() / 1000;
        const g = await (await fetch("/api/tv/livetv/guide", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ start: now, hours: 12, ids: [ch] }) })).json();
        const p = (g.programmes?.[ch] || []).find((x) => x.start > now + 600);   // (well ahead: it starts recording 2 minutes before)
        return !!p && (await fetch("/api/tv/livetv/record", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ channel: ch, start: p.start }) })).ok;
      });
      const marks = await waitFor(page, () => document.querySelectorAll("[data-ui=guide-cell][data-recording]").length, null, { timeout: 15000 }).catch(() => 0);
      ok(nowOn && laterOn && marks >= 1, `(0.2.428) the new look's Guide: a programme being recorded, or planned, has a mark (${nowOn}, ${laterOn}, ${marks})`);
      await waitFor(page, (b) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items.some((x) => !b.includes(x.id) && x.state === "recording" && x.secs > 0)), before, { timeout: 45000 }).catch(() => {});
      await page.locator("[data-name=live-view] >> text=Recordings").first().click({ timeout: 10000 }).catch(() => {});
      const rows = () => page.evaluate(() => [...document.querySelectorAll("[data-ui=live-recordings] [data-ui=live-recording]")].map((r) => `${r.closest("[data-ui=live-recordings-part]")?.dataset.name}:${r.dataset.kind}:${[...r.querySelectorAll("button[data-name]")].map((b) => b.dataset.name).join("+")}`).join(" "));
      const listed = await waitFor(page, () => { const n = document.querySelectorAll("[data-ui=live-recordings] [data-name=going] [data-ui=live-recording]").length; return n >= 2 && n; }, null, { timeout: 15000 }).catch(() => 0);
      const said = await rows();
      ok(listed >= 2 && /going:recording:open\+cancel/.test(said) && /going:planned:cancel/.test(said), `(0.2.428) the new look's Live TV: Recordings lists what's recording (it opens, Stop) and what's planned (Cancel) (${said})`);
      await page.locator("[data-ui=live-recording][data-kind=planned] [data-name=cancel]").first().click({ timeout: 10000 }).catch(() => {});
      const cancelled = await page.waitForSelector("[data-ui=live-recording][data-kind=planned]", { state: "detached", timeout: 15000 }).then(() => true, () => false);
      await page.locator("[data-ui=live-recording][data-kind=recording] [data-name=open]").first().click({ timeout: 10000 }).catch(() => {});
      const acts = await waitFor(page, () => { const a = document.querySelector("[data-ui=recording-actions]"); return a && ["watch-channel", "recordings", "keep", "delete"].filter((n) => a.querySelector(`[data-name=${n}]`)).join(); }, null, { timeout: 20000 }).catch(() => "");
      await page.locator("[data-ui=recording-actions] [data-name=watch-channel]").click({ timeout: 10000 }).catch(() => {});
      const onChannel = await page.waitForFunction(() => /#\/play\/channel(:|%3A)lt/.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false);
      const chPlays = onChannel && await page.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => !v.paused && v.currentTime > 0.5), null, { timeout: 40000 }).then(() => true, () => false);
      const recPage = await page.evaluate((b) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items.find((x) => !b.includes(x.id) && x.state === "recording")?.id), before);
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/item/recording:" + recPage);
      await page.locator("[data-ui=recording-actions] [data-name=recordings]").click({ timeout: 20000 }).catch(() => {});
      const backOnList = await page.waitForFunction(() => /#\/live\?.*view=recordings/.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false)
        && await page.locator("[data-ui=live-tv][data-view=recordings] [data-ui=live-recording][data-kind=recording]").last().waitFor({ timeout: 15000 }).then(() => true, () => false);
      ok(cancelled && acts === "watch-channel,recordings,keep,delete" && onChannel && chPlays && backOnList,
        `(0.2.428) the new look: Cancel takes a planned recording off, and a recording's page has Watch that channel now (it plays) and All recordings (${cancelled}, ${acts}, ${onChannel}, ${chPlays}, ${backOnList})`);
      await page.locator("[data-ui=live-tv][data-view=recordings] [data-ui=live-recording][data-kind=recording] [data-name=cancel]").last().click({ timeout: 10000 }).catch(() => {});
      const stopped = await waitFor(page, (b) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => !d.items.some((x) => !b.includes(x.id))), before, { timeout: 15000 }).catch(() => false);
      const none = stopped && (before.length || await page.waitForSelector("[data-ui=live-recordings] [data-name=none]", { timeout: 10000 }).then(() => true, () => false));
      ok(!!stopped && !!none, `(0.2.428) the new look's Recordings: Stop ends a recording and takes it off; with none, the page says how to record (${!!stopped}, ${!!none})`);
      for (const x of (await recs()).items.filter((x) => !before.includes(x.id))) await page.evaluate((i) => fetch(`/api/tv/livetv/recordings/${i}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ remove: true }) }), x.id);
      await page.evaluate(() => { for (const v of document.querySelectorAll("video")) v.pause(); });
    }
    {   // (0.2.429, the audit's l3) Discover's search (programmes at any time, and channels by name), Country and Language,
      // Show more past the first 120, See in the Guide from a programme's menu, and the Guide's Kind chips
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/live?view=discover");
      await page.waitForSelector("[data-ui=live-discover-card][data-now]", { timeout: 20000 }).catch(() => {});
      const box = page.locator("[data-ui=live-discover-search] input");
      await box.fill("weather", { timeout: 10000 }).catch(() => {});
      const foundProg = await waitFor(page, () => { const c = [...document.querySelectorAll("[data-ui=live-discover-card]")];
        return c.length > 0 && c.every((x) => /weather/i.test(x.innerText)) && c.length; }, null, { timeout: 15000 }).catch(() => 0);
      const whenGone = !(await page.locator("[data-name=live-discover-when]").count());
      ok(foundProg >= 1 && whenGone, `(0.2.429) the new look's Discover: typed words find programmes at any time, and the When pills step aside (${foundProg}, ${whenGone})`);
      // See in the Guide, from a found programme's menu
      await page.locator("[data-ui=live-discover-card]:not([data-now])").first().locator("a, button, [role=button]").first().click({ timeout: 10000 }).catch(() => {});
      const see = page.locator("[data-name=live-programme] [data-ui=live-see-guide]");
      const offered = await see.waitFor({ timeout: 10000 }).then(() => true, () => false);
      await see.click({ timeout: 10000 }).catch(() => {});
      const inGuide = await page.waitForFunction(() => /view=guide/.test(location.hash) && !!document.querySelector("[data-ui=live-tv][data-view=guide] [data-ui=guide-cell]")
        && !document.querySelector("[data-name=live-programme]"), null, { timeout: 20000 }).then(() => true, () => false);
      const onIt = inGuide && await waitFor(page, () => [...document.querySelectorAll("[data-ui=guide] [data-ui=guide-cell][data-row='0']")].some((c) => /weather/i.test(c.innerText)), null, { timeout: 15000 }).catch(() => false);
      ok(offered && inGuide && !!onIt, `(0.2.429) the new look's Discover: a programme's menu has See in the Guide, and it opens the Guide on that programme (${offered}, ${inGuide}, ${!!onIt})`);
      // the Guide's Kind chips: only the channels showing that kind now
      const rowsNow = () => page.evaluate(() => [...document.querySelectorAll("[data-ui=guide] [data-ui=guide-channel]")].map((c) => c.innerText.replace(/\s+/g, " ").trim()).join("|"));
      const kindPills = await page.locator("[data-name=live-guide-kind]").innerText({ timeout: 15000 }).catch(() => "");
      const allRows = await rowsNow();
      await page.locator("[data-name=live-guide-kind] >> text=Kids").first().click({ timeout: 10000 }).catch(() => {});
      const kidsRows = await waitFor(page, () => { const r = [...document.querySelectorAll("[data-ui=guide] [data-ui=guide-channel]")].map((c) => c.innerText.replace(/\s+/g, " ").trim());
        return r.length > 0 && r.every((x) => /Kids Fun|Teen Zone/.test(x)) && r.join("|"); }, null, { timeout: 15000 }).catch(() => "");
      await page.locator("[data-name=live-guide-kind] >> text=Everything").first().click({ timeout: 10000 }).catch(() => {});
      const backRows = await waitFor(page, (n) => document.querySelectorAll("[data-ui=guide] [data-ui=guide-channel]").length === n, allRows.split("|").length, { timeout: 15000 }).catch(() => false);
      ok(/Kids/.test(kindPills) && /News/.test(allRows) && !!kidsRows && !!backRows, `(0.2.429) the new look's Guide: Kind chips, and Kids leaves only the channels showing that now (${kindPills.replace(/\s+/g, " ")}; ${allRows}; ${kidsRows}; ${!!backRows})`);
      // a channel by its name; Country, Language and Show more with a bigger guide than the test's (the answers padded)
      const asked = [];
      const pad = async (route) => {
        const u = new URL(route.request().url());
        if (u.searchParams.get("show") === "channels") return route.continue().catch(() => {});
        asked.push(u.search);
        try {   // (a request the page has dropped by then can't be answered: nothing to do)
          const r = await route.fetch(), d = await r.json();
          d.facets.countries = [{ id: "us", name: "US", n: 7 }, { id: "it", name: "IT", n: 4 }];
          d.facets.languages = [{ id: "en", name: "English", n: 7 }, { id: "it", name: "Italian", n: 4 }];
          if (d.items.length) d.total = 500;
          await route.fulfill({ response: r, json: d });
        } catch { /* dropped */ }
      };
      await page.route("**/api/tv/livetv/discover?*", pad);
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/live?view=discover");
      await page.waitForSelector("[data-ui=live-discover-card][data-now]", { timeout: 20000 }).catch(() => {});
      const facets = await waitFor(page, () => ["country", "lang"].filter((n) => document.querySelector(`[data-ui=live-discover-filter][data-name=${n}]`)).join(), null, { timeout: 10000 }).catch(() => "");
      const count = await page.locator("[data-ui=live-discover-count]").innerText({ timeout: 10000 }).catch(() => "");
      await page.locator("[data-ui=live-discover-more]").click({ timeout: 10000 }).catch(() => {});
      for (let i = 0; i < 50 && !asked.some((s) => /offset=[1-9]/.test(s)); i++) await sleep(200);
      const more = asked.find((s) => /offset=[1-9]/.test(s)) || "";
      ok(/ of 500/.test(count) && /offset=[1-9]/.test(more), `(0.2.429) the new look's Discover: past the first 120 it says how many of how many, and Show more asks for the next ones (${count}; ${more})`);
      await page.click("[data-ui=live-discover-filter][data-name=country] button", { timeout: 10000 }).catch(() => {});
      await page.click('[role=option]:has-text("IT (4)")', { timeout: 10000 }).catch(() => {});
      for (let i = 0; i < 50 && !asked.some((s) => /country=it/.test(s)); i++) await sleep(200);
      await page.click("[data-ui=live-discover-filter][data-name=lang] button", { timeout: 10000 }).catch(() => {});
      await page.click('[role=option]:has-text("Italian (4)")', { timeout: 10000 }).catch(() => {});
      for (let i = 0; i < 50 && !asked.some((s) => /country=it/.test(s) && /lang=it/.test(s)); i++) await sleep(200);
      const both = asked.find((s) => /country=it/.test(s) && /lang=it/.test(s)) || "";
      ok(facets === "country,lang" && !!both, `(0.2.429) the new look's Discover: Country and Language, each with how many it would find, narrow what's asked (${facets}; ${both})`);
      await page.unroute("**/api/tv/livetv/discover?*", pad);
      await page.goto("about:blank");
      await page.goto(BASE + "/next/#/live?view=discover");
      await page.waitForSelector("[data-ui=live-discover-card][data-now]", { timeout: 20000 }).catch(() => {});
      await page.locator("[data-ui=live-discover-search] input").fill("teen", { timeout: 10000 }).catch(() => {});
      const chan = page.locator("[data-ui=live-discover-channels] [data-name=channel]").filter({ hasText: "Teen Zone" });
      const named = await chan.first().waitFor({ timeout: 15000 }).then(() => true, () => false);
      await chan.first().click({ timeout: 10000 }).catch(() => {});
      const plays = await page.waitForFunction(() => /#\/play\/channel(:|%3A)lt/.test(location.hash), null, { timeout: 15000 }).then(() => true, () => false);
      ok(named && plays, `(0.2.429) the new look's Discover: a channel found by its name plays from there (${named}, ${plays})`);
      await page.evaluate(() => { for (const v of document.querySelectorAll("video")) v.pause(); });
    }
    {   // (0.2.430, the audit's l3) a channel playing in a browser: CH+ and CH− follow every channel by number, or your
      // favourites when you're on one of two or more, wherever it was opened from; its Channels panel has what's next,
      // Favourite, Guide, the last channel by name, and More in its group / Favourites / All channels
      const d = await page.evaluate(() => fetch("/api/tv/livetv").then((r) => r.json()));
      const id = (name) => d.channels.find((c) => c.name === name)?.id;
      const fav = (name, on) => page.evaluate(([i, on]) => fetch("/api/tv/livetv/fav", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: i, on }) }).then((r) => r.ok), [id(name), on]);
      const open = async (name) => {
        await page.goto("about:blank");
        await page.goto(BASE + "/next/#/play/" + encodeURIComponent("channel:" + id(name)));
        return page.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => !v.paused && v.currentTime > 0.5), null, { timeout: 45000 }).then(() => true, () => false);
      };
      const on = (name) => page.waitForFunction((want) => decodeURIComponent(location.hash).includes("channel:" + want), id(name), { timeout: 15000 }).then(() => true, () => false);
      for (const f of d.favourites) await page.evaluate((i) => fetch("/api/tv/livetv/fav", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: i, on: false }) }), f);
      const played = await open("Kids Fun");
      await page.keyboard.press("PageUp");
      const byNumber = await on("Teen Zone");
      await page.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => !v.paused && v.currentTime > 0.5), null, { timeout: 45000 }).catch(() => {});
      await page.keyboard.press("PageDown");
      const backDown = await on("Kids Fun");
      ok(played && byNumber && backDown, `(0.2.430) the new look: a channel opened by its address changes with CH+ and CH−, through every channel by number (${played}, ${byNumber}, ${backDown})`);
      await fav("Test News", true); await fav("Late Movies", true);
      const played2 = await open("Test News");
      await page.keyboard.press("PageUp");
      const toFav = await on("Late Movies");
      await page.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => !v.paused && v.currentTime > 0.5), null, { timeout: 45000 }).catch(() => {});
      await page.keyboard.press("PageUp");
      const round = await on("Test News");
      ok(played2 && toFav && round, `(0.2.430) the new look: on a favourite channel, with two or more, CH+ goes through your favourites (${played2}, ${toFav}, ${round})`);
      const panel = async () => {
        // (pressed in the page: the controls slide in and out under a mouse, which a test's click waits on)
        await page.waitForSelector("[data-ui=player-button][data-name=channels]", { state: "attached", timeout: 10000 }).catch(() => {});
        await page.evaluate(() => document.querySelector("[data-ui=player-button][data-name=channels]")?.click());
        return page.waitForSelector("[data-ui=player-channel-extras]", { timeout: 10000 }).then(() => true, () => false);
      };
      const opened = await panel();
      const said = await page.evaluate(() => {
        const e = document.querySelector("[data-ui=player-channel-extras]"), x = e?.closest("[role=dialog]");
        return { next: e?.querySelector("[data-name=next]")?.innerText || "", fav: !!e?.querySelector("[data-name=favourite][data-active]"), guide: !!e?.querySelector("[data-name=guide]"),
          last: x?.querySelector("[data-ui=previous-channel]")?.innerText || "", pills: (e?.querySelector("[data-name=player-channels-show]")?.innerText || "").replace(/\s+/g, " ") };
      }).catch(() => ({}));
      const rows = (re) => waitFor(page, (s) => { const t = document.querySelector("[data-ui=player-channel-extras]")?.closest("[role=dialog]")?.innerText || ""; return new RegExp(s).test(t) && t.replace(/\s+/g, " "); }, re, { timeout: 10000 }).catch(() => "");
      const inGroup = await rows("Broken Channel");
      await page.locator("[data-name=player-channels-show] >> text=All channels").first().click({ timeout: 10000 }).catch(() => {});
      const inAll = await rows("Kids Fun");
      ok(opened && /^Next: /.test(said.next) && said.fav && said.guide && /Late Movies/.test(said.last) && /More in News/.test(said.pills) && /Favourites/.test(said.pills)
        && !!inGroup && !/Kids Fun/.test(inGroup) && !!inAll,
        `(0.2.430) the new look: a playing channel's panel has what's next, Favourite, Guide, the last channel by name, and More in its group, Favourites or All channels (${opened}, ${JSON.stringify(said)}; ${!!inGroup}, ${!!inAll})`);
      await page.locator("[data-ui=player-channel-extras] [data-name=favourite]").click({ timeout: 10000 }).catch(() => {});
      const unfav = await waitFor(page, (i) => fetch("/api/tv/livetv").then((r) => r.json()).then((x) => !x.favourites.includes(i)), id("Test News"), { timeout: 10000 }).catch(() => false);
      await page.locator("[role=dialog] [data-ui=previous-channel]").click({ timeout: 10000 }).catch(() => {});
      const lastOne = await on("Late Movies");
      await page.waitForFunction(() => [...document.querySelectorAll("video")].some((v) => !v.paused && v.currentTime > 0.5), null, { timeout: 45000 }).catch(() => {});
      const again = await panel();
      await page.locator("[data-ui=player-channel-extras] [data-name=guide]").click({ timeout: 10000 }).catch(() => {});
      const guideOpen = await page.waitForFunction(() => /^#\/live/.test(location.hash) && !!document.querySelector("[data-ui=live-tv][data-view=guide]"), null, { timeout: 15000 }).then(() => true, () => false);
      ok(!!unfav && lastOne && again && guideOpen, `(0.2.430) the new look: the panel's Favourite takes the channel off your favourites, the last channel's button goes back to it, and Guide opens the Guide (${!!unfav}, ${lastOne}, ${again}, ${guideOpen})`);
      await fav("Late Movies", false); await fav("Test News", false);
      for (const f of d.favourites) await page.evaluate((i) => fetch("/api/tv/livetv/fav", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: i, on: true }) }), f);
      await page.evaluate(() => { for (const v of document.querySelectorAll("video")) v.pause(); });
    }
    await page.goto(BASE + "/#/");
    page.off("pageerror", onErr);
    ok(!errs.length, "the new look's Live TV: nothing went wrong on its pages" + (errs.length ? `: ${errs[0]}` : ""));
  }
  await page.goto(BASE + "/#/live/guide");
  await page.waitForSelector(".guide .g-prog");
  // Remind me (right-click, long-press or hold OK on a later programme): set and marked; at its start an open page shows a
  // note with Watch now (the phone app notifies: Alerts.kt)
  ok(/hold OK on a later programme|right-click a later one|long-press a later one/.test(await page.textContent(".g-tip")), "the Guide says how to be reminded");
  ok(/to record it/.test(await page.textContent(".g-tip")), "the Guide says how to record");
  await page.click(".guide .g-prog[data-later] >> nth=0", { button: "right" });
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Remind me when it starts")');
  await page.click('#menu .menu-item:has-text("Remind me when it starts")');
  await page.waitForSelector(".guide .g-prog.rem[data-start] b svg");
  const remSet = await page.evaluate(() => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.find((x) => x.key.startsWith("prog:"))));
  ok(remSet && remSet.title && /^lt:/.test(remSet.channel) && /You'll be told when/.test(await page.textContent("#toast")), "the Guide: Remind me on a later programme, marked with a bell (" + remSet?.title + ")");
  {   // (N39, the owner 2026-12-12: yes, 0.2.258) the new look's Calendar has it too, at its start, opening its channel
    const progId = "programme:" + remSet.key.slice("prog:".length);
    const calP = await page.evaluate(() => { const d = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);
      return fetch(`/api/tv/addon/calendar?from=${d(-1)}&to=${d(2)}`).then((r) => r.json()); });
    const pe = (calP.episodes || []).find((e) => e.id === progId);
    ok(pe && pe.kind === "programme" && pe.title === remSet.title && pe.show === remSet.channel && pe.show_name === remSet.name
      && Math.abs(Date.parse(pe.released) / 1000 - remSet.at) < 2, "the Calendar: a Live TV programme you're reminded of, at its start, as its channel's (" + JSON.stringify(pe) + ")");
  }
  await page.evaluate((r) => {   // (as if it has just started)
    window.__rf = window.fetch;
    window.fetch = (u, o) => (/\/api\/tv\/reminders$/.test(String(u)) && !o?.method
      ? Promise.resolve(new Response(JSON.stringify({ now: Date.now() / 1000, items: [{ ...r, at: Date.now() / 1000 - 5 }] }), { headers: { "Content-Type": "application/json" } }))
      : window.__rf(u, o));
    return LiveRemind.start();
  }, remSet);
  await page.waitForSelector("#toast:not([hidden]) .toast-act");
  ok(new RegExp(`${remSet.title} is starting on`).test(await page.textContent("#toast")) && (await page.textContent("#toast .toast-act")) === "Watch now",
    "at its start: a note with Watch now");
  await page.evaluate(() => { window.fetch = window.__rf; });
  await page.click("#toast .toast-act");
  await page.waitForFunction((c) => location.hash === `#/play/${encodeURIComponent(c)}`, remSet.channel);
  ok(true, "Watch now plays its channel");
  await page.evaluate((r) => fetch("/api/tv/reminders", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: "programme", channel: r.channel, start: +r.key.split(":").at(-1), remove: true }) }), remSet);
  await page.goto(BASE + "/#/live/guide");
  await page.waitForSelector(".guide .g-prog");
  await page.click(".guide .g-row:not(.g-head) a.g-ch >> nth=0");
  await page.waitForFunction(() => /Test News/.test(document.querySelector("#w-info .w-title")?.textContent || "") && /Morning News/.test(document.querySelector("#w-info").textContent), null, { timeout: 40000 });
  await page.waitForFunction(() => { const v = [...document.querySelectorAll("video")].find((x) => x.currentTime > 0); return v && v.currentTime > 1.5 && !v.paused; }, null, { timeout: 40000 });
  ok(true, "a channel plays, through the server's tuner (its page: what's on now and next)");
  await page.click("#l-fav");
  await waitFor(page, () => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.favourites.length === 1));
  ok(true, "Favourite: kept for this profile");
  await page.click("#stage-slot");
  await page.keyboard.press("PageUp");
  await page.waitForFunction(() => /Kids Fun/.test(document.querySelector("#w-info .w-title")?.textContent || ""), null, { timeout: 40000 });
  ok(/^#\/play\/lt/.test(await page.evaluate(() => location.hash)) && await page.$("#l-last"), "Page Up: the next channel (its number's); Last channel offered");
  await page.click("#l-last");
  await page.waitForFunction(() => /Test News/.test(document.querySelector("#w-info .w-title")?.textContent || ""), null, { timeout: 40000 });
  ok(true, "Last channel: back to the one before");
  {   // CH− in the TV app: the channel before, as CH+ is the next (the app's "previous" went back to the start of what's
      // kept: the audit's change 9)
    const lctx = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
    await lctx.addInitScript(FAKE);
    const lt = await lctx.newPage();
    lt.on("pageerror", (e) => problems.push("app, Live: " + e.message));
    // (from Kids Fun, so the one before is Test News: from the first channel CH− goes round to the last, the test list's
    // broken one, which never plays)
    const chs = await page.evaluate(() => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.channels.map((c) => [c.name, c.id])));
    const kidsId = chs.find((c) => c[0] === "Kids Fun")[1], newsId = chs.find((c) => c[0] === "Test News")[1];
    await lt.goto(BASE + "/#/play/" + encodeURIComponent(kidsId));
    await lt.waitForFunction(() => Player.current?.type === "livetv" && window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 40000 });
    const was = await lt.evaluate(() => Player.current.id);
    await lt.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "previous" })));
    await lt.waitForFunction((w) => Player.current?.type === "livetv" && Player.current.id !== w, was, { timeout: 40000 }).catch(() => {});
    const now = await lt.evaluate(() => ({ id: Player.current?.id, seeks: window.__fake.log.filter((l) => l[0] === "seek").length, hash: location.hash }));
    // casting first to a Chromecast: a channel says it can't go there and plays here, as a film does (it was an error page
    // with no way to play it: the audit's change 12)
    await lt.evaluate(() => Player.stop());
    await lt.evaluate(() => { window.__fake.log.length = 0; Cast.start({ id: "chromecast", name: "Test Chromecast", chromecast: true }, {}); location.hash = "#/live/discover?show=channels&group=News"; });
    await lt.waitForSelector("#ld-res .lcard");
    await lt.click("#ld-res .lcard");
    const ccSays = await lt.waitForFunction(() => /A Chromecast can't play Live TV/.test(document.querySelector("#toast")?.textContent || "")
      && Player.current?.type === "livetv" && window.__fake.log.some((l) => l[0] === "play") && document.querySelector("#toast").textContent, null, { timeout: 40000 })
      .then((h) => h.jsonValue()).catch(() => "");
    await lt.evaluate(() => { try { Cast.end(); } catch { /* fine */ } Player.stop(); });
    await lctx.close();
    ok(was === kidsId && now.id === newsId && now.seeks === 0 && /^#\/play\/lt/.test(now.hash), `CH− in the app: the channel before (${was} → ${now.id}), not back to the start`);
    ok(/playing it here/.test(ccSays), `a channel while casting to a Chromecast plays here, and says why ("${ccSays}")`);
  }
  {   // a channel picked while one plays takes its place in Back's history, as CH+ does (they piled up: the audit's change 10)
    const other = await page.evaluate(() => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.channels.find((c) => c.id !== Player.current?.id)?.id));
    const before = await page.evaluate((o) => {
      document.querySelector("#w-info").insertAdjacentHTML("beforeend", `<a id="t-other-ch" class="vcard lcard" href="#/play/${encodeURIComponent(o)}">another</a>`);
      return { n: history.length, hash: location.hash };
    }, other);
    await page.click("#t-other-ch");
    await page.waitForFunction((o) => Player.current?.id === o, other, { timeout: 40000 }).catch(() => {});
    const after = await page.evaluate(() => ({ n: history.length, hash: location.hash, id: Player.current?.id }));
    ok(after.id === other && after.hash !== before.hash && after.n === before.n, `a channel picked while one plays takes its place in the history (${before.n} → ${after.n} steps)`);
  }
  {   // a channel on a computer with Desk mode off, and in theater: no empty 380 px column beside the video (the audit's
      // change 24)
    const cols = () => page.evaluate(() => getComputedStyle(document.querySelector(".watch.alone")).gridTemplateColumns.split(" ").length);
    const wasDesk = await page.evaluate(() => document.body.classList.contains("desk"));
    await page.evaluate(() => document.body.classList.remove("desk"));
    const plain = await cols();
    await page.evaluate(() => document.body.classList.add("theater"));
    const theater = await cols();
    await page.evaluate((d) => { document.body.classList.remove("theater"); document.body.classList.toggle("desk", d); }, wasDesk);
    ok(plain === 1 && theater === 1, `a channel's page is one column without Desk mode (${plain}) and in theater (${theater})`);
  }
  {   // the Guide on a TV: the remote lands on what's on now, not on the Watch tabs' Movies chip three presses away; after
      // Later →, on Later → again (the audit's change 11)
    const gctx = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
    await gctx.addInitScript(FAKE);
    await gctx.addInitScript(() => { window.__isTV = true; window.EncoreTVAndroid.isTV = () => true; });
    const gp = await gctx.newPage();
    gp.on("pageerror", (e) => problems.push("TV, Guide: " + e.message));
    await gp.goto(BASE + "/#/live/guide");
    await gp.waitForSelector(".guide .g-prog");
    await gp.evaluate(() => { if (document.querySelector("#who")) { document.querySelector("#who").remove(); SpatialNav.settle(); } });   // (Who's watching?, if it asked)
    const focused = () => gp.evaluate(() => { const a = document.activeElement, cs = a && getComputedStyle(a);
      const probe = document.createElement("i"); probe.style.color = "var(--accent)"; document.body.append(probe); const accent = getComputedStyle(probe).color; probe.remove();
      return { prog: !!a?.matches(".guide .g-prog"), chip: !!a?.matches(".chip"), text: (a?.textContent || a?.tagName || "").trim().slice(0, 40),
        ring: cs ? `${cs.outlineWidth} ${cs.outlineColor === accent ? "accent" : cs.outlineColor}` : "" }; });
    await gp.waitForFunction(() => document.activeElement?.closest?.("#view"), null, { timeout: 8000 }).catch(() => {});
    const first = await focused();
    await gp.evaluate(() => [...document.querySelectorAll("#l-guide .actions a")].find((a) => /Later/.test(a.textContent)).click());
    await gp.waitForFunction(() => /start=/.test(location.hash) && document.querySelector(".guide .g-prog") && document.activeElement?.closest?.("#view"), null, { timeout: 30000 }).catch(() => {});
    const later = await focused();
    await gctx.close();
    ok(first.prog && !first.chip && /Later/.test(later.text), `the Guide on a TV lands on a programme (${first.text}); after Later →, on Later → (${later.text})`);
    ok(/ accent$/.test(first.ring) && parseFloat(first.ring) >= 2.5, `the Guide on a TV: the same ring as everywhere else there, 3 px in the accent (${first.ring}: the audit's change 38)`);
  }
  // Record it (§I item 10: hold OK, right-click or long-press a programme, one on now too): the shared tuner's pieces kept
  // on the server; Library → Recordings has it (Keep, Delete), and it plays from its start while it records.
  // (The fake guide is laid out from the half hour it's read in: near one, wait past it, then read it again, so the
  // programme on now is still Morning News; a run at 13:30:00 recorded the next one.)
  const edgeMs = 1800000 - (Date.now() % 1800000);
  if (edgeMs < 120000) await new Promise((r) => setTimeout(r, edgeMs + 1000));
  await page.evaluate(() => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.channels[0].id.split(":")[1])
    .then((n) => fetch(`/api/admin/livetv/${n}/check?wait=1`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })));
  await page.goto(BASE + "/#/live/guide");
  await page.waitForSelector(".guide .g-prog");
  await page.click('.guide .g-row:has(a.g-ch:has-text("Test News")) .g-prog.on[data-start]', { button: "right" });
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Record it from now")');
  ok(!await page.$('#menu:not([hidden]) .menu-item:has-text("Remind me")'), "the Guide: Record it from now on a programme on now (no Remind me: it's started)");
  await page.click('#menu .menu-item:has-text("Record it from now")');
  await page.waitForSelector(".guide .g-prog.on.recd b svg");
  ok(/Recording Morning News now/.test(await page.textContent("#toast")), "the Guide: it records, and the programme is marked");
  await page.goto(BASE + "/#/library");
  await page.click('.lib-links a[href="#/live/recordings"]');
  await page.waitForSelector("#rec-list .rec-item");
  ok(/Morning News/.test(await page.textContent("#rec-list .rec-item")) && /Test News/.test(await page.textContent("#rec-list .rec-item")),
    "Library → Recordings: the programme, with its channel");
  const recNow = await waitFor(page, () => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items[0]?.url && d.items[0].secs >= 6 && d.items[0]), null, { timeout: 45000 });
  ok(recNow.state === "recording" && /^\/api\/tv\/livetv\/rec\/\d+\/index\.m3u8\?s=/.test(recNow.url), `it records (${recNow.state}, ${recNow.secs} s)`);
  await page.reload();
  await page.waitForSelector('#rec-list .rec-item a[href^="#/play/rec:"]');
  ok(/Recording now/.test(await page.textContent("#rec-list .rec-state")), "Recordings: Recording now, with Watch");
  await page.click('#rec-list .rec-item a[href^="#/play/rec:"]');
  await page.waitForFunction(() => /Morning News/.test(document.querySelector("#w-info .w-title")?.textContent || ""), null, { timeout: 20000 });
  await page.waitForFunction(() => { const v = [...document.querySelectorAll("video")].find((x) => x.currentTime > 0); return v && v.currentTime > 1 && !v.paused; }, null, { timeout: 40000 });
  ok(await page.evaluate(() => Player.current?.type === "recording" && !Player.current.live), "a recording plays while it records, from its start");
  {   // where you stopped in a recording is kept, like a movie's: Continue watching shows it, with its channel (the owner's
      // pick, 2026-11-07; the test's recording is too short to keep a place by playing: past 30 s)
    const rid = await page.evaluate(() => Player.current.id);
    await page.evaluate(() => Player.stop());   // (first: stopping keeps its own place, a few seconds in)
    await sleep(300);
    await page.evaluate((id) => fetch("/api/tv/positions", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ video: { id, title: "Morning News", name: "Test News", duration: 600 }, pos: 120, dur: 600 }) }), rid);
    await page.goto(BASE + "/#/");
    const card = await page.waitForSelector(`a.rcard[href="#/play/${encodeURIComponent(rid)}"]`, { timeout: 20000 }).then((e) => e.textContent()).catch(() => "");
    ok(/Morning News/.test(card) && /Test News/.test(card) && /Recording/.test(card),
      `a recording where you stopped: in Continue watching, with its channel ("${card.trim().replace(/\s+/g, " ")}")`);
    await page.evaluate((id) => fetch(`/api/tv/positions/${encodeURIComponent(id)}`, { method: "DELETE" }), rid);
  }
  {   // the new look's Recordings (0.2.220): a library in Discover; a recording's page has Play, and no heart or watched
      // mark. Since 0.2.257 it plays in the new look's own player, Encore's HLS through hls.js, kept as today's player keeps it
    await page.evaluate(() => Player.stop());
    await page.goto(BASE + "/next/#/discover/view:rec:all");
    await page.waitForFunction(() => /Recordings/.test(document.body?.innerText || "") && /Morning News/.test(document.body?.innerText || ""), null, { timeout: 15000 });
    await page.goto(BASE + "/next/#/item/recording:" + recNow.id);
    const recPlay = page.getByRole("button", { name: /^(Play|Resume)/ }).first();
    await recPlay.waitFor({ timeout: 15000 });
    ok(!(await page.$('button[aria-label="Add favourite"], button[aria-label="Mark watched"]')),
      "the new look: Recordings in Discover; a recording's page has Play, and no heart or watched mark");
    // (0.2.264) a recording's page has Keep (and Delete, after asking), as today's Recordings list
    {
      const keepBtn = page.locator("[data-ui=recording-actions] [data-name=keep]");
      await keepBtn.waitFor({ timeout: 15000 });
      await keepBtn.click();
      const kept = await waitFor(page, (id) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items.some((x) => x.id === id && x.kept === true)), recNow.id);
      await page.locator("[data-ui=recording-actions] [data-name=keep][aria-pressed=true]").click();
      const unkept = await waitFor(page, (id) => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items.some((x) => x.id === id && x.kept === false)), recNow.id);
      ok(kept && unkept && await page.$("[data-ui=recording-actions] [data-name=delete]"), "the new look: a recording's page has Keep (and back) and Delete");
    }
    await Promise.all([page.waitForURL((u) => u.pathname === "/next/" && u.hash.startsWith("#/play/") && decodeURIComponent(u.hash).includes("recording:" + recNow.id), { timeout: 15000 }), recPlay.click()]);
    const recLogs = [];
    const recLog = (m) => recLogs.push(m.type() + ": " + m.text());
    page.on("console", recLog);
    const recSent = [];
    const recReq = (r) => { if (/livetv\/rec|PlaybackInfo|hls/.test(r.url())) recSent.push(r.url().replace(/s=[^&]+/, "s=…")); };
    page.on("request", recReq);
    const recPlays = await page.waitForFunction(() => { const v = document.querySelector("video"); return !!v && v.currentTime > 1; }, null, { timeout: 30000 }).then(() => true, () => false);
    page.off("console", recLog); page.off("request", recReq);
    ok(recPlays, "the new look: a recording plays in its own player (Encore's HLS)" + (recPlays ? "" : " " + JSON.stringify({ v: await page.evaluate(() => { const v = document.querySelector("video");
      return v && { src: v.currentSrc, rs: v.readyState, ns: v.networkState, t: v.currentTime, d: v.duration, err: v.error && v.error.code, paused: v.paused, hls: v.canPlayType("application/vnd.apple.mpegurl") }; }),
      text: (await page.textContent("body")).replace(/\s+/g, " ").slice(0, 300), logs: recLogs.slice(-8), sent: recSent.slice(-10) })));
    await waitFor(page, (id) => fetch("/api/tv/admin/stats").then((r) => r.json())
      .then((d) => d.online.some((o) => o.players.some((x) => x.video && x.video.id === id))), "rec:" + recNow.id);
    ok(true, "the new look: a recording playing sends the heartbeat as today's player does (rec:<id>)");
    ok(!(await page.$("[data-luffy-error-image]")), "the new look: a recording in its own player, with no error shown");
    await page.goto(BASE + "/#/");   // (back to today's page: what follows is its)
    await page.waitForFunction(() => typeof Player !== "undefined", null, { timeout: 15000 });
  }
  await page.evaluate(() => Player.stop());
  await page.goto(BASE + "/#/live/recordings");
  await page.waitForSelector("#rec-list [data-keep]");
  await page.click("#rec-list [data-keep]");
  await page.waitForSelector('#rec-list [data-keep][aria-pressed="true"]');
  ok(await waitFor(page, () => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items[0]?.kept === true && d.items[0].expires === null)),
    "Keep: it won't go by itself");
  await page.click("#rec-list [data-del]");
  ok(/Sure\? Press again/.test(await page.textContent("#rec-list [data-del]")) && (await page.$$("#rec-list .rec-item")).length === 1, "Delete asks for a second press");
  await page.click("#rec-list [data-del]");
  await page.waitForSelector("#rec-list .empty");
  ok(await waitFor(page, () => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.items.length === 0)), "Delete: it's gone (and stops recording)");
  // Record a series (§I item 10): every Weather on Test News, as the Guide has them; Recordings lists the series with its
  // next one (the rest are in its line); Stop the series takes off what it planned
  await page.goto(BASE + "/#/live/guide");
  await page.waitForSelector(".guide .g-prog");
  const wxCell = '.guide .g-row:has(a.g-ch:has-text("Test News")) .g-prog[data-later]';
  await page.click(wxCell, { button: "right" });
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Record every airing")');
  await page.click('#menu .menu-item:has-text("Record every airing")');
  await page.waitForSelector(wxCell + ".recd b svg");
  const serToast = await page.textContent("#toast");
  const serApi = await page.evaluate(() => fetch("/api/tv/livetv/recordings").then((r) => r.json()));
  ok(/Recording every Weather on Test News/.test(serToast) && serApi.series.length === 1 && serApi.items.filter((x) => x.series === serApi.series[0].id).length === 3,
    `the Guide: Record every airing plans each Weather, and marks the one shown ("${serToast}")`);
  await page.click(wxCell, { button: "right" });
  ok(await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Recording every airing: stop the series")').then(() => true, () => false),
    "the Guide: the same menu stops the series");
  await page.keyboard.press("Escape");
  await page.goto(BASE + "/#/live/recordings");
  await page.waitForSelector("#rec-list .rec-series");
  const serText = await page.textContent("#rec-list .rec-series"), serRows = (await page.$$("#rec-list .rec-item:not(.rec-series)")).length;
  const serPlanned = serApi.items.filter((x) => x.series && x.state === "planned").length, serOther = serApi.items.length - serPlanned;
  ok(/Weather/.test(serText) && /Every airing on Test News/.test(serText) && (serPlanned < 2 || serText.includes(`${serPlanned - 1} more planned`))
    && serRows === serOther + (serPlanned ? 1 : 0), `Recordings: the series with its next one, and only that one of its planned in the list (${serRows} rows)`);
  await page.click("#rec-list [data-unseries]");
  await page.waitForFunction(() => !document.querySelector("#rec-list .rec-series"));
  ok(/Not recording every Weather any more/.test(await page.textContent("#toast"))
    && await waitFor(page, () => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => d.series.length === 0 && !d.items.some((x) => x.state === "planned"))),
    "Stop the series: what it planned goes");
  await page.evaluate(() => fetch("/api/tv/livetv/recordings").then((r) => r.json()).then((d) => Promise.all(d.items.map((x) =>   // (one that had started)
    fetch(`/api/tv/livetv/recordings/${x.id}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ remove: true }) })))));
  // Pick its guide… (§I item 17's idea): right-click a channel's name: the guide it has and the closest in the guides
  // read; another name looked for, one picked (read for it at once), listed on Admin → Live TV; back to the one found by itself
  const lateRow = (re) => page.waitForFunction((x) => new RegExp(x).test([...document.querySelectorAll(".guide .g-row")]
    .find((r) => /Late Movies/.test(r.querySelector(".g-ch")?.textContent || ""))?.querySelector(".g-line")?.textContent || ""), re, { timeout: 40000 });
  await page.goto(BASE + "/#/live/guide");
  await page.waitForSelector(".guide .g-prog");
  const pickTip = await page.textContent(".g-tip");   // (in the words of the device: this page isn't on a computer's)
  ok(/(hold OK on|right-click|long-press) its name to pick its guide/.test(pickTip), `the Guide says how to pick a channel's guide ("${pickTip}")`);
  const lateCh = '.guide .g-row:has(a.g-ch:has-text("Late Movies")) a.g-ch';
  await page.click(lateCh, { button: "right" });
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Pick its guide…")');
  ok(await page.$('#menu .menu-item:has-text("Add to favourites")') && await page.$('#menu .menu-item:has-text("Watch Late Movies now")'), "a channel's name: its menu (Watch now, favourites, Pick its guide…)");
  await page.click('#menu .menu-item:has-text("Pick its guide…")');
  await page.waitForSelector("#menu:not([hidden]) .menu-title");
  const pickSays = (await page.textContent("#menu")).replace(/\s+/g, " ");
  ok(/Its guide: Late Movies · 127\.0\.0\.1 guide1\.xml\.gz/.test(pickSays) && /Most like it in the guides read/.test(pickSays) && /its guide now/.test(pickSays),
    "Pick its guide…: the one it has, and the closest in the guides read (" + pickSays.slice(0, 160) + ")");
  page.off("dialog", autoDialog);   // (this prompt's own answer: the one for every other prompt is set aside for it)
  page.once("dialog", (d) => { page.on("dialog", autoDialog); return d.accept("sport"); });
  await page.click('#menu .menu-item:has-text("Look for another name…")');
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("sport.one")');
  ok(/Like “sport” in the guides read/.test(await page.textContent("#menu")), "Look for another name…: the guide channels like it");
  await page.click('#menu .menu-item:has-text("sport.one")');
  await lateRow("The Big Match");
  ok(/its guide is sport\.one now/.test(await page.textContent("#toast")), "one picked: read for it at once, its programmes in the Guide");
  await page.goto(BASE + "/#/admin");
  await page.waitForSelector("#addons-panel .lt-cover summary", { timeout: 30000 });
  await page.click("#addons-panel .lt-cover summary");
  const pickedSays = (await page.textContent("#addons-panel .lt-picks")).replace(/\s+/g, " ");
  ok(/Picked by hand \(1\): Late Movies → sport\.one 127\.0\.0\.1 guide1\.xml\.gz \(\w+\) Undo/.test(pickedSays), "Admin → Live TV: the guides picked by hand, who picked, Undo (" + pickedSays + ")");
  await page.goto(BASE + "/#/live/guide");
  await page.waitForSelector(".guide .g-prog");
  await page.click(lateCh, { button: "right" });
  await page.click('#menu:not([hidden]) .menu-item:has-text("Pick its guide…")');
  await page.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Back to the one found by itself")');
  ok(/Its guide: sport\.one · 127\.0\.0\.1 guide1\.xml\.gz \(picked by hand\)/.test(await page.textContent("#menu")), "Pick its guide… again: picked by hand");
  await page.click('#menu .menu-item:has-text("Back to the one found by itself")');
  await lateRow("Scary Movie");
  ok(true, "Back to the one found by itself: its own programmes again");
  // an every-country list (Free-TV's): the US guide isn't one read at first; the Guide for its channel asks for it, says
  // so, and fills in by itself (found though the guide spells it its own way), the page settled meanwhile
  await page.evaluate((m) => fetch("/api/admin/tv/addons", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: "iptv", name: "World", everyone: true, settings: { source: "m3u", url: `http://127.0.0.1:${m}/iptv/world.m3u` } }) }), MEDIA);
  await waitFor(page, () => fetch("/api/tv/livetv").then((r) => r.json()).then((d) => d.channels.some((c) => /^Buzzr/.test(c.name))));
  await page.goto(BASE + "/#/live/guide?g=US");
  await page.reload();   // (the Live tab keeps its channel list for a minute)
  await page.waitForSelector(".guide .g-row[data-ch]");
  ok(/still being read/.test(await page.textContent(".guide")) && !(await page.$("#view.busy")), "the Guide: a channel whose country's guide isn't read yet says it's being read (the page ready meanwhile)");
  await page.waitForFunction(() => /Family Feud/.test(document.querySelector(".guide")?.textContent || ""), null, { timeout: 40000 });
  ok(!/still being read/.test(await page.textContent(".guide")), "and fills in by itself once it's read (BUZZR.Stream.us2 for Buzzr.us)");
  await page.evaluate(() => fetch("/api/admin/tv/addons").then((r) => r.json()).then((d) => Promise.all(d.addons.map((x) => fetch(`/api/admin/tv/addons/${x.id}`, { method: "DELETE" })))));
  await page.goto(BASE + "/#/");

  // --- Profiles & server → Server settings (they used to be .env lines): a country for Discover, a Test, the keys never shown
  await music.goto(MUSIC + "/#/admin");
  await music.waitForSelector("#set-tmdb");
  ok(await music.isChecked('#set-features [data-feature="tv_addons"]') && await music.isChecked('#set-features [data-feature="tv_anime"]')
    && /ends in|Set/.test(await music.getAttribute('#set-tmdb input[name="tmdb_key"]', "placeholder")) && !(await music.content()).includes("testkey"),
    "Server settings: the features that are on, and the TMDB key as set (not shown)");
  ok(await music.inputValue('#set-trakt input[name="trakt_redirect_url"]') === "http://localhost/",
    "Server settings: Trakt's Redirect URI filled in with http://localhost/ (all a Development app on Trakt takes)");
  await music.fill('#set-tmdb input[name="tmdb_region"]', "gb");
  await music.click("#set-tmdb button.accent");
  await waitFor(music, () => fetch("/api/admin/settings").then((r) => r.json()).then((d) => d.settings.tmdb_region === "GB"));
  await music.waitForFunction(() => document.querySelector('#set-tmdb input[name="tmdb_region"]')?.value === "GB");   // (redrawn after the save)
  await music.click('#set-tmdb [data-test="tmdb"]');
  await music.waitForFunction(() => /✓ TMDB accepted the key/.test(document.querySelector("#set-tmdb .set-msg")?.textContent || ""));
  ok(/GB/.test(await music.textContent("#set-tmdb .set-msg")), "Save a country, and Test the key (it says it works)");
  await shot(music, "admin-server-settings");
  await page.evaluate(() => fetch("/api/admin/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tmdb_region: "US" }) }));

  // --- the same Profiles & server page in Encore TV (web-shared/admin.js), from its Account page
  await page.evaluate(() => Speed.flush());   // (this page's own timings: sent now rather than in a minute)
  await waitFor(page, () => fetch("/api/admin/speed").then((r) => r.json()).then((d) => d.kinds.some((k) => k.group.startsWith("Device") && k.name.startsWith("play:"))
    && d.kinds.some((k) => k.group.startsWith("Device") && k.name === "GET /api/tv/addon/home")));
  await page.goto(BASE + "/#/account");
  await page.waitForSelector('a.btn[href="#/admin"]');
  await page.click('a.btn[href="#/admin"]');
  await page.waitForSelector("#set-tmdb");
  ok((await page.$$eval(".user-row b", (b) => b.map((x) => x.textContent))).includes("viewer") && await page.$('#set-features [data-feature="tv_anime"]')
    && /Update Encore/.test(await page.textContent("#view")), "Encore TV: Profiles & server, the same page as Encore's (profiles, server settings, updates)");
  await page.fill('#set-tmdb input[name="tmdb_region"]', "ca");
  await page.click("#set-tmdb button.accent");
  await waitFor(page, () => fetch("/api/admin/settings").then((r) => r.json()).then((d) => d.settings.tmdb_region === "CA"));
  await page.waitForFunction(() => document.querySelector('#set-tmdb input[name="tmdb_region"]')?.value === "CA");
  ok(await page.$("#admin-page"), "and its changes are saved from Encore TV too (the page stays, redrawn in place)");
  ok(!(await page.$("#bw-panel")) && !(await page.$("#speed-panel")) && await page.getAttribute("#to-stats", "href") === "#/admin/stats",
    "Profiles & server: Health, Bandwidth, Speed and errors moved to Server stats (a link there)");
  {   // yt-dlp's Check now when the server refuses: it says so and the button comes back (it threw, silently: the audit's change 27)
    await page.route("**/api/admin/update-ytdlp", (r) => r.fulfill({ status: 500, json: { error: "updater busy" } }));
    await page.click("#upd");
    await page.waitForSelector("#toast:not([hidden]) >> text=Couldn't check for a new yt-dlp");
    ok(!(await page.$eval("#upd", (b) => b.disabled)), "admin: yt-dlp's Check now says when the server refuses, and can be pressed again");
    await page.unroute("**/api/admin/update-ytdlp");
  }
  await shot(page, "tv-admin");
  // Put right by itself (epshift.py; the owner's pick, 2026-12-11): what Encore put right, why, and Undo
  let undone = null;
  const fakeFix = { show: "tt1442464", season: 3, rkey: "the middle|s3|720p web dl x264 ntb mkv", name: "The Middle", release: "720p web dl x264 ntb mkv",
    shift: -1, start: 2, source: "pack", why: "the season's versions", who: null, at: Date.now() / 1000 };
  await page.route("**/api/admin/tv/autofixes", (r) => r.fulfill({ json: { fixes: [fakeFix] } }));
  await page.route("**/api/admin/tv/autofixes/undo", (r) => { undone = r.request().postDataJSON(); r.fulfill({ json: { ok: true } }); });
  await page.click("#to-stats");
  await page.waitForSelector("#speed-panel .sp-row");
  await page.waitForSelector("#ss-health .stat");
  ok(await page.$("#st-live .stats-tiles") && await page.$("#ss-health .stat") && await page.$("#ss-errors"), "Server stats: who's on, then Health, Bandwidth, Speed and the server's errors");
  // What went wrong (problems.py): counted per day; the last 7 days, or last week
  await page.waitForSelector("#ss-wrong .wrong-panel");
  const wrongSays = (await page.textContent("#ss-wrong")).replace(/\s+/g, " ");
  ok(/Last 7 days/.test(wrongSays) && /Last week \(/.test(wrongSays) && /Other services: \d+/.test(wrongSays) && /Trakt ×\d+/.test(wrongSays),
    "Server stats: What went wrong in the last 7 days, by kind (Trakt's 401s among other services) (" + wrongSays.slice(0, 200) + ")");
  await page.click('#ss-wrong [data-wrong="week"]');
  ok(await page.$('#ss-wrong [data-wrong="week"].active') && /Nothing went wrong last week|: \d+/.test(await page.textContent("#ss-wrong")), "and last week, Sunday to Saturday");
  // Addon rows (cathealth.py, the owner's c1): each addon row's last 7 days, failing, empty or slow first
  await page.waitForSelector("#ss-cats .panel");
  const catSays = (await page.textContent("#ss-cats")).replace(/\s+/g, " ");
  ok(/No addon rows asked|Asked \d+× on \d+ day/.test(catSays) && !/https?:/.test(catSays),
    "Server stats: Addon rows, each row's last 7 days, no addresses (" + catSays.slice(0, 200) + ")");
  // (0.2.297, the owner's a2/a9) AIOStreams: their server's releases since our forks' (mock_media.py's pretend GitHub)
  await page.click("#aio-check");
  await page.waitForSelector('#ss-aio [data-aio-tag="v99.1.0"]', { timeout: 20000 });
  const aioSays = (await page.textContent("#ss-aio")).replace(/\s+/g, " ");
  ok(/v99\.1\.0/.test(aioSays) && /Security/.test(aioSays) && /debrid: close a security hole/.test(aioSays) && !/nightly|smart-tv|https?:/.test(aioSays),
    "Server stats: AIOStreams, their releases since our forks', a security fix marked, no nightlies or their apps' (" + aioSays.slice(0, 200) + ")");
  // (0.2.354, the owner's i3) Zilean: yours beside the public one (mock_media.py's two fake Zileans: yours has no Frieren yet)
  await page.evaluate((m) => fetch("/api/admin/settings", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ zilean_url: `http://127.0.0.1:${m}/zilean/ours`, zilean_public_url: `http://127.0.0.1:${m}/zilean/public` }) }), MEDIA);
  await page.click("#zl-check");
  await page.waitForSelector('#ss-zilean [data-zl="Frieren"]', { timeout: 30000 });
  const zlSays = (await page.textContent("#ss-zilean")).replace(/\s+/g, " ");
  ok(/matches the public one on 3 of 4 searches: not yet/.test(zlSays) && /Frieren\s*0\s*21\s*21 fewer/.test(zlSays) && /Breaking Bad\s*100\s*100\s*✓/.test(zlSays),
    "Server stats: Zilean, yours beside the public one, search by search, not yet (" + zlSays.slice(0, 220) + ")");
  await page.waitForSelector("#ss-fixes .fix-row");
  const fixSays = (await page.textContent("#ss-fixes")).replace(/\s+/g, " ");
  ok(/The Middle · Season 3/.test(fixSays) && /Numbered one lower from E2: its file E1 plays for E2/.test(fixSays) && /the season's versions/.test(fixSays),
    "Server stats: Put right by itself, what and why (" + fixSays.slice(0, 200) + ")");
  await page.click("#ss-fixes [data-undo]");
  await page.waitForFunction(() => !document.querySelector("#ss-fixes .fix-row"));
  ok(undone?.show === "tt1442464" && undone.season === 3 && undone.rkey === fakeFix.rkey && /Nothing yet/.test(await page.textContent("#ss-fixes")),
    "Put right by itself: Undo takes it off " + JSON.stringify(undone));
  await page.unroute("**/api/admin/tv/autofixes");
  await page.unroute("**/api/admin/tv/autofixes/undo");
  const sp = await page.textContent("#speed-panel");
  ok(/Server/.test(sp) && /Your addon/.test(sp) && /Device ·/.test(sp) && /play: an? (movie|video|episode)/.test(sp) && /GET \/api\/tv\/addon\/home/.test(sp),
    "Speed: the server's work, your addon's, and this device's (there and back, and Play to the picture)");
  ok(await page.getAttribute("#sp-export", "href") === "/api/admin/diagnostics?download=1"
    && await page.evaluate(() => fetch("/api/admin/diagnostics?download=1").then((r) => r.headers.get("Content-Disposition") || "")).then((d) => /attachment/.test(d)),
    "Export: one file with all of it, to save");
  await page.$eval("#speed-panel", (e) => e.scrollIntoView());
  await shot(page, "speed");
  await page.evaluate(() => fetch("/api/admin/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tmdb_region: "US" }) }));

  // --- Account → Connection to your server: a speed test; then Profiles & server → Bandwidth lists it
  await page.goto(BASE + "/#/account");
  await page.waitForSelector("#speed-go");
  await page.click("#speed-go");
  await page.waitForFunction(() => /Mbps, through/.test(document.querySelector("#speed-out")?.textContent || "") && !document.querySelector("#speed-go").disabled, null, { timeout: 30000 });
  const speedText = await page.textContent("#speed");
  await page.$eval("#speed", (e) => e.scrollIntoView());
  await shot(page, "tv-speedtest");
  ok(/[\d.]+ Mbps, through this server itself/.test(speedText) && /Enough for: .*4K remux/.test(speedText), "Account: Test connection says the speed, which way it connects and what that's enough for");
  await page.goto(BASE + "/#/admin/stats");
  await page.waitForSelector("#bw-panel .bw-row");
  const bwText = await page.textContent("#bw-panel");
  ok(/Speed test/.test(bwText) && /This server/.test(bwText) && /Per day/.test(bwText) && /Mbps/.test(bwText), "Server stats → Bandwidth: the speed test, its path and speed, today's total");
  {   // one failed read keeps the figures, says so and tries again (it stopped updating for good: the audit's change 27)
    let refused = 0;
    await page.route("**/api/admin/bandwidth", (r) => (refused++ < 1 ? r.fulfill({ status: 500, json: { error: "a hiccup" } }) : r.continue()));
    await page.waitForSelector("#bw-panel .bw-stale", { timeout: 10000 });
    ok(await page.$("#bw-panel .stat-row") && /Couldn't update it/.test(await page.textContent("#bw-panel .bw-stale")), "Bandwidth: a failed read keeps the last figures and says it couldn't update");
    await page.waitForFunction(() => !document.querySelector("#bw-panel .bw-stale") && document.querySelector("#bw-panel .stat-row"), null, { timeout: 20000 });
    ok(true, "and it tries again, and goes on updating");
    await page.unroute("**/api/admin/bandwidth");
  }
  await page.$eval("#bw-panel", (e) => e.scrollIntoView());
  await shot(page, "tv-bandwidth");
  ok(problems.length === 0, "no page errors or blocked scripts" + (problems.length ? ": " + problems.join(" | ") : ""));

  // --- a device that decodes VP9 in hardware (like most TV boxes): VP9 streams
  const hctx = await browser.newContext({ viewport: { width: 1280, height: 860 }, storageState: await ctx.storageState() });
  await hctx.addInitScript(() => {
    localStorage.removeItem("tv.caps.v1");   // ask again on this "device"
    const mc = navigator.mediaCapabilities, real = mc.decodingInfo.bind(mc);
    mc.decodingInfo = async (c) => {
      const r = await real(c), plain = { supported: r.supported, smooth: r.smooth, powerEfficient: false };
      return c.video && /vp09/.test(c.video.contentType) ? { supported: true, smooth: true, powerEfficient: true } : plain;
    };
  });
  const hw = await hctx.newPage(), hwPlays = [];
  hw.on("request", (r) => { if (r.url().includes("/api/tv/play/")) hwPlays.push(r.url()); });
  await hw.goto(BASE + "/#/watch/vvvvvvvvvv1");   // (vvvvvvvvvv2 is saved on the server by now: plays from disk)
  await hw.waitForFunction(() => document.querySelector("#video").currentTime > 1, null, { timeout: 20000 });
  await hw.hover("#stage video"); await hw.click("#ctl-settings");
  ok(/caps=vp9%3A720p60%2Copus$/.test(hwPlays.at(-1)) && /VP9/.test(await hw.textContent("#ctl-menu .ctl-menu-h")),
    "VP9 in hardware: only VP9 is asked for, capped at the screen, and it plays (WebM + Opus)");
  await hctx.close();

  // --- phone in a browser: screen off = sound only, then back to video
  const mctx = await browser.newContext({ viewport: { width: 400, height: 800 }, isMobile: true, hasTouch: true, storageState: await ctx.storageState() });
  const m = await mctx.newPage();
  {   // a phone: the Spotlight's dot for the one showing is a small pill (its bigger button for a finger was all white: the owner, 2026-11-05)
    const pg = await mctx.newPage();
    await pg.goto(BASE + "/#/");
    await pg.waitForSelector("#view > *", { timeout: 30000 });
    // (by now this run's profile has nothing for a Spotlight: its dots, drawn as Home draws them)
    await pg.evaluate(() => document.querySelector("#view").insertAdjacentHTML("afterbegin",
      '<section class="spotlight" id="sp-test"><div class="sp-dots"><button class="sp-dot" data-sp="0" aria-pressed="true"></button><button class="sp-dot" data-sp="1" aria-pressed="false"></button></div></section>'));
    const d = await pg.evaluate(() => { const s = getComputedStyle(document.querySelector('.sp-dot[aria-pressed="true"]')); return { coarse: matchMedia("(pointer: coarse)").matches, clip: s.backgroundClip, w: s.width, h: s.height }; });
    ok(d.coarse && d.clip === "content-box" && d.w === "22px" && d.h === "10px", "a phone: the Spotlight's current dot is a small pill inside its finger-sized button (" + JSON.stringify(d) + ")");
    await pg.close();
  }
  {   // a phone: every poster in a row the same size (the first one was squeezed in a long row, stretched in a short one)
    const pg = await mctx.newPage();
    for (const h of ["#/anime"]) {   // (Movies, by now in this run, has no addon rows)
      await pg.goto(BASE + "/" + h);
      await pg.waitForSelector(".grid.posters.row .tcard", { timeout: 30000 });
      await sleep(600);
      const rows = await pg.$$eval(".grid.posters.row", (rs) => rs.map((r) => [...r.children].map((c) => Math.round(c.getBoundingClientRect().width))));
      ok(rows.length && rows.every((w) => w.every((x) => x === w[0])), `phone: ${h}'s rows of posters, every card the same width (${rows.map((w) => w.join("/")).join(" | ")})`);
    }
    await pg.close();
  }
  await m.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await m.waitForFunction(() => document.querySelector("#video").currentTime > 1, null, { timeout: 20000 });
  await m.evaluate(() => { Object.defineProperty(document, "hidden", { configurable: true, get: () => true }); document.dispatchEvent(new Event("visibilitychange")); });
  await m.waitForFunction(() => !document.querySelector("#audio").paused && document.querySelector("#audio").src.includes("/api/tv/media/vvvvvvvvvv1/140"), null, { timeout: 10000 });
  await shot(m, "phone-watch");
  ok(await m.evaluate(() => document.querySelector("#video").paused), "screen off: sound only (video paused, audio playing)");
  await m.evaluate(() => { Object.defineProperty(document, "hidden", { configurable: true, get: () => false }); document.dispatchEvent(new Event("visibilitychange")); });
  await m.waitForFunction(() => !document.querySelector("#video").paused && document.querySelector("#audio").paused, null, { timeout: 10000 });
  ok(true, "screen on: back to the video");

  // --- a video's menu (right-click / long-press / hold OK): queue and Watch later
  await page.goto(BASE + "/#/search?s=yt&q=cats");
  await page.waitForSelector('#results a[href^="#/watch/mmmmmmmmmm1"]');
  await page.click('#results a[href^="#/watch/mmmmmmmmmm1"]', { button: "right" });
  await page.waitForSelector("#menu:not([hidden]) .menu-item");
  ok((await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()))).slice(0, 3).join("|") === "Play next|Add to queue|Save to Watch later",
    "right-click a video: its menu");
  ok((await page.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()))).includes("Share…"), "right-click a video: Share… is in its menu");
  await page.click("#menu .menu-item >> text=Add to queue");
  await page.waitForFunction(() => /Added to the queue/.test(document.querySelector("#toast").textContent));
  await page.click('#results a[href^="#/watch/mmmmmmmmmm1"]', { button: "right" });
  await page.click("#menu .menu-item >> text=Save to Watch later");
  await page.waitForFunction(() => /Saved to Watch later/.test(document.querySelector("#toast").textContent));
  await sleep(600);   // the queue is saved to the server a moment after a change
  ok((await (await page.request.get(BASE + "/api/tv/queue")).json()).items.map((v) => v.id).join() === "mmmmmmmmmm1", "the queue is kept on the server");
  await page.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await page.waitForSelector("#w-queue .q-item");
  ok(await page.textContent("#w-queue h2") === "Queue · 1", "watch page: the queue above Up next");
  await shot(page, "queue");
  await page.click("#w-queue [data-qrm]");
  await page.waitForFunction(() => !document.querySelector("#w-queue .q-item"));
  ok(true, "remove from the queue");
  await page.goto(BASE + "/#/later");
  await page.waitForSelector('#view a[href^="#/watch/mmmmmmmmmm1"]');
  ok(true, "Watch later page lists it");

  // --- SponsorBlock settings on the Account page
  await page.goto(BASE + "/#/account");
  await page.waitForSelector('[data-sb="sponsor"]');
  ok(await page.inputValue('[data-sb="sponsor"]') === "auto" && await page.inputValue('[data-sb="intro"]') === "button", "sponsorblock: SmartTube-style defaults shown");
  await shot(page, "sponsorblock-settings");
  await page.selectOption('[data-sb="outro"]', "auto");
  await page.waitForFunction(() => /Saved \(from the next video\)/.test(document.querySelector("#toast").textContent));
  ok((await (await page.request.get(BASE + "/api/me")).json()).settings.sponsorblock.outro === "auto", "sponsorblock: a change is saved to the profile");
  await page.selectOption("#acc-sound", "even");
  await waitFor(page, async () => (await (await fetch("/api/me")).json()).settings.tv_sound === "even");
  ok(await page.waitForFunction(() => Sound.forItem({ type: "addon", id: "a:movie:tt0000077" }).mode === "even", null, { timeout: 5000 }).then(() => true, () => false),
    "Account → Sound: the profile's default, for anything without its own");
  ok((await page.request.post(BASE + "/api/me/settings", { data: { tv_sound: "loud" }, headers: { Origin: BASE } })).status() === 400, "Account → Sound: only its choices");
  await page.selectOption("#acc-sound", "off");
  await waitFor(page, async () => (await (await fetch("/api/me")).json()).settings.tv_sound === "off");
  ok(await page.inputValue("#acc-nextwait") === "30" && (await page.$$eval("#acc-nextwait option", (o) => o.map((x) => x.textContent))).join("|") === "Wait for me|10 seconds|30 seconds|1 minute",
    "Account → Next episode after: 30 seconds at first, and its choices");
  await page.selectOption("#acc-nextwait", "60");
  await waitFor(page, async () => (await (await fetch("/api/me")).json()).settings.tv_next_wait === 60);
  // (the page's own copy follows the server's answer a moment later)
  ok(await page.waitForFunction(() => UpNext.episodeWait() === 60, null, { timeout: 5000 }).then(() => true, () => false),
    "Account → Next episode after: saved to the profile (1 minute)");
  ok((await page.request.post(BASE + "/api/me/settings", { data: { tv_next_wait: 45 }, headers: { Origin: BASE } })).status() === 400
    && (await page.request.post(BASE + "/api/me/settings", { data: { tv_next_wait: true }, headers: { Origin: BASE } })).status() === 400, "Account → Next episode after: only its choices");
  await page.selectOption("#acc-nextwait", "30");
  await waitFor(page, async () => (await (await fetch("/api/me")).json()).settings.tv_next_wait === 30);
  await page.selectOption('[data-sb="outro"]', "button");
  await page.waitForFunction(() => /Saved \(from the next video\)/.test(document.querySelector("#toast").textContent) && document.querySelector('[data-sb="outro"]').value === "button");
  await sleep(300);

  // --- inside the Android app: the page drives the phone's player
  const actx = await browser.newContext({ viewport: { width: 400, height: 800 }, storageState: await ctx.storageState() });
  await actx.addInitScript(FAKE);
  // start videos from the beginning (the browser part above left a saved position behind)
  await actx.addInitScript(() => { try { localStorage.removeItem("tv.u1:pos"); } catch { /* fine */ } });
  // (what these parts play next is a video the earlier parts already played: Up next would leave it out; "Hide watched" has its own tests)
  await actx.addInitScript(() => { try { localStorage.setItem("tv.u1:hideWatched", "false"); } catch { /* fine */ } });
  const a = await actx.newPage();
  for (const id of ["vvvvvvvvvv1", "vvvvvvvvvv2"]) await a.request.delete(`${BASE}/api/tv/positions/${id}`, { headers: { Origin: BASE } });   // and on the server
  const aproblems = [];
  a.on("pageerror", (e) => aproblems.push(e.message));
  await a.goto(BASE + "/#/search?s=yt&q=cats");
  await a.waitForSelector("#results .vcard");
  await a.click('#results a[href^="#/watch/vvvvvvvvvv1"]');
  await a.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"));
  await a.evaluate(() => { window.__fake.P.hold = true; });   // the 6-second clip mustn't end while the test looks around
  const play = await a.evaluate(() => window.__fake.log.find((l) => l[0] === "play")[1]);
  ok(play.id === "vvvvvvvvvv1" && play.kind === "dash" && play.url === `${BASE}/api/tv/manifest/vvvvvvvvvv1.mpd?k=h264%3A4320p60`, "app gets the manifest address (older app: H.264, as before)");
  ok(play.title === "First Video" && play.channel === "Fake Channel" && play.art.includes("/api/img?u="), "app gets title, channel and art");
  ok(await a.evaluate(() => window.__fake.P.shown === true), "watch page: the app shows its video view");
  await a.waitForFunction(() => window.__fake.sb.some((x) => x && x.id === "vvvvvvvvvv1"));
  const segs = await a.evaluate(() => window.__fake.sb.find((x) => x && x.id === "vvvvvvvvvv1"));
  ok(segs.markers && segs.items.map((x) => `${x.category}:${x.action}`).join() === "intro:button,sponsor:auto,poi_highlight:button" && segs.items[1].color,
    "sponsorblock: the app gets the segments and what to do with each");
  ok(await a.evaluate(() => getComputedStyle(document.querySelector("#stage-slot")).display === "none"), "no web video in the app");
  await a.waitForSelector("#quality:not([hidden])");
  await a.selectOption("#quality", "720");
  ok(await a.evaluate(() => window.__fake.log.some((l) => l[0] === "setQuality" && l[1] === 720)), "quality goes to the app");
  await a.click(".w-channel");
  await a.waitForSelector(".ch-head");
  ok(await a.evaluate(() => window.__fake.P.shown === false), "browsing: video view hidden, sound keeps going");
  ok(await a.isVisible("#dock .dock-bar") && await a.isHidden("#dock #stage"), "app: corner bar without a web video");
  await a.click("#dock-play");
  ok(await a.evaluate(() => window.__fake.log.at(-1)[0] === "pause"), "pause from the corner bar");
  await a.waitForFunction(() => document.querySelector("#dock-play").dataset.cur === "play");   // the app said it's paused
  await a.evaluate(() => { window.__fake.P.hold = false; });   // the clock runs again: it plays to the end
  await a.click("#dock-play");
  await a.waitForFunction(() => window.__fake.log.at(-1)[0] === "resume");
  await a.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv2"), null, { timeout: 15000 });
  ok(true, "app: autoplay plays the next video when one ends");
  await a.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "next" })));
  await a.waitForFunction(() => window.__fake.log.filter((l) => l[0] === "play").length >= 3, null, { timeout: 10000 });
  ok(true, "next from the notification / remote");
  {   // while it was looked up: the app showed its thumbnail and title over the player, and the one before faded out
    await sleep(1500);   // (the fake app has played it a while: the page mustn't have taken the cover away; the app does, at its picture)
    const l = await a.evaluate(() => window.__fake.log);
    const p3 = l.reduce((n, x, i) => (x[0] === "play" ? i : n), -1), id = l[p3][1].id;
    const before = l.slice(0, p3), cov = before.filter((x) => x[0] === "loading" && x[1]?.id === id);
    ok(cov.length && cov[0][1].art.includes("/api/img?u=") && cov[0][1].step === "Looking it up…" && cov.some((x) => x[1].step === "Starting…" && x[1].title),
      "loading: the app covers the player with the next video's thumbnail and title, saying what's happening (" + cov.map((x) => x[1].step).join(" → ") + ")");
    ok(before.slice(before.findLastIndex((x) => x[0] === "loading" && x[1]?.id === id && x[1].step === "Looking it up…")).some((x) => x[0] === "fadeOut" && x[1] > 0),
      "loading: the video before fades out (then pauses) instead of playing on");
    ok(!l.slice(p3).some((x) => x[0] === "loading" && x[1] === null), "loading: the page leaves the cover to the app (it goes at the app's first picture, not at its first report)");
    // a paused video, then another one picked: the cover comes up for it too (no fade: it's paused already), and stays
    // (the clock stopped first: on a slow run its 6-second clip could end here, and autoplay start the next one playing)
    await a.evaluate(() => { window.__fake.P.hold = true; Player.engine.pause(); });
    await a.waitForFunction(() => Player.engine.paused && !window.__fake.P.playing);
    const n0 = await a.evaluate(() => window.__fake.log.length);
    await a.evaluate(() => { location.hash = "#/watch/vvvvvvvvvv1"; });
    await a.waitForFunction((n) => window.__fake.log.slice(n).some((x) => x[0] === "play" && x[1].id === "vvvvvvvvvv1"), n0, { timeout: 15000 });
    await sleep(800);
    const l2 = (await a.evaluate(() => window.__fake.log)).slice(n0);
    ok(l2.some((x) => x[0] === "loading" && x[1]?.id === "vvvvvvvvvv1" && x[1].step === "Looking it up…") && !l2.some((x) => x[0] === "fadeOut")
      && !l2.some((x) => x[0] === "loading" && x[1] === null), "loading: from a paused video too, the cover comes up and stays until the app's picture ("
      + l2.filter((x) => ["loading", "fadeOut", "play", "pause", "resume"].includes(x[0])).map((x) => x[0] + (x[0] === "loading" ? ":" + (x[1] ? x[1].step : "null") : "")).join(" → ") + ")");
  }
  await a.goto(BASE + "/#/account");
  await a.waitForSelector(".upd-panel #upd-check");
  ok(/Android app/.test(await a.textContent(".upd-panel")) && /Server/.test(await a.textContent(".upd-panel")), "Account: App & updates box in the app (the app, the server)");
  await a.click("#upd-check");
  await a.waitForFunction(() => window.__fake.log.some((l) => l[0] === "checkForUpdate"));
  ok(true, "Account: Check asks the app");
  // the app's player was stuck loading and started again by itself: the admin's Server stats hear about it
  await a.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await a.waitForFunction(() => window.__fake.P.id === "vvvvvvvvvv1", null, { timeout: 15000 });
  await a.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "stall", id: "vvvvvvvvvv1", why: "network changed" })));
  await waitFor(a, async () => (await (await fetch("/api/tv/admin/stats")).json()).problems.some((p) => /Stalled \(network changed\)/.test(p.message) && p.recovered && p.engine === "app"), null, { timeout: 8000, polling: 500 });
  ok(true, "app: a stall it recovered from is reported (Server stats)");
  // Share in the app: Android's share sheet (the bridge), with where you are
  await a.waitForSelector("#w-share");
  await a.evaluate(() => { window.__fake.P.hold = true; Player.engine.time = 42; });
  await a.waitForFunction(() => Player.engine.time >= 41, null, { timeout: 5000 });
  await a.click("#w-share");
  await a.waitForSelector("#menu:not([hidden]) .menu-item");
  ok((await a.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()))).filter((t) => / at 0:4\d$/.test(t)).length === 2, "Share: playing at 0:42, the sheet also offers both links at that time");
  await a.locator("#menu .menu-item", { hasText: /^\s*Encore TV link at / }).first().click();
  await a.waitForFunction(() => window.__fake.log.some((l) => l[0] === "share"));
  ok(await a.evaluate((b) => { const sh = window.__fake.log.find((l) => l[0] === "share")[1]; return new RegExp("\\n" + b.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "/#/watch/vvvvvvvvvv1\\?t=4\\d$").test(sh.text) && sh.title === "First Video"; }, BASE),
    "Share in the app: Android's share sheet gets the title and the Encore TV link with the start time");
  // a note about playback goes to the app as well, which shows it over the video while the video fills the screen; only
  // those (the owner's pick, 2026-11-07): "Added to Watch later" stays on the page
  await a.evaluate(() => { playNote("Sleep timer: 30 minutes", 3000); toast("Added to Watch later"); });
  const noted = await a.evaluate(() => window.__fake.notes.map((n) => n[0]));
  ok(noted.includes("Sleep timer: 30 minutes") && !noted.includes("Added to Watch later") && await a.evaluate(() => window.__fake.notes.some((n) => n[1] === 3000)),
    "a note about playback goes to the app too (shown over the video while the page is hidden); others stay on the page " + JSON.stringify(noted));
  ok(aproblems.length === 0, "no page errors in the app" + (aproblems.length ? ": " + aproblems.join(" | ") : ""));

  // --- a TV box: remote-control navigation
  const tctx = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });   // what a 1080p TV box's WebView reports
  await tctx.addInitScript(FAKE);
  await tctx.addInitScript(() => { window.__isTV = true; });
  await tctx.addInitScript(() => {
    const b = window.EncoreTVAndroid; b.isTV = () => !!window.__isTV;
    // a newer app: tells its hardware decoders, takes chapters/preview pictures, has voice search
    b.decoders = () => "vp9:1080p60,h264:1080p60,opus";
    b.setVideoInfo = (j) => window.__fake.log.push(["info", JSON.parse(j)]);
    b.controlsStyle = () => window.__ctl || "standard"; b.setControlsStyle = (v) => { window.__ctl = v; window.__fake.log.push(["ctl", v]); };
    b.setVideoMeta = (j) => window.__fake.log.push(["meta", JSON.parse(j)]);
    b.setCaptionStyle = (j) => window.__fake.log.push(["cc", JSON.parse(j)]);
    b.controlsDim = () => window.__dim || "light"; b.setControlsDim = (v) => { window.__dim = v; window.__fake.log.push(["dim", v]); };
    b.voiceSearch = () => { window.__fake.log.push(["voice"]); setTimeout(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "search", text: "lofi beats" })), 50); };
  });
  await tctx.addInitScript(() => { try { localStorage.setItem("tv.u1:hideWatched", "false"); } catch { /* fine */ } });
  const tv = await tctx.newPage();
  await tv.goto(BASE + "/#/search?s=yt&q=cats");
  await tv.waitForSelector("#results .vcard");
  ok(await tv.evaluate(() => document.body.classList.contains("tvmode")), "TV box: remote mode on");
  ok(await tv.evaluate(() => document.body.dataset.layout === "tv" && getComputedStyle(document.querySelector(".topbar")).position === "fixed" &&
    getComputedStyle(document.querySelector("#results .grid:last-child") || document.querySelector(".grid")).gridTemplateColumns.split(" ").length === 4),
    "TV box: the 10-foot layout by itself (side rail, 4 tiles a row)");
  ok(await tv.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "10-foot: nothing sticks out sideways");
  await shot(tv, "tv-search");
  await tv.waitForFunction(() => document.activeElement && document.activeElement !== document.body);
  const focused = () => tv.evaluate(() => { const a = document.activeElement; return a.getAttribute("href") || a.id || a.textContent.trim().slice(0, 20); });
  ok((await focused()).length > 0, "something has the focus after the page draws");
  for (let i = 0; i < 8 && !(await focused()).startsWith("#/watch/"); i++) await tv.keyboard.press("ArrowDown");
  const firstVideo = await focused();
  ok(firstVideo.startsWith("#/watch/"), "arrow down reaches the videos");
  await tv.keyboard.press("ArrowRight");
  const second = await focused();
  ok(second.startsWith("#/watch/") && second !== firstVideo, "arrow right moves to the next video");
  await tv.keyboard.press("ArrowLeft");
  ok(await focused() === firstVideo, "arrow left comes back");
  await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 15000 });
  ok(true, "OK on the remote plays the video");
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
  await tv.waitForFunction(() => location.hash.startsWith("#/search"));
  ok(await tv.evaluate(() => window.__fake.P.shown === false), "Back leaves the video, back to the results");
  const bare = (h) => (h || "").replace(/[?&]l=\d+.*$/, "");
  await tv.waitForFunction((h) => (document.activeElement.getAttribute("href") || "").startsWith(h), bare(firstVideo));
  ok(true, "and the focus is back on the video you opened");
  const plays = await tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").length);
  await tv.keyboard.down("Enter"); await tv.keyboard.down("Enter"); await tv.waitForTimeout(700); await tv.keyboard.up("Enter");
  await tv.waitForSelector("#menu:not([hidden])");
  ok(await tv.evaluate((n) => location.hash.startsWith("#/search") && window.__fake.log.filter((l) => l[0] === "play").length === n, plays), "holding OK on a video opens its menu (without playing it)");
  await tv.keyboard.press("Escape");
  await tv.waitForFunction((h) => document.querySelector("#menu").hidden && (document.activeElement.getAttribute("href") || "").startsWith(h), bare(firstVideo));
  ok(true, "closing the menu puts the focus back on the video");
  // the mini-player on a TV: a chip at the top right, no video drawn over the page (the owner's pick: the QA report's B5, m1)
  await tv.waitForSelector("#dock:not([hidden])");
  const corners = () => tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "videoCorner").map((l) => l[1]));
  const chip = await tv.evaluate(() => { const r = document.querySelector("#dock").getBoundingClientRect(); return { top: Math.round(r.top), right: Math.round(innerWidth - r.right), h: Math.round(r.height) }; });
  ok((await corners()).every((c) => c === null) && chip.top < 40 && chip.right < 60 && chip.h < 90,
    "browsing on a TV: a chip at the top right for what plays, no video drawn over the page " + JSON.stringify(chip));
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "dock" })));
  ok(await tv.evaluate(() => document.activeElement?.id === "dock-open"), "Play/Pause held (the app tells the page): the focus goes to the corner player");
  await tv.keyboard.press("ArrowRight"); await tv.keyboard.press("ArrowRight"); await tv.keyboard.press("ArrowRight");
  ok(await tv.evaluate(() => document.activeElement?.id === "dock-close"), "along the corner player's buttons with the remote: back to the video, pause, next, stop");
  await tv.focus(`a[href^=${JSON.stringify(bare(firstVideo))}]`);
  for (let i = 0; i < 12; i++) await tv.keyboard.press("ArrowRight");
  ok(await tv.evaluate(() => !!document.activeElement?.closest("#view")), "Right past the end of a row stays on the page (it no longer falls into the mini-player)");
  await tv.focus('.side-nav a[data-nav="library"]'); await tv.keyboard.press("ArrowLeft");
  ok(await tv.evaluate(() => !!document.activeElement?.closest(".side-nav")), "Left from the side menu stays there");
  await shot(tv, "tv-corner");
  // a long recent search: its chip as wide as the row at most, its end cut short (it ran off the TV's screen: the owner, 2026-11-05)
  const recentWas = await tv.evaluate(() => { const was = store.get(ukey("recentSearches"), []);
    store.set(ukey("recentSearches"), ["how to fix a squeaky door hinge without any tools at home quickly and cheaply ".repeat(3).trim(), ...was]); return was; });
  await tv.goto(BASE + "/#/");
  await tv.waitForSelector("#home-q");
  const longChip = await tv.evaluate(() => { const c = document.querySelector("#view .chips.wrap .chip"), r = c?.getBoundingClientRect();
    return c && { right: Math.round(r.right), w: innerWidth, page: document.documentElement.scrollWidth, cut: c.scrollWidth > c.clientWidth }; });
  ok(longChip && longChip.right <= longChip.w && longChip.page <= longChip.w && longChip.cut, "10-foot: a long recent search fits the screen, its end cut short (" + JSON.stringify(longChip) + ")");
  await tv.evaluate((was) => store.set(ukey("recentSearches"), was), recentWas);
  await tv.focus("#home-q"); await tv.keyboard.press("ArrowLeft");
  ok(await tv.evaluate(() => !!document.activeElement.closest(".side-nav")), "left from an empty search box goes to the side menu");
  await tv.focus('.side-nav a[data-nav="library"]'); await tv.keyboard.press("ArrowDown");
  ok(await tv.evaluate(() => document.activeElement.id === "top-alerts"), "down from the side menu's last item: the bell (New for you), not the videos");
  await tv.keyboard.press("ArrowDown");
  ok(await tv.evaluate(() => document.activeElement.id === "avatar"), "then Account (settings)");
  await tv.keyboard.press("ArrowUp"); await tv.keyboard.press("ArrowUp");
  ok(await tv.evaluate(() => document.activeElement.dataset.nav === "library"), "and up goes back");
  await tv.focus('.side-nav a[href="#/search"]'); await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => document.activeElement?.id === "page-q");
  ok(await tv.evaluate(() => document.activeElement.readOnly && !window.__fake.log.some((l) => l[0] === "showKeyboard")),
    "picking Search in the side menu puts the focus in its search box, without bringing up the keyboard");
  await tv.keyboard.press("Enter");
  ok(await tv.evaluate(() => !document.activeElement.readOnly && document.activeElement.id === "page-q" && window.__fake.log.some((l) => l[0] === "showKeyboard")),
    "OK on the box: now it takes typing, and the app brings up the keyboard");
  // the TV's keyboard opening over the app takes the window's focus: the box blurs but is still the page's focus
  await tv.evaluate(() => document.activeElement.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  await tv.waitForTimeout(50);
  ok(await tv.evaluate(() => document.activeElement.id === "page-q" && !document.activeElement.readOnly), "the keyboard opening (the window losing focus) doesn't lock the box again");
  // the suggestions with the remote: Down into them (they stay), along them, Up back to the box, OK searches
  await tv.keyboard.type("cats");
  await tv.waitForSelector("#page-sugg:not([hidden]) [data-s]");
  await tv.keyboard.press("ArrowDown");
  await tv.waitForTimeout(300);
  ok(await tv.evaluate(() => document.activeElement?.dataset.s === "cats one" && !document.querySelector("#page-sugg").hidden), "search on TV: Down goes into the suggestions, and they stay");
  await tv.keyboard.press("ArrowDown");
  ok(await tv.evaluate(() => document.activeElement?.dataset.s === "cats two"), "search on TV: Down again, the next suggestion");
  await tv.keyboard.press("ArrowUp"); await tv.keyboard.press("ArrowUp");
  ok(await tv.evaluate(() => document.activeElement?.id === "page-q"), "search on TV: Up from the first goes back to the box");
  // Back with the suggestions open closes them (the app hands Back to the page), it doesn't leave
  const lastWanted = () => tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "backWanted").at(-1)?.[1]);
  await tv.keyboard.press("ArrowDown");
  ok(await tv.evaluate(() => !document.querySelector("#page-sugg").hidden) && await lastWanted() === true, "search on TV: with suggestions open the app is told Back is the page's");
  const hashBefore = await tv.evaluate(() => location.hash);
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
  await tv.waitForFunction(() => document.querySelector("#page-sugg").hidden);
  ok(await lastWanted() === false && await tv.evaluate((h) => location.hash === h && !document.activeElement?.closest?.(".sugg"), hashBefore), "search on TV: Back closes the suggestions and stays on the page (not the app)");
  await tv.focus("#page-q");
  ok(await tv.evaluate(() => document.activeElement.readOnly), "back on the box after leaving it: read-only again until OK");
  await tv.keyboard.press("Enter");
  await tv.keyboard.type("x"); await tv.keyboard.press("Backspace");
  await tv.waitForSelector("#page-sugg:not([hidden]) [data-s]");
  await tv.keyboard.press("ArrowDown"); await tv.keyboard.press("ArrowDown"); await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => decodeURIComponent(location.hash).includes("q=cats two"));
  ok(true, "search on TV: OK on a suggestion searches for it");
  // Account with the remote: rows of cards (one row a topic, one card a setting), made from the page's own controls
  await tv.goto(BASE + "/#/account");
  await tv.waitForSelector(".tvc-root .tvc-card");
  await tv.waitForFunction(() => document.activeElement?.closest?.(".tvc-root"));
  const rowsTv = await tv.$$eval(".tvc-row .tvc-h", (h) => h.map((x) => x.textContent.trim()));
  ok(["Profile", "Layout on this device", "Appearance", "Player", "Play from your phone"].every((r) => rowsTv.includes(r)), "TV Account: rows of cards, a topic each (" + rowsTv.join(", ") + ")");
  const seenRows = new Set();
  let strayed = false;
  for (let i = 0; i < 16; i++) {
    seenRows.add(await tv.evaluate(() => document.activeElement.closest(".tvc-row")?.querySelector(".tvc-h")?.textContent.trim() || ""));
    if (!(await tv.evaluate(() => !!document.activeElement.closest(".tvc-root, .side-nav, #topbar, #dock")))) strayed = await tv.evaluate(() => document.activeElement.outerHTML.slice(0, 160));   // (past the last row: the corner player)
    await tv.keyboard.press("ArrowDown");
  }
  // (no keyboard: the text boxes are read-only until OK, as TextLock has them; a slider, Size, brings none up)
  const typeable = await tv.evaluate(() => [...document.querySelectorAll("#view input:not([type=checkbox]):not([type=range])")].filter((i) => !i.readOnly).map((i) => i.id || i.name || i.type));
  ok(seenRows.size >= 8 && !strayed && !typeable.length,
    "TV Account: Down goes row to row on the cards (never onto the page's own controls, no keyboard) (" + JSON.stringify({ rows: seenRows.size, strayed, typeable }) + ")");
  const card = (ctl) => `.tvc-card[data-ctl="${ctl}"]`;
  // a card in the row of that topic (focused): sel inside it
  const inRow = (title, sel) => tv.evaluate(([t, q]) => !![...document.querySelectorAll(".tvc-row")].find((r) => r.querySelector(".tvc-h").textContent.trim() === t)?.querySelector(q), [title, sel]);
  const focusIn = (title, sel) => tv.evaluate(([t, q]) => [...document.querySelectorAll(".tvc-row")].find((r) => r.querySelector(".tvc-h").textContent.trim() === t).querySelector(q).focus(), [title, sel]);
  ok(/10-foot|TV/.test(await tv.textContent(card("acc-layout"))) && await tv.$(`${card("acc-layout")}.tvc-choice`), "TV Account: a card says what's set now");
  await tv.focus(card("acc-layout"));
  await tv.keyboard.press("Enter");
  await tv.waitForSelector("#menu:not([hidden]) .menu-item");
  ok(/10-foot/.test(await tv.textContent("#menu")) && await tv.$$eval("#menu .menu-item", (b) => b.filter((x) => x.querySelector("svg")?.children.length).length) === 1,
    "TV Account: OK on a card with choices opens them as big buttons (the current one ticked)");
  await shot(tv, "tv-account-picker");
  // the app's Back with a menu open closes the menu (the UI audit: the menu never asked for Back, so on a tab the app
  // went Home, and on Home it left)
  ok(await lastWanted() === true, "a menu open: the app is told Back is the page's");
  const hashMenu = await tv.evaluate(() => location.hash);
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
  await tv.waitForFunction(() => document.querySelector("#menu").hidden);
  ok(await lastWanted() === false && await tv.evaluate((h) => location.hash === h && !!document.activeElement?.closest?.(".tvc-card"), hashMenu),
    "and Back closes it: the same page, the remote back on its card");
  await tv.focus(card("theme:ocean")); await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => getComputedStyle(document.documentElement).getPropertyValue("--bg").trim() === "#0b1418");
  await tv.waitForFunction(() => document.activeElement?.dataset?.ctl === "theme:ocean");
  ok(JSON.parse(await tv.evaluate(() => localStorage.getItem("theme"))).id === "ocean", "TV Account → Appearance: a theme's card picks it (at once, kept; the remote stays on it)");
  await tv.evaluate(() => Theme.save({ ...Theme.PRESETS[0] }));
  const was = await tv.evaluate(() => document.querySelector("#acc-screen").checked);
  await tv.focus(card("acc-screen")); await tv.keyboard.press("Enter");
  await tv.waitForFunction((w) => document.querySelector("#acc-screen").checked === !w && document.querySelector('.tvc-card[data-ctl="acc-screen"] .tvc-sw')?.classList.contains("on") === !w, was);
  ok(true, "TV Account: OK on a switch's card flips it (and the card shows it)");
  await tv.focus(card("acc-screen")); await tv.keyboard.press("Enter");
  const screenName = await tv.inputValue("#acc-screen-name");
  tv.once("dialog", (d) => d.accept("Den TV"));
  await tv.focus(card("acc-screen-name")); await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => /Den TV/.test(document.querySelector('.tvc-card[data-ctl="acc-screen-name"]')?.textContent || ""));
  ok(await tv.inputValue("#acc-screen-name") === "Den TV", "TV Account: a text card asks for the text (the keyboard comes up only then)");
  tv.once("dialog", (d) => d.accept(screenName));   // (back as it was: this screen's name is used later)
  await tv.focus(card("acc-screen-name")); await tv.keyboard.press("Enter");
  await tv.waitForFunction((n) => document.querySelector("#acc-screen-name").value === n, screenName);
  const pickCard = async (ctl, value) => {
    const label = await tv.evaluate(([c, v]) => [...document.querySelectorAll("select")].find((s) => s.id === c || `${[...s.attributes].find((x) => x.name.startsWith("data-"))?.name.slice(5)}:${[...s.attributes].find((x) => x.name.startsWith("data-"))?.value}` === c)
      .querySelector(`option[value="${v}"]`).textContent.trim(), [ctl, value]);
    await tv.focus(card(ctl)); await tv.keyboard.press("Enter");
    await tv.waitForSelector("#menu:not([hidden]) .menu-item");
    await tv.click(`#menu .menu-item:has-text("${label}")`);
    await tv.waitForFunction(() => document.querySelector("#menu").hidden);
  };
  await pickCard("cc:color", "#FFFF00");
  await pickCard("cc:pos", "top");
  ok(await tv.evaluate(() => { const c = window.__fake.log.filter((l) => l[0] === "cc").at(-1)?.[1]; return c?.color === "#FFFF00" && c?.pos === "top"; }),
    "TV Account: Captions (where, colours…) by their cards: the app follows");
  ok(/A little/.test(await tv.textContent(card("acc-dim"))), "TV Account: how much the controls darken the video (a little, by default)");
  await pickCard("acc-dim", "off");
  ok(await tv.evaluate(() => window.__fake.log.some((l) => l[0] === "dim" && l[1] === "off")), "TV Account: the app is told");
  ok(/Standard/.test(await tv.textContent(card("acc-ctl"))), "TV Account: Player controls, its own setting (standard by default)");
  await pickCard("acc-ctl", "big");
  ok(await tv.evaluate(() => window.__fake.log.some((l) => l[0] === "ctl" && l[1] === "big")), "TV Account: big controls, the app is told");
  await focusIn("Profile", ".tvc-open");
  await tv.keyboard.press("Enter");
  await tv.waitForSelector("#tvc-sheet:not([hidden]) .panel");
  ok(await tv.evaluate(() => document.activeElement.closest("#tvc-sheet") && getComputedStyle(document.querySelector(".tvc-root")).visibility === "hidden"), "TV Account: See all opens the topic full screen");
  await shot(tv, "tv-account-sheet");
  await tv.keyboard.press("Escape");
  await tv.waitForFunction(() => document.querySelector("#tvc-sheet").hidden && document.activeElement?.closest?.(".tvc-root"));
  ok(true, "and Back closes it, back on the cards");
  await tv.focus(card("acc-layout"));
  await shot(tv, "tv-account-cards");


  await tv.goto(BASE + "/#/watch/vvvvvvvvvv1");   // (one that isn't saved on the server, so it streams)
  await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1"), null, { timeout: 15000 });
  const tplay = await tv.evaluate(() => window.__fake.log.find((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1")[1]);
  ok(tplay.url.endsWith("?k=vp9%3A1080p60%2Copus"), "newer app: its hardware decoders pick the stream (VP9 1080p60 + Opus)");
  await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "info" && l[1].id === "vvvvvvvvvv1"));
  const info = await tv.evaluate(() => window.__fake.log.find((l) => l[0] === "info" && l[1].id === "vvvvvvvvvv1")[1]);
  ok(info.chapters.length === 2 && info.storyboards[0].level === "sb1", "newer app: gets the chapters and preview pictures for its time bar");
  await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "meta" && l[1].id === "vvvvvvvvvv1"));
  const m0 = await tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "meta" && l[1].id === "vvvvvvvvvv1").at(-1)[1]);
  ok(m0.title === "First Video" && /Fake Channel/.test(m0.sub) && m0.channel === true, "big controls: the app gets the title and channel line");
  await tv.evaluate((l) => window.__encoreTVNative(JSON.stringify({ type: "command", name: "action", what: "like" })), m0.liked);
  await tv.waitForFunction((was) => { const m = window.__fake.log.filter((l) => l[0] === "meta").at(-1)[1]; return m.liked === !was; }, m0.liked);
  ok(true, "big controls: Like on the app's player likes it (and the button shows it)");
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "action", what: "like" })));
  await tv.waitForFunction((was) => window.__fake.log.filter((l) => l[0] === "meta").at(-1)[1].liked === was, m0.liked);

  // while watching on the TV: Down (the app) slides up the panel over the video, YouTube/SmartTube style
  const overlay = (on) => tv.evaluate((o) => window.__encoreTVNative(JSON.stringify({ type: "command", name: "overlay", on: o })), on);
  await overlay(true);
  await tv.waitForSelector("#tv-overlay .tv-ov-row a.vcard");
  await tv.waitForFunction(() => document.activeElement?.matches?.("#tv-overlay .tv-ov-row a.vcard"));
  ok(await tv.evaluate(() => document.body.classList.contains("tv-overlay") && getComputedStyle(document.querySelector("#view")).visibility === "hidden" &&
    /First Video/.test(document.querySelector(".tv-ov-title").textContent) && /Fake Channel/.test(document.querySelector(".tv-ov-sub").textContent)),
    "TV overlay: the video's title and channel over the video (the page itself see-through), the focus on Up next");
  await tv.waitForTimeout(300);
  await tv.screenshot({ path: path.join(process.env.TV_SHOTS || clips, "tv-overlay.png"), omitBackground: true });
  const firstTile = await tv.evaluate(() => document.activeElement.getAttribute("href"));
  await tv.keyboard.press("ArrowRight");
  ok(await tv.evaluate((h) => document.activeElement.matches("#tv-overlay a.vcard") && document.activeElement.getAttribute("href") !== h, firstTile), "TV overlay: right moves along Up next");
  await tv.keyboard.press("ArrowUp");
  ok(await tv.evaluate(() => document.activeElement.closest(".tv-ov-modes") !== null), "TV overlay: up reaches its views (Up next, Queue, About, Comments, Shuffle)");
  await tv.keyboard.press("ArrowUp");
  ok(await tv.evaluate(() => document.activeElement.closest(".tv-ov-actions") !== null), "TV overlay: up again reaches the buttons (like, subscribe, Watch later, channel, more)");
  await tv.keyboard.press("ArrowLeft"); await tv.keyboard.press("ArrowLeft"); await tv.keyboard.press("ArrowLeft"); await tv.keyboard.press("ArrowLeft");
  ok(await tv.evaluate(() => document.activeElement.dataset.ov === "like"), "TV overlay: left stays inside the panel");
  await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => document.querySelector('[data-ov="like"]')?.getAttribute("aria-pressed") === "true" && document.activeElement?.dataset.ov === "like");
  ok(true, "TV overlay: Like works, and the focus stays on it");
  await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => document.querySelector('[data-ov="like"]')?.getAttribute("aria-pressed") === "false");
  await tv.keyboard.press("ArrowUp");
  await tv.waitForFunction(() => !document.body.classList.contains("tv-overlay") && window.__fake.log.at(-1)[0] === "closeOverlay");
  ok(true, "TV overlay: up above the buttons goes back to the video (tells the app)");
  await overlay(true);
  await tv.waitForSelector('#tv-overlay [data-ov="mode:comments"]');
  await tv.click('#tv-overlay [data-ov="mode:comments"]');
  await tv.waitForSelector("#tv-overlay .tv-ov-scroll .comment");
  ok(await tv.evaluate(() => document.activeElement.matches(".comment") && !!document.querySelector('#tv-overlay [data-ov="cm-more"]')), "Comments in the panel: the focus on the first, more to load");
  await tv.click('#tv-overlay [data-ov="cm-more"]');
  await tv.waitForFunction(() => document.querySelectorAll("#tv-overlay .comment").length === 55);
  ok(true, "Comments in the panel: More loads the rest");
  await tv.click('#tv-overlay .comment[data-cid="c1"]');
  await tv.waitForFunction(() => document.querySelectorAll('#tv-overlay .comment[data-cid="c1"] + .cm-replies .comment').length === 3);
  ok(true, "Comments in the panel: OK on a comment opens its replies under it");
  await tv.click('#tv-overlay .comment[data-cid="c1"]');
  await tv.waitForFunction(() => !document.querySelector("#tv-overlay .cm-replies"));
  ok(true, "Comments in the panel: and again closes them");
  ok(await tv.evaluate(() => document.querySelector("#tv-overlay").classList.contains("side")), "Comments in the panel: they sit on the side");
  await tv.focus('#tv-overlay .comment[data-cid="c3"]');
  await tv.keyboard.press("ArrowLeft");
  await tv.waitForFunction(() => !document.body.classList.contains("tv-overlay") && window.__fake.log.at(-1)[0] === "closeOverlay");
  ok(true, "Comments in the panel: Left goes back to the video");
  await overlay(true);
  await tv.waitForSelector('#tv-overlay [data-ov="mode:comments"]');
  await tv.click('#tv-overlay [data-ov="mode:comments"]');
  await tv.waitForSelector("#tv-overlay .tv-ov-scroll .comment");
  await tv.click('#tv-overlay [data-ov="mode:upnext"]');
  await tv.waitForSelector('#tv-overlay [data-ov="more"]');
  await tv.focus('#tv-overlay [data-ov="more"]'); await tv.keyboard.press("Enter");
  await tv.waitForSelector("#menu:not([hidden])");
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
  await tv.waitForFunction(() => document.querySelector("#menu").hidden);
  ok(await tv.evaluate(() => document.body.classList.contains("tv-overlay") && location.hash.startsWith("#/watch/vvvvvvvvvv1")), "TV overlay: Back closes its menu first");
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
  await tv.waitForFunction(() => !document.body.classList.contains("tv-overlay"));
  ok(await tv.evaluate(() => location.hash.startsWith("#/watch/vvvvvvvvvv1")), "TV overlay: then Back closes the panel, still watching");
  // (the 6-second clip held: on a busy machine it ended inside the count, and the next video drew the panel again)
  await tv.evaluate(() => { window.__fake.P.hold = true; window.__ovDraws = 0; new MutationObserver(() => window.__ovDraws++).observe(document.querySelector("#tv-overlay"), { childList: true }); });
  await overlay(true);
  await tv.waitForFunction(() => document.activeElement?.matches?.("#tv-overlay .tv-ov-row a.vcard"));
  await sleep(1200);
  ok(await tv.evaluate(() => window.__ovDraws === 1), "TV overlay: Up next comes up once (drawn once, not a placeholder and then the row)");
  await tv.evaluate(() => { window.__fake.P.hold = false; });
  const pick = await tv.evaluate(() => document.activeElement.getAttribute("href").match(/#\/watch\/([^?]+)/)[1]);
  const hist = await tv.evaluate(() => history.length);
  await tv.keyboard.press("Enter");
  await tv.waitForFunction((id) => window.__fake.log.some((l) => l[0] === "play" && l[1].id === id), pick, { timeout: 15000 });
  ok(await tv.evaluate(() => !document.body.classList.contains("tv-overlay")), "TV overlay: picking from Up next plays it, back to the video");
  ok(await tv.evaluate((h) => history.length === h, hist), "TV: the next video takes the last one's place, so Back goes home, not to the video before");
  // holding OK on an Up next video (the app says so: some WebViews don't pass the hold on): its menu
  await tv.waitForFunction((id) => location.hash.startsWith(`#/watch/${id}`), pick);
  await overlay(true);
  await tv.waitForFunction(() => document.activeElement?.matches?.("#tv-overlay .tv-ov-row a.vcard"));
  const unwanted = await tv.evaluate(() => document.activeElement.getAttribute("href").match(/#\/watch\/([^?]+)/)[1]);
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "hold" })));
  await tv.waitForSelector("#menu:not([hidden])");
  const items = await tv.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
  ok(["Not interested", "Go to channel"].every((t) => items.includes(t)) && items.some((t) => /Watch later/.test(t)) && items.some((t) => t.startsWith("Don't recommend")),
    "TV overlay: holding OK on Up next: its menu (channel, Not interested, Don't recommend the channel, Watch later...) " + items.join("/"));
  await tv.click('#menu .menu-item:has-text("Not interested")');
  await tv.waitForFunction((id) => ![...document.querySelectorAll("#tv-overlay a.vcard")].some((a) => !a.hidden && a.getAttribute("href").startsWith(`#/watch/${id}`)), unwanted);
  const hid = await (await tv.request.get(BASE + "/api/tv/hidden")).json();
  const rel = await (await tv.request.get(BASE + `/api/tv/related/${pick}`)).json();
  ok(hid.video.some((x) => x.id === unwanted) && !rel.items.some((x) => x.id === unwanted), "Not interested: gone from Up next, now and next time (and from For you)");
  await tv.request.post(BASE + "/api/tv/hidden", { data: { video: { id: unwanted }, on: false } });
  // the app's buttons: About (description), Comments, Queue in the same panel; Shuffle for Up next
  const act = (w) => tv.evaluate((x) => window.__encoreTVNative(JSON.stringify({ type: "command", name: "action", what: x })), w);
  await act("info");
  await tv.waitForFunction(() => document.querySelector('#tv-overlay [data-ov="mode:info"]')?.classList.contains("active") && document.activeElement?.closest?.(".tv-ov-scroll"));
  ok(/About/.test(await tv.textContent("#tv-overlay .tv-ov-scroll")), "About: the description in the panel, the focus on it");
  await act("ccstyle");
  await tv.waitForSelector('#menu:not([hidden]) [data-cc="size"]');
  ok(true, "the app's CC → Caption style: the style settings over the video");
  await tv.keyboard.press("Escape");
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "ccpos", x: 0.4, y: 0.3 })));
  ok(await tv.evaluate(() => { const c = JSON.parse(localStorage.getItem("tv.cc")); return c.pos === "custom" && c.x === 0.4 && c.y === 0.3; }), "the app's Move captions: kept on the page too (Account shows it)");
  await act("comments");
  await tv.waitForSelector("#tv-overlay .tv-ov-scroll .comment, #tv-overlay .tv-ov-scroll .tv-ov-note");
  const hasCm = await tv.evaluate(() => !!document.querySelector("#tv-overlay .comment"));
  ok(await tv.evaluate(() => !!document.activeElement.closest(".tv-ov-scroll")), "Comments: in the panel (" + (hasCm ? "comments" : "this one has none") + "), the focus on them");
  if (hasCm && await tv.$('#tv-overlay [data-ov="cm-more"]')) {
    const n = await tv.$$eval("#tv-overlay .comment", (c) => c.length);
    await tv.click('#tv-overlay [data-ov="cm-more"]');
    await tv.waitForFunction((k) => document.querySelectorAll("#tv-overlay .comment").length > k, n);
    ok(true, "Comments: More loads the next ones");
  }
  await act("queue");
  await tv.waitForFunction(() => document.querySelector('#tv-overlay [data-ov="mode:queue"]')?.classList.contains("active"));
  ok(/Nothing queued|vcard/.test(await tv.innerHTML("#tv-overlay")), "Queue: what's queued (or how to queue)");
  await tv.click('#tv-overlay [data-ov="mode:upnext"]');
  const before = await tv.$$eval("#tv-overlay .tv-ov-row a.vcard", (a) => a.map((x) => x.getAttribute("href").split("?")[0]).join());
  await tv.evaluate(() => { window.__rnd = Math.random; Math.random = () => 0; });   // (a fixed "random": every shuffle moves things)
  await act("shuffle");
  await tv.waitForFunction(() => Player.shuffled && window.__fake.log.filter((l) => l[0] === "meta").at(-1)[1].shuffle === true);
  const after = await tv.$$eval("#tv-overlay .tv-ov-row a.vcard", (a) => a.map((x) => x.getAttribute("href").split("?")[0]).join());
  ok(before.split(",").sort().join() === after.split(",").sort().join(), "Shuffle: the same videos up next (in a random order), the app's button shows it");
  ok(before.split(",").length < 2 || before !== after, "Shuffle: the order up next really changes (the list you started from too, not only the suggestions)");
  await act("shuffle");
  await tv.waitForFunction(() => !Player.shuffled);
  const restored = await tv.waitForFunction((b) => [...document.querySelectorAll("#tv-overlay .tv-ov-row a.vcard")].map((x) => x.getAttribute("href").split("?")[0]).join() === b, before, { timeout: 4000 }).then(() => true, () => false);
  ok(restored, "Shuffle off: Up next is back in its first order");
  await tv.evaluate(() => { Math.random = window.__rnd; });
  // the panel's own Hide watched switch, note and Show
  await tv.evaluate(() => {   // (what the earlier parts played counts as seen already; one more if there is one)
    Player.setHideWatched(true);
    const c = [...Player.ahead(), ...Player.related()].find((x) => x.type === "video" && !x.live && x.id !== Player.current.id);
    if (c) Seen.add(c.id);
    Overlay.redrawUpNext();
  });
  ok(await tv.evaluate(() => !!document.querySelector('#tv-overlay [data-ov="showw"]') && !!document.querySelector('#tv-overlay [data-ov="hidew"]')), "TV panel: a watched video is left out of Up next, with a note, Show and a Hide watched switch");
  await tv.click('#tv-overlay [data-ov="showw"]');
  ok(await tv.evaluate(() => !document.querySelector('#tv-overlay [data-ov="showw"]') && !Player.hideWatched), "TV panel: Show brings them back");
  await tv.evaluate(async () => { Player.setHideWatched(true); await Seen.load(); Overlay.redrawUpNext(); });
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
  await tv.waitForFunction(() => !document.body.classList.contains("tv-overlay"));
  // Back to browse while it plays: the corner shows what's playing (a picture: the app draws the
  // video itself), and the side menu has a way back to it
  await tv.evaluate(() => { location.hash = "#/"; });
  await tv.waitForSelector("#home-more .grid .vcard");
  await tv.waitForFunction(() => !document.querySelector("#nav-now").classList.contains("idle") && !document.querySelector("#dock").hidden, null, { timeout: 5000 }).catch(() => {});
  ok(await tv.evaluate(() => !document.querySelector("#nav-now").classList.contains("idle") && !!document.querySelector("#dock-title").textContent),
    "browsing while it plays: the chip says what plays, and Playing in the side menu is lit");
  ok(await tv.evaluate(() => !document.querySelector('#home-more [data-row="spotlight"]')), "the TV with its focus pane: no Spotlight banner on Home (the pane does its job)");
  await tv.focus('.side-nav a[data-nav="home"]'); await tv.keyboard.press("ArrowRight");
  ok(await tv.evaluate(() => !!document.activeElement.closest("#view .grid") && ["live", "subs", "foryou", "later"].includes(document.activeElement.closest("[data-row]")?.dataset.row)),
    "right from the side menu goes to the page's first videos (Home: its first YouTube row), not its search box");
  // the focus pane (10-foot): the top of the screen shows the card you're on
  await tv.waitForFunction(() => document.body.classList.contains("fp-on") && document.querySelector("#focus-pane .fp-title")?.textContent
    && document.querySelector("#focus-pane .fp-title").textContent === document.activeElement.querySelector(".v-title")?.textContent, null, { timeout: 5000 }).catch(() => {});
  ok(await tv.evaluate(() => document.querySelector("#focus-pane .fp-title").textContent === document.activeElement.querySelector(".v-title")?.textContent
    && getComputedStyle(document.querySelector("#focus-pane")).display === "block"), "focus pane: the card you're on, at the top of the TV's screen");
  await tv.evaluate(() => [...document.querySelectorAll("#home-more .grid")].find((g) => g.querySelectorAll(".vcard").length > 1)?.querySelector(".vcard").focus());   // (a row of 2 or more)
  await sleep(300);
  await tv.keyboard.press("ArrowRight");
  await sleep(300);
  ok(await tv.evaluate(() => document.activeElement.matches(".vcard") && document.querySelector("#focus-pane .fp-title").textContent === document.activeElement.querySelector(".v-title")?.textContent),
    "focus pane: it follows the remote");
  for (const k of ["ArrowDown", "ArrowDown", "ArrowUp"]) { await tv.keyboard.press(k); await sleep(250); }
  const under = await tv.evaluate(() => {
    const p = document.querySelector("#focus-pane").getBoundingClientRect(), m = document.querySelector("main").getBoundingClientRect();
    const a = document.activeElement.closest("#view") ? document.activeElement.getBoundingClientRect() : null;
    const h = document.activeElement.closest(".home-row")?.querySelector("h2")?.getBoundingClientRect();
    return { pane: Math.round(p.bottom), main: Math.round(m.top), card: a && Math.round(a.top), heading: h ? Math.round(h.top) : null };
  });
  ok(under.main >= under.pane - 1 && (under.card == null || under.card >= under.pane - 1) && (under.heading == null || under.heading >= under.main - 1),
    "focus pane: the page scrolls below it, nothing slides under it (the owner's photo) " + JSON.stringify(under));
  await shot(tv, "tv-focus-pane");
  {   // holding OK on anything with its own menu (an anime's episode): it's asked for its menu; a press still clicks it
    const r = await tv.evaluate(() => {
      const b = document.createElement("button"); b.id = "hold-test"; b.dataset.hold = ""; b.textContent = "Hold me";
      window.__hold = { holds: 0, clicks: 0 };
      b.addEventListener("hold", () => window.__hold.holds++); b.addEventListener("click", () => window.__hold.clicks++);
      document.querySelector("#view").prepend(b); b.focus();
      return document.activeElement === b;
    });
    await tv.keyboard.down("Enter"); await sleep(800); await tv.keyboard.up("Enter");
    await tv.keyboard.press("Enter"); await sleep(200);
    const h = await tv.evaluate(() => { document.querySelector("#hold-test")?.remove(); return window.__hold; });
    ok(r && h.holds === 1 && h.clicks === 1, "TV: holding OK on an anime's episode (anything with its own menu) opens its menu; a press still plays it " + JSON.stringify(h));
  }
  await tv.focus("#home-edit");
  await sleep(300);
  ok(await tv.evaluate(() => document.querySelector("#focus-pane .fp-title").textContent === document.querySelector("#view h1").textContent.trim()
    && !document.querySelector("#focus-pane .fp-meta").textContent && !document.querySelector("#focus-pane .fp-art").style.backgroundImage),
    "focus pane: off the cards (a button), the page's name, not the last card's details (the owner's photo)");
  await tv.evaluate(() => { const c = [...document.querySelectorAll("#home-more .home-row a")].at(-1); c.focus(); c.scrollIntoView({ block: "center" }); });   // (Home's last row: anime airing, here)
  await tv.keyboard.press("ArrowDown");
  ok(await tv.evaluate(() => document.activeElement?.id === "home-edit"), "down from Home's last row: Edit Home");
  await tv.keyboard.press("ArrowDown");
  ok(await tv.evaluate(() => !document.activeElement.closest("#dock")), "down past the bottom of the page doesn't fall into the mini-player (the QA report's B5)");
  await tv.evaluate(() => document.querySelector("#home-more .grid .vcard")?.focus());
  for (let i = 0; i < 8 && !(await tv.evaluate(() => document.activeElement?.id === "dock-open")); i++) await tv.keyboard.press("ArrowUp");
  ok(await tv.evaluate(() => document.activeElement?.id === "dock-open"), "up past the page's top row reaches the mini-player's chip");
  await shot(tv, "tv-browse-playing");
  await tv.focus("#nav-now"); await tv.keyboard.press("Enter");
  await tv.waitForFunction((id) => location.hash.startsWith(`#/watch/${id}`) && window.__fake.P.shown === true, pick);
  ok(true, "Playing in the side menu: back to the video");
  // the corner player's ✕ with the remote: the remote back on the card it was on (it went to the logo: the box test, 2026-11-05)
  await tv.evaluate(() => { location.hash = "#/"; });
  await tv.waitForSelector("#home-more .grid .vcard");
  await tv.waitForFunction(() => !document.querySelector("#dock").hidden);
  const onCard = await tv.evaluate(() => { const c = document.querySelector("#home-more .grid .vcard"); c.focus(); return c.getAttribute("href"); });
  await tv.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "dock" })));
  await tv.keyboard.press("ArrowRight"); await tv.keyboard.press("ArrowRight"); await tv.keyboard.press("ArrowRight");
  await tv.keyboard.press("Enter");
  await tv.waitForFunction(() => document.querySelector("#dock").hidden);
  await tv.waitForFunction((h) => document.activeElement?.getAttribute("href") === h, onCard, { timeout: 3000 }).catch(() => {});
  ok(await tv.evaluate((h) => document.activeElement?.getAttribute("href") === h, onCard), "the corner player's ✕: the remote back on the card it was on, not the logo");

  await tv.goto(BASE + "/#/");
  await tv.waitForSelector(".grid .vcard");
  await shot(tv, "tv-home");
  await tv.click("#home-search [data-voice]");
  await tv.waitForFunction(() => location.hash === "#/search?s=yt&q=lofi%20beats");
  ok(true, "voice search: the mic button, then the words are searched");
  // the server restarts (an update) while a video plays: the page keeps trying, then carries on
  // (the app itself playing it, 2 s in: tv.goto("/#/") was only a hash change, so the video before played on, and an
  // older play of this one was in the log; its clock passed the wait while this one was still being looked up)
  await tv.evaluate(() => { window.__fake.log.length = 0; location.hash = "#/watch/vvvvvvvvvv1"; });
  await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1") && Player.current?.id === "vvvvvvvvvv1"
    && window.__fake.P.id === "vvvvvvvvvv1" && window.__fake.P.pos >= 2.2 && Player.engine.time >= 2.2 && !Player.engine.paused, null, { timeout: 20000 });
  await tv.evaluate(() => { window.__fake.P.hold = true;
    window.__realFetch = window.fetch; window.fetch = (u, o) => (/\/api\/|\/healthz/.test(String(u)) ? Promise.reject(new TypeError("Failed to fetch")) : window.__realFetch(u, o));
    window.__fake.log.length = 0;
    window.__encoreTVNative(JSON.stringify({ type: "error", id: "vvvvvvvvvv1", message: "Source error: connection refused" })); });
  await tv.waitForFunction(() => /Lost the connection to your server/.test(document.querySelector("#stage-msg")?.textContent || ""), null, { timeout: 30000 });
  ok(await tv.evaluate(() => window.__fake.log.some((l) => l[0] === "showVideo" && l[1] === false)), "server away: the page says so (out of the app's video view), and keeps trying");
  await tv.evaluate(() => { window.fetch = window.__realFetch; });
  await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1"), null, { timeout: 30000 });
  ok(await tv.evaluate(() => window.__fake.log.find((l) => l[0] === "play")[1].startMs >= 2000), "server back: the video carries on from where it was");
  {   // a player error that isn't the connection, in the app: the page shows it, out of the app's video view (the UI audit:
    // the message and Try again were written under the video, which covered them)
    const err = () => tv.evaluate(() => { window.__fake.log.length = 0;
      window.__encoreTVNative(JSON.stringify({ type: "error", id: "vvvvvvvvvv1", message: "Decoder failed: video/av01" })); });
    await err();   // (the first: tried again by itself)
    await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1"), null, { timeout: 20000 });
    await sleep(300);
    await err();
    await tv.waitForFunction(() => /Decoder failed/.test(document.querySelector("#stage-msg")?.textContent || ""), null, { timeout: 20000 });
    await tv.waitForFunction(() => document.activeElement?.id === "stage-retry");
    ok(await tv.evaluate(() => window.__fake.log.some((l) => l[0] === "showVideo" && l[1] === false)
      && document.querySelector("#stage-retry").getBoundingClientRect().height > 0),
      "a player error in the app: the page shows it (out of the app's video view, its slot shown), the remote on Try again");
    await tv.evaluate(() => { window.__fake.log.length = 0; });
    await tv.keyboard.press("Enter");
    await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1")
      && window.__fake.log.some((l) => l[0] === "showVideo" && l[1] === true), null, { timeout: 20000 });
    ok(await tv.evaluate(() => document.querySelector("#stage-msg").hidden && !document.body.classList.contains("stage-said")),
      "and Try again: the video again, the message gone");
  }
  const tvc = await tctx.newPage();
  const inRowP = (pg, title, sel) => pg.evaluate(([t, q]) => !![...document.querySelectorAll(".tvc-row")].find((r) => r.querySelector(".tvc-h").textContent.trim() === t)?.querySelector(q), [title, sel]);
  const focusInP = (pg, title, sel) => pg.evaluate(([t, q]) => [...document.querySelectorAll(".tvc-row")].find((r) => r.querySelector(".tvc-h").textContent.trim() === t).querySelector(q).focus(), [title, sel]);
  // Profiles & server, and Server stats, on the TV the same way: rows of cards (a page of its own: the steps above run on the clock of the video playing there)
  await tvc.goto(BASE + "/#/admin");
  await tvc.waitForSelector(".tvc-root .tvc-card");
  ok(await tvc.$('.tvc-card[aria-label^="viewer · Reset password"]') && await inRowP(tvc, "Discover and For you: TMDB", '.tvc-card[data-ctl="tmdb_region"]'),
    "TV Profiles & server: cards for each profile and each server setting");
  tvc.once("dialog", (d) => d.accept("gb"));
  await tvc.focus('.tvc-card[data-ctl="tmdb_region"]'); await tvc.keyboard.press("Enter");
  await tvc.waitForFunction(() => /gb/.test(document.querySelector('.tvc-card[data-ctl="tmdb_region"]')?.textContent || ""));
  await focusInP(tvc, "Discover and For you: TMDB", '.tvc-card[aria-label^="Save changes"]'); await tvc.keyboard.press("Enter");
  await waitFor(tvc, () => fetch("/api/admin/settings").then((r) => r.json()).then((d) => d.settings.tmdb_region === "GB"));
  ok(true, "TV Profiles & server: a setting's text card, then its Save card: saved");
  await tvc.evaluate(() => fetch("/api/admin/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tmdb_region: "US" }) }));
  await shot(tvc, "tv-admin-cards");
  await tvc.goto(BASE + "/#/admin/stats");
  await tvc.waitForFunction(() => [...document.querySelectorAll(".tvc-row")].some((r) => r.querySelector(".tvc-h").textContent.trim() === "Health" && r.querySelector(".tvc-stat"))
    && [...document.querySelectorAll(".tvc-row")].some((r) => r.querySelector(".tvc-h").textContent.trim() === "Speed tests" && r.querySelector(".tvc-open")));
  await focusInP(tvc, "Speed tests", ".tvc-open"); await tvc.keyboard.press("Enter");
  await tvc.waitForSelector("#tvc-sheet:not([hidden])");
  ok(/Speed tests/.test(await tvc.textContent("#tvc-sheet")), "TV Server stats: numbers as cards, and a topic (Speed tests, Bandwidth…) opens full screen");
  await tvc.keyboard.press("Escape");
  await tvc.waitForFunction(() => document.querySelector("#tvc-sheet").hidden);
  await shot(tvc, "tv-stats-cards");

  // More with the remote (the owner's report: the focus jumped to the top left): it stays on the list, on the first new one
  const tvm = await tctx.newPage();
  await tvm.goto(BASE + "/#/channel/@fake");
  await tvm.waitForFunction(() => document.querySelectorAll("#ch-items .vcard").length === 60);
  await tvm.evaluate(() => { const c = document.querySelectorAll("#ch-items .vcard")[59]; c.focus(); c.scrollIntoView({ block: "center" }); });
  await tvm.waitForFunction(() => document.querySelectorAll("#ch-items .vcard").length === 120, null, { timeout: 15000 });
  await sleep(400);
  ok(await tvm.evaluate(() => document.activeElement === document.querySelectorAll("#ch-items .vcard")[59]),
    "TV More: the next videos load by themselves near the end, and the focus stays where it was");
  // a failed page: the button comes back, and pressing it keeps the focus on the list (the first new one)
  await tvm.evaluate(() => { window.__realApi = api; api = (u, o) => /\/channel\//.test(u) && /page=3/.test(u) ? Promise.reject(new Error("YouTube took too long")) : window.__realApi(u, o); });
  await tvm.evaluate(() => { const c = document.querySelectorAll("#ch-items .vcard")[119]; c.focus(); c.scrollIntoView({ block: "center" }); });
  await tvm.waitForFunction(() => document.querySelector("#ch-more")?.offsetParent !== null, null, { timeout: 15000 });
  await tvm.evaluate(() => { api = window.__realApi; });
  await tvm.focus("#ch-more"); await tvm.keyboard.press("Enter");
  await tvm.waitForFunction(() => { const c = document.querySelectorAll("#ch-items .vcard")[120], a = document.activeElement;
    return !!c && (a === c || c.contains(a)); }, null, { timeout: 15000 });
  ok(true, "TV More: after a failed page the button's back, and pressing it puts the focus on the first new video");
  await tvm.close();

  await tctx.close();

  // --- HDR: an app whose screen and decoder take HDR10 asks for it; the player's gear and Account switch it
  const hctx2 = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
  await hctx2.addInitScript(FAKE);
  await hctx2.addInitScript(() => { const b = window.EncoreTVAndroid; b.isTV = () => true; b.decoders = () => "vp9hdr:2160p60,vp9:2160p60,h264:1080p60,opus";
    b.setVideoInfo = (j) => window.__fake.log.push(["info", JSON.parse(j)]); });
  const hd = await hctx2.newPage();
  await hd.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await hd.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 15000 });
  ok(await hd.evaluate(() => window.__fake.log.find((l) => l[0] === "play")[1].url.includes("k=vp9hdr%3A2160p60")), "HDR: an HDR10 screen and decoder get the HDR copy (VP9 profile 2, 4K60)");
  ok(await hd.evaluate(() => { const i = window.__fake.log.find((l) => l[0] === "info")[1].hdr; return i.available === true && i.on === true; }), "HDR: the app's player is told (for its HDR switch)");
  await hd.evaluate(() => { window.__fake.P.pos = 2; });
  await hd.waitForFunction(() => Player.engine.time >= 1.5);   // the app has said where it is
  await hd.evaluate(() => { window.__fake.log.length = 0; window.__encoreTVNative(JSON.stringify({ type: "hdr", on: false })); });
  await hd.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 15000 });
  const again = await hd.evaluate(() => window.__fake.log.find((l) => l[0] === "play")[1]);
  ok(again.id === "vvvvvvvvvv1" && again.url.includes("k=vp9%3A2160p60") && again.startMs >= 1500, "HDR switch on the player: off, the same video again in SDR from where it was");
  await hd.goto(BASE + "/#/account");
  await hd.waitForSelector('.tvc-card[data-ctl="acc-hdr"]');
  ok(!(await hd.isChecked("#acc-hdr")) && /Off/.test(await hd.textContent('.tvc-card[data-ctl="acc-hdr"]')), "HDR: Account shows the player's choice (its card)");
  await hd.focus('.tvc-card[data-ctl="acc-hdr"]'); await hd.keyboard.press("Enter");
  await hd.waitForFunction(() => document.querySelector("#acc-hdr").checked);
  ok(true, "HDR: switched back on with the remote (its card)");
  await hd.evaluate(() => { window.__fake.log.length = 0; });
  await hd.goto(BASE + "/#/watch/ffffffffff1");
  await hd.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 15000 });
  ok(await hd.evaluate(() => window.__fake.log.find((l) => l[0] === "play")[1].url.includes("k=vp9hdr")), "HDR on: the next video in HDR");
  await hctx2.close();
  const nctx = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
  await nctx.addInitScript(FAKE);
  const nh = await nctx.newPage();
  await nh.goto(BASE + "/#/account"); await nh.waitForSelector("#acc-layout", { state: "attached" });
  ok(!(await nh.$("#acc-hdr")), "HDR: no switch where the app doesn't say HDR works");
  await nctx.close();

  // --- cast to a Chromecast (the app on a phone): the page runs the list, the remote page drives it
  const ccx = await browser.newContext({ viewport: { width: 400, height: 800 }, storageState: await ctx.storageState() });
  await ccx.addInitScript(FAKE);
  const cc = await ccx.newPage();
  cc.on("pageerror", (e) => console.log("CC PAGE ERROR:", e.message, (e.stack || "").split("\n").slice(0, 8).join(" <- ")));
  await cc.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await cc.waitForSelector("#w-cast", { timeout: 20000 });
  await cc.evaluate(() => Queue.add({ id: "ffffffffff1", title: "Flaky Video", channel: { name: "Fake Channel" }, duration: 6, thumb: "" }));
  await cc.click("#w-cast");
  await cc.click('#menu .menu-item:has-text("Chromecast")');
  await cc.waitForFunction(() => window.__fake.log.some((l) => l[0] === "castLoad"), null, { timeout: 15000 });
  const cv = await cc.evaluate(() => window.__fake.log.find((l) => l[0] === "castLoad")[1]);
  ok(/\/api\/cast\/\d+\.vvvvvvvvvv1\.\d{10}\.[A-Za-z0-9_-]{22}\/tv\/manifest\.mpd/.test(cv.url) && cv.mime === "application/dash+xml" && cv.video === true && cv.title === "First Video",
    "Chromecast: the video goes as a signed manifest link, with its title (" + cv.url.slice(-60) + ")");
  await cc.waitForFunction(() => location.hash === "#/remote/chromecast", null, { timeout: 10000 }).catch(async () => { throw new Error("hash is " + await cc.evaluate(() => location.hash)); });
  await cc.waitForFunction(() => document.querySelector("#r-title")?.textContent === "First Video", null, { timeout: 10000 }).catch(async () => { throw new Error("remote shows: " + await cc.evaluate(() => "title=" + document.querySelector("#r-title")?.textContent + " state=" + JSON.stringify(Cast.state).slice(0,200) + " | hash=" + location.hash + " | castbar hidden=" + document.querySelector("#castbar").hidden)); });
  ok(await cc.evaluate(() => window.__fake.log.some((l) => l[0] === "stop")), "the phone's own player stops, the remote page shows the Chromecast's video");
  await cc.evaluate(() => window.__castState("playing", 4, 120));
  await cc.waitForFunction(() => document.querySelector("#r-pos").textContent === "0:04" && document.querySelector("#r-vol").textContent === "Volume 50", null, { timeout: 5000 });
  ok(true, "the remote follows the Chromecast (time, volume)");
  await cc.click("#r-play");
  ok((await cc.evaluate(() => window.__fake.log)).some((l) => l[0] === "castPause"), "pause goes to the Chromecast");
  await cc.evaluate(() => window.__castState("paused", 4, 120));
  const ccLoads = () => cc.evaluate(() => window.__fake.log.filter((l) => l[0] === "castLoad").length);
  // subtitles and the Chromecast's own queue (the app closed: it moves on by itself)
  ok(cv.captions?.length === 2 && cv.captions[0].lang === "en" && /\/tv\/captions\/0\.vtt$/.test(cv.captions[0].url), "Chromecast: the link's subtitles go with the video");
  ok(cv.next?.length === 1 && cv.next[0].title === "Flaky Video", "Chromecast: the next video in the queue goes to it too, so it moves on by itself");
  await cc.click("#r-cc");
  await cc.click('#menu .menu-item:has-text("English")');
  ok(await cc.evaluate((id) => window.__fake.log.some((l) => l[0] === "castCaptions" && l[1] === id), cv.captions[0].id), "Chromecast: Subtitles picks a track");
  const n1 = await ccLoads();
  await cc.evaluate((u) => window.__castState("playing", 0, 6, false, u), cv.next[0].url);
  await cc.waitForFunction(() => document.querySelector("#r-title")?.textContent === "Flaky Video", null, { timeout: 10000 });
  ok(await ccLoads() === n1, "Chromecast: when it moves on by itself, the remote follows (nothing sent again)");
  await cc.evaluate(() => window.__castState("idle", 6, 6, true));
  await cc.waitForFunction(() => /end of the list/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 10000 });
  ok(await ccLoads() === n1, "Chromecast: and the end of the list is the end");
  await cc.click("#r-stop");
  await cc.waitForFunction(() => document.querySelector("#castbar").hidden, null, { timeout: 10000 });
  ok((await cc.evaluate(() => window.__fake.log)).some((l) => l[0] === "castEnd"), "Stop casting ends the Chromecast session");
  await ccx.close();
  // Leave it playing: the phone lets go of the Chromecast without stopping it
  const lx = await browser.newContext({ viewport: { width: 400, height: 800 }, storageState: await ctx.storageState() });
  await lx.addInitScript(FAKE);
  const lp = await lx.newPage();
  await lp.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await lp.waitForSelector("#w-cast", { timeout: 20000 });
  await lp.click("#w-cast");
  await lp.click('#menu .menu-item:has-text("Chromecast")');
  await lp.waitForFunction(() => location.hash === "#/remote/chromecast", null, { timeout: 15000 });
  await lp.click("#r-leave");
  await lp.waitForFunction(() => document.querySelector("#castbar").hidden && !location.hash.startsWith("#/remote/"), null, { timeout: 10000 });
  const lg = await lp.evaluate(() => window.__fake.log.map((l) => l[0]));
  ok(!lg.includes("castEnd") && !lg.includes("castPause"), "Leave it playing: the phone is free, the Chromecast isn't stopped");
  await lx.close();

  // --- cast: a phone sends the video to the TV (same profile), then drives it from a remote
  const cctx = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
  await cctx.addInitScript(FAKE);
  await cctx.addInitScript(() => { try { if (!sessionStorage.getItem("idset")) { localStorage.setItem("tv.screenId", JSON.stringify("livingroomtv0001")); sessionStorage.setItem("idset", "1"); } } catch { /* fine */ }
    window.__isTV = true; const b = window.EncoreTVAndroid; b.isTV = () => true; b.deviceName = () => "Living room TV";
    b.volume = () => 30; b.setVolume = (l) => window.__fake.log.push(["volume", l]); });
  const tvp = await cctx.newPage();
  await tvp.goto(BASE + "/#/watch/ffffffffff1");   // the TV is playing something of its own
  await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "ffffffffff1"), null, { timeout: 15000 });
  await tvp.waitForFunction(() => Player.engine.time >= 2.2);
  await tvp.evaluate(() => { window.__fake.P.hold = true; });   // (stops its clock: it stays there)
  const pctx = await browser.newContext({ viewport: { width: 400, height: 800 }, isMobile: true, hasTouch: true, storageState: await ctx.storageState() });
  const phone = await pctx.newPage();
  await phone.goto(BASE + "/#/watch/vvvvvvvvvv1");
  await phone.waitForSelector("#w-cast");
  await phone.waitForFunction(() => document.querySelector("#video").currentTime > 0.5, null, { timeout: 20000 });
  ok(await phone.evaluate(() => document.documentElement.scrollWidth <= 401 && innerWidth === 400), "phone watch page: nothing wider than the screen");
  await phone.click("#w-cast");
  // (the earlier TV page may still be listed for a few seconds: the server notices it's gone at its next ping)
  await phone.waitForSelector("#menu:not([hidden])", { timeout: 10000 });
  ok(/Living room TV · Playing: Flaky Video/.test(await phone.textContent("#menu")), "cast: each screen says what it's playing (" + (await phone.textContent("#menu")).trim() + ")");
  await phone.click("#menu .menu-item >> text=Living room TV");
  await phone.waitForFunction(() => /is playing “Flaky Video”/.test(document.querySelector("#menu .menu-title")?.textContent || ""), null, { timeout: 5000 });
  ok(/Keep it, and control it/.test(await phone.textContent("#menu")), "cast: the TV's playing something else: play this instead, or keep it and control it");
  await phone.click("#menu .menu-item >> text=instead");
  await phone.waitForFunction(() => location.hash.startsWith("#/remote/"), null, { timeout: 10000 });
  ok(/Living room TV/.test(await phone.textContent(".remote")), "cast: the phone finds the TV (same profile) and opens the remote");
  await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1"), null, { timeout: 10000 });
  ok(await phone.evaluate(() => document.querySelector("#video").paused && document.querySelector("#dock").hidden), "cast: the TV plays it, the phone stops");
  await tvp.evaluate(() => { window.__fake.P.hold = true; });   // (its 6-second clip mustn't end while the remote is tried: a slow run's Pause found it over)
  await phone.waitForFunction(() => document.querySelector("#r-title")?.textContent === "First Video", null, { timeout: 10000 });
  ok(true, "remote: shows what the TV is playing");
  await phone.waitForSelector("#r-marks i", { timeout: 10000 });
  ok(await phone.$$eval("#r-marks i", (m) => m.length >= 2 && m.some((x) => /0, 212, 0|#00d400/i.test(x.style.background))), "remote: SponsorBlock's parts on its bar, in their colours");
  // a Live TV channel on the TV: the remote doesn't ask SponsorBlock about its id (the audit's change 28)
  {
    const asked = [];
    const spy = (r) => { if (/\/api\/tv\/segments\/lt(:|%3A)/i.test(r.url())) asked.push(r.url()); };
    phone.on("request", spy);
    await phone.evaluate(() => { window.__seen = []; window.__seenOff = Cast.on((s) => window.__seen.push(s?.video?.id)); });
    await phone.evaluate(() => api(`/api/tv/screens/${location.hash.split("/")[2]}/state`, { method: "POST",
      body: { video: { id: "lt:1:0123456789ab", name: "Test channel", title: "Test channel" }, playing: true, pos: 0, dur: 0 } }));
    await phone.waitForFunction(() => window.__seen.includes("lt:1:0123456789ab"), null, { timeout: 10000 });   // (the remote drew it)
    await phone.waitForTimeout(700);
    phone.off("request", spy);
    await phone.evaluate(() => window.__seenOff());
    ok(asked.length === 0, "remote: a Live TV channel on the TV isn't looked up on SponsorBlock (" + asked.length + " asked)");
    await phone.waitForFunction(() => document.querySelector("#r-title")?.textContent === "First Video", null, { timeout: 12000 });   // (the TV's next report)
  }
  await shot(phone, "remote");
  await phone.click("#r-play");
  await tvp.waitForFunction(() => window.__fake.log.at(-1)?.[0] === "pause" || window.__fake.log.some((l) => l[0] === "pause"), null, { timeout: 10000 });
  ok(true, "remote: pause on the TV");
  await phone.click("#r-volup");
  await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "volume" && l[1] === 40), null, { timeout: 10000 });
  ok(true, "remote: the TV's volume");
  // the phone app's notification and lock screen while it controls the TV: told what's on, and its Pause / Play
  // reach the TV, also with the PIN lock on and the phone out of sight (controlling a screen counts as use)
  await phone.evaluate(() => { window.__cs = []; window.EncoreTVAndroid = { castState: (j) => window.__cs.push(j === "null" ? null : JSON.parse(j)) }; Cast.draw(); });
  ok(await phone.evaluate(() => window.__cs.at(-1)?.screen === "Living room TV" && window.__cs.at(-1)?.title === "First Video"), "cast: the phone app's notification says what the TV plays, and where");
  await phone.evaluate(() => fetch("/api/lock/pin", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin: "1357" }) }));
  await phone.evaluate(async () => { await PinLock.start(); Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
  await sleep(600);
  ok((await phone.evaluate(async () => (await (await fetch("/api/lock/state")).json()))).locked === false, "PIN lock: a phone controlling a screen doesn't lock when it goes out of sight");
  const resumes = await tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "resume").length);
  await phone.evaluate(() => window.dispatchEvent(new CustomEvent("encore-cast", { detail: { type: "cast", cmd: "resume" } })));   // (the notification's Play)
  await tvp.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "resume").length > n, resumes, { timeout: 10000 });
  ok(true, "the notification's Play, with the phone locked: the TV plays");
  await phone.evaluate(() => window.dispatchEvent(new CustomEvent("encore-cast", { detail: { type: "cast", cmd: "pause" } })));   // (and its Pause)
  await tvp.waitForFunction(() => window.__fake.log.at(-1)?.[0] === "pause", null, { timeout: 10000 });
  ok(await phone.evaluate(() => window.__cs.at(-1)?.playing === false), "the notification's Pause: the TV pauses, and the notification shows Play");
  await tvp.evaluate(() => { window.__fake.P.hold = false; });
  await phone.evaluate(() => { delete document.hidden; delete window.EncoreTVAndroid; return fetch("/api/lock/pin/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ current: "1357" }) }); });
  // Type with your phone: the remote's box. Nothing open on the TV: typing opens its Search, with the words, as you type
  const tvHash = await tvp.evaluate(() => location.hash);
  ok(/Type on Living room TV/.test(await phone.textContent("#r-type-l")), "typing: the remote has a box to type on the TV");
  await phone.fill("#r-text", "cat");
  await tvp.waitForFunction(() => location.hash.startsWith("#/search") && document.querySelector("#page-q")?.value === "cat", null, { timeout: 10000 });
  ok(true, "typing: with nothing open on the TV, the phone's words open its Search, as you type");
  // the TV opens a box (OK on it): the phone's box says which, has what's in it, and is ready to type
  await tvp.focus("#page-q"); await tvp.keyboard.press("Enter");
  await phone.waitForFunction(() => /Typing on Living room TV: Search/.test(document.querySelector("#r-type-l")?.textContent || "") && document.activeElement?.id === "r-text", null, { timeout: 10000 });
  ok(await phone.inputValue("#r-text") === "cat", "typing: the TV opened a box: the phone says which, with what's in it, ready to type");
  await phone.fill("#r-text", "cats");
  await tvp.waitForFunction(() => document.querySelector("#page-q")?.value === "cats", null, { timeout: 10000 });
  ok(true, "typing: letter by letter into the TV's box");
  await phone.press("#r-text", "Enter");
  await tvp.waitForFunction(() => /[?&]q=cats/.test(location.hash), null, { timeout: 10000 });
  ok(true, "typing: Enter on the phone is Enter on the TV (it searches)");
  await phone.waitForFunction(() => /^Type on Living room TV/.test(document.querySelector("#r-type-l")?.textContent || ""), null, { timeout: 10000 });
  ok(true, "typing: the TV's box closed: the phone's box goes back to opening its Search");
  // in the app, the remote not in front: a notification to type into (its reply goes to the TV, with Enter)
  await phone.evaluate(() => { window.__tn = []; window.EncoreTVAndroid = { typeRequest: (j) => window.__tn.push(j === "null" ? null : JSON.parse(j)), typeNotifyOn: () => true };
    Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
  await tvp.waitForSelector("#page-q");
  await tvp.focus("#page-q"); await tvp.keyboard.press("Enter");
  await phone.waitForFunction(() => window.__tn.at(-1)?.label === "Search", null, { timeout: 10000 });
  const tn = await phone.evaluate(() => window.__tn.at(-1));
  ok(tn.screen === "Living room TV" && tn.kind === "search" && tn.field && tn.locked === false, "typing: the phone app's notification: which TV and which box " + JSON.stringify(tn));
  await phone.evaluate((f) => TypeNote.fromApp({ type: "typereply", text: "dogs", field: f }), tn.field);
  await tvp.waitForFunction(() => /[?&]q=dogs/.test(location.hash), null, { timeout: 10000 });
  ok(true, "typing: a reply in the notification types it on the TV, and searches");
  await phone.waitForFunction(() => window.__tn.at(-1) === null, null, { timeout: 10000 });
  ok(true, "typing: the notification goes once the TV's box closes");
  await phone.evaluate(() => { delete document.hidden; delete window.EncoreTVAndroid; });
  await tvp.evaluate((h) => { location.hash = h; }, tvHash);
  // the remote's Previous, the TV's arrows, OK and Back, its Audio and Subtitles (the UI audit's Q8)
  {
    const pad = await phone.evaluate(() => ({ prev: !!document.querySelector("#r-prev"), keys: [...document.querySelectorAll(".remote [data-key]")].map((b) => b.dataset.key).join(","),
      wide: document.documentElement.scrollWidth, row: (() => { const r = [...document.querySelectorAll(".remote-transport button")].map((b) => b.getBoundingClientRect().top); return new Set(r.map(Math.round)).size; })(),
      tracks: [...document.querySelectorAll(".remote [data-tracks]")].map((b) => b.hidden) }));
    ok(pad.prev && pad.keys === "up,left,ok,right,down,back" && pad.wide <= 401 && pad.row === 1 && pad.tracks.every(Boolean),
      "remote (Q8): Previous with the others on one row, the TV's arrows, OK and Back; no Audio or Subtitles for a YouTube video " + JSON.stringify(pad));
    await tvp.evaluate(() => { window.__prev = 0; window.__prevWas = Player.previous; Player.previous = () => { window.__prev++; }; });
    await phone.click("#r-prev");
    await tvp.waitForFunction(() => window.__prev === 1, null, { timeout: 10000 });
    await tvp.evaluate(() => { Player.previous = window.__prevWas; });
    ok(true, "remote (Q8): Previous reaches the TV's player (back to the start, or the one before)");
    // a TV in a browser: the page's own keys; OK clicks what has the focus
    await tvp.evaluate(() => {
      window.__keys = []; window.__clicked = 0;
      document.addEventListener("keydown", (e) => window.__keys.push(e.key), true);
      const b = document.createElement("button"); b.id = "q8-b"; b.textContent = "Q8"; b.onclick = () => { window.__clicked++; };
      document.body.append(b); b.focus();
    });
    await phone.click('.remote [data-key="ok"]');
    await tvp.waitForFunction(() => window.__clicked === 1 && window.__keys.includes("Enter"), null, { timeout: 10000 });
    await phone.click('.remote [data-key="down"]');
    await tvp.waitForFunction(() => window.__keys.includes("ArrowDown"), null, { timeout: 10000 });
    ok(await tvp.evaluate(() => window.__keys.slice(0, 2).join(",") === "Enter,ArrowDown"), "remote (Q8): a TV in a browser: OK clicks what has the focus there, the arrows move it");
    await tvp.evaluate(() => document.querySelector("#q8-b")?.remove());
    // the app on the TV: Android gets the presses (its own remote's: the page, its player and their menus), and the menus
    // (onto the TV's fake app, as the new app adds them: replacing it would make the TV a browser called "TV")
    await tvp.evaluate(() => { window.__rk = []; window.__ot = []; const b = window.EncoreTVAndroid; b.remoteKey = (k) => window.__rk.push(k); b.openTracks = (k) => window.__ot.push(k); });
    await phone.click('.remote [data-key="back"]');
    await phone.click('.remote [data-key="left"]');
    await tvp.waitForFunction(() => window.__rk.join(",") === "back,left", null, { timeout: 10000 });
    ok(true, "remote (Q8): the TV app: Back and the arrows go to Android as its own remote's");
    await phone.evaluate(() => Cast.cmd({ cmd: "tracks", kind: "audio" }));
    await tvp.waitForFunction(() => /for a movie or an episode/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 10000 });
    ok(await tvp.evaluate(() => !window.__ot.length), "remote (Q8): Audio on a YouTube video: the TV says it's for a movie or an episode");
    // a TV app that lists its tracks: the phone's Audio shows them there, and one picked goes to the TV (the owner's pick,
    // 2026-11-07; the TV plays a YouTube video here, whose buttons are hidden: pressed for it)
    await tvp.evaluate(() => {
      window.__pt = []; window.EncoreTVAndroid.pickTrack = (k, i) => window.__pt.push([k, i]);
      window.__encoreTVNative(JSON.stringify({ type: "tracklist", id: Player.current.id, audio: [{ label: "English · AAC stereo", on: true }, { label: "Japanese", on: false }], text: [], textOff: true }));
    });
    await phone.evaluate(() => Cast.cmd({ cmd: "hello" }));   // (a command: the TV says where it is within a moment)
    await phone.waitForFunction(() => Cast.state?.tracks?.audio?.length === 2, null, { timeout: 15000 });
    await phone.evaluate(() => document.querySelector('.remote [data-tracks="audio"]').click());
    await phone.waitForSelector('#menu:not([hidden]) .menu-item:has-text("Japanese")');
    const listed = await phone.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
    await phone.click('#menu .menu-item:has-text("Japanese")');
    await tvp.waitForFunction(() => window.__pt.length === 1, null, { timeout: 10000 });
    ok(await tvp.evaluate(() => JSON.stringify(window.__pt) === '[["audio",1]]') && listed.join("|") === "English · AAC stereo|Japanese",
      "remote: the TV app's sound tracks listed on the phone, and one picked there goes to the TV " + JSON.stringify(listed));
    await tvp.evaluate(() => { delete window.EncoreTVAndroid.remoteKey; delete window.EncoreTVAndroid.openTracks; delete window.EncoreTVAndroid.pickTrack; });
    await tvp.evaluate((h) => { location.hash = h; }, tvHash);
  }
  // leaving the remote: a bar on every page brings it back (also after the page reloads)
  await phone.click('#bottom-nav a[href="#/"]');
  await phone.waitForSelector("#castbar:not([hidden])");
  ok(/First Video/.test(await phone.textContent("#cast-title")) && /Living room TV/.test(await phone.textContent("#cast-sub")), "cast bar: on Home, what's playing and where");
  await phone.reload();
  await phone.waitForSelector("#castbar:not([hidden])", { timeout: 10000 });
  ok(true, "cast bar: back after the page reopens");
  await phone.click("#cast-open");
  await phone.waitForFunction(() => location.hash.startsWith("#/remote/") && document.querySelector("#castbar").hidden);
  await phone.waitForFunction(() => document.querySelector("#r-title")?.textContent === "First Video", null, { timeout: 10000 });
  ok(true, "cast bar: opens the remote again");
  // the TV's line to the server drops and comes back, then it's paused on the TV itself: the phone
  // stays its remote and follows; Reconnect gets back in touch without touching what's on
  const playsNow = await tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").length);
  await tvp.evaluate(() => Screen.start());
  await sleep(1500);
  ok(await phone.evaluate(() => !!Cast.screen && location.hash.startsWith("#/remote/")), "cast: the TV reconnecting doesn't end casting on the phone");
  // (its clock stopped: a slow run's 6-second clip could end here, and autoplay's next one undo the pause. GitHub, 2026-12-12)
  await tvp.evaluate(() => { window.__fake.P.hold = true; Player.engine.play(); });
  await phone.waitForFunction(() => Cast.state.playing === true, null, { timeout: 15000 });
  await tvp.evaluate(() => Player.engine.pause());
  await phone.waitForFunction(() => Cast.state.playing === false, null, { timeout: 15000 });
  ok(true, "cast: resumed and paused on the TV itself, and the phone's remote follows");
  await phone.click("#r-sync");
  await phone.waitForFunction(() => /Back in touch with Living room TV/.test(document.querySelector("#toast").textContent), null, { timeout: 10000 });
  ok(await tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").length) === playsNow && await phone.evaluate(() => document.querySelector("#r-title").textContent === "First Video"),
    "remote: Reconnect gets back in touch with the TV, and what's on isn't interrupted");
  await tvp.evaluate(() => Player.engine.play());
  ok(await phone.isVisible("#r-leave"), "remote: a Leave it playing button next to Stop casting");
  await phone.click("#r-stop");
  await tvp.waitForFunction(() => { const l = window.__fake.log, i = l.findLastIndex((x) => x[0] === "play" && x[1].id === "vvvvvvvvvv1"); return l.slice(i).some((x) => x[0] === "stop"); }, null, { timeout: 10000 });
  ok(true, "remote: stop casting");
  await phone.waitForFunction(() => !location.hash.startsWith("#/remote/"));
  ok(await phone.isHidden("#castbar"), "cast bar: gone after stopping");
  await tvp.waitForFunction(() => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === "ffffffffff1").length === 2 && location.hash.startsWith("#/watch/ffffffffff1"), null, { timeout: 10000 });
  const backAt = await tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === "ffffffffff1").at(-1)[1].startMs);
  ok(backAt >= 2000, "the TV goes back to what it was playing, from where it was (" + backAt + " ms)");
  // no screen to pick: "No screen found", with Pair with a TV's code… (a TV on another profile) and How to add a
  // screen, which says how a phone or a computer becomes one (the UI audit's change 14)
  {
    await phone.evaluate(() => {
      const was = window.fetch;
      window.__noScreens = was;
      window.fetch = (u, o) => (new URL(String(u), location.href).pathname === "/api/tv/screens"
        ? Promise.resolve(new Response(JSON.stringify({ screens: [] }), { headers: { "Content-Type": "application/json" } })) : was(u, o));
      window.__castFirst = castFirst();   // (not waited for here: it waits for the menu)
    });
    await phone.waitForSelector('#menu:not([hidden]) .menu-item:has-text("How to add a screen")', { timeout: 10000 });
    const noneMenu = (await phone.textContent("#menu")).replace(/\s+/g, " ");
    await phone.evaluate(() => { window.fetch = window.__noScreens; });
    await phone.click('#menu .menu-item:has-text("How to add a screen")');
    const said = await phone.evaluate(async () => { await window.__castFirst; return { toast: document.querySelector("#toast")?.textContent || "", cast: !!Cast.screen }; });
    ok(/No screen found/.test(noneMenu) && /Pair with a TV's code…/.test(noneMenu) && /Open Encore TV on your TV/.test(said.toast)
      && /Use this device as a screen/.test(said.toast) && !said.cast,
      "cast: no screen found: Pair with a TV's code…, and How to add a screen says a phone or computer needs Use this device as a screen " + JSON.stringify(said));
  }
  // the TV is playing its own video: take over its controls (nothing restarts)
  const tvPlays = () => tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").length);
  const playsBefore = await tvPlays();
  await phone.click("#top-cast");
  await phone.waitForSelector("#menu:not([hidden])");
  await phone.click("#menu .menu-item >> text=Living room TV");
  await phone.waitForFunction(() => /is playing/.test(document.querySelector("#menu .menu-title")?.textContent || ""), null, { timeout: 5000 });
  await phone.click("#menu .menu-item >> text=Take over");
  await phone.waitForFunction(() => location.hash.startsWith("#/remote/") && document.querySelector("#r-title")?.textContent === "Flaky Video" && Cast.state.playing === true, null, { timeout: 10000 });
  await phone.click("#r-play");
  await tvp.waitForFunction(() => window.__fake.log.at(-1)?.[0] === "pause", null, { timeout: 10000 });
  ok(await tvPlays() === playsBefore, "take over: the phone controls what the TV was already playing (nothing restarts)");
  await phone.waitForFunction(() => Cast.state.playing === false, null, { timeout: 10000 });   // (the TV's own report of it)
  await phone.click("#r-play");
  await tvp.waitForFunction(() => window.__fake.log.some((l, i, a) => l[0] === "resume" && a.slice(0, i).some((x) => x[0] === "pause")), null, { timeout: 15000 });
  await phone.evaluate(() => { Cast.end(); location.hash = "#/"; });   // (leaving the remote, the TV carries on)
  // casting first: pick the TV at the top, then the video you open plays there (the TV's own pauses, and comes back after)
  await phone.click("#top-cast");
  await phone.waitForSelector("#menu:not([hidden])");
  await phone.click("#menu .menu-item >> text=Living room TV");
  await phone.waitForFunction(() => /is playing/.test(document.querySelector("#menu .menu-title")?.textContent || ""), null, { timeout: 5000 });
  await phone.click("#menu .menu-item >> text=Pause it");
  await tvp.waitForFunction(() => window.__fake.log.at(-1)?.[0] === "pause", null, { timeout: 10000 });
  await phone.waitForSelector("#castbar:not([hidden])");
  ok(/Casting to Living room TV/.test(await phone.textContent("#castbar")), "cast first: the bar says where videos will play");
  await phone.evaluate(() => { location.hash = "#/watch/vvvvvvvvvv2"; });
  await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv2"), null, { timeout: 10000 });
  await phone.waitForFunction(() => location.hash.startsWith("#/remote/"));
  ok(await phone.evaluate(() => document.querySelector("#video").paused), "cast first: the video opened plays on the TV, the phone shows its remote");
  await phone.click("#r-stop");
  await tvp.waitForFunction(() => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === "ffffffffff1").length === 3, null, { timeout: 10000 });
  ok(true, "and stopping again: the TV is back on its own video");

  // a movie cast the same way (Movies & shows): the version picked on the phone, the TV's own playing page, the remote
  await page.evaluate((u) => fetch("/api/tv/addon", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: u }) }),
    `http://127.0.0.1:${MEDIA}/addon/web/manifest.json`);
  await phone.waitForFunction(() => !Cast.screen, null, { timeout: 10000 });   // (the casting before is over on the phone too)
  await phone.goto(BASE + "/#/title/movie/tt0000001");
  await phone.waitForSelector("#t-versions");
  // (the owner's phone: a movie with a long cast row and a longer description made the page wider than the screen, so the
  // phone zoomed out and the Versions list opened off it)
  await phone.waitForSelector("#t-cast .person");
  await phone.evaluate(() => {
    const row = document.querySelector("#t-cast .people.row"), one = row.firstElementChild;
    for (let i = 0; i < 16; i++) row.append(one.cloneNode(true));
    document.querySelector(".t-info p").textContent = "A brave girl and her friends must escape a kids television show.";
  });
  ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth && innerWidth === 400 && document.querySelector(".t-info").getBoundingClientRect().right <= 400),
    "phone movie page with a long cast: nothing wider than the screen (the cast row scrolls by itself)");
  await phone.click("#t-versions");
  await phone.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)");
  ok(await phone.evaluate(() => { const r = document.querySelector("#menu").getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth + 1 && r.top >= 0 && r.top < innerHeight; }),
    "phone movie page: the Versions list opens on the screen");
  await phone.click("#menu .menu-item >> nth=0");
  await phone.waitForSelector("#w-cast", { timeout: 20000 });
  await phone.click("#w-cast");
  await phone.waitForSelector("#menu:not([hidden]) .menu-item >> text=Living room TV");
  await phone.click("#menu .menu-item >> text=Living room TV");
  await phone.waitForFunction(() => location.hash.startsWith("#/remote/") || /is playing/.test(document.querySelector("#menu:not([hidden]) .menu-title")?.textContent || ""), null, { timeout: 10000 });
  if (!(await phone.evaluate(() => location.hash.startsWith("#/remote/")))) await phone.click("#menu .menu-item >> text=instead");
  await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "a:movie:tt0000001"), null, { timeout: 15000 });
  await tvp.waitForFunction(() => location.hash.startsWith("#/play/a%3Amovie%3Att0000001"), null, { timeout: 10000 });
  ok(/Test Movie/.test(await tvp.textContent("#w-info")), "cast a movie: the TV plays it (the version picked on the phone), on its own playing page");
  const sent = await tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === "a:movie:tt0000001").pop()[1]);
  ok(sent.subtitles.length === 3 && sent.subtitles.every((x) => /^http:\/\/127\.0\.0\.1:\d+\/api\/tv\/addon\/sub\//.test(x.url)) && sent.subtitles[0].label === "English"
    && JSON.stringify(sent.tracks) === JSON.stringify({ audio: ["en"], subs: "smart", remember: { text: "es", picture: "bars" } }),
    "the app gets the subtitles, English audio first, and this movie's remembered pick (Spanish subtitles, picked earlier)");
  ok(JSON.stringify(sent.sound) === JSON.stringify({ mode: "off" }), "the app gets the movie's Sound (none picked: the profile's default, Off)");
  {   // the panel's Other versions… (the UI audit: it closed the panel first, and with it the page the app shows over the video,
    // so the list never showed)
    // (the log kept whole: later checks count its plays)
    const n0 = await tvp.evaluate(() => { const n = window.__fake.log.length; window.__encoreTVNative(JSON.stringify({ type: "command", name: "overlay", on: true })); return n; });
    await tvp.waitForSelector('#tv-overlay [data-ov="versions"]');
    await tvp.click('#tv-overlay [data-ov="versions"]');
    await tvp.waitForSelector("#menu:not([hidden]) .menu-head:not(.busy)", { timeout: 20000 });
    ok(await tvp.evaluate((n) => document.body.classList.contains("tv-overlay") && document.querySelectorAll("#menu .menu-item").length > 1
      && !window.__fake.log.slice(n).some((l) => l[0] === "closeOverlay"), n0), "the panel's Other versions…: the list opens over the panel, which stays");
    await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
    await tvp.waitForFunction(() => document.querySelector("#menu").hidden);
    ok(await tvp.evaluate(() => document.body.classList.contains("tv-overlay")), "and Back closes the list: the panel again");
    await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
    await tvp.waitForFunction(() => !document.body.classList.contains("tv-overlay"));
  }
  {   // Sound picked on the app's player: remembered for the movie; picked on the page (or the Account default): handed to the app
    await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "sound", id: "a:movie:tt0000001", sound: { mode: "night" } })));
    ok(await tvp.evaluate(() => Titles.picks(Player.current).sound?.mode === "night"), "Sound picked on the app's player: remembered for this movie");
    await tvp.evaluate(() => Sound.choose({ mode: "dialogue" }));
    ok(await tvp.evaluate(() => { const l = window.__fake.log.filter((x) => x[0] === "setSound").pop()?.[1];
      return l?.id === "a:movie:tt0000001" && l.sound.mode === "dialogue"; }), "Sound picked on the page: the app's player gets it at once");
    // "Still watching?": the 3rd episode in a row that starts by itself with nothing pressed asks first (the app's dialog)
    const still = await tvp.evaluate(() => {
      const B = window.EncoreTVAndroid, asked = [];
      B.idleMs = () => 3600000; B.screenIsOff = () => false; B.askStillWatching = (j) => asked.push(JSON.parse(j));
      const ep = { type: "addon", id: "a:series:tt0000002:1:1", season: 1, episode: 1, title: "Test Show · S1 E1" }, yt = { type: "video", id: "vvvvvvvvvv1" };
      let went = 0; const go = () => went++;
      for (const t = Date.now(); Date.now() <= t + 1;) { /* (a press after whatever played by itself before: a new streak) */ }
      Still.mark();
      Still.gate(ep, go); Still.gate(ep, go); Still.gate(ep, go);
      const r = { afterThree: went, asked: asked.length && asked[0].id };
      Still.answer({ type: "stillwatching", id: ep.id, go: true }); r.kept = went;
      went = 0; Still.gate(yt, go); Still.gate(yt, go); Still.gate(yt, go); r.youtube = went;
      B.screenIsOff = () => true; went = 0; asked.length = 0;
      for (let i = 0; i < 5; i++) Still.gate(ep, go);
      r.screenOff = went; r.askedOff = asked.length;
      // the owner's report: Up next's countdown asked, then the episode ended under the question and asked again; the app
      // closing its first question counted as Stop, so Keep watching on the second did nothing. Now it asks once
      B.screenIsOff = () => false; went = 0; asked.length = 0;
      for (const t = Date.now(); Date.now() <= t + 1;) { /* (a press a moment after the last automatic one: a new streak) */ }
      Still.mark();
      const ep2 = { ...ep, id: "a:series:tt0000002:1:2", episode: 2, title: "Test Show · S1 E2" };
      Still.gate(ep2, go); Still.gate(ep2, go); Still.gate(ep2, go);   // (the countdown: the third asks)
      Still.gate(ep2, go);   // (the episode ends under the question)
      r.twice = asked.length;
      Still.answer({ type: "stillwatching", id: ep2.id, go: true }); r.twiceKept = went;
      delete B.idleMs; delete B.screenIsOff; delete B.askStillWatching;
      return r;
    });
    ok(still.afterThree === 2 && still.asked === "a:series:tt0000002:1:1" && still.kept === 3,
      "Still watching?: after two episodes in a row by themselves, the third asks first; Keep watching starts it " + JSON.stringify(still));
    ok(still.youtube === 3 && still.screenOff === 5 && still.askedOff === 0, "Still watching?: YouTube only after 3 hours; never with the screen off on purpose");
    ok(still.twice === 1 && still.twiceKept === 3, "Still watching?: the episode ending under the question doesn't ask again; Keep watching starts the next " + JSON.stringify(still));
  }
  await waitFor(phone, async () => (await (await fetch("/api/tv/screens")).json()).screens.some((x) => x.now?.video?.id === "a:movie:tt0000001"), null, { timeout: 40000, polling: 1000 });
  {   // a TV playing a movie: phones see it ("Playing: Test Movie"), with what they need to take it over
    const sc = (await (await phone.request.get(BASE + "/api/tv/screens")).json()).screens.find((x) => x.now?.video?.id === "a:movie:tt0000001");
    ok(sc.now.video.type === "addon" && sc.now.video.kind === "movie" && /Test Movie/.test(sc.now.video.title),
      "a TV playing a movie: the phone sees it (not \"Nothing playing\"), ready to take over");
  }
  const why = await tvp.evaluate(() => {   // (a phone like the one in the report: HEVC HDR and Dolby Digital, no DTS, no Dolby Vision)
    window.EncoreTVAndroid.decoders = () => "hevchdr:1440p60,hevc:1440p60,h264:1440p60,opus,ac3,eac3";
    const v = { codec: "hevc", audio: "dts", dv: true, hdr: true, container: "mkv" };
    const out = [Titles.whyNot(v), Titles.whyNot({ ...v, audio: "eac3", hdr: false }), Titles.whyNot({ ...v, audio: "eac3" })];
    delete window.EncoreTVAndroid.decoders;
    return out;
  });
  ok(/doesn't decode DTS sound.*Audio & subtitles/.test(why[0]) && /Dolby Vision only/.test(why[1]) && why[2] === null,
    "in the app, a version's note says why: DTS sound it can't decode, or Dolby Vision only (not 'a browser')");
  await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "tracks", id: "a:movie:tt0000001", audio: "ja", text: "en" })));
  {   // (in any order: the picks come back in the server's order since 0.2.171)
    const got = await tvp.evaluate(() => (({ sound, ...r }) => JSON.stringify(Object.keys(r).sort().map((k) => [k, r[k]])))(Titles.picks(Player.current)));   // eslint-disable-line no-unused-vars
    ok(got === JSON.stringify([["audio", "ja"], ["picture", "bars"], ["text", "en"]]), `audio and subtitles picked on the app's player: remembered for the next time ${got}`);
  }
  ok(sent.picture === "bars", "the app gets this movie's remembered picture size (Remove black bars, picked earlier)");
  await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "picture", id: "a:movie:tt0000001", mode: "fill" })));
  ok(await tvp.evaluate(() => Titles.picks(Player.current).picture === "fill"), "a picture size picked on the app's player: remembered for this movie");
  await phone.waitForFunction(() => /Test Movie/.test(document.querySelector("#r-title")?.textContent || ""), null, { timeout: 10000 });
  ok(await phone.evaluate(() => document.querySelector("#video").paused), "and the phone stops, its remote saying what's on");
  // the sleep timer from the phone: the TV keeps the time, the phone shows what's left
  await phone.click("#r-sleep");
  await phone.click('#menu .menu-item:has-text("30 minutes")');
  await tvp.waitForFunction(() => Sleep.state()?.mode === "time" && Sleep.state().left > 1790, null, { timeout: 10000 });
  ok(await tvp.evaluate(() => window.__fake.log.some((l) => l[0] === "setSleep" && l[1]?.mode === "time" && l[1].until > Date.now() + 1790000)),
    "sleep timer from the phone: the TV has it (and tells its own player's Sleep timer list)");
  await phone.waitForFunction(() => /Sleep: 30 min left/.test(document.querySelector("#r-sleep-t")?.textContent || ""), null, { timeout: 15000 });
  ok(true, "sleep timer: the phone's remote shows the time left");
  await phone.click("#r-sleep");
  await phone.click('#menu .menu-item:has-text("Off")');
  await tvp.waitForFunction(() => !Sleep.on, null, { timeout: 10000 });
  {
    const sid = await tvp.evaluate(() => Screen.id());
    ok((await phone.request.post(BASE + `/api/tv/screens/${sid}/command`, { data: { cmd: "sleep", value: "45" }, headers: { Origin: BASE } })).status() === 400, "sleep timer: only its choices");
  }
  await phone.click("#r-stop");
  await tvp.waitForFunction(() => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === "ffffffffff1").length === 4, null, { timeout: 10000 });
  ok(true, "stopping: the TV is back on its own video");
  {   // Up next on an episode (the app's card) at the credits: Cancel, then Play now; the sleep timer's end on an episode
    const vers = async (id) => (await (await tvp.request.get(BASE + `/api/tv/addon/streams/series/${id}`)).json()).versions;
    const e2 = (await vers("tt0000002:1:2")).find((v) => /FHD/.test(v.name));
    const E2 = "a:series:tt0000002:1:2";
    const playEp = async () => {
      await tvp.goto(BASE + `/#/play/${encodeURIComponent(E2)}?v=${e2.v}`);
      await tvp.waitForFunction((id) => window.__fake.P.id === id && Player.current?.id === id, E2, { timeout: 20000 });
      await tvp.evaluate(() => { const P = window.__fake.P; P.hold = true; P.dur = 1400; P.pos = 600; P.playing = true; });
      await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "state", id: window.__fake.P.id, pos: 600, dur: 1400, playing: true })));
    };
    const at = (pos) => tvp.evaluate((p) => { window.__fake.P.pos = p; window.__encoreTVNative(JSON.stringify({ type: "state", id: window.__fake.P.id, pos: p, dur: 1400, playing: true })); }, pos);
    const cards = () => tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).map((l) => l[1]));
    await tvp.evaluate(() => store.set(ukey("autoplay"), true));
    await playEp();
    await at(1300);
    await sleep(600);
    ok((await cards()).length === 0, "Up next: not before the credits");
    await at(1375);   // (no credits time known: 30 s before the end)
    await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "upNext" && l[1]), null, { timeout: 15000 });
    const c1 = (await cards()).pop();
    ok(c1.id === E2 && c1.label === "Next episode" && /^S1 E3/.test(c1.title) && c1.sub === "Test Show" && c1.seconds === 30 && /^http.*\/api\/img/.test(c1.art),
      "Up next: at the credits, Next episode with the episode first (S1 E3), the show under it, its picture, a 30 s countdown (Autoplay on, Next episode after's default) " + JSON.stringify(c1));
    await tvp.evaluate((id) => window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "cancel" })), E2);
    await tvp.evaluate(() => { window.__fake.log.length = 0; window.__encoreTVNative(JSON.stringify({ type: "ended", id: window.__fake.P.id })); });
    await sleep(1500);
    ok(!(await tvp.evaluate(() => window.__fake.log.some((l) => l[0] === "play"))), "Up next: Cancel, and nothing plays after it");
    await playEp();
    await at(1380);
    await tvp.waitForFunction(() => window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).length >= 1, null, { timeout: 15000 });
    ok(true, "Up next: the same episode again (or rewound): the card comes again at the credits");
    await tvp.evaluate((id) => { window.__fake.log.length = 0; window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "now" })); }, E2);
    await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "a:series:tt0000002:1:3"), null, { timeout: 20000 });
    ok(true, "Up next: Play now plays the next episode at once");
    await tvp.evaluate(() => store.set(ukey("autoplay"), false));
    await playEp();
    await at(1380);
    await tvp.waitForFunction(() => window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).length >= 1, null, { timeout: 15000 });
    ok((await cards()).pop().seconds === 0, "Up next: with Autoplay off, the card with no countdown");
    await tvp.evaluate(() => store.set(ukey("autoplay"), true));
    {   // Next episode after (Account, the profile's): the countdown's length; an ending under it waits for it; Wait for me
      // waits for Play now (the owner, 2026-12-10: "add extra time while watching TV shows before it auto plays the next")
      const setWait = (w) => tvp.evaluate(async (w) => { state.me = await api("/api/me/settings", { method: "POST", body: { tv_next_wait: w } }); }, w);
      const card = async () => {
        await tvp.evaluate(() => { window.__fake.log.length = 0; });
        await at(1380);
        await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "upNext" && l[1]), null, { timeout: 15000 });
        return (await cards()).pop();
      };
      const ended = async () => {
        await tvp.evaluate(() => { window.__fake.log.length = 0; window.__encoreTVNative(JSON.stringify({ type: "ended", id: window.__fake.P.id })); });
        await sleep(1500);
        return tvp.evaluate(() => window.__fake.log.some((l) => l[0] === "play"));
      };
      await setWait(60);
      await playEp();
      ok((await card()).seconds === 60, "Next episode after 1 minute: Up next counts down 60 s");
      ok(!(await ended()), "Next episode after: the episode ending under the countdown waits for it");
      await tvp.evaluate((id) => window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "auto" })), E2);
      await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "a:series:tt0000002:1:3"), null, { timeout: 20000 });
      ok(true, "Next episode after: the countdown's end plays the next episode");
      await waitFor(tvp, async () => !(await (await fetch("/api/tv/positions")).json()).positions["a:series:tt0000002:1:2"]);
      ok(true, "Up next moving on at the credits: that episode counts as watched, not left in progress at its credits (Continue watching, Resume)");
      await setWait(0);
      await playEp();
      ok((await card()).seconds === 0, "Next episode after: Wait for me, the card with no countdown");
      ok(!(await ended()), "Next episode after: Wait for me, nothing plays at the end");
      await setWait(30);
    }
    {   // Wrong episode? (the owner, 2026-12-10: The Middle's S3 E8 played E9; then "I need a better fix other than just
      // choosing a different version"): which episode it was; Encore learns how the release numbers the season and plays
      // its right file for this episode (epshift.py), from the start; Undo takes it back
      await playEp();
      await tvp.waitForSelector("#w-wrongep");
      const e1 = (await vers("tt0000002:1:1")).find((v) => /FHD/.test(v.name));
      await tvp.evaluate(() => { window.__fake.log.length = 0; });
      await tvp.click("#w-wrongep");
      await tvp.waitForSelector(`#menu .menu-item:has-text("It was E3 · Episode 3")`, { timeout: 20000 });
      const rows = await tvp.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.trim()));
      ok(/^It was E3/.test(rows[0]) && /^It was E1/.test(rows[1]) && rows.some((r) => /^Not sure: just stop using this version/.test(r)) && /Which episode did it play instead of S1 E2/.test(await tvp.textContent("#menu .t-sub")),
        "Wrong episode?: which episode it was, the next and the one before first, and Not sure " + JSON.stringify(rows));
      await tvp.click(`#menu .menu-item:has-text("It was E3 · Episode 3")`);
      await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 30000 });
      const pl = await tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1]));
      ok(pl.length === 1 && pl[0].id === E2 && pl[0].url.includes(e1.v) && !pl[0].startMs && /Fixed: this release numbers season 1 one lower/.test(await tvp.textContent("#toast")),
        "Wrong episode?: the release's right file for this episode (its E1 file), from the start " + JSON.stringify({ n: pl.length, start: pl[0]?.startMs }));
      const v2 = await vers("tt0000002:1:2");
      ok(v2.find((v) => v.v === e1.v)?.remapped === 1 && v2.find((v) => v.v === e2.v)?.episode_said === 3, "Wrong episode?: the release's numbering put right for the season, for everyone");
      await tvp.click("#toast .toast-act");   // (Undo)
      await waitFor(tvp, async () => !(await (await fetch("/api/tv/addon/streams/series/tt0000002:1:2")).json()).versions.some((v) => v.other || v.remapped));
      ok(true, "Wrong episode?: Undo takes it back");
      // on the TV, hold OK on an episode opens its Versions… (the owner, 2026-12-10: "no other options"): Wrong episode?,
      // its last row, goes straight to the version played last; Not sure marks it and plays the episode in another version
      const E3 = "a:series:tt0000002:1:3", f3 = (await vers("tt0000002:1:3")).find((v) => /FHD/.test(v.name));
      await tvp.evaluate((v) => { Titles.noteVersion("series", "tt0000002:1:3", { v }); window.__fake.log.length = 0; }, f3.v);
      await tvp.evaluate(() => Titles.pick("series", "tt0000002:1:3", { title: "Test show · S1 E3", name: "Test show", show: "tt0000002", season: 1, episode: 3, back: "#/" }));
      await tvp.click(`#menu .menu-item:has-text("Wrong episode?")`, { timeout: 20000 });
      await tvp.waitForSelector(`#menu .menu-item:has-text("It was E2 · Episode 2")`, { timeout: 20000 });
      const says = await tvp.textContent("#menu .t-sub");
      ok(/FHD/.test(says) && /instead of S1 E3/.test(says), "Wrong episode? in Versions…: the version played last, named, with no second list " + JSON.stringify(says));
      await tvp.click(`#menu .menu-item:has-text("Not sure: just stop using this version")`);
      await tvp.waitForFunction((id) => window.__fake.log.some((l) => l[0] === "play" && l[1].id === id), E3, { timeout: 20000 });
      const p3 = await tvp.evaluate((id) => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === id).map((l) => l[1]), E3);
      ok(!p3[0].url.includes(f3.v) && /^#\/play\//.test(await tvp.evaluate(() => location.hash)) && /Marked: playing/.test(await tvp.textContent("#toast")),
        "Wrong episode? in Versions…: Not sure marks it, and the episode plays on its page in another version");
      ok((await vers("tt0000002:1:2")).find((v) => /FHD/.test(v.name)).wrong_release, "Wrong episode? in Versions…: the release marked for the season");
      await tvp.click("#toast .toast-act");   // (Undo)
      await waitFor(tvp, async () => !(await (await fetch("/api/tv/addon/streams/series/tt0000002:1:2")).json()).versions.some((v) => v.other));
      ok(true, "Wrong episode? in Versions…: Undo takes the mark back");
      // (the owner, 2026-12-11: "move the wrong episode button to the top of that menu"; on the phone a list of "FHD", "FHD",
      // "HD"… for what played on the TV): Wrong episode? first; the version played on another device (the server's last_v)
      // straight to which episode it was; none known: each version with its lines, told apart
      const played = (await (await tvp.evaluate(() => fetch("/api/tv/addon/streams/series/tt0000002:1:3").then((r) => r.json())))).last_v;
      ok(played && played === p3[0].url.match(/\/([0-9a-f]{16})\?/)?.[1], "the server keeps the version played last " + played);
      await tvp.evaluate(() => { Titles.noteVersion("series", "tt0000002:1:1", { v: "0000000000000000" }); window.__fake.log.length = 0; });   // (this device: another episode's)
      const open3 = () => tvp.evaluate(() => Titles.pick("series", "tt0000002:1:3", { title: "Test show · S1 E3", name: "Test show", show: "tt0000002", season: 1, episode: 3, back: "#/" }));
      await open3();
      await tvp.waitForSelector("#menu .menu-item:has-text(\"Wrong episode?\")", { timeout: 20000 });
      const firstRow = await tvp.$eval("#menu .menu-item", (b) => b.textContent.trim());
      ok(/^Wrong episode\?/.test(firstRow), "Versions…: Wrong episode? is the first row " + JSON.stringify(firstRow.slice(0, 60)));
      await tvp.click(`#menu .menu-item:has-text("Wrong episode?")`);
      await tvp.waitForSelector(`#menu .menu-item:has-text("It was E2 · Episode 2")`, { timeout: 20000 });
      ok(/instead of S1 E3/.test(await tvp.textContent("#menu .t-sub")), "Wrong episode?: the version played on another device, straight to which episode it was");
      await tvp.route("**/api/tv/addon/streams/series/**", async (r) => { const res = await r.fetch(); const j = await res.json(); delete j.last_v; r.fulfill({ response: res, json: j }); });
      await open3();
      await tvp.waitForSelector("#menu .menu-item:has-text(\"Wrong episode?\")", { timeout: 20000 });
      await tvp.click(`#menu .menu-item:has-text("Wrong episode?")`);
      await tvp.waitForSelector("#menu .t-title:has-text(\"which version played it?\")", { timeout: 20000 });
      const vrows = await tvp.$$eval("#menu .menu-item", (b) => b.map((x) => x.textContent.replace(/\s+/g, " ").trim()));
      ok(vrows.length > 1 && new Set(vrows).size === vrows.length && vrows.every((r) => r.length > 12),
        "Wrong episode?, none played: each version with its lines, told apart " + JSON.stringify(vrows.slice(0, 3)));
      await tvp.unroute("**/api/tv/addon/streams/series/**");
      await tvp.keyboard.press("Escape");
    }
    {   // the last episode out (S2 E3: E4 comes next week): More like this instead, nothing counting down (the owner's pick, 2026-11-04)
      const E23 = "a:series:tt0000002:2:3", e23 = (await vers("tt0000002:2:3")).find((v) => /FHD/.test(v.name));
      await tvp.goto(BASE + `/#/play/${encodeURIComponent(E23)}?v=${e23.v}`);
      await tvp.waitForFunction((id) => window.__fake.P.id === id && Player.current?.id === id, E23, { timeout: 20000 });
      await tvp.evaluate(() => { const P = window.__fake.P; P.hold = true; P.dur = 1400; P.pos = 600; P.playing = true; window.__fake.log.length = 0; });
      await at(1380);
      await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "upNext" && l[1]), null, { timeout: 15000 });
      const ce = (await cards()).pop();
      ok(ce.id === E23 && ce.label === "The last episode out" && ce.button === "More like this" && ce.dismiss === "Close" && ce.seconds === 0 && ce.title === "Test Show",
        "Up next after a show's last episode out: More like this (and Close), nothing counting down " + JSON.stringify(ce));
      await tvp.evaluate((id) => window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "now" })), E23);
      await tvp.waitForFunction(() => location.hash.startsWith("#/movies/like/series/tt0000002") && /More like Test Show/.test(document.querySelector("#view h1")?.textContent || "")
        && !!document.querySelector('#view .tcard[href="#/title/series/tmdb%3A302"]'), null, { timeout: 15000 });
      ok(await tvp.evaluate(() => Player.current?.id === "a:series:tt0000002:2:3"), "its More like this: the show's page of titles like it (the credits play on, in the corner)");
      await playEp();
    }
    // a YouTube video: what plays next changes while the card is up (one found to be watched, Hide watched on): the card
    // follows, so it names what plays (the QA report: it named one, another played)
    await tvp.evaluate(() => Player.open("vvvvvvvvvv2", { force: true }));
    await tvp.waitForFunction(() => window.__fake.P.id === "vvvvvvvvvv2" && Player.current?.id === "vvvvvvvvvv2", null, { timeout: 20000 });
    const ytPick = await tvp.evaluate(() => {
      window.__upNext = Player.upNext; window.__playsOn = Player.playsOn;
      window.__pick = { id: "pick0000001", title: "First pick" };
      Player.upNext = () => window.__pick; Player.playsOn = () => true;
      const P = window.__fake.P; P.hold = true; P.dur = 1400; P.pos = 1392; P.playing = true;
      window.__fake.log.length = 0;
      window.__encoreTVNative(JSON.stringify({ type: "state", id: P.id, pos: 1392, dur: 1400, playing: true }));
      return true;
    });
    await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "upNext" && l[1]?.title === "First pick"), null, { timeout: 10000 });
    await tvp.evaluate(() => { window.__pick = { id: "pick0000002", title: "Second pick" };
      window.__encoreTVNative(JSON.stringify({ type: "state", id: window.__fake.P.id, pos: 1393, dur: 1400, playing: true })); });
    await tvp.waitForFunction(() => window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).at(-1)?.[1].title === "Second pick", null, { timeout: 10000 });
    ok(ytPick, "Up next: the card follows when what plays next changes (it names the one that plays)");
    await tvp.evaluate(() => { Player.upNext = window.__upNext; Player.playsOn = window.__playsOn; UpNext.clear(); });
    {   // the second box audit (app 1.0.176): B2, B9, B1 and Shorts
      const openV = async (id, opts = {}) => {
        await tvp.evaluate(([v, o]) => Player.open(v, { force: true, ...o }), [id, opts]);
        await tvp.waitForFunction((v) => window.__fake.P.id === v && Player.current?.id === v, id, { timeout: 20000 });
        await tvp.evaluate(() => { const P = window.__fake.P; P.hold = true; P.dur = 1400; P.playing = true; });
      };
      const tell = (m) => tvp.evaluate((x) => window.__encoreTVNative(JSON.stringify({ ...x, id: x.id || window.__fake.P.id })), m);
      await tvp.evaluate(() => Queue.clear());   // (what earlier parts queued: it would come first)
      // B2: the ending and Up next's countdown at the same moment: one move on, to the video the card named (a page of its
      // own: what a page has played is what Up next leaves out; Hide watched off, as every video here was watched)
      {
        const fp = await cctx.newPage();
        await fp.goto(BASE + "/#/watch/vvvvvvvvvv1");
        await fp.waitForFunction(() => window.__fake?.P.id === "vvvvvvvvvv1" && Player.current?.id === "vvvvvvvvvv1", null, { timeout: 20000 });
        await fp.evaluate(() => { Player.setHideWatched(false); store.set(ukey("autoplay"), true); });
        await fp.waitForFunction(() => !!Player.upNext()?.id, null, { timeout: 15000 });
        await fp.evaluate(() => { const P = window.__fake.P; P.hold = true; P.dur = 1400; P.pos = 1392; P.playing = true;
          window.__encoreTVNative(JSON.stringify({ type: "state", id: P.id, pos: 1392, dur: 1400, playing: true })); });
        await fp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "upNext" && l[1]), null, { timeout: 10000 });
        const named = await fp.evaluate(() => window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).at(-1)[1].title);
        await fp.evaluate(() => { const id = window.__fake.P.id; window.__fake.log.length = 0;
          window.__encoreTVNative(JSON.stringify({ type: "ended", id })); setTimeout(() => window.__encoreTVNative(JSON.stringify({ type: "upnext", id, go: "auto" })), 150); });
        await fp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 20000 });
        await sleep(2000);
        const b2 = await fp.evaluate(() => ({ plays: window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1].title), now: Player.current?.title }));
        ok(b2.plays.length === 1 && b2.plays[0] === named && b2.now === named, "Up next: its ending and its countdown together move on once, to the video the card named " + JSON.stringify({ named, ...b2 }));
        await fp.evaluate(() => Player.setHideWatched(true));
        await fp.close();
      }
      // B9: a list you chose (an album, a playlist) plays whole; a feed leaves out what was watched
      // (B and C only listed here, never played: B was watched elsewhere, C not at all)
      const list = [{ type: "video", id: "vvvvvvvvvv1", title: "A" }, { type: "video", id: "bbbbbbbbbb1", title: "B", watched: true }, { type: "video", id: "cccccccccc1", title: "C" }];
      await openV("vvvvvvvvvv1", { queue: list, whole: true });
      const whole = await tvp.evaluate(() => Player.ahead().map((x) => x.id).join());
      await openV("vvvvvvvvvv1", { queue: list });
      const feed = await tvp.evaluate(() => Player.ahead().map((x) => x.id).join());
      ok(whole === "bbbbbbbbbb1,cccccccccc1" && feed === "cccccccccc1", "Hide watched: a list you chose plays whole, a feed leaves the watched one out " + JSON.stringify({ whole, feed }));
      ok(await tvp.evaluate(() => [...Lists.values()].length > 0 && Object.isFrozen(WHOLE) && WHOLE.whole === true), "a playlist's Play all is a list you chose");
      // B1: 20 s into a list's video, the app gets the next one ahead of time; when it plays it by itself, the page follows
      await tvp.evaluate(() => { window.EncoreTVAndroid.setNext = (j) => window.__fake.log.push(["setNext", j === "null" ? null : JSON.parse(j)]); window.__fake.log.length = 0; });
      const album = [{ type: "video", id: "vvvvvvvvvv1", title: "A" }, { type: "video", id: "mmmmmmmmmm1", title: "M" }];
      await openV("vvvvvvvvvv1", { queue: album, whole: true });
      await tell({ type: "state", pos: 30, dur: 1400, playing: true });
      await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "setNext" && l[1]), null, { timeout: 15000 });
      const handed = await tvp.evaluate(() => window.__fake.log.find((l) => l[0] === "setNext" && l[1])[1]);
      ok(handed.after === "vvvvvvvvvv1" && handed.item.id === "mmmmmmmmmm1" && /^http/.test(handed.item.url) && handed.item.title,
        "out of sight: the app gets the list's next one ahead of time, ready to play " + JSON.stringify({ after: handed.after, id: handed.item.id }));
      await tvp.evaluate(() => { const P = window.__fake.P; P.id = "mmmmmmmmmm1"; P.pos = 0; window.__fake.log.length = 0;
        window.__encoreTVNative(JSON.stringify({ type: "advanced", from: "vvvvvvvvvv1", to: "mmmmmmmmmm1" })); });
      await tvp.waitForFunction(() => Player.current?.id === "mmmmmmmmmm1", null, { timeout: 15000 });
      await tell({ type: "state", pos: 2, dur: 1400, playing: true });
      ok(await tvp.evaluate(() => !window.__fake.log.some((l) => l[0] === "play") && Player.queueInfo().qi === 1 && Player.queueInfo().queue.length === 2),
        "and when the app has played it by itself, the page follows it (nothing loaded again), its place in the list kept");
      await tvp.evaluate(() => { delete window.EncoreTVAndroid.setNext; });
      // a Short: nothing plays after it (but your queue)
      await openV("vvvvvvvvvv2");
      await tvp.evaluate(() => { Player.current.short = true;   // (as the server marks one: 3 minutes at most, taller than wide)
        window.__fake.log.length = 0; window.__encoreTVNative(JSON.stringify({ type: "ended", id: "vvvvvvvvvv2" })); });
      await sleep(1500);
      ok(await tvp.evaluate(() => !window.__fake.log.some((l) => l[0] === "play") && Player.current?.id === "vvvvvvvvvv2" && !Player.playsOn()),
        "a Short: nothing plays after it by itself (Autoplay on)");
    }
    // Back (the QA report: 14 presses through every tab): the app is told what kind of page this is
    const backOf = async (h) => { await tvp.evaluate((x) => { location.hash = x; }, h); await sleep(400); return tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "setBack").at(-1)?.[1]); };
    const kinds = [await backOf("#/search"), await backOf("#/library"), await backOf("#/"), await backOf("#/channel/UCaaaaaaaaaaaaaaaaaaaaaa")];
    ok(JSON.stringify(kinds) === JSON.stringify(["tab", "tab", "home", ""]), "Back: a tab goes Home, Home asks before leaving, other pages go back a page " + JSON.stringify(kinds));
    {   // Live is one of the tabs too (the owner's pick on the UI audit, 2026-11-06); its Guide goes back to it. (The first kind the
        // page says: without a Live TV addon here, Live may move on)
      const firstBack = async (h) => { const n = await tvp.evaluate((x) => { const k = window.__fake.log.length; location.hash = x; return k; }, h); await sleep(400);
        return tvp.evaluate((k) => window.__fake.log.slice(k).find((l) => l[0] === "setBack")?.[1], n); };
      const live = [await firstBack("#/live"), await firstBack("#/live/guide")];
      ok(JSON.stringify(live) === JSON.stringify(["tab", ""]), "Back: from Live, Home (a tab, like Movies and Shows); from its Guide, back to Live " + JSON.stringify(live));
      await backOf("#/channel/UCaaaaaaaaaaaaaaaaaaaaaa");   // (where the steps below expect the TV)
    }
    // leaving the app (Back on Home, twice): a video stops; Sound only (or music) goes on
    await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "leave", soundOnly: true })));
    ok(await tvp.evaluate(() => Player.current?.id === "vvvvvvvvvv2"), "leaving with Sound only: it goes on");
    await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "leave", soundOnly: false })));
    await tvp.waitForFunction(() => !Player.current, null, { timeout: 5000 });
    ok(true, "leaving with a video: it stops (nothing on screen to watch)");
    // the sleep timer: at the end of this one: the sound fades over its last 30 s, then paused and black; no Up next card
    await playEp();
    await tvp.evaluate(() => { window.__fake.log.length = 0; Sleep.set("end"); });
    await at(1385);
    await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "sleepNow"), null, { timeout: 10000 });
    const sl = await tvp.evaluate(() => ({ ms: window.__fake.log.find((l) => l[0] === "sleepNow")[1], cards: window.__fake.log.filter((l) => l[0] === "upNext" && l[1]).length }));
    ok(sl.ms > 10000 && sl.ms <= 15000 && sl.cards === 0, "sleep timer, at the end of this one: the app fades the sound over what's left, then sleeps; no Up next " + JSON.stringify(sl));
    await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "sleep", done: true })));
    ok(await tvp.evaluate(() => !Sleep.on), "sleep timer: off once it's done");
    // Subtitle timing on the app's player: remembered for the version, and sent with it the next time it plays
    await tvp.evaluate((id) => window.__encoreTVNative(JSON.stringify({ type: "subshift", id, ms: -750 })), E2);
    ok(await tvp.evaluate(() => SubShift.get(Player.castable().version) === -750), "Subtitle timing on the app's player: remembered for this version");
    await tvp.evaluate((id) => { window.__fake.log.length = 0; Player.openAddon(id, null, { force: true, start: 0 }); }, E2);   // (the same episode, started again)
    await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 20000 });
    ok(await tvp.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").pop()[1].subShift === -750), "and the app gets it with that version the next time");
    await tvp.evaluate((id) => window.__encoreTVNative(JSON.stringify({ type: "subshift", id, ms: 0 })), E2);
    // the app's own Sleep timer list: its pick reaches the page
    await tvp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "sleep", value: "60" })));
    ok(await tvp.evaluate(() => Sleep.state()?.mode === "time" && Math.round(Sleep.state().left / 60) === 60 && /60 min left/.test(Sleep.label())), "sleep timer: picked on the app's player");
    // a press during the fade: still awake, the timer goes off and the sound comes back
    await tvp.evaluate(() => { window.__fake.log.length = 0; Sleep.set("end"); window.EncoreTVAndroid.idleMs = () => 0; });
    await at(1385);
    await tvp.waitForFunction(() => window.__fake.log.some((l) => l[0] === "sleepCancel"), null, { timeout: 10000 });
    ok(await tvp.evaluate(() => !Sleep.on), "sleep timer: a press during the fade keeps you watching (the timer goes off)");
    await tvp.evaluate(() => { delete window.EncoreTVAndroid.idleMs; window.__fake.P.hold = false; });
    // Account → Match the TV's frame rate (the app on a TV): everything by default; movies & shows only
    await tvp.goto(BASE + "/#/account");
    await tvp.waitForSelector("#acc-fps", { state: "attached" });
    ok(await tvp.inputValue("#acc-fps") === "all", "Account: Match the TV's frame rate, for everything by default (the app)");
    await tvp.evaluate(() => { const el = document.querySelector("#acc-fps"); el.value = "movies"; el.dispatchEvent(new Event("change")); });   // (a TV: inside its card)
    ok(await tvp.evaluate(() => window.__fake.log.some((l) => l[0] === "setFrameRate" && l[1] === "movies")), "Account: frame rate for movies & shows only, saved on that TV");
    // Account → Size (the owner, 2026-11-05: "the items look too big"): its card; OK, then ← and → as you go; Back: the card says so
    await tvp.waitForSelector(".tvc-card", { timeout: 15000 });
    ok(await tvp.evaluate(() => { const c = [...document.querySelectorAll(".tvc-card")].find((b) => (b.getAttribute("aria-label") || "").startsWith("Size · 100%"));
      c?.focus(); return !!c && document.activeElement === c; }), "Account: Size on the TV, at 100% to start");
    await tvp.keyboard.press("Enter");
    await tvp.waitForSelector("#menu:not([hidden]) .tvc-slide input:focus", { timeout: 5000 });
    for (let i = 0; i < 3; i++) await tvp.keyboard.press("ArrowLeft");
    const sz = await tvp.evaluate(() => ({ out: document.querySelector("#menu .tvc-slide output").textContent, size: Layout.size(), zoom: +document.documentElement.style.zoom,
      want: Math.max(1, Math.min(4, innerHeight / 540)) * 0.85, open: Menu.isOpen() }));
    ok(sz.open && sz.out === "85%" && sz.size === 0.85 && Math.abs(sz.zoom - sz.want) < 0.001, "Account → Size: ← three times, 85%, the screen smaller at once (" + JSON.stringify(sz) + ")");
    await tvp.keyboard.press("Escape");
    await tvp.waitForFunction(() => !Menu.isOpen() && (document.activeElement?.getAttribute("aria-label") || "").startsWith("Size · 85%"), null, { timeout: 5000 });
    ok(true, "Account → Size: Back closes it, on its card, which says 85%");
    await tvp.evaluate(() => Layout.setSize(1));
    ok(await tvp.evaluate(() => !document.documentElement.style.zoom && Layout.size() === 1), "Account → Size: back at 100%, as drawn");
  }
  await page.evaluate(() => fetch("/api/tv/addon", { method: "DELETE" }));
  await cctx.close(); await pctx.close();

  // --- layouts picked by hand (per device): 10-foot on a big screen scales up; App on a wide one
  const lctx = await browser.newContext({ viewport: { width: 1920, height: 1080 }, storageState: await ctx.storageState() });
  const l = await lctx.newPage();
  await l.goto(BASE + "/#/account");
  await l.waitForSelector("#acc-layout");
  ok(await l.inputValue("#acc-layout") === "auto" && /now: Desktop/.test(await l.textContent("#acc-layout")), "layout: Automatic (Desktop here)");
  await l.selectOption("#acc-layout", "tv");
  ok(await l.evaluate(() => document.body.dataset.layout === "tv" && document.documentElement.style.zoom === "2"), "10-foot on a 1080p screen: drawn for 540 lines, zoomed 2×");
  await l.goto(BASE + "/#/");
  await l.waitForSelector(".grid .vcard");
  await shot(l, "tv-1080p");
  await l.evaluate(() => { document.querySelector("#view").scrollTop = 600; });
  await l.waitForTimeout(200);
  ok(await l.evaluate(() => { const r = document.querySelector(".topbar").getBoundingClientRect(), a = document.querySelector("#avatar").getBoundingClientRect();
    return scrollY === 0 && document.querySelector("#view").scrollTop > 0 && r.top === 0 && a.bottom <= innerHeight; }),
    "10-foot zoomed: only the content scrolls, the side menu stays put (a zoomed page would drag it down)");
  await l.goto(BASE + "/#/account");
  await l.waitForSelector('.tvc-card[data-ctl="acc-layout"]');   // (on the 10-foot layout: a card)
  await l.focus('.tvc-card[data-ctl="acc-layout"]'); await l.keyboard.press("Enter");
  await l.waitForSelector("#menu:not([hidden]) .menu-item");
  await l.click('#menu .menu-item:has-text("App")');
  ok(await l.evaluate(() => !document.documentElement.style.zoom && getComputedStyle(document.querySelector("#bottom-nav")).display === "flex" &&
    getComputedStyle(document.querySelector(".top-search")).display === "none"), "App layout on a wide screen: bottom bar, no top search");
  await l.reload();
  await l.waitForSelector("#acc-layout");
  ok(await l.inputValue("#acc-layout") === "app", "the choice is remembered on this device");
  // the other four: Compact list, Theater, Rows, Text only
  const useLayout = async (name) => {
    await l.goto(BASE + "/#/account"); await l.waitForSelector("#acc-layout"); await l.selectOption("#acc-layout", name);
    await l.goto(BASE + "/#/"); await l.waitForSelector("#home-more .grid .vcard");
  };
  await useLayout("compact");
  ok(await l.$eval("#home-more .grid .vcard", (c) => getComputedStyle(c).gridTemplateColumns.startsWith("136px")), "Compact list: small thumbnail rows");
  await shot(l, "layout-compact");
  await useLayout("rows");
  ok(await l.$eval("#home-more .grid.shelf", (g) => getComputedStyle(g).gridAutoFlow === "column" && getComputedStyle(g).overflowX === "auto"),
    "Rows: Home's sections are horizontal shelves");
  await shot(l, "layout-rows");
  await useLayout("text");
  const imgs = [];   // (counted from here: the Rows page before may still be loading its own)
  l.on("request", (r) => { if (r.url().includes("/api/img") || r.url().includes("/api/tv/storyboard")) imgs.push(r.url()); });
  await l.goto(BASE + "/#/search?s=yt&q=cats"); await l.waitForSelector("#results .vcard");
  await l.goto(BASE + "/#/channel/UCfakechannel00000000001"); await l.waitForSelector("#ch-items .vcard");
  ok(imgs.length === 0 && await l.$$eval("img", (i) => i.filter((x) => x.offsetWidth > 0).length) === 0, "Text only: no pictures at all, none fetched " + JSON.stringify(imgs.slice(0, 3)));
  await shot(l, "layout-text");
  await lctx.close();

  // --- the remote on the admin and settings pages: every control can be reached with the arrows
  const auditCtx = await browser.newContext({ viewport: { width: 1280, height: 720 }, storageState: await page.context().storageState() });
  await auditCtx.addInitScript(FAKE);
  await auditCtx.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; });
  const auditPg = await auditCtx.newPage();
  const reach = async (hash) => {
    await auditPg.goto(BASE + "/" + hash);
    await auditPg.waitForSelector("#view h1, #view .panel", { timeout: 15000 });
    await sleep(800);
    return auditPg.evaluate(async (hash) => {
      const SEL = "a[href], button:not([disabled]), input:not([type=hidden]), select, summary, [tabindex='0']";
      const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden" && !el.closest("[hidden]"); };
      // (tabindex -1: passed over on purpose, the side menu's Playing with nothing playing)
      const all = () => [...document.querySelectorAll(SEL)].filter((el) => vis(el) && el.getAttribute("tabindex") !== "-1");
      const nodes = all(), idx = new Map(nodes.map((n, i) => [n, i])), edges = nodes.map(() => ({}));
      for (const [i, n] of nodes.entries()) for (const k of ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]) {
        n.focus({ preventScroll: true });
        document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }));
        const to = idx.get(document.activeElement);
        if (to != null && to !== i) edges[i][k] = to;
      }
      const seen = new Set([0]), q = [0];
      while (q.length) for (const t of Object.values(edges[q.shift()])) if (!seen.has(t)) { seen.add(t); q.push(t); }
      const label = (n) => (n.getAttribute("aria-label") || n.textContent || n.id || n.tagName).trim().replace(/\s+/g, " ").slice(0, 40);
      // Down never goes up the screen, and Up never down (a jump the wrong way is what feels broken)
      const cy = (n) => { const r = n.getBoundingClientRect(); return r.top + r.height / 2; };
      const wrong = [];
      for (const [i, e] of edges.entries()) {
        if (e.ArrowDown != null && cy(nodes[e.ArrowDown]) < cy(nodes[i]) - 1 && nodes[i].closest("#view") && nodes[e.ArrowDown].closest("#view")) wrong.push("down " + label(nodes[i]) + " -> " + label(nodes[e.ArrowDown]));
        if (e.ArrowUp != null && cy(nodes[e.ArrowUp]) > cy(nodes[i]) + 1 && nodes[i].closest("#view") && nodes[e.ArrowUp].closest("#view")) wrong.push("up " + label(nodes[i]) + " -> " + label(nodes[e.ArrowUp]));
      }
      const inView = nodes.map((n, i) => (n.closest("#view") ? i : -1)).filter((i) => i >= 0);
      const map = inView.map((i) => `${label(nodes[i])} [${Object.entries(edges[i]).map(([k, t]) => k[5] + ":" + label(nodes[t])).join(" | ")}]`);
      return { hash, total: nodes.length, wrong, inView: inView.length, lost: nodes.filter((_, i) => !seen.has(i)).map(label), map };
    }, hash);
  };
  for (const h of ["#/admin/stats", "#/admin/live", "#/account"]) {
    const r = await reach(h);
    await shot(auditPg, "nav-" + h.replace(/\W+/g, "-"));
    if (process.env.NAVMAP) console.log(r.map.join("\n"));
    ok(r.wrong.length === 0, `remote: on ${h} Up and Down always go the way they say` + (r.wrong.length ? ": " + r.wrong.join("; ") : ""));
    ok(r.inView > 0 && r.lost.length === 0, `remote: every control on ${h} can be reached with the arrows (${r.inView} in the page${r.lost.length ? ", not: " + r.lost.join(", ") : ""})`);
  }
  await auditPg.goto(BASE + "/#/admin/stats");
  await auditPg.waitForSelector("#view .tvc-card");
  await auditPg.focus("#view .tvc-card");
  await auditPg.keyboard.press("ArrowLeft");
  ok(await auditPg.evaluate(() => !!document.activeElement.closest(".side-nav")), "remote: Left from the stats goes to the side menu");
  await auditPg.keyboard.press("ArrowRight");
  const landed = await auditPg.evaluate(() => document.activeElement.closest("#view") ? "" : document.activeElement.outerHTML.slice(0, 160));
  ok(!landed, "remote: and Right goes back into the stats " + landed);
  await auditCtx.close();


  {   // --- the app: this device's settings kept on the server, back after a reinstall; a new box takes the other TV's
    const cookies = (await page.context().storageState()).cookies;
    // the app's own settings live in the app (here: the tab's sessionStorage, which a page reload keeps, like the app's)
    const devBridge = ({ key, app }) => {
      window.__devApp = JSON.parse(sessionStorage.getItem("__devApp") || "null") || app;
      window.__devSet = JSON.parse(sessionStorage.getItem("__devSet") || "[]");
      Object.assign(window.EncoreTVAndroid, {
        isTV: () => true,
        deviceKey: () => key,
        deviceName: () => "Test box",
        deviceSettings: () => JSON.stringify(window.__devApp),
        setDeviceSettings: (j) => {
          const o = JSON.parse(j);
          window.__devSet.push(o);
          Object.assign(window.__devApp, o);
          sessionStorage.setItem("__devApp", JSON.stringify(window.__devApp));
          sessionStorage.setItem("__devSet", JSON.stringify(window.__devSet));
        },
      });
    };
    const DEFAULTS = { controls_style: "standard", controls_dim: "light", frame_rate: "all", pause_tv_off: true, audio_delay_ms: 0 };
    const box = async (key, app) => {
      const c = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: { cookies, origins: [] } });
      await c.addInitScript(FAKE);
      await c.addInitScript(devBridge, { key, app });
      const p = await c.newPage();
      p.on("pageerror", (e) => console.log("PAGEERROR (device settings)", e.message));
      return [c, p];
    };
    const KEY_A = "c".repeat(32), KEY_B = "d".repeat(32);
    const [dc, dp] = await box(KEY_A, { controls_style: "big", controls_dim: "normal", frame_rate: "movies", pause_tv_off: false, audio_delay_ms: 80 });
    await dp.goto(BASE + "/#/");
    await dp.waitForSelector("#topbar:not([hidden])");
    await waitFor(dp, () => store.get("tv.device", "") === "c".repeat(32));
    await dp.evaluate(async () => {
      store.set("tv.cards", "backdrops");
      store.set(ukey("autoplay"), false);
      store.set(ukey("ver:series:tt0000002"), "a:2");
      await DeviceSettings.save();
    });
    const kept = await dp.evaluate(async () => (await api(`/api/tv/device-settings?device=${"c".repeat(32)}`)).settings);
    ok(kept && kept.page["tv.cards"] === "backdrops" && kept.page["u:autoplay"] === false && kept.page["u:ver:series:tt0000002"] === "a:2"
      && kept.app.controls_style === "big" && kept.app.audio_delay_ms === 80 && kept.name === "Test box",
      "device settings: the page's and the app's own are kept on the server, under the device");
    await dc.close();
    // a reinstall: the page's storage and the app's settings are gone; the device's key stays
    const [rc, rp] = await box(KEY_A, DEFAULTS);
    await rp.goto(BASE + "/#/");
    await rp.waitForFunction(() => /This TV's settings are back/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 20000 });
    const back = await rp.evaluate(() => ({ cards: store.get("tv.cards"), autoplay: store.get(ukey("autoplay")), ver: store.get(ukey("ver:series:tt0000002")), set: window.__devSet }));
    ok(back.cards === "backdrops" && back.autoplay === false && back.ver === "a:2" && back.set.length === 1
      && back.set[0].controls_style === "big" && back.set[0].frame_rate === "movies" && back.set[0].audio_delay_ms === 80 && back.set[0].pause_tv_off === false,
      "device settings: after a reinstall, the page's and the app's own come back (once), and it says so " + (back.cards ? "" : JSON.stringify(back)));
    await rp.reload();
    await rp.waitForSelector("#topbar:not([hidden])");
    await sleep(1500);
    ok(await rp.evaluate(() => window.__devSet.length === 1 && !/settings are back/.test(document.querySelector("#toast")?.textContent || "")),
      "device settings: only once (the next start keeps what's there)");
    await rc.close();
    // a new box: the profile's other TV's, all but its audio delay
    const [ec, ep] = await box(KEY_B, DEFAULTS);
    await ep.goto(BASE + "/#/");
    await ep.waitForFunction(() => /Settings from your other TV are on this one/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 20000 });
    const nb = await ep.evaluate(() => ({ cards: store.get("tv.cards"), set: window.__devSet }));
    ok(nb.cards === "backdrops" && nb.set.length === 1 && nb.set[0].controls_style === "big" && !("audio_delay_ms" in nb.set[0]),
      "device settings: a new box takes the other TV's (not its audio delay)");
    await ec.close();
  }

  {   // --- a kids profile (docs/kids-profile-plan.md): its adult's panel, Allow for kids, the device in it (its own Home), back with the PIN
    const kc = await browser.newContext({ viewport: { width: 1280, height: 860 } });   // (its own sign-in: entering it ends that session)
    const kp = await kc.newPage();
    kp.on("pageerror", (e) => console.log("PAGEERROR (kids)", e.message));
    const post = (path, body) => kp.evaluate(([p, b]) => fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), [path, body]);
    await kp.goto(BASE + "/");
    await post("/api/auth/login", { username: "viewer", password: "long enough pw" });
    await kp.goto(BASE + "/#/");
    await kp.reload();   // (signed in; the PIN comes after: a browser's page locks as it's left, once there's a PIN)
    await kp.waitForSelector("#topbar:not([hidden])");
    await post("/api/lock/pin", { pin: "2468" });
    await post("/api/tv/addon", { url: `http://127.0.0.1:${MEDIA}/addon/web/manifest.json` });   // (the test addon, as earlier tests changed it)
    await kp.evaluate(() => { location.hash = "#/account"; });
    await kp.waitForSelector("#kids-panel #kid-add", { timeout: 15000 });
    await kp.fill('#kid-add [name="name"]', "Kiddo");
    await kp.selectOption('#kid-add [name="level"]', "kids");
    await kp.click("#kid-add button");
    await kp.waitForSelector('#kids-panel [data-kid] b:has-text("Kiddo")');
    ok(true, "Kids profiles: an adult with a PIN makes one on Account");
    await kp.evaluate(() => { location.hash = "#/title/movie/tt0000001"; });
    await kp.waitForSelector("#t-kids", { timeout: 15000 }).catch(async (e) => {
      console.log("on the title page:", (await kp.evaluate(() => document.querySelector("#view")?.innerText || "")).slice(0, 300));
      throw e;
    });
    await kp.click("#t-kids");
    await kp.click('#menu:not([hidden]) .menu-item:has-text("Kiddo")');
    await kp.waitForFunction(() => /can watch it now/.test(document.querySelector("#toast")?.textContent || ""));
    ok(true, "Allow for kids: on a title's page, for one of their kids");
    await kp.evaluate(() => { location.hash = "#/account"; });
    await kp.waitForSelector('#kids-panel [data-act="enter"]');
    ok(/Test Movie/.test(await kp.textContent("#kids-panel")), "the panel lists what's allowed for that kid");
    ok(await kp.$('#kids-panel select[data-act="bed_school"]') && await kp.$('#kids-panel select[data-act="bed_weekend"]'), "the panel: bedtime, school nights apart");
    const bed = await kp.evaluate(() => { const d = new Date(Date.now() - 120000); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; });
    const kidId = await kp.evaluate(async () => (await (await fetch("/api/kids")).json()).kids[0].id);
    await post(`/api/kids/${kidId}`, { bed_school: bed, bed_weekend: bed });   // (a bedtime two minutes ago, every night)
    await kp.click('#kids-panel [data-act="enter"]');
    await kp.click('#menu:not([hidden]) .menu-item:has-text("Yes")');
    await kp.waitForFunction(() => /Hi, Kiddo/.test(document.querySelector("#view h1")?.textContent || ""), null, { timeout: 20000 });
    ok(await kp.evaluate(() => document.body.classList.contains("kid") && getComputedStyle(document.querySelector('[data-nav="foryou"]')).display === "none"
      && getComputedStyle(document.querySelector("#top-alerts")).display === "none"), "the device in the kids profile: its own Home; For you and the bell hidden");
    await kp.waitForFunction(() => !document.querySelector("#kid-rows .spinner"), null, { timeout: 20000 });
    ok(await kp.evaluate(() => [...document.querySelectorAll("#kid-rows h2")].map((h) => h.textContent).includes("Movies")), "its Home: movies for its level");
    // (0.2.273) the new look on a kids profile, now that its piece is whole (N21): its own Home, the bedtime cover, Ask to
    // watch in a search, and Leave with its grown-up's PIN (further down)
    await kp.goto(BASE + "/next/#/");
    await kp.waitForFunction(() => /Hi, Kiddo/.test(document.querySelector('[data-ui="kids-home"] h1')?.textContent || ""), null, { timeout: 20000 });
    await kp.waitForFunction(() => /Movies/.test(document.querySelector('[data-ui="kids-home"]')?.innerText || ""), null, { timeout: 20000 });
    ok(true, "the new look on a kids profile: its own Home (Hi, Kiddo), with movies for its level");
    // (0.2.274) the new look's other pages on a kids profile: none fails on what Encore's kids gate refuses
    const kidBad = [], badRx = /Could not load[^\n]*|couldn't be loaded|Not in the kids profile|Encore answered \d+/;
    for (const [where, path] of [["Discover", "/next/#/discover"], ["Calendar", "/next/#/calendar"], ["Favourites", "/next/#/favourites"],
      ["Activity", "/next/#/history"], ["Live TV", "/next/#/live"], ["Settings", "/next/#/settings?tab=account"]]) {
      await kp.goto(BASE + path);
      await kp.reload();
      await kp.waitForTimeout(2500);
      const said = (await kp.evaluate(() => document.querySelector("main")?.innerText || document.body.innerText)).match(badRx);
      if (said) kidBad.push(`${where}: ${said[0]}`);
    }
    ok(!kidBad.length, "the new look's pages on a kids profile: none fails on what its gate refuses" + (kidBad.length ? ` (${kidBad.join("; ")})` : ""));
    // (0.2.276) and no Cast to a screen in its navigation (a kid's remote for the household's screens)
    ok(await kp.locator("[data-ui=sidebar] nav [data-name=activity]").count() > 0 && !(await kp.locator("[data-ui=sidebar] nav [data-name=screens]").count()),
      "the new look on a kids profile: no Cast to a screen in its navigation");
    // (0.2.284) and no YouTube tab: a kids profile's channels are on its Home
    ok(!(await kp.locator("[data-ui=sidebar] nav [data-name=youtube]").count()), "the new look on a kids profile: no YouTube tab");
    await kp.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
    await kp.reload();
    await kp.getByRole("button", { name: /^(Play|Resume)/ }).first().click({ timeout: 15000 });
    const kbed = '[data-ui="dialog"][data-name="kids-bedtime"]';
    await kp.waitForSelector(`${kbed} [data-more]`, { timeout: 15000 });
    ok(await kp.$$eval(`${kbed} [data-more]`, (b) => b.length) === 3 && /It's bedtime/.test(await kp.locator(kbed).innerText())
      && !!(await kp.$(`${kbed} [data-ui="pin-pad"] [data-k="ok"]`)), "the new look at bedtime: nothing new starts; ask for 15, 30 or 60 more minutes, or the grown-up's PIN");
    await kp.click(`${kbed} [data-more="15"]`);   // (0.2.274: its grown-up answers it in the new look, further down)
    await kp.waitForFunction(() => /Asked viewer/.test(document.body.innerText), null, { timeout: 15000 });
    await kp.goto(BASE + "/next/#/search?q=Another");
    await kp.reload();
    const klock = await kp.waitForSelector('[data-ui="kids-locked"] button:has-text("Another Film")', { timeout: 20000 });
    ok(!/Another Film/.test(await kp.evaluate(() => [...document.querySelectorAll('[data-row="search:movies"]')].map((r) => r.innerText).join(" "))),
      "the new look's search on a kids profile: a title it may not see is only its name, under Ask to watch");
    await klock.click();
    await kp.click('[data-name="kids-ask-pin"]');
    for (const k of ["2", "4", "6", "8", "ok"]) await kp.click(`[data-ui="pin-pad"][data-name="kids-ask"] [data-k="${k}"]`);
    await kp.waitForFunction(() => /Allowed for today/.test(document.body.innerText), null, { timeout: 15000 });
    ok(true, "Ask to watch: its grown-up's PIN here allows it for today");
    await kp.goto(BASE + "/#/");
    await kp.waitForFunction(() => /Hi, Kiddo/.test(document.querySelector("#view h1")?.textContent || ""), null, { timeout: 20000 });
    await kp.evaluate(() => { location.hash = "#/watch/vvvvvvvvvv1"; });
    await kp.waitForFunction(() => /It's bedtime/.test(document.querySelector(".kid-bed h1")?.textContent || ""), null, { timeout: 15000 });
    ok(await kp.$$eval(".kid-bed [data-more]", (b) => b.length) === 3, "bedtime: nothing new starts; ask for 15, 30 or 60 more minutes");
    for (const k of ["2", "4", "6", "8", "ok"]) await kp.click(`#kid-bed-pad [data-k="${k}"]`);
    await kp.waitForFunction(() => /30 more minutes/.test(document.querySelector("#toast")?.textContent || "") && !document.querySelector("#kid-bed"), null, { timeout: 15000 });
    ok(true, "bedtime: its adult's PIN on the TV gives 30 more minutes");
    // Leave the kids profile: today's Account has its PIN pad; the new look's Account too (0.2.273)
    await kp.goto(BASE + "/#/account");
    await kp.waitForSelector("#kid-leave .kid-pad", { timeout: 20000 });
    ok(true, "today's Account on a kids profile: Leave, with its PIN pad");
    await kp.goto(BASE + "/next/#/settings?tab=account");
    await kp.click('button[data-name="kids-leave"]', { timeout: 20000 });
    const kleave = '[data-ui="pin-pad"][data-name="kids-leave"]';
    for (const k of ["1", "1", "1", "1", "ok"]) await kp.click(`${kleave} [data-k="${k}"]`);
    await kp.waitForFunction((sel) => /Wrong PIN/.test(document.querySelector(`${sel} [data-ui="pin-msg"]`)?.textContent || ""), kleave);
    ok(true, "Leave the kids profile: a wrong PIN is refused");
    for (const k of ["2", "4", "6", "8"]) await kp.click(`${kleave} [data-k="${k}"]`);
    await Promise.all([kp.waitForEvent("load", { timeout: 20000 }), kp.click(`${kleave} [data-k="ok"]`)]);   // (back to the adult: the page starts again)
    ok((await kp.evaluate(async () => (await (await fetch("/api/me")).json()).username)) === "viewer",
      "Leave the kids profile: the adult's PIN (a pad the remote can use) takes the device back");
    // (0.2.360) the new look has today's PIN lock: a page left (a reload too) with nothing playing locks a profile with a
    // PIN, so after each reload below its number pad takes the grown-up's PIN
    const unlockPad = async () => {
      if (!(await kp.waitForSelector("#pinlock .pl-pad", { timeout: 8000 }).then(() => true, () => false))) return;
      for (const k of ["2", "4", "6", "8", "ok"]) await kp.click(`#pinlock [data-k="${k}"]`);
      await kp.waitForFunction(() => !document.querySelector("#pinlock"), null, { timeout: 15000 });
    };
    // (0.2.274) the grown-up's side in the new look: the asks bar on every page, Kids profiles in Settings → Account, Allow for kids
    const kasks = await kp.waitForSelector('[data-ui="kid-asks"]', { timeout: 30000 });
    ok(/15 more minutes/.test(await kasks.innerText()), "the new look: a kid's ask, in a bar at the bottom for its grown-up (" + (await kasks.innerText()).replace(/\s+/g, " ").slice(0, 60) + ")");
    await kp.click('[data-ui="kid-asks"] [data-answer="no"]');
    await kp.waitForFunction(() => /Said no/.test(document.body.innerText) && !document.querySelector('[data-ui="kid-asks"]'), null, { timeout: 15000 });
    ok(true, "the asks bar: No answers it, and it goes");
    await kp.goto(BASE + "/next/#/settings?tab=account");
    await kp.reload();
    await unlockPad();
    const kcard = '[data-ui="kids-profiles"] [data-kid][data-name="Kiddo"]';
    await kp.waitForSelector(kcard, { timeout: 20000 });
    ok(/said no/.test(await kp.locator('[data-ui="kids-asklist"]').innerText()), "the new look's Settings → Account: Kids profiles, with their asks and what was said");
    await kp.click(`${kcard} [data-act="activity"]`);
    await kp.waitForFunction((sel) => /This week:/.test(document.querySelector(`${sel} [data-ui="kid-activity"]`)?.innerText || ""), kcard, { timeout: 15000 });
    ok(/Another/.test(await kp.locator(`${kcard} [data-ui="kid-activity"]`).innerText()), "Kids profiles: what Kiddo watched and searched this week");
    await kp.goto(BASE + "/next/#/item/movie:tt0000003");
    await kp.reload();
    await unlockPad();
    await kp.click('button[data-name="allow-for-kids"]', { timeout: 20000 });
    await kp.click('[data-ui="dialog"][data-name="allow-for-kids"] button:has-text("Kiddo")');
    await kp.waitForFunction(() => /Kiddo can watch it now/.test(document.body.innerText), null, { timeout: 15000 });
    ok((await kp.evaluate(async () => (await (await fetch("/api/kids")).json()).kids[0].allowed.map((a) => a.key))).includes("movie:tt0000003"),
      "the new look's Allow for kids on a title's page: Kiddo can watch it");
    await kp.goto(BASE + "/next/#/settings?tab=account");
    await kp.reload();
    await unlockPad();
    await kp.click(`${kcard} button[aria-label="Not allowed any more: Another Film"]`, { timeout: 20000 });
    await kp.waitForFunction(async () => !(await (await fetch("/api/kids")).json()).kids[0].allowed.length, null, { timeout: 15000, polling: 500 });
    ok(true, "Kids profiles: a title taken off what Kiddo is allowed");
    await kp.evaluate(async () => {
      for (const k of (await (await fetch("/api/kids")).json()).kids) await fetch(`/api/kids/${k.id}`, { method: "DELETE" });
      await fetch("/api/lock/pin/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ current: "2468" }) });
    });
    await kc.close();
  }

  {   // --- Who's watching? on a TV box (server/devices.py): the profiles signed in on it, and a TV locked to a kids profile
    const wc = await browser.newContext({ viewport: { width: 960, height: 540 }, userAgent: "Mozilla/5.0 (Linux; Android 12) EncoreTVAndroid/1.0.999" });
    await wc.addInitScript(FAKE);
    await wc.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; window.EncoreTVAndroid.deviceName = () => "Kids room TV"; });
    const opened = async () => {   // (the app starting: a new page, so a new run)
      const p = await wc.newPage();
      p.on("pageerror", (e) => console.log("PAGEERROR (who)", e.message));
      await p.goto(BASE + "/#/");
      return p;
    };
    const post = (p, path, body) => p.evaluate(([u, b]) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), [path, body]);
    await page.evaluate(() => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "robin", password: "password99" }) }));
    let wp = await wc.newPage();
    await wp.goto(BASE + "/");
    await post(wp, "/api/auth/login", { username: "viewer", password: "long enough pw" });
    await post(wp, "/api/auth/logout", { switch: true });   // (Add a profile)
    await post(wp, "/api/auth/login", { username: "robin", password: "password99" });
    await wp.close();
    wp = await opened();
    await wp.waitForSelector("#who .who-tile", { timeout: 15000 });
    const names = await wp.$$eval("#who .who-name", (n) => n.map((x) => x.textContent));
    ok(JSON.stringify(names) === JSON.stringify(["viewer", "robin", "Add a profile"]), "Who's watching? as the app starts on a TV box: the profiles signed in on it " + JSON.stringify(names));
    ok(await wp.evaluate(() => document.activeElement?.closest(".who-tile.current") !== null), "Who's watching?: the remote starts on who's in now");
    await wp.keyboard.press("ArrowLeft");
    ok(await wp.evaluate(() => !!document.activeElement?.closest("#who")), "Who's watching?: the remote stays on it");
    // the app's Back on it: Not now (it asked for Back, then did nothing with it: the UI audit)
    const wanted = () => wp.evaluate(() => window.__fake.log.filter((l) => l[0] === "backWanted").at(-1)?.[1]);
    ok(await wanted() === true, "Who's watching?: the app is told Back is the page's");
    await wp.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
    await wp.waitForFunction(() => !document.querySelector("#who"));
    ok(await wanted() === false && /Hi, robin/.test(await wp.textContent("#view h1")), "Who's watching?: Back is Not now (who's in stays in)");
    await wp.evaluate(() => Who.open());
    await wp.waitForSelector("#who .who-tile.current");
    await wp.click('#who .who-tile:has-text("viewer")');
    await wp.waitForFunction(() => /Hi, viewer/.test(document.querySelector("#view h1")?.textContent || "") && !document.querySelector("#who"), null, { timeout: 20000 });
    ok(true, "Who's watching?: a profile with no PIN, straight in");
    await wp.reload();
    await wp.waitForSelector("#topbar:not([hidden])");
    await wp.waitForTimeout(1000);
    ok(!(await wp.$("#who")), "Who's watching?: only as the app starts, not on a reload");
    // a TV locked to a kids profile
    await post(wp, "/api/lock/pin", { pin: "2468" });
    await post(wp, "/api/kids", { name: "Kiddo", level: "kids" });
    await wp.evaluate(() => { location.hash = "#/account"; });
    await wp.waitForSelector('.tvc-card:has-text("Lock this TV to it")', { timeout: 15000 });
    await wp.click('.tvc-card:has-text("Lock this TV to it")');   // (a TV's Account: its controls as cards)
    await wp.click('#menu:not([hidden]) .menu-item:has-text("Yes, lock it")');
    await wp.waitForFunction(() => /Hi, Kiddo/.test(document.querySelector("#view h1")?.textContent || ""), null, { timeout: 20000 });
    ok(true, "Lock this TV to a kids profile (Account): in it at once");
    await wp.evaluate(() => { location.hash = "#/account"; });
    await wp.waitForSelector("#kid-leave .kid-pad");
    ok(/locked to Kiddo's profile/.test(await wp.textContent("#view")), "the kids profile's Account says the TV is locked to it");
    for (const k of ["2", "4", "6", "8", "ok"]) await wp.click(`#kid-leave [data-k="${k}"]`);
    await wp.waitForFunction(() => /Hi, viewer/.test(document.querySelector("#view h1")?.textContent || "") && /for now/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 20000 });
    ok(true, "a locked TV: the adult's PIN takes it out for now, and says so");
    await wp.close();
    wp = await opened();
    await wp.waitForFunction(() => /Hi, Kiddo/.test(document.querySelector("#view h1")?.textContent || ""), null, { timeout: 20000 });
    ok(!(await wp.$("#who")), "a locked TV: the app starting again goes back into the kids profile (no Who's watching?)");
    // (a page load, not just its address: a full run's page is often on Account already, drawn before the PIN and the lock)
    await page.goto(BASE + `/?fresh=${Date.now()}#/account`);
    try { await page.waitForSelector('#kids-panel [data-act="unlock"]', { timeout: 15000 }); }
    catch (e) {   // (what the page showed instead: a full run once got here differently from a short one)
      console.log("DIAG unlock", JSON.stringify(await page.evaluate(async () => ({ hash: location.hash, h1: document.querySelector("#view h1")?.textContent,
        panel: document.querySelector("#kids-panel")?.innerText?.slice(0, 400), body: document.body.className, layout: document.body.dataset.layout,
        lock: await (await fetch("/api/lock/state")).json(), me: (await (await fetch("/api/auth/state")).json()).user?.username,
        kids: (await (await fetch("/api/kids")).json()).kids?.map((k) => ({ name: k.name, locked: k.locked })) }))));
      throw e;
    }
    ok(/Kids room TV/.test(await page.textContent("#kids-panel")), "the adult's other devices: which TV is locked to it");
    await page.click('#kids-panel [data-act="unlock"]');
    await page.waitForFunction(() => /Unlocked/.test(document.querySelector("#toast")?.textContent || ""));
    ok(true, "unlocked from another device");
    await post(wp, "/api/kids/leave", { pin: "2468" });
    await wp.evaluate(async () => {
      for (const k of (await (await fetch("/api/kids")).json()).kids) await fetch(`/api/kids/${k.id}`, { method: "DELETE" });
      await fetch("/api/lock/pin/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ current: "2468" }) });
    });
    await wc.close();
    await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => fetch(`/api/admin/users/${d.users.find((u) => u.username === "robin").id}`, { method: "DELETE" })));
  }

  // --- a TV box with no keyboard: it shows a code, a signed-in phone enters it under Account
  const kctx = await browser.newContext({ viewport: { width: 960, height: 540 } });
  await kctx.addInitScript(FAKE);
  await kctx.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; });
  const kb = await kctx.newPage();
  await kb.goto(BASE + "/");
  await kb.waitForFunction(() => /^[A-Z2-9]{4}-[A-Z2-9]{4}$/.test(document.querySelector("#gate-code-n")?.textContent || ""));
  const code = await kb.textContent("#gate-code-n");
  ok(await kb.isVisible("#gate-code"), "TV sign-in: shows a code to enter on a phone");
  await kb.waitForFunction(() => document.activeElement?.name === "username", null, { timeout: 5000 }).catch(() => {});
  const gateFocus = await kb.evaluate(() => { const a = document.activeElement;
    return { ok: a?.name === "username" && a.readOnly && !window.__fake.log.some((l) => l[0] === "showKeyboard"), on: a?.name || a?.id || a?.tagName, who: !!document.querySelector("#who") }; });
  ok(gateFocus.ok, `TV sign-in: the profile name box has the focus, read-only until OK (no keyboard by itself: the audit's change 33) ${JSON.stringify(gateFocus)}`);
  {   // the server out of reach as the TV starts: Try again has the focus, so OK tries again
    const off = await kctx.newPage();
    await off.addInitScript(() => { const real = window.fetch;
      window.fetch = (u, o) => (/\/api\/auth\/state/.test(String(u)) ? Promise.reject(new TypeError("Failed to fetch")) : real(u, o)); });
    await off.goto(BASE + "/");
    await off.waitForSelector("#gate-retry", { timeout: 15000 });
    const onRetry = await off.evaluate(() => document.activeElement?.id || document.activeElement?.tagName);
    ok(onRetry === "gate-retry", `TV: Can't reach your server has Try again in focus (the audit's change 33; on ${onRetry})`);
    await off.close();
  }
  await shot(kb, "tv-sign-in-code");
  await page.goto(BASE + "/#/account");
  await page.waitForSelector("#link-code");
  await page.fill("#link-code", code.toLowerCase());
  await page.click("#link-form button[type=submit]");
  await kb.waitForSelector("#topbar:not([hidden])", { timeout: 15000 });
  ok(true, "TV sign-in: the TV signs itself in once the phone confirms");
  await kctx.close();

  {   // --- a screen whose stream the server refused (a restart behind Tailscale, too many open) listens again by itself
    const rc = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
    await rc.addInitScript(FAKE);
    await rc.addInitScript(() => { try { localStorage.setItem("tv.screenId", JSON.stringify("comebacktv0001")); } catch { /* fine */ }
      window.__isTV = true; const b = window.EncoreTVAndroid; b.isTV = () => true; b.deviceName = () => "Comeback TV";
      // the screen's first stream is answered with an error (a bad id: 400), as a restarting server's would be
      const ES = window.EventSource; let first = true; window.__esRefused = 0;
      window.EventSource = class extends ES {
        constructor(u, o) {
          const bad = first && /\/screens\/events\?/.test(u); first = first && !bad;
          super(bad ? String(u).replace(/id=[^&]*/, "id=bad!") : u, o);
          if (bad) this.addEventListener("error", () => { if (this.readyState === ES.CLOSED) window.__esRefused++; });
        }
      };
    });
    const r = await rc.newPage();
    r.on("pageerror", (e) => console.log("PAGEERROR (comeback tv)", e.message));
    await r.goto(BASE + "/#/");
    await r.waitForFunction(() => window.__esRefused === 1, null, { timeout: 10000 });
    await r.waitForFunction(() => Screen.listening, null, { timeout: 10000 });
    await waitFor(page, () => fetch("/api/tv/screens").then((x) => x.json()).then((d) => d.screens.some((x) => x.id === "comebacktv0001")));
    ok(true, "screens: a TV whose stream was refused listens again by itself, and phones list it");
    await rc.close();
  }

  {   // --- pairing by a code or QR (Account → Pair a phone; the UI audit's Q5): a phone on another profile controls this TV
    const tc = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
    await tc.addInitScript(FAKE);
    await tc.addInitScript(() => { try { localStorage.setItem("tv.screenId", JSON.stringify("pairstudytv01")); } catch { /* fine */ }
      window.__isTV = true; const b = window.EncoreTVAndroid; b.isTV = () => true; b.deviceName = () => "Study TV"; });
    const t = await tc.newPage();
    t.on("pageerror", (e) => console.log("PAGEERROR (pair tv)", e.message));
    await t.goto(BASE + "/#/account");
    await waitFor(page, () => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.some((x) => x.id === "pairstudytv01")));
    await t.waitForSelector('.tvc-card[data-ctl="pair-show"]', { timeout: 15000 });
    // (the page draws its button again under the card, as its refresh can: OK still reaches the one there now)
    await t.evaluate(() => { const b = document.querySelector("#pair-show"); b.replaceWith(b.cloneNode(true)); });
    await t.focus('.tvc-card[data-ctl="pair-show"]'); await t.keyboard.press("Enter");
    await t.waitForFunction(() => /^\d{3} \d{3}$/.test(document.querySelector("#menu #pair-code")?.textContent || ""), null, { timeout: 10000 });
    const code = (await t.textContent("#menu #pair-code")).replace(/\D/g, "");
    await t.waitForSelector("#menu #pair-qr svg", { timeout: 10000 });
    ok(/Nobody's paired yet/.test(await t.textContent("#menu #pair-now")), "pairing: the TV's Account → Pair a phone shows a code and its QR, in a sheet over its cards");
    await shot(t, "tv-pair-code");
    await page.evaluate(() => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "pal", password: "password99" }) }));
    const fc = await browser.newContext({ viewport: { width: 400, height: 800 }, isMobile: true, hasTouch: true });
    const f = await fc.newPage();
    f.on("pageerror", (e) => console.log("PAGEERROR (pair phone)", e.message));
    await f.goto(BASE + "/");
    await f.evaluate(() => fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "pal", password: "password99" }) }));
    await f.goto(BASE + "/?fresh=1#/");   // (signed in now: the page as it loads)
    await f.waitForSelector("#topbar:not([hidden])", { timeout: 15000 });
    f.evaluate(() => pickScreen());
    await f.waitForFunction(() => /No screen found/.test(document.querySelector("#menu .menu-title")?.textContent || "") && /Pair with a TV's code/.test(document.querySelector("#menu")?.textContent || ""), null, { timeout: 10000 });
    ok(true, "pairing: another profile's phone with no screen of its own is offered Pair with a TV's code");
    await f.click("#menu .menu-item >> text=Pair with a TV's code");
    await f.waitForSelector("#pair-in", { timeout: 10000 });
    await f.fill("#pair-in", code === "000000" ? "111111" : "000000");
    await f.click("#pair-go");
    await f.waitForFunction(() => /isn't right/.test(document.querySelector("#pair-msg")?.textContent || ""), null, { timeout: 10000 });
    ok(true, "pairing: a wrong code says so");
    await f.goto(BASE + `/#/pair/${code}`);   // (what the TV's QR opens)
    await f.waitForFunction(() => location.hash.startsWith("#/remote/pairstudytv01"), null, { timeout: 15000 });
    await f.waitForFunction(() => /Study TV/.test(document.querySelector(".remote")?.textContent || ""), null, { timeout: 10000 });
    ok(true, "pairing: the QR's link pairs that phone, and it's the TV's remote");
    await t.waitForFunction(() => /Paired now: pal/.test(document.querySelector("#menu #pair-now")?.textContent || ""), null, { timeout: 10000 });
    ok(true, "pairing: the TV's sheet says who paired");
    {   // (0.2.335, b1) the new look's Settings → Account: Pair with a TV (a wrong code says so), and a paired TV's Remote
      // opens the new look's own remote
      await f.goto(BASE + "/next/#/settings?tab=account");
      await f.locator("[data-name=pair-open]").click({ timeout: 20000 });
      const dlg = f.locator("[role=dialog]:has(input[name=pair-code])");
      await dlg.locator("input[name=pair-code]").fill(code === "000000" ? "111111" : "000000");
      await dlg.getByRole("button", { name: "Pair", exact: true }).click();
      const wrong = await f.waitForFunction(() => /isn't right/.test(document.querySelector("[role=dialog]:has(input[name=pair-code])")?.textContent || ""), null, { timeout: 10000 }).then(() => true, () => false);
      await f.keyboard.press("Escape");
      const row = f.locator("[data-name=account-screen-remote]").first();
      await row.click({ timeout: 15000 });
      const says = await f.waitForFunction(() => /Study TV/.test(document.querySelector("[data-ui=screen-remote]")?.closest("[role=dialog]")?.textContent || document.querySelector("[data-ui=screen-remote]")?.textContent || ""), null, { timeout: 10000 }).then(() => true, () => false);
      ok(wrong && says && f.url().includes("/next/"), "the new look's Account: Pair with a TV (a wrong code says so), and a paired TV's Remote is the new look's own " + JSON.stringify({ wrong, says }));
      await f.locator("[data-ui=screen-remote] [data-name=remote-leave]").click({ timeout: 10000 }).catch(() => f.keyboard.press("Escape"));   // (0.2.419: closing it alone would go on casting)
    }
    {   // (0.2.421, the audit's c3) setting screens up in the new look
      const dlg = f.locator("[role=dialog]:has(input[name=pair-code])");
      const remoteSays = () => f.waitForFunction(() => /Study TV/.test(document.querySelector("[data-ui=screen-remote]")?.closest("[role=dialog]")?.textContent || ""), null, { timeout: 20000 }).then(() => true, () => false);
      // the screen picker has Pair with a TV's code…
      await f.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
      await f.locator("[data-ui=item-action][data-name=play-on]").first().click({ timeout: 20000 });
      await f.locator("[data-ui=dialog][data-name=screens] [data-name=screens-pair]").click({ timeout: 15000 });
      const fromPicker = await dlg.waitFor({ timeout: 10000 }).then(() => true, () => false);
      ok(fromPicker, "(0.2.421) the new look: the screen picker has Pair with a TV's code…, which opens Pair with a TV");
      await f.keyboard.press("Escape");
      // the TV's QR (today's page's link), on a device with the new look on: the new look pairs, and it's the TV's remote
      await f.evaluate(() => localStorage.setItem("encore.newLook", "1"));
      await f.goto("about:blank");
      await f.goto(BASE + `/#/pair/${code}`);
      const paired = await remoteSays();
      ok(paired && new URL(f.url()).pathname === "/next/", `(0.2.421) the new look: the TV's pairing QR opens the new look, which pairs at once and opens the TV's remote (${paired}, ${f.url().replace(BASE, "")})`);
      await f.locator("[data-ui=screen-remote] [data-name=remote-leave]").click({ timeout: 10000 }).catch(() => {});
      // Settings → Account: Use this device as a screen, and its name
      await f.goto(BASE + "/next/#/settings?tab=account");
      const sw = f.locator("[data-name=encore-screen] [role=switch]").first();
      await sw.waitFor({ timeout: 20000 });
      const wasOn = await sw.getAttribute("aria-checked");
      const mine = (name) => waitFor(f, (name) => fetch("/api/tv/screens").then((r) => r.json()).then((d) => d.screens.some((x) => x.name === name)), name, { timeout: 15000 }).catch(() => false);
      await sw.click();
      await f.locator("[data-name=encore-screen] input[name=screen-name]").fill("Pal's laptop");
      await f.locator("[data-name=encore-screen] input[name=screen-name]").press("Enter");
      const listed = await mine("Pal's laptop");
      ok(wasOn === "false" && listed && await f.evaluate(() => localStorage.getItem("tv.screen") === "true" && localStorage.getItem("tv.screenName") === JSON.stringify("Pal's laptop")),
        `(0.2.421) the new look's Account: Use this device as a screen and its name, kept as today's page keeps them; the device is listed as a screen under that name (${wasOn}, ${listed})`);
      await sw.click();
      ok(await waitFor(f, () => fetch("/api/tv/screens").then((r) => r.json()).then((d) => !d.screens.some((x) => x.name === "Pal's laptop")), null, { timeout: 15000 }).catch(() => false),
        "(0.2.421) the new look's Account: …and off again, it's no longer listed");
      await f.evaluate(() => { localStorage.removeItem("encore.newLook"); localStorage.removeItem("tv.screen"); localStorage.removeItem("tv.screenName"); });
    }
    await t.click("#menu .menu-item >> text=Done");
    await t.waitForSelector('.tvc-card[data-ctl="pair-off"]', { timeout: 10000 });
    await t.focus('.tvc-card[data-ctl="pair-off"]'); await t.keyboard.press("Enter");
    await waitFor(f, () => fetch("/api/tv/screens").then((r) => r.json()).then((d) => !d.screens.length));
    ok(true, "pairing: Unpair everyone (on the TV): that phone doesn't list it any more");
    await fc.close();
    await tc.close();
    await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => fetch(`/api/admin/users/${d.users.find((u) => u.username === "pal").id}`, { method: "DELETE" })));
  }

  {   // --- (0.2.278, the owner's N48) the new look on this device, in the app: a switch on today's Account, the app opens
    // at it, their player hands what plays to the app's own, and its Settings bring you back
    const nlc = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
    await nlc.addInitScript(FAKE);
    const nl = await nlc.newPage();
    const nlErrs = [];
    nl.on("pageerror", (e) => nlErrs.push(e.message));
    const keys = () => nl.evaluate(() => [localStorage.getItem("encore.newLook"), localStorage.getItem("encore.next.appPlayer")].join());
    await nl.goto(BASE + "/#/account");
    const nlBtn = nl.locator(".upd-panel #upd-next-app");
    await nlBtn.waitFor({ timeout: 15000 });
    ok((await nlBtn.innerText()).trim() === "Try it" && !(await nl.$(".upd-panel #upd-next")) && await keys() === ",",
      "the new look in the app: Account → App & updates offers it for this device (off until then)");
    await Promise.all([nl.waitForURL((u) => u.pathname === "/next/", { timeout: 15000 }), nlBtn.click()]);
    ok(await keys() === "1,1", "the new look in the app: Try it turns it on for this device, with the app's player, and opens it");
    await nl.goto(BASE + "/");   // (as the app opens: its server's address)
    await nl.waitForURL((u) => u.pathname === "/next/", { timeout: 15000 });
    ok(await waitFor(nl, () => localStorage.getItem("encore.newLook.tries") === null),
      "the new look in the app: on this device the app opens at it, in place of today's Home (its pages up: no try counted)");
    // (0.2.294) the app's Back follows the new look's pages: its Home is "home", every other page goes back through its
    // history (a "tab" left from today's page sent Back to Home, and leaving the player stopped the video)
    ok(await waitFor(nl, () => window.__fake.log.filter((l) => l[0] === "setBack").at(-1)?.[1] === "home"),
      "the new look in the app: on its Home it tells the app Back is Home's");
    await nl.goto(BASE + "/next/#/live");
    ok(await waitFor(nl, () => window.__fake.log.filter((l) => l[0] === "setBack").at(-1)?.[1] === ""),
      "the new look in the app: on another page it tells the app Back goes back (not a tab's way home)");
    await nl.goto(BASE + "/#/library");
    await nl.waitForSelector("#topbar:not([hidden])", { timeout: 15000 });
    await nl.waitForTimeout(1500);
    ok(await nl.evaluate(() => location.pathname + location.hash) === "/#/library", "the new look in the app: today's other pages (a link, the player, a remote) still open there");
    {   // (0.2.413, the audit's likely bugs, b1) a phone in the app
      // a notification's tap (the app opens its link at today's page, Alerts.kt) goes on to the new look's own page
      await nl.goto(BASE + "/next/#/");   // (from another page: a goto that changes only the hash keeps today's page as it is)
      await nl.goto(BASE + "/#/alerts");
      const noteAt = await nl.waitForURL((u) => u.pathname === "/next/" && u.hash === "#/alerts", { timeout: 15000 }).then(() => true, () => false);
      ok(noteAt, "(0.2.413) the new look in the app (a phone): a notification's tap opens the new look's New for you, not today's (" + nl.url() + ")");
      await nl.goto(BASE + "/#/title/series/tt0000002");
      const showAt = await nl.waitForURL((u) => u.pathname === "/next/" && /item(\/|%2F)series(:|%3A)tt0000002/.test(u.hash), { timeout: 15000 }).then(() => true, () => false);
      ok(showAt, "(0.2.413) the new look in the app (a phone): a notification for a show opens its page in the new look (" + nl.url() + ")");
      // (what the new look itself sends to today's page, the player among them, stays there)
      await nl.goto(BASE + "/next/#/settings?tab=account");
      await nl.locator("[data-ui=settings-card][data-name=encore-more] button").first().click({ timeout: 15000 });   // (Your other settings: Open)
      await nl.waitForSelector("#topbar:not([hidden])", { timeout: 15000 }).catch(() => {});
      await nl.waitForTimeout(1500);
      ok(await nl.evaluate(() => location.pathname + location.hash) === "/#/account",
        "(0.2.413) the new look in the app: what the new look itself opens on today's page (Your other settings) stays on today's page (" + nl.url() + ")");
      // Back with a menu open (a phone): the app is told, and its Back closes the menu (it went back a page, and left the
      // app from Home)
      await nl.goto(BASE + "/next/#/search?q=cats&in=youtube");
      const homeCard = nl.locator('a[href*="video:vvvvvvvvvv"]').first();
      await homeCard.waitFor({ timeout: 20000 }).catch(() => {});
      await nl.evaluate(() => { window.__fake.log.length = 0; });
      await homeCard.click({ button: "right" }).catch(() => {});
      const hMenu = await nl.waitForSelector("[data-ui=item-menu]", { timeout: 10000 }).then(() => true, () => false);
      const hAsked = await waitFor(nl, () => window.__fake.log.filter((l) => l[0] === "backWanted").at(-1)?.[1] === true, null, { timeout: 5000 }).catch(() => false);
      await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
      const hShut = await nl.waitForSelector("[data-ui=item-menu]", { state: "detached", timeout: 5000 }).then(() => true, () => false);
      const hFreed = await waitFor(nl, () => window.__fake.log.filter((l) => l[0] === "backWanted").at(-1)?.[1] === false, null, { timeout: 5000 }).catch(() => false);
      ok(hMenu && !!hAsked && hShut && !!hFreed && /^#\/search\?/.test(await nl.evaluate(() => location.hash)),
        `(0.2.413) the new look in the app (a phone): an open menu asks the app for Back, and Back closes it, staying on the page (${hMenu}, ${!!hAsked}, ${hShut}, ${!!hFreed}, ${nl.url()})`);
      // (back on today's page, as before these checks: what follows opens the new look afresh at its page; a goto that
      // changes only the hash would add an entry the new look's router never made, and its Back from the player stops)
      await nl.goto(BASE + "/#/library");
      await nl.waitForSelector("#topbar:not([hidden])", { timeout: 15000 });
    }
    // their player hands a movie to the app's player (the bridge, lib/encore/app-engine.ts): no <video> of its own
    await nl.evaluate(() => { window.__fake.log.length = 0; });
    await nl.goto(BASE + "/next/#/item/movie:tt0000047");
    const nlPlay = nl.getByRole("button", { name: /^(Play|Resume)/ }).first();
    await nlPlay.waitFor({ timeout: 15000 });
    await nlPlay.click();
    const handed = await nl.waitForFunction(() => window.__fake.log.find((l) => l[0] === "play")?.[1], null, { timeout: 30000 }).then((h) => h.jsonValue(), () => null);
    ok(!!handed && /tt0000047/.test(handed.id) && /^https?:\/\/[^/]+\/api\/tv\/addon\/media\/movie\/tt0000047\//.test(handed.url)
      && await nl.evaluate(() => location.pathname) === "/next/",
      "the new look in the app: Play hands the movie to the app's own player, staying in the new look" + (handed ? "" : " (" + await nl.evaluate(() => location.href) + ")"));
    // (0.2.281, the owner's report: "The new look doesn't playback video on android") the app's video view shown with
    // it, as today's page does; the app's Back on it goes back to the page, and the video stops and goes
    ok(await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "showVideo" && l[1] === true)),
      "the new look in the app: the app's video view shows what plays (not out of sight)");
    // (0.2.304, the owner's TV: a YouTube video after a movie kept the movie's name) the app's controls are told the
    // title of what plays now, as today's page tells them
    const meta = await nl.evaluate(() => window.__fake.metas.at(-1) || null);
    ok(!!handed && meta?.id === handed.id && meta?.title === handed.title && !!meta.title,
      "the new look in the app: the app's controls are told this play's title (" + JSON.stringify(meta && meta.title) + ")");
    // (0.2.287, the owner's note: two play buttons and two bars) on a phone the app's video and controls are above the
    // page: under them the video's page, not a second player
    await nl.locator("[data-ui=app-watch]").waitFor({ timeout: 15000 });
    ok(/Test Movie|tt0000047|\w/.test(await nl.locator("[data-ui=app-watch-title]").innerText())
      && !(await nl.locator("[data-ui=player-controls], [data-ui=seek-bar]").count()),
      "the new look in the app (a phone): under the app's video, the video's page, not a second player");
    ok(await nl.locator("[data-name=app-watch-versions]").count() === 1, "the new look in the app (a phone): Pick a version there");
    // (0.2.295) Back on the app's video: the page again, the video playing on in the corner player, drawn by the app
    // where the page's corner player is (as today's corner()); a tap on it there: the player again
    await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "back" })));
    await nl.locator("[data-ui=mini-player]").waitFor({ timeout: 15000 });
    ok(await waitFor(nl, () => !/#\/play\//.test(location.hash) && !window.__fake.log.some((l) => l[0] === "stop")
      && window.__fake.log.filter((l) => l[0] === "showVideo").at(-1)?.[1] === false
      && window.__fake.log.filter((l) => l[0] === "videoCorner").at(-1)?.[1]?.w > 0),
      "the new look in the app: Back on the app's video leaves it, the video plays on in the corner, drawn by the app");
    await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "dockOpen" })));
    ok(await waitFor(nl, () => /#\/play\//.test(location.hash) && window.__fake.log.filter((l) => l[0] === "videoCorner").at(-1)?.[1] === null
      && window.__fake.log.filter((l) => l[0] === "showVideo").at(-1)?.[1] === true),
      "the new look in the app: a tap on the corner video opens the player again, the video above the page");
    const cornered = () => !/#\/play\//.test(location.hash) && !window.__fake.log.some((l) => l[0] === "stop")
      && window.__fake.log.filter((l) => l[0] === "videoCorner").at(-1)?.[1]?.w > 0;
    await nl.locator("[data-ui=app-watch] [data-name=app-watch-back]").click();
    ok(await waitFor(nl, cornered), "the new look in the app: the page's own Back arrow puts it in the corner too");
    await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "dockOpen" })));
    await waitFor(nl, () => /#\/play\//.test(location.hash) && window.__fake.log.filter((l) => l[0] === "videoCorner").at(-1)?.[1] === null);
    // (a phone held upright: the app's Back is the page's history, MainActivity.handleBack's goBack)
    await nl.evaluate(() => history.back());
    ok(await waitFor(nl, cornered), "the new look in the app: the phone's Back (the page's history) keeps it playing in the corner as well");
    await nl.locator("[data-ui=mini-player] [data-name=close]").click({ timeout: 15000 });
    ok(await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "stop") && window.__fake.log.filter((l) => l[0] === "videoCorner").at(-1)?.[1] === null),
      "the new look in the app: closing the corner player stops the video and empties the corner");
    // (0.2.320, the owner at 12:17 with a phone's picture) a YouTube video under the app's video: its channel, views and
    // date, its description, and Related videos (a tap plays one), as today's watch page
    await nl.evaluate(() => { window.__fake.log.length = 0; });
    await nl.goto(BASE + "/next/#/play/video:vvvvvvvvvv1?source=yt");
    await nl.locator("[data-ui=app-watch]").waitFor({ timeout: 15000 });
    ok(await waitFor(nl, () => { const l = document.querySelector("[data-ui=app-watch-line]")?.textContent || "";
      return /Fake Channel/.test(l) && /views/.test(l) && /About First Video/.test(document.querySelector("[data-ui=app-watch]")?.innerText || ""); }, null, { timeout: 20000 }).catch(() => false),
      "the new look in the app (a phone): a YouTube video's channel, views and date under its name, and its description (" + await nl.locator("[data-ui=app-watch-line]").innerText().catch(() => "") + ")");
    const nlRel = nl.locator("[data-ui=app-watch] [data-ui=youtube-related-video][data-id=vvvvvvvvvv2] a");
    await nlRel.waitFor({ timeout: 15000 }).catch(() => {});
    ok(/#\/play\/video:vvvvvvvvvv2/.test(await nlRel.getAttribute("href").catch(() => "") || ""),
      "the new look in the app (a phone): Related videos under it, a tap playing one");
    {   // (0.2.409, the owner: "I can't see YouTube comments when I am watching a YouTube video", "the next button in the
        // player doesn't work", "when I click on a video it should play it first")
      ok(await nl.evaluate(() => {
        const c = document.querySelector("[data-ui=app-watch] [data-name=youtube-comments]");
        const r = document.querySelector("[data-ui=app-watch] [data-ui=youtube-related]");
        return !!c && !!r && !!(c.compareDocumentPosition(r) & Node.DOCUMENT_POSITION_FOLLOWING);
      }), "(0.2.409) the new look in the app (a phone): a YouTube video's comments under its description, above Related (as today's watch page)");
      await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "action", what: "comments" })));
      ok(await waitFor(nl, () => !!document.querySelector("[data-ui=app-watch] [data-ui=youtube-comments-list]")
        && !document.querySelector("[data-ui=app-watch] [data-ui=youtube-comments-show]"), null, { timeout: 15000 }).catch(() => false),
        "(0.2.409) the new look in the app (a phone): the app's Comments button shows them, not only scrolls to them");
      // Next twice: the second press found the player still leaving the first video and did nothing (the onn box). What
      // comes next is your own queue's (the fake's related videos are watched by now, and Up next leaves those out).
      const nlQueue = (b) => nl.evaluate((b) => fetch("/api/tv/queue", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), b);
      await nlQueue({ op: "clear" });
      await nlQueue({ op: "add", video: { type: "video", id: "vvvvvvvvvv2", title: "Second Video" } });
      await nlQueue({ op: "add", video: { type: "video", id: "mmmmmmmmmm1", title: "Queued" } });
      await nl.reload();   // (the queue is kept 15 s in the page: a fresh one asks for it)
      await nl.locator("[data-ui=app-watch]").waitFor({ timeout: 15000 });
      // (the fake's clip stopped at once: it mustn't end and play on through the queue by itself)
      await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "video:vvvvvvvvvv1") && (window.__fake.P.hold = true), null, { timeout: 20000 });
      await nl.evaluate(() => { window.__fake.log.length = 0; });
      await nl.waitForTimeout(3000);   // (its Up next asked)
      const plays = () => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1].id).join(" → ");
      await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "next" })));
      await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 20000 }).catch(() => false);
      await nl.waitForTimeout(3000);
      await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "next" })));
      await waitFor(nl, () => window.__fake.log.filter((l) => l[0] === "play").length >= 2, null, { timeout: 20000 }).catch(() => false);
      const went = await nl.evaluate(plays);
      ok(went === "video:vvvvvvvvvv2 → video:mmmmmmmmmm1", "(0.2.409) the new look in the app: the app's Next works again on the video it moved to (" + went + ")");
      await nlQueue({ op: "clear" });
      // a YouTube video's card plays it in the app (its page is in the card's menu), as today's cards (#/watch/<id>)
      await nl.goto(BASE + "/next/#/search?q=cats&in=youtube");
      const card = nl.locator('a[href*="video:vvvvvvvvvv"]').first();
      await card.waitFor({ timeout: 20000 }).catch(() => {});
      ok(/^#\/play\/video:vvvvvvvvvv\d\?/.test(await card.getAttribute("href").catch(() => "") || ""),
        "(0.2.409) the new look in the app: a YouTube video's card plays it, not its page with Play (" + await card.getAttribute("href").catch(() => "") + ")");
      {   // (0.2.414, the audit's y1) a video tapped in a list plays on through that list, as today's fromList
        const tapped = (/video:([\w-]{11})/.exec(await card.getAttribute("href").catch(() => "") || "") || [])[1];
        await nl.evaluate(() => { window.__fake.log.length = 0; });
        await card.click({ timeout: 10000 }).catch(() => {});
        await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play") && (window.__fake.P.hold = true), null, { timeout: 20000 }).catch(() => false);
        const kept = await nl.evaluate(() => ({ ids: JSON.parse(sessionStorage.getItem("encore.ytQueue") || "[]").map((v) => v.id), feed: sessionStorage.getItem("encore.ytQueueFeed") }));
        ok(!!tapped && kept.ids[0] === tapped && kept.ids.length > 1 && kept.feed === "1",
          `(0.2.414) the new look in the app: a search result tapped makes the results after it what plays next, without the ones you've watched (${tapped}: ${kept.ids.join()}, ${kept.feed})`);
        // a list you chose (your own playlist) plays whole and in order, watched or not: Next is its next video, not a suggestion
        const V = (id, title) => ({ type: "video", id, title, channel: { name: "Fake Channel", id: "UCfakechannel00000000001" }, duration: 60 });
        const y1 = await nl.evaluate((videos) => fetch("/api/tv/playlists", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: "Roadie y1", videos }) }).then((r) => r.json()).then((d) => d.id), [V("vvvvvvvvvv2", "Second Video"), V("mmmmmmmmmm1", "Old Muxed Video"), V("vvvvvvvvvv1", "First Video")]);
        await nl.goto(BASE + "/next/#/playlists/" + y1);
        await nl.reload();   // (a fresh page: its copy of your queue and of the playlists)
        const inList = nl.locator("[data-ui=playlist-video][data-id=vvvvvvvvvv2] [data-name=playlist-open]");
        await inList.waitFor({ timeout: 20000 }).catch(() => {});
        await inList.click({ timeout: 10000 }).catch(() => {});
        await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "video:vvvvvvvvvv2") && (window.__fake.P.hold = true), null, { timeout: 20000 }).catch(() => false);
        const whole = await nl.evaluate(() => ({ ids: JSON.parse(sessionStorage.getItem("encore.ytQueue") || "[]").map((v) => v.id).join(), feed: sessionStorage.getItem("encore.ytQueueFeed") }));
        await nl.evaluate(() => { window.__fake.log.length = 0; });
        await nl.waitForTimeout(3000);   // (its Up next asked)
        await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "next" })));
        await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play"), null, { timeout: 20000 }).catch(() => false);
        const y1Next = await nl.evaluate(() => window.__fake.log.filter((l) => l[0] === "play").map((l) => l[1].id).join(" → "));
        ok(whole.ids === "vvvvvvvvvv2,mmmmmmmmmm1,vvvvvvvvvv1" && whole.feed === null && y1Next === "video:mmmmmmmmmm1",
          `(0.2.414) the new look in the app: a video tapped in your playlist plays on through it in order, watched or not (${whole.ids}, ${whole.feed}, Next → ${y1Next})`);
        await nl.evaluate((id) => { sessionStorage.removeItem("encore.ytQueue"); return fetch(`/api/tv/playlists/${id}`, { method: "DELETE" }); }, y1);
        await nl.goto(BASE + "/next/#/search?q=cats&in=youtube");
        await card.waitFor({ timeout: 20000 }).catch(() => {});
      }
      {   // (0.2.415, the audit's y2) the phone's page under a playing YouTube video: More, Play on your TV, the queue
        await nlQueue({ op: "clear" });
        await nlQueue({ op: "add", video: { type: "video", id: "vvvvvvvvvv2", title: "Second Video" } });
        await nlQueue({ op: "add", video: { type: "video", id: "mmmmmmmmmm1", title: "Queued" } });
        await nl.evaluate(() => { window.__fake.log.length = 0; location.hash = "#/play/video:vvvvvvvvvv1?source=yt"; });
        await nl.reload();   // (a fresh page: its copy of your queue)
        await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play") && (window.__fake.P.hold = true), null, { timeout: 20000 }).catch(() => false);
        const y2 = nl.locator("[data-ui=app-watch]");
        await y2.locator("[data-name=app-watch-more]").click({ timeout: 15000 }).catch(() => {});
        const y2Names = await waitFor(nl, () => { const n = [...document.querySelectorAll("[role=menu] [data-name]")].map((x) => x.dataset.name); return n.includes("not-interested") ? n.join() : null; }, null, { timeout: 10000 }).catch(() => "");
        ok(/play-next/.test(y2Names) && /add-to-queue/.test(y2Names) && /not-interested/.test(y2Names),
          "(0.2.415) the new look in the app (a phone): More under the playing video opens its menu: Play next, Add to queue, Not interested (" + y2Names + ")");
        await nl.keyboard.press("Escape");
        await nl.locator("[role=menu]").waitFor({ state: "detached", timeout: 5000 }).catch(() => {});
        // the queue on the page: Move up swaps a video with the one above it, on the server
        await y2.locator("[data-ui=youtube-queue-video][data-id=mmmmmmmmmm1] [data-name=queue-up]").click({ timeout: 15000 }).catch(() => {});
        const y2Order = await waitFor(nl, () => fetch("/api/tv/queue").then((r) => r.json()).then((d) => { const o = (d.items || []).map((v) => v.id).join(); return o.startsWith("mmmmmmmmmm1") ? o : null; }), null, { timeout: 10000 }).catch(() => "");
        ok(y2Order === "mmmmmmmmmm1,vvvvvvvvvv2", "(0.2.415) the new look in the app (a phone): Move up in your queue moves a video up one, on the server (" + y2Order + ")");
        // the app's Queue button shows your queue (it only said a related video plays next)
        await nl.evaluate(() => { document.querySelector("[data-ui=app-watch]").scrollTop = 0; window.__y2Top = document.querySelector("[data-ui=app-watch] [data-ui=youtube-queue]")?.getBoundingClientRect().top; });
        await nl.evaluate(() => window.__encoreTVNative(JSON.stringify({ type: "command", name: "action", what: "queue" })));
        const y2Moved = await waitFor(nl, () => { const q = document.querySelector("[data-ui=app-watch] [data-ui=youtube-queue]"); return !!q && (document.querySelector("[data-ui=app-watch]").scrollTop > 0 || q.getBoundingClientRect().top < innerHeight) && !/plays a related video/.test(document.body.innerText); }, null, { timeout: 8000 }).catch(() => false);
        ok(y2Moved, "(0.2.415) the new look in the app (a phone): the app's Queue button goes to your queue on the page");
        // Play on your TV: the screens to pick from, for the playing video
        await y2.locator("[data-name=app-watch-cast]").click({ timeout: 15000 }).catch(() => {});
        const y2Cast = await nl.locator("[data-ui=dialog][data-name=screens]").waitFor({ timeout: 10000 }).then(() => true, () => false);
        ok(y2Cast, "(0.2.415) the new look in the app (a phone): Play on your TV under the playing video opens the screens to play it on");
        await nl.keyboard.press("Escape");
        await nl.locator("[data-ui=dialog][data-name=screens]").waitFor({ state: "detached", timeout: 5000 }).catch(() => {});
        await nlQueue({ op: "clear" });
        await nl.goto(BASE + "/next/#/search?q=cats&in=youtube");
        await card.waitFor({ timeout: 20000 }).catch(() => {});
      }
      {   // (0.2.417, the audit's y5) a video card's menu: Share…, Go to channel, and Not interested takes the card off at once
        const y5Id = (/video:([\w-]{11})/.exec(await card.getAttribute("href").catch(() => "") || "") || [])[1];
        const y5Menu = async () => { await card.click({ button: "right", timeout: 10000 }).catch(() => {}); return waitFor(nl, () => { const n = [...document.querySelectorAll("[data-ui=item-menu] [data-name]")].map((x) => x.dataset.name); return n.includes("not-interested") ? n.join() : null; }, null, { timeout: 10000 }).catch(() => ""); };
        const y5Names = await y5Menu();
        await nl.locator("[data-ui=item-menu] [data-name=share]").click({ timeout: 10000 }).catch(() => {});
        const y5Share = await nl.locator("[data-ui=dialog][data-name=youtube-share] [data-name=share-youtube]").waitFor({ timeout: 10000 }).then(() => true, () => false);
        ok(/share/.test(y5Names) && /go-to-channel/.test(y5Names) && y5Share, "(0.2.417) the new look: a YouTube card's menu has Share… (its window opens) and Go to channel (" + y5Names + ")");
        await nl.keyboard.press("Escape");
        await nl.locator("[data-ui=dialog][data-name=youtube-share]").waitFor({ state: "detached", timeout: 5000 }).catch(() => {});
        await y5Menu();
        await nl.locator("[data-ui=item-menu] [data-name=not-interested]").click({ timeout: 10000 }).catch(() => {});
        const y5Gone = await waitFor(nl, (id) => { const a = document.querySelector(`[data-card-of="video:${id}"]`); return !!a && a.getClientRects().length === 0 && a.parentElement.getClientRects().length === 0; }, y5Id, { timeout: 8000 }).catch(() => false);
        await nl.locator("[data-sonner-toast] [data-button]", { hasText: "Undo" }).first().click({ timeout: 8000 }).catch(() => {});
        const y5Back = await waitFor(nl, (id) => (document.querySelector(`[data-card-of="video:${id}"]`)?.getClientRects().length || 0) > 0, y5Id, { timeout: 8000 }).catch(() => false);
        const y5Clear = await waitFor(nl, (id) => fetch("/api/tv/hidden").then((r) => r.json()).then((d) => !JSON.stringify(d).includes(id)), y5Id, { timeout: 8000 }).catch(() => false);
        ok(y5Gone && y5Back && y5Clear, `(0.2.417) the new look: Not interested takes the video's card off the screen at once, and Undo brings it back (${y5Id}: ${y5Gone}, ${y5Back}, ${y5Clear})`);
      }
      // (0.2.410, the owner: "In the related for a YouTube video in the new look, I'd like to be able to hold down on a
      // video and get the context menu. Such as casting it, adding to the watch later, get to the channels profile")
      await nl.goto(BASE + "/next/#/play/video:vvvvvvvvvv1?source=yt");
      await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play") && (window.__fake.P.hold = true), null, { timeout: 20000 }).catch(() => false);
      const relRow = nl.locator("[data-ui=app-watch] [data-ui=youtube-related-video][data-id=vvvvvvvvvv2] a");
      await relRow.waitFor({ timeout: 15000 }).catch(() => {});
      // (0.2.412, the owner: "click on the profile whose video I'm watching") the channel's name under the title opens it
      const chLink = nl.locator("[data-ui=app-watch] [data-name=app-watch-channel]");
      ok(await chLink.waitFor({ timeout: 15000 }).then(async () => /^#\/item\/ytchannel:UCfakechannel00000000001/.test(await chLink.getAttribute("href") || "")
        && (await chLink.innerText()).trim() === "Fake Channel" && /views/.test(await nl.locator("[data-ui=app-watch-line]").innerText()), () => false),
        "(0.2.412) the new look in the app (a phone): the channel's name under a video's title is a link to its channel, the rest of the line after it");
      const relMenu = nl.locator("[data-ui=item-menu]");
      const menuNames = () => relMenu.locator("[role=menuitem]").evaluateAll((a) => a.map((e) => e.dataset.name).join(","));
      await relRow.click({ button: "right" });
      await relMenu.waitFor({ timeout: 10000 }).catch(() => {});
      const names = await menuNames().catch(() => "");
      ok(["play", "play-on", "later-add", "save-to-playlist", "add-to-queue", "go-to-channel"].every((n) => names.split(",").includes(n)),
        "(0.2.410) the new look in the app (a phone): a Related video's menu (a hold, or a right click): Play on another device, Watch later, Save to playlist, Go to channel (" + names + ")");
      await relMenu.locator("[data-name=later-add]").click().catch(() => {});
      const laterIds = () => nl.evaluate(() => fetch("/api/tv/later?mine=1").then((r) => r.json()).then((d) => (d.items || []).map((v) => v.id).join(",")));
      const laterHas = async (want) => { for (let i = 0; i < 20; i++) { if ((await laterIds()).split(",").includes("vvvvvvvvvv2") === want) return true; await nl.waitForTimeout(250); } return false; };
      ok(await laterHas(true),
        "(0.2.410) the new look in the app: Save to Watch later from a Related video's menu saves it");
      await relRow.click({ button: "right" });
      await relMenu.locator("[data-name=later-remove]").click({ timeout: 10000 }).catch(() => {});
      ok(await laterHas(false),
        "(0.2.410) the new look in the app: and its menu then offers Remove from Watch later, which takes it off");
      await relRow.click({ button: "right" });
      await relMenu.locator("[data-name=save-to-playlist]").click({ timeout: 10000 }).catch(() => {});
      ok(await nl.locator("[data-ui=dialog][data-name=save-to-playlist]").waitFor({ timeout: 10000 }).then(() => true, () => false),
        "(0.2.410) the new look in the app: Save to playlist from a Related video's menu opens the playlists, over the player");
      await nl.keyboard.press("Escape");
      // a finger held on it (the phone), not only a right click: the menu, on top of the player's page, and nothing played
      await nl.locator("[data-ui=dialog][data-name=save-to-playlist]").waitFor({ state: "hidden", timeout: 10000 }).catch(() => {});
      // (the closing window gives the page its touches back a moment after it's hidden: a hold before that opened no menu)
      await waitFor(nl, () => getComputedStyle(document.body).pointerEvents !== "none" && !document.querySelector("[data-ui=dialog][data-name=save-to-playlist]"), null, { timeout: 5000 }).catch(() => {});
      await nl.waitForTimeout(400);
      const touch = await nlc.newCDPSession(nl);
      await touch.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 1 });
      const rb = await relRow.boundingBox();
      const at = { x: rb.x + rb.width / 2, y: rb.y + rb.height / 2 };
      await touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [at] });
      await nl.waitForTimeout(1000);
      await touch.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      const held = await relMenu.waitFor({ timeout: 5000 }).then(() => relMenu.evaluate((m) => {
        const r = m.getBoundingClientRect(), top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return m.contains(top) ? "on top" : "under " + (top?.closest("[data-ui]")?.dataset.ui || top?.tagName);
      }), () => "no menu");
      const heldAt = await nl.evaluate(() => location.hash);
      ok(held === "on top" && /video:vvvvvvvvvv1/.test(heldAt),
        "(0.2.410) the new look in the app (a phone): a finger held on a Related video opens its menu, on top of the player's page, and doesn't play it (" + held + ", " + heldAt + ")");
      await nl.keyboard.press("Escape");
      await touch.detach();
      // (0.2.411, the owner: "In a YouTube video I cannot go back to browse. Back goes to the last video") a video opened
      // from another (Related) takes its place: Back from it goes to where you were browsing, as today's page in the app
      await nl.goto(BASE + "/next/#/");
      await nl.locator("[data-page]").first().waitFor({ timeout: 15000 }).catch(() => {});
      await nl.evaluate(() => { window.__fake.log.length = 0; location.hash = "#/play/video:vvvvvvvvvv1?source=yt"; });
      await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "play") && (window.__fake.P.hold = true), null, { timeout: 20000 }).catch(() => false);
      const relB = nl.locator("[data-ui=app-watch] [data-ui=youtube-related-video][data-id=vvvvvvvvvv2] a");
      await relB.click({ timeout: 15000 }).catch(() => {});
      const onB = await waitFor(nl, () => location.hash.startsWith("#/play/video:vvvvvvvvvv2"), null, { timeout: 15000 }).then(() => true, () => false);
      await nl.evaluate(() => history.back());
      const backAt = await waitFor(nl, () => !location.hash.startsWith("#/play/video:vvvvvvvvvv2"), null, { timeout: 15000 })
        .then(() => nl.evaluate(() => location.hash), () => "stayed");
      ok(onB && !/^#\/play\//.test(backAt),
        "(0.2.411) the new look in the app: Back from a video opened from Related goes to browsing, not the video before (" + onB + ", " + backAt + ")");
      await nl.locator("[data-ui=mini-player] [data-name=close]").click({ timeout: 15000 }).catch(() => {});
      await waitFor(nl, () => window.__fake.log.some((l) => l[0] === "stop"), null, { timeout: 10000 }).catch(() => false);
      await nl.evaluate(() => { window.__fake.log.length = 0; });   // (a goto below that changes only the hash keeps the page)
      await nl.evaluate(() => { window.__fake.P.hold = false; });
      await nl.goto(BASE + "/next/#/play/video:vvvvvvvvvv1?source=yt");
      await nl.locator("[data-ui=app-watch]").waitFor({ timeout: 15000 });
    }
    await nl.locator("[data-ui=app-watch] [data-name=app-watch-back]").click();
    await waitFor(nl, cornered);
    await nl.locator("[data-ui=mini-player] [data-name=close]").click({ timeout: 15000 });
    await waitFor(nl, () => window.__fake.log.filter((l) => l[0] === "videoCorner").at(-1)?.[1] === null);
    await nl.evaluate(() => { window.__fake.P.hold = true; });
    await nl.goto(BASE + "/next/#/settings?tab=account");
    const nlCard = nl.locator("[data-ui=settings-card][data-name=encore-new-look]");
    await nlCard.waitFor({ timeout: 15000 });
    await nlCard.getByRole("switch").click();
    ok(await keys() === "1,", "the new look in the app: Settings → Account, Play in the app's player turns off (today's player plays)");
    await nlCard.getByRole("switch").click();
    ok(await keys() === "1,1", "the new look in the app: and on again");
    await Promise.all([nl.waitForURL((u) => u.pathname === "/", { timeout: 15000 }), nlCard.locator("[data-name=leave-new-look]").click()]);
    await nl.waitForSelector("#topbar:not([hidden])", { timeout: 15000 });
    await nl.waitForTimeout(1500);
    ok(await keys() === "," && await nl.evaluate(() => location.pathname) === "/", "the new look in the app: Switch back turns it off on this device, and today's Home stays");
    await nl.goto(BASE + "/#/account");
    await nlBtn.waitFor({ timeout: 15000 });
    ok((await nlBtn.innerText()).trim() === "Try it", "the new look in the app: Account offers it again");
    // two starts that never reached its pages (a WebView too old for it, say): back on today's page by itself, and it says so
    await nl.evaluate(() => { localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1"); localStorage.setItem("encore.newLook.tries", "2"); });
    await nl.goto(BASE + "/");
    await nl.waitForFunction(() => /didn't open on this device/.test(document.querySelector("#toast")?.textContent || ""), null, { timeout: 15000 });
    ok(await nl.evaluate(() => location.pathname) === "/" && await keys() === "," && await nl.evaluate(() => localStorage.getItem("encore.newLook.tries")) === null,
      "the new look in the app: after two starts that didn't open it, the app is back on today's page, and says so");
    ok(!nlErrs.length, "the new look in the app: no page errors (" + nlErrs.slice(0, 3).join(" | ") + ")");
    await nlc.close();
  }
  {   // --- (0.2.306, the owner at 10:12: the TV app's YouTube buttons in the new look, "all of them") a YouTube video
    // through the app's player on a TV: its Like, Watch later and More answered as today's page answers them, the TV's
    // Down opens the page's panel over the video (Up next, Queue, About, Comments), Back closes it, the video playing on;
    // and a video's page has Like and Watch later (today's watch page has them)
    const yc = await browser.newContext({ viewport: { width: 1280, height: 720 }, userAgent: "Mozilla/5.0 (Linux; Android 12) EncoreTVAndroid/1.0.999", storageState: await ctx.storageState() });
    await yc.addInitScript(FAKE);
    await yc.addInitScript(() => {
      window.EncoreTVAndroid.isTV = () => true;
      try { localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1"); } catch { /* none */ }
    });
    // (0.2.416: the panel's Up next leaves watched videos out, as today's; these checks look at all of them)
    await yc.addInitScript(() => { try { if (!sessionStorage.getItem("y3")) { sessionStorage.setItem("y3", "1"); localStorage.setItem("encore.ytShowWatched", "1"); } } catch { /* none */ } });
    const yp = await yc.newPage();
    const errs = []; yp.on("pageerror", (e) => errs.push(String(e)));
    const send = (m) => yp.evaluate((m) => window.__encoreTVNative(JSON.stringify(m)), m);
    const mark = (body, path) => yp.evaluate(([b, p]) => fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), [body, path]);
    await yp.goto(BASE + "/next/#/play/video:vvvvvvvvvv1?source=yt");
    await waitFor(yp, () => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "video:vvvvvvvvvv1"));
    ok(await waitFor(yp, () => { const m = window.__fake.metas.at(-1); return !!m && m.id === "video:vvvvvvvvvv1" && m.addon === false; }),
      "the TV app's YouTube buttons in the new look: its controls show a YouTube video's own buttons (Like, Watch later...)");
    await send({ type: "command", name: "action", what: "like" });
    ok(await waitFor(yp, () => window.__fake.metas.at(-1)?.liked === true), "the TV app's YouTube buttons in the new look: Like likes it, and its button says so");
    ok((await yp.evaluate(() => fetch("/api/tv/likes/ids").then((r) => r.json()))).ids.includes("vvvvvvvvvv1"), "the TV app's YouTube buttons in the new look: the like is kept on the server");
    await send({ type: "command", name: "action", what: "later" });
    ok(await waitFor(yp, () => window.__fake.metas.at(-1)?.later === true), "the TV app's YouTube buttons in the new look: Watch later saves it");
    // Down on the TV remote (the app's overlay): the page's panel, the video beside it, the page see-through
    await send({ type: "command", name: "overlay", on: true });
    await yp.locator("[data-ui=tv-panel]").waitFor({ timeout: 10000 });
    ok(await waitFor(yp, () => document.querySelectorAll("[data-ui=tv-panel-video]").length > 0), "the new look's panel over the TV app's video: Up next lists related videos");
    ok(await yp.evaluate(() => !!document.activeElement?.closest("[data-ui=tv-panel]")), "the new look's panel over the TV app's video: the remote's focus is in it");
    {   // (0.2.416, the audit's y3) Up next lists what will really play: Hide watched leaves the watched ones out, and says how many
      const rel = await yp.evaluate(() => fetch("/api/tv/related/vvvvvvvvvv1").then((r) => r.json()).then((d) => (d.items || []).filter((v) => (v.type || "video") === "video" && v.id !== "vvvvvvvvvv1" && /^[\w-]{11}$/.test(v.id))));
      const all = Math.min(30, rel.length), unwatched = Math.min(30, rel.filter((v) => v.live || !v.watched).length), watched = rel.filter((v) => !v.live && v.watched).length;
      const rows = () => yp.evaluate(() => document.querySelectorAll("[data-ui=tv-panel-video]").length);
      const chips = await yp.evaluate(() => ["upnext-shuffle", "upnext-hide-watched"].map((n) => document.querySelector(`[data-ui=tv-panel-chips] [data-name=${n}]`)?.getAttribute("aria-pressed")).join());
      const shown = await rows();
      await yp.locator("[data-ui=tv-panel-chips] [data-name=upnext-hide-watched]").click();
      await waitFor(yp, () => document.querySelector("[data-name=upnext-hide-watched]")?.getAttribute("aria-pressed") === "true" && !/Loading…/.test(document.querySelector("[data-ui=tv-panel-body]")?.innerText || ""), null, { timeout: 10000 }).catch(() => {});
      await yp.waitForTimeout(500);
      const hid = await rows(), note = await yp.evaluate(() => document.querySelector("[data-ui=tv-panel-hidden]")?.innerText || "");
      ok(chips === "false,false" && shown === all && hid === unwatched && (watched ? note.startsWith(watched + " watched") : !note),
        `(0.2.416) the new look's panel: Up next has Shuffle and Hide watched; Hide watched leaves the watched ones out and says how many (${chips}; ${shown}/${all}, ${hid}/${unwatched}, "${note}")`);
      await yp.locator("[data-ui=tv-panel-chips] [data-name=upnext-hide-watched]").click();
      await waitFor(yp, () => document.querySelector("[data-name=upnext-hide-watched]")?.getAttribute("aria-pressed") === "false", null, { timeout: 10000 }).catch(() => {});
    }
    ok(await yp.evaluate(() => getComputedStyle(document.body).backgroundColor === "rgba(0, 0, 0, 0)" && document.documentElement.hasAttribute("data-tv-panel")),
      "the new look's panel over the TV app's video: the page see-through around it (the video shows)");
    await send({ type: "command", name: "action", what: "comments" });
    ok(await waitFor(yp, () => document.querySelector("[data-ui=tv-panel-body]")?.dataset.tab === "comments"), "the new look's panel: the app's Comments opens its Comments");
    await send({ type: "command", name: "action", what: "info" });
    ok(await waitFor(yp, () => document.querySelector("[data-ui=tv-panel-body]")?.dataset.tab === "about"
      && document.querySelector("[data-ui=tv-panel] [data-name=video-like]")?.getAttribute("aria-pressed") === "true"
      && !!document.querySelector("[data-ui=tv-panel] [data-name=save-to-playlist]")),
      "the new look's panel: the app's About shows the video, Liked, and Save to playlist");
    ok(await waitFor(yp, () => /Fake Channel/.test(document.querySelector("[data-ui=tv-panel] [data-ui=tv-panel-line]")?.innerText || "")
      && !!document.querySelector("[data-ui=tv-panel] [data-ui=youtube-video-actions] [data-name=subscribe]"), null, { timeout: 10000 }).catch(() => false),
      "(0.2.416) the new look's panel: About has the video's line (its channel, views) and Subscribe (" + await yp.evaluate(() => document.querySelector("[data-ui=tv-panel-line]")?.innerText || "") + ")");
    await send({ type: "command", name: "back" });
    ok(await waitFor(yp, () => !document.querySelector("[data-ui=tv-panel]") && window.__fake.log.at(-1)?.[0] === "closeOverlay" && /#\/play\//.test(location.hash)
      && !document.documentElement.hasAttribute("data-tv-panel")),
      "the new look's panel: Back closes it (the app told), the video playing on");
    // a related video picked in the panel plays (the panel closes)
    await send({ type: "command", name: "overlay", on: true });
    const first = yp.locator("[data-ui=tv-panel-video]").first();
    await first.waitFor({ timeout: 10000 });
    const pick = await first.getAttribute("data-id");
    await first.click();
    ok(await waitFor(yp, (id) => window.__fake.log.filter((l) => l[0] === "play").at(-1)?.[1].id === id && !document.querySelector("[data-ui=tv-panel]"), pick),
      "the new look's panel: a video picked in Up next plays (" + pick + ")");
    // (0.2.313, the owner's g1) your own queue in the panel's Queue: it plays from there, and leaves the queue as it starts
    {
      const qv = pick === "video:vvvvvvvvvv2" ? "vvvvvvvvvv1" : "vvvvvvvvvv2";
      await mark({ op: "clear" }, "/api/tv/queue");
      await mark({ op: "add", video: { type: "video", id: qv, title: "Queued" } }, "/api/tv/queue");
      await send({ type: "command", name: "overlay", on: true });
      await send({ type: "command", name: "action", what: "queue" });
      const row = yp.locator(`[data-ui=tv-panel-own-queue] [data-ui=tv-panel-video][data-id='video:${qv}']`);
      await row.waitFor({ timeout: 10000 });
      ok(true, "the new look's panel: Queue shows your own queue");
      await row.click();
      ok(await waitFor(yp, (id) => window.__fake.log.filter((l) => l[0] === "play").at(-1)?.[1].id === id, "video:" + qv),
        "the new look's panel: a video in your queue plays from there");
      ok(await waitFor(yp, (id) => fetch("/api/tv/queue").then((r) => r.json()).then((d) => !d.items.some((v) => v.id === id)), qv),
        "the new look's panel: and it leaves your queue as it starts, as on today's page");
    }
    // a video's page (a computer): Like and Watch later, as today's watch page
    const vp = await ctx.newPage();
    await vp.goto(BASE + "/next/#/item/video:vvvvvvvvvv1");
    const like = vp.locator("[data-ui=youtube-video-actions] [data-name=video-like]");
    await like.waitFor({ timeout: 20000 });
    await vp.waitForFunction(() => document.querySelector("[data-ui=youtube-video-actions] [data-name=video-like]")?.getAttribute("aria-pressed") === "true", null, { timeout: 10000 });
    await like.click();
    await vp.waitForFunction(() => document.querySelector("[data-ui=youtube-video-actions] [data-name=video-like]")?.getAttribute("aria-pressed") === "false", null, { timeout: 10000 });
    ok(!(await vp.evaluate(() => fetch("/api/tv/likes/ids").then((r) => r.json()))).ids.includes("vvvvvvvvvv1"), "a video's page in the new look: Like (it showed Liked) takes the like back");
    await vp.locator("[data-ui=youtube-video-actions] [data-name=video-later]").click();
    await vp.waitForFunction(() => document.querySelector("[data-ui=youtube-video-actions] [data-name=video-later]")?.getAttribute("aria-pressed") === "false", null, { timeout: 10000 });
    ok(true, "a video's page in the new look: Watch later (it showed In Watch later) takes it out");
    await vp.close();
    // (0.2.310) a video's page: Subscribe to its channel, Share, and its description's times and links, as today's
    // watch page
    {
      const sp = await ctx.newPage();
      const serrs = []; sp.on("pageerror", (e) => serrs.push(String(e)));
      const subbed = (w) => fetch("/api/tv/subscriptions").then((r) => r.json())
        .then((d) => d.channels.some((c) => c.id === "UCfakechannel00000000001" && c.encore)).then((on) => w === undefined ? on : on === w);
      await sp.goto(BASE + "/next/#/item/video:vvvvvvvvvv2");
      const sub = sp.locator("[data-ui=youtube-video-actions] [data-name=subscribe]:not([disabled])");
      await sub.waitFor({ timeout: 20000 });
      const was = await sp.evaluate(subbed);
      await sub.click();
      ok(await waitFor(sp, subbed, !was),
        "a video's page in the new look: Subscribe follows (or leaves) its channel, as today's watch page");
      await sp.locator("[data-ui=youtube-video-actions] [data-name=subscribe]:not([disabled])").click();
      await waitFor(sp, subbed, was);
      // Share: the YouTube link or this site's (copied here: a browser with no share of its own)
      await sp.evaluate(() => { window.__copied = []; Object.defineProperty(navigator, "share", { value: undefined, configurable: true });
        Object.defineProperty(navigator, "clipboard", { value: { writeText: (u) => { window.__copied.push(u); return Promise.resolve(); } }, configurable: true }); });
      await sp.locator("[data-ui=youtube-video-actions] [data-name=video-share]").click();
      await sp.locator("[data-name=share-youtube]").click();
      await sp.locator("[data-ui=youtube-video-actions] [data-name=video-share]").click();
      await sp.locator("[data-name=share-encore]").click();
      const copied = await waitFor(sp, () => window.__copied.length === 2 && window.__copied);
      ok(copied[0] === "https://youtu.be/vvvvvvvvvv2" && /\/next\/#\/item\/video:vvvvvvvvvv2$/.test(copied[1]),
        "a video's page in the new look: Share gives the YouTube link or this site's (" + copied.join(" | ") + ")");
      // the description: a time plays the video from there, a YouTube link opens that video here, others outside
      const desc = await waitFor(sp, () => {
        const box = document.querySelector("[data-ui=overview]");
        const time = box?.querySelector("[data-ui=text-time]"), links = [...(box?.querySelectorAll("[data-ui=text-link]") || [])];
        return time && links.length === 2 && { time: time.dataset.seek, here: links[0].getAttribute("href"), out: [links[1].getAttribute("href"), links[1].target] };
      });
      ok(desc.time === "3" && desc.here === "#/item/video:vvvvvvvvvv1" && desc.out[0] === "https://example.com/page" && desc.out[1] === "_blank",
        "a video's page in the new look: its description's time and links, as today's (" + JSON.stringify(desc) + ")");
      await sp.locator("[data-ui=overview] [data-ui=text-time]").click();
      await sp.waitForFunction(() => /^#\/play\/video:vvvvvvvvvv2\?/.test(location.hash) && /start=3000/.test(location.hash), null, { timeout: 10000 });
      ok(true, "a video's page in the new look: a time in its description plays it from there");
      ok(!serrs.length, "a video's page in the new look: no page errors (" + serrs.slice(0, 3).join(" | ") + ")");
      await sp.close();
    }
    // (0.2.313, the owner's g1) your own queue: Play next and Add to queue in a video's menu, the queue on a video's page
    // with Remove and Clear (the server's, as today's Queue)
    {
      const qp = await ctx.newPage();
      const qerrs = []; qp.on("pageerror", (e) => qerrs.push(String(e)));
      const qpost = (b) => qp.evaluate((b) => fetch("/api/tv/queue", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), b);
      const qids = (want) => fetch("/api/tv/queue").then((r) => r.json()).then((d) => d.items.map((v) => v.id).join() === want);
      await qp.goto(BASE + "/next/#/item/ytlist:PLfakeplaylist01");
      await qpost({ op: "clear" });
      const menu = async (vid, name) => {
        await qp.keyboard.press("Escape");
        const card = qp.locator(`[data-ui=section][data-name=collection] a[href*='video:${vid}']`).first();
        await card.waitFor({ timeout: 20000 });
        await card.dispatchEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
        await qp.click(`[data-ui=item-menu] [data-name=${name}]`, { timeout: 10000 });
      };
      await menu("vvvvvvvvvv1", "add-to-queue");
      ok(await waitFor(qp, qids, "vvvvvvvvvv1"), "the new look: a YouTube video's menu, Add to queue");
      await menu("vvvvvvvvvv2", "play-next");
      ok(await waitFor(qp, qids, "vvvvvvvvvv2,vvvvvvvvvv1"), "the new look: and Play next puts it first");
      await qp.goto("about:blank");
      await qp.goto(BASE + "/next/#/item/video:mmmmmmmmmm1");
      const rows = await waitFor(qp, () => { const r = [...document.querySelectorAll("[data-ui=youtube-queue] [data-ui=youtube-queue-video]")].map((e) => e.dataset.id);
        return r.length === 2 && r.join(); });
      ok(rows === "vvvvvvvvvv2,vvvvvvvvvv1", "the new look: a video's page shows your queue, in order (" + rows + ")");
      await qp.click("[data-ui=youtube-queue-video][data-id=vvvvvvvvvv1] [data-name=queue-remove]");
      ok(await waitFor(qp, qids, "vvvvvvvvvv2"), "the new look: Remove takes one out of your queue");
      await qp.click("[data-ui=youtube-queue] [data-name=queue-clear]");
      ok(await waitFor(qp, qids, "") && await waitFor(qp, () => !document.querySelector("[data-ui=youtube-queue]")), "the new look: Clear empties it, and the page shows none");
      ok(!qerrs.length, "the new look's queue: no page errors (" + qerrs.slice(0, 3).join(" | ") + ")");
      await qp.close();
    }
    // (the queue's video can end meanwhile, and its Back leave this page on about:blank: asks need Encore's page)
    if (!yp.url().startsWith(BASE)) await yp.goto(BASE + "/next/#/");
    await mark({ video: { type: "video", id: "vvvvvvvvvv1", title: "First Video" }, liked: false }, "/api/tv/likes");
    await mark({ video: { type: "video", id: "vvvvvvvvvv1", title: "First Video" }, on: false }, "/api/tv/later");
    ok(!errs.length, "the TV app's YouTube buttons in the new look: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    await yc.close();
  }
  {   // --- (0.2.279, the owner's N46) Who's watching? in the new look: today's (server/devices.py), in its style; the app
    // opens the new look with it when it asks as it starts; Switch profile in Settings; a kids profile switches with a PIN
    const wc = await browser.newContext({ viewport: { width: 1280, height: 800 }, userAgent: "Mozilla/5.0 (Linux; Android 12) EncoreTVAndroid/1.0.999" });
    await wc.addInitScript(FAKE);
    await wc.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; window.EncoreTVAndroid.deviceName = () => "Den TV"; });
    const errs = [];
    const post = (p, path, body) => p.evaluate(([u, b]) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), [path, body]);
    const who = (p) => p.evaluate(async () => (await (await fetch("/api/auth/state")).json()).user?.username);
    await page.evaluate(() => fetch("/api/admin/users", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "robin", password: "password99" }) }));
    let wp = await wc.newPage();
    await wp.goto(BASE + "/");
    await post(wp, "/api/auth/login", { username: "viewer", password: "long enough pw" });
    await post(wp, "/api/auth/logout", { switch: true });   // (Add a profile)
    await post(wp, "/api/auth/login", { username: "robin", password: "password99" });
    await wp.evaluate(() => { localStorage.setItem("encore.newLook", "1"); localStorage.setItem("encore.next.appPlayer", "1"); });
    await wp.close();
    wp = await wc.newPage();   // (the app starting: a new page, so a new run)
    wp.on("pageerror", (e) => errs.push(e.message));
    await wp.goto(BASE + "/#/");
    await wp.waitForURL((u) => u.pathname === "/next/", { timeout: 15000 });
    const cover = wp.locator("[data-ui=whos-watching]");
    await cover.waitFor({ timeout: 15000 });
    const names = await cover.locator("[data-ui=who-name]").allInnerTexts();
    ok(JSON.stringify(names) === JSON.stringify(["viewer", "robin", "Add a profile"]) && !(await wp.$("#who")) && !/who=1/.test(wp.url()),
      "Who's watching? in the new look: the app starting on a TV with two profiles opens the new look with it (not today's) " + JSON.stringify(names));
    ok(await wp.evaluate(() => document.activeElement?.getAttribute("data-current") === "true" && /Now/.test(document.activeElement.textContent)),
      "Who's watching? in the new look: the remote starts on who's in now, marked Now");
    await wp.keyboard.press("Escape");
    await cover.waitFor({ state: "detached", timeout: 10000 });
    ok(await who(wp) === "robin", "Who's watching? in the new look: Back is Not now (who's in stays in)");
    await wp.goto(BASE + "/next/#/settings?tab=account");
    await wp.getByRole("button", { name: "Switch", exact: true }).click({ timeout: 15000 });
    await cover.waitFor({ timeout: 10000 });
    await Promise.all([wp.waitForEvent("load", { timeout: 20000 }), cover.locator('[data-who]:has-text("viewer")').click()]);
    await wp.waitForFunction(() => location.pathname === "/next/");
    ok(await who(wp) === "viewer", "Who's watching? in the new look: Settings → Account → Switch, a profile with no PIN, straight in");
    // a kids profile: free from its grown-up's profile; leaving it takes the grown-up's PIN
    await post(wp, "/api/lock/pin", { pin: "2468" });
    await post(wp, "/api/kids", { name: "Kiddo", level: "kids" });
    await wp.goto(BASE + "/next/#/settings?tab=account");
    await wp.getByRole("button", { name: "Switch", exact: true }).click({ timeout: 15000 });
    await cover.waitFor({ timeout: 10000 });
    const kidTile = cover.locator('[data-who]:has-text("Kiddo")');
    ok(/Kids/.test(await kidTile.innerText()) && !/PIN/.test(await kidTile.innerText()), "Who's watching? in the new look: a kids profile, marked Kids, no PIN from its grown-up's");
    await Promise.all([wp.waitForEvent("load", { timeout: 20000 }), kidTile.click()]);
    await wp.waitForFunction(() => location.pathname === "/next/");
    ok(await who(wp) === "Kiddo", "Who's watching? in the new look: into the kids profile");
    await wp.goto(BASE + "/next/#/settings?tab=account");
    await wp.getByRole("button", { name: "Switch", exact: true }).click({ timeout: 15000 });
    await cover.waitFor({ timeout: 10000 });
    ok(!(await cover.locator('[data-who="add"]').count()) && /PIN/.test(await cover.locator('[data-who]:has-text("viewer")').innerText()),
      "Who's watching? on a kids profile in the new look: Switch is there, the grown-ups take a PIN, no Add a profile");
    await cover.locator('[data-who]:has-text("viewer")').click();
    const pinBox = wp.locator("[data-ui=who-pin]");
    await pinBox.waitFor({ timeout: 10000 });
    ok(/viewer's PIN for viewer/.test(await pinBox.innerText()), "Who's watching? in the new look: whose PIN it asks for");
    for (const k of ["1", "1", "1", "1", "ok"]) await pinBox.locator(`[data-k="${k}"]`).click();
    await wp.waitForFunction(() => /Wrong PIN/.test(document.querySelector("[data-ui=who-pin] [data-ui=pin-msg]")?.textContent || ""), null, { timeout: 10000 });
    ok(await who(wp) === "Kiddo", "Who's watching? in the new look: a wrong PIN says so, and the kids profile stays");
    await Promise.all([wp.waitForEvent("load", { timeout: 20000 }), (async () => { for (const k of ["2", "4", "6", "8", "ok"]) await pinBox.locator(`[data-k="${k}"]`).click(); })()]);
    await wp.waitForFunction(() => location.pathname === "/next/");
    ok(await who(wp) === "viewer", "Who's watching? in the new look: the grown-up's PIN takes the device back to them");
    ok(!errs.length, "Who's watching? in the new look: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    await wp.evaluate(async () => {
      for (const k of (await (await fetch("/api/kids")).json()).kids) await fetch(`/api/kids/${k.id}`, { method: "DELETE" });
      await fetch("/api/lock/pin/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ current: "2468" }) });
    });
    await wc.close();
    await page.evaluate(() => fetch("/api/admin/users").then((r) => r.json()).then((d) => fetch(`/api/admin/users/${d.users.find((u) => u.username === "robin").id}`, { method: "DELETE" })));
  }
  // A screen's remote in the new look (0.2.280, the owner's N47: "I like Encore's, just change the appearance"): Cast
  // to a screen → a screen → its remote, a drawer: what it plays, Play/Pause, its volume, the arrows and Back
  {
    const tc = await browser.newContext({ viewport: { width: 960, height: 540 }, storageState: await ctx.storageState() });
    await tc.addInitScript(FAKE);
    await tc.addInitScript(() => { try { localStorage.setItem("tv.screenId", JSON.stringify("remotetesttv0001")); } catch { /* fine */ }
      window.__isTV = true; const b = window.EncoreTVAndroid; b.isTV = () => true; b.deviceName = () => "Remote test TV";
      b.volume = () => 30; b.setVolume = (l) => window.__fake.log.push(["volume", l]); });
    const tv = await tc.newPage();
    await tv.goto(BASE + "/#/watch/vvvvvvvvvv1");
    await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1"), null, { timeout: 15000 });
    await tv.evaluate(() => { window.__fake.P.hold = true; window.__rk = []; window.EncoreTVAndroid.remoteKey = (k) => window.__rk.push(k); });
    const rc = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() });
    const rp = await rc.newPage();
    const errs = []; rp.on("pageerror", (e) => errs.push(String(e)));
    await rp.goto(BASE + "/next/#/");
    await rp.locator("[data-name=screens]:not([data-ui=dialog]):visible").first().click({ timeout: 20000 });
    const mine = rp.locator('[data-ui=screens] [data-ui=screen]:has-text("Remote test TV")');
    await mine.waitFor({ timeout: 15000 });
    await mine.click();
    const remote = rp.locator("[data-ui=screen-remote]");
    await remote.waitFor({ timeout: 10000 });
    await rp.locator("[data-ui=screens]").waitFor({ state: "detached", timeout: 10000 }).catch(() => {});
    const remoteSays = await rp.waitForFunction(() => /Playing on Remote test TV/.test(document.querySelector("[data-name=screen-remote][role=dialog], [role=dialog][data-name=screen-remote], [role=dialog]:has([data-ui=screen-remote])")?.textContent || ""), null, { timeout: 10000 })
      .then(() => "", () => rp.evaluate(() => [...document.querySelectorAll("[role=dialog]")].map((d) => d.getAttribute("data-name") + ": " + d.textContent.slice(0, 120)).join(" | ")));
    ok(!remoteSays && !(await rp.locator("[data-ui=screens]").count()),
      "the new look's remote: picking a screen in Cast to a screen opens its remote, titled where it plays" + (remoteSays ? " (" + remoteSays + ")" : ""));
    await rp.waitForFunction(() => document.querySelector("[data-ui=remote-title]")?.textContent.trim() === "First Video", null, { timeout: 15000 });
    ok(true, "the new look's remote: shows what the screen plays");
    await remote.locator("[data-name=remote-play]").click();
    await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "pause"), null, { timeout: 10000 });
    ok(true, "the new look's remote: Pause reaches the screen");
    await remote.getByRole("button", { name: "Volume up", exact: true }).click();
    await tv.waitForFunction(() => window.__fake.log.some((l) => l[0] === "volume" && l[1] === 40), null, { timeout: 10000 });
    ok(true, "the new look's remote: the screen's volume");
    await remote.locator('[data-key="up"]').click();
    await remote.locator('[data-key="back"]').click();
    await tv.waitForFunction(() => window.__rk.join(",") === "up,back", null, { timeout: 10000 });
    ok(true, "the new look's remote: the arrows and Back go to the screen as its own remote's");
    // (0.2.350) Type with your phone in the app, as today's TypeNote: this remote open but the app not in front, and the
    // screen opens a text box: the app's notification says which; its reply types there, with Enter; it goes once the box closes
    await rp.evaluate(() => { window.__tn = []; window.EncoreTVAndroid = { typeRequest: (j) => window.__tn.push(j === "null" ? null : JSON.parse(j)), typeNotifyOn: () => true };
      Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
    await tv.evaluate(() => { const i = document.createElement("input"); i.type = "search"; i.id = "tn-box"; i.setAttribute("aria-label", "Search"); document.body.append(i); i.dataset.typing = "1"; });
    const tn = await rp.waitForFunction(() => window.__tn.at(-1)?.label === "Search" && window.__tn.at(-1), null, { timeout: 10000 })
      .then((h) => h.jsonValue(), () => rp.evaluate(() => window.__tn));
    ok(tn?.screen === "Remote test TV" && tn.kind === "search" && !!tn.field && tn.locked === false,
      "the new look's remote in the app, not in front: the typing notification says which screen and which box " + JSON.stringify(tn));
    await rp.evaluate((f) => window.__encoreTVNative(JSON.stringify({ type: "typereply", text: "dogs", field: f })), tn?.field || "");
    ok(await tv.waitForFunction(() => document.querySelector("#tn-box")?.value === "dogs", null, { timeout: 10000 }).then(() => true, () => false),
      "the new look's remote in the app: the notification's reply types it into the screen's box");
    await tv.evaluate(() => document.querySelector("#tn-box").remove());
    ok(await rp.waitForFunction(() => window.__tn.at(-1) === null, null, { timeout: 10000 }).then(() => true, () => false),
      "the new look's remote in the app: the notification goes once the screen's box closes");
    await rp.evaluate(() => { delete document.hidden; delete window.EncoreTVAndroid; document.dispatchEvent(new Event("visibilitychange")); });
    {   // (0.2.413, the audit's b1) Reconnect says whether the screen answered, as today's ("still trying")
      const said = (re) => rp.waitForFunction((src) => new RegExp(src).test(document.querySelector("[data-sonner-toaster]")?.textContent || ""), re.source, { timeout: 10000 }).then(() => true, () => false);
      const noScreens = (r) => r.fulfill({ json: { screens: [] } });
      await rp.route("**/api/tv/screens", noScreens);
      await remote.locator("[data-name=remote-reconnect]").click();
      const trying = await said(/Can't reach Remote test TV yet: still trying/);
      await rp.unroute("**/api/tv/screens", noScreens);
      await remote.locator("[data-name=remote-reconnect]").click();
      const found = await said(/Back in touch with Remote test TV/);
      ok(trying && found, `(0.2.413) the new look's remote: Reconnect says "still trying" while the screen can't be found, and "Back in touch" once it answers (${trying}, ${found})`);
    }
    {   // (0.2.419, the audit's c1) closing the remote keeps casting: a bar on every page says what's on the screen, with
      // Play/Pause and Stop; the app's notification stays; a reload remembers it; the cast button opens the remote
      await rp.evaluate(() => { window.__cs = []; window.EncoreTVAndroid = { castState: (j) => window.__cs.push(j === "null" ? null : JSON.parse(j)) }; });
      await rp.keyboard.press("Escape");
      await remote.waitFor({ state: "detached", timeout: 10000 });
      const bar = rp.locator("[data-ui=cast-bar]");
      const barSays = await rp.waitForFunction(() => { const b = document.querySelector("[data-ui=cast-bar]"); if (!b) return false; const r = b.getBoundingClientRect();
        return r.width > 100 && r.top > innerHeight / 2 && r.bottom <= innerHeight && b.querySelector("[data-ui=cast-bar-title]")?.textContent.trim() === "First Video"
          && /Playing on Remote test TV/.test(b.querySelector("[data-ui=cast-bar-sub]")?.textContent || ""); }, null, { timeout: 10000 }).then(() => true, () => false);
      ok(barSays, "(0.2.419) the new look: the remote closed, a bar at the bottom says what's on the screen and where " + (barSays ? "" : await bar.innerText().catch(() => "no bar")));
      await rp.goto(BASE + "/next/#/search");
      const n0 = await tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "resume").length);
      await bar.locator("[data-name=cast-bar-play]").click({ timeout: 10000 });
      const resumed = await tv.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "resume").length > n, n0, { timeout: 10000 }).then(() => true, () => false);
      const noted = await rp.waitForFunction(() => window.__cs.at(-1)?.title === "First Video" && window.__cs.at(-1).playing === true && window.__cs.at(-1).screen === "Remote test TV", null, { timeout: 10000 }).then(() => true, () => false);
      ok(resumed && noted, `(0.2.419) the new look: the bar is on another page too, its Play reaches the screen, and the app's notification stays with the remote closed (${resumed}, ${noted}: ${JSON.stringify(await rp.evaluate(() => window.__cs.at(-1)))?.slice(0, 140)})`);
      await rp.reload();
      const back = await rp.waitForFunction(() => document.querySelector("[data-ui=cast-bar] [data-ui=cast-bar-title]")?.textContent.trim() === "First Video", null, { timeout: 20000 }).then(() => true, () => false);
      ok(back, "(0.2.419) the new look: casting is remembered after a reload (the bar is back, with what's on)");
      await rp.locator("[data-name=screens]:not([data-ui=dialog]):visible").first().click({ timeout: 20000 });
      const reopened = await remote.waitFor({ timeout: 10000 }).then(() => true, () => false);
      ok(reopened && !(await rp.locator("[data-ui=screens]").count()) && !(await bar.count()), "(0.2.419) the new look: while casting, the cast button opens that screen's remote (the bar gone while it's open)");
    }
    await remote.locator("[data-name=remote-leave]").click();
    await remote.waitFor({ state: "detached", timeout: 10000 });
    ok(!(await tv.evaluate(() => window.__fake.log.some((l) => l[0] === "stop" || l[0] === "end"))), "the new look's remote: Leave it playing closes it, the screen plays on");
    ok(!(await rp.locator("[data-ui=cast-bar]").count()) && await rp.evaluate(() => localStorage.getItem("tv.cast") === null),
      "(0.2.419) the new look: Leave it playing ends casting on this device: no bar, nothing remembered");
    ok(!errs.length, "the new look's remote: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    {   // (0.2.420, the audit's c2) playing things on the TV from the phone
      const sentPlays = [];
      rp.on("request", (r) => { if (r.method() === "POST" && /\/api\/tv\/screens\/[^/]+\/command$/.test(r.url())) { try { const b = r.postDataJSON(); if (b?.cmd === "play") sentPlays.push(b); } catch { /* not JSON */ } } });
      const tvPlays = (id) => tv.evaluate((id) => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === id).length, id);
      // the TV still plays First Video (Leave it playing): Play on asks, play mine or keep it and control it
      await rp.goto(BASE + "/next/#/item/video:vvvvvvvvvv2");
      await rp.locator("[data-ui=item-action][data-name=play-on]").first().click({ timeout: 20000 });
      await rp.locator('[data-ui=dialog][data-name=screens] [data-ui=screen]:has-text("Remote test TV")').first().click({ timeout: 15000 });
      const ask = rp.locator("[data-ui=screen-ask]");
      const asked = await ask.waitFor({ timeout: 10000 }).then(() => true, () => false);
      const askTitle = asked ? await rp.locator("[role=dialog]:has([data-ui=screen-ask])").innerText() : "";
      ok(asked && /Remote test TV is playing “First Video”/.test(askTitle) && /Play “Second Video” there instead/.test(askTitle) && /Keep it, and control it from here/.test(askTitle),
        `(0.2.420) the new look: Play on, with the TV playing something else, asks: play yours or keep it and control it (${askTitle.replace(/\s+/g, " ").slice(0, 160)})`);
      const n2 = await tvPlays("vvvvvvvvvv2");
      await ask.locator("[data-name=screen-play-mine]").click();
      ok(await waitFor(tv, (n) => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv2").length > n, n2, { timeout: 20000 }).catch(() => false)
        && await remote.waitFor({ timeout: 10000 }).then(() => true, () => false),
        "(0.2.420) the new look: …Play mine plays it there, and its remote opens");
      // keep casting: a video opened now plays on the TV, with the list it was in; nothing plays on the phone
      await rp.keyboard.press("Escape");
      await remote.waitFor({ state: "detached", timeout: 10000 });
      await rp.evaluate(() => sessionStorage.setItem("encore.ytQueue", JSON.stringify([{ id: "vvvvvvvvvv1", title: "First Video" }, { id: "vvvvvvvvvv2", title: "Second Video" }])));
      const n1 = await tvPlays("vvvvvvvvvv1");
      sentPlays.length = 0;
      await rp.goto(BASE + "/next/#/play/video:vvvvvvvvvv1?source=");
      const went = await waitFor(tv, (n) => window.__fake.log.filter((l) => l[0] === "play" && l[1].id === "vvvvvvvvvv1").length > n, n1, { timeout: 20000 }).catch(() => false);
      const reopened = await remote.waitFor({ timeout: 10000 }).then(() => true, () => false);
      const there = await rp.waitForFunction(() => !/^#\/play\//.test(location.hash) && !document.querySelector("[data-page=player], [data-ui=sending-to-screen]"), null, { timeout: 10000 }).then(() => true, () => false);
      const sent = sentPlays.at(-1);
      ok(went && reopened && there && sent?.video?.id === "vvvvvvvvvv1" && sent.queue?.some((v) => v.id === "vvvvvvvvvv2"),
        `(0.2.420) the new look: while you cast, a video you open plays on the TV with the list it was in, its remote opens and nothing plays on the phone (${went}, ${reopened}, ${there}, ${JSON.stringify(sent?.queue?.map((v) => v.id))}, ${await rp.evaluate(() => location.hash)})`);
      // Continue here: it stops there and plays here at once, casting over
      const stops = await tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "stop" || l[0] === "end").length);
      await remote.locator("[data-name=remote-here]:not([disabled])").click({ timeout: 10000 });
      const stopped = await waitFor(tv, (n) => window.__fake.log.filter((l) => l[0] === "stop" || l[0] === "end").length > n, stops, { timeout: 15000 }).catch(() => false);
      const here = await rp.waitForFunction(() => /^#\/play\/video:vvvvvvvvvv1\b/.test(decodeURIComponent(location.hash)) && !document.querySelector("[data-ui=cast-bar], [data-ui=sending-to-screen]"), null, { timeout: 15000 }).then(() => true, () => false);
      ok(stopped && here && await rp.evaluate(() => localStorage.getItem("tv.cast") === null),
        `(0.2.420) the new look: Continue here stops it on the TV and plays it on the phone at once, casting over (${stopped}, ${here}, ${await rp.evaluate(() => location.hash)})`);
    }
    await rc.close(); await tc.close();
  }
  // Home in the new look as YouTube-forward as today's (0.2.282, the owner's i7): today's rows, YouTube's first, in the
  // profile's Edit Home order (settings tv_home), the Spotlight as the hero; a video plays from its card
  {
    const hp = await ctx.newPage();
    const errs = []; hp.on("pageerror", (e) => errs.push(String(e)));
    const setHome = (rows) => hp.evaluate((r) => fetch("/api/me/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tv_home: r }) }), rows);
    const ids = () => hp.$$eval("[data-ui=home-rows] [data-row]", (r) => r.map((x) => x.dataset.row));
    await hp.goto(BASE + "/next/#/");
    await setHome([]);
    await hp.reload();
    await hp.waitForFunction(() => document.querySelector('[data-ui=home-rows] [data-row="yt-subs"] [data-ui=media-row-title]')
      && document.querySelector('[data-ui=home-rows] [data-row^="view:"]'), null, { timeout: 30000 });
    const usual = await ids();
    ok(/New from your subscriptions/.test(await hp.locator('[data-row="yt-subs"] [data-ui=media-row-title]').innerText())
      && usual.indexOf("yt-subs") < usual.findIndex((x) => x.startsWith("view:")),
      "the new look's Home: YouTube's rows, New from your subscriptions before the addon's rows, as today's (" + usual.join(",") + ")");
    ok(usual.indexOf("yt-subs") < usual.indexOf("library") || !usual.includes("library"), "the new look's Home: today's order, YouTube before Your list");
    // (0.2.308, the owner's i1) today's Home opens with "Hi, <name>" and a box that always searches YouTube
    const top = await hp.evaluate(() => {
      const t = document.querySelector("[data-ui=home-top]"), rows = document.querySelector("[data-ui=home-rows] [data-row]");
      return { hello: t?.querySelector("[data-ui=home-hello]")?.textContent, box: !!t?.querySelector("input[type=search]"),
        above: !!t && !!rows && !!(t.compareDocumentPosition(rows) & Node.DOCUMENT_POSITION_FOLLOWING) };
    });
    ok(top.hello === "Hi, viewer" && top.box && top.above, "the new look's Home: \"Hi, viewer\" and a YouTube search box above the rows, as today's (" + JSON.stringify(top) + ")");
    await hp.locator("[data-ui=home-top] input[type=search]").fill("cats");
    await hp.keyboard.press("Enter");
    await hp.waitForFunction(() => /^#\/search\?/.test(location.hash) && /in=youtube/.test(location.hash) && /q=cats/.test(location.hash), null, { timeout: 10000 });
    ok(/Search YouTube/.test(await hp.locator("[data-ui=page-title]").innerText()), "the new look's Home: its box searches YouTube, whatever Search did last");
    await hp.goto(BASE + "/next/#/");
    // (the Spotlight is the hero, hidden with it: not seen here, as the test addon's titles have no backdrops to show)
    // Edit Home's choices (saved on today's page): subscriptions and the Spotlight hidden, Your list up front
    await setHome([{ id: "library" }, { id: "subs", on: false }, { id: "spotlight", on: false }]);
    await hp.reload();
    await hp.waitForFunction(() => document.querySelector('[data-ui=home-rows] [data-row^="view:"]'), null, { timeout: 30000 });
    await hp.waitForTimeout(1500);
    const mine = await ids();
    ok(!mine.includes("yt-subs"), "the new look's Home: rows hidden in Edit Home stay away (" + mine.join(",") + ")");
    ok(!mine.includes("library") || mine.indexOf("library") < mine.findIndex((x) => x.startsWith("view:")), "the new look's Home: in the profile's order");
    await setHome([]);
    await hp.reload();
    // a video plays from its card, as on today's Home (scrolled to, as a person would: rows load near the screen, and
    // Home's greeting and box sit above them since 0.2.308)
    await hp.locator('[data-row="yt-subs"]').waitFor({ state: "attached", timeout: 30000 });
    await hp.locator('[data-row="yt-subs"]').scrollIntoViewIfNeeded();
    const card = hp.locator('[data-row="yt-subs"] [data-ui=wide-card-image]').first();
    await card.waitFor({ timeout: 30000 });
    await card.click();
    const played = await hp.waitForFunction(() => location.hash.startsWith("#/play/") || location.hash.startsWith("#/item/video"), null, { timeout: 15000 }).then(() => hp.evaluate(() => location.hash), () => hp.evaluate(() => location.hash));
    ok(/^#\/play\//.test(played), "the new look's Home: a video plays from its card (" + played + ")");
    await hp.goto(BASE + "/next/#/");
    ok(!errs.length, "the new look's Home: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    await hp.close();
  }
  // Edit Home in the new look (0.2.283, the owner's i7): today's rows with Up, Down and Shown / Hidden; Done saves
  // them for the profile (the same tv_home today's page saves), Back to the usual rows clears it
  {
    const hp = await ctx.newPage();
    const errs = []; hp.on("pageerror", (e) => errs.push(String(e)));
    await hp.goto(BASE + "/next/#/");
    await hp.evaluate(() => fetch("/api/me/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tv_home: [] }) }));
    await hp.reload();
    await hp.locator("[data-name=home-edit]:not([data-ui=dialog])").first().click({ timeout: 30000 });
    const ed = hp.locator("[data-ui=home-ed][data-part=home]");
    await ed.waitFor({ timeout: 10000 });
    const edRows = () => ed.locator("[data-ui=home-ed-row]").evaluateAll((r) => r.map((x) => x.dataset.row));
    ok((await edRows()).slice(0, 6).join() === "spotlight,continue,live,subs,foryou,later", "Edit Home in the new look: today's rows in the usual order (" + (await edRows()).join(",") + ")");
    await ed.locator('[data-ed="on"][data-i="3"]').click();   // (subscriptions: hidden)
    ok((await ed.locator('[data-ed="on"][data-i="3"]').getAttribute("aria-pressed")) === "false", "Edit Home in the new look: Shown / Hidden");
    await ed.locator('[data-ed="up"][data-i="5"]').click();   // (Watch later: up, twice)
    await ed.locator('[data-ed="up"][data-i="4"]').click();
    ok(await hp.evaluate(() => document.activeElement?.matches('[data-ed="up"][data-i="3"]')), "Edit Home in the new look: the focus follows the row you move");
    // (0.2.285) moved to the top, its Up is off: the focus stays on that row, not lost to the page
    await ed.locator('[data-ed="up"][data-i="1"]').click();
    ok(await hp.evaluate(() => document.activeElement?.matches('[data-i="0"]:not([disabled])')), "Edit Home in the new look: moved to the top, the focus stays on its row");
    await hp.locator("[data-name=home-edit-done]").click();
    await ed.waitFor({ state: "detached", timeout: 10000 });
    const saved = (await (await hp.request.get(BASE + "/api/me")).json()).settings.tv_home;
    ok(saved.find((r) => r.id === "subs")?.on === false && saved[3]?.id === "later", "Edit Home in the new look: saved to the profile, as today's page saves it");
    await hp.waitForFunction(() => !document.querySelector('[data-ui=home-rows] [data-row="yt-subs"]'), null, { timeout: 10000 });
    ok(true, "Edit Home in the new look: a hidden row leaves Home at once");
    await hp.locator("[data-name=home-edit]:not([data-ui=dialog])").first().click();
    await ed.waitFor({ timeout: 10000 });
    await hp.locator("[data-name=home-edit-usual]").click();
    await ed.waitFor({ state: "detached", timeout: 10000 });
    ok(!((await (await hp.request.get(BASE + "/api/me")).json()).settings.tv_home || []).length, "Edit Home in the new look: Back to the usual rows");
    await hp.waitForFunction(() => !!document.querySelector('[data-ui=home-rows] [data-row="yt-subs"]'), null, { timeout: 20000 });
    ok(!errs.length, "Edit Home in the new look: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    await hp.close();
  }
  // A YouTube tab in the new look (0.2.284, the owner's i7): after Home, opening on your subscriptions; Discover
  // isn't marked while there. Search's pills: YouTube | Movies and shows | Anime, a press apart and never mixed (N31, t4)
  {
    const yp = await ctx.newPage();
    const errs = []; yp.on("pageerror", (e) => errs.push(String(e)));
    await yp.goto(BASE + "/next/#/");
    const nav = yp.locator("[data-ui=sidebar] nav");
    await nav.locator("[data-name=youtube]").first().waitFor({ timeout: 30000 });
    const rail = await nav.locator("[data-name]").evaluateAll((els) => els.map((e) => e.dataset.name));
    ok(rail.indexOf("youtube") === rail.indexOf("home") + 1, "the new look's YouTube tab: right after Home (" + rail.join(",") + ")");
    await nav.locator("[data-name=youtube]").first().click();
    await yp.waitForFunction(() => decodeURIComponent(location.hash).startsWith("#/discover/view:yt:all") && /genre=From(\+|%20| )your(\+|%20| )subscriptions/.test(location.hash), null, { timeout: 15000 });
    ok(true, "the new look's YouTube tab: opens on your subscriptions");
    await yp.waitForFunction(() => document.querySelector('[data-ui=sidebar] nav [data-name=youtube][data-current=true]')
      && !document.querySelector('[data-ui=sidebar] nav [data-name=discover][data-current=true]'), null, { timeout: 10000 });
    ok(true, "the new look's YouTube tab: marked as where you are, Discover not");
    // (0.2.303, the owner: "The YouTube menu has chips for movies and shows, and the discover page is just a renamed
    // YouTube menu": YouTube has no Movies/Shows pills, and Discover opens on a catalog of the addon's, not YouTube)
    await yp.waitForFunction(() => /YouTube/.test(document.querySelector("[data-ui=page-title]")?.innerText || ""), null, { timeout: 15000 });
    await yp.waitForTimeout(800);
    ok(!(await yp.locator("[data-ui=pill-tabs][data-name=kind]").count()), "the new look's YouTube tab: no Movies or Shows pills");
    ok(!(await yp.locator("[data-ui=catalog-picker]").count()), "the new look's YouTube tab: no picker of the addon's catalogs");
    await nav.locator("[data-name=discover]").first().click();
    await yp.waitForFunction(() => /^#\/discover\/./.test(location.hash) && !decodeURIComponent(location.hash).includes("view:yt:"), null, { timeout: 15000 });
    await yp.waitForFunction(() => !!document.querySelector("[data-ui=page-title]") && !/YouTube/.test(document.querySelector("[data-ui=page-title]").innerText), null, { timeout: 15000 });
    const dTabs = await yp.locator("[data-ui=pill-tabs][data-name=kind] [data-ui=pill-tab]").allInnerTexts();
    ok(!dTabs.some((x) => /YouTube/.test(x)), "the new look's Discover: opens on the addon's catalogs, not YouTube, after the YouTube tab (" + decodeURIComponent(await yp.evaluate(() => location.hash)) + ")");
    if (await yp.locator("[data-ui=catalog-picker]").count()) {
      await yp.locator("[data-ui=catalog-picker]").first().click();
      await yp.waitForTimeout(500);
      ok(!(await yp.getByRole("option", { name: /^YouTube/ }).count()), "the new look's Discover: YouTube isn't one of its catalogs");
      await yp.keyboard.press("Escape");
    }
    // (0.2.307, the owner's t4: YouTube | Movies and shows | Anime, as today's page; YouTube until one is picked, then the last pick)
    await yp.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("encore-search-in:")).forEach((k) => localStorage.removeItem(k)));
    await yp.goto(BASE + "/next/#/search?q=" + encodeURIComponent("Test"));
    await yp.locator("[data-name=search-in-anime]").waitFor({ timeout: 15000 });
    const pills = await yp.locator("[data-ui=search-in] [data-name]").evaluateAll((b) => b.map((x) => x.dataset.name));
    ok(pills.join() === "search-in-youtube,search-in-titles,search-in-anime", "the new look's Search: YouTube first, then Movies and shows, then Anime (" + pills.join(",") + ")");
    ok((await yp.locator("[data-name=search-in-youtube]").getAttribute("aria-pressed")) === "true"
      && /Search YouTube/.test(await yp.locator("[data-ui=page-title]").innerText()), "the new look's Search: YouTube by default, as today's page");
    await yp.locator("[data-name=search-in-titles]").click();
    await yp.waitForFunction(() => /in=titles/.test(location.hash) && /q=Test/.test(location.hash), null, { timeout: 10000 });
    await yp.waitForFunction(() => /Test Movie/.test(document.querySelector("[data-ui=search-results]")?.innerText || ""), null, { timeout: 15000 });
    ok((await yp.locator("[data-name=search-in-titles]").getAttribute("aria-pressed")) === "true", "the new look's Search: the Movies and shows pill searches the addon alone, the term kept");
    await yp.goto(BASE + "/next/#/search");
    await yp.locator("[data-name=search-in-titles][aria-pressed=true]").waitFor({ timeout: 15000 });
    ok(true, "the new look's Search: starts on the last pick, as today's page");
    await yp.goto(BASE + "/next/#/search?in=titles&q=Test");
    await yp.locator("[data-name=search-in-anime]").click();
    await yp.waitForFunction(() => /in=anime/.test(location.hash) && /q=Test/.test(location.hash), null, { timeout: 10000 });
    const animeCard = await yp.waitForFunction(() => {
      const row = document.querySelector("[data-row='search:anime']");
      return !!row && /Test/.test(row.innerText) && !document.querySelector("[data-row='search:movies'], [data-row='search:youtube']");
    }, null, { timeout: 20000 }).then(() => true, () => false);
    ok(animeCard && /Search anime/.test(await yp.locator("[data-ui=page-title]").innerText()), "the new look's Search: the Anime pill searches AniList alone, the term kept");
    const animeHref = await yp.locator("[data-row='search:anime'] a[href]").first().getAttribute("href").catch(() => "");
    ok(/kitsu/.test(decodeURIComponent(animeHref || "")), "the new look's Search: an anime found opens as its show (" + animeHref + ")");
    await yp.locator("[data-name=search-in-youtube]").click();
    await yp.waitForFunction(() => /in=youtube/.test(location.hash) && /q=Test/.test(location.hash), null, { timeout: 10000 });
    await yp.waitForFunction(() => document.querySelector("[data-name=search-in-youtube]")?.getAttribute("aria-pressed") === "true", null, { timeout: 10000 });
    ok(/Search YouTube/.test(await yp.locator("[data-ui=page-title]").innerText()), "the new look's Search: back to YouTube, the term kept");
    ok(!errs.length, "the new look's YouTube tab and Search pills: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    await yp.close();
  }
  // Home's Anime: plan to watch (0.2.285): only what's Plan to watch on your list, not the whole list
  {
    const ap = await ctx.newPage();
    await ap.goto(BASE + "/next/#/");
    const post = (b) => ap.evaluate((b) => fetch("/api/tv/anime/list", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status), b);
    const st = [await post({ id: 1003, status: "PLANNING" }), await post({ id: 1100, status: "CURRENT" })];
    await ap.reload();
    const row = ap.locator('[data-row="anime-plan"]');
    // (Home's rows load only near the screen: brought into view, as a person scrolls to it; on a Sunday the admins' notes,
    // AIOStreams' since 0.2.297, put a New for you row above it)
    await ap.waitForFunction(() => {
      const r = document.querySelector('[data-row="anime-plan"]');
      r?.scrollIntoView({ block: "center" });
      return /Anime Film/.test(r?.textContent || "");
    }, null, { timeout: 30000 });
    ok(!/Long Anime/.test(await row.textContent()), "the new look's Home: Anime: plan to watch holds only what's Plan to watch (" + st.join() + ")");
    await post({ id: 1003, remove: true }); await post({ id: 1100, remove: true });
    await ap.close();
  }
  // (0.2.433, the audit's n1) Anime in the new look, as today's Anime page: a long anime's episodes in folding blocks
  // (story arcs where there are any), Hide watched, Newest first, Go to episode; Start over from episode 1; what AniList
  // says (the Japanese name, the studio, "Episode N comes out…" with Remind me, its recommendations); and an anime
  // Kitsu doesn't know on its own page (the fake AniList's 1005, in no id file)
  {
    const np = await ctx.newPage();
    const errs = [];
    np.on("pageerror", (e) => errs.push(e.message));
    const api = (path, body) => np.evaluate(([path, body]) => fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {})
      .then((r) => r.json().catch(() => ({}))), [path, body]);
    const open = async (hash) => { await np.goto("about:blank"); await np.goto(BASE + "/next/#" + hash); };
    await np.goto(BASE + "/next/#/");
    await np.evaluate(() => { localStorage.removeItem("encore-long-eps:hide"); localStorage.removeItem("encore-long-eps:newest"); });
    for (const id of [1100, 1101, 1005]) await api("/api/tv/anime/list", { id, remove: true });
    const heads = () => np.$$eval("[data-ui=episode-block]", (h) => h.map((x) => `${x.querySelector("[data-ui=episode-block-name]").textContent}|${x.getAttribute("aria-expanded")}|${x.querySelector("[data-ui=episode-block-state]").textContent}`));
    const drawn = () => np.locator("[data-ui=long-episodes] [data-ui=episode-list-item]").count();
    const focusedEpisode = () => np.evaluate(() => (document.activeElement?.closest("[data-ui=episode-list-item]")?.querySelector("[data-ui=episode-title]")?.textContent || "").trim());
    // 1. the long list
    await open("/item/series:kitsu:100");
    await np.locator("[data-ui=long-episodes] [data-ui=episode-block]").first().waitFor({ timeout: 30000 });
    let hs = await heads();
    ok(JSON.stringify(hs) === JSON.stringify(["Episodes 1–50|true|50 episodes", "Episodes 51–100|false|50 episodes", "Episodes 101–120|false|20 episodes"]) && await drawn() === 50,
      "(0.2.433) the new look: a long anime's episodes in blocks of 50 under headings, the first open, only its episodes drawn " + JSON.stringify(hs) + " " + await drawn());
    await api("/api/tv/anime/list", { id: 1100, status: "CURRENT", progress: 60 });
    await open("/item/series:kitsu:100");
    await np.locator('[data-ui=episode-block][data-block="51"][aria-expanded=true]').waitFor({ timeout: 30000 });
    hs = await heads();
    ok(hs[0].endsWith("|false|✓ All watched") && hs[1].endsWith("|true|10 of 50 watched"), "(0.2.433) the new look's long list: the block with your next episode open, how far you are on each " + JSON.stringify(hs));
    await np.click('[data-ui=episode-block][data-block="101"]');
    await np.locator('[data-ui=episode-block][data-block="101"][aria-expanded=true]').waitFor({ timeout: 10000 });
    ok(await np.locator("[data-ui=episode-block][aria-expanded=true]").count() === 1 && await drawn() === 20, "(0.2.433) the new look's long list: a heading opens its block, the open one folds (" + await drawn() + ")");
    await np.fill("[data-ui=long-episodes-jump]", "77");
    await np.press("[data-ui=long-episodes-jump]", "Enter");
    await np.locator('[data-ui=episode-block][data-block="51"][aria-expanded=true]').waitFor({ timeout: 10000 });
    const at77 = await waitFor(np, () => /Long episode 77/.test(document.activeElement?.closest("[data-ui=episode-list-item]")?.textContent || "")).then(() => true, () => false);
    ok(at77, "(0.2.433) the new look's long list: Go to episode opens its block on it (" + await focusedEpisode() + ")");
    await np.evaluate(() => document.activeElement?.blur());
    for (const k of ["1", "1", "5"]) await np.keyboard.press(k);
    const typed = (await np.locator("[data-ui=long-episodes-number]").textContent({ timeout: 5000 }).catch(() => "")).trim();
    await np.keyboard.press("Enter");
    const at115 = await waitFor(np, () => /Long episode 115/.test(document.activeElement?.closest("[data-ui=episode-list-item]")?.textContent || "")).then(() => true, () => false);
    ok(at115 && typed === "Episode 115", "(0.2.433) the new look's long list: the number keys go to an episode (" + typed + " → " + await focusedEpisode() + ")");
    await np.click("[data-ui=long-episodes-option][data-name=hide]");
    await np.waitForFunction(() => !document.querySelector('[data-ui=episode-block][data-block="1"]'), null, { timeout: 10000 });
    hs = await heads();
    ok(hs.length === 2 && hs[0].startsWith("Episodes 51–100") && await np.locator("[data-ui=long-episodes-option][data-name=hide][aria-pressed=true]").count() === 1
      && await np.evaluate(() => localStorage.getItem("encore-long-eps:hide")) === "1", "(0.2.433) the new look's long list: Hide watched, a finished block goes " + JSON.stringify(hs));
    await np.click("[data-ui=long-episodes-option][data-name=hide]");
    await np.click("[data-ui=long-episodes-option][data-name=newest]");
    await np.waitForFunction(() => document.querySelector("[data-ui=episode-block]")?.dataset.block === "101", null, { timeout: 10000 });
    if (!(await np.locator('[data-ui=episode-block][data-block="101"][aria-expanded=true]').count())) await np.click('[data-ui=episode-block][data-block="101"]');
    await np.locator('[data-ui=episode-block][data-block="101"][aria-expanded=true]').waitFor({ timeout: 10000 });
    const firstShown = (await np.locator("[data-ui=long-episodes] [data-ui=episode-list-item] [data-ui=episode-title]").first().textContent()).trim();
    ok(/Long episode 120/.test(firstShown), "(0.2.433) the new look's long list: Newest first, the last block and its last episode first (" + firstShown + ")");
    await np.click("[data-ui=long-episodes-option][data-name=newest]");
    // 4 (part). what AniList says on an anime's page, and its recommendations
    const facts = (await np.locator("[data-ui=anime-facts]").innerText({ timeout: 10000 }).catch(() => "")).replace(/\s+/g, " ");
    const recs = np.locator('[data-row="anime-recommendations"]');
    await recs.scrollIntoViewIfNeeded({ timeout: 10000 }).catch(() => {});
    const recNames = await recs.locator("[data-anime]").evaluateAll((c) => c.map((x) => `${x.dataset.anime}:${x.querySelector("a")?.getAttribute("href")}`)).catch(() => []);
    ok(/Long Anime \(romaji\)/.test(facts) && /テスト/.test(facts) && /Studio: Studio Test/.test(facts) && recNames.some((r) => /^1004:/.test(r)) && recNames.includes("1005:#/anime/1005"),
      "(0.2.433) the new look's anime page: its Japanese name, its studio, and AniList's recommendations (" + facts + "; " + recNames.join(" ") + ")");
    // 2. Start over from episode 1
    await np.locator("[data-name=anime-start-over]").click({ timeout: 10000 });
    const again = await waitFor(np, () => fetch("/api/tv/anime/1100").then((r) => r.json()).then((d) => d.entry?.progress === 0 && d.entry?.status === "CURRENT")).then(() => true, () => false);
    await np.waitForFunction(() => !document.querySelector("[data-name=anime-start-over]") && (document.querySelector("[data-ui=anime-progress]")?.textContent || "").trim().startsWith("0"), null, { timeout: 10000 }).catch(() => {});
    hs = await heads();
    ok(again && !(await np.locator("[data-name=anime-start-over]").count()) && hs[0].endsWith("50 episodes"),
      "(0.2.433) the new look's anime page: Start over from episode 1 (Watching, nothing watched; the button goes) " + JSON.stringify(hs));
    await api("/api/tv/anime/list", { id: 1100, remove: true });
    // 1 (arcs). story arcs are the blocks; an arc picked from Story arcs opens its block here, listing its episodes
    await open("/item/series:kitsu:101");
    await np.locator("[data-ui=long-episodes] [data-ui=episode-block][data-arc]").first().waitFor({ timeout: 30000 });
    hs = await heads();
    ok(JSON.stringify(hs) === JSON.stringify(["Alpha Arc|true|1–30 · 30 episodes", "Beta Arc|false|31–70 · 40 episodes", "Episodes 71–120|false|50 episodes"]),
      "(0.2.433) the new look's long list: story arcs as the blocks, then blocks of 50 " + JSON.stringify(hs));
    await np.locator("[data-ui=anime-arcs] [data-name=arc-31] a").click();
    await np.locator('[data-ui=episode-block][data-block="31"][aria-expanded=true]').waitFor({ timeout: 10000 });
    const arcTitles = await np.locator("[data-ui=long-episodes] [data-ui=episode-list-item] [data-ui=episode-title]").allTextContents();
    ok(await drawn() === 40 && /Long episode 31/.test(arcTitles[0] || "") && /kitsu(:|%3A)101$/.test(await np.evaluate(() => location.hash.split("?")[0])),
      "(0.2.433) the new look: an arc lists its episodes (Beta Arc: " + await drawn() + ", from " + (arcTitles[0] || "").trim() + "), not its first episode's page");
    await open("/item/series:kitsu:1");
    await np.locator("[data-ui=section][data-name=episodes] [data-ui=episode-card], [data-ui=section][data-name=episodes] [data-ui=episode-list-item]").first().waitFor({ timeout: 30000 });
    ok(!(await np.locator("[data-ui=long-episodes]").count()), "(0.2.433) the new look: a short list stays as it was, no blocks");
    // 5. an anime Kitsu doesn't know: its own page, from a recommendation and from Seasons
    await open("/item/series:kitsu:100");
    await np.locator('[data-row="anime-recommendations"] [data-anime="1005"] a').click({ timeout: 30000 });
    await np.locator("[data-ui=anime-page][data-anime='1005'] [data-ui=anime-unplayable]").waitFor({ timeout: 20000 });
    const un = (await np.locator("[data-ui=anime-page]").innerText()).replace(/\s+/g, " ");
    ok(/Unmapped Anime/.test(await np.locator("[data-ui=anime-page] h1").innerText()) && /can't find this one in anime addons yet/.test(un) && /Your anime list/.test(un)
      && await np.evaluate(() => location.hash) === "#/anime/1005", "(0.2.433) the new look: an anime Kitsu doesn't know opens on its own page, with your list's entry and why it can't play");
    const un5 = np.locator("[data-ui=anime-page][data-anime='1005']");
    // 4. "Episode N comes out…", and 3. Remind me while it isn't on your Watching list
    const nextLine = (await un5.locator("[data-ui=anime-next]").innerText()).trim();
    await un5.locator("[data-name=anime-remind]").click({ timeout: 10000 });
    const reminded = await waitFor(np, () => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => d.items.some((x) => x.key === "anime:1005:7"))).then(() => true, () => false);
    await un5.locator("[data-name=anime-remind][data-active]").waitFor({ timeout: 10000 }).catch(() => {});
    const remindSays = (await un5.locator("[data-name=anime-remind]").innerText().catch(() => "")).trim();
    ok(/^Episode 7 comes out (today |in \d+ days|\S+ \d)/.test(nextLine) && reminded && remindSays === "Reminder set",
      "(0.2.433) the new look's anime page: Episode N comes out…, and Remind me for it (" + nextLine + "; " + remindSays + ")");
    await un5.locator("[data-name=anime-remind]").click();
    const unreminded = await waitFor(np, () => fetch("/api/tv/reminders").then((r) => r.json()).then((d) => !d.items.some((x) => x.key === "anime:1005:7"))).then(() => true, () => false);
    await un5.locator("[data-name=anime-more]").click();   // (One more episode watched: it goes on your list, Watching)
    const listed = await waitFor(np, () => fetch("/api/tv/anime/1005").then((r) => r.json()).then((d) => d.entry?.progress === 1 && d.entry.status)).catch(() => "");
    await api("/api/tv/anime/list", { id: 1005, status: "CURRENT" });
    await open("/anime/1005");
    await un5.locator("[data-ui=anime-next]").waitFor({ timeout: 20000 });
    await un5.locator("[data-ui=anime-progress]").waitFor({ timeout: 10000 });
    ok(unreminded && !!listed && !(await un5.locator("[data-name=anime-remind]").count()),
      "(0.2.433) the new look's anime page: the reminder comes off; kept on your list from its page (" + listed + "), and no Remind me once you're Watching it");
    await api("/api/tv/anime/list", { id: 1005, remove: true });
    await open("/anime/seasons?genre=Mystery");
    const other = np.locator('[data-ui=anime-seasons] [data-ui=anime-others] [data-anime="1005"] a');
    await other.waitFor({ timeout: 30000 });
    const leftSays = (await np.locator("[data-ui=anime-seasons] [data-ui=anime-others-note]").innerText()).trim();
    await other.click();
    await un5.waitFor({ timeout: 20000 });
    ok(/doesn't know a Kitsu id for these \(1\)/.test(leftSays), "(0.2.433) the new look's Seasons: an anime that can't play yet is listed and opens its page (" + leftSays + ")");
    // …and the lists that left such anime out without saying: Search's Anime, and Discover's Anime (your list)
    await open("/search?in=anime&q=Unmapped");
    const foundOther = await np.locator('[data-ui=search-results] [data-ui=anime-others] [data-anime="1005"] a').getAttribute("href", { timeout: 30000 }).catch(() => "");
    await api("/api/tv/anime/list", { id: 1005, status: "PLANNING" });
    await open("/discover/view:anime:all?genre=" + encodeURIComponent("Plan to watch"));
    const listedOther = await np.locator('[data-ui=anime-others] [data-anime="1005"] a').getAttribute("href", { timeout: 30000 }).catch(() => "");
    const listedLine = (await np.locator('[data-ui=anime-others] [data-anime="1005"]').innerText().catch(() => "")).replace(/\s+/g, " ").trim();
    await api("/api/tv/anime/list", { id: 1005, remove: true });
    ok(foundOther === "#/anime/1005" && listedOther === "#/anime/1005" && /Plan to watch/.test(listedLine),
      "(0.2.433) the new look: Search's Anime and your anime list show the ones that can't play yet, each opening its page (" + foundOther + "; " + listedLine + ")");
    // an anime whose Kitsu id the server then finds (Kitsu's own mappings: the fake's 1004): its page moves on to its show
    await open("/anime/1004");
    const moved = await np.waitForFunction(() => /series(:|%3A)kitsu(:|%3A)4$/.test(location.hash.split("?")[0]), null, { timeout: 20000 }).then(() => true, () => false);
    ok(moved, "(0.2.433) the new look: an anime's own page moves on to its show once Encore knows its Kitsu id (" + await np.evaluate(() => location.hash) + ")");
    ok(!errs.length, "(0.2.433) the new look's anime pages: no page errors " + JSON.stringify(errs.slice(0, 3)));
    await np.close();
  }
  // Edit Home's second list, your addon's rows (0.2.286, the owner's c1): Up, Down, Shown / Hidden, saved as tv_rows;
  // Home follows it, and Back to the usual rows clears it
  {
    const hp = await ctx.newPage();
    const errs = []; hp.on("pageerror", (e) => errs.push(String(e)));
    await hp.goto(BASE + "/next/#/");
    await hp.evaluate(() => fetch("/api/me/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tv_home: [], tv_rows: [] }) }));
    await hp.reload();
    await hp.waitForFunction(() => !!document.querySelector('[data-row="view:view:movie:top"]'), null, { timeout: 30000 });
    await hp.locator("[data-name=home-edit]:not([data-ui=dialog])").first().click({ timeout: 30000 });
    const ad = hp.locator("[data-ui=home-ed][data-part=addon]");
    await ad.waitFor({ timeout: 10000 });
    const adRows = () => ad.locator("[data-ui=home-ed-row]").evaluateAll((r) => r.map((x) => x.dataset.row));
    const first = await adRows();
    ok(first.includes("movie:top") && first.includes("series:shows") && !first.includes("movie:find"), "Edit Home in the new look: your addon's rows listed, search-only ones out (" + first.join(",") + ")");
    const top = first.indexOf("movie:top");
    await ad.locator(`[data-ed="on"][data-i="${top}"]`).click();   // (Popular movies: hidden)
    const last = first.length - 1;
    await ad.locator(`[data-ed="up"][data-i="${last}"]`).click();   // (the last one up)
    await hp.locator("[data-name=home-edit-done]").click();
    await ad.waitFor({ state: "detached", timeout: 10000 });
    const saved = (await (await hp.request.get(BASE + "/api/me")).json()).settings.tv_rows || [];
    ok(saved.length === first.length && saved.find((r) => r.id === "movie:top")?.on === false && saved[last - 1]?.id === first[last],
      "Edit Home in the new look: your addon's rows saved to the profile (" + JSON.stringify(saved) + ")");
    await hp.waitForFunction(() => !document.querySelector('[data-ui=home-rows] [data-row="view:view:movie:top"]'), null, { timeout: 15000 });
    ok(true, "Edit Home in the new look: a hidden addon row leaves Home at once");
    await hp.locator("[data-name=home-edit]:not([data-ui=dialog])").first().click();
    await ad.waitFor({ timeout: 10000 });
    await hp.locator("[data-name=home-edit-usual]").click();
    await ad.waitFor({ state: "detached", timeout: 10000 });
    ok(!((await (await hp.request.get(BASE + "/api/me")).json()).settings.tv_rows || []).length, "Edit Home in the new look: Back to the usual rows clears your addon's rows too");
    ok(!errs.length, "Edit Home in the new look (addon rows): no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    // (0.2.286) Play takes the best version by itself, no list; Pick a version beside it lists them
    await hp.goto(BASE + "/next/#/item/movie:tt0000001");
    const play = hp.getByRole("button", { name: /^(Play|Resume)/ }).first();
    await play.waitFor({ timeout: 15000 });
    await play.click();
    await hp.waitForFunction(() => location.hash.startsWith("#/play/") || !!document.querySelector("[data-ui=version-name]"), null, { timeout: 20000 });
    ok(!(await hp.locator("[data-ui=version-name]").count()) && (await hp.evaluate(() => location.hash)).startsWith("#/play/"),
      "the new look: Play takes the best version by itself, no versions list (" + await hp.evaluate(() => location.hash) + ")");
    await hp.close();
  }
  {   // (0.2.300, the owner: "still doesn't see any menu on the tv app on the new view") the Encore TV app's web view
    // keeps a page at the screen's own width whatever its viewport tag asks (most boxes: 960 x 540), below the wide
    // layout's 1024: its menu shows all the same
    const tvs = await browser.newContext({ viewport: { width: 960, height: 540 }, isMobile: false, storageState: await ctx.storageState() });
    await tvs.addInitScript(FAKE);
    await tvs.addInitScript(() => {
      window.EncoreTVAndroid.isTV = () => true;
      try { localStorage.setItem("encore.newLook", "1"); localStorage.removeItem("encore.next.appPlayer"); } catch { /* none */ }
    });
    const sp = await tvs.newPage();
    await sp.goto(BASE + "/next/#/");
    await sp.waitForFunction(() => document.documentElement.hasAttribute("data-tv") && !!document.documentElement.dataset.nav, null, { timeout: 20000 });
    const smallRail = sp.locator("[data-ui=tv-rail]").first();
    await smallRail.waitFor({ timeout: 20000 });
    await sp.waitForFunction(() => { const r = document.querySelector("[data-ui=tv-rail]")?.getBoundingClientRect(); return !!r && r.width > 40 && r.height > 300; }, null, { timeout: 20000 }).catch(() => {});
    const small = await sp.evaluate(() => {
      const r = document.querySelector("[data-ui=tv-rail]").getBoundingClientRect();
      const row = document.querySelector("[data-ui=media-row-item]")?.getBoundingClientRect();
      return { w: innerWidth, rail: Math.round(r.width), h: Math.round(r.height), left: Math.round(r.left), rowLeft: row ? Math.round(row.left) : null,
        items: document.querySelectorAll("[data-ui=tv-rail] [data-ui=nav-item]").length,
        cast: !!document.querySelector("[data-ui=tv-rail] [data-name=screens]") };
    });
    ok(small.w === 960 && small.rail > 40 && small.h > 300 && small.left >= 0 && small.items >= 5 && (small.rowLeft == null || small.rowLeft >= small.rail),
      "the new look on a TV whose web view keeps 960 wide (the TV app's): its menu down the side, the page beside it (" + JSON.stringify(small) + ")");
    // (0.2.302, the owner: "there is a cast button on the tv. That's un needed") as today's page, no Cast on a TV
    ok(!small.cast, "the new look on a TV: no Cast to a screen in its menu (the TV is what's cast to), as today's page");
    await tvs.close();
  }
  {   // (0.2.288, the owner at 22:45: "on the tv layout there is no menu ... the cards are too big", "not really the 10 ft
    // layout we had before") on a TV the new look is its TV layout, its menu with names, smaller cards, even with the
    // app's player switch off
    // (isMobile: the page's viewport tag counts, as in the app's WebView, so its 1280-wide TV layout applies)
    const tvn = await browser.newContext({ viewport: { width: 1920, height: 1080 }, isMobile: true, storageState: await ctx.storageState() });
    await tvn.addInitScript(FAKE);
    await tvn.addInitScript(() => {
      window.EncoreTVAndroid.isTV = () => true;
      try { localStorage.setItem("encore.newLook", "1"); localStorage.removeItem("encore.next.appPlayer"); } catch { /* none */ }
    });
    const tp = await tvn.newPage();
    const errs = []; tp.on("pageerror", (e) => errs.push(String(e)));
    await tp.goto(BASE + "/next/#/");
    await tp.waitForFunction(() => document.documentElement.hasAttribute("data-tv") && !!document.documentElement.dataset.nav, null, { timeout: 20000 });
    const how = await tp.evaluate(() => [document.documentElement.dataset.host, document.documentElement.dataset.nav, innerWidth].join());
    ok(how === "encore-tv,tv-rail,1280", "the new look on a TV (the app's player off): the TV layout, 1280 wide, the TV's menu (" + how + ")");
    const rail = tp.locator("[data-ui=tv-rail]").first();
    await rail.waitFor({ timeout: 20000 });
    const home = rail.getByText("Home", { exact: true }).first();
    // (the names fade in: wait for them, as a person would see them a moment later)
    const shown = async () => await home.isVisible() && await home.evaluate((el) => { for (let e = el; e; e = e.parentElement) if (+getComputedStyle(e).opacity < 0.5) return false; return true; });
    for (let i = 0; i < 40 && !(await shown()); i++) await tp.waitForTimeout(250);
    ok(await shown(),
      "the new look on a TV: its menu down the side with names, as today's");
    // (a poster drawn, its frame there: a row's cards wait until it's near the screen, and a Sunday's New for you row,
    // the admins' AIOStreams note since 0.2.297, can stand first)
    const poster = tp.locator('[data-ui=media-row-item][class*="basis-[9rem]"] [data-focus-frame]').first();
    await poster.waitFor({ timeout: 20000 });
    // (0.2.296) today's size: today's 10-foot page is drawn for 960 x 540, scaled to the screen and then by its Size
    // (Account); the new look's rem scales the same way (lib/tv.ts), its posters today's 150 px of that
    const tvSize = () => tp.evaluate(() => {
      // (a poster's: a Continue watching row, wide cards, can come first)
      const fr = document.querySelector('[data-ui=media-row-item][class*="basis-[9rem]"] [data-focus-frame]');
      const rail = document.querySelector("[data-ui=tv-rail]"), items = [...rail.querySelectorAll("[data-ui=nav-item]")];
      return { root: parseFloat(getComputedStyle(document.documentElement).fontSize), z: innerHeight / 540, frame: Math.round(fr.getBoundingClientRect().width),
        // (Today's page's name is cut at 70% until 0.2.341 gives it a short one, as New and Cast have: left out here till then)
        fits: Math.round(items.at(-1).getBoundingClientRect().bottom) <= innerHeight,
        cut: items.filter((i) => i.dataset.name !== "todays-page" && i.lastElementChild.scrollWidth > i.lastElementChild.clientWidth + 1).length };
    });
    const sz = await tvSize();
    ok(Math.abs(sz.root - 16 * sz.z) < 0.1 && Math.abs(sz.frame - 150 * sz.z) <= 3 && sz.fits && !sz.cut,
      "the new look on a TV: today's size, a rem and a poster as today's 10-foot page's, its menu fitting the screen (" + JSON.stringify(sz) + ")");
    await tp.evaluate(() => localStorage.setItem("tv.uiSize", "0.7"));
    await tp.reload();
    await poster.waitFor({ timeout: 20000 });
    const sz7 = await tvSize();
    ok(Math.abs(sz7.root - 16 * sz7.z * 0.7) < 0.1 && Math.abs(sz7.frame - 105 * sz7.z) <= 3 && sz7.fits && !sz7.cut,
      "the new look on a TV: today's Size (70%) as well: smaller cards, about seven posters across (" + JSON.stringify(sz7) + ")");
    // (0.2.341) Today's page's name, cut at 70% in 0.2.334: "Today's" under its icon, as New and Cast are short
    const today7 = await tp.evaluate(() => { const i = document.querySelector("[data-ui=tv-rail] [data-ui=nav-item][data-name=todays-page]");
      return i && [i.lastElementChild.textContent, i.lastElementChild.scrollWidth <= i.lastElementChild.clientWidth + 1, i.getAttribute("aria-label")]; });
    ok(today7 && today7[0] === "Today's" && today7[1] && today7[2] === "Today's page", "the new look on a TV at 70%: Today's page's short name fits (" + JSON.stringify(today7) + ")");
    await tp.evaluate(() => localStorage.removeItem("tv.uiSize"));
    await tp.reload();
    await poster.waitFor({ timeout: 20000 });
    await rail.waitFor({ timeout: 20000 });
    // (0.2.290, the owner's pick at 00:15: today's 10-ft layout, closely) today's rail: narrow, each icon over its name,
    // nothing cut short; today's ring, 3 px in the accent
    const railLook = await tp.evaluate(() => {
      const nav = document.querySelector("[data-ui=tv-rail]");
      const home = nav.querySelector("[data-ui=nav-item][data-name]");
      const [icon, name] = home.children;
      const names = [...nav.querySelectorAll("[data-ui=nav-item] > span:last-child")];
      return { w: Math.round(nav.getBoundingClientRect().width), under: name.getBoundingClientRect().top >= icon.getBoundingClientRect().bottom - 1,
        cut: names.filter((n) => n.scrollWidth > n.clientWidth + 1).map((n) => n.textContent), last: nav.querySelector("[data-ui=nav-item]:last-of-type")?.dataset.name,
        names: names.map((n) => n.textContent) };
    });
    ok(railLook.w <= 120 && railLook.under && !railLook.cut.length && railLook.names.includes("New") && railLook.names.at(-1) === "You",
      "the new look on a TV: today's rail, narrow, each icon over its name, You at the bottom, nothing cut short (" + JSON.stringify(railLook) + ")");
    await tp.keyboard.press("ArrowRight");
    await tp.waitForTimeout(400);
    const ring = await waitFor(tp, () => {
      const el = document.activeElement?.closest("[data-focus=own]") ? document.activeElement.querySelector("[data-focus-frame]") || document.activeElement : document.activeElement;
      if (!el || el === document.body) return null;
      const cs = getComputedStyle(el);
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--color-brand-500").trim();
      return cs.outlineStyle !== "none" ? { w: cs.outlineWidth, c: cs.outlineColor, accent } : null;
    }, null, { timeout: 5000 }).catch(() => null);
    const nums = (x) => (String(x).match(/\d+(\.\d+)?/g) || []).slice(0, 3).join();
    ok(ring && ring.w === "3px" && nums(ring.c) === nums(ring.accent),
      "the new look on a TV: today's ring, 3 px in the accent (" + JSON.stringify(ring) + ")");
    // (0.2.292) today's zoom on the focused card (1.06), its row leaving room for it and its ring, its name moved down
    const zoom = await tp.evaluate(async () => {
      const card = document.querySelector("[data-ui=media-row-item] [data-focus=own]");
      card.focus();
      await new Promise((r) => setTimeout(r, 400));
      const frame = card.querySelector("[data-focus-frame]");
      const clip = card.closest(".UI-Carousel__content, [data-nav-self-scroll]");
      const m = new DOMMatrix(getComputedStyle(frame).transform);
      const f = frame.getBoundingClientRect(), c = clip.getBoundingClientRect(), ring = 6;
      const name = frame.nextElementSibling?.getBoundingClientRect();
      return { scale: Math.round(m.a * 100) / 100, visible: card.matches(":focus-visible"), room: f.left - ring >= c.left - 0.5 && f.top - ring >= c.top - 0.5,
        clear: !name || name.top >= f.bottom + ring - 0.5 };
    });
    ok(zoom.visible && zoom.scale === 1.06 && zoom.room && zoom.clear,
      "the new look on a TV: today's zoom on the focused card, room for it in its row, its name clear (" + JSON.stringify(zoom) + ")");
    // (0.2.291, the owner's pick at 00:15: today's 10-ft layout, closely) a title's page as today's: at the top, a smaller
    // title, each button's name under its icon
    await tp.goto(BASE + "/next/#/item/movie:tt0000001");
    await tp.locator("[data-ui=item-title]").first().waitFor({ timeout: 20000 });
    await tp.locator("[data-ui=item-tv-action]").first().waitFor({ timeout: 15000 });
    await tp.waitForTimeout(500);
    const itemLook = await tp.evaluate(() => {
      const title = document.querySelector("[data-ui=item-title]");
      const named = [...document.querySelectorAll("[data-ui=item-tv-action]")].map((c) => {
        const btn = c.querySelector("button"), label = c.lastElementChild;
        return { name: c.dataset.name, label: label.textContent, under: label.getBoundingClientRect().top >= btn.getBoundingClientRect().bottom - 1,
          cut: label.scrollWidth > label.clientWidth + 1 };
      });
      return { size: parseFloat(getComputedStyle(title).fontSize), top: Math.round(title.getBoundingClientRect().top), named };
    });
    ok(itemLook.size <= 36 && itemLook.top <= 160 && itemLook.named.length >= 2 && itemLook.named.every((n) => n.under && !n.cut && n.label),
      "the new look on a TV: a title's page as today's, at the top, a smaller title, each button's name under its icon (" + JSON.stringify(itemLook) + ")");
    // (0.2.308, the owner's i1) on a TV, Home's "Hi, <name>" and Search YouTube: a button that opens Search YouTube, so the
    // remote never lands in a text field on Home
    await tp.goto(BASE + "/next/#/");
    await tp.locator("[data-ui=home-hello]").waitFor({ timeout: 20000 });
    const tvTop = await tp.evaluate(() => ({ hello: document.querySelector("[data-ui=home-hello]")?.textContent,
      button: document.querySelector("[data-ui=home-search]")?.tagName, input: !!document.querySelector("[data-ui=home-top] input") }));
    ok(tvTop.hello === "Hi, viewer" && tvTop.button === "BUTTON" && !tvTop.input, "the new look on a TV: Home's \"Hi, viewer\" and Search YouTube, a button, no text field (" + JSON.stringify(tvTop) + ")");
    await tp.locator("[data-ui=home-search]").focus();
    await tp.keyboard.press("Enter");
    await tp.waitForFunction(() => /^#\/search/.test(location.hash) && /in=youtube/.test(location.hash), null, { timeout: 10000 });
    ok(true, "the new look on a TV: Home's Search YouTube opens Search YouTube");
    ok(!errs.length, "the new look on a TV: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    await tvn.close();
  }
  {   // (0.2.289, the owner's yes at 21:53) the server updated: What's new once in the new look, as today's page
    const up = await ctx.newPage();
    const errs = []; up.on("pageerror", (e) => errs.push(String(e)));
    await up.goto(BASE + "/next/#/");
    const was = await up.evaluate(() => fetch("/api/updates?app=tv").then((r) => r.json()));
    await up.evaluate(() => fetch("/api/updates/seen", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: "0.2.1" }) }));
    await up.reload();
    const news = up.locator("[data-ui=dialog][data-name=server-news]");
    await news.waitFor({ timeout: 20000 });
    const said = await news.innerText();
    ok(/What's new on your server/.test(said) && said.includes("0.2.1") && said.includes(was.changes[0].title),
      "the new look: after the server updates, What's new on your server, once (" + said.slice(0, 120).replace(/\n/g, " ") + ")");
    await up.locator("[data-name=server-news-ok]").click();
    await news.waitFor({ state: "detached", timeout: 10000 });
    ok(await waitFor(up, (v) => fetch("/api/updates?app=tv").then((r) => r.json()).then((d) => d.seen === v), was.version),
      "the new look: What's new seen is kept for the profile (one device shows it)");
    await up.reload();
    await up.waitForTimeout(3000);
    ok(!(await news.count()), "the new look: What's new isn't shown again");
    ok(!errs.length, "the new look's What's new: no page errors (" + errs.slice(0, 3).join(" | ") + ")");
    await up.close();
  }
  // (0.2.319, the owner's i1) side-by-side pictures of today's page and the new look, for each release's Checks:
  // with SIDE_BY_SIDE=<folder> (tools/ci-full.sh sets it on GitHub), one picture a page, today's on the left. Pictures
  // only: nothing here can fail the run.
  if (process.env.SIDE_BY_SIDE) {
    const dir = process.env.SIDE_BY_SIDE;
    const PAIRS = [
      ["home", "/#/", "/next/#/"],
      ["search-youtube", "/#/search?q=Test", "/next/#/search?in=youtube&q=Test"],
      ["video", "/#/watch/vvvvvvvvvv1", "/next/#/item/video:vvvvvvvvvv1"],
      ["youtube-library", "/#/library", "/next/#/discover/view:yt:all"],
      ["subscriptions", "/#/subscriptions", "/next/#/subscriptions"],
      ["movies", "/#/movies", "/next/#/discover"],
      ["movie", "/#/title/movie/tt0000001", "/next/#/item/movie:tt0000001"],
      ["show", "/#/title/series/tt0000002", "/next/#/item/series:tt0000002"],
      ["anime", "/#/anime", "/next/#/discover/view:anime:all"],
      ["live-tv", "/#/live", "/next/#/live"],
      ["history", "/#/history", "/next/#/history"],
      // (0.2.324) a YouTube channel's page and a playlist's
      ["channel", "/#/channel/UCfakechannel00000000001", "/next/#/item/ytchannel:UCfakechannel00000000001"],
      ["playlist", "/#/playlist/PLfakeplaylist01", "/next/#/item/ytlist:PLfakeplaylist01"],
    ];
    // (the owner's n4, 13:58: TV-size pictures too) a computer's size, then a TV's (the app's 960x540, isTV)
    const SIZES = [{ w: 1280, h: 800, tv: false, end: "" }, { w: 960, h: 540, tv: true, end: "-tv" }];
    const made = [];
    for (const size of SIZES) {
    let sctx;
    try {
      mkdirSync(dir, { recursive: true });
      // (a TV's: its WebView keeps the page's viewport width, useWideViewPort in MainActivity.kt, so the new look lays out
      // at 1280 as on the TV; isMobile is what makes Chromium read it)
      sctx = await browser.newContext({ viewport: { width: size.w, height: size.h }, isMobile: size.tv, storageState: await ctx.storageState() });
      if (size.tv) {
        await sctx.addInitScript(FAKE);
        await sctx.addInitScript(() => { window.EncoreTVAndroid.isTV = () => true; });
      }
      const sp = await sctx.newPage();
      const snap = async (url) => {
        await sp.goto(BASE + url);
        await sp.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
        await sp.waitForTimeout(1500);
        return (await sp.screenshot()).toString("base64");
      };
      for (const [i, [name, today, next]] of PAIRS.entries()) {
        try {
          const a = await snap(today), b = await snap(next);
          const file = `${String(i + 1).padStart(2, "0")}-${name}${size.end}.png`;
          const cp = await browser.newPage();
          await cp.setViewportSize({ width: 2 * size.w + 40, height: size.h + 100 });
          await cp.setContent(`<body style="margin:0;background:#222;color:#eee;font:20px sans-serif">
            <div style="display:flex;gap:40px;padding:12px 0 0 0"><div style="width:${size.w}px">Today's page · ${today}${size.tv ? " (TV)" : ""}</div><div style="width:${size.w}px">The new look · ${next}${size.tv ? " (TV)" : ""}</div></div>
            <div style="display:flex;gap:40px;padding-top:8px"><img style="width:${size.w}px" src="data:image/png;base64,${a}"><img style="width:${size.w}px" src="data:image/png;base64,${b}"></div></body>`);
          await cp.screenshot({ path: path.join(dir, file), fullPage: true });
          await cp.close();
          made.push(file);
        } catch (e) {
          console.log(`side by side: ${name}${size.end} left out (${String(e).split("\n")[0]})`);
        }
      }
    } catch (e) {
      console.log(`side by side: none at ${size.w}x${size.h} (${String(e).split("\n")[0]})`);
    } finally {
      await sctx?.close().catch(() => {});
    }
    }
    try {
      writeFileSync(path.join(dir, "index.html"), `<!DOCTYPE html><meta charset="utf-8"><title>Today's page and the new look</title>
<body style="background:#111;color:#eee;font:16px sans-serif">${made.map((f) => `<h2>${f}</h2><img style="max-width:100%" src="${f}">`).join("\n")}</body>`);
      console.log(`side by side: ${made.length} of ${PAIRS.length * SIZES.length} pictures in ${dir}`);
    } catch (e) {
      console.log(`side by side: no index (${String(e).split("\n")[0]})`);
    }
  }
  console.log("\nALL TV WEB TESTS PASSED");
} catch (e) {
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser?.close();
  for (const p of procs) p.kill();
  // (the owner's t1, 2026-12-15: a run that passed takes its folders away; a failed one keeps them, to look at)
  if (!process.exitCode) {
    await new Promise((r) => setTimeout(r, 1000));   // (the servers stopping)
    for (const d of [clips, files, env.DATA_DIR]) {
      try { rmSync(d, { recursive: true, force: true }); } catch { /* still in use: left */ }
    }
  }
}
