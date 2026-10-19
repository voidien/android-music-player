# Encore TV fixtures

Shapes of what yt-dlp returns (`*_flat.json`, `watch_full.json`) and of YouTube's raw
`next` response (`next_response.json`), used by `tests/test_tv.py`.

These were **hand-built** from yt-dlp's documented output and its YouTube extractor source
(yt-dlp 2026.8.19), because YouTube can't be reached from the build sandbox. To replace them
with real captures, run on a machine that can reach YouTube:

    python3 tools/record_tv_fixtures.py

then run the tests and commit the changed files (check the diff for anything personal first).
