# Encore TV fixtures

Shapes of what yt-dlp returns (`*_flat.json`, `watch_full.json`) and of YouTube's raw
`next` response (`next_response.json`), used by `tests/test_tv.py`.

These were **hand-built** from yt-dlp's documented output and its YouTube extractor source
(yt-dlp 2026.8.19), because YouTube can't be reached from the build sandbox. To replace them
with real captures, run on a machine that can reach YouTube:

    python3 tools/record_tv_fixtures.py

then run the tests and commit the changed files (check the diff for anything personal first).

## Real captures (2026-10-20, yt-dlp 2026.8.19, recorded on an Encore server)

`tools/record_tv_fixtures.py --new-only`, trimmed:
- `watch_4k.json`: LXb3EKWsInQ, every format: H.264 to 1080p60, VP9 to 2160p60, VP9.2 and AV1 HDR10 only,
  HLS copies, storyboards sb0-sb3 (sheets are **WebP**, URL template `M$M.jpg`, one URL per sheet in `fragments`).
- `heads/<itag>.bin`: first 16 KB of 315 (VP9 2160p60), 303 (VP9 1080p60), 299 (H.264 1080p60), 251-drc
  (Opus), 140-drc (AAC). In the WebM files the Cues come right after Tracks (by ~1.4 KB), before the first Cluster.
- `storyboard_sb1.webp` (5×5 frames of 160×90), `storyboard_sb0.webp` (3×3 of 320×180).
- `live_watch.json`, `live_master.m3u8`, `live_media.m3u8` (first 30 of 720 segments): a 24/7 live stream;
  HLS with separate audio groups (233/234), 5 s MPEG-TS segments, a one-hour DVR playlist, path-style URLs.
- `channel_streams_flat.json`: a channel's Live tab (`live_status` is_live / was_live).
IPs and per-request values are replaced (`x`, `0.0.0.0`).
