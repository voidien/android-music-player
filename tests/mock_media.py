"""Plays googlevideo.com for tests: audio bytes with Range support, and a
/expire/<id> switch that makes the next request answer 403 like a stale YouTube stream URL."""
import hashlib
import os
import re
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIZE = 300_000
EXPIRED = set()
QUIET = set()   # /quiet/<id>: its next stream request sends a part, then goes silent (like googlevideo sometimes does)
EXPIRE_AFTER = {}  # id -> requests to allow before answering 403 once (a link expiring mid-song)
REFUSED = {}   # id -> how many requests REFUSE_OLD refused
REFUSE_OLD = {}   # /refuse-old/<id>: its links handed out until now are all refused (403), a fresh lookup's work (0.2.305)
RANGES = []  # every Range header seen, so tests can check chunking
# the Subtitle Test film's lines (subsync.py): its sound is loud exactly then (tv_addons_test's subs-target.mkv), and
# OpenSubtitles offers them in sync, 2 s late, and timed for 25 frames a second (each line at its time / 1.04271)
SYNC_CUES = [(1.5, 3.0), (5.0, 7.5), (9.0, 9.8), (12.0, 15.0), (17.5, 18.5), (21.0, 24.0), (26.5, 27.2), (29.0, 31.5),
             (34.0, 36.5), (38.0, 38.8), (41.0, 44.0), (46.5, 47.5), (49.0, 52.0), (54.0, 55.0), (57.0, 59.0)]
SYNC_TIMES = {"good": lambda t: t, "late": lambda t: t + 2.0, "pal": lambda t: t / 1.04271}


