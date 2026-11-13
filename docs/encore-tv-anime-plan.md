# Encore TV: an Anime section, tracked the anime way (built in 0.2.78; planned 2026-11-01)

Asked for: "an anime section that keeps track of anime differently than TV shows".

Owner's answers (2026-11-01):
- **Tracking:** status lists (Watching, Plan to watch, Completed, On hold, Dropped, Rewatching) with progress
  such as 7/12; a **score** 1–10; **sub or dub** per anime.
- **Sync:** **AniList**, each profile its own account.
- **Entries:** **match AniList**: each season or part is its own entry with its own status, score and progress.
  An anime's page groups its other seasons (sequel, prequel, side stories).
- **Sign-in:** a **phone link**: the TV shows a QR code and a short link to the Encore server. You open it on
  the phone, approve on AniList, and the TV connects.
- **Progress:** **automatic**. Finishing an episode raises the progress, and the status becomes Watching. After
  the last episode it becomes Completed, and Encore asks for a score.
- **Where:** **its own Anime tab** in the side menu.
- **Overlap:** anime **still shows in Movies & shows** (Discover's Anime, For you, Follow, Next Up and Trakt
  stay as they are); the Anime tab adds its own tracking on top.

**Built** (0.2.78), behind the flag `tv_anime`: `server/anime.py` (routes, sync), `server/anilist.py`, `server/animemap.py`,
`server/animelist.py`, `web-tv/app.js` (`Anime`, `renderAnime…`, `animePanel`). What changed from the plan while building:
the phone's callback is `/al/done` (not under `/api/`, since the phone isn't signed in to Encore), so
`ANILIST_REDIRECT_URL` is e.g. `http://encore-tv:8082/al/done`; Account → Anime has "Read again" (pull now).

To switch it on (0.2.79): Account → Manage profiles & server (Encore or Encore TV) → Server settings → New features → Anime (and Movies & shows,
to play), then per profile above it (admins have it). For AniList: create an app at anilist.co/settings/developer with
the redirect URL that Server settings → AniList suggests, and enter its ID, secret and that URL there.

**One card per show (0.2.81, asked for after using it):** browsing, search, home and My list show one card per show,
named for the show ("SPY x FAMILY", with "Season 3" underneath). The show's page has a tab per season (Season 1, 2…,
AniList's name underneath) and per related entry (films, OVAs, specials, spin-offs, side stories), each tab that
entry's own episodes and its own status, progress and score (still one AniList entry each, so sync stays exact).
Seasons come from the id file's TV series (`tvdb_id`, else TMDB's TV id: `animemap.group_of`) plus AniList's
sequel / prequel chain (`anime.show_group`, one batched `Related` query a level, cached a day); everything else
AniList relates to them is an extra. My list puts a show under the status of its season changed last.

The rest of this file is the plan as approved (still how it works). Playing needs `tv_addons` and an anime-capable addon in the
profile's AIOStreams; the Anime tab's browsing and lists work without it.

## Where the data comes from

