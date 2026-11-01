"""Plays googlevideo.com for tests: audio bytes with Range support, and a
/expire/<id> switch that makes the next request answer 403 like a stale YouTube stream URL."""
import hashlib
import os
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIZE = 300_000
EXPIRED = set()
EXPIRE_AFTER = {}  # id -> requests to allow before answering 403 once (a link expiring mid-song)
RANGES = []  # every Range header seen, so tests can check chunking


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
        {"category": "sponsor", "actionType": "skip", "segment": [2.0, 2.8], "UUID": "sb-sponsor-1"},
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
        return ok({"id": f"test.aiostreams.{cfg}", "version": "2.0.0", "name": f"AIOStreams {cfg}", "resources": ["catalog", "meta", "stream"],
                   "types": ["movie", "series"], "catalogs": [
                       {"type": "movie", "id": "top", "name": "Popular movies", "extra": [{"name": "search"}, {"name": "skip"}]},
                       {"type": "series", "id": "shows", "name": "Popular shows", "extra": [{"name": "genre", "options": ["Drama"]}]},
                       {"type": "movie", "id": "find", "name": "Search only", "extra": [{"name": "search", "isRequired": True}]}]})
    mc = re.match(r"^catalog/(movie|series)/(top|shows|find)(?:/(.*))?$", rest)
    if mc:
        extra = dict(urllib.parse.parse_qsl(mc.group(3) or ""))
        items = movies if mc.group(1) == "movie" else shows
        if "search" in extra:
            items = [x for x in movies + shows if extra["search"].lower() in x["name"].lower()]
        return ok({"metas": items if not extra.get("skip") else []})
    mm = re.match(r"^meta/(movie|series)/(tt\d+)$", rest)
    if mm:
        found = next((x for x in movies + shows if x["id"] == mm.group(2)), None)
        if not found:
            return 404, b"", "text/plain"
        d = {**found, "description": "A film made for testing.", "cast": ["A. Actor"], "runtime": "100 min", "background": f"{base}/img/b.jpg"}
        if mm.group(1) == "series":
            d["videos"] = [{"id": f"tt0000002:{s}:{e}", "season": s, "episode": e, "name": f"Episode {e}", "released": "2019-01-01"}
                           for s in (1, 2) for e in (1, 2, 3)] + [{"id": "tt0000002:0:1", "season": 0, "episode": 1, "name": "Special"}]
        return ok({"meta": d})
    ms = re.match(r"^stream/(movie|series)/(tt\d+(?::\d+:\d+)?)$", rest)
    if ms:
        slug = "addonmovie1" if ms.group(1) == "movie" else "addonshow01"
        return ok({"streams": [
            {"name": "AIOStreams\n1080p", "description": "Test.Movie.2021.1080p.WEB.x264.AAC.mp4\n1.2 GB", "url": f"{base}/videoplayback/{slug}.136.mp4",
             "behaviorHints": {"filename": "Test.Movie.2021.1080p.WEB.x264.AAC.mp4", "videoSize": 1200000000, "bingeGroup": "aio|1080p"}},
            {"name": "AIOStreams\n4K", "description": "Test.Movie.2160p.UHD.HDR.DV.HEVC.TrueHD.Atmos.mkv\n58 GB", "url": f"{base}/videoplayback/addonmovie2.136.mp4",
             "behaviorHints": {"filename": "Test.Movie.2160p.UHD.HDR.DV.HEVC.TrueHD.Atmos.mkv"}},
            {"name": "Torrent only", "infoHash": "0" * 40},
            {"name": "Elsewhere", "description": "not.reachable.720p.mp4", "url": "http://127.0.0.2:9/secret.mp4"}]})
    return 404, b"", "text/plain"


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

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        m = re.match(r"^/expire-after/([^/]+)/(\d+)$", path)
        if m:
            EXPIRE_AFTER[m.group(1)] = int(m.group(2))
            return self.send(200, b"ok")
        m = re.match(r"^/expire/([^/]+)$", path)
        if m:
            EXPIRED.add(m.group(1))
            return self.send(200, b"ok")
        if path == "/ranges":
            import json
            body = json.dumps(RANGES).encode()
            RANGES.clear()
            return self.send(200, body, "application/json")
        self.send(404, b"")

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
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
        if u.path.startswith("/addon/"):   # a fake Stremio addon (Encore TV's movies and shows)
            return self.send(*addon(u.path, self.headers.get("Host") or "127.0.0.1"))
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
            return self.send(206, data[a:b + 1], ctype, {"Content-Range": f"bytes {a}-{b}/{len(data)}", "Accept-Ranges": "bytes"})
        self.send(200, data, ctype, {"Accept-Ranges": "bytes"})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9299
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
