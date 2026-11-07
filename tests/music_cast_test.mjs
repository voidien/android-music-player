// Encore (music): casting to another screen, start-casting-first. Two browser windows on one server:
// one set as a screen, the other its remote (a Cast button in the top bar; what you play goes to the screen).
//   node tests/music_cast_test.mjs        (needs Playwright; starts its own server)
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require("playwright")); } catch { ({ chromium } = require(path.join(process.env.NODE_PATH || "/opt/node-tools/node_modules", "playwright"))); }

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const MEDIA = 9288, APP = 8288, BASE = `http://127.0.0.1:${APP}`;
const env = { ...process.env, DATA_DIR: mkdtempSync(path.join(tmpdir(), "encore-")), PORT: String(APP), BIND: "127.0.0.1",
  PROVIDER_MODULE: "fake_provider", TV_PORT: "0", MOCK_MEDIA: `http://127.0.0.1:${MEDIA}`, STREAM_HOSTS: "127.0.0.1",
  IMG_HOSTS: "googleusercontent.com,127.0.0.1", MIN_FREE_GB: "0", YTDLP_AUTO_UPDATE: "0", PUBLIC: "0", RATE_PER_SEC: "1000", RATE_BURST: "100000" };
for (const k of ["HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"]) delete env[k];
const procs = [spawn("python3", [path.join(ROOT, "tests/mock_media.py"), String(MEDIA)], { env, stdio: "inherit" }),
  spawn("python3", [path.join(ROOT, "server/app.py")], { env, stdio: "inherit" })];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ok = (cond, msg) => { if (!cond) throw new Error("FAILED: " + msg); console.log("✓ " + msg); };

