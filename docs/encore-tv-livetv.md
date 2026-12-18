# Encore TV: Live TV (the IPTV addon)

The owner's picks on the addons page (https://claude.ai/artifact/FTqLjermaN2jiiHrNqm8yn, 2026-11-06; memory
addons-page-2026-11-06): M3U playlists, Xtream Codes logins and ready-made free lists (no separate guide field: a list
names its own); one connection to the service, shared; favourites, a row per group and a Guide; channel up/down and
numbers, last channel, what's on at a glance, dead channels hidden; kids profiles see only the groups an admin allows,
within their ratings. First released in 0.2.158.

Code: `server/iptv.py` (reading lists and guides, the address rule), `server/livetv.py` (the addon kind, the channel
lists kept, the tuner, the routes), page `Live` in `web-tv/app.js`, `.lcard`/`.guide` in `web-tv/style.css`, the admin
side in `web-shared/admin.js` (`liveStatus`).

## Using it

- **An admin adds it**: Profiles & server → Addons for movies & shows → Live TV (IPTV). What it reads: an M3U
  playlist's link, a pasted playlist (8 MB at most), an Xtream Codes login (the service's address, username, password),
  or one of the free lists. The form shows only the fields for what it reads (a free list needs none but the kids'
  groups: `"by"`/`"for"` in `livetv.FORM`). The list is read once when it's saved, so a wrong link or login says so at
  once; the same list twice is refused, naming the one added (`list_key`), and a list given no name is named after
  where it's from ("Free-TV: the US", "Live TV: iptv.example.com": `default_name`; 0.2.160). The password is kept on the server and never shown again; the page shows the host, the user and how many
  channels the service allows at once.
- **The free lists** (`iptv.FREE_LISTS`, 0.2.159): maintained public collections only. Free-TV (every country, the US,
  the UK: channels their broadcasters give away; it names a guide per country) and iptv-org (the US, the UK,
  English-language, news: publicly available channels; no guides). iptv-org's all-countries list is about 13,000
  channels, over Encore's 5,000, so it isn't offered. 0.2.158 offered i.mjh.nz's Pluto TV, Samsung TV Plus and Plex
  lists: those were taken down in August 2024 (a Warner Bros. complaint) and answer 404; unofficial copies weren't
  added in their place (the same kind of list, likely to go the same way). A free list no longer offered says so.
- **Each profile switches it on** like any added addon (Account → Movies & shows → More addons; "On for everyone"
  leaves kids profiles out). Switched on, Watch gets a **Live** tab; a profile with only Live TV opens Live instead of
  Movies.
- **The Live tab**: Favourites first (this profile's, in its order), then a row per group, each channel with its
  number, logo and what's on (a bar for how far in). **Guide**: channels down, time across, three hours at a time, now
  marked; a programme plays its channel.
- **Remind me** (0.2.170, the owner's pick 2026-11-06): hold OK on a later programme in the Guide (right-click or the
  menu key on a computer, a long-press on a phone) → Remind me when it starts (a bell on it; again to take it off). At
  its start: a note on any open Encore TV page with Watch now (`LiveRemind`: it looks at the next one's start, by the
  server's clock), a phone notification "On now: …" at any hour (quiet hours are for new things, not what you asked
  for), and the alert in New for you. It's on Home's Coming this week too. A programme already on, one not in the guide
  any more, or one above a kids profile's level can't be reminded of.
- **A channel's page** (`#/play/lt:<addon>:<key>`): what's on now and next, Favourite, Last channel, more in its group.
  Changing channel: Page Up/Down or Channel Up/Down where the browser sees them, a number typed (1.5 s after the last
  digit, or Enter), the phone remote's next/previous, the overlay's **Channels** list (Down while watching on a TV;
  favourites, its group, then the rest) and **On now**. Channel up/down goes through your favourites when you're on one
  of two or more, else every channel by number.
- **Dead channels** are hidden: each night at 4 (`LIVETV_CHECK_HOUR`) every channel is asked for its first bytes;
  ones that don't answer are left out until the next check (an admin can run it now:
  `POST /api/admin/livetv/<id>/check?dead=1`; Profiles & server → Read again reads the list and guide now). The check is skipped while a service's every allowed connection is in use (it would be one too many).
