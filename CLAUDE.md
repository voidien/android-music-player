See AGENTS.md for the toolchain, tests, CI and how changes reach users. A new session carrying on the work: read `docs/handover.md` first.

**Releases are pre-approved, always** (the owner, 2026-12-10: "auto release on green, make that a rule"): once `tools/ci-full.sh <tag>` ends "CYCLE GREEN" on the committed tree, release it with `tools/release.sh` without asking, one release at a time, then say what went out. Read the run's last line, not the job's exit code.

## Unattended stretches (/solo)

A stretch (`/solo 3h`, "go autonomous for 3 hours") opens with a briefing: interview the owner then, as usual, on a decisions page if there are three or more questions. After that they are away:
- **What to do:** what the briefing agreed, then `docs/encore-tv-plan.md` §I in its order. Nothing the owner hasn't decided gets built.
- **Questions:** never in chat. Write each one in `.claude/solo-questions.md` with the default you took (the safest, easiest to undo), and move to work that doesn't depend on it. At the end, put them all on one decisions page and link it in the report.
- **Checks:** while fixing, only the tests the change touches. Before each push, all of "Local checks before a push" in `docs/handover.md`.
- **Releases** stay pre-approved: green CI on your branch → fast-forward the release branches. One release at a time, so a bad one is easy to find.
- **Each step:** commit with a message for the owner, and keep `docs/handover.md` current. Solo starts a fresh conversation near the context limit, and the next one picks up from the handoff and that file.
- **The standing rules still hold**, above all the security ones: never fetch a stream link, never print a secret.
- **The report:** the first line is a one-line summary (it goes to the phone). Then what was released, what's waiting on the owner, and the decisions page link.

## Map (two apps, one server, one deploy)