let browser;
async function main() {
  for (let k = 0; k < 50; k++) { try { await fetch(`${BASE}/api/auth/state`); break; } catch { await sleep(200); } }
  const r = await fetch(`${BASE}/api/auth/setup`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "Dad", password: "correct horse" }) });
  const cookie = r.headers.get("set-cookie").split(";")[0].split("=");
  const get = async (p) => (await fetch(BASE + p, { headers: { Cookie: cookie.join("=") } })).json();
  const alb = await get("/api/album/MPREb_fakealbum1");
  const radio = await get("/api/radio?id=aaaaaaaaaaa");
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ["--autoplay-policy=no-user-gesture-required"] });
  const errs = [];

  // the screen: any device with "use this device as a screen" on
  const sctx = await browser.newContext();
  await sctx.addCookies([{ name: cookie[0], value: cookie[1], url: BASE }]);
  await sctx.addInitScript(() => { localStorage.setItem("screenOn", "true"); localStorage.setItem("screenName", JSON.stringify("Test TV")); localStorage.setItem("screenId", JSON.stringify("testscreen02")); });
  const tv = await sctx.newPage();
  tv.on("pageerror", (e) => errs.push("tv: " + e.message));
  await tv.goto(BASE);
  for (let k = 0; k < 50; k++) { if ((await get("/api/screens")).screens.some((s) => s.name === "Test TV")) break; await sleep(200); }
  ok((await get("/api/screens")).screens.some((s) => s.name === "Test TV"), "a device set as a screen shows up in the list");

  const pctx = await browser.newContext({ viewport: { width: 430, height: 900 } });
  await pctx.addCookies([{ name: cookie[0], value: cookie[1], url: BASE }]);
  const ph = await pctx.newPage();
  ph.on("pageerror", (e) => errs.push("phone: " + e.message));
  await ph.goto(BASE);
  await ph.waitForFunction(() => typeof state !== "undefined" && state.me);

  // start casting first (nothing is playing), then pick what to play
  ok(await ph.isVisible("#top-cast"), "the Cast button is in the top bar");
  await ph.click("#top-cast");
  await ph.waitForSelector("#menu:not([hidden]) .menu-item");
  await ph.click('#menu .menu-item:has-text("Test TV")');
  await ph.waitForSelector("#castbar:not([hidden])");
  ok((await ph.textContent("#cast-sub")).includes("Pick a song"), "the Cast button connects to a screen with nothing playing");
  await ph.evaluate((tracks) => Player.load(tracks, 0), alb.tracks);
  await tv.waitForFunction((t) => document.querySelector("#p-title")?.textContent === t, alb.tracks[0].title, { timeout: 15000 });
  ok(await ph.evaluate(() => document.querySelector("#player").hidden), "then what you play goes to the screen, not this phone");
  const before = await tv.evaluate(() => Player.info().queue.length);
  ok(before === alb.tracks.length, `with the whole list as its queue (${before})`);
  await ph.evaluate((t) => Player.addToQueue([t]), radio.tracks[1]);
  await tv.waitForFunction((n) => Player.info().queue.length === n + 1, before, { timeout: 8000 });
  ok(true, "Add to queue goes to the screen's queue");
  await ph.evaluate((t) => Player.playNext([t]), radio.tracks[2]);
  await tv.waitForFunction((n) => Player.info().queue.length === n + 2, before, { timeout: 8000 });
  ok(true, "and so does Play next");

  // the remote page: the cast icon is a small one (it was drawn at the page's full width)
  await ph.evaluate(() => { location.hash = "#/remote/testscreen02"; });
  await ph.waitForSelector(".remote p svg");
  const w = await ph.evaluate(() => document.querySelector(".remote p svg").getBoundingClientRect().width);
  ok(w > 0 && w <= 30, `the remote's cast icon is small (${Math.round(w)}px)`);
  await ph.waitForFunction((t) => document.querySelector("#r-title")?.textContent === t, alb.tracks[0].title, { timeout: 10000 });
  ok(true, "and it shows what the screen is playing");

  // Leave it playing: this phone lets go, and the song carries on on the screen (the audit's change 39: only Encore TV's
  // remote had it); then back in control of it, for Stop casting below
  await ph.click("#r-leave");
  await ph.waitForFunction(() => !Cast.screen && /keeps playing on Test TV/.test(document.querySelector("#toast").textContent), null, { timeout: 5000 });
  await sleep(1500);
  ok(await tv.evaluate((t) => !document.querySelector("#player").hidden && Player.info().track?.title === t, alb.tracks[0].title),
    "the remote's Leave it playing: this phone lets go, the song keeps playing on the screen");
  await ph.evaluate(async () => { const sc = (await api("/api/screens")).screens.find((x) => x.name === "Test TV"); await takeOver(sc); });
  await ph.waitForFunction((t) => Cast.screen && document.querySelector("#r-title")?.textContent === t, alb.tracks[0].title, { timeout: 10000 });
  await ph.click("#r-stop");
  await tv.waitForFunction(() => document.querySelector("#player").hidden, null, { timeout: 8000 });
  await ph.waitForFunction(() => !Cast.screen && document.querySelector("#castbar").hidden, null, { timeout: 5000 });   // (the bar is hidden on the remote page even while connected)
  ok(true, "Stop casting ends it on the screen and here");
  const tvNow = async () => (await get("/api/screens")).screens.find((x) => x.name === "Test TV")?.now?.track?.title || "";
  for (let k = 0; k < 20 && (await tvNow()); k++) await sleep(250);
  const stillSays = await tvNow();
  ok(!stillSays, `and the screen says it has nothing on (a paused one kept saying its song: "${stillSays}")`);
  // not casting any more: a song plays here again
  await ph.evaluate((tracks) => Player.load(tracks, 0), alb.tracks);
  await ph.waitForFunction(() => !document.querySelector("#player").hidden, null, { timeout: 5000 });
  ok(true, "and songs play on this phone again");
  {   // a phone: the Downloads count is on Library in the bottom bar (it was only in the top bar's links, hidden on a phone:
      // the audit's change 35)
    const n = await ph.evaluate(async () => {
      const real = window.api;
      window.api = (p, o) => (p === "/api/downloads" ? Promise.resolve({ jobs: [{ id: 98, state: "running" }, { id: 99, state: "queued" }] }) : real(p, o));
      try { await pollDownloads(); } finally { window.api = real; clearTimeout(pollTimer); }
      const b = document.querySelector(".bottom-nav .dl-badge"), r = b.getBoundingClientRect();
      return { text: b.textContent, shown: !b.hidden && r.width > 0 && r.height > 0, top: document.querySelector("#dl-badge").offsetWidth };
    });
    ok(n.shown && n.text === "2" && n.top === 0, "a phone: the Downloads count shows on Library in the bottom bar (the audit's change 35) " + JSON.stringify(n));
    await ph.evaluate(() => pollDownloads());
    await ph.waitForFunction(() => document.querySelector(".bottom-nav .dl-badge").hidden, null, { timeout: 5000 });
    ok(true, "and goes once they're done");
  }
  // ← on the volume slider turns the volume down a step; it no longer seeks the song as well, which also stopped the
  // slider moving (the audit's change 36)
  await ph.setViewportSize({ width: 1280, height: 900 });   // (the bar's volume slider: wide screens only)
  await ph.waitForFunction(() => document.querySelector("#vol").offsetWidth > 0 && Player.info().volume > 0, null, { timeout: 5000 });
  const vol0 = await ph.evaluate(() => Player.info().volume);
  await ph.focus("#vol");
  await ph.keyboard.press("ArrowLeft");
  await ph.waitForFunction((v) => Player.info().volume === v - 1, vol0, { timeout: 3000 }).catch(() => {});
  const vol1 = await ph.evaluate(() => Player.info().volume);
  ok(vol1 === vol0 - 1, `← on the volume slider: the volume a step down (${vol0} → ${vol1}), not a seek`);

  // Previous on a paused song more than 5 s in: back to its start and still paused, past the stall check's 15 s (it
  // started playing from where it was paused: the audit's change 13)
  await ph.evaluate(() => { Player.seek(8); Player.pause(); });
  await ph.waitForFunction(() => !Player.info().playing && Player.info().pos >= 7, null, { timeout: 5000 });
  await ph.evaluate(() => Player.prev());
  await ph.waitForTimeout(16500);
  const pv = await ph.evaluate(() => Player.info());
  ok(!pv.playing && pv.pos < 1, `Previous on a paused song: back to its start and still paused (${JSON.stringify({ playing: pv.playing, pos: pv.pos })})`);
  await ph.evaluate(() => Player.resume());

  // a call that only runs out of time says the server is slow and leaves the page online; one that can't connect is
  // still offline (a slow answer put up the offline banner and the cached lists: the audit's change 15)
  const slowSays = await ph.evaluate(async () => {
    const rf = window.fetch;
    window.fetch = (u, o) => (String(u).includes("/api/slow-test") ? new Promise((_, no) => o.signal.addEventListener("abort", () => no(new DOMException("aborted", "AbortError"))))
      : String(u).includes("/api/gone-test") ? Promise.reject(new TypeError("Failed to fetch")) : rf(u, o));
    const said = [];
    try { await api("/api/slow-test", { timeout: 300 }); } catch (e) { said.push(e.message); }
    await new Promise((r) => setTimeout(r, 800));   // (its /healthz answers)
    said.push(Net.ok(), !!document.querySelector("#offline"));
    try { await api("/api/gone-test"); } catch (e) { said.push(e.message); }
    said.push(Net.ok());
    window.fetch = rf;
    await Net.verify();
    said.push(Net.ok(), !!document.querySelector("#offline"));
    return said;
  });
  ok(/slow to answer/.test(slowSays[0]) && slowSays[1] === true && slowSays[2] === false && slowSays[3] === "Can't reach your server" && slowSays[4] === false
    && slowSays[5] === true && slowSays[6] === false, `a slow answer says so and stays online; no connection is offline (${JSON.stringify(slowSays)})`);

  // Clear history and a download's Cancel say so when the server refuses (they failed silently: the audit's change 26)
  // (a real song in the history: the service worker answers GET /api/history itself, out of page.route's sight; only the
  // DELETE, which it leaves alone, is refused here)
  await ph.evaluate((t) => api("/api/history", { method: "POST", body: { track: t } }), radio.tracks[0]);
  await ph.route("**/api/history", (r) => (r.request().method() === "DELETE"
    ? r.fulfill({ status: 500, contentType: "application/json", body: '{"error":"Test: no"}' })
    : r.fallback()));
  await ph.goto(BASE + "/#/history");
  await ph.click("#sl-more");
  ph.once("dialog", (d) => d.accept());
  await ph.click('#menu .menu-item:has-text("Clear history")');
  const clearSays = await ph.waitForFunction(() => /Couldn't clear your history/.test(document.querySelector("#toast").textContent) && document.querySelector("#toast").textContent, null, { timeout: 5000 })
    .then((h) => h.jsonValue()).catch(() => "");
  await ph.unroute("**/api/history");
  await ph.route("**/api/downloads/99", (r) => r.fulfill({ status: 403, contentType: "application/json", body: '{"error":"Test: not yours"}' }));
  const jobsRead = ph.waitForResponse((r) => r.url().endsWith("/api/downloads"));
  await ph.goto(BASE + "/#/downloads");
  await jobsRead;
  await ph.waitForSelector("#jobs", { state: "attached" });   // (empty, so not "visible", with no downloads)
  await ph.waitForTimeout(300);   // (the page draws the real list first; the pretend job goes over it)
  await ph.evaluate((t) => drawJobs([{ job: 99, state: "running", mine: true, track: t, fmt: "m4a", done_bytes: 1, total_bytes: 10 }]), radio.tracks[0]);
  await ph.click('[data-cancel="99"]');
  const cancelSays = await ph.waitForFunction(() => /Couldn't cancel it/.test(document.querySelector("#toast").textContent) && document.querySelector("#toast").textContent, null, { timeout: 5000 })
    .then((h) => h.jsonValue()).catch(() => "");
  await ph.unroute("**/api/downloads/99");
  ok(/Test: no/.test(clearSays) && /Test: not yours/.test(cancelSays), `Clear history and Cancel say when the server refuses ("${clearSays}", "${cancelSays}")`);

  // an empty Downloads names menu items that are there: a song's Download… → "Keep on your server", a list's "Download
  // all to server" (it named "Download to server", which isn't anywhere: the audit's change 32)
  await ph.route("**/api/server-library", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ tracks: [], size: 0, disk: { free: 1e9, total: 2e9 } }) }));
  await ph.goto(BASE + "/#/");
  await ph.goto(BASE + "/#/downloads");
  const noDl = await ph.waitForSelector("#view .tracks .empty", { timeout: 8000 }).then((e) => e.textContent()).catch(() => "");
  await ph.unroute("**/api/server-library");
  const named = [...noDl.matchAll(/“([^”]+)”/g)].map((m) => m[1]);
  const labels = await ph.evaluate(async (t) => {
    const seen = [];
    for (const open of [() => openDownloadMenu(t), () => openListMenu("Test", [t])]) {
      open(); seen.push(...[...document.querySelectorAll("#menu .menu-item")].map((b) => b.textContent));
      const back = new Promise((r) => addEventListener("popstate", r, { once: true }));
      Menu.close(); await back;   // (its history step gone before the next)
    }
    return seen;
  }, radio.tracks[0]);
  ok(named.length === 2 && named.every((n) => labels.some((l) => l.includes(n))), `an empty Downloads names menu items that are there (${JSON.stringify(named)})`);

  // Shuffle on an album carries on with radio at the end, as Play does (the audit's change 31)
  await ph.goto(BASE + "/#/album/MPREb_fakealbum1");
  await ph.waitForSelector("#a-shuffle");
  await ph.evaluate(() => { const L = Player.load; window.__lo = null; Player.load = (t, i, o) => { window.__lo = o || {}; return L(t, i, o); }; });
  await ph.click("#a-play");
  const playOpt = await ph.evaluate(() => window.__lo);
  await ph.click("#a-shuffle");
  const shufOpt = await ph.evaluate(() => window.__lo);
  ok(playOpt?.radio === true && shufOpt?.shuffle === true && shufOpt?.radio === true,
    `an album's Shuffle carries on with radio, as Play does (Play ${JSON.stringify(playOpt)}, Shuffle ${JSON.stringify(shufOpt)})`);

  // the player's cast button says what it opens in a browser: Play on a screen, not a Chromecast (the audit's change 30)
  const castSays = await ph.evaluate(() => [...document.querySelectorAll("#p-cast, #np-cast")].map((b) => [b.title || "", b.getAttribute("aria-label")]));
  ok(castSays.length === 2 && castSays.every(([t, a]) => a === "Play on a screen" && (t === "" || t === a)),
    `in a browser the cast button says "Play on a screen" (${JSON.stringify(castSays)})`);

  // Now Playing's "3 of 12" follows an edit of the queue (it was set only when a song started: the audit's change 29)
  const countNow = () => ph.evaluate(() => [document.querySelector("#np-count").textContent, Player.info().queue.length]);
  const [c0, n0] = await countNow();
  await ph.evaluate((t) => Player.addToQueue([t]), radio.tracks[3]);
  await ph.waitForFunction(() => document.querySelector("#np-count").textContent.endsWith(` of ${Player.info().queue.length}`), null, { timeout: 3000 }).catch(() => {});
  const [c1, n1] = await countNow();
  ok(n1 > n0 && c1.endsWith(` of ${n1}`), `Now Playing's count follows Add to queue ("${c0}" → "${c1}", ${n1} in the queue)`);   // (radio may add more meanwhile)

  // Library: YouTube's part failing to load once doesn't make the next visit say "Sign in to YouTube" (the audit's change 25)
  await ph.route("**/api/youtube/library", (r) => r.fulfill({ status: 500, contentType: "application/json", body: '{"error":"Test: YouTube is slow"}' }));
  let failedOnce = ph.waitForResponse("**/api/youtube/library");
  await ph.goto(BASE + "/#/library");
  await failedOnce;
  await ph.goto(BASE + "/#/");
  failedOnce = ph.waitForResponse("**/api/youtube/library");
  await ph.goto(BASE + "/#/library");
  await ph.waitForSelector("#new-pl");
  const saysSignIn = /Sign in to YouTube/.test(await ph.textContent("#view"));
  await failedOnce;
  await ph.unroute("**/api/youtube/library");
  ok(!saysSignIn, "Library: after YouTube's part failed to load, the next visit doesn't say \"Sign in to YouTube\"");

  // an album with no songs says so, and its Play does nothing (it was a blank page: the audit's change 34)
  await ph.evaluate((a) => {   // (the album, with nothing in it)
    window.__rf = window.fetch;
    window.fetch = (u, o) => (String(u).includes("/api/album/MPREb_emptyalbum")
      ? Promise.resolve(new Response(JSON.stringify({ ...a, id: "MPREb_emptyalbum", tracks: [], others: [] }), { headers: { "Content-Type": "application/json" } }))
      : window.__rf(u, o));
  }, alb);
  const queueBefore = await ph.evaluate(() => Player.info().queue.length);
  await ph.goto(BASE + "/#/album/MPREb_emptyalbum");
  await ph.waitForSelector("#a-play");
  const emptySays = await ph.textContent(".tracks .empty").catch(() => "");
  await ph.click("#a-play");
  const queueAfter = await ph.evaluate(() => Player.info().queue.length);
  await ph.evaluate(() => { window.fetch = window.__rf; });
  ok(/No songs from this album/.test(emptySays) && queueAfter === queueBefore, `an album with no songs says so, and Play leaves the queue alone ("${emptySays}", ${queueBefore} → ${queueAfter})`);

  // an artist's albums page with none says so (it was a heading over nothing: the same change 34)
  await ph.evaluate(() => {
    window.__rf = window.fetch;
    window.fetch = (u, o) => (String(u).includes("/api/artist/UC_emptyartist/albums")
      ? Promise.resolve(new Response(JSON.stringify({ items: [] }), { headers: { "Content-Type": "application/json" } }))
      : window.__rf(u, o));
  });
  await ph.goto(BASE + "/#/artist/UC_emptyartist/albums");
  const noAlbums = await ph.waitForSelector("#view .empty", { timeout: 8000 }).then((e) => e.textContent()).catch(() => "");
  await ph.evaluate(() => { window.fetch = window.__rf; });
  ok(/No albums from this artist here/.test(noAlbums), `an artist's albums page with none says so ("${noAlbums}")`);

  // music's queue on the server (the UI audit's Q2): another device opened takes up where the phone got to, paused
  const phoneId = await ph.evaluate(() => Screen.id());
  // (the test's songs can't be decoded, so the phone starts each one again and again with a pause between, and the
  // server holds "playing" only for a moment: what the phone sends is watched for it instead)
  const sends = [];
  const onSend = (r) => { if (r.method() === "POST" && new URL(r.url()).pathname === "/api/queue") sends.push(r.postDataJSON()); };
  ph.on("request", onSend);
  let sent = null;
  for (let k = 0; k < 60; k++) {   // (the queue goes up a second after it changes; radio may add to it meanwhile)
    const now = await ph.evaluate(() => { const i = Player.info(); return { id: i.track?.id, ids: i.queue.map((t) => t.id).join() }; });
    const q = await get("/api/queue");
    if (q.device === phoneId && q.queue?.[q.idx]?.id === now.id && q.queue.map((t) => t.id).join() === now.ids) {
      sent = q;
      if (sends.some((b) => b.playing === true && b.device === phoneId)) break;
    }
    await sleep(250);
  }
  ph.off("request", onSend);
  ok(sent && sends.some((b) => b.playing === true && b.device === phoneId),
    `what the phone plays goes up to the server: its whole queue and the song it's on, playing (${sent?.queue.length} songs, at ${sent?.idx}; ${sends.length} sends)`);
  const cctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await cctx.addCookies([{ name: cookie[0], value: cookie[1], url: BASE }]);
  const pc = await cctx.newPage();
  pc.on("pageerror", (e) => errs.push("computer: " + e.message));
  await pc.goto(BASE);
  await pc.waitForFunction(() => typeof Player !== "undefined" && Player.info().queue.length > 0, null, { timeout: 10000 });
  await sleep(600);   // (it would have started by now, if it were going to)
  const took = await pc.evaluate(() => { const i = Player.info(); return { id: i.track?.id, ids: i.queue.map((t) => t.id).join(), playing: i.playing, toast: document.querySelector("#toast").textContent }; });
  ok(took.id === sent.queue[sent.idx].id && took.ids.startsWith(sent.queue.map((t) => t.id).join()) && !took.playing && /^Carrying on from your other device: /.test(took.toast),
    `a computer opened next takes up the phone's queue at the same song, paused ("${took.toast}")`);
  await sleep(1500);
  ok((await get("/api/queue")).device === phoneId, "and, only having taken it up, sends nothing back (the phone's stays)");
  await cctx.close();

  // Continue here on the remote brings the screen's whole queue (it was that one song and radio)
  await ph.evaluate(() => { location.hash = "#/"; });
  await ph.click("#top-cast");
  await ph.waitForSelector("#menu:not([hidden]) .menu-item");
  await ph.click('#menu .menu-item:has-text("Test TV")');
  await tv.waitForFunction(() => !document.querySelector("#player").hidden && Player.info().queue.length > 1, null, { timeout: 15000 });
  for (let k = 0; k < 60 && (await get("/api/queue")).device !== "testscreen02"; k++) await sleep(250);   // (the screen's queue goes up)
  const onTv = await tv.evaluate(() => { const i = Player.info(); return { id: i.track?.id, ids: i.queue.map((t) => t.id).join(), n: i.queue.length }; });
  await ph.evaluate(() => { location.hash = "#/remote/testscreen02"; });
  await ph.waitForSelector("#r-here");
  await ph.waitForFunction((t) => document.querySelector("#r-title")?.textContent, null, { timeout: 10000 });
  await ph.click("#r-here");
  await tv.waitForFunction(() => document.querySelector("#player").hidden, null, { timeout: 8000 });
  await ph.waitForFunction((id) => Player.info().track?.id === id && !document.querySelector("#player").hidden, onTv.id, { timeout: 8000 });
  const here = await ph.evaluate(() => { const i = Player.info(); return { id: i.track?.id, ids: i.queue.map((t) => t.id).join(), n: i.queue.length }; });
  ok(here.id === onTv.id && here.ids.startsWith(onTv.ids) && onTv.n > 1, `Continue here brings the screen's whole queue, at the same song (${onTv.n} → ${here.n} songs)`);   // (radio may add after)

  // pairing (the owner's pick, 2026-11-07, as Encore TV's): the screen's Account → Pair a phone shows a code and its QR;
  // the phone's #/pair/<code> (what the QR opens) pairs and opens the screen's remote
  await tv.evaluate(() => { location.hash = "#/account"; });
  await tv.waitForSelector("#pair-panel #pair-show", { timeout: 10000 });
  await tv.click("#pair-show");
  await tv.waitForSelector("#menu:not([hidden]) #pair-code");
  await tv.waitForSelector("#menu #pair-qr svg", { timeout: 10000 }).catch(() => {});
  const shown = await tv.evaluate(() => ({ code: document.querySelector("#pair-code").textContent.replace(/\D/g, ""), qr: !!document.querySelector("#menu #pair-qr svg") }));
  await ph.evaluate((c) => { location.hash = `#/pair/${c}`; }, shown.code);
  const paired = await ph.waitForFunction(() => location.hash === "#/remote/testscreen02" && Cast.screen?.id === "testscreen02", null, { timeout: 10000 }).then(() => true).catch(() => false);
  ok(shown.code.length === 6 && shown.qr && paired, `pairing: the screen shows a code and its QR, and the phone's #/pair/<code> opens its remote (${JSON.stringify({ ...shown, paired })})`);
  await tv.keyboard.press("Escape");

  ok(errs.length === 0, "no page errors " + JSON.stringify(errs));
}
main().then(() => { console.log("\nALL MUSIC CAST TESTS PASSED"); }).catch((e) => { console.error(e); process.exitCode = 1; })
  .finally(async () => { await browser?.close().catch(() => {}); procs.forEach((p) => p.kill()); });
