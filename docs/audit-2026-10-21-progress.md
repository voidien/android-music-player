# Audit 2026-10-21: progress

Source of truth: `docs/audit-2026-10-21.md`. One repo (`voidien/android-music-player`), apps: server, web, web-tv, android, android-tv.
Start: `8b477bf` on `ccr-f0bdb0e7-qlic9m` (all apps share it). Branches are local (`fix/…`, `improve/…`, `feat/…`), stacked in order onto
`ccr-f0bdb0e7-qlic9m`, which is the only branch pushed (owner's choice). Not merged into main / android-app (owner's choice).

Owner decisions (2026-10-21): I-3 keep the key, prepare only (blocked). I-4 apps refuse updates over http. I-12 leave as is.

## Tracker

| id | type | app/service | sev or value/effort | status | branch | notes |
|---|---|---|---|---|---|---|
| I-3 | issue | android | critical | blocked | – | owner: keep key for now; plan below |
| I-1 | issue | server (tv) | high | done | fix/I-1-bounded-threads | shared pools (app.BACKGROUND, tv.FEEDS/FANOUT/REFRESH); all instances: tv feed, recs, play_plan ranges, swr refresh, tv prefetch, tv/music like sync, save-as-I-play, music prefetch. Tests: audit_extra 'Subscriptions feed doesn't start a thread…' (10 threads, was 602); prlimit 300 probe: feed 200 (was 500) |
| I-2 | issue | server | high | done | (audit, `0a6b9d0`) | `audit_extra_test.py` "connection slots come back…" |
| C-1 | contract | server/android | low | done | fix/C-1-track-duration | Library.kt isTrack by id (tolerant); server already always int: test_normalize test_track_duration_is_always_a_number. Kotlin: CI build only |
| C-2 | contract | server | low | done | fix/C-1-track-duration | removed yt.liked_songs + fake; pyflakes, smoke_test |
| I-4 | issue | android, android-tv | med | done | fix/I-4-https-updates | both Updater.kt refuse check/download unless the server address is https://; web pages no longer toast 'Downloading' on http (app explains). Checked: CI debug+release build; native_bridge_test |
| I-5 | issue | server | med | done | fix/I-5-redirect-checks | app.open_url + _SameHostsRedirects; instances: fetch_image (IMG_HOSTS), upstream (STREAM_HOSTS: stream relay, stream_size, add_ranges, live playlists/segments). Not changed (server-chosen fixed hosts): sponsorblock, LRCLIB, ytv suggestions/RSS/record_live. Test: audit_extra 'image proxy doesn't follow a redirect…' (502, reached []) |
| I-6 | issue | server | med | done | (audit, `0a6b9d0`) | `audit_extra_test.py` "settings … both stick" |
| I-7 | issue | server (music) | med | done | fix/I-7-lyrics-cache | cache key (vid, title, artist). Test: audit_extra 'lyrics: one profile's title/artist…' |
| I-8 | issue | server (tv) | med | done | fix/I-8-cast-streams | MAX_PROFILE_LISTENERS=10 via Screens.open_stream/close_stream. Test: audit_extra 'one profile's remotes can't use up…' (200) |
| I-10 | issue | server | med | blocked | – | deliberate behaviour; options under Blocked |
| I-9 | issue | server | low | done | fix/low-server | setup code generated at the top of main(). Check: security_test (setup code cases) passes; no race test (low) |
| I-11 | issue | android-tv | low | done | fix/I-11-I-14-media-controllers | PlaybackService Controllers.onConnect: own app, systemui, trusted system apps full; others play/pause/seek/skip/metadata. Check: CI build+lint only (no device) |
| I-12 | issue | server | low | wont-fix | – | owner: leave as is (lockout by design) |
| I-13 | issue | server | low | done | fix/low-server | MAX_JOBS_PER_PROFILE=1000 (env). Test: audit_extra 'one profile's downloads can't fill the queue…' |
| I-14 | issue | android | low | done | fix/I-11-I-14-media-controllers | isTrusted counts only with FLAG_SYSTEM. Check: CI build only (no device) |
| I-15 | issue | server (tv) | low | done | fix/low-server | one log line per feed load. Check: audit_extra output shows '300 of 300 channel feeds skipped…' once per load |
| I-16 | issue | server (tv) | low | done | fix/low-server | screens gone >1 day dropped on next registration. Check: tv_smoke_test casting section passes (no dedicated test, low) |
| I-17 | issue | server | low | done | fix/low-server | BEGIN IMMEDIATE. Check: audit_test, smoke_test playlist moves pass |
| I-18 | issue | deploy/CI | low | blocked | – | options under Blocked |
| IMP-1 | improvement | server | high/low | done | fix/I-1-bounded-threads | with I-1 |
| IMP-2 | improvement | android | high/med | blocked | – | = I-3 |
| IMP-3 | improvement | server, web | high/low | done | improve/IMP-3-IMP-5-admin-health | server: ERRORS (50) + PAGE_ERRORS (30), record_exception for 500s, downloads, background tasks, prunes, live recordings; GET/DELETE /api/admin/errors, POST /api/errors; pages report script errors (5/visit). Music admin page: Recent problems + Clear. Android crash reporting: plan below. Tests: smoke_test '✓ admin: health numbers, page problems kept and cleared'; Chromium render of #/admin (scratchpad admin_page.mjs): no page errors, HTML escaped |
| IMP-4 | improvement | server | med/low | done | fix/I-5-redirect-checks | with I-5 |
| IMP-5 | improvement | server, web | med/low | done | improve/IMP-3-IMP-5-admin-health | 'health' in /api/admin/status (uptime, threads, connections per site, relays, background queue, cast streams, cache items/hit rate); Health row on the admin page. Test: smoke_test (same check) |
| IMP-6 | improvement | android, android-tv | med/med | wont-fix | – | large (two Gradle projects; shared module = composite build or included dir, >10 files). Plan below; not started |
| IMP-7 | improvement | server | med/low | done | improve/IMP-7-migrations | store.MIGRATIONS (up, down) + PRAGMA user_version, run in init(); CLI python3 server/store.py <db> [version]. First steps: playlists(user_id, updated) indexes. Test: tests/test_store.py (up, down, re-run, old db); added to checks.yml |
| IMP-8 | improvement | CI, android | low/low | done | improve/IMP-8-ci-debug | CI assembleDebug for both apps (checks.yml). R8: not enabled (no device to test reflection/Media3 keep rules; a broken release only shows on phones): plan below |
| IMP-9 | improvement | server | low/low | done | fix/C-1-track-duration | = C-2 |
| L-1 | issue | android | med (pre-existing) | blocked | – | `lintRelease` fails: music 19 errors/17 warnings (first: MissingIntentFilterForMediaSearch, `AndroidManifest.xml:19`), TV 10/25 (first: NewApi `Updater.kt` `apkContentsSigners`); same counts before (`25af976`, jobs 118985473313/118985473303) and after (`2d00fc4`, jobs 118999464656/118999464265). The audit's "lint ✓" was wrong: `checks.yml` runs lint with `continue-on-error`. Not chased (pre-existing); plan under Blocked |
| F-flags | feature | server, web, web-tv | S / low | done | feat/feature-flags | `ENCORE_FEATURES` (known list), `features` in `/api/auth/state`, `need_feature()` → 404 when off. Test: smoke_test 'new features start switched off', '✓ features that are switched off answer 404'; audit_extra 'ENCORE_FEATURES: known features on, unknown ignored' |
| F-1 | feature | server, web-tv | S / low | done | feat/tv-subs-import | flag `tv_subs_import`: import Takeout `subscriptions.csv` / export CSV. Tests: audit_extra 'subscriptions import…', 'subscriptions export…', 'the page reads an export…' |
| F-2 | feature | web | S / low | done | feat/retry-downloads | flag `retry_downloads`: Retry / Retry all failed. Test: native_bridge_test 'a failed download has Retry…' |
| F-3 | feature | web-tv | S / low | done | feat/tv-speed | flag `tv_speed`: Speed in the gear menu (browser player, not live). Test: tv_web_test 'Speed: 1.5× plays faster', 'live: … (no speed for live)' |
| F-4 | feature | server, web | S / low | done | feat/admin-storage | flag `admin_storage`: per-profile downloads on the admin page. Test: audit_extra 'admins see what each profile downloaded…'; Chromium render (scratchpad admin_page.mjs) |
| L-2 | issue | web-tv tests | med (pre-existing) | blocked | – | `tv_web_test.mjs` is flaky: times out at 'unavailable video explained' (line ~340; the previous video's autoplay can take over) and once at 'Text only…'. Base `a090140`: 2 of 3 local runs failed; branch: CI run 39530636872 failed there, 39531039214 passed; locally 2 of 3 failed. Not caused by this work; not chased. Fix idea: stop playback (or turn autoplay off) before the 'unavailable' step |
| G-1 | gap | android | – | blocked | – | env: no Android SDK. CI compiles debug+release; no instrumented tests exist. Option: emulator job (reactivecircus/android-emulator-runner) once there are instrumented tests |
| G-2 | gap | deploy | – | blocked | – | env: no Docker daemon. I-1 confirmed with prlimit --nproc=300 (scratchpad pids_probe.py): feed 200 after fix |
| G-3 | gap | server | – | blocked | – | env: YouTube unreachable. tools/record_tv_fixtures.py (record-tv-fixtures.yml) refreshes fixtures from a machine that can reach it |
| G-4 | gap | deploy | – | blocked | – | env: no Tailscale here |
| G-5 | gap | web | – | blocked | – | needs a screen reader/device; proposals F-7 in docs/feature-ideas.md |
| G-6 | gap | android, web-tv | – | blocked | – | shaka-player v5.3.0 (found in the bundle): npm audit 0 vulnerabilities (done). Maven (media3 1.5.1, webkit 1.12.1, guava 33.3.1, core-ktx 1.15.0): OSV blocked by the sandbox proxy (403), unscanned. Option: enable Dependabot alerts/dependency graph on GitHub |
| G-7 | gap | all | – | wont-fix | – | no analytics by design (self-hosted, private); observability is IMP-3/IMP-5 |

## Checkpoints

| tier | SHA | result | notes |
|---|---|---|---|
| critical | `8b477bf` | n/a | no code changed (I-3 blocked) |
| high | `ed7bb62` | pass after fix | pyflakes ✓; pytest failed 1 (`test_swr_gives_the_last_answer…`: I-1 made `tv.swr` need `app`), fixed in `ed7bb62` → 45 ✓. Server only, no app build |
| contract | `fb03107` | pass | CI run 39530092443: server job ✓; android + android-tv `assembleDebug assembleRelease` ✓; lint fails as before (L-1, pre-existing) |
| med/low | `5bcf324` | pass (1 pre-existing flake) | local: pyflakes ✓, pytest 46 ✓, smoke/security/audit/tv_smoke/audit_extra ✓, bridge ✓. CI run 39530636872: android + android-tv debug+release ✓; server job ✗ in `tv_web_test` 'unavailable video explained' (L-2, flaky on base too); next run 39531039214 on the same code + more ✓ |
| improvements | `4e044fd` | pass | pytest 48 ✓, pyflakes ✓, smoke ✓, Chromium render of #/admin ✓; CI run 39531039214 all jobs ✓ (debug+release) |

## Blocked: decisions needed

- **I-3 / IMP-2 (critical): music signing key in git.** Owner: keep for now. Ready-to-do steps: (1) `tools/make_tv_key.sh`-style script for the music app makes a new key and prints the two secrets; (2) `android/app/build.gradle.kts` signs only with `ENCORE_KEYSTORE`/`ENCORE_KEYSTORE_PASSWORD` (no default), `android.yml` decodes `ENCORE_KEYSTORE_B64` like `android-tv.yml`; (3) `git rm android/app/encore-release.jks`, and rotate (the old key stays in history); (4) every phone uninstalls and installs the new APK once (the updater refuses another key, by design). Options: A) do it now; B) do it with the next big app change; C) accept (private repo).
- **I-10 (med): daily unpinned `pip install --upgrade yt-dlp yt-dlp-ejs ytmusicapi`.** Deliberate (YouTube breaks old versions within days). Options: A) keep; B) install only releases at least N days old (look up upload times on PyPI's JSON, then `pkg==ver`; flag `UPDATE_MIN_AGE_DAYS`, default 0); C) pin versions in a file in this repo that the updater reads (updates arrive with Encore updates, reviewed). Needs the owner's trade-off between fixes arriving fast and supply-chain risk.
- **I-18 (low): `tailscale/tailscale:latest`, actions pinned by tag.** Options: A) keep (security fixes arrive by themselves); B) pin digests/SHAs + Dependabot (`.github/dependabot.yml` for `github-actions` and `docker`) so updates come as reviewed PRs. Resolving the SHAs needs reading the actions' repos, outside this session's GitHub scope.
- **L-1 (pre-existing): Android lint has 19 errors in release.** Options: A) fix them (needs the full report: artifact `android-lint` of run 39530092443; not readable here); B) commit a lint baseline (generate with `./gradlew updateLintBaseline` in CI or locally) and drop `continue-on-error`, so only new errors fail CI. Recommended B then A.

