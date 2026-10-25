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

## Encore TV: "Up next" skips videos already watched (asked 2026-10-25)

In the watch page's **Up next** I keep seeing videos I've already watched. They shouldn't show up: Up next (the list and what plays
after the current video) should only go through videos not seen yet.

**Where it comes from.**
- `GET /api/tv/related/<id>` (`api_tv_related` in `server/tv.py`) fetches YouTube's related videos (cached an hour, per video) and already
  drops what the profile hid ("Not interested" / "Don't recommend": `store.hidden`). The same place can drop watched videos.
- On the page (`web-tv/app.js`, the `Player` section): `related` is the list, `played` (a Set) is this session's already-played ids,
  `Player.next` picks `related.find(v => !played.has(v.id) && !v.live)`, and `drawRelatedHere` draws the list.
- "Watched" is already known: `store.history(uid, app="tv")` (the server; what "For you" uses: `watched = {v["id"] for v in history}`),
  and where you stopped is in `Positions` (per profile, per device).

**Plan.**
1. Server: in `api_tv_related`, also drop videos in the profile's history (one cached set per request, like `hidden`). Nothing
   changes in the cache key: the filter runs after the cached fetch, per profile.
2. Page: make `Player.next`, the Up next list and autoplay treat anything in this device's `Positions` as seen too (the history
   may not have it yet), and the page's own `played` set as now.
3. Decide with the owner: what counts as "watched" (any history entry, or only watched past ~90%?); and what to show when everything
   related has been seen (an empty list with a short note, or fall back to the unwatched-first order with watched ones at the end).
4. A "Show watched too" switch (per device, Account → Player) if wanted, so nothing is hidden for good.
5. Tests: `tv_smoke_test.py` (related with a watched video in history is left out; another profile still sees it) and `tv_web_test.mjs`
   (Up next and autoplay skip it).

## Shared code between Encore and Encore TV: stages 3 and 4 (agreed 2026-10-25)

Stages 1 and 2 are done (see `encore-tv.md`: `web-shared/` holds `theme.js`, `passkey.js`, `cast.js` and `screens.js`, the one
implementation of casting to a screen). The rest of the plan:

**Stage 3: more of the page code, once.** About 400 long lines of `web/app.js` and `web-tv/app.js` are still identical, and more are
the same apart from names. Move them into `web-shared/` the same way `screens.js` was done (a factory the page calls with its own
pieces, no build step, strict CSP so no inline script):
- the **sign-in screen** (`Gate`, `TvCode`, the TV code and passkey buttons) and the **site lock**;
- the **Account panels**: passkeys, "Sign in a TV", the app lock row, "Use this device as a screen" and the app & updates panel (`Updates`);
- the small helpers both define: `store`, `api`, `Net`, `toast`, `Menu`, `esc`/`enc`, `fmtTime`, `svg`/`setIcon`;
- the shared CSS (`.castbar`, `.remote*`, the menu sheet, the gate) as one `web-shared/*.css`.
Each move is one release with the existing browser tests as the net (`tv_web_test`, `native_bridge_test`, `music_cast_test`, `passkey_test`).

**Stage 4: the Android apps.** `android/` (music) and `android-tv/` were forked, so they carry copies: `Passkeys.kt` (identical),
`AppLock.kt`, `Lan.kt`, `Updater.kt`, `CastRemote.kt`, `Chromecast.kt` and most of `Http.kt` differ by a few lines each. Plan: a Gradle
library module (`android-common/`, package `app.encore.common`) that both apps depend on, configured by a small interface where they
differ (the app's name, bridge name, server address, what a "now playing" item is). The player services, `Bridge`, `MainActivity` and
`PlayerLink` stay per app (songs and video really differ). Risks: it can only be checked by CI compiling both apps and by trying them on
real devices, and both APKs' signing and package names must stay as they are (phones update in place).
