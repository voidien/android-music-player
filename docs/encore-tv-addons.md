# Encore TV: movies and shows (Stremio addons, such as your AIOStreams)

Flag `tv_addons` (off until switched on in Profiles & server → Server settings, then per profile). Replaces Stremio for watching what your own AIOStreams
(or any Stremio addon with links, not torrents) finds, inside Encore TV, with each Encore profile using its own
addon.

## Using it

1. Music site → Profiles & server → **Server settings**: switch on **Movies & shows** under New features. If your
   AIOStreams runs on your home network or over plain http, list it under "Addons on your network" (host:port, e.g.
   `192.168.1.10:3000`). (Before 0.2.79 these were `.env` lines, `ENCORE_FEATURES` and `TV_ADDON_HOSTS`; a value still
   there is copied to the page once. `settings.py`, `store.server_settings`; applied at once, no restart.)
2. **Who may use it**: Account → Manage profiles & server (in Encore or Encore TV: the same page). Each profile has **Movies & shows** and **Anime** switches
   (off for new and existing profiles, on for admins), **Only admins change their addon** (a lock), and
   **Set up addon…** (the admin pastes the profile's link and picks how versions play; the link isn't shown again,
   to anyone). Without the switch, the profile's pages don't show the tab and the server answers 404
   (`store.tv_access`, `app.has_feature`).
3. Each profile, Encore TV → Account → **Movies & shows** (unless locked): paste the AIOStreams install link (Save & Install →
   Direct Manifest URL, `…/stremio/<uuid>/<password>/manifest.json`). Versions always play **through Encore**: the
   server fetches them, so the debrid service and the addon only ever see the server's address (*Directly (app)* was
   taken out in 0.2.135, the owner: "Don't let streaming from RD or aios plugin come from anywhere but the server IP").
4. **Watch** (one item in the menu; tabs Movies | Shows | Anime, the last one used opens next time). Movies and Shows: Continue watching, a row per catalog, search; a title's page has Play / Resume and
   Versions…; a show's page has its seasons and episodes (an episode opens its versions; OK plays the first).
5. Optional, for Discover and For you: a free TMDB key (themoviedb.org → Settings → API; the v3 key or the read
   access token), on Server settings → TMDB, with the country whose streaming services Discover shows (default your
   `YT_LOCATION`, else US). **Test** says whether TMDB takes the key.
6. Optional, Trakt: create an app at developer.trakt.tv (a Development app; Redirect URI `http://localhost/`, which
   Server settings → Trakt fills in: the same in both; nothing opens it, Encore signs in with a code; only you and
   the Trakt accounts you add to the app can connect) and enter its Client ID on Server settings → Trakt (new Trakt
   apps have no secret: the device sign-in works without one; sign-ins last 7 days and renew by themselves). Each profile then connects its own Trakt on its Account page (a code
   entered at trakt.tv/activate on a phone).

## Audio, subtitles, HDR