## Plans (not built)

- **IMP-6 shared Android module.** `Updater.kt`, `Http.kt`, `Prefs.kt` (server address part), `NativeEvents.kt` are near-copies. Plan: a third Gradle project `android-common/` (Android library, namespace `app.encore.common`) included by both `settings.gradle.kts` with `includeBuild("../android-common")` or `include(":common"); project(":common").projectDir = file("../android-common")`; move `Updater` (parameterised by API path, file name and strings), `Http`, server-address prefs; each app keeps its own `BuildConfig` values passed in. CI: the app workflows' path filters gain `android-common/**`, and `tools/apk_changes.py` counts it for both apps. ~12 files, one release of each app; do it when both apps next change together.
- **IMP-8 R8 on release.** `isMinifyEnabled = true` + `isShrinkResources = true`, `proguard-android-optimize.txt`, keep `@JavascriptInterface` methods (`-keepclassmembers class * { @android.webkit.JavascriptInterface <methods>; }`) and the bridge classes. Media3 and Guava ship their own rules. Needs a run on a phone (playback, Android Auto, bridge calls, updater) before publishing, since R8 problems only show at runtime.
- **IMP-3 Android crash reporting.** `Thread.setDefaultUncaughtExceptionHandler` in each app's `Application` writes the stack to `filesDir/crash.txt`; on next start the app POSTs it to `/api/errors` (already there; site "music page"/"Encore TV page" → add `"app": true`) and deletes it. ~2 files per app; with IMP-6 it's one.

