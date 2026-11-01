# Encore TV: movies and shows (Stremio addons, such as your AIOStreams)

Flag `tv_addons` (off until `ENCORE_FEATURES` lists it). Replaces Stremio for watching what your own AIOStreams
(or any Stremio addon with links, not torrents) finds, inside Encore TV, with each Encore profile using its own
addon.

## Using it

1. Server `.env`: `ENCORE_FEATURES=…,tv_addons`. If your AIOStreams runs on your home network or over plain http,
   list it: `TV_ADDON_HOSTS=192.168.1.10:3000` (host:port). Then `docker compose up -d`.
2. Each profile, Encore TV → Account → **Movies & shows**: paste the AIOStreams install link (Save & Install →
   Direct Manifest URL, `…/stremio/<uuid>/<password>/manifest.json`). Pick **Versions play**: *Through Encore*
   (default) or *Directly (app)*.
3. The **Movies** tab: Continue watching, a row per catalog, search; a title's page has Play / Resume and
   Versions…; a show's page has its seasons and episodes (an episode opens its versions; OK plays the first).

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
  taken from the request. With *Directly*, the plan also has `direct` (the link itself); the Android app plays
  that, a browser always uses the relay (its page only plays from its own server).
- Addresses (SSRF): the server only fetches public https hosts (resolved, every address global) or hosts in
  `TV_ADDON_HOSTS`, redirects included (`addons.url_ok`, `_CheckedRedirects`, and `app.upstream`'s host check).
  A name can still be pointed elsewhere between the check and the connection (DNS rebinding); keep the instance
  tailnet-only if that matters to you.
- Where you stopped: `tv_positions` under ids `a:<type>:<addon id>` (`a:series:tt0903747:1:2`), through
  `tv.clean_item`. YouTube's Continue watching leaves them out; `/api/tv/addon/continue` (and the Movies tab) has them.
- The Android app: `PlayerLink` takes the plan's `mime` (MKV); `Decoders.caps` also lists `hevc`, `hevchdr`, `dv`,
  `ac3`, `eac3`, `dts`, `truehd` where the device decodes them, so the page marks versions it can't play.
  A browser marks MKV, HEVC, DTS/TrueHD (and AC-3 where it can't) as "plays in the Encore TV app".

## Tests

`tests/test_addons.py` (shapes, address checks), `tests/tv_addons_test.py` (end to end against a fake addon in
`tests/mock_media.py`: two profiles with their own configurations, relay and direct, ranges, signatures, refused
addresses, Continue watching), `tests/tv_web_test.mjs` (Account panel, rows, search, a show's seasons, the version
picker with the keyboard, playing through the server, Resume).

## Next (not built yet)

- Audio and subtitle tracks: pick them in the player, addon subtitles (SRT/VTT) as `SubtitleConfiguration` and
  `<track>`, preferred languages per profile.
- Next episode by itself (the same `bingeGroup`), "still watching?".
- Watch Later, likes and playlists for titles; casting a title to a TV.
- Skip intro/recap markers, trakt history, a calendar of upcoming episodes.