- **AniList GraphQL** (`https://graphql.anilist.co`; set `ANILIST_URL` for tests): the season charts, trending,
  search, an anime's details, its relations (other seasons), recommendations and airing times. Browsing needs
  no key; a profile's list needs its AniList sign-in.
  - **The rate limit is shared by the whole server**: 90 requests a minute, cut to **30 a minute** while AniList
    is in its current degraded state. So:
    - one server-wide limiter, about 25 a minute and at most 6 in any 10 seconds (AniList limits bursts too), which
      queues requests, honours `Retry-After` and waits for `X-RateLimit-Reset` when `X-RateLimit-Remaining` is 0
    - **answers kept apart** (`server/alcache.py`, 0.2.196; the owner, 2026-11-07: "I keep getting anilist is
      busy"): cards, relations, a show's seasons, the charts and searches, saved to `DATA_DIR/anilist-cache.json`
      every minute so a restart (each release) doesn't start by asking for everything again; when AniList is busy
      or can't be reached, the last answer (up to two weeks old) is given instead of an error. They used to share
      the server's 2000-entry cache with everything else, one entry per card, and were pushed out quickly.
    - batched queries (`Page { media(id_in: [...]) }`, up to 50 at a time)
    - caches: details for a day, season charts 6 h, airing 1 h, a list pull at most every 15 min per profile
    - nothing polled by devices (the standing energy rule)
- **Id mapping**: AniList ids ↔ the **Kitsu** ids that anime addons play by, plus MAL, IMDb and TMDB with
  the season. This comes from the Fribb `anime-lists` file (`anime-list-mini.json`, a few MB), downloaded at
  start and then daily into `DATA_DIR` (`ANIME_MAP_URL` overrides it). Kitsu's own mappings API is the fallback for a
  miss. Each Kitsu entry is one season or part with its own episodes numbered 1..N, the same as AniList, so
  playing an AniList entry means asking the profile's addon for `kitsu:<id>` and `kitsu:<id>:<n>`.
- **Playing**: unchanged, through the profile's own AIOStreams (relay or direct), `a:series:kitsu:<id>:<n>` ids,
  positions in `tv_positions`.

## Storage (`store.MIGRATIONS`, reversible)

- **`tv_anime_list`** `(user_id, anilist_id, status, progress, score, rewatches, audio, title JSON, started,
  completed, updated, dirty, PK(user_id, anilist_id))`
  - `status`: AniList's own `CURRENT|PLANNING|COMPLETED|PAUSED|DROPPED|REPEATING`.
  - `score`: 0–100, the same as AniList's `scoreRaw`, so any AniList score format works. The page shows 1–10.
  - `audio`: `sub` | `dub` | null (null means the profile's default).
  - `dirty`: the entry is waiting to go to AniList.
- **`tv_anilist`** `(user_id PK, token, expires, anilist_user, username, imported, pulled, updated)`
  - This is a secret like `tv_trakt`: never in `public_user`, never sent to a page.
  - Tokens last a year and can't be refreshed; when one is about to run out, Account says "Connect again".
- **`tv_anilist_login`** `(code PK, user_id, state, created, used)`: a phone-link code, which lasts 10 minutes and
  works once.
- **Settings**: `anime_audio` (default `sub`) goes in the profile's settings through the `api_me_settings` whitelist.

## Tracking rules (`server/animelist.py`, pure functions, unit-tested)

- **Finishing an episode** (90%, the same as now) of an anime whose AniList entry is known:
  - The progress becomes max(progress, n).
  - The status becomes Watching when it was empty, Plan to watch, On hold or Dropped.
  - On the last episode, when the episode count is known and the anime has finished airing, the status becomes
    Completed and the finish date is set. The page then asks for a score (a 1–10 picker that can be skipped).
  - When the status is Rewatching, finishing the last episode adds one rewatch and sets the status back to
    Completed.
  - Watching an episode again, or an earlier one, never lowers the progress.
- **By hand**, on the anime's page: the status, progress − / +, the score, sub or dub, and Remove.
- **Sub or dub orders the versions; it doesn't hide any.** `addons.describe` learns the audio from the
  version's name, description and file name: `dub`/`dubbed`/`english audio` → dub, `dual audio`/`multi` → both,
  Japanese-only or nothing said → sub. The preferred ones come first, each version gets a Sub, Dub or Dual
  badge, and the rest keep today's order. It can only be as good as the addon's naming (AIOStreams has its own
  language filters too).

## AniList sync (`server/anilist.py`)

- **Phone-link sign-in**:
  1. The owner registers a free AniList app with redirect URL `ANILIST_REDIRECT_URL`, Encore's address as the
     phone reaches it, e.g. `http://encore-tv:8082/al/done`. AniList accepts any URI; this needs
     checking with a real app. `ANILIST_CLIENT_ID` and `ANILIST_CLIENT_SECRET` go on the server.
  2. Account → Anime → Connect AniList shows a QR code and a short link, `…/al/<code>`. The code lasts
     10 minutes and works once.
  3. The phone opens the link. No Encore sign-in is needed, because the code stands for the profile. It is sent
     on to `anilist.co/api/v2/oauth/authorize` with a random `state`. AniList sends it back to the callback, and
     the server exchanges the code for a token (the secret stays on the server). The phone sees "Connected:
     go back to your TV".
  4. The TV asks `GET /api/tv/anilist` every 3 s while the panel is open, for at most 10 minutes.
  5. Security: `state` is checked and used once; codes are bound to the profile, expire, and are rate-limited.
     The callback page never shows the token, and wrong or old codes say so.
- **On connecting**: the anime list (`MediaListCollection(type: ANIME)`) is imported and merged. For an entry
  on both sides, the one changed more recently wins; entries only in Encore go up to AniList.
- **After that**: each change in Encore marks the entry `dirty`. A background sender on the existing
  `app.background` pool sends `SaveMediaListEntry` (or `DeleteMediaListEntry`) through the limiter, retrying
  later on errors. Opening the Anime tab pulls changes made on AniList when the last pull is over 15 minutes
  old (one query, server-side).
- **Disconnect** forgets the token (AniList has no revoke) and keeps the Encore list.

## Routes (`tv.AnimeRoutes`, all `need_feature("tv_anime")`)

- `GET /api/tv/anime/home`:
  - Continue (Watching, with "Ep 8 of 12" and the next episode)
  - Airing this week (your Watching and Plan to watch, by weekday, from `airingSchedule`)
  - This season (popular)
  - Trending
  - Plan to watch
- `GET /api/tv/anime/season?year=&season=WINTER|SPRING|SUMMER|FALL&sort=&format=&genre=&page=`
- `GET /api/tv/anime/search?q=`
- `GET /api/tv/anime/<anilist id>`:
  - the details, with the next episode's time
  - the list entry
  - relations, grouped as the other seasons
  - recommendations
  - the Kitsu id
  - the episodes, from the addon's meta for the Kitsu id, else numbered 1..N
- `GET /api/tv/anime/list?status=&sort=`
- `POST /api/tv/anime/list` `{id, status?, progress?, score?, audio?, remove?}`, checked against the
  whitelist and ranges
- `GET|POST|DELETE /api/tv/anilist`: state; `{start:true}` → `{code, url, qr_text, expires_in}`; disconnect
- `GET /al/<code>` and `GET /al/done`: the phone's side, without Encore sign-in, codes only
- Position saves: in `api_tv_position_set`, an addon item with a `kitsu:` id, or an IMDb id plus a season that
  the mapping file can resolve without doubt, also updates `tv_anime_list` (see Tracking rules) and marks it
  dirty.

## Web (web-tv)

- **Side menu: Anime** (hidden unless `tv_anime`), `#/anime`. It shows the shelves listed for
  `/api/tv/anime/home`, and search.
  - Cards: the poster, the title (English, else romaji), "Ep 7 / 12", and an "Ep 8 in 2 days" badge while airing.
- **`#/anime/list`**: a tab per status, with counts, and sorting by last updated, score or title. A row shows the
  poster, the title, the progress, the score, and sub or dub.
- **`#/anime/season`**: season and year arrows, plus format (TV, Movie, ONA, OVA), genre and sort.
- **`#/anime/<id>`** (the anime's page):
  - the banner, poster, synopsis, genres, studio, format, the episode count, and when the next episode comes out
  - the controls: a Status menu, Progress − / +, a 1–10 Score menu, Sub / Dub, Play next (episode n+1) or
    Resume
  - the episodes, with what you've watched marked, and "Other seasons" from the relations
  - "More like this" from AniList's recommendations
  - All the controls are `Menu` pickers and buttons for the remote and `SpatialNav`, the same as now.
- **After the last episode**: a "How was it?" 1–10 picker on the playing page, which can be skipped.
- **Account → Anime**:
  - Prefer: Sub / Dub
  - AniList: Connect shows the QR code and the short link; once connected, the name, Import again and
    Disconnect
- **QR code**: a small vendored encoder in `web-tv/vendor/` (MIT, no CDN), since the repo has none.
- **The Android app**: no change needed. The same player and pages; the badges and pickers are web.

## Anime in both places

- Movies & shows stays as it is: Discover's Anime, For you, Follow, Next Up and Trakt.
- Playing from the Anime tab is an addon item too, so it also lands in `tv_title_watch` and in For you, as now.
- What you finish in Movies & shows, by a Kitsu id or by IMDb id plus season when the mapping can resolve it,
  also moves the anime list.
- For you gains one input: scores from the anime list. An 8 or more makes a title count more as a seed;
  Dropped counts as not liked.
- Trakt keeps getting what it gets today. A Kitsu-only anime isn't sent to Trakt, because Trakt needs an
  IMDb, TMDB or TVDB episode.

## Tests

- **`tests/mock_media.py`** gets:
  - a fake AniList GraphQL, answering by the query's operation name, with OAuth authorize, token and a recorded
    `SaveMediaListEntry`
  - a fake mapping file
  - fake anime addon metas and streams named "Dual audio", "English dub" and plain
- **Unit tests** (`tests/test_anime.py`):
  - the status changes, including Rewatching and "never lower progress"
  - completing an anime only once its episode count is known and it has finished airing
  - score conversion
  - the mapping lookups, including a doubtful IMDb plus season, which is skipped
  - sub/dub detection and ordering
  - the rate limiter
- **`tests/tv_anime_test.py`** (end to end):
  - the phone link: code to authorize to callback to connected; the code works once and expires; `state` is
    checked; another profile isn't affected; the token never reaches a page
  - the import merge, with the newer side winning
  - finishing an episode raises the progress and sends one mutation; the last episode completes the anime,
    then the score is sent
  - sub/dub ordering on the versions
  - the Movies & shows overlap
  - with the flag off, or without `ANILIST_*`, those parts 404 and the rest still works
- **`tests/tv_web_test.mjs`**:
  - the Anime tab's shelves
  - the list tabs
  - the anime page's controls with the keyboard
  - the score prompt after the last episode
  - the Account panel showing a QR code, then connected
- **CI**: the same `checks.yml`.

## Order

1. Anime tab, AniList browsing, the mapping file, Encore's own list (status, progress, score, sub/dub), and
   automatic progress, without sync.
2. AniList sign-in (phone link) and two-way sync.
3. The airing calendar, Movies & shows overlap by IMDb plus season, scores in For you, docs, and the version bump.

Each step gets tests, a commit and a push on the session branch; nothing goes to main until the owner says so.

## Settings

- **The owner registers once**: create an app at anilist.co/settings/developer with the redirect
  `ANILIST_REDIRECT_URL`. Then set `ANILIST_CLIENT_ID`, `ANILIST_CLIENT_SECRET` and `ANILIST_REDIRECT_URL`.
- **For tests**: `ANILIST_URL` and `ANIME_MAP_URL`.
- docker-compose passes the three settings through.

## Risks and things to check

- **AniList's rate limit is shared by the whole server** (30 a minute while degraded). With several profiles
  importing large lists at once, the queue makes them slow but not broken. The import is shown as "Importing…".
- **The redirect URL must be reachable from the phone**, for example on Tailscale. An `http://` tailnet address
  should be accepted ("any valid URI"); this needs checking when the app is registered.
- **The mapping file is community-made.** A wrong or missing mapping means an anime can't be played from the
  Anime tab ("Not found in your addon"), or a Movies & shows watch doesn't move the list. When in doubt, the
  mapping is skipped rather than guessed.
- **The profile's AIOStreams needs an addon that finds streams by Kitsu id** (most anime addons do). The
  Account page says so when none of the profile's anime plays.

## Skip intro, recap and credits (0.2.106)

An anime episode (or film) played from the profile's addon gets AniSkip's crowd-sourced timestamps
(`server/aniskip.py`, route `/api/tv/anime/skips/<kind>/<item>?len=`, in `anime.py`):
- Which anime: a Kitsu id, or an IMDb id and season that can only be one anime (`anime.episode_of`, also used when a
  watch moves the list), then its MyAnimeList id (the id file's `mal_id`, else AniList's `idMal`).
- AniSkip is asked by MyAnimeList id and episode number, only once the episode plays and its length is known. Several
  submissions for the same kind are different cuts of the episode: the one whose length is nearest the file's (within
  30 s) wins. Junk (backwards, under 1 s, over 10 minutes) is left out. Cached 12 h; AniSkip down: none for 2 minutes.
- They become the same segments SponsorBlock gives YouTube (`Sponsor.loadAnime` on the page): the app's Skip button
  and auto-skip (`Sponsor.kt`, no app update needed), the page's button and the marks on its bar.
- Account → Anime: Intros, Recaps, Credits, each Show a Skip button (default) / Skip automatically / Do nothing
  (settings `anime_skip`, `aniskip.clean_settings`).
- Tests: `test_anime.py` (picking, settings), `tv_anime_test.py` (the route against a fake AniSkip on mock_media),
  `tv_web_test.mjs` (Skip intro on a playing episode).



## One anime, one identity (0.2.117)

The owner's report: the same anime under its Kitsu id with its romaji name (an anime catalog), under its IMDb id (a
regular show catalog), and in the Anime tab with its English name; Continue watching showed it twice, and Next up
offered the episode already in progress under the other id.

- `anime.anime_of(item)`: an addon id ("kitsu:123[:ep]", or "tt…[:season:ep]" when the id file is sure of the season)
  -> its AniList id. Everywhere an anime is known by it.
- Continue watching (`continue_titles`): a show in progress is matched by its own id and by its AniList id (the old
  check took "kitsu" for the show of a Kitsu episode, so in-progress anime still got a Next up); then each anime
  once, the most recent of where you stopped and Next up.
- Names (the owner's choice): English, with the romaji under it where there's room (`anime.names_of`, from AniList's
  cached cards); cards, Continue watching, title details, the player's show line.
- Pages (the owner's choice): an anime always opens the Anime tab's page. Cards link there, the Shows title page hands
  over to it, the Continue menu's "Go to" and the player's "Back to" lead there.
- Rows (the owner's choice: merged): anime stay in Shows' rows, search and See all, each once across a page's rows
  (`anime.unify`, its seasons together).

## Long episode lists (0.2.201; the owner's picks on the Long episode lists page, 2026-11-13)

The owner: "When an anime (such as one piece) has so many episodes for a single shows/series/season, we need a way to
group and collapse the episodes. Scrolling through hundreds of episodes is not the way." Answers:
https://claude.ai/artifact/2nq2cXpMUbw6bmwLytUxt5 (`picks`).

- **Where:** the Anime tab's pages only (`renderAnimeShow`), for a list over 50 episodes; a shorter one is as before.
- **Blocks of 50** (story arcs from TMDB where it has them come in the next release, else these) under headings that
  fold open and shut, one open at a time: the one with your next episode first (all watched: the last). Each heading
  says how far you are ("10 of 50 watched", "✓ All watched"). Only the open block's episodes are drawn, so One Piece's
  page doesn't draw 1,100 buttons.
- **Go to an episode:** its number with the remote's digits (or a keyboard; 1.5 s after the last digit, or Enter), or the
  Go to episode box on a computer or phone: its block opens on it.
- **Hide watched** (a finished block leaves too) and **Newest first** (blocks and episodes turned round): switches kept
  per profile on the device (`anEps.hide`, `anEps.newest`).
- The episodes' click, hold and menu-key handlers are on `#an-eps`, which stays while the list inside is drawn again.
- **Story arcs (0.2.202):** where TMDB has a "Story arc" episode group (type 5; the one with the most episodes) for an
  anime that alone is its TMDB show (`animemap.whole_show`: One Piece's one AniList entry, numbered from 1 across
  TMDB's seasons), the blocks are its arcs ("East Blue", "Alabasta"…), by absolute number counted over TMDB's seasons
  (specials left out; an arc overlapping the one before left out) (`tmdb.story_arcs`, `anime.arcs_of`, the show's
  `arcs`); what no arc holds (the newest episodes) goes in blocks of 50. Kept a week (`alcache` "tmdbarcs"); TMDB
  down: the last ones. A show split into several AniList entries keeps blocks of 50 (its numbers aren't the show's).
- **Filler marks (0.2.203):** `server/filler.py` reads Anime Filler List (animefillerlist.com; `FILLER_URL`): its index
  of shows, matched by the anime's English or romaji name exactly (a show's own name before another's bracketed one:
  "One Pace (One Piece)"), and the show's table (Filler, Mixed canon/filler; canon left out). Only for a list over 50
  episodes (its numbers run from 1 across the show). Kept a week in alcache; the site down: the last ones. A page
  never waits on it: not read yet or a week old, `anime.filler_of` reads it in the background for next time
  (`filler.known`). The page marks each ("Filler", "Mixed: some filler") and a **Skip filler** switch (shown when there
  is filler) leaves filler out of the list and out of Play's next episode (mixed ones stay). MyAnimeList's episode list
  (Jikan) also marks filler, but Jikan didn't answer on 2026-11-13. Not yet: the player's own next episode (Up next)
  skipping filler.