- `server/app.py` HTTP server, auth, relay, downloads (shared) · `store.py` SQLite (`app=""` music, `app="tv"` Encore TV)
- Music: `server/yt.py` (ytmusicapi + yt-dlp) · `web/` · `android/`
- Music's queue on the server, following you between devices (`QSync`, `Player.take` in `web/app.js`; `GET`/`POST /api/queue` in `server/app.py`; `music_queue` in `store.py`; Continue here's `beforeHere` in `web-shared/screens.js`): docs/encore-tv.md "The UI audit's picks"
- Both Android apps' player underneath (the ExoPlayer and its session, next/previous via the page's queue, casting's stand-in): `android-shared/player/` (`app.encore.player`: `PlayerParts`, `PagePlayer`, `CastRemote`), compiled into each app; tests in `android-shared/player-test/`, run with Encore TV's
- Encore TV: `server/tv.py` (routes; its site on port 8082 = Tailscale name `encore-tv`) · `server/ytv.py` (all YouTube video code, yt-dlp) · `server/dash.py` · `web-tv/` · `android-tv/`
- Encore TV movies and shows (flag `tv_addons`): `server/addons.py` (Stremio addon client: each profile's own AIOStreams) · routes in `tv.py` (`AddonRoutes`) · `tmdb.py`, `trakt.py`, `watchsites.py` (Watch on other services) · design: `docs/encore-tv-addons.md`
- Encore TV several addons per profile (its own link and ones an admin adds for everyone; rows, versions and subtitles from all): `server/addonset.py` · `tv_addons`/`tv_addon_on` in `store.py` · page `addonsSection` (web-shared/admin.js), `addonPanel` → More addons · docs/encore-tv-addons.md "Several addons"
- Server-wide settings (features, TMDB/Trakt/AniList keys, addon addresses; were .env): `server/settings.py`, the admin page Profiles & server (`web-shared/admin.js`, `admin.css`: the same page in Encore and Encore TV at #/admin); its Health, Bandwidth, Speed and errors are on Encore TV's Server stats (#/admin/stats, `Admin.serverStats`)
- Bandwidth (every relayed stream, speed tests, per day; Server stats → Bandwidth): `server/bandwidth.py` · getting off Funnel: `docs/bandwidth.md`
- Speed (how long things take: server, addon/TMDB/Trakt/AniList/YouTube, each device; Server stats → Speed): `server/timings.py`
- What went wrong this week (problems counted per day, kept 60 days; Server stats → What went wrong; admins' Sunday alert): `server/problems.py`
- Encore TV alerts (new episodes, anime, bell channels, Remind me; phone notifications) and Home's Coming this week: `server/alerts.py` · app `android-tv/.../Alerts.kt` · page `Alerts`, `comingCard`, `Remind` in `web-tv/app.js`
- PIN lock for browsers and phone apps (both sites): `server/pinlock.py` (enforced per session) · `web-shared/pinlock.js`
- Encore TV Real-Debrid (a profile's own key: Get it ready, the next episode ahead, its checks and alert): `server/debrid.py` · page `debridPanel`, `readyItem`
- Encore TV kids profiles: `server/kids.py` (the gate, ratings, bedtime, asks) · Who's watching? and TVs locked to a kids profile: `server/devices.py` · page `Kids`, `Who` · app `KidAsks.kt` · plan: `docs/kids-profile-plan.md`
- Tests: `tests/` (fake providers `fake_provider.py`, `fake_tv.py`; fake media host `mock_media.py`)
- Encore TV design, decisions and TODOs: `docs/encore-tv.md`; next features, planned: `docs/encore-tv-plan.md`
- Encore TV Anime tab (flag `tv_anime`): `server/anime.py` (routes, sync) · `anilist.py` (its limiter) · `alcache.py` (AniList's answers kept, on disk; old ones when busy) · `animemap.py` (AniList ↔ Kitsu ids) · `animelist.py` (list rules) · `aniskip.py` (Skip intro / recap / credits) · `filler.py` (filler marks, Anime Filler List) · design: `docs/encore-tv-anime-plan.md`
- Encore TV pairing a phone on another profile by a code or QR on the TV: `Screens.pair`/`may` and `api_tv_pair` in `server/tv.py` · page `pairPanel` (the TV's Account), `renderPair` (`#/pair`), `cast.pair` in `web-shared/screens.js`'s `pickScreen` · docs/encore-tv.md "The UI audit's picks"
- Encore TV Type with your phone: `TypeIn` (the TV) and `TypeNote` (the phone) in `web-tv/app.js`, the remote's box in `renderRemote`, `POST /api/tv/screens/<id>/text` and the `type` command in `server/tv.py`, the notification `android-tv/.../TypeNotify.kt`
- Encore TV the phone remote's Previous, arrows/OK/Back and Audio/Subtitles: `renderRemote`, `RemoteKeys`, `Player.previous` in `web-tv/app.js`, the `key` and `tracks` commands (`REMOTE_KEYS`) in `server/tv.py`, the app's `Bridge.remoteKey`/`openTracks`: docs/encore-tv.md "The UI audit's picks"
- Encore TV Stats (time watched from the heartbeat, Your stats, Everyone's, Your week alert, history CSV) and Home's Pick back up?: `server/stats.py` · `api_tv_addon_pickup` in `tv.py` · page `renderStats`, `renderHousehold` · design: "Phase 5" in `docs/encore-tv.md`
- The yearly recap (1 Dec - 31 Jan, both apps; the top song plays quietly): `server/recap.py` · store `play_year` · page `Recap` in `web-tv/app.js` and `web/app.js` · design: "Phase 6" in `docs/encore-tv.md`
- Encore TV borrowed tracks (English audio and subtitles from another version, lined up with ffmpeg; app `BorrowedAudio.kt`) and OpenSubtitles: `server/borrow.py` · `addons.opensubtitles` · page `borrowItems`, `Borrow` · design: docs/encore-tv.md "English audio and subtitles from another version"
- The server's What's new after an update (both apps): `server/changes.json` made by `tools/server_changes.py` at each release · `Updates.afterUpdate` in `web-shared/account.js`
- Encore TV collections (`tmdb.collection`, `api_tv_addon_collection`, page `collectionRow`) and the TV home screen's Play Next row (app `WatchNext.kt`, page `playNextRow`)
- Encore TV Skip intro for regular shows (TheIntroDB, IntroDB, learned hand skips): `server/introdb.py` · page `Sponsor.loadShow`
- Encore TV sound tracks in a browser (the Audio menu; a track or borrowed English from the server as Opus or AAC, in step with the picture): `server/webaudio.py` · page `WebSound` (and a film's sound alone while a phone's screen is off: `WebSound.background`) · docs/encore-tv.md "Sound tracks in a browser"
- Encore TV on a computer (`Desk`: pop-up menus, the sidebar layout `body.desk-side` from Account → On a computer, the wide Versions… window and its extras beside it in `Menu`, clicks that play, `CardMore`, `epNewTab`): docs/encore-tv.md "Encore TV on a computer"; the bigger card on hover (`HoverCard`), a wide screen (`body.desk-wide`) and the player's keys (`Controls`, `?`): "A computer: the bigger card, a wide screen, the keyboard"; no hold OK there (a menu row's ⋮, `menuKey`) and a browser player's Stats (`PlayStats`): "Hold OK on a computer"
- Encore TV on a Roku: `roku/` (BrightScript; packaged and installed by `tools/roku_package.sh`), a screen that polls (`api_tv_screen_poll` in `tv.py`): docs/encore-tv.md "Encore TV on a Roku"
- Encore TV OpenSubtitles that fit the version (asked by its hash, measured against its voices, fixed onto its time, picked when English comes on by itself): `server/subsync.py`: docs/encore-tv.md "OpenSubtitles that fit the version"
- Encore TV what's really in a version (ffprobe once: the playing one and the next episode's; its tracks over its name's guess) and picks that fit the device's speed: `server/probe.py`, `tv.fits`, `Bandwidth.speed`: docs/encore-tv.md "What's really in a version"
- Encore TV app's player: what's just played kept for a jump back (`KeepBehind.kt`, up to 20 s, what's ahead first): docs/encore-tv.md "A jump back from memory"
- Encore TV Live TV (the IPTV addon an admin adds: M3U, Xtream, free lists; Live tab, Guide, favourites, channel keys; one shared ffmpeg tuner per channel writing fMP4 HLS): `server/iptv.py` (lists, guides, the address rule) · `server/livetv.py` (the addon kind, `Source`, `Tuner`, routes, kids groups, guide coverage, Pick its guide… `Source.picks`) · page `Live`, `Player.openChannel` · docs/encore-tv-livetv.md
- Encore TV Live TV Discover (programmes by When, Kind, Country, Language; favourites, then most watched; the Live tab's search and group chips): `api_tv_livetv_discover` in `livetv.py`, `iptv.kind_of`, `disc_country`, `disc_language`, `store.watch_live` · page `Live.discover` · docs/encore-tv-livetv.md "Discover"
- Encore TV recordings from the Guide (every profile, kept 30 days unless kept, through the shared tuner; Library → Recordings, `#/play/rec:<id>`) and Record a series (every airing by name on a channel: `plan_series`): `server/record.py` · store `tv_recordings`, `tv_record_series` · page `Live.record`, `recordSeries`, `renderRecordings`, `Player.openRecording` · docs/encore-tv-livetv.md "Recording"
- Encore TV versions of another title or another season (marked `other`, last, never picked): `addons.other_titles`, `addons.other_seasons`, `tv.season_asked` · the app's karaoke subtitles tidied: `CueTidy.kt` · findings of the box test: docs/encore-tv.md "The box test with a test profile"
