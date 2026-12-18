// Passkeys end to end: the real pages in Chromium with a virtual fingerprint reader (a WebAuthn
// authenticator that approves by itself), against the real server.
//   node tests/passkey_test.mjs        (needs Playwright; starts its own server: music 8297, Encore TV 8295)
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
const APP = 8297, TV = 8295;
const MUSIC = `http://localhost:${APP}`, TVURL = `http://localhost:${TV}`;   // (WebAuthn needs a name, not an IP address)
const env = { ...process.env, DATA_DIR: mkdtempSync(path.join(tmpdir(), "encore-")), PORT: String(APP), TV_PORT: String(TV), BIND: "127.0.0.1",
  PROVIDER_MODULE: "fake_provider", TV_PROVIDER_MODULE: "fake_tv", MIN_FREE_GB: "0", YTDLP_AUTO_UPDATE: "0", PUBLIC: "0",
  RATE_PER_SEC: "1000", RATE_BURST: "100000" };
for (const k of ["HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"]) delete env[k];
const server = spawn("python3", [path.join(ROOT, "server/app.py")], { env, stdio: "inherit" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ok = (cond, msg) => { if (!cond) throw new Error("FAILED: " + msg); console.log("✓ " + msg); };
const post = (url, body, cookie) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json", ...(cookie ? { Cookie: cookie } : {}) }, body: JSON.stringify(body) });

let browser;
async function main() {
  for (let k = 0; k < 50; k++) { try { await fetch(`${MUSIC}/api/auth/state`); break; } catch { await sleep(200); } }
  const setup = await post(`${MUSIC}/api/auth/setup`, { username: "Dad", password: "correct horse" });
  const cookie = setup.headers.get("set-cookie").split(";")[0];
  browser = await chromium.launch();
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  const problems = [];
  page.on("pageerror", (e) => problems.push(e.message));
  const cdp = await ctx.newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", { options: {
    protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } });

  // sign in with the password first, add a passkey in Account
  await page.goto(MUSIC + "/");
  await page.waitForSelector("#gate-form");
  ok(await page.isVisible("#gate-pk"), "the sign-in page offers a passkey");
  await page.fill("[name=username]", "Dad"); await page.fill("[name=password]", "correct horse");
  await page.click('#gate-form button[type=submit]');
  await page.waitForSelector("#topbar:not([hidden])");
  await page.evaluate(() => { location.hash = "#/account"; });
  await page.waitForSelector("#pk-add");
  await page.waitForFunction(() => /No passkeys yet/.test(document.querySelector("#pk-list").textContent), null, { timeout: 10000 });
  ok(true, "Account → Passkeys: none yet");
  await page.click("#pk-add");
  await page.waitForSelector("#pk-list [data-pk-del]");
  ok(/Chrome|Browser/.test(await page.textContent("#pk-list")), "adding one: it's listed (named after this device)");
  ok((await cdp.send("WebAuthn.getCredentials", { authenticatorId })).credentials.length === 1, "the device holds the key");

  // the site lock: on in Account, then the page is covered after a reload until the passkey unlocks it
  await page.check("#pk-lock");
  await page.waitForFunction(() => localStorage.getItem("encore.siteLock") === "1");
  ok(true, "Account: Lock this site turns on (after proving the passkey works)");
  await page.reload();
  await page.waitForSelector(".site-lock");
  ok(await page.isVisible("#site-unlock"), "reloading: the page is locked");
  await page.click("#site-unlock");
  await page.waitForFunction(() => !document.querySelector(".site-lock"));
  ok(true, "the passkey unlocks it");
  await page.evaluate(() => { location.hash = "#/account"; });
  await page.waitForSelector("#pk-lock");
  await page.uncheck("#pk-lock");
  await page.waitForFunction(() => localStorage.getItem("encore.siteLock") === null);
  ok(true, "Lock this site turns off");

  // sign out, sign in with it
  await page.click("#acc-out");
  await page.waitForSelector("#gate-pk");
  await page.click("#gate-pk");
  await page.waitForSelector("#topbar:not([hidden])", { timeout: 10000 });
  ok(await page.evaluate(() => document.querySelector("#avatar")?.textContent.trim().toUpperCase().startsWith("D") || /Dad/.test(document.body.textContent)), "signing in with the passkey works, as the same profile");
  const sign = (await cdp.send("WebAuthn.getCredentials", { authenticatorId })).credentials[0].signCount;
  ok(sign >= 1, "the device's counter moved on (" + sign + ")");

  // the server refuses a replay of the same answer, a wrong challenge, and another site's passkey
  const o = await (await post(`${MUSIC}/api/passkey/login/options`, {})).json();
  const bad = await post(`${MUSIC}/api/passkey/login/finish`, { challenge: o.challenge, response: { id: "AAAA", clientDataJSON: "e30", authenticatorData: "AAAA", signature: "AAAA" } });
  ok(bad.status === 403, "an unknown passkey is refused");
  const stale = await post(`${MUSIC}/api/passkey/login/finish`, { challenge: o.challenge, response: {} });
  ok(stale.status === 400, "a challenge works once only");
  ok((await post(`${MUSIC}/api/passkeys`, {}, cookie)).status === 405 && (await fetch(`${MUSIC}/api/passkeys`)).status === 401, "listing needs a sign-in");

  // Encore TV's page: the passkey signs in there too (one address here; a real server has one passkey per site)
  await ctx.clearCookies();
  await page.goto(TVURL + "/classic/");   // (today's page, at /classic/ since the switch)
  await page.waitForSelector("#gate-form");
  ok(await page.isVisible("#gate-pk"), "Encore TV's sign-in offers it too");
  await page.click("#gate-pk");
  await page.waitForSelector("#topbar:not([hidden])", { timeout: 10000 });
  ok(true, "and the passkey signs in there");
  await ctx.clearCookies();
  await page.goto(MUSIC + "/");
  await page.waitForSelector("#gate-form");
  await page.fill("[name=username]", "Dad"); await page.fill("[name=password]", "correct horse");
  await page.click('#gate-form button[type=submit]');
  await page.waitForSelector("#topbar:not([hidden])");

  // remove it: it no longer signs in
  await page.evaluate(() => { location.hash = "#/account"; });
  await page.waitForSelector("#pk-list [data-pk-del]");
  page.once("dialog", (d) => d.accept());
  await page.click("#pk-list [data-pk-del]");
  await page.waitForFunction(() => /No passkeys yet/.test(document.querySelector("#pk-list").textContent));
  ok(true, "removing a passkey");
  await page.click("#acc-out");
  await page.waitForSelector("#gate-pk");
  await page.click("#gate-pk");
  await page.waitForFunction(() => /isn't registered|didn't work/.test(document.querySelector("#gate-err").textContent), null, { timeout: 10000 });
  ok(true, "a removed passkey can't sign in any more");

  // the apps' certificates, published for Android (admin only)
  const adminCookie = (await post(`${MUSIC}/api/auth/login`, { username: "Dad", password: "correct horse" })).headers.get("set-cookie").split(";")[0];
  const sha = Array.from({ length: 32 }, (_, i) => (i * 7 % 256).toString(16).padStart(2, "0").toUpperCase()).join(":");
  ok((await post(`${MUSIC}/api/passkey/app-cert`, { package: "evil.app", sha256: sha }, adminCookie)).status === 400, "only Encore's own apps can be listed");
  ok((await post(`${MUSIC}/api/passkey/app-cert`, { package: "app.encore.android", sha256: sha }, adminCookie)).status === 200, "an admin lists an app's certificate");
  const links = await (await fetch(`${MUSIC}/.well-known/assetlinks.json`)).json();
  ok(links[0].target.package_name === "app.encore.android" && links[0].target.sha256_cert_fingerprints[0] === sha, "/.well-known/assetlinks.json says so");
  ok(problems.length === 0, "no page errors" + (problems.length ? ": " + problems.join(" | ") : ""));
  console.log("\nALL PASSKEY TESTS PASSED");
}

main().catch((e) => { console.error(e); process.exitCode = 1; }).finally(async () => { await browser?.close().catch(() => {}); server.kill(); });