- **Guide coverage** (0.2.187, the owner's idea 2026-11-06): Profiles & server → the list's row → Guide coverage (a
  fold under its status; `Source.coverage`, in `status()`'s `coverage`; `liveCoverage` in web-shared/admin.js): how
  many of the channels that play have programmes, by country (from `tvg-country` or the tvg-id's ending), each guide
  the last read went through (its site and file name, never its query: an Xtream guide link carries the login;
  `iptv.guide_label`, errors through `iptv.no_secrets`), when, how many channels it gave, or why it wasn't read
  ("not needed" when every channel already had one), and the channels with none (300 at most, by group and name).
- **Pick its guide…** (0.2.188, the owner's idea 2026-11-06; who may: .claude/solo-questions.md Q14): in the Guide,
  hold OK on a channel's name or its "No guide" row (right-click, long-press; or Not its programmes? on a programme's
  menu) → Pick its guide…: the guide it has now (found by itself, picked by hand, or none), the guide channels most
  like its name in the guides read (`iptv.guide_index`/`guide_candidates`: the same name, one with it in it, then
  letter pairs; another country lower), Look for another name…, No guide for it, and Back to the one found by itself.
  A pick is the list's, for everyone: kept in `Source.picks` (key → guide link, guide channel id, name, who, when;
  kept when the list's settings change), its guide read for it at once (`_pick_held`: that guide alone, the page
  waits up to 10 s), and in every read after (`_read_guide`: a picked channel only from its pick, its guide read even
  when it isn't one of the first). The guides' channels come from each read (`Source.names`, its own file
  `<id>.names.json`, 30,000 a guide at most). A page sees a guide as `guide_hash` and `guide_label`, never its link.
  Not kids profiles (403, and not in kids.py's list). Admin → Live TV's Guide coverage lists the picks with who made
  them and Undo (`POST /api/admin/livetv/<id>/guidepick`). Routes: `GET`/`POST /api/tv/livetv/guidepick/<channel>`.
- **Kids profiles**: only the groups listed in the addon's "Groups kids profiles see" (empty: no Live TV for them), and
  a programme rated above the profile's level (`kids.LEVELS`) is marked "Not for this profile" and won't play. A
  programme with no rating plays.
- Not on a Chromecast (the cast refuses a channel).
- **The TV app's player** (the owner's n1, app 1.0.201; and in chat 2026-12-18, app 1.0.202): CH+ / CH− step the
  channels, and so do **Up** (the next channel) and **Down** (the one before) while the controls are hidden (their
  remote's channel keys were remapped to seeking); OK brings up the controls. After a step the channels either side
  show for 8 s (`NearbyCard.kt`; the arrows step on); More → What's on nearby shows them to pick from (the arrows move
  along it, OK plays). More → Record what's on now records it (in Recordings). The big controls have a More button on a
  channel for these (`ControlsStyle.liveMoreB`); the standard controls' ⋮ has them too.

## How it works

- **Lists** (`Source`, one per IPTV addon): read in the background every 6 hours (`LIVETV_LIST_EVERY`), the guide too
  (`LIVETV_GUIDE_EVERY`), from 3 hours back to 36 ahead; a list or guide that fails is tried again in 15 or 30 minutes,
  keeping the last good one. Kept in memory and in `DATA_DIR/livetv/<id>.json`; changed settings read it all again.
- **Parsing** (`iptv.py`): an M3U's `#EXTINF` attributes (`tvg-id`, `tvg-chno`, `tvg-logo`, `group-title`, or
  `#EXTGRP`), the name after the first unquoted comma, `#EXTVLCOPT`/`#EXTHTTP` headers (user agent, referrer) kept per
  channel; at most 5000 channels. XMLTV is read as a stream (gzip or not; past 400 MB unpacked it keeps what came
  before), matched to channels by `tvg-id` (also without an iptv-org feed: `CNN.us@East` is `CNN.us`), else by name.
  Xtream: `player_api.php`
  (login, `max_connections`, live categories and streams as HLS links) and `xmltv.php`. A channel's key is a hash of its
  name, `tvg-id` and group, so favourites survive the list being read again.
- **Two lists with the same channel** (0.2.160): shown once, from the list first on Profiles & server (`visible`,
  `iptv.same_channel`: its `tvg-id` without a feed, else its name without "(720p)" and the like).
- **Guides** (0.2.159): a list names one or several in `url-tvg`/`x-tvg-url` (Free-TV: 101, one per country, and an
  all-countries one of 210 MB). `iptv.guide_order` picks up to 4 (`LIVETV_GUIDES_MAX`): when some are named for its
  channels' countries (`tvg-country`, else the `tvg-id`'s ending; Free-TV's `epg_ripper_US1.xml.gz`), those, most
  channels first; else the first ones in the list's order. Each keeps only the programmes of channels not found yet,
  and reading stops once every channel has its guide. One that fails is passed over (Profiles & server: "1 of its
  guides not read"); all failing is the guide's error. A numbered guide that answers 404 is looked for under the same
  name with another number, and remembered (`iptv.guide_siblings`, `Source.moved`): guide sites renumber their files
  and lists lag behind (0.2.160: Free-TV still names epgshare01's `US1` and `US_LOCALS2`, now `US2` and `US_LOCALS1`).
- **Guides are read in the background** (0.2.160; `Source.refresh`, `guide_busy`): a page never waits on one (the US
  locals guide is 60 MB). A list's first read waits up to 5 s for its guide (a small one is there at once); after
  that the Live tab and the Guide say "The guide is still being read…" and Profiles & server "reading its guides…".
  Read again reads the list now and its guides in the background (the admin route's `?wait=1` waits: tests). A list
  saved before 0.2.160 (only its first guide kept) is read again at the first start (`FILE_V`).
- **The Guide page** asks only for the channels it shows (200 at most), by `POST /api/tv/livetv/guide` {start, hours,
  ids} since 0.2.185: as `?ids=` they passed the server's 4096-character URL limit on a big list (the owner's report
  2026-11-07, "URL too long"; the GET stays for a short list). It draws 30 rows at once and the rest
  in steps; while a guide is being read it asks again every 8 s (up to 15 times) and fills the waiting rows where they
  are, without holding the page (focus settles at once). The Live tab draws its first 6 groups at once.
- **Guides spelled their own way** (0.2.161, the owner's report "no programmes on channels"): epgshare01 writes
  `BUZZR.Stream.us2` for Free-TV's `Buzzr.us`, so only 4 of the US list's 28 channels matched. `iptv.match_guide` now
  tries the exact `tvg-id`, the exact name, then a loose key (`iptv.loose_key`: case, signs, bracketed tags, an id's
  `.us2` ending and `@feed`, CamelCase, and words like HD, TV, Stream, Channel, Live, National set aside; under 3
  letters left is no key) among the guide's channels of the same country (`iptv.country_fits`, gb = uk), those with
  programmes first: 12 of 28, each one checked right. The XMLTV reader clears its root as it goes (67 → 33 MB).
- **Guides for what you look at** (0.2.161, the owner's report "slow or never loads"): Free-TV's every-country list
  (2053 channels, 97 countries) read the 4 guides with the most channels (Italy, Hungary, the UK, Greece) and never
  the US one, so its All view (the first 200 channels, Albania first) said "No guide" on every row. Now the Guide (two
  countries at most, those with the most channels shown) and playing a channel ask for the countries of channels with
  no guide (`Source.ask_guide`): read at once in the background, and first from then on (`iptv.guide_order(first=)`,
  up to `FIRST_MAX` 6), kept 14 days (`WANT_KEEP`; the save file's `"want"`, reset when the settings change). The
  answer says `reading` and the page fills in by itself. Guides weren't read up front instead: the US ones add up to
  hundreds of MB (US_LOCALS1 is 60 MB packed, 541 MB unpacked).
- **The tuner** (`Tuner`, the owner's "one connection, shared"): the first person to play a channel starts one ffmpeg
  that reads it from the service once and writes fragmented-MP4 HLS (4 s pieces, the last 8 kept) under
  `DATA_DIR/livetv/tune/`; everyone watching that channel fetches the pieces from Encore. The picture is copied as it
  is, the sound made AAC stereo 160k so browsers play it too (fMP4, not MPEG-TS: the page has no TS converter). A tuner
  nobody has asked for in a minute stops (`LIVETV_IDLE_STOP`). One someone is watching or recording that brings nothing new for 12 s, or
  whose ffmpeg stopped, is started again at the source's newest point, its pieces numbered on after a break in the
  playlist (`Tuner.restart`, `Tuner.playlist`, 0.2.345: the owner's Rugrats repeating its last seconds and 90's Kids
  recordings stopping after a minute); only restarts after one that made nothing count towards giving up (6 in 10 min). An Xtream service's limit is kept: one more channel than
  it allows is refused, saying what's on. Restarting the server waits while someone watches ("someone is watching Live
  TV").
- **Never left running**: ffmpeg is started from one lasting thread (`SPAWNER`) with Linux's `PR_SET_PDEATHSIG`, so it
  stops when the server does, however it stops (the signal follows the thread that started it: a request thread ends,
  so it can't be one of those); `stop_all` at exit elsewhere. An addon removed stops its tuners and drops its file.
- **Item type** `livetv` (`clean_item` in `tv.py`): history and the heartbeat count time watched, never a position.
  The page treats it like an addon item (no YouTube buttons).
- **Logos** come through `/api/tv/livetv/logo/<addon>/<key>` (fetched once, checked to be an image, kept), because
  lists' logos are often plain http and `/api/img` takes only listed https hosts.

## Security

- **Streams only from the server** (the standing rule): devices get `/api/tv/livetv/hls/…` links; the service's
  address never reaches a page. Each playlist and piece link is signed for the profile (`?s=`, HMAC with a key made at
  start), so a link can't be used by another profile or after a restart.
- **The address rule** (`iptv.address_ok`): IPTV services are often plain http on an odd port, or a tuner on the home
  network, so it's wider than an addon's (`addons.url_ok`: public https only): http or https to any host except this
  machine, link-local (a cloud's metadata service), multicast, unspecified and reserved addresses; redirects are checked
  the same way. Hosts on Profiles & server → Addons on your network are allowed. Lists come only from an admin.
- **Known limit**: ffmpeg fetches an HLS channel's own playlists and pieces itself, so addresses inside a channel's HLS
  aren't checked by the rule (only the channel's own link and its redirects through Encore's opener are). A service an
  admin trusts with a list is trusted that far.
- Kids profiles can reach only the Live routes in `kids.ALLOW`; starting a channel counts as starting something
  (`kids.STARTS`, for bedtime and asks).

## Remind me: how it works

- `POST /api/tv/reminders {"kind": "programme", "channel": "lt:…", "start"}` (`alerts.api_tv_reminders_set`): the
  programme is looked up in the channel's guide (`livetv.find`, `Source.programmes`, by its start to the second); kept
  as a reminder `prog:<channel>:<start>` (the same table as a show's or an anime's, `tv_reminders`) with its title, the
  channel's name and logo, start and stop. `GET /api/tv/reminders` gives a programme's title, channel and name, and
  the server's `now`.
- A programme's alert is made fresh on each `GET /api/tv/alerts` (not from `alerts_collect`'s 10-minute cache), from
  its start; `"remind_next"` is when the next one starts. Its link plays the channel (`#/play/lt:…`).
- The phone app (`Alerts.kt`): each check books a one-time check (`lookAt`, WorkManager, unique `encore-remind`) 15 s
  after `remind_next`; setting one in the page asks the app to look now (`EncoreTVAndroid.remindersChanged`), so one
  starting within the hour is known. Programme alerts are told once each (`Prefs.remindTold`), while still on, at any
  hour, apart from the hourly watermark. WorkManager may run it a little late when the phone is dozing.
- Not on a TV box's own notifications (TV boxes don't check alerts); the open page's note is the TV's, and a
  native player in front of the page hides it.

## Recording (0.2.174)

The owner's picks (2026-11-06): every profile records; a recording goes 30 days after it ends unless it's kept; it runs
from 2 minutes before a programme's start to 5 minutes after its end; it comes through the channel's shared tuner; it's
in Library. `server/record.py`, store `tv_recordings`.

- **Asking:** hold OK on a programme in the Guide (right-click on a computer, long-press on a phone, the menu key) →
  Record it (Record it from now on one on now). The programme is marked with a red dot; the same menu takes it off.
  `POST /api/tv/livetv/record {channel, start}` (from the channel's guide: one not in it, ended, or above a kids
  profile's rating is refused; none starts with under 2 GB free, `RECORD_MIN_FREE`). Asked twice: the same one.
- **Recording:** from its window's start (`due()`: on asking, and every 10 s), a thread keeps the channel's tuner on
  (`livetv.tune`, shared with whoever watches it) and copies its fMP4 HLS pieces into `DATA_DIR/livetv/rec/<id>` as
  they're made; nothing is encoded. The folder's playlist is an EVENT one while it records (watchable from its start),
  VOD once done. A tuner that stops and starts again carries on in a new part (a discontinuity, its own init piece).
  States: planned, recording, done, partial (parts missing), missed (the server was off), failed.
- **Library → Recordings** (`#/live/recordings`, also on the Live tab): each with its channel, when, how long, Watch,
  Keep (it never goes by itself) and Delete (pressed twice; it stops one that's recording). `GET /api/tv/livetv/recordings`,
  `POST /api/tv/livetv/recordings/<id> {keep}` or `{remove: true}`.
- **Watching:** `#/play/rec:<id>` (`Player.openRecording`): its playlist and pieces from
  `/api/tv/livetv/rec/<id>/…?s=<sig>` (signed for the profile, as a channel's are; metered as live). Nothing plays
  after it. **Since the owner's picks of 2026-11-07:** where you stopped is kept like a movie's (an item of type
  `recording`, `rec:<id>`, in `tv.clean_item`), so it's in Continue watching (`rcard`: the record sign, the channel's
  name) and Play carries on from there; seen to its end, it leaves; its time counts in Stats under its channel's name
  ("<channel> (recorded)" among Channels: `stats.key_of`); and a phone that's casting sends it to the screen
  (`renderRecording`, as a channel's page does), which opens it from its own profile's recordings (a Chromecast can't:
  it plays on the phone, saying so).
- **Tidying:** once an hour, recordings over 30 days since they ended go (unless kept), and folders no recording owns.
- **Record a series (0.2.183):** the same menu → Record every airing (Recording every airing: stop the series, once
  it's on). Every airing with that programme's name on that channel (spaces and case don't count: `tidy_title`), this one
  too, from the Guide's next 7 days (`SERIES_DAYS`), each planned as an ordinary recording marked with its series (up to
  40 planned at a time, `SERIES_MAX`). `plan_series()` looks again every 10 minutes (`RECORD_SERIES_EVERY`) and when it's
  asked for, so the Guide's new days are planned as they come. **An episode it has already isn't recorded again** (the
  owner's pick, 2026-11-07): when the Guide numbers episodes (`episode-num`, onscreen or xmltv_ns), each one planned,
  recorded or taken off is kept on the series (`got`, `ep_key`: spaces and case don't count) and its repeats are left
  out. A guide that doesn't number them: every airing, repeats too (the lists Encore reads have no "new" mark, and a
  sub-title can be the same every day). An airing the profile takes off
  (Don't record it, or Delete on one recording) isn't planned again (the series' `skip`); asking for the series again on
  that airing wants it after all. Stop the series takes off what it planned and keeps what it recorded or is recording.
  A kids profile's series only plans what it may watch. Store `tv_record_series` (up to 100 per profile).
  `POST /api/tv/livetv/record {channel, start, series: true}` → `{planned, series, item}`; `POST /api/tv/livetv/series/<id>
  {remove: true}`; `GET /api/tv/livetv/recordings` has `series` (each with `planned` and `next`). Library → Recordings
  lists the series first (Next …, N more planned, Stop the series), then the recordings, with only each series' next
  planned one (the rest are in its line).
- Not built yet: casting a recording to a TV, and a recording's place kept (both wait on the owner: .claude/solo-questions.md 7).

## Discover (0.2.193)

The owner asked (2026-11-07): "For the guide, and for live tv in general, can we have a discover page like our
movie/tv has already? With so many channels it's hard to find anything." Their answers are on the decisions page
(https://claude.ai/artifact/MVpuQ7g3LvVHGoeWvpHqwf, collection `picks`).

- **The Live tab** is now Guide · Discover · Recordings, a search box, Favourites, and the groups as one row of chips
  (each with its count). A group chip opens `#/live/discover?show=channels&group=<g>`: every channel in the group,
  with or without a guide. With no favourites, a one-line hint says how to star one (default L1).
- **Discover** (`#/live/discover`, page `Live.discover`, route `GET /api/tv/livetv/discover`) shows programmes, the
  channel on each card, or (Show: Channels) the channels. Its chip rows: When (On now, Starting soon = within the
  hour, Tonight = 6 pm to 3 am, Tomorrow = midnight to midnight; Any time when searching = the next 36 h the guide
  keeps), Kind, Country, Language. Tonight and tomorrow are the device's own: the page sends `from` and `to`.
  A chip changes the address with `history.replaceState` and asks again for the results only, so focus stays on it.
- **The order** (the owner's pick, combined): favourites (in their order), then the channels this profile watched
  most in the last 60 days (`store.watch_live`, from Stats' `yt:lt:` keys), then the rest by number; within each, on
  now first, then starting soonest.
- **Kind** (`iptv.kind_of`): the programme's XMLTV `<category>` first, then the channel's group, then its name, by
  word starts (ESPN, NFL, beIN → Sports; CNN, Newsmax, weather → News; Nick, Cartoon, PBS Kids → Kids; HBO, TCM,
  "movie" → Films; Discovery, History → Documentaries; MTV, CMT → Music; HGTV, Food, TLC → Lifestyle). In Channels,
  a channel's kind is what's on it now.
- **Country** (`iptv.disc_country`): `country_of` (tvg-country, else the tvg-id's ending), else the group's prefix
  ("US| News", "UK | Sport", "[CA] Kids"; known codes only); "uk" is "gb". **Language** (`iptv.disc_language`): the
  M3U's `tvg-language` (kept as `language` since 0.2.193; stored lists pick it up at their next read), else the
  country's main language (default L2).
- **Facets**: each chip's count is worked out before the Kind, Country and Language filters, so the chips show what
  exists. A row with one choice only isn't shown.
- **Search** matches a programme's title or episode name, or a channel's name; channel name matches show as a row
  above the programmes.
- **A later programme** opens a menu on OK or click: Remind me, Record it, Watch the channel now, the favourite.
  Hold OK, right-click, long-press or the menu key opens it on one on now too.
- **Kids profiles** see only their groups (as everywhere in Live TV), and programmes above their level are left out.
- **The Guide's filters (0.2.194)**: below its group chips, Kind and Country chips (each with its count among the
  group's channels; a row with one choice isn't shown). A channel's kind there is what's on it now, else its group's
  or name's (`kind`, `country`, `language` on each channel of `GET /api/tv/livetv`). Discover's See in the Guide
  takes its group, kind and country there.
- Later stretches: TMDB for films and series, Tell me when it's on, hiding a group or
  channel, Your shows on live TV (a row, and on Home), the ideas (teams, colours by kind, report a broken channel,
  Surprise me).

## Tests

- `tests/test_iptv.py`: M3U (names with commas, headers, groups), XMLTV times and parsing (by name, cut short),
  guide matching (feeds too), which guides a list reads, the free lists, the address rule, Xtream addresses.
- `tests/livetv_test.py` (ports 9578/8578/8577): end to end against the fake IPTV service in `tests/mock_media.py`
  (`iptv_mock`: an M3U naming a missing guide and one that has moved to the next number, an Xtream login allowing one channel, `/xtream/hits`): the admin's form,
  switching on, the tab and guide, favourites, a channel playing through the tuner (fMP4, AAC), shared between profiles,
  Bandwidth, kids groups and ratings, the Xtream limit, the nightly check leaving a busy service alone, the reaper,
  removal.
- `tests/livetv_test.py` also: guide coverage (the list with a missing guide; the every-country one before and after the
  US guide is read); Pick its guide… (the closest, a name typed, a pick read at once and kept through a whole read,
  bad picks, another profile, No guide for it, an admin's Undo, not a kids profile). `tests/test_iptv.py`: the
  candidates' order. `tests/tv_web_test.mjs`: a channel's menu, the pick menu, a search, a pick, Admin → Live TV's
  list, Back to the one found by itself.
- `tests/livetv_test.py` also: Remind me on a later programme (the next to start, Coming this week, refused for one on
  now, not in the guide, another channel; not another profile's), its alert from the start despite the cache, removal.
- `tests/tv_web_test.mjs` (Live TV section): the Live tab, the Guide (Remind me: the menu, the bell, the note at its
  start with Watch now), a channel playing in the page (an AV1 file read
  with `-re` as if live; Playwright's Chromium has no H.264/AAC), Favourite, Page Up, Last channel.
- After a run, `pgrep -c ffmpeg` should be 0.

## Next (not built yet)

- Xtream movies and series: matched to titles by their TMDB/IMDb ids as versions (through the iptv part's `streams` and
  `meta`), and in their own rows on the Live tab.
- The other extras: Record a series, catch-up (Xtream `tv_archive`, M3U `catchup`), pause live (a longer
  list of pieces), your teams, two channels at once.
- The TV app: channel numbers typed on the remote (its channel keys and Up/Down step since app 1.0.201/1.0.202).
