# What Gizz Tapes Home could take back from Encore (2026-10-24)

Compared: Encore 0.2.59 (`voidien/android-music-player`, branch `ccr-fd6a625a-30q4u9`) against
Gizz Tapes Home 1.6.1 (`voidien/gizz-tapes-home`, commit `47d810f`, 2026-10-18).

**How this was done.** A shallow clone of Gizz (no history). Shared code was compared function by
function (`server/app.py`) and file by file (Android sources, `sw.js`, `theme.js`, `tools/`, Docker
files, CI), with the app names normalised so only real differences show. Nothing in Gizz was changed.
The Gizz security and public-mode tests pass here; its smoke test timed out in my sandbox (not looked
into). Android code in both projects has only ever been compiled, never run by me.

**The short version.** The two projects still share a skeleton (one Python server, a web page, an Android
WebView app with a native player). Gizz has not received Encore's fixes, its hardening, its CI, or any of
the bigger features. Gizz has one structural difference that decides a lot: it signs people in with HTTP
Basic auth (`AUTH_USER` / `AUTH_PASS`), where Encore has profiles, cookie sessions and a SQLite store.
Passkeys, the site lock, TV-code sign-in and per-profile anything all need that layer first.

Effort: S = under an hour, M = a few hours, L = a day or more. Everything below is a suggestion, in order.

---

## A. Small fixes in code both projects share (do these first)

| # | What | Why it matters in Gizz | Where in Encore | Effort |
|---|------|------------------------|-----------------|--------|
| A1 | **Connection-slot leak.** `BoundedServer.process_request` takes a slot and never gives it back if the thread can't start. | Out of threads under load, the server gradually stops accepting connections (64 slots). | `server/app.py` `BoundedServer.process_request` (try/except, `slots.release()`) | S |
| A2 | **Unread request bodies.** If a handler answers without reading the POST body, the next request on that keep-alive connection reads it as a request ("HTTP 501"). Encore closes the connection in that case. | Same bug exists in Gizz's `dispatch` (a 401/413/403 before `read_body`). | `Handler.dispatch` (`_body_read`, `finally`) | S |
| A3 | **Redirects stay on archive.org.** Gizz's `_proxy` and `http_get` follow redirects anywhere. | Defence in depth: a bad redirect can't make the server fetch from an arbitrary host. Archive's own download redirects go to `*.us.archive.org`, so allow `archive.org` and subdomains. | `allowed_host`, `_SameHostsRedirects`, `open_url` | S |
| A4 | **Installed-vs-running drift in auto-update.** Encore compares the version running in the container with the one in the source folder and installs when they differ, even with nothing new on GitHub. | Fixes "pulled by hand / install that didn't finish" leaving an old server running while the updater says "up to date". | `tools/auto-update.sh` (`STALE`) | S |

## B. Small fixes in the Android app (shared files)

| # | What | Why | Where in Encore | Effort |
|---|------|-----|-----------------|--------|
| B1 | **The page bridge only trusts the server's own origin.** Gizz's `@JavascriptInterface` methods answer to any page that ends up in the WebView. | A link or redirect to another site could drive the player or read state. Encore sets `pageTrusted` from the page's origin and checks it in every bridge call. | `MainActivity.kt` (`pageTrusted`, `doUpdateVisitedHistory`, `onPageStarted`) and `Bridge.kt` (`trusted()`, `ui`) | S |
| B2 | **Battery: the 2-second timer.** Gizz's `PlaybackService.tick()` re-posts itself forever, even paused or idle. Encore runs it only while playing. | Wakes the phone every 2 s for nothing. | `PlaybackService.kt` (`ticker`) | S |
| B3 | **Visualizer vs low-power audio: exact position.** Switching the low-power audio chip off/on makes the player resume seconds away from what you heard; Encore notes the spot and seeks back, and tells the person once why battery saving paused. | Gizz has the same VizTap/offload code without the fix. | `PlaybackService.setOffload`, `VizTap.kt`, `MainActivity.kt` toasts | S |
| B4 | **Retry if the player service doesn't start.** | Rare, but today Gizz silently never plays. | `PlayerLink.kt` (`attempts`) | S |
| B5 | **Safer, friendlier self-update.** Encore only downloads over `https://`, checks the APK is the same package, newer, and signed with the same key *before* handing it to Android, shows "What's new", can install straight from the page's Update button, and ignores builds with nothing new. Gizz downloads over plain `http://` (home LAN) with only Android's own checks. | Someone on the same Wi-Fi can't offer a swapped build; fewer pointless prompts. | `Updater.kt` (`secure`, `checkApk`, `whatsNew`, `direct`) + `tools/apk_changes.py` (feeds `version.json` "changes") | M |

## C. Build, tests and release