## Final summary

- **Repo:** `voidien/android-music-player` (server, web, web-tv, android, android-tv). Start `8b477bf`, end `2d00fc4` (+ this tracker commit), on `ccr-f0bdb0e7-qlic9m` (pushed; not merged, owner's choice). Encore 0.2.28.
- **Checkpoints:** see table above: critical n/a, high pass after fixing one unit test it broke, contract pass, med/low pass (one pre-existing flake), improvements pass.
- **Final verification (`2d00fc4`):** local: pyflakes ✓; pytest 48 ✓ (`test_normalize`, `test_tv`, `test_store`); `smoke_test`, `security_test`, `audit_test`, `tv_smoke_test`, `audit_extra_test` (0 failed, 0 known) ✓; `native_bridge_test` ✓; `tv_web_test` ✓ (flaky, L-2); migrations up/down/up via `python3 server/store.py <db> 2|0|2` ✓; 300-thread cap probe: feeds 200, 0 thread errors. CI run 39531889026: server ✓, android `assembleDebug assembleRelease` ✓, android-tv `assembleDebug assembleRelease` ✓; `lintRelease` same pre-existing errors (L-1). No instrumented/UI tests exist for the apps; no device run (G-1).

### Items by status
- **done:** I-1, I-2, I-4, I-5, I-6, I-7, I-8, I-9, I-11, I-13, I-14, I-15, I-16, I-17, C-1, C-2, IMP-1, IMP-3, IMP-4, IMP-5, IMP-7, IMP-8 (CI debug builds; R8 planned), IMP-9, F-flags, F-1, F-2, F-3, F-4
- **wont-fix:** I-12 (owner), IMP-6 (large: plan above), G-7 (no analytics by design)
- **blocked:** I-3/IMP-2 (owner: keep key), I-10, I-18, L-1, L-2, G-1…G-6 (environment; G-6 half done)
- Local branches (stacked, in order, all contained in `ccr-f0bdb0e7-qlic9m`): fix/I-1-bounded-threads, fix/C-1-track-duration, improve/IMP-8-ci-debug, fix/I-5-redirect-checks, fix/I-7-lyrics-cache, fix/I-8-cast-streams, fix/I-4-https-updates, fix/low-server, fix/I-11-I-14-media-controllers, improve/IMP-3-IMP-5-admin-health, improve/IMP-7-migrations, feat/feature-flags, feat/tv-subs-import, feat/retry-downloads, feat/tv-speed, feat/admin-storage, release/0.2.28. No PRs (not asked).

### Deploy / merge order

**Merged 2026-10-21 (owner):** main (`ccr-24ed2358-dv4y3a`) and `android-app` fast-forwarded to `91a306d` (the branch plus main's two newer commits, Encore 0.2.27 → kept 0.2.28; only version lines conflicted). Checks ✓ on both branches (runs 39534123419, 39534124223); APKs published by runs 39534124308 (Android app) and 39534124089 (Encore TV), both ✓ (the main-branch app runs were cancelled by the same concurrency group, as designed). Servers on auto-update pick it up within the hour.

1. Server first (fast-forward main **and** android-app to the branch tip when the owner says so): every server change is additive or tolerant; older apps keep working (`/api/auth/state` only gains `features`; `/api/admin/status` gains `health`, `errors_count`; new routes only).
2. Migrations: none to run by hand. The server applies `store.MIGRATIONS` (2 index steps) at start; rollback with `python3 server/store.py data/encore.db 0` before running an older Encore (optional: older versions ignore the extra indexes).
3. Apps: the same merge publishes new APKs (android.yml / android-tv.yml, paths `android/**`, `android-tv/**` changed). Order between server and apps doesn't matter: the app changes (https-only updates, controller limits, Android Auto list parsing) talk to the same endpoints.
4. Turn features on afterwards, one by one: `ENCORE_FEATURES=…` in `.env`, `docker compose up -d`.

### Features (flags, all off by default)
`ENCORE_FEATURES=tv_subs_import,retry_downloads,tv_speed,admin_storage` (any subset). `tv_subs_import`: Encore TV → Subscriptions → Import / Export. `retry_downloads`: music → Downloads → Retry. `tv_speed`: Encore TV in a browser → player gear → Speed. `admin_storage`: Profiles & server → per-profile downloads. Top proposals not built (docs/feature-ideas.md): F-5 signed-in devices + sign out elsewhere (needs owner sign-off: sign-in), F-6 Android crash reports to `/api/errors`, F-7 reduced motion + accessibility pass, F-8 export TV playlists/Watch Later.

### Regressions / new risks
- Fan-out now shares pools (16 + 8 + 4 + 6 threads): a very slow YouTube can make Subscriptions/For you wait their full timeout (30 s / 40 s) when many profiles load at once, instead of failing to start threads. Late feed results still finish and are cached.
- Apps on an `http://` server address no longer update themselves (owner's choice, I-4): those phones need the https (Tailscale) address, or one manual install, to get updates.
- Encore TV: unknown apps lose full media-session access (I-11). If a TV launcher or remote that isn't a system app should control playback fully, add its package to the allow-list. Not checked on a device.
- `POST /api/errors` lets any signed-in profile add up to 30 kept page errors (separate list from the server's; rate-limited like the rest of the API).

