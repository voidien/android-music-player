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

## To look into: the ">" (next) button on the TV app's player controls (reported 2026-10-25)

On the TV the owner "cannot hit >" on the player controls to go to the next Up next video. Not investigated on a device yet.
What's known: the button is Media3's `exo_next`, rearranged by `ControlsStyle.kt` (big controls: play, previous, next, then ours).
The service's player answers `COMMAND_SEEK_TO_NEXT` and sends the page `command: next` (`PlaybackService.goNext`, only while
the page is open: `NativeEvents.pageOpen`); the page runs `Player.next()` (web-tv/app.js, `E.on("command")`), which works in
the web tests. Since 0.2.67 `next()` also skips videos already seen, and says "Everything suggested has been watched" when none
is left. Questions for the owner: is it that the remote's focus can't land on ">" (D-pad order in the top row), or it takes
focus and pressing OK does nothing, or the button is missing/greyed? Does the media key (next track) on the remote work?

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