- **Picking:** in the Encore TV app a movie or an episode has its own **Audio** and **Subtitles** buttons (the big
  controls: buttons with their names written on them; the standard controls: icons by the gear; the gear still opens
  all three) (`ControlsStyle.kt`, `TracksMenu.openAudio` / `openSubtitles`): the file's sound tracks (language, Dolby
  Digital+/Atmos, TrueHD, DTS…, channels) and subtitles, which also has Subtitle style… and Move subtitles… (Media3's
  own CC button is hidden for these: it would be a second Subtitles button). In a browser: Subtitles only (browsers can't switch sound tracks); More has
  Other versions… and Subtitles, nothing of YouTube's (comments, Up next, likes, channel, Watch later).
- **Subtitles:** the file's own (MKV), plus the version's own subtitles and the addon's `subtitles` resource, as
  WebVTT through the server (`/api/tv/addon/sub/…?s=`, signed per profile; SRT and gzipped SRT converted; the address
  checks of the versions). The app gets them as `SubtitleConfiguration`s, a browser as `<track>`s.
- **What it starts with** (`tracks` in the play plan, `PlayerLink.startTracks`): English audio when there is one;
  otherwise the original with English subtitles on (decided once the tracks are known); otherwise subtitles off. An
  anime set to Sub: Japanese audio, English subtitles. What you pick is remembered per show on that device
  (`Titles.picks`) and wins next time.
- **Picture size** (a button on the player, "Picture: Fit" in the big controls, and in the gear) opens a list, each size
  with a line saying what it does (`PictureSize.WHAT`, the page's `Picture.menu`; it used to cycle silently): Fit, Fill screen (crop the edges), Remove black bars
  (also zoom past bars inside the file: a 2.39:1 film in a 16:9 frame; assumes 2.39:1, as Encore can't see the
  picture), Stretch. Remembered per title on that device. App: `PictureSize.kt` (Media3's resize mode, and a scale on
  the video's frame for "bars"); browser: `Picture` (object-fit and a CSS scale).
- **Stats** (the gear → Stats) say what the colours really are: a Dolby Vision file on a device without a Dolby
  Vision decoder plays its HDR10 layer ("HDR10 (the HDR10 layer of Dolby Vision profile 8…)"); profile 5 has none.
  "Screen right now" (Android 14+, `Display.getHdrSdrRatio`) says whether the screen is showing HDR at that moment
  and how far above white its highlights go; 1 means it isn't (Android only does it while an HDR video fills at
  least half the screen). TVs don't report it: the TV's own HDR badge does.
- **HDR brightness (phones):** an HDR video full screen sets the window to full brightness (`VideoGestures.hdrBrightness`),
  since Android's own HDR boost starts from the brightness the screen is at. A brightness drag still wins; the phone's
  own brightness comes back on leaving full screen, in picture-in-picture, or for a video that isn't HDR.
- **HDR:** the app decodes HEVC 10-bit in hardware and sends HDR10 to the TV where the box and TV take it; Dolby
  Vision where the box has a Dolby Vision decoder (with an HDR10 base layer otherwise). A version that's Dolby Vision
  only (no HDR10 layer, most WEB-DL "DV") is marked "⚠ Dolby Vision only: wrong colours on this TV" on boxes without
  one (not moved). Browsers don't play HEVC/MKV ("plays in the Encore TV app").

## English audio from another version, and OpenSubtitles

A version with no English sound (a Japanese-only 4K anime release) can borrow it, with English subtitles, from another
version of the same episode: hold OK on it in Versions… → Add English audio from the 1080p version (by itself for an
anime set to Dub). The server lines the two up from their Japanese tracks and the app plays the borrowed sound with the
version's picture. English subtitles also come from OpenSubtitles for movies and shows. Details: docs/encore-tv.md.

## Next episode

- **Next** (the player's Next button, the remote's Next / Channel up, the page's Next episode in the big controls) and
  the **end of an episode** while Autoplay is on (Watch page, per profile) play the show's next episode
  (`Player.nextEpisode`, `Titles.after`): the next one in the show's list, across seasons; never into the specials
  (unless one is playing), and nothing after the last episode out ("That was the last episode out"). On the watch page
  it takes the episode's place (Back goes to the show). A movie: nothing plays after it.
- **The same kind of version:** a version's id is its file's, so each episode has its own. When an episode plays, the
  version's details are kept per show on that device (`Titles.noteVersion`), and the next episode (and any episode
  opened without picking a version: an episode on the show's page, Next Up in Continue watching) starts in the one most
  like it (`Titles.best`): ones that play on this device first (`webOk`, not Dolby Vision only here), then the addon's
  binge group (AIOStreams' "same release across episodes"), the release group, resolution, Dolby Vision / HDR, dub or
  sub, sound, source, codec and size, then the addon's own order. With no match at all, the addon's first. Its audio
  and subtitles are the show's (`Titles.picks`).
- 3 minutes before an episode ends, the next one's versions are looked up (Next starts it at once).

## More like this

A movie's or a show's page ends with More like this: TMDB's recommendations, then Trakt's related titles
(`/api/tv/addon/similar/<kind>/<id>`). After a show's last episode out, the Up next card offers it instead of a next
episode. A search marks a show you're partway through with the episode you'd watch next ("Next: S2 E3").

## Casting

A movie's or an episode's playing page has **Play on your TV** (phones and computers): the TV, running Encore TV on
the same profile, plays the same version from the same point on its own playing page, and the phone shows the remote
(pause, seek, volume, Stop casting, Continue here). `tv.clean_command` / `clean_state` take addon items (the profile
needs Movies & shows), `Titles.cast` on the TV. Not to a Chromecast (most versions are MKV / HEVC / DTS it can't play).

**Watch on YouTube** (a title on YouTube, from TMDB's services): YouTube is Encore, so it searches for the title in
Encore (`Where.here`, any YouTube link: a video, a playlist, a channel or a search) instead of opening YouTube's app.
The other services open outside Encore as before.

## Discover, For you, anime, follows, Trakt

- **Discover** (`#/movies/discover`, `server/tmdb.py`): Movies / Shows / Anime / Anime films. Each filter is a row
  of chips, toggled with OK; a line above says what's on, with Clear and Hide filters (folded or not: remembered on
  that device). A change rewrites the address in place (`history.replaceState`: no new page, so the remote stays on
  the chip) and the results follow 350 ms later. **On a TV** the rows are hidden and stand behind **one row of filter
  cards** (Sort, Genres, Years, Rating, Age rating, Language, Length, Status, First aired on, On, Watched, Clear all),
  each saying what's set ("Genres: Drama, not Horror"), with the results right under them; the remote lands on the
  first card. OK on a card opens just that filter's choices in the Menu (a copy of its row, worked by the same code);
  Back or Done closes it, and only then does the address change (the Menu's history entry is on top while it's open,
  and Back would otherwise go to the address with the filters as they were). The filters:
  - Sort: popular, top rated (200+ votes), newest, oldest, most rated, A to Z (50+ votes for oldest and A to Z, and
    none that haven't come out).
  - Genres: OK once with it, twice without it, again off; with two or more, all of them (`,`) or any (`|`). Anime is
    always animation (16) in Japanese, so it's all of them there, and it has no Animation chip or language row.
  - Years by decade (two decades: the years between), rating, language (the title's original one, a short list).
  - Age rating, films only: the country's certifications (`/certification/movie/list`, lowest first, "NR" left
    out), "up to" one (`certification.lte`). TMDB's Discover has none for shows: Kids and Family are genres there.
  - Length: a film's (under 90, 90 to 150, over 150 min) or a show's episodes (under 30, 30 to 60, over 60).
  - Shows: status (still running: TMDB's returning and in production; ended: ended and canceled) and the network it
    first aired on (`tmdb.NETWORKS`, a fixed list of TMDB ids).
  - The streaming services a title is on in your country (TMDB's JustWatch data, subscription or free only, not
    rent/buy). "My services" picks the ones chosen on the Account page (`settings.tv_services`).
  - Hide what I've watched (`unseen=1`): anything this profile watched (here, or from Trakt), by TMDB id or by name
    and year (`store.watched_marks`), left out after TMDB's answer (that's cached for everyone, 30 min); a page left
    nearly empty fetches up to two more.
  Every value is checked against the options before it goes to TMDB (`tv.AddonRoutes.api_tv_addon_discover`); an
  older link's `genre=` still works. Without a TMDB key the Movies and Shows tabs say Discover needs one and where to
  add it (Profiles & server → Server settings). Cards have ids `tmdb:<n>`; opening one turns it into its IMDb
  id (`tmdb.imdb_of`) before the profile's addon is asked, so titles still play through your AIOStreams.
  Search adds a "More from TMDB" row.
- **Speed** (`server/timings.py`; Server stats → Speed; `/api/admin/speed`): how long things take since the server
  started, the last 300 of each kind: the server's own work per request (`Server`, by handler; streams, files and
  listening for screens aren't counted), what it waits on (`Your addon`: catalog, catalog (search), meta, streams;
  `TMDB`, `Trakt`, `AniList` by call; `YouTube` by ytv function), and what each device saw (`Device · <device>`: each
  request there and back, and `play: …` from Play to the picture moving; the page sends them a minute at a time,
  `POST /api/tv/timings`). A device's time much longer than the server's is the connection; a server time close to
  your addon's is waiting on AIOStreams. Each kind keeps what went wrong last (addresses and anything key-like taken
  out). **Export** (`/api/admin/diagnostics?download=1`, admins): Speed with every timing kept, Bandwidth (with the
  Tailscale counters), the problems, Server stats and the log's last 500 lines, as one JSON file; no keys, tokens or
  addon links (`timings.redact` over all of it). In the apps it saves to Downloads/Encore TV.
- **Faster pages**: an addon's rows, search results, catalog pages and title details come back at once when Encore
  has them (rows up to 6 h old, details up to a day; after 30 min / an hour they're asked again in the background:
  `tv.swr`); an empty answer isn't kept. Search has its own workers (`SEARCH_POOL`) and a newer search skips an
  older one's catalogs not started yet. **Versions ready early** (`POST /api/tv/addon/prefetch`, up to 3 at a time,
  12 per profile in 5 min, two at a time on `VER_POOL`): a movie's page, a show's next episode, an anime's next
  episode and the first Continue watching cards ask for their versions in the background; Play (and Versions…)
  then takes them from the cache, or waits for the one already on its way rather than asking again. Lists only
  (JSON), never the video.
- **Watch on…** (`server/watchsites.py`): other streaming services, never played by Encore (the links open the
  service's app or site; the TV app hands them to Android). An anime's page lists AniList's streaming pages
  (Crunchyroll, HIDIVE, Netflix…; `externalLinks` of type STREAMING, https only). When your addon finds nothing (the
  versions list, or the playing page), Encore says where else it streams: TMDB's providers for the country
  (subscription or free, `tmdb.watch_providers`, `/api/tv/addon/where/<kind>/<id>`), each opening a search for the
  title on that site (or TMDB's page of them), and a search on JustWatch for anything else (or without a TMDB key).
  The profile's own services ("My streaming services", TMDB provider ids; without a TMDB key Encore's own list,
  `/api/tv/addon/services`) come first.
- **Library** (`tv_title_library`; `GET|POST /api/tv/addon/library`; `#/movies/library?status=&kind=`): movies and
  shows a profile keeps, each Want to watch, Watching or Watched. Library on a title's page adds it or changes it;
  watching moves it along by itself, never back (started: Watching; a movie finished: Watched; a show stays Watching
  until you say Watched; `store.library_progress`). Library → Movies & shows lists it (status and movies/shows
  chips, in the address); the Movies and Shows tabs have a "Your library" row (watching first, not the watched
  ones). Separate from Follow (new episodes). With Trakt connected: the Trakt watchlist comes in as Want to watch
  (every 15 min at most, when the Library is opened; titles with an IMDb id; nothing already there changes), and
  Want to watch goes onto it, anything else (or removing) takes it off.
- **Continue watching**: OK on a card (or a new episode, or Next up) asks: Resume (the same version) or Play, Go to
  its page, Other versions…. Holding it (long-press, right-click, OK held on the remote) asks the same, and Remove
  from Continue watching.
- **Cast** (`tmdb.credits`, `tmdb.person`; routes `/api/tv/addon/credits/<kind>/<id>` and `/api/tv/addon/person/<n>` or
  `?name=`): a title's page shows its cast and crew from TMDB (round photos, their parts in billing order; a film's
  director and writers, a show's creators; a show's cast across all its seasons). Each opens `#/person/<TMDB id>`:
  photo, who they are (born, died, from), the bio (More for a long one), Known for (their most watched), then all
  their movies and shows newest first with All / Movies / Shows chips, each card saying their part. Talk shows, news
  and "Self"/"Himself" parts are left out; someone known for directing or writing gets their work instead. Without
  TMDB for the title, the addon's names stay, as links to `#/person?name=` (found by name); without a TMDB key, they
  search your addon (`#/movies/search?q=…&cast=1`, with a note that a key gives the full profile).
- **The versions list's chips** (`VF` in web-tv/app.js): resolution, HDR (Dolby Vision, HDR10, SDR), source (Remux,
  BluRay, WEB, from the addon's words) and size (under 10 GB, 10 to 30, over 30), each with how many versions it has;
  only the rows where the versions differ show. Several in a row: any of them; rows together: all of them. Remembered
  on that device per profile (`verFilter`); when nothing matches, the list says so and shows them all. They only
  filter the list: Play still starts the addon's first (best) version.
- **Sound track**: the Encore TV app doesn't start with an audio description or a commentary (marked so in the file,
  or named "Descriptive", "Audio Description", "AD", "Commentary"…): it switches to a plain track, in the same
  language when there is one (`PlayerLink.plainAudio`). Picking one in Audio still works for that time.
- **Watching** (`tv_title_watch`, one row per movie or show): every saved position of an addon item updates it
  (`store.note_title_watch`: progress, finished at 90%, a show's finished episodes and its latest one).
- **For you** (`server/titlerecs.py`, `tv.build_title_recs`): up to 15 seeds (recent and finished count more:
  1.5 finished / 1.0 more than 20% / 0.5 started, halving every 30 days), each seed's TMDB recommendations, a
  title liked by more seeds or in your top genres first, anime first for profiles that mostly watch anime; watched
  titles are left out, each card says why. With Trakt, its history counts as seeds and its picks are mixed in
  (two of Encore's to one of Trakt's). Cached per profile (15 min fresh, 6 h kept), worked out again when you
  start or finish a title.
- **Follow** a show on its page (`tv_title_follows`): the Movies tab gets **New episodes** (out in the last 21 days)
  and **Coming soon** (the next 14 days). **Next up**: after you finish an episode, Continue watching offers the next.
- **Trakt** (`server/trakt.py`, `tv_trakt` table, secret like `yt_auth`, never sent to a page): device sign-in, the
  history imported once on connecting, recommendations, and each movie or episode you finish in Encore sent to
  Trakt's history once. Disconnecting revokes the token.

## Several addons: the profile's own and ones an admin adds (0.2.157; the owner's picks, 2026-11-06)

Decisions page https://claude.ai/artifact/FTqLjermaN2jiiHrNqm8yn: "Stremio addons and Encore's own, side by side";
others' addons only as Stremio addons in their own container (never code inside the server); admins add them, each
profile switches on the ones it wants.

- **One addon for several profiles** (0.2.214, the owner's hotfix 2026-12-11): Profiles & server → One addon for
  several profiles: tick profiles, paste one install link, and each gets it as their own (`POST
  /api/admin/tv/addon/several {"users", "url"}`, `api_admin_tv_addon_several`; the manifest is read once, and a link
  that fails changes nobody's; each keeps its lock and playback). Tests: tv_addons_test "several: …", tv_web_test.
- **Two places addons come from**: the profile's own link (`tv_addon`, its AIOStreams, as before: nothing moved) and
  the ones an admin adds for everyone (`tv_addons`: a Stremio addon by its link, or one of Encore's own, registered in
  `addonset.BUILTINS` with a settings form), each off until a profile switches it on (`tv_addon_on`: the profile's
  Account → Movies & shows → More addons, unless locked; an admin for any profile, kids profiles too, on Profiles &
  server; "On for everyone" leaves kids profiles out).
- **Together** (`server/addonset.py`): `self.addon()` is the profile's set (`combined`): its own first, then the added
  ones in the admin's order. Home takes up to 12 rows from its own addon and 6 from each added one, search 8 and 4
  catalogs (`per_addon`), so one big addon doesn't crowd out the rest. An added addon's catalog ids, as pages see them,
  are `extra.<n>:<its id>` (the page needs no change; its rows say `from`); the profile's own keep theirs.
- **Which addons are asked about a title** (`addonset.asked`): Stremio's `idPrefixes` and `types` (kept by
  `addons.clean_manifest` as `scope`; `addons.handles`). An added addon whose own kind of id it is (a prefix other than
  the shared ones: `tt`, `tmdb`, `tvdb`, `kitsu`, `mal`, `anilist`, `anidb`) answers alone, details included: a channel,
  `iptv:…`, isn't asked of AIOStreams. Otherwise every addon that handles it is asked, the profile's own always (as
  before, whatever its manifest lists). Details come from the profile's own (Cinemeta behind it) unless an added addon
  claims the title.
- **Versions** from every addon asked, at once (`addonset.PARTS`), the profile's own first, an added one's marked
  `from` (Versions… says "From Free Films"); another title's last whichever addon. One that fails is left out; all
  failing: the first error. They still play only through the server (the same relay, signatures and address checks).
- **Subtitles** from every addon asked, then OpenSubtitles, one of each link.
- **Health** (e_health: yes): each addon timed under its own name on Server stats → Speed ("Your addon", "Addon: Free
  Films"); Profiles & server → Addons for movies & shows says when each last answered, or since when it's been failing
  and why (`addonset.HEALTH`, since the server started).
- Tests: `tv_addons_test.py` ("addons an admin adds for everyone": the fake "Free Films" addon in `mock_media.py`, and a
  twin that fails), `test_addons.py` (`test_which_titles_an_addon_answers_for`), `tv_web_test.mjs` (the admin's form,
  the Account switch, its row on Movies).

## Several links of your own (0.2.216; the owner, 2026-12-11)

The owner's picks in chat: a profile can have several of its own addon links (say two AIOStreams configurations),
not just one; the per-addon roles (rows from one, versions from another) wait until they've tried this.

- **Who adds them:** the profile itself (Account → Movies & shows: Add, ↑ ↓ to order them, Remove on each) and admins
  (Profiles & server: "Add or change addon…" with *Add beside theirs* or *In place of theirs*, and Remove on each).
  "Only admins change their addon" locks all of them. Up to 8 per profile (`store.OWN_MAX`).
- **Where they're kept:** the first in `tv_addon`, as before (everything that asks "has this profile an addon?" still
  does, and an older server still finds it); the others in `tv_addon_more`, in the profile's order. Moving one to the
  top swaps it into `tv_addon` (it takes id 0). `store.own_addons`, `add_own_addon`, `only_own_addon`, `move_own_addon`,
  `remove_own_addon`; a kids profile uses its adult's, as before.
- **Together** (`addonset.own_parts`): each link is a part with `"own": True` and is treated as the profile's own
  (asked whenever it has the resource, 12 Home rows and 8 searched catalogs each). The first's catalog ids are as
  before; the others' are `own.<n>:<its id>`. Home shows all their rows, in the profile's order.
- **Versions** from all of them, the first's first. **The same file once**: two versions from different addons with the
  same file name and size are one; the first addon's is kept unless only the later one's service already has it
  (`addonset.same_file`). A later link's versions say where they're from, as an added addon's do.
- **API:** `POST /api/tv/addon {"url", "add": true}` adds (a url alone still means "this link in place of all of
  them", as before); `POST|DELETE /api/tv/addon/links/<id>` moves (`{"move": -1|1}`) or removes one; `DELETE
  /api/tv/addon` removes all. Admins: the same under `/api/admin/users/<uid>/addon` (`add`) and `…/addon/links/<id>`.
  `GET /api/tv/addon` and Profiles & server's `tv.addon` have `links`: each one's id, name, masked host, version and how
  many catalogs; never a link.
- **One addon for several profiles** (Profiles & server) now asks: *Replace their addons with this one* or *Add this
  one beside theirs* (`mode`: `replace` | `add`; nothing is changed for anyone when one of them is already full).
- Tests: `tv_addons_test.py` "own links: …" and "several: add / replace" (a second fake AIOStreams, `/addon/other/`, whose
  first version is the same file told another way); `tv_web_test.mjs` the Account page's second link, moved and removed,
  and the bulk box's question.

## How it works

- `server/addons.py` is the Stremio addon client (like `ytv.py` for YouTube): `manifest`, `catalog`, `meta`,
  `streams`, all coming out as small shapes (`clean_title`, `clean_meta`, `clean_stream`). Torrent-only streams
  are left out. A version's id (`v`) is a hash of its name, description and file, so it survives the addon
  answering in another order.
- Routes are `tv.AddonRoutes` (`/api/tv/addon…`), each checking the flag and using the signed-in profile's own
  addon. Pages never get the addon link (`tv_addon` table, like `yt_auth`; `GET /api/tv/addon` shows its host only).
- Playing: `/api/tv/addon/play/<type>/<id>?v=` gives a progressive plan whose `url` is
  `/api/tv/addon/media/<type>/<id>/<v>?s=<sig>`: the server relays the version (ranges, pieces, a fresh lookup
  when the link stops working) through the same `proxy_stream` as YouTube. The signature covers the profile, so
  another profile's link doesn't work, and the real link is looked up from that profile's own streams, never
  taken from the request. The plan's `direct` is always null (older apps read it): no device gets a version's link,
  nor Real-Debrid's (`debrid.direct` is fetched by the server's relay only).
- Addresses (SSRF): the server only fetches public https hosts (resolved, every address global) or hosts in
  Server settings → "Addons on your network", redirects included (`addons.url_ok`, `_CheckedRedirects`, and `app.upstream`'s host check).
  A name can still be pointed elsewhere between the check and the connection (DNS rebinding); keep the instance
  tailnet-only if that matters to you.
- A movie's versions are asked for under its `behaviorHints.defaultVideoId` (else its `imdb_id`), as Stremio does:
  AIOStreams' TMDB catalogs list movies as `tmdb:155`, and its sources only find them by `tt0468569`
  (`addons.clean_meta` → `video_id`; the title page then uses that id).
- Where you stopped: `tv_positions` under ids `a:<type>:<addon id>` (`a:series:tt0903747:1:2`), through
  `tv.clean_item`. YouTube's Continue watching leaves them out; `/api/tv/addon/continue` (and the Movies tab) has them.
- The Android app: `PlayerLink` takes the plan's `mime` (MKV); `Decoders.caps` also lists `hevc`, `hevchdr`, `dv`,
  `ac3`, `eac3`, `dts`, `truehd` where the device decodes them, so the page marks versions it can't play.
  A browser marks MKV, HEVC, DTS/TrueHD (and AC-3 where it can't) as "plays in the Encore TV app".

## Tests

`tests/test_addons.py` (shapes, address checks), `tests/tv_addons_test.py` (end to end against a fake addon in
`tests/mock_media.py`: two profiles with their own configurations, relay and direct, ranges, signatures, refused
addresses, Continue watching, Discover filters reaching a fake TMDB, anime by Kitsu id, For you, follows, Next Up,
Trakt against a fake Trakt), `tests/tv_web_test.mjs` (Account panel, rows, search, a show's seasons, the version
picker with the keyboard, playing through the server, Resume, Discover's filters in the address, For you, Follow,
my services, connecting Trakt).

## Next (not built yet)

- A Continue watching feed for the owner's own TV launcher (a route like `/api/tv/watchnext`, or a content provider
  in the app): Android TV's Watch Next row doesn't show apps from outside the Play Store on Google TV.
- Watch Later, likes and playlists for titles; casting a title to a TV.
- Skip intro/recap markers; a full calendar of upcoming episodes; Trakt watchlist and ratings.
