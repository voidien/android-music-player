See AGENTS.md for the toolchain, tests, CI and how changes reach users.

## Map (two apps, one server, one deploy)

- `server/app.py` HTTP server, auth, relay, downloads (shared) · `store.py` SQLite (`app=""` music, `app="tv"` Encore TV)
- Music: `server/yt.py` (ytmusicapi + yt-dlp) · `web/` · `android/`
- Encore TV: `server/tv.py` (routes, `/tv/`) · `server/ytv.py` (all YouTube video code, yt-dlp) · `server/dash.py` · `web-tv/` · `android-tv/`
- Tests: `tests/` (fake providers `fake_provider.py`, `fake_tv.py`; fake media host `mock_media.py`)
- Encore TV design, decisions and TODOs: `docs/encore-tv.md`
