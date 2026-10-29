# Planned (asked for, not built yet)

Things the owner asked for or agreed to, in the order they came up. Nothing here is built. Each says what it needs, so it can be
picked up later. (Ideas the code review found are in `feature-ideas.md`; Gizz Tapes Home has its own `docs/upcoming.md`.)

## To look into: the cast notification goes stale (asked 2026-10-25)

While casting to a screen from the Android app (Encore, and the same code in Encore TV):
1. Pause **on the TV itself** and the lock-screen notification doesn't change to "paused".
2. Press pause **on the lock screen**, then press play **on the TV**: the notification still says paused.

Not investigated yet. What's known, to start from:
- The notification follows a stand-in player (`CastRemote.kt`) that only knows what the **page** tells it (`Cast.tellApp()` in
  `web-shared/screens.js` → `EncoreAndroid.castState` / `EncoreTVAndroid.castState`). It changes when the page's `Cast.draw()` runs.
- The page learns what the screen does from the screen's event stream (`/api/screens/<id>/watch`), and the screen only reports its state
  every 5 s while a phone is driving it (`Screen.report`), and when the phone sends a command. A pause on the TV itself is reported at
  the next 5 s report, not at once.
- With the phone locked, Android throttles the **WebView** (timers and event streams), so the page may not receive the TV's reports at
  all: the likeliest cause of the stale notification. The same would explain case 2 (the TV's "playing" never reaches the page).
- Ideas: (a) the screen reports at once when its player pauses/plays (cheap, helps even with the page awake); (b) the service itself
  listens to the watch stream natively (OkHttp/HttpURLConnection + the session cookie, `Http.cookie`) and updates `CastRemote` without
  the page; (c) keep the page alive while casting (a foreground-service wake lock is already held by the media session, but the
  WebView's own throttling needs checking); (d) ask the screen's state when the app returns to the foreground or the notification is touched.
- To test: a real phone and TV (can't be checked from the sandbox). The page side can be tested with the fake bridge
  (`native_bridge_test.mjs`: a screen that pauses by itself, and the `castState` log).

## Shared code (done in 0.2.71; what was left apart, and why)

Stages 1-3 of the plan are done: `web-shared/` holds `theme.js`, `passkey.js`, `cast.js`, `screens.js` (casting to a screen), `links.js`
(YouTube links), `core.js` (`esc`, `enc`, `fmtBytes`, `fmtTime`, `store`, `Features`, `PageErrors`) and `account.js` (`AccountKit`: the code a
TV shows to sign in, "Sign in a TV", the app & updates panel, app lock, passkeys, the app certificate). Both pages call the kits with what
differs. Left in each page on purpose, because they really differ: `api` (the music page's offline cache headers), `toast` (Encore TV's action
button and full-screen host), `Gate` (different layouts and wording), `Menu`, `Net`, `svg`/`ICONS`.

**Stage 4 (an Android library module) was not built.** Compared line by line, only `Passkeys.kt` is the same code in both apps (and in Gizz
Tapes); `AppLock`, `Lan`, `Updater`, `Http`, `Chromecast`, `CastRemote` differ in behaviour (ports, site check, URLs, video queue and captions,
live streams), so a shared module would have needed an interface for every difference and could only be checked by CI. Instead `Passkeys.kt`
is one file kept identical in `android/` and `android-tv/` (CI: `python tools/sync_shared.py --check`) and copied into Gizz Tapes.

**Gizz Tapes gets synced copies.** `python3 tools/sync_shared.py --to ../gizz-tapes-home` copies `web-shared/passkey.js`, `web-shared/cast.js` and
`Passkeys.kt` (package line swapped) and writes Gizz's `shared/SYNCED.json` (file hashes + the Encore commit). Gizz's CI runs
`tools/check_synced.py`, which fails if a synced file was edited there instead of here. Edit in Encore, sync, commit in both repos.
`<html data-app="gizz">` keeps Gizz's site-lock setting under its own name (`gizz.siteLock`). Themes (`theme.js`), `screens.js` and the account
page stay Gizz's own: different palettes, a different library and sign-in.
