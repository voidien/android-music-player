# Encore TV: design notes

A YouTube (video) client built on Encore: **one server and one deploy, separate apps and pages**.
Encore TV has its own address on the same server (`https://encore-tv.<tailnet>.ts.net`, or port 8082
at home: a second Tailscale container, `tailscale-tv`, in the same network as the first, proxies to
Encore's second listener). The Android app `app.encore.tv` connects to that address and runs on phones,
tablets and TV boxes. Profiles, sign-in, YouTube cookies, caches, limits, the stream relay
and the download queue are shared with the music app; lists (history, likes, playlists,
subscriptions, downloads) are kept apart in `tv_*` tables.

## Layout

| Part | Files | Notes |
|---|---|---|
| YouTube (video) provider | `server/ytv.py` | The only code that knows YouTube video. yt-dlp for everything; reuses `yt.py` helpers. Swapped for `tests/fake_tv.py` with `TV_PROVIDER_MODULE` |
| DASH | `server/dash.py` | Finds each MP4 stream's header/index (`sidx`) and writes the manifest. yt-dlp doesn't expose these ranges |
| TV routes | `server/tv.py` | `/api/tv/*` + the `/tv/` page. A mixin on `app.Handler`, so it gets sessions, CSRF, rate limits, `relay()` |
| Shared bits changed in `app.py` | `resolve_cached`, `proxy_stream`, `Downloader(app=…)`, `android_build(folder, apk)`, `send_apk` | Music behaviour unchanged (all music tests pass) |
| Storage | `server/store.py` | Library functions take `app=""` (music) or `app="tv"`; `tv_subscriptions` is new |
| Web page | `web-tv/` | Served at `/` of its own address; own service worker, manifest, theme (copied from `web/`). `vendor/shaka-player.compiled.js` 5.3.0 (Apache-2.0) |
| Android app | `android-tv/` | Forked from `android/`: WebView + bridge (`window.EncoreTVAndroid`) + Media3 service. Adds DASH, a native `PlayerView`, PiP, TV launcher |
| CI / publishing | `checks.yml` (job `android-tv`), `android-tv.yml` | Publishes to the `android-tv-apk` branch and `android-tv-latest` release; signing key from secrets |

## The new look (`/next/`, from 0.2.213)

The UI overhaul (docs/ui-overhaul-research.md section 8, approved 2026-12-11): AIOStreams' web app and interface kit
(AGPL-3.0), in Encore's colours and name, on Encore's own server. It's not a Jellyfin client, and stream links stay on
the server. It grows at `/next/` beside today's page, one step at a time: foundations (0.2.213), movies and shows,
their player on Encore's streams, the rest of Encore TV, then the switch to `/`.

- **The fork** is kept beside this repo (`../encore-web`, branch `encore` from their v2.39.0). Encore's build is
  `--env-mode encore` (`__ENCORE__`): `index.encore.html` (no inline scripts, for Encore's CSP), `encore/early.js`,
  `encore/encore.css` (Encore's coral as the brand scale, its background), its logo. Their `src/lib/jellyfin/client.ts`
  hands each request to `src/lib/encore/router.ts`: Jellyfin-shaped paths answered from Encore's API, the results
  mapped to their item shape in memory only (`map.ts`; ids `movie:tt…`, `series:tt…`). Pictures ride in `ImageTags`
  as their address. Signing in is Encore's own (`session.ts`: the cookie, `/api/auth/state`, `/api/auth/login`).
  Anything not built yet answers 501 "Not part of Encore TV's new look yet".
- **Step 1 (0.2.213):** sign in, the shell (their rail, Settings) in Encore's look, Home's Continue watching and Up
  next from `/api/tv/addon/continue`. An empty Home says the new look is being built, with Back to Encore TV. No
  Jellyfin events socket, no next-themes (an inline script). Settings → About: Encore's source and the credits.
- **Step 2 (0.2.215), movies and shows:** Home's rows are your addon's (`/api/tv/addon/home`, after Continue
  watching and Up next; their hero off), each row a library (`/UserViews`, `view:<type>:<catalog>`; its genres from
  the catalog; page 2 on from `/api/tv/addon/catalog`). A title's page (`/api/tv/addon/meta`): cast, More like this
  (`/similar`), seasons and episodes (`season:<show>:<n>`, `episode:<id>`: anime ids hold colons), where you left
  off, and what Play starts (the episode you're partway through, else the first not seen). Search
  (`/api/tv/addon/search`). Cast and crew from TMDB with their pictures and parts (`/api/tv/addon/credits`), a
  person's page and their films and shows (`/api/tv/addon/person`; `person:tmdb:<n>`, or `person:<name>` from the
  addon's cast, found by name; without a TMDB key, a search by their name). Discover browses the rows, and (0.2.217) TMDB's own as two more libraries, **All movies (TMDB)** and **All shows (TMDB)** (`view:movie:tmdb`, `view:series:tmdb`: genres from `/api/tv/addon/discover/options`, pages from `/api/tv/addon/discover`), where the server has TMDB; Home leaves them out (its rows stay your addon's). The heart is **Favourites** (0.2.218, the owner's
  call: a list of its own, apart from Your list; `/api/tv/addon/favourites`, `store.tv_favourites`, up to 1000, newest
  first, not sent to Trakt), and so is the rail's Favourites; Your list comes to the new look with the Library (step 4). **Play opens today's player** (`/#/play/a:<kind>:<id>`, which has
  the Versions; Back comes back) until their player comes in step 3. **Watched marks** (0.2.218, the owner's
  call): the tick, Mark watched up to here, a season's or a show's, kept on the server (`tv_marks` over what playing
  works out, `POST /api/tv/addon/watched`; marked watched moves the watch log on and goes to Trakt's history at once,
  marked not takes it back off; watching to the end again lifts a "not watched"). Not in the new look yet: ratings,
  Playlists, Watch together, their GPU player engine (Activity since 0.2.229, the Calendar since 0.2.249). Remove from Continue watching forgets where you stopped.
- **Step 3, their player on Encore's streams** (the owner's go, 2026-12-12; `lib/encore/playback.ts`):
  **0.2.238, the first piece:** in a browser a movie or an episode plays in their player, not today's. Their
  Versions list is Encore's (`POST /Items/<id>/PlaybackInfo` → `/api/tv/addon/streams`: name, lines, resolution,
  HDR/DV, size). The version played comes from `/api/tv/addon/play?v=`: its address is Encore's relay
  (`/api/tv/addon/media/…`, signed for the profile), and its subtitles are Encore's WebVTT (its own, the addons',
  OpenSubtitles), so no addon or Real-Debrid link reaches the page. Their reporter's `/Sessions/Playing`, `…/Progress`
  and `…/Stopped` become today's heartbeat (`/api/tv/playing`, on a change and every 30 s: Stats, Server stats,
  Trakt, the screen a phone sees; the device id is today's `tv.screenId`) and where you stopped
  (`/api/tv/positions`, on a pause, a stop and once a minute). Resume starts where you stopped. Not in this piece:
  no watch party (it needs AIOStreams' own server), and no other devices to control (`/Sessions` answers none).
  **0.2.239:** Skip intro, recap and credits (`/MediaSegments/<id>` → `segmentsOf`). The times come from today's
  player's sources: AniSkip for an anime (`/api/tv/anime/skips`), TheIntroDB then IntroDB for a show (asked from the
  page, as their terms want; `/api/tv/shows/skips` names where), else the intro learned from hand skips. They're
  looked up for the length the player measured (from its reports, up to 20 s, else the title's runtime). What the
  profile set to Off in Account is left out. Skip or a button is their player's own setting, a button by default.
  Their Up next comes at the credits when they're known.
  **0.2.240:** a browser's sound tracks from the server (`lib/encore/sound.ts`, a port of today's `WebSound` without
  its screen-off part): the version's tracks (`plan.sound`) are their Audio menu's (`srv:<n>` in `lib/playback/video.ts`);
  one the browser can't play itself comes as Opus or AAC beside the muted video, kept in step. It starts in the
  profile's pick for the show or movie (`/api/tv/tracks`), else Encore's (`plan.tracks.audio`: English); that one is
  their player's "default" track, so its own pick keeps it. Picking in their Audio menu keeps the language as the
  profile's (as `Titles.remember`).
  **0.2.241:** a skip forward by hand early in a show's episode is learned for the show (`lib/encore/handskip.ts`, as
  `Sponsor.watchHand`: one jump or several close together, 20 s to 3 min, in the first 10 minutes and first third;
  not the Skip button's own jumps, which land at a segment's end, and not in the first 3 s of playing, when the resume
  jumps). With the profile's TheIntroDB key and nothing there yet, a toast offers to send it. English from another
  version, once ready, starts first whatever the profile's pick (`plan.tracks.borrowed`). Their "Copy stream link"
  (Versions, the error screen) is hidden: versions play only through Encore.
  **0.2.242:** English being got from another version (the play plan's `borrowing`: an anime set to Dub, a show you
  got English for before) is asked about every 20 s for up to 2 hours (`watchBorrow` in `lib/encore/sound.ts`, as
  `Borrow.watch`); ready while it plays, the Audio menu gets it and it's switched to at once, with a toast. Their
  failover (`useNextVersion`) uses `encoreNextVersions` (`lib/encore/playback.ts`): only versions this browser can play
  (as `Titles.webOk`: Matroska and HEVC only where `canPlayType` says so) and never one marked `other`, up to 3 in a
  row, each failure reported to Server stats' What went wrong (`/api/tv/report`, engine `web`); their engine's
  "unplayable" with no engine after it (nothing converts on Encore's server) goes to that failover too (`use-player.ts`).
  **0.2.243:** Get it ready on Real-Debrid in their Versions list (`lib/encore/ready.ts`, today's `readyItem` and
  `askReady`): with the profile's key (the list's `debrid`), a version that isn't ready and names its torrent
  (`hashed`) has a cloud button (in the ⋮ menu on a narrow screen): Get it ready, then how far it has got (`rdNow`),
  waiting for room, or nobody sharing it (the next one instead). Nothing plays; the alert says when it's done.
  `encoreVersion` (playback.ts) keeps Encore's versions per item for it.
  **0.2.244:** Wrong episode? for an episode's version in their Versions list (from the player too: its ⋮ menu;
  `features/versions/wrong-episode.tsx`, today's `wrongEpisode`): which episode it played instead (the next and the
  one before first, Another episode… for the rest of the season, from `/api/tv/addon/meta/series/<show>`), so Encore
  puts the release's numbering right for the season and plays its right file from the start (epshift.py); Not sure
  marks it and plays the next version that plays here; an anime's own numbering is only marked. Undo on the toast.
  The app's bridge (their player driving the Encore TV app's ExoPlayer) is in since 0.2.278, off except on a device
  with the new look turned on (below, "The new look in the app"). In a browser a YouTube video plays
  in theirs since 0.2.259 (`youtubeInfo`: `/api/tv/play/<id>` with today's saved caps for this browser, `tv.caps.v1`, else its own probe as today's `Caps`; DASH through
  today's shaka-player, `/vendor/`, loaded by `openDash` in their `video.ts`; its place kept under its YouTube id; SponsorBlock since 0.2.260: `sponsorSegmentsOf` in `playback.ts` hands `/api/tv/segments/<id>` to their segment skipper with the profile's `sponsorblock` choices, each segment carrying `EncoreAction` (skip or ask), `EncoreLabel` and `EncoreColor` over their per-type setting; no highlight yet; chapters since 0.2.261: `videoById` fills the item's `Chapters` from `/api/tv/watch/<id>`; Up next since 0.2.262: `youtubeUpNext` (`/api/tv/related/<id>`: the first video not seen, not live; none after a Short) through `/Encore/UpNext/<id>` in their `useAdjacentEpisodes`; comments since 0.2.263, on the video's page, not over the player (N41): `youtube-comments.tsx` asks `/api/tv/comments/<id>` when Show comments is pressed, top or newest, 40 at a time with More, read-only);
  recordings and Live TV channels play in theirs since 0.2.257 (`recordingInfo`, `channelInfo`: one endless
  version from `/api/tv/livetv/play/<id>`) (the owner's pick of the next part, 2026-12-12: Live TV,
  recordings and YouTube in their player).