| # | What | Why | Effort |
|---|------|-----|--------|
| C1 | **Run the tests on push.** Gizz has four good test files and a shell test, but its only workflow builds the APK. Nothing runs them. Encore's `checks.yml` has a `plan` job (only what a push changed, and nothing for a commit already green), a server job, an Android compile and lint, and a stale-installer check. | Catches regressions before they reach the server. Gizz's tests run with `python3 tests/*.py`. | M |
| C2 | **Installer freshness.** `dist/install_*.py` is built from the sources; Encore fails the check if it's stale, so a deploy can't ship old files. | Gizz has the builder (`tools/build_installer.py`) but nothing enforces it. | S |
| C3 | **Signing key out of the repo.** `android/app/gizz-release.jks` is committed with the default password `gizz-sideload` in `build.gradle.kts` (Encore's music app does the same; Encore TV already uses repository secrets via `tools/make_tv_key.sh`). | Anyone with read access to the repo can sign "updates". Moving to secrets must keep the *same* key or phones can't update. | M |
| C4 | **Optional own-server runner** (`tools/runner`, `tools/install-runner.sh`, `ENCORE_RUNNER`) so builds don't use GitHub minutes. Only worth it if minutes run out. | | M |
| C5 | **Build notes** shown as "What's new" in the app and the page. | Pairs with B5. | S |

## D. Features that port with little change

| # | Feature | What it needs in Gizz | Effort |
|---|---------|-----------------------|--------|
| D1 | **App lock** (fingerprint / face / screen lock when the Android app opens or returns after 30 s; playback keeps going). | `AppLock.kt` as is, a `Prefs.appLock` flag, three bridge methods, `USE_BIOMETRIC`, a switch on the Library/Settings page. Works with Basic auth. | S–M |
| D2 | **Appearance:** Gizz already has the theme engine (it is the same file). Nothing to port. | | |
| D3 | **Long-press context menu** (`Menu` component: play next, add to queue, details) for shows and tracks. | Web only. | M |
| D4 | **Admin error visibility** (Encore's recorded problems and Server stats page). | A small `record_error` list and one admin page; useful once `PUBLIC=true` exposes it. | M |

## E. Bigger pieces (a design choice first)

**E1. Sign-in that isn't Basic auth.** Replace the browser's Basic-auth prompt with a sign-in page and a cookie
session. Smallest useful version: one owner account (or the existing `AUTH_USER`/`AUTH_PASS` as the login), a
session table, the same lockout. That unlocks:
- **Passkeys** (`server/webauthn.py`, `web/passkey.js`, `Passkeys.kt`) — pure Python, no extra packages; needs a place to store credentials and the assetlinks route for the Android app.
- **Site lock** (`SiteLock` in `passkey.js`) for browsers.
- **TV-code sign-in** for TV boxes.
Full profiles (Encore's `store.py`) are a much larger step and Gizz's library is server-wide, so probably not worth it.

**E2. TV boxes.** Leanback launcher entry and banner, the TV setup screen with on-screen keyboard and home-network
discovery (`Lan.kt`), and the web page's remote navigation (`TvBox`, spatial arrow-key movement). Without E1 the TV
box signs in with Basic auth through the WebView, which already works.

**E3. Casting.** Gizz plays audio files from the server or archive.org, which is the easy case. Encore's signed cast
link (`/api/cast/<user>.<id>.<exp>.<sig>/…`, CORS and cross-origin headers only on cast responses, `end_headers`) and
`Chromecast.kt` + `cast.js` would port almost directly; "phone to another screen" needs the screens registry and an
`AudioOut` wrapper around the audio element. Not tested on a real Chromecast in Encore either.

## F. Not worth porting
YouTube-specific code (`yt.py`, `ytv.py`, SponsorBlock, comments, follows, saved albums, lyrics), all of Encore TV,
profiles and their per-profile settings, yt-dlp auto-update in the entrypoint/Docker image.

## G. Things Gizz has that Encore should look at (the other direction)
- **Lock-screen / notification artwork behind a login.** Gizz gives the media notification an authenticated bitmap
  loader (`CacheBitmapLoader` + `DataSourceBitmapLoader` using `Http.dataSourceFactory()`). Encore moved to cookie
  sessions and sets `setArtworkUri` to an `/api/img` address that needs the cookie, but has no such loader, so the
  notification and lock-screen picture may be missing. Worth checking on a phone.
- `tests/test_auto_update.sh` (a test for the update script) and `tests/public_test.py` (listen-only visitor mode).
- Webamp mode and the "find shows by song" index are Gizz-specific.

## Suggested order
1. A1–A4, B1–B4 in one pass (a day at most), with C1/C2 so they're checked.
2. B5 + C5 (safer updates and "What's new"), then C3 (signing key).
3. D1 (app lock) — quick and visible.
4. Decide on E1 (a real sign-in). If yes, then passkeys and the site lock follow cheaply; E2/E3 after that if wanted.

## Cautions when porting
- Names differ: bridge `window.GizzAndroid` vs `EncoreAndroid`, header `X-GT-Prefer-Cache`, cache names `gt-*`,
  prefs file `gizz`, package `app.gizztapes.android`. Copy the logic, not the names.
- Android Auto and offline caching (`OfflineCache`, `Tracks`, `Library`) are shared ancestry but have diverged;
  don't overwrite Gizz's versions wholesale (they handle archive.org shows, not songs).
- Passkeys on Android need the app's certificate listed in `/.well-known/assetlinks.json` and Android caches it.
- Changing the signing key is not reversible for installed apps.