def os_hash_file(path):
    """OpenSubtitles' hash of a file (its size plus its first and last 64 KB as little-endian 64-bit numbers)."""
    import struct
    with open(path, "rb") as f:
        data = f.read()
    h = len(data)
    for buf in (data[:65536], data[-65536:]):
        for (x,) in struct.iter_unpack("<Q", buf[:len(buf) // 8 * 8]):
            h = (h + x) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}", len(data)


BIG_SIZE = 5_000_000_123   # /big/film.mkv: bigger than 32 bits and than 9 digits
BIG_DROP = [0]             # /drop-big/<n>: the next response stops (connection cut) after n bytes
BIG_RANGES = []
TS_COUNT = [0]   # /ts-metrics: Tailscale's counters, going up on each look (direct 4 MB, relayed 1 MB)


def big_bytes(a, b):
    """Bytes a..b-1 of the made-up big film."""
    return bytes((i * 31 + 7) % 251 for i in range(a, b))


def box(kind, payload):
    return (8 + len(payload)).to_bytes(4, "big") + kind + payload


def ebml(eid, payload, unknown=False):
    """A WebM (EBML) element: id bytes, 8-byte size (or "unknown"), payload."""
    size = b"\x01\xff\xff\xff\xff\xff\xff\xff" if unknown else bytes([0x01]) + len(payload).to_bytes(7, "big")
    return eid.to_bytes((eid.bit_length() + 7) // 8, "big") + size + payload


def webm(vid, itag):
    """A fake WebM shaped like YouTube's DASH files: EBML header, Segment with Info, Tracks,
    Cues, then a Cluster (tests/fixtures/tv/heads/315.bin has the real thing)."""
    filler = (hashlib.sha256(f"{vid}{itag}".encode()).digest() * 4000)[:120_000]
    cues = b"" if vid.startswith("m") else ebml(0x1C53BB6B, b"\0" * 300)   # "m…": no index, like the MP4s
    body = ebml(0x1549A966, b"\0" * 40) + ebml(0x1654AE6B, b"\0" * 60) + cues + ebml(0x1F43B675, filler)
    return ebml(0x1A45DFA3, b"\x42\x82\x84webm") + ebml(0x18538067, body, unknown=True)


def video(vid, itag, ext="mp4"):
    """An MP4 for Encore TV tests. Real files from MOCK_VIDEO_DIR (<itag>.mp4) for browser tests;
    otherwise a fake one shaped like YouTube's DASH files (ftyp, moov, sidx, then media), or
    without an index when the id starts with "m" (a muxed-only video)."""
    d = os.environ.get("MOCK_VIDEO_DIR")
    if d and os.path.exists(os.path.join(d, f"{itag}.{ext}")):
        with open(os.path.join(d, f"{itag}.{ext}"), "rb") as f:
            return f.read()
    if ext == "webm":
        return webm(vid, itag)
    filler = (hashlib.sha256(f"{vid}{itag}".encode()).digest() * 4000)[:120_000]
    head = box(b"ftyp", b"dash" + b"\0" * 20) + box(b"moov", b"\0" * 700)
    mdat = box(b"mdat", filler)
    if not vid.startswith("m"):   # an index of three 2-second pieces (sizes add up to the mdat box)
        n = len(mdat) // 3
        refs = b"".join(size.to_bytes(4, "big") + (2000).to_bytes(4, "big") + (0x90000000).to_bytes(4, "big")
                        for size in (n, n, len(mdat) - 2 * n))
        sidx = b"\0\0\0\0" + (1).to_bytes(4, "big") + (1000).to_bytes(4, "big") + b"\0" * 8 + b"\0\0" + (3).to_bytes(2, "big") + refs
        head += box(b"sidx", sidx.ljust(100, b"\0"))
    return head + mdat


def audio(vid):
    if os.environ.get("MOCK_AUDIO_FILE"):  # real, decodable audio for browser tests
        with open(os.environ["MOCK_AUDIO_FILE"], "rb") as f:
            return f.read()
    b = hashlib.sha256(vid.encode()).digest()
    return (b * (SIZE // len(b) + 1))[:SIZE]


# SponsorBlock answers (by video id; looked up by hash prefix like the real service)
SPONSOR = {
    "vvvvvvvvvv1": [   # fits the browser test's 6 s clip
        {"category": "sponsor", "actionType": "skip", "segment": [2.0, 4.0], "UUID": "sb-sponsor-1"},
        {"category": "intro", "actionType": "skip", "segment": [0.0, 1.5], "UUID": "sb-intro-1"},
        {"category": "poi_highlight", "actionType": "poi", "segment": [5.0, 5.0], "UUID": "sb-hl-1"},
        {"category": "chapter", "actionType": "chapter", "segment": [0.0, 6.0], "UUID": "sb-chapter"},
    ],
    "decoy072561": [   # shares vvvvvvvvvv1's hash prefix (2e50), so it comes back too and must be left out
       {"category": "sponsor", "actionType": "skip", "segment": [1.0, 3.0], "UUID": "sb-decoy"}],
}


# A live stream, HLS like YouTube's (master + media playlists, a window that moves with time).
# MOCK_HLS_DIR: real fMP4 segments (init.mp4, seg<n>.m4s from ffmpeg) for browser tests;
# otherwise fake bytes. "Live" starts at the first request for that video.
LIVE_START = {}


def hls(path, host):
    import time
    d = os.environ.get("MOCK_HLS_DIR")
    m = re.match(r"^/hls/([A-Za-z0-9_-]{11})/(master\.m3u8|video\.m3u8|audio\.m3u8|init\.mp4|seg/(\d+)\.m4s)$", path)
    if not m:
        return 404, b"", "text/plain"
    vid, what = m.group(1), m.group(2)
    base = f"http://{host}/hls/{vid}"
    if what == "master.m3u8":
        audio = not d   # browser tests: one muxed rendition; server tests: separate audio, like YouTube
        lines = ["#EXTM3U", "#EXT-X-INDEPENDENT-SEGMENTS"]
        if audio:
            lines.append(f'#EXT-X-MEDIA:URI="{base}/audio.m3u8",TYPE=AUDIO,GROUP-ID="a",NAME="Default",DEFAULT=YES,AUTOSELECT=YES')
        lines += [f'#EXT-X-STREAM-INF:BANDWIDTH=300000,CODECS="av01.0.00M.08",RESOLUTION=320x180,FRAME-RATE=25{",AUDIO=\"a\"" if audio else ""}',
                  f"{base}/video.m3u8"]
        return 200, ("\n".join(lines) + "\n").encode(), "application/vnd.apple.mpegurl"
    if what in ("video.m3u8", "audio.m3u8"):
        start = LIVE_START.setdefault(vid, time.time())
        count = len([f for f in os.listdir(d) if f.endswith(".m4s")]) if d else 1000
        now = min(int(time.time() - start) + 4, count)          # segments "recorded" so far
        first = max(0, now - 6)
        lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-TARGETDURATION:1", f"#EXT-X-MEDIA-SEQUENCE:{first}", '#EXT-X-MAP:URI="init.mp4"']
        for n in range(first, now):
            lines += ["#EXTINF:1.000,", f"seg/{n}.m4s"]                # relative, like some servers send
        return 200, ("\n".join(lines) + "\n").encode(), "application/vnd.apple.mpegurl"
    name = "init.mp4" if what == "init.mp4" else f"seg{m.group(3)}.m4s"
    if d:
        p = os.path.join(d, name)
        if not os.path.exists(p):
            return 404, b"", "text/plain"
        with open(p, "rb") as f:
            return 200, f.read(), "video/mp4"
    return 200, (b"FAKESEG" + name.encode()) * 100, "video/mp4"


def sponsor_segments(prefix):
    import json
    out = [{"videoID": vid, "segments": segs} for vid, segs in SPONSOR.items()
           if hashlib.sha256(vid.encode()).hexdigest().startswith(prefix)]
    if not out:
        return 404, b"Not Found", "text/plain"
    return 200, json.dumps(out).encode(), "application/json"


def addon(path, host):
    """A fake Stremio addon (an AIOStreams configuration) at /addon/<config>/..., for Encore TV's movies and
    shows: two catalogs (movies, with search; shows), details, and versions (a playable MP4, an "MKV", a
    torrent-only one that must be left out, one on a host Encore mustn't reach)."""
    import json
    m = re.match(r"^/addon/([A-Za-z0-9]{1,20})/(.+)\.json$", urllib.parse.unquote(path))
    if not m:
        return 404, b"", "text/plain"
    cfg, rest = m.groups()
    base = f"http://{host}"
    movies = [{"id": "tt0000001", "type": "movie", "name": f"Test Movie ({cfg})", "poster": f"{base}/img/p1.jpg", "releaseInfo": "2021"},
              {"id": "tt0000003", "type": "movie", "name": "Another Film", "poster": f"{base}/img/p3.jpg", "releaseInfo": "1999"}]
    shows = [{"id": "tt0000002", "type": "series", "name": "Test Show", "poster": f"{base}/img/p2.jpg", "releaseInfo": "2019-2022"}]
    ok = lambda d: (200, json.dumps(d).encode(), "application/json")  # noqa: E731
    if rest == "manifest":
        return ok({"id": f"test.aiostreams.{cfg}", "version": "2.0.0", "name": f"AIOStreams {cfg}", "resources": ["catalog", "meta", "stream", "subtitles"],
                   "types": ["movie", "series"], "catalogs": [
                       # (like AIOStreams with a debrid service: its own library first, and names shared by movies and shows)
                       {"type": "movie", "id": "e86.realdebrid-downloads", "name": "RealDebrid Downloads"},
                       {"type": "movie", "id": "top", "name": "Popular movies", "extra": [{"name": "search"}, {"name": "skip"}]},
                       {"type": "series", "id": "shows", "name": "Popular shows", "extra": [{"name": "genre", "options": ["Drama"]}]},
                       {"type": "movie", "id": "find", "name": "Search only", "extra": [{"name": "search", "isRequired": True}]},
                       {"type": "series", "id": "anime", "name": "Anime", "extra": [{"name": "search", "isRequired": True}]},
                       {"type": "movie", "id": "trend", "name": "Trending"}, {"type": "series", "id": "trend", "name": "Trending"}]})
    anime = [{"id": "kitsu:1", "type": "series", "name": "Test Anime", "poster": f"{base}/img/a1.jpg", "releaseInfo": "2020"}]
    mc = re.match(r"^catalog/(movie|series)/(top|shows|find|anime|trend|e86\.realdebrid-downloads)(?:/(.*))?$", rest)
    if mc and mc.group(2) == "anime":
        extra = dict(urllib.parse.parse_qsl(mc.group(3) or ""))
        return ok({"metas": [x for x in anime if extra.get("search", "").lower() in x["name"].lower()]})
    if mc:
        extra = dict(urllib.parse.parse_qsl(mc.group(3) or ""))
        if extra.get("search", "").startswith("broken search") and mc.group(2) == "find":   # (one of the addon's searches failing)
            return 500, b"", "text/plain"
        items = movies if mc.group(1) == "movie" else shows
        if "search" in extra:
            items = [x for x in movies + shows if extra["search"].lower() in x["name"].lower()]
        return ok({"metas": items if not extra.get("skip") else []})
    if rest == "meta/series/kitsu:1":
        return ok({"meta": {**anime[0], "description": "An anime for testing.",
                            "videos": [{"id": f"kitsu:1:{e}", "episode": e, "title": f"Anime episode {e}", "released": f"2020-01-0{e}"} for e in (1, 2, 3)]}})
    if rest in ("meta/series/kitsu:100", "meta/series/kitsu:101"):   # the long anime (AniList 1100, 1101) as the addon's shows: 120 episodes
        k = rest.rsplit(":", 1)[1]
        return ok({"meta": {"id": f"kitsu:{k}", "type": "series", "name": "Long Anime" if k == "100" else "Arc Anime", "poster": f"{base}/img/a{k}.jpg",
                            "releaseInfo": "2020", "description": "A long anime for testing.",
                            "videos": [{"id": f"kitsu:{k}:{e}", "episode": e, "title": f"Long episode {e}", "released": "2020-01-01"} for e in range(1, 121)]}})
    if re.match(r"^subtitles/(movie|series)/", rest):   # the addon's subtitles resource
        return ok({"subtitles": [{"id": "s3", "url": f"{base}/subs/fr.vtt", "lang": "fre"}, {"id": "s1", "url": f"{base}/subs/en.srt", "lang": "eng"}]})
    if rest == "meta/movie/tmdb:777":   # like AIOStreams' TMDB catalogs: a movie by its TMDB id, its versions under its IMDb id
        return ok({"meta": {"id": "tmdb:777", "type": "movie", "name": "Test Movie (TMDB id)", "releaseInfo": "2021", "imdb_id": "tt0000001",
                            "behaviorHints": {"defaultVideoId": "tt0000001", "hasScheduledVideos": False}}})
    if rest == "meta/movie/tt0000047":   # a film with two sound tracks, Japanese first (a browser's Audio menu: webaudio.py)
        return ok({"meta": {"id": "tt0000047", "type": "movie", "name": "Dual Sound Film", "releaseInfo": "2022", "poster": f"{base}/img/p1.jpg"}})
    if rest == "stream/movie/tt0000047":
        return ok({"streams": [{"name": "AIOStreams\n1080p", "description": "Dual.Sound.Film.2022.1080p.WEB.Dual.Audio.webm",
                                "url": f"{base}/files/dual-sound.webm", "behaviorHints": {"filename": "Dual.Sound.Film.2022.1080p.WEB.Dual.Audio.webm"}}]})
    if rest == "meta/movie/tt0000059":   # OpenSubtitles checked against the version (subsync.py): Japanese sound
        return ok({"meta": {"id": "tt0000059", "type": "movie", "name": "Subtitle Test", "releaseInfo": "2022", "runtime": "1 min",
                            "poster": f"{base}/img/p1.jpg"}})
    if rest == "stream/movie/tt0000059":
        return ok({"streams": [{"name": "AIOStreams\n1080p", "description": "Sub.Test.2022.1080p.WEB.mkv", "url": f"{base}/files/subs-target.mkv",
                                "behaviorHints": {"filename": "Sub.Test.2022.1080p.WEB.mkv"}}]})
    if rest == "meta/movie/tt0000058":   # what's really in a version (probe.py): names that don't say their languages
        return ok({"meta": {"id": "tt0000058", "type": "movie", "name": "Probe Test", "releaseInfo": "2023", "runtime": "120 min",
                            "poster": f"{base}/img/p1.jpg"}})
    if rest == "stream/movie/tt0000058":   # a Japanese-only file, and a dual-audio one with English subtitles; 12 GB and 3 GB
        return ok({"streams": [
            {"name": "AIOStreams\n2160p", "description": "Probe.Test.2023.2160p.WEB-DL.mkv\n12 GB", "url": f"{base}/files/borrow-target.mkv",
             "behaviorHints": {"filename": "Probe.Test.2023.2160p.WEB-DL.mkv"}},
            {"name": "AIOStreams\n1080p", "description": "Probe.Test.2023.1080p.WEB-DL.mkv\n3 GB", "url": f"{base}/files/borrow-donor.mkv",
             "behaviorHints": {"filename": "Probe.Test.2023.1080p.WEB-DL.mkv"}}]})
    if rest == "meta/movie/tt0000045":   # a film whose first version the debrid service doesn't have yet (it plays a clip)
        return ok({"meta": {"id": "tt0000045", "type": "movie", "name": "Uncached Film", "releaseInfo": "2020", "poster": f"{base}/img/p1.jpg"}})
    if rest == "meta/series/tt0000049":   # borrowed tracks, a show: its next episode's English comes by itself
        return ok({"meta": {"id": "tt0000049", "type": "series", "name": "Borrow Show", "releaseInfo": "2024",
                            "videos": [{"id": f"tt0000049:1:{e}", "season": 1, "episode": e, "name": f"Episode {e}", "released": "2024-01-01"} for e in (1, 2, 3)]}})
    if re.match(r"^stream/series/tt0000049:1:[123]$", rest):
        return ok({"streams": [
            {"name": "AIOStreams\n2160p", "description": "Borrow.Show.S01.2160p.WEB-DL.RAW.mkv", "url": f"{base}/files/borrow-target.mkv",
             "behaviorHints": {"filename": "Borrow.Show.S01.2160p.WEB-DL.RAW.mkv"}},
            {"name": "AIOStreams\n1080p", "description": "Borrow.Show.S01.1080p.BluRay.REMUX.Dual.Audio.FLAC.2.0.mkv", "url": f"{base}/files/borrow-donor.mkv",
             "behaviorHints": {"filename": "Borrow.Show.S01.1080p.BluRay.REMUX.Dual.Audio.FLAC.2.0.mkv"}},
            {"name": "AIOStreams\n720p", "description": "Borrow.Show.S01.720p.WEB-DL.Dual.Audio.AAC.2.0.mkv", "url": f"{base}/files/borrow-donor.mkv",
             "behaviorHints": {"filename": "Borrow.Show.S01.720p.WEB-DL.Dual.Audio.AAC.2.0.mkv"}}]})
    if rest == "stream/movie/tt0000048":   # borrowed tracks: a Japanese-only 4K, and a dual-audio 1080p with English sound and subtitles
        return ok({"streams": [
            {"name": "AIOStreams\n2160p", "description": "Borrow.Test.2160p.BluRay.RAW.mkv", "url": f"{base}/files/borrow-target.mkv",
             "behaviorHints": {"filename": "Borrow.Test.2160p.BluRay.RAW.mkv"}},
            {"name": "AIOStreams\n1080p", "description": "Borrow.Test.1080p.BluRay.REMUX.Dual.Audio.FLAC.2.0.mkv", "url": f"{base}/files/borrow-donor.mkv",
             "behaviorHints": {"filename": "Borrow.Test.1080p.BluRay.REMUX.Dual.Audio.FLAC.2.0.mkv"}},
            {"name": "AIOStreams\n720p", "description": "Borrow.Test.720p.WEB-DL.Dual.Audio.AAC.2.0.mkv", "url": f"{base}/files/borrow-donor.mkv",
             "behaviorHints": {"filename": "Borrow.Test.720p.WEB-DL.Dual.Audio.AAC.2.0.mkv"}}]})
    if rest == "stream/movie/tt0000045":
        return ok({"streams": [
            {"name": "\U0001f525 4K UHD", "description": "\U0001f3ac Uncached Film (2020)\n\U0001f4e6 6.46 GB\n\u274c Not Ready (RD) \U0001f50d Comet\n\U0001f517 " + "c0ffee" * 6 + "abcd",
             "url": f"{base}/videoplayback/addonmovie2.136.mp4", "behaviorHints": {"filename": "Uncached.Film.2020.2160p.mkv", "videoSize": 6460000000}},
            {"name": "\U0001f680FHD", "description": "\U0001f3ac Uncached Film (2020)\n\U0001f4e6 1.2 GB\n\u26a1Ready (RD) \U0001f50d Meteor",
             "url": f"{base}/videoplayback/addonmovie1.136.mp4", "behaviorHints": {"filename": "Uncached.Film.2020.1080p.WEB.x264.mp4", "videoSize": 1200000000}}]})
    if rest == "meta/movie/tt0000046":   # two versions Real-Debrid doesn't have: one nobody shares, one it can fetch
        return ok({"meta": {"id": "tt0000046", "type": "movie", "name": "Two Torrents", "releaseInfo": "2021", "poster": f"{base}/img/p1.jpg"}})
    if rest == "stream/movie/tt0000046":
        return ok({"streams": [
            {"name": "\U0001f525 4K UHD", "description": "\U0001f3ac Two Torrents (2021)\n\u274c Not Ready (RD)\n\U0001f517 " + "dead" + "0" * 36,
             "url": f"{base}/videoplayback/addonmovie2.136.mp4", "behaviorHints": {"filename": "Two.Torrents.2021.2160p.mkv"}},
            {"name": "\U0001f680FHD", "description": "\U0001f3ac Two Torrents (2021)\n\u274c Not Ready (RD)\n\U0001f517 " + "beef" * 10,
             "url": f"{base}/videoplayback/addonmovie1.136.mp4", "behaviorHints": {"filename": "Two.Torrents.2021.1080p.mkv"}}]})
    if rest == "meta/movie/tt0000044":   # a film your addon has nothing to play for
        return ok({"meta": {"id": "tt0000044", "type": "movie", "name": "Nothing Film", "releaseInfo": "2020", "poster": f"{base}/img/p1.jpg"}})
    if rest == "stream/movie/tt0000044":
        return ok({"streams": []})
    if rest == "stream/movie/tmdb:777":   # (asked by the TMDB id: only AIOStreams' error entries, nothing to play)
        return ok({"streams": [{"name": "[x] aiosubtitle", "description": "Addon is no longer hosted", "externalUrl": "stremio:///"}]})
    mm = re.match(r"^meta/(movie|series)/(tt\d+)$", rest)
    if mm:
        found = next((x for x in movies + shows if x["id"] == mm.group(2)), None)
        if not found:
            return 404, b"", "text/plain"
        d = {**found, "description": "A film made for testing.", "cast": ["A. Actor"], "runtime": "100 min", "background": f"{base}/img/b.jpg"}
        if mm.group(1) == "series":
            day = lambda n: time.strftime("%Y-%m-%dT00:00:00.000Z", time.gmtime(time.time() + n * 86400))  # noqa: E731
            d["videos"] = [{"id": f"tt0000002:{s}:{e}", "season": s, "episode": e, "name": f"Episode {e}",
                            "released": day(-1) if (s, e) == (2, 3) else "2019-01-01"} for s in (1, 2) for e in (1, 2, 3)] + [
                {"id": "tt0000002:2:4", "season": 2, "episode": 4, "name": "Episode 4", "released": day(7)},   # coming next week
                {"id": "tt0000002:0:1", "season": 0, "episode": 1, "name": "Special"}]
        return ok({"meta": d})
    if re.match(r"^stream/series/kitsu:9:\d+$", rest):   # an anime in the owner's AIOStreams format: a Japanese-only 4K, a dual-audio remux
        jp, gb, idn, es = "\U0001f1ef\U0001f1f5", "\U0001f1ec\U0001f1e7", "\U0001f1ee\U0001f1e9", "\U0001f1ea\U0001f1f8"
        speak, write = "\U0001f5e3", "\U0001f4dd"
        return ok({"streams": [
            {"name": "\U0001f525 4K UHD", "description": f"\U0001f3ac Format Anime E01\nWEB-DL AVC\n\U0001f3a7 AAC 2.0 {speak} {jp}{write} {gb} / {idn}\n\u26a1Ready (RD)",
             "url": f"{base}/videoplayback/addonshow01.136.mp4", "behaviorHints": {"filename": "Format.Anime.E01.2160p.WEB-DL.mkv"}},
            {"name": "\U0001f680 FHD", "description": f"\U0001f3ac Format Anime S01 E01\nBluRay REMUX AVC\n\U0001f3a7 FLAC 2.0 {speak} {jp} / {gb}{write} {gb} / {es}\n\u26a1Ready (RD)",
             "url": f"{base}/videoplayback/addonshow01.136.mp4", "behaviorHints": {"filename": "Format.Anime.S01E01.1080p.BluRay.REMUX.mkv"}}]})
    if re.match(r"^stream/(movie|series)/kitsu:\d+(:\d+)?$", rest):   # anime: subtitled, dual audio and dubbed versions
        return ok({"streams": [
            {"name": "AIOStreams\n1080p", "description": "[SubsPlease] Test Anime - 01 (1080p).mkv\n1.1 GB", "url": f"{base}/videoplayback/addonshow01.136.mp4",
             "behaviorHints": {"filename": "[SubsPlease] Test Anime - 01 (1080p).mkv"}},
            {"name": "AIOStreams\n1080p", "description": "Test.Anime.S01E01.1080p.Dual.Audio.mkv", "url": f"{base}/videoplayback/addonshow01.136.mp4",
             "behaviorHints": {"filename": "Test.Anime.S01E01.1080p.Dual.Audio.mkv"}},
            {"name": "AIOStreams\n720p", "description": "Test Anime 01 English Dub 720p.mp4", "url": f"{base}/videoplayback/addonshow01.136.mp4",
             "behaviorHints": {"filename": "Test Anime 01 English Dub 720p.mp4"}}]})
    if rest == "stream/movie/tt0000099":   # a big film (5 GB, made up as it's read) on a source that drops out once
        return ok({"streams": [{"name": "AIOStreams\n4K", "description": "Big.Film.2160p.REMUX.mkv\n5 GB", "url": f"{base}/big/film.mkv"}]})
    ms = re.match(r"^stream/(movie|series)/(tt\d+(?::\d+:\d+)?|kitsu:\d+:\d+)$", rest)
    if ms:
        if ms.group(1) == "series" and cfg == "web":   # (the browser test: an addon that takes a moment, as AIOStreams does)
            time.sleep(1.5)
        slug = "addonmovie1" if ms.group(1) == "movie" else "addonshow01"
        ep = re.match(r"^tt\d+:(\d+):(\d+)$", ms.group(2)) if ms.group(1) == "series" else None
        se = f".S{int(ep.group(1)):02}E{int(ep.group(2)):02}" if ep else ""   # (each episode its own files, as on a real addon)
        streams = [   # (the first formatted the way AIOStreams does: emoji lines; with its own subtitles)
            {"name": "\U0001f680FHD", "description": f"\U0001f3ac Test Movie (2021){se}\n\U0001f3a5 WEB-DL \U0001f39e\ufe0f AVC \n\U0001f4e6 1.2 GB \n\u26a1Ready (RD) \U0001f50dTorrentio ",
             "subtitles": [{"id": "s1", "url": f"{base}/subs/en.srt", "lang": "eng"}, {"id": "s2", "url": f"{base}/subs/es.srt.gz", "lang": "spa"},
                           {"id": "bad", "url": "javascript:alert(1)", "lang": "eng"}],
             "url": f"{base}/videoplayback/{slug}.136.mp4",
             "behaviorHints": {"filename": f"Test.Movie.2021{se}.1080p.WEB.x264.AAC-NTb.mp4", "videoSize": 1200000000, "bingeGroup": "aio|1080p"}},
            {"name": "AIOStreams\n4K", "description": f"Test.Movie{se}.2160p.UHD.HDR.DV.HEVC.TrueHD.Atmos.mkv\n58 GB", "url": f"{base}/videoplayback/addonmovie2.136.mp4",
             "behaviorHints": {"filename": f"Test.Movie{se}.2160p.UHD.HDR.DV.HEVC.TrueHD.Atmos.mkv"}},
            {"name": "Torrent only", "infoHash": "0" * 40},
            {"name": "Elsewhere", "description": "not.reachable.720p.mp4", "url": "http://127.0.0.2:9/secret.mp4"}]
        if cfg == "other":   # (another AIOStreams of the same profile: its first is the same file, told another way)
            streams[0] = {**streams[0], "name": "Other FHD", "description": streams[0]["description"].replace("(RD)", "(TB)")}
        if ms.group(2) == "tt0000002:1:3":   # (the addon's order changes: its first isn't the one like the last episode's)
            streams[0], streams[1] = streams[1], streams[0]
        return ok({"streams": streams})
    return 404, b"", "text/plain"


FREE_CALLS = []   # what Encore asked the "Free Films" addon (its paths), for tests to check


def free_addon(path, host):
    """A second Stremio addon, "Free Films", which an admin adds for everyone (addonset.py; the owner's picks, 2026-11-06):
    a catalog whose id is the same as the first addon's ("top"), its own titles ("ff:1": details and a version from it
    alone, as it claims the "ff:" ids), one more version and a subtitle for the first addon's Test Movie. Under
    /freebroken/ its versions fail (one addon failing leaves the others' versions)."""
    import json
    ok = lambda d: (200, json.dumps(d).encode(), "application/json")  # noqa: E731
    broken = path.startswith("/freebroken/")
    rest = re.sub(r"^/free(?:broken)?/", "", urllib.parse.unquote(path)).removesuffix(".json")
    FREE_CALLS.append(rest)
    base = f"http://{host}"
    if rest == "manifest":
        return ok({"id": "test.freefilms" + (".broken" if broken else ""), "version": "1.0.0", "name": "Free Films" + (" (broken)" if broken else ""),
                   "types": ["movie"], "idPrefixes": ["tt", "ff:"],
                   "resources": ["catalog", {"name": "meta", "types": ["movie"], "idPrefixes": ["ff:"]},
                                 {"name": "stream", "types": ["movie"], "idPrefixes": ["tt", "ff:"]},
                                 {"name": "subtitles", "types": ["movie"], "idPrefixes": ["tt"]}],
                   "catalogs": [{"type": "movie", "id": "top", "name": "Free classics", "extra": [{"name": "search"}]}]})
    if rest.startswith("catalog/movie/top"):
        items = [{"id": "ff:1", "type": "movie", "name": "Free Classic", "poster": f"{base}/img/p3.jpg", "releaseInfo": "1950"}]
        if "search=" in rest:
            q = urllib.parse.parse_qs(rest.split("/", 3)[3]).get("search", [""])[0].lower()
            items = [x for x in items if q in x["name"].lower()]
        return ok({"metas": items})
    if rest == "meta/movie/ff:1":
        return ok({"meta": {"id": "ff:1", "type": "movie", "name": "Free Classic", "releaseInfo": "1950", "description": "A film free to watch."}})
    if rest.startswith("stream/") and broken:
        return 500, b"", "text/plain"
    if rest == "stream/movie/ff:1":
        return ok({"streams": [{"name": "Free Films\n480p", "description": "Free.Classic.1950.480p.mp4", "url": f"{base}/videoplayback/addonmovie1.136.mp4",
                                "behaviorHints": {"filename": "Free.Classic.1950.480p.mp4"}}]})
    if rest == "stream/movie/tt0000001":
        return ok({"streams": [{"name": "Free Films\n720p", "description": "Test.Movie.2021.720p.Free.mp4", "url": f"{base}/videoplayback/addonmovie1.136.mp4",
                                "behaviorHints": {"filename": "Test.Movie.2021.720p.Free.mp4"}}]})
    if rest == "subtitles/movie/tt0000001":
        return ok({"subtitles": [{"id": "free-it", "url": f"{base}/subs/os.vtt", "lang": "ita"}]})
    return 404, b"", "text/plain"


XTREAM_HITS = {}   # a channel's stream id -> how often the fake Xtream service was asked for it


def iptv_mock(u, host):
    """A fake IPTV service for Live TV (livetv.py): an M3U playlist naming two guides (one missing, one moved to the next number), the guide (made around now, so
    there's always something on), and an Xtream Codes login that allows one channel at once. Every channel plays the
    test's live.ts (MOCK_FILES_DIR: real H.264 with MP2 sound, which the tuner makes AAC)."""
    import gzip
    import json
    import time as _t
    base = f"http://{host}"
    q = dict(urllib.parse.parse_qsl(u.query))
    ok = lambda d, ct="application/json": (200, d if isinstance(d, bytes) else json.dumps(d).encode(), ct)  # noqa: E731
    if u.path == "/iptv/list.m3u":
        return ok(f"""#EXTM3U url-tvg="{base}/iptv/missing.xml.gz, {base}/iptv/guide1.xml.gz"
#EXTINF:-1 tvg-id="news.test" tvg-chno="1" tvg-logo="{base}/img/p1.jpg" group-title="News",Test News
{base}/files/live.ts
#EXTINF:-1 tvg-id="kids.test" tvg-chno="2" group-title="Kids",Kids Fun
{base}/files/live.ts?k=2
#EXTINF:-1 tvg-id="teen.test" tvg-chno="3" group-title="Kids",Teen Zone
{base}/files/live.ts?k=3
#EXTINF:-1 tvg-chno="4" group-title="Movies",Late Movies
{base}/files/live.ts?k=4
#EXTINF:-1 tvg-chno="5" group-title="News",Broken Channel
{base}/iptv/gone.ts
""".encode(), "audio/x-mpegurl")
    if u.path == "/iptv/world.m3u":   # (Free-TV's every-country way: a guide per country, most channels Italian, one American)
        guides = ", ".join(f"{base}/iptv/epg/epg_ripper_{c}1.xml.gz" for c in ("AL", "GR", "HU", "IT", "UK", "US"))
        rows = [("it", f"Canale {i}", f"Canale{i}.it") for i in range(4)] + [("hu", f"Csatorna {i}", f"Csatorna{i}.hu") for i in range(3)]
        rows += [("gb", f"Channel {i}", f"Channel{i}.uk") for i in range(2)] + [("gr", f"Kanali {i}", f"Kanali{i}.gr") for i in range(2)]
        rows += [("us", "Buzzr \u24bc", "Buzzr.us")]
        return ok((f'#EXTM3U url-tvg="{guides}"\n' + "".join(
            f'#EXTINF:-1 tvg-id="{t}" tvg-country="{cc.upper()}" group-title="{cc.upper()}",{n}\n{base}/files/live.ts?w={t}\n' for cc, n, t in rows)).encode(),
            "audio/x-mpegurl")
    m = re.match(r"^/iptv/epg/epg_ripper_([A-Z]{2})(\d)\.xml\.gz$", u.path)
    if m and m.group(1) in ("AL", "GR", "HU", "IT", "UK", "US") and (m.group(1) == "US") == (m.group(2) == "2"):   # (the US one moved: US2)
        now = int(_t.time()) // 1800 * 1800
        t = lambda x: _t.strftime("%Y%m%d%H%M%S +0000", _t.gmtime(x))  # noqa: E731
        cid = "BUZZR.Stream.us2" if m.group(1) == "US" else f"Nothing.{m.group(1).lower()}"   # (epgshare01's spelling)
        xml = (f'<?xml version="1.0" encoding="UTF-8"?><tv><channel id="{cid}"><display-name>{cid}</display-name></channel>'
               f'<programme start="{t(now - 1800)}" stop="{t(now + 1800)}" channel="{cid}"><title>Family Feud</title></programme></tv>')
        return ok(gzip.compress(xml.encode()), "application/xml")
    if u.path in ("/iptv/guide2.xml.gz", "/xtream/xmltv.php"):   # (the list names guide1: it has moved, as guide sites' do)
        now = int(_t.time()) // 1800 * 1800
        t = lambda x: _t.strftime("%Y%m%d%H%M%S +0000", _t.gmtime(x))  # noqa: E731
        progs = [("news.test", now - 1800, now + 1800, "Morning News", None), ("news.test", now + 1800, now + 3600, "Weather", None),
                 ("kids.test", now - 1800, now + 3600, "Cartoons", "TV-Y7"), ("teen.test", now - 1800, now + 3600, "Teen Drama", "TV-14"),
                 ("Late Movies", now - 3600, now + 3600, "Scary Movie", "R"), ("sport.one", now - 1800, now + 5400, "The Big Match", None),
                 # (Weather again later, out of the Guide's first three hours: Record a series plans them)
                 ("news.test", now + 3 * 3600, now + 3 * 3600 + 1800, "Weather", None, "S1 E2"), ("news.test", now + 4 * 3600, now + 4 * 3600 + 1800, " weather ", None),
                 ("news.test", now + 5 * 3600, now + 5 * 3600 + 1800, "Weather Extra", None),
                 # (a repeat of S1 E2: Record a series has that episode already)
                 ("news.test", now + 6 * 3600, now + 6 * 3600 + 1800, "Weather", None, "s1 e2")]
        chans = "".join(f'<channel id="{c}"><display-name>{c}</display-name></channel>' for c in ("news.test", "kids.test", "teen.test", "sport.one"))
        chans += '<channel id="late.movies"><display-name>Late Movies</display-name></channel>'
        body = "".join(f'<programme start="{t(a)}" stop="{t(b)}" channel="{"late.movies" if c == "Late Movies" else c}"><title>{ti}</title>'
                       + "".join(f'<episode-num system="onscreen">{x}</episode-num>' for x in ep)
                       + (f'<rating system="VCHIP"><value>{r}</value></rating>' if r else "") + "</programme>" for c, a, b, ti, r, *ep in progs)
        xml = f'<?xml version="1.0" encoding="UTF-8"?><tv>{chans}{body}</tv>'.encode()
        return ok(gzip.compress(xml) if u.path.endswith(".gz") else xml, "application/xml")
    if u.path == "/xtream/player_api.php":
        if q.get("username") != "u" or q.get("password") != "p":
            return ok({"user_info": {"auth": 0}})
        act = q.get("action")
        if not act:
            return ok({"user_info": {"auth": 1, "status": "Active", "max_connections": "1", "active_cons": "0", "exp_date": None}, "server_info": {}})
        if act == "get_live_categories":
            return ok([{"category_id": "7", "category_name": "Sports"}])
        if act == "get_live_streams":
            return ok([{"num": 10, "name": "Sport One", "stream_id": 101, "epg_channel_id": "sport.one", "category_id": "7", "tv_archive": 0},
                       {"num": 11, "name": "Sport Two", "stream_id": 102, "epg_channel_id": "", "category_id": "7", "tv_archive": 1, "tv_archive_duration": 3}])
        return ok([])
    if u.path == "/xtream/hits":
        return ok(XTREAM_HITS)
    m = re.match(r"^/xtream/live/u/p/(\d+)\.m3u8$", u.path)
    if m:   # (an HLS playlist of the test's file, as an Xtream service gives a channel)
        XTREAM_HITS[m.group(1)] = XTREAM_HITS.get(m.group(1), 0) + 1
        return ok(f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:40\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:40.0,\n{base}/files/live.ts?x={m.group(1)}\n#EXT-X-ENDLIST\n".encode(),
                  "application/vnd.apple.mpegurl")
    return 404, b"", "text/plain"


ANISKIP_CALLS = []   # what Encore asked the fake AniSkip (mal, episode, query)
INTRODB_SUBMITS = []   # what Encore sent the fake TheIntroDB (its key, the body)
CORS = {"Access-Control-Allow-Origin": "*"}   # (the fake intro databases are asked from the page, like the real ones)
ANILIST_CALLS = []   # what Encore asked the fake AniList (operation, variables), for tests to check
ANILIST_BUSY = [False]   # POST /anilist-busy/on: it answers 429 Too Many Requests (Retry-After 1) until /anilist-busy/off
AL_RELATIONS = {1001: [("SEQUEL", 1002)], 1002: [("PREQUEL", 1001), ("SIDE_STORY", 1003)], 1003: [("PARENT", 1002)]}


def _al_media(i, host):
    import time
    now = int(time.time())
    base = f"http://{host}"
    d = {1001: ("Test Anime", "TV", "FINISHED", 3, None, ["Action", "Fantasy"]),
         1002: ("Test Anime Season 2", "TV", "RELEASING", 12, {"episode": 5, "airingAt": now + 2 * 86400}, ["Action"]),
         1003: ("Anime Film", "MOVIE", "FINISHED", 1, None, ["Drama"]),
         1004: ("Trending Anime", "TV", "RELEASING", None, {"episode": 3, "airingAt": now + 5 * 86400}, ["Comedy"]),
         1005: ("Unmapped Anime", "TV", "RELEASING", None, {"episode": 7, "airingAt": now + 3 * 86400}, ["Mystery"]),   # (no Kitsu id anywhere: nothing plays it)
         1006: ("Test Show (anime)", "TV", "FINISHED", 4, None, ["Drama"]),
         1066: ("Trakt Anime", "TV", "FINISHED", 12, None, ["Action"]),
         1100: ("Long Anime", "TV", "FINISHED", 120, None, ["Adventure"]),   # (a long list: blocks of 50)
         1101: ("Arc Anime", "TV", "FINISHED", 120, None, ["Adventure"])}.get(i)   # (a long list with TMDB's story arcs)
    if not d:
        return None
    name, fmt, status, eps, nxt, genres = d
    return {"id": i, "idMal": i + 4000, "title": {"romaji": name + " (romaji)", "english": name, "native": "テスト"}, "format": fmt,
            "status": status, "episodes": eps, "duration": 24, "season": "FALL", "seasonYear": 2026,
            "coverImage": {"extraLarge": f"{base}/img/al{i}.jpg", "large": f"{base}/img/al{i}s.jpg"}, "bannerImage": f"{base}/img/alb{i}.jpg",
            "genres": genres, "averageScore": 81, "popularity": 5000 - i, "isAdult": False,
            "description": "An <i>anime</i> for testing.<br><br>(Source: Test)", "studios": {"nodes": [{"name": "Studio Test"}]},
            "startDate": {"year": 2025 if i == 1001 else 2026, "month": 10, "day": 1}, "nextAiringEpisode": nxt, "type": "ANIME"}


def anilist_api(body, headers, host):
    """A fake AniList GraphQL at /anilist/graphql: the query's own name says what it is."""
    import json
    import re
    import time
    q, v = body.get("query") or "", body.get("variables") or {}
    m = re.search(r"\b(query|mutation)\s+(\w+)", q)
    op = m.group(2) if m else ""
    ANILIST_CALLS.append({"op": op, "vars": v, "auth": headers.get("authorization")})
    if ANILIST_BUSY[0]:
        return 429, json.dumps({"errors": [{"message": "Too Many Requests.", "status": 429}]}).encode(), "application/json", {"Retry-After": "1"}
    ok = lambda d: (200, json.dumps({"data": d}).encode(), "application/json")  # noqa: E731
    page = lambda ids: ok({"Page": {"pageInfo": {"hasNextPage": False}, "media": [x for x in (_al_media(i, host) for i in ids) if x]}})  # noqa: E731
    if op == "Season":
        ids = [1001, 1002, 1003] + ([1005] if v.get("genre") == "Mystery" else [])   # (1005: only under its genre, so the charts stay as they were)
        if v.get("genre"):
            ids = [i for i in ids if v["genre"] in _al_media(i, host)["genres"]]
        if v.get("format"):
            ids = [i for i in ids if _al_media(i, host)["format"] == v["format"]]
        return page(ids)
    if op == "Trending":
        return page([1004, 1001])
    if op == "Search":
        return page([i for i in (1001, 1002, 1003, 1004, 1005) if (v.get("q") or "").lower() in _al_media(i, host)["title"]["english"].lower()])
    if op == "Many":
        return page(v.get("ids") or [])
    if op == "Related":
        return ok({"Page": {"media": [{"id": i, "relations": {"edges": [{"relationType": t, "node": _al_media(r, host)} for t, r in AL_RELATIONS.get(i, [])]}}
                                      for i in v.get("ids") or [] if _al_media(i, host)]}})
    if op == "Anime":
        d = _al_media(v.get("id"), host)
        if not d:
            return 404, json.dumps({"data": {"Media": None}, "errors": [{"message": "Not Found.", "status": 404}]}).encode(), "application/json"
        rel = AL_RELATIONS.get(d["id"], [])
        d["relations"] = {"edges": [{"relationType": t, "node": _al_media(i, host)} for t, i in rel]}
        d["recommendations"] = {"nodes": [{"mediaRecommendation": _al_media(i, host)} for i in ((1004, 1005) if d["id"] == 1100 else (1004,))]}
        if d["id"] == 1001:   # where it streams (and links that aren't: left out)
            d["externalLinks"] = [{"site": "Crunchyroll", "url": "https://www.crunchyroll.com/series/test-anime", "type": "STREAMING"},
                                  {"site": "HIDIVE", "url": "https://www.hidive.com/tv/test-anime", "type": "STREAMING"},
                                  {"site": "Twitter", "url": "https://twitter.com/testanime", "type": "SOCIAL"},
                                  {"site": "Evil", "url": "javascript:alert(1)", "type": "STREAMING"}]
        return ok({"Media": d})
    if op == "People":   # an anime's characters (with their voices) and staff: 1001 has them, the others none
        d = _al_media(v.get("id"), host)
        if not d:
            return 404, json.dumps({"data": {"Media": None}, "errors": [{"message": "Not Found.", "status": 404}]}).encode(), "application/json"
        who = lambda i, name, pic=True: {"id": i, "name": {"full": name}, "image": {"large": f"http://{host}/img/alp{i}.jpg" if pic else None}}  # noqa: E731
        chars = [{"role": "MAIN", "node": who(1, "Hero Test"), "voiceActors": [who(11, "Voice One"), who(12, "Voice Two")]},
                 {"role": "MAIN", "node": who(2, "Rival Test"), "voiceActors": []},
                 {"role": "SUPPORTING", "node": who(3, "Friend Test", False), "voiceActors": [who(13, "Voice Three")]},
                 {"role": "SUPPORTING", "node": {"id": 4, "name": {"full": ""}}, "voiceActors": []},
                 {"role": "BACKGROUND", "node": {"id": 5, "name": {"full": "Bad Picture"}, "image": {"large": "javascript:alert(1)"}}, "voiceActors": []}]
        chars += [{"role": "BACKGROUND", "node": who(100 + n, f"Extra {n}"), "voiceActors": []} for n in range(1, 15)]
        staff = [{"role": "Director", "node": who(21, "Director Test")}, {"role": "Original Creator", "node": who(22, "Creator Test")},
                 {"role": "Series Composition", "node": who(21, "Director Test")}, {"role": "Music", "node": who(23, "Composer Test", False)}]
        staff += [{"role": "Key Animation", "node": who(200 + n, f"Animator {n}")} for n in range(1, 12)]
        has = d["id"] == 1001
        return ok({"Media": {"id": d["id"], "isAdult": False,
                             "characters": {"edges": chars[:int(v.get("chars") or 25)] if has else []},
                             "staff": {"edges": staff[:int(v.get("staff") or 25)] if has else []}}})
    auth = headers.get("authorization") or ""
    if auth != "Bearer altoken1":
        return 401, json.dumps({"data": None, "errors": [{"message": "Invalid token", "status": 401}]}).encode(), "application/json"
    if op == "Viewer":
        return ok({"Viewer": {"id": 77, "name": "ani_tester", "mediaListOptions": {"scoreFormat": "POINT_10"}}})
    if op == "List":
        now = int(time.time())
        return ok({"MediaListCollection": {"lists": [{"entries": [
            {"id": 501, "status": "PLANNING", "progress": 0, "repeat": 0, "updatedAt": now - 10 * 86400, "score": 0,
             "startedAt": {}, "completedAt": {}, "media": _al_media(1004, host)},
            {"id": 502, "status": "COMPLETED", "progress": 1, "repeat": 0, "updatedAt": now - 5 * 86400, "score": 80,
             "startedAt": {"year": 2026, "month": 1, "day": 2}, "completedAt": {"year": 2026, "month": 1, "day": 2}, "media": _al_media(1003, host)}]}]}})
    if op == "Save":
        return ok({"SaveMediaListEntry": {"id": 600 + int(v.get("media") or 0)}})
    if op == "Delete":
        return ok({"DeleteMediaListEntry": {"deleted": True}})
    return 400, b'{"errors": [{"message": "unknown query"}]}', "application/json"


def anilist_oauth(method, path, query, body):
    """A fake AniList sign-in: authorize says yes at once (as if the person approved), token swaps the code."""
    import json
    q = dict(urllib.parse.parse_qsl(query))
    if path.endswith("/authorize") and method == "GET":
        if q.get("client_id") != "alid" or q.get("response_type") != "code" or not q.get("redirect_uri"):
            return 400, b"bad request", "text/plain", None
        sep = "&" if "?" in q["redirect_uri"] else "?"
        return 302, b"", "text/plain", {"Location": f"{q['redirect_uri']}{sep}" + urllib.parse.urlencode({"code": "alcode1", "state": q.get("state", "")})}
    if path.endswith("/token") and method == "POST":
        if body.get("client_secret") != "alsecret" or body.get("code") != "alcode1" or body.get("grant_type") != "authorization_code":
            return 400, b'{"error": "invalid_grant"}', "application/json", None
        return 200, json.dumps({"access_token": "altoken1", "token_type": "Bearer", "expires_in": 31536000}).encode(), "application/json", None
    return 404, b"", "text/plain", None


def anime_map():
    """A fake Fribb anime-lists file."""
    import json
    return json.dumps([
        {"type": "TV", "anilist_id": 1001, "kitsu_id": 1, "mal_id": 5001, "tvdb_id": 500, "season": {"tvdb": 1}},   # (one show, two seasons)
        {"type": "TV", "anilist_id": 1002, "kitsu_id": 2, "mal_id": 5002, "tvdb_id": 500, "season": {"tvdb": 2}},
        {"type": "MOVIE", "anilist_id": 1003, "kitsu_id": 3, "imdb_id": ["tt0000099"], "themoviedb_id": {"movie": [99]}},
        {"type": "TV", "anilist_id": 1006, "kitsu_id": 6, "imdb_id": "tt0000002", "themoviedb_id": 301, "season": {"tmdb": 2, "tvdb": 2}},
        {"type": "TV", "anilist_id": 1007, "kitsu_id": 7, "imdb_id": ["tt0000005"], "season": {"tmdb": 1}},
        {"type": "TV", "anilist_id": 1008, "kitsu_id": 8, "imdb_id": ["tt0000005"], "season": {"tmdb": 1}},
        {"type": "TV", "anilist_id": 1066, "kitsu_id": 66, "imdb_id": "tt0000066", "season": {"tmdb": 1}},
        {"type": "TV", "anilist_id": 1100, "kitsu_id": 100, "mal_id": 5100},
        {"type": "TV", "anilist_id": 1101, "kitsu_id": 101, "mal_id": 5101, "themoviedb_id": {"tv": 900}}]).encode()


def kitsu_mappings(query):
    import json
    q = dict(urllib.parse.parse_qsl(query))
    inc = [{"type": "anime", "id": "4"}] if q.get("filter[externalSite]") == "anilist/anime" and q.get("filter[externalId]") == "1004" else []
    return 200, json.dumps({"data": [{"id": "9", "type": "mappings"}] if inc else [], "included": inc}).encode(), "application/vnd.api+json"


TMDB_CALLS = []    # what Encore asked the fake TMDB (path and query), for tests to check filters arrive
TRAKT_CALLS = []   # what Encore sent the fake Trakt (POST /sync/history bodies, revokes)
TRAKT_PLAYBACK_GONE = set()   # kept places Encore removed
TRAKT_POLLS = {}


def tmdb(path, query, host):
    """A fake TMDB (themoviedb.org v3) at /tmdb/3/..., key "testkey"."""
    import json
    q = dict(urllib.parse.parse_qsl(query))
    if q.get("api_key") != "testkey":
        return 401, b'{"status_message": "Invalid API key"}', "application/json"
    TMDB_CALLS.append({"path": path, "query": {k: v for k, v in q.items() if k != "api_key"}})
    ok = lambda d: (200, json.dumps(d).encode(), "application/json")  # noqa: E731

    def m(i, t, g=(18,), lang="en", year="2020"):
        return {"id": i, "title": t, "release_date": f"{year}-05-01", "poster_path": f"/p{i}.jpg", "vote_average": 7.5, "vote_count": 900,
                "genre_ids": list(g), "original_language": lang, "overview": "A film."}

    def tv(i, n, g=(18,), lang="en"):
        return {"id": i, "name": n, "first_air_date": "2019-03-01", "poster_path": f"/t{i}.jpg", "vote_average": 8.1, "vote_count": 500,
                "genre_ids": list(g), "original_language": lang}
    p = path[len("/tmdb/3"):]
    if p == "/tv/900/episode_groups":   # (Arc Anime: TMDB's story arcs, over two of its seasons)
        return ok({"results": [{"id": "c" * 24, "type": 5, "episode_count": 70, "name": "Story Arcs"}]})
    if p == "/tv/episode_group/" + "c" * 24:
        return ok({"groups": [{"name": "Alpha Arc", "order": 0, "episodes": [{"season_number": 1, "episode_number": n} for n in range(1, 31)]},
                              {"name": "Beta Arc", "order": 1, "episodes": [{"season_number": 1, "episode_number": n} for n in range(31, 51)]
                               + [{"season_number": 2, "episode_number": n} for n in range(1, 21)]}]})
    if p == "/tv/900":
        return ok({"id": 900, "name": "Arc Anime", "seasons": [{"season_number": 0, "episode_count": 2}, {"season_number": 1, "episode_count": 50},
                                                               {"season_number": 2, "episode_count": 70}]})
    if p in ("/genre/movie/list", "/genre/tv/list"):
        return ok({"genres": [{"id": 18, "name": "Drama"}, {"id": 35, "name": "Comedy"}, {"id": 16, "name": "Animation"}]})
    if p in ("/watch/providers/movie", "/watch/providers/tv"):
        return ok({"results": [{"provider_id": 337, "provider_name": "Disney Plus", "logo_path": "/dp.jpg", "display_priorities": {"US": 2}},
                               {"provider_id": 8, "provider_name": "Netflix", "logo_path": "/nf.jpg", "display_priorities": {"US": 1}}]})
    if p == "/certification/movie/list":
        return ok({"certifications": {"US": [{"certification": "R", "order": 4}, {"certification": "NR", "order": 0}, {"certification": "G", "order": 1},
                                             {"certification": "PG", "order": 2}, {"certification": "PG-13", "order": 3}],
                                      "GB": [{"certification": "U", "order": 1}, {"certification": "15", "order": 5}]}})
    if p in ("/discover/movie", "/discover/tv"):
        if q.get("with_original_language") == "ja":
            res = [tv(201, "Discover Anime", (16, 18), "ja")] if p.endswith("tv") else [m(211, "Anime Film", (16,), "ja")]
        elif p.endswith("tv"):
            res = [tv(301, "Test Show (TMDB)")]
        else:
            res = [m(101, "Test Movie (TMDB)")] + ([] if "8" in q.get("with_watch_providers", "").split("|") else [m(102, "Recommended Film", (35,))])
        return ok({"page": int(q.get("page", 1)), "total_pages": 3, "results": res})
    # US age ratings (the kids profile): Test Movie PG, Recommended Film R, Another Film PG-13, Nothing Film none; Test Show TV-Y7
    certs = {"/movie/101/release_dates": "PG", "/movie/102/release_dates": "R", "/movie/103/release_dates": "PG-13", "/movie/144/release_dates": ""}
    if p in certs:
        return ok({"id": 1, "results": [{"iso_3166_1": "GB", "release_dates": [{"certification": "15", "type": 3}]},
                                        {"iso_3166_1": "US", "release_dates": [{"certification": "", "type": 1}, {"certification": certs[p], "type": 3}]}]})
    if p == "/tv/301/content_ratings":
        return ok({"id": 301, "results": [{"iso_3166_1": "DE", "rating": "12"}, {"iso_3166_1": "US", "rating": "TV-Y7"}]})
    ext = {"/movie/101/external_ids": "tt0000001", "/movie/102/external_ids": "tt0000102", "/tv/301/external_ids": "tt0000002"}
    if p in ext:
        return ok({"imdb_id": ext[p]})
    if p == "/find/tt0000001":
        return ok({"movie_results": [m(101, "Test Movie (TMDB)")], "tv_results": []})
    if p == "/find/tt0000002":
        return ok({"movie_results": [], "tv_results": [tv(301, "Test Show (TMDB)")]})
    if p == "/find/tt0000044":
        return ok({"movie_results": [m(144, "Nothing Film")], "tv_results": []})
    if p in ("/movie/144/watch/providers", "/movie/101/watch/providers"):
        return ok({"results": {"US": {"link": "https://www.themoviedb.org/movie/144-nothing-film/watch?locale=US",
                                      "flatrate": [{"provider_id": 8, "provider_name": "Netflix", "logo_path": "/nf.jpg", "display_priority": 1},
                                                   {"provider_id": 430, "provider_name": "HIDIVE", "logo_path": "/hd.jpg", "display_priority": 9}],
                                      "rent": [{"provider_id": 2, "provider_name": "Apple TV", "display_priority": 3}],
                                      "free": [{"provider_id": 999, "provider_name": "Odd Service", "display_priority": 20}]}}})
    if p == "/find/tt0000003":
        return ok({"movie_results": [m(103, "Another Film", year="1999")], "tv_results": []})
    if p == "/collection/9001":
        return ok({"id": 9001, "name": "Test Saga Collection", "overview": "Three films.", "poster_path": "/c.jpg", "parts": [
            {**m(101, "Test Saga: Episode II"), "release_date": "2020-05-01"}, {**m(105, "Test Saga: Episode I"), "release_date": "2023-05-01"},
            {**m(103, "Test Saga: Episode III"), "release_date": "1999-05-01"}, {**m(106, "Test Saga: Episode IV"), "release_date": ""}]})
    if p == "/movie/101/recommendations":
        return ok({"results": [m(102, "Recommended Film", (35,)), m(101, "Test Movie (TMDB)"), m(104, "Fourth Film")]})
    if p == "/movie/103/recommendations":
        return ok({"results": [m(104, "Fourth Film")]})
    if p == "/tv/301/recommendations":
        return ok({"results": [tv(302, "Similar Show")]})
    if p == "/tv/201/recommendations":
        return ok({"results": [tv(202, "More Anime", (16,), "ja")]})
    if p == "/search/tv":
        return ok({"results": [tv(201, "Test Anime", (16,), "ja")] if q.get("query", "").lower() == "test anime" else []})
    if p == "/search/multi":
        return ok({"results": [{**m(101, "Test Movie (TMDB)"), "media_type": "movie"}, {"id": 9, "media_type": "person", "name": "Someone"},
                               {**tv(201, "Discover Anime", (16,), "ja"), "media_type": "tv"}]})
    actor = {"id": 501, "name": "Test Actor", "profile_path": "/actor.jpg"}
    md = re.match(r"^/movie/(\d+)$", p)
    if md:
        d = {**m(int(md.group(1)), f"Film {md.group(1)}"), "genres": [{"id": 18, "name": "Drama"}]}
        if md.group(1) == "101":   # (part of a collection: three films, the story's order not the release order)
            d["belongs_to_collection"] = {"id": 9001, "name": "Test Saga Collection", "poster_path": "/c.jpg"}
        if q.get("append_to_response") == "credits" and md.group(1) == "101":
            d["credits"] = {"cast": [{**actor, "character": "Hero", "order": 0}, {"id": 503, "name": "No Photo", "character": "Sidekick", "order": 1}],
                            "crew": [{"id": 502, "name": "Test Director", "job": "Director", "profile_path": None}, {"id": 509, "name": "Grip", "job": "Grip"}]}
        return ok(d)
    if p == "/tv/301" and q.get("append_to_response") == "aggregate_credits":
        return ok({**tv(301, "Test Show (TMDB)"), "created_by": [{"id": 504, "name": "Show Maker", "profile_path": "/maker.jpg"}],
                   "aggregate_credits": {"cast": [{**actor, "roles": [{"character": "Detective", "episode_count": 6}]}]}})
    if p == "/person/501":
        return ok({"id": 501, "name": "Test Actor", "profile_path": "/actor.jpg", "biography": "An actor made for testing.\n\nThey are in films and shows.",
                   "birthday": "1980-02-03", "place_of_birth": "Testville", "known_for_department": "Acting",
                   "combined_credits": {"cast": [{**m(101, "Test Movie (TMDB)"), "media_type": "movie", "character": "Hero"},
                                                 {**tv(301, "Test Show (TMDB)"), "media_type": "tv", "character": "Detective"},
                                                 {**tv(399, "Late Talk", (10767,)), "media_type": "tv", "character": "Self - Guest"},
                                                 {**m(398, "Making Of", (99,)), "media_type": "movie", "character": "Himself"},
                                                 {**m(105, "Old Film", year="1990"), "media_type": "movie", "character": "Kid"}],
                                        "crew": [{**m(104, "Fourth Film"), "media_type": "movie", "job": "Director"}]}})
    if p == "/person/502":
        return ok({"id": 502, "name": "Test Director", "known_for_department": "Directing",
                   "combined_credits": {"cast": [], "crew": [{**m(101, "Test Movie (TMDB)"), "media_type": "movie", "job": "Director"},
                                                             {**m(101, "Test Movie (TMDB)"), "media_type": "movie", "job": "Writer"}]}})
    if p == "/search/keyword":   # (picks.py: shows' Horror chip, the moods' words)
        kws = {"horror": 9001, "supernatural horror": 9002, "thriller": 9003, "time travel": 9004, "heist": 9005}
        word = q.get("query", "").lower()
        return ok({"results": [{"id": kws[word], "name": word}] if word in kws else []})
    if p in ("/trending/movie/week", "/trending/tv/week"):
        return ok({"results": [tv(301, "Test Show (TMDB)"), tv(302, "Similar Show")] if p.endswith("tv/week")
                   else [m(102, "Recommended Film", (35,)), m(101, "Test Movie (TMDB)")]})
    if p == "/search/person":
        return ok({"results": [{**actor, "known_for_department": "Acting"}] if q.get("query", "").lower() in ("test actor", "a. actor") else []})
    return 404, b'{"status_message": "not found"}', "application/json"


RD_CALLS = []      # what Encore asked the fake Real-Debrid (method, path, form), for tests to check
RD_TORRENTS = {}   # the fake account's torrents: id -> {id, hash, status, progress, files, looks, ...}
RD_LIMIT = [25]    # how many it fetches at once (POST /rd-limit/<n> changes it)


def rd_api(method, path, form, headers):
    """A fake Real-Debrid at /rd/rest/1.0/...: key "rdgoodkey0123456789abcdef" works (any other: bad_token). A torrent
    added waits for its files to be picked; picked, it's 40% (5 MB/s, 12 sharing) at the next looks, then downloaded,
    with a link for each picked file; a link unrestricted is the media host's own test video. Hash "dead…": nobody shares it."""
    import json
    ok = lambda d, code=200: (code, json.dumps(d).encode() if d is not None else b"", "application/json")  # noqa: E731
    base = f"http://{headers.get('host') or '127.0.0.1'}"
    p = path[len("/rd/rest/1.0"):]
    RD_CALLS.append({"method": method, "path": p, "form": form})
    if headers.get("authorization") != "Bearer rdgoodkey0123456789abcdef":
        return ok({"error": "bad_token", "error_code": 8}, 401)
    if p == "/user":
        return ok({"id": 1, "username": "voidtest", "type": "premium", "premium": 5 * 86400 + 3600, "expiration": "2026-11-09T00:00:00.000Z"})
    if p == "/torrents" and method == "GET":
        return ok([{"id": t["id"], "hash": t["hash"], "status": t["status"], "progress": t["progress"], "filename": t["filename"],
                    "bytes": 2_000_000_000, "added": "2026-11-04T20:00:00.000Z"} for t in reversed(list(RD_TORRENTS.values()))])
    if p == "/torrents/activeCount":
        return ok({"nb": sum(1 for t in RD_TORRENTS.values() if t["status"] in ("queued", "downloading")), "limit": RD_LIMIT[0]})
    if p == "/torrents/addMagnet" and method == "POST":
        h = (form.get("magnet") or "").rsplit(":", 1)[-1].lower()
        if len(h) != 40:
            return ok({"error": "magnet_error", "error_code": 29}, 400)
        tid = f"T{len(RD_TORRENTS) + 1}"
        RD_TORRENTS[tid] = {"id": tid, "hash": h, "status": "waiting_files_selection", "progress": 0, "looks": 0, "filename": f"Torrent {tid}",
                            "files": [{"id": 1, "path": "/Uncached.Film.2020.2160p.mkv", "bytes": 1500, "selected": 0},
                                      {"id": 2, "path": "/Show.S01E02.mkv", "bytes": 1000, "selected": 0},
                                      {"id": 3, "path": "/Show.nfo", "bytes": 1, "selected": 0}]}
        return ok({"id": tid, "uri": f"https://api.real-debrid.com/rest/1.0/torrents/info/{tid}"}, 201)
    m = re.match(r"^/torrents/selectFiles/(T\d+)$", p)
    if m and method == "POST" and m.group(1) in RD_TORRENTS:
        t = RD_TORRENTS[m.group(1)]
        picked = set((form.get("files") or "").split(","))
        for f in t["files"]:
            f["selected"] = 1 if str(f["id"]) in picked or "all" in picked else 0
        t["status"] = "queued"
        return ok(None, 204)
    m = re.match(r"^/torrents/info/(T\d+)$", p)
    if m and m.group(1) in RD_TORRENTS:
        t = RD_TORRENTS[m.group(1)]
        dead = t["hash"].startswith("dead")
        if t["status"] in ("queued", "downloading"):
            t["looks"] += 1
            t["status"], t["progress"] = ("downloading", 0 if dead else 40) if dead or t["looks"] < 3 else ("downloaded", 100)
        out = {k: v for k, v in t.items() if k != "looks"}
        out["bytes"] = 2_000_000_000
        if t["status"] == "downloading":
            out.update(speed=0 if dead else 5_000_000, seeders=0 if dead else 12)
        if t["status"] == "downloaded":
            out["links"] = [f"https://real-debrid.com/d/{t['id']}F{f['id']}" for f in t["files"] if f["selected"]]
        return ok(out)
    m = re.match(r"^/torrents/delete/(T\d+)$", p)
    if m and method == "DELETE":
        return ok(None, 204) if RD_TORRENTS.pop(m.group(1), None) else ok({"error": "unknown_ressource", "error_code": 7}, 404)
    if p == "/unrestrict/link" and method == "POST":
        link = form.get("link") or ""
        return ok({"id": "U" + link.rsplit("/", 1)[-1], "filename": "file.mkv", "mimeType": "video/x-matroska", "filesize": 1500, "streamable": 1,
                   "download": f"{base}/videoplayback/addonmovie1.136.mp4?rd={link.rsplit('/', 1)[-1]}"})
    m = re.match(r"^/streaming/mediaInfos/(U\w+)$", p)
    if m:
        return ok({"filename": "file.mkv", "type": "movie", "duration": 1420.5,
                   "details": {"video": {"und1": {"codec": "h264", "height": 1080, "colorspace": "bt709"}},
                               "audio": {"jpn1": {"lang": "Japanese", "lang_iso": "jpn"}, "eng1": {"lang": "English", "lang_iso": "eng"}},
                               "subtitles": {"eng1": {"lang": "English"}, "spa1": {"lang": "Spanish"}}}})
    m = re.match(r"^/streaming/transcode/(U\w+)$", p)
    if m:
        return ok({"liveMP4": {"full": f"{base}/videoplayback/addonmovie1.136.mp4?light=1"}})
    return ok({"error": "unknown_ressource", "error_code": 7}, 404)


def trakt_api(method, path, body, headers):
    """A fake Trakt at /trakt/...: client id "tid", secret "tsecret"; device code "dev1" is approved on the second ask."""
    import json
    import time
    ok = lambda d, code=200: (code, json.dumps(d).encode(), "application/json")  # noqa: E731
    if headers.get("trakt-api-key") != "tid" or headers.get("trakt-api-version") != "2":
        return 403, b"{}", "application/json"
    p = path[len("/trakt"):]
    if p == "/oauth/device/code" and method == "POST":
        TRAKT_POLLS["dev1"] = 0
        return ok({"device_code": "dev1", "user_code": "ABCD1234", "verification_url": "https://trakt.tv/activate", "expires_in": 600, "interval": 1})
    if p == "/oauth/device/token" and method == "POST":
        if body.get("client_secret") not in (None, "tsecret") or body.get("code") != "dev1":   # (new apps have no secret)
            return 404, b"{}", "application/json"
        TRAKT_CALLS.append({"device_token": "secret" if "client_secret" in body else "no secret"})
        TRAKT_POLLS["dev1"] = TRAKT_POLLS.get("dev1", 0) + 1
        if TRAKT_POLLS["dev1"] < 2:
            return 400, b"{}", "application/json"   # pending: the person hasn't approved yet
        return ok({"access_token": "acc1", "refresh_token": "ref1", "expires_in": 7776000, "created_at": int(time.time())})
    if p == "/oauth/token" and method == "POST":
        return ok({"access_token": "acc2", "refresh_token": "ref2", "expires_in": 7776000, "created_at": int(time.time())})
    if p == "/movies/tt0000001/related":   # (Trakt's titles like it: the app's own, no sign-in; one TMDB didn't have)
        return ok([{"title": "Test Movie (TMDB)", "year": 2020, "ids": {"imdb": "tt0000001", "tmdb": 101}},
                   {"title": "Recommended Film", "year": 2020, "ids": {"imdb": "tt0000102", "tmdb": 102}},
                   {"title": "Film 105", "year": 2011, "ids": {"imdb": "tt0000105", "tmdb": 105}}, {"title": "No Ids"}])
    if p.startswith("/movies/trending"):   # (the admin page's Test: the app's ID)
        return ok([{"watchers": 1, "movie": {"title": "Trending", "ids": {"imdb": "tt0000001"}}}])
    if p == "/oauth/revoke":
        TRAKT_CALLS.append({"revoke": body.get("token")})
        return ok({})
    if not (headers.get("authorization") or "").startswith("Bearer acc"):
        return 401, b"{}", "application/json"
    if p == "/users/settings":
        return ok({"user": {"username": "trakt_tester"}})
    if p.startswith("/sync/history") and method == "GET":
        return ok([{"type": "movie", "watched_at": "2026-10-01T20:00:00.000Z", "movie": {"title": "Another Film", "year": 1999, "ids": {"imdb": "tt0000003", "tmdb": 103}}},
                   {"type": "episode", "watched_at": "2026-10-02T20:00:00.000Z", "show": {"title": "Test Show", "year": 2019, "ids": {"imdb": "tt0000002", "tmdb": 301}},
                    "episode": {"season": 1, "number": 1}}])
    if p == "/sync/watched/movies":   # everything watched there (not only the latest plays)
        return ok([{"plays": 1, "last_watched_at": "2026-10-01T20:00:00.000Z", "movie": {"title": "Another Film", "year": 1999, "ids": {"imdb": "tt0000003", "tmdb": 103}}}])
    if p == "/sync/watched/shows":   # (Trakt Anime: an anime watched long ago, past the latest plays, its season 1 one AniList anime)
        return ok([{"plays": 1, "last_watched_at": "2026-10-02T20:00:00.000Z", "show": {"title": "Test Show", "year": 2019, "ids": {"imdb": "tt0000002", "tmdb": 301}},
                    "seasons": [{"number": 1, "episodes": [{"number": 1, "plays": 1, "last_watched_at": "2026-10-02T20:00:00.000Z"}]}]},
                   {"plays": 5, "last_watched_at": "2025-03-05T20:00:00.000Z", "show": {"title": "Trakt Anime", "year": 2024, "ids": {"imdb": "tt0000066"}},
                    "seasons": [{"number": 1, "episodes": [{"number": n, "plays": 1, "last_watched_at": f"2025-03-0{n}T20:00:00.000Z"} for n in range(1, 6)]}]},
                   {"plays": 1, "last_watched_at": "2025-01-01T20:00:00.000Z", "show": {"title": "No Ids"}, "seasons": [{"number": 1, "episodes": [{"number": 1}]}]}])
    if p.startswith("/scrobble/") and method == "POST":   # live progress: start, pause, stop
        TRAKT_CALLS.append({"scrobble": p.rsplit("/", 1)[1], **body})
        return ok({"id": 1, "action": p.rsplit("/", 1)[1], "progress": body.get("progress")}, 201)
    if p.startswith("/sync/playback/") and method == "DELETE":
        TRAKT_CALLS.append({"playback_removed": int(p.rsplit("/", 1)[1])})
        TRAKT_PLAYBACK_GONE.add(int(p.rsplit("/", 1)[1]))
        return 204, b"", "application/json"
    if p.startswith("/sync/playback"):   # where the profile stopped partway, in another app
        return ok([x for x in [{"id": 77, "progress": 40.0, "paused_at": "2026-10-30T20:00:00.000Z", "type": "movie",
                                "movie": {"title": "Kept Film", "year": 2001, "runtime": 100, "ids": {"imdb": "tt0000044"}}},
                               {"id": 78, "progress": 96.0, "paused_at": "2026-10-30T20:00:00.000Z", "type": "movie",
                                "movie": {"title": "Nearly Done", "year": 2001, "runtime": 100, "ids": {"imdb": "tt0000046"}}}] if x["id"] not in TRAKT_PLAYBACK_GONE])
    if p == "/sync/ratings" and method == "POST":
        TRAKT_CALLS.append({"ratings": body})
        return ok({"added": {"movies": 1}}, 201)
    if p == "/sync/history/remove" and method == "POST":
        TRAKT_CALLS.append({"history": "remove", **body})
        return ok({"deleted": {"movies": len(body.get("movies") or []), "episodes": 1 if body.get("shows") else 0}})
    if p.startswith("/sync/history") and method == "POST":
        TRAKT_CALLS.append(body)
        return ok({"added": {"movies": len(body.get("movies") or []), "episodes": 1 if body.get("shows") else 0}}, 201)
    if p == "/sync/watchlist" and method == "GET":
        return ok([{"type": "movie", "movie": {"title": "Another Film", "year": 1999, "ids": {"imdb": "tt0000003", "tmdb": 103}}},
                   {"type": "season", "season": {"number": 1}}, {"type": "show", "show": {"title": "No Ids"}}])
    if p in ("/sync/watchlist", "/sync/watchlist/remove") and method == "POST":
        TRAKT_CALLS.append({"watchlist": "remove" if p.endswith("remove") else "add", **body})
        return ok({}, 201)
    if p.startswith("/recommendations/movies"):
        return ok([{"title": "Trakt Pick", "year": 2020, "ids": {"imdb": "tt0000009", "tmdb": 109}}])
    if p.startswith("/recommendations/shows"):
        return ok([])
    return 404, b"{}", "application/json"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/octet-stream", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def big(self):
        """The big film, ranges only, written as it's read (a reader that stops early just closes)."""
        rng = self.headers.get("Range") or "bytes=0-"
        BIG_RANGES.append(rng)
        a, b = re.match(r"bytes=(\d+)-(\d*)", rng).groups()
        a, b = int(a), min(int(b), BIG_SIZE - 1) if b else BIG_SIZE - 1
        self.send_response(206)
        self.send_header("Content-Type", "video/x-matroska")
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Content-Range", f"bytes {a}-{b}/{BIG_SIZE}")
        self.end_headers()
        if self.command == "HEAD":
            return
        drop, BIG_DROP[0] = BIG_DROP[0], 0
        pos, sent = a, 0
        try:
            while pos <= b:
                n = min(65536, b - pos + 1)
                if drop and sent + n > drop:
                    n = drop - sent
                self.wfile.write(big_bytes(pos, pos + n))
                pos, sent = pos + n, sent + n
                if drop and sent >= drop:
                    self.close_connection = True
                    self.wfile.flush()
                    self.connection.shutdown(2)
                    return
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/rd/rest/1.0/"):   # a fake Real-Debrid (form-encoded, as the real one)
            n = int(self.headers.get("Content-Length") or 0)
            form = dict(urllib.parse.parse_qsl((self.rfile.read(n) or b"").decode()))
            return self.send(*rd_api("POST", path, form, {k.lower(): v for k, v in self.headers.items()}))
        m = re.match(r"^/rd-limit/(\d+)$", path)
        if m:
            RD_LIMIT[0] = int(m.group(1))
            return self.send(200, b"ok")
        if path == "/rd-calls":
            import json
            body = json.dumps(RD_CALLS).encode()
            RD_CALLS.clear()
            return self.send(200, body, "application/json")
        if path.startswith("/trakt/"):
            import json
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            return self.send(*trakt_api("POST", path, body, {k.lower(): v for k, v in self.headers.items()}))
        if path == "/anilist/graphql":   # a fake AniList
            import json
            n = int(self.headers.get("Content-Length") or 0)
            return self.send(*anilist_api(json.loads(self.rfile.read(n) or b"{}"), {k.lower(): v for k, v in self.headers.items()},
                                          self.headers.get("Host") or "127.0.0.1"))
        if path.startswith("/anilist/oauth/"):
            import json
            n = int(self.headers.get("Content-Length") or 0)
            code, body, ctype, extra = anilist_oauth("POST", path, "", json.loads(self.rfile.read(n) or b"{}"))
            return self.send(code, body, ctype, extra)
        if path == "/theintrodb/v4/submit":   # the fake TheIntroDB takes a submission with a key ("bad-key...": refused)
            import json
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            key = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            INTRODB_SUBMITS.append({"key": key, "body": body})
            if key.startswith("bad-key"):
                return self.send(401, json.dumps({"error": "Unauthorized"}).encode(), "application/json")
            return self.send(200, json.dumps({"ok": True, "submissions": [{"status": "pending"}]}).encode(), "application/json")
        if path == "/introdb-calls":
            import json
            body = json.dumps(INTRODB_SUBMITS).encode()
            INTRODB_SUBMITS.clear()
            return self.send(200, body, "application/json")
        if path in ("/anilist-busy/on", "/anilist-busy/off"):
            ANILIST_BUSY[0] = path.endswith("/on")
            return self.send(200, b"{}", "application/json")
        if path in ("/tmdb-calls", "/trakt-calls", "/anilist-calls", "/free-calls"):   # what Encore asked them (and forget it)
            import json
            calls = {"/tmdb-calls": TMDB_CALLS, "/trakt-calls": TRAKT_CALLS, "/anilist-calls": ANILIST_CALLS, "/free-calls": FREE_CALLS}[path]
            body = json.dumps(calls).encode()
            calls.clear()
            return self.send(200, body, "application/json")
        m = re.match(r"^/expire-after/([^/]+)/(\d+)$", path)
        if m:
            EXPIRE_AFTER[m.group(1)] = int(m.group(2))
            return self.send(200, b"ok")
        m = re.match(r"^/refuse-old/([^/]+)(/off)?$", path)
        if m:   # (fake_tv's links say expire=<handed out + 6 h>: up to this second's are refused); /off: how many were
            if m.group(2):
                REFUSE_OLD.pop(m.group(1), None)
                return self.send(200, str(REFUSED.pop(m.group(1), 0)).encode())
            REFUSE_OLD[m.group(1)] = int(time.time()) + 6 * 3600
            return self.send(200, b"ok")
        m = re.match(r"^/expire/([^/]+)$", path)
        if m:
            EXPIRED.add(m.group(1))
            return self.send(200, b"ok")
        m = re.match(r"^/quiet/([^/]+)$", path)
        if m:
            QUIET.add(m.group(1))
            return self.send(200, b"ok")
        m = re.match(r"^/drop-big/(\d+)$", path)
        if m:
            BIG_DROP[0] = int(m.group(1))
            return self.send(200, b"ok")
        if path == "/big-ranges":
            import json
            body = json.dumps(BIG_RANGES).encode()
            BIG_RANGES.clear()
            return self.send(200, body, "application/json")
        if path == "/ranges":
            import json
            body = json.dumps(RANGES).encode()
            RANGES.clear()
            return self.send(200, body, "application/json")
        self.send(404, b"")

    def do_DELETE(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/rd/rest/1.0/"):
            return self.send(*rd_api("DELETE", path, {}, {k.lower(): v for k, v in self.headers.items()}))
        if path.startswith("/trakt/"):
            return self.send(*trakt_api("DELETE", path, {}, {k.lower(): v for k, v in self.headers.items()}))
        return self.send(404, b"{}", "application/json")

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path.startswith("/rd/rest/1.0/"):
            return self.send(*rd_api("GET", u.path, {}, {k.lower(): v for k, v in self.headers.items()}))
        if u.path.startswith(("/iptv/", "/xtream/")):   # a fake IPTV service (Live TV: livetv.py)
            return self.send(*iptv_mock(u, self.headers.get("Host") or "127.0.0.1"))
        if u.path.startswith("/files/"):   # real media files, read with ffmpeg (borrowed tracks), in pieces
            d = os.environ.get("MOCK_FILES_DIR", "")
            full = os.path.join(d, os.path.basename(u.path))
            if not d or not os.path.isfile(full):
                return self.send(404, b"")
            with open(full, "rb") as f:
                data = f.read()
            rng = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
            if rng:
                a, b = int(rng.group(1)), min(int(rng.group(2)), len(data) - 1) if rng.group(2) else len(data) - 1
                if a >= len(data):
                    return self.send(416, b"")
                return self.send(206, data[a:b + 1], "video/x-matroska", {"Content-Range": f"bytes {a}-{b}/{len(data)}", "Accept-Ranges": "bytes"})
            return self.send(200, data, "video/x-matroska", {"Accept-Ranges": "bytes"})
        if u.path.startswith("/img/sb/"):   # a YouTube video's preview sheet: a real picture (a browser decodes it for the seek bar)
            import struct, zlib
            def chunk(kind, body):
                return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)
            w, h = 800, 450   # 5 x 5 pictures of 160 x 90
            rows = b"".join(b"\x00" + bytes([40, 90, 160]) * w for _ in range(h))
            png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
            return self.send(200, png, "image/png")
        if u.path.startswith("/img/"):
            if os.environ.get("MOCK_IMG_FILE"):
                with open(os.environ["MOCK_IMG_FILE"], "rb") as f:
                    return self.send(200, f.read(), "image/png")
            return self.send(200, b"\xff\xd8\xff\xe0fakejpeg", "image/jpeg")
        m = re.match(r"^/captions/([A-Za-z0-9_-]{11})/([a-z]{2})\.vtt$", u.path)
        if m:   # YouTube's captions (WebVTT)
            return self.send(200, f"WEBVTT\n\n00:00:00.500 --> 00:00:02.500\nCaptions for {m.group(1)} ({m.group(2)})\n".encode(), "text/vtt")
        if u.path.startswith("/hls/"):
            return self.send(*hls(u.path, self.headers.get("Host") or "127.0.0.1"))
        if u.path.startswith("/tmdb/3/"):   # a fake TMDB (Discover, suggestions)
            return self.send(*tmdb(u.path, u.query, self.headers.get("Host") or "127.0.0.1"))
        if u.path.startswith("/trakt/"):
            return self.send(*trakt_api("GET", u.path, {}, {k.lower(): v for k, v in self.headers.items()}))
        if u.path.startswith("/anilist/oauth/"):
            code, body, ctype, extra = anilist_oauth("GET", u.path, u.query, {})
            return self.send(code, body, ctype, extra)
        if u.path in ("/afl/shows", "/afl/shows/long-anime"):   # a fake Anime Filler List (filler.py)
            if u.path == "/afl/shows":
                page = '<a href="https://www.animefillerlist.com/shows/long-anime">Long Anime</a><a href="/shows/other">Other Show (Long Anime)</a>'
            else:
                kind = {55: "filler", 56: "filler", 60: "mixed_canon/filler", 61: "filler"}
                page = "<table>" + "".join(f'<tr class="{kind.get(n, "manga_canon")} odd"><td class="Number">{n}</td></tr>' for n in range(1, 121)) + "</table>"
            return self.send(200, page.encode(), "text/html")
        if u.path == "/anime-map.json":
            return self.send(200, anime_map(), "application/json")
        if re.match(r"^/zilean/(ours|public)/torznab/api$", u.path):   # a fake Zilean (zilean.py): ours finds no Frieren yet
            q = urllib.parse.parse_qs(u.query).get("q", [""])[0]
            n = {"Breaking Bad": 100, "Night at the Museum": 49, "Red Dwarf": 100, "Frieren": 21}.get(q, 3)
            if u.path.startswith("/zilean/ours/") and q == "Frieren":
                n = 0
            items = "".join(f"<item><title>{q} {i}</title></item>" for i in range(n))
            return self.send(200, f'<?xml version="1.0"?><rss><channel>{items}</channel></rss>'.encode(), "application/rss+xml")
        if u.path == "/github/releases":   # a fake GitHub releases list for AIOStreams (aioreleases.py): a nightly, an app's, two of the server's
            import json
            day = lambda n: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - n * 86400))
            note = lambda kind, line: f"## [x](https://github.com/Viren070/AIOStreams/compare/a...b)\n\n### {kind}\n\n* **debrid:** {line} ([d21c964](https://github.com/Viren070/AIOStreams/commit/d21c964b44))\n"
            rels = [{"tag_name": "2099.01.01.0000-nightly", "prerelease": True, "published_at": day(0), "body": note("Bug Fixes", "a nightly")},
                    {"tag_name": "smart-tv-v9.0.0", "prerelease": False, "published_at": day(1), "body": note("Features", "their TV app")},
                    {"tag_name": "v99.1.0", "prerelease": False, "published_at": day(2), "body": note("Bug Fixes", "close a security hole")},
                    {"tag_name": "v1.0.0", "prerelease": False, "published_at": day(900), "body": note("Features", "long ago")}]
            return self.send(200, json.dumps(rels).encode(), "application/json")
        if u.path == "/kitsu/mappings":
            return self.send(*kitsu_mappings(u.query))
        if u.path == "/theintrodb/v4/media":   # a fake TheIntroDB: Test Show S1E2 has an intro (and credits); others none
            import json
            q = urllib.parse.parse_qs(u.query)
            if q.get("imdb_id") == ["tt0000002"] and q.get("season") == ["1"] and q.get("episode") == ["2"]:
                return self.send(200, json.dumps({"tvdb_id": 1, "type": "tv", "intro": [{"start_ms": 1000, "end_ms": 4000}], "recap": [],
                                                  "credits": [{"start_ms": 5000, "end_ms": None}], "preview": []}).encode(), "application/json", CORS)
            return self.send(404, json.dumps({"error": "no submissions for this media", "code": "no_submissions"}).encode(), "application/json", CORS)
        if u.path == "/introdb/segments":   # a fake IntroDB: Test Show S1E3 has an intro (TheIntroDB hasn't)
            import json
            q = urllib.parse.parse_qs(u.query)
            if q.get("imdb_id") == ["tt0000002"] and q.get("season") == ["1"] and q.get("episode") == ["3"]:
                return self.send(200, json.dumps({"imdb_id": "tt0000002", "intro": {"start_sec": 0.5, "end_sec": 3.5}, "recap": None, "outro": None,
                                                  "no_intro": False}).encode(), "application/json", CORS)
            return self.send(404, json.dumps({"error": "not found"}).encode(), "application/json", CORS)
        m = re.match(r"^/aniskip/v2/skip-times/(\d+)/(\d+)$", u.path)
        if m:   # a fake AniSkip: Test Anime (MAL 5001) episodes have an intro (two cuts), a recap and credits
            import json
            ANISKIP_CALLS.append((int(m.group(1)), int(m.group(2)), u.query))
            if m.group(1) != "5001":
                return self.send(404, json.dumps({"found": False, "results": [], "message": "No skip times found"}).encode(), "application/json")
            r = [{"interval": {"startTime": 90.0, "endTime": 180.0}, "skipType": "op", "skipId": "op-tv", "episodeLength": 1420.0},
                 {"interval": {"startTime": 2.0, "endTime": 4.0}, "skipType": "op", "skipId": "op-short", "episodeLength": 6.0},
                 {"interval": {"startTime": 0.5, "endTime": 1.8}, "skipType": "recap", "skipId": "recap-1", "episodeLength": 6.0},
                 {"interval": {"startTime": 1300.0, "endTime": 1390.0}, "skipType": "ed", "skipId": "ed-tv", "episodeLength": 1420.0},
                 {"interval": {"startTime": 9.0, "endTime": 5.0}, "skipType": "ed", "skipId": "bad", "episodeLength": 0}]
            return self.send(200, json.dumps({"found": True, "results": r, "message": "Successfully found skip times"}).encode(), "application/json")
        if u.path.startswith("/opensubs/subtitles/movie/tt0000059"):   # the Subtitle Test film: only by its file's fingerprint
            import json
            host = self.headers.get("Host") or "127.0.0.1"
            m = re.match(r"^/opensubs/subtitles/movie/tt0000059/(.+)\.json$", u.path)
            extra = urllib.parse.parse_qs(urllib.parse.unquote(m.group(1))) if m else {}
            full = os.path.join(os.environ.get("MOCK_FILES_DIR", ""), "subs-target.mkv")
            h, size = os_hash_file(full) if os.path.isfile(full) else ("", 0)
            ok_ = extra.get("videoHash") == [h] and extra.get("videoSize") == [str(size)] and extra.get("filename") == ["Sub.Test.2022.1080p.WEB.mkv"]
            items = [{"id": "late", "url": f"http://{host}/subs/sync-late.srt", "lang": "eng"},
                     {"id": "fr", "url": f"http://{host}/subs/fr.vtt?sync=1", "lang": "fre"},
                     {"id": "pal", "url": f"http://{host}/subs/sync-pal.srt", "lang": "eng"},
                     {"id": "good", "url": f"http://{host}/subs/sync-good.srt", "lang": "eng"}] if ok_ else []
            return self.send(200, json.dumps({"subtitles": items}).encode(), "application/json")
        m = re.match(r"^/subs/sync-(good|late|pal)\.srt$", u.path)
        if m:   # its subtitles: the same lines, on their own times
            f = SYNC_TIMES[m.group(1)]

            def ts(x):
                ms = round(x * 1000)
                return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
            body = "".join(f"{i}\r\n{ts(f(a))} --> {ts(f(b))}\r\nLine {i}\r\n\r\n" for i, (a, b) in enumerate(SYNC_CUES, 1))
            return self.send(200, body.encode(), "text/plain")
        if u.path.startswith("/opensubs/subtitles/"):   # OpenSubtitles' Stremio addon: by IMDb id, many languages
            import json
            host = self.headers.get("Host") or "127.0.0.1"
            known = re.match(r"^/opensubs/subtitles/(movie|series)/(tt0000001|tt0000002:1:\d+)\.json$", u.path)
            items = [{"id": "os9", "url": f"http://{host}/subs/fr.vtt?os=1", "lang": "fre"},
                     {"id": "os1", "url": f"http://{host}/subs/os.srt", "lang": "eng"}] if known else []
            return self.send(200, json.dumps({"subtitles": items}).encode(), "application/json")
        m = re.match(r"^/subs/(en|es|fr|os)\.(srt|srt\.gz|vtt)$", u.path)
        if m:   # subtitle files (SRT, gzipped SRT, WebVTT)
            import gzip
            words = {"en": "Hello there", "es": "Hola", "fr": "Bonjour", "os": "From OpenSubtitles"}[m.group(1)]
            body = (f"1\r\n00:00:00,500 --> 00:00:02,000\r\n{words}\r\n" if m.group(2) != "vtt" else f"WEBVTT\n\n00:00:00.500 --> 00:00:02.000\n{words}\n").encode()
            return self.send(200, gzip.compress(body) if m.group(2).endswith("gz") else body, "text/plain")
        if u.path.startswith("/addon/"):   # a fake Stremio addon (Encore TV's movies and shows)
            return self.send(*addon(u.path, self.headers.get("Host") or "127.0.0.1"))
        if u.path.startswith(("/free/", "/freebroken/")):   # a second one an admin adds for everyone (addonset.py)
            return self.send(*free_addon(u.path, self.headers.get("Host") or "127.0.0.1"))
        if u.path == "/big/film.mkv":
            return self.big()
        if u.path == "/ts-metrics":
            TS_COUNT[0] += 1
            n = TS_COUNT[0]
            body = (f'# TYPE tailscaled_outbound_bytes_total counter\ntailscaled_outbound_bytes_total{{path="direct_ipv4"}} {n * 4000000}\n'
                    f'tailscaled_outbound_bytes_total{{path="derp"}} {n * 1000000}\ntailscaled_inbound_bytes_total{{path="derp"}} 5\n')
            return self.send(200, body.encode(), "text/plain")
        m = re.match(r"^/api/skipSegments/([0-9a-f]{4})$", u.path)
        if m:   # SponsorBlock, for Encore TV tests
            return self.send(*sponsor_segments(m.group(1)))
        m = re.match(r"^/videoplayback/([A-Za-z0-9_-]{11})\.(webm|m4a)$", u.path)
        mv = re.match(r"^/videoplayback/([A-Za-z0-9_-]{11})\.([0-9A-Za-z-]{1,16})\.(mp4|webm)$", u.path)
        if not m and not mv:
            return self.send(404, b"")
        vid = (m or mv).group(1)
        if vid in EXPIRE_AFTER:
            EXPIRE_AFTER[vid] -= 1
            if EXPIRE_AFTER[vid] < 0:
                del EXPIRE_AFTER[vid]
                return self.send(403, b"expired")
        if vid in REFUSE_OLD:
            exp = (urllib.parse.parse_qs(u.query).get("expire") or ["0"])[0]
            if exp.isdigit() and int(exp) <= REFUSE_OLD[vid]:
                REFUSED[vid] = REFUSED.get(vid, 0) + 1
                return self.send(403, b"refused")
        if vid in EXPIRED:  # answers 403 once, like a stale stream URL
            EXPIRED.discard(vid)
            return self.send(403, b"expired")
        if mv:
            data, ctype = video(vid, mv.group(2), mv.group(3)), f"video/{mv.group(3)}"
        else:
            data = audio(vid)
            ctype = "audio/webm" if m.group(2) == "webm" else "audio/mp4"
        rng = self.headers.get("Range")
        RANGES.append(rng)
        if rng:
            a, b = re.match(r"bytes=(\d+)-(\d*)", rng).groups()
            a, b = int(a), min(int(b), len(data) - 1) if b else len(data) - 1
            if a >= len(data):
                return self.send(416, b"")
            if vid in QUIET and b - a > 2048:   # a part, then silence (the connection stays open), then it closes
                QUIET.discard(vid)
                self.send_response(206)
                for k, v in (("Content-Type", ctype), ("Content-Length", str(b - a + 1)), ("Content-Range", f"bytes {a}-{b}/{len(data)}")):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data[a:a + 1024])
                self.wfile.flush()
                __import__("time").sleep(4)
                self.close_connection = True
                return
            return self.send(206, data[a:b + 1], ctype, {"Content-Range": f"bytes {a}-{b}/{len(data)}", "Accept-Ranges": "bytes"})
        self.send(200, data, ctype, {"Accept-Ranges": "bytes"})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9299
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
