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


def video(vid, itag):
    """An MP4 for Encore TV tests. Real files from MOCK_VIDEO_DIR (<itag>.mp4) for browser tests;
    otherwise a fake one shaped like YouTube's DASH files (ftyp, moov, sidx, then media), or
    without an index when the id starts with "m" (a muxed-only video)."""
    d = os.environ.get("MOCK_VIDEO_DIR")
    if d and os.path.exists(os.path.join(d, f"{itag}.mp4")):
        with open(os.path.join(d, f"{itag}.mp4"), "rb") as f:
            return f.read()
    filler = (hashlib.sha256(f"{vid}{itag}".encode()).digest() * 4000)[:120_000]
    head = box(b"ftyp", b"dash" + b"\0" * 20) + box(b"moov", b"\0" * 700)
    if not vid.startswith("m"):
        head += box(b"sidx", b"\0" * 100)
    return head + box(b"mdat", filler)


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


def sponsor_segments(prefix):
    import json
    out = [{"videoID": vid, "segments": segs} for vid, segs in SPONSOR.items()
           if hashlib.sha256(vid.encode()).hexdigest().startswith(prefix)]
    if not out:
        return 404, b"Not Found", "text/plain"
    return 200, json.dumps(out).encode(), "application/json"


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
        m = re.match(r"^/api/skipSegments/([0-9a-f]{4})$", u.path)
        if m:   # SponsorBlock, for Encore TV tests
            return self.send(*sponsor_segments(m.group(1)))
        m = re.match(r"^/videoplayback/([A-Za-z0-9_-]{11})\.(webm|m4a)$", u.path)
        mv = re.match(r"^/videoplayback/([A-Za-z0-9_-]{11})\.([0-9A-Za-z-]{1,16})\.mp4$", u.path)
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
            data, ctype = video(vid, mv.group(2)), "video/mp4"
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
