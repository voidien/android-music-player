# Encore: toolchain and working notes for AI agents

Read this before changing anything. Facts below were checked on 2026-10-22 (Encore 0.2.59).

## Working with the owner

- **Ask clarifying questions before building.** Before writing code for a request, check the
  details that change the result (when a message shows, how often, what gets released and
  when), and offer a recommended answer for each. Don't guess and rebuild.
- Merging into main (+ `android-app`) once CI passes is fine unless the owner says to wait.

## What the project is

A self-hosted YouTube Music player, and **Encore TV**, a YouTube video client, on one server:

| Part | Where | Stack |
|---|---|---|
| Server (both apps) | `server/` | Python 3.12, stdlib HTTP server (`app.py`), SQLite (`store.py`), YouTube Music via `yt.py` |
| Encore TV server parts | `server/tv.py`, `ytv.py`, `dash.py` | `/api/tv/*` and Encore TV's page; YouTube video via `ytv.py` (yt-dlp); DASH manifests |
| Files both pages use | `web-shared/`: `theme.js`, `passkey.js`, `cast.js` (the Chromecast bridge) `screens.js` (**casting to a screen: the one implementation for songs and videos**), `core.js` (small helpers) and `account.js` (sign-in code, app & updates, app lock, passkeys) and `links.js` (what a YouTube link points at: the apps open links other apps hand over), served at `/shared/` on both sites by `serve_shared` | One copy: edit it once. `docs/planned.md` lists what's still duplicated and the plan |
| Web app (also the Android UI) | `web/` | Plain JS, no build step, no framework. `sw.js` is a service worker |
| Encore TV web page | `web-tv/` (served at `/` on Encore TV's own address: port 8082, Tailscale name `encore-tv`) | Plain JS like `web/`; shaka-player vendored in `web-tv/vendor/` |
| Android app | `android/` | Kotlin. A WebView showing the server's page, plus a native Media3 player service |
| Encore TV Android app | `android-tv/` (`app.encore.tv`) | Forked from `android/`: phones, tablets and TV boxes; native video view |
| The player underneath both apps | `android-shared/player/` (`app.encore.player`), tests in `android-shared/player-test/` | Compiled into both apps (each `app/build.gradle.kts` adds the folder): the ExoPlayer and its session parts (`PlayerParts`), next/previous via the page (`PagePlayer`), the stand-in while casting (`CastRemote`). No app classes or `R` in it: what differs is handed in. Its tests run with Encore TV's `testDebugUnitTest` |

Encore TV shares profiles, sessions, caches, limits, the stream relay and the download queue with
the music app, and keeps its own lists (`tv_*` tables, `store.py` functions with `app="tv"`).
Design notes, decisions and TODOs: `docs/encore-tv.md`.

The Android app is a shell: the screens are the server's web page, loaded from the server.
`Bridge.kt` exposes `window.EncoreAndroid` to the page; the page decides what plays and
`PlaybackService` plays it. So most UI changes are web changes, with no APK needed.

## Toolchain

### Server
- Python 3.12 in Docker (`python:3.12-slim`); 3.13 also works locally.
- Runtime packages, pinned in `Dockerfile`: `ytmusicapi==1.12.3`, `yt-dlp[default]==2026.8.19`, `deno==2.9.7`.
  Also `ffmpeg` (apt). Everything else is the standard library: no web framework, no ORM.
- At start and daily, the server installs the newest yt-dlp / yt-dlp-ejs / ytmusicapi into
  `/data/.pylib` (`entrypoint.sh`, `update_ytdlp()` in `app.py`). That's deliberate: YouTube
  changes often.
- Deployment: `docker-compose.yml` runs `tailscale/tailscale` (userspace, serve/Funnel config in
  `tailscale/`) plus `encore`, which shares its network, plus `tailscale-tv`: a second Tailscale device
  (name `encore-tv`, `serve-tv*.json`, state in `tailscale/state-tv/`) in the same network, proxying to
  Encore's second listener on 127.0.0.1:8082 (`TV_PORT`, `app.TVSiteHandler`). Same process, same data. The container is read-only, cap-dropped
  and runs as uid 10001.

### Web
- No tooling at all. Edit `web/*.js|css|html` directly. `node --check web/app.js` is a quick syntax check.
- CSP is strict (`script-src 'self'`, no inline script, no eval). Don't add inline handlers or `eval`.
- All HTML is built with template strings: always wrap data in `esc()` (and `enc()` for URL parts).

### Encore TV's new look (`web-tv/next`, served at `/next/`)
- Built, not edited here: it's AIOStreams' web app (React, TypeScript, AGPL-3.0) with Encore's changes, kept in its
  own repo beside this one (`../encore-web`, branch `encore`; `ENCORE_WEB` to say elsewhere). Change it there,
  commit there, then `sh tools/build_next.sh --source` here (git alone): Encore's changes as a diff in
  `web-tv/next-source/` (the source download; its `BUILD` names the fork commit and AIOStreams' release). Commit that.
  **GitHub builds it** (the owner's n5, 2026-12-13: this PC runs only git): Checks runs `tools/next_from_source.sh`
  (AIOStreams' release + the diff → `web-tv/next/`) before the checks, and `tools/release.sh gh` releases that same
  build from the green run's `web-tv-next` download. `sh tools/build_next.sh` (no flag) still builds here, when asked;
  `--check` says whether `web-tv/next-source` matches the fork's commit.
- Needs Node 24 and pnpm 11 through corepack (`NODE24`, default `~/.local/share/encore-node24`; the system Node can
  stay older). It installs with `--ignore-scripts`.
- Encore's build: `rsbuild build --env-mode encore` (`__ENCORE__` in their code). Its requests go to
  `src/lib/encore/router.ts`, which answers their Jellyfin-shaped paths from Encore's `/api/...`; the plan and what
  each step adds: docs/ui-overhaul-research.md section 8. Their new wording goes in `src/locales/en-GB.po` only
  (`pnpm exec lingui extract --locale en-GB`), or it shows as a code.

### Android
- AGP 8.7.3, Kotlin 2.0.21, Gradle 8.10.2 (wrapper), JDK 17.
- compileSdk/targetSdk 35, minSdk 26.
- Libraries: media3 1.5.1 (exoplayer, session, datasource, database), core-ktx 1.15.0,
  webkit 1.12.1, guava 33.3.1-android.
- Release signing: the key is outside the repo, `ENCORE_KEYSTORE`/`ENCORE_KEYSTORE_PASSWORD` (tools/publish_apk.sh
  finds it in ~/.config/encore/). The old key was committed until 2026-12-12 and is public with the repo since: phones
  still have it (`encore-release-old.jks`, used until they move); the new key (`encore-release.jks`) needs one manual
  reinstall on every phone (the owner: within a week or so of 2026-12-12). Every build must keep one key, or phones
  can't install updates over the old app; the updater (`Updater.kt`) also refuses APKs signed with another key.
- `versionCode` = `ENCORE_BUILD` (set by `tools/publish_apk.sh`: one above the build published last), else the CI run number. Plain local builds are versionCode 1.

## Web addresses the apps open

`android-tv/app/app-links.txt` and `android/app/app-links.txt`: the host names of the owner's Encore TV and Encore sites (one per line,
two at most). Gradle puts them in the manifest as verified app links, so Share's "Encore TV link" opens in the app. A new site name
(or tailnet) needs the file edited and a new APK. They are host names, not secrets.

## Version numbers (must stay in sync)

`APP_VERSION` appears in five places: `server/app.py`, `web/app.js`, `web/sw.js`, `web-tv/app.js`,
`web-tv/sw.js`. Bump all of them whenever `server/`, `web/` or `web-tv/` change (the service workers
serve the old pages until the version changes), then regenerate the installer:

```sh
sed -i 's/"0\.2\.30"/"0.2.31"/' server/app.py web/app.js web/sw.js web-tv/app.js web-tv/sw.js
python3 tools/server_changes.py --next MSG   # the server's What's new: this version's notes, from the commit message file
python3 tools/build_installer.py        # rewrites dist/install_encore.py; commit it too
```

`server/changes.json` is the server's own What's new (shown once after it updates, and under Account → App &
updates): each version's title and "- " lines from its release commit. Write the commit message to a file first, run
`tools/server_changes.py --next <file>`, then commit with that same file. `build_installer.py` refuses a
`changes.json` that doesn't start with the version being released.

`dist/install_encore.py` embeds server/, web/, web-tv/ and tests/. If it's stale, servers install old code.

## Tests

All server tests use `tests/fake_provider.py` (a fake YouTube) and `tests/mock_media.py` (a fake
googlevideo host). No network is needed.

**On a new PC or a fresh clone:** `tools/setup-checks.sh` installs what the checks need (a venv with the pinned
Python packages, Playwright 1.65.2 and its Chromium, under `~/.local/share/encore-*`); `tools/ci-full.sh` runs it by
itself first. It needs python3, node/npm and ffmpeg from the system.

```sh
pip install "ytmusicapi==1.12.3" "yt-dlp==2026.8.19" pytest pyflakes
python3 -m pyflakes server/ tests/                 # lint (CI fails on any warning)
python3 -m pytest -q tests/test_normalize.py       # yt.py normalizers (unit)
python3 -m pytest -q tests/test_store.py           # store.py: schema migrations up and down (unit)
python3 tests/smoke_test.py                        # end-to-end: everything a listener does
python3 tests/security_test.py                     # lockouts, setup code, connection cap
python3 tests/audit_test.py                        # authz/IDOR, input limits, races, CSRF, traversal
python3 tests/audit_extra_test.py                  # thread/stream limits, caches shared between profiles (both sites)
python3 tools/sync_shared.py --check               # Passkeys.kt is identical in android/ and android-tv/ (it is also synced to Gizz Tapes)
node tests/links_test.mjs                          # the YouTube link reader (web-shared/links.js), no browser
node tests/native_bridge_test.mjs                  # web app in Chromium with a fake Android bridge
python3 -m pytest -q tests/test_tv.py              # Encore TV: ytv.py + dash.py on fixtures (unit)
python3 tests/tv_smoke_test.py                     # Encore TV end to end (fake_tv.py provider)
python3 -m pytest -q tests/test_addons.py          # Encore TV movies and shows: addons.py shapes and address checks (unit)
python3 tests/tv_addons_test.py                    # Encore TV movies and shows end to end (a fake Stremio addon, TMDB and Trakt on mock_media.py)
python3 -m pytest -q tests/test_iptv.py            # Encore TV Live TV: M3U, XMLTV guides, Xtream addresses (unit)
python3 tests/livetv_test.py                       # Encore TV Live TV end to end (a fake IPTV service on mock_media.py; ffmpeg tuners)
python3 -m pytest -q tests/test_anime.py           # Encore TV Anime tab: list rules, id mapping, AniList shapes, sub/dub (unit)
python3 -m pytest -q tests/test_settings.py        # Server settings (Profiles & server): checks, copied once from .env, secrets hidden (unit)
python3 -m pytest -q tests/test_push.py            # Push to phones: only our ntfy's addresses, bare nudges, Get it ready's nudges (unit)
python3 -m pytest -q tests/test_bandwidth.py       # Bandwidth: paths (home, Tailscale, Funnel), stream speeds, sessions (unit)
python3 tests/tv_anime_test.py                     # Encore TV Anime tab end to end (a fake AniList, sign-in, id file and Kitsu on mock_media.py)
node tests/tv_web_test.mjs                         # Encore TV page in Chromium (needs ffmpeg for test clips)
python3 -m pytest -q tests/test_webauthn.py         # passkey signatures against the `cryptography` package (unit)
node tests/passkey_test.mjs                        # passkeys in Chromium with a virtual authenticator
bash tests/failover_test.sh                        # the backup server (tools/failover) on two pretend machines
```

- The tests use Playwright **1.65.2** (2026-12-10; was 1.56.1, whose browser install hangs unpacking Chromium under
  Node 26). The bridge test needs 1.56 or newer (CI installs it; the cloud sandbox has it at
  `/opt/node-tools/node_modules`, found automatically). Older Playwright (1.49) fails because its
  `waitForFunction` uses eval, which the page's CSP blocks.
- Fixed ports: smoke 8299/9299, bridge 8298/9298, audit 8399/8400/9399, security 8593-8599/9599,
  TV smoke 8297/8295/9297, TV movies and shows 8378/8377/9378, audit extra 8391/8392/9391-9393 (9393 on 127.0.0.2), TV web 8296/8294/9296 (music site / Encore TV site / media).
- Playwright's Chromium has no H.264/AAC, so `tv_web_test.mjs` makes AV1 + Opus clips with ffmpeg
  (`FAKE_TV_CODECS=av1`); real browsers get H.264 + AAC from the server.
- `tests/fixtures/tv/` are hand-built in yt-dlp's shapes; `python3 tools/record_tv_fixtures.py` (on a
  machine that can reach YouTube) replaces them with real answers.
  Don't run two copies of the same test at once.
- `audit_test.py` can mark a check `known=True` (printed `KNOWN ✗`, doesn't fail the run) for
  issues found but not yet fixed. Flip it to a normal check when you fix one.
- When adding a server feature, add it to `smoke_test.py`. Add abuse cases to `audit_test.py`.

## CI (GitHub Actions)

**GitHub was suspended on 2026-11-03.** None of the workflows below run now. Their Forgejo replacement is
`.forgejo/workflows/checks.yml` (checks for what a push changed, then publishing each changed app from main when
green, via `tools/publish_apk.sh`), on the runner labelled `pc` in Encore's CI image (`.forgejo/ci/`). The code lives on the owner's
Forgejo (`origin` = `git@forge.van-buri.ts.net:voidien/android-music-player.git`, reachable over Tailscale only,
so a cloud session can't reach it). Until a Forgejo runner exists, the gate is the full local check list
(`docs/handover.md`, "Local checks before a push"), run on the owner's PC. Servers' `auto-update.sh` still fetches
from GitHub until each server's `origin` is switched to Forgejo, and no APK publishes until a runner or a manual
upload replaces `android.yml` / `android-tv.yml`.

**Local `tv_web_test.mjs` and fonts:** on a desktop with Noto Sans as the default, "no focus ring is cut off"
fails on #/movies, even on untouched code. Run it with a fontconfig file that aliases sans-serif to DejaVu Sans
(as CI's Ubuntu has): `FONTCONFIG_FILE=<that file> node tests/tv_web_test.mjs`.

| Workflow | Runs on | Does |
|---|---|---|
| `.github/workflows/checks.yml` | every push, **only the parts it changed** (a `plan` job diffs against the branch's last green commit; nothing at all for a commit already green, i.e. a deploy) | pyflakes + all tests above; on non-publishing branches also `assembleRelease` + `lintRelease` (lint report uploaded as an artifact, **not** published) |
| `.github/workflows/android.yml` | push to `ccr-24ed2358-dv4y3a` (default/main) or `android-app`, when `android/**` or the workflow change (not `web/**`: the app loads its pages from the server) | builds the release APK and **publishes it to phones**: force-pushes it to the `android-apk` branch and the `android-latest` release |
| `.github/workflows/android-tv.yml` | same branches, when `android-tv/**` or the workflow change | the Encore TV APK, signed with the `ENCORE_TV_KEYSTORE_B64` / `ENCORE_TV_KEYSTORE_PASSWORD` secrets (`tools/make_tv_key.sh`); publishes to `android-tv-apk` and `android-tv-latest`. Fails without the secrets |

**Where jobs run:** GitHub's machines (whose free minutes are limited: 2,000 a month), or the owner's
own server when the repository variable `ENCORE_RUNNER` is `self-hosted` (every job's `runs-on`
reads it). `tools/install-runner.sh` sets that server up: a Docker container (`tools/runner/`:
Ubuntu 24.04, Android SDK 35, Java 17, Python, Node, Chromium's libraries, ffmpeg, gh, GitHub's runner)
(On the machine that also runs Encore it is held back so builds don't stall videos: at most
`RUNNER_CPUS` cores (2), the lowest CPU and disk priority, `RUNNER_MEM` (4g) with no swap, Gradle
at 2 workers and 2 GB. Better still: install it on another machine.)
with a low CPU share. Delete the variable to go back to GitHub's machines (e.g. the server's off).
A runner for another repository (Gizz Tapes Home) on the same machine: `sudo env RUNNER_PROJECT=gizz RUNNER_REPO=https://github.com/voidien/gizz-tapes-home sh tools/install-runner.sh <code>`
(own container `gizz-runner`, volumes and `.env.gizz`; the image layers are shared); its repository variable is `GIZZ_RUNNER`.
Minutes matter: push changes in batches when you can, and run the tests locally first.

Both app workflows write `version.json` with `tools/apk_changes.py`: the first lines of the commits between
published builds that touch the app's own code (`android/`, or `android-tv/`, and `android-shared/` for both; page changes reach the apps
from the server, no app update needed), kept for 30 builds. A build with nothing of the app's own isn't
published (exit 3), and the pages and apps don't offer newer builds that list nothing new. The app shows them under "What's new" before updating, and so does Account → "App & updates" in both web
pages (`Updates` in web-shared/account.js, fed by `GET /api/updates?app=music|tv`, which adds the
server's update service for admins; a dot on the avatar when something is ready). **So write those commit subjects for the
person installing the update** (what changed for them, not how), and keep test-only or internal changes in
commits that don't touch those paths when you can. A leading "Encore 0.2.x:" / "Encore TV 0.2.x:" is dropped.

Pushing to main is a deploy. Servers with auto-update (`tools/auto-update.sh`, hourly via
systemd) pull main and restart, and phones get offered the new APK. So:
1. Work on a feature branch.
2. Push it and wait for `checks.yml` to go green, including the Android build.
3. Only then merge into main (fast-forward) **and fast-forward `android-app` to the same commit**.
   Servers update from whichever branch their checkout is on, and at least one server tracks
   `android-app`. If you only update main, that server stays on the old version while phones
   still get the new APK (it comes from the `android-apk` branch).

## Cloud sandbox limits (Claude Code on the web)

- **No Android SDK, and it can't be installed:** `dl.google.com` is blocked, and
  `maven.google.com` redirects there. Kotlin can't be compiled or linted locally. Use
  `checks.yml` on a feature branch as the compiler (about 2-3 min). Write Kotlin carefully;
  CI is the only check. Plain-Kotlin code with no Android imports (`android-tv/.../SoundDsp.kt` and its
  `src/test/.../SoundDspTest.kt`) can be tested here: a scratch Gradle project with the `kotlin("jvm")` plugin,
  `jvmToolchain(21)` and `sourceSets` pointing at those two files (Maven Central works; retry on a 429). In CI the
  android-tv job runs them as `testDebugUnitTest`.
- **YouTube is unreachable** (`music.youtube.com`, googlevideo): `yt.py` can only be tested
  through the fake provider and unit tests fed with recorded ytmusicapi shapes. Say so when a
  fix depends on real YouTube behaviour.
- PyPI, npm, GitHub, Maven Central and the Gradle plugin portal are reachable.
- No `gh` CLI: use the GitHub MCP tools for Actions runs/logs.

## How updates reach users

- **Server code:** `tools/update.sh` (manual) or `tools/auto-update.sh` (hourly timer, or the
  admin's "Update Encore" button, which drops `data/update-request`). These pull git,
  re-run `dist/install_encore.py` into the running folder, and `docker compose up -d --build`.
  Status goes to `data/update-status.json`.
- **Android app:** the scripts copy `Encore.apk` + `version.json` from the `android-apk` branch
  into `data/android/`. The server serves them at `/api/android/latest` and `/api/android/apk`.
  Encore TV's the same way: `android-tv-apk` → `data/android-tv/` → `/api/tv/android/*`.
  The app checks on open (at most every 6 h) or via Account → "check for updates".
- **yt-dlp/ytmusicapi:** updated inside the container by the server itself (see above).

## A backup server (failover)

`tools/failover/` (guide: `docs/failover.md`): a second machine holds a live copy of `encore.db` (Litestream) and
Gizz Tapes' JSON files, and takes over the Tailscale names (a copy of the main machine's identity) after 10 minutes
down. The Tailscale containers get `restart: "no"` there: the failover watcher starts them, only while their names
are offline. `tools/update.sh` (and Gizz's) only builds, without starting, on a standby machine. Change the start/stop
logic only with `tests/failover_test.sh` updated: two machines must never run the names at once.

## Things that bite

- `client_ip()` trusts only the *last* `X-Forwarded-For` entry, and only from localhost
  (Tailscale appends). Keep it that way.
- Every POST/PUT must be `application/json` with a same-origin `Origin`. That's the CSRF defence.
- Tracks from clients go through `clean_track()` before being stored. Never store raw client JSON.
- yt-dlp treats the download path as a template: `%` must be escaped (`yt.download` does this).
- Numeric ids in routes are capped at 9 digits (`\d{1,9}`) so SQLite never overflows.
- `PlaybackService` is exported (Android Auto needs it). `Library.onConnect` limits untrusted apps
  to play/pause/skip. Don't widen it.
- The JS bridge only answers when `MainActivity.pageTrusted` (the page is the server's origin).
- Encore TV: everything that touches YouTube video goes in `ytv.py` and comes out in its small shapes
  (video/channel/playlist). Stream links never reach devices: the manifest only has `/api/tv/media/…`.
- Encore TV's page must move the `<video>` out of a page *before* redrawing it (`Player.park()`), or
  the browser pauses it.
- The two sites are different origins (on Tailscale), so each signs in separately; same profiles.
  `/api/auth/state` on Encore TV's site gives `music_url` for links to the music Account page.
- Tests that start a music-only server set `TV_PORT=0`, so they don't fight over port 8082.
- Writing style in this repo: user-facing text, comments and commit messages are plain,
  friendly English. Don't put AI model names in commits or code.
