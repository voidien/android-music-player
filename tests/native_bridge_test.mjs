// The Android app's bridge: runs the real web app in Chromium with a pretend
// window.EncoreAndroid (the phone's music player) and checks the two stay in step.
//   node tests/native_bridge_test.mjs        (needs Playwright; starts its own server)
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require("playwright")); } catch { ({ chromium } = require(path.join(process.env.NODE_PATH || "/opt/node-tools/node_modules", "playwright"))); }

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const MEDIA = 9298, APP = 8298, BASE = `http://127.0.0.1:${APP}`;
const env = { ...process.env, DATA_DIR: mkdtempSync(path.join(tmpdir(), "encore-")), PORT: String(APP), BIND: "127.0.0.1",
  PROVIDER_MODULE: "fake_provider", TV_PORT: "0", MOCK_MEDIA: `http://127.0.0.1:${MEDIA}`, STREAM_HOSTS: "127.0.0.1",
  IMG_HOSTS: "googleusercontent.com,127.0.0.1", MIN_FREE_GB: "0", YTDLP_AUTO_UPDATE: "0", PUBLIC: "0",
  ENCORE_FEATURES: "retry_downloads" };
for (const k of ["HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"]) delete env[k];
const procs = [spawn("python3", [path.join(ROOT, "tests/mock_media.py"), String(MEDIA)], { env, stdio: "inherit" }),
  spawn("python3", [path.join(ROOT, "server/app.py")], { env, stdio: "inherit" })];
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
const ok = (cond, msg) => { if (!cond) throw new Error("FAILED: " + msg); console.log("✓ " + msg); };

// the pretend phone player: plays 3-second "songs", moves on to the next one by itself
const FAKE = () => {
  const log = [], P = { items: [], i: 0, pos: 0, pwr: false, repeatOne: false, vol: 1 };
  // (in the order sent: a setTimeout made inside the setInterval below waits 4 ms more than one made elsewhere, so a
  // "playing" state from just before a pause could reach the page after the pause's own and leave it thinking it plays)
  const queue = [];
  const emit = (m) => { queue.push(m); setTimeout(() => { const x = queue.shift(); if (x && window.__encoreNative) window.__encoreNative(JSON.stringify(x)); }, 0); };
  const state = () => { const it = P.items[P.i]; if (it) emit({ type: "state", id: it.id, pos: P.pos, dur: 3, pwr: P.pwr, buffering: false, ended: !!P.ended }); };
  setInterval(() => {
    if (!P.pwr || P.ended || !P.items[P.i]) return;
    P.pos = Math.round((P.pos + 0.25) * 100) / 100;
    if (P.pos >= 3) {
      if (P.repeatOne) P.pos = 0;
      else if (P.i + 1 < P.items.length) { P.i++; P.pos = 0; emit({ type: "advanced", id: P.items[P.i].id }); }
      else { P.ended = true; P.pwr = false; P.pos = 3; }
    }
    state();
  }, 100);
  window.__castState = (state, time, duration, ended = false) => window.__castNative(JSON.stringify({ type: "state", state, time, duration, ended, volume: 1 }));
  window.__fake = { P, log, emit, state };
  window.EncoreAndroid = {
    appVersion: () => "1.0.5",
    showKeyboard: () => log.push(["showKeyboard"]),
    setTrack: (j) => { const d = JSON.parse(j); P.radio = d.radio; log.push(["setTrack", d.current.id, d.upcoming.map((u) => u.id)]); P.items = [d.current, ...d.upcoming]; P.i = 0; P.pos = 0; P.ended = false; P.pwr = false; state(); },
    setUpcoming: (j) => { const d = JSON.parse(j); P.radio = d.radio; log.push(["setUpcoming", d.current, d.upcoming.map((u) => u.id)]); if (P.items[P.i]?.id === d.current) P.items = [P.items[P.i], ...d.upcoming], P.i = 0; },
    play: () => { log.push(["play"]); if (P.ended) { P.ended = false; P.pos = 0; } P.pwr = true; state(); },
    pause: () => { log.push(["pause"]); P.pwr = false; state(); },
    seek: (ms) => { log.push(["seek", ms]); P.pos = ms / 1000; state(); },
    setVolume: (v) => { P.vol = v; },
    setRepeatOne: (on) => { P.repeatOne = on; },
    stop: () => { log.push(["stop"]); P.items = []; P.pwr = false; },
    state: () => { const it = P.items[P.i]; return JSON.stringify(it ? { id: it.id, url: it.url, pos: P.pos, dur: 3, playing: P.pwr, index: P.i, tracks: P.items.map((x) => JSON.parse(x.track)) } : null); },
    cacheTrack: (seq, url, track) => { log.push(["cache", url, JSON.parse(track).id]); emit({ type: "cached", seq, ok: true, size: 1234 }); },
    uncacheTrack: (url) => log.push(["uncache", url]),
    uncacheAll: () => log.push(["uncacheAll"]),
    isCached: () => true,
    changeServer: () => log.push(["changeServer"]),
    checkForUpdate: () => log.push(["checkForUpdate"]),
    installUpdate: () => log.push(["installUpdate"]),
    castAvailable: () => true,
    castState: (j) => { log.push(["castState", j === "null" ? null : JSON.parse(j)]); },
    castStart: () => { log.push(["castStart"]); setTimeout(() => window.__castNative(JSON.stringify({ type: "session", name: "Living room" })), 30); },
    castEnd: () => { log.push(["castEnd"]); window.__castNative(JSON.stringify({ type: "session", name: null })); },
    castLoad: (j) => { const o = JSON.parse(j); log.push(["castLoad", o]); window.__cast = { o, t: o.start || 0 }; window.__castState("playing", o.start || 0, o.duration); },
    castPlay: () => { log.push(["castPlay"]); },
    castPause: () => { log.push(["castPause"]); },
    castSeek: (ms) => { log.push(["castSeek", ms]); },
    castVolume: (v) => { log.push(["castVolume", v]); },
    appCert: () => JSON.stringify({ package: "app.encore.android", sha256: Array.from({ length: 32 }, (_, i) => (i * 5 % 256).toString(16).padStart(2, "0").toUpperCase()).join(":") }),
    appLockSupported: () => true,
    appLock: () => !!window.__lockOn,
    setAppLock: (on) => { log.push(["setAppLock", on]); setTimeout(() => { window.__lockOn = on; window.__appLockDone(on); }, 20); },
    passkeyCreate: (id, json) => { log.push(["passkeyCreate", JSON.parse(json).rp.id]); setTimeout(() => window.__passkeyDone(id, JSON.stringify({ error: "Cancelled" })), 20); },
    passkeyGet: (id, json) => { log.push(["passkeyGet", JSON.parse(json).rpId]); setTimeout(() => window.__passkeyDone(id, JSON.stringify({ error: "No passkey for Encore on this device" })), 20); },
    visualizer: (on) => {
      log.push(["visualizer", on]);
      clearInterval(window.__vizTimer);
      if (!on) return;
      emit({ type: "vizstate", on: true });
      const f = btoa(String.fromCharCode(...Array.from({ length: 512 }, (_, i) => (i < 64 ? 200 : 0))));
      const w = btoa(String.fromCharCode(...Array.from({ length: 1024 }, (_, i) => 128 + Math.round(60 * Math.sin(i / 20)))));
      window.__vizTimer = setInterval(() => emit({ type: "viz", f, w, rate: 44100 }), 50);
    },
  };
};

