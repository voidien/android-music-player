# Kids profile: plan (the owner's answers, 2026-11-04)

Decision page: https://claude.ai/artifact/Ps8Esij58jwT6a3twenASt (collection `picks`). Built in two parts, each
tested and released.

## The owner's answers

| Question | Answer |
|---|---|
| Who makes one | Any adult, for themselves (Account), attached to them |
| Getting in | Pick it on Who's watching? (no PIN), **and** lock a TV to it (that TV always starts in it) |
| Unlocking (leave, change, more time) | The adult's PIN **or** approve on the adult's phone |
| Age | Three levels: Little kids (G; TV-Y, TV-G), Kids (up to PG; TV-Y7, TV-PG), Teens (up to PG-13; TV-14) |
| No rating | Hidden, unless the adult allows that title ("Allow for kids" on its page) |
| YouTube | Approved channels, and Restricted Mode for the rest; no comments, no live chat. Note: "See if there is any database or list of child friendly channels" |
| Anime | Under the same age level |
| Music app | Not covered (TV app only) |
| Daily limit | None |
| Time's up (bedtime) | Finish what's playing, then stop |
| Bedtime | Different on school nights |
| More time | The kid asks, the adult approves on the phone |
| Adult's view | Its watch and search history; time used; a weekly summary (Sunday bell alert) |
| Ideas taken | Ask to watch; a simpler Home; no downloads or casting. Note: "I would like the adult to be able to take over that tv, but still be locked to the kids profile until explicitly logged out" |

Found 2026-11-04: there's no open, machine-readable list of kid-friendly channels (curated lists exist: ScreenWise,
YouApprove's in-app list). So: a short starter list in Encore (handles, resolved by the server) to tick, plus any
channel the adult adds. Restricted Mode server-side: Google's network header `YouTube-Restrict: Strict` on the kids
profile's YouTube requests (to confirm against real YouTube on the owner's PC).

## Design

- **Model.** A kids profile is a profile (a `users` row, no usable password, never admin) with a `tv_kids` row:
  `user_id`, `parent_id` (both cascade), `settings` JSON (level, bedtime school/weekend, approved channels, allowed
  titles), `created`. It uses the adult's addon (never shown, as for any profile), the adult's movies/anime access.
- **Enforcement: deny by default.** `server/kids.py` `gate(h, path, method)` runs for every request of a kids session
  (like `pinlock.gate`): only the routes a kid needs pass; everything else answers 403 "Not in the kids profile"
  (downloads, casting to other screens, comments, live chat, Trakt, AniList, the addon link, Account changes, admin,
  Discover's filters...). The kid's own history, positions and searches are kept as for anyone (the adult reads them).
- **Movies, shows, anime.** Every list a kid gets is filtered by `kids.allowed(kind, id)`: the title's US rating
  from TMDB (cached in `tv_certs`, looked up in the background; not known yet = hidden, fail closed), at or under the
  level; unrated hidden unless allowed. Streams, play, media, subtitles refuse a title that isn't allowed. Anime:
  through its TMDB id where the map has one; AniList's adult titles never.
- **YouTube.** The kid's Home: its approved channels' newest videos. Search, related and other channels: through
  `YouTube-Restrict: Strict` (and approved channels first). Watching: an approved channel's video, or one YouTube
  plays under Restricted Mode. No comments, no live chat (the gate).
- **Part 1** (first release): the model, Account (make one, level, channels, allowed titles, history, time used),
  switching this TV to the kids profile from the adult's Account and back with the adult's PIN, the gate, the filters,
  a simpler Home, no downloads/casting.
- **Part 1 built (0.2.130):** `server/kids.py` (gate, `scrub`, `title_ok` with `tv_certs`, routes `/api/kids…`), the
  Restricted Mode header (`kids.RESTRICTED` → `ytv._opts`; checked against real YouTube: the same search shares 0–5 of 20
  results, and hidden videos answer "Video unavailable"), a kids profile using its adult's addon and access
  (`store.get_addon`, `store.tv_access`), `Kids` in `web-tv/app.js` (its Home and Account, the adult's panel, Allow for
  kids on title and anime pages), `body.kid` hiding what it can't use. Tests: `tv_addons_test.py` (the gate, levels,
  Allow, Restricted Mode, the adult's view, leaving), `tv_web_test.mjs` (the flow in the page).
  Entering it: from the adult's Account ("Put this TV in …'s profile"), which needs the adult's PIN lock PIN set.
- **Part 2, first half built (0.2.131):** bedtime (`kids.bedtime`: school nights Sun–Thu apart, until 6 am; `STARTS`
  refused at bedtime except what it started last, so what plays finishes; the page's bedtime cover with Ask for 15 / 30 / 60
  minutes and the adult's PIN pad), asks (`tv_kids_asks`; `POST /api/kids/ask`, with the adult's PIN: yes at once;
  `GET /api/kids/asks`, `POST /api/kids/asks/<id>` yes / no / always), Ask to watch (searches show a title it can't see as
  only its name, `{"type": "locked"}`; yes: a day, always: on the allowed list), the adult's alerts (`kids.alerts_for`:
  asks at once, outside the 10-minute cache; each kid's week), the adult's asks bar on any open page (every 20 s) and on
  Account. Waiting on the owner's part 2 page (https://claude.ai/artifact/Dn7g9mSrSWcFjJeRqNTiQ9): which profiles
  Who's watching? offers, PINs for adults there, how asks reach a closed phone (ntfy?), a locked TV, taking a TV over.
- **Part 2**: Who's watching? (only with more than one profile), lock a TV to it (until explicitly signed out), the
  adult's phone approves (leave, more time, ask to watch), bedtime (school nights apart; finish what's playing), the
  weekly summary, the adult taking over that TV from the phone while it stays in the kids profile.