- **Step 4, the rest of Encore TV** (begun while step 3, their player, waits on the owner; `.claude/solo-questions.md` N14):
  **Your list** (0.2.219) is a library of its own in Discover (`view:list:mine`, from `/api/tv/addon/library`), its
  statuses (Want to watch, Watching, Watched) as its genres (`LIST_VIEW`, `listPage` in `router.ts`); not a row on Home.
  A movie's or show's menu (right-click, long-press, hold OK) puts it on Your list (0.2.224: Add to Your list, as Want
  to watch), moves it to another status or takes it off (`lib/encore/your-list.ts`, the router's `/Encore/List`,
  `setListStatus`); the heart stays Favourites. **Shows you follow** (0.2.225): a show's menu has Follow its new
  episodes (an alert when one is out, as a show's Follow button on today's page) or Stop following
  (`lib/encore/follow.ts`, the router's `/Encore/Follows`, `setFollow`), and the shows you follow are Your list's
  fourth filter, Shows you follow (`FOLLOWS_GENRE`, from `/api/tv/addon/follows`).
  **Live TV** (0.2.220, `lib/encore/live.ts`): the rail's Live TV (`view:live:tv`, CollectionType `livetv`, when the
  profile has channels), the channels by group (`/LiveTv/Channels` from `/api/tv/livetv`, kept a minute; groups as
  the view's genres), what's on, the Guide (`POST /LiveTv/Programs` from `POST /api/tv/livetv/guide`, 12 hours at a
  time; `/LiveTv/GuideInfo`: now to 36 hours on), the heart as Encore's favourite channels (`/api/tv/livetv/fav`),
  and Remind me on a later programme kept on Encore (`/api/tv/reminders`, `programme:<channel>:<start>`; the app's
  own list on the device is loaded from Encore, `/Encore/LiveReminders`). Watch plays the channel in today's player
  (`/#/play/lt:…`); their in-page preview is off in Encore's build until step 3 (`canPreview`). Live TV sits in the
  rail, not on Home (their setting's default is `nav` in Encore's build). No catch-up (Encore has none).
  **Recordings** (0.2.220): a library in Discover (`view:rec:all`, from `/api/tv/livetv/recordings`: recorded or
  recording, not planned ones), each a Movie so it plays (`recording:<id>`; since 0.2.257 Play opens their player in a browser: `recordingInfo`
  in playback.ts, its HLS through hls.js, `rec:<id>` to the heartbeat and where you stopped; the app: `/#/play/rec:<id>`), with no
  heart or watched mark (`map.ts` `encoreRecording`). Keep and Delete on its page since 0.2.264 (`recording-actions.tsx`: `POST /api/tv/livetv/recordings/<id>` with `{keep}`, or `{remove: true}` after asking, then back a page). Record in their Guide since 0.2.269 (`record-button.tsx` in `ProgrammeDetails`, on now or later: `POST /api/tv/livetv/record` `{channel, start}`, again to take it off, after asking once something is recorded); Record the series beside it since 0.2.270 (`series: true`; Series recorded → `POST /api/tv/livetv/series/<id>` `{remove}` after asking: what it planned goes, what it recorded stays).
  **Live TV's Discover** (0.2.221, `app/live-tv/_components/discover.tsx`, `liveDiscover` in `live.ts`): a third
  view beside Guide and Channels (`/live?view=discover`), as today's Live tab's Discover: On now, Starting soon,
  Tonight (6 pm to 3 am) and Tomorrow, and the Kinds that time has (`/api/tv/livetv/discover`'s facets); your
  favourite channels first, then the ones you watch most. One on now plays its channel in today's player; a later
  one sets Remind me (Encore's, as the Guide's). Country, Language, a search and Show: Channels stay on today's page.
  **YouTube** (0.2.222, `lib/encore/youtube.ts`): one library in Discover (`view:yt:all`), your lists as its
  filters: From your subscriptions (`/api/tv/feed`), Watch later (`/api/tv/later?mine=1`), Liked videos and History;
  All is every list, each video once. A video is a Movie with id `video:<id>` (so it gets Play), with no heart or
  watched mark (`encoreUnmarked` in `map.ts`, as a recording); Play opens today's watch page (`/#/watch/<id>`). Its
  library isn't a row on Home (YouTube's own rows are, first, since 0.2.282: below), not in the movie search (the owner: never mix YouTube into movies and shows). Your own playlists
  (0.2.226) are more filters after the lists (`youtubeLists`, `playlistNamed`, from `/api/tv/playlists`; an empty one,
  or one named like a list, left out); Save to playlist on a video's page since 0.2.265 (`youtube-save.tsx`: a window
  listing your playlists, `POST /api/tv/playlists/<id>` `{add}`, or a new one made with it, `POST /api/tv/playlists`,
  which is how one is made in the new look); a channel's search and sort stay on today's page (SponsorBlock, chapters,
  Up next and comments: see "The new look" above). YouTube's own search (0.2.245, N31): Search YouTube in the library opens the search page
  as `#/search?in=youtube` (`to.search(term, true)`), which then asks only `youtubeSearch` (`/api/tv/search?f=videos`,
  through `IncludeItemTypes=Video` in `lib/encore/router.ts`) and shows its videos alone; the main search never
  asks YouTube. Since 0.2.246 it asks once (`/api/tv/search?first=1`, as today's page does), with a Channels and
  playlists row too. **A channel's page and a YouTube playlist's** (0.2.246): a collection (`ytchannel:<id>`,
  `ytlist:<id>`, Type BoxSet; `youtubeParentById`, `youtubeMembers` in `lib/encore/youtube.ts`) whose members are
  its videos, newest first (`/api/tv/channel/<id>?tab=videos&page=`, more pages asked as you near the end;
  `/api/tv/playlist/<id>`); a video's page links its channel (Details → Channel), and a channel's page has Subscribe
  (`/api/tv/subscriptions`), its Bell (`tv_bells`) its playlists as a Playlists row (since 0.2.271: their sub-collections row, from `?tab=playlists`), and Shorts and Live
  as pages of their own (`ytchannel:<id>:shorts`, `:streams`, linking back to the channel); its videos Popular or
  Oldest first the same way since 0.2.272 (`:popular`, `:oldest`: `?tab=videos&sort=`); its search stays on today's
  `#/channel/<id>` ("Search it on today's page").
  **Anime** (0.2.223, `lib/encore/anime.ts`): one library in Discover (`view:anime:all`), shown when the profile
  has the Anime tab; its filters are your anime list's statuses that hold anime (`/api/tv/anime/list`), then This
  season and Trending (`/api/tv/anime/home`). An anime opens as the addon's Kitsu show (`series:kitsu:<id>`, a film
  `movie:kitsu:<id>`), as anime in the rows do (N5), so Play plays it the same way. The Kitsu id comes on each card
  from the server (`kitsu` in `anime.with_entry`, from `animemap.kitsu_known`: the id list only, never a Kitsu
  lookup per card); a card without one is left out. Its library isn't a row on
  Home (today's Anime: plan to watch is, since 0.2.282). An anime's page (0.2.245, N32,
  `app/item/_components/anime.tsx`, shown when its item has an AniList id: `anilist` → `ProviderIds.AniList` in
  `map.ts`) has your anime list's entry for it: status, episodes watched (−/+), your score, sub or dub, from
  `/api/tv/anime/<id>` and kept with `POST /api/tv/anime/list` (so on AniList too when connected). Filler since
  0.2.267: a long anime's (over 50 first-season episodes) filler episodes are marked Filler in their episode list
  (`fillersOf` in router.ts, from `/api/tv/anime/<id>`'s `filler`, as `aiostreams.filler` for their `episodeMarks`;
  the `fillers` feature on, so their Playback setting Skip fillers in Up next works too; no browser check: no long
  anime in the fakes). Story arcs since 0.2.268 (`AnimeArcs` in
  anime.tsx, from the same `/api/tv/anime/<id>`'s `arcs`: TMDB's, for a long anime that is its own TMDB show): each
  one's episodes, how many are filler, a link to its first episode's page (a Kitsu episode id `kitsu:<id>:<n>` now
  finds its show in router.ts `showOf` without the show's page first); no browser check (no long anime in the
  fakes). Its seasons stay on today's page (`/#/anime/<id>`, its link "Seasons and more").
  **Activity** (0.2.229, N23, `lib/encore/activity.ts`): their Activity page (the rail's Activity, `/history`) is
  what you watched each day, from Your stats' counted time (`/api/tv/stats/days?before=`, `stats.days_page`: movies,
  shows, YouTube videos and, since 0.2.231, Live TV channels (`channel:lt:…`, their pages), 14 days a page, newest
  first; not recordings, which are counted by their channel's name). Encore counts time, not plays:
  each entry is a title's time that day (a show is one entry a day), its menu has Open only, Export downloads Your
  stats' history file (CSV), Your stats' totals sit on top (Today, This week, This month, the streak: `/Encore/Stats`), and Your stats opens today's
  page. Since 0.2.277 (i6, the owner's pick, `features/stats/your-stats.tsx`) the last 30 days sit under the totals as
  a chart (a bar a day, today last, its time on hover) with what you watched most in them beside it: 5 titles and 5
  YouTube channels, text only (no posters, so nothing to proxy), each linked to its page (`stats.summary` with
  `range=month`: its `days`, `titles`, `channels`). The router
  answers `/AIOStreams/History` and `/AIOStreams/Activity` (no one else's, no sessions); `features.history` is on.
  **An admin's pages** (0.2.230, N24): the new look's Settings → Account has, for an admin (not a kids profile), an
  "Encore TV server" card (`encore-admin`, `app/settings/account.tsx`) with Profiles & server and Server stats, which
  open today's `#/admin` and `#/admin/stats`, and since 0.2.236 Downloads (`#/downloads`, admins only there too).
  **Server stats** (0.2.248, `app/admin/stats.tsx`, `/admin/stats`; the card's Server stats opens it): Health and
  the server's errors (every 10 s), What went wrong (Last 7 days or Last week), Put right by itself with Undo,
  Bandwidth (every 3 s: Now, Streams now, Today, Last 7 days, Speed tests, Now, Recent, Per day) and Speed (Refresh,
  Start again, Export), from the same answers as today's page; Tailscale's direct-or-relayed panel stays on today's
  page (a link). **Profiles & server** (0.2.250, `app/admin/profiles.tsx`, `/admin`; the card's Profiles & server
  opens it), its first piece: the profiles (Reset password, Rename, Make or Remove admin, Delete after asking), Add a
  profile, and the server (versions, disk, yt-dlp's Check now, Encore's Update now, a way to Server stats). Its
  second piece (0.2.251): each profile's Encore TV (Movies & shows, Anime, Only admins change their addon, More
  addons; `ProfileTv`) and **Server settings** (`app/admin/settings.tsx`: the new features, the addon addresses,
  TMDB, Trakt, AniList and a reverse proxy; a key never shown, only "Set · ends in …", with Clear after asking and
  Test). Its third (0.2.252, `app/admin/addons.tsx`): a profile's own addons set up by an admin (Set up addon…, Add
  or change addon… beside theirs or in their place, Remove one or all after asking; the link read once, never shown)
  and One addon for several profiles (tick them, Replace or Add, asked first). Addons for everyone (0.2.266, N36,
  `app/admin/everyone-addons.tsx` on `/api/admin/tv/addons`): add a Stremio addon by its link (off for everyone, or
  on for everyone), On for everyone / Off for everyone (the admin's list of profiles doesn't mark kids, so "on for
  all" isn't worked out: two plain buttons), Up/Down, Rename, Remove after asking; Encore's own kinds (Live TV's
  lists, Xtream) are added and set up on today's `#/admin` (the button "Today's Profiles & server").
  **More of Encore TV** (0.2.232, N25): beside it, for anyone but a kids profile, a card (`encore-more`) with Your
  other settings first (today's `#/account`, 0.2.237: everything the new look's Account doesn't have yet), New
  for you (its own page since 0.2.247) and Pair with another profile's TV (`#/pair`; not in the app on a TV); with a
  Real-Debrid key, Your Real-Debrid too (`#/debrid`; 0.2.234, N27: the key and Get it ready stay on today's page);
  and the screens open on the profile (`/api/tv/screens`), each with Remote, today's `#/remote/<id>` (0.2.235, N28).
  **New for you** (0.2.247, N25's other option, `lib/encore/alerts.ts`, `app/alerts/page.tsx`): a bell in the
  navigation (after Activity; not on a kids profile) with a dot while anything is unread (`/api/tv/alerts`, asked on
  opening and every 30 minutes), and its page (`/alerts`): the week's alerts, newest first, the new ones marked;
  looking clears the dot (`/api/tv/alerts/seen` with the server's `now`). Each opens where today's page opens it
  (its `link` on today's page: an episode in today's player, a video on its watch page), N33.
  **The Calendar** (0.2.249, i4, `lib/encore/calendar.ts`): their Calendar page, in the navigation, from the
  shows you follow: each episode on the day it's out, watched or not (`GET /api/tv/addon/calendar?from=&to=`, up to
  62 days, `api_tv_addon_calendar` in tv.py: the same show pages New episodes reads). Since 0.2.256 (N34, the
  owner's pick) also each anime you're Watching's next episode at AniList's airing time, as the Kitsu show the new
  look opens an anime as (one with no Kitsu id known isn't shown), and your Remind me's: a show's or an anime's
  episode (`calendar_more`). Since 0.2.258 (N39, the owner: yes) a Live TV programme you're reminded of too, at its
  start (`kind: "programme"`, `programme:<channel>:<start>`), shown as an episode of its channel so it opens the
  channel's page (`programmeEntry` in the fork's calendar.ts). No movies on it.
  **Cast to a screen** (0.2.276, i5, the owner's pick, `features/screens/screens.tsx`): a Cast item in the navigation
  (after New for you; not on a kids profile) opens a window with your open screens (`GET /api/tv/screens`, the same
  list as today's cast button: a TV, or a phone or computer with Use this device as a screen on) and what each
  plays; picking one opens its remote (0.2.280, below). No "Play this on…" yet. With none open it says how to add one. Since 0.2.347 the new look is a screen itself (`lib/encore/screen.ts`, under today's id and name for the device): a phone's Play goes, in the app, through today's page (`#/from-phone`), in a browser to the new look's player; the remote's arrows, OK and Back move about it. Since 0.2.348 Type with your phone too: a box with the focus there opens one on the phone's remote, and what's typed fills it (Enter as its Enter; with none open, Search opens).
  **Home as YouTube-forward as today's** (0.2.282, the owner's i7, reversing my N4 default that left YouTube off
  Home; `lib/encore/home.ts`, `features/home/encore-rows.tsx`, `app/home/page.tsx`): in Encore's build Home has today's
  rows (`HomeRows` in web-tv/app.js), in the profile's Edit Home order and choices (settings `tv_home`, the same
  merge as today's `HomeRows.list`; a row whose feature is off for the profile left out): the Spotlight is the hero
  (hidden with it), Continue watching with YouTube's (`/api/tv/continue`, newest first, 16), Live now and Coming up
  live (`/api/tv/live-now`), New from your subscriptions (`/api/tv/feed`, 48), For you (`/api/tv/recommended`, 30),
  Watch later (`/api/tv/later`, 30), New for you (the newest six alerts, opening where today's page opens them),
  New episodes and Pick back up? (cards like Continue watching's, playing from the row), Coming this week (their
  Upcoming), Your list (want to watch and watching, watching first) and Anime: plan to watch; then the new look's own
  Live TV row and the addon's rows. A video plays from its card, as on today's Home. See all opens Discover's
  YouTube list or Your list. An addon with no catalogs leaves no message on Home (it was "still being built… Back to Encore
  TV"): Home looks as it will (the owner, ~20:45: "make the homepage the way it would look. Move 'back to encore'
  under 'you'"); Back to Encore TV (`leaveNewLook`) is in the phone's You menu (`menuItems` in `layout.tsx`), and in
  the app in Settings → Account as before.
  **Edit Home in the new look** (0.2.283, i7 part 2, `features/home/edit-home.tsx`): a button at the bottom of Home
  opens today's Edit Home (`HomeRows.edit`) in a window: each row with Up, Down and Shown / Hidden, the focus following
  the row you move; Done saves `tv_home` for the profile (the same list today's page saves: either page's change shows
  in both), Back to the usual rows saves an empty list.
  **A YouTube tab and Search's pills in the new look** (0.2.284, i7 part 3, `components/shell/layout.tsx`,
  `app/search/page.tsx`): YouTube is a tab of its own right after Home (on the phone's bar too), opening Discover's
  YouTube library on From your subscriptions; Discover isn't marked as where you are while on it. Search has two pills,
  Movies and shows | YouTube, a press apart with the term kept: never one mixed search (N31). Neither is on a kids
  profile, whose channels are on its Home.
  **A screen's remote in the new look** (0.2.280, the owner's N47: "I like Encore's, just change the appearance";
  `features/screens/remote.tsx`): today's remote (`renderRemote`, screens.js `wireRemote`) in the new look's style, a
  drawer (`RemoteHost` in the layout, `openRemote(screen)` from Cast to a screen): what the screen plays and where
  (its picture, the seek bar with SponsorBlock's marks), Previous, −10, Play/Pause, +10, Next, its volume, the arrows,
  OK and Back, Audio and Subtitles (its tracks to pick when the screen lists them, else opened there), Type on the
  screen, Sleep, Reconnect, Continue here (stops it there and opens its page in the new look, where Resume picks up),
  Leave it playing and Stop casting. It follows the screen over `/api/tv/screens/<id>/watch` (hello every 4 minutes,
  reconnecting for 2) and sends the same commands as today's through `/command`. tv_web_test "A screen's remote in
  the new look".
  **The new look in the app** (0.2.278, the owner's N48: "a test mode first", then a toggle): per device, off until
  turned on. In the Encore TV app, today's Account → App & updates has Encore TV's new look → Try it (a browser keeps
  its plain Try it link): it sets `localStorage` `encore.newLook` and `encore.next.appPlayer` on that device and opens
  `/next/`; from then on the app opens there (today's page, as it starts at Home: `NewLook` in web-tv/app.js, after
  Who's watching? when that's asked, never for a session the PIN lock has locked) and Account's row says Turn off.
  Today's player, a link, a remote and the admin's pages still open on today's page (the new look sends them there,
  Back returns). The bridge (`lib/encore/app-engine.ts`, `hosts/encore-app.ts`) is on with it: their player hands
  what plays to the app's own player over the calls today's page makes (`EncoreTVAndroid.play`/`pause`/`resume`/
  `seek`/`stop`, `window.__encoreTVNative` back), so no new app version. Since 0.2.281 (the owner on an Android device: "The new look doesn't
  playback video"; the app played it out of sight) it also calls `showVideo(true)` with play, as today's page does,
  and `showVideo(false)` with stop and on a failure; the app's Back on its video (`command` `back`) goes back to the
  page before the player, and Down on a TV (`overlay`: today's panel over the video, not in the new look yet) calls
  `closeOverlay` at once. The new look's Settings → Account has The
  new look on this device (`lib/encore/new-look.ts`): Play in the app's player (off: today's player plays it, as
  before) and Back to today's Encore TV (both keys off, today's Home). Its Switch profile opened today's `#/who`
  (Who's watching? over Home; closed without switching, on to the new look again) until 0.2.279 brought Who's
  watching? into the new look (below); when the app asks it as it starts, today's page sends the device to
  `/next/?who=1` instead of asking itself (`NewLook.open(false, Who.asking())`). A locked session's 423 sends the
  new look to today's page for its number pad. Each start sent there counts as a try (`encore.newLook.tries`) until
  its layout is up and clears it; after two that never got that far (a WebView too old for it, say), today's page turns
  it off for the device and says so, rather than the app opening at a page that doesn't work, with no way back.
  tv_web_test runs it all in a pretend app; a box test is the owner's.
  **The year's recap** (0.2.233, N26): while it's out (`recap` in `/api/me`, 1 Dec – 31 Jan), Activity has
  "Your <year>" (`encore-recap`), opening today's `#/recap`; a kids profile too. No banner on the new look's Home.
  **A kids profile** (0.2.227, N21): the new look offers only what Encore's kids gate (`kids.ALLOW`) lets through.
  `setKidsProfile` (from `kid` in `/api/me`, `session.ts`) makes `encoreUnmarked` true for everything but a channel
  (no heart, no watched marks), `remindable` false, and the router answers `/Encore/List` and `/Encore/Follows` 403
  when the server refuses them, so a title's menu leaves Your list and Follow out; Live TV's remind on a later
  programme says reminders aren't on a kids profile. The server already filters every list to the kid's level; the
  kids profile's own Home, bedtime and Leave (with the PIN) stay on today's page. The new look's Account (0.2.228, N22)
  has Leave the kids profile in place of Sign out: it opens today's `#/account`, whose PIN pad takes the device back;
  `useCanSwitch` was false for a kid, so no Switch profile there or in the rail (since 0.2.279 it is there, below).
  **Since 0.2.242** (the owner's answer to N21 on the step 4 page, 2026-12-12): a kids profile opening `/next/` goes to
  today's page (`adopt` in `session.ts`) until the new look's kids piece is whole; the code above stays for then.
  **Since 0.2.273 the kids piece is whole** (the briefing's default, 2026-12-12), so a kids profile stays in `/next/`
  (`features/kids/kids.tsx` in the fork): its own Home (`KidsHome` in `app/home/page.tsx`: "Hi, <name>", Continue
  watching, Your channels from `/api/tv/feed`, then `/api/kids/home`'s Movies and Shows; "<grown-up> can pick
  channels for you" when it has none); the bedtime cover (`BedtimeHost` in the layout: `encore()` in `api.ts` sends
  `encore-bedtime` when a start is refused with "It's bedtime…"; ask for 15, 30 or 60 more minutes, or the grown-up's
  PIN for 30; it goes when `/api/kids/status` says bedtime's over); Ask to watch under a search's results
  (`AskToWatch`: the titles Encore leaves in as `{"type": "locked"}`, on the grown-up's phone or their PIN here:
  allowed for today); and Account's Leave the kids profile opens its own PIN pad (`LeaveKids`, `POST /api/kids/leave`)
  instead of today's Account. `PinPad` takes a remote's or a keyboard's number keys too.
  **Who's watching? in the new look** (0.2.279, the owner's N46: "I like Encore's, just change the appearance";
  `features/who/who.tsx` in the fork): today's (server/devices.py), drawn in the new look's style: the profiles
  signed in on this device and their kids profiles (`GET /api/tv/profiles`), each marked Kids, PIN, Now; Add a
  profile (`POST /api/auth/logout {switch}`, then its sign-in) when not on a kids profile; Not now (and Back, Escape);
  a PIN on the `PinPad`, titled whose PIN it takes ("<grown-up>'s PIN for <name>"), sent with
  `POST /api/tv/profiles/switch`, which loads `/next/` again as the picked profile. `WhoHost` in the layout opens it
  for Switch profile (`openWho`, from `switchUser` in `session.ts`) and for `?who=1` (the app starting). Switch
  profile shows (Settings → Account, the rail) wherever the device has more than one profile (`useCanSwitch` from
  `useWhoProfiles`), a kids profile too: leaving it takes a grown-up's PIN, as on today's page. Upstream's Who's
  watching card (Ask when the app opens) is hidden: the app asks. It also carries today's ways back for a TV locked
  to a kids profile (15 minutes out of sight, 30 unused with nothing playing: `POST /api/tv/profiles/start`) and asks
  again after four hours away on a TV with several profiles. The rail's or Account's Switch profile, an app start,
  a kid's PIN: tv_web_test "Who's watching? in the new look".
  **The grown-up's side since 0.2.274** (`features/kids/grown-up.tsx`): Settings → Account has Kids profiles
  (`KidsProfiles`: their asks with Yes / Always / No, each kid's age level, bedtimes, channels (suggested or found,
  taken off), titles allowed (taken off), devices locked to it (Unlock), What <kid> watched, Put this device in its
  profile, Lock this device to it, Remove; Add a kids profile once there's a PIN); `KidAsksHost` in the layout is a
  bar at the bottom of every page while one of their kids' asks waits (`/api/kids/asks` every 20 s); a movie's or a
  show's page has Allow for kids (`AllowForKids`, `kids` in `/api/me`, kept by `setKidsOf` in map.ts).
  tv_web_test opens each of the new look's pages on a kids profile and checks none fails on what Encore's kids gate
  refuses; the Calendar did (`/api/tv/addon/calendar`, 403), so `kids.ALLOW` lets a kids profile read its own: its
  follows, Remind me's and anime list, each reached through the checks.
- **Served** by `serve_tv_static`: `/next/` and `/next` are its `index.html` (`no-cache`), files under `static/` are
  kept for good (`immutable`: their names change with each build), anything missing or outside the folder is 404.
  The old page's service worker leaves `/next/` alone.
- **Shipped** in git, not inside the installer (about 11 MB): the installer copies `web-tv/next` and
  `web-tv/next-source` from the checkout it's in (`beside` in tools/build_installer.py), and `tools/update.sh` runs
  it from there.
- **The licence:** Encore is AGPL-3.0 from 0.2.213 (`LICENSE`, `NOTICE`). Anyone signed in can download its source
  (`GET /api/source`: the files the server runs, without data, `.env` or the built new look, plus the new look's
  changes to AIOStreams as `web-tv/next-source/encore-web.diff`): Account → App & updates → Source code, and the new
  look's Settings → About.
- **Tests:** tv_smoke_test ("the new look at /next/", its caching, 404s, the worker, the source), tv_web_test (Try it
  from Account, signed in as you, Encore's coral and logo, Back to Encore TV, no page errors; with the test addon:
  Home's rows, a row as a library, a show's seasons and episodes, a movie's cast, a person, the heart and Your list, search,
  Play opening today's player).

## Discover that picks for you (0.3.4, the owner's Discover page)

The owner (2026-12-21): "an option to pull a random movie based on the search or based on no search and just a
recommendation … right now you have to change the filters, and then I don't think they filter right"; the decisions
page CyWdJxDquKR2N9f5YC7KLJ (memory `discover-page-2026-12-21`), then "don't make it clunky to navigate on the remote.
That's very important". Only in the new look; none of it for a kids profile (`picksOffered()`; the routes aren't in
`kids.ALLOW`).

- **Filters that filter right** (`tmdb.discover`, `tv.discover_args`/`discover_page`): a floor of 20 votes on every
  sort (f1), nothing not out yet (f2), shows without talk, news, soaps and reality unless the "talky" chip is on (f3,
  `TALKY`), a short page filled from TMDB's next ones, up to 3 (f4; the answer's `page` is the last one used, `next`
  the one to ask for), Horror/Thriller/Romance as TMDB keywords for shows (f5), no episode length (f6).
- **Discover's two views** (`?tview=foryou|browse`; Browse when anything is set): the remote starts on Surprise me
  (`data-nav-start` on the modes row), For you · Browse beside it. For you is rows only (`features/discover/
  for-you.tsx`; `GET /api/tv/addon/discover/rows`): For you (the taste builder's card first for a fresh profile),
  Because you watched X (up to 2), Trending this week, New on your services, Start something new (OK plays S1E1).
  Browse: one row of the 7 moods (`picks.MOODS`, `GET /api/tv/addon/moods`) with Filters (n) first, which opens every
  control in a side panel (Back closes it); the summary as one line that isn't focusable; the grid.
- **Surprise me** (`server/picks.py` `surprise`, `GET /api/tv/addon/surprise`; page `/surprise`, `features/discover/
  surprise.tsx`): three picks, a safe bet, a stretch and a wildcard, each one the profile's addons have a version of
  (s4; a few asked at once, `READY_CHECKS`; a slot that found nothing takes a spare another found). From nothing: For
  you, then popular (s2); from Discover: its own question; from a search: a person's titles, a title's More like this,
  or the words as TMDB keywords (s5); Anime its own. Film · Show · Either and the time (45 min / 2 h) kept on the
  device (`encore.surprise`), With… another profile on this TV's Who's watching? (Watch together), Three more
  (`seen=`), Not for me under each. Reached from Discover, Home's For you row (its first tile), Search ("Surprise me
  from this") and Anime's header: one press each.
- **Not for me** (r2): the hold-OK menu and Surprise me; `POST /api/tv/hidden {title}` hides it everywhere (Discover,
  Surprise, For you, rows), teaches For you (`titlerecs` dislikes), and is listed in Hidden → Movies and shows.
- **Taste** (`tv_taste` in store.py; `GET`/`POST /api/tv/addon/taste`): the taste builder (`/taste`, five answers a
  poster, 10 to finish) and Did you like it? at a film's end credits (r3: `next-episode.tsx`, films of 20 min or more
  not yet answered, at the outro or the last 6%; in the TV app's player a third button on `UpNextCard.kt`, `also`,
  from app 1.0.204: an older app shows Liked it and Close). Shows keep their next- or last-episode card.

## How playback works

1. `/api/tv/play/<id>?caps=…`: the device says which codecs it decodes **in hardware** and up to what size
   (its screen): the page with `mediaCapabilities` (`powerEfficient`), the app with Android's decoder list (step 3;
   older apps send nothing = H.264). The server asks yt-dlp once (cached until the links expire), keeps a ladder
   per codec (H.264 MP4 up to 1080p60, VP9 WebM and AV1 MP4 up to 4K60, SDR only) and AAC + Opus, picks the codec
   giving the biggest picture (AV1 > VP9 > H.264 on a tie), reads each stream's first 16 KB to find its index
   (MP4 `sidx` or WebM Cues), and answers with a plan: `dash` (a manifest of that one codec) or `progressive`
   (YouTube's muxed copy, or a video downloaded to the server, which plays from disk with no YouTube lookup).
2. The manifest lists only server addresses (`/api/tv/media/<id>/<itag>`), relayed by the music
   app's `relay()`: byte ranges, chunking, and a fresh lookup if YouTube's link expires mid-video.
3. Browsers play it with shaka-player (never above the player's size, `abr.restrictToElementSize`) under the
   page's own controls; the Android app with ExoPlayer (same manifest).
4. Background: on a phone browser with the screen off, the page switches to the audio stream. In the
   app, the video track is switched off when the app is out of sight (nothing downloaded for it);
   picture-in-picture when leaving the app on a phone.
5. While the next video, movie or episode is looked up and starts, a **loading cover** stands in for black (or the
   last video still playing): its thumbnail, blurred and dimmed, its title, a spinner and what's happening ("Looking
   it up…", "Asking your addon…", "Starting…"). Meanwhile the video before fades out over about a second and pauses
   (its place saved). The page's player draws it (`Player`'s `Cover`, `#stage-cover`). The app draws its own over
   its video (`LoadingCover.kt`, `loading(json)` and `fadeOut(ms)` on the bridge; older apps: as before) and takes
   it away at the new video's first picture. A failure or Stop takes it away too.

## Decisions

- **Not Kotlin Multiplatform.** The server has to exist anyway (CORS, IP-bound stream links), and the
  reference is Python + plain JS; KMP would have meant rewriting most of it.
- **yt-dlp only**, not copied and not NewPipe (GPL-3.0, JVM-only). Related videos are read from
  YouTube's `next` response with yt-dlp's own item readers (`_extract_lockup_view_model`,
  `_extract_video`): private methods, but maintained upstream; failures only empty the "Up next" list.
- **Subscriptions: both lists.** Encore's own (on your server, new videos from each channel's public RSS
  feed, no sign-in needed) plus, when the profile is signed in to YouTube, YouTube's own channel list
  (`feed/channels`) and subscriptions feed, shown together. Subscribe/unsubscribe in Encore TV only changes
  Encore's list; channels followed on YouTube are managed on YouTube.
- **Channels:** newest (YouTube's order, by upload date), popular (YouTube's "popular uploads" list,
  `UULP…`; if YouTube won't give it, that page sorted by views), oldest (the whole uploads list `UU…`,
  reversed, cached 6 h; up to 5000 videos), search inside the channel, 60 at a time with "Load more".
  Lists only carry "3 days ago": yt-dlp's `approximate_date` keeps that as the upload date.
- **For you (recommendations):** YouTube's own picks for a signed-in profile (`:ytrec`, its home feed) mixed
  two-to-one with picks built here (`tv.rank`): the "Up next" lists of your 15 most recent and liked videos
  (likes count double, older ones fade), scored by how often and how high a video appears, with a boost for
  channels you follow. Shorts, anything in your history and anything marked "Not interested" (a video or a
  whole channel, `tv_hidden`, undoable, managed on the Hidden page) are left out when the page is served.
  The mix is cached 15 minutes per profile (Refresh rebuilds it).
- **TV box and app extras (Android app, step 3 of the plan):** `Decoders.kt` lists the hardware video decoders
  (Android 10+ says so; older: not Google's software ones) up to the TV panel's real size (`Display.supportedModes`)
  for `?caps=`, and ExoPlayer is limited to hardware video decoders when one exists. The player's settings gear opens Quality (`QualityMenu.kt`; the page's drop-down is only for older apps). `SeekExtras.kt` draws chapter
  gaps and SponsorBlock ranges over Media3's own time bar (its geometry copied from DefaultTimeBar 1.8.0) and shows
  preview pictures while scrubbing. Remote with the controls hidden: ←/→ seek with the preview (10 s, 30 s, 60 s
  steps the longer you hold; one seek on release), ↑ shows the controls (chapters: their Chapters button, both styles), 0-9, channel up/down. `PlaybackService` pauses when
  the TV is switched off (screen off / HDMI audio gone / display off broadcasts, TV boxes only, Account toggle);
  boxes that don't notice the TV's power can't know. Voice search: the remote's search key or the mic button →
  Android's speech prompt (no microphone permission) → the search page.
- **Speed:** Home draws Continue watching and Live now at once and the subscriptions feed when it comes. Feeds
  (RSS per channel, YouTube's subscriptions feed, the For you mix) are `swr`: fresh for a while, then the last
  answer at once while a new one is fetched behind (only when someone looks). A video's details and its play
  plan are asked for together; each file's header/index ranges are kept per file (lmt + size) across lookups.
  `POST /api/tv/prefetch/<id>` looks a video up ahead (a tile focused ~1 s on a TV or pointed at ~0.5 s, and the
  next video 30 s before the end): one at a time per profile, 10 per 10 minutes. The server log has
  "tv start <id>: YouTube lookup Xs, manifest Ys" for every video's first plan.
- **Dead connections (phones on the move):** the app's loads give up after 20 s (not 60) and `PlaybackService`
  starts loading again from the same spot when a playing video is stuck loading for 12 s, when the network
  changes while it loads, or on play after the network changed during a pause. The page reports those (and
  its own 15 s stalls) to Server stats.
- **Watching on a TV with the remote (app):** Down shows the controls, goes on through them (a plain
  focus search can miss the settings button: MainActivity picks it by hand), and from their bottom row
  opens the panel (Up next). Holding OK on a video opens its menu (Play next, queue, Watch later,
  playlist, channel, Not interested, Don't recommend the channel); the app tells the page when OK is
  held (`command: hold`), as some WebViews keep OK's keydown back. Not interested / Don't recommend
  (`/api/tv/hidden`) also leave Up next (`/api/tv/related` filters them) and what For you is built from.
- **Up next leaves out what you've seen (0.2.67):** a video counts as seen when it was watched to **85%** or more, or was started and
  isn't in progress any more (finished, or left within the first 30 s: `tv_positions` keeps only 30 s .. the last 20 s, so those
  are known only from the history). One rule, `seen_ids()` in `tv.py`: `/api/tv/seen` gives the ids, and `/api/tv/related` marks its
  items `"watched": true` (copies: the cached lists are shared between profiles). The page (`Player.related/ahead`, the `Seen` set,
  loaded at start and again when a watch page or the TV panel opens) leaves them out of **every** part of Up next: the suggestions
  and the list you started from (a For you row, a channel), also for what plays next. What you queued yourself (Play next, Add to
  queue) is never left out. A "Hide watched" switch (on by default; per profile, kept on this device) sits by Shuffle, and a note
  under the list says how many are hidden, with Show. Not done: opening a video from the History page leaves its own list's
  watched videos out too (turn the switch off there).
- **The apps open their own site's links (0.2.70):** a link made by Share ("Encore TV link", `https://<your TV site>/#/watch/<id>`) now
  opens in the app. The manifest can only name addresses known at build time, so each app has **`app/app-links.txt`** (one host
  name per line, two at most; here `encore-tv.van-buri.ts.net` for Encore TV and `encore.van-buri.ts.net` for Encore): Gradle
  writes them into an `autoVerify` intent filter (`manifestPlaceholders appLinkHost1/2`; none: `app-links.invalid`). The server's
  `/.well-known/assetlinks.json` (both sites) now carries `delegate_permission/common.handle_all_urls` next to the passkey
  relation for each app whose certificate an admin's app has reported (`/api/passkey/app-cert`), which is what Android checks.
  `MainActivity.ownSite`: a link whose scheme and host are the app's own server opens the page at it as it is (a link to anything
  else goes through `#/open` as before). Android must be able to fetch the assetlinks file from the internet to verify, so
  **tailnet-only sites aren't verified**: turn on Settings > Apps > Encore TV > Open by default > the link, once. If your site
  name changes, edit `app-links.txt` and build again.
- **Share a video (0.2.69):** a Share button on the watch page and "Share…" in the long-press menu (not on TV boxes: nothing
  there to share to). It opens a sheet: **YouTube link** (`https://youtu.be/<id>`), **Encore TV link** (`<this site>/#/watch/<id>`:
  opens for anyone with an account on the server, who signs in first), and, when that video is playing past 5 s, both again
  **at m:ss** (`?t=<seconds>`). `doShare`: in the app, `EncoreTVAndroid.share({title, text})` opens Android's share sheet
  (`MainActivity.share`, leaving Encore TV itself out of the list); in a browser `navigator.share`, else the link is copied.
  The text is the title, a line break and the link (so chat apps preview YouTube's). Encore (music) has no Share yet.
- **Opening YouTube links from other apps (0.2.68):** Encore TV registers for `youtu.be/…` and `youtube.com`'s `/watch`, `/shorts`,
  `/live`, `/embed`, `/playlist`, `/channel`, `/@handle`, `/c`, `/user` and `/results`, and for Share (text); Encore (music) for
  `music.youtube.com` `/watch`, `/playlist`, `/browse` and `/channel`, and for Share. The activity (`MainActivity.linkIn`) takes the
  link (VIEW's data, or the first link in SEND's text) and loads or tells the page `#/open?u=<link>`; the page (`openLink` in
  each `app.js`) reads it with `web-shared/links.js` (`YtLink.parse`) and goes to `#/watch/<id>?t=<seconds>`, a playlist or a
  channel (Encore: plays the song, or opens the album / artist / playlist); anything else: a message and Home. The activity
  marks the intent used, so turning the screen doesn't open the link again. **Android 12+ doesn't make an app the automatic
  default for a site it can't verify** (only YouTube can verify youtube.com), so Encore TV is *offered* (the "Open with" list; and
  Settings > Apps > Encore TV > Open by default > add the links), and Share works everywhere. If the YouTube app is installed
  it keeps its own links until its "Open by default" is turned off.
- **The > button was greyed out on the app's player controls (fixed in the app, needs a device check):** the native player is a
  `ForwardingPlayer` (`TVPlayer`) that adds next/previous to its available commands, because the queue is the page's. But the
  wrapped ExoPlayer tells its listeners *its own* commands whenever they change, and with one video loaded it has no next item, so
  the session (and through it the controls, a `MediaController`) heard "no next" and greyed the button, while previous stayed
  (a single item can always seek back). `TVPlayer` now re-announces its own commands after the wrapped player's (a listener kept
  last on the wrapped player). Not testable from the cloud (no SDK, no device): CI compiles it, the owner checks that > is lit.
- **Shuffle (Up next) mixes the list you started from too (0.2.67):** before, only the suggestions were mixed, while the row you
  started from (shown first, and played first) stayed in order, so Shuffle looked like it did nothing. `queueOrder` keeps the
  first order to put back when it's turned off.
  Browsing while it plays: the corner shows the video's picture (the app draws the video itself),
  Down past the page reaches it, and the side menu has "Playing". Right from the side menu goes to the
  page's first videos (the search box first only on Search).
- **Player controls (app, Account → Player):** "Standard" (Media3's) or "Big, near the bar"
  (SmartTube-like, `ControlsStyle.kt`, while the video fills the screen): title and channel line,
  play / previous / next / search, the bar, then channel, like, Watch later, Up next, more and quality,
  time on the right and a clock. Media3's own views are moved, so the bar keeps chapters, SponsorBlock
  marks and previews. The page sends `setVideoMeta` and gets `command: action` back. "Darken the video
  under the controls": not at all / a little (default) / more.
- **Casting, more (0.2.34):** every device's player says what it plays (`POST /api/tv/playing`, every
  30 s and on each change); screens' entries carry it (`now`), so "Play on" lists each TV with what it's
  playing. The cast button at the top (phones, computers) picks a TV first: while casting, any video
  opened is sent there (the watch page sends it and opens the remote; "Continue here" plays here).
  A TV remembers what it was doing when a phone first casts to it, and goes back to it (same video,
  same spot, paused if it was) when casting stops. The remote's bar shows SponsorBlock's parts in
  their colours. In the Android app, the phone's notification and lock screen drive the TV while
  casting (`CastRemote.kt`: the media session's player is swapped for one standing for the TV, so
  it's the same notification as for a video on the phone; buttons go to the page; the video player
  comes back when casting ends or the phone plays something). A TV already playing something: the
  phone can take over its controls (`hello`: the TV starts reporting, nothing restarts), or pause it
  (`hold`: remembered, it comes back after) and put something else on.
- **Updates and long nights (0.2.37):** the server isn't restarted for an update while a player says
  it's playing (`tv.watching_now`, from the heartbeat; the app reads a minute ahead, so its stream
  requests alone can make the server look idle). If the server goes away anyway (a restart, the
  network), the page leaves the app's video view for its message and keeps asking `/healthz` (5 s,
  doubling to 30 s, up to 30 minutes), then plays the video on from where it was. A soak run (400
  videos back to back in the TV page, tests' fake app) showed no growth in nodes, listeners or lists.
- **Server stats "watching now":** devices whose player said "playing" in the last 75 s (per device,
  so two on one profile count two), "paused" apart; older pages fall back to their stream requests.
- **Back closes the search suggestions (0.2.51):** while a suggestion list is open the page tells the
  app (`backWanted(true)`), and the app sends Back to the page instead of going back or leaving; the
  page closes the list and moves the focus onto the results (`Search.back`). The app clears the flag
  on each page load, and the page clears it when Back finds nothing to close, so Back can't get stuck.
  Needs the app update (the page part alone does nothing in older apps).
- **Chromecast in Encore TV (0.2.50):** the phone app lists a Chromecast beside the screens (Cast
  button on a video, and the top Cast button to pick it first). The page runs the list (`ChromeRun`):
  each video goes as a signed manifest link (`/api/cast/link`, `kind: video`: H.264 up to 1080p, AAC),
  the Chromecast's position comes back once a second, and when a video ends the next one in your queue
  starts; the remote page, cast bar, Continue here and Stop casting work as for a screen. The page must
  stay open (the app in the background may not move on to the next video), there are no subtitles or
  SponsorBlock skipping on the Chromecast, and live streams can't be cast. The Android side is
  `Chromecast.kt` (Google's Cast framework, the Default Media Receiver, a device chooser dialog;
  needs Google Play services). Untried on a real Chromecast: only the page logic is tested (with a
  fake app) and the Kotlin compiled.
- **Casting in the music app (0.2.49):** two ways, both from the Cast button on the player (and
  "Play on a screen…" in a song's menu).
  *Screens*, the same as Encore TV's, no Chromecast: a device signed in to the profile with Account →
  "Use this device as a screen" (on by default on a TV box) listens (`/api/screens/events`, the same
  `Screens` registry, tagged `app: music` so each app lists only its own); a phone sends it a song and
  the queue from there (`castToScreen`), the screen plays them by itself, reports where it is every 5 s
  while driven, and the phone becomes its remote (a bar on every page, `#/remote/<id>`: seek,
  previous/next, shuffle, repeat, volume, Continue here, Reconnect; the staying-in-touch rules of
  0.2.42 apply). A screen that was playing something goes back to it afterwards.
  *Chromecast*, in the Android apps only (the page talks to the app through `window.Encore*.cast*`,
  `cast.js`): the audio goes as a signed link (`/api/cast/link`, below) and the page's `AudioOut`
  wrapper around the player makes the Chromecast look like the audio element, so the seek bar, Next and
  the queue work as always. Browsers aren't offered it (no Google script is loaded into the page).
  *Signed cast links*: `/api/cast/<profile>.<video>.<expires>.<signature>/...` (8 h, one song or
  video of one profile, per process): no cookie, CORS and `Cross-Origin-Resource-Policy: cross-origin`
  for the Chromecast, the audio, or an Encore TV manifest (H.264 ≤ 1080p, AAC, no subtitles) and its
  pieces re-pointed through the same prefix. Live streams can't be cast yet.
- **The corner player in the app (0.2.84):** browsing with a video playing, the app draws the video itself, live,
  where the page's corner player shows its picture: the page sends that box (`videoCorner`, in its own pixels with
  its width and height; `null` while a menu is open, on the watch page or with nothing playing) and the app moves the
  `PlayerView` over the page there (not focusable; a tap opens the video). Reaching it with the remote: hold
  Play/Pause while browsing (a press still pauses or plays, on key up), Right past the end of a row (or Down past
  the bottom), or Left from the side menu: Back to the video, Pause, Next, Stop (nothing plays).
- **Text boxes with the remote (0.2.84):** in remote mode (Encore TV's `SpatialNav`, and Encore's `TvBox` on a TV
  box) every text box on every page is read-only until OK (or a tap) on it, so moving down a page (Account, Profiles
  & server) never brings up the keyboard: OK makes it writable and asks the app for the keyboard (`showKeyboard` in
  both apps' bridges; a browser: focus again). Moving off it makes it read-only again; left/right on a read-only box
  move on instead of along its text. One implementation for both: `web-shared/textlock.js`.
- **Encore (music) on a TV box (0.2.48):** the music app has the TV app's launcher entry (leanback
  category and banner), its setup screen (servers found on the home network, port 8080, as buttons,
  and an on-screen keyboard for the remote) and `isTV()` in its bridge. The music page then runs
  `TvBox`: 960 × 540 scaled to the screen, arrow keys move to the nearest thing (the same rule as
  Encore TV's `SpatialNav`; a menu or the full-screen player keeps the arrows to itself; on a slider
  left/right change it), OK opens, the player's own arrow shortcuts (volume, seeking) are off, and
  the sign-in shows a code to enter on a phone (Account → Sign in a TV, the same server calls as Encore
  TV). Media keys reach the player through the app's media session. Not tried on a real TV box.
- **Passkeys (0.2.47):** WebAuthn in `server/webauthn.py` (standard library only: CBOR, ES256 and RS256
  checks; `tests/test_webauthn.py` checks it against the `cryptography` package). One passkey per
  device and address (`rp id` = the page's host, so music and Encore TV have their own). Sign-in
  uses discoverable credentials, user verification is required, a counter that goes back means
  "copied" and is refused, a failed one answers 403 (a 401 would make the page think it was signed
  out). Android apps use Credential Manager (`Passkeys.kt`) through the bridge (`passkeyCreate`
  / `passkeyGet`, answers by `window.__passkeyDone`); Android checks the app against the
  server's `/.well-known/assetlinks.json`, which lists the certificates admins' apps report
  (`/api/passkey/app-cert`, table `app_certs`), and the answer's origin is
  `android:apk-key-hash:...` of that certificate. Untried on a real phone: Android caches the
  assetlinks file, so the first passkey can take a few minutes after the first admin sign-in.
- **App lock (0.2.47):** `AppLock.kt` in both apps: a cover and the system's prompt (fingerprint,
  face or screen lock) at start and after 30 s away; off by default, not on TV boxes, and turning
  it on is tried first. Playback carries on under the cover.
- **Themes (0.2.46):** Account → Appearance has Encore's themes (`theme.js`, a copy of web/'s) and,
  off TVs, three colours of your own. Encore TV has its own address, so its choice is its own
  (kept per device, `theme` in localStorage); on a TV remote only the themes (no colour pickers).
- **Search suggestions with the remote (0.2.44):** Down from a search box goes into its suggestions
  (handled by `Search`, before `SpatialNav`, which would jump past the list), Up/Down along them,
  Up from the first back to the box; the list only closes when the focus leaves both.
- **Back on TV (0.2.43):** on TV boxes and in the app, a video opened from another video's page
  (Up next, autoplay, a cast) replaces it in the history (`toWatch`, and a click handler for
  `#/watch/` links), so Back leaves to where you came from instead of going through every video.
  Browsers elsewhere keep the usual history.
- **Up next panel drawn once (0.2.43):** the panel shows the Up next the watch page already has at
  once (the row's height kept by `.tv-ov-sec`), asks again quietly and redraws only if the list
  changed and you haven't moved; the same list again keeps its shuffled order. The app hides its
  controls without their slide-out animation as the panel comes up.
- **Staying the TV's remote (0.2.42):** a screen only reports what it plays for 10 minutes after
  a phone's last command, so the phone sends `hello` when its watch stream opens, every 4 minutes,
  and when it comes back to the foreground: the remote never drifts (paused or resumed on the TV
  itself shows on the phone). When the screen's connection drops or is replaced (a network blip,
  the page reconnecting), the server's watch stream follows the new one for up to
  `TV_SCREEN_GRACE` (30 s) instead of saying "gone"; the phone then keeps looking for 2 minutes
  ("Reconnecting to …" on the cast bar and remote) before casting ends. The remote's Reconnect
  button does the same by hand; nothing on the TV is touched.
- **Captions drawn by the page (0.2.41):** the browser player draws captions itself (`#cc-layer`
  over the video, from the showing text track's active cues), not the browser: `::cue` styling is
  patchy across browsers and doesn't reach a pop-out window. The browser's own drawing is hidden
  (`::-webkit-media-text-track-container`, transparent `::cue` elsewhere). The size follows the
  picture's height (4.5 % at Normal); bottom captions move up over the controls.
- **Pop-out window (0.2.41, Chrome and Edge on computers):** the player's picture-in-picture button
  moves the whole `#stage` (video, captions, controls) into a Document Picture-in-Picture window
  (`Pop`); the page's styles are copied in as rules, keys are passed on to the page, `$` also looks
  in that window, and menus and toasts open there. The watch page says where the video went (a
  click brings it back), browsing leaves it there, stopping closes it. Other browsers: their own
  picture-in-picture (only the video).
- **The CC button (0.2.40):** both players' CC button opens its own list (not Media3's, not the gear
  any more): Off, the video's captions, Caption style… (the same settings as Account, in the player;
  over the video on a TV, below it on a phone) and Move captions… (a sample caption over the picture:
  drag it, or move it with the remote's arrows; OK keeps it: `pos: custom` with `x`, `y`, the
  caption's middle as fractions of the picture; the app tells the page `ccpos`).
- **How captions look (0.2.39, Account → Captions, per device, `tv.cc`):** where (bottom middle by
  default, top middle, or where the video's file puts them: YouTube's often say the left edge),
  size, font, text colour, outline (none, outline, drop shadow, raised, depressed) and its colour,
  background colour and opacity, with a preview. The page's player: drawn by the page (0.2.41, above); the app's: `setCaptionStyle` → `CaptionLook.kt` (Media3's
  CaptionStyleCompat; each set of cues re-placed right after the player view draws it).
- **Player controls everywhere (0.2.38):** the Standard controls (the app's and the browser's) have a
  More button listing every option the Big ones show as buttons. The browser player has the same
  Standard / Big choice (Account → Player, kept per device, `tv.ctlStyle`): Big applies in full
  screen; menus and toasts move into the full-screen element while it's up. On a phone (app) the
  panel-only buttons (Queue, About, Comments) scroll to those parts of the watch page instead, and
  the Big layout is tighter (a phone sideways has ~330 dp of height).
- **More player buttons (app, Big controls):** top row: play, previous, next, Repeat (this video,
  the player's repeat-one), Shuffle (Up next in a random order; the page's `Player.shuffle`, also a
  button by Up next on the watch page), Picture-in-picture (where the device has it), Screen off (black
  over everything, sound on; any button brings it back), Sound only (`PlayerLink.chooseAudioOnly`: the
  video track off, kept for the next videos), Search. Bottom row: channel, like, Watch later, Save to
  playlist, Queue, About, Comments, Up next, more, captions (Media3's CC button), quality. Queue /
  About / Comments are views of the TV panel (`Overlay.show(mode)`; tabs in it too). Live chat: not yet.
- **Captions:** `ytv.captions` keeps YouTube's WebVTT addresses on the server (people's captions, then
  the automatic ones in the video's language, and English); the manifest lists them as text
  AdaptationSets (`/api/tv/captions/<id>/<n>.vtt`, relayed, kept an hour), so the app's CC button and
  the browser player's gear (Captions) both offer them; off until picked.
- **SponsorBlock skips without a stall:** 25 s before a segment it may skip (auto or button), the page asks
  `POST /api/tv/warm/<id> {t: end}`; the server reads that format's index (sidx or Cues: `dash.segments`,
  kept per file), and fetches the piece of the video and audio the profile is playing now that covers `t`
  (and the next one when `t` is near its end) into memory (`app.WARM`: at most 24 MB a piece, 128 MB in
  all, 2 minutes; `WARM_MB`, `WARM_PIECE_MB`). The relay answers a range starting inside a piece from there,
  even while it is still arriving, then carries on from YouTube. 6 a minute per profile.
- **TV boxes with no keyboard (first run, signing in):** the app's setup screen asks every address on the
  box's home network (/24) for `/healthz` on port 8082 (`Lan.kt`, 48 at a time, 0.7 s each) and shows each
  Encore TV it finds as a button. Many TV boxes never bring up their keyboard on this screen, so on TVs it has its own keys (a-z, 0-9, `.-:/`, `https://`, `encore-tv.`, `.ts.net`, `.com`, ⌫), driven with the remote. The sign-in page on
  a TV shows a code first (`POST /api/auth/tv-code`, 8 letters, 10 minutes, in memory); someone signed in
  enters it under Account → Sign in a TV (`POST /api/tv/link`: shows what's asking, then `confirm`), and the
  TV, asking `/api/auth/tv-code/check` every 3 s, gets its own session. Wrong codes count as failed logins
  (per address). Computers and phones get the code only when asked ("Sign in with a code from your phone").
- **Server stats (admins, Account → Server stats, `#/admin/stats`):** `STATS` in tv.py, in memory since start:
  who's online (any `/api/tv/` call in the last 5 minutes) and on what (user agent → "Encore TV app" / "Chrome on
  Windows"…), what each is watching (plays, position saves, open relays), video starts with their lookup and
  manifest times, problems (a video that wouldn't start, a relay that broke, and player errors the page reports
  via `POST /api/tv/report`, with whether its automatic retry fixed it), and the server's memory, CPU, disk.
  The page refreshes every 10 s while open.
- **What went wrong this week (0.2.189, §I item 17's idea; the defaults: .claude/solo-questions.md Q15):** what Server
  stats keeps above is in memory since the server started, so `server/problems.py` counts problems per day in the store
  (`problem_days`: day, kind, what, count, the last message with no addresses or keys, when; kept 60 days; written a
  minute at most after, `problems.note` → `flush`). Counted: the server's own errors (`app.record_error`, by where),
  the pages' (by where), a call to another service that failed (`timings.add` with ok false: your addon, TMDB, Trakt,
  AniList, YouTube; not the server's own requests or a device's), playback that didn't start or stopped
  (`tv.STATS.problem`, by title), and a Live TV list or guide not read (livetv.py); recordings that failed, were
  missed or came out partial are read from `tv_recordings`. Server stats → What went wrong (after Health): the last 7
  days or last week (Sunday to Saturday), by kind, each kind's 20 most with how many, on how many days, the last
  message and when (`GET /api/admin/problems`, admins). Admins get "What went wrong last week" in Alerts from Sunday to
  Tuesday when anything did (`problems.week_alert` in alerts.py; key `wrong:<sunday>`, kind `wrong`, opens Server stats).
- **HDR10 and phone sizes:** YouTube's HDR10 copies (VP9 profile 2, AV1 10-bit) are families of their own
  (`vp9hdr`, `av1hdr`, with full codecs strings: yt-dlp's aren't usable, and CICP colour properties in the MPD),
  offered only when the app says so: `Decoders.kt` lists them when the screen takes HDR10 (`Display` HDR types; on a
  box, the TV over HDMI) and a hardware decoder has the HDR10 profile. Same picture: HDR wins. Account → Picture → HDR,
  or the HDR button in the app player's gear (Quality; it replays the video from the same spot), turns it off per
  device (the page leaves those caps out). The gear's Stats shows the picture's size, the stream, its colours
  (HDR10/SDR) and whether the screen takes HDR10. HLG and Dolby Vision copies are still left out. Phones
  (app and browsers) list up to 1440p even on a 1080p screen: Auto keeps to the screen (ExoPlayer's viewport,
  shaka's restrictToElementSize), 1440p ("2K") is there to pick in Quality.
- **While watching on a TV (YouTube / SmartTube style):** the app lays the page over the video on TV boxes. ↓ while
  watching (controls hidden, or from their bottom row) makes the page see-through and the page's `Overlay` shows a
  panel: title, channel, Like / Subscribe / Watch later / Channel / More, and Up next (queue first, then related).
  Back (handed to the page, which closes its menu first) or ↑ above the buttons goes back to the video
  (`Bridge.closeOverlay`); picking a video plays it. Browsing with the remote (`SpatialNav`): Android's FocusFinder
  scoring; ↑/↓ stay on the page, ←/→ reach the side menu (and leave a search box at either end of its text); OK
  opens a video when released, held it opens the video's menu; drop-downs open a picker on OK; each page remembers
  where the focus was, so Back returns to the tile you opened, and picking a side-menu item goes into its page.
- **Continue watching, queue, Watch later** (step 4): where you stopped is kept per device (localStorage, at once)
  and on the server (`tv_positions`: on pause, when leaving a video or the page, once a minute while playing);
  the newer one wins, so a video started on the phone carries on on the TV. Under 30 s in or in the last 20 s:
  forgotten. The queue (`tv_queue`, up to 200) is played before the list you started from and "Up next". Watch later
  is Encore's own (`tv_later`) plus YouTube's (`:ytwatchlater`, signed in, read-only). Every video has a menu:
  right-click, long-press, hold OK on a remote, or the watch page's More button.
- **Live (step 5):** YouTube gives live streams as HLS; the server relays it (`/api/tv/live/…`): playlists are
  fetched afresh and every address in them rewritten to the relay, signed with a key made at start-up (so it only
  fetches addresses it wrote, never an open proxy) and keeping the file extension (players guess formats from it;
  they also ask with HEAD). Segments are passed through. Browsers: shaka (its own TS transmuxer), at the live edge,
  the bar over YouTube's ~1 hour DVR window, LIVE / "−1:20 · Go live". App: Media3 HLS.
- **Go-live (server only):** `LiveWatch` looks at the Live tab (`ytv.live_now`, one light request) of channels an
  admin records every `TV_LIVE_WATCH_MIN` (2.5) minutes and of channels an admin follows every `TV_LIVE_CHECK_MIN`
  (10), around the clock; channels only other profiles follow every `TV_LIVE_CHECK_MIN` too, but only while
  Encore TV was used in the last `TV_LIVE_IDLE_HOURS` (2; any `/api/tv/` call counts). Ten per 30-second round,
  so requests are spread out; scheduled streams are looked at more often near their start. Pages show "Live now"
  / "Coming up live" from that when they load (no polling); results older than 30 minutes aren't shown.
- **Live recording (admins only, for now):** "Record live streams" on a channel page, managed under Account → Live
  recording (quality, how many to keep, on/off, Stop). `Recorder` runs each in its own thread (not the download
  queue), `ytv.record_live`: **from the stream's very start** (0.2.204, the owner: "test that it does in fact start
  from the beginning"): yt-dlp's `live_from_start` (YouTube's pieces from `sq=0`, as far as 120 hours back; H.264 +
  AAC first), the video and sound parts put together by ffmpeg if it's stopped part-way. Only when yt-dlp can't
  (no formats from the start) and nothing was written: ffmpeg on the HLS playlist, which reaches back only as far
  as it lists (`-live_start_index -720`, about an hour; the server's log says why). MP4 when done; stops when the
  stream ends, after `TV_RECORD_MAX_HOURS` (12), on Stop, or when free disk is under `MIN_FREE_GB`. Saved to the
  server library as fmt `live-<height>-<start>`, hidden from other profiles; the newest N per channel are kept. A
  stream interrupted is picked up again as a second part on a later check (from the start again, so it has the
  first part too); one stopped by an admin isn't.
  - **Does it have the start?** `tv.start_check`: the stream's own start (yt-dlp's `release_timestamp`, `began`)
    against the file's length (ffprobe) and when it ended; the track keeps `how`, `began`, `secs`, `missed`, and
    Live recording says "From the start" or "Missed the first 1 h 12 min". Tests: tests/test_live_record.py (real
    ffmpeg on a live HLS stream served from files; yt-dlp a stand-in: YouTube itself only shows on a real one).
  - **Delete (0.2.204):** each recording on Live recording has Delete (pressed twice); `DELETE
    /api/tv/server-library/<id>?fmt=` removes that copy only (Downloads' Remove too), so a part 2 or a download of
    the same video stays. **Recordings a restart cut short** (every update restarts the server) were left in
    `videos/Live recordings/` outside the library, where nothing showed or deleted them: `Recorder.adopt_leftovers`
    puts them in the library at start ("Cut short by a restart"): yt-dlp's video and sound `.part` files put together
    first (`ytv.join_parts`, as a Stop does), a Matroska as it is (a half-made MP4 beside it goes); a video recording
    now is left alone.
- **Cast phone → TV (step 6):** not Google Cast (needs a registered receiver app); the server passes messages.
  A screen is an Encore TV page that's open and listening on one server-sent event stream (`/api/tv/screens/events`,
  a ping every 20 s): TV boxes by default, other devices if switched on (Account → Play from your phone). Only the
  same profile's devices see and drive it (the user's choice; no codes). The phone sends "play this video, from here,
  with this queue", stops its own player, and opens a remote (`#/remote/<screen>`: play/pause, ±10 s, seek, next,
  the TV box's media volume, Stop casting, Continue here). While casting, a bar on every page (`#castbar`, the `Cast`
  module: title, play/pause, stop) leads back to the remote, and is remembered on the phone (`tv.cast`) so it returns
  after a reload or the app reopening (if the screen still plays something). It listens to the screen's state while casting; the
  screen reports its state only while it's being driven (every 5 s, for 10 minutes after the last command). The app
  has to be open on the TV (the user's choice: no background connection). A screen that vanished stays listed until
  the server's next ping notices (≤ 20 s).
- **Video gestures (Android app):** double tap the left/right half to skip 10 s back/forward (keep tapping
  for more), on the watch page and full screen; Android keeps picture-in-picture taps to itself. Full screen
  only: drag on the right half for the phone's media volume, on the left for this window's brightness (back
  to normal when leaving full screen). `VideoGestures.kt`; the player's own buttons and seek bar get touches first.
- **SponsorBlock** (`server/sponsorblock.py`, `/api/tv/segments/<id>`): the server asks the public SponsorBlock
  service (`SPONSORBLOCK_URL`, default https://sponsor.ajay.app) by the first 4 characters of the video id's SHA-256,
  so it never learns which video; cached 30 minutes (2 minutes if it didn't answer, the video plays as is).
  Per profile (settings `sponsorblock`, Account page), SmartTube's defaults: sponsor, self-promotion and
  like/subscribe reminders skipped by themselves (with Undo); intro, outro, preview, filler and non-music parts
  get a Skip button; the highlight gets "Jump to highlight" for the first 10 s. Marks along the video (browser: a
  strip under it; app: the time bar's marks, at each segment's start). In the app, `PlaybackService` checks the
  position 4 times a second, so skipping works with the screen off; on a TV box, OK presses the button while
  the controls are hidden (`Sponsor.kt`). Older apps without `setSegments`: the page skips instead.
- **One codec per video, the device's hardware decoder's** (4K / 60 fps): H.264 tops out at 1080p, so 4K is VP9 or
  AV1. Players can't switch codec mid-video, so a manifest has one. No hardware decoder at all (some desktop Linux
  browsers): what plays smoothly, up to 1080p30. HDR copies are left out (needs per-display checks). Downloads stay
  H.264 MP4 up to 1080p. Real YouTube files checked: `tests/fixtures/tv/README.md`.
- **The page's own player controls** (`Controls` in app.js): quality in the settings (gear) menu, **theater mode**
  as a button (and T: the video across the page, Up next below; computers only, remembered); the browser's can't show chapters, preview pictures
  or SponsorBlock marks. Preview pictures are YouTube's storyboards (`/api/tv/storyboard/…`, through the image
  cache), fetched only while pointing at or dragging the bar; one seek on release.
- **Layouts, per device** (`Layout` in app.js, `data-layout` on `<body>`, localStorage): Automatic, Desktop, App,
  10-foot. 10-foot is drawn for 960 × 540 (what a 1080p TV box's WebView reports) and zoomed to the screen, with a
  side rail, four tiles a row and a big focus ring; TV boxes get it automatically. **Size** (0.2.153; the owner,
  2026-11-05: "the items look too big", with the big preview off): Account → Layout, under Layout, 70% to 130% in 5%
  steps, this device only (`tv.uiSize`, `Layout.size`), times that zoom (a 4K box's 2 × 0.85, say); 10-foot only (a
  browser has its own zoom). On the TV's settings cards it's a slider card (`TvCards.slide`): OK opens it in a small
  window, ← and → change it as you go (`SpatialNav`: a `.sb-slider`'s left and right), Back or Done closes it. The phone rules in style.css
  exist twice (by width, and for "App" at any width). Also (step 7): **Compact list** (small-thumbnail rows),
  **Rows** (Home's sections and library shelves
  as horizontal rows, `grid(…, {shelf: true})`, plus a For you row; images load as a row scrolls) and **Text only**
  (`img()` gives nothing to load, so no thumbnails, avatars, art or preview pictures are fetched; the player
  prefers 480p).
- **Own address, one server.** A Tailscale device has one name, so Encore TV's name comes from a second
  Tailscale container sharing the first one's network: Encore sees both as local proxies (real visitor
  addresses for lockouts), it's still one Encore process and one `docker compose up`. Separate origins mean
  separate sign-ins (same profiles); `TV_PUBLIC` is Encore TV's own public/tailnet-only switch.
- **Signing:** Encore TV's key is a GitHub secret (`tools/make_tv_key.sh`), not committed.

## Tests

`tests/test_tv.py` (fixtures in `tests/fixtures/tv/`, hand-built in yt-dlp's shapes; replace with
`python3 tools/record_tv_fixtures.py` on a machine that can reach YouTube),
`tests/tv_smoke_test.py` (server end to end), `tests/tv_web_test.mjs` (the page in Chromium with real
AV1/Opus clips made by ffmpeg, plus a pretend Android bridge and TV remote).

## Not done yet (TODO)

- HDR (VP9.2, AV1 HDR10) on HDR TVs.
- Later ideas (`docs/encore-tv-plan.md`): HDR, "Still watching?", auto frame rate, captions, Return YouTube Dislike /
  DeArrow, Android TV home-screen rows, Google TV global search.
- Saving videos inside the app for offline (Media3 download of the DASH streams); today a video can be
  saved to this device as a file without the server keeping it (0.2.60, below), but it isn't playable offline
  inside the app.
- Writing, replying to or liking comments (comments are read-only: top or newest, 40 at a time, up to 400). Captions. Submitting or voting on SponsorBlock segments.
- Playlists stop at 200 items (channels load more 60 at a time, up to 3000).
- Unsubscribing from a YouTube-followed channel from inside Encore TV.

## Save to this device without keeping it on the server, and removing from the server (0.2.60)

- **Who may do what (0.2.61):** keeping a video on the server (`POST /api/tv/downloads` without `to: "device"`) is for
  **admins only** (403 for others); saving to a device is for every profile; removing from the server is for admins (a
  profile may still remove videos it downloaded before this rule). Everyone sees what's on the server and can play it or
  save its copy. For you's per-card ⋯ button is gone (Not interested / Don't recommend are in the card's long-press /
  right-click / menu-key menu, which the remote's scrolling no longer trips over).
- **Save to this device (not kept on the server):** the download menu (the watch page's download button) lists
  qualities for it first. `POST /api/tv/downloads {videos, quality, to: "device"}` queues the video in the same
  download queue as an `app="tvx"` job (so progress, limits and cancel are shared), but `tv.run_download` writes it
  to `data/export/` and **never adds it to the library**. When it's done the job is `ready`; the page (while open) fetches
  `GET /api/tv/export/<job>` (an attachment: the browser saves it, the Android app's `DownloadListener` puts it in
  Downloads/Encore TV; byte ranges work so a download can resume). Otherwise Library → Downloads → "Ready to save to this
  device" has Save and Discard. Only the profile that asked (or an admin) can fetch it; `DELETE /api/tv/downloads/<job>` discards it.
- **Temporary:** `export_janitor` deletes a file 15 minutes after it was fetched, or 2 hours after it was ready if nobody came,
  and leftovers older than 3 hours; a restart empties `data/export/`. Up to 5 videos per request.
- **Remove from the server:** Library → Downloads lists every video on the server with its size, **Save** and **Remove**, and
  "Remove all"; the video menu (the ⋯ on a card) and the download menu also have "Remove from the server". The server side
  is `DELETE /api/tv/server-library/<id>` (a profile removes its own; an admin anyone's).

## Encore (music): start casting first, and the remote page (0.2.62)

The music app follows the same convention as Gizz Tapes and Encore TV: a **Cast button in the top bar** connects to a
screen *before* anything plays (`castFirst` in `web/app.js`). With a song already playing it sends it there instead. Once
connected (`Cast.screen`), `Player.load`, `playNext` and `addToQueue` send what you pick to the screen
(`castLoad` / `castEnqueue`: the `play` command, now with `radio`, and a new `enqueue` command, songs only) instead of
playing here; the screen's own calls pass `local: true`. The remote page's little cast icon had no size and filled the
screen: `.remote p svg` is 18px. Test: `tests/music_cast_test.mjs` (two Chromium windows).

## Downloads are for admins (0.2.63)

On Encore TV only admins see **Library → Downloads** and what's on the server: the link, the page, the "On server" label on
the watch page's download button, and `GET /api/tv/server-library` (403 for others). Other profiles still have **Save to this
device** in the download menu (it saves while Encore TV stays open: there's no page for them to pick it up from later, so
a file nobody fetched is just deleted after 2 hours) and everything still plays from the server's copies.

## Encore (music) on Android: media controls while casting to a screen (0.2.64, app update)

As in Encore TV, the notification and lock screen follow a screen you're casting to. `CastRemote.kt` (a `SimpleBasePlayer`,
like Encore TV's) stands for the screen; `PlaybackService.castState` swaps the media session's player for it (and back when
casting ends, or when a song is played here again: `PlayerLink.setTrack`). The page tells the app what's on
(`Cast.tellApp` in `web/app.js` → `EncoreAndroid.castState`), and the notification's buttons come back as
`{type: "cast", cmd}` through `NativeEvents` (`encore-cast` in the page), which sends them to the screen. Page side tested in
`native_bridge_test.mjs` (fake bridge); the Android side is only compiled by CI: a real phone is the check. Needs the app update.

## One casting implementation for both apps (0.2.65 – 0.2.66)

The casting code was written twice (Encore and Encore TV). Now **`web-shared/screens.js`** is the one place to change it, for both pages
(`/shared/screens.js` on both sites; each `index.html` and service worker lists it). `ScreenKit(config)` returns:
- `Screen`: this device as a screen (id/name/on in localStorage, the event stream, the report-while-driven loop). A stream the
  server answers with an error (Tailscale's 502 while the server restarts, a 503 at `MAX_LISTENERS`/`MAX_PROFILE_LISTENERS`)
  is closed for good by the browser, so `listen()` opens it again: 2 s, doubling up to 60 s, at once on `online`;
  `listening` is false meanwhile, and `onStart` runs again once it's back (music says what it plays);
- `Cast`: the phone side: the line to the screen (watch, reconnect, "Reconnect"), the bar on every page, the Android notification
  hook (`castState` / `encore-cast`), resume after a reload, armed ("cast first") and Chromecast-as-a-screen hooks;
- `pickScreen`, `chooseOne`, `takeOver`, `castFirst`: the pickers and the top-bar button;
- `wireRemote`: the remote page's shared controls (play/pause, next, volume, seek, Reconnect, Leave, Stop, Continue here).
Each page passes what differs in the config: `prefix` (`/api/screens` or `/api/tv/screens`), the localStorage `keys`, `item`
(`track` or `video`), how to read and control its own player (`screen.state()` / `screen.handle()`), the text, and (Encore TV) the
Chromecast runner (`chrome`). The remote page's markup, `castTo` / `castMenu` and the player-specific parts stay in each app.
The server side was already one implementation (`Screens`, `clean_command` in `server/tv.py`, with an `app` switch).
Also (server): screens and remotes that hang up are noticed within about 2 seconds (`peer_closed`) instead of at the next 20-second ping,
and a client that reset a connection no longer prints a stack trace (`Handler.handle` / `finish`).
Tests that cover it: `tv_web_test.mjs`, `native_bridge_test.mjs`, `music_cast_test.mjs`. Stage 3 (`core.js`, `account.js`) is done and stage 4 was
replaced by one synced Kotlin file: see `docs/planned.md`.

## Notification and lock-screen pictures need the sign-in (both Android apps)

The media notification, lock screen and Android Auto get a song's or video's picture from `MediaMetadata.artworkUri`. For Encore TV videos, and
for the cast notification in both apps, that is the server's own `/api/img` address, which needs the profile's session cookie; Media3's default
bitmap loader sends none, so the picture came back as "not signed in" and the notification showed no thumbnail (music songs used YouTube's public
image, so they mostly worked). Both `PlaybackService`s now give the session a `CacheBitmapLoader(DataSourceBitmapLoader(…, Http.dataSourceFactory()))`:
the same data source as the streams, which adds the WebView's cookie for the server's address only (the way Gizz Tapes' app already did it).
Only compiled by CI here: check a video's notification on a real phone.


## Settings on a TV: rows of cards (`TvCards`, web-tv/app.js)

On the 10-foot layout, Account, Profiles & server and Server stats show rows of big cards instead of their forms:
a row per topic (each panel, or the controls under a heading), a card per setting, saying what's set now (and its
help line). The cards are made from the page's own controls, which stay underneath, unseen (`.tvc-on`: off screen,
`visibility: hidden`, so the remote never lands on them) and do all the work, so nothing is written twice:
- a list: OK opens its choices as big buttons (the current one ticked; `Menu`), the list gets the choice and its
  change event;
- a switch: OK flips it; a button or link: OK presses it;
- a text box: OK asks for the text (the keyboard comes up only then), into the box and its input/change events;
- a number (Server stats' tiles): a card to look at;
- a topic that isn't only settings (lists, notes, Bandwidth…): a card that opens it full screen (the page's own part,
  moved into `#tvc-sheet`; Back, a history entry, puts it back and returns to the card).
The rows follow the page as it changes underneath (a `MutationObserver`): when the same cards are still there they're
changed in place (the one the remote is on stays put: nothing jumps), else drawn again with the focus on the same
card. A panel with no heading of its own joins the row before it. A card: a small line above (whose: a profile's
name), its title (a button that only says what it does, "Check now", takes its row's words: "Server · Encore
0.2.99"), what's set now, one line about it (its help, a list's other choices, a form's result), and for a button
what OK does; a theme shows its colours. Moving fast (`SpatialNav.move`): a held arrow, or presses less than 0.28 s apart, scroll the page straight to the
focus; only a single press glides (each glide restarted on the next press, so the page trailed the focus, 0.66 s
after the last press on a slow box; now nothing). Finding the next thing looks only at positions, and checks
whether something is really shown just for the nearest few. The browser test holds the remote on a 400-video page
with the CPU slowed 4× ("moving fast on a big page keeps up"; `PERF_PROFILE=1` prints where the time goes). A focused
video's shadow isn't animated, only its zoom (a moving shadow is repainted every frame).
Where the remote lands when a page opens (`SpatialNav.landing`): picked from a list, the page's top (a title's
Play, an anime's buttons; else its first poster, chip or box); Back, or the page redrawing itself, where the focus
was on it. (Before, an anime's page landed on "More like this" under its episodes, and any page opened again went
back to where the focus last was on it.)
Calm on purpose: a card lights up when the remote lands on it, it doesn't
move. These pages are hidden from the moment they start to draw (`TvCards.before`), so their forms never flash.
Nothing on a TV page may be cut off, the focus ring included (the browser test checks every focusable thing on 15
pages, "no focus ring is cut off", and that no page is wider than the screen; `FOCUS_ONLY=1` stops the test after
it). How: the page area is `overflow-x: hidden` (`clip` next to `overflow-y: auto` is computed as `hidden` anyway,
which focus can still scroll sideways), so the page puts `scrollLeft` back to 0 if anything moves it; grids of rows
use `minmax(0, 1fr)` and rows `min-width: 0` (a wide scrolling row otherwise widens the grid past the screen); and
every sideways-scrolling row (chips, poster and video rows, seasons, cast) has 9 px of room around it for the ring
(`padding` with a matching negative `margin`, and `scroll-padding-inline`).

## Home you arrange (0.2.110)

- Home is a list of rows (`HomeRows` in web-tv/app.js): Spotlight (0.2.120), Continue watching (YouTube, movies, shows and anime together, newest first), Live now, New from your subscriptions, For you, Watch later, New episodes, Anime airing this week, Your list (was "Your library" until 0.2.168), Anime: plan to watch.
- Edit Home, at the bottom of Home, moves each row up or down and shows or hides it, with big buttons for the remote. Done saves it to the profile (settings `tv_home`), so every device gets the same Home. "Back to the usual rows" clears it.
- YouTube's rows come first by default. A row needing a feature that's off (movies and shows, Anime) isn't listed.
- Each row loads by itself, so a slow one (For you, the feed) doesn't hold up the rest; a failed or empty row is left out.
- For you used to show only in the TV's rows layout; it's now a row like the others, on unless hidden.

## The UI audit's picks (0.2.165 on; the owner's answers, 2026-11-06)

The audit (https://claude.ai/artifact/9kRPaaND4od9RLfKtRoc2a) and its decisions page; the order they're built is in
docs/encore-tv-plan.md §I "The UI audit's answers".
- **Back** (0.2.165): the TV app's Back hides the player's controls first (`MainActivity.onBackPressed`), and Live is a tab
  (`TOP_TABS`): Back from it goes Home.
- **Can't reach your server** (0.2.166): `Net` is music's (an 8 s `/healthz` probe while it's down, `verify`, `onChange`);
  `Offline` draws the strip (`#offline`) over the page, Try again, and on recovery loads a page that failed (`[data-retry]`).
- **The focus ring and contrast** (0.2.167): `:focus-visible` rings off a TV in both apps; `Theme` makes muted, accent,
  accent2 and danger at least 4.5:1 against the card colour as well as the page (`readable(c, bg, min, dir)`).
- **One name for each thing** (0.2.168): the watchlist is Your list everywhere (+ Your list, its page, Home's and the
  Movies tab's row, the Library tab), anime's My list too (Your anime list on the Library tab); music's Up next is Queue.
- **A show's page** (0.2.169): `#t-play` at the top says Resume S2 E5 (left partway) or Play S2 E6 (after the last one
  finished) or Play S1 E1; the server works it out (`resume` in `/api/tv/addon/meta/series/…`: `TvRoutes.resume_of`, the
  latest episode left partway, else `next_in` after `last_episode`). OK on an episode plays it (the version picked for it
  last, else the one most like the last episode's, else the best: `Titles.similar` on the play page); hold OK, a
  long-press, right-click or the menu key opens its versions (hold OK: straight to Versions…; the others: Play, Other
  versions…). An anime's Play and episodes the same; its episode menu (where you are) gains Other versions… everywhere.
- **A show's audio and subtitles on every device** (0.2.171): a show's (or a movie's) picks (audio, text, picture,
  sound) are kept per profile on the server (`tv_track_picks`; `GET`/`POST /api/tv/tracks`, cleaned by `clean_pick`)
  as well as on the device (`Titles.picks`). `Titles.syncPicks` fetches them at start, when the page comes back and
  before a play (waiting up to 2 s; at most once a minute): the server's win, except a pick not sent yet (`dirty`, sent
  again at the next look); a device's older local picks go up on its first look. `DeviceSettings` is unchanged.
- **The phone remote** (0.2.172, with an app update): Previous (`Player.previous`: back to the start, or within its first 5 s
  the one before: the episode before, `Titles.after(it, true)`; the video before in the list you started from; the
  channel below). The TV's arrows, OK and Back (`{cmd: "key"}`, `RemoteKeys` on the TV): in the app `Bridge.remoteKey`
  presses them as its own remote would, through `Instrumentation` into whichever of its windows has the focus (a player
  menu's dialog too), else into the activity while it's in front; in a browser they're the page's keys (OK clicks what
  has the focus; Back closes a menu, else goes back). A movie's or an episode's Audio and Subtitles (`{cmd: "tracks"}`)
  open the TV's own menu (`Bridge.openTracks`; in a browser `WebSound`, `AddonSubs`), picked in with the arrows.
  **With the TV app that has it (the owner's pick, 2026-11-07), the phone lists them:** the app tells the page its tracks as
  they change (`{type: "tracklist"}`, `TracksMenu.listJson`, the Audio menu's own names), the page puts them in the
  screen's state (`tracks: {audio, text, textOff}`, cleaned in `tv.clean_state`), and the phone's Audio and Subtitles
  show them as a menu; a tap sends `{cmd: "tracks", kind, pick}` (subtitles -1: off) to `Bridge.pickTrack`. A TV
  without that app (or in a browser) opens its own menu, as before. Not tried on the box yet.
- **A film's sound with a phone's screen off** (0.2.173, the page only): a phone browser stops a video in the background,
  so a movie or an episode (a version's file, which has no sound-only stream as YouTube's do) goes on as its sound from
  the server (`WebSound.background`, from `setAudioOnly` on the same screen-off rule as YouTube's Sound only): the
  track playing, else the file's own, through `webaudio.py` from that place. Meanwhile the player's play, pause, place
  and seeks are the sound's (`WebEngine` asks `WebSound.away`), its events the player's (`WebEngine.relay`); a sound that
  breaks off early or fails starts again from where it got to (three times). Back on, the picture carries on from where
  the sound got to, and a track from the server lines up with it again. At its end the player moves on as usual, and
  **the next episode carries on as sound too** (the owner's pick, 2026-11-07; it waited for the screen): the sound
  playing on to its end marks it (`carry`), and the next version's tracks, once known (`WebSound.attach`), start
  alone with the screen still off; episode after episode with Autoplay on. Not tried on a phone yet: the page test
  fakes the screen going off. (If a phone's browser holds the next video's start in the background, `E.load` waits and
  the sound with it: then it waits for the screen, as before.)
- **Pairing a phone by a code or QR on the TV** (0.2.184): a phone signed in to another profile controls that TV, whichever
  profile it's on. The TV: Account → Play from your phone → Pair a phone → Show a code (`pairPanel`) opens a sheet with
  6 numbers and their QR (`<site>/#/pair/<code>`; a sheet so a TV's cards show it too), who's paired, and while it's open
  a toast as someone pairs; the row has Paired now and Unpair everyone. The phone: the QR's link, or Cast → Pair with a
  TV's code… (`cfg.cast.pair` in `pickScreen`, also offered when it has no screen of its own), or Account → Pair with
  another profile's TV (`renderPair`, `#/pair`): `POST /api/tv/pair {code}`, then it takes the TV over (its remote).
  The server (`Screens.pair_code`, `pair`, `pairs`, `unpair`, `may` in server/tv.py; `GET`/`POST
  /api/tv/screens/<id>/pair` from the TV's own profile, `{unpair: true}`): kept in memory; a code lasts 10 minutes
  (`PAIR_TTL`), a new one replaces it; a pairing 12 hours (`PAIR_KEEP`) and only while the TV is on the profile and
  device it was paired on (Who's watching? to another profile ends it), Unpair everyone ends it at once (a paired
  phone's open remote too). Ten wrong codes in 10 minutes (`PAIR_TRIES`) and a profile waits. A paired TV is in that
  phone's list as "<name> (paired)" and takes every command, its own kids rules still applying when it's on a kids
  profile. A kids profile can't pair, nor can a TV on one show a code (the kids gate's ALLOW doesn't have the routes).
  The owner kept these rules (2026-11-07) and added: **music's screens pair too**, the same way on music's site
  (`/api/screens/<id>/pair`, `POST /api/pair`; a code is for its own app's screen only), with music's twin of
  `pairPanel`/`renderPair` in web/app.js (Account → Play from your phone → Pair a phone; Cast → Pair with a screen's
  code…; its QR library at web/vendor/qrcode.js).
- **A sidebar on a computer** (0.2.185, Q3): Account → Layout on this device → On a computer: "Tabs at the top, the video
  in a corner" (as before, the default) or "A sidebar, the video in a bar along the bottom" (`Desk.STYLES`,
  `Desk.style()`, `Desk.setStyle()`, kept per browser as `tv.deskStyle`). The sidebar is `body.desk-side`, on only with
  `desk-wide` (a computer's menus and clicks and the Automatic, Desktop or Rows layout) and a window 900 px wide or more
  (style.css, after the corner player): the logo fixed at the top left, the tabs (`.side-nav`) fixed down the left
  below it (216 px, `--sidebar`), the search, bell, cast and avatar along the top, the page beside the sidebar, and the
  video you're browsing with (`#dock`, not the cast bar) a 76 px bar along the bottom with its 112×63 picture at the
  left. The top bar has no blur in it: a backdrop-filter makes its fixed parts go by the bar instead of the window.
- **Music's queue on the server** (0.2.186, Q2): what a music page plays goes up to the server (`music_queue`, one row
  per profile: server/store.py; `GET`/`POST /api/queue` in server/app.py; `QSync` in web/app.js): the whole queue in play
  order, as `savePos` keeps it (20 songs before the one playing, 300 after), a second after it changes or another song
  starts; otherwise only the place (`{place: true}`: the song's spot, how far in, playing or not) every 30 s while
  playing, on a pause or a seek, and as the page goes (with keepalive: a whole queue is too big for it). Nothing goes up
  until something plays there or its queue is edited there (`QSync.arm`): a page that only restored a queue, or took one
  up, doesn't send it back. A page with nothing playing takes up a newer queue another device sent (by its screen id,
  `Screen.id()`), paused where it got to, with "Carrying on from …": as it starts (`restore`, before its own copy) and
  when it's looked at again (`comeBack`, at most every 30 s; not while it casts or is cast to). The server keeps what's
  playing on one device over what's paused on another for 90 s (`MUSIC_QUEUE_HOLD`: a screen going back to what it had
  before a cast); takes a place only from the device that sent the queue, while it has that song there; and leaves out
  a song it can't keep (not the one playing: 400). Continue here on the remote asks the server for the screen's queue
  before it stops it (`beforeHere`, web-shared/screens.js) and plays it from the same song (`Player.take`); an older
  screen's, or one that hasn't sent it: that song and radio, as before. Stop casting is unchanged. Not done: the music
  Android app's own player (Android Auto, the page closed) doesn't send its queue. Defaults the owner hasn't picked
  yet: .claude/solo-questions.md Q12.

## The box test with a test profile (0.2.146, app 1.0.184; 2026-11-05)

The owner made a test profile (roadie) so the box could be tested without touching their history; their addon on it,
for playing on the box only. Found and fixed:

- **The next episode in Japanese** although its English was ready, and **Switch out of reach**: see "English audio and
  subtitles from another version", 0.2.146.
- **Another title's versions** (`addons.other_titles`): a movie's versions whose file says a year more than one off the
  one most of them say ("The Dark Knight Rises (2012)" under The Dark Knight), or a show's episodes ("E01-50",
  S01E02), are marked `other`, go last, say "⚠ maybe another title", and are never picked for you (the plan's first
  Ready one, `Titles.best`, Real-Debrid's ahead). "COMPLETE" on a movie is its whole disc, not another title.
- **Another season's versions** (`addons.other_seasons`, 0.2.195; the owner, 2026-11-07: "a lot of season 1 episodes
  are playing for the season 2 listing", Reincarnated as a Sword S2 E3): an anime addon can turn Kitsu's season 2,
  episode 3 into IMDb's season 1, episode 3. An episode's versions whose file name (else name) says another season
  (S01E03, S1, Season 1, 1st Season, S01-S03 without it) are marked `other` with `season_said`, go last, say
  "⚠ says season 1: maybe another season" and are never picked. When some say the season asked for, those that say
  none (an anime's first season's releases name none) come after them (`unsure_season`; the page's `best` −300). The
  season asked: the id's own (`tt…:2:3`), or for `kitsu:…` its entry's TMDB/TVDB season in the id file
  (`animemap.season_of_kitsu`); not known: as they are. All of them another season: the first still plays.
- **Another episode's versions** (`addons.other_episodes`, 0.2.206; the owner, 2026-12-10: The Middle's S3 E8, "Heck's
  Best Thing", played E9, "The Play", and every episode after it was one off): the season's two-part premiere is two
  episodes in the list (IMDb's and TheTVDB's) and one file in some releases, so their every number after it is one less
  than the list's. Autoplay keeps it going: the next episode's version is the one most like this one's, the same release.
  Two ways to tell, applied after the 30-min cache (`tv.mark_episodes`, so a mark counts at once):
  - the file's name gives another episode's title of the season after its S03E08 ("The.Middle.S03E08.The.Play.1080p…":
    `addons.title_said`, up to the first word about the copy) and not this one's: `other`, `episode_said`/`title_said`,
    "⚠ its file says "The Play": episode 9, not this one". Titles from the show's list (its details, kept a day);
    "Episode 3" and titles under 4 letters say nothing; a title that only begins another's isn't it.
  - **Wrong episode?** under the player (an episode's page), in the browser player's More and in the app's More (the
    app sends the `wrongep` action, as Save to playlist does; `setVideoMeta` tells it `wrongep` for an episode, not a
    kids profile; the app's part needs the TV app update): its menu says what happens, then
    `POST /api/tv/addon/wrong-episode {item, v, on}` marks the version's release for the show's season, for everyone
    (`tv_wrong_releases`: the release's key, `addons.release_key`: the show's name, the season and what its file name
    says after the episode's title, the same for each of its episodes), and the episode plays from the start in the best
    other version (`wrongEpisode`); Undo on the note takes the mark back (`on: false`).
    Also in an episode's Versions… (on the TV, hold OK on an episode opens it, so it's where the owner looked:
    2026-12-10, "no other options"): its last row, Wrong episode?, goes straight to the version played last (a list of
    them only when none was: `wrongWhich`), and holding a version has it in that version's own menu (`rdMenu`,
    `canWrong`). One screen names the version and says what happens; Yes marks it and plays the episode from the start
    in the best other version, here if it's the one playing, else on its page (`Titles.play`). Undo only takes the mark
    back. (0.2.208 marked it and went back to Versions…, after a second list that looked the same: the owner, "the menu
    messes up, it goes back to choosing … doesn't say what to do about fixing the wrong episode".) A version whose name says no
    episode can't be told apart: said so. Its versions: `other`, `wrong_release`, "⚠ plays another episode: its release
    numbers this season another way". `Titles.best` no longer goes back to the very version picked last when it's
    `other` now.
- **Releases numbered another way, put right** (0.2.209; the owner, 2026-12-10: "I need a better fix other than just
  choosing a different version. Can we not double check names and ids from the episodes vs the listing that shows?").
  The Middle S3: Cinemeta's list and TVmaze/TVDB's agree, so the shift is the release's own: a two-part premiere in one
  file makes every file after it one lower. The owner's picks: remap, the season's versions, a file's length (not the
  speech-against-subtitles check). `server/epshift.py`:
  - **A shift** per release and season (`tv_release_shifts`: from the list's episode `start` on, the release's file
    numbered episode + shift is that episode). `epshift.remap` (from `tv.mark_episodes`, for "tt…:s:e" and
    "tmdb:…:s:e" ids, not anime's): the release's file of this number is marked `other`, `shifted`, `episode_said`; its
    file that is this episode is asked of the addon under its own number (raw, kept 30 min) and added, `remapped` (its
    file's number), `shift`, `file_item` (Real-Debrid's pick of a file in a pack: `tv.file_item` at every
    `debrid.direct`/`light`/`details`). Versions… says "✓ its file says E7: this release numbers the season one lower,
    so it's this episode".
  - **Wrong episode?** asks which episode it was (the next and the one before first, Another episode…, Not sure: just
    stop using this version, No, go back): `POST /api/tv/addon/wrong-episode {…, was}` keeps the shift (source "said",
    never replaced by a guess; the same shift said again moves its start earlier) and answers `play`, the release's
    right file, which plays from the start; Undo (`on: false`) takes the shift and the mark back. Not sure, and anime,
    only mark it (`tv_wrong_releases`), as before. What's said counts for the whole season (start 1; the owner's pick
    on the decisions page, 2026-12-11, over "from the earlier of the two"); an episode with no file of the release
    before it (E1 with shift -1: its file E1 has E1 and E2) keeps its own (`remap`).
  - **Names:** a file numbered like this episode whose name gives a near episode's title (`other_episodes`'
    `episode_said`, at most 3 off): a shift, source "names" (`learn_from_names`).
  - **The season's versions** (`maybe_scan`, once a week per show and season, 5 to 40 episodes, in the background, one
    addon answer every 1.5 s): per release, its files' sizes by number; one file at least 1.7x its usual size and none
    for the list's last episode: two episodes in that file, shift -1 from the next (`pack_shifts`), unless TMDB's
    runtime for that episode is itself 1.5x the season's (`tmdb.season_runtimes`). `tv_season_checks` keeps when.
  - **A file's length** (`after_probe`, after probe.py reads a version): about 1.7x its episode's TMDB runtime under one
    number, its name not saying two (S03E01E02): shift -1 from the next, source "length".
  - **Server stats → Put right by itself** (0.2.210; the owner's pick, 2026-12-11: "You can see and undo what it
    changed"): every release put right, latest first, with how ("Numbered one lower from E8: its file E7 plays for
    E8"), its name after the episode, why (someone said / its file names / the season's versions / a file's length) and
    who (`GET /api/admin/tv/autofixes`, `epshift.fixes`; admin.js `fixes`). Undo (`POST /api/admin/tv/autofixes/undo
    {show, season, rkey}`, `store.release_shift_undo`): shift 0, source "undone", so the release plays as numbered and
    Encore's names/pack/length don't work it out again; Wrong episode?'s "It was E…" still can.
  - **Wrong episode? that can be used from any device** (0.2.211; the owner, 2026-12-11, a screenshot from the phone:
    "Which version played another episode?" with "FHD", "FHD", "HD"… nothing to tell them apart, for an episode played on
    the TV): the server keeps the version each profile last played of an episode (`tv_played_versions`, 90 days; the
    play route; `last_v` in the streams answer), so Wrong episode? goes straight to "which episode was it?" on any
    device; when none is known, its list's rows have Versions…' lines (`verSub`: the addon's description, the file's
    name, size). Wrong episode? is Versions…' first row ("move the wrong episode button to the top of that menu").
    The app's player (1.0.195; "add the same menu and button to the player for TV shows. The overlay itself"): a
    Wrong episode? button on its controls for an episode (the big controls' row of pills, and the standard controls by
    Audio/Subtitles), opening the page's "which episode was it?" for the version playing (over the video on a TV; on
    a phone out of full screen first: `MainActivity.openWrongEpisode`).
  - Not picked (2026-12-11): the same fix for anime; reading Real-Debrid's file list; daily checks; 1.5x.
  - Tests: tests/test_epshift.py, tv_addons_test ("which episode was it", "Put right by itself"), tv_web_test (Wrong
    episode?, Server stats: Put right by itself).
- **Continue watching and a show's Resume after autoplay** (0.2.206; the owner, 2026-12-10: "Whenever I hit continue
  watching it has like season 1 for this show, I'm on season 3 … it's not tracking episodes properly"). Two causes:
  - Up next moves on at the credits (`UpNext.watchedAt`: the credits past halfway, else 30 s before the end), so the
    ending was never reached and the player saved the episode "in progress" at its credits (the server forgets a place
    only in the last 20 s). `savePos` now saves an episode left at or past that point as finished (pos = its length).
  - An episode left partway long ago stayed "in progress" for good: the show's Resume took the most recent of those
    (season 1) over the next episode, and it kept the show's Next up out of Continue watching. `tv.moved_past`: one
    before the furthest episode finished (`last_episode`, which now keeps when: `at`), and not played since that was
    finished, is left out of Resume, Continue watching and Pick back up? (it's still in `tv_positions`). Rows from
    before `at` was kept: by order alone.
- **The corner player's ✕** hid it without putting the remote back, and the WebView put the focus on the logo:
  `Player.dockGone` puts it back where it was on the page.
- **A dark band down every backdrop card**: the rating badge, pinned top and (from `.badge`) bottom.
- **The overlay under the player** (Down while watching) was YouTube's for an episode too (Like, Watch later,
  Comments, an empty Up next): a movie or an episode has Other versions…, More, About (its description), and an
  episode's Up next is the show's next ones.
- **Karaoke subtitles** (an anime's opening and ending in styled subtitles) drew as a pile of letters in the app:
  `CueTidy.kt` keeps the three longest whole lines, once each, when six or more captions show at once.
- **Smaller:** Versions' chip numbers count what the other rows' chips leave; Back from an episode lands on it (episode
  rows are remembered: `data-ep`), not the season tabs; Back from a settings topic shown full screen closes it (on a tab
  such as Account the app went Home); Watch's search box clear of the corner player; the Audio menu says "English (from
  the 1080p version)", not "English · English (…)"; the app says it's not playing once Stop empties the player (the
  corner player said Pause); Bandwidth's Tailscale numbers count from the server's start (`app.ts_counting`).
- **Kept as it is:** the version chips stay picked from one title to the next (remembered on this device, by design;
  Clear clears them).
- **Measured** (the owner's speed plan): the box's Tailscale app stops at about 33 Mbps on one full core; the server,
  iota's upload and Real-Debrid have room to spare. The fix is a front door the box reaches without Tailscale
  (docs/vps/).

## Encore TV on a Roku (0.2.156, the Roku app 1.0; the owner's picks, 2026-11-06)

"An Encore channel for Roku, started from your phone", then "a full Encore TV channel" ("can we just make it a front end
that connects to our encore-tv server?": yes). A Roku has no browser and runs no Android apps; Roku ended private
channels in 2022, so a home-made app goes on in developer mode (one per Roku) or as a beta app (20 people, 120 days).

- **The app** (`roku/`, BrightScript and SceneGraph): `tools/roku_package.sh` checks it (BrighterScript 0.73.5 in
  ~/.local/share/encore-roku-tools), zips it, and with ROKU_IP and ROKU_PASS installs it (the Roku's developer mode:
  Home ×3, Up ×2, Right, Left, Right, Left, Right); `sh tools/roku_package.sh install` reads both from ~/.config/encore/roku.env
  (read, never run), and the password reaches curl on stdin, never its command line.
- **Joining**: the server's address on the home network, typed once (a Roku can't run Tailscale); signing in with a
  code confirmed on a phone (Account → Link a TV: the TV code flow, `/api/auth/tv-code`); the session cookie kept.
- **A screen that asks** (`api_tv_screen_poll`): a Roku's HTTP can't hold an event stream open, so it asks for its
  commands again and again (`GET /api/tv/screens/<id>/poll`, each waiting up to 20 s); phones see it and drive it as any
  screen; gone 45 s after its last ask (`_alive`; `TV_POLL_GONE_S` in tests).
- **Playing** what a phone sends: a movie or an episode by its play plan (`/api/tv/addon/play`: the server's relay link
  with the session cookie, never a debrid or addon link), its subtitles beside it (the one that fits first, on by itself
  when the plan's sound isn't English); a YouTube video by `/api/tv/play/<id>?caps=h264:1080p60,aac`. Borrowed English
  sound isn't there (a Roku plays one file). Back stops; ✱ has Sign out and Change server.
- **Reporting**: its state every 5 s (the phone's remote), `/api/tv/playing` and `/api/tv/positions` every 30 s and on
  stop (Continue watching, Trakt, stats).
- Tests: tv_smoke_test's Roku (a polling screen: seen, driven, its state on the phone, only its profile, gone after).
  Not yet tried on a real Roku (the owner's, in developer mode). Next: the full front end (rows the server prepares).

## OpenSubtitles that fit the version (0.2.155; the owner's picks, 2026-11-06)

"Measure it, then fix a delay or a frame-rate mismatch" and "pick the one that fits by itself" (the rex ideas page).
rex's method (its docs/findings.md, "Subtitle search and automatic subtitles"; it measured 125 releases: the first
result fits about half the time, checking each about three in four), on borrow.py's lining up (`subsync.py`):

- **Asked by its fingerprint**: OpenSubtitles' hash of the version's file (its size plus its first and last 64 KB,
  two small reads through the server: `subsync.os_hash`), its size and its file name go to OpenSubtitles' addon
  (`addons.opensubtitles(extra=)`), so the ones made for that release come first.
- **Measured**: the version's voices (its default sound track band-passed to 300 Hz - 3.4 kHz, a minute at five places,
  `SUBSYNC_WINDOW_S`), as speech or not (louder than halfway between its 20th and 80th percentile loudness: a stretch of
  mostly talk still has its pauses) against each of the first 4 English subtitles' lines (1 inside a line, every 10 ms).
  `borrow.locate` (every common speed unless the same one fits almost exactly: a 25 fps subtitle matches well at the
  same speed over a minute, but on each place's middle) and `borrow.fit` (looser for lines: r 0.2, places within
  0.35 s) give "fits" (under 0.25 s off), "fixed" (moved and stretched: `borrow.retime_vtt`) or "unsure".
- **Picked**: rex's rule, the first that fits, else the first a shift or a speed puts right. When English subtitles come
  on by themselves (`subsync.wanted`: an anime on Sub, or no English sound, as read or as named, and no English
  subtitles of its own; not with borrowed English sound) it comes first in the play plan, so the app's "smart" and a
  browser turn it on. Each checked one is served on the version's time (`?v=` on its link, signed with the version).
  Menus show "English (OpenSubtitles, fits)" / "(…, timed to this version)" (`Titles.subLabel`).
- **When**: where a version is read anyway (0.2.154): at play (for next time: a check is a minute or two) and the
  next episode's, named 40 s in. It needs the version's languages, so it runs once the version's been read (probe.py's
  `then`). Kept per version (`tv_subsync`).
- Tests: `test_subsync.py` (in sync, late, early, 25 fps, another film's lines, no voices; the hash; the plan's order);
  tv_addons_test's Subtitle Test film (noise loud exactly in its lines; OpenSubtitles answers only to its hash, with
  one 2 s late, one for 25 fps and one in sync, in that order: the one in sync first, all three served starting at 1.5 s).

## What's really in a version, and versions that fit (0.2.154; the owner's picks, 2026-11-06)

From the rex ideas page (https://claude.ai/artifact/4QVgDSYwgvXyJ4DPXL11DX; rex-stremio checks each stream once with
ffprobe). Asked of every idea there: the subtitle timing check (next), the Roku app (after), these two now.

- **Read once** (`probe.py`): the version about to play (the play plan starts it) and the next episode's (the page names
  it 40 s into an episode: `Titles.similar`, else the pick it would make; `POST /api/tv/addon/probe`), never a whole list
  (each asks Real-Debrid for a link). ffprobe on the server only (`tv.version_source`), the start of the file, in the
  background (2 at a time; 12 a profile in 10 minutes; one that fails waits an hour; not one the debrid service doesn't
  have yet). Kept per version (`tv_probes`, 60 days): sound tracks (language, codec, channels), subtitles inside it (text
  or pictures, forced, SDH), the picture (codec, size, frame rate, bits, HDR10 or HLG, Dolby Vision's profile and whether
  it's DV only: profile 5, or a base layer that says none), length and bitrate.
- **Stands in for the name** (`probe.overlay`, in `tv.addon_streams_for`, so every choice on the server and the page
  sees it): the sound's languages (and so dub, sub or dual), the subtitles' languages, the codec, HDR and Dolby Vision,
  the first track's sound. Not the height: a 4K film is often 3840 × 1600, and its name's 4K is what it is. So borrowed
  English knows a version has none when its name never said, and "Dolby Vision only" is the file's own profile.
- **Versions…** shows it: "✓ Japanese 2.0, English 5.1 · Subtitles: English".
- **Fits** (`tv.version_kbps`, `tv.fits`): a version's bitrate is the read one, else its size over its length (its text's,
  else the title's runtime from its details, kept ones only). How fast video reaches this kind of device this way in
  (Bandwidth's `speed`: the middle of its last 7 measures, each its fastest 5 s of a stream of 8 MB or more, or a speed
  test; kept in `tv_device_speed`). A version fits when its average is under 80% of that. Automatic picks put the ones
  that don't after the ones that do (the server's own pick with none named; `Titles.best`: −400, more than "alike" adds
  up to), and Versions… marks one "⚠ may stall on this connection (N Mbps)". Picking one by hand still plays it.
- Tests: `test_probe.py`; tv_addons_test's Probe Test film (two versions whose names don't say their languages:
  `TV_PROBE_ITEMS` limits probing in tests to titles whose files are what their names say); the page test's Dual Sound
  Film in Versions….

## Get it ready on the phone, as it happens (0.3.3, app 1.0.203; the owner, 2026-12-19)

- What: each version a profile asked Real-Debrid for (Get it ready), wherever it was asked (the TV, a computer, the
  phone), shows on every phone signed in to that profile while it's on its way: its % and speed and time left, Waiting
  for room, Nobody sharing it. On Android 16 and later it's a Live Update (`Notification.ProgressStyle`, the status bar's
  chip with its %: the extra `android.requestPromotedOngoing`, as SDK 36 has no `setRequestPromotedOngoing`, and the
  permission `POST_PROMOTED_NOTIFICATIONS`); before that an ordinary notification with a progress bar. When it ends:
  Ready to play (Alerts' channel, silent 22:00-08:00; a tap opens its page), Real-Debrid couldn't get it, or Still on its
  way once Encore stops looking (an hour). The bell's "Ready on Real-Debrid" for one told here isn't told again.
  App: `ReadyNotes.kt`. Account → Alerts switches it off with the alerts; a TV box never shows it.
- How the phone knows: a **nudge through the owner's ntfy** (UnifiedPush; server `push.py`, app `PushNudges.kt`, the
  connector 3.0.10, the last for Kotlin 2.0). The phone's ntfy app gives Encore TV an address (`…/up<random>`); the app
  hands it to the server (`POST /api/tv/push`, at each start, on resume and hourly: the profile signed in now), kept in
  `tv_push`, one profile per address. The server posts `{"k": "debrid"}` there and nothing else: the app wakes and asks
  `GET /api/tv/debrid` itself, with its sign-in. Encore posts as the ntfy account `encore-push` (write-only to `up*`);
  the address and token are Profiles & server → Push to phones (`push_url`, `push_token`, a secret), whose Test nudges
  the admin's own phones (they say "Encore can reach this phone"). Only addresses on that ntfy of UnifiedPush's shape
  are kept and posted to, redirects never followed, one ntfy calls gone (404/410) dropped.
- When: on asking, each time a job comes 5 points further (since the last nudge), changes state, or ends; at most one
  nudge each 20 s a profile, except the endings. A profile with a phone to nudge has its jobs looked at every minute
  (`FOLLOW_EVERY`) instead of every 10 (only for the hour Encore looks). Without ntfy: the app looks when it's put
  away (a version just asked for there) and every 15 minutes while one is on its way.
- Not: titles or anything about Real-Debrid through ntfy; links to a notification ("Streams only from the server").

## Damaged Matroska files play on (0.2.407, app build; the owner's Fringe on the onn box, 2026-12-17)

Media3's Matroska reader gives up on a whole file at the first thing it can't read ("No valid varint length mask
found"), where ffmpeg and mpv play on. The owner's Fringe S1E1 (PiR8 H.264 remux) had 16 KB more in it than its header
counts, inside its cluster at 7:36: the SeekHead points 16 KB short of the index, and every position after 7:36 is off
by as much. Every try failed in a second, and the page went from version to version (the loop: 0.2.406).

The app reads Matroska with its own copy of Media3 1.8.0's extractor, `EncoreMatroskaExtractor` (under
`android-tv/app/src/main/java/androidx/media3/extractor/mkv/`, Apache-2.0, in NOTICE), used by `DvFallback.extractors`
on every device. Its changes, each marked "Encore":
- the index not where the file says: looked for up to 4 MB on and used; every seek then finds the next cluster's
  start from the index's position (a cluster ID, a size, then its Timecode), since positions after the damage are short;
- no index found, or one that breaks partway: playing on from the first cluster, seeks by estimate (the file's size and
  length, 4 s early) and the next cluster;
- damage partway through: on from the next cluster, at most 30 times a load (a file damaged all through still fails,
  and the page moves on);
- Media3's own bug androidx/media#3504: a NAL unit's length bounded by its sample;
- tracks in a plain-Java map (not `SparseArray`), so `MatroskaDamageTest` can run it in the JVM.

Its log says what it found: "The index at byte N starts …", "The file's index is N bytes on from where the file says",
"Skipped damage from byte N to the next cluster". On a Media3 update: take the new MatroskaExtractor and carry the
"Encore" changes over (or drop the copy if Media3 has learned to play on).

## A jump back from memory (app 1.0.186; the owner, 2026-11-05)

"When I seek, or go backwards, does it have to build the cache and buffering back up?" It did, going back: the app kept
nothing behind where you are (Media3's back buffer, 0 by default, never set), and the server keeps no copy of what it
relays (`relay` in app.py: each seek is a fresh range request to YouTube or Real-Debrid; only what follows a SponsorBlock
skip is fetched ahead, `WARM`). Forward inside what's loaded (30 – 60 s ahead, `setBufferDurationsMs`; Media3 also stops
at about 144 MB for a video and its sound, about 15 s of a 4K remux) was instant, and after any reload it plays once
1.5 s is in. A browser's Shaka keeps 30 s behind (its default) and 40 ahead (`bufferingGoal`).

Now the app keeps up to 20 s behind (`setBackBuffer(20 s, from a keyframe)`), so ⏪ 10 s plays from memory. Media3
counts what's behind against that same memory and reads the back buffer's length once, when the player is made, so
`KeepBehind.kt` wraps every source's period and decides at each `discardBuffer` how much to keep (`KeepBehind.behindUs`):
memory under 90% of the 144 MB, or 30 s or more ahead: all 20 s; nearly full with 15 – 30 s ahead: 5 s; less: none, as
before. What's ahead always comes first, and no more memory is used than before. Media3's own last resort (no more
loading allowed and under half a second ahead: everything behind goes, `discardBuffer(position, false)`) passes
through as it is. Unit tests: `KeepBehindTest`. Not tried on the box yet.

## A computer: the bigger card, a wide screen, the keyboard (0.2.151; the ideas from the decisions page, 2026-11-05)

The three ideas left from the computer layout's decisions page (the owner ticked all five; borrowed English in a browser
and Ctrl-click went out in 0.2.149 and 0.2.150). Phones, the TV and the app are as they were.

- **The bigger card** (`HoverCard`): point at a card (a video, a playlist, Continue watching, a movie or a show) for a
  second and a bigger one comes up over its middle, as a streaming site's does: the picture (the title's logo on it),
  the name, what it is, the description in four lines, how far you got. It's what the 10-foot layout's focus pane shows
  (`FocusPane.get`, the cards' notes), so every card that has a note has one. A click on it opens the card (Ctrl, ⌘ or
  the middle button: a new tab); a right-click is the card's own (its menu, else the browser's); the card's ⋮
  (`CardMore`) moves onto its picture. The pointer moving off it, a click elsewhere, the wheel, a key, a new page or the
  window losing focus puts it away. A mouse only (`pointerType`), and only with Desk on.
- **A wide screen** (`body.desk-wide`: Desk on and a layout of cards, not App, Compact or Text): from 1440 px across
  the page is up to 2400 px wide (it was 1200), so rows hold more cards; a title's description stays a readable width.
  The watch page's list beside the video is a little wider (`clamp(380px, 24vw, 480px)`), and the whole page is held to
  what lets the video fit in the window with its title under it ((100vh − 200px) × 16/9 for the video). On a computer a
  show's next episodes go beside its video (`aside#w-season`, smaller stills), with "That's the last episode out in
  this season" and the way to the show when there are none; a movie's video is alone (no empty column beside it, which
  every browser had before), held to the window's height.
- **The keyboard** (`Controls`; the YouTube player's keys, not a TV's): ↑ ↓ the volume by 5% (on arriving, after a click on
  the player, or in full screen; after a click on the page below it, or with a button there in hand, they scroll), C subtitles or captions on and off (`AddonSubs.toggle`,
  `CC.toggle`: back in the language picked before, else English, else the first), < > a speed step (`Quality.speedBy`,
  where the speed can be picked), I pop out, Home and End, ? the list of keys (`.menu-keys`). The volume, the speed and
  the subtitles say what they did over the picture for a moment (`.ctl-bezel`). With a menu open these keys are the
  menu's. A menu that closes gives the keyboard back at once (`Menu.close`: to what had it, else nowhere), not a moment
  later: a key pressed right after Esc went to its hidden first item before (Chrome can take the key ahead of a
  `setTimeout(0)`: the page test's ↓ after the player's More, 10 ms); the TV's remote is as it was (a moment later). Space, K, J, L, F, T, M, Shift+N and P (the chapters), the arrows and the numbers were there already.
- Tests: the computer's page checks the bigger card (not before a second, over the card, its name, gone off it, a click
  opens it) and the keys; a 1920 × 1000 page checks the width, the watch page, an episode's list beside its video and a
  movie alone (`Player.openAddon` stood in for: laid out, not played, so later checks' resume points stay).

## Sound tracks in a browser (0.2.150; the owner, 2026-11-05)

"Make sure on a PC there is an option to change the audio language. I am not seeing that option." A browser plays a
file's first sound track only: Chrome and Firefox have no way to pick another one (`audioTracks` is Safari's), and don't
decode DTS, TrueHD or (mostly) Dolby Digital. The app's player picks among a file's tracks itself.

- **The server** (`server/webaudio.py`): `GET /api/tv/addon/sound/<kind>/<item>/<v>?s=` lists a version's tracks
  (`borrow.probe`: ffprobe reads the start of the file; six hours in the cache), each `{n, lang, label, codec, channels,
  default, browser, url}` (browser: the file's first track in a sound a browser decodes), and the borrowed English
  (`n: "lent"`) when it has one ready. `…/<n|lent>.opus?s=&t=` (Ogg; or `.aac`, ADTS, for a browser without Opus: Safari, and Playwright's Chromium, which
  has Opus but not AAC) sends that track in stereo from t on, made by
  ffmpeg as it's listened to (`-ss` before `-i`: the file's index, a jump, not a read from the start). Real-Debrid and
  the addon are only ever reached by the server (`tv.version_source`). One at a time per profile and version (a seek
  asks again; the one before is stopped), `WEBAUDIO_MAX` (4) on the server; the same signed link as the relay; counted
  on Bandwidth. Each plan has its address (`plan.sound`).
- **The page** (`WebSound`): with the version, it asks for the tracks and starts in the show's remembered language
  (`Titles.picks`), else the plan's (`plan.tracks.audio`: English; an anime on Sub, Japanese), else the file's own; a
  track a browser can't play (another one, or a DTS first one) comes from the server: the video muted, an `Audio` beside
  it. The picture waits for the sound to start, so they start together; then the sound follows the picture (a few
  percent faster or slower for a small drift, from the right place again past a second); a pause, a seek, the speed and
  the volume follow it. Mute and the M key mute the sound you hear. The Sound effects take it too (a second source into
  `WebFx`'s chain). More → Audio lists them; a pick is remembered for the show. `webOk` no longer turns a version down
  for its sound.

## Encore TV on a computer (0.2.149; the owner's picks, 2026-11-05)

"Change the UI away from the card menus when browsing on a web browser that is on a PC, and keep those for all the phone
based browsing." Answered on a decisions page (my pick on each, and all five ideas; the ideas come after this).

- **A computer** (`Desk`, `body.desk`): a mouse or a trackpad (`(hover: hover) and (pointer: fine)`), never a TV or the
  10-foot layout. Account → Layout on this device → Menus and clicks: Automatic, Computer or Phone (`tv.desk`, per device).
- **Menus** (`Menu`): on a computer a pop-up (`.pop`) by the button clicked, at the pointer for a right-click, by the
  focus for the keyboard; no dimming; Esc, a click away, the wheel or a resize closes it. The player's buttons (`#ctl`):
  above the button, over the video, in full screen too. The pop-out window keeps the sheet. Phones and the TV: the sheet.
- **Versions…** and Pick which version's English: `opts.wide`, a window in the middle, its head and chips on the left,
  the versions on the right, each one's lines joined into one or two. A version's ⋮ or a right-click on it: its extras
  in a second pop-up beside it (`#menu-sub`, `Menu.beside`), Versions… staying; Esc closes the extras first. An item in
  them closes both, then runs, as from the window. `Menu.update` and `isOpen` take the extras' own (negative) id.
- **Clicks that play**: Continue watching (`continueRun`: resume, the same version), a show's or an anime's episode and
  an anime's Play (`Titles.play` with the last version, else the one most like it). Their menus (right-click, or the ⋮
  on the card you point at: `CardMore`) have the rest: Remove, Other versions…, how far you are.
- **New tab**: Ctrl or ⌘-click, or the middle button, on an episode (`epNewTab`; episodes are buttons). Cards are links.
- Tests: the main browser page runs as a phone (`tv.desk` off) so its checks stay as written; a computer's own page
  checks the pop-ups' places, the wide window, the extras, the clicks, Ctrl-click and the Account switch.

## Hold OK on a computer, and Stats in a browser (0.2.147, app 1.0.185; the owner, 2026-11-05)

- "Anywhere you have to hold down ok (English audio for anime) you cannot do that on the web browser via PC." Right-click
  always worked, but nothing said so. Off a TV (`tvMode` false), a menu row with a hidden menu (a version in Versions…)
  has a ⋮ button next to it (`.menu-more`), and the version's mark says "English audio: ⋮" (a TV still says hold OK).
  The keyboard's menu key or Shift+F10 opens it too (`menuKey`), as on video cards, Continue watching and episodes.
  Continue watching's click menu has Remove off a TV (a TV keeps it behind hold OK). An anime's Episodes say right-click.
- A browser plays a version's own sound: a borrowed English track is Matroska, often DTS or TrueHD, which browsers don't
  play. Add English audio says so in a browser (it still gets the English subtitles); the TV and the app play the sound.
- "No stats button when using the default player on anime": the app's Stats sat behind the gear's dialog, which the
  standard controls' Audio and Subtitles buttons skip for a movie or an episode. It's in More now (both kinds). A
  browser's player had none: `PlayStats` (More, and the gear for a YouTube video) shows the picture, the stream or the
  version's file, colours, loaded ahead, dropped frames, stops to load and the way in (`/api/connection`), every second.
- Anime in the Spotlight (0.2.148): an empty box for the logo and no backdrop. The Kitsu addon's anime backdrops and
  logos are on assets.fanart.tv, which wasn't a picture site the server fetches from (and a server's saved list, copied
  from .env, replaced the default). The usual sites (`settings.DEFAULT_IMG`, fanart.tv added) now always count, and
  Profiles & server's list adds to them (`settings.img_hosts`). A logo that still won't load gives way to the name
  (`data-name`), and the backdrop has the episode's picture or the poster under it. On a phone the current dot was a big
  white square: its `background` shorthand reset the finger-sized button's `background-clip`.

## What's new on the server, collections, and the TV's Play Next row (0.2.141, app 1.0.182; the owner's asks, 2026-11-04)

- **The server's What's new** (the owner: "show a change log for when I update the server"): `server/changes.json`,
  each version's title and notes from its release commit (`tools/server_changes.py`; the release step in AGENTS.md).
  `GET /api/updates` carries the last 12 and `seen`, the last version whose notes this profile saw (kept on the server:
  `POST /api/updates/seen`). Once after an update the page shows "What's new on your server" (the newest in full, the
  ones before by name; `Updates.afterUpdate` in web-shared/account.js, both apps). A profile from before the server
  started that never saw one gets this version's; one made since, nothing until the next update. Account → App &
  updates has the list too ("What's new on the server").
  **0.2.143 (the owner: "a changelog for updating the server… definitely the thing I want next"):** a What's new button
  on the server's line (a fold-out had no button, so a TV's Account cards never showed it), opening the notes in a
  menu; and **What's coming** for admins while an update waits: `tools/auto-update.sh` saves the new code's
  `server/changes.json` as `data/update-changes.json`, and `encore_update_state` lists the versions after the running
  one (`coming`), with a What's coming button next to Update server.
- **The page's scripts under its version, behind Cloudflare** (0.2.212; the owner, 2026-12-11: after a server update
  Reload, and then even closing the app, kept the old page, since moving devices to `encore-tv.cosmicallyvoid.com`, a
  VPS with a WireGuard proxy behind Cloudflare). Cloudflare turns the server's `no-cache` on `.js`/`.css` into
  `max-age=14400` (its Browser Cache TTL, 4 hours) and keeps them at its edge too, while `/` passes through
  (`cf-cache-status: DYNAMIC`): a device got the new page and ran the scripts it kept. `app.serve_page`/`page_html`
  serve each site's index.html with its own scripts and styles as `/app.js?v=<version>` (a new version: a new address,
  at Cloudflare and on the device); tests/tv_smoke_test.py "the page's scripts under its version". Reload and the
  reload after Update server also drop the service worker's kept copies first (`fresh` in account.js: a browser).
  Cloudflare's own setting (Caching → Browser Cache TTL → Respect Existing Headers) is the owner's to change; not needed.
- **Collections and watch order:** a movie in a TMDB collection (Star Wars, Toy Story…) shows it under its details, in
  release order, with Release order / Story order chips where the titles give the story's order (Episode I, Part 2,
  Chapter Three: `tmdb.story_number`); this one marked, the ones you finished ✓ Seen, the first you haven't Watch next.
  Films not out and not even dated are left out. `GET /api/tv/addon/collection/movie/<id>` (kept a day; kids profiles
  scrubbed like every addon list).
- **The TV's Play Next row** (the owner's idea): on a TV the app puts Home's Continue watching on the box's home screen
  (Android TV's Play Next; Google TV's Continue watching: `WatchNext.kt`, androidx.tvprovider, the
  WRITE_EPG_DATA permission), each card opening Encore TV on it (`<server>/#/play/…` or `#/watch/…`, the app's own
  site). Only public pictures (the home screen has no sign-in). A card you take off the row there stays off;
  gone from Continue watching, it goes from the row too. `Bridge.setWatchNext`, page `playNextRow`.

## English audio and subtitles from another version, and OpenSubtitles (0.2.140, app 1.0.181; the owner's picks, 2026-11-04)

- **The ask:** a Japanese-only 4K anime release with the English sound of the dual-audio 1080p one. There's no dub to
  download on its own (a dub only comes inside a release), so Encore borrows it from another version (`server/borrow.py`).
- **Which:** a version whose sound has no English lends from another that has it. Its sound tracks' languages come from
  the flags after 🗣 in the owner's AIOStreams format (`addons.spoken`; the flags after 📝 are its subtitles,
  `addons.written`): the owner's 4K "🗣 🇯🇵📝 🇬🇧 / 🇮🇩" has English subtitles, not English sound (before, any 🇬🇧 made it
  "dual"). Without 🗣, marked subtitled or raw (`addons.lang_of` "sub"). Dual audio first (a track in its own language to
  line up with), then English only, a ready one first, the closest in quality.
- **How:** the server reads the donor once, whole (Real-Debrid's link when it's on the account, else the addon's when
  it says Ready; never a "not cached yet" one; only ever from the server's address): its English sound copied as it is
  (Matroska audio), its English text subtitles, and the loudness of its Japanese track every 10 ms (ffmpeg `astats`).
  From the version itself only five 40 s stretches of its Japanese track. Where those fit best in the donor's (Pearson's
  r on the loudness, 50 ms then 10 ms; the common speeds tried too: 25 against 23.976 frames a second, 25 against 24,
  24 against 23.976) says the offset: one steady offset keeps the sound copied (its start pushed on, or cut), a steady
  drift re-encodes it (atempo; E-AC-3 for surround, AAC for stereo). Trimmed to the version's length. Subtitles moved
  the same way (WebVTT). Two versions that don't line up (other cuts) still get it, marked: the Audio delay steps fix
  it (the owner's pick). No numpy: plain Python on the loudness, a second or two.
- **Asked for:** hold OK on the version in Versions… → "Add English audio from the 1080p version" (a few minutes; ⏳
  English audio 40% on it, then ＋ English audio); Remove the English audio there too. **0.2.142 (the owner: "I don't
  see an option for English", "only 2 out of 8"):** a version that can get it says "English audio: hold OK" in the
  list; the app's own Audio menu offers "English from the 1080p version…" (`lend` in the play plan, `TracksMenu.lendOffer`,
  app 1.0.183); a version whose text doesn't say its languages is offered it too ("maybe": the job checks the file has
  no English first); Back from a version's hidden menu, and getting it ready, go back to Versions…, not the episodes.
  **0.2.144 (the owner: "some of the English audio sounds better than others… an option to swap it"):** Pick which
  version's English… (Use English from another version… once one's ready) lists every version with English sound,
  each as its text says (codec, channels, source, size: `addons.describe` reads FLAC, PCM, "2.0"/"5.1", BluRay remux,
  WEB-DL…; `GET /api/tv/addon/borrow/donors`); picking one replaces the track (`POST /api/tv/addon/borrow` with
  `donor`). A ready track says how it sounds: codec, channels, bitrate, and its loudness measured start to end (EBU
  R128 with ffmpeg's ebur128: "−24 LUFS, normal"; loud above −16, quiet below −27). Even volume (Sound) evens out a loud
  or quiet one.
  **0.2.145 (the owner: "it still auto selects Japanese", "taking so long", Switch "doesn't work"):** a version with
  borrowed English starts in English (`tracks.audio = ["en"]`, the show's remembered Japanese set aside; an anime on
  Sub otherwise starts in Japanese); the app's Audio menu's English, when it's ready already, reopens at the same place
  with it (it only said "ready"); and once a profile got English for one episode of a show, its next ones come by
  themselves: while an episode plays, the next episode's version like it is got ready ahead (`borrow.show_lent`,
  `auto`), from a donor like the one used before (the same height, source and sound: the owner picks the one that
  sounds best, and a WEB-DL is much quicker to read than a 5 GB remux). A version that doesn't say its languages, in
  such a show, is tried too (the job checks it first). **By itself** for an anime set to
  Dub when the version playing has no English (and for the next episode's version like it); while it plays, Encore
  asks every 20 s and offers Switch when it's ready (the same place, with the English).

- **Jobs a restart cut short (0.2.198; the owner, 2026-11-13: "the audio downloading for anime versions has stopped
  working"):** which jobs run is only known in memory (`_BUSY`), so a job queued, waiting, reading or aligning when the
  server restarted (each release) stayed so for good at "⏳ English audio N%": asking again gave the row back, and the
  automatic ones (Dub, the next episode) skipped it. Now one that isn't finished and no one works on (`borrow.stuck`)
  starts over (`borrow.resume`, its half-made files gone): all of them 20 s after a start (`_resume_all`), and any when
  asked again, by itself or ahead. A profile with no addon any more: failed, saying so. And a version marked `other`
  (another title's or another season's, `addons.other_seasons`) never lends its sound: it's another episode's.
- **Which version lends: the smallest (0.2.200; the owner, 2026-11-13: "I want it to choose the best but the fastest
  download possible", then "Smallest always"):** `borrow._order`: a track in this version's own language to line up
  with (dual audio) first, ready now before one Real-Debrid has to fetch, then the smallest file (only its English
  sound is kept, but the whole file is read: a 4K remux took many times longer than a WEB-DL with the same English); a
  size not known last. The picture's quality no longer counts (it was the closest height, so a 4K picked a 4K). The
  next episodes follow a version only when it was picked by hand (`info.picked`, `_picked_like`); otherwise the
  smallest again. The list to pick from (`donors`) is in the same order.
- **When a version can't lend (0.2.199; the owner's server log, 2026-11-13: Reincarnated as a Sword S2's episodes
  ended in "Real-Debrid won't fetch this one", "The other version isn't ready on Real-Debrid", "The other version
  has no English audio after all"):** `borrow._donor` tries the next version with English (up to `DONORS_TRIED`, 3) and
  the job names the one used. This version itself, not on Real-Debrid yet, is fetched there and waited for, as the
  donor is ("This version isn't ready on Real-Debrid" otherwise). Real-Debrid's own reason is said on the version (a
  `DebridError` said "Something went wrong getting it ready"). Its file details and lighter copy are asked only for a
  file it streams (`streamable`), and a refusal isn't asked again for an hour (`debrid._refused`: "wrong_parameter" on
  every Versions… in the log).
- **"Can't reach your server" (the owner: "several times recently ... but continues to work"):** the server's log has
  nothing then (no restarts but one, no errors); the TV's Tailscale (userspace) opened and closed ~180 relay links in
  three days. A read (GET) that doesn't get through is tried once more a second later before the page says so (`api`).
- **Pinned (0.2.197; the owner, 2026-11-07: "After using a version of downloading english audio for it, can we keep it
  at the top of the version list pinned?"):** a version this profile got English for (ready, or being made: not a
  failed one) is first in Versions… with "📌 Pinned", shown whatever the chips say, and is the one that plays when none
  is picked (before the fits-this-connection rule). Per movie or episode (`tv.pinned_first`; the versions' `pinned`).

  **0.2.146 (the box test with a test profile, 2026-11-05):** the next episode's English was got ready for one version
  and the player then opened another (the server guessed the version on its own; the page picks it with
  `Titles.similar`), so it started in Japanese. Now the page names it: half a minute into an episode that plays with
  borrowed English (or is getting it), it works out the next episode's version, keeps it for when that episode starts,
  and asks `POST /api/tv/addon/borrow {kind, item, v, ahead: true}` (`borrow.ahead`: only for an anime set to Dub or a
  show this profile got English for before, and only when that version has none: `{"borrow", "why"}`). The offer with
  a Switch button, a page message, sat behind the app's full-screen player where the remote couldn't reach it: English
  that's ready for the version playing now switches by itself, at the same place.
- **Playing:** the play plan's `borrowed: {audio, label, matched}` and the borrowed subtitles; the app merges the sound
  file with the version (`BorrowedAudio.kt`: `MergingMediaSource` with a `FilteringMediaSource`, its address in the
  item's request extras), so the Audio menu lists "English (from the 1080p version)" next to the file's own. Browsers
  get the subtitles only. Not for kids profiles.
- **Kept** 2 weeks after it's watched (2 weeks after it's ready when it never is), 20 GB at most, oldest first
  (`BORROW_CAP_GB`, `BORROW_KEEP_S`); a failed one goes after a day. Files under `DATA_DIR/borrowed/<profile>/<id>/`,
  table `tv_borrowed`; `POST|DELETE|GET /api/tv/addon/borrow`, `GET /api/tv/addon/borrowed/<id>/audio.mka|sub<n>.vtt`
  (signed per profile).
- **Pick back up?: Not now** (the owner's idea, 2026-11-04): OK or holding OK on a card there has Not now, which takes it
  (a show as a whole) off that row until it's played again (settings `tv_pickup_hidden`; `POST /api/tv/addon/pickup/hide`).
- **OpenSubtitles:** English subtitles for any movie or show by its IMDb id from OpenSubtitles' free Stremio addon (no
  key), up to 4, "English (OpenSubtitles)", through the server like the addon's. Profiles & server → Movies & shows:
  addresses (`opensubtitles_url`; empty: none). Not for anime under Kitsu ids (it doesn't know them).
- **Tests:** `tests/test_borrow.py` (finding a stretch, offset, drift, other cuts, moving subtitles, which lends);
  `tv_addons_test.py` makes two real versions with ffmpeg (40 s; the dual-audio one's Japanese 1.5 s later) and checks
  it end to end through the fake addon (`/files/` on the fake host); never the real Real-Debrid or OpenSubtitles.

## Phase 6: the yearly recap (0.2.139; the owner's picks, 2026-11-04)

- **When:** from 1 December to the end of January (December's is this year's, January's looks back at last year;
  `recap.year_now`; `RECAP_ALWAYS=<year>` shows that year any day, for tests). `/api/me` says `recap: {year, seen}`
  while one is out, for the site asking (each app has its own "seen": settings `recap_seen: {tv: [...], music: [...]}`).
- **Encore TV:** a banner at the top of Home until it's watched (a kids profile's Home too), then on Your stats until
  the end of January (Watch again). `#/recap`: the year a card at a time, OK on Next for the next one: the year, the
  time watched (with the months before Encore counted, estimated, when counting began that year), the longest streak,
  the show, movie, channel and video of the year, the genres, the biggest day and month, the music year, then That
  was <year> and Your stats. Reaching the last card counts as watched. `GET /api/tv/recap`, `POST /api/tv/recap/seen`.
- **The top song of the year plays quietly under it** (volume a quarter, looping) with Stop music / Play music; a
  video that was playing pauses; leaving the page stops it. It comes from this server with casting's signed link
  (`/api/cast/<profile>.<song>.<expires>.<signature>/audio.m4a`), so no cookie or YouTube link reaches the page.
- **Kids profiles** get their own (their Home's banner, their own year; no music year: they have no music).
- **Encore (music):** its Home has the banner until it's seen; `#/recap`: minutes, songs and artists, the song of the
  year (playing quietly, the player paused, Stop music), top songs, artists and album. `GET /api/recap`,
  `POST /api/recap/seen`.
- **Every play counts for the year** (store `play_year`: each song or video per year, both apps), past the history's
  last 500 plays; started from the plays the history still had. A play's minutes are its song's length (at most 15
  minutes; 3 when not known).

## Phase 5: Your stats (0.2.138; the owner's picks, 2026-11-04)

- **What counts:** time really playing, from the player's heartbeat (`POST /api/tv/playing`, every 30 s and on each
  change): the time between two beats counts for what played at the first, when it was playing and they're at most
  90 s apart (`stats.beat`). Kept a day at a time per video, movie or show (a show's episodes count as the show), with
  what each one is (`tv_watch_time`, `tv_watch_keys`). Every profile, kids profiles too (their adult's own time limit
  still uses `tv_kids_time`). Counting starts with this version; **before that, an estimate** from the history: each
  YouTube play kept (its length, at most 2 hours; 10 minutes when not known), each finished movie (110 min) and each
  finished episode (42 min, an anime's 24), Trakt's included. It's shown as "about".
- **Your stats** (`#/stats`, from Library → Your stats; `GET /api/tv/stats?range=week|month|year|all`): today, this
  week, month and year; the streak (days in a row with 15 minutes or more; today counts once it has them) and the
  best one; the last 30 days as bars (a day with 15+ minutes lit); what you watched most in the range: shows and
  movies, channels, videos, and genres (TMDB's, for titles Encore matched; Anime too), each with its time.
- **Everyone's** (`#/stats/household`, admins; `GET /api/tv/stats/household`): each profile's week, month and year, its
  streak and its top titles this year, kids profiles marked.
- **Your week, on Sundays** (settings `tv_week_alert`, off until turned on from Your stats): an alert from Sunday to
  Tuesday with last week's time, what most and the streak; the phone app notifies it like the others.
- **Download your history** (not on a TV; `GET /api/tv/stats/export`): a CSV file with each YouTube play kept and the
  time on each thing a day at a time. A cell that starts like a formula gets a ' in front (a spreadsheet never runs it).
- **Pick back up?**, a Home row (after Coming this week; Edit Home has it): a movie or an episode left in the middle
  over 3 weeks ago (and under two years), else that show's next episode once it's out, each saying how long ago
  (`GET /api/tv/addon/pickup`; `TV_PICKUP_AFTER` seconds, 0 in tests).

## Phase 4: finding more to watch (0.2.137, app 1.0.180; the owner's picks, 2026-11-04)

- **More like this on a movie's or a show's page** (under its episodes): TMDB's recommendations, then Trakt's related
  titles TMDB didn't have (Trakt's are the server's app's, no sign-in), never the title itself; See all opens its own
  page (`#/movies/like/<kind>/<id>`, under Watch). `GET /api/tv/addon/similar/<kind>/<id>?name=&year=` (24 at most,
  TMDB's kept a day; a kids profile's scrubbed like every addon list). Nothing shows without a TMDB key.
- **A channel's Related tab** (next to Playlists): channels like it, from all three: the ones YouTube suggests next to
  its two newest videos (1 point a video, 2 a channel card), the channels it features on its own page (5; where YouTube
  still lists them), and what this channel's other subscribers here also subscribe to (3; counts only, never who; not
  for a kids profile, and kids profiles' subscriptions never count). The ones you subscribe to say so.
  `GET /api/tv/channel/<id>/related`.
- **"Next: S2 E3" on a show's card in a search** when you're partway through it: the episode you'd watch next, as
  Home's Next up works it out (after the last one you finished, skipping ones you've seen, only if it's out). Up to six
  shows a search, asked at once (their details are kept a day); marked on copies, as the cards are every profile's.
- **After a show's last episode out**, at the credits, the Up next card says "The last episode out" with **More like
  this** and Close instead of a next episode, and nothing counts down. More like this opens that page; the credits play
  on in the corner. The app's card (`UpNextCard`) takes the buttons' words from the page (`button`, `dismiss`); an older
  app shows Play now and Cancel, which do the same.
- The star in a card's corner (its rating) was already there.

## Phase 3: remote and screen fixes from the box audit (0.2.136, app 1.0.179; the owner's picks, 2026-11-04)

- **The mini-player on a TV is a chip at the top right** (what plays, play/pause, next, stop; OK opens the player): no
  video drawn over the page any more (`corner()` sends the app no corner on the 10-foot layout), so it covers no posters
  [m1]. The remote: Up past the page's top row reaches it; Right at a row's end, Down past the page and Left from the side
  menu no longer fall into it [B5] (`SpatialNav.move`). Holding Play/Pause still goes to it.
- **The side menu's Playing keeps its place**, dimmed and passed over when nothing plays (`nowItem`: `tabindex=-1`, which
  the remote skips), so the rail is always the same length.
- **Left into the side menu lands on this page's own item** (the Search page: Search), not the one nearest the row [m7].
- **In the app, Left and Right with nowhere to go stay on the page** (Android moved the focus to one of its own views:
  an unlabelled stop with no highlight [m12]); the corner video's views take no focus either.
- **Search: Up from the box goes to the section it searches** (the QA report landed on Anime); the first page of
  YouTube results shows at once (`?first=1`: one request), the rest is asked for meanwhile and shown as you near the end
  [B7]. Search already starts on the section you used last (it asks only when nothing was ever picked on that device).
- **A focused card's picture no longer covers its title** (room under it), and **a page's first screen keeps its
  header in view** (focusing something there scrolls the page to its top) [m8].
- **The player's panel never opens with its focus on Subscribe** (with no Up next row: its first view chip).
- **The app's player:** its icon buttons show focus as a light disc with a white ring [m4]; its menus (Quality, CC,
  Sound, Audio and subtitles) appear at once, in place: Android's dialog slide-in made them look late and the quality
  one seem to jump [m5] (`Theme.EncoreTV.Dialog`, no window animation).

## The second box audit (app 1.0.176): playback fixes (the owner's phase 2, 2026-11-04; with the next release)

Decided on the "What's next, in phases" page (the owner, 2026-11-04). The audit's IDs in brackets.

- **A list you chose plays whole [B9].** A playlist or an album (its page, Play all), your own playlists, Watch later
  and Liked play every video in order, watched or not (`WHOLE` lists in web-tv/app.js: `regList(items, WHOLE)` or
  `grid(…, {meta: WHOLE})`; the player's `whole`). Hide watched thins out only Up next's suggestions and the feeds
  (Home's rows, search, a channel). Before, an album skipped its tracks played the day before.
- **Up next plays what its card names [B2].** At the end of a video two things asked for the next one at once (its
  ending, and Up next's countdown or Play now); the second asked after the first had begun, when the card's video
  counted as played, and picked the one after it, which won. Now a video moves on once (`Player.advance`), cleared
  when it's shown again.
- **Music behind the TV's home screen plays on [B1].** 20 s into a video of a list you started from or your queue,
  the page hands the app the next one, its plan and details (`handNext`; `GET /api/tv/play/<id>?ahead=1` isn't counted
  as playing). When a video ends with the app out of sight, the app starts that one itself (`PlayerLink.setNext`;
  bridge `setNext`) and tells the page (`{type: "advanced", from, to}`), which follows it without loading it again
  (`open(id, {adopted: true})`, `NativeEngine.adopt`). Not Autoplay's picks: out of sight, only a list or your
  queue goes on (the owner's pick). Not after a Short (but your queue), not when the sleep timer ends with this one,
  not after Up next's Cancel. On screen, the page starts the next one as before.
- **Nothing plays after a Short** but your own queue (the owner's pick; the audit's Short went on into a 13-minute
  video). The server marks a video as a Short when its details are 3 minutes or less and taller than wide (`ytv.norm_watch`).
- **Holding left or right to seek [UX note]:** 10 s steps for the first 2 s held, then 30 s, then a minute, a step
  every 150 ms whatever the remote's repeat rate (`SeekExtras.heldStep`), on the focused bar and with the controls
  hidden; the time over the bar in bigger type on TVs. Before: flat 10 s steps at the remote's 20 a second, 9 minutes in
  3 s.
- **Long videos' time [P2]:** an hour or longer, the place has its hour too ("0:00:39 · 3:24:06"; `ControlsStyle.hourPlace`).
- **Android's now playing [m3]:** the album field (shown as "null") says Encore TV. The empty session left after
  leaving is still there (needs the box).
- **Playback health on Server stats (the owner's pick).** The page counts, for the video playing, how long it played
  and how long it waited to load once it had started (not its start, nor just after a seek), and how many times it
  stopped to load (`healthTick`), and sends it with the heartbeat (`/api/tv/playing` `health`); Server stats lists the
  last 30 plays with the share loading, the stops, the quality and the way the device reaches the server (Playback
  health). Over 2% shows in the warning colour. In the diagnostics export too.
- **Stalls [B3] and slower starts [m14]: being looked into.** The box's log shows the data arriving far too slowly in a
  stall (0.3 s of video per 6 s), not a decoding problem. YouTube from the owner's home is fast and steady (70–110 Mbps
  per 4 MB piece, no refusals), and the audit's video needs 1.5 Mbps (AV1 1080p50). The server (iota) is at another
  site, 63 ms away; one connection to it from home carries about 14 Mbps. The box lost its 720p quality in the
  reinstall for the new TV key (its settings weren't kept on the server yet), so it starts on Auto. The server's side
  of the audit's session (Server stats → Speed → Export) is what's next; the owner picked "fix the cause only" (no
  automatic quality changes), and the box's default quality waits for that.
- **The debrid service's "not cached yet" clip (the owner, 2026-11-04).** A version Real-Debrid doesn't have yet ("❌ Not
  Ready (RD)") plays a few seconds of "The media you tried to play is not cached yet… try again soon" (asking for its
  link is what makes the addon add it to Real-Debrid); its end counted the episode as watched (Trakt, AniList) and the
  next one started. Now: Encore reads Ready / Not Ready from a version's text (`addons.cached_of`: ⚡ Ready, ❌ Not Ready,
  [RD+], [RD download], Cached / Uncached, ⏳; the version's `cached`); when it picks by itself (none picked, the next
  episode, a version that fails) a Ready one comes first (`Titles.best`, `api_tv_addon_play`); a movie's or an
  episode's file under a minute, or under 3 minutes when the version is big or says Not Ready, is that clip
  (`isClip`): never saved or counted, and the next best version plays from where you were ("Not on your debrid
  service yet: trying …"). The server never counts a movie's or an episode's place, nor tells Trakt, for a file under
  90 s (`MIN_REAL_S`). How to get a version or a whole season pack Ready without the clip: the owner's page
  "Getting versions Ready on Real-Debrid" (artifact HTciJorRaV8zZrwWpnrGQG).
- **Getting a version ready on Real-Debrid (the owner's picks, 2026-11-04; `server/debrid.py`).** Each profile may add
  its own Real-Debrid API key (Account → Movies & shows → Real-Debrid; checked with Real-Debrid's `/user`, kept like the
  Trakt sign-in in `tv_debrid`, never sent to a page). In Versions… a version only gets a short mark ("⚡ On RD", "⏳ RD
  40%"; the owner, 0.2.135: "too much explanation for people just wanting to watch tv"); **holding it** (hold OK, a
  long-press, a right-click: `Menu` items with `hold`, `rdMenu`) opens what Real-Debrid thinks. There, **Get it ready on
  Real-Debrid** (a season pack: "Get E1–6 ready", from any of its episodes; `addons.pack_of`) adds its torrent to the
  account by its hash (`addons.hash_of`: the stream's `infoHash`, or one its text carries: AIOStreams' format with
  `{stream.infoHash}`; never one in its link; a hash in the lines isn't shown) and picks its video files. Nothing plays,
  and the addon's links aren't asked. Encore looks every 10 minutes for an hour (`DEBRID_CHECK_EVERY`, `_FOR`), shows how
  far along it is under the version, and a bell alert ("Ready on Real-Debrid", on the phone too) opens it. A version
  done counts as Ready when Encore picks. The next episode ahead (the owner's idea): a minute into an episode, the server
  looks at the next one's versions and, with none Ready, asks Real-Debrid for its first Not Ready one that says its
  torrent (`/api/tv/debrid/ahead`, once a day per episode). Not in kids profiles. Tests: a fake Real-Debrid in
  `tests/mock_media.py` (`rd_api`); nothing is ever sent to the real one.
- **What else the key does (the owner's second page, 2026-11-04, every pick taken).** While it gets ready: how far, how
  fast, how many share it, time left (`debrid.public`); nobody sharing it after 10 minutes: "Nobody is sharing this one",
  with Get the next one ready; the account fetching all it can (`/torrents/activeCount`): the job waits and is added by
  itself when there's room (a day at most), and Server stats says "3 of 25 downloading". A version whose torrent is on
  the account (downloaded) is Ready whatever the addon's list says and **plays straight from Real-Debrid**: the file's
  link (by its name for an episode in a pack: S01E03, 1x03, an anime's own number; a movie: its biggest video) is
  unrestricted on the server (`debrid.direct`, kept 3 hours) and relayed as usual; any trouble there (a link that fails)
  and the addon's own link plays. Under such a version, "On your Real-Debrid: the file's details" (Real-Debrid's
  `/streaming/mediaInfos`: length, sound languages, subtitles in the file, HDR) with Play it and, where Real-Debrid has
  one, its lighter copy (`/streaming/transcode`, `?light=1`). Two episodes before a season ends, the next season's first
  episode is looked at too, a season pack first. Premium: looked at once a day; a bell alert 7 days before it ends and
  the days left on Account. Tidy: a torrent Encore added goes from the account two weeks after it last played
  (`DEBRID_TIDY_AFTER`); Your Real-Debrid (#/debrid, from Account) lists the account's torrents with Remove. Only the
  next episode and season are ever asked for by themselves (nothing nightly: the owner's pick). The real Real-Debrid
  answers these as its API documents; only the fake one has run them.
- **What the owner's AIOStreams format says, read (0.2.133).** Names "FHD" / "HD" / "QHD" are 1080p / 720p / 1440p ("HDR",
  "UHD" and "DTS-HD" aren't "HD"); "⏱️ 23m:40s" is the file's length (`length`: a version that doesn't say Ready or Not
  Ready, playing a file under 3 minutes and a fifth of that, is the "not cached yet" clip too); "🌱 37" is how many share
  its torrent (`seeders`: the next episode or season ahead, and "Nobody is sharing this one", pick the one most share).
  The torrent's hash (0.2.134): from the stream's `infoHash`, else its text (`{stream.infoHash}`, hidden), else its
  link's path when that holds exactly one 40-character hash, as Comet's, Torrentio's and Meteor's do (read, never
  fetched). On the owner's AIOStreams the format's `{stream.infoHash}` came out empty; the links gave every one.
- **Trakt's live progress goes in order:** each profile's scrobbles are sent one at a time from a queue
  (`trakt_queue`); two heartbeats a moment apart ("playing", then "stopped") used to go in two background tasks that
  could reach Trakt the wrong way round, leaving it thinking the episode still played.
- **The second Play/Pause from the TV's home screen [m13] (app 1.0.178):** the audit's numbers (1.3 s played in the 2.6 s
  after the press) say it did pause, and something played again a second later: Match the TV's frame rate. Leaving
  Encore resets the TV's mode, but a track change just then still started a switch behind the home screen: it paused,
  the TV couldn't switch (Encore not showing), and its 4-second fallback played again over the press. Now no switch
  starts out of sight (`MainActivity.started`), and leaving drops one under way: what it paused plays on at once, and
  its late "play" (numbered, `holdSeq`) never lands. Not yet tried on the box (the TV wasn't free).

## Who's watching?, a TV locked to a kids profile, and the adult's phone (0.2.132, app 1.0.177)

The rest of kids part 2 (`docs/kids-profile-plan.md`; the owner: "Go ahead with your best judgement").
- **Who's watching?** (`server/devices.py`, the page's `Who`): each device gets its own cookie (`encore_device`) at a
  sign-in, and the profiles signed in there stay on it until they sign out there. A TV box shows them, with their kids
  profiles, as the app starts, when there's more than one (the owner: "Don't show a profile screen unless there are
  more than 1 profile"). An adult's profile takes its PIN if it has one; leaving a kids profile always takes a PIN.
  Account has Switch profile; Who's watching? has Add a profile (sign in here, the others stay).
- **Locked TV:** Account → Kids profiles → Lock this TV to it. It goes into it now and starts in it every time (the
  app starting, back after 15 minutes away, 30 minutes unused). The adult's PIN takes it out for now; Unlock is on the
  kid's card, on any of the adult's devices.
- **Taking over the kids' TV:** the adult's phone lists their kids' TVs (Cast, the remote) and drives them; the TV stays
  in the kids profile, so its rules go on (a title over its level, or bedtime: refused, saying why).
- **Asks on a closed phone:** the app checks every 15 minutes or so (`KidAsks.kt`), and the notification has Yes, No
  (and Always for a title); open, the page's bar has them at once. No push service to run (the pick made for the owner).

## Kids profiles, part 1 (0.2.130)

See `docs/kids-profile-plan.md` (the owner's answers and the design). A kids profile is attached to an adult; its
sessions are denied by default (`kids.gate`); movies, shows and anime only at or under its age level by their US rating
(unknown: hidden, unless allowed); YouTube through Restricted Mode (`YouTube-Restrict: Strict`) and the adult's
channels; no comments, downloads, casting, Trakt, AniList, alerts or settings. The adult's PIN takes a TV out of it.

## Trakt in full, anime from Trakt, and an anime's place under both its ids (0.2.128)

The owner, 2026-11-04: an anime watched on Trakt didn't show as watched or watching in the app; "Can we sync trakt
better?"; and "check over ... my last place if I stop in the middle of an episode".
- **Everything watched on Trakt** (`trakt.watched`: `/sync/watched/movies` and `/sync/watched/shows`, not the last 200
  plays) goes into the watch log every 6 hours: when For you is built, on connecting, and when the Anime tab's list is
  opened (`trakt_import_due`). One import per profile at a time; each title is written once.
- **Anime from Trakt** (`anime.from_trakt`): a show's season that can only be one AniList anime (`animemap.imdb_season`)
  moves the Anime tab's list to the furthest episode watched there, and AniList with it. The owner's rule: whichever is
  further along wins (`TRAKT_RULE`), so Trakt only moves it forward, and a finished one stays finished.
- **Set by hand** (the owner: "an easy option to reset ... and set it to a new episode"): an episode's menu (hold OK,
  long-press, right-click) has Watched up to episode N and Not watched from episode N; the list menu has Start over;
  the − button counts too. A hand set (`reset` on `POST /api/tv/anime/list`) keeps its time in the entry's title
  (`reset`), and Trakt's watches from before it no longer move it. A planned or finished one set to an episode is
  Watching. Holding OK works on anything marked `data-hold` (SpatialNav sends it a `hold` event).
- **Your place in an anime's episode** is under both its ids (`anime.position_aliases`, in `GET /api/tv/positions`):
  the Anime tab plays by Kitsu id, Movies & shows by IMDb id and season; the newer place wins under both.
- AniList keeps only which episode you're on (no place inside one).

## Trakt live progress, its kept places, and How was it (0.2.129; the roadmap's item 5)

- **Live progress** (`trakt_beat`, from each device's heartbeat, which now carries the length): only a change goes
  to Trakt, per device: playing → `/scrobble/start`; paused, or stopped or moved on partway (under 80%) →
  `/scrobble/pause`, so Trakt keeps the place for any app. Finishing (the position route, 90%) → `/scrobble/stop` at
  100% (watched, its kept place dropped); if Trakt refuses that, `/sync/history` as before. An anime played by its
  Kitsu id goes by its IMDb id and season when the map is sure (`trakt_what`); YouTube never goes.
- **Trakt's kept places** (`/sync/playback`, in any app; fetched every 10 minutes, in the background): in
  `GET /api/tv/positions` when they're newer than Encore's own, from 1% to under 90% (runtime × progress), so a title's
  page offers Resume there. Remove from Continue watching removes Trakt's too. Not in the Continue watching row itself.
- **How was it** (`Rate` in the page; `POST /api/tv/trakt/rate`): the first time a movie, or a show's last episode
  (the last in its list, with nothing still to come out), is finished with Trakt connected, the position route says
  `rate`; the page asks once nothing plays (not over the credits, Up next or another menu): 1 to 10 or Skip, to
  `/sync/ratings`. An anime's score goes to AniList instead (its own question).

## A device's own settings, kept on the server (0.2.126, app 1.0.175)

The owner, 2026-11-04: reinstalling the app (for the new signing key) reset the box to Standard player controls, and
the page's choices kept on the device went too.
- **What:** the app's own settings (Player controls, darken, frame rate, audio delay, pause when the TV is off), and the
  page's kept on the device (`DeviceSettings` in `web-tv/app.js`): card layout, focus pane, captions, HDR, and the
  profile's quality, speed, Autoplay, Hide watched, Sound for YouTube, version picks, subtitle timing.
- **Where:** `tv_device_settings` (per profile and device; the newest 10 devices), `GET/POST /api/tv/device-settings`.
  The device is the app's key for it (`Bridge.deviceKey`: a hash of Android's id for the app on that device, which a
  reinstall with the same signing key keeps). Browsers have no such key: nothing is kept for them.
- **When:** saved a few seconds after a change, every 10 minutes, and when the app goes out of sight. A fresh install
  (the page's storage has no `tv.device` mark for this key) asks once: what was kept goes back where this install has
  nothing, the app's own through `Bridge.setDeviceSettings`, then the page reloads and says "This TV's settings are
  back". A new box takes the profile's newest other TV's, all but the audio delay (that's the other TV's receiver).
- **Not kept:** the app lock (it needs this device's screen lock), the server address, sign-ins.

## The onn 4K Plus QA report, first fixes (0.2.124; the app parts need the app update)

The QA session with adb on the owner's onn 4K Plus (app 1.0.173, server 0.2.120) found 8 major and 11 minor issues.
Fixed here (the owner's choices in quotes):
- **B2 Up next named one video, another played:** the card is made ~10 s before the end, the pick at the end; a video
  found to be watched meanwhile (Hide watched) changed it. The card now follows the pick while it's up.
- **B4 Back walked through every tab (14 presses):** the page tells the app what it shows (`Bridge.setBack`): a tab
  (`TOP_TABS`) → Back goes Home; Home → "Press Back again to leave Encore TV" (the owner's pick), then leaves.
- **Leaving the app (Back on Home):** "videos stop, music goes on": a video stops; Sound only or a YouTube Music track
  (a "… - Topic" channel) plays on (`Player.leaving`).
- **OK with the controls hidden pauses at once** (the owner's pick; the onn remote has no play/pause key) and shows
  the controls on play/pause.
- **Home's first focus:** "the first YouTube row" (Live now, subscriptions, For you, Watch later, in the profile's
  order), not the banner's Play (one OK started a movie). The early landing waits for a YouTube row.
- **B5 the corner player trapped the remote:** a held Down at the bottom of a page stays there; Down never leaves
  the page for the side menu; when the corner player closes the remote lands back on the page; while typing in a
  box the corner player steps aside (m1), and pages scroll clear of it.
- **B6 History listed a video many times:** the History page shows each video once, at its latest play (the log
  itself is kept: For you weighs repeats).
- **B7 a search that never came back:** its answer is shown even if the page was redrawn meanwhile (its spinner
  still up for those words); 25 s, then "YouTube took too long to answer" with Try again.
- **m2 Next was slow (4.5–8 s):** in a list or the queue, the next video is looked up 15 s into the one playing.
- **m3:** a JSON null no longer reaches the media session as "null".
- **B1 an album stopped after one track out of sight:** not found by reading the code. Now, out of sight, the next
  one starts straight in the player (no page change), and Server stats gets a line if it still doesn't start. The
  next QA run tells which.
- **Not yet:** B3 stalls (15–30 s; need the server's Speed and Bandwidth around one), B8 the black screen at launch
  (needs the box), and the minors m4–m11, P1 (next round).

## Coming this week and Remind me (0.2.123)

The owner's choices: one Home row for shows and anime (it replaces "Anime airing this week"); cards with a day badge;
opening one goes to the show's page, which has Remind me.
- **Coming this week** (`GET /api/tv/coming`, alerts.py; Home row `coming`, `comingCard`): the next 7 days' episodes of
  shows you follow, anime you're Watching (AniList's next airing) and your reminders, one card per show (its first
  episode; "+3 more" after it), soonest first. The badge: "Today 9:00 PM", "Tomorrow", "Thu" (an addon episode with
  only a day keeps that day; no time-zone shift). Opens the show's page on that season, or the anime's page.
- **Remind me** (`POST /api/tv/reminders`, store `tv_reminders`): on a show's page you don't follow (its next episode
  with a date) and an anime's page not on your Watching list (its next airing). The server finds the release time
  itself (the show's episode list, AniList), refuses one that's out already, and keeps it until 2 weeks after.
  Once it's out it's an alert like a followed show's (the same key, so a followed one is told once): the bell, and
  the phone app's hourly check. Reminders show in Coming this week, marked with a bell.

## Type with your phone (0.2.121; the notification needs the app update)

The owner's choices: the phone's remote always has a box, and it also pops up (with the keyboard) when the TV opens a
text box; any text box; live, letter by letter; with nothing open on the TV, typing opens its Search as you type; a
notification only while the phone controls the TV, with a switch to turn it off; with Encore's PIN lock on, unlock first.
- **The TV** (`TypeIn` in web-tv/app.js): a box is open while TextLock lets you type in it (OK on it, with a remote), or
  while it has the focus (a browser as a screen). It tells the server (`POST /api/tv/screens/<id>/text`: which box,
  its name, its kind, what's in it; never a password's contents), and the phones watching that screen hear
  `{type: "text"}` on their stream (the screens list has it too). A phone's `type` command (the whole text each time,
  300 characters at most, no control characters; `enter`) goes into the open box, or the box it names; with none,
  the TV opens Search and types there, so its suggestions follow. Enter submits the box's form.
- **The phone's remote** (`renderRemote`): "Type on <TV>". When the TV opens a box: "Typing on <TV>: <its name>", what's
  in it, the focus and the keyboard. A password box is a password box on the phone too.
- **The notification** (`TypeNote` in the page, `TypeNotify.kt` in the app): when the TV opens a box and the remote
  isn't in front, a heads-up notification "Type on <TV>" with a reply field; the reply types it and presses Enter.
  A password box or the PIN lock on: no reply field, the tap opens the remote (after the PIN). Turn off on the
  notification, or Account → Type on your TV. Only while controlling a TV: Android puts a closed app to sleep and
  Encore has no push service, so this is what works without a permanent notification (the owner's pick).

## Notification and lock-screen Play / Pause while controlling a screen: checked (0.2.120)

The owner asked to double-check this in Encore, Encore TV and Gizz Tapes. How it works in all three (the same code):
the page tells the app what the screen plays (`castState`); the app's PlaybackService swaps its media session's player
for `CastRemote`, a stand-in that plays nothing, so the usual notification and lock-screen controls show the screen;
their buttons go back to the page (`{type: "cast", cmd}`, the `encore-cast` / `gizz-cast` event), which sends them to
the screen like the remote page does. Nothing on the app side blocks them (all controllers may play and pause), and
nothing pauses the page in the background.
- **Fixed:** with a PIN lock (0.2.118), a phone that was only controlling a screen locked as soon as it went out of
  sight (nothing played on the phone itself), so the server refused the notification's and lock screen's Play / Pause.
  Controlling a screen now counts as use, like playing (both sites; Gizz Tapes has no PIN lock). Tests: the music
  page (native_bridge_test) and the Encore TV page (tv_web_test) lock the phone with a PIN on while casting and press Play.
- Still to try by hand on a phone: the lock screen after the phone has been locked for a long while (Android's battery
  saving), and Chromecast.

## New layouts: focus pane, backdrop cards, episode cards, Spotlight (0.2.120)

The owner picked all four from a brainstorm of layouts and card styles.
- **Focus pane** (`FocusPane`, the 10-foot layout only; Account → Layout → Big preview at the top, on by default): the top of the screen shows the card you're on, like a TV's home screen: its backdrop, logo or name, what it is, its description and how far you got. It changes 90 ms after you land on a card, so fast scrolling stays smooth. Browsing pages only (Home, the Watch tabs, Search, lists, channels), never the player. The page scrolls in the space below it (0.2.122: it used to scroll under it, cutting rows off, the owner's photo), and the row you move to goes right under it with its heading (`reveal` in SpatialNav; a card too tall for that goes to the middle). Each card says what to show (`FocusPane.note(key, d)`, a `data-fp` attribute), so the pane never asks the server.
- **Backdrop + logo cards** (`CardStyle`, Account → Card style, on each device): movies and shows as wide cards, the title's backdrop with its logo on it (its name when there's no logo), instead of posters. The addon's `logo` is now kept with each title (`addons.clean_title`).
- **Episode cards with time left**: an episode in Continue watching, New episodes and Next up shows "S2 E3" on its still, and "Episode name · 18 min left" under it (`timeLeft`).
- **Spotlight** (a Home row, first by default; Edit Home hides or moves it): a big banner for what you're watching and new episodes of shows you follow, up to 6, each title once (an anime by its AniList id). Backdrop, logo, what it is, its description, Resume or Play, More info. It moves on every 9 s, but never while the remote or the mouse is on it, or the page is out of sight; its dots pick one. On a TV with the focus pane on it's left out (the pane does the same job). Server: `GET /api/tv/addon/spotlight`.
- Edit Home: a row a profile saved without (a new one, like Spotlight) now comes back in its usual place, not at the end.

## The Search page asks what to search; three new themes (0.2.119)

- The owner: "Don't assume one or the other". The Search page (the bottom menu's Search, and the top bar's box) has a switch: YouTube, Movies & shows, Anime (only those the profile has). Nothing picked yet: it asks, with no YouTube suggestions assumed; after a pick it starts there (`SearchSrc`, per profile on the device). Switching keeps the words. Movies & shows and Anime reuse the Watch tabs' results (`titleResults`, `animeResults`).
- Each tab still searches its own (the owner's choice): Home's box and the mic always YouTube (`s=yt`), Movies & Shows one shared box, Anime its own. YouTube links in Encore (Watch on YouTube, recent searches, shared YouTube search links) say `s=yt`.
- Themes (web-shared/theme.js, the owner's picks): OLED Black (true #000: an OLED's pixels or a TV's backlight zones off), Sakura Night, Retro CRT.

## PIN lock for browsers and the phone apps (0.2.118)

- The owner: "web browser lock without passkey. Maybe a simple pin for when the website has not been active for a while". Decided: enforced by the server; locks when the page goes out of sight, plus an idle time; browsers and the phone apps (both sites: Encore and Encore TV); playing counts as use.
- `server/pinlock.py`: a profile's PIN (4 to 8 digits, hashed like a password, table `pin_locks`) and idle time (5 / 15 / 30 / 60 min, default 15). Each session's state (`session_locks`): locked, last active, exempt, wrong tries. `gate()` runs on every signed-in API request: a locked session gets 423 for everything but /api/lock/state, /api/lock/unlock, sign-out, and (GET) the alerts check and pictures (a phone's notifications). Over its idle time a session locks by itself; stream requests count as use.
- `web-shared/pinlock.js` (both pages): says when the page is in use (keys, taps, something playing: at most once a minute), locks it at once when the page goes out of sight with nothing playing (a hidden or closed tab, the app in the background, or playback stopping while hidden), and shows the lock (a number pad for phones and remotes; a keyboard types too) when the server says so; both pages' api() show it on a 423. Account → PIN lock: set, change (the current PIN, unless signed in within 10 minutes), remove, idle time.
- 5 wrong PINs in a row end that session (sign in again). A forgotten PIN: sign out and in with the password; a fresh sign-in can set a new one. TV boxes (the Encore TV app on a TV, by its User-Agent and the page saying so) never lock.

## Skip intro for regular shows (0.2.116)

- `server/introdb.py`, the page's `Sponsor.loadShow`. For an episode of a show that isn't anime (anime: AniSkip first):
  1. The server gives the addresses (GET /api/tv/shows/skips/series/<item>?len=): TheIntroDB (`/v4/media?imdb_id&season&episode&duration_ms`), then IntroDB (`/segments?imdb_id&season&episode`), by the show's IMDb id. The page asks them itself, in order, stopping at the first with the episode: TheIntroDB's terms want lookups from the viewer's device, never a server asking for several people. The page's Content-Security-Policy allows exactly those two origins (`introdb.origins()`).
  2. Their intro, recap and credits become the same segments as anime's (the app's Skip button, or the page's). Known credits past halfway are also when Up next comes.
  3. Nothing there: the intro learned on this server for the show's season (or its best-seen other season).
- **Learning:** a skip forward by hand (one jump, or presses close together: they add up until 4 s pass) of 20 s to 3 min, starting in the first 10 minutes and first third of an episode, is sent to the server (POST …/learn), which keeps one intro per show and season for every profile (`introdb.merge`: the same one averaged in, a different one replacing one seen once). Jumps that land at a known segment's end (the Skip button's own) don't count.
- **Contributing:** with the profile's own TheIntroDB key (Account → Shows; kept on the server, table `tv_introdb`, never sent to a page) and no community intro for the episode, a learned skip brings "Send this intro (m:ss–m:ss) to TheIntroDB?"; Send posts it from the server with that key (`/v4/submit`, the file's length too). TheIntroDB reviews it before it's public.
- **Settings:** `show_skip` {intro, recap, outro}: Show a Skip button (default, the owner's rule), Skip automatically, Do nothing; Account → Shows.
- Env for tests: `THEINTRODB_URL`, `INTRODB_URL`.

## Frame rate, sync nudges, and the playing page (0.2.115)

- **Match the TV's frame rate** (`FrameRate.kt`, TV boxes): once the video's frame rate is known (its track), the TV switches to the display mode with the same resolution whose refresh rate is the nearest whole multiple (within 0.5 %; 24 Hz before 48 or 120), through the window's `preferredDisplayModeId`. Playback pauses until the display says it switched (or 4 s), then plays on. The TV's own mode comes back when Encore is left, the player stops, or the setting goes off. Account → Match the TV's frame rate: everything (default, YouTube too), movies & shows only, off (per TV, `Prefs.frameRate`).
- **Subtitle timing** (per version): the app's subtitle renderer gets a clock moved by the offset (`Sync.kt`, `ShiftedText`, in PlaybackService's renderers), for subtitles in the file and the addon's; a browser moves each cue (`AddonSubs.timing`). 0.25 s steps, ±10 s. Remembered on the device per version (`SubShift`, the last 300), sent to the app with each video (`subShift`); the app's changes come back as `{type: "subshift"}`.
- **Audio delay** (per device, the app): the audio output reports its position moved by the delay (`SoundSink.getCurrentPositionUs`), and the picture follows that clock, so the sound can go earlier (a receiver or Bluetooth that lags) or later; passthrough too. 50 ms steps, ±1 s. In the app's Audio & subtitles, its Audio list.
- **The playing page** (a movie or an episode, `renderPlay`, `aboutPlay`): when the episode aired and how long it is, its description, a line about the show (year, genres, rating; its summary, two lines, a tap for all), the version folded into one line that opens to the addon's own lines (`versionLine`, drawn again when another version takes over), and the rest of the season (a tap plays one, in the version most like this one; watched ones marked).

## A version that won't play: the next one by itself (0.2.114)

- `otherVersion` in the player (web-tv/app.js): a movie's or an episode's version that fails goes on to the best of the rest (`Titles.best`: the most like it, only ones this device plays, `Titles.webOk`), from where it was, with a toast naming it, and a line on Server stats ("trying another").
- Up to 3 versions in a row; then the error, with how many were tried and "Versions… on its page". The count starts again once one has played 5 s.
- A version that never started goes straight to the next; one that played and then failed is first tried once more as it is (a dropped connection), as before. Losing the server itself (HTTP 502–504, offline) still reconnects instead.
- Browsers: a file that won't load now counts as a failed start (it used to sit black with no message).
- The next episodes then start in the version that worked (it becomes the one to be like).

## Up next card and sleep timer (0.2.112)

- **Up next** (`UpNext` in web-tv/app.js; the app's own card `UpNextCard.kt`):
  - Episodes: at the credits, from the anime's AniSkip credits time, else 30 s before the end. A countdown when Autoplay is on, as long as the profile's Account → Next episode after says: 10 s, 30 s (the default), 1 minute, or Wait for me (no countdown). It gets its full time: an episode ending under it waits for it, so the credits' last seconds don't cut it short (the owner, 2026-12-10: "add extra time while watching TV shows before it auto plays the next"; it was 10 s and the ending moved on at once). With Autoplay off, or Wait for me, the card shows with no countdown and nothing starts unless you press Play now. Kept on the server under the profile (`tv_next_wait`: 0, 10, 30 or 60), so it's the same on every device.
  - YouTube: the last 10 s, only when something would play on by itself (Autoplay, the list you started from, or your queue).
  - Play now plays it at once. The countdown running out is automatic, so "Still watching?" may ask first. Cancel (or Back) means nothing plays after this one; rewinding to before the credits, or playing the same one again, brings the card back there.
  - Not with the sleep timer set to the end of this one. Movies: none.
- **Sleep timer** (`Sleep`):
  - At the end of this episode or video, or after 15 / 30 / 60 / 90 minutes. Set from the player (the page's More list, the app's More list: `MainActivity.sleepMenu`) or from a phone's remote (command `sleep`, values `tv.SLEEP_CHOICES`). The TV keeps the time; its state tells phones what's left.
  - The sound fades over the last 30 s (the app: `PlayerLink.sleep`; an even fade to the ear), then it pauses at full volume again (a press on Play later isn't silent) and the screen goes black: the app's Screen off with its own note; a browser, a black cover. Any button brings the picture back, paused where it was.
  - A press during the fade keeps you watching: the timer goes off and the sound comes back.
  - The owner's TV turns its backlight off on a black picture, so this is the "TV sleeps" part; the app doesn't power the box off.

## Notes over the video (the page's half in 0.2.185; the app's on `roadie/video-notes-app`, not published)

- The page's notes about playback ("That version wouldn't play: trying …", "Nothing plays after this one", "Finding the
  next episode…", English audio getting ready, the sleep timer, HDR, Shuffle, "No channel 12"…) are on the page, which
  the app hides while a video fills the screen. Only those (the owner's pick, 2026-11-07: not "Added to Watch later"
  and the like) are marked `playNote()` in web-tv/app.js; `toast(msg, ms, action, overVideo)` hands those to the app as
  well (`EncoreTVAndroid.note(text, ms)`; an app from before hasn't it), and the
  app shows it over the video (`VideoNote.kt`: at the top in the middle, Encore's dark grey, bigger on a TV) for the
  page's time, kept between 1.5 and 10 s. Only while the page is hidden and not in the little window; gone at once when
  the page shows again (its own note is there). The text only: a note's button (Undo) stays on the page.

## Alerts (0.2.111)

- What: new episodes of shows you follow, anime you're watching (an episode past where you are), and new videos from YouTube channels with a bell (Bell, next to Subscribe on a channel's page; settings `tv_bells`, up to 100). The last week's.
- Where: the bell at the top of every page (on a TV, at the bottom of the rail, above Account) counts what's new since you last looked; New for you (#/alerts) lists them, newest first, and clears the count; Home has a New for you row.
- Phones: the Encore TV app checks about once an hour (WorkManager) and notifies, never between 22:00 and 08:00 on the phone's clock. Pictures come through the server's own picture proxy. A TV box never checks. Account → Alerts switches it off for that phone.
- "New" means when Encore first saw it (server `tv_alerts`), not the release date: release dates of episodes are days, not times. A profile's very first look counts everything already out as old, and so does a phone's first check, so turning alerts on never brings a burst of old ones.

## "Still watching?" (0.2.108)

Episodes that play on by themselves (Autoplay) ask before the next one starts once 3 in a row have started with
nothing pressed, or after 3 hours; YouTube's Up next only after 3 hours (short videos would ask every 15 minutes).
Never while you're only listening: the app's Screen off (`Bridge.screenIsOff`) or Sound only. Presses count on the
page, on the app's own player (`Bridge.idleMs`, from `MainActivity.dispatchKeyEvent` / `dispatchTouchEvent`), and a
phone's commands. The app asks with its own dialog over the video (`askStillWatching`: Keep watching, focused, or
Stop; the answer comes back as `{type: "stillwatching", id, go}`); a browser with the Menu. Stop, Back or no answer:
it stays stopped (nothing downloads). Older apps can't report presses on their player, so they never ask (`Still`
in web-tv/app.js).

## Sound (0.2.107 page, app after it)

The player's Sound button: Off, Even volume, Clear dialogue, Night, Custom. Remembered per show or movie
(`Titles.picks(...).sound`), YouTube one for all videos (`ukey("sound:yt")`), else Account → Sound (`tv_sound`).
Design and numbers: docs/encore-tv-plan.md §H.


## Twitch, from Ganymede

A Twitch tab for admins: the channels a Ganymede server records (github.com/Zibbp/ganymede) and their finished
streams, newest first, each playing in Encore's player. Not for other profiles or kids profiles (enforced on every
route). No watch progress (nothing about a stream is kept).

**Setting it up.** Ganymede's web service (named `ganymede`, port 4000) and Encore share a private Docker network:
`docker network create --internal encore-ganymede`, join Ganymede to it, then in Encore's `.env`:
`COMPOSE_FILE=docker-compose.yml:docker-compose.ganymede.yml` (list `docker-compose.override.yml` and any other
override files you use too: naming `COMPOSE_FILE` turns off the automatic one) and `GANYMEDE_URL=http://ganymede:4000`.
Without `GANYMEDE_URL` there is no tab and there are no routes. The override joins Encore's `tailscale` service to the
network (Encore uses its network), so Ganymede can reach Encore's ports there too; Encore still asks for a sign-in.

**How it works.** `server/ganymede.py` is the only thing that talks to Ganymede: its read API (channels, videos) and
its files under `/data/videos` (MP4, or HLS with fMP4 pieces), passed on with Range. Browsers get only Encore's own
`/api/tv/twitch/...` addresses; ids must be UUIDs, file paths are checked, redirects aren't followed, and Ganymede's
own error text never reaches anyone. Today's page: Library → Twitch (`#/twitch`, playing as `#/play/tw:<id>`). The new
look: Twitch in the side rail, and in the You menu on a phone (the fork's `app/twitch/page.tsx`,
`lib/encore/twitch.ts`, items `twitch:<id>`). Tests: `tests/test_ganymede.py`.

Chat and chapters (0.3.11): a stream's chapters (Ganymede's category changes) are on the seek bar; its chat shows beside the picture, in step with it (`GET /api/tv/twitch/chat/<id>?from=`, 120 s at a time). Emotes and badges come out of Ganymede's own records, through Encore. 

Casting and the TV (0.3.12): a stream casts to a TV running Encore TV (not a Chromecast), and only to a profile that has the tab; the phone's remote shows its chat in step with the TV. On the TV app, Down switches the chat on or off over the video, see-through; it's remembered, and the remote stays the player's (`Bridge.chatOver`: the page is drawn over the video, showing only the chat, without taking focus). Holding Left or Right on a long video speeds up further (up to a hundredth of its length a step, at most 5 min).

The phone's remote for a stream (0.3.13): the chapter playing and marks on the bar, previous and next chapter, jumps of 1 and 5 minutes, Chat or Chapters (a tap jumps there), the TV's arrows and typing behind TV buttons, Chat on TV (the `chat` command: the same switch as the TV's Down), Full screen for the chat, and in the app on a phone Pop out (`Bridge.popChat`: the app in an upright picture-in-picture window). A jump holds its place for up to 5 s against a report the TV sent before it got there.