let browser;
async function main() {
  for (let k = 0; k < 50; k++) { try { await fetch(`${BASE}/api/auth/state`); break; } catch { await sleep(200); } }
  const r = await fetch(`${BASE}/api/auth/setup`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "Dad", password: "correct horse" }) });
  const cookie = r.headers.get("set-cookie").split(";")[0].split("=");
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
  const ctx = await browser.newContext();
  await ctx.addCookies([{ name: cookie[0], value: cookie[1], url: BASE }]);
  await ctx.addInitScript(FAKE);
  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.error("page error:", e.message));
  await page.goto(BASE);
  await page.waitForFunction(() => window.state?.me || document.querySelector("#player") && typeof Player !== "undefined" && state.me);
  const alb = await (await fetch(`${BASE}/api/album/MPREb_fakealbum1`, { headers: { Cookie: cookie.join("=") } })).json();
  const ids = alb.tracks.map((t) => t.id);

  await page.evaluate((tracks) => Player.load(tracks, 0), alb.tracks);
  await sleep(400);
  let log = await page.evaluate(() => window.__fake.log);
  ok(log[0][0] === "setTrack" && log[0][1] === ids[0] && log[0][2].join() === ids.slice(1).join(), "playing a list hands the phone the song and the ones after it");
  ok(log.some((l) => l[0] === "play"), "and starts it");
  const url = await page.evaluate(() => window.__fake.P.items[0].url);
  ok(url.startsWith(BASE + "/api/stream/") , "songs are full server addresses");
  ok(await page.evaluate(() => document.querySelector("#p-play").getAttribute("aria-label") === "Pause"), "the page shows it playing");

  await page.waitForFunction((id) => document.querySelector("#p-title").textContent && window.__fake.P.items[window.__fake.P.i].id === id, ids[1], { timeout: 6000 });
  await sleep(300);
  ok(await page.evaluate((t) => document.querySelector("#p-title").textContent === t, alb.tracks[1].title), "when the phone moves on by itself, the page follows");
  log = await page.evaluate(() => window.__fake.log);
  ok(log.filter((l) => l[0] === "setTrack").length === 1, "without reloading the song");

  // adding songs updates what the phone has queued
  const radio = await (await fetch(`${BASE}/api/radio?id=aaaaaaaaaaa`, { headers: { Cookie: cookie.join("=") } })).json();
  await page.evaluate((t) => Player.addToQueue([t[1]]), radio.tracks);
  log = await page.evaluate(() => window.__fake.log);
  const last = log.filter((l) => l[0] === "setUpcoming").pop();
  ok(last && last[2].includes(radio.tracks[1].id), "queue changes reach the phone");
  // with the app swiped away the phone goes on by itself: it holds the whole queue, and knows whether Autoplay may add more
  await page.evaluate((t) => Player.addToQueue(t), radio.tracks.filter((x) => x.id).slice(2));
  log = await page.evaluate(() => window.__fake.log);
  ok(log.filter((l) => l[0] === "setUpcoming").pop()[2].length > 5, "the phone is handed the whole queue, not just the next 5");
  await page.evaluate((t) => Player.load(t, 0, { radio: true }), radio.tracks.filter((x) => x.id).slice(0, 2));
  ok(await page.evaluate(() => window.__fake.P.radio === true), "a radio: the phone is told it may add similar songs itself");
  await page.evaluate((t) => Player.load(t, 1), alb.tracks);   // (the second song: "previous" below has one to go back to)
  await page.waitForFunction(() => window.__fake.P.radio === false && window.__fake.P.pwr);
  ok(true, "an album (Autoplay off for it): the phone isn't");
  await sleep(600);

  // pausing from the notification
  await page.evaluate(() => { window.__fake.P.pwr = false; window.__fake.state(); });
  await sleep(400);
  ok(await page.evaluate(() => document.querySelector("#p-play").getAttribute("aria-label") === "Play"), "pausing from the notification shows in the page");
  await page.click("#p-play");
  await sleep(300);
  ok(await page.evaluate(() => window.__fake.P.pwr), "the page's play button plays on the phone");

  // previous from the notification at the start of a song asks the page
  const before = await page.evaluate(() => document.querySelector("#p-title").textContent);
  await page.evaluate(() => window.__fake.emit({ type: "command", name: "previous" }));
  await sleep(400);
  const after = await page.evaluate(() => document.querySelector("#p-title").textContent);
  ok(after !== before, "previous from the car / notification goes back a song");

  // seeking
  await page.evaluate(() => { const a = audioEl; a.currentTime = 1.5; });
  log = await page.evaluate(() => window.__fake.log);
  ok(log.some((l) => l[0] === "seek" && l[1] === 1500), "seeking moves the phone's player");

  // sleep timer "End of song": the phone mustn't move on by itself
  const sleepAt = await page.evaluate(() => { const P = window.__fake.P; document.querySelector('#sleep-sheet [data-sleep="end"]').click(); return P.i; });
  log = await page.evaluate(() => window.__fake.log);
  ok(log.filter((l) => l[0] === "setUpcoming").pop()[2].length === 0, "sleep timer 'End of song': the phone is given no songs after this one");
  await page.waitForFunction(() => window.__fake.P.ended, null, { timeout: 8000 });
  await sleep(500);
  ok(await page.evaluate((i) => window.__fake.P.i === i && !window.__fake.P.pwr, sleepAt), "and stops at the end of the song");
  log = await page.evaluate(() => window.__fake.log);
  ok(log.filter((l) => l[0] === "setUpcoming").pop()[2].length > 0 && log.at(-1)[0] !== "play", "then gets its upcoming songs back, paused");
  await page.click("#p-play");
  await sleep(300);

  // saving to the phone
  await page.evaluate((t) => Device.save([t]), alb.tracks[0]);
  await page.waitForFunction((id) => window.__fake.log.some((l) => l[0] === "cache" && l[2] === id) && Device.has(id), ids[0], { timeout: 15000 }).catch(() => {});   // (a busy machine is slower)
  log = await page.evaluate(() => window.__fake.log);
  ok(log.some((l) => l[0] === "cache" && l[2] === ids[0]) && await page.evaluate((id) => Device.has(id), ids[0]), "save to this device goes into the app's storage");

  // a reload picks up what the phone is playing, without restarting it
  await page.evaluate(() => { window.__fake.P.pwr = true; });
  const fakeState = await page.evaluate(() => window.EncoreAndroid.state());
  const playingId = JSON.parse(fakeState).id;
  await page.addInitScript((s) => { const real = window.EncoreAndroid; window.EncoreAndroid.state = () => s; void real; }, fakeState);
  await page.reload();
  await page.waitForFunction(() => typeof Player !== "undefined" && document.querySelector("#p-title").textContent);
  await sleep(300);
  log = await page.evaluate(() => window.__fake.log);
  ok(!log.some((l) => l[0] === "setTrack"), "after a reload the page doesn't restart the song");
  const title = await page.evaluate(() => document.querySelector("#p-title").textContent);
  const want = [...alb.tracks, ...radio.tracks].find((t) => t.id === playingId).title;
  ok(title === want, "and shows the song the phone is playing");

  // the car starting something while the page is open
  await page.evaluate((t) => window.__fake.emit({ type: "command", name: "queue", tracks: t, index: 1 }), radio.tracks.filter((x) => x.id));
  await sleep(300);
  ok(await page.evaluate((t) => document.querySelector("#p-title").textContent === t, radio.tracks.filter((x) => x.id)[1].title), "a queue started in Android Auto shows in the page");

  // the visualizer draws what the phone's player sends
  await page.evaluate(() => Player.open());
  await page.click('.np-tabs [data-view="viz"]');
  await sleep(300);
  if (await page.isVisible("#viz-start")) await page.click("#viz-start");
  await sleep(500);
  log = await page.evaluate(() => window.__fake.log);
  ok(log.some((l) => l[0] === "visualizer" && l[1] === true) && await page.evaluate(() => document.querySelector("#viz-start").hidden), "the visualizer starts from the phone's audio");
  const lit = await page.evaluate(() => { const c = document.querySelector("#np-canvas"); const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; return n; });
  ok(lit > 100, "and draws bars");
  await page.click('.np-tabs [data-view="cover"]');
  await sleep(200);
  log = await page.evaluate(() => window.__fake.log);
  ok(log.filter((l) => l[0] === "visualizer").pop()[1] === false, "and stops when it's off screen");
  await page.evaluate(() => Player.close());

  // Account page: App & updates (up to date: Check asks the app)
  await page.evaluate(() => { location.hash = "#/account"; });
  await page.waitForSelector("#upd-check");
  await page.waitForSelector("#np", { state: "hidden" });   // the player sheet's closing animation is done
  ok(!(await page.evaluate(() => document.querySelector("#avatar").classList.contains("has-update"))), "up to date: no dot on the avatar");
  await page.$eval("#upd-check", (b) => b.click());           // the player bar can sit over it; this checks the bridge, not the layout
  await page.waitForFunction(() => window.__fake.log.some((l) => l[0] === "checkForUpdate"));
  ok(true, "Account → Check asks the app");

  // a newer app build on the server (and new server code waiting): the box says so, with what's new
  const data = env.DATA_DIR;
  mkdirSync(path.join(data, "android"), { recursive: true });
  writeFileSync(path.join(data, "android", "Encore.apk"), "PK-fake");
  writeFileSync(path.join(data, "android", "version.json"), JSON.stringify({ versionCode: 7, versionName: "1.0.7", changes: [
    { code: 7, name: "1.0.7", changes: ["Updates are easy to find"] }, { code: 6, name: "1.0.6", changes: ["A fix from build 6"] },
    { code: 5, name: "1.0.5", changes: ["Already installed"] }] }));
  writeFileSync(path.join(data, "update-status.json"), JSON.stringify({ at: Date.now() / 1000, state: "waiting", message: "2 new change(s) upstream; updating when Encore is free." }));
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#avatar").classList.contains("has-update"), null, { timeout: 8000 });
  ok(true, "an update is ready: a dot on the avatar");
  await page.evaluate(() => { location.hash = "#/"; location.hash = "#/account"; });
  await page.waitForSelector("#upd-app");
  const box = await page.textContent(".upd-panel");
  ok(/Version 1\.0\.7 is ready/.test(box) && box.includes("Updates are easy to find") && box.includes("A fix from build 6") && !box.includes("Already installed"),
    "App & updates: the new version and what's new since the installed one");
  ok(/Update server/.test(box) && /new change/.test(box), "admins: the server's waiting update, with a button");
  await page.$eval("#upd-app", (b) => b.click());
  await page.waitForFunction(() => window.__fake.log.some((l) => l[0] === "installUpdate"));
  ok(true, "Update installs straight away (what's new was already shown)");
  await page.$eval("#upd-server", (b) => b.click());
  for (let k = 0; k < 20 && !existsSync(path.join(data, "update-request")); k++) await sleep(100);
  ok(existsSync(path.join(data, "update-request")), "Update server asks the server's update service");
  await page.waitForFunction(() => /Update requested/.test(document.querySelector("#upd-srv-text")?.textContent || ""), null, { timeout: 8000 });
  ok(true, "and says so");

  // newer builds that only rebuilt the same app (nothing of its own listed): not offered
  writeFileSync(path.join(data, "android", "version.json"), JSON.stringify({ versionCode: 9, versionName: "1.0.9", changes: [
    { code: 5, name: "1.0.5", changes: ["Already installed"] }] }));
  writeFileSync(path.join(data, "update-status.json"), JSON.stringify({ at: Date.now() / 1000, state: "ok", message: "Up to date (Encore x)." }));
  await page.reload();
  await page.evaluate(() => { location.hash = "#/"; location.hash = "#/account"; });
  await page.waitForSelector("#upd-check");
  ok(!(await page.evaluate(() => document.querySelector("#avatar").classList.contains("has-update"))) && /Up to date/.test(await page.textContent(".upd-panel")),
    "a newer build with nothing of this app's own: up to date, no dot");

  // flag retry_downloads: a failed download can be asked again from the list
  await page.evaluate(() => fetch("/api/downloads", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tracks: [{ id: "eeeeeeeeeee", title: "Gone Song", artists: [{ name: "A" }] }], fmt: "m4a" }) }));
  await page.evaluate(() => { location.hash = "#/"; location.hash = "#/downloads"; });
  await page.waitForSelector("[data-retry-job]", { timeout: 15000 });
  const jobsBefore = await page.evaluate(async () => (await (await fetch("/api/downloads")).json()).jobs.length);
  await page.$eval("[data-retry-job]", (b) => b.click());
  await waitFor(page, async (n) => (await (await fetch("/api/downloads")).json()).jobs.length > n, jobsBefore, { timeout: 8000 });
  ok(true, "a failed download has Retry, and it queues the song again");

  // follow an artist: the button, Library's list, and their new music on Home
  await page.evaluate(() => { location.hash = "#/artist/UCfakeartist0000000000001"; });
  await page.waitForSelector("#ar-follow");
  ok(/Follow/.test(await page.textContent("#ar-follow")) && await page.getAttribute("#ar-follow", "aria-pressed") === "false", "artist page: a Follow button");
  await page.click("#ar-follow");
  await page.waitForFunction(() => document.querySelector("#ar-follow").getAttribute("aria-pressed") === "true" && /Following/.test(document.querySelector("#ar-follow").textContent));
  ok(true, "Follow: the button says Following");
  await page.evaluate(() => { location.hash = "#/library"; });
  await page.waitForFunction(() => /Artists you follow/.test(document.querySelector("#view").textContent) && !!document.querySelector('#view a.card.round[href="#/artist/UCfakeartist0000000000001"]'));
  ok(true, "Library: the artists you follow");
  await page.evaluate(() => { location.hash = "#/"; });
  await page.waitForFunction(() => /New from artists you follow/.test(document.querySelector("#home-follow")?.textContent || "") && /New Single/.test(document.querySelector("#home-follow").textContent) && !/Old Single/.test(document.querySelector("#home-follow").textContent), null, { timeout: 15000 });
  ok(true, "Home: new music from the artists you follow (not old releases)");
  await page.reload();
  await page.evaluate(() => { location.hash = "#/artist/UCfakeartist0000000000001"; });
  await page.waitForFunction(() => document.querySelector("#ar-follow")?.getAttribute("aria-pressed") === "true");
  await page.click("#ar-follow");
  await page.waitForFunction(() => document.querySelector("#ar-follow").getAttribute("aria-pressed") === "false");
  ok(true, "remembered after a reload, and Following again stops it");

  // casting to a Chromecast: the sound moves there, the controls here follow it, and Next goes on
  await page.evaluate((tracks) => Player.load(tracks, 0), alb.tracks);
  await sleep(300);
  ok(!(await page.isHidden("#p-cast")), "the Cast button shows in the app");
  await page.click("#p-cast");
  await page.click('#menu .menu-item:has-text("Chromecast")');
  await page.waitForFunction(() => window.__fake.log.some((l) => l[0] === "castLoad"), null, { timeout: 10000 });
  const cl = await page.evaluate(() => window.__fake.log.find((l) => l[0] === "castLoad")[1]);
  ok(/\/api\/cast\/\d+\.[A-Za-z0-9_-]{11}\.\d{10}\.[A-Za-z0-9_-]{22}\/audio\.m4a$/.test(cl.url) && cl.autoplay === true && !!cl.title, "casting: the Chromecast gets a signed link, with the song's details (" + cl.url.slice(-40) + ")");
  ok((await page.evaluate(() => window.__fake.log)).some((l) => l[0] === "pause"), "and it stops on the phone");
  await page.evaluate(() => window.__castState("playing", 5, 200));
  await page.waitForFunction(() => document.querySelector("#p-cur").textContent === "0:05", null, { timeout: 5000 });
  ok(true, "the time bar follows the Chromecast");
  await page.click("#p-play");
  ok((await page.evaluate(() => window.__fake.log)).some((l) => l[0] === "castPause"), "pause goes to the Chromecast");
  await page.evaluate(() => window.__castState("paused", 5, 200));
  await page.evaluate(() => { const e = document.querySelector("#seek"); e.value = 500; e.dispatchEvent(new Event("change")); e.dispatchEvent(new Event("input")); });
  const loads = () => page.evaluate(() => window.__fake.log.filter((l) => l[0] === "castLoad").length);
  const n0 = await loads();
  await page.evaluate(() => window.__castState("idle", 200, 200, true));
  await page.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "castLoad").length > n, n0, { timeout: 10000 });
  const cl2 = await page.evaluate(() => window.__fake.log.filter((l) => l[0] === "castLoad").at(-1)[1]);
  ok(cl2.title !== cl.title && cl2.url !== cl.url, "when the song ends the next one goes to the Chromecast (" + cl2.title + ")");
  await page.click("#p-cast");
  await page.click('#menu .menu-item:has-text("Stop casting")');
  await page.waitForFunction(() => !document.querySelector("#p-cast").classList.contains("on"), null, { timeout: 5000 });
  ok((await page.evaluate(() => window.__fake.log)).some((l) => l[0] === "castEnd"), "Stop casting: back on the phone, paused");

  // Encore on a TV box: a code to sign in with, then the remote's arrows move around the page
  const tctx = await browser.newContext({ viewport: { width: 960, height: 540 } });
  await tctx.addInitScript(FAKE);
  await tctx.addInitScript(() => { window.EncoreAndroid.isTV = () => true; });
  const tv = await tctx.newPage();
  await tv.goto(BASE + "/");
  await tv.waitForSelector("#gate-code-n");
  await tv.waitForFunction(() => /^[A-Z0-9]{4}-[A-Z0-9]{4}$/.test(document.querySelector("#gate-code-n").textContent));
  ok(!(await tv.$("#gate-pk")) && await tv.evaluate(() => document.body.classList.contains("tvmode")), "TV box: the sign-in shows a code (no passkey button), the page is in TV mode");
  const code = await tv.textContent("#gate-code-n");
  const link = await fetch(`${BASE}/api/tv/link`, { method: "POST", headers: { "Content-Type": "application/json", Cookie: cookie.join("=") }, body: JSON.stringify({ code, confirm: true }) });
  ok(link.status === 200, "a phone enters the code (Account → Sign in a TV)");
  await tv.waitForSelector("#topbar:not([hidden])", { timeout: 15000 });
  ok(true, "the TV signs in by itself");
  await tv.waitForFunction(() => document.activeElement && document.activeElement.closest("#view") && document.querySelector("#view .card"), null, { timeout: 15000 });
  ok(true, "the focus lands on the page's first thing");
  if (process.env.TV_SHOTS) await tv.screenshot({ path: path.join(process.env.TV_SHOTS, "music-tv.png") });
  const who = () => tv.evaluate(() => document.activeElement.dataset.id || document.activeElement.getAttribute("href") || document.activeElement.id);
  const a0 = await who();
  await tv.keyboard.press("ArrowDown");
  const a1 = await who();
  ok(a1 && a1 !== a0, "Down moves to the next thing (" + a0 + " → " + a1 + ")");
  await tv.keyboard.press("ArrowUp");
  ok(await who() === a0, "Up comes back to it");
  for (let i = 0; i < 4 && !(await tv.evaluate(() => !!document.activeElement.closest("#topbar"))); i++) await tv.keyboard.press("ArrowUp");
  ok(await tv.evaluate(() => !!document.activeElement.closest("#topbar")), "Up goes on up to the top bar");
  // text boxes: passing over them doesn't bring up the keyboard; OK on one does
  await tv.focus("#top-q");
  ok(await tv.evaluate(() => document.activeElement.readOnly && !window.__fake.log.some((l) => l[0] === "showKeyboard")), "TV: on the search box, no keyboard yet (read-only)");
  await tv.keyboard.press("Enter");
  ok(await tv.evaluate(() => !document.activeElement.readOnly && document.activeElement.id === "top-q" && window.__fake.log.some((l) => l[0] === "showKeyboard")), "TV: OK on it, now it takes typing and the app brings up the keyboard");
  await tv.keyboard.press("ArrowDown");
  await tv.waitForFunction(() => document.querySelector("#top-q").readOnly, null, { timeout: 3000 });   // (just after the focus has gone: the keyboard opening isn't leaving)
  ok(true, "TV: moving off it, read-only again");
  for (let i = 0; i < 4 && !(await tv.evaluate(() => !!document.activeElement.closest(".trow, .card"))); i++) await tv.keyboard.press("ArrowDown");
  const playsBefore = await tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "setTrack").length);
  await tv.keyboard.press("Enter");
  await tv.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "setTrack").length > n, playsBefore, { timeout: 10000 });
  ok(true, "OK on a song plays it");
  // casting to a screen (as in Encore TV): the phone sends songs to the TV box and drives it from the remote page
  await page.evaluate((tracks) => Player.load(tracks, 0), alb.tracks);
  await sleep(300);
  await page.click("#p-cast");
  await page.waitForSelector('#menu .menu-item:has-text("TV ·")', { timeout: 10000 });
  ok(await page.isVisible('#menu .menu-item:has-text("Chromecast")'), "the Cast menu: this profile's open screens, and Chromecast in the app");
  await page.click('#menu .menu-item:has-text("TV ·")');
  await page.waitForFunction(() => location.hash.startsWith("#/remote/") || /Play .* there instead/.test(document.querySelector("#menu")?.textContent || ""), null, { timeout: 10000 });
  if (!(await page.evaluate(() => location.hash.startsWith("#/remote/")))) await page.click('#menu .menu-item:has-text("instead")');
  await page.waitForFunction(() => location.hash.startsWith("#/remote/"), null, { timeout: 10000 });
  await tv.waitForFunction((id) => window.__fake.log.some((l) => l[0] === "setTrack" && l[1] === id), alb.tracks[0].id, { timeout: 15000 });
  ok(true, "cast to a screen: the TV starts the song from the phone's queue");
  await page.waitForFunction(() => document.querySelector("#r-title")?.textContent === "First Song", null, { timeout: 15000 });
  ok(await page.evaluate(() => !document.querySelector("#player") || document.querySelector("#player").hidden), "the phone stops playing it itself, the remote page shows what the TV plays");
  await page.click("#r-play");
  await tv.waitForFunction(() => window.__fake.log.at(-1)?.[0] === "pause" || window.__fake.log.filter((l) => l[0] === "pause").length > 0, null, { timeout: 10000 });
  ok(true, "remote: pause goes to the TV");
  const tvSets = () => tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "setTrack").length);
  const t0 = await tvSets();
  await page.click("#r-next");
  await tv.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "setTrack").length > n || window.__fake.log.some((l) => l[0] === "play"), t0, { timeout: 10000 });
  ok(true, "remote: next goes to the TV");
  await page.click('#bottom-nav a[href="#/"], .side-nav a[href="#/"]').catch(() => {});
  await page.waitForSelector("#castbar:not([hidden])", { timeout: 10000 });
  ok(/Playing on TV/.test(await page.textContent("#cast-sub")), "the cast bar on every page: what's on and where");
  // the Android notification and lock screen show and drive the screen
  const cs = (await page.evaluate(() => window.__fake.log.filter((l) => l[0] === "castState" && l[1]))).at(-1)[1];
  ok(cs.screen === "TV" && cs.title && cs.artist.includes("Fake Band") && typeof cs.pos === "number" && "dur" in cs, `the app is told what the screen plays, for its notification: ${cs.title} on ${cs.screen}`);
  const tvPauses = () => tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "pause").length);
  const p0 = await tvPauses();
  await page.evaluate(() => window.__encoreNative(JSON.stringify({ type: "cast", cmd: "pause" })));
  await tv.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "pause").length > n, p0, { timeout: 10000 });
  ok(true, "the notification's pause button pauses the screen");
  // with the PIN lock on: the phone out of sight (the screen locked) while it controls a screen doesn't lock, so the
  // lock screen's Play still reaches the screen (controlling a screen counts as use)
  await page.evaluate(() => fetch("/api/lock/pin", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin: "1357" }) }));
  await page.evaluate(async () => { await PinLock.start(); Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
  await new Promise((r) => setTimeout(r, 600));
  ok((await page.evaluate(async () => (await (await fetch("/api/lock/state")).json()))).locked === false, "PIN lock: the phone controlling a screen doesn't lock when it goes out of sight");
  const r0 = await tv.evaluate(() => window.__fake.log.filter((l) => l[0] === "play" || l[0] === "resume").length);
  await page.evaluate(() => window.__encoreNative(JSON.stringify({ type: "cast", cmd: "resume" })));
  await tv.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "play" || l[0] === "resume").length > n, r0, { timeout: 10000 });
  ok(true, "the lock screen's play button, with the PIN lock on: the screen plays");
  await page.evaluate(() => { delete document.hidden; return fetch("/api/lock/pin/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ current: "1357" }) }); });
  const t1 = await tvSets();
  await page.evaluate(() => window.__encoreNative(JSON.stringify({ type: "cast", cmd: "next" })));
  await tv.waitForFunction((n) => window.__fake.log.filter((l) => l[0] === "setTrack").length > n || window.__fake.log.some((l) => l[0] === "play"), t1, { timeout: 10000 });
  ok(true, "and its next button moves the screen on");
  await page.click("#cast-stop");
  await page.waitForSelector("#castbar", { state: "hidden", timeout: 10000 });
  ok(true, "stop casting");
  ok((await page.evaluate(() => window.__fake.log.filter((l) => l[0] === "castState").at(-1)[1])) === null, "the notification goes back to the phone's own player when casting ends");
  await tv.close(); await tctx.close();

  // the app lock and passkeys, through the app
  await page.evaluate(() => { location.hash = "#/account"; });
  await page.waitForSelector("#acc-lock");
  ok(!(await page.isChecked("#acc-lock")), "Account: the app lock switch, off");
  await page.click("#acc-lock");
  await page.waitForFunction(() => document.querySelector("#acc-lock").checked && !document.querySelector("#acc-lock").disabled);
  ok((await page.evaluate(() => window.__fake.log)).some((l) => l[0] === "setAppLock" && l[1] === true), "App lock: the switch asks the app (which asks for your fingerprint first)");
  await page.click("#pk-add");
  await page.waitForFunction(() => /Cancelled/.test(document.querySelector("#toast").textContent));
  ok((await page.evaluate(() => window.__fake.log)).some((l) => l[0] === "passkeyCreate" && l[1] === "127.0.0.1"), "Passkeys in the app: the page asks Android's sheet, and shows its answer");
  const links = await (await fetch(`${BASE}/.well-known/assetlinks.json`)).json();
  ok(links.some((l) => l.target.package_name === "app.encore.android"), "an admin signing in tells the server the app's certificate (assetlinks.json)");

  // a whole album's heart: saved, in Library → Saved albums, and out again
  await page.evaluate(() => { location.hash = "#/album/MPREb_fakealbum1"; });
  await page.waitForSelector("#a-like");
  await page.click("#a-like");
  await page.waitForFunction(() => document.querySelector("#a-like").getAttribute("aria-pressed") === "true");
  await page.evaluate(() => { location.hash = "#/library"; });
  await page.waitForFunction(() => /Saved albums/.test(document.querySelector("#view").textContent) && !!document.querySelector('#view a.card[href="#/album/MPREb_fakealbum1"]'));
  ok(true, "album: its heart saves the whole album, listed in Library");
  await page.reload();
  await page.evaluate(() => { location.hash = "#/album/MPREb_fakealbum1"; });
  await page.waitForFunction(() => document.querySelector("#a-like")?.getAttribute("aria-pressed") === "true");
  await page.click("#a-like");
  await page.waitForFunction(() => document.querySelector("#a-like").getAttribute("aria-pressed") === "false");
  ok(true, "album: still saved after a reload, and its heart again takes it out");

  // a link another app hands over (the app loads #/open?u=...): a music link opens its page or plays the song
  const open = async (u) => { await page.evaluate((x) => { location.hash = "#/open?u=" + encodeURIComponent(x); }, u); };
  await open("https://music.youtube.com/browse/MPREb_fakealbum1");
  await page.waitForFunction(() => location.hash === "#/album/MPREb_fakealbum1");
  ok(true, "a music album link opens the album");
  await open("https://music.youtube.com/playlist?list=PLfakeyoutubeplaylist");
  await page.waitForFunction(() => location.hash === "#/playlist/PLfakeyoutubeplaylist");
  ok(true, "a music playlist link opens the playlist");
  await open("https://example.com/watch?v=aaaaaaaaaaa");
  await page.waitForFunction(() => location.hash === "#/" && /isn't a link/.test(document.querySelector("#toast")?.textContent || ""));
  ok(true, "another site's link is refused, with a message");
  await open("https://music.youtube.com/watch?v=bbbbbbbbbbb&si=share");
  await page.waitForFunction(() => Player.info().track?.id === "bbbbbbbbbbb", null, { timeout: 15000 });
  ok(true, "a music song link plays the song");

  // your own playlist: putting songs in order (the row's menu, or dragging the handle), redrawn in place
  const three = alb.tracks.slice(0, 3);
  const pl = await (await fetch(`${BASE}/api/playlists`, { method: "POST", headers: { Cookie: cookie.join("="), "Content-Type": "application/json", Origin: BASE }, body: JSON.stringify({ name: "Order", tracks: three }) })).json();
  await page.evaluate((id) => { location.hash = `#/mine/${id}`; }, pl.id);
  await page.waitForSelector("#mine-rows .trow");
  const rowTitles = () => page.$$eval("#mine-rows .t-title", (a) => a.map((x) => x.textContent));
  const serverTitles = async () => (await (await fetch(`${BASE}/api/playlists/${pl.id}`, { headers: { Cookie: cookie.join("=") } })).json()).tracks.map((t) => t.title);
  await page.click("#mine-rows .trow >> nth=0 >> [data-menu]");
  await page.click('#menu .menu-item:has-text("Move down")');
  await page.waitForFunction((t) => document.querySelector("#mine-rows .t-title").textContent === t, three[1].title);
  ok((await serverTitles()).join() === (await rowTitles()).join(), "playlist: Move down, kept on the server");
  const grip = await (await page.$("#mine-rows .trow >> nth=2 >> .grip")).boundingBox(), top = await (await page.$("#mine-rows .trow >> nth=0")).boundingBox();
  await page.mouse.move(grip.x + 5, grip.y + 5); await page.mouse.down(); await page.mouse.move(grip.x + 5, top.y + 6, { steps: 6 }); await page.mouse.up();
  await page.waitForFunction((t) => document.querySelector("#mine-rows .t-title").textContent === t, three[2].title);
  ok((await serverTitles()).join() === (await rowTitles()).join(), "playlist: dragged to the top by its handle, kept on the server");

  // Up next: Play next from a row's menu, remove (shuffle doesn't bring it back), clear
  await page.evaluate((t) => { Player.load(t, 0); Player.addToQueue([{ ...t[0], id: "ddddddddddd", title: "Extra" }]); }, three);
  const queueTitles = () => page.$$eval("#np-queue li .q-title", (a) => a.map((x) => x.textContent));
  await page.evaluate(() => document.querySelector('#np-queue li.up:last-child [data-qmenu]').click());
  await page.click('#menu .menu-item:has-text("Play next")');
  await page.waitForFunction(() => document.querySelectorAll("#np-queue li .q-title")[1]?.textContent === "Extra");
  ok(true, "Up next: Play next from a song's menu moves it up");
  await page.evaluate(() => document.querySelector('#np-queue li.up [data-rm]').click());
  await page.evaluate(() => { document.querySelector("#np-shuffle").click(); document.querySelector("#np-shuffle").click(); });
  ok(!(await queueTitles()).includes("Extra"), "a song taken out of Up next stays out when shuffle is turned on and off");
  ok(/^Queue\b/.test(await page.textContent("#np-queue-panel h3")) && /Clear queue/.test(await page.textContent("#np-q-clear")), "the queue is called Queue (not Up next)");
  await page.evaluate(() => document.querySelector("#np-q-clear").click());
  ok((await queueTitles()).length === 1, "Clear queue leaves only the song playing");

  // casting hands over the queue in the order it plays (not the order the songs were added in)
  await page.evaluate((t) => { Player.load(t, 0); Player.addToQueue([{ ...t[0], id: "ddddddddddd", title: "Extra" }]); Player.playNext([{ ...t[0], id: "eeeeeeeeeee", title: "Next one" }]); }, three);
  ok((await page.evaluate(() => Player.info().queue.map((x) => x.title)))[1] === "Next one", "the queue handed to a screen is in play order (Play next comes next)");

  // a song saved on this device by another profile too stays when this profile takes it off its list
  await page.evaluate((t) => Device.save([t]), alb.tracks[2]);
  await page.waitForFunction((id) => Device.has(id), alb.tracks[2].id, { timeout: 15000 });
  const savedUrl = await page.evaluate((id) => Device.url(id), alb.tracks[2].id);
  await page.evaluate((u) => localStorage.setItem("u999:device", JSON.stringify({ x: { url: u } })), savedUrl);
  await page.evaluate(() => { window.__fake.log.length = 0; });
  await page.evaluate((id) => Device.remove(id), alb.tracks[2].id);
  ok(!(await page.evaluate(() => window.__fake.log)).some((l) => l[0] === "uncache"), "another profile on this device saved it too: the file stays");
  await page.evaluate(() => localStorage.removeItem("u999:device"));

  // a new password: typed twice in a small form (no browser prompt), mismatches caught before sending
  await page.evaluate(() => { location.hash = "#/account"; });
  await page.waitForSelector("#acc-pw");
  await page.click("#acc-pw");
  await page.waitForSelector("dialog.pw-dialog[open]");
  await page.fill('.pw-dialog [name="current"]', "correct horse");
  await page.fill('.pw-dialog [name="next"]', "battery staple");
  await page.fill('.pw-dialog [name="again"]', "battery stapel");
  await page.click('.pw-dialog [value="ok"]');
  ok(/aren't the same/.test(await page.textContent(".pw-err")), "change password: the two new ones must match");
  await page.click('.pw-dialog [value="cancel"]');
  ok(!(await page.$("dialog.pw-dialog")), "and Cancel closes it without changing anything");

  await browser.close();
  console.log("\nALL NATIVE BRIDGE TESTS PASSED");
}

main().catch((e) => { console.error(e); process.exitCode = 1; }).finally(async () => { await browser?.close().catch(() => {}); procs.forEach((p) => p.kill()); });
